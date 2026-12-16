import test from 'node:test';
import assert from 'node:assert/strict';
import {Attention,pick} from '../web/attention.mjs';
import {idle} from '../web/shared-motion.mjs';

test('redirect from the displayed pose, release into the current idle, never replay old intent',()=>{
  const a=new Attention();
  a.point(.9,false,idle(0));
  const mid=a.advance(.14,idle(.14));
  assert(mid.gaze>.75 && mid.head<.25);
  a.point(-.8,true,mid);
  assert.deepEqual(a.advance(0,idle(.14)),mid);
  const hit=a.advance(.1,idle(.24));
  assert(hit.blink>.95 && hit.gaze<0);
  assert(a.advance(.4,idle(.64)).head<0);
  assert.deepEqual(a.advance(2,idle(2.64)),idle(2.64));
  assert.equal(a.active,false);
});

test('letterbox is empty, WebGL alpha uses bottom origin, right and left stay distinct',()=>{
  const rect={left:7,top:20,width:300,height:100},pixels=new Uint8Array(4*4*4);
  pixels[4*(3*4+3)+3]=128;
  assert.deepEqual(pick(rect,4,4,197,21,pixels),{x:.8,y:.01,touch:true});
  assert.equal(pick(rect,4,4,197,119,pixels).touch,false);
  assert.equal(pick(rect,4,4,8,21,pixels).x,-1);
  assert.equal(pick(rect,4,4,8,21,pixels).touch,false);
  assert.equal(pick({...rect,height:600},4,4,157,21,pixels).touch,false);
});

test('central touch gives a brief tilt even without blink or breath bindings',()=>{
  const a=new Attention();
  a.point(0,true,idle(0));
  const pose=a.advance(.3,idle(0));
  assert(pose.head>.4 && pose.head<1);
  assert.equal(pose.gaze,0);
  assert.equal(a.advance(.8,idle(0)).head,0);
  for(const x of [-2,2,NaN])assert.throws(()=>a.point(x,true,idle(0)));
  assert.throws(()=>a.advance(-1,idle(0)));
});
