import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .context import escaping_link
from .answer import AS_JSON, INSTRUCTIONS, TIMEOUT, AgentError, NeedsPermission, count, parse_object, reply_from, request_for, spent
from .i18n import t


# OpenCode edits, runs commands and reads outside the folder if nothing stops it, and only takes rules from
# settings files. Each query uses a temporary copy of the global settings with these rules
# added; the settings of the user do not change.
DENIED = ('edit', 'shell', 'webfetch', 'websearch', 'subagent', 'skill', 'generate_image', 'external_directory',
          'execute', 'question')
CONFIG = Path.home() / '.config/opencode'
# The context folder may bring its own `opencode.json` and plugins in `.opencode/`, which OpenCode
# would run on start, before applying any rule. A query loads nothing from the folder.
# OpenCode looks at the new name of the variable first and then at the old one: both are set.
WITHOUT_PROJECT_SETTINGS = {'OPENCODE_CONFIG_PROJECT_DISABLE': '1', 'OPENCODE_DISABLE_PROJECT_CONFIG': '1'}
# Variables that would replace the read-only settings with others.
OVERRIDES = ('OPENCODE_CONFIG', 'OPENCODE_CONFIG_CONTENT', 'OPENCODE_CLI_CONFIG_CONTENT', 'OPENCODE_CONFIG_DIR')
# What adds tools of the person to OpenCode. OpenCode runs them without asking, so a query only has them with the
# "Hooks and MCP servers" permission of the session.
EXTENSION_KEYS = ('mcp', 'plugin')
EXTENSION_FOLDERS = ('plugin', 'plugins')


def environment(home, inherited=None):
    """Environment of a query: the read-only settings in `home` and nothing from the context folder."""
    inherited = os.environ if inherited is None else inherited
    kept = {name: value for name, value in inherited.items() if name.upper() not in OVERRIDES}
    return {**kept, 'XDG_CONFIG_HOME': home, **WITHOUT_PROJECT_SETTINGS}


def read_only(settings):
    rules = [{'action': action, 'resource': '*', 'effect': 'deny'} for action in DENIED]
    policies = [{'action': 'tool.use', 'resource': f'{action}:*', 'effect': 'deny'} for action in DENIED]
    return {**settings, 'permissions': [*settings.get('permissions', []), *rules],
            'policies': [*settings.get('policies', []), *policies]}


# A quoted text, a comment, or a comma before closing: what OpenCode accepts and JSON does not.
JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', re.DOTALL)


def without_comments(text):
    """JSON out of JSONC: removes comments and trailing commas without touching what goes between quotes."""
    return JSONC.sub(lambda found: found.group(0) if found.group(0).startswith('"') else '', text)


def prepare(home, source=CONFIG, extensions=False):
    """Leaves in `home` the settings of the user (providers, model) with the read-only rules.

    Their MCP servers and plugins come along only with `extensions`.
    """
    folder = Path(home) / 'opencode'
    folder.mkdir()
    settings = {}
    try:
        for entry in source.iterdir():
            if entry.name not in ('opencode.json', 'opencode.jsonc') and (extensions or entry.name not in EXTENSION_FOLDERS):
                (folder / entry.name).symlink_to(entry)
        written = next(file for file in (source / 'opencode.json', source / 'opencode.jsonc') if file.is_file())
        settings = json.loads(without_comments(written.read_text()))
    except (OSError, ValueError, StopIteration):
        pass  # Without readable global settings, the query uses the OpenCode defaults.
    settings = settings if isinstance(settings, dict) else {}
    if not extensions:
        settings = {key: value for key, value in settings.items() if key not in EXTENSION_KEYS}
    (folder / 'opencode.json').write_text(json.dumps(read_only(settings)))


class OpenCode:
    name = 'OpenCode'
    # The copy of a conversation only exists in `opencode run`: opening it in the terminal would change it.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        command = [self.executable]
        if self.model:
            command.extend(['--model', self.model])
        return command + ['--prompt']

    def ask(self, context, question):
        # OpenCode compares the written path and not its target: a link inside the folder lets it read outside.
        link = None if 'links' in context.allow else escaping_link(context.workspace)
        if link is not None:
            found = (t('the link "{link}" points outside the folder', link=link) if link
                     else t('the folder is too large to check its links'))
            raise NeedsPermission(t('OpenCode did not run the query: {found} and OpenCode would follow it. To allow it, turn on '
                                    '"Links that leave the folder" in Session permissions, or choose another agent.', found=found))
        with tempfile.TemporaryDirectory(prefix='meetintune-opencode-') as home:
            prepare(home, extensions='extensions' in context.allow)
            # --standalone: the background service of OpenCode would not see these settings.
            command = [self.executable, 'run', '--standalone', '--format', 'json', '--archived']
            if self.model:
                command.extend(['--model', self.model])
            command.append(f'{INSTRUCTIONS}\n{AS_JSON}\n\n{request_for(context, question)}')
            run = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True,
                                 cwd=context.workspace, timeout=TIMEOUT, env=environment(home))
        text, tokens = read_events(run.stdout)
        try:
            if run.returncode:
                raise ValueError(t('Invalid result'))
            return reply_from(parse_object(text), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise AgentError(t('OpenCode did not answer correctly (code {code}, {error}). '
                               'Check its provider with `opencode auth login` and the selected context.',
                               code=run.returncode, error=f'{type(error).__name__}: {error}'), tokens) from error


def read_events(events):
    """Returns the last text of the agent and the tokens added up over all its steps."""
    text, fresh, cached, output, found = '', 0, 0, 0, False
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        part = event.get('part') if isinstance(event, dict) else None
        if not isinstance(part, dict):
            continue
        if event.get('type') == 'text':
            text = str(part.get('text') or '')
        tokens = part.get('tokens') if event.get('type') == 'step_finish' else None
        if isinstance(tokens, dict):
            found = True
            cache = tokens.get('cache') if isinstance(tokens.get('cache'), dict) else {}
            fresh += count(tokens.get('input')) + count(cache.get('write'))
            cached += count(cache.get('read'))
            output += count(tokens.get('output')) + count(tokens.get('reasoning'))
    return text, spent(fresh, cached, output) if found else None
