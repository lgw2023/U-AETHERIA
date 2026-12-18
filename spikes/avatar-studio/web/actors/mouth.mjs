// Local registration, in pixel-centre coordinates. Blend corresponding columns,
// not two complete faces. The closed pen and the mouth interior have separate UVs.
const mix=(a,b,t)=>a+(b-a)*t;
const clamp=(u,b=1)=>Math.max(0,Math.min(b,u));
const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
function axis(key,u){
  const x=clamp(mix(key.left,key.right,(u+1)/2),78.99999),i=x|0;
  const at=line=>mix(line[i],line[i+1],x-i);
  return {x,t:at(key.top),b:at(key.bottom)};
}
function sample(a,n,c,x,y){
  if(x<0||y<0||x>=79||y>=39)return n===3?255:0;
  const k=n*((y|0)*80+(x|0))+c,j=k+n*80;
  return mix(mix(a[k],a[k+n],x%1),mix(a[j],a[j+n],x%1),y%1);
}
function mapY(col,y,t,b){
  const z=y-t,h=b-t,H=col.b-col.t;
  const k=Math.min(1.4,.42*h,.42*H);
  if(z<k)return col.t+z;
  if(z>h-k)return col.b+y-b;
  return col.t+k+(H-2*k)*(z-k)/Math.max(.00001,h-2*k);
}
export function mouth(art){
  const [x,y,X,Y]=art.box,w=X-x,h=Y-y;
  if(w!==80||h!==40)throw Error('C03 chart');
  const {round,wide,calm,smiling}=structuredClone(art);
  for(const key of [round,wide])for(const k of ['full','noWarm','spill','noCorners','mask'])key[k]=bytes(key[k]);
  const base=bytes(art.base),skin=bytes(art.skin);
  function evaluate(open,smile,mode='full'){
    const pixels=new Uint8ClampedArray(skin),blend=clamp(open/.14),form=.28+.72*smile;
    let area=0;
    const edge=k=>mix(mix(calm[k],smiling[k],smile),mix(round[k],wide[k],form),open);
    const left=edge('left'),right=edge('right');
    const paint=mode==='leak'?'full':mode;
    for(let i=0;i<w;i++){
      const u=2*(i-left)/(right-left)-1;
      const a=axis(calm,u),b=axis(smiling,u),r=axis(round,u),s=axis(wide,u);
      const line=mix(a.t,b.t,smile);
      const top=mix(line,mix(r.t,s.t,form),open),bottom=mix(line,mix(r.b,s.b,form),open);
      for(let j=0;j<h;j++){
        const k=4*(j*w+i);
        for(let c=0;c<3;c++){
          const pen=mix(sample(calm.rgb,3,c,a.x,j-line+a.t),sample(smiling.rgb,3,c,b.x,j-line+b.t),smile)-255;
          pixels[k+c]+=pen*(1-blend);
        }
        if(!open||mode==='hideInside')continue;
        // Integrate the compressed aperture vertically. Keep both rim bands.
        const rgb=[0,0,0];
        for(const off of [-.375,-.125,.125,.375]){
          const yr=mapY(r,j+off,top,bottom),ys=mapY(s,j+off,top,bottom);
          const at=c=>mix(sample(round[paint],4,c,r.x,yr),sample(wide[paint],4,c,s.x,ys),form);
          const alpha=at(3)/255;
          area+=blend*mix(sample(round.mask,1,0,r.x,yr),sample(wide.mask,1,0,s.x,ys),form)/1020;
          for(let c=0;c<3;c++)rgb[c]+=(at(c)-skin[k+c]*alpha)*.25;
        }
        for(let c=0;c<3;c++)pixels[k+c]+=blend*rgb[c];
      }
    }
    if(mode==='leak'&&!open)return evaluate(.24,smile);
    if(!open&&!smile&&pixels.some((v,i)=>v!==base[i]))throw Error('seam restore');
    return {pixels,area,left,right};
  }
  return {x,y,w,h,side:'center',edit:new Uint8Array(w*h).fill(1),evaluate};
}
