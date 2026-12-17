import test, { after } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync, execFileSync } from 'node:child_process';
import { loadW11Core } from '../tools/w11-core-loader.mjs';
import { runPipeline, verifyOldRunForResume } from '../tools/w11-engine.mjs';
import { createTaskHandlers } from '../tools/w11-handlers.mjs';
import { sha256Text } from '../tools/w11-process.mjs';
import { computeGitSnapshot, evaluateResumeGitCompatibility, gitSnapshotsEqual, describeGitDrift, snapshotGit } from '../tools/w11-git.mjs';
import { assertSchemaValid } from './w11-schema-validator.mjs';
import * as F from './w10-fixtures.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO = path.resolve(ROOT, '..', '..');
const CLI = path.join(ROOT, 'tools', 'w11-pipeline.mjs');
const EVIDENCE = path.join(ROOT, 'evidence');
const { core: WC, w11: W11 } = loadW11Core();
const STAMP = String(process.pid) + '-' + Date.now().toString(36);
const inputRoot = path.join(EVIDENCE, '.w11-cli-inputs-' + STAMP);
fs.mkdirSync(inputRoot, { recursive: true, mode: 0o700 });
const createdOutputDirs = [];
const createdExternalParents = [];
const EXTERNAL_PARENT_ENV = 'W11_TEST_EXTERNAL_PARENT';

function cleanupOwnPath(target, baseDir, prefix) {
  if (typeof target !== 'string') return;
  const resolved = path.resolve(target);
  if (path.dirname(resolved) !== path.resolve(baseDir)) return;
  if (!path.basename(resolved).startsWith(prefix)) return;
  if (!fs.existsSync(resolved)) return;
  const st = fs.lstatSync(resolved);
  if (st.isSymbolicLink()) return;
  fs.rmSync(resolved, { recursive: true, force: true });
}
after(() => {
  cleanupOwnPath(inputRoot, EVIDENCE, '.w11-cli-inputs-');
  for (const d of createdOutputDirs) cleanupOwnPath(d, EVIDENCE, 'w11-cli-');
  for (const p of createdExternalParents) cleanupOwnPath(p, fs.realpathSync('/tmp'), 'w11-cli-parent-');
});

function runCli(args, timeout = 45000, extraEnv = null) {
  const env = extraEnv ? Object.assign({}, process.env, extraEnv) : process.env;
  const res = spawnSync(process.execPath, [CLI, ...args], { cwd: ROOT, encoding: 'utf8', timeout, env });
  return { status: res.status, signal: res.signal, stdout: res.stdout || '', stderr: res.stderr || '' };
}
function getExternalParent() {
  const raw = process.env[EXTERNAL_PARENT_ENV] || process.env.W11_EXTERNAL_PARENT;
  if (raw) {
    assert.ok(path.isAbsolute(raw), EXTERNAL_PARENT_ENV + ' 必须是绝对路径');
    const real = fs.realpathSync(raw);
    assert.equal(fs.lstatSync(real).isDirectory(), true);
    return { parent: real, cleanup: false };
  }
  const parent = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'w11-cli-parent-'));
  fs.chmodSync(parent, 0o700);
  createdExternalParents.push(parent);
  return { parent, cleanup: true };
}
function hashDirectoryTree(dir) {
  const h = crypto.createHash('sha256');
  function walk(rel) {
    const full = rel ? path.join(dir, rel) : dir;
    const names = fs.readdirSync(full).sort();
    for (const name of names) {
      const childRel = rel ? rel + '/' + name : name;
      const childFull = path.join(dir, childRel);
      const st = fs.lstatSync(childFull);
      h.update(childRel + '|' + (st.mode & 0o777) + '|');
      if (st.isSymbolicLink()) h.update('link:' + fs.readlinkSync(childFull));
      else if (st.isDirectory()) { h.update('dir'); walk(childRel); }
      else if (st.isFile()) h.update(fs.readFileSync(childFull));
      else h.update('other');
      h.update('\0');
    }
  }
  walk('');
  return h.digest('hex');
}
function makeInjectedPreflight(rawPlan, localText, tag) {
  const checked = W11.w11ValidatePlan(rawPlan);
  assert.equal(checked.ok, true, JSON.stringify(checked.errors || checked));
  const plan = checked.plan;
  const preflight = {
    plan: plan, configFingerprint: sha256Text('w11-injected-config-' + tag),
    planFingerprint: plan.planFingerprint, inputs: [], secrets: [ROOT, EVIDENCE],
    effective: {
      gateMode: null, gateNow: null, localSource: 'import', w09FromText: null, w09BaselineSha: null,
      policyText: null, waiversText: null, previousText: null, localSummaryText: localText
    }
  };
  return preflight;
}
async function runInjectedPipeline(preflight, outDir, git, gitProbe, options = {}) {
  fs.mkdirSync(outDir, { recursive: true, mode: 0o700 });
  return await runPipeline({
    plan: preflight.plan, handlers: createTaskHandlers(preflight), outDirReal: outDir,
    inputs: preflight.inputs, git: git, configFingerprint: preflight.configFingerprint,
    runId: options.runId, control: options.control || undefined, progress: null,
    secrets: preflight.secrets, restored: options.restored || null, workspaceRoot: ROOT,
    gitProbe: gitProbe
  });
}
function makeGitProbe(sequence) {
  const list = Array.isArray(sequence) ? sequence : [sequence];
  let calls = 0;
  return { probe: async () => list[Math.min(calls++, list.length - 1)], calls: () => calls };
}
function writeInput(name, content) {
  const p = path.join(inputRoot, name);
  fs.writeFileSync(p, typeof content === 'string' ? content : JSON.stringify(content, null, 2) + '\n', { mode: 0o600 });
  return p;
}
function newOut(name) {
  const dir = path.join(EVIDENCE, 'w11-cli-' + name + '-' + STAMP);
  createdOutputDirs.push(dir);
  return dir;
}
function relOut(dir) { return 'evidence/' + path.basename(dir); }
function cleanupDir(dir) { cleanupOwnPath(dir, EVIDENCE, 'w11-cli-'); }
function actualHead() {
  const out = execFileSync('/usr/bin/git', ['-C', REPO, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  assert.match(out, /^[0-9a-f]{40}$/);
  return out;
}
function actualDirty() {
  const out = execFileSync('/usr/bin/git', ['-C', REPO, 'status', '--porcelain', '--untracked-files=normal'], { encoding: 'utf8' });
  return out.trim().length > 0;
}
function parseLines(stdout) {
  return stdout.split('\n').filter((l) => l.trim().length > 0).map((l) => { try { return JSON.parse(l); } catch (error) { return { raw: l }; } });
}
function localSummaryText(options = {}) {
  const head = options.targetSha || actualHead();
  const now = options.nowMs || Date.now();
  const summary = F.makeLocalSummary(WC, Object.assign({
    targetSha: head,
    startedAt: new Date(now - 15 * 60 * 1000).toISOString(),
    finishedAt: new Date(now - 10 * 60 * 1000).toISOString()
  }, options.summaryOptions || {}));
  return JSON.stringify(summary, null, 2) + '\n';
}
function makePreviousW10Report(head, dirty) {
  const now = Date.now();
  const day = new Date(now - 3 * 3600 * 1000).toISOString().slice(0, 10);
  const state = F.buildW09State(WC, {
    targetSha: head, day: day,
    startMs: Date.parse(day + 'T00:00:00.000Z'),
    version: F.versionFor(WC, head, dirty),
    targetAt: new Date(now - 2 * 3600 * 1000).toISOString()
  });
  const local = F.makeLocalSummary(WC, {
    targetSha: head, dirty: dirty, cleanCommit: !dirty,
    startedAt: new Date(now - 100 * 60 * 1000).toISOString(),
    finishedAt: new Date(now - 95 * 60 * 1000).toISOString()
  });
  const res = WC.w10EvaluateFromRawInputs({
    mode: 'merge', policy: WC.w10DefaultPolicy(), targetSha: head,
    evaluatedAt: new Date(now - 90 * 60 * 1000).toISOString(),
    localSummary: local, w09Input: state.report, w09Day: null,
    waivers: null, previousReport: null
  });
  assert.equal(res.ok, true, JSON.stringify(res.errors || res));
  return res.report;
}
function timedPlan(tasks, extra = {}) {
  const raw = Object.assign({
    format: 'u-aetheria-w11-pipeline-plan', formatVersion: '1.0',
    pipelineId: 'w11-test-engine', rulesVersion: 'w11-rules/1',
    maxConcurrency: 1, tasks: tasks
  }, extra);
  const checked = W11.w11ValidatePlan(raw);
  assert.equal(checked.ok, true, JSON.stringify(checked.errors || checked));
  return checked.plan;
}
function taskDef(id, type, dependsOn, extra = {}) {
  let config = {};
  if (type === 'project-local-checks') config = { source: 'import' };
  if (type === 'w09-patrol') config = { runs: 4, intervalMs: 100, retests: 0, roundTimeoutMs: 30000 };
  if (type === 'w10-gate') config = { mode: 'merge' };
  return Object.assign({ id, type, dependsOn, timeoutMs: 5000, retries: 0, config }, extra);
}
async function engineRun(args) {
  const dir = newOut(args.name);
  fs.mkdirSync(dir, { mode: 0o700 });
  const head = actualHead();
  const dirty = actualDirty();
  const result = await runPipeline(Object.assign({
    outDirReal: dir, inputs: [], git: { head: head, dirty: dirty },
    configFingerprint: crypto.createHash('sha256').update('w11-engine-config-' + args.name).digest('hex'),
    secrets: [ROOT, EVIDENCE]
  }, args.options));
  cleanupDir(dir);
  return result;
}
function fakeLocalSummary(head, dirty) {
  return JSON.stringify(F.makeLocalSummary(WC, {
    targetSha: head, dirty: dirty, cleanCommit: !dirty,
    startedAt: '2026-12-20T01:00:00.000Z', finishedAt: '2026-12-20T01:10:00.000Z'
  }), null, 2) + '\n';
}
function fakeW09Report(head, dirty) {
  const built = F.buildW09State(WC, {
    targetSha: head, version: F.versionFor(WC, head, dirty), day: '2026-12-20',
    startMs: Date.parse('2026-12-20T00:00:00.000Z'), targetAt: '2026-12-20T06:00:00.000Z'
  });
  return JSON.stringify(built.report, null, 2) + '\n';
}

test('W11 CLI 只读计划预览、verify/compare 回读与参数/路径安全拒绝', () => {
  // plan 只读预览：不执行、不写证据、不上锁
  const beforeLock = fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-'));
  const planRes = runCli(['plan', '--config', 'data/w11-pipeline-example.json', '--format', 'json']);
  assert.equal(planRes.status, 0, planRes.stderr);
  const preview = JSON.parse(planRes.stdout);
  assert.equal(preview.format, 'u-aetheria-w11-plan-preview');
  assert.equal(preview.readOnly, true);
  assert.equal(preview.executed, false);
  assert.equal(preview.writes, false);
  assert.deepEqual(preview.topologicalOrder, ['local-checks', 'patrol', 'gate', 'archive', 'checklist']);
  assert.equal(preview.tasks.length, 5);
  assert.equal(preview.tasks.find((t) => t.id === 'gate').config.mode, 'merge');
  const textPreview = runCli(['plan', '--config', 'data/w11-pipeline-example.json', '--format', 'text']);
  assert.equal(textPreview.status, 0);
  assert.match(textPreview.stdout, /W11 计划预览（只读/);
  assert.match(textPreview.stdout, /local-checks/);
  const aliasPreview = runCli(['run', '--plan', 'data/w11-pipeline-example.json', '--plan-only']);
  assert.equal(aliasPreview.status, 0, aliasPreview.stderr);
  assert.equal(JSON.parse(aliasPreview.stdout).executed, false);
  assert.equal(runCli(['plan', '--config', 'data/w11-pipeline-example.json', '--output-parent', ROOT]).status, 1);
  assert.deepEqual(fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-')), beforeLock);

  // 非法计划/未知参数/重复参数/短 SHA/不安全输出与外部父目录
  const badCycle = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'w11-pipeline-example.json'), 'utf8'));
  badCycle.tasks[0].dependsOn = ['checklist'];
  const badCyclePath = writeInput('bad-cycle.json', badCycle);
  const badRes = runCli(['plan', '--config', badCyclePath]);
  assert.equal(badRes.status, 1);
  assert.equal(badRes.stdout, '');
  assert.match(badRes.stderr, /循环|W11 计划/);
  assert.equal(badRes.stderr.includes(badCyclePath), false);
  for (const args of [
    ['plan', '--config', 'data/w11-pipeline-example.json', '--unknown', 'x'],
    ['plan', '--config', 'data/w11-pipeline-example.json', '--config', 'data/w11-pipeline-example.json'],
    ['plan', '--config', 'data/w11-pipeline-example.json', '--mode', 'bad-mode'],
    ['plan', '--config', 'data/w11-pipeline-example.json', '--target-sha', 'abc123'],
    ['run', '--config', 'data/w11-pipeline-example.json', '--out-dir', 'evidence/w05-long-overwrite'],
    ['run', '--config', 'data/w11-pipeline-example.json', '--out-dir', 'evidence/w11-independent-should-not'],
    ['run', '--config', 'data/w11-pipeline-example.json', '--out-dir', 'evidence/w11-cli-existing-' + STAMP],
    ['run', '--config', 'data/w11-pipeline-example.json', '--out-dir', '../outside-dir'],
    ['run', '--config', 'data/w11-pipeline-example.json', '--out-dir', 'evidence/w11-smoke-real-1'],
    ['run', '--config', 'data/w11-pipeline-example.json', '--local-summary', '/etc/hosts', '--out-dir', 'evidence/w11-cli-unsafe-' + STAMP],
    ['plan', '--config', 'data/w11-pipeline-example.json', '--artifact-parent', ROOT],
    ['plan', '--config', 'data/w11-pipeline-example.json', '--artifact-parent', '/tmp/../etc'],
    ['plan', '--config', 'data/w11-pipeline-example.json', '--w09-baseline-sha', actualHead()]
  ]) {
    const res = runCli(args);
    assert.equal(res.status, 1, 'expected failure for ' + JSON.stringify(args) + ' got ' + res.status + ' / ' + res.stderr);
    assert.equal(res.stdout, '', 'failure stdout must be empty');
    assert.match(res.stderr, /W11 流水线错误/);
    assert.equal(res.stderr.includes('w05-long-overwrite'), false);
    assert.equal(res.stderr.includes('outside-dir'), false);
    assert.equal(res.stderr.includes('/etc/hosts'), false);
  }
  // 合成演示回执文件用于 verify / compare CLI 与回读拒绝
  const bundle = W11.w11BuildSyntheticBundle();
  const curJson = W11.w11SerializeReceiptJson(bundle.current);
  const prevJson = W11.w11SerializeReceiptJson(bundle.previous);
  const curPath = writeInput('demo-current.json', curJson);
  const prevPath = writeInput('demo-previous.json', prevJson);
  const tamperedPath = writeInput('demo-tampered.json', curJson.replace('合成演示回执', '合成演示回执Tampered'));
  const verifyOk = runCli(['verify', '--receipt', curPath, '--format', 'json']);
  assert.equal(verifyOk.status, 0, verifyOk.stderr);
  assert.equal(JSON.parse(verifyOk.stdout).ok, true);
  assert.equal(JSON.parse(verifyOk.stdout).syntheticDemo, true);
  const verifyMd = runCli(['verify', '--receipt', curPath, '--format', 'markdown']);
  assert.equal(verifyMd.status, 0);
  assert.match(verifyMd.stdout, /W11 自动化工程验证流水线执行回执/);
  const verifyBad = runCli(['verify', '--receipt', tamperedPath]);
  assert.equal(verifyBad.status, 1);
  assert.equal(verifyBad.stdout, '');
  assert.match(verifyBad.stderr, /回执|指纹|校验/);
  const compareRes = runCli(['compare', '--previous', prevPath, '--current', curPath, '--format', 'json']);
  assert.equal(compareRes.status, 0, compareRes.stderr);
  const comp = JSON.parse(compareRes.stdout);
  assert.equal(comp.comparable, true);
  assert.equal(comp.summary.recovered, 0);
  assert.equal(comp.summary.improved, 0);
  assert.equal(comp.summary.incomparable, 1);
  assert.equal(comp.summary.degraded, 1);
  assert.equal(comp.tasks.find((t) => t.taskId === 'local-checks').outcome, 'incomparable');
  assert.equal(comp.findings.recoveredFindings.length, 0);
  const compareMd = runCli(['compare', '--previous', prevPath, '--current', curPath, '--format', 'markdown']);
  assert.equal(compareMd.status, 0);
  assert.match(compareMd.stdout, /W11 流水线历史对比/);
});

test('W11 CLI 受控四组样例仅作测试夹具：真实 W09/W10 闭环、precheck 不得可交付且不冒充真实四组证据', () => {
  const head = actualHead();
  const dirty = actualDirty();
  const localPath = writeInput('controlled-full4-local.json', localSummaryText({ targetSha: head, summaryOptions: { dirty: dirty, cleanCommit: !dirty } }));
  const prevReport = makePreviousW10Report(head, dirty);
  const prevPath = writeInput('controlled-previous-w10.json', WC.w10SerializeGateReportJson(prevReport));
  const waiversPath = writeInput('controlled-waivers-empty.json', JSON.stringify(F.makeWaivers(WC, []), null, 2) + '\n');
  const out = newOut('controlled-full4-flow');
  const res = runCli([
    'run', '--config', 'data/w11-pipeline-example.json',
    '--local-summary', localPath, '--policy', 'data/w10-policy-example.json',
    '--waivers', waiversPath, '--previous', prevPath, '--mode', 'precheck',
    '--out-dir', relOut(out), '--progress', 'jsonl'
  ], 60000);
  const lines = parseLines(res.stdout);
  const events = lines.filter((l) => l && l.type && l.type !== 'w11-final' && l.format !== 'u-aetheria-w11-final');
  const finalLine = lines.find((l) => l && l.format === 'u-aetheria-w11-final');
  assert.ok(finalLine, 'final summary line required: ' + res.stdout.slice(-300));
  assert.equal(res.signal, null);
  assert.equal(finalLine.decision, res.status === 0 ? 'pass' : (res.status === 10 ? 'warn' : (res.status === 20 ? 'blocked' : (res.status === 30 ? 'insufficient' : 'error'))));
  assert.equal(finalLine.exitCode, res.status);
  assert.equal(events[0].type, 'run-started');
  assert.equal(events[events.length - 1].type, 'run-finished');
  for (let i = 0; i < events.length; i += 1) assert.equal(events[i].seq, i + 1);
  assert.equal(events.some((e) => e.type === 'task-started' && e.taskId === 'patrol'), true);
  assert.equal(events.some((e) => e.type === 'task-finished' && e.taskId === 'gate'), true);

  const receiptPath = path.join(out, 'w11-receipt.redacted.json');
  const receiptText = fs.readFileSync(receiptPath, 'utf8');
  const parsed = W11.w11ParseReceiptText(receiptText);
  assert.equal(parsed.ok, true, JSON.stringify(parsed.errors || parsed));
  const receipt = parsed.receipt;
  assert.equal(receipt.syntheticDemo, false);
  assert.equal(receipt.localAdviceOnly, true);
  assert.equal(receipt.mergeAuthority, 'not-granted');
  assert.equal(receipt.receiptFingerprint, finalLine.receiptFingerprint);
  assert.equal(receipt.exitCode, res.status);
  assert.equal(receipt.git.head, head);
  assert.equal(receipt.git.dirty, dirty);
  assert.match(receipt.git.digest, /^[0-9a-f]{64}$/);
  const localTask = receipt.tasks.find((t) => t.type === 'project-local-checks');
  const patrolTask = receipt.tasks.find((t) => t.type === 'w09-patrol');
  const gateTask = receipt.tasks.find((t) => t.type === 'w10-gate');
  const archiveTask = receipt.tasks.find((t) => t.type === 'redacted-archive');
  const checklistTask = receipt.tasks.find((t) => t.type === 'delivery-checklist');
  // 受控四组样例仅通过显式导入声明，不冒充真实执行，也不写入 w11-real* 证据
  assert.equal(localTask.source, 'imported');
  assert.equal(localTask.attempts[0].kind, 'import');
  assert.equal(localTask.outputs.imported, true);
  assert.equal(localTask.outputs.externalOriginalRetained, false);
  assert.equal(localTask.status, dirty ? 'warning' : 'passed');
  assert.equal(patrolTask.source, 'executed');
  assert.equal(patrolTask.attempts[0].kind, 'process');
  assert.equal(['passed', 'warning', 'check-failed', 'insufficient'].includes(patrolTask.status), true);
  assert.equal(receipt.evidence.w09Report.synthetic, false);
  assert.equal(receipt.evidence.w09Report.baseline.status, 'fixed');
  assert.ok(receipt.evidence.w10Report, 'gate task: ' + JSON.stringify(gateTask));
  assert.equal(receipt.evidence.w10Report.targetCommit, head);
  assert.equal(receipt.evidence.w10Report.mode, 'precheck');
  assert.equal(receipt.evidence.w10Report.policy.policyId, WC.w10DefaultPolicy().policyId);
  assert.equal(gateTask.source, 'executed');
  assert.equal(gateTask.attempts[0].kind, 'process');
  assert.equal(gateTask.outputs.gateExitCode, receipt.evidence.w10Report.exitCode);
  assert.equal(gateTask.outputs.evaluationClockOverride, false);
  assert.equal(receipt.evidence.localSummary.suites.length, 4);
  assert.equal(archiveTask.status, 'passed');
  assert.equal(receipt.archive.present, true);
  assert.ok(fs.existsSync(path.join(out, receipt.archive.ref)));
  assert.equal(checklistTask.status, 'passed');
  // precheck 预检即使其它条件通过也不得可交付；清单必须显式标出 merge 模式必选失败
  assert.notEqual(receipt.decision, 'pass');
  assert.equal(receipt.checklist.status, 'not-ready');
  assert.equal(receipt.checklist.deliveryReady, false);
  assert.equal(receipt.summary.deliveryReady, false);
  assert.equal(receipt.checklist.items.find((i) => i.id === 'w10-merge-mode').status, 'missing');
  assert.equal(receipt.checklist.items.find((i) => i.id === 'evaluation-clock').status, 'passed');
  const cleanItem = receipt.checklist.items.find((i) => i.id === 'clean-checkout');
  assert.equal(cleanItem.status, dirty ? 'failed' : 'passed');
  if (dirty) {
    assert.equal(receipt.decision, 'blocked');
    assert.equal(receipt.exitCode, 20);
    assert.equal(res.status, 20);
    assert.equal(receipt.checklist.items.find((i) => i.id === 'four-local-suites').status, 'warning');
  } else {
    assert.equal(['insufficient', 'blocked', 'warn'].includes(receipt.decision), true);
    assert.notEqual(receipt.decision, 'pass');
  }
  assert.deepEqual(Array.from(receipt.inputs.map((i) => i.alias)).sort(), ['local-summary', 'policy', 'previous-report', 'waivers']);
  assert.ok(receipt.inputs.every((i) => i.valid === true && /^[0-9a-f]{64}$/.test(i.sha256)));
  const checklistJson = JSON.parse(fs.readFileSync(path.join(out, 'artifacts/checklist/w11-delivery-checklist.json'), 'utf8'));
  assert.equal(W11.w11ValidateChecklist(checklistJson).ok, true);
  assert.equal(checklistJson.runId, receipt.runId);
  assert.equal(checklistJson.pipelineId, receipt.pipelineId);
  const archiveJson = JSON.parse(fs.readFileSync(path.join(out, receipt.archive.ref), 'utf8'));
  assert.equal(W11.w11ValidateArchive(archiveJson).ok, true);
  assert.equal(archiveJson.runId, receipt.runId);
  assert.equal(archiveJson.pipelineId, receipt.pipelineId);
  assert.equal(archiveJson.git.digest, receipt.git.digest);
  assert.notEqual(archiveJson.summary.decision, 'pass');
  assertSchemaValid('w11-receipt-v1.schema.json', receipt, 'controlled precheck receipt');
  assertSchemaValid('w11-archive-v1.schema.json', archiveJson, 'controlled precheck archive');
  assertSchemaValid('w11-checklist-v1.schema.json', checklistJson, 'controlled precheck checklist');
  // 脱敏与权限
  const scanFiles = [];
  function collect(dir) {
    for (const name of fs.readdirSync(dir)) {
      const p = path.join(dir, name);
      const st = fs.lstatSync(p);
      if (st.isSymbolicLink()) throw new Error('symlink in run dir');
      if (st.isDirectory()) { assert.equal(st.mode & 0o077, 0); collect(p); }
      else { assert.equal(st.mode & 0o077, 0); scanFiles.push(p); }
    }
  }
  collect(out);
  for (const f of scanFiles) {
    const text = fs.readFileSync(f, 'utf8');
    for (const needle of ['/Volumes/', '/Users/', '/private/tmp', '/var/folders', ROOT, REPO]) assert.equal(text.includes(needle), false, 'path leak in ' + path.relative(out, f) + ': ' + needle);
    assert.equal(/https?:\/\//.test(text), false);
  }
  const verify = runCli(['verify', '--receipt', receiptPath]);
  assert.equal(verify.status, 0);
  assert.equal(JSON.parse(verify.stdout).receiptFingerprint, receipt.receiptFingerprint);
  const compare = runCli(['compare', '--previous', receiptPath, '--current', receiptPath]);
  assert.equal(compare.status, 0);
  const compareJson = JSON.parse(compare.stdout);
  assert.equal(compareJson.summary.recovered, 0);
  assertSchemaValid('w11-comparison-v1.schema.json', compareJson, 'controlled precheck comparison');
  assert.deepEqual(fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-')), []);
  // 受控夹具只用临时目录，不复制到 w11-real*（真实证据由真实 synthetic 运行生成）
  cleanupDir(out);
});

test('W11 CLI 真实执行 scripts/local_checks.py synthetic：真实证据（部分 suite，不冒充四组）、显式恢复仅复用原始结果并重跑门禁/归档/清单、--now 不可交付与失效拒绝', () => {
  const ext = getExternalParent();
  const parent = ext.parent;
  const beforeChildren = new Set(fs.readdirSync(parent).filter((n) => n.startsWith('u-aetheria-checks-')));
  const out = newOut('real-synthetic');
  const res = runCli([
    'run', '--config', 'data/w11-pipeline-example.json',
    '--artifact-parent', parent, '--out-dir', relOut(out), '--progress', 'none'
  ], 90000);
  assert.equal(res.signal, null);
  const finalLine = parseLines(res.stdout).find((l) => l && l.format === 'u-aetheria-w11-final');
  assert.ok(finalLine, 'status=' + res.status + ' stderr=' + res.stderr + ' stdoutTail=' + res.stdout.slice(-300));
  const receiptPath = path.join(out, 'w11-receipt.redacted.json');
  const receiptText = fs.readFileSync(receiptPath, 'utf8');
  const receipt = W11.w11ParseReceiptText(receiptText).receipt;
  assert.equal(receipt.syntheticDemo, false);
  assert.match(receipt.git.digest, /^[0-9a-f]{64}$/);
  const localTask = receipt.tasks.find((t) => t.type === 'project-local-checks');
  assert.equal(localTask.source, 'executed');
  assert.equal(localTask.attempts[0].kind, 'process');
  assert.equal(localTask.outputs.imported, false);
  assert.equal(localTask.outputs.externalOriginalRetained, true);
  assert.equal(localTask.outputs.scope, 'partial');
  assert.deepEqual(Array.from(localTask.outputs.missingSuites).sort(), ['art-preview', 'contracts', 'native-workshop']);
  assert.equal(Array.from(localTask.outputs.suites).join(','), 'synthetic');
  // 外部原件必须存在且摘要可回读；任务结论必须诚实对应实际 synthetic 组退出结果
  const children = fs.readdirSync(parent).filter((n) => n.startsWith('u-aetheria-checks-') && !beforeChildren.has(n));
  assert.equal(children.length, 1, 'expected exactly one new original external evidence directory');
  const originalDir = path.join(parent, children[0]);
  assert.equal(fs.lstatSync(originalDir).isDirectory(), true);
  const originalText = fs.readFileSync(path.join(originalDir, 'summary.json'), 'utf8');
  const originalSummary = JSON.parse(originalText);
  assert.deepEqual(originalSummary.suites, ['synthetic']);
  const syntheticExit = originalSummary.results.synthetic;
  if (syntheticExit === 0) {
    assert.equal(localTask.status, 'insufficient');
    assert.equal(localTask.outputs.failedSuites.length, 0);
  } else {
    assert.equal(localTask.status, 'check-failed');
    assert.ok(localTask.outputs.failedSuites.includes('synthetic'));
  }
  assert.equal(localTask.exitCode, syntheticExit);
  const summaryRef = localTask.evidenceRefs.find((r) => r.kind === 'local-summary');
  assert.ok(summaryRef);
  assert.equal(fs.readFileSync(path.join(out, summaryRef.ref), 'utf8'), originalText);
  assert.equal(sha256Text(originalText), summaryRef.sha256);
  const patrolTask = receipt.tasks.find((t) => t.type === 'w09-patrol');
  const gateTask = receipt.tasks.find((t) => t.type === 'w10-gate');
  const archiveTask = receipt.tasks.find((t) => t.type === 'redacted-archive');
  const checklistTask = receipt.tasks.find((t) => t.type === 'delivery-checklist');
  assert.equal(patrolTask.source, 'executed');
  assert.equal(gateTask.source, 'executed');
  assert.equal(gateTask.outputs.evaluationClockOverride, false);
  assert.equal(receipt.evidence.w10Report.inputs.localSummary.suites.synthetic.resultPresent, true);
  assert.equal(receipt.evidence.w10Report.inputs.localSummary.syntheticDemo, false);
  assert.notEqual(receipt.decision, 'pass');
  assert.equal(receipt.exitCode, res.status);
  assert.equal(receipt.checklist.deliveryReady, false);
  assert.equal(receipt.checklist.status, 'not-ready');
  assert.equal(archiveTask.status, 'passed');
  assert.equal(checklistTask.status, 'passed');
  const archiveA = JSON.parse(fs.readFileSync(path.join(out, receipt.archive.ref), 'utf8'));
  const checklistA = JSON.parse(fs.readFileSync(path.join(out, 'artifacts/checklist/w11-delivery-checklist.json'), 'utf8'));
  assert.equal(archiveA.runId, receipt.runId);
  assert.equal(checklistA.runId, receipt.runId);
  assertSchemaValid('w11-receipt-v1.schema.json', receipt, 'real synthetic receipt');
  assertSchemaValid('w11-archive-v1.schema.json', archiveA, 'real synthetic archive');
  assertSchemaValid('w11-checklist-v1.schema.json', checklistA, 'real synthetic checklist');
  if (receipt.git.dirty) {
    assert.equal(receipt.decision, 'blocked');
    assert.equal(receipt.exitCode, 20);
    assert.equal(receipt.checklist.items.find((i) => i.id === 'clean-checkout').status, 'failed');
  }
  // 脱敏：回执/日志/产物不得泄露外部父目录、仓库绝对路径或原始日志路径
  const fullTexts = [receiptText, fs.readFileSync(path.join(out, 'w11-receipt.redacted.md'), 'utf8')];
  for (const name of fs.readdirSync(path.join(out, 'logs'))) fullTexts.push(fs.readFileSync(path.join(out, 'logs', name), 'utf8'));
  for (const text of fullTexts) {
    assert.equal(text.includes(parent), false);
    assert.equal(text.includes(ROOT), false);
    assert.equal(text.includes('/Volumes/'), false);
    assert.equal(text.includes('/Users/'), false);
  }
  assert.deepEqual(fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-')), []);

  // 保留真实 synthetic 闭环证据（明确为部分 suite 真实执行，不冒充四组齐备）
  fs.copyFileSync(receiptPath, path.join(EVIDENCE, 'w11-real-receipt.redacted.json'));
  fs.copyFileSync(path.join(out, 'w11-receipt.redacted.md'), path.join(EVIDENCE, 'w11-real-receipt.redacted.md'));
  fs.copyFileSync(path.join(out, receipt.archive.ref), path.join(EVIDENCE, 'w11-real-archive.redacted.json'));
  fs.copyFileSync(path.join(out, 'artifacts/checklist/w11-delivery-checklist.json'), path.join(EVIDENCE, 'w11-real-checklist.json'));
  fs.copyFileSync(path.join(out, 'artifacts/checklist/w11-delivery-checklist.md'), path.join(EVIDENCE, 'w11-real-checklist.md'));
  fs.copyFileSync(path.join(out, 'events.jsonl'), path.join(EVIDENCE, 'w11-real-events.jsonl'));
  fs.copyFileSync(path.join(out, summaryRef.ref), path.join(EVIDENCE, 'w11-real-synthetic-summary.json'));
  fs.copyFileSync(receiptPath, path.join(EVIDENCE, 'w11-real-synthetic-receipt.redacted.json'));
  fs.copyFileSync(path.join(out, 'w11-receipt.redacted.md'), path.join(EVIDENCE, 'w11-real-synthetic-receipt.redacted.md'));

  // 恢复：仅复用仍有效的原始本地检查/巡检，W10 门禁/归档/清单必须按本次时钟重新运行并生成当前 runId 产物
  const oldDirHash = hashDirectoryTree(out);
  const oldReceiptHash = sha256Text(receiptText);
  const outB = newOut('real-synthetic-resume');
  const now2 = new Date().toISOString();
  assert.notEqual(now2, receipt.evidence.w10Report.evaluatedAt);
  const resumeRes = runCli([
    'resume', '--resume-from', relOut(out), '--out-dir', relOut(outB),
    '--config', 'data/w11-pipeline-example.json', '--artifact-parent', parent,
    '--now', now2, '--progress', 'jsonl'
  ], 60000);
  const resumeLines = parseLines(resumeRes.stdout);
  const resumeFinal = resumeLines.find((l) => l && l.format === 'u-aetheria-w11-final');
  assert.ok(resumeFinal, resumeRes.stderr + ' / ' + resumeRes.stdout.slice(-300));
  const resumeEvents = resumeLines.filter((l) => l && l.type && l.format !== 'u-aetheria-w11-final');
  assert.deepEqual(resumeEvents.filter((e) => e.type === 'task-restored').map((e) => e.taskId).sort(), ['local-checks', 'patrol']);
  assert.deepEqual(Array.from(new Set(resumeEvents.filter((e) => e.type === 'task-started').map((e) => e.taskId))).sort(), ['archive', 'checklist', 'gate']);
  const receiptBPath = path.join(outB, 'w11-receipt.redacted.json');
  const parsedB = W11.w11ParseReceiptText(fs.readFileSync(receiptBPath, 'utf8'));
  assert.equal(parsedB.ok, true, JSON.stringify(parsedB.errors || parsedB));
  const receiptB = parsedB.receipt;
  assert.notEqual(receiptB.runId, receipt.runId);
  assert.equal(receiptB.restoredFromRunId, receipt.runId);
  assert.equal(receiptB.git.digest, receipt.git.digest);
  const localB = receiptB.tasks.find((t) => t.id === 'local-checks');
  const patrolB = receiptB.tasks.find((t) => t.id === 'patrol');
  const gateB = receiptB.tasks.find((t) => t.id === 'gate');
  const archiveB = receiptB.tasks.find((t) => t.id === 'archive');
  const checklistB = receiptB.tasks.find((t) => t.id === 'checklist');
  assert.equal(localB.restored, true);
  assert.equal(localB.restoredFromRunId, receipt.runId);
  assert.equal(patrolB.restored, true);
  assert.equal(patrolB.restoredFromRunId, receipt.runId);
  for (const t of [gateB, archiveB, checklistB]) {
    assert.equal(t.restored, false, t.id + ' must rerun');
    assert.equal(t.restoredFromRunId, null);
    assert.equal(t.attempts.length >= 1, true);
    assert.notEqual(t.attempts[0].kind, 'restore');
  }
  assert.equal(gateB.source, 'executed');
  assert.equal(gateB.outputs.evaluationClockOverride, true);
  assert.equal(receiptB.evidence.w10Report.evaluatedAt, now2);
  assert.notEqual(receiptB.evidence.w10Report.evaluatedAt, receipt.evidence.w10Report.evaluatedAt);
  assert.equal(receiptB.checklist.runId, receiptB.runId);
  const archiveBJson = JSON.parse(fs.readFileSync(path.join(outB, receiptB.archive.ref), 'utf8'));
  const checklistBJson = JSON.parse(fs.readFileSync(path.join(outB, 'artifacts/checklist/w11-delivery-checklist.json'), 'utf8'));
  assert.equal(archiveBJson.runId, receiptB.runId);
  assert.equal(archiveBJson.pipelineId, receiptB.pipelineId);
  assert.equal(checklistBJson.runId, receiptB.runId);
  assert.equal(checklistBJson.pipelineId, receiptB.pipelineId);
  assert.notEqual(archiveBJson.runId, receipt.runId);
  assert.equal(archiveBJson.git.digest, receiptB.git.digest);
  assert.notEqual(archiveBJson.summary.decision, 'pass');
  assertSchemaValid('w11-receipt-v1.schema.json', receiptB, 'real synthetic resume receipt');
  assertSchemaValid('w11-archive-v1.schema.json', archiveBJson, 'real synthetic resume archive');
  assertSchemaValid('w11-checklist-v1.schema.json', checklistBJson, 'real synthetic resume checklist');
  // --now 人工时钟覆盖：清单必须有 failed 的 evaluation-clock 必选条目，不得可交付/宣称通过
  assert.equal(receiptB.checklist.items.find((i) => i.id === 'evaluation-clock').status, 'failed');
  assert.equal(receiptB.checklist.status, 'not-ready');
  assert.equal(receiptB.checklist.deliveryReady, false);
  assert.notEqual(receiptB.decision, 'pass');
  assert.equal(receiptB.exitCode, resumeRes.status);
  // 旧目录字节/哈希完全不变（恢复绝不改写旧运行目录）
  assert.equal(hashDirectoryTree(out), oldDirHash);
  assert.equal(sha256Text(fs.readFileSync(receiptPath, 'utf8')), oldReceiptHash);
  const realCompare = runCli(['compare', '--previous', receiptPath, '--current', receiptBPath, '--format', 'json']);
  assert.equal(realCompare.status, 0, realCompare.stderr);
  const realCompareJson = JSON.parse(realCompare.stdout);
  assert.equal(realCompareJson.comparable, true);
  assertSchemaValid('w11-comparison-v1.schema.json', realCompareJson, 'real synthetic comparison');
  // 失效时效：以远超 maxAge 的人工时钟评估恢复必须明确拒绝复用，不创建新目录
  const rejectedOut = newOut('real-synthetic-resume-expired');
  const futureNow = new Date(Date.now() + 72 * 3600 * 1000).toISOString();
  const expiredRes = runCli([
    'resume', '--resume-from', relOut(out), '--out-dir', relOut(rejectedOut),
    '--config', 'data/w11-pipeline-example.json', '--artifact-parent', parent,
    '--now', futureNow, '--progress', 'none'
  ], 30000);
  assert.equal(expiredRes.status, 1, expiredRes.stderr);
  assert.equal(expiredRes.stdout, '');
  assert.match(expiredRes.stderr, /过期|时效|拒绝/);
  assert.equal(fs.existsSync(rejectedOut), false);
  cleanupDir(out);
  cleanupDir(outB);
  if (ext.cleanup) cleanupOwnPath(parent, fs.realpathSync('/tmp'), 'w11-cli-parent-');
});
test('W11 引擎 DAG/并发/依赖跳过：有限并发重叠、串行不重叠、上游执行错误时下游 skipped', async () => {
  const head = actualHead();
  const dirty = actualDirty();
  const localText = fakeLocalSummary(head, dirty);
  const w09Text = fakeW09Report(head, dirty);
  let overlap = false;
  let runningCount = 0;
  let maxRunning = 0;
  function makeHandlers(delayMs, dirtyOverride = dirty) {
    runningCount = 0; maxRunning = 0; overlap = false;
    const simLocalText = fakeLocalSummary(head, dirtyOverride);
    const simW09Text = fakeW09Report(head, dirtyOverride);
    const local = async (ctx) => {
      runningCount += 1; maxRunning = Math.max(maxRunning, runningCount);
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      const ref = ctx.writeArtifact({ alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', text: simLocalText });
      runningCount -= 1;
      return { status: 'passed', exitCode: 0, transient: false, source: 'executed', attemptKind: 'process', outputs: { suites: ['contracts', 'synthetic', 'art-preview', 'native-workshop'] }, evidenceRefs: [ref], logText: 'local ok' };
    };
    const w09 = async (ctx) => {
      runningCount += 1; maxRunning = Math.max(maxRunning, runningCount);
      if (runningCount > 1) overlap = true;
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      const ref = ctx.writeArtifact({ alias: 'w09-report', kind: 'w09-report', ref: 'artifacts/patrol/w09-report.json', text: simW09Text });
      runningCount -= 1;
      return { status: 'passed', exitCode: 0, transient: false, source: 'executed', attemptKind: 'process', outputs: { baselineStatus: 'fixed' }, evidenceRefs: [ref], logText: 'patrol ok' };
    };
    return { 'project-local-checks': local, 'w09-patrol': w09 };
  }
  const parallelPlan = timedPlan([
    taskDef('local-checks', 'project-local-checks', []),
    taskDef('patrol', 'w09-patrol', [])
  ], { maxConcurrency: 2 });
  const par = await engineRun({ name: 'engine-par', options: { plan: parallelPlan, handlers: makeHandlers(140) } });
  assert.equal(par.receipt.pipelineStatus, 'completed');
  assert.equal(overlap, true, 'independent nodes should overlap with maxConcurrency=2');
  assert.equal(maxRunning, 2);
  assert.equal(par.receipt.decision, dirty ? 'blocked' : 'insufficient');
  const parEvents = par.receipt.events;
  const started = parEvents.filter((e) => e.type === 'task-started' && e.taskId).map((e) => e.taskId);
  const finished = parEvents.filter((e) => e.type === 'task-finished').map((e) => e.taskId);
  assert.ok(started.length >= 2 && finished.length >= 2);
  assert.equal(parEvents.some((e) => e.type === 'task-queued'), true);

  const serialPlan = timedPlan([
    taskDef('local-checks', 'project-local-checks', []),
    taskDef('patrol', 'w09-patrol', [])
  ], { maxConcurrency: 1 });
  const ser = await engineRun({ name: 'engine-ser', options: { plan: serialPlan, handlers: makeHandlers(80) } });
  assert.equal(ser.receipt.pipelineStatus, 'completed');
  assert.equal(overlap, false, 'maxConcurrency=1 must be serial');
  assert.equal(maxRunning, 1);

  // 受控 Git 快照参数分别验证干净树与脏树路径（不改真实 Git）：部分计划在干净树为 insufficient，在脏树强制 blocked
  const cleanSim = await engineRun({ name: 'engine-sim-clean', options: { plan: parallelPlan, handlers: makeHandlers(10, false), git: { head: head, dirty: false, digest: 'a'.repeat(64) } } });
  assert.equal(cleanSim.receipt.git.dirty, false);
  assert.equal(cleanSim.receipt.pipelineStatus, 'completed');
  assert.equal(cleanSim.receipt.decision, 'insufficient');
  assert.equal(W11.w11ValidateReceipt(cleanSim.receipt).ok, true);
  const dirtySim = await engineRun({ name: 'engine-sim-dirty', options: { plan: parallelPlan, handlers: makeHandlers(10, true), git: { head: head, dirty: true, digest: 'b'.repeat(64) } } });
  assert.equal(dirtySim.receipt.git.dirty, true);
  assert.equal(dirtySim.receipt.pipelineStatus, 'completed');
  assert.equal(dirtySim.receipt.decision, 'blocked');
  assert.equal(W11.w11ValidateReceipt(dirtySim.receipt).ok, true);
  assert.equal(dirtySim.receipt.checklist, null);

  // 依赖执行错误 → 下游 skipped 且不执行其处理器
  let downstreamCalled = false;
  const failPlan = timedPlan([
    taskDef('local-checks', 'project-local-checks', []),
    taskDef('patrol', 'w09-patrol', ['local-checks'])
  ]);
  const fail = await engineRun({ name: 'engine-dep-fail', options: {
    plan: failPlan,
    handlers: {
      'project-local-checks': () => ({ status: 'error', exitCode: null, transient: false, diagnosis: '非临时执行失败', reasonCodes: ['fake-error'], logText: 'fail' }),
      'w09-patrol': () => { downstreamCalled = true; return { status: 'passed', exitCode: 0, transient: false }; }
    }
  } });
  assert.equal(downstreamCalled, false);
  assert.equal(fail.pipelineStatus, 'failed');
  assert.equal(fail.decision, 'error');
  assert.equal(fail.exitCode, 1);
  assert.equal(fail.receipt.decision, 'error');
  const skipped = fail.receipt.tasks.find((t) => t.id === 'patrol');
  assert.equal(skipped.status, 'skipped');
  assert.equal(skipped.attempts.length, 0);
  assert.match(skipped.skipReason, /^dependency-local-checks-error/);
  assert.equal(fail.receipt.summary.skipped, 1);
  assert.equal(fail.receipt.summary.error, 1);
});

test('W11 引擎超时/临时错误限次重试/首次失败保留/非临时不重试/信号取消', async () => {
  const head = actualHead();
  const dirty = actualDirty();
  const localText = fakeLocalSummary(head, dirty);
  // 超时（临时错误）重试一次后成功：首次失败保留在尝试历史与事件中
  const retryPlan = timedPlan([taskDef('local-checks', 'project-local-checks', [], { timeoutMs: 120, retries: 1 })]);
  let seenAttempts = [];
  const retry = await engineRun({ name: 'engine-retry', options: {
    plan: retryPlan,
    handlers: {
      'project-local-checks': async (ctx) => {
        seenAttempts.push(ctx.attempt);
        if (ctx.attempt === 1) {
          await new Promise((resolve) => {
            if (ctx.signal.aborted) { resolve(); return; }
            ctx.signal.addEventListener('abort', () => resolve(), { once: true });
            const t = setTimeout(resolve, 3000); if (typeof t.unref === 'function') t.unref();
          });
          return { status: 'canceled', exitCode: null, transient: true, diagnosis: '被超时取消', reasonCodes: ['aborted'], logText: 'first attempt aborted' };
        }
        const ref = ctx.writeArtifact({ alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', text: localText });
        return { status: 'passed', exitCode: 0, transient: false, source: 'executed', attemptKind: 'process', outputs: { suites: ['contracts', 'synthetic', 'art-preview', 'native-workshop'] }, evidenceRefs: [ref], logText: 'second attempt ok' };
      }
    }
  } });
  assert.deepEqual(seenAttempts, [1, 2]);
  assert.equal(retry.receipt.pipelineStatus, 'completed');
  assert.equal(retry.receipt.decision, dirty ? 'blocked' : 'insufficient');
  const rTask = retry.receipt.tasks[0];
  assert.equal(rTask.status, 'passed');
  assert.equal(rTask.attempts.length, 2);
  assert.equal(rTask.retryCount, 1);
  assert.equal(rTask.attempts[0].status, 'timed-out');
  assert.equal(rTask.attempts[0].transient, true);
  assert.equal(rTask.attempts[1].status, 'passed');
  assert.match(rTask.attempts[0].logExcerpt, /first attempt aborted/);
  assert.equal(retry.receipt.events.some((e) => e.type === 'task-attempt-failed'), true);
  assert.equal(retry.receipt.events.some((e) => e.type === 'task-retry'), true);
  assert.equal(retry.receipt.summary.retries, 1);
  assert.equal(W11.w11ValidateReceipt(retry.receipt).ok, true);

  // 非临时错误不重试（即使 retries=2）
  const noRetryPlan = timedPlan([taskDef('local-checks', 'project-local-checks', [], { retries: 2 })]);
  let attemptsNoRetry = 0;
  const noRetry = await engineRun({ name: 'engine-noretry', options: {
    plan: noRetryPlan,
    handlers: { 'project-local-checks': () => { attemptsNoRetry += 1; return { status: 'error', exitCode: 1, transient: false, diagnosis: '检查执行失败不可重试', reasonCodes: ['fake-fail'], logText: 'fail' }; } }
  } });
  assert.equal(attemptsNoRetry, 1);
  assert.equal(noRetry.pipelineStatus, 'failed');
  assert.equal(noRetry.decision, 'error');
  assert.equal(noRetry.exitCode, 1);
  assert.equal(noRetry.receipt.tasks[0].attempts.length, 1);
  assert.equal(noRetry.receipt.tasks[0].retryCount, 0);
  assert.equal(noRetry.receipt.events.some((e) => e.type === 'task-retry'), false);

  // 信号取消：取消活动任务并跳过依赖任务，事件/回执终态可回读
  const cancelPlan = timedPlan([
    taskDef('local-checks', 'project-local-checks', []),
    taskDef('patrol', 'w09-patrol', ['local-checks'])
  ]);
  const dir = newOut('engine-cancel');
  fs.mkdirSync(dir, { mode: 0o700 });
  const control = {
    aborted: false, signal: null, listeners: new Set(),
    abort(sig) { if (this.aborted) return; this.aborted = true; this.signal = sig; for (const fn of Array.from(this.listeners)) fn(sig); }
  };
  const cancelRun = await runPipeline({
    plan: cancelPlan, outDirReal: dir, inputs: [], git: { head: head, dirty: dirty },
    configFingerprint: sha256Text('w11-engine-cancel-config'),
    control: control,
    progress: (ev) => { if (ev.type === 'task-started' && ev.taskId === 'local-checks') control.abort('SIGINT'); },
    handlers: {
      'project-local-checks': async (ctx) => {
        await new Promise((resolve) => {
          if (ctx.signal.aborted) { resolve(); return; }
          ctx.signal.addEventListener('abort', () => resolve(), { once: true });
          const t = setTimeout(resolve, 3000); if (typeof t.unref === 'function') t.unref();
        });
        return { status: 'canceled', exitCode: null, transient: false, diagnosis: '信号取消', reasonCodes: ['task-canceled'], logText: 'canceled' };
      },
      'w09-patrol': () => ({ status: 'passed', exitCode: 0, transient: false })
    },
    secrets: [ROOT, EVIDENCE]
  });
  assert.equal(cancelRun.pipelineStatus, 'canceled');
  assert.equal(cancelRun.decision, 'canceled');
  assert.equal(cancelRun.exitCode, 130);
  assert.equal(cancelRun.receipt.decision, 'canceled');
  assert.equal(cancelRun.receipt.tasks.find((t) => t.id === 'local-checks').status, 'canceled');
  assert.equal(cancelRun.receipt.tasks.find((t) => t.id === 'patrol').status, 'skipped');
  assert.match(cancelRun.receipt.tasks.find((t) => t.id === 'patrol').skipReason, /run-canceled/);
  assert.equal(cancelRun.receipt.events.some((e) => e.type === 'run-canceled'), true);
  assert.equal(cancelRun.receipt.events[cancelRun.receipt.events.length - 1].type, 'run-finished');
  assert.equal(W11.w11ValidateReceipt(cancelRun.receipt).ok, true);
  cleanupDir(dir);
});

test('W11 CLI 任务锁并发重入拒绝与 SIGINT 取消：终止子进程树、清理锁与临时目录、保留取消回执', async () => {
  const localPath = writeInput('cancel-local.json', localSummaryText());
  const outA = newOut('cancel-a');
  const outB = newOut('cancel-b');
  const beforeEvidence = new Set(fs.readdirSync(EVIDENCE));
  const child = spawn(process.execPath, [
    CLI, 'run', '--config', 'data/w11-pipeline-example.json',
    '--local-summary', localPath, '--out-dir', relOut(outA), '--progress', 'jsonl'
  ], { cwd: ROOT, stdio: ['ignore', 'pipe', 'pipe'] });
  let stdout = ''; let stderr = '';
  child.stdout.on('data', (d) => { stdout += d.toString('utf8'); });
  child.stderr.on('data', (d) => { stderr += d.toString('utf8'); });
  const started = await new Promise((resolve, reject) => {
    const deadline = setTimeout(() => reject(new Error('timeout waiting for patrol task-started; stdout=' + stdout.slice(-300))), 20000);
    const check = () => {
      const events = parseLines(stdout).filter((l) => l && l.type);
      if (events.some((e) => e.type === 'task-started' && e.taskId === 'patrol')) { clearTimeout(deadline); resolve(true); return; }
      setTimeout(check, 50);
    };
    check();
  });
  assert.equal(started, true);
  // 同流水线并发重入必须立即拒绝（退出码 75），不写第二个输出目录
  const second = runCli([
    'run', '--config', 'data/w11-pipeline-example.json',
    '--local-summary', localPath, '--out-dir', relOut(outB), '--progress', 'none'
  ], 15000);
  assert.equal(second.status, 75, second.stderr);
  assert.equal(second.stdout, '');
  assert.match(second.stderr, /并发重入|锁/);
  assert.equal(fs.existsSync(outB), false);
  // 发送 SIGINT：W11 取消活动 W09 子进程树并清理锁/临时目录，保留脱敏取消回执
  child.kill('SIGINT');
  const exitCode = await new Promise((resolve) => child.once('close', (code, signal) => resolve(code === null ? signal : code)));
  assert.equal(exitCode, 130, stderr);
  const receiptPath = path.join(outA, 'w11-receipt.redacted.json');
  assert.equal(fs.existsSync(receiptPath), true);
  const receipt = W11.w11ParseReceiptText(fs.readFileSync(receiptPath, 'utf8')).receipt;
  assertSchemaValid('w11-receipt-v1.schema.json', receipt, 'canceled receipt');
  assert.equal(receipt.pipelineStatus, 'canceled');
  assert.equal(receipt.decision, 'canceled');
  assert.equal(receipt.exitCode, 130);
  assert.equal(receipt.tasks.find((t) => t.id === 'local-checks').status, 'passed');
  assert.equal(['canceled', 'skipped'].includes(receipt.tasks.find((t) => t.id === 'patrol').status), true);
  assert.equal(receipt.events.some((e) => e.type === 'run-canceled'), true);
  assert.deepEqual(fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-')), []);
  assert.equal(fs.existsSync(path.join(outA, '.tmp')), false);
  const afterEvidence = fs.readdirSync(EVIDENCE);
  const newW09Locks = afterEvidence.filter((n) => n.startsWith('.w09-patrol-lock-') && !beforeEvidence.has(n));
  const newW11Temps = afterEvidence.filter((n) => n.startsWith('w11-tmp-w09-') && !beforeEvidence.has(n));
  const newW09Temps = afterEvidence.filter((n) => n.startsWith('.w09-tmp-') && !beforeEvidence.has(n));
  assert.deepEqual(newW09Locks, []);
  assert.deepEqual(newW11Temps, []);
  assert.deepEqual(newW09Temps, []);
  assert.equal(fs.existsSync(outB), false);
  cleanupDir(outA);
});

test('W11 CLI 显式恢复：仅复用有效原始检查/巡检、W10/归档/清单重跑、runId 一致、旧目录不变、中间符号链接与篡改/失效拒绝', () => {
  const head = actualHead();
  const dirty = actualDirty();
  const localPath = writeInput('resume-local.json', localSummaryText({ targetSha: head, summaryOptions: { dirty: dirty, cleanCommit: !dirty } }));
  const planRaw = {
    format: 'u-aetheria-w11-pipeline-plan', formatVersion: '1.0',
    pipelineId: 'w11-cli-resume-pipeline', rulesVersion: 'w11-rules/1', maxConcurrency: 1,
    tasks: [
      { id: 'local-checks', type: 'project-local-checks', dependsOn: [], timeoutMs: 30000, retries: 0, config: { source: 'import' } },
      { id: 'archive', type: 'redacted-archive', dependsOn: ['local-checks'], timeoutMs: 30000, retries: 0, config: {} },
      { id: 'checklist', type: 'delivery-checklist', dependsOn: ['archive'], timeoutMs: 30000, retries: 0, config: {} }
    ]
  };
  const planPath = writeInput('resume-plan.json', planRaw);
  const outA = newOut('resume-a');
  const runA = runCli(['run', '--config', planPath, '--local-summary', localPath, '--out-dir', relOut(outA), '--progress', 'none']);
  assert.equal(runA.status, dirty ? 20 : 30, runA.stderr);
  const receiptA = W11.w11ParseReceiptText(fs.readFileSync(path.join(outA, 'w11-receipt.redacted.json'), 'utf8')).receipt;
  assert.equal(receiptA.pipelineStatus, 'completed');
  assert.equal(receiptA.tasks.every((t) => ['passed', 'warning'].includes(t.status)), true);
  assert.notEqual(receiptA.decision, 'pass', '缺 w09/gate 等必要阶段的部分计划不得 pass');
  assert.equal(receiptA.checklist.status, 'not-ready');
  assert.equal(receiptA.checklist.deliveryReady, false);
  assert.equal(receiptA.checklist.items.find((i) => i.id === 'w10-gate').status, 'missing');
  assert.equal(receiptA.checklist.items.find((i) => i.id === 'w10-merge-mode').status, 'missing');
  const oldDirHash = hashDirectoryTree(outA);
  const oldReceiptHash = sha256Text(fs.readFileSync(path.join(outA, 'w11-receipt.redacted.json'), 'utf8'));
  const outB = newOut('resume-b');
  const runB = runCli(['resume', '--resume-from', relOut(outA), '--out-dir', relOut(outB), '--config', planPath, '--local-summary', localPath, '--progress', 'jsonl']);
  assert.equal(runB.status, runA.status, runB.stderr);
  const eventsB = parseLines(runB.stdout).filter((l) => l && l.type && l.format !== 'u-aetheria-w11-final');
  assert.deepEqual(eventsB.filter((e) => e.type === 'task-restored').map((e) => e.taskId), ['local-checks']);
  assert.deepEqual(Array.from(new Set(eventsB.filter((e) => e.type === 'task-started').map((e) => e.taskId))).sort(), ['archive', 'checklist']);
  const receiptB = W11.w11ParseReceiptText(fs.readFileSync(path.join(outB, 'w11-receipt.redacted.json'), 'utf8')).receipt;
  assert.equal(receiptB.restoredFromRunId, receiptA.runId);
  assert.notEqual(receiptB.runId, receiptA.runId);
  assert.equal(receiptB.tasks.length, 3);
  const localB = receiptB.tasks.find((t) => t.id === 'local-checks');
  const archiveB = receiptB.tasks.find((t) => t.id === 'archive');
  const checklistB = receiptB.tasks.find((t) => t.id === 'checklist');
  assert.equal(localB.restored, true);
  assert.equal(localB.restoredFromRunId, receiptA.runId);
  assert.equal(localB.attempts[0].kind, 'import');
  assert.equal(archiveB.restored, false);
  assert.equal(archiveB.restoredFromRunId, null);
  assert.equal(archiveB.attempts[0].kind, 'internal');
  assert.equal(checklistB.restored, false);
  assert.equal(checklistB.restoredFromRunId, null);
  assert.equal(checklistB.attempts[0].kind, 'internal');
  assert.equal(receiptB.decision, receiptA.decision);
  assert.notEqual(receiptB.decision, 'pass');
  assert.equal(receiptB.checklist.runId, receiptB.runId);
  assert.equal(receiptB.checklist.deliveryReady, false);
  const archiveBJson = JSON.parse(fs.readFileSync(path.join(outB, 'artifacts/archive/w11-archive.redacted.json'), 'utf8'));
  const checklistBJson = JSON.parse(fs.readFileSync(path.join(outB, 'artifacts/checklist/w11-delivery-checklist.json'), 'utf8'));
  assert.equal(archiveBJson.runId, receiptB.runId);
  assert.equal(checklistBJson.runId, receiptB.runId);
  assert.notEqual(archiveBJson.runId, receiptA.runId);
  assert.equal(archiveBJson.summary.decision, receiptB.decision);
  assert.equal(archiveBJson.git.digest, receiptB.git.digest);
  assertSchemaValid('w11-receipt-v1.schema.json', receiptA, 'partial plan receipt A');
  assertSchemaValid('w11-receipt-v1.schema.json', receiptB, 'partial plan resume receipt B');
  assertSchemaValid('w11-archive-v1.schema.json', archiveBJson, 'partial plan resume archive');
  assertSchemaValid('w11-checklist-v1.schema.json', checklistBJson, 'partial plan resume checklist');
  assert.equal(hashDirectoryTree(outA), oldDirHash, 'old run directory bytes/hashes must stay unchanged');
  assert.equal(sha256Text(fs.readFileSync(path.join(outA, 'w11-receipt.redacted.json'), 'utf8')), oldReceiptHash);

  // 篡改旧产物副本 → 拒绝恢复且不创建新目录
  const tampered = newOut('resume-tampered');
  fs.cpSync(outA, tampered, { recursive: true });
  fs.appendFileSync(path.join(tampered, 'artifacts/local-checks/summary.json'), ' ');
  const rejectOut1 = newOut('resume-reject-1');
  const reject1 = runCli(['resume', '--run-dir', relOut(tampered), '--out-dir', relOut(rejectOut1), '--config', planPath, '--local-summary', localPath]);
  assert.equal(reject1.status, 1, reject1.stderr);
  assert.equal(reject1.stdout, '');
  assert.match(reject1.stderr, /证据|校验|恢复/);
  assert.equal(reject1.stderr.includes(tampered), false);
  assert.equal(fs.existsSync(rejectOut1), false);

  // 中间目录符号链接越界（artifacts/local-checks 替换为指向外部目录的 symlink，文件内容/哈希不变）→ 拒绝
  const symlinkTarget = path.join(inputRoot, 'resume-link-target-' + STAMP);
  fs.mkdirSync(symlinkTarget, { recursive: true, mode: 0o700 });
  fs.copyFileSync(path.join(outA, 'artifacts/local-checks/summary.json'), path.join(symlinkTarget, 'summary.json'));
  const tamperedSymlink = newOut('resume-symlink-ref');
  fs.cpSync(outA, tamperedSymlink, { recursive: true });
  fs.rmSync(path.join(tamperedSymlink, 'artifacts/local-checks'), { recursive: true, force: true });
  fs.symlinkSync(symlinkTarget, path.join(tamperedSymlink, 'artifacts/local-checks'));
  const rejectOutSym = newOut('resume-reject-symlink');
  const rejectSym = runCli(['resume', '--run-dir', relOut(tamperedSymlink), '--out-dir', relOut(rejectOutSym), '--config', planPath, '--local-summary', localPath]);
  assert.equal(rejectSym.status, 1, rejectSym.stderr);
  assert.equal(rejectSym.stdout, '');
  assert.match(rejectSym.stderr, /符号链接|安全读取|越界|恢复/);
  assert.equal(fs.existsSync(rejectOutSym), false);

  // 日志目录中间符号链接越界 → 拒绝
  const logTarget = path.join(inputRoot, 'resume-log-target-' + STAMP);
  fs.cpSync(path.join(outA, 'logs'), logTarget, { recursive: true });
  const tamperedLog = newOut('resume-symlink-log');
  fs.cpSync(outA, tamperedLog, { recursive: true });
  fs.rmSync(path.join(tamperedLog, 'logs'), { recursive: true, force: true });
  fs.symlinkSync(logTarget, path.join(tamperedLog, 'logs'));
  const rejectOutLog = newOut('resume-reject-symlink-log');
  const rejectLog = runCli(['resume', '--run-dir', relOut(tamperedLog), '--out-dir', relOut(rejectOutLog), '--config', planPath, '--local-summary', localPath]);
  assert.equal(rejectLog.status, 1, rejectLog.stderr);
  assert.equal(rejectLog.stdout, '');
  assert.match(rejectLog.stderr, /符号链接|安全读取|越界|恢复/);
  assert.equal(fs.existsSync(rejectOutLog), false);

  // 篡改旧回执 → 拒绝
  const tamperedReceipt = newOut('resume-tampered-receipt');
  fs.cpSync(outA, tamperedReceipt, { recursive: true });
  const rPath = path.join(tamperedReceipt, 'w11-receipt.redacted.json');
  const rObj = JSON.parse(fs.readFileSync(rPath, 'utf8'));
  rObj.notice = rObj.notice + '篡改';
  fs.writeFileSync(rPath, JSON.stringify(rObj, null, 2) + '\n');
  const rejectOut2 = newOut('resume-reject-2');
  const reject2 = runCli(['resume', '--run-dir', relOut(tamperedReceipt), '--out-dir', relOut(rejectOut2), '--config', planPath, '--local-summary', localPath]);
  assert.equal(reject2.status, 1);
  assert.equal(fs.existsSync(rejectOut2), false);
  assert.match(reject2.stderr, /回执|恢复.*拒绝|校验/);

  // 篡改检查点指纹 → 拒绝
  const tamperedCp = newOut('resume-tampered-cp');
  fs.cpSync(outA, tamperedCp, { recursive: true });
  const cpPath = path.join(tamperedCp, 'checkpoint.json');
  const cp = JSON.parse(fs.readFileSync(cpPath, 'utf8'));
  cp.planFingerprint = sha256Text('tampered-plan');
  fs.writeFileSync(cpPath, JSON.stringify(cp, null, 2) + '\n');
  const rejectOut3 = newOut('resume-reject-3');
  const reject3 = runCli(['resume', '--run-dir', relOut(tamperedCp), '--out-dir', relOut(rejectOut3), '--config', planPath, '--local-summary', localPath]);
  assert.equal(reject3.status, 1);
  assert.equal(fs.existsSync(rejectOut3), false);

  // 输入变化（改为部分 suite 摘要）→ 配置/输入指纹不一致拒绝
  const partialPath = writeInput('resume-local-partial.json', localSummaryText({ targetSha: head, summaryOptions: { suites: ['synthetic'], results: { synthetic: 0 } } }));
  const rejectOut4 = newOut('resume-reject-4');
  const reject4 = runCli(['resume', '--run-dir', relOut(outA), '--out-dir', relOut(rejectOut4), '--config', planPath, '--local-summary', partialPath]);
  assert.equal(reject4.status, 1);
  assert.equal(fs.existsSync(rejectOut4), false);
  assert.match(reject4.stderr, /输入|配置|指纹|恢复/);

  // 计划配置变化 → 指纹不一致拒绝
  const changedPlan = JSON.parse(JSON.stringify(planRaw));
  changedPlan.tasks[0].timeoutMs = 31000;
  const changedPlanPath = writeInput('resume-plan-changed.json', changedPlan);
  const rejectOut5 = newOut('resume-reject-5');
  const reject5 = runCli(['resume', '--run-dir', relOut(outA), '--out-dir', relOut(rejectOut5), '--config', changedPlanPath, '--local-summary', localPath]);
  assert.equal(reject5.status, 1);
  assert.equal(fs.existsSync(rejectOut5), false);

  // 同目录恢复/既有目录/符号链接旧目录拒绝
  const sameDir = runCli(['resume', '--run-dir', relOut(outA), '--out-dir', relOut(outA), '--config', planPath, '--local-summary', localPath]);
  assert.equal(sameDir.status, 1);
  const existingOut = runCli(['resume', '--run-dir', relOut(outA), '--out-dir', relOut(outB), '--config', planPath, '--local-summary', localPath]);
  assert.equal(existingOut.status, 1);
  const linkPath = path.join(EVIDENCE, 'w11-cli-resume-link-' + STAMP);
  fs.symlinkSync(outA, linkPath);
  const linkRes = runCli(['resume', '--run-dir', relOut(linkPath), '--out-dir', relOut(newOut('resume-reject-link')), '--config', planPath, '--local-summary', localPath]);
  assert.equal(linkRes.status, 1);
  fs.unlinkSync(linkPath);

  // 当前完整 SHA/脏状态或脏树内容指纹与检查点不一致 → 直接校验拒绝
  const validExpected = {
    git: receiptA.git, configFingerprints: [receiptA.configFingerprint],
    configFingerprint: receiptA.configFingerprint, planFingerprint: receiptA.planFingerprint,
    inputs: receiptA.inputs, secrets: [ROOT], policy: WC.w10DefaultPolicy(),
    evaluationClockMs: Date.now()
  };
  assert.doesNotThrow(() => verifyOldRunForResume(outA, validExpected));
  assert.throws(() => verifyOldRunForResume(outA, Object.assign({}, validExpected, { git: Object.assign({}, receiptA.git, { head: 'f'.repeat(40) }) })), /SHA|不一致|拒绝恢复/);
  assert.throws(() => verifyOldRunForResume(outA, Object.assign({}, validExpected, { git: Object.assign({}, receiptA.git, { dirty: !dirty }) })), /脏|不一致|拒绝恢复/);
  const changedDigest = Object.assign({}, receiptA.git, { digest: (receiptA.git.digest[0] === '0' ? '1' : '0') + receiptA.git.digest.slice(1) });
  assert.throws(() => verifyOldRunForResume(outA, Object.assign({}, validExpected, { git: changedDigest })), /内容指纹|脏|不一致|拒绝恢复/);
  // 旧检查点缺少脏树内容指纹时不得仅凭相同 dirty 布尔判定内容未变
  const legacy = evaluateResumeGitCompatibility({ head, dirty: true, digest: 'a'.repeat(64) }, { head, dirty: false, digest: 'b'.repeat(64) });
  assert.equal(legacy.reason, 'dirty-changed');
  const legacyDirty = evaluateResumeGitCompatibility({ head, dirty: true }, { head, dirty: true, digest: 'a'.repeat(64) });
  assert.equal(legacyDirty.ok, false);
  assert.equal(legacyDirty.reason, 'legacy-dirty-digest-missing');
  const simulatedDrift = evaluateResumeGitCompatibility({ head, dirty: true, digest: 'a'.repeat(64) }, { head, dirty: true, digest: 'b'.repeat(64) });
  assert.equal(simulatedDrift.ok, false);
  assert.equal(simulatedDrift.reason, 'dirty-content-changed');
  assert.match(describeGitDrift(gitSnapshotsEqual({ head, dirty: true, digest: 'a'.repeat(64) }, { head, dirty: true, digest: 'b'.repeat(64) })), /内容指纹/);

  cleanupDir(outA);
  cleanupDir(outB);
  cleanupDir(tampered);
  cleanupDir(tamperedSymlink);
  cleanupDir(tamperedLog);
  cleanupDir(tamperedReceipt);
  cleanupDir(tamperedCp);
});

test('W11 引擎受控 Git 注入模拟：执行前/交付前漂移、相同 dirty 内容变化与恢复场景均拒绝可交付；生产 CLI/snapshotGit 忽略模拟环境变量只读真实 Git', async () => {
  const head = actualHead();
  const dirty = actualDirty();
  const localPath = writeInput('drift-local.json', localSummaryText({ targetSha: head, summaryOptions: { dirty: dirty, cleanCommit: !dirty } }));
  const localText = fs.readFileSync(localPath, 'utf8');
  const planRaw = {
    format: 'u-aetheria-w11-pipeline-plan', formatVersion: '1.0',
    pipelineId: 'w11-cli-drift-pipeline', rulesVersion: 'w11-rules/1', maxConcurrency: 1,
    tasks: [
      { id: 'local-checks', type: 'project-local-checks', dependsOn: [], timeoutMs: 30000, retries: 0, config: { source: 'import' } },
      { id: 'archive', type: 'redacted-archive', dependsOn: ['local-checks'], timeoutMs: 30000, retries: 0, config: {} },
      { id: 'checklist', type: 'delivery-checklist', dependsOn: ['archive'], timeoutMs: 30000, retries: 0, config: {} }
    ]
  };
  const planPath = writeInput('drift-plan.json', planRaw);
  const preflight = makeInjectedPreflight(planRaw, localText, 'drift');
  const base = computeGitSnapshot();
  assert.match(base.digest, /^[0-9a-f]{64}$/);
  const drifted = Object.assign({}, base, { digest: (base.digest[0] === '0' ? '1' : '0') + base.digest.slice(1) });
  assert.equal(gitSnapshotsEqual(base, drifted).ok, false);

  // 1) 执行前漂移：引擎 start probe 收到相同 dirty 布尔但内容指纹变化，直接拒绝执行且不生成回执
  const outStart = newOut('drift-start');
  const probeStart = makeGitProbe([drifted]);
  await assert.rejects(
    () => runInjectedPipeline(preflight, outStart, base, probeStart.probe),
    /Git 状态已漂移|内容指纹/
  );
  assert.equal(probeStart.calls(), 1);
  assert.equal(fs.existsSync(path.join(outStart, 'w11-receipt.redacted.json')), false);
  assert.deepEqual(fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-')), []);

  // 2) 交付前漂移：注入 probe 在 archive 任务前返回内容指纹变化，拒绝归档/清单并保留失败诊断回执
  const outArchive = newOut('drift-archive');
  const probeArchive = makeGitProbe([base, drifted]);
  const archived = await runInjectedPipeline(preflight, outArchive, base, probeArchive.probe);
  assert.equal(probeArchive.calls(), 2, 'engine start + archive delivery probe');
  assert.equal(archived.pipelineStatus, 'failed');
  assert.equal(archived.decision, 'error');
  assert.equal(archived.exitCode, 1);
  const failedReceipt = archived.receipt;
  assert.equal(failedReceipt.pipelineStatus, 'failed');
  assert.equal(failedReceipt.decision, 'error');
  assert.equal(failedReceipt.archive.present, false);
  assert.equal(failedReceipt.checklist, null);
  const archiveTaskFailed = failedReceipt.tasks.find((t) => t.id === 'archive');
  assert.equal(archiveTaskFailed.status, 'error');
  assert.equal(archiveTaskFailed.reasonCodes.includes('git-state-drift'), true);
  assert.match(archiveTaskFailed.diagnosis, /Git 状态漂移|内容指纹/);
  assert.equal(failedReceipt.tasks.find((t) => t.id === 'checklist').status, 'skipped');
  assert.equal(failedReceipt.summary.deliveryReady, false);
  assert.equal(failedReceipt.git.digest, base.digest);
  assert.equal(W11.w11ValidateReceipt(failedReceipt).ok, true);
  assertSchemaValid('w11-receipt-v1.schema.json', failedReceipt, 'git drift failed receipt');
  assert.deepEqual(fs.readdirSync(EVIDENCE).filter((n) => n.startsWith('.w11-lock-')), []);

  // 3) 正常运行后恢复前校验：当前 Git 内容指纹变化但 dirty 布尔相同 → 拒绝恢复且不创建新目录
  const outBase = newOut('drift-resume-base');
  const baseRun = await runInjectedPipeline(preflight, outBase, base, makeGitProbe([base]).probe);
  assert.ok([20, 30].includes(baseRun.exitCode), JSON.stringify(baseRun.receipt.summary));
  const oldHash = hashDirectoryTree(outBase);
  const expected = {
    git: Object.assign({}, base, { digest: drifted.digest }), configFingerprints: [preflight.configFingerprint],
    planFingerprint: preflight.planFingerprint, inputs: [], secrets: preflight.secrets,
    policy: WC.w10DefaultPolicy(), evaluationClockMs: Date.now()
  };
  assert.throws(() => verifyOldRunForResume(outBase, expected), /内容指纹|脏|拒绝恢复/);

  // 4) 恢复交付前漂移：verify 成功得到 restored，注入 probe 在 archive 前返回 drift → 失败诊断回执、旧目录不变
  const restored = verifyOldRunForResume(outBase, {
    git: base, configFingerprints: [preflight.configFingerprint],
    planFingerprint: preflight.planFingerprint, inputs: [], secrets: preflight.secrets,
    policy: WC.w10DefaultPolicy(), evaluationClockMs: Date.now()
  });
  assert.deepEqual(restored.reusableTaskIds, ['local-checks']);
  const outResumeDrift = newOut('drift-resume-archive');
  const probeResume = makeGitProbe([base, drifted]);
  const resumed = await runInjectedPipeline(preflight, outResumeDrift, base, probeResume.probe, { restored, runId: 'w11-injected-resume-0001' });
  assert.equal(probeResume.calls(), 2);
  assert.equal(resumed.pipelineStatus, 'failed');
  assert.equal(resumed.decision, 'error');
  const driftReceipt = resumed.receipt;
  assert.equal(driftReceipt.tasks.find((t) => t.id === 'local-checks').restored, true);
  assert.equal(driftReceipt.tasks.find((t) => t.id === 'archive').status, 'error');
  assert.equal(driftReceipt.tasks.find((t) => t.id === 'archive').reasonCodes.includes('git-state-drift'), true);
  assert.equal(driftReceipt.tasks.find((t) => t.id === 'checklist').status, 'skipped');
  assert.equal(W11.w11ValidateReceipt(driftReceipt).ok, true);
  assertSchemaValid('w11-receipt-v1.schema.json', driftReceipt, 'resume git drift failed receipt');
  assert.equal(hashDirectoryTree(outBase), oldHash);

  // 5) 生产路径不受模拟环境变量影响：直接 snapshotGit 与正式 CLI run/resume 均只读取真实 Git
  const fakeSnapshotFile = writeInput('git-env-fake-snapshots.json', [{ head: 'f'.repeat(40), dirty: false, digest: 'e'.repeat(64) }]);
  const realSnapshot = computeGitSnapshot(REPO);
  const saved = {
    allow: process.env.W11_TEST_ALLOW_GIT_SIM,
    file: process.env.W11_TEST_GIT_SNAPSHOT_FILE
  };
  process.env.W11_TEST_ALLOW_GIT_SIM = '1';
  process.env.W11_TEST_GIT_SNAPSHOT_FILE = fakeSnapshotFile;
  try {
    assert.deepEqual(snapshotGit(REPO), realSnapshot, 'production snapshotGit must ignore simulation env vars');
  } finally {
    if (saved.allow === undefined) delete process.env.W11_TEST_ALLOW_GIT_SIM; else process.env.W11_TEST_ALLOW_GIT_SIM = saved.allow;
    if (saved.file === undefined) delete process.env.W11_TEST_GIT_SNAPSHOT_FILE; else process.env.W11_TEST_GIT_SNAPSHOT_FILE = saved.file;
  }
  const envSim = { W11_TEST_ALLOW_GIT_SIM: '1', W11_TEST_GIT_SNAPSHOT_FILE: fakeSnapshotFile };
  const outEnvRun = newOut('env-ignored-run');
  const envRun = runCli(['run', '--config', planPath, '--local-summary', localPath, '--out-dir', relOut(outEnvRun), '--progress', 'none'], 30000, envSim);
  assert.ok([20, 30].includes(envRun.status), envRun.stderr);
  const envReceipt = W11.w11ParseReceiptText(fs.readFileSync(path.join(outEnvRun, 'w11-receipt.redacted.json'), 'utf8')).receipt;
  assert.deepEqual(JSON.parse(JSON.stringify(envReceipt.git)), realSnapshot);
  assert.notEqual(envReceipt.git.head, 'f'.repeat(40));
  assertSchemaValid('w11-receipt-v1.schema.json', envReceipt, 'env ignored real receipt');
  const outEnvResume = newOut('env-ignored-resume');
  const envResume = runCli(['resume', '--run-dir', relOut(outEnvRun), '--out-dir', relOut(outEnvResume), '--config', planPath, '--local-summary', localPath, '--progress', 'none'], 30000, envSim);
  assert.equal(envResume.status, envRun.status, envResume.stderr);
  const envResumeReceipt = W11.w11ParseReceiptText(fs.readFileSync(path.join(outEnvResume, 'w11-receipt.redacted.json'), 'utf8')).receipt;
  assert.deepEqual(JSON.parse(JSON.stringify(envResumeReceipt.git)), realSnapshot);
  assert.equal(envResumeReceipt.restoredFromRunId, envReceipt.runId);

  cleanupDir(outStart);
  cleanupDir(outArchive);
  cleanupDir(outBase);
  cleanupDir(outResumeDrift);
  cleanupDir(outEnvRun);
  cleanupDir(outEnvResume);
});

test('W11 CLI W09 延续：必须产生本次新增的真实目标主巡检，旧状态中的旧目标轮次不得顶替', () => {
  const head = actualHead();
  const dirty = actualDirty();
  const planRaw = {
    format: 'u-aetheria-w11-pipeline-plan', formatVersion: '1.0',
    pipelineId: 'w11-cli-w09-continuation', rulesVersion: 'w11-rules/1', maxConcurrency: 1,
    tasks: [
      { id: 'patrol', type: 'w09-patrol', dependsOn: [], timeoutMs: 30000, retries: 0, config: { runs: 4, intervalMs: 100, retests: 0, roundTimeoutMs: 30000 } }
    ]
  };
  const planPath = writeInput('w09-cont-plan.json', planRaw);
  const outA = newOut('w09-cont-a');
  const runA = runCli(['run', '--config', planPath, '--out-dir', relOut(outA), '--progress', 'none'], 45000);
  assert.ok([20, 30].includes(runA.status), runA.stderr + ' / ' + runA.stdout.slice(-200));
  const receiptA = W11.w11ParseReceiptText(fs.readFileSync(path.join(outA, 'w11-receipt.redacted.json'), 'utf8')).receipt;
  const patrolA = receiptA.tasks.find((t) => t.type === 'w09-patrol');
  assertSchemaValid('w11-receipt-v1.schema.json', receiptA, 'w09 continuation first receipt');
  assert.equal(patrolA.source, 'executed');
  assert.equal(['passed', 'warning', 'check-failed', 'insufficient'].includes(patrolA.status), true);
  const stateRefA = patrolA.evidenceRefs.find((r) => r.kind === 'w09-state');
  const statePathA = path.join(outA, stateRefA.ref);
  const stateTextA = fs.readFileSync(statePathA, 'utf8');
  const stateA = WC.parseW09StateText(stateTextA).state;
  const oldKeys = new Set(stateA.runs.map((r) => r.roundKey));
  const oldTargetRuns = stateA.runs.filter((r) => r && !stateA.baseline.runKeys.includes(r.roundKey) && r.kind === 'initial' && r.executed === true && r.synthetic === false && r.version && r.version.gitCommit === head && r.version.gitDirty === dirty);
  assert.ok(oldTargetRuns.length >= 1, 'first run should have a target initial run');
  const outB = newOut('w09-cont-b');
  const runB = runCli(['run', '--config', planPath, '--w09-from', relPathOrAbsolute(statePathA), '--out-dir', relOut(outB), '--progress', 'none'], 45000);
  assert.ok([20, 30].includes(runB.status), runB.stderr + ' / ' + runB.stdout.slice(-200));
  const receiptB = W11.w11ParseReceiptText(fs.readFileSync(path.join(outB, 'w11-receipt.redacted.json'), 'utf8')).receipt;
  const patrolB = receiptB.tasks.find((t) => t.type === 'w09-patrol');
  assertSchemaValid('w11-receipt-v1.schema.json', receiptB, 'w09 continuation second receipt');
  assert.equal(patrolB.source, 'executed');
  assert.ok(patrolB.outputs.executedPrimaryRuns >= 1);
  const stateRefB = patrolB.evidenceRefs.filter((r) => r.kind === 'w09-state').slice(-1)[0];
  assert.match(stateRefB.ref, /^artifacts\/patrol\//, 'must read newly written W09 state, not copied --from input state');
  const stateB = WC.parseW09StateText(fs.readFileSync(path.join(outB, stateRefB.ref), 'utf8')).state;
  const newTargetRuns = stateB.runs.filter((r) => r && !oldKeys.has(r.roundKey) && !stateB.baseline.runKeys.includes(r.roundKey) && r.kind === 'initial' && r.executed === true && r.synthetic === false && r.version && r.version.gitCommit === head && r.version.gitDirty === dirty);
  assert.ok(newTargetRuns.length >= 1, 'continuation run must add a new target primary round');
  const newKeys = new Set(newTargetRuns.map((r) => r.roundKey));
  const reportB = receiptB.evidence.w09Report;
  assert.ok(reportB.runs.some((r) => newKeys.has(r.roundKey) && r.executed === true && r.synthetic === false && r.version && r.version.gitCommit === head && r.version.gitDirty === dirty));
  assert.equal(fs.readFileSync(statePathA, 'utf8'), stateTextA, 'old W09 state must stay unchanged');
  cleanupDir(outA);
  cleanupDir(outB);
});

function relPathOrAbsolute(p) {
  const rel = path.relative(ROOT, p);
  return rel.startsWith('..') ? p : rel;
}
