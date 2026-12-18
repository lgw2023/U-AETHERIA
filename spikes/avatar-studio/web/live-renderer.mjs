import {WebGLPoseRenderer} from './webgl-adapter.mjs';

// Keep the original viewport and sample locations even for small audit passes.
// The scratch framebuffer is private until the entire frame has passed.
export class LiveRenderer extends WebGLPoseRenderer {
  present() {} // Suppress the adapter's automatic blit after intermediate draws.

  publish(){
    super.present();
    this.check();
  }

  check(){
    const gl=this.gl;
    if(gl.isContextLost()||gl.getError()!==gl.NO_ERROR)throw Error('Live framebuffer unavailable');
  }

  pass(frame,box){
    const gl=this.gl;
    // No partial draw may satisfy a later full-frame cache hit, or vice versa.
    this.frameKey=null;
    if(box){
      gl.enable(gl.SCISSOR_TEST);
      gl.scissor(...box);
    }
    try{this.draw(frame)}
    finally{
      this.frameKey=null;
      if(box)gl.disable(gl.SCISSOR_TEST);
    }
  }

  // For fixed anchors the neutral mask and all subsequent lookups are
  // contained in this square plus the one-pixel four-neighbour halo.
  // Moving anchors, ownership probes and diagnostic composites use full reads.
  cover(frame,region){
    const {width,height}=this.canvas,gl=this.gl;
    if(!region||region.follow!=null){
      this.pass(frame);
      return this.read();
    }
    const {at,radius}=region,r=radius+1;
    const x=Math.floor(at[0])-r,y=height-1-Math.floor(at[1])-r,w=2*r+1;
    if(x<0||y<0||x+w>width||y+w>height){
      this.pass(frame);
      return this.read();
    }
    this.pass(frame,[x,y,w,w]);
    const pixels=this.coverPixels??=new Uint8Array(4*width*height);
    gl.bindFramebuffer(gl.READ_FRAMEBUFFER,this.cache);
    gl.pixelStorei(gl.PACK_ROW_LENGTH,width);
    try{
      gl.readPixels(x,y,w,w,gl.RGBA,gl.UNSIGNED_BYTE,pixels,4*(y*width+x));
    }finally{
      gl.pixelStorei(gl.PACK_ROW_LENGTH,0);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER,null);
    }
    this.check();
    this.report.readbacks++;
    return pixels;
  }

  // Collect equal-sized windows in WebGL row order. The last pass must
  // leave the full composite available for publication after eye inspection.
  eyeBatch([x,top,w,h],count){
    const gl=this.gl,y=this.canvas.height-top-h;
    if(h*count>gl.getParameter(gl.MAX_TEXTURE_SIZE))return null;
    gl.activeTexture(gl.TEXTURE0);
    const texture=this.allocateTexture(w,h*count);
    const atlas=this.own('Framebuffer');
    gl.bindFramebuffer(gl.FRAMEBUFFER,atlas);
    gl.framebufferTexture2D(gl.FRAMEBUFFER,gl.COLOR_ATTACHMENT0,gl.TEXTURE_2D,texture,0);
    if(gl.checkFramebufferStatus(gl.FRAMEBUFFER)!==gl.FRAMEBUFFER_COMPLETE)
      throw Error('Incomplete eye atlas');
    gl.bindFramebuffer(gl.FRAMEBUFFER,null);
    const stride=w*h*4,bytes=new Uint8Array(stride*count);
    const windows=Array.from({length:count},(_,i)=>bytes.subarray(i*stride,(i+1)*stride));
    return frames=>{
      if(frames.length!==count)throw Error('Missing eye pass');
      frames.forEach((frame,i)=>{
        this.pass(frame,i===count-1?null:[x,y,w,h]);
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER,this.cache);
        gl.bindFramebuffer(gl.DRAW_FRAMEBUFFER,atlas);
        gl.blitFramebuffer(x,y,x+w,y+h,0,i*h,w,(i+1)*h,gl.COLOR_BUFFER_BIT,gl.NEAREST);
      });
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER,atlas);
      gl.readPixels(0,0,w,h*count,gl.RGBA,gl.UNSIGNED_BYTE,bytes);
      gl.bindFramebuffer(gl.FRAMEBUFFER,null);
      this.check();
      this.report.readbacks++;
      return windows;
    };
  }
}
