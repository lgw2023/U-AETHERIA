import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {constrainedLeg} from '../web/constrained-leg.mjs';
import {add, rotate} from '../web/leg-joints.mjs';
import {footContact, rollSole, tangentEase} from '../web/sole-roll.mjs';

const profile = name => JSON.parse(readFileSync(new URL('../adapters/loco/profiles/'+name+'.json',import.meta.url)));
const legs = profile('s05-r10-joints').sides;
const {rightLeg} = profile('s05-r11-motion-v1');
const policy = {...rightLeg, minimumFlexDegrees:.5, maxFlexDegrees:14};

test('S04 rolling derives its anatomical contact signs and two near heel tangents', () => {
  const {left,right} = profile('s04-r12-sole-v1').sides;
  const timing = {mode:'steady',phase:.49,doubleSupport:[.48,.51],lead:'right'};
  assert.ok(footContact({side:'left'},left,timing,{roll:4}).angle > 0);
  assert.ok(footContact({side:'right'},right,timing,{roll:4}).angle < 0);
  assert.deepEqual(rollSole(right,-10).point,[449,1322]);
  const braking = {...timing,mode:'brake'};
  assert.equal(footContact({side:'left',contact:'swing',swingPhase:.92},left,braking,
    {roll:4,swing:1,swingNeutralBand:.12}).angle,0);
  assert.ok(footContact({side:'left',contact:'swing',swingPhase:.92},left,timing,
    {roll:4,swing:1,swingNeutralBand:.12}).angle > 0);
  assert.deepEqual(rollSole(left,4).point,[523,1320]);
  for (const event of left.heel.events.slice(0,2)) {
    const t = 1-event.angleDegrees/4, dt = 1e-6;
    const point = [540,1300];
    const place = progress => {
      const angle = tangentEase(left,4,0,progress);
      return add(rotate(point,angle),rollSole(left,angle).translation);
    };
    const [a,b,c] = [place(t-dt),place(t),place(t+dt)];
    assert.ok(Math.hypot(...a.map((value,i) => (c[i]-2*b[i]+value)/dt)) < .01);
  }
});

test('S05 steady 1/8 selects a reachable knee angle without moving the ankle', () => {
  const {joints} = legs.right;
  const target = [575.2953204160457,1257.3031118388433];
  const lift = 4.752317012567362;
  const result = constrainedLeg(joints,target,policy,lift);
  assert.equal(result.status,'ok');
  assert.ok(Math.abs(result.flex-9.191936182934631) < 1e-8);
  assert.deepEqual(result.ankle,target);
  assert.ok(Math.hypot(...result.hipOffset) <= 4+1e-8);
  assert.ok(result.lengthError < 1e-8);
});

test('constrained legs preserve neutral, independent branches and reject unreachable shortening', () => {
  for (const {joints} of Object.values(legs)) {
    const neutral = constrainedLeg(joints,joints.ankle.point,policy,0);
    assert.deepEqual(neutral.hip,joints.hip.point);
    assert.deepEqual(neutral.knee,joints.knee.point);
    assert.deepEqual(neutral.pelvis,joints.pelvis.point);
    const high = add(joints.ankle.point,[0,-9]);
    const strict = constrainedLeg(joints,high,policy,9);
    assert.equal(strict.reason,'required-flex-exceeds-limit');
    const deeper = constrainedLeg(joints,high,{...policy,maxFlexDegrees:41},9);
    assert.equal(deeper.status,'ok');
    assert.deepEqual(deeper.ankle,high);
    assert.ok(deeper.flex > 14 && deeper.lengthError < 1e-8);
  }
});
