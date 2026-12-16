import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore, buildSanitizedReceipt, validateReceiptWithCore } from '../tools/w04-receipt.mjs';
import {
  W04_PROFILES,
  W04_LIMITS,
  getProfile,
  flattenProfileTests,
  mapProfileTest,
  profileNote
} from '../tools/w04-profiles.mjs';
import {
  appendCompletionRecord,
  appendIntegrityRecord,
  createWriteState,
  verifyEventLogLines,
  verifySampleLogLines,
  W04_RECORD_KINDS,
  W04IntegrityError
} from '../tools/w04-integrity.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = loadWorkbenchCore();

function read(rel) {
  return fs.readFileSync(path.join(ROOT, rel), 'utf8');
}

function readJson(rel) {
  return JSON.parse(read(rel));
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function errorMessages(result) {
  return result.errors.map((entry) => entry.path + ' ' + entry.message).join('\n');
}

const SENTINELS = readJson('tests/fixtures/w04/privacy-sentinels.json').sentinels;

function makeFixtureEvents() {
  return [
    {
      ordinal: 1,
      testId: 'T-W04-FIX-001',
      name: '合成通过用例',
      taskId: 'W-FIXTURE',
      unmapped: false,
      status: 'passed',
      durationMs: 1.25,
      at: '2026-12-16T20:00:00.010Z',
      rawError: SENTINELS[2],
      file: SENTINELS[6]
    },
    {
      ordinal: 2,
      testId: 'T-W04-FIX-002',
      name: '合成失败用例',
      taskId: 'W-FIXTURE',
      unmapped: false,
      status: 'failed',
      durationMs: 0.5,
      at: '2026-12-16T20:00:00.020Z',
      rawError: SENTINELS[2]
    },
    {
      ordinal: 3,
      testId: 'T-W04-FIX-003',
      name: '合成跳过用例',
      taskId: 'W-FIXTURE',
      unmapped: false,
      status: 'skipped',
      durationMs: 0.1,
      at: '2026-12-16T20:00:00.030Z'
    }
  ];
}

function makeFixtureSamples() {
  return [
    { at: '2026-12-16T20:00:00.001Z', cpuPct: 12.3456, memoryMB: 48.52 },
    { at: '2026-12-16T20:00:00.101Z', cpuPct: 4.2, memoryMB: 55.13 },
    { at: '2026-12-16T20:00:00.401Z', cpuPct: 9.8765, memoryMB: 60.04 }
  ];
}

function buildFixtureReceipt(overrides = {}) {
  return buildSanitizedReceipt({
    profile: getProfile('w-fixture'),
    events: overrides.events !== undefined ? overrides.events : makeFixtureEvents(),
    samples: overrides.samples !== undefined ? overrides.samples : makeFixtureSamples(),
    startedAt: overrides.startedAt !== undefined ? overrides.startedAt : '2026-12-16T20:00:00.000Z',
    endedAt: overrides.endedAt !== undefined ? overrides.endedAt : '2026-12-16T20:00:00.500Z',
    intervalMs: overrides.intervalMs !== undefined ? overrides.intervalMs : 100,
    timeoutMs: overrides.timeoutMs !== undefined ? overrides.timeoutMs : 8000,
    logicalCpus: overrides.logicalCpus !== undefined ? overrides.logicalCpus : 10
  });
}

function makeUnitEvents() {
  const flat = flattenProfileTests(getProfile('w-unit'));
  return flat.map((entry, index) => ({
    ordinal: index + 1,
    testId: entry.testId,
    name: entry.name,
    taskId: entry.taskId,
    unmapped: false,
    status: 'passed',
    durationMs: 1 + index / 10,
    at: new Date(Date.parse('2026-12-16T20:00:00.000Z') + 10 + index).toISOString()
  }));
}

test('W04 核心兼容：旧 v1.0 数据无需 collection，W 线与元数据最小扩展通过校验', () => {
  const sample = clone(readJson('data/sample.json'));
  const old = core.validateDataset(sample);
  assert.equal(old.ok, true, JSON.stringify(old.errors));
  assert.equal(old.dataset.meta.collection, undefined);
  assert.deepEqual(Object.keys(old.dataset.tasks[0]).includes('line'), true);
  assert.deepEqual(clone(core.summarizeDataset(old.dataset).tasksByLine), { A: 5, R: 2, H: 1, iOS: 1 });

  const built = buildFixtureReceipt();
  const valid = core.validateDataset(clone(built.receipt));
  assert.equal(valid.ok, true, JSON.stringify(valid.errors));
  assert.equal(valid.dataset.meta.collection.line, 'W');
  assert.equal(valid.dataset.meta.collection.tool, 'w04-collector');
  assert.equal(valid.dataset.meta.collection.scope, 'target-test-process');
  assert.equal(valid.dataset.tasks[0].line, 'W');
  assert.equal(valid.dataset.tasks[0].sourceLine, 'W');
  assert.equal(core.summarizeDataset(valid.dataset).tasksByLine.W, 1);
  assert.equal(core.normalizeFilters({ line: 'W', status: 'all', query: '' }).line, 'W');
  assert.equal(core.filterTasks(valid.dataset, { line: 'W' }).length, 1);
  assert.equal(core.filterTasks(valid.dataset, { line: 'A' }).length, 0);
  assert.equal(core.normalizeCompareFilters({ line: 'W' }).line, 'W');

  const schema = readJson('schema/workbench-v1.schema.json');
  assert.equal(schema.properties.meta.required.includes('collection'), false);
  assert.equal(schema.properties.meta.properties.collection.$ref, '#/$defs/collection');
  assert.equal(schema.$defs.line.enum.includes('W'), true);
  assert.equal(schema.$defs.collection.properties.line.const, 'W');
  assert.equal(schema.$defs.collection.properties.scope.enum.includes('target-test-process'), true);
  assert.equal(schema.$defs.collection.properties.rssUnit.enum.includes('MB'), true);
  assert.equal(schema.$defs.collection.properties.rssUnit.enum.includes('MiB'), false);
  assert.deepEqual(schema.$defs.collection.properties.target.enum, ['W-UNIT', 'W-FIXTURE', 'W-SLOW']);
  assert.equal(valid.dataset.meta.collection.rssUnit, 'MB');
});

test('W04 核心校验：collection 与 W 线非法字段被拒绝，错误不含敏感原值', () => {
  const base = buildFixtureReceipt().receipt;
  const cases = [
    ['unknown collection field', (d) => { d.meta.collection.rawPath = '/private/x'; }, /\$\.meta\.collection\.rawPath/],
    ['missing collection field', (d) => { delete d.meta.collection.rssUnit; }, /缺少必填字段/],
    ['bad collection line', (d) => { d.meta.collection.line = 'A'; }, /line/],
    ['bad tool', (d) => { d.meta.collection.tool = 'other'; }, /tool/],
    ['bad target', (d) => { d.meta.collection.target = 'bad id'; }, /target/],
    ['unknown target', (d) => { d.meta.collection.target = 'W-OTHER'; }, /target/],
    ['bad scope', (d) => { d.meta.collection.scope = 'whole-machine'; }, /scope/],
    ['bad cpuBasis', (d) => { d.meta.collection.cpuBasis = 'core'; }, /cpuBasis/],
    ['old MiB rejected', (d) => { d.meta.collection.rssUnit = 'MiB'; }, /rssUnit.*MB|rssUnit/],
    ['bad logicalCpus', (d) => { d.meta.collection.logicalCpus = 0; }, /logicalCpus/],
    ['fractional logicalCpus', (d) => { d.meta.collection.logicalCpus = 1.5; }, /logicalCpus/],
    ['small interval', (d) => { d.meta.collection.sampleIntervalMs = 49; }, /sampleIntervalMs/],
    ['timeout less than interval', (d) => { d.meta.collection.sampleIntervalMs = 500; d.meta.collection.timeoutMs = 100; }, /timeoutMs/],
    ['extra meta field', (d) => { d.meta.rawCommand = 'do-not-show'; }, /未定义字段/],
    ['invalid task line', (d) => { d.tasks[0].line = 'Z'; }, /线别必须是/],
    ['synthetic fixture marked real', (d) => { d.meta.source = 'redacted-local'; }, /source.*矛盾|source/],
    ['real target marked synthetic', (d) => { d.meta.source = 'synthetic'; d.meta.collection.target = 'W-UNIT'; }, /source.*矛盾|source/],
    ['W collection mixed with A task', (d) => { d.tasks[0].line = 'A'; }, /矛盾|必须为 "W"/],
    ['W collection without tasks', (d) => { d.tasks = []; d.logs = []; }, /至少需要一个 W 线任务|日志|failure/]
  ];
  for (const [label, mutate, pattern] of cases) {
    const data = clone(base);
    mutate(data);
    const result = core.validateDataset(data);
    assert.equal(result.ok, false, label);
    const messages = errorMessages(result);
    assert.match(messages, pattern, label);
    assert.equal(messages.includes('/private/x'), false, label);
  }
  const oldWithoutCollection = clone(base);
  delete oldWithoutCollection.meta.collection;
  const noCollection = core.validateDataset(oldWithoutCollection);
  assert.equal(noCollection.ok, false);
  assert.match(errorMessages(noCollection), /W 线任务必须附带 meta\.collection/);

  const oldNoCollectionNoW = core.validateDataset(clone(readJson('samples/redacted-receipt-sample.json')));
  assert.equal(oldNoCollectionNoW.ok, true, JSON.stringify(oldNoCollectionNoW.errors));
  assert.equal(oldNoCollectionNoW.dataset.meta.collection, undefined);
});

test('W04 白名单映射：受控目标、稳定测试 ID 与受控静态名称', () => {
  assert.deepEqual(Object.keys(W04_PROFILES).sort(), ['w-fixture', 'w-partial', 'w-slow', 'w-unit']);
  for (const id of Object.keys(W04_PROFILES)) {
    const profile = getProfile(id);
    assert.ok(profile);
    assert.equal(profile.tasks.every((task) => task.tests.length <= W04_LIMITS.MAX_TASK_TESTS), true, id);
    const flat = flattenProfileTests(profile);
    const ids = flat.map((entry) => entry.testId);
    assert.equal(new Set(ids).size, ids.length, id);
    for (const entry of flat) {
      assert.match(entry.testId, /^[A-Za-z0-9][A-Za-z0-9._-]+$/);
      assert.ok(entry.testId.length <= 40);
      assert.ok(entry.name.length <= 120);
    }
    assert.ok(profileNote(profile, 100).length <= 240);
    assert.equal(profileNote(profile, 100).includes('非 A/R/H/iOS 真实运行') || id !== 'w-unit', true);
    const serializedProfile = JSON.stringify(profile);
    for (const sentinel of SENTINELS) {
      assert.equal(serializedProfile.includes(sentinel), false, `${id} 不应内嵌哨兵`);
    }
  }
  const unit = getProfile('w-unit');
  const flatUnit = flattenProfileTests(unit);
  assert.equal(flatUnit.length, 36);
  assert.deepEqual(unit.tasks.map((task) => task.tests.length), [12, 12, 12]);
  assert.deepEqual(unit.tasks.map((task) => task.taskId), ['W-UNIT-01', 'W-UNIT-02', 'W-UNIT-03']);
  assert.equal(flatUnit[0].testId, 'T-W04-UNIT-001');
  assert.equal(flatUnit[35].testId, 'T-W04-UNIT-036');
  assert.equal(flatUnit[12].taskId, 'W-UNIT-02');
  assert.equal(flatUnit[24].taskId, 'W-UNIT-03');
  assert.equal(mapProfileTest(unit, flatUnit[0].name, 1).testId, 'T-W04-UNIT-001');
  assert.equal(mapProfileTest(unit, SENTINELS[1], 1), null);
  const fixture = getProfile('w-fixture');
  const fixtureMapped = mapProfileTest(fixture, SENTINELS[0] + ' 合成失败用例', 2);
  assert.equal(fixtureMapped.testId, 'T-W04-FIX-002');
  assert.equal(fixtureMapped.name, '合成失败用例');
  assert.equal(fixtureMapped.taskId, 'W-FIXTURE');
  assert.equal(mapProfileTest(fixture, '任意原始名称', 4), null);
  const partial = getProfile('w-partial');
  assert.equal(flattenProfileTests(partial).length, 3);
  assert.equal(partial.target, 'W-PARTIAL');
});

test('W04 脱敏回执构造：白名单字段、失败诊断定位与原始附加字段丢弃', () => {
  const built = buildFixtureReceipt();
  const { receipt, summary } = built;
  assert.equal(summary.tests, 3);
  assert.equal(summary.passed, 1);
  assert.equal(summary.failed, 1);
  assert.equal(summary.skipped, 1);
  assert.equal(summary.failures, 1);
  assert.equal(receipt.tasks[0].status, 'failed');
  assert.equal(receipt.tasks[0].line, 'W');
  assert.equal(receipt.meta.collection.line, 'W');
  assert.equal(receipt.meta.collection.target, 'W-FIXTURE');
  assert.equal(receipt.meta.collection.rssUnit, 'MB');
  assert.equal(receipt.meta.timezone, 'UTC');
  assert.equal(receipt.meta.source, 'synthetic');
  assert.equal(receipt.tasks[0].failures.length, 1);
  const failure = receipt.tasks[0].failures[0];
  assert.equal(failure.testId, 'T-W04-FIX-002');
  assert.equal(failure.logId, 'L-W04-FIX-002');
  assert.match(failure.location, /^w04:\/\/W-FIXTURE\/T-W04-FIX-002$/);
  const located = core.locateTestFailure(receipt, 'W-FIXTURE', 'T-W04-FIX-002');
  assert.ok(located);
  assert.equal(located.failure.id, failure.id);
  assert.equal(located.log.id, failure.logId);
  assert.equal(located.log.level, 'error');
  assert.equal(receipt.logs.length, 3);
  assert.equal(receipt.logs.every((entry) => entry.location.indexOf('w04://') === 0), true);
  assert.equal(receipt.tasks[0].tests.find((t) => t.id === 'T-W04-FIX-003').status, 'skipped');
  const serialized = JSON.stringify(receipt);
  for (const sentinel of SENTINELS) {
    assert.equal(serialized.includes(sentinel), false, '回执不应包含原始哨兵或未白名单字段');
  }
  assert.equal(serialized.includes('rawError'), false);
  assert.equal(serialized.includes('tests/fixtures'), false);
  assert.equal(serialized.includes('/Volumes/'), false);
  assert.equal(validateReceiptWithCore(receipt).ok, true);
});

test('W04 脱敏回执构造：映射不一致与隐私原值不被回显', () => {
  const events = makeFixtureEvents();
  events[1].name = SENTINELS[0] + ' 未知名称';
  assert.throws(
    () => buildFixtureReceipt({ events }),
    (error) => {
      assert.equal(error.name, 'W04CollectionError');
      assert.equal(error.message.includes(SENTINELS[0]), false);
      assert.match(error.message, /白名单映射不一致/);
      return true;
    }
  );
  const unmapped = makeFixtureEvents();
  unmapped[0].unmapped = true;
  unmapped[0].testId = null;
  assert.throws(() => buildFixtureReceipt({ events: unmapped }), /白名单映射不一致/);
  const wrongTask = makeFixtureEvents();
  wrongTask[0].taskId = 'W-OTHER';
  assert.throws(() => buildFixtureReceipt({ events: wrongTask }), /白名单映射不一致/);
});

test('W04 脱敏回执构造：边界、上限与时间窗口保护', () => {
  const invalidOptions = [
    ['无事件', { events: [] }, /未捕获到测试事件/],
    ['无样本', { samples: [] }, /未采集到目标测试进程资源样本/],
    ['预期测试集合缺失', { events: makeFixtureEvents().slice(0, 2) }, /测试集合不完整/],
    ['重复测试事件', { events: [...makeFixtureEvents(), makeFixtureEvents()[0]] }, /测试事件 ID 重复/],
    ['非法状态', { events: [{ ...makeFixtureEvents()[0], status: 'running' }] }, /测试状态无效/],
    ['负耗时', { events: [{ ...makeFixtureEvents()[0], durationMs: -1 }] }, /耗时超出允许范围/],
    ['超长耗时', { events: [{ ...makeFixtureEvents()[0], durationMs: 3600001 }] }, /耗时超出允许范围/],
    ['事件超出时间窗口', { events: [{ ...makeFixtureEvents()[0], at: '2026-12-16T20:10:00.000Z' }] }, /不在采集窗口内/],
    ['采样时间倒序', { samples: [makeFixtureSamples()[1], makeFixtureSamples()[0]] }, /采样时间未严格递增/],
    ['CPU 超界', { samples: [{ ...makeFixtureSamples()[0], cpuPct: 101 }] }, /CPU 采样值无效/],
    ['内存负值', { samples: [{ ...makeFixtureSamples()[0], memoryMB: -1 }] }, /内存采样值无效/],
    ['逻辑核无效', { logicalCpus: 0 }, /逻辑 CPU 数无效/],
    ['采样间隔过小', { intervalMs: 49 }, /采样间隔超出允许范围/],
    ['采样超时配置超点', { intervalMs: 50, timeoutMs: 10000 }, /采样点上限|采样配置/],
    ['超时低于间隔', { intervalMs: 100, timeoutMs: 50 }, /超时时间超出允许范围/]
  ];
  for (const [label, overrides, pattern] of invalidOptions) {
    assert.throws(() => buildFixtureReceipt(overrides), pattern, label);
  }
  const manySamples = [];
  for (let i = 0; i < 97; i += 1) {
    manySamples.push({
      at: new Date(Date.parse('2026-12-16T20:00:00.000Z') + i).toISOString(),
      cpuPct: 1,
      memoryMB: 50
    });
  }
  assert.throws(() => buildFixtureReceipt({ samples: manySamples, endedAt: '2026-12-16T20:00:01.000Z' }), /采样点数超过上限/);
  const nonFinite = { ...makeFixtureSamples()[0], cpuPct: null };
  assert.throws(() => buildFixtureReceipt({ samples: [nonFinite] }), /CPU 采样值无效/);
});

test('W04 指纹与 W03 对齐：W 测试跨次对齐、过滤器支持 W 线', () => {
  const unit = getProfile('w-unit');
  const events = makeUnitEvents();
  const baseOptions = {
    profile: unit,
    events,
    startedAt: '2026-12-16T20:00:00.000Z',
    endedAt: '2026-12-16T20:00:00.500Z',
    intervalMs: 100,
    timeoutMs: 8000,
    logicalCpus: 10
  };
  const samplesA = [
    { at: '2026-12-16T20:00:00.001Z', cpuPct: 10, memoryMB: 50 },
    { at: '2026-12-16T20:00:00.501Z', cpuPct: 12, memoryMB: 52 }
  ];
  const receiptA = buildSanitizedReceipt({ ...baseOptions, samples: samplesA }).receipt;
  const receiptB = buildSanitizedReceipt({
    ...baseOptions,
    samples: [
      { at: '2026-12-16T20:00:00.001Z', cpuPct: 11, memoryMB: 51 },
      { at: '2026-12-16T20:00:00.501Z', cpuPct: 13, memoryMB: 53 }
    ],
    startedAt: '2026-12-16T20:00:00.000Z',
    endedAt: '2026-12-16T20:00:00.500Z'
  }).receipt;
  assert.notEqual(core.fingerprintDataset(receiptA), core.fingerprintDataset(receiptB));
  const comparison = core.compareDatasets(receiptA, receiptB);
  assert.equal(comparison.tests.length, 36);
  assert.equal(comparison.tests.every((row) => row.line === 'W'), true);
  assert.equal(comparison.tests.every((row) => row.baseline && row.candidate), true);
  assert.equal(comparison.counts.new_failed, 0);
  assert.equal(comparison.counts.persistent_failed, 0);
  assert.equal(comparison.counts.recovered, 0);
  assert.equal(comparison.counts.added, 0);
  assert.equal(comparison.counts.missing, 0);
  assert.equal(comparison.resources.comparable, true);
  assert.equal(comparison.resources.collectionChecked, true);
  assert.equal(core.filterCompareResults(comparison.tests, { line: 'W' }).length, 36);
  assert.equal(core.filterCompareResults(comparison.tests, { line: 'A' }).length, 0);

  const allFailedEvents = events.map((event) => ({ ...event, status: 'failed' }));
  const failedReceipt = buildSanitizedReceipt({
    ...baseOptions,
    events: allFailedEvents,
    samples: samplesA
  }).receipt;
  assert.equal(core.validateDataset(clone(failedReceipt)).ok, true);
  assert.equal(failedReceipt.tasks.every((task) => task.status === 'failed' && task.failures.length === 12), true);
  assert.equal(failedReceipt.logs.filter((entry) => entry.level === 'error').length, 36);
  assert.equal(failedReceipt.tasks[0].tests.every((item) => item.status === 'failed'), true);
  assert.equal(core.locateTestFailure(failedReceipt, 'W-UNIT-03', 'T-W04-UNIT-036').log.level, 'error');

  const syntheticLike = clone(receiptA);
  delete syntheticLike.meta.collection;
  syntheticLike.meta.source = 'synthetic';
  syntheticLike.meta.title = '对照：普通合成快照';
  syntheticLike.meta.generatedAt = '2026-12-16T19:59:59.000Z';
  syntheticLike.tasks.forEach((task) => { task.line = 'A'; });
  const validatedSynthetic = core.validateDataset(syntheticLike);
  assert.equal(validatedSynthetic.ok, true, JSON.stringify(validatedSynthetic.errors));
  const mixedComparison = core.compareDatasets(validatedSynthetic.dataset, receiptA);
  assert.equal(mixedComparison.resources.hasBothSamples, true);
  assert.equal(mixedComparison.resources.collectionChecked, true);
  assert.equal(mixedComparison.resources.comparable, false);
  assert.match(mixedComparison.resources.mismatchReasons.join('；'), /采集口径不一致（仅候选为 W04 本地采集）/);
  assert.equal(mixedComparison.resources.cpuAvgAbnormal, false);
  assert.equal(mixedComparison.resources.cpuPeakAbnormal, false);
  assert.equal(mixedComparison.resources.memoryPeakAbnormal, false);

  const diffCores = clone(receiptB);
  diffCores.meta.collection.logicalCpus += 1;
  const diffCoresDataset = core.validateDataset(diffCores).dataset;
  const coresComparison = core.compareDatasets(receiptA, diffCoresDataset);
  assert.equal(coresComparison.resources.comparable, false);
  assert.match(coresComparison.resources.mismatchReasons.join('；'), /逻辑核数不同/);
  assert.equal(coresComparison.resources.anyAbnormal, false);

  const diffConfig = clone(receiptB);
  diffConfig.meta.collection.sampleIntervalMs = 200;
  diffConfig.meta.collection.timeoutMs = 9000;
  const diffConfigDataset = core.validateDataset(diffConfig).dataset;
  const configComparison = core.compareDatasets(receiptA, diffConfigDataset);
  const configReasons = configComparison.resources.mismatchReasons.join('；');
  assert.match(configReasons, /采样间隔不同/);
  assert.match(configReasons, /采样超时配置不同/);
  assert.equal(configComparison.resources.comparable, false);
  assert.equal(configComparison.resources.anyAbnormal, false);

  const diffTarget = clone(receiptB);
  diffTarget.meta.source = 'synthetic';
  diffTarget.meta.collection.target = 'W-FIXTURE';
  const diffTargetDataset = core.validateDataset(diffTarget).dataset;
  const targetComparison = core.compareDatasets(receiptA, diffTargetDataset);
  const targetReasons = targetComparison.resources.mismatchReasons.join('；');
  assert.match(targetReasons, /采集目标不同/);
  assert.match(targetReasons, /数据来源不同/);
  assert.equal(targetComparison.resources.comparable, false);
  assert.equal(targetComparison.resources.anyAbnormal, false);
});

test('W04 完整性：写入失败状态、完整性标记、采样序号与预期测试集合保护', () => {
  const failedState = createWriteState();
  assert.equal(appendIntegrityRecord(path.join(ROOT, 'tools'), {
    kind: W04_RECORD_KINDS.SAMPLE,
    seq: 0,
    at: '2026-12-16T20:00:00.000Z',
    cpuPct: 1,
    memoryMB: 1
  }, failedState), false);
  assert.equal(failedState.failed, true);
  assert.equal(appendCompletionRecord(path.join(ROOT, 'tools'), {
    kind: W04_RECORD_KINDS.SAMPLES_COMPLETE,
    profile: 'w-fixture',
    count: 0,
    intervalMs: 100
  }, failedState), false);

  const profile = getProfile('w-fixture');
  const eventLines = makeFixtureEvents().map((event) => JSON.stringify({
    kind: W04_RECORD_KINDS.EVENT,
    ...event
  }));
  eventLines.push(JSON.stringify({
    kind: W04_RECORD_KINDS.EVENTS_COMPLETE,
    profile: profile.id,
    target: profile.target,
    count: 3
  }));
  const parsedEvents = verifyEventLogLines(eventLines, profile);
  assert.equal(parsedEvents.length, 3);
  assert.equal(parsedEvents[1].testId, 'T-W04-FIX-002');

  assert.throws(() => verifyEventLogLines(eventLines.slice(0, -1), profile), /缺少完整性标记/);
  const wrongEventCount = eventLines.slice();
  wrongEventCount[wrongEventCount.length - 1] = JSON.stringify({
    kind: W04_RECORD_KINDS.EVENTS_COMPLETE,
    profile: profile.id,
    target: profile.target,
    count: 2
  });
  assert.throws(() => verifyEventLogLines(wrongEventCount, profile), /数量与完整性标记不一致/);
  const corruptEvents = eventLines.slice();
  corruptEvents[0] = '{"kind":"event"';
  assert.throws(() => verifyEventLogLines(corruptEvents, profile), /损坏记录/);
  const wrongProfileEvents = eventLines.slice();
  wrongProfileEvents[wrongProfileEvents.length - 1] = JSON.stringify({
    kind: W04_RECORD_KINDS.EVENTS_COMPLETE,
    profile: 'w-unit',
    target: 'W-UNIT',
    count: 3
  });
  assert.throws(() => verifyEventLogLines(wrongProfileEvents, profile), /目标不匹配/);
  assert.throws(() => buildFixtureReceipt({ events: makeFixtureEvents().slice(0, 2) }), /测试集合不完整（期望 3 项，实际 2 项）/);

  const samples = makeFixtureSamples();
  const sampleLines = samples.map((sample, index) => JSON.stringify({
    kind: W04_RECORD_KINDS.SAMPLE,
    seq: index,
    ...sample
  }));
  sampleLines.push(JSON.stringify({
    kind: W04_RECORD_KINDS.SAMPLES_COMPLETE,
    profile: profile.id,
    count: 3,
    intervalMs: 100
  }));
  const parsedSamples = verifySampleLogLines(sampleLines, profile, 100);
  assert.equal(parsedSamples.length, 3);
  assert.deepEqual(Object.keys(parsedSamples[0]).sort(), ['at', 'cpuPct', 'memoryMB']);
  assert.throws(() => verifySampleLogLines(sampleLines.slice(0, -1), profile, 100), /缺少完整性标记/);
  const gapSamples = sampleLines.slice();
  gapSamples[1] = JSON.stringify({
    kind: W04_RECORD_KINDS.SAMPLE,
    seq: 5,
    ...samples[1]
  });
  assert.throws(() => verifySampleLogLines(gapSamples, profile, 100), /序号不连续/);
  const wrongSamplesCount = sampleLines.slice();
  wrongSamplesCount[wrongSamplesCount.length - 1] = JSON.stringify({
    kind: W04_RECORD_KINDS.SAMPLES_COMPLETE,
    profile: profile.id,
    count: 2,
    intervalMs: 100
  });
  assert.throws(() => verifySampleLogLines(wrongSamplesCount, profile, 100), /数量与完整性标记不一致/);
  const wrongInterval = sampleLines.slice();
  wrongInterval[wrongInterval.length - 1] = JSON.stringify({
    kind: W04_RECORD_KINDS.SAMPLES_COMPLETE,
    profile: profile.id,
    count: 3,
    intervalMs: 200
  });
  assert.throws(() => verifySampleLogLines(wrongInterval, profile, 100), /采样间隔不一致/);
  assert.equal(new W04IntegrityError('x').name, 'W04IntegrityError');
});

test('W04 工具静态审计：无联网/无 shell 拼接/标准输出丢弃/不回显原始错误与真实路径', () => {
  const tools = [
    'tools/collect-run.mjs',
    'tools/w04-profiles.mjs',
    'tools/w04-receipt.mjs',
    'tools/w04-reporter.mjs',
    'tools/w04-sampler-hook.mjs',
    'tools/w04-integrity.mjs'
  ];
  const forbidden = [
    'fetch(', 'XMLHttpRequest', 'WebSocket', 'EventSource', 'http://', 'https://',
    'shell: true', 'exec(', 'execSync(', 'spawnSync(', 'eval(', 'new Function',
    'process.env.HOME', 'os.homedir('
  ];
  for (const file of tools) {
    const source = read(file);
    for (const token of forbidden) {
      assert.equal(source.includes(token), false, `${file} 不应包含 ${token}`);
    }
    for (const sentinel of SENTINELS) {
      assert.equal(source.includes(sentinel), false, `${file} 不应内嵌哨兵`);
    }
  }
  const collector = read('tools/collect-run.mjs');
  assert.match(collector, /stdio:\s*'ignore'/);
  assert.match(collector, /'--import', hookUrl/);
  assert.match(collector, /'--test-reporter=\.\/tools\/w04-reporter\.mjs'/);
  assert.match(collector, /process\.kill\(-child\.pid/);
  assert.match(collector, /fs\.openSync\(outputPath,\s*'wx'/);
  assert.match(collector, /EVIDENCE_ROOT/);
  assert.match(collector, /\.w04-tmp-/);
  assert.equal(collector.includes('回执已写入 \' + relativeOut'), false);
  const reporter = read('tools/w04-reporter.mjs');
  assert.equal(reporter.includes('details.error'), false);
  assert.equal(reporter.includes('data.file'), false);
  assert.equal(reporter.includes('console.log'), false);
  const fixture = JSON.parse(read('tests/fixtures/w04/privacy-sentinels.json'));
  assert.equal(fixture.synthetic, true);
  assert.equal(fixture.sentinels.length >= 6, true);
});
