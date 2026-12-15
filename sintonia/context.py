import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


AGENTS = ('claude', 'codex')
MAX_VOCABULARY = 400
MAX_PROJECTS = 30


@dataclass(frozen=True)
class Context:
    workspace: Path
    session: Optional[str] = None
    name: Optional[str] = None
    agent: str = 'claude'
    vocabulary: str = ''

    @classmethod
    def from_values(cls, workspace, session=None, name=None, agent=None, vocabulary=None):
        if not isinstance(workspace, (str, Path)) or not str(workspace).strip():
            raise ValueError('Elige una carpeta de contexto.')
        path = Path(workspace).expanduser().resolve()
        if not path.is_dir():
            raise ValueError('La carpeta de contexto no existe.')
        if session is not None and (not isinstance(session, str) or len(session) > 240 or session.lstrip().startswith('-')):
            raise ValueError('Usa el nombre o ID de una sesión del agente.')
        if agent is not None and agent not in AGENTS:
            raise ValueError('Elige Claude Code o Codex.')
        if vocabulary is not None and not isinstance(vocabulary, str):
            raise ValueError('Escribe el vocabulario como texto, con los términos separados por comas.')
        session_name = session.strip() if session else ''
        terms = ' '.join((vocabulary or '').split())[:MAX_VOCABULARY]
        return cls(path, session_name or None, name or path.name, agent or AGENTS[0], terms)

    def public(self):
        return {'workspace': str(self.workspace), 'session': self.session or '', 'project': self.name,
                'agent': self.agent, 'vocabulary': self.vocabulary}

    def projects(self):
        """Subcarpetas principales del contexto, sin las copias de trabajo `<proyecto>-<rama>`.

        Con muchas copias de un repositorio, una búsqueda sobre toda la carpeta tarda demasiado
        y devuelve el mismo archivo repetido: el agente recibe esta lista para elegir dónde buscar.
        """
        try:
            names = sorted(entry.name for entry in self.workspace.iterdir()
                           if entry.is_dir() and not entry.name.startswith('.'))
        except OSError:
            return []
        if len(names) <= MAX_PROJECTS:
            return []
        main = [name for name in names if not any(name.startswith(other + '-') for other in names if other != name)]
        return main[:MAX_PROJECTS]


def choose_folder():
    script = ('try\n'
              'POSIX path of (choose folder with prompt "Selecciona la carpeta de contexto de Meet Sintonía")\n'
              'on error number -128\n'
              'return ""\n'
              'end try')
    result = subprocess.run(['/usr/bin/osascript', '-e', script], capture_output=True,
                            text=True, timeout=120, check=True)
    return result.stdout.strip()
