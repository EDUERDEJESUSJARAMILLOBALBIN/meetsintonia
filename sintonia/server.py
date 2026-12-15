import json
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .context import choose_folder
from .followup import launch, opening_message
from .whisper import MAX_WAV_BYTES


ROOT = Path(__file__).resolve().parent.parent
ASSETS = {'/': ('index.html', 'text/html'), '/panel.css': ('panel.css', 'text/css'),
          '/panel.js': ('panel.js', 'text/javascript'), '/history.js': ('history.js', 'text/javascript'),
          '/microphone.js': ('microphone.js', 'text/javascript'),
          '/microphone-worklet.js': ('microphone-worklet.js', 'text/javascript')}


BOOT = time.time_ns()
# El panel solo carga sus propios archivos y ninguna otra página puede incrustarlo ni leer sus respuestas.
SECURITY_HEADERS = {
    'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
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


def serve(meeting, port, whisper, log_phrases=False):
    return ThreadingHTTPServer(('127.0.0.1', port), handler_for(meeting, whisper, log_phrases))


def handler_for(meeting, whisper, log_phrases=False):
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

        def valid_host(self):
            return self.headers.get('Host') == f'127.0.0.1:{self.server.server_port}'

        def do_GET(self):
            if not self.valid_host():
                self.send_error(403)
            elif self.path in ASSETS:
                name, kind = ASSETS[self.path]
                self.reply((ROOT / name).read_bytes(), kind)
            elif self.path == '/api/status':
                self.json_reply({**meeting.snapshot(), 'microphoneReady': whisper.ready, 'build': build()})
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
            try:
                count = int(self.headers.get('Content-Length', '0'))
                if self.path == '/api/audio':
                    return self.transcribe_audio(count)
                if not 0 < count <= 10000 or self.headers.get_content_type() != 'application/json':
                    raise ValueError('Solicitud inválida.')
                values = json.loads(self.rfile.read(count))
                if not isinstance(values, dict):
                    raise ValueError('Solicitud inválida.')
                if self.path == '/api/sessions':
                    self.json_reply(self.change_sessions(values))
                elif self.path == '/api/questions':
                    action = values.get('action')
                    if action not in ('delete', 'open') or not isinstance(values.get('id'), int):
                        raise ValueError('Solicitud inválida.')
                    if action == 'open':
                        agent, context, question = meeting.follow_up(values['id'])
                        launch(agent.interactive(context), context.workspace, opening_message(question, agent.name))
                        self.json_reply({'opened': agent.name})
                    else:
                        self.json_reply(meeting.delete_question(values['id']))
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
            except (ValueError, TypeError) as error:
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
                                            values.get('vocabulary'))
            raise ValueError('Solicitud inválida.')

        def transcribe_audio(self, count):
            if not 0 < count <= MAX_WAV_BYTES or self.headers.get_content_type() != 'audio/wav':
                raise ValueError('Fragmento de audio inválido.')
            generation = int(self.headers.get('X-Sintonia-Generation', '0'))
            meeting.check_microphone(generation)
            audio = self.rfile.read(count)
            context = meeting.context
            text = whisper.transcribe(audio, context.vocabulary if context else '')
            result = meeting.accept_mic_text(generation, text)
            if log_phrases:
                outcome = result['text'] or ('espera continuación' if result['continuation'] else 'sin pregunta')
                print(f'Frase de {(len(audio) - 44) / 32000:.1f} s: {text!r} -> {outcome}', file=sys.stderr, flush=True)
            self.json_reply(result)

    return Handler
