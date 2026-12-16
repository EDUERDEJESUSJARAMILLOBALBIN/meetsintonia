import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .context import escaping_link
from .answer import AS_JSON, INSTRUCTIONS, TIMEOUT, AgentError, NeedsPermission, count, parse_object, reply_from, request_for, spent


# OpenCode edita, ejecuta comandos y lee fuera de la carpeta si nada se lo impide, y solo acepta reglas desde
# archivos de configuración. Cada consulta usa una copia temporal de la configuración global con estas reglas
# añadidas; la del usuario no cambia.
DENIED = ('edit', 'shell', 'webfetch', 'websearch', 'subagent', 'skill', 'generate_image', 'external_directory',
          'execute', 'question')
CONFIG = Path.home() / '.config/opencode'
# La carpeta de contexto puede traer su propio `opencode.json` y complementos en `.opencode/`, que OpenCode
# ejecutaría al arrancar, antes de aplicar ninguna regla. Una consulta no carga nada de la carpeta.
# OpenCode mira primero el nombre nuevo de la variable y luego el anterior: se fijan los dos.
WITHOUT_PROJECT_SETTINGS = {'OPENCODE_CONFIG_PROJECT_DISABLE': '1', 'OPENCODE_DISABLE_PROJECT_CONFIG': '1'}
# Variables que sustituirían la configuración de solo lectura por otra.
OVERRIDES = ('OPENCODE_CONFIG', 'OPENCODE_CONFIG_CONTENT', 'OPENCODE_CONFIG_DIR')


def environment(home, inherited=None):
    """Entorno de una consulta: la configuración de solo lectura de `home` y nada de la carpeta de contexto."""
    inherited = os.environ if inherited is None else inherited
    kept = {name: value for name, value in inherited.items() if name.upper() not in OVERRIDES}
    return {**kept, 'XDG_CONFIG_HOME': home, **WITHOUT_PROJECT_SETTINGS}


def read_only(settings):
    rules = [{'action': action, 'resource': '*', 'effect': 'deny'} for action in DENIED]
    policies = [{'action': 'tool.use', 'resource': f'{action}:*', 'effect': 'deny'} for action in DENIED]
    return {**settings, 'permissions': [*settings.get('permissions', []), *rules],
            'policies': [*settings.get('policies', []), *policies]}


# Un texto entre comillas, un comentario, o una coma antes de cerrar: lo que OpenCode admite y JSON no.
JSONC = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', re.DOTALL)


def without_comments(text):
    """JSON a partir de JSONC: quita comentarios y comas finales sin tocar lo que va entre comillas."""
    return JSONC.sub(lambda found: found.group(0) if found.group(0).startswith('"') else '', text)


def prepare(home, source=CONFIG):
    """Deja en `home` la configuración del usuario (proveedores, modelo) con las reglas de solo lectura."""
    folder = Path(home) / 'opencode'
    folder.mkdir()
    settings = {}
    try:
        for entry in source.iterdir():
            if entry.name not in ('opencode.json', 'opencode.jsonc'):
                (folder / entry.name).symlink_to(entry)
        written = next(file for file in (source / 'opencode.json', source / 'opencode.jsonc') if file.is_file())
        settings = json.loads(without_comments(written.read_text()))
    except (OSError, ValueError, StopIteration):
        pass  # Sin configuración global legible, la consulta usa los valores por defecto de OpenCode.
    (folder / 'opencode.json').write_text(json.dumps(read_only(settings if isinstance(settings, dict) else {})))


class OpenCode:
    name = 'OpenCode'
    # La copia de una conversación solo existe en `opencode run`: al abrirla en Terminal se modificaría.
    links = False

    def __init__(self, executable, model=None):
        self.executable = executable
        self.model = model

    def interactive(self, context):
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
        command = [self.executable]
        if self.model:
            command.extend(['--model', self.model])
        return command + ['--prompt']

    def ask(self, context, question):
        # OpenCode compara la ruta escrita y no su destino: un enlace dentro de la carpeta le deja leer fuera.
        link = None if 'links' in context.allow else escaping_link(context.workspace)
        if link is not None:
            found = f'el enlace «{link}» apunta fuera de la carpeta' if link else 'la carpeta es demasiado grande para revisar sus enlaces'
            raise NeedsPermission(f'OpenCode no consultó: {found} y OpenCode lo seguiría. Para permitirlo, activa '
                                  '«Enlaces que salen de la carpeta» en Permisos de la sesión, o elige otro agente.')
        with tempfile.TemporaryDirectory(prefix='sintonia-opencode-') as home:
            prepare(home)
            # --standalone: el servicio en segundo plano de OpenCode no vería esta configuración.
            command = [self.executable, 'run', '--standalone', '--format', 'json', '--archived']
            if self.model:
                command.extend(['--model', self.model])
            command.append(f'{INSTRUCTIONS}\n{AS_JSON}\n\n{request_for(context, question)}')
            run = subprocess.run(command, stdin=subprocess.DEVNULL, text=True, capture_output=True,
                                 cwd=context.workspace, timeout=TIMEOUT, env=environment(home))
        text, tokens = read_events(run.stdout)
        try:
            if run.returncode:
                raise ValueError('Resultado inválido')
            return reply_from(parse_object(text), question, tokens)
        except (KeyError, TypeError, AttributeError, ValueError) as error:
            raise AgentError(f'OpenCode no respondió correctamente (código {run.returncode}, '
                             f'{type(error).__name__}: {error}). '
                             'Revisa su proveedor con `opencode auth login` y el contexto seleccionado.', tokens) from error


def read_events(events):
    """Devuelve el último texto del agente y los tokens sumados de todos sus pasos."""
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
