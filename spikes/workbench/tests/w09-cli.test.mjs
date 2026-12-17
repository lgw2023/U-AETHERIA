import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync, execFileSync } from 'node:child_process';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CLI = path.join(ROOT, 'tools', 'w09-patrol.mjs');
const EVIDENCE = path.join(ROOT, 'evidence');
const core = loadWorkbenchCore();
const stamp = String(process.pid) + '-' + Date.now().toString(36);

fs.mkdirSync(EVIDENCE, { recursive: true });

function runCli(args, timeout = 45000, extraEnv = {}) {
  const res = spawnSync(process.execPath, [CLI, ...args], {
    cwd: ROOT, encoding: 'utf8', timeout,
    env: Object.assign({}, process.env, { NODE_PATH: process.env.NODE_PATH || '' }, extraEnv)
  });
  return { status: res.status, signal: res.signal, stdout: res.stdout || '', stderr: res.stderr || '' };
}

function parseOut(res) {
  assert.equal(res.status === 0 || res.status === 2, true, 'unexpected exit ' + res.status + ' stderr=' + res.stderr);
  return JSON.parse(res.stdout);
}

function cleanupOwnDir(dirPath, fileNames) {
  if (!fs.existsSync(dirPath)) return;
  const entries = fs.readdirSync(dirPath);
  for (const name of entries) {
    assert.equal(fileNames.includes(name), true, 'unexpected file in test output dir: ' + name);
    fs.unlinkSync(path.join(dirPath, name));
  }
  fs.rmdirSync(dirPath);
}

function cleanupCliOutput(result) {
  const dirName = String(result.outDir || '').replace(/^evidence\//, '');
  assert.equal(/^[A-Za-z0-9._-]+$/.test(dirName), true);
  const dirPath = path.join(EVIDENCE, dirName);
  cleanupOwnDir(dirPath, [result.files.state, result.files.markdown, result.files.json]);
}

function wait(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function waitFor(fn, timeoutMs = 8000, intervalMs = 30) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const v = fn();
    if (v) return v;
    await wait(intervalMs);
  }
  throw new Error('等待条件超时');
}

function readState(filePath) {
  const parsed = core.parseW09StateText(fs.readFileSync(filePath, 'utf8'));
  assert.equal(parsed.ok, true, JSON.stringify(parsed.errors || []));
  return parsed.state;
}

test('W09 CLI：参数与模式边界错误均为脱敏退出码 1，不创建锁/输出/半成品', () => {
  const help = runCli(['--help']);
  assert.equal(help.status, 0);
  assert.match(help.stdout, /W09/);
  assert.match(help.stdout, /退出码/);
  const taskId = 'w09cliarg-' + stamp;
  const badCases = [
    ['--unknown-flag'],
    ['--mode', 'bogus'],
    ['--runs', '2', '--out-dir', 'evidence/w09-cli-bad-1-' + stamp],
    ['--runs', '0'],
    ['--runs', '9'],
    ['--interval-ms', '50'],
    ['--timeout-ms', '499'],
    ['--retests', '3'],
    ['--baseline-sha', '1234'],
    ['--baseline-sha', 'g'.repeat(40)],
    ['--mode', 'synthetic', '--baseline-sha', '1'.repeat(40)],
    ['--mode', 'replay', '--state', 'data/w09-synthetic-patrol-state.json', '--baseline-sha', '1'.repeat(40)],
    ['--date', '2026-02-30'],
    ['--mode', 'replay'],
    ['--mode', 'replay', '--archive', 'a', '--state', 'b'],
    ['--mode', 'synthetic', '--from', 'data/w09-synthetic-patrol-state.json'],
    ['--mode', 'synthetic', '--runs', '2'],
    ['--mode', 'real', '--archive', 'data/w08-synthetic-history.json'],
    ['--task-id', 'Bad_ID'],
    ['--mode', 'synthetic', '--retests', '1']
  ];
  for (const args of badCases) {
    const res = runCli(args, 10000);
    assert.equal(res.status, 1, 'expected exit 1 for ' + args.join(' ') + ' got ' + res.status);
    assert.equal(res.stdout, '', 'error must not print machine JSON for ' + args.join(' '));
    assert.match(res.stderr, /^W09 巡检告警操作失败：/);
    assert.equal(res.stderr.includes('SENTINEL'), false);
  }
  assert.equal(fs.existsSync(path.join(EVIDENCE, '.w09-patrol-lock-' + taskId + '.json')), false);
});

test('W09 CLI：真实短间隔三轮 W07 白名单巡检、真实 Git 版本/基线/报告/权限/脱敏与清理', () => {
  const taskId = 'w09clireal-' + stamp;
  const outDir = 'evidence/w09-cli-real-' + stamp;
  const started = Date.now();
  const res = runCli(['--runs', '3', '--interval-ms', '300', '--retests', '0', '--out-dir', outDir, '--task-id', taskId]);
  const elapsed = Date.now() - started;
  assert.equal(res.status, 0, res.stderr);
  assert.equal(res.stderr, '');
  assert.equal(elapsed >= 550, true, 'three-run patrol should wait two explicit intervals, elapsed=' + elapsed);
  const result = parseOut(res);
  assert.equal(result.ok, true);
  assert.equal(result.mode, 'real');
  assert.equal(result.synthetic, false);
  assert.equal(result.executed, true);
  assert.equal(result.attention, false);
  assert.equal(result.exitCode, 0);
  assert.equal(result.day, result.day);
  assert.equal(result.timezone, 'UTC');
  assert.equal(result.executedPrimaryRuns, 3);
  assert.equal(result.executedRetestRuns, 0);
  assert.equal(result.baseline.status, 'fixed');
  assert.equal(result.baseline.sampleRuns, 3);
  assert.equal(['V', 'T', 'D', 'W'].every((l) => result.knownGaps.includes(l)), true);
  // 真实 Git 版本应从当前工作树只读查询得到，不伪造。
  const actualHead = execFileSync('git', ['-C', path.resolve(ROOT, '..', '..'), 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  const actualDirty = execFileSync('git', ['-C', path.resolve(ROOT, '..', '..'), 'status', '--porcelain', '--untracked-files=normal'], { encoding: 'utf8' }).length > 0;
  assert.equal(/^[0-9a-f]{40}$/.test(actualHead), true);
  assert.equal(result.version.gitCommit, actualHead);
  assert.equal(result.version.gitDirty, actualDirty);
  assert.equal(result.version.source, 'git-worktree');
  assert.equal(result.asOfMode, 'utc-day-end');
  assert.equal(result.historyRestorable, true);
  assert.deepEqual(Array.from(result.historyRestoreIssues), []);
  assert.equal(result.unrestorableAlertCount, 0);
  assert.match(result.stateSnapshotNote, /完整当前状态快照/);
  assert.equal(result.comparisonCommits.crossCommit, false);
  assert.equal(result.comparisonCommits.baseline.gitCommit, actualHead);
  assert.equal(result.comparisonCommits.runs.some((r) => r.gitCommit === actualHead), true);
  assert.equal(result.versions.some((v) => v.gitCommit === actualHead && v.gitDirty === actualDirty), true);
  const dirPath = path.join(EVIDENCE, 'w09-cli-real-' + stamp);
  assert.equal(fs.statSync(dirPath).mode & 0o777, 0o700);
  for (const name of [result.files.state, result.files.markdown, result.files.json]) {
    const p = path.join(dirPath, name);
    assert.equal(fs.existsSync(p), true);
    assert.equal(fs.statSync(p).mode & 0o777, 0o600);
  }
  assert.equal(result.files.state, 'w09-patrol-state.redacted.json');
  assert.equal(result.files.json, 'w09-daily-' + result.day + '.redacted.json');
  assert.equal(result.files.markdown, 'w09-daily-' + result.day + '.redacted.md');
  const statePath = path.join(dirPath, result.files.state);
  const markdownPath = path.join(dirPath, result.files.markdown);
  const jsonPath = path.join(dirPath, result.files.json);
  const actualStateBytes = fs.statSync(statePath).size;
  const actualMarkdownBytes = fs.statSync(markdownPath).size;
  const actualJsonBytes = fs.statSync(jsonPath).size;
  assert.equal(actualStateBytes, result.fileBytes.state);
  assert.equal(actualMarkdownBytes, result.fileBytes.markdown);
  assert.equal(actualJsonBytes, result.fileBytes.json);
  assert.equal(actualStateBytes <= core.W09_MAX_STATE_BYTES, true, 'state file actual bytes exceed 2 MiB');
  assert.equal(actualJsonBytes <= core.W09_MAX_REPORT_BYTES, true, 'report json actual bytes exceed 6 MiB');
  assert.equal(actualMarkdownBytes <= core.W09_MAX_REPORT_BYTES, true, 'report markdown actual bytes exceed 6 MiB');
  assert.equal(result.fileBytes.state, Buffer.byteLength(fs.readFileSync(statePath, 'utf8'), 'utf8'));
  assert.equal(result.fileBytes.json, Buffer.byteLength(fs.readFileSync(jsonPath, 'utf8'), 'utf8'));
  const stateText = fs.readFileSync(statePath, 'utf8');
  const state = readState(statePath);
  assert.equal(state.runs.length, 3);
  assert.equal(state.runs.every((r) => r.kind === 'initial' && r.executed === true && r.synthetic === false), true);
  assert.equal(state.runs.every((r) => r.version.gitCommit === actualHead && r.version.gitDirty === actualDirty), true);
  assert.equal(state.runs.every((r) => r.collectionQuality.status === 'passed'), true);
  assert.equal(state.baseline.status, 'fixed');
  assert.equal(state.alerts.length, 0);
  assert.equal(state.archive.projectSummary, null);
  assert.equal(state.archive.targetCommit, null);
  assert.equal(stateText.length <= core.W09_MAX_STATE_BYTES, true);
  for (const leak of ['/Volumes/', 'evidence/w09-cli-real', 'scripts/', 'w09-patrol-state.redacted.json']) {
    assert.equal(stateText.includes(leak), false, 'state leaked raw/path content: ' + leak);
  }
  const reportText = fs.readFileSync(jsonPath, 'utf8');
  const parsedReport = core.parseW09DailyReportText(reportText);
  assert.equal(parsedReport.ok, true, JSON.stringify(parsedReport.errors || []));
  const report = parsedReport.report;
  assert.equal(report.day, result.day);
  assert.equal(report.runs.length, 3);
  assert.equal(report.runs.every((r) => r.executed === true && r.synthetic === false), true);
  assert.equal(report.runs.every((r) => r.executionLabel.includes('真实 W07')), true);
  assert.equal(report.sourceLabel.includes('真实执行'), true);
  assert.equal(report.stateFingerprint, core.w09BuildDailyReport(state, result.day).report.stateFingerprint);
  assert.equal(reportText.length <= core.W09_MAX_REPORT_BYTES, true);
  assert.equal(reportText.includes('/Volumes/'), false);
  const markdown = fs.readFileSync(path.join(dirPath, result.files.markdown), 'utf8');
  assert.match(markdown, /UTC/);
  assert.match(markdown, /数据缺口/);
  assert.match(markdown, /固定基线/);
  assert.equal(fs.existsSync(path.join(EVIDENCE, '.w09-patrol-lock-' + taskId + '.json')), false);
  assert.equal(fs.readdirSync(EVIDENCE).some((n) => n.startsWith('.w09-tmp-')), false);
  cleanupCliOutput(result);
});

test('W09 CLI：--from 延续跨批状态、离线回放状态/合成档案与合成演示隔离及幂等回读', () => {
  const taskId = 'w09clicont-' + stamp;
  const r1 = runCli(['--runs', '1', '--retests', '0', '--out-dir', 'evidence/w09-cli-cont-a-' + stamp, '--task-id', taskId]);
  assert.equal(r1.status, 0, r1.stderr);
  const res1 = parseOut(r1);
  const path1 = path.join(EVIDENCE, 'w09-cli-cont-a-' + stamp, res1.files.state);
  const state1 = readState(path1);
  const r2 = runCli(['--runs', '1', '--retests', '0', '--from', path1, '--out-dir', 'evidence/w09-cli-cont-b-' + stamp, '--task-id', taskId]);
  assert.equal(r2.status, 0, r2.stderr);
  const res2 = parseOut(r2);
  const path2 = path.join(EVIDENCE, 'w09-cli-cont-b-' + stamp, res2.files.state);
  const state2 = readState(path2);
  assert.equal(state2.runs.length, 2);
  assert.equal(state2.baseline.status, 'collecting');
  assert.equal(state2.baseline.runKeys.length, 2);
  assert.equal(state2.baseline.referenceRunKey, state1.baseline.referenceRunKey);
  assert.equal(state2.baseline.version.gitCommit, actualGitHead());
  // 回放既有 W09 状态：不执行、输出新目录、状态与指纹一致、可回读。
  const r3 = runCli(['--mode', 'replay', '--state', path2, '--out-dir', 'evidence/w09-cli-cont-c-' + stamp, '--task-id', taskId]);
  assert.equal(r3.status, 0, r3.stderr);
  const res3 = parseOut(r3);
  assert.equal(res3.mode, 'replay');
  assert.equal(res3.executed, false);
  assert.equal(res3.synthetic, false);
  assert.equal(res3.attention, false);
  const state3 = readState(path.join(EVIDENCE, 'w09-cli-cont-c-' + stamp, res3.files.state));
  assert.equal(core.w09SerializeState(state3), core.w09SerializeState(state2));
  const report3 = core.parseW09DailyReportText(fs.readFileSync(path.join(EVIDENCE, 'w09-cli-cont-c-' + stamp, res3.files.json), 'utf8'));
  assert.equal(report3.ok, true);
  assert.equal(report3.report.day, res3.day);
  assert.equal(report3.report.stateFingerprint, core.w09BuildDailyReport(state2, res2.day).report.stateFingerprint);
  // 合成演示模式：模拟复验非实际执行，输出与样例一致；不冒充真实。
  const r4 = runCli(['--mode', 'synthetic', '--out-dir', 'evidence/w09-cli-synth-' + stamp, '--task-id', taskId]);
  assert.equal(r4.status, 0, r4.stderr);
  const res4 = parseOut(r4);
  assert.equal(res4.mode, 'synthetic');
  assert.equal(res4.synthetic, true);
  assert.equal(res4.executed, false);
  assert.equal(res4.attention, false);
  assert.equal(res4.exitCode, 0);
  assert.equal(res4.demoFollowUpCount, 5);
  const synthDir = path.join(EVIDENCE, 'w09-cli-synth-' + stamp);
  const synthText = fs.readFileSync(path.join(synthDir, res4.files.state), 'utf8');
  assert.equal(synthText, fs.readFileSync(path.join(ROOT, 'data', 'w09-synthetic-patrol-state.json'), 'utf8'));
  const synthState = readState(path.join(synthDir, res4.files.state));
  assert.equal(synthState.alerts.every((a) => a.demo && a.excludedFromReal), true);
  const synthReport = core.parseW09DailyReportText(fs.readFileSync(path.join(synthDir, res4.files.json), 'utf8'));
  assert.equal(synthReport.ok, true);
  assert.equal(synthReport.report.synthetic, true);
  assert.equal(synthReport.report.runs.every((r) => r.synthetic === true && r.executed === false), true);
  assert.equal(synthReport.report.retestsOnDay.every((r) => r.executed === false && r.execution === 'simulated-demo'), true);
  // 离线回放合成 W08 档案：保持 synthetic/excludedFromReal，不实际执行。
  const r5 = runCli(['--mode', 'replay', '--archive', path.join('data', 'w08-synthetic-history.json'), '--out-dir', 'evidence/w09-cli-replay-syn-' + stamp, '--task-id', taskId]);
  assert.equal(r5.status, 0, r5.stderr);
  const res5 = parseOut(r5);
  assert.equal(res5.mode, 'replay');
  assert.equal(res5.synthetic, true);
  assert.equal(res5.executed, false);
  assert.equal(res5.attention, false);
  assert.equal(res5.replayProcessedRounds, 4);
  const replayState = readState(path.join(EVIDENCE, 'w09-cli-replay-syn-' + stamp, res5.files.state));
  assert.equal(replayState.synthetic, true);
  assert.equal(replayState.runs.every((r) => r.kind === 'replay' && r.executed === false && r.synthetic === true), true);
  assert.equal(replayState.alerts.every((a) => a.demo === true && a.excludedFromReal === true), true);
  // 重复回放同一档案到新输出目录：同样结果（离线回放幂等由状态/核心校验，重复相同输入不重复计数）。
  const r6 = runCli(['--mode', 'replay', '--archive', path.join('data', 'w08-synthetic-history.json'), '--out-dir', 'evidence/w09-cli-replay-syn2-' + stamp, '--task-id', taskId]);
  assert.equal(r6.status, 0, r6.stderr);
  const res6 = parseOut(r6);
  const replayState2 = readState(path.join(EVIDENCE, 'w09-cli-replay-syn2-' + stamp, res6.files.state));
  assert.equal(core.w09SerializeState(replayState2), core.w09SerializeState(replayState));
  // 合成演示按指定历史 UTC 日输出：展示/汇总/复验/证据按日末快照截止，内嵌 state 明确保留为完整快照。
  const r4b = runCli(['--mode', 'synthetic', '--date', '2026-12-18', '--out-dir', 'evidence/w09-cli-synth18-' + stamp, '--task-id', taskId]);
  assert.equal(r4b.status, 0, r4b.stderr);
  const res4b = parseOut(r4b);
  assert.equal(res4b.day, '2026-12-18');
  assert.equal(res4b.asOfCutoff, '2026-12-18T23:59:59.999Z');
  assert.equal(res4b.summary.alertsTotal, 4);
  assert.equal(res4b.summary.followUpCount, 4);
  assert.equal(res4b.summary.dayRetestCount, 4);
  assert.equal(res4b.summary.dayRecoveredCount, 0);
  assert.equal(res4b.summary.dayRecurrenceCount, 0);
  assert.equal(res4b.currentFollowUpAlerts, 4);
  assert.equal(res4b.historyRestorable, true);
  assert.equal(res4b.fileBytes.json, fs.statSync(path.join(EVIDENCE, 'w09-cli-synth18-' + stamp, res4b.files.json)).size);
  const synth18Text = fs.readFileSync(path.join(EVIDENCE, 'w09-cli-synth18-' + stamp, res4b.files.json), 'utf8');
  const synth18 = core.parseW09DailyReportText(synth18Text);
  assert.equal(synth18.ok, true, JSON.stringify(synth18.errors || []));
  assert.equal(synth18.report.alerts.length, 4);
  assert.equal(synth18.report.retestsOnDay.length, 4);
  assert.equal(synth18.report.historyRestorable, true);
  assert.equal(synth18.report.state.runs.length, 9);
  assert.equal(synth18.report.state.alerts.length, 8);
  const synth18Md = fs.readFileSync(path.join(EVIDENCE, 'w09-cli-synth18-' + stamp, res4b.files.markdown), 'utf8');
  assert.equal(synth18Md.includes('2026-12-19'), false);
  assert.equal(synth18Md.includes('完整状态快照'), true);
  cleanupCliOutput(res1); cleanupCliOutput(res2); cleanupCliOutput(res3); cleanupCliOutput(res4); cleanupCliOutput(res4b); cleanupCliOutput(res5); cleanupCliOutput(res6);
});

test('W09 CLI：--baseline-sha 跨干净提交授权、脏树/未知/不匹配拒绝、每轮前后 Git 变动安全停止与字节回读', () => {
  const fakeDir = path.join(EVIDENCE, '.w09-cli-fakegit-' + stamp);
  const counter = path.join(fakeDir, 'counter');
  const script = path.join(fakeDir, 'git');
  const FAKE_A = 'a'.repeat(40);
  const FAKE_B = 'b'.repeat(40);
  fs.mkdirSync(fakeDir, { recursive: true, mode: 0o700 });
  fs.writeFileSync(script, [
    '#!/bin/sh',
    'count_file="$W09_FAKE_GIT_COUNTER"',
    'count=0',
    'if [ -n "$count_file" ] && [ -f "$count_file" ]; then count=$(cat "$count_file"); fi',
    'count=$((count + 1))',
    'if [ -n "$count_file" ]; then echo "$count" > "$count_file"; fi',
    'if [ "${W09_FAKE_GIT_UNKNOWN:-0}" = "1" ]; then exit 1; fi',
    'commit="$W09_FAKE_GIT_COMMIT"',
    'status="$W09_FAKE_GIT_STATUS"',
    'if [ -n "$W09_FAKE_GIT_SWITCH_AFTER" ] && [ "$count" -gt "$W09_FAKE_GIT_SWITCH_AFTER" ]; then',
    '  commit="$W09_FAKE_GIT_COMMIT_AFTER"',
    '  status="$W09_FAKE_GIT_STATUS_AFTER"',
    'fi',
    'case "$*" in',
    '  *rev-parse*) printf \'%s\\n\' "$commit" ;;',
    '  *status*) printf \'%s\' "$status" ;;',
    '  *) exit 97 ;;',
    'esac'
  ].join('\n') + '\n', { mode: 0o755 });
  const baseEnv = Object.assign({}, process.env, {
    PATH: fakeDir + path.delimiter + (process.env.PATH || ''),
    W09_FAKE_GIT_COUNTER: counter
  });
  const cleanupDirs = [];
  const primaryLines = ['A', 'R', 'H', 'iOS'];
  const hash64Pattern = /^[0-9a-f]{64}$/;
  const allowedReportGapCodes = ['baseline-collecting', 'cross-commit-baseline'];
  const allowedPrimaryLineGaps = ['scope-limited', 'w-side-asset-check', 'resource-unavailable'];
  const jsonClone = (value) => JSON.parse(JSON.stringify(value));

  function assertPrimaryArchiveCoverage(round, label) {
    assert.equal(round.sourceType, 'redacted-local', label + ' 必须为真实脱敏本地轮次');
    for (const lineCode of primaryLines) {
      const matching = round.lines.filter((line) => line.line === lineCode);
      assert.equal(matching.length, 1, label + ' 主覆盖线 ' + lineCode + ' 必须恰好一条');
      const line = matching[0];
      assert.equal(line.sourceType, 'redacted-local', label + ' ' + lineCode + ' 非真实本地测试');
      assert.equal(line.status, 'passed', label + ' ' + lineCode + ' 未真实通过');
      assert.equal(line.cause, 'none', label + ' ' + lineCode + ' 存在失败/缺测原因');
      assert.equal(Array.isArray(line.tests) && line.tests.length > 0, true, label + ' ' + lineCode + ' 无实际测试记录');
      assert.equal(line.counts.total, line.tests.length, label + ' ' + lineCode + ' 测试计数不一致');
      assert.equal(line.counts.passed, line.tests.length, label + ' ' + lineCode + ' 通过计数不一致');
      assert.equal(line.counts.failed, 0, label + ' ' + lineCode + ' 存在失败计数');
      assert.equal(line.counts.skipped, 0, label + ' ' + lineCode + ' 存在跳过计数');
      for (const test of line.tests) {
        assert.equal(test.status, 'passed', label + ' ' + lineCode + ' 存在未真实通过测试');
        assert.equal(test.failureRef, null, label + ' ' + lineCode + ' 存在失败引用');
        assert.equal(test.logRef, null, label + ' ' + lineCode + ' 存在日志引用');
        assert.match(test.testKey, hash64Pattern, label + ' ' + lineCode + ' 测试键无效');
        assert.equal(Number.isFinite(test.durationMs) && test.durationMs > 0, true, label + ' ' + lineCode + ' 实际耗时无效');
      }
      for (const gap of line.gaps || []) {
        assert.equal(allowedPrimaryLineGaps.includes(gap), true, label + ' ' + lineCode + ' 存在阻断/不相容/覆盖缺口: ' + gap);
      }
    }
  }

  function computeExpectedSummary(alerts, report, runB) {
    const followUpCount = alerts.filter((alert) => alert.requiresFollowUp === true).length;
    const newOnDay = alerts.filter((alert) => alert.firstSeenAt === runB.generatedAt && alert.firstSeenDay === runB.day).length;
    let stateTotalOccurrences = 0;
    let stateMergedOccurrences = 0;
    for (const alert of alerts) {
      stateTotalOccurrences += alert.occurrences;
      stateMergedOccurrences += Math.max(0, alert.occurrences - 1);
    }
    return {
      alertsTotal: alerts.length,
      followUpCount,
      activeAlertsCount: followUpCount,
      dayNewAlertCount: newOnDay,
      dayMergedObservationCount: 0,
      dayAlertsTouchedCount: newOnDay,
      dayRecoveredCount: 0,
      dayRecurrenceCount: 0,
      dayCoverageMissingCount: alerts.filter((alert) => alert.type === 'coverage_missing' && alert.status === 'coverage_missing').length,
      dayRetestCount: 0,
      dayRetestStillAnomalous: 0,
      dayRetestNotReproduced: 0,
      dayRetestInconclusive: 0,
      dayRetestIncompatible: 0,
      pendingCount: alerts.filter((alert) => alert.status === 'pending').length,
      persistentCount: alerts.filter((alert) => alert.status === 'persistent').length,
      recoveredCount: alerts.filter((alert) => alert.status === 'recovered').length,
      recurrenceCount: alerts.filter((alert) => alert.status === 'recurrence').length,
      coverageMissingCount: alerts.filter((alert) => alert.status === 'coverage_missing').length,
      confirmedRegressionCount: alerts.filter((alert) => alert.confirmedRegression === true).length,
      pendingUnconfirmedCount: alerts.filter((alert) => (alert.type === 'failure' || alert.type === 'slowdown') && alert.status === 'pending').length,
      transientNoiseRecoveredCount: alerts.filter((alert) => alert.transientNoise === true).length,
      blockedAlertCount: alerts.filter((alert) => alert.status !== 'recovered' && alert.blockedByGap === true).length,
      stateTotalOccurrences,
      stateMergedOccurrences,
      stateFollowUpAlerts: followUpCount,
      stateAlertsTotal: alerts.length
    };
  }

  function assertLegalPendingSlowdownAlert(alert, context, label) {
    assert.equal(primaryLines.includes(alert.line), true, label + ' 线别非法');
    assert.equal(alert.type, 'slowdown', label + ' 仅允许未确认性能抖动（slowdown）告警');
    assert.equal(alert.status, 'pending', label + ' 仅允许待确认（pending）性能抖动告警');
    assert.equal(alert.confirmationCount, 1, label + ' 抖动告警确认次数必须为 1');
    assert.equal(alert.confirmed, false, label + ' 抖动告警不得确认回归');
    assert.equal(alert.occurrences, 1, label + ' 抖动告警只能来自当前单轮观测');
    assert.equal(alert.recurrenceCount, 0, label + ' 抖动告警不得为复发');
    assert.equal(alert.transientNoise, false, label + ' 抖动告警不得为已忽略噪声');
    assert.equal(alert.requiresFollowUp, true, label + ' 抖动告警必须标记待跟进');
    assert.equal(alert.recoveredAt, null, label + ' 抖动告警不得带恢复时间');
    assert.equal(alert.recoveredDay, null, label + ' 抖动告警不得带恢复日期');
    assert.equal(alert.recoveredRunKey, null, label + ' 抖动告警不得带恢复轮次');
    assert.equal(alert.classification, 'slowdown', label + ' 抖动告警分类必须为 slowdown');
    assert.equal(alert.currentState, 'passed', label + ' 抖动告警当前测试必须真实通过');
    assert.equal(alert.blockedByGap, false, label + ' 抖动告警不得被缺口阻塞');
    assert.equal(alert.lastGapReason, null, label + ' 抖动告警不得带缺口阻塞原因');
    assert.equal(alert.demo, false, label + ' 抖动告警不得为合成演示');
    assert.equal(alert.excludedFromReal, false, label + ' 抖动告警不得标记排除真实');
    if (alert.confirmedRegression !== undefined) assert.equal(alert.confirmedRegression, false, label + ' 抖动告警不得计为确认回归');
    if (typeof alert.isFollowUp === 'boolean') assert.equal(alert.isFollowUp, true, label + ' 抖动告警跟进标记不一致');
    assert.equal(alert.firstSeenAt, context.runB.generatedAt, label + ' 抖动告警首见时间必须为当前轮次');
    assert.equal(alert.lastSeenAt, context.runB.generatedAt, label + ' 抖动告警末见时间必须为当前轮次');
    assert.equal(alert.updatedAt, context.runB.generatedAt, label + ' 抖动告警更新时间必须为当前轮次');
    assert.equal(alert.firstSeenDay, context.runB.day, label + ' 抖动告警首见日期必须为当前轮次');
    assert.equal(alert.lastSeenDay, context.runB.day, label + ' 抖动告警末见日期必须为当前轮次');
    assert.equal(alert.updatedDay, context.runB.day, label + ' 抖动告警更新日期必须为当前轮次');
    assert.equal(Array.isArray(alert.retests) && alert.retests.length === 0, true, label + ' 抖动告警不得包含复验记录');
    assert.equal(alert.retestSummary.total, 0, label + ' 抖动告警复验摘要必须为空');
    assert.equal(alert.retestSummary.stillAnomalous, 0, label + ' 抖动告警复验摘要必须为空');
    assert.equal(alert.retestSummary.notReproduced, 0, label + ' 抖动告警复验摘要必须为空');
    assert.equal(alert.retestSummary.inconclusive, 0, label + ' 抖动告警复验摘要必须为空');
    assert.equal(alert.retestSummary.incompatible, 0, label + ' 抖动告警复验摘要必须为空');
    assert.equal(/^告警-(?:A|R|H|iOS)-[0-9A-F]{8}$/.test(alert.alertId), true, label + ' 告警编号非法');
    assert.match(alert.identityKey, hash64Pattern, label + ' 告警身份键非法');
    assert.match(alert.targetKey, hash64Pattern, label + ' 告警目标键非法');
    assert.match(alert.testKey, hash64Pattern, label + ' 告警测试键非法');
    assert.equal(typeof alert.targetAlias === 'string' && alert.targetAlias.length > 0, true, label + ' 告警目标别名缺失');
    assert.equal(typeof alert.testAlias === 'string' && alert.testAlias.length > 0, true, label + ' 告警测试别名缺失');
    const line = context.roundB.lines.find((item) => item.line === alert.line);
    assert.ok(line, label + ' 告警线别不存在于当前真实轮次');
    const test = line.tests.find((item) => item.testKey === alert.testKey);
    assert.ok(test, label + ' 告警测试不存在于当前真实轮次');
    assert.equal(alert.targetKey, line.targetKey, label + ' 告警目标键与真实轮次不一致');
    assert.equal(alert.targetAlias, line.targetAlias, label + ' 告警目标别名与真实轮次不一致');
    assert.equal(alert.testAlias, test.testAlias, label + ' 告警测试别名与真实轮次不一致');
    assert.equal(test.status, 'passed', label + ' 抖动告警测试必须真实通过');
    assert.equal(Array.isArray(alert.evidenceRefs) && alert.evidenceRefs.length === 1, true, label + ' 抖动告警必须恰有一条初判证据引用');
    const ref = alert.evidenceRefs[0];
    assert.equal(ref.roundKey, context.runB.roundKey, label + ' 告警证据轮次与当前轮次不一致');
    assert.equal(ref.day, context.runB.day, label + ' 告警证据日期与当前轮次不一致');
    assert.equal(ref.role, 'initial', label + ' 抖动告警证据角色必须为 initial');
    assert.equal(ref.line, alert.line, label + ' 告警证据线别不一致');
    assert.equal(ref.targetAlias, alert.targetAlias, label + ' 告警证据目标别名不一致');
    assert.equal(ref.testAlias, alert.testAlias, label + ' 告警证据测试别名不一致');
    assert.equal(ref.sourceHash, context.runB.sourceHash, label + ' 告警证据源哈希与当前轮次不一致');
    assert.equal(ref.state, 'passed', label + ' 抖动告警证据状态必须为通过');
    assert.equal(ref.failureRef, null, label + ' 抖动告警不得含失败引用');
    assert.equal(ref.logRef, null, label + ' 抖动告警不得含日志引用');
    const initial = alert.initialJudgement;
    assert.ok(initial, label + ' 抖动告警缺少初判');
    assert.equal(initial.roundKey, context.runB.roundKey, label + ' 抖动初判轮次不一致');
    assert.equal(initial.day, context.runB.day, label + ' 抖动初判日期不一致');
    assert.equal(initial.at, context.runB.generatedAt, label + ' 抖动初判时间不一致');
    assert.equal(initial.execution, 'actual-w07', label + ' 抖动初判必须来自真实 W07 执行');
    assert.equal(initial.executed, true, label + ' 抖动初判必须真实执行');
    assert.equal(initial.synthetic, false, label + ' 抖动初判不得为合成');
    assert.equal(initial.category, 'slowdown', label + ' 抖动初判分类必须为 slowdown');
    assert.equal(initial.state, 'passed', label + ' 抖动初判测试状态必须为通过');
    assert.equal(Array.isArray(initial.reasonCodes) && initial.reasonCodes.length === 2 && initial.reasonCodes.includes('slowdown-threshold') && initial.reasonCodes.includes('relative-absolute'), true, label + ' 抖动初判原因码必须为双阈值变慢');
    assert.equal(initial.thresholdPct, context.report.rules.slowdownPct, label + ' 抖动初判相对阈值与报告规则不一致');
    assert.equal(initial.thresholdAbsMs, context.report.rules.slowdownAbsMs, label + ' 抖动初判绝对阈值与报告规则不一致');
    const baselineRounds = context.state.baseline.runKeys.map((key) => context.state.archive.rounds.find((round) => round.roundKey === key));
    assert.equal(baselineRounds.every(Boolean), true, label + ' 固定基线归档缺失');
    const samples = [];
    for (const baselineRound of baselineRounds) {
      const baselineLine = baselineRound.lines.find((item) => item.line === alert.line);
      assert.ok(baselineLine, label + ' 固定基线缺少告警线别');
      const baselineTest = baselineLine.tests.find((item) => item.testKey === alert.testKey);
      assert.ok(baselineTest, label + ' 固定基线缺少告警测试');
      assert.equal(baselineTest.status, 'passed', label + ' 固定基线测试未通过');
      assert.equal(Number.isFinite(baselineTest.durationMs) && baselineTest.durationMs > 0, true, label + ' 固定基线耗时无效');
      samples.push(baselineTest.durationMs);
    }
    samples.sort((a, b) => a - b);
    const mid = Math.floor(samples.length / 2);
    const median = samples.length % 2 === 1 ? samples[mid] : (samples[mid - 1] + samples[mid]) / 2;
    assert.equal(samples.length >= context.report.rules.minBaselineSamples, true, label + ' 固定基线样本不足');
    assert.equal(initial.baselineSamples, samples.length, label + ' 抖动初判基线样本数与真实归档不一致');
    assert.equal(initial.baselineMedianMs, median, label + ' 抖动初判基线中位数与真实归档不一致');
    assert.equal(initial.durationMs, test.durationMs, label + ' 抖动初判耗时与真实测试耗时不符');
    const delta = initial.durationMs - median;
    const pct = (delta / median) * 100;
    assert.equal(delta > 0 && delta >= context.report.rules.slowdownAbsMs - 1e-9 && pct >= context.report.rules.slowdownPct - 1e-9, true, label + ' 告警不满足性能抖动阈值，不能以非零退出码放行');
  }

  function assertCrossBaselineOutcome(rawOutcome) {
    const outcome = jsonClone(rawOutcome);
    const { run, result, state, report, expected, dirPath, checkFiles } = outcome;
    assert.equal(run.signal, null, '跨提交执行不得被信号终止');
    assert.equal(run.stderr, '', '跨提交允许退出码 0 或合法抖动 2，但不得有错误输出');
    assert.equal(run.status === 0 || run.status === 2, true, '仅允许退出码 0 或合法性能抖动导致的 2，实际 ' + run.status);
    assert.ok(expected && expected.A && expected.B, '缺少跨提交版本期望');
    if (checkFiles !== false) {
      const absDir = path.resolve(dirPath);
      assert.equal(fs.statSync(absDir).mode & 0o777, 0o700, '跨提交输出目录权限必须为 700');
      const expectedFiles = [result.files.state, result.files.markdown, result.files.json].slice().sort();
      assert.deepEqual(fs.readdirSync(absDir).sort(), expectedFiles, '跨提交产物文件列表异常');
      for (const name of expectedFiles) {
        const st = fs.statSync(path.join(absDir, name));
        assert.equal(st.isFile(), true, '跨提交产物必须是普通文件');
        assert.equal(st.mode & 0o777, 0o600, '跨提交产物权限必须为 600');
        assert.equal(st.size > 0, true, '跨提交产物不得为空');
      }
      const expectedOut = path.relative(ROOT, absDir).split(path.sep).join('/');
      assert.equal(result.outDir, expectedOut, 'CLI outDir 与实际产物目录不一致');
    }
    assert.equal(result.ok, true, '跨提交结果必须 ok');
    assert.equal(result.command, 'patrol', '跨提交结果命令异常');
    assert.equal(result.mode, 'real', '跨提交结果必须为真实模式');
    assert.equal(result.executed, true, '跨提交结果必须真实执行');
    assert.equal(result.synthetic, false, '跨提交结果不得为合成');
    assert.equal(result.executedPrimaryRuns, 1, '跨提交本次必须真实执行 1 个主轮次');
    assert.equal(result.executedRetestRuns, 0, '跨提交本次不得执行复验');
    assert.equal(result.retestsRequestedMax, 0, '跨提交本次不得请求复验');
    assert.equal(result.version.source, 'git-worktree', '跨提交结果版本来源必须为 git-worktree');
    assert.equal(result.version.gitAvailable, true, '跨提交结果版本必须可用');
    assert.equal(result.version.gitCommit, expected.B, '跨提交结果版本提交必须为目标 B');
    assert.equal(result.version.gitDirty, false, '跨提交结果版本必须干净');
    assert.equal(state.synthetic, false, '跨提交状态不得为合成');
    assert.equal(state.baseline.status, 'fixed', '跨提交基线必须已固定');
    assert.equal(Array.isArray(state.baseline.runKeys) && state.baseline.runKeys.length === 3, true, '跨提交固定基线必须含 3 轮');
    assert.equal(state.baseline.version.source, 'git-worktree', '跨提交固定基线版本来源必须为 git-worktree');
    assert.equal(state.baseline.version.gitAvailable, true, '跨提交固定基线版本必须可用');
    assert.equal(state.baseline.version.gitCommit, expected.A, '跨提交固定基线提交必须为 A');
    assert.equal(state.baseline.version.gitDirty, false, '跨提交固定基线版本必须干净');
    assert.equal(state.runs.length, 4, '跨提交状态必须包含 A 基线 3 轮 + B 目标 1 轮');
    assert.equal(state.archive.rounds.length, state.runs.length, '跨提交归档轮次必须与状态轮次一致');
    const runB = state.runs[state.runs.length - 1];
    assert.equal(state.baseline.runKeys.includes(runB.roundKey), false, '最后轮次必须为非基线目标轮次');
    assert.equal(runB.kind, 'initial', '目标 B 轮次必须为初始主轮次');
    assert.equal(runB.executed, true, '目标 B 轮次必须真实执行');
    assert.equal(runB.synthetic, false, '目标 B 轮次不得为合成');
    assert.equal(runB.collectionQuality.status, 'passed', '目标 B 轮次采集质量必须通过');
    assert.equal(runB.collectionQuality.passed, true, '目标 B 轮次采集质量必须通过');
    assert.equal(Array.isArray(runB.collectionQuality.issues) && runB.collectionQuality.issues.length === 0, true, '目标 B 轮次采集质量不得有缺口');
    assert.equal(runB.version.source, 'git-worktree', '目标 B 轮次版本来源必须为 git-worktree');
    assert.equal(runB.version.gitAvailable, true, '目标 B 轮次版本必须可用');
    assert.equal(runB.version.gitCommit, expected.B, '目标 B 轮次提交必须为 B');
    assert.equal(runB.version.gitDirty, false, '目标 B 轮次版本必须干净');
    assert.equal(JSON.stringify(runB.gaps), JSON.stringify(['cross-commit-baseline']), '目标 B 轮次只允许显式跨提交比较缺口，不得含其他阻断/不相容缺口');
    for (const run of state.runs) {
      assert.equal(run.synthetic, false, '跨提交所有轮次不得为合成');
      assert.equal(run.executed, true, '跨提交所有轮次必须真实执行');
      assert.equal(run.collectionQuality.status, 'passed', '跨提交所有轮次采集质量必须通过');
      assert.equal(run.collectionQuality.passed, true, '跨提交所有轮次采集质量必须通过');
      assert.equal(Array.isArray(run.collectionQuality.issues) && run.collectionQuality.issues.length === 0, true, '跨提交轮次采集质量不得有缺口');
      assert.equal(run.version.source, 'git-worktree', '跨提交所有轮次版本来源必须为 git-worktree');
      assert.equal(run.version.gitAvailable, true, '跨提交所有轮次版本必须可用');
      assert.equal(run.version.gitDirty, false, '跨提交所有轮次版本必须干净');
      const isBaseline = state.baseline.runKeys.includes(run.roundKey);
      if (isBaseline) {
        assert.equal(run.version.gitCommit, expected.A, '基线轮次提交必须为 A');
        assert.equal(run.kind, 'initial', '基线轮次必须为初始主轮次');
        assert.equal((run.gaps || []).every((gap) => gap === 'baseline-collecting'), true, '基线轮次只允许基线收集提示缺口');
      } else {
        assert.equal(run.version.gitCommit, expected.B, '目标轮次提交必须为 B');
        assert.equal(run.kind, 'initial', '目标轮次必须为初始主轮次');
        assert.equal(JSON.stringify(run.gaps), JSON.stringify(['cross-commit-baseline']), '非基线目标轮次只允许显式跨提交比较缺口');
      }
      const archiveRound = state.archive.rounds.find((item) => item.roundKey === run.roundKey);
      assert.ok(archiveRound, '跨提交轮次缺少归档');
      assert.equal(archiveRound.generatedAt, run.generatedAt, '归档时间与轮次时间不一致');
      assert.equal(archiveRound.sourceHash, run.sourceHash, '归档源哈希与轮次不一致');
      assertPrimaryArchiveCoverage(archiveRound, '轮次 ' + run.roundKey.slice(0, 8));
    }
    const roundB = state.archive.rounds.find((item) => item.roundKey === runB.roundKey);
    assert.ok(roundB, '目标 B 轮次缺少真实归档');
    assert.equal(report.synthetic, false, '跨提交报告不得为合成');
    assert.equal(report.day, runB.day, '跨提交报告日期必须为目标轮次日期');
    assert.equal(report.historyRestorable, true, '跨提交报告历史必须可完整还原');
    assert.equal(report.unrestorableAlertCount, 0, '跨提交报告不得含不可还原告警');
    assert.equal(Array.isArray(report.historyRestoreIssues) && report.historyRestoreIssues.length === 0, true, '跨提交报告历史还原问题必须为空');
    assert.equal(report.baseline.status, 'fixed', '报告基线必须固定');
    assert.equal(report.baseline.version.source, 'git-worktree', '报告固定基线版本来源必须为 git-worktree');
    assert.equal(report.baseline.version.gitAvailable, true, '报告固定基线版本必须可用');
    assert.equal(report.baseline.version.gitCommit, expected.A, '报告固定基线提交必须为 A');
    assert.equal(report.baseline.version.gitDirty, false, '报告固定基线版本必须干净');
    assert.equal(JSON.stringify(report.baseline.runKeys), JSON.stringify(state.baseline.runKeys), '报告与状态固定基线轮次不一致');
    assert.equal(report.comparisonCommits.crossCommit, true, '报告必须标明已授权跨干净提交');
    assert.equal(report.comparisonCommits.baseline.source, 'git-worktree', '报告比较基线来源必须为 git-worktree');
    assert.equal(report.comparisonCommits.baseline.gitAvailable, true, '报告比较基线版本必须可用');
    assert.equal(report.comparisonCommits.baseline.gitCommit, expected.A, '报告比较基线提交必须为 A');
    assert.equal(report.comparisonCommits.baseline.gitDirty, false, '报告比较基线版本必须干净');
    assert.equal(Array.isArray(report.comparisonCommits.runs), true, '报告比较提交轮次列表缺失');
    assert.equal(report.comparisonCommits.runs.every((item) => item.source === 'git-worktree' && item.gitAvailable === true && item.gitDirty === false), true, '报告比较提交轮次必须全部版本可用且干净');
    assert.equal(report.comparisonCommits.runs.some((item) => item.gitCommit === expected.A), true, '报告比较提交缺少固定基线 A');
    assert.equal(report.comparisonCommits.runs.some((item) => item.gitCommit === expected.B && item.crossCommitAuthorized === true), true, '报告比较提交缺少当前 B 跨提交授权');
    assert.equal(report.rules.rulesVersion, 'w09-rules/1', 'W09 规则版本异常');
    assert.equal(report.rules.slowdownPct, 30, 'W09 相对变慢阈值被改变');
    assert.equal(report.rules.slowdownAbsMs, 0.5, 'W09 绝对变慢阈值被改变');
    assert.equal(report.rules.confirmSamples, 2, 'W09 确认样本数被改变');
    assert.equal(report.rules.minBaselineSamples, 3, 'W09 最小基线样本数被改变');
    assert.equal(Array.isArray(report.runs), true, '报告缺少所选日轮次');
    assert.equal(report.runs.some((item) => item.roundKey === runB.roundKey), true, '报告缺少当前目标轮次');
    for (const reportRun of report.runs) {
      assert.equal(reportRun.executed, true, '报告轮次必须真实执行');
      assert.equal(reportRun.synthetic, false, '报告轮次不得为合成');
      assert.equal(reportRun.collectionQuality.passed, true, '报告轮次采集质量必须通过');
      assert.equal(reportRun.version.source, 'git-worktree', '报告轮次版本来源必须为 git-worktree');
      assert.equal(reportRun.version.gitAvailable, true, '报告轮次版本必须可用');
      assert.equal(reportRun.version.gitDirty, false, '报告轮次版本必须干净');
      if (reportRun.isBaselineRun === true) {
        assert.equal(reportRun.version.gitCommit, expected.A, '报告基线轮次提交必须为 A');
        assert.equal(reportRun.gaps.every((gap) => gap === 'baseline-collecting'), true, '报告基线轮次只允许基线收集提示缺口');
      } else {
        assert.equal(reportRun.version.gitCommit, expected.B, '报告目标轮次提交必须为 B');
        assert.equal(JSON.stringify(reportRun.gaps), JSON.stringify(['cross-commit-baseline']), '报告目标轮次只允许显式跨提交比较缺口');
      }
    }
    const reportRunB = report.runs.find((item) => item.roundKey === runB.roundKey);
    assert.ok(reportRunB, '报告目标轮次缺失');
    assert.equal(reportRunB.isBaselineRun, false, '报告目标轮次不得被标为基线参考');
    assert.equal(reportRunB.collectionQuality.passed, true, '报告目标轮次采集质量必须通过');
    assert.equal(JSON.stringify(reportRunB.gaps), JSON.stringify(['cross-commit-baseline']), '报告目标轮次只允许显式跨提交比较缺口');
    assert.equal(Array.isArray(report.gapCodes), true, '报告缺口列表缺失');
    assert.equal(report.gapCodes.every((code) => allowedReportGapCodes.includes(code)), true, '报告存在阻断/不相容/覆盖缺口: ' + report.gapCodes.join(','));
    assert.equal(report.gapCodes.includes('cross-commit-baseline'), true, '报告缺少显式授权跨提交比较标记');
    assert.equal(JSON.stringify(report.gaps.map((gap) => gap.code)), JSON.stringify(report.gapCodes), '报告缺口明细与缺口代码不一致');
    assert.equal(JSON.stringify(report.knownGaps.map((gap) => gap.line).sort()), JSON.stringify(['D', 'T', 'V', 'W']), '报告已知缺口仅允许既有 V/T/D/W');
    assert.equal(report.executionSummary.anyRealExecuted, true, '报告必须包含真实执行轮次');
    assert.equal(report.executionSummary.anySynthetic, false, '报告不得包含合成轮次');
    assert.equal(report.executionSummary.anyReplay, false, '报告不得包含离线回放轮次');
    assert.equal(report.executionSummary.simulatedRuns, 0, '报告不得包含模拟轮次');
    assert.equal(report.executionSummary.replayRuns, 0, '报告不得包含回放轮次');
    assert.equal(report.patrolHealth.collectionFailedRuns, 0, '报告采集失败轮次必须为 0');
    assert.equal(report.patrolHealth.replayRuns, 0, '报告回放轮次必须为 0');
    assert.equal(report.patrolHealth.simulatedRuns, 0, '报告模拟轮次必须为 0');
    assert.equal(report.patrolHealth.retestRuns, 0, '报告复验轮次必须为 0');
    assert.equal(report.patrolHealth.runsTotal >= 1, true, '报告所选日必须至少含当前目标轮次');
    assert.equal(report.patrolHealth.executedPrimaryRuns, report.patrolHealth.primaryRuns, '报告主轮次必须全部真实执行');
    assert.equal(report.patrolHealth.executedRuns, report.patrolHealth.runsTotal, '报告所选日轮次必须全部真实执行');
    const alerts = report.alerts;
    const followUpAlerts = report.followUpAlerts;
    assert.equal(Array.isArray(alerts), true, '报告告警列表缺失');
    assert.equal(Array.isArray(followUpAlerts), true, '报告待跟进告警列表缺失');
    assert.equal(Array.isArray(report.retestsOnDay) && report.retestsOnDay.length === 0, true, '报告不得包含复验记录');
    assert.equal(Array.isArray(report.recoveredOnDay) && report.recoveredOnDay.length === 0, true, '非零退出不得来自恢复告警');
    assert.equal(Array.isArray(report.recurrenceOnDay) && report.recurrenceOnDay.length === 0, true, '非零退出不得来自复告警');
    assert.equal(JSON.stringify(report.state && report.state.alerts ? report.state.alerts.map((a) => a.alertId).sort() : null), JSON.stringify(alerts.map((a) => a.alertId).sort()), '报告内嵌状态告警与报告告警不一致');
    assert.equal(alerts.length, state.alerts.length, '报告告警数量与状态告警不一致');
    assert.equal(JSON.stringify(state.alerts.map((a) => a.alertId).sort()), JSON.stringify(alerts.map((a) => a.alertId).sort()), '报告告警与状态告警不一致');
    const followUpIds = followUpAlerts.map((a) => a.alertId).sort();
    const requiredFollowIds = alerts.filter((a) => a.requiresFollowUp === true).map((a) => a.alertId).sort();
    assert.equal(JSON.stringify(followUpIds), JSON.stringify(requiredFollowIds), '待跟进告警明细与 requiresFollowUp 不一致');
    assert.equal(JSON.stringify(alerts.map((a) => a.alertId).sort()), JSON.stringify(requiredFollowIds), '仅全部为待跟进性能抖动告警时才可接受跨提交轮次');
    for (const alert of alerts) assertLegalPendingSlowdownAlert(alert, { state, report, runB, roundB }, '报告告警 ' + alert.alertId);
    for (const alert of followUpAlerts) assertLegalPendingSlowdownAlert(alert, { state, report, runB, roundB }, '待跟进告警 ' + alert.alertId);
    for (const alert of state.alerts) assertLegalPendingSlowdownAlert(alert, { state, report, runB, roundB }, '状态告警 ' + alert.alertId);
    for (const alert of (report.state ? report.state.alerts : [])) assertLegalPendingSlowdownAlert(alert, { state, report, runB, roundB }, '内嵌状态告警 ' + alert.alertId);
    const expectedAttention = followUpAlerts.length > 0;
    assert.equal(result.attention, expectedAttention, 'attention 与待跟进告警明细不一致');
    assert.equal(result.exitCode, expectedAttention ? 2 : 0, 'exitCode 与 attention/待跟进告警不一致');
    assert.equal(result.exitCode, run.status, 'CLI 退出码与结果 exitCode 不一致');
    assert.equal(run.status, expectedAttention ? 2 : 0, '仅合法待跟进性能抖动才允许退出码 2，其余必须为 0');
    assert.equal(report.summary.followUpCount, followUpAlerts.length, '摘要待跟进计数与明细不一致');
    assert.equal(result.currentFollowUpAlerts, followUpAlerts.length, 'CLI 当前待跟进计数与明细不一致');
    assert.equal(result.attention, report.summary.followUpCount > 0, 'attention 与摘要待跟进计数不一致');
    assert.equal(report.patrolHealth.status, expectedAttention ? 'attention' : 'ok', 'patrolHealth 状态与待跟进计数不一致');
    assert.equal(report.patrolHealth.statusLabel, expectedAttention ? '需关注（存在待跟进告警或采集缺口）' : '正常（无待跟进告警）', 'patrolHealth 标签与状态不一致');
    const expectedSummary = computeExpectedSummary(alerts, report, runB);
    assert.equal(JSON.stringify(Object.keys(report.summary).sort()), JSON.stringify(Object.keys(expectedSummary).sort()), '报告摘要字段集合异常');
    assert.equal(JSON.stringify(Object.keys(result.summary).sort()), JSON.stringify(Object.keys(expectedSummary).sort()), 'CLI 摘要字段集合异常');
    for (const key of Object.keys(expectedSummary)) {
      assert.equal(report.summary[key], expectedSummary[key], '报告摘要与告警/轮次明细不一致: ' + key);
      assert.equal(result.summary[key], expectedSummary[key], 'CLI 摘要与告警/轮次明细不一致: ' + key);
    }
    assert.equal(JSON.stringify(result.gaps), JSON.stringify(report.gapCodes), 'CLI 缺口与报告缺口不一致');
  }

  function makeControlledJitterOutcome(base) {
    const outcome = jsonClone(base);
    outcome.checkFiles = false;
    outcome.run = { status: 2, signal: null, stderr: '' };
    const state = outcome.state;
    const report = outcome.report;
    const result = outcome.result;
    state.alerts = [];
    state.events = [];
    if (report.state) { report.state.alerts = []; report.state.events = []; }
    report.alerts = [];
    report.followUpAlerts = [];
    report.recoveredOnDay = [];
    report.recurrenceOnDay = [];
    report.retestsOnDay = [];
    const runB = state.runs[state.runs.length - 1];
    report.day = runB.day;
    const round = state.archive.rounds.find((item) => item.roundKey === runB.roundKey);
    let target = null;
    for (const lineCode of primaryLines) {
      const line = round.lines.find((item) => item.line === lineCode);
      for (const test of line.tests) {
        const samples = [];
        for (const key of state.baseline.runKeys) {
          const baselineRound = state.archive.rounds.find((item) => item.roundKey === key);
          const baselineLine = baselineRound.lines.find((item) => item.line === lineCode);
          const baselineTest = baselineLine.tests.find((item) => item.testKey === test.testKey);
          if (baselineTest && baselineTest.status === 'passed' && Number.isFinite(baselineTest.durationMs) && baselineTest.durationMs > 0) samples.push(baselineTest.durationMs);
        }
        if (samples.length >= report.rules.minBaselineSamples) {
          samples.sort((a, b) => a - b);
          const mid = Math.floor(samples.length / 2);
          const median = samples.length % 2 === 1 ? samples[mid] : (samples[mid - 1] + samples[mid]) / 2;
          target = { lineCode, line, test, samples, median };
          break;
        }
      }
      if (target) break;
    }
    assert.ok(target, '受控性能抖动负例需要可比较基线测试');
    const jitterDuration = Number(Math.max(target.median * 1.5, target.median + 1).toFixed(3));
    target.test.durationMs = jitterDuration;
    if (report.state && report.state.archive && Array.isArray(report.state.archive.rounds)) {
      const stateRound = report.state.archive.rounds.find((item) => item.roundKey === runB.roundKey);
      if (stateRound) {
        const stateLine = stateRound.lines.find((item) => item.line === target.lineCode);
        const stateTest = stateLine ? stateLine.tests.find((item) => item.testKey === target.test.testKey) : null;
        if (stateTest) stateTest.durationMs = jitterDuration;
      }
    }
    const suffix = core.w08Sha256('w09-controlled-jitter-' + target.lineCode).slice(0, 8).toUpperCase();
    const rawAlert = {
      alertId: '告警-' + target.lineCode + '-' + suffix,
      identityKey: core.w08Sha256('w09-controlled-jitter-identity-' + target.lineCode),
      type: 'slowdown',
      line: target.lineCode,
      targetKey: target.line.targetKey,
      targetAlias: target.line.targetAlias,
      testKey: target.test.testKey,
      testAlias: target.test.testAlias,
      status: 'pending',
      firstSeenAt: runB.generatedAt,
      lastSeenAt: runB.generatedAt,
      firstSeenDay: runB.day,
      lastSeenDay: runB.day,
      occurrences: 1,
      confirmationCount: 1,
      confirmed: false,
      transientNoise: false,
      requiresFollowUp: true,
      recoveredAt: null,
      recoveredDay: null,
      recoveredRunKey: null,
      recurrenceCount: 0,
      classification: 'slowdown',
      currentState: 'passed',
      blockedByGap: false,
      lastGapReason: null,
      initialJudgement: {
        roundKey: runB.roundKey,
        day: runB.day,
        at: runB.generatedAt,
        execution: 'actual-w07',
        executed: true,
        synthetic: false,
        category: 'slowdown',
        state: 'passed',
        reasonCodes: ['slowdown-threshold', 'relative-absolute'],
        durationMs: jitterDuration,
        baselineMedianMs: target.median,
        baselineSamples: target.samples.length,
        thresholdPct: report.rules.slowdownPct,
        thresholdAbsMs: report.rules.slowdownAbsMs
      },
      retests: [],
      retestSummary: { total: 0, stillAnomalous: 0, notReproduced: 0, inconclusive: 0, incompatible: 0 },
      evidenceRefs: [{
        roundKey: runB.roundKey,
        day: runB.day,
        role: 'initial',
        line: target.lineCode,
        targetAlias: target.line.targetAlias,
        testAlias: target.test.testAlias,
        sourceHash: runB.sourceHash,
        state: 'passed',
        failureRef: null,
        logRef: null
      }],
      updatedAt: runB.generatedAt,
      updatedDay: runB.day,
      demo: false,
      excludedFromReal: false
    };
    state.alerts = [rawAlert];
    if (report.state) report.state.alerts = [jsonClone(rawAlert)];
    const enriched = jsonClone(rawAlert);
    enriched.confirmedRegression = false;
    enriched.isFollowUp = true;
    enriched.requiresFollowUp = true;
    enriched.blockedByGapLabel = null;
    report.alerts = [enriched];
    report.followUpAlerts = [jsonClone(enriched)];
    report.patrolHealth.status = 'attention';
    report.patrolHealth.statusLabel = '需关注（存在待跟进告警或采集缺口）';
    report.patrolHealth.collectionFailedRuns = 0;
    report.patrolHealth.replayRuns = 0;
    report.patrolHealth.simulatedRuns = 0;
    const summary = computeExpectedSummary(report.alerts, report, runB);
    report.summary = Object.assign({}, report.summary, summary);
    result.summary = jsonClone(report.summary);
    result.attention = true;
    result.exitCode = 2;
    result.currentFollowUpAlerts = summary.followUpCount;
    return {
      outcome,
      meta: { lineCode: target.lineCode, testKey: target.test.testKey, median: target.median, jitterDuration }
    };
  }

  try {
    // 1) 采集前后 Git 提交变化：本轮不可靠，安全停止且不写出。
    fs.writeFileSync(counter, '0');
    const outChange = 'evidence/w09-cli-fakechange-' + stamp;
    cleanupDirs.push(path.join(EVIDENCE, 'w09-cli-fakechange-' + stamp));
    const rChange = runCli(['--runs', '1', '--retests', '0', '--out-dir', outChange, '--task-id', 'w09fgchg-' + stamp], 45000, Object.assign({}, baseEnv, {
      W09_FAKE_GIT_COMMIT: FAKE_A, W09_FAKE_GIT_STATUS: '', W09_FAKE_GIT_COMMIT_AFTER: FAKE_B, W09_FAKE_GIT_STATUS_AFTER: '', W09_FAKE_GIT_SWITCH_AFTER: '4'
    }));
    assert.equal(rChange.status, 1, 'pre/post git change must stop safely, stderr=' + rChange.stderr);
    assert.equal(rChange.stdout, '');
    assert.match(rChange.stderr, /采集前后 Git|版本不可靠/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-fakechange-' + stamp)), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE, '.w09-patrol-lock-w09fgchg-' + stamp + '.json')), false);
    assert.equal(fs.readdirSync(EVIDENCE).some((n) => n.startsWith('.w09-tmp-')), false);
    // 2) 干净提交 A 固定基线。
    const outA = 'evidence/w09-cli-fakebase-' + stamp;
    cleanupDirs.push(path.join(EVIDENCE, 'w09-cli-fakebase-' + stamp));
    const rA = runCli(['--runs', '3', '--interval-ms', '100', '--retests', '0', '--out-dir', outA, '--task-id', 'w09fgbase-' + stamp], 45000, Object.assign({}, baseEnv, {
      W09_FAKE_GIT_COMMIT: FAKE_A, W09_FAKE_GIT_STATUS: ''
    }));
    assert.equal(rA.status, 0, rA.stderr);
    const resA = parseOut(rA);
    assert.equal(resA.baseline.status, 'fixed');
    assert.equal(resA.baseline.gitCommit, FAKE_A);
    assert.equal(resA.version.gitCommit, FAKE_A);
    assert.equal(resA.version.gitDirty, false);
    const stateAPath = path.join(EVIDENCE, 'w09-cli-fakebase-' + stamp, resA.files.state);
    // 3) 显式 --baseline-sha 跨干净提交 A→B：允许比较并清晰列出两提交。
    const outB = 'evidence/w09-cli-fakecross-' + stamp;
    cleanupDirs.push(path.join(EVIDENCE, 'w09-cli-fakecross-' + stamp));
    const rB = runCli(['--runs', '1', '--retests', '0', '--from', stateAPath, '--baseline-sha', FAKE_A, '--out-dir', outB, '--task-id', 'w09fgcross-' + stamp], 45000, Object.assign({}, baseEnv, {
      W09_FAKE_GIT_COMMIT: FAKE_B, W09_FAKE_GIT_STATUS: ''
    }));
    assert.equal(rB.signal, null);
    assert.equal(rB.stderr, '');
    assert.equal(rB.status === 0 || rB.status === 2, true, rB.stderr);
    const resB = parseOut(rB);
    assert.equal(resB.baseline.gitCommit, FAKE_A);
    assert.equal(resB.version.gitCommit, FAKE_B);
    assert.equal(resB.version.gitDirty, false);
    assert.equal(resB.comparisonCommits.crossCommit, true);
    assert.equal(resB.comparisonCommits.baseline.gitCommit, FAKE_A);
    assert.equal(resB.comparisonCommits.runs.some((r) => r.gitCommit === FAKE_B && r.crossCommitAuthorized === true), true);
    const dirB = path.join(EVIDENCE, 'w09-cli-fakecross-' + stamp);
    const stateB = readState(path.join(dirB, resB.files.state));
    const runB = stateB.runs[stateB.runs.length - 1];
    assert.equal(runB.version.gitCommit, FAKE_B);
    assert.equal(runB.version.gitDirty, false);
    assert.equal(runB.gaps.includes('cross-commit-baseline'), true);
    assert.equal(runB.gaps.includes('version-changed'), false);
    assert.equal(stateB.baseline.status, 'fixed');
    assert.equal(stateB.baseline.version.gitCommit, FAKE_A);
    const reportBText = fs.readFileSync(path.join(dirB, resB.files.json), 'utf8');
    const parsedB = core.parseW09DailyReportText(reportBText);
    assert.equal(parsedB.ok, true, JSON.stringify(parsedB.errors || []));
    assert.equal(parsedB.report.comparisonCommits.crossCommit, true);
    assert.equal(parsedB.report.comparisonCommits.baseline.gitCommit, FAKE_A);
    assert.equal(parsedB.report.comparisonCommits.runs.some((r) => r.gitCommit === FAKE_B && r.crossCommitAuthorized === true), true);
    assert.equal(reportBText.includes(FAKE_A) && reportBText.includes(FAKE_B), true);
    const mdB = fs.readFileSync(path.join(dirB, resB.files.markdown), 'utf8');
    assert.equal(mdB.includes(FAKE_A) && mdB.includes(FAKE_B), true);
    assert.equal(fs.statSync(path.join(dirB, resB.files.state)).size <= core.W09_MAX_STATE_BYTES, true);
    assert.equal(fs.statSync(path.join(dirB, resB.files.json)).size <= core.W09_MAX_REPORT_BYTES, true);
    // 严格校验 rB 状态/产物/完整比较/覆盖/版本/真实测试：仅合法待确认性能抖动可导致退出码 2
    const crossOutcome = {
      run: { status: rB.status, signal: rB.signal, stderr: rB.stderr },
      result: resB,
      state: stateB,
      report: parsedB.report,
      dirPath: dirB,
      expected: { A: FAKE_A, B: FAKE_B },
      checkFiles: true
    };
    assertCrossBaselineOutcome(crossOutcome);
    // 受控负例：证明校验器不会吞失败、缺测、版本/缺口/计数异常或把确认回归当抖动
    const controlled = makeControlledJitterOutcome(crossOutcome);
    assertCrossBaselineOutcome(controlled.outcome);
    const mutateControlled = (fn) => {
      const copy = jsonClone(controlled.outcome);
      fn(copy);
      return copy;
    };
    const mutateAllAlerts = (outcome, fn) => {
      outcome.report.alerts.forEach(fn);
      outcome.report.followUpAlerts.forEach(fn);
      if (outcome.report.state && Array.isArray(outcome.report.state.alerts)) outcome.report.state.alerts.forEach(fn);
      outcome.state.alerts.forEach(fn);
    };
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      mutateAllAlerts(outcome, (alert) => { alert.type = 'failure'; alert.classification = 'new_failure'; });
    })), /仅允许未确认性能抖动/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      mutateAllAlerts(outcome, (alert) => { alert.status = 'persistent'; alert.confirmationCount = 2; alert.confirmed = true; alert.occurrences = 2; });
    })), /待确认|抖动/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      mutateAllAlerts(outcome, (alert) => {
        const runB = outcome.state.runs[outcome.state.runs.length - 1];
        const round = outcome.state.archive.rounds.find((item) => item.roundKey === runB.roundKey);
        const line = round.lines.find((item) => item.line === controlled.meta.lineCode);
        const test = line.tests.find((item) => item.testKey === controlled.meta.testKey);
        test.durationMs = controlled.meta.median;
        alert.initialJudgement.durationMs = controlled.meta.median;
      });
    })), /性能抖动|阈值/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      outcome.result.attention = false;
    })), /attention|待跟进|退出码/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      outcome.result.exitCode = 0;
    })), /exitCode|退出码|待跟进/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      outcome.report.summary.followUpCount += 1;
      outcome.result.summary.followUpCount += 1;
    })), /待跟进|摘要/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      outcome.report.gapCodes.push('line-incompatible');
      outcome.report.gaps.push({ code: 'line-incompatible', label: '不兼容' });
    })), /缺口|不相容/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      const runB = outcome.state.runs[outcome.state.runs.length - 1];
      const round = outcome.state.archive.rounds.find((item) => item.roundKey === runB.roundKey);
      const line = round.lines.find((item) => item.line === controlled.meta.lineCode);
      const test = line.tests.find((item) => item.testKey === controlled.meta.testKey);
      test.status = 'failed';
    })), /真实通过测试|覆盖/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      outcome.state.runs[outcome.state.runs.length - 1].version.gitDirty = true;
    })), /版本|干净/);
    assert.throws(() => assertCrossBaselineOutcome(mutateControlled((outcome) => {
      outcome.run.status = 1;
    })), /退出码/);
    // 4) 指定基线提交与状态固定基线不一致：拒绝且不创建输出。
    const rMismatch = runCli(['--runs', '1', '--retests', '0', '--from', stateAPath, '--baseline-sha', FAKE_B, '--out-dir', 'evidence/w09-cli-fakemismatch-' + stamp, '--task-id', 'w09fgmis-' + stamp], 45000, Object.assign({}, baseEnv, {
      W09_FAKE_GIT_COMMIT: FAKE_B, W09_FAKE_GIT_STATUS: ''
    }));
    assert.equal(rMismatch.status, 1);
    assert.equal(rMismatch.stdout, '');
    assert.match(rMismatch.stderr, /基线提交|不一致|基线/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-fakemismatch-' + stamp)), false);
    // 5) 当前脏树不得借 --baseline-sha 授权跨提交；未知版本也不得。
    const rDirty = runCli(['--runs', '1', '--retests', '0', '--from', stateAPath, '--baseline-sha', FAKE_A, '--out-dir', 'evidence/w09-cli-fakedirty-' + stamp, '--task-id', 'w09fgdirty-' + stamp], 45000, Object.assign({}, baseEnv, {
      W09_FAKE_GIT_COMMIT: FAKE_B, W09_FAKE_GIT_STATUS: ' M dirty-file.txt\n'
    }));
    assert.equal(rDirty.status, 1);
    assert.equal(rDirty.stdout, '');
    assert.match(rDirty.stderr, /跨提交比较|干净|脏树/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-fakedirty-' + stamp)), false);
    const rUnknown = runCli(['--runs', '1', '--retests', '0', '--from', stateAPath, '--baseline-sha', FAKE_A, '--out-dir', 'evidence/w09-cli-fakeunknown-' + stamp, '--task-id', 'w09fgunk-' + stamp], 45000, Object.assign({}, baseEnv, {
      W09_FAKE_GIT_COMMIT: FAKE_A, W09_FAKE_GIT_STATUS: '', W09_FAKE_GIT_UNKNOWN: '1'
    }));
    assert.equal(rUnknown.status, 1);
    assert.equal(rUnknown.stdout, '');
    assert.match(rUnknown.stderr, /跨提交比较|版本|干净/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-fakeunknown-' + stamp)), false);
    cleanupCliOutput(resA);
    cleanupCliOutput(resB);
  } finally {
    fs.rmSync(fakeDir, { recursive: true, force: true });
    for (const dir of cleanupDirs) {
      if (fs.existsSync(dir)) fs.rmSync(dir, { recursive: true, force: true });
    }
  }
});

function actualGitHead() {
  return execFileSync('git', ['-C', path.resolve(ROOT, '..', '..'), 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
}

test('W09 CLI：同任务并发重入锁拒绝（退出 75）、取消清理（130/143）与输出保护', async () => {
  const taskId = 'w09cliconc-' + stamp;
  const childOut = 'evidence/w09-cli-conc-a-' + stamp;
  const child = spawn(process.execPath, [CLI, '--runs', '2', '--interval-ms', '250', '--retests', '0', '--out-dir', childOut, '--task-id', taskId], {
    cwd: ROOT, env: Object.assign({}, process.env), stdio: ['ignore', 'pipe', 'pipe']
  });
  let childStdout = '';
  let childStderr = '';
  child.stdout.on('data', (chunk) => { childStdout += chunk; });
  child.stderr.on('data', (chunk) => { childStderr += chunk; });
  const lockPath = path.join(EVIDENCE, '.w09-patrol-lock-' + taskId + '.json');
  await waitFor(() => fs.existsSync(lockPath));
  const second = runCli(['--runs', '1', '--retests', '0', '--out-dir', 'evidence/w09-cli-conc-b-' + stamp, '--task-id', taskId], 15000);
  assert.equal(second.status, 75, 'second concurrent task must fail with 75, stderr=' + second.stderr);
  assert.equal(second.stdout, '');
  assert.match(second.stderr, /并发重入已拒绝/);
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-conc-b-' + stamp)), false);
  const exitCode = await new Promise((resolve) => child.on('close', (code, signal) => resolve({ code, signal })));
  assert.equal(exitCode.code, 0, childStderr);
  assert.equal(exitCode.signal, null);
  const result = JSON.parse(childStdout);
  assert.equal(result.executedPrimaryRuns, 2);
  assert.equal(fs.existsSync(lockPath), false);
  cleanupCliOutput(result);

  // 取消：信号清理子进程/暂存/锁，不发布半成品目录。
  const cancelId = 'w09clicancel-' + stamp;
  const cancelOut = 'evidence/w09-cli-cancel-' + stamp;
  const cancelChild = spawn(process.execPath, [CLI, '--runs', '2', '--interval-ms', '5000', '--retests', '0', '--out-dir', cancelOut, '--task-id', cancelId], {
    cwd: ROOT, env: Object.assign({}, process.env), stdio: ['ignore', 'pipe', 'pipe']
  });
  let cancelOutText = '';
  let cancelErrText = '';
  cancelChild.stdout.on('data', (chunk) => { cancelOutText += chunk; });
  cancelChild.stderr.on('data', (chunk) => { cancelErrText += chunk; });
  const cancelLock = path.join(EVIDENCE, '.w09-patrol-lock-' + cancelId + '.json');
  await waitFor(() => fs.existsSync(cancelLock));
  await wait(150);
  cancelChild.kill('SIGTERM');
  const cancelExit = await new Promise((resolve) => cancelChild.on('close', (code, signal) => resolve({ code, signal })));
  assert.equal(cancelExit.code === 143 || cancelExit.code === 130, true, 'cancel exit=' + JSON.stringify(cancelExit));
  assert.equal(cancelOutText, '');
  assert.match(cancelErrText, /已取消/);
  assert.equal(fs.existsSync(cancelLock), false);
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-cancel-' + stamp)), false);
  assert.equal(fs.readdirSync(EVIDENCE).some((n) => n.startsWith('.w09-tmp-')), false);

  // 已有目标目录拒绝覆盖：既有目录/标记保持不变。
  const existingName = 'w09-cli-existing-' + stamp;
  const existingDir = path.join(EVIDENCE, existingName);
  fs.mkdirSync(existingDir, { mode: 0o700 });
  const marker = path.join(existingDir, 'keep.txt');
  fs.writeFileSync(marker, 'keep', { mode: 0o600 });
  const rExist = runCli(['--mode', 'synthetic', '--out-dir', 'evidence/' + existingName, '--task-id', 'w09cliexist-' + stamp], 15000);
  assert.equal(rExist.status, 1);
  assert.equal(rExist.stdout, '');
  assert.equal(fs.readFileSync(marker, 'utf8'), 'keep');
  fs.unlinkSync(marker);
  fs.rmdirSync(existingDir);
});

test('W09 CLI：输入/路径安全（符号链接、目录、超限、混源、受保护/越界输出）与脱敏错误', () => {
  const taskBase = 'w09clisafe-' + stamp;
  const linkPath = path.join(EVIDENCE, '.w09-cli-link-' + stamp + '.json');
  fs.symlinkSync(path.join(ROOT, 'data', 'w09-synthetic-patrol-state.json'), linkPath);
  const oversized = path.join(EVIDENCE, '.w09-cli-big-' + stamp + '.json');
  fs.writeFileSync(oversized, 'x'.repeat(core.W09_MAX_STATE_BYTES + 10), { mode: 0o600 });
  try {
    const cases = [
      [['--mode', 'replay', '--state', linkPath, '--out-dir', 'evidence/w09-cli-safe-1-' + stamp, '--task-id', taskBase + '1'], /普通文件|符号链接|校验/],
      [['--mode', 'replay', '--state', EVIDENCE, '--out-dir', 'evidence/w09-cli-safe-2-' + stamp, '--task-id', taskBase + '2'], /普通文件|校验/],
      [['--mode', 'replay', '--state', oversized, '--out-dir', 'evidence/w09-cli-safe-3-' + stamp, '--task-id', taskBase + '3'], /上限|超过/],
      [['--mode', 'synthetic', '--out-dir', 'evidence/../w09-cli-outside-' + stamp, '--task-id', taskBase + '4'], /evidence|输出/],
      [['--mode', 'synthetic', '--out-dir', 'evidence/nested/w09-cli-nest-' + stamp, '--task-id', taskBase + '5'], /输出|父级/],
      [['--mode', 'synthetic', '--out-dir', 'evidence/w09-independent-cli-' + stamp, '--task-id', taskBase + '6'], /受保护|输出/],
      [['--mode', 'replay', '--archive', 'SENTINEL_PATH', '--out-dir', 'evidence/w09-cli-safe-7-' + stamp, '--task-id', taskBase + '7'], /读取|普通文件|校验/]
    ];
    for (const [args, pattern] of cases) {
      const res = runCli(args, 15000);
      assert.equal(res.status, 1, args.join(' ') + ' -> ' + res.status + ' ' + res.stderr);
      assert.equal(res.stdout, '');
      assert.match(res.stderr, /^W09 巡检告警操作失败：/);
      assert.match(res.stderr, pattern);
      for (const leak of ['SENTINEL_PATH', '/Volumes/', linkPath, oversized]) {
        assert.equal(res.stderr.includes(leak), false, 'error leaked raw input: ' + leak);
        assert.equal(res.stdout.includes(leak), false);
      }
    }
    // 合成与实测混源：先用真实单轮制造真实状态，再用真实状态承接合成档案回放必须拒绝。
    const rReal = runCli(['--runs', '1', '--retests', '0', '--out-dir', 'evidence/w09-cli-mix-real-' + stamp, '--task-id', taskBase + '8']);
    assert.equal(rReal.status, 0, rReal.stderr);
    const resReal = parseOut(rReal);
    const realStatePath = path.join(EVIDENCE, 'w09-cli-mix-real-' + stamp, resReal.files.state);
    const mixed = runCli(['--mode', 'replay', '--archive', path.join('data', 'w08-synthetic-history.json'), '--from', realStatePath, '--out-dir', 'evidence/w09-cli-mix-out-' + stamp, '--task-id', taskBase + '9'], 20000);
    assert.equal(mixed.status, 1);
    assert.equal(mixed.stdout, '');
    assert.match(mixed.stderr, /^W09 巡检告警操作失败：/);
    assert.match(mixed.stderr, /禁止混入合成与实测|混入/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w09-cli-mix-out-' + stamp)), false);
    cleanupCliOutput(resReal);
  } finally {
    try { fs.unlinkSync(linkPath); } catch (error) { /* 已清理 */ }
    try { fs.unlinkSync(oversized); } catch (error) { /* 已清理 */ }
  }
});
