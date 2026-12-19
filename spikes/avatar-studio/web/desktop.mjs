// CSS points are measured in the visible client area. Only character ink
// contributes to the mask. Contact shadows, goals and sparkles pass through.
export function packAlpha(data,threshold){
 const bits=new Uint8Array(Math.ceil(data.length/32));
 for(let i=3,j=0;i<data.length;i+=4,j++)
   if(data[i]>=threshold)bits[j>>3]|=1<<(j&7);
 return bits;
}

export function desktopFrame(canvas,paint,{root,size,image,focus,extent},threshold,rebase){
 const box=node=>{
   const {x,y,width,height}=node.getBoundingClientRect();
   return [x,y,width,height];
 };
 const rect=box(canvas);
 const w=Math.round(rect[2]),h=Math.round(rect[3]);
 if(!w||!h)return;
 if(!mask){
   mask=document.createElement('canvas').getContext('2d',{willReadFrequently:true});
 }
 if(mask.canvas.width!==w||mask.canvas.height!==h){
   mask.canvas.width=w;mask.canvas.height=h;
 }
 mask.clearRect(0,0,w,h);
 const [x,y,width,height]=image;
 mask.drawImage(paint,x*w/size[0],y*h/size[1],width*w/size[0],height*h/size[1]);
 const bits=packAlpha(mask.getImageData(0,0,w,h).data,threshold);
 let bytes='';
 for(let i=0;i<bits.length;i+=8192)bytes+=String.fromCharCode(...bits.subarray(i,i+8192));
 return {kind:'frame',rect,w,h,size,focus,extent,root,rebase,mask:btoa(bytes),
   tray:box(document.getElementById('tray'))};
}
let mask;

// Timers run on the player's clock. Crossing the transparent gap between
// the feet and toolbar must not hide it, nor make that gap clickable.
export class Tray {
 constructor(){this.zone='outside';this.dismiss()}
 dismiss(){this.mode='hidden';this.deadline=Infinity}
 show(now,mode='quick'){
   this.mode=mode;
   this.deadline=this.zone==='bar'?Infinity:now+4800;
 }
 pointer(zone,now){
   if(zone===this.zone)return;
   this.zone=zone;
   if(this.mode==='hidden')this.deadline=zone==='ink'?now+480:Infinity;
   else this.deadline=zone==='bar'?Infinity:now+(zone==='ink'?4800:2600);
 }
 poll(now){
   if(now<this.deadline)return false;
   if(this.mode==='hidden')this.show(now);
   else this.dismiss();
   return true;
 }
}

// Schedule phrases in wall time. A leg only starts after the previous
// gesture or committed step is complete. Past deadlines never accumulate.
export class Idle {
 constructor(now,random=Math.random){
   this.random=random;this.enabled=true;this.bias=0;
   this.walkAfter=now+this.range(19000,28000);
   this.waveAfter=now+this.range(45000,65000);
   this.defer(now);
 }
 range(a,b){return a+(b-a)*this.random()}
 defer(now){
   this.next=now+this.range(8000,12000);
   this.current=null;this.pending=null;this.settling=false;this.trip=null;
 }
 poll(now,busy,facing,canWave,edge=0){
   if(!this.enabled||busy)return;
   if(this.settling){
     this.settling=false;
     this.next=now+this.delay;
     return;
   }
   if(now<this.next)return;
   const issue=(kind,min,max,follow=null,amount=0)=>{
     this.pending=follow;this.current=kind;
     this.delay=this.range(min,max);this.settling=true;
     return {kind,amount};
   };
   // One remembered displacement, never a queue of stale destinations.
   // Both legs use the same registered stride planner and neutral handoff.
   if(this.pending==='walk'){
     const sign=edge||this.heading;
     const distance=sign*Math.round(this.range(115,196));
     this.trip={distance,returning:false};
     this.bias+=distance;
     this.walkAfter=now+38000;
     return issue('walk',1400,2900,null,distance);
   }
   if(facing!=='front'){
     if(this.trip&&!this.trip.returning)return issue('front',600,1400,'inspect');
     this.trip=null;
     return issue('front',4400,8100);
   }
   if(this.pending==='inspect'){
     return issue('look',1800,3700,'rest',Math.sign(this.trip.distance)*this.range(.24,.56));
   }
   if(this.pending==='rest')return issue('center',2700,5800,'homeward');
   if(this.pending==='homeward'||this.pending==='return'){
     const distance=-this.trip.distance;
     if(edge&&edge!==Math.sign(distance)){
       // A changed screen boundary takes priority over the old origin.
       this.defer(now);
       return;
     }
     if(this.pending==='homeward')return issue('look',750,1450,'return',Math.sign(distance)*this.range(.52,.82));
     this.trip.returning=true;
     this.bias+=distance;
     this.walkAfter=now+this.range(38000,66000);
     return issue('return',900,1850,null,distance);
   }
   if(this.pending==='center')return issue('center',5500,13100);
   if(this.pending==='shift')return issue('shift',700,1600,'center',-this.heading*this.range(.2,.5));
   this.heading=this.random()<.5?-1:1;
   if(now>=this.walkAfter&&this.current!==null){
     this.heading=edge||(Math.abs(this.bias)>100?-Math.sign(this.bias):this.heading);
     return issue('look',650,1350,'walk',this.heading*this.range(.55,.86));
   }
   if(canWave&&now>=this.waveAfter&&this.current!==null){
     this.waveAfter=now+this.range(82000,139000);
     return issue('wave',8000,16500);
   }
   return issue('look',900,2600,this.random()<.3?'shift':'center',this.heading*this.range(.28,.73));
 }
}
