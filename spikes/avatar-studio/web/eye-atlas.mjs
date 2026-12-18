// Decode the original cuts at texel centers. Never derive ownership from
// filtered framebuffer values at an edge between two exclusive cuts.
export async function eyeAtlas(model,{moving,rect}){
  const [width,height]=model.recipe.canvas.size;
  const owner=new Uint16Array(width*height);
  const texels=new Uint8Array(4*owner.length);
  const parts=model.geometry.parts;
  const pivot=parts.find(p=>p.id===moving[0]).parent;
  if(!pivot||parts.length>65535)throw Error('Invalid eye parent or layer count');
  const canvas=document.createElement('canvas');
  const ctx=canvas.getContext('2d',{willReadFrequently:true});
  for(const [j,p] of parts.entries()){
    if(p.parent!==pivot||p.neutral_opacity!==1||p.ownership!=='exclusive')continue;
    const [x,y,r,b]=p.bounds;
    const image=new Image();
    image.src=model.textures[p.id];
    await image.decode();
    if(image.width!==r-x||image.height!==b-y||x<0||y<0||r>width||b>height)
      throw Error('Unregistered eye texture: '+p.id);
    canvas.width=r-x;canvas.height=b-y;
    ctx.drawImage(image,0,0);
    const rgba=ctx.getImageData(0,0,r-x,b-y).data;
    for(let v=y,i=0;v<b;v++)for(let u=x;u<r;u++,i+=4){
      const k=v*width+u,a=rgba[i+3];
      if(!a)continue;
      if(owner[k])throw Error('Overlapping exclusive cuts: '+p.id);
      owner[k]=j+1;
      texels[4*k+3]=a;
      if(!moving.includes(p.id))for(let c=0;c<3;c++)
        texels[4*k+c]=Math.round(rgba[i+c]*a/255);
    }
  }
  const [x,y,w,h]=rect;
  const neutral=new Uint8Array(4*w*h),counts=Object.create(null);
  for(let row=0;row<h;row++)for(let col=0;col<w;col++){
    const k=(y+h-1-row)*width+x+col;
    neutral[4*(row*w+col)+3]=texels[4*k+3];
    const id=parts[owner[k]-1]?.id;
    if(id)counts[id]=(counts[id]??0)+1;
  }
  // Conservative secondary source for seams beyond the authored backing.
  // Reproject the rigid parent only, excluding every moving texel. This
  // estimates the background, never the foreground's local mesh position.
  function stationary([a,b,u,c,d,v]){
    const det=a*d-b*c;
    if(!(det>0))throw Error('Invalid eye basis');
    return (p,out)=>{
      const dx=x+p%w+.5-u,dy=y+h-Math.floor(p/w)-.5-v;
      const col=Math.floor((d*dx-b*dy)/det),row=Math.floor((a*dy-c*dx)/det);
      if(col<0||col>=width||row<0||row>=height)return;
      const k=row*width+col,id=parts[owner[k]-1]?.id;
      if(!id||moving.includes(id)||texels[4*k+3]<250)return;
      out.set(texels.subarray(4*k,4*k+4),4*p);
    };
  }
  return {neutral,counts,owner,stationary};
}
