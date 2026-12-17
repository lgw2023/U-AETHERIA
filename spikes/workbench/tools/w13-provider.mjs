/*
 * W13 平台进程树采样适配器：
 * - macOS：固定 /usr/bin/python3 -I tools/w13-macos-proc.py 常驻助手；只采样调用方 W12 服务直接子进程根
 *   （helper 用 TBSDINFO 真实 ppid 校验，读取前后复核身份/存活防竞态；只读 rusage/taskinfo 必要字段）；
 * - Linux：只读自有根及后代 /proc 条目；先校验真实 stat ppid/starttime 身份再读 status/io，读取前后复核；
 *   时钟 tick 换算必须由真实 getconf 取得，无法取得显式缺测；不使用猜测页大小；
 * - 其他平台/助手不可用：显式缺测（不补零、不伪造）；不接收任意 PID/命令/路径。
 */
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawn, execFileSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const MODULE_DIR = path.dirname(fileURLToPath(import.meta.url));
export const W13_MACOS_HELPER_PATH = path.join(MODULE_DIR, 'w13-macos-proc.py');
export const W13_MAX_TREE_PROCESSES = 192;
export const W13_MAX_ROOTS = 32;
const MAX_PID = 4194304;
const MAX_ERRORS = 8;
const PYTHON_CANDIDATES = ['/usr/bin/python3', '/opt/homebrew/bin/python3', '/usr/local/bin/python3'];
const GETCONF_CANDIDATES = ['/usr/bin/getconf', '/bin/getconf'];

function safeErrorCode(value) {
  return typeof value === 'string' && /^[a-z0-9-]{1,48}$/.test(value) ? value : 'sampler-error';
}

function validPid(value) {
  return Number.isInteger(value) && value > 1 && value <= MAX_PID;
}

const PROCESS_KEYS = Object.freeze(['pid', 'parentPid', 'startToken', 'cpuTimeMs', 'rssBytes', 'threads', 'diskReadBytes', 'diskWriteBytes']);

function safeShapeProcess(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const keys = Object.keys(raw);
  if (keys.length !== PROCESS_KEYS.length || !PROCESS_KEYS.every((k) => Object.prototype.hasOwnProperty.call(raw, k))) return null;
  if (!validPid(raw.pid) || !validPid(raw.parentPid)) return null;
  if (typeof raw.startToken !== 'string' || !/^[0-9]{1,24}$/.test(raw.startToken)) return null;
  const cpuTimeMs = typeof raw.cpuTimeMs === 'number' && Number.isFinite(raw.cpuTimeMs) && raw.cpuTimeMs >= 0 && raw.cpuTimeMs <= 1e10 ? raw.cpuTimeMs : null;
  const rssBytes = Number.isInteger(raw.rssBytes) && raw.rssBytes >= 0 && raw.rssBytes <= 1e14 ? raw.rssBytes : null;
  const threads = Number.isInteger(raw.threads) && raw.threads >= 0 && raw.threads <= 100000 ? raw.threads : null;
  if (cpuTimeMs === null || rssBytes === null || threads === null) return null;
  const read = raw.diskReadBytes === null || raw.diskReadBytes === undefined ? null
    : (Number.isInteger(raw.diskReadBytes) && raw.diskReadBytes >= 0 && raw.diskReadBytes <= 1e15 ? raw.diskReadBytes : null);
  const write = raw.diskWriteBytes === null || raw.diskWriteBytes === undefined ? null
    : (Number.isInteger(raw.diskWriteBytes) && raw.diskWriteBytes >= 0 && raw.diskWriteBytes <= 1e15 ? raw.diskWriteBytes : null);
  if (raw.diskReadBytes !== null && raw.diskReadBytes !== undefined && read === null) return null;
  if (raw.diskWriteBytes !== null && raw.diskWriteBytes !== undefined && write === null) return null;
  return { pid: raw.pid, parentPid: raw.parentPid, startToken: raw.startToken, cpuTimeMs, rssBytes, threads, diskReadBytes: read, diskWriteBytes: write };
}

const SAMPLE_CLOCK_KEYS = Object.freeze(['source', 'unit', 'startTicks', 'endTicks', 'timebaseNumer', 'timebaseDenom', 'verified']);

function safeShapeSampleClock(raw) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const keys = Object.keys(raw);
  if (keys.length !== SAMPLE_CLOCK_KEYS.length || !SAMPLE_CLOCK_KEYS.every((k) => Object.prototype.hasOwnProperty.call(raw, k))) return null;
  if (raw.source !== 'mach_absolute_time' || raw.unit !== 'ticks') return null;
  if (typeof raw.startTicks !== 'string' || typeof raw.endTicks !== 'string') return null;
  if (!/^[0-9]{1,24}$/.test(raw.startTicks) || !/^[0-9]{1,24}$/.test(raw.endTicks)) return null;
  if (!Number.isInteger(raw.timebaseNumer) || raw.timebaseNumer < 1 || raw.timebaseNumer > 1e9) return null;
  if (!Number.isInteger(raw.timebaseDenom) || raw.timebaseDenom < 1 || raw.timebaseDenom > 1e9) return null;
  if (typeof raw.verified !== 'boolean') return null;
  try {
    const start = BigInt(raw.startTicks);
    const end = BigInt(raw.endTicks);
    if (start <= 0n || end < start) return null;
  } catch (error) { return null; }
  return {
    source: raw.source,
    unit: raw.unit,
    startTicks: raw.startTicks,
    endTicks: raw.endTicks,
    timebaseNumer: raw.timebaseNumer,
    timebaseDenom: raw.timebaseDenom,
    verified: raw.verified
  };
}

function normalizeProviderResult(raw, logicalCpusFallback = null) {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return { ok: false, error: 'invalid-result' };
  if (raw.ok !== true) return { ok: false, error: safeErrorCode(raw.error || 'sampler-error') };
  if (!Array.isArray(raw.processes) || raw.processes.length > W13_MAX_TREE_PROCESSES) return { ok: false, error: 'invalid-process-list' };
  const processes = [];
  const seenPids = new Set();
  for (const item of raw.processes) {
    const clean = safeShapeProcess(item);
    if (!clean || seenPids.has(clean.pid)) return { ok: false, error: 'invalid-process-record' };
    seenPids.add(clean.pid);
    processes.push(clean);
  }
  const missingRoots = [];
  if (raw.missingRoots !== undefined) {
    if (!Array.isArray(raw.missingRoots) || raw.missingRoots.length > W13_MAX_ROOTS) return { ok: false, error: 'invalid-missing-roots' };
    for (const x of raw.missingRoots) {
      if (!validPid(x)) return { ok: false, error: 'invalid-missing-roots' };
      if (!missingRoots.includes(x)) missingRoots.push(x);
    }
  }
  let errors = [];
  let errorsTruncated = raw.errorsTruncated === true;
  if (raw.errors !== undefined) {
    if (!Array.isArray(raw.errors)) return { ok: false, error: 'invalid-errors' };
    if (raw.errors.length > MAX_ERRORS) errorsTruncated = true;
    errors = raw.errors.filter((x) => typeof x === 'string' && /^[a-z0-9-]{1,48}$/.test(x)).slice(0, MAX_ERRORS);
    if (errors.length !== raw.errors.length) errorsTruncated = true;
  }
  const logicalCpus = Number.isInteger(raw.logicalCpus) && raw.logicalCpus >= 1 && raw.logicalCpus <= 1024
    ? raw.logicalCpus : (Number.isInteger(logicalCpusFallback) && logicalCpusFallback >= 1 && logicalCpusFallback <= 1024 ? logicalCpusFallback : null);
  let sampleClock = null;
  if (raw.sampleClock !== undefined && raw.sampleClock !== null) {
    sampleClock = safeShapeSampleClock(raw.sampleClock);
    if (sampleClock === null) return { ok: false, error: 'invalid-sample-clock' };
  }
  const helper = raw.helper && typeof raw.helper === 'object' && !Array.isArray(raw.helper)
    ? {
        cpuTimeMs: typeof raw.helper.cpuTimeMs === 'number' && Number.isFinite(raw.helper.cpuTimeMs) && raw.helper.cpuTimeMs >= 0 && raw.helper.cpuTimeMs <= 1e10 ? raw.helper.cpuTimeMs : null,
        rssBytes: Number.isInteger(raw.helper.rssBytes) && raw.helper.rssBytes >= 0 && raw.helper.rssBytes <= 1e14 ? raw.helper.rssBytes : null,
        threads: Number.isInteger(raw.helper.threads) && raw.helper.threads >= 0 && raw.helper.threads <= 100000 ? raw.helper.threads : null
      }
    : null;
  const callerPid = validPid(raw.callerPid) ? raw.callerPid : null;
  const helperPid = validPid(raw.helperPid) ? raw.helperPid : null;
  return {
    ok: true,
    source: String(raw.source || 'unknown'),
    platform: String(raw.platform || process.platform),
    method: String(raw.method || 'unknown'),
    logicalCpus,
    callerPid,
    helperPid,
    processes,
    missingRoots,
    errors,
    errorsTruncated,
    sampleClock,
    helper
  };
}

function validateOwnershipGraph(result, requestedRoots, callerPid, helperPid) {
  const rootSet = new Set(requestedRoots);
  const byPid = new Map();
  for (const p of result.processes) {
    if (p.pid === callerPid || (helperPid !== null && p.pid === helperPid)) return 'invalid-owned-process';
    byPid.set(p.pid, p);
  }
  for (const missing of result.missingRoots) {
    if (!rootSet.has(missing) || byPid.has(missing)) return 'invalid-missing-roots';
  }
  for (const root of requestedRoots) {
    const proc = byPid.get(root);
    if (!proc) {
      if (!result.missingRoots.includes(root)) return 'invalid-owned-root';
      continue;
    }
    if (proc.parentPid !== callerPid) return 'invalid-root-parent';
  }
  for (const proc of result.processes) {
    if (rootSet.has(proc.pid)) continue;
    if (!byPid.has(proc.parentPid)) return 'orphan-process';
    // 确认每个后代都能沿已核实 parentPid 链回到某个已请求根，拒绝可伪装的外挂链。
    let cursor = proc;
    let steps = 0;
    let reachesRoot = false;
    const seen = new Set();
    while (cursor && steps <= W13_MAX_TREE_PROCESSES) {
      if (seen.has(cursor.pid)) return 'process-parent-cycle';
      seen.add(cursor.pid);
      if (rootSet.has(cursor.pid)) { reachesRoot = cursor.parentPid === callerPid; break; }
      cursor = byPid.get(cursor.parentPid);
      steps += 1;
    }
    if (!reachesRoot) return 'invalid-owned-graph';
  }
  return null;
}

export class MacLibprocProvider {
  constructor(options = {}) {
    this.source = 'macos-libproc';
    this.platform = 'darwin';
    this.method = 'libproc.proc_pid_rusage_v4+proc_pidinfo_bsdinfo_taskinfo+proc_listchildpids';
    this.capabilities = { cpu: true, memory: true, threads: true, disk: true };
    this.callerPid = validPid(options.callerPid) ? options.callerPid : process.pid;
    this.logicalCpus = Number.isInteger(options.logicalCpus) && options.logicalCpus >= 1 && options.logicalCpus <= 1024
      ? options.logicalCpus : Math.max(1, Number(os.availableParallelism && os.availableParallelism()) || 1);
    this.pythonCandidates = Array.isArray(options.pythonCandidates) && options.pythonCandidates.length ? options.pythonCandidates : PYTHON_CANDIDATES;
    this.helperPath = options.helperPath || W13_MACOS_HELPER_PATH;
    this.timeoutMs = Number.isInteger(options.timeoutMs) && options.timeoutMs >= 200 && options.timeoutMs <= 10000 ? options.timeoutMs : 1800;
    this.maxRestarts = Number.isInteger(options.maxRestarts) && options.maxRestarts >= 0 && options.maxRestarts <= 3 ? options.maxRestarts : 1;
    this.child = null;
    this.generation = 0;
    this.buffer = '';
    this.pending = new Map();
    this.requestSeq = 0;
    this.started = false;
    this.restarts = 0;
    this.degradedReason = null;
    this.lastError = null;
    this.lastHelper = null;
    this.pythonPath = null;
    this.ready = false;
    this.readyPromise = null;
    this._readyResolve = null;
  }

  _pickPython() {
    for (const cand of this.pythonCandidates) {
      try { const st = fs.statSync(cand); if (st.isFile()) return cand; } catch (error) { /* 尝试下一个固定候选 */ }
    }
    return null;
  }

  _isChildAlive(child = this.child) {
    return Boolean(child && child.exitCode === null && child.signalCode === null && !child.killed);
  }

  _ensureHelper() {
    if (this._isChildAlive()) return true;
    if (this.degradedReason) return false;
    if (this.child) { this._invalidateChild('helper-exited'); }
    if (this.started) {
      if (this.restarts >= this.maxRestarts) {
        this.degradedReason = 'helper-unavailable';
        this.lastError = 'helper-unavailable';
        return false;
      }
      this.restarts += 1;
    }
    return this._startHelper();
  }

  _startHelper() {
    if (this._isChildAlive()) return true;
    const python = this._pickPython();
    if (!python) {
      this.degradedReason = 'python-runtime-unavailable';
      this.lastError = 'python-runtime-unavailable';
      this._failReady(false);
      return false;
    }
    this.pythonPath = python;
    const gen = ++this.generation;
    this.buffer = '';
    this.ready = false;
    this._readyResolve = null;
    this.readyPromise = new Promise((resolve) => { this._readyResolve = resolve; });
    let child;
    try {
      child = spawn(python, ['-I', this.helperPath], {
        cwd: MODULE_DIR,
        env: { PATH: '/usr/bin:/bin', LANG: 'C', LC_ALL: 'C', PYTHONDONTWRITEBYTECODE: '1', PYTHONIOENCODING: 'utf-8' },
        shell: false,
        stdio: ['pipe', 'pipe', 'ignore']
      });
    } catch (error) {
      this.lastError = 'helper-spawn-error';
      this.degradedReason = 'helper-spawn-error';
      this._failReady(false);
      return false;
    }
    this.child = child;
    this.started = true;
    child.stdin.on('error', () => {
      if (this.generation !== gen) return;
      this.lastError = 'helper-stdin-error';
      this._invalidateChild('helper-stdin-error');
    });
    child.stdout.on('error', () => {
      if (this.generation !== gen) return;
      this._invalidateChild('helper-stdout-error');
    });
    child.stdout.setEncoding('utf8');
    child.stdout.on('data', (chunk) => {
      if (this.generation !== gen) return;
      this._onData(gen, chunk);
    });
    child.on('error', () => {
      if (this.generation !== gen) return;
      this.degradedReason = 'helper-spawn-error';
      this._invalidateChild('helper-spawn-error');
    });
    const onExit = () => {
      if (this.generation !== gen || this.child !== child) return;
      this.generation += 1;
      this.child = null;
      this.ready = false;
      this.buffer = '';
      this._failPending('helper-exited');
      this._failReady(false);
      this.lastError = 'helper-exited';
    };
    child.once('exit', onExit);
    child.once('close', onExit);
    return true;
  }

  _onData(gen, chunk) {
    if (gen !== this.generation) return;
    if (this.buffer.length + chunk.length > 262144) {
      this._invalidateChild('helper-protocol-limit');
      return;
    }
    this.buffer += chunk;
    for (;;) {
      if (gen !== this.generation) return;
      const idx = this.buffer.indexOf('\n');
      if (idx === -1) break;
      const line = this.buffer.slice(0, idx).trim();
      this.buffer = this.buffer.slice(idx + 1);
      if (!line) continue;
      let parsed;
      try { parsed = JSON.parse(line); } catch (error) {
        this._invalidateChild('helper-invalid-json');
        return;
      }
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
        this._invalidateChild('helper-protocol-error');
        return;
      }
      if (parsed.ready === true) {
        if (parsed.timebaseOk === false) {
          this.degradedReason = 'timebase-unavailable';
          this.lastError = 'timebase-unavailable';
          this.capabilities = { cpu: false, memory: false, threads: false, disk: false };
          this._invalidateChild('timebase-unavailable');
          return;
        }
        // 真实 helper 必带 timebaseOk；兼容仅带 ready:true 的测试替身（真实 helper 若无法取 timebase 会显式 timebaseOk:false）。
        this.ready = true;
        if (this._readyResolve) { const resolve = this._readyResolve; this._readyResolve = null; resolve(true); }
        continue;
      }
      if (parsed.bye === true) continue;
      const requestId = typeof parsed.requestId === 'string' ? parsed.requestId : null;
      if (!requestId) continue; // 无请求 ID 的迟到/未知响应一律忽略，不移动队列
      const pending = this.pending.get(requestId);
      if (!pending) continue; // 超时/重启前的旧响应按 ID/generation 隔离丢弃，不移动队列
      this.pending.delete(requestId);
      if (pending.timer) clearTimeout(pending.timer);
      if (pending.generation !== gen || !this._isChildAlive() || this.child === null || pending.helperPid !== this.child.pid) {
        pending.resolve({ ok: false, error: 'stale-helper-response' });
        continue;
      }
      const normalized = normalizeProviderResult(parsed, this.logicalCpus);
      if (!normalized.ok) { pending.resolve(normalized); continue; }
      if (normalized.callerPid !== this.callerPid) { pending.resolve({ ok: false, error: 'caller-mismatch' }); continue; }
      const helperPid = Number.isInteger(parsed.helperPid) && validPid(parsed.helperPid) ? parsed.helperPid : null;
      if (helperPid === null || helperPid !== pending.helperPid) {
        // helper 响应必须由当前请求对应的 helper 进程产生；身份不符视为协议/伪装异常并隔离重启。
        pending.resolve({ ok: false, error: 'helper-identity-mismatch' });
        this._invalidateChild('helper-identity-mismatch');
        continue;
      }
      const ownershipError = validateOwnershipGraph(normalized, pending.roots, this.callerPid, helperPid);
      if (ownershipError) { pending.resolve({ ok: false, error: ownershipError }); continue; }
      normalized.helperPid = helperPid;
      pending.resolve(normalized);
    }
  }

  _failPending(code) {
    const safe = safeErrorCode(code);
    for (const pending of Array.from(this.pending.values())) {
      if (pending.timer) clearTimeout(pending.timer);
      pending.resolve({ ok: false, error: safe });
    }
    this.pending.clear();
  }

  _failReady(value) {
    if (this._readyResolve) { const resolve = this._readyResolve; this._readyResolve = null; resolve(value); }
    this.ready = false;
  }

  _invalidateChild(code) {
    const child = this.child;
    this.child = null;
    this.generation += 1;
    this.buffer = '';
    this.ready = false;
    const safe = safeErrorCode(code);
    this.lastError = safe;
    this._failPending(safe);
    this._failReady(false);
    if (!child) return;
    try { if (child.stdin && !child.stdin.destroyed) child.stdin.end(); } catch (error) { /* 忽略 EPIPE */ }
    try { child.kill('SIGTERM'); } catch (error) { /* 已退出 */ }
    const timer = setTimeout(() => { try { child.kill('SIGKILL'); } catch (error) { /* 已退出 */ } }, 600);
    if (typeof timer.unref === 'function') timer.unref();
  }

  async warmup() {
    if (this.ready && this._isChildAlive()) return true;
    if (this.degradedReason) return false;
    if (!this._ensureHelper()) return false;
    const readyPromise = this.readyPromise || Promise.resolve(false);
    let timer = null;
    const timeout = new Promise((resolve) => {
      timer = setTimeout(() => resolve(false), this.timeoutMs);
      if (typeof timer.unref === 'function') timer.unref();
    });
    const ok = await Promise.race([readyPromise, timeout]);
    if (timer) clearTimeout(timer);
    if (!ok) {
      if (!this.degradedReason) this.lastError = this.lastError || 'helper-start-timeout';
      if (this.child) this._invalidateChild(this.lastError === 'timebase-unavailable' ? 'timebase-unavailable' : 'helper-start-timeout');
      else this._failReady(false);
      return false;
    }
    return this.ready && this._isChildAlive();
  }

  async sample(roots) {
    if (!Array.isArray(roots) || roots.length === 0 || roots.length > W13_MAX_ROOTS) return { ok: false, error: 'invalid-roots' };
    const cleanRoots = [];
    for (const x of roots) {
      if (!validPid(x) || x === this.callerPid) return { ok: false, error: 'invalid-roots' };
      if (this.child && x === this.child.pid) return { ok: false, error: 'invalid-roots' };
      if (!cleanRoots.includes(x)) cleanRoots.push(x);
    }
    if (this.degradedReason) return { ok: false, error: this.degradedReason };
    if (!this.ready || !this._isChildAlive()) {
      const warmed = await this.warmup();
      if (!warmed) return { ok: false, error: this.degradedReason || this.lastError || 'helper-unavailable' };
    }
    const child = this.child;
    if (!this._isChildAlive(child) || !child.stdin || child.stdin.destroyed) {
      this._invalidateChild('helper-stdin-closed');
      return { ok: false, error: 'helper-stdin-closed' };
    }
    if (this.child && cleanRoots.includes(this.child.pid)) return { ok: false, error: 'invalid-roots' };
    const gen = this.generation;
    const requestId = 'r' + (++this.requestSeq);
    const result = await new Promise((resolve) => {
      let settled = false;
      const entry = {
        requestId,
        generation: gen,
        helperPid: child.pid,
        roots: cleanRoots.slice(),
        timer: null,
        resolve: (value) => {
          if (settled) return;
          settled = true;
          if (entry.timer) clearTimeout(entry.timer);
          resolve(value);
        }
      };
      entry.timer = setTimeout(() => {
        if (settled) return;
        this.lastError = 'helper-timeout';
        this._invalidateChild('helper-timeout');
        entry.resolve({ ok: false, error: 'helper-timeout' });
      }, this.timeoutMs);
      if (typeof entry.timer.unref === 'function') entry.timer.unref();
      this.pending.set(requestId, entry);
      const payload = JSON.stringify({ cmd: 'sample', requestId, callerPid: this.callerPid, roots: cleanRoots }) + '\n';
      try {
        child.stdin.write(payload, (error) => {
          if (!error) return;
          if (this.generation !== gen) return;
          if (this.pending.get(requestId) === entry) this.pending.delete(requestId);
          entry.resolve({ ok: false, error: 'helper-write-error' });
          this._invalidateChild('helper-write-error');
        });
      } catch (error) {
        if (this.pending.get(requestId) === entry) this.pending.delete(requestId);
        entry.resolve({ ok: false, error: 'helper-write-error' });
        this._invalidateChild('helper-write-error');
      }
    });
    if (result && result.ok) {
      if (result.helper) this.lastHelper = result.helper;
      this.lastError = null;
    } else if (result && result.error) {
      this.lastError = safeErrorCode(result.error);
    }
    return result;
  }

  async stop() {
    const child = this.child;
    this.child = null;
    this.generation += 1;
    this.ready = false;
    this.buffer = '';
    this._failPending('helper-stopped');
    this._failReady(false);
    if (!child) { this.lastError = null; return; }
    try { if (child.stdin && !child.stdin.destroyed) child.stdin.write(JSON.stringify({ cmd: 'quit' }) + '\n'); } catch (error) { /* 忽略 EPIPE */ }
    try { child.stdin.end(); } catch (error) { /* 已关闭 */ }
    try { child.kill('SIGTERM'); } catch (error) { /* 已退出 */ }
    await new Promise((resolve) => {
      let done = false;
      let hard = null;
      const finish = () => {
        if (done) return;
        done = true;
        if (hard) clearTimeout(hard);
        resolve();
      };
      hard = setTimeout(() => {
        try { child.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
        setTimeout(finish, 120);
      }, 700);
      if (typeof hard.unref === 'function') hard.unref();
      if (child.exitCode !== null || child.signalCode !== null) { finish(); return; }
      child.once('exit', finish);
      child.once('close', finish);
    });
    this.lastError = null;
    this.ready = false;
  }

  getRuntimeStatus() {
    return {
      source: this.source,
      platform: this.platform,
      method: this.method,
      capabilities: Object.assign({}, this.capabilities),
      alive: Boolean(this.ready && this._isChildAlive()),
      started: this.started,
      restarts: this.restarts,
      degradedReason: this.degradedReason,
      lastError: this.lastError,
      lastHelper: this.lastHelper ? Object.assign({}, this.lastHelper) : null
    };
  }
}

function detectLinuxClockTicks() {
  for (const cand of GETCONF_CANDIDATES) {
    try {
      const st = fs.statSync(cand);
      if (!st.isFile()) continue;
      const out = execFileSync(cand, ['CLK_TCK'], {
        encoding: 'utf8', timeout: 1000, maxBuffer: 1024,
        env: { PATH: '/usr/bin:/bin', LANG: 'C', LC_ALL: 'C' }
      }).trim();
      if (/^[0-9]{1,6}$/.test(out)) {
        const n = Number(out);
        if (Number.isInteger(n) && n >= 1 && n <= 100000) return n;
      }
    } catch (error) { /* 尝试下一个固定路径；不得猜测默认换算 */ }
  }
  return null;
}

export class LinuxProcfsProvider {
  constructor(options = {}) {
    this.source = 'linux-procfs';
    this.platform = 'linux';
    this.method = 'procfs(stat ppid/starttime + status VmRSS + io + task/children; CLK_TCK detected)';
    this.procRoot = typeof options.procRoot === 'string' && options.procRoot.startsWith('/') ? options.procRoot : '/proc';
    const injectedTicks = Number.isInteger(options.clockTicksPerSecond) && options.clockTicksPerSecond >= 1 && options.clockTicksPerSecond <= 100000
      ? options.clockTicksPerSecond : null;
    this.clockTicksPerSecond = injectedTicks !== null ? injectedTicks : (process.platform === 'linux' ? detectLinuxClockTicks() : null);
    this.logicalCpus = Number.isInteger(options.logicalCpus) && options.logicalCpus >= 1 && options.logicalCpus <= 1024
      ? options.logicalCpus : Math.max(1, Number(os.availableParallelism && os.availableParallelism()) || 1);
    this.capabilities = { cpu: this.clockTicksPerSecond !== null, memory: true, threads: true, disk: true };
    this.started = false;
    this.lastError = this.clockTicksPerSecond === null ? 'clock-tick-unavailable' : null;
    this.degradedReason = this.clockTicksPerSecond === null ? 'clock-tick-unavailable' : null;
    this.lastHelper = null;
  }

  _readText(pid, file) {
    try { return fs.readFileSync(`${this.procRoot}/${pid}/${file}`, 'utf8'); } catch (error) { return null; }
  }

  _readStat(pid) {
    const text = this._readText(pid, 'stat');
    if (!text) return null;
    const close = text.lastIndexOf(')');
    if (close < 0) return null;
    const fields = text.slice(close + 2).trim().split(/\s+/);
    if (fields.length < 22) return null;
    const state = fields[0];
    const ppid = Number(fields[1]);
    const utime = Number(fields[11]);
    const stime = Number(fields[12]);
    const numThreads = Number(fields[17]);
    const start = fields[19];
    if (!/^[A-Za-z]$/.test(state) || !Number.isInteger(ppid) || ppid <= 0 || ppid > MAX_PID) return null;
    if (!Number.isInteger(utime) || utime < 0 || !Number.isInteger(stime) || stime < 0) return null;
    if (!Number.isInteger(numThreads) || numThreads < 0 || numThreads > 100000) return null;
    if (!/^[0-9]{1,24}$/.test(start)) return null;
    return { state, ppid, utime, stime, numThreads, start };
  }

  _children(pid) {
    const taskRoot = `${this.procRoot}/${pid}/task`;
    let tids = [];
    try { tids = fs.readdirSync(taskRoot).filter((name) => /^[0-9]{1,10}$/.test(name)).slice(0, 64); } catch (error) { return { children: [], truncated: false }; }
    const out = [];
    let truncated = false;
    for (const tid of tids) {
      let text = null;
      try { text = fs.readFileSync(`${taskRoot}/${tid}/children`, 'utf8'); } catch (error) { text = null; }
      if (!text) continue;
      for (const part of text.trim().split(/\s+/)) {
        if (!/^[0-9]{1,10}$/.test(part)) continue;
        const child = Number(part);
        if (validPid(child) && !out.includes(child)) {
          if (out.length >= W13_MAX_TREE_PROCESSES) { truncated = true; break; }
          out.push(child);
        }
      }
      if (truncated) break;
    }
    return { children: out, truncated };
  }

  _readOwnedProcess(pid, expectedParent) {
    if (!validPid(pid) || pid === process.pid) return { info: null, reason: 'not-owned-process' };
    const pre = this._readStat(pid);
    if (!pre) return { info: null, reason: 'process-unavailable' };
    if (pre.state === 'Z' || pre.state === 'X' || pre.state === 'x') return { info: null, reason: 'process-unavailable' };
    if (pre.ppid !== expectedParent) return { info: null, reason: 'parent-mismatch' };
    const statusText = this._readText(pid, 'status');
    if (!statusText) return { info: null, reason: 'memory-unavailable' };
    const rssMatch = statusText.match(/^VmRSS:\s+([0-9]+)\s+kB$/m);
    if (!rssMatch) return { info: null, reason: 'memory-unavailable' }; // 不猜测页大小
    const rssKb = Number(rssMatch[1]);
    if (!Number.isFinite(rssKb) || rssKb < 0 || rssKb > 1e11) return { info: null, reason: 'memory-unavailable' };
    let diskReadBytes = null;
    let diskWriteBytes = null;
    const ioText = this._readText(pid, 'io');
    if (ioText) {
      const r = ioText.match(/^read_bytes:\s+([0-9]+)$/m);
      const w = ioText.match(/^write_bytes:\s+([0-9]+)$/m);
      if (r && w) {
        const rv = Number(r[1]); const wv = Number(w[1]);
        if (Number.isFinite(rv) && rv >= 0 && rv <= 1e15 && Number.isFinite(wv) && wv >= 0 && wv <= 1e15) {
          diskReadBytes = rv; diskWriteBytes = wv;
        }
      }
    }
    const post = this._readStat(pid);
    if (!post) return { info: null, reason: 'process-race' };
    if (post.ppid !== expectedParent || post.start !== pre.start || post.state === 'Z' || post.state === 'X' || post.state === 'x') {
      return { info: null, reason: 'process-race' };
    }
    if (post.utime + post.stime < pre.utime + pre.stime) return { info: null, reason: 'process-race' };
    if (this.clockTicksPerSecond === null) return { info: null, reason: 'clock-tick-unavailable' };
    const cpuTimeMs = ((post.utime + post.stime) * 1000) / this.clockTicksPerSecond;
    if (!Number.isFinite(cpuTimeMs) || cpuTimeMs < 0 || cpuTimeMs > 1e10) return { info: null, reason: 'process-race' };
    return {
      info: {
        pid,
        parentPid: post.ppid,
        startToken: String(post.start),
        cpuTimeMs: Math.round(cpuTimeMs * 1000) / 1000,
        rssBytes: Math.round(rssKb * 1024),
        threads: post.numThreads,
        diskReadBytes,
        diskWriteBytes
      },
      reason: null
    };
  }

  _appendError(state, code) {
    const safe = safeErrorCode(code);
    if (state.errors.includes(safe)) return;
    if (state.errors.length >= MAX_ERRORS) { state.truncated = true; return; }
    state.errors.push(safe);
    if (state.errors.length >= MAX_ERRORS) state.truncated = true;
  }

  async sample(roots) {
    if (!Array.isArray(roots) || roots.length === 0 || roots.length > W13_MAX_ROOTS) return { ok: false, error: 'invalid-roots' };
    const clean = [];
    for (const root of roots) {
      if (!validPid(root) || root === process.pid) return { ok: false, error: 'invalid-roots' };
      if (!clean.includes(root)) clean.push(root);
    }
    this.started = true;
    if (this.clockTicksPerSecond === null) {
      this.lastError = 'clock-tick-unavailable';
      return { ok: false, error: 'clock-tick-unavailable' };
    }
    try {
      const errors = { errors: [], truncated: false };
      const missingRoots = [];
      const prevalidated = [];
      for (const root of clean) {
        const ident = this._readStat(root);
        if (!ident) { missingRoots.push(root); continue; }
        if (ident.state === 'Z' || ident.state === 'X' || ident.state === 'x') { missingRoots.push(root); continue; }
        if (ident.ppid !== process.pid) return { ok: false, error: 'not-owned-root' };
        prevalidated.push(root);
      }
      const seen = new Set();
      const rootOwner = new Map();
      const processes = [];
      const queue = prevalidated.map((root) => ({ pid: root, expectedParent: process.pid, depth: 0, root }));
      let head = 0;
      while (head < queue.length) {
        const item = queue[head];
        head += 1;
        if (seen.has(item.pid)) continue;
        if (seen.size >= W13_MAX_TREE_PROCESSES) { this._appendError(errors, 'process-limit'); errors.truncated = true; break; }
        const read = this._readOwnedProcess(item.pid, item.expectedParent);
        if (!read.info) {
          if (read.reason === 'not-owned-process') {
            if (item.depth === 0) return { ok: false, error: 'not-owned-root' };
            this._appendError(errors, 'invalid-child-pid');
          } else if (read.reason === 'parent-mismatch') {
            if (item.depth === 0) return { ok: false, error: 'not-owned-root' };
            this._appendError(errors, 'child-parent-mismatch');
          } else if (read.reason === 'process-unavailable') {
            if (item.depth === 0 && !missingRoots.includes(item.pid)) missingRoots.push(item.pid);
          } else {
            this._appendError(errors, read.reason || 'process-race');
            if (item.depth === 0 && !missingRoots.includes(item.pid)) missingRoots.push(item.pid);
          }
          continue;
        }
        seen.add(item.pid);
        rootOwner.set(item.pid, item.root);
        processes.push(read.info);
        if (item.depth < 24) {
          const kids = this._children(item.pid);
          if (kids.truncated) { this._appendError(errors, 'child-list-limit'); errors.truncated = true; }
          for (const child of kids.children) {
            if (child === process.pid) { this._appendError(errors, 'invalid-child-pid'); continue; }
            if (!seen.has(child)) queue.push({ pid: child, expectedParent: item.pid, depth: item.depth + 1, root: item.root });
          }
        } else {
          const kids = this._children(item.pid);
          if (kids.children.length > 0) this._appendError(errors, 'tree-depth-limit');
        }
      }
      // 返回前复核根身份/存活/ppid；失败则移除该根整棵树。
      const racedRoots = new Set();
      for (const root of prevalidated) {
        if (!processes.some((p) => rootOwner.get(p.pid) === root)) continue;
        const rootProc = processes.find((p) => p.pid === root);
        const after = this._readStat(root);
        if (!after || after.ppid !== process.pid || after.start !== rootProc.startToken || after.state === 'Z' || after.state === 'X') {
          racedRoots.add(root);
          this._appendError(errors, 'root-race');
          if (!missingRoots.includes(root)) missingRoots.push(root);
        }
      }
      const finalProcesses = racedRoots.size
        ? processes.filter((p) => !racedRoots.has(rootOwner.get(p.pid)))
        : processes;
      return {
        ok: true,
        source: this.source,
        platform: this.platform,
        method: this.method,
        logicalCpus: this.logicalCpus,
        callerPid: process.pid,
        helperPid: null,
        processes: finalProcesses,
        missingRoots,
        errors: errors.errors.slice(0, MAX_ERRORS),
        errorsTruncated: Boolean(errors.truncated),
        helper: null
      };
    } catch (error) {
      this.lastError = 'procfs-read-error';
      return { ok: false, error: this.lastError };
    }
  }

  async warmup() {
    if (this.clockTicksPerSecond === null) {
      this.lastError = 'clock-tick-unavailable';
      return false;
    }
    return true;
  }

  async stop() {}

  getRuntimeStatus() {
    return {
      source: this.source,
      platform: this.platform,
      method: this.method,
      capabilities: Object.assign({}, this.capabilities),
      alive: false,
      started: this.started,
      restarts: 0,
      degradedReason: this.degradedReason,
      lastError: this.lastError,
      lastHelper: null
    };
  }
}

class UnavailableProvider {
  constructor(options = {}) {
    this.source = 'unavailable';
    this.platform = process.platform;
    this.method = 'none';
    this.capabilities = { cpu: false, memory: false, threads: false, disk: false };
    this.degradedReason = options.reason || 'platform-sampler-unavailable';
    this.lastError = this.degradedReason;
  }
  async sample() { return { ok: false, error: this.degradedReason }; }
  async warmup() { return false; }
  async stop() {}
  getRuntimeStatus() {
    return {
      source: this.source,
      platform: this.platform,
      method: this.method,
      capabilities: Object.assign({}, this.capabilities),
      alive: false,
      started: false,
      restarts: 0,
      degradedReason: this.degradedReason,
      lastError: this.lastError,
      lastHelper: null
    };
  }
}

export function createDefaultW13Provider(options = {}) {
  if (options.provider) return options.provider;
  if (options.platform && options.platform !== process.platform) {
    return new UnavailableProvider({ reason: 'platform-override-unavailable' });
  }
  const shared = {};
  for (const key of ['callerPid', 'logicalCpus', 'pythonCandidates', 'helperPath', 'timeoutMs', 'maxRestarts', 'clockTicksPerSecond', 'procRoot']) {
    if (options[key] !== undefined) shared[key] = options[key];
  }
  if (process.platform === 'darwin') return new MacLibprocProvider(shared);
  if (process.platform === 'linux') return new LinuxProcfsProvider(shared);
  return new UnavailableProvider({ reason: 'platform-sampler-unavailable' });
}
