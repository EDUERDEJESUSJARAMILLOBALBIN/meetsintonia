const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function capture() {
  const messages = [];
  let Processor;
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, '../meetintune/panel/microphone-worklet.js'), 'utf8'), {
    sampleRate: 16000,
    AudioWorkletProcessor: class {
      constructor() {
        this.port = { postMessage: (message) => messages.push(message) };
      }
    },
    registerProcessor: (_name, implementation) => { Processor = implementation; },
  });
  return { processor: new Processor(), messages };
}

function feed(processor, amplitude, blocks) {
  const frame = Float32Array.from({ length: 128 }, (_, index) => amplitude * Math.sin(index));
  for (let block = 0; block < blocks; block++) processor.process([[frame]]);
}

test('captures a quiet voice below the previous threshold after a pause', () => {
  const { processor, messages } = capture();
  feed(processor, .0006, 60);
  feed(processor, .0055, 90);
  feed(processor, 0, 230);
  const clips = messages.filter(({ samples }) => samples);
  assert.equal(clips.length, 1);
  assert.ok(clips[0].samples.length > 16000);
});

test('keeps quiet background and a brief click out of the transcription queue', () => {
  const { processor, messages } = capture();
  feed(processor, .0008, 100);
  feed(processor, .08, 2);
  feed(processor, 0, 230);
  assert.equal(messages.filter(({ samples }) => samples).length, 0);
  assert.ok(messages.some(({ level }) => level === 0));
});

test('keeps a pause after a short opening in a single question', () => {
  const { processor, messages } = capture();
  feed(processor, .008, 70);
  feed(processor, 0, 175);
  assert.equal(messages.filter(({ samples }) => samples).length, 0);
  feed(processor, .008, 70);
  feed(processor, 0, 230);
  assert.equal(messages.filter(({ samples }) => samples).length, 1);
});

test('ends a question at its pause even with steady background noise', () => {
  const { processor, messages } = capture();
  const clips = () => messages.filter(({ samples }) => samples);
  feed(processor, .004, 2500);
  const before = clips().length;
  feed(processor, .03, 150);
  feed(processor, .004, 240);
  assert.equal(clips().length, before + 1);
  assert.ok(clips()[before].samples.length < 16000 * 5);
});

test('sends a long question after a brief pause', () => {
  const { processor, messages } = capture();
  feed(processor, .008, 300);
  feed(processor, 0, 100);
  assert.equal(messages.filter(({ samples }) => samples).length, 0);
  feed(processor, 0, 30);
  assert.equal(messages.filter(({ samples }) => samples).length, 1);
});
