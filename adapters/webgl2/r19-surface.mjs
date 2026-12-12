// Indexed local evaluator. Only the control lattice changes between frames.
import {FrameGate} from '../../web/pose-runtime.mjs';

const vertex = `#version 300 es
precision highp float;
uniform highp sampler2D grid;
uniform int cols;
void main(){
  vec2 p=texelFetch(grid,ivec2(gl_VertexID%cols,gl_VertexID/cols),0).xy;
  gl_Position=vec4((p+.5)/vec2(282.,-364.)+vec2(-1.,1.),0,1);
}`;

export class Surface {
  gate = new FrameGate();
  resources = [];
  textures = new Map();
  indices = new Map();
  pending = [];
  elapsed = [];
  invalid = 0;
  bytes = {paint:0,grid:0,index:0,attachments:0};
  constructor(canvas, fragment, diagnostic=false) {
    const gl = this.gl = canvas.getContext('webgl2',{alpha:true,premultipliedAlpha:true,
      antialias:false,depth:false,stencil:false});
    if (!gl) throw Error('WebGL2 unavailable');
    const info = gl.getExtension('WEBGL_debug_renderer_info');
    this.timer = gl.getExtension('EXT_disjoint_timer_query_webgl2');
    this.caps = {float:!!gl.getExtension('EXT_color_buffer_float'),timer:!!this.timer,
      outputs:gl.getParameter(gl.MAX_DRAW_BUFFERS),
      renderer:gl.getParameter(info?.UNMASKED_RENDERER_WEBGL??gl.RENDERER)};
    this.diagnostic = diagnostic;
    if (diagnostic && (!this.caps.float || this.caps.outputs<4)) throw Error('No four-target float diagnostics');
    try {
      const p=this.program=this.alloc('Program');
      for (const [type,code] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]) {
        const s=gl.createShader(type);
        gl.shaderSource(s,code);
        gl.compileShader(s);
        const error=gl.getShaderInfoLog(s);
        const ok=gl.getShaderParameter(s,gl.COMPILE_STATUS);
        if(ok) gl.attachShader(p,s);
        gl.deleteShader(s);
        if(!ok)throw Error(error);
      }
      gl.linkProgram(p);
      if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
      gl.useProgram(p);
      this.uniform={};
      for(let i=0;i<gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i++){
        const {name}=gl.getActiveUniform(p,i);
        this.uniform[name]=gl.getUniformLocation(p,name);
      }
      ['grid','first','second','flowA','flowB'].forEach((k,i)=>gl.uniform1i(this.uniform[k],i));
      gl.uniform1i(this.uniform.diagnose,Number(diagnostic));
      this.grid=this.texture(16,40,null,'grid');
      if(diagnostic) {
        gl.bindFramebuffer(gl.FRAMEBUFFER,this.alloc('Framebuffer'));
        const slots=[];
        for(let i=0;i<4;i++){
          const tex=this.texture(canvas.width,canvas.height,null,'attachments');
          slots.push(gl.COLOR_ATTACHMENT0+i);
          gl.framebufferTexture2D(gl.FRAMEBUFFER,slots[i],gl.TEXTURE_2D,tex,0);
        }
        gl.drawBuffers(slots);
        if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)throw Error('Float MRT incomplete');
      }
      this.gate.start();
    } catch(error) { this.dispose(); throw error; }
  }
  alloc(type) {
    const obj=this.gl['create'+type]();
    if (!obj)throw Error('Failed to allocate '+type);
    this.resources.push([type,obj]);
    return obj;
  }
  texture(w,h,data,key) {
    const gl=this.gl,t=this.alloc('Texture');
    gl.bindTexture(gl.TEXTURE_2D,t);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MIN_FILTER,gl.NEAREST);
    gl.texParameteri(gl.TEXTURE_2D,gl.TEXTURE_MAG_FILTER,gl.NEAREST);
    gl.texImage2D(gl.TEXTURE_2D,0,gl.RGBA32F,w,h,0,gl.RGBA,gl.FLOAT,data);
    this.bytes[key]+=16*w*h;
    return t;
  }
  load(spec,images) {
    if(this.dead||this.textures.size)throw Error('Requires a fresh context binding');
    const gl=this.gl;
    const {flow,paint}=spec.phases??{flow:32,paint:32};
    if(![0,32].includes(flow)||![0,32].includes(paint))throw Error('Unsupported sample phases');
    gl.useProgram(this.program);
    gl.uniform1i(this.uniform.phaseFlow,Number(flow===32));
    gl.uniform1i(this.uniform.phasePaint,Number(paint===32));
    for(const [name,[w,h]] of Object.entries(spec.images)){
      this.textures.set(name,this.texture(w,h,images[name],'paint'));
    }
    for(const [key,idx] of Object.entries(spec.indices)){
      const buffer=this.alloc('Buffer');
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,buffer);
      gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,new Uint16Array(idx),gl.STATIC_DRAW);
      this.indices.set(key,{buffer,count:idx.length});
      this.bytes.index+=idx.length*2;
    }
    if(gl.getError())throw Error('Upload failed');
  }
  stop() {
    this.gate.stop();
    if(!this.dead&&!this.gl.isContextLost())this.gl.clear(this.gl.COLOR_BUFFER_BIT);
  }
  draw(ticket,packet,timed=false) {
    const gl=this.gl;
    if(this.dead||gl.isContextLost()||!this.gate.accept(ticket))return false;
    const query=timed&&this.timer&&this.pending.length<8?gl.createQuery():null;
    if(query)gl.beginQuery(this.timer.TIME_ELAPSED_EXT,query);
    let upload=0,submit=0;
    try {
      gl.clear(gl.COLOR_BUFFER_BIT);
      if(Array.isArray(packet)){
        if(this.diagnostic)throw Error('Diagnostic layers require independent targets');
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE,gl.ONE_MINUS_SRC_ALPHA);
      }
      for(const layer of Array.isArray(packet)?packet:[packet]){
        const result=this.layer(layer);
        upload+=result.upload;
        submit+=result.submit;
      }
    } finally {
      gl.disable(gl.BLEND);
      if(query){gl.endQuery(this.timer.TIME_ELAPSED_EXT);this.pending.push(query);}
    }
    return {upload,submit};
  }
  layer(packet){
    const gl=this.gl;
    const {rows,cols,grid,kind,u,q,transforms,images,box}=packet;
    if(rows>20||cols>16||grid.length!==8*rows*cols||!grid.every(Number.isFinite)||
        !(u>=0&&u<=1)||!Number.isFinite(q)) throw Error('Invalid pose');
    const t=performance.now(), loc=this.uniform;
    const {buffer,count}=this.indices.get(rows+'x'+cols);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,buffer);
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D,this.grid);
    gl.texSubImage2D(gl.TEXTURE_2D,0,0,0,cols,2*rows,gl.RGBA,gl.FLOAT,grid);
    for(let i=0;i<4;i++){
      gl.activeTexture(gl.TEXTURE1+i);
      gl.bindTexture(gl.TEXTURE_2D,this.textures.get(images[i]??images[0]));
    }
    gl.uniform1i(loc.kind,kind);
    gl.uniform1i(loc.rows,rows);
    gl.uniform1i(loc.cols,cols);
    gl.uniform1f(loc.u,u);
    gl.uniform1f(loc.q,q);
    for(let i=0;i<3;i++)gl.uniform4fv(loc[['transformA','transformB','crop'][i]],transforms[i]);
    const w=gl.canvas.width,h=gl.canvas.height;
    gl.uniform2f(loc.size,w,h);
    gl.viewport(0,0,w,h);
    const start=performance.now();
    const [x,y,r,b]=box;
    gl.enable(gl.SCISSOR_TEST);
    const l=Math.round(x*w/564),top=Math.round(y*h/728);
    gl.scissor(l,h-Math.round(b*h/728),Math.round(r*w/564)-l,Math.round(b*h/728)-top);
    gl.drawElements(gl.TRIANGLES,count,gl.UNSIGNED_SHORT,0);
    gl.disable(gl.SCISSOR_TEST);
    return {upload:start-t,submit:performance.now()-start};
  }
  poll(){
    if(!this.timer)return;
    const gl=this.gl,bad=gl.getParameter(this.timer.GPU_DISJOINT_EXT);
    this.pending=this.pending.filter(query=>{
      if(!bad&&!gl.getQueryParameter(query,gl.QUERY_RESULT_AVAILABLE))return true;
      if(bad)this.invalid++;
      else this.elapsed.push(gl.getQueryParameter(query,gl.QUERY_RESULT)/1e6);
      gl.deleteQuery(query);
      return false;
    });
  }
  read([x,y,r,b]){
    if(!this.diagnostic||this.dead)throw Error('Diagnostic session required');
    const gl=this.gl,n=(r-x)*(b-y)*4, data=new Float32Array(4*n);
    for(let i=0;i<4;i++){
      gl.readBuffer(gl.COLOR_ATTACHMENT0+i);
      gl.readPixels(x,728-b,r-x,b-y,gl.RGBA,gl.FLOAT,data,i*n);
    }
    if(gl.getError())throw Error('Readback failed');
    return data;
  }
  dispose(){
    if(this.dead)return;
    this.stop();
    this.dead=true;
    const gl=this.gl;
    for(const q of this.pending)gl.deleteQuery(q);
    this.pending=[];
    gl.useProgram(null);
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,null);
    for(const [type,obj] of this.resources.reverse())gl['delete'+type](obj);
    this.survivors=this.resources.filter(([type,obj])=>gl['is'+type](obj)).length;
    this.resources=[];
    this.textures.clear();
    this.indices.clear();
    for(const key in this.bytes)this.bytes[key]=0;
  }
}

// Continuous pose clock for the registered shoulder + placket chart.
// Uses static donor rows, no angle-indexed pixels or per-frame UV maps.
export function pose(spec,yaw) {
  if(!(yaw>=60&&yaw<=70))throw Error('Outside calibrated local preview');
  const u=(yaw<=67.5?(yaw-45)*23.5/22.5:23.5+(yaw-67.5)*21.5/22.5)/45;
  const {rows,cols,keys,attributes}=spec;
  const n=rows*cols*4,grid=new Float32Array(n*2);
  for(let i=0;i<n;i++)grid[i]=keys[0][i]*(1-u)+keys[1][i]*u;
  grid.set(attributes,n);
  return {...spec,q:yaw,u,grid};
}

export function sleevePose(spec,yaw) {
  const u=(yaw<=67.5?(yaw-45)*23.5/22.5:23.5+(yaw-67.5)*21.5/22.5)/45;
  const v=Math.min(1,u/.83), turn=v*v*(3-2*v);
  const socket=u<.5?425+12*u:431+18*(u-.5);
  const hinge=spec.rest[1][3]-turn*51;
  const n=spec.rows*spec.cols*4,grid=new Float32Array(n*2);
  let k=0;
  spec.rest.forEach(([height,...row],i)=>{
    const y=height+(i>=3&&i<=5?6*u:0);
    const dx=turn*[46,51,55,62,65,72,77][i];
    for(const x of [210,...row.map(x=>x-dx),420]){
      grid[k++]=x;
      grid[k++]=y;
      grid[k++]=-3;
      grid[k++]=-3-.25*(y-socket)-.045*(x-hinge);
    }
  });
  grid.set(spec.attributes,n);
  return {...spec,q:yaw,u,grid};
}
