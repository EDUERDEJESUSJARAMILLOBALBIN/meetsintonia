import json
import os
import subprocess

from .answer import SCHEMA, SECRET_FILES, TIMEOUT, AgentError, count, instructions_for, reply_from, request_for, spent
from .i18n import t


# Tools by the sources of the session. The web is the search engine alone: without WebFetch the agent cannot
# open an address built with content from the folder.
TOOLS = {'folder': 'Read,Glob,Grep', 'both': 'Read,Glob,Grep,WebSearch', 'web': 'WebSearch'}

# Denies reading and searching inside secret files, even when they are in the context folder.
NO_SECRET_FILES = json.dumps({'permissions': {'deny': [f'Read({pattern})' for pattern in SECRET_FILES]}})


class Claude:
    name = 'Claude Code'
    web = True

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        # The first message carries text from the meeting: the conversation asks for approval of each action, even
        # if the settings of the person approve them on their own. It can be changed inside the conversation.
        command = [self.executable, '--permission-mode', 'default']
        if context.session:
            command.extend(['--resume', context.session, '--fork-session'])
        if self.model:
            command.extend(['--model', self.model])
        return command

    def ask(self, context, question):
        command = [self.executable, '-p', '--no-session-persistence', '--restricted',
                   '--strict-mcp-config', '--permission-mode', 'dontAsk', '--permission-prompts', 'none',
                   '--tools', TOOLS.get(context.sources, TOOLS['folder']), '--no-chrome', '--effort', 'low',
                   '--max-turns', '20', '--output-format', 'json',
                   '--json-schema', json.dumps(SCHEMA), '--append-system-prompt', instructions_for(context)]
        if 'secrets' not in context.allow:
            command.extend(['--settings', NO_SECRET_FILES])
        if context.sources != 'folder':
            # In dontAsk mode the search is denied unless it is allowed explicitly.
            command.append('--allowedTools=WebSearch')
        if context.session:
            command.extend(['--resume', context.session, '--fork-session'])
        if self.model:
            command.extend(['--model', self.model])
        env = os.environ.copy()
        env.pop('CLAUDECODE', None)
        run = subprocess.run(command, input=request_for(context, question), text=True, capture_output=True,
                             cwd=context.workspace, timeout=TIMEOUT, env=env)
        response = tokens = None
        try:
            response = json.loads(run.stdout)
            tokens = read_tokens(response)
            if run.returncode or response.get('is_error'):
                raise ValueError(t('Invalid result'))
            return reply_from(response['structured_output'], question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            reason = response.get('subtype') if isinstance(response, dict) else None
            raise AgentError(t('Claude Code did not answer correctly ({reason}, code {code}, {error}). '
                               'Check its login and the selected context.', reason=reason or t('invalid output'),
                               code=run.returncode, error=f'{type(error).__name__}: {error}'), tokens) from error


def read_tokens(response):
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return None
    # Writing to cache is billed as fresh input; only the cache read goes apart.
    fresh = count(usage.get('input_tokens')) + count(usage.get('cache_creation_input_tokens'))
    return spent(fresh, usage.get('cache_read_input_tokens'), usage.get('output_tokens'))
