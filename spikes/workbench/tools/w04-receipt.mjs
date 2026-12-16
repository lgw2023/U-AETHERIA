/*
 * W04 可复用本地脱敏回执构造器。
 * 只接收已由白名单报告器映射的安全事件与进程内采样记录，按白名单重新构造 v1.0 回执；
 * 不接收、不保留原始测试名、错误详情、路径、命令、环境变量、标准输出/错误。
 */
import fs from 'node:fs';
import path from 'node:path';
import vm from 'node:vm';
import { fileURLToPath } from 'node:url';
import { flattenProfileTests, profileNote, W04_LIMITS } from './w04-profiles.mjs';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
const CORE_PATH = path.join(WORKBENCH_ROOT, 'assets', 'workbench-core.js');

export class W04CollectionError extends Error {
  constructor(message) {
    super(message);
    this.name = 'W04CollectionError';
  }
}

let cachedCore = null;

export function loadWorkbenchCore() {
  if (cachedCore) return cachedCore;
  const source = fs.readFileSync(CORE_PATH, 'utf8');
  const context = vm.createContext({ TextEncoder, console });
  vm.runInContext(source, context, { filename: 'workbench-core.js' });
  if (!context.WorkbenchCore) {
    throw new W04CollectionError('无法加载工作台核心校验器');
  }
  cachedCore = context.WorkbenchCore;
  return cachedCore;
}

function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value) &&
    (Object.getPrototypeOf(value) === Object.prototype || Object.getPrototypeOf(value) === null);
}

function assertIsoTime(value, label) {
  if (typeof value !== 'string' || value.length > 40 || !Number.isFinite(Date.parse(value))) {
    throw new W04CollectionError(label + ' 不是有效时间');
  }
  return Date.parse(value);
}

function safeSuffix(testId) {
  return testId.indexOf('T-') === 0 ? testId.slice(2) : testId;
}

export function validateReceiptWithCore(receipt) {
  const core = loadWorkbenchCore();
  return core.validateDataset(receipt);
}

export function buildSanitizedReceipt(options) {
  if (!isPlainObject(options)) throw new W04CollectionError('缺少回执构造参数');
  const {
    profile,
    events,
    samples,
    startedAt,
    endedAt,
    intervalMs,
    timeoutMs,
    logicalCpus
  } = options;
  if (!profile || !Array.isArray(profile.tasks) || typeof profile.target !== 'string') {
    throw new W04CollectionError('缺少受控目标配置');
  }
  const startMs = assertIsoTime(startedAt, '开始时间');
  const endMs = assertIsoTime(endedAt, '结束时间');
  if (endMs < startMs) throw new W04CollectionError('结束时间早于开始时间');
  if (!Number.isInteger(logicalCpus) || logicalCpus < 1 || logicalCpus > 1024) {
    throw new W04CollectionError('逻辑 CPU 数无效');
  }
  if (!Number.isInteger(intervalMs) || intervalMs < W04_LIMITS.MIN_INTERVAL_MS || intervalMs > W04_LIMITS.MAX_INTERVAL_MS) {
    throw new W04CollectionError('采样间隔超出允许范围');
  }
  if (!Number.isInteger(timeoutMs) || timeoutMs < W04_LIMITS.MIN_TIMEOUT_MS || timeoutMs > W04_LIMITS.MAX_TIMEOUT_MS) {
    throw new W04CollectionError('超时时间超出允许范围');
  }
  if (timeoutMs < intervalMs || Math.ceil(timeoutMs / intervalMs) + 2 > W04_LIMITS.MAX_SAMPLES) {
    throw new W04CollectionError('采样配置可能超过回执采样点上限');
  }
  if (!Array.isArray(events) || events.length === 0) {
    throw new W04CollectionError('未捕获到测试事件');
  }
  if (events.length > W04_LIMITS.MAX_TESTS) {
    throw new W04CollectionError('测试事件数量超过上限');
  }

  const flat = flattenProfileTests(profile);
  const allowedById = new Map();
  flat.forEach((entry, index) => {
    if (allowedById.has(entry.testId)) throw new W04CollectionError('白名单测试 ID 重复');
    allowedById.set(entry.testId, { entry, index });
  });

  const seenTestIds = new Set();
  const normalizedEvents = [];
  for (const raw of events) {
    if (!isPlainObject(raw) || raw.unmapped === true) {
      throw new W04CollectionError('目标测试与白名单映射不一致');
    }
    if (typeof raw.testId !== 'string' || !allowedById.has(raw.testId)) {
      throw new W04CollectionError('目标测试与白名单映射不一致');
    }
    const allowed = allowedById.get(raw.testId);
    if (raw.name !== allowed.entry.name || raw.taskId !== allowed.entry.taskId) {
      throw new W04CollectionError('目标测试与白名单映射不一致');
    }
    if (raw.status !== 'passed' && raw.status !== 'failed' && raw.status !== 'skipped') {
      throw new W04CollectionError('测试状态无效');
    }
    if (seenTestIds.has(raw.testId)) throw new W04CollectionError('测试事件 ID 重复');
    seenTestIds.add(raw.testId);
    if (typeof raw.durationMs !== 'number' || !Number.isFinite(raw.durationMs) ||
        raw.durationMs < 0 || raw.durationMs > 3600000) {
      throw new W04CollectionError('测试耗时超出允许范围');
    }
    const atMs = assertIsoTime(raw.at, '测试事件时间');
    if (atMs < startMs - 1000 || atMs > endMs + 1000) {
      throw new W04CollectionError('测试事件时间不在采集窗口内');
    }
    normalizedEvents.push({
      ordinal: Number.isInteger(raw.ordinal) ? raw.ordinal : 0,
      entry: allowed.entry,
      index: allowed.index,
      testId: raw.testId,
      name: allowed.entry.name,
      taskId: allowed.entry.taskId,
      status: raw.status,
      durationMs: Math.round(raw.durationMs * 1000) / 1000,
      at: raw.at,
      atMs
    });
  }
  if (seenTestIds.size !== allowedById.size) {
    throw new W04CollectionError('目标测试集合不完整（期望 ' + allowedById.size + ' 项，实际 ' + seenTestIds.size + ' 项）');
  }

  if (!Array.isArray(samples) || samples.length === 0) {
    throw new W04CollectionError('未采集到目标测试进程资源样本');
  }
  if (samples.length > W04_LIMITS.MAX_SAMPLES) {
    throw new W04CollectionError('资源采样点数超过上限');
  }
  const normalizedSamples = [];
  let previousSampleMs = -Infinity;
  for (const raw of samples) {
    if (!isPlainObject(raw)) throw new W04CollectionError('资源采样记录无效');
    const atMs = assertIsoTime(raw.at, '采样时间');
    if (atMs <= previousSampleMs) throw new W04CollectionError('资源采样时间未严格递增');
    if (atMs < startMs - 1000 || atMs > endMs + 1000) throw new W04CollectionError('采样时间不在采集窗口内');
    if (typeof raw.cpuPct !== 'number' || !Number.isFinite(raw.cpuPct) || raw.cpuPct < 0 || raw.cpuPct > 100) {
      throw new W04CollectionError('CPU 采样值无效');
    }
    if (typeof raw.memoryMB !== 'number' || !Number.isFinite(raw.memoryMB) || raw.memoryMB < 0 || raw.memoryMB > 65536) {
      throw new W04CollectionError('内存采样值无效');
    }
    normalizedSamples.push({
      at: raw.at,
      cpuPct: raw.cpuPct === 0 ? 0 : raw.cpuPct,
      memoryMB: raw.memoryMB === 0 ? 0 : raw.memoryMB
    });
    previousSampleMs = atMs;
  }

  const testsByTask = new Map();
  normalizedEvents
    .slice()
    .sort((a, b) => a.index - b.index)
    .forEach((event) => {
      if (!testsByTask.has(event.taskId)) testsByTask.set(event.taskId, []);
      testsByTask.get(event.taskId).push(event);
    });

  const tasks = [];
  const logs = [];
  const failures = [];
  const orderedTests = normalizedEvents.slice().sort((a, b) => a.index - b.index);
  for (const taskDef of profile.tasks) {
    const taskEvents = testsByTask.get(taskDef.taskId);
    if (!taskEvents || taskEvents.length === 0) continue;
    if (taskEvents.length > W04_LIMITS.MAX_TASK_TESTS) {
      throw new W04CollectionError('单任务测试数量超过上限');
    }
    const taskFailed = taskEvents.some((event) => event.status === 'failed');
    const testsOut = taskEvents.map((event) => ({
      id: event.testId,
      name: event.name,
      status: event.status,
      durationMs: event.durationMs,
      summary: event.status === 'failed'
        ? '脱敏实测：失败（详情已丢弃）'
        : (event.status === 'skipped' ? '脱敏实测：跳过' : '脱敏实测：通过')
    }));
    const taskFailures = taskEvents
      .filter((event) => event.status === 'failed')
      .map((event) => {
        const suffix = safeSuffix(event.testId);
        const failure = {
          id: 'F-' + suffix,
          testId: event.testId,
          logId: 'L-' + suffix,
          location: 'w04://' + event.taskId + '/' + event.testId,
          reason: '受控测试失败：原始错误、堆栈与输出已按白名单脱敏丢弃。'
        };
        failures.push(failure);
        return failure;
      });
    tasks.push({
      id: taskDef.taskId,
      line: 'W',
      title: taskDef.title,
      status: taskFailed ? 'failed' : 'passed',
      updatedAt: endedAt,
      summary: taskDef.summary,
      tags: taskDef.tags.slice(),
      tests: testsOut,
      failures: taskFailures
    });
  }

  const logEvents = orderedTests.slice().sort((a, b) => {
    if (a.atMs !== b.atMs) return a.atMs - b.atMs;
    return a.index - b.index;
  });
  for (const event of logEvents) {
    const suffix = safeSuffix(event.testId);
    const verb = event.status === 'failed' ? '失败' : (event.status === 'skipped' ? '跳过' : '通过');
    logs.push({
      id: 'L-' + suffix,
      taskId: event.taskId,
      testId: event.testId,
      at: event.at,
      level: event.status === 'failed' ? 'error' : 'info',
      message: '脱敏事件：测试' + verb + ' ' + event.name +
        (event.status === 'failed' ? '（错误详情已丢弃）' : ''),
      location: 'w04://' + event.taskId + '/' + event.testId
    });
  }

  const passed = normalizedEvents.filter((event) => event.status === 'passed').length;
  const failed = normalizedEvents.filter((event) => event.status === 'failed').length;
  const skipped = normalizedEvents.filter((event) => event.status === 'skipped').length;

  const receipt = {
    schemaVersion: '1.0',
    meta: {
      title: profile.title,
      source: profile.source,
      generatedAt: endedAt,
      timezone: 'UTC',
      note: profileNote(profile, intervalMs),
      collection: {
        line: 'W',
        tool: 'w04-collector',
        target: profile.target,
        scope: 'target-test-process',
        cpuBasis: 'logical-cpu-capacity-share',
        rssUnit: 'MB',
        logicalCpus,
        sampleIntervalMs: intervalMs,
        timeoutMs
      }
    },
    tasks,
    logs,
    resources: { samples: normalizedSamples }
  };

  const validated = validateReceiptWithCore(receipt);
  if (!validated.ok) {
    throw new W04CollectionError('生成的回执未通过 v1.0 格式校验');
  }
  return {
    receipt: receipt,
    summary: {
      target: profile.target,
      tasks: tasks.length,
      tests: normalizedEvents.length,
      passed,
      failed,
      skipped,
      failures: failures.length,
      logs: logs.length,
      samples: normalizedSamples.length
    }
  };
}
