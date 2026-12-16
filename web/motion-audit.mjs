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
