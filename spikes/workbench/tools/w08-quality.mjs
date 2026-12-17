#!/usr/bin/env node
/*
 * W08 工程质量中心 CLI（离线、白名单、脱敏、拒绝覆盖）：
 *   collect  : 一次命令运行 W07 真实采集，写入新档案（可 --from 追加到新档案）并生成 Markdown/JSON 质量报告；
 *   archive  : 从显式 W07 回执/既有档案构建新档案并可生成报告（拒绝重复轮次/混源/覆盖）；
 *   report   : 从显式 W08 档案（可选项目级 summary.json 与目标提交 SHA）生成新报告目录；
 *   validate : 只读校验显式 W08 档案并输出脱敏摘要。
 */
import fs from 'node:fs';
import path from 'node:path';
import { loadWorkbenchCore } from './w04-receipt.mjs';
import {
  collectRound,
  createRealExecutor,
  validateCollectorRuntimeTimeout
} from './w07-collector.mjs';
import {
  resolveSafeNewEvidenceFile,
  resolveSafeNewEvidenceDir,
  writeNewEvidenceFileAtomic,
  createNewEvidenceDir,
  writeNewDirFile,
  readExplicitRegularFile,
  safeCliMessage
} from './w08-io.mjs';
import { failSafe } from './w06-safe-io.mjs';

const core = loadWorkbenchCore();
const USAGE = [
  '用法：',
  '  node spikes/workbench/tools/w08-quality.mjs collect --out <evidence/新档案.json> --report-dir <evidence/新报告目录> [--from <既有档案.json>] [--summary <summary.json>] [--target-sha <sha>] [--timeout-ms 30000]',
  '  node spikes/workbench/tools/w08-quality.mjs archive --out <evidence/新档案.json> [--from <既有档案.json>] [--receipt <W07回执.json>]... [--report-dir <evidence/新报告目录>] [--summary <summary.json>] [--target-sha <sha>] [--baseline <轮次-01>] [--cutoff <轮次-02>]',
  '  node spikes/workbench/tools/w08-quality.mjs report --archive <档案.json> --report-dir <evidence/新报告目录> [--summary <summary.json>] [--target-sha <sha>] [--baseline <轮次-01>] [--cutoff <轮次-02>]',
  '  node spikes/workbench/tools/w08-quality.mjs validate --archive <档案.json>',
  '退出码：0=成功且本轮采集主覆盖完整通过（已知 V/T/D/W 缺口与纯性能抖动不阻断）；2=collect 已写出档案与报告但本轮采集质量非通过（实际失败/超时/中断/不完整/跳过/无测试）；1=参数/校验/IO 错误未写出；130/143=进程信号取消并清理。'
].join('\n');

function safeCoreMessage(result, fallback) {
  if (result && Array.isArray(result.errors) && result.errors.length > 0 &&
      result.errors[0] && typeof result.errors[0].message === 'string') {
    return result.errors[0].message;
  }
  return fallback;
}

function parseAlias(value, flag) {
  if (typeof value !== 'string' || !/^轮次-(?:0[1-9]|1[0-9]|2[0-4])$/.test(value)) {
    failSafe(flag + ' 必须为 轮次-01 至 轮次-24');
  }
  return value;
}

function parseArgs(argv) {
  if (argv.length === 0) failSafe('缺少子命令');
  if (argv[0] === '--help' || argv[0] === '-h' || argv[0] === 'help') return { help: true };
  const command = argv[0];
  const allowed = {
    collect: ['--out', '--report-dir', '--from', '--summary', '--target-sha', '--timeout-ms', '--baseline', '--cutoff'],
    archive: ['--out', '--report-dir', '--from', '--receipt', '--summary', '--target-sha', '--baseline', '--cutoff'],
    report: ['--archive', '--report-dir', '--summary', '--target-sha', '--baseline', '--cutoff'],
    validate: ['--archive']
  };
  if (!allowed[command]) failSafe('未知子命令');
  const args = {
    command, help: false, out: null, reportDir: null, from: null, archive: null,
    receipts: [], summary: null, summarySeen: false, targetSha: null, targetSeen: false,
    timeoutMs: 30000, baseline: null, cutoff: null
  };
  const seen = new Set();
  for (let i = 1; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--help' || arg === '-h') return { help: true };
    if (!allowed[command].includes(arg)) failSafe('包含未知参数');
    if (arg !== '--receipt') {
      if (seen.has(arg)) failSafe('参数重复：' + arg);
      seen.add(arg);
    }
    if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('参数缺少取值：' + arg);
    const value = argv[i + 1];
    i += 1;
    if (arg === '--out') args.out = value;
    else if (arg === '--report-dir') args.reportDir = value;
    else if (arg === '--from') args.from = value;
    else if (arg === '--archive') args.archive = value;
    else if (arg === '--receipt') args.receipts.push(value);
    else if (arg === '--summary') { args.summary = value; args.summarySeen = true; }
    else if (arg === '--target-sha') { args.targetSha = value; args.targetSeen = true; }
    else if (arg === '--timeout-ms') args.timeoutMs = validateCollectorRuntimeTimeout(value);
    else if (arg === '--baseline') args.baseline = parseAlias(value, '--baseline');
    else if (arg === '--cutoff') args.cutoff = parseAlias(value, '--cutoff');
  }
  if (command === 'collect') {
    if (!args.out) failSafe('缺少 --out 新档案文件');
    if (!args.reportDir) failSafe('缺少 --report-dir 新报告目录');
  } else if (command === 'archive') {
    if (!args.out) failSafe('缺少 --out 新档案文件');
    if (args.receipts.length > core.W08_MAX_ROUNDS) failSafe('W07 回执数量超过上限');
  } else if (command === 'report') {
    if (!args.archive) failSafe('缺少 --archive 档案文件');
    if (!args.reportDir) failSafe('缺少 --report-dir 新报告目录');
  } else if (command === 'validate') {
    if (!args.archive) failSafe('缺少 --archive 档案文件');
  }
  return args;
}

function loadArchiveInput(filePath) {
  const text = readExplicitRegularFile(filePath, core.W08_MAX_ARCHIVE_BYTES, 'W08 档案');
  const parsed = core.parseW08ArchiveText(text);
  if (!parsed.ok) failSafe('W08 档案校验未通过（脱敏错误）');
  return parsed.archive;
}

function loadSummaryInput(filePath) {
  const text = readExplicitRegularFile(filePath, core.W08_MAX_SUMMARY_BYTES, '本地检查摘要');
  const parsed = core.parseW08LocalChecksSummaryText(text);
  if (!parsed.ok) failSafe('本地检查摘要校验未通过（脱敏错误）');
  return parsed.summary;
}

function loadReceiptInput(filePath) {
  const text = readExplicitRegularFile(filePath, core.MAX_FILE_BYTES, 'W07 回执');
  let raw;
  try { raw = JSON.parse(text); } catch (error) { failSafe('W07 回执不是有效 JSON'); }
  return raw;
}

function normalizedTarget(filePathValue) {
  const checked = core.w08NormalizeTargetCommit(filePathValue);
  if (!checked.valid) failSafe('目标提交 SHA 格式无效（需完整 40 位或 64 位十六进制 Git SHA，不接受短前缀）');
  return checked.value;
}

function mergeOptionsFromArgs(args, existing) {
  const options = {};
  if (args.summarySeen) options.projectSummary = loadSummaryInput(args.summary);
  else if (!existing) options.projectSummary = null;
  if (args.targetSeen) options.targetCommit = normalizedTarget(args.targetSha);
  else if (!existing) options.targetCommit = null;
  return options;
}

function reportOptionsFromArgs(args) {
  const options = {};
  if (args.baseline) options.baselineAlias = args.baseline;
  if (args.cutoff) options.cutoffAlias = args.cutoff;
  return options;
}

function buildReportOrFail(archive, options) {
  const built = core.w08BuildQualityReport(archive, options);
  if (!built.ok) failSafe('W08 质量报告生成失败（脱敏错误）');
  if (!built.report.scope.selectionValid) failSafe('所选基线或截止轮次无效，或基线晚于截止轮次');
  return built;
}

function writeArchiveAndMaybeReport(archive, builtReport, archiveOut, reportDirSpec) {
  const serialized = core.w08SerializeArchive(archive);
  if (serialized === null) failSafe('W08 档案序列化失败（脱敏错误）');
  const names = core.getW08FileNames();
  if (reportDirSpec) {
    const dir = createNewEvidenceDir(reportDirSpec);
    try {
      writeNewDirFile(dir, names.markdown, builtReport.markdown);
      writeNewDirFile(dir, names.json, builtReport.json);
      writeNewEvidenceFileAtomic(archiveOut, serialized);
    } catch (error) {
      try { fs.rmSync(dir, { recursive: true, force: true }); } catch (inner) { /* 已清理 */ }
      throw error;
    }
  } else {
    writeNewEvidenceFileAtomic(archiveOut, serialized);
  }
}

function writeReportDirOnly(builtReport, reportDirSpec) {
  const names = core.getW08FileNames();
  const dir = createNewEvidenceDir(reportDirSpec);
  try {
    writeNewDirFile(dir, names.markdown, builtReport.markdown);
    writeNewDirFile(dir, names.json, builtReport.json);
  } catch (error) {
    try { fs.rmSync(dir, { recursive: true, force: true }); } catch (inner) { /* 已清理 */ }
    throw error;
  }
}

function killChildGroup(child) {
  if (!child || !child.pid) return;
  try { process.kill(-child.pid, 'SIGKILL'); } catch (error) {
    try { child.kill('SIGKILL'); } catch (inner) { /* 已退出 */ }
  }
}

async function runCollect(args) {
  const output = resolveSafeNewEvidenceFile(args.out);
  const dirSpec = resolveSafeNewEvidenceDir(args.reportDir);
  let existing = null;
  if (args.from) existing = loadArchiveInput(args.from);
  const mergeOptions = mergeOptionsFromArgs(args, existing);
  const reportOptions = reportOptionsFromArgs(args);
  const tempRoot = fs.mkdtempSync(path.join(output.evidenceRoot, '.w08-tmp-'));
  try { fs.chmodSync(tempRoot, 0o700); } catch (error) { /* 受 evidence 约束 */ }
  const activeChildren = new Set();
  const abortListeners = new Set();
  const runtime = { tempRoot, activeChildren, abortListeners, aborted: false, timeoutMs: args.timeoutMs };
  runtime.executor = createRealExecutor(runtime);
  function onSignal(signal) {
    runtime.aborted = true;
    activeChildren.forEach(killChildGroup);
    abortListeners.forEach((fn) => { try { fn(); } catch (error) { /* 已清理 */ } });
    try { fs.rmSync(tempRoot, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
    console.error('W08 真实采集已取消（已清理子进程与临时文件）');
    process.exit(signal === 'SIGINT' ? 130 : 143);
  }
  process.on('SIGINT', () => onSignal('SIGINT'));
  process.on('SIGTERM', () => onSignal('SIGTERM'));
  try {
    const receipt = await collectRound(runtime);
    if (runtime.aborted) failSafe('运行已取消，未写入档案');
    const assessed = core.w08AssessCollectionRound(receipt);
    if (!assessed.ok) failSafe('本轮 W07 采集质量评估失败（脱敏错误）');
    const quality = assessed.quality;
    const merged = core.w08MergeArchive(existing, [receipt], mergeOptions);
    if (!merged.ok) failSafe(safeCoreMessage(merged, 'W08 档案构建失败（脱敏错误）'));
    const built = buildReportOrFail(merged.archive, reportOptions);
    writeArchiveAndMaybeReport(merged.archive, built, output, dirSpec);
    const clean = quality.passed === true;
    console.log(JSON.stringify({
      ok: clean,
      command: 'collect',
      exitCode: clean ? 0 : 2,
      roundQualityStatus: quality.status,
      roundQualityLabel: quality.statusLabel,
      collectionQuality: quality,
      archiveWritten: true,
      reportWritten: true,
      archiveFormat: core.W08_ARCHIVE_FORMAT,
      archiveVersion: core.W08_ARCHIVE_VERSION,
      roundCount: merged.archive.rounds.length,
      sourceMode: built.report.scope.sourceMode,
      findings: built.report.summary.findingsTotal,
      demoFindings: built.report.demo.findings.length,
      localEvidenceReady: !!(built.report.projectChecks.analysis && built.report.projectChecks.analysis.localEvidenceReady),
      written: 'W08 quality archive + redacted report (MD/JSON)'
    }, null, 2));
    if (!clean) process.exitCode = 2;
  } finally {
    try { fs.rmSync(tempRoot, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  }
}

function runArchive(args) {
  const output = resolveSafeNewEvidenceFile(args.out);
  const dirSpec = args.reportDir ? resolveSafeNewEvidenceDir(args.reportDir) : null;
  let existing = null;
  if (args.from) existing = loadArchiveInput(args.from);
  const receipts = args.receipts.map(loadReceiptInput);
  if (!existing && receipts.length === 0 && !args.summarySeen) {
    failSafe('archive 至少需要 --from、--receipt 或 --summary 之一');
  }
  const mergeOptions = mergeOptionsFromArgs(args, existing);
  const merged = core.w08MergeArchive(existing, receipts, mergeOptions);
  if (!merged.ok) failSafe(safeCoreMessage(merged, 'W08 档案构建失败（脱敏错误）'));
  let built = null;
  if (dirSpec) built = buildReportOrFail(merged.archive, reportOptionsFromArgs(args));
  writeArchiveAndMaybeReport(merged.archive, built, output, dirSpec);
  console.log(JSON.stringify({
    ok: true,
    command: 'archive',
    roundCount: merged.archive.rounds.length,
    projectSummaryPresent: !!merged.archive.projectSummary,
    reportWritten: !!dirSpec,
    written: 'W08 quality archive (redacted JSON)'
  }, null, 2));
}

function runReport(args) {
  const dirSpec = resolveSafeNewEvidenceDir(args.reportDir);
  let archive = loadArchiveInput(args.archive);
  if (args.summarySeen || args.targetSeen) {
    const options = {};
    if (args.summarySeen) options.projectSummary = loadSummaryInput(args.summary);
    if (args.targetSeen) options.targetCommit = normalizedTarget(args.targetSha);
    const merged = core.w08MergeArchive(archive, [], options);
    if (!merged.ok) failSafe(safeCoreMessage(merged, 'W08 档案合并失败（脱敏错误）'));
    archive = merged.archive;
  }
  const built = buildReportOrFail(archive, reportOptionsFromArgs(args));
  writeReportDirOnly(built, dirSpec);
  console.log(JSON.stringify({
    ok: true,
    command: 'report',
    roundCount: archive.rounds.length,
    findings: built.report.summary.findingsTotal,
    demoFindings: built.report.demo.findings.length,
    localEvidenceReady: !!(built.report.projectChecks.analysis && built.report.projectChecks.analysis.localEvidenceReady),
    written: 'W08 quality report (redacted MD/JSON)'
  }, null, 2));
}

function runValidate(args) {
  const archive = loadArchiveInput(args.archive);
  const sourceMode = archive.rounds.length ? archive.rounds[0].sourceType : 'none';
  console.log(JSON.stringify({
    ok: true,
    format: archive.format,
    formatVersion: archive.formatVersion,
    roundCount: archive.rounds.length,
    sourceMode,
    projectSummaryPresent: !!archive.projectSummary,
    targetCommitPresent: archive.targetCommit !== null,
    generatedAt: archive.generatedAt
  }, null, 2));
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) { console.log(USAGE); return; }
  if (args.command === 'collect') await runCollect(args);
  else if (args.command === 'archive') runArchive(args);
  else if (args.command === 'report') runReport(args);
  else if (args.command === 'validate') runValidate(args);
}

main().catch((error) => {
  console.error('W08 质量中心操作失败：' + safeCliMessage(error));
  process.exitCode = 1;
});
