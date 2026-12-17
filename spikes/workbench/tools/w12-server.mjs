/*
 * W12 本机回环控制台服务：
 * - 仅绑定 127.0.0.1 临时端口；固定静态资源白名单；无目录浏览/任意文件读写/CORS；
 * - 同源 HttpOnly 会话 cookie + 页面内 meta CSRF 令牌（敏感信息不落日志/URL 查询/回执/仓库）；
 * - 严格 Host/Origin/Sec-Fetch-Site 校验；GET 只读不触发任务；POST 仅有限动作与不透明 ID；
 * - 所有任务执行委托给 W12Engine + 白名单 runner；关闭/超时委托清理子进程树/锁/临时目录。
 */
import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { W12Engine, W12Error, W12_MAX_BODY_BYTES, W12_MAX_EXPORT_BYTES, W12_TASK_ID_RE, validateActionRequest, isPlainObject, verifyW12Snapshot, renderW12SnapshotMarkdown, W12_SNAPSHOT_FORMAT } from './w12-core.mjs';
import { runW12Task } from './w12-runner.mjs';
import { W13MonitorCenter, W13_TASK_ID_RE, W13_MAX_EXPORT_BYTES, buildW13Snapshot, verifyW13Snapshot, renderW13ReportMarkdown } from './w13-core.mjs';
import { loadW11Core } from './w11-core-loader.mjs';
import { verifyTaskEvidenceOwnership, W12EvidenceError } from './w12-evidence.mjs';

const { w11: W11 } = loadW11Core();

export const W12_WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
export const W12_REPO_ROOT = path.resolve(W12_WORKBENCH_ROOT, '..', '..');
export const W12_EVIDENCE_ROOT = path.join(W12_WORKBENCH_ROOT, 'evidence');

const STATIC_FILES = Object.freeze({
  '/w12.html': { file: 'w12.html', type: 'text/html; charset=utf-8', html: true },
  '/assets/styles.css': { file: 'assets/styles.css', type: 'text/css; charset=utf-8' },
  '/assets/w12.css': { file: 'assets/w12.css', type: 'text/css; charset=utf-8' },
  '/assets/w12.js': { file: 'assets/w12.js', type: 'text/javascript; charset=utf-8' },
  '/assets/w13.css': { file: 'assets/w13.css', type: 'text/css; charset=utf-8' },
  '/assets/w13.js': { file: 'assets/w13.js', type: 'text/javascript; charset=utf-8' },
  '/assets/workbench-core.js': { file: 'assets/workbench-core.js', type: 'text/javascript; charset=utf-8' },
  '/assets/w11-core.js': { file: 'assets/w11-core.js', type: 'text/javascript; charset=utf-8' }
});

const SECURITY_HEADERS = Object.freeze({
  'Cache-Control': 'no-store',
  'Pragma': 'no-cache',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'no-referrer',
  'X-Frame-Options': 'DENY',
  'Permissions-Policy': 'geolocation=(), camera=(), microphone=(), payment=(), usb=()',
  'Content-Security-Policy': "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; media-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
});

function timingSafeEqualText(a, b) {
  if (typeof a !== 'string' || typeof b !== 'string') return false;
  const ba = Buffer.from(a, 'utf8');
  const bb = Buffer.from(b, 'utf8');
  if (ba.length !== bb.length) return false;
  try { return crypto.timingSafeEqual(ba, bb); } catch (error) { return false; }
}

function parseCookies(header) {
  const out = Object.create(null);
  if (typeof header !== 'string' || !header) return out;
  const parts = header.split(';');
  for (const part of parts) {
    const index = part.indexOf('=');
    if (index <= 0) continue;
    const key = part.slice(0, index).trim();
    const value = part.slice(index + 1).trim();
    if (!key || key in out) continue;
    out[key] = value;
  }
  return out;
}

function errorPayload(code, message, extra = {}) {
  return Object.assign({ ok: false, error: { code, message } }, extra);
}

function securityHeaders(extra = {}) {
  return Object.assign({}, SECURITY_HEADERS, extra);
}

function sendJson(res, status, body, extraHeaders = {}) {
  if (res.writableEnded) return;
  const text = JSON.stringify(body) + '\n';
  const headers = securityHeaders(Object.assign({
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(text, 'utf8')
  }, extraHeaders));
  res.writeHead(status, headers);
  res.end(text);
}

function sendText(res, status, text, contentType, extraHeaders = {}) {
  if (res.writableEnded) return;
  const headers = securityHeaders(Object.assign({
    'Content-Type': contentType,
    'Content-Length': Buffer.byteLength(text, 'utf8')
  }, extraHeaders));
  res.writeHead(status, headers);
  res.end(text);
}

function sendError(res, status, code, message, extraHeaders = {}) {
  sendJson(res, status, errorPayload(code, message), extraHeaders);
}

async function readRequestBody(req, maxBytes) {
  return await new Promise((resolve, reject) => {
    const chunks = [];
    let total = 0;
    let settled = false;
    const finish = (fn, value) => { if (settled) return; settled = true; fn(value); };
    req.on('data', (chunk) => {
      if (settled) return;
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      total += buf.length;
      if (total > maxBytes) {
        settled = true;
        chunks.length = 0;
        reject(new W12Error(413, 'body-too-large', '请求体超过有界大小上限'));
        try { req.resume(); } catch (error) { /* 已排空 */ }
        return;
      }
      chunks.push(buf);
    });
    req.on('end', () => finish(resolve, Buffer.concat(chunks).toString('utf8')));
    req.on('error', () => finish(reject, new W12Error(400, 'body-read-error', '无法读取请求体')));
    req.on('aborted', () => finish(reject, new W12Error(400, 'body-aborted', '请求体读取被中断')));
  });
}


export async function createW12Server(options = {}) {
  const port = options.port === undefined ? 0 : options.port;
  if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('W12 端口参数无效（仅允许 0 或 1024..65535 临时/指定回环端口）');
  if (port !== 0 && port < 1024) throw new Error('W12 不允许绑定特权端口（请使用 0 临时端口或 1024 以上端口）');
  const maxDurationMs = Number.isInteger(options.maxDurationMs) && options.maxDurationMs >= 100 ? options.maxDurationMs : 60 * 60 * 1000;
  const artifactParentReal = options.artifactParentReal || null;
  const runner = typeof options.runner === 'function' ? options.runner : runW12Task;
  const persistRoot = options.persistRoot === undefined ? W12_EVIDENCE_ROOT : options.persistRoot;
  const evidenceRoot = options.evidenceRoot === undefined ? W12_EVIDENCE_ROOT : options.evidenceRoot;
  const repoRoot = options.repoRoot === undefined ? W12_REPO_ROOT : options.repoRoot;
  const limits = Object.assign({}, options.limits || {}, { maxDurationMs });
  if (Object.prototype.hasOwnProperty.call(options, 'maxConcurrency')) limits.maxConcurrency = options.maxConcurrency;
  if (options.rateLimit) limits.rateLimit = options.rateLimit;
  if (options.taskTimeoutsMs) limits.taskTimeoutsMs = options.taskTimeoutsMs;
  if (options.maxPending !== undefined) limits.maxPending = options.maxPending;
  if (options.maxQueued !== undefined) limits.maxQueued = options.maxQueued;
  if (options.historyLimit !== undefined) limits.historyLimit = options.historyLimit;
  if (options.shutdownWaitMs !== undefined) limits.shutdownWaitMs = options.shutdownWaitMs;
  const w13Monitor = options.w13Monitor || new W13MonitorCenter({
    provider: options.w13Provider,
    platform: options.w13Platform,
    sampleIntervalMs: options.w13SampleIntervalMs,
    maxSamplesPerTask: options.w13MaxSamplesPerTask,
    historyLimit: options.w13HistoryLimit,
    budgets: options.w13Budgets,
    logicalCpus: options.w13LogicalCpus,
    nowMs: options.w13NowMs,
    monoNowMs: options.w13MonoNowMs
  });
  const engine = new W12Engine({
    runner, persistRoot, evidenceRoot, repoRoot, artifactParentReal, limits,
    now: options.now, idFactory: options.idFactory,
    onStateChange: options.onStateChange, onEvent: options.onEvent,
    w13Monitor
  });
  const sessionId = crypto.randomBytes(32).toString('base64url');
  const csrfToken = crypto.randomBytes(32).toString('base64url');
  let cookieName = null;
  let server = null;
  let actualPort = null;
  let started = false;
  let shutdownPromise = null;
  let closed = false;
  let maxTimer = null;
  let autoShutdownRequested = false;
  const staticCache = new Map();
  function readStatic(rel) {
    if (staticCache.has(rel)) return staticCache.get(rel);
    const text = fs.readFileSync(path.join(W12_WORKBENCH_ROOT, rel), 'utf8');
    staticCache.set(rel, text);
    return text;
  }

  function expectedOrigin() { return `http://127.0.0.1:${actualPort}`; }
  function expectedHost() { return `127.0.0.1:${actualPort}`; }

  function checkHost(req) {
    return typeof req.headers.host === 'string' && req.headers.host === expectedHost();
  }

  function requireApiSession(req, res, needCsrf) {
    if (!checkHost(req)) { sendError(res, 403, 'bad-host', '拒绝非本机回环 Host 访问'); return false; }
    const cookies = parseCookies(req.headers.cookie);
    if (!cookieName || !timingSafeEqualText(cookies[cookieName], sessionId)) {
      sendError(res, 401, 'session-invalid', '会话无效或已失效，请刷新/重新打开终端打印的本机控制台地址');
      return false;
    }
    if (needCsrf) {
      const origin = req.headers.origin;
      if (origin !== expectedOrigin()) { sendError(res, 403, 'bad-origin', '拒绝跨站/非同源请求（Origin 校验失败）'); return false; }
      const secFetchSite = req.headers['sec-fetch-site'];
      if (secFetchSite !== undefined && secFetchSite !== 'same-origin') { sendError(res, 403, 'cross-site', '拒绝跨站请求（Sec-Fetch-Site 校验失败）'); return false; }
      const csrf = req.headers['x-w12-csrf'];
      if (!timingSafeEqualText(Array.isArray(csrf) ? csrf[0] : csrf, csrfToken)) { sendError(res, 403, 'csrf-invalid', 'CSRF 令牌缺失或无效，请刷新页面后重试'); return false; }
      const contentType = String(req.headers['content-type'] || '').toLowerCase();
      if (!/^application\/json(?:\s*;\s*charset=utf-8)?$/.test(contentType)) {
        sendError(res, 415, 'unsupported-media-type', '仅接受 application/json 请求体');
        return false;
      }
    } else if (req.headers['sec-fetch-site'] !== undefined && req.headers['sec-fetch-site'] !== 'same-origin') {
      sendError(res, 403, 'cross-site', '拒绝跨站请求（Sec-Fetch-Site 校验失败）');
      return false;
    }
    return true;
  }

  async function handleStatic(req, res, pathname) {
    if (req.method !== 'GET') { sendError(res, 405, 'method-not-allowed', '静态资源仅允许 GET（不触发任务）', { Allow: 'GET' }); return; }
    const entry = pathname === '/' ? STATIC_FILES['/w12.html'] : STATIC_FILES[pathname];
    if (!entry) { sendError(res, 404, 'not-found', '资源不存在（固定白名单，无目录浏览）'); return; }
    let text;
    try { text = readStatic(entry.file); } catch (error) { sendError(res, 404, 'not-found', '资源不存在'); return; }
    const headers = {};
    if (entry.html) {
      const safeToken = csrfToken.replace(/[^A-Za-z0-9_-]/g, '');
      text = text.replace('__W12_CSRF__', safeToken);
      // Cookie 名称包含本次临时端口：同域(127.0.0.1)多实例不同端口互不覆盖、互不串会话。
      headers['Set-Cookie'] = `${cookieName}=${sessionId}; HttpOnly; SameSite=Strict; Path=/`;
    }
    sendText(res, 200, text, entry.type, headers);
  }

  function verifyTaskEvidenceForExport(task) {
    try {
      return verifyTaskEvidenceOwnership(task, W12_EVIDENCE_ROOT, {});
    } catch (error) {
      if (error instanceof W12EvidenceError) {
        throw new W12Error(error.httpStatus || 409, error.code || 'evidence-integrity-rejected', error.safeMessage || '证据归属/链接校验失败（已脱敏）');
      }
      throw new W12Error(409, 'evidence-integrity-rejected', '证据归属/链接校验失败（已脱敏）');
    }
  }

  async function handleGetApi(req, res, pathname) {
    if (!requireApiSession(req, res, false)) return;
    if (pathname === '/api/actions' || pathname === '/api/cancel' || pathname === '/api/retry') {
      sendError(res, 405, 'method-not-allowed', '动作接口仅允许 POST；GET 只读不触发任务', { Allow: 'POST' });
      return;
    }
    if (pathname === '/api/state') {
      sendJson(res, 200, Object.assign({ ok: true }, engine.getState()));
      return;
    }
    const taskMatch = pathname.match(/^\/api\/tasks\/(w12t-[0-9a-f]{16})$/);
    if (taskMatch) {
      const task = engine.getTask(taskMatch[1]);
      if (!task) { sendError(res, 404, 'task-not-found', '任务不存在或已超出内存历史'); return; }
      sendJson(res, 200, { ok: true, task });
      return;
    }
    const exportMatch = pathname.match(/^\/api\/tasks\/(w12t-[0-9a-f]{16})\/export\.(json|md)$/);
    if (exportMatch) {
      const id = exportMatch[1];
      const format = exportMatch[2];
      const task = engine.getTask(id);
      if (!task) { sendError(res, 404, 'task-not-found', '任务不存在或已超出内存历史'); return; }
      verifyTaskEvidenceForExport(task);
      if (format === 'json') {
        const snapshot = engine.getSnapshot(id);
        const check = verifyW12Snapshot(snapshot);
        if (!check.ok) { sendError(res, 500, 'snapshot-invalid', '快照回读校验失败（拒绝导出）'); return; }
        const text = JSON.stringify(snapshot, null, 2) + '\n';
        if (Buffer.byteLength(text, 'utf8') > W12_MAX_EXPORT_BYTES) { sendError(res, 413, 'export-too-large', '快照超过有界导出大小'); return; }
        sendText(res, 200, text, 'application/json; charset=utf-8', { 'Content-Disposition': `attachment; filename="w12-snapshot-${id}.json"` });
        return;
      }
      const snapshot = engine.getSnapshot(id);
      const md = renderW12SnapshotMarkdown(snapshot);
      if (!md) { sendError(res, 500, 'snapshot-invalid', '快照 Markdown 渲染/回读失败（拒绝导出）'); return; }
      if (Buffer.byteLength(md, 'utf8') > W12_MAX_EXPORT_BYTES) { sendError(res, 413, 'export-too-large', 'Markdown 快照超过有界导出大小'); return; }
      sendText(res, 200, md, 'text/markdown; charset=utf-8', { 'Content-Disposition': `attachment; filename="w12-snapshot-${id}.md"` });
      return;
    }
    const receiptMatch = pathname.match(/^\/api\/tasks\/(w12t-[0-9a-f]{16})\/w11-receipt\.(json|md)$/);
    if (receiptMatch) {
      const id = receiptMatch[1];
      const format = receiptMatch[2];
      const task = engine.getTask(id);
      if (!task) { sendError(res, 404, 'task-not-found', '任务不存在或已超出内存历史'); return; }
      const rel = task.artifacts && typeof task.artifacts.w11Receipt === 'string' ? task.artifacts.w11Receipt : null;
      if (!rel) { sendError(res, 409, 'receipt-unavailable', '该任务没有可导出的 W11 脱敏回执'); return; }
      let owned;
      try {
        owned = verifyTaskEvidenceOwnership(task, W12_EVIDENCE_ROOT, { requireReceipt: true });
      } catch (error) {
        if (error instanceof W12EvidenceError) {
          sendError(res, error.httpStatus || 409, error.code || 'evidence-integrity-rejected', error.safeMessage || '证据归属/链接校验失败（已脱敏）');
          return;
        }
        sendError(res, 409, 'evidence-integrity-rejected', '证据归属/链接校验失败（已脱敏）');
        return;
      }
      const parsedReceipt = owned.receipt;
      if (format === 'json') {
        const out = JSON.stringify(parsedReceipt, null, 2) + '\n';
        sendText(res, 200, out, 'application/json; charset=utf-8', { 'Content-Disposition': `attachment; filename="w12-w11-receipt-${id}.json"` });
        return;
      }
      const md = W11.w11RenderReceiptMarkdown(parsedReceipt);
      if (!md) { sendError(res, 500, 'receipt-render-failed', 'W11 回执 Markdown 渲染失败'); return; }
      sendText(res, 200, md, 'text/markdown; charset=utf-8', { 'Content-Disposition': `attachment; filename="w12-w11-receipt-${id}.md"` });
      return;
    }
    if (pathname === '/api/w13/state') {
      sendJson(res, 200, Object.assign({ ok: true }, w13Monitor.getSummaryState()));
      return;
    }
    const w13TaskMatch = pathname.match(/^\/api\/w13\/tasks\/(w12t-[0-9a-f]{16})$/);
    if (w13TaskMatch) {
      const record = w13Monitor.getTask(w13TaskMatch[1]);
      if (!record) { sendError(res, 404, 'w13-task-not-found', 'W13 实时观测记录不存在或已超出内存历史'); return; }
      sendJson(res, 200, { ok: true, task: record });
      return;
    }
    const w13ExportMatch = pathname.match(/^\/api\/w13\/tasks\/(w12t-[0-9a-f]{16})\/export\.(json|md)$/);
    if (w13ExportMatch) {
      const id = w13ExportMatch[1]; const format = w13ExportMatch[2];
      const record = w13Monitor.getTask(id);
      if (!record) { sendError(res, 404, 'w13-task-not-found', 'W13 实时观测记录不存在或已超出内存历史'); return; }
      let snapshot;
      try { snapshot = buildW13Snapshot(w13Monitor, id, engine.now()); } catch (error) { sendError(res, 404, 'w13-task-not-found', 'W13 实时观测记录不存在或已超出内存历史'); return; }
      const check = verifyW13Snapshot(snapshot);
      if (!check.ok) { sendError(res, 500, 'w13-snapshot-invalid', 'W13 脱敏报告回读校验失败（拒绝导出）'); return; }
      if (format === 'json') {
        const text = JSON.stringify(snapshot, null, 2) + '\n';
        if (Buffer.byteLength(text, 'utf8') > W13_MAX_EXPORT_BYTES) { sendError(res, 413, 'export-too-large', 'W13 导出超过有界大小'); return; }
        sendText(res, 200, text, 'application/json; charset=utf-8', { 'Content-Disposition': `attachment; filename="w13-monitor-${id}.json"` });
        return;
      }
      const md = renderW13ReportMarkdown(snapshot);
      if (!md) { sendError(res, 500, 'w13-report-render-failed', 'W13 脱敏报告 Markdown 渲染失败'); return; }
      if (Buffer.byteLength(md, 'utf8') > W13_MAX_EXPORT_BYTES) { sendError(res, 413, 'export-too-large', 'W13 导出超过有界大小'); return; }
      sendText(res, 200, md, 'text/markdown; charset=utf-8', { 'Content-Disposition': `attachment; filename="w13-monitor-${id}.md"` });
      return;
    }
    const w13CompareMatch = pathname.match(/^\/api\/w13\/compare\/(w12t-[0-9a-f]{16})\/(w12t-[0-9a-f]{16})$/);
    if (w13CompareMatch) {
      const comparison = w13Monitor.compareTaskIds(w13CompareMatch[1], w13CompareMatch[2]);
      if (!comparison) { sendError(res, 404, 'w13-task-not-found', 'W13 基线/候选观测记录不存在或已超出内存历史'); return; }
      sendJson(res, 200, Object.assign({ ok: true }, comparison));
      return;
    }
    if (pathname.startsWith('/api/w13/')) { sendError(res, 404, 'not-found', 'W13 只读接口不存在（固定白名单，不接受任意 PID/命令/路径）'); return; }
    sendError(res, 404, 'not-found', '接口不存在（固定有限接口）');
  }

  function parseTaskIdBody(body, allowedKey) {
    if (!isPlainObject(body) || Object.keys(body).some((key) => key !== allowedKey)) {
      throw new W12Error(400, 'invalid-body', '请求体仅接受指定任务 ID 字段（拒绝未知参数）');
    }
    const id = body[allowedKey];
    if (typeof id !== 'string' || !W12_TASK_ID_RE.test(id)) throw new W12Error(400, 'invalid-task-id', '任务 ID 必须是服务内不透明 ID');
    return id;
  }

  async function handlePostApi(req, res, pathname) {
    if (pathname.startsWith('/api/w13/')) {
      sendError(res, 405, 'method-not-allowed', 'W13 接口只读，不接受写动作/任意 PID/命令/路径', { Allow: 'GET' });
      return;
    }
    if (pathname !== '/api/actions' && pathname !== '/api/cancel' && pathname !== '/api/retry') {
      if (pathname === '/api/state' || pathname.startsWith('/api/tasks/')) {
        sendError(res, 405, 'method-not-allowed', '只读接口仅允许 GET（防止 GET/POST 混用触发任务）', { Allow: 'GET' });
      } else {
        sendError(res, 404, 'not-found', '接口不存在（固定有限接口）');
      }
      return;
    }
    if (!requireApiSession(req, res, true)) return;
    const declaredLength = req.headers['content-length'];
    if (declaredLength !== undefined && (!/^[0-9]{1,9}$/.test(String(declaredLength)) || Number(declaredLength) > W12_MAX_BODY_BYTES)) {
      throw new W12Error(413, 'body-too-large', '请求体超过有界大小上限');
    }
    const raw = await readRequestBody(req, W12_MAX_BODY_BYTES);
    let body;
    try { body = JSON.parse(raw); } catch (error) { throw new W12Error(400, 'invalid-json', '请求体不是有效 JSON'); }
    if (pathname === '/api/actions') {
      if (!isPlainObject(body) || typeof body.action !== 'string') throw new W12Error(400, 'invalid-body', '请求体必须是包含预定义 action 的 JSON 对象');
      // 先经白名单校验，然后提交引擎（引擎再次校验并防止重复/限流/越界）。
      validateActionRequest(body);
      const task = engine.submitAction(body);
      sendJson(res, 202, { ok: true, task });
      return;
    }
    if (pathname === '/api/cancel') {
      const id = parseTaskIdBody(body, 'taskId');
      const task = await engine.cancelTask(id);
      sendJson(res, 200, { ok: true, task });
      return;
    }
    if (pathname === '/api/retry') {
      const id = parseTaskIdBody(body, 'taskId');
      const task = engine.retryTask(id);
      sendJson(res, 202, { ok: true, task });
      return;
    }
  }

  async function handleRequest(req, res) {
    try {
      if (!checkHost(req)) { sendError(res, 403, 'bad-host', '拒绝非本机回环 Host 访问'); return; }
      const method = req.method || '';
      if (method !== 'GET' && method !== 'POST') {
        sendError(res, 405, 'method-not-allowed', '仅允许 GET/POST 有限动作', { Allow: 'GET, POST' });
        return;
      }
      if (typeof req.url !== 'string' || !req.url.startsWith('/') || req.url.length > 512 || /[\u0000-\u001f\u007f]/.test(req.url)) {
        sendError(res, 400, 'bad-request-target', '请求目标无效');
        return;
      }
      if (req.url.includes('?') || req.url.includes('#')) {
        sendError(res, 400, 'query-not-allowed', '拒绝 URL 查询参数/片段（会话信息不落 URL）');
        return;
      }
      const pathname = req.url;
      if (pathname.startsWith('/api/')) {
        if (method === 'GET') { await handleGetApi(req, res, pathname); return; }
        await handlePostApi(req, res, pathname);
        return;
      }
      if (pathname === '/' || pathname === '/w12.html' || pathname.startsWith('/assets/')) {
        await handleStatic(req, res, pathname);
        return;
      }
      sendError(res, 404, 'not-found', '资源不存在');
    } catch (error) {
      if (res.writableEnded) return;
      if (error instanceof W12Error) {
        const headers = {};
        if (error.retryAfterMs) headers['Retry-After'] = String(Math.max(1, Math.ceil(error.retryAfterMs / 1000)));
        sendError(res, error.httpStatus, error.code, error.safeMessage, headers);
        return;
      }
      sendError(res, 500, 'internal-error', '服务内部错误（已脱敏，不输出堆栈/路径/会话信息）');
    }
  }

  async function shutdown(reason = 'signal') {
    if (shutdownPromise) return shutdownPromise;
    shutdownPromise = (async () => {
      if (maxTimer) { clearTimeout(maxTimer); maxTimer = null; }
      await engine.shutdown(reason);
      try { await w13Monitor.shutdown(); } catch (error) { /* 采样器清理隔离 */ }
      if (server) {
        await new Promise((resolve) => {
          try {
            server.close(() => resolve());
            if (typeof server.closeIdleConnections === 'function') server.closeIdleConnections();
            if (typeof server.closeAllConnections === 'function') server.closeAllConnections();
          } catch (error) { resolve(); }
          const timer = setTimeout(resolve, 3000);
          if (typeof timer.unref === 'function') timer.unref();
        });
      }
      closed = true;
      if (typeof options.onShutdown === 'function') { try { options.onShutdown(reason); } catch (error) { /* 回调隔离 */ } }
    })();
    return shutdownPromise;
  }

  const api = {
    engine,
    w13: w13Monitor,
    async start() {
      if (started) throw new Error('W12 服务已启动');
      let listenAttempt = false;
      try {
        if (w13Monitor && typeof w13Monitor.warmup === 'function') {
          try { await w13Monitor.warmup(); } catch (error) { /* 采样器不可用时缺测，不影响 W12 启动 */ }
        }
        server = http.createServer({ maxHeaderSize: 8192 }, (req, res) => {
          handleRequest(req, res).catch(() => {
            if (!res.writableEnded) sendError(res, 500, 'internal-error', '服务内部错误（已脱敏）');
          });
        });
        server.requestTimeout = 15000;
        server.headersTimeout = 8000;
        server.keepAliveTimeout = 1000;
        server.on('clientError', (err, socket) => {
          try { socket.end('HTTP/1.1 400 Bad Request\r\nConnection: close\r\n\r\n'); } catch (error) { /* 已关闭 */ }
        });
        listenAttempt = true;
        await new Promise((resolve, reject) => {
          server.once('error', (error) => reject(new Error(error && error.code === 'EADDRINUSE' ? '本机回环端口已被占用（请改用默认 --port 0 临时端口）' : '无法监听本机回环地址')));
          server.listen(port, '127.0.0.1', () => resolve());
        });
        const addr = server.address();
        if (!addr || typeof addr !== 'object' || addr.address !== '127.0.0.1') {
          throw new Error('W12 仅允许绑定 127.0.0.1 回环地址');
        }
        actualPort = addr.port;
        cookieName = 'w12_session_p' + actualPort;
        started = true;
        maxTimer = setTimeout(() => {
          if (closed || autoShutdownRequested) return;
          autoShutdownRequested = true;
          shutdown('max-duration').then(() => {
            if (typeof options.onAutoShutdown === 'function') { try { options.onAutoShutdown(); } catch (error) { /* 回调隔离 */ } }
          });
        }, maxDurationMs);
        if (typeof maxTimer.unref === 'function') maxTimer.unref();
        return { port: actualPort, url: `http://127.0.0.1:${actualPort}/w12.html`, origin: `http://127.0.0.1:${actualPort}` };
      } catch (error) {
        // 启动/监听失败（如端口占用/非回环）必须清理已预热的 W13 采样助手，不能遗留子进程或队列。
        if (maxTimer) { clearTimeout(maxTimer); maxTimer = null; }
        if (server) {
          try { if (listenAttempt) server.close(); } catch (closeError) { /* 已关闭 */ }
          server = null;
        }
        actualPort = null;
        cookieName = null;
        try {
          if (w13Monitor && typeof w13Monitor.shutdown === 'function') await w13Monitor.shutdown();
        } catch (cleanupError) { /* 清理隔离 */ }
        throw error;
      }
    },
    shutdown,
    get port() { return actualPort; },
    get url() { return actualPort ? `http://127.0.0.1:${actualPort}/w12.html` : null; },
    get closed() { return closed; },
    get origin() { return actualPort ? `http://127.0.0.1:${actualPort}` : null; }
  };
  return api;
}
