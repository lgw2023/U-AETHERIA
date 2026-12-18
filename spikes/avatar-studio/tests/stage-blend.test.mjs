import test from 'node:test';
import assert from 'node:assert/strict';
import {Overlay,clearance,mixPose,constrain} from '../web/actors/blend.mjs';
test('overlapping requests and release are continuous and finite',()=>{
 const o=new Overlay();o.greet();o.look(1);
 let last=o.pose;
 for(let i=0;i<180;i++){
   if(i===22)o.look(-1);
   if(i===68)o.greet();
   if(i===96)o.release();
   o.step();
   const p=o.pose;
   assert(Math.abs(p.focus-last.focus)<.181&&Math.abs(p.raise-last.raise)<.1);
   assert(Math.abs(p.wave-last.wave)<.45);last=p;
 }
 assert(!o.running);assert.deepEqual(o.pose,{focus:0,raise:0,wave:0});
});
test('a saturated touch uses all available weight, a missing capability stays neutral',()=>{
 const a={roll:.4,gaze:0,arm:.9};
 assert.deepEqual(mixPose(a,{focus:-1,raise:1,wave:1},{roll:[.4,.25]}),{...a,raise:0,wave:0});
 for(const x of [-1,1,NaN,Infinity]){
  const p=mixPose({...a,roll:.3},{focus:x,raise:x,wave:x},{roll:[.4,.35],raise:1,wave:1});
  assert(Math.abs(p.roll)<=.4&&p.arm===.9&&p.raise>=0&&p.raise<=1&&Number.isFinite(p.wave));
 }
});
test('local footprint bound, invalid binding and closed guard',()=>{
 const tri=[[0,0],[0,3],[4,0]],tx=[1,0,3,0,1,6];
 assert.equal(clearance(tri,tx,[1,0,1]),2);
 assert.equal(clearance(tri,tx,[0,0,1]),-Infinity);
 assert.equal(constrain(1,()=>clearance([],tx,[1,0,1])),0);
 assert.equal(constrain(1,()=>NaN),0);
 assert.equal(constrain(.7,()=>1),.7);
 assert.equal(constrain(1,a=>.5-a),.5);
});

import {signals,bind} from '../web/actors/shared-response.mjs';

test('a turn and unregistered feedback leave the pose at rest',()=>{
 const input=signals({turn:true},{},{gaze:1});
 assert.deepEqual(input,{swing:0,drive:0,balance:0,look:0,tilt:0,react:0});
 assert.deepEqual(bind({look:1},{}),{arm:0,chest:0,head:0,roll:0,gaze:0,smile:0});
});

test('feedback clamps to the limits of the current view',()=>{
 const input=signals({movement:'idle'},{},{gaze:-2,breath:.5});
 const pose=bind(input,{gaze:[.4,['look',1]],smile:[1,['react',.8]],head:[1,['invalid',1]]});
 assert.equal(pose.gaze,-.4);
 assert.equal(pose.head,0);
 assert.equal(pose.smile,.4);
});
