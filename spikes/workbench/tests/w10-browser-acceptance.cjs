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
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w10-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE_DIR = path.resolve(process.env.W10_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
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
let finalNetworkAttempts = null;

fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
for (const name of [
  'desktop-w10-gate.png', 'narrow-w10-gate.png', 'w10-browser-report.json',
  'w10-gate-report.redacted.json', 'w10-gate-report.redacted.md'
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
async function waitFor(predicate, timeoutMs = 10000, intervalMs = 40) {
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
async function openW10() {
  if (await page.locator('#w10Panel').isVisible()) return;
  await page.locator('#w10OpenTopBtn').click();
  await page.waitForSelector('#w10Panel:not([hidden])');
}

async function main() {
  const F = await import(pathToFileURL(path.join(ROOT, 'tests', 'w10-fixtures.mjs')).href);
  const nowMs = Date.now();
  const target = core.w08Sha256('w10-browser-target-' + nowMs).slice(0, 40);
  const stateDay = new Date(nowMs - 12 * 3600 * 1000).toISOString().slice(0, 10);
  const startMs = Date.parse(stateDay + 'T01:00:00.000Z');
  const cleanBuilt = F.buildW09State(core, { targetSha: target, startMs, baselineRuns: 3, day: stateDay });
  const localSummary = F.makeLocalSummary(core, {
    targetSha: target,
    startedAt: new Date(nowMs - 600000).toISOString(),
    finishedAt: new Date(nowMs - 60000).toISOString()
  });
  const cleanReport = core.w10EvaluateFromRawInputs({
    mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target,
    evaluatedAt: new Date(nowMs).toISOString(), localSummary, w09Input: cleanBuilt.report, waivers: null, previousReport: null
  }).report;
  assert.equal(cleanReport.decision, 'pass');
  const slowTests = F.defaultTests({ A: [F.rec('A-REF-01', 'passed', 2500), F.rec('A-REF-02', 'passed', 20), F.rec('A-REF-03', 'passed', 30), F.rec('A-REF-04', 'passed', 40), F.rec('A-REF-05', 'passed', 50)] });
  const slowBuilt = F.buildW09State(core, { targetSha: target, startMs, baselineRuns: 3, day: stateDay, targetTests: slowTests });
  const slowProbe = core.w10EvaluateFromRawInputs({
    mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target,
    evaluatedAt: new Date(nowMs).toISOString(), localSummary, w09Input: slowBuilt.report, waivers: null, previousReport: null
  }).report;
  const budgetFinding = slowProbe.findings.find((f) => f.ruleId === 'BUDGET-TEST-DURATION');
  assert.ok(budgetFinding);
  const waivers = F.makeWaivers(core, [{
    waiverId: 'WV-BROWSER-1', ruleId: 'BUDGET-TEST-DURATION', line: budgetFinding.line,
    targetAlias: budgetFinding.targetAlias, testAlias: budgetFinding.testAlias, scope: budgetFinding.scope,
    targetCommit: target,
    startAt: new Date(nowMs - 3600 * 1000).toISOString(),
    endAt: new Date(nowMs + 2 * 3600 * 1000).toISOString(),
    reason: '浏览器验收：已知耗时问题限时跟踪'
  }]);
  const cleanReportText = core.w09SerializeDailyReportJson(cleanBuilt.report);
  const slowReportText = core.w09SerializeDailyReportJson(slowBuilt.report);
  const localText = JSON.stringify(localSummary, null, 2) + '\n';
  const waiversText = JSON.stringify(waivers, null, 2) + '\n';
  const cleanW10Text = core.w10SerializeGateReportJson(cleanReport);
  const futurePreviousReport = core.w10EvaluateFromRawInputs({
    mode: 'merge', policy: core.w10DefaultPolicy(), targetSha: target,
    evaluatedAt: new Date(nowMs + 3600000).toISOString(),
    localSummary, w09Input: cleanBuilt.report, waivers: null, previousReport: null
  }).report;
  assert.equal(futurePreviousReport.decision, 'pass');
  const futurePreviousText = core.w10SerializeGateReportJson(futurePreviousReport);
  const makeFile = (name, text) => ({ name, mimeType: 'application/json', buffer: Buffer.from(text, 'utf8') });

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
    window.__w10CspViolations = [];
    document.addEventListener('securitypolicyviolation', (event) => {
      window.__w10CspViolations.push({ directive: event.violatedDirective || 'unknown' });
    });
    window.__w10NetworkAttempts = [];
    const note = (kind, target) => { try { window.__w10NetworkAttempts.push(kind + ':' + String(target || '')); } catch (e) { /* 忽略 */ } };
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

  await check('W10 入口紧凑可发现、既有入口保留、初始空态/浅色按钮/焦点/禁用与本地建议隔离', async () => {
    assert.equal(await page.locator('#w10Entry').isVisible(), true);
    assert.equal(await page.locator('#w10OpenTopBtn').isVisible(), true);
    for (const id of ['#w07Entry', '#w08Entry', '#w09Entry', '#compareBanner']) assert.equal(await page.locator(id).isVisible(), true, id + ' must remain visible');
    assert.equal(await page.locator('#w10Entry').evaluate((el) => el.getBoundingClientRect().height) < 150, true, 'W10 入口应紧凑');
    assert.match(await textOf('#w10EntrySummary'), /尚未评估门禁/);
    const topStyle = await readButtonComputedStyle('#w10OpenTopBtn');
    assert.equal(topStyle.color, 'rgb(245, 239, 225)');
    await page.locator('#w10OpenBtn').click();
    await page.waitForSelector('#w10Panel:not([hidden])');
    assert.equal(await page.locator('#w10Entry').isHidden(), true);
    assert.equal(await page.locator('#w10OpenTopBtn').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#w10OpenBtn').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#w10ExportJsonBtn').isDisabled(), true);
    assert.equal(await page.locator('#w10ExportMdBtn').isDisabled(), true);
    assert.match(await textOf('#w10DecisionChip'), /尚未评估/);
    assert.match(await innerTextOf('#w10AdviceNote'), /绝不授予合并/);
    assert.match(await innerTextOf('#w10AdviceNote'), /不可豁免/);
    assert.match(await innerTextOf('#w10FindingList'), /尚未生成/);
    assert.match(await innerTextOf('#w10WaiverAudit'), /尚未评估/);
    assert.match(await innerTextOf('#w10EvidenceList'), /尚未载入证据/);
    assert.equal(await page.locator('#w10DemoBanner').isHidden(), true);
    await assertLightButtonStates('#w10SampleBtn');
    await page.locator('#w10SampleBtn').focus();
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w10FindingList .w10-finding-row').count()) > 3);
    assert.equal(await page.locator('#w10DemoBanner').isVisible(), true);
  });

  await check('W10 合成演示样例：决策/评分/风险/筛选/详情/豁免审计/跨报告/证据定位与模式策略切换', async () => {
    assert.match(await innerTextOf('#w10DemoBanner'), /合成演示.*非真实证据.*永不 exit 0/);
    const decisionText = await textOf('#w10DecisionChip');
    assert.match(decisionText, /阻断|证据不足|警告/);
    assert.equal(/决策：通过/.test(decisionText), false, 'demo must not be pass');
    assert.equal(await page.locator('#w10DecisionChip').getAttribute('data-decision') !== 'pass', true);
    assert.match(await textOf('#w10ScoreChip'), /评分：0 \/ 100 · F/);
    assert.match(await textOf('#w10SourceChip'), /合成演示\/非真实证据/);
    assert.match(await innerTextOf('#w10DecisionChip'), /退出码 20|退出码 30|退出码 10/);
    const summary = await innerTextOf('#w10SummaryStrip');
    assert.match(summary, /阻断\s*\d+/);
    assert.match(summary, /证据不足\s*\d+/);
    assert.match(summary, /评分\s*0/);
    assert.match(summary, /等级\s*F/);
    assert.match(summary, /持续\s*\d+/);
    const risk = await innerTextOf('#w10RiskSummary');
    assert.match(risk, /评分构成/);
    assert.match(risk, /A · 阻断/);
    assert.match(risk, /V · 已知缺口/);
    assert.match(risk, /本地四组状态/);
    assert.match(risk, /不代表整线或全项目/);
    const totalRows = await page.locator('#w10FindingList .w10-finding-row').count();
    assert.equal(totalRows >= 10, true, 'sample should demonstrate multiple findings');
    assert.equal(await page.locator('#w10FindingList .w10-finding-row[data-finding-id]').first().getAttribute('data-finding-id').then((v) => /^W10-[0-9A-F]{8}$/.test(v)), true);
    // 筛选：线/严重度/类别/关键词/重置
    await page.locator('#w10LineFilter').selectOption('A');
    await waitFor(async () => (await page.locator('#w10FilterMeta').innerText()).includes('显示'));
    assert.equal((await page.locator('#w10FindingList .w10-finding-row').count()) <= totalRows, true);
    await page.locator('#w10SeverityFilter').selectOption('blocker');
    await page.locator('#w10QueryInput').fill('W09-REAL-FAILURE');
    await waitFor(async () => (await page.locator('#w10FindingList .w10-finding-row').count()) >= 1);
    assert.match(await innerTextOf('#w10FindingList'), /W09 真实测试失败/);
    await page.locator('#w10ResetFilters').click();
    await waitFor(async () => (await page.locator('#w10FindingList .w10-finding-row').count()) === totalRows);
    // 详情与证据定位
    await page.locator('#w10FindingList .w10-finding-row button[data-w10-action="select-finding"]').first().click();
    await waitFor(async () => await page.locator('#w10FindingDetail').isVisible());
    const detail = await innerTextOf('#w10FindingDetail');
    assert.match(detail, /发现详情/);
    assert.match(detail, /稳定编号/);
    assert.match(detail, /严重度/);
    assert.match(detail, /处置/);
    assert.match(detail, /复核建议/);
    assert.match(detail, /证据定位/);
    await page.locator('#w10FindingDetail button[data-w10-action="close-detail"]').click();
    await waitFor(async () => await page.locator('#w10FindingDetail').isHidden());
    // 豁免审计：应用/即将到期/过期/无效与本地声明说明
    const waiver = await innerTextOf('#w10WaiverAudit');
    assert.match(waiver, /声明 \d+/);
    assert.match(waiver, /WV-DEMO-ACTIVE/);
    assert.match(waiver, /WV-DEMO-EXPIRED/);
    assert.match(waiver, /WV-DEMO-OVERREACH/);
    assert.match(waiver, /已过期|过期/);
    assert.match(waiver, /无效/);
    assert.match(waiver, /到期剩余/);
    assert.match(await innerTextOf('#w10WaiverNote'), /不代表真正审批/);
    // 跨报告复核
    const continuity = await innerTextOf('#w10Continuity');
    assert.match(continuity, /新增\s*\d+/);
    assert.match(continuity, /持续\s*\d+/);
    assert.match(continuity, /策略变化：否/);
    assert.match(continuity, /同目标\/同策略\/同对象/);
    assert.match(continuity, /时间更新|晚于上次报告评估时刻/);
    assert.match(continuity, /旧证据重放/);
    assert.match(continuity, /关键缺测/);
    assert.match(continuity, /合成\/演示报告/);
    assert.match(continuity, /仅豁免/);
    assert.match(continuity, /不伪造修复或复发/);
    // 证据定位/策略边界/已知缺口
    const evidence = await innerTextOf('#w10EvidenceList');
    assert.match(evidence, /本地项目检查（四组声明完整度）/);
    assert.match(evidence, /W09 巡检证据（所选 UTC 日末快照，严格截止）/);
    assert.match(evidence, /合成演示=是/);
    assert.match(evidence, /小型白名单套件/);
    assert.match(evidence, /BUDGET-TEST-DURATION/);
    assert.match(evidence, /策略、预算与比较提交/);
    const boundary = await innerTextOf('#w10BoundaryNote');
    assert.match(boundary, /不计为失败/);
    assert.match(boundary, /V\/T\/D\/W/);
    assert.match(boundary, /不补零/);
    assert.match(await innerTextOf('#w10KnownGapsNote'), /V=T|V=/);
    // 模式/策略选择触发再评估：切换 merge，再切 strict 策略 -> policyChanged 为是
    await page.locator('#w10ModeSelect').selectOption('merge');
    await waitFor(async () => (await innerTextOf('#w10Meta')).includes('合并前评估'));
    assert.match(await innerTextOf('#w10Meta'), /mergeAuthority=not-granted/);
    await page.locator('#w10PolicySelect').selectOption('strict');
    await waitFor(async () => (await innerTextOf('#w10PolicySummary')).includes('w10-strict-local-gate'));
    const continuityStrict = await innerTextOf('#w10Continuity');
    assert.match(continuityStrict, /策略变化：是/);
    assert.match(continuityStrict, /policy-changed|目标或策略变化/);
    assert.equal(/决策：通过/.test(await textOf('#w10DecisionChip')), false);
    // 切回默认策略
    await page.locator('#w10PolicySelect').selectOption('default');
    await waitFor(async () => (await innerTextOf('#w10PolicySummary')).includes('w10-default-local-gate'));
    const panelText = await innerTextOf('#w10Panel');
    for (const raw of ['/Volumes/', '/Users/', 'SYN-A-01', 'A-W09-SYNTH']) assert.equal(panelText.includes(raw), false, 'panel leaked ' + raw);
    await screenshot('desktop-w10-gate.png');
  });

  await check('W10 真实形状受控证据：导入/评估/豁免/跨报告/导出 Markdown+JSON 与回读校验/篡改拒绝', async () => {
    await page.locator('#w10ClearBtn').click();
    await waitFor(async () => (await page.locator('#w10DecisionChip').innerText()).includes('尚未评估'));
    await page.locator('#w10ModeSelect').selectOption('merge');
    await page.locator('#w10TargetInput').fill(target);
    await page.locator('#w10FileInput').setInputFiles([makeFile('local-summary.json', localText), makeFile('w09-clean-report.json', cleanReportText)]);
    await waitFor(async () => (await page.locator('#w10DecisionChip').getAttribute('data-decision')) === 'pass');
    assert.match(await textOf('#w10DecisionChip'), /决策：通过/);
    assert.match(await textOf('#w10DecisionChip'), /退出码 0/);
    assert.match(await textOf('#w10ScoreChip'), /评分：100 \/ 100 · A/);
    assert.match(await innerTextOf('#w10Meta'), /评估时刻（UTC）/);
    assert.match(await innerTextOf('#w10Meta'), /mergeAuthority=not-granted/);
    assert.equal(await page.locator('#w10DemoBanner').isHidden(), true);
    const evidenceTextPass = await innerTextOf('#w10EvidenceList');
    assert.match(evidenceTextPass, /W09 巡检证据/);
    assert.match(evidenceTextPass, /新鲜度（最新有效目标主巡检实际执行时间）/);
    assert.match(evidenceTextPass, /latest-valid-target-main-initial-run/);
    assert.match(evidenceTextPass, /固定基线\/历史参照轮次 3（仅参考，不计入当前缺证\/预算\/时效\/目标通过）/);
    assert.match(evidenceTextPass, /合法参考轮次：/);
    const ageMatch = evidenceTextPass.match(/年龄 ([0-9.]+) h/);
    assert.ok(ageMatch, 'UI 应展示非负新鲜度年龄');
    assert.equal(Number(ageMatch[1]) >= 0, true);
    assert.equal(await page.locator('#w10ExportJsonBtn').isDisabled(), false);
    assert.equal(await page.locator('#w10ExportMdBtn').isDisabled(), false);
    // 导出 JSON/Markdown（保存为固定脱敏文件名）
    const jsonDl = await downloadContent('#w10ExportJsonBtn', 'w10-gate-report.redacted.json');
    assert.equal(jsonDl.suggestedFilename, 'w10-gate-report.redacted.json');
    const parsedExport = core.parseW10GateReportText(jsonDl.content);
    assert.equal(parsedExport.ok, true, JSON.stringify(parsedExport.errors || []));
    assert.equal(parsedExport.report.decision, 'pass');
    assert.equal(parsedExport.report.mergeAuthority, 'not-granted');
    assert.equal(parsedExport.report.evidenceLedger.w09.freshnessBasis, 'latest-valid-target-main-initial-run');
    assert.equal(parsedExport.report.evidenceLedger.w09.referenceRuns.length, 3);
    assert.equal(parsedExport.report.evidenceLedger.w09.validTargetInitialRuns.length, 1);
    assert.equal(parsedExport.report.evidenceLedger.w09.freshnessAgeMs >= 0, true);
    assert.equal(jsonDl.content.includes('/Volumes/'), false);
    assert.equal(jsonDl.content.includes('A-REF-01'), false);
    const mdDl = await downloadContent('#w10ExportMdBtn', 'w10-gate-report.redacted.md');
    assert.equal(mdDl.suggestedFilename, 'w10-gate-report.redacted.md');
    assert.match(mdDl.content, /W10 工程质量门禁与自动化决策报告/);
    assert.match(mdDl.content, /决策：\*\*通过/);
    assert.match(mdDl.content, /V\/T\/D\/W/);
    assert.match(mdDl.content, /新鲜度（按最新有效目标主巡检实际执行时间）/);
    assert.match(mdDl.content, /合法参考轮次/);
    assert.equal(mdDl.content.includes('/Volumes/'), false);
    assert.equal(mdDl.content.includes('A-REF-01'), false);
    // 报告回读：清空后导入导出的 JSON，确定性再导出相同
    await page.locator('#w10ClearBtn').click();
    await waitFor(async () => (await page.locator('#w10DecisionChip').innerText()).includes('尚未评估'));
    await page.locator('#w10FileInput').setInputFiles([makeFile('w10-gate-report.redacted.json', jsonDl.content)]);
    await waitFor(async () => /回读/.test(await textOf('#w10Status')));
    assert.match(await textOf('#w10DecisionChip'), /决策：通过/);
    assert.match(await textOf('#w10ScoreChip'), /100 \/ 100 · A/);
    const jsonAgain = await downloadContent('#w10ExportJsonBtn', null);
    assert.equal(jsonAgain.content, jsonDl.content);
    // 篡改报告：修改分数/决策 -> 拒绝并保持当前通过报告
    const tampered = JSON.parse(jsonDl.content);
    tampered.decision = 'blocked';
    tampered.exitCode = 20;
    await page.locator('#w10FileInput').setInputFiles([makeFile('tampered-w10.json', JSON.stringify(tampered))]);
    await waitFor(async () => await page.locator('#w10Alert').isVisible());
    assert.match(await innerTextOf('#w10Alert'), /导入失败/);
    assert.equal((await innerTextOf('#w10Alert')).includes('tampered-w10.json'), false);
    assert.match(await textOf('#w10DecisionChip'), /决策：通过/);
    // 慢预算证据 + 豁免（即将到期）+ 上次干净报告 -> 阻断->豁免警告->跨报告新增/持续
    await page.locator('#w10ClearBtn').click();
    await waitFor(async () => (await page.locator('#w10DecisionChip').innerText()).includes('尚未评估'));
    await page.locator('#w10ModeSelect').selectOption('merge');
    await page.locator('#w10TargetInput').fill(target);
    await page.locator('#w10FileInput').setInputFiles([makeFile('local-summary.json', localText), makeFile('w09-slow-report.json', slowReportText)]);
    await waitFor(async () => (await page.locator('#w10DecisionChip').getAttribute('data-decision')) === 'blocked');
    assert.match(await innerTextOf('#w10FindingList'), /超过预算/);
    assert.match(await textOf('#w10ScoreChip'), /评分：0 \/ 100 · F/);
    await page.locator('#w10FileInput').setInputFiles([makeFile('waivers.json', waiversText)]);
    await waitFor(async () => (await page.locator('#w10DecisionChip').getAttribute('data-decision')) === 'warn');
    assert.match(await textOf('#w10DecisionChip'), /决策：警告/);
    assert.match(await textOf('#w10DecisionChip'), /退出码 10/);
    const waivedRows = await innerTextOf('#w10FindingList');
    assert.match(waivedRows, /限时豁免：WV-BROWSER-1/);
    assert.match(waivedRows, /仅将有效严重度降为警告/);
    const waiverText = await innerTextOf('#w10WaiverAudit');
    assert.match(waiverText, /已生效应用/);
    assert.match(waiverText, /到期剩余/);
    const summary2 = await innerTextOf('#w10SummaryStrip');
    assert.match(summary2, /已豁免\s*1/);
    // 导入上次干净报告 -> 跨报告新增
    await page.locator('#w10PreviousInput').setInputFiles([makeFile('w10-previous-clean.json', cleanW10Text)]);
    await waitFor(async () => /新增\s*[1-9]/.test(await innerTextOf('#w10Continuity')));
    const cont = await innerTextOf('#w10Continuity');
    assert.match(cont, /新增/);
    assert.match(cont, /上次报告指纹/);
    assert.match(cont, /豁免不改变事实/);
    // 策略选择显示自定义选项默认禁用，当前默认仍可用
    const customDisabled = await page.locator('#w10PolicySelect option[value="custom"]').isDisabled();
    assert.equal(customDisabled, true);
  });

  await check('W10 导入安全拒绝/状态保持、窄屏无溢出、键盘筛选重置、零网络/存储/CSP 与截图报告证据', async () => {
    // 导入非法 JSON/未知格式/超限/注入内容 -> 拒绝保持当前报告
    const beforeDecision = await textOf('#w10DecisionChip');
    for (const bad of [
      { name: 'bad.json', text: '{bad json' },
      { name: 'unknown.json', text: JSON.stringify({ hello: 'SENTINEL_UNKNOWN', __proto__: { polluted: true } }) },
      { name: 'too-big.json', text: 'x'.repeat(core.W10_MAX_REPORT_BYTES + 10) }
    ]) {
      await page.locator('#w10FileInput').setInputFiles([makeFile(bad.name, bad.text)]);
      await waitFor(async () => await page.locator('#w10Alert').isVisible());
      const alertText = await innerTextOf('#w10Alert');
      assert.match(alertText, /导入失败/);
      assert.equal(alertText.includes('SENTINEL_UNKNOWN'), false);
      assert.equal(alertText.includes('bad.json'), false);
      assert.equal(await textOf('#w10DecisionChip'), beforeDecision);
    }
    // 篡改内嵌归一化输入并保持指纹旧值 -> 拒绝
    const reportNow = JSON.parse((await downloadContent('#w10ExportJsonBtn', null)).content);
    reportNow.inputs.localSummary.suites = [];
    await page.locator('#w10FileInput').setInputFiles([makeFile('tampered-input.json', JSON.stringify(reportNow))]);
    await waitFor(async () => await page.locator('#w10Alert').isVisible());
    assert.match(await innerTextOf('#w10Alert'), /导入失败/);
    await page.locator('#w10AlertDismiss').click();
    await waitFor(async () => await page.locator('#w10Alert').isHidden());
    // 禁止未来上次报告/时间倒流：保留当前有效报告与输入，脱敏提示且不回显文件名/路径
    const beforeFuturePrev = await textOf('#w10DecisionChip');
    await page.locator('#w10PreviousInput').setInputFiles([makeFile('future-previous.json', futurePreviousText)]);
    await waitFor(async () => await page.locator('#w10Alert').isVisible());
    const futureAlertText = await innerTextOf('#w10Alert');
    assert.match(futureAlertText, /时间链|未来报告|时间倒流/);
    assert.equal(futureAlertText.includes('future-previous.json'), false);
    assert.equal(futureAlertText.includes(target), false);
    assert.equal(await textOf('#w10DecisionChip'), beforeFuturePrev);
    await page.locator('#w10AlertDismiss').click();
    await waitFor(async () => await page.locator('#w10Alert').isHidden());
    // 键盘筛选/重置
    await page.locator('#w10QueryInput').fill('不存在关键词');
    await waitFor(async () => /显示 0 \//.test(await innerTextOf('#w10FilterMeta')));
    assert.match(await innerTextOf('#w10FindingList'), /没有匹配发现/);
    await page.locator('#w10ResetFilters').focus();
    await page.keyboard.press('Space');
    await waitFor(async () => !/显示 0 \//.test(await innerTextOf('#w10FilterMeta')));
    assert.equal(await page.locator('#w10QueryInput').inputValue(), '');
    // 窄屏 390px 无横向溢出
    await page.setViewportSize({ width: 390, height: 844 });
    await delay(120);
    const narrowMetrics = await page.evaluate(() => ({
      docScrollWidth: document.documentElement.scrollWidth,
      innerWidth: window.innerWidth,
      panelScrollWidth: document.querySelector('#w10Panel').scrollWidth,
      panelClientWidth: document.querySelector('#w10Panel').clientWidth
    }));
    assert.equal(narrowMetrics.docScrollWidth <= narrowMetrics.innerWidth + 1, true, JSON.stringify(narrowMetrics));
    assert.equal(narrowMetrics.panelScrollWidth <= narrowMetrics.panelClientWidth + 1, true, JSON.stringify(narrowMetrics));
    await screenshot('narrow-w10-gate.png');
    await page.setViewportSize({ width: 1440, height: 1000 });
    // 最终环境与安全汇总
    finalStorage = await page.evaluate(() => ({
      local: window.localStorage ? window.localStorage.length : 0,
      session: window.sessionStorage ? window.sessionStorage.length : 0
    }));
    finalCspViolations = await page.evaluate(() => window.__w10CspViolations || []);
    finalNetworkAttempts = await page.evaluate(() => window.__w10NetworkAttempts || []);
    assert.equal(finalStorage.local, 0);
    assert.equal(finalStorage.session, 0);
    assert.deepEqual(finalCspViolations, []);
    assert.deepEqual(finalNetworkAttempts, []);
    assert.deepEqual(NETWORK_ATTEMPTS, []);
    assert.deepEqual(FAILED_FILE_REQUESTS, []);
    assert.equal(PAGE_ERRORS.length, 0, PAGE_ERRORS.join('; '));
    assert.equal(CONSOLE_MESSAGES.filter((m) => m.type === 'error').length, 0, JSON.stringify(CONSOLE_MESSAGES));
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
    assert.equal(DOWNLOADS.every((item) => /^w10-gate-report\.redacted\.(md|json)$/.test(item.suggestedFilename)), true);
    assert.equal(DOWNLOADS.some((item) => item.suggestedFilename === 'w10-gate-report.redacted.json'), true);
    assert.equal(DOWNLOADS.some((item) => item.suggestedFilename === 'w10-gate-report.redacted.md'), true);
    assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), ['desktop-w10-gate.png', 'narrow-w10-gate.png']);
    assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, 'w10-gate-report.redacted.json')), true);
    assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, 'w10-gate-report.redacted.md')), true);
    assert.ok(fs.statSync(path.join(EVIDENCE_DIR, 'w10-gate-report.redacted.json')).size <= core.W10_MAX_REPORT_BYTES);
  });

  finalReport();
  try { if (context) await context.close(); } catch (error) { /* 忽略 */ }
  try { if (browser) await browser.close(); } catch (error) { /* 忽略 */ }
  process.exitCode = 0;
}

function finalReport() {
  const report = {
    format: 'u-aetheria-w10-browser-acceptance-report',
    formatVersion: '1.0',
    generatedAt: new Date().toISOString(),
    passed: CHECKS.filter((c) => c.ok).length,
    total: CHECKS.length,
    checks: CHECKS,
    screenshots: SCREENSHOTS,
    downloads: DOWNLOADS,
    requests: Array.from(new Set(REQUESTS.map(normalizeUrl))),
    networkAttempts: NETWORK_ATTEMPTS,
    cspViolations: finalCspViolations,
    storage: finalStorage,
    consoleMessages: CONSOLE_MESSAGES,
    pageErrors: PAGE_ERRORS
  };
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'w10-browser-report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log('\nW10 浏览器报告：evidence/w10-browser-report.json');
  console.log('W10 通过检查：' + report.passed + ' / ' + report.total + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
}

main().catch(async (error) => {
  fatalError = error;
  try {
    if (page) {
      await page.screenshot({ path: path.join(EVIDENCE_DIR, 'w10-browser-failure.png'), fullPage: true });
    }
  } catch (inner) { /* 忽略失败截图 */ }
  try {
    fs.writeFileSync(path.join(EVIDENCE_DIR, 'w10-browser-report.json'), JSON.stringify({
      format: 'u-aetheria-w10-browser-acceptance-report', formatVersion: '1.0', generatedAt: new Date().toISOString(),
      passed: CHECKS.filter((c) => c.ok).length, total: CHECKS.length + 1,
      checks: CHECKS.concat([{ name: lastStage, ok: false, error: fatalError && fatalError.message ? fatalError.message : String(fatalError) }]),
      screenshots: SCREENSHOTS, downloads: DOWNLOADS
    }, null, 2) + '\n');
  } catch (inner) { /* 忽略 */ }
  if (browser) { try { await browser.close(); } catch (inner) { /* 忽略 */ } }
  console.error('W10 浏览器验收失败：' + (fatalError && fatalError.stack ? fatalError.stack : fatalError));
  process.exit(1);
});
