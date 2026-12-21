import json
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .answer import FIELDS, clean_tokens, spent
from .context import Context
from .i18n import t
from .system import SUPPORT


SESSIONS = SUPPORT / 'sessions.json'
PROFILE = SUPPORT / 'project.json'
STATUSES = ('detected', 'held', 'queued', 'processing', 'answered', 'no_answer', 'timeout', 'error')
MAX_NAME = 80


@dataclass
class Question:
    id: int
    text: str
    captured_at: Optional[float]
    status: str
    suggestion: Optional[dict] = None
    agent: str = 'claude'
    tokens: Optional[dict] = None
    # Why there was no query when a session permission is missing; the card shows it.
    note: str = ''
    # The question in the reply language when the agent found no evidence; with an answer it goes inside it.
    translation: str = ''
    # The context it was asked with and when: a repeated question reuses the answer only if they match.
    origin: Optional[dict] = None
    checked: Optional[float] = None
    # The query was refused for lack of a session permission: the card says so whatever language the note is in.
    needs_permission: bool = False

    def stored(self):
        return {**self.public(), 'origin': self.origin, 'checked': self.checked}

    def public(self):
        return {'id': self.id, 'text': self.text, 'capturedAt': self.captured_at,
                'status': self.status, 'suggestion': self.suggestion, 'agent': self.agent, 'tokens': self.tokens,
                'note': self.note, 'translation': self.translation, 'needsPermission': self.needs_permission}

    @classmethod
    def from_stored(cls, data):
        status = data.get('status')
        # A query left halfway when the panel closed has no answer on the way anymore; neither does a status this
        # version does not know.
        if status not in STATUSES or status in ('queued', 'processing'):
            status = 'error'
        suggestion, captured = data.get('suggestion'), data.get('capturedAt')
        if not isinstance(suggestion, dict) or not all(isinstance(suggestion.get(key), str) for key in FIELDS):
            suggestion = None
        if suggestion:  # The translation data is optional and, like the rest, text only.
            suggestion = {key: value for key, value in suggestion.items()
                          if key in FIELDS or (key in ('original', 'lang') and isinstance(value, str))}
        if status == 'answered' and not suggestion:
            status = 'error'
        if isinstance(captured, bool) or not isinstance(captured, (int, float)):
            captured = None
        origin, checked = data.get('origin'), data.get('checked')
        note = str(data.get('note') or '')[:400]
        # Sessions saved before the flag existed told it by the name of the section in the note.
        needs_permission = data.get('needsPermission') is True or 'Permisos de la sesión' in note
        return cls(int(data['id']), str(data['text']), captured, status,
                   suggestion, data.get('agent') or 'claude', clean_tokens(data.get('tokens')),
                   note, str(data.get('translation') or '')[:1500],
                   origin if isinstance(origin, dict) else None,
                   checked if isinstance(checked, (int, float)) and not isinstance(checked, bool) else None,
                   needs_permission)


@dataclass
class Session:
    """A named meeting or topic: its folder, its agent and its history of questions."""

    id: str
    name: str
    context: Optional[Context] = None
    questions: dict = field(default_factory=dict)
    # Total spent in the session. It is stored apart so it does not drop when a question is deleted.
    tokens: dict = field(default_factory=spent)

    def spend(self, tokens):
        for key, amount in (tokens or {}).items():
            self.tokens[key] += amount

    @classmethod
    def new(cls, name, context=None):
        return cls(uuid.uuid4().hex[:12], clean_name(name), context)

    def summary(self):
        return {'id': self.id, 'name': self.name, 'questions': len(self.questions), 'tokens': dict(self.tokens),
                'agent': self.context.agent if self.context else None,
                'folder': self.context.workspace.name if self.context and self.context.sources != 'web' else '',
                'sources': self.context.sources if self.context else None}

    def stored(self):
        return {'id': self.id, 'name': self.name, 'tokens': self.tokens,
                'context': self.context.public() if self.context else None,
                'questions': [question.stored() for question in self.questions.values()]}

    @classmethod
    def from_stored(cls, data):
        context = None
        saved = data.get('context')
        if saved:
            try:
                context = Context.from_values(saved.get('workspace'), saved.get('session') or None,
                                              saved.get('project'), saved.get('agent'), saved.get('vocabulary'),
                                              saved.get('language'), saved.get('sources'),
                                              allow=saved.get('allow'), reply=saved.get('reply'))
            except ValueError:
                context = None  # The folder was moved or deleted: the session keeps its history.
        questions = []
        for item in data.get('questions', []):
            try:
                questions.append(Question.from_stored(item))
            except (KeyError, TypeError, AttributeError, ValueError):
                continue  # An unreadable question does not take the rest of the history with it.
        session = cls(str(data['id']), clean_name(data['name']), context,
                      {question.id: question for question in questions})
        saved_tokens = clean_tokens(data.get('tokens'))
        for tokens in [saved_tokens] if saved_tokens else [question.tokens for question in questions]:
            session.spend(tokens)
        return session


def clean_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError(t('Write a name for the session.'))
    return ' '.join(name.split())[:MAX_NAME]


class SessionStore:
    def __init__(self, path=SESSIONS, legacy=PROFILE):
        self.path = path
        self.legacy = legacy

    def read(self):
        """Returns (sessions, id of the active session)."""
        try:
            text = self.path.read_text()
        except FileNotFoundError:
            return self.read_legacy()
        try:
            data = json.loads(text)
            sessions = [Session.from_stored(item) for item in data['sessions']]
            return sessions, data.get('active')
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            # The panel is going to save over this file: a copy is set aside first.
            backup = self.path.with_name(f'{self.path.stem}.unreadable-{time.strftime("%Y%m%d-%H%M%S")}{self.path.suffix}')
            try:
                backup.write_text(text)
                backup.chmod(0o600)
            except OSError:
                raise ValueError(t('The saved sessions are invalid and a copy could not be set aside: check {path}.',
                                   path=self.path)) from error
            raise ValueError(t('The saved sessions could not be read. A copy was left in {name}, '
                               'inside the MeetInTune data folder.', name=backup.name)) from error

    def read_legacy(self):
        """Turns the folder saved by earlier versions into the first session."""
        try:
            data = json.loads(self.legacy.read_text())
            context = Context.from_values(data.get('workspace'), data.get('session'), data.get('project'))
        except (OSError, ValueError, AttributeError):
            return [], None
        session = Session.new(context.name, context)
        return [session], session.id

    def save(self, sessions, active):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.parent.name == SUPPORT.name:
            self.path.parent.chmod(0o700)  # It holds questions and answers from meetings.
        path = None
        try:
            with tempfile.NamedTemporaryFile('w', dir=self.path.parent, delete=False) as handle:
                path = Path(handle.name)
                json.dump({'active': active, 'sessions': [session.stored() for session in sessions]},
                          handle, ensure_ascii=False)
            path.replace(self.path)  # Already closed: Windows does not let an open file be renamed.
        finally:
            if path:
                path.unlink(missing_ok=True)
