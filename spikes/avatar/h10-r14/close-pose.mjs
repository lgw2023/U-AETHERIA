// All measurements in native 1200 x 1600 working pixels. The two covers
// meet at the binding. Only the back board rotates out of the image plane.
import {bind,weights} from './binding.mjs'
const clamp=x=>Math.max(0,Math.min(1,x))
function run(t,a,b){
 const x=clamp((t-a)/(b-a)),r=.19
 const f=x=>x<r?x*x/(2*r):x-r/2
 return (x<.5?f(x):1-r-f(1-x))/(1-r)
}
const ease=x=>x*x*(3-2*x)
export function closePose(rigs,seconds){
 const open=rigs.P02,shut=rigs.P03
 const p=open.pos.slice(),q=shut.pos.slice(),z=new Float32Array(p.length/2)
 const fold=run(seconds,.22,4.96),angle=fold*1.495
 const turn=run(seconds,.25,4.78),left=run(seconds,.41,4.62),right=run(seconds,.62,4.94)
 const settle=run(seconds,4.7,5.5)
 const sin=Math.sin(angle),cos=Math.cos(angle)
 const dy=12*Math.sin(Math.PI*turn)-5*Math.sin(Math.PI*settle)
 const phase=(a,b)=>ease(clamp((seconds-a)/(b-a)))
 const L=phase(2.83,3.06),R=phase(3.69,3.92),B=phase(4.50,4.63)
 const board=(u,v)=>[837+u+turn*(-172-.053*u+.243*v),1020+v+dy+turn*(70+.14*v+.096*u+.35*Math.max(0,-v-16))]
 // Turn the old palm toward the lower corner before the receiving fingers appear.
 const wrist=run(seconds,.22,4.40)
 const cradle=run(seconds,3.24,4.15)*(1-run(seconds,4.52,5.35))
 const tuck=run(seconds,2.16,4.34)
 // Foreshorten the two palm views about the same wrist during the turn.
 const edgeOn=run(seconds,1.08,4.34)
 const unfurl=1-run(seconds,4.12,5.42)
 const kL=phase(3.22,3.42),kR=phase(4.17,4.27)
 for(const r of open.ranges){
  const side=r.group[0],back=r.group==='BL'||r.group==='TL'
  const arm=r.group[1]==='a'||r.group[1]==='c'
  const a=side==='L'?(arm?.65:.04)*left:-(arm?1.08:1.39)*right-(arm?0:.15*wrist),c=Math.cos(a),s=Math.sin(a)
  for(let j=2*r.from;j<2*r.end;j+=2){
   const x=p[j],y=p[j+1]
   if(side==='L'){
    const X=x-400,Y=y-1288
    p[j]+=140*left+X*(c-1)-Y*s
    p[j+1]+=dy+54*left+X*s+Y*(c-1)
   }else if(side==='R'){
    const X=x-959,Y=y-1290
    p[j]+=right*(-105)-(arm?0:8*wrist)+X*(c-1)-Y*s
    p[j+1]+=dy+right*(arm?106:124)-(arm?0:20*(wrist-.85*tuck))+X*s+Y*(c-1)
    if(!arm){
     p[j]+=.10*edgeOn*(912-p[j])
     p[j+1]+=.28*edgeOn*(1440-p[j+1])
    }
   }else{
    const nx=.95,ny=Math.sqrt(1-nx*nx)
    const d=back?nx*(x-811)+ny*(y-1020):0
    const u=x-837+nx*d*(cos-1),v=y-1020+ny*d*(cos-1)
    const pos=board(u,v);p[j]=pos[0];p[j+1]=pos[1]
    z[j/2]=-d*sin
   }
  }
 }
 for(const r of shut.ranges){
  const side=r.group[0]
  const u=side==='L'?left:side==='R'?right:turn
  const arm=r.group[1]==='a'||r.group[1]==='c'
  const a=arm?(side==='L'?-.94*(1-run(seconds,.5,5.37)):.44*(1-run(seconds,2.83,5.46))):0
  const c=Math.cos(a),s=Math.sin(a)
  for(let j=2*r.from;j<2*r.end;j+=2){
   const X=q[j]-(side==='L'?550:857),Y=q[j+1]-(side==='L'?1317:1407)
   q[j]+=X*(c-1)-Y*s
   q[j+1]+=X*s+Y*(c-1)
   q[j]+=(1-u)*(side==='L'?-140:side==='R'?105:155)
   if(side==='R'){
    q[j+1]-=(arm?14:21)*cradle
    if(arm)q[j]+=10*cradle
    else{
     const toward=880-q[j]
     q[j+1]+=unfurl*(.16*toward-13)
     q[j]+=.28*unfurl*toward
    }
   }
   q[j+1]+=dy-(1-u)*(side==='L'?54:side==='R'?124:65)
  }
 }
 const foil=[]
 const state=open.state
 if(state){
  const [scale,tx,ty]=bind.P02
  function vertex(x,y){
   const h=weights('P02','BR',x,y)[4]*state.fold
   const u=x*scale+tx-720+h,v=y*scale+ty-1270-.24*h
   const X=720+state.x+state.a*u-state.b*v,Y=1270+state.y+state.b*u+state.a*v
   return [...board(X-837,Y-1020),(456+x-406)/1024,(428+y-284)/1024]
  }
  for(let j=0;j<4;j++)for(let i=0;i<4;i++){
   const x=406+36*i,y=284+32*j
   const a=vertex(x,y),b=vertex(x+36,y),c=vertex(x,y+32),d=vertex(x+36,y+32)
   foil.push(...a,...b,...c,...c,...b,...d)
  }
 }
 return {p,q,z,L,R,B,kL,kR,fold,turn,left,right,settle,foil:new Float32Array(foil),patch:phase(.25,.95),rear:1-phase(1.15,1.72)}
}
export function drawClose(gl,rigs,seconds,fade){
 const state=closePose(rigs,seconds)
 const {p,q,L,R,B,kL,kR}=state
 const T=gl.ARRAY_BUFFER
 for(const [m,pos] of [[rigs.P02,p],[rigs.P03,q]]){
  gl.bindBuffer(T,m.vertices);gl.bufferData(T,pos,gl.STREAM_DRAW)
  if(!m.cuts){
   m.cuts=[0]
   for(const r of m.ranges)m.cuts.push(m.cuts.at(-1)+6*r.nx*r.ny)
  }
 }
 // Hand off each sleeve, board and hand independently, keeping the overlap
 // opaque. The left forearm stabilises the binding before the right turns.
 function group(m,i,j,w){
  if(w<=0)return
  gl.bindVertexArray(m.vao);gl.bindTexture(gl.TEXTURE_2D,m.texture)
  gl.uniform1f(fade,w)
  gl.drawElements(gl.TRIANGLES,m.cuts[j]-m.cuts[i],gl.UNSIGNED_SHORT,2*m.cuts[i])
 }
 function pair(i,j,a,b,w){
  group(rigs.P02,i,j,Math.min(1,2-2*w))
  group(rigs.P03,a,b,Math.min(1,2*w))
 }
 pair(0,2,0,2,L)
 pair(2,4,2,4,R)
 group(rigs.P02,4,5,1-kL)
 group(rigs.P02,5,6,state.rear)
 const m=rigs.P02
 group(m,6,11,Math.min(1,2-2*B))
 if(B<1&&state.patch){
  gl.bindBuffer(T,m.vertices)
  gl.bufferData(T,state.foil,gl.STREAM_DRAW)
  gl.vertexAttribPointer(0,2,gl.FLOAT,false,16,0)
  gl.vertexAttribPointer(1,2,gl.FLOAT,false,16,8)
  gl.uniform1f(fade,state.patch*Math.min(1,2-2*B))
  gl.drawArrays(gl.TRIANGLES,0,state.foil.length/4)
  gl.bufferData(T,p,gl.STREAM_DRAW)
  gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0)
  gl.bindBuffer(T,m.texcoords);gl.vertexAttribPointer(1,2,gl.FLOAT,false,0,0)
 }
 group(rigs.P03,4,9,Math.min(1,2*B))
 pair(11,17,9,15,kL)
 pair(17,23,15,21,kR)
 gl.uniform1f(fade,1)
 return state
}
