// A track contains local projected sole positions in stage pixels, including lift.
// Character texture keys belong to the caller, indexed by turn.route and turn.frame.
import {Gait} from './shared-gait.mjs';

const sides = ['left', 'right'];
const angle = {front:0, left:-90, right:90};
const bounded = v => Number.isFinite(v) && Math.abs(v) <= 1e7;
const pair = v => Array.isArray(v) && v.length === 2 && bounded(v[0]) && bounded(v[1]);
const close = (a,b) => Math.abs(a-b) < 1e-7;
const same = (a,b) => close(a[0],b[0]) && close(a[1],b[1]);

function validTrack(rows, from, to) {
  if (!Array.isArray(rows) || rows.length < 3) return false;
  const sign = Math.sign(angle[to.facing]-angle[from.facing]);
  let prev;
  for (const row of rows) {
    if (!bounded(row?.yaw) || (prev && sign*(row.yaw-prev.yaw) < 0)) return false;
    let shared = false;
    for (const side of sides) {
      const f = row[side], last = prev?.[side];
      if (!pair(f?.xy) || !bounded(f.yaw) || !bounded(f.lift) || f.lift < 0 ||
          Math.abs(f.yaw-row.yaw)>90) return false;
      if (last && !last.lift && !f.lift) {
        if (!same(f.xy,last.xy) || !close(f.yaw,last.yaw)) return false;
        shared = true;
      }
    }
    if (prev && !shared) return false;
    prev = row;
  }
  return [[rows[0],from],[rows.at(-1),to]].every(([r,p]) =>
    r.yaw === angle[p.facing] && sides.every(s => !r[s].lift &&
      r[s].yaw === r.yaw && same(r[s].xy,p.soles[s])));
}

export class TurnWalker {
  constructor(binding, origin=[0,0]) {
    this.gait = new Gait(binding?.front?.facing === 'front' ? binding.front : null, origin);
    this.views = {front:this.gait.profile};
    this.routes = {};
    for (const side of sides) {
      const route = binding?.[side];
      const gait = new Gait(route?.gait).profile;
      if (!this.views.front || gait?.facing !== side ||
          !validTrack(route.out,this.views.front,gait) ||
          !validTrack(route.back,gait,this.views.front)) continue;
      this.views[side] = gait;
      this.routes[side] = structuredClone({out:route.out, back:route.back});
    }
    this.clock = this.serial = this.generation = 0;
    this.intent = this.turn = null;
  }

  accepts(id) {
    return !!this.views.front && Number.isSafeInteger(id) && id > this.generation;
  }

  go(point, facing, id) {
    if (!pair(point) || !Object.hasOwn(angle,facing) || !this.accepts(id)) return false;
    const view = this.views[facing] ? facing : 'front';
    return this.request({point:[...point], view, fallback:view===facing ? null : facing},id);
  }

  face(view, id) {
    if (!Object.hasOwn(this.views,view) || !this.accepts(id)) return false;
    return this.request({view},id);
  }

  stop(id) {
    if (!this.accepts(id)) return false;
    return this.request(null,id);
  }

  request(intent, id) {
    this.intent = intent;
    this.generation = id;
    if (this.gait.active) {
      if (intent?.point && intent.view === this.gait.profile.facing)
        this.gait.go(intent.point,++this.serial);
      else this.gait.stop(++this.serial);
    }
    return true;
  }

  // A desktop host can move a settled stance to a fresh local origin
  // after consuming its translation. Never discard a committed stride.
  reanchor(point) {
    if (this.active || !pair(point)) return false;
    this.gait = new Gait(this.gait.profile, point);
    this.intent = null;
    return true;
  }

  get active() {
    const goal = this.intent;
    return !!this.turn || this.gait.active || !!goal && (goal.view !== this.gait.profile.facing ||
      !!goal.point && goal.point.some((v,i) => v !== this.gait.anchor[i]));
  }

  step() {
    if (!this.active) return;
    this.clock++;
    // Never start a new track until the previous neutral endpoint has been exposed.
    if (!this.turn && !this.gait.active) {
      const from = this.gait.profile.facing, to = this.intent.view;
      if (from === to) this.gait.go(this.intent.point,++this.serial);
      else this.turn = from === 'front' ? {side:to, route:'out', frame:0} :
        {side:from, route:'back', frame:0};
    }
    if (!this.turn) return this.gait.step();
    const t = this.turn;
    if (++t.frame === this.routes[t.side][t.route].length-1) {
      this.gait = new Gait(this.views[t.route === 'out' ? t.side : 'front'], this.gait.anchor);
      this.turn = null;
    }
  }

  get pose() {
    const p = this.gait.pose;
    if (!this.views.front) return p;
    const common = {time:this.clock/30, generation:this.generation, fallback:this.intent?.fallback ?? null};
    if (!this.turn) {
      const yaw = angle[p.facing];
      return {...p, ...common, yaw, feet:p.feet.map(f => ({...f,yaw}))};
    }
    const {side,route,frame} = this.turn;
    const row = this.routes[side][route][frame];
    const feet = sides.map(s => {
      const {xy,lift,yaw} = row[s];
      return {side:s, world:xy.map((v,i) => v+p.rootOffset[i]), yaw, lift,
        contact:lift ? 'swing' : 'support'};
    });
    return {...common, movement:'turn', turn:{...this.turn}, yaw:row.yaw, rootOffset:p.rootOffset, feet};
  }
}
