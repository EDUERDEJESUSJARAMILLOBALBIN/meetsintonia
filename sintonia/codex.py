import json
import subprocess
import tempfile
from pathlib import Path

from .answer import INSTRUCTIONS, SCHEMA, SECRET_FILES, TIMEOUT, AgentError, count, reply_from, request_for, spent


# Codex a veces contesta show=false sin abrir ningún archivo; con esta línea busca antes de rendirse.
SEARCH_FIRST = ('Antes de indicar show=false ejecuta al menos una búsqueda en la carpeta (por ejemplo `rg`) con las '
                'palabras de la pregunta y sus traducciones, y lee el archivo más relacionado.')


# Fuera de la carpeta personal también hay archivos ajenos al proyecto: temporales, otros discos y lo compartido
# entre cuentas. Negar el disco entero no sirve: Codex necesita leer los programas del sistema para buscar.
SHARED = ('/tmp', '/private/tmp', '/var/tmp', '/Volumes', '/Users/Shared', '/mnt', '/media', '/run/media')


def outside():
    """Carpetas de este equipo que una consulta no lee, salvo la parte que sea la carpeta de contexto."""
    folders = [Path.home(), Path(tempfile.gettempdir()).resolve(), *(Path(folder) for folder in SHARED)]
    return list(dict.fromkeys(folder for folder in folders if folder.is_dir()))


def permissions(context, denied=None):
    """Perfil de permisos de Codex para una consulta, en TOML: solo lectura y solo la carpeta de contexto.

    El modo `read-only` de Codex impide escribir, pero deja leer todo el disco. Este perfil niega además la
    carpeta personal y las demás de `outside`, salvo la de contexto, y sin el permiso de la sesión, los archivos
    de secretos.
    """
    folder = Path(context.workspace)
    inside = {'"."': '"read"'}
    if 'secrets' not in context.allow:
        inside.update({json.dumps(pattern): '"deny"' for pattern in SECRET_FILES})
    rules = {'":workspace_roots"': '{' + ', '.join(f'{key}={value}' for key, value in inside.items()) + '}'}
    # Una carpeta que es el contexto o está dentro de él no se niega: con «Carpeta amplia» puede ser la personal.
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
        """Comando que abre una conversación para seguir una pregunta; el mensaje inicial va al final."""
        command = [self.executable]
        if context.session:
            command.extend(['fork', context.session])
        # El primer mensaje trae texto de la reunión: la conversación empieza en solo lectura y pide aprobación
        # para lo demás, aunque la configuración de la persona diga otra cosa. Dentro de ella se puede cambiar.
        command.extend(['-s', 'read-only', '-a', 'on-request'])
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
            # --ignore-user-config: un `sandbox_mode` en la configuración global anularía el perfil de permisos, y
            # sus servidores MCP y hooks piden aprobaciones que una consulta sin persona delante no puede dar.
            command.extend(['--json', '--skip-git-repo-check', '--ephemeral', '--ignore-user-config', '--ignore-rules',
                            '-c', 'default_permissions="sintonia"', '-c', f'permissions.sintonia={permissions(context)}',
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
                    raise ValueError('Resultado inválido')
                return reply_from(json.loads(answer.read_text()), question, tokens)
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
