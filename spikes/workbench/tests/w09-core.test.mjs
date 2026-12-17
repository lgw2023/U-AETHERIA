import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = loadWorkbenchCore();
const HEX_A = 'a'.repeat(64);
const HEX_COMMIT = '1'.repeat(40);
const HEX_COMMIT_2 = '2'.repeat(40);
const VERSION = core.w09VersionFromGit(HEX_COMMIT, false, '2026-12-20T00:00:00.000Z');
const VERSION_2 = core.w09VersionFromGit(HEX_COMMIT_2, false, '2026-12-20T00:00:00.000Z');

function iso(ms) { return new Date(ms).toISOString(); }
function day1Base() { return Date.parse('2026-12-20T01:00:00.000Z'); }
function rec(id, status, durationMs) { return { id, status, durationMs }; }

function realLine(line, records, opts = {}) {
  const spec = core.W07_BUILTIN_SPECS[line] || {};
  const startedAt = opts.startedAt || '2026-12-20T01:00:00.000Z';
  const endedAt = opts.endedAt || '2026-12-20T01:00:01.000Z';
  const failed = records.some((r) => r.status === 'failed');
  const status = opts.status || (failed ? 'failed' : 'passed');
  return {
    line,
    sourceType: 'redacted-local',
    targetId: opts.targetId || spec.targetId,
    targetLabel: line + ' 受控测试线',
    targetKind: spec.targetKind || 'existing-suite',
    status,
    cause: opts.cause || 'none',
    profile: opts.profile === undefined ? spec.profile : opts.profile,
    startedAt, endedAt,
    durationMs: 100,
    exitCode: status === 'failed' ? 1 : (status === 'incomplete' ? null : 0),
    version: { adapterVersion: '1.0', targetVersion: opts.targetVersion || 'target-v1', targetHash: HEX_A },
    testRecords: records,
    resource: {
      available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
      rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
      summary: { cpuAvgPct: 10, memoryPeakMB: 80, cpuTimeMs: 20 },
      samples: [{ at: endedAt, cpuPct: 10, memoryMB: 80 }], reason: null
    },
    gaps: [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  };
}

function unavailableLine(line, targetId) {
  return {
    line, sourceType: 'unavailable', targetId,
    targetLabel: line + ' 未接入实际生产者', targetKind: 'unavailable',
    status: 'not-run', cause: 'not-integrated', profile: null,
    startedAt: '2026-12-20T01:00:00.000Z', endedAt: '2026-12-20T01:00:00.000Z',
    durationMs: 0, exitCode: null,
    version: { adapterVersion: '1.0', targetVersion: 'unavailable', targetHash: null },
    testRecords: [],
    resource: { available: false, scope: null, method: null, rssUnit: null, cpuBasis: null, logicalCpus: null, summary: null, samples: [], reason: '未运行' },
    gaps: [{ code: 'not-integrated', text: '未接入' }, { code: 'resource-unavailable', text: '未采集资源' }]
  };
}

function defaultTests() {
  return {
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40),
      rec('A-REF-05', 'passed', 50)
    ],
    R: [rec('R-REF-01', 'passed', 8)],
    H: [rec('H-REF-01', 'passed', 5)],
    iOS: [rec('IOS-REF-01', 'passed', 6)]
  };
}

function makeReceipt(roundId, generatedAt, testMap, opts = {}) {
  const ms = Date.parse(generatedAt);
  const lines = [];
  const startedAt = opts.startedAt || iso(ms - 2000);
  const endedAt = opts.endedAt || iso(ms - 1000);
  for (const line of ['A', 'R', 'H', 'iOS']) {
    if (opts.omitLines && opts.omitLines.includes(line)) continue;
    const tests = (testMap && testMap[line]) ? testMap[line] : defaultTests()[line];
    const lineOpts = { startedAt, endedAt };
    if (opts.targetVersions && opts.targetVersions[line]) lineOpts.targetVersion = opts.targetVersions[line];
    if (opts.lineOpts && opts.lineOpts[line]) Object.assign(lineOpts, opts.lineOpts[line]);
    lines.push(realLine(line, tests, lineOpts));
  }
  lines.push(unavailableLine('V', 'V-NO-PRODUCER'));
  lines.push(unavailableLine('T', 'T-NO-PRODUCER'));
  lines.push(unavailableLine('D', 'D-NO-PRODUCER'));
  lines.push(unavailableLine('W', 'W-WORKBENCH-OBS'));
  const built = core.w07BuildReceipt({
    kind: 'unified-real', roundId, title: 'W09 受控巡检回执', generatedAt, lines
  });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  return built.receipt;
}

function suite(overrides = {}) {
  const base = defaultTests();
  for (const [line, list] of Object.entries(overrides)) {
    if (line === 'A' && list === null) continue;
    base[line] = list;
  }
  return base;
}
function apply(state, receipt, opts = {}) {
  const version = opts.version || VERSION;
  const res = core.w09ApplyReceipt(state, receipt, {
    kind: opts.kind || 'initial',
    parentRoundKey: opts.parentRoundKey || null,
    version,
    executed: opts.executed === undefined ? true : opts.executed
  });
  assert.equal(res.ok, true, JSON.stringify(res.errors || res));
  return res;
}
function applyMeta(state, receipt, opts = {}) {
  const meta = {
    kind: opts.kind || 'initial',
    parentRoundKey: opts.parentRoundKey || null,
    version: opts.version || VERSION,
    executed: opts.executed === undefined ? true : opts.executed
  };
  if (opts.crossCommitBaselineSha) meta.crossCommitBaselineSha = opts.crossCommitBaselineSha;
  const res = core.w09ApplyReceipt(state, receipt, meta);
  assert.equal(res.ok, true, JSON.stringify(res.errors || res));
  return res;
}
function findAlert(state, type, line, testId) {
  const alias = testId ? core.w08TestAliasFor(line, testId) : null;
  return state.alerts.find((a) => a.type === type && a.line === line && (alias === null || a.testAlias === alias)) || null;
}
function applyRetest(state, parentKey, generatedAt, testMap, opts = {}) {
  const receipt = makeReceipt(opts.roundId || ('w09-test-retest-' + Date.parse(generatedAt)), generatedAt, testMap, opts);
  return apply(state, receipt, { kind: 'retest', parentRoundKey: parentKey, version: opts.version || VERSION, executed: opts.executed });
}
function applyInitial(state, roundId, generatedAt, testMap, opts = {}) {
  const receipt = makeReceipt(roundId, generatedAt, testMap, opts);
  return apply(state, receipt, { version: opts.version || VERSION, executed: opts.executed });
}

function buildThreeBaseline(overrides = {}) {
  let state = null;
  const base = day1Base();
  for (let i = 0; i < 3; i += 1) {
    const tests = suite(overrides[i] || {});
    const res = applyInitial(state, 'w09-core-base-run-' + (i + 1), iso(base + i * 3600 * 1000), tests);
    state = res.state;
  }
  return state;
}

test('W09 合成演示：状态/日报/样例/回读一致，模拟复验与实测严格隔离且不含原始标识', () => {
  const state = core.w09BuildSyntheticState();
  assert.equal(state.format, core.W09_STATE_FORMAT);
  assert.equal(state.synthetic, true);
  assert.equal(state.sourceMode, 'synthetic');
  assert.equal(state.runs.length, 9);
  assert.equal(state.baseline.status, 'fixed');
  assert.equal(state.baseline.runKeys.length, 3);
  assert.equal(state.baseline.version.source, 'synthetic-demo');
  assert.equal(state.alerts.length, 8);
  const statuses = new Set(state.alerts.map((a) => a.status));
  for (const expected of ['pending', 'persistent', 'recovered', 'recurrence', 'coverage_missing']) {
    assert.equal(statuses.has(expected), true, 'missing synthetic status ' + expected);
  }
  const types = new Set(state.alerts.map((a) => a.type));
  for (const expected of ['failure', 'slowdown', 'coverage_missing', 'compatibility']) {
    assert.equal(types.has(expected), true, 'missing synthetic type ' + expected);
  }
  assert.equal(state.alerts.every((a) => a.demo === true && a.excludedFromReal === true), true);
  assert.equal(state.alerts.every((a) => a.initialJudgement.execution === 'simulated-demo' && a.initialJudgement.executed === false && a.initialJudgement.synthetic === true), true);
  const withRetests = state.alerts.filter((a) => a.retests.length > 0);
  assert.equal(withRetests.length, 6);
  assert.equal(withRetests.every((a) => a.retests.every((r) => r.execution === 'simulated-demo' && r.executed === false && r.synthetic === true)), true);
  const serialized = core.w09SerializeState(state);
  assert.equal(core.parseW09StateText(serialized).ok, true);
  for (const sentinel of ['SYN-A-01', 'A-W09-SYNTH', 'w09-synth-demo-r1', 'w09-synth-ios-v1']) {
    assert.equal(serialized.includes(sentinel), false, 'raw synthetic identifier leaked: ' + sentinel);
  }
  const sampleText = fs.readFileSync(path.join(ROOT, 'data', 'w09-synthetic-patrol-state.json'), 'utf8');
  assert.equal(sampleText, serialized, 'sample file must equal deterministic core output');
  const r1 = core.w09BuildDailyReport(state, '2026-12-18');
  const r2 = core.w09BuildDailyReport(state, '2026-12-19');
  assert.equal(r1.ok && r2.ok, true);
  // 日报按 UTC 日末快照还原：day1 仅含当时已知的 4 条告警/1 次复验，不带 day2 的复发/恢复/复验/抖动消退/未来字段。
  assert.equal(r1.report.asOfMode, 'utc-day-end');
  assert.equal(r1.report.asOfCutoff, '2026-12-18T23:59:59.999Z');
  assert.equal(r1.report.generatedAt, '2026-12-18T11:05:02.000Z');
  assert.equal(r1.report.historyRestorable, true);
  assert.deepEqual(Array.from(r1.report.historyRestoreIssues), []);
  assert.equal(r1.report.unrestorableAlertCount, 0);
  assert.match(r1.report.stateSnapshotNote, /完整当前状态快照/);
  assert.equal(r1.report.state.runs.length, 9);
  assert.equal(r1.report.state.alerts.length, 8);
  assert.equal(r1.report.alerts.length, 4);
  assert.equal(r1.report.followUpAlerts.length, 4);
  assert.equal(r1.report.summary.alertsTotal, 4);
  assert.equal(r1.report.summary.followUpCount, 4);
  assert.equal(r1.report.summary.stateAlertsTotal, 4);
  assert.equal(r1.report.summary.stateFollowUpAlerts, 4);
  assert.equal(r1.report.summary.stateTotalOccurrences, 4);
  assert.equal(r1.report.summary.stateMergedOccurrences, 0);
  assert.equal(r1.report.summary.dayNewAlertCount, 4);
  assert.equal(r1.report.summary.dayRecoveredCount, 0);
  assert.equal(r1.report.summary.dayRecurrenceCount, 0);
  assert.equal(r1.report.summary.recoveredCount, 0);
  assert.equal(r1.report.summary.recurrenceCount, 0);
  assert.equal(r1.report.summary.coverageMissingCount, 0);
  assert.equal(r1.report.summary.transientNoiseRecoveredCount, 0);
  assert.equal(r1.report.summary.dayRetestCount, 4);
  assert.equal(r1.report.summary.dayRetestStillAnomalous, 1);
  assert.equal(r1.report.retestsOnDay.length, 4);
  assert.equal(r1.report.retestsOnDay.every((rt) => rt.day === '2026-12-18'), true);
  assert.equal(r1.report.recoveredOnDay.length, 0);
  assert.equal(r1.report.recurrenceOnDay.length, 0);
  assert.equal(r1.report.patrolHealth.runsTotal, 5);
  assert.equal(r1.report.patrolHealth.primaryRuns, 4);
  assert.equal(r1.report.patrolHealth.retestRuns, 1);
  assert.equal(r1.report.patrolHealth.lastRunAt, '2026-12-18T11:05:02.000Z');
  assert.equal(r1.report.baseline.status, 'fixed');
  assert.equal(r1.report.baseline.sampleRuns, 3);
  assert.equal(r1.report.baseline.fixedAt, '2026-12-18T10:00:02.000Z');
  assert.equal(r1.report.executionSummary.simulatedRuns, 5);
  assert.equal(r1.report.executionSummary.realExecutedRuns, 0);
  assert.equal(r1.report.sourceLabel.includes('合成演示'), true);
  assert.equal(r1.report.alerts.every((a) => a.firstSeenDay === '2026-12-18' && a.lastSeenDay === '2026-12-18' && a.updatedDay === '2026-12-18'), true);
  assert.equal(r1.report.alerts.every((a) => a.recurrenceCount === 0 && a.asOfRestorable === true && a.retests.length === 1 && a.retestSummary.total === 1), true);
  assert.equal(r1.report.alerts.every((a) => a.retests.every((rt) => rt.day === '2026-12-18')), true);
  assert.equal(r1.report.alerts.every((a) => a.evidenceRefs.every((ref) => ref.day <= '2026-12-18')), true);
  assert.equal(r1.report.alerts.some((a) => a.status === 'recovered' || a.status === 'recurrence'), false);
  assert.equal(r1.report.alerts.some((a) => a.transientNoise === true), false);
  const r1Display = JSON.stringify({
    alerts: r1.report.alerts, retestsOnDay: r1.report.retestsOnDay, recoveredOnDay: r1.report.recoveredOnDay,
    recurrenceOnDay: r1.report.recurrenceOnDay, patrolHealth: r1.report.patrolHealth, baseline: r1.report.baseline,
    summary: r1.report.summary, gaps: r1.report.gaps, knownGaps: r1.report.knownGaps,
    sourceLabel: r1.report.sourceLabel, executionSummary: r1.report.executionSummary,
    comparisonCommits: r1.report.comparisonCommits, generatedAt: r1.report.generatedAt
  });
  assert.equal(r1Display.includes('2026-12-19'), false, 'day1 display fields must not contain future day values');
  const r1md = core.w09RenderDailyMarkdown(r1.report);
  assert.equal(r1md.includes('2026-12-19'), false, 'day1 markdown must not contain future day values');
  assert.match(r1md, /完整状态快照/);
  const r1json = core.w09SerializeDailyReportJson(r1.report);
  assert.ok(r1json);
  const r1parsed = core.parseW09DailyReportText(r1json);
  assert.equal(r1parsed.ok, true);
  assert.equal(r1parsed.report.alerts.length, 4);
  assert.equal(r1parsed.report.stateFingerprint, r2.report.stateFingerprint);
  // 无记录日：无未来/过去回填，如实显示数据缺口。
  const r0 = core.w09BuildDailyReport(state, '2026-12-17');
  assert.equal(r0.ok, true);
  assert.equal(r0.report.alerts.length, 0);
  assert.equal(r0.report.summary.alertsTotal, 0);
  assert.equal(r0.report.baseline.status, 'none');
  assert.equal(r0.report.patrolHealth.status, 'no-data');
  assert.equal(r0.report.gapCodes.includes('no-patrol-runs'), true);
  assert.equal(r0.report.runs.length, 0);
  assert.equal(r2.report.alerts.length, 8);
  assert.equal(r2.report.summary.alertsTotal, 8);
  assert.equal(r2.report.summary.dayNewAlertCount, 4);
  assert.equal(r2.report.summary.dayRecoveredCount, 4);
  assert.equal(r2.report.summary.dayRecurrenceCount, 1);
  assert.equal(r2.report.summary.followUpCount, 5);
  assert.equal(r2.report.summary.pendingCount, 2);
  assert.equal(r2.report.summary.persistentCount, 1);
  assert.equal(r2.report.summary.recurrenceCount, 1);
  assert.equal(r2.report.summary.coverageMissingCount, 1);
  assert.equal(r2.report.summary.recoveredCount, 3);
  assert.equal(r2.report.summary.confirmedRegressionCount, 2);
  assert.equal(r2.report.summary.transientNoiseRecoveredCount, 1);
  assert.equal(r2.report.gaps.some((g) => g.code === 'synthetic-demo'), true);
  assert.deepEqual(Array.from(r2.report.knownGaps.map((g) => g.line)), ['V', 'T', 'D', 'W']);
  assert.equal(r2.report.state.archive.projectSummary, null);
  assert.equal(r2.report.state.archive.targetCommit, null);
  assert.ok(r2.report.projectSummaryNote.includes('语义隔离'));
  const json1 = core.w09SerializeDailyReportJson(r2.report);
  const json2 = core.w09SerializeDailyReportJson(r2.report);
  assert.equal(json1, json2);
  const md1 = core.w09RenderDailyMarkdown(r2.report);
  const md2 = core.w09RenderDailyMarkdown(r2.report);
  assert.equal(md1, md2);
  assert.match(md1, /UTC/);
  assert.match(md1, /合成演示/);
  assert.match(md1, /复验/);
  const parsed = core.parseW09DailyReportText(json1);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.report.stateFingerprint, r2.report.stateFingerprint);
  assert.equal(parsed.report.stateFingerprint, core.w09BuildDailyReport(state, '2026-12-19').report.stateFingerprint);
  assert.equal(parsed.report.alerts.length, state.alerts.length);
  assert.equal(JSON.stringify(parsed.report).includes('SYN-A-01'), false);
});

test('W09 受控真实轮次：合成状态与实测状态拒绝混入，Git 版本不可伪造', () => {
  const synthetic = core.w09BuildSyntheticState();
  const realReceipt = makeReceipt('w09-core-mix-real-1', '2026-12-20T01:00:00.000Z', defaultTests());
  const mixed1 = core.w09ApplyReceipt(synthetic, realReceipt, { kind: 'initial', parentRoundKey: null, version: VERSION, executed: true });
  assert.equal(mixed1.ok, false);
  const realState = apply(null, realReceipt, { version: VERSION }).state;
  const syntheticReceipt = core.buildW07SyntheticReceipt();
  assert.ok(syntheticReceipt);
  const mixed2 = core.w09ApplyReceipt(realState, syntheticReceipt, { kind: 'initial', parentRoundKey: null, version: core.w09UnboundVersion('synthetic-demo'), executed: false });
  assert.equal(mixed2.ok, false);
  const badVersion = { source: 'replay-archive-unbound', gitAvailable: false, gitCommit: HEX_COMMIT, gitDirty: false, capturedAt: null };
  const bad = core.w09ApplyReceipt(null, realReceipt, { kind: 'initial', parentRoundKey: null, version: badVersion, executed: true });
  assert.equal(bad.ok, false);
  assert.match(bad.errors[0].message, /版本/);
});

test('W09 固定基线与稳健性能防抖：单次抖动待确认、双阈值、复验不抹除初判、重复异常确认回归', () => {
  let state = buildThreeBaseline();
  assert.equal(state.baseline.status, 'fixed');
  assert.equal(state.baseline.runKeys.length, 3);
  const baseKeys = state.baseline.runKeys.slice();
  const t = day1Base();
  // 低于绝对阈值（<0.5ms）或相对阈值（<30%）不产生告警。
  const thresholdRun = suite({
    A: [
      rec('A-REF-01', 'passed', 10.4), rec('A-REF-02', 'passed', 21),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  state = applyInitial(state, 'w09-core-noise-1', iso(t + 4 * 3600 * 1000), thresholdRun).state;
  assert.equal(state.alerts.length, 0);
  // A-REF-01 首次 13.5ms（+35%，+3.5ms）为待确认抖动；单次不升级确认回归。
  const firstJitter = suite({
    A: [
      rec('A-REF-01', 'passed', 13.5), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const r6 = applyInitial(state, 'w09-core-noise-2', iso(t + 5 * 3600 * 1000), firstJitter);
  state = r6.state;
  let slow1 = findAlert(state, 'slowdown', 'A', 'A-REF-01');
  assert.equal(slow1.status, 'pending');
  assert.equal(slow1.confirmed, false);
  assert.equal(slow1.confirmationCount, 1);
  assert.equal(slow1.initialJudgement.durationMs, 13.5);
  assert.equal(slow1.initialJudgement.baselineMedianMs, 10);
  assert.equal(slow1.initialJudgement.baselineSamples, 3);
  let report = core.w09BuildDailyReport(state, '2026-12-20').report;
  assert.equal(report.summary.confirmedRegressionCount, 0);
  assert.equal(report.summary.pendingUnconfirmedCount, 1);
  // 复验正常：不抹除初判，不标恢复，仍待确认。
  state = applyRetest(state, r6.roundKey, iso(t + 5 * 3600 * 1000 + 60000), suite({
    A: [
      rec('A-REF-01', 'passed', 10.2), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  }), { roundId: 'w09-core-noise-retest-1' }).state;
  slow1 = findAlert(state, 'slowdown', 'A', 'A-REF-01');
  assert.equal(slow1.status, 'pending');
  assert.equal(slow1.retestSummary.notReproduced, 1);
  assert.equal(slow1.initialJudgement.durationMs, 13.5);
  assert.equal(slow1.initialJudgement.category, 'slowdown');
  // 下一独立正常轮次：单次抖动消退且不记为确认回归。
  state = applyInitial(state, 'w09-core-noise-3', iso(t + 6 * 3600 * 1000), suite()).state;
  slow1 = findAlert(state, 'slowdown', 'A', 'A-REF-01');
  assert.equal(slow1.status, 'recovered');
  assert.equal(slow1.transientNoise, true);
  assert.equal(slow1.confirmed, false);
  // A-REF-02 连续两次独立异常：待确认 → 持续确认回归；复验正常不能恢复。
  const slow2 = suite({
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 32),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const r7 = applyInitial(state, 'w09-core-noise-4', iso(t + 7 * 3600 * 1000), slow2);
  state = r7.state;
  let slow2Alert = findAlert(state, 'slowdown', 'A', 'A-REF-02');
  assert.equal(slow2Alert.status, 'pending');
  state = applyRetest(state, r7.roundKey, iso(t + 7 * 3600 * 1000 + 60000), suite(), { roundId: 'w09-core-noise-retest-2' }).state;
  slow2Alert = findAlert(state, 'slowdown', 'A', 'A-REF-02');
  assert.equal(slow2Alert.status, 'pending');
  assert.equal(slow2Alert.retestSummary.notReproduced, 1);
  state = applyInitial(state, 'w09-core-noise-5', iso(t + 8 * 3600 * 1000), slow2).state;
  slow2Alert = findAlert(state, 'slowdown', 'A', 'A-REF-02');
  assert.equal(slow2Alert.status, 'persistent');
  assert.equal(slow2Alert.confirmed, true);
  assert.equal(slow2Alert.occurrences, 2);
  assert.equal(slow2Alert.confirmationCount >= 2, true);
  report = core.w09BuildDailyReport(state, '2026-12-20').report;
  assert.equal(report.summary.confirmedRegressionCount, 1);
  assert.equal(report.summary.pendingUnconfirmedCount, 0);
  // 条件不满足的抖动（相对阈值满足但绝对阈值不足）不告警：基线 30ms 的 +50%（+15ms）会告警，但 +0.4ms 不告警。
  // 新测试项无基线样本：记录 insufficient-baseline gap，不判定退化。
  const withNewTest = suite({
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50),
      rec('A-NEW-99', 'passed', 999)
    ]
  });
  state = applyInitial(state, 'w09-core-noise-6', iso(t + 9 * 3600 * 1000), withNewTest).state;
  const lastRun = state.runs[state.runs.length - 1];
  assert.equal(lastRun.gaps.includes('insufficient-baseline'), true);
  assert.equal(findAlert(state, 'slowdown', 'A', 'A-NEW-99'), null);
  assert.deepEqual(state.baseline.runKeys, baseKeys);
  // 复验仍慢 → 由待确认升级为持续（真实/模拟通用逻辑）。
  const slow3 = suite({
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 40), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const r9 = applyInitial(state, 'w09-core-noise-7', iso(t + 10 * 3600 * 1000), slow3);
  state = r9.state;
  let a3 = findAlert(state, 'slowdown', 'A', 'A-REF-03');
  assert.equal(a3.status, 'pending');
  state = applyRetest(state, r9.roundKey, iso(t + 10 * 3600 * 1000 + 60000), slow3, { roundId: 'w09-core-noise-retest-3' }).state;
  a3 = findAlert(state, 'slowdown', 'A', 'A-REF-03');
  assert.equal(a3.status, 'persistent');
  assert.equal(a3.confirmed, true);
  assert.equal(a3.retestSummary.stillAnomalous, 1);
  assert.equal(a3.initialJudgement.durationMs, 40);
});

test('W09 失败/复验/恢复/复发生命周期与缺口、不兼容阻塞恢复', () => {
  let state = buildThreeBaseline();
  const t = day1Base();
  const failA1 = suite({
    A: [
      rec('A-REF-01', 'failed', 12), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const r4 = applyInitial(state, 'w09-core-fail-1', iso(t + 4 * 3600 * 1000), failA1);
  state = r4.state;
  let a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'pending');
  assert.equal(a1.classification, 'new_failure');
  assert.equal(a1.confirmed, false);
  assert.equal(a1.initialJudgement.state, 'failed');
  // 复验通过：保留初判失败，不恢复、不抹除。
  const passA1 = suite({
    A: [
      rec('A-REF-01', 'passed', 10.1), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  state = applyRetest(state, r4.roundKey, iso(t + 4 * 3600 * 1000 + 60000), passA1, { roundId: 'w09-core-fail-rt1' }).state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'pending');
  assert.equal(a1.requiresFollowUp, true);
  assert.equal(a1.initialJudgement.state, 'failed');
  assert.equal(a1.retestSummary.notReproduced, 1);
  // 第二次独立失败（完整窗口）：持续。
  const r5 = applyInitial(state, 'w09-core-fail-2', iso(t + 5 * 3600 * 1000), failA1);
  state = r5.state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'persistent');
  assert.equal(a1.classification, 'persistent_failure');
  assert.equal(a1.occurrences, 2);
  // 独立通过：恢复并保留失败历史。
  const r6 = applyInitial(state, 'w09-core-fail-3', iso(t + 6 * 3600 * 1000), passA1);
  state = r6.state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'recovered');
  assert.equal(a1.requiresFollowUp, false);
  assert.equal(a1.recoveredRunKey, r6.roundKey);
  // 再失败：复发（稳定身份、次数、初判保留）。
  const r7 = applyInitial(state, 'w09-core-fail-4', iso(t + 7 * 3600 * 1000), failA1);
  state = r7.state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'recurrence');
  assert.equal(a1.recurrenceCount, 1);
  assert.equal(a1.occurrences, 3);
  assert.equal(a1.initialJudgement.state, 'failed');
  const alertId = a1.alertId;
  // 主覆盖缺失：覆盖缺失告警；既有失败不得推断恢复。
  const missingA = makeReceipt('w09-core-fail-5', iso(t + 8 * 3600 * 1000), defaultTests(), { omitLines: ['A'] });
  state = apply(state, missingA).state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.alertId, alertId);
  assert.equal(a1.status, 'recurrence');
  assert.equal(a1.blockedByGap, true);
  assert.equal(a1.lastGapReason, 'coverage-gap');
  const covA = state.alerts.find((a) => a.type === 'coverage_missing' && a.line === 'A' && a.testKey === null);
  assert.equal(covA.status, 'coverage_missing');
  // 不兼容目标版本：既有告警保持阻塞不恢复；产生兼容性告警。
  const incompatibleA = {
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  };
  const r9 = applyInitial(state, 'w09-core-fail-6', iso(t + 9 * 3600 * 1000), incompatibleA, { targetVersions: { A: 'target-v2' } });
  state = r9.state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'recurrence');
  assert.equal(a1.blockedByGap, true);
  assert.equal(a1.lastGapReason, 'line-incompatible');
  const compatA = state.alerts.find((a) => a.type === 'compatibility' && a.line === 'A');
  assert.equal(compatA.status, 'pending');
  // 后续兼容且通过，但历史窗口含缺口/不兼容：恢复判断被阻塞，不推断恢复。
  state = applyInitial(state, 'w09-core-fail-7', iso(t + 10 * 3600 * 1000), passA1).state;
  a1 = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(a1.status, 'recurrence');
  assert.equal(a1.blockedByGap, true);
  assert.equal(a1.lastGapReason, 'recovery-blocked-gap');
  assert.equal(state.runs[state.runs.length - 1].gaps.includes('recovery-blocked-gap'), true);
  // 另一测试在完整无缺口窗口内 fail → pass 可恢复，且不会将缺口跨接为连续。
  let s2 = buildThreeBaseline();
  const failA2 = suite({
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'failed', 22),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  s2 = applyInitial(s2, 'w09-core-fail2-1', iso(t + 4 * 3600 * 1000), failA2).state;
  assert.equal(findAlert(s2, 'failure', 'A', 'A-REF-02').status, 'pending');
  s2 = applyInitial(s2, 'w09-core-fail2-2', iso(t + 5 * 3600 * 1000), suite()).state;
  assert.equal(findAlert(s2, 'failure', 'A', 'A-REF-02').status, 'recovered');
  // 失败→缺测覆盖轮→失败：不得判为连续持续；既有告警保持阻塞；覆盖缺失单列。
  let s3 = buildThreeBaseline();
  s3 = applyInitial(s3, 'w09-core-gap-1', iso(t + 4 * 3600 * 1000), failA1).state;
  s3 = apply(s3, makeReceipt('w09-core-gap-2', iso(t + 5 * 3600 * 1000), defaultTests(), { omitLines: ['A'] })).state;
  s3 = applyInitial(s3, 'w09-core-gap-3', iso(t + 6 * 3600 * 1000), failA1).state;
  const gapA1 = findAlert(s3, 'failure', 'A', 'A-REF-01');
  assert.equal(gapA1.status, 'pending');
  assert.equal(gapA1.classification, 'current_failure');
  assert.equal(gapA1.occurrences, 2);
  assert.equal(s3.alerts.some((a) => a.type === 'coverage_missing' && a.line === 'A' && a.testKey === null), true);
  // 缺测/跳过测试不得推断恢复：已有失败告警在缺测轮保持阻塞。
  let s4 = buildThreeBaseline();
  s4 = applyInitial(s4, 'w09-core-skip-1', iso(t + 4 * 3600 * 1000), failA1).state;
  const skipped = suite({
    A: [
      rec('A-REF-01', 'skipped', 0), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  s4 = applyInitial(s4, 'w09-core-skip-2', iso(t + 5 * 3600 * 1000), skipped, { lineOpts: { A: { status: 'passed' } } }).state;
  assert.equal(findAlert(s4, 'failure', 'A', 'A-REF-01').status, 'pending');
  assert.equal(findAlert(s4, 'failure', 'A', 'A-REF-01').blockedByGap, true);
  assert.equal(s4.alerts.some((a) => a.type === 'coverage_missing' && a.line === 'A' && a.testKey !== null), true);
});

test('W09 稳定身份去重/幂等/跨日历史/容量裁剪与基线保留', () => {
  const t = day1Base();
  let state = null;
  const dedupeBaseline = suite({
    A: [
      rec('SAME-ID', 'passed', 10), rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ],
    R: [rec('SAME-ID', 'passed', 8), rec('R-REF-01', 'passed', 8)]
  });
  for (let i = 0; i < 3; i += 1) {
    state = applyInitial(state, 'w09-core-dedupe-base-' + i, iso(t + i * 3600 * 1000), dedupeBaseline).state;
  }
  const failBoth = suite({
    A: [
      rec('SAME-ID', 'failed', 12), rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'failed', 21),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ],
    R: [rec('SAME-ID', 'failed', 9), rec('R-REF-01', 'passed', 8)],
    H: [rec('H-REF-01', 'passed', 5)],
    iOS: [rec('IOS-REF-01', 'passed', 6)]
  });
  const receipt = makeReceipt('w09-core-dedupe-1', iso(t + 4 * 3600 * 1000), failBoth);
  const first = core.w09ApplyReceipt(state, receipt, { kind: 'initial', parentRoundKey: null, version: VERSION, executed: true });
  assert.equal(first.ok, true);
  state = first.state;
  const again = core.w09ApplyReceipt(state, receipt, { kind: 'initial', parentRoundKey: null, version: VERSION, executed: true });
  assert.equal(again.ok, true);
  assert.equal(again.idempotent, true);
  assert.equal(core.w09SerializeState(again.state), core.w09SerializeState(state));
  // 不同线别相同测试 ID 不按显示名/测试 ID 误合并。
  const sameA = state.alerts.find((a) => a.type === 'failure' && a.line === 'A' && a.testAlias === core.w08TestAliasFor('A', 'SAME-ID'));
  const sameR = state.alerts.find((a) => a.type === 'failure' && a.line === 'R' && a.testAlias === core.w08TestAliasFor('R', 'SAME-ID'));
  assert.ok(sameA && sameR);
  assert.notEqual(sameA.alertId, sameR.alertId);
  assert.notEqual(sameA.identityKey, sameR.identityKey);
  assert.equal(sameA.occurrences, 1);
  assert.equal(sameR.occurrences, 1);
  // 同日重复失败合并计数，不新建告警；跨日修复/恢复后日报统计正确。
  const day1Again = applyInitial(state, 'w09-core-dedupe-2', iso(t + 5 * 3600 * 1000), failBoth);
  state = day1Again.state;
  const sameA2 = state.alerts.find((a) => a.alertId === sameA.alertId);
  assert.equal(sameA2.occurrences, 2);
  assert.equal(state.alerts.filter((a) => a.type === 'failure' && a.testAlias === core.w08TestAliasFor('A', 'SAME-ID')).length, 1);
  assert.equal(sameA2.firstSeenAt, iso(t + 4 * 3600 * 1000));
  assert.equal(sameA2.lastSeenAt, iso(t + 5 * 3600 * 1000));
  const day2 = Date.parse('2026-12-21T02:00:00.000Z');
  const passAll = suite({
    A: [
      rec('SAME-ID', 'passed', 10), rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ],
    R: [rec('SAME-ID', 'passed', 8), rec('R-REF-01', 'passed', 8)]
  });
  state = applyInitial(state, 'w09-core-dedupe-3', iso(day2), passAll).state;
  assert.equal(state.alerts.find((a) => a.alertId === sameA.alertId).status, 'recovered');
  assert.equal(state.alerts.find((a) => a.alertId === sameR.alertId).status, 'recovered');
  const d1 = core.w09BuildDailyReport(state, '2026-12-20').report;
  const d2 = core.w09BuildDailyReport(state, '2026-12-21').report;
  assert.equal(d1.summary.dayNewAlertCount, 3);
  assert.equal(d1.summary.dayRecoveredCount, 0);
  assert.equal(d1.summary.dayRetestCount, 0);
  assert.equal(d1.alerts.find((a) => a.alertId === sameA.alertId).status, 'persistent');
  assert.equal(d2.summary.dayNewAlertCount, 0);
  assert.equal(d2.summary.dayRecoveredCount, 3);
  assert.equal(d1.summary.dayMergedObservationCount >= 1, true);
  const read2 = core.parseW09DailyReportText(core.w09SerializeDailyReportJson(d2));
  assert.equal(read2.ok, true);
  assert.equal(read2.report.stateFingerprint, d2.stateFingerprint);
  // 容量裁剪：超过 24 轮时保留固定基线 3 轮与最新轮次，告警历史仍延续，记录裁剪缺口。
  let cap = state;
  for (let i = 0; i < 24; i += 1) {
    const ts = iso(day2 + (i + 1) * 3600 * 1000);
    cap = applyInitial(cap, 'w09-core-cap-' + i, ts, passAll, { roundId: 'w09-core-cap-round-' + i }).state;
  }
  assert.equal(cap.runs.length, 24);
  assert.equal(cap.counters.prunedRounds >= 1, true);
  const baselineKeysStill = cap.baseline.runKeys.every((key) => cap.runs.some((r) => r.roundKey === key));
  assert.equal(baselineKeysStill, true);
  assert.equal(cap.runs.every((r) => !cap.archive.rounds.every((ar) => ar.roundKey !== r.roundKey)), true);
  const capReport = core.w09BuildDailyReport(cap, '2026-12-21');
  assert.equal(capReport.ok, true);
  assert.equal(capReport.report.gapCodes.includes('history-pruned'), true);
  assert.equal(core.w09SerializeState(cap).length <= core.W09_MAX_STATE_BYTES, true);
});

test('W09 离线回放、W08 项目 summary 隔离、合成演示与报告只读校验安全', () => {
  const base = day1Base();
  const receipts = [];
  for (let i = 0; i < 4; i += 1) {
    receipts.push(makeReceipt('w09-core-archive-' + i, iso(base + i * 3600 * 1000), defaultTests()));
  }
  const built = core.w08BuildArchive({ rounds: receipts, projectSummary: null, targetCommit: null });
  assert.equal(built.ok, true);
  // 附加项目级 summary 与目标提交，验证 W09 回放严格剥离且不授予合并结论。
  const summaryText = fs.readFileSync(path.join(ROOT, 'data', 'w08-local-checks-synthetic.json'), 'utf8');
  const parsedSummary = core.parseW08LocalChecksSummaryText(summaryText);
  assert.equal(parsedSummary.ok, true);
  const withSummary = core.w08MergeArchive(built.archive, [], {
    projectSummary: parsedSummary.summary,
    targetCommit: 'c'.repeat(40)
  });
  assert.equal(withSummary.ok, true);
  assert.notEqual(withSummary.archive.projectSummary, null);
  const replay = core.w09ApplyArchive(null, withSummary.archive, {});
  assert.equal(replay.ok, true);
  assert.equal(replay.processed, 4);
  const st = replay.state;
  assert.equal(st.synthetic, false);
  assert.equal(st.archive.projectSummary, null);
  assert.equal(st.archive.targetCommit, null);
  assert.equal(st.runs.every((r) => r.kind === 'replay' && r.executed === false), true);
  assert.equal(st.runs.every((r) => r.version.source === 'replay-archive-unbound' && r.version.gitAvailable === false && r.version.gitCommit === null), true);
  const report = core.w09BuildDailyReport(st, '2026-12-20').report;
  assert.match(report.sourceLabel, /离线回放/);
  assert.equal(report.gaps.some((g) => g.code === 'replay-not-executed'), true);
  assert.equal(report.gaps.some((g) => g.code === 'git-version-unverified'), true);
  assert.equal(JSON.stringify(report).includes('localEvidenceReady'), false);
  assert.equal(JSON.stringify(report).includes('projectChecks'), false);
  assert.ok(report.projectSummaryNote.includes('语义隔离'));
  const again = core.w09ApplyArchive(st, withSummary.archive, {});
  assert.equal(again.ok, true);
  assert.equal(again.idempotent, true);
  assert.equal(core.w09SerializeState(again.state), core.w09SerializeState(st));
  // 合成 W08 档案回放严格保持 synthetic 与 demo 标记；不能与实测状态混用。
  const synthArchive = core.parseW08ArchiveText(fs.readFileSync(path.join(ROOT, 'data', 'w08-synthetic-history.json'), 'utf8'));
  assert.equal(synthArchive.ok, true);
  const synthReplay = core.w09ApplyArchive(null, synthArchive.archive, {});
  assert.equal(synthReplay.ok, true);
  assert.equal(synthReplay.state.synthetic, true);
  assert.equal(synthReplay.state.alerts.every((a) => a.demo && a.excludedFromReal), true);
  assert.equal(synthReplay.state.runs.every((r) => r.executed === false && r.synthetic === true), true);
  const mixed = core.w09ApplyArchive(st, synthArchive.archive, {});
  assert.equal(mixed.ok, false);
  // 无巡检日期如实显示数据缺口，不冒充连续在线观测。
  const gapReport = core.w09BuildDailyReport(st, '2026-12-25');
  assert.equal(gapReport.ok, true);
  assert.equal(gapReport.report.patrolHealth.status, 'no-data');
  assert.equal(gapReport.report.gapCodes.includes('no-patrol-runs'), true);
  assert.equal(gapReport.report.runs.length, 0);
  assert.match(core.w09RenderDailyMarkdown(gapReport.report), /当日没有巡检记录/);
  // 报告回读一致性：篡改摘要/嵌入状态/未知字段必须拒绝。
  const reportJson = core.w09SerializeDailyReportJson(report);
  const tampered = JSON.parse(reportJson);
  tampered.summary.followUpCount += 1;
  assert.equal(core.parseW09DailyReportText(JSON.stringify(tampered)).ok, false);
  const demoState = core.w09BuildSyntheticState();
  const demoReport = core.w09BuildDailyReport(demoState, '2026-12-19').report;
  const demoJson = core.w09SerializeDailyReportJson(demoReport);
  const tampered2 = JSON.parse(demoJson);
  tampered2.state.alerts[0].__sentinel = '<img src=x onerror=alert(1)>';
  assert.equal(core.parseW09DailyReportText(JSON.stringify(tampered2)).ok, false);
  const tampered3 = JSON.parse(reportJson);
  tampered3.stateFingerprint = '0'.repeat(64);
  assert.equal(core.parseW09DailyReportText(JSON.stringify(tampered3)).ok, false);
  // 状态严格拒绝未知字段、原始哨兵、身份键篡改、超限与非法版本。
  const stateObj = JSON.parse(core.w09SerializeState(demoState));
  stateObj.__raw = 'SENTINEL_RAW_LOG_PATH';
  assert.equal(core.w09ValidateState(stateObj).ok, false);
  const stateObj2 = JSON.parse(core.w09SerializeState(demoState));
  stateObj2.alerts[0].identityKey = 'f'.repeat(64);
  assert.equal(core.w09ValidateState(stateObj2).ok, false);
  const stateObj3 = JSON.parse(core.w09SerializeState(demoState));
  stateObj3.alerts[0].rawTitle = 'SENTINEL';
  assert.equal(core.w09ValidateState(stateObj3).ok, false);
  const stateObj4 = JSON.parse(core.w09SerializeState(demoState));
  stateObj4.runs[0].version = { source: 'synthetic-demo', gitAvailable: false, gitCommit: 'a'.repeat(40), gitDirty: false, capturedAt: null };
  assert.equal(core.w09ValidateState(stateObj4).ok, false);
  assert.equal(core.parseW09StateText('x'.repeat(core.W09_MAX_STATE_BYTES + 1)).ok, false);
  // 合法状态读取。
  assert.equal(core.w09ValidateState(JSON.parse(core.w09SerializeState(demoState))).ok, true);
});

test('W09 复验资格只覆盖当轮异常且不递归；回放/无异常不触发实际复采资格', () => {
  let state = buildThreeBaseline();
  const t = day1Base();
  const cleanRun = applyInitial(state, 'w09-core-elig-1', iso(t + 4 * 3600 * 1000), defaultTests());
  state = cleanRun.state;
  let el = core.w09RetestEligible(state, cleanRun.roundKey);
  assert.equal(el.ok, true);
  assert.equal(el.eligible, false);
  const failRun = applyInitial(state, 'w09-core-elig-2', iso(t + 5 * 3600 * 1000), suite({
    A: [
      rec('A-REF-01', 'failed', 12), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  }));
  state = failRun.state;
  el = core.w09RetestEligible(state, failRun.roundKey);
  assert.equal(el.ok, true);
  assert.equal(el.eligible, true);
  assert.equal(el.count, 1);
  assert.equal(core.w09RetestEligible(state, failRun.roundKey).alertIds.length, 1);
  // 复验解除后不再对旧轮次触发复验；复验结果本身不产生新复验目标。
  state = applyRetest(state, failRun.roundKey, iso(t + 5 * 3600 * 1000 + 60000), defaultTests(), { roundId: 'w09-core-elig-rt' }).state;
  const retestRun = state.runs[state.runs.length - 1];
  assert.equal(retestRun.kind, 'retest');
  const elRetest = core.w09RetestEligible(state, retestRun.roundKey);
  assert.equal(elRetest.ok, false);
  // 对同一初判轮次复验次数上限（2）受规则约束，不递归。
  state = applyRetest(state, failRun.roundKey, iso(t + 5 * 3600 * 1000 + 120000), defaultTests(), { roundId: 'w09-core-elig-rt2' }).state;
  const thirdReceipt = makeReceipt('w09-core-elig-rt3', iso(t + 5 * 3600 * 1000 + 180000), defaultTests());
  const third = core.w09ApplyReceipt(state, thirdReceipt, { kind: 'retest', parentRoundKey: failRun.roundKey, version: VERSION, executed: true });
  assert.equal(third.ok, false);
  assert.match(third.errors[0].message, /复验/);
  // 兼容性告警不是复验资格。
  const compatState = (() => {
    let s = buildThreeBaseline();
    s = applyInitial(s, 'w09-core-elig-compat', iso(t + 4 * 3600 * 1000), defaultTests(), { targetVersions: { H: 'target-v2' } }).state;
    return s;
  })();
  const compatRun = compatState.runs[compatState.runs.length - 1];
  const compatElig = core.w09RetestEligible(compatState, compatRun.roundKey);
  assert.equal(compatElig.ok, true);
  assert.equal(compatElig.eligible, false);
});

test('W09 最近连续可比证据窗口：容量裁剪后可恢复、旧缺口后重新判定、首批异常不污染基线与复验', () => {
  const t = day1Base();
  const failA1 = suite({
    A: [
      rec('A-REF-01', 'failed', 12), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const passA1 = suite({
    A: [
      rec('A-REF-01', 'passed', 10.1), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  // 1) 超过 24 轮容量裁剪后出现的新故障，后续有效通过可恢复（不再因 prunedRounds>0 永久阻塞）。
  let state = buildThreeBaseline();
  for (let i = 0; i < 21; i += 1) {
    state = applyInitial(state, 'w09-win-pass-' + i, iso(t + (100 + i) * 3600 * 1000), suite()).state;
  }
  assert.equal(state.runs.length, 24);
  state = applyInitial(state, 'w09-win-fail-new', iso(t + 200 * 3600 * 1000), failA1).state;
  assert.equal(state.counters.prunedRounds, 1);
  const failRun = state.runs[state.runs.length - 1];
  let alert = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.ok(alert);
  assert.equal(alert.status, 'pending');
  assert.equal(alert.classification, 'new_failure');
  assert.equal(failRun.gaps.includes('history-pruned'), true);
  state = applyInitial(state, 'w09-win-recover', iso(t + 201 * 3600 * 1000), passA1).state;
  assert.equal(state.counters.prunedRounds, 2);
  alert = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(alert.status, 'recovered');
  assert.equal(alert.recoveredRunKey, state.runs[state.runs.length - 1].roundKey);
  assert.equal(alert.retestSummary.total, 0);
  const stDay = state.lastDay;
  const prunedReport = core.w09BuildDailyReport(state, stDay);
  assert.equal(prunedReport.ok, true);
  assert.equal(prunedReport.report.historyRestorable, false);
  assert.equal(prunedReport.report.historyRestoreIssues.includes('rounds-pruned'), true);
  assert.equal(prunedReport.report.gapCodes.includes('history-pruned'), true);
  assert.equal(prunedReport.report.gapCodes.includes('history-unrestorable'), true);
  const prunedJson = core.w09SerializeDailyReportJson(prunedReport.report);
  assert.equal(core.parseW09DailyReportText(prunedJson).ok, true);
  // 2) 旧缺口后出现新失败：按最近连续有效窗口判 current_failure，保留缺口原因，不跨缺口拼接。
  let s2 = buildThreeBaseline();
  s2 = applyInitial(s2, 'w09-win-gap-fail', iso(t + 4 * 3600 * 1000), failA1).state;
  s2 = apply(s2, makeReceipt('w09-win-gap-miss', iso(t + 5 * 3600 * 1000), defaultTests(), { omitLines: ['A'] })).state;
  assert.equal(findAlert(s2, 'failure', 'A', 'A-REF-01').blockedByGap, true);
  const rGapNewFail = applyInitial(s2, 'w09-win-gap-newfail', iso(t + 6 * 3600 * 1000), failA1);
  s2 = rGapNewFail.state;
  let gapAlert = findAlert(s2, 'failure', 'A', 'A-REF-01');
  assert.equal(gapAlert.status, 'pending');
  assert.equal(gapAlert.classification, 'current_failure');
  assert.equal(gapAlert.occurrences, 2);
  const gapFailRun = s2.runs[s2.runs.length - 1];
  assert.equal(gapFailRun.gaps.includes('incomplete-history'), true);
  assert.equal(gapFailRun.gaps.includes('recent-window') || gapAlert.initialJudgement.reasonCodes.length > 0, true);
  s2 = applyInitial(s2, 'w09-win-gap-recover', iso(t + 7 * 3600 * 1000), passA1).state;
  gapAlert = findAlert(s2, 'failure', 'A', 'A-REF-01');
  assert.equal(gapAlert.status, 'recovered');
  assert.equal(gapAlert.recoveredRunKey, s2.runs[s2.runs.length - 1].roundKey);
  // 3) 缺口后仅一次有效通过仍阻塞恢复；达到连续 confirmSamples 个有效通过后才恢复。
  let s3 = buildThreeBaseline();
  s3 = applyInitial(s3, 'w09-win-block-fail', iso(t + 4 * 3600 * 1000), failA1).state;
  s3 = apply(s3, makeReceipt('w09-win-block-miss', iso(t + 5 * 3600 * 1000), defaultTests(), { omitLines: ['A'] })).state;
  s3 = applyInitial(s3, 'w09-win-block-pass1', iso(t + 6 * 3600 * 1000), passA1).state;
  let blockAlert = findAlert(s3, 'failure', 'A', 'A-REF-01');
  assert.equal(blockAlert.status, 'pending');
  assert.equal(blockAlert.blockedByGap, true);
  assert.equal(blockAlert.lastGapReason, 'recovery-blocked-gap');
  assert.equal(s3.runs[s3.runs.length - 1].gaps.includes('recovery-blocked-gap'), true);
  s3 = applyInitial(s3, 'w09-win-block-pass2', iso(t + 7 * 3600 * 1000), passA1).state;
  blockAlert = findAlert(s3, 'failure', 'A', 'A-REF-01');
  assert.equal(blockAlert.status, 'recovered');
  // 4) 基线收集首批异常：异常轮/复验不打断基线收集、不进入基线样本；后续连续干净样本固定基线且保留初判/复验。
  let s4 = null;
  const firstFail = applyInitial(s4, 'w09-win-first-fail', iso(t + 1 * 3600 * 1000), failA1);
  s4 = firstFail.state;
  assert.equal(s4.baseline, null);
  let firstAlert = findAlert(s4, 'failure', 'A', 'A-REF-01');
  assert.ok(firstAlert);
  assert.equal(firstAlert.status, 'pending');
  assert.equal(firstAlert.classification, 'current_failure');
  assert.equal(firstAlert.initialJudgement.state, 'failed');
  let elig = core.w09RetestEligible(s4, firstFail.roundKey);
  assert.equal(elig.ok && elig.eligible, true);
  s4 = applyRetest(s4, firstFail.roundKey, iso(t + 1 * 3600 * 1000 + 60000), passA1, { roundId: 'w09-win-first-rt' }).state;
  firstAlert = findAlert(s4, 'failure', 'A', 'A-REF-01');
  assert.equal(firstAlert.status, 'pending');
  assert.equal(firstAlert.retestSummary.notReproduced, 1);
  assert.equal(firstAlert.initialJudgement.state, 'failed');
  elig = core.w09RetestEligible(s4, firstFail.roundKey);
  assert.equal(elig.ok && elig.eligible, false, 'resolved anomaly should not request another retest');
  s4 = applyInitial(s4, 'w09-win-first-clean1', iso(t + 2 * 3600 * 1000), passA1).state;
  assert.equal(s4.baseline.status, 'collecting');
  assert.equal(s4.baseline.runKeys.length, 1);
  assert.equal(findAlert(s4, 'failure', 'A', 'A-REF-01').status, 'recovered');
  s4 = applyInitial(s4, 'w09-win-first-clean2', iso(t + 3 * 3600 * 1000), suite()).state;
  s4 = applyInitial(s4, 'w09-win-first-clean3', iso(t + 4 * 3600 * 1000), suite()).state;
  assert.equal(s4.baseline.status, 'fixed');
  assert.equal(s4.baseline.runKeys.length, 3);
  assert.equal(s4.baseline.runKeys.includes(firstFail.roundKey), false, 'failed run must not enter baseline samples');
  assert.equal(s4.runs.find((r) => r.roundKey === firstFail.roundKey).gaps.includes('baseline-collecting'), false);
  // 基线收集中段异常：只累积干净样本，异常轮不加入样本；复验保留。
  let s5 = applyInitial(null, 'w09-win-mid-base1', iso(t + 1 * 3600 * 1000), suite()).state;
  assert.equal(s5.baseline.status, 'collecting');
  const midFail = applyInitial(s5, 'w09-win-mid-fail', iso(t + 2 * 3600 * 1000), failA1);
  s5 = midFail.state;
  assert.equal(s5.baseline.status, 'collecting');
  assert.equal(s5.baseline.runKeys.length, 1);
  const midAlert = findAlert(s5, 'failure', 'A', 'A-REF-01');
  assert.equal(midAlert.status, 'pending');
  assert.equal(core.w09RetestEligible(s5, midFail.roundKey).eligible, true);
  s5 = applyRetest(s5, midFail.roundKey, iso(t + 2 * 3600 * 1000 + 60000), passA1, { roundId: 'w09-win-mid-rt' }).state;
  assert.equal(s5.baseline.runKeys.length, 1);
  assert.equal(findAlert(s5, 'failure', 'A', 'A-REF-01').retestSummary.notReproduced, 1);
  s5 = applyInitial(s5, 'w09-win-mid-base2', iso(t + 3 * 3600 * 1000), suite()).state;
  s5 = applyInitial(s5, 'w09-win-mid-base3', iso(t + 4 * 3600 * 1000), suite()).state;
  assert.equal(s5.baseline.status, 'fixed');
  assert.equal(s5.baseline.runKeys.length, 3);
  assert.equal(s5.baseline.runKeys.includes(midFail.roundKey), false);
  assert.equal(findAlert(s5, 'failure', 'A', 'A-REF-01').status, 'recovered');
});

test('W09 版本不兼容仍保留当前失败/缺测与复验；跨干净提交显式基线授权；复验不相关失败不可忽略', () => {
  const t = day1Base();
  const failA1 = suite({
    A: [
      rec('A-REF-01', 'failed', 12), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  // 基线后先保留一个活动失败 A-REF-02（版本切换时通过也不得推断恢复）。
  let state = buildThreeBaseline();
  const failA2 = suite({
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'failed', 22),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  state = applyInitial(state, 'w09-ver-base-fail2', iso(t + 4 * 3600 * 1000), failA2).state;
  assert.equal(findAlert(state, 'failure', 'A', 'A-REF-02').status, 'pending');
  // 版本变化（干净提交 2）：A-REF-01 实际失败、R 线缺失；旧失败 A-REF-02 通过但不得恢复。
  const incompatTests = suite({
    A: [
      rec('A-REF-01', 'failed', 12), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const rVersion = applyInitial(state, 'w09-ver-change-fail', iso(t + 5 * 3600 * 1000), incompatTests, { version: VERSION_2, omitLines: ['R'] });
  state = rVersion.state;
  const versionRun = state.runs[state.runs.length - 1];
  assert.equal(versionRun.version.gitCommit, HEX_COMMIT_2);
  assert.equal(versionRun.gaps.includes('version-changed'), true);
  const compatAll = state.alerts.find((a) => a.type === 'compatibility' && a.line === 'ALL');
  assert.ok(compatAll);
  assert.equal(compatAll.status, 'pending');
  let failA1Ver = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.ok(failA1Ver, 'actual current failure must be preserved under incompatible version');
  assert.equal(failA1Ver.status, 'pending');
  assert.equal(failA1Ver.classification, 'current_failure');
  assert.equal(failA1Ver.initialJudgement.reasonCodes.includes('current-failure'), true);
  assert.equal(failA1Ver.initialJudgement.reasonCodes.includes('incompatible-no-comparison'), true);
  assert.equal(failA1Ver.blockedByGap, true);
  assert.equal(failA1Ver.lastGapReason, 'version-changed');
  const failA2Ver = findAlert(state, 'failure', 'A', 'A-REF-02');
  assert.equal(failA2Ver.status, 'pending', 'old active alert must not recover under incompatible version');
  assert.equal(failA2Ver.blockedByGap, true);
  assert.equal(failA2Ver.lastGapReason, 'version-changed');
  const covR = state.alerts.find((a) => a.type === 'coverage_missing' && a.line === 'R' && a.testKey === null);
  assert.ok(covR, 'actual current missing line must be preserved under incompatible version');
  assert.equal(covR.status, 'coverage_missing');
  const verElig = core.w09RetestEligible(state, rVersion.roundKey);
  assert.equal(verElig.ok, true);
  assert.equal(verElig.alertIds.includes(failA1Ver.alertId), true);
  assert.equal(verElig.alertIds.includes(covR.alertId), true);
  assert.equal(verElig.alertIds.includes(compatAll.alertId), false);
  // 复验版本与父轮一致：通过仅 not-reproduced，不抹除/不恢复初判；旧 A-REF-02 仍阻塞。
  const retestReceipt = makeReceipt('w09-ver-retest', iso(t + 5 * 3600 * 1000 + 60000), suite(), { omitLines: [] });
  state = apply(state, retestReceipt, { kind: 'retest', parentRoundKey: rVersion.roundKey, version: VERSION_2 }).state;
  failA1Ver = findAlert(state, 'failure', 'A', 'A-REF-01');
  assert.equal(failA1Ver.status, 'pending');
  assert.equal(failA1Ver.retestSummary.total, 1);
  assert.equal(failA1Ver.retestSummary.notReproduced, 1);
  assert.equal(failA2Ver ? failA2Ver.status : findAlert(state, 'failure', 'A', 'A-REF-02').status, 'pending');
  assert.equal(core.w09RetestEligible(state, rVersion.roundKey).eligible, false, 'resolved retest should stop further retests');
  // 不兼容目标版本（line context）：实际失败/跳过仍保留当前告警；既有告警不恢复。
  let sLine = buildThreeBaseline();
  sLine = applyInitial(sLine, 'w09-line-fail-old', iso(t + 4 * 3600 * 1000), failA2).state;
  const lineIncompatTests = suite({
    A: [
      rec('A-REF-01', 'failed', 12), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'skipped', 0), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const rLine = applyInitial(sLine, 'w09-line-incompat', iso(t + 5 * 3600 * 1000), lineIncompatTests, { targetVersions: { A: 'target-v2' } });
  sLine = rLine.state;
  assert.equal(sLine.runs[sLine.runs.length - 1].gaps.includes('line-incompatible'), true);
  const lineFail = findAlert(sLine, 'failure', 'A', 'A-REF-01');
  assert.ok(lineFail);
  assert.equal(lineFail.status, 'pending');
  assert.equal(lineFail.classification, 'current_failure');
  assert.equal(lineFail.initialJudgement.reasonCodes.includes('incompatible-no-comparison'), true);
  assert.equal(lineFail.blockedByGap, true);
  const lineCov = sLine.alerts.find((a) => a.type === 'coverage_missing' && a.line === 'A' && a.testKey !== null);
  assert.ok(lineCov, 'skipped/current missing test must be preserved under incompatible line');
  assert.equal(lineCov.status, 'coverage_missing');
  const oldLineA2 = findAlert(sLine, 'failure', 'A', 'A-REF-02');
  assert.ok(oldLineA2);
  assert.equal(oldLineA2.status, 'pending');
  const lineElig = core.w09RetestEligible(sLine, rLine.roundKey);
  assert.equal(lineElig.alertIds.includes(lineFail.alertId), true);
  assert.equal(lineElig.alertIds.includes(lineCov.alertId), true);
  // 显式跨干净提交基线授权：提交 1 固定基线 → 提交 2 干净工作树，带完整 SHA 授权可通过并归类；仍校验目标口径。
  let sCross = buildThreeBaseline();
  const crossPassReceipt = makeReceipt('w09-cross-pass', iso(t + 4 * 3600 * 1000), suite());
  const crossPass = applyMeta(sCross, crossPassReceipt, { version: VERSION_2, crossCommitBaselineSha: HEX_COMMIT });
  sCross = crossPass.state;
  const crossRun = sCross.runs[sCross.runs.length - 1];
  assert.equal(crossRun.version.gitCommit, HEX_COMMIT_2);
  assert.equal(crossRun.gaps.includes('cross-commit-baseline'), true);
  assert.equal(crossRun.gaps.includes('version-changed'), false);
  assert.equal(sCross.alerts.filter((a) => a.type === 'compatibility' && a.line === 'ALL').length, 0);
  sCross = applyInitial(sCross, 'w09-cross-fail', iso(t + 5 * 3600 * 1000), failA1, { version: VERSION_2 }).state;
  // 未带授权的新提交轮次默认保守，不自动跨提交比较。
  const unauthRun = sCross.runs[sCross.runs.length - 1];
  assert.equal(unauthRun.gaps.includes('version-changed'), true);
  assert.ok(sCross.alerts.find((a) => a.type === 'compatibility' && a.line === 'ALL'));
  const crossFail = findAlert(sCross, 'failure', 'A', 'A-REF-01');
  assert.ok(crossFail);
  assert.equal(crossFail.classification, 'current_failure');
  // 跨提交授权轮目标版本仍不兼容：不得借授权跳过目标口径校验，实际失败保留。
  let sCrossLine = buildThreeBaseline();
  const crossLineRun = applyMeta(sCrossLine, makeReceipt('w09-cross-line', iso(t + 4 * 3600 * 1000), failA1, { targetVersions: { A: 'target-v2' } }), { version: VERSION_2, crossCommitBaselineSha: HEX_COMMIT });
  sCrossLine = crossLineRun.state;
  assert.equal(sCrossLine.runs[sCrossLine.runs.length - 1].gaps.includes('line-incompatible'), true);
  assert.equal(findAlert(sCrossLine, 'failure', 'A', 'A-REF-01').classification, 'current_failure');
  // 脏工作树/未知版本不得借 --baseline-sha 授权跨提交。
  const VERSION_2_DIRTY = core.w09VersionFromGit(HEX_COMMIT_2, true, '2026-12-20T00:00:00.000Z');
  let sDirty = buildThreeBaseline();
  const dirtyRes = applyMeta(sDirty, makeReceipt('w09-dirty-cross', iso(t + 4 * 3600 * 1000), suite()), { version: VERSION_2_DIRTY, crossCommitBaselineSha: HEX_COMMIT });
  sDirty = dirtyRes.state;
  assert.equal(sDirty.runs[sDirty.runs.length - 1].gaps.includes('cross-commit-baseline'), false);
  assert.equal(sDirty.runs[sDirty.runs.length - 1].gaps.includes('version-changed'), true);
  assert.ok(sDirty.alerts.find((a) => a.type === 'compatibility' && a.line === 'ALL'));
  // 跨提交显式报告列出两个完整提交与比较模式。
  let sReport = buildThreeBaseline();
  sReport = applyMeta(sReport, makeReceipt('w09-cross-report-pass', iso(t + 4 * 3600 * 1000), suite()), { version: VERSION_2, crossCommitBaselineSha: HEX_COMMIT }).state;
  const rep = core.w09BuildDailyReport(sReport, '2026-12-20');
  assert.equal(rep.ok, true);
  assert.equal(rep.report.comparisonCommits.crossCommit, true);
  assert.equal(rep.report.comparisonCommits.baseline.gitCommit, HEX_COMMIT);
  assert.equal(rep.report.comparisonCommits.runs.some((r) => r.gitCommit === HEX_COMMIT_2 && r.crossCommitAuthorized === true), true);
  assert.equal(rep.report.comparisonCommits.note.includes(HEX_COMMIT) && rep.report.comparisonCommits.note.includes(HEX_COMMIT_2), true);
  const crossMd = core.w09RenderDailyMarkdown(rep.report);
  assert.equal(crossMd.includes(HEX_COMMIT) && crossMd.includes(HEX_COMMIT_2), true);
  assert.equal(core.parseW09DailyReportText(core.w09SerializeDailyReportJson(rep.report)).ok, true);
  // 复验轮出现不相关失败：不能把复验悄悄当全绿；生成额外当前失败告警并保持跟进。
  let sExtra = buildThreeBaseline();
  const rFail = applyInitial(sExtra, 'w09-extra-fail', iso(t + 4 * 3600 * 1000), failA1);
  sExtra = rFail.state;
  const extraRetestTests = suite({
    A: [
      rec('A-REF-01', 'passed', 10.1), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'failed', 33), rec('A-REF-04', 'passed', 40), rec('A-REF-05', 'passed', 50)
    ]
  });
  const rExtra = applyRetest(sExtra, rFail.roundKey, iso(t + 4 * 3600 * 1000 + 60000), extraRetestTests, { roundId: 'w09-extra-rt' });
  sExtra = rExtra.state;
  const targetAlert = findAlert(sExtra, 'failure', 'A', 'A-REF-01');
  assert.equal(targetAlert.retestSummary.notReproduced, 1);
  const extraAlert = findAlert(sExtra, 'failure', 'A', 'A-REF-03');
  assert.ok(extraAlert, 'unrelated failure during retest must create current alert');
  assert.equal(extraAlert.status, 'pending');
  assert.equal(extraAlert.classification, 'current_failure');
  assert.equal(extraAlert.initialJudgement.reasonCodes.includes('retest-extra-failure'), true);
  assert.equal(core.w09RetestEligible(sExtra, rFail.roundKey).eligible, false, 'extra retest alert must not recursively trigger more retests for parent');
  const extraReport = core.w09BuildDailyReport(sExtra, '2026-12-20');
  assert.equal(extraReport.ok, true);
  assert.equal(extraReport.report.summary.followUpCount >= 2, true);
  assert.equal(extraReport.report.alerts.some((a) => a.testAlias === extraAlert.testAlias && a.type === 'failure'), true);
  // 复验轮实际缺测也保留覆盖告警。
  let sExtraCov = buildThreeBaseline();
  const rCovFail = applyInitial(sExtraCov, 'w09-extra-cov-fail', iso(t + 4 * 3600 * 1000), failA1);
  sExtraCov = rCovFail.state;
  const retestMissingA = makeReceipt('w09-extra-cov-rt', iso(t + 4 * 3600 * 1000 + 60000), defaultTests(), { omitLines: ['A'] });
  sExtraCov = apply(sExtraCov, retestMissingA, { kind: 'retest', parentRoundKey: rCovFail.roundKey, version: VERSION }).state;
  assert.equal(sExtraCov.alerts.some((a) => a.type === 'coverage_missing' && a.line === 'A' && a.testKey === null && a.status === 'coverage_missing'), true);
});

test('W09 静态与样例边界：Schema/样例/4 脚本页面/无内联外链动态 HTML/文档说明完整', () => {
  const stateSchema = JSON.parse(fs.readFileSync(path.join(ROOT, 'schema', 'w09-patrol-state-v1.schema.json'), 'utf8'));
  assert.equal(stateSchema.$id, 'u-aetheria-w09-patrol-state-v1');
  assert.equal(stateSchema.properties.format.const, core.W09_STATE_FORMAT);
  assert.equal(stateSchema.properties.rules.properties.rulesVersion.const, 'w09-rules/1');
  const reportSchema = JSON.parse(fs.readFileSync(path.join(ROOT, 'schema', 'w09-daily-report-v1.schema.json'), 'utf8'));
  assert.equal(reportSchema.properties.reportType.const, core.W09_REPORT_FORMAT);
  assert.equal(reportSchema.properties.timezone.const, 'UTC');
  for (const key of ['asOfMode', 'asOfCutoff', 'historyRestorable', 'historyRestoreIssues', 'historyRestoreNote', 'unrestorableAlertCount', 'stateSnapshotNote', 'comparisonCommits']) {
    assert.equal(reportSchema.required.includes(key), true, 'report schema missing required ' + key);
    assert.equal(Object.prototype.hasOwnProperty.call(reportSchema.properties, key), true, 'report schema missing property ' + key);
  }
  assert.equal(stateSchema.properties.events.items.properties.transition.enum.includes('blocked'), true);
  assert.equal(Object.prototype.hasOwnProperty.call(stateSchema.properties.events.items.properties, 'snapshot'), true);
  const sampleText = fs.readFileSync(path.join(ROOT, 'data', 'w09-synthetic-patrol-state.json'), 'utf8');
  const sampleParsed = core.parseW09StateText(sampleText);
  assert.equal(sampleParsed.ok, true);
  assert.equal(sampleParsed.state.events.every((ev) => ev.snapshot && ev.snapshot.status && Array.isArray(ev.evidenceRef ? [ev.evidenceRef] : []) && Object.prototype.hasOwnProperty.call(ev, 'retest')), true);
  assert.equal(sampleParsed.state.events.some((ev) => ev.transition === 'retest' && ev.retest && ev.retest.outcome), true);
  assert.equal(sampleText.includes('SYN-A-01'), false);
  const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
  const scriptTags = html.match(/<script\b/gi) || [];
  assert.equal(scriptTags.length, 5, 'index 必须保持 5 个本地脚本');
  assert.equal(/<a\b/i.test(html), false);
  assert.equal(/<script[^>]+src=["']https?:/i.test(html), false);
  assert.equal(/<link[^>]+href=["']https?:/i.test(html), false);
  assert.equal(/<style\b/i.test(html), false);
  for (const id of ['w09OpenTopBtn', 'w09Entry', 'w09EntrySummary', 'w09OpenBtn', 'w09Panel', 'w09DaySelect', 'w09LineFilter', 'w09StatusFilter', 'w09TypeFilter', 'w09QueryInput', 'w09AlertList', 'w09AlertDetail', 'w09ExportMdBtn', 'w09ExportJsonBtn', 'w09ExportStateBtn']) {
    assert.equal(html.includes('id="' + id + '"'), true, 'missing W09 id ' + id);
  }
  assert.match(html, /W08 项目级 summary 与分线巡检/);
  const app = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  for (const forbidden of ['.innerHTML', '.outerHTML', 'document.write', 'fetch(', 'XMLHttpRequest', 'localStorage', 'sessionStorage', 'eval(']) {
    assert.equal(app.includes(forbidden), false, 'app.js contains forbidden API ' + forbidden);
  }
  const cli = fs.readFileSync(path.join(ROOT, 'tools', 'w09-patrol.mjs'), 'utf8');
  assert.equal(cli.includes('--baseline-sha'), true);
  assert.equal(cli.includes('validateCrossBaselinePrecondition'), true);
  assert.equal(cli.includes('sameVersionIdentity'), true);
  assert.match(cli, /execFileSync\('git', \['-C', REPO_ROOT, 'rev-parse', 'HEAD'\]/);
  assert.match(cli, /execFileSync\('git', \['-C', REPO_ROOT, 'status', '--porcelain', '--untracked-files=normal'\]/);
  assert.equal(cli.includes('exec('), false);
  assert.equal(cli.includes('shell: true'), false);
  assert.equal(cli.includes('http://') || cli.includes('https://'), false);
  const readme = fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8');
  for (const needle of [
    '## W09 无人值守本地巡检与告警生命周期', 'w09-rules/1', 'w09-patrol.mjs',
    '--runs', '--interval-ms', '--timeout-ms', '--retests', '--from', '--mode replay',
    '--mode synthetic', '--baseline-sha', '退出码', '75', '130/143', 'UTC', '固定基线', '基线中位数',
    '未验证项', 'w09-synthetic-patrol-state.json', 'asOfCutoff', 'historyRestorable',
    'stateSnapshotNote', 'comparisonCommits', 'incomplete-history', 'history-unrestorable',
    'retest-extra-failure', '最近连续可比证据窗口'
  ]) {
    assert.equal(readme.includes(needle), true, 'README missing W09 detail: ' + needle);
  }
});
