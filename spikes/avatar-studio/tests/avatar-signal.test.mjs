import test from 'node:test';
import assert from 'node:assert/strict';
import {AvatarSignal} from '../web/avatar-signal.mjs';
import {idle} from '../web/shared-motion.mjs';
import {LivePlayback} from '../web/live-stage.mjs';
import {directions} from '../web/motion-calibration.mjs';

const binding={core_epoch:'a'.repeat(32),presentation_generation:1};
const packet={...binding,sequence:1,command_id:'b'.repeat(64),expires_at:2500,
  style:{state:'engaged',intensity:'moderate'},phase:'idle',invite:null};
const invite={event_id:'e'.repeat(32)};

test('closed wire format, monotone delivery, immutable scope and retirement',()=>{
  const s=new AvatarSignal(binding);
  for(const bad of [{message:'hidden'},{phase:'other'},{core_epoch:'f'.repeat(32)},
    {presentation_generation:2},{presentation_generation:true},{command_id:'unknown'},
    {expires_at:1000},{expires_at:3001},{sequence:0},{style:{...packet.style,reason_tag:'hidden'}},
    {style:{state:'settled',intensity:'low'}},{invite:{...invite,text:'hidden'}},
    {invite,phase:'speaking'}])assert.equal(s.accept({...packet,...bad},1000),false);
  assert(s.accept(packet,1000));
  assert(!s.accept(packet,1001));
  assert(s.accept({...packet,sequence:2,command_id:'c'.repeat(64)},1002));
  assert(!s.accept({...packet,sequence:3},1003));
  const base=idle(.8);
  assert(s.project(base,.8,false,1200).gaze>base.gaze);
  assert.deepEqual(s.project(base,.8,false,2500),base);
  assert.deepEqual(s.project(base,.8,false,1200),base);
});
test('confirmed pulse is not restarted on refresh, cancellation or replay',()=>{
  const s=new AvatarSignal(binding),base=idle(0);
  assert(s.accept({...packet,invite},1000));
  s.project(base,0,false,1000);
  assert(s.accept({...packet,invite,sequence:2},1150));
  assert.equal(s.project(base,.3,false,1300).head,.08);
  assert.equal(s.project(base,.31,true,1310).head,0);
  assert(s.accept({...packet,invite,sequence:3},1350));
  assert.equal(s.project(base,.4,false,1400).head,0);
});
test('phase edges force presentation and pointer ownership survives a signal change',()=>{
  const b={breath:{parameter:'b',checked:[-1,1],limits:[-1,1],direction:1}};
  const p=new LivePlayback(b,{axes:directions(b,false).map(a=>({...a,cap:1}))},false,binding);
  p.presented(p.next(0));
  assert.equal(p.next(.001),null);
  const send=(phase,sequence)=>p.signal.accept({...packet,expires_at:Date.now()+1800,phase,sequence});
  assert(send('speaking',1));
  const row=p.next(.002);
  assert.notEqual(row.values.b,idle(.002).breath);
  p.presented(row);
  assert(send('listening',2));
  const press=p.next(.003,{type:'press',x:.6});
  assert(press.interrupt);
  assert.deepEqual(press.values,row.values);
});

test('optional reply expression expires independently of style permissions',()=>{
  const s=new AvatarSignal(binding);
  assert(s.accept({...packet,turnExpression:'shy'},1000));
  assert.equal(s.turnExpression,'shy');
  assert(s.accept({...packet,sequence:2,turnExpression:'invalid'},1100));
  assert.equal(s.turnExpression,null);
  assert.equal(s.style,'engaged');
  assert(s.accept({...packet,sequence:3,turnExpression:'sad',style:null},1200));
  s.project(idle(0),0,false,2500);
  assert.equal(s.turnExpression,null);
});
