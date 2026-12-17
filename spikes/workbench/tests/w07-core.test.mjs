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
const ISO = '2026-12-16T00:00:00.000Z';
const ISO_END = '2026-12-16T00:00:01.000Z';
const BUILTIN = {
  A: { targetId: 'A-REFERENCE-CORE', profile: 'a-reference-core', targetKind: 'existing-suite' },
  R: { targetId: 'R-ART-PREVIEW-CORE', profile: 'r-art-preview-core', targetKind: 'existing-suite' },
  H: { targetId: 'H-QIGUANG-ASSET', profile: 'h-qiguang-asset-check', targetKind: 'w-side-asset-check' },
  iOS: { targetId: 'IOS-RENDER-HOST-LOGIC', profile: 'ios-render-host', targetKind: 'existing-suite' }
};

function rec(id, status = 'passed', durationMs = 5) {
  return { id, status, durationMs };
}

function realResource(at) {
  return {
    available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
    rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
    summary: { cpuAvgPct: 10, memoryPeakMB: 80, cpuTimeMs: 20 },
    samples: [{ at, cpuPct: 10, memoryMB: 80 }], reason: null
  };
}

function unavailableResource(reason = '目标未运行，未采集资源') {
  return {
    available: false, scope: null, method: null, rssUnit: null, cpuBasis: null, logicalCpus: null,
    summary: null, samples: [], reason
  };
}

function realLine(line, opts = {}) {
  const built = BUILTIN[line] || {};
  const targetId = opts.targetId || built.targetId;
  const profile = opts.profile === undefined ? built.profile : opts.profile;
  const targetKind = opts.targetKind || built.targetKind || 'existing-suite';
  const startedAt = opts.startedAt || ISO;
  const endedAt = opts.endedAt || ISO_END;
  const status = opts.status || 'passed';
  const records = opts.records || [rec(targetId + '-T1', 'passed', opts.testDuration === undefined ? 10 : opts.testDuration)];
  const resource = opts.resource || realResource(opts.sampleAt || endedAt);
  return {
    line, sourceType: 'redacted-local', targetId,
    targetLabel: opts.targetLabel || ((line === 'W' ? 'W 目标' : line + ' 目标套件')),
    targetKind, status, cause: opts.cause || 'none', profile,
    startedAt, endedAt, durationMs: opts.durationMs === undefined ? 100 : opts.durationMs,
    exitCode: opts.exitCode === undefined ? (status === 'failed' ? 1 : (status === 'incomplete' ? null : 0)) : opts.exitCode,
    version: {
      adapterVersion: opts.adapterVersion || '1.0',
      targetVersion: opts.targetVersion || 'target-v1',
      targetHash: opts.targetHash === undefined ? HEX_A : opts.targetHash
    },
    testRecords: records, resource,
    gaps: opts.gaps || [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  };
}

function unavailableLine(line, targetId, opts = {}) {
  const cause = opts.cause || 'not-integrated';
  const label = opts.label || (line === 'W' ? 'W 工作台适配层（非被验收工程线）' : line + ' 未接入实际生产者');
  return {
    line, sourceType: 'unavailable', targetId, targetLabel: label,
    targetKind: 'unavailable', status: 'not-run', cause, profile: null,
    startedAt: ISO, endedAt: ISO, durationMs: 0, exitCode: null,
    version: { adapterVersion: '1.0', targetVersion: 'unavailable', targetHash: null },
    testRecords: [], resource: unavailableResource(), gaps: [
      { code: cause, text: cause === 'not-integrated' ? '无实际生产者接入；仅提供显式协议与合成示例' : '目标文件或命令缺失，未执行' },
      { code: 'resource-unavailable', text: '未采集目标资源（目标未运行）' }
    ]
  };
}

function defaultUnavailable(generatedAt = ISO) {
  const make = (line, targetId, opts) => {
    const item = unavailableLine(line, targetId, opts);
    item.startedAt = generatedAt;
    item.endedAt = generatedAt;
    return item;
  };
  return [
    make('V', 'V-NO-PRODUCER'),
    make('T', 'T-NO-PRODUCER'),
    make('D', 'D-NO-PRODUCER'),
    make('W', 'W-WORKBENCH-OBS', { label: 'W 工作台适配层（非被验收工程线）' })
  ];
}

function buildRealReceipt(opts = {}) {
  const lines = opts.includeReal === false ? [] : [
    realLine('A', opts.a || {}),
    realLine('R', opts.r || {}),
    realLine('H', opts.h || {}),
    realLine('iOS', opts.ios || {})
  ];
  if (opts.includeReal === false) {
    lines.push(
      unavailableLine('A', 'A-REFERENCE-CORE', { cause: 'target-missing' }),
      unavailableLine('R', 'R-ART-PREVIEW-CORE', { cause: 'target-missing' }),
      unavailableLine('H', 'H-QIGUANG-ASSET', { cause: 'target-missing' }),
      unavailableLine('iOS', 'IOS-RENDER-HOST-LOGIC', { cause: 'target-missing' })
    );
  }
  if (opts.extraLines) lines.push(...opts.extraLines);
  if (opts.includeUnavailable !== false) {
    const presentLines = new Set(lines.map((line) => core.normalizeLine(line.line)));
    defaultUnavailable(opts.generatedAt || '2026-12-16T00:00:02.000Z').forEach((line) => {
      if (!presentLines.has(core.normalizeLine(line.line))) lines.push(line);
    });
  }
  const built = core.w07BuildReceipt({
    kind: 'unified-real',
    roundId: opts.roundId || 'w07-test-round-1',
    title: opts.title || 'W07 测试回执',
    generatedAt: opts.generatedAt || '2026-12-16T00:00:02.000Z',
    lines
  });
  if (!built.ok) throw new Error('fixture invalid: ' + JSON.stringify(built.errors));
  return built.receipt;
}

function parseReceipt(receipt) {
  const result = core.parseW07ReceiptText(JSON.stringify(receipt));
  assert.equal(result.ok, true, JSON.stringify(result.errors || []));
  return result.receipt;
}

test('W07 协议校验：版本化闭合、来源/归属区分、别名、注入/冲突/混源拒绝与旧 v1.0 兼容', () => {
  const synthetic = core.buildW07SyntheticReceipt();
  assert.ok(synthetic);
  assert.deepEqual(Array.from(synthetic.meta.w07.lines, (l) => l.line), ['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W']);
  assert.equal(synthetic.meta.w07.kind, 'synthetic-protocol');
  assert.equal(synthetic.meta.source, 'synthetic');
  assert.equal(synthetic.meta.w07.lines.every((l) => l.sourceType === 'synthetic' && l.targetKind === 'protocol-synthetic'), true);
  const parsedSyn = parseReceipt(synthetic);
  const synObs = core.w07ObservabilitySummary(parsedSyn);
  assert.equal(synObs.summary.coverageStatus, 'synthetic-only');
  assert.equal(synObs.summary.builtinObserved, 0);
  assert.equal(synObs.summary.syntheticObserved, 8);
  assert.equal(synObs.coverage.every((item) => item.attribution === 'synthetic-protocol'), true);
  assert.ok(synObs.anomalies.some((a) => a.code === 'synthetic-protocol'));
  const synLineV = core.adaptW07ToDataset(parsedSyn, { line: 'V' });
  assert.ok(synLineV);
  assert.equal(synLineV.resources.samples.length, 1);
  assert.equal(synLineV.meta.w07.lines.length, 1);

  for (const alias of ['E', 'M', 'P', 'B']) {
    const builtAlias = core.w07BuildReceipt({
      kind: 'synthetic-protocol', roundId: 'w07-alias-' + alias.toLowerCase(),
      title: 'W07 别名协议测试', generatedAt: '2026-12-16T00:00:02.000Z',
      lines: [{
        line: alias, sourceType: 'synthetic', targetId: 'A-ALIAS-' + alias,
        targetLabel: alias + ' 线合成别名示例', targetKind: 'protocol-synthetic',
        status: 'passed', cause: 'none', profile: null,
        startedAt: ISO, endedAt: ISO_END, durationMs: 5, exitCode: 0,
        version: { adapterVersion: '1.0', targetVersion: 'synthetic-v1', targetHash: null },
        testRecords: [rec('A-ALIAS-' + alias + '-01')],
        resource: {
          available: true, scope: 'synthetic', method: 'synthetic', rssUnit: 'MB',
          cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
          summary: { cpuAvgPct: 1, memoryPeakMB: 1, cpuTimeMs: 1 },
          samples: [{ at: ISO_END, cpuPct: 1, memoryMB: 1 }], reason: null
        },
        gaps: [{ code: 'synthetic-protocol', text: '合成协议示例，非真实测试结果' }]
      }]
    });
    assert.equal(builtAlias.ok, true, JSON.stringify(builtAlias.errors || []));
    const parsedAlias = parseReceipt(builtAlias.receipt);
    assert.equal(parsedAlias.meta.w07.lines[0].line, 'A');
    assert.equal(parsedAlias.meta.w07.lines[0].sourceLine, alias);
  }

  const base = JSON.parse(JSON.stringify(synthetic));
  const badCounts = JSON.parse(JSON.stringify(base));
  badCounts.meta.w07.lines[0].tests.total += 1;
  assert.equal(core.parseW07ReceiptText(JSON.stringify(badCounts)).ok, false);

  const dupTarget = JSON.parse(JSON.stringify(base));
  dupTarget.meta.w07.lines[1].targetId = dupTarget.meta.w07.lines[0].targetId;
  assert.equal(core.parseW07ReceiptText(JSON.stringify(dupTarget)).ok, false);

  const mixedMeta = JSON.parse(JSON.stringify(base));
  mixedMeta.meta.collection = { line: 'W' };
  assert.equal(core.parseW07ReceiptText(JSON.stringify(mixedMeta)).ok, false);

  const injected = JSON.parse(JSON.stringify(base));
  injected.meta.w07.lines[0].targetLabel = '<img src=x> SENTINEL/LABEL';
  const injectedResult = core.parseW07ReceiptText(JSON.stringify(injected));
  assert.equal(injectedResult.ok, false);
  assert.equal(JSON.stringify(injectedResult.errors).includes('SENTINEL'), false);

  const badResource = JSON.parse(JSON.stringify(base));
  badResource.meta.w07.lines[0].resource = {
    ...badResource.meta.w07.lines[0].resource, available: false, scope: null, method: null,
    rssUnit: null, cpuBasis: null, logicalCpus: null, summary: null,
    samples: [{ at: ISO, cpuPct: 0, memoryMB: 0 }], reason: '未采集'
  };
  assert.equal(core.parseW07ReceiptText(JSON.stringify(badResource)).ok, false);

  const badTitle = JSON.parse(JSON.stringify(base));
  badTitle.meta.title = '../../secret/path';
  assert.equal(core.parseW07ReceiptText(JSON.stringify(badTitle)).ok, false);

  // 合成与实测不得混入同一回执/同一 source/kind。
  const mixedReal = core.w07BuildReceipt({
    kind: 'unified-real', roundId: 'w07-mixed-real', title: 'W07 混源拒绝',
    generatedAt: '2026-12-16T00:00:02.000Z',
    lines: [realLine('A'), JSON.parse(JSON.stringify(synthetic.meta.w07.lines.find((l) => l.line === 'V')))]
  });
  assert.equal(mixedReal.ok, false);
  const mixedSynthetic = core.w07BuildReceipt({
    kind: 'synthetic-protocol', roundId: 'w07-mixed-syn', title: 'W07 混源拒绝',
    generatedAt: '2026-12-16T00:00:02.000Z',
    lines: [realLine('A')]
  });
  assert.equal(mixedSynthetic.ok, false);
  const sourceMismatch = core.w07BuildReceipt({
    kind: 'unified-real', source: 'synthetic', roundId: 'w07-source-mismatch',
    title: 'W07 来源冲突', generatedAt: '2026-12-16T00:00:02.000Z', lines: [realLine('A')]
  });
  assert.equal(sourceMismatch.ok, false);

  // 退出码/状态/计数冲突拒绝。
  const passedExitOne = realLine('A', { status: 'passed', exitCode: 1 });
  const passedBad = core.w07BuildReceipt({
    kind: 'unified-real', roundId: 'w07-exit-conflict', title: 'W07 退出码冲突',
    generatedAt: '2026-12-16T00:00:02.000Z', lines: [passedExitOne]
  });
  assert.equal(passedBad.ok, false);
  const timeoutExitZero = realLine('H', {
    status: 'incomplete', cause: 'timeout', exitCode: 0, resource: unavailableResource('运行中断'),
    gaps: [{ code: 'timeout', text: '运行超时' }]
  });
  const timeoutBad = core.w07BuildReceipt({
    kind: 'unified-real', roundId: 'w07-timeout-conflict', title: 'W07 超时冲突',
    generatedAt: '2026-12-16T00:00:02.000Z', lines: [timeoutExitZero]
  });
  assert.equal(timeoutBad.ok, false);

  const collision = core.w07BuildReceipt({
    kind: 'synthetic-protocol', roundId: 'w07-collision-test', title: 'W07 冲突测试',
    generatedAt: '2026-12-16T00:00:02.000Z',
    lines: [{
      line: 'R', sourceType: 'synthetic', targetId: 'A-CROSS-LINE', targetLabel: 'R 冲突示例',
      targetKind: 'protocol-synthetic', status: 'passed', cause: 'none', profile: null,
      startedAt: ISO, endedAt: ISO_END, durationMs: 1, exitCode: 0,
      version: { adapterVersion: '1.0', targetVersion: 'synthetic-v1', targetHash: null },
      testRecords: [rec('R-CONFLICT-01')], resource: unavailableResource('未采集'),
      gaps: [{ code: 'synthetic-protocol', text: '合成协议示例，非真实测试结果' }]
    }]
  });
  assert.equal(collision.ok, false);

  const oldSample = fs.readFileSync(path.join(ROOT, 'data', 'sample.json'), 'utf8');
  assert.equal(core.parseDatasetText(oldSample).ok, true);
  assert.equal(core.normalizeLine('E'), 'A');
  assert.equal(core.normalizeLine('V'), 'V');
  assert.equal(core.normalizeLine('W'), 'W');
});

test('W07 归属/缺口/状态与适配：外部协议不计内置、未接入缺口不进 W06 失败、W01/W06 仅已观测且来源保留', () => {
  const mixedLines = [
    realLine('A', { status: 'failed', exitCode: 1, records: [rec('A-CASE-01', 'failed', 5), rec('A-CASE-02', 'passed', 5)] }),
    realLine('R', { status: 'skipped', exitCode: 0, records: [rec('R-CASE-01', 'skipped', 0)] }),
    realLine('H', {
      status: 'incomplete', cause: 'timeout', exitCode: null, records: [rec('H-CASE-01', 'passed', 5)],
      resource: unavailableResource('运行中断，资源不可用'), gaps: [{ code: 'timeout', text: '运行超时，已终止并清理' }]
    }),
    realLine('iOS', { status: 'no-tests', cause: 'no-tests', exitCode: 0, records: [] }),
    ...defaultUnavailable('2026-12-16T00:00:02.000Z')
  ];
  const built = core.w07BuildReceipt({
    kind: 'unified-real', roundId: 'w07-status-mix', title: 'W07 状态混合测试',
    generatedAt: '2026-12-16T00:00:02.000Z', lines: mixedLines
  });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  const parsed = parseReceipt(built.receipt);
  const obs = core.w07ObservabilitySummary(parsed);
  assert.equal(obs.summary.failedLines, 1);
  assert.equal(obs.summary.skippedLines, 1);
  assert.equal(obs.summary.incompleteLines, 1);
  assert.equal(obs.summary.noTestsLines, 1);
  assert.equal(obs.summary.builtinObserved, 4);
  assert.equal(obs.summary.primaryPassed, 0);
  assert.equal(obs.summary.coverageStatus, 'issues');
  assert.equal(obs.anomalies[0].severity, 'error');
  assert.equal(obs.anomalies[0].code, 'line-failed');
  assert.equal(obs.anomalies[0].text.includes('A-COMMITTED'), false);
  assert.ok(obs.anomalies.some((a) => a.code === 'line-incomplete'));
  assert.ok(obs.anomalies.some((a) => a.code === 'no-tests'));
  assert.ok(obs.anomalies.some((a) => a.code === 'all-skipped'));
  assert.ok(obs.anomalies.some((a) => a.line === 'V' && a.code === 'not-integrated'));

  // 外部 V/T/D 脱敏协议：可展示但绝不计入内置采集；外部 A 不抬高内置主覆盖通过。
  const externalV = realLine('V', {
    targetId: 'V-EXTERNAL-01', profile: 'v-external', targetKind: 'existing-suite',
    durationMs: 12, records: [rec('V-EXT-01', 'passed', 2)]
  });
  const withExternal = buildRealReceipt({ roundId: 'w07-external-v', extraLines: [externalV] });
  const extObs = core.w07ObservabilitySummary(parseReceipt(withExternal));
  assert.equal(extObs.summary.builtinObserved, 4);
  assert.equal(extObs.summary.externalProtocolObserved, 1);
  assert.equal(extObs.summary.realObserved, 5);
  assert.equal(extObs.summary.primaryPassed, 4);
  assert.equal(extObs.coverage.find((l) => l.line === 'V').attribution, 'external-protocol');
  assert.match(extObs.coverage.find((l) => l.line === 'V').sourceLabel, /外部脱敏协议/);
  assert.ok(extObs.anomalies.some((a) => a.code === 'external-protocol' && a.line === 'V'));
  const externalA = buildRealReceipt({
    roundId: 'w07-external-a',
    a: { targetId: 'A-EXTERNAL-01', profile: 'a-external', durationMs: 10, records: [rec('A-EXT-01', 'passed', 2)] }
  });
  const extAObs = core.w07ObservabilitySummary(parseReceipt(externalA));
  assert.equal(extAObs.summary.builtinObserved, 3);
  assert.equal(extAObs.summary.externalProtocolObserved, 1);
  assert.equal(extAObs.summary.primaryPassed, 3);
  assert.equal(extAObs.summary.coverageStatus, 'incomplete');
  assert.ok(extAObs.anomalies.some((a) => a.code === 'external-protocol' && a.line === 'A'));

  // 全目标缺席：全部未运行占位，不伪造通过/失败，不吞异常。
  const allMissing = buildRealReceipt({ includeReal: false, roundId: 'w07-all-missing', generatedAt: '2026-12-16T00:00:02.000Z' });
  const missParsed = parseReceipt(allMissing);
  const missObs = core.w07ObservabilitySummary(missParsed);
  assert.equal(missObs.summary.builtinObserved, 0);
  assert.equal(missObs.summary.primaryObserved, 0);
  assert.equal(missObs.summary.primaryPassed, 0);
  assert.equal(missObs.summary.notRunLines, 8);
  assert.equal(missObs.summary.coverageStatus, 'incomplete');
  assert.ok(missObs.anomalies.some((a) => a.line === 'A' && a.code === 'target-missing' && a.severity === 'warning'));
  const allMissingReport = core.buildW07ComparisonReport(missParsed, missParsed, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.equal(allMissingReport.compatibility.primaryComparable, false);
  assert.equal(allMissingReport.testAlignment.counts.total, 0);
  assert.ok(allMissingReport.conclusions.some((c) => c.title.includes('主覆盖缺口') || c.title.includes('未运行')));

  // 适配：完整含缺口用于 W03/W07 校验；已观测视图排除缺口任务，保留真实来源，W06 明确范围且不把缺口当失败。
  const real = parseReceipt(buildRealReceipt({ roundId: 'w07-adapt-base' }));
  const full = core.adaptW07ToDataset(real, { line: null });
  assert.ok(full);
  assert.equal(full.tasks.length, 8);
  assert.equal(full.resources.samples.length, 0);
  assert.equal(full.meta.w07.lines.length, 8);
  const onlyA = core.adaptW07ToDataset(real, { line: 'A' });
  assert.ok(onlyA);
  assert.equal(onlyA.tasks.length, 1);
  assert.equal(onlyA.resources.samples.length, 1);
  assert.equal(onlyA.meta.w07.lines.length, 1);
  assert.equal(core.adaptW07ToDataset(real, { line: 'NOPE' }), null);
  assert.equal(core.adaptW07ToDataset(real, { line: 'V' }).tasks[0].status, 'blocked');
  const observed = core.adaptW07ToObservedDataset(real, { line: null });
  assert.ok(observed);
  assert.equal(observed.tasks.length, 4);
  assert.equal(observed.tasks.every((t) => ['A', 'R', 'H', 'iOS'].includes(t.line)), true);
  assert.equal(observed.meta.source, 'redacted-local');
  assert.equal(observed.meta.w07.lines.length, 4);
  assert.match(observed.meta.note, /V、T、D 未接入/);
  assert.equal(core.adaptW07ToObservedDataset(real, { line: 'V' }), null);
  assert.equal(observed.tasks.some((t) => /A-E-/.test(t.id)), false);
  const w06Observed = core.buildW06SingleReport(observed, { filters: { category: 'all', line: 'all', taskId: null }, selectedEventAlias: null });
  assert.ok(w06Observed);
  const w06ObservedMd = core.renderW06Markdown(w06Observed);
  assert.match(w06ObservedMd, /W07 统一可观测性数据/);
  assert.match(w06ObservedMd, /V、T、D 未接入实际生产者与 W 观测层缺口不是真实失败/);
  assert.equal(w06ObservedMd.includes('A-E-01'), false);
  assert.equal(w06Observed.dataLimits.some((item) => item.code === 'w07-scope'), true);
  const w06Full = core.buildW06DebugModel(full);
  assert.equal(w06Full.events.some((event) => event.category === 'failure'), false);
  assert.equal(w06Full.events.some((event) => event.line === 'V' || event.line === 'T' || event.line === 'D' || event.line === 'W'), false);
  assert.equal(w06Full.dataLimits.some((item) => item.code === 'w07-scope'), true);
  const w06FullReport = core.buildW06SingleReport(full, { filters: { category: 'all', line: 'all', taskId: null }, selectedEventAlias: null });
  assert.equal(w06FullReport.conclusions.some((c) => c.severity === 'error'), false);
  assert.equal(w06FullReport.conclusions.some((c) => /未接入|阻塞|失败/.test(c.title)), false);
  const synthetic = core.buildW07SyntheticReceipt();
  const observedSyn = core.adaptW07ToObservedDataset(synthetic, { line: null });
  assert.ok(observedSyn);
  assert.equal(observedSyn.meta.source, 'synthetic');
  assert.equal(observedSyn.tasks.length, 8);
  assert.equal(observedSyn.meta.w07.lines.every((line) => line.sourceType === 'synthetic'), true);
  const w06Syn = core.buildW06SingleReport(observedSyn, { filters: { category: 'all', line: 'all', taskId: null }, selectedEventAlias: null });
  assert.equal(w06Syn.scope.sourceType === 'synthetic' || w06Syn.sourceType === 'synthetic', true);
  assert.equal(w06Syn.dataLimits.some((item) => item.code === 'w07-scope'), true);
});

test('W07 14 项全失败/12 失败上限、精确耗时与未运行展示、W06/W03 保护与对比报告隐私', () => {
  const iosFailedRecords = Array.from({ length: 14 }, (_, index) => rec('IOS-HOST-' + String(index + 1).padStart(2, '0'), 'failed', 0.354 + index));
  const capReceipt = buildRealReceipt({
    roundId: 'w07-failure-cap', title: 'SENTINEL_TITLE_CAP',
    ios: {
      status: 'failed', exitCode: 1, durationMs: 0.354, records: iosFailedRecords,
      targetLabel: 'SENTINEL_LABEL_CAP'
    }
  });
  const capParsed = parseReceipt(capReceipt);
  const iosLine = capParsed.meta.w07.lines.find((line) => line.line === 'iOS');
  const iosTask = capParsed.tasks.find((task) => task.id === 'IOS-RENDER-HOST-LOGIC');
  assert.equal(iosLine.status, 'failed');
  assert.equal(iosLine.tests.total, 14);
  assert.equal(iosLine.tests.failed, 14);
  assert.equal(iosLine.gaps.some((gap) => gap.code === 'failure-records-truncated'), true);
  assert.equal(iosTask.tests.length, 14);
  assert.equal(iosTask.tests.filter((t) => t.status === 'failed').length, 14);
  assert.equal(iosTask.failures.length, 12);
  assert.equal(new Set(iosTask.failures.map((f) => f.testId)).size, 12);
  assert.equal(iosTask.failures.every((f) => iosTask.tests.some((t) => t.id === f.testId && t.status === 'failed')), true);
  const capObs = core.w07ObservabilitySummary(capParsed);
  assert.equal(capObs.summary.failedLines, 1);
  assert.equal(capObs.summary.testsFailed, 14);
  assert.ok(capObs.anomalies.some((a) => a.code === 'failure-records-truncated'));
  assert.match(iosTask.tests[0].summary, /0\.354 ms/);
  assert.equal(core.w07FormatDurationMs(0.354), '0.354 ms');
  const observedCap = core.adaptW07ToObservedDataset(capParsed, { line: 'iOS' });
  assert.ok(observedCap);
  assert.equal(observedCap.tasks[0].failures.length, 12);
  const w06Cap = core.buildW06SingleReport(observedCap, { filters: { category: 'all', line: 'all', taskId: null }, selectedEventAlias: null });
  assert.equal(w06Cap.dataLimits.some((item) => item.code === 'w07-failure-truncated'), true);
  assert.equal(core.buildW06DebugModel(observedCap).events.filter((e) => e.category === 'failure').length, 12);

  // 非 W07 数据仍严格拒绝缺失 failure 的 failed 测试。
  const plainMissingFailure = JSON.parse(JSON.stringify(observedCap));
  delete plainMissingFailure.meta.w07;
  assert.equal(core.validateDataset(plainMissingFailure).ok, false);

  // 对比报告逐项白名单：目标 ID/profile/adapterVersion/资源原因/缺口自由文本/标题/测试 ID 哨兵均不进入 JSON/Markdown。
  const sentinelBase = buildRealReceipt({
    roundId: 'w07-sentinel-round-9',
    title: 'SENTINEL_TITLE_9',
    a: {
      targetId: 'A-SENTINEL-ACCOUNT-9', profile: 'sentinel-profile-9',
      targetLabel: 'SENTINEL_LABEL_9', adapterVersion: 'sentinel-ver-9',
      durationMs: 0.354, testDuration: 0.354,
      records: [rec('SENTINEL_TEST_9', 'passed', 0.354)],
      resource: unavailableResource('SENTINEL_REASON_9'),
      gaps: [{ code: 'sentinel-gap-9', text: 'SENTINEL_GAP_TEXT_9' }, { code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
    }
  });
  const sentinelCand = buildRealReceipt({
    roundId: 'w07-sentinel-round-10',
    generatedAt: '2026-12-16T01:00:02.000Z',
    title: 'SENTINEL_TITLE_10',
    a: {
      targetId: 'A-SENTINEL-ACCOUNT-9', profile: 'sentinel-profile-9',
      targetLabel: 'SENTINEL_LABEL_10', adapterVersion: 'sentinel-ver-9',
      durationMs: 0.354, testDuration: 0.354,
      startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z',
      records: [rec('SENTINEL_TEST_9', 'passed', 0.354)],
      resource: unavailableResource('SENTINEL_REASON_10'),
      gaps: [{ code: 'sentinel-gap-10', text: 'SENTINEL_GAP_TEXT_10' }, { code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
    }
  });
  const sentinelReport = core.buildW07ComparisonReport(sentinelBase, sentinelCand, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  const sentinelJson = core.serializeW07ComparisonJson(sentinelReport);
  const sentinelMd = core.renderW07ComparisonMarkdown(sentinelReport);
  assert.equal(sentinelJson.includes('SENTINEL'), false);
  assert.equal(sentinelMd.includes('SENTINEL'), false);
  assert.equal(sentinelReport.reportType, core.W07_COMPARISON_FORMAT);
  assert.equal(sentinelReport.scope.source, undefined);
  assert.equal(sentinelReport.baseline.lines.find((l) => l.line === 'A').targetId, undefined);
  assert.equal(sentinelReport.baseline.lines.find((l) => l.line === 'A').profile, undefined);
  assert.match(sentinelReport.baseline.lines.find((l) => l.line === 'A').profileAlias, /已记录配置/);
  assert.equal(sentinelReport.baseline.lines.find((l) => l.line === 'A').adapterVersionAlias, '非固定适配器');
  assert.equal(sentinelReport.baseline.lines.find((l) => l.line === 'A').resourceReasonAlias, '资源不可用或未采集');
  assert.equal(sentinelReport.gaps.some((g) => g.code === 'sentinel-gap-9'), false);
  assert.match(sentinelMd, /0\.354 ms/);

  // 未运行线在 Markdown/结构化报告中显示未运行（durationMs=null），不显示 0 ms。
  const base = parseReceipt(buildRealReceipt({ roundId: 'w07-cmp-base', a: { durationMs: 100, records: [rec('A-CASE-01', 'passed', 10)] } }));
  const cand = parseReceipt(buildRealReceipt({
    roundId: 'w07-cmp-cand', generatedAt: '2026-12-16T01:00:02.000Z',
    a: {
      durationMs: 300, startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z',
      records: [rec('A-CASE-01', 'passed', 70)]
    },
    r: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' },
    h: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' },
    ios: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' }
  }));
  const report = core.buildW07ComparisonReport(base, cand, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.equal(report.deterministic, true);
  assert.equal(report.compatibility.primaryComparable, true);
  assert.equal(report.compatibility.w03Safe, true);
  const aTrend = report.lineTrends.find((t) => t.line === 'A');
  assert.equal(aTrend.comparable, true);
  assert.equal(aTrend.durationDeltaMs, 200);
  assert.equal(aTrend.baseline.targetId, undefined);
  assert.match(aTrend.baseline.targetAlias, /目标-/);
  const vTrend = report.lineTrends.find((t) => t.line === 'V');
  assert.equal(vTrend.comparable, false);
  assert.equal(vTrend.baseline.durationMs, null);
  assert.equal(vTrend.candidate.durationMs, null);
  assert.ok(vTrend.reasons.some((r) => r.code === 'not-integrated'));
  assert.equal(report.testAlignment.counts.slower, 1);
  assert.equal(report.testAlignment.rows.every((row) => row.taskId === undefined && row.testId === undefined && /^对比项-/.test(row.itemAlias)), true);
  assert.ok(report.conclusions.some((c) => c.title.includes('V/T/D 未接入实际生产者')));
  assert.ok(report.conclusions.some((c) => c.title.includes('测试对齐发现')));
  assert.ok(report.conclusions.some((c) => c.title.includes('内置主覆盖目标检查通过')));
  const md = core.renderW07ComparisonMarkdown(report);
  assert.match(md, /\| V \|.*未运行 \/ 未运行/);
  assert.equal(/\| V \|.*0 ms/.test(md), false);
  assert.equal(md.includes('模型版本'), false);
  assert.match(md, /目标版本变化/);
  assert.equal(md, core.renderW07ComparisonMarkdown(core.buildW07ComparisonReport(base, cand, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' })));
  assert.equal(core.getW07ComparisonFileNames().markdown, 'w07-comparison.redacted.md');

  // 目标版本变化：标记不可比、展示趋势但不判回归；来源归属变化（内置/外部）同样不可比。
  const versionChanged = parseReceipt(buildRealReceipt({
    roundId: 'w07-cmp-ver', generatedAt: '2026-12-16T01:00:02.000Z',
    a: {
      targetHash: HEX_B, durationMs: 1, startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z',
      records: [rec('A-CASE-01', 'passed', 10)]
    },
    r: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' },
    h: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' },
    ios: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' }
  }));
  const reportVer = core.buildW07ComparisonReport(base, versionChanged, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.equal(reportVer.compatibility.primaryComparable, false);
  assert.equal(reportVer.compatibility.w03Safe, false);
  const aVer = reportVer.lineTrends.find((t) => t.line === 'A');
  assert.equal(aVer.comparable, false);
  assert.ok(aVer.reasons.some((r) => r.code === 'target-version-changed'));
  assert.equal(aVer.durationDeltaMs, null);
  assert.equal(reportVer.testAlignment.counts.slower, 0);
  assert.equal(reportVer.testAlignment.counts.new_failed, 0);
  assert.equal(reportVer.testAlignment.rows.filter((r) => r.line === 'A').every((r) => r.category === 'non_comparable' && r.durationDeltaMs === null), true);
  const mdVer = core.renderW07ComparisonMarkdown(reportVer);
  assert.match(mdVer, /目标版本变化：是/);
  assert.equal(mdVer.includes('模型版本'), false);

  const externalA = parseReceipt(buildRealReceipt({
    roundId: 'w07-cmp-ext', generatedAt: '2026-12-16T01:00:02.000Z',
    a: {
      targetId: 'A-EXTERNAL-01', profile: 'a-external', durationMs: 100,
      startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z'
    },
    r: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' },
    h: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' },
    ios: { startedAt: '2026-12-16T01:00:00.000Z', endedAt: '2026-12-16T01:00:01.000Z' }
  }));
  const reportExt = core.buildW07ComparisonReport(base, externalA, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.equal(reportExt.compatibility.primaryComparable, false);
  assert.ok(reportExt.conclusions.some((c) => c.title.includes('外部脱敏协议') || c.title.includes('非内置采集')));
  assert.equal(reportExt.conclusions.some((c) => c.title.includes('内置主覆盖目标检查通过')), false);

  const synth = core.buildW07SyntheticReceipt();
  const reportSyn = core.buildW07ComparisonReport(synth, synth, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.equal(reportSyn.compatibility.primaryComparable, false);
  assert.equal(reportSyn.testAlignment.counts.regressions, 0);
  assert.ok(reportSyn.conclusions.some((c) => c.title.includes('合成协议示例')));
});

test('W07 失败上限/版本差异对比与报告边界：失败记录截断不丢计数、版本差异仅标不可比', () => {
  const records = Array.from({ length: 14 }, (_, i) => rec('IOS-HOST-' + String(i + 1).padStart(2, '0'), i < 14 ? 'failed' : 'passed', 10 + i));
  const failed = buildRealReceipt({
    roundId: 'w07-cap-a', ios: { status: 'failed', exitCode: 1, durationMs: 50, records }
  });
  const parsed = parseReceipt(failed);
  const report = core.buildW07ComparisonReport(parsed, parsed, { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.ok(report.conclusions.some((c) => c.severity === 'error' && c.title.includes('iOS 线候选检查失败：14 项失败')));
  assert.ok(report.conclusions.some((c) => c.title.includes('失败定位截断')));
  assert.ok(report.gaps.some((g) => g.line === 'iOS' && g.code === 'failure-records-truncated'));
  const iosTrend = report.lineTrends.find((t) => t.line === 'iOS');
  assert.equal(iosTrend.baseline.tests.failed, 14);
  assert.equal(iosTrend.candidate.tests.failed, 14);
});

test('W07 跨模式与 W03 保护：W07 对非 W07/目标或版本变化均不判回归；旧 v1.0 兼容', () => {
  const real = parseReceipt(buildRealReceipt({ roundId: 'w07-cross-mode' }));
  const observed = core.adaptW07ToObservedDataset(real, { line: null });
  const nonW07 = JSON.parse(JSON.stringify(observed));
  delete nonW07.meta.w07;
  nonW07.tasks.forEach((task) => { delete task.sourceLine; });
  assert.equal(core.validateDataset(nonW07).ok, true);
  const mixed = core.compareDatasets(observed, nonW07);
  assert.equal(mixed.counts.total, 4);
  assert.equal(mixed.counts.non_comparable, 4);
  assert.equal(mixed.counts.regressions, 0);
  assert.equal(mixed.counts.slower, 0);
  assert.equal(mixed.counts.new_failed, 0);
  assert.equal(mixed.tests.every((row) => row.category === 'non_comparable'), true);
  const shared1 = parseReceipt(buildRealReceipt({
    roundId: 'w07-shared-1',
    a: { records: [rec('SHARED-01', 'passed', 10)] },
    r: { records: [rec('SHARED-01', 'passed', 10)] },
    h: { records: [rec('SHARED-01', 'passed', 10)] },
    ios: { records: [rec('SHARED-01', 'passed', 10)] }
  }));
  const shared2 = parseReceipt(buildRealReceipt({
    roundId: 'w07-shared-2', generatedAt: '2026-12-17T00:00:02.000Z',
    a: { records: [rec('SHARED-01', 'passed', 10)], startedAt: '2026-12-17T00:00:00.000Z', endedAt: '2026-12-17T00:00:01.000Z' },
    r: { records: [rec('SHARED-01', 'passed', 10)], startedAt: '2026-12-17T00:00:00.000Z', endedAt: '2026-12-17T00:00:01.000Z' },
    h: { records: [rec('SHARED-01', 'passed', 10)], startedAt: '2026-12-17T00:00:00.000Z', endedAt: '2026-12-17T00:00:01.000Z' },
    ios: { records: [rec('SHARED-01', 'passed', 10)], startedAt: '2026-12-17T00:00:00.000Z', endedAt: '2026-12-17T00:00:01.000Z' }
  }));
  const cmp = core.compareDatasets(core.adaptW07ToDataset(shared1, { line: null }), core.adaptW07ToDataset(shared2, { line: null }));
  const sharedRows = cmp.tests.filter((row) => row.testId === 'SHARED-01');
  assert.equal(sharedRows.length, 4);
  assert.equal(new Set(sharedRows.map((row) => row.taskId)).size, 4);
  assert.equal(cmp.counts.regressions, 0);
  assert.equal(cmp.counts.unchanged, 4);
  const oldSample = fs.readFileSync(path.join(ROOT, 'data', 'sample.json'), 'utf8');
  assert.equal(core.parseDatasetText(oldSample).ok, true);
});

test('W07 静态安全、协议样例与独立校验边界', () => {
  const html = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
  const scripts = [...html.matchAll(/<script\s+src="([^"]+)"/g)].map((m) => m[1]);
  assert.deepEqual(scripts, ['data/sample.js', 'assets/workbench-core.js', 'assets/w11-core.js', 'data/compare-runs.js', 'assets/app.js']);
  assert.equal(/<a\s/i.test(html), false);
  assert.equal(/\sinline\b|\son[a-z]+\s*=/i.test(html.replace(/<link[^>]*>/g, '')), false);
  for (const id of ['w07Entry', 'w07OpenBtn', 'w07OpenTopBtn', 'w07Panel', 'w07BackBtn', 'w07ImportBtn', 'w07SampleBtn',
    'w07RunSelect', 'w07LineFilter', 'w07StatusFilter', 'w07QueryInput', 'w07TaskLogList', 'w07OpenWorkbenchBtn',
    'w07OpenW02Btn', 'w07OpenW03Btn', 'w07OpenW06Btn', 'w07BaselineSelect', 'w07CandidateSelect',
    'w07DownloadMdBtn', 'w07DownloadJsonBtn']) {
    assert.ok(html.includes('id="' + id + '"'), 'missing ' + id);
  }
  const app = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  const coreSrc = fs.readFileSync(path.join(ROOT, 'assets', 'workbench-core.js'), 'utf8');
  const css = fs.readFileSync(path.join(ROOT, 'assets', 'styles.css'), 'utf8');
  for (const pattern of [/innerHTML/, /\beval\s*\(/, /\bfetch\s*\(/, /localStorage/, /sessionStorage/, /XMLHttpRequest/, /WebSocket/, /location\.href/]) {
    assert.equal(pattern.test(app), false, 'app forbidden ' + pattern);
    assert.equal(pattern.test(coreSrc), false, 'core forbidden ' + pattern);
  }
  assert.equal(/url\s*\(|@import|https?:\/\//i.test(css), false);
  const protocolSamplePath = path.join(ROOT, 'data', 'w07-synthetic-protocol.json');
  const protocolSampleText = fs.readFileSync(protocolSamplePath, 'utf8');
  assert.equal(/https?:\/\//i.test(protocolSampleText), false);
  const protocolParsed = core.parseW07ReceiptText(protocolSampleText);
  assert.equal(protocolParsed.ok, true);
  assert.equal(protocolParsed.receipt.meta.w07.kind, 'synthetic-protocol');
  assert.equal(protocolParsed.receipt.meta.w07.lines.length, 8);
  assert.equal(protocolParsed.receipt.meta.w07.lines.every((line) => line.sourceType === 'synthetic'), true);
  const hCheck = fs.readFileSync(path.join(ROOT, 'tools', 'w07-h-check.mjs'), 'utf8');
  assert.equal(/writeFile|appendFile|truncate|unlink|rmSync|renameSync|mkdir/.test(hCheck), false);
  assert.equal(/child_process|spawn|exec\(/.test(hCheck), false);
  const coreValidator = fs.readFileSync(path.join(ROOT, 'assets', 'workbench-core.js'), 'utf8');
  assert.match(coreValidator, /function validateW07Meta/);
  assert.match(coreValidator, /function validateW07Closure/);
  const schemaPath = path.join(ROOT, 'schema', 'w07-observability-receipt-v1.schema.json');
  const schema = JSON.parse(fs.readFileSync(schemaPath, 'utf8'));
  assert.equal(schema.$defs.w07.required.includes('lines'), true);
  assert.equal(schema.$defs.w07Line.properties.targetId.pattern.includes('A-'), true);
  assert.equal(schema.$defs.w07Line.properties.sourceType.enum.includes('synthetic'), true);
  assert.equal(schema.$defs.task.properties.failures.maxItems, 12);
  assert.match(schema.$defs.w07Line.properties.gaps.description, /failure-records-truncated/);
  assert.ok(fs.existsSync(path.join(ROOT, 'tools', 'w07-test-catalog.mjs')));
  assert.ok(fs.existsSync(path.join(ROOT, 'tools', 'w07-io.mjs')));
  assert.equal(core.W07_ATTRIBUTION_LABELS['built-in-adapter'].includes('内置'), true);
  assert.equal(core.W07_ATTRIBUTION_LABELS['external-protocol'].includes('外部'), true);
  assert.equal(core.W07_BUILTIN_SPECS.A.targetId, 'A-REFERENCE-CORE');
  assert.equal(core.W07_BUILTIN_SPECS.R.profile, 'r-art-preview-core');
  assert.equal(core.W07_BUILTIN_SPECS.H.profile, 'h-qiguang-asset-check');
  assert.equal(core.W07_BUILTIN_SPECS.iOS.profile, 'ios-render-host');
});
