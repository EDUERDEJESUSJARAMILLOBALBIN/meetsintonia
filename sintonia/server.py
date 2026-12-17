import hmac
import json
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .context import choose_folder
from .followup import launch, opening_message
from .whisper import MAX_WAV_BYTES


# El panel viaja dentro del paquete: así también está cuando se instala con pipx o uvx.
ROOT = Path(__file__).resolve().parent / 'panel'
ASSETS = {'/': ('index.html', 'text/html'), '/panel.css': ('panel.css', 'text/css'),
          '/panel.js': ('panel.js', 'text/javascript'), '/history.js': ('history.js', 'text/javascript'),
          '/microphone.js': ('microphone.js', 'text/javascript'),
          '/microphone-worklet.js': ('microphone-worklet.js', 'text/javascript'),
          # Marca y tipografía se sirven desde el propio panel: la política CSP no admite recursos de terceros.
          '/brand/logo-sobre-oscuro.svg': ('brand/logo-sobre-oscuro.svg', 'image/svg+xml'),
          '/brand/icono.svg': ('brand/icono.svg', 'image/svg+xml'),
          '/fonts/RedHatDisplay.ttf': ('fonts/RedHatDisplay.ttf', 'font/ttf'),
          '/fonts/RedHatText.ttf': ('fonts/RedHatText.ttf', 'font/ttf'),
          '/fonts/RedHatMono.ttf': ('fonts/RedHatMono.ttf', 'font/ttf')}


BOOT = time.time_ns()
# El panel solo carga sus propios archivos y ninguna otra página puede incrustarlo ni leer sus respuestas.
SECURITY_HEADERS = {
    'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
    # El panel solo necesita el micrófono y la captura de pestaña; el resto de permisos del navegador queda cerrado.
    'Permissions-Policy': 'microphone=(self), display-capture=(self), camera=(), geolocation=(), payment=(), usb=()',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Resource-Policy': 'same-origin',
}


def build():
    """Identifica el código en uso: cambia al reiniciar el proceso o al editar un archivo del panel.

    El panel lo compara con el que cargó y se recarga solo, para no quedarse con una versión anterior.
    """
    return f'{BOOT}-{max((ROOT / name).stat().st_mtime_ns for name, _kind in ASSETS.values())}'


def number(value):
    try:
        return int(value)
    except ValueError:
        raise ValueError('Solicitud inválida.') from None


NO_KEY = ('Abre el panel con el enlace que muestra Meet Sintonía al arrancar: da a este navegador la clave de '
          'acceso de este equipo, que todavía no tiene.')
SPENT = ('Ese enlace ya se usó o es de un arranque anterior. Copia el enlace más reciente que muestra '
         'Meet Sintonía en la terminal.')


class Entry:
    """Código de un solo uso que el enlace de arranque cambia por la clave de acceso.

    La clave no viaja en el enlace: lo que queda en el historial del navegador es un código ya gastado.
    """

    def __init__(self, key, announce=None):
        self.key = key
        self.announce = announce
        self.lock = threading.Lock()
        self.code = secrets.token_urlsafe(32)

    def redeem(self, code):
        with self.lock:
            if not isinstance(code, str) or not hmac.compare_digest(code.encode(), self.code.encode()):
                raise ValueError(SPENT)
            self.code = secrets.token_urlsafe(32)
        if self.announce:
            self.announce()  # Otro navegador necesita un enlace nuevo: el anterior ya no sirve.
        return {'key': self.key}


def serve(meeting, port, whisper, log_phrases=False, key=None, entry=None):
    return ThreadingHTTPServer(('127.0.0.1', port), handler_for(meeting, whisper, log_phrases, key, entry))


def handler_for(meeting, whisper, log_phrases=False, key=None, entry=None):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(8)
            super().setup()

        def log_message(self, *_args):
            pass

        def reply(self, body, content_type, status=200, download=None):
            self.send_response(status)
            self.send_header('Content-Type', f'{content_type}; charset=utf-8')
            if download:
                self.send_header('Content-Disposition', f'attachment; filename="{download}"')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            for name, value in SECURITY_HEADERS.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def json_reply(self, value, status=200):
            self.reply(json.dumps(value).encode(), 'application/json', status)

        def send_error(self, code, message=None, explain=None):
            self.reply(b'', 'text/plain', code)

        def valid_host(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def has_key(self):
            """`Host` y `Origin` solo frenan a otras páginas: otro programa del equipo los falsifica, la clave no."""
            given = self.headers.get('X-Sintonia-Key') or ''
            return key is None or hmac.compare_digest(given.encode(), key.encode())

        def do_GET(self):
            # Otra página no puede pedir datos del panel ni forzar una descarga: el navegador declara el origen.
            foreign = self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none')
            if not self.valid_host() or (foreign and self.path.startswith('/api/')):
                self.send_error(403)
            elif self.path.startswith('/api/') and not self.has_key():
                self.json_reply({'error': NO_KEY}, 401)
            elif self.path in ASSETS:
                name, kind = ASSETS[self.path]
                self.reply((ROOT / name).read_bytes(), kind)
            elif self.path == '/api/status':
                self.json_reply({**meeting.snapshot(), 'microphoneReady': whisper.ready, 'transcription': whisper.status(),
                                 'build': build()})
            elif self.path.startswith('/api/export?'):
                self.export_session()
            else:
                self.send_error(404)

        def export_session(self):
            session = parse_qs(urlsplit(self.path).query).get('session', [''])[0]
            try:
                name, text = meeting.export(session)
            except ValueError:
                self.send_error(404)
            else:
                self.reply(text.encode(), 'text/markdown', download=name)

        def do_POST(self):
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if not self.valid_host() or self.headers.get('Origin') != origin:
                self.send_error(403)
                return
            if self.path != '/api/enter' and not self.has_key():
                self.json_reply({'error': NO_KEY}, 401)
                return
            try:
                count = number(self.headers.get('Content-Length', '0'))
                if self.path == '/api/audio':
                    return self.transcribe_audio(count)
                if not 0 < count <= 10000 or self.headers.get_content_type() != 'application/json':
                    raise ValueError('Solicitud inválida.')
                values = json.loads(self.rfile.read(count))
                if not isinstance(values, dict):
                    raise ValueError('Solicitud inválida.')
                if self.path == '/api/enter':
                    if not entry:
                        raise ValueError(SPENT)
                    self.json_reply(entry.redeem(values.get('code')))
                elif self.path == '/api/sessions':
                    self.json_reply(self.change_sessions(values))
                elif self.path == '/api/questions':
                    action = values.get('action')
                    if action not in ('delete', 'open', 'ask') or not isinstance(values.get('id'), int):
                        raise ValueError('Solicitud inválida.')
                    if action == 'open':
                        agent, context, question = meeting.follow_up(values['id'])
                        launch(agent.interactive(context), context.workspace, opening_message(question, agent.name))
                        self.json_reply({'opened': agent.name})
                    elif action == 'ask':
                        self.json_reply(meeting.ask(values['id']))
                    else:
                        self.json_reply(meeting.delete_question(values['id']))
                elif self.path == '/api/transcription':
                    if not hasattr(whisper, 'select') or not isinstance(values.get('engine'), str):
                        raise ValueError('Solicitud inválida.')
                    if meeting.state != 'idle':
                        raise ValueError('Detén la escucha para cambiar la transcripción.')
                    self.json_reply(whisper.select(values['engine']))
                elif self.path == '/api/agents':
                    if values.get('action') != 'detect':
                        raise ValueError('Solicitud inválida.')
                    self.json_reply(meeting.detect_agents())
                elif self.path == '/api/folder':
                    self.json_reply({'workspace': choose_folder()})
                elif self.path == '/api/listen':
                    action = values.get('action')
                    source = values.get('source', 'meeting')
                    if action not in ('start', 'pause', 'resume', 'stop') or source not in ('meeting', 'microphone'):
                        raise ValueError('Control de escucha inválido.')
                    self.json_reply(meeting.command(action, source))
                else:
                    self.send_error(404)
            except TypeError:
                self.json_reply({'error': 'Solicitud inválida.'}, 400)
            except ValueError as error:
                self.json_reply({'error': str(error)}, 400)
            except (OSError, subprocess.SubprocessError):
                self.json_reply({'error': 'No se pudo completar la acción local. Puedes escribir la ruta de la carpeta.'}, 503)
            except RuntimeError as error:
                self.json_reply({'error': str(error)}, 503)

        @staticmethod
        def change_sessions(values):
            action = values.get('action')
            if action == 'create':
                return meeting.create_session(values.get('name'))
            if action == 'select':
                return meeting.select_session(values.get('id'))
            if action == 'delete':
                return meeting.delete_session(values.get('id'))
            if action == 'rename':
                return meeting.rename_session(values.get('id'), values.get('name'))
            if action == 'context':
                return meeting.save_context(values.get('workspace'), values.get('agent'), values.get('session'),
                                            values.get('vocabulary'), values.get('language'),
                                            values.get('sources'), values.get('allow'), values.get('reply'))
            raise ValueError('Solicitud inválida.')

        def transcribe_audio(self, count):
            if not 0 < count <= MAX_WAV_BYTES or self.headers.get_content_type() != 'audio/wav':
                raise ValueError('Fragmento de audio inválido.')
            generation = number(self.headers.get('X-Sintonia-Generation', '0'))
            meeting.check_microphone(generation)
            audio = self.rfile.read(count)
            context = meeting.context
            text = whisper.transcribe(audio, context.vocabulary if context else '', meeting.language)
            result = meeting.accept_mic_text(generation, text)
            if log_phrases:
                outcome = result['text'] or ('espera continuación' if result['continuation'] else 'sin pregunta')
                print(f'Frase de {(len(audio) - 44) / 32000:.1f} s: {text!r} -> {outcome}', file=sys.stderr, flush=True)
            self.json_reply(result)

    return Handler
