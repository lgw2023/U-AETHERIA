import test from 'node:test';
import assert from 'node:assert/strict';
import {packAlpha,Idle} from '../web/desktop.mjs';

test('ink threshold includes equality, crosses bytes and excludes clear pixels',()=>{
 const pixels=new Uint8Array(9*4).fill(255);
 for(const [i,a] of [0,127,128,1,0,255,128,0,200].entries())pixels[4*i+3]=a;
 assert.deepEqual([...packAlpha(pixels,128)],[100,1]);
 assert.deepEqual([...packAlpha(pixels,255)],[32,0]);
});

test('idle defers to manual input, respects busy, capability and off switch',()=>{
 const idle=new Idle(0);
 const next=(time,busy=false)=>idle.poll(time,busy,'front',680,false)?.kind;
 assert(!next(11999));
 assert(!next(12001,true));
 assert.equal(next(12002),'look');
 idle.defer(13000);
 assert(!next(24000));
 assert.equal(next(25000),'center');
 assert.equal(next(35000),'front');
 idle.enabled=false;
 assert(!next(60000));
 idle.enabled=true;
 assert.deepEqual(idle.poll(61000,false,'front',680,true),{kind:'walk',sign:-1});
});
