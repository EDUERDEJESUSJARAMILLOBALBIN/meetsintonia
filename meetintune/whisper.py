import io
import re
import subprocess
import tempfile
import threading
import unicodedata
import wave
from difflib import SequenceMatcher
from pathlib import Path

from . import system
from .i18n import t
from .system import SUPPORT


MODELS = SUPPORT / 'models'
# small recognizes technical Spanish better than base and transcribes a phrase in about 1 s on a recent laptop.
MODEL = next((path for path in (MODELS / 'ggml-small.bin', MODELS / 'ggml-base.bin') if path.is_file()),
             MODELS / 'ggml-small.bin')
# Whisper uses this text as prior context: it improves the spelling of technical terms and the punctuation of questions.
VOCABULARY = ('¿Cómo afecta la feature flag al backend? ¿Qué job sincroniza los datos del frontend? '
              'Reunión técnica sobre despliegues, rutas, usuarios, jobs, sincronización nocturna, '
              'pipeline legacy, migraciones y caché.')
# The same hint in English. In automatic there is no fixed hint: it would push Whisper towards one language.
PROMPTS = {'es': VOCABULARY,
           'en': ('How does the feature flag affect the backend? Which job syncs the frontend data? '
                  'Technical meeting about deployments, routes, users, jobs, nightly sync, '
                  'legacy pipeline, migrations and cache.'),
           'auto': ''}
# Silero voice detector for whisper.cpp. With it, a chunk of noise comes out empty;
# without it, Whisper makes up a phrase or repeats the vocabulary hint, and that phrase may end up in a query.
VAD = MODELS / 'ggml-silero-v5.1.2.bin'
RATE = 16000
MAX_WAV_BYTES = RATE * 2 * 12 + 1024


def find_program(folder=SUPPORT / 'whisper'):
    """The program installed on the system or, as on Windows, the one unpacked into the data folder."""
    file = 'whisper-cli.exe' if system.NAME == 'windows' else 'whisper-cli'
    packaged = sorted(folder.glob(f'**/{file}')) if folder.is_dir() else []
    return system.find_program('whisper-cli') or (str(packaged[-1]) if packaged else None)


class Whisper:
    def __init__(self, model=MODEL, executable=None, vad=VAD):
        self.model = model
        self.vad = vad
        self.executable = executable or find_program()
        self.lock = threading.Lock()

    @property
    def ready(self):
        # While it is missing, it is looked for again: that way the panel recognizes an installation without restarting.
        self.executable = self.executable or find_program()
        return bool(self.executable and self.model.is_file())

    def status(self):
        """What the panel shows about the transcription: which engine and model are in use and what is missing."""
        ready = self.ready
        return {'engine': 'Whisper local', 'model': self.model.stem.replace('ggml-', ''), 'ready': ready,
                'program': bool(self.executable), 'modelFile': self.model.is_file(), 'vad': self.vad.is_file(),
                'vocabulary': True}

    def transcribe(self, data, vocabulary='', language='es'):
        if not self.ready:
            raise RuntimeError(t('Local Whisper needs the executable and the multilingual model.'))
        validate_wav(data)
        if not self.lock.acquire(blocking=False):
            raise RuntimeError(t('Whisper is still processing the previous phrase.'))
        try:
            with tempfile.TemporaryDirectory(prefix='meetintune-audio-') as directory:
                wav = Path(directory) / 'input.wav'
                output = Path(directory) / 'text'
                wav.write_bytes(data)
                prompt = f'{PROMPTS.get(language, VOCABULARY)} {vocabulary}'.strip()
                command = [self.executable, '-m', str(self.model), '-l', language if language in PROMPTS else 'es',
                           '-f', str(wav), '-otxt', '-of', str(output), '-nt', '-np']
                if prompt:
                    command.extend(['--prompt', prompt])
                if self.vad.is_file():
                    command.extend(['--vad', '-vm', str(self.vad)])
                subprocess.run(command, check=True, capture_output=True, timeout=25)
                written = output.with_suffix('.txt')
                text = written.read_text().strip()[:1500] if written.is_file() else ''
                return '' if echoes_vocabulary(text, prompt) else text
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError(t('Whisper could not transcribe the last audio chunk.')) from error
        finally:
            self.lock.release()


def plain(text):
    letters = unicodedata.normalize('NFD', text.casefold())
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', ''.join(c for c in letters if not unicodedata.combining(c))).split())


def echoes_vocabulary(text, prompt=VOCABULARY):
    """With noise or silence, Whisper sometimes returns a piece of the vocabulary hint instead of speech."""
    words, source = plain(text).split(), plain(prompt).split()
    if len(words) < 3:
        return False
    # The echo may skip a word of the hint: it counts the words copied in the same order.
    blocks = SequenceMatcher(None, words, source, autojunk=False).get_matching_blocks()
    return max(block.size for block in blocks) >= 3 and sum(block.size for block in blocks) >= len(words) * .9


def validate_wav(data):
    if len(data) > MAX_WAV_BYTES:
        raise ValueError(t('The audio chunk exceeds the allowed size.'))
    try:
        with wave.open(io.BytesIO(data)) as audio:
            frames = audio.getnframes()
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
                raise ValueError(t('Invalid audio format. Mono WAV at 16 kHz is required.'))
            if not 0 < frames <= RATE * 12 or len(audio.readframes(frames)) != frames * 2:
                raise ValueError(t('The audio chunk is empty or incomplete.'))
    except (wave.Error, EOFError) as error:
        raise ValueError(t('The audio chunk is not a valid WAV.')) from error
