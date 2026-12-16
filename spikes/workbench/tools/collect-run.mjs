#!/usr/bin/env node
/*
 * W04 本地测试运行采集器（显式调用、无联网、仅 Node 内置能力）。
 *
 * 安全边界：
 * - 仅运行 tests/fixtures/w04 或 tests/unit.test.mjs 的白名单受控目标；不接受任意命令/路径。
 * - 输出仅按白名单构造脱敏回执；原始测试名、错误、路径、命令、环境变量、stdout/stderr 不采集。
 * - 目标为标准输出/错误丢弃的独立子进程；资源采样在目标进程内完成，采集外壳不计入。
 * - 输出必须位于 spikes/workbench/ 内、扩展名 .json、父目录已存在且目标文件尚不存在。
 */
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { fileURLToPath, pathToFileURL } from 'node:url';
import {
  getProfile,
  W04_EXIT_CODES,
  W04_LIMITS
} from './w04-profiles.mjs';
import {
  buildSanitizedReceipt,
  W04CollectionError
} from './w04-receipt.mjs';
import {
  verifyEventLogLines,
  verifySampleLogLines,
  W04IntegrityError
} from './w04-integrity.mjs';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
const EVIDENCE_ROOT = path.join(WORKBENCH_ROOT, 'evidence');
const MAX_EVENT_FILE_BYTES = 512 * 1024;
const MAX_SAMPLE_FILE_BYTES = 64 * 1024;
const MAX_RECEIPT_BYTES = 1024 * 1024;

class CliError extends Error {
  constructor(message, exitCode) {
    super(message);
    this.name = 'CliError';
    this.exitCode = exitCode || W04_EXIT_CODES.USAGE_OR_OUTPUT;
  }
}

const HELP_TEXT = [
  'W04 本地测试采集与脱敏回执工具（无联网，仅 Node 内置能力）',
  '',
  '用法：',
  '  node spikes/workbench/tools/collect-run.mjs --target <白名单目标> --out <输出.json> [选项]',
  '',
  '白名单目标（显式指定，不接受任意命令或文件）：',
  '  w-unit     W 工作台单元测试 tests/unit.test.mjs（真实 W 自检，输出 W-UNIT 自检回执）',
  '  w-fixture  W 受控合成隐私/失败夹具（含虚构哨兵，输出合成回执）',
  '  w-slow     W 受控合成延迟夹具（验证超时/取消与清理，不建议正常产出）',
  '  w-partial  W 受控合成残缺夹具（预期测试集合缺失时拒绝产出回执）',
  '',
  '选项：',
  '  --target <id>          必填，白名单目标 ID',
  '  --out <path.json>      必填，位于 spikes/workbench/ 内的新文件（不覆盖已有文件）',
  '  --interval-ms <ms>     采样间隔，默认 100（50–1000，且与超时共同受 96 点上限约束）',
  '  --timeout-ms <ms>      超时，默认 8000（100–60000，且不能使采样点上限超限）',
  '  --help                 显示本帮助',
  '',
  '退出码：',
  '  0 成功（无失败测试，回执已写入）',
  '  2 目标测试有失败（已写入保留脱敏失败诊断的有效回执）',
  '  3 采集超时（终止目标进程、清理临时产物，不写回执）',
  '  4 采集/采样/格式校验失败（清理临时产物，不写回执）',
  '  1 参数/写入边界/不覆盖已有文件等用法错误',
  '  130/143 收到 SIGINT/SIGTERM 取消（清理后退出）',
  '',
  '口径：仅采样目标 Node 测试进程自身；CPU% 占本机全部逻辑核容量（100%=全核），RSS 按十进制 MB（1 MB = 1,000,000 字节）；',
  '首点为进程启动至首次采样均值，其后为相邻区间增量；短任务如实记录，不补点、不伪造时间。'
].join('\n');

function parseIntegerFlag(value, label) {
  if (typeof value !== 'string' || !/^[0-9]+$/.test(value)) {
    throw new CliError(label + ' 必须是整数');
  }
  const number = Number(value);
  if (!Number.isSafeInteger(number)) throw new CliError(label + ' 超出范围');
  return number;
}

function parseArgs(argv) {
  const options = {
    target: null,
    out: null,
    intervalMs: W04_LIMITS.DEFAULT_INTERVAL_MS,
    timeoutMs: W04_LIMITS.DEFAULT_TIMEOUT_MS,
    help: false
  };
  const seen = new Set();
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') {
      options.help = true;
      continue;
    }
    if (typeof arg !== 'string' || !arg.startsWith('--')) {
      throw new CliError('包含不支持的参数');
    }
    let name = arg;
    let inlineValue = null;
    const eq = arg.indexOf('=');
    if (eq !== -1) {
      name = arg.slice(0, eq);
      inlineValue = arg.slice(eq + 1);
    }
    const allowed = ['--target', '--out', '--interval-ms', '--timeout-ms'];
    if (!allowed.includes(name)) throw new CliError('包含不支持的参数');
    if (seen.has(name)) throw new CliError('参数重复');
    seen.add(name);
    let value = inlineValue;
    if (value === null) {
      if (i + 1 >= argv.length || typeof argv[i + 1] !== 'string' || argv[i + 1].startsWith('--')) {
        throw new CliError('缺少参数值');
      }
      value = argv[i + 1];
      i += 1;
    }
    if (name === '--target') options.target = value;
    else if (name === '--out') options.out = value;
    else if (name === '--interval-ms') options.intervalMs = parseIntegerFlag(value, '采样间隔');
    else if (name === '--timeout-ms') options.timeoutMs = parseIntegerFlag(value, '超时时间');
  }
  if (options.help) return options;
  if (!options.target) throw new CliError('必须显式指定白名单目标 --target');
  if (!options.out) throw new CliError('必须指定输出文件 --out');
  const profile = getProfile(options.target);
  if (!profile) {
    throw new CliError('未知目标；仅支持白名单目标 w-unit、w-fixture、w-slow、w-partial');
  }
  options.profile = profile;
  if (options.intervalMs < W04_LIMITS.MIN_INTERVAL_MS || options.intervalMs > W04_LIMITS.MAX_INTERVAL_MS) {
    throw new CliError('采样间隔超出允许范围');
  }
  if (options.timeoutMs < W04_LIMITS.MIN_TIMEOUT_MS || options.timeoutMs > W04_LIMITS.MAX_TIMEOUT_MS) {
    throw new CliError('超时时间超出允许范围');
  }
  if (options.timeoutMs < options.intervalMs ||
      Math.ceil(options.timeoutMs / options.intervalMs) + 2 > W04_LIMITS.MAX_SAMPLES) {
    throw new CliError('采样配置可能超过回执采样点上限');
  }
  return options;
}

function resolveOutputPath(input) {
  if (typeof input !== 'string' || !input.trim()) throw new CliError('输出路径无效');
  if (input.includes('\u0000')) throw new CliError('输出路径无效');
  const resolved = path.resolve(process.cwd(), input);
  if (path.extname(resolved).toLowerCase() !== '.json') {
    throw new CliError('输出文件必须使用 .json 扩展名');
  }
  let realRoot;
  let realParent;
  try {
    realRoot = fs.realpathSync(WORKBENCH_ROOT);
    realParent = fs.realpathSync(path.dirname(resolved));
  } catch (error) {
    throw new CliError('输出目录不存在或不可访问');
  }
  if (realParent !== realRoot && !realParent.startsWith(realRoot + path.sep)) {
    throw new CliError('输出路径超出工作台写入边界');
  }
  const finalPath = path.join(realParent, path.basename(resolved));
  let exists = false;
  try {
    fs.lstatSync(finalPath);
    exists = true;
  } catch (error) {
    if (error.code !== 'ENOENT') throw new CliError('输出路径不可用');
  }
  if (exists) throw new CliError('输出文件已存在，拒绝覆盖');
  return finalPath;
}

let activeChild = null;
let tempDir = null;

function cleanupTemp() {
  if (tempDir) {
    try {
      fs.rmSync(tempDir, { recursive: true, force: true });
    } catch (error) {
      // 临时目录只含白名单脱敏事件/采样数据；删除失败不覆盖回执写入。
    }
    tempDir = null;
  }
}

function killChildTree(child, signal) {
  if (!child || !child.pid) return;
  if (process.platform !== 'win32') {
    try {
      process.kill(-child.pid, signal);
      return;
    } catch (error) {
      if (error.code === 'ESRCH') return;
    }
  }
  try {
    child.kill(signal);
  } catch (error) {
    // 目标已退出。
  }
}

function installSignalHandlers() {
  const onSignal = (signal) => {
    if (activeChild) killChildTree(activeChild, 'SIGKILL');
    cleanupTemp();
    process.stderr.write('W04 采集已取消，已终止目标进程并清理临时产物。\n');
    process.exit(signal === 'SIGINT' ? W04_EXIT_CODES.CANCELED_SIGINT : W04_EXIT_CODES.CANCELED_SIGTERM);
  };
  process.once('SIGINT', () => onSignal('SIGINT'));
  process.once('SIGTERM', () => onSignal('SIGTERM'));
}

function readTempLines(filePath, maxBytes, missingMessage) {
  let stat;
  try {
    stat = fs.lstatSync(filePath);
  } catch (error) {
    throw new CliError(missingMessage, W04_EXIT_CODES.COLLECTION_ERROR);
  }
  if (!stat.isFile() || stat.size <= 0) {
    throw new CliError(missingMessage, W04_EXIT_CODES.COLLECTION_ERROR);
  }
  if (stat.size > maxBytes) {
    throw new CliError('采集临时数据超过上限', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  let text;
  try {
    text = fs.readFileSync(filePath, 'utf8');
  } catch (error) {
    throw new CliError('无法读取采集临时数据', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  return text.split('\n').filter((line) => line.length > 0);
}

function parseEventFile(filePath, profile) {
  const lines = readTempLines(filePath, MAX_EVENT_FILE_BYTES, '未捕获到测试事件');
  let events;
  try {
    events = verifyEventLogLines(lines, profile);
  } catch (error) {
    const message = error instanceof W04IntegrityError ? error.message : '采集事件数据格式无效';
    throw new CliError(message, W04_EXIT_CODES.COLLECTION_ERROR);
  }
  if (events.length > W04_LIMITS.MAX_TESTS) {
    throw new CliError('测试事件数量超过上限', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  return events;
}

function parseSampleFile(filePath, profile, intervalMs) {
  const lines = readTempLines(filePath, MAX_SAMPLE_FILE_BYTES, '未采集到目标测试进程资源样本');
  let samples;
  try {
    samples = verifySampleLogLines(lines, profile, intervalMs);
  } catch (error) {
    const message = error instanceof W04IntegrityError ? error.message : '资源采样数据格式无效';
    throw new CliError(message, W04_EXIT_CODES.COLLECTION_ERROR);
  }
  if (samples.length > W04_LIMITS.MAX_SAMPLES) {
    throw new CliError('资源采样点数超过上限', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  return samples;
}

function writeExclusive(outputPath, text) {
  let fd;
  try {
    fd = fs.openSync(outputPath, 'wx', 0o644);
  } catch (error) {
    if (error.code === 'EEXIST') throw new CliError('输出文件已存在，拒绝覆盖');
    throw new CliError('无法创建输出文件');
  }
  try {
    fs.writeFileSync(fd, text, 'utf8');
    fs.fsyncSync(fd);
  } catch (error) {
    try { fs.closeSync(fd); } catch (closeError) { /* ignore */ }
    try { fs.unlinkSync(outputPath); } catch (unlinkError) { /* ignore */ }
    throw new CliError('写入输出文件失败');
  }
  try {
    fs.closeSync(fd);
  } catch (error) {
    throw new CliError('写入输出文件失败');
  }
}

function outputSummary(summary, failed) {
  return 'W04 采集完成' + (failed ? '（目标测试有失败，已保留脱敏诊断回执）' : '') +
    '：目标 ' + summary.target +
    '，测试 ' + summary.tests + '（通过 ' + summary.passed + ' / 失败 ' + summary.failed + ' / 跳过 ' + summary.skipped + '）' +
    '，任务 ' + summary.tasks + '，日志 ' + summary.logs +
    '，进程采样 ' + summary.samples + ' 点，脱敏回执已写入\n';
}

async function collect(options) {
  const profile = options.profile;
  const outputPath = resolveOutputPath(options.out);
  const intervalMs = options.intervalMs;
  const timeoutMs = options.timeoutMs;
  const logicalCpus = Math.max(1, typeof os.availableParallelism === 'function'
    ? os.availableParallelism()
    : (Array.isArray(os.cpus()) ? os.cpus().length : 1));
  try {
    fs.mkdirSync(EVIDENCE_ROOT, { recursive: true, mode: 0o700 });
    tempDir = fs.mkdtempSync(path.join(EVIDENCE_ROOT, '.w04-tmp-'));
    fs.chmodSync(tempDir, 0o700);
  } catch (error) {
    throw new CliError('无法创建采集临时目录', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  const eventFile = path.join(tempDir, 'events.jsonl');
  const sampleFile = path.join(tempDir, 'samples.jsonl');
  const hookUrl = pathToFileURL(path.join(WORKBENCH_ROOT, 'tools', 'w04-sampler-hook.mjs')).href;
  const targetPath = path.join(WORKBENCH_ROOT, profile.file);
  const childEnv = {
    PATH: process.env.PATH || '/usr/bin:/bin:/usr/sbin:/sbin',
    TMPDIR: os.tmpdir(),
    W04_PROFILE: profile.id,
    W04_EVENT_FILE: eventFile,
    W04_SAMPLE_FILE: sampleFile,
    W04_SAMPLE_INTERVAL_MS: String(intervalMs),
    W04_COLLECTOR_ACTIVE: '1'
  };
  const args = [
    '--import', hookUrl,
    '--test-reporter=./tools/w04-reporter.mjs',
    targetPath
  ];
  const startedAt = new Date().toISOString();
  let child;
  try {
    child = spawn(process.execPath, args, {
      cwd: WORKBENCH_ROOT,
      env: childEnv,
      stdio: 'ignore',
      detached: process.platform !== 'win32'
    });
  } catch (error) {
    throw new CliError('无法启动目标测试进程', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  activeChild = child;
  let exitedResolved = false;
  const exited = new Promise((resolve) => {
    const finish = (result) => {
      if (exitedResolved) return;
      exitedResolved = true;
      resolve(result);
    };
    child.once('error', () => finish({ spawnError: true, code: null, signal: null }));
    child.once('exit', (code, signal) => finish({ spawnError: false, code, signal }));
  });
  let timedOut = false;
  let hardKillTimer = null;
  const timeoutTimer = setTimeout(() => {
    timedOut = true;
    killChildTree(child, 'SIGTERM');
    hardKillTimer = setTimeout(() => {
      try { process.kill(-child.pid, 'SIGKILL'); } catch (error) { /* 已退出 */ }
    }, 300);
    if (typeof hardKillTimer.unref === 'function') hardKillTimer.unref();
  }, timeoutMs);
  const exitResult = await exited;
  clearTimeout(timeoutTimer);
  if (hardKillTimer) clearTimeout(hardKillTimer);
  activeChild = null;
  if (timedOut) {
    if (process.platform !== 'win32') {
      try { process.kill(-child.pid, 'SIGKILL'); } catch (error) { /* 进程组已清空 */ }
    }
    cleanupTemp();
    throw new CliError('采集超时，已终止目标测试进程并清理临时产物', W04_EXIT_CODES.TIMEOUT);
  }
  if (exitResult.spawnError) {
    throw new CliError('无法启动目标测试进程', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  if (exitResult.signal) {
    throw new CliError('目标测试进程被信号终止', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  const childCode = exitResult.code;
  const events = parseEventFile(eventFile, profile);
  const samples = parseSampleFile(sampleFile, profile, intervalMs);
  const endedAt = new Date().toISOString();
  const unmapped = events.some((event) => event.unmapped === true || typeof event.testId !== 'string');
  if (unmapped) {
    throw new CliError('目标测试与白名单映射不一致', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  const failedCount = events.filter((event) => event.status === 'failed').length;
  if (childCode !== 0 && childCode !== 1) {
    throw new CliError('目标测试进程异常退出', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  if (childCode === 1 && failedCount === 0) {
    throw new CliError('目标测试进程异常退出且无失败测试诊断', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  let built;
  try {
    built = buildSanitizedReceipt({
      profile,
      events,
      samples,
      startedAt,
      endedAt,
      intervalMs,
      timeoutMs,
      logicalCpus
    });
  } catch (error) {
    if (error instanceof W04CollectionError) {
      throw new CliError(error.message, W04_EXIT_CODES.COLLECTION_ERROR);
    }
    throw new CliError('构造脱敏回执失败', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  const text = JSON.stringify(built.receipt, null, 2) + '\n';
  if (Buffer.byteLength(text, 'utf8') > MAX_RECEIPT_BYTES) {
    throw new CliError('输出回执超过 1 MiB 上限', W04_EXIT_CODES.COLLECTION_ERROR);
  }
  writeExclusive(outputPath, text);
  const failed = built.summary.failed > 0;
  process.stdout.write(outputSummary(built.summary, failed));
  return failed ? W04_EXIT_CODES.TEST_FAILED : W04_EXIT_CODES.OK;
}

async function main(argv) {
  let options;
  try {
    options = parseArgs(argv);
  } catch (error) {
    const message = error instanceof CliError ? error.message : '参数无效';
    process.stderr.write('W04 采集失败：' + message + '\n');
    return error instanceof CliError ? error.exitCode : W04_EXIT_CODES.USAGE_OR_OUTPUT;
  }
  if (options.help) {
    process.stdout.write(HELP_TEXT + '\n');
    return W04_EXIT_CODES.OK;
  }
  if (process.env.W04_COLLECTOR_ACTIVE === '1') {
    process.stderr.write('W04 采集失败：禁止在采集目标进程内嵌套调用采集器\n');
    return W04_EXIT_CODES.USAGE_OR_OUTPUT;
  }
  installSignalHandlers();
  try {
    return await collect(options);
  } catch (error) {
    const message = error instanceof CliError ? error.message : '采集内部错误';
    const exitCode = error instanceof CliError ? error.exitCode : W04_EXIT_CODES.COLLECTION_ERROR;
    process.stderr.write('W04 采集失败：' + message + '\n');
    return exitCode;
  } finally {
    if (activeChild) {
      killChildTree(activeChild, 'SIGKILL');
      activeChild = null;
    }
    cleanupTemp();
  }
}

const isMain = process.argv[1] &&
  path.resolve(process.argv[1]) === fileURLToPath(import.meta.url);
if (isMain) {
  main(process.argv.slice(2)).then((code) => {
    process.exitCode = code;
  }).catch(() => {
    cleanupTemp();
    process.stderr.write('W04 采集失败：采集内部错误\n');
    process.exitCode = W04_EXIT_CODES.COLLECTION_ERROR;
  });
}

export {
  parseArgs,
  resolveOutputPath,
  main,
  WORKBENCH_ROOT
};
