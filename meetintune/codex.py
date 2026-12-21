import json
import subprocess
import tempfile
from pathlib import Path

from .answer import INSTRUCTIONS, SCHEMA, SECRET_FILES, TIMEOUT, AgentError, count, reply_from, request_for, spent
from .i18n import t


# Codex sometimes answers show=false without opening any file; with this line it searches before giving up.
SEARCH_FIRST = ('Before setting show=false run at least one search in the folder (for example `rg`) with the '
                'words of the question and their translations, and read the most related file.')


# Outside the home folder there are also files unrelated to the project: temporary ones, other disks and what
# accounts share. Denying the whole disk does not work: Codex needs to read the system programs to search.
SHARED = ('/tmp', '/private/tmp', '/var/tmp', '/Volumes', '/Users/Shared', '/mnt', '/media', '/run/media')


def outside():
    """Folders of this computer a query does not read, except the part that is the context folder."""
    folders = [Path.home(), Path(tempfile.gettempdir()).resolve(), *(Path(folder) for folder in SHARED)]
    return list(dict.fromkeys(folder for folder in folders if folder.is_dir()))


def permissions(context, denied=None):
    """Codex permission profile for a query, in TOML: read only and the context folder only.

    The `read-only` mode of Codex prevents writing, but lets it read the whole disk. This profile also denies the
    home folder and the others in `outside`, except the context folder, and without the session permission, the
    secret files.
    """
    folder = Path(context.workspace)
    inside = {'"."': '"read"'}
    if 'secrets' not in context.allow:
        inside.update({json.dumps(pattern): '"deny"' for pattern in SECRET_FILES})
    rules = {'":workspace_roots"': '{' + ', '.join(f'{key}={value}' for key, value in inside.items()) + '}'}
    # A folder that is the context or lies inside it is not denied: with "Broad folder" it may be the home folder.
    apart = [place for place in (outside() if denied is None else denied) if folder != place and folder not in place.parents]
    rules = {**{json.dumps(str(place)): '"deny"' for place in apart}, **rules}
    return '{extends=":read-only", filesystem={' + ', '.join(f'{key}={value}' for key, value in rules.items()) + '}}'


class Codex:
    name = 'Codex'
    effort = 'medium'

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        command = [self.executable]
        if context.session:
            command.extend(['fork', context.session])
        # The first message carries text from the meeting: the conversation starts read-only and asks for approval
        # of the rest, even if the settings of the person say otherwise. It can be changed inside it.
        command.extend(['-s', 'read-only', '-a', 'on-request'])
        if self.model:
            command.extend(['-m', self.model])
        return command

    def ask(self, context, question):
        with tempfile.TemporaryDirectory(prefix='meetintune-codex-') as directory:
            schema = Path(directory) / 'schema.json'
            answer = Path(directory) / 'answer.json'
            schema.write_text(json.dumps(SCHEMA))
            command = [self.executable, 'exec']
            if context.session:
                # fork queries a copy of the session; --ephemeral keeps that copy from being saved.
                command.extend(['fork', context.session])
            # --json writes the events of the query to the output; the token count comes from there.
            # --ignore-user-config: a `sandbox_mode` in the global settings would override the permission profile, and
            # its MCP servers and hooks ask for approvals a query with nobody in front of it cannot give.
            command.extend(['--json', '--skip-git-repo-check', '--ephemeral', '--ignore-user-config', '--ignore-rules',
                            '-c', 'default_permissions="meetintune"', '-c', f'permissions.meetintune={permissions(context)}',
                            '-c', 'approval_policy="never"',
                            '-c', f'model_reasoning_effort="{self.effort}"',
                            '--output-schema', str(schema), '-o', str(answer)])
            if self.model:
                command.extend(['-m', self.model])
            command.append('-')
            run = subprocess.run(command, input=f'{INSTRUCTIONS}\n{SEARCH_FIRST}\n\n{request_for(context, question)}', text=True, capture_output=True,
                                 cwd=context.workspace, timeout=TIMEOUT)
            tokens = read_tokens(run.stdout)
            try:
                if run.returncode:
                    raise ValueError(t('Invalid result'))
                return reply_from(json.loads(answer.read_text()), question, tokens)
            except (OSError, KeyError, TypeError, AttributeError, ValueError) as error:
                raise AgentError(t('Codex did not answer correctly (code {code}, {error}). '
                                   'Check its login and the selected context.',
                                   code=run.returncode, error=f'{type(error).__name__}: {error}'), tokens) from error


def read_tokens(events):
    fresh = cached = output = 0
    found = False
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        usage = event.get('usage') if isinstance(event, dict) and event.get('type') == 'turn.completed' else None
        if isinstance(usage, dict):
            found = True
            hit = count(usage.get('cached_input_tokens'))
            cached += hit
            fresh += max(0, count(usage.get('input_tokens')) - hit)  # input_tokens already includes the cache read.
            output += count(usage.get('output_tokens'))
    return spent(fresh, cached, output) if found else None
