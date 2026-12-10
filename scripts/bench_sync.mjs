import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [originalDir, packageDir] = process.argv.slice(2);
const input = name => JSON.parse(readFileSync(resolve(packageDir, name), 'utf8'));
const recipe = input('recipe.json'), geometry = input('geometry.json'), report = input('report.json');
globalThis.document = new EventTarget();
document.hidden = false;
let time = 0, callback;
const clock = {now:() => time};
globalThis.requestAnimationFrame = next => { callback = next; return 1; };
globalThis.cancelAnimationFrame = () => { callback = undefined; };

async function runFactory(dir) {
  const {PoseEvaluator, Timeline, reviewTracks} = await import(pathToFileURL(resolve(dir, 'pose-runtime.mjs')));
  const {RealtimePlayer} = await import(pathToFileURL(resolve(dir, 'realtime-player.mjs')));
  const evaluator = new PoseEvaluator(recipe, geometry);
  const timeline = new Timeline(evaluator, reviewTracks(recipe, report));
  let checksum;
  const renderer = {canvas: new EventTarget(), draw: pose => { checksum += pose.parts[0].matrix[4]; }};
  const player = new RealtimePlayer(renderer, t => timeline.sample(t % 2.6), clock);
  return () => {
    time = 0;
    checksum = 0;
    const begin = process.hrtime.bigint();
    player.start();
    for (let i = 1; i < 30000; i++) {
      time = i * 1000 / 60;
      callback(time);
    }
    player.stop();
    return {ms: Number(process.hrtime.bigint() - begin) * 1e-6, checksum};
  };
}

const before = await runFactory(originalDir);
const after = await runFactory('web');
for (let i = 0; i < 5; i++) { before(); after(); }
const runs = [];
for (let i = 0; i < 12; i++) {
  let r02, r03;
  if (i % 2) { r03 = after(); r02 = before(); }
  else { r02 = before(); r03 = after(); }
  assert.equal(r02.checksum, r03.checksum);
  runs.push({r02ms:r02.ms, r03ms:r03.ms, r03OverR02:r03.ms / r02.ms});
}
const median = key => runs.map(row => row[key]).sort((a,b) => a-b).slice(5,7).reduce((a,b) => (a+b)/2);
console.log(JSON.stringify({framesPerRun:30000, browserSubmission:false, version:process.version,
  medians:{r02ms:median('r02ms'), r03ms:median('r03ms'), r03OverR02:median('r03OverR02')}, runs}, null, 2));
