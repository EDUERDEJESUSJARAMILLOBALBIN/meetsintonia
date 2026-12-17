import json
import subprocess

from .answer import INSTRUCTIONS, SCHEMA, TIMEOUT, AgentError, count, reply_from, request_for, spent
from .i18n import t


# Antigravity writes files and runs commands if nothing stops it. These rules hold only for the query
# and do not change the settings of the user: they deny writing, running, using MCP and opening the web.
# The normal mode (empty agentMode) avoids the automatic mode, which allows reading outside the context folder.
READ_ONLY = {'agentMode': '', 'permissions': {'deny': [
    'write_file(*)', 'command(*)', 'mcp(*)', 'read_url(*)', 'execute_url(*)', 'download_url(*)']}}
# Without this notice the agent tries to search with the terminal and, unable to, answers that it found nothing.
NO_TERMINAL = ('In this query you have no terminal: do not run commands. Search only with your tools for searching '
               'text, listing folders and reading files, which are allowed inside the folder.')


class Antigravity:
    name = 'Antigravity'
    # Antigravity resumes a conversation but does not copy it: querying it would change it.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        command = [self.executable]
        if self.model:
            command.extend(['--model', self.model])
        return command + ['--prompt-interactive']

    def ask(self, context, question):
        prompt = f'{INSTRUCTIONS}\n{NO_TERMINAL}\n\n{request_for(context, question)}'
        command = [self.executable, '--print', prompt, '--settings', json.dumps(READ_ONLY),
                   '--output-format', 'json', '--json-schema', json.dumps(SCHEMA),
                   '--print-timeout', f'{TIMEOUT - 10}s']
        if self.model:
            command.extend(['--model', self.model])
        # With the input closed the agent waits for nothing from the panel.
        run = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True,
                             cwd=context.workspace, timeout=TIMEOUT)
        response = tokens = None
        try:
            response = json.loads(run.stdout)
            tokens = read_tokens(response)
            if run.returncode or response.get('status') != 'SUCCESS':
                raise ValueError(response.get('error') or t('Invalid result'))
            return reply_from(response['structured_output'], question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            status = response.get('status') if isinstance(response, dict) else None
            detail = str(response.get('error') or '') if isinstance(response, dict) else ''
            if 'quota' in detail.lower() or 'RESOURCE_EXHAUSTED' in run.stderr:
                raise AgentError(t('Antigravity reached the usage limit of your account: {detail} '
                                   'Choose another agent until it resets.',
                                   detail=detail[:200] or t('quota exhausted')), tokens) from error
            # No answer and a correct status: the agent asked for a permission the query does not grant.
            reason = t('it asked for a permission the query does not grant') if status == 'SUCCESS' else status or t('invalid output')
            raise AgentError(t('Antigravity did not answer correctly ({reason}, code {code}, {error}). '
                               'Check its login with `agy login` and the selected context.',
                               reason=reason, code=run.returncode, error=f'{type(error).__name__}: {error}'), tokens) from error


def read_tokens(response):
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return None
    # input_tokens does not include what was read from cache; reasoning is billed as output.
    return spent(usage.get('input_tokens'), usage.get('cache_read_tokens'),
                 count(usage.get('output_tokens')) + count(usage.get('thinking_tokens')))
