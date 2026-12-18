import test from 'node:test';
import assert from 'node:assert/strict';
import {PoseCadence} from '../web/cadence.mjs';
import {Presence} from '../web/presence.mjs';

const neutral={gx:0,gy:0,tilt:0,lean:0,breath:0,attending:false};
test('a skipped tick does not consume motion, a static pose stays cold',()=>{
 const gate=new PoseCadence();
 assert(gate.due(0,neutral));
 gate.presented(0,neutral);
 assert(!gate.due(3600000,neutral));
 assert(!gate.due(120,{...neutral,breath:.04}));
 assert(gate.due(180,{...neutral,breath:.06}));
 assert(gate.due(241,{...neutral,lean:.001}));
 assert(gate.due(1,{...neutral,attending:true}));
 gate.presented(300,neutral);
 assert(gate.due(1,neutral));
});
test('the same physical trajectory survives 60, 120 and uneven display clocks',()=>{
 for(const dt of [[1000/60],[1000/120],[8,20,25,10]]){
   const p=new Presence(),gate=new PoseCadence();
   let count=0,gap=0,t=0;
   for(let i=0;t<60000;i++){
     const step=dt[i%dt.length];t+=step;
     p.step(t,step/1000,true);
     const pose=p.pose;
     if(gate.due(t,pose)){
       if(gate.last)gap=Math.max(gap,t-gate.last.time);
       gate.presented(t,pose);count++;
     }
     assert(Math.abs(pose.breath-gate.last.breath)<.072);
     assert(Math.abs(pose.lean-gate.last.lean)<.019);
   }
   assert(count>260&&count<455,String(count));
   assert(gap<=265);
 }
});
test('eye and head tracking bypass slow stance ticks and finish exactly neutral',()=>{
 const gate=new PoseCadence(),p=new Presence();
 p.point(0,.68,-.41);
 let moving=0;
 for(let t=0;t<=5200;t+=16){
   if(t===608)p.leave();
   p.step(t,.016,true);
   if(gate.due(t,p.pose)){
     gate.presented(t,p.pose);
     if(p.attending)moving++;
   }
 }
 assert(moving>=13);
 for(const key of ['gx','gy','tilt'])assert.equal(gate.last[key],0);
 p.step(5300,.1,false);
 for(let i=0;i<12;i++)p.step(5400+100*i,.1,false);
 assert.equal(Math.abs(p.pose.breath)+Math.abs(p.pose.lean),0);
});
