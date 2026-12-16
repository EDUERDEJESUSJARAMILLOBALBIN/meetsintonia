"""Parakeet de NVIDIA, ejecutado en el equipo con sherpa-onnx."""
import json
import subprocess
import tempfile
import threading
from pathlib import Path

from . import system
from .system import SUPPORT
from .whisper import validate_wav


SHERPA = SUPPORT / 'sherpa'
MODEL = SHERPA / 'sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8'
FILES = ('encoder.int8.onnx', 'decoder.int8.onnx', 'joiner.int8.onnx', 'tokens.txt')


def find_program(folder=SHERPA):
    """El ejecutable que viene en el paquete de sherpa-onnx, o el que esté en el PATH."""
    file = 'sherpa-onnx-offline.exe' if system.NAME == 'windows' else 'sherpa-onnx-offline'
    packaged = sorted(folder.glob(f'sherpa-onnx-*/bin/{file}'))
    return str(packaged[-1]) if packaged else system.find_program('sherpa-onnx-offline')


class Parakeet:
    """Reconoce el idioma por sí solo (inglés y español entre otros) y devuelve vacío el ruido.

    No acepta pista de vocabulario: los nombres propios los corrige después el agente.
    """

    def __init__(self, model=MODEL, executable=None):
        self.model = model
        self.executable = executable
        self.lock = threading.Lock()

    @property
    def model_ready(self):
        return all((self.model / name).is_file() for name in FILES)

    @property
    def ready(self):
        # Mientras falte, se busca de nuevo: así el panel reconoce una instalación sin reiniciar.
        self.executable = self.executable or find_program()
        return bool(self.executable and self.model_ready)

    def status(self):
        ready = self.ready
        return {'engine': 'Parakeet local', 'model': 'parakeet-tdt-0.6b-v3', 'ready': ready,
                'program': bool(self.executable), 'modelFile': self.model_ready, 'vad': None, 'vocabulary': False}

    def transcribe(self, data, vocabulary='', language='es'):
        if not self.ready:
            raise RuntimeError('Parakeet necesita el programa sherpa-onnx y su modelo.')
        validate_wav(data)
        if not self.lock.acquire(blocking=False):
            raise RuntimeError('Parakeet sigue procesando la frase anterior.')
        try:
            with tempfile.TemporaryDirectory(prefix='sintonia-audio-') as directory:
                wav = Path(directory) / 'entrada.wav'
                wav.write_bytes(data)
                command = [self.executable, f'--encoder={self.model / FILES[0]}', f'--decoder={self.model / FILES[1]}',
                           f'--joiner={self.model / FILES[2]}', f'--tokens={self.model / FILES[3]}',
                           '--model-type=nemo_transducer', '--num-threads=4', str(wav)]
                run = subprocess.run(command, check=True, capture_output=True, text=True, timeout=25)
            return read_text(run.stdout)[:1500]
        except (OSError, subprocess.SubprocessError) as error:
            raise RuntimeError('Parakeet no pudo transcribir el último fragmento de audio.') from error
        finally:
            self.lock.release()


def read_text(output):
    """sherpa-onnx escribe el resultado como un objeto JSON en una línea, entre sus mensajes de diagnóstico."""
    for line in reversed(output.splitlines()):
        if line.startswith('{'):
            try:
                return str(json.loads(line).get('text') or '').strip()
            except (ValueError, AttributeError):
                continue
    return ''
