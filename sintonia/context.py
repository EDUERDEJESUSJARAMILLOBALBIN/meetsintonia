import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .system import SUPPORT, choose_folder  # noqa: F401 (el servidor lo importa desde aquí)


AGENTS = ('claude', 'codex', 'antigravity', 'copilot', 'opencode')
MAX_VOCABULARY = 400
MAX_PROJECTS = 30
# Idioma de la reunión: fija la transcripción, el detector de preguntas y el idioma de la respuesta.
LANGUAGES = ('es', 'en', 'auto')
# De dónde saca el agente la respuesta: solo la carpeta, la carpeta y búsquedas web, o solo la web.
SOURCES = ('folder', 'both', 'web')
# Sin carpeta de contexto el agente trabaja en una carpeta vacía: no hay archivos que pueda leer.
EMPTY = SUPPORT / 'web'

# Permisos que la persona concede por sesión. Apagados por defecto: el panel avisa cuál hace falta en vez de
# bloquear sin salida.
# Idioma de las respuestas: el de la reunión o uno fijo, para leer en español una reunión en inglés (o al revés).
REPLIES = ('same', 'es', 'en')
PERMISSIONS = ('secrets', 'links', 'broad')
# Límite al revisar enlaces: una carpeta mayor no se puede comprobar a tiempo antes de cada consulta.
MAX_ENTRIES = 300_000
LINK_CHECKS = {}


def escaping_link(workspace, ttl=None):
    """Primer enlace simbólico de la carpeta que apunta fuera de ella; None si no hay; '' si es demasiado grande.

    Algunos agentes comparan la ruta escrita y no su destino: un enlace dentro de la carpeta les deja leer fuera.
    """
    # La revisión se repite en cada consulta; solo una carpeta lenta de recorrer reutiliza el resultado un momento.
    known = LINK_CHECKS.get(workspace)
    if known and time.monotonic() - known[0] < (known[2] if ttl is None else ttl):
        return known[1]
    began = time.monotonic()
    root, found, seen, pending = os.path.realpath(workspace), None, 0, [str(workspace)]
    while pending and found is None:
        try:
            entries = list(os.scandir(pending.pop()))
        except OSError:
            continue
        for entry in entries:
            seen += 1
            # En Windows una unión de directorios («junction») lleva fuera igual que un enlace simbólico.
            if entry.is_symlink() or getattr(entry, 'is_junction', bool)():
                target = os.path.realpath(entry.path)
                if target != root and not target.startswith(root + os.sep):
                    found = os.path.relpath(entry.path, workspace).replace(os.sep, '/')
                    break
            elif entry.is_dir(follow_symlinks=False):
                pending.append(entry.path)
        if seen > MAX_ENTRIES:
            found = ''
    LINK_CHECKS[workspace] = (time.monotonic(), found, min(60, 20 * (time.monotonic() - began)))
    return found


# Carpetas del sistema de macOS, Linux y Windows: ajustes, programas y datos de otras cuentas.
SYSTEM = tuple(Path(folder) for folder in (
    '/etc', '/private/etc', '/System', '/Library', '/usr', '/bin', '/sbin', '/private/var/db', '/private/var/root',
    '/root', '/boot', '/proc', '/sys', '/dev', '/var/lib', '/var/log',
    os.environ.get('SystemRoot') or 'C:/Windows', os.environ.get('ProgramData') or 'C:/ProgramData',
    os.environ.get('ProgramFiles') or 'C:/Program Files', os.environ.get('ProgramFiles(x86)') or 'C:/Program Files (x86)'))
# Donde se montan otros discos y donde viven los temporales de todos los programas: valen sus subcarpetas, no ellas.
SHARED = tuple(Path(folder) for folder in (
    '/Volumes', '/mnt', '/media', '/run/media', '/tmp', '/private/tmp', '/var/tmp', '/private/var/folders'))
# Dentro de la carpeta personal: ajustes y llaves de cada sistema (además de las que empiezan por punto).
PRIVATE = ('library', 'appdata')


def identity(folder):
    """Lo que distingue a una carpeta en el disco, se escriba como se escriba (`/USERS` es `/Users` en macOS)."""
    try:
        found = os.stat(folder)
    except OSError:
        return folder
    return found.st_dev, found.st_ino


def beyond_a_project(path, home):
    """La carpeta personal completa, el disco, y las carpetas de ajustes y llaves (~/.ssh, ~/Library, /etc)."""
    chain = [identity(folder) for folder in (path, *path.parents)]
    if path == Path(path.anchor) or chain[0] in [identity(folder) for folder in (home, *home.parents)]:
        return True
    if identity(home) in chain:
        first = path.parts[-chain.index(identity(home))]
        return first.startswith('.') or first.lower() in PRIVATE
    if chain[0] in [identity(folder) for folder in (*SHARED, Path(tempfile.gettempdir()))]:
        return True
    # Una carpeta del sistema, lo que hay dentro de ella, o una que la contiene (`/private` contiene `/private/etc`).
    return any(identity(folder) in chain or chain[0] in [identity(parent) for parent in folder.parents]
               for folder in SYSTEM)


@dataclass(frozen=True)
class Context:
    workspace: Path
    session: Optional[str] = None
    name: Optional[str] = None
    agent: str = 'claude'
    vocabulary: str = ''
    language: str = 'es'
    sources: str = 'folder'
    allow: tuple = ()
    reply: str = 'same'

    @classmethod
    def from_values(cls, workspace, session=None, name=None, agent=None, vocabulary=None, language=None,
                    sources=None, empty=EMPTY, allow=None, reply=None):
        if reply is not None and reply not in REPLIES:
            raise ValueError('Elige el idioma de las respuestas: igual que la reunión, español o inglés.')
        if allow is not None and (not isinstance(allow, (list, tuple)) or any(key not in PERMISSIONS for key in allow)):
            raise ValueError('Permiso de sesión desconocido.')
        allow = tuple(key for key in PERMISSIONS if key in (allow or ()))
        if sources is not None and sources not in SOURCES:
            raise ValueError('Elige de dónde sale la respuesta: la carpeta, la carpeta y la web, o solo la web.')
        sources = sources or SOURCES[0]
        if sources == 'web':
            if session:
                raise ValueError('La conversación vinculada necesita una carpeta de contexto.')
            empty.mkdir(parents=True, exist_ok=True)
            workspace, name = empty, 'web'
        if not isinstance(workspace, (str, Path)) or not str(workspace).strip():
            raise ValueError('Elige una carpeta de contexto.')
        path = Path(workspace).expanduser().resolve()
        if not path.is_dir():
            raise ValueError('La carpeta de contexto no existe.')
        home = Path.home().resolve()
        if sources != 'web' and 'broad' not in allow and beyond_a_project(path, home):
            # La carpeta personal completa incluye llaves, sesiones y documentos ajenos al proyecto.
            raise ValueError('Esa carpeta es tu carpeta personal completa, el disco o una carpeta del sistema: el agente '
                             'podría leer llaves y documentos ajenos al proyecto. Para usarla, activa «Carpeta amplia» '
                             'en Permisos de la sesión.')
        if session is not None and (not isinstance(session, str) or len(session) > 240 or session.lstrip().startswith('-')):
            raise ValueError('Usa el nombre o ID de una sesión del agente.')
        if agent is not None and agent not in AGENTS:
            raise ValueError('Elige uno de los agentes del panel.')
        if vocabulary is not None and not isinstance(vocabulary, str):
            raise ValueError('Escribe el vocabulario como texto, con los términos separados por comas.')
        if language is not None and language not in LANGUAGES:
            raise ValueError('Elige español, inglés o automático como idioma.')
        session_name = session.strip() if session else ''
        terms = ' '.join((vocabulary or '').split())[:MAX_VOCABULARY]
        return cls(path, session_name or None, name or path.name, agent or AGENTS[0], terms, language or LANGUAGES[0], sources, allow,
                   reply or REPLIES[0])

    def public(self):
        return {'workspace': '' if self.sources == 'web' else str(self.workspace), 'session': self.session or '',
                'project': self.name, 'agent': self.agent, 'vocabulary': self.vocabulary, 'language': self.language,
                'sources': self.sources, 'allow': list(self.allow), 'reply': self.reply}

    @property
    def translates(self):
        """La respuesta se pide en un idioma fijo distinto al de la reunión."""
        return self.reply != 'same' and self.reply != self.language

    def projects(self):
        """Subcarpetas principales del contexto, sin las copias de trabajo `<proyecto>-<rama>`.

        Con muchas copias de un repositorio, una búsqueda sobre toda la carpeta tarda demasiado
        y devuelve el mismo archivo repetido: el agente recibe esta lista para elegir dónde buscar.
        """
        if self.sources == 'web':
            return []
        try:
            names = sorted(entry.name for entry in self.workspace.iterdir()
                           if entry.is_dir() and not entry.name.startswith('.'))
        except OSError:
            return []
        if len(names) <= MAX_PROJECTS:
            return []
        main = [name for name in names if not any(name.startswith(other + '-') for other in names if other != name)]
        return main[:MAX_PROJECTS]
