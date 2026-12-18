import {Attention} from './attention.mjs';
import {idle,targets} from './shared-motion.mjs';
import {constrain} from './motion-calibration.mjs';

const ease=t=>t<=0?0:t<.5?2*t*t:t<1?1-2*(1-t)**2:1;
const smooth=t=>t<=0?0:t>=1?1:t*t*(3-2*t);
const mix=(a,b,t)=>a+(b-a)*t;
const channels=['gaze','head','breath'];

// A direction clipped at neutral must decelerate before the stop. On a
// two-sided rig we can travel through zero at speed. Only use the starting
// pose, the current request and the time since takeover.
function turn(response,oneSided,responseHead){
  const {from:{head},x,age}=response;
  // A centred tap should acknowledge immediately, including when a new
  // tap interrupts the previous rise. Blend continuously into lateral taps.
  if(response.touch&&Math.abs(x)<.3&&age<.86){
    const weight=1-ease(Math.abs(x)/.3);
    const rise=mix(head,.58,ease(age/.34));
    const nod=mix(rise,.86*x,ease((age-.46)/.40));
    return mix(responseHead,nod,weight);
  }
  if(head*x>=0||Math.abs(x)<.3||age>=1.08)return;
  const end=.86*x;
  if(!oneSided)return mix(head,end,ease(age/(Math.abs(head)<.08?.37:.445)));
  // No invisible trip back from a clipped direction. Start from the
  // displayed neutral pose and use the extra time for a gentler rise.
  if(oneSided*head<0)return end*ease((age-.04)/.46);
  return head*(1-ease(age/.35))+end*ease((age-.35)/.27);
}

// A sample is a presentation boundary. Edges latch the last displayed pose.
// Motion events change the target without restarting the approach every frame.
export class LiveAttention {
  constructor(bindings,{research=false,axes,selection}){
    this.bindings=bindings;
    this.axes=axes;
    this.research=research;
    this.local=selection==='restored';
    const sides=axes.filter(a=>a.control==='head');
    this.oneSided=sides.length===1?sides[0].sign*bindings.head.direction:0;
    this.time=0;
    this.phase='idle';
    this.pose=idle(0);
    this.response=new Attention();
  }

  map({head,gaze,breath}){
    const raw=targets(this.bindings,{head,gaze,breath},{research:this.research});
    const values=constrain(raw,this.axes);
    const key=this.bindings.head?.parameter;
    if(this.local&&Object.hasOwn(raw,key))values[key]=raw[key];
    return values;
  }

  sample(time,event){
    if(!Number.isFinite(time)||time<this.time)throw RangeError('Invalid live clock');
    const dt=time-this.time,base=idle(time);
    let interrupt=false,restore=false;
    const {type,x}=event??{};
    if(event){
      if(!['press','touch','redirect','move','release','cancel'].includes(type))
        throw Error('Unknown interaction');
      if(!['release','cancel'].includes(type)&&(!Number.isFinite(x)||Math.abs(x)>1))
        throw RangeError('Invalid direction');
    }
    // Drop latent travel on the unavailable side before a new pointer
    // gesture. This does not change any visible parameter at handoff.
    if(this.oneSided*this.pose.head<0&&(type==='move'||type==='press'||
        (type==='touch'&&Math.abs(x)<.3)))this.pose={...this.pose,head:0};
    const lastHead=this.pose.head;
    if(['press','touch','redirect'].includes(type)){
      this.response.point(x,type!=='redirect',{...this.pose,blink:0});
      this.phase=type;
      this.pointerPress=type==='press';
      interrupt=true;
    }else if(type==='move'){
      if(!['follow','drag'].includes(this.phase)){
        this.phase=this.phase==='press'?'drag':'follow';
        this.filter={...this.pose};
        this.followStart=time;
        interrupt=true;
      }
      this.target=x;
      this.lastMove=time;
    }else if(type==='release'&&this.phase==='press'&&this.response.age<.3){
      // Keep a short tap visible even when both edges arrive in one refresh.
      this.phase='touch';
      interrupt=true;
    }else if((type==='cancel'||type==='release')&&this.phase!=='idle'&&this.phase!=='return'){
      this.phase='return';
      this.start=time;
      this.from=this.pose;
      interrupt=true;
    }

    if(!interrupt){
      if(this.phase==='follow'&&time-this.lastMove>=1.08){
        this.phase='return';
        this.start=this.lastMove+1.08;
        this.from=this.pose;
      }
      if(this.phase==='idle')this.pose=base;
      else if(this.phase==='return'){
        const t=(time-this.start)/.72;
        if(t>=1-1e-10)restore=true;
        else{
          const visible=value=>this.oneSided*value<0?0:value;
          this.pose=Object.fromEntries(channels.map(k=>[k,mix(this.from[k],base[k],ease(t))]));
          this.pose.head=mix(visible(this.from.head),visible(base.head),ease(t));
        }
      }else if(this.phase==='follow'||this.phase==='drag'){
        // An unavailable side attracts the head to neutral, avoiding a
        // sudden velocity change when the pointer comes back across zero.
        const head=this.oneSided*this.target<0?0:.86*this.target;
        const aim={head,gaze:this.target,breath:this.phase==='drag'?.82:.28};
        // Exact solution of two cascaded first-order filters, even on a slow frame.
        for(const k of channels){
          const t=dt/({head:this.phase==='drag'?.18:.125,gaze:.05,breath:.1})[k],decay=Math.exp(-t);
          const offset=this.filter[k]-aim[k];
          this.pose[k]=aim[k]+(this.pose[k]-aim[k]+t*offset)*decay;
          this.filter[k]=aim[k]+offset*decay;
        }
      }else{
        const a=this.response;
        const elapsed=this.phase==='press'?Math.min(dt,Math.max(0,1.08-a.age)):dt;
        this.pose=a.advance(elapsed,base);
        if(a.age<1.08){
          this.pose.gaze=mix(a.from.gaze,a.x,smooth(a.age/.175));
          if(a.touch)this.pose.breath=mix(a.from.breath,.82,smooth(a.age/.3));
          // A new touch in the same direction should not first pull the
          // held angle towards zero. Blend centre taps from this path too.
          if(a.touch&&a.from.head*a.x>=0)
            this.pose.head=mix(a.from.head,.86*a.x,smooth(a.age/.4));
          this.pose.head=turn(a,this.oneSided,this.pose.head)??this.pose.head;
        }else if(a.age<1.8&&this.oneSided&&this.oneSided*a.x>=0){
          // Finish on the moving visible base without hitting a hard stop
          // partway through a return to the unavailable side.
          const visible=value=>this.oneSided*value<0?0:value;
          this.pose.head=mix(visible(.86*a.x),visible(base.head),smooth((a.age-1.08)/.72));
        }
        restore=a.age>=1.8-1e-10;
      }
    }
    // Any pointer frame may be the last before a zero-motion takeover.
    // Bound the speed into that stop, including the tail of a short tap.
    if(!interrupt&&!restore&&(['follow','drag'].includes(this.phase)||
        (this.pointerPress&&['press','touch'].includes(this.phase)))){
      let speed=1.2;
      if(this.phase==='follow'){
        // Accelerate during a sweep. After the last move, shed that
        // extra speed only when the displayed head is near the target.
        const ramp=seconds=>smooth((seconds-.16)/.18);
        const distance=Math.abs(.86*this.target-lastHead);
        const near=1-smooth((distance-.36)/.16);
        speed+=.4*(ramp(time-this.followStart)-near*ramp(time-this.lastMove));
      }else if(this.phase!=='drag'){
        // A nod from neutral needs more initial travel than a repeat
        // from a tilted pose. Allow longer presses to finish the turn.
        const {x,age,from}=this.response;
        const centre=(1-smooth(Math.abs(x)/.3))*(1-smooth(Math.abs(from.head)/.25));
        speed+=.32*centre+.35*smooth((age-.27)/.22);
        if(this.phase==='touch')speed+=3*ease((age-1.08)/.5);
      }
      const step=speed*dt;
      this.pose.head=Math.max(lastHead-step,Math.min(lastHead+step,this.pose.head));
    }
    if(restore){this.phase='idle';this.pose=base}
    this.time=time;
    return {time,phase:this.phase,interrupt,values:this.map(this.pose),
      expected:restore?this.map(base):undefined};
  }
}
