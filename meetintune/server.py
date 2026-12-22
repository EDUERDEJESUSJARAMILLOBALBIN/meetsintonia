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

from . import i18n
from .context import choose_folder
from .followup import launch, opening_message
from .i18n import N_, t
from .whisper import MAX_WAV_BYTES


# The panel travels inside the package: that way it is also there when installed with pipx or uvx.
ROOT = Path(__file__).resolve().parent / 'panel'
ASSETS = {'/': ('index.html', 'text/html'), '/panel.css': ('panel.css', 'text/css'),
          '/panel.js': ('panel.js', 'text/javascript'), '/history.js': ('history.js', 'text/javascript'),
          '/microphone.js': ('microphone.js', 'text/javascript'),
          '/microphone-worklet.js': ('microphone-worklet.js', 'text/javascript'),
          '/i18n.js': ('i18n.js', 'text/javascript'), '/locales/es.json': ('locales/es.json', 'application/json'),
          # Brand and fonts are served by the panel itself: the CSP policy admits no third-party resources.
          '/brand/logo-on-dark.svg': ('brand/logo-on-dark.svg', 'image/svg+xml'),
          '/brand/icon.svg': ('brand/icon.svg', 'image/svg+xml'),
          '/fonts/RedHatDisplay.ttf': ('fonts/RedHatDisplay.ttf', 'font/ttf'),
          '/fonts/RedHatText.ttf': ('fonts/RedHatText.ttf', 'font/ttf'),
          '/fonts/RedHatMono.ttf': ('fonts/RedHatMono.ttf', 'font/ttf')}


BOOT = time.time_ns()
# The panel only loads its own files and no other page can embed it or read its replies.
SECURITY_HEADERS = {
    'Content-Security-Policy': "default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; "
                               "form-action 'self'; frame-ancestors 'none'",
    # The panel only needs the microphone and tab capture; the rest of the browser permissions stay closed.
    'Permissions-Policy': 'microphone=(self), display-capture=(self), camera=(), geolocation=(), payment=(), usb=()',
    'Cross-Origin-Opener-Policy': 'same-origin',
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'DENY',
    'Referrer-Policy': 'no-referrer',
    'Cross-Origin-Resource-Policy': 'same-origin',
}


def build():
    """Identifies the code in use: it changes when the process restarts or a panel file is edited.

    The panel compares it with the one it loaded and reloads itself, so it does not stay on an earlier version.
    """
    return f'{BOOT}-{max((ROOT / name).stat().st_mtime_ns for name, _kind in ASSETS.values())}'


def number(value):
    try:
        return int(value)
    except ValueError:
        raise ValueError(t('Invalid request.')) from None


NO_KEY = N_('This browser does not have the access key of this computer yet. In the terminal where Meet in Tune is '
            'running, copy the last link, the one that starts with http://127.0.0.1, and open it here. Each link works '
            'once: after it is used, the terminal shows a new one for the next browser. If you closed that terminal, '
            'start Meet in Tune again with --open and it opens with the key.')
SPENT = N_('That link was already used or comes from an earlier start. Copy the most recent link Meet in Tune '
           'shows in the terminal.')


class Entry:
    """Single-use code the start link exchanges for the access key.

    The key does not travel in the link: what stays in the browser history is a code already spent.
    """

    def __init__(self, key, announce=None):
        self.key = key
        self.announce = announce
        self.lock = threading.Lock()
        self.code = secrets.token_urlsafe(32)

    def redeem(self, code):
        with self.lock:
            if not isinstance(code, str) or not hmac.compare_digest(code.encode(), self.code.encode()):
                raise ValueError(t(SPENT))
            self.code = secrets.token_urlsafe(32)
        if self.announce:
            self.announce()  # Another browser needs a new link: the previous one no longer works.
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

        def speak(self):
            """The panel says its language on every request: the messages of the reply come in it."""
            i18n.use(self.headers.get('X-MeetInTune-Language'))

        def has_key(self):
            """`Host` and `Origin` only stop other pages: another program on the computer can fake them, not the key."""
            given = self.headers.get('X-MeetInTune-Key') or ''
            return key is None or hmac.compare_digest(given.encode(), key.encode())

        def do_GET(self):
            self.speak()
            # Another page cannot ask for panel data or force a download: the browser declares the origin.
            foreign = self.headers.get('Sec-Fetch-Site') not in (None, 'same-origin', 'none')
            if not self.valid_host() or (foreign and self.path.startswith('/api/')):
                self.send_error(403)
            elif self.path.startswith('/api/') and not self.has_key():
                self.json_reply({'error': t(NO_KEY)}, 401)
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
            self.speak()
            origin = f'http://127.0.0.1:{self.server.server_port}'
            if not self.valid_host() or self.headers.get('Origin') != origin:
                self.send_error(403)
                return
            if self.path != '/api/enter' and not self.has_key():
                self.json_reply({'error': t(NO_KEY)}, 401)
                return
            try:
                count = number(self.headers.get('Content-Length', '0'))
                if self.path == '/api/audio':
                    return self.transcribe_audio(count)
                if not 0 < count <= 10000 or self.headers.get_content_type() != 'application/json':
                    raise ValueError(t('Invalid request.'))
                values = json.loads(self.rfile.read(count))
                if not isinstance(values, dict):
                    raise ValueError(t('Invalid request.'))
                if self.path == '/api/enter':
                    if not entry:
                        raise ValueError(t(SPENT))
                    self.json_reply(entry.redeem(values.get('code')))
                elif self.path == '/api/sessions':
                    self.json_reply(self.change_sessions(values))
                elif self.path == '/api/questions':
                    action = values.get('action')
                    if action not in ('delete', 'open', 'ask') or not isinstance(values.get('id'), int):
                        raise ValueError(t('Invalid request.'))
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
                        raise ValueError(t('Invalid request.'))
                    if meeting.state != 'idle':
                        raise ValueError(t('Stop listening to change the transcription.'))
                    self.json_reply(whisper.select(values['engine']))
                elif self.path == '/api/agents':
                    if values.get('action') != 'detect':
                        raise ValueError(t('Invalid request.'))
                    self.json_reply(meeting.detect_agents())
                elif self.path == '/api/folder':
                    self.json_reply({'workspace': choose_folder()})
                elif self.path == '/api/listen':
                    action = values.get('action')
                    source = values.get('source', 'meeting')
                    if action not in ('start', 'pause', 'resume', 'stop') or source not in ('meeting', 'microphone'):
                        raise ValueError(t('Invalid listening control.'))
                    self.json_reply(meeting.command(action, source))
                else:
                    self.send_error(404)
            except TypeError:
                self.json_reply({'error': t('Invalid request.')}, 400)
            except ValueError as error:
                self.json_reply({'error': str(error)}, 400)
            except (OSError, subprocess.SubprocessError):
                self.json_reply({'error': t('The local action could not be completed. You can type the folder path.')}, 503)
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
            raise ValueError(t('Invalid request.'))

        def transcribe_audio(self, count):
            if not 0 < count <= MAX_WAV_BYTES or self.headers.get_content_type() != 'audio/wav':
                raise ValueError(t('Invalid audio chunk.'))
            generation = number(self.headers.get('X-MeetInTune-Generation', '0'))
            meeting.check_microphone(generation)
            audio = self.rfile.read(count)
            context = meeting.context
            text = whisper.transcribe(audio, context.vocabulary if context else '', meeting.language)
            result = meeting.accept_mic_text(generation, text)
            if log_phrases:
                outcome = result['text'] or (t('waiting for the rest') if result['continuation'] else t('no question'))
                print(t('Phrase of {seconds} s: {text} -> {outcome}', seconds=f'{(len(audio) - 44) / 32000:.1f}',
                        text=repr(text), outcome=outcome), file=sys.stderr, flush=True)
            self.json_reply(result)

    return Handler
