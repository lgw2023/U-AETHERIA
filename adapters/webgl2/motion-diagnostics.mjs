export class MotionDiagnostics {
  constructor(clock = () => performance.now(), thresholdMs = 50, limit = 64) {
    this.clock = clock;
    this.thresholdMs = thresholdMs;
    this.limit = limit;
    this.submissions = [];
    this.gaps = [];
    this.events = [];
    this.lifecycle = [];
  }

  retain(list, data, limit) {
    list.push(data);
    if (list.length > limit) list.shift();
  }

  event(kind, details = {}) {
    const event = {t: this.clock(), kind, ...details};
    this.retain(this.events, event, this.limit * 3);
    if (!['raf', 'request', 'response'].includes(kind)) this.retain(this.lifecycle, event, this.limit * 2);
  }

  submit(details) {
    const current = {t: this.clock(), ...details};
    const previous = this.submissions.at(-1);
    if (previous && current.t - previous.t > this.thresholdMs) {
      const {t} = previous;
      this.retain(this.gaps, {intervalMs: current.t - t,
        previous: this.submissions.slice(-2), current,
        events: this.events.filter(event => event.t > t && event.t <= current.t)}, this.limit);
    }
    this.retain(this.submissions, current, 3);
  }

  snapshot() {
    const last = this.submissions.at(-1)?.t;
    return {thresholdMs: this.thresholdMs, gaps: this.gaps, lifecycle: this.lifecycle,
      pendingAfterLastSubmission: this.events.filter(event => last === undefined || event.t > last)};
  }
}
