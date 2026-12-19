import {LiveAttention} from './live-attention.mjs';
import {MotionSafety} from './motion-safety.mjs';
import {PoseEvaluator} from './pose-runtime.mjs';
import {tiltEvaluator} from './tilt-recovery.mjs';
import {LiveRenderer} from './live-renderer.mjs';
import {eyeReplay} from './eye-replay.mjs';
import {PoseCadence} from './cadence.mjs';
import {AvatarSignal} from './avatar-signal.mjs';
import {idle} from './shared-motion.mjs';

// Compare the checked, bound controls in fractions of their own range.
// Never advance the takeover reference on an unpresented idle sample.
export class LivePlayback {
  constructor(bindings,settings,exhaustive=false,binding=null){
    this.signal=binding&&new AvatarSignal(binding);
    this.player=new LiveAttention(bindings,settings);
    this.cadence=new PoseCadence();
    this.exhaustive=exhaustive;
    this.time=0;
    this.displayedSequence=0;
    this.modulated=0;
    this.pulses=0;
    this.lastPulse=null;
  }

  pose(values,attending){
    const fraction=name=>{
      const b=this.player.bindings[name];
      const value=b?values[b.parameter]:0;
      return value?value/Math.abs(b.limits[value<0?0:1]):0;
    };
    return {gx:fraction('gaze'),gy:0,tilt:fraction('head'),lean:0,breath:fraction('breath'),attending};
  }

  next(time,event){
    if(!Number.isFinite(time)||time<this.time)throw Error('Invalid live clock');
    this.time=time;
    const interacting=!!event||this.player.phase!=='idle';
    const base=this.signal?this.signal.project(idle(time),time,interacting):idle(time);
    const key=this.signal&&[this.signal.expires?this.signal.command:null,
      this.signal.phase,this.signal.style,this.signal.invite?.event].join('/');
    const changed=this.signal&&key!==this.signalKey;
    this.signalKey=key;
    if(!this.exhaustive&&!interacting&&!changed&&!this.signal?.invite&&this.signal?.phase!=='speaking'){
      const pose=this.pose(this.player.map(base),false);
      if(!this.cadence.due(time*1000,pose))return null;
    }
    return this.player.sample(time,event,base);
  }

  presented(row){
    if(this.signal){
      this.displayedSequence=this.signal.expires?this.signal.sequence:0;
      if(this.displayedSequence&&row.phase==='idle'){
        const baseline=this.player.map(idle(row.time));
        const keys=new Set([...Object.keys(baseline),...Object.keys(row.values)]);
        if([...keys].some(k=>Math.abs((baseline[k]??0)-(row.values[k]??0))>1e-6)){
          this.modulated++;
          if(this.signal.invite&&this.signal.invite.event!==this.lastPulse){
            this.lastPulse=this.signal.invite.event;
            this.pulses++;
          }
        }
      }
    }
    this.cadence.presented(row.time*1000,this.pose(row.values,row.phase!=='idle'));
  }
}

function eyePatch(context,[x,y,w,h]){
  const image=context.createImageData(w,h),data=image.data;
  return pixels=>{
    let i=0;
    for(let row=h-1;row>=0;row--){
      for(let dest=row*4*w,end=dest+4*w;dest<end;dest+=4,i+=4){
        const alpha=pixels[i+3];
        if(alpha===255){
          data[dest]=pixels[i];data[dest+1]=pixels[i+1];data[dest+2]=pixels[i+2];
        }else{
          for(let k=0;k<3;k++)data[dest+k]=alpha?Math.round(255*pixels[i+k]/alpha):0;
        }
        data[dest+3]=alpha;
      }
    }
    context.putImageData(image,x,y);
  };
}

// Coverage and eye passes stay on an offscreen canvas. A rejected frame
// terminates this session before touching the last good presentation.
export async function createLiveStage(canvas,item,mode,{exhaustive=false,binding=null}={}){
  const {model,profile,modes,eye}=item,settings=modes[mode];
  const playback=new LivePlayback(model.bindings,settings,exhaustive,binding);
  const audit=new MotionSafety(model,profile);
  const evaluator=new PoseEvaluator(model.recipe,model.geometry);
  const evaluate=settings.plan?tiltEvaluator(model,evaluator,settings.plan):
    (values,time)=>evaluator.evaluate(values,time,{meshTargets:true});
  const renderer=new LiveRenderer(document.createElement('canvas'),{sharedCoverage:model.sharedCoverage});
  const size=model.recipe.canvas.size;
  const parts=model.geometry.parts.map(p=>({...p,deformation:true}));
  const regions=new Map();
  for(const cover of profile?.covers??[]){
    // If more than one probe shares the same list, use full reads for both.
    regions.set(cover.parts,regions.has(cover.parts)?null:cover);
  }
  let replay;
  try{
    await renderer.load(size,parts,p=>({key:p.id,url:model.textures[p.id]}));
    replay=await eyeReplay(model,eye,renderer,evaluate,renderer.eyeBatch.bind(renderer));
  }catch(error){renderer.dispose();throw error}
  [canvas.width,canvas.height]=size;
  const context=canvas.getContext('2d');
  const patch=replay&&eyePatch(context,eye.rect);
  let stopped=false;
  function dispose(){stopped=true;renderer.dispose()}
  function step(time,event,dark=true){
    const index=audit.count;
    if(stopped||(!index&&(time!==0||event)))throw Error('Expected live session starting at neutral');
    const row=playback.next(time,event);
    if(!row)return null;
    const frame=evaluate(row.values,time);
    const readCover=ids=>{
      return renderer.cover(ids?{...frame,parts:frame.parts.map(p=>ids.includes(p.id)?p:{...p,opacity:0})}:frame,regions.get(ids));
    };
    const expected=row.expected&&evaluate(row.expected,time);
    const check=audit.inspect(frame,{index,readCover,expected,identify:true,
      interrupt:row.interrupt,recovering:index>0});
    const result={...row,...check};
    if(check.findings.length){dispose();return result}
    const eyes=replay?.(row.values,time,false,frame);
    if(eyes){
      result.eye={...eyes.stats,error:eyes.motion.error};
      if(eyes.stats.remaining||eyes.stats.excluded||eyes.motion.error>=.5){
        result.findings.push({index,kind:'eye',...result.eye});
        dispose();return result;
      }
    }else renderer.pass(frame);
    renderer.publish();
    context.globalCompositeOperation='copy';
    context.drawImage(renderer.canvas,0,0);
    if(eyes)patch(dark?eyes.pixels:eyes.coverage);
    playback.presented(row);
    return result;
  }
  function accept(packet){
    return !stopped&&!!playback.signal?.accept(packet);
  }
  function status(){
    const signal=playback.signal;
    return {frames:audit.count,displayed:playback.displayedSequence,phase:signal?.phase??'idle',style:signal?.style??null,
      modulated:playback.modulated,pulses:playback.pulses,pulsing:!!signal?.invite};
  }
  return {step,dispose,accept,status};
}
