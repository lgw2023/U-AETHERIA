// All constraints are expressed in the 1200 x 1600 H04 viewport. Source xy
// below are relative to the H03 crop (200,140), before the bind similarity.
const smooth=(a,b,x)=>{const u=Math.min(1,Math.max(0,(x-a)/(b-a)));return u*u*(3-2*u)}
export const bind={P02:[2.2,-119,393],P03:[2.38,-221,306]}
export function weights(key,group,x,y){
 const left=group[0]==='L',arm='LR'.includes(group[0]),s=left?-1:1
 if(key==='P02'){
  const plane=arm?group[0]:group[1]
  const right=plane==='R'
  const reach=arm?smooth(538,444,y):1
  const depth=right?x-455+(y-284)*44/123:x-418+(y-289)*41/119
  const hinge=plane?(right?Math.max(0,depth):Math.min(0,depth)):0
  const digit=Number(group[1])
  const curl=Number.isFinite(digit)?Math.sin(1.3*digit+.6)*(left?1-smooth(289,314,x):smooth(505,516,x)):0
  return [1-reach,s,4*reach*(1-reach),curl,hinge]
 }
 const reach=left?smooth(158,303,x):smooth(536,469,x)
 const flex=arm?1-reach:0
 const bend=arm?4*reach*flex:0
 const finger=Number(group[1])
 const tip=Number.isFinite(finger)?Math.sin((finger+1)*1.4)*smooth(0,1,left?(x-358)/23:(433-x)/23)*(left?1-smooth(383,398,x):smooth(422,434,x)):0
 return [flex,s,bend,tip,0]
}
export function carrier(key,v,c,z){
 // The thorax controls weight transfer. Filtered clavicle and pelvis signals
 // let the load settle later than the look. Cuffs absorb relative travel.
 const air=v[10],roll=v[9],load=v[12],turn=z?.t??0,lean=z?.a??0,lag=z?.s??0
 const x=(c?.x??0)+10*turn+6*lag,y=(c?.y??0)-7*air+11*lean-8*lag
 const angle=.028*lag+.012*turn+.002*roll,scale=1+.013*lean
 const a=scale*Math.cos(angle),b=scale*Math.sin(angle)
 const L=c?.left,R=c?.right
 const pressure=key==='P02'? .71*turn+.52*(load-lag)+.37*lean:0
 return {pressure,x,y,a,b,angle,left:[7*load+3*turn+(L?.[2]??0)*.46,-5*air-5*lag+(L?.[3]??0)*.36],
 right:[7*load+3*turn+(R?.[2]??0)*.46,-5*air+5*lag+(R?.[3]??0)*.36],
 flex:1.7*lag+air,curl:1.08*air+.53*turn,fold:key==="P02"?.074*lag+.042*lean+.025*air:0}
}
export function rig(key,data){
 const [scale,tx,ty]=bind[key],base=[],uv=[],faces=[],ranges=[]
 for(const {rect:[x,y,w,h],uv:[u,v],group,name} of data.items){
  const nx=Math.ceil(w/6),ny=Math.ceil(h/6),from=base.length/7
  for(let j=0;j<=ny;j++)for(let i=0;i<=nx;i++){
   const dx=(w+2)*i/nx-1,dy=(h+2)*j/ny-1
   const X=x+dx,Y=y+dy
   const elbow=key==="P03"&&(group==="La"||group==="Lc")?(1-smooth(154,267,X)):0
   const upper=elbow*(1-smooth(340,437,Y))
   const rise=key==="P02"&&"LR".includes(group[0])?(group[0]==="L"?-63*(1-smooth(88,220,X)):-18*smooth(446,541,Y)):0
   const shift=key==="P02"?(group[0]==="L"?135*(1-smooth(55,215,X))+39*smooth(474,552,Y)*smooth(125,198,X):group[0]==="R"?42*smooth(447,553,Y):0):0
   base.push(X*scale+tx+shift+35*elbow+70*upper,Y*scale+ty+rise+72*upper,...weights(key,group,X,Y))
   uv.push((u+dx)/1024,(v+dy)/1024)
   if(i<nx&&j<ny){
    const k=from+i+j*(nx+1)
    faces.push(k,k+1,k+nx+1,k+nx+1,k+1,k+nx+2)
   }
  }
  ranges.push({from,end:base.length/7,group,name,nx,ny,x,y,w,h})
 }
 const rest=new Float32Array(base),pos=new Float32Array(uv.length)
 if(pos.length/2>65535)throw Error('rig index overflow')
 function deform(p){
  const {pressure,x,y,a,b,left,right,flex,curl,fold}=p
  for(let i=0,j=0;i<rest.length;i+=7,j+=2){
   const X=rest[i],Y=rest[i+1],f=rest[i+2],s=rest[i+3],e=rest[i+4],d=rest[i+5],t=rest[i+6]
   const hand=s>0?right:left
   const u=X-720+t*fold,v=Y-1270-.24*t*fold
   pos[j]=X+(1-f)*(x+(a-1)*u-b*v+t*fold)+f*hand[0]+e*(s*flex+.85*pressure)
   pos[j+1]=Y+(1-f)*(y+b*u+(a-1)*v-.24*t*fold)+f*hand[1]+e*(flex+s*pressure)+d*(curl+s*pressure)
  }
 }
 return {key,deform,pos,rest,ranges,uv:new Float32Array(uv),faces:new Uint16Array(faces)}
}
export async function loadRig(gl,make,program,keys){
 const pipe=make('Program')
 for(const [type,code] of [[gl.VERTEX_SHADER,`#version 300 es
 layout(location=0) in vec2 xy;
 layout(location=1) in vec2 tc;
 out vec2 uv;
 void main(){uv=tc; gl_Position=vec4(xy/vec2(600.,-800.)+vec2(-1.,1.),0.,1.);}`],
 [gl.FRAGMENT_SHADER,`#version 300 es
 precision highp float;
 uniform sampler2D parts;
 uniform float opacity;
 in vec2 uv;
 out vec4 color;
 void main(){color=texture(parts,uv)*opacity;}`]]){
  const shader=gl.createShader(type)
  gl.shaderSource(shader,code);gl.compileShader(shader)
  if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader))
  gl.attachShader(pipe,shader);gl.deleteShader(shader)
 }
 gl.linkProgram(pipe)
 if(!gl.getProgramParameter(pipe,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(pipe))
 const buffer=gl.getParameter(gl.ARRAY_BUFFER_BINDING),T=gl.TEXTURE_2D
 gl.useProgram(pipe);gl.uniform1i(gl.getUniformLocation(pipe,'parts'),3)
 const fade=gl.getUniformLocation(pipe,'opacity')
 gl.uniform1f(fade,1)
 const rigs={}
 for(const key of keys){
  const prefix='rig/'+key+'/'
  const img=await createImageBitmap(await (await fetch(prefix+'atlas.png')).blob(),{premultiplyAlpha:'premultiply',colorSpaceConversion:'none'})
  const m=rigs[key]=rig(key,await (await fetch(prefix+'layers.json')).json())
  gl.activeTexture(gl.TEXTURE3);gl.bindTexture(T,m.texture=make('Texture'))
  gl.texParameteri(T,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
  gl.texParameteri(T,gl.TEXTURE_MAG_FILTER,gl.LINEAR)
  gl.texImage2D(T,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,img);img.close()
  gl.bindVertexArray(m.vao=make('VertexArray'))
  gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,make('Buffer'));gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,m.faces,gl.STATIC_DRAW)
  gl.bindBuffer(gl.ARRAY_BUFFER,m.vertices=make('Buffer'));gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0)
  gl.bindBuffer(gl.ARRAY_BUFFER,m.texcoords=make('Buffer'));gl.bufferData(gl.ARRAY_BUFFER,m.uv,gl.STATIC_DRAW)
  gl.enableVertexAttribArray(1);gl.vertexAttribPointer(1,2,gl.FLOAT,false,0,0)
 }
 function reset(){
  gl.bindVertexArray(null);gl.bindBuffer(gl.ARRAY_BUFFER,buffer)
  gl.useProgram(program);gl.activeTexture(gl.TEXTURE0);gl.disable(gl.BLEND)
 }
 reset()
 const mask=gl.getUniformLocation(program,'held')
 return {rigs,mask,paint(m,p,leaf,close){
  m.deform(p);m.state=p
  gl.useProgram(pipe);gl.bindVertexArray(m.vao)
  gl.activeTexture(gl.TEXTURE3);gl.bindTexture(T,m.texture)
  gl.bindBuffer(gl.ARRAY_BUFFER,m.vertices)
  gl.enable(gl.BLEND);gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA)
  m.motion=null
  if(close){
   for(const key of ['P02','P03']){
    const rig=rigs[key]
    rig.deform(close[key]);rig.state=close[key];rig.motion=null
   }
   close.draw(gl,rigs,close.seconds,fade)
  }
  else if(m.paintPage&&leaf>0)m.paintPage(p,leaf,fade)
  else{
   gl.bufferData(gl.ARRAY_BUFFER,m.pos,gl.STREAM_DRAW)
   gl.drawElements(gl.TRIANGLES,m.faces.length,gl.UNSIGNED_SHORT,0)
  }
  reset()
 }}
}
