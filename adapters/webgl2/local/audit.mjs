import {LocalComposite,shaders} from './composite.mjs';

const check=(v,msg)=>{if(!v)throw Error(msg);};
const pause=ms=>new Promise(f=>setTimeout(f,ms));
const spec=await (await fetch('binding.json')).json();
const raw=await (await fetch('binding.bin')).arrayBuffer();
let cursor=0;
function take(Type,n) {
    const array=new Type(raw,cursor,n);
    cursor+=array.byteLength;
    return array;
}
spec.work=take(Uint8Array,4*spec.width*spec.height);
for(const t of spec.tiles) {
    t.planes=take(Uint8Array,t.w*t.h*40);
    t.trace=take(Float32Array,t.w*t.h);
    t.columns=take(Float32Array,4*t.w);
}
check(cursor===raw.byteLength,'excess data');
const canvas=document.querySelector('canvas');
const src=await shaders(spec.kind);
const create=()=>new LocalComposite(canvas,spec,src);
const renderer=create(), gl=renderer.gl;
const dbg=gl.getExtension('WEBGL_debug_renderer_info');
const timer=gl.getExtension('EXT_disjoint_timer_query_webgl2');
const {width:w,height:h,poses}=spec;
function read() {
    const data=new Uint8Array(w*h*4+renderer.tiles.reduce((n,t)=>n+t.w*t.h*(renderer.mouth?36:20),0));
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
    gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,data);
    let at=w*h*4;
    for(const t of renderer.tiles) {
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER,t.fbo);
        gl.readBuffer(gl.COLOR_ATTACHMENT0);
        gl.readPixels(0,0,t.w,t.h,gl.RGBA,gl.UNSIGNED_BYTE,data,at);
        at+=4*t.w*t.h;
        gl.readBuffer(gl.COLOR_ATTACHMENT1);
        gl.readPixels(0,0,t.w,t.h,gl.RGBA,gl.FLOAT,new Float32Array(data.buffer,at));
        at+=16*t.w*t.h;
        if(renderer.mouth){
            gl.readBuffer(gl.COLOR_ATTACHMENT2);
            gl.readPixels(0,0,t.w,t.h,gl.RGBA,gl.FLOAT,new Float32Array(data.buffer,at));
            at+=16*t.w*t.h;
        }
    }
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
    check(gl.getError()===gl.NO_ERROR,'read');
    return data;
}
function reject(f) {
    try {f();} catch {return;}
    throw Error('expected rejection');
}
function retire(r) {
    const objects=[...r.resources];
    r.dispose();r.dispose();
    check(objects.every(([k,v])=>!gl['is'+k](v)) && !r.bytes,'release');
    reject(()=>r.draw(poses[0]));
    return objects.length;
}

window.verify=async()=>{
    const info={version:gl.getParameter(gl.VERSION),device:gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL),
                bytes:renderer.bytes,resources:renderer.resources.length};
    for(const [i,pose] of poses.entries()) {
        renderer.draw(pose);
        const frame=read();
        const result=await fetch('frame/'+i,{method:'POST',body:frame});
        check(result.ok,'frame '+i);
    }
    renderer.draw(poses[0]);
    const prev=read(), bad=structuredClone(poses[0]);
    bad.at(-1)[0]=NaN;
    reject(()=>renderer.draw(bad));
    bad.at(-1)[0]=0; bad.at(-1)[1]=renderer.mouth?1.01:spec.tiles.at(-1).dx+1;
    reject(()=>renderer.draw(bad));
    check(read().every((v,i)=>v===prev[i]),'partial write');
    if(renderer.mouth){
        for(const p of [[-1,0,0],[0,0,Infinity],[0,0,1.01],[0,0],Array(3)])
            reject(()=>renderer.draw([...poses[0].slice(0,-1),p]));
        check(read().every((v,i)=>v===prev[i]),'mouth rejection');
    }
    return info;
};
window.bench=async n=>{
    check(timer,'GPU timer unavailable');
    const heap=()=>performance.memory.usedJSHeapSize;
    const pending=[],gpu=[],cpu=[],interval=[];
    function poll() {
        check(!gl.getParameter(timer.GPU_DISJOINT_EXT),'disjoint');
        while(pending.length && gl.getQueryParameter(pending[0],gl.QUERY_RESULT_AVAILABLE)){
            const q=pending.shift();
            gpu.push(gl.getQueryParameter(q,gl.QUERY_RESULT)/1e6);
            gl.deleteQuery(q);
        }
    }
    const before=heap(),start=performance.now();
    let last=start,peak=0;
    for(let i=0;i<n;i++) {
        await new Promise(requestAnimationFrame);
        poll();
        const q=gl.createQuery();
        gl.beginQuery(timer.TIME_ELAPSED_EXT,q);
        const t=performance.now();
        renderer.draw(poses[i%poses.length]);
        cpu.push(performance.now()-t);
        gl.endQuery(timer.TIME_ELAPSED_EXT);
        pending.push(q);
        peak=Math.max(peak,pending.length);
        interval.push(t-last); last=t;
    }
    const fence=gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE,0);
    gl.flush();
    for(;;){
        await pause(2);poll();
        const s=gl.clientWaitSync(fence,0,0);
        check(s!==gl.WAIT_FAILED && performance.now()-last<5000,'drain');
        if(!pending.length && s!==gl.TIMEOUT_EXPIRED)break;
    }
    gl.deleteSync(fence);
    check(gl.getError()===gl.NO_ERROR && gpu.length===n,'bench');
    return {cpu,gpu,interval,peak,elapsed:performance.now()-start,heap:[before,heap()]};
};
window.release=()=>{
    renderer.draw(poses[0]);
    const expected=read(), retired=[retire(renderer)];
    for(let i=0;i<3;i++) {
        const r=create();
        r.draw(poses[0]);
        const v=new Uint8Array(w*h*4);
        gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,v);
        check(v.every((c,j)=>c===expected[j]),'restart');
        retired.push(retire(r));
    }
    check(gl.getError()===gl.NO_ERROR,'lifecycle');
    return retired;
};
window.loss=async()=>{
    const r=create();
    r.draw(poses[0]);
    const lost=new Promise(resolve=>canvas.addEventListener('webglcontextlost',resolve,{once:true}));
    gl.getExtension('WEBGL_lose_context').loseContext();
    await Promise.race([lost,pause(1500)]);
    check(gl.isContextLost() && r.lost,'context loss');
    reject(()=>r.draw(poses[0]));
    r.dispose();
    return true;
};
