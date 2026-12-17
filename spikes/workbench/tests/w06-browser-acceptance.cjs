#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

let chromium;
try {
  ({ chromium } = require('playwright'));
} catch (error) {
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w06-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE_DIR = path.resolve(process.env.W06_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const W05_SNAPSHOT_A = path.join(EVIDENCE_DIR, 'w05-run-a', 'snapshot.json');
const W05_SNAPSHOT_B = path.join(EVIDENCE_DIR, 'w05-run-b', 'snapshot.json');
const W04_SNAPSHOT = path.join(EVIDENCE_DIR, 'w04-real-run-1.json');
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

async function waitFor(predicate, timeoutMs = 6000, intervalMs = 40) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const value = await predicate();
    if (value) return value;
    await delay(intervalMs);
  }
  throw new Error('等待条件超时');
}

function normalizeUrl(url) {
  if (url.startsWith('file://' + ROOT)) {
    return 'file://<workbench>' + url.slice(('file://' + ROOT).length);
  }
  return url;
}

function readJson(filePath) {
  return JSON.parse(fs.readFileSync(filePath, 'utf8'));
}

async function textOf(targetPage, selector) {
  const text = await targetPage.locator(selector).first().textContent();
  return text ? text.trim() : '';
}

async function innerTextOf(targetPage, selector) {
  const text = await targetPage.locator(selector).first().innerText();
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

async function readButtonComputedStyle(targetPage, selector) {
  return targetPage.evaluate((sel) => {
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
      focusVisible: el.matches(':focus-visible'),
      disabled: el.disabled === true,
      panelBackground: panelBg
    };
  }, selector);
}

async function focusViaKeyboardTab(targetPage, selector) {
  await targetPage.evaluate(() => {
    if (document.activeElement && document.activeElement.blur) document.activeElement.blur();
    document.body.setAttribute('tabindex', '-1');
    document.body.focus();
  });
  let reached = false;
  try {
    for (let i = 0; i < 300; i += 1) {
      await targetPage.keyboard.press('Tab');
      reached = await targetPage.evaluate((sel) => {
        const el = document.querySelector(sel);
        return document.activeElement === el && el.matches(':focus-visible');
      }, selector);
      if (reached) break;
    }
  } finally {
    await targetPage.evaluate(() => { document.body.removeAttribute('tabindex'); });
  }
  assert.equal(reached, true, selector + ' 未能通过真实键盘 Tab 获得 :focus-visible');
}

async function assertLightButtonStates(targetPage, selector) {
  await targetPage.mouse.move(4, 4);
  await delay(60);
  const normal = await readButtonComputedStyle(targetPage, selector);
  assert.equal(normal.disabled, false, selector + ' 应处于可用状态');
  assert.equal(normal.borderStyle, 'solid', selector + ' 正常态边框必须可见');
  assert.equal(parseFloat(normal.borderWidth) >= 1, true, selector + ' 正常态边框宽度不足');
  assertContrastAtLeast(normal.color, normal.backgroundColor, 4.5, selector + ' 正常态文字');
  assertContrastAtLeast(normal.borderColor, normal.panelBackground, 3.0, selector + ' 正常态边界');

  await targetPage.locator(selector).hover();
  await delay(220);
  const hover = await readButtonComputedStyle(targetPage, selector);
  assert.equal(hover.borderStyle, 'solid', selector + ' hover 边框必须可见');
  assertContrastAtLeast(hover.color, hover.backgroundColor, 4.5, selector + ' hover 文字');
  assertContrastAtLeast(hover.borderColor, hover.panelBackground, 3.0, selector + ' hover 边界');
  assert.equal(hover.backgroundColor !== normal.backgroundColor || hover.borderColor !== normal.borderColor, true,
    selector + ' hover 必须与正常态清楚区分');

  await targetPage.mouse.move(4, 4);
  await delay(60);
  await focusViaKeyboardTab(targetPage, selector);
  await delay(80);
  const focus = await readButtonComputedStyle(targetPage, selector);
  assert.equal(focus.focusVisible, true, selector + ' 键盘焦点应匹配 :focus-visible');
  assert.equal(focus.outlineStyle, 'solid', selector + ' 键盘焦点轮廓必须可见');
  assert.equal(parseFloat(focus.outlineWidth) >= 2, true, selector + ' 键盘焦点轮廓宽度不足');
  assert.equal(parseFloat(focus.outlineOffset) >= 2, true, selector + ' 键盘焦点轮廓偏移不足');
  assertContrastAtLeast(focus.color, focus.backgroundColor, 4.5, selector + ' 焦点态文字');
  assertContrastAtLeast(focus.outlineColor, focus.panelBackground, 3.0, selector + ' 焦点轮廓');
  await targetPage.evaluate((sel) => { document.querySelector(sel).blur(); }, selector);
  return { normal, hover, focus };
}

async function waitReady(targetPage, flag) {
  await targetPage.waitForFunction((name) => document.documentElement.dataset[name] === 'true', flag, { timeout: 10000 });
}

async function cspViolationCount(targetPage) {
  return targetPage.evaluate(() => Array.isArray(window.__w06CspViolations) ? window.__w06CspViolations.length : 0);
}

async function browserStorageState(targetPage) {
  return targetPage.evaluate(() => {
    function lengthOf(name) {
      try { return window[name].length; } catch (error) { return 'blocked'; }
    }
    return { local: lengthOf('localStorage'), session: lengthOf('sessionStorage') };
  });
}

async function screenshot(targetPage, name) {
  const filePath = path.join(EVIDENCE_DIR, name);
  await targetPage.evaluate(() => {
    window.scrollTo(0, 0);
    return new Promise((resolve) => {
      requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 120)));
    });
  }).catch(() => {});
  await targetPage.screenshot({ path: filePath, fullPage: true });
  const stat = fs.statSync(filePath);
  SCREENSHOTS.push({ file: name, bytes: stat.size });
  return filePath;
}

function attachPageObservers(targetPage) {
  targetPage.on('request', (request) => { REQUESTS.push(request.url()); });
  targetPage.on('requestfailed', (request) => {
    const url = request.url();
    if (url.startsWith('file://')) {
      FAILED_FILE_REQUESTS.push({ url: normalizeUrl(url), error: request.failure() ? request.failure().errorText : 'unknown' });
    }
  });
  targetPage.on('console', (message) => {
    CONSOLE_MESSAGES.push({ type: message.type(), text: message.text() });
  });
  targetPage.on('pageerror', (error) => {
    PAGE_ERRORS.push(error && error.message ? error.message : String(error));
  });
  targetPage.on('download', (download) => {
    DOWNLOADS.push({ suggestedFilename: download.suggestedFilename() });
  });
}

async function reloadWorkbench() {
  await page.goto(WORKBENCH_URL, { waitUntil: 'load' });
  await waitReady(page, 'appReady');
}

async function openDebug() {
  await page.locator('#debugOpenTopBtn').click();
  await page.waitForSelector('#debugPanel:not([hidden])');
}

async function importWorkbenchSnapshot(name, buffer) {
  await page.locator('#fileInput').setInputFiles([{ name, mimeType: 'application/json', buffer }]);
  await waitFor(async () => {
    const alert = await page.locator('#alertBanner').isVisible();
    if (alert) return true;
    return page.evaluate(() => document.querySelector('#debugPanel').hidden === true);
  });
}

async function importWorkbenchValid(name, buffer, expectedMetaPart) {
  await page.locator('#fileInput').setInputFiles([{ name, mimeType: 'application/json', buffer }]);
  await waitFor(async () => {
    const alertVisible = await page.locator('#alertBanner').isVisible();
    if (alertVisible) return true;
    const note = await textOf(page, '#datasetNote');
    return note.includes(expectedMetaPart);
  });
  assert.equal(await page.locator('#alertBanner').isVisible(), false, await innerTextOf(page, '#alertBanner').catch(() => 'alert'));
}

async function downloadReport(kind, saveAsName) {
  const before = DOWNLOADS.length;
  const selector = kind === 'json' ? '#debugDownloadJsonBtn' : '#debugDownloadMdBtn';
  const wait = page.waitForEvent('download');
  await page.locator(selector).click();
  const download = await wait;
  const suggested = download.suggestedFilename();
  const tempPath = await download.path();
  const content = fs.readFileSync(tempPath, 'utf8');
  if (saveAsName) await download.saveAs(path.join(EVIDENCE_DIR, saveAsName));
  assert.equal(DOWNLOADS.length, before + 1);
  assert.match(suggested, /^w06-(single|comparison)-diagnosis\.redacted\.(md|json)$/);
  return { suggestedFilename: suggested, content };
}

function buildSentinelFixture() {
  const sentinel = 'SENTINEL_W06_SECRET_8421';
  const rawHtml = '<img src=x onerror=alert(1)>';
  const rawLink = '[click](https://evil.example/leak)';
  return {
    sentinel,
    rawHtml,
    rawLink,
    filename: 'SENTINEL_FILENAME_DO_NOT_LEAK_993.json',
    payload: {
      schemaVersion: '1.0',
      meta: {
        title: 'W06 跨时区样例 W06-CROSS-TZ-SENTINEL ' + rawHtml,
        source: 'synthetic',
        generatedAt: '2026-12-16T00:10:00Z',
        timezone: 'Asia/Shanghai',
        note: sentinel + ' 说明 ' + rawLink
      },
      tasks: [
        {
          id: 'SENTINEL_TASK_01', line: 'E', title: sentinel + ' 任务标题 ' + rawHtml, status: 'failed',
          updatedAt: '2026-12-16T08:05:00+08:00', summary: sentinel + ' 任务摘要 ' + rawLink, tags: ['SENTINEL_TAG'],
          tests: [
            { id: 'SENTINEL_TEST_01', name: sentinel + ' 测试名 ' + rawHtml, status: 'failed', durationMs: 200, summary: sentinel + ' 测试摘要 ' + rawLink }
          ],
          failures: [
            {
              id: 'SENTINEL_FAIL_01', testId: 'SENTINEL_TEST_01', logId: 'SENTINEL_LOG_02',
              location: 'SENTINEL/location/' + rawHtml, reason: sentinel + ' 失败原因 ' + rawLink
            }
          ]
        }
      ],
      logs: [
        { id: 'SENTINEL_LOG_01', taskId: 'SENTINEL_TASK_01', testId: null, at: '2026-12-16T00:00:30Z', level: 'info', message: sentinel + ' 前序信息 ' + rawHtml, location: null },
        { id: 'SENTINEL_LOG_02', taskId: 'SENTINEL_TASK_01', testId: 'SENTINEL_TEST_01', at: '2026-12-16T08:01:00+08:00', level: 'error', message: sentinel + ' 错误日志 ' + rawLink, location: 'SENTINEL/location/' + rawHtml },
        { id: 'SENTINEL_LOG_03', taskId: 'SENTINEL_TASK_01', testId: null, at: '2026-12-16T00:01:00Z', level: 'warn', message: sentinel + ' 警告日志 ' + rawHtml, location: 'SENTINEL/location/warn' },
        { id: 'SENTINEL_LOG_04', taskId: 'SENTINEL_TASK_01', testId: null, at: '2026-12-16T00:04:00Z', level: 'info', message: sentinel + ' 后继信息', location: null }
      ],
      resources: {
        samples: [
          { at: '2026-12-16T00:00:00Z', cpuPct: 10, memoryMB: 100 },
          { at: '2026-12-16T00:01:00Z', cpuPct: 50, memoryMB: 120 }
        ]
      }
    }
  };
}

function buildLogTruncationFixture() {
  const base = Date.parse('2026-12-16T12:00:00Z');
  const logs = [];
  for (let i = 0; i < 239; i += 1) {
    logs.push({
      id: 'L-TRUNC-' + i, taskId: 'T-TRUNC-01', testId: null,
      at: new Date(base + i * 1000).toISOString(), level: 'info', message: '合成信息日志 ' + i, location: null
    });
  }
  logs.push({
    id: 'L-TRUNC-ERR', taskId: 'T-TRUNC-01', testId: null,
    at: new Date(base + 239000).toISOString(), level: 'error', message: '合成末尾错误日志', location: null
  });
  return {
    schemaVersion: '1.0',
    meta: {
      title: 'W06 日志截断样例', source: 'synthetic', generatedAt: '2026-12-16T12:10:00Z',
      timezone: 'UTC', note: '用于验证 240 条日志上限与截断提示。'
    },
    tasks: [
      {
        id: 'T-TRUNC-01', line: 'A', title: '日志截断任务', status: 'passed',
        updatedAt: '2026-12-16T12:05:00Z', summary: '日志截断任务摘要', tags: [], tests: [], failures: []
      }
    ],
    logs: logs,
    resources: { samples: [] }
  };
}

async function main() {
  assert.equal(fs.existsSync(W05_SNAPSHOT_A), true, '缺少 W05 实采快照 A，请先运行 W05 CLI 验收');
  assert.equal(fs.existsSync(W05_SNAPSHOT_B), true, '缺少 W05 实采快照 B，请先运行 W05 CLI 验收');
  assert.equal(fs.existsSync(W04_SNAPSHOT), true, '缺少 W04 实采回执，请先运行 W04 CLI 验收');
  const w05A = readJson(W05_SNAPSHOT_A);
  const w04RawText = fs.readFileSync(W04_SNAPSHOT, 'utf8');
  const w04 = JSON.parse(w04RawText);
  const executablePath = fs.existsSync(CHROME_PATH) ? CHROME_PATH : undefined;
  const browser = await chromium.launch({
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
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
      deviceScaleFactor: 1,
      locale: 'zh-CN',
      timezoneId: 'UTC',
      acceptDownloads: true
    });
    await context.setOffline(true);
    await context.route(/^(https?|wss?):\/\//i, async (route) => {
      NETWORK_ATTEMPTS.push(route.request().url());
      await route.abort();
    });
    await context.addInitScript(() => {
      window.__w06CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => {
        window.__w06CspViolations.push({ directive: event.violatedDirective || 'unknown' });
      });
    });
    page = await context.newPage();
    attachPageObservers(page);
    await reloadWorkbench();

    await check('W06 入口与首屏：显著入口、保留 W01–W05 层次、打开调试视图、离线零下载零持久化', async () => {
      assert.equal(await page.locator('#w06Entry').isVisible(), true);
      assert.equal(await page.locator('#debugOpenTopBtn').isVisible(), true);
      assert.equal(await page.locator('#compareBanner').isVisible(), true);
      assert.equal(await page.locator('#w05Entry').isVisible(), true);
      const order = await page.evaluate(() => {
        const y = (selector) => document.querySelector(selector).getBoundingClientRect().top + window.scrollY;
        return {
          compare: y('#compareBanner'),
          entry: y('#w06Entry'),
          w05: y('#w05Entry'),
          kpi: y('#kpiTotal'),
          debugTop: y('#debugOpenTopBtn')
        };
      });
      assert.equal(order.compare < order.entry && order.entry < order.w05 && order.w05 < order.kpi, true, JSON.stringify(order));
      assert.equal(await page.locator('#debugPanel').isVisible(), false);
      const entryText = await innerTextOf(page, '#w06Entry');
      assert.match(entryText, /可视化调试/);
      assert.match(entryText, /脱敏/);
      assert.match(entryText, /普通峰值不等于异常/);
      assert.match(entryText, /时间邻近不等于因果/);
      // 深色页头保持原样；浅色入口按钮正常/hover/键盘焦点边界与文字对比度可读。
      const topbarOriginal = await readButtonComputedStyle(page, '#debugOpenTopBtn');
      assert.equal(topbarOriginal.color, 'rgb(245, 239, 225)');
      assert.equal(topbarOriginal.backgroundColor, 'rgba(0, 0, 0, 0)');
      assert.equal(topbarOriginal.borderStyle, 'solid');
      assert.match(topbarOriginal.borderColor, /^rgba\(245, 239, 225, 0\.45\)$/);
      await assertLightButtonStates(page, '#debugOpenBtn');
      assert.equal(DOWNLOADS.length, 0);
      await page.locator('#debugOpenBtn').click();
      await page.waitForSelector('#debugPanel:not([hidden])');
      assert.equal(await page.locator('#workbenchMain').isVisible(), false);
      assert.equal(await page.locator('#compareBanner').isVisible(), false);
      assert.equal(await page.locator('#w06Entry').isVisible(), false);
      assert.equal(await page.locator('#debugOpenTopBtn').getAttribute('aria-expanded'), 'true');
      assert.match(await textOf(page, '#debugScopeSummary'), /合成样例快照/);
      assert.match(await textOf(page, '#debugScopeSummary'), /不显示原始文件名/);
      assert.equal(await page.locator('#debugEventList .debug-event-btn').count() > 0, true);
      assert.match(await textOf(page, '#debugEventSummary'), /显示 \d+ \/ \d+ 条/);
      const limits = await innerTextOf(page, '#debugLimits');
      assert.match(limits, /合成样例/);
      assert.match(limits, /不构成根因/);
      const preview = await textOf(page, '#debugReportPreview');
      assert.match(preview, /W06 诊断报告 · 当前单份快照/);
      assert.match(preview, /u-aetheria-w06-diagnostic-report/);
      assert.match(preview, /当前单份快照/);
      assert.match(preview, /## 诊断结论/);
      assert.match(preview, /## 排查建议/);
      assert.match(preview, /## 置信边界/);
      assert.match(preview, /## 数据限制/);
      assert.match(await innerTextOf(page, '#debugConclusionList'), /证据引用/);
      assert.match(await innerTextOf(page, '#debugSuggestionList'), /依据：/);
      assert.match(await textOf(page, '#debugConfidence'), /总体置信度/);
      assert.equal(await page.locator('#debugDownloadMdBtn').isDisabled(), false);
      assert.equal(await page.locator('#debugDownloadJsonBtn').isDisabled(), false);
      assert.equal(DOWNLOADS.length, 0, '打开视图不应自动下载');
      const storage = await browserStorageState(page);
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
      assert.deepEqual(PAGE_ERRORS, []);
      assert.deepEqual(NETWORK_ATTEMPTS, []);
    });

    await check('W06 交互：类别/线别/任务筛选、键盘选择、同刻与空态重置、报告随视图更新', async () => {
      const firstRevision = Number(await page.locator('#debugReportPreview').getAttribute('data-report-revision'));
      const firstButton = page.locator('#debugEventList .debug-event-btn').first();
      const firstAlias = await firstButton.getAttribute('data-event-alias');
      await firstButton.focus();
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.dataset.eventAlias), firstAlias);
      await page.keyboard.press('Enter');
      await waitFor(async () => (await page.locator('#debugDetailAlias').textContent()) === firstAlias);
      assert.equal(await page.locator('#debugDetail').isVisible(), true);
      assert.equal(await page.locator('#debugEventList .debug-event-btn').first().getAttribute('aria-pressed'), 'true');
      const secondRevision = Number(await page.locator('#debugReportPreview').getAttribute('data-report-revision'));
      assert.equal(secondRevision > firstRevision, true);
      assert.match(await textOf(page, '#debugReportPreview'), new RegExp('当前选中事件：`' + firstAlias + '`'));
      assert.match(await innerTextOf(page, '#debugEventDetail'), /本地时间：/);
      assert.match(await innerTextOf(page, '#debugEventDetail'), /时间依据：/);
      assert.equal(await page.locator('#debugSamplesWrap table').count(), 1);
      assert.match(await textOf(page, '#debugGapInfo'), /采样缺口|较大缺口|无法评估|无资源|无法据此|检查快照/);

      await page.locator('#debugCategory').selectOption('failure');
      await waitFor(async () => (await page.locator('#debugEventList .debug-event-btn').count()) === 3);
      assert.equal(await page.locator('#debugEventList .debug-event-btn').evaluateAll((buttons) => buttons.every((button) => button.dataset.category === 'failure')), true);
      const filteredRevision = Number(await page.locator('#debugReportPreview').getAttribute('data-report-revision'));
      assert.equal(filteredRevision > secondRevision, true);
      assert.match(await textOf(page, '#debugReportPreview'), /当前筛选：类别=失败 \/ 阻塞/);
      assert.match(await textOf(page, '#debugReportPreview'), /事件统计：纳入 3 \/ 全部 10/);
      assert.match(await innerTextOf(page, '#debugLimits'), /当前筛选：类别=失败 \/ 阻塞/);

      await page.locator('#debugLine').selectOption('R');
      await waitFor(async () => (await page.locator('#debugEventList .debug-event-btn').count()) === 1);
      assert.match(await innerTextOf(page, '#debugEventList'), /任务阻塞|失败/);
      assert.equal(await page.locator('#debugTask option').count() >= 4, true);
      const taskOptions = await page.locator('#debugTask option').evaluateAll((options) => options.map((option) => option.textContent));
      assert.match(taskOptions[1], /任务-01/);
      assert.match(taskOptions[1], /任务-01 · A · /);
      const taskValue = await page.locator('#debugTask option').nth(1).getAttribute('value');
      await page.locator('#debugLine').selectOption('all');
      await page.locator('#debugTask').selectOption(taskValue);
      await waitFor(async () => (await textOf(page, '#debugReportPreview')).includes('任务=任务-01'));
      assert.match(await textOf(page, '#debugReportPreview'), /当前筛选：类别=失败 \/ 阻塞，线别=全部线别，任务=任务-01/);
      assert.equal(await page.locator('#debugEventList .debug-event-btn').count() >= 1, true);

      await page.locator('#debugResetFilters').click();
      await waitFor(async () => (await page.locator('#debugEventList .debug-event-btn').count()) === 10);
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'debugResetFilters');
      assert.match(await textOf(page, '#debugReportPreview'), /当前筛选：类别=全部类别，线别=全部线别，任务=全部任务/);

      await page.locator('#debugCategory').selectOption('monitor_state');
      await waitFor(async () => (await page.locator('#debugEmpty').isVisible()) === true);
      assert.equal(await page.locator('.debug-event-btn').count(), 0);
      assert.match(await innerTextOf(page, '#debugEmpty'), /当前筛选范围内没有关键事件/);
      assert.match(await textOf(page, '#debugReportPreview'), /当前筛选范围内没有关键事件/);
      assert.equal(await page.locator('#debugDetail').isVisible(), false);
      assert.equal(await page.locator('#debugLinkW02Btn').isDisabled(), true);
      await page.locator('#debugEmptyResetBtn').click();
      await waitFor(async () => (await page.locator('.debug-event-btn').count()) === 10);
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'debugResetFilters');
    });

    await check('W06 隐私哨兵与恶意文本：原始字段/HTML/Markdown 链接/文件名不入报告与下载名，不执行内容，W02 联动与异常导入保护', async () => {
      const fixture = buildSentinelFixture();
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      await openDebug();
      const before = await textOf(page, '#debugReportPreview');
      const beforeEvents = await page.locator('.debug-event-btn').count();
      const beforeRevision = await page.locator('#debugReportPreview').getAttribute('data-report-revision');
      // 异常数据导入：保留当前 W06 快照与报告，不回退旧结论、不产生脚本错误。
      await page.locator('#fileInput').setInputFiles([{
        name: 'SENTINEL_BAD_FILENAME.json',
        mimeType: 'application/json',
        buffer: Buffer.from('{bad json ' + fixture.sentinel, 'utf8')
      }]);
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.match(await innerTextOf(page, '#alertBanner'), /导入失败/);
      assert.equal(await textOf(page, '#debugReportPreview'), before);
      assert.equal(await page.locator('.debug-event-btn').count(), beforeEvents);
      assert.equal(await page.locator('#debugReportPreview').getAttribute('data-report-revision'), beforeRevision);
      await page.locator('#alertDismiss').click();

      await importWorkbenchValid(fixture.filename, Buffer.from(JSON.stringify(fixture.payload), 'utf8'), 'W06-CROSS-TZ-SENTINEL');
      await openDebug();
      const timelineText = await innerTextOf(page, '#debugEventList');
      assert.match(timelineText, /同刻 5 项/);
      assert.match(timelineText, /08:01:00\.000/);
      assert.equal(timelineText.includes(fixture.sentinel), false);
      assert.equal(await page.locator('#debugPanel img, #debugPanel script').count(), 0);
      const aliasButtons = await page.locator('#debugEventList .debug-event-btn').evaluateAll((buttons) => buttons.map((button) => button.getAttribute('data-event-alias')));
      const failureEventAlias = await page.locator('#debugEventList .debug-event-btn[data-category="failure"]').first().getAttribute('data-event-alias');
      assert.equal(aliasButtons.includes(failureEventAlias), true);
      await page.locator('#debugEventList .debug-event-btn[data-category="failure"]').first().click();
      await waitFor(async () => (await page.locator('#debugDetailAlias').textContent()) === failureEventAlias);
      const detailText = await innerTextOf(page, '#debugDetail');
      assert.match(detailText, /仅本地界面显示，不进入报告/);
      assert.equal(detailText.includes(fixture.sentinel), true, '本地详情应安全展示原始文本');
      assert.equal(await page.locator('#debugPanel img, #debugPanel script').count(), 0, '恶意 HTML 不得生成元素');
      assert.match(await innerTextOf(page, '#debugAssociatedLog'), /日志-002/);
      assert.equal(await page.locator('#debugSamplesWrap tbody tr').count() >= 2, true);
      assert.match(await textOf(page, '#debugGapInfo'), /采样缺口|较大缺口|无法评估|无资源|无法据此|检查快照/);
      const preview = await textOf(page, '#debugReportPreview');
      const jsonPreview = await textOf(page, '#debugReportJsonPreview');
      for (const text of [preview, jsonPreview]) {
        for (const bad of [
          fixture.sentinel, fixture.rawHtml, fixture.rawLink, 'https://evil.example',
          'evil.example', fixture.filename, 'SENTINEL_TASK_01', 'SENTINEL_TEST_01',
          'SENTINEL_FAIL_01', 'SENTINEL_LOG_02', 'SENTINEL/location', '](http'
        ]) {
          assert.equal(text.includes(bad), false, 'W06 预览泄漏：' + bad);
        }
      }
      const mdDownload = await downloadReport('md');
      const jsonDownload = await downloadReport('json');
      assert.equal(mdDownload.suggestedFilename.includes('SENTINEL'), false);
      assert.equal(jsonDownload.suggestedFilename.includes('SENTINEL'), false);
      for (const text of [mdDownload.content, jsonDownload.content]) {
        assert.equal(text.includes(fixture.sentinel), false);
        assert.equal(text.includes(fixture.rawHtml), false);
        assert.equal(text.includes(fixture.rawLink), false);
        assert.equal(text.includes(fixture.filename), false);
        assert.equal(text.includes('SENTINEL_TASK_01'), false);
      }
      const parsed = JSON.parse(jsonDownload.content);
      assert.equal(parsed.reportType, 'u-aetheria-w06-diagnostic-report');
      assert.equal(parsed.formatVersion, '1.0');
      assert.equal(parsed.kind, 'single');
      assert.equal(parsed.scope.sourceType, 'synthetic');
      assert.equal(parsed.timeline.every((item) => item.taskAlias || item.line === 'GLOBAL'), true);
      assert.equal(parsed.evidence.tasks.some((item) => item.alias === '任务-01'), true);
      assert.equal(parsed.evidence.logs.every((item) => item.alias.startsWith('日志-')), true);
      assert.equal(parsed.suggestions.every((item) => item.basedOn.length > 0), true);
      assert.equal(parsed.dataLimits.some((item) => item.code === 'causal-boundary'), true);
      assert.equal(DOWNLOADS.length >= 2, true);

      // 联动 W02：失败事件 -> 返回工作台、定位失败日志并打开联合诊断。
      await page.locator('#debugLinkW02Btn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.equal(await page.locator('#workbenchMain').isVisible(), true);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /失败定位/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /08:01:00/);
      assert.equal(await page.locator('#locatorBanner').isVisible(), true);
      assert.match(await innerTextOf(page, '#locatorBanner'), /SENTINEL_LOG_02/);

      // 恢复内置样例后旧报告不沿用：预览与下载清除，重新打开后重新生成。
      await openDebug();
      assert.match(await textOf(page, '#debugReportPreview'), /日志-002/);
      assert.equal((await textOf(page, '#debugReportPreview')).includes(fixture.sentinel), false);
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      assert.equal(await page.locator('#debugReportPreview').textContent(), '');
      assert.equal(await page.locator('#debugDownloadMdBtn').isDisabled(), true);
      assert.equal(await page.locator('#debugDownloadJsonBtn').isDisabled(), true);
      assert.match(await textOf(page, '#debugReportStatus'), /视图已切换|旧结论|重新/);
      assert.equal(await page.locator('#debugEventList .debug-event-btn').count(), 0);
      await openDebug();
      assert.match(await textOf(page, '#debugReportPreview'), /当前单份快照/);
      assert.equal((await textOf(page, '#debugReportPreview')).includes(fixture.sentinel), false);
    });

    await check('W06 W05/W04 实测与下采样/不完整/日志截断兼容：边界明确、中性峰值状态、W02 采样联动', async () => {
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      await importWorkbenchValid('w05-run-a-snapshot.json', fs.readFileSync(W05_SNAPSHOT_A), w05A.meta.title);
      await openDebug();
      const w05Scope = await textOf(page, '#debugScopeSummary');
      assert.match(w05Scope, /W05 实时监控快照/);
      assert.match(w05Scope, /本地脱敏/);
      const w05Events = await page.locator('.debug-event-btn').evaluateAll((buttons) => buttons.map((button) => ({
        category: button.dataset.category,
        text: button.innerText.replace(/\s+/g, ' ').trim()
      })));
      assert.equal(w05Events.some((item) => item.category === 'resource_anomaly'), true);
      assert.equal(w05Events.some((item) => item.category === 'warn_log'), true);
      const w05PeakEvents = w05Events.filter((item) => item.category === 'resource_peak');
      assert.equal(w05PeakEvents.length, 2);
      assert.equal(w05PeakEvents.every((item) => /资源峰值/.test(item.text) && /(该指标命中阈值|该指标未命中阈值|未设阈值)/.test(item.text)), true);
      assert.equal(w05PeakEvents.some((item) => /该指标命中阈值/.test(item.text)), true);
      assert.equal(w05Events.every((item) => !/非异常|峰值≠异常/.test(item.text)), true);
      assert.equal((await innerTextOf(page, '#debugEventList')).includes('非异常'), false);
      const anomalyButton = page.locator('.debug-event-btn[data-category="resource_anomaly"]').first();
      await anomalyButton.click();
      await waitFor(async () => (await page.locator('#debugDetailAlias').textContent()).length > 0);
      assert.match(await innerTextOf(page, '#debugEventDetail'), /阈值命中/);
      assert.match(await innerTextOf(page, '#debugSamplesWrap'), /CPU %|CPU/);
      assert.equal(await page.locator('#debugSamplesWrap tbody tr').count() >= 1, true);
      assert.equal(await page.locator('#debugLinkW02Btn').isDisabled(), false);
      await page.locator('#debugLinkW02Btn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /采样/);
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), true);

      // 下采样 W05 快照（复用真实 A 数据但声明 1800 原始点；快照点数按输入样本数组长度动态计算）。
      await openDebug();
      const downsampled = JSON.parse(JSON.stringify(w05A));
      const downsampledSnapshotPoints = downsampled.resources.samples.length;
      const downsampledRawSampleCount = 1800;
      downsampled.meta.title = 'W06 下采样 W05 对照';
      downsampled.meta.monitor.sampleCount = downsampledRawSampleCount;
      downsampled.meta.monitor.snapshotSampleCount = downsampledSnapshotPoints;
      downsampled.meta.monitor.downsampled = true;
      downsampled.meta.monitor.downsamplePolicy = 'preserve-first-last-peaks-gap-fill';
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      await importWorkbenchValid('w06-downsampled-fixture.json', Buffer.from(JSON.stringify(downsampled), 'utf8'), 'W06 下采样 W05 对照');
      await openDebug();
      const downLimits = await innerTextOf(page, '#debugLimits');
      const expectedDownsampledLimit = '保峰下采样快照：' + downsampledSnapshotPoints + ' 快照点 / ' + downsampledRawSampleCount + ' 原始样本';
      assert.equal(downLimits.includes(expectedDownsampledLimit), true, downLimits);
      assert.match(downLimits, /不是全程真均值/);
      await page.locator('.debug-event-btn[data-category="resource_anomaly"]').first().click();
      await waitFor(async () => (await page.locator('#debugDetailAlias').textContent()).length > 0);
      assert.match(await textOf(page, '#debugReportPreview'), /真实起止边界不确定/);
      assert.match(await textOf(page, '#debugReportPreview'), /快照命中/);
      assert.match(await textOf(page, '#debugReportPreview'), /不是全程真均值/);
      assert.equal((await textOf(page, '#debugReportPreview')).includes('非异常'), false);
      const downJson = JSON.parse((await downloadReport('json')).content);
      assert.equal(downJson.resources.downsampled, true);
      assert.equal(downJson.dataLimits.some((item) => item.code === 'downsampled'), true);
      assert.equal(downJson.timeline.some((item) => item.category === 'resource_anomaly' && item.resourceAnomaly.boundaryCertain === false), true);
      const downPeakEvents = downJson.timeline.filter((item) => item.category === 'resource_peak');
      assert.equal(downPeakEvents.every((item) => item.categoryLabel === '资源峰值' && item.description.includes('资源峰值') &&
        !item.description.includes('非异常') && item.isAnomaly === (item.thresholdStatus === 'hit')), true);
      assert.equal(downPeakEvents.some((item) => item.thresholdStatus === 'hit' && item.isAnomaly === true && item.sampleAlias), true);
      assert.equal(downJson.resources.peaks.memory.thresholdStatus, 'hit');

      // 不完整 + 暂停监控快照。
      const incomplete = JSON.parse(JSON.stringify(w05A));
      incomplete.meta.title = 'W06 不完整暂停 W05 对照';
      incomplete.meta.monitor.status = 'interrupted';
      incomplete.meta.monitor.complete = false;
      incomplete.meta.monitor.pauseCount = 2;
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      await importWorkbenchValid('w06-incomplete-fixture.json', Buffer.from(JSON.stringify(incomplete), 'utf8'), 'W06 不完整暂停 W05 对照');
      await openDebug();
      assert.match(await innerTextOf(page, '#debugLimits'), /监控会话不完整/);
      assert.match(await innerTextOf(page, '#debugLimits'), /暂停 2 次/);
      assert.equal(await page.locator('.debug-event-btn[data-category="monitor_state"]').count(), 1);
      assert.match(await innerTextOf(page, '#debugConclusionList'), /监控会话不完整或含暂停/);
      assert.match(await textOf(page, '#debugReportPreview'), /complete=false/);
      assert.match(await textOf(page, '#debugReportPreview'), /不能外推完整会话/);

      // W04 实测回执兼容：只读脱敏、无阈值仅峰值、原始字段不入报告。
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      await importWorkbenchValid('w04-real-run-1.json', fs.readFileSync(W04_SNAPSHOT), w04.meta.title);
      await openDebug();
      assert.match(await textOf(page, '#debugScopeSummary'), /W04 本地采集回执/);
      assert.match(await innerTextOf(page, '#debugConclusionList'), /资源峰值：未设阈值，仅展示峰值|普通峰值（未设阈值或未命中阈值）不判为异常/);
      assert.match(await textOf(page, '#debugReportPreview'), /快照类型：W04 本地采集回执/);
      assert.match(await textOf(page, '#debugReportPreview'), /资源峰值：未设阈值，仅展示峰值/);
      assert.match(await textOf(page, '#debugReportPreview'), /普通峰值（未设阈值或未命中阈值）不判为异常/);
      assert.equal((await textOf(page, '#debugReportPreview')).includes('非异常'), false);
      const w04Md = await downloadReport('md');
      const w04JsonContent = (await downloadReport('json')).content;
      const w04Json = JSON.parse(w04JsonContent);
      assert.equal(w04Json.scope.snapshotKind, 'w04-collection');
      assert.equal(w04Json.scope.sourceType, 'redacted-local');
      assert.equal(w04Json.resources.thresholds, null);
      assert.equal(w04Json.timeline.some((item) => item.category === 'resource_anomaly'), false);
      assert.equal(w04Json.timeline.filter((item) => item.category === 'resource_peak').every((item) =>
        item.categoryLabel === '资源峰值' && item.thresholdStatus === 'not-configured' && item.thresholdHit === null &&
        item.isAnomaly === false && item.description.includes('未设阈值') && !item.description.includes('非异常')), true);
      assert.equal(w04Json.resources.peaks.cpu.thresholdStatus, 'not-configured');
      for (const text of [w04Md.content, w04JsonContent]) {
        for (const raw of [
          w04.meta.title, w04.meta.note, w04.tasks[0].id, w04.tasks[0].title,
          w04.tasks[0].tests[0].name, w04.logs[0].message, 'W-UNIT-01', 'w04-collector'
        ]) {
          assert.equal(text.includes(raw), false, 'W04 报告泄漏原始字段：' + raw);
        }
      }

      // 240 条日志截断提示。
      const trunc = buildLogTruncationFixture();
      await page.locator('#restoreSampleBtn').click();
      await waitReady(page, 'appReady');
      await importWorkbenchValid('w06-log-truncation.json', Buffer.from(JSON.stringify(trunc), 'utf8'), trunc.meta.title);
      await openDebug();
      assert.match(await innerTextOf(page, '#debugLimits'), /日志数量达到快照上限 240 条/);
      assert.match(await innerTextOf(page, '#debugConclusionList'), /日志可能已截断/);
      assert.equal(await page.locator('.debug-event-btn[data-category="error_log"]').count(), 1);
      const truncJson = JSON.parse((await downloadReport('json')).content);
      assert.equal(truncJson.dataLimits.some((item) => item.code === 'log-limit'), true);
    });

    await check('W06 单份与 W03 对比报告：样例下载、格式可解析、范围区分、规则/基线变化与清除后不沿用旧结论', async () => {
      await reloadWorkbench();
      await importWorkbenchValid('w05-run-a-snapshot.json', fs.readFileSync(W05_SNAPSHOT_A), w05A.meta.title);
      await openDebug();
      assert.match(await textOf(page, '#debugReportPreview'), /当前单份快照/);
      assert.equal((await textOf(page, '#debugReportPreview')).includes('W03 基线 → 候选对比'), false);
      assert.equal((await textOf(page, '#debugReportPreview')).includes('运行-01'), false);
      const singleMd = await downloadReport('md', 'w06-sample-single.md');
      const singleJson = await downloadReport('json', 'w06-sample-single.json');
      assert.equal(singleMd.suggestedFilename, 'w06-single-diagnosis.redacted.md');
      assert.equal(singleJson.suggestedFilename, 'w06-single-diagnosis.redacted.json');
      const singleParsed = JSON.parse(singleJson.content);
      assert.equal(singleParsed.kind, 'single');
      assert.equal(singleParsed.scope.sourceType, 'redacted-local');
      assert.equal(singleParsed.scope.snapshotKind, 'w05-monitor');
      assert.equal(singleParsed.scope.comparison, null);
      assert.equal(singleParsed.formatVersion, '1.0');
      assert.equal(singleParsed.reportType, 'u-aetheria-w06-diagnostic-report');
      assert.equal(singleParsed.dataLimits.some((item) => item.code === 'causal-boundary'), true);
      assert.equal(singleParsed.conclusions.length > 0, true);
      assert.equal(singleParsed.suggestions.every((item) => item.basedOn.length > 0), true);
      const singlePeakEvents = singleParsed.timeline.filter((item) => item.category === 'resource_peak');
      assert.equal(singlePeakEvents.length, 2);
      assert.equal(singlePeakEvents.every((item) => item.categoryLabel === '资源峰值' &&
        item.description.includes('资源峰值') && !item.description.includes('非异常') &&
        item.isAnomaly === (item.thresholdStatus === 'hit')), true);
      assert.equal(singlePeakEvents.some((item) => item.thresholdStatus === 'hit' && item.thresholdHit === true), true);
      assert.equal(singleParsed.conclusions[0].severity, 'warning');
      assert.equal(singleParsed.conclusions[0].title.includes('快照样本命中资源阈值'), true);
      assert.equal(singleParsed.conclusions[singleParsed.conclusions.length - 1].severity, 'ok');
      const singlePeakConclusion = singleParsed.conclusions.find((item) => item.title.includes('资源峰值详情'));
      assert.ok(singlePeakConclusion);
      assert.equal(singlePeakConclusion.evidenceRefs.some((ref) => ref.startsWith('采样-')), true);
      assert.equal(singleMd.content.includes('非异常'), false);
      assert.equal(singleMd.content.includes('峰值≠异常'), false);
      assert.equal(singleMd.content.includes('W03 基线 → 候选对比'), false);
      assert.equal(singleMd.content.includes(w05A.meta.title), false);
      assert.equal(singleMd.content.includes(w05A.tasks[0].id), false);
      assert.equal(singleMd.content.includes(w05A.logs[0].message), false);
      assert.match(singleMd.content, /## 诊断结论/);
      assert.match(singleMd.content, /## 时间线与事件证据/);
      assert.match(singleMd.content, /## 排查建议/);
      assert.match(singleMd.content, /## 置信边界/);
      assert.match(singleMd.content, /## 数据限制/);
      assert.equal(fs.statSync(path.join(EVIDENCE_DIR, 'w06-sample-single.md')).size > 1000, true);
      assert.equal(fs.statSync(path.join(EVIDENCE_DIR, 'w06-sample-single.json')).size > 1000, true);

      // 进入 W03 导入真实 W05 A/B，并打开 W06 对比报告。
      await page.locator('#debugBackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#compareFileInput').setInputFiles([
        { name: 'w05-run-a-snapshot.json', mimeType: 'application/json', buffer: fs.readFileSync(W05_SNAPSHOT_A) },
        { name: 'w05-run-b-snapshot.json', mimeType: 'application/json', buffer: fs.readFileSync(W05_SNAPSHOT_B) }
      ]);
      await page.waitForFunction(() => {
        const title = document.querySelector('#compareNoticeTitle');
        return title && title.textContent.includes('已载入 2 份运行快照');
      }, { timeout: 8000 });
      await openDebug();
      await page.locator('#debugReportScope').selectOption('comparison');
      await waitFor(async () => (await textOf(page, '#debugReportPreview')).includes('W03 基线 → 候选对比'));
      const comparePreview = await textOf(page, '#debugReportPreview');
      assert.match(comparePreview, /对比运行：基线 `运行-01` → 候选 `运行-02`/);
      assert.match(comparePreview, /新增失败/);
      assert.match(comparePreview, /恢复/);
      assert.match(comparePreview, /明显变慢/);
      assert.match(comparePreview, /当前规则与阈值/);
      assert.match(comparePreview, /资源变化与可比性/);
      assert.match(comparePreview, /耗时相对增幅规则：≥ 20%/);
      assert.match(comparePreview, /监控会话时长仅展示/);
      assert.match(comparePreview, /不作异常判定/);
      assert.match(comparePreview, /资源评估状态：未判定（资源口径不可比）/);
      assert.match(comparePreview, /采样跨度不同（精确到毫秒）：基线 \d+ ms，候选 \d+ ms，相差 \d+ ms/);
      assert.match(comparePreview, /规则判定：未判定（资源口径不可比）/);
      assert.equal(comparePreview.includes('达到规则：否'), false);
      assert.equal(comparePreview.includes('策略 下采样策略'), false);
      assert.match(await textOf(page, '#debugReportScopeInfo'), /W03 当前选中：基线 运行-01 → 候选 运行-02/);
      const compareMd = await downloadReport('md', 'w06-sample-compare.md');
      const compareJson = await downloadReport('json', 'w06-sample-compare.json');
      assert.equal(compareMd.suggestedFilename, 'w06-comparison-diagnosis.redacted.md');
      assert.equal(compareJson.suggestedFilename, 'w06-comparison-diagnosis.redacted.json');
      const compareParsed = JSON.parse(compareJson.content);
      assert.equal(compareParsed.kind, 'comparison');
      assert.equal(compareParsed.scope.sourceType, 'redacted-local');
      assert.equal(compareParsed.scope.comparison.baselineAlias, '运行-01');
      assert.equal(compareParsed.scope.comparison.candidateAlias, '运行-02');
      assert.equal(compareParsed.comparison.rows.length, 1);
      assert.equal(compareParsed.comparison.rows[0].monitorSession, true);
      assert.equal(compareParsed.comparison.rows[0].durationEvaluation.status, 'not-applicable');
      assert.equal(compareParsed.comparison.rows[0].durationEvaluation.code, 'monitor-session-excluded');
      assert.equal(compareParsed.comparison.counts.regressions, 0);
      assert.equal(compareParsed.resources.comparable, false);
      assert.equal(compareParsed.resources.evaluation.evaluated, false);
      assert.equal(compareParsed.resources.evaluation.status, 'not-evaluated');
      assert.equal(compareParsed.resources.evaluation.verdict, 'not-evaluated');
      assert.equal(compareParsed.resources.evaluation.reasonCode, 'not-comparable');
      assert.equal(compareParsed.resources.evaluation.abnormal, null);
      assert.equal(compareParsed.resources.anyAbnormal, null);
      assert.equal(compareParsed.resources.cpuAvgAbnormal, null);
      assert.equal(compareParsed.resources.cpuPeakAbnormal, null);
      assert.equal(compareParsed.resources.memoryPeakAbnormal, null);
      assert.equal(compareParsed.resources.comparisons.memoryPeak.evaluation.status, 'not-evaluated');
      const browserSpanReason = compareParsed.resources.reviewReasons.find((item) => item.code === 'sample-span-different');
      assert.ok(browserSpanReason);
      assert.match(browserSpanReason.text, /采样跨度不同（精确到毫秒）：基线 \d+ ms，候选 \d+ ms，相差 \d+ ms/);
      assert.equal(compareParsed.resources.reviewReasons.some((item) => item.code === 'sample-count-different'), true);
      assert.equal(compareParsed.resources.reviewReasons.some((item) => item.code === 'monitor-raw-sample-count-different'), true);
      assert.equal(compareParsed.resources.monitorScope.baseline.downsamplePolicy, '未下采样（全量快照）');
      assert.equal(compareParsed.resources.monitorScope.candidate.downsamplePolicy, '未下采样（全量快照）');
      assert.equal(JSON.stringify(compareParsed.resources.mismatchReasons),
        JSON.stringify(compareParsed.resources.reviewReasons.map((item) => item.text)));
      assert.equal(compareParsed.conclusions[0].severity, 'warning');
      assert.equal(compareParsed.conclusions[0].title.includes('资源口径不可比'), true);
      assert.equal(compareParsed.conclusions[compareParsed.conclusions.length - 1].severity, 'ok');
      assert.equal(compareParsed.comparison.rules.durationSlowerPct, 20);
      assert.equal(compareParsed.dataLimits.some((item) => item.code === 'causal-boundary'), true);
      for (const text of [compareMd.content, compareJson.content]) {
        assert.equal(text.includes(w05A.meta.title), false);
        assert.equal(text.includes(w05A.tasks[0].id), false);
        assert.equal(text.includes(w05A.logs[0].message), false);
        assert.equal(text.includes(w05A.tasks[0].title), false);
        assert.equal(text.includes('达到规则：否'), false);
        assert.equal(text.includes('策略 下采样策略'), false);
        assert.equal(text.includes('preserve-first-last-peaks-gap-fill'), false);
      }
      assert.equal(fs.statSync(path.join(EVIDENCE_DIR, 'w06-sample-compare.md')).size > 1000, true);
      assert.equal(fs.statSync(path.join(EVIDENCE_DIR, 'w06-sample-compare.json')).size > 1000, true);
      await screenshot(page, 'desktop-w06-compare-report.png');

      // 返回 W03 修改规则：隐藏的 W06 旧结论必须被废弃，再打开应使用当前规则。
      await page.locator('#debugBackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#ruleDurationPct').fill('45');
      await page.locator('#ruleDurationPct').dispatchEvent('change');
      await waitFor(async () => {
        const status = await textOf(page, '#debugReportStatus');
        return status.includes('旧结论') || status.includes('视图已变化');
      });
      assert.equal(await page.locator('#debugReportPreview').textContent(), '');
      assert.equal(await page.locator('#debugDownloadMdBtn').isDisabled(), true);
      await openDebug();
      assert.match(await textOf(page, '#debugReportPreview'), /耗时相对增幅规则：≥ 45%/);
      assert.match(await textOf(page, '#debugReportPreview'), /W03 基线 → 候选对比/);

      // 返回 W03 交换基线与候选：隐藏旧预览，再打开反映交换方向。
      await page.locator('#debugBackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#compareSwapBtn').click();
      await openDebug();
      assert.match(await textOf(page, '#debugReportPreview'), /对比运行：基线 `运行-02` → 候选 `运行-01`/);

      // 清除 W03 对比组：回到单份报告，不再沿用旧对比结论。
      await page.locator('#debugBackBtn').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#compareClearBtn').click();
      await waitFor(async () => (await textOf(page, '#debugReportStatus')).includes('旧结论'));
      await openDebug();
      assert.equal(await page.locator('#debugReportScope').inputValue(), 'single');
      assert.equal(await page.locator('#debugReportScope option[value="comparison"]').isDisabled(), true);
      assert.match(await textOf(page, '#debugReportPreview'), /当前单份快照/);
      assert.equal((await textOf(page, '#debugReportPreview')).includes('W03 基线 → 候选对比'), false);
      assert.equal((await textOf(page, '#debugReportPreview')).includes('运行-0'), false);
    });

    await check('W06 桌面与 390px 窄屏：无横向溢出、可读布局、截图与键盘可达', async () => {
      await reloadWorkbench();
      await importWorkbenchValid('w05-run-a-snapshot.json', fs.readFileSync(W05_SNAPSHOT_A), w05A.meta.title);
      await openDebug();
      await page.locator('.debug-event-btn[data-category="resource_anomaly"]').first().click();
      await waitFor(async () => (await page.locator('#debugDetailAlias').textContent()).length > 0);
      // W06 浅色面板下载/操作按钮：正常、hover、键盘焦点实际计算样式可读性与对比度。
      const lightButtons = {};
      for (const selector of ['#debugDownloadMdBtn', '#debugDownloadJsonBtn', '#debugLinkW02Btn', '#debugBackBtn']) {
        lightButtons[selector] = await assertLightButtonStates(page, selector);
      }
      assert.equal(lightButtons['#debugDownloadJsonBtn'].normal.color, 'rgb(24, 34, 31)');
      assert.equal(lightButtons['#debugDownloadJsonBtn'].normal.backgroundColor, 'rgb(251, 248, 241)');
      assert.equal(lightButtons['#debugDownloadJsonBtn'].normal.borderColor, 'rgb(77, 90, 84)');
      assert.equal(lightButtons['#debugDownloadJsonBtn'].hover.backgroundColor, 'rgb(231, 223, 207)');
      assert.equal(lightButtons['#debugDownloadJsonBtn'].hover.borderColor, 'rgb(24, 34, 31)');
      assert.equal(lightButtons['#debugDownloadJsonBtn'].focus.outlineColor, 'rgb(36, 93, 135)');
      assert.equal(lightButtons['#debugDownloadMdBtn'].normal.borderColor, 'rgb(77, 90, 84)');
      assert.equal(await page.locator('#debugReportPreview').getAttribute('tabindex'), '0');
      const labels = await page.evaluate(() => {
        const ids = ['debugCategory', 'debugLine', 'debugTask', 'debugReportScope'];
        return ids.map((id) => {
          const el = document.getElementById(id);
          const label = document.querySelector('label[for="' + id + '"]');
          return { id, label: label ? label.textContent.trim() : '' };
        });
      });
      for (const item of labels) assert.equal(item.label.length > 0, true, item.id + ' 缺少 label');
      await page.locator('#debugResetFilters').focus();
      await page.keyboard.press('Space');
      await waitFor(async () => (await textOf(page, '#debugReportPreview')).includes('当前筛选：类别=全部类别'));
      await screenshot(page, 'desktop-w06-debug.png');

      await page.setViewportSize({ width: 390, height: 844 });
      await page.evaluate(() => new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 120)));
      }));
      const metrics = await page.evaluate(() => {
        const panel = document.querySelector('#debugPanel');
        return {
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          panelScrollWidth: panel.scrollWidth,
          panelClientWidth: panel.clientWidth,
          reportVisible: !!document.querySelector('#debugReportPreview')
        };
      });
      assert.equal(metrics.innerWidth, 390);
      assert.equal(metrics.scrollWidth <= metrics.innerWidth + 1, true, 'W06 窄屏横向溢出：' + metrics.scrollWidth);
      assert.equal(metrics.panelScrollWidth <= metrics.panelClientWidth + 1, true, 'W06 面板横向溢出');
      assert.equal(metrics.reportVisible, true);
      assert.equal(await page.locator('#debugDownloadMdBtn').isVisible(), true);
      assert.equal(await page.locator('#debugDownloadJsonBtn').isVisible(), true);
      assert.equal(await page.locator('#debugDetail').isVisible(), true);
      await screenshot(page, 'narrow-w06-debug.png');
      await page.setViewportSize({ width: 1440, height: 1000 });
    });

    await check('W06 收口：离线零外部请求、零持久化、无控制台/CSP 错误、下载名与样例证据完整', async () => {
      assert.deepEqual(NETWORK_ATTEMPTS, []);
      assert.deepEqual(FAILED_FILE_REQUESTS, []);
      assert.deepEqual(PAGE_ERRORS, []);
      const errorConsole = CONSOLE_MESSAGES.filter((item) => item.type === 'error');
      assert.deepEqual(errorConsole, []);
      assert.equal(await cspViolationCount(page), 0);
      const storage = await browserStorageState(page);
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
      assert.equal(DOWNLOADS.length >= 10, true);
      assert.equal(DOWNLOADS.every((item) => /^w06-(single|comparison)-diagnosis\.redacted\.(md|json)$/.test(item.suggestedFilename)), true);
      assert.equal(DOWNLOADS.some((item) => item.suggestedFilename.includes('SENTINEL')), false);
      assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), [
        'desktop-w06-compare-report.png',
        'desktop-w06-debug.png',
        'narrow-w06-debug.png'
      ]);
      for (const shot of SCREENSHOTS) assert.equal(shot.bytes > 10000, true, shot.file + ' 截图过小');
      for (const file of ['w06-sample-single.md', 'w06-sample-single.json', 'w06-sample-compare.md', 'w06-sample-compare.json']) {
        const full = path.join(EVIDENCE_DIR, file);
        assert.equal(fs.existsSync(full), true, '缺少样例报告 ' + file);
        assert.equal(fs.statSync(full).size > 1000, true, file + ' 文件过小');
      }
      const sampleSingle = readJson(path.join(EVIDENCE_DIR, 'w06-sample-single.json'));
      const sampleCompare = readJson(path.join(EVIDENCE_DIR, 'w06-sample-compare.json'));
      assert.equal(sampleSingle.kind, 'single');
      assert.equal(sampleCompare.kind, 'comparison');
      assert.equal(sampleSingle.deterministic, true);
      assert.equal(sampleCompare.deterministic, true);
    });
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  fatalError = error && error.stack ? error.stack : String(error);
  console.error('W06 浏览器验收失败：' + fatalError);
  process.exitCode = 1;
}).finally(() => {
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
    failure: fatalError,
    evidenceDirectory: path.relative(ROOT, EVIDENCE_DIR) || '.'
  };
  const reportPath = path.join(EVIDENCE_DIR, 'w06-browser-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log('\n证据目录：' + path.relative(process.cwd(), EVIDENCE_DIR));
  console.log('W06 浏览器报告：' + path.relative(process.cwd(), reportPath));
  console.log('W06 通过检查：' + CHECKS.filter((item) => item.ok).length + ' / ' + CHECKS.length + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
});
