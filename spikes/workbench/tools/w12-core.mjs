/*
 * W12 跨工程统一控制台核心：预定义动作校验、有界任务队列/调度、限流、历史约束、
 * 受控事件与脱敏快照/回读校验。纯服务端模块，不发起网络请求、不执行任意命令。
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { loadW11Core } from './w11-core-loader.mjs';
import { writeNewFile } from './w11-process.mjs';

const { w11: W11 } = loadW11Core();

export const W12_STATE_FORMAT = 'u-aetheria-w12-state';
export const W12_SNAPSHOT_FORMAT = 'u-aetheria-w12-snapshot';
export const W12_FORMAT_VERSION = '1.0';
export const W12_HASH_RE = /^[0-9a-f]{64}$/;
export const W12_TASK_ID_RE = /^w12t-[0-9a-f]{16}$/;
export const W12_ACTION_NAMES = Object.freeze(['run-line', 'run-patrol', 'run-w11-full', 'w11-resume', 'w11-verify']);
export const W12_LINES = Object.freeze(['A', 'R', 'H', 'iOS']);
export const W12_NOT_INTEGRATED_LINES = Object.freeze(['V', 'T', 'D']);
export const W12_STATES = Object.freeze(['queued', 'running', 'completed', 'canceled', 'timed-out', 'error']);
export const W12_TERMINAL_STATES = Object.freeze(['completed', 'canceled', 'timed-out', 'error']);
export const W12_OUTCOMES = Object.freeze(['pending', 'passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'canceled', 'timed-out', 'error']);
export const W12_STAGE_STATUSES = Object.freeze(['pending', 'queued', 'running', 'retry', 'passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'skipped', 'canceled', 'timed-out', 'error']);
export const W12_LINE_SUMMARY_SOURCES = Object.freeze(['w07-profile', 'w09-patrol', 'w11-pipeline', 'not-integrated', 'not-provided']);
export const W12_LINE_SUMMARY_STATUSES = Object.freeze(['passed', 'failed', 'skipped', 'no-tests', 'incomplete', 'not-run', 'not-provided', 'unknown']);
export const W12_REPORT_SUMMARY_SOURCES = Object.freeze(['w09-validated-daily-report', 'w11-validated-receipt']);
export const W12_MEASUREMENT_TIMINGS = Object.freeze(['w12-wall-clock', 'post-run-summary', 'mixed-supervision-and-post-run-summary']);
export const W12_MAX_TASK_EVENTS = 80;
export const W12_MAX_GLOBAL_EVENTS = 120;
export const W12_MAX_BODY_BYTES = 8192;
export const W12_MAX_EXPORT_BYTES = 2 * 1024 * 1024;

export const W12_DEFAULT_LIMITS = Object.freeze({
  maxConcurrency: 2,
  maxPending: 10,
  maxQueued: 8,
  historyLimit: 40,
  rateLimit: Object.freeze({ maxSubmissions: 20, windowMs: 10000 }),
  maxDurationMs: 60 * 60 * 1000,
  taskTimeoutsMs: Object.freeze({
    'run-line': 90000,
    'run-patrol': 300000,
    'run-w11-full': 600000,
    'w11-resume': 600000,
    'w11-verify': 60000
  }),
  shutdownWaitMs: 8000
});

export const W12_ACTION_DEFS = Object.freeze({
  'run-line': Object.freeze({
    label: (line) => `${line} 线小型验证`, exclusive: false, runner: 'w07-profile', lineRequired: true,
    description: (line) => `W07 固定白名单 ${line} 线小型套件（只读、离线、不代表整线或工程通过）`
  }),
  'run-patrol': Object.freeze({
    label: () => '统一多线巡检（W09 真实）', exclusive: true, runner: 'w09-patrol',
    description: () => 'W09 真实前台巡检：W07 白名单多线采集 + 异常限次复验 + 告警/日报（性能采样任务默认独占）'
  }),
  'run-w11-full': Object.freeze({
    label: () => 'W11 完整默认计划', exclusive: true, runner: 'w11-pipeline',
    description: () => '真实 W11 默认计划：本地 synthetic 检查 + W09 主轮/复验 + W10 门禁 + 归档与清单（仅本地建议）'
  }),
  'w11-resume': Object.freeze({
    label: () => 'W11 显式恢复', exclusive: true, runner: 'w11-pipeline', sourceRequired: true,
    description: () => '显式恢复来源 W11 任务的运行目录：校验指纹/时效/当前 SHA，仅复用原始检查与巡检，重跑门禁/归档/清单'
  }),
  'w11-verify': Object.freeze({
    label: () => 'W11 回读校验', exclusive: false, runner: 'w11-pipeline', sourceRequired: true,
    description: () => '只读回读来源 W11 回执，重算并校验指纹与字段结构，不执行任务、不写证据'
  })
});

export const W12_LINE_DEFS = Object.freeze({
  A: Object.freeze({ line: 'A', name: 'A 参考核心不变量', scope: 'A 线固定小型不变量套件（W07 白名单）', integrated: true }),
  R: Object.freeze({ line: 'R', name: 'R 素材预览核心逻辑', scope: 'R 线固定小型核心逻辑套件（W07 白名单）', integrated: true }),
  H: Object.freeze({ line: 'H', name: 'H 栖光资产一致性', scope: 'W 侧只读资产一致性核验（非真人动态验收）', integrated: true }),
  iOS: Object.freeze({ line: 'iOS', name: 'iOS 渲染宿主逻辑', scope: 'iOS 渲染宿主逻辑套件（非设备/非整线）', integrated: true }),
  V: Object.freeze({ line: 'V', name: 'V 线', scope: '无已授权工程适配器，未接入；不执行、不伪造', integrated: false }),
  T: Object.freeze({ line: 'T', name: 'T 线', scope: '无已授权工程适配器，未接入；不执行、不伪造', integrated: false }),
  D: Object.freeze({ line: 'D', name: 'D 线', scope: '无已授权工程适配器，未接入；不执行、不伪造', integrated: false }),
  W: Object.freeze({ line: 'W', name: 'W 工作台验证与流水线入口', scope: 'W09 多线巡检 / W11 完整默认计划 / 恢复与回读', integrated: true })
});

export const W12_LIMITATIONS = Object.freeze([
  'W12 只在本机 127.0.0.1 前台显式运行，默认不执行任何任务；无守护进程、无外网、无第三方脚本。',
  'A/R/H/iOS 单线任务只运行 W07 既有白名单小型套件/只读资产核验，不代表整线或工程验收通过。',
  'V/T/D 无已授权工程适配器，明确未接入；拒绝执行其他工作树或任意命令。',
  'W09/W10/W11 结果保留真实告警、失败、缺证、取消与退出码；任务完成不等于工程全部通过，不授予合并/发布/审批权限。',
  '监督耗时为本机墙钟；CPU/内存为 W07 目标 rusage 任务后汇总快照（非实时采样、非整机监控），多线任务逐线展示且不虚构单一均值/峰值；缺测字段显式显示。',
  '任务队列/并发/历史/限流/时长均有界；任务记录为内存态，服务重启后旧会话失效，但磁盘证据目录不被删除或覆盖。',
  '取消/关闭仅清理可核验归属的本任务临时根/锁并优先依赖子进程自清，不扫描删除同前缀外部临时目录；无法证明归属则保留。',
  '受控演示仅存在于页面内存且显式隔离，不进入服务端任务列表、不生成证据、不可被当作真实执行。'
]);

const W11_PLAN_GRAPH = Object.freeze([
  Object.freeze({ id: 'local-checks', label: '项目本地检查', dependsOn: Object.freeze([]) }),
  Object.freeze({ id: 'patrol', label: 'W09 主轮与复验巡检', dependsOn: Object.freeze([]) }),
  Object.freeze({ id: 'gate', label: 'W10 质量门禁', dependsOn: Object.freeze(['local-checks', 'patrol']) }),
  Object.freeze({ id: 'archive', label: '脱敏归档', dependsOn: Object.freeze(['local-checks', 'patrol', 'gate']) }),
  Object.freeze({ id: 'checklist', label: '交付检查清单', dependsOn: Object.freeze(['archive']) })
]);

function clone(value) { return JSON.parse(JSON.stringify(value)); }

export function safeW12Text(value, maxLen = 240) {
  const raw = value === null || value === undefined ? '' : String(value);
  const cleaned = raw
    .replace(/[\u0000-\u001f\u007f]/g, ' ')
    .replace(/[<>]/g, ' ')
    .replace(/[`]/g, '\'')
    .replace(/\s+/g, ' ')
    .trim();
  const limit = Number.isInteger(maxLen) && maxLen > 0 ? maxLen : 240;
  return cleaned.length > limit ? cleaned.slice(0, limit - 1) + '…' : cleaned;
}

export function isPlainObject(value) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

export function createW12Id() {
  return 'w12t-' + crypto.randomBytes(8).toString('hex');
}

export class W12Error extends Error {
  constructor(httpStatus, code, message, extra = {}) {
    super(safeW12Text(message, 240));
    this.name = 'W12Error';
    this.httpStatus = Number.isInteger(httpStatus) ? httpStatus : 400;
    this.code = String(code || 'bad-request');
    this.safeMessage = safeW12Text(message, 240);
    this.retryAfterMs = Number.isInteger(extra.retryAfterMs) ? extra.retryAfterMs : null;
  }
}

function fail(httpStatus, code, message, extra) { throw new W12Error(httpStatus, code, message, extra); }

export function validateActionRequest(body) {
  if (!isPlainObject(body)) fail(400, 'invalid-body', '请求体必须是 JSON 对象');
  const keys = Object.keys(body);
  const action = body.action;
  if (typeof action !== 'string' || !W12_ACTION_NAMES.includes(action)) {
    fail(400, 'unknown-action', '仅接受预定义动作（run-line/run-patrol/run-w11-full/w11-resume/w11-verify）');
  }
  const def = W12_ACTION_DEFS[action];
  const allowed = action === 'run-line' ? ['action', 'line']
    : (def.sourceRequired ? ['action', 'sourceTaskId'] : ['action']);
  if (keys.some((key) => !allowed.includes(key))) fail(400, 'unknown-field', '请求包含未知字段（拒绝任意参数/配置/路径/命令注入）');
  if (action === 'run-line') {
    if (typeof body.line !== 'string' || !W12_LINES.includes(body.line)) {
      fail(400, 'invalid-line', '仅支持已接入单线小型验证：A、R、H、iOS；V/T/D/W 不接受单线执行');
    }
    return { action, line: body.line };
  }
  if (def.sourceRequired) {
    const id = body.sourceTaskId;
    if (typeof id !== 'string' || !W12_TASK_ID_RE.test(id)) fail(400, 'invalid-task-id', '来源任务 ID 必须是服务内不透明任务 ID');
    return { action, sourceTaskId: id };
  }
  return { action };
}

export function computeTargetKey(payload) {
  if (payload.action === 'run-line') return 'line:' + payload.line;
  if (payload.action === 'run-patrol') return 'multi-line-patrol';
  if (payload.action === 'run-w11-full') return 'w11-full-plan';
  if (payload.action === 'w11-resume') return 'w11-resume:' + payload.sourceTaskId;
  if (payload.action === 'w11-verify') return 'w11-verify:' + payload.sourceTaskId;
  return 'unknown';
}

export function emptyW12Resource() {
  return {
    basis: '耗时口径：W12 本机墙钟监督（开始→结束时间差）；CPU/内存未提供实时数据',
    measurementTiming: 'w12-wall-clock',
    durationMs: null,
    cpuAvailable: false,
    cpuBasis: '未采集：未提供子进程 CPU 汇总（不虚构实时采样）',
    cpuAvgPct: null,
    cpuTimeMs: null,
    logicalCpus: null,
    memoryAvailable: false,
    memoryBasis: '未采集：未提供子进程内存峰值（不虚构实时采样）',
    memoryPeakMB: null,
    rssUnit: null,
    resourceScope: null,
    resourceMethod: null,
    note: '仅记录 W12 墙钟监督耗时；CPU/内存缺测显式，不代表整机监控或实时采样。'
  };
}

function finiteNonNegative(value, max = 1e9) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= max ? value : null;
}
function intNonNegative(value, max = 1000000) {
  return Number.isInteger(value) && value >= 0 && value <= max ? value : null;
}
function safeLineText(value, maxLen = 180) {
  if (value === null || value === undefined) return null;
  const text = safeW12Text(value, maxLen);
  return text ? text : null;
}

export function sanitizeW12Resource(raw, base, wallDurationMs) {
  const out = Object.assign({}, emptyW12Resource(), base && typeof base === 'object' ? base : {});
  out.durationMs = finiteNonNegative(wallDurationMs, 1e12);
  if (!isPlainObject(raw)) return out;
  if (typeof raw.basis === 'string' && raw.basis.trim()) out.basis = safeW12Text(raw.basis, 160);
  if (W12_MEASUREMENT_TIMINGS.includes(raw.measurementTiming)) out.measurementTiming = raw.measurementTiming;
  out.cpuAvailable = raw.cpuAvailable === true;
  if (typeof raw.cpuBasis === 'string' && raw.cpuBasis.trim()) out.cpuBasis = safeW12Text(raw.cpuBasis, 180);
  if (typeof raw.memoryBasis === 'string' && raw.memoryBasis.trim()) out.memoryBasis = safeW12Text(raw.memoryBasis, 180);
  if (typeof raw.note === 'string' && raw.note.trim()) out.note = safeW12Text(raw.note, 200);
  out.cpuAvgPct = out.cpuAvailable ? finiteNonNegative(raw.cpuAvgPct, 1000000) : null;
  out.cpuTimeMs = out.cpuAvailable ? finiteNonNegative(raw.cpuTimeMs, 1e9) : null;
  out.logicalCpus = out.cpuAvailable ? intNonNegative(raw.logicalCpus, 1024) : null;
  out.memoryAvailable = raw.memoryAvailable === true;
  out.memoryPeakMB = out.memoryAvailable ? finiteNonNegative(raw.memoryPeakMB, 1e9) : null;
  out.rssUnit = typeof raw.rssUnit === 'string' && raw.rssUnit ? safeW12Text(raw.rssUnit, 20) : null;
  out.resourceScope = typeof raw.resourceScope === 'string' && raw.resourceScope ? safeW12Text(raw.resourceScope, 80) : null;
  out.resourceMethod = typeof raw.resourceMethod === 'string' && raw.resourceMethod ? safeW12Text(raw.resourceMethod, 80) : null;
  return out;
}

export function sanitizeLineSummaries(raw) {
  if (!Array.isArray(raw)) return [];
  const lineOrder = ['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W'];
  const seen = new Set();
  const out = [];
  for (const item of raw.slice(0, 16)) {
    if (!isPlainObject(item)) continue;
    if (!lineOrder.includes(item.line) || seen.has(item.line)) continue;
    seen.add(item.line);
    const source = W12_LINE_SUMMARY_SOURCES.includes(item.source) ? item.source : 'not-provided';
    const status = W12_LINE_SUMMARY_STATUSES.includes(item.status) ? item.status : 'unknown';
    out.push({
      line: item.line,
      source,
      status,
      cause: safeLineText(item.cause, 40) || null,
      testsTotal: intNonNegative(item.testsTotal),
      testsPassed: intNonNegative(item.testsPassed),
      testsFailed: intNonNegative(item.testsFailed),
      testsSkipped: intNonNegative(item.testsSkipped),
      durationMs: finiteNonNegative(item.durationMs, 1e12),
      exitCode: Number.isInteger(item.exitCode) && item.exitCode >= 0 && item.exitCode <= 255 ? item.exitCode : null,
      failedTests: safeLineText(item.failedTests, 160),
      gaps: safeLineText(item.gaps, 180),
      resourceAvailable: item.resourceAvailable === true ? true : (item.resourceAvailable === false ? false : null),
      cpuAvgPct: finiteNonNegative(item.cpuAvgPct, 1e6),
      memoryPeakMB: finiteNonNegative(item.memoryPeakMB, 1e9),
      cpuTimeMs: finiteNonNegative(item.cpuTimeMs, 1e9),
      logicalCpus: intNonNegative(item.logicalCpus, 1024),
      cpuBasis: safeLineText(item.cpuBasis, 80),
      rssUnit: safeLineText(item.rssUnit, 20),
      resourceScope: safeLineText(item.resourceScope, 80),
      resourceMethod: safeLineText(item.resourceMethod, 80),
      warnings: intNonNegative(item.warnings),
      failures: intNonNegative(item.failures),
      w09Alerts: safeLineText(item.w09Alerts, 160),
      w10Findings: safeLineText(item.w10Findings, 180),
      note: safeLineText(item.note, 160) || ''
    });
  }
  out.sort((a, b) => lineOrder.indexOf(a.line) - lineOrder.indexOf(b.line));
  return out;
}

const REPORT_SUMMARY_TEXT_KEYS = ['day', 'baselineStatus', 'patrolHealthStatus', 'knownGaps', 'gaps', 'localSuites', 'localResults',
  'localChecksStatus', 'patrolStatus', 'gateDecision', 'w09KnownGaps', 'w09Gaps', 'w10FindingsByLine', 'notes'];
const REPORT_SUMMARY_INT_KEYS = ['runsTotal', 'alertsTotal', 'followUpCount', 'failureAlerts', 'warningAlerts', 'confirmedRegressions',
  'coverageGaps', 'compatibilityAlerts', 'retestsOnDay', 'patrolExitCode', 'gateExitCode', 'findingCount', 'blockedFindings',
  'warningFindings', 'waivedFindings', 'w09AlertsTotal', 'w09FollowUpCount', 'w09Failures', 'w09Warnings'];

export function sanitizeReportSummary(raw) {
  if (raw === null || raw === undefined) return null;
  if (!isPlainObject(raw)) return null;
  if (!W12_REPORT_SUMMARY_SOURCES.includes(raw.source) || raw.validated !== true) return null;
  const out = { source: raw.source, validated: true, notes: safeLineText(raw.notes, 180) || '' };
  for (const key of REPORT_SUMMARY_TEXT_KEYS) {
    if (key === 'notes') continue;
    if (raw[key] !== undefined && raw[key] !== null) {
      const val = safeLineText(raw[key], 180);
      if (val !== null) out[key] = val;
    }
  }
  for (const key of REPORT_SUMMARY_INT_KEYS) {
    if (raw[key] !== undefined && raw[key] !== null) {
      const val = intNonNegative(raw[key]);
      if (val !== null) out[key] = val;
    }
  }
  return out;
}

function makeStage(id, label, dependsOn = []) {
  return {
    id, label, dependsOn: Array.isArray(dependsOn) ? dependsOn.slice() : [],
    status: 'pending', startedAt: null, finishedAt: null,
    durationMs: null, exitCode: null, message: null
  };
}

function initialStagesFor(payload) {
  if (payload.action === 'run-w11-full' || payload.action === 'w11-resume') {
    return W11_PLAN_GRAPH.map((g) => makeStage(g.id, g.label, g.dependsOn));
  }
  if (payload.action === 'run-line') return [makeStage('line', payload.line + ' 线小型验证', [])];
  if (payload.action === 'run-patrol') return [makeStage('patrol', 'W09 多线巡检与异常复验', [])];
  if (payload.action === 'w11-verify') return [makeStage('verify', 'W11 只读回读校验', [])];
  return [];
}

function normalizeStageStatus(status) {
  if (typeof status !== 'string') return null;
  return W12_STAGE_STATUSES.includes(status) ? status : null;
}


export function buildW12Snapshot(task, nowMs = Date.now()) {
  const base = {
    format: W12_SNAPSHOT_FORMAT,
    formatVersion: W12_FORMAT_VERSION,
    kind: 'task-snapshot',
    syntheticDemo: false,
    generatedAt: new Date(nowMs).toISOString(),
    source: 'w12-center-server',
    scope: 'W12 本机回环运行中心单任务脱敏快照',
    task: clone(task),
    limitations: W12_LIMITATIONS.slice()
  };
  const fingerprint = W11.w11HashCanonical(base);
  return Object.assign({}, base, { snapshotFingerprint: fingerprint });
}

const W12_TASK_KEYS = ['id', 'seq', 'action', 'label', 'line', 'sourceTaskId', 'retriedFromTaskId', 'targetKey', 'exclusive',
  'configSummary', 'config', 'dependencies', 'planGraph', 'stages', 'liveStage', 'state', 'outcome', 'exitCode', 'signal',
  'cancelRequested', 'waitReason', 'waitDetail', 'createdAt', 'updatedAt', 'startedAt', 'finishedAt', 'durationMs', 'resource',
  'lineSummaries', 'reportSummary', 'diagnosis', 'reasonCodes', 'advice', 'impact', 'engineering', 'source', 'artifacts', 'events'];
const W12_EVENT_KEYS = ['seq', 'at', 'type', 'taskId', 'state', 'outcome', 'stage', 'label', 'status', 'message', 'exitCode', 'durationMs'];
const W12_RESOURCE_KEYS = ['basis', 'measurementTiming', 'durationMs', 'cpuAvailable', 'cpuBasis', 'cpuAvgPct', 'cpuTimeMs', 'logicalCpus',
  'memoryAvailable', 'memoryBasis', 'memoryPeakMB', 'rssUnit', 'resourceScope', 'resourceMethod', 'note'];
const W12_STAGE_KEYS = ['id', 'label', 'dependsOn', 'status', 'startedAt', 'finishedAt', 'durationMs', 'exitCode', 'message'];
const W12_LINE_SUMMARY_KEYS = ['line', 'source', 'status', 'cause', 'testsTotal', 'testsPassed', 'testsFailed', 'testsSkipped', 'durationMs',
  'exitCode', 'failedTests', 'gaps', 'resourceAvailable', 'cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs', 'logicalCpus', 'cpuBasis',
  'rssUnit', 'resourceScope', 'resourceMethod', 'warnings', 'failures', 'w09Alerts', 'w10Findings', 'note'];
const W12_REPORT_TEXT_KEYS = ['day', 'baselineStatus', 'patrolHealthStatus', 'knownGaps', 'gaps', 'localSuites', 'localResults',
  'localChecksStatus', 'patrolStatus', 'gateDecision', 'w09KnownGaps', 'w09Gaps', 'w10FindingsByLine'];
const W12_REPORT_INT_KEYS = ['runsTotal', 'alertsTotal', 'followUpCount', 'failureAlerts', 'warningAlerts', 'confirmedRegressions',
  'coverageGaps', 'compatibilityAlerts', 'retestsOnDay', 'patrolExitCode', 'gateExitCode', 'findingCount', 'blockedFindings',
  'warningFindings', 'waivedFindings', 'w09AlertsTotal', 'w09FollowUpCount', 'w09Failures', 'w09Warnings'];

function isNullableTimestamp(value) { return value === null || (typeof value === 'string' && value.length <= 40 && Number.isFinite(Date.parse(value))); }
function isNullableNonNegNumber(value, max = 1e12) { return value === null || (typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= max); }
function isNullableInt(value, min = 0, max = 1000000) { return value === null || (Number.isInteger(value) && value >= min && value <= max); }
function isNullableString(value, max) { return value === null || (typeof value === 'string' && value.length <= max); }
function exactKeys(obj, keys) { return isPlainObject(obj) && Object.keys(obj).every((k) => keys.includes(k)) && keys.every((k) => k in obj); }

function validW12Stage(st) {
  if (!exactKeys(st, W12_STAGE_KEYS)) return false;
  if (typeof st.id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,31}$/.test(st.id)) return false;
  if (typeof st.label !== 'string' || st.label.length < 1 || st.label.length > 80) return false;
  if (!Array.isArray(st.dependsOn) || st.dependsOn.length > 12 || st.dependsOn.some((d) => typeof d !== 'string' || !/^[a-z0-9][a-z0-9-]{0,31}$/.test(d))) return false;
  if (!W12_STAGE_STATUSES.includes(st.status)) return false;
  if (!isNullableTimestamp(st.startedAt) || !isNullableTimestamp(st.finishedAt)) return false;
  if (!isNullableNonNegNumber(st.durationMs)) return false;
  if (!isNullableInt(st.exitCode, -32768, 32767)) return false;
  if (!isNullableString(st.message, 180)) return false;
  return true;
}

function validW12TaskShape(task) {
  if (!exactKeys(task, W12_TASK_KEYS)) return false;
  if (typeof task.id !== 'string' || !W12_TASK_ID_RE.test(task.id) || !Number.isInteger(task.seq) || task.seq < 1) return false;
  if (!W12_ACTION_NAMES.includes(task.action) || !W12_STATES.includes(task.state) || !W12_OUTCOMES.includes(task.outcome)) return false;
  if (typeof task.label !== 'string' || task.label.length < 1 || task.label.length > 120) return false;
  if (!(task.line === null || ['A', 'R', 'H', 'iOS'].includes(task.line))) return false;
  if (!(task.sourceTaskId === null || (typeof task.sourceTaskId === 'string' && W12_TASK_ID_RE.test(task.sourceTaskId)))) return false;
  if (!(task.retriedFromTaskId === null || (typeof task.retriedFromTaskId === 'string' && W12_TASK_ID_RE.test(task.retriedFromTaskId)))) return false;
  if (typeof task.targetKey !== 'string' || task.targetKey.length < 1 || task.targetKey.length > 80) return false;
  if (typeof task.exclusive !== 'boolean' || typeof task.cancelRequested !== 'boolean') return false;
  if (typeof task.configSummary !== 'string' || task.configSummary.length > 240 || !isPlainObject(task.config)) return false;
  if (!Array.isArray(task.dependencies) || task.dependencies.length > 8 || task.dependencies.some((d) => typeof d !== 'string' || !W12_TASK_ID_RE.test(d))) return false;
  if (!Array.isArray(task.planGraph) || task.planGraph.length > 12) return false;
  if (!Array.isArray(task.stages) || task.stages.length > 16 || task.stages.some((st) => !validW12Stage(st))) return false;
  if (!(task.liveStage === null || validW12Stage(task.liveStage))) return false;
  if (!(task.exitCode === null || Number.isInteger(task.exitCode))) return false;
  if (!(task.signal === null || (typeof task.signal === 'string' && /^[A-Z0-9]{1,16}$/.test(task.signal)))) return false;
  if (!(task.waitReason === null || typeof task.waitReason === 'string')) return false;
  if (!isNullableString(task.waitDetail, 200)) return false;
  for (const k of ['createdAt', 'updatedAt']) if (typeof task[k] !== 'string' || !Number.isFinite(Date.parse(task[k]))) return false;
  if (!isNullableTimestamp(task.startedAt) || !isNullableTimestamp(task.finishedAt)) return false;
  if (!isNullableNonNegNumber(task.durationMs)) return false;
  if (!exactKeys(task.resource, W12_RESOURCE_KEYS)) return false;
  const res = task.resource;
  if (typeof res.basis !== 'string' || typeof res.cpuBasis !== 'string' || typeof res.memoryBasis !== 'string' || typeof res.note !== 'string') return false;
  if (!W12_MEASUREMENT_TIMINGS.includes(res.measurementTiming)) return false;
  if (typeof res.cpuAvailable !== 'boolean' || typeof res.memoryAvailable !== 'boolean') return false;
  if (!isNullableNonNegNumber(res.cpuAvgPct, 1e6) || !isNullableNonNegNumber(res.cpuTimeMs, 1e9) ||
      !isNullableNonNegNumber(res.memoryPeakMB, 1e9) || !isNullableInt(res.logicalCpus, 0, 1024)) return false;
  if (!isNullableString(res.rssUnit, 20) || !isNullableString(res.resourceScope, 100) || !isNullableString(res.resourceMethod, 100)) return false;
  if (!Array.isArray(task.lineSummaries) || task.lineSummaries.length > 12) return false;
  for (const ls of task.lineSummaries) {
    if (!exactKeys(ls, W12_LINE_SUMMARY_KEYS)) return false;
    if (!['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W'].includes(ls.line) || !W12_LINE_SUMMARY_SOURCES.includes(ls.source) || !W12_LINE_SUMMARY_STATUSES.includes(ls.status)) return false;
    if (!isNullableString(ls.cause, 40) || !isNullableString(ls.failedTests, 160) || !isNullableString(ls.gaps, 180)) return false;
    for (const k of ['testsTotal', 'testsPassed', 'testsFailed', 'testsSkipped', 'warnings', 'failures']) if (!isNullableInt(ls[k])) return false;
    if (!isNullableNonNegNumber(ls.durationMs) || !isNullableInt(ls.exitCode, 0, 255)) return false;
    if (!(ls.resourceAvailable === null || typeof ls.resourceAvailable === 'boolean')) return false;
    if (!isNullableNonNegNumber(ls.cpuAvgPct, 1e6) || !isNullableNonNegNumber(ls.memoryPeakMB, 1e9) || !isNullableNonNegNumber(ls.cpuTimeMs, 1e9)) return false;
    if (!isNullableInt(ls.logicalCpus, 0, 1024)) return false;
    if (!isNullableString(ls.cpuBasis, 80) || !isNullableString(ls.rssUnit, 20) || !isNullableString(ls.resourceScope, 80) || !isNullableString(ls.resourceMethod, 80)) return false;
    if (!isNullableString(ls.w09Alerts, 160) || !isNullableString(ls.w10Findings, 180) || typeof ls.note !== 'string' || ls.note.length > 160) return false;
  }
  if (!(task.reportSummary === null || (() => {
    const r = task.reportSummary;
    const allowed = ['source', 'validated', 'notes', ...W12_REPORT_TEXT_KEYS, ...W12_REPORT_INT_KEYS];
    if (!isPlainObject(r) || Object.keys(r).some((k) => !allowed.includes(k))) return false;
    if (!W12_REPORT_SUMMARY_SOURCES.includes(r.source) || r.validated !== true || typeof r.notes !== 'string' || r.notes.length > 180) return false;
    for (const k of W12_REPORT_TEXT_KEYS) if (r[k] !== undefined && !isNullableString(r[k], 180)) return false;
    for (const k of W12_REPORT_INT_KEYS) if (r[k] !== undefined && !isNullableInt(r[k])) return false;
    return true;
  })())) return false;
  if (typeof task.diagnosis !== 'string' || typeof task.advice !== 'string' || typeof task.impact !== 'string' || !isPlainObject(task.engineering)) return false;
  if (!Array.isArray(task.reasonCodes) || task.reasonCodes.length > 20 || task.reasonCodes.some((c) => typeof c !== 'string' || !/^[a-z0-9-]{1,48}$/.test(c))) return false;
  if (!isPlainObject(task.source) || !Array.isArray(task.source.evidenceDirs) || !isPlainObject(task.artifacts)) return false;
  if (!Array.isArray(task.events) || task.events.length > W12_MAX_TASK_EVENTS) return false;
  for (const ev of task.events) {
    if (!exactKeys(ev, W12_EVENT_KEYS)) return false;
    if (!Number.isInteger(ev.seq) || ev.seq < 1 || typeof ev.type !== 'string' || !/^[a-z0-9-]{1,40}$/.test(ev.type)) return false;
    if (typeof ev.at !== 'string' || !Number.isFinite(Date.parse(ev.at)) || typeof ev.message !== 'string' || ev.message.length > 220) return false;
    if (!(ev.taskId === null || (typeof ev.taskId === 'string' && W12_TASK_ID_RE.test(ev.taskId)))) return false;
    if (!(ev.state === null || W12_STATES.includes(ev.state))) return false;
    if (!(ev.outcome === null || W12_OUTCOMES.includes(ev.outcome))) return false;
    if (!isNullableString(ev.stage, 60) || !isNullableString(ev.label, 80)) return false;
    if (!(ev.status === null || W12_STAGE_STATUSES.includes(ev.status))) return false;
    if (!(ev.exitCode === null || Number.isInteger(ev.exitCode))) return false;
    if (!isNullableNonNegNumber(ev.durationMs)) return false;
  }
  return true;
}

export function verifyW12Snapshot(raw) {
  if (!isPlainObject(raw)) return { ok: false, error: '快照不是 JSON 对象' };
  const keys = ['format', 'formatVersion', 'kind', 'syntheticDemo', 'generatedAt', 'source', 'scope', 'task', 'limitations', 'snapshotFingerprint'];
  if (Object.keys(raw).some((key) => !keys.includes(key)) || keys.some((key) => !(key in raw))) {
    return { ok: false, error: '快照顶层字段不符合格式白名单' };
  }
  if (raw.format !== W12_SNAPSHOT_FORMAT || raw.formatVersion !== W12_FORMAT_VERSION || raw.kind !== 'task-snapshot' ||
      raw.syntheticDemo !== false || raw.source !== 'w12-center-server' || typeof raw.scope !== 'string' ||
      !Array.isArray(raw.limitations) || raw.limitations.length > 16) {
    return { ok: false, error: '快照格式、版本或来源标识无效' };
  }
  if (typeof raw.generatedAt !== 'string' || raw.generatedAt.length > 40 || !Number.isFinite(Date.parse(raw.generatedAt))) {
    return { ok: false, error: '快照时间无效' };
  }
  if (!isPlainObject(raw.task) || typeof raw.task.id !== 'string' || !W12_TASK_ID_RE.test(raw.task.id) ||
      !W12_ACTION_NAMES.includes(raw.task.action) || !W12_STATES.includes(raw.task.state) ||
      !W12_OUTCOMES.includes(raw.task.outcome) || typeof raw.task.label !== 'string' ||
      !Array.isArray(raw.task.events) || raw.task.events.length > W12_MAX_TASK_EVENTS) {
    return { ok: false, error: '快照任务字段无效' };
  }
  if (!validW12TaskShape(raw.task)) return { ok: false, error: '快照任务字段不符合白名单/类型/阶段/逐线摘要/资源口径结构' };
  if (!Array.isArray(raw.limitations) || raw.limitations.some((x) => typeof x !== 'string')) {
    return { ok: false, error: '快照限制说明无效' };
  }
  if (typeof raw.snapshotFingerprint !== 'string' || !W12_HASH_RE.test(raw.snapshotFingerprint)) {
    return { ok: false, error: '快照指纹格式无效' };
  }
  const base = {};
  keys.forEach((key) => { if (key !== 'snapshotFingerprint') base[key] = raw[key]; });
  const expected = W11.w11HashCanonical(base);
  if (expected !== raw.snapshotFingerprint) return { ok: false, error: '快照指纹不匹配（内容被篡改或损坏）' };
  return { ok: true, snapshot: raw };
}

export function renderW12SnapshotMarkdown(snapshot) {
  const verified = verifyW12Snapshot(snapshot);
  if (!verified.ok) return null;
  const t = snapshot.task;
  const lines = [];
  lines.push('# W12 任务脱敏快照');
  lines.push('');
  lines.push('- 格式：' + W12_SNAPSHOT_FORMAT + ' / ' + W12_FORMAT_VERSION);
  lines.push('- 快照指纹：`' + snapshot.snapshotFingerprint + '`');
  lines.push('- 生成时间：' + snapshot.generatedAt);
  lines.push('- 真实/演示：真实（syntheticDemo=false）');
  lines.push('');
  lines.push('## 任务');
  lines.push('');
  lines.push('- 任务 ID：`' + t.id + '`');
  lines.push('- 动作：`' + t.action + '` / ' + safeW12Text(t.label, 120));
  lines.push('- 状态：`' + t.state + '` / 结果：`' + t.outcome + '` / 退出码：' + (t.exitCode === null ? '—' : String(t.exitCode)));
  lines.push('- 创建：' + t.createdAt + '；开始：' + (t.startedAt || '—') + '；结束：' + (t.finishedAt || '—') + '；耗时：' + (t.durationMs === null ? '—' : t.durationMs + ' ms'));
  if (t.sourceTaskId) lines.push('- 来源任务：`' + t.sourceTaskId + '`');
  if (t.retriedFromTaskId) lines.push('- 重试来源：`' + t.retriedFromTaskId + '`');
  lines.push('- 诊断：' + safeW12Text(t.diagnosis, 240));
  lines.push('- 影响说明：' + safeW12Text(t.impact, 260));
  lines.push('- 复验建议：' + safeW12Text(t.advice, 260));
  lines.push('');
  lines.push('## 资源口径（区分 W12 墙钟与任务后采样汇总）');
  lines.push('');
  lines.push('- 耗时口径：' + safeW12Text(t.resource.basis, 160));
  lines.push('- 计时类型：`' + safeW12Text(t.resource.measurementTiming || 'w12-wall-clock', 60) + '`；W12 监督耗时：' + (t.resource.durationMs === null ? '—' : t.resource.durationMs + ' ms'));
  if (t.resource.cpuAvailable) {
    lines.push('- CPU：' + (t.resource.cpuAvgPct === null ? '逐线见下表（任务后汇总）' : t.resource.cpuAvgPct + '%（任务后汇总）') + '；口径：' + safeW12Text(t.resource.cpuBasis, 160) + (t.resource.logicalCpus === null ? '' : '；逻辑核 ' + t.resource.logicalCpus));
  } else {
    lines.push('- CPU：未采集（缺测）：' + safeW12Text(t.resource.cpuBasis, 160));
  }
  if (t.resource.memoryAvailable) {
    lines.push('- 内存：' + (t.resource.memoryPeakMB === null ? '逐线见下表（任务后汇总）' : t.resource.memoryPeakMB + ' ' + (t.resource.rssUnit || 'MB') + '（任务后峰值汇总）') + '；口径：' + safeW12Text(t.resource.memoryBasis, 160));
  } else {
    lines.push('- 内存：未采集（缺测）：' + safeW12Text(t.resource.memoryBasis, 160));
  }
  lines.push('- 口径说明：' + safeW12Text(t.resource.note || '—', 200));
  lines.push('');
  lines.push('## 阶段与当前节点');
  lines.push('');
  if (!Array.isArray(t.stages) || !t.stages.length) lines.push('- 无阶段记录');
  else t.stages.forEach((st) => {
    const deps = st.dependsOn && st.dependsOn.length ? st.dependsOn.join('、') : '无';
    lines.push('- 阶段 `' + safeW12Text(st.id, 40) + '` ' + safeW12Text(st.label, 80) + '：状态 `' + safeW12Text(st.status, 30) + '`；依赖 ' + deps + '；耗时 ' + (st.durationMs === null ? '—' : st.durationMs + ' ms') + '；退出码 ' + (st.exitCode === null ? '—' : st.exitCode) + (st.message ? '；' + safeW12Text(st.message, 180) : ''));
  });
  lines.push('');
  lines.push('## 逐线测试/资源/告警缺口摘要（任务后汇总）');
  lines.push('');
  if (!Array.isArray(t.lineSummaries) || !t.lineSummaries.length) lines.push('- 尚无逐线摘要');
  else t.lineSummaries.forEach((ls) => {
    const tests = ls.testsTotal === null ? '未提供' : (ls.testsPassed + '/' + ls.testsTotal + ' 通过，失败 ' + ls.testsFailed + '，跳过 ' + ls.testsSkipped);
    const cpu = ls.cpuAvgPct === null ? '—' : ls.cpuAvgPct + '%';
    const mem = ls.memoryPeakMB === null ? '—' : ls.memoryPeakMB + ' ' + (ls.rssUnit || 'MB');
    lines.push('- 线 `' + ls.line + '`（' + ls.source + '）：状态 `' + ls.status + '`；测试 ' + tests + '；CPU ' + cpu + '；峰值内存 ' + mem + '；告警/失败 ' + (ls.warnings === null ? '—' : ls.warnings) + '/' + (ls.failures === null ? '—' : ls.failures) + (ls.gaps ? '；缺口 ' + safeW12Text(ls.gaps, 140) : '') + (ls.failedTests ? '；失败测试 ' + safeW12Text(ls.failedTests, 120) : '') + (ls.note ? '；' + safeW12Text(ls.note, 140) : ''));
  });
  lines.push('');
  if (t.reportSummary) {
    lines.push('## 已校验报告摘要');
    lines.push('');
    Object.keys(t.reportSummary).sort().forEach((key) => {
      const value = t.reportSummary[key];
      lines.push('- ' + key + '：' + safeW12Text(value === null ? '—' : String(value), 200));
    });
    lines.push('');
  }
  lines.push('## 工程结果字段');
  lines.push('');
  const eng = t.engineering || {};
  const engKeys = Object.keys(eng).sort();
  if (!engKeys.length) lines.push('- 无（排队/取消或未产出工程结果）');
  else engKeys.forEach((key) => {
    const value = eng[key];
    const rendered = value === null ? '—' : (typeof value === 'object' ? JSON.stringify(value) : String(value));
    lines.push('- ' + key + '：' + safeW12Text(rendered, 240));
  });
  lines.push('');
  lines.push('## 来源链与证据目录');
  lines.push('');
  lines.push('- 执行器：' + safeW12Text(t.source.runner, 80));
  (t.source.evidenceDirs || []).forEach((dir) => lines.push('- 证据目录：`' + safeW12Text(dir, 120) + '`'));
  const artifactKeys = t.artifacts && typeof t.artifacts === 'object' ? Object.keys(t.artifacts).sort() : [];
  artifactKeys.forEach((key) => lines.push('- 产物 `' + key + '`：`' + safeW12Text(t.artifacts[key], 140) + '`'));
  lines.push('');
  lines.push('## 阶段/事件时间线（节选）');
  lines.push('');
  if (!t.events.length) lines.push('- 无事件');
  else t.events.slice(-40).forEach((ev) => {
    lines.push('- ' + ev.at + ' `' + ev.type + '`' + (ev.stage ? ' [' + safeW12Text(ev.stage, 60) + ']' : '') + (ev.status ? '（' + safeW12Text(ev.status, 30) + '）' : '') + (ev.durationMs !== null && ev.durationMs !== undefined ? ' ' + ev.durationMs + ' ms' : '') + '：' + safeW12Text(ev.message, 200));
  });
  lines.push('');
  lines.push('## 限制');
  lines.push('');
  snapshot.limitations.forEach((item) => lines.push('- ' + safeW12Text(item, 240)));
  lines.push('');
  return lines.join('\n');
}

export class W12Engine {
  constructor(options = {}) {
    if (typeof options.runner !== 'function') throw new Error('W12Engine 需要注入 runner');
    this.runner = options.runner;
    this.now = typeof options.now === 'function' ? options.now : () => Date.now();
    this.idFactory = typeof options.idFactory === 'function' ? options.idFactory : createW12Id;
    this.persistRoot = options.persistRoot || null;
    this.evidenceRoot = options.evidenceRoot || null;
    this.repoRoot = options.repoRoot || null;
    this.artifactParentReal = options.artifactParentReal || null;
    this.onStateChange = typeof options.onStateChange === 'function' ? options.onStateChange : null;
    this.onEvent = typeof options.onEvent === 'function' ? options.onEvent : null;
    this.w13 = options.w13Monitor || options.w13 || null;
    const custom = options.limits || {};
    const rate = Object.assign({}, W12_DEFAULT_LIMITS.rateLimit, custom.rateLimit || {});
    const timeouts = Object.assign({}, W12_DEFAULT_LIMITS.taskTimeoutsMs, custom.taskTimeoutsMs || {});
    this.limits = Object.assign({}, W12_DEFAULT_LIMITS, custom, {
      rateLimit: Object.freeze({ maxSubmissions: rate.maxSubmissions, windowMs: rate.windowMs }),
      taskTimeoutsMs: Object.freeze(timeouts)
    });
    this.tasks = new Map();
    this.taskOrder = [];
    this.events = [];
    this.nextSeq = 1;
    this.nextTaskSeq = 1;
    this.totalCreated = 0;
    this.submissionTimes = [];
    this.active = new Map();
    this.shuttingDown = false;
    this.shutdownReason = null;
  }

  _iso(ms = this.now()) { return new Date(ms).toISOString(); }

  _emit(type, task, message, extra = {}) {
    const seq = this.nextSeq++;
    const status = normalizeStageStatus(extra.status);
    const durationMs = finiteNonNegative(extra.durationMs, 1e12);
    const event = {
      seq,
      at: this._iso(),
      type: String(type),
      taskId: task ? task.id : null,
      state: task ? task.state : null,
      outcome: task ? task.outcome : null,
      stage: extra.stage ? safeW12Text(extra.stage, 60) : null,
      label: extra.label ? safeW12Text(extra.label, 80) : null,
      status,
      message: safeW12Text(message, 220),
      exitCode: Number.isInteger(extra.exitCode) ? extra.exitCode : null,
      durationMs
    };
    this.events.push(event);
    if (this.events.length > W12_MAX_GLOBAL_EVENTS) this.events = this.events.slice(-W12_MAX_GLOBAL_EVENTS);
    if (task) {
      task.events.push(event);
      if (task.events.length > W12_MAX_TASK_EVENTS) task.events = task.events.slice(-W12_MAX_TASK_EVENTS);
      task.updatedAt = event.at;
    }
    if (this.onEvent) { try { this.onEvent(event); } catch (error) { /* 事件订阅方隔离 */ } }
    if (this.onStateChange) { try { this.onStateChange(); } catch (error) { /* 订阅方隔离 */ } }
    return event;
  }

  _updateStageFromEvent(task, rawEvent, at) {
    if (!task || !rawEvent || typeof rawEvent.stage !== 'string') return;
    const stageId = rawEvent.stage;
    if (!/^[a-z0-9][a-z0-9-]{0,31}$/.test(stageId)) return;
    let stage = Array.isArray(task.stages) ? task.stages.find((st) => st.id === stageId) : null;
    if (!stage) {
      if (task.stages.length >= 16) return;
      stage = makeStage(stageId, safeW12Text(rawEvent.label || stageId, 80), []);
      task.stages.push(stage);
    }
    if (rawEvent.label) stage.label = safeW12Text(rawEvent.label, 80);
    const status = normalizeStageStatus(rawEvent.status);
    if (status) {
      stage.status = status;
      if (status === 'running' || status === 'retry') {
        if (!stage.startedAt) stage.startedAt = at;
        stage.finishedAt = null;
        stage.durationMs = null;
      } else if (['passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'skipped', 'canceled', 'timed-out', 'error'].includes(status)) {
        if (!stage.startedAt) stage.startedAt = at;
        stage.finishedAt = at;
      }
    }
    if (Number.isFinite(rawEvent.durationMs) && rawEvent.durationMs >= 0) {
      stage.durationMs = Number(rawEvent.durationMs.toFixed(3));
    } else if (stage.finishedAt && stage.startedAt && stage.durationMs === null) {
      stage.durationMs = Math.max(0, Number((Date.parse(stage.finishedAt) - Date.parse(stage.startedAt)).toFixed(3)));
    }
    if (Number.isInteger(rawEvent.exitCode)) stage.exitCode = rawEvent.exitCode;
    if (rawEvent.message) stage.message = safeW12Text(rawEvent.message, 180);
    const running = task.stages.some((st) => st.status === 'running' || st.status === 'retry');
    if (status === 'running' || status === 'retry') task.liveStage = clone(stage);
    else if (!running && (status || stage.status !== 'pending')) task.liveStage = clone(stage);
  }

  _finalizeStages(task, state, outcome) {
    if (!Array.isArray(task.stages)) return;
    const terminalStatus = state === 'canceled' ? 'canceled'
      : (state === 'timed-out' ? 'timed-out'
        : (state === 'error' ? 'error'
          : (['passed', 'warning', 'blocked', 'insufficient', 'check-failed'].includes(outcome) ? outcome : 'error')));
    for (const stage of task.stages) {
      if (stage.status === 'running' || stage.status === 'retry') {
        stage.status = terminalStatus;
        if (!stage.startedAt) stage.startedAt = task.finishedAt;
        stage.finishedAt = task.finishedAt;
        if (stage.durationMs === null) {
          stage.durationMs = Math.max(0, Number((Date.parse(stage.finishedAt) - Date.parse(stage.startedAt)).toFixed(3)));
        }
        if (stage.exitCode === null && task.exitCode !== null) stage.exitCode = task.exitCode;
        stage.message = task.diagnosis;
      } else if (state === 'canceled' && stage.status === 'queued') {
        stage.status = 'canceled';
        stage.finishedAt = task.finishedAt;
        stage.message = '任务已取消，阶段未启动';
      }
    }
    if (!task.liveStage || ['running', 'retry'].includes(task.liveStage.status)) {
      const finished = task.stages.filter((st) => st.finishedAt).sort((a, b) => Date.parse(b.finishedAt) - Date.parse(a.finishedAt));
      task.liveStage = finished.length ? clone(finished[0]) : (task.stages.length ? clone(task.stages[0]) : null);
    }
  }

  _pruneRateLimit(nowMs) {
    const windowMs = this.limits.rateLimit.windowMs;
    this.submissionTimes = this.submissionTimes.filter((stamp) => nowMs - stamp < windowMs);
  }

  _checkRateLimit() {
    const nowMs = this.now();
    this._pruneRateLimit(nowMs);
    if (this.submissionTimes.length >= this.limits.rateLimit.maxSubmissions) {
      const oldest = this.submissionTimes[0];
      const retryAfterMs = Math.max(1, this.limits.rateLimit.windowMs - (nowMs - oldest));
      fail(429, 'rate-limited', '提交过于频繁（触发本机限流），请稍后重试', { retryAfterMs });
    }
    this.submissionTimes.push(nowMs);
  }

  _pendingTasks() {
    let count = 0;
    for (const task of this.tasks.values()) if (!W12_TERMINAL_STATES.includes(task.state)) count += 1;
    return count;
  }

  _queuedTasks() {
    return this.taskOrder.map((id) => this.tasks.get(id)).filter((t) => t && t.state === 'queued');
  }

  _trimHistory() {
    if (!Number.isInteger(this.limits.historyLimit) || this.limits.historyLimit <= 0) return;
    while (this.taskOrder.length > this.limits.historyLimit) {
      let victim = null;
      for (const id of this.taskOrder) {
        const task = this.tasks.get(id);
        if (!task) continue;
        if (W12_TERMINAL_STATES.includes(task.state)) { victim = id; break; }
      }
      if (!victim) break;
      this.taskOrder = this.taskOrder.filter((id) => id !== victim);
      this.tasks.delete(victim);
    }
  }

  _recordRateAndQueueLimit() {
    this._checkRateLimit();
  }

  _resolveSourceTask(payload) {
    const def = W12_ACTION_DEFS[payload.action];
    if (!def.sourceRequired) return null;
    const source = this.tasks.get(payload.sourceTaskId);
    if (!source) fail(404, 'source-not-found', '来源任务不存在或已超出内存历史（旧磁盘证据仍保留，但需通过 W11 CLI 显式操作）');
    if (!W12_TERMINAL_STATES.includes(source.state)) fail(409, 'dependency-active', '来源任务尚未结束，不能复验/恢复/重试；请等待其完成或先取消');
    const artifacts = source.artifacts || {};
    if (payload.action === 'w11-verify') {
      if (!artifacts.w11Receipt || !artifacts.w11EvidenceDir) fail(409, 'dependency-unavailable', '来源任务没有可回读校验的 W11 脱敏回执');
    } else if (payload.action === 'w11-resume') {
      if (!artifacts.w11EvidenceDir || !artifacts.w11Receipt) fail(409, 'dependency-unavailable', '来源任务没有可恢复的 W11 运行目录与回执');
    }
    return source;
  }

  _newTask(payload, extra = {}) {
    const def = W12_ACTION_DEFS[payload.action];
    const line = payload.action === 'run-line' ? payload.line : null;
    const label = payload.action === 'run-line' ? `${line} 线小型验证` : def.label();
    const configSummary = payload.action === 'run-line' ? W12_LINE_DEFS[line].scope : def.description();
    let id = this.idFactory();
    for (let attempt = 0; this.tasks.has(id) && attempt < 8; attempt += 1) id = this.idFactory();
    if (this.tasks.has(id)) fail(500, 'id-exhausted', '无法生成唯一任务 ID');
    const task = {
      id,
      seq: this.nextTaskSeq++,
      action: payload.action,
      label,
      line,
      sourceTaskId: payload.sourceTaskId || null,
      retriedFromTaskId: extra.retriedFromTaskId || null,
      targetKey: computeTargetKey(payload),
      exclusive: def.exclusive,
      configSummary,
      config: clone(payload),
      dependencies: payload.sourceTaskId ? [payload.sourceTaskId] : [],
      planGraph: (payload.action === 'run-w11-full' || payload.action === 'w11-resume') ? clone(W11_PLAN_GRAPH) : [],
      stages: initialStagesFor(payload),
      liveStage: null,
      state: 'queued',
      outcome: 'pending',
      exitCode: null,
      signal: null,
      cancelRequested: false,
      waitReason: 'queued',
      waitDetail: '已进入队列，等待调度',
      createdAt: this._iso(),
      updatedAt: this._iso(),
      startedAt: null,
      finishedAt: null,
      durationMs: null,
      resource: emptyW12Resource(),
      lineSummaries: [],
      reportSummary: null,
      diagnosis: '已进入队列，尚未执行',
      reasonCodes: [],
      advice: '等待调度；可取消排队，或等待任务完成后查看详情。',
      impact: '尚未执行，未产生工程结论。',
      engineering: {},
      source: {
        runner: def.runner,
        evidenceDirs: []
      },
      artifacts: {},
      events: []
    };
    return task;
  }

  submitAction(body, meta = {}) {
    this._recordRateAndQueueLimit();
    if (this.shuttingDown) fail(503, 'shutting-down', '服务正在关闭，不再接受新任务');
    const payload = validateActionRequest(body);
    const source = this._resolveSourceTask(payload);
    const targetKey = computeTargetKey(payload);
    const activeDuplicate = this.taskOrder.map((id) => this.tasks.get(id)).find((t) => t && t.targetKey === targetKey && !W12_TERMINAL_STATES.includes(t.state));
    if (activeDuplicate) fail(409, 'duplicate-active', '同目标任务已在排队或运行中（防止重复提交与同目标重入）');
    if (this._pendingTasks() >= this.limits.maxPending) fail(429, 'pending-limit', '任务队列/运行总数已达上限，请等待完成、取消或缩小并发');
    if (this._queuedTasks().length >= this.limits.maxQueued) fail(429, 'queue-limit', '排队任务数已达上限，请等待完成或取消排队任务');
    if (!this.artifactParentReal && payload.action === 'run-w11-full') {
      fail(409, 'artifact-parent-not-configured', '服务启动时未配置安全外部 --artifact-parent（或 W11_TEST_EXTERNAL_PARENT），拒绝执行 W11 完整计划');
    }
    if (!this.artifactParentReal && payload.action === 'w11-resume') {
      fail(409, 'artifact-parent-not-configured', '服务启动时未配置安全外部 --artifact-parent（或 W11_TEST_EXTERNAL_PARENT），拒绝恢复 W11 完整计划');
    }
    if (this.repoRoot === null && (payload.action === 'run-line' || payload.action === 'run-patrol' || payload.action === 'run-w11-full' || payload.action === 'w11-resume' || payload.action === 'w11-verify')) {
      // 测试引擎可注入 runner，不强制 repoRoot；真实 runner 会自行校验上下文。
    }
    const task = this._newTask(payload, { retriedFromTaskId: meta.retriedFromTaskId || null });
    this.tasks.set(task.id, task);
    this.taskOrder.push(task.id);
    this.totalCreated += 1;
    this._trimHistory();
    this._emit('task-queued', task, '任务已进入队列（预定义动作，等待资源预算）', { status: 'queued' });
    this._schedule();
    return this.getTask(task.id);
  }

  retryTask(taskId) {
    this._recordRateAndQueueLimit();
    if (this.shuttingDown) fail(503, 'shutting-down', '服务正在关闭，不再接受重试任务');
    if (typeof taskId !== 'string' || !W12_TASK_ID_RE.test(taskId)) fail(400, 'invalid-task-id', '任务 ID 无效');
    const task = this.tasks.get(taskId);
    if (!task) fail(404, 'task-not-found', '任务不存在或已超出内存历史');
    if (!W12_TERMINAL_STATES.includes(task.state)) fail(409, 'not-terminal', '排队或运行中的任务不能重试；请等待结束或先取消');
    const payload = { action: task.action };
    if (task.action === 'run-line') payload.line = task.line;
    if (task.action === 'w11-resume' || task.action === 'w11-verify') payload.sourceTaskId = task.sourceTaskId;
    return this._submitValidatedRetry(payload, task.id);
  }

  _submitValidatedRetry(payload, retriedFromTaskId) {
    if (this.shuttingDown) fail(503, 'shutting-down', '服务正在关闭，不再接受重试任务');
    const source = this._resolveSourceTask(payload);
    const targetKey = computeTargetKey(payload);
    const activeDuplicate = this.taskOrder.map((id) => this.tasks.get(id)).find((t) => t && t.targetKey === targetKey && !W12_TERMINAL_STATES.includes(t.state));
    if (activeDuplicate) fail(409, 'duplicate-active', '同目标新任务已在排队或运行中（防止重复提交与同目标重入）');
    if (this._pendingTasks() >= this.limits.maxPending) fail(429, 'pending-limit', '任务队列/运行总数已达上限，请等待完成、取消或缩小并发');
    if (this._queuedTasks().length >= this.limits.maxQueued) fail(429, 'queue-limit', '排队任务数已达上限，请等待完成或取消排队任务');
    if (!this.artifactParentReal && (payload.action === 'run-w11-full' || payload.action === 'w11-resume')) {
      fail(409, 'artifact-parent-not-configured', '服务启动时未配置安全外部 --artifact-parent（或 W11_TEST_EXTERNAL_PARENT），拒绝执行 W11 任务');
    }
    const task = this._newTask(payload, { retriedFromTaskId });
    this.tasks.set(task.id, task);
    this.taskOrder.push(task.id);
    this.totalCreated += 1;
    this._trimHistory();
    this._emit('task-queued', task, `重试来源 ${retriedFromTaskId}：已创建新任务记录（保留旧记录与证据链）`, { status: 'queued' });
    this._schedule();
    return this.getTask(task.id);
  }

  async cancelTask(taskId) {
    if (typeof taskId !== 'string' || !W12_TASK_ID_RE.test(taskId)) fail(400, 'invalid-task-id', '任务 ID 无效');
    const task = this.tasks.get(taskId);
    if (!task) fail(404, 'task-not-found', '任务不存在或已超出内存历史');
    if (W12_TERMINAL_STATES.includes(task.state)) fail(409, 'not-cancelable', '任务已结束，不能取消');
    if (task.state === 'queued') {
      task.cancelRequested = true;
      task.state = 'canceled';
      task.outcome = 'canceled';
      task.finishedAt = this._iso();
      task.durationMs = 0;
      task.resource.durationMs = 0;
      task.waitReason = null;
      task.waitDetail = null;
      task.diagnosis = '已在队列中取消（未执行命令，未产生子进程）';
      task.reasonCodes = ['canceled-queued'];
      task.advice = '如需执行，请重新提交任务或重试生成新记录。';
      task.impact = '未执行；不影响其他任务与工程结论。';
      this._emit('task-canceled', task, '排队任务已取消（未启动子进程）');
      await this._persistTaskResult(task);
      this._trimHistory();
      this._schedule();
      return this.getTask(taskId);
    }
    if (task.state === 'running') {
      if (task.cancelRequested) return this.getTask(taskId);
      task.cancelRequested = true;
      this._emit('task-cancel-requested', task, '已请求取消运行中任务：将终止子进程树，仅清理可核验归属的本任务资源（不扫描删除其他同前缀临时目录）');
      const run = this.active.get(taskId);
      if (run && run.controller) run.controller.abort('cancel');
      return this.getTask(taskId);
    }
    fail(409, 'not-cancelable', '任务当前状态不可取消');
  }

  _updateWaitReasons() {
    const queued = this._queuedTasks();
    const running = Array.from(this.active.values()).map((r) => r.task);
    const runningExclusive = running.some((t) => t.exclusive);
    const headExclusive = queued.length > 0 && queued[0].exclusive;
    queued.forEach((task, index) => {
      if (runningExclusive) {
        task.waitReason = 'exclusive-running';
        task.waitDetail = '当前有独占大任务/性能采样任务运行，等待其结束（避免相互干扰）';
      } else if (headExclusive && index > 0) {
        task.waitReason = 'queued-behind-exclusive';
        task.waitDetail = '前方独占大任务/性能采样任务优先排队，等待其完成后再执行';
      } else if (headExclusive && index === 0) {
        task.waitReason = 'exclusive-wait';
        task.waitDetail = '独占大任务/性能采样需等待当前运行任务全部结束后单独执行';
      } else if (this._pendingTasks() >= this.limits.maxPending) {
        task.waitReason = 'pending-limit';
        task.waitDetail = '等待队列/运行总数上限释放';
      } else {
        task.waitReason = 'concurrency-limit';
        task.waitDetail = `并发上限 ${this.limits.maxConcurrency} 已占满，等待现有任务完成`;
      }
    });
  }

  _schedule() {
    if (this.shuttingDown) { this._updateWaitReasons(); return; }
    let safety = 0;
    while (!this.shuttingDown && safety < 64) {
      safety += 1;
      const queued = this._queuedTasks();
      if (!queued.length) break;
      const candidate = queued[0];
      const running = Array.from(this.active.values()).map((r) => r.task);
      const runningExclusive = running.some((t) => t.exclusive);
      if (candidate.exclusive) {
        if (running.length > 0) break;
      } else {
        if (runningExclusive) break;
        if (running.length >= this.limits.maxConcurrency) break;
      }
      this._startTask(candidate);
    }
    this._updateWaitReasons();
  }

  _runnerEmit(task, event) {
    if (!task || !event) return;
    const type = typeof event.type === 'string' ? event.type : 'task-stage';
    const emitted = this._emit(type, task, event.message || event.diagnosis || '阶段事件', {
      stage: event.stage || null,
      label: event.label || null,
      status: event.status || null,
      durationMs: Number.isFinite(event.durationMs) ? event.durationMs : null,
      exitCode: Number.isInteger(event.exitCode) ? event.exitCode : null
    });
    this._updateStageFromEvent(task, event, emitted.at);
  }

  _startTask(task) {
    task.state = 'running';
    task.startedAt = this._iso();
    task.waitReason = null;
    task.waitDetail = null;
    task.diagnosis = '任务运行中（本机前台有界监督）';
    task.advice = '可等待完成或请求取消；取消将终止子进程树，仅清理可核验归属的本任务资源。';
    task.impact = '运行中，尚未产生工程结论。';
    this._emit('task-started', task, '任务开始执行（本机白名单执行器，无 shell/无外网）');
    if (this.w13) { try { this.w13.beginTask(task); } catch (error) { /* W13 采样器异常不影响 W12 任务 */ } }
    const controller = new AbortController();
    const runState = { task, controller, promise: null, startedAt: this.now() };
    this.active.set(task.id, runState);
    const context = {
      signal: controller.signal,
      emit: (event) => this._runnerEmit(task, event),
      evidenceRoot: this.evidenceRoot,
      repoRoot: this.repoRoot,
      artifactParentReal: this.artifactParentReal,
      sourceTask: task.sourceTaskId ? this.getTask(task.sourceTaskId) : null,
      taskId: task.id,
      limits: {
        timeoutMs: this.limits.taskTimeoutsMs[task.action],
        maxOutputBytes: 524288
      }
    };
    const publicTask = clone(task);
    const invokeRunner = () => this.runner(publicTask, context);
    const resultPromise = Promise.resolve()
      .then(() => (this.w13 && typeof this.w13.runTask === 'function' ? this.w13.runTask(task, invokeRunner) : invokeRunner()))
      .catch((error) => {
        if (error instanceof W12Error) {
          return {
            state: 'error', outcome: 'error', exitCode: null, signal: null,
            diagnosis: error.safeMessage,
            reasonCodes: [error.code],
            advice: '执行器拒绝或校验失败；请检查配置/来源任务后重试新记录。',
            impact: '任务未产生可交付工程结果；不授予合并，其他任务不受影响。',
            engineering: {}
          };
        }
        const code = error && typeof error.code === 'string' && /^[a-z0-9-]{1,40}$/.test(error.code) ? error.code : 'runner-error';
        return {
          state: 'error', outcome: 'error', exitCode: null, signal: null,
          diagnosis: '任务执行器发生脱敏错误（未保存原始错误/路径/日志）',
          reasonCodes: [code],
          advice: '可重试生成新记录；若持续失败请查看服务终端脱敏提示。',
          impact: '任务未完成；不授予合并，其他任务不受影响。',
          engineering: {}
        };
      });
    runState.promise = resultPromise.then(async (result) => {
      await this._completeTask(task, result, controller);
    }).catch(() => {
      // 最终保护：即使结果归一化异常也必须释放资源并给出安全终态。
      if (!W12_TERMINAL_STATES.includes(task.state)) {
        task.state = 'error';
        task.outcome = 'error';
        task.finishedAt = this._iso();
        task.diagnosis = '任务完成归一化失败（已脱敏）';
        task.reasonCodes = ['finalize-error'];
        task.waitReason = null;
        task.waitDetail = null;
        if (this.w13) { try { this.w13.finishTask(task); } catch (error) { /* 采样器清理隔离 */ } }
        this._emit('task-error', task, task.diagnosis);
      }
    }).finally(() => {
      if (this.active.get(task.id) === runState) this.active.delete(task.id);
      this._trimHistory();
      this._schedule();
    });
    this._schedule();
  }

  async _completeTask(task, rawResult, controller) {
    const result = isPlainObject(rawResult) ? rawResult : {};
    const finishedMs = this.now();
    task.finishedAt = this._iso(finishedMs);
    const startedMs = task.startedAt ? Date.parse(task.startedAt) : finishedMs;
    const wall = Math.max(0, Math.round(finishedMs - startedMs));
    task.durationMs = wall;
    let state = W12_STATES.includes(result.state) ? result.state : 'completed';
    let outcome = W12_OUTCOMES.includes(result.outcome) ? result.outcome : 'error';
    if (task.cancelRequested || controller.signal.aborted) {
      state = 'canceled';
      outcome = 'canceled';
    }
    task.state = state;
    task.outcome = outcome;
    task.exitCode = Number.isInteger(result.exitCode) ? result.exitCode : null;
    task.signal = typeof result.signal === 'string' && /^[A-Z0-9]{1,16}$/.test(result.signal) ? result.signal : null;
    task.diagnosis = safeW12Text(result.diagnosis || (state === 'canceled' ? '任务已取消：已终止子进程树；仅清理可核验归属的本任务资源，无法证明归属的临时目录保留' : '任务已完成'), 260);
    task.reasonCodes = Array.isArray(result.reasonCodes) ? result.reasonCodes.filter((c) => typeof c === 'string' && /^[a-z0-9-]{1,48}$/.test(c)).slice(0, 20) : [];
    task.advice = safeW12Text(result.advice || '', 280);
    task.impact = safeW12Text(result.impact || '', 280);
    task.engineering = isPlainObject(result.engineering) ? clone(result.engineering) : {};
    task.resource = sanitizeW12Resource(result.resource, task.resource, wall);
    task.lineSummaries = sanitizeLineSummaries(result.lineSummaries);
    task.reportSummary = sanitizeReportSummary(result.reportSummary);
    this._finalizeStages(task, state, outcome);
    if (Array.isArray(result.evidenceDirs)) {
      result.evidenceDirs.forEach((dir) => {
        if (typeof dir === 'string' && /^evidence\/[a-z0-9][a-z0-9.-]{0,90}$/.test(dir) && !task.source.evidenceDirs.includes(dir)) {
          task.source.evidenceDirs.push(dir);
        }
      });
    }
    if (isPlainObject(result.artifacts)) {
      for (const [key, value] of Object.entries(result.artifacts)) {
        if (/^[a-zA-Z][a-zA-Z0-9]{0,31}$/.test(key) && typeof value === 'string' && /^evidence\/[a-z0-9][a-z0-9.-]{0,90}(?:\/[a-z0-9][a-z0-9.-]{0,80}){0,3}$/.test(value)) {
          task.artifacts[key] = value;
        }
      }
    }
    if (this.w13) { try { this.w13.finishTask(task); } catch (error) { /* 采样器清理隔离 */ } }
    await this._persistTaskResult(task);
    this._emit(state === 'canceled' ? 'task-canceled' : (state === 'timed-out' ? 'task-timed-out' : (state === 'completed' ? 'task-completed' : 'task-error')), task,
      state === 'canceled' ? '任务已取消：子进程树已终止；仅清理可核验归属的本次资源，无法证明归属的外部临时目录保留'
        : (state === 'timed-out' ? '任务超时并终止子进程树' : (state === 'completed' ? `任务执行完成（结果 ${outcome}，退出码 ${task.exitCode === null ? '—' : task.exitCode}）` : '任务执行失败（已脱敏，保留退出码与诊断）')),
      { exitCode: task.exitCode, status: state === 'canceled' ? 'canceled' : (state === 'timed-out' ? 'timed-out' : (state === 'error' ? 'error' : outcome)) });
    if (outcome === 'passed' || outcome === 'warning' || outcome === 'blocked' || outcome === 'insufficient' || outcome === 'check-failed' || outcome === 'canceled' || outcome === 'timed-out' || outcome === 'error') {
      this._trimHistory();
    }
  }

  async _persistTaskResult(task) {
    if (!this.persistRoot) return;
    try {
      const dirName = 'w12-task-' + task.id;
      const dir = path.join(this.persistRoot, dirName);
      fs.mkdirSync(dir, { recursive: false, mode: 0o700 });
      const rel = 'evidence/' + dirName;
      if (!task.source.evidenceDirs.includes(rel)) task.source.evidenceDirs.push(rel);
      task.artifacts.taskResult = rel + '/w12-task-result.json';
      const snapshot = buildW12Snapshot(task, this.now());
      writeNewFile(path.join(dir, 'w12-task-result.json'), JSON.stringify(snapshot, null, 2) + '\n', 0o600);
    } catch (error) {
      if (!task.reasonCodes.includes('result-persist-failed')) task.reasonCodes.push('result-persist-failed');
    }
  }

  getTask(taskId) {
    if (typeof taskId !== 'string' || !W12_TASK_ID_RE.test(taskId)) return null;
    const task = this.tasks.get(taskId);
    return task ? clone(task) : null;
  }

  getSnapshot(taskId) {
    const task = this.getTask(taskId);
    if (!task) fail(404, 'task-not-found', '任务不存在或已超出内存历史');
    return buildW12Snapshot(task, this.now());
  }

  getState() {
    const tasks = this.taskOrder.map((id) => this.tasks.get(id)).filter(Boolean).map((t) => clone(t));
    const running = tasks.filter((t) => t.state === 'running').length;
    const queued = tasks.filter((t) => t.state === 'queued').length;
    return {
      format: W12_STATE_FORMAT,
      formatVersion: W12_FORMAT_VERSION,
      generatedAt: this._iso(),
      serverTime: this._iso(),
      demo: false,
      config: {
        w11ArtifactParentConfigured: Boolean(this.artifactParentReal),
        w11FullPlanAvailable: Boolean(this.artifactParentReal),
        w11ArtifactParentNote: this.artifactParentReal
          ? '已由服务启动参数配置安全外部父目录（路径不下发前端，前端无权修改）'
          : '未配置安全外部 --artifact-parent（或 W11_TEST_EXTERNAL_PARENT）；W11 完整计划与恢复不可用'
      },
      limits: {
        maxConcurrency: this.limits.maxConcurrency,
        maxPending: this.limits.maxPending,
        maxQueued: this.limits.maxQueued,
        historyLimit: this.limits.historyLimit,
        rateLimit: { maxSubmissions: this.limits.rateLimit.maxSubmissions, windowMs: this.limits.rateLimit.windowMs },
        maxDurationMs: this.limits.maxDurationMs,
        taskTimeoutsMs: clone(this.limits.taskTimeoutsMs)
      },
      stats: {
        totalCreated: this.totalCreated,
        retainedTasks: tasks.length,
        running,
        queued,
        completed: tasks.filter((t) => t.state === 'completed').length,
        failed: tasks.filter((t) => t.state === 'error' || t.outcome === 'error').length,
        canceled: tasks.filter((t) => t.state === 'canceled' || t.outcome === 'canceled').length,
        timedOut: tasks.filter((t) => t.state === 'timed-out' || t.outcome === 'timed-out').length
      },
      lines: Object.values(W12_LINE_DEFS).map((item) => clone(item)),
      notIntegratedLines: W12_NOT_INTEGRATED_LINES.slice(),
      tasks,
      events: clone(this.events),
      w13: this.w13 && typeof this.w13.getSummaryState === 'function' ? this.w13.getSummaryState() : null,
      limitations: W12_LIMITATIONS.slice()
    };
  }

  async shutdown(reason = 'signal') {
    if (this.shuttingDown) return;
    this.shuttingDown = true;
    this.shutdownReason = safeW12Text(reason, 60);
    this._emit('server-shutdown', null, `服务开始关闭（原因：${this.shutdownReason}）：取消排队/运行中任务、终止子进程树并仅清理可核验归属的本次资源（不扫描删除同前缀外部临时目录）`);
    const queued = this._queuedTasks();
    for (const task of queued) {
      task.cancelRequested = true;
      task.state = 'canceled';
      task.outcome = 'canceled';
      task.finishedAt = this._iso();
      task.durationMs = 0;
      task.resource.durationMs = 0;
      task.waitReason = null;
      task.waitDetail = null;
      task.diagnosis = '服务关闭，已取消排队任务（未执行命令）';
      task.reasonCodes = ['canceled-shutdown'];
      task.advice = '如需执行，请重新启动 W12 服务并提交新任务。';
      task.impact = '未执行；不影响已保留的旧证据与其他任务。';
      this._emit('task-canceled', task, task.diagnosis);
      await this._persistTaskResult(task);
    }
    const activeEntries = Array.from(this.active.values());
    for (const entry of activeEntries) {
      const task = entry.task;
      if (!task.cancelRequested) {
        task.cancelRequested = true;
        this._emit('task-cancel-requested', task, '服务关闭：正在终止子进程树，仅清理可核验归属的本次资源');
      }
      if (entry.controller) entry.controller.abort('shutdown');
    }
    const settled = Promise.allSettled(activeEntries.map((entry) => entry.promise));
    const waitMs = Math.max(100, Math.min(this.limits.shutdownWaitMs, 15000));
    await Promise.race([
      settled,
      new Promise((resolve) => { const timer = setTimeout(resolve, waitMs); if (typeof timer.unref === 'function') timer.unref(); })
    ]);
    if (this.w13 && typeof this.w13.shutdown === 'function') {
      try { await this.w13.shutdown(); } catch (error) { /* 采样器清理隔离 */ }
    }
    this._trimHistory();
  }
}

export const W12_INTERNALS = Object.freeze({ W11_PLAN_GRAPH });
