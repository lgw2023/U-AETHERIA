// Lab02: evaluate one masked, registered surface per eye in source pixels.
const mix=(a,b,t)=>a+(b-a)*t;
const sat=x=>Math.max(0,Math.min(1,x));
const ensure=(ok,why)=>{if(!ok)throw Error(why)};
export function bytes(value){
  const s=atob(value),a=new Uint8Array(s.length);
  for(let i=0;i<s.length;i++)a[i]=s.charCodeAt(i);
  return a;
}
function image(value,size){
  const a=bytes(value);ensure(a.length===size,'bad plane');return a;
}
function premultiply(a){
  const f=new Float32Array(a);
  for(let i=0;i<a.length;i+=4)for(let k=0;k<3;k++)f[i+k]*=a[i+3]/255;
  return f;
}
function sample(p,w,h,x,y,o){
  x=Math.min(w-1,Math.max(0,x));y=Math.min(h-1,Math.max(0,y));
  const a=x|0,b=y|0,i=4*(a+b*w),dx=a<w-1?4:0,dy=b<h-1?w*4:0;
  for(let k=i;k<i+4;k++)o[k-i]=mix(mix(p[k],p[k+dx],x-a),mix(p[k+dy],p[k+dy+dx],x-a),y-b);
}
export function assemble(profile,hash,canvas){
  ensure(profile.recipe===hash&&profile.version===1,'profile mismatch');
  ensure(profile.eyes.length===2&&['left','right'].every(side=>profile.eyes.some(e=>e.side===side)),'side mismatch');
  const [a,b]=profile.eyes.map(e=>e.box);
  ensure(a[2]<=b[0]||b[2]<=a[0]||a[3]<=b[1]||b[3]<=a[1],'overlapping eyes');
  return profile.eyes.map(e=>new Eye(e,profile,canvas));
}
class Eye{
  constructor(e,p,[W,H]){
    const [x,y,r,b]=e.box,w=r-x,h=b-y;
    ensure(e.box.every(Number.isInteger)&&x>=0&&y>=0&&w>0&&h>0&&r<=W&&b<=H,'outside canvas');
    Object.assign(this,{x,y,w,h,side:e.side,limits:p.limits,gain:e.gain,span:e.foldSpan,color:e.foldColor,transition:p.transition});
    for(const n of ['gate','edit','base','skin','sclera','lower','upper','iris']){
      const a=image(e[n],w*h*(['edit','gate'].includes(n)?1:4));
      this[n]=['lower','upper','iris'].includes(n)?premultiply(a):a;
    }
    ensure(this.gate.some(Boolean)&&this.gate.every((v,i)=>!v||this.edit[i]),'gate outside edit');
    ensure(this.edit.every((v,i)=>!v||this.skin[4*i+3]===255),'missing skin');
    ensure(e.keys.length===3&&e.keys[0].contour.length>=3,'missing key');
    this.keys=e.keys.map(k=>{
      ensure(k.contour.length===e.keys[0].contour.length&&k.contour.every(pt=>pt.length===2&&pt.every(Number.isFinite)),'contour mismatch');
      for(const n of ['top','bottom','upper','lower','fold'])ensure(k[n].length===w&&k[n].every(Number.isFinite),'bad registration');
      ensure(k.bottom.every((v,i)=>v>k.top[i]),'invalid thickness');
      return {...k,ink:image(k.ink,w*h*3)};
    });
    this.corrections=(e.corrections??[]).map(({segment,sigma,offset,at})=>{
      ensure([0,1].includes(segment)&&sigma>0&&Number.isInteger(at)&&at>=0&&at<e.keys[0].contour.length&&offset.length===2&&offset.every(Number.isFinite),'bad correction');
      return {segment,offset,weights:e.keys[0].contour.map((_,j)=>Math.exp(-.5*((j-at)/sigma)**2))};
    });
    const c=document.createElement('canvas');c.width=w*3;c.height=h*3;
    this.ctx=c.getContext('2d',{willReadFrequently:true});
    this.ctx.scale(3,3);this.ctx.translate(.5,.5);
  }
  contour(a,b,t,segment){
    const c=this.ctx;c.clearRect(-1,-1,this.w+2,this.h+2);c.beginPath();
    for(let i=0;i<a.length;i++){
      let x=mix(a[i][0],b[i][0],t),y=mix(a[i][1],b[i][1],t);
      for(const corr of this.corrections)if(corr.segment===segment){
        const influence=corr.weights[i]*Math.sin(Math.PI*t)**2;
        x+=corr.offset[0]*influence;y+=corr.offset[1]*influence;
      }
      c.lineTo(x,y);
    }
    c.closePath();c.fill('evenodd');
    return c.getImageData(0,0,this.w*3,this.h*3).data;
  }
  evaluate(close,dx=0,dy=0,mode='full'){
    ensure([close,dx,dy].every(Number.isFinite)&&close>=0&&close<=1&&Math.abs(dx)<=this.limits[0]&&Math.abs(dy)<=this.limits[1],'outside range');
    ensure(['full','hideGlobe','mask','noClip'].includes(mode),'unknown mode');
    const {w,h,keys,base,skin,gate,edit,sclera}=this;
    const i=close<.5?0:1,t=2*close-i,a=keys[i],b=keys[i+1];
    const out=new Uint8ClampedArray(base),mask=new Uint8Array(w*h);
    const stroke=this.contour(a.contour,b.contour,t,i);
    const eye=[],low=[],upper=[];
    const xs=mix(this.span[0][0],this.span[1][0],close),xe=mix(this.span[0][1],this.span[1][1],close);
    const blend=sat(close/this.transition),lowerAlpha=sat((1-close)*2);
    let area=0,irisMass=0;
    for(let x=0;x<w;x++){
      const roof=mix(a.upper[x],b.upper[x],t),floor=mix(a.lower[x],b.lower[x],t);
      const top=mix(a.top[x],b.top[x],t),thick=mix(a.bottom[x],b.bottom[x],t)-top;
      const shift=floor-keys[0].lower[x],fold=mix(a.fold[x],b.fold[x],t);
      const phase=Math.sin(Math.PI*sat((x-xs)/(xe-xs))),density=Math.pow(phase,.85)*sat(close*2)*.42;
      for(let y=0;y<h;y++){
        const j=y*w+x,k=j*4;if(!edit[j])continue;
        const coverage=!gate[j]||close===1?0:close===0?1:sat(Math.min(floor,y+.5)-Math.max(roof,y-.5));
        mask[j]=Math.round(255*coverage);area+=mask[j];
        const aperture=mode==='noClip'?gate[j]:mode==='hideGlobe'?0:coverage;
        sample(this.iris,w,h,x-dx*this.gain[0],y-dy*this.gain[1],eye);
        irisMass+=eye[3]*aperture;
        const s=(y-top)/thick;
        const u=x+w*Math.min(h-1,Math.max(0,Math.round(a.top[x]+s*(a.bottom[x]-a.top[x]))));
        const v=x+w*Math.min(h-1,Math.max(0,Math.round(b.top[x]+s*(b.bottom[x]-b.top[x]))));
        let ink=0;
        for(let row=0;row<3;row++){
          const n=((y*3+row)*w*3+x*3)*4+3;ink+=stroke[n]+stroke[n+4]+stroke[n+8];
        }
        ink/=2295;
        const crease=density*Math.exp(-.5*((y-fold)/(.55+phase*.85))**2);
        sample(this.lower,w,h,x,y-shift,low);
        if(blend<1)sample(this.upper,w,h,x,keys[0].top[x]+s*(keys[0].bottom[x]-keys[0].top[x]),upper);
        for(let c=0;c<3;c++){
          const ball=eye[c]+(1-eye[3]/255)*sclera[k+c];
          let q=mix(skin[k+c],ball,aperture);
          q=mix(q,this.color[c],crease);
          q=q*(1-low[3]/255*lowerAlpha)+low[c]*lowerAlpha;
          const pigment=mix(a.ink[3*u+c],b.ink[3*v+c],t);
          let value=mix(q,pigment,ink);
          if(blend<1)value=mix(q*(1-upper[3]/255)+upper[c],value,blend);
          // Smooth the handoff to the exact source at neutral, also during gaze.
          if(mode==='full'&&blend<1){
            // Start from the input texel. Only add the shift of the iris
            // through the neutral opening, without relighting the skin.
            let neutral=base[k+c];
            if(gate[j]&&(dx||dy)){
              const still=this.iris[k+c]+(1-this.iris[k+3]/255)*sclera[k+c];
              neutral+=(ball-still)*(1-this.lower[k+3]/255)*(1-this.upper[k+3]/255);
            }
            value=mix(neutral,value,blend);
          }
          if(mode==='mask')value=mix(38,218,coverage)*(c===0?.45:1);
          out[k+c]=value;
        }
      }
    }
    return {pixels:out,mask,area:area/255,irisMass:irisMass/255};
  }
}
