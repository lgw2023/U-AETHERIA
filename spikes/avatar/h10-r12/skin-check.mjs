import fs from 'node:fs'
import assert from 'node:assert/strict'
import {pageScene} from './page-scene.mjs'
import {layout} from './page-paint.mjs'
import {rig,carrier} from './binding.mjs'
import {stance} from './stance.mjs'
import {clothAt} from './cloth.mjs'
import {times} from './folio.mjs'
const source=JSON.parse(fs.readFileSync('contacts.json')).P02
const layers=JSON.parse(fs.readFileSync('rig/P02/layers.json'))
const speed={},peaks={}
function check(seed,policy,at,cancel=false){
 const a=pageScene({at:()=>Array(17).fill(0)},seed,source,policy),m=rig('P02',layers)
 a.event('study')
 let t=0,v=a.advance(0)
 while(!a.state().leaf.active&&t<90)v=a.advance(t+=1/120)
 let last,frames=0,min=Infinity,max=-Infinity,grip=0,wrist=0,bind
 for(let i=0;i<1800;i++){
  if(at!==null&&(i===Math.round(at*60)||!cancel&&i===Math.round(at*60)+108)){
   a.event('recall')
   if(cancel)a.event('withdraw')
  }
  v=a.advance(t+i/60)
  const state=a.state(),q=carrier('P02',v,clothAt(v),stance(v))
  m.deform(q)
  const d=layout(m,q,v.leaf??0,source),g=d.g
  const note=(k,x)=>{
   if((speed[k]??0)<x){speed[k]=x;peaks[k]=[i,g.t,g.reach,policy,at,seed,cancel]}
  }
  const p=d.extra
  for(const {name,start,count} of d.triangles){
   if(name==='leaf'&&(g.progress<=0||g.progress>=1)||name!=='foil'&&name!=='leaf'&&!d.lift)continue
   for(let j=4*start;j<4*(start+count);j+=12){
    if(name!=='leaf'){
     const area=(p[j+4]-p[j])*(p[j+9]-p[j+1])-(p[j+5]-p[j+1])*(p[j+8]-p[j])
     const ref=((p[j+6]-p[j+2])*(p[j+11]-p[j+3])-(p[j+7]-p[j+3])*(p[j+10]-p[j+2]))*(1024*2.2)**2
     min=Math.min(min,area/ref);max=Math.max(max,area/ref)
    }
    if(!last)continue
    for(let k=j;k<j+12;k+=4){
     const id=name==='leaf'&&g.progress>=.5!== (last.g.progress>=.5)?4*start+4*count-24-(Math.floor((k-4*start)/24))*24+(k-4*start)%24:k
     note(name+'X',Math.abs(p[k]-last.extra[id]))
     note(name+'Y',Math.abs(p[k+1]-last.extra[id+1]))
    }
   }
  }
  if(last)for(const r of m.ranges){
   const right=r.group[0]==='R'||r.group==='TR'
   if(right&&d.lift===1&&last.lift===1)continue
   const area=(p,a,b,c)=>(p[b]-p[a])*(p[c+1]-p[a+1])-(p[c]-p[a])*(p[b+1]-p[a+1])
   for(let j=0;j<r.ny;j++)for(let k=0;k<r.nx;k++){
    const a=2*(r.from+j*(1+r.nx)+k),b=a+2*(1+r.nx)
    for(const ids of [[a,a+2,b],[b,a+2,b+2]]){
     const f=area(d.rest,...ids)/area(m.rest,...ids.map(i=>i*3.5))
     min=Math.min(min,f);max=Math.max(max,f)
    }
   }
   for(let j=2*r.from;j<2*r.end;j+=2){
    note(right?'restX':'bookX',Math.abs(d.rest[j]-last.rest[j]))
    note(right?'restY':'bookY',Math.abs(d.rest[j+1]-last.rest[j+1]))
   }
  }
  if(g.push===1)grip=Math.max(grip,Math.hypot(...d.contact.map((x,j)=>x-d.tip[j])))
  if(d.lift){
   const gap=Math.hypot(...d.wrist.map((x,j)=>x-d.cuff[j]))
   if(last?.lift)wrist=Math.max(wrist,Math.abs(gap-bind))
   bind=gap
  }
  last=d;frames++
  if(!state.leaf.active)break
 }
 return {seed,policy,at,cancel,frames,min,max,grip,wrist,count:a.state().leaf.count}
}
const fast=process.argv.includes('--probe')
const tests=fast?[{seed:93,policy:'settle',at:null}]:JSON.parse(fs.readFileSync(process.argv.includes('--pilot')?'logs/pilot/seed-tracks.json':'logs/swept.json'))
const rows=tests.map(({seed,policy,at,cancel})=>check(seed,policy,at,cancel))
console.log(rows[0],speed,peaks)
if(!fast){
 fs.writeFileSync('logs/skin.json',JSON.stringify({rows,speed,peaks},null,2))
 assert(rows.length===26&&rows.every(x=>x.min>=.55&&x.max<=1.55&&x.grip<.1&&x.wrist<1.5))
 assert(Math.max(...Object.values(speed))<2.5)
}
