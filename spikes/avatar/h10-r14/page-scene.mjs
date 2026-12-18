// One clock per open-book study. Reuse the same pose history for hair and body.
import {sequence,follow,closeTicks} from './close-clock.mjs'
import {turns} from './turns.mjs'
import {carrier,bind,weights} from './binding.mjs'
import {stance} from './stance.mjs'
import {clothAt} from './cloth.mjs'
import {clock} from './leaf-clock.mjs'
import {bookFrame,gesture,paper,ease} from './folio.mjs'
export function pageScene(score,seed,contacts,policy='settle'){
 let parked=null,gate=null,epoch=0,closure=null,disposed=false,lastPage=false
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
  get awaitingClose(){return !!closure?.waiting},
  get preview(){return gate?.preview},
  get holding(){return closure&&!closure.waiting&&!closure.done},
  closeAim(tick,target){
   if(!this.holding)return
   if(closure.opening){
    if(tick<closure.until)return
    // Let the gaze find the spine before the arms unfold and the head follows.
    const t=(tick-Math.max(closure.at,closure.until))/120
    const eyes=ease((t-.06)/.45),head=ease((t-.23)/1.36),reach=ease((t-.74)/3.68)
    const mix=(key,v,k)=>{target[key]+=k*(v-target[key])}
    mix('gx',.38+reach*.46,eyes)
    mix('gy',1.07+.43*reach,eyes)
    mix('lid',.10+.025*reach,eyes)
    mix('yaw',1.1+reach*3.95,head)
    mix('pitch',-5.9-reach*2.02,head)
    mix('load',-.12+reach*.33,head)
    mix('roll',-.4+reach*1.68,head)
    return
   }
   if(closure.alert)return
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
  // A direct call asks for company. Scripted brief glances still use recall.
  if(name==='call'){
   if(!closure&&engine.state().bookmark){
    lastPage=false
    closure=sequence(engine.state().tick,true)
    closure.heard=true
    closure.alert=true
    closure.stage='acknowledge'
    closure.ready=closure.at+84
    if(gate?.state().active)gate.cancel(engine.state().bookmark)
   }
   name='recall'
  }
  if(name==='reopen'){
   if(!closure?.done||!parked||engine.state().clip)return false
   Object.assign(closure,{opening:true,at:engine.state().tick,done:false,stage:'lower',until:0,speed:1,calledAt:-Infinity})
   engine.event('quiet')
   return true
  }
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
   if(closure.waiting&&gate?.state().active&&['study','turnPage'].includes(name))return false
   if(['withdraw','retry'].includes(name))return false
   if(['recall','interrupt','nod','short','tell','focus','listen','care'].includes(name)){
    closure.alert=true
    if(closure.waiting&&!['recall','interrupt','nod','short','tell'].includes(name))name='recall'
    engine.event(name,arg)
    if(closure.opening){
     const {tick,kind,clip,deadline}=engine.state()
     closure.calledAt=tick
     closure.until=clip||kind==='ack'?deadline+101:tick+474
    }
    return true
   }
   parked=null;closure=null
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
  parked=engine.shelve()
  if(!closure.heard)engine.event(closure.alert?'focus':'quiet')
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
     if(k>=(closure.ready??0)){
      if(gate?.state().active)closure.stage='wait'
      else beginClose()
     }
     continue
    }
    if(closure.opening){
     // Leave movement budget for the shoulders while turning back to a caller.
     const goal=k-closure.calledAt<198?.68:1
     closure.speed+=Math.max(-1/24,Math.min(1/24,goal-closure.speed))
     closure.ticks=Math.max(0,closure.ticks-closure.speed)
     if(!closure.ticks){
      gate=clock(policy,closure.landed);epoch++
      engine.restore(parked,closure.until)
      parked=null;closure=null
      break
     }
     const elapsed=closeTicks-closure.ticks
     closure.stage=elapsed<72?'lower':elapsed<493?'unfold':'align'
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
  retire(){disposed=true;parked=null;lastPage=false;closure=null;gate?.stop();gate=null},get log(){return gate?.log??[]}}
}
