import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const runFiles = [
  'samples/runs/run-1.json',
  'samples/runs/run-2.json',
  'samples/runs/run-3.json'
];

const runs = runFiles.map((rel) => ({
  file: rel,
  dataset: JSON.parse(fs.readFileSync(path.join(root, rel), 'utf8'))
}));

const output = [
  '/*',
  ' * W03 内置合成运行组（由 tools/embed-runs.mjs 从 samples/runs/run-*.json 生成）。',
  ' * 全部任务、测试、日志与资源数值均为合成数据；仅用于离线对比体验。',
  ' */',
  'window.W03_COMPARE_RUNS = ' + JSON.stringify(runs, null, 2) + ';',
  ''
].join('\n');

fs.writeFileSync(path.join(root, 'data/compare-runs.js'), output);
console.log('data/compare-runs.js 已由 samples/runs/run-*.json 生成。');
