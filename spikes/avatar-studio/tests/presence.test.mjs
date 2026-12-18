import test from 'node:test';
import assert from 'node:assert/strict';
import {Presence} from '../web/presence.mjs';

test('brief passes are ignored, eyes lead the head and a parked pointer fades',()=>{
 const p=new Presence();
 p.point(0,-.84,.1);p.step(70,.07,true);p.leave();p.step(160,.09,true);
 assert.equal(p.x,0);
 p.point(200,.69,-.48);
 for(let i=1;i<=5;i++)p.step(200+i*32,.032,true);
 assert(p.attending&&p.x>.2&&p.head>0&&p.head<p.x*.1&&p.y<0);
 for(let i=6;i<=160;i++){p.point(200+i*32,.69,-.48);p.step(200+i*32,.032,true)}
 assert(!p.attending&&Math.abs(p.x)+Math.abs(p.head)<.001);
});
test('outer hysteresis, invalid data and higher priority actions release focus',()=>{
 const p=new Presence();
 p.point(0,1.02,0);assert(!p.target);
 p.point(10,-.95,0);p.point(80,-1.05,0);p.step(150,.1,true);
 assert(p.x<0&&p.attending);
 p.step(220,.07,false);assert(!p.attending&&!p.target);
 p.point(301,.3,.4);p.point(303,NaN,.2);assert(!p.target);
});
test('upper-body motion stays bounded and continuous on an irregular clock',()=>{
 const p=new Presence();
 let high=0,low=0,now=0;
 for(let i=0;i<3600;i++){
   const dt=i%3?.033:.08;now+=dt*1000;
   const old=p.pose;p.step(now,dt,true);
   assert(Math.abs(p.weight)<.17&&Math.abs(p.breath)<.4);
   assert(Math.abs(old.lean-p.weight)<.02&&Math.abs(old.breath-p.breath)<.08);
   high=Math.max(high,p.breath);low=Math.min(low,p.breath);
 }
 assert(high>.32&&low<-.32);
});
