import test from 'node:test';
import assert from 'node:assert/strict';
import {LivePlayback} from '../web/live-stage.mjs';
import {directions} from '../web/motion-calibration.mjs';

const breath={breath:{parameter:'b',limits:[-2,4],checked:[-2,4],direction:-1}};
function make(bindings=breath,exhaustive=false){
  const axes=directions(bindings,false).map(a=>({...a,cap:a.extent}));
  return new LivePlayback(bindings,{axes},exhaustive);
}
test('cadence follows submitted, projected motion only and never skips a takeover or restore',()=>{
  const stage=make();
  const start=stage.next(0);
  stage.presented(start);
  assert.equal(stage.next(.01),null);
  const press=stage.next(.02,{type:'press',x:.5});
  assert.deepEqual(press.values,start.values);
  assert(press.interrupt);
  stage.presented(press);
  for(const [t,e] of [[.04,{type:'move',x:.1}],[.05],[.06,{type:'release'}],[.07],[.78]]){
    const row=stage.next(t,e);
    assert(row);
    if(t===.78)assert.deepEqual(row.expected,row.values);
    stage.presented(row);
  }
  assert.equal(stage.next(.781),null);
  assert.throws(()=>stage.next(.7805),/clock/);
});
test('missing bindings stay cold, exhaustive replay retains every sample',()=>{
  for(const [bindings,exhaustive,count] of [[{},false,1],[{},true,481],[breath,false,null]]){
    const stage=make(bindings,exhaustive);
    let n=0;
    for(let j=0;j<=480;j++){
      const row=stage.next(j/60);
      if(row){stage.presented(row);n++}
    }
    if(count)assert.equal(n,count);
    else assert(n>30&&n<180,n);
  }
});
