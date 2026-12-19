import test from 'node:test';
import assert from 'node:assert/strict';
import {boundMouth,mouth} from '../web/actors/mouth.mjs';

function chart(w,h){
 const plane=values=>Buffer.from(Array.from({length:w*h},()=>values).flat()).toString('base64');
 const line=n=>Array(w).fill(n);
 const lips={left:0,right:w-1,top:line(1),bottom:line(1),rgb:Array(3*w*h).fill(255)};
 const ink=plane([24,60,90,255]);
 const key={left:0,right:w-1,top:line(1),bottom:line(h-2),full:ink,noWarm:ink,
   spill:ink,noCorners:ink,mask:plane([255])};
 const skin=plane([180,180,180,255]);
 return {box:[2,3,2+w,3+h],skin,base:skin,round:key,wide:key,calm:lips,smiling:lips};
}

test('pixel-centre sampling uses the chart stride, including the final column',()=>{
 for(const [w,h] of [[80,40],[37,15],[12,32]]){
   const art=chart(w,h),rig=mouth(art,[w+2,h+3]);
   assert.deepEqual([...rig.evaluate(0,0).pixels],[...Buffer.from(art.base,'base64')]);
   const {pixels,area}=rig.evaluate(1,.5);
   assert.equal(pixels.length,4*w*h);
   assert.equal(area,w*(h-1));
   const edge=4*(w*2-1);
   assert.deepEqual([...pixels.slice(edge,edge+4)],[24,60,90,255]);
   assert.equal(rig.edit.length,w*h);
 }
});
test('independent row and column gradients preserve registration',()=>{
 const w=13,h=19,art=chart(w,h);
 const rgba=Buffer.from(art.round.full,'base64');
 for(let i=0;i<w*h;i++){rgba[4*i]=i%w;rgba[4*i+1]=Math.floor(i/w)}
 art.round.full=rgba.toString('base64');
 const rig=mouth(art);
 for(const mode of ['full','spill','noWarm','noCorners','hideInside','leak']){
   const {pixels,area}=rig.evaluate(1,.5,mode);
   assert(Number.isFinite(area));
   const k=4*(w*11+7);
   if(mode==='full')assert.deepEqual([...pixels.slice(k,k+4)],[7,11,90,255]);
 }
});
test('only an unbound mouth is optional, invalid charts fail before drawing',()=>{
 assert.equal(boundMouth({},[15,18]),null);
 assert.throws(()=>boundMouth({speech:'mouth'},[15,18]));
 for(const corrupt of [a=>a.box.pop(),a=>a.box[0]=-1,a=>a.box[2]++,a=>a.box[3]=4,
     a=>a.wide.left=12,a=>a.smiling.right=13,a=>a.calm.top.pop(),a=>a.round.top[1]=14,
     a=>a.round.bottom[0]=0,a=>a.calm.rgb.pop(),a=>a.smiling.rgb[4]=Infinity,
     a=>a.round.mask=a.skin,a=>delete a.wide.full,a=>a.base='AA==',a=>a.skin='']){
   const art=chart(13,14);
   corrupt(art);
   assert.throws(()=>boundMouth({speech:'mouth',art},[15,17]));
 }
 const rig=mouth(chart(8,10));
 assert.throws(()=>rig.evaluate(1.2,0));
 assert.throws(()=>rig.evaluate(0,NaN));
 assert.throws(()=>rig.evaluate(0,0,'unknown'));
});
