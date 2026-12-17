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
    assert.equal(rB.status, 0, rB.stderr);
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
