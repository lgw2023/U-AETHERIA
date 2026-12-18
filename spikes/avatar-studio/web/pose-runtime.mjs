import {deform} from './mesh.mjs';

// Renderer-independent counterpart of studio.pose. Affine arrays are row-major 2x3.
const identity = [1, 0, 0, 0, 1, 0];
const minScale = 1e-4;
const maxAffine = 1e7;

function invariant(condition, message) {
  if (!condition) throw Error(message);
}

function multiply([a, b, x, c, d, y], [e, f, u, g, h, v]) {
  return [a * e + b * g, a * f + b * h, a * u + b * v + x,
    c * e + d * g, c * f + d * h, c * u + d * v + y];
}

function checked(matrix, id) {
  const [a, b, , c, d] = matrix;
  invariant(matrix.every(value => Number.isFinite(value) && Math.abs(value) <= maxAffine),
    'Non-finite or excessive affine: ' + id);
  const determinant = a * d - b * c;
  invariant(determinant > 0 && determinant >= minScale * Math.hypot(a, b, c, d),
    'Singular or folded affine: ' + id);
  return matrix;
}

function local(channels, [px, py]) {
  if (!channels) return identity;
  const angle = (channels.rotate ?? 0) * Math.PI / 180;
  const sx = 1 + (channels.scale_x ?? 0);
  const sy = 1 + (channels.scale_y ?? 0);
  invariant(sx >= minScale && sy >= minScale, 'Singular or folded local affine');
  const cos = Math.cos(angle), sin = Math.sin(angle);
  const a = cos * sx, b = -sin * sy, c = sin * sx, d = cos * sy;
  return [a, b, px - (a * px + b * py) + (channels.x ?? 0),
    c, d, py - (c * px + d * py) + (channels.y ?? 0)];
}

export class PoseEvaluator {
  constructor(recipe, geometry) {
    this.recipe = recipe;
    this.joints = geometry.joint_order.map(id => {
      const joint = recipe.joints[id];
      return [id, joint.parent, recipe.anchors[joint.pivot].point];
    });
    this.parts = geometry.parts.map(part => [part, Object.entries(part.weights).sort(compareKeys)]);
  }

  evaluateMotion(motion, {time, generation}, values = {}) {
    const binding = this.recipe.motion_binding;
    if (!binding || motion?.version !== binding.version || motion.facing !== binding.facing) {
      return {status: 'unsupported'};
    }
    if (!Number.isInteger(generation) || motion.generation !== generation || motion.time !== time) {
      return {status: 'stale'};
    }
    const pair = point => Array.isArray(point) && point.length === 2 && point.every(Number.isFinite);
    invariant(pair(motion.rootOffset) && Array.isArray(motion.feet) && motion.feet.length === 2,
      'Invalid embodied input');
    const controls = {...values};
    const feet = new Map();
    for (const foot of motion.feet) {
      invariant((foot.side === 'left' || foot.side === 'right') && !feet.has(foot.side) &&
        (foot.contact === 'support' || foot.contact === 'swing') && pair(foot.local),
        'Invalid anatomical foot target');
      feet.set(foot.side, foot.contact);
      const {x, y} = binding[foot.side];
      [controls[x], controls[y]] = foot.local;
    }
    const frame = this.evaluate(controls, time);
    return {status: 'ok', frame: {...frame, generation, rootOffset: [...motion.rootOffset],
      contacts: Object.fromEntries(feet), movement: motion.movement}};
  }

  evaluate(values = {}, time = 0, {meshTargets = false} = {}) {
    invariant(Number.isFinite(time) && time >= 0 && time <= maxAffine, 'Invalid pose time');
    const effects = new Map();
    for (const [key, value] of Object.entries(values).sort(compareKeys)) {
      invariant(Object.hasOwn(this.recipe.parameters, key) && Number.isFinite(value),
        'Invalid runtime parameter: ' + key);
      const param = this.recipe.parameters[key];
      invariant(value >= param.range[0] && value <= param.range[1], 'Parameter outside range: ' + key);
      for (const {target, channel, gain} of param.effects) {
        const accumulated = effects.get(target) ?? Object.create(null);
        accumulated[channel] = (accumulated[channel] ?? 0) + gain * value;
        effects.set(target, accumulated);
      }
    }
    const world = new Map([[null, identity]]);
    for (const [id, parent, pivot] of this.joints) {
      const base = world.get(parent);
      const pose = local(effects.get(id), pivot);
      world.set(id, pose === identity ? base : checked(multiply(base, pose), id));
    }
    const parts = this.parts.map(([part, weights]) => {
      const blended = Array(6).fill(0);
      for (const [id, weight] of weights) {
        const matrix = world.get(id);
        for (let index = 0; index < blended.length; index++) blended[index] += weight * matrix[index];
      }
      const channels = effects.get(part.id);
      const pose = local(channels, part.pivot_point);
      const matrix = checked(pose === identity ? blended : multiply(blended, pose), part.id);
      const opacity = Math.min(1, Math.max(0, part.neutral_opacity + (channels?.opacity ?? 0)));
      const target = {id: part.id, matrix, opacity};
      if (part.deformation) {
        target.vertices = deform(part, values, world, pose, matrix);
      } else if (meshTargets) {
        const [a, b, x, c, d, y] = matrix;
        target.vertices = part.geometry.vertices.map(([px, py]) => [a * px + b * py + x, c * px + d * py + y]);
      }
      return target;
    });
    return {time, canvas: this.recipe.canvas.size, parts};
  }
}

function compareKeys([a], [b]) {
  return a < b ? -1 : Number(a > b);
}

export class Timeline {
  constructor(evaluator, tracks) {
    this.evaluator = evaluator;
    this.tracks = Object.entries(tracks).map(([name, keys]) => {
      invariant(Object.hasOwn(evaluator.recipe.parameters, name), 'Invalid track: ' + name);
      const [low, high] = evaluator.recipe.parameters[name].range;
      invariant(keys.length && keys[0][0] === 0 && keys[0][1] === 0, 'Track must start at neutral');
      let last = -1;
      const copy = keys.map(([time, value]) => {
        invariant(Number.isFinite(time) && time >= 0 && time <= maxAffine && time > last &&
          Number.isFinite(value) && value >= low && value <= high, 'Invalid track key: ' + name);
        last = time;
        return [time, value];
      });
      return [name, copy];
    });
  }

  sample(time, options) {
    invariant(Number.isFinite(time) && time >= 0 && time <= maxAffine, 'Invalid pose time');
    const values = this.tracks.map(([name, keys]) => {
      for (let index = 1; index < keys.length; index++) {
        const [end, b] = keys[index];
        if (time <= end) {
          const [start, a] = keys[index - 1];
          return [name, a + (b - a) * (time - start) / (end - start)];
        }
      }
      return [name, keys.at(-1)[1]];
    });
    return this.evaluator.evaluate(Object.fromEntries(values), time, options);
  }
}

export class FrameGate {
  generation = 0;
  sequence = 0;
  pending = null;
  running = false;

  start() {
    this.stop();
    this.running = true;
  }

  stop() {
    this.generation++;
    this.pending = null;
    this.running = false;
  }

  issue() {
    if (!this.running) return null;
    this.pending = Object.freeze({generation: this.generation, sequence: ++this.sequence});
    return this.pending;
  }

  accept(ticket) {
    if (!this.running || !ticket || this.pending !== ticket) return false;
    this.pending = null;
    return true;
  }
}

export function reviewTracks(recipe, report) {
  const tracks = {};
  const approved = Object.values(report.actions).filter(action => action.continuous_motion_passed);
  for (const [name, parameter] of Object.entries(recipe.parameters)) {
    const action = Object.entries(recipe.actions).find(([id, a]) => {
      const result = report.actions[id];
      return Object.hasOwn(a.probe, name) && approved.includes(result);
    });
    if (!action) continue;
    const [, a] = action;
    // The paired actions are represented by their independent controls when available.
    if (!a.side && a.kind === 'blink' && approved.some(p => p.kind === a.kind && p.side === 'left')) continue;
    if (!a.side && a.kind === 'gaze' && approved.some(p => p.kind === a.kind && p.side === 'left')) continue;
    const start = a.side === 'right' ? .65 : 0;
    const [low] = parameter.range;
    tracks[name] = [[0, 0]];
    if (start) tracks[name].push([start, 0]);
    tracks[name].push([start + .3, a.probe[name]], [start + .65, 0], [start + 1, low], [start + 1.3, 0]);
  }
  for (const part of recipe.parts) {
    for (const name of Object.keys(part.deformation?.controls ?? {})) {
      if (tracks[name]) continue;
      const [low, high] = recipe.parameters[name].range;
      tracks[name] = [[0, 0], [.65, high], [1.3, 0], [1.95, low], [2.6, 0]];
    }
  }
  for (const {output, driver, frequency_hz, damping} of recipe.physics ?? []) {
    const keys = tracks[driver];
    if (!keys || tracks[output]) continue;
    const [low, high] = recipe.parameters[output].range;
    const dt = 1 / 240;
    const omega = 2 * Math.PI * frequency_hz;
    let position = 0, velocity = 0, end = 1;
    tracks[output] = [[0, 0]];
    for (let index = 1; index <= 624; index++) {
      const time = index * dt;
      while (end < keys.length - 1 && keys[end][0] < time) end++;
      const [start, a] = keys[end - 1], [stop, b] = keys[end];
      const target = time >= stop ? b : a + (b - a) * (time - start) / (stop - start);
      const acceleration = omega ** 2 * (target - position) - 2 * damping * omega * velocity;
      velocity += dt * acceleration;
      position += dt * velocity;
      tracks[output].push([time, Math.min(high, Math.max(low, position))]);
    }
  }
  return tracks;
}
