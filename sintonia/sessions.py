import json
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .answer import clean_tokens, spent
from .context import Context


SUPPORT = Path.home() / 'Library/Application Support/Sintonia'
SESSIONS = SUPPORT / 'sessions.json'
PROFILE = SUPPORT / 'project.json'
STATUSES = ('detected', 'queued', 'processing', 'answered', 'no_answer', 'timeout', 'error')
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

    def public(self):
        return {'id': self.id, 'text': self.text, 'capturedAt': self.captured_at,
                'status': self.status, 'suggestion': self.suggestion, 'agent': self.agent, 'tokens': self.tokens}

    @classmethod
    def from_stored(cls, data):
        status = data['status']
        if status not in STATUSES:
            raise ValueError('Estado de pregunta inválido.')
        # Una consulta que quedó a medias al cerrar el panel ya no tiene respuesta en camino.
        if status in ('queued', 'processing'):
            status = 'error'
        return cls(int(data['id']), str(data['text']), data.get('capturedAt'), status,
                   data.get('suggestion'), data.get('agent') or 'claude', clean_tokens(data.get('tokens')))


@dataclass
class Session:
    """Una reunión o tema con nombre: su carpeta, su agente y su historial de preguntas."""

    id: str
    name: str
    context: Optional[Context] = None
    questions: dict = field(default_factory=dict)
    # Total gastado en la sesión. Se guarda aparte para que no baje al eliminar una pregunta.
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
                'folder': self.context.workspace.name if self.context else ''}

    def stored(self):
        return {'id': self.id, 'name': self.name, 'tokens': self.tokens,
                'context': self.context.public() if self.context else None,
                'questions': [question.public() for question in self.questions.values()]}

    @classmethod
    def from_stored(cls, data):
        context = None
        saved = data.get('context')
        if saved:
            try:
                context = Context.from_values(saved.get('workspace'), saved.get('session') or None,
                                              saved.get('project'), saved.get('agent'), saved.get('vocabulary'))
            except ValueError:
                context = None  # La carpeta se movió o se borró: la sesión conserva su historial.
        questions = [Question.from_stored(item) for item in data.get('questions', [])]
        session = cls(str(data['id']), clean_name(data['name']), context,
                      {question.id: question for question in questions})
        saved_tokens = clean_tokens(data.get('tokens'))
        for tokens in [saved_tokens] if saved_tokens else [question.tokens for question in questions]:
            session.spend(tokens)
        return session


def clean_name(name):
    if not isinstance(name, str) or not name.strip():
        raise ValueError('Escribe un nombre para la sesión.')
    return ' '.join(name.split())[:MAX_NAME]


class SessionStore:
    def __init__(self, path=SESSIONS, legacy=PROFILE):
        self.path = path
        self.legacy = legacy

    def read(self):
        """Devuelve (sesiones, id de la sesión activa)."""
        try:
            text = self.path.read_text()
        except FileNotFoundError:
            return self.read_legacy()
        try:
            data = json.loads(text)
            sessions = [Session.from_stored(item) for item in data['sessions']]
            return sessions, data.get('active')
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise ValueError('Las sesiones guardadas son inválidas.') from error

    def read_legacy(self):
        """Convierte la carpeta guardada por versiones anteriores en la primera sesión."""
        try:
            data = json.loads(self.legacy.read_text())
            context = Context.from_values(data.get('workspace'), data.get('session'), data.get('project'))
        except (OSError, ValueError, AttributeError):
            return [], None
        session = Session.new(context.name, context)
        return [session], session.id

    def save(self, sessions, active):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', dir=self.path.parent, delete=False) as handle:
            path = Path(handle.name)
            try:
                json.dump({'active': active, 'sessions': [session.stored() for session in sessions]},
                          handle, ensure_ascii=False)
                handle.flush()
                path.replace(self.path)
            finally:
                path.unlink(missing_ok=True)
