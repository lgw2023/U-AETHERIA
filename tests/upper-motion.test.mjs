import assert from 'node:assert/strict';
import test from 'node:test';
import {planUpperBody} from '../web/upper-motion.mjs';

const chart = {forward: 1, stride: 16, lift: 9, near: 'right'};
const packet = (l, r, height = 0, side = 'left') => ({
  rootOffset: [44, 0],
  feet: [
    {side: 'left', contact: side === 'left' && height ? 'swing' : 'support', local: [l, side === 'left' ? -height : 0]},
    {side: 'right', contact: side === 'right' && height ? 'swing' : 'support', local: [r, side === 'right' ? -height : 0]},
  ],
});

test('anatomical arm opposition and independent view projection', () => {
  const input = packet(5, -3, 8);
  const before = structuredClone(input);
  const right = planUpperBody(input, chart);
  const left = planUpperBody(packet(-5, 3, 8), {...chart, forward: -1, near: 'left'});
  assert.deepEqual(input, before);
  assert.deepEqual(left.arms, right.arms);
  assert.equal(left.shoulderDegrees, -right.shoulderDegrees);
  assert.ok(right.arms.left < 0 && right.arms.right > 0 && right.torsoLift > 0);
  assert.ok(right.shoulderDegrees * right.headDegrees < 0);
});

test('support change is continuous, held targets preserve pause, stop is neutral', () => {
  const air = planUpperBody(packet(4, -4, 1e-7), chart);
  const contact = planUpperBody(packet(4, -4), chart);
  assert.deepEqual(air.arms, contact.arms);
  assert.ok(Math.abs(air.torsoLift - contact.torsoLift) < 1e-12);
  const moving = packet(2, -4, 3);
  assert.deepEqual(planUpperBody(moving, chart), planUpperBody({...moving, movement: ['Paused']}, chart));
  assert.ok(Object.values(planUpperBody(packet(0, 0), chart)).flatMap(value =>
    typeof value === 'number' ? [value] : Object.values(value)).every(value => value === 0));
});
