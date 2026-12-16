// A finite grid of neutral/extreme values is a diagnostic, not a motion certificate.
export function audit({bindings,evaluator,renderer},research,targets,meshGuard) {
  let combinations=[{}];
  for (const kind of Object.keys(bindings)) {
    const levels=kind==='blink'?[0,1]:[-1,0,1];
    combinations=combinations.flatMap(base=>levels.map(v=>({...base,[kind]:v})));
  }
  const seen=new Set();
  const layers=evaluator.parts.map(([part])=>({
    rest:part.geometry.vertices, guard:meshGuard(part.geometry), id:part.id
  }));
  const report={samples:0,failures:0,maxGap:0,sharedPairs:0};
  const pairs=[];
  if (renderer.sharedCoverage) {
    const anchors=new Map();
    for (const [i,layer] of layers.entries()) {
      for (const [j,point] of layer.rest.entries()) {
        const key=point.join(',');
        if (anchors.has(key)) pairs.push([...anchors.get(key),i,j]);
        else anchors.set(key,[i,j]);
      }
    }
  }
  report.sharedPairs=pairs.length;
  for (const signal of combinations) {
    const values=targets(bindings,signal,{research});
    const key=JSON.stringify(values);
    if (seen.has(key)) continue;
    seen.add(key);
    report.samples++;
    try {
      const {parts}=evaluator.evaluate(values,0,{meshTargets:true});
      if (parts.length!==layers.length) throw Error('Missing layer');
      for (const [i,part] of parts.entries()) {
        const layer=layers[i];
        if (layer.id!==part.id) throw Error('Layer order mismatch');
        layer.guard(part.vertices,part.id);
      }
      let gap=0, seam;
      for (const [i,j,k,l] of pairs) {
        const [x,y]=parts[i].vertices[j], [u,v]=parts[k].vertices[l];
        const distance=Math.hypot(x-u,y-v);
        if (distance>gap) {
          gap=distance;
          seam=parts[i].id+' / '+parts[k].id;
        }
      }
      report.maxGap=Math.max(report.maxGap,gap);
      if (gap>1e-6) throw Error('Shared seam: '+seam);
    } catch (error) {
      report.failures++;
      report.first??={signal,values,reason:error.message};
    }
  }
  return report;
}

// Readback RGBA has a bottom-left origin. Counts are orientation independent.
export function coverageLoss(open,closed,width,height) {
  if(open.length!==width*height*4 || closed.length!==open.length) throw Error('RGBA size mismatch');
  let lost=0,interior=0;
  for(let i=3;i<open.length;i+=4) {
    if(open[i]<250 || closed[i]>=128) continue;
    lost++;
    const pixel=(i-3)/4,x=pixel%width,y=Math.floor(pixel/width);
    if(x<2 || x>=width-2 || y<2 || y>=height-2) continue;
    let solid=true;
    for(let dy=-2;dy<=2 && solid;dy++)
      for(let dx=-2;dx<=2;dx++) if(open[i+4*(dy*width+dx)]<250) {solid=false;break}
    if(solid) interior++;
  }
  return {lost,interior};
}

// Only the isolated blink varies. Probe the intended range off the visible
// timeline, then restore neutral even if one endpoint cannot be rendered.
export function blinkCoverage({renderer,evaluator,bindings},targets) {
  if(!bindings.blink) return null;
  const neutral=evaluator.evaluate({});
  const {width,height}=renderer.canvas;
  renderer.draw(neutral);
  const open=renderer.read().slice(),samples=[];
  try {
    for(const blink of [.25,.5,.75,1]) {
      const values=targets(bindings,{blink},{research:true});
      renderer.draw(evaluator.evaluate(values));
      samples.push({blink,...coverageLoss(open,renderer.read(),width,height)});
    }
    return {samples,blocked:samples.some(p=>p.interior>0)};
  } catch(error) {
    return {samples,blocked:true,error:error.message};
  } finally {
    renderer.draw(neutral,{forcePresent:true});
  }
}
