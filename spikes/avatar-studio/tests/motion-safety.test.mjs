import test from 'node:test';
import assert from 'node:assert/strict';
import {MotionSafety,coverageProbe,register} from '../web/motion-safety.mjs';
import {mixedTrack} from '../web/mixed-track.mjs';

const geometry={vertices:[[0,0],[8,0],[0,8],[8,8]],grid:[2,2],triangles:[[0,1,2],[1,3,2]]};
const model={geometry:{parts:['chest','coat','boot'].map(id=>({id,geometry}))},recipe:{canvas:{size:[8,8]}}};
const profile={seams:[{a:'chest',b:'coat',at:[4,3]}],soles:[{part:'boot',at:[5,8]}],
 covers:[{parts:['coat'],at:[3,2],radius:1}],jump:2};
const frame=()=>({parts:model.geometry.parts.map(({id})=>({id,opacity:1,vertices:structuredClone(geometry.vertices)}))});
const gpu=()=>new Uint8Array(8*8*4).fill(255);
const move=(p,x)=>p.vertices.forEach(v=>v[0]+=x);
test('five faults identify the earliest affected frame, category and part',()=>{
 const audit=new MotionSafety(model,profile);
 for(let i=0;i<12;i++){
   const f=frame(),rgba=gpu();
   if(i===2)f.parts[1].vertices[3]=[1,1];
   if(i===4||i===11)move(f.parts[1],2);
   if(i===6)rgba[4*(5*8+3)+3]=0;
   if(i===8)move(f.parts[2],3);
   if(i===10)move(f.parts[0],1);
   const result=audit.inspect(f,{index:i,expected:i===10?frame():null,readCover:()=>rgba});
   if(i===2)assert(!('cover' in result.metrics));
 }
 assert.deepEqual(Object.values(audit.first).map(r=>[r.kind,r.index,r.parts[0]]),
   [['mesh',2,'coat'],['seam',4,'chest'],['cover',6,'coat'],['sole',8,'boot'],['recovery',10,'chest']]);
 assert.equal(audit.first.mesh.triangle,1);
 assert(audit.first.mesh.areaRatio<0);
 assert.deepEqual(audit.first.cover.at,[3,2]);
});
test('a support point stays anchored in world space, swing and landing rebase it',()=>{
 const a=new MotionSafety(model,{soles:profile.soles});
 for(let i=0;i<5;i++){
   const f=frame();
   if(i===1)move(f.parts[2],-1);
   const r=a.inspect(f,{index:i,root:[i,0],contacts:{boot:i===2?'swing':'support'}});
   assert.equal(r.findings.length,Number(i===4));
 }
 assert.throws(()=>a.inspect(frame(),{index:5,contacts:{}}));
});
test('barycentric pins follow deformation, invalid registrations fail closed',()=>{
 const pin=register(geometry,[2,2]);
 const f=frame();f.parts[0].vertices[1][1]+=2;
 assert.deepEqual(pin(f.parts[0].vertices),[2,2.5]);
 assert.throws(()=>register(geometry,[9,9]));
 assert.throws(()=>new MotionSafety(model,{soles:[{part:'missing',at:[0,0]}]}));
 assert.throws(()=>new MotionSafety(model,{jump:NaN}));
 assert.throws(()=>coverageProbe(8,8,[2,2],1)(gpu().fill(0)));
});
test('an unregistered model reports no fictitious soles, seams or coverage',()=>{
 const a=new MotionSafety(model);
 assert.deepEqual(a.inspect(frame(),{index:0}).metrics,{mesh:0});
 assert.throws(()=>a.inspect(frame(),{index:2}));
});
test('coincident seams require shared coverage; temporal checks preserve immutable history',()=>{
 const a=new MotionSafety({...model,sharedCoverage:true},{jump:2});
 const f=frame();a.inspect(f,{index:0});
 move(f.parts[1],3);
 const r=a.inspect(f,{index:1,recovering:true});
 assert.equal(r.metrics.seam,3);
 assert.equal(a.first.recovery.reason,'jump');
 f.parts[2].opacity=0;
 assert(a.inspect(f,{index:2,interrupt:true}).findings.some(r=>r.reason==='opacity'));
});
test('interrupted blends replace old deadlines and recover to the current moving base',()=>{
 const bindings={head:{parameter:'turn',limits:[-1,1],checked:[0,1],direction:1}};
 const rows=mixedTrack(bindings);
 assert.equal(rows.length,241);
 assert.deepEqual(rows.filter(r=>r.expected).map(r=>r.index),[104,201]);
 for(const r of rows){
   if(r.interrupt)assert.deepEqual(r.values,rows[r.index-1].values);
   if(r.expected)assert.deepEqual(r.values,r.expected);
 }
 assert(mixedTrack({}).every(r=>!Object.keys(r.values).length));
});
test('isolated cover loss is attributed even if the composite stays opaque',()=>{
 const a=new MotionSafety(model,profile);
 const solid=gpu(),hole=gpu();
 hole[4*(5*8+3)+3]=0;
 a.inspect(frame(),{index:0,readCover:()=>solid,identify:true});
 const r=a.inspect(frame(),{index:1,readCover:ids=>ids?hole:solid,identify:true});
 assert.equal(r.findings[0].through,0);
 assert.deepEqual(r.findings[0].points,[{x:3,y:2,owner:'coat',compositeAlpha:255}]);
 const s=a.inspect(frame(),{index:2,readCover:()=>hole,identify:true});
 assert.equal(s.findings[0].through,1);
});
test('each implicated seam layer keeps its own first point across repeats',()=>{
 const a=new MotionSafety(model,{seams:profile.seams});
 a.inspect(frame(),{index:0});
 for(let i=1;i<=2;i++){
   const f=frame();move(f.parts[1],i);
   a.inspect(f,{index:i});
 }
 assert.deepEqual([...a.byPart.values()].map(({id,index,at})=>[id,index,at]),
   [['chest',1,[4,3]],['coat',1,[5,3]]]);
});
