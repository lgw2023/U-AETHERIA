// Small dynamic surfaces. Upload premultiplied, disjoint texels before Studio skinning.
import {WebGLPoseRenderer} from '../webgl-adapter.mjs';
import {PoseEvaluator} from '../pose-runtime.mjs';
import {idle,targets} from '../shared-motion.mjs';
import {assemble} from './eyelid.mjs';
import {brow} from './brows.mjs';
import {tilt,sway,off,Swing,rate} from './sway.mjs';
export {off,Swing,rate};
import {Arms,gesture,rest} from './motion.mjs';
import {course,gait,Legs,section} from './gait.mjs';
export {gait,section};
import {boundMouth} from './mouth.mjs';
const keys=[[0,0],[1,0],[1.36,.22],[1.58,.22],[1.92,.78],[2.12,.78],[2.4,.07],[2.6,.42],[2.92,.67],[3.16,.23],[3.38,.56],[3.72,0],[4.4,0],[4.76,.32],[5.12,.84],[5.42,.18],[5.72,.62],[6,0],[6.3,.23],[6.65,.83],[6.8,.83],[6.94,0],[8,0]];
function aperture(t,ramp){
  for(let i=1;i<keys.length;i++)if(t<=keys[i][0]){
    const [a,x]=keys[i-1],[b,y]=keys[i];return x+(y-x)*ramp((t-a)/(b-a));
  }
  return 0;
}
const require=(ok,n)=>{if(!ok)throw Error(n)};
export function sequence(t){
  if(!Number.isFinite(t)||t<0)throw RangeError('time');
  t=t%8;
  const {breath,blink}=idle(t);
  // Let each look lead the corresponding tilt. Keep both active through closure.
  const ramp=x=>{x=Math.max(0,Math.min(x,1));return x*x*(3-2*x)};
  const pulse=(start,peak,end,back)=>ramp((t-start)/(peak-start))-ramp((t-end)/(back-end));
  const a=pulse(.35,1.94,2.75,3.98),b=pulse(4.2,5.86,6.65,8);
  const smile=pulse(.16,.85,2,3.6)+.84*pulse(5.4,6.38,7.12,7.92);
  const focus=pulse(3.08,3.72,4.24,4.85),shock=pulse(4.24,4.85,5.26,5.83);
  const lift=.24*smile+.85*shock,curve=.32*(smile+shock);
  const soft=.06*smile+.23*focus;
  return {walk:course(t),...gesture(t),...sway(t),head:tilt(t),breath,blink:blink+(1-blink)*soft,smile,open:aperture(t,ramp),
    gx:.9*pulse(.12,.85,2.65,3.54)-.72*pulse(4.05,4.8,6.57,7.65)-.36*focus,
    gy:-.52*a+.54*b+.12*focus,
    liftL:lift-.60*focus,liftR:lift-.51*focus,curveL:curve-.76*focus,curveR:curve-.69*focus};

}
export const neutral={walk:0,...rest,...off,head:0,breath:0,blink:0,gx:0,gy:0,open:0,smile:0,liftR:0,liftL:0,curveR:0,curveL:0};
export class SurfaceRig{
  constructor(canvas,model,profile,link,reference=false){
    require(model.recipeHash===(reference?link.reference:link.rig),'stale mesh');
    this.eyes=assemble(profile,link.base,model.recipe.canvas.size);
    this.legs=reference?null:new Legs(link.legs);
    this.arms=reference?null:new Arms(link.arms,model);this.model=model;this.canvas=canvas;this.ref=reference;
    this.engine=new WebGLPoseRenderer(canvas,{sharedCoverage:true,blendTransitions:new Map([
      ['UnderSkirt','behind'],['StrideL','over'],['SeamR','behind'],['UpperR','over']
    ])});
    this.pose=new PoseEvaluator(model.recipe,model.geometry);
    this.mouth=boundMouth(link,model.recipe.canvas.size);
    this.surfaces=[...this.eyes,this.mouth,...link.arches.map(brow)];
    this.slots=this.surfaces.map(e=>{
      if(!e)return null;
      const part=model.geometry.parts.find(p=>p.id===(reference?'Full':e.id??(e.side==='center'?link.speech:link.orbits[e.side])));
      require(part&&(reference||part.side===e.side),'wrong surface');
      const [x,y,X,Y]=part.bounds;
      require(x<=e.x&&y<=e.y&&X>=e.x+e.w&&Y>=e.y+e.h,'surface bounds');
      return {part,x:e.x-x,y:e.y-y,buffer:new Uint8Array(4*e.w*e.h)};
    });
  }
  async load(){
    const m=this.model;
    await this.engine.load(m.recipe.canvas.size,[...m.geometry.parts,...(this.legs?.parts??[]),...(this.arms?.parts??[])],p=>({key:p.id,url:m.textures[p.id]??this.arms.urls[p.id]??this.legs.urls[p.id]}));
    return this;
  }
  update(i,signal){
    const e=this.surfaces[i],slot=this.slots[i],s=this.engine;
    const key=signal.join(',');
    if(slot.key===key)return;
    const result=e.evaluate(...signal);
    const rgba=result.pixels,buf=slot.buffer;
    for(let j=0;j<e.w*e.h;j++){
      if(!this.ref&&!e.edit[j])continue;
      const k=4*j,a=rgba[k+3];
      buf[k+3]=a;for(let c=0;c<3;c++)buf[k+c]=Math.round(rgba[k+c]*a/255);
    }
    const gl=s.gl;
    gl.activeTexture(gl.TEXTURE0);
    gl.bindTexture(gl.TEXTURE_2D,s.layers.get(slot.part.id).texture);
    // On the shared reference chart the empty eye padding intersects the brow boxes.
    const skip=this.ref&&i<2?556-e.y:0;
    gl.texSubImage2D(gl.TEXTURE_2D,0,slot.x,slot.y+skip,e.w,e.h-skip,gl.RGBA,gl.UNSIGNED_BYTE,buf.subarray(4*e.w*skip));
    require(gl.getError()===gl.NO_ERROR,'dynamic surface upload');
    slot.key=key;slot.result=result;s.frameKey=null; // identical bones may have different paint
  }
  render(p,{mode='full',side='both',fault='',read=false}={}){
    require(Object.keys(neutral).every(k=>Number.isFinite(p[k])&&p[k]<=1&&p[k]>=(['walk','raise','gather','blink','open','smile'].includes(k)?0:-1)),'invalid normalized controls');
    require(['both','left','right'].includes(side),'invalid side');
    const values=targets(this.model.bindings,{head:p.head,breath:p.breath},{research:true});
    for(const name in off)values[name]=p[name];
    const frame=this.pose.evaluate(values);
    for(const [i,e] of this.eyes.entries()){
      this.update(i,[side==='both'||e.side===side?p.blink:0,p.gx*e.limits[0],p.gy*e.limits[1],mode]);
      if(fault==='fixed'){
        const q=this.slots[i].part;
        frame.parts.find(x=>x.id===q.id).vertices=q.geometry.vertices;
      }
    }
    if(this.mouth)this.update(2,[p.open,p.smile,['spill','leak','noCorners','noWarm','hideInside'].includes(fault)?fault:'full']);
    const browMode=['noInk','overHair'].includes(fault)?fault:'';
    this.update(3,[p.liftR,p.curveR,browMode]);
    this.update(4,[p.liftL,p.curveL,browMode]);
    if(this.mouth&&fault==='pin'){
      const q=this.slots[2].part;
      frame.parts.find(x=>x.id===q.id).vertices=q.geometry.vertices;
    }
    if(fault==='collar'){
      const part=frame.parts.find(x=>x.id==='Collar');
      part.vertices=part.vertices.map(([x,y])=>[x,y+5]);
    }
    const s=this.engine;
    if((fault==='over')!==!!this.over){this.over=fault==='over';s.sharedCoverage=!this.over;s.frameKey=null}
    const g=p.stride??gait(p.walk,p.low,p.high);
    this.arms?.apply(frame,{...p,lean:p.lean*.68+.28*g.weight},g);
    this.legs?.apply(frame,g);
    if(this.legs)frame.parts.splice(this.model.geometry.parts.length,0,...frame.parts.splice(-this.legs.parts.length));
    s.draw(frame,{forcePresent:true});
    return read?s.read().slice():frame;
  }
  dispose(){this.engine.dispose();return this.engine.ownership()}
}
