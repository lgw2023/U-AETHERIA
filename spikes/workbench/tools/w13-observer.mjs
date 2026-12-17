#!/usr/bin/env node
/*
 * W13 持续观测专项程序（无人值守、可重复、真实时钟，不模拟/不加速）：
 * - 仅启动本次本机回环 W12 服务并循环提交预定义白名单 run-line A/R/H/iOS（禁止任意任务/命令/PID/路径）；
 * - 观察真实 W12 任务链路、W13 进程树采样覆盖、平台来源、缺测/降级、并发窗口、服务与采样助手资源开销；
 * - 输出有界 JSONL 心跳与脱敏 JSON/Markdown 报告到仓库外新目录；不写仓库临时文件、不启动守护进程/外网；
 * - 支持 --duration-seconds 1..7200（默认 1800），真实 hrtime/墙钟足时结束；退出清理服务/任务/采样器助手。
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { createW12Server, W12_WORKBENCH_ROOT, W12_REPO_ROOT } from './w12-server.mjs';
import { W13_DEFAULT_SAMPLE_INTERVAL_MS, W13_LIMITATIONS, evaluateW13ObservationCoverage, evaluateW13ObservationCleanup } from './w13-core.mjs';

const WHITELIST_LINES = Object.freeze(['A', 'R', 'H', 'iOS']);
const USAGE = `W13 持续观测专项（真实时钟，无人值守；仅本机回环与预定义白名单 run-line A/R/H/iOS）
用法：
  node spikes/workbench/tools/w13-observer.mjs --out-dir <仓库外新目录> [--duration-seconds 1800] [--cycle-interval-ms 1000] [--sample-interval-ms 100] [--help]

选项（全部显式，拒绝未知/重复/越界/任意任务或 PID）：
  --out-dir <绝对路径>         必填：必须位于工作树/仓库之外且不存在；新建 0700 目录保存 observations.jsonl、report.json、report.md 与末次 W13 快照
  --duration-seconds <n>       真实连续观测秒数，1..7200，默认 1800（正式 1800 由用户在干净最终提交上独立运行）
  --cycle-interval-ms <n>      白名单 run-line 提交间隔，500..5000 ms，默认 1000（受 W12 限流/队列约束）
  --sample-interval-ms <n>     W13 实时采样间隔，100..5000 ms，默认 ${W13_DEFAULT_SAMPLE_INTERVAL_MS}
  --help, -h                   显示本说明（不启动服务、不创建目录）

默认只提交预定义 run-line A/R/H/iOS（W07 既有白名单目标，真实子进程树采样）；不接受任意任务、命令行、PID、路径或扩权。`;

function fail(message, code = 1) {
  process.stderr.write('W13 持续观测失败：' + message + '\n');
  process.exitCode = code;
}

function parseArgs(argv) {
  const args = { durationSeconds: 1800, cycleIntervalMs: 1000, sampleIntervalMs: W13_DEFAULT_SAMPLE_INTERVAL_MS, outDir: null, help: false };
  const seen = new Set();
  const take = (i, name) => {
    if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) throw new Error('缺少 ' + name + ' 参数值');
    return argv[i + 1];
  };
  const parseIntStrict = (raw, name, min, max) => {
    if (!/^[0-9]{1,6}$/.test(raw)) throw new Error(name + ' 必须是整数');
    const n = Number(raw);
    if (!Number.isInteger(n) || n < min || n > max) throw new Error(name + ' 超出范围（' + min + '..' + max + '）');
    return n;
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') { args.help = true; continue; }
    if (!arg.startsWith('--')) throw new Error('不接受位置参数或任意命令（仅固定选项）');
    if (seen.has(arg)) throw new Error('重复参数 ' + arg);
    seen.add(arg);
    if (arg === '--out-dir') {
      const raw = take(i, arg); i += 1;
      if (typeof raw !== 'string' || raw.length < 1 || raw.length > 1024 || raw.includes('\0') || !path.isAbsolute(raw)) throw new Error('--out-dir 必须是绝对路径');
      if (raw.split('/').some((part) => part === '.' || part === '..')) throw new Error('--out-dir 不得包含相对跳转');
      args.outDir = raw;
    } else if (arg === '--duration-seconds') {
      args.durationSeconds = parseIntStrict(take(i, arg), 'duration-seconds', 1, 7200); i += 1;
    } else if (arg === '--cycle-interval-ms') {
      args.cycleIntervalMs = parseIntStrict(take(i, arg), 'cycle-interval-ms', 500, 5000); i += 1;
    } else if (arg === '--sample-interval-ms') {
      args.sampleIntervalMs = parseIntStrict(take(i, arg), 'sample-interval-ms', 100, 5000); i += 1;
    } else {
      throw new Error('不接受参数 ' + arg + '（仅允许 duration/out-dir/cycle/sample/help；不开放任意任务/PID/命令/路径）');
    }
  }
  return args;
}

function validateOutDir(raw) {
  if (!raw) throw new Error('必须显式提供 --out-dir（仓库外新目录）');
  const resolved = path.resolve(raw);
  if (resolved === W12_WORKBENCH_ROOT || resolved === W12_REPO_ROOT) throw new Error('输出目录不得位于工作台或仓库内');
  const wbRel = path.relative(W12_WORKBENCH_ROOT, resolved);
  const repoRel = path.relative(W12_REPO_ROOT, resolved);
  const inside = (rel) => rel === '' || (!rel.startsWith('..') && !path.isAbsolute(rel));
  if (inside(wbRel) || inside(repoRel)) throw new Error('输出目录不得位于工作树/仓库内');
  const parent = path.dirname(resolved);
  let pst;
  try { pst = fs.lstatSync(parent); } catch (error) { throw new Error('输出目录父目录不存在或不可访问'); }
  if (pst.isSymbolicLink() || !pst.isDirectory()) throw new Error('输出目录父目录必须是真实目录（拒绝符号链接）');
  const parentReal = fs.realpathSync(parent);
  const wbReal = fs.realpathSync(W12_WORKBENCH_ROOT);
  const repoReal = fs.realpathSync(W12_REPO_ROOT);
  const targetReal = path.join(parentReal, path.basename(resolved));
  if (inside(path.relative(wbReal, targetReal)) || inside(path.relative(repoReal, targetReal))) throw new Error('输出目录真实路径不得位于工作树/仓库内');
  let exists = false;
  try { fs.lstatSync(targetReal); exists = true; } catch (error) { exists = false; }
  if (exists) throw new Error('输出目录已存在（不覆盖旧证据）');
  if (!/^[A-Za-z0-9._-]{1,80}$/.test(path.basename(resolved)) || path.basename(resolved) === '.' || path.basename(resolved) === '..') throw new Error('输出目录名无效');
  return targetReal;
}

function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function round3(v) { return Math.round(v * 1000) / 1000; }
function sha256Text(text) { return crypto.createHash('sha256').update(text, 'utf8').digest('hex'); }

function buildReportMarkdown(report) {
  const lines = [];
  lines.push('# W13 持续观测脱敏报告');
  lines.push('');
  lines.push('- 计划/实际：计划 ' + report.plannedDurationSeconds + ' 秒；真实单调时长 ' + report.clock.monotonicElapsedMs + ' ms，墙钟 ' + report.clock.wallElapsedMs + ' ms；起止 ' + report.clock.startedAt + ' → ' + report.clock.endedAt);
  lines.push('- 真实时钟：' + report.clock.clockSource + '（不使用模拟时钟/不加速；durationSatisfied=' + report.durationSatisfied + '；wallClockRegression=' + report.clock.clockRegression + '）');
  lines.push('- 负载（仅预定义白名单）：' + report.load.whitelistLines.join('/') + ' · 动作仅 `' + report.load.action + '` · 提交间隔 ' + report.load.cycleIntervalMs + ' ms；提交 ' + report.load.tasksSubmitted + '，完成 ' + report.load.tasksCompleted + '，失败/错误 ' + report.load.tasksFailed + '，跳过/限流 ' + report.load.submissionsSkipped + '，提交错误 ' + report.load.submitErrors + '；尾部继续负载任务 ' + report.load.tailTasksSubmitted + '（' + report.load.tailUsedMs + ' ms，有界预算 ' + report.load.tailBudgetMs + ' ms）；负载健康=' + report.load.loadHealthy);
  lines.push('- 负载说明：' + report.load.note);
  lines.push('- 采样链：W12 任务 → 自有子进程树（' + report.sampling.scope + '）→ ' + report.sampling.sources.join('、') + '；计划采样间隔 ' + report.sampling.plannedIntervalMs + ' ms；W13 记录任务 ' + report.sampling.w13TasksObserved + '，观测样本 ' + report.sampling.samplesObserved + '（有效 ' + report.sampling.validSamples + '，部分 ' + report.sampling.partialSamples + '，缺测 ' + report.sampling.missingSamples + '）');
  lines.push('- 采样覆盖（有效样本）：首/末有效样本相对观察起点 ' + report.sampling.firstEffectiveOffsetMs + ' → ' + report.sampling.lastEffectiveOffsetMs + ' ms（' + (report.sampling.firstEffectiveSampleAt || '—') + ' → ' + (report.sampling.lastEffectiveSampleAt || '—') + '）；有效样本 ' + report.sampling.effectiveSampleCount + '（含数值 CPU 样本 ' + report.sampling.numericCpuSampleCount + '）；跨度 ' + report.sampling.effectiveSampleSpanMs + ' ms（要求 ≥ 计划时长 ' + report.sampling.coveragePolicy.requiredSpanMs + ' ms，达标=' + report.sampling.effectiveSpanSatisfied + '）；最大跨任务有效间隔 ' + report.sampling.maxEffectiveSampleGapMs + ' ms（策略上限 ' + report.sampling.coveragePolicy.maxInterSampleGapMs + ' ms）；首/末容差 ' + report.sampling.coveragePolicy.startToleranceMs + '/' + report.sampling.coveragePolicy.endToleranceMs + ' ms；单调心跳 ' + report.sampling.heartbeatCount + ' 次、最大间隔 ' + report.sampling.monotonicHeartbeatMaxGapMs + ' ms（策略上限 ' + report.sampling.heartbeatPolicyMaxGapMs + ' ms）；覆盖满足=' + report.sampling.coverageSatisfied + '（原因：' + (report.sampling.coveragePolicy.reasons.length ? report.sampling.coveragePolicy.reasons.join(',') : '无') + '）；磁盘可用样本 ' + report.sampling.diskAvailableSamples + '，缺测字段均为 null 不补零');
  lines.push('- 并发/增长/告警观察：重叠任务对 ' + report.analysis.overlappingPairs + '（疑似资源压力 ' + report.analysis.suspectedPairs + '）；疑似持续增长任务 ' + report.analysis.growthSuspectedTasks + '（不能断言泄漏）；聚合告警 ' + report.analysis.alertsEmitted + '，原始超阈 ' + report.analysis.rawExceedances + '，抑制重复 ' + report.analysis.noiseSuppressed);
  lines.push('- 资源开销（监督/观测进程，不含白名单任务子进程）：server RSS 峰值 ' + report.overhead.serverRssPeakMB + ' MB / 均值 ' + report.overhead.serverRssMeanMB + ' MB；server CPU 均值 ' + report.overhead.serverCpuPctMean + '% 峰值 ' + report.overhead.serverCpuPctPeak + '%（容量占比；' + report.overhead.serverCpuPctMeanBasis + '）；采样助手 RSS 峰值 ' + report.overhead.helperRssPeakMB + ' MB；助手 CPU 均值 ' + report.overhead.helperCpuPctMean + '% 峰值 ' + report.overhead.helperCpuPctPeak + '%（' + report.overhead.helperCpuPctMeanBasis + '）；W13 采样助手重启 ' + report.overhead.helperRestarts);
  lines.push('- 清理：' + JSON.stringify(report.cleanup) + '；清理满足=' + report.cleanupOk);
  lines.push('- 证据文件：observations.jsonl（单调心跳 ' + report.overhead.observationCount + ' 条，SHA-256 ' + report.artifacts.observationsSha256 + '，' + report.artifacts.observationsBytes + ' bytes）、' + (report.artifacts.lastSnapshotJson || '无末次快照') + '、' + (report.artifacts.lastSnapshotMd || '无末次快照'));
  lines.push('- 结论：' + (report.complete ? '本次真实时钟持续观测满足计划时长/有效样本覆盖/心跳/负载健康/清理条件（仅观测，不授予合并/发布）。' : '本次观测未完成/不满足条件：' + report.failureReason));
  lines.push('');
  lines.push('## 限制与边界');
  for (const item of report.limitations) lines.push('- ' + item);
  lines.push('');
  return lines.join('\n');
}

async function main() {
  let args;
  try { args = parseArgs(process.argv.slice(2)); } catch (error) { fail(error.message, 1); return; }
  if (args.help) { process.stdout.write(USAGE + '\n'); return; }
  let outDir;
  try { outDir = validateOutDir(args.outDir); } catch (error) { fail(error.message, 1); return; }
  try {
    fs.mkdirSync(outDir, { mode: 0o700 });
    const st = fs.lstatSync(outDir);
    if (st.isSymbolicLink() || !st.isDirectory()) throw new Error('输出目录创建结果不安全');
  } catch (error) { fail('无法创建仓库外输出目录（已脱敏）', 1); return; }

  const plannedDurationMs = args.durationSeconds * 1000;
  const startedWallMs = Date.now();
  const startMono = process.hrtime.bigint();
  const monoElapsedMs = () => Number((Number(process.hrtime.bigint() - startMono) / 1e6).toFixed(3));
  const logicalCpus = Math.max(1, Number((await import('node:os')).availableParallelism ? (await import('node:os')).availableParallelism() : 1) || 1);
  const observationsPath = path.join(outDir, 'observations.jsonl');
  let obsFd = null;
  let server = null;
  let session = null;
  let stopRequested = false;
  let stopSignal = null;
  const onSignal = (sig) => { stopRequested = true; stopSignal = sig; };
  process.once('SIGINT', () => onSignal('SIGINT'));
  process.once('SIGTERM', () => onSignal('SIGTERM'));

  const pendingTasks = new Map();
  let submitted = 0; let submissionsSkipped = 0; let submitErrors = 0;
  let completed = 0; let failed = 0;
  let cycleIndex = 0;
  let heartbeatSeq = 0;
  let firstObservationAt = null; let lastObservationAt = null;
  let firstSampleAt = null; let lastSampleAt = null;
  const effectiveSamplePoints = [];
  let effectiveNumericCpuSamples = 0;
  let w13TasksObserved = 0; let samplesObserved = 0; let validSamples = 0; let partialSamples = 0; let missingSamples = 0; let diskAvailableSamples = 0;
  let maxGapMs = 0; let growthSuspectedTasks = 0; let alertsEmitted = 0; let rawExceedances = 0; let rawMissingSamples = 0; let noiseSuppressed = 0;
  let overlappingPairs = 0; let suspectedPairs = 0; let maxActiveTasks = 0;
  let w13ZeroSampleTasks = 0; let w13PostRunResourceTasks = 0;
  const sources = new Set(); const providers = new Set(); const platforms = new Set();
  const peakCpu = { value: null }; const peakRss = { value: null }; const peakThreads = { value: null }; const peakProcess = { value: null };
  let lastCompletedTaskId = null;
  let lastObservedW13Summary = null;
  let lastProviderAlive = false; let lastHelperRssBytes = null; let lastHelperCpuMs = null;
  let helperRestarts = 0; let helperCpuPctPeak = null; let helperCpuTotalMs = 0; let helperCpuWindowMs = 0;
  let prevHelperCpuMs = null; let prevHelperMono = null; let prevHelperRestarts = 0;
  let serverRssPeakMB = 0; let serverRssSumMB = 0; let serverRssCount = 0;
  let serverCpuPctPeak = null; let serverCpuTotalMs = 0; let serverCpuWindowMs = 0; let serverCpuIntervalCount = 0;
  let prevServerCpu = process.cpuUsage(); let prevServerMono = startMono;
  let cycleDelays = []; let observationCount = 0;
  let heartbeatCount = 0; let heartbeatPrevMonoMs = null; const heartbeatGapsMs = [];
  let wallRegressionDetected = false;
  let tailBudgetMs = 0; let tailUsedMs = 0; let tailTasksSubmitted = 0;
  let failureReason = null;
  let helperRssPeakBytes = null;
  const lastSnapshotNames = { json: null, md: null };
  let cleanup = { serverClosed: false, activeSamplers: null, providerAlive: null, runningTasks: null, queuedTasks: null, taskTempRootsBefore: null, taskTempRootsAfter: null, taskTempRootsResidual: null, shutdownReason: null, shutdownError: null };
  let dirEntriesBefore = [];
  try { dirEntriesBefore = fs.readdirSync(path.join(W12_WORKBENCH_ROOT, 'evidence')).filter((n) => n.startsWith('.w12-tmp-')); } catch (error) { dirEntriesBefore = []; }
  cleanup.taskTempRootsBefore = dirEntriesBefore.length;

  let obsText = '';
  try {
    obsFd = fs.openSync(observationsPath, 'wx', 0o600);
    server = await createW12Server({
      port: 0, persistRoot: null, maxConcurrency: 2,
      maxDurationMs: plannedDurationMs + 120000,
      limits: { maxConcurrency: 2, maxPending: 10, maxQueued: 8, historyLimit: 40 },
      w13SampleIntervalMs: args.sampleIntervalMs
    });
    const info = await server.start();
    const pageRes = await fetch(info.url);
    if (pageRes.status !== 200) throw new Error('无法初始化本机回环会话');
    const html = await pageRes.text();
    const cookie = (pageRes.headers.get('set-cookie') || '').split(';')[0];
    const csrf = (html.match(/name="w12-csrf" content="([^"]+)"/) || [])[1];
    if (!cookie || !csrf) throw new Error('无法初始化本机会话令牌');
    session = {
      origin: info.origin,
      cookieHeaders: { Cookie: cookie },
      postHeaders: { Cookie: cookie, 'Content-Type': 'application/json', Origin: info.origin, 'X-W12-CSRF': csrf }
    };

    async function fetchJson(pathname, post, body) {
      const res = await fetch(session.origin + pathname, post ? {
        method: 'POST', headers: session.postHeaders, body: JSON.stringify(body)
      } : { headers: session.cookieHeaders });
      let data = null;
      try { data = await res.json(); } catch (error) { data = null; }
      return { status: res.status, data };
    }

    async function observeAndFetchCompleted() {
      const mono = monoElapsedMs();
      const wall = Date.now();
      if (Math.abs(wall - (startedWallMs + mono)) > 5000) wallRegressionDetected = true;
      if (heartbeatPrevMonoMs !== null) {
        const gap = Math.max(0, mono - heartbeatPrevMonoMs);
        heartbeatGapsMs.push(round3(gap));
        if (heartbeatGapsMs.length > 4096) heartbeatGapsMs.shift();
      }
      heartbeatPrevMonoMs = mono;
      heartbeatCount += 1;
      const cpu = process.cpuUsage(prevServerCpu);
      const deltaMonoMs = Math.max(1, Number((Number(process.hrtime.bigint() - prevServerMono) / 1e6).toFixed(3)));
      prevServerCpu = process.cpuUsage();
      prevServerMono = process.hrtime.bigint();
      const cpuDeltaMs = (cpu.user + cpu.system) / 1000;
      serverCpuTotalMs += cpuDeltaMs;
      serverCpuWindowMs += deltaMonoMs;
      serverCpuIntervalCount += 1;
      const serverCpuPct = Math.min(100, Math.max(0, cpuDeltaMs / deltaMonoMs / logicalCpus * 100));
      // 峰值只统计 ≥250ms 间隔，避免首尾极短心跳造成瞬时峰值偏差；均值按累计 CPU 时间/单调窗口加权。
      if (deltaMonoMs >= 250 && (serverCpuPctPeak === null || serverCpuPct > serverCpuPctPeak)) serverCpuPctPeak = serverCpuPct;
      const serverRssMB = process.memoryUsage().rss / 1000000;
      serverRssCount += 1; serverRssSumMB += serverRssMB; if (serverRssMB > serverRssPeakMB) serverRssPeakMB = serverRssMB;
      const stateRes = await fetchJson('/api/state', false);
      const w13Res = await fetchJson('/api/w13/state', false);
      let activeTasks = 0;
      if (stateRes.status === 200 && stateRes.data && Array.isArray(stateRes.data.tasks)) {
        for (const t of stateRes.data.tasks) {
          if (t.state === 'running' || t.state === 'queued') activeTasks += 1;
          if (pendingTasks.has(t.id) && ['completed', 'error', 'canceled', 'timed-out'].includes(t.state)) {
            const entry = pendingTasks.get(t.id);
            pendingTasks.delete(t.id);
            if (t.state === 'completed') completed += 1; else failed += 1;
            lastCompletedTaskId = t.id;
            const detailRes = await fetchJson('/api/w13/tasks/' + t.id, false);
            if (detailRes.status === 200 && detailRes.data && detailRes.data.task) {
              const rec = detailRes.data.task;
              w13TasksObserved += 1;
              samplesObserved += rec.sampleCountObserved;
              validSamples += rec.validSampleCount;
              partialSamples += rec.partialSampleCount;
              missingSamples += rec.missingSampleCount;
              diskAvailableSamples += rec.aggregates.diskAvailableSampleCount;
              if (rec.sampleCountStored === 0) w13ZeroSampleTasks += 1;
              if (rec.postRunResource && rec.postRunResource.cpuAvailable) w13PostRunResourceTasks += 1;
              if (rec.growth && rec.growth.suspected) growthSuspectedTasks += 1;
              alertsEmitted += rec.alerts.length;
              rawExceedances += rec.alertStats.rawExceedances;
              rawMissingSamples += rec.alertStats.rawMissingSamples;
              noiseSuppressed += rec.alertStats.suppressed;
              sources.add(rec.source.provider); providers.add(rec.source.provider); platforms.add(rec.source.platform);
              if (rec.aggregates.maxGapMs > maxGapMs) maxGapMs = rec.aggregates.maxGapMs;
              for (const s of rec.samples) {
                if (firstSampleAt === null || s.at < firstSampleAt) firstSampleAt = s.at;
                if (lastSampleAt === null || s.at > lastSampleAt) lastSampleAt = s.at;
                const atMs = Date.parse(s.at);
                if (!Number.isFinite(atMs)) { wallRegressionDetected = true; continue; }
                const offsetMs = round3(atMs - startedWallMs);
                if (offsetMs < -5000 || offsetMs > monoElapsedMs() + 5000) wallRegressionDetected = true;
                const effective = s.quality !== 'missing' &&
                  Number.isInteger(s.processCount) && s.processCount >= 1 &&
                  typeof s.threadCount === 'number' && Number.isFinite(s.threadCount) &&
                  typeof s.cpuTimeMs === 'number' && Number.isFinite(s.cpuTimeMs) && s.cpuTimeMs >= 0 &&
                  typeof s.rssMB === 'number' && Number.isFinite(s.rssMB) && s.rssMB >= 0 &&
                  Number.isInteger(s.seq);
                if (effective) {
                  effectiveSamplePoints.push({ offsetMs, at: s.at, taskId: rec.taskId, seq: s.seq });
                  if (typeof s.cpuPct === 'number' && Number.isFinite(s.cpuPct)) effectiveNumericCpuSamples += 1;
                }
              }
              if (rec.peaks.cpuPct !== null && (peakCpu.value === null || rec.peaks.cpuPct > peakCpu.value)) peakCpu.value = rec.peaks.cpuPct;
              if (rec.peaks.rssMB !== null && (peakRss.value === null || rec.peaks.rssMB > peakRss.value)) peakRss.value = rec.peaks.rssMB;
              if (rec.peaks.threads !== null && (peakThreads.value === null || rec.peaks.threads > peakThreads.value)) peakThreads.value = rec.peaks.threads;
              if (rec.peaks.processCount !== null && (peakProcess.value === null || rec.peaks.processCount > peakProcess.value)) peakProcess.value = rec.peaks.processCount;
            }
          }
        }
      }
      if (activeTasks > maxActiveTasks) maxActiveTasks = activeTasks;
      if (w13Res.status === 200 && w13Res.data) {
        const st = w13Res.data;
        lastObservedW13Summary = st;
        if (st.runtime) {
          lastProviderAlive = st.runtime.providerAlive === true;
          helperRestarts = st.runtime.helperRestarts || 0;
          if (st.runtime.helperOverhead) {
            lastHelperRssBytes = st.runtime.helperOverhead.rssBytes;
            if (typeof lastHelperRssBytes === 'number' && (helperRssPeakBytes === null || lastHelperRssBytes > helperRssPeakBytes)) helperRssPeakBytes = lastHelperRssBytes;
            lastHelperCpuMs = st.runtime.helperOverhead.cpuTimeMs;
            if (typeof lastHelperCpuMs === 'number') {
              if (prevHelperCpuMs !== null && prevHelperMono !== null && helperRestarts === prevHelperRestarts) {
                const dh = lastHelperCpuMs - prevHelperCpuMs;
                const dt = mono - prevHelperMono;
                if (dh >= 0 && dt > 0) {
                  helperCpuTotalMs += dh;
                  helperCpuWindowMs += dt;
                  const hp = Math.min(100, Math.max(0, dh / dt / logicalCpus * 100));
                  if (dt >= 250 && (helperCpuPctPeak === null || hp > helperCpuPctPeak)) helperCpuPctPeak = hp;
                }
              }
              prevHelperCpuMs = lastHelperCpuMs; prevHelperMono = mono; prevHelperRestarts = helperRestarts;
            }
          }
        }
        if (st.summary) {
          if (st.summary.overlappingPairs > overlappingPairs) overlappingPairs = st.summary.overlappingPairs;
          if (st.summary.suspectedPairs > suspectedPairs) suspectedPairs = st.summary.suspectedPairs;
        }
      }
      const at = new Date(wall).toISOString();
      if (firstObservationAt === null) firstObservationAt = at;
      lastObservationAt = at;
      observationCount += 1;
      const line = JSON.stringify({
        seq: ++heartbeatSeq, at, monoElapsedMs: mono, wallElapsedMs: wall - startedWallMs,
        heartbeatCount, heartbeatGapMs: heartbeatGapsMs.length ? heartbeatGapsMs[heartbeatGapsMs.length - 1] : null,
        effectiveSampleCount: effectiveSamplePoints.length,
        effectiveNumericCpuSamples,
        submitted, completed, failed, activeTasks, pendingTasks: pendingTasks.size,
        w13ActiveSamplers: lastObservedW13Summary && lastObservedW13Summary.runtime ? lastObservedW13Summary.runtime.activeSamplers : 0,
        providerAlive: lastProviderAlive,
        serverRssMB: round3(serverRssMB), serverCpuPct: round3(serverCpuPct),
        helperRssMB: lastHelperRssBytes === null ? null : round3(lastHelperRssBytes / 1000000),
        helperCpuTimeMs: lastHelperCpuMs === null ? null : round3(lastHelperCpuMs),
        w13Summary: lastObservedW13Summary && lastObservedW13Summary.summary ? {
          observedSamples: lastObservedW13Summary.summary.observedSamples,
          missingSamples: lastObservedW13Summary.summary.missingSamples,
          alertsEmitted: lastObservedW13Summary.summary.alertsEmitted,
          overlappingPairs: lastObservedW13Summary.summary.overlappingPairs
        } : null
      });
      obsText += line + '\n';
      fs.writeSync(obsFd, line + '\n');
    }

    async function submitNext() {
      const line = WHITELIST_LINES[cycleIndex % WHITELIST_LINES.length];
      cycleIndex += 1;
      const t0 = monoElapsedMs();
      const res = await fetchJson('/api/actions', true, { action: 'run-line', line });
      if (res.status === 202 && res.data && res.data.task) {
        submitted += 1;
        pendingTasks.set(res.data.task.id, { line, submittedMonoMs: t0 });
        if (pendingTasks.size > 64) {
          const oldest = pendingTasks.keys().next().value;
          pendingTasks.delete(oldest);
        }
      } else if (res.status === 409) {
        submissionsSkipped += 1;
      } else {
        submitErrors += 1;
      }
      const cycleElapsed = monoElapsedMs() - t0;
      if (cycleDelays.length < 256) cycleDelays.push(cycleElapsed);
    }

    const observeEveryMs = Math.min(1000, Math.max(200, args.cycleIntervalMs));
    const startToleranceMs = Math.max(1500, Math.min(5000, args.sampleIntervalMs * 2));
    const endToleranceMs = Math.max(1500, Math.min(5000, args.cycleIntervalMs + args.sampleIntervalMs * 2));
    const maxInterSampleGapPolicyMs = Math.max(5000, args.cycleIntervalMs * 3);
    const maxHeartbeatGapPolicyMs = Math.max(3000, observeEveryMs * 3);
    tailBudgetMs = Math.max(3000, Math.min(15000, args.cycleIntervalMs + 3000));
    let nextSubmitAt = 0;
    let nextObserveAt = 0;
    await observeAndFetchCompleted();
    while (!stopRequested && monoElapsedMs() < plannedDurationMs) {
      const now = monoElapsedMs();
      if (now >= nextSubmitAt) {
        await submitNext();
        nextSubmitAt = now + args.cycleIntervalMs;
        if (nextSubmitAt < monoElapsedMs()) nextSubmitAt = monoElapsedMs() + args.cycleIntervalMs;
      }
      if (monoElapsedMs() >= nextObserveAt) {
        await observeAndFetchCompleted();
        nextObserveAt = monoElapsedMs() + observeEveryMs;
      }
      const target = Math.min(nextSubmitAt, nextObserveAt, plannedDurationMs);
      const waitMs = Math.max(5, Math.min(250, target - monoElapsedMs()));
      if (waitMs > 0) await delay(waitMs);
    }
    // 真实足时后等待活跃白名单任务结束（有界），完成最后一次观测与详情归集
    let drainDeadline = monoElapsedMs() + 10000;
    while (pendingTasks.size > 0 && monoElapsedMs() < drainDeadline) {
      await delay(100);
      await observeAndFetchCompleted();
    }
    await observeAndFetchCompleted();
    // 有界尾部继续负载：有效样本首末跨度（最后有效样本减首有效样本）尚未达到完整计划时长时，
    // 按周期继续提交白名单任务直至跨度达标或尾部预算耗尽；不补点/不插值；其余断档/心跳/清理判据不放宽。
    const effectiveSpanMs = () => {
      if (!effectiveSamplePoints.length) return 0;
      let minOff = Infinity; let maxOff = -Infinity;
      for (const p of effectiveSamplePoints) {
        if (p.offsetMs < minOff) minOff = p.offsetMs;
        if (p.offsetMs > maxOff) maxOff = p.offsetMs;
      }
      return maxOff - minOff;
    };
    const tailDeadline = plannedDurationMs + tailBudgetMs;
    while (!stopRequested && monoElapsedMs() < tailDeadline) {
      if (effectiveSpanMs() >= plannedDurationMs) break;
      await submitNext();
      tailTasksSubmitted += 1;
      const stepDeadline = Math.min(tailDeadline, monoElapsedMs() + 10000);
      while (pendingTasks.size > 0 && monoElapsedMs() < stepDeadline) {
        await delay(100);
        await observeAndFetchCompleted();
      }
      await observeAndFetchCompleted();
      if (effectiveSpanMs() >= plannedDurationMs) break;
      if (monoElapsedMs() >= tailDeadline) break;
      const waitUntil = monoElapsedMs() + Math.min(args.cycleIntervalMs, Math.max(5, tailDeadline - monoElapsedMs()));
      while (!stopRequested && monoElapsedMs() < waitUntil) {
        await delay(Math.max(5, Math.min(250, waitUntil - monoElapsedMs())));
        if (monoElapsedMs() >= nextObserveAt) {
          await observeAndFetchCompleted();
          nextObserveAt = monoElapsedMs() + observeEveryMs;
        }
      }
    }
    if (monoElapsedMs() > plannedDurationMs) tailUsedMs = round3(monoElapsedMs() - plannedDurationMs);
    await observeAndFetchCompleted();
    if (lastCompletedTaskId) {
      for (const fmt of ['json', 'md']) {
        try {
          const res = await fetch(session.origin + '/api/w13/tasks/' + lastCompletedTaskId + '/export.' + fmt, { headers: session.cookieHeaders });
          if (res.status === 200) {
            const text = await res.text();
            const name = 'w13-last-snapshot.' + fmt;
            fs.writeFileSync(path.join(outDir, name), text, { flag: 'wx', mode: 0o600 });
            lastSnapshotNames[fmt] = name;
          }
        } catch (error) { /* 末次快照导出缺失不覆盖主报告 */ }
      }
    }
  } catch (error) {
    failureReason = stopSignal ? 'signal-' + stopSignal : 'observer-runtime-error';
  } finally {
    if (obsFd !== null) { try { fs.closeSync(obsFd); } catch (error) { /* 已关闭 */ } obsFd = null; }
    if (server) {
      let shutdownError = null;
      try {
        await server.shutdown(stopSignal ? 'signal-' + stopSignal : 'observer-complete');
      } catch (error) {
        shutdownError = 'shutdown-error';
      }
      const w13rt = server.w13 && typeof server.w13.getRuntimeStatus === 'function' ? server.w13.getRuntimeStatus() : null;
      let stats = null;
      try { stats = server.engine.getState().stats; } catch (error) { stats = null; }
      // 只有 shutdown 未抛错且服务确实 closed 才记 serverClosed=true；异常不得伪装成已关闭。
      const serverActuallyClosed = server.closed === true;
      cleanup.serverClosed = shutdownError === null && serverActuallyClosed;
      cleanup.shutdownError = shutdownError;
      cleanup.activeSamplers = w13rt ? w13rt.activeSamplers : null;
      cleanup.providerAlive = w13rt ? w13rt.providerAlive : null;
      cleanup.runningTasks = stats ? stats.running : null;
      cleanup.queuedTasks = stats ? stats.queued : null;
      cleanup.shutdownReason = stopSignal ? 'signal-' + stopSignal : 'observer-complete';
      server = null;
    }
    let dirEntriesAfter = [];
    let dirReadOk = true;
    try { dirEntriesAfter = fs.readdirSync(path.join(W12_WORKBENCH_ROOT, 'evidence')).filter((n) => n.startsWith('.w12-tmp-')); } catch (error) { dirReadOk = false; dirEntriesAfter = []; }
    cleanup.taskTempRootsAfter = dirReadOk ? dirEntriesAfter.length : null;
    cleanup.taskTempRootsResidual = dirReadOk ? Math.max(0, dirEntriesAfter.length - dirEntriesBefore.length) : null;
  }
  const endedWallMs = Date.now();
  const monoElapsed = monoElapsedMs();
  const wallElapsed = endedWallMs - startedWallMs;
  const durationSatisfied = !stopSignal && monoElapsed >= plannedDurationMs && wallElapsed >= plannedDurationMs && !wallRegressionDetected;
  let sampleSpanMs = 0;
  if (firstSampleAt && lastSampleAt) sampleSpanMs = Math.max(0, Date.parse(lastSampleAt) - Date.parse(firstSampleAt));
  const observeEveryMs = Math.min(1000, Math.max(200, args.cycleIntervalMs));
  const startToleranceMs = Math.max(1500, Math.min(5000, args.sampleIntervalMs * 2));
  const endToleranceMs = Math.max(1500, Math.min(5000, args.cycleIntervalMs + args.sampleIntervalMs * 2));
  const maxInterSampleGapPolicyMs = Math.max(5000, args.cycleIntervalMs * 3);
  const maxHeartbeatGapPolicyMs = Math.max(3000, observeEveryMs * 3);
  const sortedEffectivePoints = effectiveSamplePoints.slice().sort((a, b) => a.offsetMs - b.offsetMs);
  const effectiveCoverage = evaluateW13ObservationCoverage({
    plannedDurationMs,
    effectiveOffsetsMs: sortedEffectivePoints.map((p) => p.offsetMs),
    numericCpuSampleCount: effectiveNumericCpuSamples,
    heartbeatGapsMs,
    heartbeatCount,
    startToleranceMs,
    endToleranceMs,
    maxInterSampleGapMs: maxInterSampleGapPolicyMs,
    maxHeartbeatGapMs: maxHeartbeatGapPolicyMs,
    minEffectiveSamples: 2,
    minNumericCpuSamples: 1,
    wallRegressionDetected
  });
  const coverageSatisfied = effectiveCoverage.coverageSatisfied;
  const cleanupEvaluation = evaluateW13ObservationCleanup(cleanup);
  const cleanupOk = cleanupEvaluation.clean;
  const loadHealthy = failed === 0 && submitErrors === 0;
  const complete = durationSatisfied && coverageSatisfied && cleanupOk && loadHealthy && !failureReason;
  if (!failureReason) {
    if (!durationSatisfied) failureReason = stopSignal ? 'signal-' + stopSignal : (wallRegressionDetected ? 'wall-clock-regression' : 'duration-not-satisfied');
    else if (!loadHealthy) failureReason = failed > 0 ? 'load-task-failures' : 'load-submit-errors';
    else if (!coverageSatisfied) failureReason = 'sampling-coverage-insufficient';
    else if (!cleanupOk) failureReason = cleanup.shutdownError ? 'cleanup-shutdown-error' : 'cleanup-incomplete';
  }
  const coverageToleranceMs = endToleranceMs;
  const firstEffectivePoint = sortedEffectivePoints.length ? sortedEffectivePoints[0] : null;
  const lastEffectivePoint = sortedEffectivePoints.length ? sortedEffectivePoints[sortedEffectivePoints.length - 1] : null;
  let observationsText = '';
  try { observationsText = fs.readFileSync(observationsPath, 'utf8'); } catch (error) { observationsText = obsText; }
  const artifacts = {
    observations: 'observations.jsonl',
    observationsBytes: Buffer.byteLength(observationsText, 'utf8'),
    observationsSha256: sha256Text(observationsText),
    lastSnapshotJson: lastSnapshotNames.json,
    lastSnapshotMd: lastSnapshotNames.md
  };
  // 尝试在关闭服务前已无法导出末次快照（服务已在 finally 关闭）；若记录未取，通过已保存状态仅在运行中导出
  const avg = (sum, count) => count > 0 ? round3(sum / count) : null;
  const report = {
    format: 'u-aetheria-w13-long-observation',
    formatVersion: '1.0',
    kind: 'w13-sustained-observation',
    syntheticDemo: false,
    generatedAt: new Date(endedWallMs).toISOString(),
    source: 'w13-observer',
    plannedDurationSeconds: args.durationSeconds,
    durationSatisfied,
    coverageSatisfied,
    cleanupOk,
    complete,
    failureReason: complete ? null : failureReason,
    clock: {
      clockSource: 'process.hrtime.bigint() + Date.now()（真实单调/墙钟，不模拟不加速）',
      startedAt: new Date(startedWallMs).toISOString(),
      endedAt: new Date(endedWallMs).toISOString(),
      monotonicElapsedMs: monoElapsed,
      wallElapsedMs: wallElapsed,
      clockRegression: wallRegressionDetected
    },
    load: {
      action: 'run-line（预定义白名单，仅单线 W07）',
      whitelistLines: WHITELIST_LINES.slice(),
      cycleIntervalMs: args.cycleIntervalMs,
      cyclesAttempted: cycleIndex,
      tasksSubmitted: submitted,
      tasksCompleted: completed,
      tasksFailed: failed,
      submissionsSkipped: submissionsSkipped,
      submitErrors: submitErrors,
      maxActiveTasksObserved: maxActiveTasks,
      submissionsBounded: true,
      tailBudgetMs,
      tailUsedMs,
      tailTasksSubmitted,
      loadHealthy,
      note: '负载为每秒/周期短 run-line 白名单任务（每个任务亚秒级），任务之间无负载属于设计节奏；覆盖判据基于有效样本首末偏移、最大跨任务有效间隔与单调心跳，用于区分周期空载与真实观测断档，绝不插值补点。'
    },
    sampling: {
      scope: 'task-owned-process-tree',
      plannedIntervalMs: args.sampleIntervalMs,
      sources: Array.from(sources),
      providers: Array.from(providers),
      platforms: Array.from(platforms),
      w13TasksObserved,
      w13ZeroSampleTasks,
      w13PostRunResourceTasks,
      samplesObserved,
      validSamples,
      partialSamples,
      missingSamples,
      diskAvailableSamples,
      growthSuspectedTasks,
      firstSampleAt,
      lastSampleAt,
      sampleSpanMs,
      coverageRequiredMs: plannedDurationMs,
      coverageToleranceMs,
      coverageRatio: plannedDurationMs > 0 ? round3(Math.min(1, sampleSpanMs / plannedDurationMs)) : null,
      effectiveSampleDefinition: 'quality!=missing 且 processCount/threadCount/cpuTimeMs/rssMB 为真实数值（首样本 CPU 基线 partial 也算有效资源样本）',
      effectiveSampleCount: effectiveCoverage.effectiveSampleCount,
      numericCpuSampleCount: effectiveCoverage.numericCpuSampleCount,
      firstEffectiveSampleAt: firstEffectivePoint ? firstEffectivePoint.at : null,
      lastEffectiveSampleAt: lastEffectivePoint ? lastEffectivePoint.at : null,
      firstEffectiveOffsetMs: effectiveCoverage.firstOffsetMs,
      lastEffectiveOffsetMs: effectiveCoverage.lastOffsetMs,
      effectiveSampleSpanMs: effectiveCoverage.spanMs,
      effectiveCoverageRatio: plannedDurationMs > 0 ? round3(Math.min(1, effectiveCoverage.spanMs / plannedDurationMs)) : null,
      maxEffectiveSampleGapMs: effectiveCoverage.maxInterSampleGapObservedMs,
      heartbeatCount: effectiveCoverage.heartbeatCount,
      monotonicHeartbeatMaxGapMs: effectiveCoverage.maxHeartbeatGapObservedMs,
      heartbeatPolicyMaxGapMs: effectiveCoverage.maxHeartbeatGapPolicyMs,
      heartbeatSatisfied: effectiveCoverage.heartbeatSatisfied,
      wallClockRegressionDetected: wallRegressionDetected,
      effectiveCoverageSatisfied: effectiveCoverage.effectiveCoverageSatisfied,
      effectiveSpanSatisfied: effectiveCoverage.spanSatisfied,
      coveragePolicy: {
        sampleOffsetsBasis: 'W13 样本墙上时间戳相对观察起点的偏移（wallRegressionDetected 时判失败）',
        startToleranceMs: effectiveCoverage.startToleranceMs,
        endToleranceMs: effectiveCoverage.endToleranceMs,
        requiredSpanMs: effectiveCoverage.requiredSpanMs,
        spanSatisfied: effectiveCoverage.spanSatisfied,
        maxInterSampleGapMs: effectiveCoverage.maxInterSampleGapPolicyMs,
        maxHeartbeatGapMs: effectiveCoverage.maxHeartbeatGapPolicyMs,
        minEffectiveSamples: effectiveCoverage.minEffectiveSamples,
        minNumericCpuSamples: effectiveCoverage.minNumericCpuSamples,
        reasons: effectiveCoverage.reasons,
        note: '有效样本覆盖必须满足最后有效样本减首有效样本 >= 完整计划时长（尾部按有界周期继续轮转直至达标）、首末有效样本仍满足起止容差、最大跨任务有效间隔不超过上限、存在数值 CPU 样本且单调心跳间隔正常；全缺测、跨度不足、仅首末覆盖但中段长断档或 shutdown 异常均不通过。'
      },
      coverageSatisfied,
      maxSampleGapMs: maxGapMs,
      peaks: { cpuPct: peakCpu.value, rssMB: peakRss.value, threads: peakThreads.value, processCount: peakProcess.value }
    },
    analysis: {
      overlappingPairs,
      suspectedPairs,
      alertsEmitted,
      rawExceedances,
      rawMissingSamples,
      growthSuspectedTasks,
      noiseSuppressed,
      note: '仅观察窗口重叠/峰值/疑似增长与聚合告警；疑似持续增长不能断言泄漏，不作性能回归或合并结论。'
    },
    overhead: {
      scope: 'W12/W13 监督与采样进程开销（不含白名单任务子进程）',
      serverRssPeakMB: round3(serverRssPeakMB),
      serverRssMeanMB: avg(serverRssSumMB, serverRssCount),
      serverCpuPctPeak: serverCpuPctPeak === null ? null : round3(serverCpuPctPeak),
      serverCpuPctMean: serverCpuWindowMs > 0 ? round3(Math.min(100, Math.max(0, serverCpuTotalMs / serverCpuWindowMs / logicalCpus * 100))) : null,
      serverCpuPctMeanBasis: '加权累计 CPU 时间 / 单调观测窗口 / 逻辑核容量（避免首尾短心跳算术平均偏差）；峰值仅统计 ≥250ms 间隔',
      serverCpuWindowMs: round3(serverCpuWindowMs),
      serverCpuIntervalCount,
      helperRssPeakMB: helperRssPeakBytes === null ? null : round3(helperRssPeakBytes / 1000000),
      helperCpuPctPeak: helperCpuPctPeak === null ? null : round3(helperCpuPctPeak),
      helperCpuPctMean: helperCpuWindowMs > 0 ? round3(Math.min(100, Math.max(0, helperCpuTotalMs / helperCpuWindowMs / logicalCpus * 100))) : null,
      helperCpuPctMeanBasis: '加权累计助手 CPU 时间 / 单调窗口（重启间隔不计入；峰值仅统计 ≥250ms 间隔）',
      helperCpuWindowMs: round3(helperCpuWindowMs),
      helperRestarts,
      heartbeatCount,
      observationCount,
      observationFirstAt: firstObservationAt,
      observationLastAt: lastObservationAt,
      observerLoopDelayMaxMs: cycleDelays.length ? round3(Math.max.apply(null, cycleDelays)) : null
    },
    cleanup,
    cleanupReasons: cleanupEvaluation.reasons,
    artifacts,
    evidenceDir: null,
    limitations: W13_LIMITATIONS.concat([
      '本专项只运行预定义 run-line A/R/H/iOS（真实 W07 白名单目标），用于真实持续观测采样链路与有界负载；不执行任意任务/命令，不在仓库内持久化任务结果，临时根由 W12 runner 精确清理。',
      '正式 1800 秒由用户在干净最终提交上独立运行；本程序支持 1..7200 秒真实时钟，短测仅验证链路/覆盖/清理逻辑，不替代 1800 秒正式证据。',
      'server/助手 cpuPctMean 为单调时间加权累计 CPU/窗口（不是短首尾心跳算术平均）；峰值仅统计 ≥250ms 间隔；server 开销仅含 W12/W13 监督/采样/报告进程，不含白名单目标子进程；采样助手为独立 libproc 助手（macOS）并在退出时终止。',
      '完成判据要求真实时长、有效样本首末跨度 >= 完整计划时长（尾部按有界周期继续轮转直至达标）/最大跨任务有效间隔/单调心跳、负载无真实失败/提交错误、退出清理（含 shutdown 未抛错且服务 closed）全部满足；有效样本覆盖不等于持续 100% 负载，周期任务之间空载为设计节奏，不插值补点；有界尾部仅用于完成完整跨度，预算耗尽仍不足则不通过。'
    ])
  };
  try {
    fs.writeFileSync(path.join(outDir, 'report.json'), JSON.stringify(report, null, 2) + '\n', { flag: 'wx', mode: 0o600 });
    fs.writeFileSync(path.join(outDir, 'report.md'), buildReportMarkdown(report) + '\n', { flag: 'wx', mode: 0o600 });
  } catch (error) { fail('无法写入观测报告（已脱敏）', 4); return; }
  if (obsFd !== null) { try { fs.closeSync(obsFd); } catch (error) { /* 忽略 */ } }
  if (stopSignal === 'SIGINT') { process.exitCode = 130; return; }
  if (stopSignal === 'SIGTERM') { process.exitCode = 143; return; }
  if (!complete) { process.stderr.write('W13 持续观测未满足完整条件：' + (failureReason || 'unknown') + '\n'); process.exitCode = 4; return; }
  process.stdout.write('W13 持续观测完成：真实单调时长 ' + monoElapsed + ' ms，白名单任务完成 ' + completed + '，W13 样本 ' + samplesObserved + '，覆盖满足=' + coverageSatisfied + '，清理完成=' + cleanupOk + '\n');
}

main().catch(() => {
  process.stderr.write('W13 持续观测失败：内部脱敏错误\n');
  process.exitCode = 1;
});
