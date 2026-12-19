// Offline, premultiplied RGBA in matching row order. The original passes and pose
// remain available even if the candidate cannot restore every exposed pixel.
function check(ok,message){
  if(!ok)throw Error(message);
}

export function eyeBinding(model,profile){
  const gaze=model.bindings.gaze?.parameter;
  if(!gaze||!profile)return null;
  const {moving,backing,rect}=profile;
  const layers=new Map(model.geometry.parts.map(p=>[p.id,p]));
  const effects=model.recipe.parameters[gaze].effects;
  const parent=layers.get(moving[0])?.parent;
  check(parent&&[...moving,...backing].every(id=>layers.get(id)?.parent===parent),
    'Mismatched eye parent');
  check(!model.sharedCoverage&&moving.length&&backing.length&&
    new Set([...moving,...backing]).size===moving.length+backing.length,'Invalid eye groups');
  check(effects.length===moving.length&&moving.every(id=>
    layers.get(id)?.neutral_opacity===1&&layers.get(id).ownership==='exclusive'&&
    effects.some(e=>e.target===id&&e.channel==='x'&&Number.isFinite(e.gain)&&
      e.gain!==0&&e.gain===effects[0].gain)),'Incomplete gaze binding');
  for(const id of backing){
    const p=layers.get(id);
    check(p?.neutral_opacity===0&&p.ownership==='hidden'&&p.hidden_source==='authored',
      'Missing authored backing: '+id);
  }
  const [w,h]=model.recipe.canvas.size;
  const [x,y,width,height]=rect;
  check(rect.length===4&&rect.every(Number.isSafeInteger)&&x>=0&&y>=0&&
    width>0&&height>0&&x+width<=w&&y+height<=h,'Invalid eye region');
  return {moving,backing,rect,gaze,gain:effects[0].gain};
}

// Compare each vertex to the identical head pose with zero gaze. This
// catches an independently drifting highlight even inside an opaque eye.
export function eyeMotion(binding,frame,center,value){
  let error=0,minimum=Infinity,maximum=0,worst=null;
  for(const id of binding.moving){
    const part=f=>f.parts.find(p=>p.id===id);
    const a=part(frame),b=part(center);
    check(a?.opacity===1&&b?.opacity===1&&a.vertices.length>0&&
      a.vertices.length===b.vertices.length,'Expected open eyes: '+id);
    const [u,,,v]=b.matrix;
    for(const [i,[x,y]] of a.vertices.entries()){
      const [r,s]=b.vertices[i],dx=x-r,dy=y-s;
      const residual=Math.hypot(dx-u*value*binding.gain,dy-v*value*binding.gain);
      check(Number.isFinite(residual),'Invalid gaze displacement');
      if(residual>error){error=residual;worst=id}
      minimum=Math.min(minimum,Math.hypot(dx,dy));
      maximum=Math.max(maximum,Math.hypot(dx,dy));
    }
  }
  return {minimum,maximum,error,worst};
}

export function eyeCoverage(width,height,neutral){
  const n=width*height;
  const valid=p=>p instanceof Uint8Array&&p.length===4*n;
  check(Number.isSafeInteger(width)&&Number.isSafeInteger(height)&&width>0&&height>0&&
    valid(neutral),'Invalid neutral pass');
  const mask=new Uint8Array(n);
  // Supply a one-pixel guard band when auditing an inclusive rectangle.
  for(let y=1;y<height-1;y++)for(let x=1;x<width-1;x++){
    const i=y*width+x;
    mask[i]=[i,i-1,i+1,i-width,i+width].every(k=>neutral[4*k+3]>=250);
  }
  return ({composite,centered,moving,stationary,backing,project})=>{
    check([composite,centered,moving,stationary,backing].every(valid),'Invalid eye pass');
    const pixels=composite.slice(),secondary=new Uint8Array(4*n);
    const stats={low:0,clear:0,exposed:0,covered:0,other:0,excluded:0,
      projected:0,backed:0,changed:0,remaining:0};
    for(let p=0;p<n;p++){
      const i=p*4,a=composite[i+3];
      if(!mask[p]){
        if(a<128&&p>=width&&p<n-width&&p%width&&p%width!==width-1)stats.excluded++;
        continue;
      }
      const vacated=centered[i+3]>=128&&moving[i+3]<128;
      if(vacated&&stationary[i+3]>=128)stats.covered++;
      if(a<128){
        stats.low++;
        if(!a)stats.clear++;
        if(vacated)stats.exposed++;
        else stats.other++;
      }
      // Keep opaque detail byte-identical. Only contribute behind the
      // foreground, tapering to zero before the opaque interior.
      if(a<192){
        if(project&&backing[i+3]<192&&!vacated&&moving[i+3]===0)project(p,secondary);
        const under=secondary[i+3]>backing[i+3]?secondary:backing;
        const weight=(192-a)/192;
        for(let k=0;k<4;k++)pixels[i+k]=Math.min(255,Math.round(composite[i+k]+weight*under[i+k]));
        if(pixels[i+3]!==a)stats.changed++;
        if(a<128&&pixels[i+3]>=128)stats[under===secondary?'projected':'backed']++;
      }
      if(pixels[i+3]<128)stats.remaining++;
    }
    return {stats,pixels};
  };
}
