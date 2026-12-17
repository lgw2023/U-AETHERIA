// Rasterize front, back, rim, covers and contact proxies into one depth buffer.
// +Z goes into the canvas. No live textures or character draw calls.
function leafRenderer(canvas){
 const gl=canvas.getContext('webgl2',{alpha:true,antialias:true,preserveDrawingBuffer:true})
 if(!gl)throw Error('需要 WebGL 2')
 const program=gl.createProgram()
 for(const [kind,source] of [
  [gl.VERTEX_SHADER,`#version 300 es
   layout(location=0) in vec3 xyz;
   layout(location=1) in vec3 rgb;
   out vec3 pigment;
   uniform vec3 view;
   void main(){
    vec2 p=(xyz.xy-view.xy)*view.z;
    gl_Position=vec4(p.x/481.,-p.y/394.,xyz.z/800.,1.);
    pigment=rgb;
   }`],
  [gl.FRAGMENT_SHADER,`#version 300 es
   precision highp float;
   in vec3 pigment;out vec4 ink;
   void main(){ink=vec4(pigment,1.);}`]]){
  const sh=gl.createShader(kind)
  gl.shaderSource(sh,source);gl.compileShader(sh)
  if(!gl.getShaderParameter(sh,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(sh))
  gl.attachShader(program,sh);gl.deleteShader(sh)
 }
 gl.linkProgram(program)
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
 gl.useProgram(program)
 const view=gl.getUniformLocation(program,'view')
 const buffer=gl.createBuffer()
 gl.bindBuffer(gl.ARRAY_BUFFER,buffer)
 for(let i=0;i<2;i++){
  gl.enableVertexAttribArray(i)
  gl.vertexAttribPointer(i,3,gl.FLOAT,false,24,12*i)
 }
 const {mix,add,mul,sub,height,half,depth,strips,clamp}=Lab
 const ink={
  edge:[.99,.80,.43],front:[1,.937,.793],back:[.91,.55,.32],
  cover:[.25,.225,.34],support:[.40,.85,.76],digit:[1,.53,.59],
  thumb:[.65,.62,.96],arm:[.72,.54,.59],cloth:[.46,.39,.59]
 }
 let pan
 function screen([x,y]){
  return [481+(x-pan[0])*pan[2],394+(y-pan[1])*pan[2]]
 }
 function render(s,{covers=true,hand=true,detail=false,paper=true,reverse=false}={}){
  const {book,page,g}=s,{project}=book
  pan=detail?[s.corner[0],s.corner[1],3.5]:[851,1080,1]
  gl.uniform3fv(view,pan)
  gl.clearColor(0,0,0,0);gl.clearDepth(1)
  gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LESS)
  gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT)
  const data=[]
  function tri(a,b,c,color){data.push(...a,...color,...b,...color,...c,...color)}
  function quad(a,b,c,d,color){tri(a,b,c,color);tri(c,d,a,color)}
  function ribbon(a,b,r,color){
   const [x,y]=sub(b,a),k=r/Math.max(Math.hypot(x,y),.01),n=[-y*k,x*k,0]
   quad(add(a,n),sub(a,n),sub(b,n),add(b,n),color)
  }
  function bead(p,r,color){
   const q=i=>add(p,[Math.sin(i*Math.PI/16)*r,Math.cos(i*Math.PI/16)*r,0])
   for(let i=0;i<32;i++)tri(add(p,[0,0,-r]),q(i),q(i+1),color)
  }
  function line(a,b,r,color){ribbon(a,b,r,color);bead(a,r,color);bead(b,r,color)}
  const closer=(p,z)=>add(p,[0,0,-z])
  const side=([x,y],z)=>[x,y,z]
  if(covers){
   for(const [i,quad2] of book.covers.entries()){
    const p=quad2.map((xy,j)=>side(xy,(i===(+(j===1||j===2))?depth*book.scale:0)-17))
    quad(...p,ink.cover)
    const mid=mix(p[0],p[2],.5)
    for(const t of [.025,.09]){
     const frame=p.map(a=>closer(mix(a,mid,t),2))
     frame.forEach((a,j)=>ribbon(a,frame[(j+1)%4],1.45,ink.edge))
    }
    for(let j=0;j<4;j++){
     const a=j*Math.PI/4,n=[Math.cos(a),Math.sin(a),0],r=j%2?19:35
     line(closer(sub(mid,mul(n,r)),3),closer(add(mid,mul(n,r)),3),1.5,ink.edge)
    }
    // Resting stacks remain visible on both sides at the turn boundary.
    const [a,b]=p.slice(0,2)
    for(let k=0;k<5;k++){
     const off=[0,-k*3,9+k]
     ribbon(add(a,off),add(b,off),2,mul(ink.front,.98-k*.055-(!i?.07*g.shadow:0)))
    }
   }
   const [l,r]=book.covers
   quad(...[l[1],r[0],r[3],l[2]].map(x=>side(x,-16)),[.32,.26,.36])
   for(const k of [.06,.12,.86,.92])ribbon(side(mix(l[1],l[2],k),-19),side(mix(r[0],r[3],k),-19),2,ink.edge)
  }
  if(paper){
   const rows=page.sides.map((points,k)=>points.map((p,i)=>[project(p),
    project(page.foot?page.foot.sides[k][i]:add(p,[0,height,0]))]))
   for(let j=0;j<strips;j++){
    const i=reverse?strips-1-j:j
    for(let k=0;k<2;k++){
     const a=rows[k][i],b=rows[k][i+1]
     const shade=.83+.15*Math.abs(Math.sin(page.angles[i]))+.02*i/strips
     quad(b[0],b[1],a[1],a[0],mul(k?ink.front:ink.back,shade))
    }
    for(const h of [0,1])quad(rows[0][i][h],rows[1][i][h],rows[1][i+1][h],rows[0][i+1][h],ink.edge)
   }
   for(const i of [0,strips])quad(...rows[0][i],rows[1][i][1],rows[1][i][0],ink.edge)
  }
  if(hand){
   const {wrist,palm,cuff,elbow,sleeve,pads,other,support}=s
   line(elbow,sleeve,25,ink.cloth);line(sleeve,cuff,19,ink.cloth)
   line(cuff,wrist,12,ink.arm);line(wrist,palm,14,ink.arm)
   bead(cuff,18,ink.cloth);bead(wrist,12,ink.edge)
   for(const p of other)line(palm,p,5,ink.arm)
   pads.forEach((p,i)=>{
    const c=i?ink.digit:ink.thumb
    const [a,b,k]=s.joints
    if(i){line(palm,k,5,c);line(k,p,4,c)}
    else{line(palm,a,5,c);line(a,b,4,c);line(b,p,4,c)}
    bead(p,s.padRadius*book.scale,c)
   })
   const l=book.hands[0],root=side(l.palm,-25)
   line(side(l.cuff,-23),side(l.wrist,-24),13,ink.cloth)
   line(side(l.wrist,-24),root,12,ink.support)
   for(const p of support)line(root,p,6,ink.support)
  }
  gl.bufferData(gl.ARRAY_BUFFER,new Float32Array(data),gl.STREAM_DRAW)
  gl.drawArrays(gl.TRIANGLES,0,data.length/6)
  if(gl.getError()!==gl.NO_ERROR)throw Error('GL')
 }
 function destroy(){gl.deleteBuffer(buffer);gl.deleteProgram(program);gl.useProgram(null)}
 return {render,screen,destroy,gl}
}
