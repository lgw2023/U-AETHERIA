// Mask Recipe v1. Evaluation uses character-space integer pixel centers.
const clamp = (value, low, high) => Math.min(Math.max(value, low), high);
const smooth = value => {
  const t = clamp(value, 0, 1);
  return t * t * (3 - 2 * t);
};
function nearestEven(value) {
  const lower = Math.floor(value);
  const fraction = value - lower;
  return lower + (fraction > .5 || (fraction === .5 && lower % 2 !== 0) ? 1 : 0);
}
export function alpha8(value) {
  check(Number.isFinite(value), 'Non-finite mask alpha');
  return nearestEven(255 * clamp(value, 0, 1));
}

const operations = new Map(Object.entries({
  '+': [2, (a, b) => a + b], '-': [2, (a, b) => a - b],
  '*': [2, (a, b) => a * b], '/': [2, (a, b) => b === 0 ? 0 : a / b],
  min: [2, Math.min], max: [2, Math.max], abs: [1, Math.abs],
  length: [2, (x, y) => Math.sqrt(x * x + y * y)],
  clamp: [3, clamp], smooth: [1, smooth], alpha8: [1, alpha8],
  interval: [3, (value, start, end) => Number(start <= value && value <= end)],
}));

function check(ok, message) {
  if (!ok) throw new Error(message);
}

export function rowWeight(curve, coordinate) {
  for (let i = 1; i < curve.length; i++) {
    const [end, endWeight] = curve[i];
    if (coordinate <= end) {
      const [start, weight] = curve[i - 1];
      return weight + Math.max(0, (coordinate - start) / (end - start)) * (endWeight - weight);
    }
  }
  return curve.at(-1)[1];
}

function validateCurve(curve) {
  check(Array.isArray(curve) && curve.length > 0 && curve.length <= 64 &&
    curve.every(([y, w], i) => Number.isFinite(y) && Number.isFinite(w) &&
      w >= 0 && w <= 1 && (i === 0 || y > curve[i - 1][0])), 'Invalid mask weight curve');
}

function compile(expression, state, depth = 0) {
  check(--state.remaining >= 0 && depth < 32, 'Mask expression exceeds size limit');
  if (Number.isFinite(expression) && Math.abs(expression) <= 1e6) return {run: () => expression, x: false, y: false};
  check(Array.isArray(expression), 'Invalid mask node');
  const [op, ...args] = expression;
  if (op === 'x' || op === 'y') {
    check(!args.length, 'Invalid coordinate reference');
    return {run: ctx => ctx[op], x: op === 'x', y: op === 'y'};
  }
  if (op === 'state') {
    const [id, axis] = args;
    check(args.length === 2 && state.inputs.has(id) && [0, 1].includes(axis), 'Unknown mask state reference');
    return {run: ctx => ctx.motion.get(id)[axis], x: false, y: false};
  }
  if (op === 'jointDelta' && state.jointDelta) {
    const [group, axis, fallback] = args;
    check(typeof group === 'string' && [0, 1].includes(axis), 'Invalid joint delta');
    const compiled = compile(fallback, state, depth + 1);
    return {run: ctx => ctx.joints?.delta(group, axis, ctx.x, ctx.y) ?? compiled.run(ctx), x: true, y: true};
  }
  if (op === 'posedCurve') {
    const [curveId, inputId] = args;
    check(args.length === 2 && state.curves.has(curveId) && state.inputs.has(inputId), 'Unknown posed curve binding');
    const curve = state.curves.get(curveId);
    return {run: ctx => rowWeight(curve, inverseRow(curve, ctx.y, ctx.motion.get(inputId)[1])), x: false, y: true};
  }
  if (op === 'curve') {
    check(args.length === 2 && state.curves.has(args[0]), 'Unknown mask weight curve');
    const coordinate = compile(args[1], state, depth + 1);
    const curve = state.curves.get(args[0]);
    return {run: ctx => rowWeight(curve, coordinate.run(ctx)), x: coordinate.x, y: coordinate.y};
  }
  const operation = operations.get(op);
  check(operation && args.length === operation[0], 'Invalid mask operation');
  const inputs = args.map(arg => compile(arg, state, depth + 1));
  const [a, b, c] = inputs;
  const fn = operation[1];
  let calculate;
  if (c) calculate = ctx => fn(a.run(ctx), b.run(ctx), c.run(ctx));
  else if (b) calculate = ctx => fn(a.run(ctx), b.run(ctx));
  else calculate = ctx => fn(a.run(ctx));
  const y = inputs.some(input => input.y);
  if (inputs.some(input => input.x)) return {run: calculate, x: true, y};
  let lastContext, lastY, lastValue;
  return {x: false, y, run: ctx => {
    if (lastContext !== ctx || (y && lastY !== ctx.y)) {
      lastValue = calculate(ctx);
      lastY = ctx.y;
      lastContext = ctx;
    }
    return lastValue;
  }};
}

const validBox = box => Array.isArray(box) && box.length === 4 &&
  box.every(value => Number.isSafeInteger(value) && Math.abs(value) <= 8192) &&
  box[2] > box[0] && box[3] > box[1] && (box[2] - box[0]) * (box[3] - box[1]) <= 4e6;

function sample(alpha, box, x, y) {
  if (x < box[0] || y < box[1] || x >= box[2] || y >= box[3]) return 0;
  return alpha[(y - box[1]) * (box[2] - box[0]) + x - box[0]];
}

function inverseRow(curve, y, dy) {
  const first = curve[0];
  if (y <= first[0] + first[1] * dy) return y - first[1] * dy;
  for (let i = 1; i < curve.length; i++) {
    const [end, weight] = curve[i];
    const destEnd = end + weight * dy;
    const [start, weightStart] = curve[i - 1];
    const destStart = start + weightStart * dy;
    if (y <= destEnd) return start + (y - destStart) * ((end - start) / (destEnd - destStart));
  }
  return y - curve.at(-1)[1] * dy;
}

function warpAlpha(layer, box, dx, dy, curve) {
  const [left, top, right, bottom] = box;
  const width = right - left;
  const alpha = new Uint8Array(width * (bottom - top));
  const [sx, sy, r, b] = layer.box;
  const w = r - sx, h = b - sy;
  const input = layer.alpha;
  for (let y = top; y < bottom; y++) {
    const sourceY = (curve ? inverseRow(curve, y, dy) : y - dy) - sy;
    const shiftX = curve ? rowWeight(curve, sourceY + sy) * dx : dx;
    const gridY = Math.fround(sourceY);
    const iy = Math.floor(gridY), fy = gridY - iy;
    if (iy < -1 || iy >= h) continue;
    const lower = iy >= 0 ? iy * w : -1;
    const upper = iy + 1 < h ? (iy + 1) * w : -1;
    for (let x = left; x < right; x++) {
      const gridX = Math.fround(x - sx - shiftX);
      const ix = Math.floor(gridX), fx = gridX - ix;
      if (ix < -1 || ix >= w) continue;
      const a = lower >= 0 && ix >= 0 ? input[lower + ix] : 0;
      const b = lower >= 0 && ix + 1 < w ? input[lower + ix + 1] : 0;
      const c = upper >= 0 && ix >= 0 ? input[upper + ix] : 0;
      const d = upper >= 0 && ix + 1 < w ? input[upper + ix + 1] : 0;
      alpha[(y - top) * width + x - left] = nearestEven(Math.fround(
        (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy));
    }
  }
  return alpha;
}

function location(layer, motion, curves) {
  const [dx, dy] = layer.input ? motion.get(layer.input) : [0, 0];
  const curve = layer.curve ? curves.get(layer.curve) : null;
  if (curve && (dx || dy)) {
    for (let i = 1; i < curve.length; i++) {
      const [start, w0] = curve[i - 1];
      const [end, w1] = curve[i];
      check(end - start + (w1 - w0) * dy > 0, 'Folded mask registration');
    }
  }
  const integral = Number.isInteger(dx) && Number.isInteger(dy) && (!curve || (!dx && !dy));
  const [x, y, r, b] = layer.box;
  if (integral && !layer.padRest) return {box: [x + dx, y + dy, r + dx, b + dy], alpha: layer.alpha};
  const box = curve ? [Math.floor(x + Math.min(0, dx)) - 2, Math.floor(y + Math.min(0, dy)) - 2,
    Math.ceil(r + Math.max(0, dx)) + 2, Math.ceil(b + Math.max(0, dy)) + 2] :
    [Math.floor(x + dx) - 2, Math.floor(y + dy) - 2, Math.ceil(r + dx) + 2, Math.ceil(b + dy) + 2];
  return {box, alpha: layer.alpha && warpAlpha(layer, box, dx, dy, curve)};
}

function valueAsByte(value) {
  check(Number.isInteger(value) && value >= 0 && value <= 255, 'Mask expression must return an Alpha8 byte');
  return value;
}

function paintExpression({box}, rule, ctx) {
  const [x, y, right, bottom] = box;
  const width = right - x;
  const mask = new Uint8Array(width * (bottom - y));
  for (let row = y; row < bottom; row++) {
    ctx.y = row;
    const start = (row - y) * width;
    if (!rule.x) {
      mask.fill(valueAsByte(rule.run(ctx)), start, rule.y ? start + width : mask.length);
      if (!rule.y) break;
      continue;
    }
    for (let column = x; column < right; column++) {
      ctx.x = column;
      mask[start + column - x] = valueAsByte(rule.run(ctx));
    }
  }
  return mask;
}

function feather(target, donor, donorMask, rule) {
  const [left, top, right, bottom] = target.box;
  const width = right - left;
  const mask = new Uint8Array(width * (bottom - top)).fill(255);
  const donorWidth = donor.box[2] - donor.box[0];
  for (let row = top; row < bottom; row++) {
    if (!target.sourceRow && rule.protectRows.some(([start, end]) => row >= start && row <= end)) continue;
    if (row < donor.box[1] || row >= donor.box[3]) continue;
    const start = (row - top) * width;
    let first = -1, last = -1, count = 0;
    for (let col = 0; col < width; col++) {
      if (target.alpha[start + col] < rule.edgeAlpha) continue;
      if (first < 0) first = col;
      last = col;
      count++;
    }
    if (count < rule.minSolid) continue;
    const linear = rule.interpolation === 'linear';
    const protectedEnd = rule.protectEnd === undefined ? right : left + last - rule.protectEnd + 1;
    const end = Math.min(right, protectedEnd, donor.box[2], left + first + Math.ceil(rule.edgeWidth));
    for (let x = Math.max(left, donor.box[0]); x < end; x++) {
      if (target.sourceRow) {
        const source = target.sourceRow(x, row);
        if (rule.protectRows.some(([start, end]) => source >= start - .5 && source < end + .5)) continue;
      }
      const i = (row - donor.box[1]) * donorWidth + x - donor.box[0];
      const available = Math.floor((donor.alpha[i] * donorMask[i] + 127) / 255);
      const fraction = (rule.edgeWidth - (x - left - first)) / (rule.edgeRamp ?? rule.edgeWidth);
      const edge = linear ? clamp(fraction, 0, rule.edgeCeiling ?? 1) : smooth(fraction);
      const material = (available - rule.donorFloor) / (255 - rule.donorFloor);
      mask[start + x - left] = alpha8(1 - edge *
        (linear ? clamp(material, 0, 1) : smooth(material)) * rule.strength);
    }
  }
  return mask;
}

function compositeAlpha(layers, box) {
  const [x, y, r, b] = box;
  const width = r - x;
  const output = new Uint8Array(width * (b - y));
  for (const layer of layers) {
    const [sx, sy, sr, sb] = layer.box;
    for (let row = Math.max(y, sy); row < Math.min(b, sb); row++) {
      let source = (row - sy) * (sr - sx) + Math.max(x, sx) - sx;
      let dest = (row - y) * width + Math.max(x, sx) - x;
      for (let column = Math.max(x, sx); column < Math.min(r, sr); column++) {
        output[dest] += Math.floor(((255 - output[dest]) * layer.alpha[source++] + 127) / 255);
        dest++;
      }
    }
  }
  return output;
}

function coverageLoss(spec, place, registrations) {
  const boxes = spec.targets.map(id => place(id).box);
  const box = [Math.min(...boxes.map(b => b[0])), Math.min(...boxes.map(b => b[1])),
    Math.max(...boxes.map(b => b[2])), Math.max(...boxes.map(b => b[3]))];
  check(validBox(box), 'Invalid coverage loss bounds');
  const rest = compositeAlpha(spec.layers.map(id => registrations.get(id)), box);
  const posed = compositeAlpha(spec.layers.map(place), box);
  const alpha = rest.map((value, i) => alpha8(smooth((value - spec.restFloor) / spec.restRamp) *
    smooth((value - posed[i] - spec.lossFloor) / spec.lossRamp)));
  return {box, alpha};
}

export class MaskEvaluator {
  constructor(recipe, sources, {jointDelta = false} = {}) {
    check(recipe.version === 1 && Array.isArray(recipe.rules) && recipe.rules.length <= 64, 'Unsupported mask recipe');
    this.inputs = new Map(Object.entries(recipe.inputs));
    this.curves = new Map(Object.entries(recipe.curves));
    check(this.inputs.size <= 32 && [...this.inputs.values()].every(limit =>
      Number.isFinite(limit) && limit > 0 && limit <= 128), 'Invalid mask motion limits');
    for (const curve of this.curves.values()) validateCurve(curve);
    this.layers = new Map(Object.entries(recipe.layers));
    check(this.layers.size <= 64, 'Too many mask registrations');
    for (const [id, layer] of this.layers) {
      check(validBox(layer.box) && (!layer.input || this.inputs.has(layer.input)) &&
        (!layer.curve || (layer.input && this.curves.has(layer.curve))) &&
        (layer.padRest === undefined || (layer.padRest === true && layer.curve)), 'Invalid mask registration: ' + id);
      const alpha = sources.get(id);
      check(alpha === undefined || (alpha instanceof Uint8Array &&
        alpha.length === (layer.box[2] - layer.box[0]) * (layer.box[3] - layer.box[1])), 'Invalid source alpha: ' + id);
      this.layers.set(id, {...layer, alpha});
    }
    this.fields = new Map(Object.entries(recipe.coverageLoss ?? {}));
    check(this.fields.size <= 8, 'Too many coverage loss fields');
    for (const spec of this.fields.values()) {
      check(Array.isArray(spec.layers) && spec.layers.length > 0 && spec.layers.length <= 64 &&
        new Set(spec.layers).size === spec.layers.length && spec.layers.every(id => this.layers.get(id)?.alpha) &&
        Array.isArray(spec.targets) && spec.targets.length > 0 && spec.targets.length <= 64 &&
        spec.targets.every(id => this.layers.has(id)) &&
        [spec.restFloor, spec.restRamp, spec.lossFloor, spec.lossRamp].every(v => Number.isFinite(v) && v >= 0 && v <= 255) &&
        spec.restRamp > 0 && spec.lossRamp > 0, 'Invalid coverage loss field');
    }
    const state = {inputs: this.inputs, curves: this.curves, jointDelta, remaining: 8192};
    const seen = new Set();
    this.rules = recipe.rules.map(rule => {
      check(this.layers.has(rule.target) && !seen.has(rule.target), 'Invalid or repeated mask target');
      seen.add(rule.target);
      if (rule.kind === 'reveal') {
        check(rule.coverageLoss === undefined || this.fields.get(rule.coverageLoss)?.targets.includes(rule.target),
          'Unknown coverage loss target');
        return {...rule, fn: compile(rule.alpha, state)};
      }
      if (rule.kind === 'seam') {
        const donorRule = recipe.rules.find(candidate => candidate.target === rule.donor);
        check(seen.has(rule.donor) && donorRule?.kind === 'reveal' &&
          this.layers.get(rule.donor)?.alpha && this.layers.get(rule.target).alpha &&
          Number.isFinite(rule.strength) && rule.strength >= 0 && rule.strength <= 1 &&
          Number.isFinite(rule.edgeWidth) && rule.edgeWidth > 0 && rule.edgeWidth <= 32 &&
          Number.isInteger(rule.minSolid) && rule.minSolid >= 1 &&
          Number.isInteger(rule.edgeAlpha) && rule.edgeAlpha >= 1 && rule.edgeAlpha <= 255 &&
          Number.isInteger(rule.donorFloor) && rule.donorFloor >= 0 && rule.donorFloor < 255 &&
          (rule.interpolation === undefined || rule.interpolation === 'linear') &&
          (rule.edgeCeiling === undefined || (Number.isFinite(rule.edgeCeiling) && rule.edgeCeiling >= 0 && rule.edgeCeiling <= 1)) &&
          (rule.edgeRamp === undefined || (Number.isFinite(rule.edgeRamp) && rule.edgeRamp > 0 && rule.edgeRamp <= 32)) &&
          (rule.protectEnd === undefined || (Number.isInteger(rule.protectEnd) && rule.protectEnd >= 0 && rule.protectEnd <= 32)) &&
          Array.isArray(rule.protectRows) && rule.protectRows.every(range =>
            range.length === 2 && range.every(Number.isSafeInteger) && range[0] <= range[1]), 'Invalid mask seam');
        return rule;
      }
      if (rule.kind === 'coverage') {
        check(this.layers.get(rule.donor)?.alpha && !this.layers.get(rule.donor).input &&
          Number.isInteger(rule.threshold) && rule.threshold >= 1 && rule.threshold <= 255, 'Invalid mask coverage');
        const fn = compile(rule.opacity, state);
        check(!fn.x && !fn.y, 'Coverage opacity must be a frame constant');
        return {...rule, fn};
      }
      throw new Error('Unknown mask rule');
    });
  }

  evaluate(state, joints) {
    const motion = new Map();
    for (const [id, limit] of this.inputs) {
      check(Array.isArray(state[id]) && state[id].length === 2 &&
        state[id].every(value => Number.isFinite(value) && Math.abs(value) <= limit), 'Invalid mask motion: ' + id);
      motion.set(id, state[id]);
    }
    const ctx = {motion, joints, x: 0, y: 0};
    const positioned = new Map();
    const place = id => {
      if (!positioned.has(id)) {
        const layer = this.layers.get(id);
        positioned.set(id, joints?.position(id, layer) ?? location(layer, motion, this.curves));
      }
      return positioned.get(id);
    };
    const masks = new Map();
    const fields = new Map();
    for (const rule of this.rules) {
      const target = place(rule.target);
      let opacity = 1, bytes;
      if (rule.kind === 'reveal') {
        bytes = paintExpression(target, rule.fn, ctx);
        if (rule.coverageLoss) {
          if (!fields.has(rule.coverageLoss)) {
            fields.set(rule.coverageLoss, coverageLoss(this.fields.get(rule.coverageLoss), place, this.layers));
          }
          const field = fields.get(rule.coverageLoss);
          const [x, y, r, b] = target.box;
          for (let row = y; row < b; row++) {
            for (let col = x; col < r; col++) {
              const i = (row - y) * (r - x) + col - x;
              bytes[i] = Math.max(bytes[i], sample(field.alpha, field.box, col, row));
            }
          }
        }
      } else if (rule.kind === 'seam') {
        bytes = feather(target, place(rule.donor), masks.get(rule.donor).bytes, rule);
      } else {
        const strength = rule.fn.run(ctx);
        check(Number.isFinite(strength), 'Non-finite coverage opacity');
        opacity = clamp(strength, 0, 1);
        const donor = place(rule.donor);
        const [x, y, right, bottom] = target.box;
        bytes = new Uint8Array((right - x) * (bottom - y));
        if (opacity) {
          for (let row = y; row < bottom; row++) {
            for (let col = x; col < right; col++) {
              if (sample(donor.alpha, donor.box, col, row) >= rule.threshold) {
                bytes[(row - y) * (right - x) + col - x] = 255;
              }
            }
          }
        }
      }
      masks.set(rule.target, {box: target.box, bytes, opacity});
    }
    return masks;
  }
}
