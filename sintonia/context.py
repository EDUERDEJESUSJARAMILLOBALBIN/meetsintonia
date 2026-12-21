import json
import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .i18n import t
from .system import SUPPORT, choose_folder  # noqa: F401 (the server imports it from here)


AGENTS = ('claude', 'codex', 'antigravity', 'copilot', 'opencode')
MAX_VOCABULARY = 400
MAX_PROJECTS = 30
# Meeting language: it sets the transcription, the question detector and the language of the answer.
LANGUAGES = ('es', 'en', 'auto')
# Where the agent gets the answer from: the folder only, the folder and web searches, or the web only.
SOURCES = ('folder', 'both', 'web')
# Without a context folder the agent works in an empty folder: there are no files it can read.
EMPTY = SUPPORT / 'web'

# Permissions the person grants per session. Off by default: the panel says which one is needed instead of
# blocking with no way out.
# Reply language: that of the meeting or a fixed one, to read in Spanish a meeting in English (or the other way round).
REPLIES = ('same', 'es', 'en')
PERMISSIONS = ('secrets', 'links', 'extensions', 'broad')
# Limit when checking links: a larger folder cannot be checked in time before each query.
MAX_ENTRIES = 300_000
LINK_CHECKS = {}


# Files with which a repository tells an agent to run programs: hooks and MCP servers.
HOOK_SETTINGS = ('.github/copilot/settings.json', '.github/copilot/settings.local.json',
                 '.claude/settings.json', '.claude/settings.local.json')
MCP_SETTINGS = ('.mcp.json', '.github/mcp.json')


def brought_extensions(workspace):
    """First file of the folder, or of the repository it belongs to, that brings hooks or MCP servers; None if none.

    An agent that loads them runs programs chosen by whoever wrote the repository, before any read-only rule applies.
    """
    folder = Path(workspace)
    # The repository root counts too: the agent looks for its settings there when the folder is inside one.
    root = next((parent for parent in (folder, *folder.parents) if (parent / '.git').exists()), folder)
    for base in dict.fromkeys((folder, root)):
        try:
            if any((base / '.github/hooks').glob('*.json')):
                return '.github/hooks'
        except OSError:
            pass
        for name in MCP_SETTINGS:
            if (base / name).is_file():
                return name
        for name in HOOK_SETTINGS:
            try:
                settings = json.loads((base / name).read_text(encoding='utf-8'))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):
                return name  # Unreadable here does not mean the agent cannot read it.
            if isinstance(settings, dict) and (settings.get('hooks') or settings.get('mcpServers')):
                return name
    return None


def escaping_link(workspace, ttl=None):
    """First symbolic link of the folder that points outside it; None if there is none; '' if it is too large.

    Some agents compare the written path and not its target: a link inside the folder lets them read outside.
    """
    # The check repeats on every query; only a folder that is slow to walk reuses the result for a moment.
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
            # On Windows a directory junction leads outside just like a symbolic link.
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


# System folders of macOS, Linux and Windows: settings, programs and data of other accounts.
SYSTEM = tuple(Path(folder) for folder in (
    '/etc', '/private/etc', '/System', '/Library', '/usr', '/bin', '/sbin', '/private/var/db', '/private/var/root',
    '/root', '/boot', '/proc', '/sys', '/dev', '/var/lib', '/var/log',
    os.environ.get('SystemRoot') or 'C:/Windows', os.environ.get('ProgramData') or 'C:/ProgramData',
    os.environ.get('ProgramFiles') or 'C:/Program Files', os.environ.get('ProgramFiles(x86)') or 'C:/Program Files (x86)'))
# Where other disks are mounted and where the temporary files of every program live: their subfolders are fine, they are not.
SHARED = tuple(Path(folder) for folder in (
    '/Volumes', '/mnt', '/media', '/run/media', '/tmp', '/private/tmp', '/var/tmp', '/private/var/folders'))
# Inside the home folder: settings and keys of each system (besides the ones that start with a dot).
PRIVATE = ('library', 'appdata')


def identity(folder):
    """What tells a folder apart on disk, however it is written (`/USERS` is `/Users` on macOS)."""
    try:
        found = os.stat(folder)
    except OSError:
        return folder
    return found.st_dev, found.st_ino


def beyond_a_project(path, home):
    """The whole home folder, the disk, and the folders of settings and keys (~/.ssh, ~/Library, /etc)."""
    chain = [identity(folder) for folder in (path, *path.parents)]
    if path == Path(path.anchor) or chain[0] in [identity(folder) for folder in (home, *home.parents)]:
        return True
    if identity(home) in chain:
        first = path.parts[-chain.index(identity(home))]
        return first.startswith('.') or first.lower() in PRIVATE
    if chain[0] in [identity(folder) for folder in (*SHARED, Path(tempfile.gettempdir()))]:
        return True
    # A system folder, what is inside it, or one that contains it (`/private` contains `/private/etc`).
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
            raise ValueError(t('Choose the reply language: same as the meeting, Spanish or English.'))
        if allow is not None and (not isinstance(allow, (list, tuple)) or any(key not in PERMISSIONS for key in allow)):
            raise ValueError(t('Unknown session permission.'))
        allow = tuple(key for key in PERMISSIONS if key in (allow or ()))
        if sources is not None and sources not in SOURCES:
            raise ValueError(t('Choose where the answer comes from: the folder, the folder and the web, or the web only.'))
        sources = sources or SOURCES[0]
        if sources == 'web':
            if session:
                raise ValueError(t('A linked conversation needs a context folder.'))
            empty.mkdir(parents=True, exist_ok=True)
            workspace, name = empty, 'web'
        if not isinstance(workspace, (str, Path)) or not str(workspace).strip():
            raise ValueError(t('Choose a context folder.'))
        path = Path(workspace).expanduser().resolve()
        if not path.is_dir():
            raise ValueError(t('The context folder does not exist.'))
        home = Path.home().resolve()
        if sources != 'web' and 'broad' not in allow and beyond_a_project(path, home):
            # The whole home folder includes keys, sessions and documents unrelated to the project.
            raise ValueError(t('That folder is your whole home folder, the disk or a system folder: the agent '
                               'could read keys and documents unrelated to the project. To use it, turn on "Broad folder" '
                               'in Session permissions.'))
        if session is not None and (not isinstance(session, str) or len(session) > 240 or session.lstrip().startswith('-')):
            raise ValueError(t('Use the name or ID of an agent session.'))
        if agent is not None and agent not in AGENTS:
            raise ValueError(t('Choose one of the agents in the panel.'))
        if vocabulary is not None and not isinstance(vocabulary, str):
            raise ValueError(t('Write the vocabulary as text, with the terms separated by commas.'))
        if language is not None and language not in LANGUAGES:
            raise ValueError(t('Choose Spanish, English or automatic as the language.'))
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
        """The answer is asked for in a fixed language other than that of the meeting."""
        return self.reply != 'same' and self.reply != self.language

    def projects(self):
        """Main subfolders of the context, without the working copies `<project>-<branch>`.

        With many copies of a repository, a search over the whole folder takes too long
        and returns the same file repeated: the agent receives this list to choose where to search.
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
