async ({rows, definition, experiment, contour, box}) => {
  const base = '/package/legs/';
  const {loadLiveRenderer} = await import(base + 'r05-live.mjs');
  const {bindS05Upper, amplitude, upperValues} = await import(base + 'r08-s05-upper.mjs');
  const {planUpperBody} = await import('/upper-motion.mjs');
  const {bindLeg, articulation, jointMaskOptions} = await import(base + 'joint-rig.mjs');
  const {contactTransform, groundClearance} = await import('/leg-joints.mjs');
  const {side, mode} = experiment;
  const leg = definition.sides[side];
  const canvas = document.createElement('canvas'), baselineCanvas = document.createElement('canvas');
  const baseline = await loadLiveRenderer(baselineCanvas, '/package/baseline/', {bind: bindS05Upper});
  const live = await loadLiveRenderer(canvas, base, {
    bind: chart => bindLeg(bindS05Upper(chart), definition, side, mode === 'ik'),
    jointMasks: jointMaskOptions(leg, side, mode === 'ik'),
  });
  const [width,height] = live.chart.size;
  const [left,top,right,bottom] = box;
  const shoe = new Set(leg.bindings.shaft);
  const visibleShoe = leg.bindings.shaft.find(id => id.includes('Near-Boot-Body') || id.includes('Body-Fragment'));
  const image = document.createElement('canvas');
  const context = image.getContext('2d');
  const metrics = [], samples = {};
  const encode = bytes => {
    let value = '';
    for (let offset = 0; offset < bytes.length; offset += 8192) {
      value += String.fromCharCode(...bytes.subarray(offset, offset+8192));
    }
    return btoa(value);
  };
  function matte(rendered, displayWidth, displayHeight, color) {
    [image.width,image.height] = [displayWidth,displayHeight];
    context.fillStyle = color;
    context.fillRect(0,0,image.width,image.height);
    context.drawImage(rendered,0,0,image.width,image.height);
  }
  const groundY = leg.contact.y;
  const [spanFirst] = leg.contact.spansXHalfOpen[0];
  const spanLast = leg.contact.spansXHalfOpen.at(-1)[1]-1;
  const contacts = [['HeelContact',spanFirst,-1], ['ToeContact',spanLast,1]].map(([state,x,sign]) => {
    const point = [x,groundY];
    const sweep = [];
    for (let i=0; i<=16; i++) {
      const angle = sign*i/4;
      const place = contactTransform({state, angle, point, anchor: point});
      sweep.push({angle, clearance: groundClearance(contour,place,groundY), pivotError: Math.hypot(
        place(point)[0]-point[0],place(point)[1]-point[1])});
    }
    return {state, point, sweep};
  });
  for (const {packet, phase, track, sample} of rows) {
    const foot = packet.feet.find(foot => foot.side === side);
    const driven = articulation(foot, leg, experiment, contour);
    const values = upperValues(amplitude(planUpperBody(packet, live.chart.upper)));
    const old = baseline.draw(packet, packet.generation, {registered: true, synchronize: true, values});
    if (driven.answer && !driven.pose) {
      metrics.push({phase, track, answer: driven.answer, error: driven.answer.status});
      continue;
    }
    const options = {registered: true, synchronize: true, values: {...values,...driven.values}, maskPose: driven};
    const result = live.draw(packet, packet.generation, options);
    if (result.status !== 'ok') throw Error('Joint pose failed: ' + result.status);
    const {frame,pixels} = result;
    const original = old.pixels;
    const a = new Uint8Array(Math.ceil((right-left)*(bottom-top)/8)), b = a.slice();
    let index = 0, protectedChanges = 0, changed = 0;
    const protectedBounds = [width,height,0,0];
    for (let y=0; y<height; y++) {
      for (let x=0; x<width; x++) {
        const offset = ((height-y-1)*width+x)*4;
        const differs = pixels[offset] !== original[offset] || pixels[offset+1] !== original[offset+1] ||
          pixels[offset+2] !== original[offset+2] || pixels[offset+3] !== original[offset+3];
        changed += Number(differs);
        if (x < left || x >= right || y < top || y >= bottom) {
          if (differs) {
            protectedChanges++;
            protectedBounds[0] = Math.min(x, protectedBounds[0]);
            protectedBounds[1] = Math.min(y, protectedBounds[1]);
            protectedBounds[2] = Math.max(x+1, protectedBounds[2]);
            protectedBounds[3] = Math.max(y+1, protectedBounds[3]);
          }
          continue;
        }
        a[index>>3] |= Number(original[offset+3]>=128) << (index&7);
        b[index>>3] |= Number(pixels[offset+3]>=128) << (index&7);
        index++;
      }
    }
    const captures = {};
    if (sample) {
      for (const [name, source] of [['row',baselineCanvas],['joint',canvas]]) {
        matte(source,372,496,'#eeeae3');
        captures[name] = image.toDataURL().split(',')[1];
        [image.width,image.height] = [right-left,bottom-top];
        context.drawImage(source,left,top,image.width,image.height,0,0,image.width,image.height);
        captures[name+'-detail'] = image.toDataURL().split(',')[1];
      }
      samples[track+'-'+phase.replace('/','_')] = captures;
    }
    const part = frame.parts.find(part => part.id === visibleShoe);
    const [m,n,t,p,q,u] = part.matrix;
    const [rx,ry] = leg.contact.baselinePoint.map(v => v+.5);
    const [shiftX,shiftY] = packet.rootOffset;
    const {worldScalePx: scale, movementAnchorSourcePx: [anchorX]} = definition.coordinates;
    const supportError = foot.contact === 'support' ? Math.hypot(
      m*rx+n*ry+t-.5+shiftX-anchorX-foot.anchor[2]*scale,
      p*rx+q*ry+u-.5+shiftY-groundY+foot.anchor[1]*scale) : null;
    const isolated = live.adapter.draw({...frame, rootOffset:[0,0], parts:frame.parts.map(part => ({
      ...part, opacity: shoe.has(part.id) ? part.opacity : 0,
    }))}, {synchronize:true,clipUpdates:[]});
    let bottomPixel = null;
    for (let y=Math.min(height-1,groundY+20); y>=groundY-30 && bottomPixel===null; y--) {
      for (let x=left; x<right; x++) {
        if (isolated[((height-y-1)*width+x)*4+3] >= 128) {
          bottomPixel = y;
          break;
        }
      }
    }
    metrics.push({phase, track, contact:foot.contact, swingPhase:foot.swingPhase, angle:driven.angle,
      lift:driven.lift, geometricClearance:driven.clearance, rasterClearance:bottomPixel===null ? null : groundY-bottomPixel,
      supportError, pose:driven.pose, protectedChanges, changed, fixed:encode(a), joint:encode(b),
      protectedBounds:protectedChanges ? protectedBounds : null,
      maskUploadBytes:result.uploadBytes, baselineMaskUploadBytes:old.uploadBytes, maskEvaluationMs:result.maskMs,
      visibleIncrements:frame.parts.filter(part => part.clip && part.opacity).map(part => part.id)});
  }
  const renderer = live.adapter.gl.getParameter(
    live.adapter.gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
  for (const item of [live,baseline]) item.adapter.dispose();
  return {metrics,samples,contacts,renderer,released:live.adapter.ownership()};
}
