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
from .system import SUPPORT


MODELS = SUPPORT / 'models'
# small reconoce mejor el español técnico que base y transcribe una frase en cerca de 1 s en un portátil reciente.
MODEL = next((path for path in (MODELS / 'ggml-small.bin', MODELS / 'ggml-base.bin') if path.is_file()),
             MODELS / 'ggml-small.bin')
# Whisper usa este texto como contexto previo: mejora la ortografía de términos técnicos y la puntuación de preguntas.
VOCABULARY = ('¿Cómo afecta la feature flag al backend? ¿Qué job sincroniza los datos del frontend? '
              'Reunión técnica sobre despliegues, rutas, usuarios, jobs, sincronización nocturna, '
              'pipeline legacy, migraciones y caché.')
# La misma pista en inglés. En automático no hay pista fija: empujaría a Whisper hacia un idioma.
PROMPTS = {'es': VOCABULARY,
           'en': ('How does the feature flag affect the backend? Which job syncs the frontend data? '
                  'Technical meeting about deployments, routes, users, jobs, nightly sync, '
                  'legacy pipeline, migrations and cache.'),
           'auto': ''}
# Detector de voz Silero para whisper.cpp. Con él, un fragmento de ruido sale vacío;
# sin él, Whisper inventa una frase o repite la pista de vocabulario, y esa frase puede acabar en una consulta.
VAD = MODELS / 'ggml-silero-v5.1.2.bin'
RATE = 16000
MAX_WAV_BYTES = RATE * 2 * 12 + 1024


def find_program(folder=SUPPORT / 'whisper'):
    """El programa instalado en el sistema o, como en Windows, el que se descomprimió en la carpeta de datos."""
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
        # Mientras falte, se busca de nuevo: así el panel reconoce una instalación sin reiniciar.
        self.executable = self.executable or find_program()
        return bool(self.executable and self.model.is_file())

    def status(self):
        """Lo que el panel muestra sobre la transcripción: qué motor y modelo se usan y qué falta."""
        ready = self.ready
        return {'engine': 'Whisper local', 'model': self.model.stem.replace('ggml-', ''), 'ready': ready,
                'program': bool(self.executable), 'modelFile': self.model.is_file(), 'vad': self.vad.is_file(),
                'vocabulary': True}

    def transcribe(self, data, vocabulary='', language='es'):
        if not self.ready:
            raise RuntimeError('Whisper local necesita el ejecutable y el modelo multilingüe.')
        validate_wav(data)
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('Whisper sigue procesando la frase anterior.')
        try:
            with tempfile.TemporaryDirectory(prefix='sintonia-audio-') as directory:
                wav = Path(directory) / 'entrada.wav'
                output = Path(directory) / 'texto'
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
            raise RuntimeError('Whisper no pudo transcribir el último fragmento de audio.') from error
        finally:
            self.lock.release()


def plain(text):
    letters = unicodedata.normalize('NFD', text.casefold())
    return ' '.join(re.sub(r'[^a-z0-9 ]', ' ', ''.join(c for c in letters if not unicodedata.combining(c))).split())


def echoes_vocabulary(text, prompt=VOCABULARY):
    """Con ruido o silencio, Whisper a veces devuelve un trozo de la pista de vocabulario en vez de voz."""
    words, source = plain(text).split(), plain(prompt).split()
    if len(words) < 3:
        return False
    # El eco puede saltarse una palabra de la pista: cuenta las palabras copiadas en el mismo orden.
    blocks = SequenceMatcher(None, words, source, autojunk=False).get_matching_blocks()
    return max(block.size for block in blocks) >= 3 and sum(block.size for block in blocks) >= len(words) * .9


def validate_wav(data):
    if len(data) > MAX_WAV_BYTES:
        raise ValueError('El fragmento de audio supera el tamaño admitido.')
    try:
        with wave.open(io.BytesIO(data)) as audio:
            frames = audio.getnframes()
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, RATE):
                raise ValueError('Formato de audio inválido. Se requiere WAV mono a 16 kHz.')
            if not 0 < frames <= RATE * 12 or len(audio.readframes(frames)) != frames * 2:
                raise ValueError('El fragmento de audio está vacío o incompleto.')
    except (wave.Error, EOFError) as error:
        raise ValueError('El fragmento de audio no es un WAV válido.') from error
