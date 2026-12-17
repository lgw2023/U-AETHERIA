// Probe late calls, falling while attention is elsewhere and invalid tokens.
// Test a cancellation on each side of the braking distance at every tick.
import assert from 'node:assert/strict'
import {clock,endTicks,hz} from './leaf-clock.mjs'
import {times} from './folio.mjs'
let tries=0,withdrawals=0
for(const policy of ['hold','settle'])for(let t=0;t<endTicks;t++){
 const m={mode:'read',line:8,index:7,remaining:1,fix:55,action:'rest'}
 const gate=clock(policy)
 let landed=0,free=false
 function step(n){
  for(let i=0;i<n;i++){
   const move=gate.step(m,0)
   const s=gate.state()
   if(move==='advance'){
    landed++
    Object.assign(m,{line:9,index:0,remaining:32,fix:56,action:'newline'})
   }
   assert(landed<=1)
   if(s.tick>=times.release*hz)free=true
   if(free)assert(!s.reversing)
  }
 }
 step(t+1)
 const id=gate.call()
 m.mode='listen'
 if(t%3===1)step(4)
 if(!gate.state().active)continue
 assert(gate.cancel(m))
 assert(!gate.valid(id))
 const reverse=gate.state().reversing
 const second=gate.call()
 gate.pause(true)
 const paused=gate.state()
 step(7)
 assert.deepEqual(gate.state(),paused)
 gate.pause(false)
 const third=gate.call()
 assert(!gate.valid(second)&&gate.valid(third))
 step(2*endTicks)
 const final=gate.state()
 assert(!final.active&&final.blocked===reverse)
 assert.equal(landed,Number(!reverse))
 if(reverse){
  withdrawals++;assert(!free&&m.line===8&&m.remaining===1)
  m.mode='read';assert(gate.retry());assert(!gate.valid(third))
  step(endTicks+3);assert.equal(landed,1)
 }
 gate.stop()
 assert(!gate.valid(third))
 tries++
}
for(let t=Math.floor(times.release*hz)+1;t<times.land*hz;t+=11){
 const gate=clock('hold'),m={mode:'read',line:8,index:7,remaining:1,fix:55,action:'rest'}
 for(let j=0;j<=t;j++)gate.step(m,0)
 m.mode='listen'
 while(!gate.state().committed){
  const before=gate.time
  gate.step(m,0)
  assert(gate.time>before)
 }
 assert.equal(gate.state().count,1)
}
console.log({tries,withdrawals})
