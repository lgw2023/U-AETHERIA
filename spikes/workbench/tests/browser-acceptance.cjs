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

async function innerTextOf(page, selector) {
  const text = await page.locator(selector).first().innerText();
  return text.replace(/\s+/g, ' ').trim();
}

async function waitCompareNotice(page, title, includes) {
  await page.waitForFunction(([expectedTitle, expectedText]) => {
    const notice = document.querySelector('#compareNotice');
    if (!notice || notice.hidden) return false;
    const titleNode = document.querySelector('#compareNoticeTitle');
    return titleNode.textContent === expectedTitle && notice.textContent.includes(expectedText);
  }, [title, includes], { timeout: 8000 });
}

async function dismissCompareNotice(page) {
  if (await page.locator('#compareNotice').isVisible()) {
    await page.locator('#compareNoticeDismiss').click();
  }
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

function loadFixture(rel) {
  return JSON.parse(fs.readFileSync(path.join(ROOT, rel), 'utf8'));
}

function filePayload(rel, name) {
  const text = fs.readFileSync(path.join(ROOT, rel), 'utf8');
  return {
    name: name || path.basename(rel),
    mimeType: 'application/json',
    buffer: Buffer.from(text, 'utf8')
  };
}

function jsonPayload(name, value) {
  return {
    name,
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(value), 'utf8')
  };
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
      assert.deepEqual(tableHeaders, ['时间', 'CPU 使用率（%）', '内存占用（MB）', '诊断']);
      assert.equal(await page.locator('[data-testid="resource-table"] tbody [data-action="diagnose-sample"]').count(), 12);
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
      assert.deepEqual(audit.scripts, ['data/sample.js', 'assets/workbench-core.js', 'assets/w11-core.js', 'data/compare-runs.js', 'assets/app.js']);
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

    await check('W02 失败反查资源：失败前后 CPU/内存、时间差、全局资源与日志统计', async () => {
      await page.locator('#taskDetail .failure-card [data-action="diagnose-failure"]').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      const anchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(anchor, /锚点 2026-12-16 14:41:55/);
      assert.match(anchor, /来源：失败定位/);
      assert.match(anchor, /失败测试 T-AE-02「断句切换一致性」→ 日志 L-AE-03/);
      assert.match(anchor, /窗口 2026-12-16 14:36:55 – 14:46:55（含端点）/);
      assert.match(anchor, /全局资源命中 2 \/ 12 点/);
      assert.match(anchor, /锚点最近样本 2026-12-16 14:40:00（早 1 分 55 秒）/);
      assert.match(anchor, /资源为全局采样，不受任务筛选影响；日志范围：筛选范围/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 2 / 12 点');
      const sampleRows = await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').allTextContents();
      assert.equal(sampleRows.length, 2);
      assert.match(sampleRows[0], /14:40:00.*82\.3%.*2,320 MB.*早 1 分 55 秒/);
      assert.match(sampleRows[1], /14:45:00.*61\.3%.*2,188 MB.*晚 3 分 5 秒/);
      const summary = await textOf(page, '#diagnosisSamplesSummary');
      assert.match(summary, /CPU：区间 61\.3%–82\.3%/);
      assert.match(summary, /内存：区间 2,188–2,320 MB/);
      assert.match(summary, /统计基于窗口内采样（全局资源）/);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 窗口内 11 条（错误 2 · 警告 2 · 信息 6 · 调试 1）');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 11);
      const anchorItem = page.locator('#diagnosisLogList .diagnosis-log-item.is-anchor-log');
      assert.equal(await anchorItem.getAttribute('data-log-id'), 'L-AE-03');
      assert.match(await anchorItem.textContent(), /锚点日志/);
      assert.equal(await page.locator('#logList .log-entry[data-log-id="L-AE-03"]').getAttribute('class'), 'log-entry is-focused is-anchor-log');
      assert.equal(await page.locator('#logList .log-entry[data-log-id="L-AE-03"] .log-anchor-badge').isVisible(), true);
      assert.equal(await page.locator('.chart-band').count(), 2);
      assert.equal(await page.locator('.chart-anchor').count(), 2);
      assert.equal(await page.locator('.chart-sample-dot.is-anchor').count(), 0);
      await screenshot(page, 'desktop-diagnosis-failure.png');
    });

    await check('W02 日志反查资源：从窗口日志设为锚点并保持键盘焦点上下文', async () => {
      await page.locator('#diagnosisLogList .diagnosis-log-item[data-log-id="L-AE-04"] [data-action="diagnose-log"]').click();
      const anchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(anchor, /锚点 2026-12-16 14:42:00/);
      assert.match(anchor, /来源：日志反查/);
      assert.match(anchor, /日志 L-AE-04 · 任务 A-E-01/);
      assert.match(anchor, /窗口 2026-12-16 14:37:00 – 14:47:00/);
      const rows = await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').allTextContents();
      assert.equal(rows.length, 2);
      assert.match(rows[0], /14:40:00.*早 2 分/);
      assert.match(rows[1], /14:45:00.*晚 3 分/);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item.is-anchor-log').getAttribute('data-log-id'), 'L-AE-04');
      assert.equal(await page.locator('#logList .log-entry[data-log-id="L-AE-04"] .log-anchor-badge').isVisible(), true);
      const active = await page.evaluate(() => document.activeElement ? document.activeElement.id : null);
      assert.equal(active, 'diagnosisPanel');
    });

    await check('W02 峰值诊断：点击 CPU 峰值联动采样/日志，窗口可调，级别与文本可筛', async () => {
      await page.locator('#diagnosisCloseBtn').click();
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.locator('.chart-anchor').count(), 0);
      assert.equal(await page.evaluate(() => document.activeElement ? document.activeElement.id : null), 'peakCpuBtn');

      await page.locator('#peakCpuBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      const anchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(anchor, /锚点 2026-12-16 14:40:00/);
      assert.match(anchor, /来源：CPU 峰值/);
      assert.match(anchor, /前后 5 分钟/);
      assert.match(anchor, /窗口 2026-12-16 14:35:00 – 14:45:00（含端点）/);
      assert.match(anchor, /全局资源命中 3 \/ 12 点/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 3 / 12 点');
      const sampleRows = await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').allTextContents();
      assert.equal(sampleRows.length, 3);
      assert.match(sampleRows[0], /14:35:00.*76\.5%.*2,130 MB.*早 5 分/);
      assert.match(sampleRows[1], /14:40:00.*82\.3%.*2,320 MB.*同刻.*当前锚点/);
      assert.match(sampleRows[2], /14:45:00.*61\.3%.*2,188 MB.*晚 5 分/);
      assert.match(await textOf(page, '#diagnosisSamplesSummary'), /CPU：区间 61\.3%–82\.3% · 均值 73\.4%/);
      assert.match(await textOf(page, '#diagnosisSamplesSummary'), /内存：区间 2,130–2,320 MB · 均值 2,213 MB/);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 窗口内 10 条（错误 1 · 警告 2 · 信息 6 · 调试 1）');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
      assert.equal(await page.locator('.chart-band').count(), 2);
      assert.equal(await page.locator('.chart-anchor').count(), 2);
      assert.equal(await page.locator('.chart-sample-dot.is-anchor').count(), 2);
      assert.equal(await page.locator('.resource-table tbody tr.is-selected').count(), 1);
      assert.equal(await page.locator('#diagnosisSampleSelect').inputValue(), '9');
      await screenshot(page, 'desktop-diagnosis-peak.png');

      await page.locator('#diagnosisWindow').selectOption('10');
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 5 / 12 点');
      assert.equal(await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').count(), 5);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 窗口内 19 条（错误 2 · 警告 3 · 信息 13 · 调试 1）');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 19);

      await page.locator('#diagnosisWindow').selectOption('5');
      await page.locator('#diagnosisLevel').selectOption('error');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 1);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').getAttribute('data-log-id'), 'L-AE-03');
      assert.match(await textOf(page, '#diagnosisLogsMeta'), /条件命中 1 条/);
      await page.locator('#diagnosisClearBtn').click();
      assert.equal(await page.locator('#diagnosisWindow').inputValue(), '5');
      assert.equal(await page.locator('#diagnosisLevel').inputValue(), 'all');
      assert.equal(await page.locator('#diagnosisQuery').inputValue(), '');
      assert.equal(await page.locator('#diagnosisScopeTabs button[aria-pressed="true"]').getAttribute('data-diag-scope'), 'filtered');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);

      await page.locator('#diagnosisLevel').selectOption('warn');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 2);
      await page.locator('#diagnosisQuery').fill('基线');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 1);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').getAttribute('data-log-id'), 'L-A04-01');
      assert.match(await textOf(page, '#diagnosisLogsMeta'), /条件命中 1 条/);
      await page.locator('#diagnosisClearBtn').click();

      await page.locator('#diagnosisScopeTabs [data-diag-scope="task"]').click();
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 4);
      assert.match(await textOf(page, '#diagnosisLogsMeta'), /^当前任务 · 窗口内 4 条/);
      await page.locator('#diagnosisScopeTabs [data-diag-scope="global"]').click();
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
      await page.locator('#diagnosisScopeTabs [data-diag-scope="filtered"]').click();
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
    });

    await check('W02 键盘诊断与边缘窗口：Enter 选择图上采样点，窗口无日志且阴影按时间裁剪', async () => {
      await page.locator('#diagnosisCloseBtn').click();
      const firstPoint = page.locator('[data-testid="chart-cpu"] .chart-point[data-sample-index="0"]');
      await firstPoint.focus();
      await page.keyboard.press('Enter');
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      const anchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(anchor, /锚点 2026-12-16 13:55:00/);
      assert.match(anchor, /来源：图表采样点/);
      assert.match(anchor, /窗口 2026-12-16 13:50:00 – 14:00:00（含端点）/);
      assert.match(anchor, /全局资源命中 2 \/ 12 点/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 2 / 12 点');
      assert.equal(await page.locator('#diagnosisSampleSelect').inputValue(), '0');
      assert.equal(await textOf(page, '#diagnosisLogList .diag-empty-title'), '窗口内无日志');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 0);
      assert.equal(await page.locator('.chart-band').count(), 2);
      const active = await page.evaluate(() => ({
        className: document.activeElement ? document.activeElement.getAttribute('class') : '',
        sampleIndex: document.activeElement ? document.activeElement.getAttribute('data-sample-index') : null
      }));
      assert.match(active.className, /chart-point/);
      assert.equal(active.sampleIndex, '0');
      const bandGeometry = await page.evaluate(() => {
        const band = document.querySelector('.chart-band');
        const rect = band.getBoundingClientRect();
        return { width: rect.width };
      });
      assert.equal(bandGeometry.width > 10, true);
      await page.locator('#diagnosisCloseBtn').click();
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
    });

    await check('W02 范围隔离与全时段：任务筛选不改变全局资源，日志范围独立切换', async () => {
      await page.locator('#peakCpuBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      await page.locator('#lineTabs button[data-line="R"]').click();
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('.task-item').count(), 1);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 3 / 12 点');
      assert.equal(await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').count(), 3);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 0);
      assert.equal(await textOf(page, '#diagnosisLogList .diag-empty-title'), '窗口内无日志');
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /日志范围：筛选范围/);
      await page.locator('#diagnosisScopeTabs [data-diag-scope="global"]').click();
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /日志范围：全部日志/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 3 / 12 点');
      await page.locator('#resetFilters').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
      await page.locator('#diagnosisScopeTabs [data-diag-scope="filtered"]').click();
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);

      await page.locator('#diagnosisFullBtn').click();
      assert.equal(await page.locator('#diagnosisWindow').isDisabled(), true);
      const fullAnchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(fullAnchor, /全时段/);
      assert.match(fullAnchor, /时间范围 2026-12-16 13:55:00 – 2026-12-16 14:50:00/);
      assert.match(fullAnchor, /全局资源 12 点/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '全时段 12 点');
      assert.equal(await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').count(), 12);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 19);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 全时段 19 条（错误 2 · 警告 3 · 信息 13 · 调试 1）');
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.locator('.chart-anchor').count(), 0);
      assert.match(await textOf(page, '#diagnosisHint'), /全时段诊断/);
      await page.locator('#diagnosisLevel').selectOption('error');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 2);
      await page.locator('#diagnosisClearBtn').click();
      assert.equal(await page.locator('#diagnosisLevel').inputValue(), 'all');
      assert.equal(await page.locator('#diagnosisScopeTabs button[aria-pressed="true"]').getAttribute('data-diag-scope'), 'filtered');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 19);
      await page.locator('#diagnosisCloseBtn').click();
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.evaluate(() => document.activeElement ? document.activeElement.id : null), 'peakCpuBtn');
    });

    await check('W02 已筛掉目标后仍可失败定位：诊断面板与主日志全局范围均重置筛选并聚焦正确日志', async () => {
      await page.locator('#lineTabs button[data-line="R"]').click();
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      await page.locator('#peakCpuBtn').click();
      await page.locator('#diagnosisScopeTabs [data-diag-scope="global"]').click();
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
      await page.locator('#diagnosisLogList .diagnosis-log-item[data-log-id="L-AE-03"] [data-action="locate-log"]').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('#lineTabs button[aria-pressed="true"]').getAttribute('data-line'), 'all');
      assert.equal(await page.locator('#statusFilter').inputValue(), 'all');
      assert.equal(await page.locator('#searchInput').inputValue(), '');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-AE-03');
      assert.equal(await page.locator('#locatorBanner').isVisible(), true);
      assert.match(await textOf(page, '#locatorText'), /L-AE-03/);
      assert.match(await textOf(page, '.toast'), /已清除任务筛选以显示失败任务 A-E-01 的日志/);
      const activeLog = await page.evaluate(() => document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.logId : null);
      assert.equal(activeLog, 'L-AE-03');

      await page.locator('#diagnosisCloseBtn').click();
      await page.locator('#lineTabs button[data-line="R"]').click();
      await page.locator('#statusFilter').selectOption('failed');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'R-06');
      await page.locator('button[data-log-scope="global"]').click();
      assert.equal(await page.locator('#logList .log-entry').count(), 19);
      await page.locator('#logList .log-entry[data-log-id="L-AE-03"] [data-action="locate-log"]').click();
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await page.locator('#lineTabs button[aria-pressed="true"]').getAttribute('data-line'), 'all');
      assert.equal(await page.locator('#statusFilter').inputValue(), 'all');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-01');
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-AE-03');
      assert.equal(await page.locator('#locatorBanner').isVisible(), true);
      const activeMain = await page.evaluate(() => document.activeElement && document.activeElement.dataset ? document.activeElement.dataset.logId : null);
      assert.equal(activeMain, 'L-AE-03');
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

    await check('W02 合成诊断场景：导入清理旧诊断、CPU/内存峰值分离、恢复样例再清理', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#peakCpuBtn').click();
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), true);
      assert.equal(await page.locator('.chart-band').count(), 2);
      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'samples', 'diagnosis-scenario.json'));
      await page.waitForFunction(() => document.querySelector('#taskCount').textContent === '3 / 3 项');
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.locator('.chart-anchor').count(), 0);
      assert.equal(await page.locator('#diagnosisWindow').inputValue(), '5');
      assert.equal(await page.locator('#diagnosisSampleSelect').inputValue(), '');
      assert.equal(await page.locator('#diagnosisLevel').inputValue(), 'all');
      assert.equal(await page.locator('#diagnosisQuery').inputValue(), '');
      assert.equal(await page.locator('.task-item').count(), 3);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-D1');
      assert.equal(await page.locator('#diagnosisSampleSelect option').count(), 8);

      await page.locator('#peakCpuBtn').click();
      const cpuAnchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(cpuAnchor, /锚点 2026-12-16 14:41:00/);
      assert.match(cpuAnchor, /来源：CPU 峰值/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), /窗口内 4 \/ 7 点/);
      const cpuRows = await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').allTextContents();
      assert.equal(cpuRows.length, 4);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 窗口内 5 条（错误 1 · 警告 1 · 信息 2 · 调试 1）');
      assert.deepEqual(await page.locator('#diagnosisLogList .diagnosis-log-item').evaluateAll((items) => items.map((item) => item.dataset.logId)), [
        'L-D-INFO-R',
        'L-D-ERR',
        'L-D-DBG',
        'L-D-WARN-CPU',
        'L-D-INFO-AFTER'
      ]);
      await screenshot(page, 'desktop-diagnosis-scenario.png');

      await page.locator('#peakMemoryBtn').click();
      const memAnchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(memAnchor, /锚点 2026-12-16 14:36:00/);
      assert.match(memAnchor, /来源：内存峰值/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), /窗口内 3 \/ 7 点/);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 窗口内 4 条（错误 1 · 警告 1 · 信息 1 · 调试 1）');
      assert.deepEqual(await page.locator('#diagnosisLogList .diagnosis-log-item').evaluateAll((items) => items.map((item) => item.dataset.logId)), [
        'L-D-WARN-MEM',
        'L-D-INFO-R',
        'L-D-ERR',
        'L-D-DBG'
      ]);

      await page.locator('#taskDetail .failure-card [data-action="diagnose-failure"]').click();
      const failureAnchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(failureAnchor, /锚点 2026-12-16 14:40:45/);
      assert.match(failureAnchor, /来源：失败定位/);
      assert.match(failureAnchor, /失败测试 T-D1-01「恢复后顺序校验」→ 日志 L-D-ERR/);
      assert.match(failureAnchor, /锚点最近样本 2026-12-16 14:41:00（晚 15 秒）/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), /窗口内 3 \/ 7 点/);

      await page.locator('#restoreSampleBtn').click();
      await page.waitForFunction(() => document.querySelectorAll('.task-item').length === 9);
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.locator('.chart-anchor').count(), 0);
      assert.equal(await page.locator('#diagnosisWindow').inputValue(), '5');
      assert.equal(await page.locator('#diagnosisSampleSelect').inputValue(), '');
      assert.equal(await page.locator('#diagnosisScopeTabs button[aria-pressed="true"]').getAttribute('data-diag-scope'), 'filtered');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
    });

    await check('W02 时间边界夹具：乱序/不等间距/同刻/跨时区/越界与窗口无日志', async () => {
      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'tests', 'fixtures', 'time-edges.json'));
      await page.waitForFunction(() => document.querySelector('#taskCount').textContent === '2 / 2 项');
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
      assert.equal(await page.locator('.task-item').count(), 2);
      assert.equal(await page.locator('.chart-point').count(), 10);

      const geometry = await page.evaluate(() => {
        const points = Array.from(document.querySelectorAll('[data-testid="chart-cpu"] .chart-point'));
        const xs = points.map((point) => Number(point.getAttribute('cx')));
        const total = xs[xs.length - 1] - xs[0];
        return {
          xs,
          ratios: xs.slice(1).map((x, index) => Number(((x - xs[index]) / total).toFixed(3)))
        };
      });
      assert.equal(geometry.xs.length, 5);
      assert.deepEqual(geometry.ratios, [0.267, 0.133, 0.2, 0.4]);
      const tableTimes = await page.locator('[data-testid="resource-table"] tbody tr td:first-child').allTextContents();
      assert.deepEqual(tableTimes, [
        '2026-12-16 14:40',
        '2026-12-16 15:00',
        '2026-12-16 15:10',
        '2026-12-16 15:25',
        '2026-12-16 15:55'
      ]);

      await page.locator('button[data-log-scope="global"]').click();
      const globalLogOrder = await page.locator('#logList .log-entry').evaluateAll((entries) => entries.map((entry) => entry.dataset.logId));
      assert.deepEqual(globalLogOrder, ['L-T2-FAR', 'L-T1-ERR', 'L-T1-WARN', 'L-T2-INFO']);
      const sameTimeLogs = await page.locator('#logList .log-entry').evaluateAll((entries) => entries.filter((entry) => entry.querySelector('.log-time').textContent === '15:00').map((entry) => entry.dataset.logId));
      assert.deepEqual(sameTimeLogs, ['L-T1-ERR', 'L-T1-WARN']);

      await page.locator('#logList .log-entry[data-log-id="L-T1-ERR"] [data-action="diagnose-log"]').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.equal(await page.evaluate(() => document.activeElement ? document.activeElement.id : null), 'diagnosisPanel');
      const anchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(anchor, /锚点 2026-12-16 15:00:00/);
      assert.match(anchor, /来源：失败定位/);
      assert.match(anchor, /失败测试 T-T1-01「同刻与右边界校验」→ 日志 L-T1-ERR/);
      assert.match(anchor, /锚点最近样本 2026-12-16 15:00:00（同刻）/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), /窗口内 1 \/ 5 点/);
      assert.equal(await page.locator('.chart-sample-dot.is-anchor').count(), 2);
      assert.equal(await page.locator('.resource-table tbody tr.is-selected').count(), 1);
      assert.equal(await page.locator('#diagnosisSampleSelect').inputValue(), '1');
      const firstRows = await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').allTextContents();
      assert.equal(firstRows.length, 1);
      assert.match(firstRows[0], /15:00:00.*60%.*1,000 MB.*同刻.*当前锚点/);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 2);

      await page.locator('#diagnosisWindow').selectOption('10');
      const boundaryRows = await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').allTextContents();
      assert.equal(boundaryRows.length, 2);
      assert.match(boundaryRows[0], /15:00:00.*60%.*1,000 MB.*同刻/);
      assert.match(boundaryRows[1], /15:10:00.*92%.*1,500 MB.*晚 10 分/);
      assert.equal(await textOf(page, '#diagnosisLogsMeta'), '筛选范围 · 窗口内 3 条（错误 1 · 警告 1 · 信息 1 · 调试 0）');
      assert.deepEqual(await page.locator('#diagnosisLogList .diagnosis-log-item').evaluateAll((items) => items.map((item) => item.dataset.logId)), [
        'L-T1-ERR',
        'L-T1-WARN',
        'L-T2-INFO'
      ]);
      await screenshot(page, 'desktop-diagnosis-time-edges.png');

      await page.locator('#logList .log-entry[data-log-id="L-T2-FAR"] [data-action="diagnose-log"]').click();
      const farAnchor = await textOf(page, '#diagnosisAnchorRow');
      assert.match(farAnchor, /锚点 2026-12-16 13:00:00/);
      assert.match(farAnchor, /来源：日志反查/);
      assert.match(farAnchor, /锚点超出全局采样时段，图中不绘制锚点线/);
      assert.match(farAnchor, /锚点最近样本 2026-12-16 14:40:00（晚 1 小时 40 分）/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 0 / 5 点');
      assert.equal(await textOf(page, '#diagnosisSamplesList .diag-empty-title'), '窗口内无资源样本');
      assert.match(await textOf(page, '#diagnosisSamplesList .diag-empty-copy'), /最近全局样本 2026-12-16 14:40:00（晚 1 小时 40 分）/);
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.locator('.chart-anchor').count(), 0);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 1);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').getAttribute('data-log-id'), 'L-T2-FAR');

      await page.locator('#diagnosisSampleSelect').selectOption('4');
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：采样点下拉/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /锚点 2026-12-16 15:55:00/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 1 / 5 点');
      assert.equal(await page.locator('[data-testid="diagnosis-samples-table"] tbody tr').count(), 1);
      assert.equal(await textOf(page, '#diagnosisLogList .diag-empty-title'), '窗口内无日志');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 0);
      await page.locator('#resetFilters').click();
    });

    await check('W03 默认对比：打开即见退化结论、CPU/内存变化与 3 次趋势', async () => {
      await page.reload();
      await waitReady(page);
      assert.equal(await page.locator('#compareBanner').isVisible(), true);
      assert.equal(await page.locator('#comparePanel').isHidden(), true);
      const banner = await innerTextOf(page, '#compareBannerSummary');
      assert.match(banner, /基线 #1 → 候选 #3/);
      assert.match(banner, /退化 2 项/);
      assert.match(banner, /新增失败 1（A-E-R1\/T-ECHO-02）/);
      assert.match(banner, /明显变慢 1（A-M-R2\/T-MEM-01）/);
      assert.match(banner, /持续失败 1（A-M-R2\/T-MEM-03）/);
      assert.match(banner, /恢复 1（A-M-R2\/T-MEM-02）/);
      assert.match(banner, /CPU 均值 44\.5%→55\.1%（\+10\.6 pp，超阈值 ≥8 pp）/);
      assert.match(banner, /CPU 峰值 50%→65%（\+15 pp，超阈值 ≥10 pp）/);
      assert.match(banner, /内存峰值 1,950 MB→2,350 MB（\+400 MB，\+20\.5%，超阈值 ≥15%）/);
      assert.match(banner, /当前工作台：内置合成样例/);
      assert.equal(await page.locator('.task-item').count(), 9);
      assert.equal(await textOf(page, '#taskCount'), '9 / 9 项');

      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.equal(await page.locator('#workbenchMain').isHidden(), true);
      assert.equal(await textOf(page, '#compareOpenBtn'), '返回工作台');
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.match(await innerTextOf(page, '#compareOrientation'), /基线 #1 → 候选 #3（时间正序）/);
      assert.match(await textOf(page, '#compareViewerContext'), /内置合成样例/);

      const runTexts = await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => ({
        id: item.dataset.runId,
        text: item.innerText.replace(/\s+/g, ' ').trim()
      })));
      assert.deepEqual(runTexts.map((item) => item.id), ['run-1', 'run-2', 'run-3']);
      assert.match(runTexts[0].text, /第 1 次（基线）/);
      assert.match(runTexts[0].text, /2026-12-16 17:00:00 · Asia\/Shanghai/);
      assert.match(runTexts[0].text, /合成样例 · 2026-12-16 17:00:00 · Asia\/Shanghai · 内置样例 samples\/runs\/run-1\.json/);
      assert.match(runTexts[1].text, /第 2 次/);
      assert.match(runTexts[1].text, /2026-12-16 17:45:00/);
      assert.match(runTexts[2].text, /第 3 次（候选）/);
      assert.match(runTexts[2].text, /2026-12-16 18:30:00/);

      const conclusion = await innerTextOf(page, '#compareConclusion');
      assert.match(conclusion, /发现 2 项退化（新增失败 1，明显变慢 1）/);
      assert.match(conclusion, /新增失败 1：A-E-R1\/T-ECHO-02/);
      assert.match(conclusion, /明显变慢 1：A-M-R2\/T-MEM-01/);
      assert.match(conclusion, /持续失败 1：A-M-R2\/T-MEM-03/);
      assert.match(conclusion, /恢复 1：A-M-R2\/T-MEM-02/);
      assert.match(conclusion, /新增 2：A-E-R1\/T-ECHO-04、H-R4\/T-H-R4-01/);
      assert.match(conclusion, /缺失 2：A-E-R1\/T-LEGACY-01、iOS-R0\/T-IOS-OLD/);
      assert.match(conclusion, /不可比较 2：A-E-R1\/T-ECHO-03、R-R3\/T-MAT-02/);
      assert.match(conclusion, /无显著变化 4/);

      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '超阈值');
      assert.equal(await textOf(page, '[data-testid="compare-memory-flag"]'), '超阈值');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-before"]'), '44.5%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-after"]'), '55.1%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '+10.6 pp');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /阈值 ≥8 pp · 超过阈值/);
      assert.equal(await textOf(page, '[data-testid="compare-cpu-peak-before"]'), '50%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-peak-after"]'), '65%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-peak-delta"]'), '+15 pp');
      assert.equal(await textOf(page, '[data-testid="compare-memory-before"]'), '1,950 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-after"]'), '2,350 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-delta"]'), '+400 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-relative"]'), '+20.5%');
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /阈值 ≥15% · 超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /基线 8 点 \/ 35 分，候选 8 点 \/ 35 分 · 样本点数、跨度与相对采样时刻一致，可作异常判定/);

      assert.equal(await page.locator('.compare-trend-svg').count(), 2);
      assert.equal(await page.locator('[data-testid="compare-trend-cpu-svg"] .compare-trend-point').count(), 6);
      assert.equal(await page.locator('[data-testid="compare-trend-memory-svg"] .compare-trend-point').count(), 3);
      await page.locator('.compare-trend-table summary').click();
      const metricRows = await page.locator('.compare-trend-table-el tbody tr').evaluateAll((rows) => rows.map((row) => row.innerText.replace(/\s+/g, ' ').trim()));
      assert.equal(metricRows.length, 3);
      assert.match(metricRows[0], /#1 · 合成运行组 · 第 1 次（基线）.*2026-12-16 17:00:00 · Asia\/Shanghai.*8 点 \/ 35 分.*44\.5%.*50%.*1,950 MB/);
      assert.match(metricRows[1], /#2 · 合成运行组 · 第 2 次.*8 点 \/ 35 分.*47\.4%.*56%.*2,120 MB/);
      assert.match(metricRows[2], /#3 · 合成运行组 · 第 3 次（候选）.*8 点 \/ 35 分.*55\.1%.*65%.*2,350 MB/);

      assert.equal(await page.locator('.compare-result-item').count(), 14);
      assert.match(await textOf(page, '#compareResultSummary'), /共 14 项 · 退化 2（新增失败 1 · 明显变慢 1） · 持续失败 1 · 恢复 1 · 新增 2 · 缺失 2 · 不可比较 2 · 无显著变化 4/);
      assert.deepEqual(await page.locator('.compare-result-item').evaluateAll((items) => items.slice(0, 6).map((item) => item.dataset.category)), [
        'new_failed', 'slower', 'persistent_failed', 'recovered', 'non_comparable', 'non_comparable'
      ]);
      const newFail = await innerTextOf(page, '.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-02"]');
      assert.match(newFail, /新增失败/);
      assert.match(newFail, /基线 #1 通过 400 ms/);
      assert.match(newFail, /候选 #3 失败 460 ms 失败日志 L-ECHO-02-R3/);
      assert.match(newFail, /\+60 ms（\+15%）/);
      const slower = await innerTextOf(page, '.compare-result-item[data-task-id="A-M-R2"][data-test-id="T-MEM-01"]');
      assert.match(slower, /明显变慢/);
      assert.match(slower, /200 ms → 520 ms · \+320 ms（\+160%） · 达到阈值（≥20% 且 ≥50 ms）/);
      const recovered = await innerTextOf(page, '.compare-result-item[data-task-id="A-M-R2"][data-test-id="T-MEM-02"]');
      assert.match(recovered, /恢复/);
      assert.match(recovered, /基线 #1 失败 600 ms 失败日志 L-MEM-02-R1/);
      assert.match(recovered, /候选 #3 通过 580 ms/);
      assert.match(recovered, /-20 ms（-3\.3%）/);
      assert.equal(await page.locator('.compare-result-item[data-test-id="T-COMMON-01"]').count(), 2);
      const commonTasks = await page.locator('.compare-result-item[data-test-id="T-COMMON-01"]').evaluateAll((items) => items.map((item) => item.dataset.taskId));
      assert.deepEqual(commonTasks, ['A-E-R1', 'R-R3']);
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="H-R4"][data-test-id="T-H-R4-01"]'), /仅候选存在（新增任务）/);
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="iOS-R0"][data-test-id="T-IOS-OLD"]'), /仅基线存在（缺失任务）/);
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-03"]'), /不判为退化/);
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="R-R3"][data-test-id="T-MAT-02"]'), /不判为恢复或改善/);
      assert.equal(/NaN|Infinity|undefined/.test(await innerTextOf(page, '#comparePanel')), false);
      await screenshot(page, 'desktop-compare-default.png');
    });

    await check('W03 对比筛查与交换：类别/线别/关键词重置及键盘交换', async () => {
      await page.locator('#compareCategory').selectOption('new_failed');
      assert.equal(await page.locator('.compare-result-item').count(), 1);
      assert.equal(await page.locator('.compare-result-item').getAttribute('data-task-id'), 'A-E-R1');
      assert.equal(await page.locator('.compare-result-item').getAttribute('data-test-id'), 'T-ECHO-02');
      assert.match(await textOf(page, '#compareResultSummary'), /显示 1 \/ 14 项/);
      await page.locator('#compareCategory').selectOption('slower');
      assert.equal(await page.locator('.compare-result-item').count(), 1);
      assert.equal(await page.locator('.compare-result-item').getAttribute('data-test-id'), 'T-MEM-01');
      await page.locator('#compareCategory').selectOption('all');
      await page.locator('#compareLine').selectOption('R');
      assert.equal(await page.locator('.compare-result-item').count(), 3);
      assert.equal(await page.locator('.compare-result-item[data-line="R"]').count(), 3);
      assert.match(await textOf(page, '#compareResultSummary'), /显示 3 \/ 14 项/);
      await page.locator('#compareLine').selectOption('all');
      await page.locator('#compareQuery').fill('T-COMMON-01');
      await page.waitForFunction(() => document.querySelectorAll('.compare-result-item').length === 2);
      assert.deepEqual(await page.locator('.compare-result-item').evaluateAll((items) => items.map((item) => item.dataset.taskId)), ['A-E-R1', 'R-R3']);
      assert.match(await textOf(page, '#compareResultSummary'), /显示 2 \/ 14 项/);
      await page.locator('#compareQuery').fill('完全不存在');
      await page.waitForFunction(() => document.querySelectorAll('.compare-result-item').length === 0);
      assert.equal(await textOf(page, '.compare-result-list .empty-title'), '没有符合筛选条件的对比项');
      await page.locator('.compare-result-list [data-action="compare-reset-filters"]').click();
      assert.equal(await page.locator('#compareCategory').inputValue(), 'all');
      assert.equal(await page.locator('#compareLine').inputValue(), 'all');
      assert.equal(await page.locator('#compareQuery').inputValue(), '');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'compareResetFilters');

      await page.locator('#compareSwapBtn').focus();
      await page.keyboard.press('Enter');
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-3');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-1');
      assert.match(await innerTextOf(page, '#compareOrientation'), /基线 #3 → 候选 #1（时间倒序 \/ 已交换）/);
      assert.match(await textOf(page, '#compareResultSummary'), /退化 1（新增失败 1 · 明显变慢 0）/);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-02"]').getAttribute('data-category'), 'recovered');
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-M-R2"][data-test-id="T-MEM-02"]').getAttribute('data-category'), 'new_failed');
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-M-R2"][data-test-id="T-MEM-01"]').getAttribute('data-category'), 'unchanged');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '-10.6 pp');
      assert.equal(await textOf(page, '[data-testid="compare-memory-delta"]'), '-400 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-relative"]'), '-17%');
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '阈值内');
      const banner = await innerTextOf(page, '#compareBannerSummary');
      assert.match(banner, /退化 1 项/);
      assert.match(banner, /新增失败 1（A-M-R2\/T-MEM-02）/);
      assert.match(banner, /恢复 1（A-E-R1\/T-ECHO-02）/);
      assert.match(banner, /CPU 均值 55\.1%→44\.5%（-10\.6 pp，阈值内 <8 pp）/);
      assert.match(banner, /内存峰值 2,350 MB→1,950 MB（-400 MB，-17%，阈值内 <15%）/);
      await page.keyboard.press('Enter');
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.match(await textOf(page, '#compareResultSummary'), /退化 2/);
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'abnormal');
    });

    await check('W03 可调规则：阈值变化、非法输入保护与恢复默认', async () => {
      await page.locator('#ruleDurationPct').fill('200');
      await page.locator('#ruleDurationPct').dispatchEvent('change');
      assert.match(await textOf(page, '#compareResultSummary'), /退化 1（新增失败 1 · 明显变慢 0）/);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-M-R2"][data-test-id="T-MEM-01"]').getAttribute('data-category'), 'unchanged');
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-M-R2"][data-test-id="T-MEM-01"]'), /未达变慢阈值/);

      await page.locator('#ruleCpuAvg').fill('11');
      await page.locator('#ruleCpuAvg').dispatchEvent('change');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /阈值内/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-peak-detail"]'), /超过阈值/);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '超阈值');

      await page.locator('#ruleMemoryPct').fill('25');
      await page.locator('#ruleMemoryPct').dispatchEvent('change');
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /阈值内/);
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await textOf(page, '[data-testid="compare-memory-flag"]'), '阈值内');

      await page.locator('#ruleCpuAvg').fill('');
      await page.locator('#ruleCpuAvg').dispatchEvent('change');
      assert.equal(await page.locator('#compareRuleError').isVisible(), true);
      assert.match(await textOf(page, '#compareRuleError'), /规则未更新：CPU 均值上升阈值不能为空/);
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /阈值内/);
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(/NaN|Infinity|undefined/.test(await innerTextOf(page, '#comparePanel')), false);

      await page.locator('#compareRulesResetBtn').click();
      assert.equal(await page.locator('#compareRuleError').isHidden(), true);
      assert.deepEqual(await page.locator('.rule-input').evaluateAll((inputs) => inputs.map((input) => input.value)), ['20', '50', '8', '10', '15']);
      assert.match(await textOf(page, '#compareResultSummary'), /退化 2（新增失败 1 · 明显变慢 1）/);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'abnormal');
    });

    await check('W03 零阈值：输入 0 仅正向增长命中，持平/下降不触发且说明一致', async () => {
      const caveat = await innerTextOf(page, '.compare-caveat');
      assert.match(caveat, /规则阈值可为 0/);
      assert.match(caveat, /必须实际正向增长（变化值 > 0）/);
      assert.match(caveat, /持平与下降永不触发/);
      assert.match(caveat, /阈值 0 表示任何正向增长均命中/);
      assert.match(caveat, /不按界面显示精度取整/);
      for (const selector of ['#ruleDurationPct', '#ruleDurationAbs', '#ruleCpuAvg', '#ruleCpuPeak', '#ruleMemoryPct']) {
        await page.locator(selector).fill('0');
        await page.locator(selector).dispatchEvent('change');
      }
      assert.equal(await page.locator('#compareRuleError').isHidden(), true);
      assert.deepEqual(await page.locator('.rule-input').evaluateAll((inputs) => inputs.map((input) => input.value)), ['0', '0', '0', '0', '0']);
      assert.match(await textOf(page, '#compareResultSummary'), /退化 3（新增失败 1 · 明显变慢 2）/);
      assert.match(await textOf(page, '#compareResultSummary'), /无显著变化 3/);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-01"]').getAttribute('data-category'), 'slower');
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-01"]'), /达到阈值（阈值 0：仅正向增长 >0 命中，≥0% 且 ≥0 ms）/);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-COMMON-01"]').getAttribute('data-category'), 'unchanged');
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-COMMON-01"]'), /阈值 0 下需正向增长，持平\/下降不触发/);
      assert.equal(await page.locator('.compare-result-item[data-task-id="R-R3"][data-test-id="T-MAT-01"]').getAttribute('data-category'), 'unchanged');
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '超阈值');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /阈值 0：仅变化 >0 时命中 · 正向增长，超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-peak-detail"]'), /阈值 0：仅变化 >0 时命中 · 正向增长，超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /阈值 0%：仅变化 >0 时命中 · 正向增长，超过阈值/);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /CPU 均值 44\.5%→55\.1%（\+10\.6 pp，超阈值：正向增长 >0）/);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /内存峰值 1,950 MB→2,350 MB（\+400 MB，\+20\.5%，超阈值：正向增长 >0）/);

      await page.locator('#compareCandidate').selectOption('run-1');
      await page.waitForFunction(() => document.querySelector('#compareResultSummary').textContent.includes('共 12 项'));
      assert.match(await textOf(page, '#compareResultSummary'), /共 12 项 · 退化 0（新增失败 0 · 明显变慢 0） · 持续失败 2 · 恢复 0 · 新增 0 · 缺失 0 · 不可比较 1 · 无显著变化 9/);
      assert.equal(await page.locator('.compare-result-item[data-category="slower"]').count(), 0);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-01"]').getAttribute('data-category'), 'unchanged');
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '未正向增长');
      assert.equal(await textOf(page, '[data-testid="compare-memory-flag"]'), '未正向增长');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /0 pp · 阈值 0：仅变化 >0 时命中 · 未正向增长（持平\/下降），不触发/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-peak-detail"]'), /0 pp · 阈值 0：仅变化 >0 时命中 · 未正向增长（持平\/下降），不触发/);
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /0 MB（0%） · 阈值 0%：仅变化 >0 时命中 · 未正向增长（持平\/下降），不触发/);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /CPU 均值 44\.5%→44\.5%（0 pp，未正向增长：变化 ≤ 0）/);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /内存峰值 1,950 MB→1,950 MB（0 MB，0%，未正向增长：变化 ≤ 0）/);

      await page.locator('#compareCandidate').selectOption('run-3');
      await page.waitForFunction(() => document.querySelectorAll('.compare-result-item').length === 14);
      await page.locator('#compareSwapBtn').click();
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-3');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-1');
      assert.match(await textOf(page, '#compareResultSummary'), /退化 1（新增失败 1 · 明显变慢 0）/);
      assert.equal(await page.locator('.compare-result-item[data-category="slower"]').count(), 0);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-01"]').getAttribute('data-category'), 'unchanged');
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-01"]'), /阈值 0 下需正向增长，持平\/下降不触发/);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '未正向增长');
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /未正向增长：变化 ≤ 0/);

      await page.locator('#compareSwapBtn').click();
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      await page.locator('#compareRulesResetBtn').click();
      assert.match(await textOf(page, '#compareResultSummary'), /共 14 项 · 退化 2（新增失败 1 · 明显变慢 1）/);
      assert.deepEqual(await page.locator('.rule-input').evaluateAll((inputs) => inputs.map((input) => input.value)), ['20', '50', '8', '10', '15']);
    });

    await check('W03 数值稳健 UI：小数恰好命中阈值且明显低于不误报', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      const base = loadFixture('tests/fixtures/compare-edge-a.json');
      const cand = loadFixture('tests/fixtures/compare-edge-b.json');
      base.meta.title = '小数稳健基线';
      base.meta.generatedAt = '2026-12-16T12:00:00Z';
      base.resources.samples = [
        { at: '2026-12-16T11:50:00Z', cpuPct: 24.3, memoryMB: 100.1 },
        { at: '2026-12-16T11:55:00Z', cpuPct: 24.3, memoryMB: 100.1 }
      ];
      cand.meta.title = '小数稳健候选';
      cand.meta.generatedAt = '2026-12-16T12:30:00Z';
      cand.resources.samples = [
        { at: '2026-12-16T12:20:00Z', cpuPct: 32.3, memoryMB: 115.115 },
        { at: '2026-12-16T12:25:00Z', cpuPct: 32.3, memoryMB: 115.115 }
      ];
      base.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = 250.1;
      cand.tasks.find((task) => task.id === 'A-E-X1').tests.find((test) => test.id === 'T-EDGE').durationMs = 300.12;
      await page.locator('#compareFileInput').setInputFiles([
        jsonPayload('decimal-base.json', base),
        jsonPayload('decimal-cand.json', cand)
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', 'decimal-base.json');
      for (const [selector, value] of [
        ['#ruleCpuAvg', '8'], ['#ruleCpuPeak', '8'], ['#ruleMemoryPct', '15'],
        ['#ruleDurationPct', '20'], ['#ruleDurationAbs', '50.02']
      ]) {
        await page.locator(selector).fill(value);
        await page.locator(selector).dispatchEvent('change');
      }
      assert.equal(await page.locator('#compareRuleError').isHidden(), true);
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '+8 pp');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /阈值 ≥8 pp · 超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-peak-detail"]'), /阈值 ≥8 pp · 超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /阈值 ≥15% · 超过阈值/);
      assert.equal(await textOf(page, '[data-testid="compare-memory-relative"]'), '+15%');
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'abnormal');
      const decimalEdgeRow = await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-EDGE"]');
      assert.match(decimalEdgeRow, /明显变慢/);
      assert.match(decimalEdgeRow, /达到阈值（≥20% 且 ≥50\.02 ms）/);

      for (const [selector, value] of [
        ['#ruleCpuAvg', '8.01'], ['#ruleCpuPeak', '8.01'], ['#ruleMemoryPct', '15.01'], ['#ruleDurationAbs', '50.03']
      ]) {
        await page.locator(selector).fill(value);
        await page.locator(selector).dispatchEvent('change');
      }
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /阈值内/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-peak-detail"]'), /阈值内/);
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /阈值内/);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'normal');
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-EDGE"]').getAttribute('data-category'), 'unchanged');
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-EDGE"]'), /未达变慢阈值/);

      const base22 = loadFixture('tests/fixtures/compare-edge-a.json');
      base22.meta.title = '小数 10pp 基线';
      base22.meta.generatedAt = '2026-12-16T12:00:00Z';
      base22.resources.samples = [
        { at: '2026-12-16T11:50:00Z', cpuPct: 22.3, memoryMB: 100.1 },
        { at: '2026-12-16T11:55:00Z', cpuPct: 22.3, memoryMB: 100.1 }
      ];
      await dismissCompareNotice(page);
      await page.locator('#compareFileInput').setInputFiles([
        jsonPayload('decimal-22-base.json', base22),
        jsonPayload('decimal-22-cand.json', cand)
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', 'decimal-22-base.json');
      await page.locator('#compareRulesResetBtn').click();
      for (const [selector, value] of [
        ['#ruleCpuAvg', '10'], ['#ruleCpuPeak', '10'], ['#ruleMemoryPct', '15'],
        ['#ruleDurationPct', '20'], ['#ruleDurationAbs', '50.02']
      ]) {
        await page.locator(selector).fill(value);
        await page.locator(selector).dispatchEvent('change');
      }
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '+10 pp');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /阈值 ≥10 pp · 超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-peak-detail"]'), /阈值 ≥10 pp · 超过阈值/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-flag"]'), /超阈值/);

      await page.reload();
      await waitReady(page);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
    });

    await check('W03 回归结果打开对应运行：失败日志与详情无跨运行错配', async () => {
      const openFromCompare = async (taskId, testId, role) => {
        await page.locator(`.compare-result-item[data-task-id="${taskId}"][data-test-id="${testId}"] button[data-role="${role}"]`).click();
        await page.waitForSelector('#workbenchMain:not([hidden])');
        await page.waitForSelector('#comparePanel', { state: 'hidden' });
      };
      const returnToCompare = async () => {
        await page.locator('#compareOpenBtn').click();
        await page.waitForSelector('#comparePanel:not([hidden])');
      };

      await openFromCompare('A-M-R2', 'T-MEM-03', 'baseline');
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #1 · 合成运行组 · 第 1 次（基线）/);
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 1 次（基线）/);
      assert.equal(await textOf(page, '#taskCount'), '4 / 4 项');
      assert.equal(await page.locator('.task-item').count(), 4);
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-M-R2');
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-MEM-03-R1');
      assert.equal(await page.locator('#logList .log-entry').count(), 2);
      assert.match(await innerTextOf(page, '#logList'), /合成运行 R1/);
      assert.equal(/L-MEM-03-R3/.test(await innerTextOf(page, '#logList')), false);
      assert.equal(await page.locator('.failure-card[data-failure-id="F-MEM-03-R1"]').count(), 1);
      assert.match(await textOf(page, '.failure-card[data-failure-id="F-MEM-03-R1"] .failure-test-ref'), /L-MEM-03-R1/);
      assert.equal(await page.locator('.task-item[data-task-id="iOS-R0"]').count(), 1);

      await returnToCompare();
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('.compare-result-item').count(), 14);

      await openFromCompare('A-M-R2', 'T-MEM-03', 'candidate');
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #3 · 合成运行组 · 第 3 次（候选）/);
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 3 次（候选）/);
      assert.equal(await textOf(page, '#taskCount'), '4 / 4 项');
      assert.equal(await page.locator('.task-item[data-task-id="H-R4"]').count(), 1);
      assert.equal(await page.locator('.task-item[data-task-id="iOS-R0"]').count(), 0);
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-MEM-03-R3');
      assert.equal(/L-MEM-03-R1/.test(await innerTextOf(page, '#logList')), false);
      assert.equal(await page.locator('.failure-card[data-failure-id="F-MEM-03-R3"]').count(), 1);
      assert.match(await textOf(page, '.failure-card[data-failure-id="F-MEM-03-R3"] .failure-test-ref'), /L-MEM-03-R3/);

      await returnToCompare();
      await openFromCompare('A-M-R2', 'T-MEM-02', 'baseline');
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #1 · 合成运行组 · 第 1 次（基线）/);
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-M-R2');
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-MEM-02-R1');
      assert.equal(await page.locator('.failure-card[data-failure-id="F-MEM-02-R1"]').count(), 1);

      await returnToCompare();
      await openFromCompare('A-M-R2', 'T-MEM-02', 'candidate');
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #3 · 合成运行组 · 第 3 次（候选）/);
      assert.equal(await page.locator('#logList .log-entry.is-focused').count(), 0);
      assert.equal(await page.locator('.failure-card').count(), 1);
      assert.equal(await page.locator('.failure-card[data-failure-id="F-MEM-02-R1"]').count(), 0);
      const passedTest = await page.locator('#taskDetail .test-item[data-test-id="T-MEM-02"]').evaluate((node) => ({
        status: node.dataset.status,
        active: document.activeElement === node
      }));
      assert.equal(passedTest.status, 'passed');
      assert.equal(passedTest.active, true);

      await returnToCompare();
      await openFromCompare('A-E-R1', 'T-ECHO-02', 'candidate');
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 3 次（候选）/);
      assert.equal(await textOf(page, '#detailIdBadge'), 'A-E-R1');
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-ECHO-02-R3');
      assert.equal(await page.locator('.failure-card[data-failure-id="F-ECHO-02-R3"]').count(), 1);
      assert.match(await textOf(page, '.failure-card[data-failure-id="F-ECHO-02-R3"] .failure-reason'), /合成运行 R3/);

      await returnToCompare();
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
    });

    await check('W03 峰值诊断：按所选运行打开对应 CPU/内存峰值，不混用采样', async () => {
      await page.locator('[data-testid="compare-cpu-card"] button[data-action="compare-peak"][data-role="candidate"]').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.equal(await page.locator('#comparePanel').isHidden(), true);
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #3 · 合成运行组 · 第 3 次（候选）/);
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 3 次（候选）/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：CPU 峰值/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /锚点 2026-12-16 18:25:00/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 3 / 8 点');
      const samplesText = await innerTextOf(page, '#diagnosisSamplesList');
      assert.match(samplesText, /18:25:00/);
      assert.match(samplesText, /65%/);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 1);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').getAttribute('data-log-id'), 'L-WARN-R3');
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'diagnosisPanel');

      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      await page.locator('[data-testid="compare-memory-card"] button[data-action="compare-peak"][data-role="baseline"]').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #1 · 合成运行组 · 第 1 次（基线）/);
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 1 次（基线）/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：内存峰值/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /锚点 2026-12-16 17:00:00/);
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '窗口内 2 / 8 点');
      const memorySamples = await innerTextOf(page, '#diagnosisSamplesList');
      assert.match(memorySamples, /17:00:00/);
      assert.match(memorySamples, /1,950 MB/);
      assert.equal(/2,350 MB/.test(memorySamples), false);
      assert.equal(await textOf(page, '#diagnosisLogList .diag-empty-title'), '窗口内无日志');
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 0);

      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
    });

    await check('W03 多份导入：乱序排序、错误/重复/上限原子拒绝、边界样例与恢复', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('samples/runs/run-3.json'),
        filePayload('samples/runs/run-1.json'),
        filePayload('samples/runs/run-2.json')
      ]);
      await waitCompareNotice(page, '已载入 3 份运行快照（仅内存，未替换当前工作台）', '#1 run-1.json');
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      assert.deepEqual(await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.dataset.runId)), ['run-1', 'run-2', 'run-3']);
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      assert.match(await innerTextOf(page, '#compareNotice'), /#1 run-1\.json → 合成运行组 · 第 1 次（基线） · 2026-12-16 17:00:00/);
      assert.match(await textOf(page, '#compareViewerContext'), /内置合成样例/);
      assert.equal(await page.locator('.task-item').count(), 9);

      const before = await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.innerText.replace(/\s+/g, ' ').trim()));
      await dismissCompareNotice(page);
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('samples/runs/run-1.json'),
        { name: 'corrupt.json', mimeType: 'application/json', buffer: Buffer.from('{ "schemaVersion": "1.0", ') }
      ]);
      await waitCompareNotice(page, '运行导入失败 · 当前对比未被替换', 'corrupt.json');
      assert.match(await innerTextOf(page, '#compareNotice'), /JSON 解析失败/);
      assert.deepEqual(await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.innerText.replace(/\s+/g, ' ').trim())), before);
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      await dismissCompareNotice(page);

      await page.locator('#compareFileInput').setInputFiles([
        filePayload('samples/runs/run-1.json'),
        filePayload('samples/runs/run-1.json', 'run-1-copy.json')
      ]);
      await waitCompareNotice(page, '运行导入失败 · 当前对比未被替换', 'run-1-copy.json');
      assert.match(await innerTextOf(page, '#compareNotice'), /内容重复/);
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      await dismissCompareNotice(page);

      const wrongVersion = loadFixture('samples/runs/run-1.json');
      wrongVersion.schemaVersion = '2.0';
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('samples/runs/run-1.json'),
        jsonPayload('v2.json', wrongVersion)
      ]);
      await waitCompareNotice(page, '运行导入失败 · 当前对比未被替换', 'v2.json');
      assert.match(await innerTextOf(page, '#compareNotice'), /不支持的数据格式版本/);
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      await dismissCompareNotice(page);

      await page.locator('#compareFileInput').setInputFiles(Array.from({ length: 7 }, (_, index) => jsonPayload(`r${index}.json`, {})));
      await waitCompareNotice(page, '运行导入失败 · 当前对比未被替换', '最多选择 6 份');
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      await dismissCompareNotice(page);

      await page.locator('#compareFileInput').setInputFiles([
        filePayload('samples/runs/run-1.json'),
        { name: 'large.json', mimeType: 'application/json', buffer: Buffer.alloc(1048608, 0x20) }
      ]);
      await waitCompareNotice(page, '运行导入失败 · 当前对比未被替换', 'large.json');
      assert.match(await innerTextOf(page, '#compareNotice'), /1 MiB/);
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      await dismissCompareNotice(page);

      await page.locator('#compareFileInput').setInputFiles(Array.from({ length: 5 }, (_, index) => ({
        name: `total-${index}.json`, mimeType: 'application/json', buffer: Buffer.alloc(900000, 0x20)
      })));
      await waitCompareNotice(page, '运行导入失败 · 当前对比未被替换', '总大小超过 4 MiB');
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      await dismissCompareNotice(page);

      await page.locator('#compareFileInput').setInputFiles([
        filePayload('tests/fixtures/compare-edge-b.json'),
        filePayload('tests/fixtures/compare-edge-a.json'),
        filePayload('tests/fixtures/compare-edge-c.json')
      ]);
      await waitCompareNotice(page, '已载入 3 份运行快照（仅内存，未替换当前工作台）', 'compare-edge-c.json');
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      const edgeRuns = await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.innerText.replace(/\s+/g, ' ').trim()));
      assert.match(edgeRuns[0], /#1.*边界基线 A/);
      assert.match(edgeRuns[0], /2026-12-16 20:00:00/);
      assert.match(edgeRuns[1], /边界候选 B/);
      assert.match(edgeRuns[2], /边界空采样 C/);
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.equal(await page.locator('.compare-result-item').count(), 8);
      assert.equal(await page.locator('.compare-result-item[data-category="missing"]').count(), 7);
      assert.equal(await page.locator('.compare-result-item[data-category="added"]').count(), 1);
      assert.match(await textOf(page, '#compareResultSummary'), /退化 0（新增失败 0 · 明显变慢 0）/);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'na');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'na');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '不可比较');
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /不可比较（候选无采样）/);
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-before"]'), '0%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-after"]'), '—');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '—');
      assert.equal(await textOf(page, '[data-testid="compare-memory-relative"]'), '—');
      assert.equal(await page.locator('[data-testid="compare-cpu-card"] button[data-action="compare-peak"][data-role="candidate"]').isDisabled(), true);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"] button[data-action="compare-peak"][data-role="baseline"]').isDisabled(), false);
      assert.equal(await page.locator('.compare-trend-point').count(), 6);
      assert.equal(/NaN|Infinity|undefined/.test(await innerTextOf(page, '#comparePanel')), false);
      const trendRows = await page.locator('.compare-trend-table-el tbody tr').evaluateAll((rows) => rows.map((row) => row.textContent.replace(/\s+/g, ' ').trim()));
      assert.match(trendRows[2], /0 点/);
      assert.match(trendRows[2], /—/);

      await page.locator('#compareCandidate').selectOption('run-2');
      await page.waitForFunction(() => document.querySelectorAll('.compare-result-item').length === 8 &&
        document.querySelector('#compareResultSummary').textContent.includes('退化 2'));
      assert.match(await textOf(page, '#compareResultSummary'), /退化 2（新增失败 1 · 明显变慢 1） · 持续失败 0 · 恢复 1 · 新增 1 · 缺失 1 · 不可比较 1 · 无显著变化 2/);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'abnormal');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'zero-baseline');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-before"]'), '0%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-after"]'), '25%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '+25 pp');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-peak-after"]'), '50%');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-peak-delta"]'), '+50 pp');
      assert.equal(await textOf(page, '[data-testid="compare-memory-before"]'), '0 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-after"]'), '100 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-delta"]'), '+100 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-relative"]'), '相对变化不适用（基线 0）');
      assert.equal(await textOf(page, '[data-testid="compare-memory-flag"]'), '相对变化不适用（基线峰值为 0）');
      assert.match(await textOf(page, '[data-testid="compare-memory-detail"]'), /不触发内存相对上升异常/);
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /可作异常判定/);
      assert.equal(await page.locator('.compare-result-item[data-test-id="T-DUP"]').count(), 2);
      const dupA = await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-DUP"]');
      const dupR = await innerTextOf(page, '.compare-result-item[data-task-id="R-X2"][data-test-id="T-DUP"]');
      assert.match(dupA, /同名任务/);
      assert.match(dupA, /无显著变化/);
      assert.match(dupR, /新增失败/);
      assert.match(dupR, /候选失败日志/);
      assert.match(dupR, /L-DUP-B/);
      const zeroRow = await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-ZERO"]');
      assert.match(zeroRow, /无显著变化/);
      assert.match(zeroRow, /基线 0 ms/);
      const edgeRow = await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-EDGE"]');
      assert.match(edgeRow, /明显变慢/);
      assert.match(edgeRow, /达到阈值（≥20% 且 ≥50 ms）/);
      assert.match(await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-SKIP"]'), /不判为恢复/);
      const recoveredEdge = await innerTextOf(page, '.compare-result-item[data-task-id="A-E-X1"][data-test-id="T-BASE-FAIL"]');
      assert.match(recoveredEdge, /恢复/);
      assert.match(recoveredEdge, /L-BASE-FAIL-A/);
      assert.equal(/NaN|Infinity|undefined/.test(await innerTextOf(page, '#comparePanel')), false);
      await screenshot(page, 'desktop-compare-edge.png');

      const mismatch = loadFixture('tests/fixtures/compare-edge-c.json');
      mismatch.meta.title = '采样不一致候选 D';
      mismatch.resources.samples = [
        { at: '2026-12-16T12:40:00Z', cpuPct: 90, memoryMB: 1000 },
        { at: '2026-12-16T12:45:00Z', cpuPct: 90, memoryMB: 9000 },
        { at: '2026-12-16T12:55:00Z', cpuPct: 90, memoryMB: 1000 }
      ];
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('tests/fixtures/compare-edge-a.json'),
        jsonPayload('mismatch.json', mismatch)
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', 'mismatch.json');
      assert.equal(await page.locator('.compare-run-item').count(), 2);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'review');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'review');
      assert.equal(await textOf(page, '[data-testid="compare-cpu-flag"]'), '需复核（采样条件不一致）');
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /样本点数不同（2 vs 3）/);
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /采样跨度不同/);
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /不作异常判定/);
      assert.equal(await textOf(page, '[data-testid="compare-cpu-avg-delta"]'), '+90 pp');
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-detail"]'), /仅展示差值，不作异常判定/);
      assert.equal(await textOf(page, '[data-testid="compare-memory-delta"]'), '+9,000 MB');
      assert.equal(await textOf(page, '[data-testid="compare-memory-relative"]'), '相对变化不适用（基线 0）');
      assert.equal(/超阈值/.test(await innerTextOf(page, '#compareResourceCards')), false);
      assert.equal(/NaN|Infinity|undefined/.test(await innerTextOf(page, '#comparePanel')), false);

      await page.locator('#compareRestoreBtn').click();
      await page.waitForFunction(() => document.querySelectorAll('.compare-run-item').length === 3 &&
        document.querySelector('#compareNoticeTitle').textContent.includes('已恢复内置合成运行组'));
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.deepEqual(await page.locator('.rule-input').evaluateAll((inputs) => inputs.map((input) => input.value)), ['20', '50', '8', '10', '15']);
      assert.equal(await page.locator('#compareCategory').inputValue(), 'all');
      assert.equal(await page.locator('.compare-result-item').count(), 14);

      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'samples', 'diagnosis-scenario.json'));
      await page.waitForFunction(() => document.querySelector('#taskCount').textContent === '3 / 3 项');
      assert.equal(await page.locator('#workbenchMain').isVisible(), true);
      assert.equal(await page.locator('#comparePanel').isHidden(), true);
      assert.match(await textOf(page, '#compareViewerContext'), /独立导入：diagnosis-scenario\.json/);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /当前工作台：独立导入：diagnosis-scenario\.json/);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.equal(await page.locator('.compare-run-item').count(), 3);
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      assert.match(await textOf(page, '#compareViewerContext'), /独立导入：diagnosis-scenario\.json/);
    });

    await check('W03 恶意输入：对比视图与运行详情仅纯文本展示且不执行', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('tests/fixtures/injection.json'),
        filePayload('samples/diagnosis-scenario.json')
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', '注入样例');
      assert.equal(await page.locator('.compare-run-item').count(), 2);
      const panelText = await innerTextOf(page, '#comparePanel');
      assert.match(panelText, /<img src=x onerror="window\.__w01Xss=3"> 任务标题/);
      assert.match(panelText, /<b onmouseover="window\.__w01Xss=7">测试名<\/b>/);
      assert.equal(await page.evaluate(() => window.__w01Xss), undefined);
      assert.equal(await page.locator('#comparePanel img, #comparePanel b, #comparePanel iframe, #comparePanel script').count(), 0);
      assert.equal(await page.locator('#comparePanel [onerror], #comparePanel [onmouseover]').count(), 0);
      assert.equal(await page.locator('.compare-result-item[data-task-id="A-INJ-01"][data-test-id="T-INJ-01"]').count(), 1);
      await page.locator('.compare-result-item[data-task-id="A-INJ-01"][data-test-id="T-INJ-01"] button[data-role="baseline"]').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      assert.equal(await page.evaluate(() => window.__w01Xss), undefined);
      assert.equal(await page.locator('#taskDetail img, #taskDetail b, #taskDetail script').count(), 0);
      assert.match(await textOf(page, '#datasetNote'), /<script>window\.__w01Xss=2<\/script> 合成注入测试字段/);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.equal(await page.evaluate(() => window.__w01Xss), undefined);
      assert.equal(await page.locator('#comparePanel img, #comparePanel b, #comparePanel iframe, #comparePanel script').count(), 0);
    });

    await check('W03 清除、恢复与查看对象隔离：无残留旧对比且工作台快照独立', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('.compare-result-item[data-task-id="A-E-R1"][data-test-id="T-ECHO-01"] button[data-role="baseline"]').click();
      await page.waitForSelector('#workbenchMain:not([hidden])');
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 1 次（基线）/);
      assert.equal(await textOf(page, '#taskCount'), '4 / 4 项');
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      assert.match(await textOf(page, '#compareViewerContext'), /运行 #1 · 合成运行组 · 第 1 次（基线）/);

      await page.locator('#compareCategory').selectOption('new_failed');
      await page.locator('#ruleCpuAvg').fill('11');
      await page.locator('#ruleCpuAvg').dispatchEvent('change');
      await page.locator('#compareClearBtn').click();
      await page.waitForFunction(() => !document.querySelector('#compareEmpty').hidden);
      assert.equal(await page.locator('#compareEmpty').isVisible(), true);
      assert.equal(await page.locator('#compareContent').isHidden(), true);
      assert.match(await innerTextOf(page, '#compareEmpty'), /对比运行组为空/);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /对比组为空 · 尚未载入运行快照/);
      assert.equal(await page.locator('#compareBannerRestoreBtn').isVisible(), true);
      assert.equal(await page.locator('#compareBaseline').isDisabled(), true);
      assert.equal(await page.locator('#compareCandidate').isDisabled(), true);
      assert.equal(await page.locator('#compareSwapBtn').isDisabled(), true);
      assert.equal(await page.locator('.compare-run-item').count(), 0);
      assert.equal(await page.locator('.compare-result-item').count(), 0);
      assert.match(await textOf(page, '#compareNoticeTitle'), /已清除对比运行组 · 当前工作台保持不变/);
      assert.match(await textOf(page, '#compareViewerContext'), /合成运行组 · 第 1 次（基线）（独立快照）/);
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 1 次（基线）/);
      assert.equal(await textOf(page, '#taskCount'), '4 / 4 项');

      await page.locator('#compareBannerRestoreBtn').click();
      await page.waitForFunction(() => document.querySelectorAll('.compare-run-item').length === 3 &&
        document.querySelector('#compareNoticeTitle').textContent.includes('已恢复内置合成运行组'));
      assert.equal(await page.locator('#compareContent').isVisible(), true);
      assert.equal(await page.locator('#compareBannerRestoreBtn').isHidden(), true);
      assert.equal(await page.locator('#compareBaseline').inputValue(), 'run-1');
      assert.equal(await page.locator('#compareCandidate').inputValue(), 'run-3');
      assert.deepEqual(await page.locator('.rule-input').evaluateAll((inputs) => inputs.map((input) => input.value)), ['20', '50', '8', '10', '15']);
      assert.equal(await page.locator('#compareCategory').inputValue(), 'all');
      assert.equal(await page.locator('#compareQuery').inputValue(), '');
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      assert.match(await textOf(page, '#compareViewerContext'), /独立快照/);
      assert.equal(await page.locator('#compareNoticeList li').count(), 3);
      await page.locator('#compareBackBtn').click();
      assert.equal(await page.locator('#workbenchMain').isVisible(), true);
      assert.match(await textOf(page, '#datasetNote'), /^合成运行组 · 第 1 次（基线）/);
      assert.equal(await textOf(page, '#taskCount'), '4 / 4 项');
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'compareOpenBtn');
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

      await page.locator('#diagnoseFullEntryBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.equal(await textOf(page, '#diagnosisSamplesMeta'), '全时段 0 点');
      assert.equal(await textOf(page, '#diagnosisSamplesSummary'), '暂无可用采样统计');
      assert.equal(await textOf(page, '#diagnosisSamplesList .diag-empty-title'), '暂无资源采样数据');
      assert.equal(await textOf(page, '#diagnosisLogList .diag-empty-title'), '暂无日志数据');
      assert.match(await textOf(page, '#diagnosisLogsMeta'), /^筛选范围 · 全时段 0 条/);
      assert.equal(await page.locator('.chart-band').count(), 0);

      await page.locator('.task-list [data-action="restore-sample"]').click();
      await page.waitForFunction(() => document.querySelectorAll('.task-item').length === 9);
      assert.equal(await textOf(page, '#sourceText'), '来源：合成样例');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'A-E-01');
      assert.equal(await page.locator('#logList .log-entry').count(), 4);
      assert.equal(await page.locator('#resourceCharts .chart-card').count(), 2);
      assert.equal(await page.locator('#diagnosisPanel').isVisible(), false);
      assert.equal(await page.locator('.chart-band').count(), 0);
      assert.equal(await page.locator('.chart-anchor').count(), 0);
      assert.equal(await page.locator('#diagnosisSampleSelect').inputValue(), '');
      assert.equal(await page.locator('#diagnosisWindow').inputValue(), '5');
    });

    await check('W04 实测回执单份：W 标注、真实 36 项、脱敏日志与 W02 诊断', async () => {
      await page.setViewportSize({ width: 1440, height: 1000 });
      await page.reload();
      await waitReady(page);
      assert.equal(await page.locator('#w04Badge').isHidden(), true);
      assert.equal(await page.locator('#lineTabs button[data-line="W"]').count(), 0);

      const receiptRel = 'evidence/w04-real-run-1.json';
      const receipt = loadFixture(receiptRel);
      const sentinels = loadFixture('tests/fixtures/w04/privacy-sentinels.json').sentinels;
      const raw = fs.readFileSync(path.join(ROOT, receiptRel), 'utf8');
      for (const sentinel of sentinels) assert.equal(raw.includes(sentinel), false);
      await page.locator('#fileInput').setInputFiles(path.join(ROOT, receiptRel));
      await page.waitForFunction(() => document.querySelector('#sourceText').textContent === '来源：本地脱敏回执' &&
        document.querySelector('#w04Badge').hidden === false &&
        document.querySelectorAll('.task-item').length === 3);
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'redacted-local');
      const badge = await innerTextOf(page, '#w04Badge');
      assert.match(badge, /W 工作台自检/);
      assert.match(badge, /非 A\/R\/H\/iOS 真实运行/);
      assert.equal(await page.locator('#w04Badge').getAttribute('data-target'), 'W-UNIT');
      const badgeTitle = await page.locator('#w04Badge').getAttribute('title');
      assert.match(badgeTitle, /target-test-process/);
      assert.match(badgeTitle, /logical-cpu-capacity-share/);
      assert.match(badgeTitle, /RSS 单位 MB/);
      assert.equal(badgeTitle.includes('MiB'), false);
      assert.match(badgeTitle, /采样 100ms/);
      const note = await textOf(page, '#datasetNote');
      assert.match(note, /W04 本机实测/);
      assert.match(note, /W 线工作台自检/);
      assert.match(note, /非 A\/R\/H\/iOS 真实运行/);
      assert.match(note, /CPU%=占本机逻辑核容量/);
      assert.match(note, /RSS=MB/);
      assert.match(note, /1,000,000 字节|十进制/);
      assert.match(note, /短任务不补点/);
      assert.match(await textOf(page, '#kpiTotalNote'), /W 3（工作台自检）/);
      assert.equal(await page.locator('.task-item').count(), 3);
      assert.deepEqual(await page.locator('.task-item').evaluateAll((items) => items.map((item) => item.dataset.taskId)), ['W-UNIT-01', 'W-UNIT-02', 'W-UNIT-03']);
      assert.equal(await page.locator('.task-item[data-line="W"]').count(), 3);
      assert.deepEqual(await page.locator('.task-item .line-chip').evaluateAll((chips) => chips.map((chip) => chip.textContent.trim())), ['W', 'W', 'W']);
      assert.equal(await page.locator('#lineTabs button[data-line="W"]').count(), 1);
      assert.equal(await textOf(page, '#lineTabs button[data-line="W"] [data-count-for="W"]'), '3');
      assert.equal(await textOf(page, '#taskCount'), '3 / 3 项');
      assert.equal(await textOf(page, '[data-testid="kpi-pass"]'), '100%');
      assert.match(await textOf(page, '[data-testid="kpi-total"] ~ .kpi-note'), /W 3（工作台自检）/);
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'W-UNIT-01');
      assert.equal(await page.locator('#taskDetail .test-item').count(), 12);
      assert.match(await textOf(page, '#taskDetail .detail-meta'), /线别 W/);
      assert.match(await textOf(page, '#taskDetail .detail-meta'), /测试 12/);
      assert.equal(await page.locator('#taskDetail .failure-card').count(), 0);

      await page.locator('#lineTabs button[data-line="W"]').click();
      assert.equal(await page.locator('#lineTabs button[data-line="W"]').getAttribute('aria-pressed'), 'true');
      assert.equal(await page.locator('.task-item').count(), 3);
      await page.locator('#lineTabs button[data-line="all"]').click();
      await page.locator('.task-item[data-task-id="W-UNIT-02"]').click();
      assert.equal(await page.locator('#taskDetail .test-item').count(), 12);
      assert.equal(await textOf(page, '#scopeTaskCount'), '12');
      await page.locator('.task-item[data-task-id="W-UNIT-03"]').click();
      assert.equal(await page.locator('#taskDetail .test-item').count(), 12);
      assert.equal(await textOf(page, '#scopeTaskCount'), '12');
      await page.locator('.task-item[data-task-id="W-UNIT-01"]').click();
      assert.equal(await page.locator('#taskDetail .test-item').count(), 12);
      assert.equal(await textOf(page, '#scopeTaskCount'), '12');
      assert.equal(await textOf(page, '#scopeAllCount'), '36');
      assert.equal(await page.locator('#logList .log-entry').count(), 12);
      assert.match(await textOf(page, '#resourceWindow'), new RegExp('^最近 \\d+(\\.\\d+)? (毫秒|秒) · ' + receipt.resources.samples.length + ' 个采样点$'));
      assert.match(await textOf(page, '#resourceWindow'), /毫秒/);
      const axisInfo = await page.locator('[data-testid="chart-cpu"] .chart-axis-label').evaluateAll((nodes) => nodes.map((node) => {
        const rect = node.getBoundingClientRect();
        return { text: node.textContent, left: rect.left, right: rect.right };
      }).filter((item) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(item.text)));
      assert.equal(axisInfo.length, 2);
      assert.notEqual(axisInfo[0].text, axisInfo[1].text);
      assert.equal(axisInfo[0].right <= axisInfo[1].left + 1, true);
      const tableTimes = await page.locator('[data-testid="resource-table"] tbody tr td:first-child').evaluateAll((cells) => cells.map((cell) => cell.textContent.trim()));
      assert.equal(tableTimes.length, receipt.resources.samples.length);
      assert.equal(tableTimes.every((text) => /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}$/.test(text)), true);
      assert.notEqual(tableTimes[0], tableTimes[1]);
      const sampleOptions = await page.locator('#diagnosisSampleSelect option').evaluateAll((options) => options.slice(1).map((option) => option.textContent));
      assert.equal(sampleOptions.length, receipt.resources.samples.length);
      assert.equal(sampleOptions.every((text) => /\d{2}:\d{2}:\d{2}\.\d{3}/.test(text)), true);
      const logTimes = await page.locator('#logList .log-time').evaluateAll((nodes) => nodes.map((node) => node.textContent));
      assert.equal(logTimes.every((text) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(text)), true);
      assert.equal(logTimes[0], receipt.logs[0].at.slice(11, 23));
      assert.equal(new Set(logTimes).size >= 2, true);
      const logText = await innerTextOf(page, '#logList');
      assert.match(logText, /脱敏事件：测试通过/);
      assert.equal(/\/Volumes\/|unit\.test\.mjs|w04-real-run/.test(logText), false);
      assert.equal(await page.locator('[data-testid="chart-cpu"] .chart-point').count(), receipt.resources.samples.length);
      assert.equal(await page.locator('[data-testid="chart-memory"] .chart-point').count(), receipt.resources.samples.length);

      await page.locator('#peakCpuBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：CPU 峰值/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), new RegExp('窗口内 ' + receipt.resources.samples.length + ' / ' + receipt.resources.samples.length + ' 点'));
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /\d{2}:\d{2}:\d{2}\.\d{3}/);
      const diagSampleTimes = await page.locator('[data-testid="diagnosis-samples-table"] .diag-time').evaluateAll((nodes) => nodes.map((node) => node.textContent));
      assert.equal(diagSampleTimes.length, receipt.resources.samples.length);
      assert.equal(diagSampleTimes.every((text) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(text)), true);
      assert.match(await innerTextOf(page, '#diagnosisSamplesList'), /毫秒/);
      assert.equal(await page.locator('#diagnosisLogList .diag-time').evaluateAll((nodes) => nodes.every((node) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(node.textContent))), true);
      assert.match(await innerTextOf(page, '#diagnosisLogList'), /毫秒/);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), receipt.logs.length);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /CPU/);
      assert.equal(await page.locator('#w04Badge').isVisible(), true);
      await screenshot(page, 'desktop-w04-real.png');
    });

    await check('W04 实测回执对比：两份真实快照导入、36 项稳定对齐、资源口径与趋势', async () => {
      await page.reload();
      await waitReady(page);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      const run1 = loadFixture('evidence/w04-real-run-1.json');
      const run2 = loadFixture('evidence/w04-real-run-2.json');
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('evidence/w04-real-run-1.json'),
        filePayload('evidence/w04-real-run-2.json')
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', '#1 w04-real-run-1.json');
      assert.equal(await page.locator('.compare-run-item').count(), 2);
      const runTexts = await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.innerText.replace(/\s+/g, ' ').trim()));
      assert.match(runTexts[0], /基线/);
      assert.match(runTexts[0], /本地脱敏回执/);
      assert.match(runTexts[0], /W 自检/);
      assert.match(runTexts[0], /W 工作台自检（非 A\/R\/H\/iOS）/);
      assert.match(runTexts[0], /2026-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} · UTC/);
      assert.match(runTexts[1], /候选/);
      assert.match(runTexts[1], /本地脱敏回执/);
      assert.match(runTexts[1], /W 自检/);
      assert.match(runTexts[1], /2026-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} · UTC/);
      assert.match(await textOf(page, '#compareBaseline option:checked'), /^\[W\] #1/);
      assert.match(await textOf(page, '#compareCandidate option:checked'), /^\[W\] #2/);
      assert.match(await innerTextOf(page, '#compareOrientation'), /基线 #1 → 候选 #2（时间正序）/);
      assert.equal(await page.locator('#compareContent').isVisible(), true);
      assert.equal(await page.locator('.compare-result-item').count(), 36);
      assert.equal(await page.locator('.compare-result-item[data-line="W"]').count(), 36);
      assert.deepEqual(await page.locator('.compare-result-item .line-chip').evaluateAll((chips) => Array.from(new Set(chips.map((chip) => chip.textContent.trim())))), ['W']);
      const items = await page.locator('.compare-result-item').evaluateAll((nodes) => nodes.map((node) => ({
        taskId: node.dataset.taskId,
        testId: node.dataset.testId,
        category: node.dataset.category,
        text: node.innerText.replace(/\s+/g, ' ').trim()
      })));
      assert.equal(items.filter((item) => item.taskId === 'W-UNIT-01').length, 12);
      assert.equal(items.filter((item) => item.taskId === 'W-UNIT-02').length, 12);
      assert.equal(items.filter((item) => item.taskId === 'W-UNIT-03').length, 12);
      assert.equal(new Set(items.map((item) => item.testId)).size, 36);
      assert.equal(items.every((item) => item.category === 'unchanged' || item.category === 'slower'), true);
      assert.equal(items.some((item) => item.text.includes('基线 #1') && item.text.includes('候选 #2')), true);
      const summary = await innerTextOf(page, '#compareResultSummary');
      const summaryMatch = summary.match(/共 36 项 · 退化 (\d+)（新增失败 (\d+) · 明显变慢 (\d+)） · 持续失败 (\d+) · 恢复 (\d+) · 新增 (\d+) · 缺失 (\d+) · 不可比较 (\d+) · 无显著变化 (\d+)/);
      assert.ok(summaryMatch, summary);
      assert.equal(summaryMatch[2], '0');
      assert.equal(summaryMatch[4], '0');
      assert.equal(summaryMatch[5], '0');
      assert.equal(summaryMatch[6], '0');
      assert.equal(summaryMatch[7], '0');
      assert.equal(summaryMatch[8], '0');
      assert.equal(Number(summaryMatch[3]) + Number(summaryMatch[9]), 36);
      assert.equal(await page.locator('#compareLineWOption').evaluate((el) => el.hidden), false);
      await page.locator('#compareLine').selectOption('W');
      assert.equal(await page.locator('.compare-result-item').count(), 36);
      await page.locator('#compareLine').selectOption('all');

      const cards = await innerTextOf(page, '#compareResourceCards');
      assert.equal(/NaN|Infinity|undefined/.test(cards), false, cards);
      assert.match(cards, new RegExp('基线 ' + run1.resources.samples.length + ' 点'));
      assert.match(cards, new RegExp('候选 ' + run2.resources.samples.length + ' 点'));
      assert.match(cards, /基线 .* 点.*候选 .* 点/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-before"]'), /^\d+(\.\d+)?%$/);
      assert.match(await textOf(page, '[data-testid="compare-cpu-avg-after"]'), /^\d+(\.\d+)?%$/);
      assert.match(await textOf(page, '[data-testid="compare-memory-before"]'), /^[\d,]+(\.\d+)? MB$/);
      assert.match(await textOf(page, '[data-testid="compare-memory-after"]'), /^[\d,]+(\.\d+)? MB$/);
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /可作异常判定|不一致（.*），仅展示差值，不作异常判定/);
      assert.match(await textOf(page, '[data-testid="compare-sampling-note"]'), /毫秒/);
      assert.equal((await innerTextOf(page, '#compareResourceCards')).includes('MiB'), false);
      const cpuFlag = await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag');
      const memFlag = await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag');
      assert.equal(['review', 'normal', 'abnormal'].includes(cpuFlag), true, cpuFlag);
      assert.equal(['review', 'normal', 'abnormal'].includes(memFlag), true, memFlag);
      if (cpuFlag === 'review' || memFlag === 'review') {
        assert.equal(/超阈值/.test(cards), false);
        assert.match(await textOf(page, '[data-testid="compare-cpu-flag"]'), /需复核|阈值内|超阈值/);
      }
      assert.equal(await page.locator('.compare-trend-svg').count(), 2);
      assert.equal(await page.locator('[data-testid="compare-trend-cpu-svg"] .compare-trend-point').count(), 4);
      assert.equal(await page.locator('[data-testid="compare-trend-memory-svg"] .compare-trend-point').count(), 2);
      await page.locator('.compare-trend-table summary').click();
      const trendRows = await page.locator('.compare-trend-table-el tbody tr').evaluateAll((rows) => rows.map((row) => row.innerText.replace(/\s+/g, ' ').trim()));
      assert.equal(trendRows.length, 2);
      assert.match(trendRows[0], /#1 .*W04 本机实测/);
      assert.match(trendRows[1], /#2 .*W04 本机实测/);
      assert.match(trendRows[0], /2026-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} · UTC/);
      assert.equal(/NaN|Infinity|undefined/.test(trendRows.join(' ')), false);
      await screenshot(page, 'desktop-w04-compare.png');
    });

    await check('W04 失败夹具：失败定位、跳过状态、W 标注与虚构哨兵不外泄', async () => {
      await page.reload();
      await waitReady(page);
      const sentinels = loadFixture('tests/fixtures/w04/privacy-sentinels.json').sentinels;
      const raw = fs.readFileSync(path.join(ROOT, 'evidence/w04-fixture-fail.json'), 'utf8');
      for (const sentinel of sentinels) assert.equal(raw.includes(sentinel), false);
      const receipt = loadFixture('evidence/w04-fixture-fail.json');
      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'evidence/w04-fixture-fail.json'));
      await page.waitForFunction(() => {
        const note = document.querySelector('#datasetNote');
        return note && note.textContent.includes('W04 受控合成夹具') &&
          document.querySelector('#w04Badge').hidden === false &&
          document.querySelectorAll('.task-item').length === 1;
      });
      assert.equal(await page.locator('#sourcePill').getAttribute('data-source'), 'synthetic');
      assert.equal(await page.locator('#w04Badge').isVisible(), true);
      assert.match(await innerTextOf(page, '#w04Badge'), /W 受控合成夹具/);
      assert.match(await innerTextOf(page, '#w04Badge'), /非真实项目运行/);
      assert.equal(await page.locator('#w04Badge').getAttribute('data-kind'), 'synthetic-fixture');
      assert.match(await page.locator('#w04Badge').getAttribute('title'), /RSS 单位 MB/);
      assert.match(await textOf(page, '#kpiTotalNote'), /W 1（受控合成夹具）/);
      assert.match(await textOf(page, '#datasetNote'), /受控合成夹具实测/);
      assert.match(await textOf(page, '#datasetNote'), /非真实项目运行/);
      assert.equal(await textOf(page, '#taskCount'), '1 / 1 项');
      assert.equal(await textOf(page, '[data-testid="kpi-pass"]'), '50%');
      assert.match(await textOf(page, '[data-testid="kpi-pass"] ~ .kpi-note'), /1 通过 · 1 失败 · 0 运行 · 1 跳过/);
      assert.equal(await page.locator('.task-item[data-task-id="W-FIXTURE"]').getAttribute('data-status'), 'failed');
      assert.equal(await page.locator('.task-item[data-task-id="W-FIXTURE"]').getAttribute('data-line'), 'W');
      assert.equal(await page.locator('.task-item .line-chip').first().textContent(), 'W');
      assert.equal(await page.locator('.task-item[aria-current="true"]').getAttribute('data-task-id'), 'W-FIXTURE');
      assert.equal(await page.locator('#taskDetail .test-item').count(), 3);
      assert.equal(await page.locator('#taskDetail .test-item[data-test-id="T-W04-FIX-001"]').getAttribute('data-status'), 'passed');
      assert.equal(await page.locator('#taskDetail .test-item[data-test-id="T-W04-FIX-002"]').getAttribute('data-status'), 'failed');
      assert.equal(await page.locator('#taskDetail .test-item[data-test-id="T-W04-FIX-003"]').getAttribute('data-status'), 'skipped');
      assert.equal(await page.locator('#taskDetail .failure-card').count(), 1);
      const failureText = await innerTextOf(page, '#taskDetail .failure-card');
      assert.match(failureText, /受控测试失败/);
      assert.match(failureText, /脱敏丢弃/);
      assert.match(failureText, /w04:\/\/W-FIXTURE\/T-W04-FIX-002/);
      assert.equal(/Error:|SYNTH|\/SYNTHETIC\/|raw-stdout|raw-stderr/.test(failureText), false);
      await page.locator('#taskDetail .failure-card .btn-locate').click();
      await page.waitForSelector('#logList .log-entry.is-focused');
      assert.equal(await page.locator('#logList .log-entry.is-focused').getAttribute('data-log-id'), 'L-W04-FIX-002');
      assert.match(await innerTextOf(page, '#locatorText'), /w04:\/\/W-FIXTURE\/T-W04-FIX-002/);
      assert.equal(await page.locator('#logList .log-entry').count(), 3);
      assert.equal(await page.locator('#logList .log-time').evaluateAll((nodes) => nodes.every((node) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(node.textContent))), true);
      const logText = await innerTextOf(page, '#logList');
      assert.match(logText, /脱敏事件：测试通过 合成通过用例/);
      assert.match(logText, /脱敏事件：测试失败 合成失败用例（错误详情已丢弃）/);
      assert.match(logText, /脱敏事件：测试跳过 合成跳过用例/);
      await screenshot(page, 'desktop-w04-failure.png');
      await page.locator('#peakMemoryBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：内存峰值/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /\d{2}:\d{2}:\d{2}\.\d{3}/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), new RegExp('窗口内 ' + receipt.resources.samples.length + ' / ' + receipt.resources.samples.length + ' 点'));
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 3);
      assert.equal(await page.locator('#diagnosisLogList .diag-time').evaluateAll((nodes) => nodes.every((node) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(node.textContent))), true);
      assert.match(await innerTextOf(page, '#diagnosisLogList'), /毫秒/);
      const bodyText = await page.evaluate(() => document.body.innerText);
      for (const sentinel of sentinels) assert.equal(bodyText.includes(sentinel), false);
      assert.equal(/\/Volumes\/|\/Users\/|privacy-fixture/.test(bodyText), false);
    });

    await check('W04 单位与采集口径：旧 MiB 拒绝、混合与配置差异对比需复核且统一 MB', async () => {
      await page.reload();
      await waitReady(page);
      const real1 = loadFixture('evidence/w04-real-run-1.json');
      const real2 = loadFixture('evidence/w04-real-run-2.json');

      const oldMiB = JSON.parse(JSON.stringify(real1));
      oldMiB.meta.collection.rssUnit = 'MiB';
      await page.locator('#fileInput').setInputFiles(jsonPayload('w04-old-mib.json', oldMiB));
      await page.waitForSelector('#alertBanner:not([hidden])');
      assert.equal(await textOf(page, '#alertTitle'), '导入失败 · 当前数据保持不变');
      const alertText = await innerTextOf(page, '#alertBanner');
      assert.match(alertText, /rssUnit/);
      assert.match(alertText, /MB/);
      assert.match(alertText, /MiB|重新采集/);
      assert.equal(await page.locator('#w04Badge').isHidden(), true);
      assert.equal(await textOf(page, '#taskCount'), '9 / 9 项');
      await page.locator('#alertDismiss').click();

      const syntheticControl = JSON.parse(JSON.stringify(real1));
      delete syntheticControl.meta.collection;
      syntheticControl.meta.source = 'synthetic';
      syntheticControl.meta.title = '对照：无采集元数据的合成快照';
      syntheticControl.meta.note = '对照合成快照（无 W04 采集元数据），用于验证混合对比需复核。';
      syntheticControl.meta.generatedAt = new Date(Date.parse(real1.meta.generatedAt) - 1000).toISOString();
      syntheticControl.tasks.forEach((task) => { task.line = 'A'; });
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      await page.locator('#compareFileInput').setInputFiles([
        jsonPayload('control-no-collection.json', syntheticControl),
        filePayload('evidence/w04-real-run-1.json')
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', 'control-no-collection.json');
      assert.equal(await page.locator('.compare-result-item').count(), 36);
      let cards = await innerTextOf(page, '#compareResourceCards');
      let samplingNote = await textOf(page, '[data-testid="compare-sampling-note"]');
      assert.match(samplingNote, /采集口径不一致（仅候选为 W04 本地采集）/);
      assert.match(samplingNote, /仅展示差值，不作异常判定/);
      assert.equal(samplingNote.includes('MiB'), false);
      assert.match(cards, /需复核（采样条件不一致）/);
      assert.equal(/超阈值/.test(cards), false);
      assert.match(cards, /MB/);
      assert.equal(cards.includes('MiB'), false);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'review');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'review');

      await dismissCompareNotice(page);
      const diffCores = JSON.parse(JSON.stringify(real2));
      diffCores.meta.collection.logicalCpus = diffCores.meta.collection.logicalCpus + 1;
      await page.locator('#compareFileInput').setInputFiles([
        filePayload('evidence/w04-real-run-1.json'),
        jsonPayload('w04-diff-cores.json', diffCores)
      ]);
      await waitCompareNotice(page, '已载入 2 份运行快照（仅内存，未替换当前工作台）', 'w04-diff-cores.json');
      assert.equal(await page.locator('.compare-result-item').count(), 36);
      samplingNote = await textOf(page, '[data-testid="compare-sampling-note"]');
      assert.match(samplingNote, /逻辑核数不同/);
      assert.match(samplingNote, /仅展示差值，不作异常判定/);
      cards = await innerTextOf(page, '#compareResourceCards');
      assert.match(cards, /需复核（采样条件不一致）/);
      assert.equal(/超阈值/.test(cards), false);
      assert.match(cards, /MB/);
      assert.equal(cards.includes('MiB'), false);
      assert.equal(await page.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'review');
      assert.equal(await page.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'review');
      const runTexts = await page.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.innerText.replace(/\s+/g, ' ').trim()));
      assert.equal(runTexts.length, 2);
      assert.equal(runTexts.every((text) => /W 自检/.test(text) && /W04 本机实测/.test(text)), true);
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

    await check('W02 窄屏联合诊断：面板可滚动到达、单列布局、无横向溢出，窗口可调', async () => {
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.locator('#peakCpuBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      const layout = await page.evaluate(() => {
        const panel = document.querySelector('#diagnosisPanel');
        const panelRect = panel.getBoundingClientRect();
        const sections = Array.from(document.querySelectorAll('#diagnosisPanel .diagnosis-section')).map((section) => {
          const rect = section.getBoundingClientRect();
          return { x: rect.x, y: rect.y, width: rect.width, height: rect.height };
        });
        return {
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          panelTop: panelRect.top,
          panelLeft: panelRect.left,
          panelRight: panelRect.right,
          sections,
          sampleTableWrapWidth: document.querySelector('.diagnosis-table-wrap').getBoundingClientRect().width,
          sampleTableFits: document.querySelector('.diagnosis-table-wrap').scrollWidth <= document.querySelector('.diagnosis-table-wrap').clientWidth + 1
        };
      });
      assert.equal(layout.innerWidth, 390);
      assert.equal(layout.scrollWidth <= layout.innerWidth + 1, true, 'scrollWidth=' + layout.scrollWidth);
      assert.equal(layout.panelTop >= -2 && layout.panelTop < 844, true, 'panelTop=' + layout.panelTop);
      assert.equal(layout.panelLeft >= 0 && layout.panelRight <= layout.innerWidth + 1, true);
      assert.equal(layout.sections.length, 2);
      assert.equal(layout.sections[1].y >= layout.sections[0].y + layout.sections[0].height - 1, true);
      assert.equal(layout.sections[0].width <= layout.innerWidth - 24, true);
      assert.equal(layout.sampleTableWrapWidth <= layout.innerWidth - 48, true);
      assert.equal(layout.sampleTableFits, true);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：CPU 峰值/);
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), /窗口内 3 \/ 12 点/);
      assert.equal(await page.locator('#diagnosisLogList .diagnosis-log-item').count(), 10);
      assert.equal(await page.locator('.chart-band').count(), 2);
      await screenshot(page, 'narrow-diagnosis.png');
      await page.locator('#diagnosisWindow').selectOption('10');
      assert.match(await textOf(page, '#diagnosisSamplesMeta'), /窗口内 5 \/ 12 点/);
      const overflow = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth
      }));
      assert.equal(overflow.scrollWidth <= overflow.innerWidth + 1, true);
    });

    await check('W03 窄屏对比：390px 无横向溢出、单列布局、规则与筛查可用', async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.reload();
      await waitReady(page);
      assert.equal(await page.locator('#compareBanner').isVisible(), true);
      const initial = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        bodyScrollWidth: document.body.scrollWidth,
        innerWidth: window.innerWidth
      }));
      assert.equal(initial.scrollWidth <= initial.innerWidth + 1, true, 'scrollWidth=' + initial.scrollWidth);
      assert.equal(initial.bodyScrollWidth <= initial.innerWidth + 1, true, 'bodyScrollWidth=' + initial.bodyScrollWidth);
      await page.locator('#compareOpenBtn').click();
      await page.waitForSelector('#comparePanel:not([hidden])');
      const layout = await page.evaluate(() => {
        const rect = (selector) => {
          const r = document.querySelector(selector).getBoundingClientRect();
          return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom };
        };
        const rects = (selector) => Array.from(document.querySelectorAll(selector)).map((el) => {
          const r = el.getBoundingClientRect();
          return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right };
        });
        return {
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          bodyScrollWidth: document.body.scrollWidth,
          panel: rect('#comparePanel'),
          banner: rect('#compareBanner'),
          runs: rects('.compare-run-item'),
          resources: rects('.compare-metric-card'),
          trends: rects('.compare-trend-card'),
          results: rects('.compare-result-item'),
          resultActions: rects('.compare-result-item .compare-result-actions'),
          baselineSelect: rect('#compareBaseline'),
          ruleInputs: rects('.rule-input'),
          filterControls: rects('#compareCategory, #compareLine, #compareQuery')
        };
      });
      assert.equal(layout.innerWidth, 390);
      assert.equal(layout.scrollWidth <= layout.innerWidth + 1, true, 'scrollWidth=' + layout.scrollWidth);
      assert.equal(layout.bodyScrollWidth <= layout.innerWidth + 1, true, 'bodyScrollWidth=' + layout.bodyScrollWidth);
      assert.equal(layout.panel.x >= 0 && layout.panel.right <= layout.innerWidth + 1, true);
      assert.equal(layout.banner.x >= 0 && layout.banner.right <= layout.innerWidth + 1, true);
      assert.equal(layout.runs.length, 3);
      assert.equal(layout.runs[1].y >= layout.runs[0].y + layout.runs[0].height - 1, true);
      assert.equal(layout.runs[2].y >= layout.runs[1].y + layout.runs[1].height - 1, true);
      assert.equal(layout.resources.length, 2);
      assert.equal(layout.resources[1].y >= layout.resources[0].y + layout.resources[0].height - 1, true);
      assert.equal(layout.trends.length, 2);
      assert.equal(layout.trends[1].y >= layout.trends[0].y + layout.trends[0].height - 1, true);
      assert.equal(layout.results.length, 14);
      assert.equal(layout.results.every((box) => box.x >= 0 && box.right <= layout.innerWidth + 1), true);
      assert.equal(layout.resultActions.every((box) => box.x >= 0 && box.right <= layout.innerWidth + 1), true);
      assert.equal(layout.baselineSelect.width <= layout.panel.width, true);
      assert.equal(layout.ruleInputs.length, 5);
      assert.equal(layout.ruleInputs.every((box) => box.x >= 0 && box.right <= layout.innerWidth + 1), true);
      assert.equal(layout.filterControls.every((box) => box.x >= 0 && box.right <= layout.innerWidth + 1), true);
      assert.match(await innerTextOf(page, '#compareBannerSummary'), /退化 2 项/);
      await page.locator('#compareCategory').selectOption('missing');
      await page.waitForFunction(() => document.querySelectorAll('.compare-result-item').length === 2);
      assert.deepEqual(await page.locator('.compare-result-item').evaluateAll((items) => items.map((item) => item.dataset.taskId)), ['A-E-R1', 'iOS-R0']);
      await page.locator('#compareResetFilters').click();
      assert.equal(await page.locator('.compare-result-item').count(), 14);
      await page.evaluate(() => window.scrollTo(0, 0));
      await screenshot(page, 'narrow-compare.png');
      const overflow = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth
      }));
      assert.equal(overflow.scrollWidth <= overflow.innerWidth + 1, true);
    });

    await check('W04 窄屏实测与旧格式兼容：390px 无横向溢出、W 标识可见、旧样本不显示 W', async () => {
      await page.setViewportSize({ width: 390, height: 844 });
      await page.reload();
      await waitReady(page);
      assert.equal(await page.locator('#w04Badge').isHidden(), true);
      assert.equal(await page.locator('#lineTabs button[data-line="W"]').count(), 0);
      const initialLayout = await page.evaluate(() => ({
        innerWidth: window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        bodyScrollWidth: document.body.scrollWidth,
        lineTabs: (() => {
          const rect = document.querySelector('#lineTabs').getBoundingClientRect();
          return { x: rect.x, right: rect.right, width: rect.width };
        })()
      }));
      assert.equal(initialLayout.innerWidth, 390);
      assert.equal(initialLayout.scrollWidth <= initialLayout.innerWidth + 1, true);
      assert.equal(initialLayout.bodyScrollWidth <= initialLayout.innerWidth + 1, true);
      assert.equal(initialLayout.lineTabs.x >= 0 && initialLayout.lineTabs.right <= initialLayout.innerWidth + 1, true);

      await page.locator('#fileInput').setInputFiles(path.join(ROOT, 'evidence/w04-real-run-1.json'));
      await page.waitForFunction(() => !document.querySelector('#w04Badge').hidden &&
        document.querySelectorAll('.task-item').length === 3 &&
        document.querySelectorAll('#lineTabs button[data-line="W"]').length === 1);
      const layout = await page.evaluate(() => {
        const rect = (selector) => {
          const r = document.querySelector(selector).getBoundingClientRect();
          return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom };
        };
        const tabRects = Array.from(document.querySelectorAll('#lineTabs button[data-line]')).map((el) => {
          const r = el.getBoundingClientRect();
          return { line: el.dataset.line, x: r.x, right: r.right, width: r.width };
        });
        return {
          innerWidth: window.innerWidth,
          scrollWidth: document.documentElement.scrollWidth,
          bodyScrollWidth: document.body.scrollWidth,
          badge: rect('#w04Badge'),
          lineTabs: rect('#lineTabs'),
          tabRects
        };
      });
      assert.equal(layout.innerWidth, 390);
      assert.equal(layout.scrollWidth <= layout.innerWidth + 1, true, 'scrollWidth=' + layout.scrollWidth);
      assert.equal(layout.bodyScrollWidth <= layout.innerWidth + 1, true, 'bodyScrollWidth=' + layout.bodyScrollWidth);
      assert.equal(layout.badge.x >= 0 && layout.badge.right <= layout.innerWidth + 1, true);
      assert.equal(layout.lineTabs.x >= 0 && layout.lineTabs.right <= layout.innerWidth + 1, true);
      assert.equal(layout.tabRects.length, 6);
      assert.equal(layout.tabRects.every((tab) => tab.x >= 0 && tab.right <= layout.innerWidth + 1), true);
      assert.equal(layout.tabRects.some((tab) => tab.line === 'W'), true);
      assert.match(await textOf(page, '#resourceWindow'), /毫秒/);
      const narrowAxis = await page.locator('[data-testid="chart-cpu"] .chart-axis-label').evaluateAll((nodes) => {
        const cardRect = document.querySelector('[data-testid="chart-cpu"]').getBoundingClientRect();
        return nodes.map((node) => {
          const rect = node.getBoundingClientRect();
          return { text: node.textContent, left: rect.left, right: rect.right, cardLeft: cardRect.left, cardRight: cardRect.right };
        }).filter((item) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(item.text));
      });
      assert.equal(narrowAxis.length, 2);
      assert.equal(narrowAxis.every((item) => item.left >= item.cardLeft - 1 && item.right <= item.cardRight + 1), true);
      assert.equal(narrowAxis[0].right <= narrowAxis[1].left + 1, true);
      assert.equal(await page.locator('#logList .log-time').evaluateAll((nodes) => nodes.every((node) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(node.textContent))), true);
      await page.locator('#lineTabs button[data-line="W"]').click();
      assert.equal(await page.locator('.task-item').count(), 3);
      await page.locator('.task-item[data-task-id="W-UNIT-02"]').click();
      assert.equal(await page.locator('#taskDetail .test-item').count(), 12);
      await page.locator('#peakCpuBtn').click();
      await page.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /来源：CPU 峰值/);
      assert.match(await textOf(page, '#diagnosisAnchorRow'), /\d{2}:\d{2}:\d{2}\.\d{3}/);
      assert.equal(await page.locator('[data-testid="diagnosis-samples-table"] .diag-time').evaluateAll((nodes) => nodes.every((node) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(node.textContent))), true);
      assert.equal(await page.locator('#diagnosisLogList .diag-log-head').evaluateAll((nodes) => nodes.every((node) => {
        const time = node.querySelector('.diag-time');
        return time && /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(time.textContent);
      })), true);
      const overflow = await page.evaluate(() => ({
        scrollWidth: document.documentElement.scrollWidth,
        innerWidth: window.innerWidth
      }));
      assert.equal(overflow.scrollWidth <= overflow.innerWidth + 1, true);
      await screenshot(page, 'narrow-w04.png');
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
        'file://<workbench>/assets/w11-core.js',
        'file://<workbench>/data/compare-runs.js',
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
        'desktop-compare-default.png',
        'desktop-compare-edge.png',
        'desktop-diagnosis-failure.png',
        'desktop-diagnosis-peak.png',
        'desktop-diagnosis-scenario.png',
        'desktop-diagnosis-time-edges.png',
        'desktop-empty-filter.png',
        'desktop-failure-located.png',
        'desktop-filtered.png',
        'desktop-initial.png',
        'desktop-injection.png',
        'desktop-w04-compare.png',
        'desktop-w04-failure.png',
        'desktop-w04-real.png',
        'narrow-compare.png',
        'narrow-diagnosis.png',
        'narrow-failure-located.png',
        'narrow-initial.png',
        'narrow-w04.png'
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
