import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import {
  EVIDENCE_ROOT,
  WORKBENCH_ROOT,
  SafeCliError,
  resolveSafeNewOutputDir,
  stageAndCommitOutput,
  writeExclusive
} from '../tools/w06-safe-io.mjs';

const REPORT_CLI = path.join(WORKBENCH_ROOT, 'tools', 'w06-report.mjs');
const FORMAL_CLI = path.join(WORKBENCH_ROOT, 'tools', 'w06-formal-recheck.mjs');
const RUN1 = path.join(WORKBENCH_ROOT, 'samples', 'runs', 'run-1.json');
const RUN2 = path.join(WORKBENCH_ROOT, 'samples', 'runs', 'run-2.json');
const createdPaths = new Set();
let sequence = 0;

function nextId(tag) {
  sequence += 1;
  return 'w06-cli-' + process.pid + '-' + sequence + '-' + tag;
}

function makeInputDir() {
  const dir = fs.mkdtempSync(path.join(EVIDENCE_ROOT, 'w06-cli-input-'));
  createdPaths.add(dir);
  return dir;
}

function makeExistingDir(name) {
  const dir = path.join(EVIDENCE_ROOT, name);
  fs.mkdirSync(dir, { mode: 0o700 });
  createdPaths.add(dir);
  return dir;
}

function track(filePath) {
  createdPaths.add(filePath);
  return filePath;
}

function cleanupAll() {
  for (const item of Array.from(createdPaths).reverse()) {
    try { fs.rmSync(item, { recursive: true, force: true }); } catch (error) { /* 清理测试自有路径 */ }
  }
  createdPaths.clear();
}

function runCli(script, args) {
  return spawnSync(process.execPath, [script, ...args], {
    cwd: WORKBENCH_ROOT,
    encoding: 'utf8',
    timeout: 20000
  });
}

function combinedOutput(result) {
  return (result.stdout || '') + '\n' + (result.stderr || '');
}

function assertNoTempDirs() {
  const leftovers = fs.readdirSync(EVIDENCE_ROOT).filter((name) => name.startsWith('.w06-tmp-'));
  assert.deepEqual(leftovers, []);
}

function writeJsonFile(dir, name, value) {
  const full = track(path.join(dir, name));
  fs.writeFileSync(full, JSON.stringify(value), 'utf8');
  return full;
}

test('W06 CLI 有效单份与对比：固定脱敏文件名/可解析/权限、成功不回显 --out-dir 原文且无暂存残留', () => {
  const marker = 'SENTINELOUTDIR' + process.pid;
  const singleDirName = nextId(marker);
  const compareDirName = nextId(marker + 'CMP');
  const singleOut = track(path.join(EVIDENCE_ROOT, singleDirName));
  const compareOut = track(path.join(EVIDENCE_ROOT, compareDirName));
  try {
    const single = runCli(REPORT_CLI, ['--single', 'samples/runs/run-1.json', '--out-dir', 'evidence/' + singleDirName]);
    assert.equal(single.status, 0, single.stderr);
    const combined = combinedOutput(single);
    assert.equal(combined.includes(singleDirName), false);
    assert.equal(combined.includes(marker), false);
    assert.equal(combined.includes('evidence/'), false);
    const singleSummary = JSON.parse(single.stdout);
    assert.equal(singleSummary.ok, true);
    assert.equal(singleSummary.kind, 'single');
    assert.deepEqual(singleSummary.files, ['w06-single-diagnosis.redacted.md', 'w06-single-diagnosis.redacted.json']);
    const singleFiles = fs.readdirSync(singleOut).sort();
    assert.deepEqual(singleFiles, ['w06-single-diagnosis.redacted.json', 'w06-single-diagnosis.redacted.md']);
    assert.equal(fs.statSync(singleOut).mode & 0o077, 0);
    for (const name of singleFiles) {
      const stat = fs.statSync(path.join(singleOut, name));
      assert.equal(stat.mode & 0o077, 0);
      assert.equal(stat.size > 500, true);
    }
    const singleReport = JSON.parse(fs.readFileSync(path.join(singleOut, 'w06-single-diagnosis.redacted.json'), 'utf8'));
    assert.equal(singleReport.reportType, 'u-aetheria-w06-diagnostic-report');
    assert.equal(singleReport.formatVersion, '1.0');
    assert.equal(singleReport.kind, 'single');
    assert.equal(singleReport.scope.comparison, null);

    const compare = runCli(REPORT_CLI, ['--compare', 'samples/runs/run-1.json', 'samples/runs/run-2.json', '--out-dir', 'evidence/' + compareDirName]);
    assert.equal(compare.status, 0, compare.stderr);
    const compareCombined = combinedOutput(compare);
    assert.equal(compareCombined.includes(compareDirName), false);
    assert.equal(compareCombined.includes(marker), false);
    const compareSummary = JSON.parse(compare.stdout);
    assert.equal(compareSummary.ok, true);
    assert.equal(compareSummary.kind, 'comparison');
    assert.deepEqual(compareSummary.files, ['w06-comparison-diagnosis.redacted.md', 'w06-comparison-diagnosis.redacted.json']);
    const compareReport = JSON.parse(fs.readFileSync(path.join(compareOut, 'w06-comparison-diagnosis.redacted.json'), 'utf8'));
    assert.equal(compareReport.kind, 'comparison');
    assert.equal(typeof compareReport.resources.evaluation.status, 'string');
    assert.equal(typeof compareReport.resources.reviewReasons.length, 'number');
    assertNoTempDirs();
  } finally {
    cleanupAll();
  }
  assert.equal(fs.existsSync(singleOut), false);
  assert.equal(fs.existsSync(compareOut), false);
});

test('W06 CLI 参数校验：未知/缺值/重复参数与帮助不回显哨兵且不创建输出', () => {
  const sentinel = 'SENTINEL_UNKNOWN_ARG_7719';
  const outName = nextId('never');
  const cases = [
    ['--evil', sentinel, '--out-dir', 'evidence/' + outName],
    ['--single'],
    ['--compare', 'samples/runs/run-1.json'],
    ['--single', 'samples/runs/run-1.json', '--out-dir'],
    ['--single', 'samples/runs/run-1.json', '--out-dir', 'evidence/' + outName, '--out-dir', 'evidence/' + outName + '-b'],
    ['--single', 'samples/runs/run-1.json', '--compare', 'samples/runs/run-1.json', 'samples/runs/run-2.json', '--out-dir', 'evidence/' + outName],
    ['--out-dir', 'evidence/' + outName]
  ];
  for (const args of cases) {
    const result = runCli(REPORT_CLI, args);
    assert.equal(result.status, 1);
    const output = combinedOutput(result);
    assert.equal(output.includes(sentinel), false);
    assert.equal(output.includes(outName), false);
    assert.match(result.stderr, /W06 报告生成失败：/);
    assert.equal(fs.existsSync(path.join(EVIDENCE_ROOT, outName)), false);
    assert.equal(fs.existsSync(path.join(EVIDENCE_ROOT, outName + '-b')), false);
  }
  const help = runCli(REPORT_CLI, ['--help']);
  assert.equal(help.status, 0);
  assert.match(help.stdout, /用法：node spikes\/workbench\/tools\/w06-report\.mjs --single/);
  assert.match(help.stdout, /--compare/);
  assert.equal(combinedOutput(help).includes(sentinel), false);
  assertNoTempDirs();
});

test('W06 CLI 输入校验脱敏：畸形 JSON/未知键/重复 ID 的原始键值与路径不回显、无输出与暂存半成品', () => {
  const inputDir = makeInputDir();
  const sentinel = 'SENTINEL_VALIDATION_RAW_6621';
  const malformed = track(path.join(inputDir, 'SENTINEL_BAD_FILENAME.json'));
  fs.writeFileSync(malformed, '{ "SENTINEL_RAW_KEY": "' + sentinel + '", bad', 'utf8');
  const validBase = JSON.parse(fs.readFileSync(RUN1, 'utf8'));
  const unknownKey = JSON.parse(JSON.stringify(validBase));
  unknownKey.meta['SENTINEL_UNKNOWN_KEY_' + sentinel] = 'SENTINEL_UNKNOWN_VALUE_' + sentinel;
  const unknownFile = writeJsonFile(inputDir, 'unknown.json', unknownKey);
  const dupId = JSON.parse(JSON.stringify(validBase));
  dupId.tasks[1].id = dupId.tasks[0].id;
  dupId.tasks[0].id = 'SENTINEL_DUP_TASK_' + sentinel;
  dupId.tasks[1].id = 'SENTINEL_DUP_TASK_' + sentinel;
  const dupFile = writeJsonFile(inputDir, 'dup.json', dupId);

  try {
    for (const inputFile of [malformed, unknownFile, dupFile]) {
      const outName = nextId('invalid');
      const outPath = path.join(EVIDENCE_ROOT, outName);
      track(outPath);
      const result = runCli(REPORT_CLI, ['--single', inputFile, '--out-dir', 'evidence/' + outName]);
      assert.equal(result.status, 1);
      const output = combinedOutput(result);
      assert.equal(output.includes(sentinel), false);
      assert.equal(output.includes('SENTINEL_UNKNOWN_KEY'), false);
      assert.equal(output.includes('SENTINEL_BAD_FILENAME'), false);
      assert.equal(output.includes('SENTINEL_DUP_TASK'), false);
      assert.equal(output.includes(inputDir), false);
      assert.equal(output.includes(outName), false);
      assert.match(result.stderr, /快照校验失败（脱敏错误/);
      assert.equal(fs.existsSync(outPath), false);
    }
    assertNoTempDirs();
  } finally {
    cleanupAll();
  }
});

test('W06 CLI 输入安全：拒绝设备/符号链接/目录/超大输入且不读入不创建输出', () => {
  const inputDir = makeInputDir();
  const linkInput = track(path.join(inputDir, 'w06-input-link.json'));
  fs.symlinkSync(RUN1, linkInput);
  const oversize = track(path.join(inputDir, 'oversize.json'));
  fs.writeFileSync(oversize, Buffer.alloc(1024 * 1024 + 1, 0x7b));
  const subDir = track(path.join(inputDir, 'directory-input.json'));
  fs.mkdirSync(subDir, { mode: 0o700 });
  const sentinel = 'SENTINEL_INPUT_SECURITY_4471';
  try {
    for (const inputFile of ['/dev/null', linkInput, subDir, oversize]) {
      const outName = nextId('in-safety');
      const outPath = track(path.join(EVIDENCE_ROOT, outName));
      const result = runCli(REPORT_CLI, ['--single', inputFile, '--out-dir', 'evidence/' + outName]);
      assert.equal(result.status, 1);
      const output = combinedOutput(result);
      assert.equal(output.includes(sentinel), false);
      assert.equal(output.includes(inputDir), false);
      assert.equal(output.includes(outName), false);
      assert.match(result.stderr, /W06 报告生成失败：/);
      assert.equal(fs.existsSync(outPath), false);
    }
    const oversizeResult = runCli(REPORT_CLI, ['--single', oversize, '--out-dir', 'evidence/' + nextId('over')]);
    assert.match(oversizeResult.stderr, /超过 1 MiB 输入上限/);
    const deviceResult = runCli(REPORT_CLI, ['--single', '/dev/null', '--out-dir', 'evidence/' + nextId('dev')]);
    assert.match(deviceResult.stderr, /不是普通文件/);
    const symlinkResult = runCli(REPORT_CLI, ['--single', linkInput, '--out-dir', 'evidence/' + nextId('linkin')]);
    assert.match(symlinkResult.stderr, /不是普通文件/);
    const dirResult = runCli(REPORT_CLI, ['--single', subDir, '--out-dir', 'evidence/' + nextId('dirin')]);
    assert.match(dirResult.stderr, /不是普通文件/);
    assertNoTempDirs();
  } finally {
    cleanupAll();
  }
});

test('W06 CLI 输出边界：父目录符号链接越界拒绝且不写工作台外、既有/嵌套/受保护长测命名/超界拒绝', () => {
  const linkName = nextId('link');
  const linkPath = track(path.join(EVIDENCE_ROOT, linkName));
  fs.symlinkSync('/tmp', linkPath);
  const outsideName = 'w06-cli-escape-' + process.pid;
  const outsideTarget = '/tmp/' + outsideName;
  const existingName = nextId('existing');
  const existingDir = makeExistingDir(existingName);
  const parentName = nextId('parent');
  const parentDir = makeExistingDir(parentName);
  const protectedName = 'w05-long-w06-cli-never-' + process.pid;
  const protectedPath = track(path.join(EVIDENCE_ROOT, protectedName));
  try {
    const escape = runCli(REPORT_CLI, ['--single', 'samples/runs/run-1.json', '--out-dir', 'evidence/' + linkName + '/' + outsideName]);
    assert.equal(escape.status, 1);
    const escapeOut = combinedOutput(escape);
    assert.equal(escapeOut.includes(linkName), false);
    assert.equal(escapeOut.includes(outsideName), false);
    assert.equal(escapeOut.includes('/tmp'), false);
    assert.equal(fs.existsSync(outsideTarget), false);
    assert.match(escape.stderr, /输出目录必须为 evidence 真实目录下的新子目录/);

    const existing = runCli(REPORT_CLI, ['--single', 'samples/runs/run-1.json', '--out-dir', 'evidence/' + existingName]);
    assert.equal(existing.status, 1);
    assert.match(existing.stderr, /输出目录已存在/);
    assert.deepEqual(fs.readdirSync(existingDir), []);

    const nested = runCli(REPORT_CLI, ['--single', 'samples/runs/run-1.json', '--out-dir', 'evidence/' + parentName + '/nested']);
    assert.equal(nested.status, 1);
    assert.match(nested.stderr, /evidence 真实目录下的新子目录/);
    assert.deepEqual(fs.readdirSync(parentDir), []);
    assert.equal(fs.existsSync(path.join(parentDir, 'nested')), false);

    const protectedResult = runCli(REPORT_CLI, ['--single', 'samples/runs/run-1.json', '--out-dir', 'evidence/' + protectedName]);
    assert.equal(protectedResult.status, 1);
    assert.match(protectedResult.stderr, /输出目录名受保护/);
    assert.equal(combinedOutput(protectedResult).includes(protectedName), false);
    assert.equal(fs.existsSync(protectedPath), false);

    const outsideResult = runCli(REPORT_CLI, ['--single', 'samples/runs/run-1.json', '--out-dir', outsideTarget]);
    assert.equal(outsideResult.status, 1);
    assert.equal(combinedOutput(outsideResult).includes(outsideName), false);
    assert.equal(fs.existsSync(outsideTarget), false);
    assertNoTempDirs();
  } finally {
    try { if (fs.existsSync(outsideTarget)) fs.rmSync(outsideTarget, { recursive: true, force: true }); } catch (error) { /* 清理测试自有路径 */ }
    cleanupAll();
  }
  assert.equal(fs.existsSync(linkPath), false);
  assert.equal(fs.existsSync(protectedPath), false);
});

test('W06 正式复验 CLI 参数与边界拒绝：不回显哨兵、不读取/触碰正式长测目录、不创建输出', () => {
  const sentinel = 'SENTINEL_FORMAL_ARG_9931';
  const help = runCli(FORMAL_CLI, ['--help']);
  assert.equal(help.status, 0);
  assert.match(help.stdout, /用法：node spikes\/workbench\/tools\/w06-formal-recheck\.mjs --out-dir/);
  const unknown = runCli(FORMAL_CLI, ['--evil', sentinel, '--out-dir', 'evidence/' + nextId('formal')]);
  assert.equal(unknown.status, 1);
  assert.equal(combinedOutput(unknown).includes(sentinel), false);
  assert.match(unknown.stderr, /包含未知参数/);

  const linkName = nextId('formal-link');
  const linkPath = track(path.join(EVIDENCE_ROOT, linkName));
  fs.symlinkSync('/tmp', linkPath);
  const outsideName = 'w06-cli-formal-escape-' + process.pid;
  const outsideTarget = '/tmp/' + outsideName;
  const protectedName = 'w05-long-w06-cli-formal-never-' + process.pid;
  const protectedPath = track(path.join(EVIDENCE_ROOT, protectedName));
  try {
    const cases = [
      ['--out-dir', outsideTarget],
      ['--out-dir', 'evidence/' + linkName + '/' + outsideName],
      ['--out-dir', 'evidence/' + protectedName],
      ['--out-dir', 'evidence']
    ];
    for (const args of cases) {
      const result = runCli(FORMAL_CLI, args);
      assert.equal(result.status, 1);
      const output = combinedOutput(result);
      assert.equal(output.includes(sentinel), false);
      assert.equal(output.includes(linkName), false);
      assert.equal(output.includes(outsideName), false);
      assert.equal(output.includes(protectedName), false);
      assert.equal(output.includes('优化前'), false);
      assert.match(result.stderr, /W06 正式快照复验失败：/);
    }
    assert.equal(fs.existsSync(outsideTarget), false);
    assert.equal(fs.existsSync(protectedPath), false);
    assertNoTempDirs();
  } finally {
    try { if (fs.existsSync(outsideTarget)) fs.rmSync(outsideTarget, { recursive: true, force: true }); } catch (error) { /* 清理测试自有路径 */ }
    cleanupAll();
  }
});

test('W06 安全 I/O 原子性：暂存写入失败/目标竞争不残留半成品，脱敏错误不含路径哨兵', () => {
  const sentinel = 'SENTINEL_SAFE_IO_5521';
  const badRaw = 'evidence/' + nextId('x') + '/' + sentinel;
  assert.throws(() => resolveSafeNewOutputDir(badRaw), (error) => {
    assert.equal(error instanceof SafeCliError, true);
    assert.equal(error.safeMessage.includes(sentinel), false);
    return true;
  });
  const outName = nextId('atomic');
  const output = resolveSafeNewOutputDir('evidence/' + outName);
  const target = track(output.targetDir);
  assert.throws(() => stageAndCommitOutput(output, (tempDir) => {
    writeExclusive(tempDir, 'first.txt', 'partial');
    throw new Error('模拟写入失败 ' + sentinel);
  }), (error) => {
    assert.equal(error instanceof SafeCliError, true);
    assert.equal(error.safeMessage.includes(sentinel), false);
    return true;
  });
  assert.equal(fs.existsSync(target), false);
  assertNoTempDirs();

  const output2 = resolveSafeNewOutputDir('evidence/' + outName + '-race');
  const target2 = track(output2.targetDir);
  fs.mkdirSync(target2, { mode: 0o700 });
  const marker = track(path.join(target2, 'keep.txt'));
  fs.writeFileSync(marker, 'keep');
  assert.throws(() => stageAndCommitOutput(output2, (tempDir) => {
    writeExclusive(tempDir, 'report.md', 'ok');
  }), /输出目录已存在/);
  assert.equal(fs.readFileSync(marker, 'utf8'), 'keep');
  assertNoTempDirs();
  cleanupAll();
});

test('W06 CLI 测试收口：自有临时路径全部清理、无暂存残留、evidence 根未被额外污染', () => {
  assert.deepEqual(fs.readdirSync(EVIDENCE_ROOT).filter((name) =>
    name.startsWith('w06-cli-' + process.pid + '-') || name.startsWith('w06-cli-input-') ||
    name === protectedNameSafe() || name.startsWith('.w06-tmp-')), []);
  assertNoTempDirs();
});

function protectedNameSafe() {
  return 'w05-long-w06-cli-never-' + process.pid;
}
