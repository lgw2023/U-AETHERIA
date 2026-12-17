import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawn, spawnSync } from 'node:child_process';
import { W12_WORKBENCH_ROOT, W12_EVIDENCE_ROOT } from '../tools/w12-server.mjs';
import { W12_SNAPSHOT_FORMAT, verifyW12Snapshot } from '../tools/w12-core.mjs';
import { validateAutoSsd1Location, resolveAutoSsd1Parent, buildBrowserOpenCommand } from '../tools/w12-center.mjs';
import { assertSchemaValid } from './w11-schema-validator.mjs';

const WORKBENCH_ROOT = W12_WORKBENCH_ROOT;
const EVIDENCE_ROOT = W12_EVIDENCE_ROOT;
const CLI = path.join(WORKBENCH_ROOT, 'tools', 'w12-center.mjs');

function cleanEnv(extra = {}) {
  const env = Object.assign({}, process.env);
  delete env.W11_TEST_EXTERNAL_PARENT;
  delete env.W11_EXTERNAL_PARENT;
  return Object.assign(env, extra);
}

function tick(ms = 0) { return new Promise((resolve) => setTimeout(resolve, ms)); }

async function waitFor(fn, timeoutMs = 5000, label = 'condition') {
  const start = Date.now();
  for (;;) {
    const value = await fn();
    if (value) return value;
    if (Date.now() - start > timeoutMs) throw new Error('等待超时：' + label);
    await tick(25);
  }
}

// 安全外部父目录夹具：当 TMPDIR 位于工作树/仓库内（如 ignored evidence）时，
// 改用平台外部临时目录，避免被测 CLI 按生产规则拒绝工作树内的父目录；断言不变。
function makeExternalTempDir(prefix) {
  let root = fs.realpathSync(os.tmpdir());
  const workbenchReal = fs.realpathSync(WORKBENCH_ROOT);
  const repoReal = fs.realpathSync(path.resolve(WORKBENCH_ROOT, '..', '..'));
  const relWb = path.relative(workbenchReal, root);
  const relRepo = path.relative(repoReal, root);
  const insideWorkbench = relWb === '' || (!relWb.startsWith('..') && !path.isAbsolute(relWb));
  const insideRepo = relRepo === '' || (!relRepo.startsWith('..') && !path.isAbsolute(relRepo));
  if (insideWorkbench || insideRepo) root = fs.realpathSync('/tmp');
  return fs.realpathSync(fs.mkdtempSync(path.join(root, prefix)));
}

function spawnCenter(args, envExtra = {}) {
  const child = spawn(process.execPath, [CLI, ...args], {
    cwd: WORKBENCH_ROOT,
    env: cleanEnv(envExtra),
    stdio: ['ignore', 'pipe', 'pipe']
  });
  let stdout = '';
  let stderr = '';
  child.stdout.on('data', (chunk) => { stdout += chunk.toString('utf8'); });
  child.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8'); });
  const exitPromise = new Promise((resolve) => {
    child.once('exit', (code, signal) => resolve({ code, signal }));
  });
  const urlPromise = waitFor(() => {
    const match = stdout.match(/http:\/\/127\.0\.0\.1:\d+\/w12\.html/);
    return match && stdout.includes('按 Ctrl+C') ? match[0] : null;
  }, 8000, 'W12 CLI 启动 URL').catch((error) => {
    throw new Error(error.message + ' stdout=' + stdout.slice(0, 400) + ' stderr=' + stderr.slice(0, 400));
  });
  return {
    child,
    urlPromise,
    exitPromise,
    getStdout: () => stdout,
    getStderr: () => stderr
  };
}

async function openSession(url) {
  const origin = new URL(url).origin;
  const page = await fetch(url);
  assert.equal(page.status, 200);
  const html = await page.text();
  const setCookie = page.headers.get('set-cookie') || '';
  const port = new URL(url).port;
  assert.match(setCookie, new RegExp('w12_session_p' + port + '=[A-Za-z0-9_-]{30,}; HttpOnly; SameSite=Strict'));
  const cookie = setCookie.split(';')[0];
  const csrf = (html.match(/name="w12-csrf" content="([^"]+)"/) || [])[1];
  assert.match(csrf, /^[A-Za-z0-9_-]{30,}$/);
  return {
    origin, url, cookie, csrf,
    sessionValue: cookie.split('=')[1],
    getHeaders: { Cookie: cookie },
    postHeaders: { Cookie: cookie, 'Content-Type': 'application/json', Origin: origin, 'X-W12-CSRF': csrf }
  };
}

async function fetchState(session) {
  const res = await fetch(session.origin + '/api/state', { headers: session.getHeaders });
  const data = await res.json();
  return { res, data };
}

async function waitTask(session, taskId, states = ['completed', 'error', 'canceled', 'timed-out'], timeoutMs = 15000) {
  return await waitFor(async () => {
    const { res, data } = await fetchState(session);
    if (!res.ok) return null;
    const task = data.tasks.find((t) => t.id === taskId);
    return task && states.includes(task.state) ? task : null;
  }, timeoutMs, '任务终态 ' + taskId);
}

function transientNames() {
  return fs.readdirSync(EVIDENCE_ROOT).filter((name) =>
    name.startsWith('.w09-patrol-lock-') || name.startsWith('.w09-tmp-') ||
    name.startsWith('.w07-tmp-') || name.startsWith('.w11-lock-') ||
    name.startsWith('.w11-tmp-') || name.startsWith('.w12-tmp-')
  ).sort();
}

function makeSentinels(stamp) {
  const specs = [
    ['.w09-tmp-Sentinel' + stamp, 'dir'],
    ['.w07-tmp-Sentinel' + stamp, 'dir'],
    ['.w09-patrol-lock-sentinel-' + stamp + '.json', 'file'],
    ['.w11-lock-sentinel-' + stamp + '.json', 'file'],
    ['w11-tmp-w09-Sentinel' + stamp, 'dir'],
    ['.w11-tmp-Sentinel' + stamp, 'dir'],
    ['.w12-tmp-Sentinel' + stamp, 'dir']
  ];
  const list = [];
  for (const [name, kind] of specs) {
    const abs = path.join(EVIDENCE_ROOT, name);
    if (kind === 'dir') {
      fs.mkdirSync(abs, { mode: 0o700 });
      fs.writeFileSync(path.join(abs, 'marker.txt'), 'sentinel-' + name, 'utf8');
    } else {
      fs.writeFileSync(abs, 'sentinel-' + name, 'utf8');
    }
    list.push({ name, kind, abs });
  }
  return list;
}

function assertSentinelsIntact(sentinels) {
  for (const item of sentinels) {
    const st = fs.lstatSync(item.abs);
    assert.equal(st.isSymbolicLink(), false, '哨兵不得被替换：' + item.name);
    if (item.kind === 'dir') {
      assert.equal(st.isDirectory(), true, '同前缀哨兵目录必须保留：' + item.name);
      assert.equal(fs.readFileSync(path.join(item.abs, 'marker.txt'), 'utf8'), 'sentinel-' + item.name);
    } else {
      assert.equal(st.isFile(), true, '同前缀哨兵锁/文件必须保留：' + item.name);
      assert.equal(fs.readFileSync(item.abs, 'utf8'), 'sentinel-' + item.name);
    }
  }
}

function cleanupSentinels(sentinels) {
  for (const item of sentinels) {
    const resolved = path.resolve(item.abs);
    if (path.dirname(resolved) !== EVIDENCE_ROOT) continue;
    try {
      const st = fs.lstatSync(resolved);
      if (st.isSymbolicLink()) continue;
      fs.rmSync(resolved, { recursive: true, force: true });
    } catch (error) { /* 已清理 */ }
  }
}

function cleanupEvidenceDirs(dirs) {
  for (const rel of dirs) {
    if (typeof rel !== 'string' || !/^evidence\/w12-[a-z0-9][a-z0-9.-]{0,90}$/.test(rel)) continue;
    const name = rel.slice('evidence/'.length);
    const abs = path.join(EVIDENCE_ROOT, name);
    if (abs.startsWith(EVIDENCE_ROOT + path.sep)) {
      try { fs.rmSync(abs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    }
  }
}

test('W12 CLI 参数/配置错误边界：拒绝未知参数、非法端口/时长/并发、仓库内外部父目录；help 不启动服务', () => {
  const help = spawnSync(process.execPath, [CLI, '--help'], { cwd: WORKBENCH_ROOT, env: cleanEnv(), encoding: 'utf8', timeout: 5000 });
  assert.equal(help.status, 0);
  assert.match(help.stdout, /W12 跨工程统一控制台/);
  assert.match(help.stdout, /--artifact-parent/);
  assert.match(help.stdout, /--auto-ssd1-parent/);
  assert.match(help.stdout, /--open/);
  assert.match(help.stdout, /--dry-run/);
  assert.match(help.stdout, /w12-console\.command/);
  assert.equal(help.stdout.includes('__W12_CSRF__'), false);
  assert.equal(help.stdout.includes('w12_session='), false);
  const badCases = [
    ['--unknown'],
    ['--port', '80'],
    ['--port', '70000'],
    ['--port', 'abc'],
    ['--port', '0', '--port', '0'],
    ['--max-duration-minutes', '0'],
    ['--max-duration-minutes', '721'],
    ['--max-concurrency', '0'],
    ['--max-concurrency', '9'],
    ['--artifact-parent', WORKBENCH_ROOT],
    ['--artifact-parent', path.join(WORKBENCH_ROOT, 'evidence')],
    ['--artifact-parent', '/nonexistent/w12-parent'],
    ['--artifact-parent', 'relative/path'],
    ['--auto-ssd1-parent', '--artifact-parent', WORKBENCH_ROOT],
    ['--open', '--open'],
    ['--dry-run', '--dry-run']
  ];
  for (const args of badCases) {
    const r = spawnSync(process.execPath, [CLI, ...args], { cwd: WORKBENCH_ROOT, env: cleanEnv(), encoding: 'utf8', timeout: 5000 });
    assert.equal(r.status, 1, args.join(' '));
    assert.match(r.stderr, /W12 启动失败：/, args.join(' '));
    assert.equal(r.stdout.includes('http://127.0.0.1:'), false, args.join(' '));
    assert.equal(r.stdout.includes('w12_session='), false);
    assert.equal(r.stderr.includes(WORKBENCH_ROOT), false, '错误日志不得泄露绝对路径：' + args.join(' '));
    assert.equal(r.stderr.includes('/Users/'), false);
  }
});

test('W12 一键/Finder 启动预检与位置安全：dry-run 不启动/不创建/不弹窗、SSD1 位置不安全拒绝、浏览器命令仅本机回环、错误路径脱敏', () => {
  const tempBase = fs.realpathSync(fs.mkdtempSync(path.join(os.tmpdir(), 'w12-cli-launch-')));
  const sentinelDir = path.join(tempBase, 'w12-path-sentinel-' + crypto.randomBytes(4).toString('hex'));
  fs.mkdirSync(sentinelDir, { mode: 0o700 });
  const sentinelFile = path.join(sentinelDir, 'w12-log-sentinel-' + crypto.randomBytes(4).toString('hex'));
  fs.writeFileSync(sentinelFile, 'not-a-directory', 'utf8');
  const dryParent = makeExternalTempDir('w12-cli-dryparent-');
  const dryParentReal = fs.realpathSync(dryParent);
  const targetPath = '/Volumes/SSD1/U-Aetheria-W12-Evidence';
  const existedBefore = fs.existsSync(targetPath);
  const mtimeBefore = existedBefore ? fs.lstatSync(targetPath).mtimeMs : null;
  try {
    // 安全外部父目录 --dry-run：不启动服务、不打开浏览器
    const dry1 = spawnSync(process.execPath, [CLI, '--auto-ssd1-parent', '--open', '--dry-run'], { cwd: WORKBENCH_ROOT, env: cleanEnv(), encoding: 'utf8', timeout: 5000 });
    assert.equal(dry1.status, 0, dry1.stderr);
    assert.match(dry1.stdout, /dry-run/);
    assert.match(dry1.stdout, /未监听端口、未创建目录、未打开浏览器、未执行任务/);
    assert.match(dry1.stdout, /dry-run 已跳过/);
    assert.equal(dry1.stdout.includes('http://127.0.0.1:'), false);
    assert.equal(dry1.stdout.includes('/Volumes/SSD1'), false, '不得打印外部绝对路径');
    assert.equal(dry1.stdout.includes('/Users/'), false);
    assert.equal(dry1.stdout.includes('w12_session'), false);
    if (!existedBefore) assert.equal(fs.existsSync(targetPath), false, 'dry-run 不得创建自动 SSD1 专用目录');
    else assert.equal(fs.lstatSync(targetPath).mtimeMs, mtimeBefore, 'dry-run 不得修改已有自动 SSD1 专用目录');
    // Finder .command 入口测试仅用 --dry-run，绝不实际弹用户浏览器
    const cmd = spawnSync(path.join(WORKBENCH_ROOT, 'w12-console.command'), ['--dry-run'], { cwd: WORKBENCH_ROOT, env: cleanEnv(), encoding: 'utf8', timeout: 5000 });
    assert.equal(cmd.status, 0, cmd.stderr);
    assert.match(cmd.stdout, /dry-run/);
    assert.match(cmd.stdout, /dry-run 已跳过/);
    assert.equal(cmd.stdout.includes('http://127.0.0.1:'), false);
    assert.equal(cmd.stdout.includes('/Volumes/SSD1'), false);
    const dryExplicit = spawnSync(process.execPath, [CLI, '--artifact-parent', dryParentReal, '--open', '--dry-run'], { cwd: WORKBENCH_ROOT, env: cleanEnv(), encoding: 'utf8', timeout: 5000 });
    assert.equal(dryExplicit.status, 0, dryExplicit.stderr);
    assert.match(dryExplicit.stdout, /dry-run 已跳过/);
    assert.equal(dryExplicit.stdout.includes(dryParentReal), false);
    assert.equal(dryExplicit.stdout.includes('http://127.0.0.1:'), false);
    // 错误路径脱敏：外部父目录为普通文件，错误日志不得回显绝对路径/哨兵
    const badParent = spawnSync(process.execPath, [CLI, '--artifact-parent', sentinelFile], { cwd: WORKBENCH_ROOT, env: cleanEnv(), encoding: 'utf8', timeout: 5000 });
    assert.equal(badParent.status, 1);
    assert.match(badParent.stderr, /W12 启动失败：/);
    assert.equal(badParent.stderr.includes('w12-log-sentinel'), false);
    assert.equal(badParent.stderr.includes(sentinelDir), false);
    assert.equal(badParent.stderr.includes(tempBase), false);
    // 自动 SSD1 位置安全校验：使用受控临时假卷及其卷外同级仓库目录，避免依赖 TMPDIR 实际所在卷；
    // 同时验证真实拒绝逻辑：仓库不在假卷内、目标不得在仓库内、外部目录必须为固定白名单直接子目录
    const rejectVolume = path.join(tempBase, 'w12-fake-volume-' + crypto.randomBytes(4).toString('hex'));
    const outsideVolumeRepo = path.join(tempBase, 'w12-outside-repo-' + crypto.randomBytes(4).toString('hex'));
    fs.mkdirSync(rejectVolume, { mode: 0o700 });
    fs.mkdirSync(outsideVolumeRepo, { mode: 0o700 });
    assert.equal(path.dirname(rejectVolume), path.dirname(outsideVolumeRepo), '卷外目录必须与受控假卷同级');
    assert.equal(outsideVolumeRepo.startsWith(rejectVolume + path.sep), false, '卷外目录不得位于受控假卷内');
    const rejectTarget = path.join(rejectVolume, 'U-Aetheria-W12-Evidence');
    assert.throws(() => validateAutoSsd1Location(outsideVolumeRepo, rejectVolume, rejectTarget), /位置不安全/);
    assert.throws(() => validateAutoSsd1Location(WORKBENCH_ROOT, '/Volumes/SSD1', path.join(WORKBENCH_ROOT, 'evidence')), /位置不安全/);
    assert.throws(() => validateAutoSsd1Location(WORKBENCH_ROOT, '/Volumes/SSD1', '/Volumes/SSD1/U-Aetheria-Evidence-Other'), /位置不安全/);
    if (fs.realpathSync(WORKBENCH_ROOT).startsWith('/Volumes/SSD1/')) {
      const loc = validateAutoSsd1Location(WORKBENCH_ROOT, '/Volumes/SSD1', targetPath);
      assert.equal(loc.targetResolved, targetPath);
      const resolved = resolveAutoSsd1Parent({ dryRun: true });
      assert.equal(resolved.dryRun, true);
      assert.equal(resolved.created, false);
      assert.equal(resolved.real, null);
      assert.equal(fs.existsSync(targetPath), existedBefore, 'resolveAutoSsd1Parent dry-run 不写盘');
    }
    // 用受控临时假卷验证专用目录安全创建/权限/符号链接拒绝逻辑（不触碰真实 SSD1 外部位置）
    const fakeVolume = makeExternalTempDir('w12-fake-ssd1-');
    try {
      const fakeRepo = path.join(fakeVolume, 'repo');
      fs.mkdirSync(fakeRepo, { mode: 0o700 });
      const fakeTarget = path.join(fakeVolume, 'U-Aetheria-W12-Evidence');
      const planned = resolveAutoSsd1Parent({ repoRoot: fakeRepo, volumeRoot: fakeVolume, target: fakeTarget, dryRun: true });
      assert.equal(planned.planned, true);
      assert.equal(planned.created, false);
      assert.equal(fs.existsSync(fakeTarget), false, 'dry-run 不创建目录');
      const created = resolveAutoSsd1Parent({ repoRoot: fakeRepo, volumeRoot: fakeVolume, target: fakeTarget, dryRun: false });
      assert.equal(created.created, true);
      assert.equal(created.real, fakeTarget);
      const stTarget = fs.lstatSync(fakeTarget);
      assert.equal(stTarget.isDirectory(), true);
      assert.equal(stTarget.isSymbolicLink(), false);
      assert.equal(stTarget.mode & 0o777, 0o700);
      // 已存在目录复用且不重复创建
      const reused = resolveAutoSsd1Parent({ repoRoot: fakeRepo, volumeRoot: fakeVolume, target: fakeTarget, dryRun: false });
      assert.equal(reused.created, false);
      assert.equal(reused.real, fakeTarget);
      // 目标被符号链接替换后必须拒绝
      const otherDir = path.join(fakeVolume, 'other-target');
      fs.mkdirSync(otherDir, { mode: 0o700 });
      fs.rmSync(fakeTarget, { recursive: true, force: true });
      fs.symlinkSync(otherDir, fakeTarget);
      assert.throws(() => validateAutoSsd1Location(fakeRepo, fakeVolume, fakeTarget), /位置不安全/);
      assert.throws(() => resolveAutoSsd1Parent({ repoRoot: fakeRepo, volumeRoot: fakeVolume, target: fakeTarget, dryRun: false }), /位置不安全/);
    } finally {
      try { fs.rmSync(fakeVolume, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    }
    // 浏览器打开仅允许本次 127.0.0.1 本机回环页面，拒绝外网/带查询串 URL
    const openSpec = buildBrowserOpenCommand('http://127.0.0.1:43123/w12.html');
    if (process.platform === 'darwin') {
      assert.ok(openSpec);
      assert.equal(openSpec.command, '/usr/bin/open');
      assert.deepEqual(openSpec.args, ['http://127.0.0.1:43123/w12.html']);
    }
    assert.equal(buildBrowserOpenCommand('http://evil.example/w12.html'), null);
    assert.equal(buildBrowserOpenCommand('http://127.0.0.1:43123/w12.html?token=x'), null);
    assert.equal(buildBrowserOpenCommand('file:///tmp/w12.html'), null);
  } finally {
    try { fs.rmSync(tempBase, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    try { fs.rmSync(dryParentReal, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
});

test('W12 CLI 真实前台服务：真实单线/取消排队与运行中/重试/导出回读/信号清理/旧会话失效/W11_TEST_EXTERNAL_PARENT 约定', async () => {
  const parent = makeExternalTempDir('w12-cli-parent-');
  const createdEvidenceDirs = new Set();
  const testTaskIds = new Set();
  const transientBefore = transientNames();
  const stamp = crypto.randomBytes(4).toString('hex');
  const sentinels = makeSentinels(stamp);
  const sentinelNameSet = new Set(sentinels.map((x) => x.name));
  const visibleTransientNames = () => transientNames().filter((name) => !sentinelNameSet.has(name));
  let s1; let s2; let s3; let s4;
  let session1; let session2;
  try {
    // 服务 1：命令行显式安全外部父目录；真实执行 + 取消清理 + 重试 + 导出
    const server1 = spawnCenter(['--artifact-parent', parent, '--max-concurrency', '2', '--max-duration-minutes', '10']);
    s1 = server1;
    const url1 = await server1.urlPromise;
    assert.equal(url1.includes('?'), false);
    assert.equal(server1.getStdout().includes(parent), false, '启动日志不得输出个人/外部父目录绝对路径');
    assert.match(server1.getStdout(), /已配置（命令行参数/);
    session1 = await openSession(url1);
    assert.equal(url1.includes(session1.csrf), false);
    assert.equal(server1.getStdout().includes(session1.sessionValue), false);
    assert.equal(server1.getStdout().includes(session1.csrf), false);

    let { res, data } = await fetchState(session1);
    assert.equal(res.status, 200);
    assert.equal(data.tasks.length, 0, '默认不运行任何任务');
    assert.equal(data.config.w11FullPlanAvailable, true);
    assert.equal(JSON.stringify(data).includes(parent), false, '状态不得泄露外部父目录绝对路径');

    // 取消排队（独占巡检运行中）与取消运行中（真实 W09 进程树/锁/临时清理）
    const patrolRes = await fetch(session1.origin + '/api/actions', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ action: 'run-patrol' }) });
    assert.equal(patrolRes.status, 202);
    const patrolTask = (await patrolRes.json()).task;
    testTaskIds.add(patrolTask.id);
    assert.equal(patrolTask.exclusive, true);
    const lockPath = path.join(EVIDENCE_ROOT, '.w09-patrol-lock-' + patrolTask.id + '.json');
    await waitFor(() => fs.existsSync(lockPath), 5000, 'W09 真实子进程已获取任务锁');
    const queuedLineRes = await fetch(session1.origin + '/api/actions', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'A' }) });
    assert.equal(queuedLineRes.status, 202);
    const queuedLine = (await queuedLineRes.json()).task;
    testTaskIds.add(queuedLine.id);
    assert.equal(queuedLine.state, 'queued');
    assert.equal(queuedLine.waitReason, 'exclusive-running');
    const cancelQueuedRes = await fetch(session1.origin + '/api/cancel', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ taskId: queuedLine.id }) });
    assert.equal(cancelQueuedRes.status, 200);
    assert.equal((await cancelQueuedRes.json()).task.state, 'canceled');
    const cancelRunningRes = await fetch(session1.origin + '/api/cancel', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ taskId: patrolTask.id }) });
    assert.equal(cancelRunningRes.status, 200);
    assert.equal((await cancelRunningRes.json()).task.cancelRequested, true);
    const canceledPatrol = await waitTask(session1, patrolTask.id, ['canceled', 'timed-out', 'error'], 10000);
    assert.equal(canceledPatrol.state, 'canceled');
    assert.equal(canceledPatrol.outcome, 'canceled');
    assert.equal(fs.existsSync(lockPath), false, '取消后 W09 任务锁必须清理');
    await waitFor(() => JSON.stringify(visibleTransientNames()) === JSON.stringify(transientBefore), 5000, '取消后本任务临时目录/锁清理');
    assertSentinelsIntact(sentinels);

    // 真实单线 H 线小型验证 + 防重复提交 + 重试新记录
    const lineRes = await fetch(session1.origin + '/api/actions', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'H' }) });
    assert.equal(lineRes.status, 202);
    const lineTask = (await lineRes.json()).task;
    testTaskIds.add(lineTask.id);
    const lineDone = await waitTask(session1, lineTask.id, ['completed', 'error', 'timed-out'], 15000);
    assert.equal(lineDone.state, 'completed');
    assert.equal(lineDone.outcome, 'passed');
    assert.equal(lineDone.exitCode, 0);
    assert.match(lineDone.diagnosis, /H 线小型套件执行通过/);
    assert.equal(lineDone.engineering.line, 'H');
    assert.equal(lineDone.engineering.testsTotal, 4);
    assert.equal(lineDone.engineering.testsPassed, 4);
    assert.equal(lineDone.engineering.testsFailed, 0);
    assert.equal(lineDone.engineering.testsSkipped, 0);
    assert.equal(lineDone.resource.measurementTiming, 'post-run-summary');
    assert.equal(lineDone.resource.cpuAvailable, true);
    assert.equal(lineDone.resource.memoryAvailable, true);
    assert.equal(typeof lineDone.resource.cpuAvgPct, 'number');
    assert.equal(lineDone.resource.cpuAvgPct >= 0, true);
    assert.equal(typeof lineDone.resource.memoryPeakMB, 'number');
    assert.equal(lineDone.resource.memoryPeakMB > 0, true);
    assert.equal(lineDone.resource.logicalCpus > 0, true);
    assert.match(lineDone.resource.cpuBasis, /任务后|非实时/);
    assert.match(lineDone.resource.memoryBasis, /任务后|非实时|MB/);
    assert.equal(lineDone.lineSummaries.length, 1);
    assert.equal(lineDone.lineSummaries[0].line, 'H');
    assert.equal(lineDone.lineSummaries[0].testsTotal, 4);
    assert.equal(lineDone.lineSummaries[0].testsPassed, 4);
    assert.equal(lineDone.stages.length, 1);
    assert.equal(lineDone.stages[0].id, 'line');
    assert.equal(lineDone.stages[0].status, 'passed');
    (lineDone.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));
    assert.equal(lineDone.source.evidenceDirs.some((d) => /^evidence\/w12-task-w12t-[0-9a-f]{16}$/.test(d)), true);

    const retryRes = await fetch(session1.origin + '/api/retry', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ taskId: lineDone.id }) });
    assert.equal(retryRes.status, 202);
    const retryTask = (await retryRes.json()).task;
    testTaskIds.add(retryTask.id);
    assert.notEqual(retryTask.id, lineDone.id);
    assert.equal(retryTask.retriedFromTaskId, lineDone.id);
    const retryDone = await waitTask(session1, retryTask.id, ['completed', 'error', 'timed-out'], 15000);
    assert.equal(retryDone.state, 'completed');
    assert.equal(retryDone.outcome, 'passed');
    (retryDone.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));
    assert.equal(retryDone.retriedFromTaskId, lineDone.id);

    // 真实第二条线 R 线：同样复用 W07 真实判定/资源（验证至少两条真实线）
    const rRes = await fetch(session1.origin + '/api/actions', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ action: 'run-line', line: 'R' }) });
    assert.equal(rRes.status, 202);
    const rTask = (await rRes.json()).task;
    testTaskIds.add(rTask.id);
    const rDone = await waitTask(session1, rTask.id, ['completed', 'error', 'timed-out'], 15000);
    assert.equal(rDone.state, 'completed');
    assert.equal(rDone.outcome, 'passed');
    assert.equal(rDone.exitCode, 0);
    assert.equal(rDone.engineering.line, 'R');
    assert.equal(rDone.engineering.testsTotal, 6);
    assert.equal(rDone.engineering.testsPassed, 6);
    assert.equal(rDone.resource.cpuAvailable, true);
    assert.equal(rDone.resource.memoryAvailable, true);
    assert.equal(rDone.lineSummaries[0].testsTotal, 6);
    (rDone.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));

    // 真实 W09 完整多线巡检（不取消）：多线测试计数/任务后 CPU/内存资源/告警缺口摘要/校验报告来源
    const patrolFullRes = await fetch(session1.origin + '/api/actions', { method: 'POST', headers: session1.postHeaders, body: JSON.stringify({ action: 'run-patrol' }) });
    assert.equal(patrolFullRes.status, 202);
    const patrolFull = (await patrolFullRes.json()).task;
    testTaskIds.add(patrolFull.id);
    createdEvidenceDirs.add('evidence/w12-' + patrolFull.id + '-w09');
    createdEvidenceDirs.add('evidence/w12-task-' + patrolFull.id);
    const patrolDone = await waitTask(session1, patrolFull.id, ['completed', 'error', 'timed-out'], 30000);
    assert.equal(patrolDone.state, 'completed');
    assert.equal([0, 2].includes(patrolDone.exitCode), true, String(patrolDone.exitCode));
    if (patrolDone.outcome === 'passed') {
      assert.equal(patrolDone.exitCode, 0);
    } else {
      assert.match(patrolDone.diagnosis, /未确认性能变慢|确认性能回归|真实测试失败|覆盖缺口|兼容性|待跟进告警|已恢复/);
      assert.equal(patrolDone.diagnosis.includes('W09 真实多线巡检'), true);
      assert.equal(patrolDone.diagnosis.includes('W09 真实多线巡检'), true);
      assert.equal(/整线通过|不显示整线/.test(patrolDone.diagnosis), true, 'exit2 不得笼统当性能提示/整线通过');
    }
    assert.equal(patrolDone.reportSummary && patrolDone.reportSummary.source, 'w09-validated-daily-report');
    assert.equal(patrolDone.reportSummary.validated, true);
    assert.equal(typeof patrolDone.reportSummary.alertsTotal, 'number');
    assert.equal(typeof patrolDone.reportSummary.followUpCount, 'number');
    assert.equal(patrolDone.lineSummaries.length, 8);
    for (const line of ['A', 'R', 'H', 'iOS']) {
      const ls = patrolDone.lineSummaries.find((x) => x.line === line);
      assert.ok(ls, '缺少逐线摘要 ' + line);
      assert.equal(ls.source, 'w07-profile');
      assert.equal(ls.testsTotal > 0, true, line + ' testsTotal');
      assert.equal(ls.testsPassed > 0, true, line + ' testsPassed');
      assert.equal(ls.resourceAvailable, true, line + ' resourceAvailable');
      assert.equal(typeof ls.cpuAvgPct, 'number', line + ' cpu');
      assert.equal(ls.memoryPeakMB > 0, true, line + ' memory');
      assert.equal(ls.logicalCpus > 0, true, line + ' logicalCpus');
    }
    const reportFollow = patrolDone.reportSummary.followUpCount;
    if (reportFollow > 0) {
      const alerted = patrolDone.lineSummaries.filter((x) => ['A', 'R', 'H', 'iOS'].includes(x.line) && ((x.warnings || 0) + (x.failures || 0) > 0) && x.w09Alerts);
      assert.equal(alerted.length > 0, true, '待跟进告警必须映射到具体线别摘要，而不是笼统统计');
      assert.equal((patrolDone.reportSummary.failureAlerts || 0) + (patrolDone.reportSummary.warningAlerts || 0) > 0, true);
    }
    for (const line of ['V', 'T', 'D']) {
      const ls = patrolDone.lineSummaries.find((x) => x.line === line);
      assert.equal(ls.source, 'not-integrated');
      assert.equal(ls.status, 'not-run');
      assert.equal(ls.gaps, 'known-gap');
    }
    assert.equal(patrolDone.resource.measurementTiming, 'mixed-supervision-and-post-run-summary');
    assert.equal(patrolDone.resource.cpuAvailable, true);
    assert.equal(patrolDone.resource.cpuAvgPct, null, '多线任务不虚构单一 CPU 均值');
    assert.equal(patrolDone.resource.memoryAvailable, true);
    assert.equal(patrolDone.resource.memoryPeakMB, null, '多线任务不虚构单一峰值');
    assert.match(patrolDone.resource.cpuBasis, /逐线|任务后|非实时/);
    assert.match(patrolDone.resource.note, /非实时/);
    (patrolDone.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));

    // 导出快照 JSON/Markdown 并回读/校验 Schema，敏感会话信息不出现
    const exportRes = await fetch(session1.origin + '/api/tasks/' + lineDone.id + '/export.json', { headers: session1.getHeaders });
    assert.equal(exportRes.status, 200);
    assert.match(exportRes.headers.get('content-disposition'), /^attachment; filename="w12-snapshot-w12t-[0-9a-f]{16}\.json"$/);
    const exportText = await exportRes.text();
    assert.equal(exportText.includes(session1.csrf), false);
    assert.equal(exportText.includes(session1.sessionValue), false);
    assert.equal(exportText.includes(parent), false);
    const snapshot = JSON.parse(exportText);
    assert.equal(snapshot.format, W12_SNAPSHOT_FORMAT);
    assert.equal(verifyW12Snapshot(snapshot).ok, true);
    assertSchemaValid('w12-snapshot-v1.schema.json', snapshot, 'CLI exported snapshot');
    const mdRes = await fetch(session1.origin + '/api/tasks/' + lineDone.id + '/export.md', { headers: session1.getHeaders });
    assert.equal(mdRes.status, 200);
    const mdText = await mdRes.text();
    assert.match(mdText, /W12 任务脱敏快照/);
    assert.match(mdText, new RegExp(lineDone.id));
    assert.match(mdText, /资源口径（区分 W12 墙钟与任务后采样汇总）/);
    assert.match(mdText, /逐线测试\/资源\/告警缺口摘要/);
    assert.match(mdText, /4\/4 通过/);
    assert.equal(mdText.includes(session1.csrf), false);
    assert.equal(mdText.includes(session1.sessionValue), false);
    assert.equal(mdText.includes(parent), false);
    // 多线真实 W09 快照 Schema 验证（逐线摘要、阶段、资源口径）
    const patrolExportRes = await fetch(session1.origin + '/api/tasks/' + patrolDone.id + '/export.json', { headers: session1.getHeaders });
    assert.equal(patrolExportRes.status, 200);
    const patrolSnap = await patrolExportRes.json();
    assert.equal(verifyW12Snapshot(patrolSnap).ok, true);
    assertSchemaValid('w12-snapshot-v1.schema.json', patrolSnap, 'CLI multi-line snapshot');
    assert.equal(patrolSnap.task.lineSummaries.length, 8);
    assert.equal(patrolSnap.task.reportSummary.validated, true);
    const patrolMdRes = await fetch(session1.origin + '/api/tasks/' + patrolDone.id + '/export.md', { headers: session1.getHeaders });
    assert.match(await patrolMdRes.text(), /已校验报告摘要/);

    // 记录保留状态用于清理；SIGTERM 停止服务 1，退出码 143
    const state1 = (await fetchState(session1)).data;
    state1.tasks.forEach((t) => (t.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d)));
    const oldCookie = session1.cookie;
    const oldCsrf = session1.csrf;
    server1.child.kill('SIGTERM');
    const exit1 = await server1.exitPromise;
    assert.equal(exit1.code, 143);
    const out1 = server1.getStdout();
    assert.equal(out1.includes(session1.sessionValue), false);
    assert.equal(out1.includes(session1.csrf), false);
    assert.match(out1, /W12 已停止/);
    assert.equal(server1.getStderr(), '');
    await assert.rejects(() => fetch(session1.origin + '/api/state', { headers: { Cookie: oldCookie } }));

    // 服务 2：使用既有 W11_TEST_EXTERNAL_PARENT 环境约定；旧服务 cookie/csrf 必须失效；SIGINT 清理运行中 W09
    const server2 = spawnCenter(['--max-concurrency', '1'], { W11_TEST_EXTERNAL_PARENT: parent });
    s2 = server2;
    const url2 = await server2.urlPromise;
    assert.notEqual(new URL(url2).port, new URL(url1).port);
    assert.equal(server2.getStdout().includes(parent), false);
    assert.match(server2.getStdout(), /已配置（环境约定/);
    session2 = await openSession(url2);
    const oldCookieOnNew = await fetch(session2.origin + '/api/state', { headers: { Cookie: oldCookie } });
    assert.equal(oldCookieOnNew.status, 401);
    assert.equal((await oldCookieOnNew.json()).error.code, 'session-invalid');
    const oldCsrfOnNew = await fetch(session2.origin + '/api/actions', {
      method: 'POST',
      headers: { Cookie: session2.cookie, 'Content-Type': 'application/json', Origin: session2.origin, 'X-W12-CSRF': oldCsrf },
      body: JSON.stringify({ action: 'run-line', line: 'H' })
    });
    assert.equal(oldCsrfOnNew.status, 403);
    assert.equal((await oldCsrfOnNew.json()).error.code, 'csrf-invalid');
    const state2 = await fetchState(session2);
    assert.equal(state2.data.tasks.length, 0, '新服务内存状态独立，旧任务不混入');
    assert.equal(state2.data.config.w11FullPlanAvailable, true);

    const patrol2Res = await fetch(session2.origin + '/api/actions', { method: 'POST', headers: session2.postHeaders, body: JSON.stringify({ action: 'run-patrol' }) });
    assert.equal(patrol2Res.status, 202);
    const patrol2 = (await patrol2Res.json()).task;
    testTaskIds.add(patrol2.id);
    const lock2 = path.join(EVIDENCE_ROOT, '.w09-patrol-lock-' + patrol2.id + '.json');
    await waitFor(() => fs.existsSync(lock2), 5000, '服务 2 W09 子进程获取锁');
    createdEvidenceDirs.add('evidence/w12-task-' + patrol2.id);
    createdEvidenceDirs.add('evidence/w12-' + patrol2.id + '-w09');
    server2.child.kill('SIGINT');
    const exit2 = await server2.exitPromise;
    assert.equal(exit2.code, 130);
    await waitFor(() => JSON.stringify(visibleTransientNames()) === JSON.stringify(transientBefore), 6000, 'SIGINT 后子进程锁/临时目录清理');
    assert.equal(fs.existsSync(lock2), false);
    assertSentinelsIntact(sentinels);
    assert.equal(server2.getStdout().includes(session2.sessionValue), false);
    assert.equal(server2.getStdout().includes(session2.csrf), false);
    assert.equal(server2.getStderr(), '');

    // 服务 3：未配置安全外部父目录 → W11 完整计划明确拒绝，前端无法绕过
    const server3 = spawnCenter([]);
    s3 = server3;
    const url3 = await server3.urlPromise;
    assert.match(server3.getStdout(), /未配置（W11 完整计划\/恢复不可用/);
    const session3 = await openSession(url3);
    const state3 = (await fetchState(session3)).data;
    assert.equal(state3.config.w11FullPlanAvailable, false);
    const blockedW11 = await fetch(session3.origin + '/api/actions', { method: 'POST', headers: session3.postHeaders, body: JSON.stringify({ action: 'run-w11-full' }) });
    assert.equal(blockedW11.status, 409);
    assert.equal((await blockedW11.json()).error.code, 'artifact-parent-not-configured');
    assert.equal(state3.tasks.length, 0);
    server3.child.kill('SIGTERM');
    const exit3 = await server3.exitPromise;
    assert.equal(exit3.code, 143);

    // 服务 4：真实 W11 子进程运行中，SIGTERM 关闭服务；实时阶段已出现 + 取消清理本任务锁/临时，不误删同前缀哨兵
    const server4 = spawnCenter(['--artifact-parent', parent, '--max-concurrency', '1', '--max-duration-minutes', '10']);
    s4 = server4;
    const url4 = await server4.urlPromise;
    const session4 = await openSession(url4);
    const w11Res4 = await fetch(session4.origin + '/api/actions', { method: 'POST', headers: session4.postHeaders, body: JSON.stringify({ action: 'run-w11-full' }) });
    assert.equal(w11Res4.status, 202);
    const w11Task4 = (await w11Res4.json()).task;
    testTaskIds.add(w11Task4.id);
    createdEvidenceDirs.add('evidence/w12-' + w11Task4.id + '-w11');
    createdEvidenceDirs.add('evidence/w12-task-' + w11Task4.id);
    const w11Live = await waitFor(async () => {
      const { data } = await fetchState(session4);
      const t = data.tasks.find((x) => x.id === w11Task4.id);
      if (!t || t.state !== 'running') return null;
      const stageStarted = t.events.some((ev) => ev.type === 'task-stage' && ev.stage === 'local-checks' && ev.status === 'running');
      const lockExists = fs.existsSync(path.join(EVIDENCE_ROOT, '.w11-lock-' + crypto.createHash('sha256').update('w11-local-pipeline').digest('hex').slice(0, 24) + '.json'));
      return stageStarted && lockExists ? t : null;
    }, 12000, 'W11 真实子进程运行中阶段与锁');
    assert.equal(w11Live.stages.some((st) => st.id === 'local-checks' && (st.status === 'running' || st.status === 'queued')), true);
    assert.equal(w11Live.liveStage && ['queued', 'running'].includes(w11Live.liveStage.status), true);
    const w11LockPath = path.join(EVIDENCE_ROOT, '.w11-lock-' + crypto.createHash('sha256').update('w11-local-pipeline').digest('hex').slice(0, 24) + '.json');
    server4.child.kill('SIGTERM');
    const exit4 = await server4.exitPromise;
    assert.equal(exit4.code, 143);
    await waitFor(() => JSON.stringify(visibleTransientNames()) === JSON.stringify(transientBefore), 8000, 'W11 服务关闭后本任务锁/临时清理');
    assert.equal(fs.existsSync(w11LockPath), false, 'W11 取消/服务关闭后本任务锁不得残留');
    assertSentinelsIntact(sentinels);
    assert.equal(server4.getStdout().includes(session4.sessionValue), false);
    assert.equal(server4.getStdout().includes(session4.csrf), false);
    assert.equal(server4.getStderr(), '');
  } finally {
    for (const s of [s1, s2, s3, s4]) {
      if (s && s.child.exitCode === null && s.child.signalCode === null) {
        try { s.child.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
      }
      if (s) { try { await Pexit(s); } catch (error) { /* 已退出 */ } }
    }
    for (const id of testTaskIds) {
      createdEvidenceDirs.add('evidence/w12-task-' + id);
      createdEvidenceDirs.add('evidence/w12-' + id + '-w09');
      createdEvidenceDirs.add('evidence/w12-' + id + '-w11');
    }
    cleanupEvidenceDirs(createdEvidenceDirs);
    cleanupSentinels(sentinels);
    // 仅清理本测试自建的精确父目录/哨兵；不扫描或删除其他同前缀/历史文件
    try { fs.rmSync(parent, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
});

async function Pexit(s) {
  if (!s) return;
  if (s.child.exitCode !== null || s.child.signalCode !== null) return;
  await Promise.race([s.exitPromise, tick(200)]);
}
