// No assets or browser required.
import assert from 'node:assert/strict'
import {clock,stopping,hz,endTicks} from './leaf-clock.mjs'
import {times} from './folio.mjs'
const end=()=>({mode:'read',line:8,index:7,u:.96,fix:56,action:'rest',remaining:1})
function make(policy){
 const gate=clock(policy),m=end()
 let lands=0
 function run(n){
  for(let i=0;i<n;i++){
   const op=gate.step(m,0)
   if(op==='advance'){
    assert.equal(++lands,1)
    Object.assign(m,{line:9,index:0,u:.05,fix:57,action:'newline',remaining:37})
   }
  }
 }
 return {run,gate,m}
}
const entry=clock()
for(const change of [{mode:'listen'},{line:7},{action:'reread'},{remaining:2}]){
 assert.equal(entry.step({...end(),...change},0),'read')
}
assert.equal(entry.step(end(),1),'read')
assert.equal(entry.state().active,false)
let cuts=0
for(const policy of ['hold','settle']){
 for(const key of Object.values(times)){
  for(const delta of [-2,-1,0,1,2]){
   const {run,gate,m}=make(policy)
   run(Math.max(1,Math.round(key*hz)+delta+1))
   const before=gate.state(),id=gate.call()
   m.mode='listen'
   run(40)
   const second=gate.call()
   assert(!gate.valid(id)&&gate.valid(second))
   const state=gate.state()
   run(80)
   if((policy==='hold'||before.tick<Math.round(times.lift*hz))&&!(before.tick+stopping(before.velocity)>=times.release*hz&&before.tick<times.land*hz))
    assert.equal(gate.state().tick,state.tick)
   gate.pause(true)
   const snapshot=gate.state()
   run(100)
   assert.deepEqual(gate.state(),snapshot)
   gate.pause(false)
   m.mode='read';run(endTicks+32)
   assert.equal(gate.state().count,1)
   assert.equal(gate.state().active,false)
   assert.equal(m.line,9)
   gate.stop()
   assert(!gate.valid(second))
   const stopped=gate.state()
   run(50)
   assert.deepEqual(gate.state(),stopped)
   cuts++
  }
 }
}
const mid=times.release
const cancelTimes=[.05,times.reach,times.pinch,times.lift,mid-.10,mid+.025,times.land-.1,times.land,times.read-.1]
for(const t of cancelTimes){
 const {run,gate,m}=make('hold')
 run(Math.round(t*hz)+1)
 assert(gate.cancel(m))
 run(2*endTicks)
 const early=Math.round(t*hz)+stopping(1)<mid*hz
 assert.equal(gate.state().blocked,early)
 assert.equal(gate.state().count,+!early)
 if(early){
  assert.deepEqual(m,end())
  assert(gate.retry());run(endTicks+2);assert.equal(gate.state().count,1)
 }
}
console.log({cuts,cancellations:cancelTimes.length})

for(let i=0;i<=1000;i++){
 let v=i/1000,d=0
 for(let j=0;j<16;j++){v=Math.max(0,v-1/16);d+=v}
 assert(Math.abs(stopping(i/1000)-d)<1e-10)
}
