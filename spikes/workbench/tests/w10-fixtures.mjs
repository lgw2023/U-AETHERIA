/*
 * W10 受控测试夹具：全部由运行时核心/参数生成，不保存任何真实证据、路径或大块固化哈希。
 * 仅供测试与本地合成场景使用，不执行真实项目检查或外部命令。
 */

export function rec(id, status, durationMs) {
  return { id, status, durationMs };
}

export function defaultTests(overrides = {}) {
  const base = {
    A: [
      rec('A-REF-01', 'passed', 10), rec('A-REF-02', 'passed', 20),
      rec('A-REF-03', 'passed', 30), rec('A-REF-04', 'passed', 40),
      rec('A-REF-05', 'passed', 50)
    ],
    R: [rec('R-REF-01', 'passed', 8)],
    H: [rec('H-REF-01', 'passed', 5)],
    iOS: [rec('IOS-REF-01', 'passed', 6)]
  };
  for (const [line, value] of Object.entries(overrides)) base[line] = value;
  return base;
}

export function realLine(core, line, records, opts = {}) {
  const spec = core.W07_BUILTIN_SPECS[line] || {};
  const startedAt = opts.startedAt || '2026-12-20T01:00:00.000Z';
  const endedAt = opts.endedAt || '2026-12-20T01:00:01.000Z';
  const failed = records.some((r) => r.status === 'failed');
  const status = opts.status || (failed ? 'failed' : 'passed');
  const resourceAvailable = opts.resourceAvailable !== false;
  return {
    line,
    sourceType: opts.sourceType || 'redacted-local',
    targetId: opts.targetId || spec.targetId,
    targetLabel: line + ' 受控测试线',
    targetKind: spec.targetKind || 'existing-suite',
    status,
    cause: opts.cause || 'none',
    profile: opts.profile === undefined ? spec.profile : opts.profile,
    startedAt,
    endedAt,
    durationMs: 100,
    exitCode: status === 'failed' ? 1 : (status === 'incomplete' ? null : 0),
    version: { adapterVersion: '1.0', targetVersion: opts.targetVersion || 'target-v1', targetHash: core.w08Sha256('w10-target-hash-' + line) },
    testRecords: records,
    resource: resourceAvailable ? {
      available: true,
      scope: opts.resourceScope || 'target-command-process-tree',
      method: 'w07-target-rusage-summary',
      rssUnit: opts.rssUnit || 'MB',
      cpuBasis: opts.cpuBasis || 'logical-cpu-capacity-share',
      logicalCpus: opts.logicalCpus === undefined ? 4 : opts.logicalCpus,
      summary: opts.resourceSummary || { cpuAvgPct: 10, memoryPeakMB: 80, cpuTimeMs: 20 },
      samples: [{ at: endedAt, cpuPct: 10, memoryMB: 80 }],
      reason: null
    } : {
      available: false, scope: null, method: null, rssUnit: null, cpuBasis: null,
      logicalCpus: null, summary: null, samples: [], reason: 'resource-unavailable'
    },
    gaps: [{ code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }]
  };
}

export function unavailableLine(line, targetId) {
  return {
    line, sourceType: 'unavailable', targetId,
    targetLabel: line + ' 未接入实际生产者', targetKind: 'unavailable',
    status: 'not-run', cause: 'not-integrated', profile: null,
    startedAt: '2026-12-20T01:00:00.000Z', endedAt: '2026-12-20T01:00:00.000Z',
    durationMs: 0, exitCode: null,
    version: { adapterVersion: '1.0', targetVersion: 'unavailable', targetHash: null },
    testRecords: [],
    resource: { available: false, scope: null, method: null, rssUnit: null, cpuBasis: null, logicalCpus: null, summary: null, samples: [], reason: '未运行' },
    gaps: [{ code: 'not-integrated', text: '未接入' }, { code: 'resource-unavailable', text: '未采集资源' }]
  };
}

export function makeReceipt(core, roundId, generatedAt, testMap = defaultTests(), opts = {}) {
  const ms = Date.parse(generatedAt);
  const startedAt = opts.startedAt || new Date(ms - 2000).toISOString();
  const endedAt = opts.endedAt || new Date(ms - 1000).toISOString();
  const lines = [];
  for (const line of ['A', 'R', 'H', 'iOS']) {
    if (opts.omitLines && opts.omitLines.includes(line)) continue;
    const tests = (testMap && testMap[line]) ? testMap[line] : defaultTests()[line];
    const lineOpts = Object.assign({ startedAt, endedAt }, (opts.lineOpts && opts.lineOpts[line]) || {});
    if (opts.targetVersions && opts.targetVersions[line]) lineOpts.targetVersion = opts.targetVersions[line];
    lines.push(realLine(core, line, tests, lineOpts));
  }
  lines.push(unavailableLine('V', 'V-NO-PRODUCER'));
  lines.push(unavailableLine('T', 'T-NO-PRODUCER'));
  lines.push(unavailableLine('D', 'D-NO-PRODUCER'));
  lines.push(unavailableLine('W', 'W-WORKBENCH-OBS'));
  const built = core.w07BuildReceipt({ kind: 'unified-real', roundId, title: 'W10 受控巡检回执', generatedAt, lines });
  if (!built.ok) throw new Error(JSON.stringify(built.errors || []));
  return built.receipt;
}

export function versionFor(core, targetSha, dirty = false) {
  return core.w09VersionFromGit(targetSha, dirty, '2026-12-20T00:00:00.000Z');
}

export function applyReceipt(core, state, receipt, opts = {}) {
  const meta = {
    kind: opts.kind || 'initial',
    parentRoundKey: opts.parentRoundKey || null,
    version: opts.version || versionFor(core, opts.targetSha),
    executed: opts.executed === undefined ? true : opts.executed
  };
  if (opts.crossCommitBaselineSha) meta.crossCommitBaselineSha = opts.crossCommitBaselineSha;
  const res = core.w09ApplyReceipt(state, receipt, meta);
  if (!res.ok) throw new Error(JSON.stringify(res.errors || res));
  return res;
}

export function buildW09State(core, options = {}) {
  const targetSha = options.targetSha || core.w08Sha256('w10-target-a').slice(0, 40);
  const startMs = options.startMs || Date.parse('2026-12-20T01:00:00.000Z');
  const version = options.version || versionFor(core, targetSha, false);
  const baselineRuns = options.baselineRuns === undefined ? 3 : options.baselineRuns;
  let state = options.initialState || null;
  const roundKeys = {};
  for (let i = 0; i < baselineRuns; i += 1) {
    const at = new Date(startMs + i * 3600 * 1000).toISOString();
    const receipt = makeReceipt(core, (options.prefix || 'w10-base') + '-' + i, at, options.baselineTests || defaultTests(), {});
    const res = applyReceipt(core, state, receipt, { targetSha, version });
    state = res.state;
    roundKeys['base' + i] = res.roundKey;
  }
  if (options.targetTests !== undefined || options.includeTarget !== false) {
    const at = options.targetAt || new Date(startMs + baselineRuns * 3600 * 1000).toISOString();
    const targetReceipt = makeReceipt(core, (options.prefix || 'w10') + '-target', at, options.targetTests || defaultTests(), options.targetReceiptOpts || {});
    const res = applyReceipt(core, state, targetReceipt, { targetSha, version, crossCommitBaselineSha: options.crossCommitBaselineSha || null });
    state = res.state;
    roundKeys.target = res.roundKey;
  }
  const day = options.day || new Date(startMs).toISOString().slice(0, 10);
  const built = core.w09BuildDailyReport(state, day);
  if (!built.ok) throw new Error(JSON.stringify(built.errors || built));
  return { state, report: built.report, roundKeys, targetSha, version, day };
}

export function makeLocalSummary(core, options = {}) {
  const targetSha = options.targetSha || core.w08Sha256('w10-target-a').slice(0, 40);
  const suites = options.suites || core.W08_SUITE_NAMES.slice();
  const results = {};
  for (const suite of suites) results[suite] = 0;
  if (options.results) Object.assign(results, options.results);
  const scriptSha256 = {};
  const scriptTargets = options.scriptSuites || suites;
  for (const suite of scriptTargets) scriptSha256[suite] = core.w08Sha256('w10-script-' + suite + '-v1');
  if (options.omitScripts) for (const suite of options.omitScripts) delete scriptSha256[suite];
  const startedAt = options.startedAt || '2026-12-21T08:00:00.000Z';
  const finishedAt = options.finishedAt || '2026-12-21T08:10:00.000Z';
  const head = options.head || targetSha;
  const finalHead = options.finalHead || targetSha;
  const dirty = options.dirty === true;
  const finalDirty = options.finalDirty === undefined ? dirty : options.finalDirty;
  const summary = {
    checkout: { head, dirty },
    final_checkout: { head: finalHead, dirty: finalDirty },
    platform: options.platform || 'Darwin 24.0',
    python: options.python || '3.12.4',
    started_at: startedAt,
    finished_at: finishedAt,
    suites,
    results,
    script_sha256: scriptSha256,
    clean_commit: options.cleanCommit === undefined ? (!dirty && !finalDirty && head === finalHead) : options.cleanCommit
  };
  if (options.syntheticDemo) summary.w08_synthetic_demo = true;
  return summary;
}

export function makeWaivers(core, declarations) {
  return { format: core.W10_WAIVERS_FORMAT, formatVersion: core.W10_WAIVERS_VERSION, declarations };
}

export function evaluateRaw(core, raw) {
  const res = core.w10EvaluateFromRawInputs(raw);
  if (!res.ok) throw new Error(JSON.stringify(res.errors || res));
  return res.report;
}
