/*
 * W05 受控白名单目标：独立 Node 进程，低负载周期执行真实 W 工作台核心逻辑
 * （校验样例与运行快照、W03 对比、W02 资源指标/指纹），并在进程内真实采样自身 CPU/RSS。
 * 仅由 monitor-run / w05-session 以固定白名单路径与数值参数启动；不接受任意命令或文件。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from './w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const TARGET_ID = 'W-MONITOR';

function parseInterval(argv) {
  let intervalMs = 500;
  for (let i = 0; i < argv.length; i += 1) {
    if (argv[i] === '--interval-ms' && i + 1 < argv.length) {
      const value = Number(argv[i + 1]);
      if (Number.isInteger(value) && value >= 100 && value <= 60000) intervalMs = value;
      i += 1;
    }
  }
  return intervalMs;
}

if (typeof process.send !== 'function') process.exit(1);

const intervalMs = parseInterval(process.argv.slice(2));
const workIntervalMs = Math.max(50, Math.min(250, Math.floor(intervalMs / 2)));
const logicalCpus = Math.max(1, typeof os.availableParallelism === 'function'
  ? os.availableParallelism()
  : (Array.isArray(os.cpus()) ? os.cpus().length : 1));

let core;
let rawSample;
let rawRunA;
let rawRunB;
try {
  core = loadWorkbenchCore();
  rawSample = JSON.parse(fs.readFileSync(path.join(ROOT, 'data', 'sample.json'), 'utf8'));
  rawRunA = JSON.parse(fs.readFileSync(path.join(ROOT, 'samples', 'runs', 'run-1.json'), 'utf8'));
  rawRunB = JSON.parse(fs.readFileSync(path.join(ROOT, 'samples', 'runs', 'run-2.json'), 'utf8'));
} catch (error) {
  process.send({ type: 'w05-error', code: 'w05-target-load-failed' });
  process.exit(1);
}

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

let workCycles = 0;
let lastWorkMs = 0;
let paused = false;
let stopped = false;
let sampleTimer = null;
let workTimer = null;
let previousCpu = null;
let previousWallMs = 0;
let lastSampleAtMs = 0;

function send(message, callback) {
  if (!process.connected) return false;
  try {
    process.send(message, callback);
    return true;
  } catch (error) {
    return false;
  }
}

function runWorkCycle() {
  const started = Date.now();
  const sampleValidated = core.validateDataset(clone(rawSample));
  if (!sampleValidated.ok) throw new Error('w05-target-sample-invalid');
  const runAValidated = core.validateDataset(clone(rawRunA));
  if (!runAValidated.ok) throw new Error('w05-target-run-a-invalid');
  const runBValidated = core.validateDataset(clone(rawRunB));
  if (!runBValidated.ok) throw new Error('w05-target-run-b-invalid');
  const summary = core.summarizeDataset(sampleValidated.dataset);
  if (summary.tasksTotal !== 9) throw new Error('w05-target-summary-invalid');
  const comparison = core.compareDatasets(runAValidated.dataset, runBValidated.dataset);
  if (!comparison.counts || comparison.counts.total <= 0) throw new Error('w05-target-compare-invalid');
  core.getResourceMetrics(runAValidated.dataset.resources.samples);
  core.fingerprintDataset(runBValidated.dataset);
  workCycles += 1;
  lastWorkMs = Math.max(0, Date.now() - started);
}

function cleanNumber(value) {
  if (!Number.isFinite(value)) return 0;
  return value === 0 ? 0 : value;
}

function takeSample(initial) {
  const nowMs = Date.now();
  if (nowMs <= lastSampleAtMs) return null;
  const cpu = process.cpuUsage();
  let cpuMicros;
  let wallMs;
  if (initial || !previousCpu) {
    cpuMicros = Math.max(0, cpu.user) + Math.max(0, cpu.system);
    wallMs = Math.max(1, Math.round(process.uptime() * 1000));
  } else {
    wallMs = nowMs - previousWallMs;
    if (wallMs <= 0) return null;
    cpuMicros = Math.max(0, cpu.user - previousCpu.user) + Math.max(0, cpu.system - previousCpu.system);
  }
  const rawCpuPct = (cpuMicros / (wallMs * 1000)) / logicalCpus * 100;
  const cpuPct = cleanNumber(Number(Math.min(100, Math.max(0, rawCpuPct)).toFixed(4)));
  const memoryMB = cleanNumber(Number((process.memoryUsage.rss() / 1000000).toFixed(2)));
  previousCpu = cpu;
  previousWallMs = nowMs;
  lastSampleAtMs = nowMs;
  return {
    type: 'w05-sample',
    at: new Date(nowMs).toISOString(),
    cpuPct,
    memoryMB,
    workCycles,
    workIntervalMs
  };
}

function clearSampleTimer() {
  if (sampleTimer) {
    clearInterval(sampleTimer);
    sampleTimer = null;
  }
}

function startSampleTimer() {
  clearSampleTimer();
  sampleTimer = setInterval(() => {
    if (paused || stopped) return;
    const record = takeSample(false);
    if (record) send(record);
  }, intervalMs);
}

function shutdown(code) {
  if (stopped) return;
  stopped = true;
  clearSampleTimer();
  if (workTimer) {
    clearInterval(workTimer);
    workTimer = null;
  }
  process.exit(code || 0);
}

function handleControl(message) {
  if (!message || message.type !== 'w05-control' || typeof message.action !== 'string') return;
  if (message.action === 'pause') {
    if (!paused && !stopped) {
      paused = true;
      clearSampleTimer();
      previousCpu = null;
      previousWallMs = 0;
    }
    send({ type: 'w05-paused' });
    return;
  }
  if (message.action === 'resume') {
    if (!paused && !stopped) {
      send({ type: 'w05-resumed' });
      return;
    }
    if (!stopped) {
      paused = false;
      previousCpu = process.cpuUsage();
      previousWallMs = Date.now();
      startSampleTimer();
    }
    send({ type: 'w05-resumed' });
    return;
  }
  if (message.action === 'stop') {
    clearSampleTimer();
    if (workTimer) {
      clearInterval(workTimer);
      workTimer = null;
    }
    stopped = true;
    send({ type: 'w05-stopped' }, () => {
      try { process.disconnect(); } catch (error) { /* ignore */ }
      process.exit(0);
    });
  }
}

process.on('message', handleControl);
process.on('disconnect', () => shutdown(0));
process.on('SIGTERM', () => shutdown(143));
process.on('SIGINT', () => shutdown(130));

try {
  runWorkCycle();
  send({
    type: 'w05-ready',
    target: TARGET_ID,
    logicalCpus,
    intervalMs,
    workIntervalMs
  });
  workTimer = setInterval(() => {
    if (stopped) return;
    try {
      runWorkCycle();
    } catch (error) {
      send({ type: 'w05-error', code: 'w05-target-work-failed' });
      shutdown(1);
    }
  }, workIntervalMs);
  const first = takeSample(true);
  if (first) send(first);
  startSampleTimer();
} catch (error) {
  send({ type: 'w05-error', code: 'w05-target-work-failed' });
  process.exit(1);
}
