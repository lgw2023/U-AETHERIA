import {add,sub,mul,cross,depth,height,strips} from './folio.mjs'
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
// Segment vs two-sided triangle. Coplanar tangency is excluded. Coordinates match the depth pass.
export function hit([a,b,c],from,to){
 for(let i=0;i<3;i++){
  if(Math.max(from[i],to[i])<Math.min(a[i],b[i],c[i])||
     Math.min(from[i],to[i])>Math.max(a[i],b[i],c[i]))return false
 }
 const u=sub(b,a),v=sub(c,a),n=cross(u,v)
 const d=dot(sub(from,a),n),e=dot(sub(to,a),n)
 if(d*e>=0)return false
 const p=add(from,mul(sub(to,from),d/(d-e)))
 return [[a,b],[b,c],[c,a]].every(([x,y])=>dot(cross(sub(y,x),sub(p,x)),n)>=0)
}
export function panels(book){
 const [l,r]=book.covers
 const out=[]
 for(const [i,xy] of [l,r].entries()){
  const [a,b,c,d]=xy.map((p,j)=>[...p,(i===+(j===1||j===2)?depth*book.scale:0)-17])
  out.push([a,b,c],[c,d,a])
 }
 const [a,b,c,d]=[l[1],r[0],r[3],l[2]].map(p=>[...p,-16])
 return [...out,[a,b,c],[c,d,a]]
}
export function paperTriangles(s){
 const strip=s.page.mid.map((p,i)=>[s.book.project(p),s.book.project(s.page.foot.mid[i])])
 const triangles=[]
 for(let j=0;j<strips;j++){
  const [a,d]=strip[j],[b,c]=strip[j+1]
  triangles.push([a,b,c],[c,d,a])
 }
 return triangles
}
export function segments(s){
 const {pads,wrist,cuff,palm,other,elbow,sleeve}=s
 const lines={forearm:[elbow,sleeve],sleeve:[sleeve,cuff],cuff:[cuff,wrist],palm:[wrist,palm]}
 const [a,b,c]=s.joints
 Object.assign(lines,{base0:[palm,a],wrap:[a,b],tip0:[b,pads[0]],base1:[palm,c],tip1:[c,pads[1]]})
 other.forEach((p,i)=>lines['other'+i]=[palm,p])
 return lines
}
