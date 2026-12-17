// One generalized coordinate along the inextensible strip family. All SI
// parameters below are scenarios, not material values measured from a JPEG.
import {paper,gesture,times,width,height,strips,clamp,limit} from './folio.mjs'
export const standard={sheetMM:.10,spanMM:130,grammage:80,modulusMPa:300,
 incline:55,bank:0,friction:0.000002,drag:.16,impulse:0}
const N=800
export function landscape(opts={}){
 const q={...standard,...opts}
 const L=q.spanMM*.001,H=height*L/width,ds=L/strips,m=q.grammage*.001*L*H
 const D=q.modulusMPa*1e6*(q.sheetMM*.001)**3/(12*(1-.3**2))
 const G=9.81*Math.sin(q.incline*Math.PI/180),b=q.bank*Math.PI/180
 const profile=[]
 let prev
 for(let i=0;i<=N;i++){
  const {mid,angles,foot}=paper(i/N)
  let h=0,bending=0,inertia=0
  const points=[]
  for(let j=0;j<strips;j++){
   const x=(mid[j][0]+mid[j+1][0]+foot.mid[j][0]+foot.mid[j+1][0])*.25*L/width
   const z=(mid[j][2]+mid[j+1][2]+foot.mid[j][2]+foot.mid[j+1][2])*.25*L/width
   h+=(x*Math.sin(b)+z*Math.cos(b))/strips
   if(j)bending+=.25*D*H*((angles[j]-angles[j-1])**2+(foot.angles[j]-foot.angles[j-1])**2)/ds
   bending+=D*(1-.3)*ds*(angles[j]-foot.angles[j])**2/H
   if(prev)inertia+=m/strips*N*N*((x-prev[j][0])**2+(z-prev[j][1])**2)
   points.push([x,z])
  }
  prev=points
  profile.push({tip:mid.at(-1)[0],p:i/N,U:m*G*h+bending,bending,inertia})
 }
 profile[0].inertia=profile[1].inertia
 const at=p=>{
  const f=N*clamp(p),i=Math.min(N-1,Math.floor(f)),t=f-i,a=profile[i],c=profile[i+1]
  return {tip:a.tip+t*(c.tip-a.tip),U:a.U+t*(c.U-a.U),M:a.inertia+t*(c.inertia-a.inertia),dU:(c.U-a.U)*N}
 }
 return {profile,at}
}
export function flight(opts={},scene=landscape(opts)){
 const q={...standard,...opts}
 const {profile,at}=scene
 const dt=1/2400,T=q.releaseTime??times.release
 const p0=gesture(T).progress,rate=(gesture(T).progress-gesture(T-1/120).progress)*120
 const {M,U}=at(p0),v0=rate+q.impulse
 // Change to mass-weighted arc length to absorb the variable kinetic metric.
 let speed=Math.sqrt(M)*v0,p=p0,loss=0,maxP=p,firstCross=at(p0).tip<=0?0:null,peakDrift=0
 const barrier=Math.max(...profile.slice(Math.ceil(N*p0)).map(x=>x.U))-U
 const rows=[[0,p]],initial=.5*speed**2,friction=q.friction*2*limit
 let result='unsettled'
 for(let n=1;n<=24000;n++){
  const {M,dU}=at(p),root=Math.sqrt(M)
  const attempt=speed-dt*dU/root
  const next=Math.sign(attempt)*Math.max(0,Math.abs(attempt)-dt*friction/root)/(1+q.drag*dt)
  const mean=.5*(speed+next)
  const dp=dt*mean/Math.sqrt(at(p+.5*dt*mean/root).M)
  loss+=friction*Math.abs(dp)+q.drag*mean**2*dt
  speed=next
  p+=dp;maxP=Math.max(p,maxP)
  if(firstCross===null&&at(p).tip<=0)firstCross=n*dt
  if(p>=1||p<=0)result=p>=1?'left':'right'
  else if(!speed&&Math.abs(dU)<=friction)result='stuck'
  else peakDrift=Math.max(peakDrift,Math.abs(.5*speed**2+at(p).U+loss-U-initial))
  if(n%10===0||result!=='unsettled')rows.push([n*dt,clamp(p)])
  if(result!=='unsettled')break
 }
 return {q,p0,rate,v0,initial,barrier,loss,peakDrift,firstCross,maxP:clamp(maxP),result,seconds:rows.at(-1)[0],rows}
}
