#!/usr/bin/env node
/*
 * W10 工程质量门禁与自动化决策只读本地 CLI
 * - 显式读取普通文件：四组本地检查 summary.json、W09 状态或按日日报、策略、限时豁免声明、上次 W10 报告；
 * - 显式完整目标 Git SHA（40/64 位）与评估时钟（默认当前 UTC 时间）；
 * - 输出可解析 JSON/Markdown 决策（通过/警告/阻断/证据不足，退出码 0/10/20/30；输入/IO/策略错误 1）；
 * - 仅本地建议，绝不授予合并/发布权限；不执行项目脚本/任意命令、不联网、不写回输入；可选 --out-dir 原子写新证据目录。
 */
import fs from 'node:fs';
import path from 'node:path';
import { loadWorkbenchCore } from './w04-receipt.mjs';
import { resolveSafeNewEvidenceDir, resolveRealEvidenceRoot, readExplicitRegularFile, safeCliMessage } from './w08-io.mjs';
import { SafeCliError, failSafe } from './w06-safe-io.mjs';

const core = loadWorkbenchCore();

const USAGE = `W10 工程质量门禁与自动化决策中心（只读离线、本地建议）
用法：
  node spikes/workbench/tools/w10-gate.mjs --local-summary <summary.json> --w09 <W09状态或日报.json> --target-sha <完整40/64位SHA> [选项]

输入选项（均显式普通文件，拒绝符号链接/目录/超限，不扫描同目录）：
  --local-summary <路径>  scripts/local_checks.py 原始 summary.json（四组 contracts/synthetic/art-preview/native-workshop）
  --w09 <路径>            W09 状态或按日日报 JSON（日报只使用所选日 day 的日末快照字段，不使用未来完整状态）
  --w09-day <YYYY-MM-DD>  当 --w09 为 W09 状态时选择 UTC 日（默认 state.lastDay；对日报输入不可改选）
  --policy <路径>         W10 门禁策略 JSON（≤64 KiB；省略用内置默认策略）
  --waivers <路径>        W10 限时豁免声明 JSON（≤256 KiB；本地声明不代表真正审批）
  --previous <路径>       上次 W10 门禁报告 JSON（只读回读校验后用于跨报告复核）
  --target-sha <SHA>      必填：完整 40/64 位十六进制目标 Git 提交 SHA（不接受短前缀/通配）
  --now <ISO时间>         评估时刻（UTC ISO 时间；默认当前本地 UTC 时钟；可控时钟用于测试/复审）
  --mode <precheck|merge> 模式（默认 precheck 提交前预检；merge 为合并前本地评估；均不授予合并权限）
  --format <json|markdown> 标准输出格式（默认 json）
  --out-dir <evidence/新目录> 可选：原子写入新证据目录（w10-gate-report.redacted.json/.md，0600/0700，拒绝覆盖/受保护命名）
  --help, -h              显示本说明

决策与退出码（互不相同，输出 JSON 同时含 decision/exitCode）：
  0   pass         通过（仅本地建议；合成/演示永不通过）
  10  warn         警告（存在未确认性能变慢、已豁免/即将到期豁免或策略警告）
  20  blocked      阻断（硬性检查失败/矛盾、真实测试失败、版本/目标/脏树/时间完整性、兼容性、硬规则越权等）
  30  insufficient 证据不足（缺四组检查/缺结果、W09 缺失/未执行/错版本/覆盖缺测/历史不可还原/预算指标缺失或口径不兼容/合成演示等）
  1   参数、输入文件、策略/报告校验、IO 错误（不写出半成品；错误脱敏）

规则摘要：
  - 硬性项目检查（四组本地检查）、版本/目标/脏树完整性、真实测试失败、关键缺证、兼容性、未来/过期时间完整性不可豁免；
  - 限时豁免仅可针对策略允许的性能/资源预算或已确认 W09 性能回归，必须精确匹配规则/线/对象/范围/完整目标 SHA/有效期，重复冲突/通配/越权/过期无效；
  - W09 小型套件不是全项目检查；V/T/D/W 为既有已知缺口（非失败、不计分、不冒充覆盖）；
  - 性能/资源预算按实际可比指标、单位/范围评估（测试耗时 ms、CPU pct、RSS MB、CPU 时间 ms）；缺失/口径不兼容标缺口不补零；
  - 合成演示与真实严格隔离；报告 JSON 可确定性回读校验；结果仅本地建议，绝不授予合并/发布权限。
`;

function isIsoTime(value) {
  if (typeof value !== 'string' || value.length > 40) return false;
  if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$/.test(value)) return false;
  return Number.isFinite(Date.parse(value));
}

function isDayString(value) {
  if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const ms = Date.parse(value + 'T00:00:00.000Z');
  return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value;
}

function parseArgs(argv) {
  const args = {
    help: false, localSummary: null, w09: null, w09Day: null, policy: null, waivers: null,
    previous: null, targetSha: null, now: null, mode: 'precheck', format: 'json', outDir: null, seen: new Set()
  };
  const valued = ['--local-summary', '--w09', '--w09-day', '--policy', '--waivers', '--previous', '--target-sha', '--now', '--mode', '--format', '--out-dir'];
  if (argv.length === 1 && (argv[0] === '--help' || argv[0] === '-h' || argv[0] === 'help')) return { help: true };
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
    if (arg === '--local-summary') args.localSummary = value;
    else if (arg === '--w09') args.w09 = value;
    else if (arg === '--w09-day') {
      if (!isDayString(value)) failSafe('W09 日期参数无效（需有效 UTC YYYY-MM-DD）');
      args.w09Day = value;
    } else if (arg === '--policy') args.policy = value;
    else if (arg === '--waivers') args.waivers = value;
    else if (arg === '--previous') args.previous = value;
    else if (arg === '--target-sha') {
      if (!/^[0-9a-fA-F]{40}$/.test(value) && !/^[0-9a-fA-F]{64}$/.test(value)) {
        failSafe('目标提交 SHA 无效（需完整 40/64 位十六进制 Git SHA，不接受短前缀/通配）');
      }
      args.targetSha = value.toLowerCase();
    } else if (arg === '--now') {
      if (!isIsoTime(value)) failSafe('评估时刻无效（需 UTC ISO 时间）');
      args.now = new Date(Date.parse(value)).toISOString();
    } else if (arg === '--mode') {
      if (value !== 'precheck' && value !== 'merge') failSafe('门禁模式无效（仅支持 precheck/merge）');
      args.mode = value;
    } else if (arg === '--format') {
      if (value !== 'json' && value !== 'markdown') failSafe('输出格式无效（仅支持 json/markdown）');
      args.format = value;
    } else if (arg === '--out-dir') args.outDir = value;
  }
  if (!args.targetSha) failSafe('缺少 --target-sha 完整目标提交 SHA（显式必需）');
  if (!args.localSummary && !args.w09) failSafe('至少需显式提供 --local-summary 或 --w09 证据输入之一');
  if (args.w09Day && !args.w09) failSafe('--w09-day 只能与 --w09 联用');
  return args;
}

function safeCoreFailure(result, fallback) {
  if (result && Array.isArray(result.errors) && result.errors.length > 0 && result.errors[0] && typeof result.errors[0].message === 'string') {
    const msg = result.errors[0].message;
    if (/^[\u4e00-\u9fffA-Za-z0-9（）：:、，,\s.\-–—0-9/]{1,180}$/.test(msg)) failSafe(msg);
  }
  failSafe(fallback);
}

function readW09Input(filePath, w09Day) {
  const text = readExplicitRegularFile(filePath, core.W09_MAX_REPORT_BYTES, 'W09 证据');
  let raw;
  try { raw = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text); } catch (error) { failSafe('W09 证据不是有效 JSON'); }
  if (raw && raw.reportType === core.W09_REPORT_FORMAT) {
    const parsed = core.parseW09DailyReportText(text);
    if (!parsed.ok) safeCoreFailure(parsed, 'W09 日报校验未通过（脱敏错误）');
    if (w09Day && w09Day !== parsed.report.day) failSafe('--w09-day 与 W09 日报所选日期不一致（日报输入固定使用其日末快照）');
    return parsed.report;
  }
  if (raw && raw.format === core.W09_STATE_FORMAT) {
    const parsed = core.parseW09StateText(text);
    if (!parsed.ok) safeCoreFailure(parsed, 'W09 状态校验未通过（脱敏错误）');
    return parsed.state;
  }
  failSafe('W09 输入既不是 W09 状态也不是按日日报');
}

function writeOutputDirectory(targetDir, files) {
  const realEvidence = resolveRealEvidenceRoot();
  let stageDir = null;
  try {
    stageDir = fs.mkdtempSync(path.join(realEvidence, '.w10-tmp-'));
    try { fs.chmodSync(stageDir, 0o700); } catch (error) { /* 尽力设置 */ }
    for (const item of files) {
      const target = path.join(stageDir, item.name);
      const expectedBytes = Buffer.byteLength(item.text, 'utf8');
      if (item.maxBytes && expectedBytes > item.maxBytes) failSafe('W10 报告输出超过字节上限（未写出）');
      fs.writeFileSync(target, item.text, { flag: 'wx', mode: 0o600 });
      try { fs.chmodSync(target, 0o600); } catch (error) { /* 尽力设置 */ }
      const stat = fs.statSync(target);
      if (stat.size !== expectedBytes) failSafe('W10 报告实际字节校验失败（未写出）');
      const back = fs.readFileSync(target, 'utf8');
      if (back !== item.text) failSafe('W10 报告回读校验失败（未写出）');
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
    stageDir = null;
  } catch (error) {
    if (stageDir) {
      try { fs.rmSync(stageDir, { recursive: true, force: true }); } catch (inner) { /* 已清理 */ }
    }
    if (error instanceof SafeCliError) throw error;
    failSafe('写入 W10 报告失败（已清理暂存，未留下半成品）');
  }
}

function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.help) {
    process.stdout.write(USAGE);
    return;
  }
  let outTarget = null;
  if (args.outDir) outTarget = resolveSafeNewEvidenceDir(args.outDir).targetDir;
  const evaluatedAt = args.now || new Date().toISOString();
  let localSummary = null;
  if (args.localSummary) {
    const text = readExplicitRegularFile(args.localSummary, core.W08_MAX_SUMMARY_BYTES, '本地检查摘要');
    const parsed = core.parseW08LocalChecksSummaryText(text);
    if (!parsed.ok) safeCoreFailure(parsed, '本地检查摘要校验未通过（脱敏错误）');
    localSummary = parsed.summary;
  }
  let w09Input = null;
  if (args.w09) w09Input = readW09Input(args.w09, args.w09Day);
  let policy = core.w10DefaultPolicy();
  if (args.policy) {
    const text = readExplicitRegularFile(args.policy, core.W10_MAX_POLICY_BYTES, 'W10 策略');
    const parsed = core.parseW10PolicyText(text);
    if (!parsed.ok) safeCoreFailure(parsed, 'W10 策略校验未通过（脱敏错误）');
    policy = parsed.policy;
  }
  let waivers = null;
  if (args.waivers) {
    const text = readExplicitRegularFile(args.waivers, core.W10_MAX_WAIVERS_BYTES, 'W10 豁免声明');
    const parsed = core.parseW10WaiversText(text);
    if (!parsed.ok) safeCoreFailure(parsed, 'W10 豁免声明校验未通过（脱敏错误）');
    waivers = parsed.waivers;
  }
  let previousReport = null;
  if (args.previous) {
    const text = readExplicitRegularFile(args.previous, core.W10_MAX_REPORT_BYTES, '上次 W10 门禁报告');
    const parsed = core.parseW10GateReportText(text);
    if (!parsed.ok) safeCoreFailure(parsed, '上次 W10 门禁报告回读校验未通过（脱敏错误）');
    previousReport = parsed.report;
  }
  const evaluated = core.w10EvaluateFromRawInputs({
    mode: args.mode,
    policy: policy,
    targetSha: args.targetSha,
    evaluatedAt: evaluatedAt,
    localSummary: localSummary,
    w09Input: w09Input,
    w09Day: args.w09Day || null,
    waivers: waivers,
    previousReport: previousReport
  });
  if (!evaluated.ok) safeCoreFailure(evaluated, 'W10 门禁评估失败（脱敏错误）');
  const report = evaluated.report;
  const reportJson = core.w10SerializeGateReportJson(report);
  const reportMd = core.w10RenderGateReportMarkdown(report);
  if (reportJson === null || reportMd === null) failSafe('W10 门禁报告序列化校验失败（脱敏错误）');
  const jsonBytes = Buffer.byteLength(reportJson, 'utf8');
  const mdBytes = Buffer.byteLength(reportMd, 'utf8');
  if (jsonBytes > core.W10_MAX_REPORT_BYTES || mdBytes > core.W10_MAX_REPORT_BYTES) failSafe('W10 门禁报告超过字节上限');
  const readback = core.parseW10GateReportText(reportJson);
  if (!readback.ok) failSafe('W10 门禁报告写出前回读校验失败（脱敏错误）');
  if (outTarget) {
    const names = core.w10GateReportFileNames();
    writeOutputDirectory(outTarget, [
      { name: names.json, text: reportJson, maxBytes: core.W10_MAX_REPORT_BYTES },
      { name: names.markdown, text: reportMd, maxBytes: core.W10_MAX_REPORT_BYTES }
    ]);
  }
  if (args.format === 'markdown') process.stdout.write(reportMd);
  else process.stdout.write(reportJson);
  process.exitCode = report.exitCode;
}

try {
  main();
} catch (error) {
  process.stderr.write('W10 门禁评估失败：' + safeCliMessage(error) + '\n');
  process.exitCode = 1;
}
