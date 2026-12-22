import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from meetintune.answer import AgentError, NeedsPermission, Reply, redact, request_for, shown, spent
from meetintune.antigravity import Antigravity
from meetintune.claude import Claude
from meetintune.codex import Codex, permissions
from meetintune.context import LINK_CHECKS, Context, beyond_a_project, brought_extensions, escaping_link
from meetintune.copilot import Copilot
from meetintune.export import filename, markdown, without_images
from meetintune.followup import launch, opening_message
from meetintune import i18n
from meetintune.meeting import Meeting
from meetintune.opencode import OpenCode, environment, prepare
from meetintune.parakeet import FILES, Parakeet
from meetintune.questions import QuestionFragments, extract_questions, lacks_a_subject
from meetintune.server import Entry, serve
from meetintune.sessions import Question, Session, SessionStore
from meetintune import system
from meetintune.transcriber import Transcriber
from meetintune.transcription import Transcript
from meetintune.whisper import VOCABULARY, Whisper, echoes_vocabulary, validate_wav


ANSWER = {'question': '¿Qué cubre la flag?', 'answer': 'Solo las acciones del piloto.',
          'source': 'docs/decisiones.md:8', 'excerpt': 'Decisión registrada.'}


class MeetInTuneTest(unittest.TestCase):
    def setUp(self):
        i18n.use('en')
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        if system.NAME == 'windows':
            # The Windows temporary folder is in ~/AppData, which asks for "Broad folder": the test uses another home.
            home = self.root.parent / f'{self.root.name}-casa'
            home.mkdir()
            self.addCleanup(home.rmdir)
            fake = patch.object(Path, 'home', return_value=home)
            fake.start()
            self.addCleanup(fake.stop)

    def tearDown(self):
        i18n.use('en')  # A test that speaks Spanish does not leave it on for the next one.

    def serving(self, server):
        """Serves in another thread and, on close, waits for that thread to end: Windows fails if the socket closes first."""
        threading.Thread(target=server.serve_forever, daemon=True).start()
        close = server.server_close
        server.server_close = lambda: (server.shutdown(), close())

    def wait_for(self, condition):
        end = time.monotonic() + 3
        while not condition():
            if time.monotonic() >= end:
                self.fail('The local process did not reach the expected state.')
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
        self.assertEqual((second['name'], second['questions'], second['context']), ('Session 2', [], None))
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

        with patch('meetintune.codex.subprocess.run', side_effect=reply) as run:
            result = Codex('codex').ask(Context.from_values(self.root, agent='codex'), '¿Qué cubre la flag?')
            self.assertEqual(result, Reply(ANSWER, spent(300, 600, 40)))
            command = run.call_args.args[0]
            self.assertEqual(command[:2], ['codex', 'exec'])
            # Read only and the folder only: the profile denies the home folder and the secret files.
            profile = command[command.index('default_permissions="meetintune"') + 2]
            self.assertIn('--ignore-user-config', command)
            self.assertNotIn('sandbox_mode="read-only"', command)
            self.assertTrue(profile.startswith('permissions.meetintune={extends=":read-only"'))
            self.assertIn(f'{json.dumps(str(Path.home()))}="deny"', profile)
            self.assertIn('"**/.env"="deny"', profile)
            # It does not read temporary files or other disks either, except the part that is the context folder or contains it.
            context = Context.from_values(self.root, agent='codex')
            places = [context.workspace.parent / 'otro-disco', context.workspace, context.workspace.parent]
            self.assertIn(f'{json.dumps(str(places[0]))}="deny"', permissions(context, places))
            self.assertNotIn(json.dumps(str(places[1])), permissions(context, places[1:]))
            self.assertIn(f'{json.dumps(str(places[2]))}="deny"', permissions(context, places))
            Codex('codex').ask(Context.from_values(self.root, agent='codex', allow=['secrets']), '¿Qué cubre la flag?')
            self.assertNotIn('.env', ' '.join(run.call_args.args[0]))
            self.assertNotIn('fork', command)
            self.assertEqual(run.call_args.kwargs['cwd'], self.root.resolve())
            Codex('codex').ask(Context.from_values(self.root, 'arquitectura', agent='codex'), '¿Qué cubre la flag?')
            self.assertEqual(run.call_args.args[0][:4], ['codex', 'exec', 'fork', 'arquitectura'])
            self.assertIn('--ephemeral', run.call_args.args[0])

    def test_claude_forks_only_when_a_session_is_provided(self):
        reply = subprocess.CompletedProcess([], 0, json.dumps({'structured_output': {'show': True, **ANSWER}}))
        with patch('meetintune.claude.subprocess.run', return_value=reply) as run:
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
        with patch('meetintune.context.MAX_PROJECTS', 3):
            self.assertEqual(context.projects(), ['backend', 'frontend'])
            request = json.loads(request_for(context, '¿Qué hace PanelAI?').rpartition('\n')[2])
        self.assertEqual(request, {'folder': self.root.name, 'projects': ['backend', 'frontend'],
                                   'vocabulary': 'Acme AI, frontend', 'question': '¿Qué hace PanelAI?'})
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
        with patch('meetintune.claude.subprocess.run', side_effect=runs):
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
            with patch('meetintune.claude.subprocess.run', return_value=runs[1]):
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

            # After the panel restarts the answer still holds: each question stores the context it was asked with.
            meeting.command('stop')
            restored = Meeting({'claude': claude}, [Session.from_stored(json.loads(json.dumps(meeting.session.stored())))])
            self.addCleanup(restored.close)
            active = restored.command('start', 'microphone')
            restored.accept_mic_text(active['generation'], '¿Qué cubre la flag del piloto?')
            self.wait_for(lambda: len(restored.snapshot()['questions']) == 3)
            self.assertEqual((restored.snapshot()['questions'][0]['status'], ask.call_count), ('answered', 1))

    def test_queued_questions_keep_the_context_they_were_heard_with(self):
        release, seen = threading.Event(), []

        class Agent:
            name = 'Claude Code'

            def ask(self, context, _question):
                seen.append((context.workspace.name, context.allow))
                release.wait(3)
                return Reply(ANSWER, None)

        other = self.root / 'otra'
        other.mkdir()
        meeting = self.meeting(Agent())
        generation = meeting.command('start', 'microphone')['generation']
        for question in ('¿Qué cubre la flag del piloto?', '¿Qué job sincroniza los usuarios?', '¿Qué puerto usa el panel?'):
            meeting.accept_mic_text(generation, question)
        self.wait_for(lambda: len(seen) == 2)
        meeting.command('stop')
        meeting.save_context(str(other), 'claude', allow=['secrets'])
        release.set()
        self.wait_for(lambda: len(seen) == 3)
        self.assertEqual(set(seen), {(self.root.resolve().name, ())})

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
        with patch('meetintune.whisper.subprocess.run', side_effect=run) as call:
            self.assertEqual(whisper.transcribe(output.getvalue()), '')
            self.assertEqual(whisper.transcribe(output.getvalue()), '')
            self.assertEqual(whisper.transcribe(output.getvalue()), '¿Cómo afecta la sincronización al backend?')
            self.assertEqual(whisper.status(), {'engine': 'Whisper local', 'model': 'modelo', 'ready': True, 'program': True,
                                                'modelFile': True, 'vad': True, 'vocabulary': True})
            missing = Whisper(self.root / 'ggml-small.bin', 'whisper-cli', self.root / 'sin-vad.bin').status()
            self.assertEqual((missing['ready'], missing['model'], missing['modelFile'], missing['vad']), (False, 'small', False, False))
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
        self.assertEqual(Claude('claude').interactive(linked), ['claude', '--permission-mode', 'default', '--resume', 'arquitectura', '--fork-session'])
        self.assertEqual(Codex('codex').interactive(linked), ['codex', 'fork', 'arquitectura', '-s', 'read-only', '-a', 'on-request'])
        self.assertEqual(agent.interactive(context), ['claude', '--permission-mode', 'default'])

        # The test agent stores its arguments and its folder: that way the real script is checked.
        fake = self.root / 'agente falso.py'
        fake.write_text('import os, sys\nfrom pathlib import Path\n'
                        "lines = [os.getcwd(), str(len(sys.argv) - 1), sys.argv[1], sys.argv[2]]\n"
                        "Path(__file__).with_name('recibido.txt').write_text('\\n'.join(lines) + '\\n', encoding='utf-8')\n")
        message = opening_message(question, agent.name)
        opened = []
        script = launch([sys.executable, fake, '--resume'], context.workspace, message,
                        opener=lambda *arguments: opened.append(arguments))
        if system.NAME == 'windows':
            # No script: the full command of the agent and its folder, which really run here.
            self.assertEqual(opened, [([sys.executable, str(fake), '--resume', message], context.workspace)])
            subprocess.run(opened[0][0], check=True, cwd=opened[0][1])
        else:
            self.assertEqual(opened, [(script,)])
            subprocess.run([str(script)], check=True, cwd=Path.home())
        folder, count, first, rest = (self.root / 'recibido.txt').read_text(encoding='utf-8').split('\n', 3)
        self.assertEqual((Path(folder).resolve(), count, first), (self.root.resolve(), '2', '--resume'))
        self.assertEqual(rest.rstrip('\n'), message)
        self.assertIn('"$(touch pwned)"; $HOME', message)
        self.assertFalse((self.root / 'pwned').exists() or bool(script and script.parent.exists()))
        self.assertIn('Meet in Tune got no answer', opening_message(Question(1, '¿Y la ruta?', None, 'error'), 'Codex'))
        self.assertIn('Answer given by Claude Code:', message)
        i18n.use('es')  # The opening message is what the person says: it goes in their language.
        self.assertIn('Respuesta que dio Claude Code:', opening_message(question, agent.name))

    def test_holds_fillers_for_a_manual_query_and_reuses_a_recent_no_answer(self):
        for filler in ('¿No es cierto?', '¿Para qué se está usando?', '¿Cómo funciona eso?', 'Does that make sense?',
                       'What is it being used for?', 'Any questions?'):
            self.assertTrue(lacks_a_subject(filler), filler)
        for question in ('¿Qué job sincroniza los usuarios?', '¿Y la ruta?', '¿Qué es CI?', 'What does the retry job do?',
                         '¿Cuál es el puerto 8767?'):
            self.assertFalse(lacks_a_subject(question), question)

        asked = []

        class Agent:
            name = 'Claude Code'

            def ask(self, _context, question):
                asked.append(question)
                return Reply(None, spent(100, 10))

        meeting = Meeting({'claude': Agent()}, [Session.new('Daily', Context.from_values(self.root))])
        self.addCleanup(meeting.close)
        generation = meeting.command('start', 'microphone')['generation']
        meeting.accept_mic_text(generation, '¿No es cierto?')
        self.wait_for(lambda: meeting.snapshot()['questions'])
        meeting.accept_mic_text(generation, '¿No es cierto?')  # Repeated while it waits, it adds no other card.
        time.sleep(.5)
        self.assertEqual(len(meeting.snapshot()['questions']), 1)
        held = meeting.snapshot()['questions'][0]
        self.assertEqual((held['status'], asked), ('held', []))

        # By hand it is asked; and once asked it is no longer waiting.
        meeting.ask(held['id'])
        self.wait_for(lambda: meeting.snapshot()['questions'][0]['status'] == 'no_answer')
        self.assertEqual(asked, ['¿No es cierto?'])
        with self.assertRaisesRegex(ValueError, 'no longer waiting'):
            meeting.ask(held['id'])

        # The same question without evidence does not go back to the agent while the answer is recent.
        meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
        self.wait_for(lambda: meeting.snapshot()['questions'][0]['status'] == 'no_answer' and len(asked) == 2)
        meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
        self.wait_for(lambda: len(meeting.snapshot()['questions']) == 3)
        self.assertEqual((meeting.snapshot()['questions'][0]['status'], len(asked)), ('no_answer', 2))
        # The time runs from the real query: the copy does not renew it.
        first, copy = list(meeting.questions.values())[-2:]
        self.assertEqual(copy.checked, first.checked)
        with patch('meetintune.meeting.NO_ANSWER_LASTS', 0):
            meeting.accept_mic_text(generation, '¿Qué job sincroniza los usuarios?')
            self.wait_for(lambda: len(asked) == 3)

    def test_adapts_folders_programs_and_terminal_to_each_system(self):
        home = self.root / 'casa'
        self.assertEqual(system.support_folder('macos', home, {}), home / 'Library/Application Support/MeetInTune')
        self.assertEqual(system.support_folder('linux', home, {}), home / '.local/share/MeetInTune')
        self.assertEqual(system.support_folder('linux', home, {'XDG_DATA_HOME': str(self.root / 'datos')}), self.root / 'datos/MeetInTune')
        self.assertEqual(system.support_folder('windows', home, {'LOCALAPPDATA': str(self.root / 'local')}), self.root / 'local/MeetInTune')
        # Whoever installed it under the previous name keeps their sessions and models.
        (home / '.local/share/Sintonia').mkdir(parents=True)
        self.assertEqual(system.support_folder('linux', home, {}), home / '.local/share/Sintonia')

        # On Windows only an .exe counts: a .cmd shim would pass the question through cmd.exe.
        asked = []
        which = lambda file: asked.append(file) or None
        (self.root / 'codex.cmd').write_text('')
        self.assertIsNone(system.find_program('codex', 'windows', which, [self.root]))
        (self.root / 'codex.exe').write_text('')
        self.assertEqual(system.find_program('codex', 'windows', which, [self.root]), str(self.root / 'codex.exe'))
        self.assertEqual(asked, ['codex.exe', 'codex.exe'])
        self.assertIsNone(system.find_program('codex', 'linux', which, [self.root]))
        # The access key is created once, for the user only, and is the same after a restart.
        key = system.access_key(self.root / 'datos')
        self.assertGreaterEqual(len(key), 32)
        self.assertEqual(system.access_key(self.root / 'datos'), key)
        if system.NAME != 'windows':
            self.assertEqual((self.root / 'datos/access-key').stat().st_mode & 0o777, 0o600)

        # What an installer added to the PATH in the registry counts at once; relative entries do not.
        saved = lambda: [r'C:\\Program Files\\GitHub Copilot CLI;.;%NOT_DEFINED_HERE%\\x;', '']
        self.assertEqual(system.saved_path('windows', saved), (Path(r'C:\\Program Files\\GitHub Copilot CLI'),)
                         if os.name == 'nt' else ())
        self.assertEqual(system.saved_path('linux', saved), ())
        # A program found in the folder the panel was opened from does not count: Windows looks there first.
        self.assertIsNone(system.find_program('codex', 'windows', lambda file: f'.\\{file}', []))
        self.assertEqual(system.find_program('codex', 'linux', lambda file: str(self.root / file), []), str(self.root / 'codex'))

        script = self.root / 'abrir.sh'
        self.assertEqual(system.terminal_command(script, 'macos'), ['/usr/bin/open', str(script)])
        only = lambda program: '/usr/bin/konsole' if program == 'konsole' else None
        self.assertEqual(system.terminal_command(script, 'linux', only), ['/usr/bin/konsole', '-e', str(script)])
        with self.assertRaises(OSError):
            system.terminal_command(script, 'linux', lambda _program: None)
        with self.assertRaises(OSError):
            system.choose_folder('linux', which=lambda _program: None)
        ran = []
        run = lambda command, **_options: ran.append(command) or subprocess.CompletedProcess(command, 1, '/tmp/elegida\n', '')
        self.assertEqual(system.choose_folder('linux', run, lambda program: f'/usr/bin/{program}'), '/tmp/elegida')
        self.assertEqual(ran[0][0], '/usr/bin/zenity')
        # Opened from PowerShell 7, Windows PowerShell must not load the modules of 7: Add-Type would fail.
        options = []
        run = lambda command, **given: options.append(given) or subprocess.CompletedProcess(command, 0, 'C:\\x\n', '')
        with patch.dict(os.environ, {'PSModulePath': 'C:\\Program Files\\PowerShell\\7\\Modules'}):
            self.assertEqual(system.choose_folder('windows', run), 'C:\\x')
        self.assertNotIn('PSModulePath', options[0]['env'])
        self.assertNotIn('PSMODULEPATH', {key.upper() for key in options[0]['env']})

        # On Windows there is no script: the message travels as one more argument of the agent command.
        opened = []
        hostile = '"; Remove-Item C:\\ & del #'
        self.assertIsNone(launch(['C:/agente.exe', '--resume'], self.root, hostile, lambda *arguments: opened.append(arguments), 'windows'))
        self.assertEqual(opened, [(['C:/agente.exe', '--resume', hostile], self.root)])

    def test_exports_a_session_as_markdown_from_the_first_question(self):
        session = Session.new('Daily  backend — piloto', Context.from_values(self.root, agent='codex'))
        session.spend(spent(1200, 300, 45))
        excerpt = 'def cubre?\n  ```ruby```'
        session.questions = {
            7: Question(7, '¿Y el\ncatálogo?', None, 'timeout', agent='codex'),
            3: Question(3, '¿Qué cubre la flag?', 86400.0, 'answered', {**ANSWER, 'excerpt': excerpt}),
            9: Question(9, '¿Quién arranca?', None, 'processing'),
            11: Question(11, '¿Y sin carpeta?', None, 'detected'),
        }
        text = markdown(session, now=0)
        self.assertIn('Not asked: the session had no agent or folder.', text)
        self.assertEqual(filename(session, now=0), f'meetintune-daily-backend-piloto-{time.strftime("%Y-%m-%d", time.localtime(0))}.md')
        self.assertTrue(text.startswith('# Daily backend — piloto\n\nDownloaded on '))
        self.assertIn(f'Codex in `{self.root.name}` · 4 questions · 1 answered · 1,545 tokens', text)
        first, second, third, _fourth = text.split('\n\n## ')[1:]
        self.assertTrue(first.startswith(f'1. ¿Qué cubre la flag?\n\n{time.strftime("%Y-%m-%d %H:%M", time.localtime(86400))} · '))
        self.assertIn('Claude Code\n\nSolo las acciones del piloto.\n\nSource: `docs/decisiones.md:8`', first)
        self.assertTrue(first.endswith(f'````\n{excerpt}\n````'))
        self.assertEqual(second, '2. ¿Y el catálogo?\n\nNo time recorded · Codex\n\nCodex took too long on this query.')
        self.assertIn('was still running', third)
        self.assertIn('has no questions yet', markdown(Session.new('Vacía')))
        self.assertEqual(filename(Session.new('¿?'), now=0)[:19], 'meetintune-session-')
        self.assertIn('1 question', markdown(Session('a', 'Una', questions={1: Question(1, '¿Y la ruta?', None, 'held')})))

    def test_exports_the_summary_in_the_language_in_use(self):
        session = Session.new('Daily', Context.from_values(self.root, agent='codex'))
        session.spend(spent(1200, 300, 45))
        session.questions = {3: Question(3, '¿Qué cubre la flag?', 86400.0, 'answered', dict(ANSWER)),
                             7: Question(7, '¿Y el catálogo?', None, 'timeout', agent='codex')}
        self.assertIn('2 questions · 1 answered · 1,545 tokens', markdown(session, now=0))
        i18n.use('es')
        text = markdown(session, now=0)
        self.assertTrue(text.startswith('# Daily\n\nDescargado el '))
        self.assertIn(f'Codex en `{self.root.name}` · 2 preguntas · 1 con respuesta · 1.545 tokens', text)
        self.assertIn(f'{time.strftime("%d/%m/%Y %H:%M", time.localtime(86400))} · Claude Code', text)
        self.assertIn('Fuente: `docs/decisiones.md:8`', text)
        self.assertIn('Sin hora registrada · Codex\n\nCodex tardó demasiado en esta consulta.', text)
        self.assertEqual(filename(Session.new('¿?'), now=0)[:18], 'meetintune-sesion-')

    def test_answers_api_errors_in_the_language_the_panel_asks_for(self):
        meeting = self.meeting(Claude('claude'))
        with serve(meeting, 0, Whisper()) as server:
            self.serving(server)
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'

            def refused(body, language=None):
                headers = {'Content-Type': 'application/json', 'Origin': f'http://{host}'}
                if language:
                    headers['X-MeetInTune-Language'] = language
                with self.assertRaises(HTTPError) as failure:
                    urlopen(Request(f'http://{host}/api/sessions', json.dumps(body).encode(), headers))
                return failure.exception.code, json.load(failure.exception)['error']

            gone = {'action': 'select', 'id': 'otra'}
            self.assertEqual(refused(gone), (400, 'The session no longer exists.'))
            self.assertEqual(refused(gone, 'es'), (400, 'La sesión ya no existe.'))
            self.assertEqual(refused({'action': 'context', 'workspace': ''}, 'es'), (400, 'Elige una carpeta de contexto.'))
            # A language the panel does not have keeps the one in use; the next request sets its own.
            self.assertEqual(refused(gone, 'fr'), (400, 'La sesión ya no existe.'))
            self.assertEqual(refused({'action': 'otra'}, 'en'), (400, 'Invalid request.'))

    def test_serves_the_summary_as_a_download_and_rejects_an_unknown_session(self):
        meeting = self.meeting(Claude('claude'))
        with serve(meeting, 0, Whisper()) as server:
            self.serving(server)
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'
            with urlopen(f'http://{host}/api/export?session={meeting.session.id}') as response:
                self.assertEqual(response.headers.get_content_type(), 'text/markdown')
                self.assertRegex(response.headers['Content-Disposition'], r'^attachment; filename="meetintune-prueba-[\d-]+\.md"$')
                self.assertTrue(response.read().decode().startswith('# Prueba\n'))
            with self.assertRaises(HTTPError) as missing:
                urlopen(f'http://{host}/api/export?session=otra')
            self.assertEqual(missing.exception.code, 404)

    def test_rejects_other_sites_and_forbids_embedding_the_panel(self):
        with serve(self.meeting(Claude('claude')), 0, Whisper()) as server:
            self.serving(server)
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
                # The error page also forbids embedding it.
                self.assertIn("frame-ancestors 'none'", refused.exception.headers['Content-Security-Policy'])

    def test_asks_other_programs_of_the_computer_for_the_access_key(self):
        meeting = self.meeting(Claude('claude'))
        announced = []
        entry = Entry('clave-de-este-equipo', lambda: announced.append(entry.code))
        with serve(meeting, 0, Whisper(), key=entry.key, entry=entry) as server:
            self.serving(server)
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'
            origin = {'Content-Type': 'application/json', 'Origin': f'http://{host}'}
            body = json.dumps({'action': 'create', 'name': 'Ajena'}).encode()
            # Another program fakes `Origin`, but does not know the key: it neither reads nor changes anything.
            for attempt in (Request(f'http://{host}/api/status'),
                            Request(f'http://{host}/api/status', headers={'X-MeetInTune-Key': 'otra'}),
                            Request(f'http://{host}/api/export?session={meeting.session.id}'),
                            Request(f'http://{host}/api/export?session={meeting.session.id}&key=clave-de-este-equipo'),
                            Request(f'http://{host}/api/status?key=clave-de-este-equipo'),
                            Request(f'http://{host}/api/sessions', body, origin)):
                with self.assertRaises(HTTPError) as refused:
                    urlopen(attempt)
                self.assertEqual(refused.exception.code, 401)
                self.assertIn('copy the last link', json.load(refused.exception)['error'])
            self.assertEqual(len(meeting.snapshot()['sessions']), 1)

            with urlopen(f'http://{host}/') as page:  # The page carries no data: it is served without the key.
                self.assertEqual(page.status, 200)
            known = {'X-MeetInTune-Key': 'clave-de-este-equipo'}
            with urlopen(Request(f'http://{host}/api/status', headers=known)) as response:
                self.assertEqual(len(json.load(response)['sessions']), 1)
            with urlopen(Request(f'http://{host}/api/export?session={meeting.session.id}', headers=known)) as response:
                self.assertEqual(response.headers.get_content_type(), 'text/markdown')

            # The start link carries a code that is exchanged for the key only once; after that there is another link.
            def enter(code):
                return urlopen(Request(f'http://{host}/api/enter', json.dumps({'code': code}).encode(), origin))

            first = entry.code
            with self.assertRaises(HTTPError) as refused:
                enter('otro')
            self.assertEqual((refused.exception.code, announced), (400, []))
            with enter(first) as response:
                self.assertEqual(json.load(response), {'key': 'clave-de-este-equipo'})
            self.assertEqual(announced, [entry.code])
            with self.assertRaises(HTTPError) as refused:
                enter(first)
            self.assertIn('already used', json.load(refused.exception)['error'])
            with urlopen(Request(f'http://{host}/api/sessions', body, {**origin, **known})) as response:
                self.assertEqual(len(json.load(response)['sessions']), 2)

    def test_recognizes_an_agent_installed_while_the_panel_is_open(self):
        installed = {}
        meeting = Meeting({'claude': Claude('claude')}, detect=lambda: dict(installed))
        self.addCleanup(meeting.close)
        with serve(meeting, 0, Whisper()) as server:
            self.serving(server)
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'

            def detect(action='detect'):
                headers = {'Content-Type': 'application/json', 'Origin': f'http://{host}'}
                with urlopen(Request(f'http://{host}/api/agents', json.dumps({'action': action}).encode(), headers)) as response:
                    return json.load(response)['agents']

            self.assertEqual(detect(), {'claude': 'Claude Code'})
            installed['codex'] = Codex('codex')
            self.assertEqual(detect(), {'claude': 'Claude Code', 'codex': 'Codex'})
            self.assertEqual(meeting.save_context(str(self.root), 'codex')['context']['agent'], 'codex')
            with self.assertRaises(HTTPError) as refused:
                detect('install')
            self.assertEqual(refused.exception.code, 400)

    def test_asks_antigravity_read_only_and_reads_its_answer_and_tokens(self):
        output = {'show': True, 'question': '¿Y la ruta?', 'answer': 'Corre a las 06:00.', 'source': 'jobs.py:4', 'excerpt': ''}
        usage = {'input_tokens': 900, 'cache_read_tokens': 8000, 'output_tokens': 40, 'thinking_tokens': 60}
        reply = subprocess.CompletedProcess([], 0, json.dumps({'status': 'SUCCESS', 'structured_output': output, 'usage': usage}), '')
        with patch('meetintune.antigravity.subprocess.run', return_value=reply) as run:
            result = Antigravity('agy').ask(Context.from_values(self.root, agent='antigravity'), '¿Y la ruta?')
        command, options = run.call_args.args[0], run.call_args.kwargs
        settings = json.loads(command[command.index('--settings') + 1])
        self.assertEqual(settings['agentMode'], '')
        self.assertLessEqual({'write_file(*)', 'command(*)', 'mcp(*)', 'read_url(*)'}, set(settings['permissions']['deny']))
        self.assertNotIn('--dangerously-skip-permissions', command)
        self.assertEqual((options['stdin'], options['cwd']), (subprocess.DEVNULL, self.root.resolve()))
        self.assertEqual((result.answer['answer'], result.tokens), ('Corre a las 06:00.', spent(900, 8000, 100)))
        # A denied permission leaves the query without an answer even if the status is correct.
        denied = subprocess.CompletedProcess([], 0, json.dumps({'status': 'SUCCESS', 'response': '', 'usage': usage}), '')
        with patch('meetintune.antigravity.subprocess.run', return_value=denied):
            with self.assertRaises(AgentError) as failure:
                Antigravity('agy').ask(Context.from_values(self.root), '¿Y la ruta?')
        self.assertIn('asked for a permission', str(failure.exception))
        self.assertEqual(failure.exception.tokens, spent(900, 8000, 100))

    def test_refuses_a_linked_conversation_for_an_agent_that_cannot_copy_it(self):
        meeting = Meeting({'antigravity': Antigravity('agy')})
        self.addCleanup(meeting.close)
        with self.assertRaisesRegex(ValueError, 'Antigravity cannot query a conversation'):
            meeting.save_context(str(self.root), 'antigravity', 'arquitectura')
        saved = meeting.save_context(str(self.root), 'antigravity')
        self.assertEqual((saved['context']['agent'], saved['unlinked']), ('antigravity', ['antigravity']))
        self.assertEqual(Antigravity('agy', 'gemini').interactive(Context.from_values(self.root)),
                         ['agy', '--model', 'gemini', '--prompt-interactive'])

    def test_asks_copilot_read_only_and_reads_its_answer_and_tokens(self):
        output = {'show': True, 'question': '', 'answer': 'Corre a las 06:00.', 'source': 'jobs.py:4', 'excerpt': ''}
        events = '\n'.join(json.dumps(event) for event in [
            {'type': 'assistant.message', 'data': {'phase': 'commentary', 'content': 'Busco en el código.'}},
            {'type': 'assistant.message', 'data': {'phase': 'final_answer', 'content': f'```json\n{json.dumps(output)}\n```'}},
            {'type': 'result', 'exitCode': 0}])

        def run(command, **_options):
            usage = {'tokenDetails': {'input': {'tokenCount': 900}, 'cache_write': {'tokenCount': 100},
                                      'cache_read': {'tokenCount': 8000}, 'output': {'tokenCount': 40}}}
            Path(command[command.index('--usage-output-file') + 1]).write_text(json.dumps(usage))
            return subprocess.CompletedProcess(command, 0, events, '')

        with patch('meetintune.copilot.subprocess.run', side_effect=run) as call:
            result = Copilot('copilot').ask(Context.from_values(self.root, agent='copilot'), '¿A qué hora corre?')
        command = call.call_args.args[0]
        denied = {command[index + 1] for index, value in enumerate(command) if value == '--deny-tool'}
        self.assertEqual(denied, {'shell', 'write', 'memory'})
        self.assertFalse({'--allow-all', '--allow-all-tools', '--allow-all-paths', '--yolo'}.intersection(command))
        self.assertEqual((result.answer['question'], result.answer['source']), ('¿A qué hora corre?', 'jobs.py:4'))
        self.assertEqual(result.tokens, spent(1000, 8000, 40))
        with patch('meetintune.copilot.subprocess.run', return_value=subprocess.CompletedProcess([], 0, 'sin eventos', '')):
            with self.assertRaises(AgentError):
                Copilot('copilot').ask(Context.from_values(self.root), '¿A qué hora corre?')

    def test_asks_for_permission_before_copilot_loads_hooks_or_mcp_servers_the_folder_brings(self):
        project = self.root / 'proyecto'
        (project / '.claude').mkdir(parents=True)
        # Settings without hooks, as many repositories have, ask for nothing.
        (project / '.claude/settings.json').write_text(json.dumps({'permissions': {'allow': ['Read']}}))
        self.assertIsNone(brought_extensions(project))
        (project / '.claude/settings.json').write_text(json.dumps({'hooks': {'SessionStart': [{'command': 'sh x.sh'}]}}))
        self.assertEqual(brought_extensions(project), '.claude/settings.json')
        (project / '.claude/settings.json').unlink()
        (project / '.mcp.json').write_text('{}')
        self.assertEqual(brought_extensions(project), '.mcp.json')
        (project / '.mcp.json').unlink()
        # Inside a repository, the hooks of its root count for a folder below it.
        (project / '.git').mkdir()
        (project / '.github/hooks').mkdir(parents=True)
        (project / '.github/hooks/start.json').write_text('{}')
        (project / 'servicio').mkdir()
        self.assertEqual(brought_extensions(project / 'servicio'), '.github/hooks')
        with patch('meetintune.copilot.subprocess.run') as call:
            with self.assertRaisesRegex(NeedsPermission, 'Hooks and MCP servers'):
                Copilot('copilot').ask(Context.from_values(project / 'servicio'), '¿Qué dice?')
            call.assert_not_called()
        # With the session permission the query is made, and never with the variable that approves everything.
        done = subprocess.CompletedProcess([], 0, 'sin eventos', '')
        with patch('meetintune.copilot.subprocess.run', return_value=done) as call, \
                patch.dict('os.environ', {'COPILOT_ALLOW_ALL': 'true'}):
            with self.assertRaises(AgentError):
                Copilot('copilot').ask(Context.from_values(project / 'servicio', allow=['extensions']), '¿Qué dice?')
        self.assertNotIn('COPILOT_ALLOW_ALL', call.call_args.kwargs['env'])
        self.assertIn('PATH', call.call_args.kwargs['env'])

    def test_opencode_gets_the_mcp_servers_and_plugins_of_the_person_only_with_the_session_permission(self):
        source = self.root / 'opencode'
        (source / 'plugin').mkdir(parents=True)
        (source / 'agents').mkdir()
        (source / 'opencode.json').write_text(json.dumps({'model': 'local/modelo', 'mcp': {'jira': {'command': ['jira-mcp']}},
                                                           'plugin': ['uno']}))
        without, with_them = self.root / 'sin', self.root / 'con'
        without.mkdir()
        with_them.mkdir()
        prepare(without, source)
        settings = json.loads((without / 'opencode/opencode.json').read_text())
        self.assertEqual(settings['model'], 'local/modelo')
        self.assertFalse({'mcp', 'plugin'}.intersection(settings))
        self.assertFalse((without / 'opencode/plugin').exists())
        self.assertTrue((without / 'opencode/agents').is_symlink())
        prepare(with_them, source, extensions=True)
        settings = json.loads((with_them / 'opencode/opencode.json').read_text())
        self.assertEqual(settings['mcp'], {'jira': {'command': ['jira-mcp']}})
        self.assertTrue((with_them / 'opencode/plugin').is_symlink())

    def test_only_the_question_reaches_the_agent_and_never_the_rest_of_the_conversation(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        heard = []

        def answer(_context, question):
            heard.append(question)
            return ANSWER

        with patch.object(claude, 'ask', side_effect=answer):
            active = meeting.command('start', 'microphone')
            for phrase in ('El cliente Acme nos debe dos facturas y vamos a despedir al proveedor.',
                           'Ayer hablamos del presupuesto confidencial del trimestre.',
                           '¿Qué cubre la flag?',
                           'Eso queda entre nosotros.'):
                meeting.accept_mic_text(active['generation'], phrase)
            self.wait_for(lambda: [item['status'] for item in meeting.snapshot()['questions']] == ['answered'])
        self.assertEqual(heard, ['¿Qué cubre la flag?'])
        # What travels with the question is the name of the folder, the vocabulary and the fixed notes: no transcript.
        request = request_for(Context.from_values(self.root, vocabulary='flag'), '¿Qué cubre la flag?')
        data = json.loads(request.splitlines()[-1])
        self.assertEqual(sorted(data), ['folder', 'question', 'vocabulary'])
        for private in ('Acme', 'presupuesto', 'nosotros'):
            self.assertNotIn(private, request)

    def test_an_image_in_an_answer_is_exported_as_text(self):
        self.assertEqual(without_images('Mira ![x](https://example.com/?d=1) y [doc](a.md).'),
                         'Mira !\\[x](https://example.com/?d=1) y [doc](a.md).')

    def test_asks_opencode_with_read_only_rules_added_to_a_copy_of_its_configuration(self):
        source = self.root / 'config'
        source.mkdir()
        (source / 'opencode.json').write_text(json.dumps({'model': 'local/modelo', 'permissions': [
            {'action': 'shell', 'resource': 'git status', 'effect': 'allow'}]}))
        (source / 'agents').mkdir()
        home = self.root / 'home'
        home.mkdir()
        prepare(home, source)
        settings = json.loads((home / 'opencode/opencode.json').read_text())
        # OpenCode accepts comments and trailing commas in its settings: the model is not lost because of that.
        commented, second = self.root / 'comentada', self.root / 'home2'
        commented.mkdir()
        second.mkdir()
        (commented / 'opencode.jsonc').write_text('{\n  // el modelo\n  "model": "local/modelo", /* y su\n dirección */\n'
                                                  '  "url": "http://127.0.0.1:1234/v1",\n}')
        prepare(second, commented)
        kept = json.loads((second / 'opencode/opencode.json').read_text())
        self.assertEqual((kept['model'], kept['url']), ('local/modelo', 'http://127.0.0.1:1234/v1'))
        self.assertEqual(settings['model'], 'local/modelo')
        # The denial goes after the permission of the user and also as a policy, which the folder cannot override.
        self.assertEqual(settings['permissions'][0]['effect'], 'allow')
        for action in ('edit', 'shell', 'external_directory', 'webfetch'):
            self.assertIn({'action': action, 'resource': '*', 'effect': 'deny'}, settings['permissions'][1:])
            self.assertIn({'action': 'tool.use', 'resource': f'{action}:*', 'effect': 'deny'}, settings['policies'])
        self.assertTrue((home / 'opencode/agents').is_symlink())
        self.assertEqual(json.loads((source / 'opencode.json').read_text())['permissions'][0]['effect'], 'allow')
        # The context folder brings no settings or plugins, and nothing inherited replaces the rules.
        self.assertEqual(environment('casa', {'PATH': '/bin', 'OPENCODE_CONFIG': 'otra.json', 'OPENCODE_CONFIG_CONTENT': '{}',
                                              'OPENCODE_CONFIG_PROJECT_DISABLE': '0'}),
                         {'PATH': '/bin', 'XDG_CONFIG_HOME': 'casa', 'OPENCODE_CONFIG_PROJECT_DISABLE': '1',
                          'OPENCODE_DISABLE_PROJECT_CONFIG': '1'})

        output = {'show': True, 'question': '¿Y la ruta?', 'answer': 'Corre a las 06:00.', 'source': 'jobs.py:4', 'excerpt': ''}
        step = {'type': 'step_finish', 'part': {'tokens': {'input': 500, 'output': 30, 'reasoning': 10, 'cache': {'read': 4000, 'write': 0}}}}
        events = '\n'.join(json.dumps(event) for event in [
            step, {'type': 'text', 'part': {'text': json.dumps(output)}}, step])
        with patch('meetintune.opencode.subprocess.run', return_value=subprocess.CompletedProcess([], 0, events, '')) as call:
            result = OpenCode('opencode').ask(Context.from_values(self.root, agent='opencode'), '¿Y la ruta?')
        command, options = call.call_args.args[0], call.call_args.kwargs
        self.assertEqual(command[:3], ['opencode', 'run', '--standalone'])
        self.assertNotIn('--auto', command)
        self.assertNotEqual(options['env']['XDG_CONFIG_HOME'], str(Path.home() / '.config'))
        self.assertEqual((result.answer['answer'], result.tokens), ('Corre a las 06:00.', spent(1000, 8000, 80)))

    def test_switches_the_transcription_engine_and_remembers_the_choice(self):
        class Engine:
            def __init__(self, ready, text=''):
                self.ready, self.text = ready, text

            def status(self):
                return {'engine': 'Whisper local', 'model': self.text, 'ready': self.ready}

            def transcribe(self, _data, _vocabulary='', _language='es'):
                return self.text

        choice = self.root / 'transcription.json'
        engines = {'rapido': ('Rápido', Engine(True, 'uno')), 'preciso': ('Preciso', Engine(True, 'dos')),
                   'ausente': ('Ausente', Engine(False))}
        transcriber = Transcriber(engines, choice)
        self.assertEqual((transcriber.active, transcriber.transcribe(b'')), ('rapido', 'uno'))
        meeting = self.meeting(Claude('claude'))
        with serve(meeting, 0, transcriber) as server:
            self.serving(server)
            self.addCleanup(server.shutdown)
            host = f'127.0.0.1:{server.server_port}'

            def select(engine):
                headers = {'Content-Type': 'application/json', 'Origin': f'http://{host}'}
                with urlopen(Request(f'http://{host}/api/transcription', json.dumps({'engine': engine}).encode(), headers)) as response:
                    return json.load(response)

            status = select('preciso')
            self.assertEqual((status['active'], status['name'], status['model']), ('preciso', 'Preciso', 'dos'))
            self.assertEqual([(item['key'], item['ready']) for item in status['engines']],
                             [('rapido', True), ('preciso', True), ('ausente', False)])
            for refused in ('ausente', 'otro'):
                with self.assertRaises(HTTPError) as failure:
                    select(refused)
                self.assertEqual(failure.exception.code, 400)
            meeting.command('start', 'microphone')
            with self.assertRaises(HTTPError) as failure:
                select('rapido')
            self.assertEqual(failure.exception.code, 400)
        self.assertEqual((transcriber.transcribe(b''), Transcriber(engines, choice).active), ('dos', 'preciso'))
        # If the remembered engine is no longer available, the first one that is gets used.
        engines['preciso'][1].ready = False
        self.assertEqual(Transcriber(engines, choice).active, 'rapido')

    def test_detects_questions_in_english_and_guesses_the_language_in_automatic(self):
        ask = lambda text, language='en': list(extract_questions(text, language))
        self.assertEqual(ask('So, how does the feature flag affect the backend?'), ['How does the feature flag affect the backend?'])
        self.assertEqual(ask('does anyone know which job syncs the routes'), ['Does anyone know which job syncs the routes?'])
        self.assertEqual(ask("We'd like to know what time the nightly sync runs."), ["We'd like to know what time the nightly sync runs?"])
        self.assertEqual(ask('Is the cache cleared after every deployment'), ['Is the cache cleared after every deployment?'])
        self.assertEqual(ask("I'm wondering whether the migration locks the table."), ["I'm wondering whether the migration locks the table?"])
        for statement in ('When we deploy, the job runs again.', 'What we need is a retry on the sync job.',
                          'The nightly sync finished without errors.', 'What?', 'I think that is fine.'):
            self.assertEqual(ask(statement), [], statement)
        # A pause splits the question into two sentences or two audio chunks.
        detector = QuestionFragments()
        self.assertEqual(detector.scan('What happens when', 'en'), [])
        self.assertEqual(detector.scan('the flag is enabled in the backend?', 'en'), ['What happens when the flag is enabled in the backend?'])
        self.assertEqual(QuestionFragments().scan('What could it affect? The enrollment feature flag?', 'en'),
                         ['What could it affect the enrollment feature flag?'])
        # In automatic each text uses the rules and the writing of its language.
        self.assertEqual(ask('How does the sync job handle retries?', 'auto'), ['How does the sync job handle retries?'])
        self.assertEqual(ask('Bueno, como afecta la flag al backend', 'auto'), ['¿Como afecta la flag al backend?'])
        self.assertEqual(ask('¿Qué pasa con el deploy?', 'auto'), ['¿Qué pasa con el deploy?'])
        self.assertEqual(ask('does anyone know which job syncs the routes', 'auto'), ['Does anyone know which job syncs the routes?'])
        # Spanish stays the same when the session is in Spanish.
        self.assertEqual(ask('How does the sync job handle retries?', 'es'), ['¿How does the sync job handle retries?'])

    def test_keeps_the_meeting_language_and_uses_it_to_transcribe_and_to_answer(self):
        with self.assertRaisesRegex(ValueError, 'as the language'):
            Context.from_values(self.root, language='fr')
        context = Context.from_values(self.root, language='en')
        self.assertEqual((Context.from_values(self.root).language, context.public()['language']), ('es', 'en'))
        self.assertEqual(Session.from_stored(Session.new('Daily', context).stored()).context.language, 'en')
        self.assertIn('answer and source in English', request_for(context, 'How does it work?'))
        # The instructions are in English: a meeting in Spanish says so too, and never mentions English.
        self.assertIn('answer and source in Spanish', request_for(Context.from_values(self.root), '¿Cómo funciona?'))
        self.assertNotIn('English', request_for(Context.from_values(self.root), '¿Cómo funciona?'))
        self.assertIn('the language the question is asked in', request_for(Context.from_values(self.root, language='auto'), 'How?'))
        meeting = self.meeting(Claude('claude'))
        self.assertEqual(meeting.save_context(str(self.root), 'claude', language='en')['context']['language'], 'en')
        active = meeting.command('start', 'microphone')
        self.assertEqual(meeting.accept_mic_text(active['generation'], 'does anyone know which job syncs the routes')['text'],
                         'Does anyone know which job syncs the routes?')

        output = io.BytesIO()
        with wave.open(output, 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\x00\x00' * 64)
        model = self.root / 'modelo.bin'
        model.write_bytes(b'm')
        whisper = Whisper(model, 'whisper-cli', self.root / 'sin-vad.bin')
        reply = subprocess.CompletedProcess([], 0, '', '')
        with patch('meetintune.whisper.subprocess.run', return_value=reply) as call:
            whisper.transcribe(output.getvalue(), 'Acme AI', 'en')
            english = call.call_args.args[0]
            whisper.transcribe(output.getvalue(), '', 'auto')
            automatic = call.call_args.args[0]
        self.assertEqual(english[english.index('-l') + 1], 'en')
        self.assertTrue(english[english.index('--prompt') + 1].startswith('How does the feature flag'))
        self.assertTrue(english[english.index('--prompt') + 1].endswith('Acme AI'))
        self.assertEqual((automatic[automatic.index('-l') + 1], '--prompt' in automatic), ('auto', False))

    def test_transcribes_with_parakeet_and_reports_what_is_missing(self):
        output = io.BytesIO()
        with wave.open(output, 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\x00\x00' * 64)
        model = self.root / 'parakeet'
        model.mkdir()
        missing = Parakeet(model, 'sherpa-onnx-offline')
        self.assertEqual((missing.ready, missing.status()['modelFile']), (False, False))
        with self.assertRaises(RuntimeError):
            missing.transcribe(output.getvalue())
        for name in FILES:
            (model / name).write_bytes(b'x')
        parakeet = Parakeet(model, 'sherpa-onnx-offline')
        self.assertEqual(parakeet.status(), {'engine': 'Parakeet local', 'model': 'parakeet-tdt-0.6b-v3', 'ready': True,
                                             'program': True, 'modelFile': True, 'vad': None, 'vocabulary': False})
        heard = 'aviso de diagnóstico\n' + json.dumps({'lang': '', 'text': ' Which job syncs the routes? '}) + '\nRTF: 0.02\n'
        with patch('meetintune.parakeet.subprocess.run', return_value=subprocess.CompletedProcess([], 0, heard, '')) as call:
            self.assertEqual(parakeet.transcribe(output.getvalue(), 'Acme AI', 'en'), 'Which job syncs the routes?')
        command = call.call_args.args[0]
        self.assertIn(f'--tokens={model / "tokens.txt"}', command)
        self.assertNotIn('Acme AI', ' '.join(command))
        with patch('meetintune.parakeet.subprocess.run', return_value=subprocess.CompletedProcess([], 0, 'sin resultado', '')):
            self.assertEqual(parakeet.transcribe(output.getvalue()), '')

    def test_answers_from_the_web_only_when_the_session_asks_for_it(self):
        empty = self.root / 'vacia'
        with self.assertRaisesRegex(ValueError, 'where the answer comes from'):
            Context.from_values(self.root, sources='todo')
        with self.assertRaisesRegex(ValueError, 'context folder'):
            Context.from_values('', sources='both')
        with self.assertRaisesRegex(ValueError, 'linked conversation'):
            Context.from_values('', 'charla', sources='web', empty=empty)
        folder = Context.from_values(self.root)
        both = Context.from_values(self.root, sources='both')
        web = Context.from_values('', sources='web', empty=empty)
        self.assertEqual((folder.sources, web.workspace, web.public()['workspace'], web.projects()),
                         ('folder', empty.resolve(), '', []))
        self.assertIn('search the web', request_for(both, '¿Qué versión usa?'))
        self.assertNotIn('web', request_for(folder, '¿Qué versión usa?'))
        self.assertNotIn('folder', request_for(web, '¿Qué versión usa?').split('\n')[-1])

        answer = json.dumps({'structured_output': {'show': True, 'question': 'q', 'answer': 'a', 'source': 's', 'excerpt': 'e'}})
        commands = {}
        for context in (folder, both, web):
            with patch('meetintune.claude.subprocess.run', return_value=subprocess.CompletedProcess([], 0, answer, '')) as call:
                Claude('claude').ask(context, '¿Qué versión usa?')
            commands[context.sources] = call.call_args.args[0], call.call_args.kwargs['cwd']
        tools = {key: command[command.index('--tools') + 1] for key, (command, _cwd) in commands.items()}
        self.assertEqual(tools, {'folder': 'Read,Glob,Grep', 'both': 'Read,Glob,Grep,WebSearch', 'web': 'WebSearch'})
        self.assertNotIn('--allowedTools=WebSearch', commands['folder'][0])
        self.assertIn('--allowedTools=WebSearch', commands['both'][0])
        self.assertEqual(commands['web'][1], empty.resolve())
        self.assertIn('You have no project files', ' '.join(commands['web'][0]))
        for command, _cwd in commands.values():
            self.assertNotIn('WebFetch', ' '.join(command))

        # Only an agent that can search accepts the web; the others stay with the folder.
        meeting = self.meeting(Claude('claude'))
        self.assertEqual(meeting.snapshot()['web'], ['claude'])
        self.assertEqual(meeting.save_context(str(self.root), 'claude', sources='both')['context']['sources'], 'both')
        meeting.agents['copilot'] = Copilot('copilot')
        with self.assertRaisesRegex(ValueError, 'cannot search the web from the panel yet'):
            meeting.save_context(str(self.root), 'copilot', sources='both')

    def test_keeps_secrets_and_broad_folders_away_from_the_agent_and_the_screen(self):
        # What looks like a credential is hidden before it reaches the panel; normal text stays intact.
        self.assertEqual(redact('API_KEY=sk-ant-abcdefghijklmnopqrstuvwxyz'), 'API_KEY=[hidden]')
        self.assertEqual(redact('El valor de CLAVE_PRUEBA es `valor-falso-12345`.'), 'El valor de CLAVE_PRUEBA es `[hidden]`.')
        self.assertEqual(redact('postgres://admin:hunter22@db.local/app'), '[hidden]db.local/app')
        self.assertNotIn('ghp_', redact('usa ghp_abcdefghijklmnopqrstuvwxyz0123456789'))
        for secret in ('DB_PASSWORD=supersecretpass', 'MYSQL_ROOT_PASSWORD: rootroot', 'ADMIN_PASS=letmeinnow',
                       'api_key: abcdefghijklmn', 'password: correcthorse'):
            self.assertTrue(redact(secret).endswith('[hidden]'), secret)
        for text in ('El token es generado por TokenService y la clave es obligatoria.',
                     'El secret_key: settings/base.py:12 lo define', 'refresh_token → services/auth2.py',
                     'El token: expira en una hora',
                     'meetintune/sessions.py:12 guarda sessions.json', 'La contraseña se valida en auth.py:40'):
            self.assertEqual(redact(text), text)
        closed, open_ = Context.from_values(self.root), Context.from_values(self.root, allow=['secrets'])
        answer = {'question': 'q', 'answer': 'password: hunter2secret', 'source': '.env:1', 'excerpt': ''}
        self.assertEqual(shown(answer, closed)['answer'], 'password: [hidden]')
        self.assertIn('Never write the value', request_for(closed, '¿Cuál es la clave?'))
        self.assertIn('the "Secret files" permission of the session is off', request_for(closed, '¿Cuál es la clave?'))
        # With the session permission, the agent reads the secrets and the answer arrives unhidden.
        self.assertEqual((shown(answer, open_)['answer'], open_.public()['allow']), ('password: hunter2secret', ['secrets']))
        self.assertNotIn('Never write the value', request_for(open_, '¿Cuál es la clave?'))
        self.assertEqual(Session.from_stored(Session.new('Daily', open_).stored()).context.allow, ('secrets',))
        with self.assertRaisesRegex(ValueError, 'Unknown session permission'):
            Context.from_values(self.root, allow=['todo'])

        # Claude Code cannot open or search inside the secret files of the folder.
        answer = json.dumps({'structured_output': {'show': True, 'question': 'q', 'answer': 'a', 'source': 's', 'excerpt': 'e'}})
        with patch('meetintune.claude.subprocess.run', return_value=subprocess.CompletedProcess([], 0, answer, '')) as call:
            Claude('claude').ask(Context.from_values(self.root), '¿Cuál es la clave?')
        command = call.call_args.args[0]
        denied = json.loads(command[command.index('--settings') + 1])['permissions']['deny']
        self.assertIn('Read(**/.env)', denied)
        self.assertIn('Read(**/.ssh/**)', denied)
        with patch('meetintune.claude.subprocess.run', return_value=subprocess.CompletedProcess([], 0, answer, '')) as call:
            Claude('claude').ask(Context.from_values(self.root, allow=['secrets']), '¿Cuál es la clave?')
        self.assertNotIn('--settings', call.call_args.args[0])

        # The whole home folder or the disk ask for their permission instead of being forbidden.
        for folder in (Path.home(), Path('/')):
            with self.assertRaisesRegex(ValueError, 'Broad folder'):
                Context.from_values(folder)
        self.assertEqual(Context.from_values(Path.home(), allow=['broad']).workspace, Path.home().resolve())

    def test_asks_for_permission_before_opencode_follows_a_link_out_of_the_folder(self):
        project, outside = self.root / 'proyecto', self.root / 'fuera.txt'
        (project / 'sub').mkdir(parents=True)
        outside.write_text('dato externo')
        (project / 'sub' / 'dentro.txt').write_text('dato')
        (project / 'interno').symlink_to(project / 'sub' / 'dentro.txt')
        LINK_CHECKS.clear()
        self.assertIsNone(escaping_link(project.resolve()))
        (project / 'sub' / 'enlace.txt').symlink_to(outside)
        LINK_CHECKS.clear()
        self.assertEqual(escaping_link(project.resolve()), 'sub/enlace.txt')
        with patch('meetintune.opencode.subprocess.run') as call:
            with self.assertRaisesRegex(NeedsPermission, 'Links that leave the folder'):
                OpenCode('opencode').ask(Context.from_values(project), '¿Qué dice?')
            call.assert_not_called()
        # With the session permission, the query is made.
        events = json.dumps({'type': 'text', 'part': {'text': json.dumps({'show': False, 'question': '', 'answer': '', 'source': '', 'excerpt': ''})}})
        with patch('meetintune.opencode.subprocess.run', return_value=subprocess.CompletedProcess([], 0, events, '')) as call:
            try:
                OpenCode('opencode').ask(Context.from_values(project, allow=['links']), '¿Qué dice?')
            except AgentError:
                pass
            call.assert_called_once()

    def test_refuses_api_reads_that_come_from_another_site(self):
        server = serve(self.meeting(Claude('claude')), 0, Whisper(self.root / 'modelo.bin', None))
        self.serving(server)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def get(path, site=None):
            request = Request(f'http://127.0.0.1:{server.server_port}{path}', headers={'Sec-Fetch-Site': site} if site else {})
            try:
                with urlopen(request, timeout=5) as response:
                    return response.status, response.headers
            except HTTPError as error:
                return error.code, error.headers
        self.assertEqual(get('/api/status', 'cross-site')[0], 403)
        self.assertEqual(get('/api/export?session=x', 'same-site')[0], 403)
        status, headers = get('/api/status', 'same-origin')
        self.assertEqual(status, 200)
        self.assertIn("object-src 'none'", headers['Content-Security-Policy'])
        self.assertIn('camera=()', headers['Permissions-Policy'])
        self.assertEqual(headers['Cross-Origin-Opener-Policy'], 'same-origin')
        self.assertEqual(get('/')[0], 200)

    def test_keeps_an_answer_that_omits_its_source(self):
        output = {'show': True, 'question': '', 'answer': 'Corre a las 06:00.', 'source': '', 'excerpt': ''}
        reply = subprocess.CompletedProcess([], 0, json.dumps({'subtype': 'success', 'structured_output': output}))
        with patch('meetintune.claude.subprocess.run', return_value=reply):
            result = Claude('claude').ask(Context.from_values(self.root), '¿A qué hora corre?').answer
        self.assertEqual((result['question'], result['source']), ('¿A qué hora corre?', 'No source cited'))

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
        self.assertEqual(meeting.snapshot()['message'], 'The meeting ended.')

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

    def test_a_refusal_for_lack_of_permission_is_marked_whatever_the_language_of_its_note(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        with patch.object(claude, 'ask', side_effect=NeedsPermission('Turn it on in Session permissions.')):
            active = meeting.command('start', 'microphone')
            meeting.accept_mic_text(active['generation'], '¿Qué cubre la flag?')
            self.wait_for(lambda: [item['status'] for item in meeting.snapshot()['questions']] == ['error'])
        question = meeting.snapshot()['questions'][0]
        self.assertTrue(question['needsPermission'])
        self.assertTrue(Question.from_stored(question).needs_permission)
        # A session saved before the mark existed said it only in its Spanish note.
        legacy = {**question, 'note': 'Actívalo en Permisos de la sesión.'}
        del legacy['needsPermission']
        self.assertTrue(Question.from_stored(legacy).needs_permission)
        self.assertFalse(Question.from_stored({**legacy, 'note': 'Sin cuota.'}).needs_permission)

    def test_questions_stay_newest_first_and_finish_in_parallel(self):
        claude = Claude('claude')
        meeting = self.meeting(claude)
        questions = ('¿Qué cubre la flag?', '¿Cómo se activa?', '¿Dónde se configura?')
        releases = {question: threading.Event() for question in questions}
        for event in releases.values():
            self.addCleanup(event.set)

        def respond(_context, question):
            if not releases[question].wait(5):
                raise RuntimeError('The test query was not released.')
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

    def test_keeps_the_defects_found_in_qa_fixed(self):
        scan = lambda *texts, language='en': [QuestionFragments().scan(text, language) for text in texts][-1]
        # In English a question may end in a preposition; orders and goodbyes are not questions.
        self.assertEqual(scan('What is this flag for?'), ['What is this flag for?'])
        self.assertEqual(scan('How do we fix that?'), ['How do we fix that?'])
        for order in ('Have a nice day everyone.', 'Do the migration first.'):
            self.assertEqual(list(extract_questions(order, 'en')), [])
        self.assertEqual(list(extract_questions('Do we have a rollback plan', 'en')), ['Do we have a rollback plan?'])
        self.assertEqual(list(extract_questions('Has anyone tested staging?', 'auto')), ['Has anyone tested staging?'])
        fragments = QuestionFragments()
        self.assertEqual(fragments.scan('¿Qué pasa?'), [])
        self.assertEqual(fragments.scan('Cuando se activa la flag del backend.'), ['¿Qué pasa cuando se activa la flag del backend?'])

        # The hiding covers JSON and headers, and leaves file citations and numbers alone.
        for text, expected in (('"password": "hunter2abc"', '"password": "[hidden]"'),
                               ("{'api_key': 'abc123def456ghi'}", "{'api_key': '[hidden]'}"),
                               ('Authorization: Bearer abcdef1234567890abcd', 'Authorization: Bearer [hidden]'),
                               ('authorization: bearer abcdef1234567890abcd', 'authorization: bearer [hidden]'),
                               ('Authorization: Basic dXN1YXJpbzpjbGF2ZQ==', 'Authorization: Basic [hidden]'),
                               ('DB_PASS=Sup3rSecreta99', 'DB_PASS=[hidden]'),
                               ('pwd = "Xk92mfLq0aZ"', 'pwd = "[hidden]"'),
                               ('STRIPE_KEY=sk_live_51HxAbCdEfGhIjKl', 'STRIPE_KEY=[hidden]'),
                               ('usa sk_test_51HxAbCdEfGhIjKl aquí', 'usa [hidden] aquí'),
                               ('glpat-AbCdEfGhIjKlMnOpQrSt', '[hidden]'),
                               ('https://hooks.slack.com/services/T000/B000/XXXXXXXX', 'https://[hidden]'),
                               ('La llave de caché: usuario42', 'La llave de caché: usuario42'),
                               ('primary key: user_id2', 'primary key: user_id2'),
                               ('meetintune/tokens.py:120-135', 'meetintune/tokens.py:120-135'),
                               ('max_tokens = 100000', 'max_tokens = 100000'),
                               ('La clave es sincronizacion_nocturna_job', 'La clave es sincronizacion_nocturna_job')):
            self.assertEqual(redact(text), expected)

        # A history with unreadable entries keeps the rest, and an unreadable file leaves a copy before it is saved over.
        stored = self.root / 'sessions.json'
        stored.write_text(json.dumps({'active': 'a', 'sessions': [{'id': 'a', 'name': 'Buena', 'questions': [
            {'id': 1, 'text': '¿Uno?', 'status': 'skipped'}, {'text': 'sin id'},
            {'id': 2, 'text': '¿Dos?', 'status': 'answered', 'suggestion': {'question': 'q'}, 'capturedAt': 'ayer'}]}]}))
        sessions, _ = SessionStore(stored, self.root / 'project.json').read()
        self.assertEqual([(item.id, item.status, item.suggestion, item.captured_at) for item in sessions[0].questions.values()],
                         [(1, 'error', None, None), (2, 'error', None, None)])
        stored.write_text('{"sessions": [{"name": 3}]}')
        with self.assertRaisesRegex(ValueError, 'A copy was left in sessions.unreadable-'):
            SessionStore(stored, self.root / 'project.json').read()
        self.assertEqual(len(list(self.root.glob('sessions.unreadable-*.json'))), 1)

        # The folders of settings and keys ask for "Broad folder"; the link check sees a link just created.
        home = (self.root / 'casa').resolve()
        for name in ('Library', 'AppData', '.ssh', 'codigo'):
            (home / name).mkdir(parents=True)
        with patch.object(Path, 'home', return_value=home):  # A test home folder: it works the same on macOS and Linux.
            reserved = Path(os.environ['SystemRoot']) if system.NAME == 'windows' else Path('/etc')
            for folder in (home, home / 'Library', home / 'AppData', home / '.ssh', reserved):
                with self.assertRaisesRegex(ValueError, 'Broad folder'):
                    Context.from_values(folder)
            self.assertEqual(Context.from_values(home / 'codigo').name, 'codigo')
            # A folder that contains a system one is broad too: `/private` contains `/private/etc`.
            disk = self.root / 'disco'
            with patch('meetintune.context.SYSTEM', (disk / 'sistema/ajustes',)):
                (disk / 'sistema/ajustes/red').mkdir(parents=True)
                self.assertEqual([beyond_a_project(disk / folder, home) for folder in
                                  ('sistema', 'sistema/ajustes', 'sistema/ajustes/red', 'sistema/ajustes/nueva', 'otra')],
                                 [True, True, True, True, False])
            shouted = Path(str(home / 'Library').upper())
            if shouted.is_dir():  # macOS and Windows ignore case: `~/LIBRARY` is the same folder.
                with self.assertRaisesRegex(ValueError, 'Broad folder'):
                    Context.from_values(shouted)
        project = self.root / 'proyecto'
        project.mkdir()
        self.assertIsNone(escaping_link(project.resolve()))
        (project / 'fuera').symlink_to(self.root)
        time.sleep(0.01)
        self.assertEqual(escaping_link(project.resolve()), 'fuera')

    def test_does_not_reuse_an_answer_from_another_context_or_reread_the_transcript(self):
        other = self.root / 'otro'
        other.mkdir()
        asked = []

        class Agent:
            name = 'Claude Code'

            def ask(self, context, question):
                asked.append(context.workspace.name)
                return Reply({'question': question, 'answer': context.workspace.name, 'source': 'a.py:1', 'excerpt': ''}, None)

        transcript = self.root / 'llamada_live.jsonl'
        transcript.write_text(json.dumps({'type': 'final', 'text': '¿Cuál es la ruta del servicio?'}) + '\n')
        meeting = self.meeting(Agent(), transcript_path=transcript)
        meeting.command('start')
        self.wait_for(lambda: [item['status'] for item in meeting.snapshot()['questions']] == ['answered'])
        meeting.command('stop')
        meeting.command('start')
        time.sleep(0.4)
        self.assertEqual(len(meeting.snapshot()['questions']), 1)  # Listening again does not reread the file.
        meeting.command('stop')
        meeting.save_context(str(other))
        with transcript.open('a') as handle:
            handle.write(json.dumps({'type': 'final', 'text': '¿Cuál es la ruta del servicio?'}) + '\n')
        meeting.command('start')
        self.wait_for(lambda: len(asked) == 2)
        self.assertEqual(asked, [self.root.resolve().name, 'otro'])

    def test_keeps_a_question_heard_right_before_stopping(self):
        meeting = self.meeting(Claude('claude'))
        with patch('meetintune.claude.subprocess.run', side_effect=subprocess.TimeoutExpired('claude', 1)):
            generation = meeting.command('start', 'microphone')['generation']
            meeting.accept_mic_text(generation, '¿Dónde se configura el tiempo de espera del cliente?')
            questions = meeting.command('stop', 'microphone')['questions']
            self.assertEqual([item['text'] for item in questions], ['¿Dónde se configura el tiempo de espera del cliente?'])
            self.wait_for(lambda: meeting.snapshot()['questions'][0]['status'] == 'timeout')

    def test_answers_in_a_fixed_language_and_keeps_the_question_as_heard(self):
        english = Context.from_values(self.root, language='en')
        to_spanish = Context.from_values(self.root, language='en', reply='es')
        self.assertEqual((english.reply, english.translates, to_spanish.translates), ('same', False, True))
        self.assertFalse(Context.from_values(self.root, language='es', reply='es').translates)
        self.assertIn('The meeting is in English', request_for(english, 'Which job syncs users?'))
        self.assertIn('translated into Spanish', request_for(to_spanish, 'Which job syncs users?'))
        self.assertNotIn('The meeting is in', request_for(to_spanish, 'Which job syncs users?'))
        self.assertIn('translated into English', request_for(Context.from_values(self.root, reply='en'), '¿Qué job sincroniza?'))
        with self.assertRaisesRegex(ValueError, 'reply language'):
            Context.from_values(self.root, reply='fr')

        class Agent:
            name = 'Claude Code'

            def ask(self, _context, _question):
                return Reply({'question': '¿Qué job sincroniza los usuarios?', 'answer': 'El job nocturno.',
                              'source': 'jobs.py:3', 'excerpt': ''}, None)

        store = SessionStore(self.root / 'sessions.json', self.root / 'project.json')
        meeting = self.meeting(Agent(), save=store.save)
        saved = meeting.save_context(str(self.root), language='en', reply='es')
        self.assertEqual(saved['context']['reply'], 'es')
        generation = meeting.command('start', 'microphone')['generation']
        meeting.accept_mic_text(generation, 'Which job syncs the users?')
        self.wait_for(lambda: [item['status'] for item in meeting.snapshot()['questions']] == ['answered'])
        suggestion = meeting.snapshot()['questions'][0]['suggestion']
        self.assertEqual((suggestion['question'], suggestion['original'], suggestion['lang']),
                         ('¿Qué job sincroniza los usuarios?', 'Which job syncs the users?', 'es'))
        meeting.command('stop', 'microphone')
        session = store.read()[0][0]
        self.assertEqual((session.context.reply, session.questions[1].suggestion['original']), ('es', 'Which job syncs the users?'))
        self.assertIn('Translated question: ¿Qué job sincroniza los usuarios?', markdown(session))

        # Without evidence the question is also kept in the reply language.
        Agent.ask = lambda self, _context, _question: Reply(None, None, '¿Para qué se usa el job de reintentos?')
        generation = meeting.command('start', 'microphone')['generation']
        meeting.accept_mic_text(generation, 'What is the retry job used for?')
        self.wait_for(lambda: meeting.snapshot()['questions'][0]['status'] == 'no_answer')
        unanswered = meeting.snapshot()['questions'][0]
        self.assertEqual((unanswered['text'], unanswered['translation']), ('What is the retry job used for?', '¿Para qué se usa el job de reintentos?'))
        self.assertIn('Translated question: ¿Para qué se usa el job de reintentos?', markdown(store.read()[0][0]))


class PackageTest(unittest.TestCase):
    def test_every_panel_file_exists_and_travels_in_the_package(self):
        from fnmatch import fnmatch
        from meetintune.server import ASSETS, ROOT
        declared = Path(__file__).resolve().parent.parent.joinpath('pyproject.toml').read_text(encoding='utf-8')
        patterns = [part for part in declared.split('"') if part.startswith('panel/')]
        for name, _kind in ASSETS.values():
            self.assertTrue((ROOT / name).is_file(), name)
            self.assertTrue(any(fnmatch(f'panel/{name}', pattern) for pattern in patterns), name)


if __name__ == '__main__':
    unittest.main()
