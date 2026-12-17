/*
 * W12 证据归属与链接安全校验（供导出、恢复与回读复用）：
 * - 只允许访问 evidence 真实目录下直接子目录中的本任务产物；
 * - 逐段 lstat 拒绝任意中间/末端符号链接；拒绝异任务证据替换与伪造；
 * - 回读 W11 回执/W09 日报并在必要时重算归属字段；错误信息静态脱敏，不回显路径。
 */
import fs from 'node:fs';
import path from 'node:path';
import { loadW11Core } from './w11-core-loader.mjs';
import { verifyW12Snapshot } from './w12-core.mjs';

const { core: WC, w11: W11 } = loadW11Core();

const SAFE_DIR_RE = /^[a-z0-9][a-z0-9.-]{0,90}$/;
const SAFE_FILE_RE = /^[a-z0-9][a-z0-9.-]{0,80}$/;
const TASK_ID_RE = /^w12t-[0-9a-f]{16}$/;
const MAX_RECEIPT_BYTES = W11.W11_MAX_RECEIPT_BYTES;
const MAX_W09_REPORT_BYTES = WC.W09_MAX_REPORT_BYTES;
const MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024;
// 明确目录型证据产物字段白名单（其余字段按普通文件/回执校验）。
const EVIDENCE_DIRECTORY_ARTIFACT_KEYS = new Set(['w09EvidenceDir', 'w11EvidenceDir']);

export class W12EvidenceError extends Error {
  constructor(code, message, httpStatus = 409) {
    super(message);
    this.name = 'W12EvidenceError';
    this.code = code;
    this.safeMessage = message;
    this.httpStatus = httpStatus;
  }
}

function fail(code, message, httpStatus = 409) { throw new W12EvidenceError(code, message, httpStatus); }

function splitEvidenceRel(rel) {
  if (typeof rel !== 'string' || rel.length < 9 || rel.length > 300 || rel.includes('\\') || rel.includes('\0')) {
    fail('evidence-integrity-rejected', '证据路径不在允许的脱敏相对路径白名单内');
  }
  const parts = rel.split('/');
  if (parts.length < 2 || parts[0] !== 'evidence') fail('evidence-integrity-rejected', '证据路径必须位于 evidence 真实子目录');
  for (let i = 1; i < parts.length; i += 1) {
    if (parts[i] === '.' || parts[i] === '..' || !SAFE_FILE_RE.test(parts[i])) {
      fail('evidence-integrity-rejected', '证据路径包含非法段或越界跳转');
    }
  }
  if (parts.length > 5) fail('evidence-integrity-rejected', '证据路径层级超过白名单上限');
  return parts;
}

function realEvidenceRoot(evidenceRoot) {
  if (typeof evidenceRoot !== 'string' || !path.isAbsolute(evidenceRoot)) fail('evidence-integrity-rejected', '证据根目录配置无效');
  let st;
  try { st = fs.lstatSync(evidenceRoot); } catch (error) { fail('evidence-integrity-rejected', '证据根目录不可访问'); }
  if (st.isSymbolicLink() || !st.isDirectory()) fail('evidence-integrity-rejected', '证据根目录必须是真实目录（拒绝符号链接）');
  let real;
  try { real = fs.realpathSync(evidenceRoot); } catch (error) { fail('evidence-integrity-rejected', '证据根目录解析失败'); }
  if (real !== path.resolve(evidenceRoot)) fail('evidence-integrity-rejected', '证据根目录解析不一致（拒绝链接跳转）');
  return real;
}

/** 逐段 lstat 检查：路径中任何一段都不允许是符号链接。返回最终 lstat 或 null（不存在）。 */
export function checkEvidenceChain(evidenceRoot, rel, options = {}) {
  const root = realEvidenceRoot(evidenceRoot);
  const parts = splitEvidenceRel(rel);
  let current = root;
  let lastStat = null;
  for (let i = 1; i < parts.length; i += 1) {
    current = path.join(current, parts[i]);
    let st;
    try { st = fs.lstatSync(current); } catch (error) {
      if (error && error.code === 'ENOENT') {
        if (options.allowMissing === true) return { exists: false, abs: current, stat: null, rel };
        fail('evidence-integrity-rejected', '证据产物不存在或已被移除（拒绝导出/恢复）');
      }
      fail('evidence-integrity-rejected', '证据路径不可访问');
    }
    if (st.isSymbolicLink()) fail('evidence-integrity-rejected', '证据路径包含符号链接（拒绝读取/导出/恢复）');
    const isLast = i === parts.length - 1;
    if (!isLast && !st.isDirectory()) fail('evidence-integrity-rejected', '证据路径父级不是真实目录');
    if (isLast) {
      const wantKind = options.kind || 'any';
      if (wantKind === 'file' && !st.isFile()) fail('evidence-integrity-rejected', '证据产物必须是普通文件');
      if (wantKind === 'dir' && !st.isDirectory()) fail('evidence-integrity-rejected', '证据目录必须是真实目录');
      if (options.maxBytes !== undefined && st.size > options.maxBytes) fail('evidence-integrity-rejected', '证据产物超过有界大小上限');
    }
    lastStat = st;
  }
  if (!lastStat) fail('evidence-integrity-rejected', '证据路径无效');
  return { exists: true, abs: current, stat: lastStat, rel };
}

export function readEvidenceFileChecked(evidenceRoot, rel, maxBytes) {
  const checked = checkEvidenceChain(evidenceRoot, rel, { kind: 'file', maxBytes });
  try {
    return { text: fs.readFileSync(checked.abs, 'utf8'), rel, abs: checked.abs, stat: checked.stat };
  } catch (error) {
    fail('evidence-integrity-rejected', '证据产物读取失败（已脱敏）');
  }
}

function expectedDirsForTask(task) {
  if (!task || typeof task !== 'object' || typeof task.id !== 'string' || !TASK_ID_RE.test(task.id)) {
    fail('evidence-ownership-rejected', '任务身份无效，拒绝访问证据');
  }
  const dirs = new Set(['evidence/w12-task-' + task.id]);
  if (task.action === 'run-w11-full' || task.action === 'w11-resume') dirs.add('evidence/w12-' + task.id + '-w11');
  if (task.action === 'run-patrol') dirs.add('evidence/w12-' + task.id + '-w09');
  return dirs;
}

function expectedArtifactRelForTask(task, key) {
  const baseW11 = 'evidence/w12-' + task.id + '-w11';
  const baseW09 = 'evidence/w12-' + task.id + '-w09';
  const baseTask = 'evidence/w12-task-' + task.id;
  switch (key) {
    case 'taskResult': return baseTask + '/w12-task-result.json';
    case 'w11EvidenceDir': return baseW11;
    case 'w11Receipt': return baseW11 + '/w11-receipt.redacted.json';
    case 'w11ReceiptMd': return baseW11 + '/w11-receipt.redacted.md';
    case 'w11Archive': return baseW11 + '/artifacts/archive/w11-archive.redacted.json';
    case 'w11ArchiveMd': return baseW11 + '/artifacts/archive/w11-archive.redacted.md';
    case 'w11Checklist': return baseW11 + '/artifacts/checklist/w11-delivery-checklist.json';
    case 'w11ChecklistMd': return baseW11 + '/artifacts/checklist/w11-delivery-checklist.md';
    case 'w09EvidenceDir': return baseW09;
    case 'w09Report':
    case 'w09Markdown':
    case 'w09State': return baseW09 + '/*';
    default: return null;
  }
}

function verifyW11ReceiptOwnership(task, evidenceRoot, rel) {
  const expected = 'evidence/w12-' + task.id + '-w11/w11-receipt.redacted.json';
  if (rel !== expected) fail('evidence-ownership-rejected', 'W11 回执路径不属于当前任务证据目录（拒绝异任务证据）');
  let file;
  try { file = readEvidenceFileChecked(evidenceRoot, rel, MAX_RECEIPT_BYTES); } catch (error) {
    if (error instanceof W12EvidenceError && error.code === 'evidence-integrity-rejected') {
      fail('evidence-ownership-rejected', 'W11 回执缺失、被链接替换或不可读（拒绝信任）');
    }
    throw error;
  }
  const parsed = W11.w11ParseReceiptText(file.text);
  if (!parsed.ok || !parsed.receipt) fail('receipt-invalid', 'W11 回执回读/指纹校验失败（篡改或损坏，拒绝导出/恢复）', 422);
  const receipt = parsed.receipt;
  if (receipt.syntheticDemo !== false) fail('receipt-invalid', 'W11 回执为合成演示，拒绝作为真实证据', 422);
  const eng = task.engineering && typeof task.engineering === 'object' ? task.engineering : {};
  if (typeof eng.receiptRunId !== 'string' || typeof eng.receiptFingerprint !== 'string') {
    fail('evidence-ownership-rejected', '当前任务缺少可核验的 W11 回执归属字段（拒绝异任务证据替换）');
  }
  if (receipt.runId !== eng.receiptRunId || receipt.receiptFingerprint !== eng.receiptFingerprint) {
    fail('evidence-ownership-rejected', 'W11 回执归属与当前任务不一致（拒绝异任务证据替换）');
  }
  return { receipt, text: file.text, rel };
}

function verifyW09ReportOwnership(task, evidenceRoot, rel) {
  const base = 'evidence/w12-' + task.id + '-w09/';
  if (!rel.startsWith(base) || !SAFE_FILE_RE.test(rel.slice(base.length)) || rel.slice(base.length).includes('/')) {
    fail('evidence-ownership-rejected', 'W09 产物路径不属于当前任务证据目录（拒绝异任务证据）');
  }
  const file = readEvidenceFileChecked(evidenceRoot, rel, MAX_W09_REPORT_BYTES);
  const parsed = WC.parseW09DailyReportText(file.text);
  if (!parsed.ok || !parsed.report) fail('receipt-invalid', 'W09 日报回读校验失败（篡改或损坏，拒绝导出/恢复）', 422);
  const report = parsed.report;
  if (report.synthetic !== false) fail('receipt-invalid', 'W09 日报为合成/回放证据，拒绝作为真实证据', 422);
  const eng = task.engineering && typeof task.engineering === 'object' ? task.engineering : {};
  if (typeof eng.w09StateFingerprint === 'string' && report.stateFingerprint !== eng.w09StateFingerprint) {
    fail('evidence-ownership-rejected', 'W09 日报指纹与当前任务不一致（拒绝异任务证据替换）');
  }
  if (typeof eng.w09StateFingerprint !== 'string' && rel.endsWith('.json') && /w09-daily-/.test(rel)) {
    fail('evidence-ownership-rejected', '当前任务缺少可核验的 W09 日报归属字段（拒绝异任务证据替换）');
  }
  return parsed.report;
}

function verifyTaskResultOwnership(task, evidenceRoot, rel) {
  const expected = 'evidence/w12-task-' + task.id + '/w12-task-result.json';
  if (rel !== expected) fail('evidence-ownership-rejected', '任务结果快照路径不属于当前任务（拒绝异任务证据）');
  const file = readEvidenceFileChecked(evidenceRoot, rel, MAX_SNAPSHOT_BYTES);
  let parsed;
  try { parsed = JSON.parse(file.text); } catch (error) { fail('receipt-invalid', '任务结果快照不是有效 JSON（篡改或损坏）', 422); }
  if (!parsed || typeof parsed !== 'object' || parsed.format !== 'u-aetheria-w12-snapshot' || !parsed.task || parsed.task.id !== task.id) {
    fail('evidence-ownership-rejected', '任务结果快照身份与当前任务不一致（拒绝异任务证据替换）');
  }
  const checked = verifyW12Snapshot(parsed);
  if (!checked.ok) fail('receipt-invalid', '任务结果快照指纹校验失败（篡改或损坏）', 422);
  return checked.snapshot;
}

/**
 * 校验当前任务的证据目录/产物归属、无符号链接、无越界或异任务替换。
 * 返回可选解析出的 W11 回执（用于导出/恢复）。
 */
export function verifyTaskEvidenceOwnership(task, evidenceRoot, options = {}) {
  const allowedDirs = expectedDirsForTask(task);
  const evidenceDirs = task.source && Array.isArray(task.source.evidenceDirs) ? task.source.evidenceDirs : [];
  for (const dir of evidenceDirs) {
    if (typeof dir !== 'string' || !allowedDirs.has(dir)) {
      fail('evidence-ownership-rejected', '任务来源链包含不属于当前任务的证据目录（拒绝异任务证据）');
    }
    checkEvidenceChain(evidenceRoot, dir, { kind: 'dir', allowMissing: false });
  }
  const artifacts = task.artifacts && typeof task.artifacts === 'object' ? task.artifacts : {};
  let receiptResult = null;
  for (const [key, rel] of Object.entries(artifacts)) {
    const expected = expectedArtifactRelForTask(task, key);
    if (expected === null) fail('evidence-ownership-rejected', '任务包含未知/未授权证据产物引用');
    if (key === 'w09Report' || key === 'w09Markdown' || key === 'w09State') {
      if (key === 'w09Report') verifyW09ReportOwnership(task, evidenceRoot, rel);
      else {
        const base = 'evidence/w12-' + task.id + '-w09/';
        if (typeof rel !== 'string' || !rel.startsWith(base) || !SAFE_FILE_RE.test(rel.slice(base.length)) || rel.slice(base.length).includes('/')) {
          fail('evidence-ownership-rejected', 'W09 产物路径不属于当前任务证据目录');
        }
        readEvidenceFileChecked(evidenceRoot, rel, MAX_W09_REPORT_BYTES);
      }
      continue;
    }
    if (EVIDENCE_DIRECTORY_ARTIFACT_KEYS.has(key)) {
      if (rel !== expected) fail('evidence-ownership-rejected', '证据目录引用不属于当前任务（拒绝异任务证据）');
      checkEvidenceChain(evidenceRoot, rel, { kind: 'dir', allowMissing: false });
      continue;
    }
    if (rel !== expected) fail('evidence-ownership-rejected', '证据产物路径不属于当前任务（拒绝异任务证据）');
    if (key === 'taskResult') {
      verifyTaskResultOwnership(task, evidenceRoot, rel);
      continue;
    }
    if (key === 'w11Receipt') {
      receiptResult = verifyW11ReceiptOwnership(task, evidenceRoot, rel);
      continue;
    }
    // W11 其它文本/JSON 产物：逐段无链接存在并做有界读取；回执/归档/清单随后若带 W11 回执也会校验归属。
    readEvidenceFileChecked(evidenceRoot, rel, /\.(json|md)$/.test(rel) ? Math.max(MAX_RECEIPT_BYTES, MAX_W09_REPORT_BYTES) : MAX_SNAPSHOT_BYTES);
  }
  if (options.requireReceipt === true && !receiptResult) {
    fail('evidence-ownership-rejected', '缺少可核验归属的 W11 回执（拒绝恢复/导出）');
  }
  return { receipt: receiptResult ? receiptResult.receipt : null, receiptText: receiptResult ? receiptResult.text : null };
}

export const W12_EVIDENCE_CONSTANTS = Object.freeze({ MAX_RECEIPT_BYTES, MAX_W09_REPORT_BYTES });
