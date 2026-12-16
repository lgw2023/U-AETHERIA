/*
 * W04 自定义 Node 测试报告器（白名单输出）。
 * 只把已映射的安全测试标识、名称、状态、耗时与接收时间写入采集器临时文件；
 * 原始测试名、错误详情/堆栈、文件路径、标准输出与标准错误一律不写入、不回显。
 */
import { getProfile, mapProfileTest } from './w04-profiles.mjs';
import {
  appendCompletionRecord,
  appendIntegrityRecord,
  createWriteState,
  W04_RECORD_KINDS
} from './w04-integrity.mjs';

export default async function* reporter(source) {
  const profile = getProfile(process.env.W04_PROFILE);
  const eventFile = process.env.W04_EVENT_FILE;
  if (!profile || typeof eventFile !== 'string' || !eventFile) return;
  const writeState = createWriteState();
  let writtenEvents = 0;
  let fallbackOrdinal = 0;
  for await (const event of source) {
    if (event.type !== 'test:pass' && event.type !== 'test:fail' && event.type !== 'test:skip') {
      continue;
    }
    const data = event.data || {};
    if (data.nesting !== 0) continue;
    if (!data.details || data.details.type !== 'test') continue;
    fallbackOrdinal += 1;
    const ordinal = Number.isInteger(data.testNumber) && data.testNumber > 0
      ? data.testNumber
      : fallbackOrdinal;
    const mapped = mapProfileTest(profile, data.name, ordinal);
    let status = 'passed';
    if (data.skip || data.todo || event.type === 'test:skip') status = 'skipped';
    else if (event.type === 'test:fail') status = 'failed';
    let durationMs = data.details.duration_ms;
    if (typeof durationMs !== 'number' || !Number.isFinite(durationMs) || durationMs < 0) {
      durationMs = 0;
    }
    const at = new Date().toISOString();
    const record = {
      kind: W04_RECORD_KINDS.EVENT,
      ordinal,
      testId: mapped ? mapped.testId : null,
      name: mapped ? mapped.name : null,
      taskId: mapped ? mapped.taskId : null,
      unmapped: !mapped,
      status,
      durationMs,
      at
    };
    if (writeState.failed) continue;
    if (appendIntegrityRecord(eventFile, record, writeState)) {
      writtenEvents += 1;
    }
  }
  if (!writeState.failed) {
    appendCompletionRecord(eventFile, {
      kind: W04_RECORD_KINDS.EVENTS_COMPLETE,
      profile: profile.id,
      target: profile.target,
      count: writtenEvents
    }, writeState);
  }
}
