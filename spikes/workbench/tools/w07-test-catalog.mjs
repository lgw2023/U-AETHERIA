/*
 * W07 内置目标测试身份目录（本地白名单映射）：
 * 真实用例名只保存在该受控目录中，用于将采集到的结构化用例名映射为稳定脱敏 ID；
 * 回执、报告与页面不输出真实用例名或原始路径。每个 ID 可在本文件与对应受控检查文件中定位。
 */
import { createHash } from 'node:crypto';

export const W07_BUILTIN_TARGET_SPECS = Object.freeze({
  A: Object.freeze({
    targetId: 'A-REFERENCE-CORE', profile: 'a-reference-core', targetKind: 'existing-suite',
    targetLabel: 'A 参考核心不变量套件', location: 'spikes/reference-core/test_reference_core.py'
  }),
  R: Object.freeze({
    targetId: 'R-ART-PREVIEW-CORE', profile: 'r-art-preview-core', targetKind: 'existing-suite',
    targetLabel: 'R 素材预览核心逻辑套件', location: 'spikes/avatar/art-preview/tests/core.test.cjs'
  }),
  H: Object.freeze({
    targetId: 'H-QIGUANG-ASSET', profile: 'h-qiguang-asset-check', targetKind: 'w-side-asset-check',
    targetLabel: 'H 栖光索引与动作路由一致性（W 侧只读检查）', location: 'spikes/workbench/tools/w07-h-check.mjs'
  }),
  iOS: Object.freeze({
    targetId: 'IOS-RENDER-HOST-LOGIC', profile: 'ios-render-host', targetKind: 'existing-suite',
    targetLabel: 'iOS 渲染宿主逻辑套件（非设备）', location: 'clients/ios/renderer/tests/host.test.cjs'
  })
});

const PYTHON_A_NAMES = [
  'test_reference_core.ReferenceCoreInvariantTests.test_auto_persona_evolution_requires_evidence',
  'test_reference_core.ReferenceCoreInvariantTests.test_consent_revocation_blocks_following_use',
  'test_reference_core.ReferenceCoreInvariantTests.test_goal_is_proposed_until_explicitly_accepted',
  'test_reference_core.ReferenceCoreInvariantTests.test_memory_context_isolated_between_characters',
  'test_reference_core.ReferenceCoreInvariantTests.test_memory_correction_is_versioned_and_forget_removes_context',
  'test_reference_core.ReferenceCoreInvariantTests.test_memory_rejects_cross_owner_actor',
  'test_reference_core.ReferenceCoreInvariantTests.test_permission_version_rejects_late_observation',
  'test_reference_core.ReferenceCoreInvariantTests.test_persona_core_field_is_not_auto_mutable',
  'test_reference_core.ReferenceCoreInvariantTests.test_persona_lock_and_stale_candidate_are_rejected',
  'test_reference_core.ReferenceCoreInvariantTests.test_relationship_event_is_idempotent',
  'test_reference_core.ReferenceCoreInvariantTests.test_relationship_value_does_not_grant_consent'
];

const NODE_R_NAMES = [
  'motion requires an explicit request and respects each independent suspension',
  'one explicit stop remains stopped through all suspension combinations',
  'the eight documented expressions select distinct 4 by 2 cells without changing scale',
  'single images and non-portrait cells fit inside the canvas without stretching',
  'ambiguous layouts and invalid image dimensions fail before any cropping',
  'file selection accepts only supported image types within the import budget'
];

const NODE_IOS_NAMES = [
  'native generation and modes are exact, bounded and unambiguous',
  'synthetic adapter first frame is confirmed once and carries native identity',
  'static mode shows a nonempty first frame without scheduling animation',
  'load and empty-frame faults never emit a first-frame receipt',
  'disposing an in-flight load rejects its late work and emits no receipt',
  'old document cannot publish after a newer generation has shown',
  'hiding or pagehide disposes resources and never resumes the old document',
  'detached stage cannot confirm a first frame',
  'portrait uses decoded image, reports its own source, and clears it on disposal',
  'missing portrait and absent Cubism runtime degrade without synthetic substitution',
  'real PixiAdapter releases a pending application immediately and destroys a late model',
  'real PixiAdapter cleans a rejected loader and tolerates rejection after cancellation',
  'real PixiAdapter normal animated and static preparation still confirms and disposes once',
  'real PixiAdapter also releases a loaded model if preparation fails before attachment'
];

const H_NAMES = [
  '栖光工作装四姿势审查索引闭合',
  '栖光放书 11 姿势来源索引闭合',
  '动作路由与外观路线及姿态表一致',
  '合书与放书时序片段及 C03 审阅索引闭合'
];

function hashName(name) {
  return createHash('sha256').update(name, 'utf8').digest('hex');
}

function buildCatalog(definitions, prefix, location, mode) {
  const list = definitions.map((item, index) => {
    const canonicalName = typeof item === 'string' ? item : item.name;
    const id = typeof item === 'string' ? prefix + '-' + String(index + 1).padStart(2, '0') : item.id;
    return {
      id,
      nameHash: mode === 'hash' ? hashName(canonicalName) : null,
      canonicalName,
      location,
      ordinal: index + 1
    };
  });
  const byHash = Object.create(null);
  const byId = Object.create(null);
  list.forEach((item) => {
    if (item.nameHash) byHash[item.nameHash] = item;
    byId[item.id] = item;
  });
  return { list, byHash, byId };
}

export const W07_TEST_CATALOG = Object.freeze({
  'a-reference-core': buildCatalog(PYTHON_A_NAMES, 'A-REF', W07_BUILTIN_TARGET_SPECS.A.location, 'hash'),
  'r-art-preview-core': buildCatalog(NODE_R_NAMES, 'R-ART', W07_BUILTIN_TARGET_SPECS.R.location, 'hash'),
  'h-qiguang-asset-check': buildCatalog(
    H_NAMES.map((name, index) => ({ id: 'H-ASSET-' + String(index + 1).padStart(2, '0'), name })),
    'H-ASSET', W07_BUILTIN_TARGET_SPECS.H.location, 'id'
  ),
  'ios-render-host': buildCatalog(NODE_IOS_NAMES, 'IOS-HOST', W07_BUILTIN_TARGET_SPECS.iOS.location, 'hash')
});

export function w07CatalogFor(profileId) {
  return W07_TEST_CATALOG[profileId] || null;
}

export function w07MapCanonicalTest(profileId, canonicalName) {
  const catalog = w07CatalogFor(profileId);
  if (!catalog || typeof canonicalName !== 'string') return null;
  return catalog.byHash[hashName(canonicalName)] || null;
}

export function w07MapNameHash(profileId, nameHash) {
  const catalog = w07CatalogFor(profileId);
  if (!catalog || typeof nameHash !== 'string') return null;
  return catalog.byHash[nameHash] || null;
}
