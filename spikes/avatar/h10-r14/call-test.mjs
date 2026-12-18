import assert from 'node:assert/strict'
import {pageScene} from './page-scene.mjs'
import {cursor} from './leaf-clock.mjs'
const book={covers:[[[490,400],[610,420],[610,540],[490,520]],[[610,420],[730,400],[730,520],[610,540]]]}
const create=(seed=93)=>pageScene({at:()=>Array(17).fill(0)},seed,book)
for(const [mode,at] of [['study',4],['study',43],... [.1,1.5,3,4.9,5.8,7.3,8.21].map(t=>['turnPage',t])]){
 const sim=create()
 sim.event(mode);sim.advance(at)
 const initial=sim.state(),saved=cursor(initial.bookmark)
 assert(sim.event('call'))
 let tick=initial.tick
 const go=n=>sim.advance((tick+=n)/120)
 const look=go(20)
 assert(look[4]<0&&look.close===undefined)
 assert(sim.state().called)
 assert(go(46).close===undefined)
 if(initial.leaf.active){
  assert(sim.event('call'))
  assert.equal(sim.state().bookmark.calls,2)
 }
 const waiting=sim.state()
 sim.advance(tick/120)
 assert.deepEqual(sim.state(),waiting)
 while(sim.state().closure.waiting){
  go(1);assert(tick-initial.tick<1350)
  assert.equal(sim.state().bookmark?.mode??'listen','listen')
 }
 assert.equal(sim.state().closure.ticks,0)
 const landed=sim.state().closure.landed
 assert.equal(landed,mode==='study'?initial.leaf.count:at>=5.8?1:0)
 assert.equal(go(659).close,659/120)
 assert.equal(go(1).close,5.5)
 assert(sim.state().closure.done&&sim.state().kind==='listen')
 go(185)
 assert(sim.event('reopen'))
 go(145);sim.event('call');go(173);sim.event('call')
 const until=sim.state().closure.until
 assert.equal(until,tick+474)
 go(20);assert(sim.state().called)
 while(sim.state().closure)go(1)
 const m=sim.state().bookmark
 if(mode==='study'||at<5.8||at>8.2)assert.deepEqual(cursor(m),saved)
 else assert.equal(m.line,9)
 assert.equal(sim.state().leaf.count,landed)
 assert.equal(m.mode,'listen')
 sim.advance(until/120)
 assert.equal(sim.state().bookmark.mode,'seek')
 assert.deepEqual(cursor(sim.state().bookmark),cursor(m))
 sim.advance(until/120+1.6)
 assert.equal(sim.state().bookmark.mode,'read')
 console.log(mode,at,saved[0],m.line,landed)
}
for(const action of ['study','quiet','retire']){
 const s=create()
 s.event('study');s.advance(3);s.event('call')
 if(action==='retire')s.retire()
 else s.event(action)
 assert(!s.state().closure)
 assert.equal(s.advance(11).close,undefined)
}
