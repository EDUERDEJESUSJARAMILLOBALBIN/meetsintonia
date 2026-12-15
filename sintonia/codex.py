import json
import subprocess
import tempfile
from pathlib import Path

from .answer import INSTRUCTIONS, SCHEMA, TIMEOUT, AgentError, Reply, count, read_answer, request_for, spent


class Codex:
    name = 'Codex'

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
        command = [self.executable]
        if context.session:
            command.extend(['fork', context.session])
        if self.model:
            command.extend(['-m', self.model])
        return command

    def ask(self, context, question):
        with tempfile.TemporaryDirectory(prefix='sintonia-codex-') as directory:
            schema = Path(directory) / 'esquema.json'
            answer = Path(directory) / 'respuesta.json'
            schema.write_text(json.dumps(SCHEMA))
            command = [self.executable, 'exec']
            if context.session:
                # fork consulta una copia de la sesión; --ephemeral evita guardar esa copia.
                command.extend(['fork', context.session])
            # --json escribe los eventos de la consulta en la salida; de ahí sale el conteo de tokens.
            command.extend(['--json', '--skip-git-repo-check', '--ephemeral',
                            '-c', 'sandbox_mode="read-only"', '-c', 'approval_policy="never"',
                            '-c', 'model_reasoning_effort="low"',
                            '--output-schema', str(schema), '-o', str(answer)])
            if self.model:
                command.extend(['-m', self.model])
            command.append('-')
            run = subprocess.run(command, input=f'{INSTRUCTIONS}\n\n{request_for(context, question)}', text=True, capture_output=True,
                                 cwd=context.workspace, timeout=TIMEOUT)
            tokens = read_tokens(run.stdout)
            try:
                if run.returncode:
                    raise ValueError('Resultado inválido')
                return Reply(read_answer(json.loads(answer.read_text()), question), tokens)
            except (OSError, KeyError, TypeError, AttributeError, ValueError) as error:
                raise AgentError(f'Codex no respondió correctamente (código {run.returncode}, '
                                 f'{type(error).__name__}: {error}). '
                                 'Revisa su inicio de sesión y el contexto seleccionado.', tokens) from error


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
            fresh += max(0, count(usage.get('input_tokens')) - hit)  # input_tokens ya incluye lo leído de caché.
            output += count(usage.get('output_tokens'))
    return spent(fresh, cached, output) if found else None
