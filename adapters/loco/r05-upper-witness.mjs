import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {planUpperBody} from '../../web/upper-motion.mjs';

const folder = process.argv[2];
const results = [];
for (const sideView of ['s04', 's05']) {
  for (const tier of ['low', 'high']) {
    const near = sideView === 's04' ? 'left' : 'right';
    const forward = sideView === 's04' ? -1 : 1;
    const chart = {stride: 16, lift: 9, near, forward};
    const {rows} = JSON.parse(readFileSync(join(folder, sideView + '-' + tier + '-pace.json')));
    const maximum = {arm: 0, torsoLift: 0, armBoundaryJump: 0};
    const supports = new Set(), modes = new Set();
    let countPaused = 0;
    let prior, paused, previous;
    for (const row of rows) {
      const {packet} = row;
      const serialized = JSON.stringify(packet);
      const pose = planUpperBody(packet, chart);
      assert.equal(JSON.stringify(packet), serialized);
      assert.equal(pose.arms.left, -pose.arms.right);
      const left = packet.feet.find(foot => foot.side === 'left');
      const right = packet.feet.find(foot => foot.side === 'right');
      const split = forward * (left.local[0] - right.local[0]);
      assert.ok(split * pose.arms.left <= 0 && split * pose.arms.right >= 0);
      const support = packet.feet.filter(foot => foot.contact === 'support');
      if (support.length === 1) supports.add(support[0].side);
      modes.add(row.mode);
      maximum.arm = Math.max(maximum.arm, Math.abs(pose.arms[near]));
      maximum.torsoLift = Math.max(maximum.torsoLift, pose.torsoLift);
      if (prior && prior.mode !== row.mode && packet.time - prior.packet.time < 1e-5) {
        maximum.armBoundaryJump = Math.max(maximum.armBoundaryJump, Math.abs(pose.arms[near] - previous.arms[near]));
      }
      if (packet.movement[2] === 'Paused') {
        paused ??= pose;
        assert.deepEqual(pose, paused);
        countPaused++;
      } else if (prior?.packet.movement[2] === 'Paused') assert.deepEqual(pose, paused);
      prior = row;
      previous = pose;
    }
    assert.ok(maximum.armBoundaryJump < 1e-5);
    assert.equal(prior.packet.movement[2], 'Idle');
    assert.ok([...Object.values(previous.arms), previous.shoulderDegrees, previous.headDegrees,
      previous.torsoLift, ...Object.values(previous.hem), previous.ornament].every(value => value === 0));
    assert.equal(supports.size, 2);
    assert.ok(modes.has('start') && modes.has('steady') && modes.has('brake'));
    assert.ok(countPaused > 1);
    results.push({sideView, near, tier, samples: rows.length, pausedSamples: countPaused, supportSides: [...supports], maximum});
  }
}
console.log(JSON.stringify(results, null, 2));
