async ({rows, region, contacts, controls, protection = [0, 1026, 1086, 1448], scale = 1241}) => {
  const {planUpperBody} = await import('/upper-motion.mjs');
  const {loadLiveRenderer} = await import('/package/legs/r05-live.mjs');
  const canvas = document.createElement('canvas');
  const live = await loadLiveRenderer(canvas, '/package/legs/');
  const {chart, adapter, geometry} = live;
  const gl = adapter.gl;
  const renderer = gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
  const [width, height] = chart.size;
  const [x, y, r, b] = region;
  const samples = {}, costs = [];
  const encode = pixels => {
    let data = '';
    for (let i = 0; i < pixels.length; i += 8192) data += String.fromCharCode(...pixels.subarray(i, i + 8192));
    return btoa(data);
  };
  const crop = pixels => {
    const result = new Uint8Array((r-x)*(b-y)*4);
    for (let j = y; j < b; j++) {
      const start = ((height-1-j)*width+x)*4;
      result.set(pixels.subarray(start, start+(r-x)*4), (j-y)*(r-x)*4);
    }
    return result;
  };
  const results = [];
  if (!geometry.parts.some(part => part.role === 'anatomical-right-leg-band' &&
      part.side === 'right' && part.mode === 'row' &&
      part.deformation.vertex_weights.every(weights => weights.left === undefined))) {
    throw Error('Leg band lost its anatomical owner');
  }
  let neutral, peakTarget = 0, peakVertex = 0, peakStageRoot = 0, protectedChanges = 0, badClip = false;
  let stage = null;
  for (const row of rows) {
    const result = live.draw(row.motion, row.motion.generation, {registered: true, synchronize: true});
    costs.push({poseMs: result.poseMs, maskMs: result.maskMs, maskAndPatchMs: result.maskAndPatchMs,
      syncDrawMs: result.drawMs, uploadBytes: result.uploadBytes});
    if (result.status !== 'ok') throw Error('Motion packet rejected');
    const frame = result.frame;
    peakStageRoot = Math.max(peakStageRoot, Math.abs(frame.rootOffset[0] - row.native_root[2]*scale));
    const feet = Object.fromEntries(row.motion.feet.map(foot => [foot.side, foot]));
    for (const [i, target] of frame.parts.entries()) {
      const part = geometry.parts[i];
      if (part.mode === 'rigid') {
        const foot = feet[part.side];
        const [cx,cy] = contacts[part.side];
        const [, , dx, , , dy] = target.matrix;
        const native = row.soles[part.side === 'left' ? 'L' : 'R'];
        peakTarget = Math.max(peakTarget, Math.hypot((cx+dx)-native[0], (cy+dy)-native[1]));
        if (frame.contacts[part.side] !== foot.contact) throw Error('Lost contact state');
      } else if (part.mode === 'row') {
        const foot = feet[part.side];
        for (const [vertex, [sx, sy]] of part.geometry.vertices.entries()) {
          const weight = part.deformation.vertex_weights[vertex][part.side];
          const [tx, ty] = target.vertices[vertex];
          peakVertex = Math.max(peakVertex, Math.hypot(tx-sx-weight*foot.local[0], ty-sy-weight*foot.local[1]));
        }
      }
    }
    const {pixels} = result;
    if (row.phase === '1/2') {
      for (const size of [[186, 248], [372, 496]]) {
        const sample = document.createElement('canvas');
        [sample.width, sample.height] = size;
        const ctx = sample.getContext('2d');
        const key = row.mode + '-' + size.join('x');
        ctx.drawImage(canvas, 0, 0, ...size);
        samples[key] = sample.toDataURL().split(',')[1];
        for (const [name, color] of [['light', '#f5f5f5'], ['dark', '#222222']]) {
          ctx.globalCompositeOperation = 'destination-over';
          ctx.fillStyle = color;
          ctx.fillRect(0, 0, ...size);
          samples[key + '-' + name] = sample.toDataURL().split(',')[1];
          ctx.globalCompositeOperation = 'source-over';
          ctx.clearRect(0, 0, ...size);
          ctx.drawImage(canvas, 0, 0, ...size);
        }
      }
    }
    neutral ??= pixels.slice();
    for (let j = 0; j < pixels.length; j += 4) {
      const py = height-1-Math.floor(j/(width*4)), px = (j / 4) % width;
      const [left, top, right, bottom] = protection;
      if ((py < top || py >= bottom || px < left || px >= right) && (pixels[j] !== neutral[j] || pixels[j+1] !== neutral[j+1] ||
          pixels[j+2] !== neutral[j+2] || pixels[j+3] !== neutral[j+3])) protectedChanges++;
    }
    results.push(encode(crop(pixels)));
    if (row.mode === 'steady' && row.phase === '1') {
      const localPixels = pixels.slice();
      const staged = live.draw(row.motion, row.motion.generation, {synchronize:true}).pixels;
      const dx = frame.rootOffset[0];
      if (!Number.isInteger(dx) || dx === 0 || frame.rootOffset[1] !== 0) throw Error('Invalid stage witness');
      stage = {channelsDifferent:0, maxChannelDelta:0, a128Different:0};
      for (let j = 0; j < height; j++) {
        for (let i = 0; i < width; i++) {
          const base = (j*width+i)*4;
          const shifted = base-dx*4;
          for (let c = 0; c < 4; c++) {
            const expected = i - dx >= 0 && i - dx < width ? localPixels[shifted+c] : 0;
            const delta = Math.abs(staged[base+c] - expected);
            if (delta) stage.channelsDifferent++;
            stage.maxChannelDelta = Math.max(stage.maxChannelDelta, delta);
            if (c === 3 && (staged[base+c] >= 128) !== (expected >= 128)) stage.a128Different++;
          }
        }
      }
    }
    if (results.length === 2) {
      const clipped = frame.parts.find(part => part.clip);
      const saved = clipped.clip;
      clipped.clip = [0, 0, 8, 8, live.initialization.clipTextureSize[0], 0];
      try { adapter.draw(frame, {clipUpdates:[]}); }
      catch (e) { badClip = e.message === 'Invalid clip region'; }
      clipped.clip = saved;
    }
  }
  const final = adapter.read();
  let finalDifferent = 0;
  for (let i = 0; i < final.length; i += 4) {
    if (final[i] !== neutral[i] || final[i+1] !== neutral[i+1] ||
      final[i+2] !== neutral[i+2] || final[i+3] !== neutral[i+3]) finalDifferent++;
  }
  const report = {...adapter.report};
  // Compare only registered pixels while verifying the independent stage offset.
  const {rows: input, labels} = controls;
  const control = {};
  let previous;
  for (let i = 0; i < input.length; i++) {
    const packet = input[i];
    const rendered = live.draw(packet, 2 + packet.generation, {registered:true, synchronize:true});
    // The transport and the consumer agree on the new generation.
    if (rendered.status !== 'stale') throw Error('Generation mismatch accepted');
    const current = {...packet, generation: packet.generation + 2, time: packet.time + 3};
    const result = live.draw(current, current.generation, {registered:true, synchronize:true});
    if (result.status !== 'ok') throw Error('Valid live control rejected');
    const name = Object.keys(labels).find(key => labels[key] === i);
    control[name] = {root: result.frame.rootOffset, copied: result.pixels.slice(),
      upper: planUpperBody(current, chart.upper), uploadBytes: result.uploadBytes,
      movement: current.movement, generation: current.generation};
    if (name === 'pause' && live.draw(previous, previous.generation).status !== 'stale') {
      throw Error('Retired live frame accepted');
    }
    previous = current;
  }
  const same = (a, b) => a.every((value, i) => value === b[i]);
  if (!same(control.pause.copied, control.hold.copied) || !same(control.pause.copied, control.resume.copied) ||
      control.hold.uploadBytes !== 0 || !same(control.idle.copied, control.final.copied) ||
      JSON.stringify(control.pause.upper) !== JSON.stringify(control.resume.upper)) {
    throw Error('Pause, resume, or legal neutral stop did not preserve poses');
  }
  for (const cue of Object.values(control)) delete cue.copied;
  adapter.dispose();
  return {results, samples, costs, control, initialization: live.initialization,
    neutral:encode(neutral), renderer, peakTarget, peakVertex, peakStageRoot,
    finalDifferent, protectedChanges, stage, badClip, report, released:adapter.ownership()};
}