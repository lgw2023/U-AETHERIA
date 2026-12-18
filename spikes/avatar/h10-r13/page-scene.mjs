// One clock per open-book study. Reuse the same pose history for hair and body.
import {sequence,follow} from './close-clock.mjs'
import {turns} from './turns.mjs'
import {carrier,bind,weights} from './binding.mjs'
import {stance} from './stance.mjs'
import {clothAt} from './cloth.mjs'
import {clock} from './leaf-clock.mjs'
import {bookFrame,gesture,paper,ease} from './folio.mjs'
export function pageScene(score,seed,contacts,policy='settle'){
 let gate=null,epoch=0,closure=null,disposed=false,lastPage=false
 const control={
  step(m,b){
   if(lastPage&&!gate.state().active&&m.mode==='read'&&m.action==='rest'&&m.remaining===1&&m.line%9===8&&b<.36){
    closure=sequence(engine.state().tick,false)
    closure.finalLine=m.line
    lastPage=false
    return 'hold'
   }
   return gate?.step(m,b)??'read'
  },
  get preview(){return gate?.preview},
  get holding(){return closure&&!closure.waiting&&!closure.done},
  closeAim(tick,target){
   if(!this.holding||closure.alert)return
   const t=(tick-closure.at)/120
   const watch=1-ease((t-2.55)/1.29),follow=1-ease((t-2.94)/1.43)
   const look=ease(t/2.45)
   const mix=(k,value,u)=>{target[k]+=u*(value-target[k])}
   mix('gx',2.2-1.3*look,watch)
   mix('gy',1.6,watch)
   mix('lid',.124,watch)
   mix('yaw',6.7-3.8*look,follow)
   mix('pitch',-8.1+.55*look,follow)
   mix('load',.23-.34*look,follow)
   mix('roll',1.7-2.1*look,follow)
  },
  aim(m,v,target,pos){
   if(!gate?.state().active||m.mode==='listen')return
   const q=carrier('P02',v,clothAt(v),stance(v))
   gate.guide(m,target,pos,bookFrame(contacts,q,bind,weights).project,paper(gesture(gate.time).progress).corner)
  }
 }
 const engine=turns(score,seed,control)
 function event(name,arg){
  if(disposed)return false
  if(name==='lastPage'){
   if(closure||!gate||gate.state().blocked||gate.state().active)return false
   lastPage=!lastPage
   return true
  }
  if(name==='finish'){
   if(closure||!engine.state().bookmark)return false
   lastPage=false
   closure=sequence(engine.state().tick,!!gate?.state().active)
   if(closure.waiting)gate.cancel(engine.state().bookmark)
   else beginClose()
   return true
  }
  if(closure){
   if(closure.waiting&&['study','turnPage'].includes(name))return false
   if(['withdraw','retry'].includes(name))return false
   if(['recall','interrupt','nod','short','tell','focus','listen','care'].includes(name)){
    closure.alert=true
    if(closure.waiting&&!['recall','interrupt','nod','short','tell'].includes(name))name='recall'
    engine.event(name,arg)
    return true
   }
   closure=null
  }
  if(name==='withdraw')return gate?.cancel(engine.state().bookmark)??false
  if(name==='retry')return gate?.retry()??false
  if(name==='turnPage'||name==='study'){
   if(gate?.state().active)return false
   lastPage=false;gate?.stop();gate=clock(policy);epoch++
   gate.preview=name==='turnPage'
   engine.event('study');return true
  }
  if(gate&&!['recall','interrupt','nod','short','tell'].includes(name)){
   lastPage=false;gate.stop();gate=null;epoch++
  }
  engine.event(name,arg)
  return true
 }
 function beginClose(){
  const {tick}=engine.state()
  closure.landed=gate?.state().count??0;closure.at=tick;closure.waiting=false;closure.stage='finish'
  gate?.stop();gate=null;epoch++
  engine.event(closure.alert?'focus':'quiet')
 }
 function advance(t){
  // Run the last page and the cover on consecutive controller ticks,
  // even if a frame spans the landing or the listening cue.
  if(lastPage||closure&&!closure.done){
   for(let k=engine.state().tick+1;k<=Math.round(t*120);k++){
    const wasReading=lastPage
    engine.advance(k/120)
    if(wasReading){
     if(closure)beginClose()
     continue
    }
    if(closure.waiting){
     if(!gate.state().active)beginClose()
     continue
    }
    follow(closure,k)
    if(closure.ticks===435&&!closure.alert)engine.event('focus')
    if(closure.done)break
   }
  }
  const v=engine.advance(t)
  if(closure&&!closure.waiting)v.close=closure.ticks/120
  else if(v.close!==undefined)delete v.close
  if(gate?.state().active)v.leaf=gate.time
  else if(v.leaf!==undefined)delete v.leaf
  return v
 }
 return {event,advance,sample:engine.sample,state:()=>({...engine.state(),lastPage,closure:closure?{...closure}:null,leaf:gate?{...gate.state(),epoch}:null}),
  retire(){disposed=true;lastPage=false;closure=null;gate?.stop();gate=null},get log(){return gate?.log??[]}}
}
