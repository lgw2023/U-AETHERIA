import {eyeDetail} from './eye-detail.mjs';
import {eyeAtlas} from './eye-atlas.mjs';
import {eyeBinding,eyeMotion,eyeCoverage} from './eye-coverage.mjs';

// Dedicated offline renderer with dynamic vertices for every part. Call
// only after the original clip has passed the mesh and safety checks.
export async function eyeReplay(model,profile,renderer,evaluate,batch){
  const binding=eyeBinding(model,profile);
  if(!binding)return null;
  const {rect:[x,y,w,h],gaze,moving,backing}=binding;
  const [width,height]=model.recipe.canvas.size;
  const collect=batch?.(binding.rect,5);
  const isolate=(frame,opacity)=>({...frame,parts:frame.parts.map(p=>({...p,opacity:opacity(p)}))});
  const sample=frame=>{
    renderer.draw(frame);
    const gl=renderer.gl,pixels=new Uint8Array(4*w*h);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,renderer.cache);
    try{
      gl.readPixels(x,height-y-h,w,h,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
      if(gl.isContextLost()||gl.getError()!==gl.NO_ERROR)throw Error('Eye readback failed');
    }finally{gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null)}
    return pixels;
  };
  // All buffers use the same WebGL row order, including the neutral mask.
  const atlas=await eyeAtlas(model,binding),inspect=eyeCoverage(w,h,atlas.neutral);
  const active=p=>moving.includes(p.id)?p.opacity:0;
  const still=p=>moving.includes(p.id)?0:p.opacity;
  const under=p=>Number(backing.includes(p.id));
  const replay=(values,time,save=false,frame=evaluate(values,time))=>{
    const center=evaluate({...values,[gaze]:0},time);
    if(frame.parts.some(p=>backing.includes(p.id)&&p.opacity!==0)||
      (model.bindings.blink&&values[model.bindings.blink.parameter]))
      throw Error('Expected isolated open-eye replay');
    const motion=eyeMotion(binding,frame,center,values[gaze]??0);
    const frames=[isolate(center,active),isolate(frame,active),isolate(frame,still),isolate(frame,under),frame];
    const [centered,movingPixels,stationary,underPixels,composite]=collect?collect(frames):frames.map(sample);
    const passes={centered,moving:movingPixels,stationary,backing:underPixels,composite};
    const basis=center.parts.find(p=>p.id===moving[0]).matrix;
    const {pixels:coverage,stats}=inspect({...passes,project:atlas.stationary(basis)});
    const pixels=profile.inkDetail===true?eyeDetail(w,h,passes,coverage):coverage;
    let image;
    if(save){
      image=renderer.read().slice();
      for(let row=0;row<h;row++){
        image.set(pixels.subarray(row*w*4,(row+1)*w*4),((height-y-h+row)*width+x)*4);
      }
    }
    return {motion,stats,passes,coverage,pixels,image};
  };
  return Object.assign(replay,{counts:atlas.counts,owner:atlas.owner});
}
