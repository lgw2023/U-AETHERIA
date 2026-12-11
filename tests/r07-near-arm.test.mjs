import assert from 'node:assert/strict';
import {test} from 'node:test';
import {meshGuard} from '../web/mesh.mjs';
import {PoseEvaluator} from '../web/pose-runtime.mjs';
import {bindS05NearArm, driver, sleeve, tip} from '../adapters/webgl2/r07-near-arm.mjs';

const chart = {
  facing: 'right', size: [1086, 1448], profile: 'S05-R06-PRACTICAL-D36', upper: {near: 'right'}, motionLimit: 18,
  parts: [
    {id: 'right-boot', mode: 'rigid', side: 'right', bounds: [528, 1242, 676, 1327]},
    {id: sleeve, mode: 'fixed', bounds: [475, 902, 603, 1123]},
  ],
};
const packet = {
  version: 1, facing: 'right', generation: 4, time: 1, rootOffset: [18, 0],
  feet: [
    {side: 'left', contact: 'swing', local: [12, -7]},
    {side: 'right', contact: 'support', local: [-18, 0]},
  ],
};

test('S05 artwork calibration cannot bind to another profile or sleeve registration', () => {
  assert.throws(() => bindS05NearArm({...chart, profile: 'S04-R06-PRACTICAL-D36'}), /frozen D36/);
  const parts = [chart.parts[0], {...chart.parts[1], bounds: [476, 902, 604, 1123]}];
  assert.throws(() => bindS05NearArm({...chart, parts}), /frozen D36/);
});

test('S05 near arm bends without changing shoulder attachment, boot or stage root', () => {
  const {recipe, geometry} = bindS05NearArm(chart);
  const pose = new PoseEvaluator(recipe, geometry);
  const context = {time: packet.time, generation: packet.generation};
  const baseline = pose.evaluateMotion(packet, context).frame;
  const arm = geometry.parts[1];
  const vertices = arm.geometry.vertices;
  const point = vertices.findIndex(([x, y]) => x === tip[0] && y === tip[1]);
  assert.deepEqual(meshGuard(arm.geometry)(baseline.parts[1].vertices, sleeve), vertices);
  for (const amount of [-1, 1]) {
    const {frame} = pose.evaluateMotion(packet, context, {[driver]: amount});
    assert.deepEqual(frame.parts[0], baseline.parts[0]);
    assert.deepEqual(frame.rootOffset, packet.rootOffset);
    assert.deepEqual(frame.contacts, baseline.contacts);
    const moved = frame.parts[1].vertices;
    meshGuard(arm.geometry)(moved, sleeve);
    const displacement = (moved[point][0] - tip[0]) * amount;
    assert.ok(displacement >= 7.8 && displacement <= 8);
    vertices.forEach(([x, y], i) => {
      if (y <= 915) assert.deepEqual(moved[i], [x, y]);
    });
  }
  assert.equal(pose.evaluateMotion(packet, {...context, generation: 5}, {[driver]: 1}).status, 'stale');
});
