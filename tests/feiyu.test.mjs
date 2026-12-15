import test from 'node:test';
import assert from 'node:assert/strict';
import {at, period} from '../adapters/feiyu/motion.mjs';

test('Feiyu motion has a smooth loop and stays within its parameter ranges', () => {
  assert.deepEqual(at(0), at(period));
  const h = 1e-5;
  for (const [name, value] of Object.entries(at(0))) {
    const forward = (at(h)[name] - value) / h;
    const backward = (value - at(period-h)[name]) / h;
    assert(Math.abs(forward - backward) < .001);
    const samples = Array.from({length: 481}, (_, i) => at(i*period/480)[name]);
    assert(samples.every(v => Math.abs(v) <= 1));
    assert(Math.max(...samples) > .2 && Math.min(...samples) < -.2);
  }
  for (const time of [-1, Infinity, NaN]) assert.throws(() => at(time));
});
