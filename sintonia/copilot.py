import json
import subprocess
import tempfile
from pathlib import Path

from .answer import AS_JSON, INSTRUCTIONS, TIMEOUT, AgentError, parse_object, reply_from, request_for, spent
from .i18n import t


# Copilot edits files and runs commands if it is allowed to. The deny rules hold only for the query
# and beat any saved permission. Without a terminal, what would ask for approval (like reading outside the folder) is denied.
READ_ONLY = ['--deny-tool', 'shell', '--deny-tool', 'write', '--deny-tool', 'memory', '--deny-url', '*',
             '--disable-builtin-mcps', '--disallow-temp-dir', '--no-ask-user']


class Copilot:
    name = 'Copilot'
    # Copilot resumes a conversation but does not copy it: querying it would change it.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Command that opens a conversation to follow up on a question; the opening message goes last."""
        command = [self.executable]
        if self.model:
            command.extend(['--model', self.model])
        return command + ['--interactive']

    def ask(self, context, question):
        with tempfile.TemporaryDirectory(prefix='sintonia-copilot-') as directory:
            usage = Path(directory) / 'usage.json'
            command = [self.executable, '--prompt', f'{INSTRUCTIONS}\n{AS_JSON}\n\n{request_for(context, question)}',
                       *READ_ONLY, '--output-format', 'json', '--stream', 'off', '--no-auto-update',
                       '--usage-output-file', str(usage)]
            if self.model:
                command.extend(['--model', self.model])
            run = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True,
                                 cwd=context.workspace, timeout=TIMEOUT)
            tokens = read_tokens(usage)
        try:
            if run.returncode:
                raise ValueError(t('Invalid result'))
            return reply_from(parse_object(final_message(run.stdout)), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise AgentError(t('Copilot did not answer correctly (code {code}, {error}). '
                               'Check its login with `copilot login` and the selected context.',
                               code=run.returncode, error=f'{type(error).__name__}: {error}'), tokens) from error


def final_message(events):
    """Text of the final answer among the events, one per line, that Copilot writes."""
    answer = ''
    for line in events.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        data = event.get('data') if isinstance(event, dict) else None
        if isinstance(data, dict) and event.get('type') == 'assistant.message' and data.get('phase') == 'final_answer':
            answer = str(data.get('content') or '')
    return answer


def read_tokens(path):
    try:
        details = json.loads(path.read_text())['tokenDetails']
        amount = lambda key: (details.get(key) or {}).get('tokenCount')
        # Writing to cache is billed as fresh input; only the cache read goes apart.
        return spent((amount('input') or 0) + (amount('cache_write') or 0), amount('cache_read'), amount('output'))
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        return None
