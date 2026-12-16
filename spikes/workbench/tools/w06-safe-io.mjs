/*
 * W06 CLI 共享安全 I/O：
 * - 输出仅允许 evidence 真实目录直接子目录、新建不覆盖、拒绝符号链接父级越界与正式长测命名；
 * - 输入仅允许上限 1 MiB 的普通文件，拒绝符号链接、目录、设备、FIFO 等异常文件；
 * - 所有错误信息均为固定脱敏文案，不回显原始路径、参数、键名或键值；
 * - 输出先写入 evidence 下暂存目录，全部成功后原子重命名为目标目录，失败自动清理暂存，不留半成品。
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from './w04-receipt.mjs';

export const WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const EVIDENCE_ROOT = path.join(WORKBENCH_ROOT, 'evidence');
const core = loadWorkbenchCore();
const MAX_INPUT_BYTES = core.MAX_FILE_BYTES;
const OUTPUT_NAME_PATTERN = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;
const PROTECTED_OUTPUT_PREFIXES = ['w05-long-'];

export class SafeCliError extends Error {
  constructor(safeMessage) {
    super(safeMessage);
    this.safeMessage = safeMessage;
  }
}

export function failSafe(safeMessage) {
  throw new SafeCliError(safeMessage);
}

function realEvidenceRoot() {
  let stat;
  try {
    stat = fs.statSync(EVIDENCE_ROOT);
  } catch (error) {
    failSafe('evidence 目录不可用');
  }
  if (!stat.isDirectory()) failSafe('evidence 路径不是目录');
  try {
    return fs.realpathSync(EVIDENCE_ROOT);
  } catch (error) {
    failSafe('evidence 目录不可用');
  }
  return EVIDENCE_ROOT;
}

export function resolveSafeNewOutputDir(raw) {
  if (typeof raw !== 'string' || raw.length === 0 || raw.length > 512 || raw.includes('\0')) {
    failSafe('输出目录参数无效');
  }
  const realEvidence = realEvidenceRoot();
  const resolved = path.resolve(process.cwd(), raw);
  const base = path.basename(resolved);
  const parent = path.dirname(resolved);
  if (!base || base === '.' || base === '..' || !OUTPUT_NAME_PATTERN.test(base)) {
    failSafe('输出目录名无效');
  }
  if (PROTECTED_OUTPUT_PREFIXES.some((prefix) => base.toLowerCase().startsWith(prefix))) {
    failSafe('输出目录名受保护（禁止使用正式长测目录命名）');
  }
  let realParent;
  try {
    realParent = fs.realpathSync(parent);
  } catch (error) {
    failSafe('输出目录父级无效');
  }
  if (realParent !== realEvidence) {
    failSafe('输出目录必须为 evidence 真实目录下的新子目录（拒绝符号链接越界、既有目录或嵌套写入）');
  }
  const targetDir = path.join(realParent, base);
  let exists = true;
  try {
    fs.lstatSync(targetDir);
  } catch (error) {
    if (error && error.code === 'ENOENT') exists = false;
  }
  if (exists) failSafe('输出目录已存在（拒绝覆盖）');
  return { targetDir, evidenceRoot: realEvidence };
}

export function readRegularSnapshot(inputPath, label) {
  const labelText = typeof label === 'string' && label ? label : '输入';
  if (typeof inputPath !== 'string' || inputPath.length === 0 || inputPath.length > 1024 || inputPath.includes('\0')) {
    failSafe(labelText + '快照路径无效');
  }
  let lst;
  try {
    lst = fs.lstatSync(inputPath);
  } catch (error) {
    failSafe('无法读取' + labelText + '快照（需为普通文件且不超过 1 MiB）');
  }
  if (!lst.isFile()) {
    failSafe(labelText + '快照不是普通文件（拒绝符号链接、目录、设备或特殊文件）');
  }
  if (lst.size > MAX_INPUT_BYTES) {
    failSafe(labelText + '快照超过 1 MiB 输入上限');
  }
  let fd = null;
  let text = '';
  try {
    const flags = fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0);
    fd = fs.openSync(inputPath, flags);
    const fst = fs.fstatSync(fd);
    if (!fst.isFile()) {
      failSafe(labelText + '快照不是普通文件（拒绝符号链接、目录、设备或特殊文件）');
    }
    if (fst.size > MAX_INPUT_BYTES) {
      failSafe(labelText + '快照超过 1 MiB 输入上限');
    }
    const buffer = fs.readFileSync(fd);
    if (buffer.length > MAX_INPUT_BYTES) {
      failSafe(labelText + '快照超过 1 MiB 输入上限');
    }
    text = buffer.toString('utf8');
  } catch (error) {
    if (error instanceof SafeCliError) throw error;
    failSafe('无法读取' + labelText + '快照（需为普通文件且不超过 1 MiB）');
  } finally {
    if (fd !== null) {
      try { fs.closeSync(fd); } catch (error) { /* 忽略关闭失败，输出仍为固定脱敏错误 */ }
    }
  }
  if (!text) failSafe(labelText + '快照为空');
  let parsed;
  try {
    parsed = core.parseDatasetText(text);
  } catch (error) {
    failSafe(labelText + '快照校验失败（脱敏错误，未输出原始字段）');
  }
  if (!parsed || !parsed.ok) {
    const count = parsed && Array.isArray(parsed.errors) ? parsed.errors.length : 0;
    failSafe(labelText + '快照校验失败（脱敏错误，错误数 ' + count + '）');
  }
  return parsed.dataset;
}

export function stageAndCommitOutput(output, writeFiles) {
  let tempDir = null;
  try {
    tempDir = fs.mkdtempSync(path.join(output.evidenceRoot, '.w06-tmp-'));
    try { fs.chmodSync(tempDir, 0o700); } catch (error) { /* 目录权限仍受 evidence 约束 */ }
    writeFiles(tempDir);
    let exists = true;
    try {
      fs.lstatSync(output.targetDir);
    } catch (error) {
      if (error && error.code === 'ENOENT') exists = false;
    }
    if (exists) failSafe('输出目录已存在（拒绝覆盖）');
    fs.renameSync(tempDir, output.targetDir);
    tempDir = null;
    return output.targetDir;
  } catch (error) {
    if (tempDir) {
      try { fs.rmSync(tempDir, { recursive: true, force: true }); } catch (cleanupError) { /* 最佳努力清理暂存 */ }
    }
    if (error instanceof SafeCliError) throw error;
    failSafe('写入输出失败（已清理暂存目录，未留下半成品）');
  }
  return output.targetDir;
}

export function writeExclusive(dir, name, text) {
  fs.writeFileSync(path.join(dir, name), text, { flag: 'wx', mode: 0o600 });
}
