/*
 * W11 子进程监督与脱敏日志/原子写入工具：
 * - 最小环境变量；不拼接 shell；取消/超时只终止本任务子进程组；
 * - 日志脱敏（路径/URL/凭据/控制字符/HTML 标记）并限制长度；不保存原始日志；
 * - 报告/检查点原子替换写入（0600），产物新文件拒绝覆盖。
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { spawn } from 'node:child_process';
import { StringDecoder } from 'node:string_decoder';

const SAFE_PATH = '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin';
const ACTIVE_CHILDREN = new Set();

export function sha256Buffer(buffer) { return crypto.createHash('sha256').update(buffer).digest('hex'); }
export function sha256Text(text) { return crypto.createHash('sha256').update(String(text), 'utf8').digest('hex'); }

export function buildMinimalEnv(tmpDir) {
  const home = path.resolve(tmpDir);
  return {
    PATH: SAFE_PATH,
    HOME: home,
    TMPDIR: home,
    TMP: home,
    TEMP: home,
    LANG: 'C',
    LC_ALL: 'C',
    PYTHONDONTWRITEBYTECODE: '1',
    PYTHONIOENCODING: 'utf-8'
  };
}

export function killChildTree(child, graceMs = 250) {
  if (!child || !child.pid) return;
  const pid = child.pid;
  const signalGroup = (sig) => {
    try { process.kill(-pid, sig); } catch (error) { try { child.kill(sig); } catch (inner) { /* 已退出 */ } }
  };
  signalGroup('SIGTERM');
  const timer = setTimeout(() => {
    try { process.kill(-pid, 'SIGKILL'); } catch (error) { try { child.kill('SIGKILL'); } catch (inner) { /* 已退出 */ } }
  }, graceMs);
  if (typeof timer.unref === 'function') timer.unref();
  try { child.once('close', () => clearTimeout(timer)); } catch (error) { /* 无事件 */ }
}

export function killAllTrackedChildren() {
  for (const child of Array.from(ACTIVE_CHILDREN)) killChildTree(child, 150);
  ACTIVE_CHILDREN.clear();
}

export function runBoundedProcess(options = {}) {
  const {
    command, args = [], cwd, env, timeoutMs = 120000, signal = null,
    maxOutputBytes = 262144, tmpDir = null, killGraceMs = 250,
    onStdoutLine = null, onStderrLine = null, maxLineBytes = 65536
  } = options;
  return new Promise((resolve) => {
    if (typeof command !== 'string' || !command || !Array.isArray(args) || !cwd || !env) {
      resolve({ exitCode: null, signal: null, timedOut: false, aborted: false, spawnError: { code: 'INVALID' }, durationMs: 0, stdout: '', stderr: '', outputLimitExceeded: false });
      return;
    }
    if (signal && signal.aborted) {
      resolve({ exitCode: null, signal: null, timedOut: false, aborted: true, spawnError: null, durationMs: 0, stdout: '', stderr: '', outputLimitExceeded: false });
      return;
    }
    const start = process.hrtime.bigint();
    let child = null;
    let settled = false;
    let timedOut = false;
    let aborted = false;
    let outputLimitExceeded = false;
    const stdoutChunks = [];
    const stderrChunks = [];
    let outputBytes = 0;
    let timer = null;
    let onAbort = null;
    let spawned = false;
    const lineLimit = Number.isInteger(maxLineBytes) && maxLineBytes >= 1024 ? Math.min(maxLineBytes, 1024 * 1024) : 65536;
    function makeLineReader(callback) {
      if (typeof callback !== 'function') return null;
      return { decoder: new StringDecoder('utf8'), buffer: '', skipped: false, callback: callback };
    }
    const stdoutLineReader = makeLineReader(onStdoutLine);
    const stderrLineReader = makeLineReader(onStderrLine);
    function invokeLine(reader, line) {
      if (typeof line !== 'string' || line.length === 0) return;
      try { reader.callback(line.endsWith('\r') ? line.slice(0, -1) : line); } catch (error) { /* 回调隔离，不影响子进程监督 */ }
    }
    function consumeLineText(reader, text) {
      if (!reader || !text) return;
      let remaining = text;
      for (;;) {
        const idx = remaining.indexOf('\n');
        if (idx === -1) {
          if (!reader.skipped) {
            reader.buffer += remaining;
            if (reader.buffer.length > lineLimit) { reader.buffer = ''; reader.skipped = true; }
          }
          return;
        }
        const part = remaining.slice(0, idx);
        remaining = remaining.slice(idx + 1);
        if (!reader.skipped) {
          reader.buffer += part;
          if (reader.buffer.length > lineLimit) { reader.buffer = ''; reader.skipped = true; }
        }
        if (!reader.skipped && reader.buffer.length > 0) invokeLine(reader, reader.buffer);
        reader.buffer = '';
        reader.skipped = false;
      }
    }
    function feedLineReader(reader, chunk) {
      if (!reader) return;
      let text;
      try { text = reader.decoder.write(chunk); } catch (error) { return; }
      consumeLineText(reader, text);
    }
    function flushLineReader(reader, allowResidual) {
      if (!reader) return;
      let tail = '';
      try { tail = reader.decoder.end(); } catch (error) { tail = ''; }
      if (tail) consumeLineText(reader, tail);
      if (allowResidual && !reader.skipped && reader.buffer.length > 0) invokeLine(reader, reader.buffer);
      reader.buffer = '';
      reader.skipped = false;
    }

    const finish = (extra = {}) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      if (signal && onAbort) { try { signal.removeEventListener('abort', onAbort); } catch (error) { /* 已移除 */ } }
      if (child) ACTIVE_CHILDREN.delete(child);
      const allowResidual = !outputLimitExceeded;
      flushLineReader(stdoutLineReader, allowResidual);
      flushLineReader(stderrLineReader, allowResidual);
      const durationMs = Number((Number(process.hrtime.bigint() - start) / 1e6).toFixed(3));
      const stdout = Buffer.concat(stdoutChunks).toString('utf8');
      const stderr = Buffer.concat(stderrChunks).toString('utf8');
      resolve(Object.assign({
        exitCode: null, signal: null, timedOut, aborted, spawnError: null,
        durationMs, stdout, stderr, outputLimitExceeded
      }, extra));
    };

    const timers = [];
    const scheduleKill = (why) => {
      if (why === 'timeout') timedOut = true;
      if (why === 'abort') aborted = true;
      if (!child) { finish(); return; }
      const gracefulMs = Number.isInteger(killGraceMs) && killGraceMs >= 100 ? Math.min(killGraceMs, 5000) : 250;
      killChildTree(child, gracefulMs);
      const hard = setTimeout(() => { if (!settled) finish({ exitCode: child.exitCode, signal: null }); }, Math.max(2500, gracefulMs + 1000));
      timers.push(hard);
      if (typeof hard.unref === 'function') hard.unref();
    };

    try {
      child = spawn(command, args, {
        cwd,
        env,
        shell: false,
        detached: process.platform !== 'win32',
        stdio: ['ignore', 'pipe', 'pipe']
      });
    } catch (error) {
      finish({ spawnError: { code: (error && error.code) ? String(error.code) : 'SPAWN' } });
      return;
    }
    ACTIVE_CHILDREN.add(child);
    if (typeof globalThis.__uAetheriaW13RegisterChildProcess === 'function') {
      try { globalThis.__uAetheriaW13RegisterChildProcess(child, 'w11-supervised-child'); } catch (error) { /* W13 钩子隔离 */ }
    }
    child.once('spawn', () => { spawned = true; });
    child.on('error', (error) => {
      if (!spawned) finish({ spawnError: { code: (error && error.code) ? String(error.code) : 'SPAWN' } });
    });
    const capture = (stream, target) => {
      if (stream.destroyed) return;
      stream.on('data', (chunk) => {
        if (outputLimitExceeded) return;
        const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
        if (outputBytes + buf.length > maxOutputBytes) {
          outputLimitExceeded = true;
          scheduleKill('limit');
          return;
        }
        outputBytes += buf.length;
        if (target === 'stdout') {
          stdoutChunks.push(buf);
          feedLineReader(stdoutLineReader, buf);
        } else {
          stderrChunks.push(buf);
          feedLineReader(stderrLineReader, buf);
        }
      });
    };
    capture(child.stdout, 'stdout');
    capture(child.stderr, 'stderr');
    if (timeoutMs > 0) {
      timer = setTimeout(() => scheduleKill('timeout'), timeoutMs);
    }
    if (signal) {
      onAbort = () => scheduleKill('abort');
      signal.addEventListener('abort', onAbort, { once: true });
    }
    child.once('close', (code, sig) => {
      for (const t of timers) clearTimeout(t);
      if (spawned) finish({ exitCode: typeof code === 'number' ? code : null, signal: sig || null });
      else finish({ spawnError: { code: 'SPAWN' } });
    });
  });
}

function safeFilter(text) {
  // 保持可读中文/ASCII 常见标点，其他不可控字符替换为 ?
  return text.replace(/[^\u4e00-\u9fffA-Za-z0-9\s.,:;!?()[\]{}_+\-=%/·，。；：！？（）【】《》“”‘’%、—–\n]/g, '?');
}

export function sanitizeLogText(raw, options = {}) {
  const maxBytes = options.maxBytes || 256 * 1024;
  const secrets = Array.isArray(options.secrets) ? options.secrets.filter((x) => typeof x === 'string' && x.length > 1) : [];
  let text = String(raw === undefined || raw === null ? '' : raw).slice(0, 2 * 1024 * 1024);
  text = text.replace(/\x1b\[[0-9;]*[A-Za-z]/g, '');
  text = text.replace(/\r\n/g, '\n').replace(/\r/g, '\n').replace(/\t/g, '  ');
  const sortedSecrets = secrets.slice().sort((a, b) => b.length - a.length);
  for (const secret of sortedSecrets) text = text.split(secret).join('[路径已脱敏]');
  const home = os.homedir();
  if (home && home.length > 1) text = text.split(home).join('[路径已脱敏]');
  text = text.replace(/\b(?:file|https?|ftp|ssh|data):\/\/[^\s"'<>]+/gi, '[地址已脱敏]');
  text = text.replace(/(?:^|[\s(（:：=])\/(?:Volumes|Users|private|tmp|etc|Applications|System|Library|var|opt|home|root)(?:\/[^\s"'<>]*)?/gi, (m) => (m.slice(0, 1) === '/' ? '' : m.slice(0, 1)) + '[路径已脱敏]');
  text = text.replace(/\/(?:Users|Volumes|private|tmp|etc|Applications|System|Library|var|opt|home|root)\/[^\s"'<>]+/g, '[路径已脱敏]');
  text = text.replace(/\b[A-Za-z]:[\\/][^\s"'<>]+/g, '[路径已脱敏]');
  text = text.replace(/(password|passwd|secret|token|api[_-]?key|authorization|cookie)\s*[:=]\s*\S+/gi, '$1=[凭据已脱敏]');
  text = text.replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, ' ');
  text = text.replace(/</g, '(').replace(/>/g, ')').replace(/\\/g, '/').replace(/`/g, '’').replace(/"/g, '”').replace(/'/g, '’');
  text = text.replace(/\u2028|\u2029/g, '\n');
  text = safeFilter(text);
  if (Buffer.byteLength(text, 'utf8') > maxBytes) {
    let out = text.slice(0, maxBytes);
    while (Buffer.byteLength(out, 'utf8') > maxBytes && out.length > 0) out = out.slice(0, Math.max(0, out.length - 128));
    text = out;
  }
  return text.trim();
}

export function excerptLog(logText, maxLen = 1200) {
  const text = String(logText || '').trim();
  if (!text) return '（无额外输出；仅记录状态摘要）';
  return text.length <= maxLen ? text : text.slice(0, maxLen);
}

export function atomicWriteFile(filePath, text, mode = 0o600) {
  const dir = path.dirname(filePath);
  const base = path.basename(filePath);
  const tmp = path.join(dir, '.' + base + '.' + process.pid + '.' + crypto.randomBytes(4).toString('hex') + '.tmp');
  let fd = null;
  try {
    fd = fs.openSync(tmp, 'wx', mode);
    fs.writeFileSync(fd, String(text));
    try { fs.fsyncSync(fd); } catch (error) { /* 尽力同步 */ }
    fs.closeSync(fd);
    fd = null;
    try { fs.chmodSync(tmp, mode); } catch (error) { /* 尽力设置 */ }
    fs.renameSync(tmp, filePath);
    try { fs.chmodSync(filePath, mode); } catch (error) { /* 尽力设置 */ }
  } catch (error) {
    if (fd !== null) { try { fs.closeSync(fd); } catch (inner) { /* 已关闭 */ } }
    try { fs.unlinkSync(tmp); } catch (inner) { /* 已清理 */ }
    throw error;
  }
}

export function writeNewFile(filePath, text, mode = 0o600) {
  const flags = fs.constants.O_WRONLY | fs.constants.O_CREAT | fs.constants.O_EXCL | (fs.constants.O_NOFOLLOW || 0);
  const fd = fs.openSync(filePath, flags, mode);
  try {
    fs.writeFileSync(fd, String(text));
    try { fs.fsyncSync(fd); } catch (error) { /* 尽力同步 */ }
  } finally {
    fs.closeSync(fd);
  }
  try { fs.chmodSync(filePath, mode); } catch (error) { /* 尽力设置 */ }
  return { bytes: fs.statSync(filePath).size, sha256: sha256Text(String(text)) };
}

export function ensureRealDir(dirPath, mode = 0o700) {
  const stat = fs.lstatSync(dirPath);
  if (stat.isSymbolicLink() || !stat.isDirectory()) throw new Error('directory-invalid');
  if ((stat.mode & 0o777) !== mode) { try { fs.chmodSync(dirPath, mode); } catch (error) { /* 继承权限 */ } }
  return dirPath;
}

export function safeRelativePath(ref) {
  if (typeof ref !== 'string' || ref.length < 1 || ref.length > 240 || ref.includes('\0')) return false;
  if (ref.startsWith('/') || ref.includes('\\') || ref.split('/').some((part) => part === '' || part === '.' || part === '..')) return false;
  return /^(?:artifacts|logs|inputs|evidence)\/[A-Za-z0-9._\/-]+$/.test(ref);
}

function realRunDir(runDir) {
  let stat;
  try { stat = fs.lstatSync(runDir); } catch (error) { throw new Error('run-dir-missing'); }
  if (stat.isSymbolicLink() || !stat.isDirectory()) throw new Error('run-dir-invalid');
  return fs.realpathSync(runDir);
}

function assertSafeComponents(baseReal, parts, options = {}) {
  let current = baseReal;
  const allowMissingTail = options.allowMissingTail !== false;
  let missing = false;
  for (let i = 0; i < parts.length; i += 1) {
    current = path.join(current, parts[i]);
    if (missing) continue;
    let st;
    try { st = fs.lstatSync(current); } catch (error) {
      if (error && error.code === 'ENOENT') {
        if (!allowMissingTail) throw new Error('path-missing');
        missing = true;
        continue;
      }
      throw new Error('path-stat-failed');
    }
    if (st.isSymbolicLink()) throw new Error('path-symlink');
    if (i < parts.length - 1 && !st.isDirectory()) throw new Error('path-component-not-dir');
    if (i === parts.length - 1 && !allowMissingTail && !st.isFile()) throw new Error('path-not-file');
  }
  return current;
}

export function resolveWithin(runDir, ref) {
  if (!safeRelativePath(ref)) throw new Error('path-invalid');
  const baseReal = realRunDir(runDir);
  const resolved = path.resolve(baseReal, ref);
  const relative = path.relative(baseReal, resolved);
  if (relative.startsWith('..') || path.isAbsolute(relative)) throw new Error('path-escape');
  const parts = ref.split('/');
  assertSafeComponents(baseReal, parts, { allowMissingTail: true });
  return resolved;
}

export function ensureDirWithin(runDir, relDir) {
  if (typeof relDir !== 'string' || relDir.length === 0 || relDir.includes('\0')) throw new Error('dir-invalid');
  const parts = relDir.split('/');
  if (parts.some((p) => p === '' || p === '.' || p === '..')) throw new Error('dir-invalid');
  const baseReal = realRunDir(runDir);
  let current = baseReal;
  for (const part of parts) {
    current = path.join(current, part);
    let st = null;
    try { st = fs.lstatSync(current); } catch (error) { if (!error || error.code !== 'ENOENT') throw new Error('dir-stat-failed'); }
    if (st) {
      if (st.isSymbolicLink()) throw new Error('path-symlink');
      if (!st.isDirectory()) throw new Error('path-component-not-dir');
    } else {
      fs.mkdirSync(current, { mode: 0o700 });
      try { fs.chmodSync(current, 0o700); } catch (error) { /* 尽力设置 */ }
    }
  }
  return current;
}

export function readTextFileWithin(runDir, ref, maxBytes = 4 * 1024 * 1024) {
  if (!safeRelativePath(ref)) throw new Error('path-invalid');
  const baseReal = realRunDir(runDir);
  const parts = ref.split('/');
  const full = assertSafeComponents(baseReal, parts, { allowMissingTail: false });
  const st = fs.lstatSync(full);
  if (st.isSymbolicLink() || !st.isFile()) throw new Error('path-not-file');
  if (st.size > maxBytes) throw new Error('file-too-large');
  const flags = fs.constants.O_RDONLY | (fs.constants.O_NOFOLLOW || 0);
  const fd = fs.openSync(full, flags);
  try {
    const fst = fs.fstatSync(fd);
    if (!fst.isFile() || fst.size > maxBytes) throw new Error('file-state-invalid');
    const buffer = fs.readFileSync(fd);
    return buffer.toString('utf8');
  } finally {
    fs.closeSync(fd);
  }
}
