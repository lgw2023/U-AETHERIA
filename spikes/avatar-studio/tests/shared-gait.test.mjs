import test from 'node:test';
import assert from 'node:assert/strict';
import {Gait} from '../web/shared-gait.mjs';

const profile = {
  facing: 'front', soles: {left: [23, -2], right: [-23, 2]},
  step: [16, 9], ticks: [10, 9, 12], lift: 14, powerDistance: 21,
  spread: 3, sway: 4, bob: 3,
};
const down = foot => foot.contact === 'support';
const tick = (walker, n) => {
  for (let i = 0; i < n; i++) walker.step();
  return walker.pose;
};

test('a short diagonal step plants both calibrated soles at the exact target', () => {
  const gait = new Gait(profile);
  assert.equal(gait.go([5.2, -3], 1), true);
  const mid = tick(gait, 5);
  assert.deepEqual(mid.feet.map(down), [false, true]);
  assert.deepEqual(mid.feet[1].world, [-23, 2]);
  assert.ok(mid.feet[0].lift > 0);
  const end = tick(gait, 17);
  assert.equal(end.movement, 'idle');
  assert.deepEqual(end.rootOffset, [5.2, -3]);
  assert.deepEqual(end.feet.map(f => f.world), [[28.2, -5], [-17.8, -1]]);
  assert.ok(end.feet.every(down));
});

test('reverse waits for landing, brakes, then follows only the last command during closure', () => {
  const gait = new Gait(profile);
  gait.go([160, 0], 1);
  const before = tick(gait, 13);
  gait.go([-80, 2], 2);
  assert.deepEqual(gait.pose.feet, before.feet);
  assert.equal(tick(gait, 6).movement, 'brake');
  assert.ok(gait.pose.feet.every(down));
  tick(gait, 7);
  gait.go([40, -5], 3);
  assert.equal(gait.go([0, 0], 2), false);
  assert.equal(gait.go([-1, 2], 3), false);
  assert.deepEqual(tick(gait, 5).rootOffset, [32, 0]);
  assert.deepEqual(tick(gait, 40).rootOffset, [40, -5]);
  assert.equal(gait.active, false);
});

test('invalid bindings and commands never translate a model', () => {
  for (const bad of [null, {}, {...profile, soles: {left: [0, 0]}},
    {...profile, step: [0, 1]}, {...profile, ticks: [2, 0, 5]},
    {...profile, soles: {left: [1, 1], right: [1, 1]}}]) {
    const gait = new Gait(bad, [7, 3]);
    assert.equal(gait.go([80, 2], 4), false);
    assert.equal(tick(gait, 25).movement, 'unbound');
    assert.deepEqual(gait.pose.rootOffset, [7, 3]);
    assert.deepEqual(gait.pose.feet, []);
  }
  const gait = new Gait(profile);
  for (const point of [[NaN, 0], [1], null, [0, Infinity], [2, 3, 4]]) {
    assert.equal(gait.go(point, 5), false);
  }
  assert.equal(gait.active, false);
});

test('stop retires future strides but preserves the airborne foot trajectory', () => {
  const gait = new Gait(profile);
  gait.go([160, 0], 1);
  const before = tick(gait, 4);
  assert.equal(gait.stop(2), true);
  assert.deepEqual(gait.pose.feet, before.feet);
  assert.equal(gait.stop(2), false);
  assert.deepEqual(tick(gait, 18).rootOffset, [16, 0]);
  assert.equal(gait.active, false);
  gait.go([80, 3], 3);
  gait.stop(4);
  assert.deepEqual(tick(gait, 50).rootOffset, [16, 0]);
});

test('repeated redirects preserve world support and joint-local reconstruction', () => {
  let seed = 12;
  const random = () => (seed = seed * 16807 % 2147483647) / 2147483647;
  for (let trial = 0; trial < 80; trial++) {
    const gait = new Gait(profile);
    let prev = gait.pose;
    for (let id = 1; id <= 8; id++) {
      const point = [random() * 380 - 190, random() * 140 - 70];
      gait.go(point, id);
      const budget = id === 8 ? 500 : Math.floor(random() * 32);
      for (let frame = 0; frame < budget && gait.active; frame++) {
        gait.step();
        const pose = gait.pose;
        assert.ok(pose.feet.some(down));
        pose.feet.forEach((foot, i) => {
          const old = prev.feet[i];
          if (down(old) && down(foot)) assert.deepEqual(foot.world, old.world);
          foot.local.forEach((v, j) => assert.ok(Math.abs(v + pose.rootOffset[j] +
            profile.soles[foot.side][j] - foot.world[j]) < 1e-8));
        });
        prev = pose;
      }
      if (id === 8) assert.deepEqual(prev.rootOffset, point);
    }
  }
});

test('stop on a double support boundary does not commit an extra step', () => {
  const gait = new Gait(profile);
  gait.go([160, 0], 1);
  tick(gait, 10);
  assert.equal(gait.stop(2), true);
  assert.deepEqual(tick(gait, 12).rootOffset, [16, 0]);
  assert.equal(gait.active, false);
});
