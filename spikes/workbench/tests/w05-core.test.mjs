import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import {
  W05_DEFAULTS,
  W05_DOWNSAMPLE_POLICY,
  normalizeThresholds,
  continuityToleranceMs,
  sampleBreach,
  createAnomalyTracker,
  pushAnomalySample,
  closeActiveAnomaly,
  snapshotActiveAnomaly,
  batchDetectAnomalies,
  buildMandatorySeqs,
  selectSnapshotIndices,
  downsamplePolicyFor,
  evaluateLongRunCompletion,
  finishGraceMs,
  sampleStagnationLimitMs,
  initialSampleStallMs
} from '../tools/w05-core.mjs';
import { buildMonitorSnapshot } from '../tools/w05-snapshot.mjs';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';
import { runMonitorSession } from '../tools/w05-session.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = loadWorkbenchCore();

function read(rel) {
  return fs.readFileSync(path.join(ROOT, rel), 'utf8');
}

function isoAt(baseMs, offsetMs) {
  return new Date(baseMs + offsetMs).toISOString();
}

function makeSamples(count, intervalMs, startMs, values) {
  const samples = [];
  for (let i = 0; i < count; i += 1) {
    const value = values ? values(i) : { cpuPct: 10 + (i % 7), memoryMB: 50 + (i % 5) };
    samples.push({
      seq: i,
      segment: 0,
      at: isoAt(startMs, i * intervalMs),
      cpuPct: value.cpuPct,
      memoryMB: value.memoryMB
    });
  }
  return samples;
}

function makeAnomalyObject(id, startSeq, endSeq, cpuPeakSeq, memoryPeakSeq, samples, thresholds) {
  return {
    id,
    startAt: samples[startSeq].at,
    endAt: samples[endSeq].at,
    startSeq,
    endSeq,
    sampleCount: endSeq - startSeq + 1,
    thresholds: { cpuPct: thresholds.cpuPct, memoryMB: thresholds.memoryMB },
    cpuPeak: { at: samples[cpuPeakSeq].at, value: samples[cpuPeakSeq].cpuPct, seq: cpuPeakSeq },
    memoryPeak: { at: samples[memoryPeakSeq].at, value: samples[memoryPeakSeq].memoryMB, seq: memoryPeakSeq },
    cpuBreached: true,
    memoryBreached: true,
    ongoing: false
  };
}

test('W05 阈值归一化与异常边界：可配置、含等号、非法拒绝', () => {
  assert.deepEqual(normalizeThresholds(), { cpuPct: 70, memoryMB: 256 });
  assert.deepEqual(normalizeThresholds({ cpuPct: 0, memoryMB: 0 }), { cpuPct: 0, memoryMB: 0 });
  assert.deepEqual(normalizeThresholds({ cpuPct: 12.5, memoryMB: 99.75 }), { cpuPct: 12.5, memoryMB: 99.75 });
  for (const bad of [
    { cpuPct: -0.1, memoryMB: 10 },
    { cpuPct: 100.1, memoryMB: 10 },
    { cpuPct: NaN, memoryMB: 10 },
    { cpuPct: '70', memoryMB: 10 },
    { cpuPct: 10, memoryMB: -1 },
    { cpuPct: 10, memoryMB: 65537 },
    { cpuPct: 10, memoryMB: Infinity }
  ]) {
    assert.throws(() => normalizeThresholds(bad));
  }
  const thresholds = { cpuPct: 70, memoryMB: 200 };
  assert.deepEqual(sampleBreach({ cpuPct: 69.9999, memoryMB: 199.9999 }, thresholds), { cpu: false, memory: false, any: false });
  assert.deepEqual(sampleBreach({ cpuPct: 70, memoryMB: 100 }, thresholds), { cpu: true, memory: false, any: true });
  assert.deepEqual(sampleBreach({ cpuPct: 10, memoryMB: 200 }, thresholds), { cpu: false, memory: true, any: true });
  assert.deepEqual(sampleBreach({ cpuPct: 0, memoryMB: 0 }, { cpuPct: 0, memoryMB: 10 }), { cpu: true, memory: false, any: true });
  assert.throws(() => sampleBreach({ cpuPct: 101, memoryMB: 0 }, thresholds));
  assert.equal(continuityToleranceMs(500), 1000);
  assert.equal(continuityToleranceMs(1000), 2000);
  assert.equal(continuityToleranceMs(100), 350);

  const startMs = Date.parse('2026-12-16T16:00:00.000Z');
  const samples = makeSamples(5, 500, startMs, (i) => [
    { cpuPct: 69.99, memoryMB: 199.99 },
    { cpuPct: 70, memoryMB: 100 },
    { cpuPct: 69.5, memoryMB: 199.5 },
    { cpuPct: 10, memoryMB: 200 },
    { cpuPct: 10, memoryMB: 199.99 }
  ][i]);
  const found = batchDetectAnomalies(samples, thresholds, 500);
  assert.equal(found.length, 2);
  assert.equal(found[0].startSeq, 1);
  assert.equal(found[0].endSeq, 1);
  assert.equal(found[0].startAt, samples[1].at);
  assert.equal(found[0].endAt, samples[1].at);
  assert.equal(found[0].cpuPeak.value, 70);
  assert.equal(found[0].cpuBreached, true);
  assert.equal(found[0].memoryBreached, false);
  assert.equal(found[0].ongoing, false);
  assert.equal(found[1].startSeq, 3);
  assert.equal(found[1].endSeq, 3);
  assert.equal(found[1].memoryPeak.value, 200);
  assert.equal(found[1].memoryBreached, true);
});

test('W05 异常区间：连续合并、起止/峰值依据、并列取最早、间断与暂停分段切断', () => {
  const startMs = Date.parse('2026-12-16T16:10:00.000Z');
  const thresholds = { cpuPct: 70, memoryMB: 200 };
  const samples = makeSamples(8, 500, startMs, (i) => [
    { cpuPct: 10, memoryMB: 10 },
    { cpuPct: 80, memoryMB: 50 },
    { cpuPct: 90, memoryMB: 40 },
    { cpuPct: 90, memoryMB: 60 },
    { cpuPct: 10, memoryMB: 10 },
    { cpuPct: 75, memoryMB: 30 },
    { cpuPct: 70, memoryMB: 30 },
    { cpuPct: 10, memoryMB: 10 }
  ][i]);
  const found = batchDetectAnomalies(samples, thresholds, 500);
  assert.equal(found.length, 2);
  const first = found[0];
  assert.equal(first.id, 'A-1');
  assert.equal(first.startAt, samples[1].at);
  assert.equal(first.endAt, samples[3].at);
  assert.equal(first.startSeq, 1);
  assert.equal(first.endSeq, 3);
  assert.equal(first.sampleCount, 3);
  assert.equal(first.cpuPeak.value, 90);
  assert.equal(first.cpuPeak.seq, 2);
  assert.equal(first.cpuPeak.at, samples[2].at);
  assert.equal(first.memoryPeak.value, 60);
  assert.equal(first.memoryPeak.seq, 3);
  assert.equal(first.cpuBreached, true);
  assert.equal(first.memoryBreached, false);
  assert.equal(first.ongoing, false);
  const second = found[1];
  assert.equal(second.id, 'A-2');
  assert.equal(second.startSeq, 5);
  assert.equal(second.endSeq, 6);
  assert.equal(second.cpuPeak.value, 75);
  assert.equal(second.cpuBreached, true);

  // 同一分段连续序号但时间间隔超过容差 -> 拆分
  const wideGap = samples.slice(1, 4).map((item, index) => ({
    ...item,
    at: isoAt(startMs, index === 2 ? 2000 : (index * 500))
  }));
  const wideGapFound = batchDetectAnomalies(wideGap, thresholds, 500);
  assert.equal(wideGapFound.length, 2);
  assert.equal(wideGapFound[0].startSeq, 1);
  assert.equal(wideGapFound[0].endSeq, 2);
  assert.equal(wideGapFound[1].startSeq, 3);
  assert.equal(wideGapFound[1].endSeq, 3);

  // 序号不连续 -> 拆分
  const seqGap = samples.slice(1, 4).map((item, index) => ({
    ...item,
    seq: index === 2 ? 7 : item.seq
  }));
  const seqGapFound = batchDetectAnomalies(seqGap, thresholds, 500);
  assert.equal(seqGapFound.length, 2);

  // 分段变化 + 暂停显式关闭活动区间 -> 不跨暂停合并
  const tracker = createAnomalyTracker(thresholds, 500);
  pushAnomalySample(tracker, samples[1]);
  const update = pushAnomalySample(tracker, samples[2]);
  assert.equal(update.updated, true);
  const active = snapshotActiveAnomaly(tracker);
  assert.equal(active.ongoing, true);
  assert.equal(active.endSeq, 2);
  const closedAtPause = closeActiveAnomaly(tracker);
  assert.equal(closedAtPause.ongoing, false);
  assert.equal(closedAtPause.endSeq, 2);
  assert.equal(closedAtPause.endAt, samples[2].at);
  assert.equal(closeActiveAnomaly(tracker), null);
  const afterPause = { ...samples[3], seq: 3, segment: 1, at: isoAt(startMs, 4000) };
  const result = pushAnomalySample(tracker, afterPause);
  assert.equal(result.started, true);
  assert.equal(result.closed, null);
  const resumedActive = snapshotActiveAnomaly(tracker);
  assert.equal(resumedActive.startSeq, 3);
  assert.equal(resumedActive.id, 'A-2');
  assert.notEqual(resumedActive.id, closedAtPause.id);

  // 同分段但分段号不同（恢复后）也拆分
  const segmentChanged = samples.slice(1, 4).map((item, index) => ({
    ...item,
    segment: index === 2 ? 1 : 0
  }));
  const segmentFound = batchDetectAnomalies(segmentChanged, thresholds, 500);
  assert.equal(segmentFound.length, 2);
  assert.equal(segmentFound[0].endSeq, 2);
  assert.equal(segmentFound[1].startSeq, 3);

  // 并列峰值取最早样本
  const tie = samples.slice(1, 4).map((item) => ({ ...item, cpuPct: 90 }));
  const tieFound = batchDetectAnomalies(tie, thresholds, 500);
  assert.equal(tieFound.length, 1);
  assert.equal(tieFound[0].cpuPeak.seq, 1);
  assert.equal(tieFound[0].cpuPeak.at, samples[1].at);

  assert.throws(() => batchDetectAnomalies([{ seq: 0, segment: 0, at: 'bad', cpuPct: 1, memoryMB: 1 }], thresholds, 500));
});

test('W05 96 点下采样：保留首尾、全局峰值与异常起止/峰值，仅选真实点且确定性', () => {
  const startMs = Date.parse('2026-12-16T17:00:00.000Z');
  const samples = makeSamples(1800, 1000, startMs, (i) => {
    if (i === 500) return { cpuPct: 99.5, memoryMB: 180 };
    if (i === 501) return { cpuPct: 20, memoryMB: 300 };
    if (i === 15) return { cpuPct: 88, memoryMB: 150 };
    if (i === 18) return { cpuPct: 30, memoryMB: 260 };
    if (i === 902) return { cpuPct: 92, memoryMB: 170 };
    if (i === 1790) return { cpuPct: 40, memoryMB: 280 };
    return { cpuPct: Number((15 + Math.sin(i / 10) * 5).toFixed(3)), memoryMB: Number((80 + (i % 20)).toFixed(2)) };
  });
  const thresholds = { cpuPct: 70, memoryMB: 250 };
  const anomalies = [
    makeAnomalyObject('A-1', 10, 20, 15, 18, samples, thresholds),
    makeAnomalyObject('A-2', 900, 905, 902, 901, samples, thresholds),
    makeAnomalyObject('A-3', 1750, 1799, 1780, 1790, samples, thresholds)
  ];
  const peaks = {
    cpu: { at: samples[500].at, value: samples[500].cpuPct, seq: 500 },
    memory: { at: samples[501].at, value: samples[501].memoryMB, seq: 501 }
  };
  const mandatory = buildMandatorySeqs(1800, peaks, anomalies);
  const selection = selectSnapshotIndices(1800, mandatory, 96);
  assert.equal(selection.indices.length, 96);
  assert.equal(selection.omittedMandatoryCount, 0);
  assert.equal(selection.preservedMandatoryCount, selection.mandatoryCount);
  assert.equal(new Set(selection.indices).size, 96);
  assert.deepEqual(selection.indices, selection.indices.slice().sort((a, b) => a - b));
  for (const required of [0, 1799, 500, 501,
    10, 20, 15, 18, 900, 905, 902, 901, 1750, 1799, 1780, 1790]) {
    assert.equal(selection.indices.includes(required), true, '缺少关键点 ' + required);
  }
  assert.deepEqual(selectSnapshotIndices(1800, mandatory, 96), selection);
  const picked = selection.indices.map((seq) => samples[seq]);
  assert.equal(picked.length, 96);
  assert.equal(picked[0].seq, 0);
  assert.equal(picked[picked.length - 1].seq, 1799);
  assert.equal(picked.some((item) => item.cpuPct === 99.5 && item.seq === 500), true);
  assert.equal(picked.some((item) => item.memoryMB === 300 && item.seq === 501), true);
  assert.equal(downsamplePolicyFor(1800, 96), W05_DOWNSAMPLE_POLICY);
  assert.equal(downsamplePolicyFor(96, 96), 'none');

  const small = selectSnapshotIndices(50, [0, 49, 10, 20], 96);
  assert.equal(small.indices.length, 50);
  assert.deepEqual(small.indices, Array.from({ length: 50 }, (_, index) => index));
  assert.equal(downsamplePolicyFor(50, 50), 'none');

  const manyMandatory = Array.from({ length: 120 }, (_, index) => index * 15);
  const truncated = selectSnapshotIndices(1800, manyMandatory, 96);
  assert.equal(truncated.indices.length, 96);
  assert.equal(truncated.mandatoryCount, 120);
  assert.equal(truncated.preservedMandatoryCount, 96);
  assert.equal(truncated.omittedMandatoryCount, 24);
  assert.equal(truncated.indices[0], 0);
  assert.equal(truncated.indices[truncated.indices.length - 1], 95 * 15);
  assert.throws(() => selectSnapshotIndices(-1, [], 96));
  assert.throws(() => selectSnapshotIndices(10, [], 0));
});

function buildTestSnapshot(overrides = {}) {
  const startMs = Date.parse('2026-12-16T18:00:00.000Z');
  const thresholds = overrides.thresholds || { cpuPct: 70, memoryMB: 200 };
  const intervalMs = overrides.intervalMs || 500;
  const rawCount = overrides.rawCount || 1200;
  const fullSamples = makeSamples(rawCount, intervalMs, startMs, (i) => {
    if (i === 700) return { cpuPct: 91.25, memoryMB: 150 };
    if (i === 702) return { cpuPct: 30, memoryMB: 260.5 };
    return { cpuPct: Number((12 + (i % 11) * 3).toFixed(2)), memoryMB: Number((70 + (i % 9)).toFixed(2)) };
  });
  const anomalies = overrides.anomalies !== undefined
    ? overrides.anomalies
    : batchDetectAnomalies(fullSamples, thresholds, intervalMs);
  const peaks = {
    cpu: { at: fullSamples[700].at, value: fullSamples[700].cpuPct, seq: 700 },
    memory: { at: fullSamples[702].at, value: fullSamples[702].memoryMB, seq: 702 }
  };
  const mandatory = buildMandatorySeqs(rawCount, peaks, anomalies);
  const selection = selectSnapshotIndices(rawCount, mandatory, 96);
  const snapshotSamples = selection.indices.map((seq) => ({
    at: fullSamples[seq].at,
    cpuPct: fullSamples[seq].cpuPct,
    memoryMB: fullSamples[seq].memoryMB
  }));
  const input = {
    startedAt: isoAt(startMs, -500),
    endedAt: isoAt(startMs, (rawCount - 1) * intervalMs + 500),
    durationMs: (rawCount - 1) * intervalMs + 500,
    status: overrides.status || 'limit-reached',
    complete: overrides.complete !== undefined ? overrides.complete : true,
    logicalCpus: overrides.logicalCpus || 8,
    intervalMs,
    thresholds,
    rawSamplesSha256: overrides.rawSamplesSha256 || 'a'.repeat(64),
    rawSampleCount: overrides.rawCount ? overrides.rawCount : rawCount,
    snapshotSamples: overrides.snapshotSamples || snapshotSamples,
    anomalies,
    totalAnomalyCount: anomalies.length,
    pauseCount: overrides.pauseCount !== undefined ? overrides.pauseCount : 0
  };
  return { built: buildMonitorSnapshot(input), fullSamples, anomalies, snapshotSamples, input };
}

function buildFullMonitorSnapshot(options = {}) {
  const count = options.count || 60;
  const intervalMs = options.intervalMs || 500;
  const startMs = Date.parse(options.startAt || '2026-12-16T19:00:00.000Z');
  const cpuOffset = options.cpuOffset || 0;
  const memOffset = options.memOffset || 0;
  const samples = makeSamples(count, intervalMs, startMs, (i) => ({
    cpuPct: Math.min(99, Number((20 + (i % 5) * 2 + cpuOffset).toFixed(2))),
    memoryMB: Number((80 + (i % 4) + memOffset).toFixed(2))
  }));
  const thresholds = options.thresholds || { cpuPct: 70, memoryMB: 200 };
  const anomalies = options.anomalies !== undefined ? options.anomalies : [];
  const durationMs = options.durationMs || ((count - 1) * intervalMs + 500);
  const pauseCount = options.pauseCount || 0;
  const status = options.status || 'limit-reached';
  const complete = options.complete !== undefined ? options.complete : true;
  const input = {
    startedAt: isoAt(startMs, -500),
    endedAt: isoAt(startMs, (count - 1) * intervalMs + 500),
    durationMs,
    status,
    complete,
    logicalCpus: options.logicalCpus || 8,
    intervalMs,
    thresholds,
    rawSamplesSha256: (options.hashChar || 'c').repeat(64),
    rawSampleCount: options.rawSampleCount || count,
    snapshotSamples: samples.map(({ at, cpuPct, memoryMB }) => ({ at, cpuPct, memoryMB })),
    anomalies,
    totalAnomalyCount: options.totalAnomalyCount !== undefined ? options.totalAnomalyCount : anomalies.length,
    pauseCount
  };
  return { built: buildMonitorSnapshot(input), input, samples };
}

test('W05 快照构造与 v1.0+monitor 校验：下采样保峰值、脱敏、完整性哈希、不完整标记与旧数据兼容', () => {
  const { built, fullSamples, snapshotSamples } = buildTestSnapshot();
  const snapshot = built.snapshot;
  const validated = core.validateDataset(JSON.parse(JSON.stringify(snapshot)));
  assert.equal(validated.ok, true, JSON.stringify(validated.errors));
  assert.equal(snapshot.schemaVersion, '1.0');
  assert.equal(snapshot.meta.source, 'redacted-local');
  assert.equal(snapshot.meta.monitor.tool, 'w05-monitor');
  assert.equal(snapshot.meta.monitor.target, 'W-MONITOR');
  assert.equal(snapshot.meta.monitor.sampleCount, 1200);
  assert.equal(snapshot.meta.monitor.snapshotSampleCount, 96);
  assert.equal(snapshot.resources.samples.length, 96);
  assert.equal(snapshot.meta.monitor.downsampled, true);
  assert.equal(snapshot.meta.monitor.downsamplePolicy, W05_DOWNSAMPLE_POLICY);
  assert.equal(snapshot.meta.monitor.rawSamplesSha256, 'a'.repeat(64));
  assert.equal(snapshot.meta.monitor.anomalyCount, 2);
  assert.equal(snapshot.meta.note.length <= 240, true);
  assert.equal(snapshot.tasks.length, 1);
  assert.equal(snapshot.tasks[0].line, 'W');
  assert.equal(snapshot.tasks[0].status, 'passed');
  assert.equal(snapshot.tasks[0].tests.length, 1);
  assert.equal(snapshot.tasks[0].tests[0].status, 'passed');
  assert.equal(snapshot.tasks[0].failures.length, 0);
  assert.equal(snapshot.logs.length, 3);
  assert.equal(snapshot.logs.some((log) => log.level === 'warn' && /异常段 A-1/.test(log.message)), true);
  assert.equal(snapshot.logs.some((log) => log.level === 'warn' && /异常段 A-2/.test(log.message)), true);
  assert.equal(snapshot.logs.some((log) => log.id === 'L-W05-SESSION' && log.level === 'info'), true);
  assert.equal(snapshot.resources.samples[0].at, fullSamples[0].at);
  assert.equal(snapshot.resources.samples[snapshot.resources.samples.length - 1].at, fullSamples[1199].at);
  assert.equal(snapshot.resources.samples.some((sample) => sample.cpuPct === 91.25), true);
  assert.equal(snapshot.resources.samples.some((sample) => sample.memoryMB === 260.5), true);
  assert.equal(JSON.stringify(snapshot).includes('/Volumes/'), false);
  assert.equal(JSON.stringify(snapshot).includes(ROOT), false);
  assert.equal(core.fingerprintDataset(validated.dataset), core.fingerprintDataset(snapshot));

  const startMs = Date.parse('2026-12-16T18:30:00.000Z');
  const shortSamples = makeSamples(5, 500, startMs, () => ({ cpuPct: 20, memoryMB: 90 }));
  const incompleteBuilt = buildMonitorSnapshot({
    startedAt: isoAt(startMs, -200),
    endedAt: isoAt(startMs, 2400),
    durationMs: 2600,
    status: 'interrupted',
    complete: false,
    logicalCpus: 8,
    intervalMs: 500,
    thresholds: { cpuPct: 70, memoryMB: 200 },
    rawSamplesSha256: 'b'.repeat(64),
    rawSampleCount: 5,
    snapshotSamples: shortSamples.map(({ at, cpuPct, memoryMB }) => ({ at, cpuPct, memoryMB })),
    anomalies: [],
    totalAnomalyCount: 0,
    pauseCount: 0
  });
  const broken = incompleteBuilt.snapshot;
  assert.equal(core.validateDataset(broken).ok, true);
  assert.equal(broken.meta.monitor.complete, false);
  assert.equal(broken.meta.monitor.downsampled, false);
  assert.equal(broken.meta.monitor.downsamplePolicy, 'none');
  assert.equal(broken.tasks[0].status, 'failed');
  assert.equal(broken.tasks[0].tests[0].status, 'failed');
  assert.equal(broken.tasks[0].failures.length, 1);
  assert.equal(broken.tasks[0].failures[0].logId, 'L-W05-SESSION');
  assert.equal(broken.logs.find((log) => log.id === 'L-W05-SESSION').level, 'error');
  const clone = (value) => JSON.parse(JSON.stringify(value));
  for (const mutate of [
    (s) => { s.meta.monitor.target = 'A-PROC'; },
    (s) => { s.meta.monitor.tool = 'other'; },
    (s) => { s.meta.source = 'synthetic'; },
    (s) => { s.meta.monitor.snapshotSampleCount = 95; },
    (s) => { s.meta.monitor.downsampled = false; },
    (s) => { s.meta.monitor.downsamplePolicy = 'none'; },
    (s) => { s.meta.monitor.rawSamplesSha256 = 'xyz'; },
    (s) => { s.meta.monitor.status = 'limit-reached'; s.meta.monitor.complete = false; },
    (s) => { s.meta.monitor.status = 'window-closed'; s.meta.monitor.complete = true; },
    (s) => { s.meta.collection = { line: 'W', tool: 'w04-collector', target: 'W-UNIT', scope: 'target-test-process', cpuBasis: 'logical-cpu-capacity-share', rssUnit: 'MB', logicalCpus: 8, sampleIntervalMs: 500, timeoutMs: 60000 }; },
    (s) => { s.tasks[0].line = 'A'; }
  ]) {
    const mutated = clone(snapshot);
    mutate(mutated);
    assert.equal(core.validateDataset(mutated).ok, false);
  }
  const oldLike = clone(snapshot);
  delete oldLike.meta.monitor;
  oldLike.meta.source = 'synthetic';
  oldLike.meta.title = '普通 v1.0 合成快照';
  oldLike.tasks[0].line = 'A';
  oldLike.tasks[0].id = 'A-1';
  oldLike.tasks[0].tests[0].id = 'T-A-1';
  oldLike.logs.forEach((log) => { log.taskId = 'A-1'; log.testId = 'T-A-1'; });
  oldLike.logs = oldLike.logs.filter((log) => log.level === 'info');
  assert.equal(core.validateDataset(oldLike).ok, true);
  const schema = JSON.parse(read('schema/workbench-v1.schema.json'));
  assert.equal(schema.properties.meta.properties.monitor.$ref, '#/$defs/monitor');
  assert.equal(schema.$defs.monitor.properties.tool.const, 'w05-monitor');
  assert.equal(schema.$defs.monitor.properties.target.enum.includes('W-MONITOR'), true);
  assert.equal(schema.$defs.monitor.properties.snapshotSampleCount.maximum, 96);
});

test('W05 核心兼容与 W03 可比性：会话时长不判明显变慢、资源统计范围/完整性/暂停/原始样本数/降采样保护与跨口径复核', () => {
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const tightRules = { durationSlowerPct: 20, durationSlowerAbsMs: 50, cpuAvgDeltaPp: 1, cpuPeakDeltaPp: 1, memoryPeakPct: 1 };

  // 相同完整全量快照、仅会话时长 10s→30s：不得判明显变慢，仍保留状态/对齐/时长展示。
  const shortSession = buildFullMonitorSnapshot({ durationMs: 10000, hashChar: 'c' }).built.snapshot;
  const longSession = buildFullMonitorSnapshot({ durationMs: 30000, hashChar: 'd' }).built.snapshot;
  assert.equal(core.validateDataset(shortSession).ok, true);
  assert.equal(core.validateDataset(longSession).ok, true);
  const durationComparison = core.compareDatasets(shortSession, longSession, tightRules);
  assert.equal(durationComparison.tests.length, 1);
  const durationRow = durationComparison.tests[0];
  assert.equal(durationRow.line, 'W');
  assert.equal(durationRow.taskId, 'W-MONITOR');
  assert.equal(durationRow.testId, 'T-W05-MONITOR-01');
  assert.equal(durationRow.monitorSession, true);
  assert.equal(durationRow.durationRegressionExcluded, true);
  assert.equal(durationRow.category, 'unchanged');
  assert.equal(durationRow.slower, false);
  assert.equal(durationRow.durationDeltaMs, 20000);
  assert.equal(durationRow.durationDeltaPct, 200);
  assert.match(durationRow.note, /不参与明显变慢判定/);
  assert.equal(durationComparison.counts.slower, 0);
  assert.equal(durationComparison.counts.regressions, 0);
  assert.equal(durationComparison.resources.comparable, true);
  assert.equal(durationComparison.resources.monitorChecked, true);
  assert.equal(durationComparison.resources.monitorScope.anyMonitor, true);
  assert.equal(durationComparison.resources.monitorScope.anyDownsampled, false);
  assert.equal(durationComparison.resources.monitorScope.fullSessionMeansComparable, true);
  assert.equal(durationComparison.resources.anyAbnormal, false);
  assert.equal(durationComparison.resources.metrics.baseline.sampleCount, 60);

  // 完整全量监控快照（未下采样、无暂停、原始样本数一致）仍可按规则判断资源异常。
  const fullHigh = buildFullMonitorSnapshot({ durationMs: 30000, cpuOffset: 12, memOffset: 50, hashChar: 'f' }).built.snapshot;
  const fullComparison = core.compareDatasets(shortSession, fullHigh, tightRules);
  assert.equal(fullComparison.resources.monitorScope.fullSessionMeansComparable, true);
  assert.equal(fullComparison.resources.comparable, true);
  assert.equal(fullComparison.resources.cpuAvgAbnormal, true);
  assert.equal(fullComparison.resources.memoryPeakAbnormal, true);
  assert.equal(fullComparison.resources.anyAbnormal, true);
  assert.equal(fullComparison.tests[0].category, 'unchanged');
  assert.equal(fullComparison.tests[0].slower, false);

  // 保峰下采样快照：快照点均值大幅变化也只展示快照范围差值，降级复核、不判异常。
  const downBuild = buildTestSnapshot();
  const downA = downBuild.built.snapshot;
  const downInputB = clone(downBuild.input);
  downInputB.rawSamplesSha256 = 'e'.repeat(64);
  downInputB.snapshotSamples = downInputB.snapshotSamples.map((item) => ({
    at: item.at,
    cpuPct: Math.min(99, Number((item.cpuPct + 15).toFixed(4))),
    memoryMB: Math.min(500, Number((item.memoryMB + 80).toFixed(2)))
  }));
  const downB = buildMonitorSnapshot(downInputB).snapshot;
  assert.equal(core.validateDataset(downB).ok, true);
  const downComparison = core.compareDatasets(downA, downB, tightRules);
  assert.equal(downComparison.resources.comparable, false);
  assert.equal(downComparison.resources.monitorChecked, true);
  assert.equal(downComparison.resources.monitorScope.anyDownsampled, true);
  assert.equal(downComparison.resources.monitorScope.baseline.downsampled, true);
  assert.equal(downComparison.resources.monitorScope.baseline.snapshotPoints, 96);
  assert.equal(downComparison.resources.monitorScope.baseline.rawSampleCount, 1200);
  assert.equal(downComparison.resources.monitorScope.fullSessionMeansComparable, false);
  const downReasons = downComparison.resources.mismatchReasons.join('；');
  assert.match(downReasons, /保峰下采样快照均值仅代表快照统计范围/);
  assert.match(downReasons, /不代表全程真均值/);
  assert.equal(downComparison.resources.cpuAvgAbnormal, false);
  assert.equal(downComparison.resources.cpuPeakAbnormal, false);
  assert.equal(downComparison.resources.memoryPeakAbnormal, false);
  assert.equal(downComparison.resources.anyAbnormal, false);
  assert.equal(downComparison.tests[0].category, 'unchanged');
  assert.equal(downComparison.tests[0].slower, false);
  const downMetrics = core.getResourceMetrics(downA.resources.samples);
  assert.equal(downMetrics.sampleCount, 96);
  assert.equal(downMetrics.cpuPeak, 91.25);
  assert.equal(downMetrics.memoryPeak, 260.5);

  // 阈值/间隔/逻辑核数不同仍需复核（下采样快照本身也复核）。
  const diffThresholds = clone(downB);
  diffThresholds.meta.monitor.thresholds.cpuPct = 75;
  assert.equal(core.validateDataset(diffThresholds).ok, true);
  const thresholdComparison = core.compareDatasets(downA, diffThresholds);
  assert.equal(thresholdComparison.resources.comparable, false);
  assert.match(thresholdComparison.resources.mismatchReasons.join('；'), /监控阈值不同/);
  assert.equal(thresholdComparison.resources.anyAbnormal, false);
  const diffInterval = clone(downB);
  diffInterval.meta.monitor.intervalMs = 1000;
  assert.equal(core.validateDataset(diffInterval).ok, true);
  assert.match(core.compareDatasets(downA, diffInterval).resources.mismatchReasons.join('；'), /采样间隔不同/);
  const diffCores = clone(downB);
  diffCores.meta.monitor.logicalCpus = 12;
  assert.equal(core.validateDataset(diffCores).ok, true);
  assert.match(core.compareDatasets(downA, diffCores).resources.mismatchReasons.join('；'), /逻辑核数不同/);

  // 不完整快照、含暂停快照、不同原始样本数：降级复核且不判资源异常。
  const incomplete = buildFullMonitorSnapshot({ status: 'interrupted', complete: false, hashChar: 'e' }).built.snapshot;
  assert.equal(core.validateDataset(incomplete).ok, true);
  const incompleteComparison = core.compareDatasets(shortSession, incomplete, tightRules);
  assert.equal(incompleteComparison.resources.comparable, false);
  assert.match(incompleteComparison.resources.mismatchReasons.join('；'), /监控会话不完整/);
  assert.equal(incompleteComparison.resources.monitorScope.candidate.completeFullSession, false);
  assert.equal(incompleteComparison.resources.anyAbnormal, false);
  assert.equal(incompleteComparison.tests[0].category, 'new_failed');
  assert.equal(incompleteComparison.tests[0].candidate.failureId, 'F-W05-MONITOR-01');
  assert.equal(incompleteComparison.tests[0].candidate.logId, 'L-W05-SESSION');
  assert.match(incompleteComparison.tests[0].note, /不参与明显变慢判定/);

  const paused = buildFullMonitorSnapshot({ pauseCount: 1, hashChar: '4' }).built.snapshot;
  assert.equal(core.validateDataset(paused).ok, true);
  const pausedComparison = core.compareDatasets(shortSession, paused, tightRules);
  assert.equal(pausedComparison.resources.comparable, false);
  assert.match(pausedComparison.resources.mismatchReasons.join('；'), /监控会话含暂停/);
  assert.equal(pausedComparison.resources.monitorScope.anyPaused, true);
  assert.equal(pausedComparison.resources.anyAbnormal, false);

  const fewerSamples = buildFullMonitorSnapshot({ count: 40, hashChar: '1' }).built.snapshot;
  assert.equal(core.validateDataset(fewerSamples).ok, true);
  const countComparison = core.compareDatasets(shortSession, fewerSamples, tightRules);
  assert.equal(countComparison.resources.comparable, false);
  assert.match(countComparison.resources.mismatchReasons.join('；'), /监控原始样本数不同（60 vs 40）/);
  assert.equal(countComparison.resources.anyAbnormal, false);

  // 失败/持续失败/恢复仍按状态判定（诊断/失败日志保留），时长不参与变慢。
  const failedLong = buildFullMonitorSnapshot({ status: 'interrupted', complete: false, durationMs: 30000, hashChar: '2' }).built.snapshot;
  const failedComparison = core.compareDatasets(shortSession, failedLong, tightRules);
  assert.equal(failedComparison.tests[0].category, 'new_failed');
  assert.equal(failedComparison.tests[0].slower, false);
  assert.equal(failedComparison.counts.new_failed, 1);
  assert.equal(failedComparison.counts.slower, 0);
  assert.equal(failedComparison.tests[0].candidate.failureId, 'F-W05-MONITOR-01');
  const failedBoth = core.compareDatasets(failedLong, incomplete, tightRules);
  assert.equal(failedBoth.tests[0].category, 'persistent_failed');
  assert.equal(failedBoth.tests[0].slower, false);
  const recovered = core.compareDatasets(failedLong, shortSession, tightRules);
  assert.equal(recovered.tests[0].category, 'recovered');
  assert.equal(recovered.tests[0].slower, false);
  assert.equal(recovered.counts.recovered, 1);

  // W04/普通快照混合仍复核且不判异常。
  const collectionLike = clone(shortSession);
  delete collectionLike.meta.monitor;
  collectionLike.meta.title = 'W04 对照回执';
  collectionLike.meta.collection = {
    line: 'W', tool: 'w04-collector', target: 'W-UNIT', scope: 'target-test-process',
    cpuBasis: 'logical-cpu-capacity-share', rssUnit: 'MB', logicalCpus: 8, sampleIntervalMs: 500, timeoutMs: 60000
  };
  assert.equal(core.validateDataset(collectionLike).ok, true);
  const mixedCollection = core.compareDatasets(shortSession, collectionLike);
  assert.equal(mixedCollection.resources.collectionChecked, true);
  assert.equal(mixedCollection.resources.comparable, false);
  assert.match(mixedCollection.resources.mismatchReasons.join('；'), /采集口径不一致（基线与候选分别为 W05 实时监控 与 W04 本地采集）/);
  assert.equal(mixedCollection.resources.anyAbnormal, false);

  const plainSynthetic = clone(shortSession);
  delete plainSynthetic.meta.monitor;
  plainSynthetic.meta.source = 'synthetic';
  plainSynthetic.meta.title = '普通合成对照';
  plainSynthetic.tasks[0].line = 'A';
  plainSynthetic.tasks[0].id = 'A-X';
  plainSynthetic.tasks[0].tests[0].id = 'T-A-X';
  plainSynthetic.logs.forEach((log) => { log.taskId = 'A-X'; log.testId = 'T-A-X'; });
  plainSynthetic.logs = plainSynthetic.logs.filter((log) => log.level === 'info');
  assert.equal(core.validateDataset(plainSynthetic).ok, true);
  const mixedPlain = core.compareDatasets(plainSynthetic, shortSession);
  assert.equal(mixedPlain.resources.collectionChecked, true);
  assert.equal(mixedPlain.resources.comparable, false);
  assert.match(mixedPlain.resources.mismatchReasons.join('；'), /采集口径不一致（仅候选为 W05 实时监控）/);
  assert.equal(mixedPlain.resources.anyAbnormal, false);
});

function makeFakeTarget(settings, mode) {
  let exited = false;
  let exitInfo = { code: null, signal: null };
  let resolveExit;
  const exitPromise = new Promise((resolve) => { resolveExit = resolve; });
  let timer = null;
  let seq = 0;
  const finish = (code, signal) => {
    if (exited) return;
    exited = true;
    if (timer) clearInterval(timer);
    exitInfo = { code, signal };
    resolveExit(exitInfo);
    try { settings.onExit(exitInfo); } catch (error) { /* ignore */ }
  };
  const send = (message) => {
    if (message && message.type === 'w05-control' && message.action === 'stop') {
      setTimeout(() => finish(0, null), 5);
    }
    return true;
  };
  setTimeout(() => {
    if (exited) return;
    settings.onMessage({
      type: 'w05-ready',
      target: 'W-MONITOR',
      logicalCpus: 4,
      intervalMs: settings.intervalMs,
      workIntervalMs: 50
    });
    const emit = () => {
      if (exited) return;
      settings.onMessage({
        type: 'w05-sample',
        at: new Date().toISOString(),
        cpuPct: 12 + (seq % 4),
        memoryMB: 55 + (seq % 3),
        workCycles: seq,
        workIntervalMs: 50
      });
      seq += 1;
      if (mode === 'target-fail' && seq === 1) {
        setTimeout(() => finish(1, null), 10);
      }
    };
    emit();
    if (mode !== 'target-fail') timer = setInterval(emit, 40);
  }, 5);
  return {
    send,
    exitPromise,
    isExited() { return exited; },
    getExit() { return exitInfo; },
    sendSignal() { finish(null, 'SIGTERM'); },
    async terminate() { finish(null, 'SIGKILL'); }
  };
}

function makeFakePage(settings, mode) {
  let frames = 0;
  let closed = false;
  return {
    async applyFrame(frame) {
      if (closed) throw new Error('page-closed');
      frames += 1;
      if (mode === 'window-close' && frames === 2) {
        closed = true;
        setTimeout(() => settings.onWindowClosed(), 0);
      }
      return true;
    },
    async screenshot() { return true; },
    async readCspViolationCount() { return 0; },
    getDiagnostics() {
      return { framesApplied: frames, externalRequestsBlocked: 0, localFileRequests: 3, pageErrors: 0, consoleErrors: 0 };
    },
    isClosed() { return closed; },
    async close() { closed = true; return true; }
  };
}

function makeControlledTarget(settings, mode) {
  let exited = false;
  let exitInfo = { code: null, signal: null };
  let resolveExit;
  const exitPromise = new Promise((resolve) => { resolveExit = resolve; });
  let timer = null;
  let seq = 0;
  let firstAtMs = null;
  const finish = (code, signal) => {
    if (exited) return;
    exited = true;
    if (timer) clearInterval(timer);
    timer = null;
    exitInfo = { code, signal };
    resolveExit(exitInfo);
    try { settings.onExit(exitInfo); } catch (error) { /* ignore */ }
  };
  const send = (message) => {
    if (message && message.type === 'w05-control' && message.action === 'stop') {
      setTimeout(() => finish(0, null), 5);
    }
    return true;
  };
  const emitSample = (timestampMs) => {
    if (exited) return;
    settings.onMessage({
      type: 'w05-sample',
      at: new Date(timestampMs).toISOString(),
      cpuPct: 15 + (seq % 3),
      memoryMB: 55 + (seq % 2),
      workCycles: seq,
      workIntervalMs: 50
    });
    seq += 1;
  };
  setTimeout(() => {
    if (exited) return;
    settings.onMessage({
      type: 'w05-ready',
      target: 'W-MONITOR',
      logicalCpus: 4,
      intervalMs: settings.intervalMs,
      workIntervalMs: 50
    });
    if (mode === 'no-initial') return;
    firstAtMs = Date.now();
    emitSample(firstAtMs);
    if (mode === 'stall-after-first' || mode === 'coverage-gap') return;
    if (mode === 'clock-rollback') {
      setTimeout(() => emitSample(firstAtMs - 5000), 40);
      return;
    }
    timer = setInterval(() => emitSample(Date.now()), settings.intervalMs);
  }, 5);
  return {
    send,
    exitPromise,
    isExited() { return exited; },
    getExit() { return exitInfo; },
    sendSignal() { finish(null, 'SIGTERM'); },
    async terminate() { finish(null, 'SIGKILL'); }
  };
}

test('W05 会话生命周期清理：窗口关闭/目标失败保留真实结果、标记不完整并清理依赖', async () => {
  const evidenceDir = path.join(ROOT, 'evidence');
  fs.mkdirSync(evidenceDir, { recursive: true });
  for (const [mode, expectedStatus, expectedExit, expectSnapshot] of [
    ['window-close', 'window-closed', 2, true],
    ['target-fail', 'failed', 4, true]
  ]) {
    const dir = fs.mkdtempSync(path.join(evidenceDir, '.w05-unit-'));
    try {
      const result = await runMonitorSession({
        outputDir: dir,
        durationMs: 5000,
        intervalMs: 100,
        thresholds: { cpuPct: 70, memoryMB: 200 },
        headless: true,
        screenshots: false,
        locked: false
      }, {
        async openLivePage(options) {
          return makeFakePage(options, mode);
        },
        spawnTarget(settings) {
          return makeFakeTarget(settings, mode);
        }
      });
      assert.equal(result.status, expectedStatus);
      assert.equal(result.complete, false);
      assert.equal(result.exitCode, expectedExit);
      const report = JSON.parse(fs.readFileSync(path.join(dir, 'report.json'), 'utf8'));
      assert.equal(report.complete, false);
      assert.equal(report.status, expectedStatus);
      assert.equal(report.cleanup.targetExited, true);
      assert.equal(report.cleanup.browserClosed, true);
      assert.equal(report.cleanup.rawFilesClosed, true);
      assert.equal(report.cleanup.temporaryArtifactsRemoved, true);
      assert.equal(report.liveView.pageErrors, 0);
      assert.equal(JSON.stringify(report).includes(dir), false);
      assert.equal(JSON.stringify(report).includes(ROOT), false);
      if (expectSnapshot) {
        const snapshot = JSON.parse(fs.readFileSync(path.join(dir, 'snapshot.json'), 'utf8'));
        assert.equal(core.validateDataset(snapshot).ok, true, JSON.stringify(core.validateDataset(snapshot).errors));
        assert.equal(snapshot.meta.monitor.status, expectedStatus);
        assert.equal(snapshot.meta.monitor.complete, false);
        assert.equal(snapshot.tasks[0].status, 'failed');
        assert.equal(snapshot.tasks[0].failures.length, 1);
        assert.equal(snapshot.logs.some((log) => log.level === 'error' && log.id === 'L-W05-SESSION'), true);
        assert.equal(report.snapshotFile, 'snapshot.json');
      }
      assert.equal(report.cleanup.targetExitCode !== undefined, true);
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
});

test('W05 会话单调上限与采样停滞保护：无首样本/中途停滞/覆盖不足/时钟回退都有界失败清理，正常短监控按时完整结束', async () => {
  const evidenceDir = path.join(ROOT, 'evidence');
  fs.mkdirSync(evidenceDir, { recursive: true });
  const scenarios = [
    {
      name: 'no-initial',
      mode: 'no-initial',
      durationMs: 5000,
      intervalMs: 100,
      expectStatus: 'failed',
      expectError: 'w05-sample-stagnant',
      expectExit: 4,
      expectSnapshot: false,
      expectSamples: 0
    },
    {
      name: 'stall-after-first',
      mode: 'stall-after-first',
      durationMs: 5000,
      intervalMs: 100,
      expectStatus: 'failed',
      expectError: 'w05-sample-stagnant',
      expectExit: 4,
      expectSnapshot: true,
      expectSamples: 1
    },
    {
      name: 'coverage-gap',
      mode: 'coverage-gap',
      durationMs: 200,
      intervalMs: 1000,
      expectStatus: 'failed',
      expectError: 'w05-coverage-incomplete',
      expectExit: 4,
      expectSnapshot: true,
      expectSamples: 1
    },
    {
      name: 'clock-rollback',
      mode: 'clock-rollback',
      durationMs: 5000,
      intervalMs: 100,
      expectStatus: 'failed',
      expectError: 'w05-sample-order',
      expectExit: 4,
      expectSnapshot: true,
      expectSamples: 1
    }
  ];
  for (const scenario of scenarios) {
    const dir = fs.mkdtempSync(path.join(evidenceDir, '.w05-timing-'));
    try {
      const started = Date.now();
      const result = await runMonitorSession({
        outputDir: dir,
        durationMs: scenario.durationMs,
        intervalMs: scenario.intervalMs,
        thresholds: { cpuPct: 70, memoryMB: 200 },
        headless: true,
        screenshots: false,
        locked: false
      }, {
        async openLivePage(options) { return makeFakePage(options, 'none'); },
        spawnTarget(settings) { return makeControlledTarget(settings, scenario.mode); }
      });
      const elapsedWall = Date.now() - started;
      assert.equal(elapsedWall < 3500, true, scenario.name + ' 应有明确单调上限，实际 ' + elapsedWall + 'ms');
      assert.equal(result.status, scenario.expectStatus, scenario.name);
      assert.equal(result.exitCode, scenario.expectExit, scenario.name);
      const report = JSON.parse(fs.readFileSync(path.join(dir, 'report.json'), 'utf8'));
      assert.equal(report.status, scenario.expectStatus, scenario.name);
      assert.equal(report.complete, false, scenario.name);
      assert.equal(report.errorCode, scenario.expectError, scenario.name);
      assert.equal(report.durationSatisfied, false, scenario.name);
      assert.equal(report.sampleCount, scenario.expectSamples, scenario.name);
      assert.equal(report.cleanup.targetExited, true, scenario.name);
      assert.equal(report.cleanup.browserClosed, true, scenario.name);
      assert.equal(report.cleanup.rawFilesClosed, true, scenario.name);
      assert.equal(report.cleanup.temporaryArtifactsRemoved, true, scenario.name);
      const raw = fs.readFileSync(path.join(dir, 'samples.jsonl'), 'utf8').trim();
      const rawLines = raw ? raw.split('\n').map((line) => JSON.parse(line)) : [];
      assert.equal(rawLines.length, scenario.expectSamples, scenario.name);
      rawLines.forEach((item, index) => assert.equal(item.seq, index));
      if (scenario.expectSnapshot) {
        assert.equal(report.snapshotFile, 'snapshot.json');
        const snapshot = JSON.parse(fs.readFileSync(path.join(dir, 'snapshot.json'), 'utf8'));
        const validated = core.validateDataset(snapshot);
        assert.equal(validated.ok, true, scenario.name + ' ' + JSON.stringify(validated.errors));
        assert.equal(snapshot.meta.monitor.status, 'failed', scenario.name);
        assert.equal(snapshot.meta.monitor.complete, false, scenario.name);
        assert.equal(snapshot.resources.samples.length, scenario.expectSamples, scenario.name);
        assert.equal(snapshot.tasks[0].status, 'failed', scenario.name);
      } else {
        assert.equal(report.snapshotFile, null, scenario.name);
      }
    } finally {
      fs.rmSync(dir, { recursive: true, force: true });
    }
  }
  // 正常短监控（间隔小于时长）：按时完整结束，真实首末覆盖，未经伪造补点。
  const normalDir = fs.mkdtempSync(path.join(evidenceDir, '.w05-timing-'));
  try {
    const started = Date.now();
    const result = await runMonitorSession({
      outputDir: normalDir,
      durationMs: 600,
      intervalMs: 100,
      thresholds: { cpuPct: 70, memoryMB: 200 },
      headless: true,
      screenshots: false,
      locked: false
    }, {
      async openLivePage(options) { return makeFakePage(options, 'none'); },
      spawnTarget(settings) { return makeControlledTarget(settings, 'normal-short'); }
    });
    const elapsedWall = Date.now() - started;
    assert.equal(elapsedWall < 2500, true, '正常短监控不应显著超时：' + elapsedWall);
    assert.equal(result.status, 'limit-reached');
    assert.equal(result.complete, true);
    assert.equal(result.exitCode, 0);
    const report = JSON.parse(fs.readFileSync(path.join(normalDir, 'report.json'), 'utf8'));
    assert.equal(report.status, 'limit-reached');
    assert.equal(report.complete, true);
    assert.equal(report.durationSatisfied, true);
    assert.equal(report.elapsedMs >= 600, true);
    assert.equal(report.coverageMs >= 600, true);
    assert.equal(report.monotonicCoverageMs >= 600, true);
    assert.equal(report.pauseCount, 0);
    assert.equal(report.anomalyCount, 0);
    assert.equal(report.cleanup.targetExited, true);
    assert.equal(report.cleanup.browserClosed, true);
    assert.equal(report.cleanup.rawFilesClosed, true);
    const rawLines = fs.readFileSync(path.join(normalDir, 'samples.jsonl'), 'utf8').trim().split('\n').map((line) => JSON.parse(line));
    assert.equal(rawLines.length, report.sampleCount);
    rawLines.forEach((item, index) => {
      assert.equal(item.seq, index);
      if (index > 0) assert.equal(Date.parse(item.at) > Date.parse(rawLines[index - 1].at), true);
    });
    const snapshot = JSON.parse(fs.readFileSync(path.join(normalDir, 'snapshot.json'), 'utf8'));
    const validated = core.validateDataset(snapshot);
    assert.equal(validated.ok, true, JSON.stringify(validated.errors));
    assert.equal(snapshot.meta.monitor.status, 'limit-reached');
    assert.equal(snapshot.meta.monitor.complete, true);
    assert.equal(snapshot.tasks[0].status, 'passed');
  } finally {
    fs.rmSync(normalDir, { recursive: true, force: true });
  }
});

test('W05 长测完成判定与默认配置：1800 秒严格门槛、覆盖足时、无暂停与清理证据', () => {
  assert.equal(W05_DEFAULTS.longDurationSeconds, 1800);
  const required = 1800 * 1000;
  const good = {
    complete: true,
    status: 'limit-reached',
    elapsedMs: 1802000,
    coverageMs: 1800000,
    monotonicCoverageMs: 1800100,
    durationSatisfied: true,
    pauseCount: 0,
    cleanup: {
      targetExited: true,
      browserClosed: true,
      rawFilesClosed: true,
      temporaryArtifactsRemoved: true
    }
  };
  const ok = evaluateLongRunCompletion(good, required);
  assert.equal(ok.complete, true);
  assert.deepEqual(ok.reasons, []);
  assert.equal(evaluateLongRunCompletion({ ...good, elapsedMs: 1799999 }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, coverageMs: 1799999 }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, monotonicCoverageMs: 1799999 }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, monotonicCoverageMs: undefined }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, durationSatisfied: false }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, pauseCount: 1 }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, status: 'stopped' }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({ ...good, complete: false }, required).complete, false);
  assert.equal(evaluateLongRunCompletion({
    ...good,
    cleanup: { ...good.cleanup, targetExited: false }
  }, required).complete, false);
  assert.match(evaluateLongRunCompletion({ ...good, coverageMs: 1000 }, required).reasons.join('；'), /覆盖不足/);
  assert.match(evaluateLongRunCompletion({ ...good, cleanup: { ...good.cleanup, browserClosed: false } }, required).reasons.join('；'), /清理证据不完整/);
});

test('W05 最大时长与收尾余量边界：输入上限 3500 秒预留余量、格式上限 3600 秒不截断实际值、1800 秒可用', () => {
  assert.equal(W05_DEFAULTS.longDurationSeconds, 1800);
  assert.equal(W05_DEFAULTS.maxDurationSeconds, 3500);
  assert.equal(W05_DEFAULTS.maxDurationMs, 3500000);
  assert.equal(W05_DEFAULTS.finishGraceCapMs, 1500);
  assert.equal(W05_DEFAULTS.snapshotFormatMaxDurationMs, 3600000);
  assert.equal(W05_DEFAULTS.maxDurationMs + W05_DEFAULTS.finishGraceCapMs < W05_DEFAULTS.snapshotFormatMaxDurationMs, true);
  assert.equal(W05_DEFAULTS.maxDurationMs + finishGraceMs(1000) + 500 <= W05_DEFAULTS.snapshotFormatMaxDurationMs, true);
  assert.equal(finishGraceMs(100), 500);
  assert.equal(finishGraceMs(250), 500);
  assert.equal(finishGraceMs(1000), 1250);
  assert.equal(finishGraceMs(60000), 1500);
  assert.equal(sampleStagnationLimitMs(100), 1200);
  assert.equal(sampleStagnationLimitMs(1000), 2250);
  assert.equal(initialSampleStallMs(100), 600);
  assert.equal(initialSampleStallMs(1000), 1500);
  assert.equal(initialSampleStallMs(60000), 1500);

  // 3500 秒请求 + 最大收尾宽限/轮询余量仍可导出为有效 v1.0+monitor 快照，实际值不被截断。
  const nearMaxElapsed = W05_DEFAULTS.maxDurationMs + W05_DEFAULTS.finishGraceCapMs;
  const startMs = Date.parse('2026-12-16T20:00:00.000Z');
  const full = buildFullMonitorSnapshot({ count: 12, startAt: new Date(startMs).toISOString(), hashChar: '3' });
  const maxDurationSnapshot = cloneAndSetDuration(full, nearMaxElapsed);
  const validated = core.validateDataset(maxDurationSnapshot);
  assert.equal(validated.ok, true, JSON.stringify(validated.errors));
  assert.equal(maxDurationSnapshot.meta.monitor.durationMs, nearMaxElapsed);
  const tooLong = cloneAndSetDuration(full, W05_DEFAULTS.snapshotFormatMaxDurationMs + 1);
  assert.equal(core.validateDataset(tooLong).ok, false);
  assert.equal(buildSnapshotDurationRejected(tooLong), true);

  function cloneAndSetDuration(source, durationMs) {
    const snapshot = JSON.parse(JSON.stringify(source.built.snapshot));
    snapshot.meta.monitor.durationMs = durationMs;
    snapshot.meta.monitor.endedAt = new Date(Date.parse(snapshot.meta.monitor.startedAt) + durationMs).toISOString();
    snapshot.meta.generatedAt = snapshot.meta.monitor.endedAt;
    snapshot.tasks[0].updatedAt = snapshot.meta.monitor.endedAt;
    snapshot.tasks[0].tests[0].durationMs = Math.min(durationMs, 3600000);
    snapshot.logs.forEach((log) => { log.at = snapshot.meta.monitor.endedAt; });
    delete snapshot.meta.monitor.rawSamplesSha256;
    snapshot.meta.monitor.rawSamplesSha256 = '3'.repeat(64);
    return snapshot;
  }
  function buildSnapshotDurationRejected(snapshot) {
    const input = {
      startedAt: snapshot.meta.monitor.startedAt,
      endedAt: snapshot.meta.monitor.endedAt,
      durationMs: snapshot.meta.monitor.durationMs,
      status: snapshot.meta.monitor.status,
      complete: snapshot.meta.monitor.complete,
      logicalCpus: snapshot.meta.monitor.logicalCpus,
      intervalMs: snapshot.meta.monitor.intervalMs,
      thresholds: snapshot.meta.monitor.thresholds,
      rawSamplesSha256: snapshot.meta.monitor.rawSamplesSha256,
      rawSampleCount: snapshot.meta.monitor.sampleCount,
      snapshotSamples: snapshot.resources.samples,
      anomalies: [],
      totalAnomalyCount: 0,
      pauseCount: 0
    };
    try {
      buildMonitorSnapshot(input);
      return false;
    } catch (error) {
      return true;
    }
  }
});

test('W05 核心校验时区缓存：重复固定样例只构造一次 Intl，非法时区仍拒绝，任意输入缓存有界', () => {
  const source = read('assets/workbench-core.js');
  const context = vm.createContext({ TextEncoder, console });
  vm.runInContext(`
    globalThis.__intlCounts = { dtf: 0, nf: 0 };
    (() => {
      const OriginalDateTimeFormat = Intl.DateTimeFormat;
      const OriginalNumberFormat = Intl.NumberFormat;
      Intl.DateTimeFormat = function (...args) {
        globalThis.__intlCounts.dtf += 1;
        return new OriginalDateTimeFormat(...args);
      };
      Intl.NumberFormat = function (...args) {
        globalThis.__intlCounts.nf += 1;
        return new OriginalNumberFormat(...args);
      };
    })();
  `, context);
  vm.runInContext(source, context, { filename: 'workbench-core.js' });
  const instrumented = context.WorkbenchCore;
  const rawSample = JSON.parse(read('data/sample.json'));
  const clone = (value) => JSON.parse(JSON.stringify(value));

  // 同一固定样例重复校验 200 次（等于旧实现 200 次 Intl.DateTimeFormat 构造）：仅首次构造。
  let firstNormalized = null;
  for (let i = 0; i < 200; i += 1) {
    const validated = instrumented.validateDataset(clone(rawSample));
    assert.equal(validated.ok, true, JSON.stringify(validated.errors));
    if (i === 0) firstNormalized = validated.dataset;
    else assert.deepEqual(validated.dataset, firstNormalized);
  }
  assert.equal(context.__intlCounts.dtf, 1);
  assert.equal(
    JSON.stringify(instrumented.validateDataset(clone(rawSample)).dataset),
    JSON.stringify(core.validateDataset(clone(rawSample)).dataset)
  );
  assert.equal(instrumented.validateDataset(clone(rawSample)).ok, true);
  assert.equal(context.__intlCounts.nf, 0);

  // 非法时区仍被拒绝且同类结果缓存，不因缓存改变错误语义/泄露输入值。
  const invalidZone = 'Not/A_Real_Zone';
  for (let i = 0; i < 5; i += 1) {
    const invalid = clone(rawSample);
    invalid.meta.timezone = invalidZone;
    const validated = instrumented.validateDataset(invalid);
    assert.equal(validated.ok, false);
    assert.equal(validated.errors.some((entry) => entry.path === '$.meta.timezone'), true);
    assert.equal(JSON.stringify(validated.errors).includes(invalidZone), false);
  }
  assert.equal(context.__intlCounts.dtf, 2);

  // 任意数量不同合法时区不会无限增长：缓存以固定上限 FIFO 淘汰。80 个不同时区后，
  // 最早条目应已被淘汰（再次校验需新构造），最近的条目仍命中（不再构造）。
  const supported = Intl.supportedValuesOf('timeZone');
  assert.equal(supported.length >= 80, true);
  const beforeDistinct = context.__intlCounts.dtf;
  for (let i = 0; i < 80; i += 1) {
    const dataset = clone(rawSample);
    dataset.meta.timezone = supported[i];
    const validated = instrumented.validateDataset(dataset);
    assert.equal(validated.ok, true, supported[i] + ': ' + JSON.stringify(validated.errors));
  }
  const afterDistinct = context.__intlCounts.dtf;
  assert.equal(afterDistinct - beforeDistinct, 80);
  const oldest = clone(rawSample);
  oldest.meta.timezone = supported[0];
  assert.equal(instrumented.validateDataset(oldest).ok, true);
  const afterOldest = context.__intlCounts.dtf;
  assert.equal(afterOldest - afterDistinct, 1, '最早时区应因固定上限 FIFO 缓存被淘汰');
  const newest = clone(rawSample);
  newest.meta.timezone = supported[79];
  assert.equal(instrumented.validateDataset(newest).ok, true);
  assert.equal(context.__intlCounts.dtf, afterOldest, '最近时区应仍命中缓存');
});

test('W05 静态安全审计：独立实时页仅受控本地事件、无联网/存储/动态 HTML，工作台入口常显且区分口径', () => {
  const html = read('monitor.html');
  assert.match(html, /<html lang="zh-CN">/);
  assert.match(html, /Content-Security-Policy/);
  const csp = html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];
  for (const directive of ["default-src 'none'", "script-src 'self'", "style-src 'self'", "img-src 'self' data:", "font-src 'self'", "connect-src 'none'", "object-src 'none'", "frame-src 'none'", "base-uri 'none'", "form-action 'none'"]) {
    assert.equal(csp.includes(directive), true, 'monitor CSP 缺少 ' + directive);
  }
  assert.equal(/unsafe-inline|unsafe-eval/.test(csp), false);
  const scripts = [...html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
  assert.equal(scripts.length, 1);
  assert.equal((scripts[0][1].match(/\bsrc="([^"]+)"/) || [])[1], 'assets/monitor.js');
  assert.equal(scripts[0][2].trim(), '');
  assert.equal(/<style\b/i.test(html), false);
  assert.equal(/\sstyle\s*=/i.test(html), false);
  assert.equal(/\son[a-z]+\s*=/i.test(html), false);
  assert.equal(/<a\b/i.test(html), false);
  assert.equal(/<iframe\b|<object\b|<embed\b/i.test(html), false);
  assert.equal(/https?:\/\//i.test(html), false);
  assert.match(html, /assets\/monitor\.css/);

  const js = read('assets/monitor.js');
  for (const token of [
    'innerHTML', 'outerHTML', 'insertAdjacentHTML', 'outerText', 'document.write',
    'eval(', 'new Function', 'fetch(', 'XMLHttpRequest', 'WebSocket', 'EventSource',
    'sendBeacon', 'localStorage', 'sessionStorage', 'indexedDB', 'document.cookie',
    'window.open', 'location.href', 'location.assign', 'location.replace',
    'postMessage', 'Date.now(', 'Math.random('
  ]) {
    assert.equal(js.includes(token), false, 'monitor.js 不应包含 ' + token);
  }
  assert.equal(/setAttribute\(\s*['"]style['"]/.test(js), false);
  assert.equal(/https?:\/\//.test(js.replaceAll('http://www.w3.org/2000/svg', '')), false);
  assert.match(js, /window\.W05Monitor = Object\.freeze\(/);
  assert.match(js, /applyFrame/);
  assert.match(js, /w05SendControl/);

  const css = read('assets/monitor.css');
  assert.equal(/@import/i.test(css), false);
  assert.equal(/url\(/i.test(css), false);
  assert.equal(/https?:\/\//i.test(css), false);

  const index = read('index.html');
  assert.match(index, /id="w05Entry"/);
  assert.match(index, /node spikes\/workbench\/tools\/monitor-run\.mjs/);
  assert.match(index, /node spikes\/workbench\/tools\/w05-long-run\.mjs/);
  const entry = index.slice(index.indexOf('id="w05Entry"'), index.indexOf('class="overview-grid"'));
  assert.match(entry, /实时/);
  assert.match(entry, /离线/);
  assert.match(entry, /合成/);
  assert.match(entry, /monitor\.html/);
  assert.equal(/<a\b/i.test(entry), false);
  assert.equal(/\son[a-z]+\s*=/i.test(entry), false);
  assert.equal(/https?:\/\//i.test(entry), false);

  const target = read('tools/w05-target.mjs');
  assert.equal(/\bexec(Sync|File)?\s*\(/.test(target), false);
  assert.equal(/\bspawn\s*\(/.test(target), false);
  assert.equal(/\bfork\s*\(/.test(target), false);
  assert.equal(/node:(http|https|net|tls|dgram)/.test(target), false);
  assert.match(target, /target: TARGET_ID/);
  const session = read('tools/w05-session.mjs');
  assert.equal(/\bexec(Sync|File)?\s*\(/.test(session), false);
  assert.equal(/shell\s*:\s*true/.test(session), false);
  assert.equal(/https?:\/\//.test(session.replaceAll('http://www.w3.org/2000/svg', '')), false);
  assert.equal(/node:(http|https|net|tls|dgram)/.test(read('tools/monitor-run.mjs')), false);
  assert.equal(/listen\s*\(/.test(read('tools/w05-browser.mjs')), false);
});
