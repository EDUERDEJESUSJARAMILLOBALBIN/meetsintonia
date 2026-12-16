import subprocess
import sys
import threading
import time
from collections import deque

from . import system
from .answer import NeedsPermission, Reply, redact, shown
from .context import Context
from .export import filename, markdown
from .questions import QuestionFragments, extract_questions, lacks_a_subject
from .whisper import plain
from .sessions import Question, Session, clean_name
from .transcription import Capture, Transcript


# Sin carpeta no hay agente que consulte: las preguntas se detectan y quedan sin respuesta.
NO_AGENT = ('El agente de esta sesión no está instalado en este equipo. Las preguntas se detectan, pero no se '
            'responden: elige otro agente y guarda el contexto.')
NO_CONTEXT = ('Esta sesión no tiene contexto guardado: las preguntas se detectan pero no se responden. '
              'Detén la escucha, elige una carpeta o «Solo web», y guarda la sesión.')


# Segundos durante los que un «sin evidencia» se reutiliza para la misma pregunta en el mismo contexto.
NO_ANSWER_LASTS = 600

class Meeting:
    """Estado de la escucha y de las sesiones. Cada sesión conserva su contexto y su historial."""

    def __init__(self, agents, sessions=(), active=None, save=None, transcript_path=None,
                 auto_capture=False, detect=None):
        self.agents = agents or {}
        self.detect = detect
        self.sessions = {session.id: session for session in sessions}
        if not self.sessions:
            session = Session.new('Sesión 1')
            self.sessions[session.id] = session
        self.session = self.sessions.get(active) or next(reversed(self.sessions.values()))
        self.save = save
        self.transcript_path = transcript_path
        self.capture = Capture(auto_capture)
        self.lock = threading.Lock()
        self.closed = threading.Event()
        self.state = 'idle'
        self.source = 'meeting'
        self.message = ''
        self.last_text = ''
        self.seconds = 0.0
        self.started = 0.0
        self.generation = 0
        self.transcript = None
        self.file_transcript = None
        self.inbox = deque(maxlen=24)
        self.mic_questions = QuestionFragments()
        self.pending = deque()
        self.reviewing = set()
        self.next_question = 1 + max((key for session in self.sessions.values() for key in session.questions),
                                     default=0)
        self.worker = threading.Thread(target=self.follow, daemon=True)
        self.worker.start()

    @property
    def context(self):
        return self.session.context

    @property
    def questions(self):
        return self.session.questions

    def snapshot(self):
        with self.lock:
            return self.snapshot_locked()

    def snapshot_locked(self):
        seconds = self.seconds
        if self.state == 'running':
            seconds += time.monotonic() - self.started
        context = self.context.public() if self.context else None
        return {'live': context is not None, 'context': context, 'state': self.state,
                'generation': self.generation, 'seconds': seconds, 'input': self.source,
                'processing': bool(self.reviewing.intersection(self.questions)),
                'lastText': self.last_text, 'message': self.message,
                'questions': [self.questions[key].public() for key in reversed(self.questions)],
                'session': self.session.id, 'name': self.session.name,
                'sessions': [session.summary() for session in self.sessions.values()],
                'agents': {key: agent.name for key, agent in self.agents.items()},
                'unlinked': [key for key, agent in self.agents.items() if not getattr(agent, 'links', True)],
                'web': [key for key, agent in self.agents.items() if getattr(agent, 'web', False)],
                'system': system.NAME, 'arch': system.ARCH,
                'transcriber': bool(self.transcript_path or self.capture.automatic)}

    @property
    def language(self):
        return self.context.language if self.context else 'es'

    def detect_agents(self):
        """Busca de nuevo los agentes, para reconocer uno recién instalado sin reiniciar el panel."""
        found = self.detect() if self.detect else {}
        with self.lock:
            # Un agente ya detectado se conserva: puede tener una consulta en curso.
            self.agents = {**found, **self.agents}
        return self.snapshot()

    def create_session(self, name=None):
        with self.lock:
            self.require_idle_locked()
            number = len(self.sessions) + 1
            names = {session.name for session in self.sessions.values()}
            while not name and f'Sesión {number}' in names:
                number += 1
            session = Session.new(name or f'Sesión {number}')
            self.sessions[session.id] = session
            self.activate_locked(session)
            return self.snapshot_locked()

    def select_session(self, session_id):
        with self.lock:
            self.require_idle_locked()
            if session_id not in self.sessions:
                raise ValueError('La sesión ya no existe.')
            self.activate_locked(self.sessions[session_id])
            return self.snapshot_locked()

    def rename_session(self, session_id, name):
        with self.lock:
            if session_id not in self.sessions:
                raise ValueError('La sesión ya no existe.')
            self.sessions[session_id].name = clean_name(name)
            self.persist_locked()
            return self.snapshot_locked()

    def save_context(self, workspace, agent=None, agent_session=None, vocabulary=None, language=None, sources=None,
                     allow=None, reply=None):
        with self.lock:
            self.require_idle_locked()
            context = Context.from_values(workspace, agent_session, agent=agent, vocabulary=vocabulary,
                                          language=language, sources=sources, allow=allow, reply=reply)
            if context.agent not in self.agents:
                raise ValueError('Ese agente no está instalado en este equipo.')
            agent = self.agents[context.agent]
            if context.session and not getattr(agent, 'links', True):
                raise ValueError(f'{agent.name} no puede consultar una conversación sin modificarla. '
                                 'Deja vacía la conversación vinculada.')
            if context.sources != 'folder' and not getattr(agent, 'web', False):
                raise ValueError(f'{agent.name} todavía no puede buscar en la web desde el panel. '
                                 'Elige «Solo carpeta» u otro agente.')
            self.session.context = context
            self.message = ''
            self.persist_locked()
            return self.snapshot_locked()

    def delete_session(self, session_id):
        with self.lock:
            self.require_idle_locked()
            session = self.sessions.pop(session_id, None)
            if not session:
                raise ValueError('La sesión ya no existe.')
            self.pending = deque(item for item in self.pending if item[1] is not session)
            if not self.sessions:
                replacement = Session.new('Sesión 1')
                self.sessions[replacement.id] = replacement
            if session is self.session:
                self.activate_locked(next(reversed(self.sessions.values())))
            else:
                self.persist_locked()
            return self.snapshot_locked()

    def delete_question(self, question_id):
        with self.lock:
            question = self.questions.pop(question_id, None)
            if question:
                self.pending = deque(item for item in self.pending if item[0] is not question)
                self.persist_locked()
            return self.snapshot_locked()

    def export(self, session_id):
        """Devuelve el nombre de archivo y el resumen en Markdown de una sesión."""
        with self.lock:
            session = self.sessions.get(session_id)
            if not session:
                raise ValueError('La sesión ya no existe.')
            return filename(session), markdown(session)

    def ask(self, question_id):
        """Consulta a mano una pregunta que el panel dejó sin consultar."""
        with self.lock:
            question = self.questions.get(question_id)
            if not question or question.status not in ('held', 'detected'):
                raise ValueError('Esa pregunta ya no está pendiente de consulta.')
            if not self.agent_locked():
                raise ValueError(self.missing_locked())
            question.status, question.agent = 'queued', self.context.agent
            self.pending.append((question, self.session, self.context))
            self.persist_locked()
            return self.snapshot_locked()

    def follow_up(self, question_id):
        """Devuelve el agente, el contexto y la pregunta para continuarla fuera del panel."""
        with self.lock:
            question = self.questions.get(question_id)
            agent = self.agent_locked()
            if not question:
                raise ValueError('Esa pregunta ya no está en la sesión.')
            if not agent:
                raise ValueError('Guarda una carpeta de contexto para abrir el agente.')
            return agent, self.context, question

    def require_idle_locked(self):
        if self.state != 'idle':
            raise ValueError('Detén la escucha antes de cambiar de sesión.')

    def activate_locked(self, session):
        self.session = session
        self.last_text = ''
        self.seconds = 0
        self.message = ''
        self.persist_locked()

    def persist_locked(self):
        if not self.save:
            return
        try:
            self.save(list(self.sessions.values()), self.session.id)
        except OSError:
            self.message = 'No se pudieron guardar las sesiones en el disco.'

    def agent_locked(self):
        return self.agents.get(self.context.agent) if self.context else None

    def missing_locked(self):
        """Por qué no hay quién responda: falta el contexto o el agente guardado no está en este equipo."""
        return NO_AGENT if self.context else NO_CONTEXT

    def command(self, action, source='meeting'):
        with self.lock:
            if action == 'start' and source == 'meeting' and not self.agent_locked():
                raise ValueError('Elige una carpeta y comprueba que el agente esté disponible en Terminal.')
            if action == 'start' and self.state == 'idle':
                self.start_locked(source)
            elif action == 'pause' and self.state == 'running':
                self.pause_locked('Análisis en pausa.')
            elif action == 'resume' and self.state == 'paused':
                self.started = time.monotonic()
                self.state = 'running'
                self.message = 'Escuchando de nuevo.'
            elif action == 'stop' and self.state != 'idle':
                self.finish_locked('Escucha detenida.')
            return self.snapshot_locked()

    def start_locked(self, source):
        self.generation += 1
        self.source = source
        self.seconds = 0
        self.inbox.clear()
        self.mic_questions = QuestionFragments()
        self.started = time.monotonic()
        self.state = 'running'
        if source == 'meeting':
            if self.transcript_path:
                # Al detener y volver a escuchar, el archivo sigue donde quedó: releerlo duplicaría el historial.
                self.file_transcript = self.file_transcript or Transcript(time.time_ns(), self.transcript_path)
            self.transcript = self.file_transcript or Transcript(time.time_ns())
            if self.transcript_path:
                self.message = 'Esperando nuevas frases del archivo de transcripción.'
            else:
                ready, self.message = self.capture.start()
                if not ready:
                    self.finish_locked(self.message)
        else:
            self.transcript = None
            self.message = 'Esperando una pregunta.' if self.agent_locked() else self.missing_locked()

    def accept_mic_text(self, generation, text):
        with self.lock:
            self.check_microphone_locked(generation)
            questions = self.mic_questions.scan(text, self.language)
            for question in questions:
                self.inbox.append({'type': 'question', 'channel': 'mic', 'text': question})
            return {'text': questions[-1] if questions else '', 'continuation': bool(self.mic_questions.pending)}

    def check_microphone(self, generation):
        with self.lock:
            self.check_microphone_locked(generation)

    def check_microphone_locked(self, generation):
        if self.state != 'running' or self.source != 'microphone' or generation != self.generation:
            raise ValueError('La escucha de audio ya no está activa.')

    def pause_locked(self, message):
        self.seconds += time.monotonic() - self.started
        self.state = 'paused'
        self.inbox.clear()
        self.mic_questions = QuestionFragments()
        self.message = message

    def finish_locked(self, message):
        if self.state == 'running':
            self.seconds += time.monotonic() - self.started
            # Una pregunta oída justo antes de detener todavía espera en la bandeja: no se pierde.
            for event in self.inbox:
                if event.get('type') == 'question' and isinstance(event.get('text'), str):
                    self.enqueue_locked(event['text'])
        self.inbox.clear()
        self.state = 'idle'
        self.mic_questions = QuestionFragments()
        self.message = message
        try:
            self.capture.stop()
        except (OSError, ValueError):
            self.message += ' Revisa la grabación en Meeting Transcriber.'

    def follow(self):
        while not self.closed.wait(.3):
            with self.lock:
                if self.state != 'idle':
                    self.read_questions_locked()
                # Lo ya oído se consulta aunque la escucha esté en pausa: la pausa deja de oír, no de responder.
                while self.pending and len(self.reviewing) < 2:
                    # Con el contexto de cuando se oyó: un cambio posterior de carpeta, agente o permisos no le aplica.
                    question, session, context = self.pending.pop()
                    question.status = 'processing'
                    self.reviewing.add(question.id)
                    threading.Thread(target=self.review, args=(question, session, context),
                                     daemon=True).start()

    def read_questions_locked(self):
        try:
            events = self.transcript.read() if self.transcript else list(self.inbox)
        except OSError:
            self.finish_locked('La transcripción dejó de estar disponible.')
            return
        self.inbox.clear()
        for event in events:
            kind = event.get('type')
            if kind == 'end':
                self.finish_locked('La reunión terminó.')
                break
            text = event.get('text')
            if self.state == 'paused' or not isinstance(text, str) or kind not in ('final', 'question'):
                continue
            for question in [text] if kind == 'question' else extract_questions(text, self.language):
                self.enqueue_locked(question)

    def enqueue_locked(self, text):
        same = [question for question in self.questions.values() if plain(question.text) == plain(text)]
        # Una pregunta que ya espera su consulta o su botón «Consultar» no suma otra tarjeta al repetirse.
        if any(question.status in ('queued', 'processing', 'held') for question in same):
            return
        self.last_text = text
        ready = bool(self.agent_locked())
        # Una muletilla o una pregunta sin tema no se consulta sola: queda en la lista con su botón «Consultar».
        held = lacks_a_subject(text)
        question = Question(self.next_question, text, time.time(), 'held' if held else 'queued' if ready else 'detected',
                            agent=self.context.agent if self.context else 'claude')
        self.next_question += 1
        self.questions[question.id] = question
        # Una pregunta repetida muestra la respuesta que ya está en el historial, sin otra consulta.
        # Solo si salió de este mismo contexto: otra carpeta u otros permisos darían otra respuesta.
        # Un «sin evidencia» también vale, pero solo unos minutos: la respuesta puede aparecer después.
        # El plazo corre desde la consulta real, no desde la última vez que se repitió la pregunta.
        origin = self.context.public() if self.context else None
        known = next((earlier for earlier in reversed(same) if origin and earlier.origin == origin
                      and (earlier.status == 'answered' or earlier.status == 'no_answer'
                           and question.captured_at - (earlier.checked or 0) < NO_ANSWER_LASTS)), None)
        if known:
            question.status, question.suggestion, question.agent = known.status, known.suggestion, known.agent
            question.translation, question.origin, question.checked = known.translation, origin, known.checked
        elif held:
            pass
        elif ready:
            self.message = ''
            self.pending.append((question, self.session, self.context))
        else:
            self.message = self.missing_locked()
        self.persist_locked()

    def review(self, question, session, context):
        suggestion = tokens = None
        status, note, error_seen, translation = 'error', '', None, ''
        try:
            reply = self.agents[context.agent].ask(context, question.text)
            # Un agente puede devolver solo la respuesta, sin el conteo de tokens.
            suggestion, tokens, written = reply if isinstance(reply, Reply) else (reply, None, '')
            if not suggestion and written and context.translates:
                translation = redact(written)
            suggestion = shown(suggestion, context)
            if suggestion and context.translates:
                suggestion = {**suggestion, 'lang': context.reply}
                # La tarjeta muestra la pregunta traducida y, debajo, la que se oyó, si de verdad cambió.
                if plain(suggestion['question']) != plain(question.text):
                    suggestion['original'] = question.text
            status = 'answered' if suggestion else 'no_answer'
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            error_seen = error
            status = 'timeout' if isinstance(error, subprocess.TimeoutExpired) else 'error'
            tokens = getattr(error, 'tokens', None)
            print(f'Pregunta {question.id} sin respuesta: {error}', file=sys.stderr, flush=True)
            if isinstance(error, RuntimeError):
                note = str(error)[:400]  # La tarjeta dice qué pasó (permiso que falta, cuota, sesión) en vez de fallar en silencio.
        finally:
            with self.lock:
                self.reviewing.discard(question.id)
                session.spend(tokens)
                if question.id in session.questions:
                    question.origin, question.checked = context.public(), time.time()
                    question.status = status
                    question.note = note
                    question.translation = translation
                    if isinstance(error_seen, NeedsPermission):
                        self.message = note
                    question.suggestion = suggestion
                    question.tokens = tokens
                self.persist_locked()

    def close(self):
        self.closed.set()
        with self.lock:
            self.finish_locked('Escucha detenida.')
