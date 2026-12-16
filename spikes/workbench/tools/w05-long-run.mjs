#!/usr/bin/env node
/*
 * W05 独立无人值守长测命令（默认连续真实监控 1800 秒）：
 * 隔离 headless Chrome + monitor.html 受控实时视图 + 白名单 W-MONITOR 真负载，真实单调计时/真实采样，
 * 不暂停、控制锁定、不加速、不模拟时钟；足时且首末样本实际覆盖足时后自动结束、清理并输出小结。
 * 另提供 --self-test --duration-seconds N（1–60 秒）短时等价验证，仅用于验证同一条链路，不冒充 1800 秒认证。
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  W05_DEFAULTS,
  normalizeThresholds,
  evaluateLongRunCompletion
} from './w05-core.mjs';
import { runMonitorSession } from './w05-session.mjs';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
const EVIDENCE_DIR = path.join(WORKBENCH_ROOT, 'evidence');

const HELP = `W05 无人值守长测命令（默认 1800 秒完整实测）

正式长测（可复制命令）：
  node spikes/workbench/tools/w05-long-run.mjs

行为：
  • 默认持续 1800 秒（至少 1800，时长不可低于 1800 除非明确 --self-test）；
  • 强制隔离 headless Chrome/Chromium 打开本地 monitor.html，无网络/无监听端口/无持久化；
  • 真实白名单 W-MONITOR 负载进程 + 真实 CPU/RSS 采样，单调墙钟计时、无暂停、控制锁定；
  • 实际墙钟计时达到时长且首末真实样本覆盖足时后自动退出，明确报告完整/不完整；
  • 证据自动写入 evidence/w05-long-<随机>/ 新目录（不覆盖已有文件）：
    report.json、long-run-report.json、snapshot.json、samples.jsonl、anomalies.jsonl、
    live-desktop.png、live-narrow.png。

选项：
  --self-test              短时等价验证（仅验证同一条长测链路，不宣称 1800 秒认证）
  --duration-seconds <秒>  正式长测 1800–${W05_DEFAULTS.maxDurationSeconds}（默认 1800；格式上限 3600 预留收尾余量）；--self-test 时 1–60（默认 5）
  --interval-ms <毫秒>     采样间隔 100–60000，默认 ${W05_DEFAULTS.longIntervalMs}
  --cpu-threshold <百分比> CPU 异常阈值 0–100，默认 ${W05_DEFAULTS.cpuThresholdPct}
  --mem-threshold <MB>     内存异常阈值 0–65536，默认 ${W05_DEFAULTS.memoryThresholdMB}
  --headless               无头模式（长测始终启用，保留参数兼容）
  --help                   显示本帮助

退出码：0 完整；2 不完整；4 运行失败；130/143 信号中断（已清理并写不完整证据）。
短时自检示例（不属于日常短回归）：
  node spikes/workbench/tools/w05-long-run.mjs --self-test --duration-seconds 4 --interval-ms 500
`;

function usageError(message) {
  const error = new Error(message || '参数错误');
  error.code = 'w05-usage-error';
  return error;
}

function parseNumberFlag(value, name, min, max, integer) {
  if (typeof value !== 'string' || !/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(value)) throw usageError(name + ' 数值无效');
  const number = Number(value);
  if (!Number.isFinite(number) || number < min || number > max || (integer && !Number.isInteger(number))) {
    throw usageError(name + ' 超出范围');
  }
  return number;
}

function parseArgs(argv) {
  const options = {
    help: false,
    selfTest: false,
    durationSeconds: null,
    intervalMs: W05_DEFAULTS.longIntervalMs,
    cpuThresholdPct: W05_DEFAULTS.cpuThresholdPct,
    memoryThresholdMB: W05_DEFAULTS.memoryThresholdMB
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') { options.help = true; continue; }
    if (arg === '--self-test') { options.selfTest = true; continue; }
    if (arg === '--headless') continue;
    if (arg === '--duration-seconds' || arg === '--interval-ms' || arg === '--cpu-threshold' || arg === '--mem-threshold') {
      if (i + 1 >= argv.length) throw usageError('参数缺少取值');
      const value = argv[i + 1];
      i += 1;
      if (arg === '--duration-seconds') {
        options.durationSeconds = parseNumberFlag(value, '时长', 1, W05_DEFAULTS.maxDurationSeconds, true);
      } else if (arg === '--interval-ms') {
        options.intervalMs = parseNumberFlag(value, '采样间隔', W05_DEFAULTS.minIntervalMs, W05_DEFAULTS.maxIntervalMs, true);
      } else if (arg === '--cpu-threshold') {
        options.cpuThresholdPct = parseNumberFlag(value, 'CPU 阈值', 0, 100, false);
      } else if (arg === '--mem-threshold') {
        options.memoryThresholdMB = parseNumberFlag(value, '内存阈值', 0, 65536, false);
      }
      continue;
    }
    throw usageError('未知参数');
  }
  if (options.help) return options;
  if (options.selfTest) {
    if (options.durationSeconds === null) options.durationSeconds = 5;
    if (options.durationSeconds > 60) throw usageError('短时自检时长不得超过 60 秒');
  } else {
    if (options.durationSeconds === null) options.durationSeconds = W05_DEFAULTS.longDurationSeconds;
    if (options.durationSeconds < W05_DEFAULTS.longDurationSeconds) {
      throw usageError('正式长测时长不得少于 1800 秒；短时验证请显式使用 --self-test');
    }
  }
  try {
    normalizeThresholds({ cpuPct: options.cpuThresholdPct, memoryMB: options.memoryThresholdMB });
  } catch (error) {
    throw usageError('阈值无效');
  }
  return options;
}

function prepareOutputDir(selfTest) {
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true, mode: 0o700 });
  const dir = fs.mkdtempSync(path.join(EVIDENCE_DIR, selfTest ? 'w05-long-selftest-' : 'w05-long-'));
  fs.chmodSync(dir, 0o700);
  return dir;
}

function removeIfEmpty(dirPath) {
  try {
    if (fs.existsSync(dirPath) && fs.readdirSync(dirPath).length === 0) fs.rmdirSync(dirPath);
  } catch (error) { /* ignore */ }
}

async function main() {
  let args;
  try {
    args = parseArgs(process.argv.slice(2));
  } catch (error) {
    console.error('W05 长测参数错误：正式长测至少 1800 秒；短时等价验证请使用 --self-test --duration-seconds <1–60>。请使用 --help 查看说明。');
    process.exitCode = 1;
    return;
  }
  if (args.help) {
    process.stdout.write(HELP);
    return;
  }
  const requiredDurationMs = args.durationSeconds * 1000;
  const outDir = prepareOutputDir(args.selfTest);
  let result;
  try {
    result = await runMonitorSession({
      outputDir: outDir,
      durationMs: requiredDurationMs,
      intervalMs: args.intervalMs,
      thresholds: { cpuPct: args.cpuThresholdPct, memoryMB: args.memoryThresholdMB },
      headless: true,
      screenshots: true,
      locked: true
    });
  } catch (error) {
    removeIfEmpty(outDir);
    const safeCode = error && typeof error.code === 'string' && /^w05-[a-z0-9-]+$/.test(error.code)
      ? ': ' + error.code : '';
    console.error('W05 长测不完整：运行失败' + safeCode + '；已清理受控资源，未生成完成结论。');
    process.exitCode = 4;
    return;
  }
  const report = result.report;
  const evaluation = evaluateLongRunCompletion(report, requiredDurationMs);
  const longRunComplete = evaluation.complete === true;
  const longReport = {
    tool: 'w05-long-run',
    version: 1,
    selfTest: args.selfTest,
    certifies1800Seconds: args.selfTest ? false : true,
    requiredDurationMs,
    requiredDurationSeconds: args.durationSeconds,
    intervalMs: args.intervalMs,
    thresholds: report.thresholds,
    complete: longRunComplete,
    evaluation,
    startedAt: report.startedAt,
    endedAt: report.endedAt,
    elapsedMs: report.elapsedMs,
    coverageMs: report.coverageMs,
    monotonicCoverageMs: report.monotonicCoverageMs,
    firstSampleAt: report.firstSampleAt,
    lastSampleAt: report.lastSampleAt,
    sampleCount: report.sampleCount,
    anomalyCount: report.anomalyCount,
    anomalies: report.anomalies,
    metrics: report.metrics,
    pauseCount: report.pauseCount,
    segmentCount: report.segmentCount,
    status: report.status,
    sessionComplete: report.complete,
    durationSatisfied: report.durationSatisfied,
    target: report.target,
    snapshotFile: report.snapshotFile,
    snapshotSampleCount: report.snapshotSampleCount,
    downsampled: report.downsampled,
    downsamplePolicy: report.downsamplePolicy,
    snapshotSelection: report.snapshotSelection,
    integrity: report.integrity,
    liveView: report.liveView,
    cleanup: report.cleanup,
    sessionReportFile: 'report.json'
  };
  try {
    fs.writeFileSync(path.join(outDir, 'long-run-report.json'), JSON.stringify(longReport, null, 2) + '\n', {
      flag: 'wx',
      mode: 0o600
    });
  } catch (error) {
    console.error('W05 长测不完整：长测小结写入失败；已清理受控资源。');
    process.exitCode = 4;
    return;
  }
  const relative = path.relative(WORKBENCH_ROOT, outDir).split(path.sep).join('/');
  const metrics = report.metrics || {};
  console.log('W05 长测结果：' + (longRunComplete ? '完整（complete=true）' : '不完整（complete=false）'));
  console.log('类型：' + (args.selfTest
    ? '短时等价自检（非 1800 秒认证；仅验证同一长测链路）'
    : '正式无人值守长测（要求至少 1800 秒真实连续覆盖）'));
  console.log('要求时长：' + requiredDurationMs + ' ms；单调计时：' + report.elapsedMs +
    ' ms；首末样本覆盖（时间戳/单调）：' + report.coverageMs + ' / ' + report.monotonicCoverageMs +
    ' ms；暂停次数：' + report.pauseCount + '。');
  console.log('起止（UTC）：' + report.startedAt + ' → ' + report.endedAt);
  console.log('真实样本：' + report.sampleCount + ' 点；异常：' + report.anomalyCount + ' 段；' +
    'CPU 均值/峰值：' + (metrics.cpuAvg !== undefined ? metrics.cpuAvg + '% / ' + metrics.cpuPeak + '%' : '—') +
    '；RSS 均值/峰值：' + (metrics.memoryAvg !== undefined ? metrics.memoryAvg + ' MB / ' + metrics.memoryPeak + ' MB' : '—') + '。');
  if (!longRunComplete) {
    console.log('不完整原因：' + (evaluation.reasons.length ? evaluation.reasons.join('；') : '未满足长测完成条件') + '。');
  }
  console.log('清理：targetExited=' + (report.cleanup.targetExited ? 'true' : 'false') +
    ', browserClosed=' + (report.cleanup.browserClosed ? 'true' : 'false') +
    ', rawFilesClosed=' + (report.cleanup.rawFilesClosed ? 'true' : 'false') +
    ', temporaryArtifactsRemoved=' + (report.cleanup.temporaryArtifactsRemoved ? 'true' : 'false') + '。');
  console.log('证据目录：' + relative);
  console.log('产物：report.json / long-run-report.json / ' +
    (report.snapshotFile || '（无快照）') + ' / samples.jsonl / anomalies.jsonl' +
    (report.liveView.screenshots.length ? ' / ' + report.liveView.screenshots.join(' / ') : '') + '。');
  if (longRunComplete) process.exitCode = 0;
  else if (report.status === 'interrupted') process.exitCode = result.exitCode || 143;
  else if (report.status === 'window-closed') process.exitCode = 2;
  else process.exitCode = result.exitCode && result.exitCode !== 0 ? (result.exitCode === 4 ? 4 : 2) : 2;
}

main();
