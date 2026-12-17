"""Transcription engines available and which one is in use. The chosen one is remembered between runs of the panel."""
import json
import tempfile
from pathlib import Path

from .i18n import t
from .parakeet import Parakeet
from .sessions import SUPPORT
from .whisper import MODELS, Whisper


CHOICE = SUPPORT / 'transcription.json'
# Both Whisper ones run on this computer with whisper.cpp. turbo is the large Whisper model compressed:
# it gets more technical terms and proper names right, and takes longer per phrase.
LOCAL = (('whisper-small', 'Whisper small', 'ggml-small.bin'),
         ('whisper-turbo', 'Whisper turbo', 'ggml-large-v3-turbo-q5_0.bin'))


class Transcriber:
    def __init__(self, engines, path=None):
        """`engines` maps each key to its visible name and its engine, in the order they are offered."""
        self.engines = dict(engines)
        self.path = path
        saved = self.read()
        ready = [key for key, (_name, engine) in self.engines.items() if engine.ready]
        self.active = saved if saved in ready else (ready or list(self.engines))[0]

    @classmethod
    def local(cls, custom=None, path=CHOICE):
        """Local engines of the panel; with `custom` only that model is offered, chosen when the panel opens."""
        if custom:
            return cls({'whisper-custom': (f'Whisper {custom.stem.replace("ggml-", "")}', Whisper(custom))})
        engines = {key: (name, Whisper(MODELS / file)) for key, name, file in LOCAL}
        # Another family of models: very fast and with its own language detection.
        engines['parakeet'] = ('Parakeet v3', Parakeet())
        return cls(engines, path)

    @property
    def engine(self):
        return self.engines[self.active][1]

    @property
    def ready(self):
        return self.engine.ready

    def transcribe(self, data, vocabulary='', language='es'):
        return self.engine.transcribe(data, vocabulary, language)

    def status(self):
        return {**self.engine.status(), 'active': self.active, 'name': self.engines[self.active][0],
                'engines': [{'key': key, 'name': name, **missing(engine)} for key, (name, engine) in self.engines.items()]}

    def select(self, key):
        if key not in self.engines:
            raise ValueError(t('That transcription engine does not exist.'))
        name, engine = self.engines[key]
        if not engine.ready:
            raise ValueError(t('{name} is not installed on this computer yet.', name=name))
        self.active = key
        self.save()
        return self.status()

    def read(self):
        try:
            return json.loads(self.path.read_text()).get('engine') if self.path else None
        except (OSError, ValueError, AttributeError):
            return None

    def save(self):
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile('w', dir=self.path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump({'engine': self.active}, handle)
        try:
            temporary.replace(self.path)  # Already closed: Windows does not let an open file be renamed.
        finally:
            temporary.unlink(missing_ok=True)


def missing(engine):
    """What each engine already has, so its guide shows only the steps that are missing."""
    status = engine.status() if hasattr(engine, 'status') else {}
    return {'ready': bool(engine.ready), 'program': status.get('program', True), 'modelFile': status.get('modelFile', True)}
