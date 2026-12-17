#!/usr/bin/env node
/*
 * W08 项目级本地检查分析 CLI（只读、离线）：
 * 仅读取显式指定的 scripts/local_checks.py summary.json 普通文件，不扫描目录、不读取同目录日志、
 * 不运行项目脚本、不写任何文件；支持 +00:00 与 6 位小数 isoformat、负退出码、缺组/矛盾/完整 Git SHA 目标提交精确核对。
 * 真实 scripts/local_checks.py 原始 summary 保持兼容；显式带 w08_synthetic_demo=true 的合成演示摘要始终标记非真实且不就绪。
 * 注意：本地“就绪”仅表示 summary 声明字段完整度，未核验实际日志、签名或运行，不授予合并结论。
 *
 * 用法：
 *   node spikes/workbench/tools/w08-local-checks.mjs --summary <summary.json> --target-sha <完整40/64位GitSHA> [--format json|markdown]
 */
import { loadWorkbenchCore } from './w04-receipt.mjs';
import { readExplicitRegularFile, safeCliMessage } from './w08-io.mjs';
import { failSafe } from './w06-safe-io.mjs';

const USAGE = '用法：node spikes/workbench/tools/w08-local-checks.mjs --summary <summary.json> [--target-sha <完整40/64位GitSHA>] [--format json|markdown]（只读显式文件、不扫描同目录、不授予合并结论；目标前缀不接受；合成演示摘要不就绪）';
const core = loadWorkbenchCore();

function parseArgs(argv) {
  let summary = null;
  let targetSha = null;
  let format = 'json';
  let formatSeen = false;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') return { help: true };
    if (arg === '--summary') {
      if (summary !== null) failSafe('--summary 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --summary 普通文件路径');
      summary = argv[i + 1];
      i += 1;
    } else if (arg === '--target-sha') {
      if (targetSha !== null) failSafe('--target-sha 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --target-sha 数值');
      targetSha = argv[i + 1];
      i += 1;
    } else if (arg === '--format') {
      if (formatSeen) failSafe('--format 只能提供一次');
      if (i + 1 >= argv.length || !['json', 'markdown'].includes(argv[i + 1])) failSafe('--format 仅支持 json 或 markdown');
      format = argv[i + 1];
      formatSeen = true;
      i += 1;
    } else {
      failSafe('包含未知参数');
    }
  }
  if (!summary) failSafe('缺少 --summary 普通文件路径');
  if (targetSha !== null) {
    const target = core.w08NormalizeTargetCommit(targetSha);
    if (!target.valid) failSafe('目标提交 SHA 格式无效（需完整 40 位或 64 位十六进制 Git SHA，不接受短前缀）');
    targetSha = target.value;
  }
  return { help: false, summary, targetSha, format };
}

try {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    console.log(USAGE);
  } else {
    const text = readExplicitRegularFile(args.summary, core.W08_MAX_SUMMARY_BYTES, '本地检查摘要');
    const parsed = core.parseW08LocalChecksSummaryText(text);
    if (!parsed.ok) failSafe('本地检查摘要校验未通过（脱敏错误）');
    const analyzed = core.w08AnalyzeLocalChecks(parsed.summary, args.targetSha);
    if (!analyzed.ok) failSafe('本地检查摘要分析失败（脱敏错误）');
    if (args.format === 'markdown') {
      process.stdout.write(core.w08RenderLocalChecksMarkdown(analyzed.analysis));
    } else {
      process.stdout.write(JSON.stringify(analyzed.analysis, null, 2) + '\n');
    }
  }
} catch (error) {
  console.error('W08 本地检查分析失败：' + safeCliMessage(error));
  process.exitCode = 1;
}
