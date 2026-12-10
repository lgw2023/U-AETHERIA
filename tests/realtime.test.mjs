import assert from 'node:assert/strict';
import test from 'node:test';
import {RealtimePlayer} from '../web/realtime-player.mjs';

globalThis.document = new EventTarget();
document.hidden = false;

class Clock {
  nowMs = 0;
  id = 0;
  frames = new Map();
  timers = new Map();
  now = () => this.nowMs;
  requestAnimationFrame(callback) { this.frames.set(++this.id, callback); return this.id; }
  cancelAnimationFrame(key) { this.frames.delete(key); }
  setTimeout(callback, delay) { this.timers.set(++this.id, [this.nowMs + delay, callback]); return this.id; }
  clearTimeout(key) { this.timers.delete(key); }
  async step(ms, raf = true) {
    assert(ms >= this.nowMs);
    this.nowMs = ms;
    for (const [key, [due, callback]] of this.timers) {
      if (due <= ms) {
        this.timers.delete(key);
        callback();
      }
    }
    await Promise.resolve();
    await Promise.resolve();
    if (!raf) return;
    const callbacks = [...this.frames.values()];
    this.frames.clear();
    for (const callback of callbacks) callback(ms);
  }
}

function setup(sample, timeoutMs) {
  const clock = new Clock();
  const frames = [], errors = [], timeouts = [];
  const renderer = {canvas: new EventTarget(), draw: value => frames.push(value)};
  const player = new RealtimePlayer(renderer, sample, clock, {scheduler: clock, timeoutMs});
  player.onError = error => errors.push(error.message);
  player.onTimeout = error => timeouts.push(error.name);
  return {clock, renderer, player, frames, errors, timeouts};
}

for (const hz of [10, 30, 60, 120]) {
  for (const ms of [1, 17, 95, 250, 1500]) {
    test(hz + ' Hz / ' + ms + ' ms work', async () => {
      const samples = [];
      const {clock, player, frames} = setup(time => new Promise(resolve => {
        samples.push(clock.now());
        clock.setTimeout(() => resolve(time), ms);
      }), 2500);
      player.start();
      const events = new Set();
      for (let i = 0; i <= hz * 2; i++) events.add(i * 1000 / hz);
      for (let t = 1; t <= 2000; t++) events.add(t);
      for (const t of [...events].sort((a,b) => a - b)) {
        await clock.step(t, t > 0 && eventsFor(hz, t));
        assert(samples.length - frames.length <= 1);
      }
      assert(frames.length > 0);
      assert(samples.slice(1).every((t, i) => t - samples[i] >= ms - 1e-9));
      assert(frames.every((time, i) => time * 1000 === samples[i] || Math.abs(time * 1000 - samples[i]) < 1e-9));
      player.dispose();
    });
  }
}

function eventsFor(hz, t) {
  return Math.abs(t * hz / 1000 - Math.round(t * hz / 1000)) < 1e-9;
}

test('long blocker, timeout and repeated retirement keep one physical task', async () => {
  const tasks = [];
  const {clock, player, frames, timeouts, errors, renderer} = setup((time, context) =>
    new Promise((resolve, reject) => tasks.push({time, context, resolve, reject})), 80);
  player.start();
  await clock.step(100);
  assert.deepEqual(timeouts, ['TimeoutError']);
  assert.equal(tasks[0].context.signal.reason.name, 'TimeoutError');
  for (let i = 0; i < 5; i++) {
    player.stop();
    player.start();
    renderer.canvas.dispatchEvent(new Event('webglcontextlost'));
    player.start();
    document.hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    document.hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    await clock.step(200 + i * 100);
  }
  assert.equal(tasks.length, 1);
  tasks[0].resolve('stale before many retirements');
  await clock.step(750);
  assert.equal(tasks.length, 2);
  assert.equal(tasks[1].time, .25);
  assert(tasks[1].context.generation > tasks[0].context.generation);
  tasks[1].resolve('current');
  await clock.step(760);
  assert.deepEqual(frames, ['current']);
  tasks[0].reject(Error('late out of order'));
  player.stop();
  assert(tasks[2].context.signal.aborted);
  tasks[2].resolve('retired after current');
  await clock.step(850);
  assert.deepEqual(frames, ['current']);
  assert.deepEqual(errors, []);
  player.dispose();
});

test('async rejection stops polling and explicit start recovers synchronously', async () => {
  let broken = true;
  const {clock, player, frames, errors} = setup(time => broken ? Promise.reject(Error('failed')) : time);
  player.start();
  await clock.step(100);
  assert.deepEqual(errors, ['failed']);
  assert.equal(clock.frames.size, 0);
  broken = false;
  player.start();
  assert.deepEqual(frames, [0]);
  await clock.step(128);
  assert.deepEqual(frames, [0, .028]);
  player.dispose();
});
