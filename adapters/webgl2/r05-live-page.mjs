import {loadLiveRenderer} from '/package/legs/r05-live.mjs';
import {bindChart} from '/package/legs/row-rig.mjs';

const byId = id => document.getElementById(id);
const [play, pause, stop, speed, status, root, support] =
  ['play', 'pause', 'stop', 'speed', 'status-motion', 'root', 'support'].map(byId);
const views = [...document.querySelectorAll('.r05-stage canvas')].map(canvas => ({
  canvas, context: canvas.getContext('2d'),
}));
const source = document.createElement('canvas');
const abort = new AbortController();
let live, upper, planUpperBody, parked = false, wake;
const queue = [];
let shown = 0;
const label = {Idle: '中性', Paused: '已暂停', Starting: '起步', Walking: '行走', Braking: '刹停'};
const sideLabel = {left: '左足', right: '右足'};

function command(action) {
  queue.push(action);
  wake?.();
}

function present(packet) {
  const values = upper ? upper.upperValues(upper.amplitude(planUpperBody(packet, live.chart.upper))) : {};
  const result = live.draw(packet, packet.generation, {values});
  if (result.status !== 'ok') throw Error('LOCO 状态无法用于当前画布');
  if (shown !== live.adapter.report.presents) {
    for (const {canvas, context} of views) {
      context.clearRect(0, 0, canvas.width, canvas.height);
      context.drawImage(source, 0, 0, canvas.width, canvas.height);
    }
    shown = live.adapter.report.presents;
  }
  const state = packet.movement[2];
  parked = state === 'Paused' || state === 'Idle';
  status.value = label[state] ?? state;
  status.dataset.state = state;
  status.dataset.generation = packet.generation;
  root.textContent = packet.rootOffset[0].toFixed(2) + ' px';
  support.textContent = packet.feet.filter(foot => foot.contact === 'support').map(foot => sideLabel[foot.side]).join('＋');
  play.disabled = state !== 'Idle';
  pause.disabled = state === 'Idle';
  pause.textContent = state === 'Paused' ? '继续' : '暂停';
  stop.disabled = state === 'Idle';
  speed.disabled = (live.chart.tiers?.length ?? 2) < 2;
}

async function run() {
  live = await loadLiveRenderer(source, '/package/legs/', {async bind(chart) {
    if (!chart.s05UpperRegistration) return bindChart(chart);
    [upper, {planUpperBody}] = await Promise.all([
      import('/package/legs/r08-s05-upper.mjs'), import('/upper-motion.mjs'),
    ]);
    document.querySelector('.live-heading span').textContent = 'Avatar Studio R08';
    return upper.bindS05Upper(chart);
  }});
  if (live.chart.profile) {
    document.querySelector('.live-heading h1').textContent = '栖光 ' + live.chart.profile;
    document.title = document.querySelector('.live-heading h1').textContent;
  }
  if (live.chart.tiers?.length === 1) {
    speed.replaceChildren(new Option('实用速度', live.chart.tiers[0]));
  }
  while (!abort.signal.aborted) {
    const action = queue.shift();
    const response = await fetch(action ? '/motion/' + action : '/motion', {
      method: action ? 'POST' : 'GET', signal: abort.signal,
    });
    if (!response.ok) throw Error('本机 LOCO 状态服务不可用');
    present(await response.json());
    if (queue.length) continue;
    await new Promise(resolve => {
      wake = resolve;
      if (!parked) requestAnimationFrame(resolve);
    });
    wake = null;
  }
}
play.onclick = () => command('play');
pause.onclick = () => command(status.dataset.state === 'Paused' ? 'resume' : 'pause');
stop.onclick = () => command('stop');
speed.onchange = () => command(speed.value);
window.addEventListener('pagehide', () => {
  abort.abort();
  wake?.();
  live?.adapter.dispose();
});
run().catch(error => {
  if (abort.signal.aborted) return;
  status.value = error.message;
  live?.adapter.dispose();
  play.disabled = pause.disabled = stop.disabled = speed.disabled = true;
});
