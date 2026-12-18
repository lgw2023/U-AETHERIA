import {reader} from './reader.mjs'
import {balance} from './stance.mjs'
import {response} from './torso.mjs'
import {cloth} from './cloth.mjs'
import {company,actions} from './company.mjs'
import {attention} from './attention.mjs'
// One continuous, causal simulation. Only a short pose history for subframe
// hair sampling is retained. Time is integer ticks, including all deadlines.
export const hz=120
const {min,max,round,sin,cos,PI}=Math
const ticks=s=>round(s*hz)
const ease=x=>x<=0?0:x>=1?1:x*x*x*(10+x*(-15+6*x))
const bump=(x,a,b,c,d)=>ease((x-a)/(b-a))-ease((x-c)/(d-c))
const lines=[[2.88,3.94,'早上好'],[5.12,6.28,'你听见了吗'],[22.2,23.32,'真好看']]
export const scenes={
 chapter:[[0,'quiet'],[6.6,'recall'],[9.5,'short',1],[12.5,'quiet'],[13.15,'recall'],[16,'tell'],[18.35,'interrupt'],[21,'quiet']],
 reading:[[0,'quiet'],[6.6,'recall'],[8.5,'care'],[12.5,'quiet'],[23.5,'quiet']],
 embrace:[[0,'quiet'],[2.8,'recall'],[4.5,'listen'],[8.6,'care'],[10.6,'short',0],[13.6,'quiet']],
 drape:[[0,'quiet'],[2,'listen'],[5.1,'wander'],[7.2,'recall'],[9.4,'listen'],[12.5,'care'],[15.2,'invite'],[17.55,'reply'],[20.1,'end']],
 together:[[0,'alone'],[2.5,'arrive'],[23,'leave'],[27,'arrive'],[28.72,'reply'],[34.8,'end']],
 unanswered:[[0,'alone'],[2.5,'arrive']],
 answered:[[0,'alone'],[2.5,'arrive'],[12.35,'reply'],[17.25,'end']],
 attention:[[0,'focus'],[5.6,'quiet'],[10.3,'wander'],[12.4,'recall'],[17.1,'chat'],[23.3,'care'],[30.4,'wander'],[37.9,'focus']],
 exchange:[[0,'listen'],[3.3,'nod'],[6.1,'tell'],[8.45,'interrupt'],[12,'short',1],[17.7,'quiet'],[23.8,'listen'],[27.5,'short',2],[31,'quiet']],
 quiet:[[0,'quiet']],free:[[0,'auto']]
}
export function turns(score,seed=93,gate){
 const posture=balance(hz),prior=cloth(hz,'prior'),torso=response(hz),drape=cloth(hz),fixed=cloth(hz,'fixed'),registered=cloth(hz,'turn')
 let book=null,resumeAt=Infinity
 let rng=seed>>>0
 function random(a=0,b=1){
  rng=(Math.imul(1664525,rng)+1013904223)>>>0
  return a+(b-a)*(rng/4294967296)
 }
 // Keep the R04 random stream intact until a new gesture is actually used.
 let socialSeed=(seed^0x8a99323c)>>>0
 const mind=attention(hz,random),social=company(hz,(lo,hi)=>{
  socialSeed=(Math.imul(1664525,socialSeed)+1013904223)>>>0
  return lo+(hi-lo)*socialSeed/4294967296
 })
 let held=[0,0,0,0],intentPose=held
 let tick=0, kind='listen', since=0, intent='auto', deadline=0, cue=0
 let side=-1, anchor=-.87, inclination=1, wait=0, look=0, glance=0, lookY=0, glanceAt=0
 let breath=0, period=5.04, depth=.78, blink=0, nextBlink=ticks(random(2,3.7)), close=.26
 let nodAt=-1000,nodDepth=0,nodLength=1,nextNod=ticks(random(3,6)),nodBias=0
 let clip=null,lastLine=-1,release=0,closedAt=-1000,sequence=0,script=null,index=0
 const pos=Array(12).fill(0),speed=pos.slice(),history=new Array(64)
 let vector=Array(17).fill(0)
 history[0]=vector
 function follow(i,target,w,z=.94){
  speed[i]+=(w*w*(target-pos[i])-2*z*w*speed[i])/hz
  return pos[i]+=speed[i]/hz
 }
 function choose(reengage=false){
  const calm=kind==='quiet'
  if(!reengage){
   const old=side
   side=cue===0&&!calm?-1:random()<.69?-side:side
   if(old===side&&Math.abs(anchor)>.52&&(calm||tick!==since))anchor=side*random(.08,.33)
   else anchor=side*(calm?random(.05,.31):random(.56,.97))
  }else anchor=side*random(.43,.77)
  inclination=random(-.95,1.55)
  held=intentPose
  wait=tick+ticks(random(.15,.29))
  cue=tick+ticks(calm?random(10,24):mind.phase==='care'?random(8.8,14):mind.phase==='focus'?random(6.5,11):random(4.2,8.2))
  glanceAt=tick;glance=anchor*(calm?2.1:2.96);lookY=random(-.65,.63)
  look=tick+ticks(random(2.5,5.5))
 }
 function nod(small=false){
  nodDepth=small?random(1.7,3.1):random(3.9,5.85)
  nodAt=tick;nodLength=mind.profile.tempo*random(.75,1.11);nodBias=random(-.52,.52)
  nextNod=tick+ticks(mind.phase==='care'?random(8.2,14.2):mind.phase==='chat'?random(4,7.5):random(6.3,10.3))
 }
 function enter(k){
  const prior=kind;kind=k;since=tick
  if(k==='ack'){nod();deadline=tick+ticks(nodLength+.25);return}
  if(k==='cut'){
   // Re-orient the eyes before the head. Keep the loaded shoulder in motion.
   glanceAt=tick;glance=-.25*pos[0];lookY=-.31;look=tick+ticks(2.2)
   deadline=tick+ticks(.75);nextNod=tick+ticks(random(3,6));return
  }
  if(k==='listen')attend(mind.state(tick).context==='relax'?'focus':mind.state(tick).context,prior==='ack')
 }
 function attend(name,keep=false,called=false){
  mind.set(name,tick,intent==='auto',pos,called)
  kind=name==='relax'?'quiet':'listen';since=tick;deadline=Infinity
  if(name==='wander'||name==='return'){
   nextNod=cue=look=Infinity;nodDepth=0
   if(nextBlink-tick<ticks(.62))nextBlink=tick+ticks(random(.69,1.38))
   return
  }
  if(!keep||tick>=cue)choose()
  nextNod=tick+ticks(name==='care'?random(4.3,7.5):name==='chat'?random(2.3,4.4):random(3.5,6.2))
 }
 function command(name,which){
  if(book){
   if(name==='quiet')book.seek()
   else if(name!=='care')book.call()
  }
  if(clip){release=vector[7];closedAt=tick;clip=null}
  const taking=!!social.phase
  social.event(name,tick,pos,!!script)
  if(actions.includes(name)){
   attend('relax');nodDepth=0
   if(['notice','back','answer','offer'].includes(social.phase)&&nextBlink-tick<ticks(.65))nextBlink=tick+ticks(1.68)
   return
  }
  if(taking&&['interrupt','nod','short','tell'].includes(name))attend('focus')
  if(name==='interrupt'){nodDepth=0;enter('cut');return}
  if(name==='nod'){
   if(['wander','return','relax'].includes(mind.phase))attend('focus')
   enter('ack');return
  }
  if(name==='short'||name==='tell'){
   kind=name;since=tick
   if(name==='short'){
    if(which==null)which=lastLine<0?0:(lastLine+1+Math.floor(random(0,2)))%3
    lastLine=which
   }
   const [offset,end,text]=name==='tell'?[6.28,23.32,'窗边的麻雀']:lines[which]
   const start=tick+ticks(.48)
   clip={id:++sequence,start:start/hz,offset,end,text}
   deadline=start+ticks(end-offset+.22)
   nod(true);return
  }
  if(name==='auto')intent='auto'
  const route={quiet:'relax',listen:'chat',auto:'focus',recall:'return'}
  attend(route[name]??name,false,name==='recall')
 }
 function send(name,which){
  if(!social.accept(name))return
  if(name==='study'||name==='reading'||name==='chapter'){
   book=reader(hz,seed,gate);resumeAt=Infinity
   if(name==='study'){script=null;intent=name;command('quiet');return}
  }else if(book){
   resumeAt=Infinity
   if(['recall','interrupt','nod','short','tell'].includes(name)){
    script=null;intent='manual';command(name,which)
    resumeAt=clip||kind==='ack'?deadline+ticks(.84):tick+ticks(3.95)
    return
   }
   book=null
  }
  if(!['chapter',...actions,'drape','together','answered','unanswered','auto','reading','embrace','listen','quiet','short','tell','interrupt','nod','exchange','attention','chat','focus','care','wander','recall'].includes(name))throw Error(name)
  script=null;intent='manual'
  if(['chapter','reading','embrace','exchange','attention','drape','together','answered','unanswered'].includes(name)){
   intent=name;script=scenes[name];scenarioStart=tick;index=1
   command(script[0][1])
  }else command(name,which)
 }
 function step(){
  ++tick
  if(script&&index<script.length&&tick-scenarioStart>=ticks(script[index][0])){
   const [,name,arg]=script[index++];command(name,arg)
   if(index===script.length){script=null;intent='manual'}
  }
  if(tick>=resumeAt&&!gate?.awaitingClose){resumeAt=Infinity;command('quiet')}
  if(tick>=deadline){clip=null;enter('listen')}
  const restore=social.step(tick,pos,kind==='quiet'&&mind.phase==='relax'&&mind.state(tick).attentionAge>3,!!script)
  if(social.phase==='offer'&&nextBlink-tick<ticks(.26)&&social.age(tick)<.72)nextBlink=tick+ticks(1.4)
  if(restore){
   attend(restore)
   // Stay on the settled side for a while before choosing another resting pose.
   anchor=Math.max(-.31,Math.min(.31,pos[0]/10.8))
   side=Math.sign(anchor)||side
   glance=lookY=0
  }
  if(!social.phase&&(kind==='listen'||kind==='quiet')){
   const next=mind.next(tick)
   if(next)attend(next)
  }
  const t=tick/hz,age=(tick-since)/hz,calm=kind==='quiet'
  if(!social.phase&&(calm||kind==='listen')&&tick>=cue)choose()
  if(!social.phase&&kind==='listen'&&tick>=nextNod&&mind.state(tick).until-tick>ticks(1.5))nod(true)
  if(tick>=look){
   glanceAt=tick;glance=random(-1,1)*(calm?1.12:1.56);lookY=random(-.72,.74)
   look=tick+ticks(random(2.7,6.7))
  }
  if(tick>=nextBlink){
   blink=tick;close=calm?random(.29,.37):random(.22,.30)
   nextBlink=tick+ticks(random(calm?3.35:2.7,calm?7.8:5.9))
  }
  const b=blink?bump((tick-blink)/hz/close,0,.36,.48,1):0
  breath+=1/(period*hz)
  if(breath>=1){
   breath-=1;period=calm?random(4.86,6.54):random(3.96,5.45)
   depth=random(.65,.91)
  }
  const phase=2*PI*breath
  let chest=depth*(.5-.5*cos(phase+.32*(1-cos(phase))))
  let gazeCue=0,yaw=anchor*10.8,lean=anchor,pitch=inclination*(calm?.45:1),roll=4.54*anchor
  let lips=release*(1-ease((tick-closedAt)/ticks(.14)))
  const n=bump((tick-nodAt)/hz/nodLength,0,.33,.39,1)
  if(kind==='cut'){
   yaw=pos[0]*.4;lean=pos[4]*.75;pitch=1.78;roll=pos[2]*.78
  }else if(clip){
   const at=t-clip.start+clip.offset, long=kind==='tell'
   const v=score.at('audio',max(clip.offset,min(at,clip.end)))
   if(at>=clip.offset&&at<clip.end)lips=v[7]
   const ready=ease(age/.49)
   const air=long?v[10]:.79-.67*ease((age-.51)/1.14)
   chest+=ready*(air-chest)
   gazeCue=long?v[3]*.52:0
   yaw=long?v[0]*.68:anchor*2.7
   pitch=long?v[8]:1.52*sin(PI*age/1.9)
   roll=long?v[9]*.73:anchor*1.56
   lean=long?v[12]*.76:anchor*.31
  }else if(tick<wait){
   [yaw,pitch,roll,lean]=held
  }
  intentPose=[yaw,pitch,roll,lean]
  if(social.phase==='offer')chest+=(.96-chest)*ease(social.age(tick)/.95)
  if(social.phase==='expect')chest+=(.96-chest)*(1-ease(social.age(tick)/2.2))
  const air=follow(8,chest,13)
  const sway=(calm?.53:.84)*sin(t*1.26+.52*sin(t*.56))
  const focus=bump((tick-glanceAt)/hz,0,.16,.36,.91)
  const listening=kind==='listen'||kind==='quiet'||kind==='ack'
  const target=social.phase?social.aim(tick,pos,air,sway):listening?mind.aim(tick,pos,intentPose,n*nodDepth,glance*focus,lookY*focus,air,sway):{
   yaw:yaw+.55*sway,pitch:pitch-n*nodDepth+.85*air+.21*sway,roll:roll+.31*sway+nodBias*n,
   load:lean+.04*sway,gx:-.103*pos[0]+glance*focus*(clip?.35:1)+gazeCue,gy:.51*n+lookY*focus-.23*air,
   headSpeed:5.35,pitchSpeed:10,gazeSpeed:28,bodySpeed:3.77,lid:.01,poise:.36
  }
  // Hold the previous physical target until the eyes have found their new
  // fixation. Do not apply the incoming profile to an old profile's anchor.
  if(!social.phase&&listening&&tick<wait&&mind.phase!=='wander'&&mind.phase!=='return'){
   target.yaw=pos[0];target.roll=pos[2];target.load=pos[4]
  }
  book?.step(vector,target,pos,air,sway,clip||kind==='ack',b)
  if(book&&gate)gate.aim(book.state(),vector,target,pos)
  else gate?.closeAim?.(tick,target)
  if(intent==='embrace'&&kind==='listen'&&mind.phase==='chat'){
   target.yaw=-8.3+.5*sway;target.roll=-4.2;target.load=-.76
   target.gx=-.12*pos[0];target.poise=.72
  }
  const head=follow(0,target.yaw,target.headSpeed)
  const up=follow(1,target.pitch,target.pitchSpeed)
  const tilt=follow(2,target.roll,Math.min(4.95,target.headSpeed*.92))
  const gaze=follow(3,max(-3.72,min(3.72,target.gx)),target.gazeSpeed)
  const down=follow(9,max(-1.8,min(1.8,target.gy)),target.gazeSpeed*.91)
  const load=follow(4,target.load,target.bodySpeed)
  const poise=follow(10,target.poise??pos[10],target.bodySpeed*.93)
  const lid=follow(11,target.lid,target.gazeSpeed*.46)
  const closure=b+(1-b)*max(0,min(.16,lid))
  const turn=follow(5,sin(head*PI/180),8.1,.85)
  const left=follow(6,load,load<0?11:6.8,.85)
  const right=follow(7,load,load>0?11:6.8,.85)
  const lift=followLift(air)
  vector=[head,closure,closure,gaze,down,0,0,lips,up,tilt,air,lift,load,turn,left,right,poise]
  posture(vector);torso(vector);prior(vector);drape(vector);fixed(vector);registered(vector)
  if(book||gate?.holding)vector.page=Math.max(0,Math.min(1,(-up-3)/4))
  history[tick%64]=vector
 }
 let lift=0,velocity=0,scenarioStart=0
 function followLift(air){
  velocity+=((air-lift)*12.8**2-24*velocity)/hz
  return lift+=velocity/hz
 }
 function sample(t){
  const i=min(tick,max(0,round(t*hz)))
  if(tick-i>=64)throw RangeError('pose history')
  return history[i%64]
 }
 function advance(t){
  const end=ticks(t)
  while(tick<end)step()
  return vector
 }
 function event(name,arg){
  send(name,arg)
 }
 function state(){
  return {bookmark:book?.state(),...mind.state(tick),...social.state(tick),tick,kind,intent,clip,age:(tick-since)/hz,anchor,side,deadline,period,nextBlink}
 }
 event('auto')
 function shelve(){
  const saved=book
  book=null;resumeAt=Infinity
  return saved
 }
 function restore(saved,until){
  if(!saved||book)throw Error('stale reader')
  const interrupted=until>tick
  if(!interrupted)command('quiet')
  book=saved;book.reopen(interrupted)
  resumeAt=interrupted?until:Infinity
  intent=interrupted?'manual':'study'
 }
 return {advance,sample,event,state,shelve,restore}
}
