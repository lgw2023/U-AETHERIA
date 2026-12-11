import {bindChart} from './row-rig.mjs';
import {LiveMask} from '/live-mask.mjs';
import {PoseEvaluator} from '/pose-runtime.mjs';
import {WebGLPoseRenderer} from '/webgl-adapter.mjs';

export const motionState = packet => Object.fromEntries(
  packet.feet.map(foot => [foot.side === 'left' ? 'L' : 'R', foot.local]));

async function packageJSON(base, name) {
  const response = await fetch(base + name);
  if (!response.ok) throw Error('Package unavailable: ' + name);
  return response.json();
}

export async function loadLiveRenderer(canvas, base, {bind = bindChart, jointMasks} = {}) {
  const started = performance.now();
  const [chart, masks] = await Promise.all([packageJSON(base, 'chart.json'), packageJSON(base, 'mask-recipe.json')]);
  const sources = new Map(Object.entries(masks.alpha).map(([id, value]) =>
    [id, Uint8Array.from(atob(value), char => char.charCodeAt(0))]));
  const mask = new LiveMask(masks.recipe, sources, jointMasks);
  const {recipe, geometry} = await bind(chart);
  const pose = new PoseEvaluator(recipe, geometry);
  const adapter = new WebGLPoseRenderer(canvas, {clipAtlasSize: mask.size});
  const textureStart = performance.now();
  await adapter.load(chart.size, geometry.parts, part => ({
    url: base + part.texture, key: part.padded_png_sha256,
  }));
  const initialization = {totalMs: performance.now() - started, textureAndGeometryMs: performance.now() - textureStart,
    alphaSourceBytes: [...sources.values()].reduce((sum, bytes) => sum + bytes.length, 0), clipTextureSize: mask.size};
  let committed = -1, lastTime = -Infinity;
  return {adapter, chart, geometry, initialization,
    draw(packet, generation, {registered = false, synchronize = false, values = {}, maskPose} = {}) {
      if (generation < committed || (generation === committed && packet.time < lastTime)) return {status: 'stale'};
      const start = performance.now();
      const result = pose.evaluateMotion(packet, {time: packet.time, generation}, values);
      if (result.status !== 'ok') return result;
      const frame = result.frame;
      const poseMs = performance.now() - start;
      const masked = mask.apply(frame, motionState(packet), jointMasks?.project(frame, geometry, maskPose));
      const drawStart = performance.now();
      const pixels = adapter.draw(registered ? {...frame, rootOffset: [0, 0]} : frame,
        {synchronize, clipUpdates: masked.updates});
      committed = generation;
      lastTime = packet.time;
      return {status: 'ok', frame, pixels, poseMs, maskMs: masked.evaluationMs, maskAndPatchMs: masked.totalMs,
        drawMs: performance.now() - drawStart,
        uploadBytes: masked.updates.reduce((total, region) => total + region.data.length, 0)};
    },
  };
}
