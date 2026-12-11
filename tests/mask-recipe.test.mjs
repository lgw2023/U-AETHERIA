import assert from 'node:assert/strict';
import test from 'node:test';
import {MaskEvaluator, alpha8} from '../web/mask-recipe.mjs';
import {LiveMask} from '../web/live-mask.mjs';

const recipe = {
  version: 1, inputs: {arm: 8}, curves: {shoulder: [[10, 0], [12, 1]]},
  layers: {
    donor: {box: [20, 10, 28, 13]}, original: {box: [21, 10, 28, 13]},
    moving: {box: [20, 10, 22, 13], input: 'arm', curve: 'shoulder'},
  },
  rules: [
    {kind: 'reveal', target: 'donor', alpha: ['alpha8', ['clamp', ['state', 'arm', 0], 0, 1]]},
    {kind: 'seam', target: 'original', donor: 'donor', edgeAlpha: 128, edgeWidth: 2,
      donorFloor: 152, minSolid: 6, strength: .5, protectRows: [[11, 11]]},
    {kind: 'reveal', target: 'moving', alpha: ['alpha8', ['*', ['interval', ['x'], 20, 22],
      ['curve', 'shoulder', ['y']]]]},
  ],
};
const alpha = new Map([['donor', new Uint8Array(24).fill(255)], ['original', new Uint8Array(21).fill(255)]]);

test('registered donor uses target overlap, minimum row width and protected rows', () => {
  const sources = new Map(alpha);
  const fragment = alpha.get('original').slice();
  fragment.fill(0, 14, 16);
  sources.set('original', fragment);
  const masks = new MaskEvaluator(recipe, sources).evaluate({arm: [1, 0]});
  assert.deepEqual([...masks.get('original').bytes],
    [128, 191, 255, 255, 255, 255, 255, ...new Array(14).fill(255)]);
  const moving = masks.get('moving');
  assert.deepEqual(moving.box, [18, 8, 25, 15]);
  const value = (x, y) => moving.bytes[(y - 8) * 7 + x - 18];
  assert.equal(value(19, 12), 0);
  assert.equal(value(20, 11), 128);
  assert.equal(value(22, 12), 255);
  assert.equal(value(23, 12), 0);
});

test('Alpha8 uses nearest even and the vocabulary rejects unbounded or unknown nodes', () => {
  assert.equal(alpha8(2.5 / 255), 2);
  assert.equal(alpha8(3.5 / 255), 4);
  assert.equal(alpha8(-1), 0);
  assert.equal(alpha8(1.5), 255);
  const bad = structuredClone(recipe);
  bad.rules[0].alpha = ['eval', '2+2'];
  assert.throws(() => new MaskEvaluator(bad, alpha), /operation/);
  bad.rules[0].alpha = ['state', 'prototype', 0];
  assert.throws(() => new MaskEvaluator(bad, alpha), /state reference/);
  assert.throws(() => new MaskEvaluator(recipe, alpha).evaluate({arm: [9, 0]}), /motion/);
  assert.throws(() => new MaskEvaluator(recipe, alpha).evaluate({arm: [0, -8]}), /Folded/);
});

test('atlas uploads only changed rectangles and can reuse a paused frame', () => {
  const live = new LiveMask(recipe, alpha);
  const frame = () => ({parts: recipe.rules.map(({target: id}) => ({id, opacity: 1}))});
  const first = frame();
  const active = live.apply(first, {arm: [1, 0]});
  assert.ok(active.updates.length);
  assert.ok(active.updates.reduce((sum, item) => sum + item.data.length, 0) < live.size[0] * live.size[1]);
  const paused = frame();
  assert.deepEqual(live.apply(paused, {arm: [1, 0]}).updates, []);
  assert.deepEqual(first, paused);
  const neutral = frame();
  live.apply(neutral, {arm: [0, 0]});
  assert.equal(neutral.parts[0].opacity, 0);
  assert.equal(live.apply(frame(), {arm: [1, 0]}).reused, false);
});
