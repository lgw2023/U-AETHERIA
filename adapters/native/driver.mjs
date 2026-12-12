import { Candidate, calibrate, now, delay } from './candidate.mjs';

const port = window.webkit?.messageHandlers?.candidate;
const log = (kind, data = {}) => {
  const event = { kind, at: now(), data };
  if (port) return port.postMessage(event);
  return window.receive(event);
};
const stage = document.querySelector('canvas');
const pet = new Candidate(stage, log);
const assert = (v, msg) => {
  if (!v) throw Error(msg);
};
const tick = async (...commands) => {
  for (const c of commands) pet.command(c);
  return pet.step(now());
};
const checkFrame = async (label) => {
  await pet.drain();
  // Give WebKit a compositing opportunity, then observe the window separately.
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  await delay(120);
  await log('sample', { label, png: stage.toDataURL(), sequence: pet.ack?.[1] });
};
async function pairs() {
  const studio = pet.studio;
  for (const i of await (await fetch('/pairs')).json()) {
    const frame = await (await fetch('/pairs/' + i)).json();
    const parts = [];
    const draw = studio.draw(frame, 0, studio.sequence + 1, false, (id, g) => {
      const { rect } = frame.layers.find((l) => l.id === id);
      parts.push(g.read(true, 0, rect));
    });
    assert(draw, 'pair draw');
    parts.push(studio.read());
    const response = await fetch('/pixels/' + i, { method: 'POST', body: new Blob(parts) });
    assert(response.ok, 'failed pair transfer ' + i);
    await log('pair', { i, yaw: frame.yaw, layers: parts.length - 1 });
  }
}

async function until(mode, timeout = 4500) {
  const end = now() + timeout;
  while (now() < end) {
    await delay(26);
    const p = await tick();
    if (p?.mode === mode) return p;
  }
  throw Error('timeout ' + mode);
}
async function exercise() {
  for (const w of [186, 372, 564]) {
    if (stage.width !== w) await pet.resize(w);
    await log('size', { width: w });
    await tick({ yaw: 67.5 });
    for (const tone of ['clear', 'light', 'dark']) {
      await log('tone', { tone });
      await checkFrame(tone + w);
    }
    await log('move', {});
  }
  await log('tone', { tone: 'clear' });
  await pet.resize(372);
  await log('size', { width: 186 });
  await tick({ yaw: 45 });
  await checkFrame('twoX');
  await pet.resize(186);
  await tick('play');
  await until('Walking');
  const held = await tick('pause');
  const hash = stage.toDataURL(),
    old = pet.lastRow;
  await delay(200);
  const stable = await tick();
  assert(stable.paused && stage.toDataURL() === hash, 'pause drift');
  await tick('hide');
  const blank = !pet.display.getImageData(0, 0, stage.width, stage.height).data.some(Boolean);
  assert(blank && !pet.present(held, old), 'old hidden frame');
  await log('cycle', { action: 'hide' });
  await tick('show');
  assert(stage.toDataURL() === hash && !pet.present(held, old), 'old frame on show');
  await log('held', { blank, held: held.generation, restored: pet.ack[0], staleRejected: true });
  await tick('resume');
  await until('Walking');
  await tick('stop');
  await until('Idle');
  await log('stop', { mode: pet.last.mode, root: pet.last.root });
  await tick('play');
  await until('Walking');
  await tick('front');
  await until('Braking');
  await until('Turn');
  await checkFrame('turnA');
  await tick();
  await checkFrame('turnB');
  await tick();
  await checkFrame('turnC');
  await until('Idle');
  await tick('play');
  await until('Walking');
  await checkFrame('walkA');
  await tick();
  await checkFrame('walkB');
  for (const action of ['cover', 'mini', 'appHide']) {
    await tick('hide');
    await log('cycle', { action });
    const p = await tick('show');
    assert(p && !p.paused, 'resume ' + action);
    await checkFrame(action);
  }
  const late = pet.step(now());
  pet.command('hide');
  assert((await late) === null, 'stale response accepted');
  await tick();
  await tick('show');
  await log('late', { rejected: true });
}

// A single lease supplies both cameras, both feet, and both renderers.
async function run(options) {
  const { mode, duration, hz, actions = [] } = options;
  let start = now(),
    due = start,
    nextSync = start + 30000,
    cycle = 0,
    wait = '',
    lastMode,
    entry = 0,
    draws = 0;
  const period = 1000 / hz;
  await log('begin', { start, wall: Date.now(), hz, mode, duration, width: stage.width });
  while (now() - start < duration && !pet.dead && !pet.quit) {
    if (now() < due - 0.5) await delay(due - now() - 0.5);
    if (now() >= nextSync) {
      pet.sync = await calibrate();
      await log('sync', pet.sync);
      nextSync = now() + 30000;
    }
    const t = now(),
      dt = t - start;
    const p = pet.last;
    if (actions.length && dt >= actions[0][0]) {
      pet.command(actions.shift()[1]);
    } else if (pet.hidden || pet.held) {
      if (!pet.commands.length) {
        pet.poll();
        await delay(25);
        due = now();
        continue;
      }
    } else if (mode === 'sweep') {
      pet.command({ yaw: 90 * (1 - Math.abs(((dt / 1360) % 2) - 1)) });
    } else if (mode === 'live') {
      if (!pet.commands.length && ['Idle', 'Scrub'].includes(p?.mode) && !p.events.length && !wait) {
        pet.poll();
        await delay(60);
        due = now();
        continue;
      }
      wait = pet.commands.length ? 'ack' : '';
    } else if (!wait) {
      if (!p || p.mode === 'Scrub' || (p.mode === 'Idle' && p.facing === 'front')) {
        pet.lead = ++cycle % 2 ? 'L' : 'R';
        pet.command('play');
        wait = 'Walking';
      } else if (p.mode === 'Walking' && dt - entry >= 850) {
        pet.command(cycle % 5 ? 'front' : 'stop');
        wait = cycle % 5 ? 'front' : 'Idle';
      } else if (p.mode === 'Idle' && p.facing === 'right' && dt - entry >= 500) {
        pet.command('front');
        wait = 'front';
      }
    }
    const frame = await pet.step(t);
    if (frame) {
      draws++;
      if (frame.mode !== lastMode) {
        lastMode = frame.mode;
        entry = dt;
      }
      if (wait === lastMode || (wait === 'front' && lastMode === 'Idle' && frame.facing === 'front'))
        wait = '';
    }
    due += period;
    if (now() - due > period) due = now();
  }
  await log('end', { draws, start, elapsed: now() - start, wall: Date.now() });
}

async function main() {
  const options = await log('options', { userAgent: navigator.userAgent, scale: devicePixelRatio });
  const { mode, width, warm } = options;
  await pet.boot(width, warm);
  await log('sync', pet.sync);
  await log('ready', { session: pet.session, width });
  if (mode === 'pairs') await pairs();
  else if (mode === 'control') await exercise();
  else if (mode === 'probe' || mode === 'recovered' || mode === 'fault') {
    await tick({ yaw: mode === 'recovered' ? 0 : 45 });
    await checkFrame(mode);
    if (mode === 'fault') {
      const ext = pet.studio.gl.getExtension('WEBGL_lose_context');
      assert(ext, 'context loss injection unavailable');
      ext.loseContext();
      return;
    }
  } else {
    if (mode === 'live') {
      await tick({ yaw: 0 });
      window.control = (c) => {
        if (c === 'quit') {
          options.duration = 0;
          pet.quit = true;
          return;
        }
        pet.command(c);
      };
    }
    await run(options);
  }
  await log('release', await pet.retire());
  await log('done');
}
main().catch((e) => log('failure', { reason: String(e), stack: e.stack }));
