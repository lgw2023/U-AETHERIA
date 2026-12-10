import {FrameGate} from './pose-runtime.mjs';

// Owns scheduling and stale result rejection. The renderer owns cached pixels and GPU resources.
export class RealtimePlayer {
  constructor(renderer, sample, clock = performance) {
    this.renderer = renderer;
    this.sample = sample;
    this.clock = clock;
    this.gate = new FrameGate();
    this.onVisibility = () => this.updateVisibility();
    this.onContextLost = () => this.stop();
    document.addEventListener('visibilitychange', this.onVisibility);
    renderer.canvas.addEventListener('webglcontextlost', this.onContextLost);
    this.ticks = 0;
    this.suspended = false;
  }

  get visible() {
    return !document.hidden && !this.suspended;
  }

  start({synchronize = false, now = this.clock.now()} = {}) {
    this.stop();
    this.synchronize = synchronize;
    this.origin = now;
    this.active = true;
    this.updateVisibility();
  }

  stop() {
    this.active = false;
    this.gate.stop();
    cancelAnimationFrame(this.callback);
    this.callback = null;
  }

  setSuspended(suspended) {
    this.suspended = suspended;
    this.updateVisibility();
  }

  updateVisibility() {
    if (!this.active || !this.visible) {
      this.gate.stop();
      cancelAnimationFrame(this.callback);
      this.callback = null;
    } else if (!this.gate.running) {
      this.gate.start();
      this.tick(this.clock.now(), true);
    }
  }

  tick(now, forcePresent = false) {
    this.callback = null;
    if (!this.active || !this.visible) return;
    this.ticks++;
    const time = Math.max(0, (now - this.origin) / 1000);
    const ticket = this.gate.issue();
    const commit = value => {
      if (this.gate.accept(ticket)) {
        const start = this.clock.now();
        this.renderer.draw(value, {forcePresent, synchronize: this.synchronize});
        this.onFrame?.(this.clock.now() - start, value);
      }
    };
    try {
      const frame = this.sample(time);
      if (frame && typeof frame.then === 'function') {
        frame.then(commit).catch(error => this.fail(error, ticket));
      } else {
        commit(frame);
      }
    } catch (error) {
      this.fail(error, ticket);
      return;
    }
    if (this.active) this.callback = requestAnimationFrame(time => this.tick(time));
  }

  fail(error, ticket) {
    if (this.gate.generation !== ticket?.generation) return;
    if (this.gate.pending && this.gate.pending !== ticket) return;
    this.stop();
    if (this.onError) this.onError(error);
    else queueMicrotask(() => { throw error; });
  }

  dispose() {
    this.stop();
    document.removeEventListener('visibilitychange', this.onVisibility);
    this.renderer.canvas.removeEventListener('webglcontextlost', this.onContextLost);
  }
}
