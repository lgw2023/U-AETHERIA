/*
 * W11 流水线引擎：受限 DAG/并发调度、超时/取消/临时错误限次重试、原子检查点、
 * 显式新目录恢复、锁外运行、脱敏事件与统一回执生成。只通过注入的处理器执行白名单任务。
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { loadW11Core } from './w11-core-loader.mjs';
import { failSafe, SafeCliError } from './w06-safe-io.mjs';
import {
  atomicWriteFile, writeNewFile, sanitizeLogText, excerptLog, sha256Text,
  resolveWithin, safeRelativePath, ensureRealDir, ensureDirWithin, readTextFileWithin
} from './w11-process.mjs';
import {
  gitSnapshotForRecord, normalizeGitSnapshot, gitSnapshotsEqual, evaluateResumeGitCompatibility, describeGitDrift
} from './w11-git.mjs';

const { core: WC, w11: W11 } = loadW11Core();
const SEMANTIC = new Set(W11.W11_SEMANTIC_STATUSES);
const TERMINAL = new Set(W11.W11_TERMINAL_STATUSES);
const FORBIDDEN = new Set(['pending', 'queued', 'running']);

export function nowIso() { return new Date().toISOString(); }
function roundMs(n) { return Number(Number(n).toFixed(3)); }
function clone(v) { return JSON.parse(JSON.stringify(v)); }
function without(obj, key) { const o = {}; Object.keys(obj).forEach((k) => { if (k !== key) o[k] = obj[k]; }); return o; }
function randomRunId() {
  const stamp = Date.now().toString(36);
  const rand = crypto.randomBytes(3).toString('hex');
  return 'w11-' + stamp + '-' + rand;
}
function sanitizeField(value, maxLen, fallback) {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'string') return fallback;
  const clean = sanitizeLogText(value, { maxBytes: maxLen * 6 }).replace(/\n+/g, ' ').trim();
  const cut = clean.slice(0, maxLen);
  return W11.w11SafeText(cut, maxLen, false) ? cut : fallback;
}
function sanitizeDiagnosis(value) {
  if (value === null || value === undefined) return null;
  const s = sanitizeField(value, 240, '任务执行异常');
  return s && s.length ? s : '任务执行异常';
}
function sanitizeReasonCodes(list) {
  if (!Array.isArray(list)) return [];
  const out = [];
  for (const item of list) {
    if (typeof item === 'string' && /^[a-z][a-z0-9-]{1,48}$/.test(item) && !out.includes(item)) out.push(item);
    if (out.length >= 8) break;
  }
  return out;
}
function defaultSource(type) { return type === 'redacted-archive' || type === 'delivery-checklist' ? 'internal' : 'executed'; }
function defaultAttemptKind(type, source) {
  if (type === 'redacted-archive' || type === 'delivery-checklist') return 'internal';
  if (source === 'imported') return 'import';
  return 'process';
}
function createTaskState(task) {
  return {
    id: task.id, type: task.type, dependsOn: task.dependsOn.slice(), status: 'pending',
    exitCode: null, durationMs: null, startedAt: null, finishedAt: null,
    source: defaultSource(task.type), attempts: [], retryCount: 0,
    restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null,
    reasonCodes: [], outputs: {}, evidenceRefs: []
  };
}
function checkpointFingerprint(cp) { return W11.w11HashCanonical(without(cp, 'checkpointFingerprint')); }

export function validateCheckpoint(raw) {
  const keys = ['format', 'formatVersion', 'rulesVersion', 'runId', 'pipelineId', 'configFingerprint', 'planFingerprint', 'git', 'inputs', 'pipelineStatus', 'decision', 'exitCode', 'startedAt', 'updatedAt', 'restoredFromRunId', 'maxConcurrency', 'taskCount', 'tasks', 'eventsCount', 'eventsSha256', 'eventsBytes', 'checkpointFingerprint'];
  if (!raw || typeof raw !== 'object' || Array.isArray(raw) || Object.keys(raw).length !== keys.length) return { ok: false, message: '检查点字段无效' };
  for (const k of keys) if (!Object.prototype.hasOwnProperty.call(raw, k)) return { ok: false, message: '检查点字段无效' };
  if (raw.format !== 'u-aetheria-w11-checkpoint' || raw.formatVersion !== '1.0' || raw.rulesVersion !== W11.W11_RULES_VERSION) return { ok: false, message: '检查点格式或版本无效' };
  if (typeof raw.runId !== 'string' || !/^w11-[a-z0-9-]{6,64}$/.test(raw.runId)) return { ok: false, message: '检查点运行标识无效' };
  if (typeof raw.pipelineId !== 'string' || !/^[a-z][a-z0-9-]{0,47}$/.test(raw.pipelineId)) return { ok: false, message: '检查点流水线标识无效' };
  if (!/^[0-9a-f]{64}$/.test(raw.configFingerprint) || !/^[0-9a-f]{64}$/.test(raw.planFingerprint)) return { ok: false, message: '检查点指纹无效' };
  if (!raw.git || typeof raw.git !== 'object' || Array.isArray(raw.git)) return { ok: false, message: '检查点 Git 状态无效' };
  var gitKeys = Object.keys(raw.git);
  if (gitKeys.length < 2 || gitKeys.length > 3 || typeof raw.git.head !== 'string' || !/^[0-9a-f]{40}$/.test(raw.git.head) || typeof raw.git.dirty !== 'boolean') return { ok: false, message: '检查点 Git 状态无效' };
  for (var gk = 0; gk < gitKeys.length; gk += 1) if (['head', 'dirty', 'digest'].indexOf(gitKeys[gk]) === -1) return { ok: false, message: '检查点 Git 状态无效' };
  if (raw.git.digest !== undefined && (typeof raw.git.digest !== 'string' || !/^[0-9a-f]{64}$/.test(raw.git.digest))) return { ok: false, message: '检查点 Git 内容指纹无效' };
  if (!Array.isArray(raw.inputs) || raw.inputs.length > 16) return { ok: false, message: '检查点输入列表无效' };
  for (const inp of raw.inputs) {
    if (!inp || Object.keys(inp).length !== 5 || !/^[a-z][a-z0-9-]{0,31}$/.test(inp.alias) || ['local-summary', 'w09-state', 'policy', 'waivers', 'previous-report'].indexOf(inp.kind) === -1 || !/^[0-9a-f]{64}$/.test(inp.sha256) || !Number.isInteger(inp.bytes) || inp.bytes < 0 || inp.valid !== true) return { ok: false, message: '检查点输入字段无效' };
  }
  if (['running', 'completed', 'failed', 'canceled'].indexOf(raw.pipelineStatus) === -1) return { ok: false, message: '检查点流水线状态无效' };
  if (raw.pipelineStatus === 'running') {
    if (raw.decision !== null || raw.exitCode !== null) return { ok: false, message: '检查点运行中状态不一致' };
  } else {
    if (W11.W11_DECISIONS.indexOf(raw.decision) === -1) return { ok: false, message: '检查点决策无效' };
    if (raw.decision === 'canceled') { if (raw.pipelineStatus !== 'canceled' || (raw.exitCode !== 130 && raw.exitCode !== 143)) return { ok: false, message: '检查点取消状态不一致' }; }
    else if (raw.decision === 'error') { if (raw.pipelineStatus !== 'failed' || raw.exitCode !== 1) return { ok: false, message: '检查点错误状态不一致' }; }
    else if (raw.pipelineStatus !== 'completed' || raw.exitCode !== W11.W11_EXIT_CODES[raw.decision]) return { ok: false, message: '检查点完成状态不一致' };
  }
  if (!/^\d{4}-\d{2}-\d{2}T/.test(raw.startedAt || '') || !/^\d{4}-\d{2}-\d{2}T/.test(raw.updatedAt || '')) return { ok: false, message: '检查点时间无效' };
  if (raw.restoredFromRunId !== null && !/^w11-[a-z0-9-]{6,64}$/.test(raw.restoredFromRunId)) return { ok: false, message: '检查点恢复来源无效' };
  if (!Number.isInteger(raw.maxConcurrency) || raw.maxConcurrency < 1 || raw.maxConcurrency > 4) return { ok: false, message: '检查点并发值无效' };
  if (!Array.isArray(raw.tasks) || raw.taskCount !== raw.tasks.length || raw.taskCount < 1 || raw.taskCount > W11.W11_MAX_TASKS) return { ok: false, message: '检查点任务数量无效' };
  const taskKeys = ['id', 'type', 'dependsOn', 'status', 'exitCode', 'durationMs', 'startedAt', 'finishedAt', 'source', 'attempts', 'retryCount', 'restored', 'restoredFromRunId', 'skipReason', 'diagnosis', 'reasonCodes', 'outputs', 'evidenceRefs'];
  const ids = Object.create(null);
  for (const t of raw.tasks) {
    if (!t || Object.keys(t).length !== taskKeys.length) return { ok: false, message: '检查点任务字段无效' };
    for (const k of taskKeys) if (!Object.prototype.hasOwnProperty.call(t, k)) return { ok: false, message: '检查点任务字段无效' };
    if (!/^[a-z][a-z0-9-]{0,31}$/.test(t.id) || ids[t.id]) return { ok: false, message: '检查点任务标识无效' };
    ids[t.id] = true;
    if (W11.W11_TASK_TYPES.indexOf(t.type) === -1 || W11.W11_TASK_STATUSES.indexOf(t.status) === -1) return { ok: false, message: '检查点任务类型或状态无效' };
    if (t.exitCode !== null && !Number.isInteger(t.exitCode)) return { ok: false, message: '检查点任务退出码无效' };
    if (t.durationMs !== null && (typeof t.durationMs !== 'number' || !Number.isFinite(t.durationMs) || t.durationMs < 0)) return { ok: false, message: '检查点任务耗时无效' };
    if (!Array.isArray(t.dependsOn) || !Array.isArray(t.attempts) || !Array.isArray(t.reasonCodes) || !Array.isArray(t.evidenceRefs)) return { ok: false, message: '检查点任务列表字段无效' };
    if (['executed', 'imported', 'internal', 'demo'].indexOf(t.source) === -1 || t.source === 'demo') return { ok: false, message: '检查点任务来源无效' };
    if (!Number.isInteger(t.retryCount) || t.retryCount < 0 || t.retryCount > 2 || t.retryCount !== Math.max(0, t.attempts.length - 1)) return { ok: false, message: '检查点重试计数无效' };
    if (t.attempts.length > 3 || !W11.w11ValidateSafeJson(t.outputs)) return { ok: false, message: '检查点任务尝试或输出无效' };
    if (typeof t.restored !== 'boolean') return { ok: false, message: '检查点恢复标记无效' };
    if (t.restored && (typeof t.restoredFromRunId !== 'string' || !/^w11-[a-z0-9-]{6,64}$/.test(t.restoredFromRunId))) return { ok: false, message: '检查点恢复任务来源无效' };
    if (!t.restored && t.restoredFromRunId !== null) return { ok: false, message: '检查点恢复来源不一致' };
    for (const ref of t.evidenceRefs) {
      if (!ref || Object.keys(ref).length !== 5 || !/^[a-z0-9][a-z0-9._:-]{0,63}$/.test(ref.alias) || ['local-summary', 'w09-report', 'w09-state', 'w09-markdown', 'w10-report', 'w10-markdown', 'archive', 'checklist', 'checklist-markdown', 'log', 'input'].indexOf(ref.kind) === -1 || !safeRelativePath(ref.ref) || !/^[0-9a-f]{64}$/.test(ref.sha256) || !Number.isInteger(ref.bytes) || ref.bytes < 0) return { ok: false, message: '检查点任务证据引用无效' };
    }
    for (const at of t.attempts) {
      if (!at || typeof at !== 'object' || Array.isArray(at)) return { ok: false, message: '检查点尝试无效' };
      if (!['process', 'import', 'internal', 'restored'].includes(at.kind)) return { ok: false, message: '检查点尝试类型无效' };
      if (W11.W11_TASK_STATUSES.indexOf(at.status) === -1 || FORBIDDEN.has(at.status) && at.status !== 'running') return { ok: false, message: '检查点尝试状态无效' };
      if (!Number.isInteger(at.attempt) || at.attempt < 1) return { ok: false, message: '检查点尝试序号无效' };
      if (at.logAlias !== null && (typeof at.logAlias !== 'string' || !/^[a-z0-9][a-z0-9._-]{0,63}$/.test(at.logAlias) || !/^[0-9a-f]{64}$/.test(at.logSha256) || !Number.isInteger(at.logBytes) || at.logBytes < 0)) return { ok: false, message: '检查点尝试日志无效' };
    }
    for (const dep of t.dependsOn) if (!ids[dep] && !raw.tasks.some((x) => x.id === dep)) return { ok: false, message: '检查点任务依赖无效' };
  }
  for (const t of raw.tasks) for (const dep of t.dependsOn) if (!ids[dep]) return { ok: false, message: '检查点任务依赖不存在' };
  if (!Number.isInteger(raw.eventsCount) || raw.eventsCount < 1 || raw.eventsCount > W11.W11_MAX_EVENT_COUNT) return { ok: false, message: '检查点事件数量无效' };
  if (!/^[0-9a-f]{64}$/.test(raw.eventsSha256) || !Number.isInteger(raw.eventsBytes) || raw.eventsBytes < 1) return { ok: false, message: '检查点事件摘要无效' };
  if (!/^[0-9a-f]{64}$/.test(raw.checkpointFingerprint) || checkpointFingerprint(raw) !== raw.checkpointFingerprint) return { ok: false, message: '检查点指纹不匹配' };
  return { ok: true, checkpoint: raw };
}

function sanitizeOutputs(raw) {
  if (raw === undefined) return { ok: true, outputs: {} };
  if (!W11.w11ValidateSafeJson(raw)) return { ok: false, outputs: {} };
  return { ok: true, outputs: clone(raw) };
}

function makeAttemptRecord(attempt, kind, result, startedAt, finishedAt, durationMs, logInfo) {
  return {
    attempt: attempt, kind: kind, status: result.status, exitCode: result.exitCode === undefined ? null : result.exitCode,
    transient: result.transient === true, durationMs: roundMs(durationMs), startedAt: startedAt, finishedAt: finishedAt,
    diagnosis: result.diagnosis, logAlias: logInfo.alias, logSha256: logInfo.sha256, logBytes: logInfo.bytes, logExcerpt: logInfo.excerpt
  };
}

function validateResultEvidenceRef(ref, runDir) {
  if (!ref || typeof ref !== 'object' || Array.isArray(ref) || Object.keys(ref).length !== 5) return false;
  if (!/^[a-z0-9][a-z0-9._:-]{0,63}$/.test(ref.alias)) return false;
  if (['local-summary', 'w09-report', 'w09-state', 'w09-markdown', 'w10-report', 'w10-markdown', 'archive', 'checklist', 'checklist-markdown', 'input'].indexOf(ref.kind) === -1) return false;
  if (!safeRelativePath(ref.ref) || !/^[0-9a-f]{64}$/.test(ref.sha256) || !Number.isInteger(ref.bytes) || ref.bytes < 0) return false;
  let text;
  try { text = readTextFileWithin(runDir, ref.ref, W11.W11_MAX_RECEIPT_BYTES); } catch (error) { return false; }
  if (Buffer.byteLength(text, 'utf8') !== ref.bytes) return false;
  return sha256Text(text) === ref.sha256;
}

function validateResultEvidenceRefs(refs, runDir) {
  if (refs === undefined) return { ok: true, refs: [] };
  if (!Array.isArray(refs) || refs.length > 10) return { ok: false, refs: [] };
  const out = [];
  const seen = new Set();
  for (const ref of refs) {
    if (!validateResultEvidenceRef(ref, runDir)) return { ok: false, refs: [] };
    if (!seen.has(ref.ref)) { seen.add(ref.ref); out.push(clone(ref)); }
  }
  return { ok: true, refs: out };
}

export async function runPipeline(options) {
  const {
    plan, handlers, outDirReal, inputs = [], git, configFingerprint, runId = randomRunId(),
    control = { aborted: false, signal: null, listeners: new Set(), abort(sig) { if (this.aborted) return; this.aborted = true; this.signal = sig; for (const fn of Array.from(this.listeners)) { try { fn(sig); } catch (e) { /* 已取消 */ } } } },
    progress = null, secrets = [], restored = null, workspaceRoot = null, gitProbe = null
  } = options;
  if (!plan || !plan.planFingerprint) throw new Error('missing-plan');
  if (!outDirReal || !fs.existsSync(outDirReal)) throw new Error('missing-run-dir');
  if (!git || typeof git.head !== 'string' || typeof git.dirty !== 'boolean') throw new Error('missing-git-snapshot');
  const gitRecord = gitSnapshotForRecord(git);
  const runDir = path.resolve(outDirReal);
  ensureRealDir(runDir, 0o700);
  const tmpRoot = path.join(runDir, '.tmp');
  fs.mkdirSync(tmpRoot, { recursive: true, mode: 0o700 });
  async function probeGit(label) {
    if (typeof gitProbe !== 'function') return null;
    let snap;
    try { snap = await gitProbe(); } catch (error) { failSafe(label + '：无法读取当前 Git 完整 SHA/脏状态/内容指纹，拒绝执行与可交付'); }
    let normalized;
    try { normalized = normalizeGitSnapshot(snap); } catch (error) { failSafe(label + '：Git 状态快照无效，拒绝执行与可交付'); }
    const cmp = gitSnapshotsEqual(gitRecord, normalized);
    if (!cmp.ok) failSafe(label + ' Git 状态已漂移（' + describeGitDrift(cmp) + '），拒绝执行与可交付');
    return normalized;
  }
  await probeGit('W11 执行前');
  const startedAt = nowIso();
  const startMs = Date.now();
  const tasks = plan.tasks.map(createTaskState);
  const taskById = Object.create(null);
  const planTaskById = Object.create(null);
  tasks.forEach((t) => { taskById[t.id] = t; });
  plan.tasks.forEach((t) => { planTaskById[t.id] = t; });
  const allSecrets = [runDir, tmpRoot, ...secrets.filter((x) => typeof x === 'string' && x.length > 1)];
  let events = [];
  let restoredFromRunId = null;

  // 恢复：复制已验证旧产物；仅语义完整任务可复用，其余重置重跑
  if (restored) {
    const oldRunDir = path.resolve(restored.oldRunDir);
    const oldCp = restored.checkpoint;
    restoredFromRunId = oldCp.runId;
    const reusableIds = restored.reusableTaskIds ? new Set(restored.reusableTaskIds) : null;
    const reusableTypes = new Set(['project-local-checks', 'w09-patrol']);
    const copyFileVerified = (refPath, sha, bytes) => {
      if (!safeRelativePath(refPath)) failSafe('恢复证据路径无效');
      let text;
      try { text = readTextFileWithin(oldRunDir, refPath, W11.W11_MAX_RECEIPT_BYTES); } catch (error) { failSafe('恢复证据不可安全读取（含符号链接/越界/缺失，拒绝复用）'); }
      const buf = Buffer.from(text, 'utf8');
      if (buf.length !== bytes || crypto.createHash('sha256').update(buf).digest('hex') !== sha) failSafe('恢复证据指纹不匹配（拒绝复用）');
      let dst;
      try { dst = resolveWithin(runDir, refPath); } catch (error) { failSafe('恢复证据目标路径无效（拒绝复用）'); }
      if (fs.existsSync(dst)) {
        const dstStat = fs.lstatSync(dst);
        if (!dstStat.isSymbolicLink() && dstStat.isFile() && dstStat.size === bytes) {
          const existing = readTextFileWithin(runDir, refPath, W11.W11_MAX_RECEIPT_BYTES);
          if (sha256Text(existing) === sha) return;
        }
        failSafe('恢复证据目标冲突（拒绝覆盖）');
      }
      const dirRef = path.posix.dirname(refPath);
      try {
        if (dirRef && dirRef !== '.') ensureDirWithin(runDir, dirRef);
        writeNewFile(dst, text, 0o600);
      } catch (error) { failSafe('恢复证据写入失败（拒绝覆盖）'); }
    };
    for (const oldTask of oldCp.tasks) {
      const task = taskById[oldTask.id];
      if (!task || task.type !== oldTask.type) failSafe('恢复任务与当前计划不一致');
      // 只复用安全且仍有效的原始检查/巡检结果；门禁(W10)/归档/清单等时效敏感阶段必须每次重跑
      if (!reusableTypes.has(oldTask.type)) continue;
      if (reusableIds && !reusableIds.has(oldTask.id)) continue;
      if (!SEMANTIC.has(oldTask.status) || !Array.isArray(oldTask.evidenceRefs)) continue;
      for (const ref of oldTask.evidenceRefs) copyFileVerified(ref.ref, ref.sha256, ref.bytes);
      for (const at of oldTask.attempts) {
        if (at.logAlias !== null) copyFileVerified('logs/' + at.logAlias + '.log', at.logSha256, at.logBytes);
      }
      const restoredTask = clone(oldTask);
      restoredTask.restored = true;
      restoredTask.restoredFromRunId = oldCp.runId;
      restoredTask.retryCount = Math.max(0, restoredTask.attempts.length - 1);
      Object.assign(task, restoredTask);
    }
  }

  let checkpoint = {
    format: 'u-aetheria-w11-checkpoint', formatVersion: '1.0', rulesVersion: W11.W11_RULES_VERSION,
    runId: runId, pipelineId: plan.pipelineId, configFingerprint: configFingerprint,
    planFingerprint: plan.planFingerprint, git: gitSnapshotForRecord(gitRecord),
    inputs: inputs.map((x) => clone(x)), pipelineStatus: 'running', decision: null, exitCode: null,
    startedAt: startedAt, updatedAt: startedAt, restoredFromRunId: restoredFromRunId,
    maxConcurrency: plan.maxConcurrency, taskCount: tasks.length, tasks: tasks,
    eventsCount: 0, eventsSha256: '0'.repeat(64), eventsBytes: 0, checkpointFingerprint: '0'.repeat(64)
  };

  function eventsText() { return events.map((e) => JSON.stringify(e)).join('\n') + (events.length ? '\n' : ''); }
  function persist() {
    const eText = eventsText();
    const eSha = sha256Text(eText);
    const eBytes = Buffer.byteLength(eText, 'utf8');
    checkpoint.updatedAt = nowIso();
    checkpoint.eventsCount = events.length;
    checkpoint.eventsSha256 = eSha;
    checkpoint.eventsBytes = eBytes;
    checkpoint.tasks = tasks;
    checkpoint.checkpointFingerprint = checkpointFingerprint(checkpoint);
    const cpText = JSON.stringify(checkpoint, null, 2) + '\n';
    atomicWriteFile(path.join(runDir, 'events.jsonl'), eText, 0o600);
    atomicWriteFile(path.join(runDir, 'checkpoint.json'), cpText, 0o600);
    // 回读检查点指纹，防止磁盘异常
    const back = JSON.parse(fs.readFileSync(path.join(runDir, 'checkpoint.json'), 'utf8'));
    const v = validateCheckpoint(back);
    if (!v.ok) throw new Error('checkpoint-write-invalid');
  }
  function emit(type, fields = {}) {
    if (events.length >= W11.W11_MAX_EVENT_COUNT) throw new Error('events-limit');
    const ev = {
      seq: events.length + 1, at: nowIso(), runId: runId, type: type,
      taskId: fields.taskId === undefined ? null : fields.taskId,
      attempt: fields.attempt === undefined ? null : fields.attempt,
      status: fields.status === undefined ? null : fields.status,
      exitCode: fields.exitCode === undefined ? null : fields.exitCode,
      durationMs: fields.durationMs === undefined ? null : (fields.durationMs === null ? null : roundMs(fields.durationMs)),
      reason: sanitizeField(fields.reason === undefined ? null : fields.reason, 160, null),
      detail: sanitizeField(fields.detail === undefined ? null : fields.detail, 240, null)
    };
    events.push(ev);
    persist();
    if (typeof progress === 'function') { try { progress(ev); } catch (error) { /* 进度回调失败不影响运行 */ } }
  }

  function makeTaskContext(task, attempt, attemptSignal) {
    let tempCounter = 0;
    const planTask = planTaskById[task.id];
    return {
      task: Object.assign({}, task, { config: planTask ? planTask.config : {}, timeoutMs: planTask ? planTask.timeoutMs : 0, retries: planTask ? planTask.retries : 0 }),
      attempt: attempt, attemptSignal: attemptSignal, signal: attemptSignal,
      runId: runId, pipelineId: plan.pipelineId, git: gitSnapshotForRecord(gitRecord), gitProbe: typeof gitProbe === 'function' ? gitProbe : null,
      runDir: runDir, secrets: allSecrets, control: control,
      getAllTasks: () => tasks,
      getTask: (id) => taskById[id] || null,
      getUpstreamTasks: () => {
        const out = [];
        const seen = new Set();
        const visit = (id) => { if (seen.has(id)) return; seen.add(id); const dep = taskById[id]; if (!dep) return; dep.dependsOn.forEach(visit); if (dep.id !== task.id) out.push(dep); };
        task.dependsOn.forEach(visit);
        return out;
      },
      findUpstreamByType: (type) => {
        const out = [];
        const seen = new Set();
        const visit = (id) => { if (seen.has(id)) return; seen.add(id); const dep = taskById[id]; if (!dep) return; dep.dependsOn.forEach(visit); if (dep.id !== task.id && dep.type === type) out.push(dep); };
        task.dependsOn.forEach(visit);
        return out.length ? out[out.length - 1] : tasks.filter((t) => t.type === type && t.id !== task.id && SEMANTIC.has(t.status)).slice(-1)[0] || null;
      },
      createTempDir: (label) => {
        tempCounter += 1;
        const safeLabel = String(label || 'tmp').replace(/[^a-z0-9-]/gi, '').toLowerCase().slice(0, 16) || 'tmp';
        const dir = path.join(tmpRoot, safeLabel + '-' + attempt + '-' + tempCounter);
        fs.mkdirSync(dir, { mode: 0o700 });
        return dir;
      },
      cleanupTempDir: (dir) => {
        if (typeof dir !== 'string') return;
        const resolved = path.resolve(dir);
        if (resolved === tmpRoot || !resolved.startsWith(tmpRoot + path.sep)) return;
        try { fs.rmSync(resolved, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
      },
      writeArtifact: (spec) => {
        if (!spec || typeof spec !== 'object') throw new Error('artifact-invalid');
        if (!/^[a-z0-9][a-z0-9._:-]{0,63}$/.test(spec.alias || '')) throw new Error('artifact-alias');
        if (['local-summary', 'w09-report', 'w09-state', 'w09-markdown', 'w10-report', 'w10-markdown', 'archive', 'checklist', 'checklist-markdown', 'input'].indexOf(spec.kind) === -1) throw new Error('artifact-kind');
        if (typeof spec.ref !== 'string' || !/^(?:artifacts|inputs)\/[A-Za-z0-9._\/-]+$/.test(spec.ref) || spec.ref.includes('..') || spec.ref.includes('//')) throw new Error('artifact-ref');
        if (typeof spec.text !== 'string' || Buffer.byteLength(spec.text, 'utf8') > W11.W11_MAX_RECEIPT_BYTES) throw new Error('artifact-size');
        const full = resolveWithin(runDir, spec.ref);
        const dirRef = path.posix.dirname(spec.ref);
        if (dirRef && dirRef !== '.') ensureDirWithin(runDir, dirRef);
        let info;
        try { info = writeNewFile(full, spec.text, 0o600); } catch (error) { throw new Error('artifact-write'); }
        if (readTextFileWithin(runDir, spec.ref, W11.W11_MAX_RECEIPT_BYTES) !== spec.text) throw new Error('artifact-readback');
        return { alias: spec.alias, kind: spec.kind, ref: spec.ref, sha256: info.sha256, bytes: info.bytes };
      },
      readArtifact: (ref, maxBytes = W11.W11_MAX_RECEIPT_BYTES) => {
        try { return readTextFileWithin(runDir, ref, maxBytes); } catch (error) { throw new Error('artifact-read'); }
      }
    };
  }

  async function executeAttempt(task, attemptNum) {
    const handler = handlers[task.type];
    const planTask = planTaskById[task.id] || { timeoutMs: 1000, retries: 0, config: {} };
    const startMsAttempt = Date.now();
    const startedAtAttempt = new Date(startMsAttempt).toISOString();
    let result;
    let localTimedOut = false;
    let localCanceled = control.aborted;
    const controller = new AbortController();
    const onGlobalAbort = () => { localCanceled = true; try { controller.abort('cancel'); } catch (e) { /* 已取消 */ } };
    control.listeners.add(onGlobalAbort);
    if (control.aborted) onGlobalAbort();
    const timer = setTimeout(() => { localTimedOut = true; try { controller.abort('timeout'); } catch (e) { /* 已超时 */ } }, planTask.timeoutMs);
    try {
      if (typeof handler !== 'function') {
        result = { status: 'error', exitCode: null, transient: false, diagnosis: '未配置白名单任务处理器', reasonCodes: ['handler-missing'] };
      } else {
        const ctx = makeTaskContext(task, attemptNum, controller.signal);
        const handlerPromise = Promise.resolve().then(() => handler(ctx, ctx.task));
        const abortPromise = new Promise((resolve) => {
          if (controller.signal.aborted) resolve({ aborted: true });
          else controller.signal.addEventListener('abort', () => resolve({ aborted: true }), { once: true });
        });
        const raced = await Promise.race([
          handlerPromise.then((value) => ({ done: true, value: value }), (error) => ({ done: true, error: error })),
          abortPromise
        ]);
        if (raced && raced.aborted) {
          const settled = await Promise.race([
            handlerPromise.then((value) => ({ ok: true, value: value }), (error) => ({ ok: false, error: error })),
            new Promise((resolve) => setTimeout(() => resolve({ ok: false, timeout: true }), 1500))
          ]);
          const settledLog = settled && settled.ok && settled.value && typeof settled.value.logText === 'string' ? settled.value.logText : '';
          if (localTimedOut) result = { status: 'timed-out', exitCode: null, transient: true, diagnosis: '任务执行超时（子进程树已终止）', reasonCodes: ['task-timeout'], logText: settledLog };
          else result = { status: 'canceled', exitCode: null, transient: false, diagnosis: '任务已被信号取消（子进程树已终止）', reasonCodes: ['task-canceled'], logText: settledLog };
        } else if (raced && raced.error) {
          const errText = raced.error && (raced.error.message || raced.error.code) ? String(raced.error.message || raced.error.code) : 'handler-error';
          result = { status: 'error', exitCode: null, transient: raced.error && raced.error.transient === true, diagnosis: '任务处理器异常（已脱敏）', reasonCodes: ['handler-error'], logText: sanitizeLogText('handler-error: ' + errText, { secrets: allSecrets, maxBytes: 4096 }) };
        } else {
          result = (raced && raced.value) || { status: 'error', exitCode: null, transient: false, diagnosis: '任务处理器未返回结果', reasonCodes: ['handler-empty'] };
          if (localTimedOut) result = { status: 'timed-out', exitCode: null, transient: true, diagnosis: '任务执行超时（子进程树已终止）', reasonCodes: ['task-timeout'], logText: result.logText || '' };
          else if (localCanceled) result = { status: 'canceled', exitCode: null, transient: false, diagnosis: '任务已被信号取消（子进程树已终止）', reasonCodes: ['task-canceled'], logText: result.logText || '' };
        }
      }
    } catch (error) {
      const errText = error && (error.message || error.code) ? String(error.message || error.code) : 'handler-exception';
      result = { status: 'error', exitCode: null, transient: error && error.transient === true, diagnosis: '任务执行异常（已脱敏）', reasonCodes: ['handler-exception'], logText: sanitizeLogText('handler-exception: ' + errText, { secrets: allSecrets, maxBytes: 4096 }) };
    } finally {
      clearTimeout(timer);
      control.listeners.delete(onGlobalAbort);
    }
    const endMsAttempt = Date.now();
    const finishedAtAttempt = new Date(endMsAttempt).toISOString();
    let status = (result && typeof result.status === 'string' && W11.W11_TASK_STATUSES.includes(result.status) && !['pending', 'queued', 'running', 'skipped'].includes(result.status)) ? result.status : 'error';
    if (control.aborted && status !== 'timed-out') status = 'canceled';
    let exitCode = Number.isInteger(result.exitCode) && result.exitCode >= -32768 && result.exitCode <= 32767 ? result.exitCode : null;
    let diagnosis = result.diagnosis === undefined ? null : sanitizeDiagnosis(result.diagnosis);
    let reasonCodes = sanitizeReasonCodes(result.reasonCodes);
    let source = ['executed', 'imported', 'internal'].includes(result.source) ? result.source : defaultSource(task.type);
    let attemptKind = ['process', 'import', 'internal', 'restored'].includes(result.attemptKind) ? result.attemptKind : defaultAttemptKind(task.type, source);
    const outCheck = sanitizeOutputs(result.outputs);
    if (!outCheck.ok) { status = 'error'; exitCode = null; diagnosis = '任务输出字段无效（已拒绝）'; reasonCodes = sanitizeReasonCodes(['output-invalid']); }
    const refCheck = validateResultEvidenceRefs(result.evidenceRefs, runDir);
    if (!refCheck.ok) { status = 'error'; exitCode = null; diagnosis = '任务证据引用无效（已拒绝）'; reasonCodes = sanitizeReasonCodes(['evidence-invalid']); }
    // 生成脱敏日志（内容/摘录均安全，原始日志不落盘）
    const logAlias = (task.id + '-attempt-' + attemptNum).replace(/[^a-z0-9._-]/g, '-').slice(0, 60);
    const header = 'W11 task=' + task.id + ' type=' + task.type + ' attempt=' + attemptNum + ' status=' + status + ' exit=' + (exitCode === null ? '-' : exitCode) + ' diagnosis=' + (diagnosis || '-') + '\n';
    const rawLog = header + (typeof result.logText === 'string' ? result.logText : '');
    let logContent = sanitizeLogText(rawLog, { secrets: allSecrets, maxBytes: W11.W11_MAX_LOG_BYTES });
    if (!logContent) logContent = 'W11 task=' + task.id + ' 状态=' + status + '（无额外日志）';
    logContent = sanitizeLogText(logContent, { secrets: allSecrets, maxBytes: W11.W11_MAX_LOG_BYTES });
    const logDir = path.join(runDir, 'logs');
    fs.mkdirSync(logDir, { recursive: true, mode: 0o700 });
    let logInfoWrite;
    try { logInfoWrite = writeNewFile(path.join(logDir, logAlias + '.log'), logContent, 0o600); } catch (error) { throw new Error('log-write'); }
    let excerpt = excerptLog(logContent, 1200);
    excerpt = sanitizeLogText(excerpt, { secrets: allSecrets, maxBytes: 1200 * 4 }) || '（无额外输出；仅记录状态摘要）';
    if (!W11.w11SafeText(excerpt, 1200, true)) excerpt = '（日志摘录已脱敏）';
    const logInfo = { alias: logAlias, sha256: logInfoWrite.sha256, bytes: logInfoWrite.bytes, excerpt: excerpt };
    const logRef = { alias: logAlias, kind: 'log', ref: 'logs/' + logAlias + '.log', sha256: logInfoWrite.sha256, bytes: logInfoWrite.bytes };
    const safeResult = { status: status, exitCode: exitCode, transient: result.transient === true && status !== 'canceled', diagnosis: diagnosis, reasonCodes: reasonCodes, outputs: outCheck.outputs, source: source, attemptKind: attemptKind };
    const attemptRec = makeAttemptRecord(attemptNum, attemptKind, safeResult, startedAtAttempt, finishedAtAttempt, endMsAttempt - startMsAttempt, logInfo);
    const mergedRefs = [];
    const seenRef = new Set();
    for (const ref of refCheck.refs.concat([logRef])) {
      if (!seenRef.has(ref.ref)) { seenRef.add(ref.ref); mergedRefs.push(ref); }
    }
    return { attemptRec: attemptRec, refs: mergedRefs, result: safeResult, evidenceRefs: refCheck.refs, logRef: logRef };
  }

  async function runTask(task) {
    const planTask = planTaskById[task.id] || { retries: 0, timeoutMs: 1000, config: {} };
    task.status = 'running';
    task.startedAt = nowIso();
    task.finishedAt = null;
    task.durationMs = null;
    task.diagnosis = null;
    task.reasonCodes = [];
    task.skipReason = null;
    const startMsTask = Date.now();
    let attemptNumber = task.attempts.length;
    let finalRes = null;
    while (true) {
      attemptNumber += 1;
      emit('task-started', { taskId: task.id, attempt: attemptNumber, status: 'running', exitCode: null, durationMs: null, detail: null });
      const executed = await executeAttempt(task, attemptNumber);
      task.attempts.push(executed.attemptRec);
      task.retryCount = Math.max(0, task.attempts.length - 1);
      task.evidenceRefs = executed.refs.slice();
      task.source = executed.result.source;
      task.outputs = executed.result.outputs;
      task.exitCode = executed.result.exitCode;
      task.diagnosis = executed.result.diagnosis;
      task.reasonCodes = executed.result.reasonCodes;
      const canRetry = executed.result.transient === true && task.attempts.length <= planTask.retries && !control.aborted;
      if (canRetry) {
        emit('task-attempt-failed', { taskId: task.id, attempt: attemptNumber, status: executed.result.status, exitCode: executed.result.exitCode, durationMs: executed.attemptRec.durationMs, reason: 'transient-' + executed.result.status, detail: executed.result.diagnosis });
        emit('task-retry', { taskId: task.id, attempt: attemptNumber + 1, status: 'queued', exitCode: null, durationMs: null, reason: 'retry-transient-error', detail: '仅临时错误在限次内重试；首次失败已保留' });
        continue;
      }
      finalRes = executed.result;
      break;
    }
    const finishedAt = nowIso();
    const duration = roundMs(Date.now() - startMsTask);
    task.status = finalRes.status;
    task.exitCode = finalRes.exitCode;
    task.durationMs = duration;
    task.finishedAt = finishedAt;
    task.diagnosis = finalRes.diagnosis;
    task.reasonCodes = finalRes.reasonCodes;
    task.outputs = finalRes.outputs;
    task.source = finalRes.source;
    emit('task-finished', {
      taskId: task.id, attempt: task.attempts.length, status: task.status, exitCode: task.exitCode,
      durationMs: duration, reason: task.reasonCodes[0] || null,
      detail: task.status === 'timed-out' || task.status === 'error' || task.status === 'canceled' ? task.diagnosis : (task.diagnosis || null)
    });
    return task;
  }

  function markSkipped(task, reason) {
    task.status = 'skipped';
    task.skipReason = sanitizeField(reason, 160, 'dependency-unavailable');
    task.diagnosis = null;
    task.reasonCodes = [];
    task.outputs = {};
    task.evidenceRefs = [];
    task.exitCode = null;
    task.durationMs = null;
    task.startedAt = null;
    task.finishedAt = null;
    emit('task-skipped', { taskId: task.id, attempt: null, status: 'skipped', exitCode: null, durationMs: null, reason: task.skipReason, detail: '依赖未满足或运行已取消，未执行' });
  }

  // 开始事件
  emit('run-started', { status: 'running', exitCode: null, durationMs: null, reason: null, detail: restored ? '从已验证检查点恢复到新目录' : '流水线开始（前台有界、离线本地）' });
  for (const task of tasks) {
    if (task.restored) {
      emit('task-restored', { taskId: task.id, attempt: null, status: task.status, exitCode: task.exitCode, durationMs: task.durationMs, reason: null, detail: '旧运行证据指纹与回读校验通过，复用至新目录' });
    }
  }

  // DAG 调度（有限并发；默认 1 串行）
  const active = new Map();
  const orderIndex = Object.create(null);
  plan.topologicalOrder.forEach((id, idx) => { orderIndex[id] = idx; });
  while (true) {
    // 解析可跳过任务
    let progressed = true;
    while (progressed) {
      progressed = false;
      for (const task of tasks) {
        if (task.status !== 'pending') continue;
        if (control.aborted) {
          markSkipped(task, 'run-canceled');
          progressed = true;
          continue;
        }
        const deps = task.dependsOn.map((id) => taskById[id]);
        const bad = deps.find((dep) => dep && TERMINAL.has(dep.status) && !SEMANTIC.has(dep.status));
        if (bad) {
          markSkipped(task, 'dependency-' + bad.id + '-' + bad.status);
          progressed = true;
        }
      }
    }
    if (control.aborted) {
      // 等待正在取消的任务结束
      if (active.size === 0) break;
      await Promise.race(Array.from(active.values()));
      continue;
    }
    const ready = tasks.filter((task) => task.status === 'pending' && task.dependsOn.every((id) => SEMANTIC.has(taskById[id].status)));
    ready.sort((a, b) => orderIndex[a.id] - orderIndex[b.id]);
    while (ready.length && active.size < plan.maxConcurrency && !control.aborted) {
      const task = ready.shift();
      task.status = 'queued';
      emit('task-queued', { taskId: task.id, attempt: null, status: 'queued', exitCode: null, durationMs: null, reason: null, detail: null });
      const promise = runTask(task).then(() => task).catch((error) => {
        task.status = 'error';
        task.exitCode = null;
        task.diagnosis = '任务执行异常（已脱敏）';
        task.reasonCodes = sanitizeReasonCodes(['engine-error']);
        task.durationMs = task.durationMs === null ? 0 : task.durationMs;
        task.finishedAt = task.finishedAt || nowIso();
        try { emit('task-finished', { taskId: task.id, attempt: Math.max(1, task.attempts.length), status: 'error', exitCode: null, durationMs: task.durationMs, reason: 'engine-error', detail: task.diagnosis }); } catch (e) { /* 已记录 */ }
        return task;
      });
      const tracked = promise.then((settled) => { active.delete(task.id); return settled; });
      active.set(task.id, tracked);
    }
    if (active.size === 0) {
      if (ready.length === 0 && tasks.every((t) => TERMINAL.has(t.status))) break;
      // 若仍无终态且无活动，避免死循环
      const still = tasks.filter((t) => !TERMINAL.has(t.status));
      if (still.length) {
        for (const t of still) await runTask(t);
        continue;
      }
      break;
    }
    await Promise.race(Array.from(active.values()));
  }
  // 等待所有活动任务清理（正常情况下 active 已空）
  if (active.size > 0) await Promise.all(Array.from(active.values()));

  // 交付前再次复核 Git 完整 SHA/干净脏状态/内容指纹；若已有任务错误（例如子任务已检出漂移）则保留失败诊断回执
  if (typeof gitProbe === 'function' && !tasks.some((t) => t.status === 'error' || t.status === 'timed-out')) {
    await probeGit('W11 交付前');
  }

  // 汇总最终状态/决策
  const finalTasks = tasks;
  const canceled = control.aborted || finalTasks.some((t) => t.status === 'canceled');
  let pipelineStatus;
  let decision;
  let exitCode;
  if (canceled) {
    pipelineStatus = 'canceled';
    decision = 'canceled';
    exitCode = control.signal === 'SIGTERM' ? 143 : 130;
  } else {
    const hasExecFailure = finalTasks.some((t) => t.status === 'error' || t.status === 'timed-out' || FORBIDDEN.has(t.status) || t.status === 'skipped');
    if (hasExecFailure) {
      pipelineStatus = 'failed';
      decision = 'error';
      exitCode = 1;
    } else {
      pipelineStatus = 'completed';
      if (finalTasks.some((t) => t.status === 'check-failed' || t.status === 'blocked')) decision = 'blocked';
      else if (finalTasks.some((t) => t.status === 'insufficient')) decision = 'insufficient';
      else if (finalTasks.some((t) => t.status === 'warning')) decision = 'warn';
      else decision = 'pass';
      if (git.dirty === true && decision !== 'blocked') decision = 'blocked';
      exitCode = W11.W11_EXIT_CODES[decision];
    }
  }

  // 任意运行期间发现未终态则按执行错误收尾（保守）
  if (!canceled && finalTasks.some((t) => !TERMINAL.has(t.status))) {
    pipelineStatus = 'failed'; decision = 'error'; exitCode = 1;
  }

  // 收集内嵌脱敏证据
  function readTaskArtifactByKind(task, kind) {
    if (!task) return null;
    const refs = task.evidenceRefs.filter((r) => r.kind === kind);
    if (!refs.length) return null;
    const ref = refs[refs.length - 1];
    try {
      const text = readTextFileWithin(runDir, ref.ref, W11.W11_MAX_RECEIPT_BYTES);
      if (Buffer.byteLength(text, 'utf8') !== ref.bytes || sha256Text(text) !== ref.sha256) failSafe('W11 内嵌证据指纹不一致（脱敏错误）');
      return { text: text, ref: ref };
    } catch (error) { if (error instanceof SafeCliError) throw error; failSafe('W11 内嵌证据回读失败（脱敏错误）'); }
  }
  const localTask = finalTasks.filter((t) => t.type === 'project-local-checks' && SEMANTIC.has(t.status)).slice(-1)[0] || null;
  const w09Task = finalTasks.filter((t) => t.type === 'w09-patrol' && SEMANTIC.has(t.status)).slice(-1)[0] || null;
  const gateTask = finalTasks.filter((t) => t.type === 'w10-gate' && SEMANTIC.has(t.status)).slice(-1)[0] || null;
  const archiveTask = finalTasks.filter((t) => t.type === 'redacted-archive').slice(-1)[0] || null;
  const checklistTask = finalTasks.filter((t) => t.type === 'delivery-checklist').slice(-1)[0] || null;
  let localSummary = null;
  let w09Report = null;
  let w10Report = null;
  if (localTask) {
    const a = readTaskArtifactByKind(localTask, 'local-summary');
    if (!a) failSafe('W11 本地摘要证据缺失（脱敏错误）');
    const parsed = WC.parseW08LocalChecksSummaryText(a.text);
    if (!parsed.ok) failSafe('W11 本地摘要回读校验失败（脱敏错误）');
    try { localSummary = JSON.parse(a.text); } catch (error) { failSafe('W11 本地摘要原始格式无效（脱敏错误）'); }
    if (!localSummary || typeof localSummary !== 'object' || Array.isArray(localSummary)) failSafe('W11 本地摘要原始格式无效（脱敏错误）');
  }
  if (w09Task) {
    const a = readTaskArtifactByKind(w09Task, 'w09-report');
    if (!a) failSafe('W11 W09 报告证据缺失（脱敏错误）');
    const parsed = WC.parseW09DailyReportText(a.text);
    if (!parsed.ok) failSafe('W11 W09 报告回读校验失败（脱敏错误）');
    w09Report = parsed.report;
  }
  if (gateTask) {
    const a = readTaskArtifactByKind(gateTask, 'w10-report');
    if (!a) failSafe('W11 W10 报告证据缺失（脱敏错误）');
    const parsed = WC.parseW10GateReportText(a.text);
    if (!parsed.ok) failSafe('W11 W10 报告回读校验失败（脱敏错误）');
    w10Report = parsed.report;
  }
  const evidence = { localSummary: localSummary, w09Report: w09Report, w10Report: w10Report };

  let archiveInfo = { present: false, alias: null, ref: null, sha256: null, bytes: null, formatVersion: null };
  let archiveDecision = null;
  if (archiveTask && archiveTask.status === 'passed') {
    const a = readTaskArtifactByKind(archiveTask, 'archive');
    if (!a) failSafe('W11 归档证据缺失（脱敏错误）');
    const parsed = JSON.parse(a.text);
    const av = W11.w11ValidateArchive(parsed);
    if (!av.ok) failSafe('W11 归档回读校验失败（脱敏错误）');
    const arch = av.archive;
    if (arch.runId !== runId || arch.pipelineId !== plan.pipelineId) failSafe('W11 归档 runId/流水线与当前运行不一致（拒绝交付）');
    if (arch.git.head !== gitRecord.head || arch.git.dirty !== gitRecord.dirty || (gitRecord.digest !== undefined && arch.git.digest !== gitRecord.digest)) failSafe('W11 归档 Git 状态与当前回执不一致（拒绝交付）');
    if (gateTask && gateTask.outputs && (arch.summary.gateDecision !== gateTask.outputs.gateDecision || arch.summary.gateExitCode !== gateTask.outputs.gateExitCode)) failSafe('W11 归档门禁结论与当前门禁任务不一致（拒绝交付）');
    archiveDecision = arch.summary.decision;
    archiveInfo = { present: true, alias: a.ref.alias, ref: a.ref.ref, sha256: a.ref.sha256, bytes: a.ref.bytes, formatVersion: W11.W11_ARCHIVE_VERSION };
  }
  let checklist = null;
  if (checklistTask && checklistTask.status === 'passed') {
    const a = readTaskArtifactByKind(checklistTask, 'checklist');
    if (!a) failSafe('W11 交付清单证据缺失（脱敏错误）');
    const parsed = JSON.parse(a.text);
    const cv = W11.w11ValidateChecklist(parsed);
    if (!cv.ok) failSafe('W11 交付清单回读校验失败（脱敏错误）');
    if (cv.checklist.runId !== runId || cv.checklist.pipelineId !== plan.pipelineId) failSafe('W11 交付清单 runId/流水线与当前运行不一致（拒绝交付）');
    checklist = cv.checklist;
  }
  if (!canceled && pipelineStatus === 'completed') {
    if (checklist && checklist.status === 'not-ready' && (decision === 'pass' || decision === 'warn')) decision = 'insufficient';
    const clockOverride = Boolean(gateTask && gateTask.outputs && gateTask.outputs.evaluationClockOverride === true);
    if ((clockOverride || (w10Report && w10Report.mode === 'precheck')) && (decision === 'pass' || decision === 'warn')) decision = 'insufficient';
    const requiredStageTypes = ['project-local-checks', 'w09-patrol', 'w10-gate', 'redacted-archive', 'delivery-checklist'];
    const missingStage = requiredStageTypes.some((type) => !finalTasks.some((t) => t.type === type && t.status === 'passed'));
    if (missingStage && (decision === 'pass' || decision === 'warn')) decision = 'insufficient';
    if (archiveInfo.present && archiveDecision !== decision) failSafe('W11 归档决策与回执最终决策不一致（拒绝交付）');
    exitCode = W11.W11_EXIT_CODES[decision];
  }
  const totalDuration = roundMs(Date.now() - startMs);
  checkpoint.pipelineStatus = pipelineStatus;
  checkpoint.decision = decision;
  checkpoint.exitCode = exitCode;
  if (canceled) emit('run-canceled', { status: 'canceled', exitCode: exitCode, durationMs: totalDuration, reason: control.signal === 'SIGTERM' ? 'signal-sigterm' : 'signal-sigint', detail: '取消已传播到子进程树并清理锁与临时目录' });
  emit('run-finished', { status: pipelineStatus, exitCode: exitCode, durationMs: totalDuration, reason: decision, detail: '执行回执与脱敏证据已生成（不是合并权限）' });
  const gateDecision = gateTask && gateTask.outputs ? gateTask.outputs.gateDecision : null;
  const gateExitCode = gateTask && gateTask.outputs ? gateTask.outputs.gateExitCode : null;
  const taskCounts = { passed: 0, warning: 0, checkFailed: 0, insufficient: 0, blocked: 0, error: 0, timedOut: 0, canceled: 0, skipped: 0 };
  let retries = 0;
  let restoredCount = 0;
  finalTasks.forEach((t) => {
    if (t.status === 'passed') taskCounts.passed += 1;
    else if (t.status === 'warning') taskCounts.warning += 1;
    else if (t.status === 'check-failed') taskCounts.checkFailed += 1;
    else if (t.status === 'insufficient') taskCounts.insufficient += 1;
    else if (t.status === 'blocked') taskCounts.blocked += 1;
    else if (t.status === 'error') taskCounts.error += 1;
    else if (t.status === 'timed-out') taskCounts.timedOut += 1;
    else if (t.status === 'canceled') taskCounts.canceled += 1;
    else if (t.status === 'skipped') taskCounts.skipped += 1;
    retries += t.retryCount;
    if (t.restored) restoredCount += 1;
  });
  const receipt = {
    format: W11.W11_RECEIPT_FORMAT, formatVersion: W11.W11_RECEIPT_VERSION, rulesVersion: W11.W11_RULES_VERSION,
    receiptKind: 'run', syntheticDemo: false, localAdviceOnly: true, mergeAuthority: 'not-granted',
    notice: 'W11 本地受控流水线回执：仅本地建议，不是合并、发布或审批权限；缺证、失败与脏树不会被包装为通过；合成演示与真实严格隔离。',
    generatedAt: nowIso(), runId: runId, pipelineId: plan.pipelineId, pipelineStatus: pipelineStatus,
    decision: decision, decisionLabel: W11.W11_DECISION_LABELS[decision], exitCode: exitCode,
    configFingerprint: configFingerprint, planFingerprint: plan.planFingerprint, restoredFromRunId: restoredFromRunId,
    git: gitSnapshotForRecord(gitRecord),
    timing: { startedAt: startedAt, finishedAt: nowIso(), durationMs: totalDuration },
    limits: { maxConcurrency: plan.maxConcurrency, taskCount: finalTasks.length },
    summary: {
      tasksTotal: finalTasks.length, passed: taskCounts.passed, warning: taskCounts.warning,
      checkFailed: taskCounts.checkFailed, insufficient: taskCounts.insufficient, blocked: taskCounts.blocked,
      error: taskCounts.error, timedOut: taskCounts.timedOut, canceled: taskCounts.canceled, skipped: taskCounts.skipped,
      restored: restoredCount, retries: retries, eventsCount: events.length,
      gateDecision: gateDecision, gateExitCode: gateExitCode,
      checklistStatus: checklist ? checklist.status : null, deliveryReady: checklist ? checklist.deliveryReady : false,
      archivePresent: archiveInfo.present
    },
    tasks: finalTasks,
    events: events,
    evidence: evidence,
    evidenceFingerprint: '0'.repeat(64),
    inputs: inputs.map((x) => clone(x)),
    archive: archiveInfo,
    checklist: checklist,
    limitations: W11.W11_LIMITATIONS.slice(),
    policyBoundaries: W11.W11_POLICY_BOUNDARIES.slice(),
    receiptFingerprint: '0'.repeat(64)
  };
  const finalized = W11.w11FinalizeReceipt(receipt);
  const checked = W11.w11ValidateReceipt(finalized);
  if (!checked.ok) {
    const detail = checked.errors && checked.errors[0] && checked.errors[0].message ? String(checked.errors[0].message).slice(0, 160) : '';
    failSafe('W11 最终回执回读校验失败' + (detail ? '：' + detail : '（脱敏错误）'));
  }
  const receiptJson = W11.w11SerializeReceiptJson(finalized);
  const receiptMd = W11.w11RenderReceiptMarkdown(finalized);
  if (!receiptJson || !receiptMd) failSafe('W11 最终回执序列化失败（脱敏错误）');
  const readback = W11.w11ParseReceiptText(receiptJson);
  if (!readback.ok) failSafe('W11 最终回执写出前回读校验失败（脱敏错误）');
  atomicWriteFile(path.join(runDir, 'w11-receipt.redacted.json'), receiptJson, 0o600);
  atomicWriteFile(path.join(runDir, 'w11-receipt.redacted.md'), receiptMd, 0o600);
  // 清理自己的临时工作目录（保留日志/产物/检查点/回执）
  try { fs.rmSync(tmpRoot, { recursive: true, force: true }); } catch (error) { /* 尽力清理 */ }
  return {
    ok: true, runId: runId, pipelineStatus: pipelineStatus, decision: decision, exitCode: exitCode,
    receiptFingerprint: finalized.receiptFingerprint, receipt: finalized, checkpoint: checkpoint,
    files: { receiptJson: 'w11-receipt.redacted.json', receiptMarkdown: 'w11-receipt.redacted.md', checkpoint: 'checkpoint.json', events: 'events.jsonl' }
  };
}

export function validateCheckpointText(text) {
  if (typeof text !== 'string' || Buffer.byteLength(text, 'utf8') > 2 * 1024 * 1024) return { ok: false, message: '检查点文本无效' };
  let raw;
  try { raw = JSON.parse(text); } catch (error) { return { ok: false, message: '检查点不是有效 JSON' }; }
  return validateCheckpoint(raw);
}

export function verifyOldRunForResume(oldRunDirReal, expected) {
  const oldDir = path.resolve(oldRunDirReal);
  let dirStat;
  try { dirStat = fs.lstatSync(oldDir); } catch (error) { failSafe('恢复旧运行目录不存在或不可访问'); }
  if (dirStat.isSymbolicLink() || !dirStat.isDirectory()) failSafe('恢复旧运行目录必须是真实目录（拒绝符号链接）');
  const base = path.basename(oldDir);
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(base) || base.toLowerCase().startsWith('w11-independent-')) failSafe('恢复旧运行目录命名无效或受保护');
  const cpPath = path.join(oldDir, 'checkpoint.json');
  let cpStat;
  try { cpStat = fs.lstatSync(cpPath); } catch (error) { failSafe('恢复检查点缺失'); }
  if (cpStat.isSymbolicLink() || !cpStat.isFile() || cpStat.size > 2 * 1024 * 1024) failSafe('恢复检查点状态无效');
  let cpText;
  try { cpText = fs.readFileSync(cpPath, 'utf8'); } catch (error) { failSafe('恢复检查点无法读取'); }
  const cpCheck = validateCheckpointText(cpText);
  if (!cpCheck.ok) failSafe(cpCheck.message || '检查点校验失败');
  const checkpoint = cpCheck.checkpoint;
  if (checkpoint.pipelineStatus === 'running') failSafe('检查点仍为运行中（需先正常结束/取消并清理锁）');
  // 旧回执也必须存在、可回读且与检查点指纹一致，防止篡改旧产物后复用
  const oldReceiptPath = path.join(oldDir, 'w11-receipt.redacted.json');
  let receiptStat;
  try { receiptStat = fs.lstatSync(oldReceiptPath); } catch (error) { failSafe('恢复旧运行回执缺失'); }
  if (receiptStat.isSymbolicLink() || !receiptStat.isFile() || receiptStat.size > W11.W11_MAX_RECEIPT_BYTES) failSafe('恢复旧运行回执状态无效');
  const oldReceiptCheck = W11.w11ParseReceiptText(fs.readFileSync(oldReceiptPath, 'utf8'));
  if (!oldReceiptCheck.ok) failSafe('恢复旧运行回执回读校验失败（拒绝复用）');
  const oldReceipt = oldReceiptCheck.receipt;
  if (oldReceipt.runId !== checkpoint.runId || oldReceipt.pipelineStatus !== checkpoint.pipelineStatus ||
      oldReceipt.decision !== checkpoint.decision || oldReceipt.exitCode !== checkpoint.exitCode ||
      oldReceipt.configFingerprint !== checkpoint.configFingerprint || oldReceipt.planFingerprint !== checkpoint.planFingerprint ||
      oldReceipt.git.head !== checkpoint.git.head || oldReceipt.git.dirty !== checkpoint.git.dirty ||
      (oldReceipt.git.digest !== undefined && checkpoint.git.digest !== undefined && oldReceipt.git.digest !== checkpoint.git.digest) ||
      oldReceipt.limits.maxConcurrency !== checkpoint.maxConcurrency || oldReceipt.limits.taskCount !== checkpoint.taskCount ||
      W11.w11HashCanonical(oldReceipt.tasks) !== W11.w11HashCanonical(checkpoint.tasks)) {
    failSafe('恢复旧运行回执与检查点不一致（拒绝复用）');
  }
  if (!expected || !expected.git) failSafe('恢复 Git 快照缺失（拒绝恢复）');
  const gitCompat = evaluateResumeGitCompatibility(checkpoint.git, expected.git);
  if (!gitCompat.ok) failSafe(gitCompat.message || '当前完整 Git HEAD/脏状态/内容指纹与检查点不一致（拒绝恢复）');
  const expectedConfigFps = Array.isArray(expected.configFingerprints) && expected.configFingerprints.length ? expected.configFingerprints : [expected.configFingerprint];
  if (!expectedConfigFps.includes(checkpoint.configFingerprint) || expected.planFingerprint !== checkpoint.planFingerprint) failSafe('当前配置/计划指纹与检查点不一致（拒绝恢复）');
  if (!Array.isArray(expected.inputs)) failSafe('恢复输入指纹缺失');
  if (JSON.stringify(expected.inputs) !== JSON.stringify(checkpoint.inputs)) failSafe('当前输入文件指纹与检查点不一致（拒绝恢复）');
  const evPath = path.join(oldDir, 'events.jsonl');
  let evStat;
  try { evStat = fs.lstatSync(evPath); } catch (error) { failSafe('恢复事件日志缺失'); }
  if (evStat.isSymbolicLink() || !evStat.isFile() || evStat.size !== checkpoint.eventsBytes) failSafe('恢复事件日志状态无效');
  const evText = fs.readFileSync(evPath, 'utf8');
  if (sha256Text(evText) !== checkpoint.eventsSha256) failSafe('恢复事件日志指纹不匹配（拒绝复用）');
  const evLines = evText.trim().split('\n').filter(Boolean);
  if (evLines.length !== checkpoint.eventsCount) failSafe('恢复事件日志计数不一致');
  let lastSeq = 0;
  for (const line of evLines) {
    let ev;
    try { ev = JSON.parse(line); } catch (error) { failSafe('恢复事件日志损坏'); }
    if (!ev || ev.seq !== lastSeq + 1 || !/^\d{4}-\d{2}-\d{2}T/.test(ev.at || '')) failSafe('恢复事件日志顺序无效');
    lastSeq += 1;
  }
  // 校验所有已记录证据引用与尝试日志
  const secrets = Array.isArray(expected.secrets) ? expected.secrets : [];
  const parsedArtifacts = Object.create(null);
  for (const task of checkpoint.tasks) {
    for (const ref of task.evidenceRefs) {
      let text;
      try { text = readTextFileWithin(oldDir, ref.ref, W11.W11_MAX_RECEIPT_BYTES); } catch (error) { failSafe('恢复证据不可安全读取（含符号链接/越界/状态异常/缺失，拒绝复用）'); }
      if (Buffer.byteLength(text, 'utf8') !== ref.bytes || sha256Text(text) !== ref.sha256) failSafe('恢复证据指纹/大小不匹配（拒绝复用）');
      try {
        if (ref.kind === 'local-summary') {
          const p = WC.parseW08LocalChecksSummaryText(text);
          if (!p.ok) failSafe('恢复本地摘要回读校验失败');
          let raw; try { raw = JSON.parse(text); } catch (e) { failSafe('恢复本地摘要原始内容损坏'); }
          parsedArtifacts[ref.ref] = { kind: ref.kind, raw: raw };
        } else if (ref.kind === 'w09-report') {
          const p = WC.parseW09DailyReportText(text);
          if (!p.ok) failSafe('恢复 W09 报告回读校验失败');
          parsedArtifacts[ref.ref] = { kind: ref.kind, report: p.report };
        } else if (ref.kind === 'w09-state') { const p = WC.parseW09StateText(text); if (!p.ok) failSafe('恢复 W09 状态回读校验失败'); }
        else if (ref.kind === 'w10-report') { const p = WC.parseW10GateReportText(text); if (!p.ok) failSafe('恢复 W10 报告回读校验失败'); }
        else if (ref.kind === 'archive') {
          let raw; try { raw = JSON.parse(text); } catch (e) { failSafe('恢复归档损坏'); }
          const v = W11.w11ValidateArchive(raw); if (!v.ok) failSafe('恢复归档回读校验失败');
          if (v.archive.runId !== checkpoint.runId || v.archive.pipelineId !== checkpoint.pipelineId) failSafe('恢复旧归档 runId/流水线与旧回执不一致（拒绝复用）');
          if (v.archive.git.head !== checkpoint.git.head || v.archive.git.dirty !== checkpoint.git.dirty || (checkpoint.git.digest !== undefined && v.archive.git.digest !== undefined && v.archive.git.digest !== checkpoint.git.digest)) failSafe('恢复旧归档 Git 状态与旧回执不一致（拒绝复用）');
          parsedArtifacts[ref.ref] = { kind: ref.kind, archive: v.archive };
        } else if (ref.kind === 'checklist') {
          let raw; try { raw = JSON.parse(text); } catch (e) { failSafe('恢复清单损坏'); }
          const v = W11.w11ValidateChecklist(raw); if (!v.ok) failSafe('恢复清单回读校验失败');
          if (v.checklist.runId !== checkpoint.runId || v.checklist.pipelineId !== checkpoint.pipelineId) failSafe('恢复旧清单 runId/流水线与旧回执不一致（拒绝复用）');
          parsedArtifacts[ref.ref] = { kind: ref.kind, checklist: v.checklist };
        }
      } catch (error) { if (error instanceof SafeCliError) throw error; failSafe('恢复证据回读校验失败'); }
    }
    for (const at of task.attempts) {
      if (at.logAlias === null) continue;
      const rel = 'logs/' + at.logAlias + '.log';
      let text;
      try { text = readTextFileWithin(oldDir, rel, W11.W11_MAX_RECEIPT_BYTES); } catch (error) { failSafe('恢复日志不可安全读取（含符号链接/越界/缺失，拒绝复用）'); }
      if (Buffer.byteLength(text, 'utf8') !== at.logBytes || sha256Text(text) !== at.logSha256) failSafe('恢复日志指纹/大小不匹配（拒绝复用）');
    }
  }
  // 校验旧归档/清单与旧回执其它内部字段一致
  for (const task of checkpoint.tasks) {
    if (task.type === 'redacted-archive' && task.status === 'passed') {
      const ref = task.evidenceRefs.find((r) => r.kind === 'archive');
      const art = ref && parsedArtifacts[ref.ref];
      if (!art || !art.archive) failSafe('恢复旧归档产物缺失或无效（拒绝复用）');
      const expectedGateDecision = oldReceipt.summary.gateDecision;
      const expectedGateExit = oldReceipt.summary.gateExitCode;
      if (expectedGateDecision !== null && (art.archive.summary.gateDecision !== expectedGateDecision || art.archive.summary.gateExitCode !== expectedGateExit)) failSafe('恢复旧归档门禁结论与旧回执不一致（拒绝复用）');
    }
    if (task.type === 'delivery-checklist' && task.status === 'passed') {
      const ref = task.evidenceRefs.find((r) => r.kind === 'checklist');
      const art = ref && parsedArtifacts[ref.ref];
      if (!art || !art.checklist) failSafe('恢复旧清单产物缺失或无效（拒绝复用）');
      if (!oldReceipt.checklist || oldReceipt.checklist.checklistFingerprint !== art.checklist.checklistFingerprint) failSafe('恢复旧清单与旧回执内嵌清单不一致（拒绝复用）');
    }
  }
  // 只复用仍有效的原始检查/巡检结果；按本次时钟与策略重新评估时效，过期/无效则明确拒绝
  const policy = expected.policy && expected.policy.freshness ? expected.policy : WC.w10DefaultPolicy();
  const clockMs = Number.isFinite(expected.evaluationClockMs) ? expected.evaluationClockMs : Date.now();
  const maxLocalAgeMs = policy.freshness.maxLocalSummaryAgeHours * 3600 * 1000;
  const maxW09AgeMs = policy.freshness.maxW09AgeHours * 3600 * 1000;
  const maxFutureMs = policy.freshness.maxFutureSkewSeconds * 1000;
  const reusableTaskIds = [];
  for (const task of checkpoint.tasks) {
    if (task.type !== 'project-local-checks' && task.type !== 'w09-patrol') continue;
    if (!SEMANTIC.has(task.status)) continue;
    if (task.type === 'project-local-checks') {
      const ref = task.evidenceRefs.find((r) => r.kind === 'local-summary');
      const art = ref && parsedArtifacts[ref.ref];
      if (!art || !art.raw) failSafe('恢复本地检查原始摘要缺失（拒绝复用）');
      const finished = Date.parse(art.raw.finished_at !== undefined ? art.raw.finished_at : art.raw.finishedAt);
      if (!Number.isFinite(finished)) failSafe('恢复拒绝：既有本地检查原始结果时间无效，不能复用（请重新运行新鲜检查）');
      const delta = clockMs - finished;
      if (delta > maxLocalAgeMs || delta < -maxFutureMs) failSafe('恢复拒绝：既有本地检查原始结果已过期或时间在未来（按本次评估时钟），不能复用（请重新运行新鲜项目检查）');
      reusableTaskIds.push(task.id);
    } else {
      const ref = task.evidenceRefs.find((r) => r.kind === 'w09-report');
      const art = ref && parsedArtifacts[ref.ref];
      if (!art || !art.report) failSafe('恢复 W09 巡检原始报告缺失（拒绝复用）');
      const targetRuns = art.report.runs.filter((r) => r && r.kind === 'initial' && r.executed === true && r.synthetic === false && r.version && r.version.source === 'git-worktree' && r.version.gitCommit === checkpoint.git.head && r.version.gitDirty === checkpoint.git.dirty);
      if (!targetRuns.length) failSafe('恢复拒绝：既有 W09 巡检原始报告未包含当前目标的实际主巡检结果，不能复用（请重新执行巡检）');
      let latest = null;
      for (const r of targetRuns) {
        const t = Date.parse(r.generatedAt);
        if (Number.isFinite(t) && (latest === null || t > latest)) latest = t;
      }
      if (latest === null) failSafe('恢复拒绝：既有 W09 巡检原始结果时间无效，不能复用（请重新执行巡检）');
      const delta = clockMs - latest;
      if (delta > maxW09AgeMs || delta < -maxFutureMs) failSafe('恢复拒绝：既有 W09 巡检原始结果已过期或时间在未来（按本次评估时钟），不能复用（请重新执行新鲜巡检）');
      reusableTaskIds.push(task.id);
    }
  }
  return { oldRunDir: oldDir, oldRunId: checkpoint.runId, checkpoint: checkpoint, reusableTaskIds: reusableTaskIds };
}

export function cleanRunTemp(runDir) {
  const tmp = path.join(runDir, '.tmp');
  try { if (fs.existsSync(tmp)) fs.rmSync(tmp, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
}
