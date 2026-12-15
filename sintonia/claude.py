import json
import os
import subprocess

from .answer import INSTRUCTIONS, SCHEMA, TIMEOUT, AgentError, Reply, count, read_answer, request_for, spent


class Claude:
    name = 'Claude Code'

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
        command = [self.executable]
        if context.session:
            command.extend(['--resume', context.session, '--fork-session'])
        if self.model:
            command.extend(['--model', self.model])
        return command

    def ask(self, context, question):
        command = [self.executable, '-p', '--no-session-persistence', '--restricted',
                   '--strict-mcp-config', '--permission-mode', 'dontAsk', '--permission-prompts', 'none',
                   '--tools', 'Read,Glob,Grep', '--no-chrome', '--effort', 'low', '--max-turns', '20',
                   '--output-format', 'json',
                   '--json-schema', json.dumps(SCHEMA), '--append-system-prompt', INSTRUCTIONS]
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
                raise ValueError('Resultado inválido')
            return Reply(read_answer(response['structured_output'], question), tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            reason = response.get('subtype') if isinstance(response, dict) else None
            raise AgentError(f'Claude Code no respondió correctamente ({reason or "salida inválida"}, código {run.returncode}, '
                             f'{type(error).__name__}: {error}). '
                             'Revisa su inicio de sesión y el contexto seleccionado.', tokens) from error


def read_tokens(response):
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return None
    # Escribir en caché se cobra como entrada nueva; solo la lectura de caché va aparte.
    fresh = count(usage.get('input_tokens')) + count(usage.get('cache_creation_input_tokens'))
    return spent(fresh, usage.get('cache_read_input_tokens'), usage.get('output_tokens'))
