// Only normalized, local offsets reach this layer. A stationary pointer loses
// salience, and fast crossings do not repeatedly restart the idle clock.
const clamp=(v,a,b)=>Math.min(b,Math.max(a,v));
const approach=(x,y,dt,tau)=>x+(y-x)*(-Math.expm1(-dt/tau));
export class Presence {
 constructor(){
   this.time=this.x=this.y=this.head=this.weight=this.breath=this.body=0;
   this.attending=false;
   this.leave();
 }
 leave(){this.target=null;this.since=Infinity}
 point(now,x,y){
   if(!Number.isFinite(x+y)||Math.hypot(x,y)>1.1){this.leave();return}
   if(!this.target){
     if(Math.hypot(x,y)>1)return;
     this.since=now;
   }
   if(this.target&&Math.hypot(x-this.target.x,y-this.target.y)<.022)return;
   this.target={x,y};this.until=now+2600;
 }
 step(now,dt,available){
   dt=clamp(dt,0,.1);
   this.time+=dt;
   if(!available)this.leave();
   const focus=this.target&&now>=this.since+110&&now<this.until;
   this.attending=!!focus;
   const f=focus?clamp((this.until-now)/600,0,1):0;
   const x=f?clamp(this.target.x*1.2,-.85,.85)*f:0;
   const y=f?clamp(this.target.y*.88,-.58,.58)*f:0;
   this.x=approach(this.x,x,dt,f?.105:.24);
   this.y=approach(this.y,y,dt,f?.13:.24);
   // A vanishing exponential otherwise changes both texture keys for minutes
   // after the pointer leaves. Finish on the exact neutral texture once.
   if(!focus&&Math.max(Math.abs(this.x),Math.abs(this.y))<1/4096)this.x=this.y=0;
   this.head=approach(this.head,this.x*.23,dt,.32);
   if(!focus&&!this.x&&!this.y&&Math.abs(this.head)<1/4096)this.head=0;
   this.body=approach(this.body,available?1:0,dt,available?.54:.14);
   if(!available&&this.body<.002)this.body=0;
   const t=this.time,phase=t*1.52+.16*Math.sin(t*.58);
   this.breath=this.body*(.34*Math.sin(phase)-.055*Math.sin(2*phase));
   this.weight=this.body*(.127*Math.sin(t*.69+.35*Math.sin(t*.3))+.036*Math.sin(t*1.13)+.06*this.head);
 }
 get pose(){
   return {gx:this.x,gy:this.y,tilt:this.head,lean:this.weight,breath:this.breath,attending:this.attending};
 }
}
