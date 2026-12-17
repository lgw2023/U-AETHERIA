// Continuous broad and narrow phase in the same xyz space as the depth pass.
// For linear interpolation the maximum pairwise relative vertex speed bounds
// changes of distance between any two convex combinations on this interval.
import assert from 'node:assert/strict'
import fs from 'node:fs'
import './lab-data.js'
import {panels,segments,hit} from './clearance.mjs'
import {sub,add,mul,cross,mix,clamp,height,times} from './folio.mjs'
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
const mag=a=>Math.sqrt(dot(a,a))
function point(p,a,b){
 const d=sub(b,a),q=sub(p,a)
 return mag(sub(q,mul(d,clamp(dot(q,d)/(dot(d,d)||1)))))
}
function edges([a,b],[c,d]){
 const e=sub(b,a),f=sub(d,c),g=sub(a,c)
 const x=dot(e,e),y=dot(f,f),z=dot(e,f),u=dot(e,g),v=dot(f,g),det=x*y-z*z
 if(det>1e-12){
  const s=(v*z-u*y)/det,t=(v*x-u*z)/det
  if(s>=0&&s<=1&&t>=0&&t<=1)return mag(sub(mix(a,b,s),mix(c,d,t)))
 }
 return Math.min(point(a,c,d),point(b,c,d),point(c,a,b),point(d,a,b))
}
function distance(line,tri){
 if(hit(tri,...line))return 0
 const [a,b,c]=tri,n=cross(sub(b,a),sub(c,a))
 let d=Infinity
 const border=[[a,b],[b,c],[c,a]]
 for(const p of line)if(mag(n)>1e-10&&border.every(([u,v])=>dot(n,cross(sub(v,u),sub(p,u)))>=0))
  d=Math.min(d,Math.abs(dot(sub(p,a),n))/mag(n))
 for(const pair of border)d=Math.min(d,edges(line,pair))
 return d
}
const box=(a,b)=>{
 const p=a.concat(b)
 return [0,1,2].flatMap(i=>[Math.min(...p.map(q=>q[i])),Math.max(...p.map(q=>q[i]))])
}
function sweep(a,b,c,d,r,level=0){
 const mid=(p,q)=>p.map((x,i)=>mix(x,q[i],.5))
 const l=mid(a,b),f=mid(c,d),gap=distance(l,f)-r
 if(gap < -1e-7)return -1
 let rate=0
 for(let i=0;i<a.length;i++)for(let j=0;j<c.length;j++)
  rate=Math.max(rate,mag(sub(sub(b[i],a[i]),sub(d[j],c[j]))))
 if(gap>rate/2+1e-7)return 1
 if(level>=7)return 0
 return Math.min(sweep(a,l,c,f,r,level+1),sweep(l,b,f,d,r,level+1))
}
const tri=[[0,0,0],[4,0,0],[0,4,0]],ray=z=>[[1,1,z],[1,1,z]]
assert.equal(sweep(ray(-1),ray(3),tri,tri,.1),-1)
assert.equal(sweep(ray(1),ray(3),tri,tri,.1),1)
assert.equal(sweep(ray(1),ray(1),tri,tri,1),0)
assert.equal(distance([[-1,1,-1],[-1,1,1]],tri),1)
function snapshot(s){
 const lines=segments(s),faces=panels(s.book),radii={}
 for(const [k,r] of Object.entries({base0:5,wrap:4,tip0:4,base1:5,tip1:4,other0:5,other1:5,other2:5}))radii[k]=r
 s.pads.forEach((p,i)=>{lines['pad'+i]=[p,p];radii['pad'+i]=s.padRadius*s.book.scale})
 const sides=s.page.sides.map((row,k)=>row.map((p,i)=>[s.book.project(p),s.book.project(s.page.foot.sides[k][i])]))
 function quad([a,b],[c,d]){faces.push([a,b,c],[c,b,d])}
 // Rim triangles use the renderer's other diagonal. They cease to be
 // coplanar once the two corners follow independent sections.
 function rim([a,b],[c,d]){faces.push([a,b,d],[d,c,a])}
 for(let i=1;i<sides[0].length;i++){
  for(const row of sides)quad(row[i-1],row[i])
  for(const j of [0,1])rim(...sides.map(row=>[row[i-1][j],row[i][j]]))
 }
 for(const i of [0,sides[0].length-1])rim(...sides.map(row=>row[i]))
 return {lines,radii,faces}
}
function run({seed=93,policy='settle',at,cancel=false}){
 const sim=Lab.create({seed,policy})
 sim.until(s=>s.active)
 let prev,intervals=0,pairs=0,near=0
 const issues={}
 for(let n=0;n<2500;n++){
  if(at!==null&&n===Math.round(at*60)){
   sim.event('call')
   if(cancel)assert(sim.event('cancel'))
  }else if(at!==null&&!cancel&&n===Math.round(at*60)+108)sim.event('call')
  const state=sim.view(),s=state.shape,now=snapshot(s)
  if(prev){
   intervals++
   const boxes=now.faces.map((f,j)=>box(f,prev.faces[j]))
   for(const k in now.radii){
    const a=prev.lines[k],b=now.lines[k],p=box(a,b),r=Math.max(prev.radii[k],now.radii[k])
    const results=[1,1]
    for(let j=0;j<boxes.length;j++){
     pairs++
     const i=+(j>=6),q=boxes[j]
     if(results[i]<0||p[0]>q[1]+r||p[1]<q[0]-r||p[2]>q[3]+r||p[3]<q[2]-r||p[4]>q[5]+r||p[5]<q[4]-r)continue
     near++
     results[i]=Math.min(results[i],sweep(a,b,prev.faces[j],now.faces[j],r))
    }
    results.forEach((v,i)=>{
     if(v===1)return
     const key=[i?'leaf':'cover',k,v<0?'overlap':'uncertain'].join('/')
     const list=issues[key]??=[]
     if(list.at(-1)?.[1]===n-1)list.at(-1)[1]=n
     else list.push([n,n])
    })
   }
  }
  prev=now
  if(!state.active)break
  sim.step(2)
 }
 assert(!sim.status().active)
 assert.equal(sim.status().count,Number(!cancel||at>times.release))
 return {seed,policy,at,cancel,intervals,pairs,near,issues,clear:!Object.keys(issues).length}
}
const tracks=process.argv.includes("--probe")?{runs:[{at:null}],cancel:[]}:JSON.parse(fs.readFileSync('logs/trial.json'))
const report=[...tracks.runs,...tracks.cancel.map(x=>({...x,cancel:true}))].map(run)
fs.writeFileSync('logs/swept.json',JSON.stringify(report,null,2))
console.log(report)

if(!process.argv.includes('--probe'))assert(report.length===26&&report.every(t=>t.clear),'sweep failure')
