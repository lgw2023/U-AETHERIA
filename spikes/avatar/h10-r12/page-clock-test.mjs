import assert from 'node:assert/strict'
import {pageScene} from './page-scene.mjs'
import fs from 'node:fs'
// Public smoke path. The acceptance path always requires local registration.
const contacts=process.argv.includes('--synthetic')?
 {covers:[[[490,400],[610,420],[610,540],[490,520]],[[610,420],[730,400],[730,520],[610,540]]]}:
 JSON.parse(fs.readFileSync('contacts.json')).P02
const make=()=>pageScene({at:()=>Array(17).fill(0)},93,contacts)
for(const mode of ['study','turnPage']){
 const s=make();s.event(mode)
 for(let i=0;i<14400;i++){
  const v=s.advance(i/120),st=s.state()
  assert.equal(st.leaf.active,Number.isFinite(v.leaf))
  if(st.leaf.count>=2)break
 }
 assert.deepEqual(s.log.filter(e=>e.kind==='land').map(e=>e.mark[0]),[8,17])
 console.log(mode,s.log.map(e=>[e.kind,e.tick]))
}
for(const command of ['withdraw','recall','embrace','study','turnPage']){
 const a=make()
 a.event('turnPage');a.advance(.6)
 const m=a.state()
 assert(m.leaf.active)
 a.event(command)
 if(command==='withdraw'){
  a.advance(3);assert(a.state().leaf.blocked);assert(a.event('retry'))
 }
 a.advance(19)
 if(command==='embrace')assert(!a.state().leaf)
 else assert.equal(a.state().leaf.count,1)
 a.retire();assert(!a.state().leaf)
}
