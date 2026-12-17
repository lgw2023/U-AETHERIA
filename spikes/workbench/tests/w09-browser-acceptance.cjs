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
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w09-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(ROOT, '..', '..');
const EVIDENCE_DIR = path.resolve(process.env.W09_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W09_CLI = path.join(ROOT, 'tools', 'w09-patrol.mjs');
const SYNTH_STATE = path.join(ROOT, 'data', 'w09-synthetic-patrol-state.json');
const core = (() => {
  const vm = require('node:vm');
  const src = fs.readFileSync(path.join(ROOT, 'assets', 'workbench-core.js'), 'utf8');
  const ctx = { TextEncoder, TextDecoder, console, Date, JSON, Math, Number, Object, Array, String, Boolean, RegExp, Error, TypeError, Set, Map, URL, URLSearchParams };
  vm.createContext(ctx);
  vm.runInContext(src, ctx);
  return ctx.WorkbenchCore;
})();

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
let finalStorage = null;
let finalCspViolations = null;
let fallbackRealDir = null;

fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
for (const name of [
  'desktop-w09-patrol.png', 'desktop-w09-demo.png', 'narrow-w09-patrol.png',
  'w09-browser-report.json', 'w09-daily-2026-12-19.redacted.md',
  'w09-daily-2026-12-19.redacted.json', 'w09-patrol-state.redacted.json'
]) {
  try { fs.rmSync(path.join(EVIDENCE_DIR, name), { force: true }); } catch (error) { /* 自有证据清理 */ }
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

function delay(ms) { return new Promise((resolve) => setTimeout(resolve, ms)); }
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
  const channel = (value) => { const v = value / 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
  return 0.2126 * channel(color.r) + 0.7152 * channel(color.g) + 0.0722 * channel(color.b);
}
function contrastRatio(foreground, background) {
  const fg = parseCssColor(foreground); const bg = parseCssColor(background);
  if (!fg || !bg || fg.a < 0.999 || bg.a < 0.999) return null;
  const l1 = relativeLuminance(fg); const l2 = relativeLuminance(bg);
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
    let muted = ''; let node = el;
    while (node && !muted) { muted = getComputedStyle(node).getPropertyValue('--ink-muted').trim(); node = node.parentElement; }
    return {
      color: cs.color, backgroundColor: cs.backgroundColor, borderColor: cs.borderTopColor,
      borderStyle: cs.borderTopStyle, borderWidth: cs.borderTopWidth, outlineColor: cs.outlineColor,
      outlineStyle: cs.outlineStyle, outlineWidth: cs.outlineWidth, outlineOffset: cs.outlineOffset,
      opacity: cs.opacity, cursor: cs.cursor, focusVisible: el.matches(':focus-visible'),
      disabled: el.disabled === true, panelBackground: panelBg, inkMuted: muted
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
  await page.mouse.move(4, 4); await delay(60);
  const normal = await readButtonComputedStyle(selector);
  assert.equal(normal.disabled, false, selector + ' 应可用');
  assert.equal(Number(normal.opacity), 1, selector + ' 启用态透明度');
  assert.equal(normal.borderStyle, 'solid', selector + ' 边框可见');
  assert.equal(parseFloat(normal.borderWidth) >= 1, true, selector + ' 边框宽度不足');
  assertContrastAtLeast(normal.color, normal.backgroundColor, 4.5, selector + ' 正常文字');
  assertContrastAtLeast(normal.borderColor, normal.panelBackground, 3.0, selector + ' 正常边界');
  assert.equal(normal.inkMuted !== '', true, selector + ' 容器需定义 --ink-muted');
  await page.locator(selector).hover(); await delay(220);
  const hover = await readButtonComputedStyle(selector);
  assert.equal(hover.borderStyle, 'solid', selector + ' hover 边框可见');
  assertContrastAtLeast(hover.color, hover.backgroundColor, 4.5, selector + ' hover 文字');
  assertContrastAtLeast(hover.borderColor, hover.panelBackground, 3.0, selector + ' hover 边界');
  assert.equal(hover.backgroundColor !== normal.backgroundColor || hover.borderColor !== normal.borderColor, true, selector + ' hover 区分');
  await page.mouse.move(4, 4); await delay(60);
  await focusViaKeyboardTab(selector); await delay(80);
  const focus = await readButtonComputedStyle(selector);
  assert.equal(focus.focusVisible, true, selector + ' 键盘焦点 :focus-visible');
  assert.equal(focus.outlineStyle, 'solid', selector + ' 焦点轮廓可见');
  assert.equal(parseFloat(focus.outlineWidth) >= 2, true, selector + ' 焦点轮廓宽度不足');
  assert.equal(parseFloat(focus.outlineOffset) >= 2, true, selector + ' 焦点轮廓偏移不足');
  assertContrastAtLeast(focus.color, focus.backgroundColor, 4.5, selector + ' 焦点文字');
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
async function openW09() {
  if (await page.locator('#w09Panel').isVisible()) return;
  await page.locator('#w09OpenTopBtn').click();
  await page.waitForSelector('#w09Panel:not([hidden])');
}

function findRealPatrolArtifact() {
  const envDir = process.env.W09_REAL_PATROL_DIR;
  if (envDir) {
    const dir = path.resolve(process.cwd(), envDir);
    const statePath = path.join(dir, 'w09-patrol-state.redacted.json');
    if (fs.existsSync(statePath)) return dir;
  }
  const candidates = fs.readdirSync(EVIDENCE_DIR)
    .filter((name) => name.startsWith('w09-patrol-real-'))
    .map((name) => path.join(EVIDENCE_DIR, name))
    .filter((dir) => fs.existsSync(path.join(dir, 'w09-patrol-state.redacted.json')))
    .sort();
  if (candidates.length) return candidates[candidates.length - 1];
  const dirName = 'w09-browser-fallback-real-' + process.pid;
  const res = spawnSync(process.execPath, [W09_CLI, '--runs', '1', '--retests', '0', '--out-dir', 'evidence/' + dirName, '--task-id', 'w09browser' + process.pid], {
    cwd: ROOT, encoding: 'utf8', timeout: 45000, env: Object.assign({}, process.env)
  });
  if (res.status !== 0) throw new Error('无法生成浏览器验收用真实巡检产物：' + (res.stderr || res.stdout));
  fallbackRealDir = path.join(EVIDENCE_DIR, dirName);
  return fallbackRealDir;
}

function cleanupFallbackReal(dir) {
  if (!dir) return;
  const statePath = path.join(dir, 'w09-patrol-state.redacted.json');
  if (!fs.existsSync(statePath)) return;
  const parsed = core.parseW09StateText(fs.readFileSync(statePath, 'utf8'));
  if (!parsed.ok) return;
  const files = [];
  for (const run of parsed.state.runs) {
    if (run.day) {
      files.push('w09-daily-' + run.day + '.redacted.md', 'w09-daily-' + run.day + '.redacted.json');
    }
  }
  files.push('w09-patrol-state.redacted.json');
  const unique = Array.from(new Set(files));
  const entries = fs.readdirSync(dir);
  if (!entries.every((name) => unique.includes(name))) return;
  for (const name of entries) fs.unlinkSync(path.join(dir, name));
  fs.rmdirSync(dir);
}

async function main() {
  const realDir = findRealPatrolArtifact();
  const realStatePath = path.join(realDir, 'w09-patrol-state.redacted.json');
  const realStateText = fs.readFileSync(realStatePath, 'utf8');
  const parsedReal = core.parseW09StateText(realStateText);
  assert.equal(parsedReal.ok, true, '真实 W09 状态校验失败');
  const realDay = parsedReal.state.lastDay;
  const synthText = fs.readFileSync(SYNTH_STATE, 'utf8');
  const parsedSynth = core.parseW09StateText(synthText);
  assert.equal(parsedSynth.ok, true, '合成样例校验失败');

  browser = await chromium.launch({
    executablePath: fs.existsSync(CHROME_PATH) ? CHROME_PATH : undefined,
    headless: true,
    args: ['--disable-gpu', '--no-first-run', '--no-default-browser-check', '--disable-extensions', '--disable-background-networking']
  });
  context = await browser.newContext({ acceptDownloads: true, viewport: { width: 1440, height: 1000 } });
  await context.setOffline(true);
  await context.route(/^(https?|wss?):/i, async (route) => {
    NETWORK_ATTEMPTS.push(route.request().url());
    await route.abort();
  });
  await context.addInitScript(() => {
    window.__w09CspViolations = [];
    document.addEventListener('securitypolicyviolation', (event) => {
      window.__w09CspViolations.push({ directive: event.violatedDirective || 'unknown' });
    });
    window.__w09NetworkAttempts = [];
    const note = (kind, target) => { try { window.__w09NetworkAttempts.push(kind + ':' + String(target || '')); } catch (e) { /* 忽略 */ } };
    if (window.fetch) window.fetch = function (input) { note('fetch', input); return Promise.reject(new Error('offline')); };
    if (window.XMLHttpRequest) {
      const open = XMLHttpRequest.prototype.open;
      XMLHttpRequest.prototype.open = function (method, url) { note('xhr', url); return open.apply(this, arguments); };
    }
    if (window.WebSocket) window.WebSocket = function (url) { note('ws', url); throw new Error('offline'); };
    if (navigator.sendBeacon) navigator.sendBeacon = function (url) { note('beacon', url); return false; };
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

  await check('W09 入口紧凑可发现、既有入口保留、初始空态/浅色按钮/焦点/禁用与页头隔离', async () => {
    assert.equal(await page.locator('#w09Entry').isVisible(), true);
    assert.equal(await page.locator('#w09OpenTopBtn').isVisible(), true);
    assert.equal(await page.locator('#w07Entry').isVisible(), true);
    assert.equal(await page.locator('#w08Entry').isVisible(), true);
    assert.equal(await page.locator('#compareBanner').isVisible(), true);
    assert.equal(await page.locator('#w09Entry').evaluate((el) => el.getBoundingClientRect().height) < 140, true, 'W09 入口应紧凑');
    assert.match(await textOf('#w09EntrySummary'), /尚未载入巡检状态/);
    const topStyle = await readButtonComputedStyle('#w09OpenTopBtn');
    assert.equal(topStyle.color, 'rgb(245, 239, 225)');
    assert.equal(topStyle.backgroundColor, 'rgba(0, 0, 0, 0)');
    await assertLightButtonStates('#w09OpenBtn');
    const noteColor = await page.evaluate(() => getComputedStyle(document.querySelector('#w09EntrySummary')).color);
    assert.equal(noteColor, 'rgb(77, 90, 84)');
    assertContrastAtLeast(noteColor, await readOpaqueBackdrop('#w09EntrySummary'), 4.5, '#w09Entry 文本');
    await page.locator('#w09OpenBtn').click();
    await page.waitForSelector('#w09Panel:not([hidden])');
    assert.equal(await page.locator('#workbenchMain').isHidden(), true);
    assert.equal(await page.locator('#compareBanner').isHidden(), true);
    assert.equal(await page.locator('#w09Entry').isHidden(), true);
    assert.equal(await page.locator('#w09OpenTopBtn').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#w09OpenBtn').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#w09ExportMdBtn').isDisabled(), true);
    assert.equal(await page.locator('#w09ExportJsonBtn').isDisabled(), true);
    assert.equal(await page.locator('#w09ExportStateBtn').isDisabled(), true);
    for (const selector of ['#w09ExportMdBtn', '#w09ExportJsonBtn']) {
      const disabledStyle = await readButtonComputedStyle(selector);
      assert.equal(disabledStyle.disabled, true);
      assert.equal(parseFloat(disabledStyle.opacity) < 0.7, true);
      assert.equal(disabledStyle.cursor, 'not-allowed');
    }
    assert.match(await innerTextOf('#w09AlertList'), /尚未载入巡检状态/);
    assert.match(await innerTextOf('#w09GapsChip'), /—|缺口/);
    assert.equal(await page.locator('#w09DemoBanner').isHidden(), true);
    assert.match(await innerTextOf('#w09ProjectIsolationNote'), /语义隔离/);
    await assertLightButtonStates('#w09SampleBtn');
    await page.locator('#w09SampleBtn').focus();
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    await page.locator('#w09ClearBtn').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    await page.locator('#w09BackBtn').click();
    await page.waitForSelector('#workbenchMain:not([hidden])');
    assert.equal(await page.locator('#compareBanner').isVisible(), true);
    assert.equal(await page.locator('#w09Entry').isVisible(), true);
    assert.equal(await page.locator('#w09OpenTopBtn').getAttribute('aria-expanded'), 'false');
  });

  await check('W09 合成样例导入：状态/日切换/过滤/详情追溯/复验前后对照/缺口显示与无原始泄漏', async () => {
    await openW09();
    await page.locator('#w09FileInput').setInputFiles([{ name: 'synthetic-patrol.json', mimeType: 'application/json', buffer: Buffer.from(synthText, 'utf8') }]);
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    assert.equal(await page.locator('#w09DemoBanner').isVisible(), true);
    assert.match(await innerTextOf('#w09DemoBanner'), /合成演示（非实测）.*executed=false/);
    assert.match(await textOf('#w09SourceChip'), /合成演示（非实测）/);
    assert.match(await textOf('#w09BaselineChip'), /固定基线/);
    assert.equal(await page.locator('#w09DaySelect option').count(), 2);
    assert.equal(await page.locator('#w09DaySelect').inputValue(), '2026-12-19');
    const day2Summary = await innerTextOf('#w09SummaryStrip');
    assert.match(day2Summary, /仍需跟进\s*5/);
    assert.match(day2Summary, /待确认\s*2/);
    assert.match(day2Summary, /确认回归\s*2/);
    assert.match(day2Summary, /单次抖动消退\s*1/);
    assert.match(day2Summary, /当日复验\s*4/);
    assert.match(await textOf('#w09HealthChip'), /需关注/);
    assert.match(await innerTextOf('#w09GapsChip'), /已知缺口 4/);
    assert.match(await innerTextOf('#w09GapSummary'), /合成演示（非实测/);
    assert.match(await innerTextOf('#w09GapSummary'), /insufficient-baseline|样本不足/);
    assert.match(await innerTextOf('#w09GapSummary'), /项目隔离/);
    const knownText = await innerTextOf('#w09KnownGapList');
    for (const line of ['V 线', 'T 线', 'D 线', 'W 工作台']) assert.equal(knownText.includes(line), true, 'known gap missing ' + line);
    assert.match(knownText, /非失败、非告警/);
    const panelText = await innerTextOf('#w09Panel');
    for (const raw of ['SYN-A-01', 'SYN-A-06', 'A-W09-SYNTH', 'w09-synth-demo-r1', 'w09-synth-ios-v1']) {
      assert.equal(panelText.includes(raw), false, 'raw synthetic identifier leaked: ' + raw);
    }
    assert.match(panelText, /W08 项目级 summary|语义隔离/);
    // 日切换：day1 当日新增/复验/恢复不同。
    await page.locator('#w09DaySelect').selectOption('2026-12-18');
    await waitFor(async () => (await page.locator('#w09DaySelect').inputValue()) === '2026-12-18');
    const day1Summary = await innerTextOf('#w09SummaryStrip');
    assert.match(day1Summary, /当日新增\s*4/);
    assert.match(day1Summary, /当日恢复\s*0/);
    assert.match(day1Summary, /当日复发\s*0/);
    assert.match(day1Summary, /当日复验\s*4/);
    assert.match(day1Summary, /仍需跟进\s*4/);
    assert.match(day1Summary, /待确认\s*3/);
    assert.match(day1Summary, /持续\s*1/);
    assert.match(day1Summary, /截至当日末累计告警\s*4/);
    assert.match(day1Summary, /单次抖动消退\s*0/);
    assert.equal(await page.locator('#w09AlertList .w09-alert-row').count(), 4, 'day1 as-of snapshot should contain only 4 alerts');
    assert.match(await innerTextOf('#w09FilterMeta'), /显示 4 \/ 4/);
    const day1ListText = await innerTextOf('#w09AlertList');
    assert.equal(day1ListText.includes('2026-12-19'), false, 'day1 alert list must not show future day values');
    assert.match(day1ListText, /最近 2026-12-18/);
    assert.match(day1ListText, /复发 0 次/);
    assert.match(await innerTextOf('#w09DayMeta'), /完整当前状态快照/);
    assert.match(await innerTextOf('#w09DayMeta'), /2026-12-18T23:59:59\.999Z/);
    assert.match(await textOf('#w09HealthChip'), /需关注/);
    assert.match(await textOf('#w09BaselineChip'), /固定基线/);
    const day1GapText = await innerTextOf('#w09GapSummary');
    assert.match(day1GapText, /基线样本：3\/3/);
    assert.match(day1GapText, /历史还原=可完整还原/);
    assert.match(day1GapText, /完整当前状态快照/);
    assert.equal(day1GapText.includes('2026-12-19'), false, 'day1 gap/gap summary must not show future dates');
    const day1PendingRow = page.locator('#w09AlertList .w09-alert-row').filter({ hasText: '待确认' }).first();
    await day1PendingRow.locator('button[data-w09-action="select-alert"]').click();
    await waitFor(async () => await page.locator('#w09AlertDetail').isVisible());
    const day1Detail = await innerTextOf('#w09AlertDetail');
    assert.match(day1Detail, /截至所选 UTC 日末快照/);
    assert.equal(day1Detail.includes('2026-12-19'), false, 'day1 alert detail must not show future values');
    assert.equal(await page.locator('#w09AlertDetail table tbody tr').count(), 2, 'day1 detail should have initial + 1 retest only');
    await page.locator('#w09AlertDetail button[data-w09-action="close-detail"]').click();
    await waitFor(async () => await page.locator('#w09AlertDetail').isHidden());
    await page.locator('#w09DaySelect').selectOption('2026-12-19');
    await waitFor(async () => (await page.locator('#w09DaySelect').inputValue()) === '2026-12-19');
    // 过滤：线别/状态/类型/关键词/重置。
    await page.locator('#w09LineFilter').selectOption('A');
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 5);
    assert.match(await innerTextOf('#w09FilterMeta'), /显示 5 \/ 8/);
    await page.locator('#w09StatusFilter').selectOption('persistent');
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 1);
    assert.match(await innerTextOf('#w09AlertList'), /性能变慢/);
    assert.match(await innerTextOf('#w09AlertList'), /确认性能回归/);
    await page.locator('#w09ResetFilters').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    await page.locator('#w09TypeFilter').selectOption('compatibility');
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 1);
    await page.locator('#w09QueryInput').fill('不存在的关键词');
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    assert.match(await innerTextOf('#w09AlertList'), /没有匹配告警/);
    await page.locator('#w09ResetFilters').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    // 详情：待确认性能抖动含模拟复验前后对照。
    const pendingRow = page.locator('#w09AlertList .w09-alert-row').filter({ hasText: '待确认' }).filter({ hasText: '性能变慢' }).first();
    await pendingRow.locator('button[data-w09-action="select-alert"]').click();
    await waitFor(async () => await page.locator('#w09AlertDetail').isVisible());
    const detailText = await innerTextOf('#w09AlertDetail');
    assert.match(detailText, /稳定身份：告警-A-[0-9A-F]{8}/);
    assert.match(detailText, /初判/);
    assert.match(detailText, /复验前后对照/);
    assert.match(detailText, /模拟复验（非实际执行）/);
    assert.match(detailText, /证据追溯/);
    assert.match(detailText, /sourceHash [0-9a-f]{12}/);
    assert.match(detailText, /轮次-\d{2}/);
    assert.equal(detailText.includes('SYN-A-01'), false);
    assert.equal(await page.locator('#w09AlertDetail table tbody tr').count() >= 2, true, '详情需包含初判+复验行');
    assert.match(await innerTextOf('#w09ProjectIsolationNote'), /不授予合并或发行结论/);
    await page.locator('#w09AlertDetail button[data-w09-action="close-detail"]').click();
    await waitFor(async () => await page.locator('#w09AlertDetail').isHidden());
    // 轮次表逐轮标注合成演示与 known gaps。
    const runTableText = await innerTextOf('#w09RunTable');
    assert.match(runTableText, /合成演示（模拟，非实际执行）/);
    assert.match(runTableText, /自动复验轮次/);
    assert.equal(await page.locator('#w09RunTable tr[data-execution="synthetic"]').count(), 4);
    await page.waitForFunction(() => !document.querySelector('#toastRegion .toast'));
    await screenshot('desktop-w09-demo.png');
  });

  await check('W09 详情复验对照/告警状态筛选（复发与覆盖缺失）与日报 Markdown/JSON/状态导出、确定性、回读一致', async () => {
    // 复发告警详情。
    const recurrenceRow = page.locator('#w09AlertList .w09-alert-row').filter({ hasText: '复发' }).filter({ hasText: '测试失败' }).first();
    await recurrenceRow.locator('button[data-w09-action="select-alert"]').click();
    await waitFor(async () => await page.locator('#w09AlertDetail').isVisible());
    const recDetail = await innerTextOf('#w09AlertDetail');
    assert.match(recDetail, /状态：复发/);
    assert.match(recDetail, /复验前后对照/);
    assert.match(recDetail, /仍异常/);
    assert.match(recDetail, /未复现（不抹除初判）/);
    assert.equal(await page.locator('#w09AlertDetail table tbody tr').count(), 3);
    await page.locator('#w09AlertDetail button[data-w09-action="close-detail"]').click();
    await waitFor(async () => await page.locator('#w09AlertDetail').isHidden());
    await page.locator('#w09StatusFilter').selectOption('coverage_missing');
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 1);
    assert.match(await innerTextOf('#w09AlertList'), /覆盖\/数据缺失/);
    await page.locator('#w09ResetFilters').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    assert.equal(await page.locator('#w09ExportMdBtn').isEnabled(), true);
    await assertLightButtonStates('#w09ExportJsonBtn');
    const md1 = await downloadContent('#w09ExportMdBtn', 'w09-daily-2026-12-19.redacted.md');
    assert.equal(md1.suggestedFilename, 'w09-daily-2026-12-19.redacted.md');
    assert.match(md1.content, /UTC/);
    assert.match(md1.content, /合成演示/);
    assert.match(md1.content, /已知未接入/);
    assert.equal(md1.content.includes('SYN-A-01'), false);
    assert.equal(md1.content.includes('A-W09-SYNTH'), false);
    const json1 = await downloadContent('#w09ExportJsonBtn', 'w09-daily-2026-12-19.redacted.json');
    assert.equal(json1.suggestedFilename, 'w09-daily-2026-12-19.redacted.json');
    const parsedJson = core.parseW09DailyReportText(json1.content);
    assert.equal(parsedJson.ok, true, JSON.stringify(parsedJson.errors || []));
    assert.equal(parsedJson.report.synthetic, true);
    assert.equal(parsedJson.report.day, '2026-12-19');
    assert.equal(parsedJson.report.summary.followUpCount, 5);
    assert.equal(parsedJson.report.alerts.length, 8);
    assert.equal(parsedJson.report.runs.length, 4);
    assert.equal(json1.content.includes('SYN-A-01'), false);
    const json2 = await downloadContent('#w09ExportJsonBtn', null);
    assert.equal(json2.content, json1.content, '重复导出 JSON 必须确定一致');
    const stateExp = await downloadContent('#w09ExportStateBtn', 'w09-patrol-state.redacted.json');
    assert.equal(stateExp.suggestedFilename, 'w09-patrol-state.redacted.json');
    assert.equal(stateExp.content, synthText);
    assert.equal(core.parseW09StateText(stateExp.content).ok, true);
    // 下载保存的 markdown 与 JSON 文件均存在于 evidence。
    assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, 'w09-daily-2026-12-19.redacted.md')), true);
    assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, 'w09-daily-2026-12-19.redacted.json')), true);
    assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, 'w09-patrol-state.redacted.json')), true);
    // 回读：清空后导入日报 JSON，应核对指纹并恢复同一天/同告警/同状态。
    await page.locator('#w09ClearBtn').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    await page.locator('#w09FileInput').setInputFiles([{ name: 'w09-daily-2026-12-19.redacted.json', mimeType: 'application/json', buffer: Buffer.from(json1.content, 'utf8') }]);
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    assert.equal(await page.locator('#w09DaySelect').inputValue(), '2026-12-19');
    assert.match(await innerTextOf('#w09Status'), /回读状态/);
    assert.equal(await page.locator('#w09DemoBanner').isVisible(), true);
    const mdAfterReadback = await downloadContent('#w09ExportMdBtn', null);
    assert.equal(mdAfterReadback.content, md1.content, '回读后导出一致');
    // 回读状态导出。
    await page.locator('#w09ClearBtn').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    await page.locator('#w09FileInput').setInputFiles([{ name: 'w09-patrol-state.redacted.json', mimeType: 'application/json', buffer: Buffer.from(stateExp.content, 'utf8') }]);
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    assert.match(await innerTextOf('#w09Status'), /已载入 W09 巡检状态/);
  });

  await check('W09 真实巡检产物导入：真实执行/版本/已知缺口/告警空态/日报回读与真实导出不冒充合成', async () => {
    await page.locator('#w09ClearBtn').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    await page.locator('#w09FileInput').setInputFiles([{ name: 'w09-patrol-state.redacted.json', mimeType: 'application/json', buffer: Buffer.from(realStateText, 'utf8') }]);
    await waitFor(async () => (await page.locator('#w09RunTable tr[data-execution="executed"]').count()) === parsedReal.state.runs.length);
    assert.equal(await page.locator('#w09DemoBanner').isHidden(), true);
    assert.match(await textOf('#w09SourceChip'), /本地脱敏实测/);
    assert.match(await innerTextOf('#w09ScopeSummary'), /本地脱敏实测巡检（真实执行）/);
    assert.equal(await page.locator('#w09DaySelect').inputValue(), realDay);
    assert.match(await textOf('#w09BaselineChip'), /固定基线|基线样本收集中/);
    const runText = await innerTextOf('#w09RunTable');
    assert.match(runText, /真实 W07 白名单采集/);
    assert.match(runText, /Git [0-9a-f]{12} · 工作树/);
    assert.match(runText, /采集质量通过/);
    assert.equal(runText.includes('合成演示（模拟'), false);
    const panel = await innerTextOf('#w09Panel');
    assert.match(panel, /V 线|T 线|D 线|W 工作台/);
    assert.match(panel, /已知未接入/);
    assert.match(panel, /项目隔离/);
    assert.equal(panel.includes('/Volumes/'), false);
    assert.equal(await page.locator('#w09AlertList .w09-alert-row').count(), parsedReal.state.alerts.length);
    if (parsedReal.state.alerts.length === 0) {
      assert.match(await innerTextOf('#w09AlertList'), /当前状态尚无告警记录/);
    }
    // 真实日报导出（不保存动态日期文件，直接解析与回读）：执行来源标注真实、指纹一致。
    const realJson = await downloadContent('#w09ExportJsonBtn', null);
    assert.equal(realJson.suggestedFilename, 'w09-daily-' + realDay + '.redacted.json');
    const parsedRealReport = core.parseW09DailyReportText(realJson.content);
    assert.equal(parsedRealReport.ok, true, JSON.stringify(parsedRealReport.errors || []));
    assert.equal(parsedRealReport.report.synthetic, false);
    assert.equal(parsedRealReport.report.runs.length > 0, true);
    assert.equal(parsedRealReport.report.runs.every((r) => r.executed === true && r.synthetic === false && r.executionLabel.includes('真实 W07')), true);
    assert.equal(parsedRealReport.report.sourceLabel.includes('真实执行'), true);
    assert.equal(realJson.content.includes('/Volumes/'), false);
    const realMd = await downloadContent('#w09ExportMdBtn', null);
    assert.match(realMd.content, /本地脱敏实测巡检（真实执行）/);
    assert.equal(realMd.content.includes('/Volumes/'), false);
    // 回读真实日报 JSON。
    await page.locator('#w09ClearBtn').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    await page.locator('#w09FileInput').setInputFiles([{ name: realJson.suggestedFilename, mimeType: 'application/json', buffer: Buffer.from(realJson.content, 'utf8') }]);
    await waitFor(async () => (await page.locator('#w09RunTable tr[data-execution="executed"]').count()) === parsedRealReport.report.runs.length);
    assert.match(await innerTextOf('#w09Status'), /回读状态/);
    assert.equal(await page.locator('#w09DaySelect').inputValue(), realDay);
    await page.waitForFunction(() => !document.querySelector('#toastRegion .toast'));
    await screenshot('desktop-w09-patrol.png');
  });

  await check('W09 导入安全拒绝/状态保持、窄屏无溢出、键盘筛选重置、零外部网络/存储/CSP 与截图证据', async () => {
    // 非法 JSON / 篡改日报 / 未知字段哨兵 / 超限输入：拒绝且保留当前真实状态。
    const beforeRuns = await page.locator('#w09RunTable tr[data-execution="executed"]').count();
    await page.locator('#w09FileInput').setInputFiles([{ name: 'bad.json', mimeType: 'application/json', buffer: Buffer.from('{bad json', 'utf8') }]);
    await waitFor(async () => await page.locator('#w09Alert').isVisible());
    let alertText = await innerTextOf('#w09Alert');
    assert.match(alertText, /导入失败/);
    assert.equal(alertText.includes('bad.json'), false);
    assert.equal(alertText.includes('SENTINEL'), false);
    const reportObj = JSON.parse(fs.readFileSync(path.join(EVIDENCE_DIR, 'w09-daily-2026-12-19.redacted.json'), 'utf8'));
    reportObj.summary.followUpCount += 1;
    await page.locator('#w09FileInput').setInputFiles([{ name: 'tampered-report.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(reportObj), 'utf8') }]);
    await waitFor(async () => /日报校验\/回读一致性未通过|导入失败/.test(await innerTextOf('#w09Alert')));
    const stateObj = JSON.parse(synthText);
    stateObj.__sentinel = '<img src=x onerror=alert(1)> SENTINEL_RAW_LOG';
    await page.locator('#w09FileInput').setInputFiles([{ name: 'tampered-state.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(stateObj), 'utf8') }]);
    await waitFor(async () => /状态校验未通过|导入失败/.test(await innerTextOf('#w09Alert')));
    alertText = await innerTextOf('#w09Alert');
    assert.equal(alertText.includes('SENTINEL_RAW_LOG'), false);
    assert.equal(alertText.includes('tampered-state.json'), false);
    const oversized = Buffer.alloc(core.W09_MAX_REPORT_BYTES + 1, 'x');
    await page.locator('#w09FileInput').setInputFiles([{ name: 'oversized.json', mimeType: 'application/json', buffer: oversized }]);
    await waitFor(async () => /导入失败/.test(await innerTextOf('#w09Alert')));
    assert.equal(await page.locator('#w09RunTable tr[data-execution="executed"]').count(), beforeRuns, '失败导入不得改变当前状态');
    await page.locator('#w09AlertDismiss').click();
    // 切换合成样例验证窄屏与键盘。
    await page.locator('#w09ClearBtn').click();
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 0);
    await page.locator('#w09FileInput').setInputFiles([{ name: 'synthetic.json', mimeType: 'application/json', buffer: Buffer.from(synthText, 'utf8') }]);
    await waitFor(async () => (await page.locator('#w09AlertList .w09-alert-row').count()) === 8);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.evaluate(() => window.scrollTo(0, 0));
    const overflow = await page.evaluate(() => ({
      scrollWidth: document.documentElement.scrollWidth,
      clientWidth: document.documentElement.clientWidth,
      bodyScroll: document.body.scrollWidth
    }));
    assert.equal(overflow.scrollWidth <= overflow.clientWidth + 1, true, JSON.stringify(overflow));
    assert.equal(await page.locator('#w09Panel').evaluate((el) => el.scrollWidth <= el.clientWidth + 1), true, 'W09 面板窄屏横向溢出');
    await page.waitForFunction(() => !document.querySelector('#toastRegion .toast'));
    await screenshot('narrow-w09-patrol.png');
    await page.locator('#w09LineFilter').focus();
    await page.locator('#w09LineFilter').selectOption('A');
    await waitFor(async () => (await page.locator('#w09LineFilter').inputValue()) === 'A');
    await page.locator('#w09ResetFilters').focus();
    await page.keyboard.press('Space');
    await waitFor(async () => (await page.locator('#w09LineFilter').inputValue()) === 'all');
    await page.locator('#w09ImportBtn').focus();
    await page.keyboard.press('Tab');
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'w09SampleBtn');
    const storage = await page.evaluate(() => {
      let local = 0; let session = 0;
      try { local = localStorage.length; } catch (e) { local = 'blocked'; }
      try { session = sessionStorage.length; } catch (e) { session = 'blocked'; }
      return { local, session, network: window.__w09NetworkAttempts || [] };
    });
    finalStorage = { local: storage.local, session: storage.session };
    finalCspViolations = await page.evaluate(() => window.__w09CspViolations || []);
    assert.equal(storage.local === 0 || storage.local === 'blocked', true);
    assert.equal(storage.session === 0 || storage.session === 'blocked', true);
    assert.deepEqual(storage.network, []);
    assert.deepEqual(NETWORK_ATTEMPTS, []);
    assert.deepEqual(PAGE_ERRORS, []);
    assert.deepEqual(FAILED_FILE_REQUESTS, []);
    assert.deepEqual(finalCspViolations, []);
    assert.equal(CONSOLE_MESSAGES.filter((m) => m.type === 'error').length, 0);
    const uniqueRequests = Array.from(new Set(REQUESTS.map(normalizeUrl)));
    for (const expected of [
      'file://<workbench>/index.html', 'file://<workbench>/assets/styles.css',
      'file://<workbench>/data/sample.js', 'file://<workbench>/assets/workbench-core.js',
      'file://<workbench>/assets/w11-core.js', 'file://<workbench>/data/compare-runs.js', 'file://<workbench>/assets/app.js'
    ]) {
      assert.equal(uniqueRequests.includes(expected), true, 'missing local resource ' + expected);
    }
    assert.equal(uniqueRequests.every((url) => url.startsWith('file://') || url.startsWith('blob:')), true);
    assert.equal(uniqueRequests.length, 7, 'expected exactly 7 local resources');
    assert.equal(DOWNLOADS.every((item) => /^w09-(daily-\d{4}-\d{2}-\d{2}\.redacted\.(md|json)|patrol-state\.redacted\.json)$/.test(item.suggestedFilename)), true);
    assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), ['desktop-w09-demo.png', 'desktop-w09-patrol.png', 'narrow-w09-patrol.png']);
  });
}

main().catch((error) => {
  fatalError = error && error.stack ? error.stack : String(error);
  console.error('W09 浏览器验收失败：' + fatalError);
  process.exitCode = 1;
}).finally(async () => {
  if (browser) await browser.close();
  cleanupFallbackReal(fallbackRealDir);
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
  const reportPath = path.join(EVIDENCE_DIR, 'w09-browser-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log('\n证据目录：' + path.relative(process.cwd(), EVIDENCE_DIR));
  console.log('W09 浏览器报告：' + path.relative(process.cwd(), reportPath));
  console.log('W09 通过检查：' + CHECKS.filter((item) => item.ok).length + ' / ' + CHECKS.length + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
});
