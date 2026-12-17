#!/usr/bin/env node
/*
 * W07 跨工程真实采集 CLI（离线、白名单、脱敏）：
 * 仅运行固定 profile：A/R/iOS 已有小型独立测试套件 + W 侧 H 资产只读一致性核验，
 * 并明确记录 V/T/D/W 未接入/观测层缺口。不回显任意路径、命令、原始输出或错误堆栈。
 *
 * 用法：
 *   node spikes/workbench/tools/w07-collect.mjs --profile all --out spikes/workbench/evidence/<新回执.json> [--timeout-ms 30000]
 */
import fs from 'node:fs';
import path from 'node:path';
import {
  EVIDENCE_ROOT,
  SafeCliError,
  failSafe
} from './w06-safe-io.mjs';
import {
  collectRound,
  createRealExecutor,
  validateCollectorRuntimeTimeout
} from './w07-collector.mjs';
import { resolveSafeNewReceiptFile, commitStagedNewFile } from './w07-io.mjs';

const USAGE = '用法：node spikes/workbench/tools/w07-collect.mjs --profile all --out spikes/workbench/evidence/<新回执.json> [--timeout-ms 30000]';

function parseArgs(argv) {
  let out = null;
  let profile = 'all';
  let profileSeen = false;
  let timeoutMs = null;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--out') {
      if (out !== null) failSafe('--out 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --out 新回执文件');
      out = argv[i + 1];
      i += 1;
    } else if (arg === '--profile') {
      if (profileSeen) failSafe('--profile 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --profile 配置');
      if (argv[i + 1] !== 'all') failSafe('不支持的采集配置（仅允许 all）');
      profile = 'all';
      profileSeen = true;
      i += 1;
    } else if (arg === '--timeout-ms') {
      if (timeoutMs !== null) failSafe('--timeout-ms 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --timeout-ms 数值');
      timeoutMs = validateCollectorRuntimeTimeout(argv[i + 1]);
      i += 1;
    } else if (arg === '--help' || arg === '-h') {
      return { help: true };
    } else {
      failSafe('包含未知参数');
    }
  }
  if (!out) failSafe('缺少 --out 新回执文件');
  return { help: false, out, profile, timeoutMs: timeoutMs === null ? 30000 : timeoutMs };
}

function killChildGroup(child) {
  if (!child || !child.pid) return;
  try { process.kill(-child.pid, 'SIGKILL'); } catch (error) {
    try { child.kill('SIGKILL'); } catch (inner) { /* 子进程已退出 */ }
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    console.log(USAGE);
    return;
  }
  const output = resolveSafeNewReceiptFile(args.out);
  const tempRoot = fs.mkdtempSync(path.join(output.evidenceRoot, '.w07-tmp-'));
  try { fs.chmodSync(tempRoot, 0o700); } catch (error) { /* 权限仍受 evidence 约束 */ }
  const activeChildren = new Set();
  const abortListeners = new Set();
  const runtime = {
    tempRoot,
    activeChildren,
    abortListeners,
    aborted: false,
    timeoutMs: args.timeoutMs
  };
  runtime.executor = createRealExecutor(runtime);
  function onSignal(signal) {
    runtime.aborted = true;
    activeChildren.forEach(killChildGroup);
    abortListeners.forEach((fn) => {
      try { fn(); } catch (error) { /* 已清理 */ }
    });
    try { fs.rmSync(tempRoot, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    console.error('W07 采集已取消（已清理子进程与临时文件）');
    process.exit(signal === 'SIGINT' ? 130 : 143);
  }
  process.on('SIGINT', () => onSignal('SIGINT'));
  process.on('SIGTERM', () => onSignal('SIGTERM'));
  try {
    const receipt = await collectRound(runtime);
    if (runtime.aborted) failSafe('运行已取消，未写入回执');
    const text = JSON.stringify(receipt, null, 2) + '\n';
    const staged = path.join(tempRoot, 'receipt.json');
    fs.writeFileSync(staged, text, { flag: 'wx', mode: 0o600 });
    commitStagedNewFile(staged, output.targetFile);
    const lines = receipt.meta.w07.lines;
    const hasIssues = lines.some((line) => {
      if (line.line === 'V' || line.line === 'T' || line.line === 'D' || line.line === 'W') return false;
      return line.status !== 'passed';
    }) || lines.some((line) => line.status === 'failed' || line.status === 'incomplete' ||
      line.status === 'no-tests' || line.status === 'skipped');
    console.log(JSON.stringify({
      ok: true,
      reportType: receipt.meta.w07.format,
      formatVersion: receipt.meta.w07.formatVersion,
      kind: receipt.meta.w07.kind,
      roundId: receipt.meta.w07.roundId,
      lines: lines.map((line) => ({
        line: line.line,
        sourceType: line.sourceType,
        status: line.status,
        cause: line.cause,
        tests: line.tests,
        durationMs: line.durationMs,
        resourceAvailable: line.resource.available
      })),
      written: 'W07 receipt (redacted JSON)'
    }, null, 2));
    if (hasIssues) process.exitCode = 2;
  } finally {
    try { fs.rmSync(tempRoot, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
}

main().catch((error) => {
  console.error('W07 采集失败：' + (error instanceof SafeCliError ? error.safeMessage : '操作未完成（脱敏错误）'));
  process.exitCode = 1;
});
