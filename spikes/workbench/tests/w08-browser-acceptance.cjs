#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { spawnSync } = require('node:child_process');

let chromium;
try {
  ({ chromium } = require('playwright'));
} catch (error) {
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w08-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(ROOT, '..', '..');
const EVIDENCE_DIR = path.resolve(process.env.W08_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W07_CLI = path.join(ROOT, 'tools', 'w07-collect.mjs');
const W08_CLI = path.join(ROOT, 'tools', 'w08-quality.mjs');
const ROUND_1 = path.join(EVIDENCE_DIR, 'w07-real-round-1.json');
const ROUND_2 = path.join(EVIDENCE_DIR, 'w07-real-round-2.json');
const ROUND_3 = path.join(EVIDENCE_DIR, 'w08-real-receipt-3.json');
const REAL_ARCHIVE = path.join(EVIDENCE_DIR, 'w08-real-archive-3rounds.json');
const REAL_REPORT_DIR = path.join(EVIDENCE_DIR, 'w08-real-report-3rounds');
const SUMMARY_SAMPLE = path.join(ROOT, 'data', 'w08-local-checks-synthetic.json');

const CHECKS = [];
const SCREENSHOTS = [];
const DOWNLOADS = [];
const REQUESTS = [];
const NETWORK_ATTEMPTS = [];
const FAILED_FILE_REQUESTS = [];
const CONSOLE_MESSAGES = [];
const PAGE_ERRORS = [];
let lastStage = '初始化';
let fatalError = null;
let page = null;
let context = null;
let browser = null;
let core = null;
let finalStorage = null;
let finalCspViolations = null;

fs.mkdirSync(EVIDENCE_DIR, { recursive: true });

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

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(predicate, timeoutMs = 9000, intervalMs = 40) {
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

function parseCssColor(value) {
  const match = String(value).match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/);
  if (!match) return null;
  return { r: Number(match[1]), g: Number(match[2]), b: Number(match[3]), a: match[4] === undefined ? 1 : Number(match[4]) };
}

function relativeLuminance(color) {
  const channel = (value) => {
    const v = value / 255;
    return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
  };
  return 0.2126 * channel(color.r) + 0.7152 * channel(color.g) + 0.0722 * channel(color.b);
}

function contrastRatio(foreground, background) {
  const fg = parseCssColor(foreground);
  const bg = parseCssColor(background);
  if (!fg || !bg || fg.a < 0.999 || bg.a < 0.999) return null;
  const l1 = relativeLuminance(fg);
  const l2 = relativeLuminance(bg);
  return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

function assertContrastAtLeast(foreground, background, minimum, label) {
  const ratio = contrastRatio(foreground, background);
  assert.equal(ratio !== null, true, label + ' 需要不透明前景/背景色：' + foreground + ' / ' + background);
  assert.equal(ratio >= minimum, true, label + ' 对比度 ' + ratio.toFixed(2) + ':1 < ' + minimum + ':1');
}

async function readOpaqueBackdrop(selector) {
  return page.evaluate((sel) => {
    let element = document.querySelector(sel);
    let backdrop = element ? element.parentElement : null;
    while (backdrop) {
      const bg = getComputedStyle(backdrop).backgroundColor;
      const match = bg.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/);
      if (match && (match[4] === undefined || Number(match[4]) >= 0.999)) return bg;
      backdrop = backdrop.parentElement;
    }
    return getComputedStyle(document.body).backgroundColor;
  }, selector);
}

async function readButtonComputedStyle(selector) {
  return page.evaluate((sel) => {
    const el = document.querySelector(sel);
    const cs = getComputedStyle(el);
    let backdrop = el.parentElement;
    let panelBg = 'rgba(0, 0, 0, 0)';
    while (backdrop) {
      const bg = getComputedStyle(backdrop).backgroundColor;
      const match = bg.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/);
      if (match && (match[4] === undefined || Number(match[4]) >= 0.999)) { panelBg = bg; break; }
      backdrop = backdrop.parentElement;
    }
    let muted = '';
    let node = el;
    while (node && !muted) {
      muted = getComputedStyle(node).getPropertyValue('--ink-muted').trim();
      node = node.parentElement;
    }
    return {
      color: cs.color, backgroundColor: cs.backgroundColor,
      borderColor: cs.borderTopColor, borderStyle: cs.borderTopStyle, borderWidth: cs.borderTopWidth,
      outlineColor: cs.outlineColor, outlineStyle: cs.outlineStyle,
      outlineWidth: cs.outlineWidth, outlineOffset: cs.outlineOffset,
      opacity: cs.opacity, cursor: cs.cursor,
      focusVisible: el.matches(':focus-visible'), disabled: el.disabled === true,
      panelBackground: panelBg, inkMuted: muted
    };
  }, selector);
}

async function focusViaKeyboardTab(selector) {
  await page.evaluate(() => {
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    document.body.setAttribute('tabindex', '-1');
    document.body.focus();
  });
  let reached = false;
  try {
    for (let i = 0; i < 300; i += 1) {
      await page.keyboard.press('Tab');
      reached = await page.evaluate((sel) => {
        const el = document.querySelector(sel);
        return document.activeElement === el && el.matches(':focus-visible');
      }, selector);
      if (reached) break;
    }
  } finally {
    await page.evaluate(() => { document.body.removeAttribute('tabindex'); });
  }
  assert.equal(reached, true, selector + ' 未能通过真实键盘 Tab 获得 :focus-visible');
}

async function assertLightButtonStates(selector) {
  await page.mouse.move(4, 4);
  await delay(60);
  const normal = await readButtonComputedStyle(selector);
  assert.equal(normal.disabled, false, selector + ' 应处于可用状态');
  assert.equal(Number(normal.opacity), 1, selector + ' 启用态不应被禁用透明样式影响');
  assert.equal(normal.borderStyle, 'solid', selector + ' 正常态边框必须可见');
  assert.equal(parseFloat(normal.borderWidth) >= 1, true, selector + ' 正常态边框宽度不足');
  assertContrastAtLeast(normal.color, normal.backgroundColor, 4.5, selector + ' 正常态文字');
  assertContrastAtLeast(normal.borderColor, normal.panelBackground, 3.0, selector + ' 正常态边界');
  assert.equal(normal.inkMuted !== '', true, selector + ' 所在 W08 容器必须定义 --ink-muted');
  await page.locator(selector).hover();
  await delay(220);
  const hover = await readButtonComputedStyle(selector);
  assert.equal(hover.borderStyle, 'solid', selector + ' hover 边框必须可见');
  assertContrastAtLeast(hover.color, hover.backgroundColor, 4.5, selector + ' hover 文字');
  assertContrastAtLeast(hover.borderColor, hover.panelBackground, 3.0, selector + ' hover 边界');
  assert.equal(hover.backgroundColor !== normal.backgroundColor || hover.borderColor !== normal.borderColor, true,
    selector + ' hover 必须与正常态清楚区分');
  await page.mouse.move(4, 4);
  await delay(60);
  await focusViaKeyboardTab(selector);
  await delay(80);
  const focus = await readButtonComputedStyle(selector);
  assert.equal(focus.focusVisible, true, selector + ' 键盘焦点应匹配 :focus-visible');
  assert.equal(focus.outlineStyle, 'solid', selector + ' 键盘焦点轮廓必须可见');
  assert.equal(parseFloat(focus.outlineWidth) >= 2, true, selector + ' 键盘焦点轮廓宽度不足');
  assert.equal(parseFloat(focus.outlineOffset) >= 2, true, selector + ' 键盘焦点轮廓偏移不足');
  assertContrastAtLeast(focus.color, focus.backgroundColor, 4.5, selector + ' 焦点态文字');
  assertContrastAtLeast(focus.outlineColor, focus.panelBackground, 3.0, selector + ' 焦点轮廓');
  await page.evaluate((sel) => { document.querySelector(sel).blur(); }, selector);
  return { normal, hover, focus };
}

async function screenshot(name) {
  const filePath = path.join(EVIDENCE_DIR, name);
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 100))));
  }).catch(() => {});
  await page.screenshot({ path: filePath, fullPage: true });
  const stat = fs.statSync(filePath);
  SCREENSHOTS.push({ file: name, bytes: stat.size });
  assert.equal(stat.size > 10000, true, name + ' 截图过小');
  return filePath;
}

async function downloadContent(selector, saveAsName) {
  const before = DOWNLOADS.length;
  const wait = page.waitForEvent('download');
  await page.locator(selector).click();
  const download = await wait;
  const suggested = download.suggestedFilename();
  const temp = await download.path();
  const content = fs.readFileSync(temp, 'utf8');
  if (saveAsName) await download.saveAs(path.join(EVIDENCE_DIR, saveAsName));
  assert.equal(DOWNLOADS.length, before + 1);
  return { suggestedFilename: suggested, content };
}

async function openW08() {
  if (await page.locator('#w08Panel').isVisible()) return;
  await page.locator('#w08OpenTopBtn').click();
  await page.waitForSelector('#w08Panel:not([hidden])');
}

async function backFromW08() {
  await page.locator('#w08BackBtn').click();
  await page.waitForSelector('#workbenchMain:not([hidden])');
}

async function browserStorageState() {
  return page.evaluate(() => {
    const lengthOf = (key) => {
      try { return window[key].length; } catch (error) { return 'blocked'; }
    };
    return { local: lengthOf('localStorage'), session: lengthOf('sessionStorage') };
  });
}

async function cspViolationCount() {
  return page.evaluate(() => Array.isArray(window.__w08CspViolations) ? window.__w08CspViolations.length : 0);
}

function runTool(script, args) {
  const res = spawnSync(process.execPath, [script, ...args], { cwd: ROOT, encoding: 'utf8', timeout: 90000 });
  assert.equal(res.status, 0, res.stderr || res.stdout);
  return res;
}

function clearOwnRealReportFiles() {
  for (const file of ['w08-quality-report.redacted.md', 'w08-quality-report.redacted.json']) {
    try { fs.rmSync(path.join(REAL_REPORT_DIR, file), { force: true }); } catch (error) { /* 无旧文件 */ }
  }
  try { fs.rmdirSync(REAL_REPORT_DIR); } catch (error) { /* 非空或不存在则保留，不递归删除 */ }
}

async function ensureFixtures() {
  if (!fs.existsSync(ROUND_1)) runTool(W07_CLI, ['--profile', 'all', '--out', 'evidence/w07-real-round-1.json']);
  if (!fs.existsSync(ROUND_2)) runTool(W07_CLI, ['--profile', 'all', '--out', 'evidence/w07-real-round-2.json']);
  if (!fs.existsSync(ROUND_3)) runTool(W07_CLI, ['--profile', 'all', '--out', 'evidence/w08-real-receipt-3.json']);
  let archiveValid = false;
  if (fs.existsSync(REAL_ARCHIVE)) {
    try {
      const parsed = JSON.parse(fs.readFileSync(REAL_ARCHIVE, 'utf8'));
      archiveValid = !!(parsed && parsed.rules && parsed.rules.rulesVersion === 'w08-rules/2' &&
        Array.isArray(parsed.rounds) && parsed.rounds.length === 3);
    } catch (error) { archiveValid = false; }
  }
  if (!archiveValid) {
    try { fs.rmSync(REAL_ARCHIVE, { force: true }); } catch (error) { /* 无旧档案 */ }
    clearOwnRealReportFiles();
    runTool(W08_CLI, ['archive', '--receipt', 'evidence/w07-real-round-1.json', '--receipt', 'evidence/w07-real-round-2.json', '--receipt', 'evidence/w08-real-receipt-3.json',
      '--out', 'evidence/w08-real-archive-3rounds.json', '--report-dir', 'evidence/w08-real-report-3rounds']);
  } else if (!fs.existsSync(path.join(REAL_REPORT_DIR, 'w08-quality-report.redacted.md'))) {
    clearOwnRealReportFiles();
    runTool(W08_CLI, ['report', '--archive', 'evidence/w08-real-archive-3rounds.json', '--report-dir', 'evidence/w08-real-report-3rounds']);
  }
}

function makeControlledReceipt(roundId, generatedAt, failed) {
  const HEX = 'a'.repeat(64);
  const realLine = (line, targetId, profile, targetKind, records, status, exitCode, startedAt, endedAt) => ({
    line, sourceType: 'redacted-local', targetId, targetLabel: line + ' 受控测试目标', targetKind,
    status, cause: 'none', profile, startedAt, endedAt, durationMs: 30, exitCode,
    version: { adapterVersion: '1.0', targetVersion: 'controlled-v1', targetHash: HEX },
    testRecords: records,
    resource: {
      available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
      rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
      summary: { cpuAvgPct: 5, memoryPeakMB: 50, cpuTimeMs: 10 },
      samples: [{ at: endedAt, cpuPct: 5, memoryMB: 50 }], reason: null
    },
    gaps: [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  });
  const unavailable = (line, targetId) => ({
    line, sourceType: 'unavailable', targetId, targetLabel: line + ' 未接入', targetKind: 'unavailable',
    status: 'not-run', cause: 'not-integrated', profile: null, startedAt: generatedAt, endedAt: generatedAt,
    durationMs: 0, exitCode: null,
    version: { adapterVersion: '1.0', targetVersion: 'unavailable', targetHash: null },
    testRecords: [],
    resource: { available: false, scope: null, method: null, rssUnit: null, cpuBasis: null, logicalCpus: null, summary: null, samples: [], reason: '未运行' },
    gaps: [{ code: 'not-integrated', text: '无实际生产者接入；仅提供显式协议与合成示例' }]
  });
  const startedAt = generatedAt;
  const endedAt = generatedAt;
  const aRecords = failed
    ? [{ id: 'A-REF-CONTROL-01', status: 'failed', durationMs: 5 }, { id: 'A-REF-CONTROL-02', status: 'passed', durationMs: 4 }]
    : [{ id: 'A-REF-CONTROL-01', status: 'passed', durationMs: 5 }, { id: 'A-REF-CONTROL-02', status: 'passed', durationMs: 4 }];
  const lines = [
    realLine('A', 'A-REFERENCE-CORE', 'a-reference-core', 'existing-suite', aRecords, failed ? 'failed' : 'passed', failed ? 1 : 0, startedAt, endedAt),
    realLine('R', 'R-ART-PREVIEW-CORE', 'r-art-preview-core', 'existing-suite', [{ id: 'R-ART-CONTROL-01', status: 'passed', durationMs: 5 }], 'passed', 0, startedAt, endedAt),
    realLine('H', 'H-QIGUANG-ASSET', 'h-qiguang-asset-check', 'w-side-asset-check', [{ id: 'H-ASSET-CONTROL-01', status: 'passed', durationMs: 5 }], 'passed', 0, startedAt, endedAt),
    realLine('iOS', 'IOS-RENDER-HOST-LOGIC', 'ios-render-host', 'existing-suite', [{ id: 'IOS-HOST-CONTROL-01', status: 'passed', durationMs: 5 }], 'passed', 0, startedAt, endedAt),
    unavailable('V', 'V-NO-PRODUCER'), unavailable('T', 'T-NO-PRODUCER'),
    unavailable('D', 'D-NO-PRODUCER'), unavailable('W', 'W-WORKBENCH-OBS')
  ];
  const built = core.w07BuildReceipt({
    kind: 'unified-real', roundId, title: 'SENTINEL_W07_TITLE_W08_UI',
    generatedAt, lines
  });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  return built.receipt;
}

async function selectRoundOption(selector, index) {
  await page.evaluate(({ sel, idx }) => {
    const select = document.querySelector(sel);
    if (!select || select.options.length <= idx) throw new Error('round option missing');
    select.value = select.options[idx].value;
    select.dispatchEvent(new Event('change', { bubbles: true }));
  }, { sel: selector, idx: index });
}

async function main() {
  await ensureFixtures();
  const { loadWorkbenchCore } = await import(pathToFileURL(path.join(ROOT, 'tools', 'w04-receipt.mjs')).href);
  core = loadWorkbenchCore();
  const realArchiveBuffer = fs.readFileSync(REAL_ARCHIVE);
  const receiptBuffers = [fs.readFileSync(ROUND_1), fs.readFileSync(ROUND_2), fs.readFileSync(ROUND_3)];
  const demoSummaryBuffer = fs.readFileSync(SUMMARY_SAMPLE);
  const summaryRaw = JSON.parse(demoSummaryBuffer.toString('utf8'));
  assert.equal(summaryRaw.w08_synthetic_demo, true);
  const summaryHead = summaryRaw.checkout.head;
  const realSummaryRaw = JSON.parse(demoSummaryBuffer.toString('utf8'));
  delete realSummaryRaw.w08_synthetic_demo;
  const summaryBuffer = Buffer.from(JSON.stringify(realSummaryRaw), 'utf8');
  const syntheticArchiveText = fs.readFileSync(path.join(ROOT, 'data', 'w08-synthetic-history.json'), 'utf8');
  const syntheticArchiveObj = JSON.parse(syntheticArchiveText);
  const badSummaryRaw = JSON.parse(summaryBuffer.toString('utf8'));
  badSummaryRaw.SENTINEL_UNKNOWN_KEY = 'SENTINEL_VALUE_W08_UI';
  const badArchiveObj = JSON.parse(realArchiveBuffer.toString('utf8'));
  badArchiveObj.SENTINEL_ARCHIVE_KEY = 'SENTINEL_VALUE_W08_UI';
  const badArchiveBuffer = Buffer.from(JSON.stringify(badArchiveObj), 'utf8');
  const badSummaryBuffer = Buffer.from(JSON.stringify(badSummaryRaw), 'utf8');
  const exitFailSummary = JSON.parse(summaryBuffer.toString('utf8'));
  exitFailSummary.checkout = { head: summaryHead, dirty: true };
  exitFailSummary.final_checkout = { head: summaryHead, dirty: true };
  exitFailSummary.clean_commit = true;
  exitFailSummary.results = { contracts: -9, synthetic: 2, 'art-preview': 0, 'native-workshop': 0 };
  exitFailSummary.suites = ['contracts', 'synthetic', 'art-preview'];
  delete exitFailSummary.script_sha256['native-workshop'];
  exitFailSummary.started_at = '2026-12-16T10:05:00.000000+00:00';
  exitFailSummary.finished_at = '2026-12-16T10:04:00.000000+00:00';
  const exitFailBuffer = Buffer.from(JSON.stringify(exitFailSummary), 'utf8');
  const control1 = makeControlledReceipt('w08-ui-control-1', '2026-12-16T11:00:00.000Z', false);
  const control2 = makeControlledReceipt('w08-ui-control-2', '2026-12-16T12:00:00.000Z', true);
  assert.equal(core.parseW07ReceiptText(JSON.stringify(control1)).ok, true);
  assert.equal(core.parseW07ReceiptText(JSON.stringify(control2)).ok, true);
  assert.equal(control2.tasks.find((task) => task.id === 'A-REFERENCE-CORE').failures.length, 1);
  const control1Buffer = Buffer.from(JSON.stringify(control1), 'utf8');
  const control2Buffer = Buffer.from(JSON.stringify(control2), 'utf8');
  const controlConflict = JSON.parse(JSON.stringify(control2));
  controlConflict.meta.title = 'SENTINEL_CONFLICT_TITLE_W08_UI';
  controlConflict.tasks.find((task) => task.id === 'A-REFERENCE-CORE').tests.find((item) => item.id === 'A-REF-CONTROL-01').durationMs = 9;
  assert.equal(core.parseW07ReceiptText(JSON.stringify(controlConflict)).ok, true);
  const controlConflictBuffer = Buffer.from(JSON.stringify(controlConflict), 'utf8');
  const control3 = makeControlledReceipt('w08-ui-control-3', '2026-12-16T13:00:00.000Z', false);
  const control3Buffer = Buffer.from(JSON.stringify(control3), 'utf8');
  const syntheticW07Buffer = Buffer.from(fs.readFileSync(path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), 'utf8'));

  for (const name of ['w08-quality-history.redacted.json', 'w08-quality-report.redacted.md', 'w08-quality-report.redacted.json',
    'w08-browser-report.json', 'desktop-w08-overview.png', 'desktop-w08-demo.png', 'narrow-w08-overview.png']) {
    try { fs.rmSync(path.join(EVIDENCE_DIR, name), { force: true }); } catch (error) { /* 无旧文件 */ }
  }

  const executablePath = fs.existsSync(CHROME_PATH) ? CHROME_PATH : undefined;
  browser = await chromium.launch({
    headless: true,
    executablePath,
    args: ['--disable-background-networking', '--disable-component-update', '--disable-sync', '--no-first-run',
      '--no-default-browser-check', '--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication']
  });
  try {
    context = await browser.newContext({
      viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 1, locale: 'zh-CN', timezoneId: 'UTC', acceptDownloads: true
    });
    await context.setOffline(true);
    await context.route(/^(https?|wss?):/i, async (route) => {
      NETWORK_ATTEMPTS.push(route.request().url());
      await route.abort();
    });
    await context.addInitScript(() => {
      window.__w08CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => {
        window.__w08CspViolations.push({ directive: event.violatedDirective || 'unknown' });
      });
    });
    page = await context.newPage();
    page.on('request', (request) => { REQUESTS.push(request.url()); });
    page.on('requestfailed', (request) => {
      const url = request.url();
      if (url.startsWith('file://')) FAILED_FILE_REQUESTS.push({ url: normalizeUrl(url), error: request.failure() ? request.failure().errorText : 'unknown' });
    });
    page.on('console', (message) => { CONSOLE_MESSAGES.push({ type: message.type(), text: message.text() }); });
    page.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
    page.on('download', (download) => { DOWNLOADS.push({ suggestedFilename: download.suggestedFilename() }); });
    await page.goto(WORKBENCH_URL, { waitUntil: 'load' });
    await page.waitForFunction(() => document.documentElement.dataset.appReady === 'true');

    await check('W08 入口紧凑可发现、初始空态不伪造结论、浅色按钮/焦点/禁用可读与页头隔离', async () => {
      assert.equal(await page.locator('#w08Entry').isVisible(), true);
      assert.equal(await page.locator('#w08OpenTopBtn').isVisible(), true);
      assert.equal(await page.locator('#w08Entry').evaluate((el) => el.getBoundingClientRect().height) < 140, true);
      assert.match(await textOf('#w08EntrySummary'), /尚未载入质量档案/);
      const topStyle = await readButtonComputedStyle('#w08OpenTopBtn');
      assert.equal(topStyle.color, 'rgb(245, 239, 225)');
      assert.equal(topStyle.backgroundColor, 'rgba(0, 0, 0, 0)');
      assert.match(topStyle.borderColor, /^rgba\(245, 239, 225, 0\.45\)$/);
      await assertLightButtonStates('#w08OpenBtn');
      const entryNoteColor = await page.evaluate(() => getComputedStyle(document.querySelector('#w08EntrySummary')).color);
      assert.equal(entryNoteColor, 'rgb(77, 90, 84)');
      assertContrastAtLeast(entryNoteColor, await readOpaqueBackdrop('#w08EntrySummary'), 4.5, '#w08Entry 文本');
      await page.locator('#w08OpenBtn').click();
      await page.waitForSelector('#w08Panel:not([hidden])');
      assert.equal(await page.locator('#workbenchMain').isHidden(), true);
      assert.equal(await page.locator('#compareBanner').isHidden(), true);
      assert.equal(await page.locator('#w08Entry').isHidden(), true);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 0);
      assert.match(await innerTextOf('#w08RoundList'), /尚未载入 W07 轮次/);
      assert.match(await innerTextOf('#w08FindingList'), /尚未载入质量档案/);
      assert.equal(await page.locator('#w08ExportArchiveBtn').isDisabled(), true);
      assert.equal(await page.locator('#w08ExportMdBtn').isDisabled(), true);
      assert.equal(await page.locator('#w08ExportJsonBtn').isDisabled(), true);
      for (const selector of ['#w08ExportArchiveBtn', '#w08SummaryClearBtn']) {
        const disabledStyle = await readButtonComputedStyle(selector);
        assert.equal(disabledStyle.disabled, true);
        assert.equal(parseFloat(disabledStyle.opacity) < 0.7, true);
        assert.equal(disabledStyle.cursor, 'not-allowed');
      }
      assert.equal(await page.locator('#w08ProjectResult').getAttribute('data-ready'), '');
      assert.match(await innerTextOf('#w08ProjectResult'), /未载入项目级本地检查摘要/);
      assert.match(await innerTextOf('#w08TrendTable'), /无可展示的趋势/);
      await assertLightButtonStates('#w08SampleBtn');
      assert.equal(await page.locator('#w08Panel').innerText().then((text) => text.includes('可合并')), false);
    });

    await check('W08 多轮合成故障样例：真实/演示分离、类别/筛选/基线截止隔离/趋势与导出', async () => {
      await page.locator('#w08SampleBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 4);
      assert.equal(await page.locator('#w08DemoBanner').isVisible(), true);
      assert.match(await innerTextOf('#w08DemoBanner'), /合成演示（非实测）.*excludedFromReal/);
      assert.match(await innerTextOf('#w08FindingsChip'), /合成演示 · 真实发现 0/);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row').count(), 9);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row[data-demo="true"]').count(), 9);
      const categories = await page.locator('#w08FindingList .w08-finding-row').evaluateAll((rows) => rows.map((row) => row.dataset.category));
      for (const category of ['new_failure', 'persistent_failure', 'recurrence', 'recovered', 'persistent_slowdown', 'coverage_missing', 'unverified', 'review_needed']) {
        assert.equal(categories.includes(category), true, 'missing demo category ' + category);
      }
      const recRow = page.locator('#w08FindingList .w08-finding-row[data-category="recovered"]').first();
      assert.equal(await recRow.getAttribute('data-nature'), 'historical-risk');
      assert.equal(await recRow.getAttribute('data-current-state'), 'passed');
      assert.match(await recRow.innerText(), /历史风险/);
      assert.match(await recRow.innerText(), /当前恢复/);
      const recurrenceRow = page.locator('#w08FindingList .w08-finding-row[data-category="recurrence"]').first();
      assert.equal(await recurrenceRow.getAttribute('data-nature'), 'current-problem');
      assert.equal(await recurrenceRow.getAttribute('data-current-state'), 'failed');
      assert.match(await innerTextOf('#w08SummaryStrip'), /当前问题/);
      assert.match(await innerTextOf('#w08SummaryStrip'), /历史风险/);
      assert.equal(await page.locator('#w08ChecklistList li').count(), 9);
      assert.equal(await textOf('#w08ChecklistCount'), '9');
      const ruleText = await textOf('#w08RulesNote');
      assert.match(ruleText, /w08-rules\/2/);
      assert.match(ruleText, /当前问题与历史风险分列/);
      assert.match(ruleText, /当前失败并待复验/);
      assert.match(ruleText, /早期恢复后仍检测近期连续变慢/);
      assert.match(ruleText, /≥30%/);
      assert.match(ruleText, /≥0\.5 ms/);
      assert.match(ruleText, /连续 2 次/);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 4);
      assert.equal(await page.locator('#w08TrendTable tbody tr').count(), 8);
      assert.equal(await page.locator('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell').count(), 4);
      const aCell = await innerTextOf('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell');
      assert.match(aCell, /测试 6（/);
      assert.match(aCell, /耗时/);
      assert.match(aCell, /CPU .*% \/ RSS .* MB/);
      assert.equal(await page.locator('#w08RoundList .w08-round-row[data-excluded="false"]').count(), 4);
      // 筛选联动：线别/类别/关键词/重置。
      await page.locator('#w08CategoryFilter').selectOption('recurrence');
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) === 1);
      await page.locator('#w08LineFilter').selectOption('R');
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) === 0);
      await page.locator('#w08ResetFilters').click();
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) === 9);
      await page.locator('#w08QueryInput').fill('持续变慢');
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) >= 1);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row').evaluateAll((rows) => rows.every((row) => row.dataset.category === 'persistent_slowdown')), true);
      await page.locator('#w08ResetFilters').click();
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) === 9);
      // 截止到轮次-02：轮次-03/04 的 coverage_missing/review_needed 不得污染结论。
      await selectRoundOption('#w08CutoffSelect', 1);
      await waitFor(async () => (await page.locator('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell').count()) === 2);
      const cutoffCats = await page.locator('#w08FindingList .w08-finding-row').evaluateAll((rows) => rows.map((row) => row.dataset.category));
      assert.equal(cutoffCats.includes('coverage_missing'), false);
      assert.equal(cutoffCats.includes('review_needed'), false);
      assert.equal(cutoffCats.includes('new_failure'), false);
      assert.match(await textOf('#w08RoundsMeta'), /排除后 2/);
      const timelineText = await innerTextOf('#w08FindingList');
      assert.equal(/轮次-03|轮次-04/.test(timelineText), false);
      // 基线切换到轮次-03/截止轮次-04：iOS 版本一致，待复核消失；持续变慢变为单次新增变慢。
      await selectRoundOption('#w08BaselineSelect', 2);
      await selectRoundOption('#w08CutoffSelect', 3);
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) > 0);
      const switchedCats = await page.locator('#w08FindingList .w08-finding-row').evaluateAll((rows) => rows.map((row) => row.dataset.category));
      assert.equal(switchedCats.includes('review_needed'), false);
      assert.equal(switchedCats.includes('persistent_slowdown'), false);
      assert.equal(switchedCats.includes('new_slowdown'), true);
      // 基线晚于截止：选择无效、无发现、报告导出禁用、不输出结论。
      await selectRoundOption('#w08BaselineSelect', 3);
      await selectRoundOption('#w08CutoffSelect', 1);
      await waitFor(async () => (await innerTextOf('#w08FindingList')).includes('基线轮次晚于截止轮次'));
      assert.equal(await page.locator('#w08FindingList .w08-finding-row').count(), 0);
      assert.equal(await page.locator('#w08ExportMdBtn').isDisabled(), true);
      assert.equal(await page.locator('#w08ExportJsonBtn').isDisabled(), true);
      const exportDisabled = await readButtonComputedStyle('#w08ExportJsonBtn');
      assert.equal(parseFloat(exportDisabled.opacity) < 0.7, true);
      // 恢复默认区间并检查启用按钮浅色可读性与导出。
      await selectRoundOption('#w08BaselineSelect', 0);
      await selectRoundOption('#w08CutoffSelect', 3);
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row').count()) === 9);
      await assertLightButtonStates('#w08ExportJsonBtn');
      await assertLightButtonStates('#w08ExportArchiveBtn');
      const demoJson = await downloadContent('#w08ExportJsonBtn', null);
      assert.equal(demoJson.suggestedFilename, 'w08-quality-report.redacted.json');
      const parsedDemo = JSON.parse(demoJson.content);
      assert.equal(parsedDemo.formatVersion, '1.0');
      assert.equal(parsedDemo.findings.length, 0);
      assert.equal(parsedDemo.demo.findings.length, 9);
      assert.equal(parsedDemo.demo.findings.every((item) => item.excludedFromReal), true);
      assert.equal(parsedDemo.demo.summary.counts.recovered, 1);
      assert.equal(demoJson.content.includes('SYN-A-01'), false);
      assert.equal(demoJson.content.includes('可合并'), false);
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      await screenshot('desktop-w08-demo.png');
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
    });

    await check('W08 三轮真实档案重载/导出/项目摘要独立核对、真实 W07 回执追加与移除恢复、错误一致性', async () => {
      // 1) 载入三轮真实档案快照（无原始 W07 回执），趋势/导出/重载/项目摘要独立。
      assert.equal(await page.locator('#w08ArchiveFileInput').count(), 1);
      await page.locator('#w08ArchiveFileInput').setInputFiles([
        { name: 'SENTINEL_ARCHIVE_FILENAME.json', mimeType: 'application/json', buffer: realArchiveBuffer }
      ]);
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 3);
      assert.equal(await page.locator('#w08DemoBanner').isVisible(), false);
      assert.match(await innerTextOf('#w08ScopeSummary'), /本地脱敏实测/);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').first().getAttribute('data-source'), 'redacted-local');
      assert.equal(await page.locator('#w08RoundList .w08-round-row button[data-action="w08-open-round-w07"]').first().isDisabled(), true);
      assert.equal(await page.locator('#w08TrendTable tbody tr').count(), 8);
      assert.equal(await page.locator('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell').count(), 3);
      for (const line of ['V', 'T', 'D', 'W']) {
        const cell = await innerTextOf(`#w08TrendTable tbody tr[data-line="${line}"] td.w08-trend-cell`);
        assert.match(cell, /未运行/);
        assert.equal(/0 ms/.test(cell), false, line + ' 未运行不得显示 0 ms');
      }
      const aRealCell = await innerTextOf('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell');
      assert.match(aRealCell, /测试 11（11\/0\/0）/);
      assert.match(aRealCell, /耗时/);
      assert.match(aRealCell, /CPU .*% \/ RSS .* MB/);
      assert.match(await innerTextOf('#w08TrendTable tbody tr[data-line="V"]'), /不可用/);
      const panelText = await innerTextOf('#w08Panel');
      assert.equal(panelText.includes('W07 跨工程统一可观测性 · 真实采集轮次'), false);
      assert.equal(panelText.includes('SENTINEL'), false);
      // 项目摘要独立核对 1：合成演示摘要（w08_synthetic_demo=true）即使完整 SHA 匹配也必须明确非真实且不就绪。
      await page.locator('#w08SummaryFileInput').setInputFiles([
        { name: 'SENTINEL_DEMO_SUMMARY_FILENAME.json', mimeType: 'application/json', buffer: demoSummaryBuffer }
      ]);
      await waitFor(async () => (await page.locator('#w08ProjectResult table tbody tr').count()) === 4 && (await page.locator('#w08ProjectResult').getAttribute('data-synthetic-demo')) === 'true');
      assert.equal(await page.locator('#w08ProjectResult').getAttribute('data-ready'), 'false');
      assert.match(await innerTextOf('#w08ProjectChip'), /合成演示摘要 · 非真实就绪/);
      assert.match(await innerTextOf('#w08ProjectResult'), /合成演示摘要（非真实本地检查证据）/);
      assert.match(await innerTextOf('#w08ProjectResult'), /本地证据齐备\/就绪声明（非合并结论）：否/);
      assert.match(await innerTextOf('#w08ProjectResult'), /就绪语义：仅表达 summary\.json 声明字段的完整度/);
      assert.match(await innerTextOf('#w08ProjectResult'), /目标提交核对/);
      assert.equal(await page.locator('#w08ProjectResult').getAttribute('data-ready'), 'false');
      await page.locator('#w08TargetShaInput').fill(summaryHead);
      await waitFor(async () => (await innerTextOf('#w08ProjectResult')).includes('目标提交匹配（完整 SHA 精确一致）'));
      assert.equal(await page.locator('#w08ProjectResult').getAttribute('data-ready'), 'false');
      assert.match(await innerTextOf('#w08ProjectResult'), /synthetic-demo-summary/);
      assert.match(await innerTextOf('#w08ProjectResult'), /合成演示摘要（非真实本地检查证据），不得视为真实就绪/);
      assert.match(await innerTextOf('#w08EntrySummary'), /项目摘要合成演示/);
      const demoProjectText = await innerTextOf('#w08ProjectResult');
      assert.equal(demoProjectText.includes('可合并'), false);
      assert.equal(demoProjectText.includes('macOS-15.6.1-arm64'), false);
      assert.equal(demoProjectText.includes('轮次-'), false);
      assert.equal(demoProjectText.includes('检查项-'), false);

      // 项目摘要独立核对 2：真实 10 字段形状摘要（无演示标识）必须完整 SHA 精确相等才声明就绪。
      await page.locator('#w08SummaryFileInput').setInputFiles([
        { name: 'SENTINEL_SUMMARY_FILENAME.json', mimeType: 'application/json', buffer: summaryBuffer }
      ]);
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-synthetic-demo')) === 'false');
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'true');
      assert.match(await innerTextOf('#w08ProjectResult'), /本地证据齐备\/就绪声明（非合并结论）：是/);
      assert.match(await innerTextOf('#w08ProjectResult'), /目标提交匹配（完整 SHA 精确一致）/);
      assert.match(await innerTextOf('#w08ProjectResult'), /仅声明完整度/);
      assert.match(await innerTextOf('#w08ProjectResult'), /未核验实际日志/);
      assert.match(await innerTextOf('#w08ProjectResult'), /checkout：start /);
      assert.match(await innerTextOf('#w08ProjectResult'), /clean_commit 声明=true 计算=true 一致=是/);
      assert.match(await innerTextOf('#w08ProjectResult'), /62,530\.865 ms/);
      assert.equal(await page.locator('#w08ProjectResult table tbody tr[data-suite="contracts"]').getAttribute('data-exit-status'), 'passed');
      const projectText = await innerTextOf('#w08ProjectResult');
      assert.equal(projectText.includes('可合并'), false);
      assert.equal(projectText.includes('轮次-'), false);
      assert.equal(projectText.includes('检查项-'), false);
      assert.equal(projectText.includes('macOS-15.6.1-arm64'), false);
      assert.equal(projectText.includes(summaryRaw.platform), false);
      // 短前缀目标必须被拒绝为格式无效且阻断；完整但不匹配 -> mismatch。
      await page.locator('#w08TargetShaInput').fill(summaryHead.slice(0, 12));
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'false');
      const prefixText = await innerTextOf('#w08ProjectResult');
      assert.match(prefixText, /目标提交格式无效/);
      assert.match(prefixText, /不接受短前缀/);
      assert.equal(prefixText.includes('目标提交匹配（完整 SHA 精确一致）'), false);
      await page.locator('#w08TargetShaInput').fill('b'.repeat(40));
      await waitFor(async () => (await innerTextOf('#w08ProjectResult')).includes('目标提交不匹配（完整 SHA 不一致）'));
      assert.match(await innerTextOf('#w08ProjectResult'), /target-commit-mismatch/);
      await page.locator('#w08TargetShaInput').fill(summaryHead);
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'true');
      // 错误摘要导入：脱敏拒绝且保留前一摘要/目标状态不变。
      const stateBefore = await innerTextOf('#w08ProjectResult');
      await page.locator('#w08SummaryFileInput').setInputFiles([
        { name: 'SENTINEL_BAD_SUMMARY.json', mimeType: 'application/json', buffer: badSummaryBuffer }
      ]);
      await waitFor(async () => await page.locator('#w08Alert').isVisible());
      const badSummaryAlert = await innerTextOf('#w08Alert');
      assert.match(badSummaryAlert, /项目摘要导入失败/);
      assert.equal(badSummaryAlert.includes('SENTINEL'), false);
      assert.equal(await innerTextOf('#w08ProjectResult'), stateBefore);
      await page.locator('#w08AlertDismiss').click();
      // 脏树/负码/缺组/矛盾/时间倒置摘要：绝不宣称可合并或就绪。
      await page.locator('#w08SummaryFileInput').setInputFiles([
        { name: 'summary-exit-fail.json', mimeType: 'application/json', buffer: exitFailBuffer }
      ]);
      await waitFor(async () => (await page.locator('#w08ProjectResult table tbody tr[data-suite="contracts"]').getAttribute('data-exit-status')) === 'failed-signal');
      assert.equal(await page.locator('#w08ProjectResult').getAttribute('data-ready'), 'false');
      const failProject = await innerTextOf('#w08ProjectResult');
      assert.match(failProject, /缺少 suite：native-workshop/);
      assert.match(failProject, /未通过（信号负码 -9）/);
      assert.match(failProject, /工作树为 dirty/);
      assert.match(failProject, /clean_commit 与 checkout 状态矛盾/);
      assert.match(failProject, /finished_at 早于 started_at/);
      assert.equal(failProject.includes('可合并'), false);
      // 恢复匹配摘要与完整目标 SHA 后导出档案/报告并保存截图。
      await page.locator('#w08SummaryFileInput').setInputFiles([
        { name: 'summary-ok.json', mimeType: 'application/json', buffer: summaryBuffer }
      ]);
      await page.locator('#w08TargetShaInput').fill(summaryHead);
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'true');
      const archiveDownload = await downloadContent('#w08ExportArchiveBtn', 'w08-quality-history.redacted.json');
      const reportMd = await downloadContent('#w08ExportMdBtn', 'w08-quality-report.redacted.md');
      const reportJson = await downloadContent('#w08ExportJsonBtn', 'w08-quality-report.redacted.json');
      assert.equal(archiveDownload.suggestedFilename, 'w08-quality-history.redacted.json');
      assert.equal(reportMd.suggestedFilename, 'w08-quality-report.redacted.md');
      assert.equal(reportJson.suggestedFilename, 'w08-quality-report.redacted.json');
      const parsedReport = JSON.parse(reportJson.content);
      assert.equal(parsedReport.reportType, core.W08_REPORT_FORMAT);
      assert.equal(parsedReport.formatVersion, '1.0');
      assert.equal(parsedReport.deterministic, true);
      assert.equal(parsedReport.rounds.length, 3);
      assert.equal(parsedReport.lineTrends.length, 8);
      assert.equal(parsedReport.projectChecks.separate, true);
      assert.equal(parsedReport.projectChecks.linkedToRounds, false);
      assert.equal(parsedReport.projectChecks.analysis.localEvidenceReady, true);
      assert.equal(parsedReport.projectChecks.analysis.syntheticDemo, false);
      assert.equal(parsedReport.projectChecks.analysis.readinessBasis, 'declared-summary-fields-only');
      assert.equal(parsedReport.projectChecks.analysis.targetCommit.status, 'matched');
      assert.equal(parsedReport.findings.every((item) => (['new_failure', 'persistent_failure', 'recurrence', 'current_failure'].includes(item.category) ? item.currentState === 'failed' && item.currentProblem : true)), true);
      assert.equal(parsedReport.findings.every((item) => (item.historicalRisk ? item.currentState === 'passed' && item.currentProblem === false : true)), true);
      const savedArchiveObj = JSON.parse(archiveDownload.content);
      assert.equal(savedArchiveObj.projectSummary.syntheticDemo, false);
      assert.equal(savedArchiveObj.targetCommit, summaryHead);
      for (const text of [archiveDownload.content, reportMd.content, reportJson.content]) {
        for (const forbidden of ['SENTINEL', 'A-REFERENCE-CORE', 'A-REF-01', 'W07 跨工程统一可观测性', 'spikes/reference-core', 'python3', '/Volumes/SSD1']) {
          assert.equal(text.includes(forbidden), false, 'export leaked ' + forbidden);
        }
        assert.equal(text.includes('可合并'), false);
      }
      assert.equal(reportMd.content.includes('| V |') && /\| V \|.*0 ms/.test(reportMd.content), false);
      assert.equal(parsedReport.projectChecks.analysis.sourceSummary.durationMs, 62530.865);
      const reportJson2 = await downloadContent('#w08ExportJsonBtn', null);
      assert.equal(reportJson2.content, reportJson.content);
      const archiveDownload2 = await downloadContent('#w08ExportArchiveBtn', null);
      assert.equal(archiveDownload2.content, archiveDownload.content);
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      await screenshot('desktop-w08-overview.png');
      // 重新载入导出的档案：仍可还原 3 轮与独立摘要/目标，W07 原始回执未载入（按钮禁用并明确说明）。
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
      await page.locator('#w08ArchiveFileInput').setInputFiles([
        { name: 'reload.json', mimeType: 'application/json', buffer: Buffer.from(archiveDownload.content, 'utf8') }
      ]);
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 3);
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'true');
      assert.equal(await page.locator('#w08TargetShaInput').inputValue(), summaryHead);
      assert.match(await innerTextOf('#w08ProjectResult'), /目标提交匹配（完整 SHA 精确一致）/);
      assert.equal(await page.locator('#w08RoundList .w08-round-row button[data-action="w08-open-round-w07"]').first().isDisabled(), true);
      // 回读档案后重新挂载 3 份真实 W07 回执：只恢复原始定位，不增加轮数、不覆盖已存轮次。
      await page.locator('#w08ReceiptsFileInput').setInputFiles(receiptBuffers.map((buffer, index) => ({
        name: 'reattach-real-' + index + '.json', mimeType: 'application/json', buffer
      })));
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row button[data-action="w08-open-round-w07"]').first().isEnabled()) === true);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 3);
      assert.match(await innerTextOf('#w08Status'), /重新关联/);
      assert.match(await innerTextOf('#w08Status'), /不增加轮数/);
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'true');
      // 错误档案导入：未知键拒绝、脱敏、保留当前档案不变。
      const beforeBad = await innerTextOf('#w08RoundList');
      await page.locator('#w08ArchiveFileInput').setInputFiles([
        { name: 'SENTINEL_BAD_ARCHIVE.json', mimeType: 'application/json', buffer: badArchiveBuffer }
      ]);
      await waitFor(async () => await page.locator('#w08Alert').isVisible());
      const badArchiveAlert = await innerTextOf('#w08Alert');
      assert.match(badArchiveAlert, /载入质量档案失败/);
      assert.equal(badArchiveAlert.includes('SENTINEL'), false);
      assert.equal(await innerTextOf('#w08RoundList'), beforeBad);
      await page.locator('#w08AlertDismiss').click();
      await page.locator('#w08SummaryClearBtn').click();
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === '');
      assert.match(await innerTextOf('#w08ProjectResult'), /未载入项目级本地检查摘要/);

      // 2) 真实 W07 回执增量追加 3 轮（保留原始回执用于定位）、重复/混源拒绝、移除与恢复。
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
      await page.locator('#w08ReceiptsFileInput').setInputFiles(receiptBuffers.map((buffer, index) => ({
        name: 'SENTINEL_W07_RECEIPT_' + index + '.json', mimeType: 'application/json', buffer
      })));
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 3);
      assert.equal(await page.locator('#w08RoundList .w08-round-row button[data-action="w08-open-round-w07"]').first().isEnabled(), true);
      assert.match(await innerTextOf('#w08ScopeSummary'), /本地脱敏实测/);
      assert.equal(await page.locator('#w08RunSelect').count(), 0);
      assert.equal((await innerTextOf('#w08Panel')).includes('SENTINEL'), false);
      // 基线/截止切换与截止后隔离。
      await selectRoundOption('#w08CutoffSelect', 1);
      await waitFor(async () => (await page.locator('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell').count()) === 2);
      assert.match(await textOf('#w08RoundsMeta'), /排除后 1/);
      await selectRoundOption('#w08BaselineSelect', 0);
      await selectRoundOption('#w08CutoffSelect', 2);
      await waitFor(async () => (await page.locator('#w08TrendTable tbody tr[data-line="A"] td.w08-trend-cell').count()) === 3);
      // 同一批真实回执再次追加：重复轮次整批拒绝且保留 3 轮。
      await page.locator('#w08ReceiptsFileInput').setInputFiles([
        { name: 'dup.json', mimeType: 'application/json', buffer: receiptBuffers[0] }
      ]);
      await waitFor(async () => await page.locator('#w08Alert').isVisible());
      assert.match(await innerTextOf('#w08Alert'), /重复轮次|校验未通过|拒绝/);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 3);
      await page.locator('#w08AlertDismiss').click();
      // 混入合成回执：禁止混源，保留原 3 轮。
      await page.locator('#w08ReceiptsFileInput').setInputFiles([
        { name: 'mixed.json', mimeType: 'application/json', buffer: syntheticW07Buffer }
      ]);
      await waitFor(async () => await page.locator('#w08Alert').isVisible());
      assert.match(await innerTextOf('#w08Alert'), /混入合成与实测/);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 3);
      await page.locator('#w08AlertDismiss').click();
      // 移除一轮 -> 2 轮，状态/选择仍一致；清空 -> 恢复空态；恢复样例。
      await page.locator('#w08RoundList .w08-round-row').nth(1).locator('button[data-action="w08-remove-round"]').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 2);
      assert.equal(await page.locator('#w08BaselineSelect option').count(), 2);
      assert.equal(await page.locator('#w08CutoffSelect option').count(), 2);
      await page.locator('#w08SampleBtn').click();
      await waitFor(async () => (await page.locator('#w08DemoBanner').isVisible()) && (await page.locator('#w08RoundList .w08-round-row').count()) === 4);
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row').count(), 0);
      assert.equal(await page.locator('#w08DemoBanner').isVisible(), false);
    });

    await check('W08 当前失败/回执重关联/定位：单轮失败不报新增、回读档案精确重挂后回到 W07/W01/W02、冲突整批拒绝', async () => {
      // 单轮失败：只报当前失败/待复验，不声称新增回归或稳定/恢复。
      await page.locator('#w08ReceiptsFileInput').setInputFiles([
        { name: 'control-single-fail.json', mimeType: 'application/json', buffer: control2Buffer }
      ]);
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 1);
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row[data-category="current_failure"]').count()) === 1);
      assert.match(await innerTextOf('#w08FindingsChip'), /区间轮次不足 · 当前失败\/待复验 1/);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"]').count(), 0);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row[data-category="persistent_failure"]').count(), 0);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row[data-category="recovered"]').count(), 0);
      const singleRow = page.locator('#w08FindingList .w08-finding-row[data-category="current_failure"]').first();
      assert.equal(await singleRow.getAttribute('data-nature'), 'current-problem');
      assert.equal(await singleRow.getAttribute('data-current-state'), 'failed');
      const singleText = await singleRow.innerText();
      assert.match(singleText, /当前状态：当前失败/);
      assert.match(singleText, /性质：当前问题/);
      assert.match(singleText, /不宣称新增回归或连续失败/);
      assert.match(await innerTextOf('#w08SummaryStrip'), /当前问题/);
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);

      await page.locator('#w08ReceiptsFileInput').setInputFiles([
        { name: 'control-1.json', mimeType: 'application/json', buffer: control1Buffer },
        { name: 'control-2.json', mimeType: 'application/json', buffer: control2Buffer }
      ]);
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 2);
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"]').count()) === 1);
      const row = page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"]').first();
      assert.equal(await row.getAttribute('data-nature'), 'current-problem');
      assert.equal(await row.getAttribute('data-current-state'), 'failed');
      assert.match(await row.innerText(), /检查项-A-[0-9A-F]{6}/);
      const rowText = await row.innerText();
      assert.equal(rowText.includes('SENTINEL'), false);
      assert.equal(rowText.includes('A-REF-CONTROL-01'), false);
      assert.equal(rowText.includes('A-REFERENCE-CORE'), false);
      assert.equal(await row.locator('button[data-action="w08-open-w07"]').count(), 1);
      assert.equal(await row.locator('button[data-action="w08-open-w01"]').count(), 1);
      assert.equal(await row.locator('button[data-action="w08-open-log"]').count(), 1);
      // 证据详情含来源哈希/别名，不含原始 W07 标题。
      await row.locator('button[data-action="w08-show-evidence"]').click();
      await waitFor(async () => await page.locator('#w08EvidenceDetail').isVisible());
      const detailText = await innerTextOf('#w08EvidenceDetail');
      assert.match(detailText, /证据详情/);
      assert.match(detailText, /来源哈希 [0-9a-f]{64}/);
      assert.match(detailText, /失败-[0-9A-F]{8}/);
      assert.equal(detailText.includes('SENTINEL_W07_TITLE_W08_UI'), false);
      // W07 定位：打开 W07 面板并定位 A 线/失败测试。
      await row.locator('button[data-action="w08-open-w07"]').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      const w07Text = await innerTextOf('#w07Panel');
      assert.match(w07Text, /A-REFERENCE-CORE/);
      assert.match(w07Text, /A-REF-CONTROL-01/);
      await page.locator('#w08OpenTopBtn').click();
      await page.waitForSelector('#w08Panel:not([hidden])');
      // W01 定位：打开任务/失败测试。
      await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"] button[data-action="w08-open-w01"]').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      assert.match(await innerTextOf('#main'), /A-REFERENCE-CORE/);
      assert.match(await innerTextOf('#main'), /A-REF-CONTROL-01/);
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'redacted-local');
      await page.locator('#w08OpenTopBtn').click();
      await page.waitForSelector('#w08Panel:not([hidden])');
      // W02 日志定位：打开联合诊断并定位错误日志。
      await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"] button[data-action="w08-open-log"]').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      const diag = await innerTextOf('#diagnosisPanel');
      assert.match(diag, /A-REFERENCE-CORE|A-REF-CONTROL-01/);
      await page.locator('#w08OpenTopBtn').click();
      await page.waitForSelector('#w08Panel:not([hidden])');
      // 导出档案回读：无原始回执时定位按钮不出现，仅证据详情并明确说明不伪造。
      const ctrlArchive = await downloadContent('#w08ExportArchiveBtn', null);
      assert.equal(ctrlArchive.content.includes('SENTINEL'), false);
      assert.equal(ctrlArchive.content.includes('A-REF-CONTROL-01'), false);
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
      await page.locator('#w08ArchiveFileInput').setInputFiles([
        { name: 'control-archive.json', mimeType: 'application/json', buffer: Buffer.from(ctrlArchive.content, 'utf8') }
      ]);
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 2);
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"]').count()) === 1);
      const reloadedRow = page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"]').first();
      assert.equal(await reloadedRow.locator('button[data-action="w08-open-w07"]').count(), 0);
      assert.match(await reloadedRow.innerText(), /原始 W07 回执未随档案载入/);
      await reloadedRow.locator('button[data-action="w08-show-evidence"]').click();
      await waitFor(async () => await page.locator('#w08EvidenceDetail').isVisible());
      const reloadedDetail = await innerTextOf('#w08EvidenceDetail');
      assert.match(reloadedDetail, /未随档案载入原始 W07 回执/);
      assert.match(reloadedDetail, /无法打开原始任务\/日志/);
      assert.equal(reloadedDetail.includes('SENTINEL_W07_TITLE_W08_UI'), false);
      // 回读档案后再次追加原 W07 回执：按轮次键/来源哈希/重建摘要精确重关联，不增加轮数，恢复定位。
      await page.locator('#w08ReceiptsFileInput').setInputFiles([
        { name: 'reattach-control-1.json', mimeType: 'application/json', buffer: control1Buffer },
        { name: 'reattach-control-2.json', mimeType: 'application/json', buffer: control2Buffer }
      ]);
      await waitFor(async () => (await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"] button[data-action="w08-open-w07"]').count()) === 1);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 2);
      assert.match(await innerTextOf('#w08Status'), /重新关联/);
      assert.match(await innerTextOf('#w08Status'), /不增加轮数、不覆盖历史/);
      const reattachedRow = page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"]').first();
      assert.equal(await reattachedRow.locator('button[data-action="w08-open-w01"]').count(), 1);
      assert.equal(await reattachedRow.locator('button[data-action="w08-open-log"]').count(), 1);
      await reattachedRow.locator('button[data-action="w08-open-w07"]').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      assert.match(await innerTextOf('#w07Panel'), /A-REFERENCE-CORE/);
      await page.locator('#w08OpenTopBtn').click();
      await page.waitForSelector('#w08Panel:not([hidden])');
      await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"] button[data-action="w08-open-w01"]').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      assert.match(await innerTextOf('#main'), /A-REF-CONTROL-01/);
      await page.locator('#w08OpenTopBtn').click();
      await page.waitForSelector('#w08Panel:not([hidden])');
      // 同键冲突 + 新回执混合批次：原子拒绝，不增加轮数/不覆盖历史/保留现有重关联。
      await page.locator('#w08ReceiptsFileInput').setInputFiles([
        { name: 'new-control-3.json', mimeType: 'application/json', buffer: control3Buffer },
        { name: 'conflict-control-2.json', mimeType: 'application/json', buffer: controlConflictBuffer }
      ]);
      await waitFor(async () => await page.locator('#w08Alert').isVisible());
      const conflictAlert = await innerTextOf('#w08Alert');
      assert.match(conflictAlert, /来源哈希冲突/);
      assert.match(conflictAlert, /拒绝整批/);
      assert.equal(conflictAlert.includes('SENTINEL'), false);
      assert.equal(await page.locator('#w08RoundList .w08-round-row').count(), 2);
      assert.match(await innerTextOf('#w08RoundList'), /轮次-01/);
      assert.equal(await page.locator('#w08FindingList .w08-finding-row[data-category="new_failure"] button[data-action="w08-open-w07"]').count(), 1);
      await page.locator('#w08AlertDismiss').click();
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
    });

    await check('W08 窄屏/键盘/零外部请求与导出物回读校验', async () => {
      await page.locator('#w08ClearBtn').click();
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 0);
      await page.locator('#w08ArchiveFileInput').setInputFiles([
        { name: 'real.json', mimeType: 'application/json', buffer: realArchiveBuffer }
      ]);
      await waitFor(async () => (await page.locator('#w08RoundList .w08-round-row').count()) === 3);
      await page.locator('#w08SummaryFileInput').setInputFiles([
        { name: 'summary.json', mimeType: 'application/json', buffer: summaryBuffer }
      ]);
      await page.locator('#w08TargetShaInput').fill(summaryHead);
      await waitFor(async () => (await page.locator('#w08ProjectResult').getAttribute('data-ready')) === 'true');
      assert.equal(await page.locator('#w08ProjectResult').getAttribute('data-synthetic-demo'), 'false');
      await page.setViewportSize({ width: 390, height: 844 });
      await page.evaluate(() => window.scrollTo(0, 0));
      const overflow = await page.evaluate(() => {
        const root = document.documentElement;
        return { scrollWidth: root.scrollWidth, clientWidth: root.clientWidth, bodyScroll: document.body.scrollWidth };
      });
      assert.equal(overflow.scrollWidth <= overflow.clientWidth + 1, true, JSON.stringify(overflow));
      assert.equal(await page.locator('#w08Panel').evaluate((el) => el.scrollWidth <= el.clientWidth + 1), true, 'W08 面板横向溢出');
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      await screenshot('narrow-w08-overview.png');
      await page.locator('#w08LineFilter').focus();
      await page.locator('#w08LineFilter').selectOption('A');
      await waitFor(async () => await page.locator('#w08LineFilter').inputValue() === 'A');
      await page.locator('#w08ResetFilters').focus();
      await page.keyboard.press('Space');
      await waitFor(async () => await page.locator('#w08LineFilter').inputValue() === 'all');
      await page.locator('#w08ImportArchiveBtn').focus();
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'w08ImportReceiptsBtn');
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      assert.deepEqual(PAGE_ERRORS, []);
      assert.deepEqual(NETWORK_ATTEMPTS, []);
      assert.deepEqual(FAILED_FILE_REQUESTS, []);
      const consoleErrors = CONSOLE_MESSAGES.filter((item) => item.type === 'error');
      assert.deepEqual(consoleErrors, []);
      finalCspViolations = await cspViolationCount();
      assert.equal(finalCspViolations, 0);
      const storage = await browserStorageState();
      finalStorage = storage;
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
      const uniqueRequests = Array.from(new Set(REQUESTS.map(normalizeUrl)));
      for (const expected of [
        'file://<workbench>/index.html', 'file://<workbench>/assets/styles.css',
        'file://<workbench>/data/sample.js', 'file://<workbench>/assets/workbench-core.js',
        'file://<workbench>/assets/w11-core.js', 'file://<workbench>/data/compare-runs.js', 'file://<workbench>/assets/app.js'
      ]) {
        assert.equal(uniqueRequests.includes(expected), true, 'missing local request ' + expected);
      }
      assert.equal(uniqueRequests.every((url) => url.startsWith('file://') || url.startsWith('blob:')), true);
      assert.equal(uniqueRequests.length, 7, 'expected exactly 7 local resources');
      assert.equal(DOWNLOADS.every((item) => /^w08-(quality-history|quality-report)\.redacted\.(json|md)$/.test(item.suggestedFilename)), true);
      assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), [
        'desktop-w08-demo.png', 'desktop-w08-overview.png', 'narrow-w08-overview.png'
      ]);
      // 导出物直接回读校验：磁盘上的真实档案/报告与浏览器下载的可重载。
      const savedReport = JSON.parse(fs.readFileSync(path.join(EVIDENCE_DIR, 'w08-quality-report.redacted.json'), 'utf8'));
      assert.equal(savedReport.reportType, core.W08_REPORT_FORMAT);
      assert.equal(savedReport.rounds.length, 3);
      assert.equal(savedReport.projectChecks.analysis.localEvidenceReady, true);
      const savedArchive = JSON.parse(fs.readFileSync(path.join(EVIDENCE_DIR, 'w08-quality-history.redacted.json'), 'utf8'));
      assert.equal(savedArchive.format, core.W08_ARCHIVE_FORMAT);
      assert.equal(savedArchive.rounds.length, 3);
      assert.equal(savedArchive.projectSummary !== null, true);
      assert.equal(savedArchive.targetCommit, summaryHead);
      assert.equal(savedArchive.projectSummary.syntheticDemo, false);
      assert.equal(JSON.stringify(savedArchive).includes('SENTINEL'), false);
      assert.equal(JSON.stringify(savedReport).includes('可合并'), false);
      // 磁盘上持久化的三轮真实档案/报告也验证可直接加载。
      const persistentArchive = JSON.parse(fs.readFileSync(REAL_ARCHIVE, 'utf8'));
      assert.equal(persistentArchive.rules.rulesVersion, 'w08-rules/2');
      assert.equal(persistentArchive.rounds.length, 3);
      assert.equal(persistentArchive.rounds.every((round) => round.sourceType === 'redacted-local'), true);
      const persistentReport = JSON.parse(fs.readFileSync(path.join(REAL_REPORT_DIR, 'w08-quality-report.redacted.json'), 'utf8'));
      assert.equal(persistentReport.rounds.length, 3);
      assert.equal(persistentReport.lineTrends.length, 8);
    });
  } finally {
    if (browser) await browser.close();
  }
}

main().catch((error) => {
  fatalError = error && error.stack ? error.stack : String(error);
  console.error('W08 浏览器验收失败：' + fatalError);
  process.exitCode = 1;
}).finally(async () => {
  const uniqueFileRequests = Array.from(new Set(REQUESTS.map(normalizeUrl)));
  const report = {
    generatedAt: new Date().toISOString(),
    status: fatalError ? 'failed' : 'passed',
    stage: lastStage,
    runtime: {
      node: process.version,
      browser: fs.existsSync(CHROME_PATH) ? 'Google Chrome (headless, Playwright isolated profile)' : 'Playwright Chromium (headless, isolated profile)',
      offlineEmulation: true,
      workbenchPage: normalizeUrl(WORKBENCH_URL)
    },
    checks: CHECKS,
    screenshots: SCREENSHOTS,
    downloads: DOWNLOADS,
    requests: uniqueFileRequests,
    requestCount: REQUESTS.length,
    networkAttempts: NETWORK_ATTEMPTS,
    failedFileRequests: FAILED_FILE_REQUESTS,
    consoleMessages: CONSOLE_MESSAGES,
    pageErrors: PAGE_ERRORS,
    storage: finalStorage,
    cspViolations: finalCspViolations,
    failure: fatalError,
    evidenceDirectory: path.relative(ROOT, EVIDENCE_DIR) || '.'
  };
  const reportPath = path.join(EVIDENCE_DIR, 'w08-browser-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log('\n证据目录：' + path.relative(process.cwd(), EVIDENCE_DIR));
  console.log('W08 浏览器报告：' + path.relative(process.cwd(), reportPath));
  console.log('W08 通过检查：' + CHECKS.filter((item) => item.ok).length + ' / ' + CHECKS.length + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
});
