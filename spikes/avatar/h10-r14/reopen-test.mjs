import assert from 'node:assert/strict'
import {pageScene} from './page-scene.mjs'
import {cursor} from './leaf-clock.mjs'
const score={at:()=>Array(17).fill(0)}
const source={covers:[[[490,400],[610,420],[610,540],[490,520]],[[610,420],[730,400],[730,520],[610,540]]]}
function create(name='study',seed=93){
 const s=pageScene(score,seed,source)
 assert(!s.event('reopen'))
 s.event(name)
 return s
}
function close(s,t){
 s.advance(t)
 assert(s.event('finish'))
 assert(!s.event('reopen'))
 s.advance(t+12)
 assert(s.state().closure.done)
 assert(!s.state().bookmark)
 return t+12
}
function reopen(s,t,interrupt=false){
 assert(s.event('reopen'))
 assert(!s.event('reopen'))
 assert(!s.event('finish'))
 const frozen=s.state()
 s.advance(t)
 assert.deepEqual(s.state(),frozen)
 let prev=5.5
 for(let i=0;i<=480;i++){
  if(interrupt&&[102,310].includes(i))s.event('recall')
  const v=s.advance(t+i/60)
  assert.equal(v.leaf,undefined)
  if(v.close===undefined){
   if(!interrupt)assert.equal(i,330)
   assert(prev<=1/60+1e-8)
   break
  }
  if(!interrupt)assert.equal(v.close,(660-2*i)/120)
  assert(prev>=v.close&&prev-v.close<=1/60+1e-8)
  prev=v.close
  assert(!s.state().bookmark)
 }
 assert(!s.state().closure)
 assert.equal(s.state().bookmark.mode,interrupt?'listen':'seek')
 const saved=cursor(s.state().bookmark)
 if(interrupt){
  s.advance(t+8)
  assert.equal(s.state().bookmark.mode,'listen')
  assert.deepEqual(cursor(s.state().bookmark),saved)
 }
 return saved
}
for(const t of [0,1.5,4,11,22,42,45]){
 const s=create(),ref=create()
 ref.advance(t)
 const before=cursor(ref.state().bookmark)
 const count=ref.state().leaf.count
 const at=close(s,t)
 assert.deepEqual(reopen(s,at),before)
 assert.equal(s.state().leaf.count,count)
 // Compare the next six fixations including rereads, ignoring blinks.
 function track(sim,start){
  let fix=before[3],result=[]
  for(let i=1;i<=2400&&result.length<6;i++){
   sim.advance(start+i/120)
   const m=sim.state().bookmark
   if(m.fix!==fix){result.push(cursor(m));fix=m.fix}
  }
  assert.equal(result.length,6)
  return result
 }
 assert.deepEqual(track(s,at+5.5),track(ref,t))
 console.log('resume',t,before)
}
for(const t of [1.2,4.8,5.8,8.21]){
 const s=create('turnPage')
 s.advance(t)
 const saved=cursor(s.state().bookmark)
 const early=t<5
 const at=close(s,t)
 assert.equal(s.state().closure.landed,early?0:1)
 const restored=reopen(s,at,true)
 if(early)assert.deepEqual(restored,saved)
 else assert.equal(restored[0],9)
 assert.equal(s.state().leaf.count,early?0:1)
 s.advance(at+21)
 assert.equal(s.state().leaf.count,1)
 assert.equal(s.state().bookmark.mode,'read')
 console.log('interrupted page',t,restored)
}
for(const n of [1,2]){
 const s=create()
 if(n===2)s.advance(40)
 s.event('lastPage')
 const t=n*40
 s.advance(t)
 assert.equal(s.state().closure.finalLine,n*9-1)
 assert.equal(reopen(s,t)[0],n*9-1)
 s.advance(t+17)
 assert.equal(s.state().leaf.count,n)
 assert.equal(s.state().bookmark.line,n*9)
}
for(const stop of ['quiet','study','retire']){
 const s=create()
 const t=close(s,5)
 s.event('reopen')
 s.advance(t+2)
 if(stop==='retire')s.retire()
 else s.event(stop)
 assert(!s.event('reopen'))
 assert.equal(s.advance(t+10).close,undefined)
 assert.equal(!!s.state().bookmark,stop==='study')
}
const s=create()
for(let t=4;t<70;t+=22){
 s.advance(t)
 const prev=cursor(s.state().bookmark)
 const at=close(s,t)
 assert.deepEqual(reopen(s,at),prev)
}
console.log('PASS repeated closures, page boundaries, cancellation and disposal')
