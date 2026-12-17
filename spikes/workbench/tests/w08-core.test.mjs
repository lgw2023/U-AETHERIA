import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = loadWorkbenchCore();
const HEX_A = 'a'.repeat(64);
const HEX_B = 'b'.repeat(64);
const ISO1 = '2026-12-16T00:00:00.000Z';
const ISO2 = '2026-12-16T00:00:01.000Z';

function rec(id, status = 'passed', durationMs = 5) {
  return { id, status, durationMs };
}

function realLine(line, opts = {}) {
  const built = core.W07_BUILTIN_SPECS[line] || {};
  const targetId = opts.targetId || built.targetId;
  const profile = opts.profile === undefined ? built.profile : opts.profile;
  const targetKind = opts.targetKind || built.targetKind || 'existing-suite';
  const startedAt = opts.startedAt || ISO1;
  const endedAt = opts.endedAt || ISO2;
  const status = opts.status || 'passed';
  const records = opts.records || [rec(targetId + '-T1', 'passed', 5)];
  return {
    line,
    sourceType: 'redacted-local',
    targetId,
    targetLabel: opts.targetLabel || (line + ' 受控目标'),
    targetKind,
    status,
    cause: opts.cause || 'none',
    profile,
    startedAt,
    endedAt,
    durationMs: opts.durationMs === undefined ? 100 : opts.durationMs,
    exitCode: opts.exitCode === undefined ? (status === 'failed' ? 1 : (status === 'incomplete' ? null : 0)) : opts.exitCode,
    version: {
      adapterVersion: opts.adapterVersion || '1.0',
      targetVersion: opts.targetVersion || 'target-v1',
      targetHash: opts.targetHash === undefined ? HEX_A : opts.targetHash
    },
    testRecords: records,
    resource: opts.resource || {
      available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
      rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
      summary: { cpuAvgPct: 10, memoryPeakMB: 80, cpuTimeMs: 20 },
      samples: [{ at: endedAt, cpuPct: 10, memoryMB: 80 }], reason: null
    },
    gaps: opts.gaps || [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  };
}

function unavailableLine(line, targetId) {
  const isW = line === 'W';
  const cause = isW ? 'not-integrated' : 'not-integrated';
  return {
    line,
    sourceType: 'unavailable',
    targetId,
    targetLabel: isW ? 'W 工作台适配层（非被验收工程线）' : line + ' 未接入实际生产者',
    targetKind: 'unavailable',
    status: 'not-run',
    cause,
    profile: null,
    startedAt: ISO1,
    endedAt: ISO1,
    durationMs: 0,
    exitCode: null,
    version: { adapterVersion: '1.0', targetVersion: 'unavailable', targetHash: null },
    testRecords: [],
    resource: {
      available: false, scope: null, method: null, rssUnit: null, cpuBasis: null,
      logicalCpus: null, summary: null, samples: [], reason: '未运行，未采集目标资源'
    },
    gaps: [
      { code: 'not-integrated', text: '无实际生产者接入；仅提供显式协议与合成示例' },
      { code: 'resource-unavailable', text: '未采集目标资源（目标未运行）' }
    ]
  };
}

function defaultAux() {
  return [
    unavailableLine('V', 'V-NO-PRODUCER'),
    unavailableLine('T', 'T-NO-PRODUCER'),
    unavailableLine('D', 'D-NO-PRODUCER'),
    unavailableLine('W', 'W-WORKBENCH-OBS')
  ];
}

function buildReceipt(opts) {
  const built = core.w07BuildReceipt({
    kind: opts.kind || 'unified-real',
    roundId: opts.roundId || 'w08-core-round-1',
    title: opts.title || 'W08 受控 W07 回执',
    source: opts.source,
    generatedAt: opts.generatedAt || '2026-12-16T01:00:00.000Z',
    lines: opts.lines
  });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  return built.receipt;
}

function makeMultiRoundArchive() {
  const versionByRound = ['v1', 'v1', 'v2', 'v2'];
  const statuses = {
    'A-REF-01': ['passed', 'passed', 'passed', 'failed'],
    'A-REF-02': ['failed', 'failed', 'failed', 'failed'],
    'A-REF-03': ['failed', 'passed', 'failed', 'failed'],
    'A-REF-04': ['failed', 'passed', 'passed', 'passed'],
    'A-REF-05': ['passed', 'passed', 'passed', 'passed'],
    'A-REF-06': ['passed', 'passed', 'passed', 'passed'],
    'A-REF-07': ['passed', 'passed', 'passed', 'passed']
  };
  const durations = {
    'A-REF-01': [10, 10.2, 10.5, 12],
    'A-REF-02': [6, 6.2, 6.4, 6.6],
    'A-REF-03': [5, 5, 6, 6.4],
    'A-REF-04': [7, 7, 7.2, 7.4],
    'A-REF-05': [10, 20, 35, 55],
    'A-REF-06': [5, 5, 5, 5],
    'A-REF-07': [10, 10.2, 10.4, 30]
  };
  const receipts = [];
  for (let ri = 0; ri < 4; ri += 1) {
    const day = String(16 + ri).padStart(2, '0');
    const startedAt = `2026-12-${day}T00:00:00.000Z`;
    const endedAt = `2026-12-${day}T00:00:01.000Z`;
    const generatedAt = `2026-12-${day}T00:00:02.000Z`;
    const aRecords = Object.keys(statuses).map((id) => rec(id, statuses[id][ri], durations[id][ri]));
    const aFailed = aRecords.some((item) => item.status === 'failed');
    const rRecords = [rec('R-ART-01', 'passed', 8 + ri * 0.5)];
    const hRecords = [rec('H-ASSET-01', ri === 3 ? 'skipped' : 'passed', 5), rec('H-ASSET-02', 'passed', 5.5)];
    const iosRecords = [rec('IOS-HOST-01', 'passed', 6 + ri * 0.2)];
    const lines = [
      realLine('A', { status: aFailed ? 'failed' : 'passed', exitCode: aFailed ? 1 : 0, records: aRecords, startedAt, endedAt }),
      realLine('R', { status: 'passed', exitCode: 0, records: rRecords, startedAt, endedAt }),
      realLine('H', { status: 'passed', exitCode: 0, records: hRecords, startedAt, endedAt }),
      realLine('iOS', { status: 'passed', exitCode: 0, records: iosRecords, startedAt, endedAt, targetVersion: versionByRound[ri], targetHash: HEX_A }),
      ...defaultAux()
    ];
    const receiptLines = ri === 2 ? lines.filter((item) => item.line !== 'R') : lines;
    receipts.push(buildReceipt({
      roundId: 'w08-core-multi-' + (ri + 1), generatedAt, lines: receiptLines
    }));
  }
  const archive = core.w08BuildArchive({ rounds: receipts, projectSummary: null, targetCommit: null });
  assert.equal(archive.ok, true, JSON.stringify(archive.errors || []));
  return archive.archive;
}

function makeRawSummary(overrides = {}) {
  const head = 'a'.repeat(40);
  const base = {
    checkout: { head, dirty: false },
    platform: 'macOS-15.6.1-arm64-arm-64bit',
    python: '3.15.0',
    started_at: '2026-12-16T10:00:00.123456+00:00',
    suites: ['contracts', 'synthetic', 'art-preview', 'native-workshop'],
    results: { contracts: 0, synthetic: 0, 'art-preview': 0, 'native-workshop': 0 },
    script_sha256: {
      contracts: '1'.repeat(64), synthetic: '2'.repeat(64),
      'art-preview': '3'.repeat(64), 'native-workshop': '4'.repeat(64)
    },
    finished_at: '2026-12-16T10:01:02.654321+00:00',
    final_checkout: { head, dirty: false },
    clean_commit: true
  };
  return Object.assign(base, overrides);
}

test('W08 档案：W07 白名单重建/隐私哨兵剥离、稳定别名、确定性、拒绝覆盖与混源/重复/未知键/大小', () => {
  const sentinelLines = [
    realLine('A', {
      targetId: 'A-SENTINEL-ACCOUNT-9', profile: 'sentinel-profile-9',
      targetLabel: 'SENTINEL_LABEL_9', adapterVersion: 'sentinel-ver-9',
      targetVersion: 'SENTINEL_VERSION_9', status: 'failed', exitCode: 1,
      records: [rec('SENTINEL-TEST-9', 'failed', 5)], durationMs: 10,
      gaps: [{ code: 'sentinel-gap-9', text: 'SENTINEL_GAP_TEXT_9' }, { code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
    }),
    ...defaultAux()
  ];
  const sentinelReceipt = buildReceipt({
    roundId: 'w07-sentinel-round-9', title: 'SENTINEL_TITLE_9',
    generatedAt: '2026-12-16T02:00:02.000Z', lines: sentinelLines
  });
  const built = core.w08BuildArchive({ rounds: [sentinelReceipt], projectSummary: null, targetCommit: null });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  const text = core.w08SerializeArchive(built.archive);
  const parsed = core.parseW08ArchiveText(text);
  assert.equal(parsed.ok, true, JSON.stringify(parsed.errors || []));
  assert.equal(parsed.archive.format, core.W08_ARCHIVE_FORMAT);
  assert.equal(parsed.archive.formatVersion, '1.0');
  assert.equal(parsed.archive.rules.rulesVersion, 'w08-rules/2');
  assert.equal(parsed.archive.rounds.length, 1);
  assert.equal(text.includes('SENTINEL'), false);
  assert.equal(text.includes('A-SENTINEL-ACCOUNT-9'), false);
  assert.equal(text.includes('sentinel-profile-9'), false);
  assert.equal(text.includes('SENTINEL_LABEL_9'), false);
  assert.equal(text.includes('SENTINEL_GAP_TEXT_9'), false);
  assert.equal(text.includes('SENTINEL-TEST-9'), false);
  const line = parsed.archive.rounds[0].lines.find((item) => item.line === 'A');
  assert.equal(line.attribution, 'external-protocol');
  assert.match(line.targetAlias, /^目标-A-[0-9A-F]{6}$/);
  assert.equal(line.gaps.includes('other-gap'), true);
  assert.equal(line.tests.length, 1);
  assert.match(line.tests[0].testAlias, /^检查项-A-[0-9A-F]{6}$/);
  assert.equal(core.w08SerializeArchive(parsed.archive) === text, true);
  const report = core.w08BuildQualityReport(parsed.archive, {});
  assert.equal(report.ok, true);
  assert.equal(report.json.includes('SENTINEL'), false);
  assert.equal(report.markdown.includes('SENTINEL'), false);
  assert.equal(report.json.includes('A-SENTINEL-ACCOUNT-9'), false);
  assert.equal(report.json.includes('SENTINEL_LABEL_9'), false);
  assert.equal(report.json.includes('SENTINEL_GAP_TEXT_9'), false);
  assert.equal(report.json.includes('SENTINEL-TEST-9'), false);
  assert.equal(core.w08SerializeQualityReportJson(report.report), core.w08SerializeQualityReportJson(
    core.w08BuildQualityReport(parsed.archive, {}).report));
  assert.equal(core.w08RenderQualityMarkdown(report.report), core.w08RenderQualityMarkdown(
    core.w08BuildQualityReport(parsed.archive, {}).report));

  // 未知键、别名篡改、重复轮次、混源、超限均拒绝且错误脱敏。
  const tampered = JSON.parse(text);
  tampered.extra = 'SENTINEL_EXTRA';
  const tamperedResult = core.parseW08ArchiveText(JSON.stringify(tampered));
  assert.equal(tamperedResult.ok, false);
  assert.equal(JSON.stringify(tamperedResult.errors).includes('SENTINEL'), false);
  const badAlias = JSON.parse(text);
  badAlias.rounds[0].lines[0].targetAlias = '目标-A-SENTINEL';
  const badAliasResult = core.parseW08ArchiveText(JSON.stringify(badAlias));
  assert.equal(badAliasResult.ok, false);
  assert.equal(JSON.stringify(badAliasResult.errors).includes('SENTINEL'), false);
  const duplicate = core.w08BuildArchive({ rounds: [sentinelReceipt, sentinelReceipt], projectSummary: null, targetCommit: null });
  assert.equal(duplicate.ok, false);
  assert.match(duplicate.errors[0].message, /重复轮次/);
  const syntheticReceipt = core.buildW07SyntheticReceipt();
  const mixed = core.w08BuildArchive({ rounds: [sentinelReceipt, syntheticReceipt], projectSummary: null, targetCommit: null });
  assert.equal(mixed.ok, false);
  assert.match(mixed.errors[0].message, /混入合成与实测/);
  const tooLarge = core.parseW08ArchiveText('{"x":"' + 'a'.repeat(core.W08_MAX_ARCHIVE_BYTES) + '"}');
  assert.equal(tooLarge.ok, false);
  assert.equal(core.w08BuildArchive({ rounds: new Array(core.W08_MAX_ROUNDS + 1).fill(sentinelReceipt), projectSummary: null, targetCommit: null }).ok, false);
  assert.equal(core.w08BuildArchive({ rounds: [], projectSummary: null, targetCommit: null }).ok, true);
  const emptyReport = core.w08BuildQualityReport(core.w08BuildArchive({ rounds: [], projectSummary: null, targetCommit: null }).archive, {});
  assert.equal(emptyReport.ok, true);
  assert.equal(emptyReport.report.findings.length, 0);
  assert.equal(emptyReport.report.scope.comparisonAvailable, false);
  assert.equal(emptyReport.report.summary.findingsTotal, 0);
});

test('W08 多轮回归规则：新增/连续/复发/恢复/持续变慢/覆盖缺失/未复验/待复核、区间隔离与基线切换', () => {
  const archive = makeMultiRoundArchive();
  const analyzed = core.w08AnalyzeArchive(archive, {});
  assert.equal(analyzed.ok, true);
  const a = analyzed.analysis;
  assert.equal(a.scope.windowRoundCount, 4);
  assert.equal(a.scope.baselineAlias, '轮次-01');
  assert.equal(a.scope.cutoffAlias, '轮次-04');
  assert.equal(a.rules.slowdownPct, 30);
  assert.equal(a.rules.slowdownAbsMs, 0.5);
  assert.equal(a.rules.persistentSlowdownTransitions, 2);
  assert.equal(a.summary.counts.new_failure, 1);
  assert.equal(a.summary.counts.persistent_failure, 1);
  assert.equal(a.summary.counts.recurrence, 1);
  assert.equal(a.summary.counts.recovered, 1);
  assert.equal(a.summary.counts.new_slowdown, 1);
  assert.equal(a.summary.counts.persistent_slowdown, 1);
  assert.equal(a.summary.counts.coverage_missing, 1);
  assert.equal(a.summary.counts.unverified, 2);
  assert.equal(a.summary.counts.review_needed, 1);
  assert.equal(a.summary.stableTests, 2);
  assert.equal(a.summary.testsObserved, 11);
  const byCategory = {};
  a.findings.forEach((item) => { (byCategory[item.category] = byCategory[item.category] || []).push(item); });
  assert.equal(byCategory.new_failure.length, 1);
  assert.equal(byCategory.new_failure[0].line, 'A');
  assert.equal(byCategory.new_failure[0].priority, 'P0');
  assert.equal(byCategory.new_failure[0].demo, false);
  assert.equal(byCategory.persistent_failure[0].reasonCodes.includes('persistent-failure'), true);
  assert.equal(byCategory.recurrence[0].reasonCodes.includes('recurrence'), true);
  assert.equal(byCategory.recovered[0].reasonCodes.includes('recovered'), true);
  assert.equal(byCategory.persistent_slowdown[0].reasonCodes.includes('persistent-slowdown'), true);
  assert.equal(byCategory.new_slowdown[0].reasonCodes.includes('slowdown-transition'), true);
  assert.equal(byCategory.coverage_missing[0].line, 'R');
  assert.equal(byCategory.coverage_missing[0].roundAlias, '轮次-03');
  assert.equal(byCategory.review_needed[0].line, 'iOS');
  assert.equal(byCategory.review_needed[0].reasonCodes.includes('target-version-changed'), true);
  assert.equal(byCategory.unverified.some((item) => item.testAlias && item.reasonCodes.includes('cutoff-test-skipped')), true);
  assert.equal(byCategory.unverified.some((item) => item.testAlias && item.reasonCodes.includes('incomplete-history')), true);
  assert.equal(a.knownGaps.map((item) => item.line).join(','), 'V,T,D,W');
  assert.equal(a.knownGaps.find((item) => item.line === 'W').code, 'w-self');
  assert.equal(a.lineTrends.find((item) => item.line === 'V').rounds[0].status, 'not-run');
  assert.equal(a.lineTrends.find((item) => item.line === 'V').rounds[0].durationMs, null);
  assert.equal(a.lineTrends.find((item) => item.line === 'V').rounds[0].cpuAvgPct, null);
  assert.equal(a.lineTrends.find((item) => item.line === 'R').rounds[2].present, false);
  const aTrend = a.lineTrends.find((item) => item.line === 'A');
  assert.equal(aTrend.rounds.map((r) => r.durationMs).join(','), '100,100,100,100');
  assert.equal(aTrend.rounds.every((r) => r.cpuAvgPct === 10 && r.memoryPeakMB === 80), true);
  assert.equal(a.verificationChecklist.length, a.findings.length);
  assert.equal(a.verificationChecklist[0].id, '复验-001');
  assert.equal(a.verificationChecklist[0].priority, 'P0');
  assert.equal(a.findings[0].id, '发现-001');
  assert.equal(a.findings[0].priority, 'P0');
  assert.equal(a.findings.some((item) => item.category === 'stable'), false);
  const report = core.w08BuildQualityReport(archive, {});
  assert.equal(report.ok, true);
  for (const forbidden of ['A-REFERENCE-CORE', 'A-REF-01', 'R-ART-PREVIEW-CORE', 'H-ASSET-01', 'IOS-HOST-01']) {
    assert.equal(report.json.includes(forbidden), false, 'report leaked raw id ' + forbidden);
    assert.equal(report.markdown.includes(forbidden), false, 'markdown leaked raw id ' + forbidden);
  }
  assert.match(report.markdown, /新增失败/);
  assert.match(report.markdown, /修复后复发/);
  assert.match(report.markdown, /持续变慢/);
  assert.match(report.markdown, /覆盖缺失/);
  assert.match(report.markdown, /待复核/);
  assert.match(report.markdown, /V 线：无实际生产者接入/);
  assert.equal(report.json.includes('可合并'), false);

  // 截止轮之前窗口：轮次-04 之后数据不污染，且不将截断历史误报为恢复/持续变慢。
  const cutoff2 = core.w08AnalyzeArchive(archive, { baselineAlias: '轮次-01', cutoffAlias: '轮次-02' });
  assert.equal(cutoff2.ok, true);
  assert.equal(cutoff2.analysis.scope.windowRoundCount, 2);
  assert.equal(cutoff2.analysis.scope.excludedAfterCutoffCount, 2);
  assert.equal(cutoff2.analysis.scope.windowRoundAliases.join(','), '轮次-01,轮次-02');
  assert.equal(cutoff2.analysis.summary.counts.new_failure, 0);
  assert.equal(cutoff2.analysis.summary.counts.recurrence, 0);
  assert.equal(cutoff2.analysis.summary.counts.recovered, 2);
  assert.equal(cutoff2.analysis.summary.counts.persistent_failure, 1);
  assert.equal(cutoff2.analysis.summary.counts.persistent_slowdown, 0);
  assert.equal(cutoff2.analysis.summary.counts.new_slowdown, 1);
  assert.equal(cutoff2.analysis.summary.counts.coverage_missing, 0);
  assert.equal(cutoff2.analysis.summary.counts.review_needed, 0);
  assert.equal(cutoff2.analysis.summary.stableTests, 7);
  assert.equal(cutoff2.analysis.summary.currentProblemCount, 2);
  assert.equal(cutoff2.analysis.summary.historicalRiskCount, 2);
  assert.equal(cutoff2.analysis.findings.every((item) => item.timeline.every((t) => ['轮次-01', '轮次-02'].includes(t.roundAlias))), true);
  assert.equal(cutoff2.analysis.findings.some((item) => item.timeline.some((t) => t.state === 'failed' && t.roundAlias === '轮次-04')), false);

  // 基线切换 + 去除后段：iOS 版本在 r3-r4 一致，待复核消失；复发基线重置为连续失败。
  const switched = core.w08AnalyzeArchive(archive, { baselineAlias: '轮次-03', cutoffAlias: '轮次-04' });
  assert.equal(switched.ok, true);
  assert.equal(switched.analysis.scope.windowRoundCount, 2);
  assert.equal(switched.analysis.scope.excludedBeforeBaselineCount, 2);
  assert.equal(switched.analysis.summary.counts.review_needed, 0);
  assert.equal(switched.analysis.summary.counts.new_failure, 1);
  assert.equal(switched.analysis.summary.counts.recurrence, 0);
  assert.equal(switched.analysis.summary.counts.persistent_failure, 2);
  assert.equal(switched.analysis.summary.counts.recovered, 0);
  assert.equal(switched.analysis.summary.counts.new_slowdown, 2);
  assert.equal(switched.analysis.summary.counts.persistent_slowdown, 0);
  assert.equal(switched.analysis.summary.counts.coverage_missing, 1);
  assert.equal(switched.analysis.summary.counts.unverified, 2);
  assert.equal(switched.analysis.summary.stableTests, 4);
  assert.equal(switched.analysis.lineTrends.find((item) => item.line === 'iOS').contextCompatible, true);

  // 基线晚于截止：选择无效、无发现/计数、不污染；单轮无回归结论。
  const invalid = core.w08AnalyzeArchive(archive, { baselineAlias: '轮次-04', cutoffAlias: '轮次-02' });
  assert.equal(invalid.ok, true);
  assert.equal(invalid.analysis.scope.selectionValid, false);
  assert.equal(invalid.analysis.findings.length, 0);
  assert.equal(invalid.analysis.summary.findingsTotal, 0);
  assert.equal(invalid.analysis.summary.counts.new_failure, 0);
  assert.equal(invalid.analysis.summary.counts.recovered, 0);
  const single = core.w08AnalyzeArchive(archive, { baselineAlias: '轮次-01', cutoffAlias: '轮次-01' });
  assert.equal(single.ok, true);
  assert.equal(single.analysis.scope.comparisonAvailable, false);
  assert.equal(single.analysis.summary.counts.current_failure, 3);
  assert.equal(single.analysis.findings.length, 3);
  assert.equal(single.analysis.findings.every((item) => item.category === 'current_failure' && item.currentProblem && item.currentState === 'failed' && item.reasonCodes.includes('current-failure') && item.reasonCodes.includes('no-prior-observed')), true);
  assert.equal(single.analysis.summary.counts.new_failure, 0);
  assert.equal(single.analysis.summary.counts.persistent_failure, 0);
  assert.equal(single.analysis.summary.counts.persistent_slowdown, 0);
  assert.equal(single.analysis.summary.counts.recovered, 0);
  assert.equal(single.analysis.summary.stableTests, 0);
  assert.equal(core.w08FilterFindings(a.findings, { line: 'A', category: 'recurrence' }).length, 1);
  assert.equal(core.w08FilterFindings(a.findings, { line: 'R', category: 'coverage_missing' }).length, 1);
  assert.equal(core.w08FilterFindings(a.findings, { priority: 'P0' }).length, 3);
});

test('W08 上下文不兼容/跳过/缺席/同时间戳/空数据/合成演示严格不误报通过或恢复退化', () => {
  // 资源采样口径变化、目标变化、跳过与缺席不得误报恢复/稳定/退化。
  const mk = (roundId, generatedAt, opts) => buildReceipt({
    roundId, generatedAt, lines: [
      realLine('A', {
        status: opts.aFailed ? 'failed' : 'passed', exitCode: opts.aFailed ? 1 : 0,
        records: [rec('A-REF-01', opts.aFailed ? 'failed' : 'passed', opts.durationMs || 10)],
        resource: opts.resource,
        targetVersion: opts.targetVersion || 'target-v1',
        targetHash: opts.targetHash || HEX_A
      }),
      realLine('R', { records: [rec('R-ART-01', 'passed', 8)], resource: opts.resource }),
      realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)], resource: opts.resource }),
      realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)], resource: opts.resource }),
      ...defaultAux()
    ]
  });
  const baseResource = () => ({
    available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
    rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
    summary: { cpuAvgPct: 10, memoryPeakMB: 80, cpuTimeMs: 20 },
    samples: [{ at: ISO2, cpuPct: 10, memoryMB: 80 }], reason: null
  });
  const r1 = mk('ctx-1', '2026-12-16T03:00:02.000Z', { resource: baseResource() });
  const changedResource = Object.assign(baseResource(), { logicalCpus: 8 });
  const r2 = mk('ctx-2', '2026-12-16T04:00:02.000Z', { resource: changedResource });
  const ctxArchive = core.w08BuildArchive({ rounds: [r1, r2], projectSummary: null, targetCommit: null });
  assert.equal(ctxArchive.ok, true);
  const ctxAn = core.w08AnalyzeArchive(ctxArchive.archive, {});
  assert.equal(ctxAn.ok, true);
  assert.equal(ctxAn.analysis.summary.counts.review_needed, 4);
  assert.equal(ctxAn.analysis.summary.counts.recovered, 0);
  assert.equal(ctxAn.analysis.summary.counts.new_failure, 0);
  assert.equal(ctxAn.analysis.summary.counts.new_slowdown, 0);
  assert.equal(ctxAn.analysis.findings.every((item) => item.category === 'review_needed'), true);
  assert.equal(ctxAn.analysis.findings[0].reasonCodes.includes('resource-condition-changed'), true);

  // 缺席/跳过：fail -> 跳过 -> pass 不误报恢复；跳过本身不当作通过。
  const skip1 = buildReceipt({ roundId: 'skip-1', generatedAt: '2026-12-16T05:00:02.000Z', lines: [
    realLine('A', { status: 'failed', exitCode: 1, records: [rec('A-REF-01', 'failed', 10)] }), ...defaultAux()
  ] });
  const skip2 = buildReceipt({ roundId: 'skip-2', generatedAt: '2026-12-16T06:00:02.000Z', lines: [
    realLine('A', { status: 'passed', exitCode: 0, records: [rec('A-REF-01', 'skipped', 0), rec('A-REF-02', 'passed', 5)] }), ...defaultAux()
  ] });
  const skip3 = buildReceipt({ roundId: 'skip-3', generatedAt: '2026-12-16T07:00:02.000Z', lines: [
    realLine('A', { status: 'passed', exitCode: 0, records: [rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 5)] }), ...defaultAux()
  ] });
  const skipArchive = core.w08BuildArchive({ rounds: [skip1, skip2, skip3], projectSummary: null, targetCommit: null });
  assert.equal(skipArchive.ok, true);
  const skipAn = core.w08AnalyzeArchive(skipArchive.archive, {});
  assert.equal(skipAn.ok, true);
  assert.equal(skipAn.analysis.summary.counts.recovered, 0);
  assert.equal(skipAn.analysis.summary.counts.unverified >= 1, true);
  assert.equal(skipAn.analysis.findings.some((item) => item.testAlias && item.category === 'recovered'), false);

  // 外部脱敏协议 V 线：归属 external-protocol，不计入内置；与内置混比时归属变化触发待复核。
  const ext = buildReceipt({ roundId: 'ext-1', generatedAt: '2026-12-16T08:00:02.000Z', lines: [
    realLine('A', { records: [rec('A-REF-01', 'passed', 10)] }),
    realLine('V', {
      targetId: 'V-EXTERNAL-01', profile: 'v-external', targetKind: 'existing-suite',
      status: 'passed', exitCode: 0, records: [rec('V-EXT-01', 'passed', 2)]
    }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    unavailableLine('T', 'T-NO-PRODUCER'), unavailableLine('D', 'D-NO-PRODUCER'), unavailableLine('W', 'W-WORKBENCH-OBS')
  ] });
  const ext2 = buildReceipt({ roundId: 'ext-2', generatedAt: '2026-12-16T09:00:02.000Z', lines: [
    realLine('A', { records: [rec('A-REF-01', 'passed', 10)] }),
    realLine('V', {
      targetId: 'V-EXTERNAL-01', profile: 'v-external', targetKind: 'existing-suite',
      status: 'passed', exitCode: 0, records: [rec('V-EXT-01', 'passed', 2)]
    }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    unavailableLine('T', 'T-NO-PRODUCER'), unavailableLine('D', 'D-NO-PRODUCER'), unavailableLine('W', 'W-WORKBENCH-OBS')
  ] });
  const extArchive = core.w08BuildArchive({ rounds: [ext, ext2], projectSummary: null, targetCommit: null });
  assert.equal(extArchive.ok, true);
  const extLine = extArchive.archive.rounds[0].lines.find((item) => item.line === 'V');
  assert.equal(extLine.attribution, 'external-protocol');
  const extAn = core.w08AnalyzeArchive(extArchive.archive, {});
  assert.equal(extAn.analysis.findings.some((item) => item.category === 'review_needed'), false);
  assert.equal(extAn.analysis.findings.some((item) => item.category === 'new_failure' || item.category === 'persistent_slowdown'), false);
  assert.equal(extAn.analysis.knownGaps.some((item) => item.line === 'V'), false);
  assert.equal(extAn.analysis.knownGaps.some((item) => item.line === 'T'), true);

  // 相同时间戳：输入顺序不同但排序/档案/结论一致，不丢轮次。
  const sameA = buildReceipt({ roundId: 'same-b', generatedAt: '2026-12-16T10:00:02.000Z', lines: [
    realLine('A', { records: [rec('A-REF-01', 'passed', 10)] }), ...defaultAux()
  ] });
  const sameB = buildReceipt({ roundId: 'same-a', generatedAt: '2026-12-16T10:00:02.000Z', lines: [
    realLine('A', { records: [rec('A-REF-01', 'failed', 10)], status: 'failed', exitCode: 1 }), ...defaultAux()
  ] });
  const same1 = core.w08BuildArchive({ rounds: [sameA, sameB], projectSummary: null, targetCommit: null });
  const same2 = core.w08BuildArchive({ rounds: [sameB, sameA], projectSummary: null, targetCommit: null });
  assert.equal(same1.ok && same2.ok, true);
  assert.equal(core.w08SerializeArchive(same1.archive), core.w08SerializeArchive(same2.archive));
  const sameReport1 = core.w08BuildQualityReport(same1.archive, {});
  const sameReport2 = core.w08BuildQualityReport(same2.archive, {});
  assert.equal(sameReport1.json, sameReport2.json);
  assert.equal(same1.archive.rounds.length, 2);
  assert.equal(same1.archive.rounds[0].roundKey < same1.archive.rounds[1].roundKey, true);

  // 合成演示：真实 findings/counts 始终为空，demo 单列并 excludedFromReal；不误报真实恢复/退化。
  const synthetic = core.w08BuildSyntheticArchive();
  assert.ok(synthetic);
  const synAn = core.w08AnalyzeArchive(synthetic, {});
  assert.equal(synAn.ok, true);
  assert.equal(synAn.analysis.scope.sourceMode, 'synthetic');
  assert.equal(synAn.analysis.findings.length, 0);
  assert.equal(synAn.analysis.summary.findingsTotal, 0);
  assert.equal(synAn.analysis.summary.counts.recovered, 0);
  assert.equal(synAn.analysis.summary.counts.persistent_slowdown, 0);
  assert.equal(synAn.analysis.summary.realEvidenceAvailable, false);
  assert.equal(synAn.analysis.demo.present, true);
  assert.equal(synAn.analysis.demo.findings.every((item) => item.demo && item.excludedFromReal), true);
  const dc = synAn.analysis.demo.summary.counts;
  assert.equal(dc.new_failure, 1);
  assert.equal(dc.persistent_failure, 1);
  assert.equal(dc.recurrence, 1);
  assert.equal(dc.recovered, 1);
  assert.equal(dc.persistent_slowdown, 1);
  assert.equal(dc.coverage_missing, 1);
  assert.equal(dc.unverified, 2);
  assert.equal(dc.review_needed, 1);
  const synReport = core.w08BuildQualityReport(synthetic, {});
  assert.equal(synReport.ok, true);
  assert.equal(synReport.report.findings.length, 0);
  assert.equal(synReport.report.demo.findings.length, 9);
  assert.match(synReport.markdown, /合成演示/);
  assert.match(synReport.markdown, /excludedFromReal/);
  assert.equal(synReport.json.includes('"category":"recovered","categoryLabel":"恢复"') && synReport.report.findings.length > 0, false);
  assert.equal(synReport.report.demo.summary.historicalRiskCount, 1);
  assert.equal(synReport.report.demo.summary.currentProblemCount, 4);
  assert.equal(synReport.report.demo.findings.every((item) => item.currentState && item.currentStateLabel && item.nature && item.natureLabel), true);
});

test('W08 项目级本地检查分析：真实 isoformat/负码/缺组/脏树/矛盾/目标核对与脱敏归档', () => {
  const raw = makeRawSummary();
  const parsed = core.parseW08LocalChecksSummaryText(JSON.stringify(raw));
  assert.equal(parsed.ok, true);
  assert.equal(parsed.summary.durationMs, 62530.865);
  assert.equal(parsed.summary.platformClass, 'macos');
  assert.equal(parsed.summary.pythonMajorMinor, '3.15');
  const head = raw.checkout.head;
  const analysis = core.w08AnalyzeLocalChecks(parsed.summary, head);
  assert.equal(analysis.ok, true);
  const a = analysis.analysis;
  assert.equal(a.reportType, core.W08_LOCAL_ANALYSIS_FORMAT);
  assert.equal(a.formatVersion, '1.0');
  assert.equal(a.localEvidenceReady, true);
  assert.equal(a.syntheticDemo, false);
  assert.equal(a.readinessBasis, 'declared-summary-fields-only');
  assert.equal(a.targetCommit.status, 'matched');
  assert.equal(a.targetCommit.matched, true);
  assert.equal(a.localEvidenceReadyLabel.includes('仅声明完整度'), true);
  assert.equal(a.notice.includes('未核验实际日志'), true);
  assert.equal(a.missingSuites.length, 0);
  assert.equal(a.failedSuites.length, 0);
  assert.equal(a.blockers.length, 0);
  assert.equal(a.mergeConclusion, 'not-granted');
  assert.equal(a.notice.includes('不授予合并结论'), true);
  assert.equal(a.suites.length, 4);
  assert.equal(a.suites.every((item) => item.exitStatus === 'passed' && item.scriptFingerprintShort.length === 12), true);
  assert.equal(a.checkout.consistent, true);
  assert.equal(a.cleanCommit.declared, true);
  assert.equal(a.cleanCommit.computed, true);
  const localMd = core.w08RenderLocalChecksMarkdown(a);
  const localJson = JSON.stringify(a);
  assert.equal(localMd.includes('可合并'), false);
  assert.equal(localJson.includes('可合并'), false);
  assert.equal(localMd.includes(raw.platform), false);
  assert.equal(localJson.includes(raw.platform), false);
  assert.equal(localJson.includes('"3.15.0"'), false);
  assert.equal(localMd.includes(head), true);

  // 目标提交不匹配/未提供/格式非法/短前缀（前缀不得放行）。
  const mismatch = core.w08AnalyzeLocalChecks(parsed.summary, 'b'.repeat(40));
  assert.equal(mismatch.analysis.localEvidenceReady, false);
  assert.equal(mismatch.analysis.targetCommit.status, 'mismatch');
  assert.equal(mismatch.analysis.blockers.some((item) => item.code === 'target-commit-mismatch'), true);
  const prefix = core.w08AnalyzeLocalChecks(parsed.summary, head.slice(0, 12));
  assert.equal(prefix.ok, true);
  assert.equal(prefix.analysis.localEvidenceReady, false);
  assert.equal(prefix.analysis.targetCommit.status, 'invalid');
  assert.equal(prefix.analysis.targetCommit.matched, false);
  assert.equal(prefix.analysis.blockers.some((item) => item.code === 'target-commit-invalid'), true);
  assert.equal(core.w08NormalizeTargetCommit(head.slice(0, 7)).valid, false);
  assert.equal(core.w08NormalizeTargetCommit(head).valid, true);
  assert.equal(core.w08NormalizeTargetCommit(head.toUpperCase()).value, head);
  const demoRaw = makeRawSummary({ w08_synthetic_demo: true });
  const demoParsed = core.parseW08LocalChecksSummaryText(JSON.stringify(demoRaw));
  assert.equal(demoParsed.ok, true);
  assert.equal(demoParsed.summary.syntheticDemo, true);
  const demoAn = core.w08AnalyzeLocalChecks(demoParsed.summary, head).analysis;
  assert.equal(demoAn.syntheticDemo, true);
  assert.equal(demoAn.syntheticDemoLabel.includes('合成演示摘要'), true);
  assert.equal(demoAn.localEvidenceReady, false);
  assert.equal(demoAn.targetCommit.status, 'matched');
  assert.equal(demoAn.blockers.some((item) => item.code === 'synthetic-demo-summary'), true);
  assert.equal(demoAn.localEvidenceReadyLabel.includes('合成演示摘要'), true);
  const demoMd = core.w08RenderLocalChecksMarkdown(demoAn);
  assert.match(demoMd, /合成演示摘要（非真实本地检查证据）/);
  assert.match(demoMd, /本地证据齐备\/就绪声明（非合并结论）：否/);
  assert.match(demoMd, /就绪语义：仅表达 summary\.json 声明字段的完整度/);
  const missingTarget = core.w08AnalyzeLocalChecks(parsed.summary, null);
  assert.equal(missingTarget.analysis.localEvidenceReady, false);
  assert.equal(missingTarget.analysis.targetCommit.status, 'not-provided');
  const invalidTarget = core.w08AnalyzeLocalChecks(parsed.summary, '<SENTINEL>"');
  assert.equal(invalidTarget.analysis.localEvidenceReady, false);
  assert.equal(invalidTarget.analysis.targetCommit.status, 'invalid');
  assert.equal(JSON.stringify(invalidTarget.analysis).includes('SENTINEL'), false);
  assert.equal(core.w08RenderLocalChecksMarkdown(invalidTarget.analysis).includes('SENTINEL'), false);

  // 缺组、负退出码、非零、脏树、checkout 变化、矛盾、时间倒置、指纹缺失。
  const subset = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({
    suites: ['contracts'], results: { contracts: -9 }, script_sha256: { contracts: '1'.repeat(64) }
  })));
  assert.equal(subset.ok, true);
  const subAn = core.w08AnalyzeLocalChecks(subset.summary, head).analysis;
  assert.equal(subAn.localEvidenceReady, false);
  assert.equal(subAn.missingSuites.length, 3);
  assert.equal(subAn.failedSuites[0], 'contracts');
  assert.equal(subAn.suites.find((item) => item.name === 'contracts').exitStatus, 'failed-signal');
  assert.equal(subAn.suites.find((item) => item.name === 'contracts').statusLabel.includes('-9'), true);
  assert.equal(subAn.blockers.some((item) => item.code === 'failed-suite-contracts'), true);
  assert.equal(subAn.blockers.some((item) => item.code === 'missing-suite-synthetic'), true);

  const dirty = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({
    checkout: { head, dirty: true }, final_checkout: { head, dirty: true }, clean_commit: false
  }))).summary;
  const dirtyAn = core.w08AnalyzeLocalChecks(dirty, head).analysis;
  assert.equal(dirtyAn.localEvidenceReady, false);
  assert.equal(dirtyAn.blockers.some((item) => item.code === 'dirty-tree'), true);
  assert.equal(dirtyAn.cleanCommit.declared, false);
  assert.equal(dirtyAn.cleanCommit.computed, false);

  const contradiction = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({
    checkout: { head, dirty: true }, final_checkout: { head, dirty: true }, clean_commit: true
  })));
  assert.equal(contradiction.ok, true);
  assert.equal(contradiction.summary.issues.includes('clean-commit-inconsistent'), true);
  const contradictionAn = core.w08AnalyzeLocalChecks(contradiction.summary, head).analysis;
  assert.equal(contradictionAn.localEvidenceReady, false);
  assert.equal(contradictionAn.contradictions.some((item) => item.code === 'clean-commit-inconsistent'), true);
  assert.equal(contradictionAn.blockers.some((item) => item.code === 'contradiction-clean-commit-inconsistent'), true);

  const changed = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({
    final_checkout: { head: 'b'.repeat(40), dirty: false }, clean_commit: true
  })));
  assert.equal(changed.ok, true);
  assert.equal(changed.summary.issues.includes('clean-commit-inconsistent'), true);
  const changedAn = core.w08AnalyzeLocalChecks(changed.summary, head).analysis;
  assert.equal(changedAn.checkout.consistent, false);
  assert.equal(changedAn.blockers.some((item) => item.code === 'checkout-changed'), true);
  assert.equal(changedAn.localEvidenceReady, false);

  const reversed = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({
    started_at: '2026-12-16T10:02:00.000000+00:00', finished_at: '2026-12-16T10:01:00.000000+00:00'
  }))).summary;
  assert.equal(reversed.durationMs, null);
  assert.equal(reversed.issues.includes('time-reversed'), true);
  const reversedAn = core.w08AnalyzeLocalChecks(reversed, head).analysis;
  assert.equal(reversedAn.localEvidenceReady, false);
  assert.equal(reversedAn.sourceSummary.durationMs, null);

  const missingScript = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({
    script_sha256: { contracts: '1'.repeat(64), synthetic: '2'.repeat(64), 'art-preview': '3'.repeat(64) }
  }))).summary;
  assert.equal(missingScript.issues.includes('missing-script-sha256'), true);
  assert.equal(core.w08AnalyzeLocalChecks(missingScript, head).analysis.localEvidenceReady, false);

  const rawStatus = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({ results: { contracts: 2, synthetic: 0, 'art-preview': 0, 'native-workshop': 0 } }))).summary;
  assert.equal(core.w08AnalyzeLocalChecks(rawStatus, head).analysis.localEvidenceReady, false);

  // 结构错误脱敏拒绝：未知键、坏时间、未知 suite、坏平台/版本、非整数退出码、符号/大小。
  const badUnknown = Object.assign(makeRawSummary(), { SENTINEL_KEY: 'SENTINEL_VALUE' });
  const badUnknownResult = core.parseW08LocalChecksSummaryText(JSON.stringify(badUnknown));
  assert.equal(badUnknownResult.ok, false);
  assert.equal(JSON.stringify(badUnknownResult.errors).includes('SENTINEL'), false);
  const badTime = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({ started_at: '2026-12-16 10:00:00' })));
  assert.equal(badTime.ok, false);
  const badSuite = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({ suites: ['contracts', 'SENTINEL'] })));
  assert.equal(badSuite.ok, false);
  assert.equal(JSON.stringify(badSuite.errors).includes('SENTINEL'), false);
  const badPython = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({ python: '<img src=x>' })));
  assert.equal(badPython.ok, false);
  const badExit = core.parseW08LocalChecksSummaryText(JSON.stringify(makeRawSummary({ results: { contracts: '1', synthetic: 0, 'art-preview': 0, 'native-workshop': 0 } })));
  assert.equal(badExit.ok, false);
  assert.equal(core.parseW08LocalChecksSummaryText('{not json').ok, false);
  assert.equal(core.parseW08LocalChecksSummaryText('x'.repeat(core.W08_MAX_SUMMARY_BYTES + 1)).ok, false);

  // 平台原文不进入快照/档案/报告；独立项目摘要随档案保存且不关联 W07 轮次。
  const platformSentinel = 'PLATFORM-SENTINEL-' + '<img src=x>';
  const rawInjected = makeRawSummary({ platform: platformSentinel });
  const injected = core.parseW08LocalChecksSummaryText(JSON.stringify(rawInjected));
  assert.equal(injected.ok, true);
  assert.equal(injected.summary.platformClass, 'other');
  const syntheticArchive = core.w08BuildSyntheticArchive();
  const withSummary = core.w08MergeArchive(syntheticArchive, [], {
    projectSummary: injected.summary,
    targetCommit: head
  });
  assert.equal(withSummary.ok, true);
  const serialized = core.w08SerializeArchive(withSummary.archive);
  assert.equal(serialized.includes('PLATFORM-SENTINEL'), false);
  assert.equal(serialized.includes('<img'), false);
  const parsedArchive = core.parseW08ArchiveText(serialized);
  assert.equal(parsedArchive.ok, true);
  const report = core.w08BuildQualityReport(parsedArchive.archive, {});
  assert.equal(report.ok, true);
  assert.equal(report.json.includes('PLATFORM-SENTINEL'), false);
  assert.equal(report.markdown.includes('PLATFORM-SENTINEL'), false);
  assert.equal(report.report.projectChecks.separate, true);
  assert.equal(report.report.projectChecks.linkedToRounds, false);
  assert.equal(report.report.projectChecks.analysis.targetCommit.status, 'matched');
  assert.equal(report.report.projectChecks.analysis.localEvidenceReady, true);
  const projectText = JSON.stringify(report.report.projectChecks);
  assert.equal(projectText.includes('轮次-'), false);
  assert.equal(projectText.includes('检查项-'), false);
  assert.equal(report.json.includes('可合并'), false);
  assert.equal(report.report.demo.findings.every((item) => item.excludedFromReal), true);
  assert.equal(report.report.findings.length, 0);
});

test('W08 样例、Schema、静态安全与可复核文档边界', () => {
  const syntheticSample = fs.readFileSync(path.join(ROOT, 'data', 'w08-synthetic-history.json'), 'utf8');
  const parsedSample = core.parseW08ArchiveText(syntheticSample);
  assert.equal(parsedSample.ok, true, JSON.stringify(parsedSample.errors || []));
  assert.equal(core.w08SerializeArchive(parsedSample.archive), syntheticSample);
  assert.equal(parsedSample.archive.rounds.length, 4);
  assert.equal(parsedSample.archive.rounds.every((round) => round.sourceType === 'synthetic'), true);
  const summarySample = fs.readFileSync(path.join(ROOT, 'data', 'w08-local-checks-synthetic.json'), 'utf8');
  const rawSummarySample = JSON.parse(summarySample);
  const parsedSummary = core.parseW08LocalChecksSummaryText(summarySample);
  assert.equal(parsedSummary.ok, true);
  assert.equal(rawSummarySample.w08_synthetic_demo, true);
  assert.equal(parsedSummary.summary.syntheticDemo, true);
  const sampleAnalysis = core.w08AnalyzeLocalChecks(parsedSummary.summary, rawSummarySample.checkout.head.slice(0, 7)).analysis;
  assert.equal(sampleAnalysis.localEvidenceReady, false);
  assert.equal(sampleAnalysis.targetCommit.status, 'invalid');
  assert.equal(sampleAnalysis.syntheticDemo, true);
  const sampleFull = core.w08AnalyzeLocalChecks(parsedSummary.summary, rawSummarySample.checkout.head).analysis;
  assert.equal(sampleFull.localEvidenceReady, false);
  assert.equal(sampleFull.targetCommit.status, 'matched');
  assert.equal(sampleFull.syntheticDemo, true);
  assert.equal(sampleFull.blockers.some((item) => item.code === 'synthetic-demo-summary'), true);
  assert.equal(sampleAnalysis.sourceSummary.startedAt.endsWith('+00:00'), true);
  assert.equal(sampleAnalysis.sourceSummary.startedAt.includes('.123456'), true);

  for (const file of ['w08-quality-archive-v1.schema.json', 'w08-local-checks-summary-v1.schema.json']) {
    const schemaPath = path.join(ROOT, 'schema', file);
    assert.ok(fs.existsSync(schemaPath));
    const schema = JSON.parse(fs.readFileSync(schemaPath, 'utf8'));
    assert.equal(schema.$schema, 'https://json-schema.org/draft/2020-12/schema');
    assert.equal(JSON.stringify(schema).includes('$ref": "http'), false);
  }
  const archiveSchema = JSON.parse(fs.readFileSync(path.join(ROOT, 'schema', 'w08-quality-archive-v1.schema.json'), 'utf8'));
  assert.equal(archiveSchema.properties.rounds.maxItems, core.W08_MAX_ROUNDS);
  assert.equal(archiveSchema.properties.rules.properties.slowdownPct.const, 30);
  assert.equal(archiveSchema.properties.rules.properties.rulesVersion.const, 'w08-rules/2');
  assert.equal(archiveSchema.properties.targetCommit.oneOf[1].pattern, '^[0-9a-f]{40}(?:[0-9a-f]{24})?$');
  assert.equal(archiveSchema.properties.projectSummary.oneOf[1].required.includes('syntheticDemo'), true);
  const lineSchema = archiveSchema.properties.rounds.items.properties.lines.items;
  assert.equal(lineSchema.properties.tests.maxItems, 60);
  assert.match(lineSchema.description, /不含原始/);
  const summarySchema = JSON.parse(fs.readFileSync(path.join(ROOT, 'schema', 'w08-local-checks-summary-v1.schema.json'), 'utf8'));
  assert.match(summarySchema.properties.started_at.pattern, /\\d\{4\}/);
  assert.match(summarySchema.description, /不授予合并结论/);
  assert.equal(summarySchema.properties.w08_synthetic_demo.type, 'boolean');
  assert.equal(summarySchema.required.includes('w08_synthetic_demo'), false);
  assert.match(summarySchema.description, /完整 Git SHA/);
  assert.match(summarySchema.description, /未核验实际日志/);

  const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
  assert.equal((html.match(/<script\s+src=/g) || []).length, 5);
  for (const id of ['w08OpenTopBtn', 'w08Entry', 'w08OpenBtn', 'w08Panel', 'w08BackBtn', 'w08ImportArchiveBtn',
    'w08ImportReceiptsBtn', 'w08SampleBtn', 'w08BaselineSelect', 'w08CutoffSelect', 'w08FindingList',
    'w08ChecklistList', 'w08TrendTable', 'w08SummaryFileInput', 'w08TargetShaInput', 'w08ProjectResult',
    'w08ExportArchiveBtn', 'w08ExportMdBtn', 'w08ExportJsonBtn']) {
    assert.ok(html.includes('id="' + id + '"'), 'missing W08 id ' + id);
  }
  assert.equal(/<a\s/i.test(html), false);
  const app = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  const coreSrc = fs.readFileSync(path.join(ROOT, 'assets', 'workbench-core.js'), 'utf8');
  for (const pattern of [/innerHTML/, /\beval\s*\(/, /\bfetch\s*\(/, /localStorage/, /sessionStorage/, /XMLHttpRequest/, /WebSocket/, /location\.href/]) {
    assert.equal(pattern.test(app), false, 'app forbidden ' + pattern);
    assert.equal(pattern.test(coreSrc), false, 'core forbidden ' + pattern);
  }
  const w08Source = fs.readFileSync(path.join(ROOT, 'tools', 'w08-quality.mjs'), 'utf8') +
    fs.readFileSync(path.join(ROOT, 'tools', 'w08-local-checks.mjs'), 'utf8') +
    fs.readFileSync(path.join(ROOT, 'tools', 'w08-io.mjs'), 'utf8');
  assert.equal(/child_process/.test(w08Source), false);
  assert.equal(/readdirSync/.test(w08Source), false);
  assert.match(fs.readFileSync(path.join(ROOT, 'tools', 'w08-local-checks.mjs'), 'utf8'), /不写任何文件/);
  assert.equal(core.w08Sha256('abc'), 'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
  assert.equal(core.w08TestAliasFor('A', 'SYN-A-01'), core.w08TestAliasFor('A', 'SYN-A-01'));
  assert.notEqual(core.w08TestAliasFor('A', 'SYN-A-01'), core.w08TestAliasFor('R', 'SYN-A-01'));
});


function ruleReceipt(opts) {
  const startedAt = opts.startedAt || '2026-12-16T00:00:00.000Z';
  const endedAt = opts.endedAt || '2026-12-16T00:00:01.000Z';
  const records = opts.aRecords || [rec('A-REF-01', 'passed', 10)];
  const hasFailed = records.some((item) => item.status === 'failed');
  const lines = [
    realLine('A', {
      status: opts.aStatus || (hasFailed ? 'failed' : 'passed'),
      cause: opts.aCause || 'none',
      exitCode: opts.aExitCode === undefined ? (hasFailed ? 1 : 0) : opts.aExitCode,
      records, startedAt, endedAt,
      targetVersion: opts.aVersion || 'target-v1',
      resource: opts.aResource,
      gaps: opts.aGaps
    }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)], startedAt, endedAt }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)], startedAt, endedAt }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)], startedAt, endedAt }),
    ...defaultAux()
  ];
  return buildReceipt({
    roundId: opts.roundId,
    generatedAt: opts.generatedAt,
    lines: opts.extraLines ? lines.filter((line) => !opts.omitLines?.includes(line.line)).concat(opts.extraLines) : lines.filter((line) => !(opts.omitLines || []).includes(line.line))
  });
}

test('W08 当前问题与历史风险边界：不跨缺测/跳过/不兼容拼连续失败、单轮失败不称新增、当前恢复不冒充仍失败、恢复不掩盖持续变慢', () => {
  // 1) fail → 缺测 → fail：不能过滤缺测后判连续失败，须明确当前失败/待复验。
  const failMissing = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-m1', generatedAt: '2026-12-16T01:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10), rec('A-REF-02', 'passed', 5)] }),
      ruleReceipt({ roundId: 'edge-m2', generatedAt: '2026-12-16T02:00:02.000Z', aRecords: [rec('A-REF-02', 'passed', 5)] }),
      ruleReceipt({ roundId: 'edge-m3', generatedAt: '2026-12-16T03:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10), rec('A-REF-02', 'passed', 5)] })
    ], projectSummary: null, targetCommit: null
  });
  assert.equal(failMissing.ok, true, JSON.stringify(failMissing.errors || []));
  const failMissingAn = core.w08AnalyzeArchive(failMissing.archive, {}).analysis;
  assert.equal(failMissingAn.summary.counts.persistent_failure, 0);
  assert.equal(failMissingAn.summary.counts.new_failure, 0);
  assert.equal(failMissingAn.summary.counts.recurrence, 0);
  assert.equal(failMissingAn.summary.counts.current_failure, 1);
  const cf = failMissingAn.findings.find((item) => item.category === 'current_failure');
  assert.equal(cf.currentState, 'failed');
  assert.equal(cf.currentProblem, true);
  assert.equal(cf.historicalRisk, false);
  assert.equal(cf.nature, 'current-problem');
  assert.equal(cf.reasonCodes.includes('current-failure'), true);
  assert.equal(cf.reasonCodes.includes('incomplete-history'), true);
  assert.equal(cf.nextStep.includes('不宣称新增回归'), true);
  assert.equal(cf.timeline.map((t) => t.state).join(','), 'failed,missing-test,failed');
  assert.equal(failMissingAn.summary.currentFailureCount, 1);

  // 2) fail → skipped → fail：跳过不是通过也不是连续失败。
  const failSkipped = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-k1', generatedAt: '2026-12-16T04:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10), rec('A-REF-02', 'passed', 5)] }),
      ruleReceipt({ roundId: 'edge-k2', generatedAt: '2026-12-16T05:00:02.000Z', aRecords: [rec('A-REF-01', 'skipped', 0), rec('A-REF-02', 'passed', 5)] }),
      ruleReceipt({ roundId: 'edge-k3', generatedAt: '2026-12-16T06:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10), rec('A-REF-02', 'passed', 5)] })
    ], projectSummary: null, targetCommit: null
  });
  assert.equal(failSkipped.ok, true);
  const failSkippedAn = core.w08AnalyzeArchive(failSkipped.archive, {}).analysis;
  assert.equal(failSkippedAn.summary.counts.persistent_failure, 0);
  assert.equal(failSkippedAn.summary.counts.current_failure, 1);
  assert.equal(failSkippedAn.summary.counts.recovered, 0);
  const ski = failSkippedAn.findings.find((item) => item.category === 'current_failure');
  assert.equal(ski.timeline.map((t) => t.state).join(','), 'failed,skipped,failed');

  // 3) 无结果（线 no-tests）与不兼容（目标版本变化）也不得跨间隙判连续失败。
  const noTestsLine = {
    ...realLine('A', { status: 'passed', exitCode: 0, records: [], startedAt: '2026-12-16T00:00:00.000Z', endedAt: '2026-12-16T00:00:01.000Z' }),
    status: 'no-tests', exitCode: 0, cause: 'no-tests', durationMs: 0,
    gaps: [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  };
  const noTestsR = buildReceipt({
    roundId: 'edge-n2', generatedAt: '2026-12-16T08:00:02.000Z', lines: [
      noTestsLine,
      realLine('R', { records: [rec('R-ART-01', 'passed', 8)], startedAt: '2026-12-16T00:00:00.000Z', endedAt: '2026-12-16T00:00:01.000Z' }),
      realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)], startedAt: '2026-12-16T00:00:00.000Z', endedAt: '2026-12-16T00:00:01.000Z' }),
      realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)], startedAt: '2026-12-16T00:00:00.000Z', endedAt: '2026-12-16T00:00:01.000Z' }),
      ...defaultAux()
    ]
  });
  const failNoResult = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-n1', generatedAt: '2026-12-16T07:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] }),
      noTestsR,
      ruleReceipt({ roundId: 'edge-n3', generatedAt: '2026-12-16T09:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] })
    ], projectSummary: null, targetCommit: null
  });
  assert.equal(failNoResult.ok, true);
  const failNoResultAn = core.w08AnalyzeArchive(failNoResult.archive, {}).analysis;
  assert.equal(failNoResultAn.summary.counts.persistent_failure, 0);
  assert.equal(failNoResultAn.summary.counts.current_failure, 1);
  assert.equal(failNoResultAn.summary.counts.coverage_missing, 1);

  const failIncompatible = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-c1', generatedAt: '2026-12-16T10:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)], aVersion: 'v1' }),
      ruleReceipt({ roundId: 'edge-c2', generatedAt: '2026-12-16T11:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)], aVersion: 'v2' }),
      ruleReceipt({ roundId: 'edge-c3', generatedAt: '2026-12-16T12:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)], aVersion: 'v2' })
    ], projectSummary: null, targetCommit: null
  });
  assert.equal(failIncompatible.ok, true);
  const failIncAn = core.w08AnalyzeArchive(failIncompatible.archive, {}).analysis;
  assert.equal(failIncAn.summary.counts.persistent_failure, 0);
  assert.equal(failIncAn.summary.counts.new_failure, 0);
  assert.equal(failIncAn.summary.counts.review_needed >= 1, true);
  assert.equal(failIncAn.findings.some((item) => item.category === 'current_failure'), false);
  assert.equal(failIncAn.findings.some((item) => item.category === 'review_needed' && item.currentState === 'failed'), true);

  // 4) 单轮失败：不声称新增回归，明确当前失败/待复验；单轮通过不编造稳定结论。
  const singleFailBuilt = core.w08BuildArchive({
    rounds: [ruleReceipt({ roundId: 'edge-s1', generatedAt: '2026-12-16T13:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] })],
    projectSummary: null, targetCommit: null
  });
  assert.equal(singleFailBuilt.ok, true);
  const singleFailAn = core.w08AnalyzeArchive(singleFailBuilt.archive, {}).analysis;
  assert.equal(singleFailAn.scope.comparisonAvailable, false);
  assert.equal(singleFailAn.findings.length, 1);
  const sf = singleFailAn.findings[0];
  assert.equal(sf.category, 'current_failure');
  assert.equal(sf.categoryLabel, '当前失败');
  assert.equal(sf.priority, 'P0');
  assert.equal(sf.currentProblem, true);
  assert.equal(sf.currentState, 'failed');
  assert.equal(sf.reasonCodes.includes('no-prior-observed'), true);
  assert.equal(singleFailAn.summary.counts.new_failure, 0);
  assert.equal(singleFailAn.summary.counts.current_failure, 1);
  const singlePassBuilt = core.w08BuildArchive({
    rounds: [ruleReceipt({ roundId: 'edge-sp1', generatedAt: '2026-12-16T14:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 10)] })],
    projectSummary: null, targetCommit: null
  });
  const singlePassAn = core.w08AnalyzeArchive(singlePassBuilt.archive, {}).analysis;
  assert.equal(singlePassAn.scope.comparisonAvailable, false);
  assert.equal(singlePassAn.findings.length, 0);
  assert.equal(singlePassAn.summary.stableTests, 0);
  assert.equal(singlePassAn.summary.counts.recovered, 0);

  // 5) 无通过基线的失败（全程失败）只判连续失败，不判新增回归。
  const allFailBuilt = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-af1', generatedAt: '2026-12-16T15:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] }),
      ruleReceipt({ roundId: 'edge-af2', generatedAt: '2026-12-16T16:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] })
    ], projectSummary: null, targetCommit: null
  });
  const allFailAn = core.w08AnalyzeArchive(allFailBuilt.archive, {}).analysis;
  assert.equal(allFailAn.summary.counts.new_failure, 0);
  assert.equal(allFailAn.summary.counts.persistent_failure, 1);

  // 6) fail→pass→fail→pass：当前恢复 + 历史复发风险，不冒充当前失败。
  const recoveredBuilt = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-r1', generatedAt: '2026-12-16T17:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] }),
      ruleReceipt({ roundId: 'edge-r2', generatedAt: '2026-12-16T18:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 10)] }),
      ruleReceipt({ roundId: 'edge-r3', generatedAt: '2026-12-16T19:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] }),
      ruleReceipt({ roundId: 'edge-r4', generatedAt: '2026-12-16T20:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 10)] })
    ], projectSummary: null, targetCommit: null
  });
  const recAn = core.w08AnalyzeArchive(recoveredBuilt.archive, {}).analysis;
  assert.equal(recAn.summary.counts.recurrence, 0);
  assert.equal(recAn.summary.counts.recovered, 1);
  assert.equal(recAn.summary.currentFailureCount, 0);
  assert.equal(recAn.summary.currentProblemCount, 0);
  assert.equal(recAn.summary.historicalRiskCount, 1);
  const recFinding = recAn.findings.find((item) => item.testAlias);
  assert.equal(recFinding.category, 'recovered');
  assert.equal(recFinding.currentState, 'passed');
  assert.equal(recFinding.currentProblem, false);
  assert.equal(recFinding.historicalRisk, true);
  assert.equal(recFinding.natureLabel, '历史风险');
  assert.equal(recFinding.reasonCodes.includes('historical-recurrence'), true);
  assert.equal(recFinding.historicalTags.includes('historical-recurrence'), true);
  assert.equal(recFinding.timeline.map((t) => t.state).join(','), 'failed,passed,failed,passed');
  const recReport = core.w08BuildQualityReport(recoveredBuilt.archive, {});
  assert.match(recReport.markdown, /当前恢复/);
  assert.match(recReport.markdown, /历史复发/);
  assert.match(recReport.markdown, /历史风险/);
  assert.equal(recReport.report.verificationChecklist.find((item) => item.testAlias).natureLabel, '历史风险');
  assert.match(recReport.report.verificationChecklist.find((item) => item.testAlias).action, /当前已恢复/);

  // 7) 早期失败恢复后持续变慢：recovered 不得掩盖当前持续变慢。
  const slowAfterRecoverBuilt = core.w08BuildArchive({
    rounds: [
      ruleReceipt({ roundId: 'edge-d1', generatedAt: '2026-12-16T21:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 5)] }),
      ruleReceipt({ roundId: 'edge-d2', generatedAt: '2026-12-16T22:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 10)] }),
      ruleReceipt({ roundId: 'edge-d3', generatedAt: '2026-12-16T23:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 20)] }),
      ruleReceipt({ roundId: 'edge-d4', generatedAt: '2026-12-17T00:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 35)] })
    ], projectSummary: null, targetCommit: null
  });
  assert.equal(slowAfterRecoverBuilt.ok, true);
  const slowAn = core.w08AnalyzeArchive(slowAfterRecoverBuilt.archive, {}).analysis;
  const a01Findings = slowAn.findings.filter((item) => item.testAlias === core.w08TestAliasFor('A', 'A-REF-01'));
  assert.equal(a01Findings.length, 2);
  const recRisk = a01Findings.find((item) => item.category === 'recovered');
  const slowProb = a01Findings.find((item) => item.category === 'persistent_slowdown');
  assert.ok(recRisk && slowProb);
  assert.equal(recRisk.historicalRisk, true);
  assert.equal(recRisk.currentProblem, false);
  assert.equal(recRisk.currentState, 'passed');
  assert.equal(slowProb.currentProblem, true);
  assert.equal(slowProb.historicalRisk, false);
  assert.equal(slowProb.natureLabel, '当前问题');
  assert.equal(slowProb.reasonCodes.includes('post-recovery-slowdown'), true);
  assert.equal(slowProb.priority, 'P1');
  assert.equal(slowAn.summary.counts.recovered, 1);
  assert.equal(slowAn.summary.counts.persistent_slowdown, 1);
  assert.equal(slowAn.summary.currentProblemCount, 1);
  assert.equal(slowAn.summary.historicalRiskCount, 1);
  const slowReport = core.w08BuildQualityReport(slowAfterRecoverBuilt.archive, {});
  assert.match(slowReport.markdown, /当前持续变慢/);
  assert.match(slowReport.markdown, /post-recovery-slowdown/);
  assert.match(slowReport.markdown, /历史风险/);
  assert.match(slowReport.markdown, /问题性质：当前问题 1（其中当前失败 0），历史风险 1/);
  assert.equal(slowReport.report.findings.filter((item) => item.testAlias === core.w08TestAliasFor('A', 'A-REF-01')).some((item) => item.category === 'recovered'), true);
  assert.equal(core.w08FilterFindings(slowAn.findings, { category: 'persistent_slowdown' }).length, 1);
  assert.equal(core.w08FilterFindings(slowAn.findings, { query: '历史风险' }).length, 1);
});

test('W08 本轮采集质量评估：实际失败/超时/中断/无测试/跳过与非阻断缺口/性能抖动', () => {
  const passLines = [
    realLine('A', { records: [rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 5)] }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    ...defaultAux()
  ];
  const passReceipt = buildReceipt({ roundId: 'q-pass-1', generatedAt: '2026-12-16T01:00:02.000Z', lines: passLines });
  const passQuality = core.w08AssessCollectionRound(passReceipt);
  assert.equal(passQuality.ok, true);
  assert.equal(passQuality.quality.passed, true);
  assert.equal(passQuality.quality.status, 'passed');
  assert.equal(passQuality.quality.exitCode, 0);
  assert.equal(passQuality.quality.issues.length, 0);
  assert.equal(passQuality.quality.knownGaps.map((item) => item.line).join(','), 'V,T,D,W');
  assert.equal(passQuality.quality.lineSummaries.length, 4);
  assert.equal(JSON.stringify(passQuality.quality).includes('A-REF-01'), false);
  assert.equal(JSON.stringify(passQuality.quality).includes('A-REFERENCE-CORE'), false);

  const failReceipt = buildReceipt({ roundId: 'q-fail-1', generatedAt: '2026-12-16T02:00:02.000Z', lines: [
    realLine('A', { status: 'failed', exitCode: 1, records: [rec('A-REF-01', 'failed', 10), rec('A-REF-02', 'passed', 5)] }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    ...defaultAux()
  ] });
  const failQuality = core.w08AssessCollectionRound(failReceipt);
  assert.equal(failQuality.ok, true);
  assert.equal(failQuality.quality.passed, false);
  assert.equal(failQuality.quality.status, 'failed');
  assert.equal(failQuality.quality.exitCode, 2);
  assert.equal(failQuality.quality.issues.some((item) => item.code === 'actual-failure' && item.line === 'A'), true);

  const makeIncomplete = (roundId, day, cause, code, gapCode) => buildReceipt({
    roundId, generatedAt: `2026-12-16T${day}:00:02.000Z`, lines: [
      realLine('A', {
        status: 'incomplete', cause, exitCode: null, records: [],
        gaps: [{ code: gapCode, text: cause === 'timeout' ? '运行超时，已终止并清理' : (cause === 'interrupted' ? '运行中断，未完成判定' : '输出不完整或无法解析，未按通过处理') }, { code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
      }),
      realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
      realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
      realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
      ...defaultAux()
    ]
  });
  const timeoutReceipt = makeIncomplete('q-to-1', '03', 'timeout', 'timeout', 'timeout');
  const timeoutQuality = core.w08AssessCollectionRound(timeoutReceipt);
  assert.equal(timeoutQuality.ok, true);
  assert.equal(timeoutQuality.quality.passed, false);
  assert.equal(timeoutQuality.quality.status, 'incomplete');
  assert.equal(timeoutQuality.quality.exitCode, 2);
  assert.equal(timeoutQuality.quality.issues.some((item) => item.code === 'timeout' && item.line === 'A'), true);

  const interruptedReceipt = makeIncomplete('q-in-1', '04', 'interrupted', 'interrupted', 'interrupted');
  const interruptedQuality = core.w08AssessCollectionRound(interruptedReceipt);
  assert.equal(interruptedQuality.ok, true);
  assert.equal(interruptedQuality.quality.passed, false);
  assert.equal(interruptedQuality.quality.status, 'incomplete');
  assert.equal(interruptedQuality.quality.issues.some((item) => item.code === 'interrupted' && item.line === 'A'), true);

  const noTestsReceipt = buildReceipt({ roundId: 'q-nt-1', generatedAt: '2026-12-16T05:00:02.000Z', lines: [
    realLine('A', { status: 'passed', exitCode: 0, records: [] }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    ...defaultAux()
  ].map((line) => line.line === 'A' ? Object.assign({}, line, { status: 'no-tests', cause: 'no-tests', durationMs: 0 }) : line) });
  const noTestsQuality = core.w08AssessCollectionRound(noTestsReceipt);
  assert.equal(noTestsQuality.ok, true);
  assert.equal(noTestsQuality.quality.passed, false);
  assert.equal(noTestsQuality.quality.status, 'no-tests');
  assert.equal(noTestsQuality.quality.exitCode, 2);
  assert.equal(noTestsQuality.quality.issues.some((item) => item.code === 'no-tests' && item.line === 'A'), true);

  const skippedLine = Object.assign(
    realLine('A', { status: 'passed', exitCode: 0, records: [rec('A-REF-01', 'skipped', 0)] }),
    { status: 'skipped', exitCode: 0 }
  );
  const skippedReceipt = buildReceipt({ roundId: 'q-sk-1', generatedAt: '2026-12-16T06:00:02.000Z', lines: [
    skippedLine,
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    ...defaultAux()
  ] });
  const skippedQuality = core.w08AssessCollectionRound(skippedReceipt);
  assert.equal(skippedQuality.ok, true);
  assert.equal(skippedQuality.quality.passed, false);
  assert.equal(skippedQuality.quality.status, 'skipped');
  assert.equal(skippedQuality.quality.exitCode, 2);
  assert.equal(skippedQuality.quality.issues.some((item) => item.code === 'skipped-tests' && item.line === 'A'), true);

  // 纯性能抖动：两轮完整通过中耗时达到变慢阈值，报告有当前变慢发现，但本轮采集质量仍通过不阻断。
  const slow1 = buildReceipt({ roundId: 'q-slow-1', generatedAt: '2026-12-16T07:00:02.000Z', lines: [
    realLine('A', { records: [rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 5)] }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    ...defaultAux()
  ] });
  const slow2 = buildReceipt({ roundId: 'q-slow-2', generatedAt: '2026-12-16T08:00:02.000Z', lines: [
    realLine('A', { records: [rec('A-REF-01', 'passed', 30), rec('A-REF-02', 'passed', 5)] }),
    realLine('R', { records: [rec('R-ART-01', 'passed', 8)] }),
    realLine('H', { records: [rec('H-ASSET-01', 'passed', 5)] }),
    realLine('iOS', { records: [rec('IOS-HOST-01', 'passed', 6)] }),
    ...defaultAux()
  ] });
  const slowQuality = core.w08AssessCollectionRound(slow2);
  assert.equal(slowQuality.ok, true);
  assert.equal(slowQuality.quality.passed, true);
  assert.equal(slowQuality.quality.exitCode, 0);
  const slowArchive = core.w08BuildArchive({ rounds: [slow1, slow2], projectSummary: null, targetCommit: null });
  assert.equal(slowArchive.ok, true);
  assert.equal(core.w08AnalyzeArchive(slowArchive.archive, {}).analysis.summary.counts.new_slowdown, 1);
});

test('W08 回执精确重关联：核对轮次键/来源哈希/重建摘要、原子拒绝冲突与批内重复、不增轮不覆盖历史', () => {
  const r1 = ruleReceipt({ roundId: 'reat-1', generatedAt: '2026-12-16T10:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 10)] });
  const r2 = ruleReceipt({ roundId: 'reat-2', generatedAt: '2026-12-16T11:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 10)] });
  const r3 = ruleReceipt({ roundId: 'reat-3', generatedAt: '2026-12-16T12:00:02.000Z', aRecords: [rec('A-REF-01', 'passed', 10)] });
  const built = core.w08BuildArchive({ rounds: [r1, r2], projectSummary: null, targetCommit: 'a'.repeat(40) });
  assert.equal(built.ok, true);
  const archive = built.archive;
  const fingerprintBefore = core.w08ArchiveFingerprint(archive);
  const serializedBefore = core.w08SerializeArchive(archive);
  const parsed1 = core.parseW07ReceiptText(JSON.stringify(r1)).receipt;
  const parsed2 = core.parseW07ReceiptText(JSON.stringify(r2)).receipt;
  const reattached = core.w08ReattachReceipts(archive, [parsed1, parsed2], { attachedKeys: [] });
  assert.equal(reattached.ok, true, JSON.stringify(reattached.errors || []));
  assert.equal(reattached.archive.rounds.length, 2);
  assert.equal(reattached.reattachedKeys.length, 2);
  assert.equal(reattached.addedKeys.length, 0);
  assert.equal(reattached.actions.every((item) => item.kind === 'reattach'), true);
  assert.equal(core.w08ArchiveFingerprint(reattached.archive), fingerprintBefore);
  assert.equal(core.w08SerializeArchive(reattached.archive), serializedBefore);

  // 已关联同轮次再次放入（即使作为批次部分）原子拒绝。
  const attachedKeys = archive.rounds.map((round) => round.roundKey);
  const duplicate = core.w08ReattachReceipts(archive, [parsed1], { attachedKeys });
  assert.equal(duplicate.ok, false);
  assert.match(duplicate.errors[0].message, /重复轮次|已关联/);

  // 批内重复原子拒绝。
  const batchDup = core.w08ReattachReceipts(archive, [parsed1, parsed1], { attachedKeys: [] });
  assert.equal(batchDup.ok, false);
  assert.match(batchDup.errors[0].message, /重复轮次/);

  // 同轮次键但内容变化 -> 来源哈希冲突；与有效新回执混合时整批原子拒绝，不增加轮数。
  const conflictSameKey = ruleReceipt({ roundId: 'reat-2', generatedAt: '2026-12-16T11:00:02.000Z', aRecords: [rec('A-REF-01', 'failed', 99)] });
  const conflict = core.w08ReattachReceipts(archive, [r3, conflictSameKey], { attachedKeys: [] });
  assert.equal(conflict.ok, false);
  assert.match(conflict.errors[0].message, /来源哈希冲突/);
  assert.equal(conflict.archive, undefined);
  const archiveAfterConflict = core.w08ValidateArchive(archive).archive;
  assert.equal(archiveAfterConflict.rounds.length, 2);
  assert.equal(core.w08SerializeArchive(archiveAfterConflict), serializedBefore);

  // 同轮次键/来源哈希相同但已存档案摘要被改动 -> 重建摘要不一致原子拒绝。
  const tamperedObj = JSON.parse(serializedBefore);
  tamperedObj.rounds[0].lines.find((line) => line.line === 'A').resource.summary.cpuAvgPct = 99;
  const tampered = core.w08ValidateArchive(tamperedObj);
  assert.equal(tampered.ok, true);
  const mismatch = core.w08ReattachReceipts(tampered.archive, [parsed1], { attachedKeys: [] });
  assert.equal(mismatch.ok, false);
  assert.match(mismatch.errors[0].message, /重建摘要/);

  // 有效重关联 + 新轮次追加：只增加新轮次，重关联轮不重复；保留目标提交。
  const mixed = core.w08ReattachReceipts(archive, [parsed1, r3], { attachedKeys: [] });
  assert.equal(mixed.ok, true);
  assert.equal(mixed.archive.rounds.length, 3);
  assert.equal(mixed.reattachedKeys.length, 1);
  assert.equal(mixed.addedKeys.length, 1);
  assert.equal(mixed.archive.targetCommit, 'a'.repeat(40));
  assert.equal(mixed.actions.find((item) => item.roundKey === archive.rounds[0].roundKey).kind, 'reattach');
});
