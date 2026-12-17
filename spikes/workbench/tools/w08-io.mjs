/*
 * W08 证据 I/O 边界：
 * - 输出只能是 spikes/workbench/evidence 真实目录下的新文件或新子目录，拒绝符号链接越界、嵌套、既有对象与受保护命名；
 * - 输出先写暂存，再以 never-clobber 原子发布；报告目录失败自动清理；
 * - 输入只读取显式指定的普通文件（拒绝符号链接、目录、设备、特殊文件与大小超限），不扫描同目录或附属日志；
 * - 所有错误为固定脱敏文案，不回显路径、键名、参数或原始内容。
 */
import fs from 'node:fs';
import path from 'node:path';
import { WORKBENCH_ROOT, EVIDENCE_ROOT, SafeCliError, failSafe } from './w06-safe-io.mjs';

export const W08_PROTECTED_OUTPUT_PREFIXES = Object.freeze([
  'w05-long-', 'w06-independent', 'w07-independent-', 'w08-independent-', 'w09-independent-', 'w10-independent-'
]);
const EVIDENCE_OUTPUT_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.json$/;
const DIR_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;

export function safeCliMessage(error) {
  return error instanceof SafeCliError ? error.safeMessage : '操作未完成（脱敏错误）';
}

export function resolveRealEvidenceRoot() {
  let workbenchReal;
  try { workbenchReal = fs.realpathSync(WORKBENCH_ROOT); } catch (error) { failSafe('工作台根目录无效'); }
  let stat;
  try { stat = fs.lstatSync(EVIDENCE_ROOT); } catch (error) { failSafe('evidence 根目录不存在或不可访问'); }
  if (stat.isSymbolicLink() || !stat.isDirectory()) {
    failSafe('evidence 根目录必须是工作台内真实目录（拒绝符号链接或非目录）');
  }
  let realEvidence;
  try { realEvidence = fs.realpathSync(EVIDENCE_ROOT); } catch (error) { failSafe('evidence 根目录无效'); }
  if (realEvidence !== path.resolve(workbenchReal, 'evidence')) {
    failSafe('evidence 根目录越界（必须是工作台真实 evidence 目录）');
  }
  return realEvidence;
}

function rejectProtectedName(base, label) {
  if (W08_PROTECTED_OUTPUT_PREFIXES.some((prefix) => base.toLowerCase().startsWith(prefix))) {
    failSafe(label + '命名受保护（禁止覆盖历史证据/长测/独立证据命名）');
  }
}

export function resolveSafeNewEvidenceFile(raw) {
  if (typeof raw !== 'string' || raw.length === 0 || raw.length > 512 || raw.includes('\0')) {
    failSafe('输出文件参数无效');
  }
  const realEvidence = resolveRealEvidenceRoot();
  const resolved = path.resolve(process.cwd(), raw);
  const base = path.basename(resolved);
  const parent = path.dirname(resolved);
  if (!EVIDENCE_OUTPUT_NAME_RE.test(base)) {
    failSafe('输出文件名无效（需为 evidence 直接子目录中的新 .json 文件）');
  }
  rejectProtectedName(base, '输出文件');
  let realParent;
  try { realParent = fs.realpathSync(parent); } catch (error) { failSafe('输出目录父级无效'); }
  if (realParent !== realEvidence) {
    failSafe('输出必须位于 spikes/workbench/evidence 真实目录的直接子目录（拒绝符号链接越界、嵌套或工作台外）');
  }
  const targetFile = path.join(realParent, base);
  let exists = true;
  try { fs.lstatSync(targetFile); } catch (error) { if (error && error.code === 'ENOENT') exists = false; }
  if (exists) failSafe('输出文件已存在（拒绝覆盖历史证据）');
  return { targetFile, evidenceRoot: realParent };
}

export function resolveSafeNewEvidenceDir(raw) {
  if (typeof raw !== 'string' || raw.length === 0 || raw.length > 512 || raw.includes('\0')) {
    failSafe('输出目录参数无效');
  }
  const realEvidence = resolveRealEvidenceRoot();
  const resolved = path.resolve(process.cwd(), raw);
  const base = path.basename(resolved);
  const parent = path.dirname(resolved);
  if (!DIR_NAME_RE.test(base) || base === '.' || base === '..') {
    failSafe('输出目录名无效');
  }
  rejectProtectedName(base, '输出目录');
  let realParent;
  try { realParent = fs.realpathSync(parent); } catch (error) { failSafe('输出目录父级无效'); }
  if (realParent !== realEvidence) {
    failSafe('输出目录必须为 spikes/workbench/evidence 真实目录下的新子目录（拒绝符号链接越界、嵌套或既有目录）');
  }
  const targetDir = path.join(realParent, base);
  let exists = true;
  try { fs.lstatSync(targetDir); } catch (error) { if (error && error.code === 'ENOENT') exists = false; }
  if (exists) failSafe('输出目录已存在（拒绝覆盖历史证据）');
  return { targetDir, evidenceRoot: realParent };
}

export function writeNewEvidenceFileAtomic(output, text, mode = 0o600) {
  const tempRoot = fs.mkdtempSync(path.join(output.evidenceRoot, '.w08-tmp-'));
  try { fs.chmodSync(tempRoot, 0o700); } catch (error) { /* 受 evidence 权限约束 */ }
  const staged = path.join(tempRoot, 'staged.json');
  try {
    fs.writeFileSync(staged, String(text), { flag: 'wx', mode });
    let exists = true;
    try { fs.lstatSync(output.targetFile); } catch (error) { if (error && error.code === 'ENOENT') exists = false; }
    if (exists) failSafe('输出文件已存在（拒绝覆盖历史证据）');
    try {
      fs.linkSync(staged, output.targetFile);
    } catch (error) {
      if (error && error.code === 'EEXIST') failSafe('输出文件已存在（拒绝覆盖历史证据）');
      failSafe('输出写入失败（拒绝覆盖或无法原子发布）');
    }
  } finally {
    try { fs.rmSync(tempRoot, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
}

export function createNewEvidenceDir(output) {
  let exists = true;
  try { fs.lstatSync(output.targetDir); } catch (error) { if (error && error.code === 'ENOENT') exists = false; }
  if (exists) failSafe('输出目录已存在（拒绝覆盖历史证据）');
  try {
    fs.mkdirSync(output.targetDir, { mode: 0o700 });
  } catch (error) {
    failSafe('输出目录创建失败（拒绝覆盖或父级不可写）');
  }
  return output.targetDir;
}

export function writeNewDirFile(dirPath, filename, text, mode = 0o600) {
  const safeName = path.basename(filename);
  if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}\.(md|json)$/.test(safeName)) failSafe('报告文件名无效');
  const target = path.join(dirPath, safeName);
  try {
    fs.writeFileSync(target, String(text), { flag: 'wx', mode });
  } catch (error) {
    failSafe('报告文件写入失败（拒绝覆盖）');
  }
  return target;
}

export function readExplicitRegularFile(rawPath, maxBytes, label) {
  const labelText = typeof label === 'string' && label ? label : '输入';
  if (typeof rawPath !== 'string' || rawPath.length === 0 || rawPath.length > 1024 || rawPath.includes('\0')) {
    failSafe(labelText + '路径参数无效');
  }
  let stat;
  try { stat = fs.lstatSync(rawPath); } catch (error) { failSafe('无法读取' + labelText + '（需为显式指定的普通文件）'); }
  if (stat.isSymbolicLink() || !stat.isFile()) {
    failSafe(labelText + '不是普通文件（拒绝符号链接、目录、设备或特殊文件）');
  }
  if (stat.size > maxBytes) failSafe(labelText + '超过输入上限');
  let fd = null;
  try {
    fd = fs.openSync(rawPath, 'r');
    const chunks = [];
    let total = 0;
    const buffer = Buffer.alloc(Math.min(65536, maxBytes + 1));
    while (total <= maxBytes) {
      const read = fs.readSync(fd, buffer, 0, Math.min(buffer.length, maxBytes + 1 - total), null);
      if (read <= 0) break;
      total += read;
      if (total > maxBytes) failSafe(labelText + '超过输入上限');
      chunks.push(Buffer.from(buffer.subarray(0, read)));
    }
    return Buffer.concat(chunks).toString('utf8');
  } catch (error) {
    if (error instanceof SafeCliError) throw error;
    failSafe('无法读取' + labelText + '（脱敏错误）');
  } finally {
    if (fd !== null) { try { fs.closeSync(fd); } catch (error) { /* 已关闭 */ } }
  }
  return '';
}
