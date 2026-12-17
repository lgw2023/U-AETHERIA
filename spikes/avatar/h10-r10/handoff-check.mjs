// Counterfactual only. How long would a second supporting contact have to last?
import fs from 'node:fs'
import assert from 'node:assert/strict'
import {landscape,flight} from './flight.mjs'
import {gesture,times,paper,add,height} from './folio.mjs'
import './lab-data.js'
const sim=Lab.create()
sim.until(s=>s.active)
const book=sim.view().shape.book
const trials=[]
for(const opts of [{},{bank:-15},{bank:15},{sheetMM:.07},{sheetMM:.14},{incline:25}]){
 const scene=landscape(opts),rows=[]
 let first=null,bounded=null
 for(let tick=Math.ceil(times.release*120);tick<Math.floor(times.land*120);tick++){
  const t=tick/120
  const result=flight({...opts,releaseTime:t},scene)
  const {p0,rate,seconds,firstCross}=result
  const tip=paper(p0).corner
  const record={tick,t,p0,rate,x:tip[0],seconds,firstCross,result:result.result}
  if(result.result==='left'&&!bounded){
   // A failing corner alone rejects the interval. Check the entire
   // sheet for every candidate which survives this cheaper test.
   let last=book.project(tip),reject=false
   for(let i=4;first&&i<result.rows.length+4;i+=4){
    const p=result.rows[Math.min(i,result.rows.length-1)][1]
    const q=book.project(paper(p).corner)
    if(q.some((x,j)=>Math.abs(x-last[j])>=2.5)){reject=true;break}
    last=q
   }
   if(reject){rows.push(record);continue}
   let peak=0,prev
   for(let i=0;i<result.rows.length+4;i+=4){
    const row=result.rows[Math.min(i,result.rows.length-1)]
    const sheet=paper(row[1])
    const coords=[sheet.mid,...sheet.sides].flatMap(edge=>edge.flatMap(v=>[book.project(v),book.project(add(v,[0,height,0]))])).flat()
    if(prev)for(let j=0;j<coords.length;j++)peak=Math.max(peak,Math.abs(coords[j]-prev[j]))
    prev=coords
   }
   first??={...record,peak,at60Hz:peak<2.5}
   if(peak<2.5)bounded={...record,peak}
  }
  rows.push(record)
 }
 assert(first&&rows[0].result==='right')
 assert(bounded&&bounded.t>first.t)
 trials.push({opts,first,bounded,rows})
}
fs.writeFileSync('logs/handoff.raw.json',JSON.stringify(trials))
fs.writeFileSync('logs/handoff.json',JSON.stringify(trials.map(({rows,...r})=>r),null,2))
console.table(trials.map(({first:f,bounded:b})=>[f.t,f.p0,f.x,f.seconds,f.peak,b.t,b.peak]))
