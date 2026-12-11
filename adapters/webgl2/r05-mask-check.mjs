import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {MaskEvaluator} from '../../web/mask-recipe.mjs';

const bundle = JSON.parse(readFileSync(process.argv[2]));
const cases = JSON.parse(readFileSync(process.argv[3]));
const sources = new Map(Object.entries(bundle.alpha).map(([id, data]) => [id, Buffer.from(data, 'base64')]));
const evaluator = new MaskEvaluator(bundle.recipe, sources);
const counts = {masks: 0, alphaValues: 0, g03: 0};
const failures = [];
for (const row of cases) {
  const masks = evaluator.evaluate(row.motion);
  for (const [id, expected] of Object.entries(row.expected)) {
    const {box, bytes, opacity} = masks.get(id);
    const hash = createHash('sha256').update(bytes).digest('hex');
    if (expected.sha256 !== hash || box.some((value, i) => value !== expected.box[i]) ||
        Math.abs(opacity - (expected.opacity ?? 1)) > 1e-12) {
      failures.push({mode: row.mode, phase: row.phase, id, box, hash, expected});
    }
    if (expected.opacity === undefined) {
      counts.masks++;
      counts.alphaValues += bytes.length;
    } else counts.g03++;
  }
}
console.log(JSON.stringify({cases: cases.length, ...counts, failures}));
process.exitCode = Number(failures.length > 0);
