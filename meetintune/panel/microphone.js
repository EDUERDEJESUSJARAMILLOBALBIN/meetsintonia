// Captures the microphone and, in meeting mode, also the audio of the call: shared from a tab or screen, or read from
// an audio input that carries it (a virtual device such as BlackHole or VB-CABLE), which works in any browser.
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
    this.meetingInput = '';  // Empty: share a tab or screen. Otherwise, the id of the input that carries the call.
  }

  get active() {
    return this.listening;
  }

  get waiting() {
    if (this.mode !== 'meeting') return t('Microphone on. Waiting for a question.');
    return this.stream ? t('Listening to the meeting and your microphone. Waiting for a question.')
      : t('Listening only to the meeting audio, without your microphone. Waiting for a question.');
  }

  async start(mode = 'microphone') {
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia || !window.AudioContext) {
      throw new Error(t('Open the local panel in a browser with microphone access.'));
    }
    this.mode = mode;
    try {
      if (mode === 'meeting') await this.shareMeeting(media);
      this.onStatus(t('Preparing audio capture.'));
      this.audio = new AudioContext({ sampleRate: 16000 });
      await this.audio.audioWorklet.addModule('/microphone-worklet.js');
      this.node = new AudioWorkletNode(this.audio, 'meetintune-capture', { outputChannelCount: [1] });
      this.node.port.onmessage = (event) => {
        if (event.data.samples) {
          this.enqueue(event.data.samples);
        } else {
          this.updateMeter(event.data);
        }
      };
      this.node.onprocessorerror = () => this.disconnect(t('Audio processing was interrupted. Start listening again.'));
      this.onStatus(t('Waiting for microphone permission.'));
      try {
        this.stream = await media.getUserMedia({ audio: {
          channelCount: 1, autoGainControl: true, echoCancellation: true, noiseSuppression: true
        } });
      } catch (error) {
        // In a meeting, the shared audio is enough to hear the others even without the microphone.
        if (mode !== 'meeting') throw error;
      }
      // The node adds up its inputs: a single queue of sentences for your voice and everyone else's.
      for (const source of [this.stream, this.shared]) {
        if (!source) continue;
        const [track] = source.getAudioTracks();
        const message = source === this.shared ? t('You stopped sharing the meeting audio.') : t('The microphone is no longer available.');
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
      if (error.name === 'NotAllowedError') throw new Error(t('Allow the microphone in your browser and try again.'));
      if (error.name === 'NotFoundError') throw new Error(t('The browser found no available microphone.'));
      throw error;
    }
  }

  async shareMeeting(media) {
    if (this.meetingInput) {
      this.onStatus(t('Opening the meeting audio input.'));
      try {
        // As it comes: the call is already clean, and echo cancellation would erase the voices it carries.
        this.shared = await media.getUserMedia({ audio: { deviceId: { exact: this.meetingInput },
          echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
      } catch (error) {
        if (error.name === 'NotAllowedError') throw new Error(t('Allow the microphone in your browser and try again.'));
        throw new Error(t('The meeting audio input is not available. Choose another one in Meeting audio.'));
      }
      return;
    }
    // Only Chromium browsers include the audio when sharing; Firefox and Safari share the image alone.
    if (!media.getDisplayMedia || !sharesTabAudio()) {
      throw new Error(t('This browser does not share the audio of a tab. In Meeting audio, choose an input that carries the call, or use Chrome, Edge or another Chromium-based browser.'));
    }
    this.onStatus(t('Choose the meeting tab or screen and turn on the option to share audio.'));
    try {
      this.shared = await media.getDisplayMedia({
        video: true,
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
        systemAudio: 'include',
        selfBrowserSurface: 'exclude'
      });
    } catch {
      throw new Error(t('The meeting was not shared. Choose the tab or screen of the call to listen to it.'));
    }
    // The video track stays open unused: Chromium requires it to share the audio.
    if (!this.shared.getAudioTracks().length) {
      this.shared.getTracks().forEach((track) => track.stop());
      throw new Error(t('The meeting was shared without audio. Try again and turn on the option to also share audio.'));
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
      if (newPhrase && !this.request) this.onStatus(t('Receiving audio. The sentence is checked after a pause.'));
    }
    this.onText();
  }

  checkSignal() {
    if (!this.active || this.request) return;
    const now = performance.now();
    const tracks = [this.stream, this.shared].flatMap((source) => source?.getAudioTracks() || []);
    if (tracks.every((track) => track.muted) || this.audio.state !== 'running' || now - this.lastFrame > 3000) {
      this.onStatus(t('The browser stopped delivering audio. Stop and start listening again.'));
      this.reportedQuiet = true;
    } else if (!this.reportedQuiet && now - this.lastSignal > 8000) {
      this.onStatus(t('Listening. No voice with enough signal yet.'));
      this.reportedQuiet = true;
    }
  }

  async enqueue(samples) {
    if (!this.active) return;
    if (this.request) {
      if (this.queued.length < 4) this.queued.push(samples);
      else this.onStatus(t('There is audio waiting to be checked. Wait for a pause before continuing.'));
      return;
    }
    const request = new AbortController();
    this.request = request;
    try {
      const { text, continuation } = await this.transcribe(encodeWav(samples), request.signal);
      if (this.request !== request) return;
      if (text) {
        this.onStatus(t('Last question detected'));
        this.onText(text);
      } else {
        this.onStatus(continuation ? t('Listening to the rest of the question…') : this.waiting);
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

// Chromium browsers say so: Firefox and Safari do not expose these brands, and they do not share tab audio either.
function sharesTabAudio() {
  return Boolean(navigator.userAgentData?.brands?.some(({ brand }) => brand === 'Chromium'));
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
