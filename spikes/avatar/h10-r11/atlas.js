// A second camera looks at the printed sides in local book coordinates.
// All four plates are procedural. No character image is used in this pass.
function atlasRenderer(canvas){
 const gl=canvas.getContext('webgl2',{preserveDrawingBuffer:true,antialias:true,alpha:true})
 if(!gl)throw Error('WebGL 2')
 const program=gl.createProgram()
 for(const [kind,text] of [[gl.VERTEX_SHADER,`#version 300 es
 layout(location=0) in vec3 position;
 layout(location=1) in vec3 art;
 layout(location=2) in float light;
 out vec3 uv;
 out float intensity;
 void main(){
  float x=position.x,y=position.y-60.5,z=position.z-34.;
  float a=.996*x+.089*y, b=.996*y-.089*x;
  gl_Position=vec4(a/165.,-(.81*b-.586*z+17.)/102.,-(.586*b+.81*z)/240.,1.);
  uv=art; intensity=light;
 }`],[gl.FRAGMENT_SHADER,`#version 300 es
 precision highp float;
 uniform highp sampler2DArray pages;
 in vec3 uv;
 in float intensity;
 out vec4 color;
 void main(){
  vec3 ink=texture(pages,uv).rgb;
  float tooth=fract(sin(dot(floor(uv.xy*700.),vec2(12.9898,78.233)))*4621.);
  color=vec4(ink*intensity+vec3(.014*(tooth-.5)),1.);
 }`]]){
  const shader=gl.createShader(kind)
  gl.shaderSource(shader,text);gl.compileShader(shader)
  if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader))
  gl.attachShader(program,shader);gl.deleteShader(shader)
 }
 gl.linkProgram(program)
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
 gl.useProgram(program)
 const tex=gl.createTexture(),T=gl.TEXTURE_2D_ARRAY
 gl.bindTexture(T,tex)
 gl.texStorage3D(T,11,gl.RGBA8,1024,1024,8)
 for(const [key,value] of [[gl.TEXTURE_MIN_FILTER,gl.LINEAR_MIPMAP_LINEAR],[gl.TEXTURE_MAG_FILTER,gl.LINEAR],[gl.TEXTURE_WRAP_S,gl.CLAMP_TO_EDGE],[gl.TEXTURE_WRAP_T,gl.CLAMP_TO_EDGE]])gl.texParameteri(T,key,value)
 for(let side=0;side<8;side++){
  const plane=document.createElement('canvas');plane.width=plane.height=1024
  const c=plane.getContext('2d')
  c.fillStyle=['#ffeacc','#fbebcf','#fff1d8','#ffefd5','#4c395e','#e6ae63','#f7cb95','#a4dfce'][side]
  c.fillRect(0,0,1024,1024)
  const ink='#51435b',bronze='#b3723a'
  const path=(points,color,w,fill=false)=>{
   c.beginPath();points.forEach(p=>c.lineTo(...p));c.strokeStyle=color;c.lineWidth=w;c.stroke()
   if(fill){c.fillStyle=color;c.fill()}
  }
  function ring(x,y,r,color,w=3){
   c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.strokeStyle=color;c.lineWidth=w;c.stroke()
  }
  function star(x,y,r,color){
   path(Array.from({length:17},(_,i)=>{
    const a=Math.PI*i/8,d=r*(i%2?.19:i%4?.52:1)
    return [x+d*Math.sin(a),y+d*Math.cos(a)]
   }),color,1,true)
  }
  if(side<4){
   const flip=side===0||side===2
   const grad=c.createLinearGradient(flip?1024:0,0,flip?0:1024,0)
   grad.addColorStop(0,'#72391b70');grad.addColorStop(.16,'#c38a4500');grad.addColorStop(1,'#d99b4820')
   c.fillStyle=grad;c.fillRect(0,0,1024,1024)
   for(const t of [48,60]){c.lineWidth=t===48?4:2;c.strokeStyle=bronze;c.strokeRect(t,t,1024-2*t,1024-2*t)}
   for(const x of [60,964])for(const y of [60,964])star(x,y,42,bronze)
   c.textAlign='center';c.fillStyle=ink;c.font='600 34px Georgia'
   c.fillText(['I     /     L U N A','II     /     O R B I T A','III     /     L Y R A','IV     /     S O L'][side],512,143)
   c.save();c.translate(512,516)
   for(const r of [279,290,342])ring(0,0,r,bronze,r===342?4:2)
   for(let j=0;j<96;j++){
    const t=j*Math.PI/48
    const ray=r=>[Math.cos(t)*r,Math.sin(t)*r]
    path([ray(340),ray(j%8?327:300)],ink,j%8?1.7:4)
    if(j%8===0)star(...ray(268),12,bronze)
   }
   if(side===0){
    c.fillStyle=ink;c.beginPath();c.arc(0,0,183,.88,5.4);c.arc(104,0,143,4.79,1.49,true);c.fill()
    star(128,-17,62,bronze);star(45,87,23,bronze)
   }else if(side===1){
    for(let j=0;j<3;j++){
     c.rotate(Math.PI/3);c.strokeStyle=ink;c.lineWidth=4;c.beginPath();c.ellipse(0,0,221,93,0,0,Math.PI*2);c.stroke()
     star(217,0,29,bronze)
    }
    star(0,0,80,bronze)
   }else if(side===2){
    const pts=[[-101,-166],[-18,-41],[-127,122],[32,167],[154,-9],[-18,-41],[21,-141],[-101,-166]]
    path(pts,ink,4);pts.forEach(([x,y],i)=>star(x,y,i===1?67:35,i%2?bronze:ink))
   }else{
    ring(0,0,89,bronze,6);star(0,0,70,ink)
    for(let j=0;j<24;j++){
     c.rotate(Math.PI/12);path([[0,104],[12,136],[0,j%2?175:228],[-12,136]],j%2?ink:bronze,3,true)
    }
   }
   c.restore()
   star(512,909,23,bronze)
   for(const d of [-1,1])path([[512+d*48,909],[512+d*178,909]],bronze,2)
  }
  gl.texSubImage3D(T,0,0,0,side,1024,1024,1,gl.RGBA,gl.UNSIGNED_BYTE,plane)
 }
 gl.generateMipmap(T)
 const buffer=gl.createBuffer()
 gl.bindBuffer(gl.ARRAY_BUFFER,buffer)
 for(let i=0;i<3;i++){
  gl.enableVertexAttribArray(i)
  gl.vertexAttribPointer(i,i===2?1:3,gl.FLOAT,false,28,i*12)
 }
 const {height:H,half,depth,strips:N,add,mul,sub,norm,unit,cross}=Lab
 function render(state){
  const {page,g}=state.shape,vertices=[]
  const vertex=(v,u,y,i,l=1)=>vertices.push(...v,u,y,i,l)
  function quad(a,b,c,d,i,left=0,right=1,l=1,r=l){
   vertex(a,left,0,i,l);vertex(b,right,0,i,r);vertex(d,left,1,i,l)
   vertex(b,right,0,i,r);vertex(c,right,1,i,r);vertex(d,left,1,i,l)
  }
  for(const sign of [-1,1]){
   const at=(r,y,z)=>[sign*r,y,r*depth/half+z]
   for(const [r,y,z,i] of [[135,6,-7,4],[132,3,-6,5],[131,2,-5,4],[129,1,-3,6],[half,0,-.5,sign<0?0:3]]){
    for(let k=0;k<32;k++){
     const a=k/32,b=(k+1)/32
     const shadow=t=>i>3?1:1-.27*Math.exp(-((t-sign*page.corner[0]/half)**2)/.09)*Math.sin(g.progress*Math.PI)-.10*Math.exp(-14*t)
     quad(at(a*r,-y,z),at(b*r,-y,z),at(b*r,H+y,z),at(a*r,H+y,z),i,sign<0?1-a:a,sign<0?1-b:b,shadow(a),shadow(b))
    }
   }
  }
  const bottom=(k,j)=>page.foot?page.foot.sides[k][j]:add(page.sides[k][j],[0,H,0])
  for(let j=0;j<N;j++){
   for(let k=0;k<2;k++){
    const a=page.sides[k][j],b=page.sides[k][j+1],c=bottom(k,j+1),d=bottom(k,j)
    const n=unit(cross(sub(b,a),sub(d,a)))
    const lighting=.70+.30*Math.abs(n[2]-.31*n[0])
    quad(a,b,c,d,k?2:1,k?1-j/N:j/N,k?1-(j+1)/N:(j+1)/N,lighting)
   }
   quad(page.sides[0][j],page.sides[0][j+1],page.sides[1][j+1],page.sides[1][j],6)
   quad(bottom(0,j),bottom(0,j+1),bottom(1,j+1),bottom(1,j),6)
  }
  quad(page.sides[0][N],page.sides[1][N],bottom(1,N),bottom(0,N),6)
  gl.clearColor(0,0,0,0);gl.clearDepth(1);gl.enable(gl.DEPTH_TEST)
  gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT)
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(vertices),gl.STREAM_DRAW)
  gl.drawArrays(gl.TRIANGLES,0,vertices.length/7)
  if(gl.getError())throw Error('atlas draw')
 }
 function destroy(){gl.deleteBuffer(buffer);gl.deleteTexture(tex);gl.deleteProgram(program);gl.useProgram(null)}
 return {render,destroy}
}
