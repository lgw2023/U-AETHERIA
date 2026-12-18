import assert from 'node:assert/strict'
import fs from 'node:fs'
import {pageScene} from './page-scene.mjs'
const source=process.argv.includes('--synthetic')?
 {covers:[[[490,400],[610,420],[610,540],[490,520]],[[610,420],[730,400],[730,520],[610,540]]]}:JSON.parse(fs.readFileSync('contacts.json')).P02
const start=mode=>{
 const s=pageScene({at:()=>Array(17).fill(0)},93,source)
 s.event(mode);s.advance(0)
 return s
}
for(const n of [1,2]){
 const s=start('study')
 if(n===2)s.advance(40)
 assert(s.event('lastPage'))
 let t=n===1?0:40
 while(!s.state().closure&&t<95)s.advance(t+=.1)
 const c=s.state().closure
 assert.equal(c.finalLine,9*n-1)
 assert.equal(c.landed,n-1)
 assert(!s.state().bookmark&&!s.state().leaf)
 assert(!s.event('finish'))
 s.advance(t+6)
 assert(s.state().closure.done&&s.state().kind==='listen')
 console.log('end',n,c.at,c.landed)
}
for(const t of [.45,1.2,2.5,4,5,5.8,7.42,8.21]){
 const s=start('turnPage')
 s.advance(t)
 assert(s.state().leaf.active)
 assert(s.event('finish'));assert(!s.event('finish'))
 const early=s.state().leaf.reversing
 const before=s.state()
 s.advance(t);assert.deepEqual(s.state(),before)
 let prev=0
 for(let k=0;k<1150;k++){
  if(k===25||k===133)s.event('recall')
  const v=s.advance(t+k/60)
  assert(!(v.leaf&&v.close))
  if(v.close){
   assert(v.close>=prev&&v.close-prev<=1/60+1e-8)
   prev=v.close
  }
 }
 const final=s.state()
 assert.equal(final.closure.landed,early?0:1)
 assert.equal(final.closure.done,true)
 assert(!final.leaf&&!final.bookmark)
 assert.equal(final.kind,'listen')
 s.event('study');s.advance(t+20)
 assert(!s.state().closure&&s.state().bookmark)
 console.log('close',t,early,final.closure.landed)
}
for(const command of ['quiet','study','embrace','chapter','retire']){
 const s=start('study')
 s.advance(4);s.event('finish');s.advance(6)
 if(command==='retire'){s.retire();assert(!s.event('study'))}
 else s.event(command)
 assert.equal(s.advance(15).close,undefined)
 assert(!s.state().closure)
}
