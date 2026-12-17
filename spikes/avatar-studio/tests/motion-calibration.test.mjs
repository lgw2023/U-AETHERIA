import test from 'node:test';
import assert from 'node:assert/strict';
import {boundaryTrack,calibrate,constrain,directions,mapTrack} from '../web/motion-calibration.mjs';
import {mixedTrack} from '../web/mixed-track.mjs';
const head={parameter:'x',checked:[-.4,1],limits:[-2,1],direction:-1};
const gaze={...head,parameter:'y'};
const fault=bad=>bad?[{kind:'cover'}]:[];

test('sample beyond an interior hole, constrain only its direction and preserve small motions',async()=>{
 const {axes,samples,state}=await calibrate({head},false,({x})=>fault(x>=.4&&x<=.5));
 assert.equal(state,'sampled');
 assert(samples.some(s=>s.values.x===1&&!s.findings.length));
 assert.equal(axes[0].cap,.4);
 assert.equal(axes[1].cap,.395);
 assert.equal(constrain({x:-.4},axes).x,-.4);
 let prev=0;
 for(let n=1;n<=1000;n++){
   const {x}=constrain({x:n/1000},axes);
   assert(x>prev&&x<=n/1000&&x<=.395);prev=x;
 }
 assert.throws(()=>constrain({x:-.5},axes));
});
test('combination-only risk shrinks the participating side and checks interior samples',async()=>{
 const fit=await calibrate({head,gaze},false,({x,y})=>fault(x>.8&&y===.5));
 assert.equal(fit.state,'sampled');
 assert(fit.attempts.length>1);
 assert.equal(fit.axes.filter(a=>a.cap<a.extent).length,1);
 assert(fit.axes.filter(a=>a.sign<0).every(a=>a.cap===.4));
 assert(fit.axes[1].cap<=.8||fit.axes[3].cap<1);
});
test('no silent neutral fallback or permission escalation',async()=>{
 const off={...head,checked:[0,0]};
 assert.equal((await calibrate({head:off},false,()=>assert.fail())).state,'neutral');
 assert.equal(directions({head:off},true)[0].extent,2);
 assert.throws(()=>directions({head,gaze:head},false));
 assert.throws(()=>directions({head:{...head,checked:[-3,0]}},false));
 assert.equal((await calibrate({head},false,()=>fault(true))).state,'invalid-neutral');
 assert.equal((await calibrate({head},false,({x})=>fault(x>0))).state,'no-positive-range');
 assert.equal((await calibrate({head,gaze},false,({x,y})=>fault(x&&y))).state,'unresolved');
});
test('held-out corners and interruptions keep binding direction, release and timing',async()=>{
 const b={head,gaze,blink:{...head,parameter:'disabled'}};
 const {axes}=await calibrate(b,false,({x})=>fault(x>.7));
 const corners=boundaryTrack(b,false);
 assert.equal(corners[15].values.x,1);
 assert.equal(corners[45].values.x,-.4);
 const alt=mixedTrack(b,false,true);
 assert.deepEqual(alt.filter(r=>r.expected).map(r=>r.index),[85,227]);
 for(const track of [corners,alt,mixedTrack(b)]){
   const before=JSON.stringify(track),mapped=mapTrack(track,axes);
   assert.equal(before,JSON.stringify(track));
   assert.equal(mapped.length,241);
   for(const r of mapped){
     assert(!('disabled' in r.values));
     if(r.interrupt)assert.deepEqual(r.values,mapped[r.index-1].values);
     if(r.expected)assert.deepEqual(r.values,r.expected);
   }
   assert.deepEqual(mapped[0].values,{});
   assert.deepEqual(mapped.at(-1).values,{});
 }
});
