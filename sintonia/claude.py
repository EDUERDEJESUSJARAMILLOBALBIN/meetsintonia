import json
import os
import subprocess

from .answer import SCHEMA, SECRET_FILES, TIMEOUT, AgentError, count, instructions_for, reply_from, request_for, spent


# Herramientas según las fuentes de la sesión. La web es solo el buscador: sin WebFetch el agente no puede
# abrir una dirección armada con contenido de la carpeta.
TOOLS = {'folder': 'Read,Glob,Grep', 'both': 'Read,Glob,Grep,WebSearch', 'web': 'WebSearch'}

# Niega leer y buscar dentro de archivos de secretos, aunque estén en la carpeta de contexto.
NO_SECRET_FILES = json.dumps({'permissions': {'deny': [f'Read({pattern})' for pattern in SECRET_FILES]}})


class Claude:
    name = 'Claude Code'
    web = True

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
        # El primer mensaje trae texto de la reunión: la conversación pide aprobación para cada acción, aunque la
        # configuración de la persona las apruebe solas. Dentro de la conversación se puede cambiar.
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
            # En modo dontAsk la búsqueda se niega salvo que se permita de forma explícita.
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
                raise ValueError('Resultado inválido')
            return reply_from(response['structured_output'], question, tokens)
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
