import json
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .answer import FIELDS, clean_tokens, spent
from .context import Context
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
    # Por qué no hubo consulta cuando falta un permiso de la sesión; la tarjeta lo muestra.
    note: str = ''
    # La pregunta en el idioma de las respuestas cuando el agente no encontró evidencia; con respuesta va en ella.
    translation: str = ''
    # El contexto con que se consultó y cuándo: una pregunta repetida reutiliza la respuesta solo si coinciden.
    origin: Optional[dict] = None
    checked: Optional[float] = None

    def stored(self):
        return {**self.public(), 'origin': self.origin, 'checked': self.checked}

    def public(self):
        return {'id': self.id, 'text': self.text, 'capturedAt': self.captured_at,
                'status': self.status, 'suggestion': self.suggestion, 'agent': self.agent, 'tokens': self.tokens,
                'note': self.note, 'translation': self.translation}

    @classmethod
    def from_stored(cls, data):
        status = data.get('status')
        # Una consulta que quedó a medias al cerrar el panel ya no tiene respuesta en camino; un estado que esta
        # versión no conoce tampoco.
        if status not in STATUSES or status in ('queued', 'processing'):
            status = 'error'
        suggestion, captured = data.get('suggestion'), data.get('capturedAt')
        if not isinstance(suggestion, dict) or not all(isinstance(suggestion.get(key), str) for key in FIELDS):
            suggestion = None
        if suggestion:  # Los datos de traducción son opcionales y, como el resto, solo texto.
            suggestion = {key: value for key, value in suggestion.items()
                          if key in FIELDS or (key in ('original', 'lang') and isinstance(value, str))}
        if status == 'answered' and not suggestion:
            status = 'error'
        if isinstance(captured, bool) or not isinstance(captured, (int, float)):
            captured = None
        origin, checked = data.get('origin'), data.get('checked')
        return cls(int(data['id']), str(data['text']), captured, status,
                   suggestion, data.get('agent') or 'claude', clean_tokens(data.get('tokens')),
                   str(data.get('note') or '')[:400], str(data.get('translation') or '')[:1500],
                   origin if isinstance(origin, dict) else None,
                   checked if isinstance(checked, (int, float)) and not isinstance(checked, bool) else None)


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
                context = None  # La carpeta se movió o se borró: la sesión conserva su historial.
        questions = []
        for item in data.get('questions', []):
            try:
                questions.append(Question.from_stored(item))
            except (KeyError, TypeError, AttributeError, ValueError):
                continue  # Una pregunta ilegible no se lleva el resto del historial.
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
            # El panel va a guardar encima de este archivo: antes se aparta una copia.
            backup = self.path.with_name(f'{self.path.stem}.ilegible-{time.strftime("%Y%m%d-%H%M%S")}{self.path.suffix}')
            try:
                backup.write_text(text)
                backup.chmod(0o600)
            except OSError:
                raise ValueError(f'Las sesiones guardadas son inválidas y no se pudo apartar una copia: revisa {self.path}.') from error
            raise ValueError(f'Las sesiones guardadas no se pudieron leer. Quedó una copia en {backup.name}, '
                             'dentro de la carpeta de datos de Sintonia.') from error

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
        if self.path.parent.name == SUPPORT.name:
            self.path.parent.chmod(0o700)  # Guarda preguntas y respuestas de reuniones.
        path = None
        try:
            with tempfile.NamedTemporaryFile('w', dir=self.path.parent, delete=False) as handle:
                path = Path(handle.name)
                json.dump({'active': active, 'sessions': [session.stored() for session in sessions]},
                          handle, ensure_ascii=False)
            path.replace(self.path)  # Ya cerrado: Windows no deja renombrar un archivo abierto.
        finally:
            if path:
                path.unlink(missing_ok=True)
