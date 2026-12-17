import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';
import {
  collectProfile,
  collectRound,
  createRealExecutor,
  REPO_ROOT,
  validateCollectorRuntimeTimeout
} from '../tools/w07-collector.mjs';
import { W07_TEST_CATALOG, W07_BUILTIN_TARGET_SPECS } from '../tools/w07-test-catalog.mjs';
import { resolveSafeNewReceiptFile, commitStagedNewFile, W07_PROTECTED_OUTPUT_PREFIXES } from '../tools/w07-io.mjs';
import { WORKBENCH_ROOT } from '../tools/w06-safe-io.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const EVIDENCE = path.join(ROOT, 'evidence');
const CORE = loadWorkbenchCore();
const CLI = path.join(ROOT, 'tools', 'w07-collect.mjs');
const H_CHECK = path.join(ROOT, 'tools', 'w07-h-check.mjs');
const ISO = '2026-12-16T00:00:00.000Z';
const RUSAGE = '        0.01 real         0.02 user         0.01 sys\n            123456  maximum resident set size\n';

fs.mkdirSync(EVIDENCE, { recursive: true });

function runCli(args) {
  return spawnSync(process.execPath, [CLI, ...args], { cwd: REPO_ROOT, encoding: 'utf8', timeout: 60000 });
}

function listTempNames() {
  return fs.readdirSync(EVIDENCE).filter((name) => name.startsWith('.w07-tmp-') || name.startsWith('.w07-cli-test-'));
}

function lineToReceipt(line, roundId) {
  const built = CORE.w07BuildReceipt({
    kind: 'unified-real', roundId, title: 'W07 受控采集测试',
    generatedAt: '2026-12-16T00:00:02.000Z', lines: [line]
  });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  const parsed = CORE.parseW07ReceiptText(JSON.stringify(built.receipt));
  assert.equal(parsed.ok, true);
  return parsed.receipt;
}

function catalog(profileId) {
  return W07_TEST_CATALOG[profileId].list;
}

function pythonPayload(profileId, opts = {}) {
  let items = catalog(profileId).map((item) => ({
    nameHash: item.nameHash,
    status: opts.statuses && opts.statuses[item.id] ? opts.statuses[item.id] : 'passed',
    durationMs: opts.durations && opts.durations[item.id] !== undefined ? opts.durations[item.id] : 1.234
  }));
  if (opts.reverse) items = items.slice().reverse();
  if (opts.dropFirst) items = items.slice(1);
  if (opts.addUnknown) items.push({ nameHash: 'f'.repeat(64), status: 'passed', durationMs: 1 });
  if (opts.duplicate) items.push({ ...items[0] });
  if (opts.zeroDurationId) {
    items = items.map((item) => item.durationMs === 0 ? item : item);
    const target = catalog(profileId).find((x) => x.id === opts.zeroDurationId);
    items = items.map((item) => item.nameHash === target.nameHash ? { ...item, durationMs: 0 } : item);
  }
  if (opts.missingDurationId) {
    const target = catalog(profileId).find((x) => x.id === opts.missingDurationId);
    items = items.map((item) => item.nameHash === target.nameHash ? { ...item, durationMs: undefined } : item);
  }
  const failed = items.filter((item) => item.status === 'failed').length;
  const skipped = items.filter((item) => item.status === 'skipped').length;
  const passed = items.filter((item) => item.status === 'passed').length;
  const summary = {
    failures: opts.ignoreFailures ? 0 : failed,
    errors: 0,
    skipped: opts.ignoreSkipped ? 0 : skipped,
    expectedFailures: 0,
    unexpectedSuccesses: 0,
    unattributed: opts.unattributed || 0,
    missingOutcomes: opts.missingOutcomes || 0
  };
  const payload = {
    format: 'w07-py-unittest/v1',
    complete: opts.complete === undefined ? true : opts.complete,
    testsRun: opts.testsRun === undefined ? items.length : opts.testsRun,
    passed,
    failed,
    skipped,
    summary,
    tests: items
  };
  if (opts.summaryOnly) {
    payload.tests = [];
  }
  return JSON.stringify(payload);
}

function tapPayload(profileId, opts = {}) {
  let items = catalog(profileId).map((item) => ({
    name: item.canonicalName,
    status: opts.statuses && opts.statuses[item.id] ? opts.statuses[item.id] : 'passed',
    durationMs: opts.durations && opts.durations[item.id] !== undefined ? opts.durations[item.id] : 1.234
  }));
  if (opts.reverse) items = items.slice().reverse();
  if (opts.dropFirst) items = items.slice(1);
  if (opts.addUnknown) items.push({ name: 'unknown test identity SENTINEL', status: 'passed', durationMs: 1 });
  if (opts.duplicate) items.push({ ...items[0] });
  if (opts.zeroDurationId) {
    const target = catalog(profileId).find((x) => x.id === opts.zeroDurationId);
    items = items.map((item) => item.name === target.canonicalName ? { ...item, durationMs: 0 } : item);
  }
  if (opts.missingDurationId) {
    const target = catalog(profileId).find((x) => x.id === opts.missingDurationId);
    items = items.map((item) => item.name === target.canonicalName ? { ...item, durationMs: null } : item);
  }
  if (opts.summaryOnly) {
    const n = catalog(profileId).length;
    return ['TAP version 13', `1..${n}`, `# tests ${n}`, `# pass ${n}`, '# fail 0', '# cancelled 0', '# skipped 0', '# todo 0'].join('\n') + '\n';
  }
  const lines = ['TAP version 13'];
  items.forEach((item, index) => {
    lines.push('# Subtest: ' + item.name);
    const directive = item.status === 'skipped' ? ' # SKIP reason' : '';
    lines.push((item.status === 'failed' ? 'not ok ' : 'ok ') + (index + 1) + ' - ' + item.name + directive);
    lines.push('  ---');
    if (item.durationMs !== null && item.durationMs !== undefined) lines.push('  duration_ms: ' + item.durationMs);
    lines.push('  ...');
  });
  lines.push(`1..${items.length}`);
  const failed = items.filter((item) => item.status === 'failed').length;
  const skipped = items.filter((item) => item.status === 'skipped').length;
  const passed = items.filter((item) => item.status === 'passed').length;
  lines.push(`# tests ${opts.summaryTotal === undefined ? items.length : opts.summaryTotal}`);
  lines.push(`# pass ${opts.summaryPass === undefined ? passed : opts.summaryPass}`);
  lines.push(`# fail ${opts.summaryFail === undefined ? failed : opts.summaryFail}`);
  lines.push(`# cancelled ${opts.cancelled || 0}`);
  lines.push(`# skipped ${opts.summarySkipped === undefined ? skipped : opts.summarySkipped}`);
  lines.push('# todo 0');
  return lines.join('\n') + '\n';
}

function hPayload(opts = {}) {
  const items = catalog('h-qiguang-asset-check').map((item) => ({
    id: item.id,
    name: item.canonicalName,
    status: opts.statuses && opts.statuses[item.id] ? opts.statuses[item.id] : 'passed',
    durationMs: opts.durations && opts.durations[item.id] !== undefined ? opts.durations[item.id] : 0.754
  }));
  if (opts.dropLast) items.pop();
  if (opts.duplicate) items.push({ ...items[0] });
  if (opts.badName) items[0] = { ...items[0], name: 'SENTINEL_NAME' };
  if (opts.zeroDuration) items[0] = { ...items[0], durationMs: 0 };
  return JSON.stringify({ format: 'w07-h-check/v1', tests: items });
}

function runtimeFor(profileId, stdout, opts = {}) {
  return {
    targetExists: () => opts.targetExists === undefined ? true : opts.targetExists,
    targetHash: () => 'a'.repeat(64),
    now: () => Date.parse(ISO),
    executor: async () => ({
      exitCode: opts.exitCode !== undefined ? opts.exitCode
        : ((opts.timeout || opts.aborted) ? null : 0),
      signal: null,
      stdout,
      stderr: '',
      durationMs: opts.durationMs || 12,
      rusageText: opts.noResource ? '' : RUSAGE,
      timeout: !!opts.timeout,
      aborted: !!opts.aborted,
      outputLimitExceeded: !!opts.outputLimitExceeded
    })
  };
}

test('W07 真实跨线采集与两轮独立回执：稳定身份、真实逐项耗时、资源/时间/脱敏与缺口明确', () => {
  const official = [1, 2].map((n) => path.join(EVIDENCE, `w07-real-round-${n}.json`));
  for (const file of official) {
    if (!fs.existsSync(file)) {
      const res = runCli(['--profile', 'all', '--out', path.relative(REPO_ROOT, file)]);
      assert.equal(res.status, 0, res.stderr || res.stdout);
    }
  }
  const tempOut = path.join(EVIDENCE, `w07-cli-real-${process.pid}.json`);
  try { fs.rmSync(tempOut, { force: true }); } catch (error) { /* 无旧文件 */ }
  const res = runCli(['--profile', 'all', '--out', path.relative(REPO_ROOT, tempOut)]);
  assert.equal(res.status, 0, res.stderr || res.stdout);
  assert.equal(res.stderr, '');
  const stdout = JSON.parse(res.stdout);
  assert.equal(stdout.ok, true);
  assert.equal(stdout.reportType, CORE.W07_FORMAT);
  assert.equal(stdout.lines.length, 8);
  const outText = fs.readFileSync(tempOut, 'utf8');
  for (const leak of [
    'spikes/reference-core', 'reference_core.py', 'spikes/avatar/art-preview', 'clients/ios/renderer',
    'python3', '-m unittest', '--test', 'w07-h-check', 'w07-py-unittest-adapter', '/opt/homebrew',
    'Operation not permitted', 'motion requires an explicit request', 'test_auto_persona_evolution',
    'native generation and modes', 'SENTINEL', process.env.HOME || '/Volumes/SSD1'
  ]) {
    if (!leak) continue;
    assert.equal(outText.includes(leak), false, 'receipt leaked ' + leak);
    assert.equal(res.stdout.includes(leak), false, 'stdout leaked ' + leak);
  }
  assert.equal(fs.statSync(tempOut).mode & 0o077, 0);
  assert.deepEqual(listTempNames(), []);
  const parsedLive = CORE.parseW07ReceiptText(outText);
  assert.equal(parsedLive.ok, true);
  const rounds = official.map((file) => {
    const parsed = CORE.parseW07ReceiptText(fs.readFileSync(file, 'utf8'));
    assert.equal(parsed.ok, true);
    return parsed.receipt;
  });
  for (const receipt of [...rounds, parsedLive.receipt]) {
    const generatedMs = Date.parse(receipt.meta.generatedAt);
    const maxStartMs = Math.max(...Array.from(receipt.meta.w07.lines, (line) => Date.parse(line.startedAt)));
    assert.equal(generatedMs >= maxStartMs, true, 'generatedAt must not precede starts');
    const map = {};
    receipt.meta.w07.lines.forEach((line) => { map[line.line] = line; });
    assert.deepEqual(Array.from(receipt.meta.w07.lines, (line) => line.line), ['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W']);
    for (const [key, count, prefix] of [['A', 11, 'A-REF'], ['R', 6, 'R-ART'], ['H', 4, 'H-ASSET'], ['iOS', 14, 'IOS-HOST']]) {
      const line = map[key];
      assert.equal(line.sourceType, 'redacted-local');
      assert.equal(line.status, 'passed');
      assert.equal(line.tests.total, count);
      assert.equal(line.durationMs > 0, true);
      assert.equal(line.version.targetHash.length, 64);
      assert.equal(line.resource.available, true);
      assert.equal(line.resource.summary.memoryPeakMB > 0 && line.resource.summary.memoryPeakMB < 2048, true);
      assert.equal(line.gaps.some((gap) => gap.code === 'timing-unavailable'), false);
      const task = receipt.tasks.find((t) => t.id === line.targetId);
      const ids = task.tests.map((test) => test.id);
      assert.equal(ids.length, count);
      assert.equal(ids.every((id) => id.startsWith(prefix + '-')), true);
      assert.equal(task.tests.every((test) => test.durationMs > 0), true);
      assert.equal(new Set(ids).size, count);
      assert.equal(ids.every((id) => !/\s/.test(id)), true);
      const attribution = CORE.w07ObservabilitySummary(receipt).coverage.find((item) => item.line === key);
      assert.equal(attribution.attribution, 'built-in-adapter');
      assert.equal(attribution.isBuiltin, true);
    }
    assert.equal(map.H.targetKind, 'w-side-asset-check');
    assert.equal(map.H.gaps.some((gap) => gap.code === 'w-side-asset-check'), true);
    for (const key of ['V', 'T', 'D', 'W']) {
      assert.equal(map[key].sourceType, 'unavailable');
      assert.equal(map[key].status, 'not-run');
      assert.equal(map[key].cause, 'not-integrated');
      assert.equal(map[key].tests.total, 0);
      assert.equal(map[key].resource.available, false);
      assert.equal(map[key].version.targetHash, null);
      assert.equal(map[key].gaps.length > 0, true);
    }
    assert.equal(receipt.resources.samples.length, 0);
    const obs = CORE.w07ObservabilitySummary(receipt);
    assert.equal(obs.summary.primaryPassed, 4);
    assert.equal(obs.summary.builtinObserved, 4);
    assert.equal(obs.summary.externalProtocolObserved, 0);
    assert.equal(obs.summary.coverageStatus, 'complete');
    assert.ok(obs.gaps.some((gap) => gap.code === 'not-integrated'));
    assert.ok(obs.gaps.some((gap) => gap.code === 'w-self'));
  }
  assert.notEqual(rounds[0].meta.w07.roundId, rounds[1].meta.w07.roundId);
  assert.notEqual(rounds[0].meta.generatedAt, rounds[1].meta.generatedAt);
  const report = CORE.buildW07ComparisonReport(rounds[0], rounds[1], { baselineAlias: '轮次-01', candidateAlias: '轮次-02' });
  assert.equal(report.compatibility.primaryComparable, true);
  assert.equal(report.testAlignment.counts.regressions, 0);
  assert.equal(report.testAlignment.counts.new_failed, 0);
  assert.equal(report.testAlignment.rows.length, 35);
  assert.equal(report.testAlignment.rows.every((row) => row.taskId === undefined && row.testId === undefined), true);
  assert.ok(report.lineTrends.filter((t) => ['V', 'T', 'D', 'W'].includes(t.line)).every((t) => !t.comparable && t.baseline.durationMs === null));
  const reportText = CORE.serializeW07ComparisonJson(report) + CORE.renderW07ComparisonMarkdown(report);
  for (const leak of ['spikes/reference-core', '/Users/', '/Volumes/SSD1', 'python3', '--test', 'w07-h-check', 'SENTINEL', '测试回执']) {
    assert.equal(reportText.includes(leak), false, 'report leaked ' + leak);
  }
  fs.rmSync(tempOut, { force: true });
});

test('W07 结构化身份与失效路径：仅汇总/截断/缺项/重复/未知/计时缺失/计数或退出码矛盾/取消/14 失败上限/全缺席', async () => {
  // Python 有效结构化 + 乱序：按真实用例名映射稳定 ID（不是返回顺序），逐项耗时真实保留。
  const pyValid = pythonPayload('a-reference-core', { reverse: true, durations: { 'A-REF-01': 0.354, 'A-REF-02': 4.2 } });
  const pyLine = await collectProfile('a-reference-core', runtimeFor('a-reference-core', pyValid));
  assert.equal(pyLine.status, 'passed');
  assert.equal(pyLine.tests.total, 11);
  assert.equal(pyLine.testRecords[0].id, 'A-REF-01');
  assert.equal(pyLine.testRecords[0].durationMs, 0.354);
  assert.equal(pyLine.gaps.some((gap) => gap.code === 'timing-unavailable'), false);
  assert.equal(pyLine.testRecords.some((item) => item.durationMs <= 0), false);
  assert.ok(pyLine.startedAt && pyLine.endedAt && Date.parse(pyLine.endedAt) >= Date.parse(pyLine.startedAt));

  // 仅汇总 / 缺逐项：incomplete，绝不从汇总反推通过。
  const pySummaryOnly = await collectProfile('a-reference-core', runtimeFor('a-reference-core', pythonPayload('a-reference-core', { summaryOnly: true })));
  assert.equal(pySummaryOnly.status, 'incomplete');
  assert.equal(pySummaryOnly.cause, 'output-incomplete');
  assert.equal(pySummaryOnly.tests.total, 0);
  assert.ok(pySummaryOnly.gaps.some((gap) => gap.code === 'missing-per-test' || gap.code === 'summary-mismatch'));
  const tapSummaryOnly = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', { summaryOnly: true })));
  assert.equal(tapSummaryOnly.status, 'incomplete');
  assert.equal(tapSummaryOnly.tests.total, 0);
  assert.equal(tapSummaryOnly.gaps.some((gap) => gap.code === 'missing-per-test'), true);

  // 缺一条/重复/未知/计时缺失/超时输出截断：incomplete 且不出现伪造身份或 0 ms。
  for (const opts of [{ dropFirst: true }, { duplicate: true }, { addUnknown: true }, { zeroDurationId: 'A-REF-01' }, { missingDurationId: 'A-REF-02' }]) {
    const line = await collectProfile('a-reference-core', runtimeFor('a-reference-core', pythonPayload('a-reference-core', opts)));
    assert.equal(line.status, 'incomplete', JSON.stringify(opts));
    assert.equal(line.testRecords.every((item) => item.durationMs > 0), true);
    assert.equal(line.testRecords.every((item) => /^A-REF-\d{2}$/.test(item.id)), true);
    assert.ok(line.gaps.length > 0);
  }
  const tapZero = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', { zeroDurationId: 'R-ART-01' })));
  assert.equal(tapZero.status, 'incomplete');
  assert.equal(tapZero.testRecords.some((item) => item.id === 'R-ART-01'), false);
  assert.equal(tapZero.testRecords.every((item) => item.durationMs > 0), true);
  assert.equal(tapZero.gaps.some((gap) => gap.code === 'timing-unavailable'), true);
  const tapUnknown = await collectProfile('ios-render-host', runtimeFor('ios-render-host', tapPayload('ios-render-host', { addUnknown: true })));
  assert.equal(tapUnknown.status, 'incomplete');
  assert.equal(tapUnknown.gaps.some((gap) => gap.code === 'unknown-test'), true);
  const tapDuplicate = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', { duplicate: true })));
  assert.equal(tapDuplicate.status, 'incomplete');
  assert.equal(tapDuplicate.gaps.some((gap) => gap.code === 'duplicate-test'), true);
  const tapMissing = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', { dropFirst: true })));
  assert.equal(tapMissing.status, 'incomplete');
  assert.equal(tapMissing.gaps.some((gap) => gap.code === 'test-set-mismatch'), true);
  const tapSummaryMismatch = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', { summaryPass: 5, summaryTotal: 6 })));
  assert.equal(tapSummaryMismatch.status, 'incomplete');
  assert.equal(tapSummaryMismatch.gaps.some((gap) => gap.code === 'summary-mismatch'), true);
  const tapCancelled = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', { cancelled: 1 })));
  assert.equal(tapCancelled.status, 'incomplete');
  assert.equal(tapCancelled.gaps.some((gap) => gap.code === 'cancelled-tests'), true);

  // 退出码矛盾：全通过但 exit=2 / 有失败但 exit=0 → incomplete exit-abnormal，失败不丢。
  const exitConflict = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core'), { exitCode: 2 }));
  assert.equal(exitConflict.status, 'incomplete');
  assert.equal(exitConflict.cause, 'exit-abnormal');
  assert.equal(exitConflict.exitCode, 2);
  lineToReceipt(exitConflict, 'w07-exit-conflict');
  const failExitZeroPayload = tapPayload('ios-render-host', { statuses: { 'IOS-HOST-01': 'failed', 'IOS-HOST-02': 'failed' } });
  const failExitZero = await collectProfile('ios-render-host', runtimeFor('ios-render-host', failExitZeroPayload, { exitCode: 0 }));
  assert.equal(failExitZero.status, 'incomplete');
  assert.equal(failExitZero.cause, 'exit-abnormal');
  assert.equal(failExitZero.tests.failed, 2);
  assert.equal(failExitZero.testRecords.filter((item) => item.status === 'failed').length, 2);

  // 所有跳过/部分跳过/有失败：正确状态、无伪造。
  const allSkipped = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', {
    statuses: Object.fromEntries(catalog('r-art-preview-core').map((item) => [item.id, 'skipped']))
  })));
  assert.equal(allSkipped.status, 'skipped');
  assert.equal(allSkipped.tests.skipped, 6);
  lineToReceipt(allSkipped, 'w07-all-skipped');
  const partialSkipped = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', {
    statuses: { 'R-ART-01': 'skipped' }
  })));
  assert.equal(partialSkipped.status, 'passed');
  assert.equal(partialSkipped.tests.skipped, 1);
  assert.equal(partialSkipped.tests.passed, 5);
  const failedLine = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', tapPayload('r-art-preview-core', {
    statuses: { 'R-ART-02': 'failed' }
  }), { exitCode: 1 }));
  assert.equal(failedLine.status, 'failed');
  assert.equal(failedLine.tests.failed, 1);
  assert.equal(failedLine.exitCode, 1);
  const failedReceipt = lineToReceipt(failedLine, 'w07-failed');
  assert.equal(failedReceipt.tasks[0].failures.length, 1);
  assert.equal(failedReceipt.tasks[0].failures[0].testId, 'R-ART-02');
  assert.equal(failedReceipt.logs.some((log) => log.level === 'error' && log.testId === 'R-ART-02'), true);

  // iOS 14 项全部失败：逐项都保留 failed，每任务最多 12 条 failure 定位 + 显式截断说明，不伪造通过。
  const iosAllFail = tapPayload('ios-render-host', {
    statuses: Object.fromEntries(catalog('ios-render-host').map((item) => [item.id, 'failed']))
  });
  const iosFailLine = await collectProfile('ios-render-host', runtimeFor('ios-render-host', iosAllFail, { exitCode: 1 }));
  assert.equal(iosFailLine.status, 'failed');
  assert.equal(iosFailLine.tests.total, 14);
  assert.equal(iosFailLine.tests.failed, 14);
  const iosReceipt = lineToReceipt(iosFailLine, 'w07-ios-14-failed');
  assert.equal(iosReceipt.tasks[0].failures.length, 12);
  assert.equal(iosReceipt.meta.w07.lines[0].gaps.some((gap) => gap.code === 'failure-records-truncated'), true);

  // H 结构校验：缺项/重复/错名/0 耗时/退出码矛盾均 incomplete；有效输出映射 4 项真实耗时。
  const hValid = await collectProfile('h-qiguang-asset-check', runtimeFor('h-qiguang-asset-check', hPayload()));
  assert.equal(hValid.status, 'passed');
  assert.equal(hValid.tests.total, 4);
  assert.equal(hValid.testRecords[0].id, 'H-ASSET-01');
  assert.equal(hValid.testRecords[0].durationMs, 0.754);
  for (const opts of [{ dropLast: true }, { duplicate: true }, { badName: true }, { zeroDuration: true }]) {
    const line = await collectProfile('h-qiguang-asset-check', runtimeFor('h-qiguang-asset-check', hPayload(opts)));
    assert.equal(line.status, 'incomplete', JSON.stringify(opts));
    assert.equal(line.testRecords.every((item) => item.durationMs > 0), true);
  }
  const hExitConflict = await collectProfile('h-qiguang-asset-check', runtimeFor('h-qiguang-asset-check', hPayload(), { exitCode: 1 }));
  assert.equal(hExitConflict.status, 'incomplete');
  assert.equal(hExitConflict.cause, 'exit-abnormal');

  // 超时/取消/输出超限/资源缺失/目标文件缺失（含适配器/目录缺失）严格区分且不伪造资源或通过。
  const timeoutLine = await collectProfile('h-qiguang-asset-check', runtimeFor('h-qiguang-asset-check', '', { timeout: true }));
  assert.equal(timeoutLine.status, 'incomplete');
  assert.equal(timeoutLine.cause, 'timeout');
  assert.equal(timeoutLine.exitCode, null);
  assert.equal(timeoutLine.resource.available, false);
  assert.equal(timeoutLine.resource.summary, null);
  lineToReceipt(timeoutLine, 'w07-timeout');
  const abortLine = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', '', { aborted: true }));
  assert.equal(abortLine.cause, 'interrupted');
  lineToReceipt(abortLine, 'w07-aborted');
  const outputIncomplete = await collectProfile('r-art-preview-core', runtimeFor('r-art-preview-core', 'garbage', { exitCode: 0 }));
  assert.equal(outputIncomplete.status, 'incomplete');
  assert.equal(outputIncomplete.cause, 'output-incomplete');
  lineToReceipt(outputIncomplete, 'w07-output-incomplete');
  const noResource = await collectProfile('a-reference-core', runtimeFor('a-reference-core', pythonPayload('a-reference-core'), { noResource: true }));
  assert.equal(noResource.status, 'passed');
  assert.equal(noResource.resource.available, false);
  assert.equal(noResource.resource.summary, null);
  assert.equal(noResource.resource.samples.length, 0);
  assert.equal(noResource.gaps.some((gap) => gap.code === 'resource-unavailable'), true);
  lineToReceipt(noResource, 'w07-no-resource');
  const missingAdapter = await collectProfile('a-reference-core', {
    targetExists: (rel) => !rel.includes('w07-py-unittest-adapter.py'),
    targetHash: () => 'a'.repeat(64), now: () => Date.parse(ISO),
    executor: async () => { throw new Error('should not execute'); }
  });
  assert.equal(missingAdapter.sourceType, 'unavailable');
  assert.equal(missingAdapter.status, 'not-run');
  assert.equal(missingAdapter.cause, 'target-missing');
  lineToReceipt(missingAdapter, 'w07-missing-adapter');

  // 两轮受控全目标结果（含所有目标缺席）与 generatedAt 实际结束时刻。
  let clock = Date.parse(ISO);
  const fakeCtx = {
    now: () => clock,
    targetExists: () => false,
    targetHash: () => 'a'.repeat(64),
    timeoutMs: 5000
  };
  const allMissingRound = await collectRound(fakeCtx);
  const allParsed = CORE.parseW07ReceiptText(JSON.stringify(allMissingRound));
  assert.equal(allParsed.ok, true);
  assert.equal(CORE.w07ObservabilitySummary(allParsed.receipt).summary.primaryObserved, 0);
  assert.equal(new Date(allParsed.receipt.meta.generatedAt).getTime() >= clock - 1000, true);

  let timeCursor = Date.parse(ISO);
  const validOutputs = {
    'a-reference-core': pythonPayload('a-reference-core'),
    'r-art-preview-core': tapPayload('r-art-preview-core'),
    'h-qiguang-asset-check': hPayload(),
    'ios-render-host': tapPayload('ios-render-host')
  };
  const clockCtx = {
    targetExists: () => true,
    targetHash: () => 'a'.repeat(64),
    now: () => timeCursor,
    executor: async (plan) => {
      timeCursor += 250;
      return { exitCode: 0, stdout: validOutputs[plan.profileId], stderr: '', durationMs: 10, rusageText: RUSAGE };
    }
  };
  const timedRound = await collectRound(clockCtx);
  const timedParsed = CORE.parseW07ReceiptText(JSON.stringify(timedRound));
  assert.equal(timedParsed.ok, true);
  const generatedMs = Date.parse(timedParsed.receipt.meta.generatedAt);
  assert.equal(generatedMs >= Math.max(...Array.from(timedParsed.receipt.meta.w07.lines, (l) => Date.parse(l.startedAt))), true);
  assert.equal(generatedMs > Date.parse(ISO), true);
  assert.equal(CORE.w07ObservabilitySummary(timedParsed.receipt).summary.builtinObserved, 4);

  const tmpRoot = fs.mkdtempSync(path.join(EVIDENCE, '.w07-cli-test-'));
  try {
    fs.chmodSync(tmpRoot, 0o700);
    const runtime = { tempRoot: tmpRoot, activeChildren: new Set(), abortListeners: new Set(), aborted: false };
    const executor = createRealExecutor(runtime);
    const timed = await executor({ profileId: 'test', executable: process.execPath, args: ['-e', 'setTimeout(() => {}, 4000)'], timeoutMs: 350 });
    assert.equal(timed.timeout, true);
    assert.equal(timed.exitCode, null);
    assert.equal(timed.durationMs < 2500, true);
    assert.deepEqual(fs.readdirSync(tmpRoot), []);
    const runtime2 = { tempRoot: tmpRoot, activeChildren: new Set(), abortListeners: new Set(), aborted: false };
    const executor2 = createRealExecutor(runtime2);
    const pending = executor2({ profileId: 'test', executable: process.execPath, args: ['-e', 'setTimeout(() => {}, 4000)'], timeoutMs: 5000 });
    await new Promise((resolve) => setTimeout(resolve, 80));
    runtime2.aborted = true;
    runtime2.abortListeners.forEach((fn) => fn());
    const aborted = await pending;
    assert.equal(aborted.aborted, true);
    assert.equal(aborted.durationMs < 2500, true);
    assert.deepEqual(fs.readdirSync(tmpRoot), []);
  } finally {
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
  assert.deepEqual(listTempNames(), []);
  assert.equal(validateCollectorRuntimeTimeout(undefined), 30000);
  assert.equal(validateCollectorRuntimeTimeout('1500'), 1500);
  assert.throws(() => validateCollectorRuntimeTimeout('10'));
  assert.throws(() => validateCollectorRuntimeTimeout('abc'));
});

test('W07 CLI 输出与根目录边界：evidence 符号链接越界拒绝、原子不覆盖、受保护命名与脱敏错误', () => {
  assert.equal(W07_PROTECTED_OUTPUT_PREFIXES.includes('w07-independent-'), true);
  assert.equal(W07_PROTECTED_OUTPUT_PREFIXES.includes('w05-long-'), true);
  const invalidCases = [
    [],
    ['--profile', 'other', '--out', 'spikes/workbench/evidence/w07-cli-bad.json'],
    ['--profile', 'all'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/w07-cli-bad.txt'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/nested/w07-cli-bad.json'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/w05-long-should-not-exist.json'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/w06-independent-should-not-exist.json'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/w07-independent-should-not-exist.json'],
    ['--profile', 'all', '--out', 'spikes/workbench/w07-should-not-exist.json'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/SENTINEL-OUT.json', '--evil', 'SENTINEL-ARG'],
    ['--profile', 'all', '--out', 'spikes/workbench/evidence/w07-cli-bad.json', '--timeout-ms', '10']
  ];
  for (const args of invalidCases) {
    const res = runCli(args);
    assert.notEqual(res.status, 0, JSON.stringify(args));
    assert.equal(res.stdout, '');
    assert.match(res.stderr, /^W07 采集失败：/);
    assert.equal(res.stderr.includes('SENTINEL'), false);
    assert.equal(res.stderr.includes(REPO_ROOT), false);
  }
  for (const name of [
    'w07-cli-bad.json', 'w07-cli-bad.txt', 'w05-long-should-not-exist.json',
    'w06-independent-should-not-exist.json', 'w07-independent-should-not-exist.json', 'SENTINEL-OUT.json'
  ]) {
    assert.equal(fs.existsSync(path.join(EVIDENCE, name)), false, 'must not create ' + name);
  }
  assert.equal(fs.existsSync(path.join(ROOT, 'w07-should-not-exist.json')), false);
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'nested')), false);

  // 已有文件拒绝覆盖且内容不变（不触碰任何 w05-long-* / w07-independent-1.json）。
  const existing = path.join(EVIDENCE, `w07-cli-existing-${process.pid}.json`);
  fs.writeFileSync(existing, '{"keep":true}\n', { mode: 0o600 });
  const original = fs.readFileSync(existing, 'utf8');
  const existingRes = runCli(['--profile', 'all', '--out', path.relative(REPO_ROOT, existing)]);
  assert.equal(existingRes.status, 1);
  assert.match(existingRes.stderr, /输出文件已存在/);
  assert.equal(fs.readFileSync(existing, 'utf8'), original);
  fs.rmSync(existing, { force: true });

  // 符号链接父目录越界拒绝。
  const linkName = `.w07-cli-test-link-${process.pid}`;
  const linkPath = path.join(EVIDENCE, linkName);
  try { fs.rmSync(linkPath, { force: true }); } catch (error) { /* 无旧链接 */ }
  fs.symlinkSync('/private/tmp', linkPath);
  try {
    const res = runCli(['--profile', 'all', '--out', path.join('spikes/workbench/evidence', linkName, 'w07-link-out.json')]);
    assert.equal(res.status, 1);
    assert.match(res.stderr, /输出必须位于 spikes\/workbench\/evidence/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w07-link-out.json')), false);
  } finally {
    try { fs.unlinkSync(linkPath); } catch (error) { /* 已清理 */ }
  }

  // evidence 根目录自身为符号链接（即使指向真实目录）必须拒绝；只使用受控测试链接与选项，不替换真实 evidence。
  const fakeLink = path.join(EVIDENCE, `.w07-cli-test-rootlink-${process.pid}`);
  const fakeTarget = path.join(EVIDENCE, `.w07-cli-test-roottarget-${process.pid}`);
  try { fs.rmSync(fakeLink, { force: true }); } catch (error) { /* 无旧链接 */ }
  fs.mkdirSync(fakeTarget, { mode: 0o700 });
  fs.symlinkSync(fakeTarget, fakeLink);
  try {
    assert.throws(() => resolveSafeNewReceiptFile(path.join(fakeLink, 'w07-should-not.json'), {
      evidenceRoot: fakeLink, workbenchRoot: WORKBENCH_ROOT
    }), /真实目录|符号链接/);
  } finally {
    try { fs.unlinkSync(fakeLink); } catch (error) { /* 已清理 */ }
    fs.rmSync(fakeTarget, { recursive: true, force: true });
  }

  // 原子发布：暂存完成后若竞态出现同名目标，必须失败且不覆盖原目标。
  const tmpRoot = fs.mkdtempSync(path.join(EVIDENCE, '.w07-cli-test-atomic-'));
  const targetName = path.join(EVIDENCE, `w07-cli-race-${process.pid}.json`);
  try {
    const staged = path.join(tmpRoot, 'staged.json');
    fs.writeFileSync(staged, '{"new":true}\n', { mode: 0o600 });
    fs.writeFileSync(targetName, '{"old":true}\n', { mode: 0o600 });
    assert.throws(() => commitStagedNewFile(staged, targetName), /已存在/);
    assert.equal(fs.readFileSync(targetName, 'utf8'), '{"old":true}\n');
    fs.rmSync(targetName, { force: true });
    commitStagedNewFile(staged, targetName);
    assert.equal(fs.readFileSync(targetName, 'utf8'), '{"new":true}\n');
    assert.equal(fs.statSync(targetName).mode & 0o077, 0);
  } finally {
    try { fs.rmSync(targetName, { force: true }); } catch (error) { /* 已清理 */ }
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }
  assert.deepEqual(listTempNames(), []);
});

test('W07 H 侧只读一致性核验脚本与公开索引边界：4 项真实通过、无路径输出、不写文件', () => {
  const res = spawnSync(process.execPath, [H_CHECK], { cwd: REPO_ROOT, encoding: 'utf8', timeout: 30000 });
  assert.equal(res.status, 0, res.stderr);
  const parsed = JSON.parse(res.stdout);
  assert.equal(parsed.format, 'w07-h-check/v1');
  assert.equal(parsed.tests.length, 4);
  assert.equal(parsed.tests.every((item) => item.status === 'passed'), true);
  assert.deepEqual(parsed.tests.map((item) => item.id), ['H-ASSET-01', 'H-ASSET-02', 'H-ASSET-03', 'H-ASSET-04']);
  for (const item of parsed.tests) {
    assert.equal(item.durationMs > 0, true);
    assert.equal(/\/|\\|spikes|docs|\.json|\.js/.test(item.name), false);
  }
  for (const leak of ['/Volumes', '/Users', 'docs/art-direction', 'spikes/avatar', 'qiguang-']) {
    assert.equal(res.stdout.includes(leak), false, 'H check leaked ' + leak);
  }
  assert.equal(res.stderr, '');
  assert.equal(W07_BUILTIN_TARGET_SPECS.A.targetId, 'A-REFERENCE-CORE');
});
