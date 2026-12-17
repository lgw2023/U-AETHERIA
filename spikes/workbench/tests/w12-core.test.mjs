import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import crypto from 'node:crypto';
import {
  W12Engine, W12Error, validateActionRequest, safeW12Text, buildW12Snapshot,
  verifyW12Snapshot, renderW12SnapshotMarkdown, W12_STATE_FORMAT, W12_SNAPSHOT_FORMAT
} from '../tools/w12-core.mjs';
import { createW12Server, W12_WORKBENCH_ROOT, W12_EVIDENCE_ROOT } from '../tools/w12-server.mjs';
import { assertSchemaInvalid, assertSchemaValid } from './w11-schema-validator.mjs';
import { runBoundedProcess, buildMinimalEnv } from '../tools/w11-process.mjs';
import { mapW07LineToW12Result, createW11JsonlProcessor, runW12Task } from '../tools/w12-runner.mjs';
import { verifyTaskEvidenceOwnership, W12EvidenceError } from '../tools/w12-evidence.mjs';

const WORKBENCH_ROOT = W12_WORKBENCH_ROOT;

function tick(ms = 0) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function waitFor(fn, timeoutMs = 2000, label = 'condition') {
  const start = Date.now();
  for (;;) {
    const value = await fn();
    if (value) return value;
    if (Date.now() - start > timeoutMs) throw new Error('等待超时：' + label);
    await tick(5);
  }
}

const PASS_RESULT = Object.freeze({
  state: 'completed', outcome: 'passed', exitCode: 0, signal: null,
  diagnosis: '受控桩任务完成', reasonCodes: [], advice: '桩建议', impact: '桩影响', engineering: {}
});
const CANCELED_RESULT = Object.freeze({
  state: 'canceled', outcome: 'canceled', exitCode: 143, signal: 'SIGTERM',
  diagnosis: '受控桩取消', reasonCodes: ['canceled-task'], advice: '可重试', impact: '未完成', engineering: {}
});

function makeControlledRunner() {
  const active = new Map();
  const started = [];
  const aborted = [];
  const runner = (task, ctx) => new Promise((resolve) => {
    started.push(task.id);
    if (ctx.signal.aborted) {
      aborted.push(task.id);
      resolve(Object.assign({}, CANCELED_RESULT));
      return;
    }
    const entry = { task, ctx, resolve };
    active.set(task.id, entry);
    ctx.signal.addEventListener('abort', () => {
      if (!active.has(task.id)) return;
      active.delete(task.id);
      aborted.push(task.id);
      resolve(Object.assign({}, CANCELED_RESULT));
    }, { once: true });
  });
  return {
    runner, active, started, aborted,
    finish(id, result = PASS_RESULT) {
      const entry = active.get(id);
      if (!entry) throw new Error('没有活动任务：' + id);
      active.delete(id);
      entry.resolve(Object.assign({}, result));
    },
    abort(id) {
      const entry = active.get(id);
      if (!entry) throw new Error('没有活动任务：' + id);
      entry.ctx.signal.dispatchEvent(new Event('abort'));
    }
  };
}

function countActive(engine) { return engine.active.size; }

test('W12 核心：预定义动作校验、脱敏文本与快照指纹回读/篡改拒绝', () => {
  assert.deepEqual(validateActionRequest({ action: 'run-line', line: 'A' }), { action: 'run-line', line: 'A' });
  assert.deepEqual(validateActionRequest({ action: 'run-patrol' }), { action: 'run-patrol' });
  assert.deepEqual(validateActionRequest({ action: 'run-w11-full' }), { action: 'run-w11-full' });
  const sid = 'w12t-0123456789abcdef';
  assert.deepEqual(validateActionRequest({ action: 'w11-verify', sourceTaskId: sid }), { action: 'w11-verify', sourceTaskId: sid });
  for (const bad of [
    null, [], 'run-line', {}, { action: 'run-command' }, { action: 'run-line', line: 'V' },
    { action: 'run-line', line: 'T' }, { action: 'run-line', line: 'D' }, { action: 'run-line', line: 'W' },
    { action: 'run-line', line: 'A', command: 'id' }, { action: 'run-patrol', path: '/tmp/x' },
    { action: 'w11-verify' }, { action: 'w11-verify', sourceTaskId: '../evidence/x' },
    { action: 'w11-resume', sourceTaskId: 'w12t-short' }
  ]) {
    assert.throws(() => validateActionRequest(bad), (error) => error instanceof W12Error && error.httpStatus === 400, JSON.stringify(bad));
  }
  assert.equal(safeW12Text('<script>alert(1)</script>  \u0000 文本', 16).includes('<'), false);
  assert.equal(safeW12Text('abc', 2).length, 2);

  const engine = new W12Engine({
    runner: async () => PASS_RESULT,
    persistRoot: null,
    artifactParentReal: '/tmp/configured-parent-not-used',
    limits: { rateLimit: { maxSubmissions: 100, windowMs: 1000 } }
  });
  const task = engine.submitAction({ action: 'run-line', line: 'A' });
  return waitFor(() => {
    const t = engine.getTask(task.id);
    return t && t.state === 'completed' ? t : null;
  }).then(async (done) => {
    const snap = engine.getSnapshot(done.id);
    assert.equal(snap.format, W12_SNAPSHOT_FORMAT);
    assert.equal(snap.syntheticDemo, false);
    assert.equal(snap.task.id, done.id);
    assert.equal(verifyW12Snapshot(snap).ok, true);
    assertSchemaValid('w12-snapshot-v1.schema.json', snap, 'W12 core snapshot');
    const md = renderW12SnapshotMarkdown(snap);
    assert.match(md, new RegExp(done.id));
    assert.match(md, /W12 任务脱敏快照/);

    const tampered = JSON.parse(JSON.stringify(snap));
    tampered.task.diagnosis = '被篡改诊断';
    const bad = verifyW12Snapshot(tampered);
    assert.equal(bad.ok, false);
    assert.match(bad.error, /指纹/);
    assert.equal(renderW12SnapshotMarkdown(tampered), null);

    const extraTop = JSON.parse(JSON.stringify(snap));
    extraTop.unexpected = true;
    assert.equal(verifyW12Snapshot(extraTop).ok, false);
    const extraTask = JSON.parse(JSON.stringify(snap));
    extraTask.task.unexpected = true;
    assertSchemaInvalid('w12-snapshot-v1.schema.json', extraTask, 'W12 snapshot extra task field');
    const demo = JSON.parse(JSON.stringify(snap));
    demo.syntheticDemo = true;
    assert.equal(verifyW12Snapshot(demo).ok, false);
    assertSchemaInvalid('w12-snapshot-v1.schema.json', demo, 'W12 snapshot demo flag rejected');
    await engine.shutdown('test-end');
  });
});

test('W12 单线映射：复用 W07 真实解析口径，零测试/跳过/不完整/失败（含退出 0）不得显示成功，资源可用/缺测均显式', () => {
  const baseLine = {
    status: 'passed', cause: 'none', exitCode: 0, durationMs: 60.5,
    tests: { total: 4, passed: 4, failed: 0, skipped: 0 },
    testRecords: [
      { id: 'H-ASSET-01', status: 'passed' }, { id: 'H-ASSET-02', status: 'passed' },
      { id: 'H-ASSET-03', status: 'passed' }, { id: 'H-ASSET-04', status: 'passed' }
    ],
    gaps: [{ code: 'scope-limited' }],
    resource: {
      available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
      rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 10,
      summary: { cpuAvgPct: 8.25, memoryPeakMB: 53.5, cpuTimeMs: 40 }, samples: []
    }
  };
  const passed = mapW07LineToW12Result({ line: 'H' }, baseLine);
  assert.equal(passed.state, 'completed');
  assert.equal(passed.outcome, 'passed');
  assert.equal(passed.exitCode, 0);
  assert.match(passed.diagnosis, /H 线小型套件执行通过/);
  assert.equal(passed.engineering.testsTotal, 4);
  assert.equal(passed.engineering.testsPassed, 4);
  assert.equal(passed.resource.measurementTiming, 'post-run-summary');
  assert.equal(passed.resource.cpuAvailable, true);
  assert.equal(passed.resource.memoryAvailable, true);
  assert.equal(passed.resource.cpuAvgPct, 8.25);
  assert.equal(passed.resource.memoryPeakMB, 53.5);
  assert.equal(passed.resource.logicalCpus, 10);
  assert.match(passed.resource.cpuBasis, /task|任务后|非实时/);
  assert.equal(passed.lineSummaries[0].line, 'H');
  assert.equal(passed.lineSummaries[0].testsTotal, 4);
  assert.equal(passed.lineSummaries[0].cpuAvgPct, 8.25);
  assert.equal(passed.lineSummaries[0].memoryPeakMB, 53.5);

  const noTests = mapW07LineToW12Result({ line: 'H' }, Object.assign({}, baseLine, {
    status: 'no-tests', cause: 'no-tests', exitCode: 0, tests: { total: 0, passed: 0, failed: 0, skipped: 0 }, testRecords: []
  }));
  assert.equal(noTests.outcome, 'insufficient');
  assert.equal(noTests.reasonCodes.includes('w07-no-tests'), true);
  assert.match(noTests.diagnosis, /退出码 0 也不显示为成功/);
  assert.equal(noTests.lineSummaries[0].testsTotal, 0);

  const skippedAll = mapW07LineToW12Result({ line: 'H' }, Object.assign({}, baseLine, {
    status: 'skipped', cause: 'skipped-only', exitCode: 0, tests: { total: 2, passed: 0, failed: 0, skipped: 2 }
  }));
  assert.equal(skippedAll.outcome, 'insufficient');
  assert.equal(skippedAll.reasonCodes.includes('w07-skipped-only'), true);

  const passedWithSkip = mapW07LineToW12Result({ line: 'H' }, Object.assign({}, baseLine, {
    status: 'passed', cause: 'none', exitCode: 0, tests: { total: 4, passed: 3, failed: 0, skipped: 1 }
  }));
  assert.equal(passedWithSkip.outcome, 'insufficient');
  assert.equal(passedWithSkip.reasonCodes.includes('w07-skipped-tests'), true);
  assert.equal(passedWithSkip.lineSummaries[0].testsSkipped, 1);

  const incomplete = mapW07LineToW12Result({ line: 'H' }, Object.assign({}, baseLine, {
    status: 'incomplete', cause: 'output-incomplete', exitCode: 0,
    gaps: [{ code: 'output-incomplete', text: '缺输出' }]
  }));
  assert.equal(incomplete.outcome, 'insufficient');
  assert.equal(incomplete.reasonCodes.includes('w07-incomplete'), true);
  assert.notEqual(incomplete.outcome, 'passed');

  const failedEvenExit0 = mapW07LineToW12Result({ line: 'A' }, {
    status: 'failed', cause: 'test-failed', exitCode: 0, durationMs: 20,
    tests: { total: 3, passed: 1, failed: 2, skipped: 0 },
    testRecords: [{ id: 'A-CORE-01', status: 'passed' }, { id: 'A-CORE-02', status: 'failed' }, { id: 'A-CORE-03', status: 'failed' }],
    gaps: [], resource: { available: false, reason: 'rusage-missing' }
  });
  assert.equal(failedEvenExit0.outcome, 'check-failed');
  assert.equal(failedEvenExit0.exitCode, 0);
  assert.match(failedEvenExit0.diagnosis, /A-CORE-02,A-CORE-03/);
  assert.equal(failedEvenExit0.lineSummaries[0].failedTests, 'A-CORE-02,A-CORE-03');
  assert.equal(failedEvenExit0.resource.cpuAvailable, false);
  assert.equal(failedEvenExit0.resource.memoryAvailable, false);
  assert.match(failedEvenExit0.resource.cpuBasis, /未采集|缺测|rusage-missing/);
  assert.match(failedEvenExit0.resource.note, /不补零|缺测/);

  const notRun = mapW07LineToW12Result({ line: 'R' }, {
    status: 'not-run', cause: 'target-missing', exitCode: null, durationMs: 0,
    tests: { total: 0, passed: 0, failed: 0, skipped: 0 }, testRecords: [],
    gaps: [{ code: 'target-missing' }], resource: { available: false, reason: 'target-missing' }
  });
  assert.equal(notRun.outcome, 'insufficient');
  assert.equal(notRun.reasonCodes.includes('w07-target-missing'), true);

  const timeout = mapW07LineToW12Result({ line: 'R' }, {
    status: 'incomplete', cause: 'timeout', exitCode: null, durationMs: 90000,
    tests: { total: 6, passed: 0, failed: 0, skipped: 0 }, testRecords: [],
    gaps: [{ code: 'timeout' }], resource: { available: false, reason: 'timeout' }
  });
  assert.equal(timeout.state, 'timed-out');
  assert.equal(timeout.outcome, 'timed-out');
});

test('W12 阶段/逐线摘要与资源合并：引擎实时 stage/liveStage、事件字段与快照 Schema/Markdown 同步', async () => {
  const lineSummaries = [
    { line: 'A', source: 'w07-profile', status: 'passed', cause: 'none', testsTotal: 11, testsPassed: 11, testsFailed: 0, testsSkipped: 0,
      durationMs: 44, exitCode: 0, failedTests: null, gaps: 'scope-limited', resourceAvailable: true, cpuAvgPct: 6.68, memoryPeakMB: 28.41,
      cpuTimeMs: 30, logicalCpus: 10, cpuBasis: 'logical-cpu-capacity-share', rssUnit: 'MB', resourceScope: 'target-command-process-tree',
      resourceMethod: 'w07-target-rusage-summary', warnings: 0, failures: 0, w09Alerts: null, w10Findings: null, note: 'W07 测试解析与任务后汇总' },
    { line: 'iOS', source: 'w07-profile', status: 'passed', cause: 'none', testsTotal: 14, testsPassed: 14, testsFailed: 0, testsSkipped: 0,
      durationMs: 177, exitCode: 0, failedTests: null, gaps: 'scope-limited', resourceAvailable: true, cpuAvgPct: 8.47, memoryPeakMB: 58.26,
      cpuTimeMs: 150, logicalCpus: 10, cpuBasis: 'logical-cpu-capacity-share', rssUnit: 'MB', resourceScope: 'target-command-process-tree',
      resourceMethod: 'w07-target-rusage-summary', warnings: 1, failures: 0, w09Alerts: 'slowdown:persistentx1', w10Findings: 'W09-SLOWDOWN:blocker', note: '已校验报告逐线汇总' }
  ];
  let finish;
  const engine = new W12Engine({
    runner: (task, ctx) => new Promise((resolve) => {
      ctx.emit({ type: 'task-stage', stage: 'local-checks', label: '项目本地检查', status: 'running', message: '阶段开始' });
      finish = () => {
        ctx.emit({ type: 'task-stage', stage: 'local-checks', label: '项目本地检查', status: 'passed', exitCode: 0, durationMs: 1234, message: '阶段结束' });
        resolve({
          state: 'completed', outcome: 'check-failed', exitCode: 2, signal: null,
          diagnosis: 'W09 真实多线巡检：确认性能回归 1 项（线别 iOS，退出码 2）',
          reasonCodes: ['w09-confirmed-regression'], advice: '查看逐线摘要', impact: '不授予合并',
          engineering: { patrolMode: 'real', decision: null },
          lineSummaries,
          reportSummary: { source: 'w09-validated-daily-report', validated: true, day: '2026-12-17', alertsTotal: 1, followUpCount: 1,
            failureAlerts: 0, warningAlerts: 1, confirmedRegressions: 1, notes: '来自 W09 实际日报回读校验' },
          resource: {
            basis: '耗时口径：W12 墙钟；CPU/内存：各线任务后汇总', measurementTiming: 'mixed-supervision-and-post-run-summary',
            cpuAvailable: true, cpuBasis: '各线 rusage 任务后汇总（非实时）', memoryAvailable: true, memoryBasis: '各线 rusage 任务后汇总（非实时）',
            rssUnit: 'MB', resourceScope: 'per-line', resourceMethod: 'w07-target-rusage-summary',
            note: '非实时采样；缺测不补零'
          }
        });
      };
    }),
    persistRoot: null, artifactParentReal: 'configured',
    limits: { maxConcurrency: 1, rateLimit: { maxSubmissions: 100, windowMs: 1000 } }
  });
  const created = engine.submitAction({ action: 'run-w11-full' });
  await waitFor(() => engine.getTask(created.id).state === 'running' && typeof finish === 'function');
  const live = engine.getTask(created.id);
  assert.equal(live.stages.length, 5);
  const runningStage = live.stages.find((s) => s.id === 'local-checks');
  assert.equal(runningStage.status, 'running');
  assert.equal(typeof runningStage.startedAt, 'string');
  assert.equal(live.liveStage.id, 'local-checks');
  assert.equal(live.liveStage.status, 'running');
  assert.equal(live.liveStage.label, '项目本地检查');
  assert.equal(live.liveStage.dependsOn.length, 0);
  assert.equal(live.events.some((ev) => ev.type === 'task-stage' && ev.status === 'running' && ev.stage === 'local-checks' && ev.label === '项目本地检查'), true);
  assert.equal(live.stages.find((s) => s.id === 'gate').status, 'pending');
  finish();
  const done = await waitFor(() => { const t = engine.getTask(created.id); return t.state === 'completed' ? t : null; });
  assert.equal(done.stages.find((s) => s.id === 'local-checks').status, 'passed');
  assert.equal(done.stages.find((s) => s.id === 'local-checks').durationMs, 1234);
  assert.equal(done.liveStage.id, 'local-checks');
  assert.equal(done.liveStage.status, 'passed');
  assert.equal(done.liveStage.durationMs, 1234);
  assert.equal(done.lineSummaries.length, 2);
  assert.equal(done.lineSummaries[0].line, 'A');
  assert.equal(done.lineSummaries[1].warnings, 1);
  assert.equal(done.reportSummary.source, 'w09-validated-daily-report');
  assert.equal(done.resource.cpuAvailable, true);
  assert.equal(done.resource.cpuAvgPct, null);
  assert.equal(done.resource.measurementTiming, 'mixed-supervision-and-post-run-summary');
  const snap = engine.getSnapshot(done.id);
  assert.equal(verifyW12Snapshot(snap).ok, true);
  assertSchemaValid('w12-snapshot-v1.schema.json', snap, 'multi-line resource snapshot');
  const md = renderW12SnapshotMarkdown(snap);
  assert.match(md, /逐线测试\/资源\/告警缺口摘要/);
  assert.match(md, /任务后汇总/);
  assert.match(md, /iOS/);
  assert.match(md, /58\.26/);
  assert.match(md, /已校验报告摘要/);
  await engine.shutdown('test-stage');
});

test('W12 W11 进程逐行增量解析：拆包/超限/不重复事件，不暴露原始输出', async () => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'w12-lines-'));
  try {
    const script = [
      'const out = process.stdout;',
      'out.write("{\\"seq\\":1,\\"type\\":\\"task-started\\",\\"taskId\\":\\"local-checks\\",\\"attempt\\":1");',
      'setTimeout(() => out.write(",\\"status\\":\\"running\\"}\\n"), 20);',
      'setTimeout(() => out.write("{\\"seq\\":2,\\"pad\\":\\"" + "x".repeat(2000) + "\\"}\\n"), 40);',
      'setTimeout(() => out.write("{\\"seq\\":3,\\"type\\":\\"task-finished\\",\\"taskId\\":\\"gate\\",\\"status\\":\\"blocked\\",\\"exitCode\\":20,\\"durationMs\\":15}\\r\\n"), 65);',
      'setTimeout(() => out.write("{\\"format\\":\\"u-aetheria-w11-final\\",\\"type\\":\\"w11-final\\",\\"runId\\":\\"w11-test-final-1\\"}\\n"), 80);'
    ].join('\n');
    const lines = [];
    const res = await runBoundedProcess({
      command: process.execPath, args: ['-e', script], cwd: WORKSPACE_TEST_CWD(), env: buildMinimalEnv(tmp),
      timeoutMs: 5000, maxLineBytes: 1024, onStdoutLine: (line) => lines.push(line)
    });
    assert.equal(res.exitCode, 0);
    assert.equal(lines.length, 3, '超长行应被丢弃且不得拆出伪事件/重复行：' + lines.length);
    assert.equal(lines[0].includes('local-checks'), true);
    assert.equal(lines[1].includes('"seq":3'), true);
    assert.equal(lines[2].startsWith('{"format":"u-aetheria-w11-final"'), true);
    const processor = createW11JsonlProcessor();
    const seen = [];
    const p2 = createW11JsonlProcessor({ onEvent: (ev) => seen.push(ev) });
    const evLine1 = '{"runId":"w11-run-1","seq":1,"type":"task-started","taskId":"local-checks","attempt":1,"status":"running","exitCode":null,"durationMs":null}';
    const evLine2 = '{"runId":"w11-run-1","seq":2,"type":"task-finished","taskId":"local-checks","attempt":1,"status":"check-failed","exitCode":1,"durationMs":1886,"reason":"local-checks-failed"}';
    processor.handleLine(evLine1); processor.handleLine(evLine1); processor.handleLine('not-json'); processor.handleLine('{"runId":"w11-run-1","seq":2,"type":"task-finished","taskId":"local-checks","attempt":1,"status":"check-failed","exitCode":1,"durationMs":1886}');
    p2.handleLine(evLine1); p2.handleLine(evLine1); p2.handleLine(evLine2); p2.handleLine('{"format":"u-aetheria-w11-final","type":"w11-final","runId":"w11-run-1"}');
    assert.equal(processor.getEvents().length, 2, '重复 seq 事件不重复记录');
    assert.equal(seen.length, 2, '重复 seq 事件不重复回调');
    assert.equal(processor.getFinal(), null);
    assert.equal(p2.getFinal().runId, 'w11-run-1');
    assert.equal(p2.getEvents().length, 2);
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
});

function WORKSPACE_TEST_CWD() { return W12_WORKBENCH_ROOT; }

test('W12 证据归属安全：回执归属字段不匹配、父目录符号链接与异任务产物路径均拒绝（拒绝信息脱敏）', async () => {
  const receiptSource = path.join(W12_WORKBENCH_ROOT, 'evidence', 'w11-receipt.redacted.json');
  const receipt = JSON.parse(fs.readFileSync(receiptSource, 'utf8'));
  const tmpEvidence = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'w12-evidence-')));
  const taskId = 'w12t-0123456789abcdef';
  const baseName = 'w12-' + taskId + '-w11';
  const baseRel = 'evidence/' + baseName;
  const receiptRel = baseRel + '/w11-receipt.redacted.json';
  const absDir = path.join(tmpEvidence, baseName);
  fs.mkdirSync(absDir, { mode: 0o700 });
  fs.copyFileSync(receiptSource, path.join(absDir, 'w11-receipt.redacted.json'));
  const task = {
    id: taskId, action: 'run-w11-full',
    source: { runner: 'w11-pipeline', evidenceDirs: [baseRel] },
    artifacts: { w11EvidenceDir: baseRel, w11Receipt: receiptRel },
    engineering: { receiptRunId: receipt.runId, receiptFingerprint: receipt.receiptFingerprint }
  };
  try {
    const ok = verifyTaskEvidenceOwnership(task, tmpEvidence, { requireReceipt: true });
    assert.equal(ok.receipt.runId, receipt.runId);
    // 异任务回执归属字段不一致：即使文件本身是有效 W11 回执也拒绝
    const mismatch = JSON.parse(JSON.stringify(task));
    mismatch.engineering.receiptRunId = 'w11-foreign-run-0001';
    assert.throws(() => verifyTaskEvidenceOwnership(mismatch, tmpEvidence, { requireReceipt: true }), (error) => error instanceof W12EvidenceError && error.code === 'evidence-ownership-rejected');
    // 异任务证据目录路径引用：拒绝
    const foreignPath = JSON.parse(JSON.stringify(task));
    foreignPath.source.evidenceDirs = ['evidence/w12-w12t-ffffffffffffffff-w11'];
    assert.throws(() => verifyTaskEvidenceOwnership(foreignPath, tmpEvidence, { requireReceipt: true }), (error) => error instanceof W12EvidenceError && error.code === 'evidence-ownership-rejected');
    // 证据目录被符号链接替换：逐段 lstat 拒绝且错误信息不含路径
    const realDir = path.join(tmpEvidence, 'w12-symlink-sentinel-target');
    fs.renameSync(absDir, realDir);
    fs.symlinkSync(realDir, absDir);
    assert.throws(() => verifyTaskEvidenceOwnership(task, tmpEvidence, { requireReceipt: true }), (error) => {
      return error instanceof W12EvidenceError && (error.code === 'evidence-integrity-rejected' || error.code === 'evidence-ownership-rejected') &&
        !error.safeMessage.includes('sentinel') && !error.safeMessage.includes(tmpEvidence);
    });
    // 父目录符号链接（上级目录为链接）同样拒绝
    fs.unlinkSync(absDir);
    const altRoot = path.join(tmpEvidence, 'alt-root');
    fs.mkdirSync(altRoot);
    fs.renameSync(realDir, path.join(altRoot, baseName));
    fs.symlinkSync(altRoot, path.join(tmpEvidence, 'w12-parentlink-sentinel'));
    assert.throws(() => verifyTaskEvidenceOwnership(task, path.join(tmpEvidence, 'w12-parentlink-sentinel'), { requireReceipt: true }), (error) => error instanceof W12EvidenceError);
  } finally {
    try { fs.rmSync(tmpEvidence, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
  // 恢复/回读执行器在 spawn W11 前同样拒绝符号链接/异任务来源，且不创建新证据目录
  const sourceId = 'w12t-' + crypto.randomBytes(8).toString('hex');
  const resumeId = 'w12t-' + crypto.randomBytes(8).toString('hex');
  const verifyId = 'w12t-' + crypto.randomBytes(8).toString('hex');
  const sentinelTarget = 'w12-symlink-sentinel-' + crypto.randomBytes(4).toString('hex');
  const sourceDirRel = 'evidence/w12-' + sourceId + '-w11';
  const sourceDirAbs = path.join(W12_EVIDENCE_ROOT, 'w12-' + sourceId + '-w11');
  const sentinelAbs = path.join(W12_EVIDENCE_ROOT, sentinelTarget);
  const outResumeAbs = path.join(W12_EVIDENCE_ROOT, 'w12-' + resumeId + '-w11');
  const outVerifyAbs = path.join(W12_EVIDENCE_ROOT, 'w12-' + verifyId + '-w11');
  const sourceTask = {
    id: sourceId, action: 'run-w11-full', line: null,
    artifacts: { w11EvidenceDir: sourceDirRel, w11Receipt: sourceDirRel + '/w11-receipt.redacted.json' },
    source: { runner: 'w11-pipeline', evidenceDirs: [sourceDirRel] },
    engineering: { receiptRunId: receipt.runId, receiptFingerprint: receipt.receiptFingerprint }
  };
  const makeCtx = (src) => ({
    signal: new AbortController().signal, emit: () => {},
    limits: { timeoutMs: 5000, maxOutputBytes: 131072 }, artifactParentReal: '/private/tmp/w12-evidence-test-parent',
    sourceTask: src
  });
  try {
    fs.mkdirSync(sentinelAbs, { mode: 0o700 });
    fs.symlinkSync(sentinelAbs, sourceDirAbs);
    for (const [action, id, outAbs] of [['w11-resume', resumeId, outResumeAbs], ['w11-verify', verifyId, outVerifyAbs]]) {
      const result = await runW12Task({ id, action, line: null, sourceTaskId: sourceId }, makeCtx(sourceTask));
      assert.equal(result.state, 'error');
      assert.equal(result.outcome, 'error');
      assert.equal(result.reasonCodes.includes('evidence-ownership-rejected'), true);
      assert.equal(result.diagnosis.includes('sentinel'), false);
      assert.equal(result.diagnosis.includes(W12_EVIDENCE_ROOT), false);
      assert.equal(fs.existsSync(outAbs), false, '归属校验失败不得 spawn 或创建新证据目录');
    }
    fs.unlinkSync(sourceDirAbs);
    fs.mkdirSync(sourceDirAbs, { mode: 0o700 });
    fs.copyFileSync(receiptSource, path.join(sourceDirAbs, 'w11-receipt.redacted.json'));
    const foreignSource = JSON.parse(JSON.stringify(sourceTask));
    foreignSource.engineering.receiptRunId = 'w11-foreign-run-0001';
    for (const [action, id, outAbs] of [['w11-resume', resumeId, outResumeAbs], ['w11-verify', verifyId, outVerifyAbs]]) {
      const result = await runW12Task({ id, action, line: null, sourceTaskId: sourceId }, makeCtx(foreignSource));
      assert.equal(result.state, 'error');
      assert.equal(result.reasonCodes.includes('evidence-ownership-rejected'), true);
      assert.equal(result.diagnosis.includes('sentinel'), false);
      assert.equal(fs.existsSync(outAbs), false);
    }
  } finally {
    try { const st = fs.lstatSync(sourceDirAbs); if (st.isSymbolicLink()) fs.unlinkSync(sourceDirAbs); else fs.rmSync(sourceDirAbs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    try { fs.rmSync(sentinelAbs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    try { fs.rmSync(outResumeAbs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    try { fs.rmSync(outVerifyAbs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
});

test('W12 队列调度：默认不运行、并发/独占/FIFO、重复提交、取消排队与运行中、失败不阻塞、重试新记录、依赖校验', async () => {
  const fake = makeControlledRunner();
  const engine = new W12Engine({
    runner: fake.runner,
    persistRoot: null,
    artifactParentReal: 'configured',
    limits: {
      maxConcurrency: 2, maxPending: 10, maxQueued: 8, historyLimit: 20,
      rateLimit: { maxSubmissions: 100, windowMs: 1000 },
      taskTimeoutsMs: { 'run-line': 5000, 'run-patrol': 5000, 'run-w11-full': 5000, 'w11-resume': 5000, 'w11-verify': 5000 }
    }
  });
  assert.equal(engine.getState().tasks.length, 0, '默认不运行任何任务');

  const a = engine.submitAction({ action: 'run-line', line: 'A' });
  const r = engine.submitAction({ action: 'run-line', line: 'R' });
  await tick(5);
  assert.equal(engine.getTask(a.id).state, 'running');
  assert.equal(engine.getTask(r.id).state, 'running');
  assert.equal(fake.active.size, 2);
  assert.equal(countActive(engine), 2);
  assert.throws(() => engine.submitAction({ action: 'run-line', line: 'A' }), (error) => error.code === 'duplicate-active' && error.httpStatus === 409);

  const h = engine.submitAction({ action: 'run-line', line: 'H' });
  const patrol = engine.submitAction({ action: 'run-patrol' });
  assert.equal(engine.getTask(h.id).state, 'queued');
  assert.equal(engine.getTask(h.id).waitReason, 'concurrency-limit');
  assert.match(engine.getTask(h.id).waitDetail, /并发上限/);
  assert.equal(engine.getTask(patrol.id).state, 'queued');
  assert.equal(engine.getTask(patrol.id).exclusive, true);

  const canceledQueued = await engine.cancelTask(h.id);
  assert.equal(canceledQueued.state, 'canceled');
  assert.equal(canceledQueued.outcome, 'canceled');
  assert.equal(canceledQueued.exitCode, null);
  assert.equal(fake.started.includes(h.id), false, '取消排队任务不得启动子进程');
  assert.equal(engine.getTask(patrol.id).waitReason, 'exclusive-wait');

  fake.finish(r.id, { state: 'completed', outcome: 'check-failed', exitCode: 1, diagnosis: 'R 线失败', reasonCodes: ['check-failed'], advice: '修复后重试', impact: '仅 R 线失败', engineering: { line: 'R', exitCode: 1 } });
  await waitFor(() => engine.getTask(r.id).state === 'completed');
  assert.equal(engine.getTask(patrol.id).state, 'queued', '独占巡检等待正在运行的 A 线结束');
  fake.finish(a.id);
  await waitFor(() => engine.getTask(patrol.id).state === 'running');
  assert.equal(engine.getTask(patrol.id).state, 'running');

  const ios = engine.submitAction({ action: 'run-line', line: 'iOS' });
  assert.equal(engine.getTask(ios.id).state, 'queued');
  assert.equal(engine.getTask(ios.id).waitReason, 'exclusive-running');
  assert.match(engine.getTask(ios.id).waitDetail, /独占大任务\/性能采样任务运行/);

  fake.finish(patrol.id, { state: 'completed', outcome: 'warning', exitCode: 2, diagnosis: 'W09 告警', reasonCodes: ['patrol-followup'], advice: '查看报告', impact: '待跟进', engineering: { alertsTotal: 2, followUpCount: 2 } });
  await waitFor(() => engine.getTask(patrol.id).state === 'completed');
  await waitFor(() => engine.getTask(ios.id).state === 'running');
  fake.finish(ios.id, { state: 'completed', outcome: 'passed', exitCode: 0, diagnosis: 'iOS 套件通过', reasonCodes: [], advice: '仅小套件', impact: '不代表整线', engineering: { line: 'iOS' } });
  await waitFor(() => engine.getTask(ios.id).state === 'completed');

  const retried = engine.retryTask(patrol.id);
  assert.notEqual(retried.id, patrol.id);
  assert.equal(retried.retriedFromTaskId, patrol.id);
  assert.equal(retried.action, 'run-patrol');
  await waitFor(() => engine.getTask(retried.id).state === 'running');
  const oldPatrol = engine.getTask(patrol.id);
  assert.equal(oldPatrol.state, 'completed', '旧记录与原证据保留');
  fake.finish(retried.id, { state: 'completed', outcome: 'blocked', exitCode: 20, diagnosis: '阻断', reasonCodes: ['w11-blocked'], advice: '修复', impact: '阻断', engineering: { decision: 'blocked' } });
  await waitFor(() => engine.getTask(retried.id).state === 'completed');

  const w11 = engine.submitAction({ action: 'run-w11-full' });
  await waitFor(() => engine.getTask(w11.id).state === 'running');
  assert.throws(() => engine.submitAction({ action: 'w11-verify', sourceTaskId: w11.id }), (error) => error.code === 'dependency-active');
  assert.throws(() => engine.submitAction({ action: 'run-w11-full' }), (error) => error.code === 'duplicate-active');
  fake.finish(w11.id, {
    state: 'completed', outcome: 'blocked', exitCode: 20, diagnosis: 'W11 阻断', reasonCodes: ['w11-blocked'],
    advice: '查看阶段', impact: '不授予合并', engineering: { decision: 'blocked', exitCode: 20 },
    evidenceDirs: ['evidence/w12-test-w11'],
    artifacts: { w11EvidenceDir: 'evidence/w12-test-w11', w11Receipt: 'evidence/w12-test-w11/w11-receipt.redacted.json' }
  });
  await waitFor(() => engine.getTask(w11.id).state === 'completed');
  const verify = engine.submitAction({ action: 'w11-verify', sourceTaskId: w11.id });
  assert.deepEqual(verify.dependencies, [w11.id]);
  await waitFor(() => engine.getTask(verify.id).state === 'running');
  assert.throws(() => engine.submitAction({ action: 'w11-verify', sourceTaskId: w11.id }), (error) => error.code === 'duplicate-active');
  fake.finish(verify.id);
  await waitFor(() => engine.getTask(verify.id).state === 'completed');
  const resume = engine.submitAction({ action: 'w11-resume', sourceTaskId: w11.id });
  assert.equal(resume.exclusive, true);
  await waitFor(() => engine.getTask(resume.id).state === 'running');
  fake.finish(resume.id, { state: 'completed', outcome: 'insufficient', exitCode: 30, diagnosis: '缺证', reasonCodes: ['w11-insufficient'], advice: '补证', impact: '不通过', engineering: { decision: 'insufficient', exitCode: 30 } });
  await waitFor(() => engine.getTask(resume.id).state === 'completed');

  const runningCancel = engine.submitAction({ action: 'run-line', line: 'A' });
  await waitFor(() => engine.getTask(runningCancel.id).state === 'running');
  const requested = await engine.cancelTask(runningCancel.id);
  assert.equal(requested.cancelRequested, true);
  assert.equal(requested.state, 'running');
  await waitFor(() => engine.getTask(runningCancel.id).state === 'canceled');
  const canceledRunning = engine.getTask(runningCancel.id);
  assert.equal(canceledRunning.outcome, 'canceled');
  assert.equal(canceledRunning.exitCode, 143);
  assert.equal(fake.aborted.includes(runningCancel.id), true);
  assert.equal(countActive(engine), 0);
  const after = engine.submitAction({ action: 'run-line', line: 'H' });
  await waitFor(() => engine.getTask(after.id).state === 'running');
  fake.finish(after.id);
  await waitFor(() => engine.getTask(after.id).state === 'completed');
  await engine.shutdown('test-end');
});

test('W12 有界限制：限流、排队/待处理上限、历史裁剪保留旧证据、关闭清理与未配置父目录拒绝', async () => {
  // 限流
  const fake1 = makeControlledRunner();
  const rateEngine = new W12Engine({
    runner: fake1.runner, persistRoot: null, artifactParentReal: 'configured',
    limits: { maxConcurrency: 2, rateLimit: { maxSubmissions: 2, windowMs: 60000 } }
  });
  rateEngine.submitAction({ action: 'run-line', line: 'A' });
  rateEngine.submitAction({ action: 'run-line', line: 'R' });
  assert.throws(() => rateEngine.submitAction({ action: 'run-line', line: 'H' }), (error) => error.httpStatus === 429 && error.code === 'rate-limited' && error.retryAfterMs > 0);
  await rateEngine.shutdown('test-rate');

  // 排队上限
  const fake2 = makeControlledRunner();
  const queueEngine = new W12Engine({
    runner: fake2.runner, persistRoot: null, artifactParentReal: 'configured',
    limits: { maxConcurrency: 1, maxQueued: 1, maxPending: 10, rateLimit: { maxSubmissions: 100, windowMs: 1000 } }
  });
  const q1 = queueEngine.submitAction({ action: 'run-line', line: 'A' });
  const q2 = queueEngine.submitAction({ action: 'run-line', line: 'R' });
  assert.equal(queueEngine.getTask(q2.id).state, 'queued');
  assert.throws(() => queueEngine.submitAction({ action: 'run-line', line: 'H' }), (error) => error.httpStatus === 429 && error.code === 'queue-limit');
  await queueEngine.cancelTask(q2.id);
  const q3 = queueEngine.submitAction({ action: 'run-line', line: 'H' });
  assert.equal(queueEngine.getTask(q3.id).state, 'queued');
  await queueEngine.shutdown('test-queue');
  assert.equal(q1.state, 'running');

  // 待处理上限
  const fake3 = makeControlledRunner();
  const pendingEngine = new W12Engine({
    runner: fake3.runner, persistRoot: null, artifactParentReal: 'configured',
    limits: { maxConcurrency: 1, maxQueued: 8, maxPending: 2, rateLimit: { maxSubmissions: 100, windowMs: 1000 } }
  });
  pendingEngine.submitAction({ action: 'run-line', line: 'A' });
  pendingEngine.submitAction({ action: 'run-line', line: 'R' });
  assert.throws(() => pendingEngine.submitAction({ action: 'run-line', line: 'H' }), (error) => error.httpStatus === 429 && error.code === 'pending-limit');
  await pendingEngine.shutdown('test-pending');

  // 未配置安全外部父目录拒绝 W11 完整/恢复
  const fakeNoParent = makeControlledRunner();
  const noParentEngine = new W12Engine({ runner: fakeNoParent.runner, persistRoot: null, artifactParentReal: null,
    limits: { rateLimit: { maxSubmissions: 100, windowMs: 1000 } } });
  assert.throws(() => noParentEngine.submitAction({ action: 'run-w11-full' }), (error) => error.httpStatus === 409 && error.code === 'artifact-parent-not-configured');
  const lineAllowed = noParentEngine.submitAction({ action: 'run-line', line: 'H' });
  await waitFor(() => noParentEngine.getTask(lineAllowed.id).state === 'running');
  await noParentEngine.shutdown('test-no-parent');

  // 历史裁剪与证据保留 + 快照回读
  const tmpRoot = fs.mkdtempSync(path.join(os.tmpdir(), 'w12-core-history-'));
  try {
    let idCounter = 0;
    const fake4 = makeControlledRunner();
    const histEngine = new W12Engine({
      runner: fake4.runner, persistRoot: tmpRoot, artifactParentReal: 'configured',
      idFactory: () => 'w12t-' + (++idCounter).toString(16).padStart(16, 'a'),
      limits: { maxConcurrency: 1, historyLimit: 3, rateLimit: { maxSubmissions: 100, windowMs: 1000 } }
    });
    const created = [];
    for (let i = 0; i < 4; i += 1) {
      const t = histEngine.submitAction({ action: 'run-line', line: 'A' });
      created.push(t.id);
      await waitFor(() => histEngine.getTask(t.id).state === 'running');
      fake4.finish(t.id);
      await waitFor(() => histEngine.getTask(t.id).state === 'completed');
    }
    const st = histEngine.getState();
    assert.equal(st.stats.totalCreated, 4);
    assert.equal(st.stats.retainedTasks, 3);
    assert.equal(st.tasks.some((t) => t.id === created[0]), false);
    assert.equal(histEngine.getTask(created[0]), null);
    assert.equal(histEngine.getTask(created[3]).state, 'completed');
    for (const id of created) {
      const dir = path.join(tmpRoot, 'w12-task-' + id);
      assert.equal(fs.existsSync(dir), true, '历史裁剪不得删除磁盘证据目录');
      assert.equal(fs.existsSync(path.join(dir, 'w12-task-result.json')), true);
    }
    const snap = histEngine.getSnapshot(created[3]);
    assert.equal(verifyW12Snapshot(snap).ok, true);
    assertSchemaValid('w12-snapshot-v1.schema.json', snap, 'persisted history snapshot');
    assert.equal(snap.task.artifacts.taskResult, 'evidence/w12-task-' + created[3] + '/w12-task-result.json');
    const md = renderW12SnapshotMarkdown(snap);
    const onDisk = fs.readFileSync(path.join(tmpRoot, 'w12-task-' + created[3], 'w12-task-result.json'), 'utf8');
    assert.equal(verifyW12Snapshot(JSON.parse(onDisk)).ok, true);
    assert.equal(md.includes('w12-task-result.json'), true);
    await histEngine.shutdown('test-history');
  } finally {
    fs.rmSync(tmpRoot, { recursive: true, force: true });
  }

  // shutdown 清理排队与运行中任务
  const tmpShutdown = fs.mkdtempSync(path.join(os.tmpdir(), 'w12-core-shutdown-'));
  try {
    const fake5 = makeControlledRunner();
    const shutEngine = new W12Engine({
      runner: fake5.runner, persistRoot: tmpShutdown, artifactParentReal: 'configured',
      limits: { maxConcurrency: 1, rateLimit: { maxSubmissions: 100, windowMs: 1000 }, shutdownWaitMs: 300 }
    });
    const runTask = shutEngine.submitAction({ action: 'run-line', line: 'A' });
    const queuedTask = shutEngine.submitAction({ action: 'run-line', line: 'R' });
    await waitFor(() => shutEngine.getTask(runTask.id).state === 'running');
    assert.equal(shutEngine.getTask(queuedTask.id).state, 'queued');
    await shutEngine.shutdown('test-shutdown');
    assert.equal(shutEngine.getState().stats.running, 0);
    assert.equal(shutEngine.getState().stats.queued, 0);
    assert.equal(shutEngine.getTask(runTask.id).state, 'canceled');
    assert.equal(shutEngine.getTask(queuedTask.id).state, 'canceled');
    assert.equal(shutEngine.getTask(queuedTask.id).reasonCodes.includes('canceled-shutdown'), true);
    assert.equal(shutEngine.getState().events.some((ev) => ev.type === 'server-shutdown'), true);
    await shutEngine.shutdown('test-shutdown-again');
    assert.throws(() => shutEngine.submitAction({ action: 'run-line', line: 'H' }), (error) => error.httpStatus === 503 && error.code === 'shutting-down');
  } finally {
    fs.rmSync(tmpShutdown, { recursive: true, force: true });
  }
});

function rawRequest(port, requestPath, options = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: '127.0.0.1', port, path: requestPath, method: options.method || 'GET', headers: Object.assign({ Host: '127.0.0.1:' + port }, options.headers || {}) }, (res) => {
      const chunks = [];
      res.on('data', (c) => chunks.push(c));
      res.on('end', () => resolve({ status: res.statusCode, headers: res.headers, body: Buffer.concat(chunks).toString('utf8') }));
    });
    req.on('error', reject);
    if (options.body) req.write(options.body);
    req.end();
  });
}

test('W12 本机服务安全与脱敏边界：会话/CSRF/Origin/Host/查询拒绝、静态白名单、GET 不触发、限流、导出回读与篡改/链接/异任务归属拒绝、旧会话失效与时长自动关闭', async () => {
  const receiptSource = path.join(WORKBENCH_ROOT, 'evidence', 'w11-receipt.redacted.json');
  const canonicalReceipt = JSON.parse(fs.readFileSync(receiptSource, 'utf8'));
  const createdStubDirs = new Set();
  let stubBadOwner = false;
  const linePending = new Map();
  const stubRunner = (task, ctx) => {
    if (task.action === 'run-w11-full') {
      const dirName = 'w12-' + task.id + '-w11';
      const dirAbs = path.join(W12_EVIDENCE_ROOT, dirName);
      fs.mkdirSync(dirAbs, { mode: 0o700 });
      fs.copyFileSync(receiptSource, path.join(dirAbs, 'w11-receipt.redacted.json'));
      createdStubDirs.add(dirAbs);
      return Promise.resolve({
        state: 'completed', outcome: 'blocked', exitCode: 20, diagnosis: '桩 W11 阻断', reasonCodes: ['w11-blocked'],
        advice: '桩建议', impact: '桩影响',
        engineering: {
          decision: 'blocked', exitCode: 20,
          receiptRunId: stubBadOwner ? 'w11-foreign-run-0001' : canonicalReceipt.runId,
          receiptFingerprint: canonicalReceipt.receiptFingerprint
        },
        evidenceDirs: ['evidence/' + dirName],
        artifacts: { w11EvidenceDir: 'evidence/' + dirName, w11Receipt: 'evidence/' + dirName + '/w11-receipt.redacted.json' }
      });
    }
    if (task.action === 'w11-verify' || task.action === 'w11-resume' || task.action === 'run-patrol') {
      return Promise.resolve(PASS_RESULT);
    }
    return new Promise((resolve) => {
      linePending.set(task.id, resolve);
      ctx.signal.addEventListener('abort', () => {
        if (!linePending.has(task.id)) return;
        linePending.delete(task.id);
        resolve(Object.assign({}, CANCELED_RESULT));
      }, { once: true });
    });
  };

  let server1;
  let server2;
  let server3;
  let server4;
  try {
    server1 = await createW12Server({
      port: 0, artifactParentReal: 'configured-parent', runner: stubRunner, persistRoot: null,
      limits: { rateLimit: { maxSubmissions: 200, windowMs: 60000 } }
    });
    const info1 = await server1.start();
    const origin1 = info1.origin;
    assert.equal(info1.url.startsWith('http://127.0.0.1:'), true);
    assert.equal(info1.url.includes('?'), false);
    assert.equal(new URL(info1.url).port, String(info1.port));

    const page = await fetch(info1.url);
    assert.equal(page.status, 200);
    assert.equal(page.headers.get('access-control-allow-origin'), null);
    assert.match(page.headers.get('content-security-policy'), /default-src 'none'/);
    const html = await page.text();
    const setCookie = page.headers.get('set-cookie') || '';
    assert.match(setCookie, new RegExp('w12_session_p' + info1.port + '=[A-Za-z0-9_-]{30,}; HttpOnly; SameSite=Strict; Path=/'));
    assert.equal(setCookie.includes('Secure'), false);
    const cookie = setCookie.split(';')[0];
    const sessionValue = cookie.split('=')[1];
    const csrf = (html.match(/name="w12-csrf" content="([^"]+)"/) || [])[1];
    assert.match(csrf, /^[A-Za-z0-9_-]{30,}$/);
    assert.equal(html.includes('__W12_CSRF__'), false);
    assert.equal(info1.url.includes(csrf), false);

    // Host 校验
    const badHost = await rawRequest(info1.port, '/w12.html', { headers: { Host: 'evil.example:' + info1.port } });
    assert.equal(badHost.status, 403);
    assert.match(badHost.body, /bad-host/);
    assert.equal(badHost.headers['access-control-allow-origin'], undefined);

    // 静态白名单、无目录浏览、无查询参数、无任意路径
    for (const p of ['/assets/styles.css', '/assets/w12.css', '/assets/w12.js', '/assets/workbench-core.js', '/assets/w11-core.js']) {
      const r = await rawRequest(info1.port, p);
      assert.equal(r.status, 200, p);
      assert.equal(r.headers['access-control-allow-origin'], undefined);
    }
    assert.equal((await rawRequest(info1.port, '/assets/')).status, 404);
    assert.equal((await rawRequest(info1.port, '/assets/../package.json')).status, 404);
    assert.equal((await rawRequest(info1.port, '/w12.html?token=secret')).status, 400);
    assert.match((await rawRequest(info1.port, '/w12.html?token=secret')).body, /query-not-allowed/);
    assert.equal((await rawRequest(info1.port, '/w12.html', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })).status, 405);
    const optionsRes = await rawRequest(info1.port, '/api/state', { method: 'OPTIONS' });
    assert.equal(optionsRes.status, 405);
    assert.equal(optionsRes.headers['access-control-allow-origin'], undefined);

    // 未认证/GET 状态只读
    const noCookie = await fetch(origin1 + '/api/state');
    assert.equal(noCookie.status, 401);
    assert.equal((await fetch(origin1 + '/api/actions', { headers: { Cookie: cookie } })).status, 405, 'GET 不得触发任务');
    const stateRes = await fetch(origin1 + '/api/state', { headers: { Cookie: cookie } });
    assert.equal(stateRes.status, 200);
    const stateText = await stateRes.text();
    assert.equal(stateText.includes(csrf), false);
    assert.equal(stateText.includes(sessionValue), false);
    const state = JSON.parse(stateText);
    assert.equal(state.format, W12_STATE_FORMAT);
    assert.equal(state.demo, false);
    assert.equal(state.tasks.length, 0);
    assert.equal(state.config.w11ArtifactParentConfigured, true);
    assert.equal(JSON.stringify(state).includes(W12_WORKBENCH_ROOT), false);

    // 写请求安全边界
    const postHeaders = { Cookie: cookie, 'Content-Type': 'application/json', Origin: origin1, 'X-W12-CSRF': csrf };
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: origin1, 'X-W12-CSRF': csrf }, body: JSON.stringify({ action: 'run-line', line: 'A' }) })).status, 401);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: { Cookie: cookie, 'Content-Type': 'application/json', Origin: origin1 }, body: JSON.stringify({ action: 'run-line', line: 'A' }) })).status, 403);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: Object.assign({}, postHeaders, { Origin: 'http://evil.example' }), body: JSON.stringify({ action: 'run-line', line: 'A' }) })).status, 403);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: Object.assign({}, postHeaders, { 'Sec-Fetch-Site': 'cross-site' }), body: JSON.stringify({ action: 'run-line', line: 'A' }) })).status, 403);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: Object.assign({}, postHeaders, { 'Content-Type': 'text/plain' }), body: JSON.stringify({ action: 'run-line', line: 'A' }) })).status, 415);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: '{invalid' })).status, 400);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-line', line: 'A', command: 'id' }) })).status, 400);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-line', line: 'V' }) })).status, 400);
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-command' }) })).status, 400);
    const bigBody = JSON.stringify({ action: 'run-line', line: 'A', pad: 'x'.repeat(9000) });
    assert.equal((await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: bigBody })).status, 413);
    assert.equal((await fetch(origin1 + '/api/cancel', { method: 'POST', headers: postHeaders, body: JSON.stringify({ taskId: 'w12t-0123456789abcdef', extra: 1 }) })).status, 400);
    assert.equal((await fetch(origin1 + '/api/cancel', { method: 'POST', headers: postHeaders, body: JSON.stringify({ taskId: '../../etc/passwd' }) })).status, 400);
    assert.equal((await fetch(origin1 + '/api/retry', { method: 'POST', headers: postHeaders, body: JSON.stringify({ taskId: 'w12t-0123456789abcdef' }) })).status, 404);

    // 合法提交单线任务 → 防重复 → 取消 → 重试新记录
    const actRes = await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-line', line: 'H' }) });
    assert.equal(actRes.status, 202);
    const act = await actRes.json();
    assert.match(act.task.id, /^w12t-[0-9a-f]{16}$/);
    assert.equal(act.task.state, 'running');
    const dup = await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-line', line: 'H' }) });
    assert.equal(dup.status, 409);
    assert.equal((await dup.json()).error.code, 'duplicate-active');
    const exportRunning = await fetch(origin1 + '/api/tasks/' + act.task.id + '/export.json', { headers: { Cookie: cookie } });
    assert.equal(exportRunning.status, 200);
    assert.match(exportRunning.headers.get('content-disposition'), /attachment; filename="w12-snapshot-/);
    const snapText = await exportRunning.text();
    assert.equal(snapText.includes(csrf), false);
    assert.equal(snapText.includes(sessionValue), false);
    assert.equal(verifyW12Snapshot(JSON.parse(snapText)).ok, true);
    assertSchemaValid('w12-snapshot-v1.schema.json', JSON.parse(snapText), 'server running task snapshot');
    const cancelRes = await fetch(origin1 + '/api/cancel', { method: 'POST', headers: postHeaders, body: JSON.stringify({ taskId: act.task.id }) });
    assert.equal(cancelRes.status, 200);
    assert.equal((await cancelRes.json()).task.cancelRequested, true);
    await waitFor(async () => {
      const s = await (await fetch(origin1 + '/api/state', { headers: { Cookie: cookie } })).json();
      const t = s.tasks.find((x) => x.id === act.task.id);
      return t && t.state === 'canceled' ? t : null;
    }, 2000, 'HTTP 取消运行中任务');
    const retryRes = await fetch(origin1 + '/api/retry', { method: 'POST', headers: postHeaders, body: JSON.stringify({ taskId: act.task.id }) });
    assert.equal(retryRes.status, 202);
    const retried = await retryRes.json();
    assert.notEqual(retried.task.id, act.task.id);
    assert.equal(retried.task.retriedFromTaskId, act.task.id);
    await fetch(origin1 + '/api/cancel', { method: 'POST', headers: postHeaders, body: JSON.stringify({ taskId: retried.task.id }) });
    await waitFor(async () => {
      const s = await (await fetch(origin1 + '/api/state', { headers: { Cookie: cookie } })).json();
      const t = s.tasks.find((x) => x.id === retried.task.id);
      return t && t.state === 'canceled' ? t : null;
    }, 2000, 'HTTP 取消重试任务');

    // W11 完整任务（桩）与回执导出/脱敏/篡改拒绝
    const w11Res = await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-w11-full' }) });
    assert.equal(w11Res.status, 202);
    const w11Task = (await w11Res.json()).task;
    await waitFor(async () => {
      const s = await (await fetch(origin1 + '/api/state', { headers: { Cookie: cookie } })).json();
      const t = s.tasks.find((x) => x.id === w11Task.id);
      return t && t.state === 'completed' ? t : null;
    }, 2000, 'HTTP 等待 W11 桩任务');
    const snapW11 = await fetch(origin1 + '/api/tasks/' + w11Task.id + '/export.json', { headers: { Cookie: cookie } });
    assert.equal(snapW11.status, 200);
    const snapW11Text = await snapW11.text();
    const snapW11Obj = JSON.parse(snapW11Text);
    assert.equal(verifyW12Snapshot(snapW11Obj).ok, true);
    assertSchemaValid('w12-snapshot-v1.schema.json', snapW11Obj, 'server W11 task snapshot');
    assert.equal(snapW11Text.includes(csrf), false);
    assert.equal(snapW11Text.includes(sessionValue), false);
    assert.equal(snapW11Text.includes(W12_WORKBENCH_ROOT), false);
    assert.equal(snapW11Text.includes('/Volumes/SSD1/'), false);
    const mdRes = await fetch(origin1 + '/api/tasks/' + w11Task.id + '/export.md', { headers: { Cookie: cookie } });
    assert.equal(mdRes.status, 200);
    const mdText = await mdRes.text();
    assert.equal(mdText.includes(csrf), false);
    assert.equal(mdText.includes(sessionValue), false);
    const receiptRes = await fetch(origin1 + '/api/tasks/' + w11Task.id + '/w11-receipt.json', { headers: { Cookie: cookie } });
    assert.equal(receiptRes.status, 200);
    assert.match(receiptRes.headers.get('content-disposition'), /attachment; filename="w12-w11-receipt-/);
    const receiptText = await receiptRes.text();
    assert.equal(receiptText.includes(csrf), false);
    assert.equal(receiptText.includes(sessionValue), false);
    const receiptMd = await fetch(origin1 + '/api/tasks/' + w11Task.id + '/w11-receipt.md', { headers: { Cookie: cookie } });
    assert.equal(receiptMd.status, 200);
    assert.match(await receiptMd.text(), /W11/);
    // 篡改磁盘回执 → 服务拒绝导出回执与快照
    const firstReceiptCopy = path.join(W12_EVIDENCE_ROOT, 'w12-' + w11Task.id + '-w11', 'w11-receipt.redacted.json');
    fs.writeFileSync(firstReceiptCopy, '{"format":"u-aetheria-w11-receipt","tampered":true}\n');
    const tamperedExport = await fetch(origin1 + '/api/tasks/' + w11Task.id + '/w11-receipt.json', { headers: { Cookie: cookie } });
    assert.equal(tamperedExport.status, 422);
    assert.equal((await tamperedExport.json()).error.code, 'receipt-invalid');
    const tamperedSnap = await fetch(origin1 + '/api/tasks/' + w11Task.id + '/export.json', { headers: { Cookie: cookie } });
    assert.equal(tamperedSnap.status, 422);
    assert.equal((await tamperedSnap.json()).error.code, 'receipt-invalid');

    // 符号链接/异任务证据替换 → 快照/回执导出拒绝且错误体不含路径
    const badOwnerRes = await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-w11-full' }) });
    assert.equal(badOwnerRes.status, 202);
    const badOwnerTask = (await badOwnerRes.json()).task;
    await waitFor(async () => {
      const s = await (await fetch(origin1 + '/api/state', { headers: { Cookie: cookie } })).json();
      const t = s.tasks.find((x) => x.id === badOwnerTask.id);
      return t && t.state === 'completed' ? t : null;
    }, 2000, 'HTTP 等待 W11 异任务归属桩任务');
    const badOwnerDir = path.join(W12_EVIDENCE_ROOT, 'w12-' + badOwnerTask.id + '-w11');
    const sentinelBackup = path.join(W12_EVIDENCE_ROOT, 'w12-core-symlink-sentinel-' + crypto.randomBytes(4).toString('hex'));
    createdStubDirs.add(sentinelBackup);
    fs.renameSync(badOwnerDir, sentinelBackup);
    fs.symlinkSync(sentinelBackup, badOwnerDir);
    const symlinkSnap = await fetch(origin1 + '/api/tasks/' + badOwnerTask.id + '/export.json', { headers: { Cookie: cookie } });
    assert.equal(symlinkSnap.status, 409);
    const symlinkBody = await symlinkSnap.json();
    assert.equal(['evidence-integrity-rejected', 'evidence-ownership-rejected'].includes(symlinkBody.error.code), true);
    assert.equal(JSON.stringify(symlinkBody).includes('sentinel'), false, '错误响应不得泄露路径/目录名');
    assert.equal(JSON.stringify(symlinkBody).includes('evidence/'), false);
    const symlinkReceipt = await fetch(origin1 + '/api/tasks/' + badOwnerTask.id + '/w11-receipt.json', { headers: { Cookie: cookie } });
    assert.equal(symlinkReceipt.status, 409);
    fs.unlinkSync(badOwnerDir);
    fs.renameSync(sentinelBackup, badOwnerDir);

    stubBadOwner = true;
    const foreignRes = await fetch(origin1 + '/api/actions', { method: 'POST', headers: postHeaders, body: JSON.stringify({ action: 'run-w11-full' }) });
    assert.equal(foreignRes.status, 202);
    const foreignTask = (await foreignRes.json()).task;
    await waitFor(async () => {
      const s = await (await fetch(origin1 + '/api/state', { headers: { Cookie: cookie } })).json();
      const t = s.tasks.find((x) => x.id === foreignTask.id);
      return t && t.state === 'completed' ? t : null;
    }, 2000, 'HTTP 等待 W11 异任务归属任务');
    stubBadOwner = false;
    const foreignSnap = await fetch(origin1 + '/api/tasks/' + foreignTask.id + '/export.json', { headers: { Cookie: cookie } });
    assert.equal(foreignSnap.status, 409);
    assert.equal((await foreignSnap.json()).error.code, 'evidence-ownership-rejected');
    const foreignReceipt = await fetch(origin1 + '/api/tasks/' + foreignTask.id + '/w11-receipt.json', { headers: { Cookie: cookie } });
    assert.equal(foreignReceipt.status, 409);
    assert.equal((await foreignReceipt.json()).error.code, 'evidence-ownership-rejected');
    // 不存在的任务与接口
    assert.equal((await fetch(origin1 + '/api/tasks/w12t-ffffffffffffffff', { headers: { Cookie: cookie } })).status, 404);
    assert.equal((await fetch(origin1 + '/api/unknown', { headers: { Cookie: cookie } })).status, 404);

    // 旧服务会话失效：关闭旧服务后启动新服务，旧 cookie 必须 401
    await server1.shutdown('test-old-session');
    server1 = null;
    server2 = await createW12Server({ port: 0, artifactParentReal: 'configured-parent', runner: stubRunner, persistRoot: null });
    const info2 = await server2.start();
    const oldCookieNewServer = await fetch(info2.origin + '/api/state', { headers: { Cookie: cookie } });
    assert.equal(oldCookieNewServer.status, 401);
    assert.equal((await oldCookieNewServer.json()).error.code, 'session-invalid');
    const freshPage = await fetch(info2.url);
    const freshCookies = (freshPage.headers.get('set-cookie') || '').split(';')[0];
    assert.notEqual(freshCookies, cookie);
    assert.equal((await fetch(info2.origin + '/api/state', { headers: { Cookie: freshCookies } })).status, 200);
    await server2.shutdown('test-new-session');
    server2 = null;

    // 服务端限流（受控小上限）
    server3 = await createW12Server({
      port: 0, artifactParentReal: 'configured-parent', runner: stubRunner, persistRoot: null,
      limits: { rateLimit: { maxSubmissions: 2, windowMs: 60000 }, maxConcurrency: 2 }
    });
    const info3 = await server3.start();
    const page3 = await fetch(info3.url);
    const cookie3 = (page3.headers.get('set-cookie') || '').split(';')[0];
    const csrf3 = ((await page3.text()).match(/name="w12-csrf" content="([^"]+)"/) || [])[1];
    const headers3 = { Cookie: cookie3, 'Content-Type': 'application/json', Origin: info3.origin, 'X-W12-CSRF': csrf3 };
    assert.equal((await fetch(info3.origin + '/api/actions', { method: 'POST', headers: headers3, body: JSON.stringify({ action: 'run-line', line: 'A' }) })).status, 202);
    assert.equal((await fetch(info3.origin + '/api/actions', { method: 'POST', headers: headers3, body: JSON.stringify({ action: 'run-line', line: 'R' }) })).status, 202);
    const limited = await fetch(info3.origin + '/api/actions', { method: 'POST', headers: headers3, body: JSON.stringify({ action: 'run-line', line: 'H' }) });
    assert.equal(limited.status, 429);
    assert.equal((await limited.json()).error.code, 'rate-limited');
    assert.match(limited.headers.get('retry-after'), /^[0-9]+$/);
    await server3.shutdown('test-rate-limit');
    server3 = null;

    // 有界最大运行时长自动关闭
    let autoClosed = false;
    server4 = await createW12Server({
      port: 0, artifactParentReal: null, runner: stubRunner, persistRoot: null,
      maxDurationMs: 150, onAutoShutdown: () => { autoClosed = true; }
    });
    const info4 = await server4.start();
    await waitFor(() => autoClosed || server4.closed, 1500, 'max-duration 自动关闭');
    assert.equal(server4.closed, true);
    assert.equal(autoClosed, true);
    await assert.rejects(() => fetch(info4.origin + '/api/state'));
    server4 = null;
  } finally {
    for (const s of [server1, server2, server3, server4]) {
      if (s) { try { await s.shutdown('test-cleanup'); } catch (error) { /* 已关闭 */ } }
    }
    for (const dir of createdStubDirs) {
      const resolved = path.resolve(dir);
      if (resolved.startsWith(W12_EVIDENCE_ROOT + path.sep) && path.basename(resolved).startsWith('w12-')) {
        try { fs.rmSync(resolved, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
      }
    }
  }
});

test('W12 多实例同域不同端口 cookie 会话隔离：cookie 名按端口区分、互不覆盖与串会话', async () => {
  const stub = async () => PASS_RESULT;
  const serverA = await createW12Server({ port: 0, artifactParentReal: null, runner: stub, persistRoot: null, limits: { rateLimit: { maxSubmissions: 100, windowMs: 1000 } } });
  const serverB = await createW12Server({ port: 0, artifactParentReal: null, runner: stub, persistRoot: null, limits: { rateLimit: { maxSubmissions: 100, windowMs: 1000 } } });
  try {
    const infoA = await serverA.start();
    const infoB = await serverB.start();
    assert.notEqual(infoA.port, infoB.port);
    const pageA = await fetch(infoA.url);
    const pageB = await fetch(infoB.url);
    const setA = pageA.headers.get('set-cookie') || '';
    const setB = pageB.headers.get('set-cookie') || '';
    const cookieA = setA.split(';')[0];
    const cookieB = setB.split(';')[0];
    const nameA = cookieA.split('=')[0];
    const nameB = cookieB.split('=')[0];
    assert.equal(nameA, 'w12_session_p' + infoA.port);
    assert.equal(nameB, 'w12_session_p' + infoB.port);
    assert.notEqual(nameA, nameB, '同域不同端口 cookie 名必须区分，避免浏览器 cookie jar 相互覆盖');
    assert.notEqual(cookieA.split('=')[1], cookieB.split('=')[1]);
    // 同一 cookie jar 携带两个 cookie 访问各自服务均有效
    const union = cookieA + '; ' + cookieB;
    assert.equal((await fetch(infoA.origin + '/api/state', { headers: { Cookie: union } })).status, 200);
    assert.equal((await fetch(infoB.origin + '/api/state', { headers: { Cookie: union } })).status, 200);
    // 交叉仅带对方 cookie 必须 401，不串会话
    assert.equal((await fetch(infoA.origin + '/api/state', { headers: { Cookie: cookieB } })).status, 401);
    assert.equal((await fetch(infoB.origin + '/api/state', { headers: { Cookie: cookieA } })).status, 401);
    const stateA = await (await fetch(infoA.origin + '/api/state', { headers: { Cookie: cookieA } })).json();
    const stateB = await (await fetch(infoB.origin + '/api/state', { headers: { Cookie: cookieB } })).json();
    assert.equal(stateA.tasks.length, 0);
    assert.equal(stateB.tasks.length, 0);
  } finally {
    try { await serverA.shutdown('test-multi'); } catch (error) { /* 已关闭 */ }
    try { await serverB.shutdown('test-multi'); } catch (error) { /* 已关闭 */ }
  }
});
