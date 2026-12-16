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
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE_DIR = path.resolve(process.env.W01_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const PAGE_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const SAMPLE_PATH = path.join(ROOT, 'data', 'sample.json');
const CHECKS = [];
const SCREENSHOTS = [];
const REQUESTS = [];
const NETWORK_ATTEMPTS = [];
const FAILED_FILE_REQUESTS = [];
const CONSOLE_MESSAGES = [];
const PAGE_ERRORS = [];
let lastStage = '初始化';
let fatalError = null;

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

async function waitReady(page) {
  await page.waitForFunction(() => document.documentElement.dataset.appReady === 'true', null, { timeout: 10000 });
}

async function textOf(page, selector) {
  const text = await page.locator(selector).first().textContent();
  return text ? text.trim() : '';
}

async function screenshot(page, name) {
  const filePath = path.join(EVIDENCE_DIR, name);
  await page.evaluate(() => window.scrollTo(0, 0)).catch(() => {});
  await page.screenshot({ path: filePath, fullPage: true });
  const stat = fs.statSync(filePath);
  SCREENSHOTS.push({ file: name, bytes: stat.size });
  return filePath;
}

async function browserStorageState(page) {
  return page.evaluate(() => {
    function lengthOf(name) {
      try {
        return window[name].length;
      } catch (error) {
        return 'blocked';
      }
    }
    return { local: lengthOf('localStorage'), session: lengthOf('sessionStorage') };
  });
}

function normalizeUrl(url) {
  if (url.startsWith('file://' + ROOT)) {
    return 'file://<workbench>' + url.slice(('file://' + ROOT).length);
  }
  return url;
}

function loadSampleForMutation() {
  return JSON.parse(fs.readFileSync(SAMPLE_PATH, 'utf8'));
}

async function main() {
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
      timezoneId: 'Asia/Shanghai'
    });
    await context.setOffline(true);
    await context.route(/^(https?|wss?):\/\//i, async (route) => {
      NETWORK_ATTEMPTS.push(route.request().url());
      await route.abort();
    });
    await context.addInitScript(() => {
      window.__cspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => {
        const item = { directive: event.violatedDirective, blockedURI: event.blockedURI };
        window.__cspViolations.push(item);
        console.error('W01_CSP_VIOLATION ' + JSON.stringify(item));
      });
    });

    const page = await context.newPage();
    page.on('request', (request) => {
      REQUESTS.push(request.url());
    });
    page.on('requestfailed', (request) => {
      const url = request.url();
      if (url.startsWith('file://')) {
        FAILED_FILE_REQUESTS.push({ url, error: request.failure() ? request.failure().errorText : 'unknown' });
      }
    });
    page.on('console', (message) => {
      CONSOLE_MESSAGES.push({ type: message.type(), text: message.text() });
    });
    page.on('pageerror', (error) => {
      PAGE_ERRORS.push(error && error.message ? error.message : String(error));
    });

    await page.goto(PAGE_URL);
    await waitReady(page);

    await check('初始加载：file:// 可离线打开，标题、来源与只读声明明确', async () => {
      assert.equal(await page.title(), 'W01 开发者工作台 · U-AETHERIA');
      assert.equal(await textOf(page, '#sourceText'), '来源：合成样例');
      const strip = await textOf(page, '.strip-note');
      assert.match(strip, /只读/);
      assert.match(strip, /离线运行/);
      assert.match(strip, /不连接真实服务/);
      assert.match(strip, /不保存/);
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await textOf(page, '#taskCount'), '9 / 9 项');
      assert.match(await textOf(page, '#datasetNote'), /全部任务、测试、日志与资源数值均为合成样例/);
      assert.equal(await page.evaluate(() => document.documentElement.dataset.appReady), 'true');
    });

    await check('四线归类：A/R/H/iOS 齐全，E/M/P/B 展示上归入 A', async () => {
      const counts = await page.evaluate(() => {
        const result = {};
        document.querySelectorAll('#lineTabs [data-count-for]').forEach((span) => {
          result[span.dataset.countFor] = span.textContent.trim();
        });
        return result;
      });
      assert.deepEqual(counts, { all: '9', A: '5', R: '2', H: '1', iOS: '1' });
      assert.equal(await page.locator('.task-item[data-line="A"]').count(), 5);
      for (const alias of ['E', 'M', 'P', 'B']) {
        assert.equal(await page.locator('.task-item[data-line="A"][data-source-line="' + alias + '"]').count(), 1, alias + ' 应归入 A');
      }
      assert.match(await page.locator('.task-item[data-task-id="A-E-01"] .line-chip').textContent(), /E→A/);
      assert.equal((await textOf(page, '.task-item[data-task-id="A-04"] .line-chip')).replace(/\s+/g, ''), 'A');
      assert.match(await textOf(page, '.alias-hint'), /E \/ M \/ P \/ B 归入 A/);
      assert.match(await textOf(page, '.kpi-foot'), /A 线包含 E \/ M \/ P \/ B 归入项/);
    });

    await check('总览：任务/状态/测试 KPIs 与样例统计一致', async () => {
      assert.equal(await textOf(page, '[data-testid="kpi-total"]'), '9');
      assert.equal(await textOf(page, '[data-testid="kpi-total"] ~ .kpi-note'), 'A 5 · R 2 · H 1 · iOS 1');
      assert.equal(await textOf(page, '[data-testid="kpi-fail"]'), '2 / 1');
      assert.equal(await textOf(page, '[data-testid="kpi-flow"]'), '2 / 2');
      assert.equal(await textOf(page, '[data-testid="kpi-pass"]'), '83%');
      assert.match(await textOf(page, '[data-testid="kpi-pass"] ~ .kpi-note'), /10 通过 · 2 失败 · 2 运行 · 1 跳过/);
    });

    await check('资源趋势：CPU% 与内存 MB 双图、坐标带单位、可展开数据表', async () => {
      assert.equal(await page.locator('.chart-card').count(), 2);
      assert.equal(await textOf(page, '#resourceWindow'), '最近 55 分钟 · 12 个采样点');
      const cpuText = await textOf(page, '[data-testid="chart-cpu"]');
      const memText = await textOf(page, '[data-testid="chart-memory"]');
      assert.match(cpuText, /CPU 使用率/);
      assert.match(cpuText, /46\.2%/);
      assert.match(cpuText, /均值 58\.8%/);
      assert.match(cpuText, /100%/);
      assert.match(memText, /内存占用/);
      assert.match(memText, /1,968 MB/);
      assert.match(memText, /均值 1,888 MB/);
      assert.match(memText, /1,250 MB/);
      const labels = await page.locator('.chart-svg').evaluateAll((nodes) => nodes.map((node) => node.getAttribute('aria-label')));
      assert.equal(labels.length, 2);
      assert.match(labels[0], /CPU 使用率趋势/);
      assert.match(labels[0], /46\.2%/);
      assert.match(labels[1], /内存占用趋势/);
      assert.match(labels[1], /1,968 MB/);
      await page.locator('[data-testid="resource-table"] summary').click();
      assert.equal(await page.locator('[data-testid="resource-table"] tbody tr').count(), 12);
      const tableHeaders = await page.locator('[data-testid="resource-table"] thead th').allTextContents();
      assert.deepEqual(tableHeaders, ['时间', 'CPU 使用率（%）', '内存占用（MB）']);
      assert.match(await page.locator('[data-testid="resource-table"] tbody tr').first().textContent(), /38\.4%.*1,482 MB/);
      await page.locator('[data-testid="resource-table"] summary').click();
    });

    await check('初始详情与日志：默认选中失败任务，测试与日志同步', async () => {
      assert.equal(await page.locator('.task-item[aria-current="true"]').count(), 1);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
      assert.equal(await textOf(page, '#taskDetail .detail-title'), 'E 侧回声一致性回归');
      assert.match(await textOf(page, '#taskDetail .detail-meta'), /线别 A/);
      assert.equal(await page.locator('#taskDetail .failure-card').count(), 1);
      assert.equal(await page.locator('#taskDetail .test-item[data-test-id="T-AE-02"]').getAttribute('data-status'), 'failed');
      assert.match(await textOf(page, '#taskDetail .failure-card'), /src\/emotion\/echo_parser\.ts:142:17/);
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      assert.equal(await textOf(page, '#scopeTaskCount'), '4');
      assert.equal(await textOf(page, '#scopeAllCount'), '19');
      assert.equal(await page.locator('#locatorBanner').isVisible(), false);
      assert.equal(await page.locator('#clearLocateBtn').isVisible(), false);
      assert.match(await textOf(page, '#logMeta'), /当前任务 A-E-01 · 4 条/);
    });

    await check('安全 DOM：无外链、无内联事件、无重复 ID、按钮均有可访问名称', async () => {
      const audit = await page.evaluate(() => {
        const inlineHandlers = [];
        const all = document.querySelectorAll('*');
        all.forEach((el) => {
          for (const attr of Array.from(el.attributes)) {
            if (/^on/i.test(attr.name) || attr.name.toLowerCase() === 'style') {
              inlineHandlers.push(el.tagName + ':' + attr.name);
            }
          }
        });
        const ids = Array.from(document.querySelectorAll('[id]')).map((el) => el.id);
        const duplicates = ids.filter((id, index) => ids.indexOf(id) !== index);
        const unnamedButtons = Array.from(document.querySelectorAll('button')).filter((btn) => {
          const name = (btn.getAttribute('aria-label') || btn.textContent || '').trim();
          return !name;
        }).length;
        const unknownLabels = Array.from(document.querySelectorAll('input:not([type="hidden"]):not([hidden]), select')).filter((control) => {
          return !document.querySelector('label[for="' + control.id + '"]');
        }).length;
        return {
          anchors: document.querySelectorAll('a[href]').length,
          imgs: document.querySelectorAll('img').length,
          frames: document.querySelectorAll('iframe, object, embed').length,
          inlineHandlers,
          duplicates,
          unnamedButtons,
          unknownLabels,
          scripts: Array.from(document.querySelectorAll('script[src]')).map((script) => script.getAttribute('src'))
        };
      });
      assert.equal(audit.anchors, 0);
      assert.equal(audit.imgs, 0);
      assert.equal(audit.frames, 0);
      assert.deepEqual(audit.inlineHandlers, []);
      assert.deepEqual(audit.duplicates, []);
      assert.equal(audit.unnamedButtons, 0);
      assert.equal(audit.unknownLabels, 0);
      assert.deepEqual(audit.scripts, ['data/sample.js', 'assets/workbench-core.js', 'assets/app.js']);
    });

    await screenshot(page, 'desktop-initial.png');

    await check('失败定位：点击“定位到日志”后滚动聚焦并高亮对应日志', async () => {
      await page.locator('#taskDetail .failure-card .btn-locate').click();
      await page.waitForSelector('#logList .log-entry.is-focused', { state: 'attached' });
      assert.equal(await page.locator('#logList .log-entry.is-focused').count(), 1);
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-AE-03');
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      assert.equal(await page.locator('#locatorBanner').isVisible(), true);
      const banner = await textOf(page, '#locatorText');
      assert.match(banner, /失败测试 T-AE-02「断句切换一致性」/);
      assert.match(banner, /日志 L-AE-03/);
      assert.match(banner, /src\/emotion\/echo_parser\.ts:142:17/);
      assert.match(await textOf(page, '#logList .log-entry.is-focused'), /已定位/);
      assert.match(await textOf(page, '#logList .log-entry.is-focused'), /位置\s*src\/emotion\/echo_parser\.ts:142:17/);
      assert.equal(await page.locator('#clearLocateBtn').isVisible(), true);
      assert.equal(await page.locator('#taskDetail .failure-card.is-target').count(), 1);
      const active = await page.evaluate(() => ({
        logId: document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.logId : null,
        tag: document.activeElement ? document.activeElement.tagName : null
      }));
      assert.equal(active.logId, 'L-AE-03');
      assert.equal(active.tag, 'LI');
      await screenshot(page, 'desktop-failure-located.png');
    });

    await check('筛选-详情一致：选中任务可见时保留详情与定位', async () => {
      await page.locator('#lineTabs button[data-line="A"]').click();
      assert.equal(await page.locator('.task-item').count(), 5);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-AE-03');
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.match(await textOf(page, '#filterSummary'), /显示 1 \/ 9 项任务 · A 线 · 失败 · 当前详情 A-E-01/);
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
    });

    await check('筛选-详情一致：当前任务被筛选隐藏时回落首个可见任务并清空定位', async () => {
      await page.locator('#lineTabs button[data-line="R"]').click();
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      assert.equal(await textOf(page, '#taskDetail .detail-title'), 'AVATAR-STUDIO 动作重定向回归');
      assert.equal(await page.locator('#taskDetail .failure-card').count(), 1);
      assert.match(await textOf(page, '#taskDetail .failure-card'), /src\/retarget\/solve\.ts:88:21/);
      assert.equal(await page.locator('#logList .log-entry').count(), 3);
      assert.equal(await page.locator('#logList .log-entry.is-focused').count(), 0);
      assert.equal(await page.locator('#locatorBanner').isVisible(), false);
      assert.equal(await page.locator('#clearLocateBtn').isVisible(), false);
      assert.match(await textOf(page, '#logMeta'), /当前任务 R-06 · 3 条/);
      assert.match(await textOf(page, '#filterSummary'), /当前详情 R-06/);
      await screenshot(page, 'desktop-filtered.png');
    });

    await check('重置筛选保留仍可见的详情；键盘可切换线别', async () => {
      await page.locator('#resetFilters').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('#statusFilter').inputValue(), 'all');
      assert.equal(await page.locator('#lineTabs button[aria-pressed="true"]').getAttribute('data-line'), 'all');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      assert.equal(await page.locator('#logList .log-entry').count(), 3);

      const hButton = page.locator('#lineTabs button[data-line="H"]');
      await hButton.focus();
      await page.keyboard.press('Enter');
      assert.equal(await hButton.getAttribute('aria-pressed'), 'true');
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'H-08');
      assert.equal(await textOf(page, '#detailIdBadge'), 'H-08');
      await page.keyboard.press('Tab');
      const focusedLine = await page.evaluate(() => document.activeElement ? document.activeElement.dataset.line : null);
      assert.equal(focusedLine, 'iOS');
      await page.locator('#resetFilters').click();
    });

    await check('文本搜索与空态：搜索窄屏命中 iOS；无结果时详情/日志不保留旧任务', async () => {
      await page.locator('#searchInput').fill('窄屏');
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'iOS-09');
      assert.equal(await textOf(page, '#detailIdBadge'), 'iOS-09');
      assert.equal(await page.locator('#logList .log-entry').count(), 1);
      assert.match(await textOf(page, '#filterSummary'), /关键词「窄屏」/);

      await page.locator('#searchInput').fill('不存在关键词');
      assert.equal(await page.locator('.task-item').count(), 0);
      assert.equal(await textOf(page, '.task-list .empty-title'), '没有符合条件的任务');
      assert.equal(await textOf(page, '#taskDetail .empty-title'), '没有符合条件的任务');
      assert.equal(await textOf(page, '#detailIdBadge'), '—');
      assert.equal(await page.locator('#taskDetail .failure-card').count(), 0);
      assert.equal(await page.locator('#logList .log-entry').count(), 0);
      assert.equal(await textOf(page, '#logList .empty-title'), '当前筛选下暂无日志');
      assert.equal(await textOf(page, '#scopeTaskCount'), '0');
      assert.equal(await textOf(page, '#scopeAllCount'), '0');
      assert.match(await textOf(page, '#filterSummary'), /显示 0 \/ 9 项任务/);
      await screenshot(page, 'desktop-empty-filter.png');

      await page.locator('.task-list [data-action="clear-filters"]').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('#searchInput').inputValue(), '');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      const activeTask = await page.evaluate(() => document.activeElement ? document.activeElement.dataset.taskId : null);
      assert.equal(activeTask, 'A-E-01');
    });

    await check('筛选范围与当前任务日志切换保持一致', async () => {
      await page.locator('#lineTabs button[data-line="R"]').click();
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('#logList .log-entry').count(), 3);
      await page.locator('button[data-log-scope="all"]').click();
      assert.equal(await page.locator('#logList .log-entry').count(), 3);
      assert.match(await textOf(page, '#logMeta'), /筛选范围 · 3 条/);
      await page.locator('#resetFilters').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      assert.equal(await page.locator('#logList .log-entry').count(), 19);
      assert.match(await textOf(page, '#logMeta'), /筛选范围 · 19 条/);
      await page.locator('button[data-log-scope="task"]').click();
      assert.equal(await page.locator('#logList .log-entry').count(), 3);
      assert.match(await textOf(page, '#logMeta'), /当前任务 R-06 · 3 条/);
    });

    await check('阻塞任务显示跳过测试与对应日志', async () => {
      await page.locator('#lineTabs button[data-line="A"]').click();
      await page.locator('#statusFilter').selectOption('blocked');
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-04');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-04');
      assert.match(await textOf(page, '#taskDetail .test-item[data-test-id="T-A04-02"]'), /已跳过/);
      assert.match(await textOf(page, '#taskDetail .test-item[data-test-id="T-A04-02"]'), /等待更新后的合成基线/);
      assert.equal(await page.locator('#logList .log-entry').count(), 2);
    });

    await check('本地导入脱敏回执：切换来源标识、重置筛选、保持只为内存读取', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#lineTabs button[data-line="A"]').click();
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('.task-item').count(), 1);

      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'samples', 'redacted-receipt-sample.json'));
      await page.waitForFunction(() => document.querySelector('#sourceText').textContent === '来源：本地脱敏回执');
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'redacted-local');
      assert.equal(await page.locator('.task-item').count(), 3);
      assert.equal(await textOf(page, '#taskCount'), '3 / 3 项');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-R1');
      assert.equal(await page.locator('#lineTabs button[aria-pressed="true"]').getAttribute('data-line'), 'all');
      assert.equal(await page.locator('#statusFilter').inputValue(), 'all');
      assert.equal(await page.locator('#searchInput').inputValue(), '');
      assert.equal(await textOf(page, '[data-testid="kpi-total"]'), '3');
      assert.match(await textOf(page, '#datasetNote'), /脱敏回执格式样例/);
      assert.match(await textOf(page, '#datasetNote'), /不含真实路径、账号、日志或桌面信息/);
      assert.equal(await page.locator('#logList .log-entry').count(), 2);
      assert.equal(await page.locator('#logList .log-entry').first().getAttribute('data-log-id'), 'L-R1-01');
      const toast = await textOf(page, '.toast');
      assert.match(toast, /已载入 redacted-receipt-sample\.json（仅内存校验，不保存）/);
      assert.equal(await page.locator('#logList .log-entry.is-focused').count(), 0);

      await page.locator('#taskDetail .failure-card .btn-locate').click();
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-R1-02');
      assert.match(await textOf(page, '#locatorText'), /redacted\/echo\/check\.ts:21:9/);
      const storage = await browserStorageState(page);
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
    });

    await check('刷新恢复内置合成样例：导入数据不落盘、不持久化', async () => {
      await page.reload();
      await waitReady(page);
      assert.equal(await textOf(page, '#sourceText'), '来源：合成样例');
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
      const storage = await browserStorageState(page);
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
    });

    await check('错误数据：坏 JSON 给出友好错误且保留当前筛选与详情', async () => {
      await page.locator('#lineTabs button[data-line="R"]').click();
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      const summaryBefore = await textOf(page, '#filterSummary');

      await page.locator('#fileInput').setInputFiles({
        name: 'broken.json',
        mimeType: 'application/json',
        buffer: Buffer.from('{ "schemaVersion": "1.0", ')
      });
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.equal(await textOf(page, '#alertTitle'), '导入失败 · 当前数据保持不变');
      const alertText = await textOf(page, '#alertBanner');
      assert.match(alertText, /JSON 解析失败/);
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      assert.equal(await textOf(page, '#sourceText'), '来源：合成样例');
      assert.equal(await textOf(page, '#filterSummary'), summaryBefore);
      assert.equal(await page.locator('#alertDismiss').isVisible(), true);
      await page.locator('#alertDismiss').click();
      assert.equal(await page.locator('#alertBanner').isVisible(), false);
      const focusOnImport = await page.evaluate(() => document.activeElement && document.activeElement.id);
      assert.equal(focusOnImport, 'importBtn');
    });

    await check('错误数据：错误版本、错误结构、非 JSON 文件与超大文件均被拒绝', async () => {
      const wrongVersion = loadSampleForMutation();
      wrongVersion.schemaVersion = '9.9';
      await page.locator('#fileInput').setInputFiles({
        name: 'future-version.json',
        mimeType: 'application/json',
        buffer: Buffer.from(JSON.stringify(wrongVersion))
      });
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.match(await textOf(page, '#alertBanner'), /\$\.schemaVersion/);
      assert.match(await textOf(page, '#alertBanner'), /仅支持 "1\.0"/);
      assert.equal(await page.locator('.task-item').count(), 1);
      await page.locator('#alertDismiss').click();

      const brokenStructure = loadSampleForMutation();
      brokenStructure.tasks = 'not-array';
      brokenStructure.logs = [];
      brokenStructure.resources = { samples: [] };
      await page.locator('#fileInput').setInputFiles({
        name: 'broken-structure.json',
        mimeType: 'application/json',
        buffer: Buffer.from(JSON.stringify(brokenStructure))
      });
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.match(await textOf(page, '#alertBanner'), /必须是数组/);
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      await page.locator('#alertDismiss').click();

      await page.locator('#fileInput').setInputFiles({
        name: 'notes.html',
        mimeType: 'text/html',
        buffer: Buffer.from('<html><body><script>window.__badHtml = true;</script></body></html>')
      });
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.match(await textOf(page, '#alertBanner'), /仅支持 \.json 文件/);
      assert.equal(await page.evaluate(() => window.__badHtml), undefined);
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      await page.locator('#alertDismiss').click();

      const oversized = Buffer.alloc(1024 * 1024 + 16, 0x20);
      await page.locator('#fileInput').setInputFiles({
        name: 'too-big.json',
        mimeType: 'application/json',
        buffer: oversized
      });
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.match(await textOf(page, '#alertBanner'), /文件超过 1 MiB 上限/);
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      assert.equal(await textOf(page, '#sourceText'), '来源：合成样例');
      await page.locator('#alertDismiss').click();
    });

    await check('注入字段：恶意任务/测试/日志仅作为纯文本展示，不执行脚本', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'tests', 'fixtures', 'injection.json'));
      await page.waitForFunction(() => document.querySelectorAll('.task-item').length === 2 && document.querySelector('#taskDetail .detail-title').textContent.includes('任务标题'));
      await page.waitForTimeout(150);

      const state = await page.evaluate(() => ({
        xss: window.__w01Xss,
        badHtml: window.__badHtml,
        imgs: document.querySelectorAll('img').length,
        anchors: document.querySelectorAll('a').length,
        bolds: document.querySelectorAll('b').length,
        inlineBad: document.querySelectorAll('[onerror], [onload], [onmouseover]').length,
        title: document.querySelector('#taskDetail .detail-title').textContent,
        summary: document.querySelector('#taskDetail .detail-summary').textContent,
        failureReason: document.querySelector('#taskDetail .failure-reason') ? document.querySelector('#taskDetail .failure-reason').textContent : '',
        failureLocation: document.querySelector('#taskDetail .failure-location .location-value') ? document.querySelector('#taskDetail .failure-location .location-value').textContent : '',
        logMessage: document.querySelector('#logList .log-message') ? document.querySelector('#logList .log-message').textContent : ''
      }));
      assert.equal(state.xss, undefined);
      assert.equal(state.badHtml, undefined);
      assert.equal(state.imgs, 0);
      assert.equal(state.anchors, 0);
      assert.equal(state.bolds, 0);
      assert.equal(state.inlineBad, 0);
      assert.equal(state.title, '<img src=x onerror="window.__w01Xss=3"> 任务标题');
      assert.match(state.summary, /<svg onload="window.__w01Xss=4">/);
      assert.match(state.failureReason, /<script>window.__w01Xss=10<\/script>/);
      assert.equal(state.failureLocation, '<img src=x onerror="window.__w01Xss=9">');
      assert.match(state.logMessage, /<script>window.__w01Xss=12<\/script>/);
      assert.equal(await page.locator('.tag').first().textContent(), '<svg/onload=alert(5)>');

      await page.locator('#taskDetail .failure-card .btn-locate').click();
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-INJ-01');
      assert.equal(await page.locator('#logList .log-entry.is-focused').count(), 1);
      assert.match(await textOf(page, '#locatorText'), /<img src=x onerror="window\.__w01Xss=13">/);
      const after = await page.evaluate(() => ({
        xss: window.__w01Xss,
        imgs: document.querySelectorAll('img').length,
        bolds: document.querySelectorAll('b').length,
        activeLog: document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.logId : null
      }));
      assert.equal(after.xss, undefined);
      assert.equal(after.imgs, 0);
      assert.equal(after.bolds, 0);
      assert.equal(after.activeLog, 'L-INJ-01');
      await screenshot(page, 'desktop-injection.png');
    });

    await check('空数据集：任务/详情/资源/日志显示空态，并可恢复内置样例', async () => {
      const emptySample = {
        schemaVersion: '1.0',
        meta: {
          title: '空快照样例',
          source: 'synthetic',
          generatedAt: '2026-12-16T08:00:00Z',
          timezone: 'Asia/Shanghai',
          note: '仅用于验证空态展示的合成空快照。'
        },
        tasks: [],
        logs: [],
        resources: { samples: [] }
      };
      await page.locator('#fileInput').setInputFiles({
        name: 'empty.json',
        mimeType: 'application/json',
        buffer: Buffer.from(JSON.stringify(emptySample))
      });
      await page.waitForFunction(() => document.querySelector('#taskCount').textContent === '0 / 0 项');
      assert.equal(await textOf(page, '.task-list .empty-title'), '数据集中没有任务');
      assert.equal(await textOf(page, '#taskDetail .empty-title'), '数据集中没有任务');
      assert.equal(await textOf(page, '#detailIdBadge'), '—');
      assert.equal(await textOf(page, '[data-testid="kpi-total"]'), '0');
      assert.equal(await textOf(page, '[data-testid="kpi-fail"]'), '0 / 0');
      assert.equal(await textOf(page, '[data-testid="kpi-flow"]'), '0 / 0');
      assert.equal(await textOf(page, '[data-testid="kpi-pass"]'), '—');
      assert.equal(await textOf(page, '#resourceWindow'), '暂无采样');
      assert.match(await textOf(page, '#resourceCharts'), /暂无资源采样数据/);
      assert.equal(await textOf(page, '#logList .empty-title'), '暂无日志');
      assert.match(await textOf(page, '#logList .empty-copy'), /当前数据没有可展示的日志/);
      assert.match(await textOf(page, '#datasetNote'), /空快照样例/);

      await page.locator('.task-list [data-action="restore-sample"]').click();
      await page.waitForFunction(() => document.querySelectorAll('.task-item').length === 9);
      assert.equal(await textOf(page, '#sourceText'), '来源：合成样例');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      assert.equal(await page.locator('#resourceCharts .chart-card').count(), 2);
    });

    await check('窄屏 390px：无横向溢出，任务/详情/日志纵向堆叠，控件可见', async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.reload();
      await waitReady(page);
      await page.evaluate(() => window.scrollTo(0, 0));
      const layout = await page.evaluate(() => {
        const box = (selector) => {
          const rect = document.querySelector(selector).getBoundingClientRect();
          return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
        };
        return {
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          bodyScrollWidth: document.body.scrollWidth,
          tasks: box('.tasks-panel'),
          detail: box('.detail-panel'),
          logs: box('.logs-panel'),
          importBtn: box('#importBtn'),
          restoreBtn: box('#restoreSampleBtn'),
          lineTabs: box('#lineTabs')
        };
      });
      assert.equal(layout.innerWidth, 390);
      assert.equal(layout.scrollWidth <= layout.innerWidth + 1, true, 'scrollWidth=' + layout.scrollWidth);
      assert.equal(layout.bodyScrollWidth <= layout.innerWidth + 1, true, 'bodyScrollWidth=' + layout.bodyScrollWidth);
      assert.equal(layout.detail.y > layout.tasks.y, true);
      assert.equal(layout.logs.y >= layout.detail.y + layout.detail.height - 1, true);
      assert.equal(layout.importBtn.x >= 0 && layout.importBtn.x + layout.importBtn.width <= layout.innerWidth, true);
      assert.equal(layout.restoreBtn.x >= 0 && layout.restoreBtn.x + layout.restoreBtn.width <= layout.innerWidth, true);
      assert.equal(layout.lineTabs.x >= 0 && layout.lineTabs.x + layout.lineTabs.width <= layout.innerWidth, true);
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('.chart-card').count(), 2);
      await screenshot(page, 'narrow-initial.png');
    });

    await check('窄屏失败定位：点击后滚动并聚焦高亮日志，仍无横向溢出', async () => {
      await page.locator('#taskDetail .failure-card .btn-locate').click();
      await page.waitForSelector('#logList .log-entry.is-focused', { state: 'attached' });
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-AE-03');
      assert.equal(await page.locator('#locatorBanner').isVisible(), true);
      const active = await page.evaluate(() => ({
        logId: document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.logId : null,
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth
      }));
      assert.equal(active.logId, 'L-AE-03');
      assert.equal(active.scrollWidth <= active.innerWidth + 1, true);
      assert.match(await textOf(page, '#logList .log-entry.is-focused'), /已定位/);
      await screenshot(page, 'narrow-failure-located.png');
    });

    await check('窄屏交互：线别筛选与重置筛选可用', async () => {
      await page.locator('#lineTabs button[data-line="R"]').click();
      assert.equal(await page.locator('.task-item').count(), 2);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      assert.equal(await textOf(page, '#detailIdBadge'), 'R-06');
      const overflow = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, innerWidth: window.innerWidth }));
      assert.equal(overflow.scrollWidth <= overflow.innerWidth + 1, true);
      await page.locator('#resetFilters').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
    });

    await check('离线与安全收尾：零网络请求、零外部尝试、零脚本错误、零 CSP 违规', async () => {
      const nonFileRequests = REQUESTS.filter((url) => !url.startsWith('file://'));
      assert.deepEqual(nonFileRequests, []);
      assert.deepEqual(NETWORK_ATTEMPTS, []);
      assert.deepEqual(FAILED_FILE_REQUESTS, []);
      assert.deepEqual(PAGE_ERRORS, []);
      const consoleErrors = CONSOLE_MESSAGES.filter((item) => item.type === 'error');
      assert.deepEqual(consoleErrors, []);
      const cspViolations = await page.evaluate(() => window.__cspViolations || []);
      assert.deepEqual(cspViolations, []);
      const uniqueFileRequests = Array.from(new Set(REQUESTS.map(normalizeUrl)));
      for (const expected of [
        'file://<workbench>/index.html',
        'file://<workbench>/assets/styles.css',
        'file://<workbench>/data/sample.js',
        'file://<workbench>/assets/workbench-core.js',
        'file://<workbench>/assets/app.js'
      ]) {
        assert.equal(uniqueFileRequests.includes(expected), true, '缺少本地资源请求记录 ' + expected);
      }
      const storage = await browserStorageState(page);
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
      const cspMeta = await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content');
      assert.match(cspMeta, /default-src 'none'/);
      assert.match(cspMeta, /connect-src 'none'/);
      assert.match(cspMeta, /script-src 'self'/);
      assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), [
        'desktop-empty-filter.png',
        'desktop-failure-located.png',
        'desktop-filtered.png',
        'desktop-initial.png',
        'desktop-injection.png',
        'narrow-failure-located.png',
        'narrow-initial.png'
      ]);
      for (const shot of SCREENSHOTS) {
        assert.equal(shot.bytes > 10000, true, shot.file + ' 截图过小');
      }
    });
  } finally {
    await browser.close();
  }
}

main().catch((error) => {
  fatalError = error && error.stack ? error.stack : String(error);
  console.error('验收失败：' + fatalError);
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
      page: normalizeUrl(PAGE_URL)
    },
    checks: CHECKS,
    screenshots: SCREENSHOTS,
    requests: uniqueFileRequests,
    requestCount: REQUESTS.length,
    networkAttempts: NETWORK_ATTEMPTS,
    failedFileRequests: FAILED_FILE_REQUESTS,
    consoleMessages: CONSOLE_MESSAGES,
    pageErrors: PAGE_ERRORS,
    failure: fatalError,
    evidenceDirectory: path.relative(ROOT, EVIDENCE_DIR) || '.'
  };
  const reportPath = path.join(EVIDENCE_DIR, 'browser-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log('\n证据目录：' + path.relative(process.cwd(), EVIDENCE_DIR));
  console.log('浏览器报告：' + path.relative(process.cwd(), reportPath));
  console.log('通过检查：' + CHECKS.filter((item) => item.ok).length + ' / ' + CHECKS.length + '，截图：' + SCREENSHOTS.length);
});
