// All edges use simulation time. No pending callbacks survive a takeover.
export const labels={
 alone:'静静等你',notice:'看见你了',near:'陪在身边',back:'又看向你',
 offer:'有点想说话',expect:'等你接话',answer:'听到你了',withYou:'听你说',
 easeOut:'慢慢放松',absent:'你暂时离开了'
}
export const actions=['alone','arrive','leave','invite','reply','end']
export function company(hz,random){
 let phase=null,start=0,until=Infinity,from,side=1,strength=1
 let presence='unknown',left=0,eligible=0,due=Infinity,attempts=0,reason=null
 function begin(key,t,pos,duration=Infinity){
  phase=key;start=t;until=t+Math.round(duration*hz);from=pos.slice()
 }
 function cancel(){
  phase=null;until=due=Infinity
 }
 function accept(name){
  if(name==='arrive')return presence!=='here'
  if(name==='leave')return presence!=='away'
  return true
 }
 function event(name,t,pos,demo=false){
  cancel()
  if(name==='alone'){
   presence='new';begin('alone',t,pos);return
  }
  if(name==='leave'){
   left=t;presence='away';begin('absent',t,pos);return
  }
  if(name==='arrive'){
   const elapsed=presence==='away'?(t-left)/hz:Infinity
   presence='here'
   if(elapsed<.8){begin('easeOut',t,pos,4.8);reason='brief';return}
   side=pos[0]>0?-1:1;strength=random(.91,1.07)
   begin(elapsed<90?'back':'notice',t,pos,elapsed<90?1.86:2.94)
   return
  }
  // An explicit user action always wins, including during the quiet interval.
  presence='here'
  if(name==='auto'){
   due=t+Math.round(random(65,105)*hz)
  }else if(name==='invite'){
   bid(t,pos,demo)
  }else if(name==='reply'){
   begin('answer',t,pos,1.65)
   eligible=Math.max(eligible,t+120*hz)
  }else if(name==='end'){
   reason='finished';begin('easeOut',t,pos,6.2);eligible=Math.max(eligible,t+120*hz)
  }
 }
 function bid(t,pos,demo){
  side=pos[0]>0?-1:1;strength=random(.9,1.06)
  begin('offer',t,pos,1.76)
  due=Infinity
  if(!demo)attempts++
 }
 function step(t,pos,resting,demo){
  if(!phase){
   if(t>=due&&resting&&!attempts&&t>=eligible)bid(t,pos,false)
   return
  }
  if(t<until)return
  switch(phase){
   case 'notice':begin('near',t,pos,random(3.7,4.8));break
   case 'near':
    if(demo||(!attempts&&t>=eligible))bid(t,pos,demo)
    else{reason='settled';begin('easeOut',t,pos,5.4)}
    break
   case 'back':reason='returned';begin('easeOut',t,pos,5.4);break
   case 'offer':begin('expect',t,pos,4.4);break
   case 'expect':reason='unanswered';begin('easeOut',t,pos,6.2);break
   case 'answer':begin('withYou',t,pos,9);break
   case 'withYou':reason='finished';begin('easeOut',t,pos,6.2);break
   case 'easeOut':cancel();return 'relax'
  }
 }
 function aim(t,pos,air,sway){
  const age=(t-start)/hz
  const smooth=(a,b)=>{const x=Math.max(0,Math.min(1,(age-a)/(b-a)));return x*x*(3-2*x)}
  const bell=(c,w)=>Math.exp(-(((age-c)/w)**2))
  const counter=-.305*pos[0]
  const quiet=(yaw,pitch,roll,load,gx,gy,lid,poise,speed=3)=>({
   yaw:yaw+.44*sway,pitch:pitch+.53*air+.21*sway,roll:roll+.26*sway,
   load:load+.024*sway,gx,gy,lid,poise,headSpeed:speed,
   pitchSpeed:speed*1.22,gazeSpeed:22,bodySpeed:2.8
  })
  switch(phase){
   case 'alone':case 'absent':{
    const drift=.7*Math.sin(age*.33)+.3*Math.sin(age*.81+air)
    if(phase==='absent'){
     const leave=smooth(.18,1.83)
     return quiet(from[0]*(1-leave)-(6.2+drift)*leave,-3.13,-1.35,-.27,-.57,.97,.105,-.74,3.4)
    }
    return quiet(-9.8+2.8*drift,-4.1,-2.25,-.41,-.65+.34*drift,1.33,.129,-.9,2.5)
   }
   case 'notice':case 'back':case 'answer':{
    const first=phase==='notice',reply=phase==='answer'
    const lag=first?.16:.095, speed=first?6.3:7.7
    const nod=reply?4.15*bell(.53,.22):first?2.45*bell(1.34,.28):1.33*bell(.76,.2)
    const tilt=first?2.46:reply?1.1:-1.76
    const r=quiet(side*(first?1.76:.52), (first?2.28:1.32)-nod,
      side*tilt*strength,side*.12,counter,-.63+.15*nod,.003,first?.88:.52,speed)
    if(age<lag)[r.yaw,r.pitch,r.roll]=from
    if(age<lag+.18){r.load=from[4];r.poise=from[10]}
    r.gazeSpeed=36;r.pitchSpeed=reply?12:8.8;r.bodySpeed=first?4.3:5
    return r
   }
   case 'near':
    return quiet(-side*5.9,-1.6,-side*1.3,-side*.32,-side*1.25,.8,.07,-.39)
   case 'offer':{
    // A preparatory breath and a questioning tilt. No phoneme, no sound.
    const q=smooth(.17,.77),b=smooth(.33,1.03)
    return quiet(from[0]*(1-q)+side*2.15*q,from[1]*(1-q)+q*2.6,
     from[2]*(1-q)+side*4.52*q*strength,from[4]*(1-b)+side*.29*b,
     counter,-.56,.004,from[10]*(1-b)+.87*b,6.1)
   }
   case 'expect':{
    const w=smooth(.4,4)
    return quiet(side*(2.15-w),2.5-1.95*w,side*(4.52*strength-1.95*w),side*(.29-.17*w),
     -.17*pos[0]+.61*bell(2.45,.24),-.38+.31*w,.012+.035*w,.87-.56*w)
   }
   case 'withYou':
    return quiet(-side*2.55,.63-2.05*bell(3.35,.35),-side*1.8,-side*.15,-.16*pos[0],-.19,.021,.62)
   case 'easeOut':{
    const head=smooth(.26,3.95),body=smooth(.68,4.88),eyes=smooth(0,1.18)
    return quiet(from[0]*(1-head)-side*3.4*head,from[1]*(1-head)-2.61*head,
     from[2]*(1-head)-side*1.31*head,from[4]*(1-body)-side*.24*body,
     from[3]*(1-eyes)-side*1.34*(eyes-smooth(2.1,4.6)),
     from[9]*(1-eyes)+.65*eyes+.67*bell(1.75,1.08),.03+.086*head,
     from[10]*(1-body)-.9*body)
   }
  }
 }
 function state(t){
  return {presence,attempts,company:phase,reason:phase==='easeOut'?reason:null,
   ...(phase?{phase,attentionAge:(t-start)/hz,until,called:false}:{})}
 }
 return {event,accept,step,aim,state,age:t=>(t-start)/hz,get phase(){return phase}}
}
