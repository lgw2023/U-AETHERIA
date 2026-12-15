// A native clock bound can expire slightly before WebKit observes its own timer.
import assert from 'node:assert/strict';
import {PixelBridge, identity} from './bridge.mjs';

const faults = [];
const bridge = new PixelBridge(async frame => ({
  ...identity(frame), status:frame.sequence===1?'expired':'committed',
}), () => {}, e=>faults.push(e));
const frame = {session:'offline', windowId:1, epoch:0, generation:1, sequence:1,
  deadline:1, until:performance.now()+100, created:performance.now()};
assert.equal(await bridge.offer(frame,true),false);
assert.equal(frame.expired,true);
assert.equal(bridge.committed,null);
assert.equal(await bridge.offer({...frame,generation:2,sequence:2},true),true);
assert.deepEqual(bridge.committed,[2,2]);
assert.deepEqual(faults,[]);
await bridge.flush();
