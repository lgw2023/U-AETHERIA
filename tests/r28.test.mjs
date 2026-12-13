import test from 'node:test';
import assert from 'node:assert/strict';
import {Speech,envelope} from '../adapters/webgl2/speech.mjs';

test('failed start disconnects without stopping an unstarted source',async()=>{
    for(const started of [false,true]){
        let stops=0,detached=0;
        const s=Object.create(Speech.prototype);
        const node={stop(){stops++;},disconnect(){detached++;},buffer:{},onended(){}};
        s.active={started,node,abort:new AbortController()};
        s.closed=0;
        s.ctx={close:async()=>{}};
        s.release();s.release();
        await s.closing;
        assert.equal(stops,Number(started));
        assert.equal(detached,1);
        assert.equal(s.closed,1);
        assert.equal(node.buffer,null);
        assert.equal(node.onended,null);
        assert.equal(s.active,null);
    }
});

test('RMS returns to a closed key in an interior pause',()=>{
    const x=new Float32Array(24000).fill(.14);
    x.fill(0,8000,16000);
    const a=envelope({getChannelData:()=>x,sampleRate:24000});
    assert.equal(a.length,100);
    assert.ok(a[20]>.5&&a[80]>.5);
    assert.equal(a[50],0);
});
