import {LiveAttention} from './live-attention.mjs';
import {MotionSafety} from './motion-safety.mjs';
import {PoseEvaluator} from './pose-runtime.mjs';
import {tiltEvaluator} from './tilt-recovery.mjs';
import {WebGLPoseRenderer} from './webgl-adapter.mjs';
import {eyeReplay} from './eye-replay.mjs';

function patch(context,[x,y,w,h],pixels){
  const image=context.createImageData(w,h);
  for(let i=0;i<pixels.length;i+=4){
    const alpha=pixels[i+3];
    if(!alpha)continue;
    const dest=4*w*(h-1-Math.floor(i/(4*w)))+i%(4*w);
    for(let k=0;k<3;k++)image.data[dest+k]=Math.round(255*pixels[i+k]/alpha);
    image.data[dest+3]=alpha;
  }
  context.putImageData(image,x,y);
}

// Coverage and eye passes stay on an offscreen canvas. A rejected frame
// terminates this session before touching the last good presentation.
export async function createLiveStage(canvas,item,mode){
  const {model,profile,modes,eye}=item,settings=modes[mode];
  const player=new LiveAttention(model.bindings,settings);
  const audit=new MotionSafety(model,profile);
  const evaluator=new PoseEvaluator(model.recipe,model.geometry);
  const evaluate=settings.plan?tiltEvaluator(model,evaluator,settings.plan):
    (values,time)=>evaluator.evaluate(values,time,{meshTargets:true});
  const renderer=new WebGLPoseRenderer(document.createElement('canvas'),{sharedCoverage:model.sharedCoverage});
  const size=model.recipe.canvas.size;
  const parts=model.geometry.parts.map(p=>({...p,deformation:true}));
  let replay;
  try{
    await renderer.load(size,parts,p=>({key:p.id,url:model.textures[p.id]}));
    replay=await eyeReplay(model,eye,renderer,evaluate);
  }catch(error){renderer.dispose();throw error}
  [canvas.width,canvas.height]=size;
  const context=canvas.getContext('2d');
  let stopped=false;
  function dispose(){stopped=true;renderer.dispose()}
  function step(time,event,dark=true){
    const index=audit.count;
    if(stopped||(!index&&(time!==0||event)))throw Error('Expected live session starting at neutral');
    const row=player.sample(time,event);
    const frame=evaluate(row.values,time);
    const readCover=ids=>{
      renderer.draw(ids?{...frame,parts:frame.parts.map(p=>ids.includes(p.id)?p:{...p,opacity:0})}:frame);
      return renderer.read();
    };
    const expected=row.expected&&evaluate(row.expected,time);
    const check=audit.inspect(frame,{index,readCover,expected,identify:true,
      interrupt:row.interrupt,recovering:index>0});
    const result={...row,...check};
    if(check.findings.length){dispose();return result}
    const eyes=replay?.(row.values,time);
    if(eyes){
      result.eye={...eyes.stats,error:eyes.motion.error};
      if(eyes.stats.remaining||eyes.stats.excluded||eyes.motion.error>=.5){
        result.findings.push({index,kind:'eye',...result.eye});
        dispose();return result;
      }
      renderer.present();
    }else renderer.draw(frame,{forcePresent:true});
    context.globalCompositeOperation='copy';
    context.drawImage(renderer.canvas,0,0);
    if(eyes)patch(context,eye.rect,dark?eyes.pixels:eyes.coverage);
    return result;
  }
  return {step,dispose};
}
