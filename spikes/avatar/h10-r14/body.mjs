import {drawClose} from './close-pose.mjs'
import {installPage} from './page-paint.mjs'
import {carrier,loadRig} from './binding.mjs'
import {joint,stance} from './stance.mjs'
import {compile,panelGL} from './panels.mjs'
import {basis,weights} from './torso.mjs'
import {clothAt} from './cloth.mjs'
import {connect} from './live.mjs'
import {create} from './score.mjs'
import {mesh as original} from './r01.mjs'
// Work pixels from the H05 viewport. +x screen right, +z towards the viewer.
const {sin,cos,PI,sqrt,abs,max,min}=Math
const ramp=(a,b,v)=>{const u=max(0,min(1,(v-a)/(b-a)));return u*u*(3-2*u)}
const cols=76, rows=103, count=cols*rows, step=16
const index=(i,j)=>j*cols+i
const shapes=[],field=[],joints=[]
const faces=[],fabric=[]
for(let j=0;j<rows;j++)for(let i=0;i<cols;i++){
 const x=i*step-606, y=j*step
 const shoulder=ramp(725,805,y)*(1-ramp(875,1220,y))
 const arm=ramp(88,298,abs(x))
 const rib=ramp(748,968,y)*(1-ramp(1130,1520,y))
 // Elliptical thorax and separate left/right clavicles meeting at the sternum.
 const z=156*sqrt(max(.025,1-(x/405)**2))*ramp(732,880,y)
 const neck=ramp(702,802,y)
 const spine=1-ramp(845,1660,y)
 // Pin the collar, chest embroidery and belt. The cape continues
 // past the inner elbow, with less motion transferred to the sleeves.
 const u=abs(x),outer=ramp(112,329,u),sewn=ramp(815,985,y)*outer
 const hem=ramp(973,1315,y)*(1-ramp(1315,1510,y))
 const sleeve=ramp(1010,1350,y)*ramp(240,390,u)
 const facing=ramp(142,236,u)*(1-ramp(255,343,u))
 if(sewn>0)fabric.push([i+j*cols,x<0,
  sewn*(1-hem)*(1-.78*sleeve)*.64,
  sewn*(.64*hem+.27*sleeve+.32*facing*hem)])
 joints.push(joint(x,y))
 field.push(basis(x,y))
 shapes.push({x,y,z,arm,shoulder,neck,spine,rib})
 if(i<cols-1&&j<rows-1){
  const a=index(i,j);faces.push(a,a+1,a+cols,a+1,a+cols+1,a+cols)
 }
}
// Flatten anatomical coefficients once. Arithmetic stays in Float64, with the
// same Float32 checkpoints between cloth, registration and posture.
const shapeData=new Float64Array(count*10)
const anchors=new Float64Array(joints.flat()),deltas=new Float64Array(field.flat())
for(let i=0;i<count;i++){
 const {x,y,z,arm,shoulder,neck,spine,rib}=shapes[i]
 shapeData.set([x,y,z,shoulder*arm,shoulder,neck,spine,rib,min(abs(x),320),ramp(825,1480,y)],10*i)
}
const foldsData=new Float64Array(fabric.flat())
// Rows 0..43 have zero shoulder, depth, cloth and turn residuals.
// Keep the entire first row (x) and the first column (y) as representatives.
// Each register / stance pass still rounds those representatives to Float32.
const topCount=44*cols
const topIndices=new Uint16Array([...Array(cols).keys(),...Array.from({length:43},(_,i)=>(i+1)*cols)])
for(let i=0;i<topCount;i++){
 const k=6*i,row=k-k%(6*cols),col=k%(6*cols)
 if(deltas[k+4]!==deltas[col+4]||deltas[k+5]!==deltas[row+5]||
    anchors[k]!==anchors[col]||anchors[k+1]!==anchors[row+1]||
    anchors[k+2]!==1||anchors[k+3]!==1||anchors[k+4]||anchors[k+5]||
    deltas[k]||deltas[k+1]||deltas[k+2]||deltas[k+3])throw Error('upper mesh')
}
shapes.length=field.length=joints.length=fabric.length=0
function drapeMesh(out,l,r,free){
 for(let k=0;k<foldsData.length;k+=4){
  const i=2*foldsData[k],f=foldsData[k+1]?l:r,a=foldsData[k+2],b=foldsData[k+3]
  if(free){
   out[i]+=.6*a*f[0]+.22*b*f[2]
   out[i+1]+=.6*a*f[1]+.22*b*f[3]
  }else{
   out[i]+=a*f[0]+b*f[2]
   out[i+1]+=a*f[1]+b*f[3]
  }
 }
}
function registerMesh(out,l,r,p){
 const f=deltas
 for(let n=0;n<topIndices.length;n++){
  const i=topIndices[n]*2,k=3*i
  out[i]+=p*f[k+4]
  out[i+1]+=p*f[k+5]
 }
 for(let i=2*topCount,k=6*topCount;i<count*2;i+=2,k+=6){
  out[i]+=l*f[k]+r*f[k+2]+p*f[k+4]
  out[i+1]+=l*f[k+1]+r*f[k+3]+p*f[k+5]
 }
}
function poseMesh(out,a,s,h,t,b){
 const j=anchors
 for(let n=0;n<topIndices.length;n++){
  const i=topIndices[n]*2,k=3*i
  out[i]+=j[k]*a+7*s
  out[i+1]+=j[k+1]*a+4.8*b
 }
 for(let i=2*topCount,k=6*topCount;i<count*2;i+=2,k+=6){
  out[i]+=j[k]*a+7*j[k+2]*s+2.8*j[k+5]*h-3*j[k+4]*t
  out[i+1]+=j[k+1]*a+4.8*j[k+3]*b-6.4*j[k+4]*s-2*j[k+4]*t
 }
}
function projectMesh(out,inhale,poise,shift,rise,load,roll,upright,lateral,turn,clavicle,left,right){
 const c=shapeData,ls=clavicle+.011*left,rs=clavicle-.011*right
 const lc=cos(ls)-1,rc=cos(rs)-1,ly=sin(ls),ry=sin(rs)
 // The entire upper part has exactly zero neck, depth and waist weights.
 for(let n=0;n<topIndices.length;n++){
  const i=topIndices[n]
  out[i*2]=606+c[10*i]+shift
  out[i*2+1]=c[10*i+1]+rise
 }
 for(let i=44*cols,k=i*10;i<count;i++,k+=10){
  const x=c[k],y=c[k+1],z=c[k+2],side=c[k+3],shoulder=c[k+4]
  const neck=c[k+5],spine=c[k+6],rib=c[k+7],lever=c[k+8]
  const expand=1+.012*inhale*rib+.004*poise*shoulder
  const depth=z*(1+.064*inhale*rib)
  const a=x*expand*(1+side*(x<0?lc:rc))
  const b=y-802-4.2*inhale*rib-lever*(x<0?ly:ry)*side
  const lateralX=a*lateral+depth*turn, forward=depth*lateral-a*turn
  const perspective=1+(forward-z)/3600
  const dx=(lateralX*upright-b*roll)*perspective-x
  const jointX=lateralX-x+(x<0?-lever:lever)
  const dy=(jointX*roll+b*upright)*perspective-(y-802)
  out[i*2]=606+x+spine*(shift+neck*dx)-7.4*load*c[k+9]*spine
  out[i*2+1]=y+spine*(rise+neck*dy)
 }
}
// Vector channels after the ten original pose channels are thorax volume,
// respiratory lift, load, turn, independent shoulder responses and carriage.
export function mesh(out,t,v,active=true,cloth=clothAt(v),mode='follow'){
 if(!active)return original(out,t,v,false)
 const [inhale,lift,load,turning,left,right,poise=0]=v.slice(10)
 const nod=sin(v[8]*PI/180),tilt=sin(v[9]*PI/180)
 const twist=.104*turning, angle=.018*load+.069*tilt
 const turn=sin(twist), lateral=cos(twist), roll=sin(angle), upright=cos(angle)
 const shift=17.5*load+10*turning+21*tilt
 const rise=-2.82*lift-6*nod+2.8*load*load-6.25*poise
 const clavicle=.0158*lift+.010*poise
 projectMesh(out,inhale,poise,shift,rise,load,roll,upright,lateral,turn,clavicle,left,right)
 if(cloth)drapeMesh(out,cloth.left,cloth.right,mode==='follow'||mode==='cape')
 if(cloth&&mode!=='fixed')registerMesh(out,...weights(v,mode!=='turn'))
 const z=mode==='follow'&&cloth&&stance(v)
 if(z)poseMesh(out,z.a,z.s,z.h,z.t,z.b)
 for(let row=1;row<44;row++){
  const start=2*cols*row,y=out[start+1]
  for(let i=2;i<2*cols;i+=2){out[start+i]=out[i];out[start+i+1]=y}
 }
 return [inhale,lift,shift,rise,load,left,right]
}
const vertex=`#version 300 es
layout(location=0) in vec2 position;
out vec2 uv;
void main(){
 uv=vec2(gl_VertexID%76,gl_VertexID/76)*16.;
 gl_Position=vec4(position/vec2(600.,-800.)+vec2(-1.,1.),0.,1.);
}`
const fragment=`#version 300 es
precision highp float;
uniform sampler2D head,body;
uniform int held;
uniform float rolled;
uniform float embrace,folding;
uniform vec2 swing,hem;
vec4 front(vec2 q){return texture(body,(q+vec2(810.,32.))/vec2(2823.,5016.));}
// The head ornament is already composited in H08. Only the drop under
// the eight-point chest star is suspended here. Gold and cast shadow
// share a local patch with separate falloff towards the placket.
vec4 jewel(vec2 p,vec4 original){
 vec2 q=p-vec2(608.5,1155.);
 if(swing.x==0.||abs(q.x)>68.||q.y<3.||q.y>148.)return original;
 float k=smoothstep(3.,15.,q.y);
 vec2 r=mat2(swing.y,swing.x,-swing.x,swing.y)*q;
 vec2 shadow=vec2(q.x-.83*swing.x*108.,q.y);
 vec2 src=mix(r,shadow,smoothstep(114.,122.,r.y));
 // Reconstruct the narrow strip of cloth uncovered by the gold.
 float w=12.+13.*smoothstep(18.,79.,q.y);
 float edge=1.-smoothstep(w,w+7.,abs(q.x));
 vec4 cloth=mix(front(vec2(608.5-w-8.,p.y)),front(vec2(608.5+w+8.,p.y)),
                clamp(.5+.5*q.x/(w+8.),0.,1.));
 float mask=1.-smoothstep(w,w+7.,abs(src.x));
 float bottom=1.-smoothstep(134.,144.,q.y);
 vec4 under=mix(original,cloth,edge);
 vec4 layer=front(src+vec2(608.5,1155.));
 float engaged=smoothstep(0.,2.,abs(swing.x)*q.y);
 return mix(original,mix(mix(original,under,engaged),layer,mask),k*bottom);
}
// Local cape over the inner sleeves. Distances from two different measured
// piping curves. Bottom eight pixels include baked contact shadow. Extrapolate
// the hidden sleeve only inside the supported small travel.
vec4 cape(vec2 p,vec4 original){
 bool left=p.x<606.;
 float x=left?p.x:1212.-p.x;
 float travel=left?hem.x:hem.y;
 if(travel==0.||x<=217.||x>=324.||p.y<970.||p.y>1260.)return original;
 float u=x-270.;
 float line=left?1191.-.62*u-.0033*u*u:1198.-.65*u-.0039*u*u;
 float d=p.y-line;
 float pin=smoothstep(217.,242.,x)*(1.-smoothstep(295.,324.,x))*smoothstep(970.,1110.,p.y);
 float delta=travel*pin;
 if(d>25.||delta==0.)return original;
 vec4 panel=front(p-vec2(0.,delta));
 if(d<2.)return panel;
 float mask=1.-smoothstep(13.,19.,d-delta);
 vec4 under=mix(front(vec2(p.x,line+16.)),original,smoothstep(8.,13.,d));
 return mix(under,panel,mask);
}
${panelGL}
in vec2 uv;
out vec4 color;
void main(){
 vec2 p=uv-vec2(152.,0.);
 if(held>0 && uv.y>1350.){
  float edge=min(uv.x,1210.-uv.x);
  float hemline=held==2?1402.-.53*(edge-153.):1399.-.24*(edge-150.);
  if(embrace>0.)hemline=mix(hemline,1399.-.24*(edge-150.),embrace);
  if(uv.x>600.)hemline=mix(hemline,1465.-.44*(uv.x-900.),rolled);
  // Keep the underlying sleeve visible where the moving cuff leaves the cape.
  float reach=uv.x>600.?smoothstep(1.25,3.12,folding)*(1.-smoothstep(3.65,3.97,folding)):
                                smoothstep(1.25,2.67,folding)*(1.-smoothstep(2.85,3.1,folding));
  hemline+=reach*45.*smoothstep(138.,183.,edge);
  if(edge<335. && uv.y>hemline){color=vec4(0.);return;}
 }
 if(p.y>=770.){color=jewel(uv,splitCape(uv,cape(uv,front(uv))));return;}
 if(p.x<0.||p.x>=896.){color=vec4(0.);return;}
 color=texture(head,p/896.);
 // Above the shoulder, both inputs share RGB over white but have distinct edge mattes.
 if(p.y>756.)color=mix(color,texture(body,(p+vec2(962.,32.))/vec2(2823.,5016.)),smoothstep(756.,770.,p.y));
}`
export async function mount(a,show){
 const $=s=>document.getElementById(s)
 document.title='栖光 · 灯下续读'
 const canvas=$('figure'), gl=canvas.getContext('webgl2',{alpha:true,antialias:false,premultipliedAlpha:true,depth:false,preserveDrawingBuffer:true})
 const resources=[]
 function make(k){const obj=gl['create'+k]();resources.push([k,obj]);return obj}
 const program=make('Program')
 for(const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
  const s=gl.createShader(type);gl.shaderSource(s,source);gl.compileShader(s)
  if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s))
  gl.attachShader(program,s);gl.deleteShader(s)
 }
 gl.linkProgram(program)
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
 gl.useProgram(program);gl.disable(gl.DITHER)
 let atlasStats
 const T=gl.TEXTURE_2D
 gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true)
 gl.pixelStorei(gl.UNPACK_COLORSPACE_CONVERSION_WEBGL,gl.NONE)
 for(const [name,unit,w,h] of [['body',1,2823,5016],['head',0,896,896]]){
  gl.activeTexture(gl.TEXTURE0+unit);gl.bindTexture(T,make('Texture'))
  gl.uniform1i(gl.getUniformLocation(program,name),unit)
  for(const k of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(T,k,gl.LINEAR)
  for(const k of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(T,k,gl.CLAMP_TO_EDGE)
  gl.texStorage2D(T,1,gl.RGBA8,w,h)
  if(unit){
   const img=await createImageBitmap(await (await fetch('front.png')).blob(),{colorSpaceConversion:'none',premultiplyAlpha:'premultiply'})
   if(img.width!==w||img.height!==h)throw Error('front dimensions')
   gl.texSubImage2D(T,0,0,0,gl.RGBA,gl.UNSIGNED_BYTE,img)
   const atlas=compile(img);img.close()
   atlasStats=atlas.stats
   gl.activeTexture(gl.TEXTURE2);gl.bindTexture(T,make('Texture'))
   gl.uniform1i(gl.getUniformLocation(program,'panels'),2)
   gl.texParameteri(T,gl.TEXTURE_MIN_FILTER,gl.LINEAR)
   gl.texParameteri(T,gl.TEXTURE_MAG_FILTER,gl.LINEAR)
   gl.texStorage2D(T,1,gl.RGBA8,960,1440)
   gl.texSubImage2D(T,0,0,0,960,1440,gl.RGBA,gl.UNSIGNED_BYTE,atlas.buf)
  }
 }
 gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,make('Buffer'))
 gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(faces),gl.STATIC_DRAW)
 const pos=new Float32Array(count*2)
 gl.bindBuffer(gl.ARRAY_BUFFER,make('Buffer'));gl.enableVertexAttribArray(0);gl.vertexAttribPointer(0,2,gl.FLOAT,false,0,0)
 const score=create(await (await fetch('phrase.json')).json(),a.move)
 const swing=gl.getUniformLocation(program,'swing')
 const hem=gl.getUniformLocation(program,'hem')
 const trailing=gl.getUniformLocation(program,'trailing'),curl=gl.getUniformLocation(program,'curl')
 const books=await loadRig(gl,make,program,['P03','P02'])
 const folding=gl.getUniformLocation(program,'folding')
 const embrace=gl.getUniformLocation(program,'embrace')
 const rolled=gl.getUniformLocation(program,'rolled')
 const body=a.body={books,prop:'P02',atlasStats,stance,clothAt,gl,canvas,pos,faces,resources,mesh,score,active:true,draw,version:'follow'}
 function draw(v,t=a.time/1000,active=body.active,version=body.version){
  const key=v.close>=5.5?'P03':body.prop
  const book=active&&version==='follow'&&books.rigs[key]
  const closing=book&&v.close>0&&v.close<5.5
  gl.uniform1f(folding,closing?v.close:0)
  gl.uniform1f(embrace,closing?ramp(2.7,4.2,v.close):0)
  const leafTime=book&&book.key==='P02'?v.leaf:0
  gl.uniform1f(rolled,leafTime?ramp(.55,.91,leafTime)*(1-ramp(7.14,7.44,leafTime)):0)
  gl.uniform1i(books.mask,book?(book.key==='P02'?2:1):0)
  const cloth=active?clothAt(v,version==='cape'?'prior':version):null
  body.state=version==='baseline'?original(pos,t,v,active):mesh(pos,t,v,active,cloth,version)
  // Independent of the sleeve UV. The lag of the hanging fold acts
  // normal to each edge, with opposite signs on the two sides.
  const layer=cloth&&version==='prior'
  const folds=cloth&&(version==='follow'||version==='cape')&&stance(v)?.panels
  if(folds){
   const [l,r]=folds
   gl.uniform4f(trailing,l[0],l[1],r[0],r[1]);gl.uniform2f(curl,l[2],r[2])
  }else{
   gl.uniform4f(trailing,0,0,0,0);gl.uniform2f(curl,0,0)
  }
  const travel=(f,s)=>max(-5,min(5,.65*f[3]+s*.52*f[2]))
  gl.uniform2f(hem,layer?travel(cloth.left,-1):0,layer?travel(cloth.right,1):0)
  const angle=cloth?.local??0
  gl.uniform2f(swing,Math.sin(angle),Math.cos(angle))
  gl.texSubImage2D(T,0,0,0,gl.RGBA,gl.UNSIGNED_BYTE,a.gpu.canvas)
  gl.bufferData(gl.ARRAY_BUFFER,pos,gl.STREAM_DRAW)
  gl.clear(gl.COLOR_BUFFER_BIT);gl.drawElements(gl.TRIANGLES,faces.length,gl.UNSIGNED_SHORT,0)
  if(book)books.paint(book,carrier(book.key,v,cloth,stance(v)),v.leaf,closing?{seconds:v.close,draw:drawClose,P02:carrier("P02",v,cloth,stance(v)),P03:carrier("P03",v,cloth,stance(v))}:null)
 }
 a.gpu.background('clean')
 await installPage(gl,body)
 await connect(a,show,body)
 const dispose=a.gpu.dispose
 a.gpu.dispose=()=>{gl.useProgram(null);for(const [k,o] of resources)gl['delete'+k](o);dispose()}
 function fallback(){
  a.retire();$('portrait').replaceChildren(Object.assign(new Image(),{src:'styled/0.png',width:480}))
  for(const b of document.querySelectorAll('#desk button'))b.disabled=true
  $('readout').textContent='显示已中断，请重新载入'
  $('hold').disabled=false;$('hold').textContent='重新载入';$('hold').onclick=()=>location.reload()
 }
 for(const g of [body,a.gpu,a.gpu.lips,a.gpu.eyes,a.gpu.talk])g.gl.canvas.addEventListener('webglcontextlost',fallback,{once:true})
 if(gl.getError())throw Error('H09 upload')
}
