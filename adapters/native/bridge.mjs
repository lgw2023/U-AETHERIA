// The single active transfer owns its bytes until the matching reply.
// Only ordinary motion can supersede an unsent motion sample.
export const identity = ({ session, windowId, epoch, generation, sequence }) => ({
  session,
  windowId,
  epoch,
  generation,
  sequence,
});

export class PixelBridge {
  constructor(send, report, fail) {
    Object.assign(this, { send, report, fail });
    this.committed = null;
    this.active = this.latest = null;
  }
  trace(job, status, extra = {}) {
    this.report({
      ...identity(job.frame),
      status,
      critical: job.critical,
      depth: Number(!!this.active) + Number(!!this.latest),
      age: performance.now() - job.frame.created,
      ...extra,
    });
  }
  cancel() {
    // Keep proof of an earlier commit for LOCO. Cancellation only retires uncommitted work.
    if (this.active && !this.active.cancelled) {
      this.active.cancelled = true;
      this.trace(this.active, 'retired');
      this.active.resolve(false);
    }
    if (this.latest) this.drop('retired');
  }
  drop(reason) {
    const old = this.latest;
    this.latest = null;
    this.trace(old, reason);
    old.resolve(false);
  }
  offer(frame, critical) {
    if (this.error) throw this.error;
    if (this.latest?.critical) throw Error('protected frame still pending');
    if (this.latest) this.drop('merged');
    let resolve;
    const done = new Promise((r) => (resolve = r));
    this.latest = { frame, critical, resolve };
    this.trace(this.latest, 'queued');
    this.pump();
    return done;
  }
  async pump() {
    if (this.active || !this.latest || this.error) return;
    const job = (this.active = this.latest);
    this.latest = null;
    const f = job.frame;
    try {
      for (let attempt = 0; ; attempt++) {
        const sent = performance.now();
        let timer, reply;
        try {
          reply = await Promise.race([
            this.send(f, attempt),
            new Promise((_, reject) => {
              timer = setTimeout(() => reject(Error('pixel timeout')), 3500);
            }),
          ]);
        } finally {
          clearTimeout(timer);
        }
        const resumed = performance.now();
        const t = { sent, resumed, attempt };
        if (job.cancelled) {
          this.trace(job, 'late', t);
          break;
        }
        if (!reply || !Object.entries(identity(f)).every(([k, v]) => reply[k] === v))
          throw Error('pixel receipt identity');
        if (reply.status === 'busy' && attempt < 3) {
          this.trace(job, 'busy', t);
          if (!job.critical && this.latest) {
            this.trace(job, 'superseded');
            break;
          }
          await new Promise((r) => setTimeout(r, 4));
          if (job.cancelled) break;
          continue;
        }
        if (f.deadline && reply.status !== 'committed' && performance.now() >= f.until) {
          this.trace(job, 'expired', t);
          break;
        }
        if (reply.status !== 'committed' || this.committed?.[1] >= f.sequence)
          throw Error('pixel transfer ' + reply.status);
        this.committed = [f.generation, f.sequence];
        this.trace(job, 'committed', t);
        job.resolve(true);
        break;
      }
    } catch (e) {
      this.trace(job, job.cancelled ? 'lateError' : 'failed', { reason: String(e) });
      if (!job.cancelled) {
        this.error = e;
        if (this.latest) this.drop('aborted');
        this.fail(e);
      }
    } finally {
      job.resolve(false);
      this.active = null;
      this.pump();
    }
  }
  async flush() {
    const deadline = performance.now() + 4000;
    while (this.active || this.latest) {
      if (performance.now() > deadline) throw Error('pixel drain timeout');
      await new Promise((r) => setTimeout(r, 2));
    }
    if (this.error) throw this.error;
  }
}
