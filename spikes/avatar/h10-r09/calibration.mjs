// Visible contact in the aligned image. None of these marks are hidden paint.
// Integrate the measured corner under a fixed spine with no chord stretching.
export const contact=[729,353]
export const wristMark=[754,456]
export const palmMark=[770,424]
export const fingerMarks=[[745,379],[751,391],[758,410]]
export function bend(u){
 const x=Math.min(1,Math.max(0,(u-.49)/.35))
 return .335-x*x*(3-2*x)
}
export function fitCorner(project,limit,width,strips){
 function error(p,k){
  let x=0,z=0
  for(let i=0;i<strips;i++){
   const a=limit*(1-2*p)+k*bend((i+.5)/strips)
   x+=Math.sin(a)*width/strips
   z+=Math.cos(a)*width/strips
  }
  const q=project([x,0,z])
  return contact.map((v,i)=>q[i]-v)
 }
 let p=.12,k=.8
 const h=1e-6
 for(let i=0;i<12;i++){
  const [a,b]=error(p,k),[c,d]=error(p+h,k),[e,f]=error(p,k+h)
  const det=(c-a)*(f-b)-(d-b)*(e-a)
  if(Math.abs(det)<1e-15)throw Error('singular corner')
  p-=h*(a*(f-b)-b*(e-a))/det
  k-=h*(b*(c-a)-a*(d-b))/det
 }
 if(!(p>0&&p<.25&&k>0&&Math.hypot(...error(p,k))<1e-6))throw Error('unreachable paper')
 return {p,k}
}
