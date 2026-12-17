// Stage axes are right/down. Footprints are neutral stance origins, before
// projection of the individual soles. Time advances in 1/30 s ticks.
const sides = ['left', 'right'];
const delta = (a, b) => a.map((x, i) => x - b[i]);
const add = (a, b) => a.map((x, i) => x + b[i]);
const smooth = u => u * u * (3 - 2 * u);
const same = (a, b) => a.every((x, i) => x === b[i]);

const finite = x => Number.isFinite(x) && Math.abs(x) <= 1e7;
const pair = v => Array.isArray(v) && v.length === 2 && finite(v[0]) && finite(v[1]);

function valid(p) {
  return ['front', 'back', 'right', 'left'].includes(p?.facing) &&
    sides.every(side => pair(p.soles?.[side])) && !same(p.soles.left, p.soles.right) &&
    pair(p.step) && p.step.every(v => v >= .001) &&
    Array.isArray(p.ticks) && p.ticks.length === 3 &&
    [0, 1, 2].every(i => Number.isSafeInteger(p.ticks[i]) && p.ticks[i] >= 2) &&
    [p.lift, p.powerDistance].every(v => finite(v) && v > 0) &&
    [p.spread, p.sway, p.bob].every(v => finite(v) && v >= 0);
}

export class Gait {
  constructor(profile, origin = [0, 0]) {
    if (!pair(origin)) throw RangeError('Invalid stage origin');
    this.profile = valid(profile) ? structuredClone(profile) : null;
    this.target = this.anchor = this.back = [...origin];
    this.generation = this.clock = 0;
    this.segment = null;
  }

  go(point, generation) {
    if (!this.profile || !pair(point)) return false;
    if (!Number.isSafeInteger(generation) || generation <= this.generation) return false;
    this.target = [...point];
    this.generation = generation;
    return true;
  }

  stop(generation) {
    if (!this.go(this.segment?.age ? this.segment.next : this.anchor, generation)) return false;
    if (this.segment?.age === 0) {
      this.segment = null;
      if (this.active) this.plan();
    }
    return true;
  }

  get active() {
    return !!this.segment || !same(this.back, this.anchor) || !same(this.target, this.anchor);
  }

  plan() {
    const {profile: p, anchor, back, target} = this;
    const first = same(anchor, back);
    const d = delta(target, anchor);
    const close = same(target, anchor) || (!first &&
      (anchor[0] - back[0]) * d[0] + (anchor[1] - back[1]) * d[1] <= 0);
    const count = Math.ceil(Math.hypot(...d.map((v, i) => v / p.step[i])) - 1e-9);
    const next = close ? anchor : count <= 1 ? target : add(anchor, d.map(v => v / count));
    if (first) this.swing = d[0] >= 0 ? 0 : 1;
    this.segment = {first, close, next, age: 0, duration: p.ticks[close ? 2 : first ? 0 : 1]};
  }

  step() {
    if (!this.active) return;
    if (!this.segment) this.plan();
    this.clock++;
    const s = this.segment;
    if (++s.age === s.duration) {
      this.back = this.anchor;
      this.anchor = s.next;
      this.swing = 1 - this.swing;
      this.segment = null;
      if (this.active) this.plan();
    }
  }

  get pose() {
    const {profile: p, anchor: a, back: b, segment: s} = this;
    if (!p) return {movement: 'unbound', rootOffset: [...a], feet: []};
    const time = this.clock / 30;
    const u = s ? s.age / s.duration : 0;
    const next = s?.next ?? a;
    const sign = this.swing === 0 ? 1 : -1;
    const power = Math.min(1, Math.hypot(...delta(next, b)) / p.powerDistance);
    const bob = Math.sin(Math.PI * u) ** 2 * power;
    // Midpoint to midpoint via the planted footprint. The last step has
    // a repeated endpoint, so the root decelerates to zero.
    const rootOffset = a.map((x, i) => x + .5 * ((b[i] - x) * (1 - u) ** 2 +
      (next[i] - x) * u ** 2) - bob * (i ? p.bob : sign * p.sway));
    const v = Math.min(1, Math.max(0, (u - .06) / .88));
    const arc = v === 1 ? 0 : Math.sin(Math.PI * v) ** 2;
    const envelope = !s ? 0 : s.first ? smooth(u) : s.close ? smooth(1 - u) : 1;
    const feet = sides.map((side, i) => {
      const moving = s && i === this.swing;
      const lift = moving ? p.lift * (s.first || s.close ? .78 : 1) * arc * Math.sqrt(power) : 0;
      const point = moving ? b.map((x, j) => x + (next[j] - x) * smooth(v) +
        (j ? -lift : sign * p.spread * arc * power)) : a;
      return {side, local: delta(point, rootOffset), world: add(point, p.soles[side]), lift,
        contact: lift > 0 ? 'swing' : 'support'};
    });
    return {version: 1, facing: p.facing, time, generation: this.generation, rootOffset, feet,
      movement: !s ? 'idle' : s.close ? 'brake' : s.first ? 'start' : 'walk',
      envelope, arm: -sign * Math.cos(Math.PI * u) * envelope, weight: -sign * bob};
  }
}
