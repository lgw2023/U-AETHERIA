#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { pathToFileURL } = require('node:url');
const { spawn, spawnSync } = require('node:child_process');

let chromium;
try {
  ({ chromium } = require('playwright'));
} catch (error) {
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w12-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE_DIR = path.resolve(process.env.W12_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const TMP_EVIDENCE_ROOT = path.resolve(process.env.W11_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const CLI = path.join(ROOT, 'tools', 'w12-center.mjs');
// W11 真实 local-checks/synthetic 耗时随本机负载波动（外部日志仍在生成时不应被短超时取消）：
// 使用有界但足时的等待窗口，保留运行中实时/跨轮询上下文/刷新续看/完结全部断言。
const W11_EARLY_STAGE_WAIT_MS = 20000;
const W11_FULL_PROGRESS_WAIT_MS = 90000;
const W11_FULL_TASK_WAIT_MS = 180000;
const W11_VERIFY_WAIT_MS = 60000;
const W11_RESUME_START_WAIT_MS = 30000;
const W11_RESUME_TASK_WAIT_MS = 120000;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const STAMP = String(process.pid) + '-' + Date.now().toString(36);
const INPUT_DIR = path.join(EVIDENCE_DIR, '.w12-browser-inputs-' + STAMP);
const FIXED_EXPORTS = [
  'desktop-w12-center.png', 'narrow-w12-center.png', 'w12-browser-report.json',
  'w12-browser-snapshot.json', 'w12-browser-snapshot.md',
  'w12-browser-w11-receipt.json', 'w12-browser-w11-receipt.md'
];
const CHECKS = [];
const SCREENSHOTS = [];
const DOWNLOADS = [];
const LIVE_REQUESTS = [];
const FILE_REQUESTS = [];
const NETWORK_ATTEMPTS = [];
const CONSOLE_MESSAGES = [];
const PAGE_ERRORS = [];
const FAILED_FILE_REQUESTS = [];
let lastStage = '初始化';
let fatalError = null;
let browser = null;
let fileContext = null;
let filePage = null;
let liveContext = null;
let page = null;
let serverChild = null;
let serverStdout = '';
let serverStderr = '';
let serverUrl = null;
let serverOrigin = null;
let serverExit = null;
let externalParent = null;
let externalParentOwned = false;
let sessionCookieValue = null;
let csrfValue = null;
let stateBeforeTransient = [];
let w11Task = null;

fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
for (const name of FIXED_EXPORTS.concat(['w12-browser-failure.png'])) {
  try { fs.rmSync(path.join(EVIDENCE_DIR, name), { force: true }); } catch (error) { /* 自有证据清理 */ }
}

function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
function sha256(text) { return crypto.createHash('sha256').update(String(text), 'utf8').digest('hex'); }
function parseSnapshotText(text) { return JSON.parse(text); }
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
async function textOf(selector) {
  const text = await page.locator(selector).first().textContent();
  return text ? text.trim() : '';
}
async function innerTextOf(selector) {
  const text = await page.locator(selector).first().innerText();
  return text.replace(/\s+/g, ' ').trim();
}
async function fileTextOf(selector) {
  const text = await filePage.locator(selector).first().textContent();
  return text ? text.trim() : '';
}
async function screenshot(name) {
  const file = path.join(EVIDENCE_DIR, name);
  await page.screenshot({ path: file, fullPage: true });
  SCREENSHOTS.push({ file: name, width: await page.evaluate(() => window.innerWidth), height: await page.evaluate(() => document.documentElement.scrollHeight) });
}
async function check(name, fn) {
  lastStage = name;
  try {
    await fn();
    CHECKS.push({ name: name, ok: true });
    console.log('PASS  ' + name);
  } catch (error) {
    CHECKS.push({ name: name, ok: false, error: error && error.message ? error.message : String(error) });
    console.error('FAIL  ' + name + ' :: ' + (error && error.stack ? error.stack : error));
    throw error;
  }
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
  externalParent = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'w12-browser-parent-'));
  fs.chmodSync(externalParent, 0o700);
  externalParentOwned = true;
  return externalParent;
}
async function pageState() {
  return await page.evaluate(async () => {
    const res = await fetch('/api/state', { method: 'GET', credentials: 'same-origin', cache: 'no-store' });
    return await res.json();
  });
}
async function waitForTask(predicate, timeoutMs = 30000) {
  return await waitFor(async () => {
    const state = await pageState();
    const task = state.tasks.find(predicate);
    return task && ['completed', 'error', 'canceled', 'timed-out'].includes(task.state) ? task : null;
  }, timeoutMs, 100);
}
async function selectTask(taskId) {
  const item = page.locator('#w12TaskList .w12-task-item[data-task-id="' + taskId + '"]');
  await item.waitFor({ state: 'visible', timeout: 8000 });
  await item.click();
  await waitFor(async () => {
    const id = await page.locator('#w12TaskDetail').getAttribute('data-detail-task-id');
    return id === taskId || (await page.locator('#w12TaskDetail').innerText()).includes(taskId);
  }, 3000, 50);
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
      const vals = [c.r, c.g, c.b].map((v) => {
        const x = v / 255;
        return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
      });
      return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2];
    }
    function contrast(a, b) {
      const l1 = luminance(a); const l2 = luminance(b);
      return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    }
    function effectiveBg(node) {
      const layers = [];
      let n = node;
      while (n && n.nodeType === 1) {
        const c = parseColor(getComputedStyle(n).backgroundColor);
        if (c && c.a > 0) {
          layers.push(c);
          if (c.a >= 1) break;
        }
        n = n.parentElement;
      }
      let base = { r: 255, g: 255, b: 255, a: 1 };
      if (!layers.length) {
        const bodyBg = parseColor(getComputedStyle(document.body).backgroundColor);
        if (bodyBg) base = bodyBg;
      }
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
      text: cs.color, rawBackground: cs.backgroundColor, background: 'rgb(' + Math.round(bg.r) + ', ' + Math.round(bg.g) + ', ' + Math.round(bg.b) + ')',
      border: cs.borderTopColor, borderWidth: parseFloat(cs.borderTopWidth) || 0, borderStyle: cs.borderTopStyle,
      borderAlpha: border.a, opacity: cs.opacity, cursor: cs.cursor, disabled: el.disabled === true,
      contrast: Number(contrast(textColor, bg).toFixed(2)),
      borderContrast: Number(contrast(borderColor, bg).toFixed(2))
    };
  });
}

async function assertReadableButton(locator, label, options) {
  const opts = options || {};
  assert.equal(await locator.isVisible(), true, label + ' 应可见');
  const info = await readabilityOf(locator);
  assert.equal(info.contrast >= 4.5, true, label + ' 文字对比度不足（需≥4.5）：' + JSON.stringify(info));
  assert.equal(info.borderWidth >= 1 && info.borderStyle !== 'none' && info.borderAlpha >= 0.2, true, label + ' 边框不可见：' + JSON.stringify(info));
  assert.equal(info.borderContrast >= 1.5, true, label + ' 边框对比度不足：' + JSON.stringify(info));
  assert.equal(info.opacity === '1', true, label + ' 透明度应保持文字可读：' + JSON.stringify(info));
  if (opts.disabled === true) {
    assert.equal(info.disabled, true, label + ' 应为禁用状态');
    assert.equal(info.cursor, 'not-allowed', label + ' 禁用按钮应显示 not-allowed：' + JSON.stringify(info));
  } else if (opts.disabled === false) {
    assert.equal(info.disabled, false, label + ' 应为可操作状态');
  }
  return info;
}

async function assertAllLightButtonsReadable() {
  const buttons = await page.locator('.w12-main button.btn:visible').all();
  assert.ok(buttons.length > 0, '应存在可见浅色容器按钮');
  for (let i = 0; i < buttons.length; i += 1) {
    const btn = buttons[i];
    const label = (await btn.innerText()).replace(/\s+/g, ' ').trim() || ('button#' + i);
    const disabled = await btn.isDisabled();
    await assertReadableButton(btn, '浅色按钮[' + label + ']', { disabled });
  }
}

async function assertInteractiveButtonStyles(locator, label) {
  const before = await readabilityOf(locator);
  await locator.hover();
  const hovered = await locator.evaluate((el) => ({ background: getComputedStyle(el).backgroundColor, border: getComputedStyle(el).borderTopColor, color: getComputedStyle(el).color }));
  assert.notEqual(hovered.background, before.rawBackground, label + ' hover 背景应变化：' + JSON.stringify({ before, hovered }));
  await locator.focus();
  const focus = await locator.evaluate((el) => {
    const cs = getComputedStyle(el);
    return { outlineStyle: cs.outlineStyle, outlineWidth: parseFloat(cs.outlineWidth) || 0, outlineColor: cs.outlineColor };
  });
  assert.equal(focus.outlineStyle, 'solid', label + ' 键盘焦点应有实线轮廓：' + JSON.stringify(focus));
  assert.equal(focus.outlineWidth >= 2, true, label + ' 焦点轮廓宽度不足：' + JSON.stringify(focus));
  assert.match(focus.outlineColor, /rgb\(36, 93, 135\)|rgb\(255, 199, 178\)/, label + ' 焦点轮廓颜色：' + JSON.stringify(focus));
}

async function exportAndSave(selector, filename) {
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.locator(selector).click()
  ]);
  const target = path.join(EVIDENCE_DIR, filename);
  await download.saveAs(target);
  DOWNLOADS.push({ suggestedFilename: download.suggestedFilename(), file: filename });
  return fs.readFileSync(target, 'utf8');
}
function cleanupOwnDir(dir, prefix, parentDir) {
  if (!dir) return;
  let st;
  try { st = fs.lstatSync(dir); } catch (error) { return; }
  if (st.isSymbolicLink() || !st.isDirectory()) return;
  const base = path.basename(dir);
  if (!base.startsWith(prefix)) return;
  const resolved = path.resolve(dir);
  if (parentDir && path.dirname(resolved) !== parentDir) return;
  try { fs.rmSync(resolved, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
}
let createdEvidenceDirs = new Set();
function cleanupBrowserArtifacts() {
  cleanupOwnDir(INPUT_DIR, '.w12-browser-inputs-');
  for (const rel of createdEvidenceDirs) {
    if (typeof rel !== 'string' || !/^evidence\/w12-[a-z0-9][a-z0-9.-]{0,90}$/.test(rel)) continue;
    const name = rel.slice('evidence/'.length);
    const abs = path.join(TMP_EVIDENCE_ROOT, name);
    if (abs.startsWith(TMP_EVIDENCE_ROOT + path.sep)) {
      try { fs.rmSync(abs, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    }
  }
  if (externalParentOwned && externalParent) {
    cleanupOwnDir(externalParent, 'w12-browser-parent-', fs.realpathSync('/tmp'));
  }
}
async function stopServer(signal) {
  if (!serverChild) return null;
  if (serverChild.exitCode === null && serverChild.signalCode === null) {
    serverChild.kill(signal);
  }
  if (!serverExit) return null;
  const exit = await Promise.race([serverExit, delay(8000).then(() => null)]);
  if (exit === null) {
    try { serverChild.kill('SIGKILL'); } catch (error) { /* 已退出 */ }
    try { await serverExit; } catch (error) { /* 已退出 */ }
  }
  const child = serverChild;
  serverChild = null;
  return child;
}

async function main() {
  getExternalParent();
  stateBeforeTransient = transientNames();

  browser = await chromium.launch({
    executablePath: fs.existsSync(CHROME_PATH) ? CHROME_PATH : undefined,
    headless: true,
    args: ['--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking']
  });

  // 1) file:// 工作台 W12 静态入口 + W12 页面直接 file:// 离线打开：零网络、只读禁用、受控演示/离线查看可用
  fileContext = await browser.newContext({ acceptDownloads: false, viewport: { width: 1440, height: 1000 } });
  await fileContext.setOffline(true);
  await fileContext.route(/^(https?|wss?):/i, async (route) => {
    NETWORK_ATTEMPTS.push(route.request().url());
    await route.abort();
  });
  await fileContext.addInitScript(() => {
    window.__w12CspViolations = [];
    document.addEventListener('securitypolicyviolation', (event) => {
      window.__w12CspViolations.push({ directive: event.violatedDirective || 'unknown' });
    });
    window.__w12OfflineNetworkAttempts = [];
    const note = (kind, target) => { try { window.__w12OfflineNetworkAttempts.push(kind + ':' + String(target || '')); } catch (e) { /* 忽略 */ } };
    if (window.fetch) window.fetch = function (input) { note('fetch', input); return Promise.reject(new Error('offline')); };
    if (window.XMLHttpRequest) {
      const open = XMLHttpRequest.prototype.open;
      XMLHttpRequest.prototype.open = function (method, url) { note('xhr', url); return open.apply(this, arguments); };
    }
    if (window.WebSocket) window.WebSocket = function (url) { note('ws', url); throw new Error('offline'); };
    if (navigator.sendBeacon) navigator.sendBeacon = function (url) { note('beacon', url); return false; };
  });
  filePage = await fileContext.newPage();
  filePage.on('request', (request) => { FILE_REQUESTS.push(request.url()); });
  filePage.on('requestfailed', (request) => {
    const url = request.url();
    if (url.startsWith('file://')) FAILED_FILE_REQUESTS.push({ url: normalizeUrl(url), error: request.failure() ? request.failure().errorText : 'unknown' });
  });
  filePage.on('console', (message) => { CONSOLE_MESSAGES.push({ context: 'file', type: message.type(), text: message.text() }); });
  filePage.on('pageerror', (error) => { PAGE_ERRORS.push((error && error.message ? error.message : String(error))); });

  await check('file:// 保持零网络：工作台 W12 入口紧凑可发现、旧脚本/证据不增、W12 页面离线只读', async () => {
    await filePage.goto(pathToFileURL(path.join(ROOT, 'index.html')).href, { waitUntil: 'load' });
    await filePage.waitForFunction(() => document.documentElement.dataset.appReady === 'true');
    assert.equal(await filePage.locator('#w12Entry').isVisible(), true);
    assert.equal(await filePage.locator('#w12Entry').evaluate((el) => el.getBoundingClientRect().height) < 150, true, 'W12 入口应紧凑');
    assert.match(await fileTextOf('#w12Entry'), /W12 \/ 跨工程统一控制台与开发运行中心/);
    assert.match(await fileTextOf('#w12Entry'), /w12-center\.mjs/);
    assert.match(await fileTextOf('#w12Entry'), /w12-console\.command/);
    assert.match(await fileTextOf('#w12Entry'), /--auto-ssd1-parent/);
    assert.match(await fileTextOf('#w12Entry'), /连线方法/);
    assert.match(await fileTextOf('#w12EntrySummary'), /离线零网络/);
    const offlineLink = filePage.locator('#w12OfflineLink');
    assert.equal(await offlineLink.isVisible(), true, 'W12 离线控制台入口按钮应可见');
    assert.equal(await offlineLink.evaluate((el) => el.tagName), 'BUTTON');
    assert.equal(await offlineLink.getAttribute('data-w12-offline-entry'), 'w12.html');
    assert.match(await offlineLink.innerText(), /打开 W12 离线控制台/);
    const entryReadable = await readabilityOf(offlineLink);
    assert.equal(entryReadable.contrast >= 4.5, true, '工作台 W12 入口按钮文字对比度不足：' + JSON.stringify(entryReadable));
    assert.equal(entryReadable.borderWidth >= 1 && entryReadable.borderAlpha >= 0.2, true, '工作台 W12 入口按钮边框不可见：' + JSON.stringify(entryReadable));
    // Finder/CLI 一键入口 dry-run 预检不创建目录、不打开浏览器、不启动服务（自动测试绝不弹窗）
    const dryRunCmd = spawnSync(path.join(ROOT, 'w12-console.command'), ['--dry-run'], { cwd: ROOT, encoding: 'utf8', timeout: 5000 });
    assert.equal(dryRunCmd.status, 0, dryRunCmd.stderr);
    assert.match(dryRunCmd.stdout, /dry-run/);
    assert.match(dryRunCmd.stdout, /未监听端口、未创建目录、未打开浏览器、未执行任务/);
    assert.match(dryRunCmd.stdout, /dry-run 已跳过/);
    assert.equal(dryRunCmd.stdout.includes('http://127.0.0.1:'), false);
    assert.equal(dryRunCmd.stdout.includes('/Volumes/SSD1'), false);
    assert.equal(await filePage.locator('script[src]').count(), 5, '工作台脚本数量/顺序保持既有');
    for (const id of ['#w07Entry', '#w08Entry', '#w09Entry', '#w10Entry', '#w11Entry']) assert.equal(await filePage.locator(id).isVisible(), true, id + ' 保持可见');
    const storage1 = await filePage.evaluate(() => ({ local: window.localStorage ? window.localStorage.length : 0, session: window.sessionStorage ? window.sessionStorage.length : 0 }));
    assert.equal(storage1.local, 0); assert.equal(storage1.session, 0);
    const offlineAttempts1 = await filePage.evaluate(() => window.__w12OfflineNetworkAttempts || []);
    assert.deepEqual(offlineAttempts1, []);
    assert.deepEqual(await filePage.evaluate(() => window.__w12CspViolations || []), []);
    assert.deepEqual(NETWORK_ATTEMPTS, []);

    // 通过工作台首页本地入口按钮直接进入 W12 离线控制台（仅 file:// 本地跳转，零网络）
    await Promise.all([
      filePage.waitForURL(/\/w12\.html$/),
      filePage.locator('#w12OfflineLink').click()
    ]);
    await filePage.waitForLoadState('load');
    await waitFor(async () => (await filePage.locator('#w12ConnectionPill').getAttribute('data-state')) === 'offline');
    assert.match(await fileTextOf('#w12ConnectionText'), /离线只读/);
    assert.match(await fileTextOf('#w12ConnectGuide'), /w12-console\.command/);
    assert.match(await fileTextOf('#w12ConnectGuide'), /--artifact-parent/);
    assert.match(await fileTextOf('#w12ConnectGuide'), /file:\/\/ 打开本页保持离线只读、零网络/);
    assert.equal(await filePage.locator('#w12RunW11Btn').isDisabled(), true);
    assert.equal(await filePage.locator('button[data-w12-action="run-line"][data-w12-line="H"]').isDisabled(), true);
    assert.match(await fileTextOf('#w12EmptyState'), /离线打开/);
    await filePage.locator('#w12DemoBtn').click();
    await filePage.waitForSelector('#w12DemoBanner:not([hidden])');
    assert.match(await fileTextOf('#w12DemoBanner'), /受控演示（非真实执行）/);
    assert.equal(await filePage.locator('#w12DemoPanel .w12-demo-item').count(), 2);
    const attemptsAfterDemo = await filePage.evaluate(() => window.__w12OfflineNetworkAttempts || []);
    assert.deepEqual(attemptsAfterDemo, []);
    const storage2 = await filePage.evaluate(() => ({ local: window.localStorage ? window.localStorage.length : 0, session: window.sessionStorage ? window.sessionStorage.length : 0 }));
    assert.equal(storage2.local, 0); assert.equal(storage2.session, 0);
    const fileRequests = Array.from(new Set(FILE_REQUESTS));
    assert.equal(fileRequests.every((u) => u.startsWith('file://')), true, 'file:// 页面不得发起任何网络请求：' + fileRequests.join(','));
    const normalizedFiles = fileRequests.map(normalizeUrl);
    for (const expected of ['file://<workbench>/w12.html', 'file://<workbench>/assets/w12.css', 'file://<workbench>/assets/w12.js']) {
      assert.equal(normalizedFiles.includes(expected), true, 'missing file resource ' + expected);
    }
    assert.deepEqual(FAILED_FILE_REQUESTS, []);
    assert.equal(PAGE_ERRORS.length, 0, PAGE_ERRORS.join('; '));
    assert.equal(CONSOLE_MESSAGES.filter((m) => m.context === 'file' && m.type === 'error').length, 0, JSON.stringify(CONSOLE_MESSAGES));
    await fileContext.close();
    fileContext = null;
  });

  // 2) 启动真实 W12 前台服务并打开 127.0.0.1 回环页面
  const parent = getExternalParent();
  serverChild = spawn(process.execPath, [CLI, '--artifact-parent', parent, '--max-concurrency', '2', '--max-duration-minutes', '10'], {
    cwd: ROOT, env: Object.assign({}, process.env), stdio: ['ignore', 'pipe', 'pipe']
  });
  serverChild.stdout.on('data', (chunk) => { serverStdout += chunk.toString('utf8'); });
  serverChild.stderr.on('data', (chunk) => { serverStderr += chunk.toString('utf8'); });
  serverExit = new Promise((resolve) => { serverChild.once('exit', (code, signal) => resolve({ code, signal })); });
  const url = await waitFor(() => {
    const match = serverStdout.match(/http:\/\/127\.0\.0\.1:\d+\/w12\.html/);
    return match ? match[0] : null;
  }, 8000, 50);
  serverUrl = url;
  serverOrigin = new URL(url).origin;

  liveContext = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 1000 } });
  await liveContext.route(/^https?:\/\/(?!127\.0\.0\.1(?::\d+)?\/)/i, async (route) => {
    NETWORK_ATTEMPTS.push(route.request().url());
    await route.abort();
  });
  await liveContext.addInitScript(() => {
    window.__w12CspViolations = [];
    document.addEventListener('securitypolicyviolation', (event) => {
      window.__w12CspViolations.push({ directive: event.violatedDirective || 'unknown' });
    });
  });
  page = await liveContext.newPage();
  page.on('request', (request) => { LIVE_REQUESTS.push(request.url()); });
  page.on('console', (message) => { CONSOLE_MESSAGES.push({ context: 'live', type: message.type(), text: message.text() }); });
  page.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
  page.on('download', (download) => { /* 保存由 exportAndSave 自行记录 */ });

  await check('真实本机回环启动：仅 127.0.0.1、会话自动不落 URL/日志、初始空态默认不运行与统一工程视图', async () => {
    await page.goto(url, { waitUntil: 'load' });
    await page.waitForFunction(() => {
      const pill = document.getElementById('w12ConnectionPill');
      return pill && pill.getAttribute('data-state') === 'connected';
    }, { timeout: 8000 });
    assert.equal(url.includes('?'), false);
    assert.equal(url.includes('127.0.0.1'), true);
    assert.equal(serverStdout.includes(parent), false, '启动日志不得泄露外部父目录路径');
    const meta = await page.locator('meta[name="w12-csrf"]').getAttribute('content');
    assert.match(meta, /^[A-Za-z0-9_-]{30,}$/);
    csrfValue = meta;
    const cookies = await liveContext.cookies(serverOrigin);
    const expectedCookiePrefix = 'w12_session_p' + new URL(url).port;
    const sessionCookie = cookies.find((c) => c.name === expectedCookiePrefix);
    assert.ok(sessionCookie, '按端口隔离的 HttpOnly 会话 cookie 应存在：' + expectedCookiePrefix);
    assert.equal(sessionCookie.httpOnly, true);
    assert.equal(sessionCookie.sameSite, 'Strict');
    assert.equal(sessionCookie.path, '/');
    sessionCookieValue = sessionCookie.value;
    assert.equal(url.includes(sessionCookieValue), false);
    assert.equal(url.includes(csrfValue), false);
    assert.equal(serverStdout.includes(csrfValue), false);
    assert.equal(serverStdout.includes(sessionCookieValue), false);
    assert.equal(serverStdout.includes('w12_session'), false);
    const state = await pageState();
    assert.equal(state.demo, false);
    assert.equal(state.tasks.length, 0, '默认不运行任何任务');
    assert.equal(state.config.w11FullPlanAvailable, true);
    assert.equal(JSON.stringify(state).includes(parent), false);
    assert.equal(JSON.stringify(state).includes(csrfValue), false);
    assert.equal(await page.locator('#w12LineGrid .w12-line-card').count(), 8);
    for (const line of ['A', 'R', 'H', 'iOS']) {
      const btn = page.locator('button[data-w12-action="run-line"][data-w12-line="' + line + '"]');
      assert.equal(await btn.isVisible(), true, line);
      assert.equal(await btn.isDisabled(), false, line + ' 单线应可点击');
    }
    for (const line of ['V', 'T', 'D']) {
      const card = page.locator('#w12LineGrid .w12-line-card[data-line="' + line + '"]');
      assert.match(await card.innerText(), /未接入/);
      assert.equal(await card.locator('button:disabled').count(), 1);
    }
    assert.equal(await page.locator('#w12RunW11Btn').isVisible(), true);
    assert.equal(await page.locator('#w12RunW11Btn').isDisabled(), false);
    assert.equal(await page.locator('#w12RunPatrolBtn').isDisabled(), false);
    assert.match(await innerTextOf('#w12W11ParentNote'), /安全外部父目录已由服务启动配置/);
    assert.match(await innerTextOf('#w12ServiceNote'), /不授予合并/);
    assert.match(await innerTextOf('#w12TaskCount'), /真实任务 0 条/);
    const storage = await page.evaluate(() => ({ local: window.localStorage ? window.localStorage.length : 0, session: window.sessionStorage ? window.sessionStorage.length : 0 }));
    assert.equal(storage.local, 0); assert.equal(storage.session, 0);
    assert.deepEqual(await page.evaluate(() => window.__w12CspViolations || []), []);
    assert.equal(await page.locator('#w12TaskDetail [data-detail-action]').count(), 0);
    assert.match(await innerTextOf('#w12EmptyState'), /暂无真实任务/);
    // 浅色容器按钮文字/边框/禁用/焦点/悬停可读性；深色顶栏保留原有浅字
    await assertAllLightButtonsReadable();
    await assertInteractiveButtonStyles(page.locator('#w12RunPatrolBtn'), 'W09 统一巡检按钮');
    await assertInteractiveButtonStyles(page.locator('#w12ClearFilterBtn'), '清除筛选按钮');
    const topbarOutline = await assertReadableButton(page.locator('#w12RefreshBtn'), '深色顶栏刷新按钮');
    assert.match(topbarOutline.text, /rgb\(245, 239, 225\)/, '深色顶栏按钮应保留浅色文字');
    assert.match(topbarOutline.rawBackground, /rgba\(0, 0, 0, 0\)|transparent/, '深色顶栏 outline 按钮应保留透明背景');
    await page.mouse.move(2, 2);
    const refreshReqBefore = LIVE_REQUESTS.length;
    await page.locator('#w12RefreshBtn').click();
    await waitFor(async () => LIVE_REQUESTS.length > refreshReqBefore, 3000, 50);
  });

  await check('浏览器点击真实单线：H 线及另一线 R 线的 W07 真实判定/测试计数/任务后资源与对比详情', async () => {
    await page.locator('button[data-w12-action="run-line"][data-w12-line="H"]').click();
    const lineTask = await waitForTask((t) => t.action === 'run-line' && t.line === 'H', 20000);
    assert.equal(lineTask.state, 'completed');
    assert.equal(lineTask.outcome, 'passed');
    assert.equal(lineTask.exitCode, 0);
    assert.match(lineTask.diagnosis, /H 线小型套件执行通过/);
    assert.equal(lineTask.engineering.line, 'H');
    assert.equal(lineTask.engineering.profileId, 'h-qiguang-asset-check');
    assert.equal(lineTask.engineering.testsTotal, 4);
    assert.equal(lineTask.engineering.testsPassed, 4);
    assert.equal(lineTask.engineering.testsFailed, 0);
    assert.equal(lineTask.engineering.testsSkipped, 0);
    assert.equal(lineTask.resource.measurementTiming, 'post-run-summary');
    assert.equal(lineTask.resource.cpuAvailable, true);
    assert.equal(lineTask.resource.memoryAvailable, true);
    assert.equal(typeof lineTask.resource.cpuAvgPct, 'number');
    assert.equal(lineTask.resource.cpuAvgPct >= 0, true);
    assert.equal(typeof lineTask.resource.memoryPeakMB, 'number');
    assert.equal(lineTask.resource.memoryPeakMB > 0, true);
    assert.equal(lineTask.resource.logicalCpus > 0, true);
    assert.match(lineTask.resource.cpuBasis, /任务后|非实时/);
    assert.match(lineTask.resource.memoryBasis, /任务后|非实时|MB/);
    assert.equal(lineTask.resource.durationMs >= 0, true);
    assert.equal(lineTask.stages.length, 1);
    assert.equal(lineTask.stages[0].id, 'line');
    assert.equal(lineTask.stages[0].status, 'passed');
    assert.equal(lineTask.lineSummaries.length, 1);
    assert.equal(lineTask.lineSummaries[0].testsTotal, 4);
    assert.equal(lineTask.lineSummaries[0].testsPassed, 4);
    assert.match(lineTask.impact, /不授予合并/);
    await selectTask(lineTask.id);
    await waitFor(async () => (await innerTextOf('#w12TaskDetail')).includes('H 线小型套件执行通过'), 5000, 100);
    const detail = await innerTextOf('#w12TaskDetail');
    assert.match(detail, /H 线小型验证/);
    assert.match(detail, /资源与口径（明确区分 W12 墙钟、任务后采样汇总、无实时数据）/);
    assert.match(detail, /W12 墙钟/);
    assert.match(detail, /任务后 rusage 汇总/);
    assert.match(detail, /汇总均值 [0-9.]+%/);
    assert.match(detail, /峰值 [0-9.]+ MB/);
    assert.match(detail, /逐线测试\/资源\/告警与缺口对比/);
    assert.match(detail, /4\/4 通过/);
    assert.equal(await page.locator('.w12-line-summary-card[data-line-summary="H"]').innerText().then((t) => /4\/4 通过/.test(t) && /任务后 rusage 汇总/.test(t)), true);
    assert.equal(await page.locator('.w12-line-summary-card[data-line-summary="A"]').getAttribute('data-summary-missing'), 'true');
    assert.match(detail, /退出码 0/);
    assert.match(await innerTextOf('#w12LineGrid .w12-line-card[data-line="H"]'), /最近：H 线小型验证.*已完成.*退出码 0/);

    // 第二条真实单线（R 线）：确认真实测试通过/总数与资源，不只是静态/桩结果
    await page.locator('button[data-w12-action="run-line"][data-w12-line="R"]').click();
    const rTask = await waitForTask((t) => t.action === 'run-line' && t.line === 'R', 20000);
    assert.equal(rTask.state, 'completed');
    assert.equal(rTask.outcome, 'passed');
    assert.equal(rTask.exitCode, 0);
    assert.equal(rTask.engineering.line, 'R');
    assert.equal(rTask.engineering.testsTotal, 6);
    assert.equal(rTask.engineering.testsPassed, 6);
    assert.equal(rTask.resource.cpuAvailable, true);
    assert.equal(rTask.resource.memoryAvailable, true);
    assert.equal(rTask.resource.measurementTiming, 'post-run-summary');
    assert.equal(rTask.lineSummaries[0].testsTotal, 6);
    assert.equal(rTask.lineSummaries[0].testsPassed, 6);
    await selectTask(rTask.id);
    await waitFor(async () => (await innerTextOf('#w12TaskDetail')).includes('6/6 通过'), 5000, 100);
    assert.match(await innerTextOf('#w12TaskDetail'), /R 线小型套件执行通过/);

    // 筛选/清空/键盘
    await selectTask(lineTask.id);
    await page.locator('#w12StateFilter').selectOption('completed');
    await waitFor(async () => (await page.locator('#w12TaskList .w12-task-item').count()) === 2);
    await page.locator('#w12QueryInput').fill('不存在的关键词');
    await page.waitForSelector('#w12EmptyState:not([hidden])');
    assert.match(await innerTextOf('#w12EmptyState'), /没有符合当前筛选条件/);
    await page.locator('#w12ClearFilterBtn').click();
    await waitFor(async () => (await page.locator('#w12TaskList .w12-task-item').count()) === 2);
    const hItem = page.locator('#w12TaskList .w12-task-item[data-task-id="' + lineTask.id + '"]');
    await hItem.focus();
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w12TaskDetail').innerText()).includes(lineTask.id));
  });

  await check('浏览器点击真实 W11 完整默认计划：运行中实时阶段事件/刷新续看、依赖/耗时、逐线资源与已校验摘要', async () => {
    await page.locator('#w12RunW11Btn').click();
    // 关键：W11 尚未结束时，state/UI 必须已出现真实 local-checks 阶段启动事件（不是完成后补写）
    const early = await waitFor(async () => {
      const state = await pageState();
      const t = state.tasks.find((x) => x.action === 'run-w11-full');
      if (!t || t.state !== 'running' || t.finishedAt !== null) return null;
      const ev = t.events.find((e) => e.type === 'task-stage' && e.stage === 'local-checks' && e.status === 'running');
      const stage = Array.isArray(t.stages) ? t.stages.find((x) => x.id === 'local-checks') : null;
      if (!ev || !stage || typeof stage.startedAt !== 'string') return null;
      return t;
    }, W11_EARLY_STAGE_WAIT_MS, 50);
    w11Task = early;
    const earlyEvent = early.events.find((e) => e.type === 'task-stage' && e.stage === 'local-checks' && e.status === 'running');
    const earlyStage = early.stages.find((x) => x.id === 'local-checks');
    assert.equal(early.state, 'running');
    assert.equal(early.finishedAt, null, '阶段启动事件必须在 W11 未结束前被观测到');
    assert.equal(earlyEvent.status, 'running');
    assert.equal(earlyEvent.label, '项目本地检查');
    assert.equal(earlyStage.status === 'running' || earlyStage.status === 'passed' || earlyStage.status === 'check-failed', true);
    assert.equal(typeof earlyStage.dependsOn, 'object');
    assert.equal(early.liveStage && typeof early.liveStage.id, 'string');
    assert.equal(early.events.every((ev) => ev.durationMs === null || typeof ev.durationMs === 'number'), true);
    assert.equal(early.events.every((ev) => ev.status === null || typeof ev.status === 'string'), true);
    const earlyDom = await waitFor(async () => {
      const text = await innerTextOf('#w12TaskDetail');
      const state = await pageState();
      const t = state.tasks.find((x) => x.id === early.id);
      if (!t || t.state !== 'running') return null;
      if (!text.includes(early.id) || !text.includes('local-checks') || !text.includes('项目本地检查')) return null;
      if (!/当前阶段（实时事件驱动/.test(text) || !/阶段队列与依赖/.test(text)) return null;
      return text;
    }, 5000, 80);
    assert.match(earlyDom, /当前阶段（实时事件驱动/);
    assert.match(earlyDom, /阶段队列与依赖/);
    assert.match(earlyDom, /项目本地检查/);
    // 运行中展开详情、聚焦操作按钮、记录滚动位置：跨 600ms 轮询与真实状态变化不得重置上下文/禁用按钮
    await assertReadableButton(page.locator('#w12TaskDetail [data-detail-action="cancel"]'), '运行中取消任务按钮', { disabled: false });
    const liveEventsFold = page.locator('#w12TaskDetail details[data-fold="events"]');
    await liveEventsFold.locator('summary').click();
    assert.equal(await liveEventsFold.evaluate((el) => el.open), true);
    const liveExportBtn = page.locator('#w12TaskDetail [data-detail-action="export-json"]');
    await liveExportBtn.focus();
    await liveExportBtn.scrollIntoViewIfNeeded();
    await liveExportBtn.focus();
    const scrollBeforePoll = await page.evaluate(() => window.scrollY);
    const eventsBeforePoll = (await pageState()).tasks.find((x) => x.id === early.id).events.length;
    // 阶段一：真实任务仍运行期间跨至少 2 次 /api/state 轮询，验证焦点/折叠/滚动/操作按钮不被重置。
    const statePollsBefore = LIVE_REQUESTS.filter((u) => {
      try { return new URL(u).pathname === '/api/state'; } catch (error) { return false; }
    }).length;
    const duringPoll = await waitFor(async () => {
      const pollCount = LIVE_REQUESTS.filter((u) => {
        try { return new URL(u).pathname === '/api/state'; } catch (error) { return false; }
      }).length;
      if (pollCount < statePollsBefore + 2) return null;
      const state = await pageState();
      const t = state.tasks.find((x) => x.id === early.id);
      return t && t.state === 'running' ? t : null;
    }, Math.max(5000, 1500 * 2), 80);
    assert.equal(duringPoll.state, 'running', '跨轮询期间 W11 任务应保持运行中');
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.getAttribute('data-detail-action')), 'export-json', '轮询重绘不得丢失详情按钮焦点');
    assert.equal(await liveEventsFold.evaluate((el) => el.open), true, '轮询重绘不得重置已展开详情');
    assert.equal(await page.locator('#w12TaskDetail [data-detail-action="export-json"]').isDisabled(), false, '活跃任务刷新不得禁用操作按钮');
    const scrollAfterPollPolls = await page.evaluate(() => window.scrollY);
    assert.equal(Math.abs(scrollAfterPollPolls - scrollBeforePoll) <= 4, true, '轮询重绘不应重置滚动位置：' + scrollBeforePoll + ' -> ' + scrollAfterPollPolls);
    // 阶段二：等待真实事件/阶段进展（本机真实 synthetic 可能超过 9 秒，使用有界足时等待）；
    // 进展期间详情会真实重绘，仍须保持焦点/折叠/滚动上下文；若任务已完成则继续执行刷新与完结断言。
    const progressed = await waitFor(async () => {
      const state = await pageState();
      const t = state.tasks.find((x) => x.id === early.id);
      if (!t) return null;
      return t.events.length > eventsBeforePoll || t.stages.some((st) => st.finishedAt) || t.state !== 'running' ? t : null;
    }, W11_FULL_PROGRESS_WAIT_MS, 100);
    assert.equal(progressed.events.length > eventsBeforePoll || progressed.stages.some((st) => st.finishedAt) || progressed.state !== 'running', true, '应观测到真实 W11 阶段进展或任务完结');
    await delay(750);
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.getAttribute('data-detail-action')), 'export-json', '阶段进展重绘不得丢失详情按钮焦点');
    assert.equal(await liveEventsFold.evaluate((el) => el.open), true, '阶段进展重绘不得重置已展开详情');
    assert.equal(await page.locator('#w12TaskDetail [data-detail-action="export-json"]').isDisabled(), false, '活跃或已完成任务详情导出按钮应保持可用');
    const scrollAfterPoll = await page.evaluate(() => window.scrollY);
    assert.equal(Math.abs(scrollAfterPoll - scrollBeforePoll) <= 4, true, '阶段进展重绘不应重置滚动位置：' + scrollBeforePoll + ' -> ' + scrollAfterPoll);
    const countBeforeReload = (await pageState()).stats.totalCreated;
    await page.reload({ waitUntil: 'load' });
    await page.waitForFunction(() => {
      const pill = document.getElementById('w12ConnectionPill');
      return pill && pill.getAttribute('data-state') === 'connected';
    }, { timeout: 8000 });
    const afterReloadState = await waitFor(async () => {
      const state = await pageState();
      return state.tasks.some((x) => x.id === early.id) ? state : null;
    }, 8000, 100);
    assert.equal(afterReloadState.stats.totalCreated, countBeforeReload, '刷新只重连本次进程状态，不重复提交/重启任务');
    const afterReloadTask = afterReloadState.tasks.find((x) => x.id === early.id);
    assert.equal(afterReloadTask.events.some((e) => e.type === 'task-stage' && e.stage === 'local-checks' && e.status === 'running'), true, '刷新后仍可续看已发生的真实阶段事件');
    await waitFor(async () => (await innerTextOf('#w12TaskDetail')).includes(early.id), 5000, 100);
    assert.match(await innerTextOf('#w12TaskDetail'), /local-checks/);
    const done = await waitForTask((t) => t.id === early.id, W11_FULL_TASK_WAIT_MS);
    w11Task = done;
    assert.equal(done.state, 'completed');
    assert.equal(['passed', 'warning', 'blocked', 'insufficient'].includes(done.outcome), true, done.outcome);
    assert.equal([0, 10, 20, 30].includes(done.exitCode), true, String(done.exitCode));
    assert.equal(done.engineering.tasksTotal, 5);
    assert.equal(done.engineering.archivePresent, true);
    assert.equal(done.engineering.deliveryReady === true && done.outcome !== 'passed', false, '结果不得伪造可交付');
    assert.match(done.engineering.localChecksSource, /scripts\/local_checks\.py synthetic/);
    assert.equal(done.engineering.recommendationOnly, true);
    assert.match(done.impact, /不授予合并/);
    assert.equal(done.source.evidenceDirs.some((d) => /^evidence\/w12-w12t-[0-9a-f]{16}-w11$/.test(d)), true);
    assert.equal(done.source.evidenceDirs.some((d) => /^evidence\/w12-task-w12t-[0-9a-f]{16}$/.test(d)), true);
    (done.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));
    // 已校验回执/报告逐线摘要与资源（任务后汇总，非实时，不虚构）
    assert.equal(done.stages.length, 5);
    for (const id of ['local-checks', 'patrol', 'gate', 'archive', 'checklist']) {
      const st = done.stages.find((x) => x.id === id);
      assert.ok(st, '缺少阶段 ' + id);
      assert.equal(st.status !== 'pending', true, '完成任务的阶段应有真实状态 ' + id);
      assert.equal(typeof st.durationMs, 'number');
      assert.equal(st.dependsOn.length, id === 'local-checks' || id === 'patrol' ? 0 : id === 'gate' ? 2 : id === 'archive' ? 3 : 1);
    }
    assert.equal(done.lineSummaries.length, 8);
    for (const line of ['A', 'R', 'H', 'iOS']) {
      const ls = done.lineSummaries.find((x) => x.line === line);
      assert.ok(ls, 'W11 缺逐线摘要 ' + line);
      assert.equal(ls.source, 'w07-profile', line + ' 来源应为真实 W07 摘要（经已校验回执）');
      assert.equal(ls.testsTotal > 0, true, line + ' testsTotal');
      assert.equal(ls.testsPassed > 0, true, line + ' testsPassed');
      assert.equal(ls.resourceAvailable, true, line + ' resourceAvailable');
      assert.equal(typeof ls.cpuAvgPct, 'number', line + ' cpu');
      assert.equal(ls.memoryPeakMB > 0, true, line + ' memory');
    }
    for (const line of ['V', 'T', 'D']) {
      const ls = done.lineSummaries.find((x) => x.line === line);
      assert.equal(ls.source, 'not-integrated');
      assert.equal(ls.status, 'not-run');
    }
    const wLine = done.lineSummaries.find((x) => x.line === 'W');
    assert.equal(wLine.source, 'w11-pipeline');
    assert.equal(done.reportSummary && done.reportSummary.source, 'w11-validated-receipt');
    assert.equal(done.reportSummary.validated, true);
    assert.equal(done.reportSummary.localChecksStatus, done.engineering.localChecksStatus);
    assert.equal(typeof done.reportSummary.findingCount, 'number');
    assert.equal(typeof done.reportSummary.blockedFindings, 'number');
    assert.equal(done.resource.measurementTiming, 'mixed-supervision-and-post-run-summary');
    assert.equal(done.resource.cpuAvailable, true);
    assert.equal(done.resource.cpuAvgPct, null, '多线任务不虚构单一 CPU 均值');
    assert.equal(done.resource.memoryAvailable, true);
    assert.equal(done.resource.memoryPeakMB, null, '多线任务不虚构单一峰值');
    assert.match(done.resource.cpuBasis, /逐线|任务后|非实时/);
    assert.match(done.resource.note, /非实时/);
    await selectTask(done.id);
    await waitFor(async () => (await innerTextOf('#w12TaskDetail')).includes('已校验实际报告/回执摘要'), 5000, 100);
    const detail = await innerTextOf('#w12TaskDetail');
    assert.match(detail, /W11 默认计划依赖图/);
    assert.match(detail, /local-checks/);
    assert.match(detail, /项目本地检查/);
    assert.match(detail, /交付检查清单/);
    assert.match(detail, /阶段队列与依赖（状态\/依赖\/耗时）/);
    assert.match(detail, /已校验实际报告\/回执摘要/);
    assert.match(detail, /逐线测试\/资源\/告警与缺口对比/);
    assert.match(detail, /逐线见下表（多线任务不虚构单一均值）/);
    assert.match(detail, /任务后 rusage 汇总/);
    assert.match(detail, /阶段\/事件时间线/);
    assert.match(detail, /退出码/);
    // 低冗余信息用语义折叠保留（不删除）：展开/键盘可访问 + 限高事件区可键盘滚动
    const detailDomText = await page.locator('#w12TaskDetail').evaluate((el) => el.textContent || '');
    for (const folded of ['影响与复验建议', '资源口径详细说明', '阶段详细记录', '报告摘要全部字段', '来源链证据目录', '工程结果字段']) {
      assert.equal(detailDomText.includes(folded), true, '详情折叠区应保留信息：' + folded);
    }
    assert.match(detailDomText, /不授予合并/);
    const eventsDetails = page.locator('#w12TaskDetail details[data-fold="events"]');
    if (!(await eventsDetails.evaluate((el) => el.open))) {
      await eventsDetails.locator('summary').focus();
      await page.keyboard.press('Enter');
    }
    assert.equal(await eventsDetails.evaluate((el) => el.open), true, '事件折叠应可用键盘展开');
    const scrollRegion = page.locator('#w12TaskDetail [data-scroll-key="detail-events"]');
    await scrollRegion.focus();
    const scrollTopBefore = await scrollRegion.evaluate((el) => el.scrollTop);
    assert.equal(await scrollRegion.evaluate((el) => el.scrollHeight > el.clientHeight + 4), true, '事件限高区应存在可滚动内容');
    await page.keyboard.press('PageDown');
    await waitFor(async () => (await scrollRegion.evaluate((el) => el.scrollTop)) > scrollTopBefore, 2500, 50);
    await assertAllLightButtonsReadable();
    const aSummary = done.lineSummaries.find((x) => x.line === 'A');
    assert.match(await page.locator('.w12-line-summary-card[data-line-summary="A"]').innerText(), new RegExp(aSummary.testsPassed + '/' + aSummary.testsTotal + ' 通过'));
    assert.match(await page.locator('.w12-line-summary-card[data-line-summary="V"]').innerText(), /未接入\/未运行/);
    const gateRow = await page.locator('#w12TaskDetail .w12-stage-row[data-stage-id="gate"]').innerText();
    assert.match(gateRow, /依赖：local-checks、patrol/);
    const state = await pageState();
    assert.equal(state.tasks.some((t) => /^demo-/.test(t.id)), false, '受控演示不得进入真实任务列表');
  });

  await check('浏览器点击 W11 回读校验（复验）与显式恢复、导出快照/回执并离线回读与篡改拒绝', async () => {
    const source = await waitForTask((t) => t.id === w11Task.id, 5000);
    await selectTask(source.id);
    await page.locator('#w12TaskDetail [data-detail-action="verify"]').click();
    const verifyTask = await waitForTask((t) => t.action === 'w11-verify', W11_VERIFY_WAIT_MS);
    assert.equal(verifyTask.state, 'completed');
    assert.equal(verifyTask.outcome, 'passed');
    assert.equal(verifyTask.exitCode, 0);
    assert.equal(verifyTask.engineering.verified, true);
    assert.equal(verifyTask.engineering.receiptFingerprint, source.engineering.receiptFingerprint);
    assert.equal(verifyTask.dependencies.includes(source.id), true);
    assert.equal(verifyTask.reportSummary && verifyTask.reportSummary.source, 'w11-validated-receipt');
    assert.equal(verifyTask.reportSummary.validated, true);
    assert.equal(verifyTask.lineSummaries.length, 8);
    const verifyA = verifyTask.lineSummaries.find((x) => x.line === 'A');
    assert.equal(verifyA.source, 'w07-profile');
    assert.equal(verifyA.testsTotal > 0, true);
    assert.equal(verifyA.resourceAvailable, true);
    assert.equal(typeof verifyA.cpuAvgPct, 'number');
    assert.equal(verifyTask.resource.measurementTiming, 'mixed-supervision-and-post-run-summary');
    assert.equal(verifyTask.resource.cpuAvailable, true);
    assert.match(verifyTask.resource.basis, /只读回读校验/);
    (verifyTask.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));

    await selectTask(source.id);
    await page.locator('#w12TaskDetail [data-detail-action="resume"]').click();
    const resumeRunning = await waitFor(async () => {
      const state = await pageState();
      const t = state.tasks.find((x) => x.action === 'w11-resume');
      return t && t.state === 'running' ? t : null;
    }, W11_RESUME_START_WAIT_MS, 100);
    const resumeDone = await waitForTask((t) => t.id === resumeRunning.id, W11_RESUME_TASK_WAIT_MS);
    assert.equal(resumeDone.state, 'completed');
    assert.equal(resumeDone.engineering.taskMode, 'explicit-resume');
    assert.equal(resumeDone.engineering.restoredFromRunId, source.engineering.receiptRunId);
    assert.equal(resumeDone.engineering.receiptRunId !== source.engineering.receiptRunId, true);
    assert.equal([0, 10, 20, 30].includes(resumeDone.exitCode), true);
    assert.equal(resumeDone.engineering.tasksTotal, 5);
    assert.match(resumeDone.diagnosis, /W11 显式恢复完成/);
    assert.equal(resumeDone.reportSummary && resumeDone.reportSummary.source, 'w11-validated-receipt');
    assert.equal(resumeDone.reportSummary.validated, true);
    assert.equal(resumeDone.lineSummaries.length, 8);
    for (const line of ['A', 'R', 'H', 'iOS']) {
      const ls = resumeDone.lineSummaries.find((x) => x.line === line);
      assert.equal(ls.source, 'w07-profile', line + ' 恢复回执逐线来源');
      assert.equal(ls.testsTotal > 0, true);
      assert.equal(ls.resourceAvailable, true);
      assert.equal(typeof ls.cpuAvgPct, 'number');
    }
    assert.equal(resumeDone.resource.cpuAvailable, true);
    assert.equal(resumeDone.resource.cpuAvgPct, null);
    assert.equal(resumeDone.stages.length, 5);
    assert.equal(resumeDone.stages.every((st) => st.status !== 'pending' && st.durationMs !== null), true);
    (resumeDone.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d));
    // 旧来源任务仍保留且未被覆盖
    const oldStill = await pageState();
    const sourceStill = oldStill.tasks.find((t) => t.id === source.id);
    assert.ok(sourceStill && sourceStill.state === 'completed');
    assert.equal(sourceStill.engineering.receiptRunId, source.engineering.receiptRunId);

    // 导出 W11 回执 JSON/MD（来源 W11 任务）
    await selectTask(source.id);
    const receiptJson = await exportAndSave('#w12TaskDetail [data-detail-action="receipt-json"]', 'w12-browser-w11-receipt.json');
    assert.equal(DOWNLOADS[DOWNLOADS.length - 1].suggestedFilename, 'w12-w11-receipt-' + source.id + '.json');
    const receiptObj = JSON.parse(receiptJson);
    assert.equal(receiptObj.format, 'u-aetheria-w11-receipt');
    assert.equal(receiptObj.receiptFingerprint, source.engineering.receiptFingerprint);
    const receiptMd = await exportAndSave('#w12TaskDetail [data-detail-action="receipt-md"]', 'w12-browser-w11-receipt.md');
    assert.match(receiptMd, /W11/);
    assert.equal(receiptJson.includes(csrfValue), false);
    assert.equal(receiptJson.includes(sessionCookieValue), false);
    assert.equal(receiptMd.includes(csrfValue), false);
    assert.equal(receiptMd.includes(sessionCookieValue), false);

    // 导出快照 JSON/MD（恢复任务）
    await selectTask(resumeDone.id);
    const snapshotJson = await exportAndSave('#w12TaskDetail [data-detail-action="export-json"]', 'w12-browser-snapshot.json');
    assert.equal(DOWNLOADS[DOWNLOADS.length - 1].suggestedFilename, 'w12-snapshot-' + resumeDone.id + '.json');
    const snapshotMd = await exportAndSave('#w12TaskDetail [data-detail-action="export-md"]', 'w12-browser-snapshot.md');
    assert.match(snapshotMd, /W12 任务脱敏快照/);
    for (const text of [snapshotJson, snapshotMd]) {
      assert.equal(text.includes(csrfValue), false);
      assert.equal(text.includes(sessionCookieValue), false);
      assert.equal(text.includes(parent), false);
      assert.equal(text.includes('/Volumes/'), false);
      assert.equal(text.includes('/Users/'), false);
    }
    assert.match(snapshotMd, /逐线测试\/资源\/告警缺口摘要/);
    assert.match(snapshotMd, /任务后汇总/);
    assert.match(snapshotMd, /已校验报告摘要/);
    const snapshotObj = parseSnapshotText(snapshotJson);
    const coreMod = await import(pathToFileURL(path.join(ROOT, 'tools', 'w12-core.mjs')).href);
    assert.equal(coreMod.verifyW12Snapshot(snapshotObj).ok, true);
    const schemaMod = await import(pathToFileURL(path.join(ROOT, 'tests', 'w11-schema-validator.mjs')).href);
    schemaMod.assertSchemaValid('w12-snapshot-v1.schema.json', snapshotObj, 'browser exported snapshot');
    assert.equal(snapshotObj.task.lineSummaries.length, 8);
    assert.equal(snapshotObj.task.reportSummary.source, 'w11-validated-receipt');
    assert.equal(snapshotObj.task.reportSummary.validated, true);
    assert.equal(snapshotObj.task.resource.measurementTiming, 'mixed-supervision-and-post-run-summary');
    assert.equal(snapshotObj.task.stages.length, 5);
    assert.equal(snapshotObj.task.lineSummaries.find((x) => x.line === 'A').source, 'w07-profile');

    // 离线快照查看：有效快照通过；篡改快照拒绝且不改变真实任务
    const realStateBeforeOffline = await pageState();
    fs.mkdirSync(INPUT_DIR, { recursive: true, mode: 0o700 });
    const validPath = path.join(INPUT_DIR, 'valid-snapshot.json');
    fs.writeFileSync(validPath, snapshotJson, 'utf8');
    await page.locator('#w12SnapshotInput').setInputFiles(validPath);
    await waitFor(async () => (await innerTextOf('#w12OfflineResult')).includes('离线快照（只读）'), 5000, 50);
    assert.match(await innerTextOf('#w12OfflineResult'), new RegExp(resumeDone.id));
    assert.match(await innerTextOf('#w12OfflineMeta'), /校验通过/);
    const offlineText = await innerTextOf('#w12OfflineResult');
    assert.match(offlineText, /资源与口径（区分 W12 墙钟与任务后采样汇总）/);
    assert.match(offlineText, /逐线测试\/资源\/告警与缺口摘要/);
    assert.match(offlineText, /已校验报告摘要/);
    assert.match(offlineText, /任务后 rusage 汇总/);
    assert.match(offlineText, /local-checks/);
    assert.equal(await page.locator('#w12OfflineResult .w12-line-summary-card[data-line-summary="A"]').innerText().then((t) => /通过/.test(t)), true);
    const tampered = JSON.parse(snapshotJson);
    tampered.task.diagnosis = '篡改后的离线快照诊断';
    const tamperedPath = path.join(INPUT_DIR, 'tampered-snapshot.json');
    fs.writeFileSync(tamperedPath, JSON.stringify(tampered, null, 2) + '\n', 'utf8');
    await page.locator('#w12SnapshotInput').setInputFiles(tamperedPath);
    await waitFor(async () => !(await page.locator('#w12Alert').isHidden()), 5000, 50);
    assert.match(await innerTextOf('#w12AlertTitle'), /离线快照校验失败/);
    assert.match(await innerTextOf('#w12AlertList'), /指纹不匹配|篡改/);
    assert.match(await innerTextOf('#w12OfflineResult'), /拒绝载入/);
    assert.equal((await pageState()).tasks.length, realStateBeforeOffline.tasks.length);
    // 负例提示关闭按钮已绑定：点击后必须隐藏；清空离线快照并刷新后不得重现
    await page.locator('#w12AlertDismiss').click();
    await waitFor(async () => await page.locator('#w12Alert').isHidden(), 3000, 50);
    assert.equal(await page.locator('#w12Alert').getAttribute('hidden') !== null, true, '关闭提示应设置 hidden');
    await page.locator('#w12OfflineClearBtn').click();
    await waitFor(async () => (await innerTextOf('#w12OfflineResult')).trim() === '');
    await page.reload({ waitUntil: 'load' });
    await page.waitForFunction(() => {
      const pill = document.getElementById('w12ConnectionPill');
      return pill && pill.getAttribute('data-state') === 'connected';
    }, { timeout: 8000 });
    await waitFor(async () => (await pageState()).tasks.length === realStateBeforeOffline.tasks.length, 5000, 100);
    assert.equal(await page.locator('#w12Alert').isHidden(), true, '刷新后离线快照负例提示不得重现');
    assert.equal(await page.locator('#w12Alert').getAttribute('hidden') !== null, true);
    assert.equal((await innerTextOf('#w12OfflineResult')).trim(), '', '刷新后离线快照负例结果不得重现');
    // 定位到真实结果与操作的正常状态（无负例弹窗/无演示/详情折叠默认收起）
    await selectTask(resumeDone.id);
    await waitFor(async () => (await innerTextOf('#w12TaskDetail')).includes('已校验实际报告/回执摘要'), 5000, 100);
    await page.evaluate(() => {
      const details = document.querySelectorAll('#w12TaskDetail details[data-fold]');
      Array.prototype.forEach.call(details, function (d) { d.open = false; });
      window.scrollTo(0, 0);
    });
    await page.mouse.move(2, 2);
    const normalState = await page.evaluate(() => ({
      alertHidden: document.getElementById('w12Alert').hidden === true,
      offlineEmpty: document.getElementById('w12OfflineResult').childNodes.length === 0,
      demoHidden: document.getElementById('w12DemoPanel').hidden === true,
      pageHeight: document.documentElement.scrollHeight,
      detailHeight: document.getElementById('w12TaskDetail').getBoundingClientRect().height,
      detailId: document.getElementById('w12TaskDetail').getAttribute('data-detail-task-id')
    }));
    assert.equal(normalState.alertHidden, true, '截图正常状态不得包含负例提示');
    assert.equal(normalState.offlineEmpty, true, '截图正常状态不得包含离线快照负例');
    assert.equal(normalState.demoHidden, true, '截图正常状态不得处于演示模式');
    assert.equal(normalState.detailId, resumeDone.id);
    assert.ok(normalState.pageHeight < 3600, '紧凑详情后桌面全页高度应显著降低（<3600px），实际 ' + normalState.pageHeight);
    assert.ok(normalState.detailHeight < 1800, '紧凑详情高度应受控（<1800px），实际 ' + normalState.detailHeight);
    console.log('W12 desktop layout metrics: ' + JSON.stringify(normalState));
    for (const action of ['verify', 'resume', 'export-json', 'export-md', 'receipt-json', 'receipt-md']) {
      const actionBtn = page.locator('#w12TaskDetail [data-detail-action="' + action + '"]');
      assert.equal(await actionBtn.isVisible(), true, '正常截图状态关键操作应可见：' + action);
      assert.equal(await actionBtn.isDisabled(), false, '正常截图状态关键操作应可操作：' + action);
    }
    assert.equal(await page.locator('#w12TaskDetail .w12-line-summary-card[data-line-summary="A"]').isVisible(), true);
    assert.match(await innerTextOf('#w12TaskDetail'), /W11 显式恢复完成/);
    await assertAllLightButtonsReadable();
    await screenshot('desktop-w12-center.png');
    const deskShot = SCREENSHOTS.find((x) => x.file === 'desktop-w12-center.png');
    assert.ok(deskShot && deskShot.height < 3600, '桌面截图应为紧凑真实结果/操作正常状态，高度 ' + (deskShot && deskShot.height));
    assert.equal(await page.locator('#w12Alert').isHidden(), true, '截图前负例提示必须保持隐藏');
  });

  await check('受控演示严格隔离、键盘与筛选可用、无控制台/CSP 错误', async () => {
    const stateBeforeDemo = await pageState();
    const beforeCount = stateBeforeDemo.tasks.length;
    const requestCountBeforeDemo = LIVE_REQUESTS.length;
    await page.locator('#w12DemoBtn').click();
    await page.waitForSelector('#w12DemoBanner:not([hidden])');
    assert.equal(await page.locator('#w12DemoPanel .w12-demo-item').count(), 2);
    assert.match(await innerTextOf('#w12DemoBanner'), /受控演示（非真实执行）/);
    assert.match(await innerTextOf('#w12DemoPanel'), /demo-w12-0001/);
    assert.match(await innerTextOf('#w12DemoPanel'), /不调用服务 API/);
    assert.equal(await page.locator('#w12SummarySection').isHidden(), true);
    assert.equal(await page.locator('#w12LinesSection').isHidden(), true);
    assert.equal(await page.locator('#w12LiveLayout').isHidden(), true);
    assert.equal(await page.locator('#w12EventsSection').isHidden(), true);
    assert.match(await innerTextOf('#w12TaskCount'), /受控演示/);
    assert.equal(await page.locator('#w12DemoPanel button').count(), 0, '受控演示不提供真实任务操作');
    await delay(250);
    const countAfterSettle = LIVE_REQUESTS.length;
    await delay(800);
    assert.equal(LIVE_REQUESTS.length, countAfterSettle, '受控演示期间停止轮询且不请求服务');
    await page.locator('#w12ExitDemoBtn').click();
    await page.waitForSelector('#w12DemoBanner', { state: 'hidden' });
    await waitFor(async () => (await page.locator('#w12LiveLayout').isVisible()), 5000, 50);
    await waitFor(async () => (await pageState()).tasks.length === beforeCount, 5000, 50);
    const stateAfterDemo = await pageState();
    assert.equal(stateAfterDemo.tasks.length, beforeCount);
    assert.equal(stateAfterDemo.tasks.some((t) => /^demo-/.test(t.id)), false);
    assert.equal(requestCountBeforeDemo <= LIVE_REQUESTS.length, true);
    // 键盘聚焦任务项并回车打开详情；筛选重置
    await page.locator('#w12StateFilter').selectOption('completed');
    await waitFor(async () => (await page.locator('#w12TaskList .w12-task-item').count()) >= 4, 5000, 50);
    const firstItem = page.locator('#w12TaskList .w12-task-item').first();
    const firstId = await firstItem.getAttribute('data-task-id');
    await firstItem.focus();
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.classList.contains('w12-task-item')), true);
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w12TaskDetail').innerText()).includes(firstId));
    await page.locator('#w12ClearFilterBtn').click();
    await waitFor(async () => (await page.locator('#w12StateFilter').inputValue()) === 'all');
    assert.deepEqual(await page.evaluate(() => window.__w12CspViolations || []), []);
    assert.equal(PAGE_ERRORS.length, 0, PAGE_ERRORS.join('; '));
    assert.equal(CONSOLE_MESSAGES.filter((m) => m.type === 'error').length, 0, JSON.stringify(CONSOLE_MESSAGES));
  });

  await check('窄屏 390px 无横向溢出、截图与运行页面仅本机同源请求、关闭服务清理', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await waitFor(async () => await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), 5000, 50);
    const widths = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      inner: window.innerWidth,
      cards: Array.from(document.querySelectorAll('.w12-line-card')).map((el) => el.getBoundingClientRect().width),
      summaryCards: Array.from(document.querySelectorAll('.w12-line-summary-card')).map((el) => el.getBoundingClientRect().width),
      detail: document.getElementById('w12TaskDetail').getBoundingClientRect().width,
      taskItem: document.querySelector('.w12-task-item') ? document.querySelector('.w12-task-item').getBoundingClientRect().width : 0,
      detailActions: Array.from(document.querySelectorAll('#w12TaskDetail [data-detail-action]')).map((el) => el.getBoundingClientRect().width),
      pageHeight: document.documentElement.scrollHeight
    }));
    assert.equal(widths.scroll <= widths.inner + 1, true, JSON.stringify(widths));
    assert.equal(widths.cards.every((w) => w <= widths.inner), true);
    assert.equal(widths.summaryCards.every((w) => w <= widths.inner), true);
    assert.equal(widths.detailActions.every((w) => w <= widths.inner), true);
    assert.equal(widths.detail <= widths.inner, true);
    assert.equal(widths.taskItem <= widths.inner, true);
    assert.ok(widths.pageHeight < 7000, '窄屏紧凑布局高度应受控（<7000px），实际 ' + widths.pageHeight);
    console.log('W12 narrow layout metrics: ' + JSON.stringify(widths));
    const narrowExport = page.locator('#w12TaskDetail [data-detail-action="export-json"]');
    assert.equal(await narrowExport.isVisible(), true, '窄屏详情关键操作应可见');
    assert.equal(await narrowExport.isDisabled(), false, '窄屏详情关键操作应可操作');
    await assertAllLightButtonsReadable();
    const narrowFold = page.locator('#w12TaskDetail details[data-fold="impact"]');
    if (await narrowFold.evaluate((el) => el.open)) await narrowFold.locator('summary').click();
    await narrowFold.locator('summary').click();
    assert.equal(await narrowFold.evaluate((el) => el.open), true, '窄屏语义折叠可点击展开');
    await narrowFold.locator('summary').focus();
    await page.keyboard.press('Enter');
    assert.equal(await narrowFold.evaluate((el) => el.open), false, '窄屏语义折叠可键盘收起');
    await page.evaluate(() => { const d = document.querySelector('#w12TaskDetail details[data-fold="impact"]'); if (d) d.open = false; });
    await screenshot('narrow-w12-center.png');
    await page.setViewportSize({ width: 1440, height: 1000 });

    const stateBeforeClose = await pageState();
    assert.equal(stateBeforeClose.tasks.some((t) => /^demo-/.test(t.id)), false);
    stateBeforeClose.tasks.forEach((t) => (t.source.evidenceDirs || []).forEach((d) => createdEvidenceDirs.add(d)));
    const storage = await page.evaluate(() => ({ local: window.localStorage ? window.localStorage.length : 0, session: window.sessionStorage ? window.sessionStorage.length : 0 }));
    assert.equal(storage.local, 0); assert.equal(storage.session, 0);
    assert.deepEqual(await page.evaluate(() => window.__w12CspViolations || []), []);
    for (const reqUrl of LIVE_REQUESTS) {
      assert.equal(reqUrl.startsWith(serverOrigin + '/') || reqUrl.startsWith('blob:'), true, '运行页面请求必须同源本机回环：' + reqUrl);
      assert.equal(reqUrl.includes('?'), false, '请求 URL 不得包含查询参数/令牌：' + reqUrl);
      assert.equal(reqUrl.includes(csrfValue), false);
      assert.equal(reqUrl.includes(sessionCookieValue), false);
    }
    assert.deepEqual(NETWORK_ATTEMPTS, []);
    assert.equal(PAGE_ERRORS.length, 0, PAGE_ERRORS.join('; '));
    assert.equal(CONSOLE_MESSAGES.filter((m) => m.type === 'error').length, 0, JSON.stringify(CONSOLE_MESSAGES));
    await liveContext.close();
    liveContext = null;
    await stopServer('SIGTERM');
    assert.equal(serverStderr, '');
    assert.equal(serverStdout.includes(csrfValue), false);
    assert.equal(serverStdout.includes(sessionCookieValue), false);
    assert.equal(serverStdout.includes(parent), false);
    await assert.rejects(() => fetch(serverOrigin + '/api/state'));
    await waitFor(() => JSON.stringify(transientNames()) === JSON.stringify(stateBeforeTransient), 6000, 100);
    assert.equal(DOWNLOADS.length, 4);
    assert.equal(DOWNLOADS.every((d) => /^w12-(snapshot|w11-receipt)-w12t-[0-9a-f]{16}\.(json|md)$/.test(d.suggestedFilename)), true, JSON.stringify(DOWNLOADS));
    assert.deepEqual(SCREENSHOTS.map((s) => s.file).sort(), ['desktop-w12-center.png', 'narrow-w12-center.png']);
    for (const name of FIXED_EXPORTS.filter((n) => n !== 'w12-browser-report.json')) {
      assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, name)), true, 'missing W12 evidence ' + name);
    }
    for (const name of ['w12-browser-snapshot.json', 'w12-browser-snapshot.md', 'w12-browser-w11-receipt.json', 'w12-browser-w11-receipt.md']) {
      const content = fs.readFileSync(path.join(EVIDENCE_DIR, name), 'utf8');
      assert.equal(content.includes(csrfValue), false);
      assert.equal(content.includes(sessionCookieValue), false);
      assert.equal(content.includes(parent), false);
    }
  });

  cleanupBrowserArtifacts();
  finalReport();
  try { if (liveContext) await liveContext.close(); } catch (error) { /* 忽略 */ }
  try { if (fileContext) await fileContext.close(); } catch (error) { /* 忽略 */ }
  try { if (browser) await browser.close(); } catch (error) { /* 忽略 */ }
  process.exitCode = 0;
}

function finalReport() {
  const report = {
    format: 'u-aetheria-w12-browser-acceptance-report',
    formatVersion: '1.0',
    generatedAt: new Date().toISOString(),
    passed: CHECKS.filter((c) => c.ok).length,
    total: CHECKS.length,
    checks: CHECKS,
    screenshots: SCREENSHOTS,
    downloads: DOWNLOADS,
    fileRequests: Array.from(new Set(FILE_REQUESTS.map(normalizeUrl))),
    liveRequests: Array.from(new Set(LIVE_REQUESTS.map(normalizeUrl))),
    networkAttempts: NETWORK_ATTEMPTS,
    cspViolations: [],
    consoleMessages: CONSOLE_MESSAGES,
    pageErrors: PAGE_ERRORS,
    w11TaskSummary: w11Task ? {
      id: w11Task.id, state: w11Task.state, outcome: w11Task.outcome, exitCode: w11Task.exitCode,
      evidenceDirs: w11Task.source && Array.isArray(w11Task.source.evidenceDirs) ? w11Task.source.evidenceDirs : []
    } : null
  };
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'w12-browser-report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log('\nW12 浏览器报告：evidence/w12-browser-report.json');
  console.log('W12 通过检查：' + report.passed + ' / ' + report.total + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
}

main().catch(async (error) => {
  fatalError = error;
  try {
    if (page && liveContext && serverChild) {
      const state = await page.evaluate(async () => {
        const res = await fetch('/api/state', { method: 'GET', credentials: 'same-origin', cache: 'no-store' });
        return await res.json();
      });
      if (state && Array.isArray(state.tasks)) {
        state.tasks.forEach((t) => (t.source && Array.isArray(t.source.evidenceDirs) ? t.source.evidenceDirs : []).forEach((d) => createdEvidenceDirs.add(d)));
      }
    }
  } catch (inner) { /* 已断开 */ }
  try { if (serverChild) await stopServer('SIGTERM'); } catch (inner) { /* 忽略 */ }
  cleanupBrowserArtifacts();
  try {
    if (page) await page.screenshot({ path: path.join(EVIDENCE_DIR, 'w12-browser-failure.png'), fullPage: true });
  } catch (inner) { /* 忽略失败截图 */ }
  try {
    fs.writeFileSync(path.join(EVIDENCE_DIR, 'w12-browser-report.json'), JSON.stringify({
      format: 'u-aetheria-w12-browser-acceptance-report', formatVersion: '1.0', generatedAt: new Date().toISOString(),
      passed: CHECKS.filter((c) => c.ok).length, total: CHECKS.length + 1,
      checks: CHECKS.concat([{ name: lastStage, ok: false, error: fatalError && fatalError.message ? fatalError.message : String(fatalError) }]),
      screenshots: SCREENSHOTS, downloads: DOWNLOADS
    }, null, 2) + '\n');
  } catch (inner) { /* 忽略 */ }
  try { if (liveContext) await liveContext.close(); } catch (inner) { /* 忽略 */ }
  try { if (fileContext) await fileContext.close(); } catch (inner) { /* 忽略 */ }
  try { if (browser) await browser.close(); } catch (inner) { /* 忽略 */ }
  console.error('W12 浏览器验收失败：' + (fatalError && fatalError.stack ? fatalError.stack : fatalError));
  process.exit(1);
});
