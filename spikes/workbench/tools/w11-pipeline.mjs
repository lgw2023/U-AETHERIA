#!/usr/bin/env node
/*
 * W11 自动化工程验证流水线与统一任务编排中心 CLI
 * - 前台有界离线执行；只读计划预览；白名单任务 DAG；显式导入；恢复校验；回执/对比校验。
 * - 不做合并/发布/审批、不联网、不安装、不写工作树外（本地检查原件仅写显式安全外部父目录）。
 */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
import { loadW11Core } from './w11-core-loader.mjs';
import { SafeCliError, failSafe, WORKBENCH_ROOT, EVIDENCE_ROOT } from './w06-safe-io.mjs';
import { readExplicitRegularFile, resolveRealEvidenceRoot, safeCliMessage } from './w08-io.mjs';
import { validateArtifactParent, createTaskHandlers } from './w11-handlers.mjs';
import { runPipeline, verifyOldRunForResume } from './w11-engine.mjs';
import { sha256Text, killAllTrackedChildren } from './w11-process.mjs';
import { snapshotGit } from './w11-git.mjs';

const { core: WC, w11: W11 } = loadW11Core();
const REPO_ROOT = path.resolve(WORKBENCH_ROOT, '..', '..');
const PROTECTED_PREFIXES = ['w05-long-', 'w06-independent', 'w07-independent-', 'w08-independent-', 'w09-independent-', 'w10-independent-', 'w11-independent-'];
const SAFE_NAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/;

const USAGE = `W11 自动化工程验证流水线与统一任务编排中心（离线、前台有界、仅本地建议）
用法：
  node tools/w11-pipeline.mjs plan    --config <计划.json> [选项] [--format json|text]
  node tools/w11-pipeline.mjs run     --config <计划.json> --out-dir <evidence/w11-新目录> [选项]
  node tools/w11-pipeline.mjs resume  --run-dir <旧目录> --out-dir <新目录> --config <计划.json> [相同选项]
  node tools/w11-pipeline.mjs verify  --receipt <w11-receipt.redacted.json> [--format json|markdown]
  node tools/w11-pipeline.mjs compare --previous <回执.json> --current <回执.json> [--format json|markdown]
  node tools/w11-pipeline.mjs --help

选项（均显式，拒绝未知/重复/越界）：
  --config <路径>            版本化 W11 计划 JSON（别名 --plan；u-aetheria-w11-pipeline-plan/1.0）
  --out-dir <evidence/新目录> 运行/恢复的新证据目录（仅工作台 evidence 下新子目录，拒绝覆盖/受保护命名）
  --run-dir <evidence/旧目录> 显式恢复来源（别名 --resume-from；校验指纹/来源/时效，仅复用有效原始检查/巡检，W10 门禁/归档/清单每次重跑）
  --artifact-parent <目录>   本地检查 synthetic 的安全外部父目录（别名 --output-parent；只允许仓库外真实 SSD1 外部目录或显式平台临时父目录）
  --local-summary <路径>     显式导入既有项目本地检查 summary.json（别名 --import-local-summary；可完整四组或部分）
  --w09-from <路径>          从既有 W09 真实状态延续（别名 --import-w09-state；不接受合成演示）
  --w09-baseline-sha <SHA>   显式跨干净提交完整 40/64 位基线 SHA（必须与既有固定基线一致）
  --policy/--waivers/--previous <路径> 传递给 W10 门禁的显式输入（别名 --import-policy/--import-waivers/--import-previous-report）
  --mode <precheck|merge>    覆盖计划中的 W10 模式
  --target-sha <SHA>         可选校验：必须等于当前完整 Git HEAD（不接受短前缀）
  --now <ISO时间>            可选 W10 人工评估时钟（受控复验；清单标 failed，不代表当前可交付）
  --plan-only, --dry-run     run 时仅做只读计划预览（不执行、不写文件、不上锁）
  --progress <jsonl|none>    运行进度事件输出（默认 jsonl；最终摘要行始终输出）
  --format <json|text|markdown> plan/verify/compare 输出格式
  --help, -h                 显示说明

退出码：
  0 通过（仅本地建议）；10 警告；20 阻断（检查失败/门禁阻断）；30 证据不足；
  1 参数/配置/输入/恢复校验/执行错误（脱敏错误；运行中执行错误仍保留脱敏回执与诊断）；
  75 同一流水线并发重入锁被占用；130/143 被 SIGINT/SIGTERM 取消（清理子进程树/锁/临时目录）。
`;

const FLAG_ALIASES = {
  '--plan': '--config',
  '--output-parent': '--artifact-parent',
  '--local-summary': '--local-summary',
  '--import-local-summary': '--local-summary',
  '--import-w09-state': '--w09-from',
  '--import-policy': '--policy',
  '--import-waivers': '--waivers',
  '--import-previous-report': '--previous',
  '--resume-from': '--run-dir'
};
function parseFlags(argv, allowed, command) {
  const args = { seen: new Set() };
  const rawSeen = new Set();
  for (let i = 0; i < argv.length; i += 1) {
    let raw = argv[i];
    if (raw === '--help' || raw === '-h') return { help: true };
    let isBool = false;
    if (raw === '--plan-only' || raw === '--dry-run') {
      isBool = true;
      if (!allowed.includes(raw)) failSafe('W11 CLI 包含未知参数');
      const bkey = raw === '--plan-only' ? 'planOnly' : 'dryRun';
      args[bkey] = true;
      continue;
    }
    let value = null;
    if (raw.includes('=')) {
      const idx = raw.indexOf('=');
      value = raw.slice(idx + 1);
      raw = raw.slice(0, idx);
    }
    if (!allowed.includes(raw)) failSafe('W11 CLI 包含未知参数');
    if (rawSeen.has(raw)) failSafe('W11 CLI 参数重复');
    rawSeen.add(raw);
    const canonical = FLAG_ALIASES[raw] || raw;
    if (args.seen.has(canonical)) failSafe('W11 CLI 参数重复');
    args.seen.add(canonical);
    if (value === null) {
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('W11 CLI 参数缺少取值');
      value = argv[i + 1];
      i += 1;
    }
    if (typeof value !== 'string' || value.length < 1 || value.length > 1024 || value.includes('\0')) failSafe('W11 CLI 参数取值无效');
    const key = canonical.replace(/^--/, '').replace(/-([a-z])/g, (m, c) => c.toUpperCase());
    args[key] = value;
  }
  const VALID_MODE = ['precheck', 'merge'];
  if (args.mode !== undefined && VALID_MODE.indexOf(args.mode) === -1) failSafe('W11 CLI 模式无效');
  if (args.format !== undefined && (command === 'plan' ? ['json', 'text'] : ['json', 'markdown']).indexOf(args.format) === -1) failSafe('W11 CLI 输出格式无效');
  if (args.progress !== undefined && ['jsonl', 'none'].indexOf(args.progress) === -1) failSafe('W11 CLI 进度格式无效');
  for (const key of ['targetSha', 'w09BaselineSha']) {
    if (args[key] !== undefined) {
      if (!/^(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})$/.test(args[key])) failSafe('W11 CLI 显式 SHA 需为完整 40/64 位十六进制');
      args[key] = args[key].toLowerCase();
    }
  }
  if (args.now !== undefined) {
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(args.now) || !Number.isFinite(Date.parse(args.now))) failSafe('W11 CLI 时钟 ISO 时间无效');
    args.now = new Date(Date.parse(args.now)).toISOString();
  }
  return args;
}

function resolveEvidenceDir(raw, label, mustExist) {
  if (typeof raw !== 'string' || raw.length < 1 || raw.length > 512 || raw.includes('\0')) failSafe(label + '参数无效');
  const realEvidence = resolveRealEvidenceRoot();
  const candidate = path.isAbsolute(raw) ? path.resolve(raw) : path.resolve(WORKBENCH_ROOT, raw);
  const base = path.basename(candidate);
  const parent = path.dirname(candidate);
  if (!SAFE_NAME_RE.test(base) || base === '.' || base === '..') failSafe(label + '目录名无效');
  if (PROTECTED_PREFIXES.some((p) => base.toLowerCase().startsWith(p))) failSafe(label + '命名受保护（禁止覆盖历史/独立证据命名）');
  let realParent;
  try { realParent = fs.realpathSync(parent); } catch (error) { failSafe(label + '父级无效'); }
  if (realParent !== realEvidence) failSafe(label + '必须位于 spikes/workbench/evidence 真实目录的直接子目录（拒绝符号链接越界/嵌套/工作台外）');
  const targetDir = path.join(realParent, base);
  let exists = false;
  try {
    const st = fs.lstatSync(targetDir);
    exists = true;
    if (mustExist) {
      if (st.isSymbolicLink() || !st.isDirectory()) failSafe(label + '必须是真实已存在目录');
    }
  } catch (error) {
    if (!error || error.code !== 'ENOENT') failSafe(label + '状态无效');
  }
  if (mustExist && !exists) failSafe(label + '不存在');
  if (!mustExist && exists) failSafe(label + '已存在（拒绝覆盖历史证据）');
  return { targetDir: targetDir, evidenceRoot: realEvidence };
}

function gitSnapshot() {
  try { return snapshotGit(REPO_ROOT); } catch (error) { failSafe('无法读取当前 Git 完整提交 SHA/脏状态/内容指纹'); }
}

function parseJsonSafe(text, label) {
  let raw;
  try { raw = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text); } catch (error) { failSafe(label + '不是有效 JSON'); }
  return raw;
}

function loadPlanConfig(configPath) {
  const text = readExplicitRegularFile(configPath, W11.W11_MAX_CONFIG_BYTES, 'W11 计划配置');
  const raw = parseJsonSafe(text, 'W11 计划配置');
  const v = W11.w11ValidatePlan(raw);
  if (!v.ok) failSafe(v.errors[0].message || 'W11 计划配置校验失败');
  return v.plan;
}

function makeInputSummary(alias, kind, text) {
  return { alias: alias, kind: kind, sha256: sha256Text(text), bytes: Buffer.byteLength(text, 'utf8'), valid: true };
}
function addInput(list, alias, kind, text) {
  if (list.some((x) => x.alias === alias)) failSafe('W11 输入别名重复');
  list.push(makeInputSummary(alias, kind, text));
}
function looksSyntheticW10Report(report) {
  const inp = report && report.inputs ? report.inputs : {};
  if (inp.localSummary && inp.localSummary.syntheticDemo === true) return true;
  if (inp.w09Evidence && inp.w09Evidence.synthetic === true) return true;
  const prev = inp.previousContext;
  if (prev && Array.isArray(prev.findings) && prev.findings.some((f) => f && (f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC' || f.ruleId === 'W09-SYNTHETIC-DEMO'))) return true;
  return false;
}

function checkUnusedFlags(plan, args) {
  const hasLocal = plan.tasks.some((t) => t.type === 'project-local-checks');
  const hasW09 = plan.tasks.some((t) => t.type === 'w09-patrol');
  const hasGate = plan.tasks.some((t) => t.type === 'w10-gate');
  if (!hasLocal && (args.localSummary || args.artifactParent)) failSafe('计划无本地检查任务，不接受 --local-summary/--artifact-parent');
  if (!hasW09 && (args.w09From || args.w09BaselineSha)) failSafe('计划无 W09 巡检任务，不接受 --w09-from/--w09-baseline-sha');
  if (!hasGate && (args.policy || args.waivers || args.previous || args.mode || args.now)) failSafe('计划无 W10 门禁任务，不接受门禁参数');
}

function planPreview(args) {
  const plan = loadPlanConfig(args.config);
  checkUnusedFlags(plan, args);
  const localTask = plan.tasks.find((t) => t.type === 'project-local-checks') || null;
  const w09Task = plan.tasks.find((t) => t.type === 'w09-patrol') || null;
  const gateTask = plan.tasks.find((t) => t.type === 'w10-gate') || null;
  let localSource = null;
  if (localTask) {
    const cfgSource = localTask.config.source;
    if (args.localSummary) {
      if (cfgSource === 'run-synthetic') failSafe('配置指定运行 synthetic，不接受 --local-summary 覆盖');
      localSource = 'import';
    } else if (cfgSource === 'import') localSource = 'import';
    else localSource = 'run-synthetic';
  }
  if (args.artifactParent !== undefined) validateArtifactParent(args.artifactParent);
  const w09FromCfg = Boolean(w09Task && w09Task.config.from);
  const baselineCfg = Boolean(w09Task && w09Task.config.baselineSha);
  const w09FromConfigured = Boolean(args.w09From || w09FromCfg);
  const baselineConfigured = Boolean(args.w09BaselineSha || baselineCfg);
  if (baselineConfigured && !w09FromConfigured) failSafe('W09 显式基线 SHA 必须与 --w09-from 或配置 from 联用');
  if (localSource === 'import' && !args.localSummary && localTask && localTask.config.source === 'import') {
    // 预览允许，但明确提示需要导入
  }
  const warnings = [];
  if (localSource === 'run-synthetic' && !args.artifactParent) warnings.push('运行真实本地检查 synthetic 时需显式提供安全外部 --artifact-parent（当前为预览，不执行）');
  if (localSource === 'import' && !args.localSummary) warnings.push('计划要求/选择导入本地摘要，正式运行时需显式提供 --local-summary');
  if (w09FromConfigured && !args.w09From && w09Task && w09Task.config.from) warnings.push('W09 延续状态来自计划配置（预览不回显路径）');
  const tasks = plan.tasks.map((t) => {
    const cfg = Object.assign({}, t.config);
    if (t.type === 'w09-patrol' && cfg.from) { cfg.hasFrom = true; delete cfg.from; }
    return { id: t.id, type: t.type, dependsOn: t.dependsOn.slice(), timeoutMs: t.timeoutMs, retries: t.retries, config: cfg };
  });
  const preview = {
    format: 'u-aetheria-w11-plan-preview', formatVersion: '1.0',
    pipelineId: plan.pipelineId, rulesVersion: plan.rulesVersion, planFingerprint: plan.planFingerprint,
    description: plan.description, maxConcurrency: plan.maxConcurrency,
    topologicalOrder: plan.topologicalOrder, layers: plan.layers, tasks: tasks,
    sourceResolution: {
      localSource: localSource,
      externalArtifactParentRequired: localSource === 'run-synthetic',
      localSummaryRequired: localSource === 'import',
      w09FromConfigured: w09FromConfigured,
      w09BaselineConfigured: baselineConfigured,
      w09BaselineSha: args.w09BaselineSha || (w09Task && w09Task.config.baselineSha) || null,
      gateMode: gateTask ? (args.mode || gateTask.config.mode) : null,
      policyProvided: Boolean(args.policy), waiversProvided: Boolean(args.waivers), previousProvided: Boolean(args.previous),
      artifactParentProvided: Boolean(args.artifactParent), targetShaVerifiedAgainstHead: false
    },
    readOnly: true, executed: false, writes: false, warnings: warnings,
    limitations: W11.W11_LIMITATIONS.slice(0, 4), policyBoundaries: W11.W11_POLICY_BOUNDARIES.slice(0, 4)
  };
  if (args.format === 'text') {
    const lines = [];
    lines.push('W11 计划预览（只读，不执行、不写文件、不上锁）');
    lines.push('流水线：' + preview.pipelineId + '；规则：' + preview.rulesVersion + '；最大并发：' + preview.maxConcurrency);
    lines.push('拓扑顺序：' + preview.topologicalOrder.join(' → '));
    preview.tasks.forEach((t) => {
      lines.push('- ' + t.id + ' [' + t.type + '] 依赖=[' + (t.dependsOn.join(',') || '无') + '] 超时=' + t.timeoutMs + 'ms 重试=' + t.retries + ' 配置=' + JSON.stringify(t.config));
    });
    lines.push('输入提示：本地来源=' + localSource + '；W09 延续=' + w09FromConfigured + '；门禁模式=' + preview.sourceResolution.gateMode);
    preview.warnings.forEach((w) => lines.push('提示：' + w));
    process.stdout.write(lines.join('\n') + '\n');
  } else {
    process.stdout.write(JSON.stringify(preview, null, 2) + '\n');
  }
  return 0;
}

function preparePreflight(args, requireArtifactParent) {
  const plan = loadPlanConfig(args.config);
  checkUnusedFlags(plan, args);
  const git = gitSnapshot();
  if (args.targetSha && args.targetSha !== git.head) failSafe('显式目标 SHA 与当前完整 HEAD 不一致（拒绝评估错目标）');
  const localTask = plan.tasks.find((t) => t.type === 'project-local-checks') || null;
  const w09Task = plan.tasks.find((t) => t.type === 'w09-patrol') || null;
  const gateTask = plan.tasks.find((t) => t.type === 'w10-gate') || null;
  const inputs = [];
  let policyObject = WC.w10DefaultPolicy();
  const effective = { gateMode: null, gateNow: null, localSource: null, w09FromText: null, w09BaselineSha: null, policyText: null, waiversText: null, previousText: null, localSummaryText: null };
  const overridePaths = { localSummary: null, w09From: null, policy: null, waivers: null, previous: null };
  let artifactParentReal = null;
  if (localTask) {
    const cfgSource = localTask.config.source;
    if (args.localSummary) {
      if (cfgSource === 'run-synthetic') failSafe('配置指定运行 synthetic，不接受 --local-summary 覆盖');
      effective.localSource = 'import';
      const text = readExplicitRegularFile(args.localSummary, WC.W08_MAX_SUMMARY_BYTES, '本地检查摘要');
      const parsed = WC.parseW08LocalChecksSummaryText(text);
      if (!parsed.ok) failSafe(parsed.errors[0].message || '本地检查摘要校验失败');
      if (parsed.summary.w08_synthetic_demo === true) failSafe('真实流水线不接受合成演示本地检查摘要');
      effective.localSummaryText = text;
      overridePaths.localSummary = args.localSummary;
      addInput(inputs, 'local-summary', 'local-summary', text);
    } else if (cfgSource === 'import') failSafe('计划要求导入既有本地检查摘要，需显式提供 --local-summary');
    else effective.localSource = 'run-synthetic';
    if (args.artifactParent !== undefined) {
      artifactParentReal = validateArtifactParent(args.artifactParent);
    }
    if (effective.localSource === 'run-synthetic' && requireArtifactParent && !artifactParentReal) failSafe('运行真实本地检查 synthetic 需要显式安全外部 --artifact-parent');
  }
  if (w09Task) {
    const cfg = w09Task.config;
    const fromRaw = args.w09From || cfg.from || null;
    const baseline = args.w09BaselineSha || cfg.baselineSha || null;
    if (baseline && !fromRaw) failSafe('W09 显式基线 SHA 必须与 --w09-from 或配置 from 联用');
    if (fromRaw) {
      const text = readExplicitRegularFile(fromRaw, WC.W09_MAX_STATE_BYTES, 'W09 延续状态');
      const parsed = WC.parseW09StateText(text);
      if (!parsed.ok) failSafe(parsed.errors[0].message || 'W09 延续状态校验失败');
      if (parsed.state.synthetic === true) failSafe('真实流水线不接受合成演示 W09 状态');
      const state = parsed.state;
      if (baseline && (state.baseline.status !== 'fixed' || !state.baseline.version || state.baseline.version.gitCommit !== baseline)) failSafe('W09 显式基线与既有状态固定基线不一致');
      if (state.baseline.status !== 'fixed') {
        const existing = Array.isArray(state.baseline.runKeys) ? state.baseline.runKeys.length : 0;
        if (existing + cfg.runs < 4) failSafe('W09 延续状态与轮次不足以固定 3 轮基线并产生目标主巡检');
      }
      effective.w09FromText = text;
      effective.w09BaselineSha = baseline;
      if (args.w09From) overridePaths.w09From = args.w09From;
      addInput(inputs, 'w09-prev-state', 'w09-state', text);
    } else {
      effective.w09BaselineSha = null;
    }
  }
  if (gateTask) {
    effective.gateMode = args.mode || gateTask.config.mode;
    effective.gateNow = args.now || null;
    if (args.policy) {
      const text = readExplicitRegularFile(args.policy, WC.W10_MAX_POLICY_BYTES, 'W10 策略');
      const parsed = WC.parseW10PolicyText(text);
      if (!parsed.ok) failSafe(parsed.errors[0].message || 'W10 策略校验失败');
      effective.policyText = text;
      policyObject = parsed.policy;
      overridePaths.policy = args.policy;
      addInput(inputs, 'policy', 'policy', text);
    }
    if (args.waivers) {
      const text = readExplicitRegularFile(args.waivers, WC.W10_MAX_WAIVERS_BYTES, 'W10 有限豁免声明');
      const parsed = WC.parseW10WaiversText(text);
      if (!parsed.ok) failSafe(parsed.errors[0].message || 'W10 豁免校验失败');
      effective.waiversText = text;
      overridePaths.waivers = args.waivers;
      addInput(inputs, 'waivers', 'waivers', text);
    }
    if (args.previous) {
      const text = readExplicitRegularFile(args.previous, WC.W10_MAX_REPORT_BYTES, '上次 W10 报告');
      const parsed = WC.parseW10GateReportText(text);
      if (!parsed.ok) failSafe(parsed.errors[0].message || '上次 W10 报告回读校验失败');
      if (looksSyntheticW10Report(parsed.report)) failSafe('真实流水线不接受合成演示上次报告');
      effective.previousText = text;
      overridePaths.previous = args.previous;
      addInput(inputs, 'previous-report', 'previous-report', text);
    }
  }
  inputs.sort((a, b) => (a.alias < b.alias ? -1 : (a.alias > b.alias ? 1 : 0)));
  const overrideKey = {
    localSummary: overridePaths.localSummary ? path.resolve(overridePaths.localSummary) : null,
    w09From: overridePaths.w09From ? path.resolve(overridePaths.w09From) : null,
    policy: overridePaths.policy ? path.resolve(overridePaths.policy) : null,
    waivers: overridePaths.waivers ? path.resolve(overridePaths.waivers) : null,
    previous: overridePaths.previous ? path.resolve(overridePaths.previous) : null
  };
  const inputKey = inputs.map((x) => ({ alias: x.alias, kind: x.kind, sha256: x.sha256, bytes: x.bytes }));
  // 人工 --now 是本次评估时钟而非配置身份：恢复时必须允许按本次时钟重跑 W10 门禁
  const effectiveKey = {
    planFingerprint: plan.planFingerprint,
    git: { head: git.head, dirty: git.dirty },
    localSource: effective.localSource,
    gateMode: effective.gateMode,
    w09BaselineSha: effective.w09BaselineSha,
    overridePaths: overrideKey,
    artifactParentReal: artifactParentReal,
    inputs: inputKey
  };
  const configFingerprint = sha256Text(JSON.stringify(effectiveKey));
  // 兼容旧检查点（旧算法把 gateNow 纳入配置指纹）；新运行使用不含 gateNow 的配置指纹
  const legacyBase = {
    planFingerprint: plan.planFingerprint,
    git: { head: git.head, dirty: git.dirty },
    localSource: effective.localSource,
    gateMode: effective.gateMode,
    w09BaselineSha: effective.w09BaselineSha,
    overridePaths: overrideKey,
    artifactParentReal: artifactParentReal,
    inputs: inputKey
  };
  const legacyKeyCurrent = Object.assign({ planFingerprint: legacyBase.planFingerprint, git: legacyBase.git, localSource: legacyBase.localSource, gateMode: legacyBase.gateMode, gateNow: effective.gateNow, w09BaselineSha: legacyBase.w09BaselineSha, overridePaths: legacyBase.overridePaths, artifactParentReal: legacyBase.artifactParentReal, inputs: legacyBase.inputs }, {});
  const legacyKeyNull = Object.assign({}, legacyKeyCurrent, { gateNow: null });
  const configFingerprints = Array.from(new Set([configFingerprint, sha256Text(JSON.stringify(legacyKeyCurrent)), sha256Text(JSON.stringify(legacyKeyNull))]));
  const evaluationClockMs = effective.gateNow ? Date.parse(effective.gateNow) : Date.now();
  const secrets = [WORKBENCH_ROOT, REPO_ROOT, EVIDENCE_ROOT, artifactParentReal].filter(Boolean);
  return {
    plan: plan, git: git, inputs: inputs, configFingerprint: configFingerprint, configFingerprints: configFingerprints,
    planFingerprint: plan.planFingerprint, effective: effective, artifactParentReal: artifactParentReal,
    secrets: secrets, effectiveKey: effectiveKey, policy: policyObject, evaluationClockMs: evaluationClockMs
  };
}

function createControl() {
  return {
    aborted: false, signal: null, listeners: new Set(),
    abort(sig) {
      if (this.aborted) return;
      this.aborted = true;
      this.signal = sig;
      for (const fn of Array.from(this.listeners)) { try { fn(sig); } catch (error) { /* 已取消 */ } }
    }
  };
}

function lockFilePath(pipelineId) {
  const realEvidence = resolveRealEvidenceRoot();
  const hash = crypto.createHash('sha256').update(pipelineId).digest('hex').slice(0, 24);
  return path.join(realEvidence, '.w11-lock-' + hash + '.json');
}
function acquireLock(pipelineId, runId) {
  const lockPath = lockFilePath(pipelineId);
  let fd;
  try { fd = fs.openSync(lockPath, 'wx', 0o600); } catch (error) { if (error && error.code === 'EEXIST') failSafe('W11_LOCK_BUSY:同一流水线并发重入已拒绝（任务锁已被占用）'); failSafe('W11 任务锁创建失败'); }
  try {
    fs.writeFileSync(fd, JSON.stringify({ format: 'u-aetheria-w11-lock', formatVersion: '1.0', pipelineId: pipelineId, runId: runId, pid: process.pid, startedAt: new Date().toISOString() }) + '\n');
  } finally { fs.closeSync(fd); }
  return lockPath;
}
function releaseLock(lockPath) {
  if (!lockPath) return;
  try {
    const realEvidence = resolveRealEvidenceRoot();
    if (path.dirname(lockPath) !== realEvidence || !path.basename(lockPath).startsWith('.w11-lock-')) return;
    fs.unlinkSync(lockPath);
  } catch (error) { /* 已清理 */ }
}
function makeRunId() {
  return 'w11-' + Date.now().toString(36) + '-' + crypto.randomBytes(4).toString('hex');
}
function printFinal(result, progressMode) {
  const receipt = result.receipt;
  const finalEvent = {
    format: 'u-aetheria-w11-final', formatVersion: '1.0', type: 'w11-final',
    runId: result.runId, pipelineId: receipt.pipelineId, pipelineStatus: result.pipelineStatus,
    decision: result.decision, exitCode: result.exitCode, receiptFingerprint: result.receiptFingerprint,
    files: result.files, archivePresent: receipt.archive.present, restoredFromRunId: receipt.restoredFromRunId,
    checklistStatus: receipt.checklist ? receipt.checklist.status : null,
    deliveryReady: receipt.checklist ? receipt.checklist.deliveryReady : false
  };
  process.stdout.write(JSON.stringify(finalEvent) + '\n');
}

async function executeRun(args, preflight, outDirSpec, runId, restored) {
  const lockPath = acquireLock(preflight.plan.pipelineId, runId);
  let created = false;
  let listenersInstalled = false;
  const control = createControl();
  let safety = null;
  const onSig = (sig) => {
    control.abort(sig);
    if (!safety) {
      safety = setTimeout(() => { killAllTrackedChildren(); releaseLock(lockPath); process.exit(control.signal === 'SIGTERM' ? 143 : 130); }, 10000);
      if (typeof safety.unref === 'function') safety.unref();
    }
  };
  const onInt = () => onSig('SIGINT');
  const onTerm = () => onSig('SIGTERM');
  try {
    const targetDir = outDirSpec.targetDir;
    try { fs.mkdirSync(targetDir, { mode: 0o700 }); created = true; } catch (error) { failSafe('W11 运行目录创建失败（拒绝覆盖或父级不可写）'); }
    try { fs.chmodSync(targetDir, 0o700); } catch (error) { /* 继承权限 */ }
    process.on('SIGINT', onInt);
    process.on('SIGTERM', onTerm);
    listenersInstalled = true;
    const progress = args.progress === 'none' ? null : (ev) => { process.stdout.write(JSON.stringify(ev) + '\n'); };
    const result = await runPipeline({
      plan: preflight.plan, handlers: createTaskHandlers(preflight), outDirReal: targetDir,
      inputs: preflight.inputs, git: preflight.git, configFingerprint: preflight.configFingerprint,
      runId: runId, control: control, progress: progress, secrets: preflight.secrets,
      restored: restored || null, workspaceRoot: WORKBENCH_ROOT,
      gitProbe: () => snapshotGit(REPO_ROOT)
    });
    printFinal(result, args.progress || 'jsonl');
    if (result.decision === 'error') process.stderr.write('W11 流水线执行存在错误（已保留脱敏回执与诊断，退出码 1）\n');
    else if (result.decision === 'canceled') process.stderr.write('W11 流水线已取消（已清理子进程树、锁与临时目录，退出码 ' + result.exitCode + '）\n');
    return result.exitCode;
  } finally {
    if (safety) clearTimeout(safety);
    if (listenersInstalled) { process.removeListener('SIGINT', onInt); process.removeListener('SIGTERM', onTerm); }
    const runDir = outDirSpec.targetDir;
    try { if (created && fs.existsSync(runDir) && fs.statSync(runDir).isDirectory()) { const tmp = path.join(runDir, '.tmp'); if (fs.existsSync(tmp)) fs.rmSync(tmp, { recursive: true, force: true }); } } catch (error) { /* 已清理 */ }
    releaseLock(lockPath);
  }
}

async function cmdRun(args) {
  const outDirSpec = resolveEvidenceDir(args.outDir, '输出目录', false);
  const preflight = preparePreflight(args, true);
  const runId = makeRunId();
  return executeRun(args, preflight, outDirSpec, runId, null);
}

async function cmdResume(args) {
  const outDirSpec = resolveEvidenceDir(args.outDir, '恢复输出目录', false);
  const runDirSpec = resolveEvidenceDir(args.runDir, '旧运行目录', true);
  if (path.resolve(outDirSpec.targetDir) === path.resolve(runDirSpec.targetDir)) failSafe('恢复必须写入新目录，不得覆盖旧运行目录');
  const preflight = preparePreflight(args, true);
  const expected = {
    git: preflight.git, configFingerprints: preflight.configFingerprints, configFingerprint: preflight.configFingerprint,
    planFingerprint: preflight.planFingerprint, inputs: preflight.inputs, secrets: preflight.secrets,
    policy: preflight.policy, evaluationClockMs: preflight.evaluationClockMs
  };
  const restored = verifyOldRunForResume(runDirSpec.targetDir, expected);
  const runId = makeRunId();
  return executeRun(args, preflight, outDirSpec, runId, restored);
}

function cmdVerify(args) {
  const text = readExplicitRegularFile(args.receipt, W11.W11_MAX_RECEIPT_BYTES, 'W11 执行回执');
  const parsed = W11.w11ParseReceiptText(text);
  if (!parsed.ok) failSafe(parsed.errors[0].message || 'W11 回执回读校验失败');
  const receipt = parsed.receipt;
  if (args.format === 'markdown') {
    const md = W11.w11RenderReceiptMarkdown(receipt);
    if (!md) failSafe('W11 回执 Markdown 渲染失败');
    process.stdout.write(md);
  } else {
    process.stdout.write(JSON.stringify({
      ok: true, format: receipt.format, formatVersion: receipt.formatVersion,
      runId: receipt.runId, pipelineId: receipt.pipelineId, syntheticDemo: receipt.syntheticDemo,
      decision: receipt.decision, exitCode: receipt.exitCode, receiptFingerprint: receipt.receiptFingerprint,
      summary: receipt.summary
    }, null, 2) + '\n');
  }
  return 0;
}

function cmdCompare(args) {
  const prevText = readExplicitRegularFile(args.previous, W11.W11_MAX_RECEIPT_BYTES, '上次 W11 回执');
  const curText = readExplicitRegularFile(args.current, W11.W11_MAX_RECEIPT_BYTES, '当前 W11 回执');
  const prev = W11.w11ParseReceiptText(prevText);
  if (!prev.ok) failSafe(prev.errors[0].message || '上次回执回读校验失败');
  const cur = W11.w11ParseReceiptText(curText);
  if (!cur.ok) failSafe(cur.errors[0].message || '当前回执回读校验失败');
  const comp = W11.w11CompareReceipts(prev.receipt, cur.receipt);
  if (!comp.ok) failSafe(comp.errors[0].message || 'W11 历史对比失败');
  if (args.format === 'markdown') {
    const md = W11.w11RenderComparisonMarkdown(comp.comparison);
    if (!md) failSafe('W11 对比 Markdown 渲染失败');
    process.stdout.write(md);
  } else {
    process.stdout.write(JSON.stringify(comp.comparison, null, 2) + '\n');
  }
  return 0;
}

async function main(argv) {
  if (!argv.length || argv[0] === '--help' || argv[0] === '-h' || argv[0] === 'help') {
    process.stdout.write(USAGE);
    return 0;
  }
  const cmd = argv[0];
  let args; let result;
  if (cmd === 'plan') {
    args = parseFlags(argv.slice(1), ['--config', '--plan', '--local-summary', '--import-local-summary', '--w09-from', '--import-w09-state', '--w09-baseline-sha', '--policy', '--import-policy', '--waivers', '--import-waivers', '--previous', '--import-previous-report', '--mode', '--artifact-parent', '--output-parent', '--target-sha', '--now', '--format', '--plan-only', '--dry-run'], 'plan');
    if (args.help) { process.stdout.write(USAGE); return 0; }
    if (!args.config) failSafe('plan 需要 --config');
    result = planPreview(args);
  } else if (cmd === 'run') {
    args = parseFlags(argv.slice(1), ['--config', '--plan', '--out-dir', '--artifact-parent', '--output-parent', '--local-summary', '--import-local-summary', '--w09-from', '--import-w09-state', '--w09-baseline-sha', '--policy', '--import-policy', '--waivers', '--import-waivers', '--previous', '--import-previous-report', '--mode', '--target-sha', '--now', '--progress', '--plan-only', '--dry-run'], 'run');
    if (args.help) { process.stdout.write(USAGE); return 0; }
    if (args.planOnly || args.dryRun) {
      if (!args.config) failSafe('run --plan-only/--dry-run 需要 --config');
      result = planPreview(args);
    } else {
      if (!args.config || !args.outDir) failSafe('run 需要 --config 与 --out-dir');
      result = await cmdRun(args);
    }
  } else if (cmd === 'resume') {
    args = parseFlags(argv.slice(1), ['--run-dir', '--resume-from', '--out-dir', '--config', '--plan', '--artifact-parent', '--output-parent', '--local-summary', '--import-local-summary', '--w09-from', '--import-w09-state', '--w09-baseline-sha', '--policy', '--import-policy', '--waivers', '--import-waivers', '--previous', '--import-previous-report', '--mode', '--target-sha', '--now', '--progress'], 'resume');
    if (args.help) { process.stdout.write(USAGE); return 0; }
    if (!args.runDir || !args.outDir || !args.config) failSafe('resume 需要 --run-dir、--out-dir 与 --config');
    result = await cmdResume(args);
  } else if (cmd === 'verify') {
    args = parseFlags(argv.slice(1), ['--receipt', '--format'], 'verify');
    if (args.help) { process.stdout.write(USAGE); return 0; }
    if (!args.receipt) failSafe('verify 需要 --receipt');
    result = cmdVerify(args);
  } else if (cmd === 'compare') {
    args = parseFlags(argv.slice(1), ['--previous', '--current', '--format'], 'compare');
    if (args.help) { process.stdout.write(USAGE); return 0; }
    if (!args.previous || !args.current) failSafe('compare 需要 --previous 与 --current');
    result = cmdCompare(args);
  } else {
    failSafe('W11 CLI 未知子命令（仅支持 plan/run/resume/verify/compare）');
  }
  return result;
}

main(process.argv.slice(2)).then((code) => {
  process.exitCode = code;
}).catch((error) => {
  if (error instanceof SafeCliError && error.safeMessage.indexOf('W11_LOCK_BUSY:') === 0) {
    process.stderr.write('W11 流水线错误：同一流水线并发重入已拒绝（任务锁已被占用）\n');
    process.exitCode = 75;
    return;
  }
  process.stderr.write('W11 流水线错误：' + safeCliMessage(error) + '\n');
  process.exitCode = 1;
});
