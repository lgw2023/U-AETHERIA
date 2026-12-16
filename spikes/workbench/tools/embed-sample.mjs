#!/usr/bin/env node
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const source = path.join(root, 'data', 'sample.json');
const target = path.join(root, 'data', 'sample.js');
const data = JSON.parse(fs.readFileSync(source, 'utf8'));
const body =
  '/* 由 data/sample.json 同步生成；供 file:// 静态打开时作为内置合成样例，勿手工分叉。 */\n' +
  '(function (root) {\n' +
  '  root.W01_SAMPLE_DATA = ' +
  JSON.stringify(data, null, 2).replace(/\n/g, '\n  ') +
  ';\n' +
  '})(typeof globalThis !== "undefined" ? globalThis : this);\n';

fs.writeFileSync(target, body);
console.log(
  '已同步 data/sample.js ← data/sample.json（tasks=' +
    data.tasks.length +
    '，logs=' +
    data.logs.length +
    '，samples=' +
    data.resources.samples.length +
    '）'
);
