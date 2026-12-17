/*
 * W07 输出边界与原子写入：
 * - evidence 根目录必须是工作台内真实目录（拒绝 evidence 自身或父级符号链接跳出工作树）；
 * - 输出仅允许 evidence 真实目录直接子目录中的全新 .json，拒绝既有目标、嵌套与受保护命名；
 * - 暂存文件写完后通过 linkSync 原子发布，目标已存在时失败且不覆盖（避免 check-then-rename 竞态）。
 */
import fs from 'node:fs';
import path from 'node:path';
import { EVIDENCE_ROOT, WORKBENCH_ROOT, failSafe } from './w06-safe-io.mjs';

const OUTPUT_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,60}\.json$/;
export const W07_PROTECTED_OUTPUT_PREFIXES = Object.freeze(['w05-long-', 'w06-independent', 'w07-independent-']);

export function resolveSafeNewReceiptFile(raw, options) {
  const opts = options && typeof options === 'object' ? options : {};
  const evidenceRoot = opts.evidenceRoot || EVIDENCE_ROOT;
  const workbenchRoot = opts.workbenchRoot || WORKBENCH_ROOT;
  if (typeof raw !== 'string' || raw.length === 0 || raw.length > 512 || raw.includes('\0')) {
    failSafe('输出文件参数无效');
  }
  let realWorkbench;
  try { realWorkbench = fs.realpathSync(workbenchRoot); } catch (error) { failSafe('工作台根目录无效'); }
  let evidenceStat;
  try { evidenceStat = fs.lstatSync(evidenceRoot); } catch (error) { failSafe('evidence 根目录不存在或不可访问'); }
  if (evidenceStat.isSymbolicLink() || !evidenceStat.isDirectory()) {
    failSafe('evidence 根目录必须是工作台内真实目录（拒绝符号链接或非目录）');
  }
  let realEvidence;
  try { realEvidence = fs.realpathSync(evidenceRoot); } catch (error) { failSafe('evidence 根目录无效'); }
  const expectedEvidence = path.resolve(realWorkbench, 'evidence');
  if (realEvidence !== expectedEvidence) {
    failSafe('evidence 根目录越界（必须是工作台真实 evidence 目录，拒绝符号链接跳出工作树）');
  }
  const resolved = path.resolve(process.cwd(), raw);
  const base = path.basename(resolved);
  const parent = path.dirname(resolved);
  if (!OUTPUT_NAME_RE.test(base)) failSafe('输出文件名无效（需为 evidence 直接子目录中的新 .json 文件）');
  if (W07_PROTECTED_OUTPUT_PREFIXES.some((prefix) => base.toLowerCase().startsWith(prefix))) {
    failSafe('输出文件名受保护（禁止使用历史证据/长测/独立证据命名）');
  }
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

export function commitStagedNewFile(stagedFile, targetFile) {
  let exists = true;
  try { fs.lstatSync(targetFile); } catch (error) { if (error && error.code === 'ENOENT') exists = false; }
  if (exists) failSafe('输出文件已存在（拒绝覆盖历史证据）');
  try {
    // 硬链接原子发布且 never clobber；若竞态中出现同名目标则失败且不覆盖。
    fs.linkSync(stagedFile, targetFile);
  } catch (error) {
    if (error && error.code === 'EEXIST') failSafe('输出文件已存在（拒绝覆盖历史证据）');
    failSafe('输出写入失败（已拒绝覆盖或无法原子发布）');
  }
}
