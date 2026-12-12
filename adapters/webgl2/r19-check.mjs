import {Surface,pose,sleevePose} from './r19-surface.mjs';

const get = path=>fetch(path).then(r=>{if(!r.ok)throw Error(path);return r;});
const frame=()=>new Promise(resolve=>requestAnimationFrame(resolve));
const now=()=>performance.now();
const encode=view=>{
  let raw='';
  const a=new Uint8Array(view.buffer);
  for(let i=0;i<a.length;i+=8192)raw+=String.fromCharCode(...a.subarray(i,i+8192));
  return btoa(raw);
};
const spec=await (await get('/spec.json')).json();
const source=await (await get('/adapters/webgl2/r19-surface.frag')).text();
const images={};
const canvas=document.querySelector('canvas');
const load=async names=>{
  for(const name of names)if(!images[name])images[name]=new Float32Array(await (await get('/'+name+'.bin')).arrayBuffer());
};
let engine;
export async function start(diagnostic) {
  const t=now();
  engine=new Surface(canvas,source,diagnostic);
  const init=now()-t;
  const needed=diagnostic?Object.keys(spec.images):[...spec.live.images,"lining"];
  await load(needed);
  const upload=now();
  engine.load({...spec,images:Object.fromEntries(needed.map(n=>[n,spec.images[n]]))},images);
  for(const name in images)delete images[name];
  return {caps:engine.caps,phases:spec.phases,init,upload:now()-upload,bytes:{...engine.bytes}};
}
export function check(i){
  const input=spec.cases[i];
  const live=input.kind===3;
  const packet=live?pose(spec.live,input.q):input.kind===5?sleevePose(spec.sleeve,input.q):{...input,grid:new Float32Array(input.grid)};

  if(!engine.draw(engine.gate.issue(),packet))throw Error('Rejected');
  const t=now(),pixels=engine.read(input.box),ms=now()-t;
  const gl=engine.gl;
  const fb=gl.getParameter(gl.FRAMEBUFFER_BINDING);
  const scratch=gl.createFramebuffer();
  gl.bindFramebuffer(gl.FRAMEBUFFER,scratch);
  gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,engine.grid,0);
  const actual=new Float32Array(packet.grid.length);
  gl.readPixels(0,0,packet.cols,2*packet.rows,gl.RGBA,gl.FLOAT,actual);
  gl.bindFramebuffer(gl.FRAMEBUFFER,fb);
  gl.deleteFramebuffer(scratch);
  const vertices=Math.max(...actual.map((v,j)=>Math.abs(v-input.grid[j])));
  gl.uniform1i(engine.uniform.coordinates,1);
  engine.draw(engine.gate.issue(),packet);
  const [x,y,r,b]=input.box;
  const coords=new Float32Array(4*(r-x)*(b-y));
  gl.readBuffer(gl.COLOR_ATTACHMENT1);
  gl.readPixels(x,728-b,r-x,b-y,gl.RGBA,gl.FLOAT,coords);
  gl.uniform1i(engine.uniform.coordinates,0);
  let xy=0;
  for(let j=0,k=0;j<b-y;j++)for(let i=0;i<r-x;i++,k+=4){
    xy=Math.max(xy,Math.abs(coords[k]-(x+i)),Math.abs(coords[k+1]-(b-j-1)));
  }
  if(gl.getError())throw Error('Coordinate diagnostics');
  return {vertices,xy,ms,pixels:encode(pixels)};
}
export function end(){
  const a=engine.gate.issue(),b=engine.gate.issue();
  const stale=!engine.draw(a,null);
  engine.stop();
  engine.gate.start();
  const revoked=!engine.draw(b,null);
  const pending=engine.gate.issue();
  engine.dispose();
  engine.dispose();
  const disposed=!engine.draw(pending,null);
  for(const name in images)delete images[name];
  const gl=engine.gl;
  return {stale,revoked,disposed,survivors:engine.survivors,bytes:engine.bytes,queries:engine.pending.length,
          images:engine.textures.size,indices:engine.indices.size,error:gl.getError()};
}
export async function play(w,h,hz,count){
  canvas.width=w; canvas.height=h;
  const gl=engine.gl;
  const samples=[],times=[];
  engine.elapsed=[];
  engine.invalid=0;
  let last=-Infinity,origin;
  while(samples.length<count+8){
    const stamp=await frame();
    if(stamp-last<1000/hz-2)continue;
    last=stamp;
    origin??=stamp;
    engine.poll();
    const start=now(),yaw=65-5*Math.cos((stamp-origin)*.003);
    const p=pair(yaw),cpu=now()-start;
    const draw=engine.draw(engine.gate.issue(),p,samples.length>=8);
    if(!draw)throw Error('Rejected live pose');
    times.push(start);
    samples.push({yaw,cpu,...draw});
  }
  // One fence at the end of a burst. No readPixels in the paced loop.
  const t=now(),fence=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0);
  gl.flush();
  for(;;){
    const status=gl.clientWaitSync(fence,0,0);
    if(status===gl.WAIT_FAILED||now()-t>5000)throw Error('GPU fence failed');
    if(status!==gl.TIMEOUT_EXPIRED)break;
    await frame();
  }
  gl.deleteSync(fence);
  const drain=now()-t;
  for(let i=0;i<12&&engine.pending.length;i++){await frame();engine.poll();}
  const read=[];
  const pixels=new Uint8Array(w*h*4);
  for(let i=0;i<12;i++){
    engine.draw(engine.gate.issue(),pair(60+i*.75));
    const begin=now();
    gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    read.push(now()-begin);
  }
  if(!pixels.some(x=>x)||gl.getError())throw Error('Empty live output or WebGL failure');
  return {w,h,hz,drain,read,samples:samples.slice(8),interval:times.slice(8).map((t,j)=>t-times[j+7]),
          gpu:engine.elapsed,invalid:engine.invalid,pending:engine.pending.length,bytes:{...engine.bytes}};
}

const pair=yaw=>[sleevePose(spec.sleeve,yaw),pose(spec.live,yaw)];
export function sample(w,h,yaw){
  canvas.width=w;canvas.height=h;
  const gl=engine.gl;
  engine.draw(engine.gate.issue(),pair(yaw));
  const pixels=new Uint8Array(w*h*4);
  gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
  return encode(pixels);
}
