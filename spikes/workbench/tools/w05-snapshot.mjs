/*
 * W05 实时监控脱敏快照构造器（v1.0 + 可选 meta.monitor 兼容扩展）。
 * 输入为已校验的真实采样与已关闭异常区间；仅构造白名单字段并调用工作台核心校验。
 * 快照最多 96 点，完整原始样本与异常证据由运行报告/JSONL 保留，不伪造时间或数值。
 */
import { loadWorkbenchCore, W04CollectionError } from './w04-receipt.mjs';
import {
  W05_DEFAULTS,
  normalizeThresholds,
  W05_DOWNSAMPLE_POLICY,
  W05_SNAPSHOT_STATUSES
} from './w05-core.mjs';

const SHA256_RE = /^[a-f0-9]{64}$/;
const MAX_SNAPSHOT_SAMPLES = 96;
const MAX_LOGS = 240;

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function safeNumber(value, digits) {
  return Number(value.toFixed(digits));
}

function shortTime(iso) {
  if (typeof iso !== 'string') return '—';
  const ms = iso.indexOf('.');
  const end = iso.endsWith('Z') ? iso.length - 1 : iso.length;
  const base = ms !== -1 ? iso.slice(0, ms) : iso.slice(0, end);
  const fraction = ms !== -1 ? iso.slice(ms, end) : '';
  return (base.length >= 19 ? base.slice(11, 19) : base) + (fraction ? fraction.slice(0, 4) : '');
}

function validateSnapshotSample(sample) {
  if (!isPlainObject(sample)) throw new W04CollectionError('快照样本格式无效');
  if (typeof sample.at !== 'string' || !Number.isFinite(Date.parse(sample.at))) {
    throw new W04CollectionError('快照样本时间无效');
  }
  if (typeof sample.cpuPct !== 'number' || !Number.isFinite(sample.cpuPct) || sample.cpuPct < 0 || sample.cpuPct > 100) {
    throw new W04CollectionError('快照 CPU 样本无效');
  }
  if (typeof sample.memoryMB !== 'number' || !Number.isFinite(sample.memoryMB) || sample.memoryMB < 0 || sample.memoryMB > 65536) {
    throw new W04CollectionError('快照内存样本无效');
  }
  return { at: sample.at, cpuPct: sample.cpuPct === 0 ? 0 : sample.cpuPct, memoryMB: sample.memoryMB === 0 ? 0 : sample.memoryMB };
}

function buildAnomalyLogs(anomalies, thresholds) {
  const logs = [];
  const limit = Math.min(anomalies.length, MAX_LOGS - 1);
  for (let i = 0; i < limit; i += 1) {
    const anomaly = anomalies[i];
    if (!isPlainObject(anomaly)) continue;
    const id = typeof anomaly.id === 'string' && /^A-\d+$/.test(anomaly.id) ? anomaly.id : 'A-' + (i + 1);
    const cpuPeak = anomaly.cpuPeak || {};
    const memoryPeak = anomaly.memoryPeak || {};
    const at = (anomaly.cpuBreached && typeof cpuPeak.at === 'string' && Number.isFinite(Date.parse(cpuPeak.at)))
      ? cpuPeak.at
      : ((typeof memoryPeak.at === 'string' && Number.isFinite(Date.parse(memoryPeak.at)))
        ? memoryPeak.at
        : (typeof anomaly.startAt === 'string' ? anomaly.startAt : anomaly.endAt));
    if (typeof at !== 'string' || !Number.isFinite(Date.parse(at))) continue;
    const cpuVal = typeof cpuPeak.value === 'number' && Number.isFinite(cpuPeak.value) ? cpuPeak.value : 0;
    const memVal = typeof memoryPeak.value === 'number' && Number.isFinite(memoryPeak.value) ? memoryPeak.value : 0;
    const message = ('异常段 ' + id + '：' + shortTime(anomaly.startAt) + '–' + shortTime(anomaly.endAt) +
      '；CPU 峰值 ' + safeNumber(cpuVal, 4) + '%@' + shortTime(cpuPeak.at) +
      ' ' + (anomaly.cpuBreached ? '达到' : '低于') + '阈值 / RSS 峰值 ' +
      safeNumber(memVal, 2) + ' MB@' + shortTime(memoryPeak.at) +
      ' ' + (anomaly.memoryBreached ? '达到' : '低于') + '阈值（阈值 CPU≥' +
      safeNumber(thresholds.cpuPct, 2) + '% / RSS≥' + safeNumber(thresholds.memoryMB, 2) + ' MB）').slice(0, 299);
    logs.push({
      id: 'L-W05-ANOM-' + String(i + 1).padStart(3, '0'),
      taskId: 'W-MONITOR',
      testId: 'T-W05-MONITOR-01',
      at,
      level: 'warn',
      message,
      location: 'w05://W-MONITOR/anomaly/' + id
    });
  }
  return logs;
}

export function buildMonitorSnapshot(input) {
  if (!isPlainObject(input)) throw new W04CollectionError('缺少 W05 快照构造参数');
  const {
    startedAt, endedAt, durationMs, status, complete, logicalCpus, intervalMs,
    thresholds, rawSamplesSha256, rawSampleCount, snapshotSamples, anomalies, pauseCount
  } = input;
  if (typeof startedAt !== 'string' || !Number.isFinite(Date.parse(startedAt))) throw new W04CollectionError('开始时间无效');
  if (typeof endedAt !== 'string' || !Number.isFinite(Date.parse(endedAt))) throw new W04CollectionError('结束时间无效');
  if (Date.parse(endedAt) < Date.parse(startedAt)) throw new W04CollectionError('结束时间早于开始时间');
  if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0 ||
      durationMs > W05_DEFAULTS.snapshotFormatMaxDurationMs) {
    throw new W04CollectionError('监控时长无效');
  }
  if (!W05_SNAPSHOT_STATUSES.includes(status)) throw new W04CollectionError('监控结束状态无效');
  if (typeof complete !== 'boolean') throw new W04CollectionError('完成标记无效');
  if ((status === 'limit-reached' || status === 'completed') && !complete) throw new W04CollectionError('完成状态矛盾');
  if ((status === 'window-closed' || status === 'interrupted' || status === 'failed') && complete) throw new W04CollectionError('未完整结束状态矛盾');
  if (!Number.isInteger(logicalCpus) || logicalCpus < 1 || logicalCpus > 1024) throw new W04CollectionError('逻辑核数无效');
  if (typeof intervalMs !== 'number' || !Number.isFinite(intervalMs) || intervalMs < 100 || intervalMs > 60000) {
    throw new W04CollectionError('采样间隔无效');
  }
  if (!isPlainObject(thresholds)) throw new W04CollectionError('监控阈值无效');
  const normalizedThresholds = normalizeThresholds(thresholds);
  if (typeof rawSamplesSha256 !== 'string' || !SHA256_RE.test(rawSamplesSha256)) throw new W04CollectionError('原始样本哈希无效');
  if (!Number.isInteger(rawSampleCount) || rawSampleCount < 1 || rawSampleCount > 1000000) throw new W04CollectionError('原始样本数量无效');
  if (!Array.isArray(snapshotSamples) || snapshotSamples.length < 1 || snapshotSamples.length > MAX_SNAPSHOT_SAMPLES) {
    throw new W04CollectionError('快照采样数量无效');
  }
  const expectedSnapshotCount = Math.min(rawSampleCount, MAX_SNAPSHOT_SAMPLES);
  if (snapshotSamples.length !== expectedSnapshotCount) {
    throw new W04CollectionError('快照采样数量必须为 min(原始样本数, 96)');
  }
  if (!Array.isArray(anomalies)) throw new W04CollectionError('异常记录列表无效');
  if (!Number.isInteger(pauseCount) || pauseCount < 0 || pauseCount > 1000000) throw new W04CollectionError('暂停计数无效');

  const samplesOut = [];
  let previousMs = -Infinity;
  for (const raw of snapshotSamples) {
    const sample = validateSnapshotSample(raw);
    const ms = Date.parse(sample.at);
    if (ms <= previousMs) throw new W04CollectionError('快照采样时间未严格递增');
    if (ms < Date.parse(startedAt) - 1000 || ms > Date.parse(endedAt) + 1000) {
      throw new W04CollectionError('快照采样时间不在监控窗口内');
    }
    samplesOut.push(sample);
    previousMs = ms;
  }
  const downsampled = rawSampleCount > samplesOut.length;
  const downsamplePolicy = downsampled ? W05_DOWNSAMPLE_POLICY : 'none';
  const anomalyCount = Number.isInteger(input.totalAnomalyCount) ? input.totalAnomalyCount : anomalies.length;
  if (anomalyCount < anomalies.length || anomalyCount < 0 || anomalyCount > 1000000) {
    throw new W04CollectionError('异常计数无效');
  }
  const anomalyLogs = buildAnomalyLogs(anomalies, normalizedThresholds);
  const sessionLog = {
    id: 'L-W05-SESSION',
    taskId: 'W-MONITOR',
    testId: 'T-W05-MONITOR-01',
    at: endedAt,
    level: complete ? 'info' : 'error',
    message: ('W05 实时监控会话' + (complete ? '完成' : '未完整结束') + '（' + status + '）：原始样本 ' +
      rawSampleCount + '，快照 ' + samplesOut.length + '，异常 ' + anomalyCount + ' 段，暂停 ' +
      pauseCount + ' 次，阈值 CPU≥' + safeNumber(normalizedThresholds.cpuPct, 2) + '% / RSS≥' +
      safeNumber(normalizedThresholds.memoryMB, 2) + ' MB').slice(0, 299),
    location: 'w05://W-MONITOR/session'
  };
  const logs = anomalyLogs.concat([sessionLog]).slice(0, MAX_LOGS);
  const failures = complete ? [] : [{
    id: 'F-W05-MONITOR-01',
    testId: 'T-W05-MONITOR-01',
    logId: 'L-W05-SESSION',
    location: 'w05://W-MONITOR/session',
    reason: ('实时监控会话未完整结束：' + status + '（仅保留实际采集样本，未伪造补点）').slice(0, 199)
  }];
  const latestLogId = logs[logs.length - 1] && logs[logs.length - 1].id === 'L-W05-SESSION';
  if (!latestLogId) throw new W04CollectionError('会话日志构造失败');
  const taskSummary = ('W05 受控负载会话（' + status + '）：原始样本 ' + rawSampleCount + ' 点 → 快照 ' +
    samplesOut.length + ' 点，异常 ' + anomalyCount + ' 段，暂停 ' + pauseCount + ' 次。').slice(0, 239);
  const note = ('W05 实时监控脱敏快照（W-MONITOR 受控 W 负载，非 A/R/H/iOS 真实运行）；原始 ' +
    rawSampleCount + ' 点→快照 ' + samplesOut.length + ' 点（' +
    (downsampled ? '保留首尾/异常峰值并均匀下采样' : '全量保留') + '）；异常 ' + anomalyCount +
    ' 段；完整证据与完整性哈希见运行报告。').slice(0, 239);
  const snapshot = {
    schemaVersion: '1.0',
    meta: {
      title: 'W05 实时监控快照 · W 工作台负载',
      source: 'redacted-local',
      generatedAt: endedAt,
      timezone: 'UTC',
      note,
      monitor: {
        line: 'W',
        tool: 'w05-monitor',
        target: 'W-MONITOR',
        scope: 'target-process',
        cpuBasis: 'logical-cpu-capacity-share',
        rssUnit: 'MB',
        logicalCpus,
        intervalMs,
        startedAt,
        endedAt,
        durationMs: Math.round(durationMs),
        status,
        complete,
        thresholds: {
          cpuPct: normalizedThresholds.cpuPct,
          memoryMB: normalizedThresholds.memoryMB
        },
        sampleCount: rawSampleCount,
        snapshotSampleCount: samplesOut.length,
        downsampled,
        downsamplePolicy,
        anomalyCount,
        pauseCount,
        rawSamplesSha256
      }
    },
    tasks: [{
      id: 'W-MONITOR',
      line: 'W',
      title: 'W05 实时监控 · W 工作台负载',
      status: complete ? 'passed' : 'failed',
      updatedAt: endedAt,
      summary: taskSummary,
      tags: ['W自检', '实时监控', '脱敏'],
      tests: [{
        id: 'T-W05-MONITOR-01',
        name: 'W05 实时监控会话（真实受控负载）',
        status: complete ? 'passed' : 'failed',
        durationMs: Math.round(durationMs),
        summary: complete ? '脱敏监控正常结束' : '脱敏监控未完整结束（保留实际采样）'
      }],
      failures
    }],
    logs,
    resources: { samples: samplesOut }
  };
  const core = loadWorkbenchCore();
  const validated = core.validateDataset(snapshot);
  if (!validated.ok) {
    throw new W04CollectionError('W05 监控快照未通过 v1.0 格式校验');
  }
  return {
    snapshot,
    summary: {
      rawSampleCount,
      snapshotSampleCount: samplesOut.length,
      downsampled,
      anomalyCount,
      logCount: logs.length,
      status,
      complete
    }
  };
}
