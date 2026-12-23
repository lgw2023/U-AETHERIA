// Local registration, in pixel-centre coordinates. Blend corresponding columns,
// not two complete faces. The closed pen and the mouth interior have separate UVs.
const mix=(a,b,t)=>a+(b-a)*t;
const clamp=(u,b=1)=>Math.max(0,Math.min(b,u));
const requireChart=ok=>{if(!ok)throw Error('Invalid mouth chart')};
function bytes(s,length){
  requireChart(typeof s==='string'&&s.length===4*Math.ceil(length/3));
  const a=Uint8Array.from(atob(s),c=>c.charCodeAt(0));
  requireChart(a.length===length);
  return a;
}
function mapY(col,y,t,b){
  const z=y-t,h=b-t,H=col.b-col.t;
  const k=Math.min(1.4,.42*h,.42*H);
  if(z<k)return col.t+z;
  if(z>h-k)return col.b+y-b;
  return col.t+k+(H-2*k)*(z-k)/Math.max(.00001,h-2*k);
}
export function boundMouth(link,canvas){
  if(link.speech==null)return null;
  requireChart(typeof link.speech==='string'&&link.speech.length>0);
  return mouth(link.art,canvas);
}

export function mouth(art,canvas){
  requireChart(Array.isArray(art?.box)&&art.box.length===4&&art.box.every(Number.isSafeInteger));
  const [x,y,X,Y]=art.box,w=X-x,h=Y-y,count=w*h;
  requireChart(x>=0&&y>=0&&w>=2&&h>=2&&w<=8192&&h<=8192&&count<=4194304);
  if(canvas)requireChart(X<=canvas[0]&&Y<=canvas[1]);
  function read(key,open){
    requireChart(Number.isFinite(key?.left)&&Number.isFinite(key?.right)&&
      key.left>=0&&key.left<key.right&&key.right<=w-1);
    for(const row of [key.top,key.bottom])
      requireChart(Array.isArray(row)&&row.length===w&&row.every(v=>Number.isFinite(v)&&v>=0&&v<=h-1));
    requireChart(key.top.every((t,i)=>t<=key.bottom[i]));
    const data={...key,top:key.top.slice(),bottom:key.bottom.slice()};
    if(open){
      for(const k of ['full','noWarm','spill','noCorners','mask'])
        data[k]=bytes(key[k],count*(k==='mask'?1:4));
    }else{
      // Closed-pen residuals may exceed 255 before compositing.
      requireChart(Array.isArray(key.rgb)&&key.rgb.length===3*count&&key.rgb.every(Number.isFinite));
      data.rgb=key.rgb.slice();
    }
    return data;
  }
  const round=read(art.round,true),wide=read(art.wide,true);
  const calm=read(art.calm,false),smiling=read(art.smiling,false);
  const base=bytes(art.base,4*count),skin=bytes(art.skin,4*count);
  function axis(key,u){
    const x=clamp(mix(key.left,key.right,(u+1)/2),w-1-.00001),i=x|0;
    const at=line=>mix(line[i],line[i+1],x-i);
    return {x,t:at(key.top),b:at(key.bottom)};
  }
  function sample(a,n,c,x,y){
    if(x<0||y<0||x>=w-1||y>=h-1)return n===3?255:0;
    const k=n*((y|0)*w+(x|0))+c,j=k+n*w;
    return mix(mix(a[k],a[k+n],x%1),mix(a[j],a[j+n],x%1),y%1);
  }
  function evaluate(open,smile,mode='full'){
    requireChart([open,smile].every(n=>Number.isFinite(n)&&n>=0&&n<=1)&&
      ['full','noWarm','spill','noCorners','leak','hideInside'].includes(mode));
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
          area+=blend*mix(sample(round.mask,1,0,r.x,yr),sample(wide.mask,1,0,s.x,ys),form)/(4*255);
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
