import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';
import { WORKBENCH_ROOT, EVIDENCE_ROOT } from '../tools/w06-safe-io.mjs';
import { W08_PROTECTED_OUTPUT_PREFIXES } from '../tools/w08-io.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const EVIDENCE = path.join(ROOT, 'evidence');
const CLI = path.join(ROOT, 'tools', 'w08-quality.mjs');
const LOCAL_CLI = path.join(ROOT, 'tools', 'w08-local-checks.mjs');
const core = loadWorkbenchCore();

fs.mkdirSync(EVIDENCE, { recursive: true });

function runCli(args, options = {}) {
  return spawnSync(process.execPath, [options.local ? LOCAL_CLI : CLI, ...args], {
    cwd: options.cwd || WORKBENCH_ROOT, encoding: 'utf8', timeout: 90000
  });
}

function listTemp() {
  return fs.readdirSync(EVIDENCE).filter((name) => name.startsWith('.w08-tmp-'));
}

function cleanup(paths) {
  paths.forEach((item) => {
    try { fs.rmSync(item, { recursive: true, force: true }); } catch (error) { /* 已清理 */ }
  });
}

function parseArgJson(res) {
  return JSON.parse(res.stdout);
}

function rawSummary(overrides = {}) {
  const head = 'a'.repeat(40);
  return Object.assign({
    checkout: { head, dirty: false },
    platform: 'Linux-6.8.0-x86_64-with-glibc2.39',
    python: '3.15.0',
    started_at: '2026-12-16T10:00:00.123456+00:00',
    suites: ['contracts', 'synthetic', 'art-preview', 'native-workshop'],
    results: { contracts: 0, synthetic: 0, 'art-preview': 0, 'native-workshop': 0 },
    script_sha256: {
      contracts: '1'.repeat(64), synthetic: '2'.repeat(64),
      'art-preview': '3'.repeat(64), 'native-workshop': '4'.repeat(64)
    },
    finished_at: '2026-12-16T10:01:02.654321+00:00',
    final_checkout: { head, dirty: false },
    clean_commit: true
  }, overrides);
}

function makeControlledRealReceipt(roundId, generatedAt, failed = false) {
  const recs = [{ id: 'A-REF-01', status: failed ? 'failed' : 'passed', durationMs: 5 }];
  const line = {
    line: 'A', sourceType: 'redacted-local', targetId: 'A-REFERENCE-CORE',
    targetLabel: 'A 参考核心不变量套件', targetKind: 'existing-suite',
    status: failed ? 'failed' : 'passed', cause: 'none', profile: 'a-reference-core',
    startedAt: generatedAt, endedAt: generatedAt, durationMs: 20, exitCode: failed ? 1 : 0,
    version: { adapterVersion: '1.0', targetVersion: 'target-v1', targetHash: 'a'.repeat(64) },
    testRecords: recs,
    resource: {
      available: true, scope: 'target-command-process-tree', method: 'w07-target-rusage-summary',
      rssUnit: 'MB', cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
      summary: { cpuAvgPct: 5, memoryPeakMB: 40, cpuTimeMs: 10 },
      samples: [{ at: generatedAt, cpuPct: 5, memoryMB: 40 }], reason: null
    },
    gaps: [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  };
  const built = core.w07BuildReceipt({
    kind: 'unified-real', roundId, title: 'W08 CLI 受控回执',
    generatedAt, lines: [line]
  });
  assert.equal(built.ok, true, JSON.stringify(built.errors || []));
  return built.receipt;
}

test('W08 local-checks CLI：显式 summary 只读分析、合成演示不就绪、完整 SHA 精确匹配、真实形状/负码/矛盾与脱敏错误', () => {
  const tempRoot = fs.mkdtempSync(path.join(EVIDENCE, '.w08-tmp-summary-'));
  try {
    const samplePath = path.join(ROOT, 'data', 'w08-local-checks-synthetic.json');
    const sampleText = fs.readFileSync(samplePath, 'utf8');
    const sample = JSON.parse(sampleText);
    assert.equal(sample.w08_synthetic_demo, true);
    const sampleHead = sample.checkout.head;
    const beforeStat = fs.statSync(samplePath);
    // 合成演示摘要：即使提供完整匹配 SHA，也必须明确标记且 localEvidenceReady=false。
    const demoRes = runCli(['--summary', samplePath, '--target-sha', sampleHead], { local: true });
    assert.equal(demoRes.status, 0, demoRes.stderr);
    assert.equal(demoRes.stderr, '');
    const demo = parseArgJson(demoRes);
    assert.equal(demo.reportType, core.W08_LOCAL_ANALYSIS_FORMAT);
    assert.equal(demo.syntheticDemo, true);
    assert.equal(demo.syntheticDemoLabel.includes('合成演示摘要'), true);
    assert.equal(demo.localEvidenceReady, false);
    assert.equal(demo.targetCommit.status, 'matched');
    assert.equal(demo.blockers.some((item) => item.code === 'synthetic-demo-summary'), true);
    assert.equal(demo.localEvidenceReadyLabel.includes('合成演示摘要'), true);
    assert.equal(demo.readinessBasis, 'declared-summary-fields-only');
    assert.equal(demo.mergeConclusion, 'not-granted');
    assert.equal(demo.notice.includes('未核验实际日志'), true);
    assert.equal(demo.notice.includes('不授予合并结论'), true);
    assert.equal(demo.suites.length, 4);
    assert.equal(demo.sourceSummary.durationMs, 62530.865);
    assert.equal(demo.missingSuites.length, 0);
    assert.equal(JSON.stringify(demo).includes(sample.platform), false);
    assert.equal(JSON.stringify(demo).includes('可合并'), false);
    assert.equal(demoRes.stdout.includes(samplePath), false);
    const demoMd = runCli(['--summary', samplePath, '--target-sha', sampleHead, '--format', 'markdown'], { local: true });
    assert.equal(demoMd.status, 0, demoMd.stderr);
    assert.match(demoMd.stdout, /# W08 项目级本地检查分析/);
    assert.match(demoMd.stdout, /摘要性质：合成演示摘要（非真实本地检查证据）/);
    assert.match(demoMd.stdout, /本地证据齐备\/就绪声明（非合并结论）：否/);
    assert.match(demoMd.stdout, /就绪语义：仅表达 summary\.json 声明字段的完整度/);
    assert.match(demoMd.stdout, /contracts/);
    assert.match(demoMd.stdout, /native-workshop/);
    assert.equal(demoMd.stdout.includes('可合并'), false);
    assert.equal(demoMd.stdout.includes(sample.platform), false);

    // 短前缀目标不能放行：CLI 以脱敏错误拒绝，绝不视为匹配/就绪。
    for (const target of [sampleHead.slice(0, 12), sampleHead.slice(0, 7), '0123456']) {
      const prefixRes = runCli(['--summary', samplePath, '--target-sha', target], { local: true });
      assert.equal(prefixRes.status, 1, target);
      assert.equal(prefixRes.stdout, '');
      assert.match(prefixRes.stderr, /完整 40 位或 64 位十六进制 Git SHA/);
      assert.equal(prefixRes.stderr.includes(target), false);
    }

    // 真实 scripts/local_checks.py 原始 10 字段形状（无演示标识）：完整 SHA 精确匹配才声明就绪。
    const rawHead = 'a'.repeat(40);
    const realFixture = rawSummary();
    assert.equal(realFixture.checkout.head, rawHead);
    const realPath = path.join(tempRoot, 'summary-real.json');
    fs.writeFileSync(realPath, JSON.stringify(realFixture, null, 2));
    const realRes = runCli(['--summary', realPath, '--target-sha', rawHead], { local: true });
    assert.equal(realRes.status, 0, realRes.stderr);
    assert.equal(realRes.stderr, '');
    const realParsed = parseArgJson(realRes);
    assert.equal(realParsed.syntheticDemo, false);
    assert.equal(realParsed.localEvidenceReady, true);
    assert.equal(realParsed.targetCommit.status, 'matched');
    assert.equal(realParsed.localEvidenceReadyLabel.includes('仅声明完整度'), true);
    assert.equal(realParsed.localEvidenceReadyLabel.includes('未核验实际日志'), true);
    assert.equal(realParsed.notice.includes('未核验实际日志'), true);
    assert.equal(realParsed.mergeConclusion, 'not-granted');
    assert.equal(JSON.stringify(realParsed).includes('可合并'), false);
    const realMd = runCli(['--summary', realPath, '--target-sha', rawHead, '--format', 'markdown'], { local: true });
    assert.equal(realMd.status, 0, realMd.stderr);
    assert.match(realMd.stdout, /摘要性质：真实形状的本地检查摘要声明/);
    assert.match(realMd.stdout, /本地证据齐备\/就绪声明（非合并结论）：是/);
    assert.match(realMd.stdout, /就绪语义：仅表达 summary\.json 声明字段的完整度（未核验实际日志、签名或运行），不授予合并结论/);
    assert.equal(realMd.stdout.includes('可合并'), false);
    const mismatchRes = runCli(['--summary', realPath, '--target-sha', 'b'.repeat(40)], { local: true });
    assert.equal(mismatchRes.status, 0, mismatchRes.stderr);
    const mismatchParsed = parseArgJson(mismatchRes);
    assert.equal(mismatchParsed.localEvidenceReady, false);
    assert.equal(mismatchParsed.targetCommit.status, 'mismatch');
    assert.equal(mismatchParsed.blockers.some((item) => item.code === 'target-commit-mismatch'), true);
    // 真实形状摘要加显式演示标识后同样阻断。
    const demoRawFixture = Object.assign({}, rawSummary(), { w08_synthetic_demo: true });
    const demoRawPath = path.join(tempRoot, 'summary-demo-raw.json');
    fs.writeFileSync(demoRawPath, JSON.stringify(demoRawFixture));
    const demoRawRes = runCli(['--summary', demoRawPath, '--target-sha', rawHead], { local: true });
    assert.equal(demoRawRes.status, 0, demoRawRes.stderr);
    assert.equal(parseArgJson(demoRawRes).localEvidenceReady, false);
    assert.equal(parseArgJson(demoRawRes).syntheticDemo, true);

    const afterStat = fs.statSync(samplePath);
    assert.equal(afterStat.mtimeMs, beforeStat.mtimeMs);
    assert.equal(fs.readFileSync(samplePath, 'utf8'), sampleText);

    // 同目录放置哨兵日志，CLI 绝不读取；summary 中注入文本不进入输出。
    const hiddenSibling = path.join(tempRoot, 'contracts.log');
    fs.writeFileSync(hiddenSibling, 'SIBLING_LOG_SENTINEL_DO_NOT_READ\n');
    const injectedPlatform = 'PLATFORM_SENTINEL_' + '<img src=x>';
    const subsetRaw = rawSummary({
      platform: injectedPlatform,
      suites: ['contracts'],
      results: { contracts: -9 },
      script_sha256: { contracts: '1'.repeat(64) }
    });
    const subsetPath = path.join(tempRoot, 'summary-subset.json');
    fs.writeFileSync(subsetPath, JSON.stringify(subsetRaw, null, 2));
    const subRes = runCli(['--summary', subsetPath, '--target-sha', rawHead], { local: true });
    assert.equal(subRes.status, 0, subRes.stderr);
    assert.equal(subRes.stderr, '');
    const sub = parseArgJson(subRes);
    assert.equal(sub.localEvidenceReady, false);
    assert.equal(sub.missingSuites.length, 3);
    assert.equal(sub.failedSuites[0], 'contracts');
    assert.equal(sub.suites.find((item) => item.name === 'contracts').exitStatus, 'failed-signal');
    assert.equal(sub.blockers.some((item) => item.code === 'failed-suite-contracts'), true);
    assert.equal(sub.blockers.some((item) => item.code === 'missing-suite-synthetic'), true);
    assert.equal(subRes.stdout.includes('SIBLING_LOG_SENTINEL'), false);
    assert.equal(subRes.stdout.includes('PLATFORM_SENTINEL'), false);
    assert.equal(subRes.stdout.includes('<img'), false);
    assert.equal(fs.readFileSync(hiddenSibling, 'utf8').includes('SIBLING_LOG_SENTINEL'), true);

    // 脏树 + clean_commit 矛盾 + 提交不符 + 时间倒置（多矛盾不授予合并结论）。
    const dirtyRaw = rawSummary({
      checkout: { head: rawHead, dirty: true },
      final_checkout: { head: 'b'.repeat(40), dirty: true },
      clean_commit: true,
      started_at: '2026-12-16T10:05:00.000000+00:00',
      finished_at: '2026-12-16T10:04:00.000000+00:00'
    });
    const dirtyPath = path.join(tempRoot, 'summary-dirty.json');
    fs.writeFileSync(dirtyPath, JSON.stringify(dirtyRaw));
    const dirtyRes = runCli(['--summary', dirtyPath, '--target-sha', rawHead], { local: true });
    assert.equal(dirtyRes.status, 0, dirtyRes.stderr);
    const dirty = parseArgJson(dirtyRes);
    assert.equal(dirty.localEvidenceReady, false);
    assert.equal(dirty.checkout.consistent, false);
    assert.equal(dirty.cleanCommit.consistent, false);
    assert.equal(dirty.sourceSummary.durationMs, null);
    for (const code of ['dirty-tree', 'checkout-changed', 'clean-commit-false', 'contradiction-clean-commit-inconsistent', 'contradiction-time-reversed', 'target-commit-mismatch']) {
      assert.equal(dirty.blockers.some((item) => item.code === code), true, 'missing blocker ' + code);
    }
    assert.equal(dirty.contradictions.length, 2);
    assert.equal(dirty.targetCommit.status, 'mismatch');

    // 错误脱敏与只读：未知键/坏 JSON/不存在路径/符号链接/目录/超大/未知参数/坏目标 SHA。
    const unknown = rawSummary();
    unknown.SENTINEL_UNKNOWN_KEY = 'SENTINEL_UNKNOWN_VALUE';
    const unknownPath = path.join(tempRoot, 'summary-unknown.json');
    fs.writeFileSync(unknownPath, JSON.stringify(unknown));
    const badJsonPath = path.join(tempRoot, 'bad.json');
    fs.writeFileSync(badJsonPath, '{SENTINEL_BAD_JSON');
    const linkPath = path.join(tempRoot, 'summary-link.json');
    fs.symlinkSync(unknownPath, linkPath);
    const bigPath = path.join(tempRoot, 'big.json');
    fs.writeFileSync(bigPath, 'x'.repeat(core.W08_MAX_SUMMARY_BYTES + 1));
    const badCases = [
      [unknownPath],
      [badJsonPath],
      [path.join(tempRoot, 'missing.json')],
      [linkPath],
      [tempRoot],
      [bigPath],
      [samplePath, '--target-sha', 'SENTINEL!'],
      [],
      [samplePath, '--format', 'xml'],
      [samplePath, '--unknown', 'SENTINEL']
    ];
    for (const args of badCases) {
      const badRes = runCli(args, { local: true });
      assert.equal(badRes.status, 1, JSON.stringify(args));
      assert.equal(badRes.stdout, '');
      assert.match(badRes.stderr, /^W08 本地检查分析失败：/);
      assert.equal(badRes.stderr.includes('SENTINEL'), false);
      assert.equal(badRes.stderr.includes(tempRoot), false);
      assert.equal(badRes.stderr.includes(samplePath), false);
    }
  } finally {
    cleanup([tempRoot]);
  }
  assert.deepEqual(listTemp(), []);
});

test('W08 quality CLI：三轮真实 W07 采集/增量追加/报告、拒绝覆盖与重复/混源、脱敏与权限边界', () => {
  const pid = process.pid;
  const archive1 = path.join(EVIDENCE, `w08-cli-test-${pid}-a1.json`);
  const archive2 = path.join(EVIDENCE, `w08-cli-test-${pid}-a2.json`);
  const archive3 = path.join(EVIDENCE, `w08-cli-test-${pid}-a3.json`);
  const report1 = path.join(EVIDENCE, `w08-cli-test-${pid}-r1`);
  const report2 = path.join(EVIDENCE, `w08-cli-test-${pid}-r2`);
  const report3 = path.join(EVIDENCE, `w08-cli-test-${pid}-r3`);
  const created = [archive1, archive2, archive3, report1, report2, report3];
  try {
    const r1 = runCli(['collect', '--out', path.relative(process.cwd(), archive1), '--report-dir', path.relative(process.cwd(), report1)]);
    assert.equal(r1.status, 0, r1.stderr || r1.stdout);
    const out1 = parseArgJson(r1);
    assert.equal(out1.ok, true);
    assert.equal(out1.command, 'collect');
    assert.equal(out1.roundCount, 1);
    assert.equal(out1.exitCode, 0);
    assert.equal(out1.roundQualityStatus, 'passed');
    assert.equal(out1.archiveWritten, true);
    assert.equal(out1.reportWritten, true);
    assert.equal(out1.collectionQuality.passed, true);
    assert.equal(out1.collectionQuality.status, 'passed');
    assert.equal(out1.collectionQuality.exitCode, 0);
    assert.equal(out1.collectionQuality.issues.length, 0);
    assert.equal(out1.collectionQuality.knownGaps.map((item) => item.line).join(','), 'V,T,D,W');
    assert.equal(out1.collectionQuality.lineSummaries.length, 4);
    assert.equal(out1.collectionQuality.lineSummaries.every((item) => item.status === 'passed' && item.counts.failed === 0 && item.counts.skipped === 0 && item.counts.total > 0), true);
    assert.equal(JSON.stringify(out1.collectionQuality).includes('A-REFERENCE-CORE'), false);
    assert.equal(JSON.stringify(out1.collectionQuality).includes('A-REF-01'), false);
    assert.equal(out1.written, 'W08 quality archive + redacted report (MD/JSON)');
    assert.equal(r1.stderr, '');
    const r2 = runCli(['collect', '--from', path.relative(process.cwd(), archive1), '--out', path.relative(process.cwd(), archive2), '--report-dir', path.relative(process.cwd(), report2)]);
    assert.equal(r2.status, 0, r2.stderr || r2.stdout);
    assert.equal(parseArgJson(r2).roundCount, 2);
    const r3 = runCli(['collect', '--from', path.relative(process.cwd(), archive2), '--out', path.relative(process.cwd(), archive3), '--report-dir', path.relative(process.cwd(), report3)]);
    assert.equal(r3.status, 0, r3.stderr || r3.stdout);
    assert.equal(parseArgJson(r3).roundCount, 3);
    assert.equal(r3.stderr, '');
    assert.equal(fs.statSync(archive3).mode & 0o077, 0);
    assert.equal(fs.statSync(report3).mode & 0o077, 0);
    assert.equal(fs.statSync(path.join(report3, 'w08-quality-report.redacted.md')).mode & 0o077, 0);
    assert.equal(fs.statSync(path.join(report3, 'w08-quality-report.redacted.json')).mode & 0o077, 0);
    assert.deepEqual(listTemp(), []);

    const archiveText = fs.readFileSync(archive3, 'utf8');
    const parsedArchive = core.parseW08ArchiveText(archiveText);
    assert.equal(parsedArchive.ok, true, JSON.stringify(parsedArchive.errors || []));
    assert.equal(parsedArchive.archive.rounds.length, 3);
    assert.equal(parsedArchive.archive.rounds.every((round) => round.sourceType === 'redacted-local' && round.kind === 'unified-real'), true);
    const times = parsedArchive.archive.rounds.map((round) => Date.parse(round.generatedAt));
    assert.deepEqual(times, times.slice().sort((a, b) => a - b));
    assert.equal(new Set(parsedArchive.archive.rounds.map((round) => round.roundKey)).size, 3);
    for (const round of parsedArchive.archive.rounds) {
      const lines = round.lines.map((line) => line.line);
      assert.equal(lines.join(','), 'A,R,H,iOS,V,T,D,W');
      const a = round.lines.find((line) => line.line === 'A');
      assert.equal(a.sourceType, 'redacted-local');
      assert.equal(a.attribution, 'built-in-adapter');
      assert.equal(a.status, 'passed');
      assert.equal(a.counts.passed, 11);
      assert.equal(a.tests.length, 11);
      assert.equal(a.tests.every((test) => test.durationMs > 0), true);
      assert.equal(a.resource.available, true);
      assert.equal(a.resource.summary.memoryPeakMB > 0 && a.resource.summary.memoryPeakMB < 2048, true);
      for (const aux of ['V', 'T', 'D', 'W']) {
        const line = round.lines.find((item) => item.line === aux);
        assert.equal(line.sourceType, 'unavailable');
        assert.equal(line.status, 'not-run');
        assert.equal(line.tests.length, 0);
      }
    }
    const reportJson = JSON.parse(fs.readFileSync(path.join(report3, 'w08-quality-report.redacted.json'), 'utf8'));
    const reportMd = fs.readFileSync(path.join(report3, 'w08-quality-report.redacted.md'), 'utf8');
    assert.equal(reportJson.reportType, core.W08_REPORT_FORMAT);
    assert.equal(reportJson.formatVersion, '1.0');
    assert.equal(reportJson.deterministic, true);
    assert.equal(reportJson.rounds.length, 3);
    assert.equal(reportJson.scope.windowRoundCount, 3);
    assert.equal(reportJson.scope.archiveRoundCount, 3);
    assert.equal(reportJson.scope.sourceMode, 'redacted-local');
    assert.equal(reportJson.summary.comparisonAvailable, true);
    assert.equal(reportJson.lineTrends.length, 8);
    assert.equal(reportJson.lineTrends.every((trend) => trend.rounds.length === 3), true);
    for (const line of ['A', 'R', 'H', 'iOS']) {
      assert.equal(reportJson.lineTrends.find((trend) => trend.line === line).rounds.every((round) => round.present && round.status === 'passed'), true);
      assert.equal(reportJson.lineTrends.find((trend) => trend.line === line).rounds.every((round) => round.durationMs > 0 && round.cpuAvgPct !== null && round.memoryPeakMB !== null), true);
    }
    for (const line of ['V', 'T', 'D', 'W']) {
      assert.equal(reportJson.lineTrends.find((trend) => trend.line === line).rounds.every((round) => round.status === 'not-run' && round.durationMs === null && round.cpuAvgPct === null), true);
    }
    assert.equal(reportJson.knownGaps.length, 4);
    assert.equal(reportJson.projectChecks.present, false);
    assert.equal(reportJson.findings.some((item) => ['new_failure', 'persistent_failure', 'recurrence', 'coverage_missing', 'review_needed'].includes(item.category)), false);
    assert.match(reportMd, /W08 工程质量中心/);
    assert.equal(reportMd.includes('| V |') && /\| V \|.*0 ms/.test(reportMd), false);
    for (const forbidden of [
      'A-REFERENCE-CORE', 'R-ART-PREVIEW-CORE', 'H-QIGUANG-ASSET', 'IOS-RENDER-HOST-LOGIC',
      'A-REF-01', 'spikes/reference-core', 'python3', '--test', 'w07-h-check', '/Volumes/SSD1', process.env.HOME || '/Users/'
    ]) {
      assert.equal(archiveText.includes(forbidden), false, 'archive leaked ' + forbidden);
      assert.equal(JSON.stringify(reportJson).includes(forbidden), false, 'report leaked ' + forbidden);
      assert.equal(reportMd.includes(forbidden), false, 'markdown leaked ' + forbidden);
      assert.equal(r3.stdout.includes(forbidden), false, 'stdout leaked ' + forbidden);
    }

    // validate 只读输出脱敏摘要；拒绝既有输出（覆盖）且保持原字节。
    const vRes = runCli(['validate', '--archive', path.relative(process.cwd(), archive3)]);
    assert.equal(vRes.status, 0, vRes.stderr);
    const validated = parseArgJson(vRes);
    assert.equal(validated.ok, true);
    assert.equal(validated.roundCount, 3);
    assert.equal(validated.sourceMode, 'redacted-local');
    assert.equal(vRes.stdout.includes(archive3), false);
    const originalBytes = fs.readFileSync(archive3, 'utf8');
    const overwriteRes = runCli(['collect', '--out', path.relative(process.cwd(), archive3), '--report-dir', path.relative(process.cwd(), `w08-cli-test-${pid}-r4`)]);
    assert.equal(overwriteRes.status, 1);
    assert.match(overwriteRes.stderr, /已存在/);
    assert.equal(overwriteRes.stderr.includes(archive3), false);
    assert.equal(fs.readFileSync(archive3, 'utf8'), originalBytes);
    assert.equal(fs.existsSync(path.join(EVIDENCE, `w08-cli-test-${pid}-r4`)), false);
    const overwriteDir = runCli(['report', '--archive', path.relative(process.cwd(), archive3), '--report-dir', path.relative(process.cwd(), report3)]);
    assert.equal(overwriteDir.status, 1);
    assert.match(overwriteDir.stderr, /已存在/);
    assert.deepEqual(fs.readdirSync(report3).sort(), ['w08-quality-report.redacted.json', 'w08-quality-report.redacted.md']);
    assert.deepEqual(listTemp(), []);

    // 重复轮次与混源拒绝且不生成半成品。
    const tempRoot = fs.mkdtempSync(path.join(EVIDENCE, '.w08-tmp-cli-'));
    try {
      const synArchive = path.join(EVIDENCE, `w08-cli-test-${pid}-syn.json`);
      const synReport = path.join(EVIDENCE, `w08-cli-test-${pid}-synr`);
      created.push(synArchive, synReport);
      const buildSyn = runCli(['archive', '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), synReport)]);
      assert.equal(buildSyn.status, 0, buildSyn.stderr || buildSyn.stdout);
      const duplicateOut = path.join(EVIDENCE, `w08-cli-test-${pid}-dup.json`);
      const duplicateDir = path.join(EVIDENCE, `w08-cli-test-${pid}-dupr`);
      created.push(duplicateOut, duplicateDir);
      const dupRes = runCli(['archive', '--from', path.relative(process.cwd(), synArchive), '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', path.relative(process.cwd(), duplicateOut), '--report-dir', path.relative(process.cwd(), duplicateDir)]);
      assert.equal(dupRes.status, 1);
      assert.match(dupRes.stderr, /重复轮次/);
      assert.equal(dupRes.stderr.includes(duplicateOut), false);
      assert.equal(fs.existsSync(duplicateOut), false);
      assert.equal(fs.existsSync(duplicateDir), false);
      const realReceipt = makeControlledRealReceipt('w08-cli-mixed-real-1', '2026-12-16T12:00:00.000Z');
      const realReceiptPath = path.join(tempRoot, 'real-receipt.json');
      fs.writeFileSync(realReceiptPath, JSON.stringify(realReceipt));
      const mixedOut = path.join(EVIDENCE, `w08-cli-test-${pid}-mixed.json`);
      const mixedDir = path.join(EVIDENCE, `w08-cli-test-${pid}-mixedr`);
      created.push(mixedOut, mixedDir);
      const mixedRes = runCli(['archive', '--from', path.relative(process.cwd(), synArchive), '--receipt', realReceiptPath, '--out', path.relative(process.cwd(), mixedOut), '--report-dir', path.relative(process.cwd(), mixedDir)]);
      assert.equal(mixedRes.status, 1);
      assert.match(mixedRes.stderr, /混入合成与实测/);
      assert.equal(fs.existsSync(mixedOut), false);
      assert.equal(fs.existsSync(mixedDir), false);
    } finally {
      cleanup([tempRoot]);
    }
    assert.deepEqual(listTemp(), []);
  } finally {
    cleanup(created);
  }
  for (const name of [`w08-cli-test-${pid}-a1.json`, `w08-cli-test-${pid}-a2.json`, `w08-cli-test-${pid}-a3.json`,
    `w08-cli-test-${pid}-r1`, `w08-cli-test-${pid}-r2`, `w08-cli-test-${pid}-r3`,
    `w08-cli-test-${pid}-syn.json`, `w08-cli-test-${pid}-synr`, `w08-cli-test-${pid}-dup.json`,
    `w08-cli-test-${pid}-dupr`, `w08-cli-test-${pid}-mixed.json`, `w08-cli-test-${pid}-mixedr`]) {
    assert.equal(fs.existsSync(path.join(EVIDENCE, name)), false, 'leftover ' + name);
  }
});

test('W08 quality CLI：合成档案/报告重载、项目摘要独立归档与目标提交核对、错误脱敏', () => {
  const pid = process.pid;
  const tempRoot = fs.mkdtempSync(path.join(EVIDENCE, '.w08-tmp-report-'));
  const files = [];
  try {
    const synArchive = path.join(EVIDENCE, `w08-cli-test-${pid}-s1.json`);
    const synReportDir = path.join(EVIDENCE, `w08-cli-test-${pid}-s1r`);
    files.push(synArchive, synReportDir);
    const build = runCli(['archive', '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), synReportDir)]);
    assert.equal(build.status, 0, build.stderr || build.stdout);
    const synText = fs.readFileSync(synArchive, 'utf8');
    assert.equal(synText.includes('synthetic-protocol'), true);
    assert.equal(synText.includes('w07-synthetic-protocol'), false);
    const synParsed = core.parseW08ArchiveText(synText);
    assert.equal(synParsed.ok, true);
    assert.equal(synParsed.archive.rounds.length, 1);
    assert.equal(synParsed.archive.rounds[0].sourceType, 'synthetic');
    const synReport = JSON.parse(fs.readFileSync(path.join(synReportDir, 'w08-quality-report.redacted.json'), 'utf8'));
    assert.equal(synReport.scope.sourceMode, 'synthetic');
    assert.equal(synReport.findings.length, 0);
    assert.equal(synReport.demo.present, true);
    assert.equal(synReport.scope.comparisonAvailable, false);
    assert.equal(synReport.projectChecks.present, false);
    assert.equal(build.stdout.includes(synArchive), false);

    // report 命令追加项目摘要/目标 SHA（不改原档案），保持独立不关联轮次。
    const summarySample = path.join(ROOT, 'data', 'w08-local-checks-synthetic.json');
    const summarySampleRaw = JSON.parse(fs.readFileSync(summarySample, 'utf8'));
    const head = summarySampleRaw.checkout.head;
    const summaryReal = Object.assign({}, summarySampleRaw);
    delete summaryReal.w08_synthetic_demo;
    const summaryRealPath = path.join(tempRoot, 'summary-real.json');
    fs.writeFileSync(summaryRealPath, JSON.stringify(summaryReal, null, 2));
    const reportDir2 = path.join(EVIDENCE, `w08-cli-test-${pid}-s2r`);
    files.push(reportDir2);
    const rep = runCli(['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), reportDir2), '--summary', summarySample, '--target-sha', head]);
    assert.equal(rep.status, 0, rep.stderr || rep.stdout);
    const parsedRep = parseArgJson(rep);
    assert.equal(parsedRep.ok, true);
    assert.equal(parsedRep.localEvidenceReady, false);
    assert.equal(parsedRep.findings, 0);
    const report2 = JSON.parse(fs.readFileSync(path.join(reportDir2, 'w08-quality-report.redacted.json'), 'utf8'));
    const report2Md = fs.readFileSync(path.join(reportDir2, 'w08-quality-report.redacted.md'), 'utf8');
    assert.equal(report2.projectChecks.separate, true);
    assert.equal(report2.projectChecks.linkedToRounds, false);
    assert.equal(report2.projectChecks.analysis.localEvidenceReady, false);
    assert.equal(report2.projectChecks.analysis.syntheticDemo, true);
    assert.equal(report2.projectChecks.analysis.targetCommit.status, 'matched');
    assert.equal(report2.projectChecks.analysis.blockers.some((item) => item.code === 'synthetic-demo-summary'), true);
    assert.equal(report2.projectChecks.analysis.suites.length, 4);
    assert.equal(JSON.stringify(report2.projectChecks).includes('轮次-'), false);
    assert.equal(JSON.stringify(report2.projectChecks).includes('检查项-'), false);
    assert.equal(JSON.stringify(report2).includes('可合并'), false);
    assert.equal(report2Md.includes('可合并'), false);
    assert.match(report2Md, /合成演示摘要/);
    assert.match(report2Md, /本地证据齐备\/就绪声明（非合并结论）：否/);
    assert.match(report2Md, /就绪语义：仅表达 summary\.json 声明字段的完整度/);
    assert.equal(JSON.stringify(report2).includes('macOS-15.6.1-arm64'), false);
    assert.match(report2Md, /项目级本地检查（独立/);
    assert.equal(fs.readFileSync(synArchive, 'utf8'), synText);
    // 真实形状摘要（无演示标识）完整 SHA 匹配：CLI report 独立声明就绪但仍不授予合并结论。
    const realDir = path.join(EVIDENCE, `w08-cli-test-${pid}-s2real`);
    files.push(realDir);
    const realRep = runCli(['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), realDir), '--summary', summaryRealPath, '--target-sha', head]);
    assert.equal(realRep.status, 0, realRep.stderr || realRep.stdout);
    assert.equal(parseArgJson(realRep).localEvidenceReady, true);
    const realReport = JSON.parse(fs.readFileSync(path.join(realDir, 'w08-quality-report.redacted.json'), 'utf8'));
    assert.equal(realReport.projectChecks.analysis.syntheticDemo, false);
    assert.equal(realReport.projectChecks.analysis.localEvidenceReady, true);
    assert.equal(realReport.projectChecks.analysis.targetCommit.status, 'matched');
    assert.equal(JSON.stringify(realReport).includes('可合并'), false);
    // 短前缀目标在 CLI 被拒绝（不匹配、不放行）。
    const prefixDir = path.join(EVIDENCE, `w08-cli-test-${pid}-s2prefix`);
    const prefixRes = runCli(['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), prefixDir), '--summary', summaryRealPath, '--target-sha', head.slice(0, 12)]);
    assert.equal(prefixRes.status, 1);
    assert.match(prefixRes.stderr, /完整 40 位或 64 位/);
    assert.equal(fs.existsSync(prefixDir), false);

    // archive 命令保存独立项目摘要快照与完整目标 SHA，重载后一致；目标不匹配阻断。
    const combinedArchive = path.join(EVIDENCE, `w08-cli-test-${pid}-s3.json`);
    const combinedReportDir = path.join(EVIDENCE, `w08-cli-test-${pid}-s3r`);
    files.push(combinedArchive, combinedReportDir);
    const combined = runCli(['archive', '--from', path.relative(process.cwd(), synArchive), '--summary', summaryRealPath, '--target-sha', head, '--out', path.relative(process.cwd(), combinedArchive), '--report-dir', path.relative(process.cwd(), combinedReportDir), '--baseline', '轮次-01', '--cutoff', '轮次-01']);
    assert.equal(combined.status, 0, combined.stderr || combined.stdout);
    const combinedText = fs.readFileSync(combinedArchive, 'utf8');
    assert.equal(combinedText.includes('snapshotVersion'), true);
    assert.equal(combinedText.includes('"syntheticDemo": false'), true);
    assert.equal(combinedText.includes('3.15.0'), false);
    assert.equal(combinedText.includes('"head": "' + head + '"'), true);
    assert.equal(combinedText.includes(head), true);
    const reloaded = core.parseW08ArchiveText(combinedText);
    assert.equal(reloaded.ok, true, JSON.stringify(reloaded.errors || []));
    assert.equal(reloaded.archive.projectSummary !== null, true);
    assert.equal(reloaded.archive.projectSummary.syntheticDemo, false);
    assert.equal(reloaded.archive.targetCommit, head);
    const mismatchDir = path.join(EVIDENCE, `w08-cli-test-${pid}-s4r`);
    files.push(mismatchDir);
    const mismatchRes = runCli(['report', '--archive', path.relative(process.cwd(), combinedArchive), '--report-dir', path.relative(process.cwd(), mismatchDir), '--target-sha', 'b'.repeat(40)]);
    assert.equal(mismatchRes.status, 0, mismatchRes.stderr || mismatchRes.stdout);
    assert.equal(parseArgJson(mismatchRes).localEvidenceReady, false);
    const mismatchReport = JSON.parse(fs.readFileSync(path.join(mismatchDir, 'w08-quality-report.redacted.json'), 'utf8'));
    assert.equal(mismatchReport.projectChecks.analysis.targetCommit.status, 'mismatch');
    assert.equal(mismatchReport.projectChecks.analysis.blockers.some((item) => item.code === 'target-commit-mismatch'), true);
    assert.equal(JSON.stringify(mismatchReport).includes('可合并'), false);
    // 演示标识摘要写入档案后重新报告仍标记非真实且不就绪。
    assert.equal(combinedText.includes('"syntheticDemo": false'), true);
    const demoArchive = path.join(EVIDENCE, `w08-cli-test-${pid}-s3demo.json`);
    const demoReportDir = path.join(EVIDENCE, `w08-cli-test-${pid}-s3demor`);
    files.push(demoArchive, demoReportDir);
    const combinedDemo = runCli(['archive', '--from', path.relative(process.cwd(), synArchive), '--summary', summarySample, '--target-sha', head, '--out', path.relative(process.cwd(), demoArchive), '--report-dir', path.relative(process.cwd(), demoReportDir)]);
    assert.equal(combinedDemo.status, 0, combinedDemo.stderr || combinedDemo.stdout);
    assert.equal(parseArgJson(combinedDemo).projectSummaryPresent, true);
    const demoArchiveText = fs.readFileSync(demoArchive, 'utf8');
    assert.equal(demoArchiveText.includes('"syntheticDemo": true'), true);
    const demoArchiveReport = JSON.parse(fs.readFileSync(path.join(demoReportDir, 'w08-quality-report.redacted.json'), 'utf8'));
    assert.equal(demoArchiveReport.projectChecks.analysis.syntheticDemo, true);
    assert.equal(demoArchiveReport.projectChecks.analysis.localEvidenceReady, false);
    assert.equal(demoArchiveReport.projectChecks.analysis.blockers.some((item) => item.code === 'synthetic-demo-summary'), true);

    // 无效摘要/未知参数/坏目标/无效区间/坏档案拒绝且脱敏。
    const badSummary = path.join(tempRoot, 'summary-bad.json');
    const raw = rawSummary();
    raw.SENTINEL_EXTRA = 'SENTINEL_VALUE';
    fs.writeFileSync(badSummary, JSON.stringify(raw));
    const badCases = [
      ['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), `w08-cli-test-${pid}-bad1`), '--summary', badSummary],
      ['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), `w08-cli-test-${pid}-bad2`), '--target-sha', 'SENTINEL_SHA'],
      ['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), `w08-cli-test-${pid}-bad3`), '--baseline', '轮次-03'],
      ['validate', '--archive', synArchive, '--extra', 'SENTINEL'],
      ['archive', '--out', path.relative(process.cwd(), `w08-cli-test-${pid}-bad5.json`)]
    ];
    for (const args of badCases) {
      const res = runCli(args);
      assert.notEqual(res.status, 0, JSON.stringify(args));
      assert.match(res.stderr, /^W08 质量中心操作失败：/);
      assert.equal(res.stderr.includes('SENTINEL'), false);
      assert.equal(res.stderr.includes(tempRoot), false);
      assert.equal(res.stderr.includes(String(pid)), false);
    }
    const validSingleDir = path.join(EVIDENCE, `w08-cli-test-${pid}-valid-single`);
    files.push(validSingleDir);
    const validSingle = runCli(['report', '--archive', path.relative(process.cwd(), synArchive), '--report-dir', path.relative(process.cwd(), validSingleDir), '--baseline', '轮次-01', '--cutoff', '轮次-01']);
    assert.equal(validSingle.status, 0, validSingle.stderr);
    const badArchive = path.join(tempRoot, 'bad-archive.json');
    fs.writeFileSync(badArchive, '{"SENTINEL_ARCHIVE":true}');
    const badArchiveRes = runCli(['validate', '--archive', badArchive]);
    assert.equal(badArchiveRes.status, 1);
    assert.equal(badArchiveRes.stderr.includes('SENTINEL'), false);
    assert.equal(badArchiveRes.stderr.includes(tempRoot), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE, `w08-cli-test-${pid}-bad1`)), false);
  } finally {
    cleanup(files.concat([tempRoot]));
  }
  assert.deepEqual(listTemp(), []);
});

test('W08 CLI 输出与输入边界：新目录/拒绝覆盖、受保护命名、符号链接越界、缓存与脱敏错误', () => {
  assert.equal(W08_PROTECTED_OUTPUT_PREFIXES.includes('w08-independent-'), true);
  assert.equal(W08_PROTECTED_OUTPUT_PREFIXES.includes('w07-independent-'), true);
  const pid = process.pid;
  const tempRoot = fs.mkdtempSync(path.join(EVIDENCE, '.w08-tmp-bound-'));
  const reportName = `w08-cli-test-${pid}-bound-r`;
  const archiveName = `w08-cli-test-${pid}-bound.json`;
  const linkName = `.w08-tmp-link-${pid}`;
  const linkPath = path.join(EVIDENCE, linkName);
  const created = [tempRoot, linkPath, path.join(EVIDENCE, reportName), path.join(EVIDENCE, archiveName)];
  try {
    const summarySample = path.join(ROOT, 'data', 'w08-local-checks-synthetic.json');
    const badArgCases = [
      [],
      ['--help'],
      ['unknown'],
      ['collect', '--help'],
      ['collect', '--out', 'spikes/workbench/evidence/w08-cli-test-bound.json'],
      ['collect', '--out', 'spikes/workbench/evidence/w08-cli-test-bound.json', '--report-dir', `evidence/${reportName}`, '--timeout-ms', '10'],
      ['archive', '--out', path.relative(process.cwd(), path.join(EVIDENCE, archiveName)), '--receipt', summarySample, '--extra', 'SENTINEL'],
      ['validate'],
      ['validate', '--archive', summarySample, '--archive', summarySample]
    ];
    for (const args of badArgCases) {
      const res = runCli(args);
      if (args.includes('--help')) {
        assert.equal(res.status, 0, res.stderr);
        continue;
      }
      assert.notEqual(res.status, 0, JSON.stringify(args));
      assert.equal(res.stderr.includes('SENTINEL'), false);
      assert.equal(res.stderr.includes(tempRoot), false);
      assert.match(res.stderr, /^W08 质量中心操作失败：/);
    }
    const releaseSample = runCli(['archive', '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', path.relative(process.cwd(), path.join(EVIDENCE, archiveName))]);
    assert.equal(releaseSample.status, 0, releaseSample.stderr);
    // input summary as archive rejected, symlink/oversize rejected.
    const badArchive = runCli(['validate', '--archive', summarySample]);
    assert.equal(badArchive.status, 1);
    assert.equal(badArchive.stderr.includes(summarySample), false);
    const linkInput = path.join(tempRoot, 'link.json');
    fs.symlinkSync(path.join(EVIDENCE, archiveName), linkInput);
    const linkRes = runCli(['validate', '--archive', linkInput]);
    assert.equal(linkRes.status, 1);
    assert.match(linkRes.stderr, /普通文件/);
    const directoryRes = runCli(['validate', '--archive', tempRoot]);
    assert.equal(directoryRes.status, 1);
    assert.match(directoryRes.stderr, /普通文件/);

    // 输出越界/嵌套/受保护命名/错误扩展名/已有目标。
    const outCases = [
      ['out', path.join(WORKBENCH_ROOT, 'w08-outside.json')],
      ['nested', path.join(EVIDENCE, 'nested', 'w08-nested.json')],
      ['protected', path.join(EVIDENCE, 'w08-independent-1.json')],
      ['protected2', path.join(EVIDENCE, 'w07-independent-1.json')],
      ['protected3', path.join(EVIDENCE, 'w05-long-test')],
      ['ext', path.join(EVIDENCE, 'w08-bad.txt')],
      ['existing', path.join(EVIDENCE, archiveName)],
      ['symlink', path.join(EVIDENCE, linkName, 'w08-link-out.json')]
    ];
    fs.symlinkSync('/private/tmp', linkPath);
    for (const [label, outPath] of outCases) {
      const args = ['archive', '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', outPath];
      const res = runCli(args);
      assert.notEqual(res.status, 0, label + ' ' + res.stdout);
      assert.match(res.stderr, /^W08 质量中心操作失败：/);
      assert.equal(res.stderr.includes(outPath), false, label + ' stderr leaked path');
      assert.equal(res.stderr.includes('SENTINEL'), false);
    }
    assert.equal(fs.existsSync(path.join(WORKBENCH_ROOT, 'w08-outside.json')), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'nested')), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w08-bad.txt')), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w08-independent-1.json')), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE, 'w08-link-out.json')), false);

    // 新建报告目录 + 既有目标不覆盖。
    const newReportPath = path.join(EVIDENCE, reportName);
    const okRes = runCli(['archive', '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', path.relative(process.cwd(), path.join(EVIDENCE, archiveName + '.new.json')), '--report-dir', path.relative(process.cwd(), newReportPath)]);
    created.push(path.join(EVIDENCE, archiveName + '.new.json'));
    // archiveName exists from earlier, so '.new.json' must be new; if '.new.json' also generated? cleanup later.
    assert.equal(okRes.status, 0, okRes.stderr || okRes.stdout);
    const beforeMd = fs.readFileSync(path.join(newReportPath, 'w08-quality-report.redacted.md'), 'utf8');
    const dirExists = runCli(['archive', '--receipt', path.join(ROOT, 'data', 'w07-synthetic-protocol.json'), '--out', path.relative(process.cwd(), path.join(EVIDENCE, archiveName + '.v2.json')), '--report-dir', path.relative(process.cwd(), newReportPath)]);
    assert.equal(dirExists.status, 1);
    assert.match(dirExists.stderr, /已存在/);
    assert.equal(fs.existsSync(path.join(EVIDENCE, archiveName + '.v2.json')), false);
    assert.equal(fs.readFileSync(path.join(newReportPath, 'w08-quality-report.redacted.md'), 'utf8'), beforeMd);
    assert.equal(fs.readdirSync(newReportPath).sort().join(','), 'w08-quality-report.redacted.json,w08-quality-report.redacted.md');
    // 删除链接并确认无临时残留。
    fs.unlinkSync(linkPath);
    cleanup([path.join(EVIDENCE, archiveName + '.new.json'), path.join(EVIDENCE, archiveName + '.v2.json')]);
  } finally {
    cleanup(created);
  }
  assert.deepEqual(listTemp(), []);
  for (const item of [path.join(EVIDENCE, archiveName), path.join(EVIDENCE, reportName), linkPath]) {
    assert.equal(fs.existsSync(item), false);
  }
});
