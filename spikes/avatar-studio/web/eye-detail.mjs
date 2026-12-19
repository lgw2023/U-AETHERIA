// Optional finish for an inked, open-eye rig. Work from the unmodified
// readback so neither traversal order nor previous frames can spread ink.
export function eyeDetail(width,height,{composite,centered,moving},coverage){
  const n=width*height;
  if(!Number.isSafeInteger(width)||!Number.isSafeInteger(height)||width<3||height<3||
     ![composite,centered,moving,coverage].every(p=>p instanceof Uint8Array&&p.length===4*n))
    throw Error('Invalid eye detail pass');
  const result=coverage.slice();
  for(let i=0;i<4*n;i+=4){
    const a=composite[i+3],target=coverage[i+3];
    // The coverage pass owns the mask, backing availability and output alpha.
    if(target<=a||a>=192||(!moving[i+3]&&!centered[i+3]))continue;
    // At very low alpha there are too few quantization levels to recover
    // straight color. Estimate ink transmission from nearby solid samples.
    let light=1;
    const x=i/4%width,y=Math.floor(i/4/width);
    for(let v=Math.max(0,y-2);v<=Math.min(height-1,y+2);v++){
      for(let u=Math.max(0,x-2);u<=Math.min(width-1,x+2);u++){
        const j=4*(v*width+u),opacity=composite[j+3];
        if(opacity<=128)continue;
        const luma=.299*composite[j]+.587*composite[j+1]+.114*composite[j+2];
        const support=Math.min(1,(opacity-128)/64);
        light=Math.min(light,1-support*(1-luma/opacity));
      }
    }
    const t=Math.min(1,a/160),confidence=t*t*(3-2*t);
    const strength=Math.min(1,Math.max(moving[i+3],centered[i+3])/192);
    for(let k=i;k<i+3;k++){
      const ink=coverage[k]*light*light;
      const straight=a?composite[k]*target/a:0;
      const detail=Math.max(composite[k],ink*(1-confidence)+straight*confidence);
      result[k]=Math.min(target,Math.round(coverage[k]+strength*(detail-coverage[k])));
    }
  }
  return result;
}
