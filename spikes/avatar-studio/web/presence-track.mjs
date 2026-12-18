import {Presence} from './presence.mjs';
import {PoseCadence} from './cadence.mjs';
import {targets} from './shared-motion.mjs';

// Deterministic 8 s review. Only the shared Recipe channels enter the
// comparison. Model-specific vertical gaze and weight bindings are excluded.
export function presenceTrack(bindings,research=false){
 const p=new Presence(),gate=new PoseCadence(),samples=[];
 const names=['head','gaze','breath'],seen=new Set();
 for(const name of names){
   if(!Object.hasOwn(bindings,name))continue;
   const {parameter,direction,limits,checked}=bindings[name];
   if(typeof parameter!=='string'||!parameter||seen.has(parameter)||
      ![-1,1].includes(direction)||![limits,checked].every(pair=>
        Array.isArray(pair)&&pair.length===2&&pair.every(Number.isFinite)&&pair[0]<=0&&pair[1]>=0)||
      checked[0]<limits[0]||checked[1]>limits[1])throw Error('Invalid binding: '+name);
   seen.add(parameter);
 }
 let held,updates=0;
 for(let i=0;i<=480;i++){
   const now=i*1000/60;
   if(i===96)p.point(now,-.72,-.22);
   if(i===192)p.point(now,.72,.22);
   if(i===288)p.leave();
   p.step(now,i?1/60:0,i<420);
   const {gx,tilt,breath,attending}=p.pose;
   const reference=targets(bindings,{gaze:gx,head:tilt,breath},{research});
   // Gate after projection. A missing or saturated channel should not
   // invalidate a frame. Normalize asymmetric model units back to fractions.
   function fraction(name){
     if(!Object.hasOwn(bindings,name))return 0;
     const b=bindings[name],v=reference[b.parameter]??0;
     return v?v/Math.abs(b.limits[v<0?0:1]):0;
   }
   const pose={gx:fraction('gaze'),gy:0,tilt:fraction('head'),lean:0,breath:fraction('breath'),attending};
   const changed=!held||[...seen].some(k=>reference[k]!==held[k]);
   if(changed&&(i===480||gate.due(now,pose))){
     gate.presented(now,pose);
     held=reference;
     updates++;
   }
   samples.push({reference,held,updates});
 }
 return samples;
}
