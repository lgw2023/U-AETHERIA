async ({rows, controls, box, contacts, scale, movementAnchor, registeredUpper, armScale, side, detailBox, videoRows}) => {
  const base = '/package/legs/';
  const {loadLiveRenderer} = await import(base + 'r05-live.mjs');
  const isLeft = side === 'left';
  const armModule = await import(base + (isLeft ? 'r09-s04-upper.mjs' : 'r07-near-arm.mjs'));
  const {driver, sleeve, tip} = armModule;
  const upper = registeredUpper && (isLeft ? armModule : await import(base + 'r08-s05-upper.mjs'));
  const bind = isLeft ? (upper ? upper.bindS04Upper : armModule.bindS04NearArm) :
    (upper ? chart => upper.bindS05Upper(chart, armScale) : armModule.bindS05NearArm);
  const {planUpperBody} = await import('/upper-motion.mjs');
  const canvas = document.createElement('canvas');
  const live = await loadLiveRenderer(canvas, base, {bind});
  const {adapter, geometry, chart} = live;
  const [width, height] = chart.size;
  const [left, top, right, bottom] = box;
  const arm = geometry.parts.findIndex(part => part.id === sleeve);
  const rest = geometry.parts[arm].geometry;
  const point = rest.vertices.findIndex(([x, y]) => x === tip[0] && y === tip[1]);
  const draw = (packet, amount, options = {}) => live.draw(packet, packet.generation, {
    registered: true, synchronize: true, ...options, values: upper ? upper.upperValues(amount) : {[driver]: amount},
  });
  const amountFor = packet => {
    const plan = planUpperBody(packet, chart.upper);
    return upper ? upper.amplitude(plan) : Math.max(-1, Math.min(1, ((isLeft ? -plan.arms.left : plan.arms.right) / Math.tanh(1))));
  };
  const packedLength = Math.ceil((bottom - top) * (right - left) / 8);
  const neutral = draw(rows[0].packet, 0).pixels.slice();
  const sha256 = async bytes => [...new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))]
    .map(value => value.toString(16).padStart(2, '0')).join('');
  const neutralSha256 = await sha256(neutral);
  const pixelWords = pixels => new Uint32Array(pixels.buffer, pixels.byteOffset, pixels.length / 4);
  const area = ([a, b, c], vertices) => {
    const [[x, y], [u, v], [w, z]] = [vertices[a], vertices[b], vertices[c]];
    return (u - x) * (z - y) - (v - y) * (w - x);
  };
  const restAreas = rest.triangles.map(triangle => area(triangle, rest.vertices));

  const samples = {};
  function detail(name) {
    const image = document.createElement('canvas');
    const [x, y, r, b] = detailBox ?? [418, 872, 665, 1160];
    [image.width, image.height] = [r - x, b - y];
    const ctx = image.getContext('2d');
    ctx.fillStyle = '#dedee4';
    ctx.fillRect(0, 0, image.width, image.height);
    ctx.drawImage(canvas, x, y, image.width, image.height, 0, 0, image.width, image.height);
    samples[name + '-detail'] = image.toDataURL().split(',')[1];
  }
  function display() {
    const views = {};
    for (const [w, h] of [[186, 248], [372, 496]]) {
      for (const [name, color] of [['light', '#f5f5f5'], ['dark', '#222222']]) {
        const image = document.createElement('canvas');
        [image.width, image.height] = [w, h];
        const ctx = image.getContext('2d');
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, w, h);
        ctx.drawImage(canvas, 0, 0, w, h);
        views[w + 'x' + h + '-' + name] = image;
      }
    }
    return views;
  }
  const encode = bytes => {
    let encoded = '';
    for (let i = 0; i < bytes.length; i += 8192) {
      encoded += String.fromCharCode(...bytes.subarray(i, i + 8192));
    }
    return btoa(encoded);
  };
  const measurements = [];
  let stage;
  for (const {packet, track, phase, amount: sweep, sample} of rows) {
    const plannedAmount = amountFor(packet);
    const amount = sweep ?? plannedAmount;
    const rawArm = planUpperBody(packet, chart.upper).arms[side];
    const baseline = draw(packet, 0);
    const basePixels = baseline.pixels.slice();
    const baselineDisplay = sample && display();
    const result = draw(packet, amount);
    const {frame, pixels, poseMs, drawMs, uploadBytes} = result;
    const supportOrder = packet.feet.every(foot => frame.contacts[foot.side] === foot.contact);
    if (!supportOrder || frame.rootOffset.some((v, i) => v !== packet.rootOffset[i]) ||
        JSON.stringify(frame.contacts) !== JSON.stringify(baseline.frame.contacts)) {
      throw Error('Near-arm articulation changed LOCO state');
    }
    const feet = new Map(packet.feet.map(foot => [foot.side, foot]));
    let supportError = 0;
    let supportSamples = 0;
    for (const [i, target] of frame.parts.entries()) {
      if (upper && target.id.startsWith(isLeft ? 'R09-' : 'R08-')) continue;
      if (i !== arm && JSON.stringify(target) !== JSON.stringify(baseline.frame.parts[i])) {
        throw Error('Near-arm controls changed the frozen lower rig or mask');
      }
      const part = geometry.parts[i];
      if (part.mode === 'rigid' && feet.get(part.side).contact === 'support') {
        const {anchor} = feet.get(part.side);
        const [x] = contacts[part.side];
        const [, , dx, , , dy] = target.matrix;
        const worldX = frame.rootOffset[0] + x + dx - movementAnchor[0];
        const worldY = -frame.rootOffset[1] - dy;
        supportError = Math.max(supportError, Math.hypot(worldX - anchor[2] * scale, worldY - anchor[1] * scale));
        supportSamples++;
      }
    }
    const baseWords = pixelWords(basePixels), words = pixelWords(pixels);
    const fixed = new Uint8Array(packedLength), articulated = new Uint8Array(packedLength);
    let protection = 0, changed = 0, index = 0;
    for (let y = 0; y < height; y++) {
      const row = (height - 1 - y) * width;
      for (let x = 0; x < width; x++) {
        const p = row + x;
        const different = baseWords[p] !== words[p];
        if (y < top || y >= bottom || x < left || x >= right) {
          protection += Number(different);
        } else {
          changed += Number(different);
          fixed[index >> 3] |= Number(basePixels[p * 4 + 3] >= 128) << (index & 7);
          articulated[index >> 3] |= Number(pixels[p * 4 + 3] >= 128) << (index & 7);
          index++;
        }
      }
    }
    const vertices = frame.parts[arm].vertices;
    const tipOffset = vertices[point].map((v, i) => v - tip[i]);
    const areas = rest.triangles.map((triangle, i) => area(triangle, vertices) / restAreas[i]);
    const shoulderMoved = rest.vertices.some(([x, y], i) => y <= (armModule.shoulderY ?? 915) &&
      Math.hypot(x - vertices[i][0], y - vertices[i][1]) > 1e-9);

    const displayChanged = {};
    if (sample) {
      if (upper) detail(sample);
      for (const [key, image] of Object.entries(display())) {
        const pixelCount = image.width * image.height;
        const probe = image.getContext('2d').getImageData(0, 0, image.width, image.height).data;
        const fixed = baselineDisplay[key].getContext('2d').getImageData(0, 0, image.width, image.height).data;
        let changed = 0, visible = 0, peak = 0;
        for (let pixel = 0; pixel < pixelCount; pixel++) {
          const i = pixel * 4;
          const delta = Math.max(Math.abs(probe[i] - fixed[i]), Math.abs(probe[i+1] - fixed[i+1]),
            Math.abs(probe[i+2] - fixed[i+2]));
          changed += Number(delta > 0);
          visible += Number(delta >= 8);
          peak = Math.max(peak, delta);
        }
        displayChanged[key] = {changed, peak, pixelsAtLeast8: visible};
        samples[sample + '-' + key] = image.toDataURL().split(',')[1];
      }
    }
    if (track === 'steady' && phase === '1') {
      const local = pixels.slice();
      const world = draw(packet, amount, {registered: false}).pixels;
      const [dx, dy] = packet.rootOffset;
      if (!Number.isInteger(dx) || dx === 0 || dy !== 0) throw Error('Missing integer world-root sample');
      let difference = 0, a128 = 0, maxChannelDelta = 0;
      for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
          const current = (y * width + x) * 4;
          const source = current - dx * 4;
          const exists = x - dx >= 0 && x - dx < width;
          for (let channel = 0; channel < 4; channel++) {
            const value = world[current + channel];
            const expected = exists ? local[source + channel] : 0;
            const delta = Math.abs(value - expected);
            difference += Number(delta > 0);
            maxChannelDelta = Math.max(maxChannelDelta, delta);
            if (channel === 3) a128 += Number((value >= 128) !== (expected >= 128));
          }
        }
      }
      stage = {dx, difference, a128, maxChannelDelta};
    }

    const near = isLeft ? 'left' : 'right';
    const far = isLeft ? 'right' : 'left';
    const phaseProduct = tipOffset[0] * (feet.get(near).local[0] - feet.get(far).local[0]);
    measurements.push({track, phase, amount, rawArm, tipOffset, phaseProduct, supportError, supportSamples,
      maxLocalX: Math.max(...packet.feet.map(foot => Math.abs(foot.local[0]))),
      protection, changed, shoulderMoved, sample, displayChanged,
      minArea: Math.min(...areas), poseMs, baselinePoseMs: baseline.poseMs, drawMs, uploadBytes,
      fixed: encode(fixed), articulated: encode(articulated)});
  }
  const control = {};
  const same = (a, b) => {
    const other = pixelWords(b);
    return pixelWords(a).every((value, i) => value === other[i]);
  };
  let holding, previous;
  for (const [name, packet] of Object.entries(controls)) {
    const current = {...packet, generation: packet.generation + 2};
    const amount = amountFor(current);
    const meshUploads = adapter.report.meshUploads;
    const result = draw(current, amount);
    control[name] = {amount, uploadBytes: result.uploadBytes,
      meshUploads: adapter.report.meshUploads - meshUploads, root: result.frame.rootOffset};
    if (name === 'idle' || name === 'final') control[name].neutral = same(result.pixels, neutral);
    if (name === 'pause') {
      holding = result.pixels.slice();
      control.stale = draw(previous, amount).status;
    }
    if (name === 'resume' || name === 'hold') control[name].samePose = same(result.pixels, holding);
    previous = current;
  }
  const resources = adapter.ownership();
  const costs = {...adapter.report};
  const neutralBytes = pixelWords(neutral);
  const tailBytes = pixelWords(adapter.read());
  const stopChanges = tailBytes.reduce((count, value, i) => count + Number(value !== neutralBytes[i]), 0);
  const video = [];
  for (const motion of videoRows ?? []) {
    const packet = {...motion, generation: motion.generation + 100};
    draw(packet, amountFor(packet), {registered: false});
    video.push(Object.fromEntries(Object.entries(display())
      .map(([key, image]) => [key, image.toDataURL().split(',')[1]])));
  }
  adapter.dispose();
  return {video, rows: measurements, samples, control, stopChanges, stage, neutralSha256, resources, costs,
    armVertexCount: rest.vertices.length, armTriangleCount: rest.triangles.length,
    armPositionUploadBytes: rest.vertices.length * 2 * Float32Array.BYTES_PER_ELEMENT, released: adapter.ownership()};
}
