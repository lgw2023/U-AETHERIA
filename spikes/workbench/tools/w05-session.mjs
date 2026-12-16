/*
 * W05 实时监控会话编排：受控浏览器实时视图 + 白名单 W 负载目标 + 单调计时 + 异常/暂停生命周期。
 * 真实采样流式写入 JSONL（内存有界）；结束时导出 ≤96 点脱敏快照与完整报告/完整性哈希；
 * 窗口关闭、信号、目标失败、控制超时均走同一清理与真实结果落盘路径，不覆盖已有文件。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import readline from 'node:readline';
import { spawn } from 'node:child_process';
import { performance } from 'node:perf_hooks';
import { fileURLToPath } from 'node:url';
import { openLivePage } from './w05-browser.mjs';
import {
  W05_DEFAULTS,
  normalizeThresholds,
  createAnomalyTracker,
  pushAnomalySample,
  closeActiveAnomaly,
  snapshotActiveAnomaly,
  buildMandatorySeqs,
  selectSnapshotIndices,
  downsamplePolicyFor,
  finishGraceMs,
  sampleStagnationLimitMs,
  initialSampleStallMs
} from './w05-core.mjs';
import { buildMonitorSnapshot } from './w05-snapshot.mjs';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
const TARGET_PATH = path.join(TOOLS_DIR, 'w05-target.mjs');
const MAX_CLOSED_ANOMALIES_FOR_FRAME = 11;
const MAX_REPORT_ANOMALIES = W05_DEFAULTS.maxReportAnomalies;
const MAX_LIVE_SAMPLES = W05_DEFAULTS.maxLiveSamples;
const MAX_SNAPSHOT_SAMPLES = W05_DEFAULTS.maxSnapshotSamples;
const START_TIMEOUT_MS = 5000;

async function exitWithin(target, timeoutMs) {
  if (!target || !target.exitPromise) return true;
  let timer = null;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => resolve(false), timeoutMs);
  });
  try {
    return await Promise.race([target.exitPromise.then(() => true), timeout]);
  } finally {
    if (timer) clearTimeout(timer);
  }
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function isValidIso(value) {
  return typeof value === 'string' && value.length <= 40 && Number.isFinite(Date.parse(value));
}

function cleanNumber(value, digits) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return 0;
  const rounded = Number(value.toFixed(digits));
  return rounded === 0 ? 0 : rounded;
}

function safeErrorCode(error) {
  if (error && typeof error.code === 'string' && /^w05-[a-z0-9-]+$/.test(error.code)) return error.code;
  if (error && error.code === 'ENOENT') return 'w05-file-missing';
  if (error && error.code === 'EEXIST') return 'w05-file-exists';
  if (error && error.code === 'EACCES' || error && error.code === 'EPERM') return 'w05-file-permission';
  return 'w05-runtime-error';
}

function sessionError(code, cause) {
  const error = new Error(code);
  error.code = code;
  if (cause) error.cause = cause;
  return error;
}

function createDefaultTarget(settings) {
  const child = spawn(process.execPath, [TARGET_PATH, '--interval-ms', String(settings.intervalMs)], {
    cwd: WORKBENCH_ROOT,
    env: {
      PATH: typeof process.env.PATH === 'string' ? process.env.PATH : '/usr/bin:/bin:/usr/sbin:/sbin',
      TMPDIR: os.tmpdir()
    },
    stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
    detached: process.platform !== 'win32'
  });
  let exited = false;
  let exitInfo = { code: null, signal: null };
  let resolveExit;
  const exitPromise = new Promise((resolve) => { resolveExit = resolve; });
  child.on('message', (message) => {
    try { settings.onMessage(message); } catch (error) { /* handled by session */ }
  });
  child.on('error', () => {
    if (!exited) {
      exited = true;
      exitInfo = { code: null, signal: null, error: true };
      resolveExit(exitInfo);
    }
  });
  child.on('exit', (code, signal) => {
    if (exited) return;
    exited = true;
    exitInfo = { code: code === null ? null : code, signal: signal || null };
    resolveExit(exitInfo);
    try { settings.onExit(exitInfo); } catch (error) { /* handled by session */ }
  });
  return {
    send(message) {
      if (!child.connected) return false;
      try { child.send(message); return true; } catch (error) { return false; }
    },
    sendSignal(signal) {
      if (exited) return;
      try {
        if (process.platform !== 'win32' && child.pid) process.kill(-child.pid, signal);
        else child.kill(signal);
      } catch (error) {
        try { child.kill(signal); } catch (killError) { /* ignore */ }
      }
    },
    async terminate() {
      if (exited) return;
      this.sendSignal('SIGKILL');
      await exitWithin(this, 1000);
    },
    exitPromise,
    isExited() { return exited; },
    getExit() { return exitInfo; }
  };
}

function sha256File(filePath) {
  return new Promise((resolve, reject) => {
    const hash = crypto.createHash('sha256');
    const stream = fs.createReadStream(filePath);
    stream.on('data', (chunk) => hash.update(chunk));
    stream.on('error', (error) => reject(error));
    stream.on('end', () => resolve(hash.digest('hex')));
  });
}

async function readSelectedSnapshotSamples(filePath, indices, expectedTotal) {
  const wanted = new Set(indices);
  const bySeq = new Map();
  let lineCount = 0;
  const input = fs.createReadStream(filePath, { encoding: 'utf8' });
  const reader = readline.createInterface({ input, crlfDelay: Infinity });
  try {
    for await (const line of reader) {
      if (!line) continue;
      lineCount += 1;
      let record;
      try {
        record = JSON.parse(line);
      } catch (error) {
        throw sessionError('w05-raw-evidence-corrupt');
      }
      if (!isPlainObject(record) || !Number.isInteger(record.seq)) {
        throw sessionError('w05-raw-evidence-corrupt');
      }
      if (wanted.has(record.seq)) {
        if (!isValidIso(record.at) || typeof record.cpuPct !== 'number' || typeof record.memoryMB !== 'number') {
          throw sessionError('w05-raw-evidence-corrupt');
        }
        bySeq.set(record.seq, { at: record.at, cpuPct: record.cpuPct, memoryMB: record.memoryMB });
      }
    }
  } finally {
    reader.close();
    input.destroy();
  }
  if (lineCount !== expectedTotal) throw sessionError('w05-raw-evidence-count-mismatch');
  const selected = [];
  for (const seq of indices) {
    const sample = bySeq.get(seq);
    if (!sample) throw sessionError('w05-snapshot-selection-missing');
    selected.push(sample);
  }
  return selected;
}

function writeJsonExclusive(filePath, value) {
  fs.writeFileSync(filePath, JSON.stringify(value, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
}

function appendLine(fd, value) {
  fs.writeSync(fd, JSON.stringify(value) + '\n');
}

export async function runMonitorSession(rawOptions, hooks = {}) {
  const options = {
    outputDir: rawOptions.outputDir,
    durationMs: rawOptions.durationMs,
    intervalMs: rawOptions.intervalMs,
    thresholds: normalizeThresholds(rawOptions.thresholds),
    headless: !!rawOptions.headless,
    screenshots: !!rawOptions.screenshots,
    locked: !!rawOptions.locked
  };
  if (!options.outputDir || !fs.existsSync(options.outputDir) || !fs.statSync(options.outputDir).isDirectory()) {
    throw sessionError('w05-output-dir-invalid');
  }
  if (!Number.isFinite(options.durationMs) || options.durationMs <= 0 || options.durationMs > 3600000) {
    throw sessionError('w05-duration-invalid');
  }
  if (!Number.isInteger(options.intervalMs) || options.intervalMs < 100 || options.intervalMs > 60000) {
    throw sessionError('w05-interval-invalid');
  }
  const openPage = typeof hooks.openLivePage === 'function' ? hooks.openLivePage : openLivePage;
  const spawnTarget = typeof hooks.spawnTarget === 'function' ? hooks.spawnTarget : createDefaultTarget;

  const paths = {
    samples: path.join(options.outputDir, 'samples.jsonl'),
    anomalies: path.join(options.outputDir, 'anomalies.jsonl'),
    snapshot: path.join(options.outputDir, 'snapshot.json'),
    report: path.join(options.outputDir, 'report.json'),
    screenshotDesktop: path.join(options.outputDir, 'live-desktop.png'),
    screenshotNarrow: path.join(options.outputDir, 'live-narrow.png')
  };
  for (const fixedPath of [paths.samples, paths.anomalies, paths.snapshot, paths.report, paths.screenshotDesktop, paths.screenshotNarrow]) {
    if (fs.existsSync(fixedPath)) throw sessionError('w05-file-exists');
  }

  let browserController = null;
  let browserClosed = false;
  let target = null;
  let samplesFd = null;
  let anomaliesFd = null;
  let rawFilesClosed = false;
  let statusTimer = null;
  let finished = false;
  let finishRequested = null;
  let resolveFinish;
  const finishPromise = new Promise((resolve) => { resolveFinish = resolve; });
  let startMono = null;
  let startWallMs = null;
  let startedAt = null;
  let logicalCpus = Math.max(1, typeof os.availableParallelism === 'function' ? os.availableParallelism() : 1);
  let targetReady = false;
  let targetInfo = null;
  let targetWorkCycles = 0;
  let targetWorkIntervalMs = null;
  let paused = false;
  let controlWaiter = null;
  let pageFailure = null;
  let liveFrameChain = Promise.resolve();
  let liveDiagnostics = null;
  let cspViolationCount = 0;
  let firstSampleResolve = null;
  const firstSamplePromise = new Promise((resolve) => { firstSampleResolve = resolve; });
  let currentSegment = 0;
  let segmentCount = 0;
  let sampleCount = 0;
  let pauseCount = 0;
  let closedAnomalyCount = 0;
  let anomaliesTruncated = false;
  const reportAnomalies = [];
  const recentClosedAnomalies = [];
  const recentSamples = [];
  let firstSample = null;
  let lastSample = null;
  let firstSampleMs = null;
  let lastSampleMs = null;
  let lastSampleAtMs = null;
  let firstSampleMonoMs = null;
  let lastSampleMonoMs = null;
  let lastSampleReceivedMonoMs = null;
  let targetReadyMonoMs = null;
  let globalCpuPeak = null;
  let globalMemoryPeak = null;
  let cpuSum = 0;
  let cpuCompensation = 0;
  let memorySum = 0;
  let memoryCompensation = 0;
  const anomalyTracker = createAnomalyTracker(options.thresholds, options.intervalMs);

  function safeFailure(code) {
    if (!finishRequested && !finished) requestFinish('failed', { errorCode: code });
  }

  function requestFinish(reason, extra) {
    if (finishRequested) return;
    const extraFields = extra || {};
    finishRequested = {
      reason,
      errorCode: typeof extraFields.errorCode === 'string' ? extraFields.errorCode : null,
      signal: typeof extraFields.signal === 'string' ? extraFields.signal : null,
      monoMs: performance.now(),
      wallMs: Date.now()
    };
    finishRequested.wallIso = new Date(finishRequested.wallMs).toISOString();
    if (typeof resolveFinish === 'function') resolveFinish(finishRequested);
  }

  function failInternal(code) {
    safeFailure(code);
  }

  function signalHandler(signal) {
    if (!finishRequested) requestFinish('interrupted', { signal });
  }
  const onSigint = () => signalHandler('SIGINT');
  const onSigterm = () => signalHandler('SIGTERM');
  process.on('SIGINT', onSigint);
  process.on('SIGTERM', onSigterm);

  function handleWindowClosed() {
    if (!finishRequested) requestFinish('window-closed');
  }

  function timestampCoverageMs() {
    return firstSample && lastSample ? Math.max(0, Math.round(lastSampleMs - firstSampleMs)) : 0;
  }

  function monotonicCoverageMs() {
    return firstSampleMonoMs !== null && lastSampleMonoMs !== null
      ? Math.max(0, Math.round(lastSampleMonoMs - firstSampleMonoMs))
      : 0;
  }

  function coverageSatisfied(durationMs) {
    return sampleCount > 0 &&
      timestampCoverageMs() >= durationMs &&
      monotonicCoverageMs() >= durationMs;
  }

  function computeDurationSatisfied(elapsedMs) {
    return elapsedMs >= options.durationMs && coverageSatisfied(options.durationMs);
  }

  function buildFrame(status, overrides) {
    const opts = overrides || {};
    const nowMono = typeof opts.monoMs === 'number' ? opts.monoMs : performance.now();
    const elapsedMs = startMono === null ? 0 : Math.max(0, Math.round(nowMono - startMono));
    const requestedDurationMs = options.durationMs;
    const remainingMs = requestedDurationMs > 0 ? Math.max(0, Math.round(requestedDurationMs - elapsedMs)) : null;
    const active = snapshotActiveAnomaly(anomalyTracker);
    const anomalies = recentClosedAnomalies.slice();
    if (active) anomalies.push(active);
    const anomalyCount = closedAnomalyCount + (active ? 1 : 0);
    const complete = typeof opts.complete === 'boolean'
      ? opts.complete
      : (status === 'limit-reached' || status === 'stopped');
    const durationSatisfied = typeof opts.durationSatisfied === 'boolean'
      ? opts.durationSatisfied
      : computeDurationSatisfied(elapsedMs);
    const metrics = sampleCount > 0 && globalCpuPeak && globalMemoryPeak ? {
      cpuAvg: cleanNumber(cpuSum / sampleCount, 4),
      cpuPeak: cleanNumber(globalCpuPeak.value, 4),
      cpuPeakAt: globalCpuPeak.at,
      memoryPeak: cleanNumber(globalMemoryPeak.value, 2),
      memoryPeakAt: globalMemoryPeak.at
    } : null;
    return {
      kind: 'w05-frame',
      version: 1,
      source: 'w05-monitor',
      mode: 'real-local',
      target: 'W-MONITOR',
      locked: options.locked,
      status,
      complete,
      durationSatisfied,
      startedAt: startedAt || new Date().toISOString(),
      endedAt: typeof opts.endedAt === 'string' ? opts.endedAt : null,
      elapsedMs,
      remainingMs,
      requestedDurationMs,
      intervalMs: options.intervalMs,
      logicalCpus,
      thresholds: { cpuPct: options.thresholds.cpuPct, memoryMB: options.thresholds.memoryMB },
      sampleCount,
      anomalyCount,
      pauseCount,
      segmentCount,
      lastSampleAt: lastSample ? lastSample.at : null,
      samples: recentSamples.map((sample) => ({
        seq: sample.seq,
        segment: sample.segment,
        at: sample.at,
        cpuPct: sample.cpuPct,
        memoryMB: sample.memoryMB
      })),
      anomalies: anomalies.map((item) => ({
        id: item.id,
        startAt: item.startAt,
        endAt: item.endAt,
        startSeq: item.startSeq,
        endSeq: item.endSeq,
        sampleCount: item.sampleCount,
        thresholds: { cpuPct: item.thresholds.cpuPct, memoryMB: item.thresholds.memoryMB },
        cpuPeak: { at: item.cpuPeak.at, value: item.cpuPeak.value, seq: item.cpuPeak.seq },
        memoryPeak: { at: item.memoryPeak.at, value: item.memoryPeak.value, seq: item.memoryPeak.seq },
        cpuBreached: item.cpuBreached,
        memoryBreached: item.memoryBreached,
        ongoing: item.ongoing
      })),
      metrics
    };
  }

  function enqueueLiveFrame(status, overrides) {
    if (!browserController || browserClosed || pageFailure) return;
    let frame;
    try {
      frame = buildFrame(status, overrides);
    } catch (error) {
      failInternal('live-frame-invalid');
      return;
    }
    liveFrameChain = liveFrameChain.then(async () => {
      if (!browserController || browserClosed || pageFailure || finishRequested) return;
      try {
        await browserController.applyFrame(frame);
      } catch (error) {
        if (finishRequested) return;
        const isClosed = error && error.message === 'page-closed';
        const code = isClosed ? 'page-closed' : 'live-frame-rejected';
        pageFailure = code;
        requestFinish(isClosed ? 'window-closed' : 'failed', { errorCode: code });
      }
    }).catch(() => { });
  }

  function registerClosedAnomaly(closed) {
    if (!closed) return;
    try {
      appendLine(anomaliesFd, closed);
    } catch (error) {
      failInternal('w05-anomaly-write-failed');
      return;
    }
    closedAnomalyCount += 1;
    if (reportAnomalies.length < MAX_REPORT_ANOMALIES) reportAnomalies.push(closed);
    else anomaliesTruncated = true;
    recentClosedAnomalies.push(closed);
    while (recentClosedAnomalies.length > MAX_CLOSED_ANOMALIES_FOR_FRAME) recentClosedAnomalies.shift();
  }

  function closeAnomalyAtCurrentSample() {
    try {
      const closed = closeActiveAnomaly(anomalyTracker);
      if (closed) registerClosedAnomaly(closed);
    } catch (error) {
      failInternal('w05-anomaly-close-failed');
    }
  }

  function processSampleMessage(message) {
    if (finishRequested || finished) return;
    if (!targetReady) { failInternal('w05-sample-before-ready'); return; }
    if (paused) return;
    if (typeof message.at !== 'string' || !isValidIso(message.at)) { failInternal('w05-invalid-sample'); return; }
    const atMs = Date.parse(message.at);
    if (typeof message.cpuPct !== 'number' || !Number.isFinite(message.cpuPct) || message.cpuPct < 0 || message.cpuPct > 100) {
      failInternal('w05-invalid-sample'); return;
    }
    if (typeof message.memoryMB !== 'number' || !Number.isFinite(message.memoryMB) || message.memoryMB < 0 || message.memoryMB > 65536) {
      failInternal('w05-invalid-sample'); return;
    }
    if (lastSampleAtMs !== null && atMs <= lastSampleAtMs) { failInternal('w05-sample-order'); return; }
    if (sampleCount >= 1000000) { failInternal('w05-sample-limit'); return; }
    if (Number.isInteger(message.workCycles) && message.workCycles >= 0) targetWorkCycles = message.workCycles;
    const sample = {
      seq: sampleCount,
      segment: currentSegment,
      at: message.at,
      cpuPct: cleanNumber(message.cpuPct, 4),
      memoryMB: cleanNumber(message.memoryMB, 2)
    };
    try {
      appendLine(samplesFd, sample);
    } catch (error) {
      failInternal('w05-sample-write-failed');
      return;
    }
    const receivedMonoMs = performance.now();
    sampleCount += 1;
    lastSampleAtMs = atMs;
    if (!firstSample) {
      firstSample = sample;
      firstSampleMs = atMs;
      firstSampleMonoMs = receivedMonoMs;
    }
    lastSample = sample;
    lastSampleMs = atMs;
    lastSampleMonoMs = receivedMonoMs;
    lastSampleReceivedMonoMs = receivedMonoMs;
    if (!globalCpuPeak || sample.cpuPct > globalCpuPeak.value) {
      globalCpuPeak = { at: sample.at, value: sample.cpuPct, seq: sample.seq };
    }
    if (!globalMemoryPeak || sample.memoryMB > globalMemoryPeak.value) {
      globalMemoryPeak = { at: sample.at, value: sample.memoryMB, seq: sample.seq };
    }
    const adjustedCpu = sample.cpuPct - cpuCompensation;
    const nextSum = cpuSum + adjustedCpu;
    cpuCompensation = (nextSum - cpuSum) - adjustedCpu;
    cpuSum = nextSum;
    const adjustedMemory = sample.memoryMB - memoryCompensation;
    const nextMemorySum = memorySum + adjustedMemory;
    memoryCompensation = (nextMemorySum - memorySum) - adjustedMemory;
    memorySum = nextMemorySum;
    recentSamples.push(sample);
    while (recentSamples.length > MAX_LIVE_SAMPLES) recentSamples.shift();
    try {
      const result = pushAnomalySample(anomalyTracker, sample);
      if (result.closed) registerClosedAnomaly(result.closed);
    } catch (error) {
      failInternal('w05-anomaly-update-failed');
      return;
    }
    if (sampleCount === 1 && typeof firstSampleResolve === 'function') firstSampleResolve('started');
    if (paused) return;
    enqueueLiveFrame('running');
    if (!finishRequested) checkTimedFinish();
  }

  function applyControlAck(action) {
    if (!controlWaiter || controlWaiter.action !== action) return;
    const waiter = controlWaiter;
    controlWaiter = null;
    clearTimeout(waiter.timeout);
    if (action === 'pause') {
      paused = true;
      pauseCount += 1;
      closeAnomalyAtCurrentSample();
      enqueueLiveFrame('paused');
      waiter.resolve({ ok: true, state: 'paused' });
    } else if (action === 'resume') {
      paused = false;
      currentSegment += 1;
      segmentCount = currentSegment + 1;
      lastSampleReceivedMonoMs = performance.now();
      enqueueLiveFrame('running');
      waiter.resolve({ ok: true, state: 'running' });
    }
  }

  function handleMessage(message) {
    try {
      if (!isPlainObject(message) || typeof message.type !== 'string') return;
      if (message.type === 'w05-ready') {
        if (targetReady) return;
        if (message.target !== 'W-MONITOR' ||
            !Number.isInteger(message.logicalCpus) || message.logicalCpus < 1 || message.logicalCpus > 1024 ||
            message.intervalMs !== options.intervalMs ||
            !Number.isInteger(message.workIntervalMs) || message.workIntervalMs < 50 || message.workIntervalMs > 60000) {
          failInternal('w05-target-ready-invalid');
          return;
        }
        targetReady = true;
        logicalCpus = message.logicalCpus;
        targetWorkIntervalMs = message.workIntervalMs;
        targetReadyMonoMs = performance.now();
        segmentCount = Math.max(segmentCount, 1);
        targetInfo = {
          target: 'W-MONITOR',
          logicalCpus: message.logicalCpus,
          intervalMs: message.intervalMs,
          workIntervalMs: message.workIntervalMs
        };
        return;
      }
      if (message.type === 'w05-error') {
        const code = typeof message.code === 'string' && /^w05-[a-z0-9-]+$/.test(message.code)
          ? message.code : 'w05-target-error';
        failInternal(code);
        return;
      }
      if (message.type === 'w05-paused') { applyControlAck('pause'); return; }
      if (message.type === 'w05-resumed') { applyControlAck('resume'); return; }
      if (message.type === 'w05-stopped') return;
      if (message.type === 'w05-sample') { processSampleMessage(message); return; }
    } catch (error) {
      failInternal('w05-message-handler-failed');
    }
  }

  function handleTargetExit(info) {
    if (finishRequested || finished) return;
    targetWorkCycles = targetWorkCycles;
    requestFinish('failed', { errorCode: 'w05-target-exited' });
  }

  function checkTimedFinish() {
    if (finishRequested || startMono === null) return;
    const nowMono = performance.now();
    const elapsed = nowMono - startMono;
    if (targetReady && !paused) {
      if (sampleCount === 0 && targetReadyMonoMs !== null &&
          nowMono - targetReadyMonoMs > initialSampleStallMs(options.intervalMs)) {
        requestFinish('failed', { errorCode: 'w05-sample-stagnant' });
        return;
      }
      if (sampleCount > 0 && lastSampleReceivedMonoMs !== null &&
          nowMono - lastSampleReceivedMonoMs > sampleStagnationLimitMs(options.intervalMs)) {
        requestFinish('failed', { errorCode: 'w05-sample-stagnant' });
        return;
      }
    }
    if (elapsed >= options.durationMs) {
      if (paused || coverageSatisfied(options.durationMs)) {
        requestFinish('limit-reached');
        return;
      }
      if (elapsed >= options.durationMs + finishGraceMs(options.intervalMs)) {
        requestFinish('failed', { errorCode: 'w05-coverage-incomplete' });
      }
    }
  }

  function onStatusTick() {
    if (finishRequested || !browserController || browserClosed || pageFailure) return;
    checkTimedFinish();
    if (finishRequested) return;
    enqueueLiveFrame(paused ? 'paused' : 'running');
  }

  async function control(action) {
    if (action !== 'pause' && action !== 'resume' && action !== 'stop') {
      return { ok: false, reason: 'invalid-action' };
    }
    if (finishRequested || finished) return { ok: false, reason: 'ended' };
    if (options.locked) return { ok: false, reason: 'locked' };
    if (!targetReady || !target) return { ok: false, reason: 'not-running' };
    if (action === 'stop') {
      requestFinish('stopped');
      return { ok: true, state: 'stopping' };
    }
    if (action === 'pause') {
      if (paused) return { ok: true, state: 'paused' };
      if (controlWaiter) return { ok: false, reason: 'busy' };
    }
    if (action === 'resume') {
      if (!paused) return { ok: true, state: 'running' };
      if (controlWaiter) return { ok: false, reason: 'busy' };
    }
    return new Promise((resolve) => {
      const timeout = setTimeout(() => {
        if (controlWaiter && controlWaiter.action === action) {
          const waiter = controlWaiter;
          controlWaiter = null;
          waiter.resolve({ ok: false, reason: 'control-timeout' });
          failInternal('w05-control-timeout');
        }
      }, 2500);
      controlWaiter = { action, resolve, timeout };
      if (!target.send({ type: 'w05-control', action })) {
        clearTimeout(timeout);
        controlWaiter = null;
        resolve({ ok: false, reason: 'target-disconnected' });
        failInternal('w05-target-disconnected');
      }
    });
  }

  let targetStopped = false;
  let stopResult = { exited: false, code: null, signal: null };

  async function stopTargetAndWait() {
    if (targetStopped) return stopResult;
    targetStopped = true;
    if (!target) {
      stopResult = { exited: true, code: null, signal: null };
      return stopResult;
    }
    let exitInfo = target.getExit ? target.getExit() : { code: null, signal: null };
    let exited = !!(target.isExited && target.isExited());
    if (!exited) {
      target.send({ type: 'w05-control', action: 'stop' });
      await exitWithin(target, 800);
      exited = !!(target.isExited && target.isExited());
    }
    if (!exited) {
      try { if (typeof target.sendSignal === 'function') target.sendSignal('SIGTERM'); } catch (error) { /* ignore */ }
      await exitWithin(target, 500);
      exited = !!(target.isExited && target.isExited());
    }
    if (!exited) {
      try { await target.terminate(); } catch (error) { /* ignore */ }
      await exitWithin(target, 800);
      exited = !!(target.isExited && target.isExited());
    }
    exitInfo = target.getExit ? target.getExit() : exitInfo;
    stopResult = {
      exited: !!exited,
      code: exitInfo && exitInfo.code !== undefined ? exitInfo.code : null,
      signal: exitInfo && exitInfo.signal ? exitInfo.signal : null
    };
    return stopResult;
  }

  function closeRawFiles() {
    if (samplesFd !== null) {
      try { fs.closeSync(samplesFd); } catch (error) { /* ignore */ }
      samplesFd = null;
    }
    if (anomaliesFd !== null) {
      try { fs.closeSync(anomaliesFd); } catch (error) { /* ignore */ }
      anomaliesFd = null;
    }
    rawFilesClosed = true;
  }

  async function finalizeSession() {
    if (finished) return null;
    finished = true;
    if (statusTimer) {
      clearInterval(statusTimer);
      statusTimer = null;
    }
    if (controlWaiter) {
      const waiter = controlWaiter;
      controlWaiter = null;
      clearTimeout(waiter.timeout);
      waiter.resolve({ ok: false, reason: 'ended' });
    }
    const requested = finishRequested || {
      reason: 'failed',
      errorCode: 'w05-runtime-error',
      signal: null,
      monoMs: performance.now(),
      wallMs: Date.now(),
      wallIso: new Date().toISOString()
    };
    const finalBaseEndedAt = requested.wallIso;
    await stopTargetAndWait();
    if (!paused) {
      // 主动结束（时限/停止/窗口关闭/信号/失败）时关闭仍开启的异常区间；如果持续命中则截止到最后真实样本。
      closeAnomalyAtCurrentSample();
    } else {
      // 暂停时已经在暂停点关闭活动区间，避免跨暂停合并。
      closeAnomalyAtCurrentSample();
    }
    closeRawFiles();
    if (samplesFd === null && anomaliesFd === null) rawFilesClosed = true;

    const finalMono = requested.monoMs;
    const elapsedMs = startMono === null ? 0 : Math.max(0, Math.round(finalMono - startMono));
    const wallDurationMs = startWallMs === null ? 0 : Math.max(0, requested.wallMs - startWallMs);
    const coverageMs = timestampCoverageMs();
    const monotonicCoverageMsValue = monotonicCoverageMs();
    const durationSatisfied = options.durationMs > 0
      ? (elapsedMs >= options.durationMs &&
        coverageMs >= options.durationMs &&
        monotonicCoverageMsValue >= options.durationMs)
      : true;
    const finalStartedAt = startedAt || requested.wallIso;
    const finalEndedAt = finalBaseEndedAt;
    const cleanReason = requested.reason === 'limit-reached' || requested.reason === 'stopped';
    const clockRegression = (startWallMs !== null && requested.wallMs < startWallMs) ||
      (lastSampleAtMs !== null && requested.wallMs < lastSampleAtMs - 1000);
    const durationExceedsFormat = elapsedMs > W05_DEFAULTS.snapshotFormatMaxDurationMs;
    const baseStatusMap = {
      'limit-reached': 'limit-reached',
      stopped: 'stopped',
      completed: 'completed',
      'window-closed': 'window-closed',
      interrupted: 'interrupted',
      failed: 'failed'
    };
    let finalStatus = baseStatusMap[requested.reason] || 'failed';
    let finalErrorCode = requested.errorCode || null;
    if (clockRegression) {
      finalStatus = 'failed';
      finalErrorCode = 'w05-clock-regression';
    } else if (durationExceedsFormat) {
      finalStatus = 'failed';
      finalErrorCode = 'w05-duration-exceeds-format';
    }
    const provisionalComplete = cleanReason && finalStatus !== 'failed';

    if (browserController) {
      try { await liveFrameChain; } catch (error) { /* ignore */ }
      if (!browserController.isClosed()) {
        try {
          const finalFrame = buildFrame(finalStatus, {
            monoMs: finalMono,
            endedAt: finalEndedAt,
            complete: provisionalComplete,
            durationSatisfied
          });
          await browserController.applyFrame(finalFrame);
        } catch (error) {
          if (!browserController.isClosed()) {
            finalStatus = 'failed';
            finalErrorCode = finalErrorCode || 'w05-final-frame-failed';
          }
        }
        if (options.screenshots && !browserController.isClosed()) {
          try {
            await browserController.screenshot(paths.screenshotDesktop, { width: 1440, height: 900 });
          } catch (error) { finalErrorCode = finalErrorCode || 'w05-screenshot-failed'; }
          try {
            await browserController.screenshot(paths.screenshotNarrow, { width: 390, height: 844 });
          } catch (error) { finalErrorCode = finalErrorCode || 'w05-screenshot-failed'; }
        }
      }
      try {
        cspViolationCount = await browserController.readCspViolationCount();
      } catch (error) { cspViolationCount = 0; }
      try { liveDiagnostics = browserController.getDiagnostics(); } catch (error) { liveDiagnostics = null; }
      try {
        await browserController.close();
        browserClosed = true;
      } catch (error) {
        browserClosed = false;
      }
    } else {
      browserClosed = true;
    }
    if (!rawFilesClosed) rawFilesClosed = true;
    const cleanupOk = stopResult.exited === true && rawFilesClosed === true && browserClosed === true;
    let finalComplete = false;
    if (!cleanupOk && cleanReason) {
      finalStatus = 'failed';
      finalErrorCode = finalErrorCode || 'w05-cleanup-failed';
    } else {
      finalComplete = cleanupOk && cleanReason && finalStatus !== 'failed';
    }
    let rawSamplesSha256 = null;
    let anomaliesSha256 = null;
    let snapshotSha256 = null;
    let snapshot = null;
    let snapshotSelection = null;
    let snapshotSamples = [];
    let snapshotError = null;
    const snapshotBlockedReason = clockRegression
      ? 'w05-clock-regression'
      : (durationExceedsFormat ? 'w05-duration-exceeds-format' : null);
    if (sampleCount > 0) {
      try {
        rawSamplesSha256 = await sha256File(paths.samples);
        anomaliesSha256 = await sha256File(paths.anomalies);
        if (snapshotBlockedReason) {
          throw sessionError(snapshotBlockedReason);
        }
        const mandatory = buildMandatorySeqs(sampleCount, {
          cpu: globalCpuPeak,
          memory: globalMemoryPeak
        }, reportAnomalies);
        const selection = selectSnapshotIndices(sampleCount, mandatory, MAX_SNAPSHOT_SAMPLES);
        snapshotSamples = await readSelectedSnapshotSamples(paths.samples, selection.indices, sampleCount);
        snapshotSelection = {
          policy: downsamplePolicyFor(sampleCount, snapshotSamples.length),
          mandatoryCount: selection.mandatoryCount,
          preservedMandatoryCount: selection.preservedMandatoryCount,
          omittedMandatoryCount: selection.omittedMandatoryCount,
          rawCount: sampleCount,
          snapshotCount: snapshotSamples.length,
          anomaliesTruncated
        };
        const built = buildMonitorSnapshot({
          startedAt: finalStartedAt,
          endedAt: finalEndedAt,
          durationMs: elapsedMs,
          status: finalStatus,
          complete: finalComplete,
          logicalCpus,
          intervalMs: options.intervalMs,
          thresholds: options.thresholds,
          rawSamplesSha256,
          rawSampleCount: sampleCount,
          snapshotSamples,
          anomalies: reportAnomalies,
          totalAnomalyCount: closedAnomalyCount,
          pauseCount
        });
        snapshot = built.snapshot;
        writeJsonExclusive(paths.snapshot, snapshot);
        snapshotSha256 = await sha256File(paths.snapshot);
      } catch (error) {
        snapshotError = safeErrorCode(error);
        finalErrorCode = finalErrorCode || snapshotError;
      }
    } else {
      anomaliesSha256 = await sha256File(paths.anomalies);
    }
    const screenshots = [];
    if (options.screenshots) {
      if (fs.existsSync(paths.screenshotDesktop)) {
        try { fs.chmodSync(paths.screenshotDesktop, 0o600); } catch (error) { /* ignore */ }
        screenshots.push('live-desktop.png');
      }
      if (fs.existsSync(paths.screenshotNarrow)) {
        try { fs.chmodSync(paths.screenshotNarrow, 0o600); } catch (error) { /* ignore */ }
        screenshots.push('live-narrow.png');
      }
    }
    const effectiveComplete = finalComplete && snapshotError === null;
    const reportStatus = effectiveComplete || !cleanReason
      ? finalStatus
      : (snapshotError ? 'failed' : finalStatus);
    const report = {
      tool: 'w05-monitor',
      version: 1,
      schemaVersionSnapshot: '1.0',
      mode: 'real-local',
      target: {
        id: 'W-MONITOR',
        scope: 'target-process',
        cpuBasis: 'logical-cpu-capacity-share',
        rssUnit: 'MB',
        logicalCpus,
        intervalMs: options.intervalMs,
        workIntervalMs: targetWorkIntervalMs,
        workCycles: targetWorkCycles
      },
      thresholds: { cpuPct: options.thresholds.cpuPct, memoryMB: options.thresholds.memoryMB },
      metrics: sampleCount > 0 && globalCpuPeak && globalMemoryPeak ? {
        cpuAvg: cleanNumber(cpuSum / sampleCount, 4),
        cpuPeak: cleanNumber(globalCpuPeak.value, 4),
        cpuPeakAt: globalCpuPeak.at,
        memoryAvg: cleanNumber(memorySum / sampleCount, 2),
        memoryPeak: cleanNumber(globalMemoryPeak.value, 2),
        memoryPeakAt: globalMemoryPeak.at
      } : null,
      startedAt: finalStartedAt,
      endedAt: finalEndedAt,
      elapsedMs,
      wallDurationMs,
      coverageMs,
      monotonicCoverageMs: monotonicCoverageMsValue,
      firstSampleAt: firstSample ? firstSample.at : null,
      lastSampleAt: lastSample ? lastSample.at : null,
      requestedDurationMs: options.durationMs,
      durationSatisfied,
      complete: effectiveComplete,
      status: reportStatus,
      reason: requested.reason,
      errorCode: finalErrorCode,
      signal: requested.signal,
      clockRegression,
      durationExceedsFormat,
      pauseCount,
      segmentCount,
      sampleCount,
      anomalyCount: closedAnomalyCount,
      anomaliesTruncated,
      anomalies: reportAnomalies,
      anomaliesFile: 'anomalies.jsonl',
      rawSamplesFile: 'samples.jsonl',
      snapshotFile: snapshot ? 'snapshot.json' : null,
      snapshotSampleCount: snapshot ? snapshotSamples.length : 0,
      downsampled: snapshot ? snapshotSamples.length < sampleCount : false,
      downsamplePolicy: snapshot ? downsamplePolicyFor(sampleCount, snapshotSamples.length) : 'none',
      snapshotSelection,
      snapshotError,
      integrity: {
        rawSamplesSha256,
        anomaliesSha256,
        snapshotSha256
      },
      liveView: {
        page: 'monitor.html',
        headless: options.headless,
        locked: options.locked,
        screenshotsRequested: options.screenshots,
        screenshots,
        framesApplied: liveDiagnostics ? liveDiagnostics.framesApplied : 0,
        externalRequestsBlocked: liveDiagnostics ? liveDiagnostics.externalRequestsBlocked : 0,
        localFileRequests: liveDiagnostics ? liveDiagnostics.localFileRequests : 0,
        pageErrors: liveDiagnostics ? liveDiagnostics.pageErrors : 0,
        consoleErrors: liveDiagnostics ? liveDiagnostics.consoleErrors : 0,
        cspViolationCount
      },
      cleanup: {
        targetExited: stopResult.exited === true,
        targetExitCode: stopResult.code,
        targetSignal: stopResult.signal,
        browserClosed: browserClosed === true,
        rawFilesClosed: rawFilesClosed === true,
        temporaryArtifactsRemoved: browserClosed === true && rawFilesClosed === true,
        finalFilesExclusive: true
      }
    };
    writeJsonExclusive(paths.report, report);
    let exitCode = 0;
    if (requested.reason === 'interrupted') exitCode = requested.signal === 'SIGINT' ? 130 : 143;
    else if (requested.reason === 'window-closed') exitCode = 2;
    else if (reportStatus === 'failed' || !effectiveComplete) exitCode = 4;
    else exitCode = 0;
    return {
      report,
      snapshot,
      snapshotSelection,
      paths,
      complete: effectiveComplete,
      status: reportStatus,
      exitCode
    };
  }

  async function forceCleanup() {
    if (statusTimer) {
      clearInterval(statusTimer);
      statusTimer = null;
    }
    if (controlWaiter) {
      const waiter = controlWaiter;
      controlWaiter = null;
      clearTimeout(waiter.timeout);
      waiter.resolve({ ok: false, reason: 'ended' });
    }
    if (!targetStopped && target) {
      try { await stopTargetAndWait(); } catch (error) { /* ignore */ }
    }
    try { closeRawFiles(); } catch (error) { /* ignore */ }
    if (browserController && !browserClosed) {
      try {
        await browserController.close();
        browserClosed = true;
      } catch (error) { /* ignore */ }
    }
  }

  try {
    browserController = await openPage({
      headless: options.headless,
      onWindowClosed: handleWindowClosed,
      onControl: control
    });
    if (finishRequested) {
      return await finalizeSession();
    }
    samplesFd = fs.openSync(paths.samples, 'wx', 0o600);
    anomaliesFd = fs.openSync(paths.anomalies, 'wx', 0o600);
    startWallMs = Date.now();
    startedAt = new Date(startWallMs).toISOString();
    startMono = performance.now();
    target = spawnTarget({
      intervalMs: options.intervalMs,
      onMessage: handleMessage,
      onExit: handleTargetExit
    });
    if (startMono === null) {
      startMono = performance.now();
      startWallMs = Date.now();
      startedAt = new Date(startWallMs).toISOString();
    }
    statusTimer = setInterval(onStatusTick, 500);
    let startTimeout = null;
    const startTimeoutPromise = new Promise((resolve) => {
      startTimeout = setTimeout(() => resolve('timeout'), START_TIMEOUT_MS);
    });
    const startOutcome = await Promise.race([
      firstSamplePromise,
      finishPromise.then(() => 'finished'),
      startTimeoutPromise
    ]);
    if (startTimeout) clearTimeout(startTimeout);
    if (startOutcome === 'timeout') {
      if (!finishRequested) requestFinish('failed', { errorCode: 'w05-target-start-timeout' });
      await finishPromise;
    } else if (startOutcome === 'finished') {
      await finishPromise;
    } else {
      if (typeof hooks.onControlReady === 'function') {
        try { hooks.onControlReady(control); } catch (error) { /* ignore */ }
      }
      await finishPromise;
    }
    return await finalizeSession();
  } catch (error) {
    if (!finishRequested) requestFinish('failed', { errorCode: safeErrorCode(error) });
    if (browserController && samplesFd !== null && anomaliesFd !== null && !finished) {
      try {
        return await finalizeSession();
      } catch (finalError) {
        await forceCleanup();
        throw finalError;
      }
    }
    await forceCleanup();
    throw error;
  } finally {
    process.removeListener('SIGINT', onSigint);
    process.removeListener('SIGTERM', onSigterm);
    await forceCleanup();
  }
}
