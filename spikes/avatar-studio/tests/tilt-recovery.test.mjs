import test from 'node:test';
import assert from 'node:assert/strict';
import {mixedTrack} from '../web/mixed-track.mjs';
import {smoothTilt,recoverTrack,tiltPlan,tiltEvaluator,vertexMotion,acceptTilt} from '../web/tilt-recovery.mjs';

const axes=[{control:'head',parameter:'lean',sign:1,extent:1,cap:.25}];
const geometry={vertices:[[0,0],[2,0],[4,0]]};
const model={recipe:{parameters:{lean:{effects:[{channel:'rotate',target:'root'}]}},
 joints:{root:{pivot:'pin'}},anchors:{pin:{point:[0,0]}}},
 geometry:{parts:[{geometry},{geometry}]}};
const profile={covers:[{at:[0,0],radius:1}]};
const plan=tiltPlan(model,profile,axes);
const frame=x=>({parts:[0,1].map(id=>({id,matrix:[1,0,0,0,1,0],
  vertices:geometry.vertices.map(([u,v])=>[u,v+x])}))});

test('only constrained joint rotation near a fixed registered contact qualifies',()=>{
 assert(plan);
 assert.equal(tiltPlan(model,{},axes),null);
 assert.equal(tiltPlan(model,profile,[{...axes[0],cap:1}]),null);
 assert.equal(tiltPlan(model,{covers:[{at:[2,2],radius:1}]},axes),null);
 assert.equal(tiltPlan(model,{covers:[{at:[0,0],radius:1,follow:'a'}]},axes),null);
});
test('same material point, same weight, local protection and full outer motion',()=>{
 const ev=tiltEvaluator(model,{evaluate:({lean})=>frame(lean)},plan);
 assert.deepEqual(ev({lean:0},0),frame(0));
 const [a,b]=ev({lean:1},0).parts;
 assert.deepEqual(a.vertices,b.vertices);
 assert.equal(a.vertices[0][1],.25);
 assert(a.vertices[1][1]>.25&&a.vertices[1][1]<1);
 assert.equal(a.vertices[2][1],1);
 assert.throws(()=>ev({lean:-1},0));
 const tight=structuredClone(model);
 tight.geometry.parts[0].deformation={max_offset_px:.1};
 assert.throws(()=>tiltEvaluator(tight,{evaluate:()=>frame(1)},plan)({lean:1},0),/displacement/);
});
test('smoothing preserves unsupported sides, timestamps, handoff equality and moving release',()=>{
 const bindings={head:{parameter:'lean',checked:[0,1],limits:[-1,1],direction:1}};
 const rows=mixedTrack(bindings,false,true);
 const copy=structuredClone(rows);
 const next=recoverTrack(rows,axes,plan,30);
 assert.deepEqual(structuredClone(rows),copy);
 for(const r of next){
   const v=rows[r.index].values.lean;
   if(v)assert(r.values.lean>0&&r.values.lean<=v);
   else assert(!('lean' in r.values));
   if(r.interrupt)assert.deepEqual(r.values,next[r.index-1].values);
   if(r.expected)assert.deepEqual(r.values,r.expected);
 }
 assert.throws(()=>smoothTilt([{values:{}},{values:{lean:.1},interrupt:true}],'lean',30));
});
test('peak second difference drops on rapid redirection at both rates',()=>{
 for(const hz of [30,60]){
   const raw=[0,0,1,1,-1,-1,0,0];
   const values=smoothTilt(raw.map(lean=>({values:{lean}})),'lean',hz);
   const m=vertexMotion();
   values.forEach((v,i)=>{assert.equal(Math.sign(v),Math.sign(raw[i]));m.observe(frame(v),i)});
   assert(m.peaks.acceleration<2&&m.peaks.acceleration>0);
 }
});
test('one bad holdout rejects the whole change, even with higher amplitude',()=>{
 const report=(lean,acceleration,findings=[])=>({rows:[{values:{lean},findings}],vertices:{acceleration}});
 const limited=report(.2,1);
 const decide=restored=>acceptTilt({a:{limited,restored:report(.7,.8)},b:{limited,restored}},'lean');
 assert.equal(decide(report(.6,.6)),'restored');
 assert.equal(decide(report(.6,.6,[{kind:'cover'}])),'unsafe');
 assert.equal(decide(report(.6,1.1)),'rougher');
 assert.equal(decide(report(.1,.8)),'less-motion');
});
