import {PoseEvaluator, Timeline, reviewTracks} from './pose-runtime.mjs';
import {RealtimePlayer} from './realtime-player.mjs';
import {WebGLPoseRenderer} from './webgl-adapter.mjs';

const model = document.getElementById('model');
const result = document.getElementById('result');
const preview = document.getElementById('preview');
const play = document.getElementById('play');
const stop = document.getElementById('stop');
let session;
let loading;

async function getJSON(url, signal) {
  const response = await fetch(url, {signal});
  if (!response.ok) throw Error('读取失败');
  return response.json();
}

function release() {
  loading?.abort();
  session?.player.dispose();
  session?.renderer.dispose();
  session = undefined;
  play.disabled = stop.disabled = true;
  preview.replaceChildren();
}

async function select() {
  release();
  const controller = new AbortController();
  loading = controller;
  const {signal} = controller;
  const base = '/package/' + encodeURIComponent(model.value) + '/';
  result.textContent = '载入模型…';
  let renderer;
  try {
    const [recipe, geometry, manifest, report] = await Promise.all(
      ['recipe.json', 'geometry.json', 'manifest.json', 'report.json']
        .map(name => getJSON(base + name, signal)));
    signal.throwIfAborted();
    const canvas = document.createElement('canvas');
    renderer = new WebGLPoseRenderer(canvas);
    await renderer.load(recipe.canvas.size, geometry.parts, part =>
      ({key: manifest.files[part.texture].sha256, url: base + part.texture}), signal);
    signal.throwIfAborted();
    const evaluator = new PoseEvaluator(recipe, geometry);
    const timeline = new Timeline(evaluator, reviewTracks(recipe, report));
    const player = new RealtimePlayer(renderer, time => timeline.sample(time % 2.6));
    player.onError = error => { result.textContent = error.message; };
    player.onTimeout = player.onError;
    session = {player, renderer, evaluator, timeline};
    preview.replaceChildren(canvas);
    renderer.draw(timeline.sample(0));
    play.disabled = stop.disabled = false;
    result.textContent = recipe.canvas.size.join(' × ') + ' px';
  } catch (error) {
    renderer?.dispose();
    if (!signal.aborted) result.textContent = error.message;
  }
}

model.addEventListener('change', select);
play.addEventListener('click', () => session?.player.start());
stop.addEventListener('click', () => {
  if (!session) return;
  session.player.stop();
  session.renderer.draw(session.timeline.sample(0), {forcePresent: true});
});
window.addEventListener('pagehide', release);

try {
  const catalog = await getJSON('/catalog');
  for (const [id, label] of Object.entries(catalog)) model.add(new Option(label, id));
  await select();
} catch (error) {
  result.textContent = error.message;
}
