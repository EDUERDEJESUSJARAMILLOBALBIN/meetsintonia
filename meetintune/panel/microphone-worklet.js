class MeetInTuneCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.preRoll = [];
    this.buffer = null;
    this.used = 0;
    this.quiet = 0;
    this.voiced = 0;
    this.noiseFloor = .0008;
    this.meter = 0;
  }

  process(inputs) {
    const input = inputs[0]?.[0];
    if (!input) return true;

    const energy = input.reduce((sum, sample) => sum + sample * sample, 0) / input.length;
    const level = Math.sqrt(energy);
    // The noise floor follows the recent minimum level: it drops fast and rises slowly, also during a sentence.
    // That way a steady noise (a fan, music in the call) stops counting as voice after a few seconds.
    this.noiseFloor += (Math.max(.0004, level) - this.noiseFloor) * (level < this.noiseFloor ? .1 : .0004);
    const threshold = Math.max(.0025, this.noiseFloor * 3);
    const speaking = level > threshold * (this.buffer ? .75 : 1);
    this.meter += input.length;
    if (this.meter >= sampleRate / 20) {
      this.port.postMessage({ level, speaking });
      this.meter = 0;
    }

    if (!this.buffer && !speaking) {
      if (this.preRoll.length >= 40) this.preRoll.shift();
      this.preRoll.push(input.slice());
      return true;
    }
    if (!this.buffer) {
      this.buffer = new Float32Array(sampleRate * 11);
      for (const chunk of this.preRoll) this.append(chunk);
      this.preRoll.length = 0;
    }

    this.append(input);
    this.quiet = speaking ? 0 : this.quiet + input.length;
    if (speaking) this.voiced += input.length;
    // A short sentence is usually the start of a question: wait longer before cutting it.
    const pause = sampleRate * (this.voiced < sampleRate * 2 ? 1.7 : .92);
    if (this.quiet > pause || this.used >= this.buffer.length) {
      if (this.voiced >= sampleRate * .2) {
        const samples = this.buffer.slice(0, this.used);
        this.port.postMessage({ samples }, [samples.buffer]);
      }
      this.buffer = null;
      this.used = this.quiet = this.voiced = 0;
    }
    return true;
  }

  append(samples) {
    const length = Math.min(this.buffer.length - this.used, samples.length);
    this.buffer.set(samples.subarray(0, length), this.used);
    this.used += length;
  }
}

registerProcessor('meetintune-capture', MeetInTuneCapture);
