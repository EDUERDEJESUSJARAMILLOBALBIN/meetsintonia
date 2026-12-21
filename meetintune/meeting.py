import subprocess
import sys
import threading
import time
from collections import deque

from . import system
from .answer import NeedsPermission, Reply, redact, shown
from .context import Context
from .export import filename, markdown
from .i18n import N_, t
from .questions import QuestionFragments, extract_questions, lacks_a_subject
from .whisper import plain
from .sessions import Question, Session, clean_name
from .transcription import Capture, Transcript


# Without a folder there is no agent to ask: questions are detected and stay unanswered.
NO_AGENT = N_('The agent of this session is not installed on this computer. Questions are detected but not '
              'answered: choose another agent and save the context.')
NO_CONTEXT = N_('This session has no saved context: questions are detected but not answered. '
                'Stop listening, choose a folder or "Web only", and save the session.')


# Seconds during which a "no evidence" is reused for the same question in the same context.
NO_ANSWER_LASTS = 600

class Meeting:
    """State of the listening and of the sessions. Each session keeps its context and its history."""

    def __init__(self, agents, sessions=(), active=None, save=None, transcript_path=None,
                 auto_capture=False, detect=None):
        self.agents = agents or {}
        self.detect = detect
        self.sessions = {session.id: session for session in sessions}
        if not self.sessions:
            session = Session.new(t('Session {number}', number=1))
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
        """Looks for the agents again, to recognize one just installed without restarting the panel."""
        found = self.detect() if self.detect else {}
        with self.lock:
            # An agent already detected is kept: it may have a query in progress.
            self.agents = {**found, **self.agents}
        return self.snapshot()

    def create_session(self, name=None):
        with self.lock:
            self.require_idle_locked()
            number = len(self.sessions) + 1
            names = {session.name for session in self.sessions.values()}
            while not name and t('Session {number}', number=number) in names:
                number += 1
            session = Session.new(name or t('Session {number}', number=number))
            self.sessions[session.id] = session
            self.activate_locked(session)
            return self.snapshot_locked()

    def select_session(self, session_id):
        with self.lock:
            self.require_idle_locked()
            if session_id not in self.sessions:
                raise ValueError(t('The session no longer exists.'))
            self.activate_locked(self.sessions[session_id])
            return self.snapshot_locked()

    def rename_session(self, session_id, name):
        with self.lock:
            if session_id not in self.sessions:
                raise ValueError(t('The session no longer exists.'))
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
                raise ValueError(t('That agent is not installed on this computer.'))
            agent = self.agents[context.agent]
            if context.session and not getattr(agent, 'links', True):
                raise ValueError(t('{agent} cannot query a conversation without changing it. '
                                   'Leave the linked conversation empty.', agent=agent.name))
            if context.sources != 'folder' and not getattr(agent, 'web', False):
                raise ValueError(t('{agent} cannot search the web from the panel yet. '
                                   'Choose "Folder only" or another agent.', agent=agent.name))
            self.session.context = context
            self.message = ''
            self.persist_locked()
            return self.snapshot_locked()

    def delete_session(self, session_id):
        with self.lock:
            self.require_idle_locked()
            session = self.sessions.pop(session_id, None)
            if not session:
                raise ValueError(t('The session no longer exists.'))
            self.pending = deque(item for item in self.pending if item[1] is not session)
            if not self.sessions:
                replacement = Session.new(t('Session {number}', number=1))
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
        """Returns the file name and the Markdown summary of a session."""
        with self.lock:
            session = self.sessions.get(session_id)
            if not session:
                raise ValueError(t('The session no longer exists.'))
            return filename(session), markdown(session)

    def ask(self, question_id):
        """Asks by hand a question the panel left unasked."""
        with self.lock:
            question = self.questions.get(question_id)
            if not question or question.status not in ('held', 'detected'):
                raise ValueError(t('That question is no longer waiting to be asked.'))
            if not self.agent_locked():
                raise ValueError(self.missing_locked())
            question.status, question.agent = 'queued', self.context.agent
            self.pending.append((question, self.session, self.context))
            self.persist_locked()
            return self.snapshot_locked()

    def follow_up(self, question_id):
        """Returns the agent, the context and the question to continue it outside the panel."""
        with self.lock:
            question = self.questions.get(question_id)
            agent = self.agent_locked()
            if not question:
                raise ValueError(t('That question is no longer in the session.'))
            if not agent:
                raise ValueError(t('Save a context folder to open the agent.'))
            return agent, self.context, question

    def require_idle_locked(self):
        if self.state != 'idle':
            raise ValueError(t('Stop listening before changing sessions.'))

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
            self.message = t('The sessions could not be saved to disk.')

    def agent_locked(self):
        return self.agents.get(self.context.agent) if self.context else None

    def missing_locked(self):
        """Why there is nobody to answer: the context is missing or the saved agent is not on this computer."""
        return t(NO_AGENT if self.context else NO_CONTEXT)

    def command(self, action, source='meeting'):
        with self.lock:
            if action == 'start' and source == 'meeting' and not self.agent_locked():
                raise ValueError(t('Choose a folder and check that the agent is available in the terminal.'))
            if action == 'start' and self.state == 'idle':
                self.start_locked(source)
            elif action == 'pause' and self.state == 'running':
                self.pause_locked(t('Analysis paused.'))
            elif action == 'resume' and self.state == 'paused':
                self.started = time.monotonic()
                self.state = 'running'
                self.message = t('Listening again.')
            elif action == 'stop' and self.state != 'idle':
                self.finish_locked(t('Listening stopped.'))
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
                # After stopping and listening again, the file is still where it was: rereading it would duplicate the history.
                self.file_transcript = self.file_transcript or Transcript(time.time_ns(), self.transcript_path)
            self.transcript = self.file_transcript or Transcript(time.time_ns())
            if self.transcript_path:
                self.message = t('Waiting for new phrases from the transcript file.')
            else:
                ready, self.message = self.capture.start()
                if not ready:
                    self.finish_locked(self.message)
        else:
            self.transcript = None
            self.message = t('Waiting for a question.') if self.agent_locked() else self.missing_locked()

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
            raise ValueError(t('Audio listening is no longer active.'))

    def pause_locked(self, message):
        self.seconds += time.monotonic() - self.started
        self.state = 'paused'
        self.inbox.clear()
        self.mic_questions = QuestionFragments()
        self.message = message

    def finish_locked(self, message):
        if self.state == 'running':
            self.seconds += time.monotonic() - self.started
            # A question heard right before stopping still waits in the inbox: it is not lost.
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
            self.message += ' ' + t('Check the recording in Meeting Transcriber.')

    def follow(self):
        while not self.closed.wait(.3):
            with self.lock:
                if self.state != 'idle':
                    self.read_questions_locked()
                # What was already heard is asked even while listening is paused: the pause stops hearing, not answering.
                while self.pending and len(self.reviewing) < 2:
                    # With the context it was heard with: a later change of folder, agent or permissions does not apply to it.
                    question, session, context = self.pending.pop()
                    question.status = 'processing'
                    self.reviewing.add(question.id)
                    threading.Thread(target=self.review, args=(question, session, context),
                                     daemon=True).start()

    def read_questions_locked(self):
        try:
            events = self.transcript.read() if self.transcript else list(self.inbox)
        except OSError:
            self.finish_locked(t('The transcript is no longer available.'))
            return
        self.inbox.clear()
        for event in events:
            kind = event.get('type')
            if kind == 'end':
                self.finish_locked(t('The meeting ended.'))
                break
            text = event.get('text')
            if self.state == 'paused' or not isinstance(text, str) or kind not in ('final', 'question'):
                continue
            for question in [text] if kind == 'question' else extract_questions(text, self.language):
                self.enqueue_locked(question)

    def enqueue_locked(self, text):
        same = [question for question in self.questions.values() if plain(question.text) == plain(text)]
        # A question already waiting for its query or its "Ask" button does not add another card when repeated.
        if any(question.status in ('queued', 'processing', 'held') for question in same):
            return
        self.last_text = text
        ready = bool(self.agent_locked())
        # A filler or a question without a subject is not asked on its own: it stays in the list with its "Ask" button.
        held = lacks_a_subject(text)
        question = Question(self.next_question, text, time.time(), 'held' if held else 'queued' if ready else 'detected',
                            agent=self.context.agent if self.context else 'claude')
        self.next_question += 1
        self.questions[question.id] = question
        # A repeated question shows the answer already in the history, without another query.
        # Only if it came from this same context: another folder or other permissions would give another answer.
        # A "no evidence" counts too, but only for a few minutes: the answer may show up later.
        # The time runs from the real query, not from the last time the question was repeated.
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
            # An agent may return the answer alone, without the token count.
            suggestion, tokens, written = reply if isinstance(reply, Reply) else (reply, None, '')
            if not suggestion and written and context.translates:
                translation = redact(written)
            suggestion = shown(suggestion, context)
            if suggestion and context.translates:
                suggestion = {**suggestion, 'lang': context.reply}
                # The card shows the translated question and, below it, the one heard, if it really changed.
                if plain(suggestion['question']) != plain(question.text):
                    suggestion['original'] = question.text
            status = 'answered' if suggestion else 'no_answer'
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
            error_seen = error
            status = 'timeout' if isinstance(error, subprocess.TimeoutExpired) else 'error'
            tokens = getattr(error, 'tokens', None)
            print(t('Question {id} got no answer: {error}', id=question.id, error=error), file=sys.stderr, flush=True)
            if isinstance(error, RuntimeError):
                note = str(error)[:400]  # The card says what happened (missing permission, quota, login) instead of failing silently.
        finally:
            with self.lock:
                self.reviewing.discard(question.id)
                session.spend(tokens)
                if question.id in session.questions:
                    question.origin, question.checked = context.public(), time.time()
                    question.status = status
                    question.note = note
                    question.needs_permission = isinstance(error_seen, NeedsPermission)
                    question.translation = translation
                    if isinstance(error_seen, NeedsPermission):
                        self.message = note
                    question.suggestion = suggestion
                    question.tokens = tokens
                self.persist_locked()

    def close(self):
        self.closed.set()
        with self.lock:
            self.finish_locked(t('Listening stopped.'))
