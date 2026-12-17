import {turns} from './turns.mjs'
import {stance} from './stance.mjs'
import {clothAt} from './cloth.mjs'
import {carrier,rig,bind,weights} from './binding.mjs'
import {anchors,solve,paper,frame,gesture} from './folio.mjs'
import {clock,hz} from './leaf-clock.mjs'
export function trial(contacts,layers,{seed=93,policy='settle'}={}){
 const gate=clock(policy),m=rig('P02',layers)
 const sim=turns({at:()=>Array(17).fill(0)},seed,gate)
 let elapsed=0,v,reason='',attention=0
 const pose=v=>carrier('P02',v,clothAt(v),stance(v))
 function mounted(vector){
  const q=pose(vector)
  m.deform(q)
  return anchors(m,contacts,q,bind,weights)
 }
 gate.aim=(mark,vector,target,pos)=>{
  if(!gate.state().active||mark.mode==='listen')return
  const q=pose(vector)
  const covers=anchors(m,contacts,q,bind,weights).covers
  const book=frame(covers,bind.P02[0]*Math.hypot(q.a,q.b))
  gate.guide(mark,target,pos,book.project,paper(gesture(gate.time).progress).corner)
 }
 sim.event('study');v=sim.advance(0)
 function step(n=1){
  if(!Number.isInteger(n)||n<0)throw RangeError(n)
  if(gate.state().paused||reason)return
  for(let i=0;i<n;i++)v=sim.advance(++elapsed/hz)
 }
 function status(){
  return {...gate.state(),elapsed,reason,mark:sim.state().bookmark,vector:v.slice(),attention}
 }
 function view(){
  const s=status(),b=mounted(v),t=s.active||s.committed?gate.time:0
  return {...s,shape:solve(t,b)}
 }
 function event(name,id){
  if(reason||id!==undefined&&!gate.valid(id))return false
  if(name==='exit'||name==='pose'){
   reason=name;gate.stop();sim.event(name==='pose'?'embrace':'auto')
   return true
  }
  if(name==='pause'||name==='play'){gate.pause(name==='pause');return true}
  if(gate.state().paused)return false
  if(name==='cancel')return gate.cancel(sim.state().bookmark)
  if(name==='retry')return gate.retry()
  if(name!=='call'&&name!=='interrupt')throw RangeError(name)
  attention=gate.call()
  sim.event(name==='call'?'recall':'interrupt')
  return attention
 }
 function until(predicate,limit=90*hz){
  for(let i=0;i<=limit;i++){
   if(predicate(status()))return
   if(i<limit)step()
  }
  throw Error('unreached trial state '+JSON.stringify(status()))
 }
 return {step,status,view,event,until,log:gate.log,mesh:()=>m}
}
