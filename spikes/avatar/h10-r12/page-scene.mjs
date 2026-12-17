// One clock per open-book study. Reuse the same pose history for hair and body.
import {turns} from './turns.mjs'
import {carrier,bind,weights} from './binding.mjs'
import {stance} from './stance.mjs'
import {clothAt} from './cloth.mjs'
import {clock} from './leaf-clock.mjs'
import {bookFrame,gesture,paper} from './folio.mjs'
export function pageScene(score,seed,contacts,policy='settle'){
 let gate=null,epoch=0
 const control={
  step:(m,b)=>gate?.step(m,b)??'read',
  get preview(){return gate?.preview},
  aim(m,v,target,pos){
   if(!gate?.state().active||m.mode==='listen')return
   const q=carrier('P02',v,clothAt(v),stance(v))
   gate.guide(m,target,pos,bookFrame(contacts,q,bind,weights).project,paper(gesture(gate.time).progress).corner)
  }
 }
 const engine=turns(score,seed,control)
 function event(name,arg){
  if(name==='withdraw')return gate?.cancel(engine.state().bookmark)??false
  if(name==='retry')return gate?.retry()??false
  if(name==='turnPage'||name==='study'){
   if(gate?.state().active)return false
   gate?.stop();gate=clock(policy);epoch++
   gate.preview=name==='turnPage'
   engine.event('study');return true
  }
  if(gate&&!['recall','interrupt','nod','short','tell'].includes(name)){
   gate.stop();gate=null;epoch++
  }
  engine.event(name,arg)
  return true
 }
 function advance(t){
  const v=engine.advance(t)
  if(gate?.state().active)v.leaf=gate.time
  else if(v.leaf!==undefined)delete v.leaf
  return v
 }
 return {event,advance,sample:engine.sample,state:()=>({...engine.state(),leaf:gate?{...gate.state(),epoch}:null}),
  retire(){gate?.stop();gate=null},get log(){return gate?.log??[]}}
}
