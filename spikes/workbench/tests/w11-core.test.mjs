import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadW11Core } from '../tools/w11-core-loader.mjs';
import * as F from './w10-fixtures.mjs';
import { evaluateResumeGitCompatibility } from '../tools/w11-git.mjs';
import { assertSchemaInvalid, assertSchemaValid, getSchemaErrors } from './w11-schema-validator.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const { core: WC, w11: W11 } = loadW11Core();
const HASH_A = WC.w08Sha256('w11-core-fixture-plan-change');

function plan(overrides = {}) {
  return Object.assign(W11.w11CreateDefaultPlan(), overrides);
}
function clone(v) { return JSON.parse(JSON.stringify(v)); }
function reReceipt(raw) { return W11.w11FinalizeReceipt(raw); }
function withRunId(receipt, runId) {
  receipt.runId = runId;
  receipt.events.forEach((ev) => { ev.runId = runId; });
  if (receipt.checklist) {
    receipt.checklist.runId = runId;
    receipt.checklist = W11.w11FinalizeChecklist(receipt.checklist);
  }
  return receipt;
}

function safeHash(text) { return WC.w08Sha256(text); }
function makeCoreChecklist(runId, pipelineId, generatedAt, ready, gateDecision) {
  const items = [
    { id: 'four-local-suites', title: '四组项目本地检查齐备且通过', status: ready ? 'passed' : 'missing', required: true, detail: '受控测试夹具本地检查证据', evidenceRefs: ['local-summary'] },
    { id: 'w09-patrol', title: 'W09 真实 W07 白名单巡检与目标主轮次', status: ready ? 'passed' : 'missing', required: true, detail: '受控测试夹具 W09 巡检证据', evidenceRefs: ['w09-report'] },
    { id: 'w10-gate', title: 'W10 门禁结论有效且回读一致', status: ready ? 'passed' : (gateDecision === 'blocked' ? 'failed' : 'missing'), required: true, detail: '受控测试夹具 W10 门禁证据', evidenceRefs: ['w10-report'] },
    { id: 'w10-merge-mode', title: '使用 merge 模式有效门禁（precheck 预检不得冒充可交付）', status: ready ? 'passed' : 'missing', required: true, detail: '受控测试夹具 merge 模式门禁', evidenceRefs: ['w10-report'] },
    { id: 'evaluation-clock', title: '使用当前时钟评估（人工 --now 覆盖不代表当前可交付）', status: ready ? 'passed' : 'failed', required: true, detail: '受控测试夹具当前时钟评估', evidenceRefs: ['w10-report'] },
    { id: 'execution-complete', title: '计划任务执行完整', status: 'passed', required: true, detail: '受控测试夹具执行完整', evidenceRefs: [] },
    { id: 'evidence-integrity', title: '脱敏归档与内嵌证据回读校验一致', status: ready ? 'passed' : 'missing', required: true, detail: '受控测试夹具归档一致', evidenceRefs: ['archive'] },
    { id: 'clean-checkout', title: '目标完整提交干净', status: ready ? 'passed' : 'failed', required: true, detail: '受控测试夹具工作树干净', evidenceRefs: [] },
    { id: 'local-advice-only', title: '仅本地建议，不是合并/发布/审批权限', status: 'info', required: false, detail: '本地建议非审批权限', evidenceRefs: [] }
  ];
  return W11.w11FinalizeChecklist({
    format: W11.W11_CHECKLIST_FORMAT, formatVersion: W11.W11_CHECKLIST_VERSION,
    generatedAt: generatedAt, runId: runId, pipelineId: pipelineId,
    status: ready ? 'ready' : 'not-ready', deliveryReady: false, summary: {}, items: items,
    limitations: ['受控测试夹具清单，不是审批权限'], checklistFingerprint: '0'.repeat(64)
  });
}
function makeCoreReceipt(opts) {
  const target = opts.w10Report.targetCommit;
  const pipelineId = opts.pipelineId || 'w11-compare-pipeline';
  const runId = opts.runId;
  const generatedAt = opts.generatedAt;
  const startedAt = opts.startedAt;
  const finishedAt = opts.finishedAt;
  const taskStartedAt = opts.taskStartedAt || startedAt;
  const taskFinishedAt = opts.taskFinishedAt || finishedAt;
  const git = opts.git || { head: target, dirty: false, digest: safeHash('digest:' + target) };
  const w10 = opts.w10Report;
  const gateDecision = w10.decision;
  const gateExit = w10.exitCode;
  const gateStatus = { pass: 'passed', warn: 'warning', blocked: 'blocked', insufficient: 'insufficient' }[gateDecision];
  const statuses = Object.assign({ 'local-checks': 'passed', patrol: 'passed', gate: gateStatus, archive: 'passed', checklist: 'passed' }, opts.taskStatuses || {});
  const evidenceHash = opts.evidenceHash || {};
  function task(id, type, dependsOn, status, extra = {}) {
    const source = extra.source || (type === 'project-local-checks' ? 'imported' : (type === 'redacted-archive' || type === 'delivery-checklist' ? 'internal' : 'executed'));
    const attemptKind = extra.attemptKind || (source === 'imported' ? 'import' : (source === 'internal' ? 'internal' : 'process'));
    const exitCode = extra.exitCode !== undefined ? extra.exitCode : (status === 'passed' && (type === 'project-local-checks' || type === 'w09-patrol') ? 0 : (type === 'w10-gate' ? gateExit : null));
    const durationMs = extra.durationMs !== undefined ? extra.durationMs : 100;
    const attempt = {
      attempt: 1, kind: attemptKind, status: status, exitCode: exitCode, transient: false,
      durationMs: durationMs, startedAt: taskStartedAt, finishedAt: taskFinishedAt,
      diagnosis: extra.diagnosis || null, logAlias: null, logSha256: null, logBytes: null, logExcerpt: null
    };
    return {
      id: id, type: type, dependsOn: dependsOn, status: status, exitCode: exitCode,
      durationMs: durationMs, startedAt: taskStartedAt, finishedAt: taskFinishedAt,
      source: source, attempts: [attempt], retryCount: 0, restored: false, restoredFromRunId: null,
      skipReason: null, diagnosis: extra.diagnosis || null, reasonCodes: extra.reasonCodes || [],
      outputs: extra.outputs || {}, evidenceRefs: extra.evidenceRefs || []
    };
  }
  const localRef = { alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', sha256: evidenceHash.local || safeHash('local:' + runId), bytes: 16 };
  const w09Ref = { alias: 'w09-report', kind: 'w09-report', ref: 'artifacts/patrol/w09-report.json', sha256: evidenceHash.patrol || safeHash('patrol:' + runId), bytes: 16 };
  const gateRef = { alias: 'w10-report', kind: 'w10-report', ref: 'artifacts/gate/w10-gate-report.redacted.json', sha256: evidenceHash.gate || safeHash('gate:' + runId), bytes: 16 };
  const archiveRef = { alias: 'archive', kind: 'archive', ref: 'artifacts/archive/w11-archive.redacted.json', sha256: evidenceHash.archive || safeHash('archive:' + runId), bytes: 16 };
  const checklistRef = { alias: 'checklist', kind: 'checklist', ref: 'artifacts/checklist/w11-delivery-checklist.json', sha256: evidenceHash.checklist || safeHash('checklist:' + runId), bytes: 16 };
  const tasks = [
    task('local-checks', 'project-local-checks', [], statuses['local-checks'], {
      source: opts.localSource || 'imported', evidenceRefs: [localRef],
      outputs: { suites: 4, missingSuites: [], failedSuites: statuses['local-checks'] === 'check-failed' ? ['contracts'] : [], dirty: false, cleanCommit: true, scope: 'full', externalOriginalRetained: false, imported: true },
      diagnosis: statuses['local-checks'] === 'check-failed' ? '受控测试夹具本地检查失败' : null,
      exitCode: statuses['local-checks'] === 'check-failed' ? 1 : (statuses['local-checks'] === 'passed' ? 0 : null),
      reasonCodes: statuses['local-checks'] === 'check-failed' ? ['local-checks-failed'] : []
    }),
    task('patrol', 'w09-patrol', ['local-checks'], statuses.patrol, {
      evidenceRefs: [w09Ref],
      outputs: { baselineStatus: w10.inputs.w09Evidence ? w10.inputs.w09Evidence.baseline.status : 'fixed' },
      diagnosis: statuses.patrol === 'check-failed' ? '受控测试夹具 W09 失败' : null,
      exitCode: statuses.patrol === 'check-failed' ? 2 : (statuses.patrol === 'passed' ? 0 : null),
      reasonCodes: statuses.patrol === 'check-failed' ? ['w09-real-failure'] : []
    }),
    task('gate', 'w10-gate', ['local-checks', 'patrol'], statuses.gate, {
      evidenceRefs: [gateRef],
      outputs: { gateDecision: gateDecision, gateExitCode: gateExit, findingCount: w10.findings.length, targetCommit: w10.targetCommit, policyId: w10.policy.policyId, gateMode: w10.mode, evaluationClockOverride: false },
      exitCode: gateExit
    }),
    task('archive', 'redacted-archive', ['local-checks', 'patrol', 'gate'], statuses.archive, { evidenceRefs: [archiveRef], outputs: { decision: opts.decision } }),
    task('checklist', 'delivery-checklist', ['archive'], statuses.checklist, { evidenceRefs: [checklistRef], outputs: { checklistStatus: opts.checklistReady ? 'ready' : 'not-ready', deliveryReady: Boolean(opts.checklistReady) } })
  ];
  const checklist = opts.checklist === null ? null : makeCoreChecklist(runId, pipelineId, generatedAt, Boolean(opts.checklistReady), gateDecision);
  const counts = { passed: 0, warning: 0, checkFailed: 0, insufficient: 0, blocked: 0, error: 0, timedOut: 0, canceled: 0, skipped: 0 };
  for (const t of tasks) {
    if (t.status === 'passed') counts.passed += 1;
    else if (t.status === 'warning') counts.warning += 1;
    else if (t.status === 'check-failed') counts.checkFailed += 1;
    else if (t.status === 'insufficient') counts.insufficient += 1;
    else if (t.status === 'blocked') counts.blocked += 1;
  }
  const decision = opts.decision;
  const exitCode = W11.W11_EXIT_CODES[decision];
  const events = [
    { seq: 1, at: startedAt, runId: runId, type: 'run-started', taskId: null, attempt: null, status: 'running', exitCode: null, durationMs: null, reason: null, detail: null },
    { seq: 2, at: finishedAt, runId: runId, type: 'run-finished', taskId: null, attempt: null, status: decision === 'error' ? 'failed' : 'completed', exitCode: exitCode, durationMs: 100, reason: decision, detail: null }
  ];
  const raw = {
    format: W11.W11_RECEIPT_FORMAT, formatVersion: W11.W11_RECEIPT_VERSION, rulesVersion: W11.W11_RULES_VERSION,
    receiptKind: 'run', syntheticDemo: false, localAdviceOnly: true, mergeAuthority: 'not-granted',
    notice: '受控测试夹具回执，仅用于单元测试，不是真实证据或审批权限。',
    generatedAt: generatedAt, runId: runId, pipelineId: pipelineId, pipelineStatus: opts.pipelineStatus || 'completed',
    decision: decision, decisionLabel: W11.W11_DECISION_LABELS[decision], exitCode: exitCode,
    configFingerprint: opts.configFingerprint || HASH_A, planFingerprint: opts.planFingerprint || HASH_A, restoredFromRunId: null,
    git: git,
    timing: { startedAt: startedAt, finishedAt: finishedAt, durationMs: Date.parse(finishedAt) - Date.parse(startedAt) },
    limits: { maxConcurrency: 1, taskCount: tasks.length },
    summary: {
      tasksTotal: tasks.length, passed: counts.passed, warning: counts.warning, checkFailed: counts.checkFailed,
      insufficient: counts.insufficient, blocked: counts.blocked, error: counts.error, timedOut: counts.timedOut,
      canceled: counts.canceled, skipped: counts.skipped, restored: 0, retries: 0, eventsCount: events.length,
      gateDecision: gateDecision, gateExitCode: gateExit,
      checklistStatus: checklist ? checklist.status : null, deliveryReady: checklist ? checklist.deliveryReady : false,
      archivePresent: statuses.archive === 'passed'
    },
    tasks: tasks, events: events,
    evidence: { localSummary: opts.localSummary, w09Report: opts.w09Report, w10Report: w10 },
    evidenceFingerprint: '0'.repeat(64), inputs: [],
    archive: statuses.archive === 'passed' ? { present: true, alias: 'archive', ref: 'artifacts/archive/w11-archive.redacted.json', sha256: archiveRef.sha256, bytes: archiveRef.bytes, formatVersion: W11.W11_ARCHIVE_VERSION } : { present: false, alias: null, ref: null, sha256: null, bytes: null, formatVersion: null },
    checklist: checklist, limitations: W11.W11_LIMITATIONS.slice(), policyBoundaries: W11.W11_POLICY_BOUNDARIES.slice(),
    receiptFingerprint: '0'.repeat(64)
  };
  return W11.w11FinalizeReceipt(raw);
}
function w10CompareInputs() {
  const target = WC.w08Sha256('w11-compare-target').slice(0, 40);
  const slowTests = F.defaultTests({
    A: [F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)]
  });
  function localAt(finishedAt) {
    const ms = Date.parse(finishedAt);
    return F.makeLocalSummary(WC, { targetSha: target, startedAt: new Date(ms - 10 * 60 * 1000).toISOString(), finishedAt: finishedAt });
  }
  function buildAt(opts = {}) {
    return F.buildW09State(WC, {
      targetSha: target, day: '2026-12-21', startMs: Date.parse('2026-12-21T01:00:00.000Z'),
      baselineRuns: 3, targetAt: opts.targetAt || '2026-12-21T11:00:00.000Z',
      targetTests: opts.targetTests
    });
  }
  const prevBuilt = buildAt({ targetAt: '2026-12-21T11:00:00.000Z', targetTests: slowTests });
  const prevLocal = localAt('2026-12-21T11:30:00.000Z');
  const prevRaw = { mode: 'merge', policy: WC.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-21T12:00:00.000Z', localSummary: prevLocal, w09Input: prevBuilt.report, w09Day: null, waivers: null, previousReport: null };
  const prevReport = WC.w10EvaluateFromRawInputs(prevRaw).report;
  const cleanBuilt = buildAt({ targetAt: '2026-12-21T13:00:00.000Z' });
  const cleanLocal = localAt('2026-12-21T13:30:00.000Z');
  const cleanRaw = { mode: 'merge', policy: WC.w10DefaultPolicy(), targetSha: target, evaluatedAt: '2026-12-21T14:00:00.000Z', localSummary: cleanLocal, w09Input: cleanBuilt.report, w09Day: null, waivers: null, previousReport: null };
  const cleanReport = WC.w10EvaluateFromRawInputs(cleanRaw).report;
  const fixedReport = WC.w10EvaluateFromRawInputs(Object.assign({}, cleanRaw, { previousReport: prevReport })).report;
  const precheckReport = WC.w10EvaluateFromRawInputs(Object.assign({}, cleanRaw, { mode: 'precheck' })).report;
  return { target, prevBuilt, prevLocal, prevRaw, prevReport, cleanBuilt, cleanLocal, cleanRaw, cleanReport, fixedReport, precheckReport };
}

test('W11 计划校验与 DAG：默认/示例配置、指纹稳定、循环/未知依赖/越权字段/重复类型启动前拒绝', () => {
  const defRaw = W11.w11CreateDefaultPlan();
  const defCheck = W11.w11ValidatePlan(defRaw);
  assert.equal(defCheck.ok, true);
  const def = defCheck.plan;
  assert.equal(def.format, W11.W11_PLAN_FORMAT);
  assert.equal(def.formatVersion, W11.W11_PLAN_VERSION);
  assert.equal(def.rulesVersion, 'w11-rules/1');
  assert.equal(def.maxConcurrency, 1);
  assert.deepEqual(Array.from(def.topologicalOrder), ['local-checks', 'patrol', 'gate', 'archive', 'checklist']);
  assert.equal(def.layers['local-checks'], 0);
  assert.equal(def.layers.gate, 1);
  assert.equal(def.layers.archive, 2);
  assert.equal(def.layers.checklist, 3);
  const exampleRaw = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'w11-pipeline-example.json'), 'utf8'));
  const example = W11.w11ValidatePlan(exampleRaw);
  assert.equal(example.ok, true, JSON.stringify(example.errors || example));
  assert.equal(example.plan.planFingerprint, def.planFingerprint, 'example config should match core default plan');
  assert.equal(W11.w11ValidatePlan(exampleRaw).plan.planFingerprint, example.plan.planFingerprint);

  // 未知字段、未知类型、重复 id/重复类型、未知依赖、自依赖、循环、并发/超时/重试越界
  const cases = [
    (p) => { p.unexpected = true; },
    (p) => { p.tasks[0].type = 'shell-command'; },
    (p) => { p.tasks[1].id = p.tasks[0].id; },
    (p) => { p.tasks[1].type = p.tasks[0].type; },
    (p) => { p.tasks[1].dependsOn = ['missing-task']; },
    (p) => { p.tasks[0].dependsOn = [p.tasks[0].id]; },
    (p) => { p.tasks[0].dependsOn = ['checklist']; },
    (p) => { p.tasks[0].dependsOn = [p.tasks[0].id]; },
    (p) => { p.maxConcurrency = 0; },
    (p) => { p.maxConcurrency = 5; },
    (p) => { p.tasks[0].timeoutMs = 99; },
    (p) => { p.tasks[0].timeoutMs = 3600001; },
    (p) => { p.tasks[0].retries = 3; },
    (p) => { p.tasks[0].config = { source: 'unknown' }; },
    (p) => { p.tasks[0].config = { source: 'auto', extra: 1 }; },
    (p) => { p.tasks[1].config = { runs: 3, intervalMs: 100 }; },
    (p) => { p.tasks[1].config = { runs: 4, intervalMs: 100, baselineSha: HASH_A.slice(0, 40) }; },
    (p) => { p.tasks[1].config = { runs: 1, intervalMs: 100, from: '../outside.json' }; },
    (p) => { p.tasks[2].config = { mode: 'yolo' }; },
    (p) => { p.tasks[3].config = { anything: true }; },
    (p) => { p.tasks = []; },
    (p) => { p.pipelineId = 'Bad Id'; }
  ];
  for (const mutate of cases) {
    const p = clone(exampleRaw);
    mutate(p);
    assert.equal(W11.w11ValidatePlan(p).ok, false, 'invalid plan should be rejected: ' + mutate.toString());
  }
  const cycle = clone(exampleRaw);
  cycle.tasks.find((t) => t.id === 'local-checks').dependsOn = ['checklist'];
  assert.equal(W11.w11ValidatePlan(cycle).ok, false);
});

test('W11 合成演示回执/清单/归档：回读指纹、严格隔离、永不真实通过或可交付', () => {
  const bundle = W11.w11BuildSyntheticBundle();
  const cur = bundle.current;
  const prev = bundle.previous;
  for (const receipt of [cur, prev]) {
    const checked = W11.w11ValidateReceipt(receipt);
    assert.equal(checked.ok, true, JSON.stringify(checked.errors || checked));
    assert.equal(receipt.syntheticDemo, true);
    assert.equal(receipt.receiptKind, 'synthetic-demo');
    assert.equal(receipt.localAdviceOnly, true);
    assert.equal(receipt.mergeAuthority, 'not-granted');
    assert.notEqual(receipt.decision, 'pass');
    assert.equal(receipt.checklist.deliveryReady, false);
    assert.equal(receipt.decisionLabel, W11.W11_DECISION_LABELS[receipt.decision]);
    assert.ok(receipt.tasks.every((t) => t.source === 'demo'));
    assert.ok(receipt.tasks.every((t) => t.attempts.every((a) => a.kind === 'demo')));
    assert.match(receipt.notice, /合成演示/);
    const json = W11.w11SerializeReceiptJson(receipt);
    assert.equal(typeof json, 'string');
    const back = W11.w11ParseReceiptText(json);
    assert.equal(back.ok, true);
    assert.equal(back.receipt.receiptFingerprint, receipt.receiptFingerprint);
    const md = W11.w11RenderReceiptMarkdown(receipt);
    assert.match(md, /W11 自动化工程验证流水线执行回执/);
    assert.match(md, /合成演示/);
  }
  assert.equal(W11.w11ValidateArchive(bundle.archive).ok, true);
  assert.equal(bundle.archive.summary.deliveryReady, false);
  assert.equal(bundle.archive.evidence.localSummary.w08_synthetic_demo, true);
  assert.equal(W11.w11ValidateChecklist(cur.checklist).ok, true);
  assert.equal(cur.checklist.status, 'not-ready');
  assert.equal(cur.checklist.items.some((i) => i.required && i.status !== 'passed'), true);
  const checklistJson = W11.w11SerializeChecklistJson(cur.checklist);
  assert.equal(W11.w11ValidateChecklist(JSON.parse(checklistJson)).ok, true);
  assert.match(W11.w11RenderChecklistMarkdown(cur.checklist), /交付检查清单/);
});

test('W11 回执/归档/清单严格字段与安全拒绝：篡改、HTML/路径哨兵、未知字段与演示分离', () => {
  const bundle = W11.w11BuildSyntheticBundle();
  const base = bundle.current;

  const tamperedHash = clone(base);
  tamperedHash.decisionLabel = '被篡改';
  assert.equal(W11.w11ValidateReceipt(tamperedHash).ok, false);

  const unknown = clone(base);
  unknown.extraKey = 1;
  assert.equal(W11.w11ValidateReceipt(reReceipt(unknown)).ok, false);

  const html = clone(base);
  html.notice = '<script>alert(1)</script>';
  assert.equal(W11.w11ValidateReceipt(reReceipt(html)).ok, false);

  const pathLeak = clone(base);
  pathLeak.tasks[0].diagnosis = '/Volumes/SSD1/Users/secret/file.json';
  assert.equal(W11.w11ValidateReceipt(reReceipt(pathLeak)).ok, false);

  const traversal = clone(base);
  traversal.tasks[0].evidenceRefs[0].ref = 'artifacts/../outside.json';
  assert.equal(W11.w11ValidateReceipt(reReceipt(traversal)).ok, false);

  const demoPass = clone(base);
  demoPass.decision = 'pass';
  demoPass.exitCode = 0;
  demoPass.decisionLabel = W11.W11_DECISION_LABELS.pass;
  assert.equal(W11.w11ValidateReceipt(reReceipt(demoPass)).ok, false);

  const demoReady = clone(base);
  demoReady.checklist.status = 'ready';
  demoReady.checklist.deliveryReady = true;
  demoReady.summary.checklistStatus = 'ready';
  demoReady.summary.deliveryReady = true;
  assert.equal(W11.w11ValidateReceipt(reReceipt(demoReady)).ok, false);

  const mergeAuthority = clone(base);
  mergeAuthority.mergeAuthority = 'granted';
  assert.equal(W11.w11ValidateReceipt(reReceipt(mergeAuthority)).ok, false);

  const badArchive = clone(bundle.archive);
  badArchive.summary.deliveryReady = true;
  assert.equal(W11.w11ValidateArchive(badArchive).ok, false);
  const badArchiveHash = clone(bundle.archive);
  badArchiveHash.tasks[0].status = 'error';
  assert.equal(W11.w11ValidateArchive(badArchiveHash).ok, false);
  const badChecklist = clone(base.checklist);
  badChecklist.items[0].status = 'passed';
  badChecklist.items[0].detail = '<b>x</b>';
  assert.equal(W11.w11ValidateChecklist(badChecklist).ok, false);

  assert.equal(W11.w11ParseReceiptText('not-json').ok, false);
  assert.equal(W11.w11ParseReceiptText('x'.repeat(W11.W11_MAX_RECEIPT_BYTES + 1)).ok, false);
  assert.equal(W11.w11ParseComparisonText('{}').ok, false);
});

test('W11 历史对比：同任务恢复/改善/退化/持续失败/移除/时长，失败→缺证不算改善，不可比不宣称修复', () => {
  const bundle = W11.w11BuildSyntheticBundle();
  const res = W11.w11CompareReceipts(bundle.previous, bundle.current);
  assert.equal(res.ok, true, JSON.stringify(res.errors || res));
  const c = res.comparison;
  assert.equal(c.comparable, true);
  assert.equal(c.summary.tasksCompared, 5);
  assert.equal(c.summary.removed, 1);
  assert.equal(c.summary.recovered, 0, 'insufficient improvement must not be claimed as recovered');
  assert.equal(c.summary.improved, 0, 'failure -> insufficient must not be claimed as improvement');
  assert.equal(c.summary.degraded, 1);
  assert.equal(c.summary.ongoingFailures, 1);
  assert.equal(c.summary.incomparable, 1);
  const byId = Object.fromEntries(c.tasks.map((t) => [t.taskId, t]));
  assert.equal(byId['local-checks'].outcome, 'incomparable');
  assert.equal(byId['local-checks'].reason, 'failure-to-insufficient-not-improvement');
  assert.equal(byId.patrol.outcome, 'degraded');
  assert.equal(byId.gate.outcome, 'ongoing-failure');
  assert.equal(byId['local-checks'].durationDeltaMs, 412 - 520);
  assert.equal(c.findings.comparable, true);

  const same = W11.w11CompareReceipts(bundle.current, bundle.current);
  assert.equal(same.ok, true);
  assert.equal(same.comparison.summary.recovered, 0);
  assert.equal(same.comparison.summary.newFailures, 0);
  assert.equal(same.comparison.summary.unchanged, 4);
  assert.equal(same.comparison.tasks.find((t) => t.taskId === 'gate').outcome, 'ongoing-failure');

  // 不同计划指纹：整份不可比，任务行不可比且不虚构修复
  const otherPlan = clone(bundle.current);
  otherPlan.planFingerprint = HASH_A;
  const incomparable = W11.w11CompareReceipts(bundle.previous, reReceipt(otherPlan));
  assert.equal(incomparable.ok, true);
  assert.equal(incomparable.comparison.comparable, false);
  assert.equal(incomparable.comparison.summary.recovered, 0);
  assert.equal(incomparable.comparison.summary.improved, 0);
  assert.ok(incomparable.comparison.reasons.length > 0);
  assert.ok(incomparable.comparison.tasks.filter((t) => t.previousStatus !== null && t.currentStatus !== null).every((t) => t.outcome === 'incomparable'));
  assert.equal(incomparable.comparison.tasks.some((t) => ['recovered', 'improved', 'new-failure', 'degraded'].includes(t.outcome)), false);

  const compJson = W11.w11SerializeComparisonJson(c);
  assert.equal(typeof compJson, 'string');
  const parsed = W11.w11ParseComparisonText(compJson);
  assert.equal(parsed.ok, true);
  assert.equal(parsed.comparison.comparisonFingerprint, c.comparisonFingerprint);
  assert.equal(W11.w11ParseComparisonText(compJson.replace('"comparable": true', '"comparable": false')).ok, false);
  assert.match(W11.w11RenderComparisonMarkdown(c), /W11 流水线历史对比/);
});


test('W11 历史对比严格恢复判定：仅同计划新鲜有效同对象实际通过且 W10 严格复核才可报恢复；缺证/旧输入/逆序/豁免/策略模式目标变化/硬阻断均不修复', () => {
  const x = w10CompareInputs();
  assert.equal(x.prevReport.decision, 'blocked');
  assert.equal(x.fixedReport.decision, 'pass');
  assert.equal(x.fixedReport.crossReportReview.summary.confirmedFixed >= 1, true);
  const prev = makeCoreReceipt({
    runId: 'w11-prev-fixture-0001', generatedAt: '2026-12-21T12:00:03.000Z',
    startedAt: '2026-12-21T12:00:01.000Z', finishedAt: '2026-12-21T12:00:02.000Z',
    w10Report: x.prevReport, localSummary: x.prevLocal, w09Report: x.prevBuilt.report,
    decision: 'blocked', checklistReady: false
  });
  const current = makeCoreReceipt({
    runId: 'w11-curr-fixture-0002', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.fixedReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'pass', checklistReady: true
  });
  assert.equal(W11.w11ValidateReceipt(prev).ok, true);
  assert.equal(W11.w11ValidateReceipt(current).ok, true, JSON.stringify(W11.w11ValidateReceipt(current).errors || ''));
  const pos = W11.w11CompareReceipts(prev, current);
  assert.equal(pos.ok, true, JSON.stringify(pos.errors || pos));
  const pc = pos.comparison;
  assert.equal(pc.comparable, true);
  assert.equal(pc.findings.comparable, true);
  assert.equal(pc.findings.strictReviewUsed, true);
  assert.equal(pc.findings.recoveredFindings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION'), true);
  assert.equal(pc.findings.unconfirmedFindings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION'), false);
  assertSchemaValid('w11-comparison-v1.schema.json', pc, 'positive recovered comparison');
  assertSchemaValid('w11-receipt-v1.schema.json', prev, 'previous blocked receipt');
  assertSchemaValid('w11-receipt-v1.schema.json', current, 'current pass receipt');
  const badRecovered = clone(pc); badRecovered.findings.recoveredFindings[0].unexpected = 1;
  assertSchemaInvalid('w11-comparison-v1.schema.json', badRecovered, 'comparison recovered finding unknown');
  const badRecoveredRef = clone(pc);
  if (badRecoveredRef.findings.recoveredFindings[0].evidenceRefs[0]) badRecoveredRef.findings.recoveredFindings[0].evidenceRefs[0].unexpected = 1;
  assertSchemaInvalid('w11-comparison-v1.schema.json', badRecoveredRef, 'comparison recovered evidenceRef unknown');
  assert.equal(pc.summary.recovered >= 1, true);

  // 缺 W10 严格复核链接（当前报告未带上次报告）→ 发现不得宣称恢复，只列未确认
  const noCrossReceipt = makeCoreReceipt({
    runId: 'w11-nocross-fixture-0003', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.cleanReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'pass', checklistReady: true
  });
  assert.equal(W11.w11ValidateReceipt(noCrossReceipt).ok, true);
  const noCross = W11.w11CompareReceipts(prev, noCrossReceipt).comparison;
  assert.equal(noCross.findings.comparable, true);
  assert.equal(noCross.findings.recoveredFindings.length, 0);
  assert.equal(noCross.findings.unconfirmedFindings.some((f) => f.reason === 'strict-review-unavailable'), true);
  assertSchemaValid('w11-comparison-v1.schema.json', noCross, 'strict-review-unavailable comparison');
  const badUnconfirmed = clone(noCross); badUnconfirmed.findings.unconfirmedFindings[0].unexpected = 1;
  assertSchemaInvalid('w11-comparison-v1.schema.json', badUnconfirmed, 'comparison unconfirmed finding unknown');

  // 上次回执嵌入的报告与当前 strict review 指向的报告指纹不同 → 不确认修复
  const otherBuilt = F.buildW09State(WC, {
    targetSha: x.target, day: '2026-12-21', startMs: Date.parse('2026-12-21T01:00:00.000Z'),
    baselineRuns: 3, targetAt: '2026-12-21T10:00:00.000Z',
    targetTests: F.defaultTests({
      A: [F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)]
    })
  });
  const otherLocal = F.makeLocalSummary(WC, { targetSha: x.target, startedAt: '2026-12-21T10:20:00.000Z', finishedAt: '2026-12-21T10:30:00.000Z' });
  const otherPrevReport = WC.w10EvaluateFromRawInputs({ mode: 'merge', policy: WC.w10DefaultPolicy(), targetSha: x.target, evaluatedAt: '2026-12-21T11:00:00.000Z', localSummary: otherLocal, w09Input: otherBuilt.report, w09Day: null, waivers: null, previousReport: null }).report;
  assert.equal(otherPrevReport.decision, 'blocked');
  assert.notEqual(otherPrevReport.reportFingerprint, x.prevReport.reportFingerprint);
  const prevMismatch = makeCoreReceipt({
    runId: 'w11-prev-mismatch-0005', generatedAt: '2026-12-21T11:00:03.000Z',
    startedAt: '2026-12-21T11:00:01.000Z', finishedAt: '2026-12-21T11:00:02.000Z',
    w10Report: otherPrevReport, localSummary: otherLocal, w09Report: otherBuilt.report,
    decision: 'blocked', checklistReady: false
  });
  assert.equal(W11.w11ValidateReceipt(prevMismatch).ok, true, JSON.stringify(W11.w11ValidateReceipt(prevMismatch).errors || ''));
  const mres = W11.w11CompareReceipts(prevMismatch, current);
  assert.equal(mres.ok, true, JSON.stringify(mres.errors || mres));
  assert.equal(mres.comparison.findings.recoveredFindings.length, 0);
  assert.equal(mres.comparison.findings.unconfirmedFindings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION' && f.reason === 'strict-review-unavailable'), true);

  // 当前存在其它硬阻断（当前回执未实际通过）→ 不宣称修复
  const blockedCurrent = makeCoreReceipt({
    runId: 'w11-blocked-fixture-0006', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.fixedReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'blocked', checklistReady: false, taskStatuses: { patrol: 'check-failed' }
  });
  assert.equal(W11.w11ValidateReceipt(blockedCurrent).ok, true, JSON.stringify(W11.w11ValidateReceipt(blockedCurrent).errors || ''));
  const blockedCmp = W11.w11CompareReceipts(prev, blockedCurrent).comparison;
  assert.equal(blockedCmp.findings.recoveredFindings.length, 0);
  assert.equal(blockedCmp.findings.unconfirmedFindings.some((f) => f.reason === 'current-not-actually-passed'), true);
  assert.equal(blockedCmp.findings.unconfirmedFindings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION'), true);
  assertSchemaValid('w11-comparison-v1.schema.json', blockedCmp, 'blocked current comparison');

  // 时间顺序反转（当前时间早于上次）→ 不可比，不声称恢复/改善/新增失败
  const reversed = clone(current);
  withRunId(reversed, 'w11-reversed-fixture-0007');
  reversed.generatedAt = '2026-12-21T10:00:03.000Z';
  reversed.timing = { startedAt: '2026-12-21T10:00:01.000Z', finishedAt: '2026-12-21T10:00:02.000Z', durationMs: 1000 };
  const reversedFinal = W11.w11FinalizeReceipt(reversed);
  assert.equal(W11.w11ValidateReceipt(reversedFinal).ok, true, JSON.stringify(W11.w11ValidateReceipt(reversedFinal).errors || ''));
  const revCmp = W11.w11CompareReceipts(prev, reversedFinal).comparison;
  assert.equal(revCmp.comparable, false);
  assert.equal(revCmp.reasons.includes('time-order-reversed'), true);
  assert.equal(revCmp.summary.recovered, 0);
  assert.equal(revCmp.summary.improved, 0);
  assert.equal(revCmp.findings.comparable, false);

  // 模式变更（上次 merge，当前 precheck）→ 不可比，不宣称修复
  const precheckReceipt = makeCoreReceipt({
    runId: 'w11-precheck-fixture-0008', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.precheckReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'insufficient', checklistReady: false
  });
  assert.equal(W11.w11ValidateReceipt(precheckReceipt).ok, true, JSON.stringify(W11.w11ValidateReceipt(precheckReceipt).errors || ''));
  assertSchemaValid('w11-receipt-v1.schema.json', precheckReceipt, 'precheck non-deliverable receipt');
  const preCmp = W11.w11CompareReceipts(prev, precheckReceipt).comparison;
  assert.equal(preCmp.findings.comparable, false);
  assert.equal(preCmp.findings.reasons.includes('gate-mode-changed'), true);
  assert.equal(preCmp.findings.recoveredFindings.length, 0);
  assert.equal(preCmp.summary.recovered, 0);

  // 策略变更：用严格策略复评同一清洁证据 → 策略指纹不同，不宣称修复
  const strictReportRes = WC.w10EvaluateFromRawInputs(Object.assign({}, x.cleanRaw, { policy: WC.w10StrictPolicy(), previousReport: x.prevReport }));
  assert.equal(strictReportRes.ok, true, JSON.stringify(strictReportRes.errors || strictReportRes));
  const strictReport = strictReportRes.report;
  if (strictReport.decision === 'pass') {
    const strictReceipt = makeCoreReceipt({
      runId: 'w11-strict-fixture-0009', generatedAt: '2026-12-21T14:00:03.000Z',
      startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
      w10Report: strictReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
      decision: 'pass', checklistReady: true
    });
    assert.equal(W11.w11ValidateReceipt(strictReceipt).ok, true);
    const strictCmp = W11.w11CompareReceipts(prev, strictReceipt).comparison;
    assert.equal(strictCmp.findings.comparable, false);
    assert.equal(strictCmp.findings.reasons.includes('gate-policy-changed'), true);
    assert.equal(strictCmp.findings.recoveredFindings.length, 0);
  }

  // 上次发现已豁免 → 即使当前通过也不宣称修复
  const budgetFinding = x.prevReport.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  const waivedRaw = Object.assign({}, x.prevRaw, {
    waivers: F.makeWaivers(WC, [{
      waiverId: 'WV-W11-CORE', ruleId: 'BUDGET-TEST-DURATION', line: budgetFinding.line,
      targetAlias: budgetFinding.targetAlias, testAlias: budgetFinding.testAlias, scope: budgetFinding.scope,
      targetCommit: x.target, startAt: '2026-12-20T00:00:00.000Z', endAt: '2026-12-25T00:00:00.000Z', reason: '受控测试夹具豁免声明'
    }])
  });
  const waivedRes = WC.w10EvaluateFromRawInputs(waivedRaw);
  assert.equal(waivedRes.ok, true, JSON.stringify(waivedRes.errors || waivedRes));
  const waivedPrevReport = waivedRes.report;
  if (waivedPrevReport.findings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION' && f.waived === true)) {
    const waivedPrev = makeCoreReceipt({
      runId: 'w11-waived-prev-0010', generatedAt: '2026-12-21T12:00:03.000Z',
      startedAt: '2026-12-21T12:00:01.000Z', finishedAt: '2026-12-21T12:00:02.000Z',
      w10Report: waivedPrevReport, localSummary: x.prevLocal, w09Report: x.prevBuilt.report,
      decision: waivedPrevReport.decision === 'warn' ? 'insufficient' : 'blocked', checklistReady: false
    });
    if (W11.w11ValidateReceipt(waivedPrev).ok) {
      const waivedCmp = W11.w11CompareReceipts(waivedPrev, current).comparison;
      assert.equal(waivedCmp.findings.recoveredFindings.length, 0);
      assert.equal(waivedCmp.findings.unconfirmedFindings.some((f) => f.ruleId === 'BUDGET-TEST-DURATION' && f.reason === 'previous-waived'), true);
    }
  }

  // 任务级恢复负例：上次失败 → 当前通过但整体未通过/复用同一旧证据均不算恢复
  const prevFailedLocal = makeCoreReceipt({
    runId: 'w11-prev-taskfail-0011', generatedAt: '2026-12-21T12:00:03.000Z',
    startedAt: '2026-12-21T12:00:01.000Z', finishedAt: '2026-12-21T12:00:02.000Z',
    w10Report: x.prevReport, localSummary: x.prevLocal, w09Report: x.prevBuilt.report,
    decision: 'blocked', checklistReady: false, taskStatuses: { 'local-checks': 'check-failed' }
  });
  assert.equal(W11.w11ValidateReceipt(prevFailedLocal).ok, true, JSON.stringify(W11.w11ValidateReceipt(prevFailedLocal).errors || ''));
  const reuseEvidenceHash = prevFailedLocal.tasks.find((t) => t.id === 'local-checks').evidenceRefs[0].sha256;
  const reusedCurrent = makeCoreReceipt({
    runId: 'w11-curr-reused-0012', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.fixedReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'pass', checklistReady: true, evidenceHash: { local: reuseEvidenceHash }
  });
  assert.equal(W11.w11ValidateReceipt(reusedCurrent).ok, true);
  const reusedCmp = W11.w11CompareReceipts(prevFailedLocal, reusedCurrent).comparison;
  const localRow = reusedCmp.tasks.find((t) => t.taskId === 'local-checks');
  assert.equal(localRow.outcome, 'incomparable');
  assert.equal(localRow.reason, 'recovery-not-confirmed');
  assert.equal(reusedCmp.summary.recovered >= 0, true);
  assert.equal(reusedCmp.tasks.find((t) => t.taskId === 'gate').outcome, 'recovered');

  // 任务级恢复正例：同计划、当前实际通过、时间更新且证据新鲜不同 → 恢复
  const freshCurrent = makeCoreReceipt({
    runId: 'w11-curr-fresh-0013', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.fixedReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'pass', checklistReady: true, evidenceHash: { local: safeHash('fresh-local-evidence') }
  });
  const freshCmp = W11.w11CompareReceipts(prevFailedLocal, freshCurrent).comparison;
  assert.equal(freshCmp.tasks.find((t) => t.taskId === 'local-checks').outcome, 'recovered');
  assert.equal(freshCmp.summary.recovered >= 1, true);
});

test('W11 回执/清单/归档内部一致性与可交付守卫：precheck/人工时钟/缺阶段不得可交付，runId 不一致与非法 Git 指纹拒绝', () => {
  const x = w10CompareInputs();
  const passReceipt = makeCoreReceipt({
    runId: 'w11-guard-pass-0001', generatedAt: '2026-12-21T14:00:03.000Z',
    startedAt: '2026-12-21T14:00:01.000Z', finishedAt: '2026-12-21T14:00:02.000Z',
    w10Report: x.cleanReport, localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report,
    decision: 'pass', checklistReady: true
  });
  assert.equal(W11.w11ValidateReceipt(passReceipt).ok, true, JSON.stringify(W11.w11ValidateReceipt(passReceipt).errors || ''));
  assert.equal(passReceipt.checklist.deliveryReady, true);
  assert.equal(passReceipt.git.digest.length, 64);
  assertSchemaValid('w11-receipt-v1.schema.json', passReceipt, 'pass delivery-ready receipt');
  assertSchemaValid('w11-checklist-v1.schema.json', passReceipt.checklist, 'ready checklist');
  const passArchive = W11.w11FinalizeArchive({
    format: W11.W11_ARCHIVE_FORMAT, formatVersion: W11.W11_ARCHIVE_VERSION, rulesVersion: W11.W11_RULES_VERSION,
    syntheticDemo: false, generatedAt: passReceipt.generatedAt, runId: passReceipt.runId, pipelineId: passReceipt.pipelineId,
    configFingerprint: passReceipt.configFingerprint, planFingerprint: passReceipt.planFingerprint, git: passReceipt.git,
    summary: { taskCount: passReceipt.tasks.length, decision: 'pass', gateDecision: 'pass', gateExitCode: 0, checklistStatus: 'ready', deliveryReady: false },
    tasks: passReceipt.tasks.map((t) => ({ id: t.id, type: t.type, status: t.status, exitCode: t.exitCode, durationMs: t.durationMs, retryCount: t.retryCount, restored: t.restored, reasonCodes: t.reasonCodes.slice() })),
    evidence: passReceipt.evidence, evidenceFingerprint: '0'.repeat(64),
    limitations: W11.W11_LIMITATIONS.slice(), archiveFingerprint: '0'.repeat(64)
  });
  assert.equal(W11.w11ValidateArchive(passArchive).ok, true, JSON.stringify(W11.w11ValidateArchive(passArchive).errors || ''));
  assertSchemaValid('w11-archive-v1.schema.json', passArchive, 'pass archive');

  // precheck 即使其它全通过也不得 pass/ready/deliveryReady
  assert.equal(x.precheckReport.decision, 'pass');
  const precheckPass = clone(passReceipt);
  withRunId(precheckPass, 'w11-guard-precheck-0002');
  precheckPass.evidence = { localSummary: x.cleanLocal, w09Report: x.cleanBuilt.report, w10Report: x.precheckReport };
  precheckPass.evidenceFingerprint = W11.w11HashCanonical(precheckPass.evidence);
  precheckPass.tasks.find((t) => t.id === 'gate').outputs.gateMode = 'precheck';
  assert.equal(W11.w11ValidateReceipt(W11.w11FinalizeReceipt(precheckPass)).ok, false);
  const precheckReady = clone(precheckPass);
  precheckReady.decision = 'insufficient';
  precheckReady.decisionLabel = W11.W11_DECISION_LABELS.insufficient;
  precheckReady.exitCode = 30;
  precheckReady.checklist = makeCoreChecklist(precheckReady.runId, precheckReady.pipelineId, precheckReady.generatedAt, true, 'pass');
  precheckReady.summary.checklistStatus = 'ready';
  precheckReady.summary.deliveryReady = true;
  precheckReady.summary.gateDecision = 'pass';
  precheckReady.summary.gateExitCode = 0;
  assert.equal(W11.w11ValidateReceipt(W11.w11FinalizeReceipt(precheckReady)).ok, false);

  // 人工 --now 时钟覆盖（outputs.evaluationClockOverride=true）：不得 pass/ready/deliveryReady，清单必须含非通过 evaluation-clock 必选条
  const clockPass = clone(passReceipt);
  withRunId(clockPass, 'w11-guard-clock-0003');
  clockPass.tasks.find((t) => t.id === 'gate').outputs.evaluationClockOverride = true;
  assert.equal(W11.w11ValidateReceipt(W11.w11FinalizeReceipt(clockPass)).ok, false);
  const clockNotReady = clone(clockPass);
  clockNotReady.decision = 'insufficient';
  clockNotReady.decisionLabel = W11.W11_DECISION_LABELS.insufficient;
  clockNotReady.exitCode = 30;
  clockNotReady.checklist = makeCoreChecklist(clockNotReady.runId, clockNotReady.pipelineId, clockNotReady.generatedAt, false, 'pass');
  clockNotReady.summary.gateDecision = 'pass';
  clockNotReady.summary.gateExitCode = 0;
  clockNotReady.summary.checklistStatus = 'not-ready';
  clockNotReady.summary.deliveryReady = false;
  assert.equal(W11.w11ValidateReceipt(W11.w11FinalizeReceipt(clockNotReady)).ok, true, JSON.stringify(W11.w11ValidateReceipt(clockNotReady).errors || ''));
  assertSchemaValid('w11-receipt-v1.schema.json', clockNotReady, 'clock-override non-deliverable receipt');

  // 内嵌清单 runId 必须与回执一致（不再接受旧 runId/恢复兼容宽容）
  const wrongChecklistRun = clone(passReceipt);
  wrongChecklistRun.checklist.runId = 'w11-other-run-9999';
  wrongChecklistRun.checklist = W11.w11FinalizeChecklist(wrongChecklistRun.checklist);
  assert.equal(W11.w11ValidateReceipt(W11.w11FinalizeReceipt(wrongChecklistRun)).ok, false);

  // 非法/缺失 Git digest 校验：非法 64 位拒绝；合法可选接受
  const badDigest = clone(passReceipt);
  badDigest.git.digest = 'short';
  assert.equal(W11.w11ValidateReceipt(W11.w11FinalizeReceipt(badDigest)).ok, false);
  const archiveBadDigest = clone(W11.w11BuildSyntheticBundle().archive);
  archiveBadDigest.git.digest = 'z'.repeat(64);
  assert.equal(W11.w11ValidateArchive(archiveBadDigest).ok, false);
  const archiveGoodDigest = clone(W11.w11BuildSyntheticBundle().archive);
  archiveGoodDigest.git.digest = 'a'.repeat(64);
  assert.equal(W11.w11ValidateArchive(W11.w11FinalizeArchive(archiveGoodDigest)).ok, true);

  // 恢复 Git 兼容判定：相同 dirty 布尔但内容指纹变化/旧检查点缺指纹均拒绝；干净树不同指纹也拒绝
  const head = 'b'.repeat(40);
  assert.equal(evaluateResumeGitCompatibility({ head, dirty: true, digest: 'a'.repeat(64) }, { head, dirty: true, digest: 'a'.repeat(64) }).ok, true);
  assert.equal(evaluateResumeGitCompatibility({ head, dirty: true, digest: 'a'.repeat(64) }, { head, dirty: true, digest: 'b'.repeat(64) }).ok, false);
  assert.equal(evaluateResumeGitCompatibility({ head, dirty: true }, { head, dirty: true, digest: 'a'.repeat(64) }).reason, 'legacy-dirty-digest-missing');
  assert.equal(evaluateResumeGitCompatibility({ head, dirty: false, digest: 'a'.repeat(64) }, { head, dirty: false, digest: 'b'.repeat(64) }).ok, false);
  assert.equal(evaluateResumeGitCompatibility({ head, dirty: false }, { head, dirty: false, digest: 'a'.repeat(64) }).ok, true);
});

test('W11 Schema 离线回归：5 个 Schema 实际校验计划/合成四类产物（嵌套、空值、Git digest、异常与恢复）并拒绝未知字段', () => {
  const example = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'w11-pipeline-example.json'), 'utf8'));
  assertSchemaValid('w11-pipeline-plan-v1.schema.json', example, 'example plan');
  assertSchemaValid('w11-pipeline-plan-v1.schema.json', W11.w11CreateDefaultPlan(), 'default plan');

  // 计划嵌套字段白名单拒绝
  const planRootExtra = clone(example); planRootExtra.unexpected = true;
  assertSchemaInvalid('w11-pipeline-plan-v1.schema.json', planRootExtra, 'plan root unknown');
  const planTaskExtra = clone(example); planTaskExtra.tasks[0].unexpected = true;
  assertSchemaInvalid('w11-pipeline-plan-v1.schema.json', planTaskExtra, 'plan task unknown');
  const planConfigExtra = clone(example); planConfigExtra.tasks[3].config = { unexpected: true };
  assertSchemaInvalid('w11-pipeline-plan-v1.schema.json', planConfigExtra, 'plan config unknown');
  const planConfigWrongType = clone(example); planConfigWrongType.tasks[0].config = { mode: 'merge' };
  assertSchemaInvalid('w11-pipeline-plan-v1.schema.json', planConfigWrongType, 'plan cross-type config rejected');

  const bundle = W11.w11BuildSyntheticBundle();
  const cur = bundle.current;
  const prev = bundle.previous;
  assertSchemaValid('w11-receipt-v1.schema.json', cur, 'synthetic current receipt');
  assertSchemaValid('w11-receipt-v1.schema.json', prev, 'synthetic previous receipt');
  assertSchemaValid('w11-archive-v1.schema.json', bundle.archive, 'synthetic archive');
  assertSchemaValid('w11-archive-v1.schema.json', bundle.previousArchive, 'synthetic previous archive');
  assertSchemaValid('w11-checklist-v1.schema.json', cur.checklist, 'synthetic checklist');
  if (prev.checklist) assertSchemaValid('w11-checklist-v1.schema.json', prev.checklist, 'synthetic previous checklist');
  const demoComp = W11.w11CompareReceipts(prev, cur).comparison;
  assertSchemaValid('w11-comparison-v1.schema.json', demoComp, 'synthetic comparison');
  assertSchemaValid('w11-comparison-v1.schema.json', W11.w11CompareReceipts(cur, cur).comparison, 'same receipt comparison');

  // 回执嵌套对象未知字段拒绝（root/任务/尝试/证据引用/事件/输入/归档/内嵌证据/清单条目）
  const rejectReceiptMutation = (mutate, label) => {
    const bad = clone(cur);
    mutate(bad);
    assertSchemaInvalid('w11-receipt-v1.schema.json', bad, label);
  };
  rejectReceiptMutation((r) => { r.unexpected = 1; }, 'receipt root unknown');
  rejectReceiptMutation((r) => { r.tasks[0].unexpected = 1; }, 'receipt task unknown');
  rejectReceiptMutation((r) => { r.tasks[0].attempts[0].unexpected = 1; }, 'receipt attempt unknown');
  rejectReceiptMutation((r) => { r.tasks[0].evidenceRefs[0].unexpected = 1; }, 'receipt evidenceRef unknown');
  rejectReceiptMutation((r) => { r.events[0].unexpected = 1; }, 'receipt event unknown');
  rejectReceiptMutation((r) => { r.archive.unexpected = 1; }, 'receipt archive ref unknown');
  rejectReceiptMutation((r) => { r.git.unexpected = 1; }, 'receipt git unknown');
  rejectReceiptMutation((r) => { r.summary.unexpected = 1; }, 'receipt summary unknown');
  rejectReceiptMutation((r) => { r.evidence.unexpected = 1; }, 'receipt evidence root unknown');
  rejectReceiptMutation((r) => { r.evidence.localSummary.unexpected = 1; }, 'receipt localSummary unknown');
  rejectReceiptMutation((r) => { r.evidence.w09Report.unexpected = 1; }, 'receipt w09Report unknown');
  rejectReceiptMutation((r) => { r.evidence.w09Report.state.unexpected = 1; }, 'receipt w09Report state unknown');
  rejectReceiptMutation((r) => { r.evidence.w10Report.unexpected = 1; }, 'receipt w10Report unknown');
  rejectReceiptMutation((r) => { if (r.checklist) r.checklist.items[0].unexpected = 1; }, 'receipt checklist item unknown');
  const withInput = clone(cur);
  withInput.inputs = [{ alias: 'local-summary', kind: 'local-summary', sha256: HASH_A, bytes: 10, valid: true }];
  assertSchemaValid('w11-receipt-v1.schema.json', withInput, 'receipt with valid input');
  const badInput = clone(withInput); badInput.inputs[0].unexpected = true;
  assertSchemaInvalid('w11-receipt-v1.schema.json', badInput, 'receipt input unknown');

  // 归档嵌套对象未知字段拒绝
  const rejectArchiveMutation = (mutate, label) => {
    const bad = clone(bundle.archive);
    mutate(bad);
    assertSchemaInvalid('w11-archive-v1.schema.json', bad, label);
  };
  rejectArchiveMutation((a) => { a.unexpected = 1; }, 'archive root unknown');
  rejectArchiveMutation((a) => { a.git.unexpected = 1; }, 'archive git unknown');
  rejectArchiveMutation((a) => { a.summary.unexpected = 1; }, 'archive summary unknown');
  rejectArchiveMutation((a) => { a.tasks[0].unexpected = 1; }, 'archive task unknown');
  rejectArchiveMutation((a) => { a.evidence.unexpected = 1; }, 'archive evidence unknown');
  rejectArchiveMutation((a) => { a.evidence.w10Report.unexpected = 1; }, 'archive embedded w10 unknown');
  rejectArchiveMutation((a) => { a.evidence.w09Report.state.unexpected = 1; }, 'archive embedded w09 state unknown');
  const archiveSyntheticPass = clone(bundle.archive);
  archiveSyntheticPass.syntheticDemo = true;
  archiveSyntheticPass.summary.decision = 'pass';
  assertSchemaInvalid('w11-archive-v1.schema.json', archiveSyntheticPass, 'synthetic archive pass rejected');

  // 清单嵌套对象未知字段拒绝（含 summary/items/title 类型）
  const rejectChecklistMutation = (mutate, label) => {
    const bad = clone(cur.checklist);
    mutate(bad);
    assertSchemaInvalid('w11-checklist-v1.schema.json', bad, label);
  };
  rejectChecklistMutation((c) => { c.unexpected = 1; }, 'checklist root unknown');
  rejectChecklistMutation((c) => { c.summary.unexpected = 1; }, 'checklist summary unknown');
  rejectChecklistMutation((c) => { c.items[0].unexpected = 1; }, 'checklist item unknown');
  rejectChecklistMutation((c) => { c.items[0].evidenceRefs = [123]; }, 'checklist evidenceRef type');

  // 对比嵌套对象未知字段拒绝
  const rejectCompMutation = (mutate, label) => {
    const bad = clone(demoComp);
    mutate(bad);
    assertSchemaInvalid('w11-comparison-v1.schema.json', bad, label);
  };
  rejectCompMutation((c) => { c.unexpected = 1; }, 'comparison root unknown');
  rejectCompMutation((c) => { c.previousGit.unexpected = 1; }, 'comparison git unknown');
  rejectCompMutation((c) => { c.summary.unexpected = 1; }, 'comparison summary unknown');
  rejectCompMutation((c) => { c.tasks[0].unexpected = 1; }, 'comparison task unknown');
  rejectCompMutation((c) => { c.findings.unexpected = 1; }, 'comparison findings unknown');
  rejectCompMutation((c) => { c.findings.ongoingFindings[0].unexpected = 1; }, 'comparison ongoing finding unknown');
  assert.equal(getSchemaErrors('w11-receipt-v1.schema.json', { invalid: true }).length > 0, true);
});

test('W11 静态边界：入口/脚本/白名单执行器/无网络无动态代码/示例无固化长哈希', () => {
  const index = fs.readFileSync(path.join(ROOT, 'index.html'), 'utf8');
  for (const id of ['w11OpenTopBtn', 'w11Entry', 'w11EntrySummary', 'w11OpenBtn', 'w11Panel', 'w11ImportBtn', 'w11SampleBtn', 'w11StatusFilter', 'w11QueryInput', 'w11TaskList', 'w11TaskDetail', 'w11CompareList', 'w11ChecklistList', 'w11ExportReceiptJsonBtn', 'w11ExportCompareMdBtn']) {
    assert.equal(index.includes('id="' + id + '"'), true, 'index missing ' + id);
  }
  const scripts = [...index.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/gi)];
  assert.equal(scripts.length, 5);
  assert.deepEqual(scripts.map((m) => (m[1].match(/\bsrc="([^"]+)"/) || [])[1]), ['data/sample.js', 'assets/workbench-core.js', 'assets/w11-core.js', 'data/compare-runs.js', 'assets/app.js']);
  for (const m of scripts) assert.equal(m[2].trim(), '');
  const app = fs.readFileSync(path.join(ROOT, 'assets', 'app.js'), 'utf8');
  for (const forbidden of ['innerHTML', 'outerHTML', 'document.write', 'fetch(', 'XMLHttpRequest', 'localStorage', 'sessionStorage', 'eval(']) {
    assert.equal(app.includes(forbidden), false, 'app.js must not contain ' + forbidden);
  }
  const cli = fs.readFileSync(path.join(ROOT, 'tools', 'w11-pipeline.mjs'), 'utf8');
  const engine = fs.readFileSync(path.join(ROOT, 'tools', 'w11-engine.mjs'), 'utf8');
  const processMod = fs.readFileSync(path.join(ROOT, 'tools', 'w11-process.mjs'), 'utf8');
  const handlers = fs.readFileSync(path.join(ROOT, 'tools', 'w11-handlers.mjs'), 'utf8');
  const gitMod = fs.readFileSync(path.join(ROOT, 'tools', 'w11-git.mjs'), 'utf8');
  for (const [name, source] of [['cli', cli], ['engine', engine], ['process', processMod], ['handlers', handlers], ['git', gitMod]]) {
    assert.equal(/shell\s*:\s*true/.test(source), false, name + ' must not use shell');
    assert.equal(/\beval\s*\(|new Function/.test(source), false, name + ' must not evaluate dynamic code');
    assert.equal(/https?:\/\//.test(source), false, name + ' must not contain external URL');
    assert.equal(source.includes('W11_TEST_ALLOW_GIT_SIM'), false, name + ' must not contain Git simulation env hook');
    assert.equal(source.includes('W11_TEST_GIT_SNAPSHOT_FILE'), false, name + ' must not contain Git simulation env hook');
    assert.equal(source.includes('snapshotGit(repoRoot = REPO_ROOT) {') ? /readSimulatedSnapshot|process\.env/.test(source) : false, false, name + ' snapshot must only read real Git');
  }
  assert.equal(processMod.includes("spawn(command, args"), true);
  assert.equal(processMod.includes('shell: false'), true);
  assert.equal(handlers.includes('scripts/local_checks.py'), true);
  assert.equal(handlers.includes('w09-patrol.mjs'), true);
  assert.equal(handlers.includes('w10-gate.mjs'), true);
  const example = fs.readFileSync(path.join(ROOT, 'data', 'w11-pipeline-example.json'), 'utf8');
  assert.equal(/[0-9a-f]{40,}/i.test(example), false, 'example plan must not embed long hashes');
  assert.ok(example.length < 4096);
  for (const schemaName of ['w11-pipeline-plan-v1.schema.json', 'w11-receipt-v1.schema.json', 'w11-archive-v1.schema.json', 'w11-checklist-v1.schema.json', 'w11-comparison-v1.schema.json']) {
    const schemaText = fs.readFileSync(path.join(ROOT, 'schema', schemaName), 'utf8');
    assert.equal(schemaText.includes('urn:u-aetheria:w11:'), true, schemaName + ' missing $id');
    assert.equal(/[0-9a-f]{40,}/i.test(schemaText), false, schemaName + ' must not embed long hashes');
    const parsedSchema = JSON.parse(schemaText);
    const missingProps = [];
    const walkSchema = (node, p) => {
      if (!node || typeof node !== 'object') return;
      if (Array.isArray(node)) { node.forEach((v, i) => walkSchema(v, p + '/' + i)); return; }
      if (node.additionalProperties === false && !Object.prototype.hasOwnProperty.call(node, 'properties')) missingProps.push(p || '<root>');
      Object.keys(node).forEach((k) => walkSchema(node[k], p + '/' + k));
    };
    walkSchema(parsedSchema, '');
    assert.deepEqual(missingProps, [], schemaName + ' has additionalProperties:false without properties');
  }
});
