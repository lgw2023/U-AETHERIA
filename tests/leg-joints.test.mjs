import assert from 'node:assert/strict';
import test from 'node:test';
import {contactTransform, groundClearance, localToStage, solveTwoBone} from '../web/leg-joints.mjs';

const heel = [0, 0], toe = [20, 0];
const outline = [heel, toe, [21, -3], [11, -8], [-1, -3]];
const landing = [100, 80];
const root = [12, -5];
const tolerance = 1e-10;

test('heel, flat and toe transfer preserve the material contact and ground clearance', () => {
  for (const [state, contact, sign] of [['HeelContact', heel, -1], ['ToeContact', toe, 1]]) {
    const anchor = [landing[0] + contact[0], landing[1]];
    for (let i = 0; i <= 40; i++) {
      const place = contactTransform({state, angle: sign * 4 * i / 40, point: contact, anchor, rootOffset: root});
      const stage = point => localToStage(place(point), root);
      assert.deepEqual(stage(contact), anchor);
      assert.ok(Math.abs(groundClearance(outline, stage, landing[1])) < tolerance);
    }
    const place = contactTransform({state, angle: 0, point: contact, anchor, rootOffset: root});
    const flat = contactTransform({state: 'FlatSupport', angle: 0, point: heel, anchor: landing, rootOffset: root});
    assert.deepEqual(outline.map(place), outline.map(flat));
  }
  const swing = contactTransform({state: 'Swing', angle: 4, point: heel,
    anchor: [landing[0], landing[1] - 4], rootOffset: root});
  assert.ok(groundClearance(outline, point => localToStage(swing(point), root), landing[1]) > 0);
  assert.throws(() => contactTransform({state: 'FlatSupport', angle: 1}), /contact/);
});

test('analytic IK preserves lengths and reports reach and flex limits explicitly', () => {
  const data = {hip: [0, 0], ankle: [0, 19], lengths: [10, 10], bend: 1, flexRange: [0, 40]};
  const solution = solveTwoBone(data);
  assert.equal(solution.status, 'ok');
  assert.ok(solution.lengthError < tolerance);
  assert.ok(solution.knee[0] < 0);
  assert.deepEqual(solution.ankle, data.ankle);
  assert.equal(solveTwoBone({...data, ankle: [0, 21]}).status, 'unreachable');
  assert.equal(solveTwoBone({...data, flexRange: [0, 10]}).status, 'joint-limit');
});

test('rotated donor alpha and protected source rows use the same inverse as the mesh', async () => {
  const {projectMaskPart} = await import('../adapters/webgl2/joint-mask-pose.mjs');
  const layer = {box:[0,0,2,2], alpha:Uint8Array.of(255,0,0,0)};
  const part = {geometry:{vertices:[[0,0],[2,0],[0,2],[2,2]], triangles:[[0,1,2],[1,3,2]]}};
  const transformed = projectMaskPart(layer, part, {matrix:[0,-1,2,1,0,0]});
  const [x,y,right] = transformed.box;
  const alphaAt = (u,v) => transformed.alpha[(v-y)*(right-x)+u-x];
  assert.equal(alphaAt(1,0),255);
  assert.equal(alphaAt(0,0),0);
  assert.equal(transformed.sourceRow(1,0),0);
  assert.equal(transformed.sourceRow(0,0),1);
});
