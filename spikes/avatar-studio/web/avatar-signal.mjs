// The preview binds once, independently of any packet. Only the local Core
// adapter may author snapshots. Never merge arbitrary input into a pose.
const exact=(x,keys)=>x!==null&&typeof x==='object'&&!Array.isArray(x)&&
  Object.keys(x).length===keys.length&&keys.every(k=>Object.hasOwn(x,k));
const id=(x,n)=>typeof x==='string'&&x.length===n&&/^[0-9a-f]+$/.test(x);
const positive=n=>Number.isSafeInteger(n)&&n>0;
const bindingKeys=['core_epoch','presentation_generation'];
const keys=[...bindingKeys,'sequence','command_id','expires_at','style','phase','invite'];
const expressions=new Set(['neutral','happy','surprised','shy','pout','annoyed','warm_laugh','serious','sad','comfort']);
const validStyle=s=>s===null||(exact(s,['state','intensity'])&&(
  (s.state==='fading'&&s.intensity==='low')||
  (['engaged','settled'].includes(s.state)&&s.intensity==='moderate')));

export class AvatarSignal {
  constructor(binding){
    if(!exact(binding,bindingKeys)||!id(binding.core_epoch,32)||!positive(binding.presentation_generation))
      throw Error('Invalid preview binding');
    this.binding={...binding};
    this.sequence=0;
    this.seen=new Set();
    this.retired=new Set();
    this.command=null;
    this.clear();
  }

  clear(){
    this.phase='idle';
    this.turnExpression=null;
    this.style=null;
    this.invite=null;
    this.expires=0;
  }

  accept(packet,now=Date.now()){
    const fields=packet?.turnExpression===undefined?keys:[...keys,'turnExpression'];
    if(!exact(packet,fields)||!bindingKeys.every(k=>packet[k]===this.binding[k])||
       !positive(packet.sequence)||packet.sequence<=this.sequence||
       !id(packet.command_id,64)||this.retired.has(packet.command_id)||
       !positive(packet.expires_at)||packet.expires_at<=now||packet.expires_at>now+2000||
       !validStyle(packet.style)||!['idle','listening','speaking'].includes(packet.phase)||
       !(packet.invite===null||(packet.phase==='idle'&&exact(packet.invite,['event_id'])&&
          id(packet.invite.event_id,32))))return false;
    if(this.command!==packet.command_id){
      if(this.command)this.retired.add(this.command);
      this.command=packet.command_id;
      this.invite=null;
    }
    this.sequence=packet.sequence;
    this.expires=packet.expires_at;
    this.phase=packet.phase;
    this.turnExpression=!packet.invite&&['idle','speaking'].includes(packet.phase)&&expressions.has(packet.turnExpression)
      ?packet.turnExpression:null;
    this.style=packet.style?.state??null;
    const event=packet.invite?.event_id;
    if(!event||event!==this.invite?.event)this.invite=null;
    if(event&&!this.seen.has(event)){
      this.seen.add(event);
      this.invite={event,start:null};
    }
    return true;
  }

  project(base,time,interacting,now=Date.now()){
    if(this.expires&&now>=this.expires)this.clear();
    if(interacting)this.invite=null;
    const pose={...base};
    if(this.style==='engaged')pose.gaze=pose.gaze*1.04+.035;
    if(this.style==='settled'){pose.head*=.85;pose.gaze*=.9}
    if(this.style==='fading'){pose.head*=.8;pose.gaze*=.8}
    if(this.phase==='listening')pose.gaze=.9*pose.gaze+.045;
    if(this.phase==='speaking'){
      const beat=Math.sin(4*Math.PI*time);
      pose.breath+=.06*beat;
      // Keep a visible rhythm even when the checked breathing range is zero.
      pose.gaze+=.035*beat;
      pose.head+=.025*(1+beat);
    }
    if(this.invite){
      this.invite.start??=time;
      const t=(time-this.invite.start)/.6;
      if(t>=1)this.invite=null;
      else{
        const cue=Math.sin(Math.PI*t)**2;
        pose.head+=.08*cue;
        pose.gaze+=.05*cue;
      }
    }
    return pose;
  }
}
