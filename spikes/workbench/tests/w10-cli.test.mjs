import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawnSync, execFileSync } from 'node:child_process';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';
import * as F from './w10-fixtures.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const CLI = path.join(ROOT, 'tools', 'w10-gate.mjs');
const W09_CLI = path.join(ROOT, 'tools', 'w09-patrol.mjs');
const EVIDENCE = path.join(ROOT, 'evidence');
const core = loadWorkbenchCore();
const stamp = String(process.pid) + '-' + Date.now().toString(36);
const TARGET = core.w08Sha256('w10-cli-target-a').slice(0, 40);
const TARGET2 = core.w08Sha256('w10-cli-target-b').slice(0, 40);
const EVAL_AT = '2026-12-21T12:00:00.000Z';

fs.mkdirSync(EVIDENCE, { recursive: true });
const inputRoot = path.join(EVIDENCE, '.w10-cli-inputs-' + stamp);
fs.mkdirSync(inputRoot, { recursive: true, mode: 0o700 });

function runCli(args, timeout = 30000) {
  const res = spawnSync(process.execPath, [CLI, ...args], {
    cwd: ROOT, encoding: 'utf8', timeout,
    env: Object.assign({}, process.env, { NODE_PATH: process.env.NODE_PATH || '' })
  });
  return { status: res.status, signal: res.signal, stdout: res.stdout || '', stderr: res.stderr || '' };
}

function writeInput(name, content) {
  const p = path.join(inputRoot, name);
  fs.writeFileSync(p, typeof content === 'string' ? content : JSON.stringify(content, null, 2) + '\n', { mode: 0o600 });
  return p;
}

function cleanupOutputDir(relDir, expectedNames) {
  const dir = path.join(ROOT, relDir);
  if (!fs.existsSync(dir)) return;
  const entries = fs.readdirSync(dir).sort();
  assert.deepEqual(entries, expectedNames.slice().sort(), 'unexpected files in ' + relDir);
  for (const name of entries) {
    const p = path.join(dir, name);
    assert.equal(fs.lstatSync(p).isFile(), true);
    fs.unlinkSync(p);
  }
  fs.rmdirSync(dir);
}

function cleanupOwnDir(dirPath) {
  if (fs.existsSync(dirPath)) fs.rmSync(dirPath, { recursive: true, force: true });
}

function actualHead() {
  const out = execFileSync('git', ['-C', ROOT, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  assert.match(out, /^[0-9a-f]{40}$/);
  return out;
}

function writeFixtures() {
  const TARGET_A = core.w08Sha256('w10-cli-cross-A').slice(0, 40);
  const TARGET_B = core.w08Sha256('w10-cli-cross-B').slice(0, 40);
  const baseDay = '2026-12-20';
  const baseStart = Date.parse(baseDay + 'T01:00:00.000Z');
  const clean = F.buildW09State(core, { targetSha: TARGET, startMs: baseStart, day: baseDay, targetAt: '2026-12-20T14:00:00.000Z' });
  const slowTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const slow = F.buildW09State(core, { targetSha: TARGET, startMs: baseStart, day: baseDay, targetAt: '2026-12-20T14:00:00.000Z', targetTests: slowTests });
  const mildSlowTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 100), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const mildSlow = F.buildW09State(core, { targetSha: TARGET, startMs: baseStart, day: baseDay, targetAt: '2026-12-20T14:00:00.000Z', targetTests: mildSlowTests });
  const localSummary = F.makeLocalSummary(core, { targetSha: TARGET });
  const localNewSummary = F.makeLocalSummary(core, { targetSha: TARGET, startedAt: '2026-12-21T13:20:00.000Z', finishedAt: '2026-12-21T13:30:00.000Z' });
  const localNewSlow = F.makeLocalSummary(core, { targetSha: TARGET, startedAt: '2026-12-21T15:20:00.000Z', finishedAt: '2026-12-21T15:30:00.000Z' });
  const cleanNew = F.buildW09State(core, { targetSha: TARGET, startMs: Date.parse('2026-12-21T01:00:00.000Z'), day: '2026-12-21', targetAt: '2026-12-21T13:00:00.000Z' });
  const slowNew = F.buildW09State(core, { targetSha: TARGET, startMs: Date.parse('2026-12-21T01:00:00.000Z'), day: '2026-12-21', targetAt: '2026-12-21T15:00:00.000Z', targetTests: slowTests });
  const oldDay = '2026-12-17';
  const oldBoundary = F.buildW09State(core, {
    targetSha: TARGET, startMs: Date.parse(oldDay + 'T01:00:00.000Z'), day: oldDay,
    targetAt: '2026-12-17T03:25:19.980Z'
  });
  const oldLocalFresh = F.makeLocalSummary(core, { targetSha: TARGET, startedAt: '2026-12-19T11:20:00.000Z', finishedAt: '2026-12-19T11:30:00.000Z' });
  const oldLocalSameDay = F.makeLocalSummary(core, { targetSha: TARGET, startedAt: '2026-12-17T11:40:00.000Z', finishedAt: '2026-12-17T11:50:00.000Z' });
  // 跨干净提交固定基线 A -> 目标 B 同日归档（显式授权）
  const crossBase = F.buildW09State(core, { targetSha: TARGET_A, startMs: baseStart, baselineRuns: 3, includeTarget: false, day: baseDay });
  const crossState = F.applyReceipt(core, crossBase.state, F.makeReceipt(core, 'w10-cli-cross-target', '2026-12-20T05:00:00.000Z'), { targetSha: TARGET_B, version: F.versionFor(core, TARGET_B), crossCommitBaselineSha: TARGET_A }).state;
  const crossReport = core.w09BuildDailyReport(crossState, baseDay).report;
  const crossLocal = F.makeLocalSummary(core, { targetSha: TARGET_B });
  const fixture = {
    cleanReport: clean.report,
    cleanState: clean.state,
    slowReport: slow.report,
    mildSlowReport: mildSlow.report,
    localSummary,
    localNewSummary,
    localNewSlow,
    cleanNewReport: cleanNew.report,
    slowNewReport: slowNew.report,
    oldBoundaryReport: oldBoundary.report,
    oldLocalFresh,
    oldLocalSameDay,
    crossReport,
    crossLocal,
    crossA: TARGET_A,
    crossB: TARGET_B,
    localMissingSuite: F.makeLocalSummary(core, { targetSha: TARGET, suites: ['contracts', 'synthetic', 'art-preview'] }),
    localFailed: F.makeLocalSummary(core, { targetSha: TARGET, results: { contracts: 1 } }),
    localSynthetic: F.makeLocalSummary(core, { targetSha: TARGET, syntheticDemo: true }),
    policyStrict: core.w10StrictPolicy(),
    policyCustom: {
      format: core.W10_POLICY_FORMAT, formatVersion: core.W10_POLICY_VERSION, policyId: 'w10-cli-custom-gate',
      rulesVersion: core.W10_RULES_VERSION, timezone: 'UTC',
      freshness: { maxLocalSummaryAgeHours: 24, maxW09AgeHours: 48, maxFutureSkewSeconds: 60 },
      waiver: { maxDurationDays: 30, reminderHours: 72 },
      budgets: [{ budgetId: 'BUDGET-R-TEST', metric: 'test-duration-ms', unit: 'ms', scope: 'per-test', line: 'R', threshold: 5, severity: 'warning' }]
    }
  };
  const paths = {};
  paths.localSummary = writeInput('local-summary.json', fixture.localSummary);
  paths.localNewSummary = writeInput('local-new-summary.json', fixture.localNewSummary);
  paths.localNewSlow = writeInput('local-new-slow.json', fixture.localNewSlow);
  paths.localMissingSuite = writeInput('local-missing-suite.json', fixture.localMissingSuite);
  paths.localFailed = writeInput('local-failed.json', fixture.localFailed);
  paths.localSynthetic = writeInput('local-synthetic.json', fixture.localSynthetic);
  paths.cleanReport = writeInput('w09-clean-report.json', core.w09SerializeDailyReportJson(fixture.cleanReport));
  paths.cleanState = writeInput('w09-clean-state.json', core.w09SerializeState(fixture.cleanState));
  paths.slowReport = writeInput('w09-slow-report.json', core.w09SerializeDailyReportJson(fixture.slowReport));
  paths.mildSlowReport = writeInput('w09-mild-slow-report.json', core.w09SerializeDailyReportJson(fixture.mildSlowReport));
  paths.cleanNewReport = writeInput('w09-clean-new-report.json', core.w09SerializeDailyReportJson(fixture.cleanNewReport));
  paths.slowNewReport = writeInput('w09-slow-new-report.json', core.w09SerializeDailyReportJson(fixture.slowNewReport));
  paths.oldBoundaryReport = writeInput('w09-old-boundary-report.json', core.w09SerializeDailyReportJson(fixture.oldBoundaryReport));
  paths.oldLocalFresh = writeInput('local-old-fresh.json', fixture.oldLocalFresh);
  paths.oldLocalSameDay = writeInput('local-old-sameday.json', fixture.oldLocalSameDay);
  paths.crossReport = writeInput('w09-cross-report.json', core.w09SerializeDailyReportJson(fixture.crossReport));
  paths.crossLocal = writeInput('local-cross.json', fixture.crossLocal);
  paths.policyStrict = writeInput('policy-strict.json', fixture.policyStrict);
  paths.policyCustom = writeInput('policy-custom.json', fixture.policyCustom);
  // 生成报告用于跨报告/豁免对象探测
  const probe = core.w10EvaluateFromRawInputs({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: TARGET, evaluatedAt: EVAL_AT, localSummary: fixture.localSummary, w09Input: fixture.slowReport, waivers: null, previousReport: null });
  assert.equal(probe.ok, true);
  const slowFinding = probe.report.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  const cleanReportResult = core.w10EvaluateFromRawInputs({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: TARGET, evaluatedAt: EVAL_AT, localSummary: fixture.localSummary, w09Input: fixture.cleanReport, waivers: null, previousReport: null });
  assert.equal(cleanReportResult.ok, true);
  const slowReportResult = core.w10EvaluateFromRawInputs({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: TARGET, evaluatedAt: EVAL_AT, localSummary: fixture.localSummary, w09Input: fixture.slowReport, waivers: null, previousReport: null });
  assert.equal(slowReportResult.ok, true);
  const cleanNewResult = core.w10EvaluateFromRawInputs({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: TARGET, evaluatedAt: '2026-12-21T14:00:00.000Z', localSummary: fixture.localNewSummary, w09Input: fixture.cleanNewReport, waivers: null, previousReport: null });
  assert.equal(cleanNewResult.ok, true);
  assert.equal(cleanNewResult.report.decision, 'pass');
  const fixedWithPrevResult = core.w10EvaluateFromRawInputs({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: TARGET, evaluatedAt: '2026-12-21T14:00:00.000Z', localSummary: fixture.localNewSummary, w09Input: fixture.cleanNewReport, waivers: null, previousReport: slowReportResult.report });
  assert.equal(fixedWithPrevResult.ok, true);
  assert.equal(fixedWithPrevResult.report.crossReportReview.summary.confirmedFixed >= 1, true);
  paths.cleanReportW10 = writeInput('w10-clean-report.json', core.w10SerializeGateReportJson(cleanReportResult.report));
  paths.slowReportW10 = writeInput('w10-slow-report.json', core.w10SerializeGateReportJson(slowReportResult.report));
  paths.cleanNewReportW10 = writeInput('w10-clean-new-report.json', core.w10SerializeGateReportJson(cleanNewResult.report));
  paths.fixedReportW10 = writeInput('w10-fixed-report.json', core.w10SerializeGateReportJson(fixedWithPrevResult.report));
  paths.slowFinding = slowFinding;
  fixture.paths = paths;
  fixture.slowFinding = slowFinding;
  fixture.cleanReportW10 = cleanReportResult.report;
  fixture.slowReportW10 = slowReportResult.report;
  fixture.cleanNewReportW10 = cleanNewResult.report;
  fixture.fixedReportW10 = fixedWithPrevResult.report;
  return fixture;
}
const fixtures = writeFixtures();

test('W10 CLI：参数/输入/策略/报告校验错误为脱敏退出码 1，stdout 为空且不创建输出/暂存', () => {
  const help = runCli(['--help']);
  assert.equal(help.status, 0);
  assert.match(help.stdout, /W10/);
  assert.match(help.stdout, /退出码/);
  const outBad = 'evidence/w10-cli-bad-' + stamp;
  const badCases = [
    [],
    ['--unknown-flag'],
    ['--target-sha', 'abcd', '--local-summary', fixtures.paths.localSummary],
    ['--target-sha', 'g'.repeat(40), '--local-summary', fixtures.paths.localSummary],
    ['--mode', 'bogus', '--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary],
    ['--format', 'xml', '--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary],
    ['--target-sha', TARGET],
    ['--target-sha', TARGET, '--w09-day', '2026-12-20'],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--now', 'not-a-time'],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--out-dir', outBad, '--target-sha', TARGET],
    ['--target-sha', TARGET, '--local-summary', path.join(inputRoot, 'missing.json')],
    ['--target-sha', TARGET, '--local-summary', inputRoot],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--policy', writeInput('bad-policy.json', '{"version":1}')],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--policy', writeInput('bad-policy-schema.json', Object.assign({}, core.w10DefaultPolicy(), { budgets: [{ budgetId: 'BUDGET-X', metric: 'test-duration-ms', unit: 's', scope: 'per-test', line: 'ALL', threshold: 1, severity: 'blocker' }] }))],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--waivers', writeInput('bad-waivers-reason.json', F.makeWaivers(core, [{ waiverId: 'WV-BAD', ruleId: 'BUDGET-TEST-DURATION', line: 'A', targetAlias: '目标-A-X', testAlias: null, scope: 'per-test', targetCommit: TARGET, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '读取 /Volumes/secret' }]))],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--previous', writeInput('bad-previous.json', '{"reportType":"bad"}')],
    ['--target-sha', TARGET, '--w09', writeInput('bad-w09.json', '{"format":"bad"}')],
    ['--target-sha', TARGET, '--w09', fixtures.paths.cleanReport, '--w09-day', '2026-12-19'],
    ['--target-sha', TARGET, '--local-summary', fixtures.paths.localSummary, '--out-dir', 'evidence/w10-independent-cli-' + stamp]
  ];
  for (const args of badCases) {
    const res = runCli(args, 15000);
    assert.equal(res.status, 1, 'expected exit 1 for ' + args.join(' ') + ' got ' + res.status + ' stderr=' + res.stderr);
    assert.equal(res.stdout, '', 'error must not print machine JSON for ' + args.join(' '));
    assert.match(res.stderr, /^W10 门禁评估失败：/);
    assert.equal(res.stderr.includes('SENTINEL'), false);
    assert.equal(res.stderr.includes('/Volumes/'), false);
    assert.equal(res.stderr.includes(inputRoot), false);
  }
  assert.equal(fs.existsSync(path.join(ROOT, outBad)), false);
  assert.equal(fs.readdirSync(EVIDENCE).some((n) => n.startsWith('.w10-tmp-')), false);
});

test('W10 CLI：正向真实形状证据 exit 0，实际字节/权限/回读/脱敏与只读边界', () => {
  const outRel = 'evidence/w10-cli-pass-' + stamp;
  const args = [
    '--local-summary', fixtures.paths.localSummary,
    '--w09', fixtures.paths.cleanReport,
    '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT,
    '--out-dir', outRel
  ];
  const res = runCli(args);
  assert.equal(res.status, 0, res.stderr);
  const report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'pass');
  assert.equal(report.exitCode, 0);
  assert.equal(report.scoring.riskScore, 100);
  assert.equal(report.mergeAuthority, 'not-granted');
  assert.equal(report.localAdviceOnly, true);
  assert.equal(report.targetCommit, TARGET);
  const dir = path.join(ROOT, outRel);
  const names = core.w10GateReportFileNames();
  assert.deepEqual(fs.readdirSync(dir).sort(), [names.json, names.markdown].sort());
  assert.equal(fs.statSync(dir).mode & 0o777, 0o700);
  const jsonPath = path.join(dir, names.json);
  const mdPath = path.join(dir, names.markdown);
  assert.equal(fs.statSync(jsonPath).mode & 0o777, 0o600);
  assert.equal(fs.statSync(mdPath).mode & 0o777, 0o600);
  const fileText = fs.readFileSync(jsonPath, 'utf8');
  assert.equal(fileText, res.stdout);
  assert.ok(fs.statSync(jsonPath).size <= core.W10_MAX_REPORT_BYTES);
  assert.ok(fs.statSync(mdPath).size <= core.W10_MAX_REPORT_BYTES);
  const parsed = core.parseW10GateReportText(fileText);
  assert.equal(parsed.ok, true, JSON.stringify(parsed.errors || []));
  assert.equal(parsed.report.reportFingerprint, report.reportFingerprint);
  const md = fs.readFileSync(mdPath, 'utf8');
  assert.equal(md, core.w10RenderGateReportMarkdown(report));
  for (const secret of ['/Volumes/', inputRoot, 'A-REF-01']) {
    assert.equal(fileText.includes(secret), false, 'json leaked ' + secret);
    assert.equal(md.includes(secret), false, 'markdown leaked ' + secret);
  }
  assert.equal(Object.prototype.hasOwnProperty.call(report.inputs.w09Evidence, 'state'), false);
  // 状态输入 + --w09-day + Markdown stdout（不写文件）
  const resState = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanState, '--w09-day', '2026-12-20', '--target-sha', TARGET, '--mode', 'precheck', '--now', EVAL_AT, '--format', 'markdown']);
  assert.equal(resState.status, 0, resState.stderr);
  assert.match(resState.stdout, /^# U-AETHERIA W10 工程质量门禁与自动化决策报告/);
  assert.match(resState.stdout, /决策：\*\*通过/);
  assert.match(resState.stdout, /绝不授予合并/);
  assert.match(resState.stdout, /新鲜度（按最新有效目标主巡检实际执行时间）/);
  assert.equal(resState.stdout.includes('/Volumes/'), false);
  // 严格策略 + 自定义策略
  const resStrict = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT, '--policy', fixtures.paths.policyStrict]);
  assert.equal(resStrict.status, 0, resStrict.stderr);
  assert.equal(JSON.parse(resStrict.stdout).policy.policyId, 'w10-strict-local-gate');
  const resCustom = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT, '--policy', fixtures.paths.policyCustom]);
  assert.equal(resCustom.status, 10, resCustom.stderr);
  assert.equal(JSON.parse(resCustom.stdout).decision, 'warn');
  cleanupOutputDir(outRel, [names.json, names.markdown]);
});

test('W10 CLI：警告/阻断/证据不足/合成演示退出码区分且合成永不真实通过', () => {
  // warn：未确认性能变慢
  let res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.mildSlowReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 10, res.stderr);
  let report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'warn');
  assert.equal(report.exitCode, 10);
  assert.equal(report.findings.some((f) => f.ruleId === 'W09-SLOWDOWN' && f.rawSeverity === 'warning'), true);
  // blocked：四组检查失败 + 真实测试失败
  res = runCli(['--local-summary', fixtures.paths.localFailed, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'blocked');
  assert.equal(report.findings.some((f) => f.ruleId === 'LOCAL-SUITE-FAILED'), true);
  // insufficient：缺本地检查摘要 / 缺 W09 / W09 缺测线
  res = runCli(['--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 30, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'insufficient');
  assert.equal(report.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-MISSING'), true);
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 30, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'insufficient');
  assert.equal(report.findings.some((f) => f.ruleId === 'W09-EVIDENCE-MISSING'), true);
  // 四组缺一组 W09 完整仍为证据不足而非通过
  res = runCli(['--local-summary', fixtures.paths.localMissingSuite, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 30, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'insufficient');
  assert.equal(report.findings.some((f) => f.ruleId === 'LOCAL-SUITE-MISSING' && f.objectAlias === 'native-workshop'), true);
  // 合成演示输入（W09 合成演示日报 + 合成摘要）不得 exit 0
  const synthState = core.w09BuildSyntheticState();
  const synthReport = core.w09BuildDailyReport(synthState, '2026-12-19').report;
  const synthReportPath = writeInput('w09-synth-report.json', core.w09SerializeDailyReportJson(synthReport));
  res = runCli(['--local-summary', fixtures.paths.localSynthetic, '--w09', synthReportPath, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.notEqual(res.status, 0);
  assert.equal([20, 30].includes(res.status), true);
  report = JSON.parse(res.stdout);
  assert.notEqual(report.decision, 'pass');
  assert.equal(report.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC'), true);
  assert.equal(report.findings.some((f) => f.ruleId === 'W09-SYNTHETIC-DEMO'), true);
  // 过期/未来：merge 过期阻断，precheck 过期警告；未来始终阻断
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-23T12:00:00.000Z']);
  assert.equal(res.status, 20, res.stderr);
  assert.equal(JSON.parse(res.stdout).findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-STALE' && f.severity === 'blocker'), true);
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'precheck', '--now', '2026-12-23T12:00:00.000Z']);
  assert.equal(res.status, 10, res.stderr);
  assert.equal(JSON.parse(res.stdout).findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-STALE' && f.severity === 'warning'), true);
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'precheck', '--now', '2026-12-18T12:00:00.000Z']);
  assert.equal(res.status, 20, res.stderr);
  assert.equal(JSON.parse(res.stdout).findings.some((f) => f.ruleId === 'EVIDENCE-FUTURE'), true);
});

test('W10 CLI：限时豁免精确应用/过期/越权/冲突与跨报告复核（新增/持续/确证修复/复发/未确认）', () => {
  const bf = fixtures.slowFinding;
  const good = {
    waiverId: 'WV-CLI-1', ruleId: 'BUDGET-TEST-DURATION', line: bf.line, targetAlias: bf.targetAlias, testAlias: bf.testAlias,
    scope: bf.scope, targetCommit: TARGET, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '已知耗时问题限时跟踪'
  };
  const wGood = writeInput('waivers-good.json', F.makeWaivers(core, [good]));
  let res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.slowReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT, '--waivers', wGood]);
  assert.equal(res.status, 10, res.stderr);
  let report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'warn');
  const f = report.findings.find((x) => x.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(f.waived, true);
  assert.equal(f.severity, 'warning');
  assert.equal(f.rawSeverity, 'blocker');
  assert.equal(report.waiverAudit.appliedCount, 1);
  // 过期声明 + 原阻断仍在 -> 阻断；越权硬规则声明无效；冲突声明无效
  const wExpired = writeInput('waivers-expired.json', F.makeWaivers(core, [Object.assign({}, good, { waiverId: 'WV-EXP', startAt: '2026-12-18T00:00:00.000Z', endAt: '2026-12-20T00:00:00.000Z' })]));
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.slowReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT, '--waivers', wExpired]);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.waiverAudit.audit[0].status, 'expired');
  assert.equal(report.findings.find((x) => x.ruleId === 'BUDGET-TEST-DURATION').waived, false);
  const wHard = writeInput('waivers-hard.json', F.makeWaivers(core, [Object.assign({}, good, { waiverId: 'WV-HARD', ruleId: 'LOCAL-SUITE-FAILED', line: 'A', scope: 'project-local-suite' })]));
  res = runCli(['--local-summary', fixtures.paths.localFailed, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT, '--waivers', wHard]);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.waiverAudit.audit[0].status, 'invalid');
  assert.equal(report.waiverAudit.audit[0].codes.includes('hard-rule-not-waivable'), true);
  const wConflict = writeInput('waivers-conflict.json', F.makeWaivers(core, [good, Object.assign({}, good, { waiverId: 'WV-CLI-2', endAt: '2026-12-26T00:00:00.000Z', reason: '另一个冲突声明' })]));
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.slowReport, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT, '--waivers', wConflict]);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.waiverAudit.audit.every((a) => a.status === 'conflict'), true);
  // 跨报告：prev clean -> current slow = new
  res = runCli(['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.slowReport, '--previous', fixtures.paths.cleanReportW10, '--target-sha', TARGET, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.crossReportReview.available, true);
  assert.equal(report.crossReportReview.summary.new >= 1, true);
  // prev slow(12:00) -> current new clean 证据(目标主轮 13:00/本地 13:30，评估 14:00) = confirmed-fixed
  res = runCli(['--local-summary', fixtures.paths.localNewSummary, '--w09', fixtures.paths.cleanNewReport, '--previous', fixtures.paths.slowReportW10, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-21T14:00:00.000Z']);
  assert.equal(res.status, 0, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.crossReportReview.summary.confirmedFixed >= 1, true);
  assert.equal(report.crossReportReview.previousReportFingerprint, fixtures.slowReportW10.reportFingerprint);
  assert.equal(report.crossReportReview.items.some((i) => i.ruleId === 'BUDGET-TEST-DURATION' && i.status === 'confirmed-fixed'), true);
  // prev fixed(14:00) -> current new slow 证据(15:00/15:30，评估 16:00) = recurrence
  res = runCli(['--local-summary', fixtures.paths.localNewSlow, '--w09', fixtures.paths.slowNewReport, '--previous', fixtures.paths.fixedReportW10, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-21T16:00:00.000Z']);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.crossReportReview.summary.recurrence >= 1, true);
  assert.equal(report.crossReportReview.items.some((i) => i.ruleId === 'BUDGET-TEST-DURATION' && i.status === 'recurrence'), true);
  // 旧慢证据重放（12-20 14:00 <= 上次修复报告 14:00）不得判复发，标未复验
  res = runCli(['--local-summary', fixtures.paths.localNewSlow, '--w09', fixtures.paths.slowReport, '--previous', fixtures.paths.fixedReportW10, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-21T16:00:00.000Z']);
  assert.equal(res.status, 20, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.crossReportReview.summary.confirmedFixed, 0);
  assert.equal(report.crossReportReview.summary.recurrence, 0);
  assert.equal(report.crossReportReview.items.some((i) => i.ruleId === 'BUDGET-TEST-DURATION' && i.status === 'untested' && i.reason === 'evidence-not-new'), true);
  // prev slow -> current new clean 但策略变化 => untested 而非确证修复
  res = runCli(['--local-summary', fixtures.paths.localNewSummary, '--w09', fixtures.paths.cleanNewReport, '--previous', fixtures.paths.slowReportW10, '--policy', fixtures.paths.policyStrict, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-21T14:00:00.000Z']);
  assert.equal(res.status, 0, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.crossReportReview.policyChanged, true);
  assert.equal(report.crossReportReview.items.some((i) => i.ruleId === 'BUDGET-TEST-DURATION' && i.status === 'untested' && i.reason === 'policy-changed'), true);
  // 禁止未来上次报告与时间倒流：当前评估时刻早于上次报告 14:00 -> 脱敏错误退出码 1
  res = runCli(['--local-summary', fixtures.paths.localNewSummary, '--w09', fixtures.paths.cleanNewReport, '--previous', fixtures.paths.cleanNewReportW10, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-21T13:59:59.000Z']);
  assert.equal(res.status, 1, res.stderr);
  assert.equal(res.stdout, '');
  assert.match(res.stderr, /^W10 门禁评估失败：/);
  assert.match(res.stderr, /晚于|时间倒流/);
  assert.equal(res.stderr.includes(inputRoot), false);
});

test('W10 CLI：新鲜度按目标主巡检执行时间精确边界/同日无负年龄/跨干净提交授权参考与恶意回读脱敏', () => {
  // 最后目标主巡检 2026-12-17T03:25:19.980Z，在 12-19T12:00 已 56.58h > 48h：merge 阻断并给出实际新鲜度时间
  const oldTargetMs = Date.parse('2026-12-17T03:25:19.980Z');
  let res = runCli(['--local-summary', fixtures.paths.oldLocalFresh, '--w09', fixtures.paths.oldBoundaryReport, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-19T12:00:00.000Z']);
  assert.equal(res.status, 20, res.stderr);
  let report = JSON.parse(res.stdout);
  let stale = report.findings.find((f) => f.ruleId === 'W09-STALE-EVIDENCE');
  assert.ok(stale);
  assert.equal(stale.severity, 'blocker');
  assert.equal(report.evidenceLedger.w09.freshnessAt, '2026-12-17T03:25:19.980Z');
  assert.equal(report.evidenceLedger.w09.freshnessAgeMs, Date.parse('2026-12-19T12:00:00.000Z') - oldTargetMs);
  assert.equal(report.evidenceLedger.w09.freshnessStale, true);
  // precheck 同过期仅警告（exit 10）
  res = runCli(['--local-summary', fixtures.paths.oldLocalFresh, '--w09', fixtures.paths.oldBoundaryReport, '--target-sha', TARGET, '--mode', 'precheck', '--now', '2026-12-19T12:00:00.000Z']);
  assert.equal(res.status, 10, res.stderr);
  report = JSON.parse(res.stdout);
  stale = report.findings.find((f) => f.ruleId === 'W09-STALE-EVIDENCE');
  assert.ok(stale);
  assert.equal(stale.severity, 'warning');
  // 同日评估：按实际执行时间 8.58h 正年龄，不出现日末 cutoff 负年龄，仍通过
  res = runCli(['--local-summary', fixtures.paths.oldLocalSameDay, '--w09', fixtures.paths.oldBoundaryReport, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-17T12:00:00.000Z']);
  assert.equal(res.status, 0, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'pass');
  assert.equal(report.evidenceLedger.w09.freshnessAt, '2026-12-17T03:25:19.980Z');
  assert.equal(report.evidenceLedger.w09.freshnessAgeMs, Date.parse('2026-12-17T12:00:00.000Z') - oldTargetMs);
  assert.equal(report.evidenceLedger.w09.freshnessAgeMs > 0, true);
  assert.equal(report.evidenceLedger.w09.freshnessStale, false);
  // 合法跨干净提交基线参考：同日归档旧基线 A 只作参考，目标 B 主轮次通过，不计旧基线预算/时效
  res = runCli(['--local-summary', fixtures.paths.crossLocal, '--w09', fixtures.paths.crossReport, '--target-sha', fixtures.crossB, '--mode', 'merge', '--now', EVAL_AT]);
  assert.equal(res.status, 0, res.stderr);
  report = JSON.parse(res.stdout);
  assert.equal(report.decision, 'pass');
  assert.equal(report.evidenceLedger.w09.baselineVersionMatch, 'cross-commit-authorized');
  assert.equal(report.evidenceLedger.w09.validTargetInitialRuns.length, 1);
  assert.equal(report.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(report.evidenceLedger.w09.freshnessAt, '2026-12-20T05:00:00.000Z');
  assert.equal(report.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), false);
  // 恶意/篡改上次报告作为 --previous：值含路径/标记也拒绝并脱敏退出码 1，不回显输入路径或哨兵
  const tampered = JSON.parse(fs.readFileSync(fixtures.paths.cleanNewReportW10, 'utf8'));
  tampered.inputs.w09Evidence.sourceLabel = '/Volumes/secret/SENTINEL_PATH';
  const tamperedPath = writeInput('tampered-prev.json', JSON.stringify(tampered));
  res = runCli(['--local-summary', fixtures.paths.localNewSummary, '--w09', fixtures.paths.cleanNewReport, '--previous', tamperedPath, '--target-sha', TARGET, '--mode', 'merge', '--now', '2026-12-21T14:00:30.000Z']);
  assert.equal(res.status, 1, res.stderr);
  assert.equal(res.stdout, '');
  assert.match(res.stderr, /^W10 门禁评估失败：/);
  assert.equal(res.stderr.includes('SENTINEL_PATH'), false);
  assert.equal(res.stderr.includes('/Volumes/'), false);
  assert.equal(res.stderr.includes(inputRoot), false);
});

test('W10 CLI：实际 W09 白名单产物缺证判定、输入/路径安全与脱敏错误', () => {
  // 生成真实 W09 白名单巡检产物（在当前工作树按真实执行/版本记录；仅用于验证 W10 对实际产物和缺证的判定）
  const w09OutRel = 'evidence/w10-cli-w09real-' + stamp;
  const w09Res = spawnSync(process.execPath, [W09_CLI, '--runs', '3', '--interval-ms', '100', '--retests', '0', '--out-dir', w09OutRel, '--task-id', 'w10w09real' + stamp.replace(/[^a-z0-9-]/g, '').slice(-8)], {
    cwd: ROOT, encoding: 'utf8', timeout: 45000,
    env: Object.assign({}, process.env, { NODE_PATH: process.env.NODE_PATH || '' })
  });
  assert.equal(w09Res.status, 0, w09Res.stderr);
  const w09Result = JSON.parse(w09Res.stdout);
  const w09Dir = path.join(ROOT, w09OutRel);
  const w09StatePath = path.join(w09Dir, w09Result.files.state);
  const w09ReportPath = path.join(w09Dir, w09Result.files.json);
  const w09Report = core.parseW09DailyReportText(fs.readFileSync(w09ReportPath, 'utf8')).report;
  const head = actualHead();
  const finished = new Date(Date.now() - 120000).toISOString();
  const started = new Date(Date.now() - 720000).toISOString();
  const localSummary = F.makeLocalSummary(core, { targetSha: head, startedAt: started, finishedAt: finished, suites: ['contracts', 'synthetic', 'art-preview'] });
  const localPath = writeInput('local-actual-w09.json', localSummary);
  const nowIso = new Date(Date.now() + 1000).toISOString();
  for (const w09Path of [w09ReportPath, w09StatePath]) {
    const res = runCli(['--local-summary', localPath, '--w09', w09Path, '--target-sha', head, '--mode', 'merge', '--now', nowIso]);
    assert.equal([20, 30].includes(res.status), true, 'actual W09 evidence + missing suite must not pass: ' + res.status + ' ' + res.stderr);
    const report = JSON.parse(res.stdout);
    assert.notEqual(report.decision, 'pass');
    assert.equal(report.findings.some((f) => f.ruleId === 'LOCAL-SUITE-MISSING' && f.objectAlias === 'native-workshop'), true);
    assert.equal(report.evidenceLedger.w09.provided, true);
    assert.equal(report.evidenceLedger.w09.validTargetInitialRuns.length + report.evidenceLedger.w09.invalidRuns.length + report.evidenceLedger.w09.referenceRuns.length > 0, true);
    if (w09Report.synthetic === false) {
      assert.equal(report.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC'), false);
    }
    const parsed = core.parseW10GateReportText(res.stdout);
    assert.equal(parsed.ok, true, JSON.stringify(parsed.errors || []));
    assert.equal(res.stdout.includes('/Volumes/'), false);
    assert.equal(res.stdout.includes('A-REF-01'), false);
  }
  // 输入/路径安全：符号链接、超限、目录、已有输出拒绝覆盖、越界输出、受保护命名
  const symlinkPath = path.join(inputRoot, 'local-symlink.json');
  fs.symlinkSync(fixtures.paths.localSummary, symlinkPath);
  const oversized = path.join(inputRoot, 'oversized-policy.json');
  fs.writeFileSync(oversized, 'x'.repeat(core.W10_MAX_POLICY_BYTES + 10));
  const existingOutRel = 'evidence/w10-cli-existing-' + stamp;
  fs.mkdirSync(path.join(ROOT, existingOutRel), { mode: 0o700 });
  fs.writeFileSync(path.join(ROOT, existingOutRel, 'keep.txt'), 'keep', { mode: 0o600 });
  const unsafeCases = [
    ['--local-summary', symlinkPath, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--now', EVAL_AT],
    ['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--policy', oversized, '--now', EVAL_AT],
    ['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--now', EVAL_AT, '--out-dir', 'evidence/../w10-cli-escape-' + stamp],
    ['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--now', EVAL_AT, '--out-dir', 'evidence/nested/w10-cli-nest-' + stamp],
    ['--local-summary', fixtures.paths.localSummary, '--w09', fixtures.paths.cleanReport, '--target-sha', TARGET, '--now', EVAL_AT, '--out-dir', existingOutRel]
  ];
  for (const args of unsafeCases) {
    const res = runCli(args);
    assert.equal(res.status, 1, args.join(' ') + ' -> ' + res.status + ' ' + res.stderr);
    assert.equal(res.stdout, '');
    assert.match(res.stderr, /^W10 门禁评估失败：/);
    assert.equal(res.stderr.includes('SENTINEL'), false);
    assert.equal(res.stderr.includes(inputRoot), false);
  }
  assert.equal(fs.readFileSync(path.join(ROOT, existingOutRel, 'keep.txt'), 'utf8'), 'keep');
  fs.unlinkSync(path.join(ROOT, existingOutRel, 'keep.txt'));
  fs.rmdirSync(path.join(ROOT, existingOutRel));
  // 清理 W09 真实产物自有目录
  cleanupOutputDir(w09OutRel, [w09Result.files.state, w09Result.files.markdown, w09Result.files.json]);
  // 收尾：无暂存残留
  assert.equal(fs.readdirSync(EVIDENCE).some((n) => n.startsWith('.w10-tmp-')), false);
});

test.after(() => {
  cleanupOwnDir(inputRoot);
});
