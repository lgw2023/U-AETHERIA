// Extra residuals after the registered R02 surface. Keep every pose causal
// so audio cuts, pause and repeated renders do not restart the springs.
const poses=new WeakMap()
export const stance=v=>poses.get(v)
const clip=(x,l)=>l*Math.tanh(x/l)
export function balance(hz){
 function spring(w,z){
  let x=0,u=0
  return d=>{u+=(w*w*(d-x)-2*w*z*u)/hz;return x+=u/hz}
 }
 const approach=spring(5.4,.94),pelvis=spring(3.6,1),rib=spring(4.0,.96)
 const side=spring(5.3,.93),bow=spring(6.2,.97)
 const flap=[-1,1].map(s=>{
  const tip=spring(8.5,.62),sag=spring(9.4,.72),bend=spring(6.7,.65)
  return (a,b,t,shift,load)=>{
   const edge=-s*shift+6.4*t-4*a+1.8*b
   const lift=6*a+4*s*load+2*b
   const curl=3*s*t+2*a
   return [clip(tip(edge)-edge+4.6*s*t-2*a,9),
    clip(sag(lift)-lift-3.6*s*t+3.8*a+2.4*b,9),
    clip(bend(curl)-curl+1.2*s*t,2.1)]
  }
 })
 return v=>{
  const [head,,,,,,,,pitch,roll,air,lift,load,turn,l,r,poise]=v
  // An ear approaches during sustained listening, not during a fleeting glance.
  const a=approach(poise),b=bow(-pitch/6),t=rib(Math.tanh(turn*5))
  const h=pelvis(load),s=side(load)
  const shift=17.5*load+10*turn+21*Math.sin(roll*Math.PI/180)
  const state={a,b,t,h,s,panels:flap.map(f=>f(a,b,t,shift,load))}
  poses.set(v,state)
  return state
 }
}
function ramp(a,b,x){
 const k=Math.min(1,Math.max(0,(x-a)/(b-a)))
 return k*k*(3-2*k)
}
// Bend forward around the belt. Project depth on the head as a rigid
// similarity, foreshorten to the hips. One shoulder lifts as its partner opens.
export function joint(x,y){
 const upper=1-ramp(860,1510,y),neck=1-ramp(745,1090,y)
 const reach=ramp(777,945,y)*(1-ramp(963,1350,y))*Math.sign(x)*ramp(100,334,Math.abs(x))
 const belt=ramp(1170,1550,y)
 return [x*.013*upper,(y-180)*.013*upper,neck,upper,reach,belt]
}
export function project(j,p){
 return [j[0]*p.a+7*j[2]*p.s+2.8*j[5]*p.h-3*j[4]*p.t,
 j[1]*p.a+4.8*j[3]*p.b-6.4*j[4]*p.s-2*j[4]*p.t]
}
const pivots=[joint(2.5,1155),joint(2.5,1263)]
export const anchor=(v,tip)=>poses.has(v)?project(pivots[+tip],poses.get(v)):[0,0]
