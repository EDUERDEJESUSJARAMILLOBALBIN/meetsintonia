import json
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener

from .i18n import t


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
            return True, t('Start a recording in Meeting Transcriber to receive the conversation.')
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
                return False, t('Check the audio permissions of Meeting Transcriber.')
            if not status.get('watching'):
                return False, t('Meeting Transcriber did not start detecting meetings.')
            return True, t('Waiting for the transcript from Meeting Transcriber.')
        except (OSError, ValueError, subprocess.SubprocessError):
            return False, t('Meeting Transcriber is not available. You can use the browser microphone to try your voice.')

    def stop(self):
        if self.owned:
            self.watch('stop')
            self.owned = False

    @staticmethod
    def watch(action=None):
        # Without privileges, `lsof` only sees the programs of your user: if it does not see who listens on that port,
        # another account of the computer holds it and the Meeting Transcriber key is not sent to it.
        mine = subprocess.run(['/usr/sbin/lsof', '-nP', '-iTCP:9876', '-sTCP:LISTEN', '-Fp'], capture_output=True,
                              text=True, timeout=4)
        if not mine.stdout.strip():
            raise OSError('Meeting Transcriber is not listening under your user.')
        token = (TRANSCRIBER / '.rpc-token').read_text().strip()
        data = json.dumps({'action': action}).encode() if action else None
        request = Request('http://127.0.0.1:9876/v1/watch', data, {
            'Authorization': f'Bearer {token}', 'Content-Type': 'application/json',
        })
        with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
            return json.load(response)
