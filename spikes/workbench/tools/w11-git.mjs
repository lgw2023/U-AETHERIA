/*
 * W11 Git 状态快照：完整提交 SHA + 干净/脏状态 + 工作树内容指纹（digest）。
 * 相同 dirty 布尔值不代表脏树内容未变；digest 覆盖 git status、tracked diff 与非忽略未跟踪文件内容。
 * 生产路径只读取真实 Git，不接受任何环境变量模拟/伪造；受控漂移模拟只在测试中通过依赖注入完成。
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
export const REPO_ROOT = path.resolve(WORKBENCH_ROOT, '..', '..');
const GIT_ENV = { PATH: '/usr/bin:/bin', LANG: 'C', LC_ALL: 'C' };
const HEAD_RE = /^[0-9a-f]{40}$/;
const DIGEST_RE = /^[0-9a-f]{64}$/;

function sha256Text(text) { return crypto.createHash('sha256').update(String(text), 'utf8').digest('hex'); }

export function isValidGitSnapshot(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return false;
  const keys = Object.keys(raw);
  if (keys.length < 2 || keys.length > 3) return false;
  if (typeof raw.head !== 'string' || !HEAD_RE.test(raw.head)) return false;
  if (typeof raw.dirty !== 'boolean') return false;
  for (const key of keys) if (!['head', 'dirty', 'digest'].includes(key)) return false;
  if (raw.digest !== undefined && (typeof raw.digest !== 'string' || !DIGEST_RE.test(raw.digest))) return false;
  return true;
}

export function normalizeGitSnapshot(raw, options = {}) {
  if (!isValidGitSnapshot(raw)) throw new Error('git-snapshot-invalid');
  if (options.requireDigest && typeof raw.digest !== 'string') throw new Error('git-digest-missing');
  const out = { head: raw.head, dirty: raw.dirty };
  if (typeof raw.digest === 'string') out.digest = raw.digest;
  return out;
}

export function gitSnapshotForRecord(raw) {
  const out = { head: raw.head, dirty: raw.dirty };
  if (typeof raw.digest === 'string') out.digest = raw.digest;
  return out;
}

function gitBuffer(args) {
  return execFileSync('/usr/bin/git', ['-C', REPO_ROOT, ...args], { encoding: 'buffer', env: GIT_ENV, maxBuffer: 128 * 1024 * 1024 });
}

function parseUntrackedPaths(statusBuffer) {
  const entries = statusBuffer.toString('utf8').split('\0').filter((s) => s.length > 0);
  const paths = [];
  for (const entry of entries) {
    if (entry.length < 4) continue;
    if (entry[0] === '?' && entry[1] === '?' && entry[2] === ' ') paths.push(entry.slice(3));
  }
  paths.sort();
  return paths;
}

function hashLocalPath(repoRoot, relPath, hash) {
  if (typeof relPath !== 'string' || relPath.includes('\0') || path.isAbsolute(relPath)) return;
  const parts = relPath.split('/');
  if (parts.some((p) => p === '' || p === '.' || p === '..')) return;
  let full;
  try { full = path.join(repoRoot, ...parts); } catch (error) { return; }
  const rel = path.relative(repoRoot, full);
  if (rel.startsWith('..') || path.isAbsolute(rel)) return;
  hash.update('untracked:' + relPath + '\0');
  try {
    const st = fs.lstatSync(full);
    if (st.isSymbolicLink()) {
      hash.update('link:' + fs.readlinkSync(full) + '\0');
    } else if (st.isFile()) {
      const fd = fs.openSync(full, fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0));
      try {
        const fst = fs.fstatSync(fd);
        if (fst.isFile()) {
          const buf = Buffer.allocUnsafe(65536);
          let n;
          while ((n = fs.readSync(fd, buf, 0, buf.length, null)) > 0) hash.update(buf.subarray(0, n));
        }
      } finally { fs.closeSync(fd); }
    } else {
      hash.update('other:' + st.mode + '\0');
    }
  } catch (error) {
    hash.update('missing\0');
  }
}

export function computeGitSnapshot(repoRoot = REPO_ROOT) {
  let head;
  try {
    head = execFileSync('/usr/bin/git', ['-C', repoRoot, 'rev-parse', 'HEAD'], { encoding: 'utf8', env: GIT_ENV }).trim();
  } catch (error) { throw new Error('无法读取当前 Git 完整提交 SHA'); }
  if (!HEAD_RE.test(head)) throw new Error('当前 Git HEAD 必须为完整 40 位 SHA');
  let statusBuffer;
  let diffBuffer;
  try {
    statusBuffer = execFileSync('/usr/bin/git', ['-C', repoRoot, 'status', '--porcelain=v1', '-z', '--untracked-files=all'], { encoding: 'buffer', env: GIT_ENV, maxBuffer: 128 * 1024 * 1024 });
    diffBuffer = execFileSync('/usr/bin/git', ['-C', repoRoot, 'diff', '--binary', '--no-ext-diff', 'HEAD', '--'], { encoding: 'buffer', env: GIT_ENV, maxBuffer: 256 * 1024 * 1024 });
  } catch (error) { throw new Error('无法读取当前 Git 脏状态/内容指纹'); }
  const dirty = statusBuffer.length > 0;
  const hash = crypto.createHash('sha256');
  hash.update('head:' + head + '\0');
  hash.update('dirty:' + (dirty ? '1' : '0') + '\0');
  hash.update(statusBuffer);
  hash.update('\0diff:\0');
  hash.update(diffBuffer);
  hash.update('\0untracked:\0');
  for (const rel of parseUntrackedPaths(statusBuffer)) hashLocalPath(repoRoot, rel, hash);
  return { head, dirty, digest: hash.digest('hex') };
}

export function snapshotGit(repoRoot = REPO_ROOT) {
  return computeGitSnapshot(repoRoot);
}

export function gitSnapshotsEqual(a, b) {
  if (!isValidGitSnapshot(a) || !isValidGitSnapshot(b)) return { ok: false, reasons: ['invalid-snapshot'] };
  const reasons = [];
  if (a.head !== b.head) reasons.push('head-changed');
  if (a.dirty !== b.dirty) reasons.push('dirty-changed');
  if (typeof a.digest === 'string' && typeof b.digest === 'string') {
    if (a.digest !== b.digest) reasons.push('content-digest-changed');
  } else if (a.dirty === true || b.dirty === true) {
    reasons.push('digest-missing');
  }
  return { ok: reasons.length === 0, reasons };
}

export function evaluateResumeGitCompatibility(oldGit, currentGit) {
  if (!isValidGitSnapshot(oldGit) || !isValidGitSnapshot(currentGit)) {
    return { ok: false, reason: 'invalid-snapshot', message: 'Git 状态快照无效（拒绝恢复）' };
  }
  if (oldGit.head !== currentGit.head) {
    return { ok: false, reason: 'head-changed', message: '当前完整 Git HEAD 与检查点不一致（拒绝恢复/拒绝复用）' };
  }
  if (oldGit.dirty !== currentGit.dirty) {
    return { ok: false, reason: 'dirty-changed', message: '当前工作树干净/脏状态与检查点不一致（拒绝恢复/拒绝复用）' };
  }
  if (oldGit.dirty === true) {
    if (typeof oldGit.digest !== 'string') {
      return { ok: false, reason: 'legacy-dirty-digest-missing', message: '旧检查点缺少脏树内容指纹，无法确认脏树内容未变（相同 dirty 布尔不足以证明），拒绝恢复/复用' };
    }
    if (typeof currentGit.digest !== 'string') {
      return { ok: false, reason: 'current-digest-missing', message: '当前脏树缺少内容指纹，无法确认脏树内容未变，拒绝恢复/复用' };
    }
    if (oldGit.digest !== currentGit.digest) {
      return { ok: false, reason: 'dirty-content-changed', message: '工作树仍为脏但内容指纹已变化（相同 dirty 布尔不代表内容未变），拒绝恢复/复用' };
    }
    return { ok: true, reason: null, message: null };
  }
  // 干净树：相同 HEAD 且干净；若双方都有 digest 则也必须一致（防止受控模拟中相同 dirty=false 但内容变化）
  if (typeof oldGit.digest === 'string' && typeof currentGit.digest === 'string' && oldGit.digest !== currentGit.digest) {
    return { ok: false, reason: 'clean-content-changed', message: '工作树保持干净但内容指纹变化，拒绝恢复/复用' };
  }
  return { ok: true, reason: null, message: null };
}

export function describeGitDrift(result) {
  const reasons = result && Array.isArray(result.reasons) ? result.reasons : [];
  const parts = [];
  if (reasons.includes('head-changed')) parts.push('完整 Git HEAD 已变化');
  if (reasons.includes('dirty-changed')) parts.push('工作树干净/脏状态已变化');
  if (reasons.includes('content-digest-changed')) parts.push('工作树内容指纹已变化（相同 dirty 布尔不代表内容未变）');
  if (reasons.includes('digest-missing')) parts.push('缺少工作树内容指纹');
  if (reasons.includes('invalid-snapshot')) parts.push('Git 快照无效');
  return parts.length ? parts.join('；') : 'Git 状态与快照不一致';
}
