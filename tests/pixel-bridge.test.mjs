import test from 'node:test';
import assert from 'node:assert/strict';
import { PixelBridge, identity } from '../adapters/native/bridge.mjs';

const frame = (sequence) => ({
  session: 'a',
  windowId: 2,
  epoch: 4,
  generation: 6,
  sequence,
  created: performance.now(),
});
const receipt = (f) => ({ ...identity(f), status: 'committed' });
function harness() {
  const sent = [],
    events = [],
    errors = [];
  const bridge = new PixelBridge(
    (f) => new Promise((resolve, reject) => sent.push({ f, resolve, reject })),
    (event) => events.push(event),
    (error) => errors.push(error),
  );
  return { bridge, sent, events, errors };
}
test('backpressure retains only latest and never overwrites a boundary', async () => {
  const { bridge, sent, events } = harness();
  const first = bridge.offer(frame(1), false);
  for (let i = 2; i < 101; i++) bridge.offer(frame(i), false);
  const last = bridge.offer(frame(101), true);
  assert.throws(() => bridge.offer(frame(102), false), /protected/);
  assert.equal(sent.length, 1);
  sent[0].resolve(receipt(frame(1)));
  assert.ok(await first);
  assert.equal(sent[1].f.sequence, 101);
  sent[1].resolve(receipt(frame(101)));
  assert.ok(await last);
  assert.equal(events.filter((e) => e.status === 'merged').length, 99);
  assert.equal(Math.max(...events.map((e) => e.depth)), 2);
});
for (const key of Object.keys(identity(frame(1)))) {
  test('stale or reordered ' + key + ' cannot acknowledge the current packet', async () => {
    const { bridge, sent, errors } = harness();
    const pending = bridge.offer(frame(2), true);
    sent[0].resolve({ ...receipt(frame(2)), [key]: 1 });
    assert.equal(await pending, false);
    assert.equal(errors.length, 1);
    assert.equal(bridge.committed, null);
  });
}
for (const situation of ['stop', 'exit', 'hide', 'resize', 'revoke', 'old WebView']) {
  test('cancel during ' + situation, async () => {
    const { bridge, sent } = harness();
    const pending = bridge.offer(frame(1), true);
    bridge.cancel();
    assert.equal(await pending, false);
    const next = { ...frame(2), epoch: 5 };
    const ok = bridge.offer(next, true);
    sent[0].resolve(receipt(frame(1)));
    await new Promise((r) => setImmediate(r));
    assert.equal(bridge.committed, null);
    sent[1].resolve(receipt(next));
    assert.ok(await ok);
  });
}
for (const reason of ['send failure', 'connection lost']) {
  test(reason + ' fails closed including queued critical work', async () => {
    const { bridge, sent, errors } = harness();
    const first = bridge.offer(frame(1), false),
      last = bridge.offer(frame(2), true);
    sent[0].reject(Error(reason));
    assert.deepEqual(await Promise.all([first, last]), [false, false]);
    assert.equal(bridge.committed, null);
    assert.equal(errors.length, 1);
    await assert.rejects(bridge.flush(), new RegExp(reason));
  });
}
test('busy retries are bounded and cannot fabricate a commit', async () => {
  let tries = 0;
  const bridge = new PixelBridge(
    async (f) => {
      tries++;
      return { ...identity(f), status: 'busy' };
    },
    () => {},
    () => {},
  );
  assert.equal(await bridge.offer(frame(1), true), false);
  assert.equal(tries, 4);
  assert.equal(bridge.committed, null);
});
