import {locations} from "./folio.mjs"
import assert from 'node:assert/strict'
import fs from 'node:fs'
import './lab-data.js'
import {ticks} from './timing.mjs'
import {pathTime,pathAt} from './schedule.mjs'
import {strips,landmark,limit,solvePath,solve,frame,gesture,paper,keys,times,height,mul,add,sub,norm} from './folio.mjs'
import {contact,wristMark,palmMark,fingerMarks} from './calibration.mjs'
import {segments} from './clearance.mjs'
const contacts=JSON.parse(fs.readFileSync('contacts.json')).P02
const fixed=frame(contacts.covers,1)
const sim=Lab.create();sim.until(s=>s.active)
const book=sim.view().shape.book
const {Lab:old}=await (async()=>{
 const name='../QIGUANG-H10-READ-R12/lab-data.js'
 const current=globalThis.Lab
 await import(name)
 const Lab=globalThis.Lab
 globalThis.Lab=current
 return {Lab}
})()
assert.equal(ticks[0],0)
let maxAngle=0
for(let i=1;i<ticks.length;i++){
 assert(ticks[i]>ticks[i-1])
 const t=(ticks[i]+ticks[i-1])/240
 assert(Math.abs(t-pathTime(pathAt(t)))<1e-9)
 const p=paper(gesture(t).progress)
 maxAngle=Math.max(maxAngle,...p.angles.map(Math.abs),...p.foot.angles.map(Math.abs))
}
assert(maxAngle<=limit+1e-9,maxAngle)
const point=1.48+.025+.95*landmark
const test=solvePath(point,{...fixed,hands:book.hands})
const residual=[test.corner,test.wrist,test.palm,...test.other].map((p,i)=>norm(sub(p.slice(0,2),[contact,wristMark,palmMark,...fingerMarks][i])))
assert(Math.max(...residual)<1e-6)
const oldSim=old.create()
oldSim.until(s=>s.active)
const reference=oldSim.view().shape.book
assert.deepEqual(reference.covers,book.covers)
function measure(model,b,duration){
 const frames=Math.round(60*duration)
 const ratios={sheet:0,hand:0}
 const rate=[],delta=[]
 let last,prev,peak=0,above=0,acceleration=0,time,arc=0
 for(let j=0;j<=frames;j++){
  const t=j*model.times.read/frames,s=model.solve(t,b)
  const coords=(s.page.foot?locations(s.page).map(b.project):[s.page.mid,...s.page.sides].flatMap(row=>row.flatMap(q=>[b.project(q),b.project(add(q,[0,height,0]))]))).flat()
  const v=coords.concat(Object.values(segments(s)).flat(2))
  if(last){
   const diff=v.map((x,i)=>x-last[i])
   const d=Math.max(...diff.map(Math.abs))
   for(const [k,x] of [['sheet',diff.slice(0,coords.length)],['hand',diff.slice(coords.length)]]){
    ratios[k]=Math.max(ratios[k],...x.map(Math.abs))
   }
   if(d>peak){peak=d;time=j/60}
   if(d>=2.5)above++
   arc+=d
   rate.push(d)
   if(prev){
    const change=Math.max(...diff.map((x,i)=>Math.abs(x-prev[i])))
    delta.push(change)
    acceleration=Math.max(acceleration,change)
   }
   prev=diff
  }
  last=v
 }
 return {frames,duration:frames/60,peak,time,above,ratios,arc,acceleration,rate,delta}
}
const tracks={baseline:measure(old,reference,old.times.read),uniform:measure(old,reference,times.read),candidate:measure(Lab,book,times.read)}
const stages=Object.fromEntries(Object.keys(keys).map(k=>[k,[old.times[k],times[k]]]))
assert(tracks.baseline.frames===511)
assert(!tracks.candidate.above)
const reduction=1-tracks.candidate.frames/tracks.baseline.frames
const out={reduction,stages,landmark,contactTime:pathTime(point),residual,maxAngle}
for(const [name,{rate,delta,...rest}] of Object.entries(tracks))out[name]=rest
fs.writeFileSync('logs/tempo.json',JSON.stringify(out,null,2))
fs.writeFileSync('logs/tempo.raw.json',JSON.stringify(tracks))
console.log(out)
