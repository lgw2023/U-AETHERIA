#!/usr/bin/env node
/*
 * W06 可选正式长测快照复验命令（不参与日常回归；只读普通文件输入，向新的 evidence 子目录写入报告）。
 *
 * 用法：
 *   node spikes/workbench/tools/w06-formal-recheck.mjs --out-dir spikes/workbench/evidence/<新目录>
 *
 * 输入（只读，绝不修改所在目录）：
 *   evidence/w05-long-DcCS5K/snapshot.json（优化前，1799→96 下采样，1 段 RSS 异常，峰值 327.06 MB）
 *   evidence/w05-long-qNw5z9/snapshot.json（优化后，1799→96 下采样，0 段异常，峰值 68.80 MB）
 *
 * 输出仅允许 spikes/workbench/evidence 真实目录直接子目录中的新目录；拒绝覆盖、符号链接越界
 * 与 w05-long-* 受保护命名；错误与成功输出均不回显任意输入/输出路径。
 */
import path from 'node:path';
import { loadWorkbenchCore } from './w04-receipt.mjs';
import {
  EVIDENCE_ROOT,
  SafeCliError,
  failSafe,
  readRegularSnapshot,
  resolveSafeNewOutputDir,
  stageAndCommitOutput,
  writeExclusive
} from './w06-safe-io.mjs';

const PRE_PATH = path.join(EVIDENCE_ROOT, 'w05-long-DcCS5K', 'snapshot.json');
const POST_PATH = path.join(EVIDENCE_ROOT, 'w05-long-qNw5z9', 'snapshot.json');
const core = loadWorkbenchCore();
const USAGE = '用法：node spikes/workbench/tools/w06-formal-recheck.mjs --out-dir <spikes/workbench/evidence/新目录>';

function parseOutDir(argv) {
  let raw = null;
  for (let i = 0; i < argv.length; i += 1) {
    const arg = argv[i];
    if (arg === '--out-dir') {
      if (raw !== null) failSafe('--out-dir 只能提供一次');
      if (i + 1 >= argv.length || argv[i + 1].startsWith('--')) failSafe('缺少 --out-dir 输出目录');
      raw = argv[i + 1];
      i += 1;
    } else if (arg === '--help' || arg === '-h') {
      return { help: true };
    } else {
      failSafe('包含未知参数');
    }
  }
  if (!raw) failSafe('缺少 --out-dir');
  return { help: false, raw };
}

function approx(actual, expected, tolerance) {
  return typeof actual === 'number' && Number.isFinite(actual) && Math.abs(actual - expected) <= tolerance;
}

function peakOf(samples, field) {
  return samples.reduce((max, item) => Math.max(max, item[field]), -Infinity);
}

function main() {
  const parsedArgs = parseOutDir(process.argv.slice(2));
  if (parsedArgs.help) {
    console.log(USAGE);
    return;
  }
  // 输出边界先于输入读取校验，避免任何失败触碰正式长测目录。
  const output = resolveSafeNewOutputDir(parsedArgs.raw);
  const pre = readRegularSnapshot(PRE_PATH, '优化前');
  const post = readRegularSnapshot(POST_PATH, '优化后');

  const preReport = core.buildW06SingleReport(pre, {});
  const postReport = core.buildW06SingleReport(post, {});
  const compareReport = core.buildW06ComparisonReport(pre, post, {
    baselineAlias: '运行-01',
    candidateAlias: '运行-02',
    rules: core.DEFAULT_COMPARE_RULES
  });
  const preMarkdown = core.renderW06Markdown(preReport);
  const preJson = core.serializeW06ReportJson(preReport);
  const postMarkdown = core.renderW06Markdown(postReport);
  const postJson = core.serializeW06ReportJson(postReport);
  const compareMarkdown = core.renderW06Markdown(compareReport);
  const compareJson = core.serializeW06ReportJson(compareReport);

  const deterministic =
    core.serializeW06ReportJson(core.buildW06SingleReport(pre, {})) === preJson &&
    core.serializeW06ReportJson(core.buildW06SingleReport(post, {})) === postJson &&
    core.serializeW06ReportJson(core.buildW06ComparisonReport(pre, post, {
      baselineAlias: '运行-01',
      candidateAlias: '运行-02',
      rules: core.DEFAULT_COMPARE_RULES
    })) === compareJson;

  const prePeakMemory = peakOf(pre.resources.samples, 'memoryMB');
  const postPeakMemory = peakOf(post.resources.samples, 'memoryMB');
  const preThresholds = pre.meta.monitor.thresholds;
  const postThresholds = post.meta.monitor.thresholds;
  const preHits = pre.resources.samples.filter((item) => item.cpuPct >= preThresholds.cpuPct || item.memoryMB >= preThresholds.memoryMB).length;
  const postHits = post.resources.samples.filter((item) => item.cpuPct >= postThresholds.cpuPct || item.memoryMB >= postThresholds.memoryMB).length;
  const preHasAnomalyEvent = preReport.timeline.some((item) => item.category === 'resource_anomaly');
  const preHasWarnEvent = preReport.timeline.some((item) => item.category === 'warn_log');
  const postHasAnomalyEvent = postReport.timeline.some((item) => item.category === 'resource_anomaly');
  const peakEvents = (report) => report.timeline.filter((item) => item.category === 'resource_peak');
  const prePeakEvents = peakEvents(preReport);
  const postPeakEvents = peakEvents(postReport);
  const preMemoryPeakEvent = prePeakEvents.find((item) => item.metric === 'memory');
  const preCpuPeakEvent = prePeakEvents.find((item) => item.metric === 'cpu');
  const postMemoryPeakEvent = postPeakEvents.find((item) => item.metric === 'memory');
  const postCpuPeakEvent = postPeakEvents.find((item) => item.metric === 'cpu');
  const preAnomalyConclusion = preReport.conclusions.find((item) => item.title.includes('快照样本命中资源阈值'));
  const prePeakSampleAlias = preReport.resources.peaks.memory ? preReport.resources.peaks.memory.sampleAlias : null;

  const rawSecrets = {
    preTitle: pre.meta.title,
    preNote: pre.meta.note,
    preTaskId: pre.tasks[0].id,
    preTaskTitle: pre.tasks[0].title,
    preTestName: pre.tasks[0].tests[0].name,
    preLogMessage: pre.logs.map((item) => item.message).filter((message) => message.length > 20),
    preLogLocation: pre.logs.map((item) => item.location).filter(Boolean),
    postTitle: post.meta.title,
    postNote: post.meta.note,
    postTaskId: post.tasks[0].id,
    postTaskTitle: post.tasks[0].title,
    postTestName: post.tasks[0].tests[0].name,
    postLogMessage: post.logs.map((item) => item.message).filter((message) => message.length > 20),
    postLogLocation: post.logs.map((item) => item.location).filter(Boolean)
  };
  const compareReviewReasonTexts = compareReport.resources.reviewReasons.map((item) => item.text);
  const spanReason = compareReviewReasonTexts.find((text) => text.includes('采样跨度不同'));
  const downSampleReason = compareReviewReasonTexts.find((text) => text.includes('下采样策略说明'));
  const allReportText = [preMarkdown, preJson, postMarkdown, postJson, compareMarkdown, compareJson].join('\n');
  const secretValues = [];
  Object.keys(rawSecrets).forEach((key) => {
    const value = rawSecrets[key];
    if (Array.isArray(value)) value.forEach((item) => secretValues.push(item));
    else if (typeof value === 'string' && value.length >= 2) secretValues.push(value);
  });
  const leakedRawValues = secretValues.filter((value) => allReportText.includes(value));

  const checks = {
    preMonitorDownsampled: pre.meta.monitor.downsampled === true && pre.meta.monitor.downsamplePolicy !== 'none',
    preRawSampleCount1799: pre.meta.monitor.sampleCount === 1799,
    preSnapshotSamples96: pre.resources.samples.length === 96 && pre.meta.monitor.snapshotSampleCount === 96,
    preAnomalyMetadata1: pre.meta.monitor.anomalyCount === 1,
    prePeakMemory327_06: approx(prePeakMemory, 327.06, 0.001),
    preSnapshotThresholdHits17: preHits === 17 && preReport.resources.snapshotThresholdHitCount === 17,
    preReportHasResourceAnomaly: preHasAnomalyEvent && preHasWarnEvent,
    preReportHasDownsampleLimit: preReport.dataLimits.some((item) => item.code === 'downsampled'),
    preReportMarksBoundaryUncertain: preReport.timeline.some((item) =>
      item.category === 'resource_anomaly' && item.resourceAnomaly && item.resourceAnomaly.boundaryCertain === false),
    preReportAnomalyConclusion: !!preAnomalyConclusion && preAnomalyConclusion.severity === 'warning',
    prePeaksNeutralAndStatus: !!preMemoryPeakEvent && !!preCpuPeakEvent &&
      preMemoryPeakEvent.categoryLabel === '资源峰值' &&
      preMemoryPeakEvent.thresholdStatus === 'hit' && preMemoryPeakEvent.thresholdHit === true &&
      preMemoryPeakEvent.isPeak === true && preMemoryPeakEvent.isAnomaly === true &&
      preMemoryPeakEvent.description.includes('资源峰值') && preMemoryPeakEvent.description.includes('命中阈值') &&
      preCpuPeakEvent.categoryLabel === '资源峰值' &&
      preCpuPeakEvent.thresholdStatus === 'below' && preCpuPeakEvent.thresholdHit === false &&
      preCpuPeakEvent.isPeak === true && preCpuPeakEvent.isAnomaly === false &&
      preCpuPeakEvent.description.includes('资源峰值') && preCpuPeakEvent.description.includes('未命中阈值') &&
      preReport.resources.peaks.memory.thresholdStatus === 'hit' && preReport.resources.peaks.memory.thresholdHit === true &&
      preReport.resources.peaks.cpu.thresholdStatus === 'below' && preReport.resources.peaks.cpu.thresholdHit === false,
    preAnomalyEvidenceIncludesPeakSample: !!prePeakSampleAlias &&
      preAnomalyConclusion.evidenceRefs.includes(prePeakSampleAlias) &&
      preReport.resources.anomalyClusters[0].sampleRefs[0] === prePeakSampleAlias &&
      preReport.timeline.some((item) => item.category === 'resource_anomaly' && item.sampleAlias === prePeakSampleAlias),
    preConclusionsIssueFirst: preReport.conclusions.length >= 3 &&
      preReport.conclusions[0].severity === 'warning' &&
      preReport.conclusions[0].title.includes('快照样本命中资源阈值') &&
      preReport.conclusions[preReport.conclusions.length - 1].severity === 'ok' &&
      preReport.conclusions[preReport.conclusions.length - 1].title.includes('未发现失败/阻塞'),
    postPeaksNeutralAndBelow: !!postMemoryPeakEvent && !!postCpuPeakEvent &&
      postPeakEvents.every((item) => item.categoryLabel === '资源峰值' && item.thresholdStatus === 'below' &&
        item.thresholdHit === false && item.isPeak === true && item.isAnomaly === false &&
        item.description.includes('资源峰值') && item.description.includes('未命中阈值')) &&
      postReport.resources.peaks.memory.thresholdStatus === 'below' &&
      postReport.resources.peaks.cpu.thresholdStatus === 'below',
    postMonitorDownsampled: post.meta.monitor.downsampled === true && post.meta.monitor.downsamplePolicy !== 'none',
    postRawSampleCount1799: post.meta.monitor.sampleCount === 1799,
    postSnapshotSamples96: post.resources.samples.length === 96 && post.meta.monitor.snapshotSampleCount === 96,
    postAnomalyMetadata0: post.meta.monitor.anomalyCount === 0,
    postPeakMemory68_80: approx(postPeakMemory, 68.8, 0.001),
    postSnapshotThresholdHits0: postHits === 0 && postReport.resources.snapshotThresholdHitCount === 0,
    postReportNoAnomalyEvent: !postHasAnomalyEvent,
    postReportHasDownsampleLimit: postReport.dataLimits.some((item) => item.code === 'downsampled'),
    postReportZeroHitConclusion: postReport.conclusions.some((item) => item.title === '快照样本未命中资源阈值'),
    reportNoNonAnomalyPeakWording: !allReportText.includes('非异常') &&
      !allReportText.includes('峰值（非异常）') && !allReportText.includes('峰值≠异常'),
    compareKind: compareReport.kind === 'comparison' && compareReport.formatVersion === '1.0',
    compareSingleRowMonitorSession: compareReport.comparison.rows.length === 1 &&
      compareReport.comparison.rows[0].monitorSession === true &&
      compareReport.comparison.rows[0].category === 'unchanged' &&
      compareReport.comparison.rows[0].durationEvaluation &&
      compareReport.comparison.rows[0].durationEvaluation.status === 'not-applicable' &&
      compareReport.comparison.rows[0].durationEvaluation.code === 'monitor-session-excluded' &&
      compareReport.comparison.counts.regressions === 0,
    compareResourcesNotComparable: compareReport.resources.comparable === false &&
      compareReport.resources.monitorScope.anyDownsampled === true &&
      compareReport.resources.monitorScope.anyIncomplete === false &&
      compareReport.resources.monitorScope.fullSessionMeansComparable === false,
    compareNotEvaluatedStructured: compareReport.resources.evaluation.evaluated === false &&
      compareReport.resources.evaluation.status === 'not-evaluated' &&
      compareReport.resources.evaluation.verdict === 'not-evaluated' &&
      compareReport.resources.evaluation.reasonCode === 'not-comparable' &&
      compareReport.resources.evaluation.abnormal === null &&
      compareReport.resources.anyAbnormal === null &&
      compareReport.resources.cpuAvgAbnormal === null &&
      compareReport.resources.cpuPeakAbnormal === null &&
      compareReport.resources.memoryPeakAbnormal === null &&
      compareReport.resources.comparisons.cpuAvg.evaluation.status === 'not-evaluated' &&
      compareReport.resources.comparisons.cpuPeak.evaluation.status === 'not-evaluated' &&
      compareReport.resources.comparisons.memoryPeak.evaluation.status === 'not-evaluated',
    compareExactSpanReason: !!spanReason && spanReason.includes('1802047 ms') &&
      spanReason.includes('1800610 ms') && spanReason.includes('1437 ms') &&
      !compareReviewReasonTexts.some((text) => text.includes('30 分 vs 30 分')),
    compareDownsampleReasonClean: !!downSampleReason && downSampleReason.includes('保峰下采样') &&
      downSampleReason.includes('保留首尾') && !downSampleReason.includes('策略 下采样策略') &&
      !compareReviewReasonTexts.some((text) => text.includes('preserve-first-last-peaks-gap-fill')) &&
      !allReportText.includes('preserve-first-last-peaks-gap-fill') &&
      !compareMarkdown.includes('策略 下采样策略'),
    compareMismatchReasonsSanitized: Array.isArray(compareReport.resources.reviewReasons) &&
      compareReport.resources.reviewReasons.every((item) => typeof item.code === 'string' && typeof item.text === 'string') &&
      JSON.stringify(compareReport.resources.mismatchReasons) === JSON.stringify(compareReviewReasonTexts),
    compareNoFalseRuleNegative: !compareMarkdown.includes('达到规则：否') &&
      !compareJson.includes('达到规则：否') &&
      compareMarkdown.includes('资源评估状态：未判定（资源口径不可比）') &&
      compareJson.includes('"status": "not-evaluated"'),
    compareConclusionsIssueFirst: compareReport.conclusions.length >= 3 &&
      compareReport.conclusions[0].severity === 'warning' &&
      compareReport.conclusions[0].title.includes('资源口径不可比') &&
      compareReport.conclusions[compareReport.conclusions.length - 1].severity === 'ok' &&
      compareReport.conclusions[compareReport.conclusions.length - 1].title.includes('未发现新增失败'),
    compareMemoryPeakDelta: approx(compareReport.resources.memoryPeakDeltaMB, -258.26, 0.01) &&
      approx(compareReport.resources.memoryPeakDeltaPct, ((68.8 - 327.06) / 327.06) * 100, 0.01) &&
      compareReport.resources.memoryPeakDeltaPct !== null,
    compareRulesCurrent: compareReport.comparison.rules.durationSlowerPct === 20 &&
      compareReport.comparison.rules.durationSlowerAbsMs === 50 &&
      compareReport.comparison.rules.cpuAvgDeltaPp === 8 &&
      compareReport.comparison.rules.cpuPeakDeltaPp === 10 &&
      compareReport.comparison.rules.memoryPeakPct === 15,
    compareThresholdsCurrent: compareReport.comparison.thresholds.baseline.memoryMB === 256 &&
      compareReport.comparison.thresholds.candidate.memoryMB === 256,
    compareMarksDownsampleAndReview: compareReport.dataLimits.some((item) => item.code === 'downsampled-comparison') &&
      compareReport.dataLimits.some((item) => item.code === 'resources-not-comparable') &&
      compareReport.dataLimits.some((item) => item.code === 'causal-boundary'),
    compareConclusionsBoundary: !!compareReport.conclusions.find((item) => item.title.includes('资源口径不可比')) &&
      compareReport.conclusions.some((item) => item.title.includes('监控会话时长仅展示') || item.detail.includes('监控会话时长仅展示')),
    reportNoRawSecrets: leakedRawValues.length === 0,
    reportDeterministic: deterministic,
    reportFormatHeaders: preMarkdown.includes('u-aetheria-w06-diagnostic-report') &&
      preMarkdown.includes('版本 `1.0`') &&
      compareMarkdown.includes('u-aetheria-w06-diagnostic-report') &&
      compareJson.includes('"formatVersion": "1.0"')
  };
  const failedChecks = Object.keys(checks).filter((key) => !checks[key]);
  if (failedChecks.length) {
    failSafe('实际核对未通过（脱敏检查：' + failedChecks.join(', ') + '）');
  }

  const summary = {
    ok: true,
    reportFormat: preReport.reportType,
    formatVersion: preReport.formatVersion,
    deterministic: deterministic,
    inputsReadOnly: true,
    pre: {
      sourceType: preReport.scope.sourceType,
      snapshotKind: preReport.scope.snapshotKind,
      rawSampleCount: pre.meta.monitor.sampleCount,
      snapshotSampleCount: pre.resources.samples.length,
      downsampled: pre.meta.monitor.downsampled,
      anomalyMetadataCount: pre.meta.monitor.anomalyCount,
      snapshotThresholdHits: preHits,
      peakMemoryMB: prePeakMemory,
      peakMemoryAt: preReport.resources.peaks.memory.at,
      timelineEvents: preReport.timeline.length,
      conclusions: preReport.conclusions.map((item) => item.title),
      reportFiles: ['pre-single.report.md', 'pre-single.report.json']
    },
    post: {
      sourceType: postReport.scope.sourceType,
      snapshotKind: postReport.scope.snapshotKind,
      rawSampleCount: post.meta.monitor.sampleCount,
      snapshotSampleCount: post.resources.samples.length,
      downsampled: post.meta.monitor.downsampled,
      anomalyMetadataCount: post.meta.monitor.anomalyCount,
      snapshotThresholdHits: postHits,
      peakMemoryMB: postPeakMemory,
      peakMemoryAt: postReport.resources.peaks.memory.at,
      timelineEvents: postReport.timeline.length,
      conclusions: postReport.conclusions.map((item) => item.title),
      reportFiles: ['post-single.report.md', 'post-single.report.json']
    },
    comparison: {
      kind: compareReport.kind,
      baselineAlias: compareReport.scope.comparison.baselineAlias,
      candidateAlias: compareReport.scope.comparison.candidateAlias,
      counts: compareReport.comparison.counts,
      rows: compareReport.comparison.rows.map((row) => ({
        ref: row.ref,
        category: row.category,
        monitorSession: row.monitorSession,
        durationDeltaMs: row.durationDeltaMs,
        durationEvaluation: row.durationEvaluation,
        interpretation: row.interpretation
      })),
      resourcesComparable: compareReport.resources.comparable,
      evaluation: compareReport.resources.evaluation,
      reviewReasons: compareReport.resources.reviewReasons,
      memoryPeakDeltaMB: compareReport.resources.memoryPeakDeltaMB,
      memoryPeakDeltaPct: compareReport.resources.memoryPeakDeltaPct,
      cpuAvgDeltaPp: compareReport.resources.cpuAvgDeltaPp,
      cpuPeakDeltaPp: compareReport.resources.cpuPeakDeltaPp,
      mismatchReasons: compareReport.resources.mismatchReasons,
      rules: compareReport.comparison.rules,
      thresholds: compareReport.comparison.thresholds,
      dataLimits: compareReport.dataLimits.map((item) => item.code),
      conclusions: compareReport.conclusions.map((item) => item.title),
      reportFiles: ['pre-to-post-comparison.report.md', 'pre-to-post-comparison.report.json']
    },
    checks: checks,
    note: '两份正式快照仅只读解析；均为 1799→96 保峰下采样，峰值/均值仅快照统计范围、非全程真均值，异常边界无法由快照精确确定；资源对比因下采样/采样条件不一致不可比，资源评估状态为未判定，仅展示差值，不作异常判定或因果推断。'
  };

  stageAndCommitOutput(output, (tempDir) => {
    writeExclusive(tempDir, 'pre-single.report.md', preMarkdown);
    writeExclusive(tempDir, 'pre-single.report.json', preJson);
    writeExclusive(tempDir, 'post-single.report.md', postMarkdown);
    writeExclusive(tempDir, 'post-single.report.json', postJson);
    writeExclusive(tempDir, 'pre-to-post-comparison.report.md', compareMarkdown);
    writeExclusive(tempDir, 'pre-to-post-comparison.report.json', compareJson);
    writeExclusive(tempDir, 'summary.json', JSON.stringify(summary, null, 2) + '\n');
  });

  console.log(JSON.stringify({
    ok: true,
    prePeakMemoryMB: prePeakMemory,
    postPeakMemoryMB: postPeakMemory,
    preSnapshotHits: preHits,
    postSnapshotHits: postHits,
    comparisonComparable: compareReport.resources.comparable,
    comparisonEvaluation: compareReport.resources.evaluation.status,
    memoryPeakDeltaMB: compareReport.resources.memoryPeakDeltaMB,
    checksPassed: Object.keys(checks).length,
    files: ['pre-single.report.md', 'pre-single.report.json', 'post-single.report.md', 'post-single.report.json',
      'pre-to-post-comparison.report.md', 'pre-to-post-comparison.report.json', 'summary.json']
  }, null, 2));
}

try {
  main();
} catch (error) {
  console.error('W06 正式快照复验失败：' + (error instanceof SafeCliError ? error.safeMessage : '操作未完成（脱敏错误）'));
  process.exitCode = 1;
}
