/*
 * W05 实时性能监控纯逻辑（无 I/O、无时钟、无随机）：
 * 阈值异常判定、暂停/间断分段、峰值依据、96 点快照下采样与长测完成判定。
 * 所有输出只基于真实样本（at/cpuPct/memoryMB/seq/segment），不合成时间或数据。
 */

export const W05_DEFAULTS = Object.freeze({
  durationSeconds: 60,
  longDurationSeconds: 1800,
  intervalMs: 500,
  longIntervalMs: 1000,
  cpuThresholdPct: 70,
  memoryThresholdMB: 256,
  maxSnapshotSamples: 96,
  maxReportAnomalies: 300,
  maxLiveSamples: 180,
  maxLiveAnomalies: 12,
  maxSnapshotLogs: 240,
  maxDurationSeconds: 3500,
  maxDurationMs: 3500000,
  finishGraceCapMs: 1500,
  snapshotFormatMaxDurationMs: 3600000,
  minDurationSeconds: 1,
  minIntervalMs: 100,
  maxIntervalMs: 60000
});

export const W05_DOWNSAMPLE_POLICY = 'preserve-first-last-peaks-gap-fill';
export const W05_SNAPSHOT_STATUSES = Object.freeze([
  'completed', 'limit-reached', 'stopped', 'window-closed', 'interrupted', 'failed'
]);
export const W05_SNAPSHOT_LOG_LIMIT = 240;

export function finishGraceMs(intervalMs) {
  return Math.min(W05_DEFAULTS.finishGraceCapMs, Math.max(500, intervalMs + 250));
}

export function sampleStagnationLimitMs(intervalMs) {
  return Math.max(intervalMs * 2 + 250, 1200);
}

export function initialSampleStallMs(intervalMs) {
  return Math.max(600, Math.min(1500, intervalMs + 500));
}

export function normalizeThresholds(raw) {
  const input = raw && typeof raw === 'object' ? raw : {};
  const cpuPct = input.cpuPct === undefined ? W05_DEFAULTS.cpuThresholdPct : input.cpuPct;
  const memoryMB = input.memoryMB === undefined ? W05_DEFAULTS.memoryThresholdMB : input.memoryMB;
  if (typeof cpuPct !== 'number' || !Number.isFinite(cpuPct) || cpuPct < 0 || cpuPct > 100) {
    throw new Error('CPU 阈值无效（需 0–100）');
  }
  if (typeof memoryMB !== 'number' || !Number.isFinite(memoryMB) || memoryMB < 0 || memoryMB > 65536) {
    throw new Error('内存阈值无效（需 0–65536 MB）');
  }
  return { cpuPct, memoryMB };
}

export function continuityToleranceMs(intervalMs) {
  if (typeof intervalMs !== 'number' || !Number.isFinite(intervalMs) || intervalMs < 1) {
    throw new Error('采样间隔无效');
  }
  return Math.max(intervalMs * 2, intervalMs + 250);
}

export function sampleBreach(sample, thresholds) {
  if (!sample || typeof sample !== 'object') throw new Error('样本无效');
  if (typeof sample.cpuPct !== 'number' || !Number.isFinite(sample.cpuPct) || sample.cpuPct < 0 || sample.cpuPct > 100) {
    throw new Error('CPU 样本无效');
  }
  if (typeof sample.memoryMB !== 'number' || !Number.isFinite(sample.memoryMB) || sample.memoryMB < 0 || sample.memoryMB > 65536) {
    throw new Error('内存样本无效');
  }
  const cpu = sample.cpuPct >= thresholds.cpuPct;
  const memory = sample.memoryMB >= thresholds.memoryMB;
  return { cpu, memory, any: cpu || memory };
}

function assertSampleShape(sample) {
  if (!sample || typeof sample !== 'object' || Array.isArray(sample)) throw new Error('样本无效');
  if (!Number.isInteger(sample.seq) || sample.seq < 0) throw new Error('样本序号无效');
  if (!Number.isInteger(sample.segment) || sample.segment < 0) throw new Error('样本分段无效');
  const atMs = typeof sample.at === 'string' ? Date.parse(sample.at) : NaN;
  if (!Number.isFinite(atMs)) throw new Error('样本时间无效');
  return atMs;
}

function publicAnomaly(interval, ongoing) {
  return {
    id: interval.id,
    startAt: interval.startAt,
    endAt: interval.endAt,
    startSeq: interval.startSeq,
    endSeq: interval.endSeq,
    sampleCount: interval.sampleCount,
    thresholds: { cpuPct: interval.thresholds.cpuPct, memoryMB: interval.thresholds.memoryMB },
    cpuPeak: { at: interval.cpuPeak.at, value: interval.cpuPeak.value, seq: interval.cpuPeak.seq },
    memoryPeak: { at: interval.memoryPeak.at, value: interval.memoryPeak.value, seq: interval.memoryPeak.seq },
    cpuBreached: interval.cpuBreached,
    memoryBreached: interval.memoryBreached,
    ongoing: !!ongoing
  };
}

export function createAnomalyTracker(thresholdsInput, intervalMs) {
  const thresholds = normalizeThresholds(thresholdsInput);
  continuityToleranceMs(intervalMs);
  return {
    thresholds,
    intervalMs,
    gapLimitMs: continuityToleranceMs(intervalMs),
    active: null,
    nextId: 1
  };
}

function startInterval(tracker, sample, breach, atMs) {
  return {
    id: 'A-' + (tracker.nextId++),
    startAt: sample.at,
    endAt: sample.at,
    startSeq: sample.seq,
    endSeq: sample.seq,
    sampleCount: 1,
    thresholds: { cpuPct: tracker.thresholds.cpuPct, memoryMB: tracker.thresholds.memoryMB },
    cpuPeak: { at: sample.at, value: sample.cpuPct, seq: sample.seq },
    memoryPeak: { at: sample.at, value: sample.memoryMB, seq: sample.seq },
    cpuBreached: breach.cpu,
    memoryBreached: breach.memory,
    _segment: sample.segment,
    _lastAtMs: atMs
  };
}

function extendInterval(active, sample, breach, atMs) {
  active.endAt = sample.at;
  active.endSeq = sample.seq;
  active.sampleCount += 1;
  active._lastAtMs = atMs;
  if (sample.cpuPct > active.cpuPeak.value) {
    active.cpuPeak = { at: sample.at, value: sample.cpuPct, seq: sample.seq };
  }
  if (sample.memoryMB > active.memoryPeak.value) {
    active.memoryPeak = { at: sample.at, value: sample.memoryMB, seq: sample.seq };
  }
  active.cpuBreached = active.cpuBreached || breach.cpu;
  active.memoryBreached = active.memoryBreached || breach.memory;
}

export function pushAnomalySample(tracker, sample) {
  if (!tracker || !tracker.thresholds || tracker.gapLimitMs === undefined) {
    throw new Error('异常跟踪器无效');
  }
  const atMs = assertSampleShape(sample);
  const breach = sampleBreach(sample, tracker.thresholds);
  let closed = null;
  let started = false;
  let updated = false;
  if (tracker.active) {
    const active = tracker.active;
    const continuous = breach.any &&
      sample.segment === active._segment &&
      sample.seq === active.endSeq + 1 &&
      atMs > active._lastAtMs &&
      (atMs - active._lastAtMs) <= tracker.gapLimitMs;
    if (continuous) {
      extendInterval(active, sample, breach, atMs);
      return { closed: null, started: false, updated: true };
    }
    closed = publicAnomaly(active, false);
    tracker.active = null;
  }
  if (breach.any) {
    tracker.active = startInterval(tracker, sample, breach, atMs);
    started = true;
  }
  return { closed, started, updated };
}

export function closeActiveAnomaly(tracker) {
  if (!tracker || !tracker.active) return null;
  const closed = publicAnomaly(tracker.active, false);
  tracker.active = null;
  return closed;
}

export function snapshotActiveAnomaly(tracker) {
  if (!tracker || !tracker.active) return null;
  return publicAnomaly(tracker.active, true);
}

export function batchDetectAnomalies(samples, thresholdsInput, intervalMs) {
  const tracker = createAnomalyTracker(thresholdsInput, intervalMs);
  const closed = [];
  if (!Array.isArray(samples)) throw new Error('样本列表无效');
  for (const sample of samples) {
    const result = pushAnomalySample(tracker, sample);
    if (result.closed) closed.push(result.closed);
  }
  const last = closeActiveAnomaly(tracker);
  if (last) closed.push(last);
  return closed;
}

export function buildMandatorySeqs(total, peaks, anomalies) {
  const seqs = [];
  if (!Number.isInteger(total) || total <= 0) return seqs;
  seqs.push(0, total - 1);
  if (peaks && peaks.cpu && Number.isInteger(peaks.cpu.seq)) seqs.push(peaks.cpu.seq);
  if (peaks && peaks.memory && Number.isInteger(peaks.memory.seq)) seqs.push(peaks.memory.seq);
  (Array.isArray(anomalies) ? anomalies : []).forEach((anomaly) => {
    if (anomaly.cpuPeak && Number.isInteger(anomaly.cpuPeak.seq)) seqs.push(anomaly.cpuPeak.seq);
    if (anomaly.memoryPeak && Number.isInteger(anomaly.memoryPeak.seq)) seqs.push(anomaly.memoryPeak.seq);
    if (Number.isInteger(anomaly.startSeq)) seqs.push(anomaly.startSeq);
    if (Number.isInteger(anomaly.endSeq)) seqs.push(anomaly.endSeq);
  });
  return seqs;
}

export function selectSnapshotIndices(total, mandatoryOrdered, maxPoints) {
  if (!Number.isInteger(total) || total < 0) throw new Error('样本总数无效');
  if (!Number.isInteger(maxPoints) || maxPoints < 1) throw new Error('快照上限无效');
  if (total === 0) {
    return { indices: [], mandatoryCount: 0, preservedMandatoryCount: 0, omittedMandatoryCount: 0 };
  }
  const max = Math.min(maxPoints, total);
  const uniqueMandatory = [];
  const seenMandatory = new Set();
  for (const value of Array.isArray(mandatoryOrdered) ? mandatoryOrdered : []) {
    if (!Number.isInteger(value) || value < 0 || value >= total || seenMandatory.has(value)) continue;
    seenMandatory.add(value);
    uniqueMandatory.push(value);
  }
  const selected = new Set();
  const preservePlan = uniqueMandatory.slice(0, max);
  preservePlan.forEach((index) => selected.add(index));
  const omittedMandatoryCount = uniqueMandatory.length - preservePlan.length;
  while (selected.size < max && selected.size < total) {
    const sorted = Array.from(selected).sort((a, b) => a - b);
    let best = { len: -1, a: -1, b: total };
    let prev = -1;
    for (const index of sorted) {
      const len = index - prev - 1;
      if (len > best.len) best = { len, a: prev, b: index };
      prev = index;
    }
    const tailLen = total - prev - 1;
    if (tailLen > best.len) best = { len: tailLen, a: prev, b: total };
    if (best.len <= 0) break;
    let mid = Math.floor((best.a + best.b) / 2);
    if (selected.has(mid)) {
      let found = false;
      for (let i = best.a + 1; i < best.b; i += 1) {
        if (!selected.has(i)) { mid = i; found = true; break; }
      }
      if (!found) break;
    }
    selected.add(mid);
  }
  return {
    indices: Array.from(selected).sort((a, b) => a - b),
    mandatoryCount: uniqueMandatory.length,
    preservedMandatoryCount: preservePlan.length,
    omittedMandatoryCount
  };
}

export function downsamplePolicyFor(rawCount, snapshotCount) {
  return rawCount > snapshotCount ? W05_DOWNSAMPLE_POLICY : 'none';
}

export function evaluateLongRunCompletion(report, requiredDurationMs) {
  const reasons = [];
  if (!report || typeof report !== 'object') {
    return { complete: false, reasons: ['缺少运行报告'], requiredDurationMs, elapsedMs: null, coverageMs: null };
  }
  if (report.complete !== true) reasons.push('会话未完整正常结束');
  if (report.status !== 'limit-reached') reasons.push('未达到时限自动结束');
  if (!(typeof report.elapsedMs === 'number' && report.elapsedMs >= requiredDurationMs)) reasons.push('单调计时不足');
  if (!(typeof report.coverageMs === 'number' && report.coverageMs >= requiredDurationMs)) reasons.push('首末样本实际覆盖不足');
  if (!(typeof report.monotonicCoverageMs === 'number' && report.monotonicCoverageMs >= requiredDurationMs)) reasons.push('单调首末样本覆盖不足');
  if (report.durationSatisfied !== true) reasons.push('未确认时长覆盖满足');
  if (report.pauseCount !== 0) reasons.push('存在暂停记录');
  const cleanup = report.cleanup || {};
  if (cleanup.targetExited !== true || cleanup.browserClosed !== true ||
      cleanup.rawFilesClosed !== true || cleanup.temporaryArtifactsRemoved !== true) {
    reasons.push('清理证据不完整');
  }
  return {
    complete: reasons.length === 0,
    reasons,
    requiredDurationMs,
    elapsedMs: typeof report.elapsedMs === 'number' ? report.elapsedMs : null,
    coverageMs: typeof report.coverageMs === 'number' ? report.coverageMs : null
  };
}
