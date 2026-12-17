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
  console.error('未找到 Playwright。请通过本地全局模块运行：NODE_PATH="$(npm root -g)" node tests/w05-browser-acceptance.cjs');
  process.exit(1);
}

const ROOT = path.resolve(__dirname, '..');
const EVIDENCE_DIR = path.resolve(process.env.W05_EVIDENCE_DIR || path.join(ROOT, 'evidence'));
const WORKBENCH_URL = pathToFileURL(path.join(ROOT, 'index.html')).href;
const MONITOR_URL = pathToFileURL(path.join(ROOT, 'monitor.html')).href;
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const SNAPSHOT_A = path.join(EVIDENCE_DIR, 'w05-run-a', 'snapshot.json');
const SNAPSHOT_B = path.join(EVIDENCE_DIR, 'w05-run-b', 'snapshot.json');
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

function delay(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(predicate, timeoutMs = 4000, intervalMs = 40) {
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

async function textOf(page, selector) {
  const text = await page.locator(selector).first().textContent();
  return text ? text.trim() : '';
}

async function innerTextOf(page, selector) {
  const text = await page.locator(selector).first().innerText();
  return text.replace(/\s+/g, ' ').trim();
}

async function waitReady(page, flag) {
  await page.waitForFunction((name) => document.documentElement.dataset[name] === 'true', flag, { timeout: 10000 });
}

async function waitCompareNotice(page, title, includes) {
  await page.waitForFunction(([expectedTitle, expectedText]) => {
    const notice = document.querySelector('#compareNotice');
    if (!notice || notice.hidden) return false;
    const titleNode = document.querySelector('#compareNoticeTitle');
    return titleNode.textContent === expectedTitle && notice.textContent.includes(expectedText);
  }, [title, includes], { timeout: 8000 });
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

async function cspViolationCount(page) {
  return page.evaluate(() => Array.isArray(window.__w05CspViolations) ? window.__w05CspViolations.length : 0);
}

async function screenshot(page, name) {
  const filePath = path.join(EVIDENCE_DIR, name);
  await page.evaluate(() => {
    window.scrollTo(0, 0);
    return new Promise((resolve) => {
      requestAnimationFrame(() => {
        requestAnimationFrame(() => setTimeout(resolve, 120));
      });
    });
  }).catch(() => {});
  await page.screenshot({ path: filePath, fullPage: true });
  const stat = fs.statSync(filePath);
  SCREENSHOTS.push({ file: name, bytes: stat.size });
  return filePath;
}

function attachPageObservers(page) {
  page.on('request', (request) => {
    REQUESTS.push(request.url());
  });
  page.on('requestfailed', (request) => {
    const url = request.url();
    if (url.startsWith('file://')) {
      FAILED_FILE_REQUESTS.push({ url: normalizeUrl(url), error: request.failure() ? request.failure().errorText : 'unknown' });
    }
  });
  page.on('console', (message) => {
    CONSOLE_MESSAGES.push({ type: message.type(), text: message.text() });
  });
  page.on('pageerror', (error) => {
    PAGE_ERRORS.push(error && error.message ? error.message : String(error));
  });
}

const BASE_MS = Date.parse('2026-12-16T15:00:00.000Z');
const THRESHOLDS = { cpuPct: 70, memoryMB: 200 };

function sample(seq, segment, offsetMs, cpuPct, memoryMB) {
  return { seq, segment, at: new Date(BASE_MS + offsetMs).toISOString(), cpuPct, memoryMB };
}

function metricsFor(samples) {
  const cpuAvg = samples.reduce((sum, item) => sum + item.cpuPct, 0) / samples.length;
  const memoryPeak = Math.max(...samples.map((item) => item.memoryMB));
  let cpuPeak = -Infinity;
  let cpuPeakSample = samples[0];
  for (const item of samples) {
    if (item.cpuPct > cpuPeak) {
      cpuPeak = item.cpuPct;
      cpuPeakSample = item;
    }
  }
  const memoryPeakSample = samples.find((item) => item.memoryMB === memoryPeak);
  return {
    cpuAvg: Number(cpuAvg.toFixed(4)),
    cpuPeak: cpuPeakSample.cpuPct,
    cpuPeakAt: cpuPeakSample.at,
    memoryPeak,
    memoryPeakAt: memoryPeakSample.at
  };
}

function anomalyObject(fields) {
  return {
    id: fields.id,
    startAt: fields.startAt,
    endAt: fields.endAt,
    startSeq: fields.startSeq,
    endSeq: fields.endSeq,
    sampleCount: fields.sampleCount,
    thresholds: { cpuPct: THRESHOLDS.cpuPct, memoryMB: THRESHOLDS.memoryMB },
    cpuPeak: { at: fields.cpuPeak.at, value: fields.cpuPeak.value, seq: fields.cpuPeak.seq },
    memoryPeak: { at: fields.memoryPeak.at, value: fields.memoryPeak.value, seq: fields.memoryPeak.seq },
    cpuBreached: fields.cpuBreached,
    memoryBreached: fields.memoryBreached,
    ongoing: fields.ongoing
  };
}

function buildFrames() {
  const s0 = sample(0, 0, 0, 41.2, 118.5);
  const s1 = sample(1, 0, 500, 70, 150);
  const s2 = sample(2, 0, 1000, 84.5, 160);
  const s3 = sample(3, 0, 1500, 62.1, 165);
  const s4 = sample(4, 0, 2000, 40.5, 170);
  const s5 = sample(5, 1, 4500, 75, 210);
  const s6 = sample(6, 1, 5000, 70, 205);
  const seg0 = [s0, s1, s2, s3, s4];
  const resumed = [s0, s1, s2, s3, s4, s5, s6];
  const a1 = anomalyObject({
    id: 'A-1',
    startAt: s1.at,
    endAt: s2.at,
    startSeq: 1,
    endSeq: 2,
    sampleCount: 2,
    cpuPeak: { at: s2.at, value: 84.5, seq: 2 },
    memoryPeak: { at: s2.at, value: 160, seq: 2 },
    cpuBreached: true,
    memoryBreached: false,
    ongoing: false
  });
  const a2 = anomalyObject({
    id: 'A-2',
    startAt: s5.at,
    endAt: s6.at,
    startSeq: 5,
    endSeq: 6,
    sampleCount: 2,
    cpuPeak: { at: s5.at, value: 75, seq: 5 },
    memoryPeak: { at: s6.at, value: 205, seq: 6 },
    cpuBreached: true,
    memoryBreached: true,
    ongoing: true
  });
  const a2Closed = { ...a2, ongoing: false };
  const base = {
    kind: 'w05-frame',
    version: 1,
    source: 'w05-monitor',
    mode: 'real-local',
    target: 'W-MONITOR',
    locked: false,
    complete: false,
    durationSatisfied: false,
    startedAt: new Date(BASE_MS - 500).toISOString(),
    endedAt: null,
    elapsedMs: 2500,
    remainingMs: 7500,
    requestedDurationMs: 10000,
    intervalMs: 500,
    logicalCpus: 8,
    thresholds: { ...THRESHOLDS },
    sampleCount: 5,
    anomalyCount: 1,
    pauseCount: 0,
    segmentCount: 1,
    lastSampleAt: s4.at,
    samples: seg0,
    anomalies: [a1],
    metrics: metricsFor(seg0)
  };
  const paused = {
    ...base,
    status: 'paused',
    elapsedMs: 3500,
    remainingMs: 6500,
    pauseCount: 1
  };
  const running = {
    ...base,
    status: 'running',
    elapsedMs: 5200,
    remainingMs: 4800,
    pauseCount: 1,
    segmentCount: 2,
    sampleCount: 7,
    anomalyCount: 2,
    lastSampleAt: s6.at,
    samples: resumed,
    anomalies: [a1, a2],
    metrics: metricsFor(resumed)
  };
  const ended = {
    ...running,
    status: 'stopped',
    complete: true,
    durationSatisfied: false,
    endedAt: new Date(BASE_MS + 6000).toISOString(),
    elapsedMs: 6000,
    remainingMs: 4000,
    anomalies: [a1, a2Closed],
    metrics: metricsFor(resumed)
  };
  return { base: { ...base, status: 'running' }, paused, running, ended, a1, a2, a2Closed };
}

async function applyFrame(page, frame) {
  return page.evaluate((payload) => window.W05Monitor.applyFrame(payload), frame);
}

async function main() {
  assert.equal(fs.existsSync(SNAPSHOT_A), true, '缺少 W05 实采快照 A，请先运行 W05 CLI 验收');
  assert.equal(fs.existsSync(SNAPSHOT_B), true, '缺少 W05 实采快照 B，请先运行 W05 CLI 验收');
  const snapshotA = JSON.parse(fs.readFileSync(SNAPSHOT_A, 'utf8'));
  const snapB = JSON.parse(fs.readFileSync(SNAPSHOT_B, 'utf8'));
  const frames = buildFrames();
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
      timezoneId: 'UTC'
    });
    await context.setOffline(true);
    await context.route(/^(https?|wss?):\/\//i, async (route) => {
      NETWORK_ATTEMPTS.push(route.request().url());
      await route.abort();
    });
    await context.addInitScript(() => {
      window.__w05CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => {
        window.__w05CspViolations.push({ directive: event.violatedDirective || 'unknown' });
      });
    });

    const page = await context.newPage();
    attachPageObservers(page);
    await page.goto(MONITOR_URL, { waitUntil: 'load' });
    await waitReady(page, 'monitorReady');
    let workbenchPage = null;

    await check('W05 监控页初始：离线 CSP、仅受控等待态、实时与离线/合成区分、控制禁用', async () => {
      const cspMeta = await page.locator('meta[http-equiv="Content-Security-Policy"]').getAttribute('content');
      assert.match(cspMeta, /default-src 'none'/);
      assert.match(cspMeta, /connect-src 'none'/);
      assert.match(cspMeta, /script-src 'self'/);
      assert.equal(await textOf(page, '#sessionStatus'), '等待本机监控会话');
      assert.match(await innerTextOf(page, '#modePill'), /等待受控帧/);
      assert.match(await textOf(page, '#modeNote'), /只接受由本机/);
      assert.match(await textOf(page, '#modeNote'), /离线静态工作台 W01–W04/);
      assert.match(await textOf(page, '#modeNote'), /不使用离线样例或合成数据冒充实时采样/);
      assert.match(await textOf(page, '#scopeNote'), /W-MONITOR/);
      assert.match(await textOf(page, '#scopeNote'), /全部逻辑核容量/);
      assert.match(await textOf(page, '#scopeNote'), /十进制 MB/);
      assert.match(await textOf(page, '#scopeNote'), /无网络/);
      assert.match(await textOf(page, '#scopeNote'), /无持久化/);
      assert.equal(await page.locator('#pauseBtn').isDisabled(), true);
      assert.equal(await page.locator('#resumeBtn').isDisabled(), true);
      assert.equal(await page.locator('#stopBtn').isDisabled(), true);
      assert.match(await innerTextOf(page, '#cpuChart'), /等待真实样本/);
      assert.match(await innerTextOf(page, '#rssChart'), /等待真实样本/);
      assert.match(await innerTextOf(page, '#activeAnomaly'), /等待受控帧/);
      assert.match(await innerTextOf(page, '#recentSamples'), /等待真实采样/);
      assert.equal(await page.locator('.chart-svg').count(), 0);
      assert.equal(await textOf(page, '#mSamples'), '0');
      assert.equal(await textOf(page, '#mAnomalies'), '0');
      const storage = await browserStorageState(page);
      assert.equal(storage.local === 0 || storage.local === 'blocked', true);
      assert.equal(storage.session === 0 || storage.session === 'blocked', true);
      assert.equal(await cspViolationCount(page), 0);
      const diagnostics = await page.evaluate(() => window.W05Monitor.getDiagnostics());
      assert.equal(diagnostics.acceptedFrames, 0);
      assert.equal(diagnostics.rejectedFrames, 0);
    });

    const actions = [];
    await page.exposeFunction('w05SendControl', async (action) => {
      actions.push(action);
      return { ok: true };
    });

    await check('W05 受控帧：真实窗口曲线、阈值含等号异常区间起止/峰值、键盘暂停且不补点', async () => {
      assert.equal(await applyFrame(page, frames.base), true);
      assert.equal(await textOf(page, '#sessionStatus'), '实时采样中');
      assert.equal(await textOf(page, '#mStatus'), '实时采样中');
      assert.equal(await textOf(page, '#mSamples'), '5');
      assert.equal(await textOf(page, '#mAnomalies'), '1');
      assert.match(await textOf(page, '#mThresholds'), /CPU ≥ 70% · RSS ≥ 200 MB/);
      assert.equal(await textOf(page, '#mCpuNow'), '40.5%');
      assert.equal(await textOf(page, '#mMemoryNow'), '170 MB');
      assert.match(await textOf(page, '#mSummary'), /CPU 均值 59\.66% \/ 峰值 84\.5%@15:00:01\.000/);
      assert.match(await textOf(page, '#mSummary'), /RSS 峰值 170 MB@15:00:02\.000/);
      assert.match(await textOf(page, '#mLastSample'), /2026-12-16 15:00:02\.000 UTC/);
      assert.match(await textOf(page, '#mSampling'), /目标 W-MONITOR · 8 逻辑核 · 间隔 500 ms/);
      assert.match(await textOf(page, '#mSegments'), /分段 1 · 暂停 0 次/);
      assert.equal(await page.locator('#pauseBtn').isDisabled(), false);
      assert.equal(await page.locator('#resumeBtn').isDisabled(), true);
      assert.equal(await page.locator('#stopBtn').isDisabled(), false);
      assert.match(await innerTextOf(page, '#controlHint'), /实时采样中/);

      assert.equal(await page.locator('#cpuChart .chart-svg').count(), 1);
      assert.equal(await page.locator('#cpuChart .series-line-cpu').count(), 1);
      assert.equal(await page.locator('#cpuChart .series-line-cpu').getAttribute('data-segment'), '0');
      assert.equal(await page.locator('#cpuChart .series-line-cpu').getAttribute('data-run-points'), '5');
      assert.equal(await page.locator('#cpuChart .series-point-cpu').count(), 5);
      assert.equal(await page.locator('#cpuChart .chart-threshold-line').count(), 1);
      assert.equal(await page.locator('#cpuChart .chart-anomaly-band').count(), 1);
      assert.match(await textOf(page, '#cpuChartMeta'), /窗口 5\/5 点/);
      assert.match(await textOf(page, '#cpuChartMeta'), /分段 1/);
      assert.equal(await page.locator('#rssChart .series-line-memory').count(), 1);
      assert.equal(await page.locator('#rssChart .series-point-memory').count(), 5);
      assert.equal(await page.locator('#rssChart .chart-threshold-line').count(), 1);
      assert.match(await textOf(page, '#rssChartMeta'), /窗口 5\/5 点/);

      assert.equal(await page.locator('#anomalyList .anomaly-item').count(), 1);
      const item = await innerTextOf(page, '#anomalyList .anomaly-item');
      assert.match(item, /A-1/);
      assert.match(item, /已结束/);
      assert.match(item, /2026-12-16 15:00:00\.500 UTC → 2026-12-16 15:00:01\.000 UTC/);
      assert.match(item, /CPU 峰值：84\.5% @ 2026-12-16 15:00:01\.000 UTC/);
      assert.match(item, /达到阈值 ≥ 70%/);
      assert.match(item, /RSS 峰值：160 MB @ 2026-12-16 15:00:01\.000 UTC/);
      assert.match(item, /低于阈值 200 MB/);
      assert.match(item, /命中依据：CPU/);
      assert.match(item, /含等号/);
      assert.match(await innerTextOf(page, '#activeAnomaly'), /当前无进行中异常区间/);
      assert.match(await textOf(page, '#thresholdNote'), /CPU ≥ 70% · RSS ≥ 200 MB/);
      assert.equal(await page.locator('#recentSamples tr').count(), 5);
      assert.equal(await page.locator('#recentSamples tr').first().locator('td').first().textContent(), '#0 / 段0');
      const verdicts = await page.locator('#recentSamples tr td:nth-child(5)').evaluateAll((nodes) => nodes.map((node) => node.textContent.trim()));
      assert.deepEqual(verdicts, ['正常', '异常命中', '异常命中', '正常', '正常']);
      assert.equal(await page.locator('#recentTable .verdict-anomaly').count(), 2);

      await page.locator('#pauseBtn').focus();
      assert.equal(await page.evaluate(() => document.activeElement && document.activeElement.id), 'pauseBtn');
      await page.keyboard.press('Enter');
      await waitFor(() => actions.includes('pause'));
      assert.equal(await applyFrame(page, frames.paused), true);
      assert.equal(await textOf(page, '#sessionStatus'), '已暂停采样');
      assert.match(await textOf(page, '#mStatusSub'), /不补点/);
      assert.equal(await textOf(page, '#mSamples'), '5');
      assert.equal(await textOf(page, '#mAnomalies'), '1');
      assert.equal(await page.locator('#pauseBtn').isDisabled(), true);
      assert.equal(await page.locator('#resumeBtn').isDisabled(), false);
      assert.equal(await page.locator('#stopBtn').isDisabled(), false);
      assert.match(await innerTextOf(page, '#controlHint'), /已暂停采样/);
      assert.equal(await page.locator('#recentSamples tr').count(), 5);
      assert.equal(await page.locator('#cpuChart .series-point-cpu').count(), 5);
      assert.match(await textOf(page, '#mSegments'), /分段 1 · 暂停 1 次/);
    });

    await check('W05 恢复分段：暂停间断不连成曲线/异常、进行中异常依据、键盘停止、畸形帧拒绝', async () => {
      await page.locator('#resumeBtn').focus();
      await page.keyboard.press('Space');
      await waitFor(() => actions.includes('resume'));
      assert.equal(await applyFrame(page, frames.running), true);
      assert.equal(await textOf(page, '#sessionStatus'), '实时采样中');
      assert.equal(await textOf(page, '#mSamples'), '7');
      assert.equal(await textOf(page, '#mAnomalies'), '2');
      assert.match(await textOf(page, '#mAnomaliesSub'), /进行中 1 段/);
      assert.match(await textOf(page, '#mSegments'), /分段 2 · 暂停 1 次/);
      assert.match(await innerTextOf(page, '#activeAnomaly'), /进行中异常：A-2/);
      const anomalyItems = await page.locator('#anomalyList .anomaly-item').evaluateAll((nodes) => nodes.map((node) => ({
        id: node.dataset.anomalyId,
        ongoing: node.dataset.ongoing,
        text: node.innerText.replace(/\s+/g, ' ').trim()
      })));
      assert.equal(anomalyItems.length, 2);
      assert.equal(anomalyItems[0].id, 'A-1');
      assert.equal(anomalyItems[0].ongoing, 'false');
      assert.equal(anomalyItems[1].id, 'A-2');
      assert.equal(anomalyItems[1].ongoing, 'true');
      assert.match(anomalyItems[1].text, /进行中/);
      assert.match(anomalyItems[1].text, /进行中（最新命中 2026-12-16 15:00:05\.000 UTC）/);
      assert.match(anomalyItems[1].text, /CPU 峰值：75% @ 2026-12-16 15:00:04\.500 UTC/);
      assert.match(anomalyItems[1].text, /RSS 峰值：205 MB @ 2026-12-16 15:00:05\.000 UTC/);
      assert.match(anomalyItems[1].text, /命中依据：CPU \+ RSS/);
      assert.match(anomalyItems[1].text, /含等号/);
      assert.equal(await page.locator('#anomalyList .anomaly-item.is-ongoing').count(), 1);

      const cpuLines = await page.locator('#cpuChart .series-line-cpu').evaluateAll((nodes) => nodes.map((node) => ({
        segment: node.getAttribute('data-segment'),
        points: node.getAttribute('data-run-points')
      })));
      assert.deepEqual(cpuLines, [{ segment: '0', points: '5' }, { segment: '1', points: '2' }]);
      assert.equal(await page.locator('#cpuChart .series-point-cpu').count(), 7);
      assert.match(await textOf(page, '#cpuChartMeta'), /窗口 7\/7 点/);
      assert.match(await textOf(page, '#cpuChartMeta'), /分段 2 · 断线 1 处/);
      const rssLines = await page.locator('#rssChart .series-line-memory').evaluateAll((nodes) => nodes.map((node) => node.getAttribute('data-segment')));
      assert.deepEqual(rssLines, ['0', '1']);
      assert.equal(await page.locator('#rssChart .series-point-memory').count(), 7);
      assert.match(await textOf(page, '#rssChartMeta'), /分段 2 · 断线 1 处/);
      assert.equal(await page.locator('#recentSamples tr').count(), 7);
      assert.match(await page.locator('#recentSamples tr').last().locator('td').first().textContent(), /#6 \/ 段1/);

      const beforeDiag = await page.evaluate(() => window.W05Monitor.getDiagnostics());
      const rejectedCases = [
        { kind: 'w05-frame', version: 1 },
        { ...frames.running, injectedHtml: '<img src=x onerror=alert(1)>' },
        { ...frames.running, samples: Array.from({ length: 241 }, (_, i) => sample(i, 0, i * 500, 10, 50)) },
        { ...frames.running, thresholds: { cpuPct: '<img src=x onerror=alert(1)>', memoryMB: 200 } },
        { ...frames.running, anomalies: [{ ...frames.a2, id: '<img src=x>' }] },
        { ...frames.running, anomalies: { html: '<img src=x>' } }
      ];
      for (const bad of rejectedCases) {
        assert.equal(await page.evaluate((payload) => window.W05Monitor.applyFrame(payload), bad), false);
      }
      const afterDiag = await page.evaluate(() => window.W05Monitor.getDiagnostics());
      assert.equal(afterDiag.acceptedFrames, beforeDiag.acceptedFrames);
      assert.equal(afterDiag.rejectedFrames, beforeDiag.rejectedFrames + rejectedCases.length);
      assert.equal(await page.evaluate(() => document.querySelectorAll('img').length), 0);
      assert.equal((await innerTextOf(page, 'body')).includes('<img'), false);
      assert.equal(await textOf(page, '#mSamples'), '7');
      assert.equal(await page.locator('#anomalyList .anomaly-item').count(), 2);

      await page.setViewportSize({ width: 1440, height: 1000 });
      await screenshot(page, 'desktop-w05-monitor.png');

      await page.locator('#stopBtn').focus();
      await page.keyboard.press('Enter');
      await waitFor(() => actions.includes('stop'));
      assert.equal(await applyFrame(page, frames.ended), true);
      assert.equal(await textOf(page, '#sessionStatus'), '已停止（保留真实结果）');
      assert.match(await textOf(page, '#mStatusSub'), /人工停止/);
      assert.equal(await page.locator('#pauseBtn').isDisabled(), true);
      assert.equal(await page.locator('#resumeBtn').isDisabled(), true);
      assert.equal(await page.locator('#stopBtn').isDisabled(), true);
      assert.match(await innerTextOf(page, '#controlHint'), /会话已结束/);
      assert.match(await innerTextOf(page, '#activeAnomaly'), /当前无进行中异常区间/);
      assert.equal(await page.locator('#anomalyList .anomaly-item.is-ongoing').count(), 0);
      assert.match(await innerTextOf(page, '#anomalyList'), /已结束/);
      assert.match(await textOf(page, '#mSegments'), /结束 2026-12-16 15:00:06\.000 UTC/);
      assert.deepEqual(actions, ['pause', 'resume', 'stop']);
    });

    await check('W05 监控页窄屏：390px 无横向溢出、键盘焦点可见、图表/异常/表格有界，保存窄屏截图', async () => {
      // 重新应用恢复中状态用于窄屏截图（仍为受控事件，不写任何持久化）。
      assert.equal(await applyFrame(page, frames.running), true);
      await page.setViewportSize({ width: 390, height: 844 });
      await page.evaluate(() => new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 120)));
      }));
      const layout = await page.evaluate(() => ({
        innerWidth: window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        bodyScrollWidth: document.body.scrollWidth,
        pauseDisabled: document.querySelector('#pauseBtn').disabled,
        stopVisible: !!document.querySelector('#stopBtn').offsetParent
      }));
      assert.equal(layout.innerWidth, 390);
      assert.equal(layout.scrollWidth <= layout.innerWidth + 1, true, '页面不应横向溢出：' + layout.scrollWidth);
      assert.equal(layout.bodyScrollWidth <= layout.innerWidth + 1, true);
      assert.equal(layout.pauseDisabled, false);
      assert.equal(layout.stopVisible, true);
      const chartWidths = await page.locator('.chart-svg').evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().width));
      assert.equal(chartWidths.every((width) => width > 100 && width <= 362), true);
      const anomalyWidths = await page.locator('#anomalyList .anomaly-item').evaluateAll((nodes) => nodes.map((node) => node.getBoundingClientRect().width));
      assert.equal(anomalyWidths.every((width) => width > 100 && width <= 362), true);
      const tableScroll = await page.locator('.table-scroll').evaluate((node) => ({
        clientWidth: node.clientWidth,
        scrollWidth: node.scrollWidth,
        right: node.getBoundingClientRect().right
      }));
      assert.equal(tableScroll.right <= 390, true);
      assert.equal(tableScroll.scrollWidth >= tableScroll.clientWidth, true);
      await page.locator('#pauseBtn').focus();
      const focusOutline = await page.evaluate(() => {
        const style = getComputedStyle(document.activeElement);
        return { id: document.activeElement.id, outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth };
      });
      assert.equal(focusOutline.id, 'pauseBtn');
      assert.notEqual(focusOutline.outlineStyle, 'none');
      assert.equal(await page.locator('#cpuChart .series-point-cpu').count(), 7);
      await screenshot(page, 'narrow-w05-monitor.png');
      await page.setViewportSize({ width: 1440, height: 1000 });
    });

    await check('W05 离线工作台：W05 入口、真实监控快照导入、W02 诊断与桌面/窄屏截图', async () => {
      await page.close();
      const workbench = await context.newPage();
      workbenchPage = workbench;
      attachPageObservers(workbench);
      await workbench.goto(WORKBENCH_URL, { waitUntil: 'load' });
      await waitReady(workbench, 'appReady');
      assert.equal(await workbench.locator('#w05Entry').isVisible(), true);
      const entryText = await innerTextOf(workbench, '#w05Entry');
      assert.match(entryText, /W05 \/ 实时性能监控/);
      assert.match(entryText, /node spikes\/workbench\/tools\/monitor-run\.mjs --duration 30/);
      assert.match(entryText, /node spikes\/workbench\/tools\/w05-long-run\.mjs/);
      assert.match(entryText, /离线只读工作台/);
      assert.match(entryText, /实时性能监控/);
      assert.match(entryText, /合成/);
      assert.match(entryText, /monitor\.html/);
      assert.equal(await workbench.locator('#sourcePill').getAttribute('data-source'), 'synthetic');
      assert.equal(await workbench.locator('#w04Badge').isHidden(), true);
      const scriptCount = await workbench.locator('script[src]').count();
      assert.equal(scriptCount, 5);

      await workbench.locator('#fileInput').setInputFiles({
        name: 'w05-run-a-snapshot.json',
        mimeType: 'application/json',
        buffer: fs.readFileSync(SNAPSHOT_A)
      });
      await workbench.waitForFunction(() => document.querySelector('#sourceText').textContent === '来源：本地脱敏回执' &&
        document.querySelector('#w04Badge').hidden === false &&
        document.querySelector('#taskCount').textContent === '1 / 1 项');
      assert.equal(await workbench.locator('#sourcePill').getAttribute('data-source'), 'redacted-local');
      assert.equal(await workbench.locator('#w04Badge').getAttribute('data-target'), 'W-MONITOR');
      assert.equal(await workbench.locator('#w04Badge').getAttribute('data-kind'), 'w05-monitor');
      const badge = await innerTextOf(workbench, '#w04Badge');
      assert.match(badge, /W 实时监控快照/);
      assert.match(badge, /非 A\/R\/H\/iOS 真实运行/);
      const badgeTitle = await workbench.locator('#w04Badge').getAttribute('title');
      assert.match(badgeTitle, /W05 实时监控/);
      assert.match(badgeTitle, /target-process/);
      assert.match(badgeTitle, /logical-cpu-capacity-share/);
      assert.match(badgeTitle, /RSS 单位 MB/);
      assert.match(badgeTitle, /采样 250ms/);
      assert.match(badgeTitle, /阈值 CPU≥0\.1% \/ RSS≥20MB/);
      assert.match(badgeTitle, new RegExp('快照 ' + snapshotA.meta.monitor.snapshotSampleCount + '/' + snapshotA.meta.monitor.sampleCount + ' 点'));
      assert.match(badgeTitle, /状态 limit-reached/);
      assert.match(await textOf(workbench, '#datasetNote'), /W05 实时监控脱敏快照/);
      assert.match(await textOf(workbench, '#datasetNote'), /W-MONITOR/);
      assert.match(await textOf(workbench, '#datasetNote'), /非 A\/R\/H\/iOS 真实运行/);
      assert.match(await textOf(workbench, '#kpiTotalNote'), /W 1（实时监控快照）/);
      assert.equal(await workbench.locator('.task-item').count(), 1);
      assert.equal(await workbench.locator('.task-item').first().getAttribute('data-task-id'), 'W-MONITOR');
      assert.deepEqual(await workbench.locator('.task-item .line-chip').evaluateAll((chips) => chips.map((chip) => chip.textContent.trim())), ['W']);
      assert.equal(await workbench.locator('#lineTabs button[data-line="W"]').count(), 1);
      assert.equal(await textOf(workbench, '#lineTabs button[data-line="W"] [data-count-for="W"]'), '1');
      assert.equal(await workbench.locator('#taskDetail .test-item').count(), 1);
      const logCount = await workbench.locator('#logList .log-entry').count();
      assert.equal(logCount, snapshotA.logs.length);
      assert.match(await innerTextOf(workbench, '#logList'), /异常段 A-1/);
      assert.match(await innerTextOf(workbench, '#logList'), /W05 实时监控会话完成/);
      const logTimes = await workbench.locator('#logList .log-time').evaluateAll((nodes) => nodes.map((node) => node.textContent));
      assert.equal(logTimes.every((text) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(text)), true);
      assert.match(await textOf(workbench, '#resourceWindow'), new RegExp('^最近 \\d+(\\.\\d+)? (毫秒|秒) · ' + snapshotA.resources.samples.length + ' 个采样点$'));
      assert.equal(await workbench.locator('[data-testid="chart-cpu"] .chart-point').count(), snapshotA.resources.samples.length);
      assert.equal(await workbench.locator('[data-testid="chart-memory"] .chart-point').count(), snapshotA.resources.samples.length);
      const tableTimes = await workbench.locator('[data-testid="resource-table"] tbody tr td:first-child').evaluateAll((cells) => cells.map((cell) => cell.textContent.trim()));
      assert.equal(tableTimes.length, snapshotA.resources.samples.length);
      assert.equal(tableTimes.every((text) => /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}$/.test(text)), true);
      assert.equal(/NaN|Infinity|undefined/.test(await innerTextOf(workbench, '#workbenchMain')), false);
      const workbenchText = await innerTextOf(workbench, '#workbenchMain');
      assert.equal(workbenchText.includes(ROOT), false);
      assert.equal(/\/Volumes\//.test(workbenchText), false);

      await workbench.locator('#peakCpuBtn').click();
      await workbench.waitForSelector('#diagnosisPanel:not([hidden])');
      assert.match(await textOf(workbench, '#diagnosisAnchorRow'), /来源：CPU 峰值/);
      assert.match(await textOf(workbench, '#diagnosisAnchorRow'), /\d{2}:\d{2}:\d{2}\.\d{3}/);
      assert.match(await textOf(workbench, '#diagnosisSamplesMeta'), new RegExp('窗口内 ' + snapshotA.resources.samples.length + ' / ' + snapshotA.resources.samples.length + ' 点'));
      assert.equal(await workbench.locator('#diagnosisLogList .diagnosis-log-item').count() > 0, true);
      assert.equal(await workbench.locator('#diagnosisLogList .diag-time').evaluateAll((nodes) => nodes.every((node) => /^\d{2}:\d{2}:\d{2}\.\d{3}$/.test(node.textContent))), true);
      assert.equal(await workbench.locator('#w04Badge').isVisible(), true);
      await screenshot(workbench, 'desktop-w05-workbench.png');

      await workbench.setViewportSize({ width: 390, height: 844 });
      await workbench.evaluate(() => new Promise((resolve) => {
        requestAnimationFrame(() => requestAnimationFrame(() => setTimeout(resolve, 120)));
      }));
      const overflow = await workbench.evaluate(() => ({
        innerWidth: window.innerWidth,
        scrollWidth: document.documentElement.scrollWidth
      }));
      assert.equal(overflow.innerWidth, 390);
      assert.equal(overflow.scrollWidth <= overflow.innerWidth + 1, true, 'W05 快照窄屏不应横向溢出：' + overflow.scrollWidth);
      assert.equal(await workbench.locator('#w04Badge').isVisible(), true);
      await screenshot(workbench, 'narrow-w05-workbench.png');
      await workbench.setViewportSize({ width: 1440, height: 1000 });
    });

    await check('W05 真实快照 W03 对比：不同会话时长不判变慢、快照统计范围/降采样/原始样本数保护与无异常误判', async () => {
      const workbench = workbenchPage;
        await workbench.reload();
        await waitReady(workbench, 'appReady');
        await workbench.locator('#compareOpenBtn').click();
        await workbench.waitForSelector('#comparePanel:not([hidden])');
        await workbench.locator('#compareFileInput').setInputFiles([
          { name: 'w05-run-a-snapshot.json', mimeType: 'application/json', buffer: fs.readFileSync(SNAPSHOT_A) },
          { name: 'w05-run-b-snapshot.json', mimeType: 'application/json', buffer: fs.readFileSync(SNAPSHOT_B) }
        ]);
        await waitCompareNotice(workbench, '已载入 2 份运行快照（仅内存，未替换当前工作台）', '#1 w05-run-a-snapshot.json');
        assert.equal(await workbench.locator('.compare-run-item').count(), 2);
        const runTexts = await workbench.locator('.compare-run-item').evaluateAll((items) => items.map((item) => item.innerText.replace(/\s+/g, ' ').trim()));
        assert.match(runTexts[0], /基线/);
        assert.match(runTexts[0], /本地脱敏回执/);
        assert.match(runTexts[0], /W 监控/);
        assert.match(runTexts[0], /W05 实时监控快照（非 A\/R\/H\/iOS）/);
        assert.match(runTexts[0], /2026-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3} · UTC/);
        assert.match(runTexts[1], /候选/);
        assert.match(runTexts[1], /W 监控/);
        assert.match(runTexts[1], /W05 实时监控快照（非 A\/R\/H\/iOS）/);
        assert.match(await textOf(workbench, '#compareBaseline option:checked'), /^\[W\] #1/);
        assert.match(await textOf(workbench, '#compareCandidate option:checked'), /^\[W\] #2/);
        assert.equal(await workbench.locator('#compareContent').isVisible(), true);
        assert.equal(await workbench.locator('.compare-result-item').count(), 1);
        assert.equal(await workbench.locator('.compare-result-item').first().getAttribute('data-task-id'), 'W-MONITOR');
        assert.equal(await workbench.locator('.compare-result-item').first().getAttribute('data-test-id'), 'T-W05-MONITOR-01');
        assert.equal(await workbench.locator('.compare-result-item').first().getAttribute('data-line'), 'W');
        assert.deepEqual(await workbench.locator('.compare-result-item .line-chip').evaluateAll((chips) => chips.map((chip) => chip.textContent.trim())), ['W']);
        assert.equal(await workbench.locator('#compareLineWOption').evaluate((el) => el.hidden), false);
        const summary = await innerTextOf(workbench, '#compareResultSummary');
        assert.match(summary, /共 1 项 · 退化 0（新增失败 0 · 明显变慢 0） · 持续失败 0 · 恢复 0 · 新增 0 · 缺失 0 · 不可比较 0 · 无显著变化 1/);
        const durationRow = workbench.locator('.compare-result-item').first();
        assert.equal(await durationRow.getAttribute('data-category'), 'unchanged');
        assert.equal(await durationRow.locator('.compare-badge').textContent(), '无显著变化');
        const durationRowText = await innerTextOf(workbench, '.compare-result-item');
        assert.match(durationRowText, /监控会话时长（仅展示）/);
        assert.match(durationRowText, /不参与明显变慢判定/);
        assert.match(durationRowText, /W05 实时监控会话时长仅展示/);
        assert.match(await innerTextOf(workbench, '#compareConclusion'), /监控会话时长仅展示，不参与“明显变慢\/退化”判定/);
        const cards = await innerTextOf(workbench, '#compareResourceCards');
        assert.equal(/NaN|Infinity|undefined/.test(cards), false);
        assert.match(await textOf(workbench, '[data-testid="compare-cpu-avg-before"]'), /^\d+(\.\d+)?%$/);
        assert.match(await textOf(workbench, '[data-testid="compare-cpu-avg-after"]'), /^\d+(\.\d+)?%$/);
        assert.match(await textOf(workbench, '[data-testid="compare-memory-before"]'), /^[\d,]+(\.\d+)? MB$/);
        assert.match(await textOf(workbench, '[data-testid="compare-memory-after"]'), /^[\d,]+(\.\d+)? MB$/);
        const samplingNote = await textOf(workbench, '[data-testid="compare-sampling-note"]');
        const realBaselineStats = { snapshotPoints: snapshotA.resources.samples.length, rawSampleCount: snapshotA.meta.monitor.sampleCount };
        const realCandidateStats = { snapshotPoints: snapB.resources.samples.length, rawSampleCount: snapB.meta.monitor.sampleCount };
        const expectedRealRawMismatch = '监控原始样本数不同（' + realBaselineStats.rawSampleCount + ' vs ' + realCandidateStats.rawSampleCount + '）';
        const expectedRealScope = '快照统计范围：基线 ' + realBaselineStats.snapshotPoints + '/' + realBaselineStats.rawSampleCount +
          ' 点，全量快照（均值覆盖全部原始样本）；候选 ' + realCandidateStats.snapshotPoints + '/' + realCandidateStats.rawSampleCount +
          ' 点，全量快照（均值覆盖全部原始样本）';
        assert.match(samplingNote, /采样条件：/);
        assert.match(samplingNote, /快照统计范围：/);
        assert.equal(samplingNote.includes(expectedRealRawMismatch), true, samplingNote);
        assert.equal(samplingNote.endsWith('；' + expectedRealScope), true, samplingNote);
        assert.match(samplingNote, /全量快照/);
        assert.equal(/监控阈值不同|采样间隔不同|逻辑核数不同|采集口径不一致|下采样策略不同/.test(samplingNote), false, samplingNote);
        assert.equal(/超阈值/.test(cards), false);
        const cpuFlag = await workbench.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag');
        const memFlag = await workbench.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag');
        if (samplingNote.includes('可作异常判定')) {
          assert.match(samplingNote, /采集口径、/);
          assert.equal(['normal', 'ok', 'review'].includes(cpuFlag), true);
        } else {
          assert.match(samplingNote, /不一致（.*样本|不一致（.*跨度|不一致（.*时刻/);
          assert.match(samplingNote, /不作异常判定/);
          assert.equal(cpuFlag, 'review');
          assert.equal(memFlag, 'review');
        }
        const compareText = await innerTextOf(workbench, '#comparePanel');
        assert.equal(/NaN|Infinity|undefined/.test(compareText), false);
        assert.equal(compareText.includes(ROOT), false);
        assert.equal(/\/Volumes\//.test(compareText), false);
        assert.equal(await workbench.locator('#compareLine').inputValue(), 'all');
        await workbench.locator('#compareLine').selectOption('W');
        assert.equal(await workbench.locator('.compare-result-item').count(), 1);

        // 合成构造的保峰下采样候选快照：快照统计点数直接取自真实导入快照样本，保留原始样本数 1800，
        // 验证 UI 明确标记快照统计范围并降级复核、不把快照均值当全程真均值判异常。
        const downsampled = JSON.parse(fs.readFileSync(SNAPSHOT_A, 'utf8'));
        const downsampledSnapshotPoints = downsampled.resources.samples.length;
        const downsampledRawSampleCount = 1800;
        downsampled.meta.title = 'W05 保峰下采样对照快照';
        downsampled.meta.note = 'W05 保峰下采样对照（' + downsampledSnapshotPoints + '/' + downsampledRawSampleCount + ' 点），用于验证 W03 快照统计范围与降级复核，不代表全程真均值。';
        downsampled.meta.generatedAt = new Date(Date.parse(downsampled.meta.generatedAt) + 60000).toISOString();
        downsampled.meta.monitor.sampleCount = downsampledRawSampleCount;
        downsampled.meta.monitor.snapshotSampleCount = downsampledSnapshotPoints;
        downsampled.meta.monitor.downsampled = true;
        downsampled.meta.monitor.downsamplePolicy = 'preserve-first-last-peaks-gap-fill';
        downsampled.meta.monitor.rawSamplesSha256 = '9'.repeat(64);
        downsampled.meta.monitor.durationMs = 30000;
        downsampled.tasks[0].updatedAt = downsampled.meta.generatedAt;
        downsampled.tasks[0].tests[0].durationMs = 30000;
        downsampled.tasks[0].summary = 'W05 受控负载会话（limit-reached）：原始样本 ' + downsampledRawSampleCount + ' 点 → 快照 ' + downsampledSnapshotPoints + ' 点，异常 1 段，暂停 0 次。';
        await workbench.locator('#compareFileInput').setInputFiles([
          { name: 'w05-run-a-snapshot.json', mimeType: 'application/json', buffer: fs.readFileSync(SNAPSHOT_A) },
          { name: 'w05-downsample-snapshot.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(downsampled), 'utf8') }
        ]);
        await waitCompareNotice(workbench, '已载入 2 份运行快照（仅内存，未替换当前工作台）', '#1 w05-run-a-snapshot.json');
        assert.equal(await workbench.locator('.compare-result-item').count(), 1);
        assert.equal(await workbench.locator('.compare-result-item').first().getAttribute('data-category'), 'unchanged');
        assert.match(await innerTextOf(workbench, '.compare-result-item'), /监控会话时长（仅展示）/);
        const downSamplingNote = await textOf(workbench, '[data-testid="compare-sampling-note"]');
        const downBaselineStats = { snapshotPoints: snapshotA.resources.samples.length, rawSampleCount: snapshotA.meta.monitor.sampleCount };
        const downCandidateStats = { snapshotPoints: downsampled.resources.samples.length, rawSampleCount: downsampled.meta.monitor.sampleCount };
        const expectedDownRawMismatch = '监控原始样本数不同（' + downBaselineStats.rawSampleCount + ' vs ' + downCandidateStats.rawSampleCount + '）';
        const expectedDownScope = '快照统计范围：基线 ' + downBaselineStats.snapshotPoints + '/' + downBaselineStats.rawSampleCount +
          ' 点，全量快照（均值覆盖全部原始样本）；候选 ' + downCandidateStats.snapshotPoints + '/' + downCandidateStats.rawSampleCount +
          ' 点，保峰下采样，均值仅快照点、非全程真均值，status=' + downsampled.meta.monitor.status + '/complete=' + String(downsampled.meta.monitor.complete);
        assert.match(downSamplingNote, /保峰下采样快照均值仅代表快照统计范围/);
        assert.match(downSamplingNote, /不代表全程真均值，不作异常判定/);
        assert.equal(downSamplingNote.includes(expectedDownRawMismatch), true, downSamplingNote);
        assert.equal(downSamplingNote.endsWith('；' + expectedDownScope), true, downSamplingNote);
        assert.equal(await workbench.locator('[data-testid="compare-cpu-card"]').getAttribute('data-flag'), 'review');
        assert.equal(await workbench.locator('[data-testid="compare-memory-card"]').getAttribute('data-flag'), 'review');
        const downCards = await innerTextOf(workbench, '#compareResourceCards');
        assert.match(downCards, /均值（快照点）/);
        assert.match(downCards, /快照点均值非全程真均值/);
        assert.match(downCards, /保峰下采样按快照样本统计/);
        assert.equal(/超阈值/.test(downCards), false);
        assert.equal(/NaN|Infinity|undefined/.test(downCards), false);
        assert.match(await innerTextOf(workbench, '#compareResultSummary'), /明显变慢 0/);
    });

    await check('W05 浏览器验收收口：离线零外部请求、无持久化、无控制台/CSP 错误、截图完整', async () => {
      const workbench = workbenchPage;
        assert.deepEqual(NETWORK_ATTEMPTS, []);
        assert.deepEqual(FAILED_FILE_REQUESTS, []);
        assert.deepEqual(PAGE_ERRORS, []);
        const errorConsole = CONSOLE_MESSAGES.filter((item) => item.type === 'error');
        assert.deepEqual(errorConsole, []);
        const uniqueFileRequests = Array.from(new Set(REQUESTS.map(normalizeUrl)));
        for (const expected of [
          'file://<workbench>/monitor.html',
          'file://<workbench>/assets/monitor.css',
          'file://<workbench>/assets/monitor.js',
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
        assert.equal(uniqueFileRequests.every((url) => url.startsWith('file://')), true, uniqueFileRequests.join(' '));
        assert.equal(await cspViolationCount(workbench), 0);
        const storage = await browserStorageState(workbench);
        assert.equal(storage.local === 0 || storage.local === 'blocked', true);
        assert.equal(storage.session === 0 || storage.session === 'blocked', true);
        assert.deepEqual(SCREENSHOTS.map((item) => item.file).sort(), [
          'desktop-w05-monitor.png',
          'desktop-w05-workbench.png',
          'narrow-w05-monitor.png',
          'narrow-w05-workbench.png'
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
  console.error('W05 浏览器验收失败：' + fatalError);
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
      monitorPage: normalizeUrl(MONITOR_URL),
      workbenchPage: normalizeUrl(WORKBENCH_URL)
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
  const reportPath = path.join(EVIDENCE_DIR, 'w05-browser-report.json');
  fs.writeFileSync(reportPath, JSON.stringify(report, null, 2) + '\n');
  console.log('\n证据目录：' + path.relative(process.cwd(), EVIDENCE_DIR));
  console.log('W05 浏览器报告：' + path.relative(process.cwd(), reportPath));
  console.log('W05 通过检查：' + CHECKS.filter((item) => item.ok).length + ' / ' + CHECKS.length + '，截图：' + SCREENSHOTS.length);
});
