import assert from 'node:assert/strict'
import fs from 'node:fs'
import './lab-data.js'
import {hit,segments,panels,paperTriangles} from './clearance.mjs'
import {cursor} from './leaf-clock.mjs'
import {turns} from './turns.mjs'
const {create,add,sub,mul,norm,cross,strips,thickness,height,width,times}=Lab
const hz=120,round=t=>Math.round(t*hz)
const crossAt=Lab.pathTime(keysForCross())
function keysForCross(){return Lab.keys.lift+.5}
const gap=216
const stepped=t=>2*Math.round(t*60)
const flow={};recordIntro()
function recordIntro(){
 const a=create();a.until(s=>s.active)
 const {shape}=a.view(),b=shape.book
 const dx=Math.abs(b.covers[1][1][0]-b.covers[0][0][0])
 flow.cornerTravel=dx;flow.xOnlySeconds=dx/150
 flow.uniformFactor=1022/(times.read*hz)
 flow.times=times
 assert(times.read<1022/120&&times.land>times.lift+flow.xOnlySeconds)
}
const test=[[0,0,0],[1,0,0],[0,1,0]]
assert(hit(test,[.2,.2,1],[.2,.2,-1]))
assert(!hit(test,[.8,.8,1],[.8,.8,-1]))
assert(!hit(test,[.2,.2,1],[.2,.2,0]))
const record={flow,source:fs.readFileSync('logs/runtime.sha256','utf8').split('\n').find(x=>x.endsWith('reader.mjs')),
 collisions:{cover:0,page:0,segments:0,first:[]},runs:[],peaks:{},maxima:{},metrics:{minRatio:Infinity,maxRatio:0,minAbsProjection:Infinity,positive:0,negative:0,frames:0,grips:0}}
const {metrics,peaks,maxima}=record
function peak(key,value,t){
 assert(Number.isFinite(value),key)
 if(!(key in maxima)||maxima[key]<value){maxima[key]=value;peaks[key]=t}
}
function verifyEntry(seed){
 const a=create({seed}),b=turns({at:()=>Array(17).fill(0)},seed)
 b.event('study')
 for(let i=1;i<120*90;i++){
  a.step()
  const s=a.status(),v=b.advance(i/120)
  if(s.active){
   assert.equal(s.mark.line,8);assert.equal(s.mark.remaining,1)
   assert.equal(b.state().bookmark.line,9)
   return i
  }
  if(i%23===0){
   assert.deepEqual(s.mark,b.state().bookmark)
   assert.deepEqual(s.vector,v.slice())
  }
 }
 throw Error('never reached a page end')
}
record.startTicks=[1,93,804,917].map(verifyEntry)
function check3D(s,t){
 const {page,g,pads,localPads,corner,padRadius,book,wrist,cuff,shoulder,elbow,support}=s
 metrics.frames++
 peak('load',Math.abs(g.load[0]+g.load[1]-1),t)
 if(t>=times.reach&&t<=times.settle)assert.equal(g.load[0],1)
 for(let i=0;i<2;i++){
  const h=book.hands[i]
  h.tips.forEach((p,j)=>peak('anchor',norm(sub(p,h.targets[j])),t))
  if(!i)h.tips.forEach((p,j)=>peak('support',norm(sub(p,support[j])),t))
 }
 peak('upperArm',Math.abs(norm(sub(elbow,shoulder))-510),t)
 peak('forearm',Math.abs(norm(sub(elbow,wrist))-425),t)
 peak('cuffAttachment',Math.abs(norm(sub(wrist,cuff))-norm(sub(book.hands[1].wrist,book.hands[1].cuff))),t)
 let length=0
 const {project}=book
 const projected=[],floor=[0,height,0]
 for(const [i,p] of page.mid.entries()){
  const f=page.foot
  const top=project(p),bottom=project(f.mid[i])
  peak('footThickness',Math.abs(norm(sub(f.sides[0][i],f.sides[1][i]))-thickness),t)
  metrics.maxTwist=Math.max(metrics.maxTwist||0,norm(sub(add(p,floor),f.mid[i])))
  projected.push(top,bottom)
  for(const [j,face] of page.sides.entries())projected.push(project(face[i]),project(f.sides[j][i]))
  peak('thickness',Math.abs(norm(sub(page.sides[0][i],page.sides[1][i]))-thickness),t)
  if(!i){
   for(const [j,x] of [top,bottom].entries())peak('spine',norm(sub(x,[...book.spine[j],0])),t)
   continue
  }
  for(const [k,row] of [page.mid,...page.sides].entries()){
   const end=[f.mid,...f.sides][k]
   const a=row[i-1],b=row[i],c=end[i-1],d=end[i]
   if(!k)peak('lowerArcStep',Math.abs(norm(sub(d,c))-width/strips),t)
   const edge=sub(b,a)
   if(row===page.mid)length+=norm(edge)
   for(const normal of [cross(edge,sub(c,a)),cross(sub(d,b),sub(c,b))]){
    const dir=page.normals[i]
    assert(normal.reduce((n,x,j)=>n+x*dir[j],0)<0,'flipped material')
    const area=norm(normal),ratio=area/(height*width/strips)
    metrics.minRatio=Math.min(metrics.minRatio,ratio);metrics.maxRatio=Math.max(metrics.maxRatio,ratio)
    assert(area>0&&ratio>=.55&&ratio<=1.55)
   }
  }
  const dx=sub(top,project(page.mid[i-1])),dy=sub(bottom,top)
  const det=cross(dx,dy)[2]
  metrics.minAbsProjection=Math.min(metrics.minAbsProjection,Math.abs(det))
  if(det>0)metrics.positive++
  if(det<0)metrics.negative++
 }
 peak('length',Math.abs(length-width),t)
 if(g.progress===0||g.progress===1){
  const c=book.covers[g.progress===0?1:0]
  const pts=g.progress===0?[c[1],c[2]]:[c[0],c[3]]
  for(const [j,p] of pts.entries())peak('corner',norm(sub(p,project(add(page.corner,mul(floor,j))))),t)
 }
 if(g.grip===1){
  metrics.grips++
  for(let j=0;j<2;j++){
   const skin=add(localPads[j],mul(page.normals.at(-1),j?-padRadius:padRadius))
   const face=page.sides[j].at(-1)
   peak('pinch3D',book.scale*norm(sub(skin,face)),t)
   peak('pinchScreen',norm(sub(add(pads[j],sub(project(skin),project(localPads[j]))),project(face))),t)
  }
  peak('pinchCenter',norm(sub(s.center,corner)),t)
 }
 if(g.push===1){
  const skin=add(localPads[1],mul(s.padAxis,-padRadius))
  const face=add(s.base,mul(s.joint,thickness/2))
  peak('push3D',book.scale*norm(sub(skin,face)),t)
  peak('pushScreen',norm(sub(add(pads[1],sub(project(skin),project(localPads[1]))),project(face))),t)
  if(page.corner[0]<0)metrics.over=(metrics.over||0)+1
 }
 const {collisions}=record
 const surfaces={cover:panels(book),page:paperTriangles(s)}
 for(const [key,line] of Object.entries(segments(s))){
  collisions.segments++
  for(const [layer,tris] of Object.entries(surfaces)){
   if(tris.some(tri=>hit(tri,...line))){
    collisions[layer]++
    if(collisions.first.length<10)collisions.first.push([layer,key,t])
   }
  }
 }
 return {sheet:projected,pad:pads,joint:s.joints,wrist:[wrist],sleeve:[cuff,s.sleeve],arm:[elbow,shoulder],palm:[s.palm,...s.other],support}
}
function track(seed,policy,at){
 const sim=create({seed,policy})
 sim.until(s=>s.active)
 let last,cut,after,landAt,doneAt,firstCuff
 const entry=sim.status(),events=[]
 let elapsed=0
 const mark=cursor(entry.mark)
 for(;elapsed<35*hz;elapsed+=2){
  if(at!==null&&(elapsed===stepped(at)||elapsed===stepped(at)+gap)){
   const token=sim.event('call')
   events.push(token)
   if(cut)assert.equal(sim.event('interrupt',cut),false)
   cut=token
  }
  const state=sim.view(),{shape,tick,active,count}=state
  if(count&&!landAt){landAt=elapsed/hz;after=cursor(state.mark)}
  if(!active)doneAt=elapsed/hz
  const observed=cursor(state.mark)
  if(!active&&observed[5]===after[5]-1){
   assert.equal(state.mark.mode,"read")
   observed[5]++ // second 120 Hz substep may already be reading
  }
  assert.deepEqual(observed,count?after:mark)
  const t=tick/hz,points=check3D(shape,t)
  const cuff=norm(sub(shape.wrist,shape.cuff))
  firstCuff??=cuff
  peak('wristGap',Math.abs(cuff-firstCuff),t)
  if(last){
   for(const [key,list] of Object.entries(points)){
    list.forEach((p,i)=>{
     const d=sub(p,last[key][i]).map(Math.abs)
     peak('xy-'+key,Math.max(d[0],d[1]),[seed,policy,at,elapsed/hz,t,i])
     if(d.length===3)peak('depth-'+key,d[2],[seed,policy,at,elapsed/hz,t,i])
    })
   }
  }
  last=points
  if(!active){
   assert(norm(sub(shape.pads[1],shape.book.hands[1].tips[0].concat(-24)))<.1)
   break
  }
  if(elapsed===120){
   sim.event('pause');const hold=sim.status()
   sim.step(400);assert.deepEqual(sim.status(),hold);sim.event('play')
  }
  sim.step(2)
 }
 assert.equal(events.length,at===null?0:(stepped(at)+gap<=round(doneAt)?2:1))
 assert.equal(sim.status().count,1)
 assert.equal(sim.status().active,false)
 assert.equal(sim.log.filter(x=>x.kind==='land').length,1)
 assert.equal(after[0],9);assert.equal(after[1],0);assert.equal(after[3],mark[3]+1)
 sim.step(hz*8)
 assert(sim.status().mark.fix>after[3])
 record.runs.push({seed,policy,at,events,landAt,doneAt,mark,after})
}
track(93,'hold',null)
for(const policy of ['hold','settle'])for(const at of [.10,times.reach+.3,times.lift-.08,times.lift+.06,times.sweep,times.release,crossAt,times.land+.05])track(93,policy,at)
for(const seed of [1,804,917])track(seed,'settle',crossAt)
for(const name of ['exit','pose','cancel']){
 const a=create()
 a.until(s=>s.active);a.step(round(times.lift+.05))
 const old=a.event('call')
 a.event(name);assert(!a.event('call',old))
 a.step(4000);const s=a.status();assert.equal(s.count,0)
 if(name==='cancel'){
  assert(s.blocked&&s.mark.line===8);a.event('retry');a.until(s=>s.count===1)
 }else{
  assert(s.disposed&&!s.active&&!s.mark)
  a.step(5000);assert.deepEqual(a.status(),s)
 }
}
// Repeat the full collision and per-axis checks through reverse motion,
// including a cancel immediately before and after separation.
record.cancel=[]
for(const at of [times.reach+.22,times.pinch,times.lift+.2,times.release-.1,times.release+.04,times.land+.2]){
 const sim=create();sim.until(s=>s.active)
 let last
 for(let j=0;j<5000;j+=2){
  if(j===stepped(at)){
   const id=sim.event('call')
   assert(sim.event('cancel'));assert(!sim.event('interrupt',id));assert(!sim.event('cancel'))
  }
  const state=sim.view(),t=state.tick/hz
  const pts=check3D(state.shape,t)
  if(last)for(const [key,values] of Object.entries(pts))values.forEach((p,i)=>{
    const d=sub(p,last[key][i]).map(Math.abs)
    peak('xy-'+key,Math.max(d[0],d[1]),['cancel',at,j/hz,t,i])
    if(d.length===3)peak('depth-'+key,d[2],['cancel',at,j/hz,t,i])
  })
  last=pts
  if(!state.active)break
  sim.step(2)
 }
 const s=sim.status(),early=at<times.release
 assert(!s.active&&s.blocked===early&&s.count===Number(!early))
 assert.equal(s.mark.line,early?8:9)
 record.cancel.push({at,count:s.count,blocked:s.blocked})
}
const repeated=create()
repeated.until(s=>s.count===3,200*hz)
assert.deepEqual(repeated.log.filter(x=>x.kind==='land').map(x=>x.mark[0]),[8,17,26])
record.repeated=repeated.log
console.log({metrics,maxima,peaks})
fs.writeFileSync('logs/trial.json',JSON.stringify(record,null,2))
assert.equal(record.collisions.cover+record.collisions.page,0,JSON.stringify(record.collisions))
assert(metrics.positive>0&&metrics.negative>0&&metrics.grips>100)
assert(maxima.wristGap<1.5)
for(const [key,value] of Object.entries(maxima)){
 const bound=key.startsWith('xy-')?2.5:key.startsWith('depth-')?2.5:key==='wristGap'?1.5:.1
 assert(value<bound,key+' '+value)
}

assert(metrics.maxTwist>5&&metrics.over>0,'twist and support past centre')
