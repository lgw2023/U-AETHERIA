/*
 * W09 无人值守本地分线巡检与告警 CLI
 * - 默认执行一次显式前台真实巡检（W07 白名单采集 -> W08 脱敏档案/质量 -> W09 状态/告警/日报）；
 * - 支持有界 runs/interval/timeout/retests、串行限频、取消清理、同任务锁防并发重入；
 * - 支持 --from 延续上次脱敏状态；支持离线回放（W08 档案或既有 W09 状态）与合成演示（严格隔离、不实际执行）；
 * - 只写入 spikes/workbench/evidence 下的新子目录（暂存后原子重命名，不覆盖既有证据）；
 * - 不使用网络、不安装常驻任务、不执行输入命令；Git 版本只读查询固定参数。
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { loadWorkbenchCore } from './w04-receipt.mjs';
import { WORKBENCH_ROOT, EVIDENCE_ROOT, SafeCliError, failSafe } from './w06-safe-io.mjs';
import { resolveSafeNewEvidenceDir, resolveRealEvidenceRoot, readExplicitRegularFile, safeCliMessage } from './w08-io.mjs';
import { collectRound, createRealExecutor, validateCollectorRuntimeTimeout, REPO_ROOT } from './w07-collector.mjs';

const core = loadWorkbenchCore();

const USAGE = `W09 无人值守本地分线巡检与告警（前台、有限、脱敏）
用法：
  node spikes/workbench/tools/w09-patrol.mjs [选项]

模式：
  默认（--mode real）：显式前台真实巡检，只运行 W07 白名单采集，复用 W08 脱敏档案/质量与 W09 状态/告警逻辑。
  --mode replay：离线回放，不执行采集；需且仅需 --archive <W08 档案.json> 或 --state <W09 状态.json> 之一。
  --mode synthetic：生成合成演示状态与日报（模拟复验，非真实执行，严格与实测隔离）。

常用选项：
  --runs <1..8>          真实模式巡检次数，默认 1（一次运行）
  --interval-ms <毫秒>  真实模式多轮巡检显式间隔（100..600000）；--runs > 1 时必须指定
  --timeout-ms <毫秒>   W07 单轮采集超时（500..60000），默认 30000
  --retests <0..2>      真实模式当轮发现异常时最多实际复验采集次数，默认 1（不递归触发；每次复验前重新判定异常是否仍需要复采）
  --baseline-sha <完整SHA> 真实模式显式授权跨干净 Git 提交比较：必须与状态固定基线完整提交精确匹配，且基线与当前工作树均干净；仍校验目标/配置/资源口径（默认不自动信任脏树/未知版本）
  --from <状态.json>    延续上次 W09 脱敏状态（真实模式仅接受非合成状态；回放 --archive 可沿用）
  --out-dir <evidence/新目录> 指定 evidence 下新子目录；不指定则自动生成 w09-patrol-<UTC时间>-<随机>
  --date <YYYY-MM-DD>   指定 UTC 日报日（默认最新巡检日；无记录日如实显示数据缺口）
  --task-id <id>        同任务互斥锁标识（小写字母/数字/连字符，默认 default）
  --mode <real|replay|synthetic> 运行模式
  --archive <档案.json> 回放用 W08 档案（--mode replay）
  --state <状态.json>   回放/重导报告用 W09 状态（--mode replay）
  --help, -h            显示本说明

退出码：
  0   巡检/回放/演示完成且无真实待跟进告警（离线回放/合成演示不冒充真实执行）
  2   完成且存在真实待跟进告警（报告/状态已写入）
  1   参数、输入校验、状态/IO/基线错误（不写出半成品，既有证据不变）
  75  同一 task-id 已有巡检进程持有任务锁（并发重入被拒绝）
  130/143  被 SIGINT/SIGTERM 取消（清理子进程、暂存与任务锁，不发布半成品）

说明：
  - 只写入 spikes/workbench/evidence 真实目录下的新子目录，不覆盖既有证据；日志/状态脱敏不含原始测试名、路径或命令。
  - 日期按 UTC（YYYY-MM-DD）汇总；未运行区间显示数据缺口；不宣称连续在线观测。
  - 基线需连续 3 轮完整兼容通过样本后固定并跨运行保持；性能用基线中位数及相对+绝对双阈值，单次异常仅待确认。
  - 自动复验仅针对当轮异常且最多 2 次实际采集；每次复验前重新判定是否仍需复采，异常已消退/不兼容即停止剩余复验；保留初判与复验结果，复验通过不抹除测试失败初判，复验中不相关失败仍保留当前告警（不悄悄当全绿）。
  - 每轮（含复验）采集前后重新读取 Git 提交与脏状态；若采集期间版本变动则本轮不可靠并安全停止（不写出半成品）；跨提交比较仅在显式 --baseline-sha 完整匹配固定基线且两边干净时允许，并仍校验目标/配置/资源口径。
  - 缺测、不兼容、跳过、空结果、超时、未接入线别均不作为恢复依据；不兼容版本/口径下仍保留实际当前失败/缺测告警与限次复验，但不做对比/恢复/性能结论；W08 项目 summary 与分线告警语义隔离。
`;

class W09LockBusyError extends Error {
  constructor() {
    super('W09 lock busy');
    this.code = 'W09_LOCK_BUSY';
  }
}

class W09CancelledError extends Error {
  constructor() {
    super('W09 cancelled');
    this.code = 'W09_CANCELLED';
  }
}

const cleanupState = {
  lockPath: null,
  tempDirs: new Set(),
  activeChildren: new Set(),
  abortListeners: new Set(),
  aborted: false,
  runtime: null
};

function cleanupAllSync() {
  cleanupState.activeChildren.forEach((child) => {
    if (!child || !child.pid) return;
    try { process.kill(-child.pid, 'SIGKILL'); } catch (error) {
      try { child.kill('SIGKILL'); } catch (inner) { /* 已退出 */ }
    }
  });
  cleanupState.activeChildren.clear();
  cleanupState.tempDirs.forEach((dir) => {
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  });
  cleanupState.tempDirs.clear();
  if (cleanupState.lockPath) {
    try { fs.unlinkSync(cleanupState.lockPath); } catch (error) { /* 已清理 */ }
    cleanupState.lockPath = null;
  }
}

function installSignalHandlers() {
  const handler = (signal) => {
    cleanupState.aborted = true;
    if (cleanupState.runtime) cleanupState.runtime.aborted = true;
    cleanupState.abortListeners.forEach((fn) => { try { fn(); } catch (error) { /* 已取消 */ } });
    cleanupAllSync();
    process.stderr.write('W09 巡检已取消（已清理子进程、暂存与任务锁）\n');
    process.exit(signal === 'SIGINT' ? 130 : 143);
  };
  process.on('SIGINT', () => handler('SIGINT'));
  process.on('SIGTERM', () => handler('SIGTERM'));
}

function acquireTaskLock(taskId) {
  const realEvidence = resolveRealEvidenceRoot();
  const lockName = '.w09-patrol-lock-' + taskId + '.json';
  const lockPath = path.join(realEvidence, lockName);
  let fd = null;
  try {
    fd = fs.openSync(lockPath, 'wx', 0o600);
    fs.writeFileSync(fd, JSON.stringify({ format: 'u-aetheria-w09-lock', taskId: taskId, startedAt: new Date().toISOString() }) + '\n');
  } catch (error) {
    if (fd !== null) { try { fs.closeSync(fd); } catch (inner) { /* 已关闭 */ } }
    if (error && error.code === 'EEXIST') throw new W09LockBusyError();
    if (error && error.code === 'ELOOP') failSafe('任务锁路径异常（拒绝符号链接）');
    failSafe('无法创建任务锁（已中止，未修改证据）');
  } finally {
    if (fd !== null) { try { fs.closeSync(fd); } catch (error) { /* 已关闭 */ } }
  }
  cleanupState.lockPath = lockPath;
  return lockPath;
}

function createTempDir(prefix) {
  const realEvidence = resolveRealEvidenceRoot();
  let dir;
  try {
    dir = fs.mkdtempSync(path.join(realEvidence, prefix));
    try { fs.chmodSync(dir, 0o700); } catch (error) { /* 受 evidence 权限约束 */ }
  } catch (error) {
    failSafe('无法创建暂存目录（未修改既有证据）');
  }
  cleanupState.tempDirs.add(dir);
  return dir;
}

function removeTempDir(dir) {
  if (!dir) return;
  cleanupState.tempDirs.delete(dir);
  try { fs.rmSync(dir, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
}

function isDayString(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const ms = Date.parse(value + 'T00:00:00.000Z');
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value;
}

function parseIntegerFlag(flag, value, min, max, label) {
  if (typeof value !== 'string' || !/^[0-9]{1,6}$/.test(value)) failSafe(label + '无效');
  const n = Number(value);
  if (!Number.isInteger(n) || n < min || n > max) failSafe(label + '无效');
  return n;
}

function parseArgs(argv) {
  if (argv.length === 0) {
    return { help: false, mode: 'real', runs: 1, intervalMs: null, intervalSeen: false, timeoutMs: 30000, retests: 1, retestsSeen: false, baselineSha: null, from: null, outDir: null, date: null, taskId: 'default', archive: null, state: null, seen: new Set() };
  }
  if (argv.length === 1 && (argv[0] === '--help' || argv[0] === '-h' || argv[0] === 'help')) return { help: true };
  const args = {
    help: false, mode: 'real', runs: 1, intervalMs: null, intervalSeen: false,
    timeoutMs: 30000, retests: 1, retestsSeen: false, baselineSha: null,
    from: null, outDir: null, date: null, taskId: 'default', archive: null, state: null, seen: new Set()
  };
  const valued = ['--mode', '--runs', '--interval-ms', '--timeout-ms', '--retests', '--baseline-sha', '--from', '--out-dir', '--date', '--task-id', '--archive', '--state'];
  for (let i = 0; i < argv.length; i += 1) {
    let arg = argv[i];
    if (arg === '--help' || arg === '-h') return { help: true };
    let value = null;
    if (arg.includes('=')) {
      const idx = arg.indexOf('=');
      value = arg.slice(idx + 1);
      arg = arg.slice(0, idx);
    }
    if (!valued.includes(arg)) failSafe('包含未知参数或位置参数');
    if (args.seen.has(arg)) failSafe('参数重复：' + arg);
    args.seen.add(arg);
    if (value === null) {
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('参数缺少取值：' + arg);
      value = argv[i + 1];
      i += 1;
    }
    if (value.length === 0 || value.length > 1024 || value.includes('\0')) failSafe('参数取值无效：' + arg);
    if (arg === '--mode') {
      if (value !== 'real' && value !== 'replay' && value !== 'synthetic') failSafe('运行模式无效（仅支持 real/replay/synthetic）');
      args.mode = value;
    } else if (arg === '--runs') {
      args.runs = parseIntegerFlag(arg, value, 1, 8, '巡检次数');
    } else if (arg === '--interval-ms') {
      args.intervalMs = parseIntegerFlag(arg, value, 100, 600000, '巡检间隔');
      args.intervalSeen = true;
    } else if (arg === '--timeout-ms') {
      args.timeoutMs = validateCollectorRuntimeTimeout(value);
    } else if (arg === '--retests') {
      args.retests = parseIntegerFlag(arg, value, 0, 2, '复验次数');
      args.retestsSeen = true;
    } else if (arg === '--baseline-sha') {
      if (!/^[0-9a-fA-F]{40}$/.test(value) && !/^[0-9a-fA-F]{64}$/.test(value)) {
        failSafe('基线提交 SHA 无效（需完整 40/64 位十六进制，不接受短前缀）');
      }
      args.baselineSha = value.toLowerCase();
    } else if (arg === '--from') args.from = value;
    else if (arg === '--out-dir') args.outDir = value;
    else if (arg === '--date') {
      if (!isDayString(value)) failSafe('日期参数无效（需有效 UTC YYYY-MM-DD）');
      args.date = value;
    } else if (arg === '--task-id') {
      if (!/^[a-z0-9][a-z0-9-]{0,31}$/.test(value)) failSafe('任务锁标识无效（需小写字母/数字/连字符，1–32 字符）');
      args.taskId = value;
    } else if (arg === '--archive') args.archive = value;
    else if (arg === '--state') args.state = value;
  }
  if (args.mode === 'real') {
    if (args.archive || args.state) failSafe('真实模式不接受 --archive/--state（离线回放请用 --mode replay）');
    if (args.runs > 1 && !args.intervalSeen) failSafe('多轮巡检必须显式指定 --interval-ms（限频）');
    if (args.date !== null && !isDayString(args.date)) failSafe('日期参数无效');
  } else if (args.mode === 'replay') {
    if (args.baselineSha) failSafe('回放模式不接受 --baseline-sha（回放/未绑定版本不得冒充跨提交比较）');
    if (args.from && args.state) failSafe('--from 仅可与 --archive 联用，不能与 --state 同时指定');
    if (!args.archive && !args.state) failSafe('回放模式需指定 --archive 或 --state');
    if (args.archive && args.state) failSafe('回放模式 --archive 与 --state 必须二选一');
    if (args.runs !== 1 || args.intervalSeen || args.timeoutMs !== 30000 || args.retestsSeen) {
      failSafe('回放模式不接受 --runs/--interval-ms/--timeout-ms/--retests');
    }
  } else {
    if (args.baselineSha) failSafe('合成演示模式不接受 --baseline-sha（合成版本不绑定真实提交）');
    if (args.from || args.archive || args.state) failSafe('合成演示模式不接受外部状态/档案（严格隔离）');
    if (args.runs !== 1 || args.intervalSeen || args.timeoutMs !== 30000 || args.retestsSeen) {
      failSafe('合成演示模式不接受 --runs/--interval-ms/--timeout-ms/--retests（模拟复验不实际执行）');
    }
  }
  return args;
}

function safeCoreFailure(result, fallback) {
  if (result && Array.isArray(result.errors) && result.errors.length > 0 && result.errors[0] && typeof result.errors[0].message === 'string') {
    const msg = result.errors[0].message;
    if (/^[\u4e00-\u9fffA-Za-z0-9（）：:、，,\s.\-–—0-9]{1,160}$/.test(msg)) failSafe(msg);
  }
  failSafe(fallback);
}

function loadStateInput(filePath, label) {
  const text = readExplicitRegularFile(filePath, core.W09_MAX_STATE_BYTES, label || 'W09 巡检状态');
  const parsed = core.parseW09StateText(text);
  if (!parsed.ok) safeCoreFailure(parsed, 'W09 巡检状态校验未通过（脱敏错误）');
  return parsed.state;
}

function loadArchiveInput(filePath) {
  const text = readExplicitRegularFile(filePath, core.W08_MAX_ARCHIVE_BYTES, 'W08 档案');
  const parsed = core.parseW08ArchiveText(text);
  if (!parsed.ok) failSafe('W08 档案校验未通过（脱敏错误）');
  return parsed.archive;
}

function readGitVersion() {
  const capturedAt = new Date().toISOString();
  try {
    const commitOut = execFileSync('git', ['-C', REPO_ROOT, 'rev-parse', 'HEAD'], {
      encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true
    });
    const commit = String(commitOut || '').trim();
    if (!/^[0-9a-f]{40}$/.test(commit)) return core.w09VersionFromGit(null, null, capturedAt);
    const statusOut = execFileSync('git', ['-C', REPO_ROOT, 'status', '--porcelain', '--untracked-files=normal'], {
      encoding: 'utf8', timeout: 5000, stdio: ['ignore', 'pipe', 'pipe'], windowsHide: true, maxBuffer: 4 * 1024 * 1024
    });
    return core.w09VersionFromGit(commit, String(statusOut || '').length > 0, capturedAt);
  } catch (error) {
    return core.w09VersionFromGit(null, null, capturedAt);
  }
}

function sameVersionIdentity(a, b) {
  if (!a || !b) return false;
  return a.source === b.source && a.gitAvailable === b.gitAvailable &&
    a.gitCommit === b.gitCommit && a.gitDirty === b.gitDirty;
}

function validateCrossBaselinePrecondition(args, state, version) {
  if (!args.baselineSha) return;
  const currentClean = version && version.source === 'git-worktree' && version.gitAvailable === true &&
    version.gitDirty === false && typeof version.gitCommit === 'string';
  if (!currentClean) failSafe('跨提交比较要求当前工作树干净且 Git 版本可用（拒绝脏树或未知版本）');
  if (state && state.baseline) {
    const baseVersion = state.baseline.version;
    const baseClean = baseVersion && baseVersion.source === 'git-worktree' && baseVersion.gitAvailable === true &&
      baseVersion.gitDirty === false && typeof baseVersion.gitCommit === 'string';
    if (!baseClean) failSafe('跨提交比较要求固定基线来自干净且可验证的 Git 提交');
    if (baseVersion.gitCommit !== args.baselineSha) failSafe('指定基线提交 SHA 与状态固定基线不一致（需完整精确匹配）');
    if (state.baseline.status !== 'fixed' && version.gitCommit !== args.baselineSha) {
      failSafe('固定基线尚未完成时不允许切换提交比较');
    }
  } else if (version.gitCommit !== args.baselineSha) {
    failSafe('当前尚无固定基线，指定 --baseline-sha 必须与当前干净提交一致');
  }
}

function resolveOutputTarget(args) {
  if (args.outDir) {
    const resolved = resolveSafeNewEvidenceDir(args.outDir);
    return resolved.targetDir;
  }
  const stamp = new Date().toISOString().replace(/[-:]/g, '').replace(/\.\d{3}Z$/, 'Z');
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const suffix = crypto.randomBytes(3).toString('hex');
    const candidate = path.join(EVIDENCE_ROOT, 'w09-patrol-' + stamp + '-' + suffix);
    try {
      const resolved = resolveSafeNewEvidenceDir(candidate);
      return resolved.targetDir;
    } catch (error) {
      if (attempt === 4) throw error;
    }
  }
  failSafe('无法生成新的 W09 输出目录');
}

function waitInterruptible(ms) {
  return new Promise((resolve, reject) => {
    if (cleanupState.aborted) { reject(new W09CancelledError()); return; }
    if (ms <= 0) { resolve(); return; }
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      cleanupState.abortListeners.delete(onAbort);
      resolve();
    }, ms);
    function onAbort() {
      if (settled) return;
      settled = true;
      cleanupState.abortListeners.delete(onAbort);
      clearTimeout(timer);
      reject(new W09CancelledError());
    }
    cleanupState.abortListeners.add(onAbort);
  });
}

function writeOutputDirectory(targetDir, files) {
  const stageDir = createTempDir('.w09-tmp-');
  try {
    for (const item of files) {
      const target = path.join(stageDir, item.name);
      const expectedBytes = Buffer.byteLength(item.text, 'utf8');
      if (item.maxBytes && expectedBytes > item.maxBytes) failSafe('巡检输出超过字节上限（已清理暂存，未写出）');
      fs.writeFileSync(target, item.text, { flag: 'wx', mode: 0o600 });
      try { fs.chmodSync(target, 0o600); } catch (error) { /* 0600 已尽力设置 */ }
      const stat = fs.statSync(target);
      if (stat.size !== expectedBytes) failSafe('巡检输出字节校验失败（已清理暂存，未写出）');
      const readBack = fs.readFileSync(target, 'utf8');
      if (readBack !== item.text) failSafe('巡检输出回读校验失败（已清理暂存，未写出）');
    }
    let exists = true;
    try { fs.lstatSync(targetDir); } catch (error) { if (error && error.code === 'ENOENT') exists = false; }
    if (exists) failSafe('输出目录已存在（拒绝覆盖历史证据）');
    try {
      fs.renameSync(stageDir, targetDir);
    } catch (error) {
      if (error && (error.code === 'EEXIST' || error.code === 'ENOTEMPTY')) failSafe('输出目录已存在（拒绝覆盖历史证据）');
      failSafe('输出目录发布失败（已清理暂存，未留下半成品）');
    }
    cleanupState.tempDirs.delete(stageDir);
  } catch (error) {
    removeTempDir(stageDir);
    if (error instanceof SafeCliError) throw error;
    failSafe('写入巡检输出失败（已清理暂存目录，未留下半成品）');
  }
}

function buildOutputPayload(state, day) {
  const builtReport = core.w09BuildDailyReport(state, day);
  if (!builtReport.ok) safeCoreFailure(builtReport, 'W09 日报生成失败（脱敏错误）');
  const report = builtReport.report;
  const stateText = core.w09SerializeState(state);
  const reportJson = core.w09SerializeDailyReportJson(report);
  const reportMarkdown = core.w09RenderDailyMarkdown(report);
  if (stateText === null || reportJson === null || reportMarkdown === null) failSafe('W09 状态或日报序列化失败（脱敏错误）');
  const stateBytes = Buffer.byteLength(stateText, 'utf8');
  const reportBytes = Buffer.byteLength(reportJson, 'utf8');
  const markdownBytes = Buffer.byteLength(reportMarkdown, 'utf8');
  const maxStateBytes = typeof core.W09_MAX_STATE_BYTES === 'number' ? core.W09_MAX_STATE_BYTES : 2 * 1024 * 1024;
  const maxReportBytes = typeof core.W09_MAX_REPORT_BYTES === 'number' ? core.W09_MAX_REPORT_BYTES : 6 * 1024 * 1024;
  if (stateBytes > maxStateBytes) failSafe('W09 状态实际写出字节超过 2 MiB 上限（脱敏错误）');
  if (reportBytes > maxReportBytes || markdownBytes > maxReportBytes) failSafe('W09 日报实际写出字节超过 6 MiB 上限（脱敏错误）');
  const stateReadback = core.parseW09StateText(stateText);
  if (!stateReadback.ok) failSafe('W09 状态写出前回读校验失败（脱敏错误）');
  const reportReadback = core.parseW09DailyReportText(reportJson);
  if (!reportReadback.ok) failSafe('W09 日报写出前回读校验失败（脱敏错误）');
  const names = core.w09DailyReportFileNames(day);
  if (!names) failSafe('W09 日报日期无效');
  return {
    state,
    report,
    stateText,
    reportJson,
    reportMarkdown,
    names,
    fileBytes: { state: stateBytes, markdown: markdownBytes, json: reportBytes },
    files: [
      { name: names.state, text: stateText, maxBytes: maxStateBytes },
      { name: names.markdown, text: reportMarkdown, maxBytes: maxReportBytes },
      { name: names.json, text: reportJson, maxBytes: maxReportBytes }
    ]
  };
}

function safeLineSummaryText(value, maxLen) {
  const limit = typeof maxLen === 'number' && maxLen > 0 ? maxLen : 160;
  const text = String(value === undefined || value === null ? '' : value)
    .replace(/[\u0000-\u001f\u007f]/g, ' ')
    .replace(/[<>`]/g, '\'')
    .replace(/\s+/g, ' ')
    .trim();
  return text.length > limit ? text.slice(0, limit - 1) + '…' : text;
}

// 向后兼容可选字段：从最近一次真实 W07 回执提取逐线摘要（仅安全数值/枚举/固定脱敏字段），
// 不改变 W09 状态/日报格式、不参与 W09 告警/基线判定；供上层 W12 展示与校验使用。
function summarizeW07LinesForResult(receipt) {
  const lines = receipt && receipt.meta && receipt.meta.w07 && Array.isArray(receipt.meta.w07.lines)
    ? receipt.meta.w07.lines : [];
  const out = [];
  for (const line of lines) {
    if (!line || typeof line !== 'object') continue;
    if (!['A', 'R', 'H', 'iOS'].includes(line.line)) continue;
    if (line.sourceType !== 'redacted-local') continue;
    const tests = line.tests && typeof line.tests === 'object' ? line.tests : {};
    const res = line.resource && typeof line.resource === 'object' ? line.resource : {};
    const summary = res.available === true && res.summary && typeof res.summary === 'object' ? res.summary : null;
    const failedTests = Array.isArray(line.testRecords)
      ? line.testRecords.filter((t) => t && t.status === 'failed' && typeof t.id === 'string' && /^[A-Za-z0-9_-]{1,32}$/.test(t.id))
        .map((t) => t.id).slice(0, 12).join(',')
      : '';
    const gaps = Array.isArray(line.gaps)
      ? line.gaps.map((g) => (g && typeof g.code === 'string' && /^[a-z0-9-]{1,40}$/.test(g.code) ? g.code : '')).filter(Boolean).slice(0, 12).join(',')
      : '';
    const intOrNull = (v) => (Number.isInteger(v) && v >= 0 && v <= 1000000 ? v : null);
    const numOrNull = (v) => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : null);
    out.push({
      line: line.line,
      source: 'w07-profile',
      status: typeof line.status === 'string' ? safeLineSummaryText(line.status, 40) : 'unknown',
      cause: typeof line.cause === 'string' ? safeLineSummaryText(line.cause, 40) : 'unknown',
      testsTotal: intOrNull(tests.total),
      testsPassed: intOrNull(tests.passed),
      testsFailed: intOrNull(tests.failed),
      testsSkipped: intOrNull(tests.skipped),
      durationMs: numOrNull(line.durationMs),
      exitCode: Number.isInteger(line.exitCode) ? line.exitCode : null,
      failedTests: failedTests || null,
      gaps: gaps || null,
      resourceAvailable: res.available === true,
      cpuAvgPct: summary ? numOrNull(summary.cpuAvgPct) : null,
      memoryPeakMB: summary ? numOrNull(summary.memoryPeakMB) : null,
      cpuTimeMs: summary ? numOrNull(summary.cpuTimeMs) : null,
      logicalCpus: intOrNull(res.logicalCpus),
      cpuBasis: typeof res.cpuBasis === 'string' ? safeLineSummaryText(res.cpuBasis, 80) : null,
      rssUnit: typeof res.rssUnit === 'string' ? safeLineSummaryText(res.rssUnit, 20) : null,
      resourceScope: typeof res.scope === 'string' ? safeLineSummaryText(res.scope, 80) : null,
      resourceMethod: typeof res.method === 'string' ? safeLineSummaryText(res.method, 80) : null
    });
  }
  return out;
}

function summarizeResult(args, state, payload, extra) {
  const report = payload.report;
  const files = {
    state: payload.names.state,
    markdown: payload.names.markdown,
    json: payload.names.json
  };
  const currentFollowUp = report.summary.followUpCount;
  const synthetic = state.synthetic === true;
  const attention = !synthetic && currentFollowUp > 0;
  const exitCode = attention ? 2 : 0;
  const baselineVersion = report.baseline.version;
  const result = {
    ok: true,
    command: 'patrol',
    mode: args.mode,
    synthetic: synthetic,
    executed: args.mode === 'real',
    attention: attention,
    exitCode: exitCode,
    day: report.day,
    timezone: report.timezone,
    asOfMode: report.asOfMode,
    asOfCutoff: report.asOfCutoff,
    historyRestorable: report.historyRestorable,
    historyRestoreIssues: report.historyRestoreIssues,
    unrestorableAlertCount: report.unrestorableAlertCount,
    stateSnapshotNote: report.stateSnapshotNote,
    sourceMode: report.sourceMode,
    sourceLabel: report.sourceLabel,
    baseline: {
      status: report.baseline.status,
      statusLabel: report.baseline.statusLabel,
      sampleRuns: report.baseline.sampleRuns,
      requiredRuns: report.baseline.requiredRuns,
      versionLabel: report.baseline.versionLabel,
      gitCommit: baselineVersion ? baselineVersion.gitCommit : null,
      gitDirty: baselineVersion ? baselineVersion.gitDirty : null
    },
    comparisonCommits: report.comparisonCommits,
    summary: report.summary,
    currentFollowUpAlerts: currentFollowUp,
    executionSummary: report.executionSummary,
    gaps: report.gapCodes,
    knownGaps: report.knownGaps.map((g) => g.line),
    files: files,
    fileBytes: payload.fileBytes,
    outDir: 'evidence/' + path.basename(extra.targetDir)
  };
  if (extra.processed !== undefined) result.replayProcessedRounds = extra.processed;
  if (extra.skippedExisting !== undefined) result.replaySkippedExistingRounds = extra.skippedExisting;
  if (args.mode === 'synthetic') result.demoFollowUpCount = report.summary.followUpCount;
  if (args.mode === 'real') {
    result.executedPrimaryRuns = extra.executedPrimaryRuns || 0;
    result.executedRetestRuns = extra.executedRetestRuns || 0;
    result.retestsRequestedMax = args.retests;
    const versions = (extra.versions || []).map((v) => ({ source: v.source, gitAvailable: v.gitAvailable, gitCommit: v.gitCommit, gitDirty: v.gitDirty }));
    const uniqueVersions = [];
    const seenVersion = new Set();
    versions.forEach((v) => {
      const key = v.source + '|' + v.gitAvailable + '|' + v.gitCommit + '|' + v.gitDirty;
      if (!seenVersion.has(key)) { seenVersion.add(key); uniqueVersions.push(v); }
    });
    result.versions = uniqueVersions;
    const lastVersion = versions.length ? versions[versions.length - 1] : null;
    result.version = lastVersion ? { source: lastVersion.source, gitAvailable: lastVersion.gitAvailable, gitCommit: lastVersion.gitCommit, gitDirty: lastVersion.gitDirty } : null;
    if (Array.isArray(extra.lineSummaries) && extra.lineSummaries.length > 0) {
      result.lineSummaries = extra.lineSummaries.slice(0, 8);
    }
  }
  return result;
}

async function runRealPatrol(args, targetDir) {
  let state = null;
  if (args.from) {
    state = loadStateInput(args.from, '上次 W09 巡检状态');
    if (state.synthetic) failSafe('禁止将合成演示状态混入真实巡检（严格隔离）');
  }
  const initialVersion = readGitVersion();
  validateCrossBaselinePrecondition(args, state, initialVersion);
  const runtimeTemp = createTempDir('.w09-tmp-');
  const runtime = {
    tempRoot: runtimeTemp,
    activeChildren: cleanupState.activeChildren,
    abortListeners: cleanupState.abortListeners,
    aborted: false,
    timeoutMs: args.timeoutMs
  };
  cleanupState.runtime = runtime;
  runtime.executor = createRealExecutor(runtime);
  let executedPrimaryRuns = 0;
  let executedRetestRuns = 0;
  let latestLineSummaries = null;
  const versions = [];
  for (let runIndex = 0; runIndex < args.runs; runIndex += 1) {
    if (cleanupState.aborted) throw new W09CancelledError();
    if (runIndex > 0) await waitInterruptible(args.intervalMs);
    if (cleanupState.aborted) throw new W09CancelledError();
    const beforeVersion = readGitVersion();
    validateCrossBaselinePrecondition(args, state, beforeVersion);
    const receipt = await collectRound(runtime);
    if (cleanupState.aborted || runtime.aborted) throw new W09CancelledError();
    latestLineSummaries = summarizeW07LinesForResult(receipt);
    const afterVersion = readGitVersion();
    if (!sameVersionIdentity(beforeVersion, afterVersion)) {
      failSafe('本轮巡检采集前后 Git 提交或脏状态发生变化，版本不可靠，已安全停止且未写出');
    }
    const initialMeta = {
      kind: 'initial',
      parentRoundKey: null,
      version: afterVersion,
      executed: true
    };
    if (args.baselineSha) initialMeta.crossCommitBaselineSha = args.baselineSha;
    const applied = core.w09ApplyReceipt(state, receipt, initialMeta);
    if (!applied.ok) safeCoreFailure(applied, 'W09 巡检状态更新失败（脱敏错误）');
    if (applied.idempotent) failSafe('W09 检测到重复采集轮次（拒绝重复计数）');
    state = applied.state;
    versions.push(afterVersion);
    const parentRoundKey = applied.roundKey;
    executedPrimaryRuns += 1;
    if (args.retests > 0) {
      for (let retestIndex = 0; retestIndex < args.retests; retestIndex += 1) {
        if (cleanupState.aborted || runtime.aborted) throw new W09CancelledError();
        const decision = core.w09RetestEligible(state, parentRoundKey);
        if (!decision.ok) safeCoreFailure(decision, 'W09 复验资格判定失败（脱敏错误）');
        if (!decision.eligible) break;
        const beforeRetestVersion = readGitVersion();
        validateCrossBaselinePrecondition(args, state, beforeRetestVersion);
        const retestReceipt = await collectRound(runtime);
        if (cleanupState.aborted || runtime.aborted) throw new W09CancelledError();
        latestLineSummaries = summarizeW07LinesForResult(retestReceipt);
        const afterRetestVersion = readGitVersion();
        if (!sameVersionIdentity(beforeRetestVersion, afterRetestVersion)) {
          failSafe('本轮复验采集前后 Git 提交或脏状态发生变化，版本不可靠，已安全停止且未写出');
        }
        const retestApplied = core.w09ApplyReceipt(state, retestReceipt, {
          kind: 'retest',
          parentRoundKey: parentRoundKey,
          version: afterRetestVersion,
          executed: true
        });
        if (!retestApplied.ok) safeCoreFailure(retestApplied, 'W09 自动复验状态更新失败（脱敏错误）');
        state = retestApplied.state;
        versions.push(afterRetestVersion);
        executedRetestRuns += 1;
      }
    }
  }
  removeTempDir(runtimeTemp);
  cleanupState.runtime = null;
  if (!state) failSafe('W09 真实巡检没有产生状态');
  const day = args.date || state.lastDay;
  if (!day) failSafe('W09 巡检状态没有可汇总日期，请显式指定 --date');
  const payload = buildOutputPayload(state, day);
  writeOutputDirectory(targetDir, payload.files);
  return summarizeResult(args, state, payload, {
    targetDir: targetDir,
    executedPrimaryRuns: executedPrimaryRuns,
    executedRetestRuns: executedRetestRuns,
    versions: versions,
    lineSummaries: latestLineSummaries
  });
}

function runReplay(args, targetDir) {
  let state;
  let extra = {};
  if (args.state) {
    state = loadStateInput(args.state, 'W09 巡检状态');
  } else {
    const archive = loadArchiveInput(args.archive);
    let fromState = null;
    if (args.from) {
      fromState = loadStateInput(args.from, '上次 W09 巡检状态');
    }
    const applied = core.w09ApplyArchive(fromState, archive, {});
    if (!applied.ok) safeCoreFailure(applied, 'W09 离线回放失败（脱敏错误）');
    state = applied.state;
    extra.processed = applied.processed;
    extra.skippedExisting = applied.skippedExisting;
  }
  let day = args.date || state.lastDay;
  if (!day) failSafe('回放状态没有巡检日期，请显式指定 --date');
  const payload = buildOutputPayload(state, day);
  writeOutputDirectory(targetDir, payload.files);
  return summarizeResult(args, state, payload, { targetDir: targetDir, processed: extra.processed, skippedExisting: extra.skippedExisting });
}

function runSynthetic(args, targetDir) {
  const state = core.w09BuildSyntheticState();
  if (!state) failSafe('W09 合成演示状态构建失败（脱敏错误）');
  const day = args.date || state.lastDay;
  const payload = buildOutputPayload(state, day);
  writeOutputDirectory(targetDir, payload.files);
  return summarizeResult(args, state, payload, { targetDir: targetDir });
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    process.stdout.write(USAGE);
    return;
  }
  installSignalHandlers();
  const targetDir = resolveOutputTarget(args);
  acquireTaskLock(args.taskId);
  let result;
  if (args.mode === 'real') {
    result = await runRealPatrol(args, targetDir);
  } else if (args.mode === 'replay') {
    result = runReplay(args, targetDir);
  } else {
    result = runSynthetic(args, targetDir);
  }
  cleanupAllSync();
  process.stdout.write(JSON.stringify(result, null, 2) + '\n');
  process.exitCode = result.exitCode;
}

main().catch((error) => {
  cleanupAllSync();
  if (error && error.code === 'W09_LOCK_BUSY') {
    process.stderr.write('W09 巡检告警操作失败：同一任务并发重入已拒绝（任务锁已被占用）\n');
    process.exitCode = 75;
    return;
  }
  if (error && error.code === 'W09_CANCELLED') {
    process.stderr.write('W09 巡检已取消（已清理子进程、暂存与任务锁）\n');
    process.exitCode = 130;
    return;
  }
  process.stderr.write('W09 巡检告警操作失败：' + safeCliMessage(error) + '\n');
  process.exitCode = 1;
});
