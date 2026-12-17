/*
 * W07 跨工程统一可观测性采集库：
 * - 仅按白名单 profile 运行已有只读套件（A/R/iOS）与 W 侧 H 只读资产检查；
 * - 不经过 shell、不接受任意命令/路径、不扫描进程、不修改生产者；
 * - 原始命令输出只在内存中解析计数，绝不写入回执或错误信息；
 * - 目标资源通过 /usr/bin/time -l 的 rusage 摘要获取；缺失或中断时明确 unavailable，不以 0 或外壳进程代替；
 * - 支持依赖注入（executor/targetExists/targetHash/now）用于受控失败与中断测试。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { loadWorkbenchCore } from './w04-receipt.mjs';
import { WORKBENCH_ROOT, SafeCliError, failSafe } from './w06-safe-io.mjs';
import {
  w07CatalogFor,
  w07MapCanonicalTest,
  w07MapNameHash
} from './w07-test-catalog.mjs';

export const REPO_ROOT = path.resolve(WORKBENCH_ROOT, '..', '..');
const core = loadWorkbenchCore();
const MAX_CAPTURE_BYTES = 256 * 1024;
const DEFAULT_TIMEOUT_MS = 30000;
const TIME_BIN = '/usr/bin/time';
const LOGICAL_CPUS = Math.max(1, Number(os.availableParallelism && os.availableParallelism()) || 1);
const hasOwn = (object, key) => Object.prototype.hasOwnProperty.call(object, key);

export const W07_PROFILES = Object.freeze([
  Object.freeze({
    id: 'a-reference-core',
    line: 'A',
    targetId: 'A-REFERENCE-CORE',
    targetLabel: 'A 参考核心不变量套件',
    targetKind: 'existing-suite',
    profile: 'a-reference-core',
    executable: 'python3',
    args: Object.freeze([
      '-B', 'spikes/workbench/tools/w07-py-unittest-adapter.py',
      'spikes/reference-core', 'test_reference_core.py'
    ]),
    targetFiles: Object.freeze(['spikes/reference-core/reference_core.py', 'spikes/reference-core/test_reference_core.py']),
    requiredFiles: Object.freeze([
      'spikes/reference-core/reference_core.py', 'spikes/reference-core/test_reference_core.py',
      'spikes/workbench/tools/w07-py-unittest-adapter.py', 'spikes/workbench/tools/w07-test-catalog.mjs'
    ]),
    testPrefix: 'A-REF',
    parser: 'python-adapter'
  }),
  Object.freeze({
    id: 'r-art-preview-core',
    line: 'R',
    targetId: 'R-ART-PREVIEW-CORE',
    targetLabel: 'R 素材预览核心逻辑套件',
    targetKind: 'existing-suite',
    profile: 'r-art-preview-core',
    executable: process.execPath,
    args: Object.freeze(['--test', '--test-reporter=tap', 'spikes/avatar/art-preview/tests/core.test.cjs']),
    targetFiles: Object.freeze([
      'spikes/avatar/art-preview/preview-core.js',
      'spikes/avatar/art-preview/tests/core.test.cjs'
    ]),
    requiredFiles: Object.freeze([
      'spikes/avatar/art-preview/preview-core.js', 'spikes/avatar/art-preview/tests/core.test.cjs',
      'spikes/workbench/tools/w07-test-catalog.mjs'
    ]),
    testPrefix: 'R-ART',
    parser: 'node-tap'
  }),
  Object.freeze({
    id: 'h-qiguang-asset-check',
    line: 'H',
    targetId: 'H-QIGUANG-ASSET',
    targetLabel: 'H 栖光索引与动作路由一致性（W 侧只读检查）',
    targetKind: 'w-side-asset-check',
    profile: 'h-qiguang-asset-check',
    executable: process.execPath,
    args: Object.freeze(['spikes/workbench/tools/w07-h-check.mjs']),
    targetFiles: Object.freeze([
      'spikes/workbench/tools/w07-h-check.mjs',
      'docs/art-direction/qiguang-work-closing-review-index.json',
      'docs/art-direction/qiguang-work-book-putdown-sources.json',
      'docs/art-direction/qiguang-c03-review-index.json',
      'spikes/avatar/art-preview/pose-preview-core.js',
      'spikes/avatar/art-preview/studio-reference.js'
    ]),
    requiredFiles: Object.freeze([
      'spikes/workbench/tools/w07-h-check.mjs',
      'docs/art-direction/qiguang-work-closing-review-index.json',
      'docs/art-direction/qiguang-work-book-putdown-sources.json',
      'docs/art-direction/qiguang-c03-review-index.json',
      'spikes/avatar/art-preview/pose-preview-core.js',
      'spikes/avatar/art-preview/studio-reference.js',
      'spikes/workbench/tools/w07-test-catalog.mjs'
    ]),
    testPrefix: 'H-ASSET',
    parser: 'h-json',
    extraGap: { code: 'w-side-asset-check', text: 'W 侧 H 资产只读一致性核验，不等同真人动态验收或整线验收' }
  }),
  Object.freeze({
    id: 'ios-render-host',
    line: 'iOS',
    targetId: 'IOS-RENDER-HOST-LOGIC',
    targetLabel: 'iOS 渲染宿主逻辑套件（非设备）',
    targetKind: 'existing-suite',
    profile: 'ios-render-host',
    executable: process.execPath,
    args: Object.freeze(['--test', '--test-reporter=tap', 'clients/ios/renderer/tests/host.test.cjs']),
    targetFiles: Object.freeze([
      'clients/ios/renderer/host.js',
      'spikes/avatar/web/coordinator.js',
      'clients/ios/renderer/tests/host.test.cjs'
    ]),
    requiredFiles: Object.freeze([
      'clients/ios/renderer/host.js', 'spikes/avatar/web/coordinator.js',
      'clients/ios/renderer/tests/host.test.cjs', 'spikes/workbench/tools/w07-test-catalog.mjs'
    ]),
    testPrefix: 'IOS-HOST',
    parser: 'node-tap'
  })
]);

const PROFILE_BY_ID = Object.create(null);
W07_PROFILES.forEach((item) => { PROFILE_BY_ID[item.id] = item; });
const PROFILE_ORDER = ['a-reference-core', 'r-art-preview-core', 'h-qiguang-asset-check', 'ios-render-host'];
const UNAVAILABLE_DEFS = Object.freeze({
  V: {
    targetId: 'V-NO-PRODUCER',
    targetLabel: 'V 线未接入实际生产者',
    gap: { code: 'not-integrated', text: '无实际生产者接入；仅提供显式本地脱敏 JSON 协议与合成示例' }
  },
  T: {
    targetId: 'T-NO-PRODUCER',
    targetLabel: 'T 线未接入实际生产者',
    gap: { code: 'not-integrated', text: '无实际生产者接入；仅提供显式本地脱敏 JSON 协议与合成示例' }
  },
  D: {
    targetId: 'D-NO-PRODUCER',
    targetLabel: 'D 线未接入实际生产者',
    gap: { code: 'not-integrated', text: '无实际生产者接入；仅提供显式本地脱敏 JSON 协议与合成示例' }
  },
  W: {
    targetId: 'W-WORKBENCH-OBS',
    targetLabel: 'W 工作台适配层（非被验收工程线）',
    gap: { code: 'w-self', text: 'W 线为适配器与观测层自身，不作为被验收工程线' }
  }
});

function safeGap(code, text) {
  return { code: code, text: text };
}

function emptyCountResource(reason) {
  return {
    available: false,
    scope: null,
    method: null,
    rssUnit: null,
    cpuBasis: null,
    logicalCpus: null,
    summary: null,
    samples: [],
    reason: reason
  };
}

function parseClockSeconds(text) {
  var parts = String(text || '').trim().split(':').map(Number);
  if (!parts.length || parts.some((value) => !Number.isFinite(value))) return null;
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  return null;
}

function parseRusageText(text, durationMs) {
  if (typeof text !== 'string' || !text) return null;
  var timeMatch = text.match(/([0-9.]+)\s+real\s+([0-9.]+)\s+user\s+([0-9.]+)\s+sys/);
  var rssMatch = text.match(/^\s*(\d+)\s+maximum resident set size/m);
  if (!timeMatch || !rssMatch) return null;
  var userSec = Number(timeMatch[2]);
  var sysSec = Number(timeMatch[3]);
  var rssBytes = Number(rssMatch[1]);
  if (!Number.isFinite(userSec) || !Number.isFinite(sysSec) || !Number.isFinite(rssBytes) || rssBytes <= 0) return null;
  var cpuTimeMs = Number(((userSec + sysSec) * 1000).toFixed(3));
  // macOS /usr/bin/time -l 的 maximum resident set size 单位为字节。
  var memoryPeakMB = Number((rssBytes / 1e6).toFixed(3));
  var cpuAvgPct = durationMs > 0
    ? Math.min(100, Math.max(0, Number((((userSec + sysSec) * 1000) / durationMs / LOGICAL_CPUS * 100).toFixed(4))))
    : 0;
  return {
    cpuAvgPct: cpuAvgPct,
    memoryPeakMB: memoryPeakMB,
    cpuTimeMs: cpuTimeMs
  };
}

function buildResource(rusageText, durationMs, endedAt, status) {
  if (status === 'not-run') return emptyCountResource('目标未运行，未采集资源');
  if (status === 'incomplete') return emptyCountResource('运行中断，资源不可用');
  var summary = parseRusageText(rusageText, durationMs);
  if (!summary) return emptyCountResource('未获取到目标 rusage 摘要');
  return {
    available: true,
    scope: 'target-command-process-tree',
    method: 'w07-target-rusage-summary',
    rssUnit: 'MB',
    cpuBasis: 'logical-cpu-capacity-share',
    logicalCpus: LOGICAL_CPUS,
    summary: summary,
    samples: [{ at: endedAt, cpuPct: summary.cpuAvgPct, memoryMB: summary.memoryPeakMB }],
    reason: null
  };
}

function fileRegular(relativePath) {
  try {
    var full = path.join(REPO_ROOT, relativePath);
    var stat = fs.lstatSync(full);
    return stat.isFile();
  } catch (error) {
    return false;
  }
}

function computeTargetHash(profile) {
  var hash = createHash('sha256');
  for (var i = 0; i < profile.targetFiles.length; i += 1) {
    var rel = profile.targetFiles[i];
    var full = path.join(REPO_ROOT, rel);
    var stat = fs.lstatSync(full);
    if (!stat.isFile() || stat.size > core.MAX_FILE_BYTES * 4) throw new Error('target file');
    hash.update(rel);
    hash.update('\u0000');
    hash.update(fs.readFileSync(full));
    hash.update('\u0000');
  }
  return hash.digest('hex');
}

function killGroup(child) {
  if (!child || !child.pid) return;
  try { process.kill(-child.pid, 'SIGKILL'); } catch (error) {
    try { child.kill('SIGKILL'); } catch (inner) { /* 子进程已退出 */ }
  }
}

export function createRealExecutor(runtime) {
  return function execute(plan) {
    return new Promise((resolve) => {
      var runDir = null;
      try {
        runDir = fs.mkdtempSync(path.join(runtime.tempRoot, 'run-'));
        fs.chmodSync(runDir, 0o700);
      } catch (error) {
        resolve({
          exitCode: null, signal: null, stdout: '', stderr: '', durationMs: 0,
          timeout: false, aborted: false, outputLimitExceeded: false,
          spawnError: { code: 'TEMP_FAILED' }, rusageText: ''
        });
        return;
      }
      var statsPath = path.join(runDir, 'rusage.txt');
      var useTime = fileRegular('/usr/bin/time') || false;
      var timeAvailable = false;
      try { timeAvailable = fs.lstatSync(TIME_BIN).isFile(); } catch (error) { timeAvailable = false; }
      var executable = timeAvailable ? TIME_BIN : plan.executable;
      var args = timeAvailable
        ? ['-l', '-o', statsPath, plan.executable].concat(plan.args)
        : plan.args.slice();
      var env = {
        PATH: process.env.PATH || '/usr/bin:/bin',
        HOME: runDir,
        TMPDIR: runDir,
        TMP: runDir,
        TEMP: runDir,
        LANG: 'C',
        LC_ALL: 'C',
        PYTHONDONTWRITEBYTECODE: '1',
        PYTHONIOENCODING: 'utf-8'
      };
      var start = process.hrtime.bigint();
      var settled = false;
      var child = null;
      var stdout = '';
      var stderr = '';
      var timedOut = false;
      var aborted = false;
      var outputLimitExceeded = false;
      var timer = null;
      var spawned = false;
      function cleanupAndResolve(result) {
        if (settled) return;
        settled = true;
        if (timer) clearTimeout(timer);
        if (runtime.activeChildren) runtime.activeChildren.delete(child);
        var rusageText = '';
        if (timeAvailable) {
          try {
            var st = fs.lstatSync(statsPath);
            if (st.isFile() && st.size <= 65536) rusageText = fs.readFileSync(statsPath, 'utf8');
          } catch (error) { rusageText = ''; }
        }
        try { fs.rmSync(runDir, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
        result.rusageText = rusageText;
        result.stdout = stdout;
        result.stderr = stderr;
        result.durationMs = Number((Number(process.hrtime.bigint() - start) / 1e6).toFixed(3));
        result.timeout = timedOut;
        result.aborted = aborted || !!runtime.aborted;
        result.outputLimitExceeded = outputLimitExceeded;
        resolve(result);
      }
      try {
        child = spawn(executable, args, {
          cwd: REPO_ROOT,
          env: env,
          detached: true,
          stdio: ['ignore', 'pipe', 'pipe']
        });
      } catch (error) {
        cleanupAndResolve({ exitCode: null, signal: null, spawnError: { code: error && error.code ? error.code : 'SPAWN' } });
        return;
      }
      if (runtime.activeChildren) runtime.activeChildren.add(child);
      if (typeof globalThis.__uAetheriaW13RegisterChildProcess === 'function') {
        try { globalThis.__uAetheriaW13RegisterChildProcess(child, 'w07-target'); } catch (error) { /* W13 钩子隔离 */ }
      }
      child.on('spawn', () => { spawned = true; });
      child.on('error', (error) => {
        cleanupAndResolve({ exitCode: null, signal: null, spawnError: { code: error && error.code ? error.code : 'SPAWN' } });
      });
      function appendLimited(target, chunk) {
        if (outputLimitExceeded) return;
        var text = chunk.toString('utf8');
        if (target === 'stdout') {
          if (Buffer.byteLength(stdout + text, 'utf8') > MAX_CAPTURE_BYTES) {
            outputLimitExceeded = true;
            killGroup(child);
            return;
          }
          stdout += text;
        } else {
          if (Buffer.byteLength(stderr + text, 'utf8') > MAX_CAPTURE_BYTES) {
            outputLimitExceeded = true;
            killGroup(child);
            return;
          }
          stderr += text;
        }
      }
      child.stdout.on('data', (chunk) => appendLimited('stdout', chunk));
      child.stderr.on('data', (chunk) => appendLimited('stderr', chunk));
      var timeoutMs = Number.isFinite(plan.timeoutMs) && plan.timeoutMs > 0 ? plan.timeoutMs : DEFAULT_TIMEOUT_MS;
      timer = setTimeout(() => {
        if (settled) return;
        timedOut = true;
        killGroup(child);
      }, timeoutMs);
      if (runtime.abortListeners) {
        runtime.abortListeners.add(() => {
          if (settled) return;
          aborted = true;
          killGroup(child);
        });
      }
      child.on('close', (code, signal) => {
        if (!spawned && code === null) {
          cleanupAndResolve({ exitCode: null, signal: signal || null, spawnError: { code: 'SPAWN' } });
          return;
        }
        cleanupAndResolve({ exitCode: typeof code === 'number' ? code : null, signal: signal || null, spawnError: null });
      });
    });
  };
}

function countStatuses(tests) {
  var counts = { total: tests.length, passed: 0, failed: 0, skipped: 0 };
  tests.forEach((item) => {
    if (item.status === 'passed') counts.passed += 1;
    else if (item.status === 'failed') counts.failed += 1;
    else if (item.status === 'skipped') counts.skipped += 1;
  });
  return counts;
}

const PARSER_GAP_TEXT = Object.freeze({
  'output-incomplete': '输出不完整或无法解析，未按通过处理',
  'timing-unavailable': '存在未计时的测试项，未按 0 ms 展示或参与耗时趋势',
  'summary-mismatch': '汇总计数与逐项结果不一致，未按通过处理',
  'test-set-mismatch': '实际测试身份或数量与受控目录不一致，未按通过处理',
  'unknown-test': '发现未映射的测试身份，未按通过处理',
  'duplicate-test': '发现重复测试身份，未按通过处理',
  'missing-per-test': '仅有汇总或缺少逐项身份与耗时，未按通过处理',
  'cancelled-tests': '测试报告包含取消或未完成用例，未按通过处理',
  'failure-unmapped': '存在无法映射到稳定身份的失败用例，未按通过处理'
});

function parserGap(code) {
  return safeGap(code, PARSER_GAP_TEXT[code] || '输出校验未通过，未按通过处理');
}

function validDuration(value) {
  return typeof value === 'number' && Number.isFinite(value) && value > 0;
}

function parserResult(complete, tests, gaps, cause) {
  var counts = countStatuses(tests);
  if (!complete) {
    return {
      complete: false,
      status: 'incomplete',
      cause: cause || 'output-incomplete',
      tests: tests,
      gaps: gaps
    };
  }
  if (counts.total === 0) {
    return { complete: true, status: 'no-tests', cause: 'no-tests', tests: tests, gaps: [] };
  }
  if (counts.failed > 0) return { complete: true, status: 'failed', cause: 'none', tests: tests, gaps: [] };
  if (counts.passed === 0) return { complete: true, status: 'skipped', cause: 'none', tests: tests, gaps: [] };
  return { complete: true, status: 'passed', cause: 'none', tests: tests, gaps: [] };
}

function sortedCatalogTests(byId) {
  return Object.keys(byId).sort().map((id) => byId[id]);
}

function catalogOrderTests(catalog, testsById) {
  return catalog.list.map((item) => testsById[item.id]).filter(Boolean);
}

function parsePythonAdapter(profile, stdout) {
  var catalog = w07CatalogFor(profile.id);
  var testsById = Object.create(null);
  var gaps = Object.create(null);
  var issueCount = 0;
  function issue(code) {
    issueCount += 1;
    gaps[code] = parserGap(code);
  }
  var parsed;
  try {
    parsed = JSON.parse(String(stdout || '').trim());
  } catch (error) {
    return parserResult(false, [], [parserGap('output-incomplete')], 'output-incomplete');
  }
  if (!parsed || parsed.format !== 'w07-py-unittest/v1' || parsed.complete !== true ||
      !Array.isArray(parsed.tests) || !parsed.summary) {
    issue('output-incomplete');
    if (parsed && parsed.error === 'adapter-failed') issue('missing-per-test');
    return parserResult(false, [], Object.values(gaps), 'output-incomplete');
  }
  var summary = parsed.summary;
  var testsRun = parsed.testsRun;
  if (!Number.isInteger(testsRun) || testsRun < 0 ||
      typeof summary.failures !== 'number' || typeof summary.errors !== 'number' ||
      typeof summary.skipped !== 'number' || typeof summary.expectedFailures !== 'number' ||
      typeof summary.unexpectedSuccesses !== 'number' || typeof summary.unattributed !== 'number' ||
      typeof summary.missingOutcomes !== 'number') {
    issue('summary-mismatch');
  }
  var rawSeen = 0;
  var rawFailed = 0;
  var rawPassed = 0;
  var rawSkipped = 0;
  parsed.tests.forEach((item) => {
    rawSeen += 1;
    if (!item || typeof item !== 'object' || typeof item.nameHash !== 'string' || !/^[0-9a-f]{64}$/.test(item.nameHash)) {
      issue('unknown-test');
      return;
    }
    if (item.status !== 'passed' && item.status !== 'failed' && item.status !== 'skipped') {
      issue('output-incomplete');
      return;
    }
    if (item.status === 'failed') rawFailed += 1;
    else if (item.status === 'passed') rawPassed += 1;
    else rawSkipped += 1;
    var mapped = w07MapNameHash(profile.id, item.nameHash);
    if (!mapped) {
      issue('unknown-test');
      if (item.status === 'failed') issue('failure-unmapped');
      return;
    }
    if (!validDuration(item.durationMs)) {
      issue('timing-unavailable');
      if (item.status === 'failed') issue('failure-unmapped');
      return;
    }
    if (hasOwn(testsById, mapped.id)) {
      issue('duplicate-test');
      return;
    }
    testsById[mapped.id] = {
      id: mapped.id,
      status: item.status,
      durationMs: Number(item.durationMs.toFixed(3))
    };
  });
  var expected = catalog.list;
  var tests = catalogOrderTests(catalog, testsById);
  var counts = countStatuses(tests);
  if (rawSeen !== testsRun || counts.total !== testsRun) issue('summary-mismatch');
  if (summary.unattributed !== 0 || summary.missingOutcomes !== 0) issue('missing-per-test');
  var summaryFailed = summary.failures + summary.errors + summary.unexpectedSuccesses;
  var summarySkipped = summary.skipped + summary.expectedFailures;
  if (summaryFailed !== counts.failed || summarySkipped !== counts.skipped || rawFailed !== summaryFailed || rawPassed !== parsed.passed || rawSkipped !== parsed.skipped) {
    issue('summary-mismatch');
  }
  if (parsed.failed !== summaryFailed || parsed.skipped !== summarySkipped ||
      parsed.passed !== counts.passed || (parsed.passed + parsed.failed + parsed.skipped) !== testsRun) {
    issue('summary-mismatch');
  }
  expected.forEach((item) => { if (!testsById[item.id]) issue('test-set-mismatch'); });
  if (tests.length !== expected.length) issue('test-set-mismatch');
  if (issueCount > 0) return parserResult(false, tests, Object.values(gaps), 'output-incomplete');
  return parserResult(true, tests, [], 'none');
}

function parseNodeTap(profile, stdout) {
  var catalog = w07CatalogFor(profile.id);
  var testsById = Object.create(null);
  var gaps = Object.create(null);
  var issueCount = 0;
  function issue(code) {
    issueCount += 1;
    gaps[code] = parserGap(code);
  }
  var text = String(stdout || '');
  var lines = text.split(/\r?\n/);
  function summaryMetric(name) {
    var found = null;
    lines.forEach((line) => {
      var m = line.match(new RegExp('^#\\s+' + name + '\\s+(\\d+)\\s*$'));
      if (m) found = Number(m[1]);
    });
    return found;
  }
  var total = summaryMetric('tests');
  var passSummary = summaryMetric('pass');
  var failSummary = summaryMetric('fail');
  var cancelled = summaryMetric('cancelled');
  var skipSummary = summaryMetric('skipped');
  var todoSummary = summaryMetric('todo');
  var plan = null;
  lines.forEach((line) => {
    var m = line.match(/^1\.\.(\d+)\s*$/);
    if (m) plan = Number(m[1]);
  });
  if (total === null || passSummary === null || failSummary === null || cancelled === null ||
      skipSummary === null || todoSummary === null || plan === null || plan !== total) {
    return parserResult(false, [], [parserGap('output-incomplete')], 'output-incomplete');
  }
  if (cancelled > 0) issue('cancelled-tests');
  var seenNumbers = Object.create(null);
  var rawSeen = 0;
  var rawFailed = 0;
  var rawPassed = 0;
  var rawSkipped = 0;
  for (var i = 0; i < lines.length; i += 1) {
    var line = lines[i];
    var testMatch = line.match(/^(ok|not ok) (\d+) - (.+?)(?:\s+#\s*(SKIP|TODO)(?:\s+.*)?)?$/i);
    if (!testMatch) continue;
    rawSeen += 1;
    var number = Number(testMatch[2]);
    if (!Number.isInteger(number) || number < 1 || number > total || seenNumbers[number]) {
      issue('summary-mismatch');
    }
    seenNumbers[number] = true;
    var directive = testMatch[4] ? testMatch[4].toUpperCase() : null;
    var rawName = testMatch[3].trim();
    var status = testMatch[1] === 'not ok' ? 'failed'
      : (directive === 'SKIP' || directive === 'TODO' ? 'skipped' : 'passed');
    if (status === 'failed') rawFailed += 1;
    else if (status === 'passed') rawPassed += 1;
    else rawSkipped += 1;
    var durationMs = null;
    for (var j = i + 1; j < Math.min(lines.length, i + 8); j += 1) {
      if (/^(ok|not ok|#|1\.\.)/.test(lines[j])) break;
      var dm = lines[j].match(/^\s{2,}duration_ms:\s*([0-9]+(?:\.[0-9]+)?)\s*$/);
      if (dm) { durationMs = Number(dm[1]); break; }
    }
    if (!validDuration(durationMs)) {
      issue('timing-unavailable');
      if (status === 'failed') issue('failure-unmapped');
      continue;
    }
    var mapped = w07MapCanonicalTest(profile.id, rawName);
    if (!mapped) {
      issue('unknown-test');
      if (status === 'failed') issue('failure-unmapped');
      continue;
    }
    if (hasOwn(testsById, mapped.id)) {
      issue('duplicate-test');
      continue;
    }
    testsById[mapped.id] = {
      id: mapped.id,
      status: status,
      durationMs: Number(durationMs.toFixed(3))
    };
  }
  var tests = catalogOrderTests(catalog, testsById);
  var counts = countStatuses(tests);
  if (rawSeen === 0 || rawSeen !== total) {
    issue(rawSeen === 0 ? 'missing-per-test' : 'summary-mismatch');
  }
  if (Object.keys(seenNumbers).length !== rawSeen) issue('summary-mismatch');
  if (rawPassed !== passSummary || rawFailed !== failSummary || rawSkipped !== skipSummary + todoSummary) {
    issue('summary-mismatch');
  }
  if (counts.passed !== passSummary || counts.failed !== failSummary || counts.skipped !== skipSummary + todoSummary) {
    issue('summary-mismatch');
  }
  catalog.list.forEach((item) => { if (!testsById[item.id]) issue('test-set-mismatch'); });
  if (tests.length !== catalog.list.length) issue('test-set-mismatch');
  if (total !== catalog.list.length) issue('test-set-mismatch');
  if (issueCount > 0) return parserResult(false, tests, Object.values(gaps), 'output-incomplete');
  return parserResult(true, tests, [], 'none');
}

function parseHCheck(profile, stdout) {
  var catalog = w07CatalogFor(profile.id);
  var testsById = Object.create(null);
  var gaps = Object.create(null);
  var issueCount = 0;
  function issue(code) {
    issueCount += 1;
    gaps[code] = parserGap(code);
  }
  var parsed;
  try {
    parsed = JSON.parse(String(stdout || '').trim());
  } catch (error) {
    return parserResult(false, [], [parserGap('output-incomplete')], 'output-incomplete');
  }
  if (!parsed || parsed.format !== 'w07-h-check/v1' || !Array.isArray(parsed.tests)) {
    return parserResult(false, [], [parserGap('output-incomplete')], 'output-incomplete');
  }
  if (parsed.tests.length === 0) issue('missing-per-test');
  parsed.tests.forEach((item) => {
    if (!item || typeof item !== 'object') { issue('output-incomplete'); return; }
    var expected = typeof item.id === 'string' ? catalog.byId[item.id] : null;
    if (!expected) {
      issue('unknown-test');
      if (item.status === 'failed') issue('failure-unmapped');
      return;
    }
    if (item.name !== expected.canonicalName) {
      issue('unknown-test');
      return;
    }
    if (item.status !== 'passed' && item.status !== 'failed') {
      issue('output-incomplete');
      return;
    }
    if (!validDuration(item.durationMs)) {
      issue('timing-unavailable');
      if (item.status === 'failed') issue('failure-unmapped');
      return;
    }
    if (hasOwn(testsById, expected.id)) {
      issue('duplicate-test');
      return;
    }
    testsById[expected.id] = {
      id: expected.id,
      status: item.status,
      durationMs: Number(item.durationMs.toFixed(3))
    };
  });
  var tests = catalogOrderTests(catalog, testsById);
  catalog.list.forEach((item) => { if (!testsById[item.id]) issue('test-set-mismatch'); });
  if (tests.length !== catalog.list.length) issue('test-set-mismatch');
  if (parsed.tests.length !== catalog.list.length) issue('summary-mismatch');
  if (issueCount > 0) return parserResult(false, tests, Object.values(gaps), 'output-incomplete');
  return parserResult(true, tests, [], 'none');
}

function parseProfileOutput(profile, stdout, exitCode) {
  if (profile.parser === 'python-adapter') return parsePythonAdapter(profile, stdout);
  if (profile.parser === 'node-tap') return parseNodeTap(profile, stdout);
  if (profile.parser === 'h-json') return parseHCheck(profile, stdout);
  return parserResult(false, [], [parserGap('output-incomplete')], 'output-incomplete');
}

function unavailableLine(line, generatedAt) {
  var def = UNAVAILABLE_DEFS[line];
  return {
    line: line,
    sourceType: 'unavailable',
    targetId: def.targetId,
    targetLabel: def.targetLabel,
    targetKind: 'unavailable',
    status: 'not-run',
    cause: 'not-integrated',
    profile: null,
    startedAt: generatedAt,
    endedAt: generatedAt,
    durationMs: 0,
    exitCode: null,
    version: { adapterVersion: core.W07_VERSION, targetVersion: 'unavailable', targetHash: null },
    testRecords: [],
    resource: emptyCountResource('目标未运行，未采集资源'),
    gaps: [def.gap, safeGap('resource-unavailable', '未采集目标资源（目标未运行）')]
  };
}

function notRunProfileLine(profile, startedAt, targetLabelSuffix) {
  return {
    line: profile.line,
    sourceType: 'unavailable',
    targetId: profile.targetId,
    targetLabel: (profile.targetLabel + (targetLabelSuffix || '')).slice(0, 80),
    targetKind: 'unavailable',
    status: 'not-run',
    cause: 'target-missing',
    profile: null,
    startedAt: startedAt,
    endedAt: startedAt,
    durationMs: 0,
    exitCode: null,
    version: { adapterVersion: core.W07_VERSION, targetVersion: 'unavailable', targetHash: null },
    testRecords: [],
    tests: { total: 0, passed: 0, failed: 0, skipped: 0 },
    resource: emptyCountResource('目标未运行，未采集资源'),
    gaps: [
      safeGap('target-missing', '目标文件或命令缺失，未执行'),
      safeGap('resource-unavailable', '未采集目标资源（目标未运行）')
    ]
  };
}

export async function collectProfile(profileId, runtime) {
  var profile = PROFILE_BY_ID[profileId];
  if (!profile) throw new SafeCliError('未知采集配置');
  var ctx = runtime || {};
  var now = typeof ctx.now === 'function' ? ctx.now : Date.now;
  var startMs = now();
  var startedAt = new Date(startMs).toISOString();
  var exists = typeof ctx.targetExists === 'function'
    ? ctx.targetExists
    : function (rel) { return fileRegular(rel); };
  var missing = false;
  var required = profile.requiredFiles || profile.targetFiles;
  for (var i = 0; i < required.length; i += 1) {
    if (!exists(required[i])) { missing = true; break; }
  }
  if (missing) return notRunProfileLine(profile, startedAt, '（目标缺失）');
  var hash = null;
  try {
    hash = typeof ctx.targetHash === 'function' ? ctx.targetHash(profile) : computeTargetHash(profile);
  } catch (error) {
    return notRunProfileLine(profile, startedAt, '（目标不可读）');
  }
  if (typeof hash !== 'string' || !/^[a-f0-9]{64}$/.test(hash)) return notRunProfileLine(profile, startedAt, '（目标版本不可用）');
  var executor = typeof ctx.executor === 'function' ? ctx.executor : createRealExecutor(ctx);
  var plan = {
    profileId: profile.id,
    executable: profile.executable,
    args: profile.args.slice(),
    timeoutMs: Number.isFinite(ctx.timeoutMs) ? ctx.timeoutMs : DEFAULT_TIMEOUT_MS
  };
  var result = await executor(plan);
  var durationMs = result && typeof result.durationMs === 'number' && Number.isFinite(result.durationMs) && result.durationMs >= 0
    ? Number(result.durationMs.toFixed(3))
    : Number(Math.max(0, now() - startMs).toFixed(3));
  var endedMs = startMs + Math.max(0, Math.round(durationMs));
  var endedAt = new Date(endedMs).toISOString();
  var exitCode = result && typeof result.exitCode === 'number' && Number.isInteger(result.exitCode) &&
    result.exitCode >= 0 && result.exitCode <= 255 ? result.exitCode : null;
  var baseGaps = [];
  if (profile.extraGap) baseGaps.push(safeGap(profile.extraGap.code, profile.extraGap.text));
  baseGaps.push(safeGap('scope-limited', '仅代表该目标小套件，不代表全项目或整线验收'));
  var parsed;
  if (result && result.spawnError) {
    if (result.spawnError.code === 'ENOENT' || result.spawnError.code === 'ENOTDIR') {
      return notRunProfileLine(profile, startedAt, '（目标缺失）');
    }
    parsed = {
      status: 'incomplete', cause: 'exit-abnormal', tests: [],
      gaps: [safeGap('exit-abnormal', '退出异常，未按通过处理')]
    };
    exitCode = null;
  } else if (result && result.timeout) {
    var partial = parseProfileOutput(profile, result.stdout || '', exitCode);
    parsed = {
      status: 'incomplete', cause: 'timeout', tests: partial.tests || [],
      gaps: [safeGap('timeout', '运行超时，已终止并清理')]
    };
  } else if (result && (result.aborted || ctx.aborted)) {
    var partialAbort = parseProfileOutput(profile, result.stdout || '', exitCode);
    parsed = {
      status: 'incomplete', cause: 'interrupted', tests: partialAbort.tests || [],
      gaps: [safeGap('interrupted', '运行中断，未完成判定')]
    };
  } else if (result && result.outputLimitExceeded) {
    parsed = {
      status: 'incomplete', cause: 'output-incomplete', tests: [],
      gaps: [safeGap('output-incomplete', '输出不完整或无法解析，未按通过处理')]
    };
  } else {
    parsed = parseProfileOutput(profile, (result && result.stdout) || '', exitCode);
  }
  var lineStatus = parsed.status;
  var lineCause = parsed.cause || 'none';
  if (lineStatus === 'passed' || lineStatus === 'failed' || lineStatus === 'skipped' || lineStatus === 'no-tests') {
    if (exitCode === null) {
      lineStatus = 'incomplete';
      lineCause = 'exit-abnormal';
      parsed.gaps = (parsed.gaps || []).concat([safeGap('exit-abnormal', '退出异常，未按通过处理')]);
    } else if (lineStatus === 'failed' && exitCode === 0) {
      lineStatus = 'incomplete';
      lineCause = 'exit-abnormal';
      parsed.gaps = (parsed.gaps || []).concat([safeGap('exit-abnormal', '退出异常，未按通过处理')]);
    } else if (lineStatus !== 'failed' && exitCode !== 0) {
      lineStatus = 'incomplete';
      lineCause = 'exit-abnormal';
      parsed.gaps = (parsed.gaps || []).concat([safeGap('exit-abnormal', '退出异常，未按通过处理')]);
    }
  }
  var gapSeen = Object.create(null);
  var gaps = [];
  baseGaps.concat(parsed.gaps || []).forEach((gap) => {
    if (gapSeen[gap.code]) return;
    gapSeen[gap.code] = true;
    gaps.push(gap);
  });
  var resourceStatus = lineStatus === 'not-run' ? 'not-run' : (lineStatus === 'incomplete' ? 'incomplete' : 'observed');
  var resource = buildResource(result && result.rusageText, durationMs, endedAt, resourceStatus);
  if (!resource.available && resourceStatus !== 'not-run' && resourceStatus !== 'incomplete') {
    gaps.push(safeGap('resource-unavailable', '未采集到目标资源信息，明确不可用（不以 0 或外壳进程代替）'));
  }
  var testRecords = parsed.tests || [];
  return {
    line: profile.line,
    sourceType: 'redacted-local',
    targetId: profile.targetId,
    targetLabel: profile.targetLabel,
    targetKind: profile.targetKind,
    status: lineStatus,
    cause: lineCause,
    profile: profile.profile,
    startedAt: startedAt,
    endedAt: endedAt,
    durationMs: durationMs,
    exitCode: exitCode,
    version: {
      adapterVersion: core.W07_VERSION,
      targetVersion: 'sha256-' + hash.slice(0, 12),
      targetHash: hash
    },
    testRecords: testRecords,
    tests: countStatuses(testRecords),
    resource: resource,
    gaps: gaps
  };
}

export async function collectRound(runtime) {
  var ctx = runtime || {};
  var now = typeof ctx.now === 'function' ? ctx.now : Date.now;
  var startedAtMs = now();
  var roundId = typeof ctx.roundId === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$/.test(ctx.roundId)
    ? ctx.roundId
    : 'w07-r-' + new Date(startedAtMs).toISOString().replace(/[-:.TZ]/g, '').slice(0, 14) + '-' + randomBytes(2).toString('hex');
  var lines = [];
  for (var i = 0; i < PROFILE_ORDER.length; i += 1) {
    if (ctx.aborted) break;
    var line = await collectProfile(PROFILE_ORDER[i], ctx);
    lines.push(line);
  }
  if (ctx.aborted) throw new SafeCliError('运行已取消，未写入回执');
  var maxTimeMs = Math.max(now(), startedAtMs);
  lines.forEach((line) => {
    var started = Date.parse(line.startedAt);
    var ended = Date.parse(line.endedAt);
    if (Number.isFinite(started)) maxTimeMs = Math.max(maxTimeMs, started);
    if (Number.isFinite(ended)) maxTimeMs = Math.max(maxTimeMs, ended);
  });
  var generatedAt = new Date(maxTimeMs).toISOString();
  ['V', 'T', 'D', 'W'].forEach((line) => lines.push(unavailableLine(line, generatedAt)));
  var built = core.w07BuildReceipt({
    kind: 'unified-real',
    roundId: roundId,
    title: 'W07 跨工程统一可观测性 · 真实采集轮次',
    generatedAt: generatedAt,
    lines: lines
  });
  if (!built.ok) {
    throw new SafeCliError('W07 回执校验失败（脱敏错误，错误数 ' + built.errorCount + '）');
  }
  return built.receipt;
}

export function validateCollectorRuntimeTimeout(raw) {
  if (raw === undefined || raw === null) return DEFAULT_TIMEOUT_MS;
  if (typeof raw !== 'string' || !/^[0-9]{3,5}$/.test(raw)) failSafe('超时参数无效（需 500–60000 毫秒）');
  var value = Number(raw);
  if (!Number.isInteger(value) || value < 500 || value > 60000) failSafe('超时参数无效（需 500–60000 毫秒）');
  return value;
}
