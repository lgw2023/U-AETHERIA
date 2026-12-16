/*
 * W04 采集日志完整性工具：脱敏的完整性标记、严格顺序校验与写入失败检测。
 * 只包含固定 kind、白名单 profile/target、序号、计数和安全数值；不含原始名称、错误、路径或环境值。
 */
import fs from 'node:fs';

export const W04_RECORD_KINDS = Object.freeze({
  EVENT: 'event',
  EVENTS_COMPLETE: 'events_complete',
  SAMPLE: 'sample',
  SAMPLES_COMPLETE: 'samples_complete'
});

export class W04IntegrityError extends Error {
  constructor(message) {
    super(message);
    this.name = 'W04IntegrityError';
  }
}

export function createWriteState() {
  return { failed: false };
}

export function appendIntegrityRecord(filePath, record, state) {
  if (!state || state.failed) return false;
  try {
    fs.appendFileSync(filePath, JSON.stringify(record) + '\n', { mode: 0o600 });
    return true;
  } catch (error) {
    state.failed = true;
    return false;
  }
}

export function appendCompletionRecord(filePath, record, state) {
  if (!state || state.failed) return false;
  return appendIntegrityRecord(filePath, record, state);
}

function parseLine(line) {
  let record;
  try {
    record = JSON.parse(line);
  } catch (error) {
    throw new W04IntegrityError('采集日志包含损坏记录');
  }
  if (!record || typeof record !== 'object' || Array.isArray(record)) {
    throw new W04IntegrityError('采集日志记录格式无效');
  }
  return record;
}

export function verifyEventLogLines(lines, profile) {
  if (!Array.isArray(lines) || lines.length === 0) {
    throw new W04IntegrityError('未捕获到测试事件');
  }
  let marker = null;
  const events = [];
  for (let i = 0; i < lines.length; i += 1) {
    const record = parseLine(lines[i]);
    if (record.kind === W04_RECORD_KINDS.EVENTS_COMPLETE) {
      if (marker || i !== lines.length - 1) {
        throw new W04IntegrityError('事件日志完整性标记位置或数量无效');
      }
      marker = record;
    } else if (record.kind === W04_RECORD_KINDS.EVENT) {
      if (marker) throw new W04IntegrityError('事件日志完整性标记后存在事件');
      events.push(record);
    } else {
      throw new W04IntegrityError('事件日志包含未知记录');
    }
  }
  if (!marker) throw new W04IntegrityError('事件日志缺少完整性标记');
  if (marker.profile !== profile.id || marker.target !== profile.target) {
    throw new W04IntegrityError('事件日志完整性标记与目标不匹配');
  }
  if (marker.count !== events.length) {
    throw new W04IntegrityError('事件数量与完整性标记不一致');
  }
  return events;
}

export function verifySampleLogLines(lines, profile, intervalMs) {
  if (!Array.isArray(lines) || lines.length === 0) {
    throw new W04IntegrityError('未采集到目标测试进程资源样本');
  }
  let marker = null;
  const samples = [];
  for (let i = 0; i < lines.length; i += 1) {
    const record = parseLine(lines[i]);
    if (record.kind === W04_RECORD_KINDS.SAMPLES_COMPLETE) {
      if (marker || i !== lines.length - 1) {
        throw new W04IntegrityError('采样日志完整性标记位置或数量无效');
      }
      marker = record;
    } else if (record.kind === W04_RECORD_KINDS.SAMPLE) {
      if (marker) throw new W04IntegrityError('采样日志完整性标记后存在采样点');
      if (!Number.isInteger(record.seq) || record.seq !== samples.length) {
        throw new W04IntegrityError('采样记录序号不连续');
      }
      samples.push(record);
    } else {
      throw new W04IntegrityError('采样日志包含未知记录');
    }
  }
  if (!marker) throw new W04IntegrityError('采样日志缺少完整性标记');
  if (marker.profile !== profile.id) {
    throw new W04IntegrityError('采样日志完整性标记与目标不匹配');
  }
  if (marker.intervalMs !== intervalMs) {
    throw new W04IntegrityError('采样日志完整性标记与采样间隔不一致');
  }
  if (marker.count !== samples.length) {
    throw new W04IntegrityError('采样点数量与完整性标记不一致');
  }
  if (samples.length === 0) {
    throw new W04IntegrityError('未采集到目标测试进程资源样本');
  }
  return samples.map((sample) => ({
    at: sample.at,
    cpuPct: sample.cpuPct,
    memoryMB: sample.memoryMB
  }));
}
