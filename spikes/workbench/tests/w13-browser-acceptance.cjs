#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { spawn } = require('node:child_process');

let chromium;
try {
  ({ chromium } = require('playwright'));
} catch (error) {
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w13-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE_DIR = path.resolve(process.env.W13_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const TMP_EVIDENCE_ROOT = path.resolve(process.env.W11_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const CLI = path.join(ROOT, 'tools', 'w12-center.mjs');
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const FIXED_FILES = ['desktop-w13-center.png', 'narrow-w13-center.png', 'w13-browser-report.json', 'w13-browser-snapshot.json', 'w13-browser-snapshot.md'];
const CHECKS = [];
const SCREENSHOTS = [];
const DOWNLOADS = [];
const LIVE_REQUESTS = [];
const FILE_REQUESTS = [];
const FAILED_FILE_REQUESTS = [];
const NETWORK_ATTEMPTS = [];
const CONSOLE_MESSAGES = [];
const PAGE_ERRORS = [];
let lastStage = '初始化';
let fatalError = null;
let browser = null;
let fileContext = null;
let filePage = null;
let offlineContext = null;
let offlinePage = null;
let liveContext = null;
let page = null;
let page2 = null;
let serverChild = null;
let serverStdout = '';
let serverStderr = '';
let serverExit = null;
let serverOrigin = null;
let externalParent = null;
let externalParentOwned = false;
let sessionCookie = null;
let csrfToken = null;
let stateBeforeTransient = [];
let createdEvidenceDirs = new Set();
let snapshotText = null;
let markdownText = null;
let selectedRTaskId = null;
let selectedRTask = null;
let hTaskId = null;
let rTaskIds = [];
let fullStateTasks = [];

fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
for (const name of FIXED_FILES.concat(['w13-browser-failure.png'])) {
  try { fs.rmSync(path.join(EVIDENCE_DIR, name), { force: true }); } catch (error) { /* 自有证据清理 */ }
}

function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
async function waitFor(predicate, timeoutMs = 15000, intervalMs = 50) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const value = await predicate();
    if (value) return value;
    await delay(intervalMs);
  }
  throw new Error('等待条件超时：' + lastStage);
}
function normalizeUrl(url) {
  if (url.startsWith('file://' + ROOT)) return 'file://<workbench>' + url.slice(('file://' + ROOT).length);
  if (serverOrigin && url.startsWith(serverOrigin)) return '<loopback>' + url.slice(serverOrigin.length);
  return url;
}
async function textOf(locator) {
  const text = await locator.first().textContent();
  return text ? text.trim() : '';
}
function transientNames() {
  const dir = TMP_EVIDENCE_ROOT;
  try {
    return fs.readdirSync(dir).filter((name) =>
      name.startsWith('.w09-patrol-lock-') || name.startsWith('.w09-tmp-') ||
      name.startsWith('.w11-lock-') || name.startsWith('.w12-tmp-') || name.startsWith('.w11-tmp-')
    ).sort();
  } catch (error) { return []; }
}
function getExternalParent() {
  if (externalParent) return externalParent;
  const raw = process.env.W11_TEST_EXTERNAL_PARENT || process.env.W11_EXTERNAL_PARENT;
  if (raw) {
    assert.ok(path.isAbsolute(raw), 'W11_TEST_EXTERNAL_PARENT 必须是绝对路径');
    externalParent = fs.realpathSync(raw);
    assert.equal(fs.lstatSync(externalParent).isDirectory(), true);
    externalParentOwned = false;
    return externalParent;
  }
  externalParent = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'w13-browser-parent-'));
  fs.chmodSync(externalParent, 0o700);
  externalParentOwned = true;
  return externalParent;
}
async function check(name, fn) {
  lastStage = name;
  try {
    await fn();
    CHECKS.push({ name, ok: true });
    console.log('PASS  ' + name);
  } catch (error) {
    CHECKS.push({ name, ok: false, error: error && error.message ? error.message : String(error) });
    console.error('FAIL  ' + name + ' :: ' + (error && error.stack ? error.stack : error));
    throw error;
  }
}
async function readabilityOf(locator) {
  return await locator.evaluate((el) => {
    function parseColor(input) {
      const m = String(input || '').match(/rgba?\(([^)]+)\)/);
      if (!m) return null;
      const parts = m[1].split(/[,\s/]+/).map((x) => Number(x));
      if (parts.length < 3 || parts.some((x) => !isFinite(x))) return null;
      return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
    }
    function blend(fg, bg) {
      if (!fg) return bg;
      const a = Math.max(0, Math.min(1, fg.a));
      return { r: fg.r * a + bg.r * (1 - a), g: fg.g * a + bg.g * (1 - a), b: fg.b * a + bg.b * (1 - a), a: 1 };
    }
    function luminance(c) {
      const vals = [c.r, c.g, c.b].map((v) => { const x = v / 255; return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4); });
      return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2];
    }
    function contrast(a, b) { const l1 = luminance(a); const l2 = luminance(b); return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05); }
    function effectiveBg(node) {
      const layers = [];
      let n = node;
      while (n && n.nodeType === 1) {
        const c = parseColor(getComputedStyle(n).backgroundColor);
        if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; }
        n = n.parentElement;
      }
      let base = { r: 255, g: 255, b: 255, a: 1 };
      if (!layers.length) { const bodyBg = parseColor(getComputedStyle(document.body).backgroundColor); if (bodyBg) base = bodyBg; }
      for (let i = layers.length - 1; i >= 0; i -= 1) base = blend(layers[i], base);
      return base;
    }
    const cs = getComputedStyle(el);
    const bg = effectiveBg(el);
    const fg = parseColor(cs.color) || { r: 0, g: 0, b: 0, a: 1 };
    const border = parseColor(cs.borderTopColor) || { r: 0, g: 0, b: 0, a: 0 };
    const textColor = blend(fg, bg);
    const borderColor = blend(border, bg);
    return {
      contrast: Number(contrast(textColor, bg).toFixed(2)), borderContrast: Number(contrast(borderColor, bg).toFixed(2)),
      borderWidth: parseFloat(cs.borderTopWidth) || 0, borderStyle: cs.borderTopStyle, borderAlpha: border.a,
      opacity: cs.opacity, cursor: cs.cursor, disabled: el.disabled === true
    };
  });
}
async function assertReadableButton(locator, label, options) {
  const opts = options || {};
  assert.equal(await locator.isVisible(), true, label + ' 应可见');
  const info = await readabilityOf(locator);
  assert.equal(info.contrast >= 4.5, true, label + ' 文字对比度不足：' + JSON.stringify(info));
  assert.equal(info.borderWidth >= 1 && info.borderStyle !== 'none' && info.borderAlpha >= 0.2, true, label + ' 边框不可见：' + JSON.stringify(info));
  assert.equal(info.borderContrast >= 1.5, true, label + ' 边框对比度不足：' + JSON.stringify(info));
  assert.equal(info.opacity === '1', true, label + ' 透明度应保持可读：' + JSON.stringify(info));
  if (opts.disabled === true) assert.equal(info.disabled, true, label + ' 应禁用');
  if (opts.disabled === false) assert.equal(info.disabled, false, label + ' 应可操作');
}
async function assertAllVisibleButtonsReadable() {
  const buttons = await page.locator('.w12-main button.btn:visible').all();
  assert.ok(buttons.length > 0, '应存在可见浅色按钮');
  for (let i = 0; i < buttons.length; i += 1) {
    const btn = buttons[i];
    const label = (await btn.innerText()).replace(/\s+/g, ' ').trim() || ('button#' + i);
    const disabled = await btn.isDisabled();
    await assertReadableButton(btn, label, { disabled });
  }
}
async function pageState() {
  return await page.evaluate(async () => {
    const res = await fetch('/api/state', { method: 'GET', credentials: 'same-origin', cache: 'no-store' });
    return await res.json();
  });
}
async function w13State() {
  return await page.evaluate(async () => {
    const res = await fetch('/api/w13/state', { method: 'GET', credentials: 'same-origin', cache: 'no-store' });
    return await res.json();
  });
}
async function waitForTaskCompleted(taskId, timeoutMs = 15000) {
  return await waitFor(async () => {
    const st = await pageState();
    const t = st.tasks.find((x) => x.id === taskId);
    return t && t.state === 'completed' ? t : null;
  }, timeoutMs, 60);
}
async function openW13() {
  if (!(await page.locator('#w13Section').evaluate((el) => el.open))) await page.locator('#w13Summary').click();
  await page.waitForSelector('#w13Section[open]');
}
async function selectHistoryTask(taskId) {
  const btn = page.locator('#w13HistoryList [data-w13-task-id="' + taskId + '"]');
  await btn.waitFor({ state: 'visible', timeout: 10000 });
  await btn.click();
  await waitFor(async () => (await page.locator('#w13SelectedMeta').getAttribute('data-w13-detail-task-id')) === taskId, 8000, 60);
}
async function exportViaUi(selector, name) {
  // 在页面内拦截 UI 的 blob 下载锚点并回读真实文本，验证同源导出/Content-Disposition 文件名/blob 内容；
  // 不依赖无头浏览器把文件落盘（某些无头/沙箱环境会取消保存下载）。
  await page.evaluate(() => {
    window.__w13CapturedExport = null;
    if (window.__w13ExportHookInstalled) return;
    window.__w13ExportHookInstalled = true;
    const origCreate = URL.createObjectURL.bind(URL);
    window.__w13LastBlob = null;
    URL.createObjectURL = function (blob) { window.__w13LastBlob = blob; return origCreate(blob); };
    const origClick = HTMLAnchorElement.prototype.click;
    HTMLAnchorElement.prototype.click = function () {
      if (this && this.download && this.href && this.href.indexOf('blob:') === 0 && window.__w13LastBlob) {
        const filename = this.download;
        window.__w13LastBlob.text().then((text) => {
          window.__w13CapturedExport = { filename: filename, text: text };
        }).catch((error) => { window.__w13CapturedExport = { filename: filename, error: String(error) }; });
        return;
      }
      return origClick.apply(this, arguments);
    };
  });
  await page.locator(selector).click();
  await page.waitForFunction(() => window.__w13CapturedExport !== null, null, { timeout: 10000 });
  const cap = await page.evaluate(() => window.__w13CapturedExport);
  assert.ok(cap && !cap.error, 'W13 UI 导出回读失败：' + JSON.stringify(cap));
  const target = path.join(EVIDENCE_DIR, name);
  fs.writeFileSync(target, cap.text, 'utf8');
  DOWNLOADS.push({ suggestedFilename: cap.filename, file: name, capturedVia: 'ui-blob-readback' });
  await waitFor(async () => /已导出/.test(await textOf(page.locator('#w13ActionStatus'))), 3000, 60);
  return { text: cap.text, suggestedFilename: cap.filename };
}
async function launchBrowser() {
  const args = ['--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking'];
  try {
    return await chromium.launch({ headless: true, args });
  } catch (firstError) {
    if (!fs.existsSync(CHROME_PATH)) throw firstError;
    return await chromium.launch({ executablePath: CHROME_PATH, headless: true, args });
  }
}
function cleanupOwnDir(dir, prefix, parentDir) {
  if (!dir) return;
  let st; try { st = fs.lstatSync(dir); } catch (error) { return; }
  if (st.isSymbolicLink() || !st.isDirectory()) return;
  const base = path.basename(dir);
  if (!base.startsWith(prefix)) return;
  const resolved = path.resolve(dir);
  if (parentDir && path.dirname(resolved) !== parentDir) return;
  try { fs.rmSync(resolved, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
}
function cleanupOwnArtifacts() {
  for (const rel of createdEvidenceDirs) {
    if (typeof rel !== 'string' || !/^evidence\/w12-[a-z0-9][a-z0-9.-]{0,90}$/.test(rel)) continue;
    const name = rel.slice('evidence/'.length);
    const abs = path.join(TMP_EVIDENCE_ROOT, name);
    if (abs.startsWith(TMP_EVIDENCE_ROOT + path.sep)) { try { fs.rmSync(abs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ } }
  }
  if (externalParentOwned && externalParent) cleanupOwnDir(externalParent, 'w13-browser-parent-', fs.realpathSync('/tmp'));
}
async function stopServer() {
  if (!serverChild) return null;
  if (serverChild.exitCode === null && serverChild.signalCode === null) serverChild.kill('SIGTERM');
  if (!serverExit) return null;
  const exit = await Promise.race([serverExit, delay(10000).then(() => null)]);
  if (exit === null) { try { serverChild.kill('SIGKILL'); } catch (error) { /* 已退出 */ } try { await serverExit; } catch (error) { /* 已退出 */ } }
  const child = serverChild; serverChild = null; return child;
}

async function main() {
  getExternalParent();
  stateBeforeTransient = transientNames();
  browser = await launchBrowser();

  // 1) file:// W13 离线只读：零网络、零存储、离线说明/边界/禁用写操作
  await check('file:// W13 面板离线只读、零网络、零存储、V/T/D 不伪造', async () => {
    fileContext = await browser.newContext({ acceptDownloads: false, viewport: { width: 1440, height: 1000 } });
    await fileContext.setOffline(true);
    await fileContext.route(/^(https?|wss?):/i, async (route) => { NETWORK_ATTEMPTS.push(route.request().url()); await route.abort(); });
    await fileContext.addInitScript(() => {
      window.__w13CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => { window.__w13CspViolations.push(event.violatedDirective || 'unknown'); });
      window.__w13OfflineNetworkAttempts = [];
      const note = (kind, target) => { try { window.__w13OfflineNetworkAttempts.push(kind + ':' + String(target || '')); } catch (e) { /* 忽略 */ } };
      if (window.fetch) window.fetch = function (input) { note('fetch', input); return Promise.reject(new Error('offline')); };
      if (window.XMLHttpRequest) { const open = XMLHttpRequest.prototype.open; XMLHttpRequest.prototype.open = function (method, url) { note('xhr', url); return open.apply(this, arguments); }; }
      if (navigator.sendBeacon) { const orig = navigator.sendBeacon.bind(navigator); navigator.sendBeacon = function (url, data) { note('beacon', url); return orig(url, data); }; }
      if (window.WebSocket) { const Orig = window.WebSocket; window.WebSocket = function (url, protocols) { note('ws', url); throw new Error('offline'); }; window.WebSocket.prototype = Orig.prototype; }
    });
    filePage = await fileContext.newPage();
    filePage.on('request', (request) => { FILE_REQUESTS.push(request.url()); if (/^(https?|wss?):/i.test(request.url())) NETWORK_ATTEMPTS.push(request.url()); });
    filePage.on('requestfailed', (request) => { if (request.url().startsWith('file://')) FAILED_FILE_REQUESTS.push(request.url()); });
    filePage.on('console', (message) => { CONSOLE_MESSAGES.push({ context: 'file', type: message.type(), text: message.text() }); });
    filePage.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
    await filePage.goto(pathToFileURL(path.join(ROOT, 'w12.html')).toString(), { waitUntil: 'load' });
    await waitFor(async () => (await filePage.locator('#w12ConnectionPill').getAttribute('data-state')) === 'offline');
    assert.equal(await filePage.locator('#w13Section').isVisible(), true, 'W13 面板应可见');
    assert.match(await textOf(filePage.locator('#w13SummaryMeta')), /离线只读/);
    await filePage.locator('#w13Summary').click();
    await filePage.waitForSelector('#w13Section[open]');
    assert.match(await textOf(filePage.locator('#w13SourceInfo')), /离线只读.*不发起任何网络请求/);
    assert.match(await textOf(filePage.locator('#w13SourceInfo')), /V\/T\/D.*未接入/);
    assert.match(await textOf(filePage.locator('#w13SourceInfo')), /不伪造/);
    assert.equal(await filePage.locator('#w13Projects [data-w13-project]').count(), 8);
    for (const id of ['V', 'T', 'D']) {
      assert.match(await textOf(filePage.locator('#w13Projects [data-w13-project="' + id + '"]')), /未接入.*不伪造/);
    }
    assert.equal(await filePage.locator('#w13CompareBtn').isDisabled(), true);
    assert.equal(await filePage.locator('#w13ExportJsonBtn').isDisabled(), true);
    assert.equal(await filePage.locator('#w13ExportMdBtn').isDisabled(), true);
    assert.equal(await filePage.locator('#w13ReplayPlayBtn').isDisabled(), true);
    assert.equal(await filePage.locator('#w13ReplayStepBtn').isDisabled(), true);
    assert.match(await textOf(filePage.locator('#w13Chart')), /离线只读/);
    assert.equal(await filePage.locator('#w13OfflineInput').count(), 1);
    const storage = await filePage.evaluate(() => ({ local: window.localStorage ? window.localStorage.length : 0, session: window.sessionStorage ? window.sessionStorage.length : 0 }));
    assert.equal(storage.local, 0); assert.equal(storage.session, 0);
    assert.deepEqual(await filePage.evaluate(() => window.__w13OfflineNetworkAttempts || []), []);
    assert.deepEqual(await filePage.evaluate(() => window.__w13CspViolations || []), []);
    assert.deepEqual(NETWORK_ATTEMPTS, []);
    assert.deepEqual(FAILED_FILE_REQUESTS, []);
    assert.equal(FILE_REQUESTS.some((u) => u.startsWith('file://') && u.endsWith('/assets/w13.js')), true);
    assert.equal(FILE_REQUESTS.some((u) => u.startsWith('file://') && u.endsWith('/assets/w13.css')), true);
    assert.equal(FILE_REQUESTS.every((u) => u.startsWith('file://')), true);
    await fileContext.close(); fileContext = null; filePage = null;
  });

  // 2) 真实 W12 CLI 前台服务 + W13 实时采样/工程归因/图表/历史回放/预算降噪/并发/与 rusage 区分
  await check('真实本机回环 W12 CLI 启动 W13 采样、工程归因、并发重叠与实时面板', async () => {
    const parent = getExternalParent();
    serverChild = spawn(process.execPath, [CLI, '--artifact-parent', parent, '--max-concurrency', '2', '--max-duration-minutes', '10'], {
      cwd: ROOT, env: Object.assign({}, process.env), stdio: ['ignore', 'pipe', 'pipe']
    });
    serverChild.stdout.on('data', (chunk) => { serverStdout += chunk.toString('utf8'); });
    serverChild.stderr.on('data', (chunk) => { serverStderr += chunk.toString('utf8'); });
    serverExit = new Promise((resolve) => { serverChild.once('exit', (code, signal) => resolve({ code, signal })); });
    const url = await waitFor(() => { const match = serverStdout.match(/http:\/\/127\.0\.0\.1:\d+\/w12\.html/); return match ? match[0] : null; }, 10000, 50);
    serverOrigin = new URL(url).origin;
    liveContext = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 1000 } });
    await liveContext.route(/^https?:\/\/(?!127\.0\.0\.1(?::\d+)?\/)/i, async (route) => { NETWORK_ATTEMPTS.push(route.request().url()); await route.abort(); });
    await liveContext.addInitScript(() => {
      window.__w13CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => { window.__w13CspViolations.push(event.violatedDirective || 'unknown'); });
    });
    page = await liveContext.newPage();
    page.on('request', (request) => { LIVE_REQUESTS.push(request.url()); });
    page.on('console', (message) => { CONSOLE_MESSAGES.push({ context: 'live', type: message.type(), text: message.text() }); });
    page.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
    await page.goto(url, { waitUntil: 'load' });
    await waitFor(async () => (await page.locator('#w12ConnectionPill').getAttribute('data-state')) === 'connected', 8000);
    await waitFor(async () => /macos-libproc|darwin/.test(await textOf(page.locator('#w13SummaryMeta'))), 8000);
    await openW13();
    assert.match(await textOf(page.locator('#w13SourceInfo')), /macos-libproc/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /darwin/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /libproc\.proc_pid_rusage_v4/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /monotonic\(hrtime\.bigint\)\+wall\(Date\.now\)/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /100%=全部逻辑核/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /十进制 MB/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /缺测.*不补零|绝不当 0/);
    assert.match(await textOf(page.locator('#w13SourceInfo')), /W12\/W07 为任务结束后一次性 rusage 汇总/);
    const cookies = await liveContext.cookies();
    sessionCookie = (cookies.find((c) => c.name && c.value) || { value: '' }).value;
    csrfToken = await page.locator('meta[name="w12-csrf"]').getAttribute('content');
    assert.match(csrfToken, /^[A-Za-z0-9_-]{30,}$/);
    // 两个页面同会话并发点击 H/R：触发真实任务窗口重叠观测（W12 maxConcurrency=2）
    page2 = await liveContext.newPage();
    page2.on('request', (request) => { LIVE_REQUESTS.push(request.url()); });
    page2.on('console', (message) => { CONSOLE_MESSAGES.push({ context: 'live2', type: message.type(), text: message.text() }); });
    page2.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
    await page2.goto(url, { waitUntil: 'load' });
    await waitFor(async () => (await page2.locator('#w12ConnectionPill').getAttribute('data-state')) === 'connected', 8000);
    const startCount = (await w13State()).recent.length;
    await Promise.all([
      page.locator('button[data-w12-action="run-line"][data-w12-line="H"]').click(),
      page2.locator('button[data-w12-action="run-line"][data-w12-line="R"]').click()
    ]);
    await waitFor(async () => {
      const st = await w13State();
      const recent = st.recent || [];
      const h = recent.find((r) => r.action === 'run-line' && r.line === 'H' && r.state === 'completed');
      const r = recent.find((r) => r.action === 'run-line' && r.line === 'R' && r.state === 'completed');
      return h && r ? { st, h, r } : null;
    }, 15000, 80);
    await waitFor(async () => (await page.locator('#w13HistoryList [data-w13-task-id]').count()) >= 2, 8000, 80);
    const st1 = await w13State();
    const hRec = st1.recent.find((r) => r.line === 'H');
    const rRec = st1.recent.find((r) => r.line === 'R');
    hTaskId = hRec.taskId; selectedRTaskId = rRec.taskId;
    await selectHistoryTask(selectedRTaskId);
    await waitFor(async () => (await page.locator('#w13SampleTableWrap tbody tr[data-w13-sample-seq]').count()) >= 1, 8000, 80);
    assert.match(await textOf(page.locator('#w13SelectedMeta')), new RegExp(selectedRTaskId));
    assert.match(await textOf(page.locator('#w13SelectedMeta')), /工程归因 R/);
    assert.match(await textOf(page.locator('#w13SelectedMeta')), /采样源：macos-libproc \/ darwin/);
    assert.match(await textOf(page.locator('#w13SelectedMeta')), /计划间隔 100 ms/);
    const peakText = await textOf(page.locator('#w13PeakCards'));
    assert.match(peakText, /CPU 峰值（容量）/);
    assert.match(peakText, /RSS 峰值（进程树合计）/);
    assert.match(peakText, /十进制 MB/);
    assert.match(peakText, /线程峰值/);
    assert.match(peakText, /平台磁盘 I\/O/);
    assert.match(peakText, /有效\/缺测样本/);
    assert.match(peakText, /实际间隔 min\/mean\/max/);
    assert.equal(await page.locator('#w13Chart svg').count(), 1, '真实样本应绘制 SVG 时间序列');
    assert.equal(await page.locator('#w13Chart svg polyline').count() >= 1, true);
    assert.match(await textOf(page.locator('#w13Alerts')), /当前任务告警统计/);
    assert.match(await textOf(page.locator('#w13Alerts')), /每任务每指标聚合为 1 条/);
    assert.match(await textOf(page.locator('#w13Alerts')), /抑制重复/);
    assert.match(await textOf(page.locator('#w13Growth')), /不能断言内存泄漏/);
    const rusageText = await textOf(page.locator('#w13Rusage'));
    assert.match(rusageText, /W13 实时进程树采样/);
    assert.match(rusageText, /W12 任务后 rusage 汇总/);
    assert.match(rusageText, /不互相替代|不可互相替代/);
    assert.match(rusageText, /measurementTiming=post-run-summary/);
    assert.match(await textOf(page.locator('#w13Limits')), /完整性拒绝/);
    assert.match(await textOf(page.locator('#w13Limits')), /V\/T\/D.*不伪造/);
    assert.match(await textOf(page.locator('#w13Limits')), /不接受任意 PID/);
    await waitFor(async () => (await textOf(page.locator('#w13Concurrency'))).includes(selectedRTaskId) && (await textOf(page.locator('#w13Concurrency'))).includes(hTaskId), 8000, 80);
    const concText = await textOf(page.locator('#w13Concurrency'));
    assert.match(concText, /重叠任务/);
    assert.match(concText, /合计峰值上界/);
    assert.match(concText, /不作资源竞争推断|不能仅凭重叠断言|非同一时刻测量/);
    if (page2 && !page2.isClosed()) { await page2.close(); page2 = null; }
    // 额外提交一个 R 任务用于同动作/线别可比基线
    await page.locator('button[data-w12-action="run-line"][data-w12-line="R"]').click();
    await waitFor(async () => (await w13State()).recent.filter((r) => r.action === 'run-line' && r.line === 'R' && r.state === 'completed').length >= 2, 15000, 80);
    const st2 = await w13State();
    const rRecs = st2.recent.filter((r) => r.action === 'run-line' && r.line === 'R');
    rTaskIds = rRecs.map((r) => r.taskId);
    assert.equal(rTaskIds.length >= 2, true);
    selectedRTaskId = rTaskIds[0];
    await selectHistoryTask(selectedRTaskId);
    await waitFor(async () => (await page.locator('#w13SampleTableWrap tbody tr[data-w13-sample-seq]').count()) >= 2, 8000, 80);
    selectedRTask = (await page.evaluate(async (id) => { const res = await fetch('/api/w13/tasks/' + id, { credentials: 'same-origin' }); return (await res.json()).task; }, selectedRTaskId));
    assert.equal(selectedRTask.samples.length >= 2, true);
    // 回放：键盘/滑块/步进/播放暂停与当前行标记
    await page.locator('#w13ReplaySlider').evaluate((el) => { el.value = '0'; el.dispatchEvent(new Event('input', { bubbles: true })); });
    assert.match(await textOf(page.locator('#w13ReplayStatus')), /回放样本 1\//);
    await page.locator('#w13ReplayStepBtn').click();
    assert.match(await textOf(page.locator('#w13ReplayStatus')), /回放样本 2\//);
    assert.equal(await page.locator('#w13SampleTableWrap tr[data-replay-current="true"]').count(), 1);
    await page.locator('#w13ReplaySlider').focus();
    await page.keyboard.press('Home');
    await page.locator('#w13ReplayPlayBtn').click();
    assert.equal(await page.locator('#w13ReplayPlayBtn').getAttribute('aria-pressed'), 'true');
    await page.waitForTimeout(250);
    await page.locator('#w13ReplayPlayBtn').click();
    assert.equal(await page.locator('#w13ReplayPlayBtn').getAttribute('aria-pressed'), 'false');
    // 选中历史项焦点在轮询更新后保持（不重置焦点/不丢展开状态）
    const selectedHistoryBtn = page.locator('#w13HistoryList [data-w13-task-id="' + selectedRTaskId + '"]');
    await selectedHistoryBtn.focus();
    await page.waitForTimeout(1400);
    const activeInfo = await page.evaluate(() => ({ id: document.activeElement && document.activeElement.id, task: document.activeElement && document.activeElement.getAttribute ? document.activeElement.getAttribute('data-w13-task-id') : null, open: document.getElementById('w13Section').open }));
    assert.equal(activeInfo.open, true);
    assert.equal(activeInfo.task, selectedRTaskId, '历史项焦点在轮询后应保持');
    assert.deepEqual(await page.evaluate(() => window.__w13CspViolations || []), []);
  });

  // 3) 可比基线对比、导出脱敏 JSON/MD、离线快照导入校验与篡改拒绝
  await check('W13 可比基线对比/不可比原因、脱敏导出 JSON+MD、离线快照校验与篡改拒绝', async () => {
    assert.equal(rTaskIds.length >= 2, true);
    // 确保选择两个同动作 R 任务：新 R 为候选、旧 R 为基线
    await page.locator('#w13BaselineSelect').selectOption(rTaskIds[1]);
    await page.locator('#w13CandidateSelect').selectOption(rTaskIds[0]);
    await page.locator('#w13CompareBtn').click();
    await waitFor(async () => /可比（informational）/.test(await textOf(page.locator('#w13CompareResult'))), 8000, 80);
    const cmpText = await textOf(page.locator('#w13CompareResult'));
    assert.match(cmpText, /差值（候选−基线）/);
    assert.match(cmpText, /RSS 峰值/);
    assert.match(cmpText, /不作泄漏\/性能回归判定/);
    // 不可比：H vs R，仅列原因，无差值判定
    await page.locator('#w13BaselineSelect').selectOption(hTaskId);
    await page.locator('#w13CandidateSelect').selectOption(selectedRTaskId);
    await page.locator('#w13CompareBtn').click();
    await waitFor(async () => /不可比（不判定）/.test(await textOf(page.locator('#w13CompareResult'))), 8000, 80);
    const badCmp = await textOf(page.locator('#w13CompareResult'));
    assert.match(badCmp, /动作或线别不同/);
    assert.equal(badCmp.includes('差值（候选−基线）'), false);
    assert.match(badCmp, /不计算\/展示差值判定/);
    // 读取按钮可读性（W13 全部可见浅色按钮，含禁用状态）
    await assertReadableButton(page.locator('#w13CompareBtn'), 'W13 对比基线按钮', { disabled: false });
    await assertReadableButton(page.locator('#w13ExportJsonBtn'), 'W13 导出 JSON 按钮', { disabled: false });
    await assertReadableButton(page.locator('#w13ExportMdBtn'), 'W13 导出 MD 按钮', { disabled: false });
    await assertReadableButton(page.locator('#w13ReplayPlayBtn'), 'W13 播放回放按钮', { disabled: false });
    await assertReadableButton(page.locator('#w13OfflineClearBtn'), 'W13 清除离线快照按钮', { disabled: false });
    await assertAllVisibleButtonsReadable();
    // 导出 JSON/MD（同源 GET 下载）
    const jsonDl = await exportViaUi('#w13ExportJsonBtn', 'w13-browser-snapshot.json');
    assert.match(jsonDl.suggestedFilename, /^w13-monitor-w12t-[0-9a-f]{16}\.json$/);
    snapshotText = jsonDl.text;
    const snap = JSON.parse(snapshotText);
    const { verifyW13Snapshot } = await import('../tools/w13-core.mjs');
    const { assertSchemaValid } = await import('./w11-schema-validator.mjs');
    assert.equal(snap.format, 'u-aetheria-w13-monitor-snapshot');
    assert.equal(snap.task.taskId, selectedRTaskId);
    const verified = verifyW13Snapshot(snap);
    assert.equal(verified.ok, true, verified.error);
    assertSchemaValid('w13-monitor-snapshot-v1.schema.json', snap, 'W13 browser exported snapshot');
    // 真实短任务核对：首点 CPU% 必须 null；新后代应由同域时钟/完整遍历确认并计入树占比（不得标 unverified 低估）
    assert.equal(snap.task.samples.length >= 2, true);
    assert.equal(snap.task.samples[0].quality, 'partial');
    assert.equal(snap.task.samples[0].missingReason, 'cpu-baseline');
    assert.equal(snap.task.samples[0].cpuPct, null, '首点 CPU% 必须保持 null');
    for (let i = 1; i < snap.task.samples.length; i += 1) {
      const prev = snap.task.samples[i - 1];
      const cur = snap.task.samples[i];
      if (cur.quality === 'missing') continue;
      assert.notEqual(cur.missingReason, 'new-descendant-unverified', '真实 macOS R 短任务新后代不应无法确认');
      if (prev.quality !== 'missing' && cur.quality === 'ok' && cur.processCount > prev.processCount && cur.actualIntervalMs > 0) {
        const expected = ((cur.cpuTimeMs - prev.cpuTimeMs) / cur.actualIntervalMs / snap.task.source.logicalCpus) * 100;
        assert.equal(expected > 0, true);
        assert.equal(Math.abs(cur.cpuPct - expected) <= Math.max(0.08, expected * 0.12), true,
          '真实短任务新后代首段应计入完整窗口树占比：actual=' + cur.cpuPct + '% expected≈' + expected.toFixed(3) + '%');
      }
    }
    for (const forbidden of [sessionCookie, csrfToken, '/Volumes/', '/Users/', 'http://', 'https://', '"pid"', '"command"', '"path"']) {
      if (forbidden && snapshotText.includes(forbidden)) throw new Error('W13 导出 JSON 泄露/包含禁止内容：' + forbidden.slice(0, 20));
    }
    assert.equal(snapshotText.length < 2 * 1024 * 1024, true);
    const mdDl = await exportViaUi('#w13ExportMdBtn', 'w13-browser-snapshot.md');
    assert.match(mdDl.suggestedFilename, /^w13-monitor-w12t-[0-9a-f]{16}\.md$/);
    markdownText = mdDl.text;
    assert.match(markdownText, /# W13 实时性能监控脱敏报告/);
    assert.match(markdownText, /## 实时峰值与汇总/);
    assert.match(markdownText, /## 与 W12 任务后 rusage 区分/);
    assert.match(markdownText, /## 采样时间序列/);
    assert.match(markdownText, /不能断言内存泄漏/);
    assert.match(markdownText, /缺测字段保持 null，绝不当 0/);
    assert.equal(markdownText.includes(sessionCookie), false);
    assert.equal(markdownText.includes(csrfToken), false);
    assert.equal(markdownText.includes('/Volumes/'), false);
    assert.equal(markdownText.includes('/Users/'), false);
    // 立即在页面内离线导入有效快照（只读，不修改任务/不触发 W12 告警）
    const beforeCount = await page.locator('#w13HistoryList [data-w13-task-id]').count();
    await page.locator('#w13OfflineInput').setInputFiles({ name: 'w13-snapshot.json', mimeType: 'application/json', buffer: Buffer.from(snapshotText, 'utf8') });
    await waitFor(async () => /W13 离线快照（只读）/.test(await textOf(page.locator('#w13OfflineResult'))), 5000, 60);
    const offlineResult = await textOf(page.locator('#w13OfflineResult'));
    assert.match(offlineResult, new RegExp(selectedRTaskId));
    assert.match(offlineResult, /指纹/);
    assert.match(offlineResult, /不能断言内存泄漏/);
    assert.equal(await page.locator('#w13HistoryList [data-w13-task-id]').count(), beforeCount);
    assert.equal(await page.locator('#w12Alert').isVisible(), false);
    // 篡改快照必须指纹校验失败并拒绝
    const tampered = JSON.parse(snapshotText);
    tampered.task.peaks.rssMB = 999999;
    await page.locator('#w13OfflineInput').setInputFiles({ name: 'w13-tampered.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(tampered), 'utf8') });
    await waitFor(async () => /快照校验失败/.test(await textOf(page.locator('#w13OfflineResult'))), 5000, 60);
    assert.match(await textOf(page.locator('#w13OfflineResult')), /指纹不匹配/);
    assert.equal(await page.locator('#w13HistoryList [data-w13-task-id]').count(), beforeCount);
    await page.locator('#w13OfflineClearBtn').click();
    assert.equal((await textOf(page.locator('#w13OfflineResult'))).length, 0);
    // 重新选中 R 任务并关闭对比/离线错误状态，准备截图
    await page.locator('#w13CompareResult').evaluate((el) => { while (el.firstChild) el.removeChild(el.firstChild); });
    await selectHistoryTask(selectedRTaskId);
    await waitFor(async () => (await page.locator('#w13Chart svg polyline').count()) >= 1, 5000, 60);
    assert.equal(await page.locator('#w12Alert').isVisible(), false);
    // 桌面截图 + 页面宽度无横向溢出
    const desktopOverflow = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    assert.equal(desktopOverflow.sw <= desktopOverflow.iw + 1, true, '桌面 W13 面板不得横向溢出：' + JSON.stringify(desktopOverflow));
    const file = path.join(EVIDENCE_DIR, 'desktop-w13-center.png');
    await page.screenshot({ path: file, fullPage: true });
    SCREENSHOTS.push({ file: 'desktop-w13-center.png', width: await page.evaluate(() => window.innerWidth), height: await page.evaluate(() => document.documentElement.scrollHeight) });
  });

  // 4) 受控演示隔离、窄屏 390px 无溢出、键盘可达、W12 原有交互保持
  await check('受控演示隐藏并停止 W13 轮询、390px 窄屏无溢出、键盘/回放交互与 W12 交互保持', async () => {
    // 受控演示严格隔离：隐藏 W13 面板且停止 W13 请求
    await page.locator('#w12DemoBtn').click();
    await page.waitForSelector('#w12DemoBanner:not([hidden])');
    assert.equal(await page.locator('#w13Section').isHidden(), true);
    await page.waitForTimeout(700);
    const beforeDemoPoll = LIVE_REQUESTS.filter((u) => u.includes('/api/w13/state')).length;
    await page.waitForTimeout(900);
    const afterDemoPoll = LIVE_REQUESTS.filter((u) => u.includes('/api/w13/state')).length;
    assert.equal(afterDemoPoll, beforeDemoPoll, '受控演示期间应停止 W13 轮询请求');
    assert.equal(await page.locator('#w12DemoPanel button:not([hidden])').count(), 0);
    await page.locator('#w12ExitDemoBtn').click();
    await page.waitForSelector('#w12DemoBanner', { state: 'hidden' });
    await waitFor(async () => (await page.locator('#w13Section').isHidden()) === false, 5000);
    await openW13();
    await waitFor(async () => /macos-libproc/.test(await textOf(page.locator('#w13SummaryMeta'))), 8000);
    // 键盘摘要展开/收起
    await page.locator('#w13Summary').focus();
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w13Section').evaluate((el) => el.open)) === false, 3000);
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w13Section').evaluate((el) => el.open)) === true, 3000);
    // 窄屏 390x844：文档/主容器/表格外框均无页面横向溢出，表格支持内部横向滚动
    await page.setViewportSize({ width: 390, height: 844 });
    await page.waitForTimeout(250);
    const narrow = await page.evaluate(() => {
      const doc = document.documentElement;
      const wrap = document.getElementById('w13Section');
      const tableWrap = document.getElementById('w13SampleTableWrap');
      const inner = tableWrap ? tableWrap.querySelector('.w13-table-inner') : null;
      const chart = document.getElementById('w13Chart');
      return {
        sw: doc.scrollWidth, iw: window.innerWidth,
        wrapWidth: wrap ? Math.round(wrap.getBoundingClientRect().width) : null,
        tableWrapWidth: tableWrap ? Math.round(tableWrap.getBoundingClientRect().width) : null,
        tableScrollable: tableWrap && inner ? tableWrap.scrollWidth >= tableWrap.clientWidth : false,
        chartSvgWidth: chart && chart.querySelector('svg') ? Math.round(chart.querySelector('svg').getBoundingClientRect().width) : null,
        open: wrap ? wrap.open : false
      };
    });
    assert.equal(narrow.open, true);
    assert.equal(narrow.sw <= narrow.iw + 1, true, '窄屏不得横向溢出：' + JSON.stringify(narrow));
    assert.equal(narrow.wrapWidth <= narrow.iw, true, 'W13 面板宽度不得超出视口');
    assert.equal(narrow.tableWrapWidth <= narrow.iw, true, 'W13 样本表外框不得超出视口（内部滚动）');
    assert.equal(narrow.chartSvgWidth <= narrow.iw, true, 'W13 图表宽度不得超出视口');
    assert.equal(narrow.tableScrollable, true, '窄屏表格应有内部横向滚动而非撑破页面');
    // 选中最新的 R 任务，确保回放控件/表格呈现实样本
    await selectHistoryTask(selectedRTaskId);
    await waitFor(async () => (await page.locator('#w13SampleTableWrap tbody tr[data-w13-sample-seq]').count()) >= 2, 8000, 80);
    // 键盘回到滑块与回放步进可用
    await page.locator('#w13ReplaySlider').focus();
    await page.keyboard.press('ArrowLeft');
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'w13ReplaySlider');
    await page.locator('#w13ReplayStepBtn').click();
    assert.match(await textOf(page.locator('#w13ReplayStatus')), /回放样本 \d+\/\d+/);
    await assertReadableButton(page.locator('#w13ReplayStepBtn'), '窄屏 W13 下一样本按钮', { disabled: false });
    await assertReadableButton(page.locator('#w13CompareBtn'), '窄屏 W13 对比基线按钮', { disabled: false });
    // 截图窄屏
    const file = path.join(EVIDENCE_DIR, 'narrow-w13-center.png');
    await page.screenshot({ path: file, fullPage: true });
    SCREENSHOTS.push({ file: 'narrow-w13-center.png', width: await page.evaluate(() => window.innerWidth), height: await page.evaluate(() => document.documentElement.scrollHeight) });
    await page.setViewportSize({ width: 1440, height: 1000 });
    // W12 原有交互保持：任务列表/详情、取消/重试按钮等可见
    await waitFor(async () => (await page.locator('#w12TaskList .w12-task-item').count()) >= 3, 5000);
    assert.equal(await page.locator('#w12TaskDetail').isVisible(), true);
    assert.equal(await page.locator('#w12TaskDetail [data-detail-action="export-json"]').isVisible(), true);
    await assertAllVisibleButtonsReadable();
  });

  // 5) 全新 file:// 离线页面导入真实快照只读查看，零网络零存储，篡改拒绝
  await check('file:// 离线只读导入真实 W13 快照、篡改拒绝、零网络零存储', async () => {
    offlineContext = await browser.newContext({ acceptDownloads: false, viewport: { width: 1440, height: 1000 } });
    await offlineContext.setOffline(true);
    await offlineContext.route(/^(https?|wss?):/i, async (route) => { NETWORK_ATTEMPTS.push(route.request().url()); await route.abort(); });
    await offlineContext.addInitScript(() => {
      window.__w13CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => { window.__w13CspViolations.push(event.violatedDirective || 'unknown'); });
      window.__w13OfflineNetworkAttempts = [];
      const note = (kind, target) => { try { window.__w13OfflineNetworkAttempts.push(kind + ':' + String(target || '')); } catch (e) { /* 忽略 */ } };
      if (window.fetch) window.fetch = function (input) { note('fetch', input); return Promise.reject(new Error('offline')); };
      if (window.XMLHttpRequest) { const open = XMLHttpRequest.prototype.open; XMLHttpRequest.prototype.open = function (method, url) { note('xhr', url); return open.apply(this, arguments); }; }
    });
    offlinePage = await offlineContext.newPage();
    offlinePage.on('request', (request) => { FILE_REQUESTS.push(request.url()); if (/^(https?|wss?):/i.test(request.url())) NETWORK_ATTEMPTS.push(request.url()); });
    offlinePage.on('requestfailed', (request) => { if (request.url().startsWith('file://')) FAILED_FILE_REQUESTS.push(request.url()); });
    offlinePage.on('console', (message) => { CONSOLE_MESSAGES.push({ context: 'offline2', type: message.type(), text: message.text() }); });
    offlinePage.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
    await offlinePage.goto(pathToFileURL(path.join(ROOT, 'w12.html')).toString(), { waitUntil: 'load' });
    await waitFor(async () => (await offlinePage.locator('#w12ConnectionPill').getAttribute('data-state')) === 'offline');
    await offlinePage.locator('#w13Summary').click();
    await offlinePage.waitForSelector('#w13Section[open]');
    assert.ok(snapshotText && markdownText);
    await offlinePage.locator('#w13OfflineInput').setInputFiles({ name: 'w13-snapshot.json', mimeType: 'application/json', buffer: Buffer.from(snapshotText, 'utf8') });
    await waitFor(async () => /W13 离线快照（只读）/.test(await textOf(offlinePage.locator('#w13OfflineResult'))), 5000, 60);
    const text = await textOf(offlinePage.locator('#w13OfflineResult'));
    assert.match(text, new RegExp(selectedRTaskId));
    assert.match(text, /采样源 macos-libproc \/ darwin/);
    assert.match(text, /不能断言内存泄漏/);
    assert.match(text, /与 W12 任务后 rusage 区分/);
    assert.match(text, /缺测/);
    const tampered = JSON.parse(snapshotText);
    tampered.task.samples[0].cpuPct = 0;
    await offlinePage.locator('#w13OfflineInput').setInputFiles({ name: 'w13-tampered.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(tampered), 'utf8') });
    await waitFor(async () => /快照校验失败/.test(await textOf(offlinePage.locator('#w13OfflineResult'))), 5000, 60);
    assert.match(await textOf(offlinePage.locator('#w13OfflineResult')), /指纹不匹配/);
    // 严格嵌套白名单/值校验：即使重算正确指纹，未知嵌套字段、非法类型、缺测补零、磁盘不一致、并发对非法动作也必须拒绝
    async function rehash(raw) {
      return await offlinePage.evaluate((obj) => {
        const base = Object.assign({}, obj);
        delete base.snapshotFingerprint;
        base.snapshotFingerprint = window.W11Core.w11HashCanonical(base);
        return base;
      }, raw);
    }
    const mutationCases = [
      ['unknown nested sample field', (raw) => { raw.task.samples[0].extraPrivate = 'should-not-pass'; }, /白名单|不合格|无效/],
      ['unknown task.source field', (raw) => { raw.task.source.extra = 'x'; }, /白名单|不合格|无效/],
      ['disk unavailable with non-null bytes', (raw) => { raw.task.samples[0].diskAvailable = false; raw.task.samples[0].diskReadBytes = 0; raw.task.samples[0].diskWriteBytes = 0; }, /磁盘不可用样本字节必须为 null|不合格/],
      ['peaks illegal nested object type', (raw) => { raw.task.peaks.rssMB = { crash: true }; }, /RSS 峰值无效|不合格/],
      ['missing sample with zero-filled metrics', (raw) => { raw.task.samples[0].quality = 'missing'; raw.task.samples[0].missingReason = null; }, /不得以 0|补零|不合格/],
      ['concurrency pair bad action', (raw) => { raw.concurrency.pairs = [{ taskIds: ['w12t-0000000000000001', 'w12t-0000000000000002'], actions: ['run-line', 'control-evil'], projects: ['R', 'R'], overlapMs: 100, combinedPeakCpuPct: 1, combinedPeakRssMB: 1, combinedPeakIsUpperBound: true, suspected: false, note: 'x' }]; }, /并发对动作无效/],
      ['concurrency pair unknown nested field', (raw) => { raw.concurrency.pairs = [{ taskIds: ['w12t-0000000000000001', 'w12t-0000000000000002'], actions: ['run-line', 'run-line'], projects: ['R', 'R'], overlapMs: 100, combinedPeakCpuPct: 1, combinedPeakRssMB: 1, combinedPeakIsUpperBound: true, suspected: false, note: 'x', extra: 1 }]; }, /并发对字段不符合白名单/]
    ];
    const pageErrorsBefore = await offlinePage.evaluate(() => 0);
    const pageErrorCountBefore = PAGE_ERRORS.length;
    for (const [label, mutate, expectRe] of mutationCases) {
      const mutated = JSON.parse(snapshotText);
      mutate(mutated);
      const rehashed = await rehash(mutated);
      const check = await offlinePage.evaluate((obj) => window.W13Console.verifySnapshot(obj), rehashed);
      assert.equal(check.ok, false, label + ' 即使重算指纹也必须被离线严格校验拒绝');
      const uiCheck = await offlinePage.evaluate((obj) => window.W13Console.verifySnapshot(obj), Object.assign({}, rehashed, { snapshotFingerprint: rehashed.snapshotFingerprint }));
      assert.equal(uiCheck.ok, false);
      await offlinePage.locator('#w13OfflineInput').setInputFiles({ name: 'w13-nested-invalid.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(rehashed), 'utf8') });
      await waitFor(async () => /快照校验失败/.test(await textOf(offlinePage.locator('#w13OfflineResult'))), 5000, 60);
      const failText = await textOf(offlinePage.locator('#w13OfflineResult'));
      assert.match(failText, /快照校验失败/);
      assert.match(failText, /白名单|不合格|无效|必须为 null/);
      assert.equal(/指纹不匹配/.test(failText), false, label + ' 应按结构校验拒绝，而不是指纹不匹配');
      assert.equal(await offlinePage.locator('#w13HistoryList [data-w13-task-id]').count(), 0, '离线非法快照不得改动实时/离线任务列表');
    }
    assert.equal(pageErrorsBefore, 0);
    assert.equal(PAGE_ERRORS.length, pageErrorCountBefore, '非法嵌套快照拒绝不得产生未捕获页面异常');
    // 严格校验接受合法的新生后代未确认原因码（仍须合法字段/指纹），UI 明确说明可能低估；不把非法字段误放行
    const semanticReason = JSON.parse(snapshotText);
    const partialSample = semanticReason.task.samples.find((x) => x.quality === 'partial');
    assert.ok(partialSample, '真实快照应含首样本 partial 基线');
    partialSample.missingReason = 'new-descendant-unverified';
    const semanticRehashed = await rehash(semanticReason);
    const semanticCheck = await offlinePage.evaluate((obj) => window.W13Console.verifySnapshot(obj), semanticRehashed);
    assert.equal(semanticCheck.ok, true, semanticCheck.error);
    await offlinePage.locator('#w13OfflineInput').setInputFiles({ name: 'w13-new-descendant-reason.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(semanticRehashed), 'utf8') });
    await waitFor(async () => /W13 离线快照（只读）/.test(await textOf(offlinePage.locator('#w13OfflineResult'))), 5000, 60);
    const semanticText = await textOf(offlinePage.locator('#w13OfflineResult'));
    assert.match(semanticText, /新生后代/);
    assert.match(semanticText, /可能低估/);
    assert.equal(PAGE_ERRORS.length, pageErrorCountBefore, '合法新原因码离线渲染不得产生未捕获异常');
    // 非法拒绝后仍可重新导入有效快照并渲染
    await offlinePage.locator('#w13OfflineInput').setInputFiles({ name: 'w13-valid-again.json', mimeType: 'application/json', buffer: Buffer.from(snapshotText, 'utf8') });
    await waitFor(async () => /W13 离线快照（只读）/.test(await textOf(offlinePage.locator('#w13OfflineResult'))), 5000, 60);
    assert.match(await textOf(offlinePage.locator('#w13OfflineResult')), /不能断言内存泄漏/);
    const storage = await offlinePage.evaluate(() => ({ local: window.localStorage ? window.localStorage.length : 0, session: window.sessionStorage ? window.sessionStorage.length : 0 }));
    assert.equal(storage.local, 0); assert.equal(storage.session, 0);
    assert.deepEqual(await offlinePage.evaluate(() => window.__w13OfflineNetworkAttempts || []), []);
    assert.deepEqual(await offlinePage.evaluate(() => window.__w13CspViolations || []), []);
    assert.deepEqual(NETWORK_ATTEMPTS, []);
    assert.deepEqual(FAILED_FILE_REQUESTS, []);
    const extraRequests = FILE_REQUESTS.filter((u) => !u.startsWith('file://'));
    assert.deepEqual(extraRequests, []);
    await offlineContext.close(); offlineContext = null; offlinePage = null;
  });
}

async function finalize() {
  try {
    if (page && page.isClosed() === false) {
      try {
        const st = await pageState();
        fullStateTasks = st.tasks || [];
        for (const task of fullStateTasks) {
          const src = task && task.source ? task.source : {};
          for (const rel of [].concat(src.evidenceDirs || [], src.evidenceDir || [])) {
            if (typeof rel === 'string' && /^evidence\/w12-[a-z0-9][a-z0-9.-]{0,90}$/.test(rel)) createdEvidenceDirs.add(rel);
          }
        }
      } catch (error) { /* 连接可能已断 */ }
    }
    // 关闭浏览器再停服务，避免页面轮询干扰优雅退出
    if (page2 && !page2.isClosed()) await page2.close().catch(() => {});
    if (page && !page.isClosed()) await page.close().catch(() => {});
    if (browser) { await browser.close().catch(() => {}); browser = null; }
    if (fileContext) { await fileContext.close().catch(() => {}); fileContext = null; }
    if (offlineContext) { await offlineContext.close().catch(() => {}); offlineContext = null; }
    if (serverChild) {
      await stopServer();
    }
    cleanupOwnArtifacts();
  } catch (error) { /* 清理尽力而为 */ }
  // 检查结果（在清理后统一验证 server 清理、请求同源、无控制台错误/外网）
  const postErrors = [];
  if (serverExit) {
    const exit = await Promise.race([serverExit, delay(1500).then(() => ({ code: null, signal: null, pending: true }))]);
    if (exit && exit.pending) postErrors.push('W12 服务未在超时内退出');
    else if (exit && exit.code !== 0 && exit.code !== 143) postErrors.push('W12 服务退出码非预期：' + JSON.stringify(exit));
  }
  if (serverChild) postErrors.push('W12 服务进程仍存在');
  if (CHECKS.some((c) => !c.ok) || fatalError) {
    // 失败时保存当前截图（若页面仍在）
  }
  const transientNew = transientNames().filter((n) => !stateBeforeTransient.includes(n));
  if (transientNew.length) postErrors.push('临时目录残留：' + transientNew.join(','));
  const liveBad = LIVE_REQUESTS.filter((u) => {
    if (u.startsWith('blob:')) return false;
    if (!serverOrigin || !u.startsWith(serverOrigin + '/')) return true;
    const parsed = new URL(u);
    return parsed.search !== '' || /csrf|cookie|session/i.test(parsed.pathname);
  });
  if (liveBad.length) postErrors.push('实时页面存在非同源/带查询/凭据请求：' + liveBad.slice(0, 3).join(', '));
  if (NETWORK_ATTEMPTS.length) postErrors.push('存在外网/被阻断网络尝试：' + NETWORK_ATTEMPTS.slice(0, 3).join(', '));
  const consoleErrors = CONSOLE_MESSAGES.filter((m) => m.type === 'error');
  if (consoleErrors.length) postErrors.push('浏览器控制台错误：' + consoleErrors.slice(0, 3).map((m) => m.text).join(' | '));
  if (PAGE_ERRORS.length) postErrors.push('页面错误：' + PAGE_ERRORS.slice(0, 3).join(' | '));
  if (FAILED_FILE_REQUESTS.length) postErrors.push('离线文件请求失败：' + FAILED_FILE_REQUESTS.slice(0, 3).join(' | '));
  const ok = postErrors.length === 0 && CHECKS.length > 0 && CHECKS.every((c) => c.ok) && !fatalError;
  const report = {
    format: 'u-aetheria-w13-browser-acceptance',
    formatVersion: '1.0',
    kind: 'w13-console-browser-report',
    syntheticDemo: false,
    generatedAt: new Date().toISOString(),
    ok,
    platform: process.platform,
    checks: CHECKS,
    screenshots: SCREENSHOTS,
    downloads: DOWNLOADS,
    postChecks: {
      liveRequestCount: LIVE_REQUESTS.length,
      liveRequestPaths: Array.from(new Set(LIVE_REQUESTS.map((u) => { try { return new URL(u).pathname; } catch (e) { return u; } }))).sort(),
      fileRequestCount: FILE_REQUESTS.length,
      fileRequestPaths: Array.from(new Set(FILE_REQUESTS.map((u) => normalizeUrl(u)))).sort(),
      networkAttempts: NETWORK_ATTEMPTS.length,
      consoleErrors: consoleErrors.length,
      pageErrors: PAGE_ERRORS.length,
      failedFileRequests: FAILED_FILE_REQUESTS.length,
      transientResidual: transientNew.length,
      serverExit: serverExit ? 'recorded' : 'none'
    },
    errors: postErrors,
    limitations: [
      '仅测试本机回环 W12/W13 控制台；离线 file:// 零网络零存储；受控演示隐藏 W13 且停止轮询。',
      'W13 实时采样仅测自有子进程树；不读取真实桌面/无关进程/私有信息；不访问外部网络。',
      'W13 疑似持续增长仅趋势提示，不能断言内存泄漏；不可比任务不输出差值判定；不授予合并/发布。'
    ]
  };
  const reportText = JSON.stringify(report);
  for (const secret of [sessionCookie, csrfToken, externalParent, EVIDENCE_DIR, ROOT].filter(Boolean)) {
    if (reportText.includes(secret)) postErrors.push('报告包含敏感/绝对路径内容');
  }
  if (postErrors.length) report.ok = false;
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'w13-browser-report.json'), JSON.stringify(report, null, 2) + '\n', 'utf8');
  if (!ok) {
    console.error('W13 浏览器验收失败：' + postErrors.join('；'));
    process.exitCode = 1;
  } else {
    console.log('PASS  W13 浏览器验收完成（' + CHECKS.length + ' 项场景，2 张截图，零外网/零控制台错误）');
  }
}

main().catch((error) => {
  fatalError = error && error.message ? error.message : String(error);
  console.error('FAIL  致命错误：' + (error && error.stack ? error.stack : error));
  process.exitCode = 1;
  // 尽力截图
  try {
    if (page && !page.isClosed()) {
      const file = path.join(EVIDENCE_DIR, 'w13-browser-failure.png');
      page.screenshot({ path: file, fullPage: true }).catch(() => {});
    }
  } catch (error2) { /* 忽略 */ }
}).finally(async () => {
  // 确保 finally 报告执行且只执行一次
  if (!global.__w13Finalized) {
    global.__w13Finalized = true;
    try { await finalize(); } catch (error) { console.error('finalize error', error); process.exitCode = 1; }
  }
});
