import test from 'node:test';
import assert from 'node:assert/strict';
import {LiveAttention} from '../web/live-attention.mjs';
import {directions} from '../web/motion-calibration.mjs';
import {idle} from '../web/shared-motion.mjs';

const axis=(parameter,checked=[-1,1])=>({parameter,checked,direction:1,limits:[-1,1]});
const bindings={head:axis('tilt',[0,1]),gaze:axis('look'),blink:axis('closed',[0,1])};
function make(b=bindings,research=false,selection='restored'){
  const axes=directions(b,research).map(a=>({...a,cap:a.control==='head'?.25:a.extent}));
  return new LiveAttention(b,{axes,research,selection});
}
test('continuous motion keeps following and repeated takeovers hold the actual last pose',()=>{
  for(const hz of [30,60]){
    const live=make();
    let row=live.sample(0);
    for(let i=1;i<=hz*2;i++){
      const prev=row;
      row=live.sample(i/hz,{type:'move',x:i<=hz?-1:1});
      assert.equal(row.interrupt,i===1);
      assert(!('closed' in row.values));
      if(i===hz)assert(row.values.look<-.99&&!row.values.tilt);
      if(i===2*hz)assert(row.values.look>.99&&row.values.tilt>.8);
      if(i>1)assert(Math.abs((prev.values.look??0)-(row.values.look??0))<.55);
    }
    for(const x of [-1,1,0]){
      const held=live.sample(row.time+1/hz,{type:'press',x});
      assert.deepEqual(held.values,row.values);
      row=live.sample(held.time+.1);
    }
    live.sample(3,{type:'move',x:.6});
    assert.equal(live.sample(5).phase,'drag');
    live.sample(5,{type:'release'});
    assert.equal(live.sample(5.6).phase,'return');
    assert.deepEqual(live.sample(5.72).expected,live.map(idle(5.72)));
    assert.deepEqual(live.sample(5.73).values,live.map(idle(5.73)));
  }
});
test('tap survives coalescing, hover expires, cancellation drops the old target',()=>{
  const live=make();
  live.sample(0,{type:'press',x:0});
  live.sample(0,{type:'release'});
  assert(live.sample(.3).values.tilt>.45);
  assert.deepEqual(live.sample(1.8).values,live.map(idle(1.8)));
  live.sample(2,{type:'move',x:1});
  assert.deepEqual(live.sample(4).expected,live.map(idle(4)));
  live.sample(4,{type:'press',x:-1});
  live.sample(4.1,{type:'cancel'});
  assert.deepEqual(live.sample(4.82).values,live.map(idle(4.82)));
  assert.throws(()=>live.sample(2));
  assert.throws(()=>live.sample(5,{type:'move',x:NaN}));
  assert.throws(()=>live.sample(5,{type:'blink'}));
});
test('preserve checked, missing and limited sides and keep experimental motion explicit',()=>{
  for(const [rig,mode,selection,expected] of [
    [{},false,'none',{}],[{head:bindings.head},false,'restored',{}],
    [{head:bindings.head},true,'restored',{tilt:-.86}]]){
    const live=make(rig,mode,selection);
    live.sample(0,{type:'redirect',x:-1});
    assert.deepEqual(live.sample(.8).values,expected);
  }
  const limited=make(bindings,true,'unsafe');
  limited.sample(0,{type:'touch',x:1});
  assert(limited.sample(.8).values.tilt<=.25);
});
test('one-sided turn eases out of neutral, preserving the scheduled moving restore',()=>{
  for(const hz of [30,60]){
    const live=make();
    live.sample(0,{type:'touch',x:-1});
    const start=live.sample(.4,{type:'redirect',x:1});
    assert(start.interrupt);
    const values=[];
    for(let i=1;i<=hz*1.8;i++){
      const row=live.sample(.4+i/hz);
      values.push(row.values.tilt??0);
      if(i===hz*1.8)assert.deepEqual(row.values,live.map(idle(2.2)));
    }
    assert(Math.max(...values)>.85);
    for(let i=2;i<values.length;i++)
      assert(Math.abs(values[i]-2*values[i-1]+values[i-2])<.055*(30/hz)**2);
  }
});

test('rapid pointer reversals and short taps limit the speed into a latched edge',()=>{
  for(const hz of [30,60]){
    const live=make();
    let last=0;
    for(let i=0;i<hz*2;i++){
      const frame=i*30/hz;
      const event=frame===18?{type:'press',x:.4}:frame===20?{type:'release'}:
        frame<18||frame>=32?{type:'move',x:Math.floor(frame/6)%2?-.98:.98}:null;
      const row=live.sample(i/hz,event);
      const value=row.values.tilt??0;
      assert(Math.abs(value-last)<=1.6/hz+1e-10);
      if(row.interrupt)assert.equal(value,last);
      last=value;
    }
    assert.deepEqual(live.sample(4).expected,live.map(idle(4)));
  }
});

test('one-sided reversal leaves neutral promptly without cutting peak tilt',()=>{
  for(const type of ['move','press','redirect','touch']){
    const live=make();
    live.sample(0,{type:'redirect',x:-1});
    const prev=live.sample(.6);
    assert(!prev.values.tilt);
    const x=type==='touch'?0:1;
    assert.deepEqual(live.sample(.61,{type,x}).values,prev.values);
    assert(live.sample(.68).values.tilt>0);
    const peak=live.sample(1.3).values.tilt;
    if(type==='redirect'||type==='press')assert.equal(peak,.86);
  }
});

test('successive centre taps rise from the held pose and expire only on the last clock',()=>{
  const live=make();
  live.sample(0);
  for(const t of [.1,.22,.34,.46]){
    const before=live.sample(t);
    const edge=live.sample(t,{type:'touch',x:0});
    assert.deepEqual(edge.values,before.values);
    assert(live.sample(t+1/60).values.tilt>(before.values.tilt??0));
  }
  assert.equal(live.sample(2.2).phase,'touch');
  assert.deepEqual(live.sample(2.26).expected,live.map(idle(2.26)));
});

test('return to a clipped base stays visible until the end and restores on the moving clock',()=>{
  const live=make();
  live.sample(4,{type:'press',x:1});
  live.sample(5);
  live.sample(5.1,{type:'release'});
  assert(live.sample(5.7).values.tilt>0);
  assert.deepEqual(live.sample(5.82).expected,live.map(idle(5.82)));
});

test('repeated lateral presses keep approaching without dipping on contact',()=>{
  for(const hz of [30,60]){
    const live=make();
    live.sample(0,{type:'press',x:.8});
    let last=0;
    for(let i=1;i<=hz;i++){
      const edge=i%(hz/5)===0;
      const row=live.sample(i/hz,edge?{type:'press',x:.8}:undefined);
      const tilt=row.values.tilt??0;
      assert(tilt>=last&&tilt<=.86*.8);
      if(edge)assert.equal(tilt,last);
      last=tilt;
    }
    assert(last>.6);
  }
});

test('a timed touch returns gently onto a one-sided stop',()=>{
  const live=make();
  live.sample(4.5,{type:'touch',x:1});
  assert.equal(live.sample(5.5).values.tilt,.86);
  assert(live.sample(6.25).values.tilt>0);
  assert.deepEqual(live.sample(6.3).expected,live.map(idle(6.3)));
});

test('lateral touches continue a held tilt without a counter-nod',()=>{
  for(const hz of [30,60])for(const sign of [-1,1]){
    const live=make(bindings,true);
    live.sample(0,{type:'touch',x:sign*.7});
    let last=live.sample(.5).values.tilt*sign;
    for(let i=0;i<=hz;i++){
      const repeat=i===0||i===hz/5;
      const row=live.sample(.5+i/hz,repeat?{type:'touch',x:sign}:undefined);
      const tilt=row.values.tilt*sign;
      if(repeat)assert.equal(tilt,last);
      assert(tilt>=last&&tilt<=.86);
      last=tilt;
    }
    assert.equal(last,.86);
    assert.deepEqual(live.sample(2.5).expected,live.map(idle(2.5)));
  }
});

test('a paused sweep slows near its goal and a drag release can be tapped again',()=>{
  for(const hz of [30,60]){
    const live=make();
    let prev=0;
    for(let j=0;j<=hz;j++){
      const t=j/hz;
      const row=live.sample(t,t<=.2?{type:'move',x:t<=.1?0:1}:undefined);
      const tilt=row.values.tilt??0;
      if(t>=.55)assert(Math.abs(tilt-prev)*hz<=1.21);
      prev=tilt;
    }
    assert(prev>.84);
    live.sample(1,{type:'press',x:1});
    live.sample(1,{type:'move',x:-1});
    const drag=live.sample(1.25);
    const release=live.sample(1.25+1/hz,{type:'release'});
    assert.deepEqual(release.values,drag.values);
    const back=live.sample(1.35);
    const tap=live.sample(1.35,{type:'press',x:1});
    assert.deepEqual(tap.values,back.values);
    live.sample(1.36,{type:'release'});
    assert(live.sample(1.46).values.tilt>tap.values.tilt);
    assert.deepEqual(live.sample(3.16).expected,live.map(idle(3.16)));
  }
});
