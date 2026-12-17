import test from 'node:test';
import assert from 'node:assert/strict';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = loadWorkbenchCore();

function validate(dataset) {
  const result = core.validateDataset(dataset);
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  return result.dataset;
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function makeTimeLineDataset() {
  return validate({
    schemaVersion: '1.0',
    meta: {
      title: 'W06 时间线合成样例',
      source: 'synthetic',
      generatedAt: '2026-12-16T00:10:00Z',
      timezone: 'Asia/Shanghai',
      note: '用于验证跨时区、同刻、筛选、相邻日志与中性峰值状态。'
    },
    tasks: [
      {
        id: 'T-ALPHA', line: 'E', title: 'A 线失败任务', status: 'failed',
        updatedAt: '2026-12-16T08:05:00+08:00', summary: '失败任务摘要', tags: ['P1'],
        tests: [
          { id: 'T-FAIL', name: '失败测试', status: 'failed', durationMs: 250, summary: '失败摘要' },
          { id: 'T-PASS', name: '通过测试', status: 'passed', durationMs: 100, summary: '通过摘要' }
        ],
        failures: [
          { id: 'F-RAW-1', testId: 'T-FAIL', logId: 'L-ERR', location: 'src/alpha.ts:10:2', reason: '原始失败原因' }
        ]
      },
      {
        id: 'T-R', line: 'R', title: 'R 线阻塞任务', status: 'blocked',
        updatedAt: '2026-12-16T00:02:00Z', summary: '阻塞摘要', tags: [], tests: [], failures: []
      },
      {
        id: 'T-IOS', line: 'iOS', title: 'iOS 通过任务', status: 'passed',
        updatedAt: '2026-12-16T00:02:30Z', summary: '通过摘要', tags: [], tests: [], failures: []
      }
    ],
    logs: [
      { id: 'L-BEFORE', taskId: 'T-IOS', testId: null, at: '2026-12-16T00:00:30Z', level: 'info', message: '前序信息日志', location: null },
      { id: 'L-WARN', taskId: 'T-ALPHA', testId: 'T-PASS', at: '2026-12-16T08:01:00+08:00', level: 'warn', message: '警告日志原文', location: 'src/warn.ts:1:1' },
      { id: 'L-ERR', taskId: 'T-ALPHA', testId: 'T-FAIL', at: '2026-12-16T00:01:00Z', level: 'error', message: '错误日志原文', location: 'src/err.ts:2:2' },
      { id: 'L-AFTER', taskId: 'T-ALPHA', testId: 'T-FAIL', at: '2026-12-16T00:04:00Z', level: 'info', message: '后继信息日志', location: null }
    ],
    resources: {
      samples: [
        { at: '2026-12-16T00:00:00Z', cpuPct: 10, memoryMB: 100 },
        { at: '2026-12-16T00:01:00Z', cpuPct: 77.7, memoryMB: 150 },
        { at: '2026-12-16T00:02:00Z', cpuPct: 20, memoryMB: 160 },
        { at: '2026-12-16T00:03:00Z', cpuPct: 30, memoryMB: 170 },
        { at: '2026-12-16T00:05:00Z', cpuPct: 15, memoryMB: 300 }
      ]
    }
  });
}

function makeMonitor(options) {
  const opts = options || {};
  const samples = opts.samples || [];
  const snapshotCount = samples.length;
  const rawCount = opts.rawCount !== undefined ? opts.rawCount : snapshotCount;
  const downsampled = rawCount > snapshotCount;
  const endedAt = opts.endedAt || '2026-12-16T16:00:00.000Z';
  const startedAt = opts.startedAt || '2026-12-16T15:59:00.000Z';
  const durationMs = opts.durationMs !== undefined ? opts.durationMs : Math.max(0, Date.parse(endedAt) - Date.parse(startedAt));
  const thresholds = opts.thresholds || { cpuPct: 70, memoryMB: 256 };
  const logs = [];
  for (let i = 0; i < (opts.warnCount || 0); i += 1) {
    logs.push({
      id: 'L-W06-WARN-' + (i + 1),
      taskId: 'W-MONITOR',
      testId: 'T-W05-MONITOR-01',
      at: opts.warnAt || endedAt,
      level: 'warn',
      message: opts.warnMessage || '监控异常段摘要日志',
      location: 'w05://W-MONITOR/anomaly/A-' + (i + 1)
    });
  }
  logs.push({
    id: 'L-W06-SESSION',
    taskId: 'W-MONITOR',
    testId: 'T-W05-MONITOR-01',
    at: endedAt,
    level: 'info',
    message: '监控会话摘要日志',
    location: 'w05://W-MONITOR/session'
  });
  return validate({
    schemaVersion: '1.0',
    meta: {
      title: opts.title || 'W05 实时监控快照',
      source: 'redacted-local',
      generatedAt: endedAt,
      timezone: opts.timezone || 'UTC',
      note: opts.note || '脱敏监控样例说明',
      monitor: {
        line: 'W', tool: 'w05-monitor', target: 'W-MONITOR', scope: 'target-process',
        cpuBasis: 'logical-cpu-capacity-share', rssUnit: 'MB', logicalCpus: 4,
        intervalMs: opts.intervalMs || 1000,
        startedAt: startedAt, endedAt: endedAt, durationMs: durationMs,
        status: opts.status || 'limit-reached',
        complete: opts.complete !== undefined ? opts.complete : true,
        thresholds: thresholds,
        sampleCount: rawCount,
        snapshotSampleCount: snapshotCount,
        downsampled: downsampled,
        downsamplePolicy: downsampled ? 'preserve-first-last-peaks-gap-fill' : 'none',
        anomalyCount: opts.anomalyCount || 0,
        pauseCount: opts.pauseCount || 0,
        rawSamplesSha256: 'a'.repeat(64)
      }
    },
    tasks: [
      {
        id: 'W-MONITOR', line: 'W', title: opts.taskTitle || 'W05 实时监控任务', status: opts.taskStatus || 'passed',
        updatedAt: endedAt, summary: '监控样例任务摘要', tags: [], tests: [
          { id: 'T-W05-MONITOR-01', name: '实时监控测试', status: opts.testStatus || 'passed', durationMs: Math.min(durationMs, 3600000), summary: '监控样例测试摘要' }
        ], failures: []
      }
    ],
    logs: logs,
    resources: { samples: samples }
  });
}

function makeCollectionDataset() {
  return validate({
    schemaVersion: '1.0',
    meta: {
      title: 'W04 本机采集回执',
      source: 'redacted-local',
      generatedAt: '2026-12-16T10:00:00Z',
      timezone: 'UTC',
      note: '脱敏 W04 采集样例',
      collection: {
        line: 'W', tool: 'w04-collector', target: 'W-UNIT', scope: 'target-test-process',
        cpuBasis: 'logical-cpu-capacity-share', rssUnit: 'MB', logicalCpus: 4,
        sampleIntervalMs: 500, timeoutMs: 5000
      }
    },
    tasks: [
      {
        id: 'W-UNIT-01', line: 'W', title: 'W 单测任务', status: 'passed',
        updatedAt: '2026-12-16T10:00:00Z', summary: 'W04 任务摘要', tags: [],
        tests: [{ id: 'T-W-UNIT-01', name: 'W 单测用例', status: 'passed', durationMs: 120, summary: '通过' }],
        failures: []
      }
    ],
    logs: [
      { id: 'L-W04-INFO', taskId: 'W-UNIT-01', testId: 'T-W-UNIT-01', at: '2026-12-16T09:59:58Z', level: 'info', message: 'W04 采集原始信息', location: 'src/w04.ts:1:1' },
      { id: 'L-W04-WARN', taskId: 'W-UNIT-01', testId: 'T-W-UNIT-01', at: '2026-12-16T09:59:59Z', level: 'warn', message: 'W04 采集原始警告', location: 'src/w04.ts:2:1' }
    ],
    resources: {
      samples: [
        { at: '2026-12-16T09:59:58.000Z', cpuPct: 3.2, memoryMB: 55 },
        { at: '2026-12-16T09:59:58.500Z', cpuPct: 4.1, memoryMB: 56 },
        { at: '2026-12-16T09:59:59.000Z', cpuPct: 5.4, memoryMB: 57 },
        { at: '2026-12-16T09:59:59.500Z', cpuPct: 4.8, memoryMB: 58 }
      ]
    }
  });
}

test('W06 模型与时间线：跨时区/同刻排序、线别归一、失败定位、相邻日志、附近采样与中性峰值状态', () => {
  const dataset = makeTimeLineDataset();
  const model = core.buildW06DebugModel(dataset);
  assert.equal(model.kind, 'synthetic');
  assert.equal(model.sourceType, 'synthetic');
  assert.equal(model.timezone, 'Asia/Shanghai');
  const atOne = model.events.filter((event) => event.atMs === Date.parse('2026-12-16T00:01:00Z'));
  assert.equal(atOne.length, 4);
  assert.equal(atOne.map((event) => event.category).join(','), 'failure,error_log,warn_log,resource_peak');
  atOne.forEach((event) => assert.equal(event.sameTimeCount, 4));
  assert.equal(atOne[0].alias, '事件-001');
  assert.equal(atOne[0].atLocal, '2026-12-16 08:01:00.000');
  assert.equal(atOne[0].line, 'A');
  assert.equal(atOne[0].timeSource, 'failure_log');
  assert.equal(atOne[0].timeConfidence, 'high');
  assert.equal(atOne[0].failureAlias, '失败-01-01');
  assert.equal(atOne[0].testAlias, '测试-01-01');
  assert.equal(atOne[3].category, 'resource_peak');
  assert.equal(atOne[3].categoryLabel, '资源峰值');
  assert.equal(atOne[3].isPeak, true);
  assert.equal(atOne[3].isAnomaly, false);
  assert.equal(atOne[3].thresholdStatus, 'not-configured');
  assert.equal(atOne[3].thresholdHit, null);
  assert.match(atOne[3].description, /资源峰值/);
  assert.match(atOne[3].description, /未设阈值/);
  assert.equal(atOne[3].description.includes('非异常'), false);
  const blocked = model.events.find((event) => event.category === 'failure' && event.subtype === 'task_blocked');
  assert.ok(blocked);
  assert.equal(blocked.line, 'R');
  assert.equal(blocked.taskAlias, '任务-03');
  assert.equal(model.events.some((event) => event.category === 'resource_anomaly'), false);
  for (let i = 1; i < model.events.length; i += 1) {
    assert.equal(model.events[i].atMs >= model.events[i - 1].atMs, true);
  }

  const failure = model.events.find((event) => event.category === 'failure' && event.subtype === 'failure_record');
  const detail = core.getW06EventDetail(dataset, failure.alias, model);
  assert.equal(detail.test.alias, '测试-01-01');
  assert.equal(detail.failure.alias, '失败-01-01');
  assert.equal(detail.associatedLog.alias, '日志-002');
  assert.equal(detail.associatedLog.level, 'error');
  assert.equal(detail.adjacentLogs.length, 3);
  assert.equal(detail.adjacentLogs.some((item) => item.relation === 'same-time' && item.alias === '日志-003'), true);
  assert.equal(detail.adjacentLogs.every((item) => typeof item.deltaMs === 'number'), true);
  assert.equal(detail.nearbySamples.length, 3);
  assert.equal(detail.nearbySamples.some((item) => item.alias === '采样-002' && item.isCpuPeak), true);
  assert.equal(detail.sameTimeEvents.length, 4);
  assert.equal(detail.link.kind, 'failure');

  const categoryOnly = core.buildW06SingleReport(dataset, { filters: { category: 'failure' } });
  assert.equal(categoryOnly.scope.filter.active, true);
  assert.equal(categoryOnly.scope.filter.category, 'failure');
  assert.equal(categoryOnly.timeline.length, 2);
  assert.equal(categoryOnly.timeline.every((event) => event.category === 'failure'), true);
  assert.equal(categoryOnly.conclusions.some((item) => item.title.includes('2 条失败/阻塞事件')), true);
  assert.equal(categoryOnly.dataLimits.some((item) => item.code === 'filtered-scope'), true);
  assert.deepEqual(categoryOnly.suggestions.every((item) => item.basedOn.length > 0), true);

  const peakOnly = core.buildW06SingleReport(dataset, { filters: { category: 'resource_peak' } });
  assert.equal(peakOnly.timeline.length, 2);
  assert.equal(peakOnly.timeline.every((event) => event.categoryLabel === '资源峰值' && event.thresholdStatus === 'not-configured'), true);
  assert.equal(peakOnly.conclusions.some((item) => item.title === '资源峰值：未设阈值，仅展示峰值'), true);
  assert.equal(core.renderW06Markdown(peakOnly).includes('非异常'), false);

  const lineA = core.buildW06SingleReport(dataset, { filters: { line: 'A' }, selectedEventAlias: failure.alias });
  assert.equal(lineA.timeline.length, 3);
  assert.equal(lineA.timeline.every((event) => event.line === 'A'), true);
  assert.equal(lineA.focus.eventRef, failure.alias);
  assert.equal(lineA.focus.test.alias, '测试-01-01');
  assert.equal(lineA.focus.adjacentLogs.length, 3);
  assert.equal(lineA.focus.nearbySamples.length, 3);
  assert.equal(lineA.focus.gapInfo.assessment, 'heuristic');

  const filteredOutFocus = core.buildW06SingleReport(dataset, {
    filters: { category: 'warn_log' },
    selectedEventAlias: failure.alias
  });
  assert.equal(filteredOutFocus.focus, null);
  assert.equal(filteredOutFocus.timeline.every((event) => event.category === 'warn_log'), true);

  const emptyFilter = core.buildW06SingleReport(dataset, { filters: { category: 'monitor_state' } });
  assert.equal(emptyFilter.timeline.length, 0);
  assert.equal(emptyFilter.conclusions.some((item) => item.title.includes('当前筛选范围内没有关键事件')), true);
  assert.equal(JSON.parse(core.serializeW06ReportJson(emptyFilter)).scope.filter.category, 'monitor_state');
});

test('W06 报告隐私白名单与确定性：原始标题/标识/路径/自由文本/文件名/HTML/Markdown 链接均不泄漏', () => {
  const sentinel = 'SENTINEL_W06_SECRET_8421';
  const rawHtml = '<img src=x onerror=alert(1)>';
  const rawLink = '[click](https://evil.example/leak)';
  const baselineRaw = {
    schemaVersion: '1.0',
    meta: {
      title: sentinel + ' 标题 ' + rawHtml,
      source: 'synthetic',
      generatedAt: '2026-12-16T03:00:00Z',
      timezone: 'Asia/Shanghai',
      note: sentinel + ' 说明 ' + rawLink
    },
    tasks: [
      {
        id: 'SENTINEL_TASK_01', line: 'A', title: sentinel + ' 任务 ' + rawHtml, status: 'failed',
        updatedAt: '2026-12-16T03:05:00Z', summary: sentinel + ' 摘要 ' + rawLink, tags: ['SENTINEL_TAG'],
        tests: [
          { id: 'SENTINEL_TEST_01', name: sentinel + ' 测试 ' + rawHtml, status: 'failed', durationMs: 200, summary: sentinel + ' 测试摘要 ' + rawLink }
        ],
        failures: [
          { id: 'SENTINEL_FAIL_01', testId: 'SENTINEL_TEST_01', logId: 'SENTINEL_LOG_02', location: 'SENTINEL/path/' + rawHtml, reason: sentinel + ' 失败原因 ' + rawLink }
        ]
      }
    ],
    logs: [
      { id: 'SENTINEL_LOG_01', taskId: 'SENTINEL_TASK_01', testId: null, at: '2026-12-16T03:00:00Z', level: 'info', message: sentinel + ' 信息 ' + rawHtml, location: null },
      { id: 'SENTINEL_LOG_02', taskId: 'SENTINEL_TASK_01', testId: 'SENTINEL_TEST_01', at: '2026-12-16T03:01:00Z', level: 'error', message: sentinel + ' 日志 ' + rawLink, location: 'SENTINEL/location/' + rawHtml }
    ],
    resources: {
      samples: [
        { at: '2026-12-16T03:00:00Z', cpuPct: 12, memoryMB: 80 },
        { at: '2026-12-16T03:01:00Z', cpuPct: 55, memoryMB: 120 }
      ]
    }
  };
  const baseline = validate(baselineRaw);
  const candidateRaw = clone(baselineRaw);
  candidateRaw.meta.title = sentinel + ' 候选标题';
  candidateRaw.meta.note = sentinel + ' 候选说明';
  candidateRaw.meta.generatedAt = '2026-12-16T04:00:00Z';
  candidateRaw.tasks[0].title = sentinel + ' 候选任务';
  candidateRaw.tasks[0].tests[0].status = 'passed';
  candidateRaw.tasks[0].tests[0].summary = sentinel + ' 候选摘要';
  candidateRaw.tasks[0].status = 'passed';
  candidateRaw.tasks[0].failures = [];
  candidateRaw.tasks[0].updatedAt = '2026-12-16T04:00:00Z';
  candidateRaw.logs = [
    { id: 'SENTINEL_LOG_01', taskId: 'SENTINEL_TASK_01', testId: null, at: '2026-12-16T04:00:00Z', level: 'info', message: sentinel + ' 候选日志', location: null }
  ];
  candidateRaw.resources.samples = [
    { at: '2026-12-16T04:00:00Z', cpuPct: 20, memoryMB: 90 },
    { at: '2026-12-16T04:01:00Z', cpuPct: 60, memoryMB: 130 }
  ];
  const candidate = validate(candidateRaw);

  const single = core.buildW06SingleReport(baseline, {});
  const singleJson = core.serializeW06ReportJson(single);
  const singleMd = core.renderW06Markdown(single);
  const compare = core.buildW06ComparisonReport(baseline, candidate, {
    baselineAlias: '运行-01', candidateAlias: '运行-02', rules: core.DEFAULT_COMPARE_RULES
  });
  const compareJson = core.serializeW06ReportJson(compare);
  const compareMd = core.renderW06Markdown(compare);
  assert.match(singleJson, /"reportType": "u-aetheria-w06-diagnostic-report"/);
  assert.equal(JSON.parse(singleJson).formatVersion, '1.0');
  assert.equal(JSON.parse(singleJson).scope.sourceType, 'synthetic');
  assert.equal(JSON.parse(compareJson).kind, 'comparison');
  assert.equal(JSON.parse(compareJson).scope.sourceType, 'synthetic');
  assert.equal(JSON.parse(compareJson).comparison.rows.length, 1);
  assert.equal(JSON.parse(compareJson).comparison.rows[0].category, 'recovered');
  for (const text of [singleJson, singleMd, compareJson, compareMd]) {
    for (const bad of [
      sentinel, 'SENTINEL_TASK_01', 'SENTINEL_TEST_01', 'SENTINEL_FAIL_01',
      'SENTINEL_LOG_01', 'SENTINEL_LOG_02', 'SENTINEL_TAG', 'SENTINEL/path',
      'SENTINEL/location', rawHtml, rawLink, 'https://evil.example', 'evil.example',
      'src/', '.ts:', '<img', '<script', '](http'
    ]) {
      assert.equal(text.includes(bad), false, '报告泄漏原始字段或恶意文本：' + bad);
    }
  }
  assert.match(singleMd, /任务-01/);
  assert.match(singleMd, /失败-01-01/);
  assert.match(singleMd, /日志-002/);
  assert.equal(single.timeline.every((item) => /^(事件|采样|任务|测试|失败|日志)-/.test(item.taskAlias || item.testAlias || item.failureAlias || item.logAlias || item.sampleAlias || item.alias)), true);
  assert.equal(single.evidence.tasks.every((item) => item.alias.startsWith('任务-')), true);
  assert.equal(single.evidence.samples.every((item) => item.alias.startsWith('采样-')), true);
  assert.equal(single.evidence.logs.every((item) => item.alias.startsWith('日志-')), true);
  assert.equal(single.suggestions.every((item) => Array.isArray(item.basedOn) && item.basedOn.length > 0), true);
  assert.equal(single.conclusions.every((item) => Array.isArray(item.evidenceRefs) && item.confidence && item.title && item.detail), true);
  assert.equal(single.confidence.boundary.includes('不推断根因'), true);
  assert.equal(single.dataLimits.some((item) => item.code === 'causal-boundary'), true);
  assert.equal(JSON.stringify(single), JSON.stringify(core.buildW06SingleReport(baseline, {})));
  assert.equal(core.serializeW06ReportJson(single), core.serializeW06ReportJson(core.buildW06SingleReport(baseline, {})));
  assert.equal(core.renderW06Markdown(single), core.renderW06Markdown(core.buildW06SingleReport(baseline, {})));
  assert.deepEqual(JSON.parse(JSON.stringify(core.getW06ReportFileNames('single'))), {
    markdown: 'w06-single-diagnosis.redacted.md',
    json: 'w06-single-diagnosis.redacted.json'
  });
  assert.deepEqual(JSON.parse(JSON.stringify(core.getW06ReportFileNames('comparison'))), {
    markdown: 'w06-comparison-diagnosis.redacted.md',
    json: 'w06-comparison-diagnosis.redacted.json'
  });
  assert.equal(core.getW06ReportFileNames('comparison').markdown.includes(sentinel), false);
});

test('W06 监控快照：下采样边界不确定、均值非全程、中性峰值阈值状态、元数据异常/日志截断与不完整/暂停限制', () => {
  const base = Date.parse('2026-12-16T15:00:00.000Z');
  const downSamples = [
    { at: new Date(base).toISOString(), cpuPct: 10, memoryMB: 60 },
    { at: new Date(base + 60000).toISOString(), cpuPct: 12, memoryMB: 70 },
    { at: new Date(base + 120000).toISOString(), cpuPct: 0.2, memoryMB: 327.06 },
    { at: new Date(base + 180000).toISOString(), cpuPct: 0.3, memoryMB: 300 },
    { at: new Date(base + 240000).toISOString(), cpuPct: 0.4, memoryMB: 290 }
  ];
  const down = makeMonitor({
    samples: downSamples,
    rawCount: 1799,
    anomalyCount: 1,
    warnCount: 1,
    warnAt: new Date(base + 120000).toISOString(),
    warnMessage: 'W05 原始异常段摘要 SENTINEL_WARN_RAW',
    startedAt: new Date(base).toISOString(),
    endedAt: new Date(base + 300000).toISOString(),
    durationMs: 300000,
    title: 'W05 SENTINEL_MONITOR_TITLE',
    taskTitle: 'W05 SENTINEL_TASK_TITLE',
    note: 'W05 SENTINEL_NOTE'
  });
  const model = core.buildW06DebugModel(down);
  const anomalyEvents = model.events.filter((event) => event.category === 'resource_anomaly');
  assert.equal(anomalyEvents.length, 1);
  assert.equal(anomalyEvents[0].isAnomaly, true);
  assert.equal(anomalyEvents[0].resourceInfo, undefined);
  assert.match(anomalyEvents[0].description, /下采样/);
  assert.match(anomalyEvents[0].description, /3\/5/);
  assert.match(anomalyEvents[0].description, /边界不确定/);
  assert.equal(model.resourceInfo.clusters[0].boundaryCertain, false);
  assert.equal(model.resourceInfo.clusters[0].hitCount, 3);
  assert.equal(model.resourceInfo.gaps.length, 0);
  assert.equal(model.resourceInfo.gapAssessment, 'downsampled-unavailable');
  assert.match(model.resourceInfo.gapNote, /无法据此判断原始采样缺口/);
  const peaks = model.events.filter((event) => event.category === 'resource_peak');
  assert.equal(peaks.length, 2);
  for (const peak of peaks) {
    assert.equal(peak.isPeak, true);
    assert.equal(peak.categoryLabel, '资源峰值');
    assert.equal(peak.description.includes('非异常'), false);
  }
  const cpuPeakEvent = peaks.find((peak) => peak.metric === 'cpu');
  const memPeakEvent = peaks.find((peak) => peak.metric === 'memory');
  assert.equal(cpuPeakEvent.thresholdStatus, 'below');
  assert.equal(cpuPeakEvent.thresholdHit, false);
  assert.equal(cpuPeakEvent.isAnomaly, false);
  assert.match(cpuPeakEvent.description, /资源峰值/);
  assert.match(cpuPeakEvent.description, /未命中阈值/);
  assert.equal(memPeakEvent.thresholdStatus, 'hit');
  assert.equal(memPeakEvent.thresholdHit, true);
  assert.equal(memPeakEvent.isAnomaly, true);
  assert.match(memPeakEvent.description, /资源峰值/);
  assert.match(memPeakEvent.description, /命中阈值/);
  assert.match(memPeakEvent.description, /另见资源阈值命中事件/);
  const report = core.buildW06SingleReport(down, { selectedEventAlias: anomalyEvents[0].alias });
  assert.equal(report.resources.downsampled, true);
  assert.equal(report.resources.meanScope, 'snapshot-downsampled');
  assert.equal(report.resources.snapshotThresholdHitCount, 3);
  assert.equal(report.resources.peaks.cpu.thresholdStatus, 'below');
  assert.equal(report.resources.peaks.memory.thresholdStatus, 'hit');
  assert.equal(report.resources.peaks.memory.thresholdHit, true);
  assert.equal(report.focus.event.ref, anomalyEvents[0].alias);
  assert.equal(report.dataLimits.some((item) => item.code === 'downsampled'), true);
  assert.equal(report.dataLimits.some((item) => item.text.includes('1799') && item.text.includes('5')), true);
  const anomalyConclusion = report.conclusions.find((item) => item.title.includes('快照样本命中资源阈值'));
  assert.ok(anomalyConclusion);
  const peakSampleAlias = report.resources.peaks.memory.sampleAlias;
  assert.equal(anomalyConclusion.evidenceRefs.includes(peakSampleAlias), true);
  assert.equal(report.resources.anomalyClusters[0].sampleRefs[0], peakSampleAlias);
  assert.equal(report.conclusions[0].title, anomalyConclusion.title);
  assert.equal(report.conclusions[0].severity, 'warning');
  assert.equal(report.conclusions[report.conclusions.length - 1].severity, 'ok');
  const peakConclusion = report.conclusions.find((item) => item.title.includes('资源峰值详情'));
  assert.ok(peakConclusion);
  assert.match(peakConclusion.detail, /命中阈值/);
  assert.match(peakConclusion.detail, /未命中阈值/);
  assert.equal(peakConclusion.evidenceRefs.includes(memPeakEvent.alias), true);
  assert.equal(peakConclusion.evidenceRefs.includes(peakSampleAlias), true);
  assert.match(anomalyConclusion.detail, /下采样/);
  assert.match(anomalyConclusion.detail, /不是全程真均值/);
  assert.match(anomalyConclusion.detail, /无法精确确定/);
  const markdown = core.renderW06Markdown(report);
  const json = core.serializeW06ReportJson(report);
  for (const text of [markdown, json]) {
    assert.equal(text.includes('SENTINEL_WARN_RAW'), false);
    assert.equal(text.includes('SENTINEL_MONITOR_TITLE'), false);
    assert.equal(text.includes('SENTINEL_TASK_TITLE'), false);
    assert.equal(text.includes('SENTINEL_NOTE'), false);
    assert.equal(text.includes('W-MONITOR'), false);
    assert.equal(text.includes('非异常'), false);
    assert.equal(text.includes('峰值≠异常'), false);
  }
  assert.match(markdown, /CPU 峰值：12% @ .*：该指标未命中阈值/);
  assert.match(markdown, /内存峰值：327\.06 MB @ .*：该指标命中阈值/);

  // 下采样但快照样本没有命中阈值且元数据 0 段：不能把快照未命中当完整会话结论。
  const clean = makeMonitor({
    samples: [
      { at: new Date(base).toISOString(), cpuPct: 10, memoryMB: 60 },
      { at: new Date(base + 1000).toISOString(), cpuPct: 20, memoryMB: 68.8 }
    ],
    rawCount: 1799,
    anomalyCount: 0
  });
  const cleanModel = core.buildW06DebugModel(clean);
  assert.equal(cleanModel.events.some((event) => event.category === 'resource_anomaly'), false);
  const cleanReport = core.buildW06SingleReport(clean, {});
  assert.equal(cleanReport.resources.snapshotThresholdHitCount, 0);
  const zeroConclusion = cleanReport.conclusions.find((item) => item.title === '快照样本未命中资源阈值');
  assert.ok(zeroConclusion);
  assert.match(zeroConclusion.detail, /下采样/);
  assert.match(zeroConclusion.detail, /不能替代完整原始样本/);
  assert.equal(cleanReport.conclusions.some((item) => item.title.includes('资源采样峰值（普通峰值不等于异常）')), false);
  assert.equal(cleanReport.conclusions.some((item) => item.title === '资源峰值：均未命中当前阈值'), true);
  assert.equal(cleanModel.events.filter((event) => event.category === 'resource_peak').every((event) =>
    event.thresholdStatus === 'below' && event.thresholdHit === false && event.isAnomaly === false), true);

  // 元数据记录异常但快照样本未命中：显式标记无法确定边界与日志可能截断。
  const metadataOnly = makeMonitor({
    samples: [
      { at: new Date(base).toISOString(), cpuPct: 10, memoryMB: 60 },
      { at: new Date(base + 1000).toISOString(), cpuPct: 12, memoryMB: 65 }
    ],
    rawCount: 500,
    anomalyCount: 2,
    warnCount: 0
  });
  const metadataModel = core.buildW06DebugModel(metadataOnly);
  const metadataEvent = metadataModel.events.find((event) => event.category === 'resource_anomaly');
  assert.ok(metadataEvent);
  assert.match(metadataEvent.description, /监控元数据记录 2 段异常/);
  assert.match(metadataEvent.description, /无法由快照确定/);
  assert.equal(metadataModel.dataLimits.some((item) => item.code === 'anomaly-log-truncated'), true);
  const metadataReport = core.buildW06SingleReport(metadataOnly, {});
  assert.equal(metadataReport.dataLimits.some((item) => item.code === 'anomaly-log-truncated'), true);
  assert.equal(metadataReport.conclusions.some((item) => item.title === '日志可能已截断'), true);

  // 非下采样连续命中：边界确定；采样缺口可检测；详情显示缺口。
  const continuous = makeMonitor({
    samples: [
      { at: new Date(base).toISOString(), cpuPct: 10, memoryMB: 60 },
      { at: new Date(base + 1000).toISOString(), cpuPct: 75, memoryMB: 80 },
      { at: new Date(base + 2000).toISOString(), cpuPct: 80, memoryMB: 90 },
      { at: new Date(base + 5000).toISOString(), cpuPct: 15, memoryMB: 70 }
    ],
    rawCount: 4,
    anomalyCount: 1,
    warnCount: 1,
    warnAt: new Date(base + 2000).toISOString(),
    intervalMs: 1000,
    startedAt: new Date(base).toISOString(),
    endedAt: new Date(base + 5000).toISOString(),
    durationMs: 5000
  });
  const contiguousModel = core.buildW06DebugModel(continuous);
  const contiguousCluster = contiguousModel.resourceInfo.clusters[0];
  assert.equal(contiguousCluster.downsampled, false);
  assert.equal(contiguousCluster.boundaryCertain, true);
  assert.equal(contiguousCluster.hitCount, 2);
  assert.equal(contiguousCluster.startAt, new Date(base + 1000).toISOString());
  assert.equal(contiguousCluster.endAt, new Date(base + 2000).toISOString());
  assert.equal(contiguousModel.dataLimits.some((item) => item.code === 'downsampled'), false);
  assert.equal(contiguousModel.resourceInfo.gaps.length, 1);
  assert.equal(contiguousModel.resourceInfo.gaps[0].gapMs, 3000);
  assert.equal(contiguousModel.resourceInfo.gaps[0].missingEstimate, 2);
  const gapEvent = contiguousModel.events.find((event) => event.category === 'resource_peak' && event.metric === 'cpu');
  assert.equal(gapEvent.thresholdStatus, 'hit');
  assert.equal(gapEvent.thresholdHit, true);
  assert.equal(gapEvent.isAnomaly, true);
  const gapDetail = core.getW06EventDetail(continuous, gapEvent.alias, contiguousModel);
  assert.equal(gapDetail.containingGap !== null, true);
  const contiguousReport = core.buildW06SingleReport(continuous, { selectedEventAlias: gapEvent.alias });
  assert.equal(contiguousReport.resources.gaps.length, 1);
  assert.equal(contiguousReport.dataLimits.some((item) => item.code === 'sample-gaps'), true);
  assert.equal(contiguousReport.focus.gapInfo.containingGap.missingEstimate, 2);
  assert.equal(contiguousReport.conclusions.some((item) => item.title.includes('检测到 1 处采样时间缺口')), true);

  // 不完整 + 暂停监控：显式限制，不判完整会话。
  const incomplete = makeMonitor({
    samples: [
      { at: new Date(base).toISOString(), cpuPct: 10, memoryMB: 60 },
      { at: new Date(base + 1000).toISOString(), cpuPct: 15, memoryMB: 65 }
    ],
    rawCount: 2,
    status: 'interrupted',
    complete: false,
    pauseCount: 2,
    anomalyCount: 0
  });
  const incompleteModel = core.buildW06DebugModel(incomplete);
  const monitorEvent = incompleteModel.events.find((event) => event.category === 'monitor_state');
  assert.ok(monitorEvent);
  assert.match(monitorEvent.description, /不完整/);
  assert.match(monitorEvent.description, /暂停 2 次/);
  assert.equal(incompleteModel.dataLimits.some((item) => item.code === 'incomplete-monitor'), true);
  assert.equal(incompleteModel.dataLimits.some((item) => item.code === 'paused-monitor'), true);
  const incompleteReport = core.buildW06SingleReport(incomplete, {});
  assert.equal(incompleteReport.conclusions.some((item) => item.title.includes('监控会话不完整或含暂停')), true);
  assert.equal(incompleteReport.confidence.level, 'low');
  assert.match(incompleteReport.confidence.boundary, /仅覆盖已记录片段/);

  // 240 条日志上限与空/单点采样限制。
  const manyLogs = clone(makeTimeLineDataset());
  manyLogs.tasks.forEach((task) => { delete task.sourceLine; });
  manyLogs.logs = [];
  for (let i = 0; i < 239; i += 1) {
    manyLogs.logs.push({
      id: 'L-MANY-' + i, taskId: 'T-ALPHA', testId: null,
      at: new Date(base + i * 1000).toISOString(), level: 'info', message: '日志 ' + i, location: null
    });
  }
  manyLogs.logs.push({
    id: 'L-ERR', taskId: 'T-ALPHA', testId: 'T-FAIL',
    at: new Date(base + 240000).toISOString(), level: 'error', message: '末尾错误', location: null
  });
  manyLogs.resources.samples = [];
  manyLogs.logs = manyLogs.logs.slice(0, 240);
  const manyValid = validate(manyLogs);
  const manyModel = core.buildW06DebugModel(manyValid);
  assert.equal(manyModel.dataLimits.some((item) => item.code === 'log-limit'), true);
  assert.equal(manyModel.dataLimits.some((item) => item.code === 'missing-samples'), true);
  const manyReport = core.buildW06SingleReport(manyValid, {});
  assert.equal(manyReport.conclusions.some((item) => item.title === '日志可能已截断'), true);
  assert.equal(manyReport.conclusions.some((item) => item.title === '缺少资源采样'), true);
  assert.equal(manyReport.suggestions.some((item) => item.text.includes('补充包含 CPU/RSS 采样')), true);

  const singleSample = makeMonitor({
    samples: [{ at: new Date(base).toISOString(), cpuPct: 25, memoryMB: 80 }],
    rawCount: 1,
    anomalyCount: 0
  });
  const singleModel = core.buildW06DebugModel(singleSample);
  assert.equal(singleModel.dataLimits.some((item) => item.code === 'single-sample'), true);
  const singlePeaks = singleModel.events.filter((event) => event.category === 'resource_peak');
  assert.equal(singlePeaks.length, 2);
  assert.equal(singlePeaks[0].atMs, singlePeaks[1].atMs);
  assert.equal(singlePeaks[0].sameTimeCount, 2);
  assert.equal(singlePeaks.every((event) => event.thresholdStatus === 'below' && event.isAnomaly === false), true);
  assert.equal(singleModel.resourceInfo.gaps.length, 0);
  assert.match(singleModel.resourceInfo.gapNote, /仅有 1 个采样点/);

  const empty = validate({
    schemaVersion: '1.0',
    meta: { title: '空快照', source: 'synthetic', generatedAt: '2026-12-16T00:00:00Z', timezone: 'UTC', note: '空数据' },
    tasks: [], logs: [], resources: { samples: [] }
  });
  const emptyModel = core.buildW06DebugModel(empty);
  assert.equal(emptyModel.events.length, 0);
  const emptyReport = core.buildW06SingleReport(empty, {});
  assert.equal(emptyReport.timeline.length, 0);
  assert.equal(emptyReport.dataLimits.some((item) => item.code === 'no-logs'), true);
  assert.equal(emptyReport.dataLimits.some((item) => item.code === 'missing-samples'), true);
  assert.equal(emptyReport.conclusions.some((item) => item.title.includes('缺少资源采样')), true);
  assert.equal(emptyReport.suggestions.length > 0, true);
});

test('W06 兼容 W04 采集回执：来源/快照类型、无阈值仅峰值、隐私字段与警告事件', () => {
  const dataset = makeCollectionDataset();
  const model = core.buildW06DebugModel(dataset);
  assert.equal(model.kind, 'w04-collection');
  assert.equal(model.sourceType, 'redacted-local');
  assert.equal(model.events.some((event) => event.category === 'warn_log'), true);
  assert.equal(model.events.some((event) => event.category === 'resource_peak'), true);
  assert.equal(model.events.some((event) => event.category === 'resource_anomaly'), false);
  const report = core.buildW06SingleReport(dataset, { selectedEventAlias: model.events[0].alias });
  assert.equal(report.scope.snapshotKind, 'w04-collection');
  assert.equal(report.scope.sourceType, 'redacted-local');
  assert.equal(report.resources.thresholds, null);
  assert.equal(report.resources.monitor, null);
  assert.equal(report.resources.collection.kind, 'w04-collection');
  assert.equal(report.conclusions.some((item) => item.title === '资源峰值：未设阈值，仅展示峰值'), true);
  const peakEvent = model.events.find((event) => event.category === 'resource_peak');
  assert.equal(peakEvent.thresholdStatus, 'not-configured');
  assert.equal(peakEvent.thresholdHit, null);
  assert.equal(peakEvent.isAnomaly, false);
  assert.match(peakEvent.description, /资源峰值/);
  assert.match(peakEvent.description, /未设阈值/);
  assert.equal(report.resources.peaks.cpu.thresholdStatus, 'not-configured');
  assert.equal(report.dataLimits.some((item) => item.code === 'w04-collection'), true);
  const markdown = core.renderW06Markdown(report);
  const json = core.serializeW06ReportJson(report);
  assert.equal(markdown.includes('非异常'), false);
  assert.match(markdown, /未设阈值，仅展示峰值/);
  assert.equal(json.includes('峰值（非异常）'), false);
  for (const text of [markdown, json]) {
    assert.equal(text.includes('W-UNIT-01'), false);
    assert.equal(text.includes('W 单测任务'), false);
    assert.equal(text.includes('W04 采集原始警告'), false);
    assert.equal(text.includes('src/w04.ts'), false);
    assert.equal(text.includes('w04-collector'), false);
    assert.equal(text.includes('W-UNIT'), false);
  }
});

test('W06 对比报告：新增失败/恢复/耗时变化、当前规则与阈值、资源可比性、监控会话时长排除与隐私', () => {
  const base = {
    schemaVersion: '1.0',
    meta: {
      title: 'SENTINEL_BASE_TITLE', source: 'synthetic', generatedAt: '2026-12-16T01:10:00Z',
      timezone: 'UTC', note: 'SENTINEL_BASE_NOTE'
    },
    tasks: [
      {
        id: 'SENTINEL_TASK_COMMON', line: 'A', title: 'SENTINEL_COMMON_TITLE', status: 'failed',
        updatedAt: '2026-12-16T01:05:00Z', summary: 'SENTINEL_BASE_SUMMARY', tags: [],
        tests: [
          { id: 'SENTINEL_TEST_SLOW', name: 'SENTINEL_SLOW_NAME', status: 'passed', durationMs: 1000, summary: 's' },
          { id: 'SENTINEL_TEST_REC', name: 'SENTINEL_REC_NAME', status: 'failed', durationMs: 500, summary: 's' },
          { id: 'SENTINEL_TEST_SAME', name: 'SENTINEL_SAME_NAME', status: 'passed', durationMs: 100, summary: 's' }
        ],
        failures: [
          { id: 'SENTINEL_FAIL_BASE_REC', testId: 'SENTINEL_TEST_REC', logId: 'SENTINEL_LOG_BASE_REC', location: 'SENTINEL/base/path.ts:1:1', reason: 'SENTINEL_BASE_REASON' }
        ]
      },
      {
        id: 'SENTINEL_TASK_MISSING', line: 'R', title: 'SENTINEL_MISSING_TITLE', status: 'passed',
        updatedAt: '2026-12-16T01:05:00Z', summary: 's', tags: [],
        tests: [{ id: 'SENTINEL_TEST_MISSING', name: 'SENTINEL_MISSING_TEST', status: 'passed', durationMs: 50, summary: 's' }],
        failures: []
      }
    ],
    logs: [
      { id: 'SENTINEL_LOG_BASE_REC', taskId: 'SENTINEL_TASK_COMMON', testId: 'SENTINEL_TEST_REC', at: '2026-12-16T01:01:00Z', level: 'error', message: 'SENTINEL_BASE_LOG_MESSAGE', location: 'SENTINEL/base/log.ts:1:1' },
      { id: 'SENTINEL_LOG_BASE_INFO', taskId: 'SENTINEL_TASK_COMMON', testId: null, at: '2026-12-16T01:00:00Z', level: 'info', message: 'SENTINEL_BASE_INFO', location: null }
    ],
    resources: {
      samples: [
        { at: '2026-12-16T01:00:00Z', cpuPct: 10, memoryMB: 100 },
        { at: '2026-12-16T01:01:00Z', cpuPct: 20, memoryMB: 110 },
        { at: '2026-12-16T01:02:00Z', cpuPct: 30, memoryMB: 120 },
        { at: '2026-12-16T01:03:00Z', cpuPct: 40, memoryMB: 115 }
      ]
    }
  };
  const cand = clone(base);
  cand.meta.title = 'SENTINEL_CAND_TITLE';
  cand.meta.note = 'SENTINEL_CAND_NOTE';
  cand.meta.generatedAt = '2026-12-16T02:10:00Z';
  cand.tasks[0].title = 'SENTINEL_CAND_COMMON_TITLE';
  cand.tasks[0].status = 'failed';
  cand.tasks[0].updatedAt = '2026-12-16T02:00:00Z';
  cand.tasks[0].tests[0].durationMs = 1500;
  cand.tasks[0].tests[1].status = 'passed';
  cand.tasks[0].tests[2].status = 'failed';
  cand.tasks[0].failures = [
    { id: 'SENTINEL_FAIL_CAND_SAME', testId: 'SENTINEL_TEST_SAME', logId: 'SENTINEL_LOG_CAND_SAME', location: 'SENTINEL/cand/path.ts:2:2', reason: 'SENTINEL_CAND_REASON' }
  ];
  cand.tasks.splice(1, 1);
  cand.tasks.push({
    id: 'SENTINEL_TASK_ADDED', line: 'H', title: 'SENTINEL_ADDED_TITLE', status: 'passed',
    updatedAt: '2026-12-16T02:00:00Z', summary: 's', tags: [],
    tests: [{ id: 'SENTINEL_TEST_ADDED', name: 'SENTINEL_ADDED_TEST', status: 'passed', durationMs: 80, summary: 's' }],
    failures: []
  });
  cand.logs = [
    { id: 'SENTINEL_LOG_CAND_SAME', taskId: 'SENTINEL_TASK_COMMON', testId: 'SENTINEL_TEST_SAME', at: '2026-12-16T02:01:00Z', level: 'error', message: 'SENTINEL_CAND_LOG_MESSAGE', location: 'SENTINEL/cand/log.ts:2:2' },
    { id: 'SENTINEL_LOG_CAND_INFO', taskId: 'SENTINEL_TASK_COMMON', testId: null, at: '2026-12-16T02:00:00Z', level: 'info', message: 'SENTINEL_CAND_INFO', location: null }
  ];
  cand.resources.samples = [
    { at: '2026-12-16T01:00:00Z', cpuPct: 30, memoryMB: 140 },
    { at: '2026-12-16T01:01:00Z', cpuPct: 40, memoryMB: 150 },
    { at: '2026-12-16T01:02:00Z', cpuPct: 50, memoryMB: 160 },
    { at: '2026-12-16T01:03:00Z', cpuPct: 60, memoryMB: 155 }
  ];
  const baseline = validate(base);
  const candidate = validate(cand);
  const report = core.buildW06ComparisonReport(baseline, candidate, {
    baselineAlias: '运行-03', candidateAlias: '运行-01', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(report.kind, 'comparison');
  assert.equal(report.scope.comparison.baselineAlias, '运行-03');
  assert.equal(report.scope.comparison.candidateAlias, '运行-01');
  assert.equal(report.comparison.counts.new_failed, 1);
  assert.equal(report.comparison.counts.slower, 1);
  assert.equal(report.comparison.counts.recovered, 1);
  assert.equal(report.comparison.counts.added, 1);
  assert.equal(report.comparison.counts.missing, 1);
  assert.equal(report.comparison.counts.total, 5);
  assert.equal(report.comparison.counts.regressions, 2);
  assert.deepEqual(JSON.parse(JSON.stringify(report.comparison.rules)), {
    durationSlowerPct: 20, durationSlowerAbsMs: 50,
    cpuAvgDeltaPp: 8, cpuPeakDeltaPp: 10, memoryPeakPct: 15
  });
  assert.equal(report.resources.comparable, true);
  assert.equal(report.resources.anyAbnormal, true);
  assert.equal(report.resources.cpuAvgAbnormal, true);
  assert.equal(report.resources.cpuPeakAbnormal, true);
  assert.equal(report.resources.memoryPeakAbnormal, true);
  assert.equal(report.resources.evaluation.status, 'evaluated-abnormal');
  assert.equal(report.resources.evaluation.verdict, 'abnormal');
  assert.equal(report.resources.evaluation.evaluated, true);
  assert.equal(report.resources.evaluation.abnormal, true);
  assert.equal(report.resources.reviewReasons.length, 0);
  assert.equal(report.resources.mismatchReasons.length, 0);
  assert.equal(report.resources.comparisons.cpuAvg.evaluation.status, 'evaluated-abnormal');
  assert.equal(report.resources.comparisons.memoryPeak.evaluation.status, 'evaluated-abnormal');
  assert.equal(report.resources.cpuAvgDeltaPp, 20);
  assert.equal(report.resources.cpuPeakDeltaPp, 20);
  assert.equal(report.resources.memoryPeakDeltaMB, 40);
  assert.equal(report.conclusions.some((item) => item.title.includes('退化')), true);
  assert.equal(report.conclusions.some((item) => item.title.includes('恢复')), true);
  assert.equal(report.conclusions.some((item) => item.title.includes('资源变化达到当前对比规则阈值')), true);
  assert.equal(report.conclusions[0].severity, 'error');
  assert.equal(report.conclusions.some((item) => item.title.includes('资源变化达到当前对比规则阈值') &&
    item.severity === 'warning'), true);
  assert.equal(report.conclusions.findIndex((item) => item.severity === 'warning') <
    report.conclusions.findIndex((item) => item.title.includes('发现 1 项恢复')), true);
  assert.equal(report.suggestions.length >= 3, true);
  const slowerRow = report.comparison.rows.find((row) => row.category === 'slower');
  assert.ok(slowerRow);
  assert.equal(slowerRow.durationEvaluation.status, 'evaluated-abnormal');
  assert.equal(slowerRow.durationEvaluation.code, 'slower');
  assert.equal(slowerRow.durationDeltaPctApplicable, true);
  assert.match(slowerRow.interpretation, /达到当前规则阈值/);
  const newFailedRow = report.comparison.rows.find((row) => row.category === 'new_failed');
  assert.ok(newFailedRow);
  assert.equal(newFailedRow.candidate.statusLabel, '失败');
  assert.equal(newFailedRow.candidate.failureAlias !== null, true);
  const recoveredRow = report.comparison.rows.find((row) => row.category === 'recovered');
  assert.ok(recoveredRow);
  assert.equal(recoveredRow.baseline.failureAlias !== null, true);

  const md = core.renderW06Markdown(report);
  const json = core.serializeW06ReportJson(report);
  for (const text of [md, json]) {
    for (const bad of [
      'SENTINEL', 'SENTINEL_TASK_COMMON', 'SENTINEL_TEST_SLOW', 'SENTINEL_FAIL_BASE_REC',
      'SENTINEL_LOG_BASE_REC', 'SENTINEL_COMMON_TITLE', 'SENTINEL_BASE_LOG_MESSAGE',
      'SENTINEL_BASE_TITLE', 'SENTINEL_CAND_TITLE', 'SENTINEL/cand', '.ts:', 'https://'
    ]) {
      assert.equal(text.includes(bad), false, '对比报告泄漏：' + bad);
    }
  }
  assert.match(md, /对比项-001/);
  assert.match(md, /运行-03/);
  assert.match(md, /耗时相对增幅规则/);
  assert.match(md, /资源变化与可比性/);

  // 当前规则变化立即反映到报告分类与资源异常判定。
  const relaxedRules = {
    durationSlowerPct: 1000, durationSlowerAbsMs: 1000000,
    cpuAvgDeltaPp: 100, cpuPeakDeltaPp: 100, memoryPeakPct: 1000
  };
  const strictReport = core.buildW06ComparisonReport(baseline, candidate, {
    baselineAlias: '运行-03', candidateAlias: '运行-01', rules: relaxedRules
  });
  assert.equal(strictReport.comparison.counts.slower, 0);
  assert.equal(strictReport.comparison.counts.unchanged, 1);
  assert.equal(strictReport.comparison.counts.regressions, 1);
  assert.equal(strictReport.resources.anyAbnormal, false);
  assert.equal(strictReport.resources.comparable, true);
  assert.equal(strictReport.resources.evaluation.status, 'evaluated-normal');
  assert.equal(strictReport.resources.evaluation.verdict, 'normal');
  assert.equal(strictReport.conclusions.some((item) => item.title.includes('资源变化未达到当前规则阈值')), true);
  assert.equal(strictReport.comparison.rules.durationSlowerPct, 1000);
  assert.match(core.renderW06Markdown(strictReport), /耗时相对增幅规则：≥ 1000%/);

  // 采样条件不一致：不可比，只展示差值，不作资源异常判定。
  const nonComparableRaw = clone(cand);
  nonComparableRaw.resources.samples[1].at = '2026-12-16T01:01:05Z';
  nonComparableRaw.resources.samples[3].at = '2026-12-16T01:03:05Z';
  const nonComparable = validate(nonComparableRaw);
  const ncReport = core.buildW06ComparisonReport(baseline, nonComparable, {
    baselineAlias: '运行-03', candidateAlias: '运行-01', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(ncReport.resources.comparable, false);
  assert.equal(ncReport.resources.anyAbnormal, null);
  assert.equal(ncReport.resources.cpuAvgAbnormal, null);
  assert.equal(ncReport.resources.cpuPeakAbnormal, null);
  assert.equal(ncReport.resources.memoryPeakAbnormal, null);
  assert.equal(ncReport.resources.evaluation.evaluated, false);
  assert.equal(ncReport.resources.evaluation.status, 'not-evaluated');
  assert.equal(ncReport.resources.evaluation.verdict, 'not-evaluated');
  assert.equal(ncReport.resources.evaluation.reasonCode, 'not-comparable');
  assert.equal(ncReport.resources.evaluation.abnormal, null);
  assert.equal(ncReport.resources.comparisons.cpuAvg.evaluation.status, 'not-evaluated');
  assert.equal(ncReport.resources.comparisons.cpuAvg.evaluation.abnormal, null);
  assert.equal(ncReport.resources.comparisons.memoryPeak.evaluation.abnormal, null);
  const ncSpanReason = ncReport.resources.reviewReasons.find((item) => item.code === 'sample-span-different');
  assert.ok(ncSpanReason);
  assert.match(ncSpanReason.text, /180000 ms/);
  assert.match(ncSpanReason.text, /185000 ms/);
  assert.match(ncSpanReason.text, /5000 ms/);
  const ncOffsetReason = ncReport.resources.reviewReasons.find((item) => item.code === 'relative-offsets-different');
  assert.ok(ncOffsetReason);
  assert.match(ncOffsetReason.text, /60000 ms/);
  assert.match(ncOffsetReason.text, /65000 ms/);
  assert.equal(ncReport.resources.reviewReasons.some((item) => item.text.includes('30 分 vs 30 分')), false);
  assert.equal(JSON.stringify(ncReport.resources.mismatchReasons),
    JSON.stringify(ncReport.resources.reviewReasons.map((item) => item.text)));
  assert.equal(ncReport.dataLimits.some((item) => item.code === 'resources-not-comparable'), true);
  assert.equal(ncReport.conclusions.some((item) => item.title.includes('资源口径不可比')), true);
  assert.equal(ncReport.conclusions.findIndex((item) => item.title.includes('资源口径不可比')) <
    ncReport.conclusions.findIndex((item) => item.title.includes('发现 1 项恢复')), true);
  assert.equal(ncReport.suggestions.some((item) => item.text.includes('先统一采样口径')), true);
  const ncMd = core.renderW06Markdown(ncReport);
  const ncJson = core.serializeW06ReportJson(ncReport);
  assert.match(ncMd, /资源可比性：不可比/);
  assert.match(ncMd, /资源评估状态：未判定（资源口径不可比）/);
  assert.match(ncMd, /规则判定：未判定（资源口径不可比）/);
  assert.equal(ncMd.includes('达到规则：否'), false);
  assert.equal(ncJson.includes('达到规则：否'), false);

  // 无采样：明确未判定（缺少资源采样），不混同于“未达到规则”。
  const noSamplesRaw = clone(base);
  noSamplesRaw.resources.samples = [];
  const noSamples = validate(noSamplesRaw);
  const noSamplesReport = core.buildW06ComparisonReport(noSamples, noSamples, {
    baselineAlias: '运行-01', candidateAlias: '运行-01', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(noSamplesReport.resources.comparable, false);
  assert.equal(noSamplesReport.resources.hasBothSamples, false);
  assert.equal(noSamplesReport.resources.anyAbnormal, null);
  assert.equal(noSamplesReport.resources.evaluation.status, 'not-evaluated');
  assert.equal(noSamplesReport.resources.evaluation.reasonCode, 'missing-samples');
  assert.equal(noSamplesReport.resources.reviewReasons.some((item) => item.code === 'both-no-samples'), true);
  assert.equal(noSamplesReport.conclusions.some((item) => item.title.includes('资源采样不足')), true);
  const noSamplesMd = core.renderW06Markdown(noSamplesReport);
  assert.match(noSamplesMd, /未判定（缺少资源采样）/);
  assert.equal(noSamplesMd.includes('达到规则：否'), false);

  // 零分母：可比采样但基线内存峰值为 0 -> 内存相对项不适用，而非判定未超阈值。
  const zeroBaseRaw = clone(base);
  zeroBaseRaw.resources.samples.forEach((sample) => { sample.memoryMB = 0; });
  const zeroCandRaw = clone(base);
  zeroCandRaw.resources.samples.forEach((sample) => { sample.memoryMB = 20; });
  const zeroReport = core.buildW06ComparisonReport(validate(zeroBaseRaw), validate(zeroCandRaw), {
    baselineAlias: '运行-01', candidateAlias: '运行-02', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(zeroReport.resources.comparable, true);
  assert.equal(zeroReport.resources.memoryRelativeApplicable, false);
  assert.equal(zeroReport.resources.memoryPeakDeltaPct, null);
  assert.equal(zeroReport.resources.memoryPeakAbnormal, null);
  assert.equal(zeroReport.resources.anyAbnormal, false);
  assert.equal(zeroReport.resources.evaluation.status, 'evaluated-normal');
  assert.equal(zeroReport.resources.evaluation.label.includes('内存相对项不适用'), true);
  assert.equal(zeroReport.resources.comparisons.memoryPeak.evaluation.status, 'not-applicable');
  assert.match(zeroReport.resources.comparisons.memoryPeak.evaluation.label, /基线内存峰值为 0，零分母不计算相对变化，未判定/);
  assert.equal(zeroReport.resources.comparisons.memoryPeak.evaluation.applicable, false);
  assert.equal(zeroReport.resources.comparisons.memoryPeak.evaluation.evaluated, false);
  assert.equal(zeroReport.conclusions.some((item) => item.title.includes('内存峰值相对变化不适用')), true);
  const zeroMd = core.renderW06Markdown(zeroReport);
  const zeroJson = core.serializeW06ReportJson(zeroReport);
  assert.match(zeroMd, /规则判定：不适用（基线内存峰值为 0，零分母不计算相对变化，未判定）/);
  assert.equal(zeroMd.includes('达到规则：否'), false);
  assert.match(zeroJson, /"status": "not-applicable"/);

  // 零基线耗时：逐项耗时相对变化不适用，不判明显变慢，也不写未达到规则。
  const zeroDurationBaseRaw = clone(base);
  zeroDurationBaseRaw.tasks[0].tests[2].durationMs = 0;
  const zeroDurationCandRaw = clone(base);
  zeroDurationCandRaw.tasks[0].tests[2].durationMs = 40;
  const zeroDurationReport = core.buildW06ComparisonReport(validate(zeroDurationBaseRaw), validate(zeroDurationCandRaw), {
    baselineAlias: '运行-01', candidateAlias: '运行-02', rules: core.DEFAULT_COMPARE_RULES
  });
  const zeroDurationRow = zeroDurationReport.comparison.rows.find((item) =>
    item.baseline && item.candidate && item.baseline.testAlias && item.baseline.status === 'passed' &&
    item.candidate.status === 'passed' && item.baseline.durationMs === 0);
  assert.ok(zeroDurationRow);
  assert.equal(zeroDurationRow.category, 'unchanged');
  assert.equal(zeroDurationRow.durationDeltaPct, null);
  assert.equal(zeroDurationRow.durationDeltaPctApplicable, false);
  assert.equal(zeroDurationRow.durationEvaluation.status, 'not-applicable');
  assert.equal(zeroDurationRow.durationEvaluation.code, 'zero-baseline-duration');
  assert.match(zeroDurationRow.interpretation, /基线耗时为 0/);
  assert.match(zeroDurationRow.interpretation, /不适用/);
  const zeroDurationMd = core.renderW06Markdown(zeroDurationReport);
  assert.match(zeroDurationMd, /相对变化不适用/);
  assert.equal(zeroDurationMd.includes('达到规则：否'), false);

  // 同一运行：差值为 0，不判回归/改善。
  const sameReport = core.buildW06ComparisonReport(baseline, baseline, {
    baselineAlias: '运行-01', candidateAlias: '运行-01', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(sameReport.comparison.sameRun, true);
  assert.equal(sameReport.comparison.counts.regressions, 0);
  assert.equal(sameReport.dataLimits.some((item) => item.code === 'same-run'), true);
  assert.equal(sameReport.conclusions.some((item) => item.title.includes('同一运行或内容一致')), true);
  assert.equal(sameReport.conclusions.find((item) => item.title.includes('同一运行或内容一致')).severity, 'info');
  assert.equal(sameReport.conclusions[sameReport.conclusions.length - 1].severity, 'ok');

  // 单份报告不得混入对比运行信息。
  const single = core.buildW06SingleReport(baseline, {});
  assert.equal(single.scope.comparison, null);
  assert.equal(single.kind, 'single');
  assert.equal(JSON.stringify(single).includes('运行-0'), false);
});

test('W06 监控对比：下采样不可比、会话时长不判变慢、统计范围/阈值/规则与因果边界', () => {
  const base = Date.parse('2026-12-16T15:00:00.000Z');
  const preSamples = [
    { at: new Date(base).toISOString(), cpuPct: 10, memoryMB: 62 },
    { at: new Date(base + 60000).toISOString(), cpuPct: 12, memoryMB: 70 },
    { at: new Date(base + 120000).toISOString(), cpuPct: 0.2, memoryMB: 327.06 },
    { at: new Date(base + 180000).toISOString(), cpuPct: 0.3, memoryMB: 300 }
  ];
  const postSamples = [
    { at: new Date(base + 3600000).toISOString(), cpuPct: 11, memoryMB: 62 },
    { at: new Date(base + 3660000).toISOString(), cpuPct: 13, memoryMB: 66 },
    { at: new Date(base + 3720000).toISOString(), cpuPct: 0.2, memoryMB: 68.8 },
    { at: new Date(base + 3780500).toISOString(), cpuPct: 0.3, memoryMB: 65 }
  ];
  const pre = makeMonitor({
    samples: preSamples,
    rawCount: 1799,
    anomalyCount: 1,
    warnCount: 1,
    warnAt: new Date(base + 120000).toISOString(),
    startedAt: new Date(base).toISOString(),
    endedAt: new Date(base + 1800000).toISOString(),
    durationMs: 1800000,
    title: 'SENTINEL_PRE_MONITOR',
    taskTitle: 'SENTINEL_PRE_TASK'
  });
  const post = makeMonitor({
    samples: postSamples,
    rawCount: 1799,
    anomalyCount: 0,
    startedAt: new Date(base + 3600000).toISOString(),
    endedAt: new Date(base + 5400000).toISOString(),
    durationMs: 1800300,
    title: 'SENTINEL_POST_MONITOR',
    taskTitle: 'SENTINEL_POST_TASK'
  });
  const report = core.buildW06ComparisonReport(pre, post, {
    baselineAlias: '运行-01', candidateAlias: '运行-02', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(report.comparison.rows.length, 1);
  const row = report.comparison.rows[0];
  assert.equal(row.category, 'unchanged');
  assert.equal(row.monitorSession, true);
  assert.equal(row.slower, false);
  assert.equal(row.durationEvaluation.status, 'not-applicable');
  assert.equal(row.durationEvaluation.code, 'monitor-session-excluded');
  assert.equal(row.durationDeltaPctApplicable, true);
  assert.match(row.interpretation, /监控会话时长仅展示/);
  assert.equal(report.comparison.counts.regressions, 0);
  assert.equal(report.comparison.counts.unchanged, 1);
  assert.equal(report.resources.comparable, false);
  assert.equal(report.resources.anyAbnormal, null);
  assert.equal(report.resources.cpuAvgAbnormal, null);
  assert.equal(report.resources.cpuPeakAbnormal, null);
  assert.equal(report.resources.memoryPeakAbnormal, null);
  assert.equal(report.resources.evaluation.status, 'not-evaluated');
  assert.equal(report.resources.evaluation.reasonCode, 'not-comparable');
  assert.equal(report.resources.evaluation.abnormal, null);
  assert.equal(report.resources.monitorScope.anyDownsampled, true);
  assert.equal(report.resources.monitorScope.anyIncomplete, false);
  assert.equal(report.resources.monitorScope.fullSessionMeansComparable, false);
  assert.equal(report.resources.mismatchReasons.some((reason) => reason.includes('保峰下采样')), true);
  const downReason = report.resources.reviewReasons.find((item) => item.code === 'monitor-downsampled');
  assert.ok(downReason);
  assert.match(downReason.text, /保峰下采样/);
  assert.match(downReason.text, /保留首尾/);
  assert.match(downReason.text, /保留首尾、全局峰值、异常端点与间隔补点/);
  assert.equal(downReason.text.includes('策略 下采样策略'), false);
  assert.equal(downReason.text.includes('preserve-first-last-peaks-gap-fill'), false);
  assert.equal(report.resources.mismatchReasons.some((reason) => reason.includes('preserve-first-last-peaks-gap-fill')), false);
  assert.equal(report.resources.mismatchReasons.some((reason) => reason.includes('策略 下采样策略')), false);
  assert.equal(report.resources.monitorScope.baseline.downsamplePolicy.includes('保峰下采样'), true);
  assert.equal(report.dataLimits.some((item) => item.code === 'downsampled-comparison'), true);
  assert.equal(report.dataLimits.some((item) => item.code === 'resources-not-comparable'), true);
  assert.equal(report.dataLimits.some((item) => item.code === 'causal-boundary'), true);
  assert.equal(report.dataLimits.some((item) => item.code === 'incomplete-monitor-comparison'), false);
  assert.equal(report.conclusions.some((item) => item.title.includes('资源口径不可比')), true);
  assert.equal(report.conclusions.some((item) => item.title === '监控会话时长仅展示'), true);
  assert.equal(report.conclusions[0].severity, 'warning');
  assert.equal(report.conclusions[0].title.includes('资源口径不可比'), true);
  assert.equal(report.conclusions[report.conclusions.length - 1].severity, 'ok');
  assert.equal(report.conclusions[report.conclusions.length - 1].title.includes('未发现新增失败'), true);
  assert.notEqual(report.confidence.level, 'high');
  assert.match(report.confidence.boundary, /下采样/);
  assert.match(report.confidence.boundary, /不作异常判定/);
  const md = core.renderW06Markdown(report);
  const json = core.serializeW06ReportJson(report);
  for (const text of [md, json]) {
    assert.equal(text.includes('SENTINEL_PRE_MONITOR'), false);
    assert.equal(text.includes('SENTINEL_PRE_TASK'), false);
    assert.equal(text.includes('SENTINEL_POST_MONITOR'), false);
    assert.equal(text.includes('W-MONITOR'), false);
    assert.match(text, /1799/);
    assert.match(text, /不是全程真均值/);
    assert.equal(text.includes('preserve-first-last-peaks-gap-fill'), false);
    assert.equal(text.includes('达到规则：否'), false);
    assert.equal(text.includes('策略 下采样策略'), false);
  }
  assert.match(md, /资源评估状态：未判定（资源口径不可比）/);
  assert.match(md, /规则判定：未判定（资源口径不可比）/);
  assert.match(md, /采样跨度不同（精确到毫秒）/);
  assert.match(md, /相对采样时刻不一致/);
  const spanReason = report.resources.reviewReasons.find((item) => item.code === 'sample-span-different');
  assert.ok(spanReason);
  assert.match(spanReason.text, /180000 ms/);
  assert.match(spanReason.text, /180500 ms/);
  assert.match(spanReason.text, /500 ms/);
  assert.equal(report.resources.mismatchReasons.some((reason) => reason.includes('30 分 vs 30 分')), false);
  assert.match(md, /任一监控不完整（元数据 complete\/status）=否/);
  assert.match(md, /双方全程均值可比=否/);

  // 监控不完整/暂停/阈值与超时差异原因：清晰脱敏，不回显原始协议枚举。
  const badPre = makeMonitor({
    samples: preSamples,
    rawCount: 1799,
    anomalyCount: 1,
    warnCount: 1,
    warnAt: new Date(base + 120000).toISOString(),
    startedAt: new Date(base).toISOString(),
    endedAt: new Date(base + 1800000).toISOString(),
    durationMs: 1800000,
    status: 'interrupted',
    complete: false,
    pauseCount: 2,
    title: 'SENTINEL_BAD_PRE_MONITOR',
    taskTitle: 'SENTINEL_BAD_PRE_TASK'
  });
  const badReport = core.buildW06ComparisonReport(badPre, post, {
    baselineAlias: '运行-01', candidateAlias: '运行-02', rules: core.DEFAULT_COMPARE_RULES
  });
  assert.equal(badReport.resources.comparable, false);
  assert.equal(badReport.resources.evaluation.status, 'not-evaluated');
  assert.equal(badReport.resources.reviewReasons.some((item) => item.code === 'monitor-incomplete'), true);
  assert.equal(badReport.resources.reviewReasons.some((item) => item.code === 'monitor-paused'), true);
  const incompleteReason = badReport.resources.reviewReasons.find((item) => item.code === 'monitor-incomplete');
  assert.match(incompleteReason.text, /被中断/);
  assert.match(incompleteReason.text, /complete=false/);
  assert.equal(incompleteReason.text.includes('interrupted'), false);
  const pausedReason = badReport.resources.reviewReasons.find((item) => item.code === 'monitor-paused');
  assert.match(pausedReason.text, /基线 2 次/);
  const badMd = core.renderW06Markdown(badReport);
  const badJson = core.serializeW06ReportJson(badReport);
  assert.equal(badMd.includes('SENTINEL_BAD'), false);
  assert.equal(badJson.includes('SENTINEL_BAD'), false);
  assert.equal(badMd.includes('达到规则：否'), false);
});

test('W06 静态安全与离线边界：核心/app 无动态 HTML/网络/持久化，W06 入口与下载入口完整', async () => {
  const fs = await import('node:fs');
  const read = (rel) => fs.readFileSync(path.join(ROOT, rel), 'utf8');
  const app = read('assets/app.js');
  const coreSource = read('assets/workbench-core.js');
  for (const source of [app, coreSource]) {
    for (const token of [
      'innerHTML', 'outerHTML', 'insertAdjacentHTML', 'outerText', 'document.write',
      'eval(', 'new Function', 'fetch(', 'XMLHttpRequest', 'WebSocket', 'EventSource',
      'sendBeacon', 'localStorage', 'sessionStorage', 'indexedDB', 'document.cookie',
      'window.open', 'location.href', 'location.assign', 'location.replace'
    ]) {
      assert.equal(source.includes(token), false, '不应包含 ' + token);
    }
    assert.equal(/https?:\/\//.test(source.replaceAll('http://www.w3.org/2000/svg', '')), false);
  }
  const html = read('index.html');
  assert.match(html, /id="w06Entry"/);
  assert.match(html, /id="debugOpenTopBtn"/);
  assert.match(html, /id="debugOpenBtn"/);
  assert.match(html, /id="debugPanel"/);
  assert.match(html, /id="debugDownloadMdBtn"/);
  assert.match(html, /id="debugDownloadJsonBtn"/);
  assert.equal(html.includes('<a '), false);
  assert.equal(/\son[a-z]+\s*=/i.test(html), false);
  assert.equal(/\sstyle\s*=/i.test(html), false);
  assert.equal((html.match(/<script\b/g) || []).length, 5);
  const css = read('assets/styles.css');
  assert.equal(/@import\b/i.test(css), false);
  assert.equal(/url\(/i.test(css), false);
  assert.equal(/https?:\/\//i.test(css), false);
});
