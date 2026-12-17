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
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w07-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const REPO_ROOT = path.resolve(ROOT, '..', '..');
const EVIDENCE_DIR = path.resolve(process.env.W07_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const CLI = path.join(ROOT, 'tools', 'w07-collect.mjs');
const ROUND_1 = path.join(EVIDENCE_DIR, 'w07-real-round-1.json');
const ROUND_2 = path.join(EVIDENCE_DIR, 'w07-real-round-2.json');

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
let syntheticReceipt = null;
let tamperedSynthetic = null;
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

async function waitFor(predicate, timeoutMs = 8000, intervalMs = 40) {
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
  return {
    r: Number(match[1]),
    g: Number(match[2]),
    b: Number(match[3]),
    a: match[4] === undefined ? 1 : Number(match[4])
  };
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
  const style = await page.evaluate((sel) => {
    const el = document.querySelector(sel);
    const cs = getComputedStyle(el);
    let backdrop = el.parentElement;
    let panelBg = 'rgba(0, 0, 0, 0)';
    while (backdrop) {
      const bg = getComputedStyle(backdrop).backgroundColor;
      const match = bg.match(/^rgba?\((\d+),\s*(\d+),\s*(\d+)(?:,\s*([\d.]+))?\)$/);
      if (match && (match[4] === undefined || Number(match[4]) >= 0.999)) {
        panelBg = bg;
        break;
      }
      backdrop = backdrop.parentElement;
    }
    let muted = '';
    let node = el;
    while (node && !muted) {
      muted = getComputedStyle(node).getPropertyValue('--ink-muted').trim();
      node = node.parentElement;
    }
    return {
      color: cs.color,
      backgroundColor: cs.backgroundColor,
      borderColor: cs.borderTopColor,
      borderStyle: cs.borderTopStyle,
      borderWidth: cs.borderTopWidth,
      outlineColor: cs.outlineColor,
      outlineStyle: cs.outlineStyle,
      outlineWidth: cs.outlineWidth,
      outlineOffset: cs.outlineOffset,
      opacity: cs.opacity,
      cursor: cs.cursor,
      focusVisible: el.matches(':focus-visible'),
      disabled: el.disabled === true,
      panelBackground: panelBg,
      inkMuted: muted
    };
  }, selector);
  return style;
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
  assert.equal(normal.inkMuted !== '', true, selector + ' 所在 W07 容器必须定义 --ink-muted');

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
  assertContrastAtLeast(focus.borderColor, focus.panelBackground, 3.0, selector + ' 焦点边框');
  await page.evaluate((sel) => { document.querySelector(sel).blur(); }, selector);
  return { normal, hover, focus };
}

async function ensureOfficialRounds() {
  for (const [n, file] of [[1, ROUND_1], [2, ROUND_2]]) {
    if (fs.existsSync(file)) continue;
    const res = spawnSync(process.execPath, [CLI, '--profile', 'all', '--out', path.relative(REPO_ROOT, file)], {
      cwd: REPO_ROOT, encoding: 'utf8', timeout: 60000
    });
    assert.equal(res.status, 0, '生成真实回执失败：' + res.stderr);
  }
}

async function screenshot(name) {
  const filePath = path.join(EVIDENCE_DIR, name);
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    return new Promise((resolve) => {
      requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 100)));
    });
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

async function openW07() {
  if (await page.locator('#w07Panel').isVisible()) return;
  await page.locator('#w07OpenBtn').click();
  await page.waitForSelector('#w07Panel:not([hidden])');
}

async function backFromW07() {
  await page.locator('#w07BackBtn').click();
  await page.waitForSelector('#workbenchMain:not([hidden])');
}

async function importW07(files) {
  await openW07();
  await page.locator('#w07FileInput').setInputFiles(files);
}

async function waitForArchiveCount(count) {
  await waitFor(async () => {
    const options = await page.locator('#w07RunSelect option').count();
    return options === count;
  });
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
  return page.evaluate(() => Array.isArray(window.__w07CspViolations) ? window.__w07CspViolations.length : 0);
}

async function main() {
  await ensureOfficialRounds();
  const { loadWorkbenchCore } = await import(pathToFileURL(path.join(ROOT, 'tools', 'w04-receipt.mjs')).href);
  core = loadWorkbenchCore();
  syntheticReceipt = core.buildW07SyntheticReceipt();
  assert.ok(syntheticReceipt);
  tamperedSynthetic = JSON.parse(JSON.stringify(syntheticReceipt));
  tamperedSynthetic.meta.title = 'SENTINEL_TITLE_9F3A';
  tamperedSynthetic.meta.w07.lines[0].targetLabel = 'SENTINEL_LABEL_9F3B';
  tamperedSynthetic.meta.w07.lines[0].gaps[0].text = 'SENTINEL_GAP_9F3C';
  assert.equal(core.parseW07ReceiptText(JSON.stringify(tamperedSynthetic)).ok, true);
  const badReceipt = JSON.parse(JSON.stringify(syntheticReceipt));
  badReceipt.meta.w07.lines[0].targetLabel = '<img src=x onerror=alert(1)> SENTINEL_BAD_9F3D';
  const round1Buffer = fs.readFileSync(ROUND_1);
  const round2Buffer = fs.readFileSync(ROUND_2);

  const executablePath = fs.existsSync(CHROME_PATH) ? CHROME_PATH : undefined;
  browser = await chromium.launch({
    headless: true,
    executablePath,
    args: [
      '--disable-background-networking',
      '--disable-component-update',
      '--disable-sync',
      '--no-first-run',
      '--no-default-browser-check',
      '--disable-features=Translate,MediaRouter,OptimizationHints,AutofillServerCommunication'
    ]
  });
  try {
    context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
      deviceScaleFactor: 1,
      locale: 'zh-CN',
      timezoneId: 'UTC',
      acceptDownloads: true
    });
    await context.setOffline(true);
    await context.route(/^(https?|wss?):/i, async (route) => {
      NETWORK_ATTEMPTS.push(route.request().url());
      await route.abort();
    });
    await context.addInitScript(() => {
      window.__w07CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => {
        window.__w07CspViolations.push({ directive: event.violatedDirective || 'unknown' });
      });
    });
    page = await context.newPage();
    page.on('request', (request) => { REQUESTS.push(request.url()); });
    page.on('requestfailed', (request) => {
      const url = request.url();
      if (url.startsWith('file://')) {
        FAILED_FILE_REQUESTS.push({ url: normalizeUrl(url), error: request.failure() ? request.failure().errorText : 'unknown' });
      }
    });
    page.on('console', (message) => { CONSOLE_MESSAGES.push({ type: message.type(), text: message.text() }); });
    page.on('pageerror', (error) => { PAGE_ERRORS.push(error && error.message ? error.message : String(error)); });
    page.on('download', (download) => { DOWNLOADS.push({ suggestedFilename: download.suggestedFilename() }); });
    await page.goto(WORKBENCH_URL, { waitUntil: 'load' });
    await page.waitForFunction(() => document.documentElement.dataset.appReady === 'true');

    await check('W07 入口与首屏：清楚可发现、覆盖/缺口占位不误报全绿、不混入默认样例、离线零存储', async () => {
      assert.equal(await page.locator('#w07Entry').isVisible(), true);
      assert.equal(await page.locator('#w07OpenTopBtn').isVisible(), true);
      assert.equal(await page.locator('#w06Entry').isVisible(), true);
      assert.equal(await page.locator('#compareBanner').isVisible(), true);
      const order = await page.evaluate(() => {
        const y = (selector) => document.querySelector(selector).getBoundingClientRect().top + window.scrollY;
        return { compare: y('#compareBanner'), w07: y('#w07Entry'), w06: y('#w06Entry'), w05: y('#w05Entry') };
      });
      assert.equal(order.compare < order.w07 && order.w07 < order.w06 && order.w06 < order.w05, true);
      assert.match(await textOf('#w07EntrySummary'), /尚未导入实测回执/);
      // 页头按钮保持深色页头原样；浅色 W07 入口按钮与 --ink-muted 文本可读性。
      const topBtnStyle = await readButtonComputedStyle('#w07OpenTopBtn');
      assert.equal(topBtnStyle.color, 'rgb(245, 239, 225)');
      assert.equal(topBtnStyle.backgroundColor, 'rgba(0, 0, 0, 0)');
      assert.match(topBtnStyle.borderColor, /^rgba\(245, 239, 225, 0\.45\)$/);
      const entryButton = await assertLightButtonStates('#w07OpenBtn');
      assert.equal(entryButton.normal.inkMuted !== '', true, '#w07Entry 必须定义 --ink-muted');
      const entryNoteColor = await page.evaluate(() => getComputedStyle(document.querySelector('#w07EntrySummary')).color);
      assert.equal(entryNoteColor, 'rgb(77, 90, 84)');
      assertContrastAtLeast(entryNoteColor, await readOpaqueBackdrop('#w07EntrySummary'), 4.5, '#w07Entry 的 --ink-muted 文本');
      await page.locator('#w07OpenTopBtn').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      assert.equal(await page.locator('#workbenchMain').isHidden(), true);
      assert.equal(await page.locator('#w07Entry').isHidden(), true);
      assert.equal(await page.locator('#compareBanner').isHidden(), true);
      assert.equal(await page.locator('#w07CoverageGrid .w07-line-card').count(), 8);
      assert.equal(await page.locator('#w07CoverageGrid .w07-line-card[data-status="not-run"]').count(), 8);
      const panelText = await innerTextOf('#w07Panel');
      assert.match(panelText, /V \/ T \/ D 无实际生产者接入/);
      assert.match(panelText, /W 为 W 侧适配器与观测层自身/);
      assert.match(panelText, /主覆盖内置通过 ?0 \/ 4/);
      assert.equal(panelText.includes('内置合成样例'), false);
      assert.equal(panelText.includes('A-E-01'), false);
      assert.equal(await page.locator('#w07OpenWorkbenchBtn').isDisabled(), true);
      assert.equal(await page.locator('#w07OpenW02Btn').isDisabled(), true);
      assert.equal(await page.locator('#w07OpenW03Btn').isDisabled(), true);
      assert.equal(await page.locator('#w07OpenW06Btn').isDisabled(), true);
      const panelNoteColor = await page.evaluate(() => getComputedStyle(document.querySelector('#w07Panel .w07-toolbar-note')).color);
      assert.equal(panelNoteColor, 'rgb(77, 90, 84)');
      assertContrastAtLeast(panelNoteColor, await readOpaqueBackdrop('#w07Panel .w07-toolbar-note'), 4.5, '#w07Panel 的 --ink-muted 文本');
      for (const selector of ['#w07OpenWorkbenchBtn', '#w07OpenW02Btn', '#w07OpenW03Btn', '#w07OpenW06Btn', '#w07DownloadJsonBtn']) {
        const disabledStyle = await readButtonComputedStyle(selector);
        assert.equal(disabledStyle.disabled, true, selector + ' 初始应为禁用');
        assert.equal(parseFloat(disabledStyle.opacity) < 0.7, true, selector + ' 禁用状态应降低不透明度以区分');
        assert.equal(disabledStyle.cursor, 'not-allowed', selector + ' 禁用状态应显示 not-allowed');
        assert.equal(disabledStyle.inkMuted !== '', true, selector + ' 所在 W07 容器必须定义 --ink-muted');
      }
      await backFromW07();
      const storage = await browserStorageState();
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
      assert.deepEqual(PAGE_ERRORS, []);
      assert.deepEqual(NETWORK_ATTEMPTS, []);
    });

    await check('W07 合成协议示例：V/T/D 显式非实测、八线合成标记、筛选到任务/日志、W01 不混入默认样例', async () => {
      await openW07();
      await page.locator('#w07SampleBtn').click();
      await waitFor(async () => (await textOf('#w07CoverageChip')).includes('合成协议示例'));
      assert.equal(await page.locator('#w07CoverageGrid .w07-line-card[data-synthetic="true"]').count(), 8);
      assert.equal(await page.locator('#w07CoverageGrid .w07-line-card[data-attribution="built-in-adapter"]').count(), 0);
      const text = await innerTextOf('#w07Panel');
      assert.match(text, /V 线协议合成示例（非实测）/);
      assert.match(text, /T 线协议合成示例（非实测）/);
      assert.match(text, /D 线协议合成示例（非实测）/);
      assert.match(text, /不纳入真实结论/);
      assert.match(text, /主覆盖内置通过 ?0 \/ 4/);
      assert.equal(await page.locator('#w07OpenW03Btn').isDisabled(), true);
      await page.locator('#w07LineFilter').selectOption('V');
      await waitFor(async () => (await innerTextOf('#w07ObservationList')).includes('V-PROTOCOL-DEMO'));
      const obsText = await innerTextOf('#w07ObservationList');
      assert.match(obsText, /合成示例/);
      assert.match(obsText, /缺口：synthetic-protocol/);
      const taskText = await innerTextOf('#w07TaskLogList');
      assert.match(taskText, /V-PROTO-01/);
      assert.match(taskText, /W07-LV-00/);
      await page.locator('#w07OpenWorkbenchBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      const mainText = await innerTextOf('#main');
      assert.match(mainText, /V-PROTOCOL-DEMO/);
      assert.equal(mainText.includes('A-E-01'), false);
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'synthetic');
      await page.locator('#w07OpenTopBtn').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      await page.locator('#w07ClearBtn').click();
      await waitFor(async () => (await page.locator('#w07RunSelect option').count()) === 0);
      assert.equal(await page.locator('#w07CoverageGrid .w07-line-card').count(), 8);
      assert.equal(await page.locator('#w07OpenWorkbenchBtn').isDisabled(), true);
    });

    await check('W07 两轮真实回执导入：内置/缺口清楚、W01/W06 仅已观测且来源保留、W02 联动与筛选不误判', async () => {
      await page.locator('#w07FileInput').setInputFiles([
        { name: 'SENTINEL_ROUND_A.json', mimeType: 'application/json', buffer: round1Buffer },
        { name: 'SENTINEL_ROUND_B.json', mimeType: 'application/json', buffer: round2Buffer }
      ]);
      await waitForArchiveCount(2);
      await waitFor(async () => (await textOf('#w07CoverageChip')).includes('内置主覆盖完整'));
      const panelText = await innerTextOf('#w07Panel');
      assert.match(panelText, /内置目标检查（本地脱敏）/);
      assert.equal(panelText.includes('SENTINEL_ROUND'), false);
      assert.equal(panelText.includes('SENTINEL_TITLE'), false);
      for (const line of ['A', 'R', 'H', 'iOS']) {
        const card = page.locator(`#w07CoverageGrid .w07-line-card[data-line="${line}"]`);
        assert.equal(await card.getAttribute('data-status'), 'passed');
        assert.equal(await card.getAttribute('data-attribution'), 'built-in-adapter');
        const cardText = await card.innerText();
        assert.match(cardText, /内置适配器/);
        assert.match(cardText, /目标进程树 rusage 摘要/);
        assert.match(cardText, /CPU 均值/);
      }
      for (const line of ['V', 'T', 'D', 'W']) {
        const card = page.locator(`#w07CoverageGrid .w07-line-card[data-line="${line}"]`);
        assert.equal(await card.getAttribute('data-status'), 'not-run');
        const cardText = await card.innerText();
        assert.match(cardText, /未运行/);
        assert.equal(/0 ms/.test(cardText), false);
        assert.match(cardText, /无实际生产者接入|观测层自身/);
      }
      assert.match(await innerTextOf('#w07SummaryGrid'), /4 \/ 4/);
      assert.match(await innerTextOf('#w07SummaryGrid'), /内置 4 · 外部协议 0 · 合成 0/);
      const anomalyText = await innerTextOf('#w07AnomalyList');
      assert.match(anomalyText, /V 线未运行：无实际生产者接入/);
      assert.match(anomalyText, /T 线未运行：无实际生产者接入/);
      assert.match(anomalyText, /D 线未运行：无实际生产者接入/);
      assert.match(anomalyText, /W 线未运行/);
      // 筛选 not-run 缺口：没有已观测任务，不误报为失败，也不允许进入 W01/W02/W06。
      await page.locator('#w07LineFilter').selectOption('all');
      await page.locator('#w07StatusFilter').selectOption('not-run');
      await waitFor(async () => (await innerTextOf('#w07ObservationList')).includes('V-NO-PRODUCER'));
      assert.equal(await page.locator('#w07OpenWorkbenchBtn').isDisabled(), true);
      assert.equal(await page.locator('#w07OpenW02Btn').isDisabled(), true);
      assert.equal(await page.locator('#w07OpenW06Btn').isDisabled(), true);
      const gapTaskText = await innerTextOf('#w07TaskLogList');
      assert.match(gapTaskText, /V-NO-PRODUCER/);
      assert.match(gapTaskText, /未运行缺口，不作为真实失败/);
      await page.locator('#w07ResetFilters').click();
      await waitFor(async () => await page.locator('#w07FilterEmpty').isHidden());
      // 已观测视图：W01 仅 4 个已观测任务，不把 V/T/D/W 缺口计入失败/阻塞，也不混默认样例。
      await page.locator('#w07OpenWorkbenchBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      const observedMain = await innerTextOf('#main');
      assert.match(observedMain, /A-REFERENCE-CORE/);
      assert.equal(observedMain.includes('V-NO-PRODUCER'), false);
      assert.equal(observedMain.includes('T-NO-PRODUCER'), false);
      assert.equal(observedMain.includes('W-WORKBENCH-OBS'), false);
      assert.equal(await page.locator('#taskList .task-item').count(), 4);
      assert.match(await textOf('#kpiFail'), /^0 \/ 0$/);
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'redacted-local');
      assert.match(await textOf('#datasetNote'), /W07 已观测目标视图/);
      assert.equal(observedMain.includes('A-E-01'), false);
      await page.locator('#w07OpenTopBtn').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      await waitFor(async () => (await page.locator('#w07RunSelect option').count()) === 2);
      await page.locator('#w07LineFilter').selectOption('A');
      await waitFor(async () => (await innerTextOf('#w07ObservationList')).includes('A-REFERENCE-CORE'));
      assert.match(await innerTextOf('#w07ObservationList'), /共 11（11 通过 \/ 0 失败 \/ 0 跳过）/);
      const taskText = await innerTextOf('#w07TaskLogList');
      assert.match(taskText, /A-REF-01/);
      assert.match(taskText, /W07-LA-00/);
      await page.locator('#w07OpenW02Btn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      const diagText = await innerTextOf('#diagnosisPanel');
      assert.match(diagText, /A-REFERENCE-CORE/);
      assert.match(diagText, /W07-LA-00/);
      assert.equal(diagText.includes('A-E-01'), false);
      await page.locator('#w07OpenTopBtn').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      await waitFor(async () => (await innerTextOf('#w07ObservationList')).includes('A-REFERENCE-CORE'));
      await page.locator('#w07OpenW06Btn').click();
      await page.waitForSelector('#debugPanel:not([hidden])');
      assert.equal((await textOf('#debugScopeSummary')).includes('内置合成样例'), false);
      const debugPreview = await textOf('#debugReportPreview');
      assert.equal(debugPreview.includes('A-E-01'), false);
      assert.equal(debugPreview.includes('任务阻塞'), false);
      assert.match(debugPreview, /W07 统一可观测性数据/);
      assert.match(debugPreview, /V、T、D 未接入实际生产者与 W 观测层缺口不是真实失败/);
      assert.equal(await page.locator('#debugDownloadMdBtn').isEnabled(), true);
      await page.locator('#debugBackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
    });

    await check('W07 跨次运行档案与趋势：版本/耗时/测试对齐、缺口明确、W03 仅含 W07 轮次、脱敏对比报告下载', async () => {
      await openW07();
      await waitFor(async () => await page.locator('#w07CompareChip').isVisible());
      if ((await page.locator('#w07LineFilter').inputValue()) !== 'all') await page.locator('#w07LineFilter').selectOption('all');
      if ((await page.locator('#w07StatusFilter').inputValue()) !== 'all') await page.locator('#w07StatusFilter').selectOption('all');
      await waitFor(async () => (await page.locator('#w07OpenW02Btn').isEnabled()) &&
        (await page.locator('#w07OpenW03Btn').isEnabled()) &&
        (await page.locator('#w07OpenW06Btn').isEnabled()) &&
        (await page.locator('#w07DownloadJsonBtn').isEnabled()));
      assert.equal(await page.locator('#w07CompareChip').textContent(), '主覆盖条件可比（A/R/H/iOS）');
      assert.equal(await page.locator('#w07LineTrends .w07-trend-item').count(), 8);
      const aTrend = page.locator('#w07LineTrends .w07-trend-item[data-line="A"]');
      assert.equal(await aTrend.getAttribute('data-comparable'), 'true');
      assert.match(await aTrend.innerText(), /目标别名：目标-01-基/);
      assert.match(await aTrend.innerText(), /测试：/);
      assert.match(await aTrend.innerText(), /目标资源（单次摘要仅展示）/);
      const vTrend = page.locator('#w07LineTrends .w07-trend-item[data-line="V"]');
      assert.equal(await vTrend.getAttribute('data-comparable'), 'false');
      const vText = await vTrend.innerText();
      assert.match(vText, /不可比/);
      assert.match(vText, /耗时：未运行 → 未运行/);
      assert.equal(/耗时：0 ms/.test(vText), false);
      assert.match(vText, /无实际生产者接入/);
      assert.equal(await page.locator('#w07TestTrendTable tbody tr').count(), 35);
      const conclusions = await innerTextOf('#w07Conclusions');
      assert.match(conclusions, /A\/R\/H\/iOS 内置主覆盖目标检查通过/);
      assert.match(conclusions, /V\/T\/D 未接入实际生产者/);
      assert.match(conclusions, /仅代表各自目标小套件/);
      assert.equal(conclusions.includes('全部通过'), false);
      // 五个 W07 浅色按钮：启用时正常/hover/Tab 焦点文字对比 ≥4.5:1，边框与焦点清晰。
      for (const selector of ['#w07SampleBtn', '#w07OpenW02Btn', '#w07OpenW03Btn', '#w07OpenW06Btn', '#w07DownloadJsonBtn']) {
        assert.equal(await page.locator(selector).isEnabled(), true, selector + ' 应处于启用状态');
        const styles = await assertLightButtonStates(selector);
        assert.equal(styles.normal.inkMuted !== '', true, selector + ' 所在 W07 容器必须定义 --ink-muted');
      }
      const md = await downloadContent('#w07DownloadMdBtn', 'w07-comparison-report.md');
      const json = await downloadContent('#w07DownloadJsonBtn', 'w07-comparison-report.json');
      assert.equal(md.suggestedFilename, 'w07-comparison.redacted.md');
      assert.equal(json.suggestedFilename, 'w07-comparison.redacted.json');
      const parsed = JSON.parse(json.content);
      assert.equal(parsed.reportType, 'u-aetheria-w07-observability-comparison');
      assert.equal(parsed.formatVersion, '1.0');
      assert.equal(parsed.deterministic, true);
      assert.equal(parsed.compatibility.primaryComparable, true);
      assert.equal(parsed.lineTrends.length, 8);
      assert.equal(parsed.testAlignment.rows.length, 35);
      assert.equal(parsed.testAlignment.counts.regressions, 0);
      assert.equal(parsed.testAlignment.rows.every((row) => row.taskId === undefined && row.testId === undefined), true);
      assert.equal(parsed.gaps.some((gap) => gap.line === 'V' && gap.code === 'not-integrated'), true);
      assert.equal(parsed.gaps.some((gap) => gap.line === 'W' && gap.code === 'w-self'), true);
      assert.match(md.content, /## 覆盖与条件可比性/);
      assert.match(md.content, /## 测试对齐与趋势（复用 W03）/);
      assert.match(md.content, /## 诊断结论/);
      assert.match(md.content, /V\/T\/D 未接入实际生产者/);
      assert.match(md.content, /\| V \|.*未运行 \/ 未运行/);
      for (const text of [md.content, json.content]) {
        assert.equal(text.includes('W07 跨工程统一可观测性 · 真实采集轮次'), false);
        assert.equal(text.includes(REPO_ROOT), false);
        assert.equal(text.includes('/Volumes/SSD1'), false);
        assert.equal(text.includes('python3'), false);
        assert.equal(text.includes('--test'), false);
        assert.equal(text.includes('SENTINEL'), false);
        assert.equal(text.includes('A-REFERENCE-CORE'), false);
        assert.equal(text.includes('R-ART-PREVIEW-CORE'), false);
      }
      const jsonAgain = await downloadContent('#w07DownloadJsonBtn', null);
      assert.equal(jsonAgain.content, json.content);
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      await screenshot('desktop-w07-overview.png');
      await page.locator('#w07OpenW03Btn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      const compareText = await innerTextOf('#comparePanel');
      assert.equal(compareText.includes('内置合成样例'), false);
      assert.match(await textOf('#compareViewerContext'), /W07 统一可观测性/);
      assert.equal(await page.locator('#compareRunList .compare-run-item').count(), 2);
      assert.match(await innerTextOf('#compareRunList'), /W07 轮次-01/);
      assert.match(await innerTextOf('#compareRunList'), /W07 轮次-02/);
      assert.equal(await page.locator('#compareResultList .compare-result-item').count(), 35);
      assert.equal(compareText.includes('V-NO-PRODUCER'), false);
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      await screenshot('desktop-w07-compare.png');
      await page.locator('#compareBackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      await openW07();
      await waitFor(async () => (await page.locator('#w07RunSelect option').count()) === 2);
    });

    await check('W07 混源/隐私哨兵/外部协议/无效回执/窄屏键盘与最终离线零泄漏', async () => {
      // 1) 混合实测与合成回执：整批拒绝且原档案保持不变。
      await page.locator('#w07FileInput').setInputFiles([
        { name: 'SENTINEL_MIXED_REAL.json', mimeType: 'application/json', buffer: round1Buffer },
        { name: 'SENTINEL_MIXED_SYNTH.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(tamperedSynthetic), 'utf8') }
      ]);
      await waitFor(async () => await page.locator('#w07Alert').isVisible());
      const mixedAlert = await innerTextOf('#w07Alert');
      assert.match(mixedAlert, /合成协议示例不能与实测回执混入同一档案/);
      assert.equal(mixedAlert.includes('SENTINEL'), false);
      assert.equal(await page.locator('#w07RunSelect option').count(), 2);
      await page.locator('#w07AlertDismiss').click();

      // 2) 两份合成哨兵回执（同源 synthetic）：互比仍标非实测/不可比，下载报告不含任意哨兵字段。
      const syntheticLine = (suffix, startIso, endIso) => ({
        line: 'A', sourceType: 'synthetic', targetId: 'A-SENTINEL-' + suffix,
        targetLabel: 'SENTINEL_LABEL_' + suffix, targetKind: 'protocol-synthetic',
        status: 'passed', cause: 'none', profile: null,
        startedAt: startIso, endedAt: endIso, durationMs: 0.354, exitCode: 0,
        version: { adapterVersion: 'sentinel-ver-' + suffix, targetVersion: 'synthetic-v1', targetHash: null },
        testRecords: [{ id: 'SENTINEL-TEST-' + suffix, status: 'passed', durationMs: 0.354 }],
        resource: {
          available: true, scope: 'synthetic', method: 'synthetic', rssUnit: 'MB',
          cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
          summary: { cpuAvgPct: 1, memoryPeakMB: 1, cpuTimeMs: 1 },
          samples: [{ at: endIso, cpuPct: 1, memoryMB: 1 }], reason: null
        },
        gaps: [
          { code: 'sentinel-gap-' + suffix.toLowerCase(), text: 'SENTINEL_GAP_' + suffix },
          { code: 'synthetic-protocol', text: '合成协议示例，非真实测试结果' }
        ]
      });
      function sentinelSynthetic(roundId, suffix, generatedAt) {
        const built = core.w07BuildReceipt({
          kind: 'synthetic-protocol', roundId, title: 'SENTINEL_TITLE_' + suffix, generatedAt,
          lines: [syntheticLine(suffix, '2026-12-16T00:00:00.000Z', '2026-12-16T00:00:01.000Z')]
        });
        assert.equal(built.ok, true, JSON.stringify(built.errors || []));
        return built.receipt;
      }
      const sentinelA = sentinelSynthetic('w07-sentinel-round-a', 'A9', '2026-12-16T00:00:02.000Z');
      const sentinelB = sentinelSynthetic('w07-sentinel-round-b', 'B9', '2026-12-16T00:01:02.000Z');
      await page.locator('#w07FileInput').setInputFiles([
        { name: 'synthetic-a.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(sentinelA), 'utf8') },
        { name: 'synthetic-b.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(sentinelB), 'utf8') }
      ]);
      await waitForArchiveCount(2);
      await waitFor(async () => (await textOf('#w07CompareChip')).includes('含合成协议示例'));
      assert.match(await innerTextOf('#w07CompareCompatibility'), /不可比/);
      assert.equal(await page.locator('#w07OpenW03Btn').isDisabled(), true);
      const synMd = await downloadContent('#w07DownloadMdBtn', null);
      const synJson = await downloadContent('#w07DownloadJsonBtn', null);
      const synReport = JSON.parse(synJson.content);
      assert.equal(synReport.compatibility.primaryComparable, false);
      assert.equal(synReport.compatibility.w03Safe, false);
      assert.equal(synReport.testAlignment.counts.regressions, 0);
      assert.equal(synReport.testAlignment.counts.new_failed, 0);
      assert.equal(synReport.testAlignment.counts.slower, 0);
      assert.ok(synReport.conclusions.some((item) => item.title.includes('合成协议示例')));
      for (const text of [synMd.content, synJson.content]) {
        assert.equal(text.includes('SENTINEL'), false);
        assert.equal(text.includes('sentinel-ver'), false);
      }
      assert.equal(await page.locator('#w07Panel img').count(), 0);

      // 3) 无效注入回执：整批拒绝、错误脱敏、不改档案。
      const beforeOptions = await page.locator('#w07RunSelect option').count();
      await page.locator('#w07FileInput').setInputFiles([
        { name: 'SENTINEL_FILENAME_DO_NOT_LEAK.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(badReceipt), 'utf8') }
      ]);
      await waitFor(async () => await page.locator('#w07Alert').isVisible());
      const alertText = await innerTextOf('#w07Alert');
      assert.match(alertText, /脱敏错误/);
      assert.equal(alertText.includes('SENTINEL'), false);
      assert.equal(alertText.includes('<img'), false);
      assert.equal(await page.locator('#w07RunSelect option').count(), beforeOptions);
      await page.locator('#w07AlertDismiss').click();

      // 4) 清空并重新导入两轮真实回执，验证外部脱敏协议归属与窄屏键盘。
      await page.locator('#w07ClearBtn').click();
      await waitFor(async () => (await page.locator('#w07RunSelect option').count()) === 0);
      const externalV = core.w07BuildReceipt({
        kind: 'unified-real', roundId: 'w07-external-v-ui', title: 'W07 外部协议归属演示',
        generatedAt: '2026-12-16T02:00:02.000Z',
        lines: [
          ...['A', 'R', 'H', 'iOS'].map((line) => {
            const spec = core.W07_BUILTIN_SPECS[line];
            return {
              line, sourceType: 'redacted-local', targetId: spec.targetId,
              targetLabel: line + ' 内置示例目标', targetKind: spec.targetKind, status: 'passed', cause: 'none',
              profile: spec.profile, startedAt: '2026-12-16T02:00:00.000Z', endedAt: '2026-12-16T02:00:00.100Z',
              durationMs: 10, exitCode: 0,
              version: { adapterVersion: '1.0', targetVersion: 'target-v1', targetHash: 'a'.repeat(64) },
              testRecords: [{ id: line + '-CASE-01', status: 'passed', durationMs: 1.5 }],
              resource: {
                available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
                rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
                summary: { cpuAvgPct: 5, memoryPeakMB: 60, cpuTimeMs: 10 },
                samples: [{ at: '2026-12-16T02:00:00.100Z', cpuPct: 5, memoryMB: 60 }], reason: null
              },
              gaps: [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
            };
          }),
          {
            line: 'V', sourceType: 'redacted-local', targetId: 'V-EXTERNAL-UI', targetLabel: 'V 外部脱敏协议演示',
            targetKind: 'existing-suite', status: 'passed', cause: 'none', profile: 'v-external',
            startedAt: '2026-12-16T02:00:00.000Z', endedAt: '2026-12-16T02:00:00.020Z', durationMs: 2, exitCode: 0,
            version: { adapterVersion: '1.0', targetVersion: 'v-proto-v1', targetHash: 'b'.repeat(64) },
            testRecords: [{ id: 'V-EXT-01', status: 'passed', durationMs: 1.2 }],
            resource: {
              available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
              rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
              summary: { cpuAvgPct: 2, memoryPeakMB: 40, cpuTimeMs: 4 },
              samples: [{ at: '2026-12-16T02:00:00.020Z', cpuPct: 2, memoryMB: 40 }], reason: null
            },
            gaps: [{ code: 'scope-limited', text: '仅代表目标套件，不代表全项目或整线验收' }]
          }
        ]
      });
      assert.equal(externalV.ok, true, JSON.stringify(externalV.errors || []));
      await page.locator('#w07FileInput').setInputFiles([
        { name: 'external-known.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(externalV.receipt), 'utf8') }
      ]);
      await waitForArchiveCount(1);
      const vCard = page.locator('#w07CoverageGrid .w07-line-card[data-line="V"]');
      assert.equal(await vCard.getAttribute('data-attribution'), 'external-protocol');
      assert.match(await vCard.innerText(), /外部协议/);
      assert.match(await innerTextOf('#w07SummaryGrid'), /内置 4 · 外部协议 1 · 合成 0/);
      assert.match(await textOf('#w07EntrySummary'), /主覆盖内置通过 4\/4/);
      await page.locator('#w07ClearBtn').click();
      await waitFor(async () => (await page.locator('#w07RunSelect option').count()) === 0);
      // 普通 W01 导入路径：W07 回执也仅展示已观测目标（保留真实来源、排除未接入缺口、不回显文件名）。
      await page.locator('#w07BackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      await page.locator('#fileInput').setInputFiles([
        { name: 'SENTINEL_W07_DIRECT.json', mimeType: 'application/json', buffer: round1Buffer }
      ]);
      await waitFor(async () => (await textOf('#datasetNote')).includes('W07 已观测目标视图') &&
        (await page.locator('#taskList .task-item').count()) === 4);
      assert.equal(await page.locator('#alertBanner').isVisible(), false);
      assert.equal(await page.locator('#taskList .task-item').count(), 4);
      assert.match(await textOf('#kpiFail'), /^0 \/ 0$/);
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'redacted-local');
      const directMain = await innerTextOf('#main');
      assert.equal(directMain.includes('V-NO-PRODUCER'), false);
      assert.equal(directMain.includes('A-E-01'), false);
      assert.equal(directMain.includes('SENTINEL_W07_DIRECT'), false);
      await page.locator('#w07OpenTopBtn').click();
      await page.waitForSelector('#w07Panel:not([hidden])');
      await page.locator('#w07FileInput').setInputFiles([
        { name: 'round-1.json', mimeType: 'application/json', buffer: round1Buffer },
        { name: 'round-2.json', mimeType: 'application/json', buffer: round2Buffer }
      ]);
      await waitForArchiveCount(2);
      await waitFor(async () => (await textOf('#w07CoverageChip')).includes('内置主覆盖完整'));
      await page.setViewportSize({ width: 390, height: 844 });
      await page.evaluate(() => window.scrollTo(0, 0));
      await openW07();
      await waitFor(async () => await page.locator('#w07CompareChip').isVisible());
      const overflow = await page.evaluate(() => {
        const root = document.documentElement;
        return { scrollWidth: root.scrollWidth, clientWidth: root.clientWidth, bodyScroll: document.body.scrollWidth };
      });
      assert.equal(overflow.scrollWidth <= overflow.clientWidth + 1, true, JSON.stringify(overflow));
      await waitFor(async () => (await page.locator('#toastRegion .toast').count()) === 0, 8000);
      await screenshot('narrow-w07-overview.png');
      await page.locator('#w07LineFilter').focus();
      await page.locator('#w07LineFilter').selectOption('A');
      await waitFor(async () => (await innerTextOf('#w07ObservationList')).includes('A-REFERENCE-CORE'));
      await page.locator('#w07ResetFilters').focus();
      await page.keyboard.press('Space');
      await waitFor(async () => (await page.locator('#w07LineFilter').inputValue()) === 'all');
      await page.locator('#w07ImportBtn').focus();
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'w07ImportBtn');
      await page.keyboard.press('Tab');
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'w07SampleBtn');
      assert.deepEqual(PAGE_ERRORS, []);
      assert.deepEqual(NETWORK_ATTEMPTS, []);
      assert.deepEqual(FAILED_FILE_REQUESTS, []);
      const errorConsole = CONSOLE_MESSAGES.filter((item) => item.type === 'error');
      assert.deepEqual(errorConsole, []);
      assert.equal(await cspViolationCount(), 0);
      const storage = await browserStorageState();
      finalCspViolations = await cspViolationCount();
      finalStorage = storage;
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
      const uniqueFileRequests = Array.from(new Set(REQUESTS.map(normalizeUrl)));
      for (const expected of [
        'file://<workbench>/index.html',
        'file://<workbench>/assets/styles.css',
        'file://<workbench>/data/sample.js',
        'file://<workbench>/assets/workbench-core.js',
        'file://<workbench>/assets/w11-core.js',
        'file://<workbench>/data/compare-runs.js',
        'file://<workbench>/assets/app.js'
      ]) {
        assert.equal(uniqueFileRequests.includes(expected), true, '缺少本地请求 ' + expected);
      }
      assert.equal(uniqueFileRequests.every((url) => url.startsWith('file://') || url.startsWith('blob:')), true, uniqueFileRequests.join(' '));
      assert.equal(DOWNLOADS.every((item) => /^w07-comparison\.redacted\.(md|json)$/.test(item.suggestedFilename)), true);
      assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), [
        'desktop-w07-compare.png',
        'desktop-w07-overview.png',
        'narrow-w07-overview.png'
      ]);
      const savedReport = JSON.parse(fs.readFileSync(path.join(EVIDENCE_DIR, 'w07-comparison-report.json'), 'utf8'));
      assert.equal(savedReport.reportType, 'u-aetheria-w07-observability-comparison');
      assert.equal(savedReport.compatibility.primaryComparable, true);
      assert.equal(savedReport.testAlignment.rows.length, 35);
    });
  } finally {
    if (browser) await browser.close();
  }
}

main().catch((error) => {
  fatalError = error && error.stack ? error.stack : String(error);
  console.error('W07 浏览器验收失败：' + fatalError);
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
  const reportPath = path.join(EVIDENCE_DIR, 'w07-browser-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log('\n证据目录：' + path.relative(process.cwd(), EVIDENCE_DIR));
  console.log('W07 浏览器报告：' + path.relative(process.cwd(), reportPath));
  console.log('W07 通过检查：' + CHECKS.filter((item) => item.ok).length + ' / ' + CHECKS.length + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
});
