import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { loadWorkbenchCore } from '../tools/w04-receipt.mjs';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const COLLECTOR = path.join(ROOT, 'tools', 'collect-run.mjs');
const EVIDENCE = path.join(ROOT, 'evidence');
fs.mkdirSync(EVIDENCE, { recursive: true });

const REAL_1 = path.join(EVIDENCE, 'w04-real-run-1.json');
const REAL_2 = path.join(EVIDENCE, 'w04-real-run-2.json');
const FIXTURE_FAIL = path.join(EVIDENCE, 'w04-fixture-fail.json');
const PARTIAL_OUT = path.join(EVIDENCE, 'w04-partial-should-not-exist.json');
const TIMEOUT_OUT = path.join(EVIDENCE, 'w04-timeout-should-not-exist.json');
const CANCEL_OUT = path.join(EVIDENCE, 'w04-cancel-should-not-exist.json');

const OWN_ARTIFACTS = [REAL_1, REAL_2, FIXTURE_FAIL, PARTIAL_OUT, TIMEOUT_OUT, CANCEL_OUT];
for (const file of OWN_ARTIFACTS) {
  fs.rmSync(file, { force: true });
}

const core = loadWorkbenchCore();
const SENTINELS = JSON.parse(
  fs.readFileSync(path.join(ROOT, 'tests', 'fixtures', 'w04', 'privacy-sentinels.json'), 'utf8')
).sentinels;

function plain(value) {
  return JSON.parse(JSON.stringify(value));
}

function runCollector(args, options = {}) {
  const result = spawnSync(process.execPath, [COLLECTOR, ...args], {
    cwd: ROOT,
    encoding: 'utf8',
    timeout: options.timeout || 20000,
    env: { ...process.env, ...(options.env || {}) }
  });
  return {
    status: result.status,
    signal: result.signal,
    stdout: result.stdout || '',
    stderr: result.stderr || '',
    error: result.error || null
  };
}

function assertNoSentinels(text, label) {
  for (const sentinel of SENTINELS) {
    assert.equal(text.includes(sentinel), false, `${label} 不应包含哨兵 ${sentinel}`);
  }
}

function listW04TempDirs() {
  try {
    return fs.readdirSync(EVIDENCE).filter((name) => name.startsWith('.w04-tmp-')).sort();
  } catch (error) {
    return [];
  }
}

async function waitForTempDir(timeoutMs) {
  const started = Date.now();
  while (Date.now() - started < timeoutMs) {
    const dirs = listW04TempDirs();
    if (dirs.length > 0) return dirs[0];
    await new Promise((resolve) => setTimeout(resolve, 20));
  }
  return null;
}

function removeIfExists(file) {
  fs.rmSync(file, { force: true });
}

test('W04 CLI 参数与写入边界：显式白名单目标、越界拒绝、不覆盖已有文件、嵌套保护', () => {
  const help = runCollector(['--help']);
  assert.equal(help.status, 0);
  assert.match(help.stdout, /w-unit/);
  assert.match(help.stdout, /w-partial/);
  assert.match(help.stdout, /退出码/);
  assert.match(help.stdout, /十进制 MB/);

  const missingTarget = runCollector(['--out', path.join(EVIDENCE, 'w04-usage-guard.json')]);
  assert.equal(missingTarget.status, 1);
  assert.match(missingTarget.stderr, /必须显式指定白名单目标/);
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'w04-usage-guard.json')), false);

  const unknownTarget = runCollector([
    '--target', SENTINELS[0],
    '--out', path.join(EVIDENCE, 'w04-usage-guard.json')
  ]);
  assert.equal(unknownTarget.status, 1);
  assert.match(unknownTarget.stderr, /未知目标/);
  assertNoSentinels(unknownTarget.stderr + unknownTarget.stdout, '未知目标错误');
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'w04-usage-guard.json')), false);

  const outsideOut = path.join(ROOT, '..', SENTINELS[0] + '-outside.json');
  const outside = runCollector(['--target', 'w-unit', '--out', outsideOut]);
  assert.equal(outside.status, 1);
  assert.match(outside.stderr, /写入边界/);
  assertNoSentinels(outside.stderr + outside.stdout, '越界路径错误');
  assert.equal(fs.existsSync(outsideOut), false);

  const badExt = runCollector(['--target', 'w-unit', '--out', path.join(EVIDENCE, 'w04-usage-guard.txt')]);
  assert.equal(badExt.status, 1);
  assert.match(badExt.stderr, /\.json/);
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'w04-usage-guard.txt')), false);

  const existingPath = path.join(EVIDENCE, SENTINELS[0] + '-existing-guard.json');
  const existingContent = JSON.stringify({ marker: SENTINELS[1] }) + '\n';
  fs.writeFileSync(existingPath, existingContent);
  try {
    const existing = runCollector(['--target', 'w-fixture', '--out', existingPath]);
    assert.equal(existing.status, 1);
    assert.match(existing.stderr, /已存在|拒绝覆盖/);
    assertNoSentinels(existing.stderr + existing.stdout, '已存在文件错误');
    assert.equal(fs.readFileSync(existingPath, 'utf8'), existingContent);
  } finally {
    removeIfExists(existingPath);
  }

  const badConfigs = [
    ['--interval-ms', '49'],
    ['--interval-ms', '1001'],
    ['--timeout-ms', '99'],
    ['--timeout-ms', '999999'],
    ['--interval-ms', '50', '--timeout-ms', '10000'],
    ['--interval-ms', '100', '--timeout-ms', '50']
  ];
  for (const extra of badConfigs) {
    const out = path.join(EVIDENCE, 'w04-usage-guard.json');
    const result = runCollector(['--target', 'w-fixture', '--out', out, ...extra]);
    assert.equal(result.status, 1, extra.join(' '));
    assert.match(result.stderr, /范围|上限/, extra.join(' '));
    assert.equal(fs.existsSync(out), false);
  }

  const nestedOut = path.join(EVIDENCE, 'w04-usage-guard.json');
  const nested = runCollector(
    ['--target', 'w-fixture', '--out', nestedOut],
    { env: { W04_COLLECTOR_ACTIVE: '1' } }
  );
  assert.equal(nested.status, 1);
  assert.match(nested.stderr, /嵌套/);
  assert.equal(fs.existsSync(nestedOut), false);

  const arbitraryCommand = runCollector([
    '--target', 'w-unit --help',
    '--out', path.join(EVIDENCE, 'w04-usage-guard.json')
  ]);
  assert.equal(arbitraryCommand.status, 1);
  assert.equal(fs.existsSync(path.join(EVIDENCE, 'w04-usage-guard.json')), false);
});

test('W04 CLI 真实采集：两次独立快照有效、稳定对齐、字段脱敏且为真实进程采样', () => {
  const run1 = runCollector(['--target', 'w-unit', '--out', REAL_1]);
  assert.equal(run1.status, 0, run1.stderr);
  assert.equal(run1.stderr, '');
  assert.match(run1.stdout, /W04 采集完成/);
  assert.match(run1.stdout, /目标 W-UNIT/);
  assert.match(run1.stdout, /测试 36（通过 36 \/ 失败 0 \/ 跳过 0）/);
  assert.equal(run1.stdout.includes('w04-real-run-1.json'), false);
  assert.equal(run1.stdout.includes('evidence/'), false);
  assertNoSentinels(run1.stdout + run1.stderr, '真实采集 1 输出');
  assert.equal(run1.stdout.includes('unit.test.mjs'), false);
  assert.equal(run1.stdout.includes('/Volumes/'), false);

  const run2 = runCollector(['--target', 'w-unit', '--out', REAL_2]);
  assert.equal(run2.status, 0, run2.stderr);
  assert.equal(run2.stderr, '');
  assertNoSentinels(run2.stdout + run2.stderr, '真实采集 2 输出');

  const raw1 = fs.readFileSync(REAL_1, 'utf8');
  const raw2 = fs.readFileSync(REAL_2, 'utf8');
  assertNoSentinels(raw1 + raw2, '真实回执');
  for (const raw of [raw1, raw2]) {
    assert.equal(raw.includes('/Volumes/'), false);
    assert.equal(raw.includes('/Users/'), false);
    assert.equal(raw.includes('unit.test.mjs'), false);
    assert.equal(raw.includes('process.argv'), false);
    assert.equal(raw.includes('NODE_OPTIONS'), false);
    assert.equal(raw.includes('tests/fixtures'), false);
  }
  const parsed1 = core.parseDatasetText(raw1);
  const parsed2 = core.parseDatasetText(raw2);
  assert.equal(parsed1.ok, true, JSON.stringify(parsed1.errors));
  assert.equal(parsed2.ok, true, JSON.stringify(parsed2.errors));
  const receipt1 = parsed1.dataset;
  const receipt2 = parsed2.dataset;
  for (const receipt of [receipt1, receipt2]) {
    assert.equal(receipt.schemaVersion, '1.0');
    assert.equal(receipt.meta.source, 'redacted-local');
    assert.equal(receipt.meta.timezone, 'UTC');
    assert.equal(receipt.meta.title, 'W04 本机实测 · W 工作台单元测试');
    assert.match(receipt.meta.note, /W04 本机实测/);
    assert.match(receipt.meta.note, /非 A\/R\/H\/iOS 真实运行/);
    assert.match(receipt.meta.note, /CPU%=占本机逻辑核容量/);
    assert.match(receipt.meta.note, /RSS=MB/);
    assert.match(receipt.meta.note, /1,000,000 字节|十进制/);
    assert.match(receipt.meta.note, /短任务不补点/);
    const collection = receipt.meta.collection;
    assert.equal(collection.line, 'W');
    assert.equal(collection.tool, 'w04-collector');
    assert.equal(collection.target, 'W-UNIT');
    assert.equal(collection.scope, 'target-test-process');
    assert.equal(collection.cpuBasis, 'logical-cpu-capacity-share');
    assert.equal(collection.rssUnit, 'MB');
    assert.equal(Number.isInteger(collection.logicalCpus) && collection.logicalCpus >= 1, true);
    assert.equal(collection.sampleIntervalMs, 100);
    assert.equal(collection.timeoutMs, 8000);

    assert.equal(receipt.tasks.length, 3);
    assert.deepEqual(plain(receipt.tasks.map((task) => task.id)), ['W-UNIT-01', 'W-UNIT-02', 'W-UNIT-03']);
    assert.equal(receipt.tasks.every((task) => task.line === 'W' && task.status === 'passed'), true);
    assert.deepEqual(plain(receipt.tasks.map((task) => task.tests.length)), [12, 12, 12]);
    assert.equal(receipt.tasks.every((task) => task.failures.length === 0), true);
    const flatTests = receipt.tasks.flatMap((task) => task.tests.map((item) => ({ taskId: task.id, ...item })));
    assert.equal(flatTests.length, 36);
    assert.equal(flatTests[0].id, 'T-W04-UNIT-001');
    assert.equal(flatTests[35].id, 'T-W04-UNIT-036');
    assert.equal(new Set(flatTests.map((item) => item.id)).size, 36);
    assert.equal(flatTests.every((item) => item.status === 'passed'), true);
    assert.equal(flatTests.every((item) => Number.isFinite(item.durationMs) && item.durationMs >= 0), true);
    assert.equal(flatTests.some((item) => item.durationMs > 0), true);
    const stats = core.summarizeDataset(receipt);
    assert.equal(stats.testsTotal, 36);
    assert.equal(stats.testsByStatus.passed, 36);
    assert.equal(stats.passRate, 100);
    assert.equal(stats.tasksByLine.W, 3);
    assert.equal(stats.logsTotal, 36);
    assert.equal(receipt.logs.length, 36);
    assert.equal(receipt.logs.every((entry) => entry.location.startsWith('w04://W-UNIT-')), true);
    assert.equal(receipt.logs.every((entry) => /^L-W04-UNIT-\d{3}$/.test(entry.id)), true);
    assert.equal(receipt.logs.every((entry) => entry.at <= receipt.meta.generatedAt), true);

    const samples = receipt.resources.samples;
    assert.equal(samples.length >= 1 && samples.length <= 96, true);
    let previous = -Infinity;
    for (const sample of samples) {
      const atMs = Date.parse(sample.at);
      assert.equal(Number.isFinite(atMs), true);
      assert.equal(atMs > previous, true);
      previous = atMs;
      assert.equal(sample.at <= receipt.meta.generatedAt, true);
      assert.equal(Number.isFinite(sample.cpuPct) && sample.cpuPct >= 0 && sample.cpuPct <= 100, true);
      assert.equal(Number.isFinite(sample.memoryMB) && sample.memoryMB > 0 && sample.memoryMB <= 65536, true);
    }
    assert.equal(samples.some((sample) => sample.cpuPct > 0), true);
    assert.equal(samples.some((sample) => sample.memoryMB > 0), true);
    assert.equal(receipt.logs.every((entry) => entry.at >= samples[0].at), true);
  }

  assert.notEqual(receipt1.meta.generatedAt, receipt2.meta.generatedAt);
  assert.notEqual(core.fingerprintDataset(receipt1), core.fingerprintDataset(receipt2));
  const tests1 = receipt1.tasks.flatMap((task) => task.tests.map((item) => task.id + '::' + item.id)).sort();
  const tests2 = receipt2.tasks.flatMap((task) => task.tests.map((item) => task.id + '::' + item.id)).sort();
  assert.deepEqual(plain(tests1), plain(tests2));

  const comparison = core.compareDatasets(receipt1, receipt2);
  assert.equal(comparison.tests.length, 36);
  assert.equal(comparison.tests.every((row) => row.line === 'W'), true);
  assert.equal(comparison.tests.every((row) => row.presence === 'both'), true);
  assert.equal(comparison.counts.new_failed, 0);
  assert.equal(comparison.counts.persistent_failed, 0);
  assert.equal(comparison.counts.recovered, 0);
  assert.equal(comparison.counts.added, 0);
  assert.equal(comparison.counts.missing, 0);
  assert.equal(core.filterCompareResults(comparison.tests, { line: 'W' }).length, 36);
  assert.equal(typeof comparison.resources.comparable, 'boolean');
  assert.ok(comparison.resources.metrics.baseline && comparison.resources.metrics.candidate);
  assert.equal(Number.isFinite(comparison.resources.metrics.baseline.cpuAvg), true);
  assert.equal(Number.isFinite(comparison.resources.metrics.candidate.cpuAvg), true);
  assert.equal(Number.isFinite(comparison.resources.metrics.baseline.memoryPeak), true);
  assert.equal(Number.isFinite(comparison.resources.metrics.candidate.memoryPeak), true);
  if (!comparison.resources.comparable) {
    assert.equal(comparison.resources.mismatchReasons.length > 0, true);
    assert.equal(comparison.resources.cpuAvgAbnormal, false);
    assert.equal(comparison.resources.cpuPeakAbnormal, false);
    assert.equal(comparison.resources.memoryPeakAbnormal, false);
  }
  assert.equal(fs.existsSync(REAL_1), true);
  assert.equal(fs.existsSync(REAL_2), true);
});

test('W04 CLI 失败路径与隐私哨兵：有效失败诊断回执、退出码 2 且不回显敏感原值', () => {
  const result = runCollector(
    ['--target', 'w-fixture', '--out', FIXTURE_FAIL],
    { env: { SYNTH_W04_PRIVACY_ENV: SENTINELS[5] } }
  );
  assert.equal(result.status, 2, result.stderr);
  assert.match(result.stdout, /目标测试有失败/);
  assert.match(result.stdout, /目标 W-FIXTURE/);
  assert.match(result.stdout, /测试 3（通过 1 \/ 失败 1 \/ 跳过 1）/);
  assert.equal(result.stderr, '');
  assertNoSentinels(result.stdout + result.stderr, '失败夹具 CLI 输出');

  const raw = fs.readFileSync(FIXTURE_FAIL, 'utf8');
  assertNoSentinels(raw, '失败夹具回执');
  for (const forbidden of ['/Volumes/', '/Users/', 'tests/fixtures', 'privacy-fixture', 'Error:', 'SYNTHETIC', 'raw-stdout', 'raw-stderr']) {
    assert.equal(raw.includes(forbidden), false, '回执不应包含 ' + forbidden);
  }
  const parsed = core.parseDatasetText(raw);
  assert.equal(parsed.ok, true, JSON.stringify(parsed.errors));
  const receipt = parsed.dataset;
  assert.equal(receipt.meta.source, 'synthetic');
  assert.equal(receipt.meta.collection.line, 'W');
  assert.equal(receipt.meta.collection.target, 'W-FIXTURE');
  assert.equal(receipt.meta.timezone, 'UTC');
  assert.equal(receipt.tasks.length, 1);
  const task = receipt.tasks[0];
  assert.equal(task.id, 'W-FIXTURE');
  assert.equal(task.line, 'W');
  assert.equal(task.status, 'failed');
  assert.deepEqual(plain(task.tests.map((item) => [item.id, item.name, item.status])), [
    ['T-W04-FIX-001', '合成通过用例', 'passed'],
    ['T-W04-FIX-002', '合成失败用例', 'failed'],
    ['T-W04-FIX-003', '合成跳过用例', 'skipped']
  ]);
  assert.equal(task.failures.length, 1);
  const failure = task.failures[0];
  assert.equal(failure.id, 'F-W04-FIX-002');
  assert.equal(failure.testId, 'T-W04-FIX-002');
  assert.equal(failure.logId, 'L-W04-FIX-002');
  assert.equal(failure.location, 'w04://W-FIXTURE/T-W04-FIX-002');
  assert.match(failure.reason, /脱敏丢弃/);
  const located = core.locateTestFailure(receipt, 'W-FIXTURE', 'T-W04-FIX-002');
  assert.ok(located);
  assert.equal(located.failure.id, failure.id);
  assert.equal(located.log.id, failure.logId);
  assert.equal(located.log.level, 'error');
  assert.match(located.log.message, /错误详情已丢弃/);
  assert.equal(receipt.logs.length, 3);
  assert.equal(receipt.logs.filter((entry) => entry.level === 'error').length, 1);
  assert.equal(receipt.logs.every((entry) => entry.location.startsWith('w04://W-FIXTURE/')), true);
  assert.equal(core.summarizeDataset(receipt).passRate, 50);
  assert.ok(receipt.resources.samples.length >= 1);
  assert.equal(core.summarizeResources(receipt.resources.samples) !== null, true);

  const sentinelOut = path.join(EVIDENCE, SENTINELS[0] + '-out.json');
  removeIfExists(sentinelOut);
  try {
    const sentinelRun = runCollector(['--target', 'w-fixture', '--out', sentinelOut]);
    assert.equal(sentinelRun.status, 2, sentinelRun.stderr);
    assertNoSentinels(sentinelRun.stdout + sentinelRun.stderr, '成功提示与输出文件名隐私');
    assert.equal(sentinelRun.stdout.includes('evidence/'), false);
    assert.equal(sentinelRun.stdout.includes('w04-'), false);
    assert.equal(sentinelRun.stderr.includes('w04-'), false);
    assert.equal(fs.existsSync(sentinelOut), true);
    const sentinelReceiptText = fs.readFileSync(sentinelOut, 'utf8');
    assertNoSentinels(sentinelReceiptText, '哨兵文件名回执');
  } finally {
    removeIfExists(sentinelOut);
  }
});

test('W04 CLI 完整性：预期测试集合缺失时以采集错误退出且不产出假成功回执', () => {
  removeIfExists(PARTIAL_OUT);
  const before = listW04TempDirs();
  const result = runCollector(['--target', 'w-partial', '--out', PARTIAL_OUT]);
  assert.equal(result.status, 4, result.stderr);
  assert.equal(result.stdout, '');
  assert.match(result.stderr, /测试集合不完整（期望 3 项，实际 2 项）/);
  assertNoSentinels(result.stdout + result.stderr, '不完整集合错误');
  assert.equal(fs.existsSync(PARTIAL_OUT), false);
  assert.deepEqual(listW04TempDirs(), before);
});

test('W04 CLI 超时、取消与临时产物清理：退出码可区分且不留下回执/临时目录', async () => {
  removeIfExists(TIMEOUT_OUT);
  removeIfExists(CANCEL_OUT);
  const before = listW04TempDirs();

  const startedAt = Date.now();
  const timeout = runCollector(['--target', 'w-slow', '--timeout-ms', '400', '--out', TIMEOUT_OUT]);
  const elapsed = Date.now() - startedAt;
  assert.equal(timeout.status, 3, timeout.stderr);
  assert.match(timeout.stderr, /超时/);
  assert.match(timeout.stderr, /清理/);
  assert.equal(timeout.stdout, '');
  assert.equal(elapsed < 1800, true, '超时应及时终止目标进程，实际 ' + elapsed + 'ms');
  assert.equal(fs.existsSync(TIMEOUT_OUT), false);
  assert.deepEqual(listW04TempDirs(), before);

  let observedTemp = null;
  const cancel = await new Promise((resolve, reject) => {
    const child = spawn(
      process.execPath,
      [COLLECTOR, '--target', 'w-slow', '--out', CANCEL_OUT],
      { cwd: ROOT, env: { ...process.env }, stdio: ['ignore', 'pipe', 'pipe'] }
    );
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => { stdout += chunk.toString('utf8'); });
    child.stderr.on('data', (chunk) => { stderr += chunk.toString('utf8'); });
    const timer = setTimeout(() => {
      waitForTempDir(1500).then((found) => {
        if (found) {
          try {
            const stat = fs.statSync(path.join(EVIDENCE, found));
            observedTemp = { name: found, isDirectory: stat.isDirectory(), mode: stat.mode & 0o777 };
          } catch (error) {
            observedTemp = null;
          }
        }
        child.kill('SIGTERM');
      }).catch(reject);
    }, 150);
    const guard = setTimeout(() => {
      child.kill('SIGKILL');
      reject(new Error('取消测试超时'));
    }, 5000);
    child.on('error', reject);
    child.on('exit', (code, signal) => {
      clearTimeout(timer);
      clearTimeout(guard);
      resolve({ code, signal, stdout, stderr });
    });
  });
  assert.equal(cancel.code, 143, '取消应以可区分状态 143 退出');
  assert.match(cancel.stderr, /取消/);
  assert.match(cancel.stderr, /清理/);
  assert.equal(cancel.stdout, '');
  assert.ok(observedTemp, '应在工作台 evidence/ 下观察到私有临时目录');
  assert.equal(observedTemp.name.startsWith('.w04-tmp-'), true);
  assert.equal(observedTemp.isDirectory, true);
  assert.equal(observedTemp.mode, 0o700);
  assert.equal(fs.existsSync(CANCEL_OUT), false);
  assert.deepEqual(listW04TempDirs(), before);
  assert.equal(cancel.stdout.includes('W04 采集完成'), false);
});
