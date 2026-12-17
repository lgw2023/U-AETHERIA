import {Attention} from './attention.mjs';
import {idle,targets} from './shared-motion.mjs';

// Every entry is a time sample, including the two endpoints. Interrupt at
// zero elapsed time so the handoff must preserve the last displayed pose.
export const rate=30;
export function mixedTrack(bindings,research=false,alternate=false){
 const response=new Attention(),events=new Map(alternate?
   [[19,[-1,true]],[31,[1,false]],[95,[0,true]],[124,[-.95,false]],[173,[.96,true]]]:
   [[36,[.8,true]],[50,[-.7,false]],
   [129,[-.8,true]],[147,[.75,true]]]);
 const bind=({head,gaze,breath})=>targets(bindings,{head,gaze,breath},{research});
 let signal=idle(0),due=-1;
 const rows=[];
 for(let index=0;index<=8*rate;index++){
   const base=idle(index/rate),event=events.get(index);
   if(event){
     response.point(...event,signal);
     due=index+54;
   }
   signal=response.advance(event?0:1/rate,base);
   const restore=index===due;
   rows.push({index,values:bind(signal),interrupt:!!event,
     recovering:response.active,expected:restore?bind(base):undefined,
     phase:event?(event[1]?'touch':'redirect'):restore?'restore':response.active?'response':'idle'});
 }
 return rows;
}
