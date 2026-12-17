import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { EventEmitter } from 'node:events';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  W13MonitorCenter, buildW13Snapshot, verifyW13Snapshot, renderW13ReportMarkdown,
  analyzeW13Growth, analyzeW13Concurrency, compareW13Records, W13_SNAPSHOT_FORMAT, W13_SAMPLE_KEYS,
  W13_TASK_KEYS, W13_LIMITATIONS, safeW13Text,
  evaluateW13ObservationCoverage, evaluateW13ObservationCleanup
} from '../tools/w13-core.mjs';
import { MacLibprocProvider, LinuxProcfsProvider } from '../tools/w13-provider.mjs';
import { assertSchemaValid, assertSchemaInvalid } from './w11-schema-validator.mjs';

const WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');

class FakeProvider {
  constructor(handler) {
    this.handler = handler;
    this.source = 'fake-proc';
    this.platform = 'test-platform';
    this.method = 'fake-proc-method';
    this.capabilities = { cpu: true, memory: true, threads: true, disk: true };
    this.started = false;
    this.stopped = false;
    this.startedAt = false;
    this.restarts = 0;
    this.degradedReason = null;
    this.lastError = null;
    this.lastHelper = { cpuTimeMs: 1.5, rssBytes: 12000000, threads: 1 };
  }
  async warmup() { this.started = true; return true; }
  async sample(roots) {
    this.started = true;
    if (!this.handler) return { ok: false, error: 'fake-no-handler' };
    return await this.handler(roots, this);
  }
  async stop() { this.stopped = true; }
  getRuntimeStatus() {
    return {
      source: this.source, platform: this.platform, method: this.method,
      capabilities: Object.assign({}, this.capabilities), alive: this.started && !this.stopped,
      started: this.started, restarts: this.restarts, degradedReason: this.degradedReason,
      lastError: this.lastError, lastHelper: this.lastHelper
    };
  }
}

function makeClock() {
  const clock = { wall: Date.parse('2026-12-17T00:00:00.000Z'), mono: 1000 };
  return {
    clock,
    nowMs: () => clock.wall,
    monoNowMs: () => clock.mono,
    advance(ms) { clock.wall += ms; clock.mono += ms; }
  };
}

function makeTask(idSuffix, line, action = 'run-line', startedAt = null) {
  const id = 'w12t-' + String(idSuffix).padStart(16, '0');
  return { id, action, line, label: (line || 'W') + ' 线小型验证', state: 'running', outcome: 'pending', startedAt };
}

function rootStub(pid) {
  const child = new EventEmitter();
  child.pid = pid;
  child.exitCode = null;
  child.signalCode = null;
  return child;
}

function proc(pid, parentPid, token, cpuMs, rssMB, threads, diskRead, diskWrite) {
  return {
    pid, parentPid, startToken: String(token), cpuTimeMs: cpuMs, rssBytes: Math.round(rssMB * 1000000),
    threads, diskReadBytes: diskRead === null || diskRead === undefined ? null : diskRead,
    diskWriteBytes: diskWrite === null || diskWrite === undefined ? null : diskWrite
  };
}

function makeHarness(options = {}) {
  const c = makeClock();
  const provider = options.provider || new FakeProvider(options.handler);
  const center = new W13MonitorCenter(Object.assign({
    provider, sampleIntervalMs: options.sampleIntervalMs || 5000, logicalCpus: 4,
    budgets: options.budgets, maxSamplesPerTask: options.maxSamplesPerTask, historyLimit: options.historyLimit,
    nowMs: c.nowMs, monoNowMs: c.monoNowMs
  }, options.center || {}));
  return { center, clock: c, provider };
}

function finishTask(task, resource = {}) {
  return Object.assign({}, task, {
    state: 'completed', outcome: 'passed', exitCode: 0,
    startedAt: task.startedAt || new Date().toISOString(),
    finishedAt: new Date().toISOString(),
    durationMs: 1000,
    resource: Object.assign({
      measurementTiming: 'post-run-summary', cpuAvailable: true, cpuAvgPct: 3.2, cpuTimeMs: 120, logicalCpus: 4,
      memoryAvailable: true, memoryPeakMB: 77.5, rssUnit: 'MB', basis: 'W12/W07 任务后 rusage 汇总', note: '任务后汇总非实时'
    }, resource)
  });
}

test('W13 快照/Markdown 报告/严格回读/隐私脱敏与缺测字段白名单', async () => {
  const h = makeHarness({
    handler: async (roots) => ({
      ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4,
      processes: [proc(4101, 4101, 9001, 180, 52, 6, 8000, 2000)], missingRoots: [], errors: [], helper: null
    })
  });
  const task = makeTask(1, 'H');
  task.label = 'H 线 <script> /Users/alice/private token=abc123 https://evil.example/x';
  h.center.beginTask(task);
  assert.equal(h.center.registerRootChild(task.id, rootStub(4101), 'w07-target'), true);
  h.clock.advance(500);
  let rec = await h.center.sampleTaskNow(task.id);
  assert.equal(rec.samples.length, 1);
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(task.id);
  assert.equal(rec.samples.length, 2);
  assert.equal(rec.samples[0].quality, 'partial');
  assert.equal(rec.samples[0].missingReason, 'cpu-baseline');
  assert.equal(rec.samples[0].cpuPct, null, '首个有效样本只建立累计基线，不得用极短注册间隔除累计 CPU');
  assert.equal(rec.samples[0].cpuTimeMs, 180);
  assert.equal(rec.samples[1].quality, 'ok');
  assert.equal(rec.samples[1].cpuPct, 0, 'CPU 增量 0ms/500ms 应为 0%，不是累计基线伪速率');
  assert.equal(rec.peaks.cpuPct, 0);
  assert.equal(rec.peaks.diskAvailable, true);
  assert.equal(rec.peaks.diskReadBytes, 8000);
  rec.finish = h.center.finishTask(finishTask(task));
  const snapshot = buildW13Snapshot(h.center, task.id, h.clock.clock.wall);
  assert.equal(snapshot.format, W13_SNAPSHOT_FORMAT);
  assert.equal(verifyW13Snapshot(snapshot).ok, true, verifyW13Snapshot(snapshot).error);
  assertSchemaValid('w13-monitor-snapshot-v1.schema.json', snapshot, 'W13 snapshot');
  const md = renderW13ReportMarkdown(snapshot);
  assert.match(md, /## 实时峰值与汇总/);
  assert.match(md, /## 与 W12 任务后 rusage 区分/);
  assert.match(md, /## 预算告警降噪/);
  assert.match(md, /## 疑似持续增长观察（不能断言泄漏）/);
  assert.match(md, /## 并发资源竞争观察/);
  assert.match(md, /## 采样时间序列/);
  assert.match(md, /缺测字段保持 null，绝不当 0/);
  assert.match(md, /不能断言内存泄漏/);
  // 隐私脱敏：任务标签哨兵不进入记录/快照/报告
  for (const text of [JSON.stringify(snapshot), md]) {
    for (const sentinel of ['alice', 'private', 'evil.example', 'token=abc123', '<script>']) {
      assert.equal(text.includes(sentinel), false, 'W13 输出泄露哨兵：' + sentinel);
    }
  }
  assert.equal(safeW13Text('/Volumes/SSD1/secret/path token=xyz').includes('/Volumes/SSD1'), false);
  assert.equal(safeW13Text('https://evil.example/y').includes('evil.example'), false);
  // 严格字段白名单/指纹/防缺测补零
  const tampered = JSON.parse(JSON.stringify(snapshot));
  tampered.task.peaks.cpuPct = 99.9;
  const bad1 = verifyW13Snapshot(tampered);
  assert.equal(bad1.ok, false);
  assert.match(bad1.error, /指纹/);
  const extra = JSON.parse(JSON.stringify(snapshot));
  extra.task.pid = 1234;
  assert.equal(verifyW13Snapshot(extra).ok, false);
  assertSchemaInvalid('w13-monitor-snapshot-v1.schema.json', extra, 'W13 snapshot extra pid field');
  const zeroFill = JSON.parse(JSON.stringify(snapshot));
  zeroFill.task.samples[0].quality = 'missing';
  assert.equal(verifyW13Snapshot(zeroFill).ok, false, '缺测样本不得携带数值/补零');
  assert.equal(renderW13ReportMarkdown(tampered), null);
  assert.equal(Object.keys(snapshot.task.samples[0]).every((k) => W13_SAMPLE_KEYS.includes(k)), true);
  assert.equal(Object.keys(snapshot.task).length, W13_TASK_KEYS.length);
  await h.center.shutdown();
});

test('W13 自有进程树归因、PID 复用/跨任务/外部进程拒绝与缺失不补零', async () => {
  const h = makeHarness();
  let token = '111';
  let processes = [
    proc(5001, 5001, token, 100, 30, 2, 1000, 100),
    proc(5002, 5001, '222', 50, 20, 3, 500, 0),
    proc(5999, 9999, '999', 999, 999, 99, 999999, 999999),
    proc(6001, 6001, '601', 20, 10, 1, 0, 0)
  ];
  h.provider.handler = async (roots) => {
    const filtered = roots.includes(6001) && roots.includes(5001) ? processes : processes.filter((p) => roots.includes(p.pid) || p.parentPid === 5001 || p.parentPid === 6001);
    return { ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4, processes: filtered, missingRoots: [], errors: [], helper: null };
  };
  const t1 = makeTask(101, 'H');
  const t2 = makeTask(102, 'R');
  h.center.beginTask(t1);
  h.center.beginTask(t2);
  assert.equal(h.center.registerRootChild(t1.id, rootStub(5001), 'w07-target'), true);
  assert.equal(h.center.registerRootChild(t2.id, rootStub(6001), 'w07-target'), true);
  // 跨任务越界：把任务 1 的根 PID 登记到任务 2 必须拒绝并计数
  assert.equal(h.center.registerRootChild(t2.id, rootStub(5001), 'w07-target'), false);
  h.clock.advance(500);
  let r1 = await h.center.sampleTaskNow(t1.id);
  assert.equal(r1.samples[0].processCount, 2, '仅包含自有根 5001 及自有后代 5002，不含外部 5999/任务 2 6001');
  assert.equal(r1.samples[0].threadCount, 5);
  assert.equal(r1.samples[0].rssMB, 50);
  assert.equal(r1.integrity.rejectedForeignProcesses >= 1, true);
  assert.equal(r1.integrity.rejectedCrossTask, 0, '被拒绝登记计入发起方任务 2');
  const r2 = await h.center.sampleTaskNow(t2.id);
  assert.equal(r2.samples[0].processCount, 1);
  assert.equal(r2.integrity.rejectedCrossTask >= 1, true);
  assert.equal(r2.samples[0].rssMB, 10);
  // PID 复用：根 PID 5001 的 startToken 变化后必须拒绝整棵旧树，不把新进程当自有进程
  h.clock.advance(500);
  token = '8888';
  processes = [proc(5001, 5001, token, 9000, 900, 50, 90000, 90000), proc(6001, 6001, '601', 40, 11, 1, 0, 0)];
  r1 = await h.center.sampleTaskNow(t1.id);
  const last1 = r1.samples[r1.samples.length - 1];
  assert.equal(last1.quality, 'missing');
  assert.equal(last1.processCount, null);
  assert.equal(last1.cpuPct, null);
  assert.equal(last1.rssMB, null);
  assert.equal(last1.threadCount, null);
  assert.equal(last1.missingReason, 'pid-reuse-rejected');
  assert.equal(r1.integrity.rejectedPidReuse >= 1, true);
  assert.equal(r1.peaks.rssMB, 50, '拒绝的复用进程不得污染峰值');
  assert.equal(r1.missingSampleCount, 1);
  assert.equal(r1.samples.length, 2);
  await h.center.shutdown();
});

test('W13 缺测/降级与平台磁盘缺失：null 不当 0、缺测聚合告警降噪、离线快照可校验', async () => {
  let mode = 'error';
  const h = makeHarness({
    handler: async () => {
      if (mode === 'error') return { ok: false, error: 'sampler-denied' };
      return {
        ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4,
        processes: [proc(7001, 7001, '77', 200, 44, 5, null, null)], missingRoots: [], errors: [], helper: null
      };
    }
  });
  const t = makeTask(201, 'A');
  h.center.beginTask(t);
  h.center.registerRootChild(t.id, rootStub(7001), 'w07-target');
  h.clock.advance(500);
  let rec = await h.center.sampleTaskNow(t.id);
  let s = rec.samples[0];
  assert.equal(s.quality, 'missing');
  assert.equal(s.missingReason, 'sampler-denied');
  assert.equal(s.processCount, null);
  assert.equal(s.threadCount, null);
  assert.equal(s.cpuPct, null);
  assert.equal(s.rssMB, null);
  assert.equal(s.diskAvailable, false);
  assert.equal(s.diskReadBytes, null);
  assert.equal(rec.peaks.cpuPct, null);
  assert.equal(rec.peaks.rssMB, null);
  assert.equal(rec.missingSampleCount, 1);
  assert.equal(rec.alerts.length, 1);
  assert.equal(rec.alerts[0].kind, 'sampling-degraded');
  assert.equal(rec.alerts[0].exceedSampleCount, 1);
  assert.equal(rec.alertStats.rawMissingSamples, 1);
  assert.equal(rec.alertStats.emittedAlerts, 1);
  assert.equal(rec.alertStats.suppressed, 0);
  mode = 'disk-null';
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[1];
  assert.equal(s.quality, 'partial');
  assert.equal(s.missingReason, 'disk-io-unavailable');
  assert.equal(s.diskAvailable, false);
  assert.equal(s.diskReadBytes, null);
  assert.equal(s.diskWriteBytes, null);
  assert.equal(s.cpuPct, null, '缺测后的首个有效样本仍是累计基线');
  assert.equal(typeof s.rssMB, 'number');
  assert.equal(rec.partialSampleCount, 1);
  assert.equal(rec.validSampleCount, 1);
  assert.equal(rec.missingSampleCount, 1);
  assert.equal(rec.peaks.diskAvailable, false);
  assert.equal(rec.peaks.diskReadBytes, null);
  assert.equal(rec.peaks.diskWriteBytes, null);
  assert.equal(rec.alerts.length, 1, '缺测告警聚合成 1 条，不随样本增加');
  assert.equal(rec.alerts[0].exceedSampleCount, 1);
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  assert.equal(rec.samples[2].quality, 'partial');
  assert.equal(rec.samples[2].missingReason, 'disk-io-unavailable');
  assert.equal(rec.samples[2].cpuPct, 0, '已有 CPU 基线的后续样本应给出真实间隔增量速率');
  assert.equal(rec.partialSampleCount, 2);
  assert.equal(rec.validSampleCount, 2);
  assert.equal(rec.missingSampleCount, 1);
  assert.equal(rec.samples[2].diskReadBytes, null);
  rec = h.center.finishTask(finishTask(t, { cpuAvailable: false, memoryAvailable: false }));
  const snap = buildW13Snapshot(h.center, t.id, h.clock.clock.wall);
  assert.equal(verifyW13Snapshot(snap).ok, true);
  assertSchemaValid('w13-monitor-snapshot-v1.schema.json', snap, 'W13 degraded snapshot');
  const md = renderW13ReportMarkdown(snap);
  assert.match(md, /缺测（null，不补零）|缺测\/平台不可用（null，不补零）/);
  assert.equal(md.includes('缺测 1'), true);
  assert.equal(snap.task.samples[0].rssMB, null);
  assert.equal(snap.task.samples[0].cpuPct, null);
  await h.center.shutdown();
});

test('W13 真实 macOS libproc 采样准确性与助手清理', { skip: process.platform !== 'darwin' }, async () => {
  const provider = new MacLibprocProvider({ timeoutMs: 3000 });
  const child = spawn(process.execPath, ['-e', 'const end=Date.now()+700; let x=0; const keep=[]; for(let i=0;i<20000;i++) keep.push("w13-"+i); while(Date.now()<end){ x=(x+1)%100000; }'], { stdio: 'ignore' });
  try {
    assert.equal(await provider.warmup(), true);
    const first = await provider.sample([child.pid]);
    assert.equal(first.ok, true, first.error);
    assert.equal(first.source, 'macos-libproc');
    assert.equal(first.platform, 'darwin');
    assert.equal(first.logicalCpus >= 1, true);
    assert.equal(first.sampleClock.source, 'mach_absolute_time');
    assert.equal(first.sampleClock.unit, 'ticks');
    assert.equal(first.sampleClock.verified, true, '真实 mach_absolute_time 与 monotonic/startToken 同域单位验证应通过');
    assert.equal(BigInt(first.sampleClock.endTicks) >= BigInt(first.sampleClock.startTicks), true);
    assert.equal(BigInt(first.processes[0].startToken) <= BigInt(first.sampleClock.endTicks), true, '进程 startToken 必须落在同域采样时钟内');
    const p1 = first.processes.find((p) => p.pid === child.pid);
    assert.ok(p1, '真实采样应包含自有子进程');
    assert.equal(p1.parentPid, process.pid, '根必须是调用方直接子进程（真实 ppid 复核）');
    assert.equal(p1.threads >= 1, true);
    assert.equal(p1.rssBytes > 5000000, true);
    assert.equal(typeof p1.cpuTimeMs, 'number');
    assert.equal(Object.keys(p1).sort().join(','), 'cpuTimeMs,diskReadBytes,diskWriteBytes,parentPid,pid,rssBytes,startToken,threads', 'helper 只输出必要字段，不泄露额外私有信息');
    assert.equal(p1.diskReadBytes === null || typeof p1.diskReadBytes === 'number', true);
    await new Promise((resolve) => setTimeout(resolve, 300));
    const second = await provider.sample([child.pid]);
    assert.equal(second.ok, true, second.error);
    const p2 = second.processes.find((p) => p.pid === child.pid);
    assert.ok(p2);
    assert.equal(p2.startToken, p1.startToken, '同一存活进程 startToken 稳定');
    assert.equal(p2.cpuTimeMs > p1.cpuTimeMs + 20, true, '真实 CPU 时间应随忙碌子进程增长');
    assert.equal(second.helper && second.helper.rssBytes > 1000000, true);
    const status = provider.getRuntimeStatus();
    assert.equal(status.alive, true);
    assert.equal(status.source, 'macos-libproc');
  } finally {
    await provider.stop();
    try { child.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
  }
  assert.equal(provider.getRuntimeStatus().alive, false, '关闭后采样助手必须终止');
  // 助手不可用时显式降级（缺测不是 0）；同时拒绝把调用方自己/非直接子进程当根
  const missing = new MacLibprocProvider({ pythonCandidates: ['/nonexistent/w13-python'], timeoutMs: 500 });
  const badSelf = await missing.sample([process.pid]);
  assert.equal(badSelf.ok, false);
  assert.equal(badSelf.error, 'invalid-roots');
  const probe = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 400)'], { stdio: 'ignore' });
  try {
    const bad = await missing.sample([probe.pid]);
    assert.equal(bad.ok, false);
    assert.match(bad.error, /python-runtime-unavailable|helper-unavailable/);
  } finally {
    try { probe.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
  }
  await missing.stop();
});

test('W13 分析：疑似持续增长不能断言泄漏、预算告警降噪、并发资源竞争与可比基线对比', async () => {
  const h = makeHarness({ budgets: { cpuPct: 5, rssMB: 40, threads: 2 } });
  let rssValues = [45, 60, 75, 90, 105, 120];
  const cpuValues = [10, 10, 10, 10, 10, 10];
  let rootPid = 8001;
  h.provider.handler = async (roots) => {
    const pid = roots[0];
    let idx = 0;
    if (pid === 8101) idx = 0;
    else if (pid === 8201) idx = 0;
    const rss = rssValues[Math.min(idx, rssValues.length - 1)];
    return {
      ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4,
      processes: [proc(pid, pid, String(pid), 100 + (rss * 4), rss, 3, 1000 * (idx + 1), 500 * (idx + 1))],
      missingRoots: [], errors: [], helper: null
    };
  };
  const samplesFor = {};
  async function runSequence(task, pid, rssList) {
    h.center.beginTask(task);
    h.center.registerRootChild(task.id, rootStub(pid), 'w07-target');
    const list = [];
    for (let i = 0; i < rssList.length; i += 1) {
      rssValues = rssList; // handler uses first element currently; use closure per pid below
      h.clock.advance(500);
      // 直接由 provider 返回对应索引值
      const value = rssList[i];
      h.provider.handler = async (roots) => ({
        ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4,
        processes: [proc(roots[0], roots[0], String(roots[0]), 100 + i * 150, value, 3, 1000 * (i + 1), 500 * (i + 1))],
        missingRoots: [], errors: [], helper: null
      });
      list.push(await h.center.sampleTaskNow(task.id));
    }
    return h.center.finishTask(finishTask(task));
  }
  const t1 = makeTask(301, 'H');
  const rec1 = await runSequence(t1, 8001, [45, 60, 75, 90, 105, 120]);
  assert.equal(rec1.samples.length, 6);
  assert.equal(rec1.growth.suspected, true);
  assert.match(rec1.growth.note, /不能断言内存泄漏/);
  assert.equal(rec1.growth.deltaMB >= 75, true);
  assert.equal(rec1.peaks.rssMB, 120);
  const kinds = rec1.alerts.map((a) => a.kind).sort();
  assert.deepEqual(kinds, ['cpu-budget', 'memory-budget', 'thread-budget']);
  const cpuAlert = rec1.alerts.find((a) => a.kind === 'cpu-budget');
  assert.equal(cpuAlert.exceedSampleCount, 5, '首个 CPU 基线样本 cpuPct=null 不触发 CPU 预算告警');
  assert.equal(rec1.alerts.find((a) => a.kind === 'memory-budget').exceedSampleCount, 6);
  assert.equal(rec1.alerts.find((a) => a.kind === 'thread-budget').exceedSampleCount, 6);
  assert.equal(rec1.alerts.every((a) => a.deduped === true), true);
  assert.equal(rec1.alertStats.rawExceedances, 17);
  assert.equal(rec1.alertStats.emittedAlerts, 3);
  assert.equal(rec1.alertStats.suppressed, 14, '17 次原始超阈聚合为 3 条告警，抑制 14 条重复');
  // 平坦序列与样本不足不判定持续增长
  const flat = analyzeW13Growth([
    { quality: 'ok', monoMs: 0, rssMB: 40 }, { quality: 'ok', monoMs: 500, rssMB: 40 },
    { quality: 'ok', monoMs: 1000, rssMB: 41 }, { quality: 'ok', monoMs: 1500, rssMB: 40 }
  ]);
  assert.equal(flat.suspected, false);
  assert.match(flat.basis, /不判定/);
  const insufficient = analyzeW13Growth([{ quality: 'ok', monoMs: 0, rssMB: 10 }, { quality: 'ok', monoMs: 1000, rssMB: 20 }]);
  assert.equal(insufficient.suspected, false);
  // 并发重叠分析：t2 与 t1 执行窗口重叠（同中心记录）
  const tOverlap = makeTask(302, 'R');
  h.center.beginTask(tOverlap);
  h.center.registerRootChild(tOverlap.id, rootStub(8101), 'w07-target');
  h.clock.advance(500);
  await h.center.sampleTaskNow(tOverlap.id);
  const overlapRec = h.center.finishTask(finishTask(tOverlap));
  const records = h.center.records();
  // 直接构造明确重叠记录验证并发分析函数，避免依赖先后时间
  const baseRec = JSON.parse(JSON.stringify(rec1));
  const peer = JSON.parse(JSON.stringify(rec1));
  peer.taskId = 'w12t-0000000000000abc';
  peer.action = 'run-line'; peer.line = 'R'; peer.project = 'R';
  peer.startedAt = new Date(Date.parse(rec1.startedAt) + 300).toISOString();
  peer.finishedAt = new Date(Date.parse(rec1.finishedAt) - 100).toISOString();
  const concurrency = analyzeW13Concurrency([rec1, peer], { nowMs: h.clock.clock.wall, budgets: { cpuPct: 5, rssMB: 40, threads: 2 } });
  assert.equal(concurrency.overlappingPairs, 1);
  assert.equal(concurrency.suspectedPairs, 1);
  assert.equal(concurrency.pairs[0].suspected, true);
  assert.match(concurrency.pairs[0].note, /不能仅凭重叠断言|不能断言/);
  assert.equal(concurrency.pairs[0].combinedPeakIsUpperBound, true);
  const disjointPeer = JSON.parse(JSON.stringify(peer));
  disjointPeer.startedAt = new Date(Date.parse(rec1.finishedAt) + 1000).toISOString();
  disjointPeer.finishedAt = new Date(Date.parse(rec1.finishedAt) + 5000).toISOString();
  assert.equal(analyzeW13Concurrency([rec1, disjointPeer], { nowMs: h.clock.clock.wall }).overlappingPairs, 0);
  // 可比基线：同动作/线别/来源/口径/间隔/逻辑核、双方有效样本≥2、缺测≤25%
  const t2 = makeTask(303, 'H');
  const rec2 = await runSequence(t2, 8201, [50, 55, 60, 65, 70, 75]);
  const cmp = h.center.compareTaskIds(rec1.taskId, rec2.taskId);
  assert.equal(cmp.comparable, true);
  assert.equal(cmp.evaluated, true);
  assert.equal(typeof cmp.metrics.rssPeakMB.delta, 'number');
  assert.equal(cmp.metrics.rssPeakMB.delta, -45);
  assert.equal(cmp.metrics.cpuPeakPct.unit.includes('全部逻辑核容量'), true);
  assert.match(cmp.note, /不作泄漏\/性能回归判定/);
  // 不可比：不同动作/线别 -> 只列原因、无差值、不判定
  const badCmp = h.center.compareTaskIds(rec1.taskId, overlapRec.taskId);
  assert.equal(badCmp.comparable, false);
  assert.equal(badCmp.evaluated, false);
  assert.equal(badCmp.metrics, null);
  assert.equal(badCmp.reasons.some((x) => /动作或线别不同/.test(x)), true);
  assert.match(badCmp.note, /不计算\/展示差值判定/);
  // 未结束任务不可比
  const active = makeTask(304, 'H');
  h.center.beginTask(active);
  h.center.registerRootChild(active.id, rootStub(8301), 'w07-target');
  h.clock.advance(500);
  await h.center.sampleTaskNow(active.id);
  const activeCmp = h.center.compareTaskIds(rec1.taskId, active.id);
  assert.equal(activeCmp.comparable, false);
  assert.equal(activeCmp.reasons.some((x) => /尚未完成/.test(x)), true);
  assert.equal(activeCmp.metrics, null);
  await h.center.shutdown();
});

test('W13 有界历史/样本截断保留观测峰值/报告体积有界/关闭清理采样器', async () => {
  const h = makeHarness({
    maxSamplesPerTask: 4, historyLimit: 3, budgets: { cpuPct: 2, rssMB: 20, threads: 1 },
    handler: async (roots) => ({
      ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4,
      processes: [proc(roots[0], roots[0], String(roots[0]), 100, 25, 2, 100, 100)], missingRoots: [], errors: [], helper: null
    })
  });
  const t = makeTask(401, 'A');
  h.center.beginTask(t);
  h.center.registerRootChild(t.id, rootStub(9001), 'w07-target');
  let currentRss = 25;
  for (let i = 0; i < 6; i += 1) {
    h.clock.advance(500);
    const value = currentRss; currentRss += 10;
    h.provider.handler = async (roots) => ({
      ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-proc-method', logicalCpus: 4,
      processes: [proc(roots[0], roots[0], String(roots[0]), 100 + i * 20, value, 2, 100, 100)], missingRoots: [], errors: [], helper: null
    });
    await h.center.sampleTaskNow(t.id);
  }
  let rec = h.center.finishTask(finishTask(t));
  assert.equal(rec.sampleCountObserved, 6);
  assert.equal(rec.sampleCountStored, 4);
  assert.equal(rec.samples.length, 4);
  assert.equal(rec.samplesTruncated, true);
  assert.equal(rec.peaks.rssMB, 75, '后续样本虽超出存储上限，增量峰值/告警仍准确保留');
  assert.equal(rec.alerts.filter((a) => a.kind === 'memory-budget').length, 1);
  assert.equal(rec.alerts.find((a) => a.kind === 'memory-budget').exceedSampleCount, 6);
  const snap = buildW13Snapshot(h.center, rec.taskId, h.clock.clock.wall);
  assert.equal(verifyW13Snapshot(snap).ok, true);
  assert.equal(JSON.stringify(snap).length < 200000, true);
  assert.equal(verifyW13Snapshot(snap).error, undefined);
  // 新任务触发历史裁剪（仅裁剪非活动终态记录），活动记录保留
  for (let i = 0; i < 5; i += 1) {
    const ti = makeTask(410 + i, 'H');
    h.center.beginTask(ti);
    h.center.registerRootChild(ti.id, rootStub(9100 + i), 'w07-target');
    h.clock.advance(500);
    await h.center.sampleTaskNow(ti.id);
    h.center.finishTask(finishTask(ti));
  }
  const active = makeTask(450, 'R');
  h.center.beginTask(active);
  h.center.registerRootChild(active.id, rootStub(9500), 'w07-target');
  const state = h.center.getSummaryState();
  assert.equal(state.recent.length <= 3, true, 'W13 历史有界（≤historyLimit）');
  assert.equal(state.recent.some((r) => r.taskId === active.id), true, '活动任务不被历史裁剪');
  assert.equal(state.recent.every((r) => !('samples' in r)), true, '摘要状态不携带完整样本，载荷有界');
  assert.equal(JSON.stringify(state).length < 60000, true);
  // 关闭清理：活动采样中止并纳入终态、采样器助手终止、关闭后拒绝新任务
  await h.center.shutdown();
  const after = h.center.getRuntimeStatus();
  assert.equal(after.closed, true);
  assert.equal(after.activeSamplers, 0);
  assert.equal(after.providerAlive, false);
  assert.equal(h.provider.stopped, true);
  assert.equal(h.center.sessions.size, 0);
  assert.equal(h.center.beginTask(makeTask(460, 'A')), null);
  const staleActive = h.center.getTask(active.id);
  assert.equal(staleActive.state, 'canceled');
  assert.equal(staleActive.stopReason, 'server-shutdown');
});

test('W13 静态与安全边界：无任意 PID/命令/路径、无外网/存储/动态 HTML、W12 接入与 schema 白名单', () => {
  const core = fs.readFileSync(path.join(WORKBENCH_ROOT, 'tools/w13-core.mjs'), 'utf8');
  const provider = fs.readFileSync(path.join(WORKBENCH_ROOT, 'tools/w13-provider.mjs'), 'utf8');
  const helper = fs.readFileSync(path.join(WORKBENCH_ROOT, 'tools/w13-macos-proc.py'), 'utf8');
  const uiRaw = fs.readFileSync(path.join(WORKBENCH_ROOT, 'assets/w13.js'), 'utf8');
  const ui = uiRaw.replace(/\/\*[\s\S]*?\*\//g, '').replace(/^\s*\/\/.*$/gm, '');
  const css = fs.readFileSync(path.join(WORKBENCH_ROOT, 'assets/w13.css'), 'utf8');
  const html = fs.readFileSync(path.join(WORKBENCH_ROOT, 'w12.html'), 'utf8');
  const schema = JSON.parse(fs.readFileSync(path.join(WORKBENCH_ROOT, 'schema/w13-monitor-snapshot-v1.schema.json'), 'utf8'));
  assert.equal(/http\.request|https\.request|fetch\(|net\.connect|dns\./i.test(core), false, 'W13 core 不得联网/发起外部请求');
  assert.equal(/child_process.*spawn|execFile|execSync/i.test(core), false, 'W13 core 不直接执行命令/任意进程操作');
  assert.equal(/http\.request|https\.request|fetch\(|net\.connect/i.test(provider), false, 'provider 仅本机 libproc/procfs 适配');
  assert.equal(/import\s+(socket|urllib|requests|http|subprocess)/.test(helper), false, '采样助手不引入网络/子进程模块');
  assert.equal(/proc_pid_rusage|proc_pidinfo|proc_listchildpids/.test(helper), true);
  assert.equal(/MAX_ROOTS|MAX_PROCESSES|invalid-root-pid|libproc/.test(helper), true);
  assert.equal(/125\s*\/\s*3|physFootprint/.test(helper), false, 'helper 不得使用猜测 timebase 或返回未证实 footprint');
  assert.equal(/pbi_comm|pbi_name/.test(helper), false, 'helper 不读取进程 comm/name');
  assert.equal(/4096|125\s*\/\s*3|physFootprint/.test(provider), false, 'provider 不猜页大小/时钟换算/不接受 footprint');
  assert.equal(/requestId/.test(provider) && /callerPid/.test(provider) && /helperPid/.test(provider), true);
  assert.equal(/PROC_PIDTBSDINFO/.test(helper) && /mach_timebase_info/.test(helper), true);
  assert.equal(/os\.cpu_count\(\)\s*\/|\*\s*125\s*\/\s*3/.test(helper), false);
  assert.equal(/innerHTML|outerHTML|insertAdjacentHTML|document\.write|eval\s*\(|new Function|localStorage|sessionStorage|https?:\/\/(?!www\.w3\.org)/.test(ui), false, 'W13 UI 无动态 HTML/存储/外网');
  assert.equal(/pid\s*=/i.test(ui), false, 'W13 UI 不接收任意 PID 参数');
  assert.equal(/style\s*=/.test(css), false);
  assert.equal(/<script[^>]*src="assets\/w13\.js"/.test(html), true);
  assert.equal(/id="w13Section"/.test(html), true);
  assert.equal(/V\/T\/D/.test(html), true);
  assert.equal(schema.additionalProperties, false);
  assert.equal(schema.properties.task.additionalProperties, false);
  assert.equal(schema.properties.task.properties.samples.items.additionalProperties, false);
  assert.equal(schema.properties.task.properties.samples.items.properties.cpuPct.type.includes('null'), true);
  assert.equal(schema.properties.task.properties.samples.items.properties.rssMB.type.includes('null'), true);
  assert.equal(core.includes('不能断言内存泄漏'), true);
  assert.equal(W13_LIMITATIONS.some((x) => x.includes('缺测') && x.includes('绝不当 0')), true);
  assert.equal(W13_LIMITATIONS.some((x) => x.includes('V/T/D') && x.includes('不伪造')), true);
});


function spawnProbe(ms = 3000) {
  return spawn(process.execPath, ['-e', `setTimeout(() => {}, ${ms})`], { stdio: 'ignore' });
}
function writeHelperScript(dir, name, text) {
  const file = path.join(dir, name);
  fs.writeFileSync(file, text, { mode: 0o600 });
  return file;
}
async function waitHelperExit(child, timeoutMs = 3000) {
  return await new Promise((resolve) => {
    let done = false;
    const timer = setTimeout(() => { if (!done) { done = true; try { child.kill('SIGKILL'); } catch (error) { /* 已退出 */ } resolve({ timedOut: true, code: null, signal: null, stderr: '' }); } }, timeoutMs);
    let stderr = '';
    try { child.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8'); }); } catch (error) { /* 无 stderr */ }
    const finish = (code, signal) => { if (done) return; done = true; clearTimeout(timer); resolve({ timedOut: false, code, signal, stderr }); };
    if (child.exitCode !== null || child.signalCode !== null) { finish(child.exitCode, child.signalCode); return; }
    child.once('exit', finish);
  });
}

test('W13 归属硬约束与协议健壮性：直接子进程校验/非自有拒绝/EPIPE/超时重启/旧响应隔离', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'w13-core-provider-'));
  const probe = spawnProbe(4000);
  const probe2 = spawnProbe(4000);
  let wrapper = null;
  let provider = null;
  try {
    // 1) 真实 helper：只接受调用方直接子进程根，拒绝自己/helper/非直接子进程（不读其私有数据）
    provider = new MacLibprocProvider({ timeoutMs: 3000 });
    assert.equal(await provider.warmup(), true);
    const ok = await provider.sample([probe.pid]);
    assert.equal(ok.ok, true, ok.error);
    assert.equal(ok.callerPid, process.pid);
    assert.equal(ok.processes[0].parentPid, process.pid);
    assert.equal((await provider.sample([process.pid])).ok, false);
    const helperRoot = await provider.sample([provider.child.pid]);
    assert.equal(helperRoot.ok, false);
    assert.equal(helperRoot.error, 'invalid-roots');
    wrapper = spawn(process.execPath, ['-e', `
      const { spawn } = require('node:child_process');
      const c = spawn(process.execPath, ['-e', 'setTimeout(() => {}, 5000)'], { stdio: 'ignore' });
      process.stdout.write(String(c.pid) + '\\n');
      process.on('SIGTERM', () => { try { c.kill('SIGKILL'); } catch (e) {} process.exit(0); });
      setTimeout(() => {}, 10000);
    `], { stdio: ['ignore', 'pipe', 'ignore'] });
    const grandchildPid = await new Promise((resolve, reject) => {
      let buf = '';
      const timer = setTimeout(() => reject(new Error('等待自建子进程 PID 超时')), 3000);
      wrapper.stdout.on('data', (chunk) => { buf += chunk.toString('utf8'); const m = buf.match(/^(\d+)/); if (m) { clearTimeout(timer); resolve(Number(m[1])); } });
      wrapper.once('error', reject);
    });
    const foreign = await provider.sample([grandchildPid]);
    assert.equal(foreign.ok, false, '非调用方直接子进程必须拒绝');
    assert.equal(foreign.error, 'not-owned-root');
    assert.equal(Array.isArray(foreign.processes), false, '拒绝时不得返回任何进程资源数据');
    await provider.stop();
    provider = null;

    // 1b) 直接向真实 helper 发送负例：缺/错 callerPid、自身/调用方/非直接子进程根、错 method、坏 ID/JSON/roots 均拒绝且不返回数据
    const directHelper = spawn('/usr/bin/python3', ['-I', 'tools/w13-macos-proc.py'], { stdio: ['pipe', 'pipe', 'pipe'] });
    let directBuf = '';
    let directWaiters = [];
    let directStderr = '';
    directHelper.stderr.on('data', (chunk) => { directStderr += chunk.toString('utf8'); });
    directHelper.stdout.on('data', (chunk) => {
      directBuf += chunk.toString('utf8');
      let idx;
      while ((idx = directBuf.indexOf('\n')) !== -1) {
        const line = directBuf.slice(0, idx).trim();
        directBuf = directBuf.slice(idx + 1);
        if (!line) continue;
        let parsed;
        try { parsed = JSON.parse(line); } catch (error) { parsed = { parseError: line }; }
        const waiter = directWaiters.shift();
        if (waiter) waiter.resolve(parsed);
      }
    });
    const nextDirect = () => new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error('等待直接 helper 响应超时')), 3000);
      directWaiters.push({ resolve: (value) => { clearTimeout(timer); resolve(value); } });
    });
    try {
      const readyLine = await nextDirect();
      assert.equal(readyLine.ready, true);
      assert.equal(readyLine.timebaseOk, true);
      const directHelperPid = readyLine.helperPid;
      const sendDirect = async (payload) => {
        directHelper.stdin.write(JSON.stringify(payload) + '\n');
        return await nextDirect();
      };
      const missCaller = await sendDirect({ cmd: 'sample', requestId: 'd1', roots: [probe.pid] });
      assert.equal(missCaller.ok, false);
      assert.equal(missCaller.error, 'invalid-caller');
      assert.equal(missCaller.requestId, 'd1');
      const wrongCaller = await sendDirect({ cmd: 'sample', requestId: 'd2', callerPid: 999999, roots: [probe.pid] });
      assert.equal(wrongCaller.ok, false);
      assert.equal(wrongCaller.error, 'caller-mismatch');
      assert.equal(wrongCaller.requestId, 'd2');
      assert.equal(Array.isArray(wrongCaller.processes), false);
      const selfRoot = await sendDirect({ cmd: 'sample', requestId: 'd3', callerPid: process.pid, roots: [process.pid] });
      assert.equal(selfRoot.ok, false);
      assert.equal(selfRoot.error, 'invalid-root-pid');
      const helperRoot = await sendDirect({ cmd: 'sample', requestId: 'd4', callerPid: process.pid, roots: [directHelperPid] });
      assert.equal(helperRoot.ok, false);
      assert.equal(helperRoot.error, 'invalid-root-pid');
      const grandRoot = await sendDirect({ cmd: 'sample', requestId: 'd5', callerPid: process.pid, roots: [grandchildPid] });
      assert.equal(grandRoot.ok, false);
      assert.equal(grandRoot.error, 'not-owned-root');
      assert.equal(Array.isArray(grandRoot.processes), false);
      const wrongCmd = await sendDirect({ cmd: 'evaluate', requestId: 'd6', callerPid: process.pid });
      assert.equal(wrongCmd.ok, false);
      assert.equal(wrongCmd.error, 'unsupported-cmd');
      assert.equal(wrongCmd.requestId, 'd6');
      const emptyRoots = await sendDirect({ cmd: 'sample', requestId: 'd7', callerPid: process.pid, roots: [] });
      assert.equal(emptyRoots.ok, false);
      assert.equal(emptyRoots.error, 'invalid-roots');
      const tooManyRoots = await sendDirect({ cmd: 'sample', requestId: 'd8', callerPid: process.pid, roots: new Array(33).fill(probe.pid) });
      assert.equal(tooManyRoots.ok, false);
      assert.equal(tooManyRoots.error, 'invalid-roots');
      const badRootType = await sendDirect({ cmd: 'sample', requestId: 'd9', callerPid: process.pid, roots: ['123'] });
      assert.equal(badRootType.ok, false);
      assert.equal(badRootType.error, 'invalid-root-pid');
      directHelper.stdin.write('{bad-json\n');
      const badJson = await nextDirect();
      assert.equal(badJson.ok, false);
      assert.equal(badJson.error, 'invalid-json');
      const badId = await sendDirect({ cmd: 'sample', requestId: 'bad id', callerPid: process.pid, roots: [probe.pid] });
      assert.equal(badId.ok, false);
      assert.equal(badId.error, 'invalid-request-id');
      const directOk = await sendDirect({ cmd: 'sample', requestId: 'ok1', callerPid: process.pid, roots: [probe.pid] });
      assert.equal(directOk.ok, true, directOk.error);
      assert.equal(directOk.requestId, 'ok1');
      assert.equal(directOk.callerPid, process.pid);
      assert.equal(directOk.helperPid, directHelperPid);
      assert.equal(directOk.processes[0].parentPid, process.pid);
      assert.equal(directOk.sampleClock.source, 'mach_absolute_time');
      assert.equal(directOk.sampleClock.verified, true);
      assert.equal(BigInt(directOk.sampleClock.startTicks) <= BigInt(directOk.sampleClock.endTicks), true);
      directHelper.stdin.write(JSON.stringify({ cmd: 'quit' }) + '\n');
      const bye = await nextDirect();
      assert.equal(bye.bye, true);
      const directExit = await waitHelperExit(directHelper, 2000);
      assert.equal(directExit.timedOut, false);
      assert.equal(directStderr.includes('Traceback'), false);
    } finally {
      try { directHelper.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
    }

    // 2) 真实 helper EPIPE：stdout 读端关闭后 helper 安全退出，不崩溃/不打印堆栈
    const epipeHelper = spawn('/usr/bin/python3', ['-I', 'tools/w13-macos-proc.py'], { stdio: ['pipe', 'pipe', 'pipe'] });
    await new Promise((resolve, reject) => {
      let buf = '';
      const timer = setTimeout(() => reject(new Error('helper ready 超时')), 3000);
      epipeHelper.stdout.on('data', (chunk) => { buf += chunk.toString('utf8'); if (buf.includes('"ready":true')) { clearTimeout(timer); resolve(); } });
      epipeHelper.once('error', reject);
    });
    epipeHelper.stdout.destroy();
    try { epipeHelper.stdin.write(JSON.stringify({ cmd: 'sample', requestId: 'r1', callerPid: process.pid, roots: [probe.pid] }) + '\n'); } catch (error) { /* EPIPE 已触发 */ }
    const epipeExit = await waitHelperExit(epipeHelper, 3000);
    assert.equal(epipeExit.timedOut, false, 'EPIPE 后 helper 应退出而不是挂起');
    assert.equal(epipeExit.stderr.includes('Traceback'), false, 'helper 不得因 EPIPE 输出崩溃堆栈');

    // 3) 超时/迟到响应/重启：第一次 sample 延迟超过 provider timeout，旧 helper 被杀且新 helper 队列不偏移
    const marker = path.join(tmp, 'late-count.txt');
    const lateHelper = writeHelperScript(tmp, 'late_helper.py', `
import sys, os, json, time
marker = ${JSON.stringify(marker)}
count = 0
try:
    count = int(open(marker).read())
except Exception:
    count = 0
open(marker, 'w').write(str(count + 1))
def emit(o):
    sys.stdout.write(json.dumps(o, separators=(',', ':')) + '\\n'); sys.stdout.flush()
emit({'ready': True, 'timebaseOk': True, 'helperPid': os.getpid()})
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    req = json.loads(line)
    if req.get('cmd') == 'quit':
        emit({'ok': True, 'bye': True}); break
    if req.get('cmd') == 'sample':
        rid = req.get('requestId'); caller = req.get('callerPid'); roots = req.get('roots') or []
        if count == 0:
            time.sleep(0.8)
        root = int(roots[0])
        emit({'ok': True, 'requestId': rid, 'callerPid': caller, 'helperPid': os.getpid(), 'source': 'fake-libproc', 'platform': 'darwin', 'method': 'fake-libproc', 'logicalCpus': 4, 'processes': [{'pid': root, 'parentPid': caller, 'startToken': '1', 'cpuTimeMs': 10, 'rssBytes': 1000000, 'threads': 1, 'diskReadBytes': 0, 'diskWriteBytes': 0}], 'missingRoots': [], 'errors': [], 'errorsTruncated': False, 'helper': {'cpuTimeMs': 1, 'rssBytes': 1000000, 'threads': 1}})
`);
    const lateProvider = new MacLibprocProvider({ helperPath: lateHelper, timeoutMs: 300, maxRestarts: 1 });
    try {
      assert.equal(await lateProvider.warmup(), true);
      const timed = await lateProvider.sample([probe.pid]);
      assert.equal(timed.ok, false);
      assert.equal(timed.error, 'helper-timeout');
      assert.equal(lateProvider.getRuntimeStatus().restarts, 0);
      // 模拟旧代迟到 stdout 数据：必须按 generation/requestId 忽略，不移动新请求队列。
      lateProvider._onData(1, '{"ok":true,"requestId":"r1","callerPid":' + process.pid + ',"helperPid":2,"processes":[]}\n');
      const restarted = await lateProvider.sample([probe2.pid]);
      assert.equal(restarted.ok, true, restarted.error);
      assert.equal(restarted.processes.length, 1);
      assert.equal(restarted.processes[0].pid, probe2.pid, '重启后响应必须匹配新根，不能错位到旧请求');
      assert.equal(lateProvider.getRuntimeStatus().restarts, 1);
      assert.equal(lateProvider.pending.size, 0);
    } finally { await lateProvider.stop(); }

    // 4) ready 超时：清除旧 ready/终止旧 helper，下一次可正确重启并成功
    const marker2 = path.join(tmp, 'ready-count.txt');
    const slowReady = writeHelperScript(tmp, 'slow_ready.py', `
import sys, os, json, time
marker = ${JSON.stringify(marker2)}
count = 0
try:
    count = int(open(marker).read())
except Exception:
    count = 0
open(marker, 'w').write(str(count + 1))
def emit(o):
    sys.stdout.write(json.dumps(o, separators=(',', ':')) + '\\n'); sys.stdout.flush()
if count == 0:
    time.sleep(0.7)
emit({'ready': True, 'timebaseOk': True, 'helperPid': os.getpid()})
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    req = json.loads(line)
    if req.get('cmd') == 'quit': emit({'ok': True, 'bye': True}); break
    if req.get('cmd') == 'sample':
        rid = req.get('requestId'); caller = req.get('callerPid'); roots = req.get('roots') or []
        emit({'ok': True, 'requestId': rid, 'callerPid': caller, 'helperPid': os.getpid(), 'source': 'fake-libproc', 'platform': 'darwin', 'method': 'fake-libproc', 'logicalCpus': 4, 'processes': [{'pid': int(roots[0]), 'parentPid': caller, 'startToken': '1', 'cpuTimeMs': 5, 'rssBytes': 1000000, 'threads': 1, 'diskReadBytes': 0, 'diskWriteBytes': 0}], 'missingRoots': [], 'errors': [], 'errorsTruncated': False, 'helper': None})
`);
    const slowProvider = new MacLibprocProvider({ helperPath: slowReady, timeoutMs: 250, maxRestarts: 1 });
    try {
      assert.equal(await slowProvider.warmup(), false);
      assert.equal(slowProvider.getRuntimeStatus().lastError, 'helper-start-timeout');
      assert.equal(slowProvider.getRuntimeStatus().alive, false);
      const after = await slowProvider.sample([probe2.pid]);
      assert.equal(after.ok, true, after.error);
      assert.equal(after.processes[0].pid, probe2.pid);
      assert.equal(slowProvider.getRuntimeStatus().restarts, 1);
      assert.equal(slowProvider.getRuntimeStatus().alive, true);
    } finally { await slowProvider.stop(); }

    // 5) 伪装 helper 返回错误根父进程：JS 接收端必须拒绝，不写入数据
    const spoofHelper = writeHelperScript(tmp, 'spoof_helper.py', `
import sys, os, json
def emit(o):
    sys.stdout.write(json.dumps(o, separators=(',', ':')) + '\\n'); sys.stdout.flush()
emit({'ready': True, 'timebaseOk': True, 'helperPid': os.getpid()})
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    req = json.loads(line)
    if req.get('cmd') == 'quit': emit({'ok': True, 'bye': True}); break
    if req.get('cmd') == 'sample':
        emit({'ok': True, 'requestId': req.get('requestId'), 'callerPid': req.get('callerPid'), 'helperPid': os.getpid(), 'source': 'fake-libproc', 'platform': 'darwin', 'method': 'fake-libproc', 'logicalCpus': 4, 'processes': [{'pid': int(req['roots'][0]), 'parentPid': 999999, 'startToken': '1', 'cpuTimeMs': 5, 'rssBytes': 1000000, 'threads': 1, 'diskReadBytes': 0, 'diskWriteBytes': 0}], 'missingRoots': [], 'errors': [], 'errorsTruncated': False, 'helper': None})
`);
    const spoofProvider = new MacLibprocProvider({ helperPath: spoofHelper, timeoutMs: 1000 });
    try {
      assert.equal(await spoofProvider.warmup(), true);
      const spoofed = await spoofProvider.sample([probe.pid]);
      assert.equal(spoofed.ok, false);
      assert.equal(spoofed.error, 'invalid-root-parent');
    } finally { await spoofProvider.stop(); }

    // 6) helperPid 与当前子进程不一致：身份不符响应必须拒绝并隔离重启
    const badPidHelper = writeHelperScript(tmp, 'badpid_helper.py', `
import sys, os, json
def emit(o):
    sys.stdout.write(json.dumps(o, separators=(',', ':')) + '\\n'); sys.stdout.flush()
emit({'ready': True, 'timebaseOk': True, 'helperPid': os.getpid()})
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    req = json.loads(line)
    if req.get('cmd') == 'quit': emit({'ok': True, 'bye': True}); break
    if req.get('cmd') == 'sample':
        emit({'ok': True, 'requestId': req.get('requestId'), 'callerPid': req.get('callerPid'), 'helperPid': os.getpid() + 1, 'source': 'fake-libproc', 'platform': 'darwin', 'method': 'fake-libproc', 'logicalCpus': 4, 'processes': [{'pid': int(req['roots'][0]), 'parentPid': req.get('callerPid'), 'startToken': '1', 'cpuTimeMs': 5, 'rssBytes': 1000000, 'threads': 1, 'diskReadBytes': 0, 'diskWriteBytes': 0}], 'missingRoots': [], 'errors': [], 'errorsTruncated': False, 'helper': None})
`);
    const badPidProvider = new MacLibprocProvider({ helperPath: badPidHelper, timeoutMs: 1000 });
    try {
      assert.equal(await badPidProvider.warmup(), true);
      const badPidRes = await badPidProvider.sample([probe.pid]);
      assert.equal(badPidRes.ok, false);
      assert.equal(badPidRes.error, 'helper-identity-mismatch');
      assert.equal(badPidProvider.getRuntimeStatus().alive, false);
      assert.equal(badPidProvider.getRuntimeStatus().lastError, 'helper-identity-mismatch');
    } finally { await badPidProvider.stop(); }
    // 7) 进程记录含额外字段（如伪装 comm/physFootprintBytes）：provider 严格白名单拒绝
    const extraFieldHelper = writeHelperScript(tmp, 'extrafield_helper.py', `
import sys, os, json
def emit(o):
    sys.stdout.write(json.dumps(o, separators=(',', ':')) + '\\n'); sys.stdout.flush()
emit({'ready': True, 'timebaseOk': True, 'helperPid': os.getpid()})
for line in sys.stdin:
    line = line.strip()
    if not line: continue
    req = json.loads(line)
    if req.get('cmd') == 'quit': emit({'ok': True, 'bye': True}); break
    if req.get('cmd') == 'sample':
        emit({'ok': True, 'requestId': req.get('requestId'), 'callerPid': req.get('callerPid'), 'helperPid': os.getpid(), 'source': 'fake-libproc', 'platform': 'darwin', 'method': 'fake-libproc', 'logicalCpus': 4, 'processes': [{'pid': int(req['roots'][0]), 'parentPid': req.get('callerPid'), 'startToken': '1', 'cpuTimeMs': 5, 'rssBytes': 1000000, 'threads': 1, 'diskReadBytes': 0, 'diskWriteBytes': 0, 'physFootprintBytes': 123}], 'missingRoots': [], 'errors': [], 'errorsTruncated': False, 'helper': None})
`);
    const extraProvider = new MacLibprocProvider({ helperPath: extraFieldHelper, timeoutMs: 1000 });
    try {
      assert.equal(await extraProvider.warmup(), true);
      const extraRes = await extraProvider.sample([probe.pid]);
      assert.equal(extraRes.ok, false);
      assert.equal(extraRes.error, 'invalid-process-record');
    } finally { await extraProvider.stop(); }
  } finally {
    if (provider) { try { await provider.stop(); } catch (error) { /* 已停止 */ } }
    try { probe.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
    try { probe2.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
    if (wrapper) {
      try { wrapper.kill('SIGTERM'); } catch (error) { /* 已退出 */ }
      await new Promise((resolve) => { const t = setTimeout(resolve, 800); wrapper.once('close', () => { clearTimeout(t); resolve(); }); });
    }
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

function writeLinuxProc(root, pid, ppid, opts = {}) {
  const dir = path.join(root, String(pid));
  const taskDir = path.join(dir, 'task', String(pid));
  fs.mkdirSync(taskDir, { recursive: true });
  const fields = new Array(22).fill('0');
  fields[0] = opts.state || 'S';
  fields[1] = String(opts.statPpid !== undefined ? opts.statPpid : ppid);
  fields[11] = String(opts.utime !== undefined ? opts.utime : 30);
  fields[12] = String(opts.stime !== undefined ? opts.stime : 10);
  fields[17] = String(opts.threads !== undefined ? opts.threads : 1);
  fields[19] = String(opts.start !== undefined ? opts.start : 1000 + pid);
  fields[21] = '128';
  fs.writeFileSync(path.join(dir, 'stat'), `${pid} (w13fake) ${fields.join(' ')}\n`);
  if (opts.status !== false) fs.writeFileSync(path.join(dir, 'status'), `Name:\tw13fake\nVmRSS:\t  ${opts.rssKb !== undefined ? opts.rssKb : 2048} kB\n`);
  else { try { fs.unlinkSync(path.join(dir, 'status')); } catch (error) { /* 不存在 */ } }
  if (opts.io !== false) fs.writeFileSync(path.join(dir, 'io'), `read_bytes: ${opts.ioRead !== undefined ? opts.ioRead : 4096}\nwrite_bytes: ${opts.ioWrite !== undefined ? opts.ioWrite : 2048}\n`);
  else { try { fs.unlinkSync(path.join(dir, 'io')); } catch (error) { /* 不存在 */ } }
  fs.writeFileSync(path.join(taskDir, 'children'), (opts.children || []).map(String).join(' ') + (opts.children && opts.children.length ? '\n' : ''));
}

test('W13 Linux procfs 归属/身份/竞态与不猜测页大小/时钟换算', async () => {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'w13-core-procfs-'));
  try {
    const rootPid = 2100; const childPid = 2101;
    writeLinuxProc(root, rootPid, process.pid, { children: [childPid], utime: 30, stime: 10, threads: 2, rssKb: 2048, ioRead: 4096, ioWrite: 2048 });
    writeLinuxProc(root, childPid, rootPid, { utime: 5, stime: 5, threads: 1, rssKb: 1024, ioRead: 512, ioWrite: 0 });
    const provider = new LinuxProcfsProvider({ procRoot: root, clockTicksPerSecond: 100, logicalCpus: 2 });
    assert.equal(await provider.warmup(), true);
    const ok = await provider.sample([rootPid]);
    assert.equal(ok.ok, true, ok.error);
    assert.equal(ok.callerPid, process.pid);
    assert.equal(ok.helperPid, null);
    assert.equal(ok.processes.length, 2);
    const pRoot = ok.processes.find((p) => p.pid === rootPid);
    const pChild = ok.processes.find((p) => p.pid === childPid);
    assert.equal(pRoot.parentPid, process.pid, 'Linux 根必须核验真实 stat ppid');
    assert.equal(pChild.parentPid, rootPid, 'Linux 后代必须核验真实父子关系');
    assert.equal(pRoot.cpuTimeMs, 400, 'CPU 换算必须使用真实 CLK_TCK（(30+10) ticks * 1000 / 100Hz = 400ms）');
    assert.equal(pRoot.rssBytes, 2048 * 1024, 'RSS 取自 status VmRSS，不使用猜测页大小');
    assert.equal(pRoot.diskReadBytes, 4096);
    assert.equal(pRoot.threads, 2);
    // 根 ppid 不是调用方：拒绝整个请求，返回任何进程数据都不允许
    writeLinuxProc(root, rootPid, 1, { children: [childPid] });
    const badRoot = await provider.sample([rootPid]);
    assert.equal(badRoot.ok, false);
    assert.equal(badRoot.error, 'not-owned-root');
    assert.equal(Array.isArray(badRoot.processes), false);
    // 子进程 ppid 不匹配：不包含该子进程，并标记错误/可截断
    writeLinuxProc(root, rootPid, process.pid, { children: [childPid] });
    writeLinuxProc(root, childPid, 999, {});
    const badChild = await provider.sample([rootPid]);
    assert.equal(badChild.ok, true);
    assert.equal(badChild.processes.some((p) => p.pid === childPid), false);
    assert.equal(badChild.processes.some((p) => p.pid === rootPid), true);
    assert.equal(badChild.errors.includes('child-parent-mismatch'), true);
    // VmRSS 缺失：不猜测页大小回退，显式缺测（根不入结果，记录错误）
    writeLinuxProc(root, rootPid, process.pid, { children: [], status: false });
    const noRss = await provider.sample([rootPid]);
    assert.equal(noRss.ok, true);
    assert.equal(noRss.processes.length, 0);
    assert.equal(noRss.missingRoots.includes(rootPid), true);
    assert.equal(noRss.errors.includes('memory-unavailable'), true);
    // 无法取得 CLK_TCK 时不猜测 100Hz：warmup 失败、sample 显式缺测
    const noClock = new LinuxProcfsProvider({ procRoot: root });
    assert.equal(await noClock.warmup(), false);
    const noClockRes = await noClock.sample([rootPid]);
    assert.equal(noClockRes.ok, false);
    assert.equal(noClockRes.error, 'clock-tick-unavailable');
    assert.equal(noClock.getRuntimeStatus().capabilities.cpu, false);
  } finally {
    fs.rmSync(root, { recursive: true, force: true });
  }
});

test('W13 采样准确性：首样本基线/缺测间隔/部分树重现不重复累计/新 PID/errors 截断/过期与伪造拒绝', async () => {
  const h = makeHarness();
  h.center.budgets = { cpuPct: 80, rssMB: 512, threads: 128 };
  let r1 = { pid: 9001, parentPid: process.pid, token: 'token-111' };
  let r2 = { pid: 9002, parentPid: process.pid, token: 'token-222' };
  // token 必须为数字字符串以通过严格结果校验
  r1.token = '111'; r2.token = '222';
  let state = {
    mode: 'ok',
    r1: { cpu: 100, diskR: 100, diskW: 10, rss: 10, threads: 2 },
    r2: { cpu: 200, diskR: 200, diskW: 20, rss: 20, threads: 3 },
    includeR1: true,
    includeR2: true,
    errors: [],
    errorsTruncated: false,
    callerPid: process.pid,
    helperPid: 777777
  };
  h.provider.handler = async () => {
    if (state.mode === 'error') return { ok: false, error: 'sampler-error' };
    const procs = [];
    if (state.includeR1) {
      const p = state.r1;
      procs.push({ pid: 9001, parentPid: process.pid, startToken: r1.token, cpuTimeMs: p.cpu, rssBytes: p.rss * 1000000, threads: p.threads, diskReadBytes: p.diskR, diskWriteBytes: p.diskW });
    }
    if (state.includeR2) {
      const p = state.r2;
      procs.push({ pid: 9002, parentPid: process.pid, startToken: r2.token, cpuTimeMs: p.cpu, rssBytes: p.rss * 1000000, threads: p.threads, diskReadBytes: p.diskR, diskWriteBytes: p.diskW });
    }
    return {
      ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4,
      callerPid: state.callerPid, helperPid: state.helperPid, processes: procs, missingRoots: [], errors: state.errors, errorsTruncated: state.errorsTruncated, helper: null
    };
  };
  const t = makeTask(501, 'H');
  h.center.beginTask(t);
  h.center.registerRootChild(t.id, rootStub(9001), 'w07-target');
  h.center.registerRootChild(t.id, rootStub(9002), 'w07-target');
  // 1) 首样本：仅累计基线（rss/threads/disk/cpuTime 有效，cpuPct=null partial）
  h.clock.advance(500);
  let rec = await h.center.sampleTaskNow(t.id);
  assert.equal(rec.samples.length, 1);
  let s = rec.samples[0];
  assert.equal(s.quality, 'partial');
  assert.equal(s.missingReason, 'cpu-baseline');
  assert.equal(s.cpuPct, null);
  assert.equal(s.cpuTimeMs, 300);
  assert.equal(s.diskReadBytes, 300);
  assert.equal(s.rssMB, 30);
  // 2) 第二个样本：r1 delta150/500ms/4核=7.5%，r2 0%，磁盘累计 +350，质量 ok
  state.r1.cpu = 250; state.r2.cpu = 200; state.r1.diskR = 400; state.r2.diskR = 250;
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[1];
  assert.equal(s.quality, 'ok');
  assert.equal(s.cpuPct, 7.5);
  assert.equal(s.cpuTimeMs, 450);
  assert.equal(s.diskReadBytes, 650);
  // 3) 缺测样本：不前移 CPU 基线/不丢失磁盘基线
  state.mode = 'error';
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[2];
  assert.equal(s.quality, 'missing');
  assert.equal(s.cpuPct, null);
  assert.equal(s.processCount, null);
  assert.equal(s.diskReadBytes, null);
  // 4) 缺测后恢复：Δt 为距上次有效样本 1500ms（不是单个 500ms 或 1000ms 缺测间隔），CPU 增量 200/100ms 平均到 1500ms：
  //    r1 Δ200ms/1500ms/4核=3.333%，r2 Δ100ms/1500ms/4核=1.667%，合计 5.0%；实际样本间隔仍记录距上一次缺测样本 1000ms
  state.mode = 'ok'; state.r1.cpu = 450; state.r2.cpu = 300; state.r1.diskR = 700; state.r2.diskR = 350;
  h.clock.advance(1000);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[3];
  assert.equal(s.quality, 'ok');
  assert.equal(s.actualIntervalMs, 1000, '实际间隔按相邻样本记录（含缺测点）');
  assert.equal(s.cpuPct, 5, 'CPU 增量按每进程距上次有效基线的真实单调间隔归一，不跨缺测除以单间隔');
  assert.equal(s.cpuTimeMs, 750);
  assert.equal(s.diskReadBytes, 1050);
  // 5) 部分树缺失（根 9002 暂缺）：不丢弃其 CPU/磁盘基线，质量 partial/partial-root-missing
  state.includeR2 = false; state.r1.cpu = 550; state.r1.diskR = 900;
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[4];
  assert.equal(s.quality, 'partial');
  assert.equal(s.missingReason, 'partial-root-missing');
  assert.equal(s.processCount, 1);
  assert.equal(s.rootCount, 1);
  assert.equal(s.cpuPct, 5);
  assert.equal(s.diskReadBytes, 1250);
  // 6) 根 9002 重现：保留旧基线，只取增量，不重复累计全部历史 CPU/磁盘
  state.includeR2 = true; state.r1.cpu = 650; state.r2.cpu = 450; state.r1.diskR = 1100; state.r2.diskR = 500;
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[5];
  assert.equal(s.quality, 'ok');
  assert.equal(s.processCount, 2);
  assert.equal(s.cpuPct, 8.75, '重现进程按保留基线取增量：r1 100/500/4=5% + r2 150/1000/4=3.75% = 8.75%，而非叠加启动累计 450ms');
  assert.equal(s.cpuTimeMs, 1100, '累计 CPU = 650+450，不重复累计');
  assert.equal(s.diskReadBytes, 1600, '累计磁盘 = 1100+500，不重复累计');
  // 7) 新进程/新子进程仅建基线，不把累计启动 CPU 当单间隔增量；再次采样才贡献增量
  state.r1.cpu = 700; state.r1.diskR = 1200; state.includeR2 = false;
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  const childStub = rootStub(9003);
  // 单独用另一任务测试新 PID 子树基线，避免把新根加入现有根超限
  const t2 = makeTask(502, 'A');
  h.center.beginTask(t2);
  h.center.registerRootChild(t2.id, rootStub(9004), 'w07-target');
  h.provider.handler = async () => ({
    ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4, callerPid: process.pid, helperPid: null,
    processes: [
      { pid: 9004, parentPid: process.pid, startToken: '444', cpuTimeMs: 100, rssBytes: 1000000, threads: 1, diskReadBytes: 100, diskWriteBytes: 0 },
      { pid: 9005, parentPid: 9004, startToken: '445', cpuTimeMs: 900, rssBytes: 1000000, threads: 1, diskReadBytes: 500, diskWriteBytes: 0 }
    ], missingRoots: [], errors: [], errorsTruncated: false, helper: null
  });
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t2.id);
  assert.equal(rec.samples[0].quality, 'partial');
  assert.equal(rec.samples[0].cpuPct, null);
  assert.equal(rec.samples[0].diskReadBytes, 600);
  h.provider.handler = async () => ({
    ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4, callerPid: process.pid, helperPid: null,
    processes: [
      { pid: 9004, parentPid: process.pid, startToken: '444', cpuTimeMs: 200, rssBytes: 1000000, threads: 1, diskReadBytes: 200, diskWriteBytes: 0 },
      { pid: 9005, parentPid: 9004, startToken: '445', cpuTimeMs: 900, rssBytes: 1000000, threads: 1, diskReadBytes: 500, diskWriteBytes: 0 }
    ], missingRoots: [], errors: [], errorsTruncated: false, helper: null
  });
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t2.id);
  assert.equal(rec.samples[1].cpuPct, 5, '仅已有基线进程贡献 CPU 增量；新进程首次只建基线/不贡献伪速率');
  assert.equal(rec.samples[1].diskReadBytes, 700, '新进程首次累计只计一次');
  // 8) result.errors / errorsTruncated 必须标 partial；全缺测保持 null
  state.errors = ['child-parent-mismatch']; state.errorsTruncated = false;
  h.provider.handler = async () => ({ ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4, callerPid: process.pid, helperPid: null, processes: [{ pid: 9001, parentPid: process.pid, startToken: '111', cpuTimeMs: 750, rssBytes: 10000000, threads: 2, diskReadBytes: 1300, diskWriteBytes: 10 }], missingRoots: [9002], errors: ['child-parent-mismatch'], errorsTruncated: true, helper: null });
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[rec.samples.length - 1];
  assert.equal(s.quality, 'partial');
  assert.equal(s.missingReason, 'partial-root-missing');
  // 仅 errorsTruncated（无缺失根）也必须是 partial
  h.provider.handler = async () => ({ ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4, callerPid: process.pid, helperPid: null, processes: [{ pid: 9001, parentPid: process.pid, startToken: '111', cpuTimeMs: 800, rssBytes: 10000000, threads: 2, diskReadBytes: 1400, diskWriteBytes: 10 }, { pid: 9002, parentPid: process.pid, startToken: '222', cpuTimeMs: 460, rssBytes: 20000000, threads: 3, diskReadBytes: 510, diskWriteBytes: 20 }], missingRoots: [], errors: [], errorsTruncated: true, helper: null });
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[rec.samples.length - 1];
  assert.equal(s.quality, 'partial');
  assert.equal(s.missingReason, 'partial-sampler-errors');
  // 9) 伪造/过期结果：callerPid 不匹配拒绝；采样期间根退出拒绝过期结果且不移动时间基线
  const beforeStaleCount = rec.samples.length;
  h.provider.handler = async () => ({ ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4, callerPid: 999999, helperPid: null, processes: [], missingRoots: [], errors: [], errorsTruncated: false, helper: null });
  h.clock.advance(500);
  rec = await h.center.sampleTaskNow(t.id);
  s = rec.samples[rec.samples.length - 1];
  assert.equal(s.quality, 'missing');
  assert.equal(s.missingReason, 'invalid-owned-result');
  assert.equal(s.cpuPct, null);
  const childA = rootStub(9006);
  const tStale = makeTask(503, 'R');
  h.center.beginTask(tStale);
  h.center.registerRootChild(tStale.id, childA, 'w07-target');
  h.provider.handler = async () => {
    // 响应返回前根退出：JS 必须拒绝过期结果
    childA.emit('exit', 0);
    return { ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4, callerPid: process.pid, helperPid: null, processes: [{ pid: 9006, parentPid: process.pid, startToken: '666', cpuTimeMs: 900, rssBytes: 90000000, threads: 9, diskReadBytes: 9999, diskWriteBytes: 9999 }], missingRoots: [], errors: [], errorsTruncated: false, helper: null };
  };
  h.clock.advance(500);
  const staleRec = await h.center.sampleTaskNow(tStale.id);
  assert.equal(staleRec.samples.length, 0, '根在采样期间退出后返回的过期结果必须被 JS 接收端拒绝，不写入样本');
  assert.equal(h.center.getRuntimeStatus().staleResultsRejected >= 1, true);
  assert.equal(rec.samples.length, beforeStaleCount + 1, '伪造 callerPid 的样本只记录为缺测，不污染其他任务');
  await h.center.shutdown();
});

test('W13 并发区分单纯重叠与资源压力、配对 actions/projects 与排序 taskIds 一致、保留上界说明', () => {
  const started = '2026-12-17T00:00:00.000Z';
  function makeConcRec(taskId, action, project, startOffset, samples, peaks) {
    const start = Date.parse(started) + startOffset;
    const finish = start + 3000;
    const samplesClean = samples.map((s, i) => Object.assign({
      seq: i + 1, at: new Date(start + 1000).toISOString(), monoMs: 1000, actualIntervalMs: 1000, quality: 'ok',
      missingReason: null, processCount: 1, rootCount: 1, threadCount: 1, cpuPct: 1, cpuTimeMs: 10, rssMB: 10,
      diskAvailable: true, diskReadBytes: 0, diskWriteBytes: 0
    }, s));
    return {
      taskId, action, project, startedAt: new Date(start).toISOString(), finishedAt: new Date(finish).toISOString(),
      samples: samplesClean, aggregates: { validSampleCount: 1 }, peaks: Object.assign({ cpuPct: null, rssMB: null }, peaks || {})
    };
  }
  const recA = makeConcRec('w12t-ffffffffffffff01', 'run-line', 'R', 0, [{ cpuPct: 1, rssMB: 10 }], { cpuPct: 1, rssMB: 10 });
  const recB = makeConcRec('w12t-0000000000000002', 'run-patrol', 'W', 500, [{ cpuPct: 1, rssMB: 10 }], { cpuPct: 1, rssMB: 10 });
  // 低用量重叠：仅记录单纯重叠，不标疑似资源竞争
  const low = analyzeW13Concurrency([recA, recB], { nowMs: Date.parse('2026-12-17T00:00:10Z'), budgets: { cpuPct: 80, rssMB: 512, threads: 128 } });
  assert.equal(low.overlappingPairs, 1);
  assert.equal(low.suspectedPairs, 0);
  assert.equal(low.pairs[0].suspected, false);
  assert.equal(low.pairs[0].combinedPeakIsUpperBound, true);
  assert.deepEqual(low.pairs[0].taskIds, ['w12t-0000000000000002', 'w12t-ffffffffffffff01']);
  assert.deepEqual(low.pairs[0].actions, ['run-patrol', 'run-line'], 'actions 必须跟随排序后的 taskIds，不得错配');
  assert.deepEqual(low.pairs[0].projects, ['W', 'R'], 'projects 必须跟随排序后的 taskIds，不得错配');
  assert.match(low.pairs[0].note, /单纯重叠|未达到资源压力/);
  assert.match(low.pairs[0].note, /合计峰值为各任务峰值相加上界/);
  assert.equal(low.pairs[0].note.includes('性能退化'), true);
  // 高用量达到压力观察阈值（CPU 组合 50% >= 80% 预算的一半 40%）：标疑似竞争但保留上界/不作因果断言
  const recHighA = makeConcRec('w12t-ffffffffffffff01', 'run-line', 'R', 0, [{ cpuPct: 25, rssMB: 200 }], { cpuPct: 25, rssMB: 200 });
  const recHighB = makeConcRec('w12t-0000000000000002', 'run-patrol', 'W', 500, [{ cpuPct: 25, rssMB: 200 }], { cpuPct: 25, rssMB: 200 });
  const high = analyzeW13Concurrency([recHighA, recHighB], { nowMs: Date.parse('2026-12-17T00:00:10Z'), budgets: { cpuPct: 80, rssMB: 512, threads: 128 } });
  assert.equal(high.suspectedPairs, 1);
  assert.equal(high.pairs[0].suspected, true);
  assert.deepEqual(high.pairs[0].actions, ['run-patrol', 'run-line']);
  assert.deepEqual(high.pairs[0].projects, ['W', 'R']);
  assert.equal(high.pairs[0].combinedPeakIsUpperBound, true);
  assert.match(high.pairs[0].note, /资源压力观察阈值/);
  assert.match(high.pairs[0].note, /不能仅凭重叠断言/);
  // 仅 RSS 达到压力阈值也可提示（预算可配置）；缺测对仍不推断
  const rssOnly = analyzeW13Concurrency([makeConcRec('w12t-0000000000000003', 'run-line', 'A', 0, [{ cpuPct: 1, rssMB: 30 }], { cpuPct: 1, rssMB: 30 }), makeConcRec('w12t-0000000000000004', 'run-line', 'H', 100, [{ cpuPct: 1, rssMB: 30 }], { cpuPct: 1, rssMB: 30 })], { budgets: { cpuPct: 80, rssMB: 40, threads: 128 } });
  assert.equal(rssOnly.pairs[0].suspected, true, 'RSS 上界 60MB ≥ 50% 预算 20MB 应提示');
  const missingMetrics = analyzeW13Concurrency([makeConcRec('w12t-0000000000000005', 'run-line', 'A', 0, [], { cpuPct: null, rssMB: null }), makeConcRec('w12t-0000000000000006', 'run-line', 'R', 100, [], { cpuPct: null, rssMB: null })], { budgets: { cpuPct: 80, rssMB: 512, threads: 128 } });
  assert.equal(missingMetrics.pairs[0].suspected, false);
  assert.match(missingMetrics.pairs[0].note, /样本不足或指标缺测/);
});

test('W13 观测完成判据：有效样本覆盖/全缺测拒绝/中段长断档/首末容差/心跳/墙钟回退/清理 shutdown 异常', () => {
  const plannedDurationMs = 1800000;
  const fullOffsets = [];
  for (let t = 0; t <= 1800000; t += 1000) fullOffsets.push(t);
  const fullHeartbeats = new Array(fullOffsets.length - 1).fill(1000);
  const fullHeartbeatCount = fullOffsets.length;
  const ok = evaluateW13ObservationCoverage({
    plannedDurationMs, effectiveOffsetsMs: fullOffsets, numericCpuSampleCount: fullOffsets.length,
    heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount,
    startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000
  });
  assert.equal(ok.coverageSatisfied, true, JSON.stringify(ok.reasons));
  assert.equal(ok.effectiveCoverageSatisfied, true);
  assert.equal(ok.heartbeatSatisfied, true);
  assert.equal(ok.effectiveSampleCount, fullOffsets.length);
  assert.equal(ok.firstOffsetMs, 0);
  assert.equal(ok.lastOffsetMs, 1800000);
  assert.equal(ok.spanMs, 1800000);
  assert.equal(ok.requiredSpanMs, 1800000);
  assert.equal(ok.spanSatisfied, true);
  assert.equal(ok.maxInterSampleGapObservedMs, 1000);
  // 全缺测/无有效样本：绝不能通过
  const allMissing = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: [], numericCpuSampleCount: 0, heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(allMissing.coverageSatisfied, false);
  assert.equal(allMissing.reasons.includes('effective-samples-insufficient'), true);
  assert.equal(allMissing.reasons.includes('no-numeric-cpu-samples'), true);
  // 只有首末有效样本但中段 100 秒长断档：不能仅比首末通过
  const withGap = fullOffsets.filter((x) => !(x > 100000 && x < 202000));
  const gapRes = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: withGap, numericCpuSampleCount: withGap.length, heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(gapRes.coverageSatisfied, false);
  assert.equal(gapRes.reasons.includes('inter-sample-gap-exceeded'), true);
  assert.equal(gapRes.maxInterSampleGapObservedMs > 5000, true);
  // 起点超出容差 / 结束样本不足 / 单调心跳断档 / 墙钟回退 / 无数值 CPU 样本
  const lateStart = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: fullOffsets.map((x) => x + 5000), numericCpuSampleCount: fullOffsets.length, heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(lateStart.reasons.includes('start-coverage-gap'), true);
  const shortEnd = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: fullOffsets.filter((x) => x < 1700000), numericCpuSampleCount: 1700, heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(shortEnd.reasons.includes('end-coverage-gap'), true);
  const badHeartbeat = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: fullOffsets, numericCpuSampleCount: fullOffsets.length, heartbeatGapsMs: [1000, 4000, 1000], heartbeatCount: 4, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(badHeartbeat.reasons.includes('heartbeat-gap-exceeded'), true);
  const noHeartbeat = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: fullOffsets, numericCpuSampleCount: fullOffsets.length, heartbeatGapsMs: [], heartbeatCount: 0, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(noHeartbeat.reasons.includes('heartbeat-insufficient'), true);
  const regressed = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: fullOffsets, numericCpuSampleCount: fullOffsets.length, heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000, wallRegressionDetected: true });
  assert.equal(regressed.reasons.includes('wall-clock-regression'), true);
  const noCpu = evaluateW13ObservationCoverage({ plannedDurationMs, effectiveOffsetsMs: fullOffsets, numericCpuSampleCount: 0, heartbeatGapsMs: fullHeartbeats, heartbeatCount: fullHeartbeatCount, startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000 });
  assert.equal(noCpu.reasons.includes('no-numeric-cpu-samples'), true);
  // 清理：shutdown 异常/服务未 closed/provider 仍存活/活动任务残留都不得算完成
  assert.deepEqual(evaluateW13ObservationCleanup({ serverClosed: true, activeSamplers: 0, providerAlive: false, runningTasks: 0, queuedTasks: 0, taskTempRootsResidual: 0, shutdownError: null }), { clean: true, reasons: [] });
  const shutdownFail = evaluateW13ObservationCleanup({ serverClosed: false, activeSamplers: 0, providerAlive: false, runningTasks: 0, queuedTasks: 0, taskTempRootsResidual: 0, shutdownError: 'shutdown-error' });
  assert.equal(shutdownFail.clean, false);
  assert.equal(shutdownFail.reasons.includes('shutdown-error'), true);
  const stillOpen = evaluateW13ObservationCleanup({ serverClosed: true, activeSamplers: 1, providerAlive: true, runningTasks: 1, queuedTasks: 1, taskTempRootsResidual: 1, shutdownError: null });
  assert.equal(stillOpen.clean, false);
  assert.equal(stillOpen.reasons.length >= 4, true);
});


test('W13 观测有效样本跨度必须达到完整计划时长（旧末容差内但跨度不足须继续尾部轮转）', () => {
  const plannedDurationMs = 1800000;
  // 旧规则下 last=1799500 已在 planned-endTolerance(1798500) 内、首样本在起始容差内、间隔/心跳正常，
  // 但最后-首=1798000 < 1800000，必须因跨度不足失败，不能以尾容差代替完整计划跨度。
  const shortOffsets = [];
  for (let t = 1500; t <= 1799500; t += 1000) shortOffsets.push(t);
  const gaps = new Array(shortOffsets.length - 1).fill(1000);
  const short = evaluateW13ObservationCoverage({
    plannedDurationMs, effectiveOffsetsMs: shortOffsets, numericCpuSampleCount: shortOffsets.length,
    heartbeatGapsMs: gaps, heartbeatCount: shortOffsets.length,
    startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000
  });
  assert.equal(short.firstOffsetMs, 1500);
  assert.equal(short.lastOffsetMs, 1799500);
  assert.equal(short.spanMs, 1798000);
  assert.equal(short.spanSatisfied, false);
  assert.equal(short.requiredSpanMs, plannedDurationMs);
  assert.equal(short.coverageSatisfied, false);
  assert.equal(short.effectiveCoverageSatisfied, false);
  assert.deepEqual(short.reasons, ['effective-span-insufficient'], '不得因其他条件放宽而误过，也不应误报已满足的断档/心跳/容差');
  // 尾部继续轮转补足跨度（最后 1801500 - 首 1500 = 1800000ms）后通过，其余判据仍保持
  const full = evaluateW13ObservationCoverage({
    plannedDurationMs, effectiveOffsetsMs: shortOffsets.concat([1801500]), numericCpuSampleCount: shortOffsets.length + 1,
    heartbeatGapsMs: gaps.concat([1000]), heartbeatCount: shortOffsets.length + 1,
    startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000
  });
  assert.equal(full.spanMs, 1800000);
  assert.equal(full.spanSatisfied, true);
  assert.equal(full.coverageSatisfied, true, JSON.stringify(full.reasons));
  assert.equal(full.heartbeatSatisfied, true);
  // 跨度不足且中段断档/心跳断档仍同时判失败（不削弱其余判据）
  const shortWithGap = shortOffsets.filter((x) => !(x > 500000 && x < 600000));
  const both = evaluateW13ObservationCoverage({
    plannedDurationMs, effectiveOffsetsMs: shortWithGap, numericCpuSampleCount: shortWithGap.length,
    heartbeatGapsMs: [1000, 4000, 1000], heartbeatCount: 4,
    startToleranceMs: 1500, endToleranceMs: 1500, maxInterSampleGapMs: 5000, maxHeartbeatGapMs: 3000
  });
  assert.equal(both.reasons.includes('effective-span-insufficient'), true);
  assert.equal(both.reasons.includes('inter-sample-gap-exceeded'), true);
  assert.equal(both.reasons.includes('heartbeat-gap-exceeded'), true);
});

test('W13 新生后代完整采样窗口 CPU 归属：完整遍历/同域时钟确认、未确认 partial 低估与缺测不重复累计', async () => {
  const h = makeHarness();
  h.center.budgets = { cpuPct: 80, rssMB: 512, threads: 128 };
  function makeResult(procs, extra = {}) {
    return Object.assign({
      ok: true, source: 'fake-proc', platform: 'test-platform', method: 'fake-method', logicalCpus: 4,
      callerPid: process.pid, helperPid: null, processes: procs, missingRoots: [], errors: [], errorsTruncated: false, helper: null
    }, extra);
  }
  function clockMeta(startTicks, endTicks) {
    return { source: 'mach_absolute_time', unit: 'ticks', startTicks: String(startTicks), endTicks: String(endTicks), timebaseNumer: 1, timebaseDenom: 1, verified: true };
  }
  // A) 上一轮完整遍历（无采样时钟也可审慎确认）+ 新后代按完整窗口计入首次累计，后续只按已见进程增量
  const tA = makeTask(601, 'R');
  h.center.beginTask(tA);
  h.center.registerRootChild(tA.id, rootStub(9101), 'w07-target');
  let procsA = [proc(9101, process.pid, '1000', 100, 10, 1, 100, 0)];
  h.provider.handler = async () => makeResult(procsA);
  h.clock.advance(500);
  let recA = await h.center.sampleTaskNow(tA.id);
  assert.equal(recA.samples[0].quality, 'partial');
  assert.equal(recA.samples[0].missingReason, 'cpu-baseline');
  assert.equal(recA.samples[0].cpuPct, null);
  procsA = [
    proc(9101, process.pid, '1000', 150, 10, 1, 110, 0),
    proc(9102, 9101, '2000', 300, 5, 1, 50, 0)
  ];
  h.clock.advance(500);
  recA = await h.center.sampleTaskNow(tA.id);
  let sA = recA.samples[1];
  // 已见 root 增量 50ms/500ms/4核=2.5%；新后代完整累计 300ms/完整窗口500ms/4核=15% => 17.5%
  assert.equal(sA.quality, 'ok', JSON.stringify(sA));
  assert.equal(sA.cpuPct, 17.5, '新后代首次累计 CPU 必须按完整采样窗口计入树占比，不得只算已见父进程 2.5%');
  assert.equal(sA.cpuTimeMs, 450, '任务累计 CPU 只加增量/首次累计一次');
  assert.equal(sA.processCount, 2);
  procsA = [
    proc(9101, process.pid, '1000', 200, 10, 1, 120, 0),
    proc(9102, 9101, '2000', 400, 5, 1, 60, 0)
  ];
  h.clock.advance(500);
  recA = await h.center.sampleTaskNow(tA.id);
  sA = recA.samples[2];
  // 两进程均已是已见：root 50/500/4=2.5%，child 100/500/4=5%，不重复计入 child 累计 400ms
  assert.equal(sA.cpuPct, 7.5);
  assert.equal(sA.cpuTimeMs, 600);
  h.center.finishTask(finishTask(tA));

  // B) 上一轮不完整但有同域已验证 mach_absolute_time/startToken 时钟：新后代出生晚于上一采样结束，仍可确认并按窗口计入
  const tB = makeTask(602, 'H');
  h.center.beginTask(tB);
  h.center.registerRootChild(tB.id, rootStub(9201), 'w07-target');
  h.provider.handler = async () => makeResult(
    [proc(9201, process.pid, '5000000000', 100, 10, 1, 0, 0)],
    { errors: ['child-parent-mismatch'], errorsTruncated: false, sampleClock: clockMeta(10000000000, 10002000000) }
  );
  h.clock.advance(500);
  let recB = await h.center.sampleTaskNow(tB.id);
  assert.equal(recB.samples[0].quality, 'partial');
  assert.equal(recB.samples[0].missingReason, 'partial-sampler-errors');
  h.provider.handler = async () => makeResult(
    [
      proc(9201, process.pid, '5000000000', 120, 10, 1, 0, 0),
      proc(9202, 9201, '10003000000', 200, 5, 1, 0, 0)
    ],
    { sampleClock: clockMeta(10005000000, 10006000000) }
  );
  h.clock.advance(500);
  recB = await h.center.sampleTaskNow(tB.id);
  const sB = recB.samples[1];
  // root 20/500/4=1%；新后代经同域时钟确认在上一采样结束之后创建：200/500/4=10% => 11%
  assert.equal(sB.quality, 'ok', JSON.stringify(sB));
  assert.equal(sB.cpuPct, 11);
  assert.equal(sB.cpuTimeMs, 320);
  h.center.finishTask(finishTask(tB));

  // C) 同域时钟显示新后代出生在上一采样结束之前（即使上一轮完整遍历也不得回退推断）：
  //    标 partial/low-under 明示低估，仅计已见 root 1%（不把新后代或监督/父进程 CPU 当整树 CPU）；后续该 PID 成已见按真实增量
  const tC = makeTask(603, 'R');
  h.center.beginTask(tC);
  h.center.registerRootChild(tC.id, rootStub(9301), 'w07-target');
  h.provider.handler = async () => makeResult(
    [proc(9301, process.pid, '10000000', 100, 10, 1, 0, 0)],
    { sampleClock: clockMeta(20000000, 20000100) }
  );
  h.clock.advance(500);
  await h.center.sampleTaskNow(tC.id);
  h.provider.handler = async () => makeResult(
    [
      proc(9301, process.pid, '10000000', 120, 10, 1, 0, 0),
      proc(9302, 9301, '20000100', 300, 5, 1, 0, 0)
    ],
    { sampleClock: clockMeta(20000200, 20000300) }
  );
  h.clock.advance(500);
  let recC = await h.center.sampleTaskNow(tC.id);
  let sC = recC.samples[1];
  assert.equal(sC.quality, 'partial');
  assert.equal(sC.missingReason, 'new-descendant-unverified');
  assert.equal(sC.cpuPct, 1, '无法确认在上一有效采样点后新创建的后代不得计入首次累计；不得以父/监督进程 CPU 冒充整树 CPU');
  assert.equal(sC.cpuTimeMs, 420, '累计 CPU 仍只计观测到的累计值一次');
  assert.equal(sC.processCount, 2);
  h.provider.handler = async () => makeResult(
    [
      proc(9301, process.pid, '10000000', 120, 10, 1, 0, 0),
      proc(9302, 9301, '20000100', 400, 5, 1, 0, 0)
    ],
    { sampleClock: clockMeta(20000500, 20000600) }
  );
  h.clock.advance(500);
  recC = await h.center.sampleTaskNow(tC.id);
  sC = recC.samples[2];
  assert.equal(sC.quality, 'ok');
  assert.equal(sC.cpuPct, 5, '上一样本已见该 PID 后按自身间隔取增量 100/500/4=5%，不重复累计');
  assert.equal(sC.cpuTimeMs, 520);
  h.center.finishTask(finishTask(tC));

  // D) 上一轮完整但新根不在上一轮已请求/包含根集合：无时钟时不能以完整遍历推断其为新后代 => partial 低估
  const tD = makeTask(604, 'A');
  h.center.beginTask(tD);
  h.center.registerRootChild(tD.id, rootStub(9401), 'w07-target');
  h.provider.handler = async () => makeResult([proc(9401, process.pid, '1000', 100, 10, 1, 0, 0)]);
  h.clock.advance(500);
  await h.center.sampleTaskNow(tD.id);
  h.center.registerRootChild(tD.id, rootStub(9402), 'w07-target');
  h.provider.handler = async () => makeResult([
    proc(9401, process.pid, '1000', 120, 10, 1, 0, 0),
    proc(9402, process.pid, '3000', 300, 5, 1, 0, 0)
  ]);
  h.clock.advance(500);
  const recD = await h.center.sampleTaskNow(tD.id);
  const sD = recD.samples[1];
  assert.equal(sD.quality, 'partial');
  assert.equal(sD.missingReason, 'new-descendant-unverified');
  assert.equal(sD.cpuPct, 1, '仅已见 root 20/500/4=1%；新根未被上一轮根集合覆盖不得误计 15%');
  h.center.finishTask(finishTask(tD));

  // E) 缺测样本不推进有效窗口也不重复累计；新后代在缺测后出现且上一有效采样完整，按完整有效窗口（含缺测间隔）计一次
  const tE = makeTask(605, 'H');
  h.center.beginTask(tE);
  h.center.registerRootChild(tE.id, rootStub(9501), 'w07-target');
  h.provider.handler = async () => makeResult([proc(9501, process.pid, '1000', 100, 10, 1, 0, 0)]);
  h.clock.advance(500);
  await h.center.sampleTaskNow(tE.id);
  h.provider.handler = async () => ({ ok: false, error: 'sampler-error' });
  h.clock.advance(500);
  await h.center.sampleTaskNow(tE.id);
  h.provider.handler = async () => makeResult([
    proc(9501, process.pid, '1000', 200, 10, 1, 0, 0),
    proc(9502, 9501, '2000', 400, 5, 1, 0, 0)
  ]);
  h.clock.advance(500);
  const recE = await h.center.sampleTaskNow(tE.id);
  const sE = recE.samples[2];
  // 完整有效窗口 = 距上一有效样本 1000ms（跨过缺测点）；root 增量100/1000/4=2.5% + 新后代400/1000/4=10% = 12.5%
  assert.equal(sE.quality, 'ok', JSON.stringify(sE));
  assert.equal(sE.cpuPct, 12.5);
  assert.equal(sE.cpuTimeMs, 600);
  assert.equal(recE.samples[1].quality, 'missing');
  assert.equal(recE.samples[1].cpuPct, null);
  h.center.finishTask(finishTask(tE));

  // F) 畸形/未知字段 sampleClock 必须被 JS 接收端拒绝为 invalid-owned-result，不用坏时钟推断新后代
  const tF = makeTask(606, 'R');
  h.center.beginTask(tF);
  h.center.registerRootChild(tF.id, rootStub(9601), 'w07-target');
  h.provider.handler = async () => makeResult(
    [proc(9601, process.pid, '1000', 100, 10, 1, 0, 0)],
    { sampleClock: { source: 'mach_absolute_time', unit: 'ticks', startTicks: '10', endTicks: '20', timebaseNumer: 1, timebaseDenom: 1, verified: true, extra: 'bad' } }
  );
  h.clock.advance(500);
  const recF = await h.center.sampleTaskNow(tF.id);
  assert.equal(recF.samples[0].quality, 'missing');
  assert.equal(recF.samples[0].missingReason, 'invalid-owned-result');
  assert.equal(recF.samples[0].cpuPct, null);
  h.center.finishTask(finishTask(tF));
  await h.center.shutdown();
});
