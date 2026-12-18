import {times,gesture,ease,clamp} from './folio.mjs'
export const hz=120
export const endTicks=Math.round(times.read*hz)
const land=Math.round(times.land*hz)
export const cursor=m=>[m.line,m.index,m.u,m.fix,m.action,m.remaining]
// Velocity is decremented before each tick. A fractional speed
// cannot be braked by extrapolating a constant eight-tick horizon.
export function stopping(v){
 const n=Math.max(0,Math.ceil(v*16)-1)
 return n*v-n*(n+1)/32
}
export function clock(policy='settle',landed=0){
 if(!['settle','hold'].includes(policy))throw RangeError(policy)
 let tick=0,velocity=0,active=false,blocked=false,committed=false,reversing=false
 let interruptedAt=null,reserve=0
 let count=landed,serial=0,goal=0,token=0,paused=false,disposed=false
 const log=[]
 const record=(kind,m)=>log.push({kind,tick,serial,mark:cursor(m)})
 // A token identifies an attention request, independent of the one-shot leaf.
 function call(){return disposed?null:++token}
 function valid(id){return id===token&&!disposed}
 function stop(){disposed=true;token++;active=false;velocity=0}
 function cancel(m){
  if(!active||disposed||goal||reversing)return false
  token++
  // The page is unpowered after separation. Never pull it back into
  // a hand that has already left. Include the braking distance.
  reversing=!committed&&tick+stopping(velocity)<times.release*hz
  goal=reversing?0:endTicks
  record(reversing?'withdraw':'finish',m)
  return true
 }
 function step(m,blink){
  if(disposed||paused||blocked)return 'hold'
  if(!active){
   if(m.mode!=='read'||m.action!=='rest'||m.line%9!==8||m.remaining!==1||blink>=.36)return 'read'
   serial++;interruptedAt=null;reserve=0;active=true;committed=false;tick=0;velocity=1;goal=0
   record('start',m)
   return 'hold'
  }
  const interrupted=m.mode!=='read'
  if(!interrupted)interruptedAt=null
  else interruptedAt??=tick
  const coast=policy==='settle'&&interruptedAt!==null&&interruptedAt>=Math.round(times.lift*hz)
  // An unsupported page cannot hang in mid-air during a conversation.
  // Start braking only after it rests. Explicit pause freezes the whole lab.
  const drifting=tick+stopping(velocity)>=times.release*hz&&!committed
  let speed=goal||reversing||!interrupted||coast||drifting?1:0
  if(reversing)speed=-1
  // Allocate part of the same frame budget to the rotating book. The
  // torso lags behind the gaze on reacquisition, including during rollback.
  reserve=interrupted?60:Math.max(0,reserve-1)
  if(reserve)speed*=.68
  velocity+=Math.max(-1/16,Math.min(1/16,speed-velocity))
  tick=Math.max(0,Math.min(endTicks,tick+velocity))
  if(!committed&&tick>=land){
   if(m.remaining!==1||m.line%9!==8||m.action!=='rest')throw Error('lost end of page')
   committed=true;count++;record('land',m)
   return 'advance'
  }
  if(reversing&&tick===0){
   active=false;blocked=true;reversing=false;velocity=0;record('cancelled',m)
  }else if(tick===endTicks){
   active=false;velocity=0;record('done',m)
  }
  return 'hold'
 }
 function guide(m,target,pos,project,tip){
  if(!active||m.mode==='listen')return
  const g=gesture(tick/hz)
  // During reacquisition blend in after the gaze has started to return.
  const seek=m.mode==='seek'?ease(m.age/(hz*.6)):1
  const k=g.lead*(1-g.recover)*seek
  const [x,y]=project(tip)
  const ax=clamp((x-528)/528)*2-1,ay=(y-974)/258
  const steer=(key,value)=>{target[key]+=(value-target[key])*k}
  steer('gx',3.84*ax+.22-.115*(pos[0]-5))
  steer('gy',1.42+.35*ay)
  steer('yaw',5.05+2.93*ax)
  steer('pitch',-7.88-.92*ay)
  steer('load',.15+.07*ax-.31*(.5-g.load[1]))
  steer('roll',1.28+.73*ax)
 }
 return {step,guide,call,valid,stop,cancel,log,
  pause(on){if(!disposed)paused=on},
  retry(){if(blocked&&!disposed){blocked=false;token++;return true}return false},
  state(){return {policy,serial,tick,velocity,committed,active,count,blocked,reversing,paused,disposed,token}},
  get time(){return tick/hz}}
}
