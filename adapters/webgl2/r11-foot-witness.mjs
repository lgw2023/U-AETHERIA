async ({rows, definition, profile, limits, box, controls, video, flexPolicy}) => {
  const base = '/package/legs/';
  const {loadLiveRenderer} = await import(base + 'r05-live.mjs');
  const {bindS05Upper, amplitude, upperValues} = await import(base + 'r08-s05-upper.mjs');
  const {planUpperBody} = await import('/upper-motion.mjs');
  const {bindRollingFeet, rollingPose, rollingMasks} = await import(base + 'r11-foot-rig.mjs');
  const {allowedContact} = await import('/sole-roll.mjs');
  const {groundClearance} = await import('/leg-joints.mjs');
  const {bindRightFlex, rightFlex, flexMasks} = await import(base + 'r11-flex-rig.mjs');
  const leg = definition.sides.right;
  const bind = chart => {
    const bound = bindRollingFeet(chart, definition);
    if (flexPolicy) bindRightFlex(bound, chart, leg, flexPolicy);
    return bound;
  };
  const rolling = rollingMasks(definition);
  const canvas = document.createElement('canvas'), baselineCanvas = document.createElement('canvas');
  const baseline = await loadLiveRenderer(baselineCanvas, '/package/baseline/', {bind: bindS05Upper});
  const live = await loadLiveRenderer(canvas, base, {
    bind, jointMasks: flexPolicy ? flexMasks(rolling, flexPolicy) : rolling,
  });
  const [width,height] = live.chart.size;
  const [left,top,right,bottom] = box;
  const image = document.createElement('canvas');
  const context = image.getContext('2d');
  const metrics = [], rejected = [], samples = {}, controlReports = {}, footage = [];
  const commonTimes = new Map();
  let crossClockComparisons = 0;
  let crossClockMatches = true;
  const sides = ['right','left'];
  const boots = Object.fromEntries(sides.map(side => {
    const {shaft, cuff} = definition.sides[side].bindings;
    return [side, {all: new Set([...shaft, ...cuff]), main: shaft.find(id =>
      id.includes('Near-Boot-Body') || id.includes('Body-Fragment'))}];
  }));
  const encode = bytes => {
    let value = '';
    for (let offset = 0; offset < bytes.length; offset += 8192) {
      value += String.fromCharCode(...bytes.subarray(offset, offset+8192));
    }
    return btoa(value);
  };
  const png = () => image.toDataURL().split(',')[1];
  const upper = packet => upperValues(amplitude(planUpperBody(packet, live.chart.upper)));

  function rasterBottom(frame, side, reveal) {
    const pixels = live.adapter.draw({...frame, parts: frame.parts.map(part => {
      if (!boots[side].all.has(part.id)) return {...part, opacity:0};
      return reveal ? {...part, opacity:1, clip:undefined} : part;
    })}, {synchronize:true, clipUpdates:[]});
    for (let y = height-1; y >= top; y--) {
      const row = (height - y - 1) * width;
      for (let x = 0; x < width; x++) {
        if (pixels[(row + x)*4 + 3] >= 128) return y;
      }
    }
    throw Error('GPU boot isolation has no A128 pixels: ' + side);
  }

  function feetMetrics(packet, frame, driven) {
    const [rootX,rootY] = packet.rootOffset;
    return Object.fromEntries(packet.feet.map(foot => {
      const {side} = foot;
      const sole = profile.sides[side];
      const contact = driven.feet[side];
      const {angle, state, point, anchor} = contact;
      const [m,n,t,p,q,u] = frame.parts.find(part => part.id === boots[side].main).matrix;
      const place = ([x,y]) => [m*(x+.5)+n*(y+.5)+t-.5+rootX, p*(x+.5)+q*(y+.5)+u-.5+rootY];
      const ground = sole.neutral.y;
      const {pixelsPerCharacterHeight: scale} = profile.coordinates;
      const [,, z] = state === 'Swing' ? foot.world : foot.anchor;
      const elevation = state === 'Swing' ? foot.world[1] : foot.anchor[1];
      const expected = [anchor[0]-sole.neutral.referencePoint[0]+profile.coordinates.movementAnchor[0]+z*scale,
        anchor[1]-elevation*scale];
      const lockErrorPx = Math.hypot(...place(point).map((value, i) => value - expected[i]));
      const geometry = groundClearance(sole.contour, place, ground);
      // A128 quantizes the tangent to a pixel center. Identify the intentional
      // 1px boundary band using LOCO's authored clearance independently.
      const boundary = state === 'Swing' && -foot.local[1] < 1 &&
        (foot.swingPhase < .12 || foot.swingPhase > .88);
      return [side, {state, angle, point, anchor, worldContact:[0,(ground-place(point)[1])/scale,
        (place(point)[0]-profile.coordinates.movementAnchor[0])/scale], geometry, boundary, lockErrorPx,
        witnessPoints:[...sole.supportHull.slice(0,1),...sole.supportHull.slice(-1)].map(place),
        raster:ground-rasterBottom(frame,side,true), visibleRaster:ground-rasterBottom(frame,side,false),
        phase:foot.swingPhase, localLift:-foot.local[1]}];
    }));
  }

  function bindings(before, after) {
    return after.parts.every((part,i) => {
      const source = live.geometry.parts[i];
      if (flexPolicy?.mesh.layers.includes(part.id)) return source.side === 'right' && source.mode === 'row';
      if (sides.some(side => definition.sides[side].bindings.shaft.includes(part.id))) return true;
      const previous = before.parts[i];
      return JSON.stringify(previous.matrix) === JSON.stringify(part.matrix) &&
        JSON.stringify(previous.vertices) === JSON.stringify(part.vertices);
    });
  }

  function masks(original, pixels) {
    const a = new Uint8Array(Math.ceil((right-left)*(bottom-top)/8)), b = a.slice();
    let index = 0, protectedChanges = 0, changed = 0;
    const protectedBounds = [width,height,0,0];
    for (let y=0; y<height; y++) for (let x=0; x<width; x++) {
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
    return {baseline:encode(a), candidate:encode(b), changed, protectedChanges,
      protectedBounds:protectedChanges ? protectedBounds : null};
  }

  function capture(track, phase) {
    const captured = {};
    for (const [label, source] of [['baseline',baselineCanvas], ['candidate',canvas]]) {
      [image.width,image.height] = [right-left,bottom-top];
      context.drawImage(source,left,top,image.width,image.height,0,0,image.width,image.height);
      captured[label+'-detail'] = png();
      [image.width,image.height] = [372,496];
      context.fillStyle = '#ede7de';
      context.fillRect(0,0,image.width,image.height);
      context.drawImage(source,0,0,image.width,image.height);
      captured[label] = png();
    }
    samples[track+'-'+(phase ?? 'neutral').replace('/','_')] = captured;
  }

  function drive(packet, isolated) {
    const pose = rollingPose(packet,definition,profile,limits,isolated);
    if (flexPolicy) {
      const foot = packet.feet.find(foot => foot.side === 'right');
      pose.flex = rightFlex(foot,pose.feet.right,leg,flexPolicy);
      if (pose.flex.values) Object.assign(pose.values,pose.flex.values);
    }
    return pose;
  }

  for (const {packet, phase, track, sample, isolated, event} of rows) {
    const pose = drive(packet,isolated);
    if (pose.flex && !pose.flex.values) {
      rejected.push({track,phase,flex:pose.flex.answer,contact:pose.feet.right.state});
      continue;
    }
    const values = upper(packet);
    const old = baseline.draw(packet, packet.generation, {registered:true, synchronize:true, values});
    const result = live.draw(packet, packet.generation, {registered:true, synchronize:true,
      values:{...values,...pose.values}, maskPose:pose});
    if (result.status !== 'ok') throw Error('Foot pose failed: ' + result.status);
    if (sample) capture(track, phase);
    metrics.push({track, phase, ...masks(old.pixels,result.pixels), feet:feetMetrics(packet,result.frame,pose),
      event, bindings:bindings(old.frame,result.frame),
      flex:pose.flex?.answer, effectiveAnkleDelta:pose.flex && pose.feet.right.angle-pose.flex.answer.shinAngle,
      donors:result.frame.parts.filter(part => part.clip && part.opacity).map(part => part.id),
      uploadBytes:result.uploadBytes, maskMs:result.maskMs});
  }

  for (const [label, sequence] of Object.entries(controls)) {
    // Independent time samplings must start with fresh draw/generation ownership.
    const playerCanvas = document.createElement('canvas');
    const player = await loadLiveRenderer(playerCanvas, base, {
      bind, jointMasks: flexPolicy ? flexMasks(rolling, flexPolicy) : rolling,
    });
    let held, play, samePause = false, sameResume = false, zeroUpload = false, prior;
    const states = new Set(), observed = new Set(), skippedContacts = [];
    const compare = (a, b) => a.length === b.length && a.every((value, i) => value === b[i]);
    for (const {packet, label: op} of sequence) {
      const pose = drive(packet);
      if (pose.flex && !pose.flex.values) throw Error('Right leg rejected during controls: ' + pose.flex.answer.status);
      const result = player.draw(packet,packet.generation,{values:{...upper(packet),...pose.values},
        synchronize:!!op, maskPose:pose});
      if (result.status !== 'ok') throw Error('Control draw failed: ' + result.status);
      const signature = JSON.stringify([packet.generation,packet.rootOffset,packet.feet,pose.values]);
      const sameTime = commonTimes.get(packet.time);
      if (sameTime !== undefined) {
        crossClockComparisons++;
        crossClockMatches &&= sameTime === signature;
      } else {
        commonTimes.set(packet.time,signature);
      }
      const snapshot = op ? [encode(result.pixels),JSON.stringify(pose.values)] : null;
      if (op === 'play') play = packet;
      if (op === 'pause') held = snapshot;
      if (op === 'hold') {
        samePause = compare(snapshot, held);
        zeroUpload = result.uploadBytes === 0;
      }
      if (op === 'resume') sameResume = compare(snapshot, held);
      states.add(packet.movement[2]);
      for (const side of sides) {
        const state = pose.feet[side].state;
        observed.add(state);
        // Coarse clocks may skip a contact interval. Dense boundary probes
        // exercise exact legal transitions separately.
        if (prior && !allowedContact(prior[side].state,state)) skippedContacts.push([side,prior[side].state,state]);
      }
      prior = pose.feet;
      if (video && label === '30Hz' && Math.abs(packet.time*30-Math.round(packet.time*30)) < 1e-9) {
        footage.push(videoFrameFrom(playerCanvas));
      }
    }
    const stale = player.draw(play,play.generation).status === 'stale';
    player.adapter.dispose();
    const released = !Object.values(player.adapter.ownership()).some(Boolean);
    controlReports[label] = {frames:sequence.length, states:[...states], contacts:[...observed], skippedContacts,
      samePause, sameResume, zeroUpload, stale, released,
      passed:samePause && sameResume && zeroUpload && stale && released && states.has('Idle') && states.has('Braking')
        && !skippedContacts.length};
  }

  function videoFrameFrom(source) {
    const filmed = {};
    for (const [w,h] of [[186,248],[372,496]]) {
      [image.width,image.height] = [w*2,h];
      for (const [i, bg] of ['#ede7de','#303545'].entries()) {
        context.fillStyle = bg;
        context.fillRect(i*w,0,w,h);
        context.drawImage(source,i*w,0,w,h);
      }
      filmed[w+'x'+h] = png();
    }
    return filmed;
  }

  const renderer = live.adapter.gl.getParameter(
    live.adapter.gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
  for (const item of [live,baseline]) item.adapter.dispose();
  return {metrics,rejected,samples,renderer,released:live.adapter.ownership(),controls:controlReports, crossClockComparisons,crossClockMatches,video:footage};
}
