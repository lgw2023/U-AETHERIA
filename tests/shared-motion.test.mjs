import test from 'node:test';
import assert from 'node:assert/strict';
import {idle,duration,targets} from '../web/shared-motion.mjs';

const a = {
  head:{parameter:'turn',direction:1,limits:[-2,4],checked:[0,1]},
  gaze:{parameter:'eye',direction:-1,limits:[-2,1],checked:[-2,1]},
  breath:{parameter:'chest',direction:1,limits:[-1,1],checked:[0,0]}
};
const b = {head:{parameter:'tilt',direction:1,limits:[-1,1],checked:[-1,1]}};
test('one command adapts to each rig without sharing local state',()=>{
  const input = {head:.5,gaze:.75,breath:.2,blink:1};
  assert.deepEqual({...targets(a,input)},{turn:1,eye:-1.5});
  assert.deepEqual({...targets(b,input)},{tilt:.5});
  assert.deepEqual({...targets({},input,{research:true})},{});
  assert.deepEqual({...targets(a,input,{research:true})},{turn:2,eye:-1.5,chest:.2});
  assert.deepEqual({...targets(a,{head:-1})},{});
  assert.deepEqual({...targets(a,{head:-1},{research:true})},{turn:-2});
  assert.deepEqual({...targets(a,input)},{turn:1,eye:-1.5});
});
test('idle stays bounded, loops through neutral and is independent of frame rate',()=>{
  for(let i=0;i<=480;i++){
    const v=idle(i/60);
    for(const [name,x] of Object.entries(v)) assert(x>=(name==='blink'?0:-1)&&x<=1);
    if(!(i%2)) assert.deepEqual(v,idle((i/2)/30));
  }
  assert.equal(idle(2.89).blink,1);
  assert.deepEqual(idle(0),idle(duration));
  assert.deepEqual({...targets(a,idle(0),{research:true})},{});
});
test('malformed or unknown controls cannot silently drive the model',()=>{
  for(const v of [NaN,Infinity,-1,undefined]) assert.throws(()=>idle(v));
  for(const input of [{jaw:.4},{blink:-.1},{head:1.01},{head:NaN},{gaze:true}])
    assert.throws(()=>targets({},input));
  assert.throws(()=>targets(a,{head:1},{research:1}));
});
