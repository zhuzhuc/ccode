import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('../src/ccode/static/task-sound.js', import.meta.url), 'utf8');

function loadSound(native) {
  const events = {};
  const dataset = {};
  const tones = [];
  class AudioContext {
    state = 'running';
    currentTime = 3;
    createOscillator() {
      return {
        frequency: {},
        connect: gain => gain,
        start: time => tones.push(time),
        stop: time => assert.ok(time > this.currentTime),
      };
    }
    createGain() {
      return {gain: {setValueAtTime(){}, linearRampToValueAtTime(){}, exponentialRampToValueAtTime(){}}, connect(){}};
    }
  }
  const window = {AudioContext, ccodeNative: native};
  const document = {body:{dataset}, addEventListener(name, fn) { events[name] = fn; }};
  vm.runInNewContext(source, {window, document, AudioContext});
  return {complete:window.ccodeTaskComplete, dataset, events, tones};
}

test('successful tasks each play once through the native bridge, with no second web tone', () => {
  let count = 0;
  const {complete, dataset, events, tones} = loadSound({taskCompleteSound(){count++;}});
  events.pointerdown();
  complete('completed');
  complete();
  complete('cancelled');
  complete('failed');
  complete('running');
  assert.equal(count, 2);
  dataset.taskSound = '0';
  complete();
  assert.equal(count, 2);
  dataset.taskSound = '1';
  complete();
  assert.equal(count, 3);
  assert.deepEqual(tones, []);
});

test('browser notifications unlock on input and honor mute after initialization', () => {
  const {complete, dataset, events, tones} = loadSound();
  events.keydown();
  complete();
  complete('failed');
  dataset.taskSound = '0';
  complete();
  assert.deepEqual(tones, [3]);
});

test('a native playback failure does not interrupt task completion', () => {
  const {complete} = loadSound({taskCompleteSound(){throw new Error('device unavailable');}});
  assert.doesNotThrow(() => complete());
});
