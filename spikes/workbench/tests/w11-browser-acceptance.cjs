#!/usr/bin/env node
'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const vm = require('node:vm');
const { pathToFileURL } = require('node:url');
const { spawnSync, execFileSync } = require('node:child_process');

let chromium;
try {
  ({ chromium } = require('playwright'));
} catch (error) {
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w11-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const REPO = path.resolve(ROOT, '..', '..');
const EVIDENCE_DIR = path.resolve(process.env.W11_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const CLI = path.join(ROOT, 'tools', 'w11-pipeline.mjs');
const STAMP = String(process.pid) + '-' + Date.now().toString(36);
const INPUT_DIR = path.join(EVIDENCE_DIR, '.w11-browser-inputs-' + STAMP);
const OUT_A = path.join(EVIDENCE_DIR, 'w11-browser-real-a-' + STAMP);
const OUT_B = path.join(EVIDENCE_DIR, 'w11-browser-real-b-' + STAMP);
const FIXED_EXPORTS = [
  'desktop-w11-pipeline.png', 'narrow-w11-pipeline.png', 'w11-browser-report.json',
  'w11-receipt.redacted.json', 'w11-receipt.redacted.md',
  'w11-delivery-checklist.json', 'w11-delivery-checklist.md',
  'w11-comparison.redacted.json', 'w11-comparison.redacted.md'
];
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
let loadedCore = null;
let loadedW11 = null;

fs.mkdirSync(EVIDENCE_DIR, { recursive: true });
for (const name of FIXED_EXPORTS) {
  try { fs.rmSync(path.join(EVIDENCE_DIR, name), { force: true }); } catch (error) { /* 自有证据清理 */ }
}

function sha256(text) { return crypto.createHash('sha256').update(String(text), 'utf8').digest('hex'); }
function actualHead() {
  const out = execFileSync('/usr/bin/git', ['-C', REPO, 'rev-parse', 'HEAD'], { encoding: 'utf8' }).trim();
  assert.match(out, /^[0-9a-f]{40}$/);
  return out;
}
function actualDirty() {
  const out = execFileSync('/usr/bin/git', ['-C', REPO, 'status', '--porcelain', '--untracked-files=normal'], { encoding: 'utf8' });
  return out.trim().length > 0;
}
function loadW11InVm() {
  const ctx = { TextEncoder, TextDecoder, console, Date, JSON, Math, Number, Object, Array, String, Boolean, RegExp, Error, TypeError, Set, Map, URL, URLSearchParams };
  vm.createContext(ctx);
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'assets', 'workbench-core.js'), 'utf8'), ctx);
  vm.runInContext(fs.readFileSync(path.join(ROOT, 'assets', 'w11-core.js'), 'utf8'), ctx);
  return { core: ctx.WorkbenchCore, w11: ctx.W11Core };
}
function writeFixture(name, content) {
  const p = path.join(INPUT_DIR, name);
  fs.writeFileSync(p, typeof content === 'string' ? content : JSON.stringify(content, null, 2) + '\n', { mode: 0o600 });
  return p;
}
const EXTERNAL_PARENT_ENV = 'W11_TEST_EXTERNAL_PARENT';
let externalParent = null;
let externalParentOwned = false;
function getExternalParent() {
  if (externalParent) return externalParent;
  const raw = process.env[EXTERNAL_PARENT_ENV] || process.env.W11_EXTERNAL_PARENT;
  if (raw) {
    assert.ok(path.isAbsolute(raw), EXTERNAL_PARENT_ENV + ' 必须是绝对路径');
    externalParent = fs.realpathSync(raw);
    assert.equal(fs.lstatSync(externalParent).isDirectory(), true);
    externalParentOwned = false;
    return externalParent;
  }
  externalParent = fs.mkdtempSync(path.join(fs.realpathSync('/tmp'), 'w11-browser-parent-'));
  fs.chmodSync(externalParent, 0o700);
  externalParentOwned = true;
  return externalParent;
}
function prepareRealReceipts() {
  fs.mkdirSync(INPUT_DIR, { recursive: true, mode: 0o700 });
  const head = actualHead();
  const dirty = actualDirty();
  const parent = getExternalParent();
  const plan = {
    format: 'u-aetheria-w11-pipeline-plan', formatVersion: '1.0',
    pipelineId: 'w11-browser-real-pipeline', rulesVersion: 'w11-rules/1', maxConcurrency: 1,
    tasks: [
      { id: 'local-checks', type: 'project-local-checks', dependsOn: [], timeoutMs: 60000, retries: 0, config: { source: 'auto' } },
      { id: 'archive', type: 'redacted-archive', dependsOn: ['local-checks'], timeoutMs: 30000, retries: 0, config: {} },
      { id: 'checklist', type: 'delivery-checklist', dependsOn: ['archive'], timeoutMs: 30000, retries: 0, config: {} }
    ]
  };
  const planPath = writeFixture('plan.json', plan);
  // 第一份：真实执行 scripts/local_checks.py synthetic（仅 synthetic 组，真实部分 suite 证据，不冒充四组）
  const runA = spawnSync(process.execPath, [CLI, 'run', '--config', planPath, '--artifact-parent', parent, '--out-dir', 'evidence/' + path.basename(OUT_A), '--progress', 'none'], { cwd: ROOT, encoding: 'utf8', timeout: 90000 });
  assert.equal(runA.signal, null);
  assert.equal([20, 30].includes(runA.status), true, 'unexpected W11 CLI status ' + runA.status + ' ' + runA.stderr);
  assert.equal(fs.existsSync(path.join(OUT_A, 'w11-receipt.redacted.json')), true);
  const receiptA = JSON.parse(fs.readFileSync(path.join(OUT_A, 'w11-receipt.redacted.json'), 'utf8'));
  const localA = receiptA.tasks.find((t) => t.type === 'project-local-checks');
  const summaryRef = localA.evidenceRefs.find((r) => r.kind === 'local-summary');
  assert.ok(summaryRef, 'real synthetic summary ref required');
  const summaryPath = path.join(OUT_A, summaryRef.ref);
  // 第二份：显式导入同一份真实 synthetic 原件的 summary（仍为真实部分 suite，不伪造四组）
  const runB = spawnSync(process.execPath, [CLI, 'run', '--config', planPath, '--local-summary', summaryPath, '--out-dir', 'evidence/' + path.basename(OUT_B), '--progress', 'none'], { cwd: ROOT, encoding: 'utf8', timeout: 30000 });
  assert.equal(runB.signal, null);
  assert.equal([20, 30].includes(runB.status), true, 'unexpected W11 CLI status ' + runB.status + ' ' + runB.stderr);
  assert.equal(fs.existsSync(path.join(OUT_B, 'w11-receipt.redacted.json')), true);
  const receiptB = JSON.parse(fs.readFileSync(path.join(OUT_B, 'w11-receipt.redacted.json'), 'utf8'));
  const localB = receiptB.tasks.find((t) => t.type === 'project-local-checks');
  assert.equal(localB.source, 'imported');
  assert.equal(localB.outputs.scope, 'partial');
  assert.equal(localB.outputs.imported, true);
  assert.notEqual(receiptB.decision, 'pass');
  return {
    head: head, dirty: dirty,
    firstPath: path.join(OUT_A, 'w11-receipt.redacted.json'),
    secondPath: path.join(OUT_B, 'w11-receipt.redacted.json'),
    localStatus: localB.status
  };
}
function cleanupOwnDir(dirPath, prefix, parentDir) {
  if (typeof dirPath !== 'string') return;
  const resolved = path.resolve(dirPath);
  if (path.dirname(resolved) !== path.resolve(parentDir || EVIDENCE_DIR)) return;
  if (!path.basename(resolved).startsWith(prefix)) return;
  if (!fs.existsSync(resolved)) return;
  const st = fs.lstatSync(resolved);
  if (st.isSymbolicLink()) return;
  try { fs.rmSync(resolved, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
}
function cleanupTempDirs() {
  cleanupOwnDir(INPUT_DIR, '.w11-browser-inputs-');
  cleanupOwnDir(OUT_A, 'w11-browser-real-a-');
  cleanupOwnDir(OUT_B, 'w11-browser-real-b-');
  if (externalParentOwned && externalParent) {
    const base = path.basename(externalParent);
    if (base.startsWith('w11-browser-parent-')) cleanupOwnDir(externalParent, 'w11-browser-parent-', fs.realpathSync('/tmp'));
  }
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
async function screenshot(name) {
  const file = path.join(EVIDENCE_DIR, name);
  await page.screenshot({ path: file, fullPage: true });
  SCREENSHOTS.push({ file: name, width: await page.evaluate(() => window.innerWidth), height: await page.evaluate(() => document.documentElement.scrollHeight) });
}
async function exportAndSave(selector, filename) {
  const [download] = await Promise.all([
    page.waitForEvent('download'),
    page.locator(selector).click()
  ]);
  assert.equal(download.suggestedFilename(), filename);
  const target = path.join(EVIDENCE_DIR, filename);
  await download.saveAs(target);
  return fs.readFileSync(target, 'utf8');
}

async function main() {
  loadedCore = loadW11InVm();
  loadedW11 = loadedCore.w11;
  const real = prepareRealReceipts();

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
    window.__w11CspViolations = [];
    document.addEventListener('securitypolicyviolation', (event) => {
      window.__w11CspViolations.push({ directive: event.violatedDirective || 'unknown' });
    });
    window.__w11NetworkAttempts = [];
    const note = (kind, target) => { try { window.__w11NetworkAttempts.push(kind + ':' + String(target || '')); } catch (e) { /* 忽略 */ } };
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

  await check('W11 入口紧凑可发现、旧入口保留、初始空态与显式导入边界', async () => {
    assert.equal(await page.locator('#w11Entry').isVisible(), true);
    assert.equal(await page.locator('#w11OpenTopBtn').isVisible(), true);
    for (const id of ['#w07Entry', '#w08Entry', '#w09Entry', '#w10Entry', '#compareBanner']) assert.equal(await page.locator(id).isVisible(), true, id + ' must remain visible');
    assert.equal(await page.locator('#w11Entry').evaluate((el) => el.getBoundingClientRect().height) < 150, true, 'W11 入口应紧凑');
    assert.match(await textOf('#w11EntrySummary'), /尚未载入流水线回执/);
    assert.equal(await page.locator('script[src="assets/w11-core.js"]').count(), 1);
    await page.locator('#w11OpenBtn').click();
    await page.waitForSelector('#w11Panel:not([hidden])');
    assert.equal(await page.locator('#w11Entry').isHidden(), true);
    assert.equal(await page.locator('#w11OpenTopBtn').getAttribute('aria-expanded'), 'true');
    assert.equal(await page.locator('#w11OpenBtn').getAttribute('aria-expanded'), 'true');
    assert.match(await textOf('#w11Status'), /尚未载入流水线回执/);
    assert.match(await textOf('#w11DecisionChip'), /尚未载入/);
    assert.equal(await page.locator('#w11DemoBanner').isHidden(), true);
    for (const sel of ['#w11ExportReceiptJsonBtn', '#w11ExportReceiptMdBtn', '#w11ExportChecklistJsonBtn', '#w11ExportChecklistMdBtn', '#w11ExportCompareJsonBtn', '#w11ExportCompareMdBtn']) {
      assert.equal(await page.locator(sel).isDisabled(), true, sel + ' should start disabled');
    }
    assert.match(await innerTextOf('#w11ScopeSummary'), /不启动服务.*不自动执行/);
    assert.match(await innerTextOf('#w11BoundaryNote'), /不是合并权限/);
  });

  await check('合成演示：永不真实通过/可交付、阶段时间线筛选、W09/W10 证据追溯与历史对比', async () => {
    await page.locator('#w11SampleBtn').click();
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 5);
    assert.equal(await page.locator('#w11DemoBanner').isVisible(), true);
    assert.match(await innerTextOf('#w11DemoBanner'), /合成演示.*非真实/);
    const decision = await textOf('#w11DecisionChip');
    assert.match(decision, /结论：阻断|结论：证据不足|结论：警告/);
    assert.equal(/结论：通过/.test(decision), false, 'demo must never be pass');
    assert.match(await textOf('#w11ReadbackChip'), /回读：通过/);
    assert.match(await textOf('#w11SourceChip'), /合成演示/);
    assert.match(await innerTextOf('#w11Meta'), /Git [0-9a-f]{40}/);
    assert.equal(await page.locator('#w11ExportReceiptJsonBtn').isDisabled(), false);
    assert.equal(await page.locator('#w11ExportChecklistJsonBtn').isDisabled(), false);
    assert.equal(await page.locator('#w11ExportCompareJsonBtn').isDisabled(), false);
    assert.equal(await page.locator('#w11CompareChip').textContent().then((t) => /可比/.test(t)), true);
    const summary = await innerTextOf('#w11SummaryStrip');
    assert.match(summary, /任务：5/);
    assert.match(summary, /可交付：否/);
    // 筛选：失败/阻断、缺证、警告、关键词
    await page.locator('#w11StatusFilter').selectOption('failed');
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 1);
    assert.match(await innerTextOf('#w11TaskList'), /gate/);
    await page.locator('#w11StatusFilter').selectOption('insufficient');
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 1);
    assert.match(await innerTextOf('#w11TaskList'), /local-checks/);
    await page.locator('#w11StatusFilter').selectOption('warning');
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 1);
    assert.match(await innerTextOf('#w11TaskList'), /patrol/);
    await page.locator('#w11ResetFilters').click();
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 5);
    await page.locator('#w11QueryInput').fill('patrol');
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 1);
    await page.locator('#w11ResetFilters').click();
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 5);
    // 详情：W10 门禁证据、W09 巡检证据、尝试日志摘录、证据引用
    await page.locator('#w11TaskList [data-task-id="gate"]').click();
    await page.waitForSelector('#w11TaskDetail:not([hidden])');
    let detail = await innerTextOf('#w11TaskDetail');
    assert.match(detail, /阶段详情 · gate/);
    assert.match(detail, /W10 门禁证据追溯/);
    assert.match(detail, /W10 门禁证据追溯/);
    assert.match(detail, /决策 blocked/);
    assert.match(detail, /脱敏证据引用/);
    assert.match(detail, /合成演示日志摘录/);
    await page.locator('#w11TaskList [data-task-id="patrol"]').click();
    detail = await innerTextOf('#w11TaskDetail');
    assert.match(detail, /W09 巡检证据追溯/);
    assert.match(detail, /当日异常复验/);
    await page.locator('#w11TaskList [data-task-id="local-checks"]').click();
    detail = await innerTextOf('#w11TaskDetail');
    assert.match(detail, /本地检查摘要证据追溯/);
    assert.match(detail, /不能冒充全项目齐备|仅覆盖部分|部分检查范围/);
    await page.locator('#w11TaskDetail [data-w11-action="close-detail"]').click();
    await waitFor(async () => await page.locator('#w11TaskDetail').isHidden());
    // 历史对比
    const compText = await innerTextOf('#w11CompareSummary');
    assert.match(compText, /恢复 0/);
    assert.match(compText, /改善 0/);
    assert.match(compText, /退化 1/);
    assert.match(compText, /持续失败 1/);
    assert.match(compText, /不可比 1/);
    const compList = await innerTextOf('#w11CompareList');
    assert.match(compList, /legacy-check/);
    assert.match(compList, /新增发现|恢复发现|持续发现/);
    // 事件进度与清单
    assert.match(await textOf('#w11EventsChip'), /机器可读进度事件（\d+）/);
    assert.match(await innerTextOf('#w11ChecklistList'), /交付检查清单|四组项目本地检查/);
    assert.match(await innerTextOf('#w11ChecklistMeta'), /可交付=否/);
    await screenshot('desktop-w11-pipeline.png');
  });

  await check('清除后显式导入两份真实 W11 回执：回读、筛选、详情与同计划历史对比', async () => {
    await page.locator('#w11ClearBtn').click();
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 0);
    assert.equal(await page.locator('#w11DemoBanner').isHidden(), true);
    await page.locator('#w11FileInput').setInputFiles([real.firstPath, real.secondPath]);
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 3);
    assert.equal(await page.locator('#w11Alert').isHidden(), true);
    assert.equal(await page.locator('#w11DemoBanner').isHidden(), true);
    assert.match(await textOf('#w11SourceChip'), /显式本地回执/);
    assert.match(await textOf('#w11ReadbackChip'), /回读：通过/);
    const decision = await textOf('#w11DecisionChip');
    assert.equal(/结论：通过/.test(decision), false, 'dirty/missing-W09 real receipt must not be green');
    assert.match(decision, /阻断|证据不足|警告/);
    assert.match(await innerTextOf('#w11Meta'), new RegExp('Git ' + real.head));
    assert.equal(await page.locator('#w11TaskDetail').isHidden(), true);
    // 当前为第二份（真实 synthetic 部分 suite 导入）：local-checks 证据不足或失败；详情显示真实导入来源与输出
    const filterValue = real.localStatus === 'check-failed' ? 'failed' : 'insufficient';
    await page.locator('#w11StatusFilter').selectOption(filterValue);
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 1);
    assert.match(await innerTextOf('#w11TaskList'), /local-checks/);
    await page.locator('#w11TaskList [data-task-id="local-checks"]').click();
    await page.waitForSelector('#w11TaskDetail:not([hidden])');
    const detail = await innerTextOf('#w11TaskDetail');
    assert.match(detail, /本地检查组失败|partial|missingSuites|部分|仅覆盖|缺少/);
    assert.match(detail, /来源 imported/);
    assert.match(detail, /脱敏证据引用/);
    await page.locator('#w11ResetFilters').click();
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 3);
    // 对比：上一份（真实 synthetic 执行）→ 当前（同一真实 synthetic 摘要显式导入），可比且不宣称修复
    assert.match(await textOf('#w11CompareChip'), /可比/);
    const compSummary = await innerTextOf('#w11CompareSummary');
    assert.match(compSummary, /可比：是/);
    assert.match(compSummary, /任务对比 3/);
    assert.match(compSummary, /恢复 0/);
    assert.match(compSummary, /改善 0/);
    assert.match(compSummary, /退化 0/);
    if (real.localStatus === 'check-failed') {
      assert.match(compSummary, /不变 2/);
      assert.match(compSummary, /持续失败 1/);
    } else {
      assert.match(compSummary, /不变 3/);
    }
    assert.equal(await page.locator('#w11ExportCompareJsonBtn').isDisabled(), false);
    assert.match(await innerTextOf('#w11InputsBox'), /local-summary/);
    assert.match(await innerTextOf('#w11InputsBox'), /[0-9a-f]{12}/);
  });

  await check('导出回执/清单/对比 JSON 与 Markdown 并从磁盘确定性回读校验', async () => {
    const receiptText = await exportAndSave('#w11ExportReceiptJsonBtn', 'w11-receipt.redacted.json');
    const checklistText = await exportAndSave('#w11ExportChecklistJsonBtn', 'w11-delivery-checklist.json');
    const compareText = await exportAndSave('#w11ExportCompareJsonBtn', 'w11-comparison.redacted.json');
    const receiptMd = await exportAndSave('#w11ExportReceiptMdBtn', 'w11-receipt.redacted.md');
    const checklistMd = await exportAndSave('#w11ExportChecklistMdBtn', 'w11-delivery-checklist.md');
    const compareMd = await exportAndSave('#w11ExportCompareMdBtn', 'w11-comparison.redacted.md');
    const parsedReceipt = loadedW11.w11ParseReceiptText(receiptText);
    assert.equal(parsedReceipt.ok, true, JSON.stringify(parsedReceipt.errors || parsedReceipt));
    assert.equal(parsedReceipt.receipt.syntheticDemo, false);
    assert.equal(parsedReceipt.receipt.runId, JSON.parse(fs.readFileSync(real.secondPath, 'utf8')).runId);
    assert.equal(parsedReceipt.receipt.decision !== 'pass', true);
    const exportedLocal = parsedReceipt.receipt.tasks.find((t) => t.type === 'project-local-checks');
    assert.equal(exportedLocal.outputs.scope, 'partial');
    assert.equal(exportedLocal.outputs.imported, true);
    const parsedChecklist = loadedW11.w11ValidateChecklist(JSON.parse(checklistText));
    assert.equal(parsedChecklist.ok, true);
    assert.equal(parsedChecklist.checklist.deliveryReady, false);
    const parsedCompare = loadedW11.w11ParseComparisonText(compareText);
    assert.equal(parsedCompare.ok, true);
    assert.equal(parsedCompare.comparison.comparable, true);
    assert.equal(parsedCompare.comparison.summary.recovered, 0);
    assert.match(receiptMd, /W11 自动化工程验证流水线执行回执/);
    assert.match(receiptMd, /仅本地建议，不是合并/);
    assert.match(checklistMd, /交付检查清单/);
    assert.match(compareMd, /W11 流水线历史对比/);
    for (const content of [receiptText, receiptMd, checklistText, checklistMd, compareText, compareMd]) {
      for (const needle of ['/Volumes/', '/Users/', '/private/tmp', '/var/folders', ROOT, REPO, 'http://', 'https://']) {
        assert.equal(content.includes(needle), false, 'export leaked ' + needle);
      }
    }
    assert.equal(receiptText.length <= loadedW11.W11_MAX_RECEIPT_BYTES, true);
    assert.equal(parsedReceipt.receipt.localAdviceOnly, true);
    assert.equal(parsedReceipt.receipt.mergeAuthority, 'not-granted');
    assert.match(await textOf('#w11ReadbackChip'), /回读：通过/);
  });

  await check('非法与篡改回执原子拒绝：告警脱敏且当前状态保持不变', async () => {
    const metaBefore = await textOf('#w11Meta');
    const readbackBefore = await textOf('#w11ReadbackChip');
    const rowCountBefore = await page.locator('#w11TaskList .w11-task-row').count();
    const tamperedObj = JSON.parse(fs.readFileSync(real.firstPath, 'utf8'));
    tamperedObj.notice = tamperedObj.notice + ' tampered';
    const tamperedPath = writeFixture('tampered-receipt.json', tamperedObj);
    await page.locator('#w11FileInput').setInputFiles(tamperedPath);
    await page.waitForSelector('#w11Alert:not([hidden])');
    assert.match(await textOf('#w11AlertText'), /导入失败/);
    assert.match(await textOf('#w11AlertText'), /当前流水线状态保持不变/);
    assert.equal((await textOf('#w11AlertText')).includes(tamperedPath), false);
    assert.equal(await textOf('#w11Meta'), metaBefore);
    assert.equal(await textOf('#w11ReadbackChip'), readbackBefore);
    assert.equal(await page.locator('#w11TaskList .w11-task-row').count(), rowCountBefore);
    await page.locator('#w11AlertDismiss').click();
    await waitFor(async () => await page.locator('#w11Alert').isHidden());
    const invalidPath = writeFixture('not-json.json', '{not valid json');
    await page.locator('#w11FileInput').setInputFiles(invalidPath);
    await page.waitForSelector('#w11Alert:not([hidden])');
    assert.match(await textOf('#w11AlertText'), /导入失败/);
    assert.equal(await textOf('#w11Meta'), metaBefore);
    assert.equal(await page.locator('#w11TaskList .w11-task-row').count(), rowCountBefore);
    await page.locator('#w11AlertDismiss').click();
    await waitFor(async () => await page.locator('#w11Alert').isHidden());
  });

  await check('窄屏 390px 无横向溢出、键盘筛选/详情/重置/焦点与窄屏截图', async () => {
    await page.setViewportSize({ width: 390, height: 844 });
    await waitFor(async () => await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1));
    const widths = await page.evaluate(() => ({
      scroll: document.documentElement.scrollWidth,
      inner: window.innerWidth,
      rows: Array.from(document.querySelectorAll('#w11TaskList .w11-task-row')).map((el) => el.getBoundingClientRect().width),
      panel: document.querySelector('#w11Panel').getBoundingClientRect().width
    }));
    assert.equal(widths.scroll <= widths.inner + 1, true, 'narrow overflow: ' + JSON.stringify(widths));
    assert.equal(widths.rows.every((w) => w <= widths.inner), true);
    assert.equal(widths.panel <= widths.inner, true);
    // 键盘：筛选、详情打开/关闭、重置、导出按钮可聚焦
    if (await page.locator('#w11TaskDetail').isVisible()) {
      await page.locator('#w11TaskDetail [data-w11-action="close-detail"]').click();
      await waitFor(async () => await page.locator('#w11TaskDetail').isHidden());
    }
    await page.locator('#w11StatusFilter').focus();
    await page.locator('#w11StatusFilter').selectOption(real.localStatus === 'check-failed' ? 'failed' : 'insufficient');
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 1);
    await page.locator('#w11TaskList .w11-task-row').focus();
    await page.keyboard.press('Enter');
    await page.waitForSelector('#w11TaskDetail:not([hidden])');
    assert.match(await innerTextOf('#w11TaskDetail'), /阶段详情/);
    const focusedAfterEnter = await page.evaluate(() => document.getElementById('w11TaskDetail') === document.activeElement);
    assert.equal(focusedAfterEnter, true);
    await page.keyboard.press('Escape');
    await waitFor(async () => await page.locator('#w11TaskDetail').isHidden());
    await page.locator('#w11ResetFilters').focus();
    await page.keyboard.press('Enter');
    await waitFor(async () => (await page.locator('#w11TaskList .w11-task-row').count()) === 3);
    await page.locator('#w11ExportReceiptJsonBtn').focus();
    assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id === 'w11ExportReceiptJsonBtn'), true);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), true);
    await screenshot('narrow-w11-pipeline.png');
  });

  await check('零外部请求/零存储/CSP/控制台干净、旧入口回归与固定证据落盘', async () => {
    await page.locator('#w11BackBtn').click();
    await waitFor(async () => await page.locator('#w11Panel').isHidden());
    for (const id of ['#w07Entry', '#w08Entry', '#w09Entry', '#w10Entry', '#w11Entry']) assert.equal(await page.locator(id).isVisible(), true, id + ' must be visible on workbench');
    assert.match(await textOf('#w11EntrySummary'), /结论：/);
    finalStorage = await page.evaluate(() => ({
      local: window.localStorage ? window.localStorage.length : 0,
      session: window.sessionStorage ? window.sessionStorage.length : 0
    }));
    finalCspViolations = await page.evaluate(() => window.__w11CspViolations || []);
    finalNetworkAttempts = await page.evaluate(() => window.__w11NetworkAttempts || []);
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
      'file://<workbench>/assets/w11-core.js', 'file://<workbench>/data/compare-runs.js',
      'file://<workbench>/assets/app.js'
    ]) {
      assert.equal(uniqueRequests.includes(expected), true, 'missing local resource ' + expected);
    }
    assert.equal(uniqueRequests.every((url) => url.startsWith('file://') || url.startsWith('blob:')), true);
    assert.equal(uniqueRequests.length, 7, 'expected exactly 7 local resources');
    assert.deepEqual(DOWNLOADS.map((d) => d.suggestedFilename).sort(), [
      'w11-comparison.redacted.json', 'w11-comparison.redacted.md',
      'w11-delivery-checklist.json', 'w11-delivery-checklist.md',
      'w11-receipt.redacted.json', 'w11-receipt.redacted.md'
    ]);
    assert.deepEqual(SCREENSHOTS.map((s) => s.file).sort(), ['desktop-w11-pipeline.png', 'narrow-w11-pipeline.png']);
    for (const name of FIXED_EXPORTS.filter((n) => n !== 'w11-browser-report.json')) assert.equal(fs.existsSync(path.join(EVIDENCE_DIR, name)), true, 'missing evidence ' + name);
    assert.ok(fs.statSync(path.join(EVIDENCE_DIR, 'w11-receipt.redacted.json')).size <= loadedW11.W11_MAX_RECEIPT_BYTES);
    assert.ok(fs.statSync(path.join(EVIDENCE_DIR, 'w11-receipt.redacted.md')).size <= loadedW11.W11_MAX_RECEIPT_BYTES);
  });

  cleanupTempDirs();
  finalReport();
  try { if (context) await context.close(); } catch (error) { /* 忽略 */ }
  try { if (browser) await browser.close(); } catch (error) { /* 忽略 */ }
  process.exitCode = 0;
}

function finalReport() {
  const report = {
    format: 'u-aetheria-w11-browser-acceptance-report',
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
  fs.writeFileSync(path.join(EVIDENCE_DIR, 'w11-browser-report.json'), JSON.stringify(report, null, 2) + '\n');
  console.log('\nW11 浏览器报告：evidence/w11-browser-report.json');
  console.log('W11 通过检查：' + report.passed + ' / ' + report.total + '，截图：' + SCREENSHOTS.length + '，下载：' + DOWNLOADS.length);
}

main().catch(async (error) => {
  fatalError = error;
  cleanupTempDirs();
  try {
    if (page) {
      await page.screenshot({ path: path.join(EVIDENCE_DIR, 'w11-browser-failure.png'), fullPage: true });
    }
  } catch (inner) { /* 忽略失败截图 */ }
  try {
    fs.writeFileSync(path.join(EVIDENCE_DIR, 'w11-browser-report.json'), JSON.stringify({
      format: 'u-aetheria-w11-browser-acceptance-report', formatVersion: '1.0', generatedAt: new Date().toISOString(),
      passed: CHECKS.filter((c) => c.ok).length, total: CHECKS.length + 1,
      checks: CHECKS.concat([{ name: lastStage, ok: false, error: fatalError && fatalError.message ? fatalError.message : String(fatalError) }]),
      screenshots: SCREENSHOTS, downloads: DOWNLOADS
    }, null, 2) + '\n');
  } catch (inner) { /* 忽略 */ }
  if (browser) { try { await browser.close(); } catch (inner) { /* 忽略 */ } }
  console.error('W11 浏览器验收失败：' + (fatalError && fatalError.stack ? fatalError.stack : fatalError));
  process.exit(1);
});
