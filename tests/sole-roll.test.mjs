import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {add, groundClearance, rotate} from '../web/leg-joints.mjs';
import {allowedContact, footContact, rollSole, tangentEase} from '../web/sole-roll.mjs';

const profile = JSON.parse(readFileSync(new URL('../adapters/loco/profiles/s05-r11-sole-v1.json', import.meta.url)));
const place = (sole, angle, p) => add(rotate(p, angle), rollSole(sole, angle).translation);
for (const [side, sole] of Object.entries(profile.sides)) {
  test(`${side} Alpha128 support, active anchor and exact neutral`, () => {
    for (const sign of [-1, 1]) for (let step = 0; step <= 1000; step++) {
      const angle = sign * step / 100;
      const {anchor, point, translation} = rollSole(sole, angle);
      const transform = p => add(rotate(p, angle), translation);
      assert.ok(Math.abs(groundClearance(sole.contour, transform, sole.neutral.y)) < 1e-9);
      assert.ok(Math.hypot(...transform(point).map((v, i) => v - anchor[i])) < 1e-9);
    }
    assert.deepEqual(rollSole(sole, 0).translation, [0, 0]);
  });

  test(`${side} tangent carries the next anchor and stops angular velocity`, () => {
    for (const chain of [sole.heel, sole.toe]) {
      for (const event of chain.events.filter(event => Math.abs(event.angleDegrees) < 10)) {
        const angle = event.angleDegrees;
        const old = rollSole(sole, angle - Math.sign(angle) * 1e-8);
        const {anchor, point} = rollSole(sole, angle);
        assert.deepEqual(point, event.new);
        const imposed = add(old.anchor, rotate(point.map((v, i) => v - old.point[i]), angle));
        assert.ok(Math.hypot(...imposed.map((v, i) => v - anchor[i])) < 1e-12);
        const far = Math.sign(angle) * 10;
        const progress = angle / far;
        const previous = tangentEase(sole, 0, far, progress - 1e-6);
        const next = tangentEase(sole, 0, far, progress + 1e-6);
        for (const p of sole.supportHull) {
          assert.ok(Math.hypot(...place(sole, next, p).map((v, i) => v - place(sole, previous, p)[i])) < 1e-7);
        }
      }
    }
  });
}

test('LOCO double support joins heel-to-flat and toe-to-swing without a pose jump', () => {
  const timing = {mode: 'steady', lead: 'left', doubleSupport: [.48, .51]};
  const limits = {roll: 4, swing: 1};
  for (const [side, p, phase, state] of [['right', 1, .48, 'HeelContact'], ['left', 0, .51, 'ToeContact']]) {
    const sole = profile.sides[side];
    const edge = footContact({side, contact: 'support'}, sole, {...timing, phase}, limits);
    const swing = footContact({side, contact: 'swing', swingPhase: p === 1 ? 1 - 1e-8 : 1e-8}, sole, timing, limits);
    assert.equal(edge.state, state);
    assert.ok(Math.abs(swing.angle - edge.angle) < 1e-9);
  }
  assert.ok(allowedContact('HeelContact', 'FlatSupport'));
  assert.ok(allowedContact('FlatSupport', 'ToeContact'));
  assert.ok(allowedContact('ToeContact', 'Swing'));
  assert.ok(allowedContact('Swing', 'HeelContact'));
  assert.equal(allowedContact('HeelContact', 'ToeContact'), false);
});

test('right knee has exact neutral, constant lengths and an explicit limited reach', async () => {
  const {flexLeg} = await import('../web/flex-leg.mjs');
  const base = new URL('../adapters/loco/profiles/', import.meta.url);
  const {sides:{right:{joints}}} = JSON.parse(readFileSync(new URL('s05-r10-joints.json',base)));
  const {rightLeg:policy} = JSON.parse(readFileSync(new URL('s05-r11-motion-v1.json',base)));
  const neutral = flexLeg(joints,joints.ankle.point,policy,0);
  for (const key of ['hip','knee','ankle','pelvis']) assert.deepEqual(neutral[key],joints[key].point);
  assert.ok(Math.abs(neutral.flex - 1.757968) < 1e-6);
  let previous = neutral.knee;
  for (let i = 1; i <= 900; i++) {
    const lift = i / 100;
    const ankle = [joints.ankle.point[0],joints.ankle.point[1]-lift];
    const result = flexLeg(joints,ankle,policy,lift);
    if (lift === 9) assert.equal(result.status, 'joint-limit');
    assert.deepEqual(result.ankle,ankle);
    assert.ok(result.lengthError < 1e-10);
    assert.ok(Math.hypot(...result.knee.map((value,i) => value-previous[i])) < .05);
    previous = result.knee;
  }
});
