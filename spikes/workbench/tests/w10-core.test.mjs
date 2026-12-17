import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';
import * as F from './w10-fixtures.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const core = loadWorkbenchCore();
const TARGET = core.w08Sha256('w10-core-target-a').slice(0, 40);
const TARGET2 = core.w08Sha256('w10-core-target-b').slice(0, 40);
const EVAL_AT = '2026-12-21T12:00:00.000Z';

function baseRaw(overrides = {}) {
  const built = overrides.w09Input ? null : F.buildW09State(core, { targetSha: TARGET });
  return Object.assign({
    mode: 'merge',
    policy: core.w10DefaultPolicy(),
    targetSha: TARGET,
    evaluatedAt: EVAL_AT,
    localSummary: F.makeLocalSummary(core, { targetSha: TARGET }),
    w09Input: built ? built.report : null,
    waivers: null,
    previousReport: null
  }, overrides);
}

function evalReport(raw) {
  const res = core.w10EvaluateFromRawInputs(raw);
  assert.equal(res.ok, true, JSON.stringify(res.errors || res));
  return res.report;
}

function localAt(targetSha, finishedAt) {
  const ms = Date.parse(finishedAt);
  return F.makeLocalSummary(core, {
    targetSha,
    startedAt: new Date(ms - 10 * 60 * 1000).toISOString(),
    finishedAt
  });
}

function buildAt(options = {}) {
  const targetSha = options.targetSha || TARGET;
  const day = options.day || '2026-12-21';
  const targetAt = options.targetAt || (day + 'T11:00:00.000Z');
  const built = F.buildW09State(core, {
    targetSha, day, startMs: Date.parse(day + 'T01:00:00.000Z'), baselineRuns: 3,
    targetAt, targetTests: options.targetTests, targetReceiptOpts: options.targetReceiptOpts,
    baselineTests: options.baselineTests, includeTarget: options.includeTarget
  });
  return built;
}

function rawCase(options = {}) {
  const targetSha = options.targetSha || TARGET;
  const built = options.built || buildAt(options);
  const local = options.localSummary === undefined
    ? localAt(targetSha, options.localFinish || (options.day || '2026-12-21') + 'T11:30:00.000Z')
    : options.localSummary;
  return Object.assign({
    mode: options.mode || 'merge',
    policy: options.policy || core.w10DefaultPolicy(),
    targetSha,
    evaluatedAt: options.evaluatedAt || '2026-12-21T12:00:00.000Z',
    localSummary: local,
    w09Input: options.w09Input === undefined ? built.report : options.w09Input,
    w09Day: options.w09Day || null,
    waivers: options.waivers || null,
    previousReport: options.previousReport || null
  }, options.rawOverrides || {});
}

function mutateW09Inputs(report, mutateFn) {
  const inputs = JSON.parse(JSON.stringify(report.inputs));
  mutateFn(inputs.w09Evidence);
  const base = JSON.parse(JSON.stringify(inputs.w09Evidence));
  delete base.evidenceFingerprint;
  inputs.w09Evidence.evidenceFingerprint = core.w08Sha256(core.canonicalStringify(base));
  return inputs;
}

const SLOW_TESTS = F.defaultTests({
  A: [
    F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20),
    F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40),
    F.rec('A-REF-05', 'passed', 50)
  ]
});

test('W10 策略与门禁报告版本化校验：默认/严格策略、示例文件、单位/范围与边界拒绝', () => {
  const def = core.w10DefaultPolicy();
  assert.equal(def.format, core.W10_POLICY_FORMAT);
  assert.equal(def.rulesVersion, 'w10-rules/1');
  assert.equal(core.w10ValidatePolicy(def).ok, true);
  assert.equal(core.w10ValidatePolicy(core.w10StrictPolicy()).ok, true);
  const example = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'w10-policy-example.json'), 'utf8'));
  assert.equal(core.canonicalStringify(example), core.canonicalStringify(def), 'policy example must match core default');
  assert.equal(core.parseW10PolicyText(core.w10SerializePolicyJson(def)).ok, true);
  const badPolicy = core.w10DefaultPolicy();
  badPolicy.budgets[0].unit = 's';
  assert.equal(core.w10ValidatePolicy(badPolicy).ok, false);
  const badScope = core.w10DefaultPolicy();
  badScope.budgets[0].scope = 'per-line-run';
  assert.equal(core.w10ValidatePolicy(badScope).ok, false);
  const badLine = core.w10DefaultPolicy();
  badLine.budgets[0].line = 'V';
  assert.equal(core.w10ValidatePolicy(badLine).ok, false);
  const dupBudget = core.w10DefaultPolicy();
  dupBudget.budgets[1].budgetId = dupBudget.budgets[0].budgetId;
  assert.equal(core.w10ValidatePolicy(dupBudget).ok, false);
  const noBudget = core.w10DefaultPolicy();
  noBudget.budgets = [];
  assert.equal(core.w10ValidatePolicy(noBudget).ok, false);
  const badFresh = core.w10DefaultPolicy();
  badFresh.freshness.maxFutureSkewSeconds = 99999;
  assert.equal(core.w10ValidatePolicy(badFresh).ok, false);
  const badVersion = core.w10DefaultPolicy();
  badVersion.rulesVersion = 'w10-rules/9';
  assert.equal(core.w10ValidatePolicy(badVersion).ok, false);
  assert.equal(core.parseW10PolicyText('{"x":1}').ok, false);
  assert.equal(core.parseW10PolicyText('x'.repeat(core.W10_MAX_POLICY_BYTES + 1)).ok, false);
  const schemas = ['w10-gate-policy-v1.schema.json', 'w10-waivers-v1.schema.json', 'w10-gate-report-v1.schema.json'];
  for (const name of schemas) {
    const schema = JSON.parse(fs.readFileSync(path.join(ROOT, 'schema', name), 'utf8'));
    assert.equal(schema.$schema, 'https://json-schema.org/draft/2020-12/schema');
    assert.equal(schema.$id.startsWith('u-aetheria-w10-'), true);
  }
  const reportSchema = JSON.parse(fs.readFileSync(path.join(ROOT, 'schema', 'w10-gate-report-v1.schema.json'), 'utf8'));
  for (const key of ['reportType', 'decision', 'scoring', 'findings', 'waiverAudit', 'crossReportReview', 'evidenceLedger', 'inputs', 'reportFingerprint']) {
    assert.equal(reportSchema.required.includes(key), true, 'report schema missing ' + key);
  }
  assert.equal(reportSchema.properties.localAdviceOnly.const, true);
  assert.equal(reportSchema.properties.mergeAuthority.const, 'not-granted');
});

test('W10 正向可达路径：完整真实形状证据通过 exit 0，报告确定性回读且不授予权限/不泄漏', () => {
  const report = evalReport(baseRaw());
  assert.equal(report.decision, 'pass');
  assert.equal(report.exitCode, 0);
  assert.equal(report.scoring.riskScore, 100);
  assert.equal(report.scoring.grade, 'A');
  assert.equal(report.localAdviceOnly, true);
  assert.equal(report.mergeAuthority, 'not-granted');
  assert.equal(report.findings.length, 0);
  assert.equal(report.evidenceLedger.localSummary.localEvidenceReady, true);
  assert.equal(report.evidenceLedger.w09.validTargetInitialRuns.length, 1);
  assert.equal(report.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(report.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(report.evidenceLedger.w09.freshnessAgeHours, 32);
  assert.equal(report.evidenceLedger.w09.freshnessStale, false);
  assert.equal(report.evidenceLedger.w09.freshnessBasis, 'latest-valid-target-main-initial-run');
  assert.equal(report.evidenceLedger.budgets.passedCount, 4);
  assert.equal(report.knownGaps.map((g) => g.line).join(','), 'V,T,D,W');
  assert.equal(report.riskSummary.byLine.filter((l) => ['V', 'T', 'D', 'W'].includes(l.line)).every((l) => l.status === 'known-gap'), true);
  const json1 = core.w10SerializeGateReportJson(report);
  const json2 = core.w10SerializeGateReportJson(report);
  assert.equal(json1, json2);
  assert.ok(Buffer.byteLength(json1, 'utf8') <= core.W10_MAX_REPORT_BYTES);
  const md1 = core.w10RenderGateReportMarkdown(report);
  const md2 = core.w10RenderGateReportMarkdown(report);
  assert.equal(md1, md2);
  for (const needle of ['W10 工程质量门禁与自动化决策报告', '仅本地建议', 'mergeAuthority=not-granted', 'V/T/D/W', 'W09 现状', '评分与风险摘要']) {
    if (needle === 'W09 现状') continue;
    assert.equal(md1.includes(needle), true, 'markdown missing ' + needle);
  }
  assert.equal(md1.includes('绝不授予合并'), true);
  assert.equal(md1.includes('新鲜度（按最新有效目标主巡检实际执行时间）'), true);
  assert.equal(md1.includes('固定基线/历史参照轮次 3 个（仅参考，不计入当前缺证/预算/时效/目标通过）'), true);
  const parsed = core.parseW10GateReportText(json1);
  assert.equal(parsed.ok, true, JSON.stringify(parsed.errors || []));
  assert.equal(parsed.report.reportFingerprint, report.reportFingerprint);
  assert.equal(parsed.report.decision, 'pass');
  // 报告只内嵌归一化切片，不含 W09 完整状态/未来状态/原始 sentinel/绝对路径
  assert.equal(Object.prototype.hasOwnProperty.call(report.inputs.w09Evidence, 'state'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(report.inputs.w09Evidence, 'archive'), false);
  assert.equal(Object.prototype.hasOwnProperty.call(report.inputs, 'w09FullState'), false);
  for (const secret of ['/Volumes/', '/Users/', 'SENTINEL_RAW', 'A-REF-01']) {
    assert.equal(json1.includes(secret), false, 'report leaked ' + secret);
    assert.equal(md1.includes(secret), false, 'markdown leaked ' + secret);
  }
  // 合成演示样例永不通过
  const bundle = core.w10BuildSyntheticBundle();
  assert.ok(bundle);
  const demo = evalReport({
    mode: bundle.mode, policy: bundle.policy, targetSha: bundle.targetSha, evaluatedAt: bundle.evaluatedAt,
    localSummary: bundle.localSummary, w09Input: bundle.w09Input, waivers: bundle.waivers, previousReport: bundle.previousReport
  });
  assert.notEqual(demo.decision, 'pass');
  assert.notEqual(demo.exitCode, 0);
  assert.equal(demo.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC'), true);
  assert.equal(demo.findings.some((f) => f.ruleId === 'W09-SYNTHETIC-DEMO'), true);
  assert.equal(demo.waiverAudit.audit.some((a) => a.status === 'invalid'), true);
  assert.equal(demo.waiverAudit.audit.some((a) => a.status === 'expired'), true);
  assert.equal(demo.crossReportReview.available, true);
  assert.equal(core.parseW10GateReportText(core.w10SerializeGateReportJson(demo)).ok, true);
});

test('W10 预检与合并前：四组缺失/失败/矛盾/脏树/目标不符/过期/未来证据识别且硬规则不可豁免', () => {
  const target = TARGET;
  const cleanBuilt = F.buildW09State(core, { targetSha: target });
  const w09Input = cleanBuilt.report;
  // 缺本地检查摘要 -> 证据不足，W09 小套件不能替代全项目检查
  let r = evalReport(baseRaw({ localSummary: null }));
  assert.equal(r.decision, 'insufficient');
  assert.equal(r.exitCode, 30);
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-MISSING'), true);
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length > 0, true);
  assert.equal(r.scoring.riskScore <= 59, true);
  // 四组缺失/未运行
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, suites: ['contracts', 'synthetic', 'art-preview'] }) }));
  assert.equal(r.decision, 'insufficient');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUITE-MISSING' && f.objectAlias === 'native-workshop'), true);
  const missingResult = F.makeLocalSummary(core, { targetSha: target });
  delete missingResult.results.contracts;
  r = evalReport(baseRaw({ localSummary: missingResult, targetSha: target, w09Input }));
  assert.notEqual(r.decision, 'pass');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUITE-MISSING' && f.objectAlias === 'contracts'), true);
  // 失败组 -> 阻断
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, results: { 'art-preview': 2 } }) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.exitCode, 20);
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUITE-FAILED' && f.objectAlias === 'art-preview'), true);
  // 矛盾标记：声明组缺少结果（W08 矛盾 missing-result）
  const contradictory = F.makeLocalSummary(core, { targetSha: target });
  delete contradictory.results.contracts;
  r = evalReport(baseRaw({ localSummary: contradictory }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-CONTRADICTION' && f.facts.codes.includes('missing-result')), true);
  // 脏树 + 起止提交不同
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, dirty: true }) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-CHECKOUT-CLEAN'), true);
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, head: TARGET2 }) }));
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-TARGET-MISMATCH'), true);
  // 目标不符
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: TARGET2 }) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-TARGET-MISMATCH'), true);
  // 缺脚本指纹
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, omitScripts: ['contracts'] }) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SCRIPT-FINGERPRINT' && f.objectAlias === 'contracts'), true);
  // 合成演示摘要：不通过
  r = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, syntheticDemo: true }) }));
  assert.equal(r.decision, 'insufficient');
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC'), true);
  // 过期：precheck 警告 vs merge 阻断；硬规则不可豁免
  const staleSummary = F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-18T08:00:00.000Z', finishedAt: '2026-12-18T08:10:00.000Z' });
  const precheckStale = evalReport(baseRaw({ mode: 'precheck', localSummary: staleSummary }));
  assert.equal(precheckStale.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-STALE' && f.severity === 'warning'), true);
  assert.notEqual(precheckStale.decision, 'pass');
  const mergeStale = evalReport(baseRaw({ mode: 'merge', localSummary: staleSummary }));
  assert.equal(mergeStale.decision, 'blocked');
  assert.equal(mergeStale.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-STALE' && f.severity === 'blocker'), true);
  // 未来证据：precheck/merge 都阻断
  const futureSummary = F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-22T08:00:00.000Z', finishedAt: '2026-12-22T08:10:00.000Z' });
  const futureMerge = evalReport(baseRaw({ localSummary: futureSummary }));
  assert.equal(futureMerge.decision, 'blocked');
  assert.equal(futureMerge.findings.some((f) => f.ruleId === 'EVIDENCE-FUTURE'), true);
  // 硬规则豁免被拒绝且原阻断仍在
  const hardWaiver = F.makeWaivers(core, [{
    waiverId: 'WV-HARD-1', ruleId: 'LOCAL-SUITE-FAILED', line: 'A', targetAlias: '目标-A-DEMO', testAlias: null,
    scope: 'project-local-suite', targetCommit: target, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z',
    reason: '尝试越权豁免硬性检查'
  }]);
  const hardTry = evalReport(baseRaw({ localSummary: F.makeLocalSummary(core, { targetSha: target, results: { contracts: 1 } }), waivers: hardWaiver }));
  assert.equal(hardTry.decision, 'blocked');
  assert.equal(hardTry.waiverAudit.audit[0].status, 'invalid');
  assert.equal(hardTry.waiverAudit.audit[0].codes.includes('hard-rule-not-waivable'), true);
  assert.equal(hardTry.findings.some((f) => f.ruleId === 'LOCAL-SUITE-FAILED' && f.waived === false), true);
});

test('W10 W09 截止口径/真假通过：只用所选日末快照、不用未来内嵌状态；合成/回放/错SHA/脏树/缺测均不通过', () => {
  const target = TARGET;
  const start = Date.parse('2026-12-20T01:00:00.000Z');
  // 第 1 日：干净基线+目标轮次；第 2 日：真实失败 + 复验（不抹除） -> day1 日报通过、day2 日报阻断
  let state = null;
  for (let i = 0; i < 3; i += 1) {
    const res = F.applyReceipt(core, state, F.makeReceipt(core, 'w10-cut-base-' + i, new Date(start + i * 3600 * 1000).toISOString()), { targetSha: target });
    state = res.state;
  }
  const cleanTargetRes = F.applyReceipt(core, state, F.makeReceipt(core, 'w10-cut-target', new Date(start + 4 * 3600 * 1000).toISOString()), { targetSha: target });
  state = cleanTargetRes.state;
  const failTests = F.defaultTests({ A: [F.rec('A-REF-01', 'failed', 12), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const day2Start = Date.parse('2026-12-21T01:00:00.000Z');
  const failRes = F.applyReceipt(core, state, F.makeReceipt(core, 'w10-cut-fail', new Date(day2Start).toISOString(), failTests), { targetSha: target });
  state = failRes.state;
  const passTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 10.1), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const retestRes = F.applyReceipt(core, state, F.makeReceipt(core, 'w10-cut-rt', new Date(day2Start + 60000).toISOString(), passTests), { kind: 'retest', parentRoundKey: failRes.roundKey, targetSha: target });
  state = retestRes.state;
  const day1Report = core.w09BuildDailyReport(state, '2026-12-20').report;
  const day2Report = core.w09BuildDailyReport(state, '2026-12-21').report;
  assert.equal(day1Report.alerts.length, 0);
  assert.equal(day2Report.alerts.length >= 1, true);
  const localSummary = F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-22T02:00:00.000Z', finishedAt: '2026-12-22T02:10:00.000Z' });
  const evalAt = '2026-12-22T04:00:00.000Z';
  // day1 日报（内嵌完整状态含 day2 失败/复验）只按 day1 截止：不应被未来 day2 失败污染
  let r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: evalAt, localSummary, w09Input: day1Report, waivers: null, previousReport: null });
  assert.equal(r.decision, 'pass', 'day1 cutoff must not see future day2 failure');
  assert.equal(r.evidenceLedger.w09.day, '2026-12-20');
  assert.equal(r.evidenceLedger.w09.alertCounts.total, 0);
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T05:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessAgeHours, 47);
  assert.equal(r.evidenceLedger.w09.freshnessStale, false);
  // day2 日报阻断（真实失败，复验通过不抹除）
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: evalAt, localSummary, w09Input: day2Report, waivers: null, previousReport: null });
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-REAL-FAILURE'), true);
  // 同一完整状态按 W09 状态输入选择 day1（显式 w09Day）：不得用未来 day2 失败阻断，也不得用未来状态掩盖
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: evalAt, localSummary, w09Input: state, w09Day: '2026-12-20', waivers: null, previousReport: null });
  assert.equal(r.decision, 'pass');
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: evalAt, localSummary, w09Input: state, w09Day: '2026-12-21', waivers: null, previousReport: null });
  assert.equal(r.decision, 'blocked');
  // 相反：day1 日报含失败但内嵌完整状态有 day2 恢复，不得用未来恢复掩盖 day1 失败
  let stateRecovered = state;
  // 另建一个 day1 失败 + day2 恢复场景
  let s2 = null;
  for (let i = 0; i < 3; i += 1) s2 = F.applyReceipt(core, s2, F.makeReceipt(core, 'w10-rec-base-' + i, new Date(Date.parse('2026-12-20T01:00:00.000Z') + i * 3600 * 1000).toISOString()), { targetSha: target }).state;
  s2 = F.applyReceipt(core, s2, F.makeReceipt(core, 'w10-rec-fail', '2026-12-20T04:00:00.000Z', failTests), { targetSha: target }).state;
  s2 = F.applyReceipt(core, s2, F.makeReceipt(core, 'w10-rec-pass', '2026-12-21T01:00:00.000Z', passTests), { targetSha: target }).state;
  const recDay1 = core.w09BuildDailyReport(s2, '2026-12-20').report;
  const recDay2 = core.w09BuildDailyReport(s2, '2026-12-21').report;
  assert.equal(recDay1.alerts.some((a) => a.type === 'failure' && a.status !== 'recovered'), true);
  assert.equal(recDay2.alerts.some((a) => a.type === 'failure' && a.status === 'recovered'), true);
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-22T12:00:00.000Z', localSummary: F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-22T08:00:00.000Z', finishedAt: '2026-12-22T08:10:00.000Z' }), w09Input: recDay1, waivers: null, previousReport: null });
  assert.equal(r.decision, 'blocked', 'future recovery in embedded state must not mask day1 failure');
  // 合成演示永不通过
  const synth = core.w09BuildSyntheticState();
  const synthReport = core.w09BuildDailyReport(synth, '2026-12-19').report;
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-22T12:00:00.000Z', localSummary, w09Input: synthReport, waivers: null, previousReport: null });
  assert.notEqual(r.decision, 'pass');
  assert.notEqual(r.exitCode, 0);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-SYNTHETIC-DEMO'), true);
  // 错 SHA / 脏树 / 目标初始缺失（只有复验不能替代）
  const wrongTargetReport = F.buildW09State(core, { targetSha: target }).report;
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: TARGET2, evaluatedAt: '2026-12-22T12:00:00.000Z', localSummary: F.makeLocalSummary(core, { targetSha: TARGET2 }), w09Input: wrongTargetReport, waivers: null, previousReport: null });
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  // 脏树 W09
  const dirtyBuilt = F.buildW09State(core, { targetSha: target, version: F.versionFor(core, target, true), targetTests: F.defaultTests(), includeTarget: true });
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-22T12:00:00.000Z', localSummary, w09Input: dirtyBuilt.report, waivers: null, previousReport: null });
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-DIRTY-TREE'), true);
  // W09 缺测线/测试 -> 证据不足，不得冒充真实通过
  const missingLineBuilt = F.buildW09State(core, { targetSha: target, targetReceiptOpts: { omitLines: ['R'] } });
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-22T12:00:00.000Z', localSummary, w09Input: missingLineBuilt.report, waivers: null, previousReport: null });
  assert.notEqual(r.decision, 'pass');
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-COVERAGE-GAP'), true);
  // 只有复验轮次的所选日：不能替代初始目标轮次
  const sRetestOnly = F.buildW09State(core, { targetSha: target, includeTarget: false, baselineRuns: 3 });
  let sDay = null;
  for (let i = 0; i < 3; i += 1) sDay = F.applyReceipt(core, sDay, F.makeReceipt(core, 'w10-ro-base-' + i, new Date(Date.parse('2026-12-20T01:00:00.000Z') + i * 3600 * 1000).toISOString()), { targetSha: target }).state;
  const fRes = F.applyReceipt(core, sDay, F.makeReceipt(core, 'w10-ro-fail', '2026-12-20T04:00:00.000Z', failTests), { targetSha: target });
  sDay = fRes.state;
  sDay = F.applyReceipt(core, sDay, F.makeReceipt(core, 'w10-ro-rt', '2026-12-21T01:00:00.000Z', passTests), { kind: 'retest', parentRoundKey: fRes.roundKey, targetSha: target }).state;
  const rtOnlyDay = core.w09BuildDailyReport(sDay, '2026-12-21').report;
  assert.equal(rtOnlyDay.runs.every((run) => run.kind === 'retest'), true);
  const localRt = F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-22T02:00:00.000Z', finishedAt: '2026-12-22T02:10:00.000Z' });
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-22T04:00:00.000Z', localSummary: localRt, w09Input: rtOnlyDay, waivers: null, previousReport: null });
  assert.notEqual(r.decision, 'pass');
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length, 0);
  assert.equal(r.evidenceLedger.w09.retestRuns.length, 1);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-RUN'), true);
  // 未来 W09 日报（所选日超过评估 UTC 日）阻断
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-20T12:00:00.000Z', localSummary: F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-20T08:00:00.000Z', finishedAt: '2026-12-20T08:10:00.000Z' }), w09Input: day1Report, waivers: null, previousReport: null });
  // day1Report day=2026-12-20 == eval UTC day; generatedAt <= cutoff and maybe <= eval at 12:00 (last run 05:00) -> allowed
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-FUTURE-EVIDENCE'), false);
  r = evalReport({ mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-20T12:00:00.000Z', localSummary: F.makeLocalSummary(core, { targetSha: target, startedAt: '2026-12-20T08:00:00.000Z', finishedAt: '2026-12-20T08:10:00.000Z' }), w09Input: day2Report, waivers: null, previousReport: null });
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-FUTURE-EVIDENCE'), true);
});

test('W10 W09 新鲜度按最新有效目标主巡检实际执行时间：精确边界/错版本/基线/回放/未来/复验/历史不刷新且无负年龄', () => {
  // 精确 48h 边界：恰等于策略上限不算过期；+1ms 即过期（merge 阻断 / precheck 警告）
  const boundaryBuilt = buildAt({ day: '2026-12-20', targetAt: '2026-12-20T04:00:00.000Z' });
  const exactLocal = localAt(TARGET, '2026-12-22T02:00:00.000Z');
  let r = evalReport(rawCase({ built: boundaryBuilt, localSummary: exactLocal, evaluatedAt: '2026-12-22T04:00:00.000Z' }));
  assert.equal(r.decision, 'pass');
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs, 48 * 3600000);
  assert.equal(r.evidenceLedger.w09.freshnessAgeHours, 48);
  assert.equal(r.evidenceLedger.w09.freshnessStale, false);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), false);
  const overLocal = localAt(TARGET, '2026-12-22T02:10:00.000Z');
  r = evalReport(rawCase({ built: boundaryBuilt, localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.exitCode, 20);
  const staleMerge = r.findings.find((f) => f.ruleId === 'W09-STALE-EVIDENCE');
  assert.ok(staleMerge);
  assert.equal(staleMerge.severity, 'blocker');
  assert.equal(staleMerge.observed.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(staleMerge.observed.ageMs, 48 * 3600000 + 1);
  assert.equal(staleMerge.threshold.maxAgeMs, 48 * 3600000);
  assert.equal(staleMerge.facts.freshnessBasis, 'latest-valid-target-main-initial-run');
  assert.equal(r.evidenceLedger.w09.freshnessStale, true);
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs, 48 * 3600000 + 1);
  r = evalReport(rawCase({ built: boundaryBuilt, localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z', mode: 'precheck' }));
  const staleWarn = r.findings.find((f) => f.ruleId === 'W09-STALE-EVIDENCE');
  assert.ok(staleWarn);
  assert.equal(staleWarn.severity, 'warning');
  assert.equal(r.decision, 'warn');
  assert.equal(r.exitCode, 10);
  // 同日评估不再用日末 cutoff 产生负年龄：按 04:00 实际执行时间为 8h 正年龄
  r = evalReport(rawCase({ built: boundaryBuilt, localSummary: localAt(TARGET, '2026-12-20T11:50:00.000Z'), evaluatedAt: '2026-12-20T12:00:00.000Z' }));
  assert.equal(r.decision, 'pass');
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs, 8 * 3600000);
  assert.equal(r.evidenceLedger.w09.freshnessAgeHours, 8);
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs >= 0, true);
  // 复现实测口径：最后实际执行 2026-12-17T03:25:19.980Z，在 12-19T12:00 已 56.58h > 48h
  const reproBuilt = buildAt({ day: '2026-12-17', targetAt: '2026-12-17T03:25:19.980Z' });
  r = evalReport(rawCase({ built: reproBuilt, localSummary: localAt(TARGET, '2026-12-19T11:30:00.000Z'), evaluatedAt: '2026-12-19T12:00:00.000Z' }));
  assert.equal(r.decision, 'blocked');
  const reproStale = r.findings.find((f) => f.ruleId === 'W09-STALE-EVIDENCE');
  assert.ok(reproStale);
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-17T03:25:19.980Z');
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs, Date.parse('2026-12-19T12:00:00.000Z') - Date.parse('2026-12-17T03:25:19.980Z'));
  // 基线轮次（即使时间更晚）不能刷新新鲜度；目标主轮次仍为 04:00 且过期
  const staleCleanReport = evalReport(rawCase({ built: boundaryBuilt, localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  const baselineMutated = mutateW09Inputs(staleCleanReport, (ev) => {
    const baseRun = ev.runs.find((run) => run.isBaselineRun === true);
    assert.ok(baseRun);
    baseRun.generatedAt = '2026-12-20T20:00:00.000Z';
  });
  const baseRes = core.w10EvaluateNormalizedInputs(baselineMutated);
  assert.equal(baseRes.ok, true, JSON.stringify(baseRes.errors || baseRes));
  assert.equal(baseRes.report.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(baseRes.report.evidenceLedger.w09.freshnessStale, true);
  assert.equal(baseRes.report.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  // 仅固定基线轮次、无实际目标主轮次：参考轮次不计入目标通过/时效/预算，必须证据不足而非通过
  const baselineOnly = buildAt({ day: '2026-12-20', includeTarget: false });
  r = evalReport(rawCase({ built: baselineOnly, localSummary: localAt(TARGET, '2026-12-20T08:10:00.000Z'), evaluatedAt: '2026-12-20T12:00:00.000Z' }));
  assert.equal(r.decision, 'insufficient');
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length, 0);
  assert.equal(r.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(r.evidenceLedger.w09.freshnessAt, null);
  assert.equal(r.evidenceLedger.w09.freshnessBasis, 'unavailable');
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-RUN'), true);
  assert.equal(r.evidenceLedger.budgets.entries.every((b) => b.status === 'gap' || b.status === 'missing'), true);
  // 错版本（更晚）轮次不能刷新新鲜度
  let later = F.applyReceipt(core, boundaryBuilt.state, F.makeReceipt(core, 'w10-wrong-late', '2026-12-20T20:00:00.000Z'), { version: F.versionFor(core, TARGET2) });
  let laterReport = core.w09BuildDailyReport(later.state, '2026-12-20').report;
  r = evalReport(rawCase({ built: boundaryBuilt, w09Input: laterReport, localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessStale, true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  // 脏树（更晚）轮次不能刷新新鲜度
  later = F.applyReceipt(core, boundaryBuilt.state, F.makeReceipt(core, 'w10-dirty-late', '2026-12-20T20:00:00.000Z'), { version: F.versionFor(core, TARGET, true) });
  laterReport = core.w09BuildDailyReport(later.state, '2026-12-20').report;
  r = evalReport(rawCase({ built: boundaryBuilt, w09Input: laterReport, localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessStale, true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-DIRTY-TREE'), true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  // 回放轮次（更晚，executed=false）不能刷新新鲜度
  const replayInputs = mutateW09Inputs(staleCleanReport, (ev) => {
    const targetRun = ev.runs.find((run) => run.isBaselineRun === false);
    assert.ok(targetRun);
    const replay = JSON.parse(JSON.stringify(targetRun));
    replay.roundKey = core.w08Sha256('w10-replay-late-round');
    replay.roundAlias = '轮次-09';
    replay.generatedAt = '2026-12-20T20:00:00.000Z';
    replay.executed = false;
    replay.kind = 'initial';
    replay.parentRoundKey = null;
    replay.parentRoundAlias = null;
    ev.runs.push(replay);
  });
  const replayRes = core.w10EvaluateNormalizedInputs(replayInputs);
  assert.equal(replayRes.ok, true, JSON.stringify(replayRes.errors || replayRes));
  assert.equal(replayRes.report.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(replayRes.report.evidenceLedger.w09.freshnessStale, true);
  assert.equal(replayRes.report.findings.some((f) => f.ruleId === 'W09-NOT-EXECUTED'), true);
  assert.equal(replayRes.report.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  // 复验轮次（更晚，kind=retest）不能刷新新鲜度，且不计入有效目标初始轮次
  const retestInputs = mutateW09Inputs(staleCleanReport, (ev) => {
    const targetRun = ev.runs.find((run) => run.isBaselineRun === false);
    assert.ok(targetRun);
    const retest = JSON.parse(JSON.stringify(targetRun));
    retest.roundKey = core.w08Sha256('w10-retest-late-round');
    retest.roundAlias = '轮次-10';
    retest.generatedAt = '2026-12-20T20:00:00.000Z';
    retest.kind = 'retest';
    retest.parentRoundKey = targetRun.roundKey;
    retest.parentRoundAlias = targetRun.roundAlias;
    retest.archiveFound = false;
    ev.runs.push(retest);
  });
  const retestRes = core.w10EvaluateNormalizedInputs(retestInputs);
  assert.equal(retestRes.ok, true, JSON.stringify(retestRes.errors || retestRes));
  assert.equal(retestRes.report.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(retestRes.report.evidenceLedger.w09.freshnessStale, true);
  assert.equal(retestRes.report.evidenceLedger.w09.retestRuns.length, 1);
  assert.equal(retestRes.report.evidenceLedger.w09.validTargetInitialRuns.length, 1);
  assert.equal(retestRes.report.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  // 未来轮次（超出允许时钟偏移）不能刷新新鲜度；精确偏移边界前 1ms 的“未来”轮次被忽略，
  // 边界内/allowed 轮次使用且年龄不为负
  const futureBase = buildAt({ day: '2026-12-20', targetAt: '2026-12-20T04:00:00.000Z' });
  const futureState = F.applyReceipt(core, futureBase.state, F.makeReceipt(core, 'w10-future-target', '2026-12-20T22:01:00.000Z'), { targetSha: TARGET }).state;
  const futureReport = core.w09BuildDailyReport(futureState, '2026-12-20').report;
  // 22:01:00 == 22:00:00 + 60s 精确边界：不判未来；年龄按 0 处理（不出现负年龄）
  r = evalReport(rawCase({ built: futureBase, w09Input: futureReport, localSummary: localAt(TARGET, '2026-12-20T21:50:00.000Z'), evaluatedAt: '2026-12-20T22:00:00.000Z' }));
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-FUTURE-EVIDENCE'), false);
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T22:01:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs, 0);
  assert.equal(r.evidenceLedger.w09.freshnessAgeHours, 0);
  assert.equal(r.evidenceLedger.w09.freshnessStale, false);
  assert.equal(r.decision, 'pass');
  // 22:01:00 == 21:59:59.999 + 60.001s 超出偏移：未来证据阻断且不能把 freshness 刷新到未来；仍用 04:00
  r = evalReport(rawCase({ built: futureBase, w09Input: futureReport, localSummary: localAt(TARGET, '2026-12-20T21:50:00.000Z'), evaluatedAt: '2026-12-20T21:59:59.999Z' }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-FUTURE-EVIDENCE'), true);
  assert.equal(r.evidenceLedger.w09.freshnessFuture, true);
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessAgeMs >= 0, true);
  assert.equal(r.evidenceLedger.w09.freshnessStale, false);
  // 历史输入按所选日当时证据：未来日轮次不得刷新所选历史日新鲜度
  const day1State = boundaryBuilt.state;
  const day2State = F.applyReceipt(core, day1State, F.makeReceipt(core, 'w10-day2-target', '2026-12-21T13:00:00.000Z'), { targetSha: TARGET }).state;
  r = evalReport(rawCase({ built: boundaryBuilt, w09Input: day2State, w09Day: '2026-12-20', localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  assert.equal(r.evidenceLedger.w09.day, '2026-12-20');
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T04:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessStale, true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  const day2Report = core.w09BuildDailyReport(day2State, '2026-12-21').report;
  r = evalReport(rawCase({ built: boundaryBuilt, w09Input: day2State, w09Day: '2026-12-21', localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-21T13:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessStale, false);
  assert.equal(r.decision, 'pass');
  // 旧日日报内嵌完整状态含未来日轮次时，仍只按所选日当时的证据评估
  r = evalReport(rawCase({ built: boundaryBuilt, w09Input: day2Report, w09Day: null, localSummary: overLocal, evaluatedAt: '2026-12-22T04:00:00.001Z' }));
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-21T13:00:00.000Z');
  assert.equal(r.decision, 'pass');
});

test('W10 合法跨干净提交固定基线参考轮次仅作参考：不补缺证/预算/时效/目标通过；未授权/错版本/无实际目标/复验路径严格拒绝', () => {
  const A = core.w08Sha256('w10-cross-commit-A').slice(0, 40);
  const B = core.w08Sha256('w10-cross-commit-B').slice(0, 40);
  const C = core.w08Sha256('w10-cross-commit-C').slice(0, 40);
  const DAY = '2026-12-20';
  const EVAL = '2026-12-21T12:00:00.000Z';
  function makeCross(options = {}) {
    const day = options.day || DAY;
    const targetB = options.targetB || B;
    const baselineTests = options.baselineTests || F.defaultTests();
    const targetTests = options.targetTests || F.defaultTests();
    const base = F.buildW09State(core, {
      targetSha: A, startMs: Date.parse(day + 'T01:00:00.000Z'), baselineRuns: 3,
      includeTarget: false, day, baselineTests
    });
    const receipt = F.makeReceipt(core, 'w10-cross-target-' + (options.stamp || 'ok'), day + 'T05:00:00.000Z', targetTests);
    const cross = F.applyReceipt(core, base.state, receipt, {
      targetSha: targetB,
      version: F.versionFor(core, targetB),
      crossCommitBaselineSha: options.authorized === false ? null : A
    });
    const report = core.w09BuildDailyReport(cross.state, day).report;
    return { baseState: base.state, state: cross.state, report, targetRoundKey: cross.roundKey, targetSha: targetB };
  }
  // 同日干净跨提交完整正例：3 个旧基线 A 轮次仅参考，目标 B 主轮次计入并通过
  const positive = makeCross();
  assert.equal(positive.report.comparisonCommits.crossCommit, true);
  assert.equal(positive.report.comparisonCommits.baseline.gitCommit, A);
  assert.equal(positive.report.comparisonCommits.runs.some((x) => x.gitCommit === B && x.crossCommitAuthorized === true), true);
  let r = evalReport(rawCase({
    targetSha: B, built: { report: positive.report },
    localSummary: localAt(B, '2026-12-21T08:10:00.000Z'), evaluatedAt: EVAL
  }));
  assert.equal(r.decision, 'pass');
  assert.equal(r.exitCode, 0);
  assert.equal(r.evidenceLedger.w09.baselineVersionMatch, 'cross-commit-authorized');
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length, 1);
  assert.equal(r.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(r.evidenceLedger.w09.referenceRuns.every((x) => x.reason === 'authorized-cross-commit-baseline-reference'), true);
  assert.equal(r.evidenceLedger.w09.referenceRuns.every((x) => x.version.gitCommit === A && x.version.gitDirty === false), true);
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T05:00:00.000Z');
  assert.equal(r.evidenceLedger.w09.freshnessStale, false);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), false);
  assert.equal(r.evidenceLedger.budgets.passedCount, 4);
  assert.equal(core.parseW10GateReportText(core.w10SerializeGateReportJson(r)).ok, true);
  // 旧基线参考轮次（即使测试耗时超预算）不计入预算/覆盖/目标通过，且不能刷新新鲜度
  const slowBaseline = makeCross({ baselineTests: SLOW_TESTS, stamp: 'slowbase' });
  r = evalReport(rawCase({
    targetSha: B, built: { report: slowBaseline.report },
    localSummary: localAt(B, '2026-12-21T08:10:00.000Z'), evaluatedAt: EVAL
  }));
  assert.equal(r.decision, 'pass');
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length, 1);
  assert.equal(r.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(r.findings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION'), false);
  const durationBudget = r.evidenceLedger.budgets.entries.find((b) => b.budgetId === 'BUDGET-TEST-DURATION');
  assert.equal(durationBudget.observations, 8);
  assert.equal(r.evidenceLedger.w09.freshnessAt, '2026-12-20T05:00:00.000Z');
  // 未显式授权：旧基线 A 轮次不是合法参考，严格拒绝（W09 兼容性/错 SHA 阻断）
  const unauthorized = makeCross({ authorized: false, stamp: 'unauth' });
  assert.equal(unauthorized.report.comparisonCommits.crossCommit, false);
  r = evalReport(rawCase({
    targetSha: B, built: { report: unauthorized.report },
    localSummary: localAt(B, '2026-12-21T08:10:00.000Z'), evaluatedAt: EVAL
  }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.evidenceLedger.w09.referenceRuns.length, 0);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-COMPATIBILITY'), true);
  // 目标为未授权新提交 C：旧 A 基线与 B 轮次均不得当参考/目标通过，严格阻断
  r = evalReport(rawCase({
    targetSha: C, built: { report: positive.report },
    localSummary: localAt(C, '2026-12-21T08:10:00.000Z'), evaluatedAt: EVAL
  }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length, 0);
  assert.equal(r.evidenceLedger.w09.referenceRuns.length, 0);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-BASELINE-VERSION'), true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  // 旧基线参考轮次绑定被篡改为错提交/脏树：不再合法参考，严格拒绝
  const positiveReport = evalReport(rawCase({
    targetSha: B, built: { report: positive.report },
    localSummary: localAt(B, '2026-12-21T08:10:00.000Z'), evaluatedAt: EVAL
  }));
  let mutatedInputs = mutateW09Inputs(positiveReport, (ev) => {
    const refRun = ev.runs.find((run) => run.isBaselineRun === true && run.version.gitCommit === A);
    assert.ok(refRun);
    refRun.version.gitCommit = C;
  });
  let mutRes = core.w10EvaluateNormalizedInputs(mutatedInputs);
  assert.equal(mutRes.ok, true, JSON.stringify(mutRes.errors || mutRes));
  assert.equal(mutRes.report.decision, 'blocked');
  assert.equal(mutRes.report.evidenceLedger.w09.referenceRuns.length, 2);
  assert.equal(mutRes.report.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  mutatedInputs = mutateW09Inputs(positiveReport, (ev) => {
    const refRun = ev.runs.find((run) => run.isBaselineRun === true);
    assert.ok(refRun);
    refRun.version.gitDirty = true;
  });
  mutRes = core.w10EvaluateNormalizedInputs(mutatedInputs);
  assert.equal(mutRes.ok, true, JSON.stringify(mutRes.errors || mutRes));
  assert.equal(mutRes.report.decision, 'blocked');
  assert.equal(mutRes.report.evidenceLedger.w09.referenceRuns.length, 2);
  assert.equal(mutRes.report.findings.some((f) => f.ruleId === 'W09-DIRTY-TREE'), true);
  // 无实际目标主轮次：仅旧基线（无授权）或授权元数据但删除目标 B 轮次，均不得通过
  const baselineOnlyA = F.buildW09State(core, { targetSha: A, startMs: Date.parse(DAY + 'T01:00:00.000Z'), baselineRuns: 3, includeTarget: false, day: DAY });
  r = evalReport(rawCase({
    targetSha: B, built: { report: baselineOnlyA.report },
    localSummary: localAt(B, '2026-12-21T08:10:00.000Z'), evaluatedAt: EVAL
  }));
  assert.notEqual(r.decision, 'pass');
  assert.equal(r.decision, 'blocked');
  assert.equal(r.evidenceLedger.w09.validTargetInitialRuns.length, 0);
  assert.equal(r.evidenceLedger.w09.freshnessAt, null);
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  const noTargetInputs = mutateW09Inputs(positiveReport, (ev) => {
    ev.runs = ev.runs.filter((run) => !(run.version.gitCommit === B && run.isBaselineRun === false));
    assert.equal(ev.runs.length, 3);
  });
  mutRes = core.w10EvaluateNormalizedInputs(noTargetInputs);
  assert.equal(mutRes.ok, true, JSON.stringify(mutRes.errors || mutRes));
  assert.equal(mutRes.report.decision, 'blocked');
  assert.equal(mutRes.report.evidenceLedger.w09.validTargetInitialRuns.length, 0);
  assert.equal(mutRes.report.evidenceLedger.w09.referenceRuns.length, 0);
  assert.equal(mutRes.report.evidenceLedger.w09.freshnessAt, null);
  assert.equal(mutRes.report.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
  // 复验路径：合法跨提交正例追加更晚目标 B 复验轮 -> 仅记录复验，不刷新新鲜度/不替代主轮次，仍通过
  const withRetest = mutateW09Inputs(positiveReport, (ev) => {
    const targetRun = ev.runs.find((run) => run.version.gitCommit === B && run.isBaselineRun === false);
    assert.ok(targetRun);
    const retest = JSON.parse(JSON.stringify(targetRun));
    retest.roundKey = core.w08Sha256('w10-cross-retest-round');
    retest.roundAlias = '轮次-10';
    retest.kind = 'retest';
    retest.parentRoundKey = targetRun.roundKey;
    retest.parentRoundAlias = targetRun.roundAlias;
    retest.generatedAt = '2026-12-20T06:30:00.000Z';
    retest.archiveFound = false;
    ev.runs.push(retest);
  });
  mutRes = core.w10EvaluateNormalizedInputs(withRetest);
  assert.equal(mutRes.ok, true, JSON.stringify(mutRes.errors || mutRes));
  assert.equal(mutRes.report.decision, 'pass');
  assert.equal(mutRes.report.evidenceLedger.w09.validTargetInitialRuns.length, 1);
  assert.equal(mutRes.report.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(mutRes.report.evidenceLedger.w09.retestRuns.length, 1);
  assert.equal(mutRes.report.evidenceLedger.w09.freshnessAt, '2026-12-20T05:00:00.000Z');
  assert.equal(mutRes.report.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), false);
  // 只有目标复验轮 + 旧基线参考、无当前目标主轮次：不得把复验当目标通过，参考也失去合法性
  const retestOnlyInputs = mutateW09Inputs(positiveReport, (ev) => {
    const targetRun = ev.runs.find((run) => run.version.gitCommit === B && run.isBaselineRun === false);
    assert.ok(targetRun);
    const retest = JSON.parse(JSON.stringify(targetRun));
    retest.roundKey = core.w08Sha256('w10-cross-retest-only');
    retest.roundAlias = '轮次-10';
    retest.kind = 'retest';
    retest.parentRoundKey = targetRun.roundKey;
    retest.parentRoundAlias = targetRun.roundAlias;
    retest.generatedAt = '2026-12-20T06:30:00.000Z';
    retest.archiveFound = false;
    ev.runs = ev.runs.filter((run) => run.roundKey !== targetRun.roundKey);
    ev.runs.push(retest);
  });
  mutRes = core.w10EvaluateNormalizedInputs(retestOnlyInputs);
  assert.equal(mutRes.ok, true, JSON.stringify(mutRes.errors || mutRes));
  assert.notEqual(mutRes.report.decision, 'pass');
  assert.equal(mutRes.report.decision, 'blocked');
  assert.equal(mutRes.report.evidenceLedger.w09.validTargetInitialRuns.length, 0);
  assert.equal(mutRes.report.evidenceLedger.w09.retestRuns.length, 1);
  assert.equal(mutRes.report.evidenceLedger.w09.referenceRuns.length, 0);
  assert.equal(mutRes.report.evidenceLedger.w09.freshnessAt, null);
  assert.equal(mutRes.report.findings.some((f) => f.ruleId === 'W09-TARGET-RUN'), true);
  assert.equal(mutRes.report.findings.some((f) => f.ruleId === 'W09-TARGET-MISMATCH'), true);
});

test('W10 预算/资源阈值与口径：实际指标、单位/范围、缺口不补零、W09 未确认/确认回归/恢复处理', () => {
  const target = TARGET;
  const localSummary = F.makeLocalSummary(core, { targetSha: target });
  const rawBase = { mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: EVAL_AT, localSummary, waivers: null, previousReport: null };
  // 超测试耗时阈值 + 持续变慢确认
  const slowTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const slowBuilt = F.buildW09State(core, { targetSha: target, targetTests: slowTests });
  let r = evalReport(Object.assign({}, rawBase, { w09Input: slowBuilt.report }));
  assert.equal(r.decision, 'blocked');
  const bf = r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  assert.ok(bf);
  assert.equal(bf.line, 'A');
  assert.equal(bf.scope, 'per-test');
  assert.equal(bf.observed.unit, 'ms');
  assert.equal(bf.observed.value, 2500);
  assert.equal(bf.threshold.value, 2000);
  assert.equal(bf.evidenceRefs.length > 0, true);
  assert.equal(bf.action.includes('豁免'), true);
  assert.equal(bf.reviewSuggestion.length > 0, true);
  // 稳定编号跨重复评估一致
  const rAgain = evalReport(Object.assign({}, rawBase, { w09Input: slowBuilt.report }));
  assert.equal(rAgain.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION').findingId, bf.findingId);
  // 未确认性能变慢（W09 单次 slowdown pending）-> 警告，不冒充确认回归
  const mildSlowTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 100), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const mildSlow = F.buildW09State(core, { targetSha: target, targetTests: mildSlowTests });
  r = evalReport(Object.assign({}, rawBase, { w09Input: mildSlow.report }));
  assert.equal(r.decision, 'warn');
  assert.equal(r.exitCode, 10);
  const sf = r.findings.find((f) => f.ruleId === 'W09-SLOWDOWN');
  assert.ok(sf);
  assert.equal(sf.rawSeverity, 'warning');
  assert.equal(r.evidenceLedger.w09.alertLedger.some((a) => a.type === 'slowdown' && a.handling === 'warning-slowdown-pending'), true);
  // 确认回归（连续两轮变慢）-> 阻断可豁免
  const slowStateRes = F.applyReceipt(core, mildSlow.state, F.makeReceipt(core, 'w10-slow-2', '2026-12-20T06:00:00.000Z', mildSlowTests), { targetSha: target });
  const slowReport2 = core.w09BuildDailyReport(slowStateRes.state, '2026-12-20').report;
  r = evalReport(Object.assign({}, rawBase, { w09Input: slowReport2 }));
  assert.equal(r.decision, 'blocked');
  const sf2 = r.findings.find((f) => f.ruleId === 'W09-SLOWDOWN');
  assert.equal(sf2.rawSeverity, 'blocker');
  assert.equal(sf2.waivable, true);
  // 已恢复性能告警不阻断（恢复需要无缺口有效通过）
  const recoveredRes = F.applyReceipt(core, slowStateRes.state, F.makeReceipt(core, 'w10-slow-recover', '2026-12-20T07:00:00.000Z', F.defaultTests()), { targetSha: target });
  const recoveredReport = core.w09BuildDailyReport(recoveredRes.state, '2026-12-20').report;
  r = evalReport(Object.assign({}, rawBase, { w09Input: recoveredReport }));
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-SLOWDOWN'), false);
  assert.equal(r.decision, 'pass');
  // 资源缺失 -> 缺口不可补零（不是通过，也不是 0 值通过）
  const noRes = F.buildW09State(core, { targetSha: target, targetReceiptOpts: { lineOpts: { A: { resourceAvailable: false } } } });
  r = evalReport(Object.assign({}, rawBase, { w09Input: noRes.report }));
  assert.notEqual(r.decision, 'pass');
  assert.equal(r.findings.some((f) => f.ruleId === 'W10-METRIC-GAP' && f.facts && f.facts.reason === 'resource-unavailable' && f.facts.line === 'A'), true);
  assert.equal(r.evidenceLedger.budgets.entries.some((b) => b.budgetId === 'BUDGET-RSS' && b.status === 'gap'), true);
  // 单位不兼容 / CPU 口径不兼容 -> 缺口（通过归一化切片模拟非可比口径）
  const cleanReportForMutate = evalReport(Object.assign({}, rawBase, { w09Input: F.buildW09State(core, { targetSha: target }).report }));
  function mutateNormalized(raw, mutateEvidence) {
    const base = JSON.parse(JSON.stringify(raw));
    // 使用合法归一化输入构造基线，再修改目标行 resource 字段并重算切片指纹
    const cleanInputs = JSON.parse(JSON.stringify(cleanReportForMutate.inputs));
    mutateEvidence(cleanInputs.w09Evidence);
    const evBase = JSON.parse(JSON.stringify(cleanInputs.w09Evidence));
    delete evBase.evidenceFingerprint;
    cleanInputs.w09Evidence.evidenceFingerprint = core.w08Sha256(core.canonicalStringify(evBase));
    return cleanInputs;
  }
  const targetRunIndex = cleanReportForMutate.inputs.w09Evidence.runs.findIndex((run) => run.isBaselineRun === false && run.version.gitCommit === target);
  assert.equal(targetRunIndex >= 0, true);
  let mutated = mutateNormalized(null, (ev) => { ev.runs[targetRunIndex].lines[0].resource.rssUnit = 'bytes'; });
  const resUnit = core.w10EvaluateNormalizedInputs(mutated);
  assert.equal(resUnit.ok, true, JSON.stringify(resUnit.errors || resUnit));
  assert.equal(resUnit.report.findings.some((f) => f.ruleId === 'W10-METRIC-GAP' && f.facts.reason === 'unit-mismatch' && f.facts.budgetId === 'BUDGET-RSS'), true);
  assert.notEqual(resUnit.report.decision, 'pass');
  mutated = mutateNormalized(null, (ev) => { ev.runs[targetRunIndex].lines[0].resource.cpuBasis = 'wall-clock'; });
  const resCpu = core.w10EvaluateNormalizedInputs(mutated);
  assert.equal(resCpu.ok, true, JSON.stringify(resCpu.errors || resCpu));
  assert.equal(resCpu.report.findings.some((f) => f.ruleId === 'W10-METRIC-GAP' && f.facts.reason === 'cpu-basis-mismatch'), true);
  assert.notEqual(resCpu.report.decision, 'pass');
  // 资源阈值超限（CPU/RSS）-> 预算发现
  const highRes = F.buildW09State(core, { targetSha: target, targetReceiptOpts: { lineOpts: { A: { resourceSummary: { cpuAvgPct: 95, memoryPeakMB: 900, cpuTimeMs: 20 } } } } });
  r = evalReport(Object.assign({}, rawBase, { w09Input: highRes.report }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.findings.some((f) => f.ruleId === 'BUDGET-CPU-AVG' && f.observed.value === 95 && f.threshold.unit === 'pct'), true);
  assert.equal(r.findings.some((f) => f.ruleId === 'BUDGET-RSS' && f.observed.value === 900 && f.threshold.unit === 'MB'), true);
  // 资源范围不一致 -> 缺口（同一对象两个有效目标主轮次资源范围不一致，通过归一化切片模拟）
  let scopeMutated = mutateNormalized(null, (ev) => {
    const targetRun = ev.runs[targetRunIndex];
    const second = JSON.parse(JSON.stringify(targetRun));
    second.roundKey = core.w08Sha256('w10-scope-second-target-run');
    second.roundAlias = '轮次-06';
    second.generatedAt = '2026-12-20T05:00:00.000Z';
    second.lines[0].resource.scope = 'synthetic';
    ev.runs.push(second);
  });
  const scopeRes = core.w10EvaluateNormalizedInputs(scopeMutated);
  assert.equal(scopeRes.ok, true, JSON.stringify(scopeRes.errors || scopeRes));
  assert.equal(scopeRes.report.findings.some((f) => f.ruleId === 'W10-METRIC-GAP' && f.facts.reason === 'scope-inconsistent'), true);
  assert.notEqual(scopeRes.report.decision, 'pass');
  // 自定义策略：仅 R 线预算 + 更严格阈值；策略变化导致连续性 untested
  const customPolicy = core.w10DefaultPolicy();
  customPolicy.policyId = 'w10-core-custom-gate';
  customPolicy.budgets = [
    { budgetId: 'BUDGET-R-TEST', metric: 'test-duration-ms', unit: 'ms', scope: 'per-test', line: 'R', threshold: 5, severity: 'warning' }
  ];
  r = evalReport(Object.assign({}, rawBase, { policy: customPolicy, w09Input: F.buildW09State(core, { targetSha: target }).report }));
  assert.equal(r.decision, 'warn');
  assert.equal(r.exitCode, 10);
  assert.equal(r.findings.some((f) => f.ruleId === 'BUDGET-R-TEST' && f.line === 'R' && f.observed.value === 8 && f.rawSeverity === 'warning'), true);
  // 超阈值预算 waiver 精确应用：只降为警告，不改变事实/不计修复，仍不能 pass
  const wSlow = F.makeWaivers(core, [{
    waiverId: 'WV-BUDGET-1', ruleId: 'BUDGET-TEST-DURATION', line: bf.line,
    targetAlias: bf.targetAlias, testAlias: bf.testAlias, scope: bf.scope, targetCommit: target,
    startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '已知耗时问题限时豁免跟踪'
  }]);
  r = evalReport(Object.assign({}, rawBase, { w09Input: slowBuilt.report, waivers: wSlow }));
  const bfw = r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(bfw.waived, true);
  assert.equal(bfw.rawSeverity, 'blocker');
  assert.equal(bfw.severity, 'warning');
  assert.equal(bfw.observed.value, 2500);
  assert.equal(r.decision, 'warn');
  assert.equal(r.exitCode, 10);
  assert.equal(r.scoring.components.find((c) => c.component === 'budget-BUDGET-TEST-DURATION').earnedPoints, 0);
  assert.equal(r.waiverAudit.audit[0].status, 'applied');
  // 硬 W09 失败/覆盖/兼容性不可豁免（精确对象声明也无效）
  const hardW09 = F.makeWaivers(core, [{
    waiverId: 'WV-W09-FAIL', ruleId: 'W09-REAL-FAILURE', line: 'A', targetAlias: bf.targetAlias, testAlias: bf.testAlias,
    scope: 'w09-alert', targetCommit: target, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '尝试豁免真实失败'
  }]);
  const hardW09Res = evalReport(Object.assign({}, rawBase, { w09Input: slowBuilt.report, waivers: hardW09 }));
  assert.equal(hardW09Res.decision, 'blocked');
  assert.equal(hardW09Res.waiverAudit.audit[0].status, 'invalid');
  assert.equal(hardW09Res.waiverAudit.audit[0].codes.includes('hard-rule-not-waivable'), true);
});

test('W10 限时豁免审计：到期/即将到期/重复冲突/通配/越权/过期/未生效/版本不匹配均无效且不改事实', () => {
  const target = TARGET;
  const slowTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const built = F.buildW09State(core, { targetSha: target, targetTests: slowTests });
  const localSummary = F.makeLocalSummary(core, { targetSha: target });
  const base = { mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target, evaluatedAt: EVAL_AT, localSummary, w09Input: built.report, previousReport: null };
  const probe = evalReport(Object.assign({}, base, { waivers: null }));
  const bf = probe.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  const good = {
    waiverId: 'WV-GOOD-1', ruleId: 'BUDGET-TEST-DURATION', line: bf.line, targetAlias: bf.targetAlias, testAlias: bf.testAlias,
    scope: bf.scope, targetCommit: target, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '已知耗时问题限时跟踪'
  };
  // 即将到期（剩余 <= 72h）
  let r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [Object.assign({}, good, { waiverId: 'WV-EXPIRING', endAt: '2026-12-22T00:00:00.000Z' })]) }));
  assert.equal(r.decision, 'warn');
  assert.equal(r.waiverAudit.expiringSoonCount, 1);
  assert.equal(r.findings.some((f) => f.ruleId === 'W10-WAIVER-EXPIRING' && f.severity === 'warning'), true);
  // 过期：原阻断仍在，过期声明无效
  r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [Object.assign({}, good, { waiverId: 'WV-EXPIRED', startAt: '2026-12-18T00:00:00.000Z', endAt: '2026-12-20T00:00:00.000Z' })]) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.waiverAudit.audit[0].status, 'expired');
  assert.equal(r.findings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION' && f.waived === false), true);
  assert.equal(r.findings.some((f) => f.ruleId === 'W10-WAIVER-EXPIRED'), true);
  // 尚未生效
  r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [Object.assign({}, good, { waiverId: 'WV-FUTURE', startAt: '2026-12-23T00:00:00.000Z', endAt: '2026-12-24T00:00:00.000Z' })]) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.waiverAudit.audit[0].status, 'not-yet-valid');
  assert.equal(r.findings.some((f) => f.ruleId === 'W10-WAIVER-INACTIVE'), true);
  // 通配/越权/硬规则/短 SHA/范围不符/超时长/原因无效 -> 无效
  const badCases = [
    [Object.assign({}, good, { waiverId: 'WV-WILD', targetAlias: '目标-A-*' }), 'wildcard-not-allowed'],
    [Object.assign({}, good, { waiverId: 'WV-RULEWILD', ruleId: 'BUDGET-*' }), 'wildcard-not-allowed'],
    [Object.assign({}, good, { waiverId: 'WV-LINEALL', line: 'ALL', targetAlias: 'ALL' }), 'line-overreach'],
    [Object.assign({}, good, { waiverId: 'WV-OVERR', targetAlias: 'ALL' }), 'object-overreach'],
    [Object.assign({}, good, { waiverId: 'WV-HARD', ruleId: 'LOCAL-SUITE-FAILED' }), 'hard-rule-not-waivable'],
    [Object.assign({}, good, { waiverId: 'WV-SHORT', targetCommit: 'abcd' }), 'target-commit-invalid'],
    [Object.assign({}, good, { waiverId: 'WV-MISMATCH', targetCommit: TARGET2 }), 'target-commit-mismatch'],
    [Object.assign({}, good, { waiverId: 'WV-SCOPE', scope: 'per-line-run' }), 'scope-mismatch'],
    [Object.assign({}, good, { waiverId: 'WV-LONG', endAt: '2027-03-01T00:00:00.000Z' }), 'duration-exceeds-policy']
  ];
  for (const [decl, code] of badCases) {
    r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [decl]) }));
    assert.equal(r.decision, 'blocked');
    assert.equal(r.waiverAudit.audit[0].status, 'invalid', 'expected invalid for ' + code);
    assert.equal(r.waiverAudit.audit[0].codes.includes(code), true, 'missing code ' + code + ' got ' + r.waiverAudit.audit[0].codes.join(','));
  }
  // 重复 waiverId
  r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [good, Object.assign({}, good, { testAlias: null, targetAlias: '另一个目标' })]) }));
  assert.equal(r.waiverAudit.audit.every((a) => a.status === 'invalid' && a.codes.includes('duplicate-waiver-id')), true);
  // 冲突：不同 waiverId 同对象同版本重叠窗口
  r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [good, Object.assign({}, good, { waiverId: 'WV-GOOD-2', endAt: '2026-12-26T00:00:00.000Z', reason: '另一个冲突豁免声明' })]) }));
  assert.equal(r.waiverAudit.audit.every((a) => a.status === 'conflict' && a.codes.includes('conflicting-waivers')), true);
  assert.equal(r.decision, 'blocked');
  // 结构/安全边界：reason 含路径或标记 -> 解析拒绝；未知字段拒绝；超限拒绝
  for (const bad of [
    { format: core.W10_WAIVERS_FORMAT, formatVersion: core.W10_WAIVERS_VERSION, declarations: [Object.assign({}, good, { reason: '读取 /Volumes/secret/path' })] },
    { format: core.W10_WAIVERS_FORMAT, formatVersion: core.W10_WAIVERS_VERSION, declarations: [Object.assign({}, good, { reason: '<script>alert(1)</script>' })] },
    { format: core.W10_WAIVERS_FORMAT, formatVersion: core.W10_WAIVERS_VERSION, declarations: [Object.assign({}, good, { extra: 1 })] },
    { format: core.W10_WAIVERS_FORMAT, formatVersion: '9', declarations: [] }
  ]) {
    assert.equal(core.w10NormalizeWaiversFile(bad).ok, false);
  }
  assert.equal(core.parseW10WaiversText('x'.repeat(core.W10_MAX_WAIVERS_BYTES + 1)).ok, false);
  // 有效但未匹配的声明不抑制问题；审计可见 not-matched
  r = evalReport(Object.assign({}, base, { waivers: F.makeWaivers(core, [Object.assign({}, good, { waiverId: 'WV-UNMATCHED', testAlias: '检查项-A-FFFFFF' })]) }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.waiverAudit.audit[0].status, 'not-matched');
});

test('W10 跨报告复核：严格时间链与新的有效复验证据才可确证修复/复发；旧证据/过期/错目标/缺测/合成/豁免均不伪造', () => {
  const target = TARGET;
  const prevBuilt = buildAt({ day: '2026-12-21', targetAt: '2026-12-21T11:00:00.000Z', targetTests: SLOW_TESTS });
  const prevLocal = localAt(target, '2026-12-21T11:30:00.000Z');
  const prevRaw = rawCase({ built: prevBuilt, localSummary: prevLocal, evaluatedAt: '2026-12-21T12:00:00.000Z' });
  const prevSlow = evalReport(prevRaw);
  assert.equal(prevSlow.decision, 'blocked');
  const prevBudgetFinding = prevSlow.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  assert.ok(prevBudgetFinding);
  const slowId = prevBudgetFinding.findingId;
  // 当前新清洁证据（目标主巡检 13:00、本地摘要 13:30、评估 14:00，均晚于上次报告 12:00）
  const cleanBuilt = buildAt({ day: '2026-12-21', targetAt: '2026-12-21T13:00:00.000Z' });
  const cleanLocalNew = localAt(target, '2026-12-21T13:30:00.000Z');
  const cleanNewRaw = rawCase({ built: cleanBuilt, localSummary: cleanLocalNew, evaluatedAt: '2026-12-21T14:00:00.000Z' });
  const cleanNew = evalReport(cleanNewRaw);
  assert.equal(cleanNew.decision, 'pass');
  // 上次慢（12:00） -> 当前新清洁（13:00/13:30，14:00）=> 预算问题确证修复；W09 慢告警无通过项 => 未复验
  let r = evalReport(Object.assign({}, cleanNewRaw, { previousReport: prevSlow }));
  assert.equal(r.crossReportReview.available, true);
  assert.equal(r.crossReportReview.previousReportFingerprint, prevSlow.reportFingerprint);
  assert.equal(r.crossReportReview.summary.confirmedFixed >= 1, true);
  assert.equal(r.findings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION'), false);
  const fixedItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(fixedItem.status, 'confirmed-fixed');
  assert.equal(fixedItem.reason, null);
  assert.match(fixedItem.note, /确证修复/);
  assert.match(fixedItem.note, /有效复验证据|证据时间/);
  assert.equal(fixedItem.evidenceRefs.length > 0, true);
  const fixedReport = r;
  assert.equal(core.parseW10GateReportText(core.w10SerializeGateReportJson(fixedReport)).ok, true);
  // 上次确证修复（14:00） -> 当前新慢证据（15:00/15:30，16:00）=> 预算问题复发（同目标/策略/对象且新证据）
  const slowNewBuilt = buildAt({ day: '2026-12-21', targetAt: '2026-12-21T15:00:00.000Z', targetTests: SLOW_TESTS });
  const slowNewLocal = localAt(target, '2026-12-21T15:30:00.000Z');
  const slowNewRaw = rawCase({ built: slowNewBuilt, localSummary: slowNewLocal, evaluatedAt: '2026-12-21T16:00:00.000Z' });
  r = evalReport(Object.assign({}, slowNewRaw, { previousReport: fixedReport }));
  assert.equal(r.decision, 'blocked');
  assert.equal(r.crossReportReview.summary.recurrence >= 1, true);
  const recurFinding = r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(recurFinding.findingId, slowId);
  assert.equal(recurFinding.reviewStatus, 'recurrence');
  const recurItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(recurItem.status, 'recurrence');
  assert.match(recurItem.note, /新的有效复验证据|时间更新/);
  // 旧慢证据重放（11:00 <= 上次修复报告 14:00）即使当前评估更晚且本地摘要更新，也不得判复发
  r = evalReport(rawCase({ built: prevBuilt, localSummary: slowNewLocal, evaluatedAt: '2026-12-21T16:00:00.000Z', previousReport: fixedReport }));
  const replayPresent = r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(replayPresent.reviewStatus, 'untested');
  const replayPresentItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(replayPresentItem.status, 'untested');
  assert.equal(replayPresentItem.reason, 'evidence-not-new');
  assert.match(replayPresentItem.note, /旧证据|不确证修复|不判复发/);
  assert.equal(r.crossReportReview.summary.recurrence, 0);
  assert.equal(r.crossReportReview.chronicle.some((c) => c.ruleId === 'BUDGET-TEST-DURATION' && c.status === 'confirmed-fixed'), true);
  // 用更早（09:00 < 上次 12:00）或相同（12:00）的旧清洁证据不能确证修复
  for (const targetAt of ['2026-12-21T09:00:00.000Z', '2026-12-21T12:00:00.000Z']) {
    const oldCleanBuilt = buildAt({ day: '2026-12-21', targetAt });
    const oldCleanRaw = rawCase({ built: oldCleanBuilt, localSummary: cleanLocalNew, evaluatedAt: '2026-12-21T14:00:00.000Z' });
    r = evalReport(Object.assign({}, oldCleanRaw, { previousReport: prevSlow }));
    assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
    const oldCleanItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
    assert.equal(oldCleanItem.status, 'untested');
    assert.equal(oldCleanItem.reason, 'evidence-not-new');
    assert.match(oldCleanItem.note, /不确证修复/);
  }
  // 换对象：同目标/策略但当前通过证据对象（测试别名）不同，不确证修复
  const objMismatchBase = evalReport(Object.assign({}, cleanNewRaw, { previousReport: prevSlow }));
  const objMismatchInputs = mutateW09Inputs(objMismatchBase, (ev) => {
    const targetRun = ev.runs.find((run) => run.isBaselineRun === false);
    assert.ok(targetRun);
    targetRun.lines[0].tests.forEach((tt, idx) => { tt.testAlias = '检查项-A-OTHER-' + idx; });
  });
  const objMismatchRes = core.w10EvaluateNormalizedInputs(objMismatchInputs);
  assert.equal(objMismatchRes.ok, true, JSON.stringify(objMismatchRes.errors || objMismatchRes));
  assert.equal(objMismatchRes.report.crossReportReview.summary.confirmedFixed, 0);
  const objMismatchItem = objMismatchRes.report.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(objMismatchItem.status, 'untested');
  assert.equal(objMismatchItem.reason, 'evidence-missing');
  assert.match(objMismatchItem.note, /同一规则\/对象|不视为修复/);
  // 相同慢证据重复评估（同一评估时刻）可用且为持续，不伪造修复/复发
  r = evalReport(Object.assign({}, prevRaw, { previousReport: prevSlow }));
  assert.equal(r.crossReportReview.available, true);
  assert.equal(r.crossReportReview.summary.ongoing >= 1, true);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  assert.equal(r.crossReportReview.summary.recurrence, 0);
  assert.equal(r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION').reviewStatus, 'ongoing');
  // 相同清洁证据重复评估（同一时刻）可用、无凭空修复/复发
  const cleanRepeat = evalReport(Object.assign({}, cleanNewRaw, { previousReport: cleanNew }));
  assert.equal(cleanRepeat.crossReportReview.available, true);
  assert.equal(cleanRepeat.crossReportReview.items.length, 0);
  assert.equal(JSON.stringify(cleanRepeat.crossReportReview.summary), JSON.stringify({ new: 0, ongoing: 0, confirmedFixed: 0, recurrence: 0, untested: 0 }));
  assert.equal(cleanRepeat.decision, 'pass');
  assert.equal(core.parseW10GateReportText(core.w10SerializeGateReportJson(cleanRepeat)).ok, true);
  // 禁止未来上次报告与无效时间链
  const futurePrevRes = core.w10EvaluateFromRawInputs(Object.assign({}, cleanNewRaw, {
    evaluatedAt: '2026-12-21T13:59:59.000Z', previousReport: cleanNew
  }));
  assert.equal(futurePrevRes.ok, false);
  assert.equal(futurePrevRes.errors.some((e) => /晚于|时间倒流/.test(e.message)), true);
  const fixedInputs = JSON.parse(JSON.stringify(fixedReport.inputs));
  assert.ok(fixedInputs.previousContext);
  const chainEarlier = JSON.parse(JSON.stringify(fixedInputs));
  chainEarlier.evaluatedAt = '2026-12-21T11:59:59.000Z';
  let badInputs = core.w10EvaluateNormalizedInputs(chainEarlier);
  assert.equal(badInputs.ok, false);
  assert.equal(badInputs.errors.some((e) => /晚于|时间倒流/.test(e.message)), true);
  const chainChronicle = JSON.parse(JSON.stringify(fixedInputs));
  assert.equal(chainChronicle.previousContext.chronicle.length > 0, true);
  chainChronicle.previousContext.chronicle[0].lastSeenAt = '2026-12-22T00:00:00.000Z';
  badInputs = core.w10EvaluateNormalizedInputs(chainChronicle);
  assert.equal(badInputs.ok, false);
  assert.equal(badInputs.errors.some((e) => /时间链/.test(e.message)), true);
  // 关键缺测/缺证（缺本地摘要、缺 W09、预算指标缺口）不得确证修复
  r = evalReport(rawCase({ built: cleanBuilt, localSummary: null, evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow }));
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  let missingItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(missingItem.status, 'untested');
  assert.equal(missingItem.reason, 'critical-missing');
  const gapBuilt = buildAt({ day: '2026-12-21', targetAt: '2026-12-21T13:00:00.000Z', targetReceiptOpts: { lineOpts: { A: { resourceAvailable: false } } } });
  r = evalReport(rawCase({ built: gapBuilt, localSummary: cleanLocalNew, evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow }));
  assert.equal(r.findings.some((f) => f.ruleId === 'W10-METRIC-GAP'), true);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  missingItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(missingItem.status, 'untested');
  assert.equal(missingItem.reason, 'critical-missing');
  r = evalReport(rawCase({ built: cleanBuilt, w09Input: null, localSummary: cleanLocalNew, evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow }));
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  missingItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(missingItem.status, 'untested');
  assert.equal(missingItem.reason, 'critical-missing');
  // 过期当前证据不得确证修复
  const staleBuilt = buildAt({ day: '2026-12-18', targetAt: '2026-12-18T11:00:00.000Z' });
  r = evalReport(rawCase({ built: staleBuilt, localSummary: cleanLocalNew, evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow }));
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE'), true);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  let reasonItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(reasonItem.status, 'untested');
  assert.equal(reasonItem.reason, 'stale-evidence');
  // 未来当前证据不得确证修复
  const futureBuilt = buildAt({ day: '2026-12-21', targetAt: '2026-12-21T15:00:00.000Z' });
  r = evalReport(rawCase({ built: futureBuilt, localSummary: cleanLocalNew, evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow }));
  assert.equal(r.findings.some((f) => f.ruleId === 'W09-FUTURE-EVIDENCE'), true);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  reasonItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(reasonItem.status, 'untested');
  assert.equal(reasonItem.reason, 'future-evidence');
  // 错目标不得沿用修复结论
  const t2Built = buildAt({ targetSha: TARGET2, day: '2026-12-21', targetAt: '2026-12-21T13:00:00.000Z' });
  r = evalReport(rawCase({
    targetSha: TARGET2, built: t2Built, localSummary: localAt(TARGET2, '2026-12-21T13:30:00.000Z'),
    evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow
  }));
  assert.equal(r.crossReportReview.targetChanged, true);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  reasonItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(reasonItem.status, 'untested');
  assert.equal(reasonItem.reason, 'target-changed');
  // 合成当前报告不得确证修复
  const synthLocal = F.makeLocalSummary(core, { targetSha: target, syntheticDemo: true, startedAt: '2026-12-21T13:20:00.000Z', finishedAt: '2026-12-21T13:30:00.000Z' });
  r = evalReport(rawCase({ built: cleanBuilt, localSummary: synthLocal, evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlow }));
  assert.equal(r.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC'), true);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  reasonItem = r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION');
  assert.equal(reasonItem.status, 'untested');
  assert.equal(reasonItem.reason, 'synthetic-evidence');
  // 合成上次报告不得作为确证修复基线
  const prevSynth = evalReport(rawCase({
    built: prevBuilt,
    localSummary: F.makeLocalSummary(core, { targetSha: target, syntheticDemo: true, startedAt: '2026-12-21T11:20:00.000Z', finishedAt: '2026-12-21T11:30:00.000Z' }),
    evaluatedAt: '2026-12-21T12:00:00.000Z'
  }));
  assert.equal(prevSynth.findings.some((f) => f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC'), true);
  r = evalReport(Object.assign({}, cleanNewRaw, { previousReport: prevSynth }));
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  const synthPrevItem = r.crossReportReview.items.find((i) => i.ruleId === 'LOCAL-SUMMARY-SYNTHETIC');
  assert.ok(synthPrevItem);
  assert.equal(synthPrevItem.status, 'untested');
  assert.equal(synthPrevItem.reason, 'synthetic-evidence');
  // 仅豁免：慢问题仍存在但被豁免 -> 持续（已豁免），不算修复或复发
  const bf = prevBudgetFinding;
  const waiver = F.makeWaivers(core, [{
    waiverId: 'WV-NOT-FIX', ruleId: 'BUDGET-TEST-DURATION', line: bf.line, targetAlias: bf.targetAlias, testAlias: bf.testAlias,
    scope: bf.scope, targetCommit: target, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '已知问题限时豁免跟踪'
  }]);
  r = evalReport(Object.assign({}, prevRaw, { waivers: waiver, previousReport: prevSlow }));
  assert.equal(r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION').waived, true);
  assert.equal(r.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION').reviewStatus, 'ongoing');
  assert.equal(r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION').status, 'ongoing');
  assert.match(r.crossReportReview.items.find((i) => i.ruleId === 'BUDGET-TEST-DURATION').note, /豁免.*不算修复/);
  assert.equal(r.crossReportReview.summary.confirmedFixed, 0);
  assert.equal(r.crossReportReview.summary.recurrence, 0);
  // W09 真实失败恢复确证修复：需新的有效目标主轮次与晚于上次评估时刻的恢复观测
  const failTests = F.defaultTests({ A: [F.rec('A-REF-01', 'failed', 12), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const passTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 10.1), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  let alertState = null;
  for (let i = 0; i < 3; i += 1) {
    alertState = F.applyReceipt(core, alertState, F.makeReceipt(core, 'w10-alert-base-' + i, new Date(Date.parse('2026-12-20T01:00:00.000Z') + i * 3600 * 1000).toISOString()), { targetSha: target }).state;
  }
  alertState = F.applyReceipt(core, alertState, F.makeReceipt(core, 'w10-alert-fail', '2026-12-20T04:00:00.000Z', failTests), { targetSha: target }).state;
  const prevDayReport = core.w09BuildDailyReport(alertState, '2026-12-20').report;
  const prevAlertRaw = rawCase({
    built: prevBuilt, w09Input: prevDayReport,
    localSummary: localAt(target, '2026-12-20T04:45:00.000Z'), evaluatedAt: '2026-12-20T05:00:00.000Z'
  });
  const prevAlertReport = evalReport(prevAlertRaw);
  assert.equal(prevAlertReport.findings.some((f) => f.ruleId === 'W09-REAL-FAILURE'), true);
  alertState = F.applyReceipt(core, alertState, F.makeReceipt(core, 'w10-alert-pass', '2026-12-21T02:00:00.000Z', passTests), { targetSha: target }).state;
  const curDayReport = core.w09BuildDailyReport(alertState, '2026-12-21').report;
  assert.equal(curDayReport.alerts.some((a) => a.type === 'failure' && a.status === 'recovered'), true);
  const curAlertLocal = localAt(target, '2026-12-21T02:30:00.000Z');
  const curAlertRaw = rawCase({
    day: '2026-12-21', w09Input: curDayReport, localSummary: curAlertLocal,
    evaluatedAt: '2026-12-21T03:00:00.000Z', previousReport: prevAlertReport
  });
  const curAlertReport = evalReport(curAlertRaw);
  assert.equal(curAlertReport.decision, 'pass');
  assert.equal(curAlertReport.crossReportReview.summary.confirmedFixed >= 1, true);
  const recoveredItem = curAlertReport.crossReportReview.items.find((i) => i.ruleId === 'W09-REAL-FAILURE');
  assert.ok(recoveredItem);
  assert.equal(recoveredItem.status, 'confirmed-fixed');
  assert.match(recoveredItem.note, /确证修复/);
  // 恢复观测时间早于/等于上次报告评估时刻（旧恢复证据重放）不得确证修复
  const oldObservedInputs = mutateW09Inputs(curAlertReport, (ev) => {
    const recAlert = ev.alerts.find((a) => a.type === 'failure' && a.status === 'recovered');
    assert.ok(recAlert);
    recAlert.recoveredAt = '2026-12-20T04:30:00.000Z';
    recAlert.recoveredDay = '2026-12-20';
  });
  const oldObservedRes = core.w10EvaluateNormalizedInputs(oldObservedInputs);
  assert.equal(oldObservedRes.ok, true, JSON.stringify(oldObservedRes.errors || oldObservedRes));
  assert.equal(oldObservedRes.report.crossReportReview.summary.confirmedFixed, 0);
  const oldObservedItem = oldObservedRes.report.crossReportReview.items.find((i) => i.ruleId === 'W09-REAL-FAILURE');
  assert.equal(oldObservedItem.status, 'untested');
  assert.equal(oldObservedItem.reason, 'evidence-not-new');
  assert.match(oldObservedItem.note, /不确证修复/);
  // 上次报告须通过回读校验；篡改拒绝
  const tamperedPrev = JSON.parse(JSON.stringify(prevSlow));
  tamperedPrev.decision = 'pass';
  assert.equal(core.w10ValidateGateReport(tamperedPrev).ok, false);
  assert.equal(core.w10EvaluateFromRawInputs(Object.assign({}, cleanNewRaw, { previousReport: tamperedPrev })).ok, false);
});

test('W10 回读安全、容量与静态边界：篡改/超限/未知字段拒绝；DOM 无动态 HTML/网络/存储；无固化大快照', () => {
  const report = evalReport(baseRaw());
  const text = core.w10SerializeGateReportJson(report);
  // 篡改任意字段拒绝
  const variants = [];
  const t1 = JSON.parse(text); t1.decision = 'blocked'; variants.push(t1);
  const t2 = JSON.parse(text); t2.scoring.riskScore = 0; variants.push(t2);
  const t3 = JSON.parse(text); t3.findings.push({ x: 1 }); variants.push(t3);
  const t4 = JSON.parse(text); t4.inputs.localSummary.suites = []; variants.push(t4);
  const t5 = JSON.parse(text); t5.targetCommit = TARGET2; variants.push(t5);
  const t6 = JSON.parse(text); t6.reportFingerprint = '0'.repeat(64); variants.push(t6);
  for (const v of variants) assert.equal(core.w10ValidateGateReport(v).ok, false);
  assert.equal(core.parseW10GateReportText('{bad json').ok, false);
  assert.equal(core.parseW10GateReportText('x'.repeat(core.W10_MAX_REPORT_BYTES + 1)).ok, false);
  const extra = JSON.parse(text); extra.extra = 1;
  assert.equal(core.w10ValidateGateReport(extra).ok, false);
  // 生成文件大小与无原始泄漏
  assert.ok(fs.statSync(path.join(ROOT, 'data', 'w10-policy-example.json')).size < 4096);
  const samplePolicyText = fs.readFileSync(path.join(ROOT, 'data', 'w10-policy-example.json'), 'utf8');
  assert.equal(/[0-9a-f]{40,}/i.test(samplePolicyText), false, 'policy example must not contain long固化 hashes');
  // 页面与脚本静态边界
  const index = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
  assert.equal((index.match(/<script\b/g) || []).length, 5);
  assert.equal(index.includes('<a '), false);
  assert.equal(index.includes(' style='), false);
  for (const id of ['w10OpenTopBtn', 'w10Entry', 'w10Panel', 'w10ImportBtn', 'w10SampleBtn', 'w10ModeSelect', 'w10PolicySelect', 'w10TargetInput', 'w10FindingList', 'w10WaiverAudit', 'w10Continuity', 'w10ExportJsonBtn', 'w10ExportMdBtn']) {
    assert.equal(index.includes('id="' + id + '"'), true, 'index missing ' + id);
  }
  const app = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  for (const forbidden of ['.innerHTML', '.outerHTML', 'document.write', 'fetch(', 'XMLHttpRequest', 'localStorage', 'sessionStorage', 'eval(']) {
    assert.equal(app.includes(forbidden), false, 'app.js contains forbidden ' + forbidden);
  }
  const cli = fs.readFileSync(path.join(ROOT, 'tools', 'w10-gate.mjs'), 'utf8');
  assert.equal(cli.includes('shell: true'), false);
  assert.equal(cli.includes('exec('), false);
  assert.equal(cli.includes('http://') || cli.includes('https://'), false);
  assert.equal(cli.includes('execFileSync'), false);
  const readme = fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8');
  for (const needle of ['W10', 'w10-gate.mjs', '--target-sha', '--local-summary', '--w09', '--policy', '--waivers', '--previous', '--now', 'precheck', 'merge', '20', '30', 'w10-gate-report.redacted.json', 'w10-policy-example.json', 'w10-rules/1', '限时豁免', 'V/T/D/W', '目标主巡检', 'latest-valid-target-main-initial-run', '跨干净提交', '参考轮次', '时间倒流', '新的有效复验证据', '旧证据重放', '关键缺测', '禁止未来报告']) {
    if (needle === '--target-sha') {
      assert.equal(readme.includes('--target-sha'), true, 'README missing --target-sha');
    } else {
      assert.equal(readme.includes(needle), true, 'README missing W10 detail: ' + needle);
    }
  }
});

test('W10 输入/导出/回读安全复查：恶意归一化 W09 证据、豁免、上次上下文与非法字段均拒绝且不回显路径/标记', () => {
  const safeReport = evalReport(baseRaw());
  const inputs = JSON.parse(JSON.stringify(safeReport.inputs));
  const targetRunIdx = inputs.w09Evidence.runs.findIndex((run) => run.isBaselineRun === false);
  assert.equal(targetRunIdx >= 0, true);
  // 恶意路径或 HTML 注入写入归一化 W09 证据（即使重算切片指纹）也拒绝，错误不回显哨兵
  for (const evil of ['/Volumes/secret/SENTINEL_PATH', '<script>alert(1)</script>', 'file:///Users/secret', 'a\u0000b']) {
    const badInputs = JSON.parse(JSON.stringify(inputs));
    badInputs.w09Evidence.runs[targetRunIdx].lines[0].targetAlias = evil;
    const evBase = JSON.parse(JSON.stringify(badInputs.w09Evidence));
    delete evBase.evidenceFingerprint;
    badInputs.w09Evidence.evidenceFingerprint = core.w08Sha256(core.canonicalStringify(evBase));
    const res = core.w10EvaluateNormalizedInputs(badInputs);
    assert.equal(res.ok, false);
    const text = JSON.stringify(res.errors || res);
    assert.equal(text.includes('SENTINEL_PATH'), false);
    assert.equal(text.includes('/Volumes/'), false);
    assert.equal(text.includes('<script>'), false);
    assert.equal(text.includes('file:///'), false);
  }
  // 归一化 W09 证据未知字段、错误布尔/列表/编号类型、资源超限/字段异常均拒绝
  const badW09Cases = [
    (ev) => { ev.runs[0].evilExtra = true; },
    (ev) => { ev.runs[0].isBaselineRun = 'yes'; },
    (ev) => { ev.runs[0].lines[0].line = 'V'; },
    (ev) => { ev.runs[0].lines[0].tests[0].durationMs = -1; },
    (ev) => { ev.runs[0].lines[0].resource.summary.cpuAvgPct = '95'; },
    (ev) => { ev.alerts.push({ bad: true }); },
    (ev) => { ev.knownGaps.push({ bad: true }); },
    (ev) => { ev.sourceLabel = '/Users/secret/SENTINEL'; },
    (ev) => { ev.extraTop = 1; }
  ];
  for (const mutate of badW09Cases) {
    const badInputs = JSON.parse(JSON.stringify(inputs));
    mutate(badInputs.w09Evidence);
    const evBase = JSON.parse(JSON.stringify(badInputs.w09Evidence));
    delete evBase.evidenceFingerprint;
    badInputs.w09Evidence.evidenceFingerprint = core.w08Sha256(core.canonicalStringify(evBase));
    const res = core.w10EvaluateNormalizedInputs(badInputs);
    assert.equal(res.ok, false, mutate.toString());
    assert.equal(JSON.stringify(res.errors || res).includes('SENTINEL'), false);
  }
  // 归一化豁免条目注入路径/非法时间/额外字段/过长目标提交均拒绝
  const waiverInputs = JSON.parse(JSON.stringify(inputs));
  waiverInputs.waivers = {
    format: core.W10_WAIVERS_FORMAT, formatVersion: core.W10_WAIVERS_VERSION,
    declarations: [{
      waiverId: 'WV-AUDIT-1', ruleId: 'BUDGET-TEST-DURATION', line: 'A', targetAlias: '目标-A-DEMO', testAlias: null,
      scope: 'per-test', targetCommit: 'a'.repeat(40), startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '合法原因示例'
    }]
  };
  let wvRes = core.w10EvaluateNormalizedInputs(waiverInputs);
  assert.equal(wvRes.ok, true, JSON.stringify(wvRes.errors || wvRes));
  const badWaiverCases = [
    (d) => { d.targetCommit = '/Volumes/secret/SENTINEL'; },
    (d) => { d.startAt = '2026-12-20T00:00:00Z/../secret'; },
    (d) => { d.extra = true; },
    (d) => { d.reason = '<script>alert(1)</script>'; },
    (d) => { d.targetCommit = 'a'.repeat(120); }
  ];
  for (const mutate of badWaiverCases) {
    const bad = JSON.parse(JSON.stringify(waiverInputs));
    mutate(bad.waivers.declarations[0]);
    const res = core.w10EvaluateNormalizedInputs(bad);
    assert.equal(res.ok, false);
    assert.equal(JSON.stringify(res.errors || res).includes('SENTINEL'), false);
  }
  // 上次报告上下文：恶意文本/无效时间链/未来报告/未知字段均拒绝
  const prevSlowBuilt = buildAt({ day: '2026-12-21', targetAt: '2026-12-21T11:00:00.000Z', targetTests: SLOW_TESTS });
  const prevSlowReport = evalReport(rawCase({
    built: prevSlowBuilt, localSummary: localAt(TARGET, '2026-12-21T11:30:00.000Z'), evaluatedAt: '2026-12-21T12:00:00.000Z'
  }));
  const withPrevReport = evalReport(rawCase({
    built: cleanBuiltForPrev(), localSummary: localAt(TARGET, '2026-12-21T13:30:00.000Z'),
    evaluatedAt: '2026-12-21T14:00:00.000Z', previousReport: prevSlowReport
  }));
  function cleanBuiltForPrev() {
    return buildAt({ day: '2026-12-21', targetAt: '2026-12-21T13:00:00.000Z' });
  }
  const prevInputs = JSON.parse(JSON.stringify(withPrevReport.inputs));
  assert.ok(prevInputs.previousContext);
  const badPrevCases = [
    (ctx) => { ctx.findings[0].title = '/Volumes/secret/SENTINEL'; },
    (ctx) => { ctx.findings[0].findingKey = 'bad'; },
    (ctx) => { ctx.evaluatedAt = '2026-12-21T15:00:00.000Z'; },
    (ctx) => { ctx.chronicle[0].lastSeenAt = '2026-12-22T00:00:00.000Z'; },
    (ctx) => { ctx.chronicle[0].status = 'weird'; },
    (ctx) => { ctx.extra = 1; }
  ];
  for (const mutate of badPrevCases) {
    const bad = JSON.parse(JSON.stringify(prevInputs));
    mutate(bad.previousContext);
    const res = core.w10EvaluateNormalizedInputs(bad);
    assert.equal(res.ok, false);
    assert.equal(JSON.stringify(res.errors || res).includes('SENTINEL'), false);
  }
  // 回读报告：内嵌输入未知字段/恶意内容/时间链篡改均拒绝，即使重算报告指纹也不能自洽通过
  const rawReport = JSON.parse(core.w10SerializeGateReportJson(withPrevReport));
  const extraInputs = JSON.parse(JSON.stringify(rawReport));
  extraInputs.inputs.extra = 1;
  assert.equal(core.w10ValidateGateReport(extraInputs).ok, false);
  const badTitle = JSON.parse(JSON.stringify(rawReport));
  badTitle.inputs.previousContext.findings[0].title = '/Volumes/secret/SENTINEL';
  assert.equal(core.w10ValidateGateReport(badTitle).ok, false);
  // 规则一致性：W09 账本含实际新鲜度/参考轮次；缺省合法报告无未来/过期/错目标
  assert.equal(withPrevReport.evidenceLedger.w09.freshnessAt, '2026-12-21T13:00:00.000Z');
  assert.equal(withPrevReport.evidenceLedger.w09.freshnessBasis, 'latest-valid-target-main-initial-run');
  assert.equal(withPrevReport.evidenceLedger.w09.referenceRuns.length, 3);
  assert.equal(withPrevReport.findings.some((f) => f.ruleId === 'W09-STALE-EVIDENCE' || f.ruleId === 'W09-FUTURE-EVIDENCE'), false);
  const md = core.w10RenderGateReportMarkdown(withPrevReport);
  assert.equal(md.includes('新鲜度（按最新有效目标主巡检实际执行时间）'), true);
  assert.equal(md.includes('2026-12-21T13:00:00.000Z'), true);
  assert.equal(md.includes('合法参考轮次'), true);
  assert.equal(md.includes('证据时间'), true);
});
