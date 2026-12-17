import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import net from 'node:net';
import { fileURLToPath } from 'node:url';
import { createW12Server, W12_WORKBENCH_ROOT, W12_REPO_ROOT } from '../tools/w12-server.mjs';
import { verifyW13Snapshot, W13_SNAPSHOT_FORMAT, W13_SAMPLE_KEYS, W13_TASK_KEYS } from '../tools/w13-core.mjs';
import { assertSchemaValid } from './w11-schema-validator.mjs';

const WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const OBSERVER = path.join(WORKBENCH_ROOT, 'tools', 'w13-observer.mjs');
const EVIDENCE_ROOT = path.join(WORKBENCH_ROOT, 'evidence');

function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
async function waitFor(fn, timeoutMs = 8000, label = 'condition', intervalMs = 25) {
  const start = Date.now();
  for (;;) {
    const value = await fn();
    if (value) return value;
    if (Date.now() - start > timeoutMs) throw new Error('等待超时：' + label);
    await delay(intervalMs);
  }
}

async function openSession(origin) {
  const res = await fetch(origin + '/w12.html');
  assert.equal(res.status, 200);
  const html = await res.text();
  const cookie = (res.headers.get('set-cookie') || '').split(';')[0];
  const csrf = (html.match(/name="w12-csrf" content="([^"]+)"/) || [])[1];
  assert.match(csrf, /^[A-Za-z0-9_-]{30,}$/);
  return {
    origin,
    cookie,
    sessionValue: cookie.split('=')[1],
    getHeaders: { Cookie: cookie },
    postHeaders: { Cookie: cookie, 'Content-Type': 'application/json', Origin: origin, 'X-W12-CSRF': csrf },
    csrf
  };
}

async function getJson(url, headers) {
  const res = await fetch(url, { headers: headers || {} });
  const data = await res.json().catch(() => null);
  return { res, data };
}

function tmpDirsInEvidence() {
  try { return fs.readdirSync(EVIDENCE_ROOT).filter((name) => name.startsWith('.w12-tmp-')).sort(); } catch (error) { return []; }
}

test('W13 真实 W12 任务实时采样/归因/API/导出/可比对比/负例/取消清理', async () => {
  const beforeTmp = tmpDirsInEvidence();
  const server = await createW12Server({ port: 0, persistRoot: null, maxConcurrency: 2 });
  const info = await server.start();
  let session = null;
  const createdDirs = new Set();
  try {
    session = await openSession(info.origin);
    // 1) 真实 H 线任务：实时采样归因、峰值、平台源/时钟/单位/实际间隔、与 W12 任务后 rusage 分开
    const act1 = await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'H' }) });
    assert.equal(act1.status, 202);
    const task1 = (await act1.json()).task;
    await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/state', { headers: session.getHeaders })).json();
      const t = st.tasks.find((x) => x.id === task1.id);
      return t && t.state === 'completed' ? t : null;
    }, 10000, 'H 线任务完成');
    const state1 = await (await fetch(info.origin + '/api/w13/state', { headers: session.getHeaders })).json();
    assert.equal(state1.ok, true);
    assert.equal(state1.format, 'u-aetheria-w13-state');
    assert.equal(state1.config.scope, 'task-owned-process-tree');
    assert.equal(state1.config.cpuBasis, 'logical-cpu-capacity-share');
    assert.equal(state1.runtime.providerSource, 'macos-libproc');
    assert.equal(state1.runtime.providerAlive, true);
    const sum1 = state1.recent.find((r) => r.taskId === task1.id);
    assert.ok(sum1, 'W13 历史应包含真实 H 线任务');
    assert.equal(sum1.action, 'run-line');
    assert.equal(sum1.line, 'H');
    assert.equal(sum1.project, 'H');
    assert.deepEqual(sum1.projects, ['H']);
    assert.equal(sum1.state, 'completed');
    assert.equal(sum1.source.scope, 'task-owned-process-tree');
    assert.equal(sum1.source.cpuBasis, 'logical-cpu-capacity-share');
    assert.equal(sum1.source.rssUnit, 'MB');
    assert.equal(sum1.source.plannedIntervalMs, 100);
    assert.equal(typeof sum1.source.clock, 'string');
    assert.equal(sum1.sampleCountStored >= 1, true, 'H 线任务应取得真实实时样本');
    assert.equal(sum1.validSampleCount >= 1, true);
    assert.equal(sum1.missingSampleCount, 0);
    assert.equal(sum1.peaks.cpuPct === null || (typeof sum1.peaks.cpuPct === 'number' && sum1.peaks.cpuPct >= 0 && sum1.peaks.cpuPct <= 100), true);
    assert.equal(sum1.peaks.rssMB > 0, true);
    assert.equal(sum1.peaks.threads >= 1, true);
    assert.equal(sum1.peaks.processCount >= 1, true);
    assert.equal(typeof sum1.peaks.diskAvailable, 'boolean');
    if (sum1.peaks.diskAvailable) {
      assert.equal(typeof sum1.peaks.diskReadBytes, 'number');
      assert.equal(typeof sum1.peaks.diskWriteBytes, 'number');
    } else {
      assert.equal(sum1.peaks.diskReadBytes, null);
      assert.equal(sum1.peaks.diskWriteBytes, null);
    }
    assert.equal(typeof sum1.aggregates.actualIntervalMeanMs, 'number');
    assert.equal(sum1.aggregates.actualIntervalMeanMs > 0, true);
    assert.equal(sum1.aggregates.coverageMs >= 0, true);
    if (sum1.sampleCountStored >= 2) assert.equal(sum1.aggregates.coverageMs > 0, true);
    assert.equal(sum1.postRunResource.measurementTiming, 'post-run-summary');
    assert.equal(sum1.postRunResource.cpuAvailable, true);
    assert.equal(sum1.postRunResource.memoryAvailable, true);
    assert.equal(sum1.postRunResource.memoryPeakMB > 0, true);
    assert.equal(sum1.limitations.some((x) => x.includes('V/T/D') && x.includes('不伪造')), true);
    // 详情接口：样本字段白名单、不含 PID/命令/路径/令牌
    const detailRes = await getJson(info.origin + '/api/w13/tasks/' + task1.id, session.getHeaders);
    assert.equal(detailRes.res.status, 200);
    const rec1 = detailRes.data.task;
    assert.equal(rec1.taskId, task1.id);
    assert.equal(rec1.samples.length, rec1.sampleCountStored);
    assert.equal(rec1.samples.every((s) => W13_SAMPLE_KEYS.every((k) => k in s) && Object.keys(s).length === W13_SAMPLE_KEYS.length), true);
    assert.equal(Object.keys(rec1).length, W13_TASK_KEYS.length);
    assert.equal(rec1.samples.some((s) => s.quality !== 'missing' && s.processCount >= 1 && s.threadCount >= 1 && s.rssMB > 0 && typeof s.cpuTimeMs === 'number'), true);
    assert.equal(rec1.samples[0].quality, 'partial');
    assert.equal(rec1.samples[0].missingReason, 'cpu-baseline');
    assert.equal(rec1.samples[0].cpuPct, null, '首个有效样本只建立累计基线，不以极短注册间隔除累计 CPU');
    if (rec1.samples.length >= 2) assert.equal(rec1.samples.some((s) => typeof s.cpuPct === 'number'), true);
    const detailText = JSON.stringify(detailRes.data);
    for (const forbidden of ['"pid"', '"command"', '"cmd"', '"path"', 'sessionCookie', session.sessionValue, session.csrf]) {
      assert.equal(detailText.includes(forbidden), false, 'W13 详情不得包含：' + forbidden);
    }
    // 2) 导出 JSON/MD：指纹回读、schema、脱敏与 rusage/实时区分
    const expJsonRes = await fetch(info.origin + '/api/w13/tasks/' + task1.id + '/export.json', { headers: session.getHeaders });
    assert.equal(expJsonRes.status, 200);
    assert.match(expJsonRes.headers.get('content-disposition') || '', /w13-monitor-w12t-[0-9a-f]{16}\.json/);
    const snapshotText = await expJsonRes.text();
    const snap = JSON.parse(snapshotText);
    assert.equal(snap.format, W13_SNAPSHOT_FORMAT);
    const check = verifyW13Snapshot(snap);
    assert.equal(check.ok, true, check.error);
    assertSchemaValid('w13-monitor-snapshot-v1.schema.json', snap, 'W13 HTTP exported snapshot');
    assert.equal(snapshotText.includes(session.sessionValue), false);
    assert.equal(snapshotText.includes(session.csrf), false);
    assert.equal(snapshotText.includes('/Volumes/'), false);
    assert.equal(snapshotText.includes('/Users/'), false);
    assert.equal(snapshotText.includes('process.env'), false);
    const expMdRes = await fetch(info.origin + '/api/w13/tasks/' + task1.id + '/export.md', { headers: session.getHeaders });
    assert.equal(expMdRes.status, 200);
    const mdText = await expMdRes.text();
    assert.match(mdText, /# W13 实时性能监控脱敏报告/);
    assert.match(mdText, /## 与 W12 任务后 rusage 区分/);
    assert.match(mdText, /W13 实时峰值/);
    assert.match(mdText, /W12\/W07 为任务结束后一次性 rusage 汇总/);
    assert.match(mdText, /不能断言内存泄漏/);
    assert.equal(mdText.includes(session.sessionValue), false);
    assert.equal(mdText.includes(session.csrf), false);
    // 3) 同动作 R 线基线可比（真实样本≥2）；与 H 线不可比只列原因无差值
    const act2 = await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'R' }) });
    assert.equal(act2.status, 202);
    const task2 = (await act2.json()).task;
    await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/state', { headers: session.getHeaders })).json();
      const t = st.tasks.find((x) => x.id === task2.id);
      return t && t.state === 'completed' ? t : null;
    }, 10000, '第一个 R 线任务完成');
    const act3 = await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'R' }) });
    assert.equal(act3.status, 202);
    const task3 = (await act3.json()).task;
    await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/state', { headers: session.getHeaders })).json();
      const t = st.tasks.find((x) => x.id === task3.id);
      return t && t.state === 'completed' ? t : null;
    }, 10000, '第二个 R 线任务完成');
    const cmpSame = await getJson(info.origin + '/api/w13/compare/' + task2.id + '/' + task3.id, session.getHeaders);
    assert.equal(cmpSame.res.status, 200);
    assert.equal(cmpSame.data.comparable, true, JSON.stringify(cmpSame.data.reasons));
    assert.equal(cmpSame.data.evaluated, true);
    assert.equal(typeof cmpSame.data.metrics.rssPeakMB.delta, 'number');
    assert.equal(cmpSame.data.metrics.cpuPeakPct.unit.includes('全部逻辑核容量'), true);
    const cmpDiff = await getJson(info.origin + '/api/w13/compare/' + task1.id + '/' + task2.id, session.getHeaders);
    assert.equal(cmpDiff.res.status, 200);
    assert.equal(cmpDiff.data.comparable, false);
    assert.equal(cmpDiff.data.evaluated, false);
    assert.equal(cmpDiff.data.metrics, null);
    assert.equal(cmpDiff.data.reasons.some((x) => /动作或线别不同/.test(x)), true);
    assert.match(cmpDiff.data.note, /不计算\/展示差值判定/);
    // 3b) 真实短任务核对：首点 cpuPct 必须 null；R 短任务新后代首次累计 CPU 要按完整窗口计入树占比，
    //     不能只算已见父/监督进程而严重低估；macOS 同域时钟或完整遍历确认，真实样本不应标 new-descendant-unverified。
    async function inspectRealShortR(taskId) {
      const detail = await getJson(info.origin + '/api/w13/tasks/' + taskId, session.getHeaders);
      assert.equal(detail.res.status, 200);
      const rec = detail.data.task;
      assert.equal(rec.samples.length >= 1, true);
      assert.equal(rec.samples[0].quality, 'partial');
      assert.equal(rec.samples[0].missingReason, 'cpu-baseline');
      assert.equal(rec.samples[0].cpuPct, null, '首点 CPU% 必须保持 null');
      let foundNew = false;
      for (let i = 1; i < rec.samples.length; i += 1) {
        const prev = rec.samples[i - 1];
        const cur = rec.samples[i];
        if (cur.quality === 'missing') continue;
        assert.notEqual(cur.missingReason, 'new-descendant-unverified', '真实短任务的新后代应由 macOS 同域时钟/完整遍历确认，不允许退化为低估 partial');
        if (prev.quality !== 'missing' && cur.quality === 'ok' && cur.processCount > prev.processCount && cur.actualIntervalMs > 0) {
          const expected = ((cur.cpuTimeMs - prev.cpuTimeMs) / cur.actualIntervalMs / rec.source.logicalCpus) * 100;
          assert.equal(expected > 0, true);
          assert.equal(Math.abs(cur.cpuPct - expected) <= Math.max(0.08, expected * 0.12), true,
            '真实短任务新后代首段应计入完整窗口树占比：actual=' + cur.cpuPct + '% expected≈' + expected.toFixed(3) + '%');
          foundNew = true;
        }
      }
      return foundNew;
    }
    let sawNewDescendant = false;
    for (const id of [task2.id, task3.id]) {
      if (await inspectRealShortR(id)) sawNewDescendant = true;
    }
    // 极端负载下若前两个 R 任务的首点已包含全部进程，再补一个真实 R 短任务直到观测到新后代转换（有界）
    for (let attempt = 0; !sawNewDescendant && attempt < 2; attempt += 1) {
      const extraAct = await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'R' }) });
      assert.equal(extraAct.status, 202);
      const extraTask = (await extraAct.json()).task;
      await waitFor(async () => {
        const st = await (await fetch(info.origin + '/api/state', { headers: session.getHeaders })).json();
        const t = st.tasks.find((x) => x.id === extraTask.id);
        return t && t.state === 'completed' ? t : null;
      }, 10000, '补充 R 线短任务完成');
      if (await inspectRealShortR(extraTask.id)) sawNewDescendant = true;
    }
    assert.equal(sawNewDescendant, true, '至少一次真实 R 线短任务应观测到首点后新后代并被计入树占比');
    // 4) 真实并发：H/R 同时提交，观测窗口重叠/合计上界提示（不作因果断言）
    const [cH, cR] = await Promise.all([
      fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'H' }) }),
      fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'R' }) })
    ]);
    assert.equal(cH.status, 202);
    assert.equal(cR.status, 202);
    const tH2 = (await cH.json()).task;
    const tR2 = (await cR.json()).task;
    await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/state', { headers: session.getHeaders })).json();
      const a = st.tasks.find((x) => x.id === tH2.id);
      const b = st.tasks.find((x) => x.id === tR2.id);
      return a && b && ['completed', 'error', 'canceled'].includes(a.state) && ['completed', 'error', 'canceled'].includes(b.state) ? { a, b } : null;
    }, 10000, '并发 H/R 任务结束');
    const stateConc = await (await fetch(info.origin + '/api/w13/state', { headers: session.getHeaders })).json();
    assert.equal(stateConc.concurrency.overlappingPairs >= 1, true, '应记录并发任务窗口重叠');
    const pair = stateConc.concurrency.pairs.find((p) => p.taskIds.includes(tH2.id) && p.taskIds.includes(tR2.id));
    assert.ok(pair, '应包含本次并发 H/R 任务对');
    assert.equal(pair.combinedPeakIsUpperBound, true);
    assert.equal(pair.overlapMs > 0, true);
    assert.match(pair.note, /不作因果|不能仅凭重叠断言|不能断言|不作资源竞争推断/);
    // 5) 安全负例：会话/查询/方法/路径/任意 PID/命令一律拒绝
    assert.equal((await fetch(info.origin + '/api/w13/state')).status, 401);
    assert.equal((await fetch(info.origin + '/api/w13/state?pid=1', { headers: session.getHeaders })).status, 400);
    assert.equal((await fetch(info.origin + '/api/w13/state', { method: 'POST', headers: session.postHeaders, body: '{}' })).status, 405);
    assert.equal((await fetch(info.origin + '/api/w13/tasks/' + task1.id, { method: 'POST', headers: session.postHeaders, body: '{"pid":1}' })).status, 405);
    assert.equal((await fetch(info.origin + '/api/w13/compare/' + task1.id + '/' + task2.id, { method: 'POST', headers: session.postHeaders, body: '{}' })).status, 405);
    assert.equal((await fetch(info.origin + '/api/w13/pid/1', { headers: session.getHeaders })).status, 404);
    assert.equal((await fetch(info.origin + '/api/w13/tasks/not-an-id', { headers: session.getHeaders })).status, 404);
    assert.equal((await fetch(info.origin + '/api/w13/tasks/..%2F..%2Fetc%2Fpasswd', { headers: session.getHeaders })).status, 404);
    assert.equal((await fetch(info.origin + '/api/w13/tasks/' + task1.id + '/export.txt', { headers: session.getHeaders })).status, 404);
    assert.equal((await fetch(info.origin + '/api/w13/unknown?cmd=id', { headers: session.getHeaders })).status, 400);
    assert.equal((await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'H', pid: 1 }) })).status, 400);
    assert.equal((await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'w13-monitor', pid: process.pid }) })).status, 400);
    // 6) 运行中取消：采样器停止、记录终态/停止原因、活动采样器归零、无残留临时根
    const actCancel = await fetch(info.origin + '/api/actions', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'R' }) });
    assert.equal(actCancel.status, 202);
    const taskCancel = (await actCancel.json()).task;
    await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/w13/state', { headers: session.getHeaders })).json();
      const rec = st.recent.find((r) => r.taskId === taskCancel.id);
      return rec && rec.state === 'running' && rec.sampleCountObserved >= 1 ? rec : null;
    }, 2000, '运行中 W13 采样出现', 10);
    const cancelRes = await fetch(info.origin + '/api/cancel', { method: 'POST', headers: session.postHeaders, body: JSON.stringify({ taskId: taskCancel.id }) });
    assert.equal(cancelRes.status, 200);
    await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/state', { headers: session.getHeaders })).json();
      const t = st.tasks.find((x) => x.id === taskCancel.id);
      return t && t.state === 'canceled' ? t : null;
    }, 5000, '取消任务终态');
    const w13Canceled = await waitFor(async () => {
      const st = await (await fetch(info.origin + '/api/w13/state', { headers: session.getHeaders })).json();
      const rec = st.recent.find((r) => r.taskId === taskCancel.id);
      return rec && rec.state === 'canceled' && st.runtime.activeSamplers === 0 ? { rec, st } : null;
    }, 3000, 'W13 取消任务终态与采样器归零');
    assert.equal(w13Canceled.rec.stopReason, 'canceled');
    assert.equal(w13Canceled.rec.sampleCountObserved >= 1, true);
    assert.equal(w13Canceled.st.runtime.activeSamplers, 0);
    assert.equal(w13Canceled.st.runtime.providerAlive, true);
  } finally {
    await server.shutdown('test-complete');
  }
  const w13rt = server.w13.getRuntimeStatus();
  assert.equal(w13rt.closed, true);
  assert.equal(w13rt.activeSamplers, 0);
  assert.equal(w13rt.providerAlive, false, '关闭服务后采样助手必须终止');
  assert.equal(server.engine.getState().stats.running, 0);
  const afterTmp = tmpDirsInEvidence();
  assert.deepEqual(afterTmp.filter((n) => !beforeTmp.includes(n)), [], '测试不得遗留 .w12-tmp-* 临时根');
  // 服务 bind 失败（端口占用）必须清理已预热的 W13 采样助手与队列，不遗留子进程
  const blocker = net.createServer();
  await new Promise((resolve, reject) => { blocker.once('error', reject); blocker.listen(0, '127.0.0.1', resolve); });
  const occupiedPort = blocker.address().port;
  const failedServer = await createW12Server({ port: occupiedPort, persistRoot: null, maxConcurrency: 1 });
  try {
    await assert.rejects(() => failedServer.start(), /占用|监听|回环/);
    const failRt = failedServer.w13.getRuntimeStatus();
    assert.equal(failRt.closed, true);
    assert.equal(failRt.providerAlive, false, 'bind 失败后必须停止预热的采样助手');
    assert.equal(failRt.activeSamplers, 0);
    assert.equal(failedServer.engine.getState().stats.running, 0);
  } finally {
    await new Promise((resolve) => blocker.close(resolve));
  }
});

test('W13 持续观测专项 CLI：真实时钟短测、有界白名单负载、覆盖/开销/脱敏报告与清理', async () => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'w13-observer-test-'));
  const outDir = path.join(base, 'observer-out');
  const env = Object.assign({}, process.env);
  delete env.W11_TEST_EXTERNAL_PARENT;
  delete env.W11_EXTERNAL_PARENT;
  try {
    const res = spawnSync(process.execPath, [OBSERVER, '--duration-seconds', '10', '--cycle-interval-ms', '1000'], {
      cwd: WORKBENCH_ROOT, env, encoding: 'utf8', timeout: 45000
    });
    // 缺少 --out-dir 必须拒绝，不启动服务/不创建目录
    assert.equal(res.status, 1);
    assert.match(res.stderr, /out-dir/);
    const help = spawnSync(process.execPath, [OBSERVER, '--help'], { cwd: WORKBENCH_ROOT, env, encoding: 'utf8', timeout: 5000 });
    assert.equal(help.status, 0);
    assert.match(help.stdout, /1800/);
    assert.match(help.stdout, /run-line/);
    // 负例：任意任务/PID/命令/仓库内输出/越界时长全部拒绝
    const existingOut = path.join(base, 'existing-out');
    fs.mkdirSync(existingOut, { mode: 0o700 });
    const existingBad = spawnSync(process.execPath, [OBSERVER, '--out-dir', existingOut, '--duration-seconds', '1'], { cwd: WORKBENCH_ROOT, env, encoding: 'utf8', timeout: 5000 });
    assert.equal(existingBad.status, 1, '已存在输出目录必须拒绝');
    assert.match(existingBad.stderr, /已存在/);
    assert.deepEqual(fs.readdirSync(existingOut), [], '拒绝时不得写入已存在目录');
    const insideBad = path.join(WORKBENCH_ROOT, 'evidence', 'w13-bad-out-' + Date.now());
    const badCases = [
      ['--out-dir', outDir, '--duration-seconds', '0'],
      ['--out-dir', outDir, '--duration-seconds', '9999'],
      ['--out-dir', outDir, '--cycle-interval-ms', '100'],
      ['--out-dir', outDir, '--sample-interval-ms', '10'],
      ['--out-dir', outDir, '--line', 'V'],
      ['--out-dir', outDir, '--command', 'id'],
      ['--out-dir', outDir, '--pid', '1'],
      ['--out-dir', insideBad, '--duration-seconds', '10']
    ];
    for (const args of badCases) {
      const bad = spawnSync(process.execPath, [OBSERVER, ...args], { cwd: WORKBENCH_ROOT, env, encoding: 'utf8', timeout: 5000 });
      assert.equal(bad.status, 1, args.join(' ') + ' 应拒绝');
      assert.equal(bad.stdout.includes('W13 持续观测完成'), false);
      assert.equal(fs.existsSync(insideBad), false, '仓库内输出目录不得被创建');
    }
    // 正常短测
    const run = spawnSync(process.execPath, [OBSERVER, '--duration-seconds', '10', '--cycle-interval-ms', '1000', '--out-dir', outDir], {
      cwd: WORKBENCH_ROOT, env, encoding: 'utf8', timeout: 45000
    });
    assert.equal(run.status, 0, run.stderr + run.stdout);
    assert.match(run.stdout, /W13 持续观测完成/);
    assert.equal(run.stdout.includes(outDir), false, '终端输出不打印绝对输出目录');
    const files = ['observations.jsonl', 'report.json', 'report.md', 'w13-last-snapshot.json', 'w13-last-snapshot.md'];
    for (const name of files) assert.equal(fs.existsSync(path.join(outDir, name)), true, '缺少观测输出 ' + name);
    const report = JSON.parse(fs.readFileSync(path.join(outDir, 'report.json'), 'utf8'));
    assert.equal(report.format, 'u-aetheria-w13-long-observation');
    assert.equal(report.kind, 'w13-sustained-observation');
    assert.equal(report.syntheticDemo, false);
    assert.equal(report.plannedDurationSeconds, 10);
    assert.equal(report.complete, true, JSON.stringify(report.failureReason));
    assert.equal(report.clock.monotonicElapsedMs >= 10000, true, '必须使用真实单调时钟足时');
    assert.equal(report.clock.wallElapsedMs >= 10000, true);
    assert.match(report.clock.clockSource, /hrtime\.bigint.*Date\.now/);
    assert.equal(report.load.action.includes('run-line'), true);
    assert.deepEqual(report.load.whitelistLines, ['A', 'R', 'H', 'iOS']);
    assert.equal(report.load.tasksSubmitted >= 5, true);
    assert.equal(report.load.tasksCompleted >= 5, true);
    assert.equal(report.load.tasksFailed, 0);
    assert.equal(report.load.cycleIntervalMs, 1000);
    assert.equal(report.sampling.scope, 'task-owned-process-tree');
    assert.equal(report.sampling.plannedIntervalMs, 100);
    assert.equal(report.sampling.providers.includes('macos-libproc'), true);
    assert.equal(report.sampling.w13TasksObserved >= 5, true);
    assert.equal(report.sampling.samplesObserved > 0, true);
    assert.equal(report.sampling.validSamples > 0, true);
    assert.equal(report.sampling.coverageSatisfied, true);
    assert.equal(report.sampling.firstSampleAt !== null && report.sampling.lastSampleAt !== null, true);
    assert.equal(report.sampling.sampleSpanMs >= 8000, true);
    assert.equal(report.sampling.coverageRatio >= 0.8, true);
    assert.equal(report.sampling.effectiveSampleCount >= 2, true);
    assert.equal(report.sampling.numericCpuSampleCount >= 1, true);
    assert.equal(report.sampling.effectiveCoverageSatisfied, true);
    assert.equal(report.sampling.effectiveSpanSatisfied, true);
    assert.equal(report.sampling.heartbeatSatisfied, true);
    assert.equal(report.sampling.heartbeatCount >= 5, true);
    assert.equal(report.sampling.coveragePolicy.requiredSpanMs, 10000);
    assert.equal(report.sampling.coveragePolicy.spanSatisfied, true);
    assert.equal(report.sampling.coveragePolicy.reasons.length, 0, JSON.stringify(report.sampling.coveragePolicy.reasons));
    assert.equal(report.sampling.effectiveSampleSpanMs >= 10000, true, '首末有效样本跨度必须 >= 完整计划时长（不因旧尾容差提前通过）');
    assert.equal(report.sampling.lastEffectiveOffsetMs - report.sampling.firstEffectiveOffsetMs >= 10000, true);
    assert.equal(report.sampling.firstEffectiveOffsetMs <= report.sampling.coveragePolicy.startToleranceMs, true);
    assert.equal(report.sampling.lastEffectiveOffsetMs >= 10000 - report.sampling.coveragePolicy.endToleranceMs, true);
    assert.equal(report.load.tailTasksSubmitted >= 0, true);
    assert.equal(report.load.tailUsedMs >= 0, true);
    assert.equal(report.sampling.maxEffectiveSampleGapMs <= report.sampling.coveragePolicy.maxInterSampleGapMs, true);
    assert.equal(report.sampling.monotonicHeartbeatMaxGapMs <= report.sampling.heartbeatPolicyMaxGapMs, true);
    assert.equal(report.sampling.wallClockRegressionDetected, false);
    assert.equal(report.load.loadHealthy, true);
    assert.equal(report.load.submitErrors, 0);
    assert.equal(report.load.tailTasksSubmitted >= 0, true);
    assert.equal(report.load.tailUsedMs >= 0, true);
    assert.equal(report.overhead.serverRssPeakMB > 0, true);
    assert.equal(report.overhead.serverCpuPctMean >= 0, true);
    assert.match(report.overhead.serverCpuPctMeanBasis, /加权/);
    assert.equal(report.overhead.helperRssPeakMB > 0, true);
    assert.match(report.overhead.helperCpuPctMeanBasis, /加权/);
    assert.equal(report.overhead.helperRestarts, 0);
    assert.equal(report.cleanup.serverClosed, true);
    assert.equal(report.cleanup.shutdownError, null);
    assert.equal(report.cleanup.activeSamplers, 0);
    assert.equal(report.cleanup.providerAlive, false);
    assert.equal(report.cleanup.runningTasks, 0);
    assert.equal(report.cleanup.queuedTasks, 0);
    assert.equal(report.cleanup.taskTempRootsResidual, 0);
    assert.equal(report.cleanupOk, true);
    assert.deepEqual(report.cleanupReasons, []);
    assert.equal(report.artifacts.lastSnapshotJson, 'w13-last-snapshot.json');
    // 输出脱敏/无绝对路径/无凭据/无 URL；observations 可解析且与报告心跳数一致
    const reportText = fs.readFileSync(path.join(outDir, 'report.json'), 'utf8');
    const mdText = fs.readFileSync(path.join(outDir, 'report.md'), 'utf8');
    const obsText = fs.readFileSync(path.join(outDir, 'observations.jsonl'), 'utf8');
    for (const text of [reportText, mdText, obsText]) {
      assert.equal(text.includes(base), false, '输出不得包含绝对临时目录路径');
      assert.equal(text.includes('/Volumes/'), false);
      assert.equal(text.includes('/Users/'), false);
      assert.equal(text.includes('http://'), false);
      assert.equal(text.includes('https://'), false);
      assert.equal(/token=|csrf|cookie|session_p/i.test(text), false, '输出不得包含凭据/会话字段');
    }
    const obsLines = obsText.trim().split('\n').filter(Boolean).map((line) => JSON.parse(line));
    assert.equal(obsLines.length, report.overhead.observationCount);
    assert.equal(obsLines.length >= 5, true);
    assert.equal(obsLines.every((o) => typeof o.monoElapsedMs === 'number' && o.monoElapsedMs >= 0), true);
    assert.match(mdText, /W13 持续观测脱敏报告/);
    assert.match(mdText, /真实时钟/);
    assert.match(mdText, /1800|10 秒/);
    assert.match(mdText, /不能断言泄漏/);
    assert.match(mdText, /有效样本/);
    assert.match(mdText, /单调心跳/);
    assert.match(mdText, /加权累计/);
    assert.match(mdText, /要求 ≥ 计划时长/);
    assert.match(mdText, /清理满足=true/);
    const lastSnapText = fs.readFileSync(path.join(outDir, 'w13-last-snapshot.json'), 'utf8');
    const lastSnap = JSON.parse(lastSnapText);
    assert.equal(verifyW13Snapshot(lastSnap).ok, true, verifyW13Snapshot(lastSnap).error);
    assertSchemaValid('w13-monitor-snapshot-v1.schema.json', lastSnap, 'observer last snapshot');
    assert.equal(lastSnap.task.action, 'run-line');
    assert.equal(['A', 'R', 'H', 'iOS'].includes(lastSnap.task.line), true);
  } finally {
    fs.rmSync(base, { recursive: true, force: true });
    assert.equal(fs.existsSync(base), false);
  }
});
