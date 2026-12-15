import json
import subprocess

from .answer import INSTRUCTIONS, SCHEMA, TIMEOUT, AgentError, Reply, count, read_answer, request_for, spent


# Antigravity escribe archivos y ejecuta comandos si nada se lo impide. Estas reglas valen solo para la consulta
# y no cambian la configuración del usuario: niegan escribir, ejecutar, usar MCP y abrir la web.
# El modo normal (agentMode vacío) evita el modo automático, que permite leer fuera de la carpeta de contexto.
READ_ONLY = {'agentMode': '', 'permissions': {'deny': [
    'write_file(*)', 'command(*)', 'mcp(*)', 'read_url(*)', 'execute_url(*)', 'download_url(*)']}}
# Sin este aviso el agente intenta buscar con la terminal y, al no poder, responde que no encontró nada.
NO_TERMINAL = ('En esta consulta no tienes terminal: no ejecutes comandos. Busca solo con tus herramientas de buscar '
               'texto, listar carpetas y leer archivos, que sí están permitidas dentro de la carpeta.')


class Antigravity:
    name = 'Antigravity'
    # Antigravity reanuda una conversación pero no la copia: consultarla la modificaría.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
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
        # Con la entrada cerrada el agente no espera nada del panel.
        run = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True,
                             cwd=context.workspace, timeout=TIMEOUT)
        response = tokens = None
        try:
            response = json.loads(run.stdout)
            tokens = read_tokens(response)
            if run.returncode or response.get('status') != 'SUCCESS':
                raise ValueError(response.get('error') or 'Resultado inválido')
            return Reply(read_answer(response['structured_output'], question), tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            status = response.get('status') if isinstance(response, dict) else None
            detail = str(response.get('error') or '') if isinstance(response, dict) else ''
            if 'quota' in detail.lower() or 'RESOURCE_EXHAUSTED' in run.stderr:
                raise AgentError(f'Antigravity llegó al límite de uso de tu cuenta: {detail[:200] or "cuota agotada"} '
                                 'Elige otro agente mientras se restablece.', tokens) from error
            # Sin respuesta y con estado correcto: el agente pidió un permiso que la consulta no concede.
            reason = 'pidió un permiso que la consulta no concede' if status == 'SUCCESS' else status or 'salida inválida'
            raise AgentError(f'Antigravity no respondió correctamente ({reason}, código {run.returncode}, '
                             f'{type(error).__name__}: {error}). '
                             'Revisa su inicio de sesión con `agy login` y el contexto seleccionado.', tokens) from error


def read_tokens(response):
    usage = response.get('usage') if isinstance(response, dict) else None
    if not isinstance(usage, dict):
        return None
    # input_tokens no incluye lo leído de caché; el razonamiento se cobra como salida.
    return spent(usage.get('input_tokens'), usage.get('cache_read_tokens'),
                 count(usage.get('output_tokens')) + count(usage.get('thinking_tokens')))
