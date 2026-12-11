import {loadLiveRenderer} from '/package/right/r05-live.mjs';
import {bindS05Upper, amplitude, upperValues} from '/package/right/r08-s05-upper.mjs';
import {planUpperBody} from '/upper-motion.mjs';

const screen = document.querySelector('canvas');
const display = screen.getContext('2d', {willReadFrequently: true});
const walkCanvas = document.createElement('canvas');
const walking = await loadLiveRenderer(walkCanvas, '/package/right/', {bind: bindS05Upper});
let last = null;

function clear() {
  display.clearRect(0, 0, screen.width, screen.height);
  last = null;
}

async function commit(frame) {
  if (last && (last.sequence >= frame.sequence || last.generation > frame.generation)) return null;
  let source, settings;
  if (frame.pixels) {
    source = await createImageBitmap(new Blob([Uint8Array.from(atob(frame.pixels), c => c.charCodeAt(0))],
      {type: "image/png"}));
    settings = [0, 0];
  } else {
    const arm = amplitude(planUpperBody(frame.walk, walking.chart.upper));
    const rendered = walking.draw(frame.walk, frame.generation, {values: upperValues(arm)});
    if (rendered.status !== 'ok') return null;
    source = walkCanvas;
    settings = frame.walkRect;
  }
  display.clearRect(0, 0, screen.width, screen.height);
  display.drawImage(source, ...settings);
  if (frame.pixels) source.close();
  await new Promise(resolve => requestAnimationFrame(resolve));
  const bytes = display.getImageData(0, 0, screen.width, screen.height).data;
  let visible = 0;
  for (let i = 3; i < bytes.length; i += 4) visible += Number(bytes[i] >= 128);
  if (!visible) return null;
  const buffer = await crypto.subtle.digest('SHA-256', bytes);
  const sha = [...new Uint8Array(buffer)].map(x => x.toString(16).padStart(2,'0')).join('');
  last = {generation: frame.generation, sequence: frame.sequence, visible, sha,
          backend: frame.pixels ? 'registered-triangle-raster' : 'R09-full-body-WebGL2'};
  return last;
}

window.r14Surface = {
  clear, commit,
  read: () => last,
  png: () => screen.toDataURL('image/png').split(',')[1],
  dispose: () => { clear(); walking.adapter.dispose(); return walking.adapter.ownership(); },
};

document.documentElement.dataset.turnReady = 'true';
