import {FrameGate} from './pose-runtime.mjs';

class SampleContext {
  constructor(generation) {
    this.generation = generation;
  }

  get signal() {
    return (this.controller ??= new AbortController()).signal;
  }
}

// A retired Promise keeps the sole in-flight slot until it settles. Async samplers
// should honor AbortSignal, including when a timeout or context loss retires the work.
export class RealtimePlayer {
  constructor(renderer, sample, clock = performance, {
    scheduler = globalThis, timeoutMs = 1000,
  } = {}) {
    if (!Number.isFinite(timeoutMs) || timeoutMs <= 0) throw RangeError('Invalid pose timeout');
    this.renderer = renderer;
    this.sample = sample;
    this.clock = clock;
    this.scheduler = scheduler;
    this.timeoutMs = timeoutMs;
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
    this.retire();
  }

  retire() {
    if (this.gate.running) this.gate.stop();
    if (this.callback != null) this.scheduler.cancelAnimationFrame(this.callback);
    this.callback = null;
    if (this.inFlight) this.cancel(this.inFlight);
  }

  cancel(task, reason) {
    this.scheduler.clearTimeout(task.timer);
    task.controller.abort(reason);
  }

  setSuspended(suspended) {
    this.suspended = suspended;
    this.updateVisibility();
  }

  updateVisibility() {
    if (!this.active || !this.visible) {
      this.retire();
    } else if (!this.gate.running) {
      this.gate.start();
      this.forcePresent = true;
      this.tick(this.clock.now());
    }
  }

  tick(now) {
    this.callback = null;
    if (!this.gate.running) return;
    this.ticks++;
    if (!this.inFlight && !this.evaluating) this.evaluate(now);
    if (this.gate.running && this.callback == null) {
      this.callback = this.scheduler.requestAnimationFrame(time => this.tick(time));
    }
  }

  evaluate(now) {
    const time = Math.max(0, (now - this.origin) / 1000);
    const ticket = this.gate.issue();
    const start = this.onEvaluate ? this.clock.now() : 0;
    const context = new SampleContext(ticket.generation);
    try {
      this.evaluating = true;
      const frame = this.sample(time, context);
      this.evaluating = false;
      this.onEvaluate?.(this.clock.now() - start);
      if (frame && typeof frame.then === 'function') {
        const task = {controller: (context.controller ??= new AbortController())};
        this.inFlight = task;
        task.timer = this.scheduler.setTimeout(() => {
          const error = new DOMException('Pose evaluation timed out', 'TimeoutError');
          this.cancel(task, error);
          this.onTimeout?.(error);
        }, this.timeoutMs);
        if (ticket.generation !== this.gate.generation) this.cancel(task);
        Promise.resolve(frame).then(value => {
          this.finish(task);
          if (!task.controller.signal.aborted) this.commit(ticket, value);
        }).catch(error => {
          this.finish(task);
          if (!task.controller.signal.aborted) this.fail(error, ticket);
        });
      } else {
        this.commit(ticket, frame);
      }
    } catch (error) {
      this.evaluating = false;
      this.fail(error, ticket);
    }
  }

  finish(task) {
    this.scheduler.clearTimeout(task.timer);
    if (this.inFlight === task) this.inFlight = null;
  }

  commit(ticket, value) {
    if (!this.gate.accept(ticket)) return;
    const start = this.clock.now();
    const forcePresent = this.forcePresent;
    this.forcePresent = false;
    this.renderer.draw(value, {forcePresent, synchronize: this.synchronize});
    this.onFrame?.(this.clock.now() - start, value);
  }

  fail(error, ticket) {
    if (!this.gate.running || this.gate.generation !== ticket.generation) return;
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
