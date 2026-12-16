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
  return {
    core: context.WorkbenchCore,
    embeddedSample: context.W01_SAMPLE_DATA
  };
}

const { core, embeddedSample } = loadRuntime();
const sampleJson = JSON.parse(read('data/sample.json'));
const redactedSample = JSON.parse(read('samples/redacted-receipt-sample.json'));
const diagnosisScenario = JSON.parse(read('samples/diagnosis-scenario.json'));
const timeEdgesFixture = JSON.parse(read('tests/fixtures/time-edges.json'));
const injectionFixture = JSON.parse(read('tests/fixtures/injection.json'));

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
  assert.deepEqual(schema.$defs.line.enum, ['A', 'R', 'H', 'iOS', 'E', 'M', 'P', 'B']);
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
  assert.equal(scriptMatches.length, 3);
  assert.deepEqual(
    scriptMatches.map((match) => (match[1].match(/\bsrc="([^"]+)"/) || [])[1]),
    ['data/sample.js', 'assets/workbench-core.js', 'assets/app.js']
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
  for (const rel of ['data/sample.js', 'data/sample.json', 'samples/redacted-receipt-sample.json', 'samples/diagnosis-scenario.json', 'tests/fixtures/time-edges.json']) {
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
