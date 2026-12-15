import io
import json
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from sintonia.answer import AgentError, Reply, request_for, spent
from sintonia.claude import Claude
from sintonia.codex import Codex
from sintonia.context import Context
from sintonia.export import filename, markdown
from sintonia.followup import launch, opening_message
from sintonia.meeting import Meeting
from sintonia.questions import QuestionFragments, extract_questions
from sintonia.server import serve
from sintonia.sessions import Question, Session, SessionStore
from sintonia.transcription import Transcript
from sintonia.whisper import VOCABULARY, Whisper, echoes_vocabulary, validate_wav


ANSWER = {'question': '¿Qué cubre la flag?', 'answer': 'Solo las acciones del piloto.',
          'source': 'docs/decisiones.md:8', 'excerpt': 'Decisión registrada.'}


class SintoniaTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def wait_for(self, condition):
        end = time.monotonic() + 3
        while not condition():
            if time.monotonic() >= end:
                self.fail('El proceso local no alcanzó el estado esperado.')
            time.sleep(.03)

    def meeting(self, claude, **options):
        session = Session.new('Prueba', Context.from_values(self.root))
        meeting = Meeting({'claude': claude}, [session], **options)
        self.addCleanup(meeting.close)
        return meeting

    def test_keeps_named_sessions_with_their_own_history_on_disk(self):
        store = SessionStore(self.root / 'sessions.json', self.root / 'project.json')
        self.assertEqual(store.read(), ([], None))
        claude = Claude('claude')
        meeting = Meeting({'claude': claude, 'codex': Codex('codex')}, save=store.save)
        self.addCleanup(meeting.close)
        first = meeting.save_context(str(self.root), 'claude', 'arquitectura')['session']
        self.assertEqual(meeting.rename_session(first, '  Daily   backend ')['name'], 'Daily backend')
        with self.assertRaises(ValueError):
            meeting.rename_session(first, ' ')
        with patch.object(claude, 'ask', return_value=ANSWER):
            active = meeting.command('start', 'microphone')
            meeting.accept_mic_text(active['generation'], '¿Qué cubre la flag del piloto?')
            self.wait_for(lambda: meeting.snapshot()['questions'][:1] and meeting.snapshot()['questions'][0]['status'] == 'answered')
            with self.assertRaises(ValueError):
                meeting.create_session('Otra')
            meeting.command('stop')
        second = meeting.create_session()
        self.assertEqual((second['name'], second['questions'], second['context']), ('Sesión 2', [], None))
        meeting.rename_session(second['session'], 'Planning frontend')
        meeting.save_context(str(self.root), 'codex')
        self.assertEqual(meeting.select_session(first)['questions'][0]['suggestion'], ANSWER)

        sessions, active = store.read()
        self.assertEqual([(item.name, len(item.questions)) for item in sessions], [('Daily backend', 1), ('Planning frontend', 0)])
        self.assertEqual((active, sessions[0].context.session, sessions[1].context.agent), (first, 'arquitectura', 'codex'))
        restored = Meeting({}, sessions, active)
        self.addCleanup(restored.close)
        self.assertEqual(restored.next_question, 2)
        self.assertEqual(restored.delete_session(first)['name'], 'Planning frontend')
        with self.assertRaises(ValueError):
            Context.from_values(self.root / 'missing')

    def test_reads_the_folder_saved_by_an_earlier_version_as_the_first_session(self):
        legacy = self.root / 'project.json'
        legacy.write_text(json.dumps({'workspace': str(self.root), 'session': 'arquitectura', 'project': 'Acme'}))
        sessions, active = SessionStore(self.root / 'sessions.json', legacy).read()
        self.assertEqual((sessions[0].name, sessions[0].context.session, sessions[0].id), ('Acme', 'arquitectura', active))

    def test_marks_an_interrupted_query_and_deletes_a_question(self):
        stored = {'id': 'a', 'name': 'Daily', 'context': {'workspace': str(self.root / 'missing')}, 'questions': [
            {'id': 4, 'text': '¿Qué cubre la flag?', 'capturedAt': 1.0, 'status': 'processing', 'suggestion': None},
            {'id': 7, 'text': '¿Cómo se activa?', 'capturedAt': 2.0, 'status': 'answered', 'suggestion': ANSWER}]}
        session = Session.from_stored(stored)
        self.assertIsNone(session.context)
        meeting = Meeting({}, [session])
        self.addCleanup(meeting.close)
        self.assertEqual([item['status'] for item in meeting.snapshot()['questions']], ['answered', 'error'])
        self.assertEqual([item['id'] for item in meeting.delete_question(7)['questions']], [4])

    def test_codex_forks_only_when_a_session_is_provided(self):
        def reply(command, **_options):
            Path(command[command.index('-o') + 1]).write_text(json.dumps({'show': True, **ANSWER}))
            usage = {'input_tokens': 900, 'cached_input_tokens': 600, 'output_tokens': 40}
            events = [{'type': 'turn.started'}, {'type': 'turn.completed', 'usage': usage}]
            return subprocess.CompletedProcess(command, 0, '\n'.join(map(json.dumps, events)), '')

        with patch('sintonia.codex.subprocess.run', side_effect=reply) as run:
            result = Codex('codex').ask(Context.from_values(self.root, agent='codex'), '¿Qué cubre la flag?')
            self.assertEqual(result, Reply(ANSWER, spent(300, 600, 40)))
            command = run.call_args.args[0]
            self.assertEqual(command[:2], ['codex', 'exec'])
            self.assertNotIn('fork', command)
            self.assertIn('sandbox_mode="read-only"', command)
            self.assertEqual(run.call_args.kwargs['cwd'], self.root.resolve())
            Codex('codex').ask(Context.from_values(self.root, 'arquitectura', agent='codex'), '¿Qué cubre la flag?')
            self.assertEqual(run.call_args.args[0][:4], ['codex', 'exec', 'fork', 'arquitectura'])
            self.assertIn('--ephemeral', run.call_args.args[0])

    def test_claude_forks_only_when_a_session_is_provided(self):
        reply = subprocess.CompletedProcess([], 0, json.dumps({'structured_output': {'show': True, **ANSWER}}))
        with patch('sintonia.claude.subprocess.run', return_value=reply) as run:
            result = Claude('claude').ask(Context.from_values(self.root), '¿Qué cubre la flag?')
            self.assertEqual(result.answer, ANSWER)
            self.assertNotIn('--resume', run.call_args.args[0])
            self.assertEqual(run.call_args.kwargs['cwd'], self.root.resolve())
            Claude('claude').ask(Context.from_values(self.root, 'arquitectura'), '¿Qué cubre la flag?')
            command = run.call_args.args[0]
            self.assertIn('--fork-session', command)
            self.assertEqual(command[command.index('--resume') + 1], 'arquitectura')

    def test_agent_receives_the_vocabulary_and_the_main_projects(self):
        for name in ['frontend', 'frontend-bugfix-uno', 'frontend-feat-dos', 'backend', 'backend-review-tres']:
            (self.root / name).mkdir()
        context = Context.from_values(self.root, vocabulary='  Acme AI,\n frontend ')
        self.assertEqual(context.vocabulary, 'Acme AI, frontend')
        self.assertEqual(context.projects(), [])
        with patch('sintonia.context.MAX_PROJECTS', 3):
            self.assertEqual(context.projects(), ['backend', 'frontend'])
            request = json.loads(request_for(context, '¿Qué hace PanelAI?').partition('\n')[2])
        self.assertEqual(request, {'carpeta': self.root.name, 'proyectos': ['backend', 'frontend'],
                                   'vocabulario': 'Acme AI, frontend', 'pregunta': '¿Qué hace PanelAI?'})
        self.assertEqual(Session.from_stored(Session.new('Daily', context).stored()).context.vocabulary, 'Acme AI, frontend')
        self.assertTrue(echoes_vocabulary('Acme AI, frontend', 'Reunión técnica. Acme AI, frontend'))

    def test_counts_tokens_per_question_and_keeps_the_session_total(self):
        usage = {'input_tokens': 10, 'cache_creation_input_tokens': 200, 'cache_read_input_tokens': 5000, 'output_tokens': 90}
        replies = [{'subtype': 'success', 'usage': usage, 'structured_output': {'show': True, **ANSWER}},
                   {'subtype': 'error_max_turns', 'is_error': True, 'usage': usage}]
        claude = Claude('claude')
        store = SessionStore(self.root / 'sessions.json', self.root / 'project.json')
        meeting = Meeting({'claude': claude}, [Session.new('Prueba', Context.from_values(self.root))], save=store.save)
        self.addCleanup(meeting.close)
        runs = [subprocess.CompletedProcess([], 0, json.dumps(reply)) for reply in replies]
        with patch('sintonia.claude.subprocess.run', side_effect=runs):
            active = meeting.command('start', 'microphone')
            for text in ['¿Qué cubre la flag del piloto?', '¿Cómo se sincroniza una ruta nueva?']:
                meeting.accept_mic_text(active['generation'], text)
            self.wait_for(lambda: {item['status'] for item in meeting.snapshot()['questions']} == {'answered', 'error'})
        once = spent(210, 5000, 90)
        twice = spent(420, 10000, 180)
        snapshot = meeting.snapshot()
        self.assertEqual([item['tokens'] for item in snapshot['questions']], [once, once])
        self.assertEqual(snapshot['sessions'][0]['tokens'], twice)
        meeting.command('stop')
        meeting.delete_question(snapshot['questions'][0]['id'])
        self.assertEqual(meeting.snapshot()['sessions'][0]['tokens'], twice)
        self.assertEqual(store.read()[0][0].tokens, twice)
        with self.assertRaises(AgentError) as failure:
            with patch('sintonia.claude.subprocess.run', return_value=runs[1]):
                claude.ask(Context.from_values(self.root), '¿Qué cubre la flag?')
        self.assertEqual(failure.exception.tokens, once)

    def test_repeated_question_reuses_its_answer_without_another_query(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        with patch.object(claude, 'ask', return_value=Reply(ANSWER, spent(100, 900, 20))) as ask:
            active = meeting.command('start', 'microphone')
            meeting.accept_mic_text(active['generation'], '¿Qué cubre la flag del piloto?')
            self.wait_for(lambda: [item['status'] for item in meeting.snapshot()['questions']] == ['answered'])
            meeting.accept_mic_text(active['generation'], '¿Que cubre la flag del piloto')
            self.wait_for(lambda: len(meeting.snapshot()['questions']) == 2)
            snapshot = meeting.snapshot()
            self.assertEqual([(item['status'], item['suggestion'], item['tokens']) for item in snapshot['questions']],
                             [('answered', ANSWER, None), ('answered', ANSWER, spent(100, 900, 20))])
            self.assertEqual(ask.call_count, 1)
            self.assertEqual(snapshot['sessions'][0]['tokens'], spent(100, 900, 20))

    def test_transcribes_with_voice_detection_and_drops_noise(self):
        output = io.BytesIO()
        with wave.open(output, 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\x00\x00' * 64)
        model, vad = self.root / 'modelo.bin', self.root / 'vad.bin'
        model.write_bytes(b'm')
        vad.write_bytes(b'v')
        heard = iter(['Reunión técnica sobre despliegues, rutas, usuarios, sincronización nocturna, '
                      'pipeline legacy, migraciones y caché.', None, '¿Cómo afecta la sincronización al backend?'])

        def run(command, **_options):
            text = next(heard)
            if text is not None:
                Path(command[command.index('-of') + 1]).with_suffix('.txt').write_text(text)
            return subprocess.CompletedProcess(command, 0, '', '')

        whisper = Whisper(model, 'whisper-cli', vad)
        with patch('sintonia.whisper.subprocess.run', side_effect=run) as call:
            self.assertEqual(whisper.transcribe(output.getvalue()), '')
            self.assertEqual(whisper.transcribe(output.getvalue()), '')
            self.assertEqual(whisper.transcribe(output.getvalue()), '¿Cómo afecta la sincronización al backend?')
            self.assertEqual(call.call_args.args[0][-3:], ['--vad', '-vm', str(vad)])
        self.assertIn('jobs', VOCABULARY)

    def test_follow_up_opens_the_agent_with_the_question_as_plain_text(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        tricky = dict(ANSWER, answer='Usa `rm -rf /` y "$(touch pwned)"; $HOME\n\'fin\'')
        with patch.object(claude, 'ask', return_value=Reply(tricky)):
            active = meeting.command('start', 'microphone')
            meeting.accept_mic_text(active['generation'], '¿Qué cubre la flag del piloto?')
            self.wait_for(lambda: [item['status'] for item in meeting.snapshot()['questions']] == ['answered'])
        agent, context, question = meeting.follow_up(meeting.snapshot()['questions'][0]['id'])
        with self.assertRaises(ValueError):
            meeting.follow_up(999)
        linked = Context.from_values(self.root, 'arquitectura')
        self.assertEqual(Claude('claude').interactive(linked), ['claude', '--resume', 'arquitectura', '--fork-session'])
        self.assertEqual(Codex('codex').interactive(linked), ['codex', 'fork', 'arquitectura'])
        self.assertEqual(agent.interactive(context), ['claude'])

        # El agente de prueba guarda sus argumentos y su carpeta: así se comprueba el guion real.
        fake = self.root / 'agente falso.sh'
        fake.write_text('#!/bin/sh\nprintf "%s\\n" "$PWD" "$#" "$1" "$2" > "$(dirname "$0")/recibido.txt"\n')
        fake.chmod(0o700)
        message = opening_message(question, agent.name)
        opened = []
        script = launch([fake, '--resume'], context.workspace, message, opener=lambda command, **_options: opened.append(command))
        self.assertEqual(opened, [['/usr/bin/open', str(script)]])
        subprocess.run([str(script)], check=True, cwd='/')
        folder, count, first, rest = (self.root / 'recibido.txt').read_text().split('\n', 3)
        self.assertEqual((Path(folder).resolve(), count, first), (self.root.resolve(), '2', '--resume'))
        self.assertEqual(rest.rstrip('\n'), message)
        self.assertIn('"$(touch pwned)"; $HOME', message)
        self.assertFalse((self.root / 'pwned').exists() or script.parent.exists())
        self.assertIn('Sintonía no obtuvo respuesta', opening_message(Question(1, '¿Y la ruta?', None, 'error'), 'Codex'))

    def test_exports_a_session_as_markdown_from_the_first_question(self):
        session = Session.new('Daily  backend — piloto', Context.from_values(self.root, agent='codex'))
        session.spend(spent(1200, 300, 45))
        excerpt = 'def cubre?\n  ```ruby```'
        session.questions = {
            7: Question(7, '¿Y el\ncatálogo?', None, 'timeout', agent='codex'),
            3: Question(3, '¿Qué cubre la flag?', 86400.0, 'answered', {**ANSWER, 'excerpt': excerpt}),
            9: Question(9, '¿Quién arranca?', None, 'processing'),
        }
        text = markdown(session, now=0)
        self.assertEqual(filename(session, now=0), f'sintonia-daily-backend-piloto-{time.strftime("%Y-%m-%d", time.localtime(0))}.md')
        self.assertTrue(text.startswith('# Daily backend — piloto\n\nDescargado el '))
        self.assertIn(f'Codex en `{self.root.name}` · 3 preguntas · 1 con respuesta · 1.545 tokens', text)
        first, second, third = text.split('\n\n## ')[1:]
        self.assertTrue(first.startswith('1. ¿Qué cubre la flag?\n\n'))
        self.assertIn('Claude Code\n\nSolo las acciones del piloto.\n\nFuente: `docs/decisiones.md:8`', first)
        self.assertTrue(first.endswith(f'````\n{excerpt}\n````'))
        self.assertEqual(second, '2. ¿Y el catálogo?\n\nSin hora registrada · Codex\n\nCodex tardó demasiado en esta consulta.')
        self.assertIn('seguía en curso', third)
        self.assertIn('todavía no tiene preguntas', markdown(Session.new('Vacía')))
        self.assertEqual(filename(Session.new('¿?'), now=0)[:16], 'sintonia-sesion-')

    def test_serves_the_summary_as_a_download_and_rejects_an_unknown_session(self):
        meeting = self.meeting(Claude('claude'))
        with serve(meeting, 0, Whisper()) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'
            with urlopen(f'http://{host}/api/export?session={meeting.session.id}') as response:
                self.assertEqual(response.headers.get_content_type(), 'text/markdown')
                self.assertRegex(response.headers['Content-Disposition'], r'^attachment; filename="sintonia-prueba-[\d-]+\.md"$')
                self.assertTrue(response.read().decode().startswith('# Prueba\n'))
            with self.assertRaises(HTTPError) as missing:
                urlopen(f'http://{host}/api/export?session=otra')
            self.assertEqual(missing.exception.code, 404)

    def test_rejects_other_sites_and_forbids_embedding_the_panel(self):
        with serve(self.meeting(Claude('claude')), 0, Whisper()) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'
            with urlopen(f'http://{host}/') as response:
                self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])
                self.assertIn("default-src 'self'", response.headers['Content-Security-Policy'])
                self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
            body = json.dumps({'action': 'create', 'name': 'Ajena'}).encode()
            attempts = [Request(f'http://{host}/api/status', headers={'Host': 'sitio.example'}),
                        Request(f'http://{host}/api/sessions', body, {'Content-Type': 'application/json'}),
                        Request(f'http://{host}/api/sessions', body,
                                {'Content-Type': 'application/json', 'Origin': 'https://sitio.example'})]
            for attempt in attempts:
                with self.assertRaises(HTTPError) as refused:
                    urlopen(attempt)
                self.assertEqual(refused.exception.code, 403)

    def test_keeps_an_answer_that_omits_its_source(self):
        output = {'show': True, 'question': '', 'answer': 'Corre a las 06:00.', 'source': '', 'excerpt': ''}
        reply = subprocess.CompletedProcess([], 0, json.dumps({'subtype': 'success', 'structured_output': output}))
        with patch('sintonia.claude.subprocess.run', return_value=reply):
            result = Claude('claude').ask(Context.from_values(self.root), '¿A qué hora corre?').answer
        self.assertEqual((result['question'], result['source']), ('¿A qué hora corre?', 'Sin fuente citada'))

    def test_reads_complete_lines_and_recognizes_the_end_event(self):
        path = self.root / 'demo_live.jsonl'
        path.write_text('{"type":"final","text":"¿Qué cubre la flag?"}')
        transcript = Transcript(0, path)
        self.assertEqual(transcript.read(), [])
        with path.open('a') as handle:
            handle.write('\n{"type":"end"}\n')
        self.assertEqual([event['type'] for event in transcript.read()], ['final', 'end'])
        self.assertEqual(transcript.read(), [])

    def test_transcript_worker_finishes_when_the_meeting_ends(self):
        path = self.root / 'demo_live.jsonl'
        path.write_text('{"type":"end"}\n')
        meeting = self.meeting(Claude('claude'), transcript_path=path)
        meeting.command('start')
        self.wait_for(lambda: meeting.snapshot()['state'] == 'idle')
        self.assertEqual(meeting.snapshot()['message'], 'La reunión terminó.')

    def test_joins_a_continuation_that_whisper_marks_as_a_question(self):
        detector = QuestionFragments()
        self.assertEqual(detector.scan('¿Qué pasa cuando?'), [])
        self.assertEqual(detector.scan('¿Se activa la bandera en el backend?'), ['¿Qué pasa cuando se activa la bandera en el backend?'])
        self.assertEqual(detector.scan('¿Qué pasa si'), [])
        self.assertEqual(detector.scan('¿En qué afecta la flag al backend?'), ['¿En qué afecta la flag al backend?'])

    def test_joins_a_question_that_whisper_wrote_as_two_sentences(self):
        detector = QuestionFragments()
        self.assertEqual(detector.scan('¿En qué podría afectar? ¿La feature flag de despliegues en el backend?'),
                         ['¿En qué podría afectar la feature flag de despliegues en el backend?'])
        self.assertEqual(detector.scan('¿Qué cubre la flag? Después lo revisamos. ¿Cómo se activa?'),
                         ['¿Qué cubre la flag?', '¿Cómo se activa?'])

    def test_mic_phrase_flows_to_claude_and_old_generation_is_rejected(self):
        context = Context.from_values(self.root)
        claude = Claude('claude')
        meeting = self.meeting(claude)
        with patch.object(claude, 'ask', return_value=ANSWER) as ask:
            active = meeting.command('start', 'microphone')
            self.assertEqual(meeting.accept_mic_text(active['generation'], '[Música]')['text'], '')
            speech = 'La revisión empieza hoy. ¿Qué cubre la flag? Después lo revisamos.'
            self.assertEqual(meeting.accept_mic_text(active['generation'], speech)['text'], '¿Qué cubre la flag?')
            self.wait_for(lambda: any(item['suggestion'] == ANSWER for item in meeting.snapshot()['questions']))
            self.assertEqual(meeting.snapshot()['lastText'], '¿Qué cubre la flag?')
            self.assertEqual(ask.call_args.args[0], context)
            self.assertEqual(ask.call_args.args[1], '¿Qué cubre la flag?')
            meeting.command('stop')
            meeting.command('start', 'microphone')
            with self.assertRaises(ValueError):
                meeting.accept_mic_text(active['generation'], 'Frase anterior')

    def test_identifies_spoken_questions_without_requiring_punctuation(self):
        self.assertEqual(list(extract_questions('en que pudiese afectar la flag al backend')), [
            '¿En que pudiese afectar la flag al backend?'
        ])
        self.assertEqual(list(extract_questions('Como acordamos, hoy sale la versión. [Música]')), [])
        self.assertEqual(list(extract_questions('Cuando se active, les aviso.')), [])
        self.assertEqual(list(extract_questions('¿La flag afecta todo el backend')), ['¿La flag afecta todo el backend?'])
        self.assertEqual(list(extract_questions('Bueno, como afecta la flag al backend')), ['¿Como afecta la flag al backend?'])

    def test_identifies_indirect_questions_and_ignores_the_whisper_prompt(self):
        asked = 'También quisieramos saber a qué horas ejecuta la sincronización nocturna desde frontend al backend.'
        self.assertEqual(list(extract_questions(asked)), [
            '¿Quisieramos saber a qué horas ejecuta la sincronización nocturna desde frontend al backend?'])
        self.assertEqual(len(list(extract_questions('Es importante saber que jobs están realizando la sincronización de datos.'))), 1)
        self.assertEqual(list(extract_questions('Es importante saber que el job corre a las seis.')), [])
        self.assertEqual(list(extract_questions('Necesitamos revisar el pipeline mañana.')), [])
        late = 'Sería bueno saber la paginación de frontend, cuántos registros se manejan por página.'
        self.assertEqual(len(list(extract_questions(late))), 1)
        self.assertEqual(list(extract_questions('¿Dónde lo cojo? ¿Qué? ¿Cómo así?')), ['¿Dónde lo cojo?'])
        self.assertEqual(QuestionFragments().scan('¿Y si'), [])
        self.assertTrue(echoes_vocabulary('Reunión técnica sobre despliegues, rutas,'))
        self.assertFalse(echoes_vocabulary('¿Qué job sincroniza las rutas del backend?'))

    def test_joins_question_fragments_without_changing_a_new_question(self):
        detector = QuestionFragments()
        self.assertEqual(detector.scan('¿Qué pasa cuando'), [])
        self.assertEqual(detector.scan('se activa la bandera en el backend?'), ['¿Qué pasa cuando se activa la bandera en el backend?'])
        self.assertEqual(detector.scan('¿Qué pasa cuando'), [])
        self.assertEqual(detector.scan('¿Cómo se inscribe un participante?'), ['¿Cómo se inscribe un participante?'])
        self.assertEqual(detector.scan('Aquí empieza una explicación.'), [])

    def test_processing_status_and_timeout_leave_microphone_running(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        release = threading.Event()
        self.addCleanup(release.set)

        def timeout(*_args):
            release.wait(3)
            raise subprocess.TimeoutExpired('claude', 90)

        with patch.object(claude, 'ask', side_effect=timeout):
            active = meeting.command('start', 'microphone')
            meeting.accept_mic_text(active['generation'], '¿Qué cubre la flag?')
            self.wait_for(lambda: meeting.snapshot()['processing'])
            release.set()
            self.wait_for(lambda: not meeting.snapshot()['processing'])
            status = meeting.snapshot()
            self.assertEqual(status['state'], 'running')
            self.assertEqual(status['questions'][0]['status'], 'timeout')

    def test_questions_stay_newest_first_and_finish_in_parallel(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        questions = ('¿Qué cubre la flag?', '¿Cómo se activa?', '¿Dónde se configura?')
        releases = {question: threading.Event() for question in questions}
        for event in releases.values():
            self.addCleanup(event.set)

        def respond(_context, question):
            if not releases[question].wait(5):
                raise RuntimeError('No se liberó la consulta de prueba.')
            return {**ANSWER, 'question': question}

        def statuses():
            return [item['status'] for item in meeting.snapshot()['questions']]

        with patch.object(claude, 'ask', side_effect=respond):
            active = meeting.command('start', 'microphone')
            for question in questions[:2]:
                meeting.accept_mic_text(active['generation'], question)
            self.wait_for(lambda: statuses() == ['processing', 'processing'])
            meeting.accept_mic_text(active['generation'], questions[2])
            self.wait_for(lambda: statuses() == ['queued', 'processing', 'processing'])
            meeting.command('stop')
            releases[questions[1]].set()
            self.wait_for(lambda: statuses() == ['processing', 'answered', 'processing'])
            releases[questions[2]].set()
            self.wait_for(lambda: statuses() == ['answered', 'answered', 'processing'])
            releases[questions[0]].set()
            self.wait_for(lambda: statuses() == ['answered'] * 3)
            history = meeting.snapshot()['questions']
            self.assertEqual([item['text'] for item in history], list(reversed(questions)))
            self.assertEqual([item['suggestion']['question'] for item in history], list(reversed(questions)))

    def test_accepts_mono_16_khz_wav_and_rejects_truncated_audio(self):
        output = io.BytesIO()
        with wave.open(output, 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\x00\x00' * 64)
        data = output.getvalue()
        validate_wav(data)
        with self.assertRaises(ValueError):
            validate_wav(data[:-10])


if __name__ == '__main__':
    unittest.main()
