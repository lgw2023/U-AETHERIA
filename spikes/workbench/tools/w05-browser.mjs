/*
 * W05 隔离本机实时视图启动器：复用已安装 Playwright 的隔离临时 Chrome/Chromium，
 * 以 file:// 打开本地 monitor.html，仅通过受控函数推送白名单帧与控制事件；
 * 无网络服务、无监听端口、无持久化，外部请求全部拦截计数。
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath, pathToFileURL } from 'node:url';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
const MONITOR_PAGE = path.join(WORKBENCH_ROOT, 'monitor.html');
const CHROME_PATH = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const require = createRequire(import.meta.url);

export function resolvePlaywright() {
  const candidates = [];
  if (typeof process.env.NODE_PATH === 'string') {
    for (const part of process.env.NODE_PATH.split(path.delimiter)) {
      if (part.trim()) candidates.push(part.trim());
    }
  }
  candidates.push(
    path.join(path.dirname(process.execPath), '..', 'lib', 'node_modules'),
    '/opt/homebrew/lib/node_modules',
    '/usr/local/lib/node_modules',
    '/opt/local/lib/node_modules'
  );
  try {
    return require('playwright');
  } catch (error) {
    // 继续尝试本机全局模块目录。
  }
  for (const base of candidates) {
    try {
      return require(path.join(base, 'playwright'));
    } catch (error) {
      // 尝试下一个候选目录。
    }
  }
  const wrapped = new Error('未找到已安装的 Playwright；请确认本机全局 Playwright 可用或设置 NODE_PATH');
  wrapped.code = 'W05_PLAYWRIGHT_MISSING';
  throw wrapped;
}

export async function openLivePage(options) {
  const settings = options || {};
  const { chromium } = resolvePlaywright();
  const executablePath = fs.existsSync(CHROME_PATH) ? CHROME_PATH : undefined;
  const browser = await chromium.launch({
    headless: !!settings.headless,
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
  let context = null;
  let page = null;
  try {
    context = await browser.newContext({
      viewport: { width: 1440, height: 900 },
      deviceScaleFactor: 1,
      locale: 'zh-CN',
      timezoneId: 'UTC'
    });
    if (typeof context.setOffline === 'function') await context.setOffline(true);
    const diagnostics = {
      externalRequestsBlocked: 0,
      localFileRequests: 0,
      pageErrors: 0,
      consoleErrors: 0,
      cspViolationCount: 0
    };
    await context.route(/^(https?|wss?):\/\//i, async (route) => {
      diagnostics.externalRequestsBlocked += 1;
      await route.abort();
    });
    await context.addInitScript(() => {
      window.__w05CspViolations = [];
      document.addEventListener('securitypolicyviolation', (event) => {
        window.__w05CspViolations.push({ directive: event.violatedDirective || 'unknown' });
      });
    });
    page = await context.newPage();
    page.on('pageerror', () => { diagnostics.pageErrors += 1; });
    page.on('console', (message) => {
      if (message.type() === 'error') diagnostics.consoleErrors += 1;
    });
    page.on('request', (request) => {
      const url = request.url();
      if (url.startsWith('file://')) diagnostics.localFileRequests += 1;
    });
    let pageClosed = false;
    let closing = false;
    const notifyWindowClosed = () => {
      if (pageClosed) return;
      pageClosed = true;
      if (!closing && typeof settings.onWindowClosed === 'function') settings.onWindowClosed();
    };
    page.on('close', notifyWindowClosed);
    browser.on('disconnected', notifyWindowClosed);
    await page.exposeFunction('w05SendControl', async (action) => {
      if (action !== 'pause' && action !== 'resume' && action !== 'stop') {
        return { ok: false, reason: 'invalid-action' };
      }
      if (typeof settings.onControl !== 'function') return { ok: false, reason: 'no-driver' };
      try {
        const result = await settings.onControl(action);
        return result && typeof result === 'object' ? result : { ok: true };
      } catch (error) {
        return { ok: false, reason: 'control-failed' };
      }
    });
    await page.goto(pathToFileURL(MONITOR_PAGE).href, { waitUntil: 'load' });
    await page.waitForFunction(() => document.documentElement.dataset.monitorReady === 'true', null, { timeout: 10000 });
    let framesApplied = 0;

    return {
      browser,
      context,
      page,
      async applyFrame(frame) {
        if (pageClosed) throw new Error('page-closed');
        const ok = await page.evaluate((payload) => {
          if (!window.W05Monitor || typeof window.W05Monitor.applyFrame !== 'function') return false;
          return window.W05Monitor.applyFrame(payload) === true;
        }, frame);
        if (ok !== true) throw new Error('frame-rejected');
        framesApplied += 1;
        return true;
      },
      async screenshot(filePath, viewport) {
        if (pageClosed) return false;
        if (viewport) await page.setViewportSize(viewport);
        await page.evaluate(() => {
          window.scrollTo(0, 0);
          return new Promise((resolve) => {
            requestAnimationFrame(() => {
              requestAnimationFrame(() => {
                setTimeout(resolve, 120);
              });
            });
          });
        });
        await page.screenshot({ path: filePath, fullPage: true });
        return true;
      },
      async readCspViolationCount() {
        if (pageClosed) return diagnostics.cspViolationCount;
        try {
          const count = await page.evaluate(() => Array.isArray(window.__w05CspViolations) ? window.__w05CspViolations.length : 0);
          return typeof count === 'number' ? count : 0;
        } catch (error) {
          return diagnostics.cspViolationCount;
        }
      },
      isClosed() {
        return pageClosed;
      },
      getDiagnostics() {
        return {
          externalRequestsBlocked: diagnostics.externalRequestsBlocked,
          localFileRequests: diagnostics.localFileRequests,
          pageErrors: diagnostics.pageErrors,
          consoleErrors: diagnostics.consoleErrors,
          framesApplied
        };
      },
      async close() {
        closing = true;
        try { if (context) await context.close(); } catch (error) { /* ignore */ }
        try { await browser.close(); } catch (error) { /* ignore */ }
        pageClosed = true;
        return true;
      }
    };
  } catch (error) {
    try { if (context) await context.close(); } catch (closeError) { /* ignore */ }
    try { await browser.close(); } catch (closeError) { /* ignore */ }
    throw error;
  }
}
