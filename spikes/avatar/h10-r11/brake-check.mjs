// Inverse energy budget. Do not mistake a damped motion target for measured
// material properties. Positive post-release work would require another push.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {landscape,flight,standard} from './flight.mjs'
import {gesture,times,paper,locations,sub,norm,limit} from './folio.mjs'
import './lab-data.js'
const model=landscape(),raw=flight({},model)
const sim=Lab.create();sim.until(s=>s.active)
const book=sim.view().shape.book
function speed(samples){
 let peak=0,previous
 for(const p of samples){
  const xyz=locations(paper(p)).map(book.project).flat()
  if(previous)for(let i=0;i<xyz.length;i++)peak=Math.max(peak,Math.abs(xyz[i]-previous[i]))
  previous=xyz
 }
 return peak
}
const unbraked=raw.rows.filter((r,i)=>!(i%4)||i===raw.rows.length-1).map(r=>r[1])
const start=Math.ceil(times.release*120),end=Math.round(times.land*120)
let work=0,assist=0,drag=0,prev,rows=[]
for(let i=start;i<=end;i++){
 const progress=n=>gesture(n/120).progress
 const p=progress(i),rate=(progress(i+1)-progress(i-1))*60
 const {M,U}=model.at(p)
 const kinetic=.5*M*rate**2,E=U+kinetic
 if(prev){
  const passive=standard.friction*2*limit*(p-prev.p)+standard.drag*M*rate**2/120
  const brake=prev.E-E-passive
  work+=Math.max(0,brake);assist+=Math.max(0,-brake);drag+=passive
  rows.push({tick:i,p,E,rate,brake,passive})
 }
 prev={E,p}
}
const early=rows.slice(0,30),late=rows.slice(-12)
const stats={start,end,rawPeak:speed(unbraked),brakedPeak:speed(rows.filter(r=>!(r.tick%2)).map(r=>r.p)),
 earlyPeak:Math.max(...early.map(r=>r.rate)),approach:late[0].rate,final:late.at(-1).rate,work,assist,drag,
 seconds:(end-start)/120,rawSeconds:raw.seconds,side:raw.result}
fs.writeFileSync('logs/brake.json',JSON.stringify(stats,null,2))
fs.writeFileSync('logs/brake.raw.json',JSON.stringify(rows))
console.log(stats)
assert(raw.result==='left'&&stats.brakedPeak<2.5&&stats.rawPeak>2.5)
assert(stats.final<.01&&stats.approach>stats.final&&work>0)
assert(assist<work*.001)
