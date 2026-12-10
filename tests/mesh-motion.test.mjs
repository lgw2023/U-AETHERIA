import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {meshGuard} from '../web/mesh.mjs';
import {PoseEvaluator} from '../web/pose-runtime.mjs';

const geometry = {
  grid: [2, 2], vertices: [[0, 0], [10, 0], [0, 10], [10, 10]],
  triangles: [[0, 1, 2], [1, 3, 2]],
};

function evaluatorFixture() {
  const feet = ['left', 'right'];
  const controls = Object.fromEntries(feet.flatMap(side => ['x', 'y'].map(axis =>
    [side + axis, {range: [-32, 32], effects: [{target: side, channel: axis, gain: 1}]}])));
  const parts = feet.map(id => ({
    id, weights: {root: 1}, neutral_opacity: 1, pivot_point: [0, 0], geometry,
  }));
  parts[0].deformation = {version: 1, max_offset_px: 5,
    controls: {bend: [{vertex: 3, offset: [3, 1]}]},
    vertex_weights: [{root: 1}, {root: 1}, {root: 1}, {tip: 1}]};
  const recipe = {
    canvas: {size: [80, 80]}, joints: {root: {parent: null, pivot: 'pivot'}, tip: {parent: 'root', pivot: 'pivot'}},
    anchors: {pivot: {point: [0, 0]}}, parts,
    parameters: {...controls, bend: {range: [-2, 2], effects: []},
      skin: {range: [-1, 1], effects: [{target: 'tip', channel: 'x', gain: 1}]}},
    motion_binding: {version: 1, facing: 'left', left: {x: 'leftx', y: 'lefty'},
      right: {x: 'rightx', y: 'righty'}},
  };
  const geo = {joint_order: ['root', 'tip'], parts};
  return {recipe, geo, evaluator: new PoseEvaluator(recipe, geo)};
}

test('one weighted and controlled vertex bends a part while its affine target stays neutral', () => {
  const {evaluator} = evaluatorFixture();
  const neutral = evaluator.evaluate();
  assert.deepEqual(neutral.parts[0].vertices, geometry.vertices);
  const bent = evaluator.evaluate({bend: 1, skin: .5});
  assert.deepEqual(bent.parts[0].matrix, neutral.parts[0].matrix);
  assert.deepEqual(bent.parts[0].vertices, [[0, 0], [10, 0], [0, 10], [13.5, 11]]);
  assert.deepEqual(bent.parts[1], neutral.parts[1]);
  assert.deepEqual(meshGuard(geometry)(bent.parts[0].vertices, 'left'), bent.parts[0].vertices);
  assert.throws(() => evaluator.evaluate({bend: 2}), /displacement limit/);
});

test('geometry rejects collapsed, inverted and non-finite vertices', () => {
  const check = meshGuard(geometry);
  for (const vertex of [[5, 5], [1, 1]]) {
    assert.throws(() => check([...geometry.vertices.slice(0, 3), vertex], 'left'), /degenerate/);
  }
  assert.throws(() => check([[0, NaN], ...geometry.vertices.slice(1)], 'left'), /Invalid mesh/);
});

function motionFixture() {
  return {version: 1, facing: 'left', time: 2, generation: 8, rootOffset: [-16, 0],
    feet: [{side: 'right', contact: 'support', local: [4, 0]},
      {side: 'left', contact: 'swing', local: [-3, -7]}]};
}

test('planner root and anatomical foot targets retain distinct channels and scope', () => {
  const {recipe, geo, evaluator} = evaluatorFixture();
  const motion = motionFixture();
  const {frame} = evaluator.evaluateMotion(motion, {time: 2, generation: 8});
  assert.deepEqual(frame.rootOffset, [-16, 0]);
  assert.deepEqual(frame.contacts, {right: 'support', left: 'swing'});
  assert.deepEqual(frame.parts.map(p => [p.id, p.matrix[2], p.matrix[5]]),
    [['left', -3, -7], ['right', 4, 0]]);
  assert.deepEqual(frame.parts[0].vertices[0], [-3, -7]);
  assert.equal(evaluator.evaluateMotion(motion, {time: 2, generation: 9}).status, 'stale');
  assert.equal(evaluator.evaluateMotion(motion, {time: 3, generation: 8}).status, 'stale');
  assert.equal(evaluator.evaluateMotion({...motion, facing: 'right'}, motion).status, 'unsupported');
  assert.equal(new PoseEvaluator({...recipe, motion_binding: undefined}, geo)
    .evaluateMotion(motion, motion).status, 'unsupported');
  assert.throws(() => evaluator.evaluateMotion({...motion, feet: [motion.feet[0], motion.feet[0]]}, motion),
    /anatomical/);
});

test('optional native S04 control playback uses only current LOCO goals', {skip: !process.env.R03_S04_TRACE}, () => {
  const cases = JSON.parse(readFileSync(process.env.R03_S04_TRACE, 'utf8'));
  const {evaluator} = evaluatorFixture();
  const contacts = new Set();
  for (const {rows} of cases) {
    for (const {packet, native} of rows) {
      const {status, frame} = evaluator.evaluateMotion(packet, packet);
      assert.equal(status, 'ok');
      assert.equal(evaluator.evaluateMotion(packet, {...packet, generation: packet.generation + 1}).status, 'stale');
      assert.deepEqual(frame.rootOffset, packet.rootOffset);
      for (const foot of packet.feet) {
        const layer = frame.parts.find(p => p.id === foot.side);
        assert(Math.abs(layer.matrix[2] - foot.local[0]) < 1e-9);
        assert(Math.abs(layer.matrix[5] - foot.local[1]) < 1e-9);
        const actual = native.find(f => f.side === foot.side[0].toUpperCase());
        assert(actual.target_to_actual_native_px <= .25);
        assert.equal(frame.contacts[foot.side], foot.contact);
        if (foot.contact === 'swing') contacts.add(foot.side);
      }
    }
  }
  assert.deepEqual(contacts, new Set(['left', 'right']));
});
