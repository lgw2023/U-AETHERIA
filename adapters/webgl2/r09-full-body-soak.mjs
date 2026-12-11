() => {
  const began = performance.now();
  const metrics = Object.fromEntries(['gapMs', 'poseMs', 'maskMs', 'patchMs', 'submitMs', 'frameWorkMs']
    .map(key => [key, new Map()]));
  const record = (name, value) => {
    const bucket = Math.ceil(value * 10) / 10;
    const counts = metrics[name];
    counts.set(bucket, 1 + (counts.get(bucket) ?? 0));
  };
  const events = [];
  const counts = {frames: 0, draws: 0, switches: 0, left: 0, right: 0, stale: 0};
  const counters = () => Object.values(avatarStudio.snapshot().views).map(view =>
    [view.draws, view.presents, view.meshUploadBytes ?? 0, view.clipUploadBytes ?? 0, view.layerTextureUploadBytes]);
  let last, lastDrew, error, stage, until = began, parked, hidden = false;
  let nextPause = began + 20000, nextHide = began + 30000, nextStop = began + 45000;
  const running = packet => ['Starting', 'Walking', 'Braking'].includes(packet?.movement[2]);
  const recordEvent = (name, packet) => events.push({name, ms: performance.now() - began, packet});
  function frame({detail}) {
    try {
      const {packet, drew, poseMs, maskMs, patchMs, submitMs, poseTime, poseGeneration} = detail;
      if (poseTime !== packet.time || poseGeneration !== packet.generation) throw Error('Pose clock diverged');
      if (last && packet.facing !== last.facing) {
        if (last.movement[2] !== 'Idle' || packet.movement[2] !== 'Idle' ||
            Math.abs(last.rootOffset[0] - packet.rootOffset[0]) > 1e-9) throw Error('Early direction change');
        counts.switches++;
      }
      counts.frames++;
      if (drew) {
        counts[packet.facing]++;
        counts.draws++;
        const now = performance.now();
        if (lastDrew && last?.generation === packet.generation && running(last) && running(packet)) {
          record('gapMs', now - lastDrew);
        }
        lastDrew = now;
        record('poseMs', poseMs);
        record('maskMs', maskMs);
        record('patchMs', patchMs);
        record('submitMs', submitMs);
        record('frameWorkMs', poseMs + patchMs + submitMs);
      }
      last = packet;
    } catch (cause) { error = cause.message; }
  }
  window.addEventListener('studio-motion-frame', frame);

  // Headless Chromium leaves all tabs visible. Exercise the same page listener
  // with deterministic visibility events while the real WebGL2 path is active.
  const setHidden = value => {
    hidden = value;
    if (hidden) {
      Object.defineProperties(document, {
        hidden: {value: true, configurable: true},
        visibilityState: {value: 'hidden', configurable: true},
      });
    } else {
      delete document.hidden;
      delete document.visibilityState;
    }
    document.dispatchEvent(new Event('visibilitychange'));
  };
  const unchanged = () => JSON.stringify(parked) === JSON.stringify(counters());
  function tick() {
    const snapshot = avatarStudio.snapshot();
    const packet = snapshot.packet;
    const now = performance.now();
    try {
      if (snapshot.error || error) throw Error(snapshot.error ?? error);
      if (stage === 'hidden') {
        if (now < until) return;
        if (!unchanged()) throw Error('Hidden interval uploaded or submitted');
        setHidden(false);
        recordEvent('show', packet);
        stage = null;
        return;
      }
      if (stage === 'waiting-pause') {
        if (packet.movement[2] !== 'Paused') return;
        parked = counters();
        recordEvent('paused', packet);
        stage = 'paused';
        until = now + 550;
        return;
      }
      if (stage === 'paused') {
        if (now < until) return;
        if (!unchanged()) throw Error('Paused interval uploaded or submitted');
        avatarStudio.request('resume');
        recordEvent('resume', packet);
        stage = null;
        return;
      }
      if (stage === 'waiting-stop') {
        if (packet.movement[2] !== 'Idle') return;
        recordEvent('stopped', packet);
        stage = 'stopped';
        until = now + 450;
        return;
      }
      if (stage === 'stopped' && now < until) return;
      if (packet.pending || packet.restart) return;
      if (packet.movement[2] === 'Idle') {
        avatarStudio.request('play');
        recordEvent('play', packet);
        stage = null;
      } else if (packet.movement[2] === 'Walking') {
        if (now >= nextHide) {
          parked = counters();
          setHidden(true);
          recordEvent('hide', packet);
          stage = 'hidden';
          until = now + 750;
          nextHide = now + 30000;
        } else if (now >= nextPause) {
          avatarStudio.request('pause');
          stage = 'waiting-pause';
          nextPause = now + 20000;
        } else if (now >= nextStop) {
          avatarStudio.request('stop');
          stage = 'waiting-stop';
          nextStop = now + 45000;
        } else {
          const side = packet.facing;
          const x = packet.rootOffset[0];
          if ((side === 'left' && x <= -29) || (side === 'right' && x >= 29)) {
            avatarStudio.request(side === 'left' ? 'face-right' : 'face-left');
            recordEvent('reverse', packet);
            if (avatarStudio.present({...packet, sequence: packet.sequence - 1}) !== 'stale') {
              throw Error('Retired result was accepted');
            }
            counts.stale++;
          }
        }
      }
    } catch (cause) { error = cause.message; }
  }
  const timer = setInterval(tick, 60);
  const collect = () => ({
    elapsedMs: performance.now() - began, counts, error, events,
    histogramMs: Object.fromEntries(Object.entries(metrics).map(([key, buckets]) =>
      [key, [...buckets.entries()].sort(([a], [b]) => a - b)])),
    state: avatarStudio.snapshot(), heapBytes: performance.memory?.usedJSHeapSize,
  });
  window.readLongRunning = collect;
  window.endLongRunning = () => {
    clearInterval(timer);
    window.removeEventListener('studio-motion-frame', frame);
    const result = collect();
    if (hidden) setHidden(false);
    return {...result, released: avatarStudio.dispose().released};
  };
}
