// Extra geometry occupies the unused rows of P02. The base rig, GL object
// pool and P03 draw all keep their original allocations.
import {anchors,solve,clamp,ease,sub,add,mul,mix,height,strips} from './folio.mjs'
import {bind,weights} from './binding.mjs'
export function layout(m,q,elapsed,source){
 const time=elapsed+.1*ease(elapsed/.55)
 const book=anchors(m,source,q,bind,weights)
 const s=solve(elapsed,book),g=s.g
 const D=sub(s.center.slice(0,2),book.hands[1].tips[0])
 const lift=ease((g.reach-.206)/.195)
 const w=book.scale
 // Transfer the book toward the supporting arm before opening the grip.
 const u=clamp((time-7.21)/1.05),r=.142
 const ramp=x=>x<r?x*x/(2*r):x-r/2
 const back=(u<.5?ramp(u):1-r-ramp(1-u))/(1-r)
 const shift=-(109+16*(1-ease((time-2.5)/2.7)))*ease((time-.03)/2.1)*(1-back)
 const roll=1-g.reach
 const swivel=1-ease((time-1.62)/2.85)+ease((time-5.35)/2.15)
 const bend=x=>ease((x-86)/100)
 const release=ease((g.reach-.307)/.019)
 const origin=s.center
 const armPos=(x,y)=>{
  const u=x-729,v=y-353
  const d=Math.min(v,188),p=ease((v-90)/212)
  const X=origin[0]+w*(u*(1-.10*roll)-roll*(.31*d+16))
  const Y=origin[1]+w*(v*(1-.24*roll)+3*roll)
  const elbow=book.cover([x,y],'BR')
  const dart=ease((v-133)/147)
  const curve=swivel*bend(v)
  const tuck=ease((v+10)/59)*(1-ease((v-50)/59))*(1-ease((time-.8)/1.45)+ease((time-5.4)/1.18))
  return [roll*38*(1-ease((v-10)/95))-curve*(55-21*p)-34*tuck+mix([X+shift],[elbow[0]+shift*.31],p*.73)[0]+dart*(38+.38*(730-x)),
    Y+(elbow[1]+roll*170-Y)*.47*p-curve*(11+11*p)]
 }
 const extra=[],triangles=[],rest=m.pos.slice()
 for(const r of m.ranges){
  const right=r.group.startsWith('R')||r.group==='TR'
  for(let i=r.from*2;i<r.end*2;i+=2){
   rest[i]+=shift
   if(!right)continue
   const down=clamp((rest[i+1]-origin[1]+D[1])/360)
   const low=ease((down-.48)/.32)
   rest[i]+=D[0]+(32+44*down+68*low+46*(1-ease((down-.13)/.32)))*g.reach
   rest[i+1]+=D[1]*(1-.22*down-.21*low)-g.reach*down*102+g.reach*.46*Math.max(0,rest[i+1]-1320)
  }
 }
 const tile=(name,x,y,X,Y,u,v,project,nx=1,ny=1)=>{
  const start=extra.length/4,ps=[]
  for(let j=0;j<=ny;j++)for(let i=0;i<=nx;i++){
   const a=x+(X-x)*i/nx,b=y+(Y-y)*j/ny
   ps.push([...project(a,b).slice(0,2),(u+a-x)/1024,(v+b-y)/1024])
  }
  for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
   const a=i+j*(nx+1),b=a+nx+1
   extra.push(...ps[a],...ps[a+1],...ps[b],...ps[b],...ps[a+1],...ps[b+1])
  }
  triangles.push({name,start,count:extra.length/4-start})
 }
 tile('arm',570,350,810,670,4,428,armPos,4,32)
 tile('thumb',715,330,805,392,252,428,armPos,2,8)
 const start=extra.length/4
 const rows=s.page.mid.map((p,i)=>[book.project(p),book.project(s.page.foot.mid[i])])
 for(let j=0;j<strips;j++){
  const i=g.progress<.5?j:strips-1-j
  const uv=k=>(650.5+255*clamp(.26+.31*Math.cos(s.page.angles[i])+.28*(1-k/strips)+.12*g.progress))/1024
  const pt=(k,b)=>[rows[k][b][0]+shift,rows[k][b][1],uv(k),(428.5+255*b)/1024]
  const a=pt(i,0),b=pt(i+1,0),c=pt(i,1),d=pt(i+1,1)
  extra.push(...a,...b,...c,...c,...b,...d)
 }
 triangles.push({name:'leaf',start,count:extra.length/4-start})
 tile('index',715,330,805,392,352,428,armPos,2,8)
 tile('foil',606,424,750,552,456,428,(x,y)=>add(book.cover([x,y],'BR'),[shift,0]),3,3)
 return {anchors:[armPos(733,535),armPos(595,612)],release,rest,extra:new Float32Array(extra),triangles,lift,g,contact:armPos(729,353),shift,tip:add(s.center.slice(0,2),[shift,0]),wrist:armPos(754,456),cuff:armPos(751,478)}
}
export async function installPage(gl,body){
 const m=body.books.rigs.P02
 const src=await (await fetch('turn-contacts.json')).json()
 const image=await createImageBitmap(await (await fetch('turn-atlas.png')).blob(),{premultiplyAlpha:'premultiply',colorSpaceConversion:'none'})
 gl.activeTexture(gl.TEXTURE3);gl.bindTexture(gl.TEXTURE_2D,m.texture)
 gl.texSubImage2D(gl.TEXTURE_2D,0,0,424,gl.RGBA,gl.UNSIGNED_BYTE,image)
 image.close();gl.activeTexture(gl.TEXTURE0)
 const offsets=[0]
 for(const r of m.ranges)offsets.push(offsets.at(-1)+6*r.nx*r.ny)
 if(offsets.at(-1)!==m.faces.length)throw Error('P02 draw ranges')
 m.paintPage=function(q,time,fade){
  const a=layout(m,q,time,src)
  m.motion=a
  const {lift,g,rest,extra}=a,T=gl.ARRAY_BUFFER,F=gl.FLOAT
  const group=(i,end,alpha=1)=>{
   if(alpha<=0)return
   gl.uniform1f(fade,alpha)
   gl.drawElements(gl.TRIANGLES,offsets[end]-offsets[i],gl.UNSIGNED_SHORT,offsets[i]*2)
  }
  const bytes=rest.byteLength
  gl.bindBuffer(T,m.vertices)
  gl.bufferData(T,bytes+extra.byteLength,gl.STREAM_DRAW)
  gl.bufferSubData(T,0,rest);gl.bufferSubData(T,bytes,extra)
  function tiles(op){
   gl.vertexAttribPointer(0,2,F,false,16,bytes)
   gl.vertexAttribPointer(1,2,F,false,16,bytes+8)
   op((i,alpha=1)=>{
    if(alpha<=0)return
    const {start,count}=a.triangles[i]
    gl.uniform1f(fade,alpha);gl.drawArrays(gl.TRIANGLES,start,count)
   })
   gl.vertexAttribPointer(0,2,F,false,0,0)
   gl.bindBuffer(T,m.texcoords);gl.vertexAttribPointer(1,2,F,false,0,0)
   gl.bindBuffer(T,m.vertices)
  }
  const k=a.release

  group(0,2)
  group(2,4,1-ease((lift-.50)/.22))
  group(4,5);group(5,6,1-k)
  tiles(draw=>{
   draw(0,ease((lift-.34)/.23))
   draw(1,k)
   draw(2,ease(g.progress/.055)*ease((1-g.progress)/.055))
   draw(3,k)
  })
  group(6,11)
  tiles(draw=>draw(4,ease(g.reach/.055)))
  group(11,17)
  group(17,19,1-k)
  // Let the resting fingers curl away in succession as the fore edge
  // passes in front, starting with the little finger.
  for(let j=0;j<4;j++)group(19+j,20+j,1-ease((g.reach-.310+j*.0018)/.016))
  gl.uniform1f(fade,1)
 }
}
