/*
 * W12 真实任务执行器：仅复用既有白名单能力
 * - run-line：复用 W07 collectProfile/createRealExecutor 的真实测试解析/判定/资源摘要（不再仅凭 exit 0）
 * - run-patrol：W09 CLI 真实多线巡检 + 实际 W09 日报回读校验 + 逐线 W07 摘要/告警/缺口提取
 * - run-w11-full / w11-resume / w11-verify：W11 CLI 真实默认计划/恢复/回读，逐行增量接收 JSONL 进度事件，
 *   从已校验 W11 脱敏回执提取逐线/门禁/本地检查摘要；恢复/回读前校验来源证据归属与无符号链接。
 * 只允许清理本任务明确创建/可核验归属的临时目录或锁；不扫描删除同前缀其他目录。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { W07_PROFILES, collectProfile, createRealExecutor } from './w07-collector.mjs';
import { loadW11Core } from './w11-core-loader.mjs';
import {
  buildMinimalEnv,
  runBoundedProcess,
  sanitizeLogText
} from './w11-process.mjs';
import {
  W12Error, W12_LINE_DEFS, safeW12Text, sanitizeLineSummaries, sanitizeReportSummary
} from './w12-core.mjs';
import {
  verifyTaskEvidenceOwnership, readEvidenceFileChecked, checkEvidenceChain, W12EvidenceError
} from './w12-evidence.mjs';

const { core: WC, w11: W11 } = loadW11Core();

const WORKBENCH_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const REPO_ROOT = path.resolve(WORKBENCH_ROOT, '..', '..');
const EVIDENCE_ROOT = path.join(WORKBENCH_ROOT, 'evidence');
const SAFE_NAME_RE = /^[a-z0-9][a-z0-9.-]{0,90}$/;
const SAFE_FILE_RE = /^[a-z0-9][a-z0-9.-]{0,80}$/;
const W11_STAGE_IDS = ['local-checks', 'patrol', 'gate', 'archive', 'checklist'];
const W11_STAGE_LABELS = Object.freeze({
  'local-checks': '项目本地检查',
  patrol: 'W09 主轮与复验巡检',
  gate: 'W10 质量门禁',
  archive: '脱敏归档',
  checklist: '交付检查清单'
});

// 子进程环境：HOME 使用本任务自建并持有的精确临时目录；TMPDIR 保留平台临时根，
// 使 W11/W09 既有 validateArtifactParent 对平台临时父目录（如 macOS /var/folders）的兼容校验保持一致。
function buildTaskEnv(tempRoot) {
  const base = buildMinimalEnv(tempRoot);
  const platformTmp = os.tmpdir();
  return Object.assign({}, base, { TMPDIR: platformTmp, TMP: platformTmp, TEMP: platformTmp });
}

function safeEvidenceRelative(name) {
  if (typeof name !== 'string' || !SAFE_NAME_RE.test(name)) throw new W12Error(500, 'invalid-evidence-name', '证据目录名无效（已脱敏）');
  return 'evidence/' + name;
}

function safeEvidenceDir(name) {
  if (typeof name !== 'string' || !SAFE_NAME_RE.test(name)) throw new W12Error(500, 'invalid-evidence-name', '证据目录名无效（已脱敏）');
  return path.join(EVIDENCE_ROOT, name);
}

function makeTempRoot() {
  const root = fs.mkdtempSync(path.join(EVIDENCE_ROOT, '.w12-tmp-'));
  try { fs.chmodSync(root, 0o700); } catch (error) { /* 权限仍受 evidence 约束 */ }
  return root;
}

function cleanupTempRoot(root) {
  if (!root) return;
  // 仅删除本任务 makeTempRoot() 创建并持有的精确目录路径，绝不按前缀扫描/删除其它目录。
  try {
    const st = fs.lstatSync(root);
    if (st.isSymbolicLink() || !st.isDirectory()) return;
    fs.rmSync(root, { recursive: true, force: true });
  } catch (error) { /* 已清理或权限限制 */ }
}

// 仅清理本任务明确路径且内容可核验归属的锁；不触碰任何同前缀临时目录。
function cleanupOwnedW09Lock(taskId) {
  if (typeof taskId !== 'string' || !/^w12t-[0-9a-f]{16}$/.test(taskId)) return false;
  const lockAbs = path.join(EVIDENCE_ROOT, '.w09-patrol-lock-' + taskId + '.json');
  try {
    const st = fs.lstatSync(lockAbs);
    if (st.isSymbolicLink() || !st.isFile() || st.size > 4096) return false;
    const lock = JSON.parse(fs.readFileSync(lockAbs, 'utf8'));
    if (lock && lock.format === 'u-aetheria-w09-lock' && lock.taskId === taskId) {
      fs.unlinkSync(lockAbs);
      return true;
    }
  } catch (error) { /* 无锁或已由子进程清理 */ }
  return false;
}

function cleanupOwnedW11Lock(events, final) {
  const observedRunIds = new Set();
  if (final && typeof final.runId === 'string' && /^w11-[a-z0-9-]{4,60}$/.test(final.runId)) observedRunIds.add(final.runId);
  if (Array.isArray(events)) {
    events.forEach((ev) => {
      if (ev && typeof ev.runId === 'string' && /^w11-[a-z0-9-]{4,60}$/.test(ev.runId)) observedRunIds.add(ev.runId);
    });
  }
  if (observedRunIds.size === 0) return false;
  const lockHash = crypto.createHash('sha256').update('w11-local-pipeline').digest('hex').slice(0, 24);
  const lockAbs = path.join(EVIDENCE_ROOT, '.w11-lock-' + lockHash + '.json');
  try {
    const st = fs.lstatSync(lockAbs);
    if (st.isSymbolicLink() || !st.isFile() || st.size > 4096) return false;
    const lock = JSON.parse(fs.readFileSync(lockAbs, 'utf8'));
    if (lock && lock.format === 'u-aetheria-w11-lock' && lock.pipelineId === 'w11-local-pipeline' && observedRunIds.has(lock.runId)) {
      fs.unlinkSync(lockAbs);
      return true;
    }
  } catch (error) { /* 无锁或已由子进程清理 */ }
  return false;
}

function safeErrorDiagnosis(res, fallback) {
  if (!res || !res.stderr) return fallback;
  const cleaned = sanitizeLogText(res.stderr, { maxBytes: 600 });
  if (!cleaned) return fallback;
  const firstLine = cleaned.split('\n').map((line) => line.trim()).find(Boolean) || '';
  return firstLine ? safeW12Text(firstLine, 220) : fallback;
}

function baseCanceled(res, label) {
  const what = label ? label + '已取消' : '任务已取消';
  return {
    state: 'canceled', outcome: 'canceled',
    exitCode: Number.isInteger(res.exitCode) ? res.exitCode : null,
    signal: typeof res.signal === 'string' ? res.signal : null,
    diagnosis: `${what}：已终止子进程树并留出清理信号时间；仅清理本任务可证明归属的资源，无法核验归属的同前缀临时目录保留不误删（原始输出不落盘，已脱敏）`,
    reasonCodes: ['canceled-task'],
    advice: '如需验证请重新提交任务或重试生成新记录；旧证据目录不被覆盖，无法证明归属的临时目录不会被扫描删除。',
    impact: '任务未完成，不产生工程通过结论；不影响其他任务与既有证据链。'
  };
}

function baseTimedOut(res, timeoutMs, label) {
  return {
    state: 'timed-out', outcome: 'timed-out',
    exitCode: Number.isInteger(res.exitCode) ? res.exitCode : null,
    signal: typeof res.signal === 'string' ? res.signal : null,
    diagnosis: `${label}超时（超过 ${timeoutMs} ms 有界上限），已终止子进程树并清理本任务自有临时资源（无法核验归属的外部临时目录保留，已脱敏）`,
    reasonCodes: ['task-timeout'],
    advice: '可重试生成新记录；若持续超时请检查本机环境/负载或拆分任务，不伪造完成结果。',
    impact: '任务超时，不产生工程通过结论；不阻塞其他无关任务，不授予合并。'
  };
}

function baseSpawnError(res, label) {
  return {
    state: 'error', outcome: 'error', exitCode: null, signal: null,
    diagnosis: `${label}无法启动（脱敏 spawn-error：${res && res.spawnError && res.spawnError.code ? safeW12Text(res.spawnError.code, 40) : '未知'}）`,
    reasonCodes: ['spawn-error'],
    advice: '检查本机运行时/权限后重试新记录；W12 不安装依赖、不执行任意命令。',
    impact: '任务未执行，不产生工程通过结论；不授予合并。'
  };
}

function baseOutputLimit(res) {
  return {
    state: 'error', outcome: 'error', exitCode: Number.isInteger(res.exitCode) ? res.exitCode : null,
    signal: typeof res.signal === 'string' ? res.signal : null,
    diagnosis: '执行输出超过有界上限，任务已终止并回收（原始输出不落盘/已脱敏，无法证明归属的外部临时目录保留）',
    reasonCodes: ['output-limit'],
    advice: '重试新记录或缩小任务范围；W12 仅保留脱敏摘要，不保存原始输出。',
    impact: '任务未产生完整结果，不授予合并。'
  };
}

function baseOwnershipRejected() {
  return {
    state: 'error', outcome: 'error', exitCode: null, signal: null,
    diagnosis: '来源证据目录/回执归属或链接校验失败，拒绝复用异任务证据或符号链接（已脱敏，不回显路径）',
    reasonCodes: ['evidence-ownership-rejected'],
    advice: '请重新执行完整默认计划并基于新的可信证据操作；不要替换/链接旧证据目录。',
    impact: '未执行恢复/回读，不产生通过结论；不授予合并。',
    engineering: {}
  };
}

function normalizeProcessResult(res, ctx, timeoutMs) {
  if (res.aborted || (ctx.signal && ctx.signal.aborted)) return { kind: 'canceled' };
  if (res.timedOut) return { kind: 'timed-out' };
  if (res.spawnError) return { kind: 'spawn-error' };
  if (res.outputLimitExceeded) return { kind: 'output-limit' };
  return { kind: 'exit', exitCode: Number.isInteger(res.exitCode) ? res.exitCode : null, signal: res.signal || null };
}

function numOrNull(value, max = 1e9) {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= max ? value : null;
}
function intOrNull(value, max = 1000000) {
  return Number.isInteger(value) && value >= 0 && value <= max ? value : null;
}

/* ---------- W07 单线真实判定与资源摘要 ---------- */

function emptyLineSummary(line, source, status, note, extra = {}) {
  return Object.assign({
    line,
    source,
    status,
    cause: null,
    testsTotal: null,
    testsPassed: null,
    testsFailed: null,
    testsSkipped: null,
    durationMs: null,
    exitCode: null,
    failedTests: null,
    gaps: null,
    resourceAvailable: null,
    cpuAvgPct: null,
    memoryPeakMB: null,
    cpuTimeMs: null,
    logicalCpus: null,
    cpuBasis: null,
    rssUnit: null,
    resourceScope: null,
    resourceMethod: null,
    warnings: null,
    failures: null,
    w09Alerts: null,
    w10Findings: null,
    note
  }, extra);
}

export function buildLineSummaryFromW07(lineName, line) {
  const tests = line && line.tests && typeof line.tests === 'object' ? line.tests : {};
  const res = line && line.resource && typeof line.resource === 'object' ? line.resource : {};
  const summary = res.available === true && res.summary && typeof res.summary === 'object' ? res.summary : null;
  const failedTests = Array.isArray(line && line.testRecords)
    ? line.testRecords.filter((t) => t && t.status === 'failed' && typeof t.id === 'string' && /^[A-Za-z0-9_-]{1,32}$/.test(t.id))
      .map((t) => t.id).slice(0, 12).join(',')
    : '';
  const gaps = Array.isArray(line && line.gaps)
    ? line.gaps.map((g) => (g && typeof g.code === 'string' && /^[a-z0-9-]{1,40}$/.test(g.code) ? g.code : '')).filter(Boolean).slice(0, 12).join(',')
    : '';
  return sanitizeLineSummaries([{
    line: lineName,
    source: 'w07-profile',
    status: line && typeof line.status === 'string' ? line.status : 'unknown',
    cause: line && typeof line.cause === 'string' ? line.cause : 'unknown',
    testsTotal: intOrNull(tests.total),
    testsPassed: intOrNull(tests.passed),
    testsFailed: intOrNull(tests.failed),
    testsSkipped: intOrNull(tests.skipped),
    durationMs: numOrNull(line && line.durationMs, 1e12),
    exitCode: Number.isInteger(line && line.exitCode) && line.exitCode >= 0 && line.exitCode <= 255 ? line.exitCode : null,
    failedTests: failedTests || null,
    gaps: gaps || null,
    resourceAvailable: res.available === true,
    cpuAvgPct: summary ? numOrNull(summary.cpuAvgPct, 1e6) : null,
    memoryPeakMB: summary ? numOrNull(summary.memoryPeakMB, 1e9) : null,
    cpuTimeMs: summary ? numOrNull(summary.cpuTimeMs, 1e9) : null,
    logicalCpus: intOrNull(res.logicalCpus, 1024),
    cpuBasis: typeof res.cpuBasis === 'string' ? safeW12Text(res.cpuBasis, 80) : null,
    rssUnit: typeof res.rssUnit === 'string' ? safeW12Text(res.rssUnit, 20) : null,
    resourceScope: typeof res.scope === 'string' ? safeW12Text(res.scope, 80) : null,
    resourceMethod: typeof res.method === 'string' ? safeW12Text(res.method, 80) : null,
    warnings: 0,
    failures: 0,
    note: 'W07 真实测试解析判定与任务后 rusage 目标资源汇总（非实时采样）'
  }])[0];
}

function resourceFromW07Line(line) {
  const res = line && line.resource && typeof line.resource === 'object' ? line.resource : {};
  const summary = res.available === true && res.summary && typeof res.summary === 'object' ? res.summary : null;
  if (summary) {
    return {
      basis: '耗时口径：W12 墙钟监督（开始→结束）；CPU/内存口径：W07 目标进程树 rusage 任务后汇总（非实时采样）',
      measurementTiming: 'post-run-summary',
      cpuAvailable: true,
      cpuBasis: 'W07 目标 rusage 汇总：逻辑核容量占比（100%=全部逻辑核，logical-cpu-capacity-share），任务结束后一次性汇总；非实时采样、非整机监控',
      cpuAvgPct: numOrNull(summary.cpuAvgPct, 1e6),
      cpuTimeMs: numOrNull(summary.cpuTimeMs, 1e9),
      logicalCpus: intOrNull(res.logicalCpus, 1024),
      memoryAvailable: true,
      memoryBasis: 'W07 目标 rusage 汇总：目标进程树最大常驻集（十进制 MB，1 MB=1,000,000 字节），任务结束后一次性汇总；非实时采样',
      memoryPeakMB: numOrNull(summary.memoryPeakMB, 1e9),
      rssUnit: typeof res.rssUnit === 'string' ? res.rssUnit : 'MB',
      resourceScope: typeof res.scope === 'string' ? res.scope : 'target-command-process-tree',
      resourceMethod: typeof res.method === 'string' ? res.method : 'w07-target-rusage-summary',
      note: 'W12 墙钟监督耗时与 W07 任务后 rusage 汇总分开标注；CPU/内存在任务结束后获得，不是实时采样，也不代表整机资源。'
    };
  }
  const reason = res && typeof res.reason === 'string' && res.reason ? safeW12Text(res.reason, 120) : 'W07 未提供资源摘要';
  return {
    basis: '耗时口径：W12 墙钟监督（开始→结束）；CPU/内存未采集（缺测显式）',
    measurementTiming: 'w12-wall-clock',
    cpuAvailable: false,
    cpuBasis: '未采集（缺测）：' + reason + '；不虚构实时采样或 0 值',
    cpuAvgPct: null,
    cpuTimeMs: null,
    logicalCpus: null,
    memoryAvailable: false,
    memoryBasis: '未采集（缺测）：' + reason + '；不虚构实时采样或 0 值',
    memoryPeakMB: null,
    rssUnit: null,
    resourceScope: null,
    resourceMethod: null,
    note: 'W12 仅持有墙钟监督耗时；W07 明确未提供资源摘要，缺失字段不补零。'
  };
}

export function mapW07LineToW12Result(task, line) {
  const lineName = task && task.line ? task.line : (line && line.line ? line.line : 'A');
  const profile = W07_PROFILES.find((item) => item.line === lineName) || null;
  const lineDef = W12_LINE_DEFS[lineName] || { line: lineName, name: lineName + ' 线', scope: 'W07 白名单小型套件' };
  const summary = buildLineSummaryFromW07(lineName, line);
  const tests = line && line.tests && typeof line.tests === 'object' ? line.tests : {};
  const testsTotal = intOrNull(tests.total) || 0;
  const testsPassed = intOrNull(tests.passed) || 0;
  const testsFailed = intOrNull(tests.failed) || 0;
  const testsSkipped = intOrNull(tests.skipped) || 0;
  const status = line && typeof line.status === 'string' ? line.status : 'unknown';
  const cause = line && typeof line.cause === 'string' ? line.cause : 'unknown';
  const exitCode = Number.isInteger(line && line.exitCode) ? line.exitCode : null;
  const durationMs = numOrNull(line && line.durationMs, 1e12);
  const failedIds = summary && summary.failedTests ? summary.failedTests : null;
  const gaps = summary && summary.gaps ? summary.gaps : null;
  const resource = resourceFromW07Line(line);
  const engineering = {
    line: lineName,
    lineName: lineDef.name,
    profileId: profile ? profile.id : (line && line.profile) || 'unknown',
    targetId: profile ? profile.targetId : null,
    targetLabel: profile ? profile.targetLabel : null,
    targetKind: profile ? profile.targetKind : null,
    scopeNote: '仅 W07 固定白名单小型套件/只读资产核验，不代表整线/四组/工程全部通过',
    outputKept: false,
    w07Status: status,
    w07Cause: cause,
    testsTotal,
    testsPassed,
    testsFailed,
    testsSkipped,
    exitCode
  };
  const base = { lineSummaries: [summary], reportSummary: null, resource, engineering };
  const conflictPrefix = failedIds ? `失败定位：${failedIds}` : (gaps ? `缺口：${gaps}` : '无失败测试定位/缺口说明');

  if (status === 'failed') {
    return Object.assign(base, {
      state: 'completed', outcome: 'check-failed', exitCode, signal: null,
      diagnosis: `W07 真实判定 ${lineName} 线小型测试失败：${testsFailed}/${testsTotal} 项失败（${conflictPrefix}，退出码 ${exitCode === null ? '—' : exitCode}；原始输出不落盘）`,
      reasonCodes: ['check-failed', 'w07-failed'],
      advice: '按失败测试 ID/缺口定位修复后重试新记录，或运行统一多线巡检；失败不影响其他无关任务。',
      impact: `${lineName} 线小型验证未通过，任务完成不等于工程通过；不代表整线结论，不授予合并权限。`
    });
  }
  if (status === 'passed') {
    if (testsTotal > 0 && testsPassed > 0 && testsFailed === 0 && testsSkipped === 0 && exitCode === 0) {
      return Object.assign(base, {
        state: 'completed', outcome: 'passed', exitCode: 0, signal: null,
        diagnosis: `W07 真实判定 ${lineName} 线小型套件执行通过：${testsPassed}/${testsTotal} 项通过，0 失败，0 跳过，退出码 0；仅代表该小型套件，不代表整线或工程全部通过`,
        reasonCodes: [],
        advice: '如需更完整信号请运行统一多线巡检或 W11 完整默认计划；单线通过不授予合并/整线通过。',
        impact: `仅 ${lineName} 线小型套件 ${testsPassed}/${testsTotal} 通过；CPU/内存为任务后 rusage 汇总；其他线、V/T/D 未接入与整线验收状态不变，不授予合并权限。`
      });
    }
    return Object.assign(base, {
      state: 'completed', outcome: 'insufficient', exitCode, signal: null,
      diagnosis: `W07 判定 ${lineName} 线包含跳过/缺失测试（通过 ${testsPassed}/${testsTotal}，跳过 ${testsSkipped}，失败 ${testsFailed}；退出码 ${exitCode === null ? '—' : exitCode}），不显示为成功`,
      reasonCodes: ['w07-skipped-tests'],
      advice: '跳过/缺失测试不能视为全部通过；补测或查看缺证后重试新记录。',
      impact: `${lineName} 线小型验证证据不完整（存在跳过测试），不能视为通过；不授予合并权限。`
    });
  }
  if (status === 'no-tests') {
    return Object.assign(base, {
      state: 'completed', outcome: 'insufficient', exitCode, signal: null,
      diagnosis: `W07 真实判定 ${lineName} 线无测试结果（no-tests，测试 0 项；退出码 ${exitCode === null ? '—' : exitCode}），即使退出码 0 也不显示为成功`,
      reasonCodes: ['w07-no-tests'],
      advice: '检查该线测试套件是否被正确发现/执行；零测试不得作为通过证据，修复后重试新记录。',
      impact: `${lineName} 线没有可验证测试结果（缺证），不产生通过结论；不授予合并权限。`
    });
  }
  if (status === 'skipped') {
    return Object.assign(base, {
      state: 'completed', outcome: 'insufficient', exitCode, signal: null,
      diagnosis: `W07 真实判定 ${lineName} 线测试全部跳过（${testsSkipped}/${testsTotal} 跳过；退出码 ${exitCode === null ? '—' : exitCode}），不显示为成功`,
      reasonCodes: ['w07-skipped-only'],
      advice: '跳过测试不能作为通过证据；补齐环境/测试后重试新记录。',
      impact: `${lineName} 线没有实际通过的测试（全部跳过/缺证），不授予合并权限。`
    });
  }
  if (status === 'not-run') {
    return Object.assign(base, {
      state: 'completed', outcome: 'insufficient', exitCode, signal: null,
      diagnosis: `W07 ${lineName} 线目标缺失/未运行（cause=${cause}，${gaps || '未提供缺口说明'}）；未按通过处理`,
      reasonCodes: ['w07-not-run', 'w07-target-missing'],
      advice: '检查该线目标文件/运行环境后重试新记录；未运行不是通过。',
      impact: `${lineName} 线未实际运行，证据不足；不授予合并权限。`
    });
  }
  if (cause === 'timeout') {
    return Object.assign(base, {
      state: 'timed-out', outcome: 'timed-out', exitCode, signal: null,
      diagnosis: `W07 ${lineName} 线小型验证超时（${durationMs === null ? '有界超时' : formatMsText(durationMs)}），已终止子进程树并清理本任务自有临时目录（无法核验归属的外部临时目录保留）`,
      reasonCodes: ['task-timeout', 'w07-timeout'],
      advice: '可重试生成新记录；若持续超时请检查该线环境/负载，不伪造完成结果。',
      impact: `${lineName} 线小型验证超时，未产生通过结论；不授予合并权限。`
    });
  }
  if (cause === 'interrupted') {
    return Object.assign(base, {
      state: 'canceled', outcome: 'canceled', exitCode, signal: null,
      diagnosis: `W07 ${lineName} 线小型验证被中断/取消：已终止子进程树并仅清理本任务自有临时资源（无法核验归属的临时目录保留，不扫描删除）`,
      reasonCodes: ['canceled-task', 'w07-interrupted'],
      advice: '如需验证请重新提交任务或重试新记录。',
      impact: `${lineName} 线小型验证未完成，不产生通过结论；不授予合并权限。`
    });
  }
  // 包含 output-incomplete / exit-abnormal 等控证/异常：一律不得显示成功
  return Object.assign(base, {
    state: 'completed', outcome: 'insufficient', exitCode, signal: null,
    diagnosis: `W07 ${lineName} 线判定不完整（status=${status}，cause=${cause}，${conflictPrefix}；退出码 ${exitCode === null ? '—' : exitCode}），不显示为成功`,
    reasonCodes: ['w07-incomplete', 'w07-' + (cause || 'unknown')],
    advice: '输出不完整/退出异常/解析缺证不能视为通过；查看缺口后修复并重试新记录。',
    impact: `${lineName} 线小型验证证据不完整，不产生通过结论；不授予合并权限。`
  });
}

function formatMsText(ms) { return typeof ms === 'number' && ms >= 1000 ? (ms / 1000).toFixed(2) + ' s' : Math.round(ms || 0) + ' ms'; }

async function runLineProfile(task, ctx) {
  const profile = W07_PROFILES.find((item) => item.line === task.line);
  if (!profile) {
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: '未找到 W07 白名单单线配置（拒绝任意命令）', reasonCodes: ['unknown-line-profile'], advice: '仅支持 A/R/H/iOS 已接入线别。', impact: '任务未执行；不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null };
  }
  const timeoutMs = ctx.limits.timeoutMs;
  ctx.emit({
    type: 'task-stage', stage: 'line', label: `${task.line} 线小型验证`, status: 'running',
    message: `开始执行 W07 白名单 ${task.line} 线套件（真实测试解析判定，复用 collectProfile/createRealExecutor）`
  });
  const tempRoot = makeTempRoot();
  const runtime = {
    tempRoot,
    activeChildren: new Set(),
    abortListeners: new Set(),
    aborted: false,
    timeoutMs
  };
  runtime.executor = createRealExecutor(runtime);
  const onAbort = () => {
    runtime.aborted = true;
    for (const fn of Array.from(runtime.abortListeners)) {
      try { fn(); } catch (error) { /* 已取消 */ }
    }
  };
  let line = null;
  let thrown = null;
  try {
    if (ctx.signal) {
      ctx.signal.addEventListener('abort', onAbort, { once: true });
      if (ctx.signal.aborted) onAbort();
    }
    line = await collectProfile(profile.id, runtime);
  } catch (error) {
    thrown = error;
  } finally {
    if (ctx.signal) { try { ctx.signal.removeEventListener('abort', onAbort); } catch (error) { /* 已移除 */ } }
    cleanupTempRoot(tempRoot);
  }
  if (thrown) {
    const cleaned = thrown && typeof thrown.safeMessage === 'string'
      ? sanitizeLogText(thrown.safeMessage, { maxBytes: 300 })
      : '';
    const safe = cleaned ? safeW12Text(cleaned, 200) : 'W07 单线采集执行失败（已脱敏，未输出原始路径/日志）';
    const result = {
      state: 'error', outcome: 'error', exitCode: null, signal: null,
      diagnosis: safe,
      reasonCodes: ['w07-runner-error'],
      advice: '检查本机环境后重试新记录；不伪造测试结果。',
      impact: '单线验证未完成，不产生通过结论；不授予合并。',
      engineering: { line: task.line, lineName: W12_LINE_DEFS[task.line].name, profileId: profile.id },
      lineSummaries: [], reportSummary: null, resource: resourceFromW07Line({})
    };
    ctx.emit({ type: 'task-stage', stage: 'line', status: 'error', message: result.diagnosis, exitCode: null });
    return result;
  }
  const mapped = mapW07LineToW12Result(task, line);
  if (ctx.signal && ctx.signal.aborted && mapped.state !== 'canceled') {
    mapped.state = 'canceled';
    mapped.outcome = 'canceled';
    mapped.reasonCodes = ['canceled-task'];
    mapped.diagnosis = `${task.line} 线小型验证已取消：已终止子进程树并仅清理本任务自有临时目录（无法核验归属的临时目录保留，不扫描删除）`;
    mapped.advice = '如需验证请重新提交任务或重试新记录。';
    mapped.impact = '任务未完成，不产生通过结论；不授予合并。';
  }
  const stageStatus = mapped.state === 'canceled' ? 'canceled' : (mapped.state === 'timed-out' ? 'timed-out' : (mapped.state === 'error' ? 'error' : mapped.outcome));
  ctx.emit({
    type: 'task-stage', stage: 'line', label: `${task.line} 线小型验证`, status: stageStatus,
    exitCode: Number.isInteger(mapped.exitCode) ? mapped.exitCode : null,
    durationMs: line && Number.isFinite(line.durationMs) ? line.durationMs : null,
    message: mapped.diagnosis
  });
  return mapped;
}

/* ---------- W09 真实多线巡检与校验报告提取 ---------- */

function formatLineList(lines) {
  return Array.from(new Set(lines.filter((x) => typeof x === 'string' && x))).join('、') || '—';
}

function knownGapLines(report) {
  const raw = report && Array.isArray(report.knownGaps) ? report.knownGaps : [];
  const out = [];
  for (const item of raw) {
    const line = typeof item === 'string' ? item : (item && typeof item.line === 'string' ? item.line : '');
    if (['V', 'T', 'D', 'W'].includes(line) && !out.includes(line)) out.push(line);
  }
  return out;
}

function mergeW09ReportIntoSummaries(rawSummaries, report) {
  const summaries = sanitizeLineSummaries(rawSummaries);
  const map = new Map();
  ['A', 'R', 'H', 'iOS'].forEach((line) => {
    const found = summaries.find((s) => s.line === line);
    map.set(line, found ? Object.assign({}, found) : emptyLineSummary(line, 'not-provided', 'not-provided',
      '已校验 W09/W11 报告未包含该线逐线 W07 测试/资源摘要（未提供，不虚构）'));
  });
  const alerts = Array.isArray(report && report.alerts) ? report.alerts : [];
  const followUp = Array.isArray(report && report.followUpAlerts) ? report.followUpAlerts : alerts.filter((a) => a && a.status !== 'recovered' && a.requiresFollowUp !== false);
  const alertMaps = new Map();
  const classifications = {
    active: followUp.slice(),
    failures: followUp.filter((a) => a && a.type === 'failure'),
    confirmedRegressions: followUp.filter((a) => a && a.type === 'slowdown' && (a.confirmedRegression === true || a.status === 'persistent' || a.status === 'recurrence')),
    coverageGaps: followUp.filter((a) => a && a.type === 'coverage_missing'),
    compatibilityAlerts: followUp.filter((a) => a && a.type === 'compatibility')
  };
  classifications.pendingSlowdowns = followUp.filter((a) => a && a.type === 'slowdown' && !classifications.confirmedRegressions.includes(a));
  for (const alert of followUp) {
    if (!alert || typeof alert.line !== 'string') continue;
    const line = alert.line;
    if (!map.has(line)) {
      if (['V', 'T', 'D', 'W'].includes(line)) {
        map.set(line, emptyLineSummary(line, 'not-integrated', 'not-run', 'W09 告警涉及未接入/未运行线', { gaps: 'known-gap' }));
      } else {
        map.set(line, emptyLineSummary(line, 'not-provided', 'unknown', '报告存在该线告警，但未提供逐线 W07 测试/资源摘要'));
      }
    }
    const entry = map.get(line);
    const type = typeof alert.type === 'string' ? alert.type : 'unknown';
    if (type === 'failure') entry.failures = (entry.failures || 0) + 1;
    else entry.warnings = (entry.warnings || 0) + 1;
    const key = alert.status || 'unknown';
    if (!alertMaps.has(line)) alertMaps.set(line, new Map());
    const am = alertMaps.get(line);
    const desc = `${type}:${key}`;
    am.set(desc, (am.get(desc) || 0) + 1);
    const gapToken = 'w09:' + type;
    if (type === 'coverage_missing' || type === 'compatibility' || type === 'failure') {
      const current = entry.gaps ? entry.gaps.split(',').filter(Boolean) : [];
      if (!current.includes(gapToken)) current.push(gapToken);
      entry.gaps = current.slice(0, 12).join(',').slice(0, 180);
    }
    if (entry.source === 'not-provided' && entry.status === 'not-provided') entry.status = 'unknown';
  }
  for (const [line, am] of alertMaps) {
    const entry = map.get(line);
    if (entry) entry.w09Alerts = Array.from(am.entries()).map(([k, v]) => k + 'x' + v).join(',').slice(0, 160);
  }
  // V/T/D/W 已知缺口显式列入报告（未接入/未运行，不是失败）
  const knownGaps = knownGapLines(report);
  ['V', 'T', 'D', 'W'].forEach((line) => {
    if (map.has(line)) return;
    const inGaps = knownGaps.includes(line);
    map.set(line, emptyLineSummary(line, 'not-integrated', 'not-run',
      inGaps ? '未接入/未运行缺口（非失败）；来自已校验 W09 日报 knownGaps' : '未接入/未运行（非失败）；本报告未列入 knownGaps',
      { gaps: inGaps ? 'known-gap' : null }));
  });
  const list = sanitizeLineSummaries(Array.from(map.values()));
  for (const entry of list) {
    if (['A', 'R', 'H', 'iOS'].includes(entry.line) && entry.source === 'w07-profile') {
      if (entry.warnings === null) entry.warnings = 0;
      if (entry.failures === null) entry.failures = 0;
      entry.note = '逐线测试/资源来自本次真实 W07 回执（经 W09/W11 已校验报告汇总）；CPU/内存为任务后 rusage 汇总，非实时采样';
    }
  }
  return { lineSummaries: list, classifications };
}

function gapsSummary(report) {
  const known = knownGapLines(report).join(',');
  let codes = [];
  if (Array.isArray(report && report.gapCodes)) codes = report.gapCodes;
  else if (Array.isArray(report && report.gaps)) codes = report.gaps.map((g) => (g && typeof g.code === 'string' ? g.code : '')).filter(Boolean);
  return { knownGaps: known || null, gaps: codes.filter((x) => typeof x === 'string' && /^[a-z0-9-]{1,48}$/.test(x)).slice(0, 16).join(',') || null };
}

function buildMultiLineResource(lineSummaries, sourceLabel) {
  const integrated = lineSummaries.filter((ls) => ['A', 'R', 'H', 'iOS'].includes(ls.line) && ls.resourceAvailable === true);
  const anyCpu = integrated.some((ls) => ls.cpuAvgPct !== null);
  const anyMem = integrated.some((ls) => ls.memoryPeakMB !== null);
  return {
    basis: (anyCpu || anyMem)
      ? '耗时口径：W12 墙钟监督（开始→结束）；CPU/内存口径：各线 W07 目标 rusage 任务后汇总（逐线值见 lineSummaries，非实时采样）'
      : '耗时口径：W12 墙钟监督（开始→结束）；逐线 CPU/内存未提供（缺测显式）',
    measurementTiming: (anyCpu || anyMem) ? 'mixed-supervision-and-post-run-summary' : 'w12-wall-clock',
    cpuAvailable: anyCpu,
    cpuBasis: anyCpu
      ? '各线 W07 目标 rusage 任务后汇总：逻辑核容量占比（100%=全部逻辑核），非实时采样/非整机监控；逐线明细见 lineSummaries'
      : '未采集（缺测）：已校验报告未提供可用的逐线 CPU 汇总，不虚构实时采样或 0 值',
    cpuAvgPct: null,
    cpuTimeMs: null,
    logicalCpus: null,
    memoryAvailable: anyMem,
    memoryBasis: anyMem
      ? '各线 W07 目标 rusage 任务后汇总：目标进程树最大常驻集（十进制 MB，1 MB=1,000,000 字节），非实时采样；逐线明细见 lineSummaries'
      : '未采集（缺测）：已校验报告未提供可用的逐线峰值内存，不虚构实时采样或 0 值',
    memoryPeakMB: null,
    rssUnit: anyMem ? 'MB' : null,
    resourceScope: 'per-line-target-command-process-tree（见 lineSummaries）',
    resourceMethod: (anyCpu || anyMem) ? 'w07-target-rusage-summary' : null,
    note: `${sourceLabel}：W12 墙钟监督耗时与任务执行后 W07 rusage 汇总分开标注；非实时采样/非整机监控；缺测字段不补零。`
  };
}

function buildW09ReportSummary(report, merged) {
  const g = gapsSummary(report);
  const summary = report && report.summary && typeof report.summary === 'object' ? report.summary : {};
  return sanitizeReportSummary({
    source: 'w09-validated-daily-report',
    validated: true,
    day: typeof report.day === 'string' ? report.day : null,
    baselineStatus: report.baseline && typeof report.baseline.status === 'string' ? report.baseline.status : null,
    patrolHealthStatus: report.patrolHealth && typeof report.patrolHealth.status === 'string' ? report.patrolHealth.status : null,
    runsTotal: Array.isArray(report.runs) ? report.runs.length : null,
    alertsTotal: intOrNull(summary.alertsTotal),
    followUpCount: intOrNull(summary.followUpCount),
    failureAlerts: merged.classifications.failures.length,
    warningAlerts: merged.classifications.active.length - merged.classifications.failures.length,
    confirmedRegressions: merged.classifications.confirmedRegressions.length,
    coverageGaps: merged.classifications.coverageGaps.length,
    compatibilityAlerts: merged.classifications.compatibilityAlerts.length,
    retestsOnDay: Array.isArray(report.retestsOnDay) ? report.retestsOnDay.length : intOrNull(summary.dayRetestCount),
    knownGaps: g.knownGaps,
    gaps: g.gaps,
    notes: '来自 W09 实际日报文件回读校验（parseW09DailyReportText）；逐线测试/资源来自本次真实 W07 回执；告警按类型/线别分类，不以 exit 2 笼统当性能提示'
  });
}

function readValidatedW09Report(task, outName, resultObj, childExitCode) {
  if (!resultObj || resultObj.ok !== true || resultObj.command !== 'patrol' || resultObj.mode !== 'real' ||
      resultObj.synthetic !== false || resultObj.executed !== true || resultObj.exitCode !== childExitCode) {
    throw new W12Error(422, 'w09-result-invalid', 'W09 结果输出结构/执行标记不一致，拒绝信任（已脱敏）');
  }
  const files = resultObj.files;
  if (!files || typeof files !== 'object' || typeof files.json !== 'string' || typeof files.state !== 'string' ||
      typeof files.markdown !== 'string' ||
      !SAFE_FILE_RE.test(files.json) || !SAFE_FILE_RE.test(files.state) || !SAFE_FILE_RE.test(files.markdown) ||
      !files.json.endsWith('.json') || new Set([files.json, files.state, files.markdown]).size !== 3) {
    throw new W12Error(422, 'w09-files-invalid', 'W09 产物文件名无效，拒绝信任（已脱敏）');
  }
  const outRel = safeEvidenceRelative(outName);
  try { checkEvidenceChain(EVIDENCE_ROOT, outRel, { kind: 'dir' }); } catch (error) {
    throw new W12Error(422, 'w09-report-missing', 'W09 实际输出目录缺失或被链接替换，拒绝信任（已脱敏）');
  }
  const reportRel = outRel + '/' + files.json;
  let reportText;
  try { reportText = readEvidenceFileChecked(EVIDENCE_ROOT, reportRel, WC.W09_MAX_REPORT_BYTES).text; } catch (error) {
    throw new W12Error(422, 'w09-report-unreadable', 'W09 实际日报不可读或被链接替换，拒绝信任（已脱敏）');
  }
  const parsed = WC.parseW09DailyReportText(reportText);
  if (!parsed.ok || !parsed.report) throw new W12Error(422, 'w09-report-invalid', 'W09 实际日报回读校验失败，拒绝信任（已脱敏）');
  const report = parsed.report;
  if (report.synthetic !== false) throw new W12Error(422, 'w09-synthetic-leak', 'W09 实际报告不得为合成/回放证据（已脱敏）');
  const summary = report.summary && typeof report.summary === 'object' ? report.summary : {};
  const attention = intOrNull(summary.followUpCount) > 0;
  if (resultObj.attention !== attention || childExitCode !== (attention ? 2 : 0) ||
      (Number.isInteger(resultObj.currentFollowUpAlerts) && resultObj.currentFollowUpAlerts !== summary.followUpCount)) {
    throw new W12Error(422, 'w09-summary-inconsistent', 'W09 attention/退出码/待跟进计数与实际日报不一致，拒绝信任（已脱敏）');
  }
  const artifacts = { w09EvidenceDir: outRel };
  const addIfFile = (key, name) => {
    if (!SAFE_FILE_RE.test(name)) return;
    const rel = outRel + '/' + name;
    try { checkEvidenceChain(EVIDENCE_ROOT, rel, { kind: 'file', maxBytes: WC.W09_MAX_REPORT_BYTES }); artifacts[key] = rel; } catch (error) { /* 缺失则不声明产物 */ }
  };
  addIfFile('w09State', files.state);
  addIfFile('w09Markdown', files.markdown);
  artifacts.w09Report = reportRel;
  return { report, reportRel, files, outRel, artifacts };
}

async function runPatrol(task, ctx) {
  const outName = 'w12-' + task.id + '-w09';
  if (fs.existsSync(safeEvidenceDir(outName))) {
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: 'W09 目标证据目录已存在，拒绝覆盖历史证据', reasonCodes: ['evidence-exists'], advice: '重试将生成新任务 ID 与新证据目录。', impact: '未执行；旧证据保持不变。', engineering: {}, lineSummaries: [], reportSummary: null };
  }
  const timeoutMs = ctx.limits.timeoutMs;
  const tempRoot = makeTempRoot();
  const env = buildTaskEnv(tempRoot);
  const script = path.join(WORKBENCH_ROOT, 'tools', 'w09-patrol.mjs');
  const args = [
    script, '--mode', 'real', '--runs', '4', '--interval-ms', '100', '--timeout-ms', '30000',
    '--retests', '1', '--out-dir', safeEvidenceRelative(outName), '--task-id', task.id
  ];
  let res;
  try {
    ctx.emit({
      type: 'task-stage', stage: 'patrol', label: 'W09 多线巡检与异常复验', status: 'running',
      message: '启动 W09 真实多线巡检（W07 白名单多线采集 4 轮 + 异常限次复验，性能采样独占）'
    });
    res = await runBoundedProcess({
      command: process.execPath, args, cwd: WORKBENCH_ROOT, env, timeoutMs, signal: ctx.signal,
      maxOutputBytes: ctx.limits.maxOutputBytes, tmpDir: tempRoot, killGraceMs: 3000
    });
  } finally {
    cleanupTempRoot(tempRoot);
  }
  const norm = normalizeProcessResult(res, ctx, timeoutMs);
  // 仅清理明确属于本任务的 W09 锁（路径含 taskId 且内容 taskId 匹配）；不扫描/删除同前缀临时目录。
  cleanupOwnedW09Lock(task.id);
  const baseEngineering = { patrolMode: 'real', lineScope: 'A/R/H/iOS 多线 + V/T/D/W 已知缺口显式保留', outputKept: false };
  if (norm.kind === 'canceled') {
    const result = Object.assign(baseCanceled(res, 'W09 巡检'), { engineering: baseEngineering, lineSummaries: [], reportSummary: null });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'canceled', exitCode: result.exitCode, message: result.diagnosis });
    return result;
  }
  if (norm.kind === 'timed-out') {
    const result = Object.assign(baseTimedOut(res, timeoutMs, 'W09 统一多线巡检'), { engineering: baseEngineering, lineSummaries: [], reportSummary: null });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'timed-out', exitCode: result.exitCode, message: result.diagnosis });
    return result;
  }
  if (norm.kind === 'spawn-error') return Object.assign(baseSpawnError(res, 'W09 统一多线巡检'), { engineering: baseEngineering, lineSummaries: [], reportSummary: null });
  if (norm.kind === 'output-limit') return Object.assign(baseOutputLimit(res), { engineering: baseEngineering, lineSummaries: [], reportSummary: null });
  const exitCode = norm.exitCode;

  if (exitCode !== 0 && exitCode !== 2) {
    const safeDiagnosis = safeErrorDiagnosis(res, exitCode === 75
      ? 'W09 巡检任务锁被占用（同一任务并发重入被拒绝，退出码 75）'
      : 'W09 真实多线巡检执行失败（退出码 ' + (exitCode === null ? '—' : exitCode) + '；原始错误/路径不落盘，已脱敏）');
    const result = {
      state: 'error', outcome: 'error', exitCode, signal: norm.signal,
      diagnosis: exitCode === 75 ? 'W09 巡检任务锁被占用（同一任务并发重入被拒绝，退出码 75）' : safeDiagnosis,
      reasonCodes: [exitCode === 75 ? 'lock-busy' : 'patrol-error'],
      advice: '检查本机权限/环境与锁占用后重试新记录；保留旧证据与来源链，不伪造巡检结果，无法证明归属的临时目录不会被扫描删除。',
      impact: 'W09 巡检未完成，不产生通过结论；不授予合并。',
      engineering: baseEngineering, lineSummaries: [], reportSummary: null
    };
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'error', exitCode, message: result.diagnosis });
    return result;
  }

  let resultObj;
  try { resultObj = JSON.parse(res.stdout || ''); } catch (error) { resultObj = null; }
  let validated;
  try {
    validated = readValidatedW09Report(task, outName, resultObj, exitCode);
  } catch (error) {
    const safe = error instanceof W12Error ? error.safeMessage : 'W09 实际报告回读校验失败，拒绝信任（已脱敏）';
    const code = error instanceof W12Error ? error.code : 'w09-report-invalid';
    const result = {
      state: 'error', outcome: 'error', exitCode, signal: norm.signal,
      diagnosis: safe,
      reasonCodes: ['w09-report-invalid'],
      advice: '实际报告缺失/被篡改/不一致，拒绝输出通过或告警摘要；请重试新记录并检查证据目录链接/归属。',
      impact: 'W09 结果不可信，不产生通过结论；不授予合并。',
      engineering: baseEngineering, lineSummaries: [], reportSummary: null
    };
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'error', exitCode, message: result.diagnosis });
    return result;
  }
  const report = validated.report;
  const rawSummaries = sanitizeLineSummaries(resultObj.lineSummaries);
  const merged = mergeW09ReportIntoSummaries(rawSummaries, report);
  const lineSummaries = merged.lineSummaries;
  const reportSummary = buildW09ReportSummary(report, merged);
  const resource = buildMultiLineResource(lineSummaries, 'W09 已校验实际日报/逐线采集');
  const cls = merged.classifications;
  const failuresLines = cls.failures.map((a) => a.line);
  const confirmedLines = cls.confirmedRegressions.map((a) => a.line);
  const coverageLines = cls.coverageGaps.map((a) => a.line);
  const compatLines = cls.compatibilityAlerts.map((a) => a.line);
  const pendingLines = cls.pendingSlowdowns.map((a) => a.line);
  const summary = report.summary;
  const stateFingerprint = typeof report.stateFingerprint === 'string' ? report.stateFingerprint : null;
  const engineering = Object.assign(baseEngineering, {
    exitCode,
    attention: report.summary.followUpCount > 0,
    followedUpAlerts: intOrNull(report.summary.followUpCount),
    baselineStatus: report.baseline && typeof report.baseline.status === 'string' ? report.baseline.status : null,
    baselineSampleRuns: intOrNull(report.baseline && report.baseline.sampleRuns, 100),
    baselineRequiredRuns: intOrNull(report.baseline && report.baseline.requiredRuns, 100),
    alertsTotal: intOrNull(summary.alertsTotal),
    followUpCount: intOrNull(summary.followUpCount),
    activeAlertsCount: intOrNull(summary.activeAlertsCount),
    dayNewAlertCount: intOrNull(summary.dayNewAlertCount),
    dayRetestCount: intOrNull(summary.dayRetestCount),
    dayRetestStillAnomalous: intOrNull(summary.dayRetestStillAnomalous),
    dayCoverageMissingCount: intOrNull(summary.dayCoverageMissingCount),
    executedPrimaryRuns: intOrNull(resultObj.executedPrimaryRuns, 100),
    executedRetests: intOrNull(resultObj.executedRetestRuns, 100),
    retestsRequestedMax: intOrNull(resultObj.retestsRequestedMax, 10),
    day: typeof report.day === 'string' ? safeW12Text(report.day, 20) : null,
    knownGaps: knownGapLines(report),
    gaps: Array.isArray(report.gapCodes) ? report.gapCodes.filter((x) => typeof x === 'string' && /^[a-z0-9-]{1,48}$/.test(x)).slice(0, 32) : [],
    w09StateFingerprint: stateFingerprint,
    w09FailureAlerts: cls.failures.length,
    w09WarningAlerts: cls.active.length - cls.failures.length,
    w09ConfirmedRegressions: cls.confirmedRegressions.length,
    w09CoverageGaps: cls.coverageGaps.length,
    w09CompatibilityAlerts: cls.compatibilityAlerts.length,
    evidenceDir: validated.outRel
  });
  const baseResult = {
    signal: norm.signal, exitCode,
    engineering, lineSummaries, reportSummary, resource,
    artifacts: validated.artifacts,
    evidenceDirs: [validated.outRel]
  };
  if (cls.failures.length > 0) {
    const result = Object.assign(baseResult, {
      state: 'completed', outcome: 'check-failed',
      diagnosis: `W09 真实多线巡检：发现 ${cls.failures.length} 项真实测试失败告警（线别 ${formatLineList(failuresLines)}，退出码 ${exitCode}）；按失败分类处理，不是单纯性能提示，不显示整线通过`,
      reasonCodes: ['w09-real-failure'],
      advice: '查看逐线摘要中的失败告警/测试失败定位并修复后重试新记录；当轮自动复验已按上限执行，任务完成不等于工程通过。',
      impact: '存在真实测试失败告警，不能视为通过或可交付；不阻塞其他无关任务，不授予合并。'
    });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'check-failed', exitCode, message: result.diagnosis });
    return result;
  }
  if (cls.confirmedRegressions.length > 0) {
    const result = Object.assign(baseResult, {
      state: 'completed', outcome: 'check-failed',
      diagnosis: `W09 真实多线巡检：确认性能回归 ${cls.confirmedRegressions.length} 项（线别 ${formatLineList(confirmedLines)}，退出码 ${exitCode}）；已确认回归不是未确认性能提示，不显示整线通过`,
      reasonCodes: ['w09-confirmed-regression'],
      advice: '查看逐线摘要 CPU/内存/告警与基线中位数/复验结论，定位回归后修复并重试；不把确认回归当作整线通过。',
      impact: '存在已确认性能回归，不能视为全绿/可交付；不阻塞其他无关任务，不授予合并。'
    });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'check-failed', exitCode, message: result.diagnosis });
    return result;
  }
  if (cls.coverageGaps.length > 0 || cls.compatibilityAlerts.length > 0) {
    const parts = [];
    if (cls.coverageGaps.length) parts.push(`覆盖缺口 ${cls.coverageGaps.length} 项（${formatLineList(coverageLines)}）`);
    if (cls.compatibilityAlerts.length) parts.push(`兼容性告警 ${cls.compatibilityAlerts.length} 项（${formatLineList(compatLines)}）`);
    const result = Object.assign(baseResult, {
      state: 'completed', outcome: 'insufficient',
      diagnosis: `W09 真实多线巡检：存在${parts.join('、')}（退出码 ${exitCode}），证据不足/口径不兼容不显示整线通过`,
      reasonCodes: [cls.coverageGaps.length ? 'w09-coverage-missing' : 'w09-compatibility'],
      advice: '补齐覆盖/对齐版本口径并复验后重试；缺测或兼容性告警不作为通过依据。',
      impact: '存在覆盖/兼容性缺口，不能视为通过或交付；不授予合并。'
    });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'insufficient', exitCode, message: result.diagnosis });
    return result;
  }
  if (cls.pendingSlowdowns.length > 0) {
    const result = Object.assign(baseResult, {
      state: 'completed', outcome: 'warning',
      diagnosis: `W09 真实多线巡检：存在 ${cls.pendingSlowdowns.length} 项未确认性能变慢告警（线别 ${formatLineList(pendingLines)}，退出码 ${exitCode}）；仅未确认告警按警告处理，不等同整线通过`,
      reasonCodes: ['w09-pending-slowdown'],
      advice: '查看复验结论/基线样本与逐线资源摘要；持续关注或按需复验，不把未确认告警或任务完成当作通过。',
      impact: '存在未确认性能告警待跟进；任务完成不等于工程全部通过，不授予合并。'
    });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'warning', exitCode, message: result.diagnosis });
    return result;
  }
  if (exitCode === 2 || (intOrNull(summary.alertsTotal) || 0) > 0) {
    const recoveredOnly = cls.active.length === 0;
    const result = Object.assign(baseResult, {
      state: 'completed', outcome: recoveredOnly ? 'warning' : 'warning',
      diagnosis: recoveredOnly
        ? `W09 真实多线巡检：仅有已恢复历史告警（退出码 ${exitCode}；实际日报无当前待跟进告警），不显示整线全部通过`
        : `W09 真实多线巡检：存在待跟进告警（退出码 ${exitCode}；已按实际日报类型分类，不笼统当性能提示）`,
      reasonCodes: [recoveredOnly ? 'w09-recovered-alerts' : 'w09-attention-other'],
      advice: '查看 W09 实际日报类型/逐线摘要/缺口；修复或复验后重试新记录，任务完成不等于工程通过。',
      impact: '存在告警/历史告警记录待跟进；不授予合并。'
    });
    ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'warning', exitCode, message: result.diagnosis });
    return result;
  }
  const result = Object.assign(baseResult, {
    state: 'completed', outcome: 'passed',
    diagnosis: 'W09 真实多线巡检完成（退出码 0，无待跟进告警；逐线测试/资源摘要已提取，V/T/D/W 未接入缺口保留；仅本地巡检，不代表整线/工程全部通过）',
    reasonCodes: [],
    advice: '如需交付判断请继续执行 W11 完整默认计划并查看 W10 门禁/清单；逐线测试通过仅代表 W07 小型套件，不授予合并。',
    impact: 'W09 本地多线巡检无待跟进告警；未接入线别/缺测仍为缺口，任务完成不等于工程全部通过，不授予合并。'
  });
  ctx.emit({ type: 'task-stage', stage: 'patrol', status: 'passed', exitCode: 0, message: result.diagnosis });
  return result;
}

/* ---------- W11 增量 JSONL 事件与报告提取 ---------- */

export function createW11JsonlProcessor(options = {}) {
  const events = [];
  const onEvent = typeof options.onEvent === 'function' ? options.onEvent : null;
  let final = null;
  let lineCount = 0;
  const seen = new Set();
  function handleLine(line) {
    if (typeof line !== 'string') return;
    lineCount += 1;
    if (lineCount > 500) return;
    const trimmed = line.trim();
    if (!trimmed || trimmed[0] !== '{') return;
    let parsed;
    try { parsed = JSON.parse(trimmed); } catch (error) { return; }
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return;
    if (parsed.format === 'u-aetheria-w11-final') {
      if (parsed.type === 'w11-final') final = parsed;
      return;
    }
    let key = null;
    if (parsed.runId && Number.isInteger(parsed.seq)) key = parsed.runId + ':' + parsed.seq;
    else if (typeof parsed.type === 'string') key = String(parsed.runId || '') + ':' + parsed.type + ':' + String(parsed.taskId || '') + ':' + String(parsed.attempt === undefined ? '' : parsed.attempt);
    if (key) {
      if (seen.has(key)) return;
      seen.add(key);
    }
    if (events.length < 120) {
      events.push(parsed);
      if (onEvent) { try { onEvent(parsed); } catch (error) { /* 订阅方隔离 */ } }
    }
  }
  return {
    handleLine,
    getEvents: () => events.slice(),
    getFinal: () => final,
    stats: () => ({ lineCount, events: events.length, hasFinal: Boolean(final) })
  };
}

function w11StageLabelFor(ev) {
  if (ev && typeof ev.taskId === 'string' && W11_STAGE_LABELS[ev.taskId]) return W11_STAGE_LABELS[ev.taskId];
  return null;
}

function w11StageFor(ev) {
  if (ev && typeof ev.taskId === 'string' && W11_STAGE_IDS.includes(ev.taskId)) return ev.taskId;
  return null;
}

function emitW11Event(ctx, ev, prefix) {
  if (!ev || typeof ev !== 'object') return;
  const stage = w11StageFor(ev);
  const label = w11StageLabelFor(ev);
  const type = typeof ev.type === 'string' && /^[a-z0-9-]{1,40}$/.test(ev.type) ? ev.type : 'pipeline-event';
  const exitCode = Number.isInteger(ev.exitCode) ? ev.exitCode : null;
  const durationMs = Number.isFinite(ev.durationMs) && ev.durationMs >= 0 ? Number(ev.durationMs.toFixed(3)) : null;
  let status = null;
  let msg = prefix + (label || '流水线') + ' ' + type;
  if (type === 'task-started') {
    status = 'running';
    msg = prefix + '阶段开始：' + label + (Number.isInteger(ev.attempt) ? '（尝试 ' + ev.attempt + '）' : '');
  } else if (type === 'task-queued') {
    status = 'queued';
    msg = prefix + '阶段排队：' + label;
  } else if (type === 'task-finished') {
    const st = typeof ev.status === 'string' && /^[a-z-]{1,30}$/.test(ev.status) ? ev.status : 'error';
    status = st;
    msg = prefix + '阶段结束：' + label + '（状态 ' + st + '，退出码 ' + (exitCode === null ? '—' : exitCode) + (durationMs === null ? '' : '，耗时 ' + durationMs + ' ms') + '）';
  } else if (type === 'task-skipped') {
    status = 'skipped';
    msg = prefix + '阶段跳过：' + label + '（依赖未满足或已取消）';
  } else if (type === 'task-restored') {
    const st = typeof ev.status === 'string' && /^[a-z-]{1,30}$/.test(ev.status) ? ev.status : null;
    status = st;
    msg = prefix + '复用旧运行原始结果：' + label + (st ? '（状态 ' + st + '，退出码 ' + (exitCode === null ? '—' : exitCode) + '；不重跑原始检查/巡检）' : '（不重跑原始检查/巡检）');
  } else if (type === 'task-attempt-failed') {
    status = 'retry';
    msg = prefix + '阶段尝试失败：' + label + '（状态 ' + (typeof ev.status === 'string' ? ev.status : '—') + '，退出码 ' + (exitCode === null ? '—' : exitCode) + '；将按限次重试）';
  } else if (type === 'task-retry') {
    status = 'retry';
    msg = prefix + '临时错误限次重试：' + label + (Number.isInteger(ev.attempt) ? '（第 ' + ev.attempt + ' 次尝试）' : '');
  } else if (type === 'run-started') {
    status = 'running';
    msg = prefix + '流水线开始（' + safeW12Text(ev.detail || '前台有界、离线本地', 150) + '）';
  } else if (type === 'run-finished') {
    const st = typeof ev.status === 'string' && /^[a-z-]{1,30}$/.test(ev.status) ? ev.status : null;
    status = st;
    msg = prefix + '流水线结束（状态 ' + (st || '—') + '，决策 ' + (typeof ev.reason === 'string' ? safeW12Text(ev.reason, 40) : '—') + '，退出码 ' + (exitCode === null ? '—' : exitCode) + '；仅本地建议）';
  } else if (type === 'run-canceled') {
    status = 'canceled';
    msg = prefix + '流水线已取消：子进程树已终止；清理仅限可核验归属资源（不扫描删除同前缀外部临时目录）';
  } else {
    const detail = typeof ev.detail === 'string' ? ' — ' + safeW12Text(ev.detail, 120) : '';
    msg = prefix + (label || '流水线') + '：' + type + detail;
  }
  ctx.emit({
    type: 'task-stage', stage, label, status,
    exitCode, durationMs,
    message: safeW12Text(msg, 220)
  });
}

function emitW11Events(ctx, events, prefix) {
  if (!Array.isArray(events)) return;
  events.forEach((ev) => emitW11Event(ctx, ev, prefix));
}

function readValidatedW11Receipt(outName) {
  const outRel = safeEvidenceRelative(outName);
  const receiptRel = outRel + '/w11-receipt.redacted.json';
  let file;
  try { file = readEvidenceFileChecked(EVIDENCE_ROOT, receiptRel, W11.W11_MAX_RECEIPT_BYTES); } catch (error) {
    return { artifact: null, receipt: null, error: '回执文件缺失、被链接替换或大小无效' };
  }
  const parsed = W11.w11ParseReceiptText(file.text);
  if (!parsed.ok || !parsed.receipt) return { artifact: null, receipt: null, error: '回执回读/指纹校验失败' };
  if (parsed.receipt.syntheticDemo !== false) return { artifact: null, receipt: null, error: '真实流水线回执不得为合成演示' };
  return { artifact: receiptRel, receipt: JSON.parse(JSON.stringify(parsed.receipt)), error: null };
}

function collectArtifactsIfPresent(baseRel, entries) {
  const out = {};
  for (const [key, suffix] of entries) {
    const rel = suffix ? baseRel + '/' + suffix : baseRel;
    try {
      if (!suffix) checkEvidenceChain(EVIDENCE_ROOT, rel, { kind: 'dir' });
      else checkEvidenceChain(EVIDENCE_ROOT, rel, { kind: 'file', maxBytes: 8 * 1024 * 1024 });
      out[key] = rel;
    } catch (error) { /* 未生成则不要声明 */ }
  }
  return out;
}

function w11ArtifactSummary(outName, receipt) {
  const base = safeEvidenceRelative(outName);
  const entries = [
    ['w11EvidenceDir', ''],
    ['w11Receipt', 'w11-receipt.redacted.json'],
    ['w11ReceiptMd', 'w11-receipt.redacted.md'],
    ['w11Archive', 'artifacts/archive/w11-archive.redacted.json'],
    ['w11ArchiveMd', 'artifacts/archive/w11-archive.redacted.md'],
    ['w11Checklist', 'artifacts/checklist/w11-delivery-checklist.json'],
    ['w11ChecklistMd', 'artifacts/checklist/w11-delivery-checklist.md']
  ];
  const artifacts = collectArtifactsIfPresent(base, entries);
  if (receipt && receipt.archive && receipt.archive.present && typeof receipt.archive.ref === 'string') {
    const ref = receipt.archive.ref;
    if (/^artifacts\/archive\/[a-z0-9][a-z0-9.-]{0,80}$/.test(ref)) {
      const rel = base + '/' + ref;
      try { checkEvidenceChain(EVIDENCE_ROOT, rel, { kind: 'file', maxBytes: 8 * 1024 * 1024 }); artifacts.w11Archive = rel; } catch (error) { /* 保持已有 */ }
    }
  }
  return artifacts;
}

function w11EngineeringBase(receipt, mode) {
  const r = receipt && typeof receipt === 'object' ? receipt : {};
  const s = r.summary && typeof r.summary === 'object' ? r.summary : {};
  return {
    taskMode: mode === 'resume' ? 'explicit-resume' : 'full-default-plan',
    decision: typeof r.decision === 'string' ? r.decision : null,
    exitCode: Number.isInteger(r.exitCode) ? r.exitCode : null,
    receiptFingerprint: typeof r.receiptFingerprint === 'string' ? r.receiptFingerprint : null,
    pipelineId: typeof r.pipelineId === 'string' ? r.pipelineId : null,
    receiptRunId: typeof r.runId === 'string' ? r.runId : null,
    restoredFromRunId: typeof r.restoredFromRunId === 'string' ? r.restoredFromRunId : null,
    gateDecision: typeof s.gateDecision === 'string' ? s.gateDecision : null,
    gateExitCode: Number.isInteger(s.gateExitCode) ? s.gateExitCode : null,
    checklistStatus: typeof s.checklistStatus === 'string' ? s.checklistStatus : null,
    deliveryReady: s.deliveryReady === true,
    archivePresent: s.archivePresent === true,
    tasksTotal: intOrNull(s.tasksTotal, 100),
    passed: intOrNull(s.passed, 100),
    warning: intOrNull(s.warning, 100),
    checkFailed: intOrNull(s.checkFailed, 100),
    insufficient: intOrNull(s.insufficient, 100),
    blocked: intOrNull(s.blocked, 100),
    error: intOrNull(s.error, 100),
    timedOut: intOrNull(s.timedOut, 100),
    canceled: intOrNull(s.canceled, 100),
    skipped: intOrNull(s.skipped, 100),
    restored: intOrNull(s.restored, 100),
    retries: intOrNull(s.retries, 100),
    localChecksSource: 'scripts/local_checks.py synthetic（默认计划单组真实 synthetic，不代表完整四组）',
    recommendationOnly: true
  };
}

function extractW11Summaries(receipt) {
  // W11 解析在 vm 上下文内运行，先转入主 realm 以保证对象白名单/清洗器一致（数据仍为已校验回执）。
  receipt = JSON.parse(JSON.stringify(receipt));
  const tasks = Array.isArray(receipt.tasks) ? receipt.tasks : [];
  const localTask = tasks.find((t) => t && (t.type === 'project-local-checks' || t.id === 'local-checks')) || null;
  const patrolTask = tasks.find((t) => t && (t.type === 'w09-patrol' || t.id === 'patrol')) || null;
  const gateTask = tasks.find((t) => t && (t.type === 'w10-gate' || t.id === 'gate')) || null;
  const w09Report = receipt.evidence && receipt.evidence.w09Report ? receipt.evidence.w09Report : null;
  const w10Report = receipt.evidence && receipt.evidence.w10Report ? receipt.evidence.w10Report : null;
  const localSummary = receipt.evidence && receipt.evidence.localSummary ? receipt.evidence.localSummary : null;
  let rawSummaries = [];
  if (patrolTask && patrolTask.outputs && Array.isArray(patrolTask.outputs.lineSummaries)) {
    rawSummaries = sanitizeLineSummaries(patrolTask.outputs.lineSummaries);
  }
  const merged = mergeW09ReportIntoSummaries(rawSummaries, w09Report || { alerts: [], followUpAlerts: [], knownGaps: [] });
  const lineSummaries = merged.lineSummaries;
  const findings = w10Report && Array.isArray(w10Report.findings) ? w10Report.findings : [];
  const findingMap = new Map();
  let blockedFindings = 0;
  let warningFindings = 0;
  let waivedFindings = 0;
  for (const f of findings) {
    if (!f || typeof f !== 'object') continue;
    const isWaived = f.waived === true;
    if (isWaived) waivedFindings += 1;
    else {
      const sev = f.severity || f.rawSeverity || '';
      if (sev === 'blocker') blockedFindings += 1;
      else warningFindings += 1;
    }
    const line = ['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W'].includes(f.line) ? f.line : 'W';
    const rule = typeof f.ruleId === 'string' && /^[A-Z0-9_-]{1,48}$/.test(f.ruleId) ? f.ruleId : 'FINDING';
    const sev = typeof f.severity === 'string' ? f.severity : 'unknown';
    if (!findingMap.has(line)) findingMap.set(line, new Map());
    const lm = findingMap.get(line);
    const token = rule + ':' + sev + (isWaived ? ':waived' : '');
    lm.set(token, (lm.get(token) || 0) + 1);
  }
  for (const [line, lm] of findingMap) {
    let entry = lineSummaries.find((s) => s.line === line);
    if (!entry && ['V', 'T', 'D', 'W'].includes(line)) {
      entry = lineSummaries.find((s) => s.line === line);
    }
    if (entry) entry.w10Findings = Array.from(lm.entries()).map(([k, v]) => (v > 1 ? k + 'x' + v : k)).join(',').slice(0, 180);
  }
  // W 为工作台自身验证/流水线入口，不作为被验收工程线；用 W11 本地检查状态更新 W 线摘要（非整线通过）。
  const wIndex = lineSummaries.findIndex((s) => s.line === 'W');
  const localStatusRaw = localTask && typeof localTask.status === 'string' ? localTask.status : 'error';
  const localStatus = localStatusRaw === 'passed' ? 'passed'
    : (localStatusRaw === 'check-failed' || localStatusRaw === 'blocked' || localStatusRaw === 'error' ? 'failed'
      : (localStatusRaw === 'skipped' ? 'skipped' : 'incomplete'));
  const suiteList = localSummary && Array.isArray(localSummary.suites) ? localSummary.suites.filter((x) => typeof x === 'string').slice(0, 12)
    : (localSummary && localSummary.suites && typeof localSummary.suites === 'object' ? Object.keys(localSummary.suites).slice(0, 12) : []);
  const suiteResults = localSummary && localSummary.results && typeof localSummary.results === 'object'
    ? Object.entries(localSummary.results).filter(([k, v]) => typeof k === 'string' && (typeof v === 'number' || typeof v === 'string')).map(([k, v]) => k + '=' + v).slice(0, 12).join(',')
    : '';
  const localGapsParts = [];
  if (localStatusRaw === 'insufficient') localGapsParts.push('partial-suite-scope');
  if (localSummary && localSummary.clean_commit === false) localGapsParts.push('dirty-worktree');
  if (localTask && Array.isArray(localTask.reasonCodes)) localGapsParts.push(...localTask.reasonCodes.filter((x) => typeof x === 'string' && /^[a-z0-9-]{1,40}$/.test(x)).slice(0, 6));
  const wSummary = emptyLineSummary('W', 'w11-pipeline', localStatus,
    'W 为工作台验证/流水线入口（不是被验收工程线）；状态/告警来自已校验 W11 回执，不代表 A/R/H/iOS 整线通过',
    {
      gaps: localGapsParts.slice(0, 12).join(',').slice(0, 180) || null,
      warnings: 0,
      failures: 0,
      w10Findings: (lineSummaries.find((s) => s.line === 'W') || {}).w10Findings || null
    });
  if (wIndex >= 0) lineSummaries[wIndex] = wSummary; else lineSummaries.push(wSummary);
  const finalLines = sanitizeLineSummaries(lineSummaries);
  const g = gapsSummary(w09Report || {});
  const w09Active = merged.classifications.active;
  const findingLines = Array.from(findingMap.entries()).map(([line, lm]) => line + '[' + Array.from(lm.entries()).map(([k, v]) => k + (v > 1 ? 'x' + v : '')).join(';') + ']').join(' ').slice(0, 180) || null;
  const reportSummary = sanitizeReportSummary({
    source: 'w11-validated-receipt',
    validated: true,
    localSuites: suiteList.length ? suiteList.join(',') : null,
    localResults: suiteResults || null,
    localChecksStatus: localStatusRaw,
    patrolStatus: patrolTask && typeof patrolTask.status === 'string' ? patrolTask.status : null,
    patrolExitCode: patrolTask && Number.isInteger(patrolTask.exitCode) ? patrolTask.exitCode : null,
    gateDecision: gateTask && gateTask.outputs && typeof gateTask.outputs.gateDecision === 'string' ? gateTask.outputs.gateDecision : (w10Report && typeof w10Report.decision === 'string' ? w10Report.decision : null),
    gateExitCode: gateTask && gateTask.outputs && Number.isInteger(gateTask.outputs.gateExitCode) ? gateTask.outputs.gateExitCode : (w10Report && Number.isInteger(w10Report.exitCode) ? w10Report.exitCode : null),
    findingCount: findings.length,
    blockedFindings,
    warningFindings,
    waivedFindings,
    w09AlertsTotal: w09Report && w09Report.summary ? intOrNull(w09Report.summary.alertsTotal) : null,
    w09FollowUpCount: w09Report && w09Report.summary ? intOrNull(w09Report.summary.followUpCount) : null,
    w09Failures: w09Active.filter((a) => a.type === 'failure').length,
    w09Warnings: w09Active.length - w09Active.filter((a) => a.type === 'failure').length,
    w09KnownGaps: g.knownGaps,
    w09Gaps: g.gaps,
    w10FindingsByLine: findingLines,
    notes: '来自已校验 W11 脱敏回执（w11ParseReceiptText）；逐线测试/资源来自回执 patrol 任务内嵌 W09→W07 摘要（缺失显式不虚构）；告警/失败/缺口按实际报告分类，不显示整线通过'
  });
  return { lineSummaries: finalLines, reportSummary, localTask, patrolTask, gateTask, w09Report, w10Report, findings, merged, localStatusRaw };
}

function buildW11Diagnosis(receipt, mode, exitCode, extracted) {
  const parts = [];
  if (receipt.git && receipt.git.dirty === true) parts.push('工作树脏');
  if (extracted.localTask) {
    const st = extracted.localTask.status;
    if (st === 'check-failed' || st === 'blocked' || st === 'error') parts.push('本地检查失败/阻断');
    else if (st === 'insufficient') parts.push('本地检查证据不足/缺组');
    else if (st === 'warning') parts.push('本地检查警告');
  }
  if (extracted.patrolTask) {
    const st = extracted.patrolTask.status;
    const active = extracted.merged.classifications;
    if (st === 'check-failed') {
      if (active.failures.length) parts.push('W09 真实测试失败告警');
      else if (active.confirmedRegressions.length) parts.push('W09 已确认性能回归');
      else parts.push('W09 阶段失败/确认回归');
    } else if (st === 'insufficient') parts.push('W09 覆盖/兼容性缺口');
    else if (st === 'warning') parts.push('W09 待跟进告警');
  }
  if (extracted.reportSummary) {
    if (extracted.reportSummary.blockedFindings > 0) parts.push(`门禁阻断发现 ${extracted.reportSummary.blockedFindings} 项`);
    if (extracted.reportSummary.warningFindings > 0) parts.push(`门禁警告发现 ${extracted.reportSummary.warningFindings} 项`);
  }
  if (!parts.length) parts.push(receipt.decision === 'pass' ? '必要阶段本地建议通过' : '按已校验回执决策');
  const prefix = mode === 'resume' ? 'W11 显式恢复完成' : 'W11 完整默认计划完成';
  return `${prefix}：决策 ${receipt.decision} / 退出码 ${exitCode}（${Array.from(new Set(parts)).join('、')}；仅本地建议，不授予合并）`;
}

async function runW11Pipeline(task, ctx, mode) {
  if (!ctx.artifactParentReal) {
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: '未配置安全外部 --artifact-parent（或 W11_TEST_EXTERNAL_PARENT），拒绝执行 W11 任务', reasonCodes: ['artifact-parent-not-configured'], advice: '请用安全外部目录参数启动 W12 服务后重试。', impact: '未执行；不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null };
  }
  let source = mode === 'resume' ? ctx.sourceTask : null;
  if (mode === 'resume') {
    if (!source || !source.artifacts || typeof source.artifacts.w11EvidenceDir !== 'string' || !/^evidence\/[a-z0-9][a-z0-9.-]{0,90}$/.test(source.artifacts.w11EvidenceDir)) {
      return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
    }
    const expectedDir = 'evidence/w12-' + source.id + '-w11';
    if (source.artifacts.w11EvidenceDir !== expectedDir) return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
    try { verifyTaskEvidenceOwnership(source, EVIDENCE_ROOT, { requireReceipt: true }); } catch (error) {
      return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
    }
  }
  const outName = 'w12-' + task.id + '-w11';
  if (fs.existsSync(safeEvidenceDir(outName))) {
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: 'W11 目标证据目录已存在，拒绝覆盖历史证据', reasonCodes: ['evidence-exists'], advice: '重试将生成新任务 ID 与新证据目录。', impact: '未执行；旧证据保持不变。', engineering: {}, lineSummaries: [], reportSummary: null };
  }
  const timeoutMs = ctx.limits.timeoutMs;
  const tempRoot = makeTempRoot();
  const env = buildTaskEnv(tempRoot);
  const script = path.join(WORKBENCH_ROOT, 'tools', 'w11-pipeline.mjs');
  const args = [];
  if (mode === 'resume') {
    const sourceDirName = source.artifacts.w11EvidenceDir.slice('evidence/'.length);
    args.push(script, 'resume', '--run-dir', 'evidence/' + sourceDirName, '--out-dir', safeEvidenceRelative(outName), '--config', 'data/w11-pipeline-example.json', '--artifact-parent', ctx.artifactParentReal, '--progress', 'jsonl');
  } else {
    args.push(script, 'run', '--config', 'data/w11-pipeline-example.json', '--artifact-parent', ctx.artifactParentReal, '--out-dir', safeEvidenceRelative(outName), '--progress', 'jsonl');
  }
  const prefix = mode === 'resume' ? '恢复 ' : '';
  const processor = createW11JsonlProcessor({ onEvent: (ev) => emitW11Event(ctx, ev, prefix) });
  let res;
  try {
    ctx.emit({
      type: 'task-stage', stage: null, label: mode === 'resume' ? 'W11 显式恢复' : 'W11 完整默认计划', status: 'running',
      message: mode === 'resume'
        ? '启动 W11 显式恢复：校验来源归属/指纹/时效/当前 SHA；仅复用原始检查/巡检，重跑 W10 门禁、归档与清单'
        : '启动 W11 完整默认计划：本地 synthetic 检查 + W09 主轮/复验 + W10 门禁 + 归档与清单（真实 Git，仅真实执行）'
    });
    res = await runBoundedProcess({
      command: process.execPath, args, cwd: WORKBENCH_ROOT, env, timeoutMs, signal: ctx.signal,
      maxOutputBytes: ctx.limits.maxOutputBytes, tmpDir: tempRoot, killGraceMs: 3000,
      onStdoutLine: (line) => processor.handleLine(line)
    });
  } finally {
    cleanupTempRoot(tempRoot);
  }
  const norm = normalizeProcessResult(res, ctx, timeoutMs);
  const events = processor.getEvents();
  let final = processor.getFinal();
  if (!final && typeof res.stdout === 'string') {
    const fallback = createW11JsonlProcessor();
    fallback.handleLine(res.stdout.slice(res.stdout.lastIndexOf('\n{') + 1));
    final = fallback.getFinal();
  }
  if (norm.kind === 'canceled' || norm.kind === 'timed-out' || norm.kind === 'output-limit' ||
      (norm.kind === 'exit' && (norm.exitCode === 1 || norm.exitCode === 75 || norm.exitCode === 130 || norm.exitCode === 143))) {
    cleanupOwnedW11Lock(events, final);
  }
  const receiptRead = readValidatedW11Receipt(outName);
  const artifacts = w11ArtifactSummary(outName, receiptRead.receipt);
  const engineeringBase = Object.assign({ taskMode: mode === 'resume' ? 'explicit-resume' : 'full-default-plan' }, w11EngineeringBase(receiptRead.receipt, mode));
  let extracted = null;
  if (receiptRead.receipt) {
    extracted = extractW11Summaries(receiptRead.receipt);
    engineeringBase.localChecksStatus = extracted.localTask ? extracted.localTask.status : null;
    engineeringBase.patrolStatus = extracted.patrolTask ? extracted.patrolTask.status : null;
    engineeringBase.findingCount = extracted.findings.length;
    engineeringBase.blockedFindings = extracted.reportSummary ? extracted.reportSummary.blockedFindings : null;
    engineeringBase.warningFindings = extracted.reportSummary ? extracted.reportSummary.warningFindings : null;
    engineeringBase.waivedFindings = extracted.reportSummary ? extracted.reportSummary.waivedFindings : null;
  }
  const lineSummaries = extracted ? extracted.lineSummaries : [];
  const reportSummary = extracted ? extracted.reportSummary : null;
  const resource = extracted ? buildMultiLineResource(lineSummaries, 'W11 已校验脱敏回执/逐线采集') : buildMultiLineResource([], 'W11 未取得可校验回执');
  const extraBase = { engineering: engineeringBase, artifacts, lineSummaries, reportSummary, resource };
  const evidenceDirs = Object.prototype.hasOwnProperty.call(artifacts, 'w11EvidenceDir') ? [artifacts.w11EvidenceDir] : [];
  if (norm.kind === 'canceled') {
    const result = Object.assign(baseCanceled(res, 'W11 流水线'), extraBase, { evidenceDirs });
    ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: 'canceled', message: result.diagnosis, exitCode: result.exitCode });
    return result;
  }
  if (norm.kind === 'timed-out') {
    const result = Object.assign(baseTimedOut(res, timeoutMs, mode === 'resume' ? 'W11 显式恢复' : 'W11 完整默认计划'), extraBase, { evidenceDirs });
    ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: 'timed-out', message: result.diagnosis, exitCode: result.exitCode });
    return result;
  }
  if (norm.kind === 'spawn-error') return Object.assign(baseSpawnError(res, 'W11 流水线'), { engineering: engineeringBase, lineSummaries: [], reportSummary: null });
  if (norm.kind === 'output-limit') return Object.assign(baseOutputLimit(res), extraBase, { evidenceDirs });
  const exitCode = norm.exitCode;
  if (exitCode === 130 || exitCode === 143) {
    const result = Object.assign(baseCanceled(res, 'W11 流水线'), extraBase, { evidenceDirs });
    ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: 'canceled', message: result.diagnosis, exitCode });
    return result;
  }
  if (exitCode === 1 || exitCode === 75) {
    const lockDiagnosis = exitCode === 75 ? 'W11 流水线并发重入锁被占用（退出码 75）' : 'W11 流水线执行错误（退出码 1；原始错误/路径不落盘，已脱敏）';
    const safeDiagnosis = exitCode === 75 ? lockDiagnosis : safeErrorDiagnosis(res, lockDiagnosis);
    const result = {
      state: 'error', outcome: 'error', exitCode, signal: norm.signal,
      diagnosis: safeDiagnosis + (receiptRead.receipt ? `；已保留脱敏回执（决策 ${safeW12Text(receiptRead.receipt.decision, 30)}）` : ''),
      reasonCodes: [exitCode === 75 ? 'lock-busy' : (receiptRead.receipt ? 'w11-error-receipt' : 'w11-error')],
      advice: mode === 'resume'
        ? '恢复可能因归属/指纹/时效/当前 SHA/配置变化或脏树被拒绝：请查看脱敏回执/诊断，必要时重新执行完整默认计划；不伪造恢复成功。'
        : '查看脱敏回执/阶段/逐线摘要定位失败阶段与退出码，修复后重试新记录或显式恢复；原始命令日志不落盘，不授予合并。',
      impact: 'W11 流水线未成功完成，不能视为通过或可交付；不授予合并，不影响其他无关任务与旧证据。',
      engineering: engineeringBase, artifacts, lineSummaries, reportSummary, resource, evidenceDirs
    };
    ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: 'error', message: result.diagnosis, exitCode });
    return result;
  }
  const codeMap = { 0: 'passed', 10: 'warning', 20: 'blocked', 30: 'insufficient' };
  const mapped = codeMap[exitCode];
  if (!mapped) {
    const result = {
      state: 'error', outcome: 'error', exitCode, signal: norm.signal,
      diagnosis: `W11 流水线返回未知退出码（${exitCode === null ? '—' : exitCode}），按执行错误处理（脱敏）`,
      reasonCodes: ['unknown-exit-code'],
      advice: '检查本机环境与 W11 回执；不将未知结果当作通过。',
      impact: '结果未知，不授予合并。', engineering: engineeringBase, artifacts, lineSummaries, reportSummary, resource, evidenceDirs
    };
    ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: 'error', message: result.diagnosis, exitCode });
    return result;
  }
  if (!receiptRead.receipt || !extracted) {
    const result = {
      state: 'error', outcome: 'error', exitCode, signal: norm.signal,
      diagnosis: 'W11 进程已结束但脱敏回执缺失或回读/指纹校验失败，拒绝信任结果',
      reasonCodes: ['receipt-invalid'],
      advice: '查看证据目录（如有）并重新执行完整默认计划；不伪造通过或恢复。',
      impact: '无法验证回执，不能作为通过/恢复依据；不授予合并。', engineering: engineeringBase, artifacts, lineSummaries: [], reportSummary: null, resource: buildMultiLineResource([], 'W11 未取得可校验回执'), evidenceDirs
    };
    ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: 'error', message: result.diagnosis, exitCode });
    return result;
  }
  const receipt = receiptRead.receipt;
  const diagnosis = buildW11Diagnosis(receipt, mode, exitCode, extracted);
  let advice;
  if (mapped === 'passed') advice = '本地建议通过仍不代表合并/发布/审批：需在干净完整提交上复验并查看逐线摘要/归档/清单；可按需回读校验或显式恢复。';
  else if (mapped === 'warning') advice = '存在警告/待跟进项：查看逐线测试/资源/告警摘要与 W10 门禁/清单建议，修复后重试或显式恢复；不授予合并。';
  else if (mapped === 'blocked') advice = '存在检查失败/门禁阻断：归档/清单不得交付；查看逐线失败定位/缺口、阶段与门禁建议，修复后重试新记录或按约束显式恢复；不授予合并。';
  else advice = '证据不足/缺测：不得视为通过；需补齐真实证据/W09/W10 必要阶段后重试或显式恢复；不授予合并。';
  const impact = mapped === 'passed'
    ? '仅 W11 本地建议通过；逐线摘要/任务完成不等于四组全量验收或合并/发布批准，不授予合并。'
    : (mapped === 'warning' ? '存在警告/告警待跟进，不能视为全绿；任务完成不等于工程全部通过，不授予合并。'
      : (mapped === 'blocked' ? '门禁阻断/失败或真实测试失败导致不可交付；不授予合并，但其他无关任务不被阻塞。'
        : '证据不足/缺测导致不可交付；不授予合并，任务完成不等于工程通过。'));
  const result = {
    state: 'completed', outcome: mapped, exitCode, signal: norm.signal,
    diagnosis, reasonCodes: mapped === 'passed' ? [] : ['w11-' + mapped],
    advice, impact, engineering: engineeringBase, artifacts, lineSummaries, reportSummary, resource, evidenceDirs
  };
  ctx.emit({ type: 'task-stage', stage: null, label: 'W11 流水线', status: mapped, exitCode, message: diagnosis });
  return result;
}

async function runW11Verify(task, ctx) {
  const source = ctx.sourceTask;
  if (!source || !source.artifacts || typeof source.artifacts.w11Receipt !== 'string' ||
      !new RegExp('^evidence/w12-' + source.id + '-w11/w11-receipt\\.redacted\\.json$').test(source.artifacts.w11Receipt)) {
    return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
  }
  let owned;
  try { owned = verifyTaskEvidenceOwnership(source, EVIDENCE_ROOT, { requireReceipt: true }); } catch (error) {
    if (error instanceof W12EvidenceError) return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
    return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
  }
  const receiptRel = source.artifacts.w11Receipt;
  const timeoutMs = ctx.limits.timeoutMs;
  const tempRoot = makeTempRoot();
  const env = buildTaskEnv(tempRoot);
  const script = path.join(WORKBENCH_ROOT, 'tools', 'w11-pipeline.mjs');
  const args = [script, 'verify', '--receipt', receiptRel, '--format', 'json'];
  let res;
  try {
    ctx.emit({
      type: 'task-stage', stage: 'verify', label: 'W11 只读回读校验', status: 'running',
      message: '启动 W11 只读回读校验：重算指纹与字段结构（不执行检查、不写证据；来源归属已校验）'
    });
    res = await runBoundedProcess({
      command: process.execPath, args, cwd: WORKBENCH_ROOT, env, timeoutMs, signal: ctx.signal,
      maxOutputBytes: ctx.limits.maxOutputBytes, tmpDir: tempRoot, killGraceMs: 3000
    });
  } finally {
    cleanupTempRoot(tempRoot);
  }
  const norm = normalizeProcessResult(res, ctx, timeoutMs);
  if (norm.kind === 'canceled') {
    const result = baseCanceled(res, 'W11 只读回读校验');
    ctx.emit({ type: 'task-stage', stage: 'verify', status: 'canceled', message: result.diagnosis });
    return Object.assign(result, { lineSummaries: [], reportSummary: null });
  }
  if (norm.kind === 'timed-out') {
    const result = baseTimedOut(res, timeoutMs, 'W11 只读回读校验');
    ctx.emit({ type: 'task-stage', stage: 'verify', status: 'timed-out', message: result.diagnosis });
    return Object.assign(result, { lineSummaries: [], reportSummary: null });
  }
  if (norm.kind === 'spawn-error') return Object.assign(baseSpawnError(res, 'W11 只读回读校验'), { lineSummaries: [], reportSummary: null });
  if (norm.kind === 'output-limit') return Object.assign(baseOutputLimit(res), { lineSummaries: [], reportSummary: null });
  const exitCode = norm.exitCode;
  if (exitCode === 0) {
    let out = null;
    try { out = JSON.parse(res.stdout || ''); } catch (error) { out = null; }
    if (!out || out.ok !== true || typeof out.receiptFingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(out.receiptFingerprint)) {
      const result = {
        state: 'error', outcome: 'error', exitCode: 0, signal: norm.signal,
        diagnosis: 'W11 回读校验命令退出码 0 但输出缺少有效指纹，拒绝信任（已脱敏）',
        reasonCodes: ['verify-output-invalid'],
        advice: '重新执行完整默认计划或使用可信回执重试校验。',
        impact: '回读结果不可信，不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null
      };
      ctx.emit({ type: 'task-stage', stage: 'verify', status: 'error', message: result.diagnosis });
      return result;
    }
    // 回读成功后再核验来源归属/链接并重新解析回执，防止校验期间被替换；提取逐线/报告摘要。
    let freshOwned;
    try { freshOwned = verifyTaskEvidenceOwnership(source, EVIDENCE_ROOT, { requireReceipt: true }); } catch (error) {
      ctx.emit({ type: 'task-stage', stage: 'verify', status: 'error', message: '回读后来源证据归属/链接复检失败，拒绝信任' });
      return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
    }
    const parsedReceipt = freshOwned.receipt || owned.receipt;
    const extracted = extractW11Summaries(parsedReceipt);
    const lineSummaries = extracted.lineSummaries;
    const reportSummary = extracted.reportSummary;
    const resource = buildMultiLineResource(lineSummaries, 'W11 回读校验（来源回执任务后汇总）');
    resource.basis = '只读回读校验；CPU/内存来自来源 W11 已校验回执的逐线任务后汇总（非本次执行、非实时采样）；W12 监督耗时为本次校验墙钟';
    resource.note = '本次回读校验只读取并重算来源回执指纹/结构，不执行检查/巡检，不产生新的实时采样；资源摘要来自来源回执中已校验的任务后 W07 rusage 汇总。';
    const summary = out.summary && typeof out.summary === 'object' ? out.summary : {};
    const engineering = {
      verified: true,
      verifiedFormat: typeof out.format === 'string' ? out.format : null,
      verifiedVersion: typeof out.formatVersion === 'string' ? out.formatVersion : null,
      decision: typeof out.decision === 'string' ? out.decision : null,
      exitCode: Number.isInteger(out.exitCode) ? out.exitCode : null,
      receiptFingerprint: out.receiptFingerprint,
      verifiedRunId: typeof out.runId === 'string' ? out.runId : null,
      pipelineId: typeof out.pipelineId === 'string' ? out.pipelineId : null,
      syntheticDemo: out.syntheticDemo === true,
      gateDecision: typeof summary.gateDecision === 'string' ? summary.gateDecision : null,
      gateExitCode: Number.isInteger(summary.gateExitCode) ? summary.gateExitCode : null,
      checklistStatus: typeof summary.checklistStatus === 'string' ? summary.checklistStatus : null,
      deliveryReady: summary.deliveryReady === true,
      archivePresent: summary.archivePresent === true,
      tasksTotal: intOrNull(summary.tasksTotal, 100),
      passed: intOrNull(summary.passed, 100),
      warning: intOrNull(summary.warning, 100),
      checkFailed: intOrNull(summary.checkFailed, 100),
      insufficient: intOrNull(summary.insufficient, 100),
      blocked: intOrNull(summary.blocked, 100)
    };
    const result = {
      state: 'completed', outcome: 'passed', exitCode: 0, signal: norm.signal,
      diagnosis: 'W11 回执回读校验通过：格式、字段与指纹一致，且来源证据归属/无链接复检通过（只读校验，不重新执行任务，不授予合并）',
      reasonCodes: [],
      advice: '可将该回执导出后在 W11 离线工作台查看；逐线/告警/缺口来自来源已校验回执；如需更新门禁/清单请执行显式恢复或重新运行完整默认计划。',
      impact: '仅证明来源回执完整可读且归属正确；任务完成不等于工程全部通过，不授予合并。',
      engineering, lineSummaries, reportSummary, resource
    };
    ctx.emit({ type: 'task-stage', stage: 'verify', status: 'passed', exitCode: 0, message: result.diagnosis });
    return result;
  }
  const safeDiagnosis = exitCode === 1
    ? 'W11 回执回读校验失败：回执被篡改、损坏或字段/指纹不一致（退出码 1，拒绝信任）'
    : safeErrorDiagnosis(res, 'W11 回执回读校验失败（退出码 ' + (exitCode === null ? '—' : exitCode) + '；已脱敏）');
  const result = {
    state: 'error', outcome: 'error', exitCode, signal: norm.signal,
    diagnosis: safeDiagnosis,
    reasonCodes: exitCode === 1 ? ['receipt-invalid'] : ['verify-error'],
    advice: '拒绝信任该回执；重新执行完整默认计划或从可信旧证据恢复，不把失败包装为通过。',
    impact: '回读校验失败，不能作为通过/恢复/交付依据；不授予合并。',
    engineering: {}, lineSummaries: [], reportSummary: null
  };
  ctx.emit({ type: 'task-stage', stage: 'verify', status: 'error', message: result.diagnosis, exitCode });
  return result;
}

export async function runW12Task(task, ctx = {}) {
  if (!task || typeof task !== 'object' || !ctx || !ctx.limits) {
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: 'W12 执行上下文无效（已脱敏）', reasonCodes: ['invalid-context'], advice: '重试新记录。', impact: '未执行；不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null };
  }
  try {
    if (task.action === 'run-line') return await runLineProfile(task, ctx);
    if (task.action === 'run-patrol') return await runPatrol(task, ctx);
    if (task.action === 'run-w11-full') return await runW11Pipeline(task, ctx, 'run');
    if (task.action === 'w11-resume') return await runW11Pipeline(task, ctx, 'resume');
    if (task.action === 'w11-verify') return await runW11Verify(task, ctx);
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: '未知预定义动作（拒绝执行）', reasonCodes: ['unknown-action'], advice: '仅支持预定义动作。', impact: '未执行；不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null };
  } catch (error) {
    if (error instanceof W12Error) {
      return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: error.safeMessage, reasonCodes: [error.code], advice: '检查服务配置与来源任务后重试新记录。', impact: '未完成；不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null };
    }
    if (error instanceof W12EvidenceError) {
      return Object.assign(baseOwnershipRejected(), { lineSummaries: [], reportSummary: null });
    }
    const code = error && typeof error.code === 'string' && /^[a-z0-9-]{1,40}$/.test(error.code) ? error.code : 'runner-error';
    return { state: 'error', outcome: 'error', exitCode: null, signal: null, diagnosis: 'W12 执行器发生脱敏错误（未保存原始错误/路径/日志）', reasonCodes: [code], advice: '可重试新记录；不伪造结果。', impact: '未完成；不授予合并。', engineering: {}, lineSummaries: [], reportSummary: null };
  }
}

export const W12_RUNNER_CONSTANTS = Object.freeze({ WORKBENCH_ROOT, REPO_ROOT, EVIDENCE_ROOT });
