#!/usr/bin/env node
/*
 * W06 通用报告 CLI（离线、确定性、白名单重建）。
 * 仅读取普通文件输入快照，不修改输入；输出仅允许 spikes/workbench/evidence 真实目录下的
 * 安全新子目录（拒绝符号链接越界、既有目录、正式 w05-long-* 命名），全部成功后原子提交。
 *
 * 用法：
 *   node spikes/workbench/tools/w06-report.mjs --single <snapshot.json> --out-dir <new-dir>
 *   node spikes/workbench/tools/w06-report.mjs --compare <baseline.json> <candidate.json> --out-dir <new-dir>
 */
import { loadWorkbenchCore } from './w04-receipt.mjs';
import {
  SafeCliError,
  failSafe,
  readRegularSnapshot,
  resolveSafeNewOutputDir,
  stageAndCommitOutput,
  writeExclusive
} from './w06-safe-io.mjs';

const core = loadWorkbenchCore();
const USAGE = [
  '用法：node spikes/workbench/tools/w06-report.mjs --single <snapshot.json> --out-dir <new-dir>',
  '      node spikes/workbench/tools/w06-report.mjs --compare <baseline.json> <candidate.json> --out-dir <new-dir>'
].join('\n');

function parseArgs(argv) {
  let mode = null;
  let inputs = [];
  let outDir = null;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--single') {
      if (mode) failSafe('只能选择 --single 或 --compare 之一');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --single 输入路径');
      mode = 'single';
      inputs = [argv[i + 1]];
      i += 1;
    } else if (arg === '--compare') {
      if (mode) failSafe('只能选择 --single 或 --compare 之一');
      if (i + 2 >= argv.length || argv[i + 1].startsWith('--') || argv[i + 2].startsWith('--')) {
        failSafe('缺少 --compare 的基线/候选路径');
      }
      mode = 'comparison';
      inputs = [argv[i + 1], argv[i + 2]];
      i += 2;
    } else if (arg === '--out-dir') {
      if (outDir !== null) failSafe('--out-dir 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --out-dir 输出目录');
      outDir = argv[i + 1];
      i += 1;
    } else if (arg === '--help' || arg === '-h') {
      return { help: true };
    } else {
      failSafe('包含未知参数');
    }
  }
  if (!mode || !outDir) failSafe('缺少 --single/--compare 或 --out-dir');
  if (mode === 'single' && inputs.length !== 1) failSafe('--single 需要且仅需要一个输入路径');
  if (mode === 'comparison' && inputs.length !== 2) failSafe('--compare 需要基线/候选两个输入路径');
  return { help: false, mode, inputs, outDir };
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    console.log(USAGE);
    return;
  }
  // 先验证输出边界，再读取输入与计算报告。
  const output = resolveSafeNewOutputDir(args.outDir);
  const datasets = args.mode === 'single'
    ? [readRegularSnapshot(args.inputs[0], '输入')]
    : [readRegularSnapshot(args.inputs[0], '基线'), readRegularSnapshot(args.inputs[1], '候选')];
  const report = args.mode === 'single'
    ? core.buildW06SingleReport(datasets[0], {})
    : core.buildW06ComparisonReport(datasets[0], datasets[1], {
      baselineAlias: '运行-01',
      candidateAlias: '运行-02',
      rules: core.DEFAULT_COMPARE_RULES
    });
  const markdown = core.renderW06Markdown(report);
  const json = core.serializeW06ReportJson(report);
  const names = core.getW06ReportFileNames(report.kind);
  stageAndCommitOutput(output, (tempDir) => {
    writeExclusive(tempDir, names.markdown, markdown);
    writeExclusive(tempDir, names.json, json);
  });
  console.log(JSON.stringify({
    ok: true,
    reportType: report.reportType,
    formatVersion: report.formatVersion,
    kind: report.kind,
    sourceType: report.scope.sourceType,
    conclusions: report.conclusions.length,
    suggestions: report.suggestions.length,
    dataLimits: report.dataLimits.length,
    files: [names.markdown, names.json]
  }, null, 2));
}

try {
  main();
} catch (error) {
  console.error('W06 报告生成失败：' + (error instanceof SafeCliError ? error.safeMessage : '操作未完成（脱敏错误）'));
  process.exitCode = 1;
}
