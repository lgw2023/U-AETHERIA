// A player owns one overlay clock. Input events never advance it.
const clamp=(n,l=-1,h=1)=>Math.max(l,Math.min(h,n));
const ease=x=>{x=clamp(x,0,1);return x*x*(3-2*x)};
export class Overlay {
 constructor(){this.focus=0;this.target=0;this.raise=0;this.wave=0;this.age=0;this.rest=0}
 get running(){return !!(this.rest||this.raise||this.target!==this.focus)}
 look(x){if(Number.isFinite(x))this.target=clamp(x)}
 greet(){this.rest=62}
 release(){this.target=0;this.rest=0}
 step(){
   this.focus+=clamp((this.target-this.focus)*.26,-.18,.18);
   if(Math.abs(this.target-this.focus)<.003)this.focus=this.target;
   if(this.rest||this.raise){
     this.age++;
     this.raise=clamp(this.raise+(this.rest?1:-1)/16,0,1);
     if(this.rest)this.rest--;
     this.wave=ease((this.raise-.55)/.45)*Math.sin((this.age-16)*Math.PI/11);
     if(!this.raise)this.wave=this.age=0;
   }
 }
 get pose(){return {focus:this.focus,raise:ease(this.raise),wave:this.wave}}
}
// Remaining weight is applied to the lower-priority signal, never to a foot.
export function mixPose(base,layer,profile){
 const motion={...base,raise:0,wave:0};
 if(!profile||!layer)return motion;
 const read=k=>Number.isFinite(layer[k])?clamp(layer[k]):0;
 const gain=k=>Number.isFinite(profile[k])?profile[k]:0;
 const look=read('focus'),up=Math.max(0,read('raise'));
 for(const k of ['gaze','roll','head']){
   const [limit,scale]=Array.isArray(profile[k])?profile[k]:[];
   if(!(limit>0&&Number.isFinite(limit)&&Number.isFinite(scale)&&Number.isFinite(base[k])))continue;
   motion[k]=base[k]+scale*look*Math.max(0,1-Math.abs(base[k])/limit);
   motion[k]=clamp(motion[k],-limit,limit);
 }
 motion.raise=clamp(up*gain('raise'),0,1);
 motion.wave=motion.raise?clamp(read('wave')*gain('wave')):0;
 return motion;
}
// Signed distance from a transformed convex footprint to a registered half-plane.
export function clearance(hull,matrix,plane){
 if(!Array.isArray(hull)||hull.length<3||!Array.isArray(matrix)||matrix.length!==6||
    !Array.isArray(plane)||plane.length!==3||![...plane,...matrix].every(Number.isFinite))return -Infinity;
 const [a,b,c,d,e,f]=matrix,[x,y,offset]=plane,n=Math.hypot(x,y);
 if(!n)return -Infinity;
 let min=Infinity;
 for(const v of hull){
   if(!Array.isArray(v)||v.length!==2||!v.every(Number.isFinite))return -Infinity;
   const [u,w]=v;
   min=Math.min(min,(x*(a*u+b*w+c)+y*(d*u+e*w+f)-offset)/n);
 }
 return min;
}
// Only reduce the requested gesture. Each returned candidate is tested directly.
export function constrain(want,margin){
 if(!(want>0&&want<=1))return 0;
 const safe=x=>{const m=margin(x);return Number.isFinite(m)&&m>=0};
 if(safe(want))return want;
 if(!safe(0))return 0;
 let lo=0,hi=want;
 for(let i=0;i<14;i++){
   const mid=(lo+hi)/2;
   if(safe(mid))lo=mid;else hi=mid;
 }
 return lo;
}
