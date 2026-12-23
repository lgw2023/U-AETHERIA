// The ink moves under the fringe in local head space. Keep E02 exact at rest.
const bytes=s=>Uint8Array.from(atob(s),c=>c.charCodeAt(0));
export function brow(data){
  const {id,side,span:[l,r],box:[x,y,X,Y],rgb}=data,w=X-x,h=Y-y;
  const [base,back,edit,front,ink]=['base','back','edit','front','ink'].map(k=>bytes(data[k]));
  function evaluate(height,form,fault){
    const pixels=base.slice();
    if(!height&&!form&&!fault)return {pixels};
    for(let i=l;i<=r;i++){
      const t=(i-l)/(r-l),inner=side==='left'?1-t:t;
      const dy=-6*height-form*(4.6*Math.sin(t*Math.PI)+4*(inner-.5));
      const mix=fault?1:Math.min(1,Math.abs(dy)/2);
      for(let j=0;j<h;j++){
        const n=i+j*w;
        if(!edit[n])continue;
        const src=j-dy,k=i+Math.floor(src)*w,f=src-Math.floor(src);
        const a=fault==='noInk'?0:((ink[k]||0)*(1-f)+(ink[k+w]||0)*f)/255;
        const gate=fault==='overHair'?1:1-front[n]/255;
        for(let c=0;c<3;c++){
          const rest=base[4*n+c],clean=ink[n]?back[3*n+c]:rest;
          const delta=rgb[c]-clean;
          // Fade the rest-colour residual over the first two pixels of travel.
          const moved=clean+delta*a*gate;
          const residual=rest-(clean+delta*ink[n]/255*gate);
          pixels[4*n+c]=Math.round(Math.max(0,Math.min(255,moved+(1-mix)*residual)));
        }
      }
    }
    return {pixels};
  }
  return {id,x,y,w,h,side,edit,evaluate};
}
