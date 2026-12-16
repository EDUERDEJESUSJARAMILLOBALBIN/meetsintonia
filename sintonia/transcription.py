import json
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener


TRANSCRIBER = Path.home() / 'Library/Application Support/MeetingTranscriber'


class Transcript:
    def __init__(self, cutoff, explicit_path=None):
        self.cutoff = cutoff
        self.explicit_path = explicit_path
        self.path = None
        self.offset = 0

    def read(self):
        if self.path is None:
            self.path = self.find_recording()
        if self.path is None:
            return []
        events = []
        with self.path.open('rb') as handle:
            handle.seek(self.offset)
            for _ in range(256):
                line = handle.readline()
                if not line.endswith(b'\n'):
                    break
                self.offset = handle.tell()
                try:
                    event = json.loads(line)
                except (ValueError, UnicodeError):
                    continue
                if isinstance(event, dict):
                    events.append(event)
        return events

    def find_recording(self):
        if self.explicit_path:
            return self.explicit_path if self.explicit_path.is_file() else None
        for path in sorted((TRANSCRIBER / 'live-transcripts').glob('*_live.jsonl')):
            try:
                if path.stat().st_mtime_ns >= self.cutoff:
                    return path
            except FileNotFoundError:
                continue
        return None


class Capture:
    def __init__(self, automatic):
        self.automatic = automatic
        self.owned = False

    def start(self):
        if not self.automatic:
            return True, 'Inicia una grabación en Meeting Transcriber para recibir la conversación.'
        try:
            try:
                status = self.watch()
            except OSError:
                subprocess.run(['/usr/bin/open', '-a', 'MeetingTranscriber'], check=True,
                               capture_output=True, timeout=4)
                time.sleep(1)
                status = self.watch()
            if not status.get('watching'):
                status = self.watch('start')
                self.owned = bool(status.get('watching'))
            if not status.get('permissionsHealthy'):
                return False, 'Revisa los permisos de audio de Meeting Transcriber.'
            if not status.get('watching'):
                return False, 'Meeting Transcriber no inició la detección de reuniones.'
            return True, 'Esperando la transcripción de Meeting Transcriber.'
        except (OSError, ValueError, subprocess.SubprocessError):
            return False, 'Meeting Transcriber no está disponible. Puedes usar el micrófono de Chrome para probar tu voz.'

    def stop(self):
        if self.owned:
            self.watch('stop')
            self.owned = False

    @staticmethod
    def watch(action=None):
        # Sin privilegios, `lsof` solo ve los programas de tu usuario: si no ve quién escucha en ese puerto, lo
        # ocupa otra cuenta del equipo y la clave de Meeting Transcriber no se le envía.
        mine = subprocess.run(['/usr/sbin/lsof', '-nP', '-iTCP:9876', '-sTCP:LISTEN', '-Fp'], capture_output=True,
                              text=True, timeout=4)
        if not mine.stdout.strip():
            raise OSError('Meeting Transcriber no está escuchando con tu usuario.')
        token = (TRANSCRIBER / '.rpc-token').read_text().strip()
        data = json.dumps({'action': action}).encode() if action else None
        request = Request('http://127.0.0.1:9876/v1/watch', data, {
            'Authorization': f'Bearer {token}', 'Content-Type': 'application/json',
        })
        with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
            return json.load(response)
