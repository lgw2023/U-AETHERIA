import {strict as assert} from 'node:assert';
import {test} from 'node:test';
import {bindChart} from '../adapters/webgl2/row-rig.mjs';
import {meshGuard} from '../web/mesh.mjs';
import {PoseEvaluator} from '../web/pose-runtime.mjs';

test('a registered row chart keeps its UV grid and applies only its anatomical chain motion', () => {
  const {recipe, geometry} = bindChart({
    facing: 'right', size: [64, 64], hipCurve: [[4, 0], [12, .5], [20, 1]],
    parts: [
      {id: 'far-skin', bounds: [0, 2, 8, 24], mode: 'row', side: 'left'},
      {id: 'far-boot', bounds: [0, 21, 8, 32], mode: 'rigid', side: 'left'},
      {id: 'near-band', bounds: [10, 2, 14, 24], mode: 'row', side: 'right'},
    ],
  });
  const evaluator = new PoseEvaluator(recipe, geometry);
  const rest = evaluator.evaluate();
  const motion = {version: 1, generation: 2, time: .25, facing: 'right', rootOffset: [16, 0],
    feet: [{side: 'left', contact: 'swing', local: [4, -2]},
      {side: 'right', contact: 'support', local: [-1, 0]}]};
  const {status, frame} = evaluator.evaluateMotion(motion, {time: .25, generation: 2});
  assert.equal(status, 'ok');
  assert.deepEqual(frame.rootOffset, [16, 0]);
  assert.deepEqual(frame.contacts, {left: 'swing', right: 'support'});
  assert.deepEqual(geometry.parts[0].geometry.vertices[4], [0, 12.5]);
  assert.deepEqual(rest.parts[0].vertices[4], [0, 12.5]);
  assert.deepEqual(frame.parts[0].vertices[4], [2, 11.5]);
  assert.deepEqual(frame.parts[1].matrix, [1, 0, 4, 0, 1, -2]);
  assert.deepEqual(frame.parts[2].vertices[4], [9.5, 12.5]);
  assert.doesNotThrow(() => meshGuard(geometry.parts[0].geometry)(frame.parts[0].vertices, 'far-skin'));
  assert.equal(evaluator.evaluateMotion(motion, {time: .25, generation: 3}).status, 'stale');
});
