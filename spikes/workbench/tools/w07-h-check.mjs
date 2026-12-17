/*
 * W07 H 线 W 侧只读一致性核验：
 * 仅读取仓库已有栖光索引、动作路由与姿态预览公开元数据，不写文件、不读取真实素材/原始图片、
 * 不调用外部命令；属于 W 侧 H 资产检查，不冒充真人动态验收或整线验收。
 */
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..', '..');
const require = createRequire(import.meta.url);
const HEX64 = /^[0-9a-f]{64}$/;
const tests = [];

function perfMs(start) {
  return Math.max(0, Number((Number(process.hrtime.bigint() - start) / 1e6).toFixed(3)));
}

function check(id, name, fn) {
  const start = process.hrtime.bigint();
  let status = 'passed';
  try {
    fn();
  } catch (error) {
    status = 'failed';
  }
  tests.push({ id, name, status, durationMs: perfMs(start) });
}

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

function readJson(relativePath) {
  return JSON.parse(fs.readFileSync(path.join(ROOT, relativePath), 'utf8'));
}

function uniqueCount(values) {
  return new Set(values).size;
}

function loadPosePreview() {
  return require(path.join(ROOT, 'spikes', 'avatar', 'art-preview', 'pose-preview-core.js'));
}

function loadStudioReference() {
  return require(path.join(ROOT, 'spikes', 'avatar', 'art-preview', 'studio-reference.js'));
}

check('H-ASSET-01', '栖光工作装四姿势审查索引闭合', () => {
  const index = readJson('docs/art-direction/qiguang-work-closing-review-index.json');
  assert(index.schema_version === 1 && index.record_type === 'art_review_input_index', 'index schema');
  assert(index.runtime_manifest === false, 'index must not be runtime manifest');
  assert(Array.isArray(index.assets) && index.assets.length === 4, 'assets count');
  assert(index.counts && index.counts.semantic_assets === 4, 'semantic asset count');
  assert(uniqueCount(index.assets.map((item) => item.sha256)) === 4, 'unique sha count');
  assert(index.counts.unique_sha256 === 4, 'declared unique sha count');
  const ids = index.assets.map((item) => item.id).sort();
  assert(JSON.stringify(ids) === JSON.stringify(['work.WP01', 'work.WP03', 'work.WP04', 'work.WP05']), 'pose ids');
  index.assets.forEach((item) => {
    assert(HEX64.test(item.sha256), 'sha format');
    assert(typeof item.bytes === 'number' && item.bytes > 0, 'asset bytes');
    assert(typeof item.filename === 'string' && item.filename.indexOf('/') === -1 && item.filename.indexOf('\\') === -1, 'safe filename');
  });
  const groups = index.groups || [];
  const closing = groups.find((item) => item.id === 'work-closing');
  assert(!!closing && Array.isArray(closing.assets), 'closing group');
  assert(JSON.stringify(closing.assets.slice().sort()) === JSON.stringify(ids), 'group membership');
});

check('H-ASSET-02', '栖光放书 11 姿势来源索引闭合', () => {
  const index = readJson('docs/art-direction/qiguang-work-book-putdown-sources.json');
  assert(index.schema_version === 1, 'schema version');
  assert(index.kind === 'work-putdown-accepted-static-source-reference', 'kind');
  assert(index.source_reference_only === true && index.raw_bytes_in_public_repository === false, 'reference-only boundary');
  assert(Array.isArray(index.sources) && index.sources.length === 11 && index.source_count === 11, 'source count');
  const expectedOrder = ['WP03', 'WP06', 'WP07', 'WP08', 'WP09', 'WP10', 'WP11', 'WP12', 'WP13', 'WP14', 'W01'];
  assert(JSON.stringify(index.source_order) === JSON.stringify(expectedOrder), 'source order');
  assert(JSON.stringify(index.sources.map((item) => item.id)) === JSON.stringify(expectedOrder), 'sources sequence');
  assert(uniqueCount(index.sources.map((item) => item.sha256)) === 11, 'unique sha');
  index.sources.forEach((item) => {
    assert(HEX64.test(item.sha256), 'sha format');
    assert(typeof item.bytes === 'number' && item.bytes > 0, 'bytes');
    assert(item.accepted_canvas && item.accepted_canvas.width === 1086 && item.accepted_canvas.height === 1448, 'canvas');
    assert(typeof item.basename === 'string' && item.basename.indexOf('/') === -1 && item.basename.indexOf('\\') === -1, 'safe basename');
  });
});

check('H-ASSET-03', '动作路由与外观路线及姿态表一致', () => {
  const pose = loadPosePreview();
  const reference = loadStudioReference();
  const workClosing = reference && reference.workClosing;
  const workClosePutdown = reference && reference.workClosePutdown;
  assert(!!workClosing && !!workClosePutdown, 'studio reference profiles');
  const workPoseIds = Object.keys(pose.WORK_POSES || {});
  const putdownPoseIds = Object.keys(pose.WORK_PUTDOWN_POSES || {});
  assert(workPoseIds.length === 4 && putdownPoseIds.length === 11, 'pose table sizes');
  const closingRoutes = Object.keys(workClosing.provenance.semantic_routes || {}).sort();
  const expectedClosingRoutes = workPoseIds.map((id) => 'work/' + id).sort();
  assert(JSON.stringify(closingRoutes) === JSON.stringify(expectedClosingRoutes), 'work closing routes');
  assert(JSON.stringify(Object.keys(workClosing.assets || {}).sort()) === JSON.stringify(expectedClosingRoutes), 'work closing assets');
  const unionRoutes = Array.from(new Set(workPoseIds.concat(putdownPoseIds))).map((id) => 'work/' + id).sort();
  const putdownRoutes = Object.keys(workClosePutdown.provenance.semantic_routes || {}).sort();
  assert(JSON.stringify(putdownRoutes) === JSON.stringify(unionRoutes), 'combined routes');
  assert(JSON.stringify(Object.keys(workClosePutdown.assets || {}).sort()) === JSON.stringify(unionRoutes), 'combined assets');
  const closingSet = pose.REVIEW_SETS['work-closing'];
  const putdownSet = pose.REVIEW_SETS['work-putdown'];
  assert(!!closingSet && JSON.stringify(closingSet.poseIds) === JSON.stringify(workPoseIds), 'work-closing review set');
  assert(!!putdownSet && JSON.stringify(putdownSet.poseIds) === JSON.stringify(putdownPoseIds), 'work-putdown review set');
  assert(closingSet.poseIds.includes(closingSet.resetPose) && closingSet.poseIds.includes(closingSet.reducedEntryPose), 'closing review poses');
  assert(putdownSet.poseIds.includes(putdownSet.resetPose) && putdownSet.poseIds.includes(putdownSet.reducedEntryPose), 'putdown review poses');
});

check('H-ASSET-04', '合书与放书时序片段及 C03 审阅索引闭合', () => {
  const pose = loadPosePreview();
  const closeScript = pose.WORK_SCRIPTS && pose.WORK_SCRIPTS['work-close'];
  assert(!!closeScript && closeScript.totalMs === 1200 && Array.isArray(closeScript.segments), 'work-close timing');
  const closeSum = closeScript.segments.reduce((sum, item) => sum + item.durationMs, 0);
  assert(closeSum === closeScript.totalMs, 'work-close duration sum');
  assert(JSON.stringify(closeScript.segments.map((item) => item.pose)) === JSON.stringify(['WP01', 'WP04', 'WP05', 'WP03']), 'work-close sequence');
  assert(closeScript.resetPose === 'WP01' && closeScript.finalPose === 'WP03', 'work-close poses');
  const putdownScript = pose.WORK_PUTDOWN_SCRIPTS && pose.WORK_PUTDOWN_SCRIPTS['work-putdown'];
  assert(!!putdownScript && Array.isArray(putdownScript.segments) && putdownScript.totalMs > 0, 'work-putdown timing');
  const putdownSum = putdownScript.segments.reduce((sum, item) => sum + item.durationMs, 0);
  assert(putdownSum === putdownScript.totalMs, 'work-putdown duration sum');
  const c03 = readJson('docs/art-direction/qiguang-c03-review-index.json');
  assert(c03.schema_version === 1 && c03.record_type === 'art_review_input_index', 'c03 schema');
  assert(Array.isArray(c03.assets) && c03.assets.length === 51, 'c03 asset count');
  assert(c03.counts && c03.counts.semantic_assets === 51 && c03.counts.unique_sha256 === 50, 'c03 declared counts');
  assert(uniqueCount(c03.assets.map((item) => item.sha256)) === 50, 'c03 unique sha');
  c03.assets.forEach((item) => assert(HEX64.test(item.sha256), 'c03 sha'));
});

const allPassed = tests.every((item) => item.status === 'passed');
console.log(JSON.stringify({ format: 'w07-h-check/v1', tests }, null, 2));
process.exitCode = allPassed ? 0 : 1;
