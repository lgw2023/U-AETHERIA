// Asset-free regressions for the material coordinates and the release decision.
import test from 'node:test'
import assert from 'node:assert/strict'
import {paper,gesture,times,norm,sub,thickness,strips,width,height} from './folio.mjs'
import {flight,landscape} from './flight.mjs'

test('both edges are length preserving, with a leading corner and later release',()=>{
 let top,lower,offset=0
 for(let tick=0;tick<=Math.round(times.read*120);tick++){
  const t=tick/120,g=gesture(t),p=paper(g.progress)
  for(const edge of [p,p.foot]){
   for(let i=0;i<strips;i++){
    assert(Math.abs(norm(sub(edge.mid[i],edge.mid[i+1]))-width/strips)<1e-10)
    assert(Math.abs(norm(sub(edge.sides[0][i],edge.sides[1][i]))-thickness)<1e-10)
   }
  }
  offset=Math.max(offset,norm(sub(sub(p.foot.corner,p.corner),[0,height,0])))
  if(!top&&p.corner[0]<0)top=t
  if(!lower&&p.foot.corner[0]<0)lower=t
  if(top&&t<times.release)assert.equal(g.push,1)
 }
 assert(top<lower&&lower<times.release)
 assert(offset>5)
 assert.equal(times.read,498/60)
})

test('early release fails, supported crossing succeeds under default assumptions',()=>{
 const model=landscape()
 assert.equal(flight({releaseTime:times.sweep},model).result,'right')
 const outcome=flight({},model)
 assert.equal(outcome.result,'left')
 assert.equal(outcome.firstCross,0)
 assert.equal(flight({bank:-15}).result,'right')
 assert.equal(flight({friction:.00002}).result,'stuck')
})
