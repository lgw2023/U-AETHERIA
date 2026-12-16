import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const EVIDENCE = path.join(ROOT, 'evidence');
const MONITOR_RUN = path.join(ROOT, 'tools', 'monitor-run.mjs');
const LONG_RUN = path.join(ROOT, 'tools', 'w05-long-run.mjs');
const core = loadWorkbenchCore();
const RUN_DIRS = ['w05-run-a', 'w05-run-b', 'w05-run-interrupted', 'w05-run-max-boundary'];
const SENTINEL = 'W05_SENTINEL_PATH_9f3c';
const LIFECYCLE_DIR_NAME = SENTINEL + '-lifecycle';

fs.mkdirSync(EVIDENCE, { recursive: true });
for (const name of RUN_DIRS.concat([LIFECYCLE_DIR_NAME])) {
  fs.rmSync(path.join(EVIDENCE, name), { recursive: true, force: true });
}

function envWithoutNodePath() {
  const env = { ...process.env };
  delete env.NODE_PATH;
  return env;
}

function runCliSync(scriptPath, args, timeoutMs = 30000) {
  return spawnSync(process.execPath, [scriptPath, ...args], {
    cwd: ROOT,
    encoding: 'utf8',
    timeout: timeoutMs,
    env: envWithoutNodePath(),
    maxBuffer: 8 * 1024 * 1024
  });
}

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, 'utf8'));
}

function sha256(filePath) {
  return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
}

function readJsonLines(filePath) {
  const text = fs.readFileSync(filePath, 'utf8').trim();
  if (!text) return [];
  return text.split('\n').map((line) => JSON.parse(line));
}

function lineCount(filePath) {
  try {
    const text = fs.readFileSync(filePath, 'utf8').trim();
    return text ? text.split('\n').length : 0;
  } catch (error) {
    return 0;
  }
}

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(predicate, timeoutMs, intervalMs = 50) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const value = predicate();
    if (value) return value;
    await delay(intervalMs);
  }
  throw new Error('等待条件超时');
}

function spawnMonitored(args) {
  const child = spawn(process.execPath, [MONITOR_RUN, ...args], {
    cwd: ROOT,
    env: envWithoutNodePath(),
    stdio: ['pipe', 'pipe', 'pipe']
  });
  let stdout = '';
  let stderr = '';
  const waiters = [];
  function notify(data) {
    for (let i = waiters.length - 1; i >= 0; i -= 1) {
      if (waiters[i].regex.test(data)) {
        const waiter = waiters.splice(i, 1)[0];
        clearTimeout(waiter.timer);
        waiter.resolve(data);
      }
    }
  }
  child.stdout.setEncoding('utf8');
  child.stderr.setEncoding('utf8');
  child.stdout.on('data', (chunk) => {
    stdout += chunk;
    notify(stdout);
  });
  child.stderr.on('data', (chunk) => { stderr += chunk; });
  const exitPromise = new Promise((resolve) => {
    child.on('exit', (code, signal) => resolve({ code, signal }));
  });
  return {
    child,
    exitPromise,
    get stdout() { return stdout; },
    get stderr() { return stderr; },
    waitForStdout(regex, timeoutMs = 8000) {
      if (regex.test(stdout)) return Promise.resolve(stdout);
      return new Promise((resolve, reject) => {
        const waiter = { regex, resolve, timer: null };
        waiter.timer = setTimeout(() => {
          const index = waiters.indexOf(waiter);
          if (index !== -1) waiters.splice(index, 1);
          reject(new Error('等待标准输出超时：' + regex));
        }, timeoutMs);
        waiters.push(waiter);
      });
    }
  };
}

test('W05 CLI 参数与输出边界：白名单选项、拒绝覆盖/越界、不回显敏感路径、长测不可缩短', () => {
  const help = runCliSync(MONITOR_RUN, ['--help']);
  assert.equal(help.status, 0);
  assert.equal(help.stderr, '');
  assert.match(help.stdout, /--out-dir/);
  assert.match(help.stdout, /--duration/);
  assert.match(help.stdout, /--headless/);
  assert.match(help.stdout, /--stdio-control/);
  assert.match(help.stdout, /w05-long-run\.mjs/);
  assert.match(help.stdout, /1800/);
  for (const args of [
    ['--unknown-option'],
    ['--duration', '0'],
    ['--duration', '3601'],
    ['--duration', '3600'],
    ['--duration', '3501'],
    ['--duration', '1.5'],
    ['--duration'],
    ['--interval-ms', '99'],
    ['--cpu-threshold', '101'],
    ['--mem-threshold', '65537'],
    ['--out-dir', '/tmp/' + SENTINEL + '-outside'],
    ['--out-dir', 'evidence'],
    ['--out-dir', 'evidence/not-existing-parent/' + SENTINEL + '-child']
  ]) {
    const result = runCliSync(MONITOR_RUN, args);
    assert.equal(result.status, 1, args.join(' '));
    assert.equal(result.stdout.includes(SENTINEL), false);
    assert.equal(result.stderr.includes(SENTINEL), false);
    assert.equal(result.stderr.includes(ROOT), false);
  }
  const sentinelArg = runCliSync(MONITOR_RUN, ['--no-such-' + SENTINEL]);
  assert.equal(sentinelArg.status, 1);
  assert.equal(sentinelArg.stderr.includes(SENTINEL), false);

  const longDirsBefore = new Set(fs.readdirSync(EVIDENCE).filter((name) => name.startsWith('w05-long-')));
  const longHelp = runCliSync(LONG_RUN, ['--help']);
  assert.equal(longHelp.status, 0);
  assert.match(longHelp.stdout, /node spikes\/workbench\/tools\/w05-long-run\.mjs/);
  assert.match(longHelp.stdout, /1800/);
  assert.match(longHelp.stdout, /--self-test/);
  for (const args of [
    ['--duration-seconds', '5'],
    ['--duration-seconds', '1799'],
    ['--duration-seconds', '3501'],
    ['--duration-seconds', '3600'],
    ['--self-test', '--duration-seconds', '61'],
    ['--self-test', '--duration-seconds', '0'],
    ['--interval-ms', '50'],
    ['--unknown-long-option']
  ]) {
    const result = runCliSync(LONG_RUN, args);
    assert.equal(result.status, 1, args.join(' '));
    assert.equal(result.stderr.includes(ROOT), false);
    assert.equal(result.stderr.includes(SENTINEL), false);
  }
  const longDirsAfter = new Set(fs.readdirSync(EVIDENCE).filter((name) => name.startsWith('w05-long-')));
  assert.deepEqual(Array.from(longDirsAfter).sort(), Array.from(longDirsBefore).sort());
});

test('W05 CLI 实采 A：真实目标样本/曲线、异常起止峰值、脱敏快照与 W02 诊断、截图和完整性', () => {
  const outDir = path.join(EVIDENCE, 'w05-run-a');
  const result = runCliSync(MONITOR_RUN, [
    '--headless', '--duration', '2', '--interval-ms', '250',
    '--cpu-threshold', '0.1', '--mem-threshold', '20',
    '--screenshots', '--out-dir', 'evidence/w05-run-a'
  ], 30000);
  assert.equal(result.status, 0, result.stderr || result.stdout);
  assert.equal(result.stdout.includes('w05-run-a'), false);
  assert.equal(result.stdout.includes(ROOT), false);
  assert.equal(result.stderr.includes(ROOT), false);
  assert.match(result.stdout, /W05 实时监控已开始/);
  assert.match(result.stdout, /complete=true/);
  assert.match(result.stdout, /清理：targetExited=true, browserClosed=true, rawFilesClosed=true/);
  const files = ['snapshot.json', 'report.json', 'samples.jsonl', 'anomalies.jsonl', 'live-desktop.png', 'live-narrow.png'];
  for (const name of files) assert.equal(fs.existsSync(path.join(outDir, name)), true, name);
  for (const shot of ['live-desktop.png', 'live-narrow.png']) {
    const buffer = fs.readFileSync(path.join(outDir, shot));
    assert.equal(buffer.length > 10000, true, shot);
    assert.equal(buffer.subarray(0, 8).toString('hex'), '89504e470d0a1a0a');
  }
  const report = readJson(path.join(outDir, 'report.json'));
  const snapshot = readJson(path.join(outDir, 'snapshot.json'));
  const raw = readJsonLines(path.join(outDir, 'samples.jsonl'));
  const anomalyLines = readJsonLines(path.join(outDir, 'anomalies.jsonl'));
  const reportText = fs.readFileSync(path.join(outDir, 'report.json'), 'utf8');
  const snapshotText = fs.readFileSync(path.join(outDir, 'snapshot.json'), 'utf8');
  const rawText = fs.readFileSync(path.join(outDir, 'samples.jsonl'), 'utf8');
  const anomalyText = fs.readFileSync(path.join(outDir, 'anomalies.jsonl'), 'utf8');
  for (const text of [reportText, snapshotText, rawText, anomalyText]) {
    assert.equal(text.includes(ROOT), false);
    assert.equal(text.includes('/Volumes/'), false);
    assert.equal(text.includes('w05-run-a'), false);
    assert.equal(/\/Users\/|\/private\/|\/tmp\//.test(text), false);
  }
  assert.equal(report.tool, 'w05-monitor');
  assert.equal(report.mode, 'real-local');
  assert.equal(report.target.id, 'W-MONITOR');
  assert.equal(report.target.scope, 'target-process');
  assert.equal(report.target.cpuBasis, 'logical-cpu-capacity-share');
  assert.equal(report.target.rssUnit, 'MB');
  assert.equal(report.target.intervalMs, 250);
  assert.equal(report.target.logicalCpus >= 1, true);
  assert.equal(report.target.workCycles >= 1, true, '真实 W 工作台逻辑应已执行');
  assert.deepEqual(report.thresholds, { cpuPct: 0.1, memoryMB: 20 });
  assert.equal(report.status, 'limit-reached');
  assert.equal(report.complete, true);
  assert.equal(report.durationSatisfied, true);
  assert.equal(report.requestedDurationMs, 2000);
  assert.equal(report.elapsedMs >= 2000, true);
  assert.equal(report.coverageMs >= 2000, true);
  assert.equal(report.monotonicCoverageMs >= 2000, true);
  assert.equal(report.wallDurationMs > 0, true);
  assert.equal(report.pauseCount, 0);
  assert.equal(report.segmentCount, 1);
  assert.equal(Number.isFinite(Date.parse(report.startedAt)), true);
  assert.equal(report.firstSampleAt, raw[0].at);
  assert.equal(report.lastSampleAt, raw[raw.length - 1].at);
  assert.equal(report.coverageMs, Date.parse(raw[raw.length - 1].at) - Date.parse(raw[0].at));
  assert.equal(report.sampleCount, raw.length);
  assert.equal(report.sampleCount >= 6, true);
  raw.forEach((sample, index) => {
    assert.deepEqual(Object.keys(sample).sort(), ['at', 'cpuPct', 'memoryMB', 'segment', 'seq']);
    assert.equal(sample.seq, index);
    assert.equal(sample.segment, 0);
    assert.equal(Number.isFinite(Date.parse(sample.at)), true);
    if (index > 0) assert.equal(Date.parse(sample.at) > Date.parse(raw[index - 1].at), true);
    assert.equal(sample.cpuPct >= 0 && sample.cpuPct <= 100, true);
    assert.equal(sample.memoryMB > 0 && sample.memoryMB <= 65536, true);
  });
  // 真实采样与 CPU/RSS 摘要应与原始证据一致
  const cpuValues = raw.map((sample) => sample.cpuPct);
  const memValues = raw.map((sample) => sample.memoryMB);
  const maxCpu = Math.max(...cpuValues);
  const maxMem = Math.max(...memValues);
  const maxCpuIndex = cpuValues.indexOf(maxCpu);
  const maxMemIndex = memValues.indexOf(maxMem);
  assert.equal(Math.abs(report.metrics.cpuAvg - cpuValues.reduce((a, b) => a + b, 0) / raw.length) < 0.002, true);
  assert.equal(report.metrics.cpuPeak, maxCpu);
  assert.equal(report.metrics.cpuPeakAt, raw[maxCpuIndex].at);
  assert.equal(Math.abs(report.metrics.memoryAvg - memValues.reduce((a, b) => a + b, 0) / raw.length) < 0.02, true);
  assert.equal(report.metrics.memoryPeak, maxMem);
  assert.equal(report.metrics.memoryPeakAt, raw[maxMemIndex].at);
  // 异常区间起止/峰值必须有真实样本依据
  assert.equal(report.anomalyCount >= 1, true);
  assert.equal(report.anomalies.length, report.anomalyCount);
  assert.equal(anomalyLines.length, report.anomalyCount);
  assert.deepEqual(anomalyLines, report.anomalies);
  for (const anomaly of report.anomalies) {
    assert.match(anomaly.id, /^A-\d+$/);
    assert.equal(anomaly.ongoing, false);
    assert.equal(anomaly.startAt, raw[anomaly.startSeq].at);
    assert.equal(anomaly.endAt, raw[anomaly.endSeq].at);
    assert.equal(anomaly.endSeq >= anomaly.startSeq, true);
    assert.equal(anomaly.sampleCount, anomaly.endSeq - anomaly.startSeq + 1);
    assert.deepEqual(anomaly.thresholds, { cpuPct: 0.1, memoryMB: 20 });
    const section = raw.slice(anomaly.startSeq, anomaly.endSeq + 1);
    const peakCpu = Math.max(...section.map((sample) => sample.cpuPct));
    const peakMem = Math.max(...section.map((sample) => sample.memoryMB));
    const firstCpuPeak = section.find((sample) => sample.cpuPct === peakCpu);
    const firstMemPeak = section.find((sample) => sample.memoryMB === peakMem);
    assert.deepEqual(anomaly.cpuPeak, { at: firstCpuPeak.at, value: peakCpu, seq: firstCpuPeak.seq });
    assert.deepEqual(anomaly.memoryPeak, { at: firstMemPeak.at, value: peakMem, seq: firstMemPeak.seq });
    assert.equal(anomaly.cpuBreached, section.some((sample) => sample.cpuPct >= 0.1));
    assert.equal(anomaly.memoryBreached, section.some((sample) => sample.memoryMB >= 20));
    assert.equal(anomaly.cpuBreached || anomaly.memoryBreached, true);
  }
  assert.equal(report.snapshotFile, 'snapshot.json');
  assert.equal(report.snapshotSampleCount, Math.min(report.sampleCount, 96));
  assert.equal(report.downsampled, false);
  assert.equal(report.downsamplePolicy, 'none');
  assert.equal(report.snapshotSelection.omittedMandatoryCount, 0);
  assert.equal(report.snapshotSelection.rawCount, report.sampleCount);
  assert.equal(report.snapshotSelection.snapshotCount, report.snapshotSampleCount);
  assert.equal(report.integrity.rawSamplesSha256, sha256(path.join(outDir, 'samples.jsonl')));
  assert.equal(report.integrity.anomaliesSha256, sha256(path.join(outDir, 'anomalies.jsonl')));
  assert.equal(report.integrity.snapshotSha256, sha256(path.join(outDir, 'snapshot.json')));
  assert.equal(report.liveView.framesApplied > 0, true);
  assert.equal(report.liveView.externalRequestsBlocked, 0);
  assert.equal(report.liveView.pageErrors, 0);
  assert.equal(report.liveView.consoleErrors, 0);
  assert.equal(report.liveView.cspViolationCount, 0);
  assert.equal(report.liveView.localFileRequests >= 3, true);
  assert.deepEqual(report.liveView.screenshots, ['live-desktop.png', 'live-narrow.png']);
  assert.equal(report.cleanup.targetExited, true);
  assert.equal(report.cleanup.targetExitCode, 0);
  assert.equal(report.cleanup.browserClosed, true);
  assert.equal(report.cleanup.rawFilesClosed, true);
  assert.equal(report.cleanup.temporaryArtifactsRemoved, true);
  assert.equal(report.cleanup.finalFilesExclusive, true);
  assert.equal(report.errorCode, null);
  assert.equal(report.clockRegression, false);
  assert.equal(report.durationExceedsFormat, false);
  // 快照为 v1.0 + meta.monitor 兼容扩展并可供 W02 诊断
  const validated = core.validateDataset(JSON.parse(snapshotText));
  assert.equal(validated.ok, true, JSON.stringify(validated.errors));
  assert.equal(snapshot.meta.source, 'redacted-local');
  assert.equal(snapshot.meta.monitor.tool, 'w05-monitor');
  assert.equal(snapshot.meta.monitor.target, 'W-MONITOR');
  assert.equal(snapshot.meta.monitor.sampleCount, report.sampleCount);
  assert.equal(snapshot.meta.monitor.snapshotSampleCount, snapshot.resources.samples.length);
  assert.equal(snapshot.meta.monitor.durationMs, report.elapsedMs);
  assert.equal(snapshot.meta.monitor.status, 'limit-reached');
  assert.equal(snapshot.meta.monitor.complete, true);
  assert.equal(snapshot.meta.monitor.thresholds.cpuPct, 0.1);
  assert.equal(snapshot.meta.monitor.thresholds.memoryMB, 20);
  assert.equal(snapshot.meta.monitor.rawSamplesSha256, report.integrity.rawSamplesSha256);
  assert.equal(snapshot.meta.monitor.pauseCount, 0);
  assert.equal(snapshot.meta.note.length <= 240, true);
  assert.equal(snapshot.tasks.length, 1);
  assert.equal(snapshot.tasks[0].id, 'W-MONITOR');
  assert.equal(snapshot.tasks[0].line, 'W');
  assert.equal(snapshot.tasks[0].status, 'passed');
  assert.equal(snapshot.tasks[0].tests.length, 1);
  assert.equal(snapshot.tasks[0].tests[0].id, 'T-W05-MONITOR-01');
  assert.equal(snapshot.tasks[0].tests[0].status, 'passed');
  assert.equal(snapshot.tasks[0].failures.length, 0);
  assert.equal(snapshot.logs.length, report.anomalyCount + 1);
  assert.equal(snapshot.logs.some((log) => log.level === 'warn' && /异常段 A-1/.test(log.message)), true);
  assert.equal(snapshot.logs.some((log) => log.id === 'L-W05-SESSION' && log.level === 'info'), true);
  const metrics = core.getResourceMetrics(snapshot.resources.samples);
  assert.equal(metrics.sampleCount, snapshot.resources.samples.length);
  assert.equal(metrics.cpuPeak >= 0.1, true);
  assert.equal(metrics.memoryPeak >= 20, true);
  const located = core.locateTestFailure(snapshot, 'W-MONITOR', 'T-W05-MONITOR-01');
  assert.equal(located.failure, null);
  assert.equal(located.task.status, 'passed');
  assert.equal(located.test.status, 'passed');
});

test('W05 CLI 实采 B 与 W03 多次对比：不同会话时长不判明显变慢、保留状态对齐，资源口径/原始样本数/阈值/间隔/核数/跨采集口径保护', () => {
  const outDirB = path.join(EVIDENCE, 'w05-run-b');
  const resultB = runCliSync(MONITOR_RUN, [
    '--headless', '--duration', '3', '--interval-ms', '250',
    '--cpu-threshold', '0.1', '--mem-threshold', '20',
    '--out-dir', 'evidence/w05-run-b'
  ], 30000);
  assert.equal(resultB.status, 0, resultB.stderr || resultB.stdout);
  assert.match(resultB.stdout, /complete=true/);
  const snapshotA = readJson(path.join(EVIDENCE, 'w05-run-a', 'snapshot.json'));
  const snapshotB = readJson(path.join(outDirB, 'snapshot.json'));
  const reportB = readJson(path.join(outDirB, 'report.json'));
  assert.equal(core.validateDataset(snapshotB).ok, true);
  assert.equal(reportB.complete, true);
  assert.equal(reportB.status, 'limit-reached');
  assert.equal(reportB.requestedDurationMs, 3000);
  assert.equal(reportB.monotonicCoverageMs >= 3000, true);
  assert.equal(reportB.snapshotFile, 'snapshot.json');
  assert.equal(reportB.cleanup.targetExited, true);
  assert.equal(reportB.cleanup.browserClosed, true);
  assert.equal(reportB.liveView.screenshots.length, 0);

  const comparison = core.compareDatasets(snapshotA, snapshotB);
  assert.equal(comparison.tests.length, 1);
  assert.equal(comparison.tests[0].line, 'W');
  assert.equal(comparison.tests[0].taskId, 'W-MONITOR');
  assert.equal(comparison.tests[0].testId, 'T-W05-MONITOR-01');
  assert.equal(Boolean(comparison.tests[0].baseline && comparison.tests[0].candidate), true);
  assert.equal(comparison.counts.new_failed, 0);
  assert.equal(comparison.counts.persistent_failed, 0);
  assert.equal(comparison.counts.slower, 0);
  assert.equal(comparison.counts.regressions, 0);
  assert.equal(comparison.counts.added, 0);
  assert.equal(comparison.counts.missing, 0);
  assert.equal(comparison.tests[0].monitorSession, true);
  assert.equal(comparison.tests[0].durationRegressionExcluded, true);
  assert.equal(comparison.tests[0].category, 'unchanged');
  assert.equal(comparison.tests[0].slower, false);
  assert.equal(comparison.tests[0].baseline.status, 'passed');
  assert.equal(comparison.tests[0].candidate.status, 'passed');
  assert.equal(comparison.tests[0].durationDeltaMs >= 500, true);
  assert.equal(comparison.tests[0].durationDeltaPct >= 20, true);
  assert.match(comparison.tests[0].note, /不参与明显变慢判定/);
  assert.match(comparison.tests[0].durationBasisNote, /监控会话时长/);
  assert.equal(comparison.resources.hasBothSamples, true);
  assert.equal(comparison.resources.collectionChecked, true);
  assert.equal(comparison.resources.monitorChecked, true);
  assert.equal(comparison.resources.monitorScope.anyMonitor, true);
  assert.equal(comparison.resources.monitorScope.anyDownsampled, false);
  assert.equal(comparison.resources.comparable, false);
  assert.equal(comparison.resources.anyAbnormal, false);
  const samplingReasons = comparison.resources.mismatchReasons.join('；');
  assert.equal(/采集口径不一致|监控阈值不同|采样间隔不同|逻辑核数不同|下采样策略不同/.test(samplingReasons), false, samplingReasons);
  assert.match(samplingReasons, /监控原始样本数不同（\d+ vs \d+）/);
  assert.equal(snapshotA.meta.monitor.sampleCount !== snapshotB.meta.monitor.sampleCount, true);
  assert.equal(/样本|跨度|时刻/.test(samplingReasons), true, samplingReasons);

  const clone = (value) => JSON.parse(JSON.stringify(value));
  const collectionLike = clone(snapshotB);
  delete collectionLike.meta.monitor;
  collectionLike.meta.title = 'W04 对照回执';
  collectionLike.meta.collection = {
    line: 'W',
    tool: 'w04-collector',
    target: 'W-UNIT',
    scope: 'target-test-process',
    cpuBasis: 'logical-cpu-capacity-share',
    rssUnit: 'MB',
    logicalCpus: snapshotB.meta.monitor.logicalCpus,
    sampleIntervalMs: snapshotB.meta.monitor.intervalMs,
    timeoutMs: 60000
  };
  assert.equal(core.validateDataset(collectionLike).ok, true);
  const mixed = core.compareDatasets(snapshotA, collectionLike);
  assert.equal(mixed.resources.collectionChecked, true);
  assert.equal(mixed.resources.comparable, false);
  assert.match(mixed.resources.mismatchReasons.join('；'), /采集口径不一致（基线与候选分别为 W05 实时监控 与 W04 本地采集）/);
  assert.equal(mixed.resources.anyAbnormal, false);

  const diffThresholds = clone(snapshotB);
  diffThresholds.meta.monitor.thresholds.cpuPct = 9;
  assert.equal(core.validateDataset(diffThresholds).ok, true);
  const thresholdComparison = core.compareDatasets(snapshotA, diffThresholds);
  assert.equal(thresholdComparison.resources.comparable, false);
  assert.match(thresholdComparison.resources.mismatchReasons.join('；'), /监控阈值不同/);
  assert.equal(thresholdComparison.resources.anyAbnormal, false);

  const diffInterval = clone(snapshotB);
  diffInterval.meta.monitor.intervalMs = 500;
  assert.equal(core.validateDataset(diffInterval).ok, true);
  const intervalComparison = core.compareDatasets(snapshotA, diffInterval);
  assert.match(intervalComparison.resources.mismatchReasons.join('；'), /采样间隔不同/);
  assert.equal(intervalComparison.resources.comparable, false);

  const diffCores = clone(snapshotB);
  diffCores.meta.monitor.logicalCpus += 1;
  assert.equal(core.validateDataset(diffCores).ok, true);
  const coresComparison = core.compareDatasets(snapshotA, diffCores);
  assert.match(coresComparison.resources.mismatchReasons.join('；'), /逻辑核数不同/);
  assert.equal(coresComparison.resources.comparable, false);

  const plainSynthetic = clone(snapshotB);
  delete plainSynthetic.meta.monitor;
  plainSynthetic.meta.source = 'synthetic';
  plainSynthetic.meta.title = '普通合成对照';
  plainSynthetic.tasks[0].line = 'A';
  plainSynthetic.tasks[0].id = 'A-X';
  plainSynthetic.tasks[0].tests[0].id = 'T-A-X';
  plainSynthetic.logs.forEach((log) => { log.taskId = 'A-X'; log.testId = 'T-A-X'; });
  plainSynthetic.logs = plainSynthetic.logs.filter((log) => log.level === 'info');
  assert.equal(core.validateDataset(plainSynthetic).ok, true);
  const mixedPlain = core.compareDatasets(plainSynthetic, snapshotA);
  assert.equal(mixedPlain.resources.collectionChecked, true);
  assert.equal(mixedPlain.resources.comparable, false);
  assert.match(mixedPlain.resources.mismatchReasons.join('；'), /采集口径不一致（仅候选为 W05 实时监控）/);
  assert.equal(mixedPlain.resources.anyAbnormal, false);
});

test('W05 CLI 真实暂停/恢复/停止与隐私：暂停不补点、间断切断异常、白名单控制、回显不含路径', async () => {
  const outDir = path.join(EVIDENCE, LIFECYCLE_DIR_NAME);
  let proc = null;
  try {
    proc = spawnMonitored([
      '--headless', '--duration', '10', '--interval-ms', '250',
      '--cpu-threshold', '0.1', '--mem-threshold', '20',
      '--stdio-control', '--out-dir', 'evidence/' + LIFECYCLE_DIR_NAME
    ]);
    await proc.waitForStdout(/W05 实时监控已开始/, 10000);
    const samplesPath = path.join(outDir, 'samples.jsonl');
    await waitFor(() => lineCount(samplesPath) >= 2, 6000);
    proc.child.stdin.write('echo-' + SENTINEL + '\n');
    await delay(150);
    assert.equal(proc.stdout.includes('echo-' + SENTINEL), false);
    assert.equal(proc.stdout.includes(SENTINEL), false);
    const beforePause = lineCount(samplesPath);
    assert.equal(beforePause >= 2, true);
    proc.child.stdin.write('pause\n');
    await proc.waitForStdout(/W05 控制：已暂停/, 5000);
    const pausedCount = lineCount(samplesPath);
    assert.equal(pausedCount >= beforePause, true);
    await delay(950);
    assert.equal(lineCount(samplesPath), pausedCount, '暂停期间不得产生补点或伪造样本');
    proc.child.stdin.write('resume\n');
    await proc.waitForStdout(/W05 控制：已恢复/, 5000);
    await waitFor(() => lineCount(samplesPath) > pausedCount, 5000);
    const afterResume = lineCount(samplesPath);
    assert.equal(afterResume > pausedCount, true);
    await delay(150);
    proc.child.stdin.write('stop\n');
    await proc.waitForStdout(/W05 控制：已停止/, 5000);
    const exit = await Promise.race([proc.exitPromise, delay(6000).then(() => null)]);
    assert.ok(exit, '停止后应及时退出');
    assert.equal(exit.code, 0);
    assert.equal(proc.stdout.includes(SENTINEL), false);
    assert.equal(proc.stderr.includes(SENTINEL), false);
    assert.equal(proc.stdout.includes(ROOT), false);
    assert.equal(proc.stderr.includes(ROOT), false);
    const report = readJson(path.join(outDir, 'report.json'));
    const snapshot = readJson(path.join(outDir, 'snapshot.json'));
    const raw = readJsonLines(path.join(outDir, 'samples.jsonl'));
    const reportText = fs.readFileSync(path.join(outDir, 'report.json'), 'utf8');
    const snapshotText = fs.readFileSync(path.join(outDir, 'snapshot.json'), 'utf8');
    const rawText = fs.readFileSync(path.join(outDir, 'samples.jsonl'), 'utf8');
    for (const text of [reportText, snapshotText, rawText]) {
      assert.equal(text.includes(SENTINEL), false);
      assert.equal(text.includes(ROOT), false);
      assert.equal(text.includes('/Volumes/'), false);
    }
    assert.equal(report.status, 'stopped');
    assert.equal(report.complete, true);
    assert.equal(report.durationSatisfied, false);
    assert.equal(report.pauseCount >= 1, true);
    assert.equal(report.segmentCount >= 2, true);
    assert.equal(report.sampleCount, raw.length);
    assert.equal(report.sampleCount >= pausedCount + 1, true);
    assert.equal(report.cleanup.targetExited, true);
    assert.equal(report.cleanup.browserClosed, true);
    assert.equal(report.cleanup.rawFilesClosed, true);
    const segments = new Set(raw.map((sample) => sample.segment));
    assert.equal(segments.has(0), true);
    assert.equal(segments.has(1), true);
    const lastSeg0 = raw.filter((sample) => sample.segment === 0).slice(-1)[0];
    const firstSeg1 = raw.find((sample) => sample.segment === 1);
    assert.ok(lastSeg0 && firstSeg1);
    const gapMs = Date.parse(firstSeg1.at) - Date.parse(lastSeg0.at);
    assert.equal(gapMs > 800, true, '暂停间隔必须真实保留且不得用样本填充：' + gapMs);
    for (let i = 1; i < raw.length; i += 1) {
      assert.equal(raw[i].seq, i);
      assert.equal(Date.parse(raw[i].at) > Date.parse(raw[i - 1].at), true);
      assert.equal(raw[i].segment >= raw[i - 1].segment, true);
    }
    assert.equal(report.anomalyCount >= 2, true);
    assert.equal(report.anomalies.length, report.anomalyCount);
    for (const anomaly of report.anomalies) {
      assert.equal(anomaly.ongoing, false);
      assert.equal(raw[anomaly.startSeq].segment, raw[anomaly.endSeq].segment, '异常区间不得跨暂停/分段');
      assert.equal(raw.slice(anomaly.startSeq, anomaly.endSeq + 1).every((sample) => sample.segment === raw[anomaly.startSeq].segment), true);
      assert.equal(anomaly.startAt, raw[anomaly.startSeq].at);
      assert.equal(anomaly.endAt, raw[anomaly.endSeq].at);
    }
    assert.equal(report.anomalies.some((anomaly) => raw[anomaly.startSeq].segment === 0), true);
    assert.equal(report.anomalies.some((anomaly) => raw[anomaly.startSeq].segment === 1), true);
    const validated = core.validateDataset(JSON.parse(snapshotText));
    assert.equal(validated.ok, true, JSON.stringify(validated.errors));
    assert.equal(snapshot.meta.monitor.status, 'stopped');
    assert.equal(snapshot.meta.monitor.complete, true);
    assert.equal(snapshot.meta.monitor.pauseCount, report.pauseCount);
    assert.equal(snapshot.meta.monitor.sampleCount, report.sampleCount);
    assert.equal(snapshot.meta.monitor.rawSamplesSha256, report.integrity.rawSamplesSha256);
    assert.equal(snapshot.logs.some((log) => log.id === 'L-W05-SESSION' && /暂停 1 次/.test(log.message)), true);
  } finally {
    if (proc && proc.child.exitCode === null && proc.child.signalCode === null) {
      try { proc.child.kill('SIGKILL'); } catch (error) { /* ignore */ }
    }
    if (proc && proc.child.stdin) {
      try { proc.child.stdin.end(); } catch (error) { /* ignore */ }
    }
    fs.rmSync(outDir, { recursive: true, force: true });
  }
});

test('W05 CLI 信号中断清理：SIGTERM 后退出、目标/浏览器/文件清理、写不完整报告与真实快照', async () => {
  const outDir = path.join(EVIDENCE, 'w05-run-interrupted');
  let proc = null;
  try {
    proc = spawnMonitored([
      '--headless', '--duration', '20', '--interval-ms', '250',
      '--cpu-threshold', '70', '--mem-threshold', '256',
      '--out-dir', 'evidence/w05-run-interrupted'
    ]);
    await proc.waitForStdout(/W05 实时监控已开始/, 10000);
    const samplesPath = path.join(outDir, 'samples.jsonl');
    await waitFor(() => lineCount(samplesPath) >= 2, 5000);
    proc.child.kill('SIGTERM');
    const exit = await Promise.race([proc.exitPromise, delay(7000).then(() => null)]);
    assert.ok(exit, 'SIGTERM 后应完成清理并退出');
    assert.equal(exit.code, 143);
    assert.equal(proc.stdout.includes(ROOT), false);
    assert.equal(proc.stderr.includes(ROOT), false);
    const report = readJson(path.join(outDir, 'report.json'));
    const snapshot = readJson(path.join(outDir, 'snapshot.json'));
    const raw = readJsonLines(path.join(outDir, 'samples.jsonl'));
    assert.equal(report.status, 'interrupted');
    assert.equal(report.reason, 'interrupted');
    assert.equal(report.signal, 'SIGTERM');
    assert.equal(report.complete, false);
    assert.equal(report.durationSatisfied, false);
    assert.equal(report.sampleCount, raw.length);
    assert.equal(report.sampleCount >= 2, true);
    assert.equal(typeof report.monotonicCoverageMs === 'number' && report.monotonicCoverageMs >= 0, true);
    assert.equal(report.cleanup.targetExited, true);
    assert.equal(report.cleanup.browserClosed, true);
    assert.equal(report.cleanup.rawFilesClosed, true);
    assert.equal(report.cleanup.temporaryArtifactsRemoved, true);
    assert.equal(report.snapshotFile, 'snapshot.json');
    assert.equal(report.integrity.rawSamplesSha256, sha256(path.join(outDir, 'samples.jsonl')));
    assert.equal(report.integrity.snapshotSha256, sha256(path.join(outDir, 'snapshot.json')));
    const validated = core.validateDataset(snapshot);
    assert.equal(validated.ok, true, JSON.stringify(validated.errors));
    assert.equal(snapshot.meta.monitor.status, 'interrupted');
    assert.equal(snapshot.meta.monitor.complete, false);
    assert.equal(snapshot.tasks[0].status, 'failed');
    assert.equal(snapshot.tasks[0].failures.length, 1);
    assert.equal(snapshot.logs.find((log) => log.id === 'L-W05-SESSION').level, 'error');
    assert.equal(snapshot.resources.samples.length, Math.min(raw.length, 96));
    const reportText = fs.readFileSync(path.join(outDir, 'report.json'), 'utf8');
    const snapshotText = fs.readFileSync(path.join(outDir, 'snapshot.json'), 'utf8');
    for (const text of [reportText, snapshotText]) {
      assert.equal(text.includes(ROOT), false);
      assert.equal(text.includes('w05-run-interrupted'), false);
      assert.equal(text.includes('/Volumes/'), false);
    }
  } finally {
    if (proc && proc.child.exitCode === null && proc.child.signalCode === null) {
      try { proc.child.kill('SIGKILL'); } catch (error) { /* ignore */ }
    }
  }
});

test('W05 CLI 最大时长边界与收尾余量：3500 秒输入可启动并保留实际请求值，超出上限在启动前拒绝', async () => {
  const outDir = path.join(EVIDENCE, 'w05-run-max-boundary');
  let proc = null;
  try {
    proc = spawnMonitored([
      '--headless', '--duration', '3500', '--interval-ms', '250',
      '--out-dir', 'evidence/w05-run-max-boundary'
    ]);
    await proc.waitForStdout(/W05 实时监控已开始/, 10000);
    const samplesPath = path.join(outDir, 'samples.jsonl');
    await waitFor(() => lineCount(samplesPath) >= 1, 5000);
    proc.child.kill('SIGTERM');
    const exit = await Promise.race([proc.exitPromise, delay(7000).then(() => null)]);
    assert.ok(exit, '最大输入边界会话应响应 SIGTERM 清理退出');
    assert.equal(exit.code, 143);
    assert.equal(proc.stdout.includes(ROOT), false);
    assert.equal(proc.stderr.includes(ROOT), false);
    const report = readJson(path.join(outDir, 'report.json'));
    const snapshot = readJson(path.join(outDir, 'snapshot.json'));
    assert.equal(report.requestedDurationMs, 3500000);
    assert.equal(report.status, 'interrupted');
    assert.equal(report.complete, false);
    assert.equal(report.durationSatisfied, false);
    assert.equal(report.elapsedMs < 3600000, true);
    assert.equal(report.cleanup.targetExited, true);
    assert.equal(report.cleanup.browserClosed, true);
    assert.equal(report.cleanup.rawFilesClosed, true);
    const validated = core.validateDataset(snapshot);
    assert.equal(validated.ok, true, JSON.stringify(validated.errors));
    assert.equal(snapshot.meta.monitor.status, 'interrupted');
    assert.equal(snapshot.meta.monitor.complete, false);
    assert.equal(snapshot.meta.monitor.durationMs < 3600000, true);
    assert.equal(snapshot.meta.monitor.snapshotSampleCount, snapshot.resources.samples.length);
    // 超出上限/未达 1800 均已在参数阶段拒绝（见测试 1）；这里再次确认 3500 秒帮助口径。
    const help = runCliSync(MONITOR_RUN, ['--help']);
    assert.match(help.stdout, /1–3500/);
    assert.match(help.stdout, /3600 秒，预留收尾余量/);
  } finally {
    if (proc && proc.child.exitCode === null && proc.child.signalCode === null) {
      try { proc.child.kill('SIGKILL'); } catch (error) { /* ignore */ }
    }
    fs.rmSync(outDir, { recursive: true, force: true });
  }
});
