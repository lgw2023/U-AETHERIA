// Targets for the existing head, clavicle and breathing solvers. Gaze is
// relative to the head, so looking back requires temporary counter-rotation.
const profiles={
 focus: {yaw:.24,tilt:.33,pitch:1.06,load:.27,eyes:.28,lid:.006,poise:.91,nod:.83,tempo:.87},
 chat:  {yaw:.97,tilt:.96,pitch:.25,load:.95,eyes:1,lid:.018,poise:.19,nod:1,tempo:1},
 care:  {yaw:.45,tilt:1.06,pitch:-1.49,load:.68,eyes:.33,lid:.068,poise:-.09,nod:.73,tempo:1.34},
 relax: {yaw:1,tilt:1,pitch:-2.43,load:.93,eyes:.87,lid:.117,poise:-.90,nod:0,tempo:1.25}
}
export const names={focus:'专注听讲',chat:'轻松闲聊',care:'耐心听诉',relax:'放松休息',wander:'短暂走神',return:'重新看向你'}
export function attention(hz,random){
 let phase='focus',context='focus',started=0,until=Infinity,side=-1
 let away=15,dip=3.1,called=false,nextAway=0,last='focus',visits=0
 let from=[0,0,0,0],automatic=false,freeStart=0,settled=0
 const after=(i,lo,hi)=>i+Math.round(hz*random(lo,hi))
 const span={focus:[7,15],chat:[8,17],care:[10,19],relax:[14,34]}
 function set(name,i,auto,pos,manual=false){
  // Free companionship grows quieter over several minutes without input.
  if(!auto||!automatic)freeStart=i
  settled=auto?1-Math.exp(-(i-freeStart)/(155*hz)):0
  started=i;automatic=auto
  from=[pos[0],pos[1],pos[2],pos[4]]
  phase=name
  if(name==='wander'){
   // A quiet glance to one side, with a less frequent downward alternative.
   side=random(0,1)<.7?-side:side
   const down=random(0,1)<.35
   away=side*(down?random(9,13):random(14,18))
   dip=down?random(4.5,5.9):random(1.3,3.2)
   until=after(i,2.45,4.25)
   nextAway=after(i,36+settled*26,73+settled*54)
  }else if(name==='return'){
   called=manual
   if(manual)context='focus'
   until=after(i,manual?1.28:1.66,manual?1.55:2.07)
  }else{
   context=phase
   if(name!=='relax')last=name
   until=auto?after(i,...span[name]):Infinity
   if(auto&&name==='relax')until+=Math.round(hz*settled*random(16,32))
   if(!visits++)nextAway=after(i,17,26)
   if(name==='relax'&&auto&&nextAway<until)until=Math.max(after(i,6+settled*14,11+settled*19),nextAway)
  }
 }
 function next(i){
  if(i<until)return null
  if(phase==='wander')return 'return'
  if(phase==='return')return automatic?'focus':context
  if(!automatic)return null
  if(phase==='relax'){
   if(i>=nextAway)return 'wander'
   return random(0,1)<.5?'chat':'focus'
  }
  if(i>=nextAway||random(0,1)<.47+settled*.24)return 'relax'
  const alt=['focus','chat','care'].filter(x=>x!==last)
  return alt[random(0,1)<.5?0:1]
 }
 function aim(i,pos,base,n,glance,y,air,sway){
  const age=(i-started)/hz
  const [yaw,pitch,roll,lean]=base
  const p=profiles[context],d=phase==='wander',back=phase==='return'
  if(d||back){
   const fast=back&&called
   const delay=back?(fast?.115:.185):.205
   const hold=age<delay
   const wait=age<delay+.155
   const sign=Math.sign(from[0])
   const looking=back?-Math.max(-3.65,Math.min(3.65,pos[0]*.32)):Math.sign(away)*(age<.49?3.62:2.36)
   const rise=fast?1.96:1.1
   const nod=fast?2.05*Math.exp(-(((age-.82)/.19)**2)):0
   return {
    yaw:hold?from[0]:back?0:away+.38*sway,
    pitch:hold?from[1]:back?rise-nod:-dip+.32*air,
    roll:hold?from[2]:back?.45*sign:Math.sign(away)*1.92,
    load:wait?from[3]:back?0:Math.sign(away)*.39,
    gx:looking,gy:back?-.46:Math.min(1.65,.55+dip*.22),
    lid:back?.006:.09,poise:wait?null:back?.93:-.69,
    headSpeed:fast?8.55:back?6.1:4.6,bodySpeed:fast?5.95:3.8,
    gazeSpeed:back?38:32,pitchSpeed:back?9:5
   }
  }
  const gentle=phase==='care',calm=phase==='relax',steady=phase==='focus'
  return {
   yaw:yaw*p.yaw+.44*sway,
   pitch:p.pitch+pitch*(gentle?.36:.69)+.67*air+.23*sway-n*p.nod,
   roll:roll*p.tilt+.28*sway,load:lean*p.load+.033*sway,
   gx:-.124*pos[0]+glance*p.eyes,gy:y*p.eyes+(calm?.53:gentle?.18:-.14)+.12*n,
   lid:p.lid,poise:p.poise,headSpeed:calm?2.15:steady?5.65:gentle?3.36:4.56,
   bodySpeed:calm?1.95:gentle?2.65:3.55,gazeSpeed:calm?18:28,pitchSpeed:n>.01?13:6.5
  }
 }
 function state(i){return {phase,context,attentionAge:(i-started)/hz,until,settled,called:phase==='return'&&called}}
 return {set,next,aim,state,get profile(){return profiles[context]},get phase(){return phase}}
}
