import test from 'node:test';
import assert from 'node:assert/strict';
import {packAlpha,Idle,Tray} from '../web/desktop.mjs';

test('ink threshold includes equality, crosses bytes and excludes clear pixels',()=>{
 const pixels=new Uint8Array(9*4).fill(255);
 for(const [i,a] of [0,127,128,1,0,255,128,0,200].entries())pixels[4*i+3]=a;
 assert.deepEqual([...packAlpha(pixels,128)],[100,1]);
 assert.deepEqual([...packAlpha(pixels,255)],[32,0]);
});

test('brief passes stay hidden, crossing the gap and using controls keeps the tray',()=>{
 const t=new Tray();
 t.pointer('ink',0);t.pointer('outside',430);
 assert(!t.poll(700));
 t.pointer('ink',800);assert(t.poll(1280));assert.equal(t.mode,'quick');
 t.pointer('outside',1400);assert(!t.poll(3500));
 t.pointer('bar',3600);t.show(3700,'expanded');
 assert(!t.poll(60000));
 t.pointer('outside',61000);assert(t.poll(63600));assert.equal(t.mode,'hidden');
});
test('stationary pointer will not reopen after timeout or drag',()=>{
 const t=new Tray();
 t.pointer('ink',0);assert(t.poll(500));
 assert(t.poll(5300));t.pointer('ink',5400);assert(!t.poll(9000));
 t.pointer('outside',9100);t.pointer('ink',9200);t.dismiss();
 assert(!t.poll(11000));assert.equal(t.mode,'hidden');
});
test('manual input cancels planned travel, busy and off prevent dispatch',()=>{
 const idle=new Idle(0,()=>.5);
 const next=t=>idle.poll(t,false,'front',true);
 assert(!next(9999));assert.equal(next(10000).kind,'look');
 assert(!idle.poll(40000,true,'front',true));
 assert(!next(40001));assert.equal(next(42000).kind,'center');
 assert(!next(42001));assert.equal(next(52000).kind,'look');
 assert.equal(idle.pending,'walk');
 idle.defer(52100);assert(!next(61000));assert.equal(next(62100).kind,'look');
 idle.enabled=false;assert(!next(99000));
});
test('pauses start after settling, walks look ahead, follow the safe edge and respect wave capabilities',()=>{
 for(const canWave of [true,false]){
   let seed=99;
   const idle=new Idle(0,()=>((seed=seed*16807%2147483647)/2147483647));
   let facing='front',prior,walk=-Infinity,wave=-Infinity,events=[];
   for(let t=0;t<600000;t+=50){
     const r=idle.poll(t,false,facing,canWave,1);
     if(!r)continue;
     if(r.kind==='walk'){
       assert.equal(prior.kind,'look');assert(prior.amount>0);
       assert(t-walk>=38000&&r.amount>=85&&r.amount<=196);walk=t;facing='right';
     }
     if(r.kind==='front')facing='front';
     if(r.kind==='wave'){assert(canWave&&t-wave>=82000);wave=t}
     prior=r;events.push(r);
   }
   assert.equal(Number.isFinite(wave),canWave);
   assert(new Set(events.filter(r=>r.kind==='walk').map(r=>r.amount)).size>=5);
   assert(events.some(r=>r.kind==='shift'));
 }
});

test('a trip pauses, looks around and returns the exact distance after turning',()=>{
 const idle=new Idle(0,()=>.5);
 let facing='front',log=[];
 for(let t=0;t<120000;t+=100){
   const event=idle.poll(t,false,facing,true);
   if(!event)continue;
   const {kind,amount}=event;
   log.push({...event,t});
   if(['walk','return'].includes(kind))facing=amount<0?'left':'right';
   if(kind==='front')facing='front';
   if(kind==='return')break;
 }
 const seq=log.slice(-7);
 assert.deepEqual(seq.map(r=>r.kind),['look','walk','front','look','center','look','return']);
 assert.equal(seq[1].amount,-seq[6].amount);
 assert.equal(Math.sign(seq[5].amount),Math.sign(seq[6].amount));
 assert(seq[6].t-seq[1].t>7000);
 assert.equal(idle.bias,0);
});
test('changed edges and manual input discard an old destination',()=>{
 for(const manual of [true,false]){
   const idle=new Idle(0,()=>.5);
   let facing='front',out=false,aborted=false;
   for(let t=0;t<120000;t+=100){
     const event=idle.poll(t,false,facing,true,out?1:0);
     if(out&&!idle.trip){aborted=true;break}
     if(event?.kind==='walk'){out=true;facing='right'}
     if(event?.kind==='front'){facing='front';if(manual)idle.defer(t)}
     assert.notEqual(event?.kind,'return');
   }
   assert(out&&aborted);
 }
});
