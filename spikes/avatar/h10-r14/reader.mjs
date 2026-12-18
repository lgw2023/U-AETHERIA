// A bookmark is a fixation on one projected spread. No text or page art is inferred.
import {carrier} from './binding.mjs'
import {clothAt} from './cloth.mjs'
import {stance} from './stance.mjs'

export function reader(hz,seed,gate){
 let rng=(seed^0x1ea7b00c)>>>0
 const rand=()=>((rng=Math.imul(rng,1664525)+1013904223>>>0)/4294967296)
 let line=0,index=0,fix=0,back=0,queue=[],remaining=0,action='',mode='settle',age=0
 let fixationAge=0
 let x=0,y=0,u=0,px=0,py=0,returns=0,calls=0
 function plan(){
  // Trace bands over both facing leaves. Pause on the spine crossing.
  const n=6+Math.floor(rand()*3),repeat=line%4===1||rand()<.16?2+Math.floor(rand()*(n-3)):-1
  const add=(i,x,a,d)=>queue.push([i,x,a,Math.round(d*hz)])
  let prev
  for(let i=0;i<n;i++){
   const x=.05+.9*(i+(rand()-.5)*.36)/(n-1)
   const end=i===n-1
   add(i,x,i===0&&line?'newline':end?'rest':'fix',end?.51+.33*rand():.23+.17*rand()+(i===n>>1?.09:0))
   if(i===repeat){
    add(i-1,prev,'reread',.32+.16*rand())
    add(i,x,'fix',.24+.13*rand())
   }
   prev=x
  }
 }
 function next(){
  if(!queue.length){if(fix)line++;plan()}
  ;[index,u,action,remaining]=queue.shift()
  if(action==='reread')back++
  fixationAge=0;fix++
 }
 next()
 if(gate?.preview){
  while(line!==8||action!=='rest')next()
  mode='read';remaining=1
 }
 function change(key){mode=key;age=0}
 function call(){calls++;change('listen')}
 function seek(){if(mode==='listen'){returns++;change('seek')}}
 function step(v,target,pos,air,sway,voice,blink){
  const move=gate?.step(state(),blink)??'read'
  if(move==='advance')next()
  age++
  const time=age/hz
  if(mode==='listen'){
   if(voice)return
   // Let the eyes redirect before transferring weight. Preserve current
   // posture through a second call instead of snapping to a stored pose.
   const k=Math.min(1,Math.max(0,(time-.68)/.96)),ear=k*k*(3-2*k)
   Object.assign(target,{
    gx:-.19*pos[0],gy:-.46+.34*ear,lid:.009+.021*ear,
    yaw:time<.14?pos[0]:-6.55*ear+.38*sway,
    pitch:time<.13?pos[1]:1.92-2.24*ear+.45*air-.96*Math.exp(-(((time-.74)/.17)**2)),
    roll:time<.27?pos[2]:-4.65*ear+.28*sway,
    load:time<.29?pos[4]:-.61*ear+.03*sway,
    poise:time<.29?pos[10]:.86-.18*ear+.04*air,
    headSpeed:7.4-3*ear,pitchSpeed:8.4,gazeSpeed:37,bodySpeed:4.3
   })
   return
  }
  if(mode==='read'){
   if(move==='read'&&blink<.36){
    fixationAge++
    if(--remaining<=0)next()
   }
  }else if(time>=1.28&&blink<.25)change('read')
  const row=(line%9)/8
  const right=u>=.5,r=right?2*u-1:2*u
  // Bilinear coordinates of the two P02 cover quadrilaterals in crop pixels.
  x=right?455+105*r-row*(44+8*r):303+115*r-row*(33+8*r)
  y=right?284-38*r+row*(123+5*r):262+27*r+row*(125-6*r)
  const p=carrier('P02',v,clothAt(v),stance(v))
  const d=right?Math.max(0,x-455+(y-284)*44/123):Math.min(0,x-418+(y-289)*41/119)
  const a=2.2*x-119-720+d*p.fold,b=2.2*y+393-1270-.24*d*p.fold
  px=720+p.x+p.a*a-p.b*b;py=1270+p.y+p.b*a+p.a*b
  const across=(px-792)/264,down=(py-974)/258
  // Aim just inside the line first, then make one small corrective saccade.
  // While reacquiring, approach from the preceding word on this page.
  const pulse=(t,a,b)=>{let h=Math.max(0,Math.min(1,(t-a)/(b-a)));return 1-h*h*(3-2*h)}
  const finding=mode==='seek'?pulse(time,.45,.61):0
  const sweep=action==='newline'&&mode==='read'?pulse(fixationAge/hz,.085,.16):0
  const hold=mode==='seek'&&time<.16
  Object.assign(target,{
   gx:3.84*across+.22-.115*(pos[0]-5)+.58*sweep+finding*(r<.22?.97:-.97),
   gy:1.42+.35*down-.28*finding+.14*sweep,
   yaw:hold?pos[0]:5.05+2.93*across+.25*sway,
   pitch:hold?pos[1]:-7.88-.92*down+.38*air,
   roll:hold?pos[2]:1.28+.73*across+.27*sway,
   load:.215+.11*across+.026*sway,poise:.18+.13*down+.055*air,
   lid:.124+.029*down+.018*sweep-.024*finding,headSpeed:mode==='seek'?5:3.5,pitchSpeed:5,
   gazeSpeed:mode==='seek'?29:action==='newline'?36:action==='reread'?42:46,bodySpeed:2.7
  })
 }
 function state(){return {line,index,u,fix,back,remaining,action,mode,age,calls,returns,px,py}}
 // The same reader owns the queue and random stream across a closed book.
 function reopen(interrupted){change(interrupted?'listen':'seek')}
 return {step,state,call,seek,reopen,get mode(){return mode}}
}
