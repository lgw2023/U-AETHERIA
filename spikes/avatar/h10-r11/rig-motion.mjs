// Check the 23-layer carrier separately from the unpainted moving hand.
// Trial.view has already deformed the P02 rig using the live pose WeakMaps.
import fs from 'node:fs'
import assert from 'node:assert/strict'
import './lab-data.js'
const {times,norm,sub}=Lab
const stats=[]
for(const policy of ['hold','settle'])for(const at of [null,times.sweep,times.return+.07]){
 const sim=Lab.create({policy})
 sim.until(s=>s.active)
 let prev,ref,initial
 const m={policy,at,frames:0,min:Infinity,max:0,step:0,wrist:0,anchor:0}
 for(let i=0;i<2100;i++){
  if(at!==null&&(i===Math.round(at*60)||i===Math.round(at*60)+108))sim.event('call')
  const state=sim.view()
  const {pos:p,faces:f}=sim.mesh()
  assert.equal(sim.mesh().ranges.length,23)
  const {hands}=state.shape.book
  m.triangles=f.length/3
  if(!ref){
   ref=new Float64Array(f.length/3)
   initial=hands.map(h=>norm(sub(h.wrist,h.cuff)))
  }
  for(const [j,h] of hands.entries()){
   m.wrist=Math.max(m.wrist,Math.abs(norm(sub(h.wrist,h.cuff))-initial[j]))
   h.tips.forEach((v,k)=>m.anchor=Math.max(m.anchor,norm(sub(v,h.targets[k]))))
  }
  for(let j=0;j<f.length;j+=3){
   const a=f[j]*2,b=f[j+1]*2,c=f[j+2]*2
   const area=(p[b]-p[a])*(p[c+1]-p[a+1])-(p[c]-p[a])*(p[b+1]-p[a+1])
   assert(area>0)
   if(!i)ref[j/3]=area
   m.min=Math.min(m.min,area/ref[j/3]);m.max=Math.max(m.max,area/ref[j/3])
  }
  if(prev)for(let j=0;j<p.length;j++)m.step=Math.max(m.step,Math.abs(p[j]-prev[j]))
  prev??=p.slice();prev.set(p);m.frames++
  if(!state.active&&state.mark.fix>=73)break
  sim.step(2)
 }
 assert(!sim.status().active&&sim.status().count===1&&sim.status().mark.fix>=73)
 assert(m.min>=.55&&m.max<=1.55&&m.step<2.5&&m.wrist<1.5&&m.anchor<.1,JSON.stringify(m))
 stats.push(m)
}
console.log(stats)
fs.writeFileSync('logs/rig-motion.json',JSON.stringify(stats,null,2))
