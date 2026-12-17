import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

function read(rel) {
  return fs.readFileSync(path.join(ROOT, rel), 'utf8');
}

function loadRuntime() {
  const context = vm.createContext({ TextEncoder, console });
  vm.runInContext(read('data/sample.js'), context, { filename: 'data/sample.js' });
  vm.runInContext(read('assets/workbench-core.js'), context, { filename: 'assets/workbench-core.js' });
  const runsContext = vm.createContext({ console });
  runsContext.window = {};
  vm.runInContext(read('data/compare-runs.js'), runsContext, { filename: 'data/compare-runs.js' });
  return {
    core: context.WorkbenchCore,
    embeddedSample: context.W01_SAMPLE_DATA,
    embeddedRuns: runsContext.window.W03_COMPARE_RUNS
  };
}

const { core, embeddedSample, embeddedRuns } = loadRuntime();
const sampleJson = JSON.parse(read('data/sample.json'));
const redactedSample = JSON.parse(read('samples/redacted-receipt-sample.json'));
const diagnosisScenario = JSON.parse(read('samples/diagnosis-scenario.json'));
const timeEdgesFixture = JSON.parse(read('tests/fixtures/time-edges.json'));
const injectionFixture = JSON.parse(read('tests/fixtures/injection.json'));
const compareRunFiles = [1, 2, 3].map((n) => JSON.parse(read(`samples/runs/run-${n}.json`)));
const compareEdgeA = JSON.parse(read('tests/fixtures/compare-edge-a.json'));
const compareEdgeB = JSON.parse(read('tests/fixtures/compare-edge-b.json'));
const compareEdgeC = JSON.parse(read('tests/fixtures/compare-edge-c.json'));

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

function validDataset() {
  const result = core.validateDataset(clone(sampleJson));
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  return result.dataset;
}

function errorMessages(result) {
  assert.equal(result.ok, false);
  return result.errors.map((item) => `${item.path}:${item.message}`).join('\n');
}

test('样例：内置 JS 样例与 sample.json 完全一致', () => {
  assert.deepEqual(plain(embeddedSample), sampleJson);
  assert.equal(sampleJson.schemaVersion, '1.0');
  assert.equal(sampleJson.meta.source, 'synthetic');
});

test('样例：校验通过并正确归一化 E/M/P/B 到 A 线', () => {
  const result = core.validateDataset(clone(sampleJson));
  assert.equal(result.ok, true);
  const dataset = result.dataset;
  assert.equal(dataset.tasks.length, 9);
  assert.equal(dataset.logs.length, 19);
  assert.equal(dataset.resources.samples.length, 12);

  const byId = Object.fromEntries(dataset.tasks.map((task) => [task.id, task]));
  assert.equal(byId['A-E-01'].line, 'A');
  assert.equal(byId['A-E-01'].sourceLine, 'E');
  assert.equal(byId['A-M-02'].line, 'A');
  assert.equal(byId['A-M-02'].sourceLine, 'M');
  assert.equal(byId['A-P-03'].line, 'A');
  assert.equal(byId['A-P-03'].sourceLine, 'P');
  assert.equal(byId['A-B-05'].line, 'A');
  assert.equal(byId['A-B-05'].sourceLine, 'B');
  assert.equal(byId['A-04'].line, 'A');
  assert.equal(byId['A-04'].sourceLine, 'A');
  assert.equal(byId['R-06'].line, 'R');
  assert.equal(byId['H-08'].line, 'H');
  assert.equal(byId['iOS-09'].line, 'iOS');

  const stats = core.summarizeDataset(dataset);
  assert.deepEqual(plain(stats.tasksByLine), { A: 5, R: 2, H: 1, iOS: 1 });
  assert.deepEqual(plain(stats.tasksByStatus), { queued: 2, running: 2, passed: 2, failed: 2, blocked: 1 });
  assert.equal(stats.testsTotal, 15);
  assert.deepEqual(plain(stats.testsByStatus), { passed: 10, failed: 2, running: 2, skipped: 1 });
  assert.equal(stats.passRate, 83);
  assert.equal(stats.logsTotal, 19);
});

test('样例：脱敏回执样例与注入测试样例均可通过结构校验', () => {
  const redacted = core.validateDataset(clone(redactedSample));
  assert.equal(redacted.ok, true, JSON.stringify(redacted.errors));
  assert.equal(redacted.dataset.meta.source, 'redacted-local');
  assert.equal(redacted.dataset.tasks.length, 3);
  assert.equal(redacted.dataset.tasks[0].line, 'A');
  assert.equal(redacted.dataset.tasks[0].sourceLine, 'E');

  const injected = core.validateDataset(clone(injectionFixture));
  assert.equal(injected.ok, true, JSON.stringify(injected.errors));
  assert.match(injected.dataset.tasks[0].title, /<img src=x onerror=/);
  assert.match(injected.dataset.logs[0].message, /<script>/);
  assert.equal(injected.dataset.tasks[0].line, 'A');
});

test('空数据集可校验，统计与资源摘要返回空态', () => {
  const emptyRaw = {
    schemaVersion: '1.0',
    meta: clone(sampleJson.meta),
    tasks: [],
    logs: [],
    resources: { samples: [] }
  };
  const result = core.validateDataset(emptyRaw);
  assert.equal(result.ok, true);
  const stats = core.summarizeDataset(result.dataset);
  assert.equal(stats.tasksTotal, 0);
  assert.equal(stats.testsTotal, 0);
  assert.equal(stats.passRate, null);
  assert.equal(core.summarizeResources(result.dataset.resources.samples), null);
});

test('校验：拒绝错误版本、未知字段与原型污染形态字段', () => {
  const wrongVersion = clone(sampleJson);
  wrongVersion.schemaVersion = '2.0';
  const result = core.validateDataset(wrongVersion);
  const messages = errorMessages(result);
  assert.match(messages, /\$\.schemaVersion/);
  assert.match(messages, /仅支持 "1\.0"/);

  const extraField = clone(sampleJson);
  extraField.meta.extra = 'not-allowed';
  const extraResult = core.validateDataset(extraField);
  assert.match(errorMessages(extraResult), /未定义字段/);

  const polluted = JSON.parse(
    JSON.stringify(sampleJson).replace(/^\{/, '{"__proto__":{"polluted":true},')
  );
  const pollutedResult = core.validateDataset(polluted);
  assert.match(errorMessages(pollutedResult), /未定义字段/);
  assert.equal({}.polluted, undefined);
});

test('校验：拒绝重复 ID、越界线别/状态、超长文本与数组上限', () => {
  const duplicate = clone(sampleJson);
  duplicate.tasks[1].id = duplicate.tasks[0].id;
  assert.match(errorMessages(core.validateDataset(duplicate)), /任务 ID 重复/);

  const badLine = clone(sampleJson);
  badLine.tasks[0].line = 'Z';
  assert.match(errorMessages(core.validateDataset(badLine)), /不支持的线别|线别必须是/);

  const badStatus = clone(sampleJson);
  badStatus.tasks[0].status = 'paused';
  assert.match(errorMessages(core.validateDataset(badStatus)), /状态必须是/);

  const longTitle = clone(sampleJson);
  longTitle.tasks[0].title = '长'.repeat(101);
  assert.match(errorMessages(core.validateDataset(longTitle)), /长度超过上限 100/);

  const tooManyTasks = clone(sampleJson);
  const template = clone(sampleJson.tasks[4]);
  while (tooManyTasks.tasks.length < 61) {
    const extra = clone(template);
    extra.id = 'X-' + tooManyTasks.tasks.length;
    tooManyTasks.tasks.push(extra);
  }
  assert.match(errorMessages(core.validateDataset(tooManyTasks)), /任务数量超过上限 60/);

  const tooManyLogs = clone(sampleJson);
  tooManyLogs.logs = Array.from({ length: 241 }, () => clone(sampleJson.logs[0]));
  assert.match(errorMessages(core.validateDataset(tooManyLogs)), /日志数量超过上限 240/);
});

test('校验：坏时间、坏时区与非法数值被友好拒绝', () => {
  const badTime = clone(sampleJson);
  badTime.meta.generatedAt = '2026-12-16 14:50';
  assert.match(errorMessages(core.validateDataset(badTime)), /ISO 8601/);

  const badZone = clone(sampleJson);
  badZone.meta.timezone = 'Mars/Olympus';
  assert.match(errorMessages(core.validateDataset(badZone)), /IANA 时区/);

  const badResource = clone(sampleJson);
  badResource.resources.samples[0].cpuPct = 100.1;
  assert.match(errorMessages(core.validateDataset(badResource)), /有限数字/);

  const duplicateSampleTime = clone(sampleJson);
  duplicateSampleTime.resources.samples[1].at = duplicateSampleTime.resources.samples[0].at;
  assert.match(errorMessages(core.validateDataset(duplicateSampleTime)), /资源采样时间戳重复/);
});

test('校验：失败定位引用完整性', () => {
  const missingFailure = clone(sampleJson);
  missingFailure.tasks[0].failures = [];
  assert.match(errorMessages(core.validateDataset(missingFailure)), /failed 的测试缺少 failure/);

  const danglingLog = clone(sampleJson);
  danglingLog.tasks[0].failures[0].logId = 'L-NOT-FOUND';
  assert.match(errorMessages(core.validateDataset(danglingLog)), /引用的日志不存在/);

  const wrongTaskLog = clone(sampleJson);
  wrongTaskLog.tasks[0].failures[0].logId = 'L-R06-02';
  assert.match(errorMessages(core.validateDataset(wrongTaskLog)), /日志不属于当前任务/);

  const nonFailedTest = clone(sampleJson);
  nonFailedTest.tasks[0].failures[0].testId = 'T-AE-01';
  assert.match(errorMessages(core.validateDataset(nonFailedTest)), /只能关联状态为 failed/);

  const danglingTaskLog = clone(sampleJson);
  danglingTaskLog.logs[0].taskId = 'NO-SUCH-TASK';
  assert.match(errorMessages(core.validateDataset(danglingTaskLog)), /引用的任务不存在/);
});

test('文本导入：BOM、坏 JSON、超大文本与文件基础检查', () => {
  const okText = core.parseDatasetText('\uFEFF' + JSON.stringify(sampleJson));
  assert.equal(okText.ok, true);

  const badJson = core.parseDatasetText('{ not json');
  assert.equal(badJson.ok, false);
  assert.match(badJson.errors[0].message, /JSON 解析失败/);

  const oversized = core.parseDatasetText('x'.repeat(core.MAX_FILE_BYTES + 1));
  assert.equal(oversized.ok, false);
  assert.match(oversized.errors[0].message, /1 MiB/);

  assert.equal(core.parseDatasetText(123).ok, false);
  assert.equal(core.checkFileBasics('receipt.json', 128).ok, true);
  assert.equal(core.checkFileBasics('RECEIPT.JSON', 128).ok, true);
  assert.equal(core.checkFileBasics('receipt.html', 128).ok, false);
  assert.equal(core.checkFileBasics('receipt.txt', 128).ok, false);
  assert.equal(core.checkFileBasics('receipt.json', core.MAX_FILE_BYTES + 1).ok, false);
  assert.equal(core.checkFileBasics('receipt.json', -1).ok, false);
});

test('筛选：按线、状态、关键词组合，E/M/P/B 归入 A', () => {
  const dataset = validDataset();
  const all = core.filterTasks(dataset, core.defaultFilters());
  assert.equal(all.length, 9);

  const lineA = core.filterTasks(dataset, { line: 'A', status: 'all', query: '' });
  assert.deepEqual(plain(lineA.map((task) => task.id)), ['A-E-01', 'A-M-02', 'A-P-03', 'A-04', 'A-B-05']);

  const lineR = core.filterTasks(dataset, { line: 'R', status: 'failed', query: '' });
  assert.deepEqual(plain(lineR.map((task) => task.id)), ['R-06']);

  const blocked = core.filterTasks(dataset, { line: 'all', status: 'blocked', query: '' });
  assert.deepEqual(plain(blocked.map((task) => task.id)), ['A-04']);

  const queryTitle = core.filterTasks(dataset, { line: 'all', status: 'all', query: '回声' });
  assert.deepEqual(plain(queryTitle.map((task) => task.id)), ['A-E-01']);

  const queryCase = core.filterTasks(dataset, { line: 'all', status: 'all', query: 'avatar' });
  assert.deepEqual(plain(queryCase.map((task) => task.id)), ['R-06']);

  const queryId = core.filterTasks(dataset, { line: 'all', status: 'all', query: 'ios-09' });
  assert.deepEqual(plain(queryId.map((task) => task.id)), ['iOS-09']);

  const queryTag = core.filterTasks(dataset, { line: 'all', status: 'all', query: '降级' });
  assert.deepEqual(plain(queryTag.map((task) => task.id)), ['A-P-03']);

  const queryTestName = core.filterTasks(dataset, { line: 'all', status: 'all', query: '视角边界对齐' });
  assert.deepEqual(plain(queryTestName.map((task) => task.id)), ['H-08']);

  const combined = core.filterTasks(dataset, { line: 'A', status: 'failed', query: '断句' });
  assert.deepEqual(plain(combined.map((task) => task.id)), ['A-E-01']);

  const empty = core.filterTasks(dataset, { line: 'all', status: 'all', query: '不存在-关键词' });
  assert.deepEqual(plain(empty), []);

  const injectedQuery = core.filterTasks(dataset, { line: 'all', status: 'all', query: '<img src=x onerror=1>' });
  assert.deepEqual(plain(injectedQuery), []);
});

test('筛选：非法筛选值回退到全部，重置恢复默认', () => {
  const dataset = validDataset();
  const normalized = core.normalizeFilters({ line: 'Z', status: 'paused', query: '  记忆  ' });
  assert.deepEqual(plain(normalized), { line: 'all', status: 'all', query: '记忆' });
  assert.equal(core.filterTasks(dataset, { line: 'Z', status: 'paused', query: '' }).length, 9);
  assert.deepEqual(plain(core.defaultFilters()), { line: 'all', status: 'all', query: '' });
});

test('详情一致性：筛选后保留可见任务，隐藏当前任务时回落到首个可见任务', () => {
  const dataset = validDataset();
  assert.equal(core.reconcileSelection(dataset, { line: 'R', status: 'failed', query: '' }, 'A-E-01'), 'R-06');
  assert.equal(core.reconcileSelection(dataset, { line: 'R', status: 'all', query: '' }, 'R-07'), 'R-07');
  assert.equal(core.reconcileSelection(dataset, { line: 'A', status: 'all', query: '' }, 'A-E-01'), 'A-E-01');
  assert.equal(core.reconcileSelection(dataset, { line: 'all', status: 'all', query: '完全不存在' }, 'A-E-01'), null);
  assert.equal(core.reconcileSelection(dataset, { line: 'all', status: 'all', query: '窄屏' }, 'A-E-01'), 'iOS-09');
  assert.equal(core.reconcileSelection(dataset, core.defaultFilters(), 'R-07'), 'R-07');
  assert.equal(core.reconcileSelection(dataset, core.defaultFilters(), null), 'A-E-01');
});

test('日志范围：当前任务与筛选范围均与筛选/选中任务保持一致', () => {
  const dataset = validDataset();
  const defaultFilters = core.defaultFilters();
  const taskLogs = core.getVisibleLogs(dataset, defaultFilters, 'A-E-01', 'task');
  assert.deepEqual(plain(taskLogs.map((log) => log.id)), ['L-AE-01', 'L-AE-02', 'L-AE-03', 'L-AE-04']);

  const allLogs = core.getVisibleLogs(dataset, defaultFilters, 'A-E-01', 'all');
  assert.equal(allLogs.length, 19);
  assert.equal(allLogs[0].at <= allLogs[allLogs.length - 1].at, true);

  const rFailed = { line: 'R', status: 'failed', query: '' };
  assert.deepEqual(plain(core.getVisibleLogs(dataset, rFailed, 'R-06', 'task').map((log) => log.id)), ['L-R06-01', 'L-R06-02', 'L-R06-03']);
  assert.deepEqual(plain(core.getVisibleLogs(dataset, rFailed, 'R-06', 'all').map((log) => log.id)), ['L-R06-01', 'L-R06-02', 'L-R06-03']);
  assert.deepEqual(plain(core.getVisibleLogs(dataset, rFailed, 'A-E-01', 'task')), []);

  const none = { line: 'all', status: 'all', query: '完全不存在' };
  assert.deepEqual(plain(core.getVisibleLogs(dataset, none, 'A-E-01', 'task')), []);
  assert.deepEqual(plain(core.getVisibleLogs(dataset, none, 'A-E-01', 'all')), []);
});

test('失败定位：从 failure 精确解析到失败测试与日志', () => {
  const dataset = validDataset();
  const located = core.locateFailure(dataset, 'A-E-01', 'F-AE-01');
  assert.ok(located);
  assert.equal(located.test.id, 'T-AE-02');
  assert.equal(located.test.status, 'failed');
  assert.equal(located.log.id, 'L-AE-03');
  assert.equal(located.log.taskId, 'A-E-01');
  assert.equal(located.log.testId, 'T-AE-02');
  assert.equal(located.log.location, located.failure.location);

  const locatedR = core.locateFailure(dataset, 'R-06', 'F-R06-01');
  assert.ok(locatedR);
  assert.equal(locatedR.test.id, 'T-R06-02');
  assert.equal(locatedR.log.id, 'L-R06-02');

  assert.equal(core.locateFailure(dataset, 'A-E-01', 'F-R06-01'), null);
  assert.equal(core.locateFailure(dataset, 'R-06', 'F-AE-01'), null);
  assert.equal(core.locateFailure(dataset, 'A-E-01', 'NO-SUCH-FAILURE'), null);
  assert.equal(core.locateFailure(dataset, 'NO-SUCH-TASK', 'F-AE-01'), null);
});

test('资源摘要与可读格式化（含单位）', () => {
  const dataset = validDataset();
  const summary = core.summarizeResources(dataset.resources.samples);
  assert.equal(summary.count, 12);
  assert.equal(summary.startAt, '2026-12-16T05:55:00Z');
  assert.equal(summary.endAt, '2026-12-16T06:50:00Z');
  assert.equal(summary.cpu.latest, 46.2);
  assert.equal(summary.cpu.min, 38.4);
  assert.equal(summary.cpu.max, 82.3);
  assert.ok(Math.abs(summary.cpu.avg - 58.825) < 1e-9);
  assert.equal(summary.memory.latest, 1968);
  assert.equal(summary.memory.min, 1482);
  assert.equal(summary.memory.max, 2320);
  assert.ok(Math.abs(summary.memory.avg - 22657 / 12) < 1e-9);

  assert.equal(core.formatDateTime('2026-12-16T06:50:00Z', 'Asia/Shanghai'), '2026-12-16 14:50');
  assert.equal(core.formatDateTime('2026-12-16T06:50:00Z', 'UTC'), '2026-12-16 06:50');
  assert.equal(core.formatTimeShort('2026-12-16T06:50:00Z', 'Asia/Shanghai'), '14:50');
  assert.equal(core.formatDuration(412, 'passed'), '412 ms');
  assert.equal(core.formatDuration(1500, 'passed'), '1.5 s');
  assert.equal(core.formatDuration(0, 'running'), '运行中');
  assert.equal(core.formatDuration(0, 'skipped'), '已跳过');
  assert.equal(core.formatDuration(0, 'passed'), '0 ms');
  assert.equal(core.formatNumber(1968, 0), '1,968');
  assert.equal(core.formatNumber(58.825, 1), '58.8');
});

test('线别归一化辅助函数', () => {
  assert.equal(core.normalizeLine('E'), 'A');
  assert.equal(core.normalizeLine('M'), 'A');
  assert.equal(core.normalizeLine('P'), 'A');
  assert.equal(core.normalizeLine('B'), 'A');
  assert.equal(core.normalizeLine('A'), 'A');
  assert.equal(core.normalizeLine('R'), 'R');
  assert.equal(core.normalizeLine('H'), 'H');
  assert.equal(core.normalizeLine('iOS'), 'iOS');
  assert.equal(core.normalizeLine('Z'), null);
  assert.equal(core.normalizeLine(42), null);
  assert.equal(core.isAliasLine('B'), true);
  assert.equal(core.isAliasLine('A'), false);
});

test('独立格式：JSON Schema 标明版本、字段约束与别名归一化', () => {
  const schema = JSON.parse(read('schema/workbench-v1.schema.json'));
  assert.equal(schema.$id, 'urn:u-aetheria:workbench:schema:1.0');
  assert.equal(schema.properties.schemaVersion.const, '1.0');
  assert.equal(schema.additionalProperties, false);
  assert.deepEqual(schema.$defs.line.enum, ['A', 'R', 'H', 'iOS', 'E', 'M', 'P', 'B', 'W']);
  assert.equal(schema.properties.meta.properties.collection.$ref, '#/$defs/collection');
  assert.equal(schema.$defs.failure.description.includes('同一任务'), true);
  assert.equal(schema.$defs.resourceSample.properties.memoryMB.maximum, 65536);
  assert.equal(schema.$defs.logEntry.required.includes('location'), true);
  assert.equal(schema.$defs.task.properties.tests.maxItems, 30);
});

test('静态审计：无任意 HTML/动态代码/持久化/网络 API', () => {
  const appSources = [
    ['assets/app.js', read('assets/app.js')],
    ['assets/workbench-core.js', read('assets/workbench-core.js')]
  ];
  const forbiddenTokens = [
    'innerHTML', 'outerHTML', 'insertAdjacentHTML', 'outerText',
    'document.write', 'eval(', 'new Function', 'fetch(', 'XMLHttpRequest',
    'WebSocket', 'EventSource', 'sendBeacon', 'localStorage', 'sessionStorage',
    'indexedDB', 'document.cookie', 'window.open', 'location.href', 'location.assign', 'location.replace'
  ];
  for (const [name, source] of appSources) {
    for (const token of forbiddenTokens) {
      assert.equal(source.includes(token), false, `${name} 不应包含 ${token}`);
    }
    assert.equal(/setAttribute\(\s*['"]style['"]/.test(source), false, `${name} 不应写内联样式`);
    const withoutSvgNamespace = source.replaceAll('http://www.w3.org/2000/svg', '');
    assert.equal(/https?:\/\//.test(withoutSvgNamespace), false, `${name} 不应包含其他 URL`);
  }
});

test('静态审计：CSP、本地脚本、无内联事件/外部链接', () => {
  const html = read('index.html');
  assert.match(html, /<html lang="zh-CN">/);
  assert.match(html, /<meta http-equiv="Content-Security-Policy" content="[^"]*default-src 'none'/);
  const cspMatch = html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/);
  assert.ok(cspMatch);
  const csp = cspMatch[1];
  for (const directive of ["default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "font-src 'self'", "connect-src 'none'", "object-src 'none'", "frame-src 'none'", "base-uri 'none'", "form-action 'none'"]) {
    assert.equal(csp.includes(directive), true, `CSP 缺少 ${directive}`);
  }
  assert.equal(/unsafe-inline|unsafe-eval/.test(csp), false);

  const scriptMatches = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
  assert.equal(scriptMatches.length, 5);
  assert.deepEqual(
    scriptMatches.map((match) => (match[1].match(/\bsrc="([^"]+)"/) || [])[1]),
    ['data/sample.js', 'assets/workbench-core.js', 'assets/w11-core.js', 'data/compare-runs.js', 'assets/app.js']
  );
  for (const match of scriptMatches) {
    assert.equal(match[2].trim(), '', '脚本标签不得包含内联代码');
  }

  assert.equal(/<style\b/i.test(html), false);
  assert.equal(/\sstyle\s*=/i.test(html), false);
  assert.equal(/\son[a-z]+\s*=/i.test(html), false);
  assert.equal(/<a\b/i.test(html), false);
  assert.equal(/<iframe\b|<object\b|<embed\b/i.test(html), false);
  assert.equal(/javascript:/i.test(html), false);
  assert.equal(/https?:\/\//i.test(html), false);
});

test('静态审计：CSS 与数据文件不引入远端资源或外部链接', () => {
  const css = read('assets/styles.css');
  assert.equal(/@import\b/i.test(css), false);
  assert.equal(/\burl\s*\(/i.test(css), false);
  assert.equal(/https?:\/\//i.test(css), false);
  for (const rel of [
    'data/sample.js', 'data/sample.json', 'data/compare-runs.js', 'data/w07-synthetic-protocol.json', 'data/w11-pipeline-example.json',
    'assets/w11-core.js',
    'samples/redacted-receipt-sample.json', 'samples/diagnosis-scenario.json',
    'samples/runs/run-1.json', 'samples/runs/run-2.json', 'samples/runs/run-3.json',
    'tests/fixtures/time-edges.json', 'tests/fixtures/compare-edge-a.json',
    'tests/fixtures/compare-edge-b.json', 'tests/fixtures/compare-edge-c.json'
  ]) {
    const source = read(rel);
    assert.equal(/https?:\/\//i.test(source), false, `${rel} 不应包含外部 URL`);
  }
});

test('W02 时间工具：跨时区按绝对时刻比较，相对时间带方向与单位', () => {
  assert.equal(core.parseTimeMs('2026-12-16T15:00:00+08:00'), core.parseTimeMs('2026-12-16T07:00:00Z'));
  assert.equal(core.parseTimeMs('not-a-time'), NaN);
  assert.equal(core.formatDateTimeSeconds('2026-12-16T06:50:00Z', 'Asia/Shanghai'), '2026-12-16 14:50:00');
  assert.equal(core.formatTimeSeconds('2026-12-16T06:50:00Z', 'Asia/Shanghai'), '14:50:00');
  assert.equal(core.formatDateTimeSeconds('2026-12-16T15:00:00+08:00', 'Asia/Shanghai'), '2026-12-16 15:00:00');
  assert.equal(core.formatRelativeTime(0), '同刻');
  assert.equal(core.formatRelativeTime(-115000), '早 1 分 55 秒');
  assert.equal(core.formatRelativeTime(185000), '晚 3 分 5 秒');
  assert.equal(core.formatRelativeTime(-6000000), '早 1 小时 40 分');
  assert.equal(core.formatRelativeTime(90000), '晚 1 分 30 秒');
  assert.equal(core.formatRelativeTime(90000000), '晚 1 天 1 小时');
  assert.equal(core.normalizeDiagnosisWindow(10), 10);
  assert.equal(core.normalizeDiagnosisWindow(7), 5);
  assert.equal(core.normalizeDiagnosisWindow('10'), 5);
  const window = core.buildTimeWindow('2026-12-16T07:00:00Z', 10);
  assert.equal(window.startMs, core.parseTimeMs('2026-12-16T06:50:00Z'));
  assert.equal(window.endMs, core.parseTimeMs('2026-12-16T07:10:00Z'));
  assert.equal(core.buildTimeWindow('bad', 10), null);
});

test('W02 峰值识别：按时间顺序取最大值，并列保留最早，空数据返回 null', () => {
  const dataset = validDataset();
  const cpuPeak = core.findResourcePeak(dataset.resources.samples, 'cpu');
  assert.equal(cpuPeak.value, 82.3);
  assert.equal(cpuPeak.sample.at, '2026-12-16T06:40:00Z');
  assert.equal(cpuPeak.index, 9);
  const memoryPeak = core.findResourcePeak(dataset.resources.samples, 'memory');
  assert.equal(memoryPeak.value, 2320);
  assert.equal(memoryPeak.sample.at, '2026-12-16T06:40:00Z');
  assert.equal(core.findResourcePeak([], 'cpu'), null);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'disk'), null);
  const tied = [
    { at: '2026-12-16T00:10:00Z', cpuPct: 40, memoryMB: 100 },
    { at: '2026-12-16T00:00:00Z', cpuPct: 55, memoryMB: 100 },
    { at: '2026-12-16T00:05:00Z', cpuPct: 55, memoryMB: 200 }
  ];
  assert.equal(core.findResourcePeak(tied, 'cpu').sample.at, '2026-12-16T00:00:00Z');
  assert.equal(core.findResourcePeak(tied, 'memory').sample.at, '2026-12-16T00:05:00Z');
});

test('W02 样例：诊断场景峰值分离且失败日志在峰值附近', () => {
  const result = core.validateDataset(clone(diagnosisScenario));
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  const dataset = result.dataset;
  assert.equal(dataset.tasks.length, 3);
  assert.equal(dataset.logs.length, 7);
  assert.equal(dataset.resources.samples.length, 7);
  const stats = core.summarizeDataset(dataset);
  assert.equal(stats.tasksByLine.A, 2);
  assert.equal(stats.tasksByLine.R, 1);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'cpu').value, 91);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'cpu').sample.at, '2026-12-16T06:41:00Z');
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'memory').value, 2480);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'memory').sample.at, '2026-12-16T06:36:00Z');

  const cpuWindow = core.getDiagnosisResources(dataset, {
    mode: 'window',
    anchorAt: '2026-12-16T06:41:00Z',
    windowMinutes: 5
  });
  assert.equal(cpuWindow.samples.length, 4);
  assert.equal(cpuWindow.samples.map((item) => item.at).join(','), [
    '2026-12-16T06:36:00Z',
    '2026-12-16T06:40:00Z',
    '2026-12-16T06:41:00Z',
    '2026-12-16T06:46:00Z'
  ].join(','));
  const cpuLogs = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-D1', {
    mode: 'window',
    anchorAt: '2026-12-16T06:41:00Z',
    windowMinutes: 5,
    logScope: 'filtered',
    logLevel: 'all',
    query: ''
  });
  assert.equal(cpuLogs.timeScopedCount, 5);
  assert.deepEqual(plain(cpuLogs.levelCounts), { error: 1, warn: 1, info: 2, debug: 1 });
  assert.deepEqual(plain(cpuLogs.logs.map((entry) => entry.id)), ['L-D-INFO-R', 'L-D-ERR', 'L-D-DBG', 'L-D-WARN-CPU', 'L-D-INFO-AFTER']);
});

test('W02 失败前后资源：窗口样本、时间差与无样本时最近样本', () => {
  const dataset = validDataset();
  const failureLog = core.locateFailure(dataset, 'A-E-01', 'F-AE-01').log;
  assert.equal(failureLog.at, '2026-12-16T06:41:55Z');

  const five = core.getDiagnosisResources(dataset, {
    mode: 'window',
    anchorAt: failureLog.at,
    windowMinutes: 5
  });
  assert.equal(five.mode, 'window');
  assert.equal(five.samples.length, 2);
  assert.deepEqual(plain(five.samples.map((item) => item.at)), ['2026-12-16T06:40:00Z', '2026-12-16T06:45:00Z']);
  assert.equal(five.nearest.sample.at, '2026-12-16T06:40:00Z');
  assert.equal(five.nearest.deltaMs, -115000);
  assert.equal(core.formatRelativeTime(five.samples[0].at ? core.parseTimeMs(five.samples[0].at) - five.window.anchorMs : 0), '早 1 分 55 秒');
  assert.equal(core.formatRelativeTime(core.parseTimeMs(five.samples[1].at) - five.window.anchorMs), '晚 3 分 5 秒');
  assert.equal(five.summary.count, 2);
  assert.equal(five.summary.cpu.min, 61.3);
  assert.equal(five.summary.cpu.max, 82.3);
  assert.equal(five.summary.memory.min, 2188);
  assert.equal(five.summary.memory.max, 2320);

  const ten = core.getDiagnosisResources(dataset, {
    mode: 'window',
    anchorAt: failureLog.at,
    windowMinutes: 10
  });
  assert.equal(ten.samples.length, 4);
  assert.deepEqual(plain(ten.samples.map((item) => item.at)), [
    '2026-12-16T06:35:00Z',
    '2026-12-16T06:40:00Z',
    '2026-12-16T06:45:00Z',
    '2026-12-16T06:50:00Z'
  ]);

  const full = core.getDiagnosisResources(dataset, { mode: 'full' });
  assert.equal(full.samples.length, 12);
  assert.equal(full.window, null);
  assert.equal(full.summary.count, 12);

  const far = core.getDiagnosisResources(dataset, {
    mode: 'window',
    anchorAt: '2026-12-16T05:00:00Z',
    windowMinutes: 5
  });
  assert.equal(far.samples.length, 0);
  assert.equal(far.summary, null);
  assert.equal(far.nearest.sample.at, '2026-12-16T05:55:00Z');
  assert.equal(core.formatRelativeTime(far.nearest.deltaMs), '晚 55 分');

  const emptyDataset = core.validateDataset({
    schemaVersion: '1.0',
    meta: clone(sampleJson.meta),
    tasks: [],
    logs: [],
    resources: { samples: [] }
  }).dataset;
  const emptyRes = core.getDiagnosisResources(emptyDataset, {
    mode: 'window',
    anchorAt: '2026-12-16T06:40:00Z',
    windowMinutes: 5
  });
  assert.equal(emptyRes.samples.length, 0);
  assert.equal(emptyRes.nearest, null);
  assert.equal(core.getDiagnosisResources(emptyDataset, { mode: 'full' }).summary, null);
});

test('W02 联合日志：范围、级别、文本、全时段与清除条件语义', () => {
  const dataset = validDataset();
  const diagnosis = {
    mode: 'window',
    anchorAt: '2026-12-16T06:41:55Z',
    windowMinutes: 5,
    logScope: 'filtered',
    logLevel: 'all',
    query: ''
  };
  const filtered = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', diagnosis);
  assert.equal(filtered.timeScopedCount, 11);
  assert.deepEqual(plain(filtered.levelCounts), { error: 2, warn: 2, info: 6, debug: 1 });
  assert.equal(filtered.logs.length, 11);
  assert.deepEqual(plain(filtered.logs.map((entry) => entry.at)), [
    '2026-12-16T06:37:10Z',
    '2026-12-16T06:38:00Z',
    '2026-12-16T06:40:10Z',
    '2026-12-16T06:41:02Z',
    '2026-12-16T06:41:55Z',
    '2026-12-16T06:42:00Z',
    '2026-12-16T06:43:12Z',
    '2026-12-16T06:44:40Z',
    '2026-12-16T06:45:10Z',
    '2026-12-16T06:45:48Z',
    '2026-12-16T06:46:00Z'
  ]);

  const taskScope = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', Object.assign({}, diagnosis, { logScope: 'task' }));
  assert.deepEqual(plain(taskScope.logs.map((entry) => entry.id)), ['L-AE-01', 'L-AE-02', 'L-AE-03', 'L-AE-04']);
  const emptyTaskScope = core.getDiagnosisLogs(dataset, core.defaultFilters(), null, Object.assign({}, diagnosis, { logScope: 'task' }));
  assert.equal(emptyTaskScope.logs.length, 0);

  const rFilter = { line: 'R', status: 'failed', query: '' };
  const rFiltered = core.getDiagnosisLogs(dataset, rFilter, 'R-06', diagnosis);
  assert.deepEqual(plain(rFiltered.logs.map((entry) => entry.id)), ['L-R06-01', 'L-R06-02', 'L-R06-03']);
  const rGlobal = core.getDiagnosisLogs(dataset, rFilter, 'R-06', Object.assign({}, diagnosis, { logScope: 'global' }));
  assert.equal(rGlobal.timeScopedCount, 11);

  const hFilter = { line: 'H', status: 'all', query: '' };
  const hFiltered = core.getDiagnosisLogs(dataset, hFilter, 'H-08', diagnosis);
  assert.equal(hFiltered.timeScopedCount, 0);
  const hGlobal = core.getDiagnosisLogs(dataset, hFilter, 'H-08', Object.assign({}, diagnosis, { logScope: 'global' }));
  assert.equal(hGlobal.timeScopedCount, 11);

  const levelError = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', Object.assign({}, diagnosis, { logLevel: 'error' }));
  assert.deepEqual(plain(levelError.logs.map((entry) => entry.id)), ['L-AE-03', 'L-R06-02']);
  assert.equal(levelError.timeScopedCount, 11);
  assert.deepEqual(plain(levelError.levelCounts), { error: 2, warn: 2, info: 6, debug: 1 });
  assert.equal(levelError.filteredLevelCounts.error, 2);

  const queryOnly = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', Object.assign({}, diagnosis, { query: '肩部' }));
  assert.deepEqual(plain(queryOnly.logs.map((entry) => entry.id)), ['L-R06-02']);
  const levelAndQuery = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', Object.assign({}, diagnosis, { logLevel: 'warn', query: '非零' }));
  assert.deepEqual(plain(levelAndQuery.logs.map((entry) => entry.id)), ['L-AE-04']);
  const queryTaskTitle = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', Object.assign({}, diagnosis, { query: '回声' }));
  assert.equal(queryTaskTitle.logs.every((entry) => entry.taskId === 'A-E-01'), true);
  assert.equal(queryTaskTitle.logs.length, 4);
  const noMatch = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', Object.assign({}, diagnosis, { query: '完全不存在' }));
  assert.equal(noMatch.logs.length, 0);
  assert.equal(noMatch.timeScopedCount, 11);

  const full = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', {
    mode: 'full',
    logScope: 'filtered',
    logLevel: 'all',
    query: ''
  });
  assert.equal(full.timeScopedCount, 19);
  assert.equal(full.logs.length, 19);
  const fullErrors = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', {
    mode: 'full',
    logScope: 'global',
    logLevel: 'error',
    query: ''
  });
  assert.deepEqual(plain(fullErrors.logs.map((entry) => entry.id)), ['L-AE-03', 'L-R06-02']);
  assert.equal(fullErrors.timeScopedCount, 19);

  const invalidAnchor = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-01', {
    mode: 'window',
    anchorAt: 'bad',
    windowMinutes: 5,
    logScope: 'filtered',
    logLevel: 'all',
    query: ''
  });
  assert.equal(invalidAnchor.logs.length, 0);
  assert.equal(invalidAnchor.window, null);
});

test('W02 时间边界夹具：乱序排序、不等间距、同刻、跨时区与窗口边界', () => {
  const result = core.validateDataset(clone(timeEdgesFixture));
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  const dataset = result.dataset;
  assert.deepEqual(plain(dataset.resources.samples.map((item) => item.at)), [
    '2026-12-16T06:40:00Z',
    '2026-12-16T07:00:00Z',
    '2026-12-16T15:10:00+08:00',
    '2026-12-16T15:25:00+08:00',
    '2026-12-16T07:55:00Z'
  ]);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'cpu').value, 92);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'cpu').index, 2);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'memory').value, 2100);
  assert.equal(core.findResourcePeak(dataset.resources.samples, 'memory').index, 0);

  const located = core.findFailureByLog(dataset, 'L-T1-ERR');
  assert.ok(located);
  assert.equal(located.task.id, 'A-E-T1');
  assert.equal(located.failure.id, 'F-T1-01');
  assert.equal(core.findFailureByLog(dataset, 'L-T2-INFO'), null);

  const windowDiagnosis = {
    mode: 'window',
    anchorAt: located.log.at,
    windowMinutes: 10,
    logScope: 'global',
    logLevel: 'all',
    query: ''
  };
  const resources = core.getDiagnosisResources(dataset, windowDiagnosis);
  assert.deepEqual(plain(resources.samples.map((item) => item.at)), ['2026-12-16T07:00:00Z', '2026-12-16T15:10:00+08:00']);
  assert.equal(resources.window.anchorMs, core.parseTimeMs('2026-12-16T07:00:00Z'));
  assert.equal(core.parseTimeMs(resources.samples[0].at) - resources.window.anchorMs, 0);
  assert.equal(core.formatRelativeTime(core.parseTimeMs(resources.samples[0].at) - resources.window.anchorMs), '同刻');
  assert.equal(core.formatRelativeTime(core.parseTimeMs(resources.samples[1].at) - resources.window.anchorMs), '晚 10 分');
  assert.equal(resources.nearest.deltaMs, 0);

  const logs = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'A-E-T1', windowDiagnosis);
  assert.deepEqual(plain(logs.logs.map((entry) => entry.id)), ['L-T1-ERR', 'L-T1-WARN', 'L-T2-INFO']);
  assert.equal(logs.timeScopedCount, 3);
  assert.deepEqual(plain(logs.levelCounts), { error: 1, warn: 1, info: 1, debug: 0 });
  assert.equal(logs.logs[0].at, '2026-12-16T15:00:00+08:00');
  assert.equal(logs.logs[1].at, '2026-12-16T07:00:00Z');
  assert.equal(core.formatTimeSeconds(logs.logs[0].at, 'Asia/Shanghai'), '15:00:00');
  assert.equal(core.formatRelativeTime(core.parseTimeMs(logs.logs[2].at) - logs.window.anchorMs), '晚 10 分');

  const farLogs = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'R-T2', {
    mode: 'window',
    anchorAt: '2026-12-16T05:00:00Z',
    windowMinutes: 5,
    logScope: 'global',
    logLevel: 'all',
    query: ''
  });
  assert.deepEqual(plain(farLogs.logs.map((entry) => entry.id)), ['L-T2-FAR']);
  const farResources = core.getDiagnosisResources(dataset, {
    mode: 'window',
    anchorAt: '2026-12-16T05:00:00Z',
    windowMinutes: 5
  });
  assert.equal(farResources.samples.length, 0);
  assert.equal(farResources.nearest.sample.at, '2026-12-16T06:40:00Z');
  assert.equal(core.formatRelativeTime(farResources.nearest.deltaMs), '晚 1 小时 40 分');

  const quietPeak = core.getDiagnosisResources(dataset, {
    mode: 'window',
    anchorAt: '2026-12-16T07:55:00Z',
    windowMinutes: 5
  });
  assert.equal(quietPeak.samples.length, 1);
  const quietLogs = core.getDiagnosisLogs(dataset, core.defaultFilters(), 'R-T2', {
    mode: 'window',
    anchorAt: '2026-12-16T07:55:00Z',
    windowMinutes: 5,
    logScope: 'global',
    logLevel: 'all',
    query: ''
  });
  assert.equal(quietLogs.logs.length, 0);
  assert.equal(quietLogs.timeScopedCount, 0);

  const dupInstant = clone(timeEdgesFixture);
  dupInstant.resources.samples.push({
    at: '2026-12-16T15:00:00+08:00',
    cpuPct: 12,
    memoryMB: 800
  });
  dupInstant.resources.samples.push({
    at: '2026-12-16T07:00:00Z',
    cpuPct: 12,
    memoryMB: 800
  });
  assert.match(errorMessages(core.validateDataset(dupInstant)), /资源采样时间戳重复/);
});

test('W02 日志范围与失败反查辅助：global 不受筛选影响，failure 可按日志反查', () => {
  const dataset = validDataset();
  const rFailed = { line: 'R', status: 'failed', query: '' };
  assert.equal(core.getVisibleLogs(dataset, rFailed, 'R-06', 'global').length, 19);
  assert.deepEqual(plain(core.getVisibleLogs(dataset, rFailed, 'R-06', 'all').map((entry) => entry.id)), ['L-R06-01', 'L-R06-02', 'L-R06-03']);
  assert.deepEqual(plain(core.getVisibleLogs(dataset, rFailed, 'R-06', 'task').map((entry) => entry.id)), ['L-R06-01', 'L-R06-02', 'L-R06-03']);
  assert.equal(core.getVisibleLogs(dataset, core.defaultFilters(), 'A-E-01', 'unknown').length, 0);

  const ae = core.findFailureByLog(dataset, 'L-AE-03');
  assert.equal(ae.task.id, 'A-E-01');
  assert.equal(ae.test.id, 'T-AE-02');
  assert.equal(ae.failure.id, 'F-AE-01');
  const r = core.findFailureByLog(dataset, 'L-R06-02');
  assert.equal(r.task.id, 'R-06');
  assert.equal(r.failure.id, 'F-R06-01');
  assert.equal(core.findFailureByLog(dataset, 'L-AE-01'), null);
  assert.equal(core.findFailureByLog(dataset, 'NO-SUCH-LOG'), null);

  const scenario = core.validateDataset(clone(diagnosisScenario)).dataset;
  const scenarioFailure = core.findFailureByLog(scenario, 'L-D-ERR');
  assert.equal(scenarioFailure.failure.id, 'F-D1-01');
  const failureWindow = core.getDiagnosisResources(scenario, {
    mode: 'window',
    anchorAt: scenarioFailure.log.at,
    windowMinutes: 5
  });
  assert.equal(failureWindow.samples.length, 3);
  assert.equal(failureWindow.nearest.deltaMs, 15000);
  assert.equal(core.formatRelativeTime(failureWindow.nearest.deltaMs), '晚 15 秒');
});

function validateFixture(raw) {
  const result = core.validateDataset(clone(raw));
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  return result.dataset;
}

function assertNoBadNumbers(value, label) {
  const seen = new Set();
  function walk(node, path) {
    if (node === null || node === undefined) return;
    if (typeof node === 'number') {
      assert.equal(Number.isFinite(node), true, `${label} ${path} 出现非有限数值 ${node}`);
      return;
    }
    if (typeof node !== 'object' || seen.has(node)) return;
    seen.add(node);
    for (const [key, child] of Object.entries(node)) walk(child, path + '.' + key);
  }
  walk(value, '$');
}

function runEntries(namesAndTexts) {
  return namesAndTexts.map(([name, text]) => ({ name, size: Buffer.byteLength(text, 'utf8'), text }));
}

test('W03 样例与运行组：3 份合成运行可直接导入且内置同步', () => {
  assert.equal(embeddedRuns.length, 3);
  assert.deepEqual(plain(embeddedRuns.map((item) => item.file)), [
    'samples/runs/run-1.json',
    'samples/runs/run-2.json',
    'samples/runs/run-3.json'
  ]);
  embeddedRuns.forEach((item, index) => {
    assert.deepEqual(plain(item.dataset), compareRunFiles[index]);
  });
  const datasets = compareRunFiles.map((file) => validateFixture(file));
  assert.deepEqual(datasets.map((dataset) => dataset.tasks.length), [4, 4, 4]);
  assert.deepEqual(datasets.map((dataset) => core.summarizeDataset(dataset).testsTotal), [12, 11, 12]);
  assert.deepEqual(datasets.map((dataset) => core.summarizeDataset(dataset).logsTotal), [4, 4, 4]);
  const metrics = datasets.map((dataset) => core.getResourceMetrics(dataset.resources.samples));
  assert.deepEqual(plain(metrics.map((item) => item.sampleCount)), [8, 8, 8]);
  assert.deepEqual(plain(metrics.map((item) => item.spanMinutes)), [35, 35, 35]);
  assert.deepEqual(plain(metrics.map((item) => item.cpuAvg)), [44.5, 47.375, 55.125]);
  assert.deepEqual(plain(metrics.map((item) => item.cpuPeak)), [50, 56, 65]);
  assert.deepEqual(plain(metrics.map((item) => item.memoryPeak)), [1950, 2120, 2350]);
  assert.deepEqual(plain(metrics[0].relativeOffsetsMs), plain(metrics[2].relativeOffsetsMs));
  datasets.forEach((dataset) => {
    assert.equal(dataset.meta.source, 'synthetic');
    assert.equal(dataset.meta.timezone, 'Asia/Shanghai');
    assert.equal(core.summarizeDataset(dataset).tasksByStatus.failed === 0, false);
  });

  const resources = core.compareResourceRuns(datasets[0], datasets[2], core.DEFAULT_COMPARE_RULES);
  assert.equal(resources.hasBothSamples, true);
  assert.equal(resources.comparable, true);
  assert.deepEqual(plain(resources.mismatchReasons), []);
  assert.equal(resources.cpuAvgDeltaPp, 10.625);
  assert.equal(resources.cpuPeakDeltaPp, 15);
  assert.equal(resources.memoryPeakDeltaMB, 400);
  assert.equal(resources.memoryPeakDeltaPct, (400 / 1950) * 100);
  assert.deepEqual(plain({
    cpuAvg: resources.cpuAvgAbnormal,
    cpuPeak: resources.cpuPeakAbnormal,
    memory: resources.memoryPeakAbnormal,
    any: resources.anyAbnormal
  }), { cpuAvg: true, cpuPeak: true, memory: true, any: true });
});

test('W03 默认对比：分类、对齐、失败日志与计数', () => {
  const base = validateFixture(compareRunFiles[0]);
  const mid = validateFixture(compareRunFiles[1]);
  const cand = validateFixture(compareRunFiles[2]);
  const comparison = core.compareDatasets(base, cand, core.DEFAULT_COMPARE_RULES);
  assert.deepEqual(plain(comparison.counts), {
    total: 14,
    new_failed: 1,
    persistent_failed: 1,
    recovered: 1,
    slower: 1,
    unchanged: 4,
    added: 2,
    missing: 2,
    non_comparable: 2,
    regressions: 2
  });
  assert.deepEqual(plain(comparison.tests.map((row) => row.category)), [
    'new_failed', 'slower', 'persistent_failed', 'recovered',
    'non_comparable', 'non_comparable', 'added', 'added',
    'missing', 'missing', 'unchanged', 'unchanged', 'unchanged', 'unchanged'
  ]);
  const byKey = Object.fromEntries(comparison.tests.map((row) => [row.taskId + '::' + row.testId, row]));
  const newFail = byKey['A-E-R1::T-ECHO-02'];
  assert.equal(newFail.category, 'new_failed');
  assert.equal(newFail.baseline.status, 'passed');
  assert.equal(newFail.candidate.status, 'failed');
  assert.equal(newFail.candidate.logId, 'L-ECHO-02-R3');
  assert.equal(newFail.baseline.logId, null);
  assert.equal(newFail.durationDeltaMs, 60);
  assert.equal(newFail.durationDeltaPct, 15);

  const slower = byKey['A-M-R2::T-MEM-01'];
  assert.equal(slower.category, 'slower');
  assert.equal(slower.slower, true);
  assert.equal(slower.baseline.durationMs, 200);
  assert.equal(slower.candidate.durationMs, 520);
  assert.equal(slower.durationDeltaMs, 320);
  assert.equal(slower.durationDeltaPct, 160);

  const recovered = byKey['A-M-R2::T-MEM-02'];
  assert.equal(recovered.category, 'recovered');
  assert.equal(recovered.baseline.logId, 'L-MEM-02-R1');
  assert.equal(recovered.candidate.logId, null);
  assert.equal(recovered.durationDeltaMs, -20);

  const persistent = byKey['A-M-R2::T-MEM-03'];
  assert.equal(persistent.category, 'persistent_failed');
  assert.equal(persistent.baseline.logId, 'L-MEM-03-R1');
  assert.equal(persistent.candidate.logId, 'L-MEM-03-R3');

  assert.equal(byKey['A-E-R1::T-COMMON-01'].category, 'unchanged');
  assert.equal(byKey['R-R3::T-COMMON-01'].category, 'unchanged');
  assert.equal(comparison.tests.filter((row) => row.testId === 'T-COMMON-01').length, 2);

  assert.equal(byKey['A-E-R1::T-ECHO-04'].category, 'added');
  assert.equal(byKey['A-E-R1::T-ECHO-04'].presenceKind, 'test');
  assert.match(byKey['A-E-R1::T-ECHO-04'].note, /新增测试/);
  assert.equal(byKey['H-R4::T-H-R4-01'].category, 'added');
  assert.equal(byKey['H-R4::T-H-R4-01'].presenceKind, 'task');
  assert.match(byKey['H-R4::T-H-R4-01'].note, /新增任务/);
  assert.equal(byKey['A-E-R1::T-LEGACY-01'].category, 'missing');
  assert.equal(byKey['A-E-R1::T-LEGACY-01'].presenceKind, 'test');
  assert.match(byKey['A-E-R1::T-LEGACY-01'].note, /缺失测试/);
  assert.equal(byKey['iOS-R0::T-IOS-OLD'].category, 'missing');
  assert.equal(byKey['iOS-R0::T-IOS-OLD'].presenceKind, 'task');
  assert.match(byKey['iOS-R0::T-IOS-OLD'].note, /缺失任务/);

  const skipped = byKey['A-E-R1::T-ECHO-03'];
  assert.equal(skipped.category, 'non_comparable');
  assert.equal(skipped.baseline.status, 'passed');
  assert.equal(skipped.candidate.status, 'skipped');
  assert.equal(skipped.durationDeltaMs, null);
  assert.match(skipped.note, /不判为退化/);
  const runningBase = byKey['R-R3::T-MAT-02'];
  assert.equal(runningBase.category, 'non_comparable');
  assert.equal(runningBase.baseline.status, 'running');
  assert.match(runningBase.note, /不判为恢复或改善/);
  assertNoBadNumbers(comparison, '默认对比');

  const midComparison = core.compareDatasets(mid, cand, core.DEFAULT_COMPARE_RULES);
  assert.deepEqual(plain(midComparison.counts), {
    total: 12,
    new_failed: 1,
    persistent_failed: 1,
    recovered: 1,
    slower: 1,
    unchanged: 6,
    added: 1,
    missing: 0,
    non_comparable: 1,
    regressions: 2
  });
  assert.equal(midComparison.resources.comparable, true);
  assert.equal(midComparison.resources.cpuAvgDeltaPp, 7.75);
  assert.equal(midComparison.resources.cpuPeakDeltaPp, 9);
  assert.equal(midComparison.resources.memoryPeakDeltaMB, 230);
  assert.equal(midComparison.resources.cpuAvgAbnormal, false);
  assert.equal(midComparison.resources.cpuPeakAbnormal, false);
  assert.equal(midComparison.resources.memoryPeakAbnormal, false);
  assert.equal(midComparison.resources.anyAbnormal, false);

  const swapped = core.compareDatasets(cand, mid, core.DEFAULT_COMPARE_RULES);
  assert.deepEqual(plain(swapped.counts), {
    total: 12,
    new_failed: 1,
    persistent_failed: 1,
    recovered: 1,
    slower: 0,
    unchanged: 7,
    added: 0,
    missing: 1,
    non_comparable: 1,
    regressions: 1
  });
  assert.equal(swapped.tests.find((row) => row.taskId === 'A-E-R1' && row.testId === 'T-ECHO-02').category, 'recovered');
  assert.equal(swapped.tests.find((row) => row.taskId === 'A-M-R2' && row.testId === 'T-MEM-02').category, 'new_failed');
  assert.equal(swapped.tests.find((row) => row.taskId === 'A-M-R2' && row.testId === 'T-MEM-01').category, 'unchanged');
  assert.equal(swapped.resources.cpuAvgDeltaPp, -7.75);
  assert.equal(swapped.resources.cpuPeakDeltaPp, -9);
  assert.equal(swapped.resources.memoryPeakDeltaMB, -230);
  assert.equal(swapped.resources.anyAbnormal, false);
  assertNoBadNumbers(swapped, '交换后');
});

test('W03 异常规则：阈值恰好命中、可调规则与零基线', () => {
  const base = validDataset();
  base.resources.samples = [
    { at: '2026-12-16T06:30:00Z', cpuPct: 40, memoryMB: 1000 },
    { at: '2026-12-16T06:35:00Z', cpuPct: 40, memoryMB: 1000 }
  ];
  const cand = clone(base);
  cand.resources.samples = [
    { at: '2026-12-16T06:50:00Z', cpuPct: 48, memoryMB: 1150 },
    { at: '2026-12-16T06:55:00Z', cpuPct: 50, memoryMB: 1150 }
  ];
  const exact = core.compareResourceRuns(base, cand, {
    durationSlowerPct: 20,
    durationSlowerAbsMs: 50,
    cpuAvgDeltaPp: 9,
    cpuPeakDeltaPp: 10,
    memoryPeakPct: 15
  });
  assert.equal(exact.comparable, true);
  assert.equal(exact.cpuAvgDeltaPp, 9);
  assert.equal(exact.cpuPeakDeltaPp, 10);
  assert.equal(exact.memoryPeakDeltaMB, 150);
  assert.equal(exact.memoryPeakDeltaPct, 15);
  assert.deepEqual(plain([exact.cpuAvgAbnormal, exact.cpuPeakAbnormal, exact.memoryPeakAbnormal]), [true, true, true]);

  const aboveAvg = core.compareResourceRuns(base, cand, { cpuAvgDeltaPp: 9.1 });
  assert.equal(aboveAvg.cpuAvgAbnormal, false);
  assert.equal(aboveAvg.cpuPeakAbnormal, true);
  const abovePeak = core.compareResourceRuns(base, cand, { cpuPeakDeltaPp: 10.1 });
  assert.equal(abovePeak.cpuPeakAbnormal, false);
  const aboveMemory = core.compareResourceRuns(base, cand, { memoryPeakPct: 15.01 });
  assert.equal(aboveMemory.memoryPeakAbnormal, false);

  const justBelow = clone(cand);
  justBelow.resources.samples.forEach((sample) => { sample.memoryMB = 1149.99; });
  const below = core.compareResourceRuns(base, justBelow, core.DEFAULT_COMPARE_RULES);
  assert.equal(below.memoryPeakDeltaMB, 149.99);
  assert.equal(below.memoryPeakAbnormal, false);

  const baseZeroMem = clone(base);
  baseZeroMem.resources.samples.forEach((sample) => { sample.memoryMB = 0; });
  const zeroMem = core.compareResourceRuns(baseZeroMem, cand, core.DEFAULT_COMPARE_RULES);
  assert.equal(zeroMem.comparable, true);
  assert.equal(zeroMem.memoryPeakDeltaMB, 1150);
  assert.equal(zeroMem.memoryPeakDeltaPct, null);
  assert.equal(zeroMem.memoryRelativeApplicable, false);
  assert.equal(zeroMem.memoryPeakAbnormal, false);
  assertNoBadNumbers(zeroMem, '零基线内存');
  const zeroBoth = clone(baseZeroMem);
  zeroBoth.resources.samples = clone(baseZeroMem.resources.samples).map((sample) => ({ ...sample, at: '2026-12-16T06:50:00Z' }));
  const zeroBothRes = core.compareResourceRuns(baseZeroMem, zeroBoth, { memoryPeakPct: 0 });
  assert.equal(zeroBothRes.memoryPeakDeltaMB, 0);
  assert.equal(zeroBothRes.memoryPeakDeltaPct, null);
  assert.equal(zeroBothRes.memoryPeakAbnormal, false);

  assert.deepEqual(plain(core.normalizeCompareRules({
    durationSlowerPct: '20', durationSlowerAbsMs: NaN, cpuAvgDeltaPp: -1, cpuPeakDeltaPp: 101, memoryPeakPct: 0
  })), {
    durationSlowerPct: 20,
    durationSlowerAbsMs: 50,
    cpuAvgDeltaPp: 8,
    cpuPeakDeltaPp: 10,
    memoryPeakPct: 0
  });
  assert.deepEqual(plain(core.normalizeCompareRules(null)), plain(core.DEFAULT_COMPARE_RULES));
});

test('W03 耗时与采样边界：阈值精确命中、零基线耗时、采样条件不一致与空样本', () => {
  const edgeA = validateFixture(compareEdgeA);
  const edgeB = validateFixture(compareEdgeB);
  const edgeC = validateFixture(compareEdgeC);
  const exactDuration = core.compareDatasets(edgeA, edgeB, core.DEFAULT_COMPARE_RULES);
  const edgeRow = exactDuration.tests.find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-EDGE');
  assert.equal(edgeRow.category, 'slower');
  assert.equal(edgeRow.durationDeltaMs, 50);
  assert.equal(edgeRow.durationDeltaPct, 20);

  const noSlowerPct = core.compareDatasets(edgeA, edgeB, { durationSlowerPct: 20.1 });
  assert.equal(noSlowerPct.tests.find((row) => row.testId === 'T-EDGE').category, 'unchanged');
  const noSlowerAbs = core.compareDatasets(edgeA, edgeB, { durationSlowerAbsMs: 50.1 });
  assert.equal(noSlowerAbs.tests.find((row) => row.testId === 'T-EDGE').category, 'unchanged');
  const belowEdge = clone(edgeB);
  belowEdge.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = 299;
  assert.equal(core.compareDatasets(edgeA, belowEdge, core.DEFAULT_COMPARE_RULES).tests
    .find((row) => row.testId === 'T-EDGE').category, 'unchanged');

  const zeroRow = exactDuration.tests.find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-ZERO');
  assert.equal(zeroRow.category, 'unchanged');
  assert.equal(zeroRow.durationDeltaMs, 100);
  assert.equal(zeroRow.durationDeltaPct, null);
  assert.equal(zeroRow.slower, false);
  assertNoBadNumbers(exactDuration, '边界对比');

  const emptyCand = clone(edgeC);
  assert.deepEqual(plain(core.compareResourceRuns(edgeA, emptyCand, core.DEFAULT_COMPARE_RULES).mismatchReasons), ['候选无采样']);
  const emptyRes = core.compareResourceRuns(edgeA, emptyCand, core.DEFAULT_COMPARE_RULES);
  assert.equal(emptyRes.hasBothSamples, false);
  assert.equal(emptyRes.comparable, false);
  assert.equal(emptyRes.cpuAvgDeltaPp, null);
  assert.equal(emptyRes.cpuPeakDeltaPp, null);
  assert.equal(emptyRes.memoryPeakDeltaMB, null);
  assert.equal(emptyRes.memoryPeakDeltaPct, null);
  assert.equal(emptyRes.anyAbnormal, false);
  assert.equal(emptyRes.metrics.candidate.cpuAvg, null);
  const bothEmpty = core.compareResourceRuns(edgeC, edgeC, core.DEFAULT_COMPARE_RULES);
  assert.deepEqual(plain(bothEmpty.mismatchReasons), ['双方均无采样']);
  assert.equal(bothEmpty.anyAbnormal, false);
  assertNoBadNumbers(bothEmpty, '双方空样本');

  const countMismatch = clone(edgeB);
  countMismatch.resources.samples.push({ at: '2026-12-16T12:30:00Z', cpuPct: 90, memoryMB: 999 });
  const countRes = core.compareResourceRuns(edgeA, countMismatch, {
    cpuAvgDeltaPp: 0, cpuPeakDeltaPp: 0, memoryPeakPct: 0
  });
  assert.equal(countRes.comparable, false);
  assert.match(countRes.mismatchReasons.join('；'), /样本点数不同/);
  assert.equal(countRes.cpuAvgAbnormal, false);
  assert.equal(countRes.cpuPeakAbnormal, false);
  assert.equal(countRes.memoryPeakAbnormal, false);
  assert.notEqual(countRes.cpuAvgDeltaPp, null);

  const spanMismatch = clone(edgeB);
  spanMismatch.resources.samples[1].at = '2026-12-16T12:30:00Z';
  const spanRes = core.compareResourceRuns(edgeA, spanMismatch, { cpuAvgDeltaPp: 0, cpuPeakDeltaPp: 0, memoryPeakPct: 0 });
  assert.equal(spanRes.comparable, false);
  assert.match(spanRes.mismatchReasons.join('；'), /采样跨度不同/);
  assert.equal(spanRes.anyAbnormal, false);

  const offsetBase = clone(edgeA);
  offsetBase.resources.samples = [
    { at: '2026-12-16T11:50:00Z', cpuPct: 10, memoryMB: 100 },
    { at: '2026-12-16T11:55:00Z', cpuPct: 10, memoryMB: 100 },
    { at: '2026-12-16T12:00:00Z', cpuPct: 10, memoryMB: 100 }
  ];
  const offsetCand = clone(edgeB);
  offsetCand.resources.samples = [
    { at: '2026-12-16T12:20:00Z', cpuPct: 80, memoryMB: 900 },
    { at: '2026-12-16T12:22:00Z', cpuPct: 80, memoryMB: 900 },
    { at: '2026-12-16T12:30:00Z', cpuPct: 80, memoryMB: 900 }
  ];
  const offsetRes = core.compareResourceRuns(offsetBase, offsetCand, core.DEFAULT_COMPARE_RULES);
  assert.equal(offsetRes.comparable, false);
  assert.match(offsetRes.mismatchReasons.join('；'), /相对采样时刻不一致/);
  assert.equal(offsetRes.anyAbnormal, false);
  assert.equal(offsetRes.cpuAvgDeltaPp, 70);
  assert.equal(offsetRes.memoryPeakDeltaMB, 800);
});

test('W03 对齐边界：同名任务、跨任务重复测试 ID、恢复/跳过/无交集', () => {
  const edgeA = validateFixture(compareEdgeA);
  const edgeB = validateFixture(compareEdgeB);
  const edgeC = validateFixture(compareEdgeC);
  const ab = core.compareDatasets(edgeA, edgeB, core.DEFAULT_COMPARE_RULES);
  assert.deepEqual(plain(ab.counts), {
    total: 8,
    new_failed: 1,
    persistent_failed: 0,
    recovered: 1,
    slower: 1,
    unchanged: 2,
    added: 1,
    missing: 1,
    non_comparable: 1,
    regressions: 2
  });
  assert.equal(edgeA.tasks.filter((task) => task.title === '同名任务').length, 2);
  const dupRows = ab.tests.filter((row) => row.testId === 'T-DUP');
  assert.deepEqual(plain(dupRows.map((row) => [row.taskId, row.category]).sort()), [
    ['A-E-X1', 'unchanged'],
    ['R-X2', 'new_failed']
  ]);
  const dupFail = dupRows.find((row) => row.taskId === 'R-X2');
  assert.equal(dupFail.baseline.status, 'passed');
  assert.equal(dupFail.candidate.status, 'failed');
  assert.equal(dupFail.candidate.failureId, 'F-DUP-B');
  assert.equal(dupFail.candidate.logId, 'L-DUP-B');
  assert.equal(dupFail.baseline.logId, null);
  const dupPass = dupRows.find((row) => row.taskId === 'A-E-X1');
  assert.equal(dupPass.durationDeltaMs, 10);
  assert.equal(dupPass.durationDeltaPct, 10);

  const skipRow = ab.tests.find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-SKIP');
  assert.equal(skipRow.category, 'non_comparable');
  assert.equal(skipRow.baseline.status, 'skipped');
  assert.equal(skipRow.candidate.status, 'passed');
  assert.match(skipRow.note, /不判为恢复/);
  const recovered = ab.tests.find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-BASE-FAIL');
  assert.equal(recovered.category, 'recovered');
  assert.equal(recovered.baseline.logId, 'L-BASE-FAIL-A');
  assert.equal(recovered.candidate.logId, null);

  const ac = core.compareDatasets(edgeA, edgeC, core.DEFAULT_COMPARE_RULES);
  assert.deepEqual(plain(ac.counts), {
    total: 8,
    new_failed: 0,
    persistent_failed: 0,
    recovered: 0,
    slower: 0,
    unchanged: 0,
    added: 1,
    missing: 7,
    non_comparable: 0,
    regressions: 0
  });
  assert.equal(ac.tests.every((row) => row.presence !== 'both'), true);
  assert.equal(ac.tests.every((row) => row.category === 'added' || row.category === 'missing'), true);
  assert.equal(ac.resources.hasBothSamples, false);
  assert.equal(ac.resources.comparable, false);
  assert.equal(ac.resources.metrics.candidate.sampleCount, 0);
  assert.equal(ac.resources.metrics.candidate.memoryPeak, null);
  assert.equal(ac.resources.anyAbnormal, false);
  assertNoBadNumbers(ac, '无交集对比');

  const run1 = validateFixture(compareRunFiles[0]);
  const run3 = validateFixture(compareRunFiles[2]);
  assert.equal(core.locateTestFailure(run1, 'A-M-R2', 'T-MEM-02').failure.id, 'F-MEM-02-R1');
  assert.equal(core.locateTestFailure(run1, 'A-M-R2', 'T-MEM-02').log.id, 'L-MEM-02-R1');
  assert.equal(core.locateTestFailure(run1, 'A-E-R1', 'T-ECHO-02').failure, null);
  assert.equal(core.locateTestFailure(run3, 'A-E-R1', 'T-ECHO-02').failure.id, 'F-ECHO-02-R3');
  assert.equal(core.locateTestFailure(run3, 'A-E-R1', 'T-ECHO-02').log.id, 'L-ECHO-02-R3');
  assert.equal(core.locateTestFailure(run3, 'A-M-R2', 'T-MEM-02').failure, null);
  assert.equal(core.locateTestFailure(edgeB, 'R-X2', 'T-DUP').log.id, 'L-DUP-B');
  assert.equal(core.locateTestFailure(edgeB, 'A-E-X1', 'T-DUP').failure, null);
  assert.equal(core.locateTestFailure(edgeB, 'A-E-X1', 'T-DUP').log, null);
  assert.equal(core.locateTestFailure(edgeA, 'NO-SUCH-TASK', 'T-DUP'), null);
  assert.equal(core.locateTestFailure(edgeA, 'A-E-X1', 'NO-SUCH-TEST'), null);
});

test('W03 筛查定位与规则筛选：类别、线别、关键词与重置语义', () => {
  const base = validateFixture(compareRunFiles[0]);
  const cand = validateFixture(compareRunFiles[2]);
  const tests = core.compareDatasets(base, cand, core.DEFAULT_COMPARE_RULES).tests;
  assert.equal(core.filterCompareResults(tests, { category: 'all', line: 'all', query: '' }).length, 14);
  assert.deepEqual(plain(core.filterCompareResults(tests, { category: 'new_failed' }).map((row) => row.taskId + '/' + row.testId)), ['A-E-R1/T-ECHO-02']);
  assert.deepEqual(plain(core.filterCompareResults(tests, { category: 'slower' }).map((row) => row.testId)), ['T-MEM-01']);
  assert.equal(core.filterCompareResults(tests, { category: 'recovered' }).length, 1);
  assert.equal(core.filterCompareResults(tests, { category: 'added' }).length, 2);
  assert.equal(core.filterCompareResults(tests, { category: 'missing' }).length, 2);
  assert.equal(core.filterCompareResults(tests, { category: 'non_comparable' }).length, 2);
  assert.equal(core.filterCompareResults(tests, { category: 'unchanged' }).length, 4);
  assert.equal(core.filterCompareResults(tests, { line: 'A' }).length, 9);
  assert.equal(core.filterCompareResults(tests, { line: 'R' }).length, 3);
  assert.equal(core.filterCompareResults(tests, { line: 'H' }).length, 1);
  assert.equal(core.filterCompareResults(tests, { line: 'iOS' }).length, 1);
  const commons = core.filterCompareResults(tests, { query: 'T-COMMON-01' });
  assert.deepEqual(plain(commons.map((row) => row.taskId)), ['A-E-R1', 'R-R3']);
  assert.equal(core.filterCompareResults(tests, { query: '回声一致性' }).length, 6);
  assert.equal(core.filterCompareResults(tests, { query: 'L-MEM-03-R1' }).length, 1);
  assert.deepEqual(plain(core.filterCompareResults(tests, { category: 'slower', line: 'A' }).map((row) => row.testId)), ['T-MEM-01']);
  assert.equal(core.filterCompareResults(tests, { category: 'slower', line: 'R' }).length, 0);
  assert.equal(core.filterCompareResults(tests, { category: 'recovered', query: 'T-DUP' }).length, 0);
  assert.equal(core.filterCompareResults(tests, { query: '不存在的条件' }).length, 0);
  assert.deepEqual(plain(core.normalizeCompareFilters({ category: 'bogus', line: 'E', query: '  x  ' })), {
    category: 'all', line: 'all', query: 'x'
  });
  const edgeA = validateFixture(compareEdgeA);
  const edgeB = validateFixture(compareEdgeB);
  const edgeTests = core.compareDatasets(edgeA, edgeB, core.DEFAULT_COMPARE_RULES).tests;
  assert.equal(core.filterCompareResults(edgeTests, { query: '同名任务' }).length, 8);
  assert.equal(core.filterCompareResults(edgeTests, { line: 'A' }).length, 7);
  assert.deepEqual(plain(core.filterCompareResults(edgeTests, { category: 'new_failed' }).map((row) => row.taskId + '/' + row.testId)), ['R-X2/T-DUP']);
});

test('W03 多份导入：批量校验、重复、上限、原子拒绝与指纹同步', () => {
  const texts = compareRunFiles.map((file, index) => [`run-${index + 1}.json`, JSON.stringify(file)]);
  const valid = core.parseRunBatch(runEntries(texts));
  assert.equal(valid.ok, true, JSON.stringify(valid.errors));
  assert.equal(valid.entries.length, 3);
  assert.deepEqual(plain(valid.entries.map((entry) => entry.name)), ['run-1.json', 'run-2.json', 'run-3.json']);
  assert.equal(valid.entries.every((entry) => entry.dataset.schemaVersion === '1.0'), true);

  const bom = core.parseRunBatch(runEntries([['bom.json', '\uFEFF' + texts[0][1]], ['run-2.json', texts[1][1]]]));
  assert.equal(bom.ok, true, JSON.stringify(bom.errors));
  assert.equal(bom.entries[0].dataset.meta.title, '合成运行组 · 第 1 次（基线）');

  const one = core.validateRunBatchMetas([{ name: 'run-1.json', size: 100 }]);
  assert.equal(one.ok, false);
  assert.match(one.errors.map((item) => item.message).join('；'), /至少选择 2 份/);

  const seven = core.validateRunBatchMetas(Array.from({ length: 7 }, (_, index) => ({ name: `r${index}.json`, size: 10 })));
  assert.equal(seven.ok, false);
  assert.match(seven.errors.map((item) => item.message).join('；'), /最多选择 6 份/);

  const totalTooBig = core.validateRunBatchMetas(Array.from({ length: 5 }, (_, index) => ({ name: `big-${index}.json`, size: 900000 })));
  assert.equal(totalTooBig.ok, false);
  assert.match(totalTooBig.errors.map((item) => item.message).join('；'), /总大小超过 4 MiB/);

  const badExt = core.validateRunBatchMetas([
    { name: 'run-1.txt', size: 100 }, { name: 'run-2.json', size: 100 }
  ]);
  assert.equal(badExt.ok, false);
  assert.match(badExt.errors.map((item) => item.path + ':' + item.message).join('\n'), /run-1\.txt.*\.json/);

  const oversized = core.validateRunBatchMetas([
    { name: 'large.json', size: 1048577 }, { name: 'run-2.json', size: 100 }
  ]);
  assert.equal(oversized.ok, false);
  assert.match(oversized.errors.map((item) => item.path + ':' + item.message).join('\n'), /large\.json.*1 MiB/);

  const duplicateContent = core.parseRunBatch(runEntries([
    ['run-1.json', texts[0][1]],
    ['run-1-copy.json', texts[0][1]]
  ]));
  assert.equal(duplicateContent.ok, false);
  assert.equal(duplicateContent.errorCount, 1);
  assert.match(duplicateContent.errors[0].path, /run-1-copy\.json/);
  assert.match(duplicateContent.errors[0].message, /内容重复/);

  const sameIdentity = clone(compareRunFiles[0]);
  sameIdentity.meta.note = '同标题与同生成时间但内容不同（用于重复校验）。';
  const duplicateIdentity = core.parseRunBatch(runEntries([
    ['run-1.json', texts[0][1]],
    ['run-1-same-meta.json', JSON.stringify(sameIdentity)]
  ]));
  assert.equal(duplicateIdentity.ok, false);
  assert.match(duplicateIdentity.errors[0].message, /标题与生成时间相同/);

  const corrupt = core.parseRunBatch(runEntries([
    ['run-1.json', texts[0][1]],
    ['broken.json', '{"schemaVersion": "1.0", ']
  ]));
  assert.equal(corrupt.ok, false);
  assert.equal(corrupt.entries, undefined);
  assert.equal(corrupt.errors.length, 1);
  assert.equal(corrupt.errors[0].path, 'broken.json');
  assert.match(corrupt.errors[0].message, /JSON 解析失败/);

  const wrongVersion = clone(compareRunFiles[0]);
  wrongVersion.schemaVersion = '2.0';
  const badSchema = core.parseRunBatch(runEntries([
    ['run-1.json', texts[0][1]],
    ['v2.json', JSON.stringify(wrongVersion)]
  ]));
  assert.equal(badSchema.ok, false);
  assert.match(badSchema.errors[0].path, /v2\.json/);
  assert.match(badSchema.errors[0].message, /不支持的数据格式版本/);

  assert.notEqual(core.canonicalStringify({ b: 1, a: [{ y: 2, x: 1 }] }), core.canonicalStringify({ a: 1 }));
  assert.equal(
    core.canonicalStringify({ b: 1, a: [{ y: 2, x: 1 }] }),
    core.canonicalStringify({ a: [{ x: 1, y: 2 }], b: 1 })
  );
  const original = validateFixture(compareRunFiles[0]);
  const reordered = clone(original);
  reordered.tasks.reverse();
  reordered.tasks.forEach((task) => {
    task.tests.reverse();
    task.failures.reverse();
  });
  reordered.logs.reverse();
  reordered.resources.samples.reverse();
  assert.equal(core.fingerprintDataset(original), core.fingerprintDataset(reordered));
  reordered.meta.note += '（变更）';
  assert.notEqual(core.fingerprintDataset(original), core.fingerprintDataset(reordered));
  assert.equal(core.runIdentity(original), core.runIdentity(reordered));
  reordered.meta.title += '（改名）';
  assert.notEqual(core.runIdentity(original), core.runIdentity(reordered));
});

test('W03 数值稳健：小数恰好命中、均值累积误差与明显低于阈值', () => {
  const edgeBase = validateFixture(compareEdgeA);
  const edgeCand = validateFixture(compareEdgeB);
  function makePair(baseCpus, candCpus, baseMems, candMems) {
    const b = clone(edgeBase);
    const c = clone(edgeCand);
    function samples(cpus, mems, startMs) {
      return cpus.map((cpu, index) => ({
        at: new Date(startMs + index * 300000).toISOString(),
        cpuPct: cpu,
        memoryMB: mems[index]
      }));
    }
    b.resources.samples = samples(baseCpus, baseMems, Date.parse('2026-12-16T10:00:00Z'));
    c.resources.samples = samples(candCpus, candMems, Date.parse('2026-12-16T11:00:00Z'));
    return { b, c };
  }

  let pair = makePair([24.3, 24.3], [32.3, 32.3], [100, 100], [100, 100]);
  const rawEight = core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 8, cpuPeakDeltaPp: 8 });
  assert.ok(rawEight.cpuAvgDeltaPp < 8, '原始浮点差值应低于 8，用于证明稳健比较生效');
  assert.equal(rawEight.cpuAvgAbnormal, true);
  assert.equal(rawEight.cpuPeakAbnormal, true);
  const aboveEight = core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 8.01, cpuPeakDeltaPp: 8.01 });
  assert.equal(aboveEight.cpuAvgAbnormal, false);
  assert.equal(aboveEight.cpuPeakAbnormal, false);
  const wellAboveEight = core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 8.1, cpuPeakDeltaPp: 8.1 });
  assert.equal(wellAboveEight.anyAbnormal, false);

  pair = makePair([22.3, 22.3], [32.3, 32.3], [100, 100], [100, 100]);
  const rawTen = core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 10, cpuPeakDeltaPp: 10 });
  assert.ok(rawTen.cpuAvgDeltaPp < 10, '原始浮点差值应低于 10，用于证明稳健比较生效');
  assert.equal(rawTen.cpuAvgAbnormal, true);
  assert.equal(rawTen.cpuPeakAbnormal, true);
  assert.equal(core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 10.01, cpuPeakDeltaPp: 10.01 }).anyAbnormal, false);

  const base96 = Array.from({ length: 96 }, () => 24.3);
  const cand96 = Array.from({ length: 96 }, () => 32.3);
  const mem96 = Array.from({ length: 96 }, () => 100.1);
  pair = makePair(base96, cand96, mem96, mem96);
  const many = core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 8, cpuPeakDeltaPp: 8 });
  assert.equal(Math.abs(many.metrics.baseline.cpuAvg - 24.3) < 1e-12, true);
  assert.equal(Math.abs(many.metrics.candidate.cpuAvg - 32.3) < 1e-12, true);
  assert.ok(many.cpuAvgDeltaPp < 8, '96 点均值累积后原始差值应低于 8');
  assert.equal(many.cpuAvgAbnormal, true);
  assert.equal(many.cpuPeakAbnormal, true);
  assert.equal(core.compareResourceRuns(pair.b, pair.c, { cpuAvgDeltaPp: 8.01, cpuPeakDeltaPp: 8.01 }).anyAbnormal, false);

  pair = makePair([40, 40], [40, 40], [100.1, 100.1], [115.115, 115.115]);
  const memoryExact = core.compareResourceRuns(pair.b, pair.c, { memoryPeakPct: 15 });
  assert.equal(memoryExact.memoryPeakDeltaMB, 15.015);
  assert.equal(memoryExact.memoryPeakAbnormal, true);
  assert.equal(core.compareResourceRuns(pair.b, pair.c, { memoryPeakPct: 15.01 }).memoryPeakAbnormal, false);
  pair = makePair([40, 40], [40, 40], [100.1, 100.1], [115.114, 115.114]);
  const memoryBelow = core.compareResourceRuns(pair.b, pair.c, { memoryPeakPct: 15 });
  assert.equal(Math.abs(memoryBelow.memoryPeakDeltaMB - 15.014) < 1e-9, true);
  assert.equal(memoryBelow.memoryPeakAbnormal, false);
  pair = makePair([40, 40], [40, 40], [80.2, 80.2], [90.225, 90.225]);
  assert.equal(core.compareResourceRuns(pair.b, pair.c, { memoryPeakPct: 12.5 }).memoryPeakAbnormal, true);
  assert.equal(core.compareResourceRuns(pair.b, pair.c, { memoryPeakPct: 12.6 }).memoryPeakAbnormal, false);

  const durationBase = clone(edgeBase);
  const durationCand = clone(edgeCand);
  durationBase.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = 250.1;
  durationCand.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = 300.12;
  function edgeCategory(rules) {
    return core.compareDatasets(durationBase, durationCand, rules).tests
      .find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-EDGE').category;
  }
  assert.equal(edgeCategory({ durationSlowerPct: 20, durationSlowerAbsMs: 50.02 }), 'slower');
  assert.equal(edgeCategory({ durationSlowerPct: 20, durationSlowerAbsMs: 50.03 }), 'unchanged');
  assert.equal(edgeCategory({ durationSlowerPct: 20.01, durationSlowerAbsMs: 50.02 }), 'unchanged');
  durationCand.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = 300.119;
  assert.equal(edgeCategory({ durationSlowerPct: 20, durationSlowerAbsMs: 50.02 }), 'unchanged');
  assert.equal(edgeCategory({ durationSlowerPct: 19.99, durationSlowerAbsMs: 50.02 }), 'unchanged');
});

test('W03 零阈值与正增长：持平/下降永不触发，正增长才命中并保留保护', () => {
  const edgeBase = validateFixture(compareEdgeA);
  const edgeCand = validateFixture(compareEdgeB);
  const zeroRules = { cpuAvgDeltaPp: 0, cpuPeakDeltaPp: 0, memoryPeakPct: 0 };
  const zeroDurationRules = { durationSlowerPct: 0, durationSlowerAbsMs: 0 };
  function pair(baseCpus, candCpus, baseMems, candMems) {
    const b = clone(edgeBase);
    const c = clone(edgeCand);
    function samples(cpus, mems, startMs) {
      return cpus.map((cpu, index) => ({
        at: new Date(startMs + index * 300000).toISOString(),
        cpuPct: cpu,
        memoryMB: mems[index]
      }));
    }
    b.resources.samples = samples(baseCpus, baseMems, Date.parse('2026-12-16T10:00:00Z'));
    c.resources.samples = samples(candCpus, candMems, Date.parse('2026-12-16T11:00:00Z'));
    return { b, c };
  }

  let p = pair([40, 40], [40, 40], [100, 100], [100, 100]);
  let res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.cpuAvgDeltaPp, 0);
  assert.equal(res.memoryPeakDeltaMB, 0);
  assert.deepEqual(plain([res.cpuAvgAbnormal, res.cpuPeakAbnormal, res.memoryPeakAbnormal, res.anyAbnormal]), [false, false, false, false]);

  p = pair([40, 40], [39.9, 39.9], [100, 100], [99.9, 99.9]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.cpuAvgDeltaPp < 0, true);
  assert.equal(res.cpuPeakDeltaPp < 0, true);
  assert.equal(res.memoryPeakDeltaMB < 0, true);
  assert.deepEqual(plain([res.cpuAvgAbnormal, res.cpuPeakAbnormal, res.memoryPeakAbnormal]), [false, false, false]);

  p = pair([24.1, 24.5], [24.2, 24.4], [100.1, 100.1], [100.1, 100.1]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(Math.abs(res.metrics.baseline.cpuAvg - 24.3) < 1e-12, true);
  assert.equal(Math.abs(res.metrics.candidate.cpuAvg - 24.3) < 1e-12, true);
  assert.equal(res.cpuPeakAbnormal, false);
  assert.equal(res.memoryPeakAbnormal, false);
  assert.equal(res.cpuAvgAbnormal, false);

  p = pair([40, 40], [40.001, 40.001], [100, 100], [100.001, 100.001]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.cpuAvgDeltaPp > 0, true);
  assert.equal(res.memoryPeakDeltaMB > 0, true);
  assert.deepEqual(plain([res.cpuAvgAbnormal, res.cpuPeakAbnormal, res.memoryPeakAbnormal]), [true, true, true]);

  p = pair([100.1, 100.1], [100.1, 100.1], [100.1, 100.1], [100.1, 100.1]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.anyAbnormal, false);
  p = pair([100.1, 100.1], [100.09, 100.09], [100.1, 100.1], [100.09, 100.09]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.anyAbnormal, false);
  p = pair([100.1, 100.1], [100.1001, 100.1001], [100.1, 100.1], [100.1001, 100.1001]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.deepEqual(plain([res.cpuAvgAbnormal, res.cpuPeakAbnormal, res.memoryPeakAbnormal]), [true, true, true]);

  p = pair([40, 40], [41, 41], [0, 0], [100, 100]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.cpuAvgAbnormal, true);
  assert.equal(res.cpuPeakAbnormal, true);
  assert.equal(res.memoryPeakDeltaPct, null);
  assert.equal(res.memoryRelativeApplicable, false);
  assert.equal(res.memoryPeakAbnormal, false);

  p = pair([40, 40], [41, 41], [100, 100], [110, 110]);
  p.b.resources.samples = [];
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.anyAbnormal, false);
  p = pair([40, 40], [41, 41], [100, 100], [110, 110]);
  p.c.resources.samples.push({ at: '2026-12-16T12:30:00Z', cpuPct: 90, memoryMB: 999 });
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.comparable, false);
  assert.equal(res.anyAbnormal, false);

  const durationBase = clone(edgeBase);
  const durationCand = clone(edgeCand);
  function setEdgeDuration(baseMs, candMs) {
    durationBase.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = baseMs;
    durationCand.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = candMs;
    return core.compareDatasets(durationBase, durationCand, zeroDurationRules).tests
      .find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-EDGE').category;
  }
  assert.equal(setEdgeDuration(100, 100), 'unchanged');
  assert.equal(setEdgeDuration(100, 99.9), 'unchanged');
  assert.equal(setEdgeDuration(250.1, 250.1), 'unchanged');
  assert.equal(setEdgeDuration(250.1, 250.0), 'unchanged');
  assert.equal(setEdgeDuration(100, 100.001), 'slower');
  assert.equal(setEdgeDuration(250.1, 250.1001), 'slower');
  assert.equal(setEdgeDuration(0, 100), 'unchanged');
  const zeroRow = core.compareDatasets(durationBase, durationCand, zeroDurationRules).tests
    .find((row) => row.taskId === 'A-E-X1' && row.testId === 'T-ZERO');
  assert.equal(zeroRow.category, 'unchanged');

  const negativeZeroRules = core.normalizeCompareRules({
    durationSlowerPct: -0,
    durationSlowerAbsMs: -0,
    cpuAvgDeltaPp: -0,
    cpuPeakDeltaPp: -0,
    memoryPeakPct: -0
  });
  for (const key of Object.keys(negativeZeroRules)) {
    assert.equal(Object.is(negativeZeroRules[key], 0), true, key + ' 应归一化为 +0');
  }
  p = pair([40, 40], [40, 40], [100.1, 100.1], [100.1, 100.1]);
  res = core.compareResourceRuns(p.b, p.c, zeroRules);
  assert.equal(res.anyAbnormal, false);
});
