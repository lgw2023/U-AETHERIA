import fs from 'node:fs'
import assert from 'node:assert/strict'
import {flight,landscape} from './flight.mjs'
import {width,depth,frame,paper,solvePath,gesture,times,keys,sub,norm} from './folio.mjs'
import './lab-data.js'
const contact=JSON.parse(fs.readFileSync('contacts.json')).P02
const b=frame(contact.covers,1)
const sim=Lab.create();sim.until(s=>s.active)
b.hands=sim.view().shape.book.hands
const [x,y]=JSON.parse(fs.readFileSync('release/measure.json')).tip
const z=(426.5-y-(x-636.5)*16/257)*depth/(32.5+5*16/257)
const chord=Math.hypot(x-636.5+5*z/depth,z)
assert(chord>width)
const state=solvePath(1.704,b)
const observed=[[x,y],[729,353],[737,365],[754,456],[770,424]]
const error=[state.corner,state.pads[1],state.pads[0],state.wrist,state.palm].map((v,i)=>norm(sub(v.slice(0,2),observed[i])))
let edge,spine,foot
for(let t=times.sweep;t<=times.land;t+=1/1200){
 const p=paper(gesture(t).progress)
 if(!edge&&b.project(p.corner)[0]<=b.spine[0][0])edge=t
 if(!foot&&p.foot.corner[0]<=0)foot=t
 if(!spine&&p.corner[0]<=0)spine=t
}
const tests=[{}, {incline:25},{bank:15},{bank:-15},{sheetMM:.07},{sheetMM:.14},{modulusMPa:900},{friction:.00002},{drag:1.2},{impulse:6},{impulse:12}]
const cases=tests.map(o=>flight(o))
const model=landscape()
let low=0,high=cases[0].result==='left'?0:16
assert.equal(flight({impulse:high},model).result,'left')
for(let i=0;high&&i<20;i++){
 const m=(low+high)/2
 if(flight({impulse:m},model).result==='left')high=m
 else low=m
}
assert(cases.some(x=>x.result==='right')&&cases.some(x=>x.result==='left'))
assert(cases.every(x=>Number.isFinite(x.peakDrift)&&x.peakDrift<.00015))
assert(edge<spine&&spine<foot&&foot<times.release)
assert(cases[0].result==='left')
assert(flight({releaseTime:times.sweep},model).result==='right')
const report={width,chord,fitted:[state.corner,state.pads[1],state.pads[0],state.wrist,state.palm].map(p=>p.slice(0,2)),observed,error,edge,spine,foot,criticalExtraRate:high,cases:cases.map(({rows,...rest})=>rest)}
fs.writeFileSync('logs/flight.json',JSON.stringify(report,null,2))
fs.writeFileSync('logs/flight.raw.json',JSON.stringify(cases))
console.table(report.cases.map(x=>[x.initial,x.barrier,x.peakDrift,x.result,x.seconds]))
console.log({width,chord,error,edge,spine,high})
fs.writeFileSync('flight-data.js','const scenarios='+JSON.stringify(cases)+',fitted='+JSON.stringify(report.fitted)+';\n')
