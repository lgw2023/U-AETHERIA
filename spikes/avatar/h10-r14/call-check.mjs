import fs from 'node:fs'
import assert from 'node:assert/strict'
import {pageScene} from './page-scene.mjs'
import {rig,carrier} from './binding.mjs'
import {stance} from './stance.mjs'
import {clothAt} from './cloth.mjs'
import {closePose} from './close-pose.mjs'
const read=f=>JSON.parse(fs.readFileSync(f))
const source=read('contacts.json').P02
const rigs={};for(const key of ['P02','P03'])rigs[key]=rig(key,read('rig/'+key+'/layers.json'))
const score={at:()=>Array(17).fill(0)}
const probe=process.argv.includes('--probe')
const results=[]
for(const seed of (probe?[93]:[93,36,208,411,575,726])){
 const s=pageScene(score,seed,source)
 s.event(seed%2?'study':'turnPage')
 const at=seed%2?6:seed===36?5.8:3.1
 s.advance(at);s.event('call')
 if(seed%2===0){s.advance(at+1.2);s.event('call')}
 s.advance(at+12)
 const start=s.state().closure.at
 assert(s.state().closure.done&&s.state().closure.heard)
 const replay=pageScene(score,seed,source)
 replay.event(seed%2?'study':'turnPage')
 replay.advance(at);replay.event('call')
 if(seed%2===0){replay.advance(at+1.2);replay.event('call')}
 const peaks={},steps={},area={flat:[100,0],board:[100,0]}
 let prev
 for(let i=0;i<=330;i++){
  if(seed===411&&[147,192].includes(i))replay.event('call')
  const v=replay.advance((start+2*i)/120)
  assert.equal(v.close,i/60)
  for(const [k,m] of Object.entries(rigs))m.deform(m.state=carrier(k,v,clothAt(v),stance(v)))
  const a=closePose(rigs,v.close)
  for(const [k,m] of Object.entries(rigs)){
   const open=k==='P02',f=open?'p':'q',p=a[f],z=a.z,r=m.rest
   if(!i&&open||i===330&&!open)assert.deepEqual(p,m.pos)
   let offset=0
   for(const b of m.ranges){
    const wing=open&&(b.group==='BL'||b.group==='TL')
    const name=open?b.group:k+b.group
    const last=offset+6*b.nx*b.ny
    const visible=open?(b.group==='La'||b.group==='Lc'?a.L:b.group==='Ra'||b.group==='Rc'?a.R:b.group.startsWith('L')||b.group==='TL'?a.kL:b.group.startsWith('R')||b.group==='TR'?a.kR:a.B)<1:
     (b.group==='La'||b.group==='Lc'?a.L:b.group==='Ra'||b.group==='Rc'?a.R:b.group.startsWith('L')?a.kL:b.group.startsWith('R')?a.kR:a.B)>0
    if(!visible){offset=last;continue}
    if(prev){
     let value=0
     for(let j=b.from;j<b.end;j++)value=Math.max(value,Math.abs(p[2*j]-prev[f][2*j]),Math.abs(p[2*j+1]-prev[f][2*j+1]),wing?Math.abs(z[j]-prev.z[j]):0)
     if(!(value<=steps[name])){steps[name]=value;peaks[name]=i}
    }
    const range=wing?area.board:area.flat
    for(;offset<last;offset+=3){
     const A=m.faces[offset],B=m.faces[offset+1],C=m.faces[offset+2]
     const ux=p[2*B]-p[2*A],uy=p[2*B+1]-p[2*A+1],vx=p[2*C]-p[2*A],vy=p[2*C+1]-p[2*A+1]
     const ref=(r[7*B]-r[7*A])*(r[7*C+1]-r[7*A+1])-(r[7*C]-r[7*A])*(r[7*B+1]-r[7*A+1])
     const cross=ux*vy-uy*vx
     if(cross<=0)throw Error('orientation '+name+' '+i)
     const uz=z[B]-z[A],vz=z[C]-z[A]
     const value=(wing?Math.hypot(uy*vz-uz*vy,uz*vx-ux*vz,cross):cross)/ref
     range[0]=Math.min(range[0],value);range[1]=Math.max(range[1],value)
    }
   }
  }
  if(prev&&a.patch>0&&a.B<1){
   for(let j=0;j<a.foil.length;j+=4){
    const d=Math.max(Math.abs(a.foil[j]-prev.foil[j]),Math.abs(a.foil[j+1]-prev.foil[j+1]))
    if(d>(steps.foil??0)){steps.foil=d;peaks.foil=i}
    if(j%12)continue
    const p=a.foil
    const det=(p[j+4]-p[j])*(p[j+9]-p[j+1])-(p[j+5]-p[j+1])*(p[j+8]-p[j])
    const ratio=det/(36*32*2.2**2)
    area.flat[0]=Math.min(area.flat[0],ratio)
    area.flat[1]=Math.max(area.flat[1],ratio)
   }
  }
  prev=a
 }
 assert(replay.state().closure.done&&!replay.state().bookmark)
 replay.retire()
 s.retire()
 const sorted=Object.entries(steps).sort((a,b)=>b[1]-a[1])
 console.log(seed,area,sorted.slice(0,6).map(([name,x])=>[name,x,peaks[name]]))
 results.push({seed,area,steps,peaks})
}
if(!probe)fs.writeFileSync('logs/call-rig.json',JSON.stringify(results,null,2))
for(const {area,steps} of results){
 for(const [lo,hi] of Object.values(area))assert(lo>=.55&&hi<=1.55)
 assert(Math.max(...Object.values(steps))<2.5)
}
