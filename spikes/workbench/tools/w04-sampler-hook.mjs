/*
 * W04 目标测试进程内采样钩子。
 * 仅通过 --import 注入受控子进程；采样该进程自身 CPU 时间与 RSS，
 * 写入由采集器提供的临时 JSONL 文件（只含时间、CPU%、RSS 十进制 MB 与脱敏完整性标记）。
 */
import os from 'node:os';
import {
  appendCompletionRecord,
  appendIntegrityRecord,
  createWriteState,
  W04_RECORD_KINDS
} from './w04-integrity.mjs';

const guard = Symbol.for('u-aetheria.w04.sampler.started');
if (!globalThis[guard]) {
  globalThis[guard] = true;
  const sampleFile = process.env.W04_SAMPLE_FILE;
  const intervalMs = Number(process.env.W04_SAMPLE_INTERVAL_MS);
  if (typeof sampleFile === 'string' && sampleFile && Number.isFinite(intervalMs) && intervalMs >= 50) {
    const profileId = process.env.W04_PROFILE || '';
    const logicalCpus = Math.max(1, typeof os.availableParallelism === 'function'
      ? os.availableParallelism()
      : (Array.isArray(os.cpus()) ? os.cpus().length : 1));
    const writeState = createWriteState();
    let sampleCount = 0;
    let previousCpu = process.cpuUsage();
    let previousWallMs = Date.now();
    let lastSampleMs = 0;

    function cleanNumber(value) {
      if (!Number.isFinite(value)) return 0;
      const normalized = value === 0 ? 0 : value;
      return normalized;
    }

    function record(first) {
      if (writeState.failed) return;
      const nowMs = Date.now();
      if (nowMs <= lastSampleMs) return;
      const cpu = process.cpuUsage();
      let cpuMicros;
      let wallMs;
      if (first) {
        cpuMicros = Math.max(0, cpu.user) + Math.max(0, cpu.system);
        wallMs = Math.max(1, Math.round(process.uptime() * 1000));
      } else {
        wallMs = nowMs - previousWallMs;
        if (wallMs <= 0) return;
        const userDelta = Math.max(0, cpu.user - previousCpu.user);
        const systemDelta = Math.max(0, cpu.system - previousCpu.system);
        cpuMicros = userDelta + systemDelta;
      }
      const rawCpuPct = (cpuMicros / (wallMs * 1000)) / logicalCpus * 100;
      const cpuPct = Math.min(100, Math.max(0, rawCpuPct));
      const memoryMB = process.memoryUsage.rss() / 1000000;
      const record = {
        kind: W04_RECORD_KINDS.SAMPLE,
        seq: sampleCount,
        at: new Date(nowMs).toISOString(),
        cpuPct: cleanNumber(Number(cpuPct.toFixed(4))),
        memoryMB: cleanNumber(Number(memoryMB.toFixed(2)))
      };
      if (!appendIntegrityRecord(sampleFile, record, writeState)) return;
      sampleCount += 1;
      previousCpu = cpu;
      previousWallMs = nowMs;
      lastSampleMs = nowMs;
    }

    record(true);
    const timer = setInterval(() => record(false), intervalMs);
    if (typeof timer.unref === 'function') timer.unref();
    process.on('exit', () => {
      clearInterval(timer);
      record(false);
      if (!writeState.failed) {
        appendCompletionRecord(sampleFile, {
          kind: W04_RECORD_KINDS.SAMPLES_COMPLETE,
          profile: profileId,
          count: sampleCount,
          intervalMs
        }, writeState);
      }
    });
  }
}
