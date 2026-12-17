// Compare with the last *presented* controls. A skipped tick must never
// consume accumulated motion. Values are normalized, independent of rig scale.
export class PoseCadence {
 constructor(){
   this.last=null;
 }
 presented(now,pose){
   this.last={...pose,time:now};
 }
 due(now,pose){
   const prev=this.last;
   if(!prev||now<prev.time)return true;
   const age=now-prev.time;
   const eye=Math.max(Math.abs(pose.gx-prev.gx),Math.abs(pose.gy-prev.gy));
   const head=Math.abs(pose.tilt-prev.tilt);
   // Refresh immediately on acquiring or losing attention. Moving eyes and
   // the delayed head follow keep their own faster clock during a release.
   if(pose.attending!==prev.attending)return true;
   // A fast reversal can cross a large part of the gaze range in one tick.
   if(eye>.052||head>.012)return true;
   if(eye>.002||head>.001)return age>=32;
   const breath=Math.abs(pose.breath-prev.breath),lean=Math.abs(pose.lean-prev.lean);
   if(!breath&&!lean&&!eye&&!head)return false;
   if(age>=240||breath>.07||lean>.02)return true;
   return age>=99&&(breath>=.058||lean>=.016);
 }
}
