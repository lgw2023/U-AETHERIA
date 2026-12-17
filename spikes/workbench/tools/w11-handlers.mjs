/*
 * W11 白名单内置任务处理器：
 * - project-local-checks：实际运行 scripts/local_checks.py synthetic 或显式导入既有 summary；
 * - w09-patrol：真实 W07 白名单巡检（支持既有状态与显式完整基线 SHA 延续、异常复验由 W09 负责）；
 * - w10-gate：真实 W10 CLI 评估（策略/豁免/上次报告传递）；
 * - redacted-archive / delivery-checklist：脱敏归档与交付清单（不执行命令）。
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { loadW11Core } from './w11-core-loader.mjs';
import { failSafe } from './w06-safe-io.mjs';
import {
  buildMinimalEnv, runBoundedProcess, sanitizeLogText, sha256Text,
  writeNewFile, resolveWithin
} from './w11-process.mjs';
import { nowIso } from './w11-engine.mjs';
import { gitSnapshotsEqual, describeGitDrift, normalizeGitSnapshot } from './w11-git.mjs';

const { core: WC, w11: W11, root: WORKBENCH_ROOT } = loadW11Core();
const REPO_ROOT = path.resolve(WORKBENCH_ROOT, '..', '..');
const SEMANTIC = new Set(W11.W11_SEMANTIC_STATUSES);

export function validateArtifactParent(raw) {
  if (typeof raw !== 'string' || raw.length < 1 || raw.length > 1024 || raw.includes('\0')) failSafe('外部证据父目录参数无效');
  if (!path.isAbsolute(raw)) failSafe('外部证据父目录必须是绝对路径（拒绝相对路径）');
  if (raw.split('/').some((part) => part === '.' || part === '..')) failSafe('外部证据父目录不得包含相对跳转');
  const resolved = path.resolve(raw);
  let stat;
  try { stat = fs.lstatSync(resolved); } catch (error) { failSafe('外部证据父目录不存在或不可访问（需为已存在真实目录）'); }
  if (stat.isSymbolicLink() || !stat.isDirectory()) failSafe('外部证据父目录必须是真实目录（拒绝符号链接/普通文件）');
  let real;
  try { real = fs.realpathSync(resolved); } catch (error) { failSafe('外部证据父目录解析失败'); }
  const ssdPrefix = '/Volumes/SSD1/';
  let allowed = false;
  if (resolved.startsWith(ssdPrefix) && real === resolved) allowed = true;
  else {
    const tempRoots = new Set();
    for (const cand of [os.tmpdir(), '/tmp', '/private/tmp']) {
      try { tempRoots.add(fs.realpathSync(cand)); } catch (error) { /* 平台无此临时根 */ }
    }
    for (const tmpReal of tempRoots) {
      if (real === tmpReal || real.startsWith(tmpReal + path.sep)) { allowed = true; break; }
    }
  }
  if (!allowed) failSafe('外部证据父目录仅允许真实 SSD1 外部目录或显式平台外部临时父目录（拒绝仓库内/符号链接/敏感路径）');
  let workbenchReal;
  try { workbenchReal = fs.realpathSync(WORKBENCH_ROOT); } catch (error) { failSafe('工作台根目录无效'); }
  let repoReal;
  try { repoReal = fs.realpathSync(REPO_ROOT); } catch (error) { failSafe('仓库根目录无效'); }
  const relWb = path.relative(workbenchReal, real);
  const relRepo = path.relative(repoReal, real);
  if (relWb === '' || (!relWb.startsWith('..') && !path.isAbsolute(relWb)) || relRepo === '' || (!relRepo.startsWith('..') && !path.isAbsolute(relRepo))) {
    failSafe('外部证据父目录必须在工作树/仓库之外');
  }
  try { fs.accessSync(real, fs.constants.W_OK | fs.constants.X_OK); } catch (error) { failSafe('外部证据父目录不可写'); }
  return real;
}

function outputShapeSafe(json) { return W11.w11ValidateSafeJson(json) ? json : {}; }
function sanitizeW09LineSummaries(raw) {
  if (!Array.isArray(raw) || raw.length < 1 || raw.length > 8) return null;
  const allowedKeys = ['line', 'source', 'status', 'cause', 'testsTotal', 'testsPassed', 'testsFailed', 'testsSkipped',
    'durationMs', 'exitCode', 'failedTests', 'gaps', 'resourceAvailable', 'cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs',
    'logicalCpus', 'cpuBasis', 'rssUnit', 'resourceScope', 'resourceMethod'];
  const lines = ['A', 'R', 'H', 'iOS'];
  const seen = new Set();
  const out = [];
  const textRe = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
  const listRe = /^[A-Za-z0-9][A-Za-z0-9_,-]{0,159}$/;
  const intOrNull = (v) => (Number.isInteger(v) && v >= 0 && v <= 1000000 ? v : null);
  const numOrNull = (v) => (typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= 1e9 ? v : null);
  for (const item of raw) {
    if (!item || typeof item !== 'object' || Array.isArray(item)) return null;
    const keys = Object.keys(item);
    if (keys.some((k) => !allowedKeys.includes(k))) return null;
    if (!lines.includes(item.line) || seen.has(item.line)) return null;
    if (item.source !== undefined && item.source !== 'w07-profile') return null;
    seen.add(item.line);
    const status = typeof item.status === 'string' && textRe.test(item.status) ? item.status : null;
    const cause = typeof item.cause === 'string' && textRe.test(item.cause) ? item.cause : null;
    if (!status || !cause) return null;
    const failedTests = item.failedTests === null || item.failedTests === undefined ? null
      : (typeof item.failedTests === 'string' && listRe.test(item.failedTests) ? item.failedTests : null);
    const gaps = item.gaps === null || item.gaps === undefined ? null
      : (typeof item.gaps === 'string' && listRe.test(item.gaps) ? item.gaps : null);
    const optText = (v, max) => (v === null || v === undefined ? null : (typeof v === 'string' && v.length >= 1 && v.length <= max && textRe.test(v) ? v : null));
    const entry = {
      line: item.line, source: 'w07-profile', status, cause,
      testsTotal: intOrNull(item.testsTotal), testsPassed: intOrNull(item.testsPassed),
      testsFailed: intOrNull(item.testsFailed), testsSkipped: intOrNull(item.testsSkipped),
      durationMs: numOrNull(item.durationMs), exitCode: Number.isInteger(item.exitCode) && item.exitCode >= 0 && item.exitCode <= 255 ? item.exitCode : null,
      failedTests, gaps, resourceAvailable: item.resourceAvailable === true,
      cpuAvgPct: numOrNull(item.cpuAvgPct), memoryPeakMB: numOrNull(item.memoryPeakMB), cpuTimeMs: numOrNull(item.cpuTimeMs),
      logicalCpus: intOrNull(item.logicalCpus), cpuBasis: optText(item.cpuBasis, 80), rssUnit: optText(item.rssUnit, 20),
      resourceScope: optText(item.resourceScope, 80), resourceMethod: optText(item.resourceMethod, 80)
    };
    out.push(entry);
  }
  return out.length ? out : null;
}


function parsePctSafe(value) { return value === true; }

function findTaskArtifact(ctx, task, kind) {
  if (!task || !Array.isArray(task.evidenceRefs)) return null;
  const refs = task.evidenceRefs.filter((r) => r.kind === kind);
  if (!refs.length) return null;
  const ref = refs[refs.length - 1];
  try { return { ref: ref, text: ctx.readArtifact(ref.ref) }; } catch (error) { return null; }
}

async function checkGitDrift(ctx) {
  if (!ctx || typeof ctx.gitProbe !== 'function') return null;
  let raw;
  try { raw = await ctx.gitProbe(); } catch (error) { return '无法读取当前 Git 完整 SHA/脏状态/内容指纹'; }
  let current;
  try { current = normalizeGitSnapshot(raw); } catch (error) { return '当前 Git 状态快照无效'; }
  let base;
  try { base = normalizeGitSnapshot(ctx.git); } catch (error) { return '运行开始时 Git 状态快照无效'; }
  const cmp = gitSnapshotsEqual(base, current);
  if (cmp.ok) return null;
  return describeGitDrift(cmp);
}

function putInputArtifact(ctx, alias, kind, refPath, text) {
  try {
    const existing = ctx.readArtifact(refPath);
    if (existing === text) {
      return { alias: alias, kind: kind, ref: refPath, sha256: sha256Text(text), bytes: Buffer.byteLength(text, 'utf8') };
    }
    throw new Error('input-conflict');
  } catch (error) {
    if (error && error.message === 'input-conflict') throw error;
    return ctx.writeArtifact({ alias: alias, kind: kind, ref: refPath, text: text });
  }
}

function classifyLocalSummary(summary, childExitCode, source) {
  const suiteNames = WC.W08_SUITE_NAMES.slice();
  const suitesMap = summary.suites || {};
  const declaredSuites = suiteNames.filter((s) => suitesMap[s] && suitesMap[s].declared === true);
  const failedSuites = suiteNames.filter((s) => suitesMap[s] && suitesMap[s].declared === true && suitesMap[s].resultPresent === true && suitesMap[s].exitCode !== 0);
  const missingSuites = suiteNames.filter((s) => !suitesMap[s] || suitesMap[s].declared !== true || suitesMap[s].resultPresent !== true);
  const start = summary.checkout;
  const end = summary.finalCheckout || summary.checkout;
  const changed = start.head !== end.head || start.dirty !== end.dirty;
  const dirty = start.dirty === true || end.dirty === true;
  let status;
  let diagnosis;
  const reasonCodes = [];
  if (failedSuites.length) {
    status = 'check-failed'; reasonCodes.push('local-checks-failed'); diagnosis = '本地检查组失败：' + failedSuites.join('、');
  } else if (changed) {
    status = 'check-failed'; reasonCodes.push('checkout-changed'); diagnosis = '本地检查期间提交或脏状态变化';
  } else if (missingSuites.length) {
    status = 'insufficient'; reasonCodes.push('partial-suite-scope');
    if (dirty) reasonCodes.push('dirty-checkout');
    diagnosis = '仅覆盖部分本地检查组，缺少 ' + missingSuites.join('、') + '（不能冒充全项目齐备）';
  } else if (dirty) {
    status = 'warning'; reasonCodes.push('dirty-checkout'); diagnosis = '工作树脏：四组结果通过但需干净提交复验';
  } else if (summary.cleanCommit !== true) {
    status = 'check-failed'; reasonCodes.push('checkout-not-clean'); diagnosis = '本地检查摘要未标记干净提交';
  } else {
    status = 'passed'; diagnosis = null;
  }
  const outputs = outputShapeSafe({
    suites: declaredSuites, failedSuites: failedSuites, missingSuites: missingSuites,
    dirty: dirty, cleanCommit: summary.cleanCommit === true,
    scope: missingSuites.length ? 'partial' : 'full',
    externalOriginalRetained: source === 'executed',
    imported: source === 'imported'
  });
  const result = {
    status: status, exitCode: exitCodeSafe(childExitCode), transient: false, diagnosis: diagnosis,
    reasonCodes: reasonCodes, outputs: outputs, source: source, attemptKind: source === 'imported' ? 'import' : 'process'
  };
  const log = '本地检查 source=' + source + ' suites=' + declaredSuites.join(',') +
    ' failed=' + (failedSuites.join(',') || '-') +
    ' missing=' + (missingSuites.join(',') || '-') + ' dirty=' + dirty + ' status=' + status + '\n';
  result.logText = log;
  return result;
}
function exitCodeSafe(value) { return Number.isInteger(value) && value >= -32768 && value <= 32767 ? value : null; }
function spawnTransient(code) { return ['EAGAIN', 'EMFILE', 'ENFILE', 'ENOMEM', 'ETIMEDOUT'].includes(code); }

async function handleLocalChecks(ctx, task, preflight) {
  const source = preflight.effective.localSource || task.config.source;
  if (source === 'import') {
    const text = preflight.effective.localSummaryText;
    if (typeof text !== 'string') return { status: 'error', exitCode: null, transient: false, diagnosis: '缺少显式导入的本地检查摘要', reasonCodes: ['missing-local-summary'], source: 'imported', attemptKind: 'import' };
    const parsed = WC.parseW08LocalChecksSummaryText(text);
    if (!parsed.ok) return { status: 'error', exitCode: null, transient: false, diagnosis: '本地检查摘要回读校验失败', reasonCodes: ['local-summary-invalid'], source: 'imported', attemptKind: 'import' };
    let ref;
    try { ref = ctx.writeArtifact({ alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', text: text }); } catch (error) { return { status: 'error', exitCode: null, transient: false, diagnosis: '本地检查摘要归档写入失败', reasonCodes: ['local-summary-write'], source: 'imported', attemptKind: 'import' }; }
    const result = classifyLocalSummary(parsed.summary, null, 'imported');
    result.evidenceRefs = [ref];
    return result;
  }
  if (source !== 'run-synthetic') return { status: 'error', exitCode: null, transient: false, diagnosis: '本地检查来源解析失败', reasonCodes: ['local-source-invalid'] };
  if (!preflight.artifactParentReal) return { status: 'error', exitCode: null, transient: false, diagnosis: '未配置安全外部证据父目录', reasonCodes: ['artifact-parent-missing'] };
  let tmpDir = null;
  try {
    tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), 'w11-local-'));
    fs.chmodSync(tmpDir, 0o700);
    const env = buildMinimalEnv(tmpDir);
    const child = await runBoundedProcess({
      command: 'python3', args: ['scripts/local_checks.py', 'synthetic', '--output-parent', preflight.artifactParentReal],
      cwd: REPO_ROOT, env: env, timeoutMs: task.timeoutMs, signal: ctx.attemptSignal, maxOutputBytes: 131072
    });
    const rawOut = (child.stdout || '') + '\n' + (child.stderr || '');
    if (child.aborted) return { status: 'canceled', exitCode: null, transient: false, diagnosis: '本地检查已取消', reasonCodes: ['task-canceled'], logText: rawOut };
    if (child.timedOut) return { status: 'timed-out', exitCode: null, transient: true, diagnosis: '本地检查 synthetic 执行超时（子进程树已终止）', reasonCodes: ['local-checks-timeout'], logText: rawOut };
    if (child.spawnError) return { status: 'error', exitCode: null, transient: spawnTransient(child.spawnError.code), diagnosis: '本地检查子进程启动失败', reasonCodes: ['local-checks-spawn'], logText: rawOut };
    const evidenceMatch = (child.stdout || '').match(/^Local evidence: (.+)$/m);
    let reported = null;
    if (evidenceMatch) {
      const candidate = evidenceMatch[1].trim();
      if (path.isAbsolute(candidate) && !candidate.includes('\0') && !candidate.split('/').includes('..')) {
        try {
          const st = fs.lstatSync(candidate);
          const real = fs.realpathSync(candidate);
          if (!st.isSymbolicLink() && st.isDirectory() && real === path.resolve(candidate) && path.dirname(real) === preflight.artifactParentReal && path.basename(real).startsWith('u-aetheria-checks-')) reported = real;
        } catch (error) { reported = null; }
      }
    }
    if (!reported) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: '本地检查未生成可验证的外部证据目录', reasonCodes: ['local-checks-no-output'], logText: rawOut };
    }
    const summaryPath = path.join(reported, 'summary.json');
    let summaryText = null;
    try {
      const sumStat = fs.lstatSync(summaryPath);
      if (!sumStat.isSymbolicLink() && sumStat.isFile() && sumStat.size <= WC.W08_MAX_SUMMARY_BYTES) summaryText = fs.readFileSync(summaryPath, 'utf8');
    } catch (error) { summaryText = null; }
    if (summaryText === null) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: '本地检查未能生成可回读的 summary.json', reasonCodes: ['local-checks-summary-missing'], logText: rawOut };
    }
    const parsed = WC.parseW08LocalChecksSummaryText(summaryText);
    if (!parsed.ok) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: '本地检查摘要回读校验失败', reasonCodes: ['local-checks-summary-invalid'], logText: rawOut };
    const summary = parsed.summary;
    if (summary.checkout.head !== preflight.git.head || summary.checkout.dirty !== preflight.git.dirty || (summary.finalCheckout && (summary.finalCheckout.head !== preflight.git.head || summary.finalCheckout.dirty !== preflight.git.dirty))) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: '本地检查提交或脏状态与流水线快照不一致', reasonCodes: ['local-checks-snapshot-drift'], logText: rawOut };
    }
    let ref;
    try { ref = ctx.writeArtifact({ alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', text: summaryText }); } catch (error) { return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: '本地检查摘要归档写入失败', reasonCodes: ['local-summary-write'], logText: rawOut }; }
    const result = classifyLocalSummary(summary, child.exitCode, 'executed');
    result.evidenceRefs = [ref];
    result.logText = result.logText + '\n' + rawOut;
    return result;
  } finally {
    if (typeof tmpDir === 'string' && path.basename(tmpDir).startsWith('w11-local-')) {
      try { fs.rmSync(tmpDir, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    }
  }
}

function readW09StateOrError(text) {
  const parsed = WC.parseW09StateText(text);
  if (!parsed.ok) return null;
  if (parsed.state.synthetic === true) return null;
  return parsed.state;
}

function removeOwnedW09Temp(name) {
  try {
    const realEvidence = fs.realpathSync(path.join(WORKBENCH_ROOT, 'evidence'));
    const dir = path.join(realEvidence, name);
    if (path.dirname(dir) !== realEvidence || !path.basename(dir).startsWith('w11-tmp-w09-')) return;
    let st;
    try { st = fs.lstatSync(dir); } catch (error) { return; }
    if (st.isSymbolicLink() || !st.isDirectory()) return;
    fs.rmSync(dir, { recursive: true, force: true });
  } catch (error) { /* 已清理 */ }
}

function removeOwnedW09Lock(taskId) {
  try {
    const realEvidence = fs.realpathSync(path.join(WORKBENCH_ROOT, 'evidence'));
    const lock = path.join(realEvidence, '.w09-patrol-lock-' + taskId + '.json');
    let st;
    try { st = fs.lstatSync(lock); } catch (error) { return; }
    if (st.isSymbolicLink() || !st.isFile()) return;
    fs.unlinkSync(lock);
  } catch (error) { /* 已清理 */ }
}

async function handleW09Patrol(ctx, task, preflight) {
  const cfg = task.config;
  const runs = cfg.runs;
  const intervalMs = cfg.intervalMs;
  const retests = cfg.retests;
  const roundTimeoutMs = cfg.roundTimeoutMs;
  const fromText = preflight.effective.w09FromText !== undefined && preflight.effective.w09FromText !== null ? preflight.effective.w09FromText : null;
  const baselineSha = preflight.effective.w09BaselineSha || cfg.baselineSha || null;
  let fromState = null;
  if (fromText !== null) {
    fromState = readW09StateOrError(fromText);
    if (!fromState) return { status: 'error', exitCode: null, transient: false, diagnosis: 'W09 延续状态无效或为合成演示', reasonCodes: ['w09-from-invalid'] };
    if (fromState.baseline.status === 'fixed' && baselineSha && fromState.baseline.version && fromState.baseline.version.gitCommit !== baselineSha) {
      return { status: 'error', exitCode: null, transient: false, diagnosis: 'W09 显式基线与既有状态固定基线不一致', reasonCodes: ['w09-baseline-mismatch'] };
    }
  }
  const tmpDir = ctx.createTempDir('w09patrol');
  const runTag = ctx.runId.replace(/[^a-z0-9]/g, '').slice(-16);
  const tempName = ('w11-tmp-w09-' + runTag + '-' + task.id).slice(0, 78);
  const w09TaskId = ('w11-' + sha256Text(ctx.runId + '|' + task.id).slice(0, 24));
  const evidenceRefs = [];
  try {
    const args = [path.join(WORKBENCH_ROOT, 'tools', 'w09-patrol.mjs'), '--mode', 'real', '--runs', String(runs), '--interval-ms', String(intervalMs), '--timeout-ms', String(roundTimeoutMs), '--retests', String(retests), '--out-dir', 'evidence/' + tempName, '--task-id', w09TaskId];
    if (fromText !== null) {
      const fromRef = ctx.writeArtifact({ alias: 'w09-prev-state', kind: 'w09-state', ref: 'inputs/w09-prev-state-attempt-' + ctx.attempt + '.json', text: fromText });
      evidenceRefs.push(fromRef);
      const fromAbs = resolveWithin(ctx.runDir, fromRef.ref);
      args.push('--from', fromAbs);
    }
    if (baselineSha) args.push('--baseline-sha', baselineSha);
    const env = buildMinimalEnv(tmpDir);
    const child = await runBoundedProcess({
      command: process.execPath, args: args, cwd: WORKBENCH_ROOT, env: env,
      timeoutMs: task.timeoutMs, signal: ctx.attemptSignal, maxOutputBytes: 262144
    });
    const rawLog = 'W09 CLI stdout/stderr（脱敏前）\n' + (child.stdout || '') + '\n' + (child.stderr || '');
    if (child.aborted) return { status: 'canceled', exitCode: null, transient: false, diagnosis: 'W09 巡检已取消', reasonCodes: ['task-canceled'], logText: rawLog };
    if (child.timedOut) return { status: 'timed-out', exitCode: null, transient: true, diagnosis: 'W09 巡检超时（子进程树已终止）', reasonCodes: ['w09-timeout'], logText: rawLog };
    if (child.spawnError) return { status: 'error', exitCode: null, transient: spawnTransient(child.spawnError.code), diagnosis: 'W09 巡检子进程启动失败', reasonCodes: ['w09-spawn'], logText: rawLog };
    if (child.exitCode !== 0 && child.exitCode !== 2) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 巡检执行错误（退出码 ' + child.exitCode + '）', reasonCodes: ['w09-execution-error'], logText: rawLog + '\n' + (child.stderr || '') };
    }
    let resultObj;
    try { resultObj = JSON.parse(child.stdout || ''); } catch (error) { return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 结果输出不是有效 JSON', reasonCodes: ['w09-output-invalid'], logText: rawLog }; }
    if (!resultObj || resultObj.ok !== true || resultObj.command !== 'patrol' || resultObj.exitCode !== child.exitCode || resultObj.synthetic !== false || resultObj.executed !== true) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 结果结构或执行标记不一致', reasonCodes: ['w09-output-inconsistent'], logText: rawLog };
    }
    const dir = path.join(fs.realpathSync(path.join(WORKBENCH_ROOT, 'evidence')), tempName);
    const files = resultObj.files || {};
    const names = [files.state, files.json, files.markdown];
    if (names.some((n) => typeof n !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(json|md)$/.test(n)) || new Set(names).size !== 3) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 产物文件名无效', reasonCodes: ['w09-files-invalid'], logText: rawLog };
    }
    const readFileSafe = (name, maxBytes) => {
      const full = path.join(dir, name);
      const st = fs.lstatSync(full);
      if (st.isSymbolicLink() || !st.isFile() || st.size > maxBytes) throw new Error('bad');
      return fs.readFileSync(full, 'utf8');
    };
    let stateText; let reportText; let mdText;
    try {
      stateText = readFileSafe(files.state, WC.W09_MAX_STATE_BYTES);
      reportText = readFileSafe(files.json, WC.W09_MAX_REPORT_BYTES);
      mdText = readFileSafe(files.markdown, WC.W09_MAX_REPORT_BYTES);
    } catch (error) { return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 产物不可读或超过上限', reasonCodes: ['w09-files-unreadable'], logText: rawLog }; }
    const stateParsed = WC.parseW09StateText(stateText);
    const reportParsed = WC.parseW09DailyReportText(reportText);
    if (!stateParsed.ok || !reportParsed.ok) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 状态/日报回读校验失败', reasonCodes: ['w09-readback-failed'], logText: rawLog };
    const state = stateParsed.state;
    const report = reportParsed.report;
    if (state.synthetic !== false || report.synthetic !== false) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 真实任务不得返回合成证据', reasonCodes: ['w09-synthetic-leak'], logText: rawLog };
    if (state.baseline.status !== 'fixed' || state.baseline.runKeys.length < 3) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 未形成 3 轮固定基线', reasonCodes: ['w09-baseline-incomplete'], logText: rawLog };
    const priorRoundKeys = new Set(fromState ? fromState.runs.map((r) => r && r.roundKey).filter(Boolean) : []);
    const newTargetRuns = state.runs.filter((r) => r && !priorRoundKeys.has(r.roundKey) && !state.baseline.runKeys.includes(r.roundKey) && r.kind === 'initial' && r.executed === true && r.synthetic === false && r.version && r.version.source === 'git-worktree' && r.version.gitCommit === ctx.git.head && r.version.gitDirty === ctx.git.dirty);
    if (!newTargetRuns.length) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 本次运行未新增当前提交/脏状态的真实目标主巡检（拒绝旧状态旧轮次顶替）', reasonCodes: ['w09-no-new-primary-run'], logText: rawLog };
    const newTargetKeys = new Set(newTargetRuns.map((r) => r.roundKey));
    const reportHasNewTarget = report.runs.some((r) => r && newTargetKeys.has(r.roundKey) && r.kind === 'initial' && r.executed === true && r.synthetic === false && r.version && r.version.source === 'git-worktree' && r.version.gitCommit === ctx.git.head && r.version.gitDirty === ctx.git.dirty);
    if (!reportHasNewTarget) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 本次新增目标主巡检未进入本次日报（拒绝旧报告/旧轮次顶替）', reasonCodes: ['w09-new-primary-report-missing'], logText: rawLog };
    const executedPrimaryRuns = Number.isInteger(resultObj.executedPrimaryRuns) ? resultObj.executedPrimaryRuns : 0;
    if (executedPrimaryRuns < 1 || executedPrimaryRuns < newTargetRuns.length) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 本次执行主巡检计数无效（拒绝旧轮次顶替）', reasonCodes: ['w09-executed-primary-count'], logText: rawLog };
    const attention = report.summary.followUpCount > 0;
    if (resultObj.attention !== attention || resultObj.exitCode !== (attention ? 2 : 0) || resultObj.currentFollowUpAlerts !== report.summary.followUpCount) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 attention/退出码/待跟进计数不一致', reasonCodes: ['w09-summary-inconsistent'], logText: rawLog };
    }
    let status; let diagnosis; const reasonCodes = [];
    const active = report.alerts.filter((a) => a.status !== 'recovered');
    if (active.some((a) => a.type === 'failure')) { status = 'check-failed'; reasonCodes.push('w09-real-failure'); diagnosis = 'W09 真实测试失败告警待处理'; }
    else if (active.some((a) => a.type === 'slowdown' && (a.confirmedRegression === true || a.status === 'persistent' || a.status === 'recurrence'))) { status = 'check-failed'; reasonCodes.push('w09-confirmed-regression'); diagnosis = 'W09 已确认性能回归'; }
    else if (active.some((a) => a.type === 'coverage_missing')) { status = 'insufficient'; reasonCodes.push('w09-coverage-missing'); diagnosis = 'W09 覆盖缺口待补测'; }
    else if (active.some((a) => a.type === 'compatibility')) { status = 'insufficient'; reasonCodes.push('w09-compatibility'); diagnosis = 'W09 版本/口径兼容性告警待复核'; }
    else if (active.some((a) => a.type === 'slowdown')) { status = 'warning'; reasonCodes.push('w09-pending-slowdown'); diagnosis = 'W09 存在未确认性能变慢告警'; }
    else if (report.summary.alertsTotal > 0 && active.length === 0) { status = 'warning'; reasonCodes.push('w09-recovered-alerts'); diagnosis = 'W09 仅有已恢复历史告警'; }
    else { status = 'passed'; diagnosis = null; }
    if (child.exitCode === 2 && status === 'passed') { status = 'warning'; reasonCodes.push('w09-attention-other'); diagnosis = 'W09 存在待跟进告警'; }
    let reportRef; let stateRef; let mdRef;
    try {
      reportRef = ctx.writeArtifact({ alias: 'w09-report', kind: 'w09-report', ref: 'artifacts/patrol/w09-report.json', text: reportText });
      stateRef = ctx.writeArtifact({ alias: 'w09-state', kind: 'w09-state', ref: 'artifacts/patrol/w09-state.json', text: stateText });
      mdRef = ctx.writeArtifact({ alias: 'w09-markdown', kind: 'w09-markdown', ref: 'artifacts/patrol/w09-report.md', text: mdText });
    } catch (error) { return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W09 脱敏产物归档写入失败', reasonCodes: ['w09-artifact-write'], logText: rawLog }; }
    const lineSummaries = sanitizeW09LineSummaries(resultObj.lineSummaries);
    const outputs = outputShapeSafe({
      w09Day: report.day, baselineStatus: report.baseline.status, alertsTotal: report.alerts.length,
      followUpCount: report.followUpAlerts.length, retestsOnDay: report.retestsOnDay.length,
      executedPrimaryRuns: Number.isInteger(resultObj.executedPrimaryRuns) ? resultObj.executedPrimaryRuns : 0,
      comparisonCrossCommit: report.comparisonCommits && report.comparisonCommits.crossCommit === true,
      ...(lineSummaries ? { lineSummaries } : {})
    });
    return {
      status: status, exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: diagnosis,
      reasonCodes: reasonCodes, outputs: outputs, source: 'executed', attemptKind: 'process',
      evidenceRefs: evidenceRefs.concat([reportRef, stateRef, mdRef]),
      logText: 'W09 result day=' + report.day + ' status=' + status + ' attention=' + attention + ' followUp=' + report.followUpAlerts.length + '\n' + (child.stderr || '')
    };
  } finally {
    ctx.cleanupTempDir(tmpDir);
    removeOwnedW09Temp(tempName);
    removeOwnedW09Lock(w09TaskId);
  }
}

async function handleW10Gate(ctx, task, preflight) {
  const localTask = ctx.findUpstreamByType('project-local-checks');
  const w09Task = ctx.findUpstreamByType('w09-patrol');
  const localArt = findTaskArtifact(ctx, localTask, 'local-summary');
  const w09Art = findTaskArtifact(ctx, w09Task, 'w09-report');
  if (!localArt && !w09Art) return { status: 'error', exitCode: null, transient: false, diagnosis: 'W10 门禁缺少本地检查与 W09 上游证据', reasonCodes: ['gate-upstream-missing'] };
  const mode = preflight.effective.gateMode || task.config.mode;
  const tmpDir = ctx.createTempDir('w10gate');
  const evidenceRefs = [];
  try {
    const args = [path.join(WORKBENCH_ROOT, 'tools', 'w10-gate.mjs'), '--target-sha', ctx.git.head, '--mode', mode, '--format', 'json'];
    if (localArt) {
      args.push('--local-summary', resolveWithin(ctx.runDir, localArt.ref.ref));
    }
    if (w09Art) {
      args.push('--w09', resolveWithin(ctx.runDir, w09Art.ref.ref));
    }
    if (typeof preflight.effective.policyText === 'string') {
      const ref = putInputArtifact(ctx, 'policy', 'input', 'inputs/policy.json', preflight.effective.policyText);
      evidenceRefs.push(ref);
      args.push('--policy', resolveWithin(ctx.runDir, ref.ref));
    }
    if (typeof preflight.effective.waiversText === 'string') {
      const ref = putInputArtifact(ctx, 'waivers', 'input', 'inputs/waivers.json', preflight.effective.waiversText);
      evidenceRefs.push(ref);
      args.push('--waivers', resolveWithin(ctx.runDir, ref.ref));
    }
    if (typeof preflight.effective.previousText === 'string') {
      const ref = putInputArtifact(ctx, 'previous-report', 'input', 'inputs/previous-report.json', preflight.effective.previousText);
      evidenceRefs.push(ref);
      args.push('--previous', resolveWithin(ctx.runDir, ref.ref));
    }
    if (typeof preflight.effective.gateNow === 'string' && preflight.effective.gateNow) args.push('--now', preflight.effective.gateNow);
    const env = buildMinimalEnv(tmpDir);
    const child = await runBoundedProcess({
      command: process.execPath, args: args, cwd: WORKBENCH_ROOT, env: env,
      timeoutMs: task.timeoutMs, signal: ctx.attemptSignal, maxOutputBytes: 512 * 1024
    });
    const rawLog = 'W10 CLI stderr（脱敏前）\n' + (child.stderr || '');
    if (child.aborted) return { status: 'canceled', exitCode: null, transient: false, diagnosis: 'W10 门禁评估已取消', reasonCodes: ['task-canceled'], logText: rawLog };
    if (child.timedOut) return { status: 'timed-out', exitCode: null, transient: true, diagnosis: 'W10 门禁评估超时（子进程树已终止）', reasonCodes: ['gate-timeout'], logText: rawLog };
    if (child.spawnError) return { status: 'error', exitCode: null, transient: spawnTransient(child.spawnError.code), diagnosis: 'W10 门禁子进程启动失败', reasonCodes: ['gate-spawn'], logText: rawLog };
    if (![0, 10, 20, 30].includes(child.exitCode)) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W10 门禁评估执行错误（退出码 ' + child.exitCode + '）', reasonCodes: ['gate-execution-error'], logText: rawLog + '\n' + (child.stderr || '') };
    }
    const stdout = child.stdout || '';
    const reportText = stdout.endsWith('\n') ? stdout : stdout + '\n';
    const parsed = WC.parseW10GateReportText(reportText);
    if (!parsed.ok) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W10 门禁报告回读校验失败', reasonCodes: ['gate-report-invalid'], logText: rawLog };
    const report = parsed.report;
    const map = { 0: 'pass', 10: 'warn', 20: 'blocked', 30: 'insufficient' };
    if (report.decision !== map[child.exitCode] || report.exitCode !== child.exitCode || report.targetCommit !== ctx.git.head || report.mode !== mode) {
      return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W10 门禁结论/目标/模式与调用不一致', reasonCodes: ['gate-inconsistent'], logText: rawLog };
    }
    const mdText = WC.w10RenderGateReportMarkdown(report);
    if (typeof mdText !== 'string' || !mdText) return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W10 Markdown 渲染失败', reasonCodes: ['gate-markdown'], logText: rawLog };
    let reportRef; let mdRef;
    try {
      reportRef = ctx.writeArtifact({ alias: 'w10-report', kind: 'w10-report', ref: 'artifacts/gate/w10-gate-report.redacted.json', text: reportText });
      mdRef = ctx.writeArtifact({ alias: 'w10-markdown', kind: 'w10-markdown', ref: 'artifacts/gate/w10-gate-report.redacted.md', text: mdText });
    } catch (error) { return { status: 'error', exitCode: exitCodeSafe(child.exitCode), transient: false, diagnosis: 'W10 报告归档写入失败', reasonCodes: ['gate-artifact-write'], logText: rawLog }; }
    const status = child.exitCode === 0 ? 'passed' : (child.exitCode === 10 ? 'warning' : (child.exitCode === 20 ? 'blocked' : 'insufficient'));
    const labels = { pass: '通过', warn: '警告', blocked: '阻断', insufficient: '证据不足' };
    const outputs = outputShapeSafe({
      gateDecision: report.decision, gateExitCode: report.exitCode, findingCount: report.findings.length,
      targetCommit: report.targetCommit, policyId: report.policy.policyId,
      gateMode: report.mode, evaluationClockOverride: Boolean(preflight.effective.gateNow)
    });
    return {
      status: status, exitCode: child.exitCode, transient: false,
      diagnosis: 'W10 门禁结论：' + labels[report.decision] + '（发现 ' + report.findings.length + ' 条）',
      reasonCodes: ['w10-' + report.decision], outputs: outputs, source: 'executed', attemptKind: 'process',
      evidenceRefs: evidenceRefs.concat([reportRef, mdRef]),
      logText: 'W10 gate exit=' + child.exitCode + ' decision=' + report.decision + ' findings=' + report.findings.length + '\n' + (child.stderr || '')
    };
  } finally {
    ctx.cleanupTempDir(tmpDir);
  }
}

function readEvidenceFromUpstream(ctx) {
  const tasks = ctx.getAllTasks();
  function latestByType(type) { const arr = tasks.filter((t) => t.type === type && SEMANTIC.has(t.status)); return arr.length ? arr[arr.length - 1] : null; }
  function parseFromTask(task, kind, parser) {
    const art = findTaskArtifact(ctx, task, kind);
    if (!art) return null;
    const parsed = parser(art.text);
    if (!parsed.ok) throw new Error('archive-evidence-invalid');
    return parsed;
  }
  const localTask = latestByType('project-local-checks');
  const w09Task = latestByType('w09-patrol');
  const gateTask = latestByType('w10-gate');
  let localSummary = null; let localSummaryRaw = null; let w09Report = null; let w10Report = null;
  if (localTask) {
    const art = findTaskArtifact(ctx, localTask, 'local-summary');
    if (art) {
      const parsed = WC.parseW08LocalChecksSummaryText(art.text);
      if (!parsed.ok) throw new Error('archive-evidence-invalid');
      localSummary = parsed.summary;
      try { localSummaryRaw = JSON.parse(art.text); } catch (error) { throw new Error('archive-evidence-invalid'); }
      if (!localSummaryRaw || typeof localSummaryRaw !== 'object' || Array.isArray(localSummaryRaw)) throw new Error('archive-evidence-invalid');
    }
  }
  if (w09Task) w09Report = parseFromTask(w09Task, 'w09-report', (t) => WC.parseW09DailyReportText(t)).report;
  if (gateTask) w10Report = parseFromTask(gateTask, 'w10-report', (t) => WC.parseW10GateReportText(t)).report;
  return { localTask, w09Task, gateTask, localSummary, localSummaryRaw, w09Report, w10Report };
}

async function handleArchive(ctx, task, preflight) {
  const drift = await checkGitDrift(ctx);
  if (drift) return { status: 'error', exitCode: null, transient: false, diagnosis: 'Git 状态漂移（' + drift + '）；拒绝生成归档/拒绝可交付', reasonCodes: ['git-state-drift'], logText: 'Git 漂移拒绝归档：' + drift + '\n' };
  const info = readEvidenceFromUpstream(ctx);
  const upstreamTasks = ctx.getAllTasks().filter((t) => t.id !== task.id && t.type !== 'delivery-checklist' && t.type !== 'redacted-archive' && SEMANTIC.has(t.status));
  if (!upstreamTasks.length) return { status: 'error', exitCode: null, transient: false, diagnosis: '归档缺少已完成上游任务', reasonCodes: ['archive-upstream-missing'] };
  const gateTask = info.gateTask;
  const gateDecision = gateTask && gateTask.outputs ? gateTask.outputs.gateDecision : null;
  const gateExitCode = gateTask && gateTask.outputs ? gateTask.outputs.gateExitCode : null;
  const g = info.w10Report;
  const missingRequiredUpstream = !info.localTask || !info.w09Task || !info.gateTask || !g;
  const planTypes = new Set(((preflight.plan && preflight.plan.tasks) || []).map((t) => t.type));
  const missingPlanStages = ['project-local-checks', 'w09-patrol', 'w10-gate', 'redacted-archive', 'delivery-checklist'].some((type) => !planTypes.has(type));
  const clockOverride = Boolean(preflight.effective.gateNow);
  let decision = 'pass';
  if (upstreamTasks.some((t) => t.status === 'check-failed' || t.status === 'blocked') || gateDecision === 'blocked' || ctx.git.dirty === true) decision = 'blocked';
  else if (upstreamTasks.some((t) => t.status === 'insufficient') || gateDecision === 'insufficient' || missingRequiredUpstream || missingPlanStages || !gateDecision || gateDecision !== 'pass' && gateDecision !== 'warn' || (g && g.mode !== 'merge') || clockOverride || preflight.effective.gateMode === 'precheck') decision = 'insufficient';
  else if (upstreamTasks.some((t) => t.status === 'warning') || gateDecision === 'warn') decision = 'warn';
  else if (gateDecision === 'pass' && upstreamTasks.every((t) => t.status === 'passed')) decision = 'pass';
  else decision = 'insufficient';
  const archiveGit = { head: ctx.git.head, dirty: ctx.git.dirty === true };
  if (typeof ctx.git.digest === 'string') archiveGit.digest = ctx.git.digest;
  const archive = {
    format: W11.W11_ARCHIVE_FORMAT, formatVersion: W11.W11_ARCHIVE_VERSION, rulesVersion: W11.W11_RULES_VERSION, syntheticDemo: false,
    generatedAt: nowIso(), runId: ctx.runId, pipelineId: ctx.pipelineId,
    configFingerprint: preflight.configFingerprint, planFingerprint: preflight.planFingerprint,
    git: archiveGit,
    summary: {
      taskCount: upstreamTasks.length, decision: decision, gateDecision: gateDecision,
      gateExitCode: gateExitCode, checklistStatus: null, deliveryReady: false
    },
    tasks: upstreamTasks.map((t) => ({ id: t.id, type: t.type, status: t.status, exitCode: t.exitCode, durationMs: t.durationMs, retryCount: t.retryCount, restored: t.restored === true, reasonCodes: t.reasonCodes.slice() })),
    evidence: { localSummary: info.localSummaryRaw, w09Report: info.w09Report, w10Report: info.w10Report },
    evidenceFingerprint: '0'.repeat(64),
    limitations: W11.W11_LIMITATIONS.slice(),
    archiveFingerprint: '0'.repeat(64)
  };
  const finalized = W11.w11FinalizeArchive(archive);
  const checked = W11.w11ValidateArchive(finalized);
  if (!checked.ok) return { status: 'error', exitCode: null, transient: false, diagnosis: '归档回读校验失败', reasonCodes: ['archive-invalid'] };
  const json = W11.w11SerializeArchiveJson(finalized);
  if (!json) return { status: 'error', exitCode: null, transient: false, diagnosis: '归档序列化失败', reasonCodes: ['archive-serialize'] };
  let ref;
  try { ref = ctx.writeArtifact({ alias: 'archive', kind: 'archive', ref: 'artifacts/archive/w11-archive.redacted.json', text: json }); } catch (error) { return { status: 'error', exitCode: null, transient: false, diagnosis: '归档文件写入失败', reasonCodes: ['archive-write'] }; }
  const outputs = outputShapeSafe({ archiveFormat: W11.W11_ARCHIVE_VERSION, decision: decision, taskCount: upstreamTasks.length, gateDecision: gateDecision });
  return {
    status: 'passed', exitCode: null, transient: false, diagnosis: '脱敏归档快照已生成（只读证据，不是审批）',
    reasonCodes: [], outputs: outputs, source: 'internal', attemptKind: 'internal',
    evidenceRefs: [ref], logText: '归档生成：任务 ' + upstreamTasks.length + '，结论 ' + decision + '，证据指纹 ' + ref.sha256.slice(0, 12)
  };
}

async function handleChecklist(ctx, task, preflight) {
  const drift = await checkGitDrift(ctx);
  if (drift) return { status: 'error', exitCode: null, transient: false, diagnosis: 'Git 状态漂移（' + drift + '）；拒绝生成交付清单/拒绝可交付', reasonCodes: ['git-state-drift'], logText: 'Git 漂移拒绝清单：' + drift + '\n' };
  const info = readEvidenceFromUpstream(ctx);
  const archiveTask = ctx.findUpstreamByType('redacted-archive');
  const archiveArt = findTaskArtifact(ctx, archiveTask, 'archive');
  let archive = null;
  if (archiveArt) {
    const parsed = W11.w11ValidateArchive(JSON.parse(archiveArt.text));
    if (!parsed.ok) return { status: 'error', exitCode: null, transient: false, diagnosis: '归档快照回读校验失败', reasonCodes: ['checklist-archive-invalid'] };
    archive = parsed.archive;
    if (archive.runId !== ctx.runId || archive.pipelineId !== ctx.pipelineId) return { status: 'error', exitCode: null, transient: false, diagnosis: '归档 runId/流水线与当前运行不一致（拒绝交付）', reasonCodes: ['checklist-archive-runid-mismatch'] };
  }
  const items = [];
  // 1) 四组本地检查
  const localTask = info.localTask;
  const ls = info.localSummary;
  let localStatus = 'missing'; let localDetail = '未提供本地检查摘要；不得视为通过。';
  if (localTask && ls) {
    const failed = Array.isArray(localTask.outputs.failedSuites) ? localTask.outputs.failedSuites : [];
    const missing = Array.isArray(localTask.outputs.missingSuites) ? localTask.outputs.missingSuites : WC.W08_SUITE_NAMES.filter((s) => !ls.suites[s] || ls.suites[s].declared !== true || ls.suites[s].resultPresent !== true);
    const dirty = localTask.outputs.dirty === true || ls.checkout.dirty === true || (ls.finalCheckout && ls.finalCheckout.dirty === true);
    const scopeText = missing.length ? '缺少四组：' + missing.join('、') + '，不能冒充全项目齐备' : '四组齐备';
    if (localTask.status === 'check-failed' || failed.length > 0 || localTask.status === 'error' || localTask.status === 'timed-out' || localTask.status === 'canceled' || localTask.status === 'skipped') { localStatus = 'failed'; localDetail = '本地检查失败：' + (failed.join('、') || localTask.status) + '；' + scopeText; }
    else if (localTask.status === 'insufficient' || missing.length > 0) { localStatus = 'missing'; localDetail = '实际检查范围：' + (Array.isArray(localTask.outputs.suites) ? localTask.outputs.suites.join('、') : Object.keys(ls.suites).filter((s) => ls.suites[s] && ls.suites[s].declared).join('、')) + '；' + scopeText + (dirty ? '；工作树脏' : '') + '；项目检查原件仅留在工作树外显式父目录（回执不记录路径）'; }
    else if (localTask.status === 'warning' || dirty) { localStatus = 'warning'; localDetail = '本地检查通过但工作树脏，需干净提交复验；' + scopeText; }
    else if (localTask.status === 'passed') { localStatus = 'passed'; localDetail = '四组本地检查真实通过；' + scopeText; }
  }
  items.push({ id: 'four-local-suites', title: '四组项目本地检查齐备且通过', status: localStatus, required: true, detail: localDetail, evidenceRefs: localTask ? ['local-summary'] : [] });
  // 2) W09 巡检
  const w09Task = info.w09Task; const w9 = info.w09Report;
  let w09Status = 'missing'; let w09Detail = '未提供 W09 真实巡检证据；不得视为通过。';
  if (w09Task && w9) {
    const map = { 'passed': 'passed', 'warning': 'warning', 'insufficient': 'missing', 'check-failed': 'failed', 'blocked': 'failed', 'error': 'failed', 'timed-out': 'failed', 'canceled': 'failed', 'skipped': 'failed' };
    w09Status = map[w09Task.status] || 'missing';
    w09Detail = 'W09 日 ' + w9.day + '；基线 ' + w9.baseline.status + '；告警 ' + w9.alerts.length + '（待跟进 ' + w9.followUpAlerts.length + '）；复验 ' + w9.retestsOnDay.length + '；真实执行=' + (w9.synthetic === false) + '；任务状态=' + w09Task.status;
  }
  items.push({ id: 'w09-patrol', title: 'W09 真实 W07 白名单巡检与目标主轮次', status: w09Status, required: true, detail: w09Detail, evidenceRefs: w09Task ? ['w09-report', 'w09-state'] : [] });
  // 3) W10 门禁
  const gateTask = info.gateTask; const g = info.w10Report;
  let gateStatus = 'missing'; let gateDetail = '未形成可回读 W10 门禁报告；不得视为通过。';
  if (gateTask && g) {
    const map = { pass: 'passed', warn: 'warning', blocked: 'failed', insufficient: 'missing' };
    gateStatus = map[g.decision] || 'failed';
    gateDetail = 'W10 决策 ' + g.decision + '（退出码 ' + g.exitCode + '）；目标 ' + g.targetCommit + '；发现 ' + g.findings.length + ' 条；策略 ' + g.policy.policyId + '；本地建议，非合并权限';
  }
  items.push({ id: 'w10-gate', title: 'W10 门禁结论有效且回读一致', status: gateStatus, required: true, detail: gateDetail, evidenceRefs: gateTask ? ['w10-report'] : [] });
  // 3b) merge 模式门禁（precheck 不得作为可交付门禁）
  let mergeStatus = 'missing'; let mergeDetail = '未形成有效 merge 模式门禁；不得视为可交付。';
  if (g) {
    if (g.mode !== 'merge') { mergeStatus = 'missing'; mergeDetail = '当前为 ' + g.mode + ' 预检/非 merge 模式，仅用于开发预检，不能作为合并前门禁或冒充可交付；必须使用 merge 模式在干净完整提交上重评'; }
    else { mergeStatus = 'passed'; mergeDetail = '使用 merge 模式门禁评估（目标 ' + g.targetCommit + '，决策 ' + g.decision + '）'; }
  }
  items.push({ id: 'w10-merge-mode', title: '使用 merge 模式有效门禁（precheck 预检不得冒充可交付）', status: mergeStatus, required: true, detail: mergeDetail, evidenceRefs: gateTask ? ['w10-report'] : [] });
  // 3c) 当前时钟评估（显式 --now 人工覆盖不得冒充当前可交付）
  const clockOverride = Boolean(preflight.effective.gateNow);
  items.push({
    id: 'evaluation-clock',
    title: '使用当前时钟评估（人工 --now 覆盖不代表当前可交付）',
    status: clockOverride ? 'failed' : 'passed', required: true,
    detail: clockOverride ? '显式 --now 人工时钟评估仅用于复验/受控分析，不代表当前可交付；请移除 --now 并在当前时钟重新评估' : ('未使用 --now 覆盖（门禁评估时刻 ' + (g ? g.evaluatedAt : '无') + '）'),
    evidenceRefs: g ? ['w10-report'] : []
  });
  // 4) 执行完整性
  const execProblems = ctx.getAllTasks().filter((t) => t.id !== task.id && ['error', 'timed-out', 'canceled', 'skipped'].includes(t.status));
  const execStatus = execProblems.length ? 'failed' : 'passed';
  items.push({ id: 'execution-complete', title: '计划任务执行完整（无执行错误/超时/取消/依赖跳过）', status: execStatus, required: true, detail: execProblems.length ? '存在未完成/错误任务：' + execProblems.map((t) => t.id + '=' + t.status).join('、') : '所有执行阶段均到达终态语义结论', evidenceRefs: [] });
  // 5) 证据完整性/隔离
  const archiveValid = Boolean(archive && archiveTask && archiveTask.status === 'passed' && archive.runId === ctx.runId && archive.pipelineId === ctx.pipelineId);
  items.push({ id: 'evidence-integrity', title: '脱敏归档与内嵌证据回读校验一致', status: archiveValid ? 'passed' : 'missing', required: true, detail: archiveValid ? '归档快照、W09/W10/本地摘要回读校验通过且 runId/流水线一致；真实与合成演示严格隔离' : (archive ? '归档 runId/流水线与当前运行不一致或归档任务未通过' : '缺少已校验脱敏归档'), evidenceRefs: archiveValid ? ['archive'] : [] });
  // 6) 工作树干净
  items.push({ id: 'clean-checkout', title: '目标完整提交干净（脏树不得声称可交付）', status: ctx.git.dirty ? 'failed' : 'passed', required: true, detail: ctx.git.dirty ? '工作树脏：W10 应诚实阻断，需在干净完整提交上复验' : '工作树干净；目标提交 ' + ctx.git.head, evidenceRefs: [] });
  // 7) 本地建议
  items.push({ id: 'local-advice-only', title: '仅本地建议，不是合并/发布/审批权限', status: 'info', required: false, detail: '回执与清单不授予合并、发布或审批权限，也不能替代最终提交上的完整本地检查', evidenceRefs: [] });
  let checklistStatus;
  const requiredProblems = items.some((it) => it.required && (it.status === 'failed' || it.status === 'missing'));
  if (requiredProblems) checklistStatus = 'not-ready';
  else if (items.some((it) => it.status === 'warning' || it.status === 'failed')) checklistStatus = 'warning';
  else checklistStatus = 'ready';
  const checklist = W11.w11FinalizeChecklist({
    format: W11.W11_CHECKLIST_FORMAT, formatVersion: W11.W11_CHECKLIST_VERSION,
    generatedAt: nowIso(), runId: ctx.runId, pipelineId: ctx.pipelineId,
    status: checklistStatus, deliveryReady: false, summary: {}, items: items,
    limitations: ['本地交付检查清单不是合并/发布权限；缺证、失败、脏树、执行错误、precheck 预检或人工 --now 时钟覆盖不会显示为可交付。', '真实 synthetic 组不代表四组项目检查齐备；完整四组需显式导入或分别执行；恢复时仅复用仍有效的原始检查/巡检，门禁/归档/清单每次重跑。'],
    checklistFingerprint: '0'.repeat(64)
  });
  const checked = W11.w11ValidateChecklist(checklist);
  if (!checked.ok) return { status: 'error', exitCode: null, transient: false, diagnosis: '交付清单回读校验失败', reasonCodes: ['checklist-invalid'] };
  const json = W11.w11SerializeChecklistJson(checklist);
  const md = W11.w11RenderChecklistMarkdown(checklist);
  if (!json || !md) return { status: 'error', exitCode: null, transient: false, diagnosis: '交付清单序列化失败', reasonCodes: ['checklist-serialize'] };
  let jsonRef; let mdRef;
  try {
    jsonRef = ctx.writeArtifact({ alias: 'checklist', kind: 'checklist', ref: 'artifacts/checklist/w11-delivery-checklist.json', text: json });
    mdRef = ctx.writeArtifact({ alias: 'checklist-md', kind: 'checklist-markdown', ref: 'artifacts/checklist/w11-delivery-checklist.md', text: md });
  } catch (error) { return { status: 'error', exitCode: null, transient: false, diagnosis: '交付清单文件写入失败', reasonCodes: ['checklist-write'] }; }
  return {
    status: 'passed', exitCode: null, transient: false, diagnosis: '交付检查清单已生成（状态 ' + checklist.status + '；可交付 ' + (checklist.deliveryReady ? '是' : '否') + '）',
    reasonCodes: [], outputs: outputShapeSafe({ checklistStatus: checklist.status, deliveryReady: checklist.deliveryReady }),
    source: 'internal', attemptKind: 'internal', evidenceRefs: [jsonRef, mdRef],
    logText: '交付清单生成：' + checklist.status + '；条目 ' + checklist.items.length + '；可交付=' + checklist.deliveryReady
  };
}

export function createTaskHandlers(preflight) {
  return {
    'project-local-checks': (ctx, task) => handleLocalChecks(ctx, task, preflight),
    'w09-patrol': (ctx, task) => handleW09Patrol(ctx, task, preflight),
    'w10-gate': (ctx, task) => handleW10Gate(ctx, task, preflight),
    'redacted-archive': (ctx, task) => handleArchive(ctx, task, preflight),
    'delivery-checklist': (ctx, task) => handleChecklist(ctx, task, preflight)
  };
}
