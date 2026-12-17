/*
 * W13 实时性能监控与跨工程可观测性核心：
 * - 仅对 W12 显式启动的白名单任务的自有子进程树采样（CPU/内存/线程/平台磁盘 I/O）；
 * - CPU 为逻辑核容量占比（100%=全部逻辑核），RSS 为进程树常驻内存合计（十进制 MB），
 *   CPU 时间为任务树累计毫秒；缺测一律 null 并计数，绝不当 0；
 * - 历史/样本/告警/并发/报告有界；分析仅作观测提示，不把疑似增长断言为泄漏；
 * - 不接收任意 PID/命令/路径，不读取全机进程私有信息，不联网。
 */
import os from 'node:os';
import crypto from 'node:crypto';
import { loadW11Core } from './w11-core-loader.mjs';
import { createDefaultW13Provider } from './w13-provider.mjs';
import { runWithW13TaskContext } from './w13-process-tracker.mjs';

const { w11: W11 } = loadW11Core();

export const W13_STATE_FORMAT = 'u-aetheria-w13-state';
export const W13_SNAPSHOT_FORMAT = 'u-aetheria-w13-monitor-snapshot';
export const W13_FORMAT_VERSION = '1.0';
export const W13_TASK_ID_RE = /^w12t-[0-9a-f]{16}$/;
export const W13_ACTIONS = Object.freeze(['run-line', 'run-patrol', 'run-w11-full', 'w11-resume', 'w11-verify']);
export const W13_LINES = Object.freeze(['A', 'R', 'H', 'iOS', 'W', 'V', 'T', 'D']);
export const W13_NOT_INTEGRATED_LINES = Object.freeze(['V', 'T', 'D']);
export const W13_DEFAULT_SAMPLE_INTERVAL_MS = 100;
export const W13_MIN_SAMPLE_INTERVAL_MS = 100;
export const W13_MAX_SAMPLE_INTERVAL_MS = 5000;
export const W13_MAX_SAMPLES_PER_TASK = 480;
export const W13_DEFAULT_HISTORY_LIMIT = 40;
export const W13_MAX_EXPORT_BYTES = 2 * 1024 * 1024;
export const W13_MAX_ROOTS_PER_TASK = 16;
export const W13_DEFAULT_BUDGETS = Object.freeze({
  cpuPct: 80,
  rssMB: 512,
  threads: 128
});
export const W13_SAMPLE_KEYS = Object.freeze([
  'seq', 'at', 'monoMs', 'actualIntervalMs', 'quality', 'missingReason',
  'processCount', 'rootCount', 'threadCount', 'cpuPct', 'cpuTimeMs', 'rssMB',
  'diskAvailable', 'diskReadBytes', 'diskWriteBytes'
]);
export const W13_PEAK_KEYS = Object.freeze([
  'cpuPct', 'cpuAt', 'rssMB', 'rssAt', 'threads', 'threadsAt',
  'processCount', 'processAt', 'cpuTimeMs', 'diskReadBytes', 'diskWriteBytes', 'diskAvailable'
]);
export const W13_AGGREGATE_KEYS = Object.freeze([
  'observedSampleCount', 'storedSampleCount', 'validSampleCount', 'okSampleCount',
  'partialSampleCount', 'missingSampleCount', 'diskAvailableSampleCount', 'diskMissingSampleCount',
  'samplesTruncated', 'actualIntervalMinMs', 'actualIntervalMaxMs', 'actualIntervalMeanMs',
  'maxGapMs', 'coverageMs', 'coverageRatio', 'taskDurationMs', 'cpuMeanPct', 'rssMeanMB'
]);
export const W13_GROWTH_KEYS = Object.freeze([
  'suspected', 'metric', 'sampleCount', 'validSampleCount', 'spanMs', 'startMB', 'endMB',
  'deltaMB', 'slopeMBPerSec', 'positiveDeltaRatio', 'r2', 'basis', 'note'
]);
export const W13_ALERT_KEYS = Object.freeze([
  'id', 'kind', 'metric', 'severity', 'threshold', 'peak', 'exceedSampleCount',
  'firstAt', 'lastAt', 'message', 'deduped'
]);
export const W13_ALERT_STATS_KEYS = Object.freeze([
  'rawExceedances', 'rawMissingSamples', 'rawEvents', 'emittedAlerts', 'suppressed', 'policy'
]);
export const W13_INTEGRITY_KEYS = Object.freeze([
  'rejectedPidReuse', 'rejectedCrossTask', 'rejectedForeignProcesses', 'providerErrors'
]);
export const W13_SOURCE_KEYS = Object.freeze([
  'provider', 'platform', 'method', 'scope', 'cpuBasis', 'rssUnit', 'clock',
  'logicalCpus', 'plannedIntervalMs', 'diskCapability'
]);
export const W13_POST_RESOURCE_KEYS = Object.freeze([
  'basis', 'measurementTiming', 'durationMs', 'cpuAvailable', 'cpuBasis', 'cpuAvgPct', 'cpuTimeMs',
  'logicalCpus', 'memoryAvailable', 'memoryBasis', 'memoryPeakMB', 'rssUnit', 'resourceScope',
  'resourceMethod', 'note'
]);
export const W13_TASK_KEYS = Object.freeze([
  'taskId', 'action', 'line', 'project', 'projects', 'label', 'state', 'outcome',
  'startedAt', 'finishedAt', 'durationMs', 'stopReason', 'source', 'limits', 'budgets',
  'samples', 'sampleCountObserved', 'sampleCountStored', 'missingSampleCount', 'partialSampleCount',
  'validSampleCount', 'samplesTruncated', 'peaks', 'aggregates', 'growth', 'alerts', 'alertStats',
  'integrity', 'postRunResource', 'limitations', 'updatedAt'
]);
export const W13_LIMITATIONS = Object.freeze([
  'W13 只采样本次 W12 本机回环服务显式启动的白名单任务自有子进程树，不接受任意 PID、命令、路径或扩权，不采集其他任务/全机进程私有信息。',
  '采集源为平台进程接口（macOS libproc rusage/taskinfo/childpids；Linux 自有根及后代 procfs）；平台/助手缺测时字段为 null 并计入缺测，绝不当 0。',
  'CPU 为进程树合计逻辑核容量占比（100%=全部逻辑核，cpuBasis=logical-cpu-capacity-share），不是整机 CPU；RSS 为自有进程常驻内存合计（十进制 MB，共享页可能重复计入），不代表整机可用内存。',
  '实际采样间隔由单调时钟记录（clock=monotonic(hrtime.bigint)+wall(Date.now)）；首个有效样本仅建立每进程累计基线（cpuPct=null、partial/cpu-baseline，绝不用极短注册间隔除累计 CPU）；后续已见进程按自身最后观测以来的 CPU 增量除以该进程单调间隔并按逻辑核容量归一求和；缺失后重现保留基线只取增量，缺测不重复累计；采样粒度/极短任务可能漏掉极短进程切换，覆盖保留实际不补点。',
  '从第二点起，可确认在上一有效采样点之后新创建的后代按完整有效采样窗口计入首次累计 CPU（macOS 用同域已验证 mach_absolute_time/startToken 或上一轮完整遍历+可靠归属确认）；无法确认的新生后代标 partial/new-descendant-unverified 且不计入本次树占比，可能低估，不把监督/父进程 CPU 当整树 CPU。',
  '平台磁盘 I/O 来自自有进程累计字节（macOS libproc ri_diskio_bytesread/written；Linux 自有 procfs io），字段不可用时显式缺测；W13 实时采样与 W12/W07 任务结束后 rusage 汇总严格分开，不互相替代。',
  '预算告警按任务/指标聚合降噪（每任务每指标至多 1 条，缺测聚合 1 条），记录原始超阈/缺测次数与抑制数量；不逐样本刷屏。',
  '疑似持续增长仅基于真实样本窗口的线性趋势与增幅/单调性观察，不能断言内存泄漏，也不构成性能回归或合并/发布结论。',
  '单任务样本/告警、全局历史、请求体/导出、采样间隔与进程树大小均有界；历史为本次服务内存态，服务重启后清空但磁盘旧证据不被覆盖。',
  'A/R/H/iOS/W 延用 W12 白名单；V/T/D 无适配器未接入，绝不执行、不伪造实时/测试数据；W11 自动仅 synthetic，不运行合并四组；任何完成均不授予合并/发布/审批。'
]);

const SAMPLE_QUALITIES = Object.freeze(['ok', 'partial', 'missing']);
const TASK_STATES = Object.freeze(['queued', 'running', 'completed', 'canceled', 'timed-out', 'error']);
const TASK_OUTCOMES = Object.freeze(['pending', 'passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'canceled', 'timed-out', 'error']);
const STOP_REASONS = Object.freeze(['completed', 'canceled', 'timed-out', 'error', 'server-shutdown']);
const ALLOWED_PROJECTS = Object.freeze(['A', 'R', 'H', 'iOS', 'W', 'V', 'T', 'D']);

function clone(value) { return JSON.parse(JSON.stringify(value)); }

export function safeW13Text(value, maxLen = 200) {
  const raw = value === null || value === undefined ? '' : String(value);
  const cleaned = raw
    .replace(/[\u0000-\u001f\u007f]/g, ' ')
    .replace(/[<>]/g, ' ')
    .replace(/[`]/g, '\'')
    .replace(/\b(?:file|https?):\/\/[^\s]+/gi, '[链接已脱敏]')
    .replace(/(?:\/Users\/|\/Volumes\/|\/private\/|\/tmp\/|\/var\/)[^\s"'<>]+/g, '[路径已脱敏]')
    .replace(/\b(?:token|password|secret|csrf|cookie|session)[=:][^\s;]+/gi, '[凭据已脱敏]')
    .replace(/\s+/g, ' ')
    .trim();
  const limit = Number.isInteger(maxLen) && maxLen > 0 ? maxLen : 200;
  return cleaned.length > limit ? cleaned.slice(0, limit - 1) + '…' : cleaned;
}

export function isPlainW13Object(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function finiteNonNegative(value, max = 1e12) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= max ? value : null;
}
function finitePositive(value, max = 1e12) {
  return typeof value === 'number' && Number.isFinite(value) && value > 0 && value <= max ? value : null;
}
function intNonNegative(value, max = 1000000) {
  return Number.isInteger(value) && value >= 0 && value <= max ? value : null;
}
function safeReason(value, maxLen = 60) {
  if (value === null || value === undefined) return null;
  const cleaned = safeW13Text(value, maxLen).replace(/[^a-zA-Z0-9._-]+/g, '-').replace(/^-+|-+$/g, '');
  return cleaned || null;
}
function isoAt(ms) { return new Date(ms).toISOString(); }
function parseIsoMs(value) {
  if (typeof value !== 'string' || value.length > 40) return null;
  const ms = Date.parse(value);
  return Number.isFinite(ms) ? ms : null;
}
function round(value, digits = 3) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return null;
  const f = 10 ** digits;
  return Math.round(value * f) / f;
}
function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }

const W13_SAMPLE_CLOCK_KEYS = Object.freeze(['source', 'unit', 'startTicks', 'endTicks', 'timebaseNumer', 'timebaseDenom', 'verified']);
function normalizeW13SampleClock(raw) {
  if (!isPlainW13Object(raw)) return null;
  if (Object.keys(raw).length !== W13_SAMPLE_CLOCK_KEYS.length || !W13_SAMPLE_CLOCK_KEYS.every((k) => k in raw)) return null;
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
    source: raw.source, unit: raw.unit,
    startTicks: raw.startTicks, endTicks: raw.endTicks,
    timebaseNumer: raw.timebaseNumer, timebaseDenom: raw.timebaseDenom,
    verified: raw.verified
  };
}
function ticksBigInt(value) {
  if (typeof value !== 'string' || !/^[0-9]{1,24}$/.test(value)) return null;
  try { return BigInt(value); } catch (error) { return null; }
}

export function normalizeW13IntervalMs(value) {
  const n = Number(value);
  if (!Number.isInteger(n)) return W13_DEFAULT_SAMPLE_INTERVAL_MS;
  return clamp(n, W13_MIN_SAMPLE_INTERVAL_MS, W13_MAX_SAMPLE_INTERVAL_MS);
}

export function normalizeW13Budgets(raw) {
  const out = Object.assign({}, W13_DEFAULT_BUDGETS);
  if (!isPlainW13Object(raw)) return out;
  const cpu = finiteNonNegative(raw.cpuPct, 100);
  if (cpu !== null && cpu >= 1) out.cpuPct = round(cpu, 2);
  const rss = finiteNonNegative(raw.rssMB, 1000000);
  if (rss !== null && rss >= 1) out.rssMB = round(rss, 3);
  const threads = intNonNegative(raw.threads, 100000);
  if (threads !== null && threads >= 1) out.threads = threads;
  return out;
}

export function deriveW13Attribution(task) {
  if (!task || typeof task !== 'object') return { project: 'W', projects: ['W'] };
  if (task.action === 'run-line' && typeof task.line === 'string' && ALLOWED_PROJECTS.includes(task.line)) {
    return { project: task.line, projects: [task.line] };
  }
  if (task.action === 'run-patrol' || task.action === 'run-w11-full' || task.action === 'w11-resume') {
    return { project: 'W', projects: ['W', 'A', 'R', 'H', 'iOS'] };
  }
  return { project: 'W', projects: ['W'] };
}

export function emptyW13Peaks() {
  return { cpuPct: null, cpuAt: null, rssMB: null, rssAt: null, threads: null, threadsAt: null, processCount: null, processAt: null, cpuTimeMs: null, diskReadBytes: null, diskWriteBytes: null, diskAvailable: false };
}

export function emptyW13Aggregates() {
  return {
    observedSampleCount: 0, storedSampleCount: 0, validSampleCount: 0, okSampleCount: 0,
    partialSampleCount: 0, missingSampleCount: 0, diskAvailableSampleCount: 0, diskMissingSampleCount: 0,
    samplesTruncated: false, actualIntervalMinMs: null, actualIntervalMaxMs: null, actualIntervalMeanMs: null,
    maxGapMs: null, coverageMs: 0, coverageRatio: null, taskDurationMs: null, cpuMeanPct: null, rssMeanMB: null
  };
}

export function emptyW13Growth() {
  return {
    suspected: false, metric: 'rssMB', sampleCount: 0, validSampleCount: 0, spanMs: 0,
    startMB: null, endMB: null, deltaMB: null, slopeMBPerSec: null, positiveDeltaRatio: null, r2: null,
    basis: '样本不足，不判定持续增长', note: '疑似持续增长仅基于真实样本窗口的趋势观察，不能断言内存泄漏；不构成性能回归结论。'
  };
}

export function emptyW13AlertStats() {
  return {
    rawExceedances: 0, rawMissingSamples: 0, rawEvents: 0, emittedAlerts: 0, suppressed: 0,
    policy: '每任务每指标聚合为 1 条；缺测聚合为 1 条；仅累计原始超阈/缺测次数并计算抑制数量，不逐样本告警'
  };
}

export function emptyW13Integrity() {
  return { rejectedPidReuse: 0, rejectedCrossTask: 0, rejectedForeignProcesses: 0, providerErrors: 0 };
}

export function emptyW13PostRunResource() {
  return {
    basis: '未提供 W12 任务后 rusage 资源字段', measurementTiming: null, durationMs: null,
    cpuAvailable: false, cpuBasis: null, cpuAvgPct: null, cpuTimeMs: null, logicalCpus: null,
    memoryAvailable: false, memoryBasis: null, memoryPeakMB: null, rssUnit: null,
    resourceScope: null, resourceMethod: null, note: '未取得 W12 任务后汇总；实时采样与 rusage 不互相替代。'
  };
}

export function sanitizeW13PostRunResource(raw) {
  const out = emptyW13PostRunResource();
  if (!isPlainW13Object(raw)) return out;
  if (typeof raw.basis === 'string') out.basis = safeW13Text(raw.basis, 200);
  if (typeof raw.measurementTiming === 'string') out.measurementTiming = safeReason(raw.measurementTiming, 60);
  out.durationMs = finiteNonNegative(raw.durationMs, 1e12);
  out.cpuAvailable = raw.cpuAvailable === true;
  if (typeof raw.cpuBasis === 'string') out.cpuBasis = safeW13Text(raw.cpuBasis, 200);
  out.cpuAvgPct = out.cpuAvailable ? finiteNonNegative(raw.cpuAvgPct, 1e6) : null;
  out.cpuTimeMs = out.cpuAvailable ? finiteNonNegative(raw.cpuTimeMs, 1e9) : null;
  out.logicalCpus = out.cpuAvailable ? intNonNegative(raw.logicalCpus, 1024) : null;
  out.memoryAvailable = raw.memoryAvailable === true;
  if (typeof raw.memoryBasis === 'string') out.memoryBasis = safeW13Text(raw.memoryBasis, 200);
  out.memoryPeakMB = out.memoryAvailable ? finiteNonNegative(raw.memoryPeakMB, 1e9) : null;
  out.rssUnit = typeof raw.rssUnit === 'string' && raw.rssUnit ? safeW13Text(raw.rssUnit, 20) : null;
  out.resourceScope = typeof raw.resourceScope === 'string' ? safeW13Text(raw.resourceScope, 100) : null;
  out.resourceMethod = typeof raw.resourceMethod === 'string' ? safeW13Text(raw.resourceMethod, 100) : null;
  if (typeof raw.note === 'string') out.note = safeW13Text(raw.note, 240);
  return out;
}

export function analyzeW13Growth(samples) {
  const base = emptyW13Growth();
  const valid = (Array.isArray(samples) ? samples : []).filter((s) => s && typeof s === 'object' && s.quality !== 'missing' && typeof s.rssMB === 'number' && Number.isFinite(s.rssMB) && s.rssMB >= 0);
  base.sampleCount = Array.isArray(samples) ? samples.length : 0;
  base.validSampleCount = valid.length;
  if (valid.length < 4) {
    base.basis = '有效样本不足（需至少 4 个真实有效样本），不判定持续增长';
    return base;
  }
  const first = valid[0]; const last = valid[valid.length - 1];
  const spanMs = Math.max(0, (typeof last.monoMs === 'number' ? last.monoMs : 0) - (typeof first.monoMs === 'number' ? first.monoMs : 0));
  base.spanMs = round(spanMs, 3);
  base.startMB = round(first.rssMB, 3);
  base.endMB = round(last.rssMB, 3);
  const deltaMB = last.rssMB - first.rssMB;
  base.deltaMB = round(deltaMB, 3);
  if (spanMs < 1200 || Math.abs(deltaMB) < 10) {
    base.basis = spanMs < 1200 ? '有效采样窗口不足（需至少 1200 毫秒），不判定持续增长' : 'RSS 变化幅度未达到观察阈值（需至少 10 MB），不判定持续增长';
    return base;
  }
  const xs = valid.map((s) => ((typeof s.monoMs === 'number' ? s.monoMs : 0) - (typeof first.monoMs === 'number' ? first.monoMs : 0)) / 1000);
  const ys = valid.map((s) => s.rssMB);
  const n = xs.length;
  const meanX = xs.reduce((a, b) => a + b, 0) / n;
  const meanY = ys.reduce((a, b) => a + b, 0) / n;
  let num = 0; let den = 0; let ssTot = 0;
  for (let i = 0; i < n; i += 1) {
    num += (xs[i] - meanX) * (ys[i] - meanY);
    den += (xs[i] - meanX) ** 2;
    ssTot += (ys[i] - meanY) ** 2;
  }
  const slope = den > 0 ? num / den : 0;
  let ssRes = 0;
  for (let i = 0; i < n; i += 1) {
    const pred = meanY + slope * (xs[i] - meanX);
    ssRes += (ys[i] - pred) ** 2;
  }
  const r2 = ssTot > 0 ? 1 - ssRes / ssTot : 1;
  let positives = 0;
  for (let i = 1; i < n; i += 1) if (ys[i] - ys[i - 1] > 0) positives += 1;
  const positiveRatio = positives / (n - 1);
  base.slopeMBPerSec = round(slope, 4);
  base.positiveDeltaRatio = round(positiveRatio, 4);
  base.r2 = round(r2, 4);
  const suspected = deltaMB >= 10 && slope > 0 && positiveRatio >= 0.7 && r2 >= 0.6;
  base.suspected = suspected;
  base.basis = suspected
    ? '基于真实样本窗口的 RSS 线性趋势、增幅与上升比例观察，疑似持续增长'
    : '未满足持续增长观察阈值（增幅/斜率/上升比例/拟合度），不判定持续增长';
  return base;
}

export function analyzeW13SamplesSummary(samples, options = {}) {
  const budgets = normalizeW13Budgets(options.budgets);
  const taskDurationMs = finiteNonNegative(options.taskDurationMs, 1e12);
  const list = Array.isArray(samples) ? samples.filter((s) => s && typeof s === 'object') : [];
  const peaks = emptyW13Peaks();
  const counters = {
    observed: list.length, valid: 0, ok: 0, partial: 0, missing: 0, diskAvail: 0, diskMissing: 0,
    intervalMin: null, intervalMax: null, intervalSum: 0, intervalCount: 0, maxGapMs: 0,
    cpuValidSum: 0, cpuValidCount: 0, rssValidSum: 0, rssValidCount: 0
  };
  const alertAcc = {
    cpu: { count: 0, peak: null, firstAt: null, lastAt: null },
    rss: { count: 0, peak: null, firstAt: null, lastAt: null },
    threads: { count: 0, peak: null, firstAt: null, lastAt: null },
    missing: { count: 0, firstAt: null, lastAt: null }
  };
  let firstMono = null; let lastMono = null;
  let previousMono = null;
  for (const sample of list) {
    if (sample.quality === 'missing') counters.missing += 1;
    else {
      counters.valid += 1;
      if (sample.quality === 'partial') counters.partial += 1; else counters.ok += 1;
    }
    if (sample.diskAvailable === true) counters.diskAvail += 1; else counters.diskMissing += 1;
    if (typeof sample.monoMs === 'number' && Number.isFinite(sample.monoMs)) {
      if (firstMono === null) firstMono = sample.monoMs;
      lastMono = sample.monoMs;
      if (previousMono !== null) counters.maxGapMs = Math.max(counters.maxGapMs, sample.monoMs - previousMono);
      previousMono = sample.monoMs;
    }
    if (typeof sample.actualIntervalMs === 'number' && Number.isFinite(sample.actualIntervalMs) && sample.actualIntervalMs >= 0) {
      counters.intervalSum += sample.actualIntervalMs; counters.intervalCount += 1;
      counters.intervalMin = counters.intervalMin === null ? sample.actualIntervalMs : Math.min(counters.intervalMin, sample.actualIntervalMs);
      counters.intervalMax = counters.intervalMax === null ? sample.actualIntervalMs : Math.max(counters.intervalMax, sample.actualIntervalMs);
    }
    if (sample.quality !== 'missing') {
      if (typeof sample.cpuPct === 'number' && Number.isFinite(sample.cpuPct)) {
        counters.cpuValidSum += sample.cpuPct; counters.cpuValidCount += 1;
        if (peaks.cpuPct === null || sample.cpuPct > peaks.cpuPct) { peaks.cpuPct = sample.cpuPct; peaks.cpuAt = sample.at; }
        if (sample.cpuPct >= budgets.cpuPct) { alertAcc.cpu.count += 1; alertAcc.cpu.peak = Math.max(alertAcc.cpu.peak || 0, sample.cpuPct); alertAcc.cpu.firstAt = alertAcc.cpu.firstAt || sample.at; alertAcc.cpu.lastAt = sample.at; }
      }
      if (typeof sample.rssMB === 'number' && Number.isFinite(sample.rssMB)) {
        counters.rssValidSum += sample.rssMB; counters.rssValidCount += 1;
        if (peaks.rssMB === null || sample.rssMB > peaks.rssMB) { peaks.rssMB = sample.rssMB; peaks.rssAt = sample.at; }
        if (sample.rssMB >= budgets.rssMB) { alertAcc.rss.count += 1; alertAcc.rss.peak = Math.max(alertAcc.rss.peak || 0, sample.rssMB); alertAcc.rss.firstAt = alertAcc.rss.firstAt || sample.at; alertAcc.rss.lastAt = sample.at; }
      }
      if (typeof sample.threadCount === 'number' && Number.isFinite(sample.threadCount)) {
        if (peaks.threads === null || sample.threadCount > peaks.threads) { peaks.threads = sample.threadCount; peaks.threadsAt = sample.at; }
        if (sample.threadCount >= budgets.threads) { alertAcc.threads.count += 1; alertAcc.threads.peak = Math.max(alertAcc.threads.peak || 0, sample.threadCount); alertAcc.threads.firstAt = alertAcc.threads.firstAt || sample.at; alertAcc.threads.lastAt = sample.at; }
      }
      if (typeof sample.processCount === 'number' && Number.isFinite(sample.processCount)) {
        if (peaks.processCount === null || sample.processCount > peaks.processCount) { peaks.processCount = sample.processCount; peaks.processAt = sample.at; }
      }
      if (typeof sample.cpuTimeMs === 'number' && Number.isFinite(sample.cpuTimeMs)) {
        if (peaks.cpuTimeMs === null || sample.cpuTimeMs > peaks.cpuTimeMs) peaks.cpuTimeMs = sample.cpuTimeMs;
      }
      if (sample.diskAvailable === true) {
        if (typeof sample.diskReadBytes === 'number' && Number.isFinite(sample.diskReadBytes)) {
          peaks.diskAvailable = true;
          if (peaks.diskReadBytes === null || sample.diskReadBytes > peaks.diskReadBytes) peaks.diskReadBytes = sample.diskReadBytes;
        }
        if (typeof sample.diskWriteBytes === 'number' && Number.isFinite(sample.diskWriteBytes)) {
          peaks.diskAvailable = true;
          if (peaks.diskWriteBytes === null || sample.diskWriteBytes > peaks.diskWriteBytes) peaks.diskWriteBytes = sample.diskWriteBytes;
        }
      }
    } else {
      alertAcc.missing.count += 1;
      if (!alertAcc.missing.firstAt) alertAcc.missing.firstAt = sample.at;
      alertAcc.missing.lastAt = sample.at;
    }
  }
  const alerts = [];
  const makeAlert = (kind, metric, threshold, acc, message) => {
    if (acc.count <= 0) return;
    alerts.push({
      id: kind, kind, metric, severity: 'warning', threshold, peak: acc.peak === null ? null : round(acc.peak, 3),
      exceedSampleCount: acc.count, firstAt: acc.firstAt, lastAt: acc.lastAt, message, deduped: true
    });
  };
  makeAlert('cpu-budget', 'cpuPct', budgets.cpuPct, alertAcc.cpu,
    '任务自有进程树实时 CPU 峰值 ' + (alertAcc.cpu.peak === null ? '—' : round(alertAcc.cpu.peak, 2) + '%') + ' 达到逻辑核容量预算 ' + budgets.cpuPct + '%（' + alertAcc.cpu.count + ' 个样本超阈，已聚合为 1 条告警）');
  makeAlert('memory-budget', 'rssMB', budgets.rssMB, alertAcc.rss,
    '任务自有进程树实时 RSS 峰值 ' + (alertAcc.rss.peak === null ? '—' : round(alertAcc.rss.peak, 2) + ' MB') + ' 达到内存预算 ' + budgets.rssMB + ' MB（' + alertAcc.rss.count + ' 个样本超阈，已聚合为 1 条告警）');
  makeAlert('thread-budget', 'threads', budgets.threads, alertAcc.threads,
    '任务自有进程树实时线程峰值 ' + (alertAcc.threads.peak === null ? '—' : Math.round(alertAcc.threads.peak)) + ' 达到线程预算 ' + budgets.threads + '（' + alertAcc.threads.count + ' 个样本超阈，已聚合为 1 条告警）');
  if (alertAcc.missing.count > 0) {
    alerts.push({
      id: 'sampling-degraded', kind: 'sampling-degraded', metric: 'sampleQuality', severity: 'warning', threshold: 0,
      peak: null, exceedSampleCount: alertAcc.missing.count, firstAt: alertAcc.missing.firstAt, lastAt: alertAcc.missing.lastAt,
      message: '实时采样存在 ' + alertAcc.missing.count + ' 个缺测样本（字段保持 null 不补零，已聚合为 1 条告警）', deduped: true
    });
  }
  const rawExceedances = alertAcc.cpu.count + alertAcc.rss.count + alertAcc.threads.count;
  const rawMissingSamples = alertAcc.missing.count;
  const rawEvents = rawExceedances + rawMissingSamples;
  const alertStats = {
    rawExceedances, rawMissingSamples, rawEvents, emittedAlerts: alerts.length,
    suppressed: Math.max(0, rawEvents - alerts.length), policy: emptyW13AlertStats().policy
  };
  const coverageMs = firstMono !== null && lastMono !== null ? Math.max(0, lastMono - firstMono) : 0;
  const aggregates = {
    observedSampleCount: counters.observed, storedSampleCount: list.length, validSampleCount: counters.valid,
    okSampleCount: counters.ok, partialSampleCount: counters.partial, missingSampleCount: counters.missing,
    diskAvailableSampleCount: counters.diskAvail, diskMissingSampleCount: counters.diskMissing,
    samplesTruncated: options.samplesTruncated === true,
    actualIntervalMinMs: counters.intervalMin === null ? null : round(counters.intervalMin, 3),
    actualIntervalMaxMs: counters.intervalMax === null ? null : round(counters.intervalMax, 3),
    actualIntervalMeanMs: counters.intervalCount > 0 ? round(counters.intervalSum / counters.intervalCount, 3) : null,
    maxGapMs: round(counters.maxGapMs, 3), coverageMs: round(coverageMs, 3),
    coverageRatio: taskDurationMs !== null && taskDurationMs > 0 ? round(Math.min(1, coverageMs / taskDurationMs), 4) : null,
    taskDurationMs: taskDurationMs === null ? null : round(taskDurationMs, 3),
    cpuMeanPct: counters.cpuValidCount > 0 ? round(counters.cpuValidSum / counters.cpuValidCount, 3) : null,
    rssMeanMB: counters.rssValidCount > 0 ? round(counters.rssValidSum / counters.rssValidCount, 3) : null
  };
  for (const key of W13_PEAK_KEYS) if (!(key in peaks)) peaks[key] = null;
  peaks.cpuPct = peaks.cpuPct === null ? null : round(peaks.cpuPct, 3);
  peaks.rssMB = peaks.rssMB === null ? null : round(peaks.rssMB, 3);
  peaks.cpuTimeMs = peaks.cpuTimeMs === null ? null : round(peaks.cpuTimeMs, 3);
  return { peaks, aggregates, alerts, alertStats, growth: analyzeW13Growth(list) };
}

export function summarizeW13Record(record) {
  if (!record) return null;
  const out = clone(record);
  delete out.samples;
  return out;
}

export function windowPeak(record, startMs, endMs, metric) {
  if (!record || !Array.isArray(record.samples)) return null;
  let peak = null;
  for (const sample of record.samples) {
    if (sample.quality === 'missing') continue;
    const at = parseIsoMs(sample.at);
    if (at === null || at < startMs || at > endMs) continue;
    const value = sample[metric];
    if (typeof value === 'number' && Number.isFinite(value) && (peak === null || value > peak)) peak = value;
  }
  if (peak === null && record.peaks && typeof record.peaks[metric] === 'number') return record.peaks[metric];
  return peak;
}

export function analyzeW13Concurrency(records, options = {}) {
  const nowMs = Number.isFinite(options.nowMs) ? options.nowMs : Date.now();
  const budgets = normalizeW13Budgets(options.budgets);
  const list = (Array.isArray(records) ? records : []).filter((r) => r && typeof r.startedAt === 'string');
  const pairs = [];
  let totalOverlapPairs = 0;
  let suspectedPairs = 0;
  for (let i = 0; i < list.length; i += 1) {
    for (let j = i + 1; j < list.length; j += 1) {
      const a = list[i]; const b = list[j];
      const aStart = parseIsoMs(a.startedAt); const bStart = parseIsoMs(b.startedAt);
      if (aStart === null || bStart === null) continue;
      const aEnd = a.finishedAt ? parseIsoMs(a.finishedAt) : nowMs;
      const bEnd = b.finishedAt ? parseIsoMs(b.finishedAt) : nowMs;
      if (aEnd === null || bEnd === null) continue;
      const start = Math.max(aStart, bStart);
      const end = Math.min(aEnd, bEnd);
      const overlapMs = Math.max(0, end - start);
      if (overlapMs < 50) continue;
      totalOverlapPairs += 1;
      const cpuA = windowPeak(a, start, end, 'cpuPct'); const cpuB = windowPeak(b, start, end, 'cpuPct');
      const rssA = windowPeak(a, start, end, 'rssMB'); const rssB = windowPeak(b, start, end, 'rssMB');
      const combinedPeakCpuPct = cpuA !== null && cpuB !== null ? round(cpuA + cpuB, 3) : null;
      const combinedPeakRssMB = rssA !== null && rssB !== null ? round(rssA + rssB, 3) : null;
      const validBoth = a.aggregates && b.aggregates ? a.aggregates.validSampleCount > 0 && b.aggregates.validSampleCount > 0 : false;
      const metricsPresent = combinedPeakCpuPct !== null || combinedPeakRssMB !== null;
      // 区分单纯窗口重叠与有资源压力依据的提示：CPU 上界达到 max(5%, 50% CPU 预算) 或 RSS 上界达到 50% RSS 预算才列疑似资源竞争；
      // 低用量重叠仅记录重叠事实和上界，不制造“竞争”噪声。
      const pressureCpuThresholdPct = Math.max(5, Math.min(100, budgets.cpuPct * 0.5));
      const pressureRssThresholdMB = Math.max(1, budgets.rssMB * 0.5);
      const cpuPressure = combinedPeakCpuPct !== null && combinedPeakCpuPct >= pressureCpuThresholdPct;
      const rssPressure = combinedPeakRssMB !== null && combinedPeakRssMB >= pressureRssThresholdMB;
      const suspected = overlapMs >= 50 && validBoth && metricsPresent && (cpuPressure || rssPressure);
      if (suspected) suspectedPairs += 1;
      // 配对保持与排序后的 taskIds 一致，actions/projects 随 task 同步交换，避免错配。
      let first = a; let second = b;
      if (first.taskId > second.taskId) { first = b; second = a; }
      if (pairs.length < 24) {
        pairs.push({
          taskIds: [first.taskId, second.taskId],
          actions: [first.action, second.action],
          projects: [first.project, second.project],
          overlapMs: round(overlapMs, 3),
          combinedPeakCpuPct,
          combinedPeakRssMB,
          combinedPeakIsUpperBound: true,
          suspected,
          note: suspected
            ? '并发任务执行窗口重叠，合计峰值为各任务峰值相加上界（非同一时刻测量）；合计上界达到资源压力观察阈值（CPU≥max(5%,50%预算) 或 RSS≥50%预算），提示可能存在资源竞争，不能仅凭重叠断言性能退化或泄漏。'
            : metricsPresent
              ? '并发任务执行窗口重叠，合计峰值为各任务峰值相加上界（非同一时刻测量）；峰值上界未达到资源压力观察阈值，仅记录单纯重叠事实，不作资源竞争推断，也不推断性能退化或泄漏。'
              : '并发任务窗口重叠但样本不足或指标缺测，仅记录重叠事实，不作资源竞争推断，也不推断性能退化或泄漏。'
        });
      }
    }
  }
  pairs.sort((x, y) => y.overlapMs - x.overlapMs);
  return {
    observedTasks: list.length,
    overlappingPairs: totalOverlapPairs,
    suspectedPairs,
    pairs: pairs.slice(0, 12),
    budgets,
    note: '并发分析仅基于本次服务观测到的任务执行窗口重叠与实时采样合计上界提示资源竞争可能；不作因果或性能回归断言。',
    pairsTruncated: totalOverlapPairs > 12
  };
}

export function compareW13Records(base, cand) {
  const reasons = [];
  if (!base || !cand) return { comparable: false, evaluated: false, reasons: ['缺少基线或候选任务'], metrics: null, note: '不可比：缺少任务记录，不计算差值、不判定。' };
  if (base.state !== 'completed' || cand.state !== 'completed') reasons.push('任务尚未完成或以取消/错误/超时结束，不能作为已结束基线比较');
  if (base.action !== cand.action || base.line !== cand.line) reasons.push('任务动作或线别不同（' + base.action + '/' + (base.line || '—') + ' vs ' + cand.action + '/' + (cand.line || '—') + '）');
  if (base.source.provider !== cand.source.provider || base.source.platform !== cand.source.platform || base.source.method !== cand.source.method) reasons.push('实时采样来源/平台/方法不同');
  if (base.source.cpuBasis !== cand.source.cpuBasis || base.source.rssUnit !== cand.source.rssUnit) reasons.push('CPU/内存采样口径或单位不同');
  if (base.source.plannedIntervalMs !== cand.source.plannedIntervalMs) reasons.push('采样间隔策略不同（' + base.source.plannedIntervalMs + ' ms vs ' + cand.source.plannedIntervalMs + ' ms）');
  if (base.source.logicalCpus !== cand.source.logicalCpus) reasons.push('逻辑核数不同');
  if (!base.aggregates || !cand.aggregates || base.aggregates.validSampleCount < 2 || cand.aggregates.validSampleCount < 2) reasons.push('有效实时采样点不足（双方各需至少 2 个有效样本）');
  if (base.aggregates && cand.aggregates && (base.aggregates.samplesTruncated || cand.aggregates.samplesTruncated)) reasons.push('单任务采样存储已截断，不作可比判定');
  const missRatio = (rec) => {
    if (!rec.aggregates || rec.aggregates.observedSampleCount <= 0) return 1;
    return rec.aggregates.missingSampleCount / rec.aggregates.observedSampleCount;
  };
  if (base.aggregates && cand.aggregates && (missRatio(base) > 0.25 || missRatio(cand) > 0.25)) reasons.push('缺测比例超过 25%，仅展示原始观测，不作可比判定');
  const comparable = reasons.length === 0;
  if (!comparable) {
    return { comparable: false, evaluated: false, reasons, metrics: null, note: '不可比：' + reasons.join('；') + '。不计算/展示差值判定，不授予合并。' };
  }
  const metrics = {
    durationMs: { unit: 'ms', baseline: base.durationMs, candidate: cand.durationMs, delta: round((cand.durationMs || 0) - (base.durationMs || 0), 3) },
    cpuPeakPct: { unit: '%（全部逻辑核容量）', baseline: base.peaks.cpuPct, candidate: cand.peaks.cpuPct, delta: base.peaks.cpuPct !== null && cand.peaks.cpuPct !== null ? round(cand.peaks.cpuPct - base.peaks.cpuPct, 3) : null },
    cpuMeanPct: { unit: '%（全部逻辑核容量）', baseline: base.aggregates.cpuMeanPct, candidate: cand.aggregates.cpuMeanPct, delta: base.aggregates.cpuMeanPct !== null && cand.aggregates.cpuMeanPct !== null ? round(cand.aggregates.cpuMeanPct - base.aggregates.cpuMeanPct, 3) : null },
    rssPeakMB: { unit: 'MB', baseline: base.peaks.rssMB, candidate: cand.peaks.rssMB, delta: base.peaks.rssMB !== null && cand.peaks.rssMB !== null ? round(cand.peaks.rssMB - base.peaks.rssMB, 3) : null },
    rssMeanMB: { unit: 'MB', baseline: base.aggregates.rssMeanMB, candidate: cand.aggregates.rssMeanMB, delta: base.aggregates.rssMeanMB !== null && cand.aggregates.rssMeanMB !== null ? round(cand.aggregates.rssMeanMB - base.aggregates.rssMeanMB, 3) : null },
    threadsPeak: { unit: '线程', baseline: base.peaks.threads, candidate: cand.peaks.threads, delta: base.peaks.threads !== null && cand.peaks.threads !== null ? round(cand.peaks.threads - base.peaks.threads, 0) : null },
    processPeak: { unit: '进程', baseline: base.peaks.processCount, candidate: cand.peaks.processCount, delta: base.peaks.processCount !== null && cand.peaks.processCount !== null ? round(cand.peaks.processCount - base.peaks.processCount, 0) : null },
    diskReadPeakBytes: { unit: 'bytes', baseline: base.peaks.diskReadBytes, candidate: cand.peaks.diskReadBytes, delta: base.peaks.diskAvailable && cand.peaks.diskAvailable && base.peaks.diskReadBytes !== null && cand.peaks.diskReadBytes !== null ? Math.round(cand.peaks.diskReadBytes - base.peaks.diskReadBytes) : null },
    diskWritePeakBytes: { unit: 'bytes', baseline: base.peaks.diskWriteBytes, candidate: cand.peaks.diskWriteBytes, delta: base.peaks.diskAvailable && cand.peaks.diskAvailable && base.peaks.diskWriteBytes !== null && cand.peaks.diskWriteBytes !== null ? Math.round(cand.peaks.diskWriteBytes - base.peaks.diskWriteBytes) : null }
  };
  return {
    comparable: true, evaluated: true, reasons: [],
    baselineTaskId: base.taskId, candidateTaskId: cand.taskId,
    metrics,
    evaluation: 'informational',
    note: '可比条件（同动作/线别、同平台/采样来源/口径/单位、同采样间隔策略、逻辑核数一致、各至少 2 个有效样本、缺测≤25%）下仅展示实时差值参考；不替代 W03/W11 工程验收，不作泄漏/性能回归判定，不授予合并。',
    diskAvailable: Boolean(base.peaks.diskAvailable && cand.peaks.diskAvailable)
  };
}

export function createW13Record(task, config = {}, providerStatus = {}) {
  const startedMs = config.nowMs || Date.now();
  const attribution = deriveW13Attribution(task);
  const intervalMs = normalizeW13IntervalMs(config.sampleIntervalMs);
  const maxSamples = Number.isInteger(config.maxSamplesPerTask) && config.maxSamplesPerTask >= 4 && config.maxSamplesPerTask <= 2000 ? config.maxSamplesPerTask : W13_MAX_SAMPLES_PER_TASK;
  const budgets = normalizeW13Budgets(config.budgets);
  const label = safeW13Text(task && task.label ? task.label : (task && task.action) || '任务', 80);
  const record = {
    taskId: task.id,
    action: task.action,
    line: task.line || null,
    project: attribution.project,
    projects: attribution.projects.slice(),
    label,
    state: 'running',
    outcome: 'pending',
    startedAt: isoAt(startedMs),
    finishedAt: null,
    durationMs: null,
    stopReason: null,
    source: {
      provider: String(providerStatus.source || 'unknown'),
      platform: String(providerStatus.platform || process.platform),
      method: safeW13Text(providerStatus.method || 'unknown', 120),
      scope: 'task-owned-process-tree',
      cpuBasis: 'logical-cpu-capacity-share',
      rssUnit: 'MB',
      clock: 'monotonic(hrtime.bigint)+wall(Date.now)',
      logicalCpus: Number.isInteger(providerStatus.logicalCpus) && providerStatus.logicalCpus > 0 ? providerStatus.logicalCpus : Math.max(1, Number(os.availableParallelism && os.availableParallelism()) || 1),
      plannedIntervalMs: intervalMs,
      diskCapability: providerStatus.capabilities && providerStatus.capabilities.disk === true
    },
    limits: { maxSamplesPerTask: maxSamples, maxAlertsPerTask: 8, maxRootsPerTask: W13_MAX_ROOTS_PER_TASK },
    budgets,
    samples: [],
    sampleCountObserved: 0,
    sampleCountStored: 0,
    missingSampleCount: 0,
    partialSampleCount: 0,
    validSampleCount: 0,
    samplesTruncated: false,
    peaks: emptyW13Peaks(),
    aggregates: emptyW13Aggregates(),
    growth: emptyW13Growth(),
    alerts: [],
    alertStats: emptyW13AlertStats(),
    integrity: emptyW13Integrity(),
    postRunResource: emptyW13PostRunResource(),
    limitations: W13_LIMITATIONS.slice(),
    updatedAt: isoAt(startedMs)
  };
  return record;
}

export function sanitizeW13Sample(raw) {
  if (!isPlainW13Object(raw)) return null;
  const quality = SAMPLE_QUALITIES.includes(raw.quality) ? raw.quality : null;
  if (!quality) return null;
  const seq = intNonNegative(raw.seq, 10000000);
  if (seq === null || seq < 1) return null;
  const atMs = parseIsoMs(raw.at);
  if (atMs === null) return null;
  const monoMs = finiteNonNegative(raw.monoMs, 1e12);
  if (monoMs === null) return null;
  const actualIntervalMs = raw.actualIntervalMs === null ? null : finiteNonNegative(raw.actualIntervalMs, 1e9);
  if (raw.actualIntervalMs !== null && actualIntervalMs === null) return null;
  const missingReason = raw.missingReason === null || raw.missingReason === undefined ? null : safeReason(raw.missingReason, 60);
  if (quality === 'missing') {
    return {
      seq, at: isoAt(atMs), monoMs: round(monoMs, 3), actualIntervalMs: actualIntervalMs === null ? null : round(actualIntervalMs, 3),
      quality, missingReason: missingReason || 'sampler-missing',
      processCount: null, rootCount: null, threadCount: null, cpuPct: null, cpuTimeMs: null, rssMB: null,
      diskAvailable: false, diskReadBytes: null, diskWriteBytes: null
    };
  }
  const processCount = intNonNegative(raw.processCount, 100000);
  const rootCount = intNonNegative(raw.rootCount, W13_MAX_ROOTS_PER_TASK);
  const threadCount = intNonNegative(raw.threadCount, 1000000);
  const cpuPct = raw.cpuPct === null ? null : finiteNonNegative(raw.cpuPct, 100);
  if (raw.cpuPct !== null && cpuPct === null) return null;
  if (quality === 'ok' && cpuPct === null) return null;
  const cpuTimeMs = finiteNonNegative(raw.cpuTimeMs, 1e11);
  const rssMB = finiteNonNegative(raw.rssMB, 1e9);
  if (processCount === null || processCount < 1 || rootCount === null || threadCount === null || cpuTimeMs === null || rssMB === null) return null;
  const diskAvailable = raw.diskAvailable === true;
  const diskReadBytes = diskAvailable ? finiteNonNegative(raw.diskReadBytes, 1e15) : null;
  const diskWriteBytes = diskAvailable ? finiteNonNegative(raw.diskWriteBytes, 1e15) : null;
  if (diskAvailable && (diskReadBytes === null || diskWriteBytes === null)) return null;
  if (!diskAvailable && (raw.diskReadBytes !== null || raw.diskWriteBytes !== null)) return null;
  return {
    seq, at: isoAt(atMs), monoMs: round(monoMs, 3), actualIntervalMs: actualIntervalMs === null ? null : round(actualIntervalMs, 3),
    quality, missingReason,
    processCount, rootCount, threadCount, cpuPct: cpuPct === null ? null : round(cpuPct, 3), cpuTimeMs: round(cpuTimeMs, 3), rssMB: round(rssMB, 3),
    diskAvailable, diskReadBytes: diskReadBytes === null ? null : Math.round(diskReadBytes), diskWriteBytes: diskWriteBytes === null ? null : Math.round(diskWriteBytes)
  };
}

function validW13Sample(raw) {
  if (!isPlainW13Object(raw)) return false;
  if (Object.keys(raw).length !== W13_SAMPLE_KEYS.length || !W13_SAMPLE_KEYS.every((k) => k in raw)) return false;
  if (!SAMPLE_QUALITIES.includes(raw.quality)) return false;
  if (!Number.isInteger(raw.seq) || raw.seq < 1 || raw.seq > 10000000) return false;
  if (parseIsoMs(raw.at) === null) return false;
  if (finiteNonNegative(raw.monoMs, 1e12) === null) return false;
  if (raw.actualIntervalMs !== null && finiteNonNegative(raw.actualIntervalMs, 1e9) === null) return false;
  if (raw.missingReason !== null && safeReason(raw.missingReason, 60) === null) return false;
  if (raw.quality === 'missing') {
    return raw.processCount === null && raw.rootCount === null && raw.threadCount === null && raw.cpuPct === null &&
      raw.cpuTimeMs === null && raw.rssMB === null && raw.diskAvailable === false &&
      raw.diskReadBytes === null && raw.diskWriteBytes === null;
  }
  if (intNonNegative(raw.processCount, 100000) === null || raw.processCount < 1) return false;
  if (intNonNegative(raw.rootCount, W13_MAX_ROOTS_PER_TASK) === null) return false;
  if (intNonNegative(raw.threadCount, 1000000) === null) return false;
  if (raw.cpuPct !== null && finiteNonNegative(raw.cpuPct, 100) === null) return false;
  if (raw.quality === 'ok' && raw.cpuPct === null) return false;
  if (finiteNonNegative(raw.cpuTimeMs, 1e11) === null) return false;
  if (finiteNonNegative(raw.rssMB, 1e9) === null) return false;
  if (typeof raw.diskAvailable !== 'boolean') return false;
  if (raw.diskAvailable) {
    if (finiteNonNegative(raw.diskReadBytes, 1e15) === null || finiteNonNegative(raw.diskWriteBytes, 1e15) === null) return false;
  } else if (raw.diskReadBytes !== null || raw.diskWriteBytes !== null) return false;
  return true;
}

function validW13Peaks(raw) {
  if (!isPlainW13Object(raw)) return false;
  if (Object.keys(raw).length !== W13_PEAK_KEYS.length || !W13_PEAK_KEYS.every((k) => k in raw)) return false;
  if (finiteNonNegative(raw.cpuPct, 100) === null && raw.cpuPct !== null) return false;
  if (raw.cpuAt !== null && parseIsoMs(raw.cpuAt) === null) return false;
  if (finiteNonNegative(raw.rssMB, 1e9) === null && raw.rssMB !== null) return false;
  if (raw.rssAt !== null && parseIsoMs(raw.rssAt) === null) return false;
  if (intNonNegative(raw.threads, 1000000) === null && raw.threads !== null) return false;
  if (raw.threadsAt !== null && parseIsoMs(raw.threadsAt) === null) return false;
  if (intNonNegative(raw.processCount, 100000) === null && raw.processCount !== null) return false;
  if (raw.processAt !== null && parseIsoMs(raw.processAt) === null) return false;
  if (finiteNonNegative(raw.cpuTimeMs, 1e11) === null && raw.cpuTimeMs !== null) return false;
  if (raw.diskReadBytes !== null && finiteNonNegative(raw.diskReadBytes, 1e15) === null) return false;
  if (raw.diskWriteBytes !== null && finiteNonNegative(raw.diskWriteBytes, 1e15) === null) return false;
  if (typeof raw.diskAvailable !== 'boolean') return false;
  if (!raw.diskAvailable && (raw.diskReadBytes !== null || raw.diskWriteBytes !== null)) return false;
  return true;
}

function validW13Aggregates(raw) {
  if (!isPlainW13Object(raw)) return false;
  if (Object.keys(raw).length !== W13_AGGREGATE_KEYS.length || !W13_AGGREGATE_KEYS.every((k) => k in raw)) return false;
  const ints = ['observedSampleCount', 'storedSampleCount', 'validSampleCount', 'okSampleCount', 'partialSampleCount', 'missingSampleCount', 'diskAvailableSampleCount', 'diskMissingSampleCount'];
  for (const key of ints) if (intNonNegative(raw[key], 10000000) === null) return false;
  if (typeof raw.samplesTruncated !== 'boolean') return false;
  const nullableNums = ['actualIntervalMinMs', 'actualIntervalMaxMs', 'actualIntervalMeanMs', 'maxGapMs', 'taskDurationMs', 'cpuMeanPct', 'rssMeanMB'];
  for (const key of nullableNums) if (raw[key] !== null && finiteNonNegative(raw[key], 1e11) === null) return false;
  if (finiteNonNegative(raw.coverageMs, 1e12) === null) return false;
  if (raw.coverageRatio !== null && (typeof raw.coverageRatio !== 'number' || !Number.isFinite(raw.coverageRatio) || raw.coverageRatio < 0 || raw.coverageRatio > 1)) return false;
  if (raw.validSampleCount > raw.observedSampleCount) return false;
  if (raw.storedSampleCount > raw.observedSampleCount) return false;
  if (raw.missingSampleCount + raw.validSampleCount !== raw.observedSampleCount) return false;
  if (raw.okSampleCount + raw.partialSampleCount !== raw.validSampleCount) return false;
  if (raw.diskAvailableSampleCount + raw.diskMissingSampleCount !== raw.observedSampleCount) return false;
  return true;
}

function validW13Growth(raw) {
  if (!isPlainW13Object(raw)) return false;
  if (Object.keys(raw).length !== W13_GROWTH_KEYS.length || !W13_GROWTH_KEYS.every((k) => k in raw)) return false;
  if (typeof raw.suspected !== 'boolean' || raw.metric !== 'rssMB') return false;
  if (intNonNegative(raw.sampleCount, 10000000) === null || intNonNegative(raw.validSampleCount, 10000000) === null) return false;
  for (const key of ['spanMs', 'startMB', 'endMB', 'positiveDeltaRatio', 'r2']) {
    if (raw[key] !== null && finiteNonNegative(raw[key], 1e12) === null) return false;
  }
  for (const key of ['deltaMB', 'slopeMBPerSec']) {
    if (raw[key] !== null && !(typeof raw[key] === 'number' && Number.isFinite(raw[key]) && Math.abs(raw[key]) <= 1e12)) return false;
  }
  if (raw.positiveDeltaRatio !== null && raw.positiveDeltaRatio > 1) return false;
  if (raw.r2 !== null && raw.r2 > 1.0001) return false;
  if (typeof raw.basis !== 'string' || typeof raw.note !== 'string') return false;
  if (raw.note.length > 260 || raw.basis.length > 200) return false;
  return true;
}

function validW13Alerts(alerts, stats, budgets) {
  if (!Array.isArray(alerts) || alerts.length > 8) return false;
  const ids = new Set();
  let exceed = 0; let missing = 0;
  for (const alert of alerts) {
    if (!isPlainW13Object(alert)) return false;
    if (Object.keys(alert).length !== W13_ALERT_KEYS.length || !W13_ALERT_KEYS.every((k) => k in alert)) return false;
    if (typeof alert.id !== 'string' || !/^[a-z0-9-]{1,48}$/.test(alert.id) || ids.has(alert.id)) return false;
    ids.add(alert.id);
    if (!['cpu-budget', 'memory-budget', 'thread-budget', 'sampling-degraded'].includes(alert.kind)) return false;
    if (!['cpuPct', 'rssMB', 'threads', 'sampleQuality'].includes(alert.metric)) return false;
    if (alert.severity !== 'warning' || alert.deduped !== true) return false;
    if (finiteNonNegative(alert.threshold, 1e6) === null || alert.threshold !== budgets[alert.metric] && !(alert.metric === 'sampleQuality' && alert.threshold === 0)) return false;
    if (intNonNegative(alert.exceedSampleCount, 10000000) === null || alert.exceedSampleCount < 1) return false;
    if (parseIsoMs(alert.firstAt) === null || parseIsoMs(alert.lastAt) === null) return false;
    if (typeof alert.message !== 'string' || alert.message.length > 260) return false;
    if (alert.metric === 'sampleQuality') { missing += alert.exceedSampleCount; }
    else {
      exceed += alert.exceedSampleCount;
      if (alert.peak !== null && finiteNonNegative(alert.peak, 1e9) === null) return false;
    }
  }
  if (!isPlainW13Object(stats)) return false;
  if (Object.keys(stats).length !== W13_ALERT_STATS_KEYS.length || !W13_ALERT_STATS_KEYS.every((k) => k in stats)) return false;
  if (intNonNegative(stats.rawExceedances, 10000000) === null || intNonNegative(stats.rawMissingSamples, 10000000) === null ||
      intNonNegative(stats.rawEvents, 10000000) === null || intNonNegative(stats.emittedAlerts, 1000) === null ||
      intNonNegative(stats.suppressed, 10000000) === null) return false;
  if (typeof stats.policy !== 'string' || stats.policy.length > 240) return false;
  if (stats.rawExceedances !== exceed || stats.rawMissingSamples !== missing) return false;
  if (stats.rawEvents !== stats.rawExceedances + stats.rawMissingSamples) return false;
  if (stats.emittedAlerts !== alerts.length) return false;
  if (stats.suppressed !== Math.max(0, stats.rawEvents - alerts.length)) return false;
  return true;
}

function validW13PostRun(raw) {
  if (!isPlainW13Object(raw)) return false;
  if (Object.keys(raw).length !== W13_POST_RESOURCE_KEYS.length || !W13_POST_RESOURCE_KEYS.every((k) => k in raw)) return false;
  for (const key of ['basis', 'cpuBasis', 'memoryBasis', 'note']) if (raw[key] !== null && (typeof raw[key] !== 'string' || raw[key].length > 240)) return false;
  if (raw.basis !== null && typeof raw.basis !== 'string') return false;
  if (typeof raw.cpuAvailable !== 'boolean' || typeof raw.memoryAvailable !== 'boolean') return false;
  if (raw.durationMs !== null && finiteNonNegative(raw.durationMs, 1e12) === null) return false;
  if (raw.cpuAvgPct !== null && finiteNonNegative(raw.cpuAvgPct, 1e6) === null) return false;
  if (raw.cpuTimeMs !== null && finiteNonNegative(raw.cpuTimeMs, 1e9) === null) return false;
  if (raw.logicalCpus !== null && intNonNegative(raw.logicalCpus, 1024) === null) return false;
  if (raw.memoryPeakMB !== null && finiteNonNegative(raw.memoryPeakMB, 1e9) === null) return false;
  for (const key of ['measurementTiming', 'rssUnit', 'resourceScope', 'resourceMethod']) {
    if (raw[key] !== null && (typeof raw[key] !== 'string' || raw[key].length > 120)) return false;
  }
  return true;
}

function validW13TaskRecord(task) {
  if (!isPlainW13Object(task)) return false;
  if (Object.keys(task).length !== W13_TASK_KEYS.length || !W13_TASK_KEYS.every((k) => k in task)) return false;
  if (typeof task.taskId !== 'string' || !W13_TASK_ID_RE.test(task.taskId)) return false;
  if (!W13_ACTIONS.includes(task.action)) return false;
  if (task.line !== null && !W13_LINES.includes(task.line)) return false;
  if (!ALLOWED_PROJECTS.includes(task.project)) return false;
  if (!Array.isArray(task.projects) || task.projects.length < 1 || task.projects.length > W13_LINES.length || task.projects.some((p) => !ALLOWED_PROJECTS.includes(p))) return false;
  if (typeof task.label !== 'string' || task.label.length > 100) return false;
  if (!TASK_STATES.includes(task.state) || !TASK_OUTCOMES.includes(task.outcome)) return false;
  if (parseIsoMs(task.startedAt) === null || parseIsoMs(task.updatedAt) === null) return false;
  if (task.finishedAt !== null && parseIsoMs(task.finishedAt) === null) return false;
  if (task.durationMs !== null && finiteNonNegative(task.durationMs, 1e12) === null) return false;
  if (task.stopReason !== null && !STOP_REASONS.includes(task.stopReason)) return false;
  if (!isPlainW13Object(task.source) || Object.keys(task.source).length !== W13_SOURCE_KEYS.length || !W13_SOURCE_KEYS.every((k) => k in task.source)) return false;
  if (typeof task.source.provider !== 'string' || task.source.provider.length > 60 || typeof task.source.platform !== 'string' || task.source.platform.length > 32 ||
      typeof task.source.method !== 'string' || task.source.method.length > 140 || task.source.scope !== 'task-owned-process-tree' ||
      task.source.cpuBasis !== 'logical-cpu-capacity-share' || task.source.rssUnit !== 'MB' || task.source.clock !== 'monotonic(hrtime.bigint)+wall(Date.now)') return false;
  if (!Number.isInteger(task.source.logicalCpus) || task.source.logicalCpus < 1 || task.source.logicalCpus > 1024) return false;
  if (!Number.isInteger(task.source.plannedIntervalMs) || task.source.plannedIntervalMs < W13_MIN_SAMPLE_INTERVAL_MS || task.source.plannedIntervalMs > W13_MAX_SAMPLE_INTERVAL_MS) return false;
  if (typeof task.source.diskCapability !== 'boolean') return false;
  if (!isPlainW13Object(task.limits) || Object.keys(task.limits).length !== 3 || !Number.isInteger(task.limits.maxSamplesPerTask) || task.limits.maxSamplesPerTask < 4 || task.limits.maxSamplesPerTask > 2000 ||
      task.limits.maxAlertsPerTask !== 8 || task.limits.maxRootsPerTask !== W13_MAX_ROOTS_PER_TASK) return false;
  if (!isPlainW13Object(task.budgets) || Object.keys(task.budgets).length !== 3 || finiteNonNegative(task.budgets.cpuPct, 100) === null) return false;
  if (finiteNonNegative(task.budgets.rssMB, 1e6) === null || intNonNegative(task.budgets.threads, 100000) === null) return false;
  if (!Array.isArray(task.samples) || task.samples.length > task.limits.maxSamplesPerTask) return false;
  if (!task.samples.every(validW13Sample)) return false;
  if (intNonNegative(task.sampleCountObserved, 10000000) === null || intNonNegative(task.sampleCountStored, 10000000) === null) return false;
  if (task.sampleCountStored !== task.samples.length || task.sampleCountObserved < task.sampleCountStored) return false;
  if (intNonNegative(task.missingSampleCount, 10000000) === null || intNonNegative(task.partialSampleCount, 10000000) === null || intNonNegative(task.validSampleCount, 10000000) === null) return false;
  if (typeof task.samplesTruncated !== 'boolean') return false;
  if (task.samplesTruncated !== (task.sampleCountObserved > task.sampleCountStored)) return false;
  if (task.missingSampleCount !== task.aggregates.missingSampleCount || task.validSampleCount !== task.aggregates.validSampleCount || task.partialSampleCount !== task.aggregates.partialSampleCount) return false;
  if (!validW13Peaks(task.peaks)) return false;
  if (!validW13Aggregates(task.aggregates)) return false;
  if (task.aggregates.observedSampleCount !== task.sampleCountObserved || task.aggregates.storedSampleCount !== task.sampleCountStored || task.aggregates.samplesTruncated !== task.samplesTruncated) return false;
  if (!validW13Growth(task.growth)) return false;
  if (!validW13Alerts(task.alerts, task.alertStats, task.budgets)) return false;
  if (!isPlainW13Object(task.alertStats) || !W13_ALERT_STATS_KEYS.every((k) => k in task.alertStats)) return false;
  if (!isPlainW13Object(task.integrity) || Object.keys(task.integrity).length !== W13_INTEGRITY_KEYS.length || !W13_INTEGRITY_KEYS.every((k) => k in task.integrity)) return false;
  for (const key of W13_INTEGRITY_KEYS) if (intNonNegative(task.integrity[key], 10000000) === null) return false;
  if (!validW13PostRun(task.postRunResource)) return false;
  if (!Array.isArray(task.limitations) || task.limitations.length > 16 || task.limitations.some((x) => typeof x !== 'string' || x.length > 320)) return false;
  if (task.finishedAt === null && task.state !== 'running' && task.state !== 'queued') return false;
  if (task.finishedAt !== null && task.durationMs === null) return false;
  return true;
}

function validW13Concurrency(raw) {
  if (!isPlainW13Object(raw)) return false;
  const keys = ['observedTasks', 'overlappingPairs', 'suspectedPairs', 'pairs', 'note', 'pairsTruncated'];
  if (Object.keys(raw).length !== keys.length || !keys.every((k) => k in raw)) return false;
  if (intNonNegative(raw.observedTasks, 1000) === null || intNonNegative(raw.overlappingPairs, 100000) === null || intNonNegative(raw.suspectedPairs, 100000) === null) return false;
  if (typeof raw.note !== 'string' || raw.note.length > 300 || typeof raw.pairsTruncated !== 'boolean') return false;
  if (!Array.isArray(raw.pairs) || raw.pairs.length > 12) return false;
  const pairKeys = ['taskIds', 'actions', 'projects', 'overlapMs', 'combinedPeakCpuPct', 'combinedPeakRssMB', 'combinedPeakIsUpperBound', 'suspected', 'note'];
  for (const pair of raw.pairs) {
    if (!isPlainW13Object(pair) || Object.keys(pair).length !== pairKeys.length || !pairKeys.every((k) => k in pair)) return false;
    if (!Array.isArray(pair.taskIds) || pair.taskIds.length !== 2 || pair.taskIds.some((id) => typeof id !== 'string' || !W13_TASK_ID_RE.test(id))) return false;
    if (!Array.isArray(pair.actions) || pair.actions.length !== 2 || pair.actions.some((a) => !W13_ACTIONS.includes(a))) return false;
    if (!Array.isArray(pair.projects) || pair.projects.length !== 2 || pair.projects.some((p) => !ALLOWED_PROJECTS.includes(p))) return false;
    if (finiteNonNegative(pair.overlapMs, 1e12) === null) return false;
    if (pair.combinedPeakCpuPct !== null && finiteNonNegative(pair.combinedPeakCpuPct, 1000) === null) return false;
    if (pair.combinedPeakRssMB !== null && finiteNonNegative(pair.combinedPeakRssMB, 1e9) === null) return false;
    if (pair.combinedPeakIsUpperBound !== true || typeof pair.suspected !== 'boolean' || typeof pair.note !== 'string' || pair.note.length > 300) return false;
  }
  return true;
}

export const W13_OBSERVATION_COVERAGE_DEFAULTS = Object.freeze({
  startToleranceMs: 1500,
  endToleranceMs: 1500,
  maxInterSampleGapMs: 5000,
  maxHeartbeatGapMs: 3000,
  minEffectiveSamples: 2,
  minNumericCpuSamples: 1
});

export function evaluateW13ObservationCoverage(input = {}) {
  const plannedDurationMs = finiteNonNegative(input.plannedDurationMs, 1e9);
  const offsetsRaw = Array.isArray(input.effectiveOffsetsMs) ? input.effectiveOffsetsMs : null;
  const validNumber = (v, max = 1e9) => typeof v === 'number' && Number.isFinite(v) && v >= 0 && v <= max;
  const startToleranceMs = validNumber(input.startToleranceMs, 120000) ? input.startToleranceMs : W13_OBSERVATION_COVERAGE_DEFAULTS.startToleranceMs;
  const endToleranceMs = validNumber(input.endToleranceMs, 120000) ? input.endToleranceMs : W13_OBSERVATION_COVERAGE_DEFAULTS.endToleranceMs;
  const maxInterSampleGapMs = validNumber(input.maxInterSampleGapMs, 600000) && input.maxInterSampleGapMs > 0 ? input.maxInterSampleGapMs : W13_OBSERVATION_COVERAGE_DEFAULTS.maxInterSampleGapMs;
  const maxHeartbeatGapMs = validNumber(input.maxHeartbeatGapMs, 600000) && input.maxHeartbeatGapMs > 0 ? input.maxHeartbeatGapMs : W13_OBSERVATION_COVERAGE_DEFAULTS.maxHeartbeatGapMs;
  const minEffectiveSamples = Number.isInteger(input.minEffectiveSamples) && input.minEffectiveSamples >= 1 && input.minEffectiveSamples <= 100000 ? input.minEffectiveSamples : W13_OBSERVATION_COVERAGE_DEFAULTS.minEffectiveSamples;
  const minNumericCpuSamples = Number.isInteger(input.minNumericCpuSamples) && input.minNumericCpuSamples >= 0 && input.minNumericCpuSamples <= 100000 ? input.minNumericCpuSamples : W13_OBSERVATION_COVERAGE_DEFAULTS.minNumericCpuSamples;
  const numericCpuCount = Number.isInteger(input.numericCpuSampleCount) && input.numericCpuSampleCount >= 0 ? input.numericCpuSampleCount : 0;
  const validOffsets = offsetsRaw === null ? [] : offsetsRaw.filter((v) => typeof v === 'number' && Number.isFinite(v)).slice().sort((a, b) => a - b);
  const effectiveSampleCount = offsetsRaw === null ? 0 : validOffsets.length;
  const firstOffsetMs = effectiveSampleCount > 0 ? round(validOffsets[0], 3) : null;
  const lastOffsetMs = effectiveSampleCount > 0 ? round(validOffsets[effectiveSampleCount - 1], 3) : null;
  const spanMs = effectiveSampleCount > 1 ? round(Math.max(0, validOffsets[effectiveSampleCount - 1] - validOffsets[0]), 3) : 0;
  const requiredSpanMs = plannedDurationMs;
  const spanSatisfied = plannedDurationMs !== null && plannedDurationMs > 0 && spanMs >= plannedDurationMs;
  let maxInterSampleGapObservedMs = null;
  for (let i = 1; i < validOffsets.length; i += 1) {
    const gap = validOffsets[i] - validOffsets[i - 1];
    if (maxInterSampleGapObservedMs === null || gap > maxInterSampleGapObservedMs) maxInterSampleGapObservedMs = gap;
  }
  if (maxInterSampleGapObservedMs !== null) maxInterSampleGapObservedMs = round(Math.max(0, maxInterSampleGapObservedMs), 3);
  const heartbeatGaps = Array.isArray(input.heartbeatGapsMs)
    ? input.heartbeatGapsMs.filter((v) => typeof v === 'number' && Number.isFinite(v) && v >= 0)
    : [];
  const heartbeatCount = Number.isInteger(input.heartbeatCount) && input.heartbeatCount >= 0 ? input.heartbeatCount : (Array.isArray(input.heartbeatGapsMs) ? heartbeatGaps.length + 1 : 0);
  const maxHeartbeatGapObservedMs = heartbeatGaps.length ? round(Math.max.apply(null, heartbeatGaps), 3) : null;
  const wallRegressionDetected = input.wallRegressionDetected === true;
  const reasons = [];
  if (plannedDurationMs === null || plannedDurationMs <= 0) reasons.push('invalid-planned-duration');
  if (offsetsRaw === null) reasons.push('invalid-effective-samples');
  if (effectiveSampleCount < minEffectiveSamples) reasons.push('effective-samples-insufficient');
  if (numericCpuCount < minNumericCpuSamples) reasons.push('no-numeric-cpu-samples');
  if (firstOffsetMs === null || firstOffsetMs > startToleranceMs) reasons.push('start-coverage-gap');
  if (lastOffsetMs === null || (plannedDurationMs !== null && lastOffsetMs < plannedDurationMs - endToleranceMs)) reasons.push('end-coverage-gap');
  if (!spanSatisfied) reasons.push('effective-span-insufficient');
  if (effectiveSampleCount >= 2 && maxInterSampleGapObservedMs !== null && maxInterSampleGapObservedMs > maxInterSampleGapMs) reasons.push('inter-sample-gap-exceeded');
  if (heartbeatCount < 2) reasons.push('heartbeat-insufficient');
  if (heartbeatGaps.length > 0 && maxHeartbeatGapObservedMs !== null && maxHeartbeatGapObservedMs > maxHeartbeatGapMs) reasons.push('heartbeat-gap-exceeded');
  if (wallRegressionDetected) reasons.push('wall-clock-regression');
  const heartbeatSatisfied = heartbeatCount >= 2 && (heartbeatGaps.length === 0 || maxHeartbeatGapObservedMs <= maxHeartbeatGapMs);
  const effectiveCoverageSatisfied = effectiveSampleCount >= minEffectiveSamples && numericCpuCount >= minNumericCpuSamples &&
    firstOffsetMs !== null && firstOffsetMs <= startToleranceMs &&
    lastOffsetMs !== null && plannedDurationMs !== null && lastOffsetMs >= plannedDurationMs - endToleranceMs &&
    spanSatisfied &&
    (effectiveSampleCount < 2 || (maxInterSampleGapObservedMs !== null && maxInterSampleGapObservedMs <= maxInterSampleGapMs));
  return {
    coverageSatisfied: reasons.length === 0,
    effectiveCoverageSatisfied,
    heartbeatSatisfied,
    effectiveSampleCount,
    numericCpuSampleCount: numericCpuCount,
    plannedDurationMs,
    firstOffsetMs,
    lastOffsetMs,
    spanMs,
    requiredSpanMs,
    spanSatisfied,
    maxInterSampleGapObservedMs,
    maxInterSampleGapPolicyMs: maxInterSampleGapMs,
    startToleranceMs,
    endToleranceMs,
    heartbeatCount,
    maxHeartbeatGapObservedMs,
    maxHeartbeatGapPolicyMs: maxHeartbeatGapMs,
    minEffectiveSamples,
    minNumericCpuSamples,
    wallRegressionDetected,
    reasons
  };
}

export function evaluateW13ObservationCleanup(cleanup) {
  if (!isPlainW13Object(cleanup)) return { clean: false, reasons: ['cleanup-missing'] };
  const reasons = [];
  if (cleanup.serverClosed !== true) reasons.push(cleanup.shutdownError ? 'shutdown-error' : 'server-not-closed');
  if (cleanup.activeSamplers !== 0) reasons.push('active-samplers');
  if (cleanup.providerAlive !== false) reasons.push('provider-alive');
  if (cleanup.runningTasks !== 0) reasons.push('running-tasks');
  if (cleanup.queuedTasks !== 0) reasons.push('queued-tasks');
  if (cleanup.taskTempRootsResidual !== 0) reasons.push('task-temp-residual');
  if (cleanup.shutdownError) reasons.push('shutdown-error');
  return { clean: reasons.length === 0, reasons: Array.from(new Set(reasons)) };
}

export function buildW13Snapshot(monitor, taskId, nowMs = Date.now()) {
  const task = monitor.getTask(taskId);
  if (!task) { const error = new Error('W13 任务观测记录不存在'); error.code = 'w13-task-not-found'; throw error; }
  const concurrencyAll = analyzeW13Concurrency(monitor.records(), { nowMs, budgets: monitor.budgets });
  const myPairs = concurrencyAll.pairs.filter((pair) => pair.taskIds.includes(taskId));
  const concurrency = {
    observedTasks: concurrencyAll.observedTasks,
    overlappingPairs: concurrencyAll.overlappingPairs,
    suspectedPairs: concurrencyAll.suspectedPairs,
    pairs: myPairs,
    note: concurrencyAll.note,
    pairsTruncated: concurrencyAll.pairsTruncated
  };
  const base = {
    format: W13_SNAPSHOT_FORMAT,
    formatVersion: W13_FORMAT_VERSION,
    kind: 'w13-task-monitor-snapshot',
    syntheticDemo: false,
    generatedAt: isoAt(nowMs),
    source: 'w12-w13-realtime-sampler',
    scope: 'W13 实时性能监控单任务脱敏快照（自有子进程树；与 W12 任务后 rusage 明确区分）',
    task,
    concurrency,
    limitations: W13_LIMITATIONS.slice()
  };
  return Object.assign({}, base, { snapshotFingerprint: W11.w11HashCanonical(base) });
}

export function verifyW13Snapshot(raw) {
  if (!isPlainW13Object(raw)) return { ok: false, error: '快照不是 JSON 对象' };
  const topKeys = ['format', 'formatVersion', 'kind', 'syntheticDemo', 'generatedAt', 'source', 'scope', 'task', 'concurrency', 'limitations', 'snapshotFingerprint'];
  if (Object.keys(raw).length !== topKeys.length || !topKeys.every((k) => k in raw)) return { ok: false, error: '快照顶层字段不符合格式白名单' };
  if (raw.format !== W13_SNAPSHOT_FORMAT || raw.formatVersion !== W13_FORMAT_VERSION || raw.kind !== 'w13-task-monitor-snapshot' ||
      raw.syntheticDemo !== false || raw.source !== 'w12-w13-realtime-sampler' ||
      typeof raw.scope !== 'string' || !raw.scope.startsWith('W13 实时性能监控单任务脱敏快照') ||
      parseIsoMs(raw.generatedAt) === null || typeof raw.snapshotFingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(raw.snapshotFingerprint)) return { ok: false, error: '快照格式、版本、来源或指纹格式无效' };
  if (!Array.isArray(raw.limitations) || raw.limitations.length > 16 || raw.limitations.some((x) => typeof x !== 'string' || x.length > 320)) return { ok: false, error: '快照限制说明无效' };
  if (!validW13TaskRecord(raw.task)) return { ok: false, error: '快照任务记录字段/类型/范围不符合白名单' };
  if (!validW13Concurrency(raw.concurrency)) return { ok: false, error: '快照并发分析字段不符合白名单' };
  const base = {};
  for (const key of Object.keys(raw)) if (key !== 'snapshotFingerprint') base[key] = raw[key];
  let expected;
  try { expected = W11.w11HashCanonical(base); } catch (error) { return { ok: false, error: '快照指纹计算失败' }; }
  if (expected !== raw.snapshotFingerprint) return { ok: false, error: '快照指纹不匹配（内容被篡改或损坏）' };
  return { ok: true, snapshot: raw };
}

function mdCell(value) {
  if (value === null || value === undefined || value === '') return '—';
  return String(value).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ').slice(0, 400);
}
function mdNum(value, unit = '') {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '缺测（null，不补零）';
  return String(value) + (unit ? ' ' + unit : '');
}
function mdBytes(value) {
  if (typeof value !== 'number' || !Number.isFinite(value)) return '缺测/平台不可用（null，不补零）';
  return String(value) + ' bytes（' + (Math.round(value / 1000) / 1000) + ' MB 十进制）';
}

export function renderW13ReportMarkdown(snapshot) {
  const check = verifyW13Snapshot(snapshot);
  if (!check.ok) return null;
  const t = snapshot.task;
  const lines = [];
  lines.push('# W13 实时性能监控脱敏报告 · ' + t.taskId);
  lines.push('');
  lines.push('- 生成时间：' + snapshot.generatedAt + '（UTC）');
  lines.push('- 快照指纹：`' + snapshot.snapshotFingerprint + '`');
  lines.push('- 任务：`' + t.taskId + '` · ' + mdCell(t.label) + ' · 动作 `' + t.action + '` · 线别 ' + (t.line || '—') + ' · 工程归因 ' + t.project + '（projects: ' + t.projects.join(', ') + '）');
  lines.push('- 状态/结果：' + t.state + ' / ' + t.outcome + ' · 停止原因：' + (t.stopReason || '—') + ' · 开始 ' + t.startedAt + ' · 结束 ' + (t.finishedAt || '—') + ' · 监督耗时 ' + mdNum(t.durationMs, 'ms'));
  lines.push('- 采样范围：自有子进程树 `task-owned-process-tree`；来源 `' + t.source.provider + '` / ' + t.source.platform + '；方法 `' + t.source.method + '`');
  lines.push('- 时钟与间隔：`' + t.source.clock + '`；计划间隔 ' + t.source.plannedIntervalMs + ' ms；实际间隔（min/mean/max）' +
    (t.aggregates.actualIntervalMinMs === null ? '仅 1 点/缺测' : t.aggregates.actualIntervalMinMs + ' / ' + t.aggregates.actualIntervalMeanMs + ' / ' + t.aggregates.actualIntervalMaxMs + ' ms') +
    '；最大间隔 ' + mdNum(t.aggregates.maxGapMs, 'ms'));
  lines.push('- 单位与口径：CPU = 进程树合计逻辑核容量占比（100%=全部逻辑核，logicalCpus=' + t.source.logicalCpus + '）；首个有效样本只建立累计基线（cpuPct=null、quality=partial/cpu-baseline）；后续已见进程按同 startToken 的 CPU 增量÷该进程自身最后观测以来的单调间隔÷逻辑核容量求和，可确认在上一有效采样点之后新创建的后代按完整有效采样窗口（当前与上一有效采样的单调时间差）把首次累计 CPU 计入树占比（macOS 用同域已验证 mach_absolute_time 与 startToken=ri_proc_start_abstime 判据，或上一轮完整遍历+可靠归属确认）；无法确认的新生后代不计入本次树占比并标 partial/new-descendant-unverified 说明可能低估，不把监督/父进程 CPU 冒充整树；缺测保留基线不重复累计；RSS = 进程树常驻内存合计（十进制 MB，1 MB=1,000,000 bytes，共享页可能重复计入）；线程 = 进程树线程合计；磁盘 I/O 为自有进程累计字节，只在平台支持时提供');
  lines.push('- 覆盖/缺测：观测样本 ' + t.sampleCountObserved + '，存储 ' + t.sampleCountStored + '（截断：' + (t.samplesTruncated ? '是' : '否') + '），有效 ' + t.validSampleCount + '，部分 ' + t.partialSampleCount + '（含首样本 CPU 基线、新生后代创建时间无法确认/可能低估、采样错误/截断/缺根/磁盘不可用），缺测 ' + t.missingSampleCount + '；覆盖窗口 ' + mdNum(t.aggregates.coverageMs, 'ms') + '；缺测字段保持 null，绝不当 0');
  lines.push('');
  lines.push('## 实时峰值与汇总');
  lines.push('');
  lines.push('| 指标 | 峰值 | 时间/说明 |');
  lines.push('| --- | --- | --- |');
  lines.push('| CPU 峰值 | ' + mdNum(t.peaks.cpuPct, '%（容量）') + ' | ' + (t.peaks.cpuAt || '—') + ' |');
  lines.push('| CPU 均值（有数值的样本算术） | ' + mdNum(t.aggregates.cpuMeanPct, '%（容量）') + ' | 实时采样派生 |');
  lines.push('| RSS 峰值 | ' + mdNum(t.peaks.rssMB, 'MB') + ' | ' + (t.peaks.rssAt || '—') + ' |');
  lines.push('| RSS 均值（有效样本算术） | ' + mdNum(t.aggregates.rssMeanMB, 'MB') + ' | 实时采样派生 |');
  lines.push('| 线程峰值 | ' + mdNum(t.peaks.threads) + ' | ' + (t.peaks.threadsAt || '—') + ' |');
  lines.push('| 自有进程数峰值 | ' + mdNum(t.peaks.processCount) + ' | ' + (t.peaks.processAt || '—') + ' |');
  lines.push('| 累计 CPU 时间 | ' + mdNum(t.peaks.cpuTimeMs, 'ms') + ' | 任务树累计（第一次观测计入已发生累计一次，后续仅加增量；缺失重现不重复累计） |');
  lines.push('| 磁盘读取峰值 | ' + mdBytes(t.peaks.diskReadBytes) + ' | 平台可用：' + (t.peaks.diskAvailable ? '是' : '否/缺测') + ' |');
  lines.push('| 磁盘写入峰值 | ' + mdBytes(t.peaks.diskWriteBytes) + ' | 平台可用：' + (t.peaks.diskAvailable ? '是' : '否/缺测') + ' |');
  lines.push('');
  lines.push('## 与 W12 任务后 rusage 区分');
  lines.push('');
  const pr = t.postRunResource;
  lines.push('- W13 实时峰值：CPU ' + mdNum(t.peaks.cpuPct, '%（容量）') + '，RSS ' + mdNum(t.peaks.rssMB, 'MB') + '，线程 ' + mdNum(t.peaks.threads) + '，样本覆盖 ' + mdNum(t.aggregates.coverageMs, 'ms') + '（来源：实时进程树采样，非任务后汇总）');
  lines.push('- W12 任务后 rusage 汇总：measurementTiming=' + (pr.measurementTiming || '—') + '；CPU 可用=' + pr.cpuAvailable + '，CPU 均值=' + mdNum(pr.cpuAvgPct, '%（容量）') + '，CPU 时间=' + mdNum(pr.cpuTimeMs, 'ms') + '；内存可用=' + pr.memoryAvailable + '，峰值=' + mdNum(pr.memoryPeakMB, pr.rssUnit || 'MB') + '；说明：' + mdCell(pr.note || pr.basis || '—'));
  lines.push('- 两者口径、窗口与采样方式不同：W12/W07 为任务结束后一次性 rusage 汇总，W13 为运行中真实时间序列；不可互相替代。');
  lines.push('');
  lines.push('## 预算告警降噪');
  lines.push('');
  lines.push('- 告警统计：原始超阈 ' + t.alertStats.rawExceedances + ' 次，原始缺测 ' + t.alertStats.rawMissingSamples + ' 次，原始事件 ' + t.alertStats.rawEvents + '，聚合输出 ' + t.alertStats.emittedAlerts + ' 条，抑制重复 ' + t.alertStats.suppressed + ' 条');
  lines.push('- 策略：' + t.alertStats.policy);
  if (t.alerts.length === 0) lines.push('- 本任务未触发预算/缺测告警。');
  else for (const alert of t.alerts) lines.push('- [' + alert.kind + '/' + alert.severity + '] ' + alert.message + '（首次 ' + alert.firstAt + '，末次 ' + alert.lastAt + '）');
  lines.push('');
  lines.push('## 疑似持续增长观察（不能断言泄漏）');
  lines.push('');
  lines.push('- 结论：' + (t.growth.suspected ? '疑似持续增长' : '未判定持续增长') + '；' + t.growth.basis);
  lines.push('- 样本 ' + t.growth.sampleCount + '（有效 ' + t.growth.validSampleCount + '），窗口 ' + mdNum(t.growth.spanMs, 'ms') + '，起点/终点 ' + mdNum(t.growth.startMB, 'MB') + ' → ' + mdNum(t.growth.endMB, 'MB') + '，变化 ' + mdNum(t.growth.deltaMB, 'MB') + '，斜率 ' + mdNum(t.growth.slopeMBPerSec, 'MB/s') + '，上升比例 ' + mdNum(t.growth.positiveDeltaRatio) + '，R² ' + mdNum(t.growth.r2));
  lines.push('- 边界：' + t.growth.note);
  lines.push('');
  lines.push('## 并发资源竞争观察');
  lines.push('');
  lines.push('- 观测任务 ' + snapshot.concurrency.observedTasks + '，重叠对 ' + snapshot.concurrency.overlappingPairs + '，疑似资源竞争对 ' + snapshot.concurrency.suspectedPairs + '；' + snapshot.concurrency.note);
  if (snapshot.concurrency.pairs.length === 0) lines.push('- 本任务未观测到与其它任务重叠窗口。');
  else for (const pair of snapshot.concurrency.pairs) lines.push('- 与 `' + pair.taskIds.find((id) => id !== t.taskId) + '` 重叠 ' + mdNum(pair.overlapMs, 'ms') + '；合计峰值上界 CPU ' + mdNum(pair.combinedPeakCpuPct, '%') + ' / RSS ' + mdNum(pair.combinedPeakRssMB, 'MB') + '；疑似=' + pair.suspected + '；' + pair.note);
  lines.push('');
  lines.push('## 采样时间序列（最多上限内真实样本，不补点）');
  lines.push('');
  if (t.samples.length === 0) lines.push('- 无样本（任务过短、未登记子进程或采样前已退出；缺测不补零）。');
  else {
    lines.push('| seq | 时间（UTC） | 相对单调 ms | 实际间隔 ms | 质量/缺测 | 进程 | 线程 | CPU%（容量） | 累计 CPU ms | RSS MB | 磁盘读/写 bytes |');
    lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
    for (const s of t.samples) {
      lines.push('| ' + s.seq + ' | ' + s.at + ' | ' + mdCell(s.monoMs) + ' | ' + (s.actualIntervalMs === null ? '—' : mdCell(s.actualIntervalMs)) + ' | ' +
        mdCell(s.quality) + (s.missingReason ? '/' + s.missingReason : '') + ' | ' + mdCell(s.processCount) + ' | ' + mdCell(s.threadCount) + ' | ' +
        mdCell(s.cpuPct) + ' | ' + mdCell(s.cpuTimeMs) + ' | ' + mdCell(s.rssMB) + ' | ' +
        (s.diskAvailable ? mdCell(s.diskReadBytes) + ' / ' + mdCell(s.diskWriteBytes) : '缺测（不补零）') + ' |');
    }
  }
  lines.push('');
  lines.push('## 完整性/安全与平台限制');
  lines.push('');
  lines.push('- 完整性：PID 复用拒绝 ' + t.integrity.rejectedPidReuse + '，跨任务越界拒绝 ' + t.integrity.rejectedCrossTask + '，非自有进程拒绝 ' + t.integrity.rejectedForeignProcesses + '，采样器错误 ' + t.integrity.providerErrors + '；仅含自有子进程树聚合值，不含 PID/命令行/环境/路径/凭据。');
  lines.push('- 平台/数据限制：');
  for (const item of snapshot.limitations) lines.push('  - ' + item);
  lines.push('');
  return lines.join('\n');
}

function mkAlertList(alertAgg, budgets) {
  const alerts = [];
  const pushAlert = (kind, metric, threshold, acc, message) => {
    if (!acc || acc.count <= 0) return;
    alerts.push({
      id: kind, kind, metric, severity: 'warning', threshold,
      peak: acc.peak === null ? null : round(acc.peak, 3),
      exceedSampleCount: acc.count, firstAt: acc.firstAt, lastAt: acc.lastAt, message, deduped: true
    });
  };
  pushAlert('cpu-budget', 'cpuPct', budgets.cpuPct, alertAgg.cpu,
    '任务自有进程树实时 CPU 峰值 ' + (alertAgg.cpu.peak === null ? '—' : round(alertAgg.cpu.peak, 2) + '%') + ' 达到逻辑核容量预算 ' + budgets.cpuPct + '%（' + alertAgg.cpu.count + ' 个样本超阈，已聚合为 1 条告警）');
  pushAlert('memory-budget', 'rssMB', budgets.rssMB, alertAgg.rss,
    '任务自有进程树实时 RSS 峰值 ' + (alertAgg.rss.peak === null ? '—' : round(alertAgg.rss.peak, 2) + ' MB') + ' 达到内存预算 ' + budgets.rssMB + ' MB（' + alertAgg.rss.count + ' 个样本超阈，已聚合为 1 条告警）');
  pushAlert('thread-budget', 'threads', budgets.threads, alertAgg.threads,
    '任务自有进程树实时线程峰值 ' + (alertAgg.threads.peak === null ? '—' : Math.round(alertAgg.threads.peak)) + ' 达到线程预算 ' + budgets.threads + '（' + alertAgg.threads.count + ' 个样本超阈，已聚合为 1 条告警）');
  if (alertAgg.missing && alertAgg.missing.count > 0) {
    alerts.push({
      id: 'sampling-degraded', kind: 'sampling-degraded', metric: 'sampleQuality', severity: 'warning', threshold: 0,
      peak: null, exceedSampleCount: alertAgg.missing.count, firstAt: alertAgg.missing.firstAt, lastAt: alertAgg.missing.lastAt,
      message: '实时采样存在 ' + alertAgg.missing.count + ' 个缺测样本（字段保持 null 不补零，已聚合为 1 条告警）', deduped: true
    });
  }
  return alerts.slice(0, 8);
}

export class W13MonitorCenter {
  constructor(options = {}) {
    this.provider = createDefaultW13Provider(options);
    this.sampleIntervalMs = normalizeW13IntervalMs(options.sampleIntervalMs);
    this.maxSamplesPerTask = Number.isInteger(options.maxSamplesPerTask) && options.maxSamplesPerTask >= 4 && options.maxSamplesPerTask <= 2000
      ? options.maxSamplesPerTask : W13_MAX_SAMPLES_PER_TASK;
    this.historyLimit = Number.isInteger(options.historyLimit) && options.historyLimit >= 2 && options.historyLimit <= 200
      ? options.historyLimit : W13_DEFAULT_HISTORY_LIMIT;
    this.budgets = normalizeW13Budgets(options.budgets);
    this.logicalCpus = Number.isInteger(options.logicalCpus) && options.logicalCpus > 0 && options.logicalCpus <= 1024
      ? options.logicalCpus : Math.max(1, Number(os.availableParallelism && os.availableParallelism()) || 1);
    this.nowMs = typeof options.nowMs === 'function' ? options.nowMs : () => Date.now();
    this.monoNowMs = typeof options.monoNowMs === 'function' ? options.monoNowMs : () => Number(process.hrtime.bigint() / 1000n) / 1000;
    this.tasks = new Map();
    this.order = [];
    this.sessions = new Map();
    this.totalRecorded = 0;
    this.closed = false;
    this.startedAt = isoAt(this.nowMs());
    this.runtime = {
      activeSamplers: 0, totalSamplersStarted: 0, totalSamplersStopped: 0,
      lastSampleAt: null, providerLastError: null, lastStopReason: null,
      staleResultsRejected: 0, invalidResultsRejected: 0
    };
  }

  _providerStatus() {
    const st = this.provider.getRuntimeStatus ? this.provider.getRuntimeStatus() : {};
    return Object.assign({ logicalCpus: this.logicalCpus }, st);
  }

  _makeSession(record, task) {
    return {
      taskId: record.taskId,
      record,
      taskMeta: { action: task.action, line: task.line || null, label: record.label, projects: record.projects.slice(), project: record.project },
      timer: null, immediateHandle: null, immediateScheduled: false, sampling: false, stopped: false,
      roots: new Map(),
      rootFirstSeenMonoMs: null,
      startMonoMs: this.monoNowMs(),
      startWallMs: this.nowMs(),
      lastSampleMonoMs: null,
      lastValidSampleMonoMs: null,
      lastValidTreeComplete: null,
      lastValidRootPids: null,
      lastValidSampleClock: null,
      sampleSeq: 0,
      prevCpuByPid: new Map(),
      prevDiskByPid: new Map(),
      pidStartTokens: new Map(),
      cpuBaselineInitialized: false,
      cpuTotalMs: 0,
      diskTotalReadBytes: 0,
      diskTotalWriteBytes: 0,
      diskInitialized: false,
      logicalCpus: this.logicalCpus,
      stats: {
        observed: 0, stored: 0, valid: 0, ok: 0, partial: 0, missing: 0, diskAvail: 0, diskMissing: 0,
        intervalMin: null, intervalMax: null, intervalSum: 0, intervalCount: 0, maxGapMs: 0,
        firstMono: null, lastMono: null, prevMono: null,
        cpuSum: 0, cpuCount: 0, rssSum: 0, rssCount: 0,
        peaks: emptyW13Peaks(),
        alertAgg: {
          cpu: { count: 0, peak: null, firstAt: null, lastAt: null },
          rss: { count: 0, peak: null, firstAt: null, lastAt: null },
          threads: { count: 0, peak: null, firstAt: null, lastAt: null },
          missing: { count: 0, firstAt: null, lastAt: null }
        }
      }
    };
  }

  _startTimer(session) {
    if (session.stopped || this.closed) return;
    const handle = setInterval(() => {
      if (session.stopped || this.closed) return;
      this._sampleSession(session, 'interval');
    }, this.sampleIntervalMs);
    if (typeof handle.unref === 'function') handle.unref();
    session.timer = handle;
  }

  beginTask(task) {
    if (this.closed || !task || typeof task.id !== 'string' || !W13_TASK_ID_RE.test(task.id)) return null;
    if (this.sessions.has(task.id) || this.tasks.has(task.id)) return this.tasks.get(task.id) || null;
    const record = createW13Record(task, {
      sampleIntervalMs: this.sampleIntervalMs,
      maxSamplesPerTask: this.maxSamplesPerTask,
      budgets: this.budgets,
      nowMs: task.startedAt ? parseIsoMs(task.startedAt) || this.nowMs() : this.nowMs()
    }, this._providerStatus());
    const session = this._makeSession(record, task);
    this.tasks.set(record.taskId, record);
    this.order.push(record.taskId);
    this.sessions.set(record.taskId, session);
    this.totalRecorded += 1;
    this.runtime.totalSamplersStarted += 1;
    this.runtime.activeSamplers = this.sessions.size;
    this._trimHistory();
    this._startTimer(session);
    return clone(record);
  }

  async warmup() {
    if (this.closed) return false;
    if (this.provider && typeof this.provider.warmup === 'function') {
      try { return await this.provider.warmup(); } catch (error) { this.runtime.providerLastError = 'provider-warmup-error'; return false; }
    }
    return true;
  }

  runTask(task, fn) {
    if (!task || typeof fn !== 'function') return typeof fn === 'function' ? fn() : undefined;
    if (!this.sessions.has(task.id)) this.beginTask(task);
    return runWithW13TaskContext({ taskId: task.id, owner: this }, fn);
  }

  registerRootChild(taskId, child, role = 'child') {
    if (this.closed) return false;
    const session = this.sessions.get(taskId);
    if (!session || session.stopped) return false;
    if (!child || typeof child !== 'object') return false;
    const pid = child.pid;
    if (!Number.isInteger(pid) || pid < 2 || pid > 4194304 || pid === process.pid) return false;
    if (session.roots.has(pid)) return true;
    for (const [otherId, other] of this.sessions) {
      if (otherId !== taskId && other.roots && other.roots.has(pid)) {
        session.record.integrity.rejectedCrossTask += 1;
        session.record.updatedAt = isoAt(this.nowMs());
        return false;
      }
    }
    if (session.roots.size >= W13_MAX_ROOTS_PER_TASK) return false;
    const entry = { pid, child, role: safeReason(role, 32) || 'child', registeredMonoMs: this.monoNowMs(), exited: false };
    session.roots.set(pid, entry);
    if (session.rootFirstSeenMonoMs === null) session.rootFirstSeenMonoMs = entry.registeredMonoMs;
    const remove = () => {
      entry.exited = true;
      if (session.roots.get(pid) === entry) session.roots.delete(pid);
    };
    if (typeof child.once === 'function') {
      try { child.once('exit', remove); child.once('close', remove); } catch (error) { /* 清理钩子隔离 */ }
    }
    this._scheduleImmediate(session);
    return true;
  }

  _scheduleImmediate(session) {
    if (session.stopped || this.closed || session.immediateScheduled) return;
    session.immediateScheduled = true;
    session.immediateHandle = setImmediate(() => {
      session.immediateScheduled = false;
      session.immediateHandle = null;
      if (!session.stopped && !this.closed && session.roots.size > 0) this._sampleSession(session, 'immediate');
    });
    if (typeof session.immediateHandle.unref === 'function') session.immediateHandle.unref();
  }

  _rootAlive(entry) {
    if (!entry || entry.exited === true) return false;
    const child = entry.child;
    if (child && ((child.exitCode !== null && child.exitCode !== undefined) || (child.signalCode !== null && child.signalCode !== undefined))) return false;
    return true;
  }

  _liveRootPids(session) {
    const pids = [];
    for (const [pid, entry] of session.roots) {
      if (this._rootAlive(entry)) pids.push(pid); else { entry.exited = true; session.roots.delete(pid); }
    }
    return pids;
  }

  _nextSampleTimes(session, monoNow) {
    // 纯计算，不在此处推进 lastSampleMonoMs；只有实际写入样本（含缺测样本）时才在 _appendSample 推进，
    // 避免过期/被拒结果或失败采样悄悄改变下一次实际间隔。
    if (session.rootFirstSeenMonoMs === null) return { monoMs: 0, actualIntervalMs: null };
    const monoMs = round(Math.max(0, monoNow - session.startMonoMs), 3);
    const actualIntervalMs = session.lastSampleMonoMs === null
      ? round(Math.max(0, monoNow - session.rootFirstSeenMonoMs), 3)
      : round(Math.max(0, monoNow - session.lastSampleMonoMs), 3);
    return { monoMs, actualIntervalMs };
  }

  async _sampleSession(session, trigger = 'interval') {
    if (session.stopped || this.closed || session.sampling) return;
    const rootPids = this._liveRootPids(session);
    if (rootPids.length === 0) return;
    const rootEntries = new Map();
    for (const pid of rootPids) rootEntries.set(pid, session.roots.get(pid));
    session.sampling = true;
    let result;
    try { result = await this.provider.sample(rootPids); } catch (error) {
      result = { ok: false, error: 'provider-exception' };
    }
    // 非手动触发时让采样期间已发生的子进程退出事件先落入事件循环，避免把“根刚好在返回前退出”误记成缺测样本；
    // 期间保持 session.sampling=true，防止同一任务定时/立即触发重入产生重复样本。手动 sampleTaskNow 保持确定性同步顺序。
    if (trigger !== 'manual') await new Promise((resolve) => setImmediate(resolve));
    session.sampling = false;
    if (session.stopped || this.closed || this.sessions.get(session.taskId) !== session) return;
    // JS 接收端复核：本次请求发出的根仍登记为同一 child 对象且存活；若期间根退出/替换/新登记，丢弃过期结果。
    const stillRegistered = rootPids.every((pid) => {
      const entry = rootEntries.get(pid);
      return Boolean(entry && session.roots.get(pid) === entry && this._rootAlive(entry));
    });
    const liveNow = this._liveRootPids(session);
    const sameLiveSet = liveNow.length === rootPids.length && rootPids.every((pid) => liveNow.includes(pid));
    if (!stillRegistered || !sameLiveSet) {
      this.runtime.staleResultsRejected = (this.runtime.staleResultsRejected || 0) + 1;
      return;
    }
    const monoNow = this.monoNowMs();
    const wallNow = this.nowMs();
    const times = this._nextSampleTimes(session, monoNow);
    this._recordSampleResult(session, result, { monoNow, wallNow, times, rootPids, trigger });
  }

  _baseSample(session, sampleSeq, wallNow, times, quality, missingReason) {
    return {
      seq: sampleSeq,
      at: isoAt(wallNow),
      monoMs: times.monoMs,
      actualIntervalMs: times.actualIntervalMs,
      quality,
      missingReason: missingReason ? (safeReason(missingReason, 60) || 'sampler-missing') : null,
      processCount: null, rootCount: null, threadCount: null, cpuPct: null, cpuTimeMs: null, rssMB: null,
      diskAvailable: false, diskReadBytes: null, diskWriteBytes: null
    };
  }

  _appendSample(session, sample, monoNow) {
    session.sampleSeq += 1;
    session.lastSampleMonoMs = monoNow;
    this.runtime.lastSampleAt = sample.at;
    const record = session.record;
    const stats = session.stats;
    stats.observed += 1;
    if (record.samples.length < this.maxSamplesPerTask) {
      record.samples.push(sample);
      stats.stored += 1;
    } else {
      record.samplesTruncated = true;
    }
    if (sample.actualIntervalMs !== null) {
      stats.intervalSum += sample.actualIntervalMs; stats.intervalCount += 1;
      stats.intervalMin = stats.intervalMin === null ? sample.actualIntervalMs : Math.min(stats.intervalMin, sample.actualIntervalMs);
      stats.intervalMax = stats.intervalMax === null ? sample.actualIntervalMs : Math.max(stats.intervalMax, sample.actualIntervalMs);
    }
    if (stats.firstMono === null) stats.firstMono = sample.monoMs;
    stats.lastMono = sample.monoMs;
    if (stats.prevMono !== null) stats.maxGapMs = Math.max(stats.maxGapMs, sample.monoMs - stats.prevMono);
    stats.prevMono = sample.monoMs;
    if (sample.quality === 'missing') {
      stats.missing += 1;
      stats.diskMissing += 1;
      const acc = stats.alertAgg.missing;
      acc.count += 1; acc.firstAt = acc.firstAt || sample.at; acc.lastAt = sample.at;
      record.integrity.providerErrors += 1;
    } else {
      stats.valid += 1;
      if (sample.quality === 'partial') stats.partial += 1; else stats.ok += 1;
      if (typeof sample.cpuPct === 'number') {
        stats.cpuSum += sample.cpuPct; stats.cpuCount += 1;
        if (stats.peaks.cpuPct === null || sample.cpuPct > stats.peaks.cpuPct) { stats.peaks.cpuPct = sample.cpuPct; stats.peaks.cpuAt = sample.at; }
        if (sample.cpuPct >= record.budgets.cpuPct) {
          const acc = stats.alertAgg.cpu; acc.count += 1; acc.peak = Math.max(acc.peak || 0, sample.cpuPct); acc.firstAt = acc.firstAt || sample.at; acc.lastAt = sample.at;
        }
      }
      if (typeof sample.rssMB === 'number') {
        stats.rssSum += sample.rssMB; stats.rssCount += 1;
        if (stats.peaks.rssMB === null || sample.rssMB > stats.peaks.rssMB) { stats.peaks.rssMB = sample.rssMB; stats.peaks.rssAt = sample.at; }
        if (sample.rssMB >= record.budgets.rssMB) {
          const acc = stats.alertAgg.rss; acc.count += 1; acc.peak = Math.max(acc.peak || 0, sample.rssMB); acc.firstAt = acc.firstAt || sample.at; acc.lastAt = sample.at;
        }
      }
      if (typeof sample.threadCount === 'number') {
        if (stats.peaks.threads === null || sample.threadCount > stats.peaks.threads) { stats.peaks.threads = sample.threadCount; stats.peaks.threadsAt = sample.at; }
        if (sample.threadCount >= record.budgets.threads) {
          const acc = stats.alertAgg.threads; acc.count += 1; acc.peak = Math.max(acc.peak || 0, sample.threadCount); acc.firstAt = acc.firstAt || sample.at; acc.lastAt = sample.at;
        }
      }
      if (typeof sample.processCount === 'number' && (stats.peaks.processCount === null || sample.processCount > stats.peaks.processCount)) {
        stats.peaks.processCount = sample.processCount; stats.peaks.processAt = sample.at;
      }
      if (typeof sample.cpuTimeMs === 'number' && (stats.peaks.cpuTimeMs === null || sample.cpuTimeMs > stats.peaks.cpuTimeMs)) stats.peaks.cpuTimeMs = sample.cpuTimeMs;
      if (sample.diskAvailable === true) {
        stats.diskAvail += 1;
        if (typeof sample.diskReadBytes === 'number') { stats.peaks.diskAvailable = true; if (stats.peaks.diskReadBytes === null || sample.diskReadBytes > stats.peaks.diskReadBytes) stats.peaks.diskReadBytes = sample.diskReadBytes; }
        if (typeof sample.diskWriteBytes === 'number') { stats.peaks.diskAvailable = true; if (stats.peaks.diskWriteBytes === null || sample.diskWriteBytes > stats.peaks.diskWriteBytes) stats.peaks.diskWriteBytes = sample.diskWriteBytes; }
      } else stats.diskMissing += 1;
    }
    this._refreshRecord(session);
  }

  _refreshRecord(session) {
    const record = session.record;
    const stats = session.stats;
    const finished = record.finishedAt !== null;
    const nowWall = finished ? parseIsoMs(record.finishedAt) : this.nowMs();
    const startWall = parseIsoMs(record.startedAt) || nowWall;
    const taskDurationMs = record.durationMs !== null ? record.durationMs : Math.max(0, nowWall - startWall);
    record.sampleCountObserved = stats.observed;
    record.sampleCountStored = record.samples.length;
    record.missingSampleCount = stats.missing;
    record.partialSampleCount = stats.partial;
    record.validSampleCount = stats.valid;
    record.peaks = Object.assign(emptyW13Peaks(), {
      cpuPct: stats.peaks.cpuPct === null ? null : round(stats.peaks.cpuPct, 3),
      cpuAt: stats.peaks.cpuAt,
      rssMB: stats.peaks.rssMB === null ? null : round(stats.peaks.rssMB, 3),
      rssAt: stats.peaks.rssAt,
      threads: stats.peaks.threads,
      threadsAt: stats.peaks.threadsAt,
      processCount: stats.peaks.processCount,
      processAt: stats.peaks.processAt,
      cpuTimeMs: stats.peaks.cpuTimeMs === null ? null : round(stats.peaks.cpuTimeMs, 3),
      diskReadBytes: stats.peaks.diskReadBytes,
      diskWriteBytes: stats.peaks.diskWriteBytes,
      diskAvailable: stats.peaks.diskAvailable
    });
    const coverageMs = stats.firstMono !== null && stats.lastMono !== null ? Math.max(0, stats.lastMono - stats.firstMono) : 0;
    record.aggregates = {
      observedSampleCount: stats.observed,
      storedSampleCount: record.samples.length,
      validSampleCount: stats.valid,
      okSampleCount: stats.ok,
      partialSampleCount: stats.partial,
      missingSampleCount: stats.missing,
      diskAvailableSampleCount: stats.diskAvail,
      diskMissingSampleCount: stats.diskMissing,
      samplesTruncated: record.samplesTruncated,
      actualIntervalMinMs: stats.intervalMin === null ? null : round(stats.intervalMin, 3),
      actualIntervalMaxMs: stats.intervalMax === null ? null : round(stats.intervalMax, 3),
      actualIntervalMeanMs: stats.intervalCount > 0 ? round(stats.intervalSum / stats.intervalCount, 3) : null,
      maxGapMs: round(stats.maxGapMs, 3),
      coverageMs: round(coverageMs, 3),
      coverageRatio: taskDurationMs > 0 ? round(Math.min(1, coverageMs / taskDurationMs), 4) : null,
      taskDurationMs: round(taskDurationMs, 3),
      cpuMeanPct: stats.cpuCount > 0 ? round(stats.cpuSum / stats.cpuCount, 3) : null,
      rssMeanMB: stats.rssCount > 0 ? round(stats.rssSum / stats.rssCount, 3) : null
    };
    record.alerts = mkAlertList(stats.alertAgg, record.budgets);
    const rawExceedances = stats.alertAgg.cpu.count + stats.alertAgg.rss.count + stats.alertAgg.threads.count;
    const rawMissingSamples = stats.alertAgg.missing.count;
    const rawEvents = rawExceedances + rawMissingSamples;
    record.alertStats = {
      rawExceedances, rawMissingSamples, rawEvents,
      emittedAlerts: record.alerts.length,
      suppressed: Math.max(0, rawEvents - record.alerts.length),
      policy: emptyW13AlertStats().policy
    };
    record.growth = analyzeW13Growth(record.samples);
    record.updatedAt = isoAt(this.nowMs());
  }

  _recordSampleResult(session, result, ctx) {
    const { monoNow, wallNow, times, rootPids } = ctx;
    const record = session.record;
    const sampleSeq = session.sampleSeq + 1;
    const appendMissing = (reason) => {
      const sample = this._baseSample(session, sampleSeq, wallNow, times, 'missing', reason);
      this._appendSample(session, sample, monoNow);
      return sample;
    };
    if (!result || typeof result !== 'object' || result.ok !== true) {
      const reason = result && result.error ? result.error : 'sampler-missing';
      if (this.provider && typeof this.provider.getRuntimeStatus === 'function') {
        const ps = this.provider.getRuntimeStatus();
        if (ps && ps.lastError) this.runtime.providerLastError = ps.lastError;
      }
      appendMissing(reason);
      return;
    }
    // 接收端严格校验结果归属/结构：拒绝伪造 callerPid/helper 进程/非法记录，绝不把外来数据写入样本。
    const processKeys = ['pid', 'parentPid', 'startToken', 'cpuTimeMs', 'rssBytes', 'threads', 'diskReadBytes', 'diskWriteBytes'];
    const processListValid = Array.isArray(result.processes) && result.processes.length <= 192 && result.processes.every((p) => {
      if (!p || typeof p !== 'object' || Array.isArray(p)) return false;
      const pk = Object.keys(p);
      if (pk.length !== processKeys.length || !processKeys.every((k) => Object.prototype.hasOwnProperty.call(p, k))) return false;
      if (!Number.isInteger(p.pid) || p.pid <= 1 || p.pid > 4194304) return false;
      if (!Number.isInteger(p.parentPid) || p.parentPid <= 1 || p.parentPid > 4194304) return false;
      if (typeof p.startToken !== 'string' || !/^[0-9]{1,24}$/.test(p.startToken)) return false;
      if (typeof p.cpuTimeMs !== 'number' || !Number.isFinite(p.cpuTimeMs) || p.cpuTimeMs < 0) return false;
      if (!Number.isInteger(p.rssBytes) || p.rssBytes < 0) return false;
      if (!Number.isInteger(p.threads) || p.threads < 0 || p.threads > 100000) return false;
      const readOk = p.diskReadBytes === null || (Number.isInteger(p.diskReadBytes) && p.diskReadBytes >= 0);
      const writeOk = p.diskWriteBytes === null || (Number.isInteger(p.diskWriteBytes) && p.diskWriteBytes >= 0);
      return readOk && writeOk;
    });
    const callerSafe = result.callerPid === undefined || result.callerPid === null || result.callerPid === process.pid;
    const helperSafe = result.helperPid === undefined || result.helperPid === null || (Number.isInteger(result.helperPid) && result.helperPid > 1);
    const logicalSafe = result.logicalCpus === undefined || result.logicalCpus === null || (Number.isInteger(result.logicalCpus) && result.logicalCpus >= 1 && result.logicalCpus <= 1024);
    const errorsSafe = result.errors === undefined || (Array.isArray(result.errors) && result.errors.length <= 64);
    const errorsTruncatedSafe = result.errorsTruncated === undefined || typeof result.errorsTruncated === 'boolean';
    const missingRootsSafe = result.missingRoots === undefined || (Array.isArray(result.missingRoots) && result.missingRoots.length <= 32 && result.missingRoots.every((x) => Number.isInteger(x) && x > 1 && x <= 4194304));
    let currentSampleClock = null;
    let sampleClockSafe = true;
    if (result.sampleClock !== undefined && result.sampleClock !== null) {
      currentSampleClock = normalizeW13SampleClock(result.sampleClock);
      if (currentSampleClock === null) sampleClockSafe = false;
    }
    let ownershipInvalid = !processListValid || !callerSafe || !helperSafe || !logicalSafe || !errorsSafe || !errorsTruncatedSafe || !missingRootsSafe || !sampleClockSafe;
    if (!ownershipInvalid && Number.isInteger(result.helperPid)) {
      if (result.processes.some((p) => p.pid === result.helperPid || p.pid === process.pid || p.pid === result.callerPid)) ownershipInvalid = true;
      if (rootPids.includes(result.helperPid)) ownershipInvalid = true;
    }
    if (!ownershipInvalid && Number.isInteger(result.callerPid)) {
      const by = new Map();
      for (const p of result.processes) if (!by.has(p.pid)) by.set(p.pid, p);
      for (const rootPid of rootPids) {
        const rp = by.get(rootPid);
        if (rp && rp.parentPid !== result.callerPid) { ownershipInvalid = true; break; }
      }
    }
    if (ownershipInvalid) {
      this.runtime.invalidResultsRejected = (this.runtime.invalidResultsRejected || 0) + 1;
      record.integrity.rejectedForeignProcesses += 1;
      this.runtime.providerLastError = 'invalid-provider-result';
      appendMissing('invalid-owned-result');
      return;
    }
    const byPid = new Map();
    for (const p of result.processes) if (!byPid.has(p.pid)) byPid.set(p.pid, p);
    const reachable = [];
    const includedPids = new Set();
    const rootOfPid = new Map();
    let rejectedReuse = 0;
    let rejectedRootMissing = 0;
    let rootsIncluded = 0;
    for (const rootPid of rootPids) {
      const rootProc = byPid.get(rootPid);
      if (!rootProc) { rejectedRootMissing += 1; continue; }
      const knownRoot = session.pidStartTokens.get(rootPid);
      if (knownRoot !== undefined && knownRoot !== rootProc.startToken) {
        rejectedReuse += 1;
        record.integrity.rejectedPidReuse += 1;
        continue;
      }
      let rootOk = false;
      const queue = [rootProc];
      const seen = new Set();
      for (let head = 0; head < queue.length; head += 1) {
        const cur = queue[head];
        if (seen.has(cur.pid)) continue;
        seen.add(cur.pid);
        const known = session.pidStartTokens.get(cur.pid);
        if (known !== undefined && known !== cur.startToken) {
          rejectedReuse += 1;
          record.integrity.rejectedPidReuse += 1;
          continue;
        }
        session.pidStartTokens.set(cur.pid, cur.startToken);
        if (!includedPids.has(cur.pid)) {
          includedPids.add(cur.pid);
          reachable.push(cur);
          rootOfPid.set(cur.pid, rootPid);
          if (cur.pid === rootPid) rootOk = true;
        }
        for (const candidate of result.processes) {
          if (candidate.parentPid === cur.pid && !seen.has(candidate.pid)) queue.push(candidate);
        }
      }
      if (rootOk) rootsIncluded += 1;
    }
    let foreign = 0;
    for (const p of result.processes) {
      if (!includedPids.has(p.pid)) {
        const known = session.pidStartTokens.get(p.pid);
        if (known === undefined || known !== p.startToken) foreign += 1;
      }
    }
    if (foreign > 0) record.integrity.rejectedForeignProcesses += foreign;
    const rawErrors = Array.isArray(result.errors) ? result.errors : [];
    const samplerErrors = rawErrors.length > 0 || result.errorsTruncated === true;
    const treeComplete = rejectedReuse === 0 && rejectedRootMissing === 0 && rootsIncluded === rootPids.length && foreign === 0 && !samplerErrors;
    if (reachable.length === 0) {
      // 根进程在采样请求进行期间自然退出：若采样时仍存活而返回时已全部退出，不伪造尾部缺测样本；仅当根仍存活却缺测才记录缺测/降级。
      if (rejectedReuse === 0 && rejectedRootMissing >= rootPids.length && this._liveRootPids(session).length === 0) return;
      const reason = rejectedReuse > 0 ? 'pid-reuse-rejected' : (rejectedRootMissing >= rootPids.length ? 'root-process-unavailable' : 'no-owned-process');
      appendMissing(reason);
      return;
    }
    const logicalCpus = Math.max(1, record.source.logicalCpus || session.logicalCpus || 1);
    let rssBytesSum = 0;
    let threadsSum = 0;
    let cpuCurrentSum = 0;
    let diskReadAll = true; let diskWriteAll = true;
    for (const p of reachable) {
      cpuCurrentSum += p.cpuTimeMs;
      rssBytesSum += p.rssBytes;
      threadsSum += p.threads;
      if (typeof p.diskReadBytes !== 'number' || typeof p.diskWriteBytes !== 'number') { diskReadAll = false; diskWriteAll = false; }
    }
    // CPU 口径：
    // - 首个有效样本只建立每进程累计基线，cpuPct=null（partial/cpu-baseline），绝不以注册后极短间隔除启动累计 CPU；
    // - 已见同 startToken 进程用 ΔCPU_i / Δt_i(该进程自身最后观测以来的单调间隔) / logicalCpus * 100 后求和；
    // - 从第二点起，可确认在上一有效采样点之后新创建的后代，按完整有效采样窗口
    //   （当前采样与上一有效采样的单调时间差）把首次累计 CPU 计入树占比；
    //   确认依据优先为同域已验证的 mach_absolute_time/startToken 起点晚于上一采样结束并早于当前结束，
    //   否则仅在上一有效样本完整遍历（无缺根/错误/截断/外来进程）且可靠归属到上一轮已有根时确认；
    // - 无法确认的新生后代不计入本次 CPU 速率（只将其累计 CPU 计入任务累计一次），并标 partial/new-descendant-unverified 说明低估；
    // - 缺失后重现的已见进程保留旧基线只取增量；缺测样本不推进/清空 CPU 基线；总累计 CPU 只加首次累计与后续增量，不重复累计。
    const firstBaseline = session.cpuBaselineInitialized !== true;
    let cpuPct = null;
    let zeroInterval = false;
    let anyTimedPrev = false;
    let cpuDeltaTotal = 0;
    let contributionsPct = 0;
    let newConfirmedCount = 0;
    let newConfirmedCpuMs = 0;
    let newUnverifiedCount = 0;
    if (firstBaseline) {
      session.cpuBaselineInitialized = true;
      session.cpuTotalMs = cpuCurrentSum;
      session.prevCpuByPid = new Map();
    } else {
      const prevClock = session.lastValidSampleClock;
      const prevTreeComplete = session.lastValidTreeComplete === true;
      const prevRootSet = session.lastValidRootPids instanceof Set ? session.lastValidRootPids : null;
      const lastValidMono = session.lastValidSampleMonoMs;
      const fullWindowMs = lastValidMono !== null ? Math.max(0, monoNow - lastValidMono) : 0;
      let clockPairTrusted = false;
      let prevEndTicks = null;
      let curEndTicks = null;
      let curStartTicks = null;
      if (currentSampleClock && prevClock && currentSampleClock.verified === true && prevClock.verified === true &&
          currentSampleClock.source === prevClock.source && currentSampleClock.unit === prevClock.unit &&
          currentSampleClock.timebaseNumer === prevClock.timebaseNumer &&
          currentSampleClock.timebaseDenom === prevClock.timebaseDenom) {
        prevEndTicks = ticksBigInt(prevClock.endTicks);
        curEndTicks = ticksBigInt(currentSampleClock.endTicks);
        curStartTicks = ticksBigInt(currentSampleClock.startTicks);
        const prevStartTicks = ticksBigInt(prevClock.startTicks);
        if (prevStartTicks !== null && prevEndTicks !== null && curStartTicks !== null && curEndTicks !== null &&
            prevStartTicks <= prevEndTicks && curStartTicks >= prevEndTicks && curEndTicks >= prevEndTicks) {
          clockPairTrusted = true;
        }
      }
      for (const p of reachable) {
        const prev = session.prevCpuByPid.get(p.pid);
        if (prev && prev.startToken === p.startToken) {
          const delta = Math.max(0, p.cpuTimeMs - prev.cpuTimeMs);
          const elapsed = Math.max(0, monoNow - prev.monoMs);
          cpuDeltaTotal += delta;
          if (elapsed > 0) {
            anyTimedPrev = true;
            contributionsPct += (delta / elapsed / logicalCpus) * 100;
          }
        } else {
          // 新见进程：累计 CPU 只计入任务累计一次；速率是否计入取决于能否审慎确认其创建于上一有效采样点之后。
          const cumulative = Math.max(0, p.cpuTimeMs);
          cpuDeltaTotal += cumulative;
          const rootTag = rootOfPid.get(p.pid);
          let confirmed = false;
          if (clockPairTrusted) {
            const startTicks = ticksBigInt(p.startToken);
            // 同域可信时钟对存在时作为权威判据：仅当出生晚于上一采样结束且不晚于当前采样结束才计入；
            // 若出生在上一采样结束前/当前结束之后，则不再回退“完整遍历”推断，避免把更早 CPU 计入本窗口。
            confirmed = startTicks !== null && startTicks > prevEndTicks && startTicks <= curEndTicks;
          } else if (prevTreeComplete && prevRootSet && rootTag !== undefined && prevRootSet.has(rootTag)) {
            // 上一轮完整遍历且本轮归属链可靠地回到上一轮已存在的根：可确认该后代在上一轮采样后新创建。
            confirmed = true;
          }
          if (confirmed) {
            newConfirmedCount += 1;
            newConfirmedCpuMs += cumulative;
          } else {
            newUnverifiedCount += 1;
          }
        }
      }
      session.cpuTotalMs += cpuDeltaTotal;
      if (newConfirmedCount > 0) {
        if (fullWindowMs > 0) {
          anyTimedPrev = true;
          contributionsPct += (newConfirmedCpuMs / fullWindowMs / logicalCpus) * 100;
        } else if (newConfirmedCpuMs > 0) {
          zeroInterval = true;
        }
      }
      if (anyTimedPrev) cpuPct = round(clamp(contributionsPct, 0, 100), 3);
      else zeroInterval = true;
    }
    for (const p of reachable) {
      session.prevCpuByPid.set(p.pid, { startToken: p.startToken, cpuTimeMs: p.cpuTimeMs, monoMs: monoNow });
    }
    if (session.prevCpuByPid.size > 2048) {
      for (const key of Array.from(session.prevCpuByPid.keys())) {
        if (session.prevCpuByPid.size <= 2048) break;
        if (!includedPids.has(key)) session.prevCpuByPid.delete(key);
      }
    }
    const rssMB = round(rssBytesSum / 1000000, 3);
    let diskAvailable = diskReadAll && diskWriteAll;
    let diskReadBytes = null; let diskWriteBytes = null;
    if (diskAvailable) {
      if (!session.diskInitialized) {
        let sumR = 0; let sumW = 0;
        for (const p of reachable) { sumR += p.diskReadBytes; sumW += p.diskWriteBytes; }
        session.diskTotalReadBytes = sumR; session.diskTotalWriteBytes = sumW;
        session.diskInitialized = true;
      } else {
        let deltaR = 0; let deltaW = 0;
        for (const p of reachable) {
          const prev = session.prevDiskByPid.get(p.pid);
          if (prev && prev.startToken === p.startToken) {
            deltaR += Math.max(0, p.diskReadBytes - prev.read);
            deltaW += Math.max(0, p.diskWriteBytes - prev.write);
          } else {
            // 新见进程：计入当前累计字节一次；缺失后重现的同 token 进程走上面的增量，绝不重复累计。
            deltaR += Math.max(0, p.diskReadBytes);
            deltaW += Math.max(0, p.diskWriteBytes);
          }
        }
        session.diskTotalReadBytes += deltaR; session.diskTotalWriteBytes += deltaW;
      }
      for (const p of reachable) {
        session.prevDiskByPid.set(p.pid, { startToken: p.startToken, read: p.diskReadBytes, write: p.diskWriteBytes });
      }
      if (session.prevDiskByPid.size > 2048) {
        for (const key of Array.from(session.prevDiskByPid.keys())) {
          if (session.prevDiskByPid.size <= 2048) break;
          if (!includedPids.has(key)) session.prevDiskByPid.delete(key);
        }
      }
      diskReadBytes = Math.round(session.diskTotalReadBytes);
      diskWriteBytes = Math.round(session.diskTotalWriteBytes);
    } else {
      diskAvailable = false; diskReadBytes = null; diskWriteBytes = null;
      // 磁盘字段缺失的样本不推进/清空磁盘基线，避免重现时重复累计或丢失已观测累计。
    }
    const partialReasons = [];
    if (newUnverifiedCount > 0) partialReasons.push('new-descendant-unverified');
    if (rejectedRootMissing > 0 || rootsIncluded < rootPids.length) partialReasons.push('partial-root-missing');
    if (samplerErrors) partialReasons.push('partial-sampler-errors');
    if (!diskAvailable) partialReasons.push('disk-io-unavailable');
    if (firstBaseline) partialReasons.push('cpu-baseline');
    else if (cpuPct === null) partialReasons.push('zero-interval');
    const quality = partialReasons.length ? 'partial' : 'ok';
    const missingReason = partialReasons.length ? partialReasons[0] : null;
    // 仅有效资源样本推进“上一有效采样点”状态；缺测样本不推进也不清空该状态（窗口可跨越缺测）。
    session.lastValidSampleMonoMs = monoNow;
    session.lastValidTreeComplete = treeComplete;
    session.lastValidRootPids = new Set(rootPids);
    session.lastValidSampleClock = currentSampleClock ? Object.assign({}, currentSampleClock) : null;
    const sample = {
      seq: sampleSeq,
      at: isoAt(wallNow),
      monoMs: times.monoMs,
      actualIntervalMs: times.actualIntervalMs,
      quality,
      missingReason,
      processCount: reachable.length,
      rootCount: rootsIncluded,
      threadCount: threadsSum,
      cpuPct,
      cpuTimeMs: round(session.cpuTotalMs, 3),
      rssMB,
      diskAvailable,
      diskReadBytes,
      diskWriteBytes
    };
    this._appendSample(session, sample, monoNow);
  }

  finishTask(task) {
    if (!task || typeof task.id !== 'string') return null;
    const session = this.sessions.get(task.id);
    if (!session) return this.tasks.has(task.id) ? clone(this.tasks.get(task.id)) : null;
    session.stopped = true;
    if (session.timer) { clearInterval(session.timer); session.timer = null; }
    if (session.immediateHandle) { try { clearImmediate(session.immediateHandle); } catch (error) { /* 已执行 */ } session.immediateHandle = null; }
    session.roots.clear();
    this.sessions.delete(task.id);
    this.runtime.activeSamplers = this.sessions.size;
    this.runtime.totalSamplersStopped += 1;
    const record = session.record;
    const finishedMs = task.finishedAt ? parseIsoMs(task.finishedAt) || this.nowMs() : this.nowMs();
    const startMs = parseIsoMs(record.startedAt) || finishedMs;
    record.state = TASK_STATES.includes(task.state) ? task.state : 'error';
    record.outcome = TASK_OUTCOMES.includes(task.outcome) ? task.outcome : 'error';
    record.finishedAt = isoAt(finishedMs);
    record.durationMs = Number.isInteger(task.durationMs) && task.durationMs >= 0 ? task.durationMs : Math.round(Math.max(0, finishedMs - startMs));
    if (record.state === 'canceled' || task.cancelRequested === true) record.stopReason = 'canceled';
    else if (record.state === 'timed-out') record.stopReason = 'timed-out';
    else if (record.state === 'error') record.stopReason = 'error';
    else record.stopReason = 'completed';
    this.runtime.lastStopReason = record.stopReason;
    record.postRunResource = sanitizeW13PostRunResource(task.resource);
    this._refreshRecord(session);
    this._trimHistory();
    return clone(record);
  }

  _trimHistory() {
    const activeIds = new Set(this.sessions.keys());
    while (this.order.length > this.historyLimit) {
      let victim = null;
      for (const id of this.order) {
        if (!activeIds.has(id)) { victim = id; break; }
      }
      if (!victim) break;
      this.order = this.order.filter((id) => id !== victim);
      this.tasks.delete(victim);
    }
  }

  records() {
    return this.order.map((id) => this.tasks.get(id)).filter(Boolean);
  }

  getTask(taskId) {
    if (typeof taskId !== 'string' || !W13_TASK_ID_RE.test(taskId)) return null;
    const record = this.tasks.get(taskId);
    return record ? clone(record) : null;
  }

  getRuntimeStatus() {
    const st = this.provider.getRuntimeStatus ? this.provider.getRuntimeStatus() : {};
    return {
      closed: this.closed,
      activeSamplers: this.sessions.size,
      totalSamplersStarted: this.runtime.totalSamplersStarted,
      totalSamplersStopped: this.runtime.totalSamplersStopped,
      lastSampleAt: this.runtime.lastSampleAt,
      providerSource: st.source || 'unknown',
      providerPlatform: st.platform || process.platform,
      providerMethod: st.method || 'unknown',
      providerCapabilities: st.capabilities ? Object.assign({}, st.capabilities) : { cpu: false, memory: false, threads: false, disk: false },
      providerAlive: st.alive === true,
      providerDegradedReason: st.degradedReason || null,
      providerLastError: st.lastError || this.runtime.providerLastError || null,
      helperRestarts: st.restarts || 0,
      helperOverhead: st.lastHelper ? Object.assign({}, st.lastHelper) : null,
      logicalCpus: this.logicalCpus,
      sampleIntervalMs: this.sampleIntervalMs,
      staleResultsRejected: this.runtime.staleResultsRejected || 0,
      invalidResultsRejected: this.runtime.invalidResultsRejected || 0
    };
  }

  getSummaryState() {
    const records = this.records();
    const nowMs = this.nowMs();
    const allSummaries = records.map((r) => summarizeW13Record(r)).sort((a, b) => (parseIsoMs(b.startedAt) || 0) - (parseIsoMs(a.startedAt) || 0));
    const concurrency = analyzeW13Concurrency(records, { nowMs, budgets: this.budgets });
    const globalAlerts = [];
    for (const rec of allSummaries) {
      for (const alert of rec.alerts) {
        if (globalAlerts.length >= 16) break;
        globalAlerts.push({ taskId: rec.taskId, action: rec.action, line: rec.line, project: rec.project, id: alert.id, kind: alert.kind, severity: alert.severity, message: alert.message, firstAt: alert.firstAt, lastAt: alert.lastAt });
      }
    }
    const sum = (key) => allSummaries.reduce((acc, r) => acc + (r.aggregates && typeof r.aggregates[key] === 'number' ? r.aggregates[key] : 0), 0);
    const alertsEmitted = allSummaries.reduce((acc, r) => acc + r.alerts.length, 0);
    const rawExceedances = allSummaries.reduce((acc, r) => acc + r.alertStats.rawExceedances, 0);
    const rawMissingSamples = allSummaries.reduce((acc, r) => acc + r.alertStats.rawMissingSamples, 0);
    const rawEvents = allSummaries.reduce((acc, r) => acc + r.alertStats.rawEvents, 0);
    const suppressed = allSummaries.reduce((acc, r) => acc + r.alertStats.suppressed, 0);
    return {
      format: W13_STATE_FORMAT,
      formatVersion: W13_FORMAT_VERSION,
      generatedAt: isoAt(nowMs),
      config: {
        sampleIntervalMs: this.sampleIntervalMs,
        maxSamplesPerTask: this.maxSamplesPerTask,
        historyLimit: this.historyLimit,
        budgets: clone(this.budgets),
        scope: 'task-owned-process-tree',
        cpuBasis: 'logical-cpu-capacity-share',
        rssUnit: 'MB',
        clock: 'monotonic(hrtime.bigint)+wall(Date.now)',
        diskIO: 'platform-dependent（可用时累计 bytes，缺测 null 不补零）',
        projects: ['A', 'R', 'H', 'iOS', 'W'],
        notIntegrated: ['V', 'T', 'D'],
        taskWhitelist: ['run-line(A/R/H/iOS)', 'run-patrol(W)', 'run-w11-full(W)', 'w11-resume(W)', 'w11-verify(W)']
      },
      runtime: this.getRuntimeStatus(),
      summary: {
        tasksRecordedTotal: this.totalRecorded,
        retainedTasks: allSummaries.length,
        activeTasks: this.sessions.size,
        completedTasks: allSummaries.filter((r) => r.state === 'completed').length,
        canceledOrFailedTasks: allSummaries.filter((r) => ['canceled', 'error', 'timed-out'].includes(r.state)).length,
        observedSamples: sum('observedSampleCount'),
        storedSamples: sum('storedSampleCount'),
        validSamples: sum('validSampleCount'),
        partialSamples: sum('partialSampleCount'),
        missingSamples: sum('missingSampleCount'),
        diskAvailableSamples: sum('diskAvailableSampleCount'),
        alertsEmitted,
        rawExceedances,
        rawMissingSamples,
        rawEvents,
        noiseSuppressed: suppressed,
        growthSuspectedTasks: allSummaries.filter((r) => r.growth.suspected).length,
        overlappingPairs: concurrency.overlappingPairs,
        suspectedPairs: concurrency.suspectedPairs
      },
      recent: allSummaries,
      concurrency,
      globalAlerts,
      limitations: W13_LIMITATIONS.slice()
    };
  }

  compareTaskIds(baseId, candId) {
    const base = this.tasks.get(baseId);
    const cand = this.tasks.get(candId);
    if (!base || !cand) return null;
    const result = compareW13Records(base, cand);
    return Object.assign({
      format: 'u-aetheria-w13-compare',
      formatVersion: W13_FORMAT_VERSION,
      generatedAt: isoAt(this.nowMs()),
      baseline: { taskId: base.taskId, action: base.action, line: base.line, project: base.project, label: base.label, startedAt: base.startedAt, state: base.state },
      candidate: { taskId: cand.taskId, action: cand.action, line: cand.line, project: cand.project, label: cand.label, startedAt: cand.startedAt, state: cand.state }
    }, result);
  }

  async sampleTaskNow(taskId) {
    const session = this.sessions.get(taskId);
    if (!session) return null;
    await this._sampleSession(session, 'manual');
    return this.getTask(taskId);
  }

  async shutdown() {
    if (this.closed) return;
    for (const [taskId, session] of Array.from(this.sessions)) {
      session.stopped = true;
      if (session.timer) { clearInterval(session.timer); session.timer = null; }
      if (session.immediateHandle) { try { clearImmediate(session.immediateHandle); } catch (error) { /* 已执行 */ } session.immediateHandle = null; }
      session.roots.clear();
      const record = session.record;
      if (record.state === 'running' || record.state === 'queued') {
        record.state = 'canceled';
        record.outcome = 'canceled';
        record.stopReason = 'server-shutdown';
        record.finishedAt = isoAt(this.nowMs());
        record.durationMs = Math.max(0, parseIsoMs(record.finishedAt) - (parseIsoMs(record.startedAt) || parseIsoMs(record.finishedAt)));
        this._refreshRecord(session);
      }
      this.sessions.delete(taskId);
      this.runtime.totalSamplersStopped += 1;
    }
    this.runtime.activeSamplers = 0;
    try { await this.provider.stop(); } catch (error) { /* 采样器清理隔离 */ }
    this.closed = true;
  }
}
