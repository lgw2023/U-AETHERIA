async function sideRig(urls){
  const canvas=document.createElement('canvas');
  canvas.width=1128;canvas.height=1456;
  const gl=canvas.getContext('webgl2',{antialias:false,premultipliedAlpha:true});
  const program=gl.createProgram();
  function shader(type,body){
    const s=gl.createShader(type);
    gl.shaderSource(s,'#version 300 es\nprecision highp float;\n'+body);
    gl.compileShader(s);
    if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
    gl.attachShader(program,s);
  }
  shader(gl.VERTEX_SHADER,`
    void main(){
      gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);
    }`);
  shader(gl.FRAGMENT_SHADER,`
    uniform sampler2D rear,legL,legR,coat,sleeve;
    uniform vec3 leftFoot,rightFoot;
    uniform vec2 shift;
    uniform float drive;
    out vec4 paint;
    const float scale=1241./620.;
    void over(sampler2D tex,vec2 p){
      vec4 ink=texture(tex,(p+.5)/vec2(1086.,1448.));
      paint=ink+paint*(1.-ink.a);
    }
    void leg(sampler2D tex,vec2 p,vec3 foot){
      vec2 delta=foot.xy*scale;
      float w=clamp((p.y-1088.)/(102.+delta.y),0.,1.);
      p-=w*delta;
      p.x-=20.*foot.z*w*(1.-w);
      over(tex,p);
    }
    void main(){
      vec2 p=vec2(635.,1322.)+((vec2(gl_FragCoord.x,1456.-gl_FragCoord.y)-1.)*.5-vec2(282.,680.)-shift)*scale;
      paint=vec4(0.);
      over(rear,p+vec2(drive*5.*smoothstep(1040.,1200.,p.y),0.));
      leg(legL,p,leftFoot);
      leg(legR,p,rightFoot);
      float sway=drive*(4.5*smoothstep(0.,630.,835.-p.y)+5.*smoothstep(0.,220.,500.-p.x)*smoothstep(510.,690.,p.y)*smoothstep(0.,65.,878.-p.y));
      over(coat,p+vec2(sway,-1.7*drive*smoothstep(0.,650.,830.-p.y)));
      float theta=-.139*drive*smoothstep(915.,964.,p.y);
      float c=cos(theta),s=sin(theta);
      vec2 pivot=vec2(557.,915.);
      over(sleeve,pivot+mat2(c,-s,s,c)*(p-pivot));
    }`);
  gl.linkProgram(program);
  if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
  gl.useProgram(program);
  const loc=k=>gl.getUniformLocation(program,k);
  gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
  for(const [i,id] of ['rear','legL','legR','coat','sleeve'].entries()){
    const im=new Image();im.src=urls[i];await im.decode();
    gl.activeTexture(gl.TEXTURE0+i);
    gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.LINEAR);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,im);
    gl.uniform1i(loc(id),i);
  }
  return r=>{
    gl.uniform2f(loc('shift'),r.x-Math.round(r.x),r.y-Math.round(r.y));
    gl.uniform1f(loc('drive'),r.drive);
    for(const [k,id] of [['L','leftFoot'],['R','rightFoot']]){
      const f=r.foot[k];gl.uniform3f(loc(id),f.x-r.x,f.y-r.y,f.lift/15);
    }
    gl.drawArrays(gl.TRIANGLES,0,3);
    if(gl.getError())throw Error('side draw');
    return canvas;
  };
}


function surface(w,h){const c=document.createElement("canvas");c.width=w;c.height=h;return c}
// S04 uses the original 1086 x 1448 registration, x right, y down.
// The lower-body textures share a padded ROI. All sampling is premultiplied.
async function leftRig(assets,chart){
 const canvas=surface(1086,1448);
 const gl=canvas.getContext('webgl2',{antialias:false,premultipliedAlpha:true});
 if(!gl)throw Error('S04 需要 WebGL2');
 const program=gl.createProgram();
 function attach(type,src){
   const s=gl.createShader(type);
   gl.shaderSource(s,'#version 300 es\nprecision highp float;\n'+src);gl.compileShader(s);
   if(!gl.getShaderParameter(s,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(s));
   gl.attachShader(program,s);
 }
 attach(gl.VERTEX_SHADER,`
 void main(){gl_Position=vec4(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.,0.,1.);}`);
 attach(gl.FRAGMENT_SHADER,`
 uniform sampler2D original,hem,liner,hip,donor,farLeg,fragment,seam,nearRoot,nearLeg,nearBoot,upper;
 uniform sampler2D torso,sleeve,rearTrim,rootTrim;
 uniform vec4 upperMotion,jointGain;
 uniform vec4 keepA,keepB;
 uniform float guarded;
 uniform vec2 acknowledgement;
 uniform vec2 neck,shoulder,elbow,wrist;
 uniform vec2 L,R,offset;
 uniform int debugMode;
 out vec4 paint;
 vec4 over(vec4 a,vec4 b){return a+(1.-a.a)*b;}
 vec4 at(sampler2D t,vec2 p){return texture(t,(p-vec2(280.,940.)+.5)/480.);}
 float ramp(float y,float a,float b){return clamp((y-a)/(b-a),0.,1.);}
 // Inverse of the frozen piecewise-linear vertical leg fields.
 float nearW(float y){
   float a=1109.+.07*L.y,b=1120.+.28*L.y,c=1148.+.7*L.y;
   return .07*ramp(y,1099.,a)+.21*ramp(y,a,b)+.42*ramp(y,b,c)+.3*ramp(y,c,1185.+L.y);
 }
 float farW(float y){
   float a=1075.+.09*R.y,b=1100.+.25*R.y,c=1130.+.58*R.y;
   return .09*ramp(y,1052.,a)+.16*ramp(y,a,b)+.33*ramp(y,b,c)+.42*ramp(y,c,1182.+R.y);
 }
 float openBy(vec2 d){return smoothstep(0.,3.,length(d));}
 vec4 cloth(sampler2D t,vec2 p){return texture(t,(p-vec2(280.,800.)+.5)/480.);}
 vec2 inverseJoint(vec2 p,vec2 origin,float angle){
   float c=cos(angle),s=sin(angle);
   return origin+mat2(c,-s,s,c)*(p-origin);
 }
 float freeWeight(vec2 p,vec4 box){
   vec2 gap=max(max(box.xy-p,p-box.zw),vec2(0.));
   return smoothstep(0.,140.,length(gap));
 }
 vec2 chestUV(vec2 p){
   float chest=1.-smoothstep(930.,1030.,p.y);
   float head=1.-smoothstep(760.,910.,p.y);
   // Keep the extra tilt above the hair/shoulder contact band.
   float responseWeight=1.-smoothstep(640.,766.,p.y);
   responseWeight*=mix(1.,min(freeWeight(p,keepA),freeWeight(p,keepB)),guarded);
   vec2 q=inverseJoint(p,neck,upperMotion.w*head+acknowledgement.y*responseWeight);
   q.x-=acknowledgement.x*responseWeight;
   return q-vec2(mix(upperMotion.y,upperMotion.z,head),1.1*upperMotion.x)*chest;
 }
 vec2 sleeveUV(vec2 p){
   float drive=upperMotion.x;
   vec2 q=inverseJoint(p,shoulder,jointGain.x*drive*smoothstep(916.,956.,p.y));
   float bend=(jointGain.y*drive*drive+jointGain.z*drive)*smoothstep(980.,1028.,q.y);
   q=inverseJoint(q,elbow,bend);
   return inverseJoint(q,wrist,jointGain.w*drive*smoothstep(1043.,1080.,q.y));
 }
 void main(){
   vec2 p=vec2(gl_FragCoord.x,1448.-gl_FragCoord.y)-.5-offset;
   bool animated=any(notEqual(upperMotion,vec4(0.)))||any(notEqual(acknowledgement,vec2(0.)));
   vec2 q=animated?chestUV(p):p;
   vec4 rest=texture(original,(q+.5)/vec2(1086.,1448.));
   bool zone=(upperMotion.x!=0.||upperMotion.y!=0.||debugMode==5) && p.x>348. && p.x<697. && p.y>864. && p.y<1145.;
   vec4 arm=zone?cloth(sleeve,sleeveUV(q)):vec4(0.);
   if(debugMode==5){paint=arm;return;}
   if(zone && p.y<980. && debugMode<2){
     paint=over(arm,over(cloth(torso,q),cloth(rearTrim,q)));return;
   }
   if(p.y<980.||p.y>1360.||p.x<340.||p.x>690.|| (length(L)+length(R)==0. && debugMode<=2 && !zone)){
     paint=debugMode>=2?vec4(0.):rest;return;
   }
   vec2 l=nearW(p.y)*L,r=farW(p.y)*R;
   if(debugMode==3){paint=at(nearBoot,p-L);return;}
   if(debugMode==4){paint=over(at(fragment,p-R),at(donor,p-R));return;}
   vec4 coat=at(upper,p),back=at(hem,p),captured=at(fragment,p-R);
   vec4 closeLeg=over(at(nearLeg,p-l),at(nearBoot,p-L));
   if(zone && debugMode<2){
     coat=over(arm,cloth(torso,q));
     closeLeg=over(cloth(rootTrim,p-l),closeLeg);
   }
   vec4 front=over(coat,closeLeg);
   float current=over(front,over(captured,back)).a;
   float loss=smoothstep(192.,240.,rest.a*255.)*smoothstep(16.,160.,(rest.a-current)*255.);
   float mask=max(loss,openBy(L-R));
   vec4 boot=at(donor,p-R)*(debugMode==1?0.:mask);
   captured*=1.-at(seam,p-R).r*clamp((255.*boot.a-150.)/105.,0.,1.);
   vec4 hidden=at(nearRoot,p-l)*max(loss,openBy(l));
   vec4 thigh=at(farLeg,p-r)*max(loss,openBy(l-r));
   vec4 top=over(front,over(hidden,over(captured,thigh)));
   if(debugMode==2){paint=vec4(vec3(boot.a*(1.-top.a)),1.);return;}
   vec4 lining=over(at(hip,p),at(liner,p))*max(loss,openBy(l));
   if(zone && debugMode<2)lining=over(cloth(rearTrim,q),lining);
   paint=over(top,over(boot,over(lining,back)));
 }`);
 gl.linkProgram(program);
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program));
 gl.useProgram(program);
 const loc=k=>gl.getUniformLocation(program,k);
 for(const [k,value] of Object.entries(chart.pivots))gl.uniform2fv(loc(k),value);
 gl.uniform4fv(loc('jointGain'),chart.radians);
 gl.uniform4fv(loc('keepA'),chart.locks[0]);gl.uniform4fv(loc('keepB'),chart.locks[1]);
 gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL,true);
 for(const [i,key] of Object.keys(assets).entries()){
    const im=new Image();im.src=assets[key];await im.decode();
    gl.activeTexture(gl.TEXTURE0+i);gl.bindTexture(gl.TEXTURE_2D,gl.createTexture());
    for(const param of [gl.TEXTURE_MIN_FILTER,gl.TEXTURE_MAG_FILTER])gl.texParameteri(gl.TEXTURE_2D,param,gl.LINEAR);
    for(const param of [gl.TEXTURE_WRAP_S,gl.TEXTURE_WRAP_T])gl.texParameteri(gl.TEXTURE_2D,param,gl.CLAMP_TO_EDGE);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA,gl.RGBA,gl.UNSIGNED_BYTE,im);gl.uniform1i(loc(key),i);
 }
 return (l,r,offset=[0,0],debug=0,motion=[0,0,0,0],accent=[0,0],guard=true)=>{
   gl.uniform1f(loc('guarded'),guard?1:0);
   gl.uniform4fv(loc('upperMotion'),motion);gl.uniform2fv(loc('acknowledgement'),accent);
   gl.uniform2fv(loc('L'),l);gl.uniform2fv(loc('R'),r);gl.uniform2fv(loc('offset'),offset);
   gl.uniform1i(loc('debugMode'),debug);gl.drawArrays(gl.TRIANGLES,0,3);
   if(gl.getError())throw Error('S04 draw');
   return canvas;
 };
}
export {leftRig,sideRig};
