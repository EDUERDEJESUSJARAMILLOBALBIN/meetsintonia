import json
import subprocess
import tempfile
from pathlib import Path

from .answer import AS_JSON, INSTRUCTIONS, TIMEOUT, AgentError, parse_object, reply_from, request_for, spent


# Copilot edita archivos y ejecuta comandos si se le permite. Las reglas de negación valen solo para la consulta
# y ganan a cualquier permiso guardado. Sin terminal, lo que pediría aprobación (como leer fuera de la carpeta) se niega.
READ_ONLY = ['--deny-tool', 'shell', '--deny-tool', 'write', '--deny-tool', 'memory', '--deny-url', '*',
             '--disable-builtin-mcps', '--disallow-temp-dir', '--no-ask-user']


class Copilot:
    name = 'Copilot'
    # Copilot reanuda una conversación pero no la copia: consultarla la modificaría.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
        command = [self.executable]
        if self.model:
            command.extend(['--model', self.model])
        return command + ['--interactive']

    def ask(self, context, question):
        with tempfile.TemporaryDirectory(prefix='sintonia-copilot-') as directory:
            usage = Path(directory) / 'uso.json'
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
                raise ValueError('Resultado inválido')
            return reply_from(parse_object(final_message(run.stdout)), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise AgentError(f'Copilot no respondió correctamente (código {run.returncode}, '
                             f'{type(error).__name__}: {error}). '
                             'Revisa su inicio de sesión con `copilot login` y el contexto seleccionado.', tokens) from error


def final_message(events):
    """Texto de la respuesta final entre los eventos, uno por línea, que escribe Copilot."""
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
        # Escribir en caché se cobra como entrada nueva; solo la lectura de caché va aparte.
        return spent((amount('input') or 0) + (amount('cache_write') or 0), amount('cache_read'), amount('output'))
    except (OSError, KeyError, TypeError, AttributeError, ValueError):
        return None
