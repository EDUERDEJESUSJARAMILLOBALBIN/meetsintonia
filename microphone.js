// Captura el micrófono y, en modo reunión, también el audio que comparte la pestaña o la pantalla de la llamada.
class LocalMicrophone {
  constructor(onStatus, onText, transcribe, onDisconnect) {
    this.onStatus = onStatus;
    this.onText = onText;
    this.transcribe = transcribe;
    this.onDisconnect = onDisconnect;
    this.mode = null;
    this.listening = false;
    this.stream = null;
    this.shared = null;
    this.audio = null;
    this.node = null;
    this.level = 0;
    this.request = null;
    this.queued = [];
    this.lastSignal = 0;
    this.lastFrame = 0;
    this.reportedQuiet = false;
    this.monitor = null;
  }

  get active() {
    return this.listening;
  }

  get waiting() {
    if (this.mode !== 'meeting') return 'Micrófono activo. Esperando una pregunta.';
    return this.stream ? 'Escuchando la reunión y tu micrófono. Esperando una pregunta.'
      : 'Escuchando solo el audio de la reunión, sin tu micrófono. Esperando una pregunta.';
  }

  async start(mode = 'microphone') {
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia || !window.AudioContext) {
      throw new Error('Abre el panel local en un navegador con acceso al micrófono.');
    }
    if (mode === 'meeting' && !media.getDisplayMedia) {
      throw new Error('Este navegador no puede compartir el audio de una reunión. Usa Chrome.');
    }
    this.mode = mode;
    try {
      if (mode === 'meeting') await this.shareMeeting(media);
      this.onStatus('Preparando la captura de audio.');
      this.audio = new AudioContext({ sampleRate: 16000 });
      await this.audio.audioWorklet.addModule('/microphone-worklet.js');
      this.node = new AudioWorkletNode(this.audio, 'sintonia-capture', { outputChannelCount: [1] });
      this.node.port.onmessage = (event) => {
        if (event.data.samples) {
          this.enqueue(event.data.samples);
        } else {
          this.updateMeter(event.data);
        }
      };
      this.node.onprocessorerror = () => this.disconnect('El procesamiento de audio se interrumpió. Vuelve a iniciar la escucha.');
      this.onStatus('Esperando el permiso del micrófono.');
      try {
        this.stream = await media.getUserMedia({ audio: {
          channelCount: 1, autoGainControl: true, echoCancellation: true, noiseSuppression: true
        } });
      } catch (error) {
        // En una reunión, el audio compartido basta para oír a los demás aunque falte el micrófono.
        if (mode !== 'meeting') throw error;
      }
      // El nodo suma sus entradas: una sola cola de frases para tu voz y la de los demás.
      for (const source of [this.stream, this.shared]) {
        if (!source) continue;
        const [track] = source.getAudioTracks();
        const message = source === this.shared ? 'Dejaste de compartir el audio de la reunión.' : 'El micrófono dejó de estar disponible.';
        track.addEventListener('ended', () => this.disconnect(message), { once: true });
        this.audio.createMediaStreamSource(new MediaStream([track])).connect(this.node);
      }
      this.node.connect(this.audio.destination);
      await this.audio.resume();
      this.lastFrame = this.lastSignal = performance.now();
      this.monitor = setInterval(() => this.checkSignal(), 1000);
      this.listening = true;
      this.onStatus(this.waiting);
    } catch (error) {
      this.stop();
      if (error.name === 'NotAllowedError') throw new Error('Permite el micrófono en Chrome y vuelve a probar.');
      if (error.name === 'NotFoundError') throw new Error('Chrome no encontró un micrófono disponible.');
      throw error;
    }
  }

  async shareMeeting(media) {
    this.onStatus('Elige la pestaña o la pantalla de la reunión y activa la opción de compartir el audio.');
    try {
      this.shared = await media.getDisplayMedia({
        video: true,
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        systemAudio: 'include',
        selfBrowserSurface: 'exclude'
      });
    } catch {
      throw new Error('No se compartió la reunión. Elige la pestaña o la pantalla de la llamada para escucharla.');
    }
    // La pista de video queda abierta sin usarse: Chrome la exige para compartir el audio.
    if (!this.shared.getAudioTracks().length) {
      this.shared.getTracks().forEach((track) => track.stop());
      throw new Error('La reunión se compartió sin audio. Vuelve a intentarlo y activa «Compartir también el audio».');
    }
  }

  disconnect(message) {
    if (!this.mode) return;
    this.stop();
    this.onDisconnect(message);
  }

  updateMeter({ level, speaking }) {
    this.lastFrame = performance.now();
    this.level = level;
    if (speaking) {
      const newPhrase = this.lastFrame - this.lastSignal > 750 || this.reportedQuiet;
      this.lastSignal = this.lastFrame;
      this.reportedQuiet = false;
      if (newPhrase && !this.request) this.onStatus('Recibiendo audio. La frase se revisa después de una pausa.');
    }
    this.onText();
  }

  checkSignal() {
    if (!this.active || this.request) return;
    const now = performance.now();
    const tracks = [this.stream, this.shared].flatMap((source) => source?.getAudioTracks() || []);
    if (tracks.every((track) => track.muted) || this.audio.state !== 'running' || now - this.lastFrame > 3000) {
      this.onStatus('Chrome dejó de entregar audio. Detén e inicia la escucha.');
      this.reportedQuiet = true;
    } else if (!this.reportedQuiet && now - this.lastSignal > 8000) {
      this.onStatus('Escucha activa. Todavía no llega voz con suficiente señal.');
      this.reportedQuiet = true;
    }
  }

  async enqueue(samples) {
    if (!this.active) return;
    if (this.request) {
      if (this.queued.length < 4) this.queued.push(samples);
      else this.onStatus('Hay audio pendiente de revisar. Espera una pausa antes de continuar.');
      return;
    }
    const request = new AbortController();
    this.request = request;
    try {
      const { text, continuation } = await this.transcribe(encodeWav(samples), request.signal);
      if (this.request !== request) return;
      if (text) {
        this.onStatus('Última pregunta detectada');
        this.onText(text);
      } else {
        this.onStatus(continuation ? 'Escuchando el resto de la pregunta…' : this.waiting);
      }
    } catch (error) {
      if (!request.signal.aborted) this.onStatus(error.message);
    } finally {
      if (this.request === request) {
        this.request = null;
        const next = this.queued.shift();
        if (next) this.enqueue(next);
      }
    }
  }

  stop() {
    this.request?.abort();
    this.request = null;
    this.queued.length = 0;
    clearInterval(this.monitor);
    this.monitor = null;
    this.reportedQuiet = false;
    this.node?.disconnect();
    this.node = null;
    for (const source of [this.stream, this.shared]) source?.getTracks().forEach((track) => track.stop());
    this.stream = this.shared = null;
    this.audio?.close().catch(() => {});
    this.audio = null;
    this.level = 0;
    this.mode = null;
    this.listening = false;
  }
}

function encodeWav(samples) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const data = new DataView(bytes);
  for (const [offset, id] of [[0, 'RIFF'], [8, 'WAVE'], [12, 'fmt '], [36, 'data']]) {
    Array.from(id, (letter, index) => data.setUint8(offset + index, letter.charCodeAt(0)));
  }
  data.setUint32(4, bytes.byteLength - 8, true);
  data.setUint32(16, 16, true);
  data.setUint16(20, 1, true);
  data.setUint16(22, 1, true);
  data.setUint32(24, 16000, true);
  data.setUint32(28, 32000, true);
  data.setUint16(32, 2, true);
  data.setUint16(34, 16, true);
  data.setUint32(40, samples.length * 2, true);
  const peak = samples.reduce((max, sample) => Math.max(max, Math.abs(sample)), 0);
  const gain = peak > 0 && peak < .2 ? Math.min(8, .2 / peak) : 1;
  for (let index = 0; index < samples.length; index++) {
    data.setInt16(44 + index * 2, Math.max(-1, Math.min(1, samples[index] * gain)) * 32767, true);
  }
  return bytes;
}
