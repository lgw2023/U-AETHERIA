import {contact,wristMark,palmMark,fingerMarks,bend,fitCorner} from './calibration.mjs'
import {pathTime,pathAt} from './schedule.mjs'
// Book space: H03 pixels, +Y down the binding, +Z away from the viewer.
// Work space: the 1200 by 1600 view. No mutation of the character rig.
export const strips=64
export const height=121
export const limit=1.31
export const thickness=.42
export const half=128.5
export const width=half/Math.sin(limit)
export const depth=width*Math.cos(limit)
export const add=(p,q)=>p.map((x,i)=>x+q[i])
export const sub=(p,q)=>p.map((x,i)=>x-q[i])
export const mul=(p,k)=>p.map(x=>x*k)
export const mix=(p,q,k)=>add(p,mul(sub(q,p),k))
export const norm=p=>Math.hypot(...p)
export const unit=p=>mul(p,1/norm(p))
export const cross=([a,b,c],[u,v,w])=>[b*w-c*v,c*u-a*w,a*v-b*u]
const rotate=([x,y,z],a)=>[x*Math.cos(a)-y*Math.sin(a),x*Math.sin(a)+y*Math.cos(a),z]
export const clamp=x=>Math.max(0,Math.min(1,x))
export function ease(x){x=clamp(x);return x*x*(3-2*x)}
// Velocity has a finite ramp and a central cruise. Integral over [0,1] = 1.
function travel(x,r=.16){
 x=clamp(x)
 if(x>1-r)return 1-travel(1-x,r)
 return (x<r?x*x/(2*r):x-r/2)/(1-r)
}
// Motion coordinate is independent of presentation time. The return already
// starts during the sweep, with a continuous tangent at separation.
export const keys={lead:0,support:.12,reach:.30,pinch:1.30,lift:1.48,
 sweep:1.62,release:1.634,return:1.704,dock:1.86,land:2.48,settle:2.505,read:2.79}
export const times=Object.fromEntries(Object.entries(keys).map(([k,x])=>[k,pathTime(x)]))
export const phase=t=>Object.keys(times).filter(k=>t>=times[k]-1e-9).at(-1)
export function gesture(t){return motion(pathAt(t),t)}
function motion(u,t){
 const {support,reach,pinch,lift,sweep,release,return:back,land,settle,read,dock}=keys
 const interval=(a,b)=>clamp((u-a)/(b-a))
 const grip=ease(interval(pinch,lift-.02))-ease(interval(release,back))
 const load=.5*(1-ease(interval(support,reach))+ease(interval(settle,read)))
 const progress=travel(interval(lift,land),.05)
 return {t,u,phase:phase(t),grip,load:[1-load,load],progress,
  reach:travel(interval(reach,pinch),.09)-travel(interval(dock,settle),.09),
  back:interval(back,dock),lead:ease(interval(0,reach+.04)),recover:ease(interval(land,read)),
  shadow:ease(interval(land-.15,land)),peel:ease(interval(lift,sweep))}
}
const calibration=fitCorner(frame([[[503,402],[618,429],[577,548],[470,527]],
 [[655,424],[760,386],[708,514],[611,547]]],1).project,limit,width,strips)
export const landmark=calibration.p
function curlAt(p){
 const u=p/landmark
 if(u<1)return calibration.k*(u+u**3-u**4)
 return (calibration.k-.45*ease((p-landmark)/.14))*(1-ease((p-.51)/.49))
}
export function paper(progress){
 const a=limit*(1-2*progress),curl=curlAt(progress)
 const mid=[[0,0,0]],angles=[]
 for(let i=0;i<strips;i++){
  // The outer edge leads, with the binding lagging. Arc length is invariant.
  const theta=a+curl*bend((i+.5)/strips)
  angles.push(theta)
  mid.push(add(mid[i],mul([Math.sin(theta),0,Math.cos(theta)],width/strips)))
 }
 const normals=mid.map((_,i)=>{
  const angle=((angles[i-1]??angles[0])+(angles[i]??angles.at(-1)))/2
  return [Math.cos(angle),0,-Math.sin(angle)]
 })
 const sides=[-1,1].map(sign=>mid.map((p,i)=>add(p,mul(normals[i],sign*thickness/2))))
 return {angles,mid,normals,sides,corner:mid.at(-1)}
}
// All four outer corners and both spine centres constrain the projection.
// The apparent width and depth scale vary linearly down the binding.
export function frame(covers,scale){
 const [l,r]=covers
 const spine=[mix(l[1],r[0],.5),mix(l[2],r[3],.5)]
 function project([x,y,z]){
  const v=y/height,L=mix(l[0],l[3],v),R=mix(r[1],r[2],v),O=mix(...spine,v)
  const xy=add(O,add(mul(sub(R,L),x/(2*half)),mul(sub(mix(L,R,.5),O),z/depth)))
  return [xy[0],xy[1],z*scale]
 }
 return {project,spine,scale,covers}
}
// Coordinates sampled from the actual indexed triangles, including sleeve
// flex and the extra P02 rise/shift terms which a rigid transform would miss.
export function sample(m,group,[X,Y]){
 const {x,y,nx,ny,w,h,from}=m.ranges.find(r=>r.group===group)
 const a=(X-200-x+1)*nx/(w+2),b=(Y-140-y+1)*ny/(h+2)
 const i=Math.floor(a),j=Math.floor(b),u=a-i,v=b-j,n=nx+1
 if(i<0||j<0||i>=nx||j>=ny)throw RangeError(group)
 const k=2*(from+i+j*n),p=m.pos
 return [k,k+1].map(l=>u+v<=1?(1-u-v)*p[l]+u*p[l+2]+v*p[l+2*n]:
  (u+v-1)*p[l+2*n+2]+(1-v)*p[l+2]+(1-u)*p[l+2*n])
}
export function anchors(m,source,q,bind,weights){
 const [scale,tx,ty]=bind.P02
 function cover([X,Y],side){
  const x=X-200,y=Y-140
  const d=weights('P02',side,x,y)[4]*q.fold
  const u=x*scale+tx-720+d,v=y*scale+ty-1270-.24*d
  return [720+q.x+q.a*u-q.b*v,1270+q.y+q.b*u+q.a*v]
 }
 const covers=source.covers.map((quad,i)=>quad.map(p=>cover(p,i?'BR':'BL')))
 const hands=source.hands.map((h,i)=>{
  const s=i?'R':'L'
  const tips=h.contacts.map(({pixel},j)=>sample(m,s+j,pixel))
  const wrist=sample(m,s+'w',h.wrist),cuff=sample(m,s+'c',h.cuffInner)
  const palm=sample(m,s+'p',i?[695,520]:[466,516])
  const targets=h.contacts.map(({pixel})=>cover(pixel,'B'+s))
  const rear=i?sample(m,'TR',[717,480]):null
  return {tips,wrist,cuff,palm,targets,rear}
 })
 return {...frame(covers,scale*Math.hypot(q.a,q.b)),hands}
}
// Two bone guide in projected work coordinates. Lengths and pole are
// hypotheses for a hidden elbow. Report an unreachable wrist rather than clamp it.
function arm(shoulder,wrist){
 const a=510,b=425,axis=sub(wrist,shoulder),d=norm(axis)
 if(d>=a+b||d<=Math.abs(a-b))throw RangeError('unreachable wrist '+d)
 const n=unit(axis),pole=unit(cross(n,cross([-.08,1,.18],n)))
 const u=(a*a-b*b+d*d)/(2*d)
 return add(shoulder,add(mul(n,u),mul(pole,Math.sqrt(a*a-u*u))))
}
function bezier(a,b,c,d,t){
 return mix(mix(mix(a,b,t),mix(b,c,t),t),mix(mix(b,c,t),mix(c,d,t),t),t)
}
const padRadius=3.6
export function solve(t,book){return solvePath(pathAt(t),book,t)}
export function solvePath(u,book,t=pathTime(u)){
 const g=motion(u,t),page=paper(g.progress)
 const {project,hands}=book,[left,right]=hands
 const work=(xy,z=-24)=>[...xy,z]
 const rest=work(right.tips[0]),corner=project(page.corner)
 const touch=project([half,0,depth])
 // Wrap above the edge with the thumb behind the cover. Ease onto the top
 // edge instead of reversing the wrist at a duplicate hover waypoint.
 const incoming=bezier(rest,add(rest,[72.0,-100,-8]),add(touch,[8,-20,-54]),touch,g.reach)
 // Separate at the measured pinch. Lift the far pad around the top
 // edge while the wrist stays near the second observed pose.
 const open=clamp((u-keys.release)/(keys.return-keys.release))
 const retract=ease(open)
 const split=(keys.return-keys.lift-.025)/.95
 const hold=paper(landmark)
 const origin=project(hold.corner)
 const r=travel(g.back,.15)
 const depart=bezier(origin,origin,add(touch,[5,-22,24]),touch,r)
 const center=u<keys.lift||u>=keys.dock?incoming:u<keys.return?mix(corner,origin,retract):depart
 const joint=u<keys.return?mix(page.normals.at(-1),hold.normals.at(-1),retract):
  mix(hold.normals.at(-1),[Math.cos(limit),0,-Math.sin(limit)],ease(r))
 const base=u<keys.lift?[half,0,depth]:u<keys.return?mix(page.corner,hold.corner,retract):mix(hold.corner,[half,0,depth],ease(r))
 const delta=sub(center,project(base)),padDistance=padRadius+thickness/2+3*(1-g.grip)
 const weight=g.reach
 const extra=6*Math.sin(Math.PI*weight)**2
 const pads=[-1,1].map((s,i)=>{
  const proxy=add(delta,project(add(base,mul(joint,s*padDistance))))
  // Only the rear palm is visible in the reference. This thumb origin
  // remains an estimate, while the index returns to the actual mesh sample.
  const relaxed=i?center:add(center,sub(work(right.rear,94+38.0*Math.sin(Math.PI*weight)),rest))
  const across=retract*(1-ease(r))
  const over=Math.sin(Math.PI*open)**2*(1-.4*ease((open-.61)/.39))
  const pad=add(proxy,mul(i?[-6, -5,0]:[12,12,0],across*book.scale))
  return add([0,0,i?0:extra],mix(relaxed,add(pad,i?[0,0,0]:[0,-22*over,9*over]),weight))
 })
 const localPads=[-1,1].map(s=>add(base,mul(joint,s*padDistance)))
 // The aligned drawing constrains the visible rays at pickup. These marks
 // never become textures. A rigid cuff and a separate palm keep the hidden
 // forearm free to swivel instead of scaling the painted sleeve.
 const angle=-weight*(.45+.0132*ease((Math.min(split,g.progress)-.16)/(split-.16))*(1-ease(r)))
 const axis=unit(sub(book.covers[1][1],book.covers[0][0]))
 const tilt=Math.atan2(axis[1],axis[0])-Math.atan2(-16,257)
 const ray=p=>rotate([...mul(sub(p,contact),book.scale),0],tilt+angle+.45)
 const carried=(p,xy)=>add(center,mix(sub(work(xy),rest),ray(p),weight))
 const wrist=carried(wristMark,right.wrist)
 const cuff=add(wrist,rotate(sub(work(right.cuff),work(right.wrist)),angle))
 const palm=carried(palmMark,right.palm)
 const other=right.tips.slice(1).map((p,i)=>carried(fingerMarks[i],p))
 const shoulder=add(work(book.spine[0]),[131-weight*18,-125-weight*10,535])
 const elbow=arm(shoulder,wrist)
 const sleeve=mix(cuff,elbow,.55)
 const support=left.tips.map(p=>work(p))
 // Wrap the hidden thumb around the fore edge. Route the distal
 // joint above the free edge as the sheet changes facing.
 const bridge=mix(palm,pads[0],.57)
 const outside=add(bridge,[60,-4,0])
 const over=add(pads[0],[14,-30,9])
 const transition=.47*ease((Math.min(split,g.progress)-.13)/(split-.13))*(1-ease(g.back))
 const bend=mix(add(bridge,[-11,-4,12]),over,transition)
 const wrap=1-ease((weight-.31)/.55)
 const thumbBase=mix(bend,[outside[0],outside[1],palm[2]],wrap)
 const thumbEnd=mix(bend,[outside[0],outside[1],pads[0][2]],wrap)
 const indexJoint=add(mix(palm,pads[1],.57),[11,-4,-12])
 const joints=[thumbBase,thumbEnd,indexJoint]
 const gaze=corner
 return {g,joints,page,center,corner,pads,localPads,padRadius,other,palm,wrist,cuff,
  elbow,shoulder,sleeve,support,gaze,book}
}
