import {fields} from './fields.mjs'
const clamp=x=>Math.min(1,Math.max(0,x))
function smooth(a,b,x){
 const t=clamp((x-a)/(b-a))
 return t*t*(3-2*t)
}
// R01 already has a shallow rib ellipse. These residuals are a small fraction
// of the observed front-to-quarter offsets, not a mapping to camera degrees.
export function basis(x,y){
 const edge=smooth(80,355,Math.abs(x)),side=Math.sign(x)
 const unlock=smooth(784,859,y),rib=smooth(855,1032,y)
 const waist=smooth(1280,1550,y),top=1-smooth(910,1510,y)
 const seam=1-smooth(955,1430,y)
 const row=[]
 for(const f of fields){
  const center=(f.collar*(1-rib)*.66+f.chest*rib)*(1-waist)+f.belt*.12*waist
  const shoulder=(f.shoulder-side*.35*f.narrow)*seam
  row.push(unlock*((1-edge)*center+edge*shoulder),unlock*edge*side*f.slope*seam)
 }
 // Lean projects the head as one plane, reducing the contribution to zero at the belt.
 row.push(top*x*.012,top*(y-260)*.012)
 return row
}
function target(v,lean){
 const u=v[13],k=.088*Math.tanh(4.35*u)
 // C1 crossing at neutral, with the dominant view selected by the lagged turn.
 const w=smooth(-.055,.055,u)
 return [-k*(1-w),k*w,lean?(v[16]??0):0]
}
const ring=basis(2.5,1155),end=basis(2.5,1263)
export function offset(v,lean,tip){
 const [l,r,p]=weights(v,lean),a=tip?end:ring
 return [l*a[0]+r*a[2]+p*a[4],l*a[1]+r*a[3]+p*a[5]]
}
const history=new WeakMap()
export function weights(v,lean){
 const h=history.get(v)
 return h?(lean?h:h.slice(0,2).concat(0)):target(v,lean)
}
export function response(hz){
 const x=[0,0,0],dx=[0,0,0]
 return v=>{
  const d=target(v,true)
  for(let i=0;i<3;i++){
   const w=i===2?6:4.2
   dx[i]+=(w*w*(d[i]-x[i])-2*.98*w*dx[i])/hz
   x[i]+=dx[i]/hz
  }
  history.set(v,x.slice())
 }
}
