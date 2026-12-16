#!/usr/bin/env node
/*
 * W05 显式本机实时监控命令：
 * 启动隔离 Chrome/Chromium 实时视图（file:// monitor.html，无网络/端口/持久化）+
 * 白名单 W-MONITOR 负载目标，按真实样本输出有界曲线/异常区间，结束自动写入脱敏快照与报告。
 */
import fs from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath } from 'node:url';
import { W05_DEFAULTS, normalizeThresholds } from './w05-core.mjs';
import { runMonitorSession } from './w05-session.mjs';

const TOOLS_DIR = path.dirname(fileURLToPath(import.meta.url));
const WORKBENCH_ROOT = path.resolve(TOOLS_DIR, '..');
const EVIDENCE_DIR = path.join(WORKBENCH_ROOT, 'evidence');

const HELP = `W05 实时性能监控（本机受控模式，离线只读工作台扩展）

用法：
  node spikes/workbench/tools/monitor-run.mjs [选项]

选项：
  --out-dir <新目录>       可选：必须位于 spikes/workbench/ 下且不存在；缺省自动创建
                           evidence/w05-session-<随机> 新目录（不覆盖已有文件）
  --duration <秒>          监控时限，1–${W05_DEFAULTS.maxDurationSeconds}（格式上限 3600 秒，预留收尾余量，不截断实际值），默认 ${W05_DEFAULTS.durationSeconds}；到时限自动结束并清理
  --interval-ms <毫秒>     真实采样间隔，100–60000，默认 ${W05_DEFAULTS.intervalMs}
  --cpu-threshold <百分比> CPU 异常阈值（0–100，默认 ${W05_DEFAULTS.cpuThresholdPct}，样本 ≥ 阈值命中）
  --mem-threshold <MB>     内存异常阈值（0–65536，默认 ${W05_DEFAULTS.memoryThresholdMB}，十进制 MB）
  --headless               无头隔离浏览器（自动化/无人值守）；缺省打开独立隔离有头 Chrome 窗口
  --screenshots            结束时在输出目录保存 live-desktop.png / live-narrow.png
  --stdio-control          允许受控 stdin 单行 pause / resume / stop（无头自动化用；非任意命令）
  --help                   显示本帮助

实时视图：独立 monitor.html，由本进程通过受控函数推送白名单帧；无网络服务、无监听端口、无持久化。
暂停：不产生补点，暂停/恢复分段并切断异常区间；时限按单调墙钟继续。
时限：正常采样取得真实首末覆盖后结束；目标停止采样、覆盖不足或系统钟回退会在单调上限内异常结束并清理，不伪造补点。
结束：自动写入 snapshot.json（v1.0 + 可选 meta.monitor，≤96 点，保留首尾/峰值）、
      report.json、samples.jsonl（完整真实样本）、anomalies.jsonl（完整异常区间）；
      完整证据与报告不包含调用方路径；快照可导入工作台 W02 诊断与 W03 对比。

退出码：0 正常结束；1 参数/输出边界错误；2 窗口关闭等不完整结束（已清理）；
        4 运行/目标/清理失败；130/143 SIGINT/SIGTERM 中断（已清理，报告 complete=false）。

无人值守 1800 秒长测（独立命令，不在日常短回归内）：
  node spikes/workbench/tools/w05-long-run.mjs
详见 README W05 章与命令 --help。
`;

function usageError(message) {
  const error = new Error(message || '参数错误');
  error.code = 'w05-usage-error';
  return error;
}

function parseNumberFlag(value, name, min, max, integer) {
  if (typeof value !== 'string' || !/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(value)) {
    throw usageError(name + ' 数值无效');
  }
  const number = Number(value);
  if (!Number.isFinite(number) || number < min || number > max || (integer && !Number.isInteger(number))) {
    throw usageError(name + ' 超出范围');
  }
  return number;
}

function parseArgs(argv) {
  const options = {
    help: false,
    outDir: null,
    durationSeconds: W05_DEFAULTS.durationSeconds,
    intervalMs: W05_DEFAULTS.intervalMs,
    cpuThresholdPct: W05_DEFAULTS.cpuThresholdPct,
    memoryThresholdMB: W05_DEFAULTS.memoryThresholdMB,
    headless: false,
    screenshots: false,
    stdioControl: false
  };
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') {
      options.help = true;
      continue;
    }
    if (arg === '--headless') { options.headless = true; continue; }
    if (arg === '--screenshots') { options.screenshots = true; continue; }
    if (arg === '--stdio-control') { options.stdioControl = true; continue; }
    if (arg === '--out-dir' || arg === '--duration' || arg === '--interval-ms' ||
        arg === '--cpu-threshold' || arg === '--mem-threshold') {
      if (i + 1 >= argv.length) throw usageError('参数缺少取值');
      const value = argv[i + 1];
      i += 1;
      if (arg === '--out-dir') {
        if (options.outDir !== null) throw usageError('参数重复');
        if (typeof value !== 'string' || value.length === 0 || value.length > 500) throw usageError('输出目录参数无效');
        options.outDir = value;
      } else if (arg === '--duration') {
        options.durationSeconds = parseNumberFlag(value, '时长', 1, W05_DEFAULTS.maxDurationSeconds, true);
      } else if (arg === '--interval-ms') {
        options.intervalMs = parseNumberFlag(value, '采样间隔', W05_DEFAULTS.minIntervalMs, W05_DEFAULTS.maxIntervalMs, true);
      } else if (arg === '--cpu-threshold') {
        options.cpuThresholdPct = parseNumberFlag(value, 'CPU 阈值', 0, 100, false);
      } else if (arg === '--mem-threshold') {
        options.memoryThresholdMB = parseNumberFlag(value, '内存阈值', 0, 65536, false);
      }
      continue;
    }
    throw usageError('未知参数');
  }
  if (options.help) return options;
  try {
    normalizeThresholds({ cpuPct: options.cpuThresholdPct, memoryMB: options.memoryThresholdMB });
  } catch (error) {
    throw usageError('阈值无效');
  }
  return options;
}

function prepareOutputDir(explicit) {
  if (explicit !== null) {
    const resolved = path.resolve(process.cwd(), explicit);
    const parent = path.dirname(resolved);
    if (!fs.existsSync(parent)) throw usageError('输出目录父级不存在');
    const parentReal = fs.realpathSync(parent);
    const rootReal = fs.realpathSync(WORKBENCH_ROOT);
    if (!(parentReal === rootReal || parentReal.startsWith(rootReal + path.sep))) {
      throw usageError('输出目录必须位于工作台受控目录内');
    }
    const target = path.join(parentReal, path.basename(resolved));
    if (fs.existsSync(target)) throw usageError('输出目录已存在，拒绝覆盖');
    fs.mkdirSync(target, { mode: 0o700 });
    fs.chmodSync(target, 0o700);
    return { path: target, auto: false };
  }
  fs.mkdirSync(EVIDENCE_DIR, { recursive: true, mode: 0o700 });
  const dir = fs.mkdtempSync(path.join(EVIDENCE_DIR, 'w05-session-'));
  fs.chmodSync(dir, 0o700);
  return { path: dir, auto: true };
}

function removeIfEmpty(dirPath) {
  try {
    if (fs.existsSync(dirPath) && fs.readdirSync(dirPath).length === 0) fs.rmdirSync(dirPath);
  } catch (error) { /* ignore */ }
}

async function main() {
  let args;
  try {
    args = parseArgs(process.argv.slice(2));
  } catch (error) {
    console.error('W05 参数错误：请使用 --help 查看受支持选项。');
    process.exitCode = 1;
    return;
  }
  if (args.help) {
    process.stdout.write(HELP);
    return;
  }
  let outDirInfo;
  try {
    outDirInfo = prepareOutputDir(args.outDir);
  } catch (error) {
    console.error('W05 输出边界错误：输出目录必须为工作台内不存在的新目录，拒绝覆盖已有文件。');
    process.exitCode = 1;
    return;
  }
  let readlineInterface = null;
  let controlFn = null;
  const closeReadline = () => {
    if (readlineInterface) {
      try { readlineInterface.close(); } catch (error) { /* ignore */ }
      readlineInterface = null;
    }
  };
  try {
    const result = await runMonitorSession({
      outputDir: outDirInfo.path,
      durationMs: args.durationSeconds * 1000,
      intervalMs: args.intervalMs,
      thresholds: { cpuPct: args.cpuThresholdPct, memoryMB: args.memoryThresholdMB },
      headless: args.headless,
      screenshots: args.screenshots,
      locked: false
    }, {
      onControlReady(fn) {
        controlFn = fn;
        console.log('W05 实时监控已开始（受控目标 W-MONITOR，隔离实时视图）');
        if (args.stdioControl) {
          readlineInterface = readline.createInterface({ input: process.stdin, crlfDelay: Infinity });
          readlineInterface.on('line', (line) => {
            const action = typeof line === 'string' ? line.trim() : '';
            if (action !== 'pause' && action !== 'resume' && action !== 'stop') return;
            if (!controlFn) return;
            controlFn(action).then((controlResult) => {
              if (controlResult && controlResult.ok) {
                if (action === 'pause') console.log('W05 控制：已暂停');
                else if (action === 'resume') console.log('W05 控制：已恢复');
                else console.log('W05 控制：已停止');
              } else {
                console.log('W05 控制：未受理');
              }
            }).catch(() => {
              console.log('W05 控制：失败');
            });
          });
        }
      }
    });
    closeReadline();
    const report = result.report;
    if (outDirInfo.auto) {
      const relative = path.relative(WORKBENCH_ROOT, outDirInfo.path).split(path.sep).join('/');
      console.log('证据目录：' + relative);
    } else {
      console.log('产物目录：指定受控输出目录（不回显路径）');
    }
    console.log('W05 实时监控结束：status=' + report.status + ', complete=' +
      (report.complete ? 'true' : 'false') + ', elapsedMs=' + report.elapsedMs +
      ', coverageMs=' + report.coverageMs + ', samples=' + report.sampleCount +
      ', anomalies=' + report.anomalyCount + ', snapshotSamples=' + report.snapshotSampleCount + '。');
    console.log('清理：targetExited=' + (report.cleanup.targetExited ? 'true' : 'false') +
      ', browserClosed=' + (report.cleanup.browserClosed ? 'true' : 'false') +
      ', rawFilesClosed=' + (report.cleanup.rawFilesClosed ? 'true' : 'false') + '。');
    console.log('产物：snapshot.json（可导入工作台 W02/W03）/ report.json / samples.jsonl / anomalies.jsonl。');
    process.exitCode = result.exitCode;
  } catch (error) {
    closeReadline();
    removeIfEmpty(outDirInfo.path);
    const safeCode = error && typeof error.code === 'string' && /^w05-[a-z0-9-]+$/.test(error.code)
      ? ': ' + error.code : '';
    console.error('W05 实时监控运行失败' + safeCode + '；已清理受控资源，未输出伪造结果。');
    process.exitCode = (error && error.code === 'w05-usage-error') ? 1 : 4;
  } finally {
    closeReadline();
  }
}

main();
