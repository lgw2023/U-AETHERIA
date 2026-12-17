// Displacements in H04 work pixels. One state per simulator, never per draw.
// The key is the exact 17-channel pose in the 64-sample history.
import {anchor} from './stance.mjs'
import {offset} from './torso.mjs'
const maps={prior:new WeakMap(),fixed:new WeakMap(),turn:new WeakMap(),follow:new WeakMap()}
export const clothAt=(v,mode='follow')=>maps[mode]?.get(v)
const smooth=(a,b,t)=>{
 const v=Math.max(0,Math.min(1,(t-a)/(b-a)))
 return v*v*(3-2*v)
}
// Evaluate the continuous H09 surface at the pivot and the drop tip.
// The GPU interpolates this same surface on its 16-pixel grid.
function mounting(y,shift,rise,load,roll,turn,breath){
 const rib=1-smooth(1130,1520,y),spine=1-smooth(845,1660,y)
 const restZ=156*Math.sqrt(1-(2.5/405)**2)
 const x=2.5*(1+.012*breath*rib),z=restZ*(1+.064*breath*rib)
 const b=y-802-4.2*breath*rib
 const lat=x*Math.cos(turn)+z*Math.sin(turn)
 const k=1+(z*Math.cos(turn)-x*Math.sin(turn)-restZ)/3600
 const u=(lat*Math.cos(roll)-b*Math.sin(roll))*k-2.5
 const v=(lat*Math.sin(roll)+b*Math.cos(roll))*k-(y-802)
 return [spine*(shift+u-7.4*load*smooth(825,1480,y)),spine*(rise+v)]
}
export function cloth(hz,mode='follow'){
 const dt=1/hz
 function mass(w,z){
  let x=0,u=0
  return target=>{
   u+=dt*(w*w*(target-x)-2*z*w*u)
   x+=dt*u
   return x
  }
 }
 function panel(side){
  const shoulderX=mass(13,.76),shoulderY=mass(15,.77)
  const edgeX=mass(8.6,.53),edgeY=mass(10,.6)
  return (shift,rise,roll,lift,poise,support,breath)=>{
   // Outer shoulder and piping are sewn together. The hanging fold carries
   // a second, lower-frequency mode with a lateral component from the cut.
   const x=shift+side*(3.6*breath+1.2*poise)-142*roll
   const y=rise+side*302*roll-291*(.0158*lift+.010*poise-.011*side*support)-3*breath
   const sx=shoulderX(x),sy=shoulderY(y)
   const ex=edgeX(sx-.27*side*sy),ey=edgeY(sy)
   return [sx-x,sy-y,ex-x+.27*side*y,ey-y]
  }
 }
 const left=panel(-1),right=panel(1)
 let px=0,py=0,vx=0,vy=0,angle=0,omega=0
 return v=>{
  const [breath,lift,load,turn,l,r,poise]=v.slice(10)
  const tilt=Math.sin(v[9]*Math.PI/180)
  const roll=.018*load+.069*tilt
  const shift=17.5*load+10*turn+21*tilt
  const rise=-2.82*lift-6*Math.sin(v[8]*Math.PI/180)+2.8*load*load-6.25*poise
  // Project H09's rib surface at the ring, (608,1155). Effective length
  // to the drop's centre of mass is 76 pixels, gravity in work pixels/s².
  let [x,y]=mounting(1155,shift,rise,load,roll,.104*turn,breath)
  let [tipX,tipY]=mounting(1263,shift,rise,load,roll,.104*turn,breath)
  if(mode!=='fixed'){
   const lean=mode!=='turn'
   const a=offset(v,lean,false),b=offset(v,lean,true)
   x+=a[0];y+=a[1];tipX+=b[0];tipY+=b[1]
  }
  if(mode==='follow'){
   const a=anchor(v,false),b=anchor(v,true)
   x+=a[0];y+=a[1];tipX+=b[0];tipY+=b[1]
  }
  const printAngle=Math.atan2(tipX-x,108+tipY-y)
  const dx=(x-px)*hz,dy=(y-py)*hz
  const ax=(dx-vx)*hz,ay=(dy-vy)*hz
  px=x;py=y;vx=dx;vy=dy
  const torque=((ay-9340)*Math.sin(angle)-ax*Math.cos(angle))/76
  omega+=dt*(torque-4.45*omega-13*(angle+roll))
  angle+=dt*omega
  const state={left:left(shift,rise,roll,lift,poise,l,breath),
   right:right(shift,rise,roll,lift,poise,r,breath),angle,omega,x,y,
   // The rib projection already tilts the print. Remove that tilt once.
   printAngle,local:angle-printAngle}
  maps[mode].set(v,state)
  return state
 }
}
