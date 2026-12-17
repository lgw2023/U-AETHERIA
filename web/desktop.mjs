// CSS points are measured in the visible client area. Only character ink
// contributes to the mask. Contact shadows, goals and sparkles pass through.
export function packAlpha(data,threshold){
 const bits=new Uint8Array(Math.ceil(data.length/32));
 for(let i=3,j=0;i<data.length;i+=4,j++)
   if(data[i]>=threshold)bits[j>>3]|=1<<(j&7);
 return bits;
}

export function desktopFrame(canvas,paint,root,threshold,offset,rebase){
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
 mask.drawImage(paint,offset[0]*w/1020,offset[1]*h/776,w,h);
 const bits=packAlpha(mask.getImageData(0,0,w,h).data,threshold);
 let bytes='';
 for(let i=0;i<bits.length;i+=8192)bytes+=String.fromCharCode(...bits.subarray(i,i+8192));
 return {kind:'frame',rect,w,h,root,rebase,mask:btoa(bytes),
   panels:['header','#controls'].map(selector=>box(document.querySelector(selector)))};
}
let mask;

// Wall-clock deadlines only issue intentions. All motion still uses the
// same interruptible gait/overlay clock as manual input.
export class Idle {
 constructor(now){this.enabled=true;this.index=0;this.defer(now)}
 defer(now){this.next=now+12000;this.current=null}
 poll(now,busy,facing,x,canWave){
   if(!this.enabled||now<this.next||busy)return;
   const cycle=['look','center','wave','walk','front'];
   let kind=cycle[this.index++%cycle.length];
   if(kind==='wave'&&(!canWave||facing!=='front'))kind='front';
   if(kind==='look'&&facing==='right')kind='front';
   this.next=now+({look:2200,center:10000,wave:14000,walk:5500,front:15000})[kind];
   this.current=kind;
   return {kind,sign:x>510?-1:x<510?1:this.index%2?1:-1};
 }
}
