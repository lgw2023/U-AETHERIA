import {planUpperBody} from '/upper-motion.mjs';
import {loadLiveRenderer} from '/package/left/r05-live.mjs';
import * as left from '/package/left/r09-s04-upper.mjs';
import * as right from '/package/right/r08-s05-upper.mjs';

const byId = id => document.getElementById(id);
const [play, pause, stop, direction, status, root, support] =
  ['play', 'pause', 'stop', 'direction', 'status-motion', 'root', 'support'].map(byId);
const displays = [...document.querySelectorAll('.r05-stage canvas')].map(canvas => canvas.getContext('2d'));
const states = {Idle: '中性', Paused: '已暂停', Starting: '起步', Walking: '行走', Braking: '刹停'};
const sideNames = {left: '左足', right: '右足'};
const modules = {left, right};
const bind = {left: left.bindS04Upper, right: right.bindS05Upper};
const abort = new AbortController();
const views = {};
const queue = [];
let committed, wake, raf, error, released, visibilityAction;

function request(action) {
  queue.push(action);
  wake?.();
}

function snapshot() {
  return {packet: committed, error, released, visibility: document.visibilityState,
    views: Object.fromEntries(Object.entries(views).map(([side, {live}]) => [side, {
      ...live.adapter.report, resources: live.adapter.ownership(), initialization: live.initialization,
    }]))};
}

function present(packet) {
  if (committed && (packet.generation < committed.generation || packet.sequence <= committed.sequence ||
      packet.time < committed.time)) return 'stale';
  if (document.hidden || packet.hidden) return 'hidden';
  const {facing, generation} = packet;
  const {canvas, live} = views[facing];
  const upper = modules[facing];
  const amount = upper.amplitude(planUpperBody(packet, live.chart.upper));
  const previous = live.adapter.report.presents;
  const result = live.draw(packet, generation, {values: upper.upperValues(amount)});
  if (result.status !== 'ok') return result.status;

  const drew = live.adapter.report.presents !== previous;
  if (drew || committed?.facing !== facing) {
    for (const ctx of displays) {
      const {width, height} = ctx.canvas;
      ctx.clearRect(0, 0, width, height);
      ctx.drawImage(canvas, 0, 0, width, height);
    }
  }
  committed = packet;
  const state = packet.movement[2];
  status.value = states[state] + (packet.pending ? '，停稳后换向' : '');
  status.dataset.state = state;
  status.dataset.generation = generation;
  status.dataset.facing = facing;
  root.textContent = packet.rootOffset[0].toFixed(2) + ' px';
  support.textContent = packet.feet.filter(foot => foot.contact === 'support').map(foot => sideNames[foot.side]).join('＋');
  direction.value = packet.pending ?? facing;
  direction.disabled = false;
  play.disabled = state !== 'Idle' || Boolean(packet.pending);
  pause.disabled = state === 'Idle' || Boolean(packet.pending);
  pause.textContent = state === 'Paused' ? '继续' : '暂停';
  stop.disabled = state === 'Idle' && !packet.pending && !packet.restart;
  window.dispatchEvent(new CustomEvent('studio-motion-frame', {detail: {
    packet, amount, drew, poseTime: result.frame.time, poseGeneration: result.frame.generation, poseMs: result.poseMs, maskMs: result.maskMs, patchMs: result.maskAndPatchMs,
    submitMs: result.drawMs, uploadBytes: result.uploadBytes,
  }}));
  return 'ok';
}

async function run() {
  for (const side of ['left', 'right']) {
    const canvas = document.createElement('canvas');
    const live = await loadLiveRenderer(canvas, '/package/' + side + '/', {bind: bind[side]});
    views[side] = {canvas, live};
  }
  if (document.hidden) visibilityAction = 'hide';
  while (!abort.signal.aborted) {
    const action = visibilityAction ?? (!document.hidden && queue.shift()) ?? null;
    visibilityAction = undefined;
    const url = (action ? '/motion/' + action : '/motion') +
      (committed ? '?presented=' + committed.sequence : '');
    const response = await fetch(url, {method: action ? 'POST' : 'GET', signal: abort.signal});
    if (!response.ok) throw Error('本机 LOCO 状态服务不可用');
    const packet = await response.json();
    const result = present(packet);
    if (result !== 'ok' && result !== 'hidden') throw Error('LOCO 中的动作数据无法绘制');
    if (visibilityAction || (!document.hidden && queue.length)) continue;
    await new Promise(resolve => {
      wake = resolve;
      if (!document.hidden && (packet.pending || packet.restart || !['Paused', 'Idle'].includes(packet.movement[2]))) {
        raf = requestAnimationFrame(resolve);
      }
    });
    cancelAnimationFrame(raf);
    wake = null;
  }
}

function dispose() {
  abort.abort();
  cancelAnimationFrame(raf);
  wake?.();
  for (const {live} of Object.values(views)) live.adapter.dispose();
  released = Object.fromEntries(Object.entries(views).map(([side, {live}]) => [side, live.adapter.ownership()]));
  return snapshot();
}

play.onclick = () => request('play');
pause.onclick = () => request(committed.movement[2] === 'Paused' ? 'resume' : 'pause');
stop.onclick = () => request('stop');
direction.onchange = () => request('face-' + direction.value);
document.addEventListener('visibilitychange', () => {
  visibilityAction = document.hidden ? 'hide' : 'show';
  wake?.();
}, {signal: abort.signal});
window.addEventListener('pagehide', dispose, {once: true});
window.avatarStudio = {snapshot, dispose, request, present};
run().catch(cause => {
  if (abort.signal.aborted) return;
  error = cause.message;
  status.value = error;
  play.disabled = pause.disabled = stop.disabled = direction.disabled = true;
  dispose();
});
