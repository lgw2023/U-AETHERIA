import {MaskEvaluator} from './mask-recipe.mjs';

// Allocate stable per-rule slots. Translating a mask changes its target box, not its slot.
export function maskSlots(recipe, extraPad = {}) {
  const limit = 512;
  let x = 0, y = 0, height = 0, width = 0;
  const slots = new Map();
  for (const {target} of recipe.rules) {
    const layer = recipe.layers[target];
    const [left, top, right, bottom] = layer.box;
    const pad = layer.curve ? recipe.inputs[layer.input] + 5 : layer.input ? 5 : 0;
    const extent = pad + (extraPad[target] ?? 0);
    const w = right - left + extent, h = bottom - top + extent;
    if (w > limit) throw new Error('Mask exceeds slot width');
    if (x + w > limit) {
      y += height;
      height = 0;
      x = 0;
    }
    slots.set(target, {x, y, w, h, pixels: new Uint8Array(w * h)});
    x += w;
    width = Math.max(width, x);
    height = Math.max(height, h);
  }
  return {size: [width, y + height], slots};
}

function patch(slot, bytes, w, h) {
  let x0 = w, y0 = h, x1 = 0, y1 = 0;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const index = y * slot.w + x;
      const value = bytes[y * w + x];
      if (slot.pixels[index] === value) continue;
      slot.pixels[index] = value;
      x0 = Math.min(x0, x);
      y0 = Math.min(y0, y);
      x1 = Math.max(x1, x + 1);
      y1 = Math.max(y1, y + 1);
    }
  }
  if (x1 === 0) return null;
  const width = x1 - x0, height = y1 - y0;
  const data = new Uint8Array(width * height);
  for (let y = y0; y < y1; y++) {
    data.set(slot.pixels.subarray(y * slot.w + x0, y * slot.w + x1), (y - y0) * width);
  }
  return {x: slot.x + x0, y: slot.y + y0, width, height, data};
}

export class LiveMask {
  constructor(recipe, sources, {extraPad, jointDelta} = {}) {
    this.evaluator = new MaskEvaluator(recipe, sources, {jointDelta});
    const allocation = maskSlots(recipe, extraPad);
    this.size = allocation.size;
    this.slots = allocation.slots;
  }

  apply(frame, motion, joints) {
    const key = JSON.stringify(joints ? [motion, joints.key] : motion);
    const reuse = key === this.lastKey;
    const started = performance.now();
    if (!reuse) this.masks = this.evaluator.evaluate(motion, joints);
    const evaluationMs = performance.now() - started;
    const updates = [];
    for (const part of frame.parts) {
      const mask = this.masks.get(part.id);
      if (!mask) continue;
      const {box: [x, y, r, b], bytes, opacity} = mask;
      part.opacity *= opacity;
      if (!opacity || !bytes.some(value => value !== 0)) {
        part.opacity = 0;
        continue;
      }
      const w = r - x, h = b - y;
      const slot = this.slots.get(part.id);
      if (w > slot.w || h > slot.h) throw new Error('Mask exceeds its slot');
      if (!reuse) {
        const update = patch(slot, bytes, w, h);
        if (update) updates.push(update);
      }
      part.clip = [x, y, w, h, slot.x, slot.y];
    }
    this.lastKey = key;
    return {updates, reused: reuse, evaluationMs, totalMs: performance.now() - started};
  }
}
