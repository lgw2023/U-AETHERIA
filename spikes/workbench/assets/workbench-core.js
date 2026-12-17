/*
 * W01 开发者工作台核心逻辑（无 DOM、无网络、无动态代码）。
 * 浏览器与单元测试共用；导入数据仅在本文件校验后返回全新对象。
 */
(function (root) {
  'use strict';

  var SCHEMA_VERSION = '1.0';
  var MAX_FILE_BYTES = 1048576;
  var MAX_ERRORS_STORED = 8;

  var LIMITS = Object.freeze({
    tasks: 60,
    testsPerTask: 30,
    failuresPerTask: 12,
    tagsPerTask: 6,
    logs: 240,
    resourceSamples: 96,
    idLength: 40,
    title: 100,
    summary: 240,
    tag: 24,
    testName: 120,
    testSummary: 200,
    failureLocation: 160,
    failureReason: 200,
    logMessage: 300,
    logLocation: 160,
    metaTitle: 80,
    metaNote: 240
  });

  var RAW_LINES = Object.freeze(['A', 'R', 'H', 'iOS', 'E', 'M', 'P', 'B', 'V', 'T', 'D', 'W']);
  var LINES = Object.freeze(['A', 'R', 'H', 'iOS', 'V', 'T', 'D']);
  var LINE_ALIASES = Object.freeze({ E: 'A', M: 'A', P: 'A', B: 'A' });
  var TASK_STATUSES = Object.freeze(['queued', 'running', 'passed', 'failed', 'blocked']);
  var TEST_STATUSES = Object.freeze(['passed', 'failed', 'running', 'skipped']);
  var LOG_LEVELS = Object.freeze(['error', 'warn', 'info', 'debug']);
  var SOURCES = Object.freeze(['synthetic', 'redacted-local']);
  var COLLECTION_SCOPES = Object.freeze(['target-test-process']);
  var COLLECTION_CPU_BASES = Object.freeze(['logical-cpu-capacity-share']);
  var COLLECTION_RSS_UNITS = Object.freeze(['MB']);
  var COLLECTION_TARGET_SOURCES = Object.freeze({
    'W-UNIT': 'redacted-local',
    'W-FIXTURE': 'synthetic',
    'W-SLOW': 'synthetic'
  });
  var MONITOR_TOOLS = Object.freeze(['w05-monitor']);
  var MONITOR_TARGETS = Object.freeze(['W-MONITOR']);
  var MONITOR_SCOPES = Object.freeze(['target-process']);
  var MONITOR_CPU_BASES = Object.freeze(['logical-cpu-capacity-share']);
  var MONITOR_RSS_UNITS = Object.freeze(['MB']);
  var MONITOR_STATUSES = Object.freeze(['completed', 'limit-reached', 'stopped', 'window-closed', 'interrupted', 'failed']);
  var MONITOR_THRESHOLD_KEYS = ['cpuPct', 'memoryMB'];
  var MONITOR_SHA256_RE = /^[a-f0-9]{64}$/;
  var DIAGNOSIS_WINDOW_OPTIONS = Object.freeze([5, 10, 15, 30]);
  var DEFAULT_DIAGNOSIS_WINDOW = 5;
  var DIAGNOSIS_LOG_SCOPES = Object.freeze(['filtered', 'task', 'global']);
  var MAX_COMPARE_RUNS = 6;
  var MAX_COMPARE_TOTAL_BYTES = 4 * 1024 * 1024;
  var COMPARE_CATEGORIES = Object.freeze([
    'new_failed', 'persistent_failed', 'recovered', 'slower', 'unchanged', 'added', 'missing', 'non_comparable'
  ]);
  var COMPARE_CATEGORY_LABELS = Object.freeze({
    new_failed: '新增失败',
    persistent_failed: '持续失败',
    recovered: '恢复',
    slower: '明显变慢',
    unchanged: '无显著变化',
    added: '新增',
    missing: '缺失',
    non_comparable: '不可比较'
  });
  var COMPARE_CATEGORY_ORDER = Object.freeze([
    'new_failed', 'slower', 'persistent_failed', 'recovered', 'non_comparable', 'added', 'missing', 'unchanged'
  ]);
  var DEFAULT_COMPARE_RULES = Object.freeze({
    durationSlowerPct: 20,
    durationSlowerAbsMs: 50,
    cpuAvgDeltaPp: 8,
    cpuPeakDeltaPp: 10,
    memoryPeakPct: 15
  });
  var COMPARE_RULE_LIMITS = Object.freeze({
    durationSlowerPct: { min: 0, max: 1000 },
    durationSlowerAbsMs: { min: 0, max: 3600000 },
    cpuAvgDeltaPp: { min: 0, max: 100 },
    cpuPeakDeltaPp: { min: 0, max: 100 },
    memoryPeakPct: { min: 0, max: 1000 }
  });
  var NUMERIC_REL_TOLERANCE = 1e-12;
  var TEST_STATUS_LABELS = Object.freeze({
    passed: '通过',
    failed: '失败',
    running: '运行中',
    skipped: '跳过'
  });
  var TIMEZONE_RE = /^[A-Za-z0-9_+\-/]{1,64}$/;
  var ISO_TIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?(?:Z|[+-]\d{2}:\d{2})$/;
  var ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]+$/;
  var W07_FORMAT = 'u-aetheria-w07-observability-receipt';
  var W07_COMPARISON_FORMAT = 'u-aetheria-w07-observability-comparison';
  var W07_VERSION = '1.0';
  var W07_LINES = Object.freeze(['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W']);
  var W07_PRIMARY_LINES = Object.freeze(['A', 'R', 'H', 'iOS']);
  var W07_AUX_LINES = Object.freeze(['V', 'T', 'D', 'W']);
  var W07_LINE_LABELS = Object.freeze({
    A: 'A', R: 'R', H: 'H', iOS: 'iOS', V: 'V', T: 'T', D: 'D', W: 'W'
  });
  var W07_LINE_ID_PREFIX = Object.freeze({
    A: 'A-', R: 'R-', H: 'H-', iOS: 'IOS-', V: 'V-', T: 'T-', D: 'D-', W: 'W-'
  });
  var W07_BUILTIN_SPECS = Object.freeze({
    A: Object.freeze({ targetId: 'A-REFERENCE-CORE', profile: 'a-reference-core', targetKind: 'existing-suite' }),
    R: Object.freeze({ targetId: 'R-ART-PREVIEW-CORE', profile: 'r-art-preview-core', targetKind: 'existing-suite' }),
    H: Object.freeze({ targetId: 'H-QIGUANG-ASSET', profile: 'h-qiguang-asset-check', targetKind: 'w-side-asset-check' }),
    iOS: Object.freeze({ targetId: 'IOS-RENDER-HOST-LOGIC', profile: 'ios-render-host', targetKind: 'existing-suite' })
  });
  var W07_ATTRIBUTION_LABELS = Object.freeze({
    'built-in-adapter': '内置目标检查（本地脱敏）',
    'external-protocol': '外部脱敏协议（非内置采集）',
    'synthetic-protocol': '合成协议示例（非实测）',
    unavailable: '不可用 / 未运行'
  });
  var W07_SOURCE_TYPES = Object.freeze(['redacted-local', 'synthetic', 'unavailable']);
  var W07_STATUSES = Object.freeze(['passed', 'failed', 'skipped', 'no-tests', 'incomplete', 'not-run']);
  var W07_CAUSES = Object.freeze([
    'none', 'target-missing', 'timeout', 'interrupted', 'exit-abnormal', 'output-incomplete', 'no-tests', 'not-integrated'
  ]);
  var W07_TARGET_KINDS = Object.freeze(['existing-suite', 'w-side-asset-check', 'protocol-synthetic', 'unavailable']);
  var W07_STATUS_LABELS = Object.freeze({
    passed: '通过', failed: '失败', skipped: '跳过', 'no-tests': '无测试', incomplete: '不完整', 'not-run': '未运行'
  });
  var W07_SOURCE_LABELS = Object.freeze({
    'redacted-local': '真实运行（本地脱敏）',
    synthetic: '合成协议示例（非实测）',
    unavailable: '不可用 / 未运行'
  });
  var W07_CAUSE_LABELS = Object.freeze({
    none: '正常完成',
    'target-missing': '目标缺失',
    timeout: '运行超时',
    interrupted: '运行中断',
    'exit-abnormal': '退出异常',
    'output-incomplete': '输出不完整',
    'no-tests': '无测试',
    'not-integrated': '无实际生产者接入'
  });
  var W07_GAP_LABELS = Object.freeze({
    'not-integrated': '无实际生产者接入，仅提供显式协议与合成示例',
    'w-self': 'W 线为适配器与观测层自身，不作为被验收工程线',
    'missing-line': '回执未包含该线，按未运行展示',
    'target-missing': '目标文件或命令缺失，未执行',
    'resource-unavailable': '未采集到目标资源信息，明确不可用（不以 0 或外壳进程代替）',
    'scope-limited': '仅代表该目标小套件，不代表全项目或整线验收',
    'synthetic-protocol': '合成协议示例，非真实测试结果',
    'per-test-fallback': '输出未提供逐项状态，仅按汇总计数对齐',
    'timing-unavailable': '该套件未输出逐项耗时，仅记录整行真实耗时',
    'output-incomplete': '输出不完整或无法解析，未按通过处理',
    'exit-abnormal': '退出异常，未按通过处理',
    'timeout': '运行超时，已终止并清理',
    'interrupted': '运行中断，未完成判定',
    'w-side-asset-check': 'W 侧 H 资产只读一致性核验，不等同真人动态验收或整线验收',
    'failure-records-truncated': '失败数超过每任务 12 条定位上限，仅保留前 12 条失败记录；其余失败测试仍计入失败计数，不伪造或吞掉异常',
    'test-set-mismatch': '实际测试身份或数量与受控目录不一致，未按通过处理',
    'unknown-test': '发现未映射的测试身份，未按通过处理',
    'duplicate-test': '发现重复测试身份，未按通过处理',
    'missing-per-test': '仅有汇总或缺少逐项身份与耗时，未按通过处理',
    'summary-mismatch': '汇总计数与逐项结果不一致，未按通过处理',
    'cancelled-tests': '报告包含取消或未完成用例，未按通过处理',
    'failure-unmapped': '存在无法映射到稳定身份的失败用例，未按通过处理'
  });
  var W07_META_KEYS = ['format', 'formatVersion', 'kind', 'roundId', 'adapter', 'adapterVersion', 'lines'];
  var W07_LINE_KEYS = [
    'line', 'sourceLine', 'sourceType', 'targetId', 'targetLabel', 'targetKind', 'status', 'cause', 'profile',
    'startedAt', 'endedAt', 'durationMs', 'exitCode', 'version', 'tests', 'resource', 'gaps'
  ];
  var W07_VERSION_KEYS = ['adapterVersion', 'targetVersion', 'targetHash'];
  var W07_TEST_COUNT_KEYS = ['total', 'passed', 'failed', 'skipped'];
  var W07_RESOURCE_KEYS = ['available', 'scope', 'method', 'rssUnit', 'cpuBasis', 'logicalCpus', 'summary', 'samples', 'reason'];
  var W07_RESOURCE_SUMMARY_KEYS = ['cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs'];
  var W07_SAMPLE_KEYS = ['at', 'cpuPct', 'memoryMB'];
  var W07_GAP_KEYS = ['code', 'text'];
  var W07_SAFE_LABEL_RE = /^[^<>\\/\u0000-\u001f\u007f]+$/;

  var ROOT_KEYS = ['schemaVersion', 'meta', 'tasks', 'logs', 'resources'];
  var META_KEYS = ['title', 'source', 'generatedAt', 'timezone', 'note'];
  var META_KEYS_OPTIONAL = ['collection', 'monitor', 'w07'];
  var COLLECTION_KEYS = [
    'line', 'tool', 'target', 'scope', 'cpuBasis', 'rssUnit',
    'logicalCpus', 'sampleIntervalMs', 'timeoutMs'
  ];
  var MONITOR_KEYS = [
    'line', 'tool', 'target', 'scope', 'cpuBasis', 'rssUnit',
    'logicalCpus', 'intervalMs', 'startedAt', 'endedAt', 'durationMs',
    'status', 'complete', 'thresholds', 'sampleCount', 'snapshotSampleCount',
    'downsampled', 'downsamplePolicy', 'anomalyCount', 'pauseCount', 'rawSamplesSha256'
  ];
  var TASK_KEYS = ['id', 'line', 'title', 'status', 'updatedAt', 'summary', 'tags', 'tests', 'failures'];
  var TEST_KEYS = ['id', 'name', 'status', 'durationMs', 'summary'];
  var FAILURE_KEYS = ['id', 'testId', 'logId', 'location', 'reason'];
  var LOG_KEYS = ['id', 'taskId', 'testId', 'at', 'level', 'message', 'location'];
  var SAMPLE_KEYS = ['at', 'cpuPct', 'memoryMB'];

  function hasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function isPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function includes(list, value) {
    return list.indexOf(value) !== -1;
  }

  function truncate(value, max) {
    var text = String(value);
    return text.length > max ? text.slice(0, max) + '…' : text;
  }

  function normalizeLine(line) {
    if (typeof line !== 'string') return null;
    if (includes(LINES, line)) return line;
    if (line === 'W') return 'W';
    if (hasOwn(LINE_ALIASES, line)) return LINE_ALIASES[line];
    return null;
  }

  function isAliasLine(line) {
    return typeof line === 'string' && hasOwn(LINE_ALIASES, line);
  }

  function createCollector() {
    var errors = [];
    var count = 0;
    return {
      add: function (path, message) {
        count += 1;
        if (errors.length < MAX_ERRORS_STORED) {
          errors.push({ path: path, message: message });
        }
      },
      hasErrors: function () {
        return count > 0;
      },
      count: function () {
        return count;
      },
      errors: function () {
        return errors;
      }
    };
  }

  function fail(errors, errorCount) {
    return { ok: false, errors: errors, errorCount: errorCount };
  }

  function pathKey(key) {
    return String(key).replace(/[^A-Za-z0-9_-]/g, '?').slice(0, 32);
  }

  function checkKeys(obj, allowedKeys, path, collector, optionalKeys) {
    var optional = optionalKeys || [];
    var i;
    for (i = 0; i < allowedKeys.length; i += 1) {
      if (!hasOwn(obj, allowedKeys[i]) && !includes(optional, allowedKeys[i])) {
        collector.add(path + '.' + allowedKeys[i], '缺少必填字段。');
      }
    }
    var keys = Object.keys(obj);
    for (i = 0; i < keys.length; i += 1) {
      if (!includes(allowedKeys, keys[i])) {
        collector.add(path + '.' + pathKey(keys[i]), '包含未定义字段 "' + truncate(keys[i], 32) + '"。');
      }
    }
  }

  function checkText(value, path, min, max, collector) {
    if (typeof value !== 'string') {
      collector.add(path, '必须是字符串。');
      return false;
    }
    if (value.length > max) {
      collector.add(path, '长度超过上限 ' + max + ' 个字符。');
      return false;
    }
    if (value.length < min || value.trim().length < min) {
      collector.add(path, '不能为空，且长度需在 ' + min + ' 至 ' + max + ' 个字符之间。');
      return false;
    }
    return true;
  }

  function checkId(value, path, collector) {
    if (!checkText(value, path, 2, LIMITS.idLength, collector)) return false;
    if (!ID_RE.test(value)) {
      collector.add(path, 'ID 只能包含字母、数字、点、下划线和连字符，且以字母或数字开头。');
      return false;
    }
    return true;
  }

  function checkIsoTime(value, path, collector) {
    if (typeof value !== 'string' || value.length > 40 || !ISO_TIME_RE.test(value) || !Number.isFinite(Date.parse(value))) {
      collector.add(path, '必须是带时区的 ISO 8601 时间，例如 2026-12-16T06:50:00Z。');
      return false;
    }
    return true;
  }

  function checkNumber(value, path, min, max, collector) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < min || value > max) {
      collector.add(path, '必须是 ' + min + ' 至 ' + max + ' 之间的有限数字。');
      return false;
    }
    return true;
  }

  // 时区校验需要构造 Intl.DateTimeFormat；重复校验固定数据集时该构造开销昂贵且会
  // 造成原生内存持续增长。这里只缓存布尔校验结果，并以固定上限 FIFO 淘汰，
  // 保证任意输入不会让缓存无限增长；校验语义与原实现完全一致。
  var TIMEZONE_VALIDATION_CACHE_LIMIT = 32;
  var timezoneValidationCache = new Map();

  function isValidTimeZone(value) {
    if (typeof value !== 'string' || value.length < 1 || value.length > 64 || !TIMEZONE_RE.test(value)) return false;
    if (timezoneValidationCache.has(value)) return timezoneValidationCache.get(value);
    var valid = false;
    try {
      new Intl.DateTimeFormat('zh-CN', { timeZone: value }).format(new Date(0));
      valid = true;
    } catch (error) {
      valid = false;
    }
    if (timezoneValidationCache.size >= TIMEZONE_VALIDATION_CACHE_LIMIT) {
      var oldestKey = timezoneValidationCache.keys().next().value;
      timezoneValidationCache.delete(oldestKey);
    }
    timezoneValidationCache.set(value, valid);
    return valid;
  }

  function validateMeta(raw, collector) {
    if (!isPlainObject(raw)) {
      collector.add('$.meta', '必须是对象。');
      return null;
    }
    checkKeys(raw, META_KEYS.concat(META_KEYS_OPTIONAL), '$.meta', collector, META_KEYS_OPTIONAL);
    var ok = true;
    var copy = {};
    var collection = null;
    var monitor = null;
    if (checkText(raw.title, '$.meta.title', 1, LIMITS.metaTitle, collector)) {
      copy.title = raw.title;
    } else {
      ok = false;
    }
    if (typeof raw.source === 'string' && includes(SOURCES, raw.source)) {
      copy.source = raw.source;
    } else {
      collector.add('$.meta.source', '必须是 "synthetic" 或 "redacted-local"。');
      ok = false;
    }
    if (checkIsoTime(raw.generatedAt, '$.meta.generatedAt', collector)) {
      copy.generatedAt = raw.generatedAt;
    } else {
      ok = false;
    }
    if (isValidTimeZone(raw.timezone)) {
      copy.timezone = raw.timezone;
    } else {
      collector.add('$.meta.timezone', '必须是有效的 IANA 时区名，例如 Asia/Shanghai。');
      ok = false;
    }
    if (checkText(raw.note, '$.meta.note', 1, LIMITS.metaNote, collector)) {
      copy.note = raw.note;
    } else {
      ok = false;
    }
    if (hasOwn(raw, 'collection')) {
      collection = validateCollection(raw.collection, collector);
      if (!collection) ok = false;
      else copy.collection = collection;
    }
    if (hasOwn(raw, 'monitor')) {
      monitor = validateMonitor(raw.monitor, collector);
      if (!monitor) ok = false;
      else copy.monitor = monitor;
    }
    if (hasOwn(raw, 'w07')) {
      var w07 = validateW07Meta(raw.w07, copy.source || null, collector);
      if (!w07) ok = false;
      else copy.w07 = w07;
    }
    return ok ? copy : null;
  }

  function validateMonitor(raw, collector) {
    if (!isPlainObject(raw)) {
      collector.add('$.meta.monitor', '必须是对象。');
      return null;
    }
    var path = '$.meta.monitor';
    checkKeys(raw, MONITOR_KEYS, path, collector);
    var ok = true;
    var copy = {};
    if (raw.line === 'W') copy.line = 'W';
    else { collector.add(path + '.line', '必须是 "W"。'); ok = false; }
    if (typeof raw.tool === 'string' && includes(MONITOR_TOOLS, raw.tool)) copy.tool = raw.tool;
    else { collector.add(path + '.tool', '必须是 "w05-monitor"。'); ok = false; }
    if (typeof raw.target === 'string' && includes(MONITOR_TARGETS, raw.target)) copy.target = raw.target;
    else { collector.add(path + '.target', '必须是白名单 W05 监控目标 "W-MONITOR"。'); ok = false; }
    if (typeof raw.scope === 'string' && includes(MONITOR_SCOPES, raw.scope)) copy.scope = raw.scope;
    else { collector.add(path + '.scope', '必须是 "target-process"。'); ok = false; }
    if (typeof raw.cpuBasis === 'string' && includes(MONITOR_CPU_BASES, raw.cpuBasis)) copy.cpuBasis = raw.cpuBasis;
    else { collector.add(path + '.cpuBasis', '必须是 "logical-cpu-capacity-share"。'); ok = false; }
    if (typeof raw.rssUnit === 'string' && includes(MONITOR_RSS_UNITS, raw.rssUnit)) copy.rssUnit = raw.rssUnit;
    else { collector.add(path + '.rssUnit', '必须是 "MB"。'); ok = false; }
    if (typeof raw.logicalCpus === 'number' && Number.isInteger(raw.logicalCpus) && raw.logicalCpus >= 1 && raw.logicalCpus <= 1024) {
      copy.logicalCpus = raw.logicalCpus;
    } else { collector.add(path + '.logicalCpus', '必须是 1 至 1024 的整数。'); ok = false; }
    if (checkNumber(raw.intervalMs, path + '.intervalMs', 100, 60000, collector)) copy.intervalMs = raw.intervalMs;
    else ok = false;
    var startedOk = checkIsoTime(raw.startedAt, path + '.startedAt', collector);
    var endedOk = checkIsoTime(raw.endedAt, path + '.endedAt', collector);
    if (startedOk) copy.startedAt = raw.startedAt;
    else ok = false;
    if (endedOk) copy.endedAt = raw.endedAt;
    else ok = false;
    if (startedOk && endedOk && Date.parse(raw.endedAt) < Date.parse(raw.startedAt)) {
      collector.add(path + '.endedAt', '不能早于 startedAt。');
      ok = false;
    }
    if (checkNumber(raw.durationMs, path + '.durationMs', 0, 3600000, collector)) copy.durationMs = raw.durationMs;
    else ok = false;
    if (typeof raw.status === 'string' && includes(MONITOR_STATUSES, raw.status)) {
      copy.status = raw.status;
      if (typeof raw.complete !== 'boolean') {
        collector.add(path + '.complete', '必须是布尔值。');
        ok = false;
      } else {
        copy.complete = raw.complete;
        if ((raw.status === 'limit-reached' || raw.status === 'completed') && raw.complete !== true) {
          collector.add(path + '.complete', '状态 ' + raw.status + ' 时必须为 true。');
          ok = false;
        }
        if ((raw.status === 'window-closed' || raw.status === 'interrupted' || raw.status === 'failed') && raw.complete !== false) {
          collector.add(path + '.complete', '状态 ' + raw.status + ' 时必须为 false。');
          ok = false;
        }
      }
    } else {
      collector.add(path + '.status', '状态必须是 completed、limit-reached、stopped、window-closed、interrupted 或 failed。');
      ok = false;
    }
    if (!isPlainObject(raw.thresholds)) {
      collector.add(path + '.thresholds', '必须是包含 cpuPct 与 memoryMB 的对象。');
      ok = false;
    } else {
      checkKeys(raw.thresholds, MONITOR_THRESHOLD_KEYS, path + '.thresholds', collector);
      if (checkNumber(raw.thresholds.cpuPct, path + '.thresholds.cpuPct', 0, 100, collector)) {
        if (!copy.thresholds) copy.thresholds = {};
        copy.thresholds.cpuPct = raw.thresholds.cpuPct;
      } else ok = false;
      if (checkNumber(raw.thresholds.memoryMB, path + '.thresholds.memoryMB', 0, 65536, collector)) {
        if (!copy.thresholds) copy.thresholds = {};
        copy.thresholds.memoryMB = raw.thresholds.memoryMB;
      } else ok = false;
    }
    if (typeof raw.sampleCount === 'number' && Number.isInteger(raw.sampleCount) && raw.sampleCount >= 1 && raw.sampleCount <= 1000000) {
      copy.sampleCount = raw.sampleCount;
    } else { collector.add(path + '.sampleCount', '必须是 1 至 1000000 的整数。'); ok = false; }
    if (typeof raw.snapshotSampleCount === 'number' && Number.isInteger(raw.snapshotSampleCount) && raw.snapshotSampleCount >= 1 && raw.snapshotSampleCount <= 96) {
      copy.snapshotSampleCount = raw.snapshotSampleCount;
    } else { collector.add(path + '.snapshotSampleCount', '必须是 1 至 96 的整数。'); ok = false; }
    if (typeof raw.downsampled === 'boolean') copy.downsampled = raw.downsampled;
    else { collector.add(path + '.downsampled', '必须是布尔值。'); ok = false; }
    if (raw.downsamplePolicy === 'none' || raw.downsamplePolicy === 'preserve-first-last-peaks-gap-fill') {
      copy.downsamplePolicy = raw.downsamplePolicy;
    } else { collector.add(path + '.downsamplePolicy', '必须是 "none" 或 "preserve-first-last-peaks-gap-fill"。'); ok = false; }
    if (typeof raw.anomalyCount === 'number' && Number.isInteger(raw.anomalyCount) && raw.anomalyCount >= 0 && raw.anomalyCount <= 1000000) {
      copy.anomalyCount = raw.anomalyCount;
    } else { collector.add(path + '.anomalyCount', '必须是 0 至 1000000 的整数。'); ok = false; }
    if (typeof raw.pauseCount === 'number' && Number.isInteger(raw.pauseCount) && raw.pauseCount >= 0 && raw.pauseCount <= 1000000) {
      copy.pauseCount = raw.pauseCount;
    } else { collector.add(path + '.pauseCount', '必须是 0 至 1000000 的整数。'); ok = false; }
    if (typeof raw.rawSamplesSha256 === 'string' && MONITOR_SHA256_RE.test(raw.rawSamplesSha256)) {
      copy.rawSamplesSha256 = raw.rawSamplesSha256;
    } else { collector.add(path + '.rawSamplesSha256', '必须是 64 位小写十六进制 SHA-256。'); ok = false; }
    return ok ? copy : null;
  }

  function validateCollection(raw, collector) {
    if (!isPlainObject(raw)) {
      collector.add('$.meta.collection', '必须是对象。');
      return null;
    }
    var path = '$.meta.collection';
    checkKeys(raw, COLLECTION_KEYS, path, collector);
    var ok = true;
    var copy = {};
    if (raw.line === 'W') copy.line = 'W';
    else { collector.add(path + '.line', '必须是 "W"（工作台自检线，不属于 A/R/H/iOS）。'); ok = false; }
    if (raw.tool === 'w04-collector') copy.tool = 'w04-collector';
    else { collector.add(path + '.tool', '必须是 "w04-collector"。'); ok = false; }
    if (checkId(raw.target, path + '.target', collector)) {
      if (hasOwn(COLLECTION_TARGET_SOURCES, raw.target)) copy.target = raw.target;
      else { collector.add(path + '.target', '必须是白名单 W 采集目标（W-UNIT、W-FIXTURE 或 W-SLOW）。'); ok = false; }
    } else ok = false;
    if (typeof raw.scope === 'string' && includes(COLLECTION_SCOPES, raw.scope)) copy.scope = raw.scope;
    else { collector.add(path + '.scope', '必须是 "target-test-process"。'); ok = false; }
    if (typeof raw.cpuBasis === 'string' && includes(COLLECTION_CPU_BASES, raw.cpuBasis)) copy.cpuBasis = raw.cpuBasis;
    else { collector.add(path + '.cpuBasis', '必须是 "logical-cpu-capacity-share"。'); ok = false; }
    if (typeof raw.rssUnit === 'string' && includes(COLLECTION_RSS_UNITS, raw.rssUnit)) copy.rssUnit = raw.rssUnit;
    else { collector.add(path + '.rssUnit', '必须是 "MB"（十进制 MB：1 MB = 1,000,000 字节；旧 W04 MiB 回执需重新采集）。'); ok = false; }
    if (typeof raw.logicalCpus === 'number' && Number.isInteger(raw.logicalCpus) && raw.logicalCpus >= 1 && raw.logicalCpus <= 1024) {
      copy.logicalCpus = raw.logicalCpus;
    } else {
      collector.add(path + '.logicalCpus', '必须是 1 至 1024 的整数。');
      ok = false;
    }
    if (checkNumber(raw.sampleIntervalMs, path + '.sampleIntervalMs', 50, 5000, collector)) copy.sampleIntervalMs = raw.sampleIntervalMs;
    else ok = false;
    if (checkNumber(raw.timeoutMs, path + '.timeoutMs', 100, 600000, collector)) copy.timeoutMs = raw.timeoutMs;
    else ok = false;
    if (typeof copy.sampleIntervalMs === 'number' && typeof copy.timeoutMs === 'number' && copy.timeoutMs < copy.sampleIntervalMs) {
      collector.add(path + '.timeoutMs', '不能小于 sampleIntervalMs。');
      ok = false;
    }
    return ok ? copy : null;
  }

  function validateTests(rawTests, path, collector) {
    var out = [];
    if (!Array.isArray(rawTests)) {
      collector.add(path, '必须是数组。');
      return out;
    }
    if (rawTests.length > LIMITS.testsPerTask) {
      collector.add(path, '测试数量超过上限 ' + LIMITS.testsPerTask + '。');
    }
    var seenIds = {};
    var limit = Math.min(rawTests.length, LIMITS.testsPerTask);
    for (var i = 0; i < limit; i += 1) {
      var raw = rawTests[i];
      var itemPath = path + '[' + i + ']';
      if (!isPlainObject(raw)) {
        collector.add(itemPath, '必须是对象。');
        continue;
      }
      checkKeys(raw, TEST_KEYS, itemPath, collector);
      var idOk = checkId(raw.id, itemPath + '.id', collector);
      if (idOk) {
        if (hasOwn(seenIds, raw.id)) {
          collector.add(itemPath + '.id', '同一任务内的测试 ID 重复："' + truncate(raw.id, 32) + '"。');
        } else {
          seenIds[raw.id] = true;
        }
      }
      var nameOk = checkText(raw.name, itemPath + '.name', 1, LIMITS.testName, collector);
      var statusOk = false;
      if (typeof raw.status === 'string' && includes(TEST_STATUSES, raw.status)) {
        statusOk = true;
      } else {
        collector.add(itemPath + '.status', '状态必须是 passed、failed、running 或 skipped。');
      }
      checkNumber(raw.durationMs, itemPath + '.durationMs', 0, 3600000, collector);
      var summaryOk = checkText(raw.summary, itemPath + '.summary', 1, LIMITS.testSummary, collector);
      out.push({
        id: idOk ? raw.id : '',
        name: nameOk ? raw.name : '',
        status: statusOk ? raw.status : '',
        durationMs: typeof raw.durationMs === 'number' && Number.isFinite(raw.durationMs) ? raw.durationMs : 0,
        summary: summaryOk ? raw.summary : ''
      });
    }
    return out;
  }

  function validateFailures(rawFailures, path, collector, seenFailureIds) {
    var out = [];
    if (!Array.isArray(rawFailures)) {
      collector.add(path, '必须是数组。');
      return out;
    }
    if (rawFailures.length > LIMITS.failuresPerTask) {
      collector.add(path, '失败定位数量超过上限 ' + LIMITS.failuresPerTask + '。');
    }
    var limit = Math.min(rawFailures.length, LIMITS.failuresPerTask);
    for (var i = 0; i < limit; i += 1) {
      var raw = rawFailures[i];
      var itemPath = path + '[' + i + ']';
      if (!isPlainObject(raw)) {
        collector.add(itemPath, '必须是对象。');
        continue;
      }
      checkKeys(raw, FAILURE_KEYS, itemPath, collector);
      var idOk = checkId(raw.id, itemPath + '.id', collector);
      if (idOk) {
        if (hasOwn(seenFailureIds, raw.id)) {
          collector.add(itemPath + '.id', '失败定位 ID 重复："' + truncate(raw.id, 32) + '"。');
        } else {
          seenFailureIds[raw.id] = true;
        }
      }
      var testIdOk = checkId(raw.testId, itemPath + '.testId', collector);
      var logIdOk = checkId(raw.logId, itemPath + '.logId', collector);
      var locationOk = checkText(raw.location, itemPath + '.location', 1, LIMITS.failureLocation, collector);
      var reasonOk = checkText(raw.reason, itemPath + '.reason', 1, LIMITS.failureReason, collector);
      out.push({
        id: idOk ? raw.id : '',
        testId: testIdOk ? raw.testId : '',
        logId: logIdOk ? raw.logId : '',
        location: locationOk ? raw.location : '',
        reason: reasonOk ? raw.reason : ''
      });
    }
    return out;
  }

  function validateTasks(rawTasks, collector) {
    var result = { entries: [], byId: {} };
    if (!Array.isArray(rawTasks)) {
      collector.add('$.tasks', '必须是数组。');
      return result;
    }
    if (rawTasks.length > LIMITS.tasks) {
      collector.add('$.tasks', '任务数量超过上限 ' + LIMITS.tasks + '。');
    }
    var seenTaskIds = {};
    var seenFailureIds = {};
    var limit = Math.min(rawTasks.length, LIMITS.tasks);
    for (var i = 0; i < limit; i += 1) {
      var raw = rawTasks[i];
      var taskPath = '$.tasks[' + i + ']';
      if (!isPlainObject(raw)) {
        collector.add(taskPath, '必须是对象。');
        continue;
      }
      checkKeys(raw, TASK_KEYS, taskPath, collector);
      var idOk = checkId(raw.id, taskPath + '.id', collector);
      var duplicateId = false;
      if (idOk) {
        if (hasOwn(seenTaskIds, raw.id)) {
          collector.add(taskPath + '.id', '任务 ID 重复："' + truncate(raw.id, 32) + '"。');
          duplicateId = true;
        } else {
          seenTaskIds[raw.id] = true;
        }
      }
      var lineOk = false;
      var normalizedLine = null;
      if (typeof raw.line === 'string' && includes(RAW_LINES, raw.line)) {
        normalizedLine = normalizeLine(raw.line);
        lineOk = normalizedLine !== null;
      } else {
        collector.add(taskPath + '.line', '线别必须是 A、R、H、iOS、V、T、D、W，或兼容别名 E、M、P、B（归入 A）。');
      }
      var titleOk = checkText(raw.title, taskPath + '.title', 1, LIMITS.title, collector);
      var statusOk = false;
      if (typeof raw.status === 'string' && includes(TASK_STATUSES, raw.status)) {
        statusOk = true;
      } else {
        collector.add(taskPath + '.status', '状态必须是 queued、running、passed、failed 或 blocked。');
      }
      var timeOk = checkIsoTime(raw.updatedAt, taskPath + '.updatedAt', collector);
      var summaryOk = checkText(raw.summary, taskPath + '.summary', 1, LIMITS.summary, collector);

      var tagsOut = [];
      if (!Array.isArray(raw.tags)) {
        collector.add(taskPath + '.tags', '必须是数组。');
      } else {
        if (raw.tags.length > LIMITS.tagsPerTask) {
          collector.add(taskPath + '.tags', '标签数量超过上限 ' + LIMITS.tagsPerTask + '。');
        }
        var tagLimit = Math.min(raw.tags.length, LIMITS.tagsPerTask);
        for (var t = 0; t < tagLimit; t += 1) {
          if (checkText(raw.tags[t], taskPath + '.tags[' + t + ']', 1, LIMITS.tag, collector)) {
            tagsOut.push(raw.tags[t]);
          }
        }
      }

      var testsOut = validateTests(raw.tests, taskPath + '.tests', collector);
      var failuresOut = validateFailures(raw.failures, taskPath + '.failures', collector, seenFailureIds);

      var task = {
        id: idOk ? raw.id : '',
        line: lineOk ? normalizedLine : '',
        sourceLine: typeof raw.line === 'string' ? raw.line : '',
        title: titleOk ? raw.title : '',
        status: statusOk ? raw.status : '',
        updatedAt: timeOk ? raw.updatedAt : '',
        summary: summaryOk ? raw.summary : '',
        tags: tagsOut,
        tests: testsOut,
        failures: failuresOut
      };
      result.entries.push({ task: task, path: taskPath });
      if (idOk && !duplicateId) {
        result.byId[raw.id] = task;
      }
    }
    return result;
  }

  function validateLogs(rawLogs, collector) {
    var out = [];
    var byId = {};
    if (!Array.isArray(rawLogs)) {
      collector.add('$.logs', '必须是数组。');
      return { entries: out, byId: byId };
    }
    if (rawLogs.length > LIMITS.logs) {
      collector.add('$.logs', '日志数量超过上限 ' + LIMITS.logs + '。');
    }
    var seenLogIds = {};
    var limit = Math.min(rawLogs.length, LIMITS.logs);
    for (var i = 0; i < limit; i += 1) {
      var raw = rawLogs[i];
      var logPath = '$.logs[' + i + ']';
      if (!isPlainObject(raw)) {
        collector.add(logPath, '必须是对象。');
        continue;
      }
      checkKeys(raw, LOG_KEYS, logPath, collector);
      var idOk = checkId(raw.id, logPath + '.id', collector);
      if (idOk) {
        if (hasOwn(seenLogIds, raw.id)) {
          collector.add(logPath + '.id', '日志 ID 重复："' + truncate(raw.id, 32) + '"。');
        } else {
          seenLogIds[raw.id] = true;
        }
      }
      var taskIdOk = checkId(raw.taskId, logPath + '.taskId', collector);
      var testIdOk = raw.testId === null || checkId(raw.testId, logPath + '.testId', collector);
      var atOk = checkIsoTime(raw.at, logPath + '.at', collector);
      var levelOk = false;
      if (typeof raw.level === 'string' && includes(LOG_LEVELS, raw.level)) {
        levelOk = true;
      } else {
        collector.add(logPath + '.level', '日志级别必须是 error、warn、info 或 debug。');
      }
      var messageOk = checkText(raw.message, logPath + '.message', 1, LIMITS.logMessage, collector);
      var locationOk = raw.location === null || checkText(raw.location, logPath + '.location', 1, LIMITS.logLocation, collector);
      var entry = {
        id: idOk ? raw.id : '',
        taskId: taskIdOk ? raw.taskId : '',
        testId: raw.testId === null ? null : (testIdOk ? raw.testId : null),
        at: atOk ? raw.at : '',
        level: levelOk ? raw.level : '',
        message: messageOk ? raw.message : '',
        location: raw.location === null ? null : (locationOk ? raw.location : null)
      };
      out.push({ entry: entry, path: logPath });
      if (idOk) {
        byId[raw.id] = entry;
      }
    }
    return { entries: out, byId: byId };
  }

  function validateResources(raw, collector) {
    var out = [];
    if (!isPlainObject(raw)) {
      collector.add('$.resources', '必须是对象。');
      return out;
    }
    checkKeys(raw, ['samples'], '$.resources', collector);
    if (!Array.isArray(raw.samples)) {
      collector.add('$.resources.samples', '必须是数组。');
      return out;
    }
    if (raw.samples.length > LIMITS.resourceSamples) {
      collector.add('$.resources.samples', '资源采样数量超过上限 ' + LIMITS.resourceSamples + '。');
    }
    var seenTimes = {};
    var limit = Math.min(raw.samples.length, LIMITS.resourceSamples);
    for (var i = 0; i < limit; i += 1) {
      var rawSample = raw.samples[i];
      var samplePath = '$.resources.samples[' + i + ']';
      if (!isPlainObject(rawSample)) {
        collector.add(samplePath, '必须是对象。');
        continue;
      }
      checkKeys(rawSample, SAMPLE_KEYS, samplePath, collector);
      var atOk = checkIsoTime(rawSample.at, samplePath + '.at', collector);
      if (atOk) {
        var atKey = String(Date.parse(rawSample.at));
        if (hasOwn(seenTimes, atKey)) {
          collector.add(samplePath + '.at', '资源采样时间戳重复："' + truncate(rawSample.at, 32) + '"。');
        } else {
          seenTimes[atKey] = true;
        }
      }
      var cpuOk = checkNumber(rawSample.cpuPct, samplePath + '.cpuPct', 0, 100, collector);
      var memOk = checkNumber(rawSample.memoryMB, samplePath + '.memoryMB', 0, 65536, collector);
      out.push({
        at: atOk ? rawSample.at : '',
        cpuPct: cpuOk ? rawSample.cpuPct : 0,
        memoryMB: memOk ? rawSample.memoryMB : 0
      });
    }
    out.sort(function (a, b) {
      return Date.parse(a.at) - Date.parse(b.at);
    });
    return out;
  }

  function validateReferences(taskValidation, logValidation, collector, meta) {
    var i;
    var j;
    var entries = taskValidation.entries;
    for (i = 0; i < entries.length; i += 1) {
      var task = entries[i].task;
      var taskPath = entries[i].path;
      var testsById = {};
      var failedTestsById = {};
      var failuresByTest = {};
      for (j = 0; j < task.tests.length; j += 1) {
        var test = task.tests[j];
        testsById[test.id] = test;
        if (test.status === 'failed') failedTestsById[test.id] = test;
      }
      for (j = 0; j < task.failures.length; j += 1) {
        var failure = task.failures[j];
        var failurePath = taskPath + '.failures[' + j + ']';
        if (!hasOwn(testsById, failure.testId)) {
          collector.add(failurePath + '.testId', '引用的测试不存在于当前任务："' + truncate(failure.testId, 32) + '"。');
        } else if (testsById[failure.testId].status !== 'failed') {
          collector.add(failurePath + '.testId', 'failure 只能关联状态为 failed 的测试。');
        }
        if (!hasOwn(failuresByTest, failure.testId)) failuresByTest[failure.testId] = 0;
        failuresByTest[failure.testId] += 1;
        var linkedLog = hasOwn(logValidation.byId, failure.logId) ? logValidation.byId[failure.logId] : null;
        if (!linkedLog) {
          collector.add(failurePath + '.logId', '引用的日志不存在："' + truncate(failure.logId, 32) + '"。');
        } else {
          if (linkedLog.taskId !== task.id) {
            collector.add(failurePath + '.logId', '引用的日志不属于当前任务。');
          }
          if (linkedLog.testId !== null && linkedLog.testId !== failure.testId) {
            collector.add(failurePath + '.logId', '引用的日志对应了另一个测试。');
          }
        }
      }
      for (j = 0; j < task.tests.length; j += 1) {
        var failedTest = task.tests[j];
        if (failedTest.status === 'failed' && !hasOwn(failuresByTest, failedTest.id)) {
          var allowTruncated = false;
          if (meta && meta.w07) {
            var w07LineForTask = null;
            for (var wli = 0; wli < meta.w07.lines.length; wli += 1) {
              if (meta.w07.lines[wli].targetId === task.id) { w07LineForTask = meta.w07.lines[wli]; break; }
            }
            if (w07LineForTask &&
                task.failures.length === LIMITS.failuresPerTask &&
                w07LineForTask.tests.failed > LIMITS.failuresPerTask &&
                w07LineForTask.gaps.some(function (gap) { return gap.code === 'failure-records-truncated'; })) {
              allowTruncated = true;
            }
          }
          if (!allowTruncated) {
            collector.add(taskPath + '.tests[' + j + ']', '状态为 failed 的测试缺少 failure 定位记录。');
          }
        }
      }
    }

    for (i = 0; i < logValidation.entries.length; i += 1) {
      var logEntry = logValidation.entries[i].entry;
      var logPath = logValidation.entries[i].path;
      var parentTask = hasOwn(taskValidation.byId, logEntry.taskId) ? taskValidation.byId[logEntry.taskId] : null;
      if (!parentTask) {
        collector.add(logPath + '.taskId', '引用的任务不存在："' + truncate(logEntry.taskId, 32) + '"。');
        continue;
      }
      if (logEntry.testId !== null) {
        var foundTest = false;
        for (j = 0; j < parentTask.tests.length; j += 1) {
          if (parentTask.tests[j].id === logEntry.testId) {
            foundTest = true;
            break;
          }
        }
        if (!foundTest) {
          collector.add(logPath + '.testId', '引用的测试不存在于所属任务："' + truncate(logEntry.testId, 32) + '"。');
        }
      }
    }
  }

  function checkW07SafeText(value, path, maxLen, collector) {
    if (typeof value !== 'string' || value.length < 1 || value.length > maxLen ||
        !W07_SAFE_LABEL_RE.test(value) || value.indexOf('  ') !== -1) {
      collector.add(path, '必须是 1–' + maxLen + ' 字符的安全脱敏文本（不允许路径分隔符、HTML、URL 或控制字符）。');
      return false;
    }
    return true;
  }

  function validateW07Version(raw, path, collector) {
    if (!isPlainObject(raw)) {
      collector.add(path, '必须是对象。');
      return null;
    }
    checkKeys(raw, W07_VERSION_KEYS, path, collector);
    var ok = true;
    var copy = {};
    if (typeof raw.adapterVersion === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$/.test(raw.adapterVersion)) {
      copy.adapterVersion = raw.adapterVersion;
    } else {
      collector.add(path + '.adapterVersion', '必须是安全的适配器版本标识。');
      ok = false;
    }
    if (checkW07SafeText(raw.targetVersion, path + '.targetVersion', 40, collector)) {
      copy.targetVersion = raw.targetVersion;
    } else {
      ok = false;
    }
    if (raw.targetHash === null) {
      copy.targetHash = null;
    } else if (typeof raw.targetHash === 'string' && MONITOR_SHA256_RE.test(raw.targetHash)) {
      copy.targetHash = raw.targetHash;
    } else {
      collector.add(path + '.targetHash', '必须是 null 或 64 位小写十六进制 SHA-256。');
      ok = false;
    }
    return ok ? copy : null;
  }

  function validateW07Tests(raw, path, collector) {
    if (!isPlainObject(raw)) {
      collector.add(path, '必须是对象。');
      return null;
    }
    checkKeys(raw, W07_TEST_COUNT_KEYS, path, collector);
    var ok = true;
    var copy = {};
    ['total', 'passed', 'failed', 'skipped'].forEach(function (key) {
      if (typeof raw[key] === 'number' && Number.isInteger(raw[key]) && raw[key] >= 0 && raw[key] <= 10000) {
        copy[key] = raw[key];
      } else {
        collector.add(path + '.' + key, '必须是 0 至 10000 的整数。');
        ok = false;
      }
    });
    if (ok && copy.total !== copy.passed + copy.failed + copy.skipped) {
      collector.add(path + '.total', '必须等于 passed + failed + skipped。');
      ok = false;
    }
    return ok ? copy : null;
  }

  function validateW07Resource(raw, path, collector) {
    if (!isPlainObject(raw)) {
      collector.add(path, '必须是对象。');
      return null;
    }
    checkKeys(raw, W07_RESOURCE_KEYS, path, collector);
    var ok = true;
    var copy = {};
    if (typeof raw.available !== 'boolean') {
      collector.add(path + '.available', '必须是布尔值。');
      return null;
    }
    copy.available = raw.available;
    if (raw.available) {
      if (includes(['target-command-process-tree', 'synthetic'], raw.scope)) copy.scope = raw.scope;
      else { collector.add(path + '.scope', '必须是目标命令进程树范围或 synthetic。'); ok = false; }
      if (includes(['w07-target-rusage-summary', 'synthetic'], raw.method)) copy.method = raw.method;
      else { collector.add(path + '.method', '必须是 w07-target-rusage-summary 或 synthetic。'); ok = false; }
      if (raw.rssUnit === 'MB') copy.rssUnit = 'MB';
      else { collector.add(path + '.rssUnit', '必须是 "MB"。'); ok = false; }
      if (raw.cpuBasis === 'logical-cpu-capacity-share') copy.cpuBasis = raw.cpuBasis;
      else { collector.add(path + '.cpuBasis', '必须是 "logical-cpu-capacity-share"。'); ok = false; }
      if (typeof raw.logicalCpus === 'number' && Number.isInteger(raw.logicalCpus) && raw.logicalCpus >= 1 && raw.logicalCpus <= 1024) {
        copy.logicalCpus = raw.logicalCpus;
      } else {
        collector.add(path + '.logicalCpus', '必须是 1 至 1024 的整数。');
        ok = false;
      }
      if (!isPlainObject(raw.summary)) {
        collector.add(path + '.summary', '可用资源必须提供 summary 对象。');
        ok = false;
      } else {
        checkKeys(raw.summary, W07_RESOURCE_SUMMARY_KEYS, path + '.summary', collector);
        var summaryOk = true;
        ['cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs'].forEach(function (key) {
          var max = key === 'memoryPeakMB' ? 65536 : (key === 'cpuTimeMs' ? 3600000 : 100);
          if (typeof raw.summary[key] !== 'number' || !Number.isFinite(raw.summary[key]) || raw.summary[key] < 0 || raw.summary[key] > max) {
            collector.add(path + '.summary.' + key, '必须是 0 至 ' + max + ' 的有限数字。');
            summaryOk = false;
          }
        });
        if (summaryOk) copy.summary = {
          cpuAvgPct: raw.summary.cpuAvgPct,
          memoryPeakMB: raw.summary.memoryPeakMB,
          cpuTimeMs: raw.summary.cpuTimeMs
        };
        else ok = false;
      }
      if (!Array.isArray(raw.samples) || raw.samples.length < 1 || raw.samples.length > 8) {
        collector.add(path + '.samples', '可用资源必须包含 1 至 8 个摘要采样。');
        ok = false;
      } else {
        var samples = [];
        for (var i = 0; i < raw.samples.length; i += 1) {
          var sample = raw.samples[i];
          var samplePath = path + '.samples[' + i + ']';
          if (!isPlainObject(sample)) { collector.add(samplePath, '必须是对象。'); ok = false; continue; }
          checkKeys(sample, W07_SAMPLE_KEYS, samplePath, collector);
          var sOk = true;
          if (!checkIsoTime(sample.at, samplePath + '.at', collector)) sOk = false;
          if (typeof sample.cpuPct !== 'number' || !Number.isFinite(sample.cpuPct) || sample.cpuPct < 0 || sample.cpuPct > 100) {
            collector.add(samplePath + '.cpuPct', '必须是 0 至 100 的有限数字。'); sOk = false;
          }
          if (typeof sample.memoryMB !== 'number' || !Number.isFinite(sample.memoryMB) || sample.memoryMB < 0 || sample.memoryMB > 65536) {
            collector.add(samplePath + '.memoryMB', '必须是 0 至 65536 的有限数字。'); sOk = false;
          }
          if (sOk) samples.push({ at: sample.at, cpuPct: sample.cpuPct, memoryMB: sample.memoryMB });
          else ok = false;
        }
        copy.samples = samples;
      }
      if (raw.reason !== null) {
        collector.add(path + '.reason', '资源可用时 reason 必须为 null。');
        ok = false;
      } else {
        copy.reason = null;
      }
      if (copy.method === 'synthetic' && copy.scope !== 'synthetic') {
        collector.add(path + '.scope', '合成资源必须使用 synthetic 范围。'); ok = false;
      }
      if (copy.method === 'w07-target-rusage-summary' && copy.scope !== 'target-command-process-tree') {
        collector.add(path + '.scope', '真实 rusage 摘要必须使用目标命令进程树范围。'); ok = false;
      }
    } else {
      ['scope', 'method', 'rssUnit', 'cpuBasis', 'logicalCpus', 'summary'].forEach(function (key) {
        if (raw[key] !== null) {
          collector.add(path + '.' + key, '资源不可用时必须为 null。');
          ok = false;
        } else {
          copy[key] = null;
        }
      });
      if (!Array.isArray(raw.samples) || raw.samples.length !== 0) {
        collector.add(path + '.samples', '资源不可用时 samples 必须为空，不以 0 代替缺失值。');
        ok = false;
      } else {
        copy.samples = [];
      }
      if (checkW07SafeText(raw.reason, path + '.reason', 100, collector)) copy.reason = raw.reason;
      else ok = false;
    }
    return ok ? copy : null;
  }

  function validateW07Gaps(raw, path, collector) {
    if (!Array.isArray(raw) || raw.length > 16) {
      collector.add(path, '必须是 0 至 16 项数组。');
      return null;
    }
    var ok = true;
    var list = [];
    for (var i = 0; i < raw.length; i += 1) {
      var gap = raw[i];
      var gapPath = path + '[' + i + ']';
      if (!isPlainObject(gap)) { collector.add(gapPath, '必须是对象。'); ok = false; continue; }
      checkKeys(gap, W07_GAP_KEYS, gapPath, collector);
      var gOk = true;
      if (typeof gap.code !== 'string' || !/^[a-z][a-z0-9-]{0,39}$/.test(gap.code)) {
        collector.add(gapPath + '.code', '必须是安全的小写缺口代码。'); gOk = false;
      }
      if (!checkW07SafeText(gap.text, gapPath + '.text', 160, collector)) gOk = false;
      if (gOk) list.push({ code: gap.code, text: gap.text });
      else ok = false;
    }
    return ok ? list : null;
  }

  function validateW07Line(raw, path, metaKind, metaSource, collector) {
    if (!isPlainObject(raw)) {
      collector.add(path, '必须是对象。');
      return null;
    }
    checkKeys(raw, W07_LINE_KEYS, path, collector, ['sourceLine']);
    var ok = true;
    var copy = {};
    var rawLine = raw.line;
    if (typeof rawLine === 'string' && includes(RAW_LINES, rawLine)) {
      var normalized = normalizeLine(rawLine);
      if (normalized && includes(W07_LINES, normalized)) {
        copy.line = normalized;
        copy.sourceLine = rawLine;
      } else {
        collector.add(path + '.line', '必须是 A、R、H、iOS、V、T、D、W，或兼容别名 E、M、P、B（归入 A）。');
        ok = false;
      }
    } else {
      collector.add(path + '.line', '必须是 A、R、H、iOS、V、T、D、W，或兼容别名 E、M、P、B（归入 A）。');
      ok = false;
    }
    if (typeof raw.sourceLine === 'string') {
      if (!includes(RAW_LINES, raw.sourceLine) || normalizeLine(raw.sourceLine) !== copy.line) {
        collector.add(path + '.sourceLine', 'sourceLine 与 line 不一致。');
        ok = false;
      } else {
        copy.sourceLine = raw.sourceLine;
      }
    }
    if (includes(W07_SOURCE_TYPES, raw.sourceType)) copy.sourceType = raw.sourceType;
    else { collector.add(path + '.sourceType', '必须是 redacted-local、synthetic 或 unavailable。'); ok = false; }
    if (checkId(raw.targetId, path + '.targetId', collector)) {
      copy.targetId = raw.targetId;
      if (copy.line && !raw.targetId.startsWith(W07_LINE_ID_PREFIX[copy.line])) {
        collector.add(path + '.targetId', '必须以线别命名空间前缀（如 A-、R-、H-、IOS-、V-、T-、D-、W-）开头以避免跨线 ID 冲突。');
        ok = false;
      }
    } else ok = false;
    if (checkW07SafeText(raw.targetLabel, path + '.targetLabel', 80, collector)) copy.targetLabel = raw.targetLabel;
    else ok = false;
    if (includes(W07_TARGET_KINDS, raw.targetKind)) copy.targetKind = raw.targetKind;
    else { collector.add(path + '.targetKind', '目标类型无效。'); ok = false; }
    if (includes(W07_STATUSES, raw.status)) copy.status = raw.status;
    else { collector.add(path + '.status', '状态无效。'); ok = false; }
    if (includes(W07_CAUSES, raw.cause)) copy.cause = raw.cause;
    else { collector.add(path + '.cause', '原因代码无效。'); ok = false; }
    if (raw.profile === null || (typeof raw.profile === 'string' && /^[a-z][a-z0-9-]{0,39}$/.test(raw.profile))) {
      copy.profile = raw.profile;
    } else {
      collector.add(path + '.profile', 'profile 必须是 null 或安全的小写配置 ID。');
      ok = false;
    }
    var startedOk = checkIsoTime(raw.startedAt, path + '.startedAt', collector);
    var endedOk = checkIsoTime(raw.endedAt, path + '.endedAt', collector);
    if (startedOk) copy.startedAt = raw.startedAt; else ok = false;
    if (endedOk) copy.endedAt = raw.endedAt; else ok = false;
    if (startedOk && endedOk && Date.parse(raw.endedAt) < Date.parse(raw.startedAt)) {
      collector.add(path + '.endedAt', '不能早于 startedAt。'); ok = false;
    }
    if (checkNumber(raw.durationMs, path + '.durationMs', 0, 3600000, collector)) copy.durationMs = raw.durationMs;
    else ok = false;
    if (raw.exitCode === null || (typeof raw.exitCode === 'number' && Number.isInteger(raw.exitCode) && raw.exitCode >= 0 && raw.exitCode <= 255)) {
      copy.exitCode = raw.exitCode;
    } else {
      collector.add(path + '.exitCode', '必须是 null 或 0–255 整数。');
      ok = false;
    }
    var version = validateW07Version(raw.version, path + '.version', collector);
    if (!version) ok = false; else copy.version = version;
    var tests = validateW07Tests(raw.tests, path + '.tests', collector);
    if (!tests) ok = false; else copy.tests = tests;
    var resource = validateW07Resource(raw.resource, path + '.resource', collector);
    if (!resource) ok = false; else copy.resource = resource;
    var gaps = validateW07Gaps(raw.gaps, path + '.gaps', collector);
    if (!gaps) ok = false; else copy.gaps = gaps;
    if (ok) {
      if (copy.status === 'passed') {
        if (copy.cause !== 'none' || copy.tests.total === 0 || copy.tests.failed !== 0 || copy.tests.passed === 0) {
          collector.add(path, 'passed 要求 cause=none、total>0、failed=0、passed>0。'); ok = false;
        }
        if (copy.exitCode !== 0) { collector.add(path + '.exitCode', 'passed 要求 exitCode=0。'); ok = false; }
      } else if (copy.status === 'failed') {
        if (copy.cause !== 'none' || copy.tests.failed === 0) {
          collector.add(path, 'failed 要求 cause=none 且 failed>0。'); ok = false;
        }
        if (copy.exitCode === null || copy.exitCode === 0) {
          collector.add(path + '.exitCode', 'failed 要求非零实际退出码。'); ok = false;
        }
      } else if (copy.status === 'skipped') {
        if (copy.cause !== 'none' || copy.tests.total === 0 || copy.tests.passed !== 0 || copy.tests.failed !== 0 || copy.tests.skipped === 0) {
          collector.add(path, 'skipped 要求 cause=none 且全部测试跳过。'); ok = false;
        }
        if (copy.exitCode !== 0) { collector.add(path + '.exitCode', 'skipped 要求 exitCode=0。'); ok = false; }
      } else if (copy.status === 'no-tests') {
        if (copy.cause !== 'no-tests' || copy.tests.total !== 0) {
          collector.add(path, 'no-tests 要求 cause=no-tests 且计数为 0。'); ok = false;
        }
        if (copy.exitCode !== 0) { collector.add(path + '.exitCode', 'no-tests 要求 exitCode=0。'); ok = false; }
      } else if (copy.status === 'incomplete') {
        if (!includes(['timeout', 'interrupted', 'exit-abnormal', 'output-incomplete'], copy.cause)) {
          collector.add(path + '.cause', 'incomplete 必须区分 timeout、interrupted、exit-abnormal 或 output-incomplete。'); ok = false;
        }
        if (copy.cause === 'timeout' || copy.cause === 'interrupted') {
          if (copy.exitCode !== null) {
            collector.add(path + '.exitCode', 'timeout/interrupted 必须 exitCode=null（运行未正常退出）。'); ok = false;
          }
        } else if (copy.cause === 'exit-abnormal') {
          if (copy.exitCode === 0) {
            collector.add(path + '.exitCode', 'exit-abnormal 不能与 exitCode=0 冲突。'); ok = false;
          }
        }
      } else if (copy.status === 'not-run') {
        if (!includes(['target-missing', 'not-integrated'], copy.cause) ||
            copy.tests.total !== 0 || copy.tests.passed !== 0 || copy.tests.failed !== 0 || copy.tests.skipped !== 0) {
          collector.add(path, 'not-run 要求 cause 为 target-missing/not-integrated 且无测试计数。'); ok = false;
        }
        if (copy.exitCode !== null) {
          collector.add(path + '.exitCode', 'not-run 必须 exitCode=null。'); ok = false;
        }
      }
    }
    if (ok) {
      if (copy.sourceType === 'redacted-local') {
        if (metaKind === 'synthetic-protocol') {
          collector.add(path + '.sourceType', 'synthetic-protocol 回执不能混入 redacted-local 实测线。'); ok = false;
        }
        if (!includes(['existing-suite', 'w-side-asset-check'], copy.targetKind) || !copy.profile) {
          collector.add(path, '真实运行必须声明 existing-suite 或 w-side-asset-check 类型及白名单 profile。'); ok = false;
        }
        if (!copy.version.targetHash) {
          collector.add(path + '.version.targetHash', '真实运行必须提供目标版本内容哈希。'); ok = false;
        }
        if (copy.status === 'not-run') {
          collector.add(path + '.status', '真实来源不能以 not-run 表示；缺目标请使用 unavailable 来源。'); ok = false;
        }
      } else if (copy.sourceType === 'synthetic') {
        if (copy.profile !== null) {
          collector.add(path + '.profile', '合成协议示例不需要真实 profile（必须为 null）。'); ok = false;
        }
        if (copy.targetKind !== 'protocol-synthetic') {
          collector.add(path + '.targetKind', '合成线必须声明 protocol-synthetic 目标类型。'); ok = false;
        }
        if (metaKind !== 'synthetic-protocol') {
          collector.add(path + '.sourceType', 'synthetic 只能出现在 synthetic-protocol 回执中。'); ok = false;
        }
        if (metaSource === 'redacted-local') {
          collector.add(path + '.sourceType', '真实回执不能混入 synthetic 线。'); ok = false;
        }
        if (copy.status === 'not-run') {
          collector.add(path + '.status', '合成线不能以 not-run 表示；未运行请使用 unavailable 来源。'); ok = false;
        }
      } else if (copy.sourceType === 'unavailable') {
        if (copy.targetKind !== 'unavailable' || copy.profile !== null || copy.status !== 'not-run' ||
            copy.version.targetHash !== null || copy.resource.available !== false || copy.gaps.length === 0) {
          collector.add(path, 'unavailable 必须为 not-run、无 profile/哈希/资源，并明确记录缺口。'); ok = false;
        }
        if (metaKind !== 'unified-real' && metaKind !== 'synthetic-protocol') {
          collector.add(path + '.sourceType', '来源与回执类型不一致。'); ok = false;
        }
      }
      if (metaKind === 'unified-real' && metaSource === 'synthetic') {
        collector.add('$.meta.w07.kind', 'unified-real 回执的 meta.source 必须为 redacted-local。'); ok = false;
      }
      if (metaKind === 'synthetic-protocol' && metaSource !== 'synthetic') {
        collector.add('$.meta.w07.kind', 'synthetic-protocol 回执的 meta.source 必须为 synthetic。'); ok = false;
      }
      if (copy.resource.available) {
        if (copy.sourceType === 'synthetic' && copy.resource.method !== 'synthetic') {
          collector.add(path + '.resource.method', '合成线的资源必须使用 synthetic 方法。'); ok = false;
        }
        if (copy.sourceType === 'redacted-local' && copy.resource.method !== 'w07-target-rusage-summary') {
          collector.add(path + '.resource.method', '真实线资源必须使用 w07-target-rusage-summary。'); ok = false;
        }
      }
      if (copy.sourceType === 'redacted-local' && !copy.resource.available &&
          (typeof copy.resource.reason !== 'string' || !copy.resource.reason)) {
        collector.add(path + '.resource.reason', '资源不可用必须明确说明原因，不以 0 代替。'); ok = false;
      }
    }
    return ok ? copy : null;
  }

  function validateW07Meta(raw, metaSource, collector) {
    if (!isPlainObject(raw)) {
      collector.add('$.meta.w07', '必须是对象。');
      return null;
    }
    checkKeys(raw, W07_META_KEYS, '$.meta.w07', collector);
    var ok = true;
    var copy = {};
    if (raw.format === W07_FORMAT) copy.format = raw.format;
    else { collector.add('$.meta.w07.format', '必须是 W07 统一可观测性回执格式标识。'); ok = false; }
    if (raw.formatVersion === W07_VERSION) copy.formatVersion = raw.formatVersion;
    else { collector.add('$.meta.w07.formatVersion', '必须是 "1.0"。'); ok = false; }
    if (raw.kind === 'unified-real' || raw.kind === 'synthetic-protocol') copy.kind = raw.kind;
    else { collector.add('$.meta.w07.kind', '必须是 unified-real 或 synthetic-protocol。'); ok = false; }
    if (typeof raw.roundId === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$/.test(raw.roundId)) copy.roundId = raw.roundId;
    else { collector.add('$.meta.w07.roundId', '必须是安全的 3–40 字符轮次标识。'); ok = false; }
    if (raw.adapter === 'w07-cross-project') copy.adapter = raw.adapter;
    else { collector.add('$.meta.w07.adapter', '必须是 "w07-cross-project"。'); ok = false; }
    if (typeof raw.adapterVersion === 'string' && /^[A-Za-z0-9][A-Za-z0-9._-]{0,19}$/.test(raw.adapterVersion)) {
      copy.adapterVersion = raw.adapterVersion;
    } else {
      collector.add('$.meta.w07.adapterVersion', '必须是安全的适配器版本标识。'); ok = false;
    }
    var lines = [];
    var byLine = {};
    var byTarget = {};
    if (!Array.isArray(raw.lines) || raw.lines.length < 1 || raw.lines.length > W07_LINES.length) {
      collector.add('$.meta.w07.lines', '必须是 1 至 8 项线别观测数组。');
      ok = false;
    } else {
      for (var i = 0; i < raw.lines.length; i += 1) {
        var line = validateW07Line(raw.lines[i], '$.meta.w07.lines[' + i + ']', copy.kind || null, metaSource, collector);
        if (!line) { ok = false; continue; }
        if (hasOwn(byLine, line.line)) {
          collector.add('$.meta.w07.lines[' + i + '].line', '线别重复：' + line.line + '。'); ok = false;
        }
        if (hasOwn(byTarget, line.targetId)) {
          collector.add('$.meta.w07.lines[' + i + '].targetId', '目标 ID 重复，已阻止跨线/跨目标冲突。'); ok = false;
        }
        byLine[line.line] = true;
        byTarget[line.targetId] = true;
        lines.push(line);
      }
    }
    copy.lines = lines;
    return ok ? copy : null;
  }

  function w07SamplesMatchLine(sampleOut, line) {
    if (!line || !line.resource || !line.resource.available) return false;
    if (!Array.isArray(sampleOut) || sampleOut.length !== line.resource.samples.length) return false;
    for (var i = 0; i < sampleOut.length; i += 1) {
      var a = sampleOut[i];
      var b = line.resource.samples[i];
      if (a.at !== b.at || a.cpuPct !== b.cpuPct || a.memoryMB !== b.memoryMB) return false;
    }
    return sampleOut.length > 0;
  }

  function validateW07Closure(meta, taskValidation, sampleOut, collector) {
    if (!meta || !meta.w07) return;
    var w07 = meta.w07;
    if (!checkW07SafeText(meta.title, '$.meta.title', LIMITS.metaTitle, collector)) {
      // meta.title 原有校验已记录通用错误；此处仅补充 W07 脱敏约束。
    }
    checkW07SafeText(meta.note, '$.meta.note', LIMITS.metaNote, collector);
    if (Array.isArray(sampleOut) && sampleOut.length > 0) {
      var singleLine = w07.lines.length === 1 ? w07.lines[0] : null;
      if (!singleLine || !w07SamplesMatchLine(sampleOut, singleLine)) {
        collector.add('$.resources.samples', 'W07 多目标回执顶层 samples 必须为空；单线视图仅允许与 meta.w07.lines[0].resource.samples 完全一致的副本，禁止混用采样。');
      }
    }
    var tasks = taskValidation.entries || [];
    var byId = taskValidation.byId || {};
    if (tasks.length !== w07.lines.length) {
      collector.add('$.tasks', 'W07 回执任务数必须与 meta.w07.lines 一一对应（每个观测目标一个任务）。');
    }
    for (var i = 0; i < w07.lines.length; i += 1) {
      var line = w07.lines[i];
      var taskPath = '$.meta.w07.lines[' + i + ']';
      var task = byId[line.targetId];
      if (!task) {
        collector.add(taskPath + '.targetId', '缺少对应任务（任务 ID 必须等于 targetId）。');
        continue;
      }
      if (task.line !== line.line) {
        collector.add(taskPath + '.line', '任务线别与元数据线别不一致。'); continue;
      }
      var counts = { passed: 0, failed: 0, skipped: 0 };
      for (var j = 0; j < task.tests.length; j += 1) {
        var status = task.tests[j].status;
        if (hasOwn(counts, status)) counts[status] += 1;
        else { collector.add(taskPath, '任务测试包含 W07 不支持的状态：' + status + '。'); }
      }
      if (task.tests.length !== line.tests.total || counts.passed !== line.tests.passed ||
          counts.failed !== line.tests.failed || counts.skipped !== line.tests.skipped) {
        collector.add(taskPath + '.tests', '计数必须与对应任务测试逐项状态一致。');
      }
      var failureLimit = Math.min(line.tests.failed, LIMITS.failuresPerTask);
      var truncGap = line.gaps.some(function (gap) { return gap.code === 'failure-records-truncated'; });
      if (line.tests.failed > LIMITS.failuresPerTask) {
        if (!truncGap) {
          collector.add(taskPath + '.gaps', '失败数超过 ' + LIMITS.failuresPerTask + ' 条时必须记录 failure-records-truncated 说明。');
        }
        if (task.failures.length !== LIMITS.failuresPerTask) {
          collector.add(taskPath + '.tests.failed', '超过定位上限时必须保留 ' + LIMITS.failuresPerTask + ' 条失败定位记录，其余失败仍计入计数。');
        }
      } else {
        if (truncGap) {
          collector.add(taskPath + '.gaps', '未超过失败定位上限时不得声明 failure-records-truncated。');
        }
        if (task.failures.length !== line.tests.failed) {
          collector.add(taskPath + '.tests.failed', '失败测试数量必须与失败定位记录数量一致。');
        }
      }
      var failureTestSeen = Object.create(null);
      var failureUnique = true;
      task.failures.forEach(function (failure) {
        if (failureTestSeen[failure.testId]) failureUnique = false;
        failureTestSeen[failure.testId] = true;
      });
      if (!failureUnique) {
        collector.add(taskPath + '.tests.failed', '同一失败测试不得存在重复失败定位记录。');
      }
      var expectedTaskStatus = 'blocked';
      if (line.status === 'passed') expectedTaskStatus = 'passed';
      else if (line.status === 'failed') expectedTaskStatus = 'failed';
      else if (line.status === 'incomplete' && line.tests.failed > 0) expectedTaskStatus = 'failed';
      if (task.status !== expectedTaskStatus) {
        collector.add(taskPath + '.status', '任务状态必须与线别状态严格对应，避免把未运行/不完整显示为通过。');
      }
      if (line.resource.available) {
        // 资源摘要中的 CPU/RSS 为真实目标进程树 rusage（合成示例显式标记 synthetic）。
        if (!(line.resource.samples.length >= 1)) {
          collector.add(taskPath + '.resource.samples', '可用资源必须至少包含一个摘要采样。');
        }
      }
    }
  }

  function validateDatasetInner(input) {
    var collector = createCollector();
    if (!isPlainObject(input)) {
      collector.add('$', '数据根节点必须是 JSON 对象。');
      return fail(collector.errors(), collector.count());
    }
    checkKeys(input, ROOT_KEYS, '$', collector);

    if (typeof input.schemaVersion !== 'string') {
      collector.add('$.schemaVersion', '缺少版本号；当前仅支持 "1.0"。');
    } else if (input.schemaVersion !== SCHEMA_VERSION) {
      collector.add('$.schemaVersion', '不支持的数据格式版本 "' + truncate(input.schemaVersion, 24) + '"；当前仅支持 "1.0"。');
    }

    var meta = validateMeta(input.meta, collector);
    var taskValidation = validateTasks(input.tasks, collector);
    var logValidation = validateLogs(input.logs, collector);
    var sampleOut = validateResources(input.resources, collector);
    validateReferences(taskValidation, logValidation, collector, meta);
    validateCollectionConsistency(meta, taskValidation, sampleOut, collector);
    validateW07Closure(meta, taskValidation, sampleOut, collector);

    if (collector.hasErrors()) {
      return fail(collector.errors(), collector.count());
    }

    return {
      ok: true,
      dataset: {
        schemaVersion: SCHEMA_VERSION,
        meta: meta,
        tasks: taskValidation.entries.map(function (entry) {
          return entry.task;
        }),
        logs: logValidation.entries.map(function (entry) {
          return entry.entry;
        }),
        resources: { samples: sampleOut }
      }
    };
  }

  function validateDataset(input) {
    try {
      return validateDatasetInner(input);
    } catch (error) {
      return fail([{ path: '$', message: '数据校验发生意外错误，已停止加载并保留当前数据。' }], 1);
    }
  }

  function validateCollectionConsistency(meta, taskValidation, sampleOut, collector) {
    if (!meta) return;
    var collection = meta.collection || null;
    var monitor = meta.monitor || null;
    var w07 = meta.w07 || null;
    var entries = taskValidation.entries || [];
    var i;
    if (w07) {
      if (collection || monitor) {
        collector.add('$.meta.w07', '与 meta.collection / meta.monitor 互斥：W07 统一回执不能混入 W04/W05 采集或监控元数据。');
      }
      return;
    }
    if (collection && monitor) {
      collector.add('$.meta.monitor', '与 meta.collection 互斥：同一回执不能同时是 W04 采集与 W05 实时监控。');
      return;
    }
    if (collection) {
      var expectedSource = COLLECTION_TARGET_SOURCES[collection.target];
      if (expectedSource && meta.source !== expectedSource) {
        collector.add('$.meta.source', '与 meta.collection.target 矛盾：' + collection.target +
          ' 回执的 source 必须为 "' + expectedSource + '"（真实 W 单测为 redacted-local，受控合成夹具为 synthetic）。');
      }
      if (entries.length === 0) {
        collector.add('$.meta.collection', 'W 采集回执至少需要一个 W 线任务。');
      }
      for (i = 0; i < entries.length; i += 1) {
        if (entries[i].task.line !== 'W') {
          collector.add(entries[i].path + '.line', '与 meta.collection 矛盾：W 采集回执的所有任务线别必须为 "W"，不可混入 A/R/H/iOS。');
        }
      }
      return;
    }
    if (monitor) {
      if (meta.source !== 'redacted-local') {
        collector.add('$.meta.source', '与 meta.monitor 矛盾：W05 实时监控快照的 source 必须为 "redacted-local"（真实本机受控监控）。');
      }
      if (entries.length === 0) {
        collector.add('$.meta.monitor', 'W05 监控快照至少需要一个 W 线任务。');
      }
      for (i = 0; i < entries.length; i += 1) {
        if (entries[i].task.line !== 'W') {
          collector.add(entries[i].path + '.line', '与 meta.monitor 矛盾：W05 监控快照的所有任务线别必须为 "W"，不可混入 A/R/H/iOS。');
        }
      }
      var snapshotCount = Array.isArray(sampleOut) ? sampleOut.length : 0;
      if (monitor.snapshotSampleCount !== snapshotCount) {
        collector.add('$.meta.monitor.snapshotSampleCount', '必须等于 resources.samples 数量（' + snapshotCount + '）。');
      }
      if (monitor.sampleCount < monitor.snapshotSampleCount) {
        collector.add('$.meta.monitor.sampleCount', '原始样本数不能小于快照样本数。');
      }
      var shouldDownsample = monitor.sampleCount > monitor.snapshotSampleCount;
      if (monitor.downsampled !== shouldDownsample) {
        collector.add('$.meta.monitor.downsampled', '必须与 sampleCount > snapshotSampleCount 一致。');
      }
      if (monitor.downsampled && monitor.downsamplePolicy !== 'preserve-first-last-peaks-gap-fill') {
        collector.add('$.meta.monitor.downsamplePolicy', '下采样时必须为 "preserve-first-last-peaks-gap-fill"。');
      }
      if (!monitor.downsampled && monitor.downsamplePolicy !== 'none') {
        collector.add('$.meta.monitor.downsamplePolicy', '未下采样时必须为 "none"。');
      }
      return;
    }
    for (i = 0; i < entries.length; i += 1) {
      if (entries[i].task.line === 'W') {
        collector.add(entries[i].path + '.line', 'W 线任务必须附带 meta.collection 或 meta.monitor（W04/W05 元数据），不可与普通数据混用。');
      }
    }
  }

  function utf8ByteLength(text) {
    if (typeof TextEncoder !== 'undefined') {
      return new TextEncoder().encode(text).length;
    }
    return unescape(encodeURIComponent(text)).length;
  }

  function checkFileBasics(name, size, options) {
    var maxBytes = options && Number.isFinite(options.maxBytes) ? options.maxBytes : MAX_FILE_BYTES;
    var errors = [];
    if (typeof name !== 'string' || !/\.json$/i.test(name)) {
      errors.push({ path: 'file', message: '仅支持 .json 文件，当前文件未读取。' });
    }
    if (typeof size !== 'number' || !Number.isFinite(size) || size < 0) {
      errors.push({ path: 'file', message: '无法读取文件大小，已拒绝加载。' });
    } else if (size > maxBytes) {
      errors.push({ path: 'file', message: '文件超过 1 MiB 上限，已拒绝读取。' });
    }
    if (errors.length) return fail(errors, errors.length);
    return { ok: true };
  }

  function parseDatasetText(text, options) {
    var maxBytes = options && Number.isFinite(options.maxBytes) ? options.maxBytes : MAX_FILE_BYTES;
    if (typeof text !== 'string') {
      return fail([{ path: 'file', message: '文件内容无法读取为文本。' }], 1);
    }
    if (utf8ByteLength(text) > maxBytes) {
      return fail([{ path: 'file', message: '文件内容超过 1 MiB 上限，已拒绝读取。' }], 1);
    }
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var parsed;
    try {
      parsed = JSON.parse(source);
    } catch (error) {
      var detail = error && error.message ? truncate(error.message, 120) : '语法错误';
      return fail([{ path: '$', message: 'JSON 解析失败：' + detail }], 1);
    }
    return validateDataset(parsed);
  }

  function defaultFilters() {
    return { line: 'all', status: 'all', query: '' };
  }

  function normalizeFilters(filters) {
    var f = isPlainObject(filters) ? filters : {};
    var line = f.line === 'all' || f.line === 'W' || includes(LINES, f.line) ? f.line : 'all';
    var status = f.status === 'all' || includes(TASK_STATUSES, f.status) ? f.status : 'all';
    var query = typeof f.query === 'string' ? f.query.trim().slice(0, 80) : '';
    return { line: line, status: status, query: query };
  }

  function searchableText(task) {
    var chunks = [task.id, task.title, task.summary, task.line, task.sourceLine];
    var i;
    for (i = 0; i < task.tags.length; i += 1) chunks.push(task.tags[i]);
    for (i = 0; i < task.tests.length; i += 1) chunks.push(task.tests[i].name);
    for (i = 0; i < task.failures.length; i += 1) {
      chunks.push(task.failures[i].reason);
      chunks.push(task.failures[i].location);
    }
    return chunks.join('\n').toLowerCase();
  }

  function filterTasks(dataset, filters) {
    var f = normalizeFilters(filters);
    var query = f.query.toLowerCase();
    return dataset.tasks.filter(function (task) {
      if (f.line !== 'all' && task.line !== f.line) return false;
      if (f.status !== 'all' && task.status !== f.status) return false;
      if (query && searchableText(task).indexOf(query) === -1) return false;
      return true;
    });
  }

  function reconcileSelection(dataset, filters, selectedTaskId) {
    var visible = filterTasks(dataset, filters);
    if (typeof selectedTaskId === 'string') {
      for (var i = 0; i < visible.length; i += 1) {
        if (visible[i].id === selectedTaskId) return selectedTaskId;
      }
    }
    return visible.length ? visible[0].id : null;
  }

  function compareLogs(a, b) {
    var ta = Date.parse(a.at);
    var tb = Date.parse(b.at);
    if (ta !== tb) return ta - tb;
    if (a.id < b.id) return -1;
    if (a.id > b.id) return 1;
    return 0;
  }

  function getVisibleLogs(dataset, filters, selectedTaskId, scope) {
    if (scope === 'global') {
      return dataset.logs.slice().sort(compareLogs);
    }
    var visible = filterTasks(dataset, filters);
    var allowed = {};
    var i;
    if (scope === 'task') {
      if (!selectedTaskId) return [];
      var selectedVisible = false;
      for (i = 0; i < visible.length; i += 1) {
        if (visible[i].id === selectedTaskId) {
          selectedVisible = true;
          break;
        }
      }
      if (!selectedVisible) return [];
      allowed[selectedTaskId] = true;
    } else if (scope === 'all') {
      for (i = 0; i < visible.length; i += 1) allowed[visible[i].id] = true;
    } else {
      return [];
    }
    return dataset.logs.filter(function (entry) {
      return hasOwn(allowed, entry.taskId);
    }).slice().sort(compareLogs);
  }

  function locateFailure(dataset, taskId, failureId) {
    var task = null;
    var i;
    for (i = 0; i < dataset.tasks.length; i += 1) {
      if (dataset.tasks[i].id === taskId) {
        task = dataset.tasks[i];
        break;
      }
    }
    if (!task) return null;
    var failure = null;
    for (i = 0; i < task.failures.length; i += 1) {
      if (task.failures[i].id === failureId) {
        failure = task.failures[i];
        break;
      }
    }
    if (!failure) return null;
    var test = null;
    for (i = 0; i < task.tests.length; i += 1) {
      if (task.tests[i].id === failure.testId) {
        test = task.tests[i];
        break;
      }
    }
    if (!test || test.status !== 'failed') return null;
    var log = null;
    for (i = 0; i < dataset.logs.length; i += 1) {
      if (dataset.logs[i].id === failure.logId) {
        log = dataset.logs[i];
        break;
      }
    }
    if (!log || log.taskId !== taskId) return null;
    return { task: task, test: test, failure: failure, log: log };
  }

  function findFailureByLog(dataset, logId) {
    var i;
    var j;
    for (i = 0; i < dataset.tasks.length; i += 1) {
      var task = dataset.tasks[i];
      for (j = 0; j < task.failures.length; j += 1) {
        var failure = task.failures[j];
        if (failure.logId !== logId) continue;
        var test = null;
        for (var k = 0; k < task.tests.length; k += 1) {
          if (task.tests[k].id === failure.testId) {
            test = task.tests[k];
            break;
          }
        }
        var log = null;
        for (var l = 0; l < dataset.logs.length; l += 1) {
          if (dataset.logs[l].id === logId) {
            log = dataset.logs[l];
            break;
          }
        }
        if (test && log && log.taskId === task.id) {
          return { task: task, test: test, failure: failure, log: log };
        }
      }
    }
    return null;
  }

  function parseTimeMs(iso) {
    if (typeof iso !== 'string') return NaN;
    var ms = Date.parse(iso);
    return Number.isFinite(ms) ? ms : NaN;
  }

  function normalizeDiagnosisWindow(minutes) {
    return includes(DIAGNOSIS_WINDOW_OPTIONS, minutes) ? minutes : DEFAULT_DIAGNOSIS_WINDOW;
  }

  function buildTimeWindow(anchorAt, windowMinutes) {
    var anchorMs = parseTimeMs(anchorAt);
    if (!Number.isFinite(anchorMs)) return null;
    var minutes = typeof windowMinutes === 'number' && Number.isFinite(windowMinutes) && windowMinutes > 0
      ? windowMinutes
      : DEFAULT_DIAGNOSIS_WINDOW;
    var halfMs = minutes * 60000;
    return {
      anchorAt: anchorAt,
      anchorMs: anchorMs,
      minutes: minutes,
      startMs: anchorMs - halfMs,
      endMs: anchorMs + halfMs
    };
  }

  function sortSamplesByTime(samples) {
    return samples.map(function (sample, index) {
      return { sample: sample, index: index, ms: parseTimeMs(sample.at) };
    }).sort(function (a, b) {
      if (a.ms !== b.ms) return a.ms - b.ms;
      return a.index - b.index;
    }).map(function (entry) {
      return entry.sample;
    });
  }

  function findResourcePeak(samples, metric) {
    if (!Array.isArray(samples) || samples.length === 0) return null;
    var field = metric === 'cpu' ? 'cpuPct' : (metric === 'memory' ? 'memoryMB' : null);
    if (!field) return null;
    var sorted = sortSamplesByTime(samples);
    var best = sorted[0];
    for (var i = 1; i < sorted.length; i += 1) {
      if (sorted[i][field] > best[field]) best = sorted[i];
    }
    return {
      index: samples.indexOf(best),
      sample: best,
      value: best[field]
    };
  }

  function selectSamplesInWindow(samples, window) {
    if (!window || !Array.isArray(samples)) return [];
    return sortSamplesByTime(samples).filter(function (sample) {
      var ms = parseTimeMs(sample.at);
      return Number.isFinite(ms) && ms >= window.startMs && ms <= window.endMs;
    });
  }

  function findNearestSample(samples, anchorMs) {
    if (!Array.isArray(samples) || samples.length === 0 || !Number.isFinite(anchorMs)) return null;
    var sorted = sortSamplesByTime(samples);
    var best = null;
    for (var i = 0; i < sorted.length; i += 1) {
      var ms = parseTimeMs(sorted[i].at);
      if (!Number.isFinite(ms)) continue;
      var deltaMs = ms - anchorMs;
      if (!best || Math.abs(deltaMs) < Math.abs(best.deltaMs)) {
        best = { sample: sorted[i], ms: ms, deltaMs: deltaMs };
      }
    }
    return best;
  }

  function getDiagnosisResources(dataset, diagnosis) {
    var samples = dataset.resources.samples;
    var mode = diagnosis && diagnosis.mode === 'window' ? 'window' : 'full';
    if (mode === 'full') {
      var allSamples = sortSamplesByTime(samples);
      return {
        mode: 'full',
        window: null,
        anchorMs: null,
        samples: allSamples,
        summary: summarizeResources(allSamples),
        nearest: null
      };
    }
    var window = buildTimeWindow(diagnosis.anchorAt, diagnosis.windowMinutes);
    if (!window) {
      return {
        mode: 'window',
        window: null,
        anchorMs: null,
        samples: [],
        summary: null,
        nearest: null
      };
    }
    var selected = selectSamplesInWindow(samples, window);
    return {
      mode: 'window',
      window: window,
      anchorMs: window.anchorMs,
      samples: selected,
      summary: summarizeResources(selected),
      nearest: findNearestSample(samples, window.anchorMs)
    };
  }

  function countLogsByLevel(logs) {
    var counts = { error: 0, warn: 0, info: 0, debug: 0 };
    for (var i = 0; i < logs.length; i += 1) {
      if (hasOwn(counts, logs[i].level)) counts[logs[i].level] += 1;
    }
    return counts;
  }

  function getDiagnosisLogs(dataset, filters, selectedTaskId, diagnosis) {
    var d = diagnosis || {};
    var requestedScope = includes(DIAGNOSIS_LOG_SCOPES, d.logScope) ? d.logScope : 'filtered';
    var sortedLogs = dataset.logs.slice().sort(compareLogs);
    var scopeLogs;
    var i;
    if (requestedScope === 'global') {
      scopeLogs = sortedLogs;
    } else if (requestedScope === 'task') {
      scopeLogs = selectedTaskId ? sortedLogs.filter(function (entry) {
        return entry.taskId === selectedTaskId;
      }) : [];
    } else {
      var visible = filterTasks(dataset, filters);
      var allowed = {};
      for (i = 0; i < visible.length; i += 1) allowed[visible[i].id] = true;
      scopeLogs = sortedLogs.filter(function (entry) {
        return hasOwn(allowed, entry.taskId);
      });
    }

    var mode = d.mode === 'window' ? 'window' : 'full';
    var window = null;
    var timeScoped = scopeLogs;
    if (mode === 'window') {
      window = buildTimeWindow(d.anchorAt, d.windowMinutes);
      if (!window) {
        timeScoped = [];
      } else {
        timeScoped = scopeLogs.filter(function (entry) {
          var ms = parseTimeMs(entry.at);
          return Number.isFinite(ms) && ms >= window.startMs && ms <= window.endMs;
        });
      }
    }

    var level = d.logLevel === 'all' || includes(LOG_LEVELS, d.logLevel) ? d.logLevel : 'all';
    var query = typeof d.query === 'string' ? d.query.trim().slice(0, 80) : '';
    var queryLower = query.toLowerCase();
    var taskTitleById = {};
    for (i = 0; i < dataset.tasks.length; i += 1) taskTitleById[dataset.tasks[i].id] = dataset.tasks[i].title;
    var filtered = timeScoped.filter(function (entry) {
      if (level !== 'all' && entry.level !== level) return false;
      if (!queryLower) return true;
      var haystack = [
        entry.id,
        entry.taskId,
        entry.testId || '',
        entry.level,
        entry.message,
        entry.location || '',
        taskTitleById[entry.taskId] || ''
      ].join('\n').toLowerCase();
      return haystack.indexOf(queryLower) !== -1;
    });

    return {
      mode: mode,
      window: window,
      scope: requestedScope,
      logs: filtered,
      timeScopedCount: timeScoped.length,
      totalInScope: scopeLogs.length,
      levelCounts: countLogsByLevel(timeScoped),
      filteredLevelCounts: countLogsByLevel(filtered),
      level: level,
      query: query,
      timeScopedAll: timeScoped
    };
  }

  function summarizeDataset(dataset) {
    var tasksByLine = { A: 0, R: 0, H: 0, iOS: 0 };
    var tasksByStatus = { queued: 0, running: 0, passed: 0, failed: 0, blocked: 0 };
    var testsByStatus = { passed: 0, failed: 0, running: 0, skipped: 0 };
    var i;
    var j;
    for (i = 0; i < dataset.tasks.length; i += 1) {
      var task = dataset.tasks[i];
      if (hasOwn(tasksByLine, task.line)) tasksByLine[task.line] += 1;
      else if (task.line === 'W') tasksByLine.W = (tasksByLine.W || 0) + 1;
      if (hasOwn(tasksByStatus, task.status)) tasksByStatus[task.status] += 1;
      for (j = 0; j < task.tests.length; j += 1) {
        var status = task.tests[j].status;
        if (hasOwn(testsByStatus, status)) testsByStatus[status] += 1;
      }
    }
    var decided = testsByStatus.passed + testsByStatus.failed;
    var passRate = decided > 0 ? Math.round((testsByStatus.passed / decided) * 100) : null;
    return {
      tasksTotal: dataset.tasks.length,
      tasksByLine: tasksByLine,
      tasksByStatus: tasksByStatus,
      testsTotal: testsByStatus.passed + testsByStatus.failed + testsByStatus.running + testsByStatus.skipped,
      testsByStatus: testsByStatus,
      passRate: passRate,
      logsTotal: dataset.logs.length
    };
  }

  function summarizeResources(samples) {
    if (!Array.isArray(samples) || samples.length === 0) return null;
    var sorted = samples.slice().sort(function (a, b) {
      return Date.parse(a.at) - Date.parse(b.at);
    });
    var cpuValues = [];
    var memoryValues = [];
    var i;
    for (i = 0; i < sorted.length; i += 1) {
      cpuValues.push(sorted[i].cpuPct);
      memoryValues.push(sorted[i].memoryMB);
    }
    function metric(values) {
      var min = values[0];
      var max = values[0];
      var sum = 0;
      for (var k = 0; k < values.length; k += 1) {
        if (values[k] < min) min = values[k];
        if (values[k] > max) max = values[k];
        sum += values[k];
      }
      return {
        latest: values[values.length - 1],
        min: min,
        max: max,
        avg: sum / values.length
      };
    }
    return {
      count: sorted.length,
      startAt: sorted[0].at,
      endAt: sorted[sorted.length - 1].at,
      cpu: metric(cpuValues),
      memory: metric(memoryValues)
    };
  }

  function formatNumber(value, maxFractionDigits) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    var digits = typeof maxFractionDigits === 'number' ? maxFractionDigits : 1;
    try {
      return new Intl.NumberFormat('zh-CN', { maximumFractionDigits: digits }).format(value);
    } catch (error) {
      return String(value);
    }
  }

  function zonedParts(iso, timeZone) {
    var date = new Date(iso);
    if (!Number.isFinite(date.getTime())) return null;
    try {
      var parts = new Intl.DateTimeFormat('zh-CN', {
        timeZone: timeZone || 'UTC',
        year: 'numeric',
        month: '2-digit',
        day: '2-digit',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        hourCycle: 'h23'
      }).formatToParts(date);
      var map = {};
      for (var i = 0; i < parts.length; i += 1) {
        if (parts[i].type !== 'literal') map[parts[i].type] = parts[i].value;
      }
      return map;
    } catch (error) {
      return null;
    }
  }

  function formatDateTime(iso, timeZone) {
    var parts = zonedParts(iso, timeZone);
    if (!parts) return typeof iso === 'string' ? iso : '—';
    return parts.year + '-' + parts.month + '-' + parts.day + ' ' + parts.hour + ':' + parts.minute;
  }

  function formatDateTimeSeconds(iso, timeZone) {
    var parts = zonedParts(iso, timeZone);
    if (!parts) return typeof iso === 'string' ? iso : '—';
    return parts.year + '-' + parts.month + '-' + parts.day + ' ' + parts.hour + ':' + parts.minute + ':' + parts.second;
  }

  function formatTimeShort(iso, timeZone) {
    var parts = zonedParts(iso, timeZone);
    if (!parts) return typeof iso === 'string' ? iso : '—';
    return parts.hour + ':' + parts.minute;
  }

  function formatTimeSeconds(iso, timeZone) {
    var parts = zonedParts(iso, timeZone);
    if (!parts) return typeof iso === 'string' ? iso : '—';
    return parts.hour + ':' + parts.minute + ':' + parts.second;
  }

  function formatRelativeTime(deltaMs) {
    if (typeof deltaMs !== 'number' || !Number.isFinite(deltaMs)) return '—';
    if (deltaMs === 0) return '同刻';
    var direction = deltaMs < 0 ? '早 ' : '晚 ';
    var abs = Math.abs(deltaMs);
    if (abs < 1000) return direction + abs + ' 毫秒';
    var totalSeconds = Math.round(abs / 1000);
    if (totalSeconds < 60) return direction + totalSeconds + ' 秒';
    var totalMinutes = Math.floor(totalSeconds / 60);
    var seconds = totalSeconds % 60;
    if (totalMinutes < 60) {
      return direction + totalMinutes + ' 分' + (seconds ? ' ' + seconds + ' 秒' : '');
    }
    var hours = Math.floor(totalMinutes / 60);
    var minutes = totalMinutes % 60;
    if (hours < 24) {
      return direction + hours + ' 小时' + (minutes ? ' ' + minutes + ' 分' : '');
    }
    var days = Math.floor(hours / 24);
    var remainingHours = hours % 24;
    return direction + days + ' 天' + (remainingHours ? ' ' + remainingHours + ' 小时' : '');
  }

  function formatDuration(ms, status) {
    if (status === 'running' && (!ms || ms <= 0)) return '运行中';
    if (status === 'skipped' && (!ms || ms <= 0)) return '已跳过';
    if (typeof ms !== 'number' || !Number.isFinite(ms) || ms <= 0) return '0 ms';
    if (ms < 1000) return formatNumber(ms, 0) + ' ms';
    return formatNumber(ms / 1000, 2) + ' s';
  }

  function canonicalStringify(value) {
    if (value === null || value === undefined) return 'null';
    var type = typeof value;
    if (type === 'number') {
      if (!Number.isFinite(value)) return 'null';
      return JSON.stringify(value === 0 ? 0 : value);
    }
    if (type === 'boolean' || type === 'string') return JSON.stringify(value);
    if (Array.isArray(value)) {
      return '[' + value.map(function (item) {
        return canonicalStringify(item);
      }).join(',') + ']';
    }
    if (type === 'object') {
      var keys = Object.keys(value).sort();
      return '{' + keys.map(function (key) {
        return JSON.stringify(key) + ':' + canonicalStringify(value[key]);
      }).join(',') + '}';
    }
    return 'null';
  }

  function fingerprintDataset(dataset) {
    var tasks = dataset.tasks.map(function (task) {
      return {
        id: task.id,
        line: task.line,
        title: task.title,
        status: task.status,
        updatedAt: task.updatedAt,
        summary: task.summary,
        tags: task.tags.slice(),
        tests: task.tests.map(function (test) {
          return {
            id: test.id,
            name: test.name,
            status: test.status,
            durationMs: test.durationMs,
            summary: test.summary
          };
        }).sort(function (a, b) {
          return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
        }),
        failures: task.failures.map(function (failure) {
          return {
            id: failure.id,
            testId: failure.testId,
            logId: failure.logId,
            location: failure.location,
            reason: failure.reason
          };
        }).sort(function (a, b) {
          return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
        })
      };
    }).sort(function (a, b) {
      return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
    });
    var logs = dataset.logs.map(function (entry) {
      return {
        id: entry.id,
        taskId: entry.taskId,
        testId: entry.testId,
        at: entry.at,
        level: entry.level,
        message: entry.message,
        location: entry.location
      };
    }).sort(function (a, b) {
      var delta = parseTimeMs(a.at) - parseTimeMs(b.at);
      if (delta !== 0) return delta;
      return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
    });
    var samples = dataset.resources.samples.map(function (sample) {
      return { at: sample.at, cpuPct: sample.cpuPct, memoryMB: sample.memoryMB };
    }).sort(function (a, b) {
      return parseTimeMs(a.at) - parseTimeMs(b.at);
    });
    var metaFingerprint = {
      title: dataset.meta.title,
      source: dataset.meta.source,
      generatedAt: dataset.meta.generatedAt,
      timezone: dataset.meta.timezone,
      note: dataset.meta.note
    };
    if (dataset.meta.collection) {
      metaFingerprint.collection = {
        line: dataset.meta.collection.line,
        tool: dataset.meta.collection.tool,
        target: dataset.meta.collection.target,
        scope: dataset.meta.collection.scope,
        cpuBasis: dataset.meta.collection.cpuBasis,
        rssUnit: dataset.meta.collection.rssUnit,
        logicalCpus: dataset.meta.collection.logicalCpus,
        sampleIntervalMs: dataset.meta.collection.sampleIntervalMs,
        timeoutMs: dataset.meta.collection.timeoutMs
      };
    }
    if (dataset.meta.monitor) {
      var m = dataset.meta.monitor;
      metaFingerprint.monitor = {
        line: m.line,
        tool: m.tool,
        target: m.target,
        scope: m.scope,
        cpuBasis: m.cpuBasis,
        rssUnit: m.rssUnit,
        logicalCpus: m.logicalCpus,
        intervalMs: m.intervalMs,
        startedAt: m.startedAt,
        endedAt: m.endedAt,
        durationMs: m.durationMs,
        status: m.status,
        complete: m.complete,
        thresholds: { cpuPct: m.thresholds.cpuPct, memoryMB: m.thresholds.memoryMB },
        sampleCount: m.sampleCount,
        snapshotSampleCount: m.snapshotSampleCount,
        downsampled: m.downsampled,
        downsamplePolicy: m.downsamplePolicy,
        anomalyCount: m.anomalyCount,
        pauseCount: m.pauseCount,
        rawSamplesSha256: m.rawSamplesSha256
      };
    }
    return canonicalStringify({
      schemaVersion: dataset.schemaVersion,
      meta: metaFingerprint,
      tasks: tasks,
      logs: logs,
      samples: samples
    });
  }

  function runIdentity(dataset) {
    return dataset.meta.title + '\u0000' + String(parseTimeMs(dataset.meta.generatedAt)) +
      '\u0000' + dataset.meta.timezone + '\u0000' + dataset.meta.source;
  }

  function normalizeCompareRules(rawRules) {
    var raw = isPlainObject(rawRules) ? rawRules : {};
    var out = {};
    Object.keys(DEFAULT_COMPARE_RULES).forEach(function (key) {
      var limits = COMPARE_RULE_LIMITS[key];
      var value = raw[key];
      if (typeof value === 'number' && Number.isFinite(value) && value >= limits.min && value <= limits.max) {
        out[key] = value === 0 ? 0 : value;
      } else {
        out[key] = DEFAULT_COMPARE_RULES[key];
      }
    });
    return out;
  }

  function numericTolerance(a, b) {
    var scale = 1;
    if (typeof a === 'number' && Number.isFinite(a)) scale = Math.max(scale, Math.abs(a));
    if (typeof b === 'number' && Number.isFinite(b)) scale = Math.max(scale, Math.abs(b));
    return NUMERIC_REL_TOLERANCE * scale;
  }

  function robustCompareNumbers(a, b) {
    if (typeof a !== 'number' || !Number.isFinite(a) || typeof b !== 'number' || !Number.isFinite(b)) return null;
    if (Math.abs(a - b) <= numericTolerance(a, b)) return 0;
    return a > b ? 1 : -1;
  }

  function robustPositive(value) {
    return robustCompareNumbers(value, 0) === 1;
  }

  function robustAtLeast(a, b) {
    var comparison = robustCompareNumbers(a, b);
    return comparison === 0 || comparison === 1;
  }

  function getResourceMetrics(samples) {
    var empty = {
      sampleCount: 0,
      startAt: null,
      endAt: null,
      spanMs: null,
      spanMinutes: null,
      relativeOffsetsMs: [],
      cpuAvg: null,
      cpuPeak: null,
      cpuMin: null,
      memoryPeak: null,
      memoryMin: null
    };
    if (!Array.isArray(samples) || samples.length === 0) return empty;
    var sorted = sortSamplesByTime(samples);
    var startMs = parseTimeMs(sorted[0].at);
    var endMs = parseTimeMs(sorted[sorted.length - 1].at);
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs)) return empty;
    var cpuMin = Infinity;
    var cpuPeak = -Infinity;
    var memoryMin = Infinity;
    var memoryPeak = -Infinity;
    var cpuSum = 0;
    var cpuCompensation = 0;
    var offsets = [];
    for (var i = 0; i < sorted.length; i += 1) {
      var sample = sorted[i];
      var ms = parseTimeMs(sample.at);
      if (!Number.isFinite(ms) || typeof sample.cpuPct !== 'number' || !Number.isFinite(sample.cpuPct) ||
        typeof sample.memoryMB !== 'number' || !Number.isFinite(sample.memoryMB)) {
        return empty;
      }
      cpuMin = Math.min(cpuMin, sample.cpuPct);
      cpuPeak = Math.max(cpuPeak, sample.cpuPct);
      memoryMin = Math.min(memoryMin, sample.memoryMB);
      memoryPeak = Math.max(memoryPeak, sample.memoryMB);
      var nextCpuSum = cpuSum + sample.cpuPct;
      if (Math.abs(cpuSum) >= Math.abs(sample.cpuPct)) {
        cpuCompensation += (cpuSum - nextCpuSum) + sample.cpuPct;
      } else {
        cpuCompensation += (sample.cpuPct - nextCpuSum) + cpuSum;
      }
      cpuSum = nextCpuSum;
      offsets.push(ms - startMs);
    }
    return {
      sampleCount: sorted.length,
      startAt: sorted[0].at,
      endAt: sorted[sorted.length - 1].at,
      spanMs: endMs - startMs,
      spanMinutes: (endMs - startMs) / 60000,
      relativeOffsetsMs: offsets,
      cpuAvg: (cpuSum + cpuCompensation) / sorted.length,
      cpuPeak: cpuPeak,
      cpuMin: cpuMin,
      memoryPeak: memoryPeak,
      memoryMin: memoryMin
    };
  }

  function sameOffsets(a, b) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (var i = 0; i < a.length; i += 1) {
      if (a[i] !== b[i]) return false;
    }
    return true;
  }

  function compareResourceRuns(baselineDataset, candidateDataset, rawRules) {
    var rules = normalizeCompareRules(rawRules);
    var baseline = getResourceMetrics(baselineDataset.resources.samples);
    var candidate = getResourceMetrics(candidateDataset.resources.samples);
    var hasBothSamples = baseline.sampleCount > 0 && candidate.sampleCount > 0;
    var mismatchReasons = [];
    var comparable = false;
    if (!hasBothSamples) {
      if (baseline.sampleCount === 0 && candidate.sampleCount === 0) {
        mismatchReasons.push('双方均无采样');
      } else if (baseline.sampleCount === 0) {
        mismatchReasons.push('基线无采样');
      } else {
        mismatchReasons.push('候选无采样');
      }
    } else {
      if (baseline.sampleCount !== candidate.sampleCount) {
        mismatchReasons.push('样本点数不同（' + baseline.sampleCount + ' vs ' + candidate.sampleCount + '）');
      }
      if (baseline.spanMs !== candidate.spanMs) {
        var baselineSpanText = baseline.spanMs < 60000
          ? formatNumber(baseline.spanMs, 0) + ' 毫秒'
          : formatNumber(baseline.spanMinutes, 1) + ' 分';
        var candidateSpanText = candidate.spanMs < 60000
          ? formatNumber(candidate.spanMs, 0) + ' 毫秒'
          : formatNumber(candidate.spanMinutes, 1) + ' 分';
        mismatchReasons.push('采样跨度不同（' + baselineSpanText + ' vs ' + candidateSpanText + '）');
      }
      if (baseline.sampleCount === candidate.sampleCount && !sameOffsets(baseline.relativeOffsetsMs, candidate.relativeOffsetsMs)) {
        mismatchReasons.push('相对采样时刻不一致');
      }
    }
    var baseCollection = baselineDataset.meta && baselineDataset.meta.collection ? baselineDataset.meta.collection : null;
    var candCollection = candidateDataset.meta && candidateDataset.meta.collection ? candidateDataset.meta.collection : null;
    var baseMonitor = baselineDataset.meta && baselineDataset.meta.monitor ? baselineDataset.meta.monitor : null;
    var candMonitor = candidateDataset.meta && candidateDataset.meta.monitor ? candidateDataset.meta.monitor : null;
    var baseKind = baseCollection ? 'collection' : (baseMonitor ? 'monitor' : null);
    var candKind = candCollection ? 'collection' : (candMonitor ? 'monitor' : null);
    var collectionChecked = !!(baseKind || candKind);
    if (collectionChecked) {
      if (!baseKind || !candKind) {
        if (baseCollection || candCollection) {
          mismatchReasons.push('采集口径不一致（仅' + (baseCollection ? '基线' : '候选') + '为 W04 本地采集）');
        } else {
          mismatchReasons.push('采集口径不一致（仅' + (baseMonitor ? '基线' : '候选') + '为 W05 实时监控）');
        }
      } else if (baseKind !== candKind) {
        mismatchReasons.push('采集口径不一致（基线与候选分别为 ' +
          (baseKind === 'collection' ? 'W04 本地采集' : 'W05 实时监控') + ' 与 ' +
          (candKind === 'collection' ? 'W04 本地采集' : 'W05 实时监控') + '）');
      } else if (baseKind === 'collection') {
        if (baseCollection.tool !== candCollection.tool) {
          mismatchReasons.push('采集工具不同（' + baseCollection.tool + ' vs ' + candCollection.tool + '）');
        }
        if (baseCollection.line !== candCollection.line) {
          mismatchReasons.push('采集线别不同（' + baseCollection.line + ' vs ' + candCollection.line + '）');
        }
        if (baseCollection.target !== candCollection.target) {
          mismatchReasons.push('采集目标不同（' + baseCollection.target + ' vs ' + candCollection.target + '）');
        }
        if (baseCollection.scope !== candCollection.scope) {
          mismatchReasons.push('采集范围不同（' + baseCollection.scope + ' vs ' + candCollection.scope + '）');
        }
        if (baseCollection.cpuBasis !== candCollection.cpuBasis) {
          mismatchReasons.push('CPU 基准不同（' + baseCollection.cpuBasis + ' vs ' + candCollection.cpuBasis + '）');
        }
        if (baseCollection.rssUnit !== candCollection.rssUnit) {
          mismatchReasons.push('内存单位不同（' + baseCollection.rssUnit + ' vs ' + candCollection.rssUnit + '）');
        }
        if (baseCollection.logicalCpus !== candCollection.logicalCpus) {
          mismatchReasons.push('逻辑核数不同（' + baseCollection.logicalCpus + ' vs ' + candCollection.logicalCpus + '）');
        }
        if (baseCollection.sampleIntervalMs !== candCollection.sampleIntervalMs) {
          mismatchReasons.push('采样间隔不同（' + formatNumber(baseCollection.sampleIntervalMs, 0) + ' ms vs ' + formatNumber(candCollection.sampleIntervalMs, 0) + ' ms）');
        }
        if (baseCollection.timeoutMs !== candCollection.timeoutMs) {
          mismatchReasons.push('采样超时配置不同（' + formatNumber(baseCollection.timeoutMs, 0) + ' ms vs ' + formatNumber(candCollection.timeoutMs, 0) + ' ms）');
        }
        if (baselineDataset.meta.source !== candidateDataset.meta.source) {
          mismatchReasons.push('数据来源不同（' + baselineDataset.meta.source + ' vs ' + candidateDataset.meta.source + '）');
        }
      } else {
        if (baseMonitor.tool !== candMonitor.tool) {
          mismatchReasons.push('采集工具不同（' + baseMonitor.tool + ' vs ' + candMonitor.tool + '）');
        }
        if (baseMonitor.line !== candMonitor.line) {
          mismatchReasons.push('采集线别不同（' + baseMonitor.line + ' vs ' + candMonitor.line + '）');
        }
        if (baseMonitor.target !== candMonitor.target) {
          mismatchReasons.push('采集目标不同（' + baseMonitor.target + ' vs ' + candMonitor.target + '）');
        }
        if (baseMonitor.scope !== candMonitor.scope) {
          mismatchReasons.push('采集范围不同（' + baseMonitor.scope + ' vs ' + candMonitor.scope + '）');
        }
        if (baseMonitor.cpuBasis !== candMonitor.cpuBasis) {
          mismatchReasons.push('CPU 基准不同（' + baseMonitor.cpuBasis + ' vs ' + candMonitor.cpuBasis + '）');
        }
        if (baseMonitor.rssUnit !== candMonitor.rssUnit) {
          mismatchReasons.push('内存单位不同（' + baseMonitor.rssUnit + ' vs ' + candMonitor.rssUnit + '）');
        }
        if (baseMonitor.logicalCpus !== candMonitor.logicalCpus) {
          mismatchReasons.push('逻辑核数不同（' + baseMonitor.logicalCpus + ' vs ' + candMonitor.logicalCpus + '）');
        }
        if (baseMonitor.intervalMs !== candMonitor.intervalMs) {
          mismatchReasons.push('采样间隔不同（' + formatNumber(baseMonitor.intervalMs, 0) + ' ms vs ' + formatNumber(candMonitor.intervalMs, 0) + ' ms）');
        }
        if (baseMonitor.thresholds.cpuPct !== candMonitor.thresholds.cpuPct ||
            baseMonitor.thresholds.memoryMB !== candMonitor.thresholds.memoryMB) {
          mismatchReasons.push('监控阈值不同（CPU ≥ ' + formatNumber(baseMonitor.thresholds.cpuPct, 1) + '% / RSS ≥ ' +
            formatNumber(baseMonitor.thresholds.memoryMB, 1) + ' MB vs CPU ≥ ' +
            formatNumber(candMonitor.thresholds.cpuPct, 1) + '% / RSS ≥ ' +
            formatNumber(candMonitor.thresholds.memoryMB, 1) + ' MB）');
        }
        if (baseMonitor.downsamplePolicy !== candMonitor.downsamplePolicy) {
          mismatchReasons.push('下采样策略不同（' + baseMonitor.downsamplePolicy + ' vs ' + candMonitor.downsamplePolicy + '）');
        }
        var baseMonitorIncomplete = baseMonitor.complete !== true ||
          (baseMonitor.status !== 'limit-reached' && baseMonitor.status !== 'completed');
        var candMonitorIncomplete = candMonitor.complete !== true ||
          (candMonitor.status !== 'limit-reached' && candMonitor.status !== 'completed');
        if (baseMonitorIncomplete || candMonitorIncomplete) {
          mismatchReasons.push('监控会话不完整（基线 status=' + baseMonitor.status + ', complete=' + baseMonitor.complete +
            ' vs 候选 status=' + candMonitor.status + ', complete=' + candMonitor.complete + '），不可作完整会话资源异常判定');
        }
        if (baseMonitor.pauseCount > 0 || candMonitor.pauseCount > 0) {
          mismatchReasons.push('监控会话含暂停（基线 ' + baseMonitor.pauseCount + ' 次 vs 候选 ' + candMonitor.pauseCount +
            ' 次），采样不连续，不可作连续会话资源异常判定');
        }
        if (baseMonitor.sampleCount !== candMonitor.sampleCount) {
          mismatchReasons.push('监控原始样本数不同（' + baseMonitor.sampleCount + ' vs ' + candMonitor.sampleCount + '）');
        }
        var baseMonitorDownsampled = baseMonitor.downsampled === true ||
          baseMonitor.downsamplePolicy !== 'none' || baseMonitor.sampleCount > baseMonitor.snapshotSampleCount;
        var candMonitorDownsampled = candMonitor.downsampled === true ||
          candMonitor.downsamplePolicy !== 'none' || candMonitor.sampleCount > candMonitor.snapshotSampleCount;
        if (baseMonitorDownsampled || candMonitorDownsampled) {
          mismatchReasons.push('保峰下采样快照均值仅代表快照统计范围（基线 ' +
            baseMonitor.snapshotSampleCount + '/' + baseMonitor.sampleCount + ' 点' +
            (baseMonitorDownsampled ? '，策略 ' + baseMonitor.downsamplePolicy : '，全量') +
            ' vs 候选 ' + candMonitor.snapshotSampleCount + '/' + candMonitor.sampleCount + ' 点' +
            (candMonitorDownsampled ? '，策略 ' + candMonitor.downsamplePolicy : '，全量') +
            '），不代表全程真均值，不作异常判定');
        }
        if (baselineDataset.meta.source !== candidateDataset.meta.source) {
          mismatchReasons.push('数据来源不同（' + baselineDataset.meta.source + ' vs ' + candidateDataset.meta.source + '）');
        }
      }
    }
    function describeMonitorScope(monitor, snapshotPoints) {
      if (!monitor) {
        return {
          monitor: false,
          snapshotPoints: snapshotPoints,
          rawSampleCount: null,
          downsampled: false,
          downsamplePolicy: null,
          meanScope: 'legacy-snapshot',
          status: null,
          complete: null,
          pauseCount: null,
          completeFullSession: false
        };
      }
      var downsampled = monitor.downsampled === true ||
        monitor.downsamplePolicy !== 'none' || monitor.sampleCount > monitor.snapshotSampleCount;
      var completeFull = monitor.complete === true &&
        (monitor.status === 'limit-reached' || monitor.status === 'completed') &&
        monitor.pauseCount === 0 && !downsampled;
      return {
        monitor: true,
        snapshotPoints: snapshotPoints,
        rawSampleCount: monitor.sampleCount,
        downsampled: downsampled,
        downsamplePolicy: monitor.downsamplePolicy,
        meanScope: downsampled ? 'snapshot-downsampled' : (completeFull ? 'full-session' : 'snapshot-partial'),
        status: monitor.status,
        complete: monitor.complete,
        pauseCount: monitor.pauseCount,
        completeFullSession: completeFull
      };
    }
    var baseMonitorScope = describeMonitorScope(baseMonitor, baseline.sampleCount);
    var candMonitorScope = describeMonitorScope(candMonitor, candidate.sampleCount);
    var monitorScope = {
      anyMonitor: !!(baseMonitor || candMonitor),
      anyDownsampled: baseMonitorScope.downsampled || candMonitorScope.downsampled,
      anyIncomplete: !!(baseMonitor && !baseMonitorScope.completeFullSession) ||
        !!(candMonitor && !candMonitorScope.completeFullSession),
      anyPaused: !!(baseMonitor && baseMonitor.pauseCount > 0) ||
        !!(candMonitor && candMonitor.pauseCount > 0),
      baseline: baseMonitorScope,
      candidate: candMonitorScope,
      fullSessionMeansComparable: baseMonitorScope.completeFullSession &&
        candMonitorScope.completeFullSession &&
        baseKind === 'monitor' && candKind === 'monitor' &&
        baseMonitorScope.rawSampleCount === candMonitorScope.rawSampleCount
    };
    comparable = hasBothSamples && mismatchReasons.length === 0;
    var cpuAvgDeltaPp = hasBothSamples ? candidate.cpuAvg - baseline.cpuAvg : null;
    var cpuPeakDeltaPp = hasBothSamples ? candidate.cpuPeak - baseline.cpuPeak : null;
    var memoryPeakDeltaMB = hasBothSamples ? candidate.memoryPeak - baseline.memoryPeak : null;
    var memoryRelativeApplicable = hasBothSamples && baseline.memoryPeak > 0;
    var memoryPeakDeltaPct = memoryRelativeApplicable
      ? ((candidate.memoryPeak - baseline.memoryPeak) / baseline.memoryPeak) * 100
      : null;
    var cpuAvgAbnormal = comparable && cpuAvgDeltaPp !== null && robustPositive(cpuAvgDeltaPp) &&
      robustAtLeast(cpuAvgDeltaPp, rules.cpuAvgDeltaPp);
    var cpuPeakAbnormal = comparable && cpuPeakDeltaPp !== null && robustPositive(cpuPeakDeltaPp) &&
      robustAtLeast(cpuPeakDeltaPp, rules.cpuPeakDeltaPp);
    var memoryPeakAbnormal = comparable && memoryRelativeApplicable &&
      memoryPeakDeltaMB !== null && memoryPeakDeltaPct !== null &&
      robustPositive(memoryPeakDeltaMB) &&
      robustAtLeast(memoryPeakDeltaPct, rules.memoryPeakPct);
    return {
      rules: rules,
      metrics: { baseline: baseline, candidate: candidate },
      hasBothSamples: hasBothSamples,
      comparable: comparable,
      collectionChecked: collectionChecked,
      monitorChecked: !!(baseMonitor || candMonitor),
      monitorScope: monitorScope,
      mismatchReasons: mismatchReasons,
      memoryRelativeApplicable: memoryRelativeApplicable,
      cpuAvgDeltaPp: cpuAvgDeltaPp,
      cpuPeakDeltaPp: cpuPeakDeltaPp,
      memoryPeakDeltaMB: memoryPeakDeltaMB,
      memoryPeakDeltaPct: memoryPeakDeltaPct,
      cpuAvgAbnormal: cpuAvgAbnormal,
      cpuPeakAbnormal: cpuPeakAbnormal,
      memoryPeakAbnormal: memoryPeakAbnormal,
      anyAbnormal: cpuAvgAbnormal || cpuPeakAbnormal || memoryPeakAbnormal
    };
  }

  function locateTestFailure(dataset, taskId, testId) {
    var task = null;
    var i;
    for (i = 0; i < dataset.tasks.length; i += 1) {
      if (dataset.tasks[i].id === taskId) {
        task = dataset.tasks[i];
        break;
      }
    }
    if (!task) return null;
    var test = null;
    for (i = 0; i < task.tests.length; i += 1) {
      if (task.tests[i].id === testId) {
        test = task.tests[i];
        break;
      }
    }
    if (!test) return null;
    var failure = null;
    for (i = 0; i < task.failures.length; i += 1) {
      if (task.failures[i].testId === testId) {
        failure = task.failures[i];
        break;
      }
    }
    var log = null;
    if (failure) {
      for (i = 0; i < dataset.logs.length; i += 1) {
        if (dataset.logs[i].id === failure.logId && dataset.logs[i].taskId === task.id) {
          log = dataset.logs[i];
          break;
        }
      }
    }
    return { task: task, test: test, failure: failure, log: log };
  }

  function sideRecord(task, test, located) {
    var failure = located && located.failure ? located.failure : null;
    var log = located && located.log ? located.log : null;
    return {
      status: test.status,
      durationMs: test.durationMs,
      testName: test.name,
      taskTitle: task.title,
      failureId: failure ? failure.id : null,
      logId: log ? log.id : null
    };
  }

  function buildNonComparableNote(baseStatus, candStatus) {
    var baseLabel = TEST_STATUS_LABELS[baseStatus] || baseStatus;
    var candLabel = TEST_STATUS_LABELS[candStatus] || candStatus;
    if ((baseStatus === 'running' || baseStatus === 'skipped') && (candStatus === 'running' || candStatus === 'skipped')) {
      return '基线与候选均为跳过/运行中，不可比较。';
    }
    if (baseStatus === 'running' || baseStatus === 'skipped') {
      return '基线' + baseLabel + '、候选' + candLabel + '：基线不可比较' +
        (candStatus === 'failed' ? '，候选失败仅作提示。' : '，不判为恢复或改善。');
    }
    return '基线' + baseLabel + '、候选' + candLabel + '：候选不可比较' +
      (baseStatus === 'failed' ? '，不判为恢复。' : '，不判为退化。');
  }

  function isMonitorDataset(dataset) {
    return !!(dataset && dataset.meta && dataset.meta.monitor && dataset.meta.monitor.line === 'W');
  }

  function w07LineMap(dataset) {
    if (!dataset || !dataset.meta || !dataset.meta.w07) return null;
    var map = Object.create(null);
    dataset.meta.w07.lines.forEach(function (line) { map[line.line] = line; });
    return map;
  }

  function w07CompareLineCompatibility(baseMap, candMap, line) {
    if (!baseMap && !candMap) return null;
    if (!baseMap || !candMap) {
      return { comparable: false, reason: 'w07-non-w07-mismatch', reasons: ['w07-non-w07-mismatch'] };
    }
    var base = baseMap[line];
    var cand = candMap[line];
    if (!base || !cand) return { comparable: false, reason: 'missing-line-metadata' };
    var reasons = [];
    if (w07LineAttribution(base) !== w07LineAttribution(cand)) reasons.push('attribution-changed');
    if (base.sourceType !== cand.sourceType) reasons.push('source-type-changed');
    if (base.sourceType === 'unavailable' || cand.sourceType === 'unavailable') reasons.push('unavailable-source');
    if (base.sourceType === 'synthetic' || cand.sourceType === 'synthetic') reasons.push('synthetic-protocol');
    if (base.targetKind !== cand.targetKind) reasons.push('target-kind-changed');
    if (base.profile !== cand.profile) reasons.push('profile-changed');
    if (base.version.adapterVersion !== cand.version.adapterVersion) reasons.push('adapter-version-changed');
    if (base.version.targetHash !== cand.version.targetHash ||
        base.version.targetVersion !== cand.version.targetVersion) reasons.push('target-version-changed');
    if (base.status === 'incomplete' || cand.status === 'incomplete') reasons.push('incomplete-round');
    var unique = [];
    reasons.forEach(function (reason) { if (unique.indexOf(reason) === -1) unique.push(reason); });
    return { comparable: unique.length === 0, reason: unique.length ? unique.join(',') : null, reasons: unique };
  }

  function compareDatasets(baselineDataset, candidateDataset, rawRules) {
    var rules = normalizeCompareRules(rawRules);
    var baseMonitorDataset = isMonitorDataset(baselineDataset);
    var candMonitorDataset = isMonitorDataset(candidateDataset);
    var baseW07Map = w07LineMap(baselineDataset);
    var candW07Map = w07LineMap(candidateDataset);
    var monitorDurationNote = 'W05 实时监控会话时长仅展示，不参与明显变慢判定（会话时长非单测耗时）';
    var entries = Object.create(null);
    var keys = [];
    var baseTaskIds = Object.create(null);
    var candTaskIds = Object.create(null);
    baselineDataset.tasks.forEach(function (task) { baseTaskIds[task.id] = true; });
    candidateDataset.tasks.forEach(function (task) { candTaskIds[task.id] = true; });
    function collect(dataset, side) {
      dataset.tasks.forEach(function (task) {
        task.tests.forEach(function (test) {
          var key = task.id + '\u0000' + test.id;
          if (!hasOwn(entries, key)) {
            entries[key] = {
              taskId: task.id,
              testId: test.id,
              baseTask: null,
              candTask: null,
              baseTest: null,
              candTest: null,
              baseLocated: null,
              candLocated: null
            };
            keys.push(key);
          }
          var entry = entries[key];
          if (side === 'base') {
            entry.baseTask = task;
            entry.baseTest = test;
            entry.baseLocated = locateTestFailure(dataset, task.id, test.id);
          } else {
            entry.candTask = task;
            entry.candTest = test;
            entry.candLocated = locateTestFailure(dataset, task.id, test.id);
          }
        });
      });
    }
    collect(baselineDataset, 'base');
    collect(candidateDataset, 'cand');

    var priority = {};
    COMPARE_CATEGORY_ORDER.forEach(function (category, index) {
      priority[category] = index;
    });
    var rows = keys.map(function (key) {
      var entry = entries[key];
      var task = entry.candTask || entry.baseTask;
      var test = entry.candTest || entry.baseTest;
      var baseline = entry.baseTest ? sideRecord(entry.baseTask, entry.baseTest, entry.baseLocated) : null;
      var candidate = entry.candTest ? sideRecord(entry.candTask, entry.candTest, entry.candLocated) : null;
      var presence = baseline && candidate ? 'both' : (baseline ? 'baseline-only' : 'candidate-only');
      var presenceKind = null;
      if (presence === 'baseline-only') presenceKind = hasOwn(candTaskIds, entry.taskId) ? 'test' : 'task';
      if (presence === 'candidate-only') presenceKind = hasOwn(baseTaskIds, entry.taskId) ? 'test' : 'task';
      var durationDeltaMs = null;
      var durationDeltaPct = null;
      var baseMonitorTask = !!(entry.baseTask && entry.baseTask.line === 'W' && baseMonitorDataset);
      var candMonitorTask = !!(entry.candTask && entry.candTask.line === 'W' && candMonitorDataset);
      var monitorSession = baseMonitorTask || candMonitorTask;
      var bothTimed = baseline && candidate &&
        (baseline.status === 'passed' || baseline.status === 'failed') &&
        (candidate.status === 'passed' || candidate.status === 'failed') &&
        Number.isFinite(baseline.durationMs) && Number.isFinite(candidate.durationMs);
      if (bothTimed) {
        durationDeltaMs = candidate.durationMs - baseline.durationMs;
        durationDeltaPct = baseline.durationMs > 0 ? (durationDeltaMs / baseline.durationMs) * 100 : null;
      }
      var category = null;
      var note = '';
      var slower = false;
      var w07Compat = w07CompareLineCompatibility(baseW07Map, candW07Map, task.line);
      if (w07Compat && !w07Compat.comparable && presence === 'both') {
        category = 'non_comparable';
        note = 'W07 条件不可比（' + w07Compat.reason + '）：不作新增失败、恢复或明显变慢判定。';
      } else if (presence === 'baseline-only') {
        category = 'missing';
        note = '仅基线存在（' + (presenceKind === 'task' ? '缺失任务' : '缺失测试') + '），不参与恢复或改善统计。';
      } else if (presence === 'candidate-only') {
        category = 'added';
        note = '仅候选存在（' + (presenceKind === 'task' ? '新增任务' : '新增测试') + '），不参与退化统计。';
      } else if (baseline.status === 'passed' && candidate.status === 'failed') {
        category = 'new_failed';
      } else if (baseline.status === 'failed' && candidate.status === 'failed') {
        category = 'persistent_failed';
      } else if (baseline.status === 'failed' && candidate.status === 'passed') {
        category = 'recovered';
      } else if (baseline.status === 'passed' && candidate.status === 'passed') {
        var slowerByDuration = baseline.durationMs > 0 &&
          durationDeltaMs !== null && durationDeltaPct !== null &&
          Number.isFinite(durationDeltaMs) && Number.isFinite(durationDeltaPct) &&
          robustPositive(durationDeltaMs) &&
          robustAtLeast(durationDeltaMs, rules.durationSlowerAbsMs) &&
          robustAtLeast(durationDeltaPct, rules.durationSlowerPct);
        if (monitorSession) {
          slower = false;
          category = 'unchanged';
          note = monitorDurationNote + '；资源均值仅按快照统计范围解读。';
        } else {
          slower = slowerByDuration;
          category = slower ? 'slower' : 'unchanged';
        }
      } else {
        category = 'non_comparable';
        note = buildNonComparableNote(baseline.status, candidate.status);
      }
      if (monitorSession && category !== 'unchanged') {
        note = note ? note + ' ' + monitorDurationNote + '。' : monitorDurationNote + '。';
      }
      return {
        key: entry.taskId + '::' + entry.testId,
        taskId: entry.taskId,
        testId: entry.testId,
        line: task.line,
        sourceLine: task.sourceLine || task.line,
        taskTitle: task.title,
        testName: test.name,
        baseline: baseline,
        candidate: candidate,
        presence: presence,
        presenceKind: presenceKind,
        category: category,
        categoryLabel: COMPARE_CATEGORY_LABELS[category] || category,
        note: note,
        slower: slower,
        durationDeltaMs: durationDeltaMs,
        durationDeltaPct: durationDeltaPct,
        monitorSession: monitorSession,
        durationRegressionExcluded: monitorSession,
        durationBasisNote: monitorSession ? monitorDurationNote : ''
      };
    });
    rows.sort(function (a, b) {
      var pa = priority[a.category];
      var pb = priority[b.category];
      if (pa !== pb) return pa - pb;
      var ka = a.taskId + '\u0000' + a.testId;
      var kb = b.taskId + '\u0000' + b.testId;
      return ka < kb ? -1 : (ka > kb ? 1 : 0);
    });
    var counts = {
      total: rows.length,
      new_failed: 0,
      persistent_failed: 0,
      recovered: 0,
      slower: 0,
      unchanged: 0,
      added: 0,
      missing: 0,
      non_comparable: 0,
      regressions: 0
    };
    rows.forEach(function (row) {
      counts[row.category] += 1;
    });
    counts.regressions = counts.new_failed + counts.slower;
    return {
      rules: rules,
      resources: compareResourceRuns(baselineDataset, candidateDataset, rules),
      tests: rows,
      counts: counts
    };
  }

  function defaultCompareFilters() {
    return { category: 'all', line: 'all', query: '' };
  }

  function normalizeCompareFilters(filters) {
    var raw = isPlainObject(filters) ? filters : {};
    var category = includes(COMPARE_CATEGORIES, raw.category) ? raw.category : 'all';
    var line = raw.line === 'all' || raw.line === 'W' || includes(LINES, raw.line) ? raw.line : 'all';
    var query = typeof raw.query === 'string' ? raw.query.trim().slice(0, 80) : '';
    return { category: category, line: line, query: query };
  }

  function filterCompareResults(rows, filters) {
    var normalized = normalizeCompareFilters(filters);
    var query = normalized.query.toLowerCase();
    return rows.filter(function (row) {
      if (normalized.category !== 'all' && row.category !== normalized.category) return false;
      if (normalized.line !== 'all' && row.line !== normalized.line) return false;
      if (!query) return true;
      var parts = [
        row.taskId, row.testId, row.taskTitle, row.testName, row.line, row.sourceLine,
        row.category, row.categoryLabel, row.note
      ];
      if (row.baseline) {
        parts.push(row.baseline.status, row.baseline.failureId || '', row.baseline.logId || '');
      }
      if (row.candidate) {
        parts.push(row.candidate.status, row.candidate.failureId || '', row.candidate.logId || '');
      }
      return parts.join(' ').toLowerCase().indexOf(query) !== -1;
    });
  }

  function validateRunBatchMetas(entries) {
    var stored = [];
    var totalCount = 0;
    function add(path, message) {
      totalCount += 1;
      if (stored.length < 12) stored.push({ path: path, message: message });
    }
    if (!Array.isArray(entries) || entries.length === 0) {
      return {
        ok: false,
        errors: [{ path: 'batch', message: '未选择任何运行 JSON 文件，未载入。' }],
        errorCount: 1,
        totalBytes: 0
      };
    }
    if (entries.length < 2) {
      add('batch', '一次至少选择 2 份运行 JSON（当前 ' + entries.length + ' 份），未载入。');
    }
    if (entries.length > MAX_COMPARE_RUNS) {
      add('batch', '一次最多选择 ' + MAX_COMPARE_RUNS + ' 份运行 JSON（当前 ' + entries.length + ' 份），未载入。');
    }
    var totalBytes = 0;
    var allSizesKnown = true;
    entries.forEach(function (entry, index) {
      var name = entry && typeof entry.name === 'string' && entry.name ? entry.name : '文件 ' + (index + 1);
      var size = entry ? entry.size : NaN;
      if (typeof size === 'number' && Number.isFinite(size) && size >= 0) {
        totalBytes += size;
      } else {
        allSizesKnown = false;
        add(name, '无法读取文件大小，已拒绝加载。');
      }
      if (entries.length <= MAX_COMPARE_RUNS) {
        var basics = checkFileBasics(name, size);
        if (!basics.ok) {
          basics.errors.forEach(function (err) {
            add(name, err.message);
          });
        }
      }
    });
    if (allSizesKnown && totalBytes > MAX_COMPARE_TOTAL_BYTES) {
      add('batch', '所选文件总大小超过 4 MiB 上限（' + formatNumber(totalBytes / 1048576, 2) + ' MiB），未载入。');
    }
    return {
      ok: totalCount === 0,
      errors: stored,
      errorCount: totalCount,
      totalBytes: allSizesKnown ? totalBytes : null
    };
  }

  function parseRunBatch(entries) {
    var basic = validateRunBatchMetas(entries);
    if (!basic.ok) return basic;
    var stored = [];
    var totalCount = 0;
    var parsed = [];
    var totalTextBytes = 0;
    function add(path, message) {
      totalCount += 1;
      if (stored.length < 30) stored.push({ path: path, message: message });
    }
    entries.forEach(function (entry) {
      var name = entry && typeof entry.name === 'string' ? entry.name : '文件';
      if (!entry || typeof entry.text !== 'string') {
        add(name, '文件内容无法读取为文本。');
        return;
      }
      var bytes = utf8ByteLength(entry.text);
      totalTextBytes += bytes;
      var result = parseDatasetText(entry.text);
      if (!result.ok) {
        result.errors.forEach(function (err) {
          var label = err.path === '$' ? '数据' : (err.path === 'file' ? '文件' : err.path);
          add(name, label + '：' + err.message);
        });
        if (result.errorCount > result.errors.length) {
          totalCount += result.errorCount - result.errors.length;
        }
        return;
      }
      parsed.push({
        name: name,
        size: entry.size,
        bytes: bytes,
        dataset: result.dataset,
        fingerprint: fingerprintDataset(result.dataset),
        identity: runIdentity(result.dataset)
      });
    });
    if (totalTextBytes > MAX_COMPARE_TOTAL_BYTES) {
      add('batch', '所选文件文本总大小超过 4 MiB 上限（' + formatNumber(totalTextBytes / 1048576, 2) + ' MiB），未载入。');
    }
    if (totalCount > 0) {
      return { ok: false, errors: stored, errorCount: totalCount, totalBytes: totalTextBytes };
    }
    var byFingerprint = Object.create(null);
    var byIdentity = Object.create(null);
    parsed.forEach(function (entry) {
      var alreadyDuplicate = false;
      if (hasOwn(byFingerprint, entry.fingerprint)) {
        add(entry.name, '与 ' + byFingerprint[entry.fingerprint] + ' 内容重复，未载入。');
        alreadyDuplicate = true;
      } else {
        byFingerprint[entry.fingerprint] = entry.name;
      }
      if (!alreadyDuplicate) {
        if (hasOwn(byIdentity, entry.identity)) {
          add(entry.name, '与 ' + byIdentity[entry.identity] + ' 的标题与生成时间相同，未载入。');
        } else {
          byIdentity[entry.identity] = entry.name;
        }
      }
    });
    if (totalCount > 0) {
      return { ok: false, errors: stored, errorCount: totalCount, totalBytes: totalTextBytes };
    }
    return { ok: true, entries: parsed, totalBytes: totalTextBytes };
  }

  /* ===== W06 可视化调试与自动诊断报告（纯逻辑、确定性、白名单重建） ===== */
  var W06_REPORT_FORMAT = 'u-aetheria-w06-diagnostic-report';
  var W06_REPORT_VERSION = '1.0';
  var W06_EVENT_CATEGORIES = Object.freeze([
    'failure', 'error_log', 'warn_log', 'resource_anomaly', 'resource_peak', 'monitor_state'
  ]);
  var W06_EVENT_LABELS = Object.freeze({
    failure: '失败 / 阻塞',
    error_log: '错误日志',
    warn_log: '警告日志',
    resource_anomaly: '资源阈值命中',
    resource_peak: '资源峰值',
    monitor_state: '监控状态'
  });
  var W06_EVENT_ORDER = Object.freeze({
    failure: 0, error_log: 1, warn_log: 2, resource_anomaly: 3, resource_peak: 4, monitor_state: 5
  });
  var W06_CONFIDENCE_LABELS = Object.freeze({ high: '高', medium: '中', low: '低' });
  var W06_SEVERITY_LABELS = Object.freeze({ error: '错误', warning: '警告', info: '信息', ok: '正常' });
  var W06_FILTER_LINES = Object.freeze(['all', 'A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W']);

  function w06Pad(value, width) {
    var text = String(value);
    while (text.length < width) text = '0' + text;
    return text;
  }

  function w06CompareText(a, b) {
    var sa = String(a);
    var sb = String(b);
    return sa < sb ? -1 : (sa > sb ? 1 : 0);
  }

  function w06Num(value, digits) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    var places = typeof digits === 'number' ? digits : 0;
    var rounded = Number(value.toFixed(places));
    return String(Object.is(rounded, -0) ? 0 : rounded);
  }

  function w06UtcIso(ms) {
    var date = new Date(ms);
    if (!Number.isFinite(date.getTime())) return '1970-01-01T00:00:00.000Z';
    return date.toISOString();
  }

  function w06LocalTime(iso, timezone) {
    try {
      var base = formatDateTimeSeconds(iso, timezone);
      var ms = new Date(iso).getUTCMilliseconds();
      return base + '.' + w06Pad(ms, 3);
    } catch (error) {
      return w06UtcIso(parseTimeMs(iso));
    }
  }

  function w06SnapshotKind(dataset) {
    if (dataset && dataset.meta && dataset.meta.monitor) return 'w05-monitor';
    if (dataset && dataset.meta && dataset.meta.collection) return 'w04-collection';
    if (dataset && dataset.meta && dataset.meta.source === 'synthetic') return 'synthetic';
    return 'redacted-local';
  }

  function w06SnapshotKindLabel(kind) {
    if (kind === 'w05-monitor') return 'W05 实时监控快照';
    if (kind === 'w04-collection') return 'W04 本地采集回执';
    if (kind === 'synthetic') return '合成样例快照';
    return '本地脱敏快照';
  }

  function w06SourceLabel(source) {
    if (source === 'synthetic') return '合成样例';
    if (source === 'redacted-local') return '本地脱敏回执 / 快照';
    return '未知来源';
  }

  function w06LineLabel(line) {
    if (line === 'W') return 'W 监控';
    if (line === 'GLOBAL') return '全局资源';
    return line || '未知线别';
  }

  function w06Key(taskId, testId) {
    return String(taskId) + '\u0000' + String(testId);
  }

  function normalizeW06Filters(raw) {
    var f = isPlainObject(raw) ? raw : {};
    var category = (f.category === 'all' || includes(W06_EVENT_CATEGORIES, f.category)) ? f.category : 'all';
    var line = (f.line === 'all' || includes(W06_FILTER_LINES, f.line)) ? f.line : 'all';
    var taskId = (typeof f.taskId === 'string' && f.taskId.length > 0 && f.taskId.length <= LIMITS.idLength)
      ? f.taskId
      : null;
    return { category: category, line: line, taskId: taskId };
  }

  function w06BuildAliasContext(dataset) {
    var taskAliasById = new Map();
    var testAliasByKey = new Map();
    var failureAliasById = new Map();
    var tasksById = new Map();
    var testsByKey = new Map();
    var failuresByRawId = new Map();
    var w07GapTaskIds = new Set();
    if (dataset.meta && dataset.meta.w07) {
      dataset.meta.w07.lines.forEach(function (line) {
        if (line.sourceType === 'unavailable' || line.status === 'not-run' || w07LineAttribution(line) === 'unavailable') {
          w07GapTaskIds.add(line.targetId);
        }
      });
    }
    var tasksSorted = dataset.tasks.slice().sort(function (a, b) {
      return w06CompareText(a.id, b.id);
    });
    tasksSorted.forEach(function (task, taskIndex) {
      tasksById.set(task.id, task);
      var taskAlias = '任务-' + w06Pad(taskIndex + 1, 2);
      taskAliasById.set(task.id, taskAlias);
      var testsSorted = task.tests.slice().sort(function (a, b) {
        return w06CompareText(a.id, b.id);
      });
      testsSorted.forEach(function (test, testIndex) {
        var testAlias = '测试-' + w06Pad(taskIndex + 1, 2) + '-' + w06Pad(testIndex + 1, 2);
        testAliasByKey.set(w06Key(task.id, test.id), testAlias);
        testsByKey.set(w06Key(task.id, test.id), { task: task, test: test, alias: testAlias });
      });
      var failuresSorted = task.failures.slice().sort(function (a, b) {
        return w06CompareText(a.id, b.id);
      });
      failuresSorted.forEach(function (failure, failureIndex) {
        var failureAlias = '失败-' + w06Pad(taskIndex + 1, 2) + '-' + w06Pad(failureIndex + 1, 2);
        failureAliasById.set(failure.id, failureAlias);
        failuresByRawId.set(failure.id, { task: task, failure: failure, alias: failureAlias });
      });
    });
    var logsById = new Map();
    dataset.logs.forEach(function (entry) { logsById.set(entry.id, entry); });
    var logAliasById = new Map();
    var logEntries = dataset.logs.map(function (entry, index) {
      return { entry: entry, index: index, ms: parseTimeMs(entry.at) };
    }).sort(function (a, b) {
      if (a.ms !== b.ms) return a.ms - b.ms;
      return w06CompareText(a.entry.id, b.entry.id) || (a.index - b.index);
    });
    logEntries.forEach(function (item, index) {
      item.alias = '日志-' + w06Pad(index + 1, 3);
      logAliasById.set(item.entry.id, item.alias);
    });
    var sampleAliasByIndex = new Map();
    var sampleEntries = dataset.resources.samples.map(function (sample, index) {
      return { sample: sample, index: index, ms: parseTimeMs(sample.at), order: 0 };
    }).sort(function (a, b) {
      if (a.ms !== b.ms) return a.ms - b.ms;
      return a.index - b.index;
    });
    sampleEntries.forEach(function (item, order) {
      item.order = order;
      item.alias = '采样-' + w06Pad(order + 1, 3);
      sampleAliasByIndex.set(item.index, item.alias);
    });
    return {
      tasksSorted: tasksSorted,
      tasksById: tasksById,
      taskAliasById: taskAliasById,
      testsByKey: testsByKey,
      testAliasByKey: testAliasByKey,
      failuresByRawId: failuresByRawId,
      failureAliasById: failureAliasById,
      logsById: logsById,
      logEntries: logEntries,
      logAliasById: logAliasById,
      sampleEntries: sampleEntries,
      sampleAliasByIndex: sampleAliasByIndex,
      w07GapTaskIds: w07GapTaskIds
    };
  }

  function w06FindPeak(sampleEntries, field) {
    var best = null;
    sampleEntries.forEach(function (entry) {
      var value = entry.sample[field];
      if (!best || value > best.value) {
        best = {
          value: value,
          at: entry.sample.at,
          atMs: entry.ms,
          alias: entry.alias,
          index: entry.index
        };
      }
    });
    return best;
  }

  function w06FindEntryPeak(entries, field) {
    var best = null;
    entries.forEach(function (entry) {
      var value = entry.sample[field];
      if (!best || value > best.value) {
        best = {
          value: value,
          at: entry.sample.at,
          atMs: entry.ms,
          alias: entry.alias,
          index: entry.index
        };
      }
    });
    return best;
  }

  function w06AnalyzeResources(dataset, ctx) {
    var monitor = dataset.meta.monitor || null;
    var collection = dataset.meta.collection || null;
    var entries = ctx.sampleEntries;
    var thresholds = monitor && monitor.thresholds
      ? { cpuPct: monitor.thresholds.cpuPct, memoryMB: monitor.thresholds.memoryMB }
      : null;
    var downsampled = !!(monitor && (
      monitor.downsampled === true ||
      monitor.downsamplePolicy !== 'none' ||
      monitor.sampleCount > monitor.snapshotSampleCount
    ));
    var incomplete = !!(monitor && (
      monitor.complete !== true ||
      (monitor.status !== 'limit-reached' && monitor.status !== 'completed')
    ));
    var paused = !!(monitor && monitor.pauseCount > 0);
    var intervalMs = monitor
      ? monitor.intervalMs
      : (collection ? collection.sampleIntervalMs : null);
    var hits = [];
    entries.forEach(function (entry) {
      entry.cpuBreach = !!thresholds && entry.sample.cpuPct >= thresholds.cpuPct;
      entry.memBreach = !!thresholds && entry.sample.memoryMB >= thresholds.memoryMB;
      entry.anyBreach = entry.cpuBreach || entry.memBreach;
      if (entry.anyBreach) hits.push(entry);
    });
    var gaps = [];
    var gapAssessment = 'insufficient';
    var gapNote = '无足够采样点，无法评估采样缺口。';
    if (entries.length >= 2) {
      if (monitor && downsampled) {
        gapAssessment = 'downsampled-unavailable';
        gapNote = '快照为下采样，采样点间隔不等，无法据此判断原始采样缺口；快照内时间差仅作展示。';
      } else if (intervalMs) {
        gapAssessment = 'available';
        var tolerance = Math.max(2 * intervalMs, intervalMs + 250);
        for (var i = 1; i < entries.length; i += 1) {
          var gap = entries[i].ms - entries[i - 1].ms;
          if (gap > tolerance) {
            gaps.push({
              startAt: entries[i - 1].sample.at,
              endAt: entries[i].sample.at,
              startMs: entries[i - 1].ms,
              endMs: entries[i].ms,
              gapMs: gap,
              expectedMs: intervalMs,
              toleranceMs: tolerance,
              missingEstimate: Math.max(1, Math.round(gap / intervalMs) - 1),
              startAlias: entries[i - 1].alias,
              endAlias: entries[i].alias
            });
          }
        }
        gapNote = '按已声明采样间隔 ' + w06Num(intervalMs, 0) + ' ms 与容差 ' + w06Num(tolerance, 0) + ' ms 检查快照内相邻采样。';
      } else {
        gapAssessment = 'heuristic';
        var diffs = [];
        for (var j = 1; j < entries.length; j += 1) diffs.push(entries[j].ms - entries[j - 1].ms);
        var sortedDiffs = diffs.slice().sort(function (a, b) { return a - b; });
        var median = sortedDiffs[Math.floor(sortedDiffs.length / 2)];
        var heuristicTolerance = Math.max(3 * median, median + 500);
        for (var k = 1; k < entries.length; k += 1) {
          var hGap = entries[k].ms - entries[k - 1].ms;
          if (hGap > heuristicTolerance) {
            gaps.push({
              startAt: entries[k - 1].sample.at,
              endAt: entries[k].sample.at,
              startMs: entries[k - 1].ms,
              endMs: entries[k].ms,
              gapMs: hGap,
              expectedMs: median,
              toleranceMs: heuristicTolerance,
              missingEstimate: Math.max(1, Math.round(hGap / Math.max(1, median)) - 1),
              startAlias: entries[k - 1].alias,
              endAlias: entries[k].alias
            });
          }
        }
        gapNote = '快照未声明采样间隔，按相邻间隔中位数 ' + w06Num(median, 0) + ' ms 启发式识别较大缺口。';
      }
    } else if (entries.length === 1) {
      gapNote = '仅有 1 个采样点，无法评估采样缺口。';
    } else {
      gapNote = '无资源采样，无法评估采样缺口。';
    }
    var clusters = [];
    if (monitor && thresholds) {
      var makeCluster = function (entriesInCluster, extra) {
        var cpuPeak = w06FindEntryPeak(entriesInCluster, 'cpuPct');
        var memPeak = w06FindEntryPeak(entriesInCluster, 'memoryMB');
        var cpuBreached = entriesInCluster.some(function (entry) { return entry.cpuBreach; });
        var memoryBreached = entriesInCluster.some(function (entry) { return entry.memBreach; });
        var eventEntry = memoryBreached ? entriesInCluster.reduce(function (best, entry) {
          return !best || entry.sample.memoryMB > best.sample.memoryMB ? entry : best;
        }, null) : entriesInCluster.reduce(function (best, entry) {
          return !best || entry.sample.cpuPct > best.sample.cpuPct ? entry : best;
        }, null);
        return Object.assign({
          downsampled: downsampled,
          boundaryCertain: !downsampled,
          metadataOnly: false,
          hitCount: entriesInCluster.length,
          snapshotPoints: entries.length,
          startAt: entriesInCluster[0].sample.at,
          endAt: entriesInCluster[entriesInCluster.length - 1].sample.at,
          startMs: entriesInCluster[0].ms,
          endMs: entriesInCluster[entriesInCluster.length - 1].ms,
          cpuPeak: cpuPeak,
          memoryPeak: memPeak,
          cpuBreached: cpuBreached,
          memoryBreached: memoryBreached,
          eventAt: eventEntry.sample.at,
          eventAtMs: eventEntry.ms,
          eventSampleIndex: eventEntry.index,
          eventSampleAlias: eventEntry.alias,
          entryAliases: entriesInCluster.map(function (entry) { return entry.alias; }),
          classification: 'snapshot-threshold-hit'
        }, extra || {});
      };
      var makeMetadataCluster = function () {
        var endedMs = parseTimeMs(monitor.endedAt);
        return {
          downsampled: downsampled,
          boundaryCertain: false,
          metadataOnly: true,
          hitCount: 0,
          snapshotPoints: entries.length,
          startAt: monitor.endedAt,
          endAt: monitor.endedAt,
          startMs: endedMs,
          endMs: endedMs,
          cpuPeak: null,
          memoryPeak: null,
          cpuBreached: false,
          memoryBreached: false,
          eventAt: monitor.endedAt,
          eventAtMs: endedMs,
          eventSampleIndex: null,
          eventSampleAlias: null,
          entryAliases: [],
          metadataAnomalyCount: monitor.anomalyCount,
          classification: 'metadata-anomaly-no-snapshot-hit'
        };
      };
      if (downsampled) {
        if (hits.length > 0) {
          clusters.push(makeCluster(hits, { metadataAnomalyCount: monitor.anomalyCount }));
        } else if (monitor.anomalyCount > 0) {
          clusters.push(makeMetadataCluster());
        }
      } else {
        var clusterTolerance = Math.max(2 * monitor.intervalMs, monitor.intervalMs + 250);
        var current = null;
        for (var h = 0; h < hits.length; h += 1) {
          var hit = hits[h];
          if (!current) {
            current = [hit];
            continue;
          }
          var prev = current[current.length - 1];
          if (hit.order === prev.order + 1 && hit.ms - prev.ms <= clusterTolerance) {
            current.push(hit);
          } else {
            clusters.push(makeCluster(current, { metadataAnomalyCount: monitor.anomalyCount }));
            current = [hit];
          }
        }
        if (current && current.length) {
          clusters.push(makeCluster(current, { metadataAnomalyCount: monitor.anomalyCount }));
        }
        if (clusters.length === 0 && monitor.anomalyCount > 0) {
          clusters.push(makeMetadataCluster());
        }
      }
    }
    return {
      monitor: monitor,
      collection: collection,
      thresholds: thresholds,
      downsampled: downsampled,
      incompleteMonitor: incomplete,
      pausedMonitor: paused,
      intervalMs: intervalMs,
      sampleEntries: entries,
      peaks: {
        cpu: w06FindPeak(entries, 'cpuPct'),
        memory: w06FindPeak(entries, 'memoryMB')
      },
      hits: hits,
      clusters: clusters,
      gaps: gaps,
      gapAssessment: gapAssessment,
      gapNote: gapNote
    };
  }

  function w06MonitorSummary(dataset, info) {
    var monitor = info.monitor;
    if (!monitor) return null;
    return {
      kind: 'w05-monitor',
      scopeLabel: '目标进程',
      cpuBasisLabel: '全逻辑核容量占比',
      rssUnitLabel: '十进制 MB',
      logicalCpus: monitor.logicalCpus,
      intervalMs: monitor.intervalMs,
      startedAt: monitor.startedAt,
      endedAt: monitor.endedAt,
      durationMs: monitor.durationMs,
      status: monitor.status,
      complete: monitor.complete,
      thresholds: info.thresholds,
      rawSampleCount: monitor.sampleCount,
      snapshotSampleCount: monitor.snapshotSampleCount,
      downsampled: info.downsampled,
      downsamplePolicy: w06DownsamplePolicyLabel(monitor.downsamplePolicy),
      anomalyCount: monitor.anomalyCount,
      pauseCount: monitor.pauseCount,
      rawSamplesSha256Present: typeof monitor.rawSamplesSha256 === 'string' && monitor.rawSamplesSha256.length === 64
    };
  }

  function w06CollectionSummary(dataset, info) {
    var collection = info.collection;
    if (!collection) return null;
    return {
      kind: 'w04-collection',
      scopeLabel: '目标测试进程',
      cpuBasisLabel: '全逻辑核容量占比',
      rssUnitLabel: '十进制 MB',
      logicalCpus: collection.logicalCpus,
      sampleIntervalMs: collection.sampleIntervalMs,
      timeoutMs: collection.timeoutMs
    };
  }

  function w06PeakThresholdInfo(metric, value, thresholds) {
    if (!thresholds) {
      return {
        thresholdStatus: 'not-configured',
        thresholdHit: null,
        threshold: null,
        thresholdBasis: '未设阈值，仅展示峰值，不作异常判定'
      };
    }
    var limit = metric === 'cpu' ? thresholds.cpuPct : thresholds.memoryMB;
    var hit = value >= limit;
    var unit = metric === 'cpu' ? '%' : ' MB';
    return {
      thresholdStatus: hit ? 'hit' : 'below',
      thresholdHit: hit,
      threshold: limit,
      thresholdBasis: hit
        ? '该指标命中阈值（≥ ' + w06Num(limit, 2) + unit + '）'
        : '该指标未命中阈值（< ' + w06Num(limit, 2) + unit + '）'
    };
  }

  function w06PeakDescription(metric, peak, info) {
    if (!peak) return '';
    var thresholdInfo = w06PeakThresholdInfo(metric, peak.value, info.thresholds);
    var unit = metric === 'cpu' ? '%' : ' MB';
    var label = metric === 'cpu' ? 'CPU' : '内存';
    var digits = metric === 'cpu' ? 4 : 2;
    return '资源峰值：' + label + ' ' + w06Num(peak.value, digits) + unit +
      '（' + peak.alias + '，' + (info.downsampled ? '下采样快照点' : '快照样本点') + '）；' +
      thresholdInfo.thresholdBasis +
      (thresholdInfo.thresholdHit ? '，另见资源阈值命中事件' : '');
  }

  function w06DownsamplePolicyLabel(policy) {
    if (policy === 'preserve-first-last-peaks-gap-fill') {
      return '保峰下采样（保留首尾、全局峰值、异常端点与间隔补点）';
    }
    if (policy === 'none') return '未下采样（全量快照）';
    return '已声明的脱敏采样策略';
  }

  function w06MonitorStatusLabel(status) {
    var labels = {
      'limit-reached': '到达时限',
      'completed': '已完成',
      'stopped': '人工停止',
      'window-closed': '窗口关闭',
      'interrupted': '被中断',
      'failed': '失败'
    };
    return labels[status] || '已声明状态';
  }

  function w06SourceSafeLabel(source) {
    if (source === 'synthetic') return '合成样例';
    if (source === 'redacted-local') return '本地脱敏回执 / 快照';
    return '已声明来源';
  }

  function w06CollectionTargetLabel(target) {
    var labels = {
      'W-UNIT': 'W 单元测试目标',
      'W-FIXTURE': 'W 受控夹具目标',
      'W-SLOW': 'W 慢速目标'
    };
    return labels[target] || '白名单 W 采集目标';
  }

  function w06MonitorTargetLabel(target) {
    if (target === 'W-MONITOR') return '白名单 W 监控目标';
    return '声明的监控目标';
  }

  function w06ScopeLabel(scope, monitorKind) {
    if (monitorKind) return scope === 'target-process' ? '目标进程' : '已声明监控范围';
    return scope === 'target-test-process' ? '目标测试进程' : '已声明采集范围';
  }

  function w06CpuBasisLabel(basis) {
    return basis === 'logical-cpu-capacity-share' ? '全逻辑核容量占比' : '已声明 CPU 口径';
  }

  function w06RssUnitLabel(unit) {
    return unit === 'mb-decimal' ? '十进制 MB' : '已声明 RSS 单位';
  }

  function w06ClusterDescription(cluster, thresholds) {
    if (cluster.metadataOnly) {
      return '监控元数据记录 ' + cluster.metadataAnomalyCount + ' 段异常；快照样本未命中当前阈值，命中点与起止边界无法由快照确定';
    }
    var parts = [];
    if (cluster.cpuBreached) {
      parts.push('CPU 峰值 ' + w06Num(cluster.cpuPeak.value, 4) + '% ≥ 阈值 ' + w06Num(thresholds.cpuPct, 2) + '%');
    }
    if (cluster.memoryBreached) {
      parts.push('内存峰值 ' + w06Num(cluster.memoryPeak.value, 2) + ' MB ≥ 阈值 ' + w06Num(thresholds.memoryMB, 2) + ' MB');
    }
    if (cluster.downsampled) {
      return '快照样本命中资源阈值（下采样）：' + parts.join('；') + '；快照命中 ' + cluster.hitCount + '/' + cluster.snapshotPoints + ' 点，真实起止边界不确定';
    }
    return '资源阈值命中（连续快照样本，' + cluster.hitCount + ' 点）：' + parts.join('；');
  }

  function buildW06DebugModel(dataset) {
    var ctx = w06BuildAliasContext(dataset);
    var timezone = dataset.meta.timezone;
    var info = w06AnalyzeResources(dataset, ctx);
    var events = [];
    function makeBaseEvent(fields) {
      var atMs = parseTimeMs(fields.at);
      if (!Number.isFinite(atMs)) atMs = 0;
      return Object.assign({
        at: w06UtcIso(atMs),
        atMs: atMs,
        atLocal: w06LocalTime(w06UtcIso(atMs), timezone),
        timezone: timezone,
        line: 'GLOBAL',
        lineLabel: w06LineLabel('GLOBAL'),
        taskRef: null,
        testRef: null,
        failureRef: null,
        logRef: null,
        sampleIndex: null,
        taskAlias: null,
        testAlias: null,
        failureAlias: null,
        logAlias: null,
        sampleAlias: null,
        isAnomaly: false,
        isPeak: false,
        metric: null,
        value: null,
        threshold: null,
        thresholdStatus: null,
        thresholdHit: null,
        thresholdBasis: null,
        timeSource: 'metadata',
        timeConfidence: 'high',
        subtype: null,
        tieKey: '',
        sameTimeCount: 1
      }, fields);
    }
    function taskEventBase(task, category, extra) {
      var base = makeBaseEvent(Object.assign({
        category: category,
        categoryLabel: W06_EVENT_LABELS[category],
        line: task.line,
        lineLabel: w06LineLabel(task.line),
        taskRef: task.id,
        taskAlias: ctx.taskAliasById.get(task.id) || '任务-未知',
        at: task.updatedAt,
        timeSource: 'task_updated_at',
        timeConfidence: 'low'
      }, extra || {}));
      base.tieKey = ctx.taskAliasById.get(task.id) + '|' + category + '|' + (base.subtype || '');
      return base;
    }
    ctx.tasksSorted.forEach(function (task) {
      var taskFailureCount = 0;
      task.failures.forEach(function (failure) {
        var log = ctx.logsById.get(failure.logId) || null;
        var located = ctx.failuresByRawId.get(failure.id);
        var testAlias = ctx.testAliasByKey.get(w06Key(task.id, failure.testId)) || null;
        var failureAlias = located ? located.alias : '失败-未知';
        var at = log ? log.at : task.updatedAt;
        var event = taskEventBase(task, 'failure', {
          at: at,
          timeSource: log ? 'failure_log' : 'task_updated_at',
          timeConfidence: log ? 'high' : 'low',
          subtype: 'failure_record',
          testRef: failure.testId,
          testAlias: testAlias,
          failureRef: failure.id,
          failureAlias: failureAlias,
          logRef: log ? log.id : null,
          logAlias: log ? ctx.logAliasById.get(log.id) || null : null,
          description: '失败记录 ' + failureAlias + '：任务 ' + (ctx.taskAliasById.get(task.id) || '任务-未知') +
            ' / 测试 ' + (testAlias || '未映射测试') + '；时间依据：' +
            (log ? '关联日志 ' + (ctx.logAliasById.get(log.id) || '日志-未知') : '任务更新时间 ' + w06UtcIso(parseTimeMs(task.updatedAt)))
        });
        event.tieKey = event.failureAlias || event.tieKey;
        events.push(event);
        taskFailureCount += 1;
      });
      if (task.status === 'failed' && taskFailureCount === 0) {
        var failedEvent = taskEventBase(task, 'failure', {
          subtype: 'task_failed',
          description: '任务状态失败：任务 ' + (ctx.taskAliasById.get(task.id) || '任务-未知') + '（无失败记录关联）'
        });
        events.push(failedEvent);
      }
      if (task.status === 'blocked' && !ctx.w07GapTaskIds.has(task.id)) {
        var blockedEvent = taskEventBase(task, 'failure', {
          subtype: 'task_blocked',
          description: '任务阻塞：任务 ' + (ctx.taskAliasById.get(task.id) || '任务-未知')
        });
        events.push(blockedEvent);
      }
    });
    ctx.logEntries.forEach(function (item) {
      var log = item.entry;
      if (log.level !== 'error' && log.level !== 'warn') return;
      var task = ctx.tasksById.get(log.taskId) || null;
      if (task && ctx.w07GapTaskIds.has(task.id)) return;
      var line = task ? task.line : 'GLOBAL';
      var category = log.level === 'error' ? 'error_log' : 'warn_log';
      var taskAlias = task ? (ctx.taskAliasById.get(task.id) || '任务-未知') : '未映射任务';
      var testAlias = log.testId ? ctx.testAliasByKey.get(w06Key(log.taskId, log.testId)) || null : null;
      var event = makeBaseEvent({
        category: category,
        categoryLabel: W06_EVENT_LABELS[category],
        line: line,
        lineLabel: w06LineLabel(line),
        at: log.at,
        timeSource: 'log',
        timeConfidence: 'high',
        subtype: log.level === 'error' ? 'error_log' : 'warn_log',
        taskRef: log.taskId,
        taskAlias: taskAlias,
        testRef: log.testId,
        testAlias: testAlias,
        logRef: log.id,
        logAlias: item.alias,
        description: (log.level === 'error' ? '错误' : '警告') + '日志 ' + item.alias + '：线别 ' +
          w06LineLabel(line) + ' · 任务 ' + taskAlias + (testAlias ? ' / 测试 ' + testAlias : '')
      });
      event.tieKey = item.alias;
      events.push(event);
    });
    info.clusters.forEach(function (cluster) {
      var line = info.monitor ? 'W' : 'GLOBAL';
      var event = makeBaseEvent({
        category: 'resource_anomaly',
        categoryLabel: W06_EVENT_LABELS.resource_anomaly,
        line: line,
        lineLabel: w06LineLabel(line),
        at: cluster.eventAt,
        timeSource: cluster.metadataOnly ? 'monitor_metadata' : 'sample',
        timeConfidence: cluster.downsampled || cluster.metadataOnly ? 'low' : (info.incompleteMonitor || info.pausedMonitor ? 'medium' : 'high'),
        subtype: cluster.metadataOnly ? 'metadata_anomaly' : 'snapshot_threshold_hit',
        sampleIndex: cluster.eventSampleIndex,
        sampleAlias: cluster.eventSampleAlias,
        isAnomaly: true,
        metric: cluster.memoryBreached ? 'memory' : (cluster.cpuBreached ? 'cpu' : null),
        value: cluster.memoryBreached && cluster.memoryPeak
          ? cluster.memoryPeak.value
          : (cluster.cpuBreached && cluster.cpuPeak ? cluster.cpuPeak.value : null),
        threshold: cluster.memoryBreached && info.thresholds
          ? info.thresholds.memoryMB
          : (cluster.cpuBreached && info.thresholds ? info.thresholds.cpuPct : null),
        description: w06ClusterDescription(cluster, info.thresholds || { cpuPct: 0, memoryMB: 0 })
      });
      event.tieKey = 'resource-anomaly|' + (cluster.eventSampleAlias || cluster.classification || '') + '|' + (event.metric || 'none');
      event.cluster = cluster;
      events.push(event);
    });
    if (info.monitor && (info.incompleteMonitor || info.pausedMonitor)) {
      var stateParts = [];
      if (info.incompleteMonitor) {
        stateParts.push('监控会话不完整（状态：' + info.monitor.status + '，complete=' + (info.monitor.complete === true ? 'true' : 'false') + '）');
      }
      if (info.pausedMonitor) {
        stateParts.push('监控会话含暂停 ' + info.monitor.pauseCount + ' 次（暂停期间不补点）');
      }
      var stateEvent = makeBaseEvent({
        category: 'monitor_state',
        categoryLabel: W06_EVENT_LABELS.monitor_state,
        line: 'W',
        lineLabel: w06LineLabel('W'),
        at: info.monitor.endedAt,
        timeSource: 'monitor_metadata',
        timeConfidence: 'high',
        subtype: info.incompleteMonitor && info.pausedMonitor ? 'incomplete_paused' : (info.incompleteMonitor ? 'incomplete' : 'paused'),
        description: stateParts.join('；')
      });
      stateEvent.tieKey = 'monitor-state|' + stateEvent.subtype;
      events.push(stateEvent);
    }
    if (info.peaks.cpu) {
      var cpuPeak = info.peaks.cpu;
      var cpuLine = info.monitor ? 'W' : 'GLOBAL';
      var cpuEvent = makeBaseEvent({
        category: 'resource_peak',
        categoryLabel: W06_EVENT_LABELS.resource_peak,
        line: cpuLine,
        lineLabel: w06LineLabel(cpuLine),
        at: cpuPeak.at,
        timeSource: 'sample',
        timeConfidence: 'high',
        subtype: 'cpu_peak',
        sampleIndex: cpuPeak.index,
        sampleAlias: cpuPeak.alias,
        isPeak: true,
        isAnomaly: !!w06PeakThresholdInfo('cpu', cpuPeak.value, info.thresholds).thresholdHit,
        metric: 'cpu',
        value: cpuPeak.value,
        threshold: info.thresholds ? info.thresholds.cpuPct : null,
        thresholdStatus: w06PeakThresholdInfo('cpu', cpuPeak.value, info.thresholds).thresholdStatus,
        thresholdHit: w06PeakThresholdInfo('cpu', cpuPeak.value, info.thresholds).thresholdHit,
        thresholdBasis: w06PeakThresholdInfo('cpu', cpuPeak.value, info.thresholds).thresholdBasis,
        description: w06PeakDescription('cpu', cpuPeak, info)
      });
      cpuEvent.tieKey = 'peak-cpu|' + cpuPeak.alias;
      events.push(cpuEvent);
    }
    if (info.peaks.memory) {
      var memPeak = info.peaks.memory;
      var memLine = info.monitor ? 'W' : 'GLOBAL';
      var memEvent = makeBaseEvent({
        category: 'resource_peak',
        categoryLabel: W06_EVENT_LABELS.resource_peak,
        line: memLine,
        lineLabel: w06LineLabel(memLine),
        at: memPeak.at,
        timeSource: 'sample',
        timeConfidence: 'high',
        subtype: 'memory_peak',
        sampleIndex: memPeak.index,
        sampleAlias: memPeak.alias,
        isPeak: true,
        isAnomaly: !!w06PeakThresholdInfo('memory', memPeak.value, info.thresholds).thresholdHit,
        metric: 'memory',
        value: memPeak.value,
        threshold: info.thresholds ? info.thresholds.memoryMB : null,
        thresholdStatus: w06PeakThresholdInfo('memory', memPeak.value, info.thresholds).thresholdStatus,
        thresholdHit: w06PeakThresholdInfo('memory', memPeak.value, info.thresholds).thresholdHit,
        thresholdBasis: w06PeakThresholdInfo('memory', memPeak.value, info.thresholds).thresholdBasis,
        description: w06PeakDescription('memory', memPeak, info)
      });
      memEvent.tieKey = 'peak-memory|' + memPeak.alias;
      events.push(memEvent);
    }
    events.sort(function (a, b) {
      if (a.atMs !== b.atMs) return a.atMs - b.atMs;
      var oa = W06_EVENT_ORDER[a.category];
      var ob = W06_EVENT_ORDER[b.category];
      if (oa !== ob) return oa - ob;
      return w06CompareText(a.tieKey, b.tieKey);
    });
    events.forEach(function (event, index) {
      event.alias = '事件-' + w06Pad(index + 1, 3);
      event.ref = event.alias;
    });
    var byMs = new Map();
    events.forEach(function (event) {
      byMs.set(event.atMs, (byMs.get(event.atMs) || 0) + 1);
    });
    events.forEach(function (event) {
      event.sameTimeCount = byMs.get(event.atMs) || 1;
    });
    var failureFallbackCount = events.filter(function (event) {
      return event.category === 'failure' && event.timeSource === 'task_updated_at';
    }).length;
    var warnLogCount = ctx.logEntries.filter(function (item) { return item.entry.level === 'warn'; }).length;
    var dataLimits = [];
    function addLimit(code, text) { dataLimits.push({ code: code, text: text }); }
    var kind = w06SnapshotKind(dataset);
    if (dataset.meta.source === 'redacted-local') {
      addLimit('redacted-local', '当前数据为本地脱敏快照，字段有限；未记录在快照中的日志、采样、环境与调用链无法从报告恢复。');
    }
    if (dataset.meta.w07) {
      var hasExternalW07 = dataset.meta.w07.lines.some(function (line) { return w07LineAttribution(line) === 'external-protocol'; });
      var hasTruncatedW07 = dataset.meta.w07.lines.some(function (line) {
        return (line.gaps || []).some(function (gap) { return gap.code === 'failure-records-truncated'; });
      });
      addLimit('w07-scope', 'W07 统一可观测性数据：仅内置 A/R/H/iOS 已观测目标套件计入真实检查；V、T、D 未接入实际生产者与 W 观测层缺口不是真实失败，已排除出失败/异常事件；外部脱敏协议不代表内置采集' +
        (hasExternalW07 ? '（本数据含外部脱敏协议）' : '') + '；不代表整线或全项目验收。');
      if (hasTruncatedW07) {
        addLimit('w07-failure-truncated', 'W07 失败数超过每任务 12 条定位上限：失败计数完整保留，仅前 12 条提供失败定位，其余失败测试未丢失但无独立 failure 记录。');
      }
    }
    if (kind === 'synthetic') {
      addLimit('synthetic', '当前数据为合成样例，仅用于体验可视化调试与报告流程，不代表真实运行状态或真实性能。');
    }
    if (kind === 'w04-collection') {
      addLimit('w04-collection', 'W04 采集回执仅覆盖白名单目标测试进程的单次局部采样，不含整机、派生进程或其他环境；范围以回执元数据为准。');
    }
    if (info.monitor) {
      if (info.downsampled) {
        addLimit('downsampled', '保峰下采样快照：' + info.monitor.snapshotSampleCount + ' 快照点 / ' +
          info.monitor.sampleCount + ' 原始样本；快照点均值与峰值仅代表快照统计范围，不是全程真均值；' +
          '快照采样间隔不等，无法据此判断原始采样是否中断，异常起止边界也无法由快照精确确定。');
      }
      if (info.incompleteMonitor) {
        addLimit('incomplete-monitor', '监控会话不完整（状态：' + info.monitor.status + '，complete=' +
          (info.monitor.complete === true ? 'true' : 'false') + '）；仅覆盖已记录片段，不能据此判断完整会话不存在异常或稳定。');
      }
      if (info.pausedMonitor) {
        addLimit('paused-monitor', '监控会话含暂停 ' + info.monitor.pauseCount +
          ' 次；暂停期间不补点，存在时间空档，资源与异常连续性判断受限。');
      }
      if (info.monitor.anomalyCount > 0 && info.monitor.anomalyCount > warnLogCount) {
        addLimit('anomaly-log-truncated', '监控元数据记录 ' + info.monitor.anomalyCount +
          ' 段异常，但快照仅有 ' + warnLogCount + ' 条警告日志；异常明细日志可能已截断，缺失日志不可恢复。');
      }
      if (info.monitor.anomalyCount > 0 && !info.downsampled && info.clusters.length < info.monitor.anomalyCount) {
        addLimit('anomaly-clusters-partial', '监控元数据记录 ' + info.monitor.anomalyCount +
          ' 段异常，快照样本按当前阈值识别 ' + info.clusters.length + ' 段；差异可能来自快照/日志截断或数据范围限制。');
      }
    }
    if (dataset.logs.length === 0) {
      addLimit('no-logs', '快照没有日志记录，无法查看相邻日志或日志级别证据。');
    } else if (dataset.logs.length >= LIMITS.logs) {
      addLimit('log-limit', '日志数量达到快照上限 ' + LIMITS.logs + ' 条，日志可能已被截断，缺失日志不可恢复。');
    }
    if (failureFallbackCount > 0) {
      addLimit('failure-time-fallback', '存在 ' + failureFallbackCount +
        ' 条仅能按任务更新时间定位的失败事件，精确发生时间无法由快照确定。');
    }
    if (info.sampleEntries.length === 0) {
      addLimit('missing-samples', '缺少 CPU/RSS 资源采样，无法评估资源峰值、阈值命中或附近采样。');
    } else if (info.sampleEntries.length === 1) {
      addLimit('single-sample', '仅有 1 个资源采样点，无法评估采样趋势、间隔或缺口。');
    }
    if (info.gaps.length > 0) {
      addLimit('sample-gaps', '检测到 ' + info.gaps.length +
        ' 处采样时间缺口（相邻采样间隔超出容差）；缺失时段没有真实样本，不作插值或补点。');
    }
    addLimit('causal-boundary', '时间邻近与同步变化仅表示相关性，不构成根因、责任归属或代码缺陷证明；需结合原始日志、代码与复现实验复核。');
    return {
      reportFormat: W06_REPORT_FORMAT,
      formatVersion: W06_REPORT_VERSION,
      kind: kind,
      kindLabel: w06SnapshotKindLabel(kind),
      sourceType: dataset.meta.source,
      sourceLabel: w06SourceLabel(dataset.meta.source),
      timezone: timezone,
      aliasContext: ctx,
      resourceInfo: info,
      events: events,
      dataLimits: dataLimits
    };
  }

  function w06FindEvent(model, eventOrAlias) {
    if (!model || !Array.isArray(model.events)) return null;
    if (typeof eventOrAlias === 'string') {
      for (var i = 0; i < model.events.length; i += 1) {
        if (model.events[i].alias === eventOrAlias || model.events[i].ref === eventOrAlias) return model.events[i];
      }
      return null;
    }
    if (eventOrAlias && eventOrAlias.alias) {
      for (var j = 0; j < model.events.length; j += 1) {
        if (model.events[j].alias === eventOrAlias.alias) return model.events[j];
      }
    }
    return null;
  }

  function getW06EventDetail(dataset, eventOrAlias, modelOpt) {
    var model = modelOpt || buildW06DebugModel(dataset);
    var event = w06FindEvent(model, eventOrAlias);
    if (!event) return null;
    var ctx = w06BuildAliasContext(dataset);
    var task = event.taskRef ? ctx.tasksById.get(event.taskRef) || null : null;
    var testItem = event.testRef && event.taskRef ? ctx.testsByKey.get(w06Key(event.taskRef, event.testRef)) || null : null;
    var failureItem = event.failureRef ? ctx.failuresByRawId.get(event.failureRef) || null : null;
    var associatedLogRaw = event.logRef ? ctx.logsById.get(event.logRef) || null
      : (failureItem ? ctx.logsById.get(failureItem.failure.logId) || null : null);
    var associatedLogItem = null;
    if (associatedLogRaw) {
      for (var l = 0; l < ctx.logEntries.length; l += 1) {
        if (ctx.logEntries[l].entry.id === associatedLogRaw.id) { associatedLogItem = ctx.logEntries[l]; break; }
      }
    }
    var others = ctx.logEntries.filter(function (item) {
      return !associatedLogItem || item.entry.id !== associatedLogItem.entry.id;
    });
    var before = others.filter(function (item) { return item.ms <= event.atMs; }).slice(-2);
    var after = others.filter(function (item) { return item.ms > event.atMs; }).slice(0, 2);
    var adjacent = before.concat(after);
    var seenLog = {};
    var adjacentLogs = [];
    adjacent.forEach(function (item) {
      if (seenLog[item.alias]) return;
      seenLog[item.alias] = true;
      var deltaMs = item.ms - event.atMs;
      adjacentLogs.push({
        alias: item.alias,
        at: w06UtcIso(item.ms),
        atLocal: w06LocalTime(w06UtcIso(item.ms), dataset.meta.timezone),
        level: item.entry.level,
        deltaMs: deltaMs,
        relation: deltaMs === 0 ? 'same-time' : (deltaMs < 0 ? 'before' : 'after'),
        taskAlias: ctx.taskAliasById.get(item.entry.taskId) || null,
        testAlias: item.entry.testId ? ctx.testAliasByKey.get(w06Key(item.entry.taskId, item.entry.testId)) || null : null,
        rawMessage: item.entry.message,
        rawLocation: item.entry.location,
        rawTaskId: item.entry.taskId,
        rawTestId: item.entry.testId
      });
    });
    var beforeSamples = ctx.sampleEntries.filter(function (entry) { return entry.ms <= event.atMs; }).slice(-2);
    var afterSamples = ctx.sampleEntries.filter(function (entry) { return entry.ms >= event.atMs; }).slice(0, 2);
    var sampleList = beforeSamples.concat(afterSamples);
    var sampleSeen = {};
    var nearbySamples = [];
    sampleList.forEach(function (entry) {
      if (sampleSeen[entry.alias]) return;
      sampleSeen[entry.alias] = true;
      nearbySamples.push({
        alias: entry.alias,
        index: entry.index,
        at: w06UtcIso(entry.ms),
        atLocal: w06LocalTime(w06UtcIso(entry.ms), dataset.meta.timezone),
        deltaMs: entry.ms - event.atMs,
        cpuPct: entry.sample.cpuPct,
        memoryMB: entry.sample.memoryMB,
        cpuThresholdHit: !!entry.cpuBreach,
        memoryThresholdHit: !!entry.memBreach,
        isCpuPeak: !!model.resourceInfo.peaks.cpu && model.resourceInfo.peaks.cpu.alias === entry.alias,
        isMemoryPeak: !!model.resourceInfo.peaks.memory && model.resourceInfo.peaks.memory.alias === entry.alias
      });
    });
    nearbySamples.sort(function (a, b) {
      var ma = parseTimeMs(a.at);
      var mb = parseTimeMs(b.at);
      return ma !== mb ? ma - mb : w06CompareText(a.alias, b.alias);
    });
    var containingGap = null;
    model.resourceInfo.gaps.forEach(function (gap) {
      if (gap.startMs <= event.atMs && event.atMs <= gap.endMs) containingGap = gap;
    });
    var sameTimeEvents = model.events.filter(function (item) {
      return item.atMs === event.atMs;
    }).map(function (item) {
      return {
        alias: item.alias,
        category: item.category,
        categoryLabel: item.categoryLabel,
        description: item.description
      };
    });
    return {
      event: event,
      task: task ? {
        alias: ctx.taskAliasById.get(task.id) || null,
        line: task.line,
        status: task.status,
        rawId: task.id,
        rawTitle: task.title,
        rawUpdatedAt: task.updatedAt
      } : null,
      test: testItem ? {
        alias: testItem.alias,
        status: testItem.test.status,
        durationMs: testItem.test.durationMs,
        rawId: testItem.test.id,
        rawName: testItem.test.name,
        rawSummary: testItem.test.summary
      } : null,
      failure: failureItem ? {
        alias: failureItem.alias,
        logAlias: ctx.logAliasById.get(failureItem.failure.logId) || null,
        rawId: failureItem.failure.id,
        rawReason: failureItem.failure.reason,
        rawLocation: failureItem.failure.location
      } : null,
      associatedLog: associatedLogItem ? {
        alias: associatedLogItem.alias,
        at: w06UtcIso(associatedLogItem.ms),
        atLocal: w06LocalTime(w06UtcIso(associatedLogItem.ms), dataset.meta.timezone),
        deltaMs: associatedLogItem.ms - event.atMs,
        level: associatedLogItem.entry.level,
        taskAlias: ctx.taskAliasById.get(associatedLogItem.entry.taskId) || null,
        testAlias: associatedLogItem.entry.testId ? ctx.testAliasByKey.get(w06Key(associatedLogItem.entry.taskId, associatedLogItem.entry.testId)) || null : null,
        rawMessage: associatedLogItem.entry.message,
        rawLocation: associatedLogItem.entry.location
      } : null,
      adjacentLogs: adjacentLogs,
      nearbySamples: nearbySamples,
      gaps: model.resourceInfo.gaps,
      gapAssessment: model.resourceInfo.gapAssessment,
      gapNote: model.resourceInfo.gapNote,
      containingGap: containingGap,
      sameTimeEvents: sameTimeEvents,
      link: {
        kind: event.category === 'failure' ? 'failure'
          : (event.category === 'resource_peak' || event.category === 'resource_anomaly' ? 'sample'
            : (event.logRef ? 'log' : (event.sampleIndex !== null ? 'sample' : 'none'))),
        taskId: event.taskRef,
        failureId: event.failureRef,
        logId: event.logRef || (failureItem ? failureItem.failure.logId : null) || (associatedLogItem ? associatedLogItem.entry.id : null),
        sampleIndex: event.sampleIndex !== null ? event.sampleIndex : null,
        metric: event.metric || null
      }
    };
  }

  function w06SafePeak(peak, timezone) {
    if (!peak) return null;
    return {
      value: peak.value,
      at: w06UtcIso(peak.atMs),
      atLocal: w06LocalTime(w06UtcIso(peak.atMs), timezone),
      sampleAlias: peak.alias
    };
  }

  function w06SafePeakWithThreshold(peak, metric, info, timezone) {
    var safe = w06SafePeak(peak, timezone);
    if (!safe) return null;
    var status = w06PeakThresholdInfo(metric, peak.value, info.thresholds);
    safe.thresholdStatus = status.thresholdStatus;
    safe.thresholdHit = status.thresholdHit;
    safe.threshold = status.threshold;
    safe.thresholdBasis = status.thresholdBasis;
    return safe;
  }

  function w06ClusterSampleRefs(cluster) {
    var refs = [];
    function add(alias) {
      if (typeof alias === 'string' && alias && refs.indexOf(alias) === -1) refs.push(alias);
    }
    add(cluster.eventSampleAlias);
    if (cluster.memoryPeak) add(cluster.memoryPeak.alias);
    if (cluster.cpuPeak) add(cluster.cpuPeak.alias);
    (cluster.entryAliases || []).forEach(add);
    return refs;
  }

  function w06SafeGap(gap, timezone) {
    return {
      startAt: w06UtcIso(gap.startMs),
      startAtLocal: w06LocalTime(w06UtcIso(gap.startMs), timezone),
      endAt: w06UtcIso(gap.endMs),
      endAtLocal: w06LocalTime(w06UtcIso(gap.endMs), timezone),
      gapMs: gap.gapMs,
      expectedMs: gap.expectedMs,
      toleranceMs: gap.toleranceMs,
      missingEstimate: gap.missingEstimate,
      startSampleAlias: gap.startAlias,
      endSampleAlias: gap.endAlias
    };
  }

  function w06SafeCluster(cluster, timezone) {
    return {
      classification: cluster.classification,
      downsampled: !!cluster.downsampled,
      boundaryCertain: !!cluster.boundaryCertain,
      metadataOnly: !!cluster.metadataOnly,
      hitCount: cluster.hitCount,
      snapshotPoints: cluster.snapshotPoints,
      startAt: w06UtcIso(cluster.startMs),
      startAtLocal: w06LocalTime(w06UtcIso(cluster.startMs), timezone),
      endAt: w06UtcIso(cluster.endMs),
      endAtLocal: w06LocalTime(w06UtcIso(cluster.endMs), timezone),
      cpuPeak: w06SafePeak(cluster.cpuPeak, timezone),
      memoryPeak: w06SafePeak(cluster.memoryPeak, timezone),
      cpuBreached: !!cluster.cpuBreached,
      memoryBreached: !!cluster.memoryBreached,
      metadataAnomalyCount: cluster.metadataAnomalyCount,
      sampleRefs: w06ClusterSampleRefs(cluster)
    };
  }

  function w06SanitizeEvent(event, timezone) {
    var out = {
      ref: event.alias,
      alias: event.alias,
      category: event.category,
      categoryLabel: event.categoryLabel,
      line: event.line,
      lineLabel: event.lineLabel,
      at: event.at,
      atLocal: event.atLocal,
      timeSource: event.timeSource,
      timeConfidence: event.timeConfidence,
      timeConfidenceLabel: W06_CONFIDENCE_LABELS[event.timeConfidence] || event.timeConfidence,
      description: event.description,
      isAnomaly: !!event.isAnomaly,
      isPeak: !!event.isPeak,
      sameTimeCount: event.sameTimeCount,
      taskAlias: event.taskAlias || null,
      testAlias: event.testAlias || null,
      failureAlias: event.failureAlias || null,
      logAlias: event.logAlias || null,
      sampleAlias: event.sampleAlias || null
    };
    if (event.metric) {
      out.metric = event.metric;
      out.value = event.value;
      out.threshold = event.threshold;
    }
    if (event.thresholdStatus || event.thresholdBasis) {
      out.thresholdStatus = event.thresholdStatus;
      out.thresholdHit = event.thresholdHit;
      out.thresholdBasis = event.thresholdBasis;
    }
    if (event.category === 'resource_anomaly' && event.cluster) {
      out.resourceAnomaly = w06SafeCluster(event.cluster, timezone);
    }
    return out;
  }

  function w06SanitizeEvidence(dataset, model) {
    var ctx = model.aliasContext;
    var timezone = model.timezone;
    var tasks = ctx.tasksSorted.map(function (task) {
      var updatedMs = parseTimeMs(task.updatedAt);
      return {
        alias: ctx.taskAliasById.get(task.id),
        line: task.line,
        lineLabel: w06LineLabel(task.line),
        status: task.status,
        updatedAt: w06UtcIso(updatedMs),
        updatedAtLocal: w06LocalTime(w06UtcIso(updatedMs), timezone),
        testCount: task.tests.length,
        failureCount: task.failures.length
      };
    });
    var tests = [];
    var failures = [];
    ctx.tasksSorted.forEach(function (task) {
      var taskAlias = ctx.taskAliasById.get(task.id);
      task.tests.slice().sort(function (a, b) { return w06CompareText(a.id, b.id); }).forEach(function (test) {
        tests.push({
          alias: ctx.testAliasByKey.get(w06Key(task.id, test.id)),
          taskAlias: taskAlias,
          line: task.line,
          status: test.status,
          durationMs: test.durationMs
        });
      });
      task.failures.slice().sort(function (a, b) { return w06CompareText(a.id, b.id); }).forEach(function (failure) {
        var log = ctx.logsById.get(failure.logId) || null;
        var at = log ? log.at : task.updatedAt;
        var atMs = parseTimeMs(at);
        failures.push({
          alias: ctx.failureAliasById.get(failure.id),
          taskAlias: taskAlias,
          testAlias: ctx.testAliasByKey.get(w06Key(task.id, failure.testId)) || null,
          logAlias: log ? ctx.logAliasById.get(log.id) : null,
          linkedLogPresent: !!log,
          timeSource: log ? 'failure_log' : 'task_updated_at',
          at: w06UtcIso(atMs),
          atLocal: w06LocalTime(w06UtcIso(atMs), timezone)
        });
      });
    });
    var logs = ctx.logEntries.map(function (item) {
      var log = item.entry;
      return {
        alias: item.alias,
        at: w06UtcIso(item.ms),
        atLocal: w06LocalTime(w06UtcIso(item.ms), timezone),
        level: log.level,
        taskAlias: ctx.taskAliasById.get(log.taskId) || null,
        testAlias: log.testId ? ctx.testAliasByKey.get(w06Key(log.taskId, log.testId)) || null : null
      };
    });
    var samples = ctx.sampleEntries.map(function (entry) {
      return {
        alias: entry.alias,
        at: w06UtcIso(entry.ms),
        atLocal: w06LocalTime(w06UtcIso(entry.ms), timezone),
        cpuPct: entry.sample.cpuPct,
        memoryMB: entry.sample.memoryMB,
        cpuThresholdHit: !!entry.cpuBreach,
        memoryThresholdHit: !!entry.memBreach,
        isCpuPeak: !!model.resourceInfo.peaks.cpu && model.resourceInfo.peaks.cpu.alias === entry.alias,
        isMemoryPeak: !!model.resourceInfo.peaks.memory && model.resourceInfo.peaks.memory.alias === entry.alias
      };
    });
    return { tasks: tasks, tests: tests, failures: failures, logs: logs, samples: samples };
  }

  function w06ResourceSummary(dataset, model) {
    var info = model.resourceInfo;
    var timezone = model.timezone;
    var monitor = info.monitor;
    var meanScope;
    var meanScopeLabel;
    if (monitor) {
      if (info.downsampled) {
        meanScope = 'snapshot-downsampled';
        meanScopeLabel = '快照统计范围（下采样）：均值/峰值仅按快照点计算，非全程真均值';
      } else if (info.incompleteMonitor || info.pausedMonitor) {
        meanScope = 'snapshot-partial';
        meanScopeLabel = '已记录片段范围（不完整或含暂停）';
      } else {
        meanScope = 'full-session';
        meanScopeLabel = '完整会话快照统计范围（未下采样、无暂停）';
      }
    } else if (info.collection) {
      meanScope = 'collection-samples';
      meanScopeLabel = 'W04 采集回执全部采样点范围';
    } else {
      meanScope = 'snapshot-samples';
      meanScopeLabel = '快照采样点范围';
    }
    return {
      snapshotKind: model.kind,
      snapshotKindLabel: model.kindLabel,
      thresholds: info.thresholds ? { cpuPct: info.thresholds.cpuPct, memoryMB: info.thresholds.memoryMB } : null,
      sampleCount: info.sampleEntries.length,
      snapshotSampleCount: info.sampleEntries.length,
      rawSampleCount: monitor ? monitor.sampleCount : null,
      downsampled: info.downsampled,
      downsamplePolicy: monitor ? w06DownsamplePolicyLabel(monitor.downsamplePolicy) : null,
      intervalMs: info.intervalMs,
      meanScope: meanScope,
      meanScopeLabel: meanScopeLabel,
      peaks: {
        cpu: w06SafePeakWithThreshold(info.peaks.cpu, 'cpu', info, timezone),
        memory: w06SafePeakWithThreshold(info.peaks.memory, 'memory', info, timezone)
      },
      metadataAnomalyCount: monitor ? monitor.anomalyCount : null,
      snapshotThresholdHitCount: info.hits.length,
      anomalyClusters: info.clusters.map(function (cluster) { return w06SafeCluster(cluster, timezone); }),
      gaps: info.gaps.map(function (gap) { return w06SafeGap(gap, timezone); }),
      gapAssessment: info.gapAssessment,
      gapNote: info.gapNote,
      monitor: w06MonitorSummary(dataset, info),
      collection: w06CollectionSummary(dataset, info)
    };
  }

  function w06SanitizeFocus(detail, timezone) {
    if (!detail || !detail.event) return null;
    var event = w06SanitizeEvent(detail.event, timezone);
    return {
      eventRef: event.ref,
      event: event,
      task: detail.task ? {
        alias: detail.task.alias,
        line: detail.task.line,
        status: detail.task.status,
        updatedAt: w06UtcIso(parseTimeMs(detail.task.rawUpdatedAt)),
        updatedAtLocal: w06LocalTime(w06UtcIso(parseTimeMs(detail.task.rawUpdatedAt)), timezone)
      } : null,
      test: detail.test ? {
        alias: detail.test.alias,
        status: detail.test.status,
        durationMs: detail.test.durationMs
      } : null,
      failure: detail.failure ? {
        alias: detail.failure.alias,
        testAlias: detail.event.testAlias || null,
        logAlias: detail.failure.logAlias,
        linkedLogPresent: !!detail.failure.logAlias
      } : null,
      associatedLog: detail.associatedLog ? {
        alias: detail.associatedLog.alias,
        at: detail.associatedLog.at,
        atLocal: detail.associatedLog.atLocal,
        deltaMs: detail.associatedLog.deltaMs,
        level: detail.associatedLog.level,
        taskAlias: detail.associatedLog.taskAlias,
        testAlias: detail.associatedLog.testAlias
      } : null,
      adjacentLogs: detail.adjacentLogs.map(function (item) {
        return {
          alias: item.alias,
          at: item.at,
          atLocal: item.atLocal,
          level: item.level,
          deltaMs: item.deltaMs,
          relation: item.relation,
          taskAlias: item.taskAlias,
          testAlias: item.testAlias
        };
      }),
      nearbySamples: detail.nearbySamples.map(function (item) {
        return {
          alias: item.alias,
          at: item.at,
          atLocal: item.atLocal,
          deltaMs: item.deltaMs,
          cpuPct: item.cpuPct,
          memoryMB: item.memoryMB,
          cpuThresholdHit: item.cpuThresholdHit,
          memoryThresholdHit: item.memoryThresholdHit,
          isCpuPeak: item.isCpuPeak,
          isMemoryPeak: item.isMemoryPeak
        };
      }),
      sameTimeRefs: detail.sameTimeEvents.map(function (item) { return item.alias; }),
      gapInfo: {
        assessment: detail.gapAssessment,
        note: detail.gapNote,
        containingGap: detail.containingGap ? w06SafeGap(detail.containingGap, timezone) : null,
        gaps: detail.gaps.map(function (gap) { return w06SafeGap(gap, timezone); })
      }
    };
  }

  function w06EventRefs(events, max) {
    var refs = events.map(function (event) { return event.alias; });
    return typeof max === 'number' && refs.length > max ? refs.slice(0, max) : refs;
  }

  function w06FinalizeConclusions(list) {
    var rank = { error: 0, warning: 1, info: 2, ok: 3 };
    return list.map(function (item, index) { return { item: item, index: index }; })
      .sort(function (a, b) {
        var ra = rank[a.item.severity] === undefined ? 9 : rank[a.item.severity];
        var rb = rank[b.item.severity] === undefined ? 9 : rank[b.item.severity];
        if (ra !== rb) return ra - rb;
        var pa = typeof a.item._priority === 'number' ? a.item._priority : 5;
        var pb = typeof b.item._priority === 'number' ? b.item._priority : 5;
        if (pa !== pb) return pa - pb;
        return a.index - b.index;
      })
      .map(function (entry, index) {
        var out = Object.assign({}, entry.item);
        delete out._priority;
        out.id = 'C' + (index + 1);
        return out;
      });
  }

  function w06FinalizeSuggestions(list) {
    return list.map(function (item, index) { return { item: item, index: index }; })
      .sort(function (a, b) {
        var pa = typeof a.item._priority === 'number' ? a.item._priority : 5;
        var pb = typeof b.item._priority === 'number' ? b.item._priority : 5;
        if (pa !== pb) return pa - pb;
        return a.index - b.index;
      })
      .map(function (entry, index) {
        var out = Object.assign({}, entry.item);
        delete out._priority;
        out.id = 'S' + (index + 1);
        return out;
      });
  }

  function w06ConfidenceFromLimits(model, extraLimits, filterActive) {
    var allLimits = model.dataLimits.concat(extraLimits || []);
    var codes = allLimits.map(function (item) { return item.code; });
    var majorCodes = [
      'downsampled', 'incomplete-monitor', 'paused-monitor', 'missing-samples',
      'single-sample', 'sample-gaps', 'log-limit', 'anomaly-log-truncated',
      'anomaly-clusters-partial', 'failure-time-fallback',
      'resources-not-comparable', 'downsampled-comparison',
      'incomplete-monitor-comparison', 'paused-monitor-comparison'
    ];
    var factors = [];
    majorCodes.forEach(function (code) {
      if (includes(codes, code)) factors.push(code);
    });
    if (includes(codes, 'synthetic')) factors.push('synthetic');
    if (includes(codes, 'w04-collection')) factors.push('w04-collection');
    var qualityFactors = factors.filter(function (code) {
      return code !== 'synthetic' && code !== 'w04-collection';
    });
    var level = qualityFactors.length === 0 ? 'high' : (qualityFactors.length === 1 ? 'medium' : 'low');
    var boundaryParts = [
      '证据边界：结论仅基于当前快照可见字段、当前筛选范围与确定性规则；时间邻近仅表示相关，不推断根因、责任归属或未记录代码行为。'
    ];
    if (includes(codes, 'downsampled')) {
      boundaryParts.push('快照为保峰下采样，均值/峰值仅代表快照统计范围，不是全程真均值；异常起止边界无法由快照精确确定。');
    }
    if (includes(codes, 'incomplete-monitor') || includes(codes, 'paused-monitor')) {
      boundaryParts.push('监控会话不完整或含暂停，结论仅覆盖已记录片段，不能外推完整会话状态。');
    }
    if (includes(codes, 'missing-samples')) {
      boundaryParts.push('缺少资源采样，无法判断资源异常、峰值与采样缺口。');
    }
    if (filterActive) {
      boundaryParts.push('当前筛选范围外的事件未纳入结论，不能据此断言完整快照无异常。');
    }
    return {
      level: level,
      label: W06_CONFIDENCE_LABELS[level],
      boundary: boundaryParts.join(''),
      factors: factors
    };
  }

  function buildW06SingleReport(dataset, rawOptions) {
    var options = isPlainObject(rawOptions) ? rawOptions : {};
    var model = buildW06DebugModel(dataset);
    var ctx = model.aliasContext;
    var filters = normalizeW06Filters(options.filters);
    var timezone = model.timezone;
    var filterActive = filters.category !== 'all' || filters.line !== 'all' || !!filters.taskId;
    function matches(event) {
      if (filters.category !== 'all' && event.category !== filters.category) return false;
      if (filters.line !== 'all' && event.line !== filters.line) return false;
      if (filters.taskId && event.taskRef !== filters.taskId) return false;
      return true;
    }
    var allEvents = model.events;
    var events = allEvents.filter(matches);
    var selectedEvent = null;
    if (typeof options.selectedEventAlias === 'string') {
      for (var s = 0; s < events.length; s += 1) {
        if (events[s].alias === options.selectedEventAlias) { selectedEvent = events[s]; break; }
      }
    }
    var detail = selectedEvent ? getW06EventDetail(dataset, selectedEvent, model) : null;
    var filterInfo = {
      active: filterActive,
      category: filters.category,
      categoryLabel: filters.category === 'all' ? '全部类别' : W06_EVENT_LABELS[filters.category],
      line: filters.line,
      lineLabel: filters.line === 'all' ? '全部线别' : w06LineLabel(filters.line),
      taskAlias: filters.taskId ? (ctx.taskAliasById.get(filters.taskId) || null) : null,
      taskSelected: !!filters.taskId,
      taskLabel: filters.taskId ? (ctx.taskAliasById.get(filters.taskId) || '未映射任务') : '全部任务'
    };
    var countsByCategory = {
      failure: 0, error_log: 0, warn_log: 0, resource_anomaly: 0, resource_peak: 0, monitor_state: 0
    };
    events.forEach(function (event) { countsByCategory[event.category] += 1; });
    var counts = {
      all: allEvents.length,
      included: events.length,
      filteredOut: allEvents.length - events.length,
      byCategory: countsByCategory
    };
    var dataLimits = model.dataLimits.map(function (item) { return Object.assign({}, item); });
    if (filterActive) {
      dataLimits.unshift({
        code: 'filtered-scope',
        text: '当前报告应用了筛选条件（类别=' + filterInfo.categoryLabel + '，线别=' + filterInfo.lineLabel +
          '，任务=' + filterInfo.taskLabel + '）；未包含被筛选排除的事件，不等同完整快照全貌。'
      });
    }
    var confidence = w06ConfidenceFromLimits(model, dataLimits, filterActive);
    var conclusions = [];
    var suggestions = [];
    function addConclusion(severity, title, detailText, evidenceRefs, conf, priority) {
      var id = 'C' + (conclusions.length + 1);
      var c = conf || 'high';
      conclusions.push({
        id: id,
        severity: severity,
        severityLabel: W06_SEVERITY_LABELS[severity] || severity,
        title: title,
        detail: detailText,
        evidenceRefs: evidenceRefs || [],
        confidence: c,
        confidenceLabel: W06_CONFIDENCE_LABELS[c] || c,
        _priority: typeof priority === 'number' ? priority : (severity === 'error' ? 0 : severity === 'warning' ? 1 : severity === 'info' ? 5 : 8)
      });
    }
    function addSuggestion(text, basedOn, conf, priority) {
      var id = 'S' + (suggestions.length + 1);
      var c = conf || 'high';
      suggestions.push({
        id: id,
        text: text,
        basedOn: basedOn && basedOn.length ? basedOn : ['数据限制'],
        confidence: c,
        confidenceLabel: W06_CONFIDENCE_LABELS[c] || c,
        _priority: typeof priority === 'number' ? priority : 5
      });
    }
    var includedFailure = events.filter(function (event) { return event.category === 'failure'; });
    var includedError = events.filter(function (event) { return event.category === 'error_log'; });
    var includedWarn = events.filter(function (event) { return event.category === 'warn_log'; });
    var includedAnomaly = events.filter(function (event) { return event.category === 'resource_anomaly'; });
    var includedPeak = events.filter(function (event) { return event.category === 'resource_peak'; });
    var includedMonitor = events.filter(function (event) { return event.category === 'monitor_state'; });
    var fullFailureCount = allEvents.filter(function (event) { return event.category === 'failure'; }).length;
    var fullLogCount = allEvents.filter(function (event) { return event.category === 'error_log' || event.category === 'warn_log'; }).length;
    var fullAnomalyCount = allEvents.filter(function (event) { return event.category === 'resource_anomaly'; }).length;
    var failureFallback = includedFailure.some(function (event) { return event.timeSource === 'task_updated_at'; });
    var logTruncated = dataLimits.some(function (item) {
      return item.code === 'log-limit' || item.code === 'anomaly-log-truncated';
    });
    var monitorIncomplete = model.resourceInfo.incompleteMonitor || model.resourceInfo.pausedMonitor || model.resourceInfo.downsampled;
    var logRefs = w06EventRefs(includedError.concat(includedWarn), 24);
    if (includedFailure.length > 0) {
      var failureRefs = w06EventRefs(includedFailure, 24);
      var taskIds = {};
      var testKeys = {};
      includedFailure.forEach(function (event) {
        if (event.taskRef) taskIds[event.taskRef] = true;
        if (event.taskRef && event.testRef) testKeys[w06Key(event.taskRef, event.testRef)] = true;
      });
      addConclusion(
        'error',
        '存在 ' + includedFailure.length + ' 条失败/阻塞事件',
        '当前筛选范围内可见失败/阻塞事件 ' + includedFailure.length + ' 条，涉及 ' +
          Object.keys(taskIds).length + ' 个任务、' + Object.keys(testKeys).length +
          ' 个测试；失败事件时间优先取关联日志时间，缺少日志时退回任务更新时间。' +
          (failureFallback ? '其中包含仅按任务更新时间定位的事件，精确发生时间置信度较低。' : ''),
        failureRefs,
        failureFallback ? 'medium' : 'high'
      );
      addSuggestion(
        '优先打开失败事件 ' + failureRefs.slice(0, 3).join('、') + (failureRefs.length > 3 ? ' 等' : '') +
          ' 关联的测试/失败记录与相邻日志，在工作台用 W02 定位时间窗；对照附近 CPU/RSS 采样与时间差，注意时间邻近不等于根因。',
        failureRefs.slice(0, 6),
        failureFallback ? 'medium' : 'high'
      );
    } else if (events.length > 0) {
      if (fullFailureCount > 0 && filterActive) {
        addConclusion(
          'info',
          '当前筛选范围内未发现失败/阻塞事件',
          '当前筛选排除了快照中已有的 ' + fullFailureCount + ' 条失败/阻塞事件；该结论仅适用于当前筛选范围。',
          [],
          confidence.level
        );
        addSuggestion(
          '重置或放宽筛选后查看被排除的失败/阻塞事件；不要据当前筛选空结果判断完整快照无失败。',
          ['当前筛选'],
          confidence.level
        );
      } else if (fullFailureCount === 0 && filters.category === 'all') {
        addConclusion('ok', '当前快照未发现失败/阻塞事件', '未发现失败/阻塞任务、失败测试或阻塞记录。', [], confidence.level);
      }
    }
    if (includedError.length || includedWarn.length) {
      var severity = includedError.length > 0 ? 'error' : 'warning';
      var logTitle = includedError.length > 0 && includedWarn.length > 0
        ? '发现 ' + includedError.length + ' 条错误级日志、' + includedWarn.length + ' 条警告级日志'
        : (includedError.length > 0
          ? '发现 ' + includedError.length + ' 条错误级日志'
          : '发现 ' + includedWarn.length + ' 条警告级日志');
      addConclusion(
        severity,
        logTitle,
        '日志事件只提供级别、时间、任务/测试别名与相邻关系；原始自由文本日志不进入报告。' +
          (logTruncated ? '日志可能已截断，缺失日志不可恢复。' : ''),
        logRefs,
        logTruncated ? 'medium' : 'high'
      );
      addSuggestion(
        '按时间顺序查看日志事件 ' + logRefs.slice(0, 4).join('、') + (logRefs.length > 4 ? ' 等' : '') +
          ' 的相邻日志与任务/测试关联，核对错误/警告前后的操作与资源变化；不要仅凭日志级别或时间邻近推断根因。',
        logRefs.slice(0, 6),
        logTruncated ? 'medium' : 'high'
      );
    } else if (events.length > 0 && fullLogCount > 0 && filterActive) {
      addConclusion(
        'info',
        '当前筛选范围内未包含错误/警告日志',
        '完整快照存在 ' + fullLogCount + ' 条错误/警告日志，但被当前筛选排除；当前结论仅适用于筛选范围。',
        [],
        confidence.level
      );
    } else if (events.length > 0 && fullLogCount === 0 && (filters.category === 'all' || filters.category === 'error_log' || filters.category === 'warn_log')) {
      addConclusion('ok', '当前快照未发现错误/警告级日志', '未发现 error 或 warn 级别日志事件；仍有 ' + model.aliasContext.logEntries.length + ' 条其他级别日志可用于相邻查看。', [], confidence.level);
    }
    if (includedAnomaly.length > 0) {
      var anomalyRefs = w06EventRefs(includedAnomaly, 24);
      var clusterDetails = [];
      var sampleRefs = [];
      includedAnomaly.forEach(function (event) {
        var cluster = event.cluster;
        if (cluster) {
          clusterDetails.push(w06ClusterDescription(cluster, model.resourceInfo.thresholds || { cpuPct: 0, memoryMB: 0 }) +
            '（范围 ' + w06LocalTime(w06UtcIso(cluster.startMs), timezone) + '–' + w06LocalTime(w06UtcIso(cluster.endMs), timezone) + '）');
          w06ClusterSampleRefs(cluster).forEach(function (alias) {
            if (sampleRefs.indexOf(alias) === -1) sampleRefs.push(alias);
          });
        }
      });
      var anomalyConfidence = model.resourceInfo.downsampled || model.resourceInfo.incompleteMonitor || model.resourceInfo.pausedMonitor ? 'low' : 'high';
      if (model.resourceInfo.downsampled && !model.resourceInfo.incompleteMonitor && !model.resourceInfo.pausedMonitor) anomalyConfidence = 'medium';
      addConclusion(
        'warning',
        '快照样本命中资源阈值（' + includedAnomaly.length + ' 条事件）',
        clusterDetails.join('；') + '。阈值：CPU ≥ ' + w06Num(model.resourceInfo.thresholds.cpuPct, 2) +
          '%，内存 ≥ ' + w06Num(model.resourceInfo.thresholds.memoryMB, 2) + ' MB；监控元数据记录异常段数 ' +
          (model.resourceInfo.monitor ? model.resourceInfo.monitor.anomalyCount : 0) +
          '。' + (model.resourceInfo.downsampled ? '快照为下采样，命中点仅代表快照统计范围，异常真实起止边界无法精确确定，快照均值不是全程真均值。' : ''),
        anomalyRefs.concat(sampleRefs),
        anomalyConfidence,
        0
      );
      addSuggestion(
        '核对资源阈值命中事件 ' + anomalyRefs.slice(0, 3).join('、') + (anomalyRefs.length > 3 ? ' 等' : '') +
          ' 附近的 CPU/RSS 采样与相邻日志；' +
          (model.resourceInfo.downsampled ? '当前为下采样快照，先回到原始采样或完整会话确认真实起止边界与全程均值；' : '') +
          '不要把阈值命中或时间邻近直接等同于代码根因。',
        anomalyRefs.slice(0, 4).concat(sampleRefs.slice(0, 6)),
        anomalyConfidence,
        0
      );
    } else if (fullAnomalyCount > 0 && filterActive) {
      addConclusion(
        'info',
        '当前筛选未包含资源阈值命中事件',
        '完整快照存在 ' + fullAnomalyCount + ' 条资源阈值命中事件，但被当前筛选排除；清除或调整筛选后可查看。',
        [],
        confidence.level,
        4
      );
      addSuggestion(
        '清除筛选后查看资源阈值命中事件及附近采样；当前筛选范围结论不代表完整快照资源状态。',
        ['当前筛选'],
        confidence.level,
        4
      );
    }
    if (includedPeak.length > 0) {
      var peakRefs = w06EventRefs(includedPeak, 12);
      var peakSamples = [];
      includedPeak.forEach(function (event) {
        if (event.sampleAlias && peakSamples.indexOf(event.sampleAlias) === -1) peakSamples.push(event.sampleAlias);
      });
      var peakParts = [];
      includedPeak.forEach(function (event) {
        var label = event.metric === 'cpu' ? 'CPU' : '内存';
        var unit = event.metric === 'cpu' ? '%' : ' MB';
        var digits = event.metric === 'cpu' ? 4 : 2;
        var timeText = w06LocalTime(w06UtcIso(event.atMs), timezone);
        var statusText = event.thresholdStatus === 'hit'
          ? '命中阈值（≥ ' + w06Num(event.threshold, 2) + unit + '），对应资源阈值命中事件'
          : (event.thresholdStatus === 'below'
            ? '未命中阈值（< ' + w06Num(event.threshold, 2) + unit + '）'
            : '未设阈值（仅展示峰值，不作异常判定）');
        peakParts.push(label + ' 峰值 ' + w06Num(event.value, digits) + unit + ' @ ' + timeText +
          '（' + event.alias + ' / ' + event.sampleAlias + '）：' + statusText);
      });
      var anyPeakHit = includedPeak.some(function (event) { return event.thresholdStatus === 'hit'; });
      var peakTitle = !model.resourceInfo.thresholds
        ? '资源峰值：未设阈值，仅展示峰值'
        : (anyPeakHit ? '资源峰值详情（含命中阈值的指标，异常见资源阈值命中结论）' : '资源峰值：均未命中当前阈值');
      var peakDetail = peakParts.join('；') + '。峰值仅表示采样最大值，是否异常以该指标是否命中阈值及资源阈值命中事件为准；普通峰值（未设阈值或未命中阈值）不判为异常。';
      var peakLevel = model.resourceInfo.thresholds && anyPeakHit
        ? (model.resourceInfo.downsampled || model.resourceInfo.incompleteMonitor || model.resourceInfo.pausedMonitor ? 'medium' : 'high')
        : 'high';
      addConclusion(
        'info',
        peakTitle,
        peakDetail,
        peakRefs.concat(peakSamples),
        peakLevel,
        5
      );
    }
    if (model.resourceInfo.thresholds && model.resourceInfo.sampleEntries.length > 0 &&
        includedAnomaly.length === 0 && fullAnomalyCount === 0) {
      var hitZeroDetail = '按快照阈值 CPU ≥ ' + w06Num(model.resourceInfo.thresholds.cpuPct, 2) +
        '% / 内存 ≥ ' + w06Num(model.resourceInfo.thresholds.memoryMB, 2) + ' MB 检查快照 ' +
        model.resourceInfo.sampleEntries.length + ' 点，命中 0 点；监控元数据记录异常段数 ' +
        (model.resourceInfo.monitor ? model.resourceInfo.monitor.anomalyCount : 0) + '。' +
        (model.resourceInfo.downsampled ? '快照为下采样，仅代表快照统计范围，不能替代完整原始样本逐点结论或全程均值。' :
          (model.resourceInfo.incompleteMonitor || model.resourceInfo.pausedMonitor ? '监控会话不完整或含暂停，仅覆盖已记录片段。' : ''));
      var zeroLevel = model.resourceInfo.downsampled || model.resourceInfo.incompleteMonitor || model.resourceInfo.pausedMonitor ? 'medium' : 'high';
      var zeroPeakRefs = w06EventRefs(includedPeak, 12).concat(includedPeak.map(function (event) { return event.sampleAlias; }).filter(Boolean));
      addConclusion('info', '快照样本未命中资源阈值', hitZeroDetail, zeroPeakRefs, zeroLevel, 6);
      if (model.resourceInfo.downsampled || model.resourceInfo.incompleteMonitor || model.resourceInfo.pausedMonitor) {
        addSuggestion(
          '快照为下采样或不完整监控，建议查看原始采样或完整会话确认全程资源表现；不要用快照点均值替代全程均值，也不要把“样本未命中”外推为完整会话一定无异常。',
          zeroPeakRefs.length ? zeroPeakRefs : ['资源汇总'],
          'medium',
          6
        );
      }
    }
    if (includedAnomaly.length === 0 && includedPeak.length === 0 &&
        model.resourceInfo.sampleEntries.length === 0) {
      addConclusion('warning', '缺少资源采样', '快照没有 CPU/RSS 采样，无法评估资源峰值、阈值命中或附近采样。', [], 'high');
      addSuggestion('补充包含 CPU/RSS 采样的快照后再评估资源异常、峰值与采样缺口；当前不能判断资源状态。', ['资源汇总'], 'high', 1);
    }
    if (includedMonitor.length > 0) {
      var monitorRefs = w06EventRefs(includedMonitor, 12);
      addConclusion(
        'warning',
        '监控会话不完整或含暂停',
        '监控元数据状态为 ' + model.resourceInfo.monitor.status + '，complete=' +
          (model.resourceInfo.monitor.complete === true ? 'true' : 'false') + '，pauseCount=' +
          model.resourceInfo.monitor.pauseCount + '；结论仅覆盖已记录片段，不能外推完整会话稳定或无异常。',
        monitorRefs,
        'high'
      );
      addSuggestion(
        '先确认监控会话为何中断或暂停，补齐完整、无暂停的会话后再判断稳定性；不要用不完整片段直接得出全程结论。',
        monitorRefs,
        'high'
      );
    }
    if (model.resourceInfo.gaps.length > 0) {
      var gapRefs = [];
      model.resourceInfo.gaps.forEach(function (gap) { gapRefs.push(gap.startAlias, gap.endAlias); });
      addConclusion(
        'warning',
        '检测到 ' + model.resourceInfo.gaps.length + ' 处采样时间缺口',
        model.resourceInfo.gapNote + ' 缺口时间与估算缺失点数见资源摘要；缺失时段没有真实样本，不插值、不推断。',
        gapRefs,
        'high'
      );
      addSuggestion(
        '针对采样缺口（' + gapRefs.slice(0, 4).join('、') + (gapRefs.length > 4 ? ' 等' : '') +
          ' 之间）检查采集进程、时钟与快照范围；缺失时段无真实采样，不可补点或推断资源状态。',
        gapRefs.slice(0, 6),
        'high'
      );
    }
    if (logTruncated) {
      var truncationLimit = dataLimits.filter(function (item) {
        return item.code === 'log-limit' || item.code === 'anomaly-log-truncated';
      })[0];
      addConclusion(
        'warning',
        '日志可能已截断',
        truncationLimit ? truncationLimit.text : '日志数量达到快照上限，可能已截断。',
        [],
        'high'
      );
      addSuggestion('检查原始日志或完整快照以补足被截断的日志；不要假设快照已包含全部日志。', ['数据限制'], 'high');
    }
    if (events.length === 0) {
      var emptyTitle = filterActive ? '当前筛选范围内没有关键事件' : '快照中没有可展示的关键事件';
      var emptyDetail = filterActive
        ? '当前筛选条件（' + filterInfo.categoryLabel + ' / ' + filterInfo.lineLabel + ' / ' + filterInfo.taskLabel +
          '）未匹配到失败、错误/警告日志、资源异常/峰值或监控状态事件；可重置筛选查看其他事件。'
        : '快照未包含失败/错误/警告日志、资源采样或监控状态等关键事件；请核对数据限制与快照内容。';
      addConclusion('info', emptyTitle, emptyDetail, [], confidence.level, 7);
      addSuggestion(
        filterActive ? '重置调试筛选后重新查看时间线与报告；当前空结果仅代表当前筛选范围。'
          : '确认快照包含任务、日志与 CPU/RSS 采样，并查看数据限制；当前没有可用于自动诊断的关键事件。',
        [filterActive ? '当前筛选' : '数据限制'],
        confidence.level,
        7
      );
    }
    if (suggestions.length === 0) {
      var fallbackRefs = w06EventRefs(includedPeak.concat(includedFailure, includedAnomaly, includedMonitor), 6);
      addSuggestion(
        '当前筛选范围内未见失败或资源阈值命中；可结合工作台 W02 检查普通峰值、相邻日志与采样覆盖，并确认筛选范围与数据限制。',
        fallbackRefs.length ? fallbackRefs : ['数据限制'],
        confidence.level,
        9
      );
    }
    conclusions = w06FinalizeConclusions(conclusions);
    suggestions = w06FinalizeSuggestions(suggestions);
    var sanitizedEvents = events.map(function (event) { return w06SanitizeEvent(event, timezone); });
    var evidence = w06SanitizeEvidence(dataset, model);
    evidence.events = sanitizedEvents;
    var report = {
      reportType: W06_REPORT_FORMAT,
      formatVersion: W06_REPORT_VERSION,
      deterministic: true,
      kind: 'single',
      scope: {
        label: '当前单份快照',
        sourceType: model.sourceType,
        sourceLabel: model.sourceLabel,
        snapshotKind: model.kind,
        snapshotKindLabel: model.kindLabel,
        snapshotCount: 1,
        timezone: timezone,
        filter: filterInfo,
        eventCounts: counts,
        selectedEvent: selectedEvent ? selectedEvent.alias : null,
        comparison: null
      },
      conclusions: conclusions,
      suggestions: suggestions,
      confidence: confidence,
      dataLimits: dataLimits,
      timeline: sanitizedEvents,
      focus: w06SanitizeFocus(detail, timezone),
      resources: w06ResourceSummary(dataset, model),
      evidence: evidence
    };
    return report;
  }

  function w06SafeRunAlias(value, fallback) {
    return (typeof value === 'string' && /^运行-[0-9]{2}$/.test(value)) ? value : fallback;
  }

  function w06SafeMetrics(raw) {
    if (!raw) return null;
    return {
      sampleCount: raw.sampleCount,
      spanMs: raw.spanMs,
      spanMinutes: raw.spanMinutes,
      cpuAvg: raw.cpuAvg,
      cpuPeak: raw.cpuPeak,
      cpuMin: raw.cpuMin,
      memoryPeak: raw.memoryPeak,
      memoryMin: raw.memoryMin
    };
  }

  function w06SafeMonitorScope(scope) {
    if (!scope) return null;
    return {
      monitor: !!scope.monitor,
      snapshotPoints: scope.snapshotPoints,
      rawSampleCount: scope.rawSampleCount,
      downsampled: !!scope.downsampled,
      downsamplePolicy: scope.downsamplePolicy ? w06DownsamplePolicyLabel(scope.downsamplePolicy) : null,
      meanScope: scope.meanScope,
      status: scope.status,
      complete: scope.complete,
      pauseCount: scope.pauseCount,
      completeFullSession: !!scope.completeFullSession
    };
  }

  function w06BuildComparisonReviewReasons(baselineDataset, candidateDataset, baseModel, candModel, res) {
    var reasons = [];
    function add(code, text) {
      if (!reasons.some(function (item) { return item.code === code && item.text === text; })) {
        reasons.push({ code: code, text: text });
      }
    }
    var bm = res.metrics.baseline;
    var cm = res.metrics.candidate;
    if (bm.sampleCount === 0 && cm.sampleCount === 0) {
      add('both-no-samples', '双方均无资源采样，资源变化未判定');
    } else if (bm.sampleCount === 0) {
      add('baseline-no-samples', '基线无资源采样，资源变化未判定');
    } else if (cm.sampleCount === 0) {
      add('candidate-no-samples', '候选无资源采样，资源变化未判定');
    } else {
      if (bm.sampleCount !== cm.sampleCount) {
        add('sample-count-different', '样本点数不同：基线 ' + bm.sampleCount + ' 点，候选 ' + cm.sampleCount + ' 点');
      }
      if (bm.spanMs !== cm.spanMs) {
        var spanDiff = Math.abs(cm.spanMs - bm.spanMs);
        add('sample-span-different', '采样跨度不同（精确到毫秒）：基线 ' + bm.spanMs + ' ms，候选 ' +
          cm.spanMs + ' ms，相差 ' + spanDiff + ' ms');
      }
      if (bm.sampleCount === cm.sampleCount) {
        var offsetsA = bm.relativeOffsetsMs || [];
        var offsetsB = cm.relativeOffsetsMs || [];
        var diffIndex = -1;
        if (offsetsA.length !== offsetsB.length) {
          diffIndex = 0;
        } else {
          for (var oi = 0; oi < offsetsA.length; oi += 1) {
            if (offsetsA[oi] !== offsetsB[oi]) { diffIndex = oi; break; }
          }
        }
        if (diffIndex >= 0) {
          if (offsetsA.length === offsetsB.length && offsetsA[diffIndex] !== undefined) {
            add('relative-offsets-different', '相对采样时刻不一致：第 ' + (diffIndex + 1) +
              ' 个采样点相对起始偏移 基线 ' + offsetsA[diffIndex] + ' ms / 候选 ' + offsetsB[diffIndex] + ' ms');
          } else {
            add('relative-offsets-different', '相对采样时刻不一致：快照内采样点相对起始偏移无法逐点对齐');
          }
        }
      }
    }
    var bMeta = baselineDataset.meta || {};
    var cMeta = candidateDataset.meta || {};
    var baseCollection = bMeta.collection || null;
    var candCollection = cMeta.collection || null;
    var baseMonitor = bMeta.monitor || null;
    var candMonitor = cMeta.monitor || null;
    var baseKind = baseCollection ? 'collection' : (baseMonitor ? 'monitor' : null);
    var candKind = candCollection ? 'collection' : (candMonitor ? 'monitor' : null);
    if (!baseKind && !candKind) return reasons;
    function kindLabel(kind) {
      return kind === 'collection' ? 'W04 本地采集' : 'W05 实时监控';
    }
    if (!baseKind || !candKind || baseKind !== candKind) {
      if (baseKind && candKind) {
        add('collection-scope-mismatch', '采集口径不一致：基线与候选分别为 ' + kindLabel(baseKind) + ' 与 ' + kindLabel(candKind));
      } else if (baseKind === 'collection' || candKind === 'collection') {
        add('collection-scope-mismatch', '采集口径不一致：仅' + (baseKind === 'collection' ? '基线' : '候选') + '为 W04 本地采集');
      } else {
        add('collection-scope-mismatch', '采集口径不一致：仅' + (baseKind === 'monitor' ? '基线' : '候选') + '为 W05 实时监控');
      }
      return reasons;
    }
    if (baseKind === 'collection') {
      if (baseCollection.tool !== candCollection.tool) {
        add('collection-tool-different', 'W04 采集工具标识不一致（双方为不同白名单采集工具）');
      }
      if (baseCollection.line !== candCollection.line) {
        add('collection-line-different', 'W04 采集线别不同：基线 ' + w06LineLabel(baseCollection.line) + ' / 候选 ' + w06LineLabel(candCollection.line));
      }
      if (baseCollection.target !== candCollection.target) {
        add('collection-target-different', 'W04 采集目标不同：基线 ' + w06CollectionTargetLabel(baseCollection.target) +
          ' / 候选 ' + w06CollectionTargetLabel(candCollection.target));
      }
      if (baseCollection.scope !== candCollection.scope) {
        add('collection-scope-different', 'W04 采集范围不同：基线 ' + w06ScopeLabel(baseCollection.scope, false) +
          ' / 候选 ' + w06ScopeLabel(candCollection.scope, false));
      }
      if (baseCollection.cpuBasis !== candCollection.cpuBasis) {
        add('collection-cpu-basis-different', 'W04 CPU 口径不同：基线 ' + w06CpuBasisLabel(baseCollection.cpuBasis) +
          ' / 候选 ' + w06CpuBasisLabel(candCollection.cpuBasis));
      }
      if (baseCollection.rssUnit !== candCollection.rssUnit) {
        add('collection-rss-unit-different', 'W04 RSS 单位不同：基线 ' + w06RssUnitLabel(baseCollection.rssUnit) +
          ' / 候选 ' + w06RssUnitLabel(candCollection.rssUnit));
      }
      if (baseCollection.logicalCpus !== candCollection.logicalCpus) {
        add('collection-logical-cpus-different', 'W04 逻辑核数不同：基线 ' + baseCollection.logicalCpus + ' 核，候选 ' + candCollection.logicalCpus + ' 核');
      }
      if (baseCollection.sampleIntervalMs !== candCollection.sampleIntervalMs) {
        add('collection-interval-different', 'W04 采样间隔不同：基线 ' + baseCollection.sampleIntervalMs +
          ' ms，候选 ' + candCollection.sampleIntervalMs + ' ms');
      }
      if (baseCollection.timeoutMs !== candCollection.timeoutMs) {
        add('collection-timeout-different', 'W04 采集超时不同：基线 ' + baseCollection.timeoutMs +
          ' ms，候选 ' + candCollection.timeoutMs + ' ms');
      }
      if (bMeta.source !== cMeta.source) {
        add('source-different', '数据来源不同：基线 ' + w06SourceSafeLabel(bMeta.source) + '，候选 ' + w06SourceSafeLabel(cMeta.source));
      }
    } else {
      if (baseMonitor.tool !== candMonitor.tool) {
        add('monitor-tool-different', 'W05 监控工具标识不一致（双方为不同白名单监控工具）');
      }
      if (baseMonitor.line !== candMonitor.line) {
        add('monitor-line-different', 'W05 监控线别不同');
      }
      if (baseMonitor.target !== candMonitor.target) {
        add('monitor-target-different', 'W05 监控目标不同：基线 ' + w06MonitorTargetLabel(baseMonitor.target) +
          ' / 候选 ' + w06MonitorTargetLabel(candMonitor.target));
      }
      if (baseMonitor.scope !== candMonitor.scope) {
        add('monitor-scope-different', 'W05 监控范围不同：基线 ' + w06ScopeLabel(baseMonitor.scope, true) +
          ' / 候选 ' + w06ScopeLabel(candMonitor.scope, true));
      }
      if (baseMonitor.cpuBasis !== candMonitor.cpuBasis) {
        add('monitor-cpu-basis-different', 'W05 CPU 口径不同：基线 ' + w06CpuBasisLabel(baseMonitor.cpuBasis) +
          ' / 候选 ' + w06CpuBasisLabel(candMonitor.cpuBasis));
      }
      if (baseMonitor.rssUnit !== candMonitor.rssUnit) {
        add('monitor-rss-unit-different', 'W05 RSS 单位不同：基线 ' + w06RssUnitLabel(baseMonitor.rssUnit) +
          ' / 候选 ' + w06RssUnitLabel(candMonitor.rssUnit));
      }
      if (baseMonitor.logicalCpus !== candMonitor.logicalCpus) {
        add('monitor-logical-cpus-different', 'W05 逻辑核数不同：基线 ' + baseMonitor.logicalCpus + ' 核，候选 ' + candMonitor.logicalCpus + ' 核');
      }
      if (baseMonitor.intervalMs !== candMonitor.intervalMs) {
        add('monitor-interval-different', 'W05 采样间隔不同：基线 ' + baseMonitor.intervalMs +
          ' ms，候选 ' + candMonitor.intervalMs + ' ms');
      }
      if (baseMonitor.thresholds.cpuPct !== candMonitor.thresholds.cpuPct ||
          baseMonitor.thresholds.memoryMB !== candMonitor.thresholds.memoryMB) {
        add('monitor-thresholds-different', '监控阈值不同：基线 CPU ≥ ' + baseMonitor.thresholds.cpuPct +
          '% / 内存 ≥ ' + baseMonitor.thresholds.memoryMB + ' MB；候选 CPU ≥ ' + candMonitor.thresholds.cpuPct +
          '% / 内存 ≥ ' + candMonitor.thresholds.memoryMB + ' MB');
      }
      if (baseMonitor.downsamplePolicy !== candMonitor.downsamplePolicy) {
        add('monitor-downsample-policy-different', '监控下采样策略不同：基线「' +
          w06DownsamplePolicyLabel(baseMonitor.downsamplePolicy) + '」 vs 候选「' +
          w06DownsamplePolicyLabel(candMonitor.downsamplePolicy) + '」');
      }
      if (baseModel.resourceInfo.incompleteMonitor || candModel.resourceInfo.incompleteMonitor) {
        add('monitor-incomplete', '监控会话不完整：基线状态' + w06MonitorStatusLabel(baseMonitor.status) +
          '（complete=' + baseMonitor.complete + '），候选状态' + w06MonitorStatusLabel(candMonitor.status) +
          '（complete=' + candMonitor.complete + '）；仅覆盖已记录片段，不作完整会话判定');
      }
      if (baseModel.resourceInfo.pausedMonitor || candModel.resourceInfo.pausedMonitor) {
        add('monitor-paused', '监控会话含暂停：基线 ' + baseMonitor.pauseCount + ' 次，候选 ' +
          candMonitor.pauseCount + ' 次；采样不连续');
      }
      if (baseMonitor.sampleCount !== candMonitor.sampleCount) {
        add('monitor-raw-sample-count-different', '监控原始样本数不同：基线 ' + baseMonitor.sampleCount +
          ' 点，候选 ' + candMonitor.sampleCount + ' 点');
      }
      var baseDown = baseMonitor.downsampled === true || baseMonitor.downsamplePolicy !== 'none' ||
        baseMonitor.sampleCount > baseMonitor.snapshotSampleCount;
      var candDown = candMonitor.downsampled === true || candMonitor.downsamplePolicy !== 'none' ||
        candMonitor.sampleCount > candMonitor.snapshotSampleCount;
      if (baseDown || candDown) {
        add('monitor-downsampled', '监控快照下采样策略说明：基线 ' + baseMonitor.snapshotSampleCount + '/' +
          baseMonitor.sampleCount + ' 点「' + w06DownsamplePolicyLabel(baseMonitor.downsamplePolicy) +
          '」，候选 ' + candMonitor.snapshotSampleCount + '/' + candMonitor.sampleCount + ' 点「' +
          w06DownsamplePolicyLabel(candMonitor.downsamplePolicy) +
          '」；快照均值与峰值仅代表快照统计范围，不是全程真均值，异常起止边界无法精确确定，因此不作异常判定');
      }
      if (bMeta.source !== cMeta.source) {
        add('source-different', '数据来源不同：基线 ' + w06SourceSafeLabel(bMeta.source) + '，候选 ' + w06SourceSafeLabel(cMeta.source));
      }
    }
    return reasons;
  }

  function w06MetricEvaluation(evaluated, applicable, abnormal, notEvaluatedLabel, notApplicableLabel) {
    if (!evaluated) {
      return {
        status: 'not-evaluated',
        label: notEvaluatedLabel,
        evaluated: false,
        abnormal: null,
        applicable: applicable !== false
      };
    }
    if (applicable === false) {
      return {
        status: 'not-applicable',
        label: notApplicableLabel,
        evaluated: false,
        abnormal: null,
        applicable: false
      };
    }
    return {
      status: abnormal ? 'evaluated-abnormal' : 'evaluated-normal',
      label: abnormal ? '达到规则' : '未达到规则',
      evaluated: true,
      abnormal: !!abnormal,
      applicable: true
    };
  }

  function w06SafeRunDescriptor(dataset, alias, model) {
    var info = model.resourceInfo;
    var metrics = getResourceMetrics(dataset.resources.samples);
    return {
      alias: alias,
      sourceType: dataset.meta.source,
      sourceLabel: w06SourceLabel(dataset.meta.source),
      snapshotKind: model.kind,
      snapshotKindLabel: model.kindLabel,
      timezone: dataset.meta.timezone,
      generatedAt: w06UtcIso(parseTimeMs(dataset.meta.generatedAt)),
      generatedAtLocal: w06LocalTime(w06UtcIso(parseTimeMs(dataset.meta.generatedAt)), dataset.meta.timezone),
      sampleCount: dataset.resources.samples.length,
      metrics: w06SafeMetrics(metrics),
      downsampled: info.downsampled,
      incompleteMonitor: info.incompleteMonitor,
      pausedMonitor: info.pausedMonitor,
      monitor: w06MonitorSummary(dataset, info),
      collection: w06CollectionSummary(dataset, info)
    };
  }

  function w06CompareRowInterpretation(row, rules) {
    var baseStatus = row.baseline ? row.baseline.status : null;
    var candStatus = row.candidate ? row.candidate.status : null;
    var absRule = w06Num(rules.durationSlowerAbsMs, 0);
    var pctRule = w06Num(rules.durationSlowerPct, 2);
    if (row.category === 'new_failed') return '基线通过 → 候选失败（新增失败，计入退化）';
    if (row.category === 'persistent_failed') return '基线与候选均失败（持续失败）';
    if (row.category === 'recovered') return '基线失败 → 候选通过（恢复）';
    if (row.category === 'added') return '仅候选存在（新增，不计入退化统计）';
    if (row.category === 'missing') return '仅基线存在（缺失，不参与恢复或改善统计）';
    if (row.category === 'non_comparable') {
      return '状态不可比较（基线 ' + (TEST_STATUS_LABELS[baseStatus] || '未知') + ' / 候选 ' +
        (TEST_STATUS_LABELS[candStatus] || '未知') + '），不判为退化或恢复';
    }
    if (row.category === 'slower') {
      return '基线通过 → 候选通过；耗时增加 ' + w06Num(row.durationDeltaMs, 0) + ' ms（' +
        w06Num(row.durationDeltaPct, 2) + '%），同时达到当前规则阈值（≥' + absRule + ' ms 且 ≥' + pctRule + '%）';
    }
    if (row.monitorSession) {
      return '监控会话时长仅展示，不参与明显变慢判定（会话时长非单测耗时）；当前规则下无显著变化';
    }
    if (row.baseline && row.candidate && row.baseline.status === 'passed' && row.candidate.status === 'passed' &&
        typeof row.baseline.durationMs === 'number' && row.baseline.durationMs <= 0) {
      return '基线通过 → 候选通过；基线耗时为 0，相对耗时变化不适用（零分母），未判定明显变慢';
    }
    return '基线通过 → 候选通过；未同时达到当前耗时变慢阈值（≥' + absRule + ' ms 且 ≥' + pctRule + '%）';
  }

  function w06RowDurationEvaluation(row, rules) {
    if (row.category === 'slower') {
      return { status: 'evaluated-abnormal', code: 'slower', label: '达到规则（明显变慢）', evaluated: true, abnormal: true };
    }
    if (row.category === 'unchanged') {
      if (row.monitorSession) {
        return { status: 'not-applicable', code: 'monitor-session-excluded', label: '不适用（监控会话时长仅展示，不参与明显变慢判定）', evaluated: false, abnormal: null };
      }
      if (row.baseline && row.candidate && row.baseline.status === 'passed' && row.candidate.status === 'passed' &&
          typeof row.baseline.durationMs === 'number' && row.baseline.durationMs <= 0) {
        return { status: 'not-applicable', code: 'zero-baseline-duration', label: '不适用（基线耗时为 0，零分母不计算相对变化，未判定明显变慢）', evaluated: false, abnormal: null };
      }
      return { status: 'evaluated-normal', code: 'within-rule', label: '未达到规则（无明显变慢）', evaluated: true, abnormal: false };
    }
    return { status: 'not-applicable', code: 'status-change-or-missing', label: '不适用（按状态/存在性分类，不参与耗时速率判定）', evaluated: false, abnormal: null };
  }

  function buildW06ComparisonReport(baselineDataset, candidateDataset, rawOptions) {
    var options = isPlainObject(rawOptions) ? rawOptions : {};
    var rules = normalizeCompareRules(options.rules);
    var baselineAlias = w06SafeRunAlias(options.baselineAlias, '运行-01');
    var candidateAlias = w06SafeRunAlias(options.candidateAlias, '运行-02');
    var baseModel = buildW06DebugModel(baselineDataset);
    var candModel = buildW06DebugModel(candidateDataset);
    var baseCtx = baseModel.aliasContext;
    var candCtx = candModel.aliasContext;
    var comparison = compareDatasets(baselineDataset, candidateDataset, rules);
    var res = comparison.resources;
    var sameRun = baselineDataset === candidateDataset ||
      (runIdentity(baselineDataset) === runIdentity(candidateDataset) &&
        fingerprintDataset(baselineDataset) === fingerprintDataset(candidateDataset));
    var rows = comparison.tests.map(function (row, index) {
      var ref = '对比项-' + w06Pad(index + 1, 3);
      function safeSide(side, dataset, ctx) {
        var record = row[side];
        if (!record) return null;
        return {
          present: true,
          taskAlias: ctx.taskAliasById.get(row.taskId) || null,
          testAlias: ctx.testAliasByKey.get(w06Key(row.taskId, row.testId)) || null,
          status: record.status,
          statusLabel: TEST_STATUS_LABELS[record.status] || '未知',
          durationMs: record.durationMs,
          failureAlias: record.failureId ? ctx.failureAliasById.get(record.failureId) || null : null,
          logAlias: record.logId ? ctx.logAliasById.get(record.logId) || null : null
        };
      }
      var safe = {
        ref: ref,
        line: row.line,
        lineLabel: w06LineLabel(row.line),
        category: row.category,
        categoryLabel: COMPARE_CATEGORY_LABELS[row.category] || '未知类别',
        presence: row.presence,
        presenceKind: row.presenceKind || null,
        baseline: safeSide('baseline', baselineDataset, baseCtx),
        candidate: safeSide('candidate', candidateDataset, candCtx),
        durationDeltaMs: row.durationDeltaMs,
        durationDeltaPct: row.durationDeltaPct,
        durationDeltaPctApplicable: typeof row.durationDeltaPct === 'number' && Number.isFinite(row.durationDeltaPct),
        slower: !!row.slower,
        monitorSession: !!row.monitorSession,
        durationRegressionExcluded: !!row.durationRegressionExcluded,
        durationEvaluation: w06RowDurationEvaluation(row, rules),
        interpretation: w06CompareRowInterpretation(row, rules)
      };
      if (safe.monitorSession) {
        if (safe.category === 'unchanged') {
          safe.interpretation = '监控会话时长仅展示，不参与明显变慢判定（会话时长非单测耗时）；当前规则下无显著变化';
        } else {
          safe.interpretation += '；监控会话时长仅展示，不参与明显变慢判定';
        }
      }
      return safe;
    });
    var counts = {
      total: comparison.counts.total,
      new_failed: comparison.counts.new_failed,
      persistent_failed: comparison.counts.persistent_failed,
      recovered: comparison.counts.recovered,
      slower: comparison.counts.slower,
      unchanged: comparison.counts.unchanged,
      added: comparison.counts.added,
      missing: comparison.counts.missing,
      non_comparable: comparison.counts.non_comparable,
      regressions: comparison.counts.regressions
    };
    var rulesCopy = {
      durationSlowerPct: rules.durationSlowerPct,
      durationSlowerAbsMs: rules.durationSlowerAbsMs,
      cpuAvgDeltaPp: rules.cpuAvgDeltaPp,
      cpuPeakDeltaPp: rules.cpuPeakDeltaPp,
      memoryPeakPct: rules.memoryPeakPct
    };
    var thresholds = {
      baseline: baseModel.resourceInfo.thresholds ? Object.assign({}, baseModel.resourceInfo.thresholds) : null,
      candidate: candModel.resourceInfo.thresholds ? Object.assign({}, candModel.resourceInfo.thresholds) : null
    };
    var reviewReasons = res.comparable ? [] : w06BuildComparisonReviewReasons(baselineDataset, candidateDataset, baseModel, candModel, res);
    if (!res.comparable && reviewReasons.length === 0) {
      reviewReasons.push({ code: 'not-comparable-general', text: '资源采样条件不一致，资源变化未判定' });
    }
    var reviewReasonTexts = reviewReasons.map(function (item) { return item.text; });
    var evaluated = !!res.comparable;
    var evaluationReasonCode = !res.hasBothSamples ? 'missing-samples' : (!res.comparable ? 'not-comparable' : 'comparable');
    var notEvaluatedLabel = !res.hasBothSamples ? '未判定（缺少资源采样）' : '未判定（资源口径不可比）';
    var cpuAvgEval = w06MetricEvaluation(evaluated, true, res.cpuAvgAbnormal, notEvaluatedLabel, '不适用');
    var cpuPeakEval = w06MetricEvaluation(evaluated, true, res.cpuPeakAbnormal, notEvaluatedLabel, '不适用');
    var memoryPeakEval = w06MetricEvaluation(evaluated, !!res.memoryRelativeApplicable, res.memoryPeakAbnormal,
      notEvaluatedLabel, '不适用（基线内存峰值为 0，零分母不计算相对变化，未判定）');
    var anyEvaluatedAbnormal = evaluated
      ? (cpuAvgEval.evaluated && cpuAvgEval.abnormal === true ||
         cpuPeakEval.evaluated && cpuPeakEval.abnormal === true ||
         memoryPeakEval.evaluated && memoryPeakEval.abnormal === true)
      : null;
    var evaluation = {
      evaluated: evaluated,
      status: !evaluated ? 'not-evaluated' : (anyEvaluatedAbnormal ? 'evaluated-abnormal' : 'evaluated-normal'),
      verdict: !evaluated ? 'not-evaluated' : (anyEvaluatedAbnormal ? 'abnormal' : 'normal'),
      label: !evaluated
        ? notEvaluatedLabel
        : (anyEvaluatedAbnormal
          ? '已判定：达到规则'
          : (res.memoryRelativeApplicable ? '已判定：未达到规则' : '已判定：CPU 指标未达到规则；内存相对项不适用')),
      reasonCode: evaluationReasonCode,
      reasonTexts: reviewReasonTexts.slice(),
      abnormal: anyEvaluatedAbnormal,
      note: !evaluated
        ? '资源变化未作异常判定，仅展示快照统计范围观察差值；未判定不等同于“未达到规则”。'
        : (!res.memoryRelativeApplicable
          ? 'CPU 指标已按当前规则判定；内存峰值相对变化不适用（基线内存峰值为 0，零分母不计算）。'
          : '全部适用资源指标已按当前规则判定。')
    };
    var safeMetricsBaseline = w06SafeMetrics(res.metrics.baseline);
    var safeMetricsCandidate = w06SafeMetrics(res.metrics.candidate);
    var safeResources = {
      rules: rulesCopy,
      comparable: evaluated,
      hasBothSamples: !!res.hasBothSamples,
      collectionChecked: !!res.collectionChecked,
      monitorChecked: !!res.monitorChecked,
      metrics: {
        baseline: safeMetricsBaseline,
        candidate: safeMetricsCandidate
      },
      comparisons: {
        cpuAvg: {
          baseline: safeMetricsBaseline ? safeMetricsBaseline.cpuAvg : null,
          candidate: safeMetricsCandidate ? safeMetricsCandidate.cpuAvg : null,
          deltaPp: res.cpuAvgDeltaPp,
          ruleDeltaPp: rulesCopy.cpuAvgDeltaPp,
          evaluation: cpuAvgEval
        },
        cpuPeak: {
          baseline: safeMetricsBaseline ? safeMetricsBaseline.cpuPeak : null,
          candidate: safeMetricsCandidate ? safeMetricsCandidate.cpuPeak : null,
          deltaPp: res.cpuPeakDeltaPp,
          ruleDeltaPp: rulesCopy.cpuPeakDeltaPp,
          evaluation: cpuPeakEval
        },
        memoryPeak: {
          baseline: safeMetricsBaseline ? safeMetricsBaseline.memoryPeak : null,
          candidate: safeMetricsCandidate ? safeMetricsCandidate.memoryPeak : null,
          deltaMB: res.memoryPeakDeltaMB,
          deltaPct: res.memoryRelativeApplicable ? res.memoryPeakDeltaPct : null,
          relativeApplicable: !!res.memoryRelativeApplicable,
          rulePct: rulesCopy.memoryPeakPct,
          evaluation: memoryPeakEval
        }
      },
      evaluation: evaluation,
      cpuAvgDeltaPp: res.cpuAvgDeltaPp,
      cpuPeakDeltaPp: res.cpuPeakDeltaPp,
      memoryPeakDeltaMB: res.memoryPeakDeltaMB,
      memoryPeakDeltaPct: res.memoryRelativeApplicable ? res.memoryPeakDeltaPct : null,
      memoryRelativeApplicable: !!res.memoryRelativeApplicable,
      cpuAvgAbnormal: cpuAvgEval.abnormal,
      cpuPeakAbnormal: cpuPeakEval.abnormal,
      memoryPeakAbnormal: memoryPeakEval.abnormal,
      anyAbnormal: evaluation.abnormal,
      reviewReasons: reviewReasons,
      mismatchReasons: reviewReasonTexts.slice(),
      monitorScope: {
        anyMonitor: !!res.monitorScope.anyMonitor,
        anyDownsampled: !!res.monitorScope.anyDownsampled,
        anyIncomplete: baseModel.resourceInfo.incompleteMonitor || candModel.resourceInfo.incompleteMonitor,
        anyNonFullSession: !!res.monitorScope.anyIncomplete,
        anyPaused: !!res.monitorScope.anyPaused,
        fullSessionMeansComparable: !!res.monitorScope.fullSessionMeansComparable,
        baseline: w06SafeMonitorScope(res.monitorScope.baseline),
        candidate: w06SafeMonitorScope(res.monitorScope.candidate)
      },
      thresholds: thresholds
    };
    var trulyIncomplete = baseModel.resourceInfo.incompleteMonitor || candModel.resourceInfo.incompleteMonitor;
    var trulyPaused = baseModel.resourceInfo.pausedMonitor || candModel.resourceInfo.pausedMonitor;
    var dataLimits = [];
    function addLimit(code, text) { dataLimits.push({ code: code, text: text }); }
    if (sameRun) {
      addLimit('same-run', '基线与候选为同一运行或内容一致的运行，差值均为 0；不构成回归、改善或因果证据。');
    }
    if (!res.comparable) {
      addLimit('resources-not-comparable', '资源对比不可比（' + reviewReasons.length +
        ' 项原因，详见资源变化与可比性/结构化 reviewReasons）；资源变化未判定，仅展示快照范围观察差值，不作资源异常判定。');
    }
    if (safeResources.monitorScope.anyDownsampled) {
      addLimit('downsampled-comparison', '监控快照包含保峰下采样：均值与峰值仅代表快照统计范围，不是全程真均值；异常起止边界无法由快照精确确定。');
    }
    if (trulyIncomplete) {
      addLimit('incomplete-monitor-comparison', '监控会话不完整：仅覆盖已记录片段，不能外推完整会话资源状态。');
    }
    if (trulyPaused) {
      addLimit('paused-monitor-comparison', '监控会话含暂停：采样不连续，存在时间空档。');
    }
    var skipSideLimitCodes = ['causal-boundary', 'downsampled', 'incomplete-monitor', 'paused-monitor'];
    baseModel.dataLimits.forEach(function (item) {
      if (includes(skipSideLimitCodes, item.code)) return;
      addLimit('baseline-' + item.code, '基线 ' + baselineAlias + '：' + item.text);
    });
    candModel.dataLimits.forEach(function (item) {
      if (includes(skipSideLimitCodes, item.code)) return;
      addLimit('candidate-' + item.code, '候选 ' + candidateAlias + '：' + item.text);
    });
    addLimit('causal-boundary', '对比仅基于当前选中的基线→候选运行、当前规则与快照可见字段；观测差异与时间邻近仅表示相关，不构成根因、责任归属或代码因果证明。');
    var confidence = w06ConfidenceFromLimits({ dataLimits: [] }, dataLimits, false);
    var boundaryParts = [
      '对比边界：仅针对当前选中的基线→候选运行、当前规则与快照可见字段；观测差异与时间邻近不等于代码因果或责任归属，需回到原始日志、代码与复现实验复核。'
    ];
    if (sameRun) boundaryParts.push('基线与候选为同一运行/内容，不判为回归或改善。');
    if (!res.comparable) boundaryParts.push('资源采样条件不可比或缺失，资源差值仅展示、不作异常判定。');
    if (safeResources.monitorScope.anyDownsampled) boundaryParts.push('监控快照为保峰下采样，均值/峰值仅快照统计范围（非全程真均值），异常边界无法精确确定。');
    if (trulyIncomplete || trulyPaused) boundaryParts.push('监控会话不完整或含暂停，结论仅覆盖已记录片段。');
    confidence.boundary = boundaryParts.join('');
    var conclusions = [];
    var suggestions = [];
    function addConclusion(severity, title, detailText, evidenceRefs, conf, priority) {
      var id = 'C' + (conclusions.length + 1);
      var c = conf || 'high';
      conclusions.push({
        id: id,
        severity: severity,
        severityLabel: W06_SEVERITY_LABELS[severity] || severity,
        title: title,
        detail: detailText,
        evidenceRefs: evidenceRefs || [],
        confidence: c,
        confidenceLabel: W06_CONFIDENCE_LABELS[c] || c,
        _priority: typeof priority === 'number' ? priority : (severity === 'error' ? 0 : severity === 'warning' ? 1 : severity === 'info' ? 5 : 8)
      });
    }
    function addSuggestion(text, basedOn, conf, priority) {
      var id = 'S' + (suggestions.length + 1);
      var c = conf || 'high';
      suggestions.push({
        id: id,
        text: text,
        basedOn: basedOn && basedOn.length ? basedOn : ['数据限制'],
        confidence: c,
        confidenceLabel: W06_CONFIDENCE_LABELS[c] || c,
        _priority: typeof priority === 'number' ? priority : 5
      });
    }
    var rowRefs = rows.map(function (row) { return row.ref; });
    var newFailedRows = rows.filter(function (row) { return row.category === 'new_failed'; });
    var slowerRows = rows.filter(function (row) { return row.category === 'slower'; });
    var recoveredRows = rows.filter(function (row) { return row.category === 'recovered'; });
    var persistentRows = rows.filter(function (row) { return row.category === 'persistent_failed'; });
    var monitorRows = rows.filter(function (row) { return row.monitorSession; });
    var otherRows = rows.filter(function (row) {
      return row.category === 'added' || row.category === 'missing' || row.category === 'non_comparable';
    });
    var compareConfidence = confidence.level;
    if (sameRun) {
      addConclusion(
        'info',
        '基线与候选为同一运行或内容一致',
        '两侧内容一致，所有差值为 0；不判为回归、改善或资源异常。',
        [],
        'high',
        9
      );
      addSuggestion('选择不同的基线与候选运行后重新生成对比报告；同一运行的 0 差值不能作为验证证据。', ['对比范围'], 'high', 9);
    } else if (counts.new_failed > 0 || counts.slower > 0) {
      var regressionRows = newFailedRows.concat(slowerRows);
      var regressionRefs = regressionRows.map(function (row) { return row.ref; });
      addConclusion(
        'error',
        '发现 ' + counts.regressions + ' 项退化（新增失败 ' + counts.new_failed + '、明显变慢 ' + counts.slower + '）',
        '新增失败 ' + counts.new_failed + ' 项、明显变慢 ' + counts.slower +
          ' 项；耗时变慢需同时达到当前规则阈值（相对 ≥' + w06Num(rules.durationSlowerPct, 2) + '% 且绝对 ≥' +
          w06Num(rules.durationSlowerAbsMs, 0) + ' ms）；W05 监控会话时长仅展示，不参与明显变慢判定。',
        regressionRefs,
        compareConfidence
      );
      addSuggestion(
        '优先核对退化项 ' + regressionRefs.slice(0, 4).join('、') + (regressionRefs.length > 4 ? ' 等' : '') +
          ' 的基线/候选状态、耗时变化与失败日志别名，在工作台 W02 对照时间窗与采样证据；观察差异不等于代码根因。',
        regressionRefs.slice(0, 8),
        compareConfidence,
        0
      );
    } else {
      addConclusion(
        'ok',
        '当前规则下未发现新增失败或明显变慢',
        '新增失败 0、明显变慢 0；持续失败 ' + counts.persistent_failed + '、恢复 ' + counts.recovered +
          '、新增 ' + counts.added + '、缺失 ' + counts.missing + '、不可比较 ' + counts.non_comparable + '、无显著变化 ' + counts.unchanged +
          '。耗时规则：相对 ≥' + w06Num(rules.durationSlowerPct, 2) + '% 且绝对 ≥' + w06Num(rules.durationSlowerAbsMs, 0) + ' ms。',
        rowRefs.slice(0, 12),
        compareConfidence
      );
    }
    if (counts.recovered > 0) {
      var recoveredRefs = recoveredRows.map(function (row) { return row.ref; });
      addConclusion('info', '发现 ' + counts.recovered + ' 项恢复', '基线失败 → 候选通过；恢复项不计入退化，但仍需结合候选日志与规则核对。', recoveredRefs, compareConfidence);
      addSuggestion('核对恢复项 ' + recoveredRefs.slice(0, 4).join('、') + ' 的候选测试与日志别名，确认修复证据与时间顺序。', recoveredRefs.slice(0, 8), compareConfidence);
    }
    if (counts.persistent_failed > 0) {
      var persistentRefs = persistentRows.map(function (row) { return row.ref; });
      addConclusion('warning', '存在 ' + counts.persistent_failed + ' 项持续失败', '基线与候选均为失败；不判为新增失败或恢复。', persistentRefs, compareConfidence, 0);
      addSuggestion('持续失败项 ' + persistentRefs.slice(0, 4).join('、') + ' 仍应结合失败日志别名与 W02 时间窗排查；报告不推断责任归属。', persistentRefs.slice(0, 8), compareConfidence, 0);
    }
    if (otherRows.length > 0) {
      var otherRefs = otherRows.map(function (row) { return row.ref; });
      addConclusion(
        'info',
        '存在新增/缺失/不可比较项（共 ' + otherRows.length + ' 项）',
        '新增 ' + counts.added + '、缺失 ' + counts.missing + '、不可比较 ' + counts.non_comparable +
          '；这些项不参与退化或恢复计数。',
        otherRefs,
        compareConfidence
      );
    }
    if (monitorRows.length > 0) {
      var monitorRowRefs = monitorRows.map(function (row) { return row.ref; });
      addConclusion(
        'info',
        '监控会话时长仅展示',
        '检测到 ' + monitorRows.length + ' 项 W05 监控会话测试行；会话时长不是单测耗时，不参与明显变慢判定，仅展示差值。',
        monitorRowRefs,
        'high'
      );
    }
    var resSummaryText = res.hasBothSamples
      ? 'CPU 均值 ' + w06Num(res.metrics.baseline.cpuAvg, 4) + '% → ' + w06Num(res.metrics.candidate.cpuAvg, 4) +
        '%（' + w06Num(res.cpuAvgDeltaPp, 4) + ' pp），CPU 峰值 ' + w06Num(res.metrics.baseline.cpuPeak, 4) + '% → ' +
        w06Num(res.metrics.candidate.cpuPeak, 4) + '%（' + w06Num(res.cpuPeakDeltaPp, 4) + ' pp），内存峰值 ' +
        w06Num(res.metrics.baseline.memoryPeak, 2) + ' MB → ' + w06Num(res.metrics.candidate.memoryPeak, 2) + ' MB（变化 ' +
        w06Num(res.memoryPeakDeltaMB, 2) + ' MB' +
        (res.memoryRelativeApplicable ? ' / ' + w06Num(res.memoryPeakDeltaPct, 2) + '%' : ' / 相对变化不适用（基线峰值为 0，零分母）') + '）'
      : '双方或一侧无资源采样，观察值不完整';
    if (!res.hasBothSamples) {
      addConclusion(
        'warning',
        '资源采样不足：资源变化未判定',
        '评估状态：' + evaluation.label + '；原因：' + (reviewReasonTexts.join('；') || '双方或一侧无资源采样') +
          '。仅展示可用观察值，不作资源异常判定，也不将缺少采样表述为“未达到规则”。',
        ['资源对比'],
        'medium',
        0
      );
      addSuggestion('补齐基线与候选的 CPU/RSS 采样后再评估资源变化；当前不能根据缺失采样判断异常或回归。', ['资源对比'], 'medium', 1);
    } else if (res.comparable) {
      if (anyEvaluatedAbnormal) {
        var abnormalParts = [];
        if (cpuAvgEval.evaluated && cpuAvgEval.abnormal) abnormalParts.push('CPU 均值上升 ' + w06Num(res.cpuAvgDeltaPp, 4) + ' pp ≥ 规则 ' + w06Num(rules.cpuAvgDeltaPp, 2) + ' pp');
        if (cpuPeakEval.evaluated && cpuPeakEval.abnormal) abnormalParts.push('CPU 峰值上升 ' + w06Num(res.cpuPeakDeltaPp, 4) + ' pp ≥ 规则 ' + w06Num(rules.cpuPeakDeltaPp, 2) + ' pp');
        if (memoryPeakEval.evaluated && memoryPeakEval.abnormal) abnormalParts.push('内存峰值上升 ' + w06Num(res.memoryPeakDeltaPct, 2) + '% ≥ 规则 ' + w06Num(rules.memoryPeakPct, 2) + '%');
        addConclusion('warning', '资源变化达到当前对比规则阈值',
          '评估状态：' + evaluation.label + '（达到规则）；' + resSummaryText + '；达到阈值：' + abnormalParts.join('；') + '。',
          ['资源对比'], compareConfidence, 0);
        addSuggestion('围绕达到规则的资源指标与对应运行时间窗，在工作台 W02 核对峰值时刻、日志与任务变化；同步变化不等于代码因果。', ['资源对比'], compareConfidence, 1);
      } else {
        var memoryRuleText = memoryPeakEval.evaluated
          ? '变化 ' + w06Num(res.memoryPeakDeltaMB, 2) + ' MB / ' + w06Num(res.memoryPeakDeltaPct, 2) + '%，规则 ≥ ' +
            w06Num(rules.memoryPeakPct, 2) + '%：未达到规则'
          : memoryPeakEval.label;
        addConclusion(
          'ok',
          res.memoryRelativeApplicable
            ? '可比采样下资源变化未达到当前规则阈值'
            : '可比采样下 CPU 指标未达到规则；内存峰值相对变化不适用',
          '评估状态：' + evaluation.label + '；' + resSummaryText +
            '；逐项判定：CPU 均值变化 ' + w06Num(res.cpuAvgDeltaPp, 4) + ' pp，规则 ≥' + w06Num(rules.cpuAvgDeltaPp, 2) +
            ' pp：' + cpuAvgEval.label + '；CPU 峰值变化 ' + w06Num(res.cpuPeakDeltaPp, 4) + ' pp，规则 ≥' +
            w06Num(rules.cpuPeakDeltaPp, 2) + ' pp：' + cpuPeakEval.label + '；内存峰值：' + memoryRuleText + '。',
          ['资源对比'],
          compareConfidence,
          8
        );
        addSuggestion('资源变化未达当前规则阈值；可结合日志、任务对齐与采样覆盖确认是否需要调整规则或补充更长采样。', ['资源对比'], compareConfidence, 9);
      }
    } else {
      var reasonSummaries = reviewReasons.map(function (item) {
        var idx = item.text.indexOf('：');
        return idx > 0 ? item.text.slice(0, idx) : item.text;
      });
      var mismatchSummary = reasonSummaries.length ? reasonSummaries.join('；') : '采样条件不一致';
      addConclusion(
        'warning',
        '资源口径不可比：资源变化未判定',
        '资源可比性：不可比；评估状态：' + evaluation.label + '；未判定原因（' + reviewReasons.length +
          ' 项，明细见资源变化与可比性）：' + mismatchSummary +
          '。观察值仅作展示（不代表未达到规则）：' + resSummaryText +
          '；未判定不等同于“未达到规则”，不作异常、回归或改善判定。',
        ['资源对比'],
        compareConfidence,
        0
      );
      addSuggestion(
        '先统一采样口径、点数、跨度、完整性与下采样策略，再对资源变化作异常判断；当前仅可核对快照范围差值，不能作为回归、改善或根因依据。',
        ['资源对比'],
        compareConfidence,
        1
      );
    }
    conclusions = w06FinalizeConclusions(conclusions);
    suggestions = w06FinalizeSuggestions(suggestions);
    var baseEvidence = w06SanitizeEvidence(baselineDataset, baseModel);
    var candEvidence = w06SanitizeEvidence(candidateDataset, candModel);
    var sameSource = baselineDataset.meta.source === candidateDataset.meta.source;
    var report = {
      reportType: W06_REPORT_FORMAT,
      formatVersion: W06_REPORT_VERSION,
      deterministic: true,
      kind: 'comparison',
      scope: {
        label: 'W03 选中的基线 → 候选对比',
        sourceType: sameSource ? baselineDataset.meta.source : 'mixed',
        sourceLabel: sameSource ? w06SourceLabel(baselineDataset.meta.source)
          : '混合来源（基线 ' + w06SourceLabel(baselineDataset.meta.source) + ' / 候选 ' + w06SourceLabel(candidateDataset.meta.source) + '）',
        snapshotKind: 'comparison',
        snapshotKindLabel: 'W03 基线 → 候选对比',
        snapshotCount: 2,
        timezone: baselineDataset.meta.timezone === candidateDataset.meta.timezone
          ? baselineDataset.meta.timezone : 'mixed',
        filter: { active: false, category: 'all', categoryLabel: '完整选中对比', line: 'all', lineLabel: '全部线别', taskAlias: null, taskSelected: false, taskLabel: '全部任务' },
        eventCounts: null,
        selectedEvent: null,
        comparison: {
          baselineAlias: baselineAlias,
          candidateAlias: candidateAlias,
          baseline: w06SafeRunDescriptor(baselineDataset, baselineAlias, baseModel),
          candidate: w06SafeRunDescriptor(candidateDataset, candidateAlias, candModel),
          rules: rulesCopy,
          thresholds: thresholds,
          coversAllSelectedRows: true
        }
      },
      conclusions: conclusions,
      suggestions: suggestions,
      confidence: confidence,
      dataLimits: dataLimits,
      timeline: [],
      focus: null,
      comparison: {
        sameRun: sameRun,
        counts: counts,
        rules: rulesCopy,
        thresholds: thresholds,
        rows: rows
      },
      resources: safeResources,
      evidence: {
        baseline: baseEvidence,
        candidate: candEvidence
      }
    };
    return report;
  }

  function w06MdCell(value) {
    if (value === null || value === undefined || value === '') return '—';
    return String(value).replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
  }

  function w06MdList(items, fallback) {
    return items && items.length ? items.map(function (item) { return '`' + item + '`'; }).join('、') : (fallback || '—');
  }

  function w06RefText(items, key, max) {
    if (!items || !items.length) return '';
    var list = items.slice(0, max).map(function (item) { return '`' + item[key] + '`'; });
    if (items.length > max) list.push('… 共 ' + items.length + ' 条（完整见结构化 JSON）');
    return list.join('、');
  }

  function w06StatusDuration(side) {
    if (!side) return '（不存在）';
    var parts = [];
    if (side.taskAlias) parts.push('任务 ' + side.taskAlias);
    if (side.testAlias) parts.push('测试 ' + side.testAlias);
    parts.push(side.statusLabel + (typeof side.durationMs === 'number' ? ' / ' + w06Num(side.durationMs, 0) + ' ms' : ''));
    if (side.failureAlias) parts.push('失败 ' + side.failureAlias);
    if (side.logAlias) parts.push('日志 ' + side.logAlias);
    return parts.join(' · ');
  }

  function w06DeltaText(deltaMs, deltaPct) {
    if (typeof deltaMs !== 'number' || !Number.isFinite(deltaMs)) return '—';
    var sign = deltaMs > 0 ? '+' : '';
    return sign + w06Num(deltaMs, 0) + ' ms' + (typeof deltaPct === 'number' && Number.isFinite(deltaPct)
      ? '（' + (deltaPct > 0 ? '+' : '') + w06Num(deltaPct, 2) + '%）'
      : '（相对变化不适用）');
  }

  function renderW06SingleMarkdown(report) {
    var lines = [];
    var scope = report.scope;
    lines.push('# W06 诊断报告 · 当前单份快照');
    lines.push('');
    lines.push('- 报告格式：`' + report.reportType + '` / 版本 `' + report.formatVersion + '`（确定性离线生成）');
    lines.push('- 报告范围：' + scope.label);
    lines.push('- 来源类型：' + scope.sourceLabel + '（`' + scope.sourceType + '`）');
    lines.push('- 快照类型：' + scope.snapshotKindLabel + '（`' + scope.snapshotKind + '`）');
    lines.push('- 时区：`' + scope.timezone + '`（事件同时给出 UTC ISO 时间与本地时间）');
    lines.push('- 当前筛选：类别=' + scope.filter.categoryLabel + '，线别=' + scope.filter.lineLabel + '，任务=' + scope.filter.taskLabel);
    lines.push('- 事件统计：纳入 ' + scope.eventCounts.included + ' / 全部 ' + scope.eventCounts.all + '（筛选排除 ' + scope.eventCounts.filteredOut + '）');
    lines.push('- 当前选中事件：' + (scope.selectedEvent ? '`' + scope.selectedEvent + '`' : '无'));
    lines.push('- 隐私说明：本报告采用白名单重建与稳定本地别名，仅含结构化数值、枚举、时间与固定模板文案；不包含导入的原始标题、标识、路径、自由文本日志、文件名、账号、密钥、HTML 或 Markdown 链接。');
    lines.push('');
    lines.push('## 诊断结论');
    report.conclusions.forEach(function (item) {
      lines.push('- **' + item.id + ' [' + item.severityLabel + '] ' + item.title + '**（置信度：' + item.confidenceLabel + '）');
      lines.push('  - 说明：' + item.detail);
      lines.push('  - 证据引用：' + w06MdList(item.evidenceRefs));
    });
    lines.push('');
    lines.push('## 时间线与事件证据');
    if (!report.timeline.length) {
      lines.push('- 当前范围没有关键事件。');
    } else {
      report.timeline.forEach(function (event) {
        var flags = [];
        if (event.isPeak) {
          flags.push(event.thresholdStatus === 'hit'
            ? '该指标命中阈值'
            : (event.thresholdStatus === 'below' ? '该指标未命中阈值' : '未设阈值'));
        } else if (event.isAnomaly) {
          flags.push('阈值命中');
        }
        if (event.sameTimeCount > 1) flags.push('同刻 ' + event.sameTimeCount + ' 项');
        lines.push('- `' + event.ref + '` · ' + event.categoryLabel + ' · ' + event.lineLabel + ' · ' +
          event.atLocal + '（' + event.at + '）· 时间置信度：' + event.timeConfidenceLabel +
          (flags.length ? ' · ' + flags.join(' / ') : ''));
        lines.push('  - 摘要：' + event.description);
        var refs = [];
        if (event.taskAlias) refs.push('任务 `' + event.taskAlias + '`');
        if (event.testAlias) refs.push('测试 `' + event.testAlias + '`');
        if (event.failureAlias) refs.push('失败 `' + event.failureAlias + '`');
        if (event.logAlias) refs.push('日志 `' + event.logAlias + '`');
        if (event.sampleAlias) refs.push('采样 `' + event.sampleAlias + '`');
        if (refs.length) lines.push('  - 关联证据：' + refs.join('、'));
      });
    }
    lines.push('');
    if (report.focus) {
      var focus = report.focus;
      lines.push('## 当前选中事件详情');
      lines.push('- 事件：`' + focus.eventRef + '` · ' + focus.event.categoryLabel + ' · ' + focus.event.atLocal + '（' + focus.event.at + '）');
      lines.push('- 摘要：' + focus.event.description);
      if (focus.task) lines.push('- 关联任务：`' + focus.task.alias + '`（线别 ' + focus.task.line + '，状态 ' + focus.task.status + '，更新时间 ' + focus.task.updatedAtLocal + '）');
      if (focus.test) lines.push('- 关联测试：`' + focus.test.alias + '`（状态 ' + focus.test.status + '，耗时 ' + w06Num(focus.test.durationMs, 0) + ' ms）');
      if (focus.failure) lines.push('- 失败记录：`' + focus.failure.alias + '`（测试 `' + (focus.failure.testAlias || '—') + '`，日志 `' + (focus.failure.logAlias || '—') + '`）');
      if (focus.associatedLog) {
        lines.push('- 关联日志：`' + focus.associatedLog.alias + '`（级别 ' + focus.associatedLog.level + '，' +
          focus.associatedLog.atLocal + '，与事件时间差 ' + focus.associatedLog.deltaMs + ' ms）');
      }
      if (focus.adjacentLogs.length) {
        lines.push('- 相邻日志：');
        focus.adjacentLogs.forEach(function (log) {
          lines.push('  - `' + log.alias + '` · 级别 ' + log.level + ' · ' + log.atLocal + ' · 时间差 ' + log.deltaMs +
            ' ms（' + log.relation + '）' + (log.taskAlias ? ' · 任务 `' + log.taskAlias + '`' : '') +
            (log.testAlias ? ' / 测试 `' + log.testAlias + '`' : ''));
        });
      } else {
        lines.push('- 相邻日志：无可用相邻日志（可能为空、被截断或筛选排除）。');
      }
      if (focus.nearbySamples.length) {
        lines.push('- 附近 CPU/RSS 采样：');
        focus.nearbySamples.forEach(function (sample) {
          var sampleFlags = [];
          if (sample.cpuThresholdHit) sampleFlags.push('CPU 命中阈值');
          if (sample.memoryThresholdHit) sampleFlags.push('内存命中阈值');
          if (sample.isCpuPeak) sampleFlags.push('CPU 峰值');
          if (sample.isMemoryPeak) sampleFlags.push('内存峰值');
          lines.push('  - `' + sample.alias + '` · ' + sample.atLocal + ' · 时间差 ' + sample.deltaMs +
            ' ms · CPU ' + w06Num(sample.cpuPct, 4) + '% · 内存 ' + w06Num(sample.memoryMB, 2) + ' MB' +
            (sampleFlags.length ? ' · ' + sampleFlags.join(' / ') : ''));
        });
      } else {
        lines.push('- 附近采样：无可用资源采样。');
      }
      lines.push('- 时间差与数据缺口：' + focus.gapInfo.note);
      if (focus.gapInfo.containingGap) {
        var cg = focus.gapInfo.containingGap;
        lines.push('  - 事件位于采样缺口内：' + cg.startAtLocal + '–' + cg.endAtLocal + '，间隔 ' + cg.gapMs + ' ms，估算缺失约 ' + cg.missingEstimate + ' 点。');
      }
      if (focus.gapInfo.gaps.length) {
        lines.push('  - 快照内采样缺口数：' + focus.gapInfo.gaps.length + '（明细见结构化 JSON 的 resources.gaps）。');
      }
      if (focus.sameTimeRefs.length > 1) {
        lines.push('- 同刻事件：' + w06MdList(focus.sameTimeRefs) + '（按时间、类别与稳定次序排列）。');
      }
      lines.push('');
    }
    lines.push('## 排查建议');
    report.suggestions.forEach(function (item) {
      lines.push('- **' + item.id + '** ' + item.text + '（依据：' + w06MdList(item.basedOn) + '；置信度：' + item.confidenceLabel + '）');
    });
    lines.push('');
    lines.push('## 置信边界');
    lines.push('- 总体置信度：' + report.confidence.label + '（`' + report.confidence.level + '`）');
    if (report.confidence.factors.length) lines.push('- 影响因素：' + report.confidence.factors.map(function (f) { return '`' + f + '`'; }).join('、'));
    lines.push('- 边界说明：' + report.confidence.boundary);
    lines.push('');
    lines.push('## 数据限制');
    report.dataLimits.forEach(function (item) {
      lines.push('- `' + item.code + '`：' + item.text);
    });
    lines.push('');
    lines.push('## 资源与采样摘要');
    var res = report.resources;
    lines.push('- 采样口径：' + res.meanScopeLabel + '（' + res.meanScope + '）');
    lines.push('- 采样点数：' + res.sampleCount + (res.rawSampleCount !== null ? ' 快照 / ' + res.rawSampleCount + ' 原始样本' : '') +
      '；下采样：' + (res.downsampled ? '是（' + res.downsamplePolicy + '）' : '否') +
      (res.intervalMs !== null ? '；声明间隔：' + w06Num(res.intervalMs, 0) + ' ms' : ''));
    if (res.thresholds) {
      lines.push('- 判定阈值：CPU ≥ ' + w06Num(res.thresholds.cpuPct, 2) + '%，内存 ≥ ' + w06Num(res.thresholds.memoryMB, 2) + ' MB');
    } else {
      lines.push('- 判定阈值：未声明（仅展示峰值，不判定资源异常）');
    }
    if (res.peaks.cpu) lines.push('- CPU 峰值：' + w06Num(res.peaks.cpu.value, 4) + '% @ ' + res.peaks.cpu.atLocal + '（`' + res.peaks.cpu.sampleAlias + '`）：' + res.peaks.cpu.thresholdBasis);
    if (res.peaks.memory) lines.push('- 内存峰值：' + w06Num(res.peaks.memory.value, 2) + ' MB @ ' + res.peaks.memory.atLocal + '（`' + res.peaks.memory.sampleAlias + '`）：' + res.peaks.memory.thresholdBasis);
    if (res.monitor) {
      lines.push('- 监控元数据：status=' + res.monitor.status + '，complete=' + res.monitor.complete +
        '，pauseCount=' + res.monitor.pauseCount + '，anomalyCount=' + res.monitor.anomalyCount +
        '，snapshotSampleCount=' + res.monitor.snapshotSampleCount + '，rawSampleCount=' + res.monitor.rawSampleCount);
    }
    if (res.anomalyClusters.length) {
      lines.push('- 快照阈值命中/异常摘要：');
      res.anomalyClusters.forEach(function (cluster, index) {
        lines.push('  - 簇 ' + (index + 1) + '：' + cluster.classification + '，命中 ' + cluster.hitCount + '/' +
          cluster.snapshotPoints + ' 点，' + cluster.startAtLocal + '–' + cluster.endAtLocal +
          '，边界确定：' + (cluster.boundaryCertain ? '是' : '否') + '，采样引用：' + w06MdList(cluster.sampleRefs.slice(0, 12)) +
          (cluster.sampleRefs.length > 12 ? '（其余见结构化 JSON）' : ''));
      });
    }
    if (res.gaps.length) {
      lines.push('- 采样缺口（' + res.gapAssessment + '）：' + res.gapNote);
      res.gaps.forEach(function (gap) {
        lines.push('  - `' + gap.startSampleAlias + '`→`' + gap.endSampleAlias + '`：' + gap.startAtLocal + '–' +
          gap.endAtLocal + '，间隔 ' + gap.gapMs + ' ms，期望 ' + w06Num(gap.expectedMs, 0) + ' ms，估算缺失约 ' + gap.missingEstimate + ' 点');
      });
    } else {
      lines.push('- 采样缺口：' + res.gapNote);
    }
    lines.push('');
    lines.push('## 结构化证据索引（完整数据见 JSON 报告）');
    lines.push('- 任务：' + w06RefText(report.evidence.tasks.map(function (t) {
      return { alias: t.alias + '（' + t.line + ' / ' + t.status + '）' };
    }), 'alias', 60));
    lines.push('- 测试：' + w06RefText(report.evidence.tests, 'alias', 60));
    if (report.evidence.failures.length) {
      lines.push('- 失败记录：' + w06RefText(report.evidence.failures.map(function (f) {
        return { alias: f.alias + '（任务 ' + f.taskAlias + ' / 测试 ' + f.testAlias + ' / 日志 ' + (f.logAlias || '—') + '）' };
      }), 'alias', 60));
    }
    if (report.evidence.logs.length) {
      lines.push('- 日志：' + w06RefText(report.evidence.logs.map(function (l) {
        return { alias: l.alias + '（' + l.level + ' / ' + l.atLocal + '）' };
      }), 'alias', 60));
    }
    lines.push('- 采样：' + report.evidence.samples.length + ' 点（别名、时间、CPU%、内存 MB 与阈值/峰值标记见 JSON 的 `evidence.samples`）');
    lines.push('');
    lines.push('---');
    lines.push('本报告由离线本地规则生成，未调用在线服务，不推断根因或责任归属。');
    return lines.join('\n') + '\n';
  }

  function renderW06ComparisonMarkdown(report) {
    var lines = [];
    var scope = report.scope;
    var comparison = report.comparison;
    var resources = report.resources;
    var rules = comparison.rules;
    lines.push('# W06 诊断报告 · W03 基线 → 候选对比');
    lines.push('');
    lines.push('- 报告格式：`' + report.reportType + '` / 版本 `' + report.formatVersion + '`（确定性离线生成）');
    lines.push('- 报告范围：' + scope.label + '（仅使用 W03 当前选中的基线与候选运行，不混入无关默认运行）');
    lines.push('- 对比运行：基线 `' + scope.comparison.baselineAlias + '` → 候选 `' + scope.comparison.candidateAlias + '`');
    lines.push('- 来源类型：' + scope.sourceLabel + '（`' + scope.sourceType + '`）');
    lines.push('- 基线快照：' + scope.comparison.baseline.snapshotKindLabel + '（`' + scope.comparison.baseline.snapshotKind +
      '`），生成时间 ' + scope.comparison.baseline.generatedAtLocal + '，时区 `' + scope.comparison.baseline.timezone + '`');
    lines.push('- 候选快照：' + scope.comparison.candidate.snapshotKindLabel + '（`' + scope.comparison.candidate.snapshotKind +
      '`），生成时间 ' + scope.comparison.candidate.generatedAtLocal + '，时区 `' + scope.comparison.candidate.timezone + '`');
    lines.push('- 隐私说明：本报告采用白名单重建与稳定本地别名，仅含结构化数值、枚举、时间与固定模板文案；不包含导入的原始标题、标识、路径、自由文本日志、文件名、账号、密钥、HTML 或 Markdown 链接。');
    lines.push('');
    lines.push('## 诊断结论');
    report.conclusions.forEach(function (item) {
      lines.push('- **' + item.id + ' [' + item.severityLabel + '] ' + item.title + '**（置信度：' + item.confidenceLabel + '）');
      lines.push('  - 说明：' + item.detail);
      lines.push('  - 证据引用：' + w06MdList(item.evidenceRefs));
    });
    lines.push('');
    lines.push('## 当前规则与阈值');
    lines.push('- 耗时相对增幅规则：≥ ' + w06Num(rules.durationSlowerPct, 2) + '%');
    lines.push('- 耗时绝对增加规则：≥ ' + w06Num(rules.durationSlowerAbsMs, 0) + ' ms（两项同时满足且正向增长才判明显变慢）');
    lines.push('- CPU 均值上升规则：≥ ' + w06Num(rules.cpuAvgDeltaPp, 2) + ' pp');
    lines.push('- CPU 峰值上升规则：≥ ' + w06Num(rules.cpuPeakDeltaPp, 2) + ' pp');
    lines.push('- 内存峰值上升规则：≥ ' + w06Num(rules.memoryPeakPct, 2) + '%（仅在基线峰值 > 0 且正向增长时判定）');
    if (comparison.thresholds.baseline || comparison.thresholds.candidate) {
      lines.push('- 监控阈值（基线）：' + (comparison.thresholds.baseline
        ? 'CPU ≥ ' + w06Num(comparison.thresholds.baseline.cpuPct, 2) + '% / 内存 ≥ ' + w06Num(comparison.thresholds.baseline.memoryMB, 2) + ' MB'
        : '—'));
      lines.push('- 监控阈值（候选）：' + (comparison.thresholds.candidate
        ? 'CPU ≥ ' + w06Num(comparison.thresholds.candidate.cpuPct, 2) + '% / 内存 ≥ ' + w06Num(comparison.thresholds.candidate.memoryMB, 2) + ' MB'
        : '—'));
    }
    lines.push('');
    lines.push('## 测试对齐与耗时变化');
    lines.push('- 计数：共 ' + comparison.counts.total + ' 项；新增失败 ' + comparison.counts.new_failed +
      '、明显变慢 ' + comparison.counts.slower + '、持续失败 ' + comparison.counts.persistent_failed +
      '、恢复 ' + comparison.counts.recovered + '、无显著变化 ' + comparison.counts.unchanged +
      '、新增 ' + comparison.counts.added + '、缺失 ' + comparison.counts.missing +
      '、不可比较 ' + comparison.counts.non_comparable + '。');
    if (!comparison.rows.length) {
      lines.push('- 没有可对齐的测试项。');
    } else {
      lines.push('');
      lines.push('| 对比项 | 线别 | 类别 | 基线 | 候选 | 耗时变化 | 解读 |');
      lines.push('| --- | --- | --- | --- | --- | --- | --- |');
      comparison.rows.forEach(function (row) {
        lines.push('| `' + row.ref + '` | ' + w06MdCell(row.lineLabel) + ' | ' + w06MdCell(row.categoryLabel) +
          ' | ' + w06MdCell(w06StatusDuration(row.baseline)) + ' | ' + w06MdCell(w06StatusDuration(row.candidate)) +
          ' | ' + w06MdCell(w06DeltaText(row.durationDeltaMs, row.durationDeltaPct)) + ' | ' + w06MdCell(row.interpretation) + ' |');
      });
    }
    lines.push('');
    lines.push('## 资源变化与可比性');
    lines.push('- 资源可比性：' + (resources.comparable ? '可比（可作异常判定）' : '不可比 / 未判定（仅展示快照范围观察差值，不作异常判定）'));
    lines.push('- 资源评估状态：' + resources.evaluation.label + (resources.evaluation.evaluated ? '' : '（原因码 `' + resources.evaluation.reasonCode + '`）'));
    if (!resources.evaluation.evaluated) {
      lines.push('- 未判定说明：' + resources.evaluation.note);
    } else if (resources.evaluation.note) {
      lines.push('- 判定说明：' + resources.evaluation.note);
    }
    if (resources.reviewReasons.length) {
      lines.push('- 采样条件差异/未判定原因：' + resources.reviewReasons.map(function (item) { return item.text; }).join('；'));
    }
    var bm = resources.metrics.baseline;
    var cm = resources.metrics.candidate;
    lines.push('- 基线采样：' + bm.sampleCount + ' 点' + (bm.spanMs !== null ? '，跨度 ' + w06Num(bm.spanMs, 0) + ' ms' : ''));
    lines.push('- 候选采样：' + cm.sampleCount + ' 点' + (cm.spanMs !== null ? '，跨度 ' + w06Num(cm.spanMs, 0) + ' ms' : ''));
    lines.push('- CPU 均值：' + w06Num(bm.cpuAvg, 4) + '% → ' + w06Num(cm.cpuAvg, 4) + '%（变化 ' +
      w06Num(resources.cpuAvgDeltaPp, 4) + ' pp，规则判定：' + resources.comparisons.cpuAvg.evaluation.label + '）');
    lines.push('- CPU 峰值：' + w06Num(bm.cpuPeak, 4) + '% → ' + w06Num(cm.cpuPeak, 4) + '%（变化 ' +
      w06Num(resources.cpuPeakDeltaPp, 4) + ' pp，规则判定：' + resources.comparisons.cpuPeak.evaluation.label + '）');
    lines.push('- 内存峰值：' + w06Num(bm.memoryPeak, 2) + ' MB → ' + w06Num(cm.memoryPeak, 2) + ' MB（变化 ' +
      w06Num(resources.memoryPeakDeltaMB, 2) + ' MB' +
      (resources.memoryRelativeApplicable ? ' / ' + w06Num(resources.memoryPeakDeltaPct, 2) + '%' : ' / 相对变化不适用（基线峰值为 0，零分母）') +
      '，规则判定：' + resources.comparisons.memoryPeak.evaluation.label + '）');
    lines.push('- 资源异常判定汇总：' + resources.evaluation.label + '（' + resources.evaluation.status + '）');
    if (resources.monitorScope.anyMonitor) {
      lines.push('- 监控统计范围：任一监控快照下采样=' + (resources.monitorScope.anyDownsampled ? '是' : '否') +
        '，任一监控不完整（元数据 complete/status）=' + (resources.monitorScope.anyIncomplete ? '是' : '否') +
        '，任一监控非完整会话（含下采样）=' + (resources.monitorScope.anyNonFullSession ? '是' : '否') +
        '，任一含暂停=' + (resources.monitorScope.anyPaused ? '是' : '否') +
        '，双方全程均值可比=' + (resources.monitorScope.fullSessionMeansComparable ? '是' : '否'));
      if (resources.monitorScope.baseline) {
        lines.push('  - 基线快照点/原始样本：' + resources.monitorScope.baseline.snapshotPoints + ' / ' +
          w06Num(resources.monitorScope.baseline.rawSampleCount, 0) + '，均值范围 `' + resources.monitorScope.baseline.meanScope + '`');
      }
      if (resources.monitorScope.candidate) {
        lines.push('  - 候选快照点/原始样本：' + resources.monitorScope.candidate.snapshotPoints + ' / ' +
          w06Num(resources.monitorScope.candidate.rawSampleCount, 0) + '，均值范围 `' + resources.monitorScope.candidate.meanScope + '`');
      }
    }
    lines.push('');
    lines.push('## 排查建议');
    report.suggestions.forEach(function (item) {
      lines.push('- **' + item.id + '** ' + item.text + '（依据：' + w06MdList(item.basedOn) + '；置信度：' + item.confidenceLabel + '）');
    });
    lines.push('');
    lines.push('## 置信边界');
    lines.push('- 总体置信度：' + report.confidence.label + '（`' + report.confidence.level + '`）');
    if (report.confidence.factors.length) lines.push('- 影响因素：' + report.confidence.factors.map(function (f) { return '`' + f + '`'; }).join('、'));
    lines.push('- 边界说明：' + report.confidence.boundary);
    lines.push('');
    lines.push('## 数据限制');
    report.dataLimits.forEach(function (item) {
      lines.push('- `' + item.code + '`：' + item.text);
    });
    lines.push('');
    lines.push('## 证据引用');
    lines.push('- 对比项引用：' + (comparison.rows.length ? '`对比项-001`–`对比项-' + w06Pad(comparison.rows.length, 3) + '`（见上表）' : '无'));
    lines.push('- 基线证据：任务 ' + report.evidence.baseline.tasks.length + '、测试 ' + report.evidence.baseline.tests.length +
      '、失败 ' + report.evidence.baseline.failures.length + '、日志 ' + report.evidence.baseline.logs.length +
      '、采样 ' + report.evidence.baseline.samples.length + ' 条（结构化 JSON 的 `evidence.baseline`）');
    lines.push('- 候选证据：任务 ' + report.evidence.candidate.tasks.length + '、测试 ' + report.evidence.candidate.tests.length +
      '、失败 ' + report.evidence.candidate.failures.length + '、日志 ' + report.evidence.candidate.logs.length +
      '、采样 ' + report.evidence.candidate.samples.length + ' 条（结构化 JSON 的 `evidence.candidate`）');
    lines.push('');
    lines.push('---');
    lines.push('本报告由离线本地规则生成，未调用在线服务，不推断根因或责任归属。');
    return lines.join('\n') + '\n';
  }

  function renderW06Markdown(report) {
    if (!report || typeof report !== 'object') return '';
    if (report.kind === 'comparison') return renderW06ComparisonMarkdown(report);
    return renderW06SingleMarkdown(report);
  }

  function serializeW06ReportJson(report) {
    return JSON.stringify(report, null, 2) + '\n';
  }

  function getW06ReportFileNames(kind) {
    if (kind === 'comparison') {
      return {
        markdown: 'w06-comparison-diagnosis.redacted.md',
        json: 'w06-comparison-diagnosis.redacted.json'
      };
    }
    return {
      markdown: 'w06-single-diagnosis.redacted.md',
      json: 'w06-single-diagnosis.redacted.json'
    };
  }

  function w07Pad(value, width) {
    var text = String(value);
    while (text.length < width) text = '0' + text;
    return text;
  }

  function w07FormatDurationMs(value) {
    if (typeof value !== 'number' || !Number.isFinite(value) || value < 0) return '—';
    if (value === 0) return '0 ms';
    if (value < 1) return Number(value.toFixed(3)) + ' ms';
    if (value < 10) return Number(value.toFixed(2)) + ' ms';
    if (value < 100) return Number(value.toFixed(1)) + ' ms';
    return formatNumber(value, 0) + ' ms';
  }

  function w07LineKey(line) {
    return line === 'iOS' ? 'IOS' : line;
  }

  function w07StatusLabel(status) {
    return W07_STATUS_LABELS[status] || '未知状态';
  }

  function w07SourceLabel(sourceType) {
    return W07_SOURCE_LABELS[sourceType] || '未知来源';
  }

  function w07CauseLabel(cause) {
    return W07_CAUSE_LABELS[cause] || '未知原因';
  }

  function w07GapLabel(code) {
    return W07_GAP_LABELS[code] || '已记录协议缺口';
  }

  function w07SafeAlias(value, fallback) {
    return (typeof value === 'string' && /^轮次-[0-9]{2}$/.test(value)) ? value : fallback;
  }

  function w07BuildReceipt(rawInput) {
    var input = isPlainObject(rawInput) ? rawInput : {};
    var kind = input.kind === 'synthetic-protocol' ? 'synthetic-protocol' : 'unified-real';
    var source = kind === 'synthetic-protocol' ? 'synthetic' : 'redacted-local';
    if (input.source !== undefined && input.source !== source) {
      return { ok: false, errors: [{ path: '$.meta.source', message: '回执来源类型与 kind 不一致。' }], errorCount: 1 };
    }
    var generatedAt = input.generatedAt;
    var lineOrder = {};
    W07_LINES.forEach(function (line, index) { lineOrder[line] = index; });
    var rawLines = Array.isArray(input.lines) ? input.lines.slice() : [];
    rawLines.sort(function (a, b) {
      var la = normalizeLine(a && a.line) || '';
      var lb = normalizeLine(b && b.line) || '';
      var oa = hasOwn(lineOrder, la) ? lineOrder[la] : 99;
      var ob = hasOwn(lineOrder, lb) ? lineOrder[lb] : 99;
      if (oa !== ob) return oa - ob;
      var ta = a && a.targetId ? String(a.targetId) : '';
      var tb = b && b.targetId ? String(b.targetId) : '';
      return ta < tb ? -1 : (ta > tb ? 1 : 0);
    });
    var lineMetas = [];
    var tasks = [];
    var logs = [];
    rawLines.forEach(function (line) {
      var normalized = normalizeLine(line && line.line);
      var lineKey = w07LineKey(normalized);
      var targetId = typeof line.targetId === 'string' ? line.targetId : '';
      var records = Array.isArray(line.testRecords) ? line.testRecords : [];
      var counts = { total: 0, passed: 0, failed: 0, skipped: 0 };
      var tests = [];
      var failures = [];
      var failIndex = 0;
      var lineGaps = Array.isArray(line.gaps) ? line.gaps.slice() : [];
      records.forEach(function (record) {
        var status = record && record.status;
        var testId = record && typeof record.id === 'string' ? record.id : '';
        var durationMs = record && typeof record.durationMs === 'number' && Number.isFinite(record.durationMs)
          ? Math.max(0, record.durationMs) : 0;
        tests.push({
          id: testId,
          name: 'W07 检查项 ' + testId,
          status: status,
          durationMs: durationMs,
          summary: w07StatusLabel(status) + ' / ' + w07FormatDurationMs(durationMs)
        });
        if (hasOwn(counts, status)) counts[status] += 1;
        counts.total += 1;
        if (status === 'failed') {
          failIndex += 1;
          if (failIndex <= LIMITS.failuresPerTask) {
            var failLogId = 'W07-L' + lineKey + '-' + w07Pad(failIndex, 2);
            var failId = 'W07-F' + lineKey + '-' + w07Pad(failIndex, 2);
            var locationText = 'w07://' + lineKey + '/' + targetId + '/' + testId;
            logs.push({
              id: failLogId,
              taskId: targetId,
              testId: testId,
              at: line.endedAt || generatedAt,
              level: 'error',
              message: '脱敏检查失败事件：原始输出、名称、路径、堆栈与凭据已丢弃。',
              location: locationText
            });
            failures.push({
              id: failId,
              testId: testId,
              logId: failLogId,
              location: locationText,
              reason: '目标检查失败（原始错误、输出与堆栈已脱敏丢弃）'
            });
          }
        }
      });
      if (counts.failed > LIMITS.failuresPerTask &&
          !lineGaps.some(function (gap) { return gap && gap.code === 'failure-records-truncated'; })) {
        lineGaps.push({
          code: 'failure-records-truncated',
          text: '失败数超过每任务 12 条定位上限，仅保留前 12 条失败记录；其余失败测试仍计入失败计数，不伪造或吞掉异常'
        });
      }
      var lineStatus = line.status;
      var summaryLogLevel = lineStatus === 'passed' || lineStatus === 'skipped' || lineStatus === 'not-run' ? 'info'
        : (lineStatus === 'failed' || lineStatus === 'incomplete' ? 'error' : 'warn');
      var summaryMessage = normalized + ' 线观测：' + w07StatusLabel(lineStatus) + '（' +
        w07CauseLabel(line.cause) + '）；来源 ' + w07SourceLabel(line.sourceType) + '；测试 ' +
        counts.passed + ' 通过 / ' + counts.failed + ' 失败 / ' + counts.skipped + ' 跳过（共 ' +
        counts.total + '）；耗时 ' + w07FormatDurationMs(line.durationMs) + '；原始输出与命令已丢弃。';
      logs.push({
        id: 'W07-L' + lineKey + '-00',
        taskId: targetId,
        testId: null,
        at: line.endedAt || generatedAt,
        level: summaryLogLevel,
        message: summaryMessage,
        location: 'w07://' + lineKey + '/' + targetId
      });
      var taskStatus = 'blocked';
      if (lineStatus === 'passed') taskStatus = 'passed';
      else if (lineStatus === 'failed') taskStatus = 'failed';
      else if (lineStatus === 'incomplete' && counts.failed > 0) taskStatus = 'failed';
      tasks.push({
        id: targetId,
        line: normalized,
        title: line.targetLabel,
        status: taskStatus,
        updatedAt: line.endedAt || generatedAt,
        summary: 'W07 ' + (W07_LINE_LABELS[normalized] || normalized) + ' 观测：' +
          w07StatusLabel(lineStatus) + '（' + w07CauseLabel(line.cause) + '）；测试 ' +
          counts.passed + ' 通过 / ' + counts.failed + ' 失败 / ' + counts.skipped + ' 跳过；耗时 ' +
          w07FormatDurationMs(line.durationMs) + '；来源 ' + w07SourceLabel(line.sourceType) + '。',
        tags: ['W07', normalized],
        tests: tests,
        failures: failures
      });
      lineMetas.push({
        line: normalized,
        sourceLine: line.line,
        sourceType: line.sourceType,
        targetId: targetId,
        targetLabel: line.targetLabel,
        targetKind: line.targetKind,
        status: lineStatus,
        cause: line.cause,
        profile: line.profile === undefined ? null : line.profile,
        startedAt: line.startedAt,
        endedAt: line.endedAt,
        durationMs: line.durationMs,
        exitCode: line.exitCode,
        version: {
          adapterVersion: line.version && line.version.adapterVersion ? line.version.adapterVersion : W07_VERSION,
          targetVersion: line.version && line.version.targetVersion ? line.version.targetVersion : 'unversioned',
          targetHash: line.version && line.version.targetHash !== undefined ? line.version.targetHash : null
        },
        tests: counts,
        resource: line.resource,
        gaps: lineGaps
      });
    });
    logs.sort(function (a, b) {
      var ta = Date.parse(a.at);
      var tb = Date.parse(b.at);
      if (ta !== tb) return ta - tb;
      return a.id < b.id ? -1 : (a.id > b.id ? 1 : 0);
    });
    var rawReceipt = {
      schemaVersion: '1.0',
      meta: {
        title: input.title,
        source: source,
        generatedAt: generatedAt,
        timezone: 'UTC',
        note: input.note || 'W07 跨工程统一可观测性回执：仅白名单目标与脱敏数值和事件；不代表全项目验收，不推断根因或责任归属。',
        w07: {
          format: W07_FORMAT,
          formatVersion: W07_VERSION,
          kind: kind,
          roundId: input.roundId,
          adapter: 'w07-cross-project',
          adapterVersion: W07_VERSION,
          lines: lineMetas
        }
      },
      tasks: tasks,
      logs: logs,
      resources: { samples: [] }
    };
    var validated = validateDataset(rawReceipt);
    if (!validated.ok) return { ok: false, errors: validated.errors, errorCount: validated.errorCount };
    var cleanReceipt = JSON.parse(JSON.stringify(validated.dataset));
    cleanReceipt.tasks.forEach(function (task) { delete task.sourceLine; });
    return { ok: true, receipt: cleanReceipt };
  }

  function w07SyntheticResource() {
    return {
      available: true,
      scope: 'synthetic',
      method: 'synthetic',
      rssUnit: 'MB',
      cpuBasis: 'logical-cpu-capacity-share',
      logicalCpus: 4,
      summary: { cpuAvgPct: 18.5, memoryPeakMB: 64, cpuTimeMs: 37 },
      samples: [{ at: '2026-12-16T00:00:01.000Z', cpuPct: 18.5, memoryMB: 64 }],
      reason: null
    };
  }

  function w07SyntheticLine(line, targetId, targetLabel, testIds, startMs, durationMs) {
    var endedMs = startMs + durationMs;
    var records = testIds.map(function (id, index) {
      return { id: id, status: 'passed', durationMs: 2 + index };
    });
    return {
      line: line,
      sourceType: 'synthetic',
      targetId: targetId,
      targetLabel: targetLabel,
      targetKind: 'protocol-synthetic',
      status: 'passed',
      cause: 'none',
      profile: null,
      startedAt: w06UtcIso(startMs),
      endedAt: w06UtcIso(endedMs),
      durationMs: durationMs,
      exitCode: 0,
      version: { adapterVersion: W07_VERSION, targetVersion: 'synthetic-protocol-v1', targetHash: null },
      testRecords: records,
      resource: w07SyntheticResource(),
      gaps: [
        { code: 'synthetic-protocol', text: '合成协议示例，非真实测试结果' },
        { code: 'scope-limited', text: '仅用于验证 V、T、D 等协议接入与展示，不代表任何工程线实测' }
      ]
    };
  }

  function buildW07SyntheticReceipt() {
    var base = Date.parse('2026-12-16T00:00:00.000Z');
    var lines = [
      w07SyntheticLine('A', 'A-SYNTHETIC-PROTOCOL', 'A 线合成协议示例（非实测）', ['A-PROTO-01', 'A-PROTO-02'], base, 12),
      w07SyntheticLine('R', 'R-SYNTHETIC-PROTOCOL', 'R 线合成协议示例（非实测）', ['R-PROTO-01', 'R-PROTO-02', 'R-PROTO-03'], base + 20, 18),
      w07SyntheticLine('H', 'H-SYNTHETIC-PROTOCOL', 'H 线合成协议示例（非实测）', ['H-PROTO-01', 'H-PROTO-02'], base + 50, 9),
      w07SyntheticLine('iOS', 'IOS-SYNTHETIC-PROTOCOL', 'iOS 线合成协议示例（非实测）', ['IOS-PROTO-01', 'IOS-PROTO-02'], base + 70, 14),
      w07SyntheticLine('V', 'V-PROTOCOL-DEMO', 'V 线协议合成示例（非实测）', ['V-PROTO-01', 'V-PROTO-02'], base + 90, 7),
      w07SyntheticLine('T', 'T-PROTOCOL-DEMO', 'T 线协议合成示例（非实测）', ['T-PROTO-01', 'T-PROTO-02'], base + 100, 8),
      w07SyntheticLine('D', 'D-PROTOCOL-DEMO', 'D 线协议合成示例（非实测）', ['D-PROTO-01', 'D-PROTO-02'], base + 110, 6),
      w07SyntheticLine('W', 'W-PROTOCOL-DEMO', 'W 工作台协议合成示例（非实测）', ['W-PROTO-01'], base + 120, 5)
    ];
    var built = w07BuildReceipt({
      kind: 'synthetic-protocol',
      roundId: 'w07-synthetic-protocol-1',
      title: 'W07 合成协议示例（非实测）',
      generatedAt: '2026-12-16T00:00:02.000Z',
      lines: lines
    });
    return built.ok ? built.receipt : null;
  }

  function parseW07ReceiptText(text) {
    if (typeof text !== 'string') {
      return { ok: false, errors: [{ path: 'w07', message: 'W07 回执内容无法读取为文本。' }], errorCount: 1 };
    }
    if (utf8ByteLength(text) > MAX_FILE_BYTES) {
      return { ok: false, errors: [{ path: 'w07', message: 'W07 回执超过 1 MiB 上限，已拒绝读取。' }], errorCount: 1 };
    }
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var parsed;
    try {
      parsed = JSON.parse(source);
    } catch (error) {
      return { ok: false, errors: [{ path: 'w07', message: 'W07 回执不是有效 JSON。' }], errorCount: 1 };
    }
    if (!isPlainObject(parsed) || !isPlainObject(parsed.meta) || !isPlainObject(parsed.meta.w07) ||
        parsed.meta.w07.format !== W07_FORMAT) {
      return { ok: false, errors: [{ path: 'w07', message: '不是受支持的 W07 统一可观测性回执（格式标识或版本不符）。' }], errorCount: 1 };
    }
    var result = validateDataset(parsed);
    if (!result.ok) {
      return {
        ok: false,
        errors: [{ path: 'w07', message: 'W07 回执校验失败（脱敏错误，错误数 ' + result.errorCount + '）。' }],
        errorCount: result.errorCount
      };
    }
    return { ok: true, receipt: result.dataset };
  }

  function w07MissingLineEntry(line) {
    var prefix = W07_LINE_ID_PREFIX[line] || 'X-';
    return {
      line: line,
      sourceLine: line,
      sourceType: 'unavailable',
      targetId: prefix + 'MISSING',
      targetLabel: (W07_LINE_LABELS[line] || line) + ' 线未包含在回执中',
      targetKind: 'unavailable',
      status: 'not-run',
      cause: 'not-integrated',
      profile: null,
      startedAt: null,
      endedAt: null,
      durationMs: 0,
      exitCode: null,
      version: { adapterVersion: W07_VERSION, targetVersion: 'unavailable', targetHash: null },
      tests: { total: 0, passed: 0, failed: 0, skipped: 0 },
      resource: {
        available: false, scope: null, method: null, rssUnit: null, cpuBasis: null, logicalCpus: null,
        summary: null, samples: [], reason: 'target-not-run'
      },
      gaps: [{ code: 'missing-line', text: '回执未包含该线，按未运行展示' }]
    };
  }

  function w07LineAttribution(lineMeta) {
    if (!lineMeta) return 'unavailable';
    if (lineMeta.sourceType === 'synthetic') return 'synthetic-protocol';
    if (lineMeta.sourceType === 'unavailable' || lineMeta.status === 'not-run') return 'unavailable';
    var spec = W07_BUILTIN_SPECS[lineMeta.line];
    if (spec && lineMeta.targetId === spec.targetId && lineMeta.profile === spec.profile &&
        lineMeta.targetKind === spec.targetKind) {
      return 'built-in-adapter';
    }
    return 'external-protocol';
  }

  function w07ObservabilitySummary(receipt) {
    var linesByKey = Object.create(null);
    receipt.meta.w07.lines.forEach(function (line) { linesByKey[line.line] = line; });
    var coverage = [];
    var anomalies = [];
    var gaps = [];
    var summary = {
      linesExpected: W07_LINES.length,
      linesPresent: receipt.meta.w07.lines.length,
      primaryExpected: W07_PRIMARY_LINES.length,
      primaryObserved: 0,
      primaryPassed: 0,
      realObserved: 0,
      builtinObserved: 0,
      externalProtocolObserved: 0,
      syntheticObserved: 0,
      unavailableLines: 0,
      missingLines: 0,
      passedLines: 0,
      failedLines: 0,
      skippedLines: 0,
      incompleteLines: 0,
      noTestsLines: 0,
      notRunLines: 0,
      testsTotal: 0,
      testsPassed: 0,
      testsFailed: 0,
      testsSkipped: 0,
      gapsCount: 0,
      anomaliesCount: 0,
      coverageStatus: 'empty'
    };
    W07_LINES.forEach(function (lineKey) {
      var rawLine = linesByKey[lineKey] || w07MissingLineEntry(lineKey);
      var present = hasOwn(linesByKey, lineKey);
      var isPrimary = includes(W07_PRIMARY_LINES, lineKey);
      var observed = rawLine.sourceType !== 'unavailable' && rawLine.status !== 'not-run';
      var attribution = present ? w07LineAttribution(rawLine) : 'unavailable';
      var line = {
        line: lineKey,
        lineLabel: W07_LINE_LABELS[lineKey],
        sourceLine: rawLine.sourceLine || rawLine.line,
        present: present,
        isPrimary: isPrimary,
        isSynthetic: rawLine.sourceType === 'synthetic',
        isReal: rawLine.sourceType === 'redacted-local',
        isBuiltin: attribution === 'built-in-adapter',
        isExternalProtocol: attribution === 'external-protocol',
        attribution: attribution,
        attributionLabel: W07_ATTRIBUTION_LABELS[attribution],
        observed: observed,
        sourceType: rawLine.sourceType,
        sourceLabel: W07_ATTRIBUTION_LABELS[attribution],
        targetId: rawLine.targetId,
        targetLabel: rawLine.targetLabel,
        targetKind: rawLine.targetKind,
        status: rawLine.status,
        statusLabel: w07StatusLabel(rawLine.status),
        cause: rawLine.cause,
        causeLabel: w07CauseLabel(rawLine.cause),
        profile: rawLine.profile,
        startedAt: rawLine.startedAt,
        endedAt: rawLine.endedAt,
        durationMs: rawLine.durationMs,
        exitCode: rawLine.exitCode,
        version: rawLine.version,
        tests: rawLine.tests,
        resource: rawLine.resource,
        gaps: rawLine.gaps || [],
        hasFailure: rawLine.status === 'failed' || rawLine.tests.failed > 0,
        resourceAvailable: !!(rawLine.resource && rawLine.resource.available)
      };
      coverage.push(line);
      if (rawLine.sourceType === 'redacted-local') summary.realObserved += 1;
      if (attribution === 'built-in-adapter') summary.builtinObserved += 1;
      if (attribution === 'external-protocol') summary.externalProtocolObserved += 1;
      if (rawLine.sourceType === 'synthetic') summary.syntheticObserved += 1;
      if (rawLine.sourceType === 'unavailable') summary.unavailableLines += 1;
      if (!present) summary.missingLines += 1;
      if (observed) {
        if (isPrimary) summary.primaryObserved += 1;
        summary.testsTotal += rawLine.tests.total;
        summary.testsPassed += rawLine.tests.passed;
        summary.testsFailed += rawLine.tests.failed;
        summary.testsSkipped += rawLine.tests.skipped;
      }
      if (rawLine.status === 'passed') summary.passedLines += 1;
      else if (rawLine.status === 'failed') summary.failedLines += 1;
      else if (rawLine.status === 'skipped') summary.skippedLines += 1;
      else if (rawLine.status === 'incomplete') summary.incompleteLines += 1;
      else if (rawLine.status === 'no-tests') summary.noTestsLines += 1;
      else if (rawLine.status === 'not-run') summary.notRunLines += 1;
      if (observed && isPrimary && rawLine.status === 'passed' && attribution === 'built-in-adapter') {
        summary.primaryPassed += 1;
      }
      if (rawLine.status === 'failed') {
        anomalies.push({
          line: lineKey,
          severity: 'error',
          code: 'line-failed',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线检查失败：' + rawLine.tests.failed + ' 失败 / ' +
            rawLine.tests.passed + ' 通过'
        });
      } else if (rawLine.status === 'incomplete') {
        anomalies.push({
          line: lineKey,
          severity: 'warning',
          code: 'line-incomplete',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线运行不完整：' + w07CauseLabel(rawLine.cause) + '，不判通过'
        });
      } else if (rawLine.status === 'no-tests') {
        anomalies.push({
          line: lineKey,
          severity: 'warning',
          code: 'no-tests',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线无测试结果'
        });
      } else if (rawLine.status === 'skipped') {
        anomalies.push({
          line: lineKey,
          severity: 'warning',
          code: 'all-skipped',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线测试全部跳过（' + rawLine.tests.skipped + ' 项），不判通过'
        });
      } else if (rawLine.status === 'not-run') {
        var primaryMissing = isPrimary;
        anomalies.push({
          line: lineKey,
          severity: primaryMissing ? 'warning' : 'info',
          code: rawLine.cause === 'target-missing' ? 'target-missing' : (isPrimary ? 'not-run' : 'not-integrated'),
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线未运行：' + w07CauseLabel(rawLine.cause) +
            (present ? '' : '（回执未包含该线）')
        });
      }
      if (present && rawLine.sourceType === 'synthetic') {
        anomalies.push({
          line: lineKey,
          severity: 'warning',
          code: 'synthetic-protocol',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线为合成协议示例（非实测），不纳入真实结论'
        });
      }
      if (present && attribution === 'external-protocol') {
        anomalies.push({
          line: lineKey,
          severity: 'warning',
          code: 'external-protocol',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线为外部脱敏协议（非内置采集），不计入内置主覆盖通过统计'
        });
      }
      if (observed && !rawLine.resource.available) {
        anomalies.push({
          line: lineKey,
          severity: 'info',
          code: 'resource-unavailable',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线目标资源不可用（原因已脱敏，不以 0 或外壳进程代替）'
        });
      }
      if (present && (rawLine.gaps || []).some(function (gap) { return gap.code === 'failure-records-truncated'; })) {
        anomalies.push({
          line: lineKey,
          severity: 'warning',
          code: 'failure-records-truncated',
          text: (W07_LINE_LABELS[lineKey] || lineKey) + ' 线失败数超过 12 条定位上限：失败计数完整保留，仅前 12 条提供失败定位'
        });
      }
      (rawLine.gaps || []).forEach(function (gap) {
        gaps.push({
          line: lineKey,
          code: gap.code,
          text: w07GapLabel(gap.code),
          rawPresent: present
        });
      });
    });
    var sevRank = { error: 0, warning: 1, info: 2 };
    anomalies.sort(function (a, b) {
      if (sevRank[a.severity] !== sevRank[b.severity]) return sevRank[a.severity] - sevRank[b.severity];
      var ia = W07_LINES.indexOf(a.line);
      var ib = W07_LINES.indexOf(b.line);
      if (ia !== ib) return ia - ib;
      return a.code < b.code ? -1 : (a.code > b.code ? 1 : 0);
    });
    summary.gapsCount = gaps.length;
    summary.anomaliesCount = anomalies.length;
    var primaryLines = coverage.filter(function (item) { return item.isPrimary; });
    var syntheticCount = coverage.filter(function (item) { return item.isSynthetic; }).length;
    var primaryAllBuiltinPassed = primaryLines.every(function (item) {
      return item.present && item.attribution === 'built-in-adapter' && item.observed && item.status === 'passed';
    });
    var primaryBuiltinObserved = primaryLines.filter(function (item) {
      return item.attribution === 'built-in-adapter' && item.observed;
    }).length;
    if (syntheticCount > 0 && summary.realObserved === 0) summary.coverageStatus = 'synthetic-only';
    else if (summary.builtinObserved === 0 && summary.externalProtocolObserved > 0) summary.coverageStatus = 'external-protocol';
    else if (primaryAllBuiltinPassed) summary.coverageStatus = 'complete';
    else if (primaryBuiltinObserved < W07_PRIMARY_LINES.length) summary.coverageStatus = 'incomplete';
    else summary.coverageStatus = 'issues';
    return {
      format: W07_FORMAT,
      formatVersion: W07_VERSION,
      kind: receipt.meta.w07.kind,
      sourceType: receipt.meta.source,
      sourceLabel: receipt.meta.source === 'synthetic' ? '合成协议示例（非实测）' : '本地脱敏回执（内置/外部协议分列）',
      roundId: receipt.meta.w07.roundId,
      generatedAt: receipt.meta.generatedAt,
      title: receipt.meta.title,
      coverage: coverage,
      anomalies: anomalies,
      gaps: gaps,
      summary: summary
    };
  }

  function adaptW07ToDataset(receipt, rawOptions) {
    var options = isPlainObject(rawOptions) ? rawOptions : {};
    var providedLine = !(options.line === undefined || options.line === null || options.line === 'all');
    var line = providedLine ? normalizeLine(options.line) : null;
    if (providedLine && !includes(W07_LINES, line)) return null;
    var clone = JSON.parse(JSON.stringify(receipt));
    if (line !== null) {
      var lineMeta = null;
      receipt.meta.w07.lines.forEach(function (item) { if (item.line === line) lineMeta = item; });
      if (!lineMeta) return null;
      clone.meta.w07.lines = receipt.meta.w07.lines.filter(function (item) { return item.line === line; });
      var taskIds = {};
      clone.tasks = clone.tasks.filter(function (task) {
        if (task.line !== line) return false;
        taskIds[task.id] = true;
        return true;
      });
      clone.logs = clone.logs.filter(function (log) { return hasOwn(taskIds, log.taskId); });
      var samples = lineMeta.resource && lineMeta.resource.available
        ? lineMeta.resource.samples.map(function (sample) {
          return { at: sample.at, cpuPct: sample.cpuPct, memoryMB: sample.memoryMB };
        })
        : [];
      clone.resources.samples = samples;
    } else {
      clone.resources.samples = [];
    }
    clone.tasks.forEach(function (task) { delete task.sourceLine; });
    var validated = validateDataset(clone);
    return validated.ok ? validated.dataset : null;
  }

  function adaptW07ToObservedDataset(receipt, rawOptions) {
    var options = isPlainObject(rawOptions) ? rawOptions : {};
    var providedLine = !(options.line === undefined || options.line === null || options.line === 'all');
    var line = providedLine ? normalizeLine(options.line) : null;
    if (providedLine && !includes(W07_LINES, line)) return null;
    var observedLines = receipt.meta.w07.lines.filter(function (item) {
      return item.sourceType !== 'unavailable' && item.status !== 'not-run';
    });
    if (providedLine) {
      observedLines = observedLines.filter(function (item) { return item.line === line; });
    }
    if (!observedLines.length) return null;
    var lineKeys = {};
    var targetIds = {};
    observedLines.forEach(function (item) {
      lineKeys[item.line] = true;
      targetIds[item.targetId] = true;
    });
    var clone = JSON.parse(JSON.stringify(receipt));
    clone.meta.title = 'W07 已观测目标视图';
    clone.meta.note = 'W07 已观测目标视图：仅含已观测目标检查；V、T、D 未接入与 W 观测层缺口不作为失败；合成示例非实测；仅代表目标套件，不代表全项目验收。';
    clone.meta.w07.lines = receipt.meta.w07.lines.filter(function (item) { return hasOwn(lineKeys, item.line); });
    clone.tasks = clone.tasks.filter(function (task) { return hasOwn(targetIds, task.id) && hasOwn(lineKeys, task.line); });
    clone.logs = clone.logs.filter(function (log) { return hasOwn(targetIds, log.taskId); });
    clone.resources.samples = [];
    if (providedLine && observedLines[0].resource && observedLines[0].resource.available) {
      clone.resources.samples = observedLines[0].resource.samples.map(function (sample) {
        return { at: sample.at, cpuPct: sample.cpuPct, memoryMB: sample.memoryMB };
      });
    }
    clone.tasks.forEach(function (task) { delete task.sourceLine; });
    var validated = validateDataset(clone);
    return validated.ok ? validated.dataset : null;
  }

  function w07CompareReasonLabel(code) {
    var labels = {
      'missing-line': '回执缺少该线',
      'missing-line-metadata': '缺少线别元数据',
      'source-type-changed': '来源类型变化',
      'unavailable-source': '来源不可用/未运行',
      'not-integrated': '无实际生产者接入',
      'synthetic-protocol': '合成协议示例（非实测）',
      'target-kind-changed': '目标类型变化',
      'target-changed': '观测目标变化',
      'profile-changed': '适配配置变化',
      'adapter-version-changed': '适配器版本变化',
      'target-version-changed': '目标版本指纹变化',
      'incomplete-round': '运行不完整',
      'resource-unavailable': '目标资源不可用',
      'resource-method-different': '资源采集口径不同',
      'synthetic-not-real': '合成数据不纳入实测结论',
      'w07-non-w07-mismatch': 'W07 与非 W07 数据不可比',
      'attribution-changed': '来源归属变化（内置/外部协议）'
    };
    return labels[code] || '已记录条件差异';
  }

  function w07KnownGap(code) {
    return typeof code === 'string' && hasOwn(W07_GAP_LABELS, code);
  }

  function w07SafeGapAlias(code) {
    if (w07KnownGap(code)) return { code: code, label: W07_GAP_LABELS[code] };
    return { code: 'other-gap', label: '已记录协议缺口' };
  }

  function w07KnownProfileAlias(line, profile) {
    var spec = W07_BUILTIN_SPECS[line];
    if (spec && profile === spec.profile) return '内置配置-' + (W07_LINE_LABELS[line] || line);
    if (profile === null) return null;
    return '已记录配置';
  }

  function w07KnownAdapterVersionAlias(version) {
    return version === W07_VERSION ? W07_VERSION : '非固定适配器';
  }

  function w07KnownAttribution(value) {
    return hasOwn(W07_ATTRIBUTION_LABELS, value) ? value : 'unavailable';
  }

  function w07SafeCoverageSummary(obs) {
    var summary = {
      linesExpected: obs.summary.linesExpected,
      linesPresent: obs.summary.linesPresent,
      primaryExpected: obs.summary.primaryExpected,
      primaryObserved: obs.summary.primaryObserved,
      primaryPassed: obs.summary.primaryPassed,
      realObserved: obs.summary.realObserved,
      builtinObserved: obs.summary.builtinObserved,
      externalProtocolObserved: obs.summary.externalProtocolObserved,
      syntheticObserved: obs.summary.syntheticObserved,
      unavailableLines: obs.summary.unavailableLines,
      missingLines: obs.summary.missingLines,
      passedLines: obs.summary.passedLines,
      failedLines: obs.summary.failedLines,
      skippedLines: obs.summary.skippedLines,
      incompleteLines: obs.summary.incompleteLines,
      noTestsLines: obs.summary.noTestsLines,
      notRunLines: obs.summary.notRunLines,
      testsTotal: obs.summary.testsTotal,
      testsPassed: obs.summary.testsPassed,
      testsFailed: obs.summary.testsFailed,
      testsSkipped: obs.summary.testsSkipped,
      gapsCount: obs.summary.gapsCount,
      anomaliesCount: obs.summary.anomaliesCount,
      coverageStatus: includes(['empty', 'complete', 'issues', 'incomplete', 'synthetic-only', 'external-protocol'], obs.summary.coverageStatus)
        ? obs.summary.coverageStatus : 'issues'
    };
    var lineSummaries = obs.coverage.map(function (item, index) {
      var attribution = w07KnownAttribution(item.attribution);
      var observed = !!item.observed && attribution !== 'unavailable';
      return {
        line: item.line,
        lineLabel: item.lineLabel,
        present: !!item.present,
        isPrimary: !!item.isPrimary,
        attribution: attribution,
        attributionLabel: W07_ATTRIBUTION_LABELS[attribution],
        sourceType: includes(W07_SOURCE_TYPES, item.sourceType) ? item.sourceType : 'unavailable',
        targetAlias: '目标-' + String(index + 1).padStart(2, '0'),
        profileAlias: w07KnownProfileAlias(item.line, item.profile),
        status: includes(W07_STATUSES, item.status) ? item.status : 'not-run',
        statusLabel: w07StatusLabel(item.status),
        cause: includes(W07_CAUSES, item.cause) ? item.cause : 'target-missing',
        causeLabel: w07CauseLabel(item.cause),
        durationMs: observed ? item.durationMs : null,
        exitCode: item.exitCode === null || (typeof item.exitCode === 'number' && Number.isInteger(item.exitCode)) ? item.exitCode : null,
        tests: {
          total: item.tests.total, passed: item.tests.passed, failed: item.tests.failed, skipped: item.tests.skipped
        },
        versionHash: typeof (item.version && item.version.targetHash) === 'string' && MONITOR_SHA256_RE.test(item.version.targetHash)
          ? item.version.targetHash : null,
        adapterVersionAlias: w07KnownAdapterVersionAlias(item.version ? item.version.adapterVersion : null),
        resourceAvailable: !!item.resourceAvailable,
        resourceSummary: item.resourceAvailable && item.resource && item.resource.summary ? {
          cpuAvgPct: item.resource.summary.cpuAvgPct,
          memoryPeakMB: item.resource.summary.memoryPeakMB,
          cpuTimeMs: item.resource.summary.cpuTimeMs
        } : null,
        resourceReasonAlias: item.resourceAvailable ? null : '资源不可用或未采集',
        gapAliases: (item.gaps || []).map(function (gap) { return w07SafeGapAlias(gap.code); })
      };
    });
    var anomalyList = obs.anomalies.map(function (item) {
      return {
        line: includes(W07_LINES, item.line) ? item.line : 'W',
        severity: includes(['error', 'warning', 'info'], item.severity) ? item.severity : 'info',
        code: /^[a-z][a-z0-9-]{0,39}$/.test(item.code) && hasOwn(W07_GAP_LABELS, item.code) ? item.code : 'other',
        text: item.text
      };
    });
    var gapList = [];
    var seen = {};
    obs.gaps.forEach(function (gap) {
      var alias = w07SafeGapAlias(gap.code);
      var key = gap.line + '\u0000' + alias.code;
      if (seen[key]) return;
      seen[key] = true;
      gapList.push({ line: includes(W07_LINES, gap.line) ? gap.line : 'W', code: alias.code, text: alias.label });
    });
    return {
      sourceType: obs.sourceType === 'synthetic' ? 'synthetic' : 'redacted-local',
      kind: obs.kind === 'synthetic-protocol' ? 'synthetic-protocol' : 'unified-real',
      generatedAt: obs.generatedAt,
      summary: summary,
      lines: lineSummaries,
      anomalies: anomalyList,
      gaps: gapList
    };
  }

  function buildW07ComparisonReport(baseReceipt, candReceipt, rawOptions) {
    var options = isPlainObject(rawOptions) ? rawOptions : {};
    var baselineAlias = w07SafeAlias(options.baselineAlias, '轮次-01');
    var candidateAlias = w07SafeAlias(options.candidateAlias, '轮次-02');
    var baseObs = w07ObservabilitySummary(baseReceipt);
    var candObs = w07ObservabilitySummary(candReceipt);
    var baseMap = Object.create(null);
    var candMap = Object.create(null);
    baseReceipt.meta.w07.lines.forEach(function (line) { baseMap[line.line] = line; });
    candReceipt.meta.w07.lines.forEach(function (line) { candMap[line.line] = line; });
    var baseDataset = adaptW07ToDataset(baseReceipt, { line: null });
    var candDataset = adaptW07ToDataset(candReceipt, { line: null });
    var coreComp = compareDatasets(baseDataset, candDataset, DEFAULT_COMPARE_RULES);
    var lineTrends = [];
    var gaps = [];
    var gapSeen = {};
    function addGap(line, code) {
      var alias = w07SafeGapAlias(code);
      var key = line + '\u0000' + alias.code;
      if (gapSeen[key]) return;
      gapSeen[key] = true;
      gaps.push({ line: line, code: alias.code, text: alias.label });
    }
    W07_LINES.forEach(function (line, lineIndex) {
      var baseLine = baseMap[line] || null;
      var candLine = candMap[line] || null;
      var reasons = [];
      function addReason(code) { if (reasons.indexOf(code) === -1) reasons.push(code); }
      var baseAttr = baseLine ? w07LineAttribution(baseLine) : 'unavailable';
      var candAttr = candLine ? w07LineAttribution(candLine) : 'unavailable';
      if (!baseLine || !candLine) {
        addReason('missing-line');
        if (!baseLine) addGap(line, 'missing-line');
        if (!candLine) addGap(line, 'missing-line');
      } else {
        if (baseLine.targetId !== candLine.targetId) addReason('target-changed');
        if (baseLine.sourceType !== candLine.sourceType) addReason('source-type-changed');
        if (baseAttr !== candAttr) addReason('attribution-changed');
        if (baseLine.sourceType === 'unavailable' || candLine.sourceType === 'unavailable') {
          addReason(baseLine.cause === 'not-integrated' || candLine.cause === 'not-integrated' ? 'not-integrated' : 'unavailable-source');
        }
        if (baseLine.sourceType === 'synthetic' || candLine.sourceType === 'synthetic') addReason('synthetic-protocol');
        if (baseLine.targetKind !== candLine.targetKind) addReason('target-kind-changed');
        if (baseLine.profile !== candLine.profile) addReason('profile-changed');
        if (baseLine.version.adapterVersion !== candLine.version.adapterVersion) addReason('adapter-version-changed');
        if (baseLine.version.targetHash !== candLine.version.targetHash ||
            baseLine.version.targetVersion !== candLine.version.targetVersion) addReason('target-version-changed');
        if (baseLine.status === 'incomplete' || candLine.status === 'incomplete') addReason('incomplete-round');
        if (baseLine.status === 'not-run' || candLine.status === 'not-run') {
          addReason(baseLine.cause === 'not-integrated' || candLine.cause === 'not-integrated' ? 'not-integrated' : 'unavailable-source');
        }
        (baseLine.gaps || []).forEach(function (gap) { addGap(line, gap.code); });
        (candLine.gaps || []).forEach(function (gap) { addGap(line, gap.code); });
      }
      var comparable = !!baseLine && !!candLine && reasons.length === 0;
      var baseRes = baseLine ? baseLine.resource : null;
      var candRes = candLine ? candLine.resource : null;
      var resourceComparable = false;
      var resourceReason = 'resource-unavailable';
      if (baseLine && candLine && baseRes && candRes && baseRes.available && candRes.available) {
        if (baseRes.scope === candRes.scope && baseRes.method === candRes.method &&
            baseRes.rssUnit === candRes.rssUnit && baseRes.cpuBasis === candRes.cpuBasis &&
            baseRes.logicalCpus === candRes.logicalCpus) {
          resourceComparable = true;
          resourceReason = null;
        } else {
          resourceReason = 'resource-method-different';
        }
      } else if (baseLine && candLine && baseRes && candRes && !baseRes.available && !candRes.available) {
        resourceReason = 'resource-unavailable';
      }
      var baseObserved = !!baseLine && baseLine.sourceType !== 'unavailable' && baseLine.status !== 'not-run';
      var candObserved = !!candLine && candLine.sourceType !== 'unavailable' && candLine.status !== 'not-run';
      var durationDeltaMs = null;
      var durationDeltaPct = null;
      if (comparable && baseObserved && candObserved && typeof baseLine.durationMs === 'number' && typeof candLine.durationMs === 'number') {
        durationDeltaMs = candLine.durationMs - baseLine.durationMs;
        durationDeltaPct = baseLine.durationMs > 0 ? (durationDeltaMs / baseLine.durationMs) * 100 : null;
      }
      var statusChange = 'incomparable';
      if (comparable) {
        if (baseLine.status === candLine.status) statusChange = 'unchanged';
        else if (baseLine.status === 'failed' && candLine.status === 'passed') statusChange = 'recovered';
        else if (baseLine.status === 'passed' && candLine.status === 'failed') statusChange = 'new-failed';
        else if (baseLine.status === 'failed' && candLine.status === 'failed') statusChange = 'persistent-failed';
        else statusChange = 'status-changed';
      } else if (!baseLine || !candLine) {
        statusChange = 'missing-line';
      } else if (baseLine.status === 'not-run' || candLine.status === 'not-run') {
        statusChange = 'not-run';
      }
      var baseTests = baseLine ? baseLine.tests : { total: 0, passed: 0, failed: 0, skipped: 0 };
      var candTests = candLine ? candLine.tests : { total: 0, passed: 0, failed: 0, skipped: 0 };
      var baseResSummary = baseRes && baseRes.available ? { cpuAvgPct: baseRes.summary.cpuAvgPct, memoryPeakMB: baseRes.summary.memoryPeakMB, cpuTimeMs: baseRes.summary.cpuTimeMs } : null;
      var candResSummary = candRes && candRes.available ? { cpuAvgPct: candRes.summary.cpuAvgPct, memoryPeakMB: candRes.summary.memoryPeakMB, cpuTimeMs: candRes.summary.cpuTimeMs } : null;
      var resourceTrend = resourceComparable ? {
        comparable: true,
        reasonCode: null,
        reasonLabel: null,
        baselineSummary: baseResSummary,
        candidateSummary: candResSummary,
        cpuAvgDeltaPp: candResSummary.cpuAvgPct - baseResSummary.cpuAvgPct,
        memoryPeakDeltaMB: candResSummary.memoryPeakMB - baseResSummary.memoryPeakMB,
        cpuTimeDeltaMs: candResSummary.cpuTimeMs - baseResSummary.cpuTimeMs,
        note: '单次目标 rusage 摘要仅展示变化，不按连续采样判定异常或回归。'
      } : {
        comparable: false,
        reasonCode: resourceReason,
        reasonLabel: w07CompareReasonLabel(resourceReason),
        baselineSummary: baseResSummary,
        candidateSummary: candResSummary,
        cpuAvgDeltaPp: null,
        memoryPeakDeltaMB: null,
        cpuTimeDeltaMs: null,
        note: '资源不可比或缺失时仅展示可用摘要，不作异常或回归判定。'
      };
      var baseVersionHash = baseLine && baseLine.version && typeof baseLine.version.targetHash === 'string' && MONITOR_SHA256_RE.test(baseLine.version.targetHash)
        ? baseLine.version.targetHash : null;
      var candVersionHash = candLine && candLine.version && typeof candLine.version.targetHash === 'string' && MONITOR_SHA256_RE.test(candLine.version.targetHash)
        ? candLine.version.targetHash : null;
      var versionChanged = !!(baseLine && candLine && (
        baseLine.version.targetHash !== candLine.version.targetHash ||
        baseLine.version.targetVersion !== candLine.version.targetVersion ||
        baseLine.version.adapterVersion !== candLine.version.adapterVersion));
      function sideSummary(lineMeta, observed, attribution, aliasSuffix, tests, res, versionHash, duration) {
        if (!lineMeta) return null;
        var attr = w07KnownAttribution(attribution);
        return {
          present: true,
          targetAlias: '目标-' + String(lineIndex + 1).padStart(2, '0') + '-' + aliasSuffix,
          attribution: attr,
          attributionLabel: W07_ATTRIBUTION_LABELS[attr],
          sourceType: includes(W07_SOURCE_TYPES, lineMeta.sourceType) ? lineMeta.sourceType : 'unavailable',
          status: includes(W07_STATUSES, lineMeta.status) ? lineMeta.status : 'not-run',
          statusLabel: w07StatusLabel(lineMeta.status),
          cause: includes(W07_CAUSES, lineMeta.cause) ? lineMeta.cause : 'target-missing',
          causeLabel: w07CauseLabel(lineMeta.cause),
          tests: { total: tests.total, passed: tests.passed, failed: tests.failed, skipped: tests.skipped },
          durationMs: observed ? duration : null,
          versionHash: versionHash,
          adapterVersionAlias: w07KnownAdapterVersionAlias(lineMeta.version ? lineMeta.version.adapterVersion : null),
          resourceAvailable: !!(res && res.available),
          resourceReasonAlias: res && res.available ? null : '资源不可用或未采集'
        };
      }
      lineTrends.push({
        line: line,
        lineLabel: W07_LINE_LABELS[line],
        isPrimary: includes(W07_PRIMARY_LINES, line),
        comparable: comparable,
        reasons: reasons.map(function (code) { return { code: code, label: w07CompareReasonLabel(code) }; }),
        statusChange: statusChange,
        versionChanged: versionChanged,
        baseline: sideSummary(baseLine, baseObserved, baseAttr, '基', baseTests, baseRes, baseVersionHash, baseLine ? baseLine.durationMs : null),
        candidate: sideSummary(candLine, candObserved, candAttr, '候', candTests, candRes, candVersionHash, candLine ? candLine.durationMs : null),
        testsDelta: {
          total: candTests.total - baseTests.total,
          passed: candTests.passed - baseTests.passed,
          failed: candTests.failed - baseTests.failed,
          skipped: candTests.skipped - baseTests.skipped
        },
        durationDeltaMs: durationDeltaMs,
        durationDeltaPct: durationDeltaPct,
        resource: resourceTrend
      });
    });
    gaps.sort(function (a, b) {
      var ia = W07_LINES.indexOf(a.line);
      var ib = W07_LINES.indexOf(b.line);
      if (ia !== ib) return ia - ib;
      return a.code < b.code ? -1 : (a.code > b.code ? 1 : 0);
    });
    var trendByLine = {};
    lineTrends.forEach(function (item) { trendByLine[item.line] = item; });
    var primaryTrends = W07_PRIMARY_LINES.map(function (line) { return trendByLine[line]; });
    var primaryComparable = primaryTrends.every(function (item) { return item && item.comparable; });
    var primaryReasons = [];
    primaryTrends.forEach(function (item) {
      item.reasons.forEach(function (reason) {
        if (primaryReasons.indexOf(reason.code) === -1) primaryReasons.push(reason.code);
      });
    });
    var categoryNotes = {
      new_failed: '通过转为失败（稳定身份对齐）。',
      persistent_failed: '两轮均失败（不判改善）。',
      recovered: '失败转为通过（不替代人工复核）。',
      slower: '耗时达到当前 W03 明显变慢规则；仅展示趋势。',
      unchanged: '未发现状态或耗时显著变化。',
      added: '仅候选存在（不参与退化统计）。',
      missing: '仅基线存在（不参与恢复统计）。',
      non_comparable: '条件不可比，不判新增失败、恢复或明显变慢。'
    };
    var testRows = coreComp.tests.map(function (row, index) {
      var trend = trendByLine[row.line] || null;
      var nonComparable = row.category === 'non_comparable';
      var noteText = categoryNotes[row.category] || '已记录结构化对齐结果。';
      if (nonComparable && trend && trend.reasons.length) {
        noteText = 'W07 条件不可比（' + trend.reasons.map(function (r) { return r.label; }).join('、') + '）：不作回归判定。';
      }
      return {
        itemAlias: '对比项-' + String(index + 1).padStart(3, '0'),
        line: includes(W07_LINES, row.line) ? row.line : 'W',
        lineLabel: W07_LINE_LABELS[row.line] || 'W',
        baselineStatus: row.baseline && includes(['passed', 'failed', 'running', 'skipped'], row.baseline.status) ? row.baseline.status : null,
        candidateStatus: row.candidate && includes(['passed', 'failed', 'running', 'skipped'], row.candidate.status) ? row.candidate.status : null,
        category: includes(COMPARE_CATEGORIES, row.category) ? row.category : 'non_comparable',
        categoryLabel: COMPARE_CATEGORY_LABELS[row.category] || COMPARE_CATEGORY_LABELS.non_comparable,
        durationDeltaMs: nonComparable || typeof row.durationDeltaMs !== 'number' || !Number.isFinite(row.durationDeltaMs) ? null : row.durationDeltaMs,
        durationDeltaPct: nonComparable || typeof row.durationDeltaPct !== 'number' || !Number.isFinite(row.durationDeltaPct) ? null : row.durationDeltaPct,
        note: noteText
      };
    });
    var conclusions = [];
    function addConclusion(severity, title, detail) {
      conclusions.push({ severity: severity, title: title, detail: detail });
    }
    primaryTrends.forEach(function (trend) {
      var lineLabel = trend.lineLabel;
      var base = trend.baseline;
      var cand = trend.candidate;
      if (!base || !cand) {
        addConclusion('warning', '主覆盖缺口：' + lineLabel + ' 线回执缺失',
          '基线或候选未包含 ' + lineLabel + ' 线；覆盖不完整，不判全部通过。');
        return;
      }
      if (cand.sourceType === 'unavailable' || cand.status === 'not-run') {
        addConclusion('warning', '主覆盖缺口：' + lineLabel + ' 线未运行',
          lineLabel + ' 线未运行（' + cand.causeLabel + '）；不纳入通过或回归结论。');
        return;
      }
      if (cand.attribution !== 'built-in-adapter') {
        addConclusion('warning', lineLabel + ' 线非内置采集',
          lineLabel + ' 线来源为' + cand.attributionLabel + '，不计入内置主覆盖通过统计或内置采集结论。');
      }
      if (cand.status === 'failed') {
        addConclusion('error', lineLabel + ' 线候选检查失败：' + cand.tests.failed + ' 项失败',
          lineLabel + ' 线在候选轮次有 ' + cand.tests.failed + ' 项失败、' +
            cand.tests.passed + ' 项通过；仅代表该目标套件结果，不推断原因或责任。');
      } else if (cand.status === 'incomplete') {
        addConclusion('warning', lineLabel + ' 线运行不完整',
          lineLabel + ' 线候选状态不完整（' + cand.causeLabel + '）；不判通过，也不参与回归统计。');
      } else if (cand.status === 'no-tests') {
        addConclusion('warning', lineLabel + ' 线无测试结果',
          lineLabel + ' 线候选命令未产生测试结果；不判通过。');
      } else if (cand.status === 'skipped') {
        addConclusion('warning', lineLabel + ' 线测试全部跳过',
          lineLabel + ' 线 ' + cand.tests.skipped + ' 项测试全部跳过；不判通过。');
      }
      if (!trend.comparable && trend.reasons.length) {
        addConclusion('warning', lineLabel + ' 线条件不可比',
          lineLabel + ' 线不可比原因：' + trend.reasons.map(function (item) { return item.label; }).join('、') +
            '；不作新增失败、恢复、明显变慢或资源异常判定。');
      } else if (trend.comparable && base.status === 'failed' && cand.status === 'passed') {
        addConclusion('info', lineLabel + ' 线恢复', lineLabel + ' 线由失败转为通过；仍需人工复核。');
      }
      var failureTruncated = [base, cand].some(function (side, idx) {
        var original = idx === 0 ? baseMap[trend.line] : candMap[trend.line];
        return original && (original.gaps || []).some(function (gap) { return gap.code === 'failure-records-truncated'; });
      });
      if (failureTruncated) {
        addConclusion('warning', lineLabel + ' 线失败定位截断',
          lineLabel + ' 线失败数超过每任务 12 条定位上限：失败计数完整保留，仅前 12 条提供失败定位与非真实原因省略说明。');
      }
    });
    var primaryPassedAll = primaryTrends.every(function (trend) {
      return trend.comparable && trend.candidate && trend.candidate.status === 'passed' &&
        trend.candidate.sourceType === 'redacted-local' && trend.candidate.attribution === 'built-in-adapter' &&
        trend.baseline && trend.baseline.attribution === 'built-in-adapter';
    });
    if (primaryPassedAll) {
      addConclusion('ok', 'A/R/H/iOS 内置主覆盖目标检查通过',
        '四条主覆盖线内置目标套件在基线与候选轮次均通过且条件可比；仅代表各自目标小套件，不代表全项目或整线验收。');
    }
    var anySynthetic = lineTrends.some(function (trend) {
      return (trend.baseline && trend.baseline.sourceType === 'synthetic') ||
        (trend.candidate && trend.candidate.sourceType === 'synthetic');
    });
    if (anySynthetic) {
      addConclusion('warning', '含合成协议示例（非实测）',
        '合成线别仅用于协议与展示验证，不纳入真实结论或趋势判断。');
    }
    var anyExternal = lineTrends.some(function (trend) {
      return (trend.baseline && trend.baseline.attribution === 'external-protocol') ||
        (trend.candidate && trend.candidate.attribution === 'external-protocol');
    });
    if (anyExternal) {
      addConclusion('warning', '含外部脱敏协议（非内置采集）',
        '外部脱敏协议线别不能因自声明计入内置真实采集；仅按协议展示来源归属与缺口说明。');
    }
    var auxNotIntegrated = W07_AUX_LINES.filter(function (line) {
      var trend = trendByLine[line];
      return !trend.baseline || !trend.candidate ||
        trend.baseline.sourceType === 'unavailable' || trend.candidate.sourceType === 'unavailable';
    });
    if (auxNotIntegrated.length) {
      var auxVtd = auxNotIntegrated.filter(function (line) { return line !== 'W'; });
      if (auxVtd.length) {
        addConclusion('warning', 'V/T/D 未接入实际生产者',
          'V/T/D 线缺席：' + auxVtd.map(function (line) { return W07_LINE_LABELS[line]; }).join('、') +
            ' 未接入实际生产者，仅支持显式外部脱敏协议与合成示例；不冒充实测，不纳入内置实测结论。');
      }
      if (auxNotIntegrated.indexOf('W') !== -1) {
        addConclusion('info', 'W 线为适配器观测层',
          'W 线为 W 侧适配器/观测层自身，不作为被验收工程线实测。');
      }
    }
    if (primaryComparable && coreComp.counts.regressions > 0) {
      addConclusion('warning', '测试对齐发现 ' + coreComp.counts.regressions + ' 项退化/明显变慢',
        '沿用 W03 稳定身份对齐：新增失败 ' + coreComp.counts.new_failed +
          '、明显变慢 ' + coreComp.counts.slower + '；耗时波动仅代表当前小套件观测，不推断根因。');
    } else if (primaryComparable) {
      addConclusion('info', '测试对齐未发现新增失败或明显变慢',
        '沿用 W03 稳定身份对齐，共 ' + coreComp.counts.total + ' 项；耗时与测试趋势仅作观测参考。');
    }
    var incomparableLines = lineTrends.filter(function (trend) { return !trend.comparable; });
    if (incomparableLines.length && !primaryComparable) {
      addConclusion('warning', '主覆盖条件不可比',
        'A/R/H/iOS 存在不可比条件（' + primaryReasons.map(w07CompareReasonLabel).join('、') +
          '）；不误报回归或异常，W03 中对应行标记为不可比较。');
    }
    var sevRank = { error: 0, warning: 1, info: 2, ok: 3 };
    conclusions.sort(function (a, b) { return sevRank[a.severity] - sevRank[b.severity]; });
    conclusions.forEach(function (item, index) {
      item.id = 'C' + (index + 1);
      item.severityLabel = W06_SEVERITY_LABELS[item.severity] || item.severity;
    });
    var compatibilityLines = lineTrends.map(function (trend) {
      return {
        line: trend.line,
        lineLabel: trend.lineLabel,
        comparable: trend.comparable,
        reasons: trend.reasons,
        versionChanged: trend.versionChanged,
        attributionChanged: trend.reasons.some(function (r) { return r.code === 'attribution-changed'; }),
        resourceComparable: trend.resource.comparable,
        resourceReason: trend.resource.reasonCode
      };
    });
    var safeCounts = coreComp.counts;
    var report = {
      reportType: W07_COMPARISON_FORMAT,
      formatVersion: W07_VERSION,
      deterministic: true,
      kind: 'w07-comparison',
      scope: {
        label: 'W07 跨轮次档案对比（显式选中的本地脱敏回执）',
        baselineAlias: baselineAlias,
        candidateAlias: candidateAlias,
        primaryLines: W07_PRIMARY_LINES,
        auxiliaryLines: W07_AUX_LINES,
        baselineSourceType: baseReceipt.meta.source === 'synthetic' ? 'synthetic' : 'redacted-local',
        candidateSourceType: candReceipt.meta.source === 'synthetic' ? 'synthetic' : 'redacted-local',
        baselineKind: baseReceipt.meta.w07.kind,
        candidateKind: candReceipt.meta.w07.kind,
        note: '仅使用本地别名、固定枚举、固定中文模板与结构化数值；复用 W03 稳定身份对齐并独立校验 W07 目标版本与条件可比性；不推断根因或责任归属。'
      },
      baseline: w07SafeCoverageSummary(baseObs),
      candidate: w07SafeCoverageSummary(candObs),
      compatibility: {
        primaryComparable: primaryComparable,
        w03Safe: primaryComparable,
        primaryReasons: primaryReasons.map(function (code) { return { code: code, label: w07CompareReasonLabel(code) }; }),
        lines: compatibilityLines
      },
      lineTrends: lineTrends,
      testAlignment: {
        counts: {
          total: safeCounts.total, new_failed: safeCounts.new_failed, persistent_failed: safeCounts.persistent_failed,
          recovered: safeCounts.recovered, slower: safeCounts.slower, unchanged: safeCounts.unchanged,
          added: safeCounts.added, missing: safeCounts.missing, non_comparable: safeCounts.non_comparable,
          regressions: safeCounts.regressions
        },
        rows: testRows,
        note: '沿用 W03 稳定任务/测试身份对齐；报告仅输出本地对比项别名、线别与固定说明；不可比条件行标记为 non_comparable，不参与回归或明显变慢统计。'
      },
      conclusions: conclusions,
      gaps: gaps,
      limitations: [
        'A/R/H/iOS 仅为各自小型内置目标套件或 W 侧 H 资产一致性检查的真实运行结果，不代表整线或全项目验收。',
        'V/T/D 没有内置实际生产者接入；外部脱敏协议仅按协议接收，不代表内置采集，合成示例不纳入实测结论。',
        '目标资源为单次目标进程树 rusage 摘要（或缺失明确不可用），不按连续时间序列判定异常或回归；资源条件不匹配时不判定变化。',
        '目标版本差异仅展示趋势与可比性标记，不推断模型/代码因果，不构成责任证明；W 线为适配器与观测层自身。',
        '每任务最多保留 12 条失败定位记录；超过时失败计数仍完整保留并在缺口/结论中说明截断。'
      ]
    };
    return report;
  }

  function w07ShortHash(hash) {
    return typeof hash === 'string' && hash.length >= 12 ? hash.slice(0, 12) : '未提供';
  }

  function w07ReportDurationText(side) {
    if (!side || side.durationMs === null || side.durationMs === undefined) return '未运行';
    return w07FormatDurationMs(side.durationMs);
  }

  function renderW07ComparisonMarkdown(report) {
    var lines = [];
    lines.push('# W07 跨轮次统一可观测性对比报告');
    lines.push('');
    lines.push('- 报告格式：`' + report.reportType + '` / 版本 `' + report.formatVersion + '`（确定性离线生成）');
    lines.push('- 对比范围：' + report.scope.label);
    lines.push('- 轮次：基线 `' + report.scope.baselineAlias + '` → 候选 `' + report.scope.candidateAlias + '`');
    lines.push('- 主覆盖线可比（A/R/H/iOS）：' + (report.compatibility.primaryComparable ? '是' : '否'));
    lines.push('- 隐私说明：本报告仅使用固定轮次/线别别名、本地目标/对比项别名、固定枚举、固定模板与结构化数值；不包含导入的原始目标标识、标题、配置、路径、命令、原始输出、账户、密钥或自由文本。');
    lines.push('');
    lines.push('## 覆盖与条件可比性');
    lines.push('');
    lines.push('| 线别 | 来源归属（基/候） | 状态（基/候） | 测试（基/候） | 耗时（基/候） | 目标版本指纹（基/候） | 可比性 |');
    lines.push('| --- | --- | --- | --- | --- | --- | --- |');
    report.lineTrends.forEach(function (trend) {
      var b = trend.baseline;
      var c = trend.candidate;
      var sourceText = (b ? b.attributionLabel : '缺失') + ' / ' + (c ? c.attributionLabel : '缺失');
      var statusText = (b ? b.statusLabel : '缺失') + ' / ' + (c ? c.statusLabel : '缺失');
      var testsText = (b ? b.tests.total + '（' + b.tests.passed + '/' + b.tests.failed + '/' + b.tests.skipped + '）' : '—') +
        ' / ' + (c ? c.tests.total + '（' + c.tests.passed + '/' + c.tests.failed + '/' + c.tests.skipped + '）' : '—');
      var durationText = w07ReportDurationText(b) + ' / ' + w07ReportDurationText(c);
      var versionText = (b ? w07ShortHash(b.versionHash) : '—') + ' / ' + (c ? w07ShortHash(c.versionHash) : '—');
      var compText = trend.comparable ? '可比' : '不可比（' + trend.reasons.map(function (r) { return r.label; }).join('、') + '）';
      lines.push('| ' + trend.lineLabel + ' | ' + sourceText + ' | ' + statusText + ' | ' + testsText + ' | ' +
        durationText + ' | ' + versionText + ' | ' + compText + ' |');
    });
    lines.push('');
    lines.push('## 线别目标版本 / 耗时 / 测试趋势');
    report.lineTrends.forEach(function (trend) {
      var b = trend.baseline;
      var c = trend.candidate;
      lines.push('- **' + trend.lineLabel + '**：目标 `' + (b ? b.targetAlias : '缺失') + '` / `' + (c ? c.targetAlias : '缺失') + '`；状态变化 `' +
        trend.statusChange + '`；目标版本变化：' + (trend.versionChanged ? '是（该线标为不可比，不判回归）' : '否') + '；测试变化 ' +
        (trend.testsDelta.total >= 0 ? '+' : '') + trend.testsDelta.total + ' 总数 / ' +
        (trend.testsDelta.passed >= 0 ? '+' : '') + trend.testsDelta.passed + ' 通过 / ' +
        (trend.testsDelta.failed >= 0 ? '+' : '') + trend.testsDelta.failed + ' 失败 / ' +
        (trend.testsDelta.skipped >= 0 ? '+' : '') + trend.testsDelta.skipped + ' 跳过');
      if (trend.comparable && trend.durationDeltaMs !== null) {
        lines.push('  - 耗时变化：' + (trend.durationDeltaMs >= 0 ? '+' : '-') + w07FormatDurationMs(Math.abs(trend.durationDeltaMs)) +
          (trend.durationDeltaMs < 0 ? '（缩短）' : '') +
          (trend.durationDeltaPct !== null ? '（' + (trend.durationDeltaPct >= 0 ? '+' : '') + w06Num(trend.durationDeltaPct, 2) + '%）' : '') +
          '；仅展示趋势，不推断根因。');
      } else if (b && c && b.status === 'not-run' && c.status === 'not-run') {
        lines.push('  - 耗时变化：未运行（缺口，不按零值展示，不作趋势判定）。');
      } else {
        lines.push('  - 耗时变化：未判定（条件不可比或缺失）；不作回归/变慢判定。');
      }
      if (trend.resource.comparable) {
        lines.push('  - 目标资源（单次 rusage 摘要，仅展示）：CPU 均值 ' + w06Num(trend.resource.baselineSummary.cpuAvgPct, 2) + '% → ' +
          w06Num(trend.resource.candidateSummary.cpuAvgPct, 2) + '%（' + w06Num(trend.resource.cpuAvgDeltaPp, 2) + ' pp）；内存峰值 ' +
          w06Num(trend.resource.baselineSummary.memoryPeakMB, 2) + ' MB → ' + w06Num(trend.resource.candidateSummary.memoryPeakMB, 2) +
          ' MB（' + w06Num(trend.resource.memoryPeakDeltaMB, 2) + ' MB）；' + trend.resource.note);
      } else {
        lines.push('  - 目标资源：' + trend.resource.reasonLabel + '（基线 ' +
          (b && b.resourceAvailable ? '可用' : '不可用') + ' / 候选 ' + (c && c.resourceAvailable ? '可用' : '不可用') +
          '）；仅展示可用摘要，不作异常或回归判定。');
      }
    });
    lines.push('');
    lines.push('## 测试对齐与趋势（复用 W03）');
    var counts = report.testAlignment.counts;
    lines.push('- 计数：共 ' + counts.total + ' 项；新增失败 ' + counts.new_failed + '、明显变慢 ' + counts.slower +
      '、持续失败 ' + counts.persistent_failed + '、恢复 ' + counts.recovered + '、无显著变化 ' + counts.unchanged +
      '、新增 ' + counts.added + '、缺失 ' + counts.missing + '、不可比较 ' + counts.non_comparable + '。');
    if (report.testAlignment.rows.length) {
      lines.push('');
      lines.push('| 对比项（本地别名） | 线别 | 基线 → 候选状态 | 类别 | 耗时变化 | 说明 |');
      lines.push('| --- | --- | --- | --- | --- | --- |');
      report.testAlignment.rows.forEach(function (row) {
        lines.push('| `' + row.itemAlias + '` | ' + row.lineLabel + ' | ' +
          (row.baselineStatus || '—') + ' → ' + (row.candidateStatus || '—') + ' | ' + row.categoryLabel + ' | ' +
          (typeof row.durationDeltaMs === 'number' && Number.isFinite(row.durationDeltaMs)
            ? (row.durationDeltaMs >= 0 ? '+' : '-') + w07FormatDurationMs(Math.abs(row.durationDeltaMs)) +
              (row.durationDeltaMs < 0 ? '（缩短）' : '') +
              (typeof row.durationDeltaPct === 'number' && Number.isFinite(row.durationDeltaPct)
                ? '（' + (row.durationDeltaPct >= 0 ? '+' : '') + w06Num(row.durationDeltaPct, 2) + '%）' : '')
            : '—') + ' | ' + w06MdCell(row.note) + ' |');
      });
    }
    lines.push('');
    lines.push('## 诊断结论');
    report.conclusions.forEach(function (item) {
      lines.push('- **' + item.id + ' [' + item.severityLabel + '] ' + item.title + '**：' + item.detail);
    });
    lines.push('');
    lines.push('## 缺口与边界');
    report.gaps.forEach(function (gap) {
      lines.push('- ' + W07_LINE_LABELS[gap.line] + ' · `' + gap.code + '`：' + gap.text);
    });
    report.limitations.forEach(function (item) { lines.push('- ' + item); });
    lines.push('');
    lines.push('---');
    lines.push('本报告由离线本地规则生成，未调用在线服务，不推断根因或责任归属；不代表全项目验收。');
    return lines.join('\n') + '\n';
  }

  function serializeW07ComparisonJson(report) {
    return JSON.stringify(report, null, 2) + '\n';
  }

  function getW07ComparisonFileNames() {
    return {
      markdown: 'w07-comparison.redacted.md',
      json: 'w07-comparison.redacted.json'
    };
  }

  // ===== W08 工程质量中心：稳定身份、版本化档案、多轮回归与项目级本地检查分析 =====
  var W08_ARCHIVE_FORMAT = 'u-aetheria-w08-quality-archive';
  var W08_ARCHIVE_VERSION = '1.0';
  var W08_REPORT_FORMAT = 'u-aetheria-w08-quality-report';
  var W08_REPORT_VERSION = '1.0';
  var W08_LOCAL_ANALYSIS_FORMAT = 'u-aetheria-w08-local-checks-analysis';
  var W08_LOCAL_ANALYSIS_VERSION = '1.0';
  var W08_SUMMARY_SNAPSHOT_VERSION = '1.0';
  var W08_EMPTY_ARCHIVE_TIME = '1970-01-01T00:00:00.000Z';
  var W08_MAX_ROUNDS = 24;
  var W08_MAX_TESTS_PER_LINE = 60;
  var W08_MAX_ARCHIVE_BYTES = 4 * 1024 * 1024;
  var W08_MAX_SUMMARY_BYTES = 1024 * 1024;
  var W08_MAX_TARGET_SHA = 64;
  var W08_RULES = Object.freeze({
    rulesVersion: 'w08-rules/2',
    slowdownPct: 30,
    slowdownAbsMs: 0.5,
    persistentSlowdownTransitions: 2,
    minComparisonRounds: 2
  });
  var W08_CATEGORIES = Object.freeze([
    'new_failure', 'persistent_failure', 'recurrence', 'current_failure', 'recovered',
    'new_slowdown', 'persistent_slowdown',
    'coverage_missing', 'unverified', 'review_needed', 'stable'
  ]);
  var W08_ACTIONABLE_CATEGORIES = Object.freeze([
    'new_failure', 'persistent_failure', 'recurrence', 'current_failure', 'recovered',
    'new_slowdown', 'persistent_slowdown',
    'coverage_missing', 'unverified', 'review_needed'
  ]);
  var W08_CATEGORY_LABELS = Object.freeze({
    new_failure: '新增失败',
    persistent_failure: '连续失败',
    recurrence: '修复后复发',
    current_failure: '当前失败',
    recovered: '当前恢复（历史风险）',
    new_slowdown: '新增变慢',
    persistent_slowdown: '持续变慢',
    coverage_missing: '覆盖缺失',
    unverified: '未复验',
    review_needed: '待复核',
    stable: '稳定'
  });
  var W08_CATEGORY_ORDER = Object.freeze([
    'new_failure', 'persistent_failure', 'recurrence', 'current_failure', 'persistent_slowdown',
    'new_slowdown', 'coverage_missing', 'review_needed', 'unverified', 'recovered', 'stable'
  ]);
  var W08_PRIORITY_ORDER = Object.freeze(['P0', 'P1', 'P2', 'P3', 'DEMO']);
  var W08_PRIORITY_LABELS = Object.freeze({
    P0: '优先处理',
    P1: '尽快复验',
    P2: '补充证据',
    P3: '观察确认',
    DEMO: '合成演示'
  });
  var W08_PRIORITY_BY_CATEGORY = Object.freeze({
    new_failure: 'P0',
    persistent_failure: 'P0',
    recurrence: 'P0',
    current_failure: 'P0',
    persistent_slowdown: 'P1',
    coverage_missing: 'P1',
    new_slowdown: 'P2',
    review_needed: 'P2',
    unverified: 'P2',
    recovered: 'P3'
  });
  var W08_REASON_LABELS = Object.freeze({
    'new-failure': '截止轮失败且此前有效观测均为通过（存在可比通过基线）',
    'persistent-failure': '窗口完整且无缺测/跳过/不兼容间隔；历史已出现失败且首次失败后至截止轮前未见有效通过（含 fail→fail、pass→fail→fail），连续失败延续至截止轮',
    'recurrence': '当前截止轮再次失败（历史上曾经历失败后有效通过，优先于连续失败判定）',
    'current-failure': '截止轮实际失败，但为单轮失败或历史不完整（含缺测/跳过/无结果/不兼容），仅确认当前失败并需复验（不宣称新增回归/连续失败）',
    'recovered': '历史曾出现失败，当前截止轮有效通过且历史完整（仅历史恢复风险，不代表当前失败）',
    'historical-recurrence': '历史曾出现失败→有效通过→再次失败→当前通过（仅历史复发风险，不代表当前仍失败）',
    'post-recovery-slowdown': '早期失败已恢复后，近期通过轮次仍出现达到阈值的变慢，不能由恢复状态掩盖',
    'slowdown-transition': '相邻有效通过轮次耗时达到变慢阈值',
    'persistent-slowdown': '连续多个相邻有效通过轮次耗时达到变慢阈值',
    'missing-line': '轮次缺少该线观测',
    'line-unavailable': '该线未运行或不可用',
    'line-incomplete': '该线状态不完整，不作恢复/退化依据',
    'line-skipped': '该线为跳过状态，不作通过/恢复依据',
    'line-no-tests': '该线无测试结果',
    'cutoff-missing-line': '截止轮缺少该线',
    'cutoff-missing-test': '截止轮缺少该测试项',
    'cutoff-test-skipped': '截止轮该测试项被跳过',
    'cutoff-line-skipped': '截止轮该线被跳过',
    'line-not-run': '该线未运行',
    'incomplete-history': '历史轮次存在缺测/跳过/无结果/不兼容，不跨间隙推断连续失败、恢复、稳定或退化',
    'no-prior-observed': '缺少此前有效观测或可比通过基线，不能确认新增回归、恢复或稳定',
    'no-comparable-pass-baseline': '缺少可比的先前有效通过基线，不能确认新增回归',
    'invalid-test-status': '测试状态无效或不完整',
    'invalid-duration': '缺少有效正耗时，不能判断变慢',
    'target-changed': '目标身份变化',
    'profile-changed': '目标配置变化',
    'target-kind-changed': '目标类型变化',
    'attribution-changed': '来源归属变化',
    'adapter-version-changed': '适配器版本变化',
    'target-version-changed': '目标版本指纹变化',
    'resource-condition-changed': '资源采样口径/可用性变化',
    'failure-records-truncated': '失败定位超过上限而截断，计数与失败状态仍保留',
    'synthetic-demo': '合成协议演示（非实测，不计入真实质量结论）',
    'external-protocol': '外部脱敏协议（非内置采集）'
  });
  var W08_STATE_LABELS = Object.freeze({
    passed: '通过',
    failed: '失败',
    skipped: '跳过',
    running: '运行中',
    invalid: '无效状态',
    'missing-line': '缺少线',
    'missing-test': '缺少测试项',
    'line-unavailable': '线不可用',
    'line-incomplete': '线不完整',
    'line-skipped': '线跳过',
    'line-no-tests': '线无测试',
    'line-not-run': '线未运行'
  });
  var W08_CURRENT_STATE_LABELS = Object.freeze({
    passed: '当前通过',
    failed: '当前失败',
    skipped: '当前跳过',
    running: '当前运行中',
    invalid: '当前状态无效',
    'missing-line': '当前缺少线',
    'missing-test': '当前缺少测试项',
    'line-unavailable': '当前线不可用',
    'line-incomplete': '当前线不完整',
    'line-skipped': '当前线跳过',
    'line-no-tests': '当前线无测试',
    'line-not-run': '当前线未运行'
  });
  var W08_COLLECTION_QUALITY_LABELS = Object.freeze({
    passed: '本轮采集完整且主覆盖通过',
    failed: '本轮采集存在实际失败',
    incomplete: '本轮采集超时/中断/不完整',
    skipped: '本轮主覆盖存在跳过测试',
    'no-tests': '本轮主覆盖无测试结果'
  });
  var W08_SUITE_NAMES = Object.freeze(['contracts', 'synthetic', 'art-preview', 'native-workshop']);
  var W08_SUMMARY_ISSUE_LABELS = Object.freeze({
    'results-suite-mismatch': 'results 与 suites 集合不一致',
    'scripts-suite-mismatch': 'script_sha256 与 suites 集合不一致',
    'missing-result': '已声明 suite 缺少结果',
    'missing-script-sha256': '已声明 suite 缺少脚本指纹',
    'clean-commit-inconsistent': 'clean_commit 与 checkout 状态矛盾',
    'time-reversed': 'finished_at 早于 started_at'
  });
  var W08_ARCHIVE_GAP_CODES = (function () {
    var set = Object.create(null);
    Object.keys(W07_GAP_LABELS).forEach(function (code) { set[code] = true; });
    set['other-gap'] = true;
    return set;
  })();

  function w08HasOwn(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
  }

  function w08IsPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value) &&
      Object.prototype.toString.call(value) === '[object Object]';
  }

  function w08SameKeys(object, keys) {
    if (!w08IsPlainObject(object)) return false;
    var own = Object.keys(object);
    if (own.length !== keys.length) return false;
    for (var i = 0; i < keys.length; i += 1) {
      if (!w08HasOwn(object, keys[i])) return false;
    }
    return true;
  }

  function w08Fail(message) {
    return {
      ok: false,
      errorCount: 1,
      errors: [{ path: 'w08', message: typeof message === 'string' ? message : 'W08 数据校验未通过（脱敏错误）' }]
    };
  }

  function w08Sha256(text) {
    var data = new TextEncoder().encode(String(text));
    var K = [
      0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
      0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
      0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
      0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
      0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
      0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
      0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
      0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
    ];
    var H = [
      0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    ];
    var bitLength = data.length * 8;
    var paddedLength = ((data.length + 8) >> 6 << 6) + 64;
    var bytes = new Uint8Array(paddedLength);
    bytes.set(data);
    bytes[data.length] = 0x80;
    var view = new DataView(bytes.buffer);
    view.setUint32(paddedLength - 8, Math.floor(bitLength / 0x100000000) >>> 0);
    view.setUint32(paddedLength - 4, bitLength >>> 0);
    var W = new Uint32Array(64);
    for (var offset = 0; offset < paddedLength; offset += 64) {
      for (var i = 0; i < 16; i += 1) W[i] = view.getUint32(offset + i * 4);
      for (i = 16; i < 64; i += 1) {
        var s0 = ((W[i - 15] >>> 7) | (W[i - 15] << 25)) ^ ((W[i - 15] >>> 18) | (W[i - 15] << 14)) ^ (W[i - 15] >>> 3);
        var s1 = ((W[i - 2] >>> 17) | (W[i - 2] << 15)) ^ ((W[i - 2] >>> 19) | (W[i - 2] << 13)) ^ (W[i - 2] >>> 10);
        W[i] = (W[i - 16] + s0 + W[i - 7] + s1) >>> 0;
      }
      var a = H[0], b = H[1], c = H[2], d = H[3], e = H[4], f = H[5], g = H[6], h = H[7];
      for (i = 0; i < 64; i += 1) {
        var S1 = ((e >>> 6) | (e << 26)) ^ ((e >>> 11) | (e << 21)) ^ ((e >>> 25) | (e << 7));
        var ch = (e & f) ^ (~e & g);
        var temp1 = (h + S1 + ch + K[i] + W[i]) >>> 0;
        var S0 = ((a >>> 2) | (a << 30)) ^ ((a >>> 13) | (a << 19)) ^ ((a >>> 22) | (a << 10));
        var maj = (a & b) ^ (a & c) ^ (b & c);
        var temp2 = (S0 + maj) >>> 0;
        h = g; g = f; f = e; e = (d + temp1) >>> 0;
        d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
      }
      H[0] = (H[0] + a) >>> 0; H[1] = (H[1] + b) >>> 0; H[2] = (H[2] + c) >>> 0; H[3] = (H[3] + d) >>> 0;
      H[4] = (H[4] + e) >>> 0; H[5] = (H[5] + f) >>> 0; H[6] = (H[6] + g) >>> 0; H[7] = (H[7] + h) >>> 0;
    }
    return H.map(function (value) { return ('00000000' + (value >>> 0).toString(16)).slice(-8); }).join('');
  }

  function w08IsHash64(value) {
    return typeof value === 'string' && /^[0-9a-f]{64}$/.test(value);
  }

  function w08IsIsoTimestamp(value) {
    return typeof value === 'string' && value.length <= 40 &&
      /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value) &&
      Number.isFinite(Date.parse(value));
  }

  function w08IsGitSha(value) {
    return typeof value === 'string' && /^[0-9a-fA-F]{40}(?:[0-9a-fA-F]{24})?$/.test(value);
  }

  function w08RoundAlias(index) {
    return '轮次-' + (index + 1 < 10 ? '0' : '') + (index + 1);
  }

  function w08TargetKey(line, targetId, profile, targetKind) {
    return w08Sha256('target-key\u0000' + line + '\u0000' + targetId + '\u0000' + (profile || '') + '\u0000' + targetKind);
  }

  function w08TargetAlias(line, targetKey) {
    return '目标-' + line + '-' + String(targetKey || '').slice(0, 6).toUpperCase();
  }

  function w08StableTestKey(line, testId) {
    return w08Sha256('test-key\u0000' + line + '\u0000' + testId);
  }

  function w08TestAlias(line, testKey) {
    return '检查项-' + line + '-' + String(testKey || '').slice(0, 6).toUpperCase();
  }

  function w08TestAliasFor(line, testId) {
    return w08TestAlias(line, w08StableTestKey(line, testId));
  }

  function w08FailureRef(line, testId, failureId) {
    return '失败-' + w08Sha256('failure\u0000' + line + '\u0000' + testId + '\u0000' + failureId).slice(0, 8).toUpperCase();
  }

  function w08LogRef(line, logId) {
    return '日志-' + w08Sha256('log\u0000' + line + '\u0000' + logId).slice(0, 8).toUpperCase();
  }

  function w08CloneRules() {
    return {
      rulesVersion: W08_RULES.rulesVersion,
      slowdownPct: W08_RULES.slowdownPct,
      slowdownAbsMs: W08_RULES.slowdownAbsMs,
      persistentSlowdownTransitions: W08_RULES.persistentSlowdownTransitions,
      minComparisonRounds: W08_RULES.minComparisonRounds
    };
  }

  function w08RulesMatch(raw) {
    return w08SameKeys(raw, ['rulesVersion', 'slowdownPct', 'slowdownAbsMs', 'persistentSlowdownTransitions', 'minComparisonRounds']) &&
      raw.rulesVersion === W08_RULES.rulesVersion &&
      raw.slowdownPct === W08_RULES.slowdownPct &&
      raw.slowdownAbsMs === W08_RULES.slowdownAbsMs &&
      raw.persistentSlowdownTransitions === W08_RULES.persistentSlowdownTransitions &&
      raw.minComparisonRounds === W08_RULES.minComparisonRounds;
  }

  function w08ParseIsoToMicros(value) {
    if (!w08IsIsoTimestamp(value)) return null;
    var match = value.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|([+-])(\d{2}):(\d{2}))$/);
    if (!match) return null;
    var frac = (match[7] || '').padEnd(6, '0');
    var utcMs = Date.UTC(Number(match[1]), Number(match[2]) - 1, Number(match[3]),
      Number(match[4]), Number(match[5]), Number(match[6]), Math.floor(Number(frac) / 1000));
    if (!Number.isFinite(utcMs)) return null;
    var offsetMs = 0;
    if (match[8] !== 'Z') {
      offsetMs = (Number(match[10]) * 60 + Number(match[11])) * 60000;
      if (match[9] === '-') offsetMs = -offsetMs;
    }
    return (utcMs - offsetMs) * 1000 + (Number(frac) % 1000);
  }

  function w08NormalizeTargetCommit(raw) {
    if (raw === undefined || raw === null) return { provided: false, valid: true, value: null };
    if (typeof raw !== 'string') return { provided: true, valid: false, value: null };
    var trimmed = raw.trim();
    if (trimmed === '') return { provided: false, valid: true, value: null };
    if (trimmed.length > W08_MAX_TARGET_SHA || !w08IsGitSha(trimmed)) {
      return { provided: true, valid: false, value: null };
    }
    return { provided: true, valid: true, value: trimmed.toLowerCase() };
  }

  function w08PlatformClass(raw) {
    if (/^Darwin|^macOS/i.test(raw)) return 'macos';
    if (/^Linux/i.test(raw)) return 'linux';
    if (/^Windows/i.test(raw)) return 'windows';
    return 'other';
  }

  function w08DeriveSummaryIssues(snapshot) {
    var issues = [];
    var suiteNames = W08_SUITE_NAMES;
    var missingResult = false;
    var missingScript = false;
    var resultsMismatch = false;
    var scriptsMismatch = false;
    for (var i = 0; i < suiteNames.length; i += 1) {
      var entry = snapshot.suites[suiteNames[i]];
      if (entry.declared && !entry.resultPresent) missingResult = true;
      if (!entry.declared && entry.resultPresent) resultsMismatch = true;
      if (entry.declared && entry.scriptSha256 === null) missingScript = true;
      if (!entry.declared && entry.scriptSha256 !== null) scriptsMismatch = true;
    }
    if (missingResult) issues.push('missing-result');
    if (resultsMismatch) issues.push('results-suite-mismatch');
    if (missingScript) issues.push('missing-script-sha256');
    if (scriptsMismatch) issues.push('scripts-suite-mismatch');
    var start = snapshot.checkout;
    var end = snapshot.finalCheckout;
    var computedClean = start.head === end.head && start.dirty === end.dirty && !start.dirty;
    if (snapshot.cleanCommit !== computedClean) issues.push('clean-commit-inconsistent');
    var startUs = w08ParseIsoToMicros(snapshot.startedAt);
    var endUs = w08ParseIsoToMicros(snapshot.finishedAt);
    if (startUs !== null && endUs !== null && endUs < startUs) issues.push('time-reversed');
    issues.sort();
    return issues;
  }

  function w08CanonicalizeRawSummary(raw) {
    var allowedKeys = ['checkout', 'platform', 'python', 'started_at', 'suites', 'results', 'script_sha256', 'finished_at', 'final_checkout', 'clean_commit'];
    var hasDemoMarker = w08IsPlainObject(raw) && w08HasOwn(raw, 'w08_synthetic_demo');
    if (hasDemoMarker) {
      if (typeof raw.w08_synthetic_demo !== 'boolean') return w08Fail('本地检查摘要合成演示标识无效');
      allowedKeys.push('w08_synthetic_demo');
    }
    if (!w08SameKeys(raw, allowedKeys)) {
      return w08Fail('本地检查摘要结构不符合 scripts/local_checks.py summary.json 形状');
    }
    function readCheckout(value) {
      if (!w08SameKeys(value, ['head', 'dirty']) || !w08IsGitSha(value.head) || typeof value.dirty !== 'boolean') return null;
      return { head: value.head.toLowerCase(), dirty: value.dirty };
    }
    var start = readCheckout(raw.checkout);
    var end = readCheckout(raw.final_checkout);
    if (!start || !end) return w08Fail('本地检查摘要 checkout 字段无效');
    if (typeof raw.platform !== 'string' || raw.platform.length === 0 || raw.platform.length > 240) {
      return w08Fail('本地检查摘要 platform 字段无效');
    }
    if (typeof raw.python !== 'string' || raw.python.length === 0 || raw.python.length > 32 ||
        !/^\d+\.\d+(?:\.\d+)?(?:[A-Za-z0-9._+-]*)$/.test(raw.python)) {
      return w08Fail('本地检查摘要 python 字段无效');
    }
    if (!w08IsIsoTimestamp(raw.started_at) || !w08IsIsoTimestamp(raw.finished_at)) {
      return w08Fail('本地检查摘要时间字段无效');
    }
    if (!Array.isArray(raw.suites) || raw.suites.length === 0 || raw.suites.length > W08_SUITE_NAMES.length) {
      return w08Fail('本地检查摘要 suites 字段无效');
    }
    var declared = Object.create(null);
    for (var i = 0; i < raw.suites.length; i += 1) {
      var name = raw.suites[i];
      if (typeof name !== 'string' || !W08_SUITE_NAMES.includes(name) || declared[name]) {
        return w08Fail('本地检查摘要包含未知或重复 suite');
      }
      declared[name] = true;
    }
    if (!w08IsPlainObject(raw.results) || !w08IsPlainObject(raw.script_sha256)) {
      return w08Fail('本地检查摘要 results/script_sha256 字段无效');
    }
    var resultKeys = Object.keys(raw.results);
    var scriptKeys = Object.keys(raw.script_sha256);
    for (i = 0; i < resultKeys.length; i += 1) {
      if (!W08_SUITE_NAMES.includes(resultKeys[i])) return w08Fail('本地检查摘要 results 包含未知 suite');
      var code = raw.results[resultKeys[i]];
      if (typeof code !== 'number' || !Number.isInteger(code) || code < -32768 || code > 32767) {
        return w08Fail('本地检查摘要退出码无效');
      }
    }
    for (i = 0; i < scriptKeys.length; i += 1) {
      if (!W08_SUITE_NAMES.includes(scriptKeys[i])) return w08Fail('本地检查摘要 script_sha256 包含未知 suite');
      if (typeof raw.script_sha256[scriptKeys[i]] !== 'string' || !/^[0-9a-fA-F]{64}$/.test(raw.script_sha256[scriptKeys[i]])) {
        return w08Fail('本地检查摘要脚本指纹无效');
      }
    }
    if (typeof raw.clean_commit !== 'boolean') return w08Fail('本地检查摘要 clean_commit 字段无效');
    var suites = {};
    for (i = 0; i < W08_SUITE_NAMES.length; i += 1) {
      var suite = W08_SUITE_NAMES[i];
      suites[suite] = {
        declared: !!declared[suite],
        resultPresent: w08HasOwn(raw.results, suite),
        exitCode: w08HasOwn(raw.results, suite) ? raw.results[suite] : null,
        scriptSha256: w08HasOwn(raw.script_sha256, suite) ? raw.script_sha256[suite].toLowerCase() : null
      };
    }
    var startUs = w08ParseIsoToMicros(raw.started_at);
    var endUs = w08ParseIsoToMicros(raw.finished_at);
    var durationMs = endUs === null || startUs === null || endUs < startUs ? null : Math.round((endUs - startUs) / 1000 * 1000) / 1000;
    var pythonMatch = raw.python.match(/^(\d+\.\d+)/);
    var snapshot = {
      snapshotVersion: W08_SUMMARY_SNAPSHOT_VERSION,
      sourceHash: w08Sha256(canonicalStringify(raw)),
      startedAt: raw.started_at,
      finishedAt: raw.finished_at,
      durationMs: durationMs,
      platformClass: w08PlatformClass(raw.platform),
      platformHash: w08Sha256(raw.platform),
      pythonMajorMinor: pythonMatch ? pythonMatch[1] : 'unknown',
      pythonHash: w08Sha256(raw.python),
      checkout: start,
      finalCheckout: end,
      cleanCommit: raw.clean_commit,
      syntheticDemo: hasDemoMarker ? raw.w08_synthetic_demo === true : false,
      suites: suites,
      issues: []
    };
    snapshot.issues = w08DeriveSummaryIssues(snapshot);
    var checked = w08ValidateSummarySnapshot(snapshot);
    if (!checked.ok) return checked;
    return { ok: true, summary: checked.summary };
  }

  function w08ValidateSummarySnapshot(raw) {
    if (!w08SameKeys(raw, ['snapshotVersion', 'sourceHash', 'startedAt', 'finishedAt', 'durationMs',
      'platformClass', 'platformHash', 'pythonMajorMinor', 'pythonHash',
      'checkout', 'finalCheckout', 'cleanCommit', 'syntheticDemo', 'suites', 'issues'])) {
      return w08Fail('项目级本地检查摘要快照结构无效');
    }
    if (raw.snapshotVersion !== W08_SUMMARY_SNAPSHOT_VERSION || !w08IsHash64(raw.sourceHash) ||
        !w08IsHash64(raw.platformHash) || !w08IsHash64(raw.pythonHash)) {
      return w08Fail('项目级本地检查摘要快照版本或哈希无效');
    }
    if (!w08IsIsoTimestamp(raw.startedAt) || !w08IsIsoTimestamp(raw.finishedAt)) {
      return w08Fail('项目级本地检查摘要快照时间无效');
    }
    if (!['macos', 'linux', 'windows', 'other'].includes(raw.platformClass) ||
        typeof raw.pythonMajorMinor !== 'string' ||
        !(/^(\d+\.\d+|unknown)$/.test(raw.pythonMajorMinor))) {
      return w08Fail('项目级本地检查摘要快照平台信息无效');
    }
    function readCheckout(value) {
      if (!w08SameKeys(value, ['head', 'dirty']) || !w08IsGitSha(value.head) || typeof value.dirty !== 'boolean') return null;
      return { head: value.head.toLowerCase(), dirty: value.dirty };
    }
    var start = readCheckout(raw.checkout);
    var end = readCheckout(raw.finalCheckout);
    if (!start || !end) return w08Fail('项目级本地检查摘要快照 checkout 无效');
    if (typeof raw.cleanCommit !== 'boolean' || typeof raw.syntheticDemo !== 'boolean') {
      return w08Fail('项目级本地检查摘要快照 cleanCommit 或合成标识无效');
    }
    if (!w08SameKeys(raw.suites, W08_SUITE_NAMES)) return w08Fail('项目级本地检查摘要快照 suites 无效');
    var suites = {};
    for (var i = 0; i < W08_SUITE_NAMES.length; i += 1) {
      var name = W08_SUITE_NAMES[i];
      var entry = raw.suites[name];
      if (!w08SameKeys(entry, ['declared', 'resultPresent', 'exitCode', 'scriptSha256']) ||
          typeof entry.declared !== 'boolean' || typeof entry.resultPresent !== 'boolean' ||
          !(entry.exitCode === null || (Number.isInteger(entry.exitCode) && entry.exitCode >= -32768 && entry.exitCode <= 32767)) ||
          !(entry.scriptSha256 === null || w08IsHash64(entry.scriptSha256))) {
        return w08Fail('项目级本地检查摘要快照 suite 条目无效');
      }
      suites[name] = {
        declared: entry.declared,
        resultPresent: entry.resultPresent,
        exitCode: entry.exitCode,
        scriptSha256: entry.scriptSha256
      };
    }
    if (!Array.isArray(raw.issues) || raw.issues.length > 12) return w08Fail('项目级本地检查摘要快照 issues 无效');
    for (i = 0; i < raw.issues.length; i += 1) {
      if (typeof raw.issues[i] !== 'string' || !w08HasOwn(W08_SUMMARY_ISSUE_LABELS, raw.issues[i])) {
        return w08Fail('项目级本地检查摘要快照 issues 含未知代码');
      }
    }
    var startUs = w08ParseIsoToMicros(raw.startedAt);
    var endUs = w08ParseIsoToMicros(raw.finishedAt);
    if (startUs === null || endUs === null) return w08Fail('项目级本地检查摘要快照时间无法解析');
    var expectedDuration = endUs < startUs ? null : Math.round((endUs - startUs) / 1000 * 1000) / 1000;
    if (raw.durationMs !== expectedDuration) return w08Fail('项目级本地检查摘要快照时长与起止不一致');
    var snapshot = {
      snapshotVersion: raw.snapshotVersion,
      sourceHash: raw.sourceHash,
      startedAt: raw.startedAt,
      finishedAt: raw.finishedAt,
      durationMs: raw.durationMs,
      platformClass: raw.platformClass,
      platformHash: raw.platformHash,
      pythonMajorMinor: raw.pythonMajorMinor,
      pythonHash: raw.pythonHash,
      checkout: start,
      finalCheckout: end,
      cleanCommit: raw.cleanCommit,
      syntheticDemo: raw.syntheticDemo,
      suites: suites,
      issues: raw.issues.slice().sort()
    };
    var expectedIssues = w08DeriveSummaryIssues(snapshot);
    if (expectedIssues.length !== snapshot.issues.length) return w08Fail('项目级本地检查摘要矛盾标记不一致');
    for (i = 0; i < expectedIssues.length; i += 1) {
      if (expectedIssues[i] !== snapshot.issues[i]) return w08Fail('项目级本地检查摘要矛盾标记不一致');
    }
    return { ok: true, summary: snapshot };
  }

  function w08CanonicalizeSummarySource(input) {
    if (input === null || input === undefined) return { ok: true, summary: null };
    if (w08IsPlainObject(input) && input.snapshotVersion === W08_SUMMARY_SNAPSHOT_VERSION) {
      return w08ValidateSummarySnapshot(input);
    }
    return w08CanonicalizeRawSummary(input);
  }

  function parseW08LocalChecksSummaryText(text) {
    if (typeof text !== 'string') return w08Fail('本地检查摘要输入无效');
    var byteLength = new TextEncoder().encode(text).length;
    if (byteLength > W08_MAX_SUMMARY_BYTES) return w08Fail('本地检查摘要超过 1 MiB 上限');
    var raw;
    try { raw = JSON.parse(text); } catch (error) { return w08Fail('本地检查摘要不是有效 JSON'); }
    return w08CanonicalizeRawSummary(raw);
  }

  function w08AnalyzeLocalChecks(rawSnapshot, rawTarget) {
    var checked = w08CanonicalizeSummarySource(rawSnapshot);
    if (!checked.ok) return checked;
    var summary = checked.summary;
    if (!summary) return w08Fail('缺少项目级本地检查摘要');
    var target = w08NormalizeTargetCommit(rawTarget);
    var suites = [];
    var missingSuites = [];
    var blockers = [];
    var failedSuites = [];
    var contradictions = [];
    for (var i = 0; i < W08_SUITE_NAMES.length; i += 1) {
      var name = W08_SUITE_NAMES[i];
      var entry = summary.suites[name];
      var status = !entry.resultPresent ? 'missing' : (entry.exitCode === 0 ? 'passed' : (entry.exitCode < 0 ? 'failed-signal' : 'failed'));
      var statusLabel = status === 'missing' ? '缺少结果' : (status === 'passed' ? '通过' : (status === 'failed-signal' ? '失败（信号负码 ' + entry.exitCode + '）' : '失败（退出码 ' + entry.exitCode + '）'));
      var fingerprintShort = entry.scriptSha256 ? entry.scriptSha256.slice(0, 12) : null;
      suites.push({
        name: name,
        declared: entry.declared,
        resultPresent: entry.resultPresent,
        exitCode: entry.exitCode,
        exitStatus: status,
        statusLabel: statusLabel,
        scriptSha256: entry.scriptSha256,
        scriptFingerprintShort: fingerprintShort
      });
      if (!entry.declared || !entry.resultPresent) {
        missingSuites.push(name);
        blockers.push({
          code: 'missing-suite-' + name,
          text: (entry.declared ? 'suite 缺少结果：' : '缺少 suite：') + name
        });
      } else if (entry.exitCode !== 0) {
        failedSuites.push(name);
        blockers.push({
          code: 'failed-suite-' + name,
          text: name + ' 未通过（' + (entry.exitCode < 0 ? '信号负码 ' + entry.exitCode : '退出码 ' + entry.exitCode) + '）'
        });
      }
      if (entry.declared && entry.scriptSha256 === null) {
        blockers.push({ code: 'missing-script-sha256-' + name, text: name + ' 缺少脚本 SHA-256 指纹' });
      }
    }
    for (i = 0; i < summary.issues.length; i += 1) {
      var issueCode = summary.issues[i];
      contradictions.push({ code: issueCode, label: W08_SUMMARY_ISSUE_LABELS[issueCode] });
      blockers.push({ code: 'contradiction-' + issueCode, text: W08_SUMMARY_ISSUE_LABELS[issueCode] });
    }
    var headConsistent = summary.checkout.head === summary.finalCheckout.head;
    var dirtyConsistent = summary.checkout.dirty === summary.finalCheckout.dirty;
    var checkoutConsistent = headConsistent && dirtyConsistent;
    var cleanCommitComputed = checkoutConsistent && !summary.checkout.dirty;
    var cleanCommitConsistent = summary.cleanCommit === cleanCommitComputed;
    if (!checkoutConsistent) {
      blockers.push({ code: 'checkout-changed', text: 'checkout 与 final_checkout 不一致（提交或脏树状态变化）' });
    }
    if (summary.checkout.dirty || summary.finalCheckout.dirty) {
      blockers.push({ code: 'dirty-tree', text: '工作树为 dirty，不能作为干净提交证据' });
    }
    if (!summary.cleanCommit || !cleanCommitComputed) {
      blockers.push({ code: 'clean-commit-false', text: 'clean_commit 为 false 或 checkout 非干净一致，不能作为干净提交证据' });
    }
    if (!cleanCommitConsistent && !contradictions.some(function (item) { return item.code === 'clean-commit-inconsistent'; })) {
      blockers.push({ code: 'contradiction-clean-commit-inconsistent', text: W08_SUMMARY_ISSUE_LABELS['clean-commit-inconsistent'] });
    }
    var targetStatus = 'not-provided';
    var targetValue = null;
    var matchStart = false;
    var matchFinal = false;
    var matched = false;
    if (!target.valid) {
      targetStatus = 'invalid';
      blockers.push({ code: 'target-commit-invalid', text: '目标提交 SHA 格式无效（需完整 40 位或 64 位十六进制 Git SHA，不接受短前缀）' });
    } else if (!target.provided) {
      targetStatus = 'not-provided';
      blockers.push({ code: 'target-commit-missing', text: '未提供完整目标提交 SHA，无法确认目标提交精确匹配' });
    } else {
      targetValue = target.value;
      matchStart = summary.checkout.head.toLowerCase() === target.value;
      matchFinal = summary.finalCheckout.head.toLowerCase() === target.value;
      matched = matchStart && matchFinal && checkoutConsistent;
      targetStatus = matched ? 'matched' : 'mismatch';
      if (!matched) {
        blockers.push({ code: 'target-commit-mismatch', text: '目标提交完整 SHA 与 checkout/final_checkout 不精确相等或 checkout 不一致' });
      }
    }
    if (summary.syntheticDemo) {
      blockers.push({ code: 'synthetic-demo-summary', text: '合成演示摘要（非真实本地检查证据），不得视为真实就绪' });
    }
    if (summary.durationMs === null) {
      if (!contradictions.some(function (item) { return item.code === 'time-reversed'; })) {
        blockers.push({ code: 'contradiction-time-reversed', text: W08_SUMMARY_ISSUE_LABELS['time-reversed'] });
      }
    }
    var localEvidenceReady = !summary.syntheticDemo && blockers.length === 0 &&
      missingSuites.length === 0 && failedSuites.length === 0 &&
      checkoutConsistent && !summary.checkout.dirty && !summary.finalCheckout.dirty &&
      summary.cleanCommit === true && cleanCommitConsistent &&
      targetStatus === 'matched' && contradictions.length === 0 &&
      summary.durationMs !== null;
    var analysis = {
      reportType: W08_LOCAL_ANALYSIS_FORMAT,
      formatVersion: W08_LOCAL_ANALYSIS_VERSION,
      deterministic: true,
      sourceSummary: {
        snapshotVersion: summary.snapshotVersion,
        sourceHash: summary.sourceHash,
        startedAt: summary.startedAt,
        finishedAt: summary.finishedAt,
        durationMs: summary.durationMs,
        platformClass: summary.platformClass,
        platformHash: summary.platformHash,
        pythonMajorMinor: summary.pythonMajorMinor,
        pythonHash: summary.pythonHash,
        syntheticDemo: summary.syntheticDemo
      },
      syntheticDemo: summary.syntheticDemo,
      syntheticDemoLabel: summary.syntheticDemo ? '合成演示摘要（非真实本地检查证据）' : null,
      readinessBasis: 'declared-summary-fields-only',
      targetCommit: {
        status: targetStatus,
        provided: target.provided,
        valid: target.valid,
        value: targetValue,
        matchedStart: matchStart,
        matchedFinal: matchFinal,
        matched: matched,
        label: targetStatus === 'matched' ? '目标提交匹配（完整 SHA 精确一致）' : (targetStatus === 'mismatch' ? '目标提交不匹配（完整 SHA 不一致）' : (targetStatus === 'invalid' ? '目标提交格式无效（需完整 Git SHA）' : '未提供完整目标提交'))
      },
      suites: suites,
      missingSuites: missingSuites,
      failedSuites: failedSuites,
      checkout: {
        start: { head: summary.checkout.head, dirty: summary.checkout.dirty },
        final: { head: summary.finalCheckout.head, dirty: summary.finalCheckout.dirty },
        headConsistent: headConsistent,
        dirtyConsistent: dirtyConsistent,
        consistent: checkoutConsistent
      },
      cleanCommit: {
        declared: summary.cleanCommit,
        computed: cleanCommitComputed,
        consistent: cleanCommitConsistent
      },
      contradictions: contradictions,
      blockers: blockers,
      localEvidenceReady: localEvidenceReady,
      localEvidenceReadyLabel: summary.syntheticDemo
        ? '合成演示摘要（非真实本地检查证据），不得视为真实就绪；不授予合并结论'
        : (localEvidenceReady
          ? 'summary.json 声明的四组本地证据完整且通过、完整目标 SHA 精确一致（仅声明完整度，未核验实际日志/签名，不授予合并结论）'
          : '本地证据未齐备或存在阻断项（不授予合并结论）'),
      mergeConclusion: 'not-granted',
      notice: '仅作本地证据分析，基于 summary.json 声明字段完整度（未核验实际日志、签名或运行），不授予合并结论；缺组、非零、脏树、提交不符、矛盾、合成演示或未验证时不得据此宣称通过验收。',
      limitations: [
        '仅分析显式选择的 summary.json 字段，不读取同目录或其他日志，不运行项目检查脚本。',
        '脚本指纹、退出码与 checkout 字段均来自该摘要自身，本工具不重新计算仓库脚本哈希或执行套件。',
        '“本地就绪”仅表示该摘要声明的四组结果、脚本指纹、checkout、时间与完整目标 SHA 满足完整度条件，未独立核验实际日志、产物、签名或真实运行，不授予合并结论。',
        '目标提交 SHA 必须是完整 40 位或 64 位十六进制 Git SHA 并与 checkout.head/final_checkout.head 完全一致；不接受短前缀，也不硬编码特定 SHA。',
        '真实 scripts/local_checks.py 原始 10 字段摘要保持兼容；带 w08_synthetic_demo=true 的合成演示摘要明确标识并禁止视为真实就绪。',
        '平台与 Python 原文仅以哈希/固定分类呈现；不包含账号、路径或自由文本。',
        '项目级检查摘要与 W07 分线轮次相互独立，不自动建立任何轮次关联。'
      ]
    };
    return { ok: true, analysis: analysis };
  }

  function w08RenderLocalChecksMarkdown(analysis) {
    var lines = [];
    lines.push('# W08 项目级本地检查分析');
    lines.push('');
    lines.push('- 报告格式：`' + W08_LOCAL_ANALYSIS_FORMAT + '` / 版本 `' + W08_LOCAL_ANALYSIS_VERSION + '`（确定性离线生成）');
    lines.push('- 声明：' + analysis.notice);
    lines.push('- 摘要性质：' + (analysis.syntheticDemo ? '合成演示摘要（非真实本地检查证据）' : '真实形状的本地检查摘要声明'));
    lines.push('- 本地证据齐备/就绪声明（非合并结论）：' + (analysis.localEvidenceReady ? '是' : '否') + '（' + analysis.localEvidenceReadyLabel + '）');
    lines.push('- 就绪语义：仅表达 summary.json 声明字段的完整度（未核验实际日志、签名或运行），不授予合并结论。');
    lines.push('- 目标提交核对：' + analysis.targetCommit.label +
      (analysis.targetCommit.value ? '（`' + analysis.targetCommit.value + '`）' : '') +
      '；start=' + (analysis.targetCommit.matchedStart ? '精确匹配' : '未匹配') +
      '，final=' + (analysis.targetCommit.matchedFinal ? '精确匹配' : '未匹配'));
    lines.push('- 时间窗口：`' + analysis.sourceSummary.startedAt + '` → `' + analysis.sourceSummary.finishedAt + '`' +
      (analysis.sourceSummary.durationMs === null ? '（时长无效/倒置）' : '（' + formatNumber(analysis.sourceSummary.durationMs, 3) + ' ms）'));
    lines.push('- 平台类别：`' + analysis.sourceSummary.platformClass + '`（sha256 `' + analysis.sourceSummary.platformHash + '`）；Python：`' + analysis.sourceSummary.pythonMajorMinor + '`（sha256 `' + analysis.sourceSummary.pythonHash + '`）；来源摘要指纹：`' + analysis.sourceSummary.sourceHash + '`');
    lines.push('- checkout 一致性：' + (analysis.checkout.consistent ? '一致' : '不一致') +
      '；head 一致=' + (analysis.checkout.headConsistent ? '是' : '否') +
      '，dirty 一致=' + (analysis.checkout.dirtyConsistent ? '是' : '否'));
    lines.push('- checkout：start `' + analysis.checkout.start.head + '`（' + (analysis.checkout.start.dirty ? 'dirty' : 'clean') + '）；final `' + analysis.checkout.final.head + '`（' + (analysis.checkout.final.dirty ? 'dirty' : 'clean') + '）');
    lines.push('- clean_commit：声明=' + (analysis.cleanCommit.declared ? 'true' : 'false') +
      '；计算=' + (analysis.cleanCommit.computed ? 'true' : 'false') +
      '；一致=' + (analysis.cleanCommit.consistent ? '是' : '否'));
    lines.push('');
    lines.push('## 四组 suites');
    lines.push('');
    lines.push('| suite | 已声明 | 有结果 | 退出状态 | 退出码 | 脚本 SHA-256 指纹 |');
    lines.push('| --- | --- | --- | --- | --- | --- |');
    analysis.suites.forEach(function (suite) {
      lines.push('| ' + suite.name + ' | ' + (suite.declared ? '是' : '否') + ' | ' + (suite.resultPresent ? '是' : '否') +
        ' | ' + suite.statusLabel + ' | ' + (suite.exitCode === null ? '—' : String(suite.exitCode)) +
        ' | ' + (suite.scriptSha256 ? '`' + suite.scriptSha256 + '`' : '缺失') + ' |');
    });
    lines.push('');
    lines.push('## 阻断项与矛盾');
    lines.push('');
    if (analysis.blockers.length === 0) {
      lines.push('- 未发现阻断项；本结果仍仅作本地证据分析，不授予合并结论。');
    } else {
      analysis.blockers.forEach(function (item) {
        lines.push('- [' + item.code + '] ' + item.text);
      });
    }
    lines.push('');
    lines.push('## 边界说明');
    analysis.limitations.forEach(function (item) { lines.push('- ' + item); });
    lines.push('');
    lines.push('---');
    lines.push('本分析由离线本地规则生成，不授予合并结论，不读取 summary 同目录内容。');
    return lines.join('\n') + '\n';
  }

  function w08ResourceConditionKey(resource) {
    if (!resource || !resource.available) return 'unavailable';
    return [resource.scope, resource.method, resource.rssUnit, resource.cpuBasis, String(resource.logicalCpus)].join('|');
  }

  function w08ReceiptToRound(receipt) {
    var text;
    try { text = JSON.stringify(receipt); } catch (error) { return w08Fail('W07 回执无法序列化'); }
    if (typeof text !== 'string' || new TextEncoder().encode(text).length > MAX_FILE_BYTES) {
      return w08Fail('W07 回执超过单份输入上限');
    }
    var parsed = parseW07ReceiptText(text);
    if (!parsed.ok) {
      // 核心 parseW07ReceiptText 的输出会为任务附加派生字段 sourceLine；重新输入时仅移除该派生字段，
      // 其余未知键/非法内容仍由 W07 校验器严格拒绝。
      try {
        var cleaned = JSON.parse(text);
        if (cleaned && Array.isArray(cleaned.tasks)) {
          cleaned.tasks.forEach(function (task) {
            if (task && typeof task === 'object' && !Array.isArray(task) && Object.prototype.hasOwnProperty.call(task, 'sourceLine')) {
              delete task.sourceLine;
            }
          });
          parsed = parseW07ReceiptText(JSON.stringify(cleaned));
        }
      } catch (error) { /* 保持原始解析失败 */ }
    }
    if (!parsed.ok) return w08Fail('W07 回执校验未通过，无法加入 W08 档案');
    var validated = parsed.receipt;
    var w07 = validated.meta.w07;
    var lineSnaps = [];
    for (var li = 0; li < w07.lines.length; li += 1) {
      var line = w07.lines[li];
      var targetIdHash = w08Sha256('target-id\u0000' + line.targetId);
      var profileHash = line.profile ? w08Sha256('profile\u0000' + line.profile) : null;
      var targetKey = w08TargetKey(line.line, line.targetId, line.profile, line.targetKind);
      var attribution = 'unavailable';
      if (line.sourceType === 'synthetic') attribution = 'synthetic-protocol';
      else if (line.sourceType === 'redacted-local') {
        var spec = W07_BUILTIN_SPECS[line.line];
        attribution = (spec && line.targetId === spec.targetId && line.profile === spec.profile && line.targetKind === spec.targetKind)
          ? 'built-in-adapter' : 'external-protocol';
      }
      var task = null;
      for (var ti = 0; ti < validated.tasks.length; ti += 1) {
        if (validated.tasks[ti].id === line.targetId) { task = validated.tasks[ti]; break; }
      }
      var tests = [];
      var seenTest = Object.create(null);
      if (task) {
        for (var tj = 0; tj < task.tests.length && tests.length < W08_MAX_TESTS_PER_LINE; tj += 1) {
          var rawTest = task.tests[tj];
          var testKey = w08StableTestKey(line.line, rawTest.id);
          if (seenTest[testKey]) continue;
          seenTest[testKey] = true;
          var tStatus = ['passed', 'failed', 'skipped', 'running'].includes(rawTest.status) ? rawTest.status : 'running';
          var failureRef = null;
          var logRef = null;
          for (var fi = 0; fi < task.failures.length; fi += 1) {
            if (task.failures[fi].testId === rawTest.id) {
              failureRef = w08FailureRef(line.line, rawTest.id, task.failures[fi].id);
              if (task.failures[fi].logId) logRef = w08LogRef(line.line, task.failures[fi].logId);
              break;
            }
          }
          tests.push({
            testKey: testKey,
            testAlias: w08TestAlias(line.line, testKey),
            status: tStatus,
            durationMs: Math.max(0, Number(rawTest.durationMs) || 0),
            failureRef: tStatus === 'failed' ? failureRef : null,
            logRef: tStatus === 'failed' ? logRef : null
          });
        }
      }
      tests.sort(function (a, b) { return a.testKey < b.testKey ? -1 : (a.testKey > b.testKey ? 1 : 0); });
      var counts = { total: tests.length, passed: 0, failed: 0, skipped: 0 };
      tests.forEach(function (item) {
        if (item.status === 'passed') counts.passed += 1;
        else if (item.status === 'failed') counts.failed += 1;
        else if (item.status === 'skipped') counts.skipped += 1;
      });
      var resource;
      if (line.resource && line.resource.available && line.resource.summary) {
        resource = {
          available: true,
          scope: line.resource.scope,
          method: line.resource.method,
          rssUnit: line.resource.rssUnit,
          cpuBasis: line.resource.cpuBasis,
          logicalCpus: line.resource.logicalCpus,
          summary: {
            cpuAvgPct: line.resource.summary.cpuAvgPct,
            memoryPeakMB: line.resource.summary.memoryPeakMB,
            cpuTimeMs: line.resource.summary.cpuTimeMs
          },
          reasonCode: null
        };
      } else {
        resource = {
          available: false, scope: null, method: null, rssUnit: null,
          cpuBasis: null, logicalCpus: null, summary: null, reasonCode: 'unavailable'
        };
      }
      var gapSeen = Object.create(null);
      var gaps = [];
      (line.gaps || []).forEach(function (gap) {
        var code = w08HasOwn(W07_GAP_LABELS, gap && gap.code) ? gap.code : 'other-gap';
        if (!gapSeen[code]) { gapSeen[code] = true; gaps.push(code); }
      });
      gaps.sort();
      var adapterVersion = line.version.adapterVersion;
      lineSnaps.push({
        line: line.line,
        sourceType: line.sourceType,
        attribution: attribution,
        targetKey: targetKey,
        targetAlias: w08TargetAlias(line.line, targetKey),
        targetIdHash: targetIdHash,
        profileHash: profileHash,
        targetKind: line.targetKind,
        adapterVersionClass: adapterVersion === '1.0' ? '1.0' : 'custom',
        adapterVersionHash: w08Sha256('adapter-version\u0000' + adapterVersion),
        targetVersionHash: w08Sha256('target-version\u0000' + line.version.targetVersion),
        targetHash: line.version.targetHash || null,
        status: line.status,
        cause: line.cause,
        exitCode: line.exitCode,
        startedAt: line.startedAt,
        endedAt: line.endedAt,
        durationMs: line.durationMs,
        counts: counts,
        resource: resource,
        gaps: gaps,
        tests: tests
      });
    }
    lineSnaps.sort(function (a, b) { return W07_LINES.indexOf(a.line) - W07_LINES.indexOf(b.line); });
    return {
      ok: true,
      round: {
        roundKey: w08Sha256('round\u0000' + w07.roundId),
        generatedAt: validated.meta.generatedAt,
        sourceType: validated.meta.source,
        kind: w07.kind,
        sourceHash: w08Sha256('receipt\u0000' + canonicalStringify(validated)),
        lines: lineSnaps
      }
    };
  }

  function w08ValidateResource(raw) {
    if (!w08SameKeys(raw, ['available', 'scope', 'method', 'rssUnit', 'cpuBasis', 'logicalCpus', 'summary', 'reasonCode'])) return null;
    if (raw.available === true) {
      if (!['target-command-process-tree', 'synthetic'].includes(raw.scope) ||
          !['w07-target-rusage-summary', 'synthetic'].includes(raw.method) ||
          raw.rssUnit !== 'MB' || raw.cpuBasis !== 'logical-cpu-capacity-share' ||
          !Number.isInteger(raw.logicalCpus) || raw.logicalCpus < 1 || raw.logicalCpus > 1024 ||
          raw.reasonCode !== null ||
          !w08SameKeys(raw.summary, ['cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs'])) return null;
      var s = raw.summary;
      if (typeof s.cpuAvgPct !== 'number' || !Number.isFinite(s.cpuAvgPct) || s.cpuAvgPct < 0 || s.cpuAvgPct > 100 ||
          typeof s.memoryPeakMB !== 'number' || !Number.isFinite(s.memoryPeakMB) || s.memoryPeakMB < 0 || s.memoryPeakMB > 65536 ||
          typeof s.cpuTimeMs !== 'number' || !Number.isFinite(s.cpuTimeMs) || s.cpuTimeMs < 0 || s.cpuTimeMs > 3600000) return null;
      return {
        available: true, scope: raw.scope, method: raw.method, rssUnit: raw.rssUnit,
        cpuBasis: raw.cpuBasis, logicalCpus: raw.logicalCpus,
        summary: { cpuAvgPct: s.cpuAvgPct, memoryPeakMB: s.memoryPeakMB, cpuTimeMs: s.cpuTimeMs },
        reasonCode: null
      };
    }
    if (raw.available === false && raw.scope === null && raw.method === null && raw.rssUnit === null &&
        raw.cpuBasis === null && raw.logicalCpus === null && raw.summary === null && raw.reasonCode === 'unavailable') {
      return {
        available: false, scope: null, method: null, rssUnit: null,
        cpuBasis: null, logicalCpus: null, summary: null, reasonCode: 'unavailable'
      };
    }
    return null;
  }

  function w08ValidateArchiveLine(raw) {
    if (!w08SameKeys(raw, ['line', 'sourceType', 'attribution', 'targetKey', 'targetAlias', 'targetIdHash',
      'profileHash', 'targetKind', 'adapterVersionClass', 'adapterVersionHash', 'targetVersionHash', 'targetHash',
      'status', 'cause', 'exitCode', 'startedAt', 'endedAt', 'durationMs', 'counts', 'resource', 'gaps', 'tests'])) return null;
    if (!W07_LINES.includes(raw.line)) return null;
    if (!w08IsHash64(raw.targetKey) || raw.targetAlias !== w08TargetAlias(raw.line, raw.targetKey) ||
        !w08IsHash64(raw.targetIdHash) || !(raw.profileHash === null || w08IsHash64(raw.profileHash)) ||
        !['existing-suite', 'w-side-asset-check', 'protocol-synthetic', 'unavailable'].includes(raw.targetKind)) return null;
    if (!['redacted-local', 'synthetic', 'unavailable'].includes(raw.sourceType) ||
        !['built-in-adapter', 'external-protocol', 'synthetic-protocol', 'unavailable'].includes(raw.attribution)) return null;
    if (!['1.0', 'custom'].includes(raw.adapterVersionClass) ||
        !w08IsHash64(raw.adapterVersionHash) || !w08IsHash64(raw.targetVersionHash) ||
        !(raw.targetHash === null || w08IsHash64(raw.targetHash))) return null;
    if (!W07_STATUSES.includes(raw.status) || !w08HasOwn(W07_CAUSE_LABELS, raw.cause)) return null;
    if (!(raw.exitCode === null || (Number.isInteger(raw.exitCode) && raw.exitCode >= 0 && raw.exitCode <= 255))) return null;
    if (!w08IsIsoTimestamp(raw.startedAt) || !w08IsIsoTimestamp(raw.endedAt)) return null;
    if (typeof raw.durationMs !== 'number' || !Number.isFinite(raw.durationMs) || raw.durationMs < 0 || raw.durationMs > 3600000) return null;
    if (!w08SameKeys(raw.counts, ['total', 'passed', 'failed', 'skipped'])) return null;
    var counts = raw.counts;
    if (!['total', 'passed', 'failed', 'skipped'].every(function (key) {
      return Number.isInteger(counts[key]) && counts[key] >= 0 && counts[key] <= 10000;
    })) return null;
    var resource = w08ValidateResource(raw.resource);
    if (!resource) return null;
    if (!Array.isArray(raw.gaps) || raw.gaps.length > 16) return null;
    var gapSeen = Object.create(null);
    for (var i = 0; i < raw.gaps.length; i += 1) {
      if (typeof raw.gaps[i] !== 'string' || !W08_ARCHIVE_GAP_CODES[raw.gaps[i]] || gapSeen[raw.gaps[i]]) return null;
      gapSeen[raw.gaps[i]] = true;
    }
    var gaps = raw.gaps.slice().sort();
    if (!Array.isArray(raw.tests) || raw.tests.length > W08_MAX_TESTS_PER_LINE) return null;
    var tests = [];
    var seenTest = Object.create(null);
    var testCounts = { total: raw.tests.length, passed: 0, failed: 0, skipped: 0, running: 0 };
    var previousKey = null;
    for (i = 0; i < raw.tests.length; i += 1) {
      var test = raw.tests[i];
      if (!w08SameKeys(test, ['testKey', 'testAlias', 'status', 'durationMs', 'failureRef', 'logRef'])) return null;
      if (!w08IsHash64(test.testKey) || test.testAlias !== w08TestAlias(raw.line, test.testKey) ||
          seenTest[test.testKey] || !['passed', 'failed', 'skipped', 'running'].includes(test.status)) return null;
      if (previousKey !== null && test.testKey < previousKey) return null;
      previousKey = test.testKey;
      if (typeof test.durationMs !== 'number' || !Number.isFinite(test.durationMs) || test.durationMs < 0 || test.durationMs > 3600000) return null;
      if (!(test.failureRef === null || (typeof test.failureRef === 'string' && /^失败-[0-9A-F]{8}$/.test(test.failureRef)))) return null;
      if (!(test.logRef === null || (typeof test.logRef === 'string' && /^日志-[0-9A-F]{8}$/.test(test.logRef)))) return null;
      if (test.failureRef !== null && test.status !== 'failed') return null;
      if (test.logRef !== null && test.status !== 'failed') return null;
      seenTest[test.testKey] = true;
      testCounts[test.status] += 1;
      tests.push({
        testKey: test.testKey, testAlias: test.testAlias, status: test.status,
        durationMs: test.durationMs, failureRef: test.failureRef, logRef: test.logRef
      });
    }
    if (counts.total !== raw.tests.length || counts.passed !== testCounts.passed ||
        counts.failed !== testCounts.failed || counts.skipped !== testCounts.skipped) return null;
    if (raw.sourceType === 'unavailable') {
      if (raw.attribution !== 'unavailable' || raw.targetKind !== 'unavailable' ||
          raw.status !== 'not-run' || raw.cause === 'timeout' || raw.cause === 'interrupted' ||
          raw.exitCode !== null || counts.total !== 0 || raw.tests.length !== 0 ||
          raw.profileHash !== null || raw.targetHash !== null || resource.available !== false) return null;
    } else if (raw.sourceType === 'synthetic') {
      if (raw.attribution !== 'synthetic-protocol' || raw.targetKind !== 'protocol-synthetic' ||
          raw.status === 'not-run' || raw.profileHash !== null || raw.targetHash !== null) return null;
    } else {
      if (!['built-in-adapter', 'external-protocol'].includes(raw.attribution) ||
          !['existing-suite', 'w-side-asset-check'].includes(raw.targetKind) ||
          raw.status === 'not-run' || raw.targetHash === null) return null;
      if ((raw.status === 'passed' || raw.status === 'skipped' || raw.status === 'no-tests') && raw.exitCode !== 0) return null;
      if (raw.status === 'failed' && (raw.exitCode === null || raw.exitCode === 0)) return null;
      if (raw.status === 'incomplete' && (raw.cause === 'timeout' || raw.cause === 'interrupted') && raw.exitCode !== null) return null;
      if (raw.status === 'incomplete' && raw.cause === 'exit-abnormal' && (raw.exitCode === null || raw.exitCode === 0)) return null;
      if (raw.status === 'passed' && (counts.total === 0 || counts.failed > 0)) return null;
      if (raw.status === 'failed' && counts.failed === 0) return null;
      if (raw.status === 'skipped' && (counts.total === 0 || counts.failed > 0 || counts.passed > 0)) return null;
      if (raw.status === 'no-tests' && counts.total !== 0) return null;
    }
    return {
      line: raw.line, sourceType: raw.sourceType, attribution: raw.attribution,
      targetKey: raw.targetKey, targetAlias: raw.targetAlias, targetIdHash: raw.targetIdHash,
      profileHash: raw.profileHash, targetKind: raw.targetKind,
      adapterVersionClass: raw.adapterVersionClass, adapterVersionHash: raw.adapterVersionHash,
      targetVersionHash: raw.targetVersionHash, targetHash: raw.targetHash,
      status: raw.status, cause: raw.cause, exitCode: raw.exitCode,
      startedAt: raw.startedAt, endedAt: raw.endedAt, durationMs: raw.durationMs,
      counts: { total: counts.total, passed: counts.passed, failed: counts.failed, skipped: counts.skipped },
      resource: resource, gaps: gaps, tests: tests
    };
  }

  function w08ValidateArchive(raw) {
    if (!w08SameKeys(raw, ['format', 'formatVersion', 'generatedAt', 'rules', 'rounds', 'projectSummary', 'targetCommit'])) {
      return w08Fail('W08 档案结构无效（拒绝未知键或缺失字段）');
    }
    if (raw.format !== W08_ARCHIVE_FORMAT || raw.formatVersion !== W08_ARCHIVE_VERSION) {
      return w08Fail('W08 档案格式或版本不受支持');
    }
    if (!w08IsIsoTimestamp(raw.generatedAt) || !w08RulesMatch(raw.rules)) {
      return w08Fail('W08 档案时间或判定规则无效');
    }
    if (raw.targetCommit !== null &&
        (typeof raw.targetCommit !== 'string' || !/^[0-9a-f]{40}(?:[0-9a-f]{24})?$/.test(raw.targetCommit))) {
      return w08Fail('W08 档案目标提交 SHA 无效（需完整 40 位或 64 位 Git SHA）');
    }
    if (!Array.isArray(raw.rounds) || raw.rounds.length > W08_MAX_ROUNDS) {
      return w08Fail('W08 档案轮次数量超限或结构无效');
    }
    var rounds = [];
    var seenRound = Object.create(null);
    var sourceType = null;
    var maxGeneratedMs = null;
    for (var i = 0; i < raw.rounds.length; i += 1) {
      var round = raw.rounds[i];
      if (!w08SameKeys(round, ['roundKey', 'generatedAt', 'sourceType', 'kind', 'sourceHash', 'lines'])) {
        return w08Fail('W08 档案轮次结构无效');
      }
      if (!w08IsHash64(round.roundKey) || seenRound[round.roundKey] ||
          !w08IsIsoTimestamp(round.generatedAt) || !w08IsHash64(round.sourceHash)) {
        return w08Fail('W08 档案轮次身份或哈希无效');
      }
      if (!['redacted-local', 'synthetic'].includes(round.sourceType) ||
          (round.sourceType === 'synthetic' && round.kind !== 'synthetic-protocol') ||
          (round.sourceType === 'redacted-local' && round.kind !== 'unified-real')) {
        return w08Fail('W08 档案轮次来源与 kind 不一致');
      }
      if (sourceType !== null && sourceType !== round.sourceType) {
        return w08Fail('W08 档案禁止混入合成与实测轮次');
      }
      sourceType = round.sourceType;
      seenRound[round.roundKey] = true;
      if (!Array.isArray(round.lines) || round.lines.length < 1 || round.lines.length > W07_LINES.length) {
        return w08Fail('W08 档案轮次线别数量无效');
      }
      var lines = [];
      var seenLine = Object.create(null);
      var lastLineIndex = -1;
      for (var li = 0; li < round.lines.length; li += 1) {
        var line = w08ValidateArchiveLine(round.lines[li]);
        if (!line || seenLine[line.line] || W07_LINES.indexOf(line.line) <= lastLineIndex) {
          return w08Fail('W08 档案线别记录无效或顺序/内容不一致');
        }
        if (round.sourceType === 'synthetic' && line.sourceType !== 'synthetic' && line.sourceType !== 'unavailable') {
          return w08Fail('W08 合成轮次线别来源不一致');
        }
        if (round.sourceType === 'redacted-local' && line.sourceType === 'synthetic') {
          return w08Fail('W08 实测轮次禁止包含合成线别');
        }
        seenLine[line.line] = true;
        lastLineIndex = W07_LINES.indexOf(line.line);
        lines.push(line);
      }
      var generatedMs = Date.parse(round.generatedAt);
      if (maxGeneratedMs === null || generatedMs > maxGeneratedMs) maxGeneratedMs = generatedMs;
      rounds.push({
        roundKey: round.roundKey, generatedAt: round.generatedAt, sourceType: round.sourceType,
        kind: round.kind, sourceHash: round.sourceHash, lines: lines
      });
    }
    var expectedGeneratedAt = rounds.length === 0 ? W08_EMPTY_ARCHIVE_TIME : new Date(maxGeneratedMs).toISOString();
    if (raw.generatedAt !== expectedGeneratedAt) return w08Fail('W08 档案生成时间与轮次不一致');
    rounds.sort(function (a, b) {
      var diff = Date.parse(a.generatedAt) - Date.parse(b.generatedAt);
      if (diff !== 0) return diff;
      return a.roundKey < b.roundKey ? -1 : (a.roundKey > b.roundKey ? 1 : 0);
    });
    var summaryCheck = w08CanonicalizeSummarySource(raw.projectSummary);
    if (!summaryCheck.ok) return summaryCheck;
    var projectSummary = summaryCheck.summary;
    var targetCheck = w08NormalizeTargetCommit(raw.targetCommit);
    if (!targetCheck.valid || (raw.targetCommit !== null && targetCheck.value !== raw.targetCommit)) {
      return w08Fail('W08 档案目标提交 SHA 无效');
    }
    var archive = {
      format: W08_ARCHIVE_FORMAT,
      formatVersion: W08_ARCHIVE_VERSION,
      generatedAt: expectedGeneratedAt,
      rules: w08CloneRules(),
      rounds: rounds,
      projectSummary: projectSummary,
      targetCommit: raw.targetCommit
    };
    return { ok: true, archive: archive };
  }

  function parseW08ArchiveText(text) {
    if (typeof text !== 'string') return w08Fail('W08 档案输入无效');
    if (new TextEncoder().encode(text).length > W08_MAX_ARCHIVE_BYTES) {
      return w08Fail('W08 档案超过 4 MiB 上限');
    }
    var raw;
    try { raw = JSON.parse(text); } catch (error) { return w08Fail('W08 档案不是有效 JSON'); }
    return w08ValidateArchive(raw);
  }

  function w08SerializeArchive(archive) {
    var checked = w08ValidateArchive(archive);
    if (!checked.ok) return null;
    return JSON.stringify(checked.archive, null, 2) + '\n';
  }

  function w08ArchiveFingerprint(archive) {
    var checked = w08ValidateArchive(archive);
    if (!checked.ok) return null;
    return w08Sha256(canonicalStringify(checked.archive));
  }

  function w08MergeArchive(existing, receipts, rawOptions) {
    var options = w08IsPlainObject(rawOptions) ? rawOptions : {};
    var baseRounds = [];
    var baseSummary = null;
    var baseTarget = null;
    if (existing !== null && existing !== undefined) {
      var existingChecked = w08ValidateArchive(existing);
      if (!existingChecked.ok) return existingChecked;
      baseRounds = existingChecked.archive.rounds.slice();
      baseSummary = existingChecked.archive.projectSummary;
      baseTarget = existingChecked.archive.targetCommit;
    }
    if (!Array.isArray(receipts)) return w08Fail('W08 待追加 W07 回执必须为数组');
    if (baseRounds.length + receipts.length > W08_MAX_ROUNDS) return w08Fail('W08 档案轮次超过上限（最多 24 轮）');
    var seenRound = Object.create(null);
    baseRounds.forEach(function (round) { seenRound[round.roundKey] = true; });
    var sourceType = baseRounds.length ? baseRounds[0].sourceType : null;
    var additions = [];
    for (var i = 0; i < receipts.length; i += 1) {
      var converted = w08ReceiptToRound(receipts[i]);
      if (!converted.ok) return converted;
      var round = converted.round;
      if (seenRound[round.roundKey]) return w08Fail('W08 档案拒绝重复轮次');
      if (sourceType !== null && sourceType !== round.sourceType) {
        return w08Fail('W08 档案禁止混入合成与实测轮次');
      }
      sourceType = round.sourceType;
      seenRound[round.roundKey] = true;
      additions.push(round);
    }
    var summaryInput = w08HasOwn(options, 'projectSummary') ? options.projectSummary : baseSummary;
    var summaryChecked = w08CanonicalizeSummarySource(summaryInput);
    if (!summaryChecked.ok) return summaryChecked;
    var targetInput = w08HasOwn(options, 'targetCommit') ? options.targetCommit : baseTarget;
    var targetChecked = w08NormalizeTargetCommit(targetInput);
    if (!targetChecked.valid) return w08Fail('目标提交 SHA 格式无效（需完整 40 位或 64 位十六进制 Git SHA，不接受短前缀）');
    var rounds = baseRounds.concat(additions);
    rounds.sort(function (a, b) {
      var diff = Date.parse(a.generatedAt) - Date.parse(b.generatedAt);
      if (diff !== 0) return diff;
      return a.roundKey < b.roundKey ? -1 : (a.roundKey > b.roundKey ? 1 : 0);
    });
    var generatedAt = rounds.length === 0 ? W08_EMPTY_ARCHIVE_TIME
      : new Date(Math.max.apply(null, rounds.map(function (item) { return Date.parse(item.generatedAt); }))).toISOString();
    var archive = {
      format: W08_ARCHIVE_FORMAT,
      formatVersion: W08_ARCHIVE_VERSION,
      generatedAt: generatedAt,
      rules: w08CloneRules(),
      rounds: rounds,
      projectSummary: summaryChecked.summary,
      targetCommit: targetChecked.value
    };
    return w08ValidateArchive(archive);
  }

  function w08BuildArchive(input) {
    if (!w08IsPlainObject(input)) return w08Fail('W08 档案构建参数无效');
    var allowed = ['rounds', 'projectSummary', 'targetCommit'];
    var keys = Object.keys(input);
    for (var i = 0; i < keys.length; i += 1) {
      if (!allowed.includes(keys[i])) return w08Fail('W08 档案构建参数包含未知键');
    }
    if (!Array.isArray(input.rounds)) return w08Fail('W08 档案缺少 rounds 数组');
    var options = {};
    if (w08HasOwn(input, 'projectSummary')) options.projectSummary = input.projectSummary;
    if (w08HasOwn(input, 'targetCommit')) options.targetCommit = input.targetCommit;
    return w08MergeArchive(null, input.rounds, options);
  }

  function w08LineLabel(line) {
    return line === 'W' ? 'W 工作台观测层' : line + ' 线';
  }

  function w08ReasonText(codes) {
    var labels = [];
    codes.forEach(function (code) {
      var label = W08_REASON_LABELS[code] || '其他原因';
      if (!labels.includes(label)) labels.push(label);
    });
    return labels.join('；');
  }

  function w08ActionFor(category, demo, reasonCodes) {
    if (demo) return '合成演示：仅验证判定规则，不代表真实故障、恢复或退化结论';
    var codes = Array.isArray(reasonCodes) ? reasonCodes : [];
    var map = {
      new_failure: '在 W07/W01 定位新增失败测试并修复后追加新轮次复验',
      persistent_failure: '连续失败未恢复：核对根因并追加完整轮次复验',
      recurrence: '当前再次失败（历史曾通过）：核对回归改动与修复稳定性，追加轮次复验',
      current_failure: '当前失败但为单轮失败或历史不完整：先核对当前失败并追加完整轮次复验，不宣称新增回归或连续失败',
      recovered: codes.includes('historical-recurrence')
        ? '当前已恢复（历史风险）：历史有复发记录，不代表当前仍失败；建议追加完整轮次确认稳定'
        : '当前已恢复（历史风险）：不代表当前仍失败；建议追加一轮确认稳定',
      persistent_slowdown: codes.includes('post-recovery-slowdown')
        ? '当前持续变慢（早期恢复不能掩盖）：核对近期性能退化并复验耗时'
        : '当前持续变慢：核对性能退化并复验近期耗时',
      new_slowdown: codes.includes('post-recovery-slowdown')
        ? '当前新增变慢（早期恢复后出现）：确认是否持续并追加轮次复验'
        : '当前新增变慢：确认是否持续并追加轮次复验',
      coverage_missing: '补齐缺失或未运行的线别覆盖，追加完整轮次复验',
      unverified: '缺少可比观测/历史不完整：追加完整轮次复验',
      review_needed: '条件不兼容或待复核：核对目标、版本、来源归属与资源采样口径，不跨间隙推断回归',
      stable: '保持观察'
    };
    return map[category] || '核对证据';
  }

  function w08NatureFor(category) {
    if (['new_failure', 'persistent_failure', 'recurrence', 'current_failure', 'new_slowdown', 'persistent_slowdown'].includes(category)) {
      return { code: 'current-problem', label: '当前问题' };
    }
    if (category === 'recovered') return { code: 'historical-risk', label: '历史风险' };
    if (category === 'review_needed') return { code: 'review-needed', label: '待复核' };
    return { code: 'evidence-gap', label: '证据缺口' };
  }

  function w08CurrentStateLabel(state) {
    return W08_CURRENT_STATE_LABELS[state] || (state ? '当前状态：' + (W08_STATE_LABELS[state] || '未观测') : '当前未观测');
  }

  function w08CreateFinding(opts) {
    var reasons = [];
    (opts.reasonCodes || []).forEach(function (code) {
      if (!reasons.includes(code)) reasons.push(code);
    });
    var categoryLabel = W08_CATEGORY_LABELS[opts.category];
    var lineLabel = w08LineLabel(opts.line);
    var nature = w08NatureFor(opts.category);
    var currentState = opts.currentState || null;
    var currentStateLabel = w08CurrentStateLabel(currentState);
    var summaryText = nature.label + ' · ' + categoryLabel + '：' + lineLabel + ' / ' + (opts.testAlias || '整线') +
      '（' + currentStateLabel + '；' + w08ReasonText(reasons) + '）';
    if (opts.demo) summaryText = '合成演示（非实测） · ' + summaryText;
    var priority = opts.demo ? 'DEMO' : (W08_PRIORITY_BY_CATEGORY[opts.category] || 'P2');
    return {
      id: '',
      category: opts.category,
      categoryLabel: categoryLabel,
      priority: priority,
      priorityLabel: W08_PRIORITY_LABELS[priority],
      severity: opts.demo ? 'demo' : (priority === 'P0' ? 'error' : (priority === 'P1' ? 'warning' : 'info')),
      nature: nature.code,
      natureLabel: nature.label,
      currentProblem: nature.code === 'current-problem',
      historicalRisk: nature.code === 'historical-risk',
      evidenceGap: nature.code === 'evidence-gap' || nature.code === 'review-needed',
      currentState: currentState,
      currentStateLabel: currentStateLabel,
      historicalTags: Array.isArray(opts.historicalTags) ? opts.historicalTags.slice() : [],
      line: opts.line,
      lineLabel: lineLabel,
      primary: W07_PRIMARY_LINES.includes(opts.line),
      targetAlias: opts.targetAlias || null,
      testAlias: opts.testAlias || null,
      roundAlias: opts.roundAlias || null,
      reasonCodes: reasons,
      reasonText: w08ReasonText(reasons),
      summary: summaryText,
      timeline: opts.timeline || [],
      evidenceRefs: opts.evidenceRefs || [],
      demo: !!opts.demo,
      excludedFromReal: !!opts.demo,
      verificationNeeded: true,
      nextStep: w08ActionFor(opts.category, !!opts.demo, reasons)
    };
  }

  function w08BuildTimeline(stateEntries, line) {
    var timeline = [];
    var refs = [];
    stateEntries.forEach(function (entry) {
      var lineSnap = entry.lineSnap || null;
      var test = entry.test || null;
      timeline.push({
        roundAlias: entry.rv.alias,
        state: entry.state,
        stateLabel: W08_STATE_LABELS[entry.state] || '无效状态',
        status: test ? test.status : null,
        durationMs: (entry.state === 'passed' || entry.state === 'failed') && test ? test.durationMs : null,
        failureRef: test ? test.failureRef : null,
        logRef: test ? test.logRef : null
      });
      refs.push({
        roundAlias: entry.rv.alias,
        line: line,
        targetAlias: lineSnap ? lineSnap.targetAlias : null,
        testAlias: test ? test.testAlias : null,
        sourceHash: entry.rv.round.sourceHash,
        status: test ? test.status : (lineSnap ? lineSnap.status : null),
        failureRef: test ? test.failureRef : null,
        logRef: test ? test.logRef : null
      });
    });
    return { timeline: timeline, evidenceRefs: refs };
  }

  function w08RoundTestState(lineSnap, testKey) {
    if (!lineSnap) return { state: 'missing-line', test: null };
    if (lineSnap.sourceType === 'unavailable' || lineSnap.status === 'not-run') return { state: 'line-unavailable', test: null };
    if (lineSnap.status === 'incomplete') return { state: 'line-incomplete', test: null };
    if (lineSnap.status === 'skipped') return { state: 'line-skipped', test: null };
    if (lineSnap.status === 'no-tests') return { state: 'line-no-tests', test: null };
    if (lineSnap.status !== 'passed' && lineSnap.status !== 'failed') return { state: 'invalid', test: null };
    var test = null;
    for (var i = 0; i < lineSnap.tests.length; i += 1) {
      if (lineSnap.tests[i].testKey === testKey) { test = lineSnap.tests[i]; break; }
    }
    if (!test) return { state: 'missing-test', test: null };
    if (test.status === 'passed' || test.status === 'failed') return { state: test.status, test: test };
    if (test.status === 'skipped') return { state: 'skipped', test: test };
    return { state: 'invalid', test: test };
  }

  function w08EvaluateSlowdown(stateEntries, startIndex, rules) {
    var transitions = [];
    for (var ti = startIndex + 1; ti < stateEntries.length; ti += 1) {
      var prevEntry = stateEntries[ti - 1];
      var currEntry = stateEntries[ti];
      if (!prevEntry || !currEntry || prevEntry.state !== 'passed' || currEntry.state !== 'passed') {
        return { valid: false, category: null, transitions: [] };
      }
      var prevTest = prevEntry.test;
      var currTest = currEntry.test;
      var prev = prevTest ? prevTest.durationMs : null;
      var curr = currTest ? currTest.durationMs : null;
      if (typeof prev !== 'number' || !Number.isFinite(prev) || prev <= 0 ||
          typeof curr !== 'number' || !Number.isFinite(curr) || curr <= 0) {
        return { valid: false, category: null, transitions: [] };
      }
      var delta = curr - prev;
      var pct = prev > 0 ? delta / prev * 100 : null;
      var slow = delta > 0 && delta >= rules.slowdownAbsMs - 1e-9 &&
        pct !== null && pct >= rules.slowdownPct - 1e-9;
      transitions.push({ slow: slow, deltaMs: delta, deltaPct: pct });
    }
    var trailing = 0;
    for (var tr = transitions.length - 1; tr >= 0; tr -= 1) {
      if (transitions[tr].slow) trailing += 1;
      else break;
    }
    var lastSlow = transitions.length > 0 && transitions[transitions.length - 1].slow;
    var category = null;
    if (lastSlow && trailing >= rules.persistentSlowdownTransitions) category = 'persistent_slowdown';
    else if (lastSlow) category = 'new_slowdown';
    return { valid: true, category: category, transitions: transitions, trailing: trailing };
  }

  function w08SlowdownReasons(category, postRecovery) {
    var reasons = [];
    if (category === 'persistent_slowdown') reasons.push('persistent-slowdown');
    reasons.push('slowdown-transition');
    if (postRecovery) reasons.push('post-recovery-slowdown');
    return reasons;
  }

  function w08FindingComparator(a, b) {
    var p = W08_PRIORITY_ORDER.indexOf(a.priority) - W08_PRIORITY_ORDER.indexOf(b.priority);
    if (p !== 0) return p;
    var c = W08_CATEGORY_ORDER.indexOf(a.category) - W08_CATEGORY_ORDER.indexOf(b.category);
    if (c !== 0) return c;
    var l = W07_LINES.indexOf(a.line) - W07_LINES.indexOf(b.line);
    if (l !== 0) return l;
    var ta = a.targetAlias || '';
    var tb = b.targetAlias || '';
    if (ta !== tb) return ta < tb ? -1 : 1;
    var xa = a.testAlias || '';
    var xb = b.testAlias || '';
    if (xa !== xb) return xa < xb ? -1 : 1;
    var ra = a.roundAlias || '';
    var rb = b.roundAlias || '';
    if (ra !== rb) return ra < rb ? -1 : 1;
    var ka = a.reasonCodes.join('|');
    var kb = b.reasonCodes.join('|');
    return ka < kb ? -1 : (ka > kb ? 1 : 0);
  }

  function w08FinalizeFindings(list) {
    list.sort(w08FindingComparator);
    list.forEach(function (item, index) {
      item.id = '发现-' + (index + 1 < 10 ? '00' : (index + 1 < 100 ? '0' : '')) + (index + 1);
    });
    return list;
  }

  function w08BuildVerificationChecklist(findings) {
    return findings.map(function (item, index) {
      return {
        id: '复验-' + (index + 1 < 10 ? '00' : (index + 1 < 100 ? '0' : '')) + (index + 1),
        findingId: item.id,
        priority: item.priority,
        priorityLabel: item.priorityLabel,
        category: item.category,
        categoryLabel: item.categoryLabel,
        nature: item.nature,
        natureLabel: item.natureLabel,
        currentProblem: item.currentProblem,
        historicalRisk: item.historicalRisk,
        evidenceGap: item.evidenceGap,
        currentState: item.currentState,
        currentStateLabel: item.currentStateLabel,
        historicalTags: item.historicalTags,
        line: item.line,
        lineLabel: item.lineLabel,
        targetAlias: item.targetAlias,
        testAlias: item.testAlias,
        roundAlias: item.roundAlias,
        reasonText: item.reasonText,
        action: item.nextStep,
        evidenceRefs: item.evidenceRefs,
        demo: item.demo
      };
    });
  }

  function w08ContextReasons(observedLines) {
    var reasons = [];
    if (observedLines.length < 2) return reasons;
    var base = observedLines[0];
    function add(code) { if (!reasons.includes(code)) reasons.push(code); }
    observedLines.slice(1).forEach(function (line) {
      if (line.targetIdHash !== base.targetIdHash) add('target-changed');
      if (line.profileHash !== base.profileHash) add('profile-changed');
      if (line.targetKind !== base.targetKind) add('target-kind-changed');
      if (line.sourceType !== base.sourceType || line.attribution !== base.attribution) add('attribution-changed');
      if (line.adapterVersionClass !== base.adapterVersionClass || line.adapterVersionHash !== base.adapterVersionHash) add('adapter-version-changed');
      if (line.targetVersionHash !== base.targetVersionHash || line.targetHash !== base.targetHash) add('target-version-changed');
      if (w08ResourceConditionKey(line.resource) !== w08ResourceConditionKey(base.resource)) add('resource-condition-changed');
    });
    return reasons;
  }

  function w08FindingMetrics(findings) {
    var metrics = { currentProblemCount: 0, historicalRiskCount: 0, currentFailureCount: 0 };
    findings.forEach(function (item) {
      if (item.currentProblem) metrics.currentProblemCount += 1;
      if (item.historicalRisk) metrics.historicalRiskCount += 1;
      if (item.currentProblem && item.currentState === 'failed' &&
          ['new_failure', 'persistent_failure', 'recurrence', 'current_failure'].includes(item.category)) {
        metrics.currentFailureCount += 1;
      }
    });
    return metrics;
  }

  function w08AnalyzeWindow(roundViews, demo) {
    var rules = w08CloneRules();
    var rounds = roundViews;
    var roundLineMaps = rounds.map(function (rv) {
      var map = Object.create(null);
      rv.round.lines.forEach(function (line) { map[line.line] = line; });
      return map;
    });
    var lineContext = {};
    var findings = [];
    var knownGaps = [];
    var stableTests = 0;
    var testsObserved = 0;
    for (var li = 0; li < W07_LINES.length; li += 1) {
      var line = W07_LINES[li];
      var observed = [];
      rounds.forEach(function (rv, ri) {
        var snap = roundLineMaps[ri][line];
        if (snap && snap.sourceType !== 'unavailable' && snap.status !== 'not-run') observed.push(snap);
      });
      var reasons = w08ContextReasons(observed);
      lineContext[line] = { compatible: reasons.length === 0, reasons: reasons };
      if (W07_PRIMARY_LINES.includes(line)) {
        rounds.forEach(function (rv, ri) {
          var snap = roundLineMaps[ri][line];
          var code = null;
          var state = null;
          if (!snap) { code = 'missing-line'; state = 'missing-line'; }
          else if (snap.sourceType === 'unavailable' || snap.status === 'not-run') { code = 'line-unavailable'; state = 'line-unavailable'; }
          else if (snap.status === 'incomplete') { code = 'line-incomplete'; state = 'line-incomplete'; }
          else if (snap.status === 'skipped') { code = 'line-skipped'; state = 'line-skipped'; }
          else if (snap.status === 'no-tests') { code = 'line-no-tests'; state = 'line-no-tests'; }
          if (code) {
            findings.push(w08CreateFinding({
              category: 'coverage_missing', line: line, targetAlias: snap ? snap.targetAlias : null,
              testAlias: null, roundAlias: rv.alias, reasonCodes: [code],
              currentState: state,
              timeline: [{
                roundAlias: rv.alias, state: state, stateLabel: W08_STATE_LABELS[state] || '无效状态',
                status: snap ? snap.status : null, durationMs: null, failureRef: null, logRef: null
              }],
              evidenceRefs: [{
                roundAlias: rv.alias, line: line, targetAlias: snap ? snap.targetAlias : null,
                testAlias: null, sourceHash: rv.round.sourceHash,
                status: snap ? snap.status : null, failureRef: null, logRef: null
              }],
              demo: demo
            }));
          }
        });
      } else {
        var unavailableRounds = [];
        var gapCodes = [];
        rounds.forEach(function (rv, ri) {
          var snap = roundLineMaps[ri][line];
          if (snap && (snap.sourceType === 'unavailable' || snap.status === 'not-run')) {
            unavailableRounds.push(rv.alias);
            snap.gaps.forEach(function (code) { if (!gapCodes.includes(code)) gapCodes.push(code); });
          }
        });
        if (unavailableRounds.length > 0) {
          var gapCode = (line === 'W' || gapCodes.includes('w-self')) ? 'w-self'
            : (gapCodes.includes('not-integrated') ? 'not-integrated' : 'other-gap');
          knownGaps.push({
            line: line,
            lineLabel: w08LineLabel(line),
            code: gapCode,
            label: gapCode === 'other-gap' ? '未接入或未运行缺口（非失败）' : W07_GAP_LABELS[gapCode],
            attribution: 'unavailable',
            roundAliases: unavailableRounds
          });
        }
      }
      var testUnion = Object.create(null);
      rounds.forEach(function (rv, ri) {
        var snap = roundLineMaps[ri][line];
        if (!snap) return;
        snap.tests.forEach(function (test) {
          if (!testUnion[test.testKey]) testUnion[test.testKey] = { testKey: test.testKey, testAlias: test.testAlias };
        });
      });
      var testKeys = Object.keys(testUnion).sort();
      if (!lineContext[line].compatible && testKeys.length === 0) {
        var ctxRefs = [];
        var ctxTimeline = [];
        var ctxLastSnap = null;
        rounds.forEach(function (rv, ri) {
          var snap = roundLineMaps[ri][line];
          if (!snap) return;
          ctxLastSnap = snap;
          ctxTimeline.push({
            roundAlias: rv.alias, state: snap.status, stateLabel: W07_STATUS_LABELS[snap.status] || '无效状态',
            status: snap.status, durationMs: null, failureRef: null, logRef: null
          });
          ctxRefs.push({
            roundAlias: rv.alias, line: line, targetAlias: snap.targetAlias, testAlias: null,
            sourceHash: rv.round.sourceHash, status: snap.status, failureRef: null, logRef: null
          });
        });
        findings.push(w08CreateFinding({
          category: 'review_needed', line: line,
          targetAlias: observed.length ? observed[observed.length - 1].targetAlias : null,
          testAlias: null, roundAlias: rounds.length ? rounds[rounds.length - 1].alias : null,
          currentState: ctxLastSnap ? ctxLastSnap.status : null,
          reasonCodes: lineContext[line].reasons, timeline: ctxTimeline, evidenceRefs: ctxRefs, demo: demo
        }));
      }
      for (var ki = 0; ki < testKeys.length; ki += 1) {
        var testKey = testKeys[ki];
        var testAlias = testUnion[testKey].testAlias;
        testsObserved += 1;
        var stateEntries = rounds.map(function (rv, ri) {
          var snap = roundLineMaps[ri][line] || null;
          var st = w08RoundTestState(snap, testKey);
          return { rv: rv, lineSnap: snap, test: st.test, state: st.state };
        });
        var built = w08BuildTimeline(stateEntries, line);
        var last = stateEntries[stateEntries.length - 1];
        var lastSnap = null;
        for (var si = stateEntries.length - 1; si >= 0; si -= 1) {
          if (stateEntries[si].lineSnap) { lastSnap = stateEntries[si].lineSnap; break; }
        }
        var targetAlias = lastSnap ? lastSnap.targetAlias : null;
        var roundAlias = last.rv.alias;
        function pushTestFinding(category, findingReasons, extra) {
          var opts = {
            category: category, line: line, targetAlias: targetAlias, testAlias: testAlias,
            roundAlias: roundAlias, reasonCodes: findingReasons, timeline: built.timeline,
            evidenceRefs: built.evidenceRefs, demo: demo, currentState: last.state
          };
          if (extra) Object.keys(extra).forEach(function (key) { opts[key] = extra[key]; });
          findings.push(w08CreateFinding(opts));
        }
        if (!lineContext[line].compatible) {
          pushTestFinding('review_needed', lineContext[line].reasons);
          continue;
        }
        var cutoffValid = last.state === 'passed' || last.state === 'failed';
        var windowComplete = stateEntries.every(function (entry) {
          return entry.state === 'passed' || entry.state === 'failed';
        });
        var validOutcomes = stateEntries.filter(function (entry) {
          return entry.state === 'passed' || entry.state === 'failed';
        }).map(function (entry) {
          return { roundAlias: entry.rv.alias, state: entry.state, test: entry.test };
        });
        var outcomeStates = validOutcomes.map(function (item) { return item.state; });
        if (!cutoffValid) {
          var unverifiedReason = 'invalid-test-status';
          if (last.state === 'missing-line') unverifiedReason = 'cutoff-missing-line';
          else if (last.state === 'missing-test') unverifiedReason = 'cutoff-missing-test';
          else if (last.state === 'skipped') unverifiedReason = 'cutoff-test-skipped';
          else if (last.state === 'line-incomplete') unverifiedReason = 'line-incomplete';
          else if (last.state === 'line-skipped') unverifiedReason = 'cutoff-line-skipped';
          else if (last.state === 'line-unavailable') unverifiedReason = 'line-unavailable';
          else if (last.state === 'line-no-tests') unverifiedReason = 'line-no-tests';
          pushTestFinding('unverified', [unverifiedReason]);
          continue;
        }
        if (last.state === 'failed') {
          if (!windowComplete) {
            var currentReasons = ['current-failure', 'incomplete-history'];
            if (!validOutcomes.slice(0, -1).some(function (item) { return item.state === 'passed'; })) {
              currentReasons.push('no-comparable-pass-baseline');
            }
            pushTestFinding('current_failure', currentReasons);
            continue;
          }
          if (validOutcomes.length < rules.minComparisonRounds) {
            pushTestFinding('current_failure', ['current-failure', 'no-prior-observed']);
            continue;
          }
          var earlier = outcomeStates.slice(0, -1);
          if (earlier.includes('failed')) {
            var firstFail = outcomeStates.indexOf('failed');
            var passedBetween = outcomeStates.slice(firstFail + 1, -1).includes('passed');
            if (passedBetween) pushTestFinding('recurrence', ['recurrence']);
            else pushTestFinding('persistent_failure', ['persistent-failure']);
          } else {
            pushTestFinding('new_failure', ['new-failure']);
          }
          continue;
        }
        // 截止轮为有效通过。
        if (!windowComplete) {
          pushTestFinding('unverified', ['incomplete-history']);
          continue;
        }
        var earlierStates = outcomeStates.slice(0, -1);
        var hadEarlierFailure = earlierStates.includes('failed');
        if (hadEarlierFailure) {
          var recurrenceSeen = false;
          var failedOnce = false;
          var passedAfterFail = false;
          outcomeStates.forEach(function (state) {
            if (state === 'failed') {
              if (passedAfterFail) recurrenceSeen = true;
              failedOnce = true;
            } else if (state === 'passed' && failedOnce) {
              passedAfterFail = true;
            }
          });
          var recoveredReasons = ['recovered'];
          var historicalTags = ['prior-failure'];
          if (recurrenceSeen) {
            recoveredReasons.push('historical-recurrence');
            historicalTags.push('historical-recurrence');
          }
          pushTestFinding('recovered', recoveredReasons, { historicalTags: historicalTags });
          // 早期失败恢复后仍检测近期连续通过轮次的变慢，避免 recovered 永久掩盖当前持续变慢。
          var lastFailIndex = -1;
          for (var hi = 0; hi < stateEntries.length; hi += 1) {
            if (stateEntries[hi].state === 'failed') lastFailIndex = hi;
          }
          var trailStart = lastFailIndex + 1;
          if (stateEntries.length - trailStart >= 2) {
            var postSlow = w08EvaluateSlowdown(stateEntries, trailStart, rules);
            if (postSlow.valid && postSlow.category) {
              pushTestFinding(postSlow.category, w08SlowdownReasons(postSlow.category, true));
            }
          }
          continue;
        }
        if (validOutcomes.length < rules.minComparisonRounds) {
          // 单轮有效通过：不误报稳定/恢复/退化，不生成虚假发现；保留区间不足说明。
          continue;
        }
        var slow = w08EvaluateSlowdown(stateEntries, 0, rules);
        if (!slow.valid) {
          pushTestFinding('unverified', ['invalid-duration']);
          continue;
        }
        if (slow.category) {
          pushTestFinding(slow.category, w08SlowdownReasons(slow.category, false));
          continue;
        }
        stableTests += 1;
      }
    }
    var finalized = w08FinalizeFindings(findings);
    var counts = {};
    W08_ACTIONABLE_CATEGORIES.forEach(function (category) { counts[category] = 0; });
    finalized.forEach(function (item) { counts[item.category] = (counts[item.category] || 0) + 1; });
    var metrics = w08FindingMetrics(finalized);
    var lineTrends = W07_LINES.map(function (line) {
      return {
        line: line,
        lineLabel: w08LineLabel(line),
        primary: W07_PRIMARY_LINES.includes(line),
        contextCompatible: lineContext[line].compatible,
        contextReasons: lineContext[line].reasons.map(function (code) {
          return { code: code, label: W08_REASON_LABELS[code] || '其他原因' };
        }),
        rounds: rounds.map(function (rv, ri) {
          var snap = roundLineMaps[ri][line] || null;
          if (!snap) {
            return {
              roundAlias: rv.alias, present: false, sourceType: null, attribution: null,
              attributionLabel: '缺少该线', status: 'missing-line', statusLabel: '缺少线',
              cause: null, causeLabel: null, counts: null, durationMs: null,
              cpuAvgPct: null, memoryPeakMB: null, resourceAvailable: null,
              targetAlias: null, version: null
            };
          }
          var observed = snap.sourceType !== 'unavailable' && snap.status !== 'not-run';
          return {
            roundAlias: rv.alias, present: true, sourceType: snap.sourceType,
            attribution: snap.attribution,
            attributionLabel: W07_ATTRIBUTION_LABELS[snap.attribution] || '其他来源',
            status: snap.status, statusLabel: W07_STATUS_LABELS[snap.status] || '未知状态',
            cause: snap.cause, causeLabel: W07_CAUSE_LABELS[snap.cause] || '未知原因',
            counts: { total: snap.counts.total, passed: snap.counts.passed, failed: snap.counts.failed, skipped: snap.counts.skipped },
            durationMs: observed && snap.durationMs > 0 ? snap.durationMs : null,
            cpuAvgPct: snap.resource.available && snap.resource.summary ? snap.resource.summary.cpuAvgPct : null,
            memoryPeakMB: snap.resource.available && snap.resource.summary ? snap.resource.summary.memoryPeakMB : null,
            resourceAvailable: snap.resource.available,
            targetAlias: snap.targetAlias,
            version: {
              adapterVersionClass: snap.adapterVersionClass,
              adapterVersionAlias: snap.adapterVersionClass === '1.0' ? '1.0' : '自定义',
              adapterVersionHash: snap.adapterVersionHash,
              targetVersionHash: snap.targetVersionHash,
              targetHash: snap.targetHash
            }
          };
        })
      };
    });
    var verificationChecklist = w08BuildVerificationChecklist(finalized);
    return {
      findings: finalized,
      verificationChecklist: verificationChecklist,
      counts: counts,
      summary: {
        findingsTotal: finalized.length,
        verificationCount: verificationChecklist.length,
        counts: counts,
        currentProblemCount: metrics.currentProblemCount,
        historicalRiskCount: metrics.historicalRiskCount,
        currentFailureCount: metrics.currentFailureCount,
        stableTests: stableTests,
        testsObserved: testsObserved,
        knownGapCount: knownGaps.length,
        primaryCoverageComplete: (counts.coverage_missing || 0) === 0,
        evidenceGapCount: (counts.coverage_missing || 0) + (counts.unverified || 0) + (counts.review_needed || 0),
        syntheticDemo: !!demo
      },
      lineTrends: lineTrends,
      lineContext: lineContext,
      knownGaps: knownGaps,
      rounds: rounds.map(function (rv) {
        return {
          roundAlias: rv.alias,
          generatedAt: rv.round.generatedAt,
          sourceType: rv.round.sourceType,
          sourceTypeLabel: rv.round.sourceType === 'synthetic' ? '合成协议示例（非实测）' : '本地脱敏实测',
          kind: rv.round.kind,
          sourceHash: rv.round.sourceHash,
          lineCount: rv.round.lines.length
        };
      })
    };
  }

  function w08BuildSyntheticArchive() {
    var roundConfigs = [
      {
        roundId: 'w08-synth-demo-round-1', generatedAt: '2026-12-14T09:00:02.000Z',
        startedAt: '2026-12-14T09:00:00.000Z', endedAt: '2026-12-14T09:00:01.000Z',
        cpu: 6, mem: 24, targetVersion: 'w08-synth-demo-v1', omitR: false
      },
      {
        roundId: 'w08-synth-demo-round-2', generatedAt: '2026-12-14T10:00:02.000Z',
        startedAt: '2026-12-14T10:00:00.000Z', endedAt: '2026-12-14T10:00:01.000Z',
        cpu: 8, mem: 27, targetVersion: 'w08-synth-demo-v1', omitR: false
      },
      {
        roundId: 'w08-synth-demo-round-3', generatedAt: '2026-12-14T11:00:02.000Z',
        startedAt: '2026-12-14T11:00:00.000Z', endedAt: '2026-12-14T11:00:01.000Z',
        cpu: 10, mem: 31, targetVersion: 'w08-synth-demo-v2', omitR: true
      },
      {
        roundId: 'w08-synth-demo-round-4', generatedAt: '2026-12-14T12:00:02.000Z',
        startedAt: '2026-12-14T12:00:00.000Z', endedAt: '2026-12-14T12:00:01.000Z',
        cpu: 12, mem: 35, targetVersion: 'w08-synth-demo-v2', omitR: false
      }
    ];
    var aStatuses = [
      ['passed', 'passed', 'passed', 'failed'],
      ['failed', 'failed', 'failed', 'failed'],
      ['failed', 'passed', 'failed', 'failed'],
      ['failed', 'passed', 'passed', 'passed'],
      ['passed', 'passed', 'passed', 'passed'],
      ['passed', 'passed', 'passed', 'passed']
    ];
    var aDurations = [
      [10, 10.2, 10.5, 12],
      [6, 6.2, 6.4, 6.6],
      [5, 5, 6, 6.4],
      [7, 7, 7.2, 7.4],
      [10, 20, 35, 55],
      [5, 5, 5, 5]
    ];
    var receipts = [];
    for (var ri = 0; ri < roundConfigs.length; ri += 1) {
      var cfg = roundConfigs[ri];
      var lines = [];
      var aTests = aStatuses.map(function (states, index) {
        return {
          id: 'SYN-A-0' + (index + 1),
          status: states[ri],
          durationMs: states[ri] === 'failed' ? aDurations[index][ri] : aDurations[index][ri]
        };
      });
      var aFailed = aTests.some(function (t) { return t.status === 'failed'; });
      lines.push(w08SyntheticLine('A', 'A-W08-SYNTH', 'A 合成演示线', aTests, {
        status: aFailed ? 'failed' : 'passed', exitCode: aFailed ? 1 : 0,
        cfg: cfg, targetVersion: 'w08-synth-demo-v1', lineDuration: 24 + ri
      }));
      if (!cfg.omitR) {
        lines.push(w08SyntheticLine('R', 'R-W08-SYNTH', 'R 合成演示线', [
          { id: 'SYN-R-01', status: 'passed', durationMs: 8 + ri * 0.5 }
        ], { status: 'passed', exitCode: 0, cfg: cfg, targetVersion: 'w08-synth-demo-v1', lineDuration: 18 + ri }));
      }
      lines.push(w08SyntheticLine('H', 'H-W08-SYNTH', 'H 合成演示线', [
        { id: 'SYN-H-01', status: ri === 3 ? 'skipped' : 'passed', durationMs: 5 },
        { id: 'SYN-H-02', status: 'passed', durationMs: 5.5 }
      ], { status: 'passed', exitCode: 0, cfg: cfg, targetVersion: 'w08-synth-demo-v1', lineDuration: 14 + ri }));
      lines.push(w08SyntheticLine('iOS', 'IOS-W08-SYNTH', 'iOS 合成演示线', [
        { id: 'SYN-IOS-01', status: 'passed', durationMs: 6 + ri * 0.2 }
      ], { status: 'passed', exitCode: 0, cfg: cfg, targetVersion: cfg.targetVersion, lineDuration: 16 + ri }));
      ['V', 'T', 'D', 'W'].forEach(function (line, offset) {
        var prefix = line === 'iOS' ? 'IOS' : line;
        lines.push(w08SyntheticLine(line, prefix + '-W08-SYNTH', line + ' 合成演示线', [
          { id: 'SYN-' + line + '-01', status: 'passed', durationMs: 3 + offset * 0.5 + ri * 0.1 }
        ], { status: 'passed', exitCode: 0, cfg: cfg, targetVersion: 'w08-synth-demo-v1', lineDuration: 9 + offset + ri }));
      });
      var built = w07BuildReceipt({
        kind: 'synthetic-protocol',
        roundId: cfg.roundId,
        title: 'W08 合成多轮故障样例（非实测）',
        generatedAt: cfg.generatedAt,
        lines: lines
      });
      if (!built.ok) return null;
      receipts.push(built.receipt);
    }
    var archive = w08BuildArchive({ rounds: receipts, projectSummary: null, targetCommit: null });
    return archive.ok ? archive.archive : null;
  }

  function w08SyntheticLine(line, targetId, targetLabel, tests, opts) {
    var cfg = opts.cfg;
    var records = tests.map(function (test) {
      return { id: test.id, status: test.status, durationMs: test.durationMs };
    });
    return {
      line: line,
      sourceType: 'synthetic',
      targetId: targetId,
      targetLabel: targetLabel,
      targetKind: 'protocol-synthetic',
      status: opts.status,
      cause: 'none',
      profile: null,
      startedAt: cfg.startedAt,
      endedAt: cfg.endedAt,
      durationMs: opts.lineDuration,
      exitCode: opts.exitCode,
      version: { adapterVersion: '1.0', targetVersion: opts.targetVersion, targetHash: null },
      testRecords: records,
      resource: {
        available: true, scope: 'synthetic', method: 'synthetic', rssUnit: 'MB',
        cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
        summary: { cpuAvgPct: cfg.cpu, memoryPeakMB: cfg.mem, cpuTimeMs: 20 + cfg.cpu },
        samples: [{ at: cfg.endedAt, cpuPct: cfg.cpu, memoryMB: cfg.mem }],
        reason: null
      },
      gaps: [
        { code: 'synthetic-protocol', text: '合成协议示例，非真实测试结果' },
        { code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }
      ]
    };
  }

  function w08EmptyWindowResult(demo) {
    var counts = {};
    W08_ACTIONABLE_CATEGORIES.forEach(function (category) { counts[category] = 0; });
    return {
      findings: [],
      verificationChecklist: [],
      counts: counts,
      summary: {
        findingsTotal: 0, verificationCount: 0, counts: counts,
        currentProblemCount: 0, historicalRiskCount: 0, currentFailureCount: 0,
        stableTests: 0, testsObserved: 0, knownGapCount: 0,
        primaryCoverageComplete: false, evidenceGapCount: 0, syntheticDemo: !!demo
      },
      lineTrends: W07_LINES.map(function (line) {
        return {
          line: line, lineLabel: w08LineLabel(line), primary: W07_PRIMARY_LINES.includes(line),
          contextCompatible: true, contextReasons: [], rounds: []
        };
      }),
      lineContext: {},
      knownGaps: [],
      rounds: []
    };
  }

  function w08ResolveRoundIndex(rounds, key, alias, fallback) {
    if (key !== undefined && key !== null) {
      for (var i = 0; i < rounds.length; i += 1) {
        if (rounds[i].round.roundKey === key) return i;
      }
      return -1;
    }
    if (alias !== undefined && alias !== null) {
      for (var j = 0; j < rounds.length; j += 1) {
        if (w08RoundAlias(j) === alias) return j;
      }
      return -1;
    }
    return fallback;
  }

  function w08AnalyzeArchive(archive, rawOptions) {
    var checked = w08ValidateArchive(archive);
    if (!checked.ok) return checked;
    var clean = checked.archive;
    var options = w08IsPlainObject(rawOptions) ? rawOptions : {};
    var rounds = clean.rounds.map(function (round, index) {
      return { round: round, alias: w08RoundAlias(index), index: index };
    });
    var sourceMode = rounds.length ? rounds[0].round.sourceType : 'none';
    var baselineIndex = 0;
    var cutoffIndex = rounds.length ? rounds.length - 1 : -1;
    var selectionValid = true;
    var selectionMessage = '';
    if (rounds.length > 0) {
      if (w08HasOwn(options, 'baselineKey') || w08HasOwn(options, 'baselineAlias')) {
        baselineIndex = w08ResolveRoundIndex(rounds, options.baselineKey, options.baselineAlias, 0);
        if (baselineIndex < 0) {
          selectionValid = false;
          selectionMessage = '所选基线轮次不存在，请从当前档案重新选择';
        }
      }
      if (w08HasOwn(options, 'cutoffKey') || w08HasOwn(options, 'cutoffAlias')) {
        cutoffIndex = w08ResolveRoundIndex(rounds, options.cutoffKey, options.cutoffAlias, rounds.length - 1);
        if (cutoffIndex < 0 && selectionValid) {
          selectionValid = false;
          selectionMessage = '所选截止轮次不存在，请从当前档案重新选择';
        }
      }
      if (selectionValid && baselineIndex > cutoffIndex) {
        selectionValid = false;
        selectionMessage = '基线轮次晚于截止轮次，请调整选择（截止轮之后数据不参与结论）';
      }
    }
    var windowViews = selectionValid && rounds.length ? rounds.slice(baselineIndex, cutoffIndex + 1) : [];
    var comparisonAvailable = selectionValid && windowViews.length >= W08_RULES.minComparisonRounds;
    var fingerprint = w08ArchiveFingerprint(clean);
    var scope = {
      archiveFormat: emptySafe(clean.format, W08_ARCHIVE_FORMAT),
      archiveVersion: clean.formatVersion,
      archiveGeneratedAt: clean.generatedAt,
      archiveFingerprint: fingerprint,
      sourceMode: sourceMode,
      sourceModeLabel: sourceMode === 'synthetic' ? '合成协议示例（非实测）'
        : (sourceMode === 'redacted-local' ? '本地脱敏实测' : '空档案'),
      baselineAlias: rounds.length && selectionValid ? rounds[baselineIndex].alias : null,
      cutoffAlias: rounds.length && selectionValid ? rounds[cutoffIndex].alias : null,
      windowRoundAliases: windowViews.map(function (rv) { return rv.alias; }),
      archiveRoundCount: rounds.length,
      windowRoundCount: windowViews.length,
      excludedBeforeBaselineCount: rounds.length && selectionValid ? baselineIndex : 0,
      excludedAfterCutoffCount: rounds.length && selectionValid ? rounds.length - 1 - cutoffIndex : 0,
      selectionValid: selectionValid,
      selectionMessage: selectionMessage,
      comparisonAvailable: comparisonAvailable
    };
    function emptySafe(value, fallback) {
      return typeof value === 'string' ? value : fallback;
    }
    var realResult;
    var demoResult = null;
    if (!selectionValid || rounds.length === 0) {
      realResult = w08EmptyWindowResult(false);
    } else if (sourceMode === 'synthetic') {
      demoResult = w08AnalyzeWindow(windowViews, true);
      realResult = w08EmptyWindowResult(false);
      realResult.lineTrends = demoResult.lineTrends;
      realResult.rounds = demoResult.rounds;
      realResult.knownGaps = [];
      realResult.summary.knownGapCount = 0;
      realResult.summary.realEvidenceAvailable = false;
      realResult.summary.syntheticDemo = true;
    } else {
      realResult = w08AnalyzeWindow(windowViews, false);
      realResult.summary.realEvidenceAvailable = true;
    }
    realResult.summary.comparisonAvailable = comparisonAvailable;
    if (demoResult) demoResult.summary.comparisonAvailable = comparisonAvailable;
    var targetRaw = w08HasOwn(options, 'targetCommit') ? options.targetCommit : clean.targetCommit;
    var projectChecks = {
      separate: true,
      linkedToRounds: false,
      present: !!clean.projectSummary,
      notice: '项目级本地检查摘要与 W07 分线轮次相互独立，不自动关联；仅作本地证据分析，不授予合并结论。',
      targetCommit: null,
      analysis: null
    };
    if (clean.projectSummary) {
      var localResult = w08AnalyzeLocalChecks(clean.projectSummary, targetRaw);
      if (localResult.ok) {
        projectChecks.targetCommit = localResult.analysis.targetCommit;
        projectChecks.analysis = localResult.analysis;
      } else {
        projectChecks.error = '项目级本地检查摘要无法分析（脱敏错误）';
      }
    } else {
      var targetCheck = w08NormalizeTargetCommit(targetRaw);
      projectChecks.targetCommit = {
        status: targetCheck.valid ? (targetCheck.provided ? 'not-analyzed' : 'not-provided') : 'invalid',
        provided: targetCheck.provided, valid: targetCheck.valid,
        value: targetCheck.value, matchedStart: false, matchedFinal: false, matched: false,
        label: targetCheck.valid ? (targetCheck.provided ? '未载入摘要，目标提交未核对' : '未提供目标提交') : '目标提交格式无效'
      };
    }
    var demo = {
      present: !!demoResult,
      note: demoResult ? '合成协议演示（非实测）：仅验证多轮规则，不计入真实失败/恢复/退化结论。' : '当前档案无合成演示。',
      summary: demoResult ? demoResult.summary : null,
      findings: demoResult ? demoResult.findings : [],
      verificationChecklist: demoResult ? demoResult.verificationChecklist : [],
      knownGaps: demoResult ? demoResult.knownGaps : []
    };
    var analysis = {
      archive: {
        format: clean.format,
        formatVersion: clean.formatVersion,
        generatedAt: clean.generatedAt,
        fingerprint: fingerprint
      },
      scope: scope,
      rules: w08CloneRules(),
      rulesExplanation: [
        '仅使用基线到截止轮（含两端）区间；基线之前与截止轮之后数据不参与结论/复验清单。',
        '当前问题与历史风险分列：当前问题包括截止轮失败、当前变慢及当前证据缺口；历史风险仅指当前截止轮已有效通过但历史上曾失败（含历史复发）的恢复记录，不代表当前仍失败。',
        '失败类：不跨缺测/跳过/无结果/不兼容间隔过滤拼接历史。窗口完整且线别上下文兼容时：截止轮失败且此前有效观测全部通过判新增失败；截止轮失败且历史已出现失败、首次失败后至该轮前未见有效通过（如 fail→fail、pass→fail→fail）判连续失败；历史曾失败后出现有效通过再在截止轮失败优先判修复后复发；单轮失败或历史不完整的截止轮失败记当前失败并标需复验（不宣称新增回归/连续失败）；截止轮通过且历史完整才可判恢复，当前恢复不把历史复发标成当前失败。',
        '变慢类：对截止轮连续有效通过段（含历史恢复后的近期通过段）校验正耗时；相邻通过轮次增幅 ≥' + W08_RULES.slowdownPct + '% 且绝对增加 ≥' + W08_RULES.slowdownAbsMs + ' ms 记为变慢；末尾连续 ' + W08_RULES.persistentSlowdownTransitions + ' 个及以上变慢转换记为持续变慢；早期恢复不会掩盖近期持续变慢。',
        '线别上下文（目标/配置/类型/来源归属/适配器版本/目标版本指纹/资源采样口径）不一致时全部相关测试标记待复核，不跨间隙误报稳定/恢复/退化。',
        '主覆盖 A/R/H/iOS 缺席、未运行、不完整、跳过或无测试标记覆盖缺失；测试缺项/跳过/历史不完整记未复验；单轮有效通过不报稳定/恢复；V/T/D/W 未接入列已知缺口且不计失败。',
        '项目级摘要独立分析，仅作声明字段的本地证据完整度分析，不授予合并结论，也不自动关联任何 W07 轮次。'
      ],
      summary: Object.assign({}, realResult.summary, {
        comparisonAvailable: comparisonAvailable,
        selectionValid: selectionValid,
        demoFindingsTotal: demoResult ? demoResult.findings.length : 0,
        sourceMode: sourceMode
      }),
      findings: realResult.findings,
      verificationChecklist: realResult.verificationChecklist,
      lineTrends: realResult.lineTrends || [],
      knownGaps: realResult.knownGaps || [],
      rounds: realResult.rounds || [],
      demo: demo,
      projectChecks: projectChecks,
      limitations: [
        'W07 目标资源为单次 rusage 摘要（短测边界，不含整机或连续监控），不作阈值/长期性能因果结论。',
        'V/T/D 无内置生产者时仅支持显式外部脱敏协议，未接入不冒充运行/失败/恢复；W 为观测层自身。',
        '合成协议示例仅用于规则演示，全部标记合成演示并排除出真实回归结论。',
        '项目级检查摘要与 W07 分线轮次相互独立；仅作声明字段完整度分析，未核验实际日志/签名/运行，不授予合并结论；目标提交必须为完整 Git SHA 且精确相等，合成演示摘要禁止视为真实就绪。',
        '缺失、跳过、不完整、合成、版本或目标/资源采样口径不兼容不跨间隙推断连续失败或恢复/稳定/退化；当前失败/待复验仍明确列出；恢复后近期变慢仍作为当前问题单列；仅保留可复核的本地别名/哈希/证据引用。'
      ]
    };
    return { ok: true, analysis: analysis };
  }

  function w08FilterFindings(findings, rawFilters) {
    var filters = w08IsPlainObject(rawFilters) ? rawFilters : {};
    var line = filters.line && filters.line !== 'all' ? filters.line : null;
    var category = filters.category && filters.category !== 'all' ? filters.category : null;
    var priority = filters.priority && filters.priority !== 'all' ? filters.priority : null;
    var query = typeof filters.query === 'string' ? filters.query.trim().toLowerCase().slice(0, 80) : '';
    return (Array.isArray(findings) ? findings : []).filter(function (item) {
      if (line && item.line !== line) return false;
      if (category && item.category !== category) return false;
      if (priority && item.priority !== priority) return false;
      if (query) {
        var haystack = [
          item.id, item.category, item.categoryLabel, item.nature || '', item.natureLabel || '',
          item.currentState || '', item.currentStateLabel || '', item.currentState || '', item.priority,
          item.line, item.lineLabel, item.targetAlias || '', item.testAlias || '', item.roundAlias || '',
          item.reasonText, item.summary
        ].join(' ').toLowerCase();
        if (!haystack.includes(query)) return false;
      }
      return true;
    });
  }

  function w08FormatDuration(ms) {
    if (ms === null || ms === undefined || !Number.isFinite(ms)) return '—';
    return w07FormatDurationMs(ms);
  }

  function w08EvidenceRefText(ref) {
    var parts = [ref.roundAlias, ref.line, ref.targetAlias || '目标缺失'];
    if (ref.testAlias) parts.push(ref.testAlias);
    if (ref.status) parts.push(ref.status);
    if (ref.failureRef) parts.push(ref.failureRef);
    if (ref.logRef) parts.push(ref.logRef);
    if (ref.sourceHash) parts.push('来源' + ref.sourceHash.slice(0, 12));
    return parts.join('/');
  }

  function w08RenderQualityMarkdown(report) {
    var lines = [];
    lines.push('# W08 工程质量中心与持续回归报告');
    lines.push('');
    lines.push('- 报告格式：`' + W08_REPORT_FORMAT + '` / 版本 `' + W08_REPORT_VERSION + '`（确定性离线生成）');
    lines.push('- 档案：`' + report.archive.format + '` / `' + report.archive.formatVersion + '`；指纹 `' + report.archive.fingerprint + '`；生成时间 `' + report.archive.generatedAt + '`');
    lines.push('- 范围：来源模式=' + report.scope.sourceModeLabel + '；基线 `' + (report.scope.baselineAlias || '—') + '` → 截止 `' + (report.scope.cutoffAlias || '—') + '`；区间轮次 ' + report.scope.windowRoundCount + ' / 档案 ' + report.scope.archiveRoundCount + '；区间后排除 ' + report.scope.excludedAfterCutoffCount + ' 轮');
    if (!report.scope.selectionValid) lines.push('- 选择无效：' + report.scope.selectionMessage + '（不输出任何通过/恢复/退化结论）');
    if (report.demo.present) lines.push('- 合成演示：当前档案为合成协议示例（非实测）；真实 findings/counts 为空，演示发现单列并明确 excludedFromReal，不代表真实故障/恢复/退化。');
    if (!report.summary.comparisonAvailable) lines.push('- 对比不可用：至少需要 ' + W08_RULES.minComparisonRounds + ' 个有效区间轮次；单轮/空数据不判断新增、恢复、稳定或退化；单轮实际失败仅列为当前失败/待复验。');
    lines.push('- 规则版本：`' + report.rules.rulesVersion + '`；变慢阈值：相对 ≥' + report.rules.slowdownPct + '% 且绝对 ≥' + report.rules.slowdownAbsMs + ' ms；持续变慢需末尾连续 ' + report.rules.persistentSlowdownTransitions + ' 次变慢转换');
    lines.push('- 问题性质：当前问题 ' + (report.summary.currentProblemCount || 0) + '（其中当前失败 ' + (report.summary.currentFailureCount || 0) +
      '），历史风险 ' + (report.summary.historicalRiskCount || 0) + '，证据缺口 ' + (report.summary.evidenceGapCount || 0) +
      '；当前恢复/历史复发只作历史风险，不冒充当前失败；早期恢复不掩盖近期持续变慢。');
    lines.push('');
    lines.push('## 规则与区间');
    report.rulesExplanation.forEach(function (item) { lines.push('- ' + item); });
    lines.push('');
    lines.push('## 优先事项与复验清单（真实）');
    lines.push('');
    lines.push('| 发现 | 优先级 | 性质 | 类别 | 当前状态 | 线别 | 目标/检查项 | 轮次 | 原因 | 下一步复验 |');
    lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |');
    if (report.findings.length === 0) {
      lines.push('| — | — | — | — | — | — | — | — | 无真实可执行发现 | — |');
    } else {
      report.findings.forEach(function (item) {
        lines.push('| ' + item.id + ' | ' + item.priorityLabel + '（' + item.priority + '） | ' + (item.natureLabel || '—') +
          ' | ' + item.categoryLabel + ' | ' + (item.currentStateLabel || '—') +
          ' | ' + item.line + ' | ' + (item.targetAlias || '—') + (item.testAlias ? ' / ' + item.testAlias : ' / 整线') +
          ' | ' + (item.roundAlias || '—') + ' | ' + item.reasonText + ' [' + item.reasonCodes.join(', ') + '] | ' + item.nextStep + ' |');
      });
    }
    lines.push('');
    if (report.verificationChecklist.length > 0) {
      lines.push('### 复验清单与证据引用');
      lines.push('');
      report.verificationChecklist.forEach(function (item) {
        var refs = item.evidenceRefs.slice(0, 6).map(function (ref) { return w08EvidenceRefText(ref); }).join('；');
        if (item.evidenceRefs.length > 6) refs += '；…共 ' + item.evidenceRefs.length + ' 条';
        lines.push('- `' + item.id + '` [' + item.priorityLabel + '] [' + (item.natureLabel || '—') + ' / ' + (item.currentStateLabel || '—') + '] ' +
          (item.testAlias || item.lineLabel) + '：' + item.action + '；证据：' + (refs || '无'));
      });
      lines.push('');
    }
    if (report.knownGaps.length > 0) {
      lines.push('## 已知未接入/观测层缺口（非失败）');
      lines.push('');
      report.knownGaps.forEach(function (gap) {
        lines.push('- ' + gap.lineLabel + '：' + gap.label + '（轮次：' + gap.roundAliases.join('、') + '）');
      });
      lines.push('');
    }
    if (report.demo.present && report.demo.findings.length > 0) {
      lines.push('## 合成演示发现（非实测，excludedFromReal=true）');
      lines.push('');
      lines.push('| 发现 | 优先级 | 性质 | 类别 | 当前状态 | 线别 | 目标/检查项 | 原因 |');
      lines.push('| --- | --- | --- | --- | --- | --- | --- | --- |');
      report.demo.findings.forEach(function (item) {
        lines.push('| ' + item.id + ' | ' + item.priorityLabel + ' | ' + (item.natureLabel || '—') + ' | ' + item.categoryLabel +
          ' | ' + (item.currentStateLabel || '—') + ' | ' + item.line +
          ' | ' + (item.targetAlias || '—') + (item.testAlias ? ' / ' + item.testAlias : ' / 整线') +
          ' | ' + item.reasonText + ' [' + item.reasonCodes.join(', ') + '] |');
      });
      lines.push('');
    }
    lines.push('## 各线历史趋势（区间内轮次）');
    lines.push('');
    lines.push('| 线别 | 归属/可比 | ' + report.rounds.map(function (r) { return r.roundAlias + '（' + r.generatedAt + '）'; }).join(' | ') + ' |');
    lines.push('| --- | --- | ' + report.rounds.map(function () { return '---'; }).join(' | ') + ' |');
    report.lineTrends.forEach(function (trend) {
      var cells = trend.rounds.map(function (round) {
        if (!round.present) return '缺少线';
        if (round.status === 'not-run' || round.sourceType === 'unavailable') {
          return round.statusLabel + ' / ' + round.attributionLabel;
        }
        var parts = [round.statusLabel, '测试 ' + (round.counts ? round.counts.total + '（' + round.counts.passed + '/' + round.counts.failed + '/' + round.counts.skipped + '）' : '—')];
        parts.push('耗时 ' + (round.durationMs === null ? '—' : w08FormatDuration(round.durationMs)));
        parts.push('CPU ' + (round.cpuAvgPct === null ? '—' : formatNumber(round.cpuAvgPct, 2) + '%') +
          ' / RSS ' + (round.memoryPeakMB === null ? '—' : formatNumber(round.memoryPeakMB, 2) + ' MB'));
        if (round.version) parts.push('目标版本 ' + round.version.targetVersionHash.slice(0, 12));
        return parts.join(' · ');
      });
      var meta = (trend.contextCompatible ? '可比' : '待复核：' + trend.contextReasons.map(function (r) { return r.label; }).join('、'));
      lines.push('| ' + trend.line + ' | ' + meta + ' | ' + cells.join(' | ') + ' |');
    });
    lines.push('');
    lines.push('## 项目级本地检查（独立，与 W07 轮次不自动关联）');
    lines.push('');
    lines.push('- ' + report.projectChecks.notice);
    if (report.projectChecks.analysis) {
      var localMd = w08RenderLocalChecksMarkdown(report.projectChecks.analysis);
      localMd.split('\n').forEach(function (line) {
        if (!line) lines.push('');
        else if (line.indexOf('# ') === 0) lines.push('### ' + line.slice(2));
        else if (line.indexOf('## ') === 0) lines.push('#### ' + line.slice(3));
        else lines.push(line);
      });
    } else {
      lines.push('- 未载入项目级本地检查摘要；不会自动读取目录或关联 W07 轮次。');
    }
    lines.push('');
    lines.push('## 边界与限制');
    report.limitations.forEach(function (item) { lines.push('- ' + item); });
    lines.push('');
    lines.push('---');
    lines.push('本报告由离线本地规则生成，不授予合并结论，不包含原始目标 ID、配置、测试 ID、路径、日志文本、账号或密钥。');
    return lines.join('\n') + '\n';
  }

  function w08SerializeQualityReportJson(report) {
    return JSON.stringify(report, null, 2) + '\n';
  }

  function w08BuildQualityReport(archive, rawOptions) {
    var analyzed = w08AnalyzeArchive(archive, rawOptions);
    if (!analyzed.ok) return analyzed;
    var analysis = analyzed.analysis;
    var report = {
      reportType: W08_REPORT_FORMAT,
      formatVersion: W08_REPORT_VERSION,
      deterministic: true,
      archive: analysis.archive,
      scope: analysis.scope,
      rules: analysis.rules,
      rulesExplanation: analysis.rulesExplanation,
      summary: analysis.summary,
      findings: analysis.findings,
      verificationChecklist: analysis.verificationChecklist,
      lineTrends: analysis.lineTrends,
      knownGaps: analysis.knownGaps,
      rounds: analysis.rounds,
      demo: analysis.demo,
      projectChecks: analysis.projectChecks,
      limitations: analysis.limitations
    };
    return {
      ok: true,
      report: report,
      markdown: w08RenderQualityMarkdown(report),
      json: w08SerializeQualityReportJson(report)
    };
  }

  function w08AssessCollectionRound(receipt) {
    var converted = w08ReceiptToRound(receipt);
    if (!converted.ok) return converted;
    var round = converted.round;
    var issues = [];
    var lineSummaries = [];
    var knownGaps = [];
    function qualityCounts(line) {
      return line && line.counts ? {
        total: line.counts.total, passed: line.counts.passed,
        failed: line.counts.failed, skipped: line.counts.skipped
      } : { total: 0, passed: 0, failed: 0, skipped: 0 };
    }
    function lineByCode(code) {
      for (var i = 0; i < round.lines.length; i += 1) {
        if (round.lines[i].line === code) return round.lines[i];
      }
      return null;
    }
    for (var pi = 0; pi < W07_PRIMARY_LINES.length; pi += 1) {
      var lineCode = W07_PRIMARY_LINES[pi];
      var line = lineByCode(lineCode);
      var counts = qualityCounts(line);
      var summaryItem = {
        line: lineCode, lineLabel: w08LineLabel(lineCode),
        status: line ? line.status : 'missing-line',
        cause: line ? line.cause : 'none',
        sourceType: line ? line.sourceType : null,
        attribution: line ? line.attribution : null,
        counts: counts,
        issueCode: null
      };
      if (!line) {
        summaryItem.issueCode = 'missing-line';
        issues.push({
          line: lineCode, lineLabel: w08LineLabel(lineCode), code: 'missing-line',
          status: 'missing-line', cause: 'none', counts: counts,
          detail: '主覆盖线缺失，采集结果不完整'
        });
        lineSummaries.push(summaryItem);
        continue;
      }
      var issueCode = null;
      var detail = null;
      if (line.sourceType === 'unavailable' || line.status === 'not-run') {
        issueCode = 'primary-line-not-run'; detail = '主覆盖线未运行/不可用';
      } else if (line.sourceType !== 'redacted-local') {
        issueCode = 'invalid-source'; detail = '主覆盖线来源不是本地脱敏真实现场采集';
      } else if (line.status === 'incomplete') {
        if (line.cause === 'timeout') { issueCode = 'timeout'; detail = '采集超时，未完成判定'; }
        else if (line.cause === 'interrupted') { issueCode = 'interrupted'; detail = '采集中断，未完成判定'; }
        else if (line.cause === 'output-incomplete') { issueCode = 'output-incomplete'; detail = '输出不完整或无法解析'; }
        else if (line.cause === 'exit-abnormal') { issueCode = 'exit-abnormal'; detail = '退出异常，未按通过处理'; }
        else { issueCode = 'incomplete'; detail = '采集状态不完整，未按通过处理'; }
      } else if (line.status === 'failed' || counts.failed > 0) {
        issueCode = 'actual-failure'; detail = '主覆盖存在实际失败测试（采集完成但测试未通过）';
      } else if (line.status === 'no-tests' || counts.total === 0) {
        issueCode = 'no-tests'; detail = '主覆盖线无测试结果';
      } else if (line.status === 'skipped' || counts.skipped > 0) {
        issueCode = 'skipped-tests'; detail = '主覆盖线存在跳过测试/整线跳过';
      } else if (line.status !== 'passed' || counts.failed > 0 || counts.passed !== counts.total) {
        issueCode = 'incomplete-status'; detail = '主覆盖状态或计数不完整';
      }
      if (issueCode) {
        summaryItem.issueCode = issueCode;
        issues.push({
          line: lineCode, lineLabel: w08LineLabel(lineCode), code: issueCode,
          status: line.status, cause: line.cause || 'none', counts: counts, detail: detail
        });
      }
      lineSummaries.push(summaryItem);
    }
    for (var ai = 0; ai < W07_AUX_LINES.length; ai += 1) {
      var auxCode = W07_AUX_LINES[ai];
      var aux = lineByCode(auxCode);
      if (aux && (aux.sourceType === 'unavailable' || aux.status === 'not-run')) {
        knownGaps.push({
          line: auxCode, lineLabel: w08LineLabel(auxCode),
          code: auxCode === 'W' ? 'w-self' : 'not-integrated',
          label: auxCode === 'W' ? W07_GAP_LABELS['w-self'] : W07_GAP_LABELS['not-integrated']
        });
      }
    }
    var status = 'passed';
    var hasIncomplete = issues.some(function (item) {
      return ['missing-line', 'primary-line-not-run', 'invalid-source', 'timeout', 'interrupted',
        'output-incomplete', 'exit-abnormal', 'incomplete', 'incomplete-status'].includes(item.code);
    });
    if (issues.some(function (item) { return item.code === 'actual-failure'; })) status = 'failed';
    else if (hasIncomplete) status = 'incomplete';
    else if (issues.some(function (item) { return item.code === 'skipped-tests'; })) status = 'skipped';
    else if (issues.some(function (item) { return item.code === 'no-tests'; })) status = 'no-tests';
    else if (issues.length > 0) status = 'incomplete';
    var passed = status === 'passed';
    var quality = {
      passed: passed,
      status: status,
      statusLabel: W08_COLLECTION_QUALITY_LABELS[status] || '采集质量异常',
      exitCode: passed ? 0 : 2,
      roundKey: round.roundKey,
      sourceType: round.sourceType,
      generatedAt: round.generatedAt,
      issues: issues,
      lineSummaries: lineSummaries,
      knownGaps: knownGaps,
      note: '仅评估本轮 W07 采集质量（A/R/H/iOS 主覆盖实际状态/失败/超时/中断/不完整/跳过/无测试）；已知 V/T/D/W 未接入缺口不阻断，纯性能抖动不在阻断条件内；非干净采集仍保留档案与报告，但 ok=false 并以退出码 2 提示。'
    };
    return { ok: true, quality: quality };
  }

  function w08ReattachReceipts(archive, receipts, rawOptions) {
    var options = w08IsPlainObject(rawOptions) ? rawOptions : {};
    if (!Array.isArray(receipts) || receipts.length === 0) return w08Fail('未提供待关联的 W07 回执');
    var baseChecked = null;
    if (archive !== null && archive !== undefined) {
      baseChecked = w08ValidateArchive(archive);
      if (!baseChecked.ok) return baseChecked;
    }
    var baseRounds = baseChecked ? baseChecked.archive.rounds.slice() : [];
    var baseByKey = Object.create(null);
    baseRounds.forEach(function (round) { baseByKey[round.roundKey] = round; });
    var attachedKeys = Object.create(null);
    if (Array.isArray(options.attachedKeys)) {
      options.attachedKeys.forEach(function (key) {
        if (typeof key === 'string') attachedKeys[key] = true;
      });
    }
    var seenBatch = Object.create(null);
    var actions = [];
    var newReceipts = [];
    var reattachedKeys = [];
    var addedKeys = [];
    for (var i = 0; i < receipts.length; i += 1) {
      var converted = w08ReceiptToRound(receipts[i]);
      if (!converted.ok) return converted;
      var round = converted.round;
      if (seenBatch[round.roundKey]) return w08Fail('所选回执包含重复轮次，已拒绝整批');
      seenBatch[round.roundKey] = true;
      var existing = baseByKey[round.roundKey];
      if (existing) {
        if (existing.sourceHash !== round.sourceHash) {
          return w08Fail('同轮次键来源哈希冲突，拒绝整批（档案保持不变）');
        }
        if (attachedKeys[round.roundKey]) {
          return w08Fail('所选回执包含重复轮次或该轮次已关联原始回执，已拒绝整批');
        }
        var probe = w08ValidateArchive({
          format: W08_ARCHIVE_FORMAT, formatVersion: W08_ARCHIVE_VERSION,
          generatedAt: round.generatedAt, rules: w08CloneRules(),
          rounds: [round], projectSummary: null, targetCommit: null
        });
        if (!probe.ok) return w08Fail('同轮次键回执重建摘要校验失败，拒绝整批');
        var normalized = probe.archive.rounds[0];
        if (canonicalStringify(normalized) !== canonicalStringify(existing)) {
          return w08Fail('同轮次键回执重建摘要与已存档案不一致，拒绝整批（档案保持不变）');
        }
        actions.push({ index: i, roundKey: round.roundKey, kind: 'reattach' });
        reattachedKeys.push(round.roundKey);
      } else {
        actions.push({ index: i, roundKey: round.roundKey, kind: 'add' });
        addedKeys.push(round.roundKey);
        newReceipts.push(receipts[i]);
      }
    }
    var finalArchive;
    if (newReceipts.length > 0) {
      var mergeOptions = {};
      if (w08HasOwn(options, 'targetCommit')) mergeOptions.targetCommit = options.targetCommit;
      if (w08HasOwn(options, 'projectSummary')) mergeOptions.projectSummary = options.projectSummary;
      var merged = w08MergeArchive(baseChecked ? baseChecked.archive : null, newReceipts, mergeOptions);
      if (!merged.ok) return merged;
      finalArchive = merged.archive;
    } else {
      finalArchive = baseChecked ? baseChecked.archive : null;
    }
    return {
      ok: true,
      archive: finalArchive,
      actions: actions,
      reattachedKeys: reattachedKeys,
      addedKeys: addedKeys
    };
  }

  function getW08FileNames() {
    return {
      archive: 'w08-quality-history.redacted.json',
      markdown: 'w08-quality-report.redacted.md',
      json: 'w08-quality-report.redacted.json'
    };
  }

  function w08RoundKeyForReceipt(receipt) {
    if (!receipt || !receipt.meta || !receipt.meta.w07 || typeof receipt.meta.w07.roundId !== 'string') return null;
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{2,39}$/.test(receipt.meta.w07.roundId)) return null;
    return w08Sha256('round\u0000' + receipt.meta.w07.roundId);
  }

  function w08RemoveRound(archive, roundKey) {
    var checked = w08ValidateArchive(archive);
    if (!checked.ok) return checked;
    if (typeof roundKey !== 'string' || !w08IsHash64(roundKey)) return w08Fail('轮次标识无效');
    var remaining = checked.archive.rounds.filter(function (round) { return round.roundKey !== roundKey; });
    if (remaining.length === checked.archive.rounds.length) return w08Fail('未找到要移除的轮次');
    var generatedAt = remaining.length === 0 ? W08_EMPTY_ARCHIVE_TIME
      : new Date(Math.max.apply(null, remaining.map(function (round) { return Date.parse(round.generatedAt); }))).toISOString();
    var next = {
      format: W08_ARCHIVE_FORMAT,
      formatVersion: W08_ARCHIVE_VERSION,
      generatedAt: generatedAt,
      rules: w08CloneRules(),
      rounds: remaining,
      projectSummary: checked.archive.projectSummary,
      targetCommit: checked.archive.targetCommit
    };
    return w08ValidateArchive(next);
  }

  var W09_STATE_FORMAT = 'u-aetheria-w09-patrol-state';
  var W09_STATE_VERSION = '1.0';
  var W09_REPORT_FORMAT = 'u-aetheria-w09-daily-report';
  var W09_REPORT_VERSION = '1.0';
  var W09_EMPTY_TIME = '1970-01-01T00:00:00.000Z';
  var W09_MAX_STATE_BYTES = 2 * 1024 * 1024;
  var W09_MAX_REPORT_BYTES = 6 * 1024 * 1024;
  var W09_MAX_RETESTS_PER_ALERT = 6;
  var W09_RULES = {
    rulesVersion: 'w09-rules/1',
    baselineRuns: 3,
    minBaselineSamples: 3,
    slowdownPct: 30,
    slowdownAbsMs: 0.5,
    confirmSamples: 2,
    maxRetests: 2,
    maxRuns: 24,
    maxAlerts: 160,
    maxEvents: 480,
    timezone: 'UTC'
  };
  var W09_STATUSES = ['pending', 'persistent', 'recovered', 'recurrence', 'coverage_missing'];
  var W09_STATUS_LABELS = Object.freeze({
    pending: '待确认',
    persistent: '持续',
    recovered: '恢复',
    recurrence: '复发',
    coverage_missing: '覆盖缺失'
  });
  var W09_ALERT_TYPES = ['failure', 'slowdown', 'coverage_missing', 'compatibility'];
  var W09_TYPE_LABELS = Object.freeze({
    failure: '测试失败',
    slowdown: '性能变慢',
    coverage_missing: '覆盖/数据缺失',
    compatibility: '兼容性待复核'
  });
  var W09_VERSION_SOURCES = ['git-worktree', 'git-worktree-unavailable', 'replay-archive-unbound', 'replay-synthetic-unbound', 'synthetic-demo'];
  var W09_RETEST_OUTCOMES = ['still-anomalous', 'not-reproduced', 'inconclusive', 'incompatible'];
  var W09_RETEST_EXECUTIONS = ['actual-w07', 'simulated-demo', 'replay-evidence'];
  var W09_CLASSIFICATIONS = ['new_failure', 'persistent_failure', 'recurrence', 'current_failure', 'slowdown', 'coverage_missing', 'compatibility'];
  var W09_GAP_CODES = Object.freeze({
    'baseline-collecting': '基线样本收集中（尚未固定）',
    'insufficient-baseline': '性能比较基线样本不足（未判定退化）',
    'git-version-unavailable': '本树 Git 版本信息不可用（未伪造提交）',
    'git-version-unverified': '回放归档未绑定本树 Git 提交（版本未验证）',
    'version-changed': '运行版本与本树固定基线不一致（Git 提交或脏状态变化）',
    'line-incompatible': '线别目标/版本/配置/资源口径与基线不兼容（待复核）',
    'replay-not-executed': '离线回放（未执行真实采集）',
    'synthetic-demo': '合成演示（非实测，已排除真实告警）',
    'history-pruned': '历史轮次/告警/事件超过容量上限已裁剪',
    'incomplete-history': '最近连续可比证据窗口受缺口/不兼容/裁剪限制（缺口后重新判定，不跨缺口拼接）',
    'event-log-truncated': '事件日志超过容量上限已裁剪，历史日统计可能不完整',
    'no-patrol-runs': '指定日期没有巡检记录（如实显示数据缺口）',
    'recovery-blocked-gap': '恢复判断受缺测/不兼容/不完整历史阻塞（未推断恢复）',
    'invalid-duration': '耗时缺失或无效（未做性能判定或恢复）',
    'current-test-failed': '当前测试失败（性能/恢复未成立）',
    'collection-failed': '本轮采集质量存在实际失败',
    'collection-incomplete': '本轮采集质量存在超时/中断/不完整',
    'collection-skipped': '本轮采集存在跳过',
    'collection-no-tests': '本轮采集无测试结果',
    'coverage-gap': '主覆盖/测试缺测、跳过或不完整（阻塞恢复判断）',
    'history-unrestorable': '所选 UTC 日历史因容量裁剪或旧格式缺少快照而不足，不可完整还原（不回填未来值）',
    'cross-commit-baseline': '已显式授权跨干净 Git 提交比较（固定基线完整 SHA 精确匹配；仍校验目标/配置/资源口径）'
  });
  var W09_GAP_CODES_LIST = Object.keys(W09_GAP_CODES);
  var W09_PROJECT_SUMMARY_NOTE = 'W08 项目级 summary/合并就绪与分线巡检语义隔离；W09 不评估项目 summary，也不授予合并或发行结论';
  var W09_KNOWN_GAP_LABELS = Object.freeze({ V: 'V 线未接入/未运行缺口（非失败）', T: 'T 线未接入/未运行缺口（非失败）', D: 'D 线未接入/未运行缺口（非失败）', W: 'W 工作台无法自观测缺口（非失败）' });
  var W09_LIMITATIONS = Object.freeze([
    '巡检是显式本地前台任务或有界回放，不代表连续在线观测；未运行日期或区间按数据缺口显示。',
    '日期统一按 UTC（YYYY-MM-DD）聚合，跨时区查看需换算到对应 UTC 日。',
    '性能按固定基线的稳健中位数及相对+绝对双阈值比较，单次异常仅待确认；不是统计显著性检验。',
    'Git 提交与脏状态来自本树只读查询；离线回放归档不绑定当前提交，版本未验证。',
    '自动复验只针对当轮异常且有界执行，保留初判与复验结果；复验通过不能抹除测试失败初判。',
    '缺测、不兼容、跳过、空结果、超时、未接入线别不作为恢复依据。',
    'W08 项目级 summary 与分线巡检语义隔离，不参与 W09 告警、也不授予合并或发行结论。',
    'W09 状态与报告仅包含脱敏别名、哈希与轮次键，不包含原始日志、路径、环境、账号或密钥。'
  ]);

  function w09Fail(message) {
    return w08Fail(message);
  }

  function w09HasOwn(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function w09ExactKeys(obj, keys) {
    if (!w08IsPlainObject(obj)) return false;
    var actual = Object.keys(obj).sort();
    var expected = keys.slice().sort();
    if (actual.length !== expected.length) return false;
    for (var i = 0; i < actual.length; i += 1) {
      if (actual[i] !== expected[i]) return false;
    }
    return true;
  }

  function w09Clone(value) {
    return JSON.parse(JSON.stringify(value));
  }

  function w09IsInt(value, min, max) {
    return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max;
  }

  function w09IsNumber(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }

  function w09IsDayString(value) {
    if (typeof value !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
    var ms = Date.parse(value + 'T00:00:00.000Z');
    return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value;
  }

  function w09UtcDay(iso) {
    if (typeof iso !== 'string') return null;
    var ms = Date.parse(iso);
    if (!Number.isFinite(ms)) return null;
    return new Date(ms).toISOString().slice(0, 10);
  }

  function w09GitVersionFromSignals(commit, dirty, capturedAt) {
    var at = w08IsIsoTimestamp(capturedAt) ? capturedAt : new Date(0).toISOString();
    if (typeof commit === 'string' && typeof dirty === 'boolean' &&
        (w08IsHash64(commit) || /^[0-9a-f]{40}$/.test(commit))) {
      return {
        source: 'git-worktree',
        gitAvailable: true,
        gitCommit: commit.toLowerCase(),
        gitDirty: dirty,
        capturedAt: at
      };
    }
    return {
      source: 'git-worktree-unavailable',
      gitAvailable: false,
      gitCommit: null,
      gitDirty: null,
      capturedAt: at
    };
  }

  function w09UnboundVersion(source) {
    return {
      source: source,
      gitAvailable: false,
      gitCommit: null,
      gitDirty: null,
      capturedAt: null
    };
  }

  function w09ValidateVersion(raw) {
    if (!w09ExactKeys(raw, ['source', 'gitAvailable', 'gitCommit', 'gitDirty', 'capturedAt'])) {
      return w09Fail('W09 版本信息字段无效');
    }
    if (W09_VERSION_SOURCES.indexOf(raw.source) === -1) return w09Fail('W09 版本来源无效');
    if (typeof raw.gitAvailable !== 'boolean' || typeof raw.gitDirty !== 'boolean' && raw.gitDirty !== null) {
      return w09Fail('W09 版本状态无效');
    }
    if (raw.gitCommit !== null && typeof raw.gitCommit !== 'string') return w09Fail('W09 版本提交无效');
    if (raw.capturedAt !== null && !w08IsIsoTimestamp(raw.capturedAt)) return w09Fail('W09 版本时间无效');
    if (raw.source === 'git-worktree') {
      if (raw.gitAvailable === true) {
        if (typeof raw.gitCommit !== 'string' || !(/^[0-9a-f]{40}$/.test(raw.gitCommit) || w08IsHash64(raw.gitCommit))) {
          return w09Fail('W09 Git 提交哈希无效');
        }
        if (typeof raw.gitDirty !== 'boolean' || raw.capturedAt === null) return w09Fail('W09 Git 脏状态或时间缺失');
      } else {
        if (raw.gitCommit !== null || raw.gitDirty !== null || raw.capturedAt === null) {
          return w09Fail('W09 不可用版本信息的字段不一致');
        }
      }
    } else if (raw.source === 'git-worktree-unavailable') {
      if (raw.gitAvailable !== false || raw.gitCommit !== null || raw.gitDirty !== null) {
        return w09Fail('W09 不可用版本信息的字段不一致');
      }
    } else {
      if (raw.gitAvailable !== false || raw.gitCommit !== null || raw.gitDirty !== null || raw.capturedAt !== null) {
        return w09Fail('W09 回放/合成版本信息不得绑定 Git 提交');
      }
    }
    return { ok: true, version: raw };
  }

  function w09CompareVersions(base, current) {
    var reasons = [];
    var caveats = [];
    if (!base || !current || base.source !== current.source) {
      reasons.push('version-source-changed');
    } else if (current.source === 'git-worktree') {
      if (base.gitCommit !== current.gitCommit) reasons.push('version-commit-changed');
      if (base.gitDirty !== current.gitDirty) reasons.push('version-dirty-changed');
    } else if (current.source === 'git-worktree-unavailable') {
      caveats.push('git-version-unavailable');
    } else if (current.source === 'replay-archive-unbound' || current.source === 'replay-synthetic-unbound') {
      caveats.push('git-version-unverified');
    } else if (current.source === 'synthetic-demo') {
      caveats.push('synthetic-demo');
    }
    return { compatible: reasons.length === 0, reasons: reasons, caveats: caveats };
  }

  function w09SameVersionIdentity(a, b) {
    if (!a || !b) return false;
    return a.source === b.source && a.gitAvailable === b.gitAvailable &&
      a.gitCommit === b.gitCommit && a.gitDirty === b.gitDirty;
  }

  function w09IsCleanGitVersion(version) {
    return !!version && version.source === 'git-worktree' && version.gitAvailable === true &&
      version.gitDirty === false && typeof version.gitCommit === 'string' &&
      (/^[0-9a-f]{40}$/.test(version.gitCommit) || w08IsHash64(version.gitCommit));
  }

  function w09RunVersionCompatibility(state, run) {
    if (!state.baseline) return { compatible: true, crossCommit: false, reasons: [], caveats: [] };
    if (state.baseline.status === 'fixed' && run.gaps && run.gaps.indexOf('cross-commit-baseline') !== -1 &&
        w09IsCleanGitVersion(state.baseline.version) && w09IsCleanGitVersion(run.version)) {
      return {
        compatible: true,
        crossCommit: run.version.gitCommit !== state.baseline.version.gitCommit,
        reasons: [],
        caveats: []
      };
    }
    var cmp = w09CompareVersions(state.baseline.version, run.version);
    cmp.crossCommit = false;
    return cmp;
  }

  function w09RunLineContextReasons(lineSnap, baselineLine) {
    if (!baselineLine || !lineSnap || lineSnap.sourceType === 'unavailable' || lineSnap.status === 'not-run') return [];
    return w08ContextReasons([baselineLine, lineSnap]);
  }

  function w09VersionLabel(version) {
    if (!version) return '未记录版本';
    if (version.source === 'git-worktree' && version.gitAvailable) {
      return 'Git ' + version.gitCommit.slice(0, 12) + ' · ' + (version.gitDirty ? '工作树脏' : '工作树干净');
    }
    if (version.source === 'git-worktree-unavailable' || version.source === 'git-worktree') return 'Git 版本不可用（未伪造提交）';
    if (version.source === 'replay-archive-unbound') return '回放归档未绑定提交（版本未验证）';
    if (version.source === 'replay-synthetic-unbound') return '合成归档回放（版本未验证）';
    if (version.source === 'synthetic-demo') return '合成演示时间线（非真实版本）';
    return '未知版本';
  }

  function w09ValidateCollectionQuality(raw) {
    if (!w09ExactKeys(raw, ['status', 'passed', 'issues'])) return w09Fail('W09 采集质量字段无效');
    if (['passed', 'failed', 'incomplete', 'skipped', 'no-tests', 'replay', 'simulated'].indexOf(raw.status) === -1) {
      return w09Fail('W09 采集质量状态无效');
    }
    if (typeof raw.passed !== 'boolean') return w09Fail('W09 采集质量通过标记无效');
    var shouldPass = raw.status === 'passed' || raw.status === 'replay' || raw.status === 'simulated';
    if (raw.passed !== shouldPass) return w09Fail('W09 采集质量通过标记不一致');
    if (!Array.isArray(raw.issues) || raw.issues.length > 24) return w09Fail('W09 采集质量问题列表无效');
    for (var i = 0; i < raw.issues.length; i += 1) {
      if (typeof raw.issues[i] !== 'string' || !/^[A-Za-z0-9-]{1,48}(?::[a-z0-9-]{1,32})?$/.test(raw.issues[i])) {
        return w09Fail('W09 采集质量问题代码无效');
      }
    }
    return { ok: true, quality: raw };
  }

  function w09CollectionQualityLabel(quality) {
    if (!quality) return '未记录采集质量';
    var labels = {
      passed: '采集质量通过',
      failed: '存在实际失败',
      incomplete: '采集不完整/超时或输出不完整',
      skipped: '存在跳过',
      'no-tests': '无测试结果',
      replay: '离线回放（未执行）',
      simulated: '合成演示数据（非执行）'
    };
    return labels[quality.status] || '采集质量未知';
  }

  function w09ValidateRun(raw) {
    if (!w09ExactKeys(raw, ['roundKey', 'kind', 'parentRoundKey', 'generatedAt', 'day', 'sourceHash', 'version', 'executed', 'synthetic', 'collectionQuality', 'knownGaps', 'gaps'])) {
      return w09Fail('W09 轮次元数据字段无效');
    }
    if (!w08IsHash64(raw.roundKey) || !w08IsHash64(raw.sourceHash)) return w09Fail('W09 轮次哈希无效');
    if (['initial', 'replay', 'retest'].indexOf(raw.kind) === -1) return w09Fail('W09 轮次类型无效');
    if (raw.kind === 'retest') {
      if (!w08IsHash64(raw.parentRoundKey)) return w09Fail('W09 复验父轮次无效');
    } else if (raw.parentRoundKey !== null) {
      return w09Fail('W09 非复验轮次不得指定父轮次');
    }
    if (!w08IsIsoTimestamp(raw.generatedAt)) return w09Fail('W09 轮次时间无效');
    if (!w09IsDayString(raw.day) || raw.day !== w09UtcDay(raw.generatedAt)) return w09Fail('W09 轮次日期必须为 UTC 日期');
    if (typeof raw.executed !== 'boolean' || typeof raw.synthetic !== 'boolean') return w09Fail('W09 轮次执行标记无效');
    var version = w09ValidateVersion(raw.version);
    if (!version.ok) return version;
    var quality = w09ValidateCollectionQuality(raw.collectionQuality);
    if (!quality.ok) return quality;
    if (!Array.isArray(raw.knownGaps) || raw.knownGaps.length > 4) return w09Fail('W09 已知缺口列表无效');
    for (var i = 0; i < raw.knownGaps.length; i += 1) {
      if (['V', 'T', 'D', 'W'].indexOf(raw.knownGaps[i]) === -1) return w09Fail('W09 已知缺口线别无效');
      if (i > 0 && raw.knownGaps[i - 1] >= raw.knownGaps[i]) return w09Fail('W09 已知缺口列表必须有序且唯一');
    }
    if (!Array.isArray(raw.gaps) || raw.gaps.length > 16) return w09Fail('W09 轮次缺口列表无效');
    for (var gi = 0; gi < raw.gaps.length; gi += 1) {
      if (W09_GAP_CODES_LIST.indexOf(raw.gaps[gi]) === -1) return w09Fail('W09 轮次缺口代码无效');
      if (gi > 0 && raw.gaps[gi - 1] >= raw.gaps[gi]) return w09Fail('W09 轮次缺口列表必须有序且唯一');
    }
    if (raw.synthetic) {
      if (raw.version.source !== 'synthetic-demo' && raw.version.source !== 'replay-synthetic-unbound') {
        return w09Fail('W09 合成轮次版本来源无效');
      }
      if (raw.executed !== false) return w09Fail('W09 合成演示不得标记为实际执行');
    } else if (raw.executed === true) {
      if (raw.kind !== 'initial' && raw.kind !== 'retest') return w09Fail('W09 回放轮次不得标记为真实执行');
      if (raw.version.source !== 'git-worktree' && raw.version.source !== 'git-worktree-unavailable') {
        return w09Fail('W09 真实执行轮次必须记录本树 Git 版本信息');
      }
    }
    return { ok: true, run: raw };
  }

  function w09ValidateReasonCodes(raw) {
    if (!Array.isArray(raw) || raw.length > 16) return w09Fail('W09 原因代码列表无效');
    for (var i = 0; i < raw.length; i += 1) {
      if (typeof raw[i] !== 'string' || !/^[a-z][a-z0-9-]{1,40}$/.test(raw[i])) return w09Fail('W09 原因代码无效');
    }
    return { ok: true };
  }

  function w09ValidateInitialJudgement(raw) {
    if (!w09ExactKeys(raw, ['roundKey', 'day', 'at', 'execution', 'executed', 'synthetic', 'category', 'state', 'reasonCodes', 'durationMs', 'baselineMedianMs', 'baselineSamples', 'thresholdPct', 'thresholdAbsMs'])) {
      return w09Fail('W09 初判字段无效');
    }
    if (!w08IsHash64(raw.roundKey) || !w09IsDayString(raw.day) || !w08IsIsoTimestamp(raw.at)) return w09Fail('W09 初判轮次或时间无效');
    if (W09_RETEST_EXECUTIONS.indexOf(raw.execution) === -1) return w09Fail('W09 初判执行来源无效');
    if (typeof raw.executed !== 'boolean' || typeof raw.synthetic !== 'boolean') return w09Fail('W09 初判执行标记无效');
    if (raw.executed !== (raw.execution === 'actual-w07')) return w09Fail('W09 初判执行标记不一致');
    if (raw.synthetic !== (raw.execution === 'simulated-demo')) return w09Fail('W09 初判合成标记不一致');
    if (W09_CLASSIFICATIONS.indexOf(raw.category) === -1) return w09Fail('W09 初判分类无效');
    if (typeof raw.state !== 'string' || !/^[a-z][a-z0-9-]{1,31}$/.test(raw.state)) return w09Fail('W09 初判状态无效');
    var reasons = w09ValidateReasonCodes(raw.reasonCodes);
    if (!reasons.ok) return reasons;
    if (raw.durationMs !== null && (!w09IsNumber(raw.durationMs) || raw.durationMs < 0)) return w09Fail('W09 初判耗时无效');
    if (raw.baselineMedianMs !== null && (!w09IsNumber(raw.baselineMedianMs) || raw.baselineMedianMs <= 0)) return w09Fail('W09 初判基线耗时无效');
    if (raw.baselineSamples !== null && !w09IsInt(raw.baselineSamples, 0, 1000)) return w09Fail('W09 初判基线样本数无效');
    if (raw.thresholdPct !== null && (!w09IsNumber(raw.thresholdPct) || raw.thresholdPct <= 0)) return w09Fail('W09 初判阈值百分比无效');
    if (raw.thresholdAbsMs !== null && (!w09IsNumber(raw.thresholdAbsMs) || raw.thresholdAbsMs <= 0)) return w09Fail('W09 初判阈值绝对耗时无效');
    return { ok: true, judgement: raw };
  }

  function w09ValidateRetest(raw) {
    if (!w09ExactKeys(raw, ['roundKey', 'parentRoundKey', 'day', 'at', 'execution', 'executed', 'synthetic', 'outcome', 'state', 'durationMs', 'baselineMedianMs', 'reasonCodes'])) {
      return w09Fail('W09 复验记录字段无效');
    }
    if (!w08IsHash64(raw.roundKey) || !w08IsHash64(raw.parentRoundKey) || !w09IsDayString(raw.day) || !w08IsIsoTimestamp(raw.at)) {
      return w09Fail('W09 复验轮次或时间无效');
    }
    if (W09_RETEST_EXECUTIONS.indexOf(raw.execution) === -1) return w09Fail('W09 复验执行来源无效');
    if (W09_RETEST_OUTCOMES.indexOf(raw.outcome) === -1) return w09Fail('W09 复验结论无效');
    if (typeof raw.executed !== 'boolean' || typeof raw.synthetic !== 'boolean') return w09Fail('W09 复验执行标记无效');
    if (raw.executed !== (raw.execution === 'actual-w07')) return w09Fail('W09 复验执行标记不一致');
    if (raw.synthetic && raw.execution !== 'simulated-demo' && raw.execution !== 'replay-evidence') return w09Fail('W09 复验合成标记不一致');
    if (typeof raw.state !== 'string' || !/^[a-z][a-z0-9-]{1,31}$/.test(raw.state)) return w09Fail('W09 复验状态无效');
    if (raw.durationMs !== null && (!w09IsNumber(raw.durationMs) || raw.durationMs < 0)) return w09Fail('W09 复验耗时无效');
    if (raw.baselineMedianMs !== null && (!w09IsNumber(raw.baselineMedianMs) || raw.baselineMedianMs <= 0)) return w09Fail('W09 复验基线耗时无效');
    var reasons = w09ValidateReasonCodes(raw.reasonCodes);
    if (!reasons.ok) return reasons;
    return { ok: true, retest: raw };
  }

  function w09ValidateEvidenceRef(raw) {
    if (!w09ExactKeys(raw, ['roundKey', 'day', 'role', 'line', 'targetAlias', 'testAlias', 'sourceHash', 'state', 'failureRef', 'logRef'])) {
      return w09Fail('W09 证据引用字段无效');
    }
    if (!w08IsHash64(raw.roundKey) || !w09IsDayString(raw.day) || !w08IsHash64(raw.sourceHash)) return w09Fail('W09 证据引用哈希或日期无效');
    if (['initial', 'observed', 'recovered', 'gap', 'compatibility'].indexOf(raw.role) === -1) return w09Fail('W09 证据引用角色无效');
    if (['A', 'R', 'H', 'iOS', 'ALL'].indexOf(raw.line) === -1) return w09Fail('W09 证据引用线别无效');
    if (raw.targetAlias !== null && (typeof raw.targetAlias !== 'string' || !/^目标-[A-Za-z]+-[0-9A-F]{6}$/.test(raw.targetAlias))) return w09Fail('W09 证据目标别名无效');
    if (raw.testAlias !== null && (typeof raw.testAlias !== 'string' || !/^检查项-[A-Za-z]+-[0-9A-F]{6}$/.test(raw.testAlias))) return w09Fail('W09 证据测试别名无效');
    if (raw.line === 'ALL' && (raw.targetAlias !== null || raw.testAlias !== null)) return w09Fail('W09 全工程证据不得含别名');
    if (typeof raw.state !== 'string' || !/^[a-z][a-z0-9-]{0,31}$/.test(raw.state)) return w09Fail('W09 证据状态无效');
    if (raw.failureRef !== null && (typeof raw.failureRef !== 'string' || !/^失败-[0-9A-F]{8}$/.test(raw.failureRef))) return w09Fail('W09 证据失败引用无效');
    if (raw.logRef !== null && (typeof raw.logRef !== 'string' || !/^日志-[0-9A-F]{8}$/.test(raw.logRef))) return w09Fail('W09 证据日志引用无效');
    return { ok: true, ref: raw };
  }

  function w09ValidateAlert(raw) {
    if (!w09ExactKeys(raw, ['alertId', 'identityKey', 'type', 'line', 'targetKey', 'targetAlias', 'testKey', 'testAlias', 'status', 'firstSeenAt', 'lastSeenAt', 'firstSeenDay', 'lastSeenDay', 'occurrences', 'confirmationCount', 'confirmed', 'transientNoise', 'requiresFollowUp', 'recoveredAt', 'recoveredDay', 'recoveredRunKey', 'recurrenceCount', 'classification', 'currentState', 'blockedByGap', 'lastGapReason', 'initialJudgement', 'retests', 'retestSummary', 'evidenceRefs', 'updatedAt', 'updatedDay', 'demo', 'excludedFromReal'])) {
      return w09Fail('W09 告警字段无效');
    }
    if (typeof raw.alertId !== 'string' || !/^告警-(?:ALL|[A-Za-z]+)-[0-9A-F]{8}$/.test(raw.alertId)) return w09Fail('W09 告警标识无效');
    if (!w08IsHash64(raw.identityKey)) return w09Fail('W09 告警身份键无效');
    if (W09_ALERT_TYPES.indexOf(raw.type) === -1) return w09Fail('W09 告警类型无效');
    if (['A', 'R', 'H', 'iOS', 'ALL'].indexOf(raw.line) === -1) return w09Fail('W09 告警线别无效');
    if (raw.targetKey !== null && !w08IsHash64(raw.targetKey)) return w09Fail('W09 告警目标键无效');
    if (raw.testKey !== null && !w08IsHash64(raw.testKey)) return w09Fail('W09 告警测试键无效');
    if (raw.targetAlias !== null && (typeof raw.targetAlias !== 'string' || !/^目标-[A-Za-z]+-[0-9A-F]{6}$/.test(raw.targetAlias))) return w09Fail('W09 告警目标别名无效');
    if (raw.testAlias !== null && (typeof raw.testAlias !== 'string' || !/^检查项-[A-Za-z]+-[0-9A-F]{6}$/.test(raw.testAlias))) return w09Fail('W09 告警测试别名无效');
    if ((raw.type === 'failure' || raw.type === 'slowdown') && (raw.line === 'ALL' || raw.targetKey === null || raw.testKey === null || raw.targetAlias === null || raw.testAlias === null)) {
      return w09Fail('W09 失败/性能告警必须绑定线、目标和测试稳定身份');
    }
    if (raw.type === 'coverage_missing' && raw.line === 'ALL') return w09Fail('W09 覆盖告警线别无效');
    if (raw.type === 'compatibility' && raw.line === 'ALL' && (raw.targetKey !== null || raw.testKey !== null || raw.targetAlias !== null || raw.testAlias !== null)) {
      return w09Fail('W09 版本兼容告警不得绑定线别目标');
    }
    if (W09_STATUSES.indexOf(raw.status) === -1) return w09Fail('W09 告警状态无效');
    if (!w08IsIsoTimestamp(raw.firstSeenAt) || !w08IsIsoTimestamp(raw.lastSeenAt) || !w08IsIsoTimestamp(raw.updatedAt)) return w09Fail('W09 告警时间无效');
    if (!w09IsDayString(raw.firstSeenDay) || !w09IsDayString(raw.lastSeenDay) || !w09IsDayString(raw.updatedDay)) return w09Fail('W09 告警 UTC 日期无效');
    if (raw.firstSeenDay !== w09UtcDay(raw.firstSeenAt) || raw.lastSeenDay !== w09UtcDay(raw.lastSeenAt) || raw.updatedDay !== w09UtcDay(raw.updatedAt)) return w09Fail('W09 告警日期与时间不一致');
    if (raw.lastSeenAt < raw.firstSeenAt || raw.updatedAt < raw.firstSeenAt) return w09Fail('W09 告警时间顺序无效');
    if (!w09IsInt(raw.occurrences, 1, 100000)) return w09Fail('W09 告警出现次数无效');
    if (!w09IsInt(raw.confirmationCount, 1, 100000)) return w09Fail('W09 告警确认次数无效');
    if (typeof raw.confirmed !== 'boolean' || typeof raw.transientNoise !== 'boolean' || typeof raw.requiresFollowUp !== 'boolean' || typeof raw.blockedByGap !== 'boolean') {
      return w09Fail('W09 告警布尔标记无效');
    }
    if (raw.confirmed !== (raw.confirmationCount >= W09_RULES.confirmSamples)) return w09Fail('W09 告警确认标记不一致');
    if (raw.requiresFollowUp !== (raw.status !== 'recovered')) return w09Fail('W09 告警跟进标记与状态不一致');
    if (raw.status === 'recovered') {
      if (!w08IsIsoTimestamp(raw.recoveredAt) || !w09IsDayString(raw.recoveredDay) || !w08IsHash64(raw.recoveredRunKey) || raw.recoveredDay !== w09UtcDay(raw.recoveredAt)) {
        return w09Fail('W09 已恢复告警缺少有效恢复引用');
      }
      if (raw.recoveredAt < raw.lastSeenAt || raw.recoveredAt < raw.firstSeenAt) return w09Fail('W09 告警恢复时间顺序无效');
    } else if (raw.recoveredAt !== null || raw.recoveredDay !== null || raw.recoveredRunKey !== null) {
      return w09Fail('W09 未恢复告警不得含恢复引用');
    }
    if (!w09IsInt(raw.recurrenceCount, 0, 100000)) return w09Fail('W09 告警复发次数无效');
    if (W09_CLASSIFICATIONS.indexOf(raw.classification) === -1) return w09Fail('W09 告警分类无效');
    if (typeof raw.currentState !== 'string' || !/^[a-z][a-z0-9-]{0,31}$/.test(raw.currentState)) return w09Fail('W09 告警当前状态无效');
    if (raw.lastGapReason !== null && W09_GAP_CODES_LIST.indexOf(raw.lastGapReason) === -1 && !/^[a-z][a-z0-9-]{1,40}$/.test(raw.lastGapReason)) {
      return w09Fail('W09 告警阻塞原因无效');
    }
    if (raw.blockedByGap === false && raw.lastGapReason !== null) return w09Fail('W09 告警阻塞标记不一致');
    var initial = w09ValidateInitialJudgement(raw.initialJudgement);
    if (!initial.ok) return initial;
    if (!Array.isArray(raw.retests) || raw.retests.length > W09_MAX_RETESTS_PER_ALERT) return w09Fail('W09 告警复验列表无效');
    var summary = { total: raw.retests.length, stillAnomalous: 0, notReproduced: 0, inconclusive: 0, incompatible: 0 };
    for (var i = 0; i < raw.retests.length; i += 1) {
      var rt = w09ValidateRetest(raw.retests[i]);
      if (!rt.ok) return rt;
      if (raw.retests[i].outcome === 'still-anomalous') summary.stillAnomalous += 1;
      else if (raw.retests[i].outcome === 'not-reproduced') summary.notReproduced += 1;
      else if (raw.retests[i].outcome === 'inconclusive') summary.inconclusive += 1;
      else summary.incompatible += 1;
    }
    if (!w09ExactKeys(raw.retestSummary, ['total', 'stillAnomalous', 'notReproduced', 'inconclusive', 'incompatible'])) return w09Fail('W09 复验摘要字段无效');
    if (raw.retestSummary.total !== summary.total || raw.retestSummary.stillAnomalous !== summary.stillAnomalous ||
        raw.retestSummary.notReproduced !== summary.notReproduced || raw.retestSummary.inconclusive !== summary.inconclusive ||
        raw.retestSummary.incompatible !== summary.incompatible) return w09Fail('W09 复验摘要与记录不一致');
    if (!Array.isArray(raw.evidenceRefs) || raw.evidenceRefs.length < 1 || raw.evidenceRefs.length > 8) return w09Fail('W09 告警证据引用列表无效');
    for (var ei = 0; ei < raw.evidenceRefs.length; ei += 1) {
      var ev = w09ValidateEvidenceRef(raw.evidenceRefs[ei]);
      if (!ev.ok) return ev;
      if (raw.evidenceRefs[ei].line !== raw.line && raw.line !== 'ALL') return w09Fail('W09 证据引用线别与告警不一致');
    }
    if (typeof raw.demo !== 'boolean' || typeof raw.excludedFromReal !== 'boolean' || raw.demo !== raw.excludedFromReal) return w09Fail('W09 合成演示标记无效');
    if (raw.demo && !initial.judgement.synthetic && !raw.retests.every(function (r) { return r.synthetic; })) return w09Fail('W09 合成演示告警记录不一致');
    return { ok: true, alert: raw };
  }

  function w09AlertMutableSnapshot(alert) {
    return {
      status: alert.status,
      occurrences: alert.occurrences,
      confirmationCount: alert.confirmationCount,
      confirmed: alert.confirmed,
      transientNoise: alert.transientNoise,
      requiresFollowUp: alert.requiresFollowUp,
      recoveredAt: alert.recoveredAt,
      recoveredDay: alert.recoveredDay,
      recoveredRunKey: alert.recoveredRunKey,
      recurrenceCount: alert.recurrenceCount,
      classification: alert.classification,
      currentState: alert.currentState,
      blockedByGap: alert.blockedByGap,
      lastGapReason: alert.lastGapReason,
      lastSeenAt: alert.lastSeenAt,
      lastSeenDay: alert.lastSeenDay,
      updatedAt: alert.updatedAt,
      updatedDay: alert.updatedDay
    };
  }

  function w09ValidateAlertSnapshot(raw) {
    var keys = ['status', 'occurrences', 'confirmationCount', 'confirmed', 'transientNoise', 'requiresFollowUp', 'recoveredAt', 'recoveredDay', 'recoveredRunKey', 'recurrenceCount', 'classification', 'currentState', 'blockedByGap', 'lastGapReason', 'lastSeenAt', 'lastSeenDay', 'updatedAt', 'updatedDay'];
    if (!w09ExactKeys(raw, keys)) return w09Fail('W09 事件告警快照字段无效');
    if (W09_STATUSES.indexOf(raw.status) === -1) return w09Fail('W09 事件告警快照状态无效');
    if (!w09IsInt(raw.occurrences, 1, 100000) || !w09IsInt(raw.confirmationCount, 1, 100000) || !w09IsInt(raw.recurrenceCount, 0, 100000)) {
      return w09Fail('W09 事件告警快照计数无效');
    }
    if (typeof raw.confirmed !== 'boolean' || typeof raw.transientNoise !== 'boolean' || typeof raw.requiresFollowUp !== 'boolean' || typeof raw.blockedByGap !== 'boolean') {
      return w09Fail('W09 事件告警快照布尔标记无效');
    }
    if (raw.confirmed !== (raw.confirmationCount >= W09_RULES.confirmSamples)) return w09Fail('W09 事件告警快照确认标记不一致');
    if (raw.requiresFollowUp !== (raw.status !== 'recovered')) return w09Fail('W09 事件告警快照跟进标记不一致');
    if (!w08IsIsoTimestamp(raw.lastSeenAt) || !w08IsIsoTimestamp(raw.updatedAt) || !w09IsDayString(raw.lastSeenDay) || !w09IsDayString(raw.updatedDay)) {
      return w09Fail('W09 事件告警快照时间无效');
    }
    if (raw.lastSeenDay !== w09UtcDay(raw.lastSeenAt) || raw.updatedDay !== w09UtcDay(raw.updatedAt)) return w09Fail('W09 事件告警快照日期不一致');
    if (raw.updatedAt < raw.lastSeenAt) return w09Fail('W09 事件告警快照时间顺序无效');
    if (raw.status === 'recovered') {
      if (!w08IsIsoTimestamp(raw.recoveredAt) || !w09IsDayString(raw.recoveredDay) || !w08IsHash64(raw.recoveredRunKey) ||
          raw.recoveredDay !== w09UtcDay(raw.recoveredAt) || raw.recoveredAt < raw.lastSeenAt) {
        return w09Fail('W09 事件告警快照恢复引用无效');
      }
    } else if (raw.recoveredAt !== null || raw.recoveredDay !== null || raw.recoveredRunKey !== null) {
      return w09Fail('W09 事件告警快照未恢复状态不得含恢复引用');
    }
    if (W09_CLASSIFICATIONS.indexOf(raw.classification) === -1) return w09Fail('W09 事件告警快照分类无效');
    if (typeof raw.currentState !== 'string' || !/^[a-z][a-z0-9-]{0,31}$/.test(raw.currentState)) return w09Fail('W09 事件告警快照当前状态无效');
    if (raw.lastGapReason !== null && W09_GAP_CODES_LIST.indexOf(raw.lastGapReason) === -1 && !/^[a-z][a-z0-9-]{1,40}$/.test(raw.lastGapReason)) {
      return w09Fail('W09 事件告警快照阻塞原因无效');
    }
    if (raw.blockedByGap === false && raw.lastGapReason !== null) return w09Fail('W09 事件告警快照阻塞标记不一致');
    return { ok: true, snapshot: raw };
  }

  function w09ValidateEventTransition(raw) {
    return raw === 'created' || raw === 'observed' || raw === 'recovered' || raw === 'recurrence' || raw === 'retest' || raw === 'blocked';
  }

  function w09ValidateEvent(raw) {
    var legacyKeys = ['seq', 'eventKey', 'day', 'at', 'alertId', 'type', 'transition', 'fromStatus', 'toStatus', 'roundKey', 'parentRoundKey', 'outcome', 'execution'];
    var extendedKeys = legacyKeys.concat(['snapshot', 'evidenceRef', 'retest']);
    var legacy = w09ExactKeys(raw, legacyKeys);
    if (!legacy && !w09ExactKeys(raw, extendedKeys)) return w09Fail('W09 事件字段无效');
    if (!w09IsInt(raw.seq, 1, 1000000)) return w09Fail('W09 事件序号无效');
    if (!w08IsHash64(raw.eventKey)) return w09Fail('W09 事件键无效');
    if (!w09IsDayString(raw.day) || !w08IsIsoTimestamp(raw.at) || raw.day !== w09UtcDay(raw.at)) return w09Fail('W09 事件 UTC 日期无效');
    if (typeof raw.alertId !== 'string' || !/^告警-(?:ALL|[A-Za-z]+)-[0-9A-F]{8}$/.test(raw.alertId)) return w09Fail('W09 事件告警标识无效');
    if (W09_ALERT_TYPES.indexOf(raw.type) === -1) return w09Fail('W09 事件类型无效');
    if (!w09ValidateEventTransition(raw.transition)) return w09Fail('W09 事件转换无效');
    var statuses = W09_STATUSES.concat([null]);
    if (statuses.indexOf(raw.fromStatus) === -1 || W09_STATUSES.indexOf(raw.toStatus) === -1) return w09Fail('W09 事件状态无效');
    if (!w08IsHash64(raw.roundKey)) return w09Fail('W09 事件轮次键无效');
    if (raw.parentRoundKey !== null && !w08IsHash64(raw.parentRoundKey)) return w09Fail('W09 事件父轮次无效');
    if (raw.transition === 'retest') {
      if (raw.parentRoundKey === null || W09_RETEST_OUTCOMES.indexOf(raw.outcome) === -1 || W09_RETEST_EXECUTIONS.indexOf(raw.execution) === -1) {
        return w09Fail('W09 复验事件字段不一致');
      }
    } else if (raw.outcome !== null || raw.parentRoundKey !== null ||
               (raw.execution !== null && W09_RETEST_EXECUTIONS.indexOf(raw.execution) === -1)) {
      return w09Fail('W09 非复验事件字段无效');
    }
    if (raw.transition === 'blocked') {
      if (raw.fromStatus === null || raw.fromStatus !== raw.toStatus) return w09Fail('W09 阻塞事件状态必须保持不变');
    }
    if (!legacy) {
      if (raw.snapshot === null) return w09Fail('W09 扩展事件缺少告警快照');
      var snap = w09ValidateAlertSnapshot(raw.snapshot);
      if (!snap.ok) return snap;
      if (raw.evidenceRef !== null) {
        var ev = w09ValidateEvidenceRef(raw.evidenceRef);
        if (!ev.ok) return ev;
      }
      if (raw.retest !== null) {
        var rt = w09ValidateRetest(raw.retest);
        if (!rt.ok) return rt;
      }
      if (raw.transition === 'retest' && raw.retest === null) return w09Fail('W09 复验事件缺少复验记录');
      if (raw.transition !== 'retest' && raw.retest !== null) return w09Fail('W09 非复验事件不得含复验记录');
    }
    return { ok: true, event: raw };
  }

  function w09ValidateBaseline(raw, runs) {
    if (raw === null) return { ok: true, baseline: null };
    if (!w09ExactKeys(raw, ['status', 'runKeys', 'referenceRunKey', 'startedAt', 'fixedAt', 'version'])) return w09Fail('W09 基线字段无效');
    if (raw.status !== 'collecting' && raw.status !== 'fixed') return w09Fail('W09 基线状态无效');
    if (!Array.isArray(raw.runKeys) || raw.runKeys.length < 1 || raw.runKeys.length > W09_RULES.baselineRuns) return w09Fail('W09 基线样本列表无效');
    if (raw.status === 'fixed' && raw.runKeys.length !== W09_RULES.baselineRuns) return w09Fail('W09 固定基线样本数不足');
    var seenBaseKey = Object.create(null);
    for (var i = 0; i < raw.runKeys.length; i += 1) {
      if (!w08IsHash64(raw.runKeys[i])) return w09Fail('W09 基线轮次键无效');
      if (seenBaseKey[raw.runKeys[i]]) return w09Fail('W09 基线轮次键重复');
      seenBaseKey[raw.runKeys[i]] = true;
    }
    if (raw.referenceRunKey !== raw.runKeys[0]) return w09Fail('W09 基线参考轮次不一致');
    if (!w08IsIsoTimestamp(raw.startedAt)) return w09Fail('W09 基线开始时间无效');
    if (raw.status === 'fixed') {
      if (!w08IsIsoTimestamp(raw.fixedAt) || raw.fixedAt < raw.startedAt) return w09Fail('W09 固定基线时间无效');
    } else if (raw.fixedAt !== null) {
      return w09Fail('W09 未固定基线不得含固定时间');
    }
    var ver = w09ValidateVersion(raw.version);
    if (!ver.ok) return ver;
    if (Array.isArray(runs)) {
      for (var k = 0; k < raw.runKeys.length; k += 1) {
        var found = null;
        for (var ri = 0; ri < runs.length; ri += 1) {
          if (runs[ri].roundKey === raw.runKeys[k]) { found = runs[ri]; break; }
        }
        if (!found || found.kind === 'retest') return w09Fail('W09 基线轮次缺失或不是巡检轮次');
        if (found.version.source !== raw.version.source || found.version.gitAvailable !== raw.version.gitAvailable ||
            found.version.gitCommit !== raw.version.gitCommit || found.version.gitDirty !== raw.version.gitDirty) {
          return w09Fail('W09 基线版本与样本轮次不一致');
        }
      }
    }
    return { ok: true, baseline: raw };
  }

  function w09ValidateState(raw) {
    if (typeof raw === 'string') {
      if (utf8ByteLength(raw) > W09_MAX_STATE_BYTES) return w09Fail('W09 状态超过容量上限');
      var parsed;
      try { parsed = JSON.parse(raw.charCodeAt(0) === 0xfeff ? raw.slice(1) : raw); } catch (error) {
        return w09Fail('W09 状态不是有效 JSON');
      }
      raw = parsed;
    }
    if (!w09ExactKeys(raw, ['format', 'formatVersion', 'generatedAt', 'rules', 'sourceMode', 'synthetic', 'timezone', 'baseline', 'runs', 'archive', 'alerts', 'events', 'counters', 'lastDay'])) {
      return w09Fail('W09 状态字段无效（须为受支持的 W09 巡检状态）');
    }
    if (raw.format !== W09_STATE_FORMAT || raw.formatVersion !== W09_STATE_VERSION) return w09Fail('W09 状态格式或版本不受支持');
    if (!w08IsIsoTimestamp(raw.generatedAt)) return w09Fail('W09 状态时间无效');
    if (!w09ExactKeys(raw.rules, ['rulesVersion', 'baselineRuns', 'minBaselineSamples', 'slowdownPct', 'slowdownAbsMs', 'confirmSamples', 'maxRetests', 'maxRuns', 'maxAlerts', 'maxEvents', 'timezone'])) {
      return w09Fail('W09 规则字段无效');
    }
    if (canonicalStringify(raw.rules) !== canonicalStringify(W09_RULES)) return w09Fail('W09 规则版本不一致');
    if (raw.sourceMode !== 'redacted-local' && raw.sourceMode !== 'synthetic') return w09Fail('W09 数据来源模式无效');
    if (typeof raw.synthetic !== 'boolean' || raw.synthetic !== (raw.sourceMode === 'synthetic')) return w09Fail('W09 合成与实测标记必须一致隔离');
    if (raw.timezone !== 'UTC') return w09Fail('W09 时区必须为 UTC');
    if (raw.lastDay !== null && !w09IsDayString(raw.lastDay)) return w09Fail('W09 最新日期无效');
    var archive = w08ValidateArchive(raw.archive);
    if (!archive.ok) return w09Fail('W09 嵌入式脱敏档案校验失败');
    var archiveRoundMap = Object.create(null);
    archive.archive.rounds.forEach(function (round) { archiveRoundMap[round.roundKey] = round; });
    if (archive.archive.projectSummary !== null || archive.archive.targetCommit !== null) {
      return w09Fail('W09 状态不得嵌入 W08 项目 summary 或合并目标提交（语义隔离）');
    }
    if (!Array.isArray(raw.runs) || raw.runs.length > W09_RULES.maxRuns) return w09Fail('W09 轮次列表超过容量上限');
    if (raw.runs.length !== archive.archive.rounds.length) return w09Fail('W09 轮次元数据与档案轮次数不一致');
    var runMap = Object.create(null);
    for (var ri = 0; ri < raw.runs.length; ri += 1) {
      var rv = w09ValidateRun(raw.runs[ri]);
      if (!rv.ok) return rv;
      if (raw.runs[ri].roundKey !== archive.archive.rounds[ri].roundKey) return w09Fail('W09 轮次顺序与档案轮次不一致');
      var round = archiveRoundMap[raw.runs[ri].roundKey];
      if (!round) return w09Fail('W09 轮次元数据缺少对应档案轮次');
      if (round.sourceHash !== raw.runs[ri].sourceHash) return w09Fail('W09 轮次来源哈希不一致');
      if (round.generatedAt !== raw.runs[ri].generatedAt) return w09Fail('W09 轮次时间与档案不一致');
      if (raw.runs[ri].synthetic !== (round.sourceType === 'synthetic')) return w09Fail('W09 轮次合成标记与档案来源不一致');
      if (raw.runs[ri].synthetic !== raw.synthetic) return w09Fail('W09 状态禁止混入合成与实测轮次');
      if (raw.runs[ri].executed && (round.sourceType === 'synthetic' || raw.runs[ri].synthetic)) return w09Fail('W09 合成轮次不得标记实际执行');
      if (raw.runs[ri].kind === 'retest' && raw.runs[ri].parentRoundKey) {
        var parentRun = null;
        for (var rj = 0; rj < raw.runs.length; rj += 1) {
          if (raw.runs[rj].roundKey === raw.runs[ri].parentRoundKey) { parentRun = raw.runs[rj]; break; }
        }
        if (!parentRun || parentRun.kind === 'retest') return w09Fail('W09 复验父轮次必须为巡检轮次');
        if (raw.runs[ri].generatedAt < parentRun.generatedAt) return w09Fail('W09 复验时间早于初判轮次');
      }
      if (runMap[raw.runs[ri].roundKey]) return w09Fail('W09 轮次元数据重复');
      runMap[raw.runs[ri].roundKey] = raw.runs[ri];
    }
    for (var rk = 0; rk < archive.archive.rounds.length; rk += 1) {
      if (!runMap[archive.archive.rounds[rk].roundKey]) return w09Fail('W09 档案轮次缺少元数据');
    }
    var baseline = w09ValidateBaseline(raw.baseline, raw.runs);
    if (!baseline.ok) return baseline;
    if (!Array.isArray(raw.alerts) || raw.alerts.length > W09_RULES.maxAlerts) return w09Fail('W09 告警列表超过容量上限');
    var alertIds = Object.create(null);
    for (var ai = 0; ai < raw.alerts.length; ai += 1) {
      var av = w09ValidateAlert(raw.alerts[ai]);
      if (!av.ok) return av;
      if (alertIds[raw.alerts[ai].alertId]) return w09Fail('W09 告警标识重复');
      alertIds[raw.alerts[ai].alertId] = true;
      if (raw.alerts[ai].demo !== raw.synthetic) return w09Fail('W09 告警合成标记与状态不一致');
      var expectedIdentity = w08Sha256('w09-alert-v1\u0000' + raw.alerts[ai].type + '\u0000' + raw.alerts[ai].line + '\u0000' +
        (raw.alerts[ai].targetKey || '') + '\u0000' + (raw.alerts[ai].testKey || ''));
      if (raw.alerts[ai].identityKey !== expectedIdentity) return w09Fail('W09 告警身份键不一致');
      var expectedId = '告警-' + raw.alerts[ai].line + '-' + raw.alerts[ai].identityKey.slice(0, 8).toUpperCase();
      if (raw.alerts[ai].alertId !== expectedId) return w09Fail('W09 告警标识与稳定身份不一致');
      if (ai > 0 && raw.alerts[ai - 1].alertId >= raw.alerts[ai].alertId) return w09Fail('W09 告警列表必须按标识有序');
    }
    if (!Array.isArray(raw.events) || raw.events.length > W09_RULES.maxEvents) return w09Fail('W09 事件列表超过容量上限');
    var eventKeys = Object.create(null);
    for (var evi = 0; evi < raw.events.length; evi += 1) {
      var ev = w09ValidateEvent(raw.events[evi]);
      if (!ev.ok) return ev;
      if (eventKeys[raw.events[evi].eventKey]) return w09Fail('W09 事件键重复');
      eventKeys[raw.events[evi].eventKey] = true;
      if (evi > 0 && raw.events[evi].seq <= raw.events[evi - 1].seq) return w09Fail('W09 事件序号必须递增');
    }
    if (!w09ExactKeys(raw.counters, ['prunedRounds', 'prunedAlerts', 'prunedEvents', 'nextEventSeq'])) return w09Fail('W09 计数器字段无效');
    if (!w09IsInt(raw.counters.prunedRounds, 0, 1000000) || !w09IsInt(raw.counters.prunedAlerts, 0, 1000000) ||
        !w09IsInt(raw.counters.prunedEvents, 0, 1000000) || !w09IsInt(raw.counters.nextEventSeq, 1, 100000000)) {
      return w09Fail('W09 计数器无效');
    }
    if (raw.events.length > 0 && raw.events[raw.events.length - 1].seq >= raw.counters.nextEventSeq) return w09Fail('W09 事件序号超过计数器');
    var expectedLastDay = null;
    raw.runs.forEach(function (run) {
      if (expectedLastDay === null || run.day > expectedLastDay) expectedLastDay = run.day;
    });
    if (raw.lastDay !== expectedLastDay) return w09Fail('W09 最新日期与轮次不一致');
    var expectedGeneratedAt = archive.archive.rounds.length === 0 ? W09_EMPTY_TIME
      : new Date(Math.max.apply(null, archive.archive.rounds.map(function (round) { return Date.parse(round.generatedAt); }))).toISOString();
    if (raw.generatedAt !== expectedGeneratedAt) return w09Fail('W09 状态时间与轮次不一致');
    if (archive.archive.rounds.length > 0 && archive.archive.rules.rulesVersion === 'w08-rules/2') {
      // W08 archive validation already enforces same source type for all rounds.
    }
    var serializedSize = utf8ByteLength(canonicalStringify(raw));
    if (serializedSize > W09_MAX_STATE_BYTES) return w09Fail('W09 状态超过容量上限');
    return { ok: true, state: raw };
  }

  function parseW09StateText(text) {
    if (typeof text !== 'string') return w09Fail('W09 状态内容无法读取为文本');
    if (utf8ByteLength(text) > W09_MAX_STATE_BYTES) return w09Fail('W09 状态超过容量上限');
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(source); } catch (error) { return w09Fail('W09 状态不是有效 JSON'); }
    return w09ValidateState(raw);
  }

  function w09StateTextBytes(state) {
    return utf8ByteLength(JSON.stringify(state, null, 2) + '\n');
  }

  function w09SerializeState(state) {
    var checked = w09ValidateState(state);
    if (!checked.ok) return null;
    var text = JSON.stringify(checked.state, null, 2) + '\n';
    if (utf8ByteLength(text) > W09_MAX_STATE_BYTES) return null;
    return text;
  }

  function w09CreateEmptyState(options) {
    var synthetic = !!(options && options.synthetic);
    return {
      format: W09_STATE_FORMAT,
      formatVersion: W09_STATE_VERSION,
      generatedAt: W09_EMPTY_TIME,
      rules: w09Clone(W09_RULES),
      sourceMode: synthetic ? 'synthetic' : 'redacted-local',
      synthetic: synthetic,
      timezone: 'UTC',
      baseline: null,
      runs: [],
      archive: {
        format: W08_ARCHIVE_FORMAT,
        formatVersion: W08_ARCHIVE_VERSION,
        generatedAt: W08_EMPTY_ARCHIVE_TIME,
        rules: w08CloneRules(),
        rounds: [],
        projectSummary: null,
        targetCommit: null
      },
      alerts: [],
      events: [],
      counters: { prunedRounds: 0, prunedAlerts: 0, prunedEvents: 0, nextEventSeq: 1 },
      lastDay: null
    };
  }

  function w09FindRoundInArchive(archive, roundKey) {
    for (var i = 0; i < archive.rounds.length; i += 1) {
      if (archive.rounds[i].roundKey === roundKey) return archive.rounds[i];
    }
    return null;
  }

  function w09FindLine(round, line) {
    for (var i = 0; i < round.lines.length; i += 1) {
      if (round.lines[i].line === line) return round.lines[i];
    }
    return null;
  }

  function w09KnownGapsFromRound(round) {
    var found = [];
    ['V', 'T', 'D', 'W'].forEach(function (line) {
      var snap = w09FindLine(round, line);
      if (!snap || snap.sourceType === 'unavailable' || snap.status === 'not-run') found.push(line);
    });
    return found.sort();
  }

  function w09LineBarrierState(lineSnap) {
    if (!lineSnap) return 'missing-line';
    if (lineSnap.sourceType === 'unavailable' || lineSnap.status === 'not-run') return 'line-unavailable';
    if (lineSnap.status === 'incomplete') return 'line-incomplete';
    if (lineSnap.status === 'skipped') return 'line-skipped';
    if (lineSnap.status === 'no-tests') return 'line-no-tests';
    if (lineSnap.status !== 'passed' && lineSnap.status !== 'failed') return 'invalid';
    return null;
  }

  function w09LineAlias(line, round, baselineRound) {
    var snap = round ? w09FindLine(round, line) : null;
    if (snap) return { targetKey: snap.targetKey, targetAlias: snap.targetAlias };
    if (baselineRound) {
      var base = w09FindLine(baselineRound, line);
      if (base) return { targetKey: base.targetKey, targetAlias: base.targetAlias };
    }
    return { targetKey: null, targetAlias: null };
  }

  function w09IdentityKey(type, line, targetKey, testKey) {
    return w08Sha256('w09-alert-v1\u0000' + type + '\u0000' + line + '\u0000' + (targetKey || '') + '\u0000' + (testKey || ''));
  }

  function w09AlertIdFor(type, line, targetKey, testKey) {
    var key = w09IdentityKey(type, line, targetKey, testKey);
    return '告警-' + line + '-' + key.slice(0, 8).toUpperCase();
  }

  function w09ExecutionFor(synthetic, executed) {
    if (synthetic) return 'simulated-demo';
    if (executed) return 'actual-w07';
    return 'replay-evidence';
  }

  function w09FindRun(state, roundKey) {
    for (var i = 0; i < state.runs.length; i += 1) {
      if (state.runs[i].roundKey === roundKey) return state.runs[i];
    }
    return null;
  }

  function w09FindAlert(state, identityKey) {
    for (var i = 0; i < state.alerts.length; i += 1) {
      if (state.alerts[i].identityKey === identityKey) return state.alerts[i];
    }
    return null;
  }

  function w09FindAlertByTypeLineTest(state, type, line, targetKey, testKey) {
    return w09FindAlert(state, w09IdentityKey(type, line, targetKey, testKey));
  }

  function w09ArchiveOrderSort(rounds, runs) {
    var pairs = rounds.map(function (round) {
      var run = null;
      for (var i = 0; i < runs.length; i += 1) {
        if (runs[i].roundKey === round.roundKey) { run = runs[i]; break; }
      }
      return { round: round, run: run };
    });
    pairs.sort(function (a, b) {
      if (a.round.generatedAt < b.round.generatedAt) return -1;
      if (a.round.generatedAt > b.round.generatedAt) return 1;
      return a.round.roundKey < b.round.roundKey ? -1 : (a.round.roundKey > b.round.roundKey ? 1 : 0);
    });
    rounds.length = 0;
    runs.length = 0;
    pairs.forEach(function (pair) {
      rounds.push(pair.round);
      if (pair.run) runs.push(pair.run);
    });
  }

  function w09RebuildArchive(state) {
    var rounds = state.archive.rounds.slice();
    var generatedAt = rounds.length === 0 ? W08_EMPTY_ARCHIVE_TIME
      : new Date(Math.max.apply(null, rounds.map(function (round) { return Date.parse(round.generatedAt); }))).toISOString();
    state.archive = {
      format: W08_ARCHIVE_FORMAT,
      formatVersion: W08_ARCHIVE_VERSION,
      generatedAt: generatedAt,
      rules: w08CloneRules(),
      rounds: rounds,
      projectSummary: null,
      targetCommit: null
    };
    state.generatedAt = generatedAt === W08_EMPTY_ARCHIVE_TIME ? W09_EMPTY_TIME : generatedAt;
    var lastDay = null;
    state.runs.forEach(function (run) {
      if (lastDay === null || run.day > lastDay) lastDay = run.day;
    });
    state.lastDay = lastDay;
  }

  function w09AppendEvent(state, event) {
    var seq = state.counters.nextEventSeq;
    state.counters.nextEventSeq = seq + 1;
    var built = {
      seq: seq,
      eventKey: w08Sha256('w09-event-v1\u0000' + event.transition + '\u0000' + event.alertId + '\u0000' + event.roundKey + '\u0000' + (event.outcome || '') + '\u0000' + seq),
      day: event.day,
      at: event.at,
      alertId: event.alertId,
      type: event.type,
      transition: event.transition,
      fromStatus: event.fromStatus,
      toStatus: event.toStatus,
      roundKey: event.roundKey,
      parentRoundKey: event.parentRoundKey || null,
      outcome: event.outcome || null,
      execution: event.execution || null,
      snapshot: event.snapshot ? w09Clone(event.snapshot) : null,
      evidenceRef: event.evidenceRef ? w09Clone(event.evidenceRef) : null,
      retest: event.retest ? w09Clone(event.retest) : null
    };
    state.events.push(built);
    return built;
  }

  function w09AppendEvidence(alert, ref) {
    if (!ref) return;
    var duplicate = alert.evidenceRefs.some(function (item) {
      return item.roundKey === ref.roundKey && item.role === ref.role && item.testAlias === ref.testAlias && item.state === ref.state;
    });
    if (duplicate) return;
    alert.evidenceRefs.push(ref);
    while (alert.evidenceRefs.length > 8) {
      if (alert.evidenceRefs[0].role === 'initial') alert.evidenceRefs.splice(1, 1);
      else alert.evidenceRefs.shift();
    }
  }

  function w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, stateCode, role, test) {
    return {
      roundKey: round.roundKey,
      day: run.day,
      role: role,
      line: line,
      targetAlias: line === 'ALL' ? null : (targetAlias || null),
      testAlias: line === 'ALL' ? null : (testAlias || null),
      sourceHash: round.sourceHash,
      state: stateCode,
      failureRef: test && test.failureRef ? test.failureRef : null,
      logRef: test && test.logRef ? test.logRef : null
    };
  }

  function w09EmptyRetestSummary() {
    return { total: 0, stillAnomalous: 0, notReproduced: 0, inconclusive: 0, incompatible: 0 };
  }

  function w09RecomputeRetestSummary(alert) {
    var summary = w09EmptyRetestSummary();
    summary.total = alert.retests.length;
    alert.retests.forEach(function (item) {
      if (item.outcome === 'still-anomalous') summary.stillAnomalous += 1;
      else if (item.outcome === 'not-reproduced') summary.notReproduced += 1;
      else if (item.outcome === 'inconclusive') summary.inconclusive += 1;
      else summary.incompatible += 1;
    });
    alert.retestSummary = summary;
  }

  function w09InitialJudgementFromSpec(spec) {
    return {
      roundKey: spec.round.roundKey,
      day: spec.run.day,
      at: spec.run.generatedAt,
      execution: spec.execution,
      executed: spec.run.executed,
      synthetic: spec.run.synthetic,
      category: spec.classification,
      state: spec.state,
      reasonCodes: spec.reasonCodes.slice(),
      durationMs: spec.durationMs === undefined ? null : spec.durationMs,
      baselineMedianMs: spec.baselineMedianMs === undefined ? null : spec.baselineMedianMs,
      baselineSamples: spec.baselineSamples === undefined ? null : spec.baselineSamples,
      thresholdPct: spec.thresholdPct === undefined ? null : spec.thresholdPct,
      thresholdAbsMs: spec.thresholdAbsMs === undefined ? null : spec.thresholdAbsMs
    };
  }

  function w09CreateAlert(state, spec) {
    var statusOnCreate = spec.type === 'coverage_missing' ? 'coverage_missing' : 'pending';
    var alert = {
      alertId: spec.alertId,
      identityKey: spec.identityKey,
      type: spec.type,
      line: spec.line,
      targetKey: spec.targetKey,
      targetAlias: spec.targetAlias,
      testKey: spec.testKey,
      testAlias: spec.testAlias,
      status: statusOnCreate,
      firstSeenAt: spec.run.generatedAt,
      lastSeenAt: spec.run.generatedAt,
      firstSeenDay: spec.run.day,
      lastSeenDay: spec.run.day,
      occurrences: 1,
      confirmationCount: 1,
      confirmed: false,
      transientNoise: false,
      requiresFollowUp: true,
      recoveredAt: null,
      recoveredDay: null,
      recoveredRunKey: null,
      recurrenceCount: 0,
      classification: spec.classification,
      currentState: spec.state,
      blockedByGap: !!spec.comparisonBlockedReason,
      lastGapReason: spec.comparisonBlockedReason || null,
      initialJudgement: w09InitialJudgementFromSpec(spec),
      retests: [],
      retestSummary: w09EmptyRetestSummary(),
      evidenceRefs: [spec.evidenceRef],
      updatedAt: spec.run.generatedAt,
      updatedDay: spec.run.day,
      demo: state.synthetic,
      excludedFromReal: state.synthetic
    };
    state.alerts.push(alert);
    w09AppendEvent(state, {
      day: spec.run.day,
      at: spec.run.generatedAt,
      alertId: alert.alertId,
      type: alert.type,
      transition: 'created',
      fromStatus: null,
      toStatus: alert.status,
      roundKey: spec.round.roundKey,
      parentRoundKey: null,
      outcome: null,
      execution: spec.execution,
      snapshot: w09AlertMutableSnapshot(alert),
      evidenceRef: spec.evidenceRef,
      retest: null
    });
    return alert;
  }

  function w09ObserveAlert(state, spec) {
    var existing = w09FindAlert(state, spec.identityKey);
    if (!existing) return w09CreateAlert(state, spec);
    var alert = existing;
    var fromStatus = alert.status;
    var toStatus = fromStatus;
    var transition = 'observed';
    alert.occurrences += 1;
    if (spec.run.generatedAt > alert.lastSeenAt) alert.lastSeenAt = spec.run.generatedAt;
    alert.lastSeenDay = w09UtcDay(alert.lastSeenAt);
    alert.recoveredAt = null;
    alert.recoveredDay = null;
    alert.recoveredRunKey = null;
    alert.transientNoise = false;
    alert.classification = spec.classification;
    alert.currentState = spec.state;
    alert.blockedByGap = false;
    alert.lastGapReason = null;
    alert.updatedAt = spec.run.generatedAt;
    alert.updatedDay = spec.run.day;
    if (spec.noComparison) {
      if (fromStatus === 'recovered') {
        transition = 'observed';
        toStatus = 'pending';
        alert.confirmationCount = 1;
        alert.confirmed = false;
        alert.requiresFollowUp = true;
      } else {
        toStatus = fromStatus;
      }
    } else if (fromStatus === 'recovered') {
      transition = 'recurrence';
      alert.recurrenceCount += 1;
      if (alert.type === 'failure' || alert.type === 'slowdown') {
        toStatus = 'recurrence';
        alert.confirmationCount = Math.max(alert.confirmationCount, W09_RULES.confirmSamples);
      } else if (alert.type === 'coverage_missing') {
        toStatus = 'coverage_missing';
        alert.confirmationCount += 1;
      } else {
        toStatus = 'persistent';
        alert.confirmationCount = Math.max(alert.confirmationCount, W09_RULES.confirmSamples);
      }
    } else if (alert.type === 'failure' || alert.type === 'slowdown') {
      if (fromStatus === 'pending' && spec.promote !== false) {
        toStatus = 'persistent';
        alert.confirmationCount = Math.max(alert.confirmationCount + 1, W09_RULES.confirmSamples);
      } else if (fromStatus === 'persistent' || fromStatus === 'recurrence') {
        alert.confirmationCount += 1;
      }
    } else if (alert.type === 'coverage_missing') {
      toStatus = 'coverage_missing';
      alert.confirmationCount += 1;
    } else if (alert.type === 'compatibility') {
      if (fromStatus === 'pending') toStatus = 'persistent';
      alert.confirmationCount += 1;
    }
    alert.status = toStatus;
    alert.confirmed = alert.confirmationCount >= W09_RULES.confirmSamples;
    alert.requiresFollowUp = alert.status !== 'recovered';
    if (spec.comparisonBlockedReason) {
      alert.blockedByGap = true;
      alert.lastGapReason = spec.comparisonBlockedReason;
    }
    w09AppendEvidence(alert, spec.evidenceRef);
    w09AppendEvent(state, {
      day: spec.run.day,
      at: spec.run.generatedAt,
      alertId: alert.alertId,
      type: alert.type,
      transition: transition,
      fromStatus: fromStatus,
      toStatus: alert.status,
      roundKey: spec.round.roundKey,
      parentRoundKey: null,
      outcome: null,
      execution: spec.execution,
      snapshot: w09AlertMutableSnapshot(alert),
      evidenceRef: spec.evidenceRef,
      retest: null
    });
    return alert;
  }

  function w09RecoverAlert(state, alert, run, round, line, targetAlias, testAlias, currentState, execution, transientNoise) {
    if (!alert || alert.status === 'recovered') return;
    var fromStatus = alert.status;
    alert.status = 'recovered';
    alert.recoveredAt = run.generatedAt;
    alert.recoveredDay = run.day;
    alert.recoveredRunKey = round.roundKey;
    alert.requiresFollowUp = false;
    alert.currentState = currentState;
    alert.blockedByGap = false;
    alert.lastGapReason = null;
    alert.updatedAt = run.generatedAt;
    alert.updatedDay = run.day;
    alert.transientNoise = !!transientNoise;
    var recoveryRef = w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, currentState, 'recovered', null);
    w09AppendEvidence(alert, recoveryRef);
    w09AppendEvent(state, {
      day: run.day,
      at: run.generatedAt,
      alertId: alert.alertId,
      type: alert.type,
      transition: 'recovered',
      fromStatus: fromStatus,
      toStatus: 'recovered',
      roundKey: round.roundKey,
      parentRoundKey: null,
      outcome: null,
      execution: execution,
      snapshot: w09AlertMutableSnapshot(alert),
      evidenceRef: recoveryRef,
      retest: null
    });
  }

  function w09BlockAlert(state, alert, gapReason, currentState, run) {
    if (!alert || alert.status === 'recovered') return;
    if (alert.blockedByGap === true && alert.lastGapReason === gapReason && alert.currentState === currentState) return;
    alert.blockedByGap = true;
    alert.lastGapReason = gapReason;
    alert.currentState = currentState;
    alert.updatedAt = run.generatedAt;
    alert.updatedDay = run.day;
    w09AppendEvent(state, {
      day: run.day,
      at: run.generatedAt,
      alertId: alert.alertId,
      type: alert.type,
      transition: 'blocked',
      fromStatus: alert.status,
      toStatus: alert.status,
      roundKey: run.roundKey,
      parentRoundKey: null,
      outcome: null,
      execution: w09ExecutionFor(run.synthetic, run.executed),
      snapshot: w09AlertMutableSnapshot(alert),
      evidenceRef: null,
      retest: null
    });
  }

  function w09BaselineReferenceLine(state, line) {
    if (!state.baseline) return null;
    var refRound = w09FindRoundInArchive(state.archive, state.baseline.referenceRunKey);
    return refRound ? w09FindLine(refRound, line) : null;
  }

  function w09RunLineCompatibility(state, run, lineSnap, baselineLine) {
    var reasons = [];
    if (state.baseline) {
      var versionCmp = w09RunVersionCompatibility(state, run);
      if (!versionCmp.compatible) reasons = reasons.concat(versionCmp.reasons);
    }
    var lineReasons = w09RunLineContextReasons(lineSnap, baselineLine);
    lineReasons.forEach(function (reason) { if (reasons.indexOf(reason) === -1) reasons.push(reason); });
    return reasons;
  }

  function w09HistoryForTest(state, currentRoundKey, line, testKey) {
    var baselineLine = w09BaselineReferenceLine(state, line);
    var entries = [];
    var primaryRuns = state.runs.filter(function (run) { return run.kind !== 'retest'; });
    for (var i = 0; i < primaryRuns.length; i += 1) {
      var run = primaryRuns[i];
      var round = w09FindRoundInArchive(state.archive, run.roundKey);
      if (!round) continue;
      var lineSnap = w09FindLine(round, line);
      var entry = { roundKey: run.roundKey, day: run.day, at: run.generatedAt, state: null, test: null, barrier: false, reason: null };
      var versionCmp = state.baseline ? w09RunVersionCompatibility(state, run) : { compatible: true, reasons: [] };
      if (!versionCmp.compatible) {
        entry.state = 'incompatible-version'; entry.barrier = true; entry.reason = versionCmp.reasons[0] || 'version-source-changed';
      } else {
        var lineBarrier = w09LineBarrierState(lineSnap);
        if (lineBarrier) {
          entry.state = lineBarrier; entry.barrier = true; entry.reason = lineBarrier;
        } else {
          var lineContextReasons = w09RunLineContextReasons(lineSnap, baselineLine);
          if (lineContextReasons.length > 0) {
            entry.state = 'incompatible-line'; entry.barrier = true; entry.reason = 'incompatible-line';
          } else {
            var st = w08RoundTestState(lineSnap, testKey);
            entry.state = st.state;
            entry.test = st.test;
            if (st.state !== 'passed' && st.state !== 'failed') {
              entry.barrier = true;
              entry.reason = st.state;
            }
          }
        }
      }
      entries.push(entry);
      if (run.roundKey === currentRoundKey) break;
    }
    // Recent contiguous comparable window: suffix after the last barrier. Pruned prefix is a boundary, not a permanent poison.
    var lastBarrierIndex = -1;
    for (var bi = 0; bi < entries.length; bi += 1) {
      if (entries[bi].barrier) lastBarrierIndex = bi;
    }
    var windowEntries = entries.slice(lastBarrierIndex + 1);
    var windowComplete = windowEntries.length > 0 && windowEntries.every(function (item) { return !item.barrier; });
    return {
      entries: entries,
      windowEntries: windowEntries,
      windowStartIndex: lastBarrierIndex + 1,
      windowComplete: windowComplete,
      fullWindowComplete: entries.length > 0 && entries.every(function (item) { return !item.barrier; }),
      historyTruncated: state.counters.prunedRounds > 0 || (state.runs && state.runs.length > W09_RULES.maxRuns),
      current: entries.length ? entries[entries.length - 1] : null
    };
  }

  function w09ClassifyFailure(history, currentRoundKey) {
    var reasons = [];
    var current = history.current;
    var windowEntries = history.windowEntries || [];
    if (!current || current.roundKey !== currentRoundKey || current.state !== 'failed') {
      return { category: 'current_failure', reasonCodes: ['current-failure', 'incomplete-history'], promote: false };
    }
    if (windowEntries.length === 0) {
      return { category: 'current_failure', reasonCodes: ['current-failure', 'incomplete-history', 'no-prior-observed'], promote: false };
    }
    var earlier = windowEntries.slice(0, -1);
    if (earlier.length === 0) {
      reasons.push('current-failure');
      reasons.push('no-prior-observed');
      if (history.windowStartIndex > 0 || history.historyTruncated) {
        reasons.push('incomplete-history');
        reasons.push('recent-window');
      }
      if (history.historyTruncated) reasons.push('history-pruned');
      return { category: 'current_failure', reasonCodes: reasons, promote: false };
    }
    var earlierFailed = false;
    var passAfterFail = false;
    for (var i = 0; i < earlier.length; i += 1) {
      if (earlier[i].state === 'failed') earlierFailed = true;
      else if (earlier[i].state === 'passed' && earlierFailed) passAfterFail = true;
    }
    var commonReasons = [];
    if (history.windowStartIndex > 0) commonReasons.push('recent-window');
    if (history.historyTruncated) commonReasons.push('history-pruned');
    if (!earlierFailed) {
      return { category: 'new_failure', reasonCodes: ['new-failure', 'prior-pass'].concat(commonReasons), promote: true };
    }
    if (passAfterFail) {
      return { category: 'recurrence', reasonCodes: ['recurrence', 'fail-pass-fail'].concat(commonReasons), promote: true };
    }
    return { category: 'persistent_failure', reasonCodes: ['persistent-failure', 'fail-to-fail'].concat(commonReasons), promote: true };
  }

  function w09RecoveryAssessment(state, history, alert, currentRoundKey) {
    var current = history.current;
    if (!current || current.roundKey !== currentRoundKey || current.state !== 'passed') {
      return { recover: false, reason: 'recovery-blocked-gap', windowReset: false };
    }
    var entries = history.entries || [];
    var lastAnomalyRoundKey = null;
    var primaryRuns = state.runs.filter(function (run) { return run.kind !== 'retest'; });
    for (var i = 0; i < primaryRuns.length; i += 1) {
      if (primaryRuns[i].generatedAt === alert.lastSeenAt) lastAnomalyRoundKey = primaryRuns[i].roundKey;
    }
    if (lastAnomalyRoundKey) {
      var anomalyIndex = -1;
      for (var ai = 0; ai < entries.length; ai += 1) {
        if (entries[ai].roundKey === lastAnomalyRoundKey) { anomalyIndex = ai; break; }
      }
      if (anomalyIndex !== -1) {
        var after = entries.slice(anomalyIndex + 1);
        var barriersAfter = after.some(function (item) { return item.barrier; });
        if (after.length > 0 && !barriersAfter) {
          return { recover: true, reason: 'recent-clean-pass', windowReset: false };
        }
        if (barriersAfter) {
          var suffix = history.windowEntries || [];
          if (suffix.length >= W09_RULES.confirmSamples && suffix.every(function (item) { return item.state === 'passed'; })) {
            return { recover: true, reason: 'confirmed-clean-window', windowReset: true };
          }
          return {
            recover: false,
            reason: history.historyTruncated ? 'history-pruned' : 'recovery-blocked-gap',
            windowReset: false
          };
        }
      }
    }
    var recent = history.windowEntries || [];
    if (recent.length >= W09_RULES.confirmSamples && recent.every(function (item) { return item.state === 'passed'; })) {
      return { recover: true, reason: 'confirmed-clean-window', windowReset: true };
    }
    return {
      recover: false,
      reason: history.historyTruncated ? 'history-pruned' : 'recovery-blocked-gap',
      windowReset: false
    };
  }

  function w09BaselineSamples(state, line, testKey) {
    var samples = [];
    if (!state.baseline || state.baseline.status !== 'fixed') return { samples: samples, median: null };
    for (var i = 0; i < state.baseline.runKeys.length; i += 1) {
      var round = w09FindRoundInArchive(state.archive, state.baseline.runKeys[i]);
      if (!round) continue;
      var lineSnap = w09FindLine(round, line);
      var st = w08RoundTestState(lineSnap, testKey);
      if (st.state === 'passed' && st.test && w09IsNumber(st.test.durationMs) && st.test.durationMs > 0) {
        samples.push(st.test.durationMs);
      }
    }
    if (samples.length === 0) return { samples: samples, median: null };
    var sorted = samples.slice().sort(function (a, b) { return a - b; });
    var mid = Math.floor(sorted.length / 2);
    var median = sorted.length % 2 === 1 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
    return { samples: samples, median: median };
  }

  function w09SlowdownAnomaly(durationMs, medianMs) {
    if (!w09IsNumber(durationMs) || durationMs <= 0 || !w09IsNumber(medianMs) || medianMs <= 0) return { valid: false, anomaly: false, delta: null, pct: null };
    var delta = durationMs - medianMs;
    var pct = delta / medianMs * 100;
    var anomaly = delta > 0 && delta >= W09_RULES.slowdownAbsMs - 1e-9 && pct >= W09_RULES.slowdownPct - 1e-9;
    return { valid: true, anomaly: anomaly, delta: delta, pct: pct };
  }

  function w09IdentifyRunState(state, round, run, line, targetAlias, testAlias, test, stateCode, role) {
    return w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, stateCode, role, test);
  }

  function w09MarkLineAlertsBlocked(state, line, gapReason, currentState, run) {
    state.alerts.forEach(function (alert) {
      if (alert.line !== line) return;
      if (alert.status === 'recovered') return;
      w09BlockAlert(state, alert, gapReason, currentState, run);
    });
    state.runs.forEach(function () {});
  }

  function w09LineHasValidData(lineSnap) {
    return !!lineSnap && w09LineBarrierState(lineSnap) === null;
  }

  function w09IsCleanBaselineRound(round, run, quality) {
    if (!quality || quality.passed !== true) return false;
    if (!round || round.sourceType === 'synthetic' && !run.synthetic) return false;
    for (var li = 0; li < W07_PRIMARY_LINES.length; li += 1) {
      var line = W07_PRIMARY_LINES[li];
      var snap = w09FindLine(round, line);
      var barrier = w09LineBarrierState(snap);
      if (barrier) return false;
      if (!snap || snap.status !== 'passed') return false;
      if (!snap.tests || snap.tests.length === 0) return false;
      for (var ti = 0; ti < snap.tests.length; ti += 1) {
        if (snap.tests[ti].status !== 'passed') return false;
      }
    }
    return true;
  }

  function w09FindTestUnion(state, line, currentLine) {
    var union = Object.create(null);
    var runs = state.runs.filter(function (run) { return run.kind !== 'retest'; });
    runs.forEach(function (run) {
      var round = w09FindRoundInArchive(state.archive, run.roundKey);
      if (!round) return;
      var snap = w09FindLine(round, line);
      if (!snap) return;
      snap.tests.forEach(function (test) {
        union[test.testKey] = { testKey: test.testKey, testAlias: test.testAlias };
      });
    });
    if (currentLine) {
      currentLine.tests.forEach(function (test) {
        union[test.testKey] = { testKey: test.testKey, testAlias: test.testAlias };
      });
    }
    return union;
  }

  function w09RunBatchIsSynthetic(state) {
    return state.synthetic === true;
  }

  function w09ProcessCompatibilityAlert(state, line, targetKey, targetAlias, testKey, testAlias, reasonCodes, currentState, round, run, execution) {
    var identityKey = w09IdentityKey('compatibility', line, targetKey, testKey || null);
    var ref = w09MakeEvidenceRef(round, run, line, targetAlias || null, testAlias || null, currentState, 'compatibility', null);
    return w09ObserveAlert(state, {
      identityKey: identityKey,
      alertId: w09AlertIdFor('compatibility', line, targetKey, testKey || null),
      type: 'compatibility',
      line: line,
      targetKey: targetKey || null,
      targetAlias: targetAlias || null,
      testKey: testKey || null,
      testAlias: testAlias || null,
      classification: 'compatibility',
      state: currentState,
      reasonCodes: reasonCodes && reasonCodes.length ? reasonCodes.slice() : ['compatibility-mismatch'],
      durationMs: null,
      baselineMedianMs: null,
      baselineSamples: null,
      thresholdPct: null,
      thresholdAbsMs: null,
      round: round,
      run: run,
      execution: execution,
      evidenceRef: ref,
      promote: true
    });
  }

  function w09RecoverCompatibilityAlertsForLine(state, line, round, run, execution, stateCode) {
    state.alerts.forEach(function (alert) {
      if (alert.type !== 'compatibility' || alert.line !== line || alert.status === 'recovered') return;
      w09RecoverAlert(state, alert, run, round, line, alert.targetAlias, alert.testAlias, stateCode || 'compatible', execution, false);
    });
  }

  function w09RecoverVersionCompatibilityAlerts(state, round, run, execution) {
    state.alerts.forEach(function (alert) {
      if (alert.type !== 'compatibility' || alert.line !== 'ALL' || alert.status === 'recovered') return;
      w09RecoverAlert(state, alert, run, round, 'ALL', null, null, 'compatible', execution, false);
    });
  }

  function w09RecoverLineCoverageAlerts(state, line, targetKey, round, run, targetAlias, execution, stateCode) {
    state.alerts.forEach(function (alert) {
      if (alert.type !== 'coverage_missing' || alert.line !== line || alert.testKey !== null || alert.status === 'recovered') return;
      if (targetKey && alert.targetKey !== targetKey) return;
      w09RecoverAlert(state, alert, run, round, line, targetAlias || alert.targetAlias, null, stateCode || 'observed', execution, false);
    });
  }

  function w09RecoverTestCoverageAlert(state, line, targetKey, testKey, round, run, targetAlias, testAlias, execution, stateCode) {
    state.alerts.forEach(function (alert) {
      if (alert.type !== 'coverage_missing' || alert.line !== line || alert.testKey !== testKey || alert.status === 'recovered') return;
      if (targetKey && alert.targetKey !== targetKey) return;
      w09RecoverAlert(state, alert, run, round, line, targetAlias || alert.targetAlias, testAlias || alert.testAlias, stateCode || 'observed', execution, false);
    });
  }

  function w09ObserveCoverageLineAlert(state, line, targetKey, targetAlias, reasonCodes, stateCode, round, run, execution) {
    var identityKey = w09IdentityKey('coverage_missing', line, targetKey || null, null);
    var ref = w09MakeEvidenceRef(round, run, line, targetAlias || null, null, stateCode, 'gap', null);
    return w09ObserveAlert(state, {
      identityKey: identityKey,
      alertId: w09AlertIdFor('coverage_missing', line, targetKey || null, null),
      type: 'coverage_missing',
      line: line,
      targetKey: targetKey || null,
      targetAlias: targetAlias || null,
      testKey: null,
      testAlias: null,
      classification: 'coverage_missing',
      state: stateCode,
      reasonCodes: reasonCodes && reasonCodes.length ? reasonCodes.slice() : [stateCode],
      durationMs: null,
      baselineMedianMs: null,
      baselineSamples: null,
      thresholdPct: null,
      thresholdAbsMs: null,
      round: round,
      run: run,
      execution: execution,
      evidenceRef: ref,
      promote: true
    });
  }

  function w09ObserveCoverageTestAlert(state, line, targetKey, testKey, targetAlias, testAlias, reasonCodes, stateCode, round, run, test, execution) {
    var identityKey = w09IdentityKey('coverage_missing', line, targetKey || null, testKey);
    var ref = w09MakeEvidenceRef(round, run, line, targetAlias || null, testAlias || null, stateCode, 'gap', test || null);
    return w09ObserveAlert(state, {
      identityKey: identityKey,
      alertId: w09AlertIdFor('coverage_missing', line, targetKey || null, testKey),
      type: 'coverage_missing',
      line: line,
      targetKey: targetKey || null,
      targetAlias: targetAlias || null,
      testKey: testKey,
      testAlias: testAlias || null,
      classification: 'coverage_missing',
      state: stateCode,
      reasonCodes: reasonCodes && reasonCodes.length ? reasonCodes.slice() : [stateCode],
      durationMs: null,
      baselineMedianMs: null,
      baselineSamples: null,
      thresholdPct: null,
      thresholdAbsMs: null,
      round: round,
      run: run,
      execution: execution,
      evidenceRef: ref,
      promote: true
    });
  }

  function w09BlockAlertsForTest(state, line, targetKey, testKey, gapReason, currentState, run) {
    state.alerts.forEach(function (alert) {
      if (alert.line !== line || alert.status === 'recovered') return;
      if (alert.type === 'compatibility' || alert.type === 'coverage_missing') return;
      if (testKey !== null && alert.testKey !== null && alert.testKey !== testKey) return;
      if (alert.targetKey !== null && targetKey && alert.targetKey !== targetKey) return;
      w09BlockAlert(state, alert, gapReason, currentState, run);
    });
  }

  function w09ProcessPrimaryObservation(state, round, run, execution, crossCommitBaselineSha) {
    var versionCmp = state.baseline ? w09RunVersionCompatibility(state, run) : { compatible: true, crossCommit: false, reasons: [], caveats: [] };
    if (state.baseline && state.baseline.status === 'fixed' && crossCommitBaselineSha &&
        w09IsCleanGitVersion(state.baseline.version) && state.baseline.version.gitCommit === crossCommitBaselineSha &&
        w09IsCleanGitVersion(run.version) && run.version.gitCommit !== state.baseline.version.gitCommit) {
      if (run.gaps.indexOf('cross-commit-baseline') === -1) run.gaps.push('cross-commit-baseline');
      versionCmp = w09RunVersionCompatibility(state, run);
    }
    var versionBlocked = !!(state.baseline && !versionCmp.compatible);
    if (versionBlocked) {
      if (run.gaps.indexOf('version-changed') === -1) run.gaps.push('version-changed');
      w09ProcessCompatibilityAlert(state, 'ALL', null, null, null, null, versionCmp.reasons, 'incompatible', round, run, execution);
      state.alerts.slice().forEach(function (alert) {
        if (alert.type === 'compatibility' && alert.line === 'ALL') return;
        if (alert.status === 'recovered') return;
        w09BlockAlert(state, alert, 'version-changed', 'incompatible', run);
      });
    } else {
      w09RecoverVersionCompatibilityAlerts(state, round, run, execution);
    }

    if (state.baseline === null && w09IsCleanBaselineRound(round, run, run.collectionQuality)) {
      state.baseline = {
        status: 'collecting',
        runKeys: [round.roundKey],
        referenceRunKey: round.roundKey,
        startedAt: run.generatedAt,
        fixedAt: null,
        version: w09Clone(run.version)
      };
    }
    var baselineRefRound = state.baseline ? w09FindRoundInArchive(state.archive, state.baseline.referenceRunKey) : null;
    var anyLineIncompatible = versionBlocked;
    var cleanCandidate = !versionBlocked;
    var hadInsufficientBaseline = false;

    for (var li = 0; li < W07_PRIMARY_LINES.length; li += 1) {
      var line = W07_PRIMARY_LINES[li];
      var lineSnap = w09FindLine(round, line);
      var baselineLine = baselineRefRound ? w09FindLine(baselineRefRound, line) : null;
      var aliases = w09LineAlias(line, round, baselineRefRound);
      var targetKey = aliases.targetKey;
      var targetAlias = aliases.targetAlias;
      var lineBarrier = w09LineBarrierState(lineSnap);
      if (lineBarrier) {
        cleanCandidate = false;
        var lineReasonMap = {
          'missing-line': 'missing-line',
          'line-unavailable': 'line-unavailable',
          'line-incomplete': 'line-incomplete',
          'line-skipped': 'line-skipped',
          'line-no-tests': 'line-no-tests',
          'invalid': 'invalid-line'
        };
        w09ObserveCoverageLineAlert(state, line, targetKey, targetAlias, [lineReasonMap[lineBarrier] || lineBarrier], lineBarrier, round, run, execution);
        state.alerts.forEach(function (alert) {
          if (alert.line !== line || alert.status === 'recovered') return;
          if (alert.type === 'compatibility' || alert.type === 'coverage_missing') return;
          w09BlockAlert(state, alert, versionBlocked ? 'version-changed' : 'coverage-gap', lineBarrier, run);
        });
        continue;
      }
      var lineReasons = w09RunLineContextReasons(lineSnap, baselineLine);
      var lineComparisonBlocked = versionBlocked || lineReasons.length > 0;
      if (lineReasons.length > 0) {
        cleanCandidate = false;
        anyLineIncompatible = true;
        if (run.gaps.indexOf('line-incompatible') === -1) run.gaps.push('line-incompatible');
        w09ProcessCompatibilityAlert(state, line, lineSnap.targetKey, lineSnap.targetAlias, null, null, lineReasons, 'incompatible', round, run, execution);
        if (!versionBlocked) {
          state.alerts.slice().forEach(function (alert) {
            if (alert.line !== line || alert.status === 'recovered') return;
            if (alert.type === 'compatibility') return;
            w09BlockAlert(state, alert, 'line-incompatible', 'incompatible', run);
          });
        }
      }
      if (!lineComparisonBlocked) {
        w09RecoverCompatibilityAlertsForLine(state, line, round, run, execution, 'compatible');
        w09RecoverLineCoverageAlerts(state, line, targetKey, round, run, targetAlias, execution, lineSnap.status);
      }

      var union = w09FindTestUnion(state, line, lineSnap);
      var currentTestMap = Object.create(null);
      lineSnap.tests.forEach(function (test) { currentTestMap[test.testKey] = test; });
      var testKeys = Object.keys(union).sort();
      for (var ti = 0; ti < testKeys.length; ti += 1) {
        var testKey = testKeys[ti];
        var testUnionInfo = union[testKey];
        var currentTest = currentTestMap[testKey] || null;
        var testAlias = currentTest ? currentTest.testAlias : testUnionInfo.testAlias;
        var st = w08RoundTestState(lineSnap, testKey);
        var failureIdentity = w09IdentityKey('failure', line, targetKey, testKey);
        var failureAlert = w09FindAlert(state, failureIdentity);
        var slowdownIdentity = w09IdentityKey('slowdown', line, targetKey, testKey);
        var slowdownAlert = w09FindAlert(state, slowdownIdentity);
        var comparisonBlockedReason = versionBlocked ? 'version-changed' : (lineReasons.length > 0 ? 'line-incompatible' : null);
        var comparisonReasons = [];
        if (versionBlocked) comparisonReasons = comparisonReasons.concat(versionCmp.reasons);
        if (lineReasons.length > 0) comparisonReasons = comparisonReasons.concat(lineReasons);
        if (comparisonReasons.length === 0) comparisonReasons.push('incompatible-no-comparison');

        if (st.state !== 'passed' && st.state !== 'failed') {
          cleanCandidate = false;
          var testGapState = st.state;
          var testGapReasons = [testGapState];
          if (testGapState === 'missing-test') testGapReasons.push('missing-test');
          w09ObserveCoverageTestAlert(state, line, targetKey, testKey, targetAlias, testAlias, testGapReasons, testGapState, round, run, currentTest || st.test, execution);
          w09BlockAlertsForTest(state, line, targetKey, testKey, comparisonBlockedReason || 'coverage-gap', testGapState, run);
          continue;
        }

        if (lineComparisonBlocked) {
          if (st.state === 'failed') {
            cleanCandidate = false;
            var incompatibleRef = w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, 'failed', failureAlert ? 'observed' : 'initial', st.test);
            w09ObserveAlert(state, {
              identityKey: failureIdentity,
              alertId: w09AlertIdFor('failure', line, targetKey, testKey),
              type: 'failure',
              line: line,
              targetKey: targetKey,
              targetAlias: targetAlias,
              testKey: testKey,
              testAlias: testAlias,
              classification: 'current_failure',
              state: 'failed',
              reasonCodes: ['current-failure', 'incompatible-no-comparison'].concat(comparisonReasons),
              durationMs: st.test ? st.test.durationMs : null,
              baselineMedianMs: null,
              baselineSamples: null,
              thresholdPct: null,
              thresholdAbsMs: null,
              round: round,
              run: run,
              execution: execution,
              evidenceRef: incompatibleRef,
              promote: false,
              noComparison: true,
              comparisonBlockedReason: comparisonBlockedReason
            });
            if (slowdownAlert && slowdownAlert.status !== 'recovered') {
              w09BlockAlert(state, slowdownAlert, comparisonBlockedReason, 'failed', run);
            }
            continue;
          }
          // Passed under incompatible version/line: never infer recovery or slowdown comparison conclusions.
          if (failureAlert && failureAlert.status !== 'recovered') w09BlockAlert(state, failureAlert, comparisonBlockedReason, 'passed', run);
          if (slowdownAlert && slowdownAlert.status !== 'recovered') w09BlockAlert(state, slowdownAlert, comparisonBlockedReason, 'passed', run);
          continue;
        }

        w09RecoverTestCoverageAlert(state, line, targetKey, testKey, round, run, targetAlias, testAlias, execution, st.state);

        if (st.state === 'failed') {
          cleanCandidate = false;
          var history = w09HistoryForTest(state, round.roundKey, line, testKey);
          var classified = w09ClassifyFailure(history, round.roundKey);
          if (classified.reasonCodes.indexOf('incomplete-history') !== -1 && run.gaps.indexOf('incomplete-history') === -1) run.gaps.push('incomplete-history');
          if (classified.reasonCodes.indexOf('history-pruned') !== -1 && run.gaps.indexOf('history-pruned') === -1) run.gaps.push('history-pruned');
          var failureRef = w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, 'failed', failureAlert ? 'observed' : 'initial', st.test);
          w09ObserveAlert(state, {
            identityKey: failureIdentity,
            alertId: w09AlertIdFor('failure', line, targetKey, testKey),
            type: 'failure',
            line: line,
            targetKey: targetKey,
            targetAlias: targetAlias,
            testKey: testKey,
            testAlias: testAlias,
            classification: classified.category,
            state: 'failed',
            reasonCodes: classified.reasonCodes.slice(),
            durationMs: st.test ? st.test.durationMs : null,
            baselineMedianMs: null,
            baselineSamples: null,
            thresholdPct: null,
            thresholdAbsMs: null,
            round: round,
            run: run,
            execution: execution,
            evidenceRef: failureRef,
            promote: classified.promote
          });
          if (slowdownAlert && slowdownAlert.status !== 'recovered') {
            w09BlockAlert(state, slowdownAlert, 'current-test-failed', 'failed', run);
            if (run.gaps.indexOf('current-test-failed') === -1) run.gaps.push('current-test-failed');
          }
          continue;
        }

        // Passed valid comparable test observation.
        var passHistory = w09HistoryForTest(state, round.roundKey, line, testKey);
        if (failureAlert && failureAlert.status !== 'recovered') {
          var failureRecovery = w09RecoveryAssessment(state, passHistory, failureAlert, round.roundKey);
          if (failureRecovery.recover) {
            w09RecoverAlert(state, failureAlert, run, round, line, targetAlias, testAlias, 'passed', execution, false);
          } else {
            w09BlockAlert(state, failureAlert, failureRecovery.reason, 'passed', run);
            if (W09_GAP_CODES[ failureRecovery.reason ] && run.gaps.indexOf(failureRecovery.reason) === -1) run.gaps.push(failureRecovery.reason);
            if (failureRecovery.reason === 'recovery-blocked-gap' && run.gaps.indexOf('recovery-blocked-gap') === -1) run.gaps.push('recovery-blocked-gap');
          }
        }
        var durationMs = st.test ? st.test.durationMs : 0;
        if (state.baseline && state.baseline.status === 'fixed') {
          var sampleInfo = w09BaselineSamples(state, line, testKey);
          if (sampleInfo.samples.length < W09_RULES.minBaselineSamples || !w09IsNumber(sampleInfo.median)) {
            hadInsufficientBaseline = true;
            if (slowdownAlert && slowdownAlert.status !== 'recovered') {
              w09BlockAlert(state, slowdownAlert, 'insufficient-baseline', 'insufficient-baseline', run);
            }
          } else if (!w09IsNumber(durationMs) || durationMs <= 0) {
            if (run.gaps.indexOf('invalid-duration') === -1) run.gaps.push('invalid-duration');
            if (slowdownAlert && slowdownAlert.status !== 'recovered') {
              w09BlockAlert(state, slowdownAlert, 'invalid-duration', 'invalid-duration', run);
            }
          } else {
            var slow = w09SlowdownAnomaly(durationMs, sampleInfo.median);
            if (slow.anomaly) {
              var slowRef = w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, 'passed', slowdownAlert ? 'observed' : 'initial', st.test);
              w09ObserveAlert(state, {
                identityKey: slowdownIdentity,
                alertId: w09AlertIdFor('slowdown', line, targetKey, testKey),
                type: 'slowdown',
                line: line,
                targetKey: targetKey,
                targetAlias: targetAlias,
                testKey: testKey,
                testAlias: testAlias,
                classification: 'slowdown',
                state: 'passed',
                reasonCodes: ['slowdown-threshold', 'relative-absolute'],
                durationMs: durationMs,
                baselineMedianMs: sampleInfo.median,
                baselineSamples: sampleInfo.samples.length,
                thresholdPct: W09_RULES.slowdownPct,
                thresholdAbsMs: W09_RULES.slowdownAbsMs,
                round: round,
                run: run,
                execution: execution,
                evidenceRef: slowRef,
                promote: true
              });
            } else if (slowdownAlert && slowdownAlert.status !== 'recovered') {
              var slowRecovery = w09RecoveryAssessment(state, passHistory, slowdownAlert, round.roundKey);
              if (slowRecovery.recover) {
                w09RecoverAlert(state, slowdownAlert, run, round, line, targetAlias, testAlias, 'passed', execution, !slowdownAlert.confirmed);
              } else {
                w09BlockAlert(state, slowdownAlert, slowRecovery.reason, 'passed', run);
                if (W09_GAP_CODES[slowRecovery.reason] && run.gaps.indexOf(slowRecovery.reason) === -1) run.gaps.push(slowRecovery.reason);
                if (slowRecovery.reason === 'recovery-blocked-gap' && run.gaps.indexOf('recovery-blocked-gap') === -1) run.gaps.push('recovery-blocked-gap');
              }
            }
          }
        } else if (state.baseline && state.baseline.status === 'collecting') {
          if (slowdownAlert && slowdownAlert.status !== 'recovered') {
            w09BlockAlert(state, slowdownAlert, 'baseline-collecting', 'baseline-collecting', run);
          }
        }
      }
    }

    if (hadInsufficientBaseline && run.gaps.indexOf('insufficient-baseline') === -1) {
      run.gaps.push('insufficient-baseline');
    }
    if (state.baseline && state.baseline.status === 'collecting') {
      var compatibleBaseline = w09CompareVersions(state.baseline.version, run.version).compatible;
      if (compatibleBaseline && cleanCandidate && !anyLineIncompatible && w09IsCleanBaselineRound(round, run, run.collectionQuality)) {
        if (state.baseline.runKeys.indexOf(round.roundKey) === -1 && state.baseline.runKeys.length < W09_RULES.baselineRuns) {
          state.baseline.runKeys.push(round.roundKey);
        }
        if (state.baseline.runKeys.length >= W09_RULES.baselineRuns && state.baseline.status === 'collecting') {
          state.baseline.status = 'fixed';
          state.baseline.fixedAt = run.generatedAt;
        }
      }
    }
    if (state.baseline && state.baseline.status === 'collecting') {
      if (run.gaps.indexOf('baseline-collecting') === -1) run.gaps.push('baseline-collecting');
    }
    run.gaps.sort();
    return { versionCompatible: !versionBlocked, crossCommit: !!versionCmp.crossCommit };
  }

  function w09RetestEligible(state, parentRoundKey) {
    var checked = w09ValidateState(state);
    if (!checked.ok) return checked;
    if (!w08IsHash64(parentRoundKey)) return w09Fail('W09 复验父轮次无效');
    var parent = w09FindRun(checked.state, parentRoundKey);
    if (!parent || parent.kind === 'retest') return w09Fail('W09 复验父轮次必须为巡检轮次');
    var eligible = [];
    checked.state.alerts.forEach(function (alert) {
      if (alert.status === 'recovered') return;
      if (['failure', 'slowdown', 'coverage_missing'].indexOf(alert.type) === -1) return;
      var linked = alert.evidenceRefs.some(function (ref) {
        if (ref.roundKey !== parentRoundKey) return false;
        if (ref.role === 'initial' || ref.role === 'observed') return true;
        return alert.type === 'coverage_missing' && ref.role === 'gap';
      });
      if (!linked) return;
      var parentRetests = (alert.retests || []).filter(function (rt) { return rt.parentRoundKey === parentRoundKey; });
      if (parentRetests.length === 0) {
        eligible.push(alert.alertId);
        return;
      }
      parentRetests.sort(function (a, b) {
        if (a.at !== b.at) return a.at < b.at ? -1 : 1;
        return a.roundKey < b.roundKey ? -1 : (a.roundKey > b.roundKey ? 1 : 0);
      });
      var latest = parentRetests[parentRetests.length - 1];
      if (latest.outcome === 'still-anomalous' || latest.outcome === 'inconclusive') eligible.push(alert.alertId);
    });
    eligible.sort();
    return { ok: true, eligible: eligible.length > 0, alertIds: eligible, count: eligible.length };
  }

  function w09RetestHasRoundRecord(alert, roundKey) {
    return !!alert && (alert.retests || []).some(function (rt) { return rt.roundKey === roundKey; });
  }

  function w09ProcessRetestExtraAnomalies(state, round, run, execution) {
    // Retest is a full whitelist collection. Unrelated current failures/gaps must stay visible and keep exit code non-green.
    for (var li = 0; li < W07_PRIMARY_LINES.length; li += 1) {
      var line = W07_PRIMARY_LINES[li];
      var lineSnap = w09FindLine(round, line);
      var baselineRound = state.baseline ? w09FindRoundInArchive(state.archive, state.baseline.referenceRunKey) : null;
      var baselineLine = baselineRound ? w09FindLine(baselineRound, line) : null;
      var aliases = w09LineAlias(line, round, baselineRound);
      var targetKey = aliases.targetKey;
      var targetAlias = aliases.targetAlias;
      if (!targetKey) continue;
      var lineBarrier = w09LineBarrierState(lineSnap);
      if (lineBarrier) {
        var existingLineCoverage = state.alerts.filter(function (a) {
          return a.type === 'coverage_missing' && a.line === line && a.testKey === null && a.status !== 'recovered';
        });
        if (!existingLineCoverage.some(function (a) { return w09RetestHasRoundRecord(a, round.roundKey); })) {
          w09ObserveCoverageLineAlert(state, line, targetKey, targetAlias, [lineBarrier], lineBarrier, round, run, execution);
        }
        continue;
      }
      var union = w09FindTestUnion(state, line, lineSnap);
      var currentTestMap = Object.create(null);
      lineSnap.tests.forEach(function (test) { currentTestMap[test.testKey] = test; });
      var testKeys = Object.keys(union).sort();
      for (var ti = 0; ti < testKeys.length; ti += 1) {
        var testKey = testKeys[ti];
        var testInfo = union[testKey];
        var currentTest = currentTestMap[testKey] || null;
        var testAlias = currentTest ? currentTest.testAlias : testInfo.testAlias;
        var st = w08RoundTestState(lineSnap, testKey);
        var failureIdentity = w09IdentityKey('failure', line, targetKey, testKey);
        var failureAlert = w09FindAlert(state, failureIdentity);
        if (st.state === 'failed') {
          if (failureAlert && w09RetestHasRoundRecord(failureAlert, round.roundKey)) continue;
          if (failureAlert && failureAlert.status === 'recovered') {
            // Reactivate as current pending without making a cross-history recurrence claim.
          }
          var ref = w09MakeEvidenceRef(round, run, line, targetAlias, testAlias, 'failed', failureAlert ? 'observed' : 'initial', st.test);
          w09ObserveAlert(state, {
            identityKey: failureIdentity,
            alertId: w09AlertIdFor('failure', line, targetKey, testKey),
            type: 'failure',
            line: line,
            targetKey: targetKey,
            targetAlias: targetAlias,
            testKey: testKey,
            testAlias: testAlias,
            classification: 'current_failure',
            state: 'failed',
            reasonCodes: ['current-failure', 'retest-extra-failure'],
            durationMs: st.test ? st.test.durationMs : null,
            baselineMedianMs: null,
            baselineSamples: null,
            thresholdPct: null,
            thresholdAbsMs: null,
            round: round,
            run: run,
            execution: execution,
            evidenceRef: ref,
            promote: false,
            noComparison: true
          });
          continue;
        }
        if (st.state !== 'passed') {
          var coverageIdentity = w09IdentityKey('coverage_missing', line, targetKey, testKey);
          var coverageAlert = w09FindAlert(state, coverageIdentity);
          if (coverageAlert && w09RetestHasRoundRecord(coverageAlert, round.roundKey)) continue;
          w09ObserveCoverageTestAlert(state, line, targetKey, testKey, targetAlias, testAlias,
            [st.state, 'retest-extra-coverage'], st.state, round, run, currentTest || st.test, execution);
        }
      }
    }
  }

  function w09RetestOutcomeForAlert(state, alert, retestRound, retestRun, parentRun, parentRound, execution) {
    var identityTargetKey = alert.targetKey;
    var line = alert.line;
    var lineSnap = w09FindLine(retestRound, line);
    var lineBarrier = w09LineBarrierState(lineSnap);
    if (!lineSnap || lineBarrier) {
      return {
        outcome: 'inconclusive', state: lineBarrier || 'missing-line', durationMs: null, baselineMedianMs: null,
        reasonCodes: ['retest-line-incomplete']
      };
    }
    var parentLineSnap = w09FindLine(parentRound, line);
    var lineContext = parentLineSnap ? w08ContextReasons([parentLineSnap, lineSnap]) : [];
    if (lineContext.length > 0) {
      return {
        outcome: 'incompatible', state: 'incompatible', durationMs: null, baselineMedianMs: null,
        reasonCodes: lineContext
      };
    }
    if (alert.testKey === null) {
      // Coverage alert at line level.
      if (lineSnap.tests && lineSnap.tests.length > 0) {
        var allTestsKnown = lineSnap.tests.every(function (t) { return t.status === 'passed' || t.status === 'failed'; });
        if (allTestsKnown) {
          return { outcome: 'not-reproduced', state: lineSnap.status, durationMs: null, baselineMedianMs: null, reasonCodes: ['coverage-present-in-retest'] };
        }
        return { outcome: 'still-anomalous', state: 'test-skipped', durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-still-missing-tests'] };
      }
      return { outcome: 'still-anomalous', state: 'no-tests', durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-no-tests'] };
    }
    var testSt = w08RoundTestState(lineSnap, alert.testKey);
    if (alert.type === 'coverage_missing') {
      if (testSt.state === 'passed' || testSt.state === 'failed') {
        return {
          outcome: 'not-reproduced', state: testSt.state,
          durationMs: testSt.test ? testSt.test.durationMs : null,
          baselineMedianMs: null, reasonCodes: ['coverage-present-in-retest']
        };
      }
      if (testSt.state === 'skipped' || testSt.state === 'missing-test' || testSt.state === 'invalid') {
        return { outcome: 'still-anomalous', state: testSt.state, durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-still-missing-test'] };
      }
      return { outcome: 'inconclusive', state: testSt.state, durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-inconclusive'] };
    }
    if (alert.type === 'failure') {
      if (testSt.state === 'failed') {
        return {
          outcome: 'still-anomalous', state: 'failed',
          durationMs: testSt.test ? testSt.test.durationMs : null,
          baselineMedianMs: null, reasonCodes: ['retest-failed']
        };
      }
      if (testSt.state === 'passed') {
        return {
          outcome: 'not-reproduced', state: 'passed',
          durationMs: testSt.test ? testSt.test.durationMs : null,
          baselineMedianMs: null, reasonCodes: ['retest-passed-not-erasing-initial']
        };
      }
      if (testSt.state === 'skipped' || testSt.state === 'missing-test' || testSt.state === 'invalid') {
        return { outcome: 'inconclusive', state: testSt.state, durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-inconclusive'] };
      }
      return { outcome: 'inconclusive', state: testSt.state, durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-inconclusive'] };
    }
    if (alert.type === 'slowdown') {
      if (testSt.state === 'failed') {
        return {
          outcome: 'still-anomalous', state: 'failed',
          durationMs: testSt.test ? testSt.test.durationMs : null,
          baselineMedianMs: null, reasonCodes: ['retest-test-failed']
        };
      }
      if (testSt.state !== 'passed') {
        return { outcome: 'inconclusive', state: testSt.state, durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-inconclusive'] };
      }
      var sampleInfo = w09BaselineSamples(state, line, alert.testKey);
      if (sampleInfo.samples.length < W09_RULES.minBaselineSamples || !w09IsNumber(sampleInfo.median)) {
        return {
          outcome: 'inconclusive', state: 'insufficient-baseline',
          durationMs: testSt.test ? testSt.test.durationMs : null,
          baselineMedianMs: null, reasonCodes: ['insufficient-baseline']
        };
      }
      var durationMs = testSt.test ? testSt.test.durationMs : 0;
      var slow = w09SlownessCheck(durationMs, sampleInfo.median);
      if (!slow.valid) {
        return { outcome: 'inconclusive', state: 'invalid-duration', durationMs: durationMs, baselineMedianMs: sampleInfo.median, reasonCodes: ['invalid-duration'] };
      }
      return {
        outcome: slow.anomaly ? 'still-anomalous' : 'not-reproduced',
        state: 'passed',
        durationMs: durationMs,
        baselineMedianMs: sampleInfo.median,
        reasonCodes: slow.anomaly ? ['retest-still-slow', 'relative-absolute'] : ['retest-normal-not-erasing-initial']
      };
    }
    return { outcome: 'inconclusive', state: 'unsupported', durationMs: null, baselineMedianMs: null, reasonCodes: ['retest-inconclusive'] };
  }

  function w09SlownessCheck(durationMs, medianMs) {
    if (!w09IsNumber(durationMs) || durationMs <= 0 || !w09IsNumber(medianMs) || medianMs <= 0) {
      return { valid: false, anomaly: false };
    }
    var delta = durationMs - medianMs;
    var pct = delta / medianMs * 100;
    return { valid: true, anomaly: delta > 0 && delta >= W09_RULES.slowdownAbsMs - 1e-9 && pct >= W09_RULES.slowdownPct - 1e-9 };
  }

  function w09ProcessRetestObservation(state, round, run, execution) {
    var parentRun = w09FindRun(state, run.parentRoundKey);
    if (!parentRun || parentRun.kind === 'retest') return { ok: false, error: 'W09 复验父轮次无效' };
    var parentRound = w09FindRoundInArchive(state.archive, run.parentRoundKey);
    if (!parentRound) return { ok: false, error: 'W09 复验父轮次档案缺失' };
    var parentVersionCmp = w09CompareVersions(parentRun.version, run.version);
    var linkedAlerts = state.alerts.filter(function (alert) {
      if (alert.status === 'recovered') return false;
      if (['failure', 'slowdown', 'coverage_missing'].indexOf(alert.type) === -1) return false;
      return alert.evidenceRefs.some(function (ref) {
        if (ref.roundKey !== run.parentRoundKey) return false;
        if (ref.role === 'initial' || ref.role === 'observed') return true;
        return alert.type === 'coverage_missing' && ref.role === 'gap';
      });
    });
    linkedAlerts.sort(function (a, b) { return a.alertId < b.alertId ? -1 : (a.alertId > b.alertId ? 1 : 0); });
    linkedAlerts.forEach(function (alert) {
      var result;
      if (!parentVersionCmp.compatible) {
        result = {
          outcome: 'incompatible', state: 'incompatible', durationMs: null, baselineMedianMs: null,
          reasonCodes: ['retest-version-changed'].concat(parentVersionCmp.reasons)
        };
      } else {
        result = w09RetestOutcomeForAlert(state, alert, round, run, parentRun, parentRound, execution);
      }
      var retestRecord = {
        roundKey: round.roundKey,
        parentRoundKey: run.parentRoundKey,
        day: run.day,
        at: run.generatedAt,
        execution: execution,
        executed: run.executed,
        synthetic: run.synthetic,
        outcome: result.outcome,
        state: result.state,
        durationMs: result.durationMs === undefined ? null : result.durationMs,
        baselineMedianMs: result.baselineMedianMs === undefined ? null : result.baselineMedianMs,
        reasonCodes: result.reasonCodes
      };
      alert.retests.push(retestRecord);
      while (alert.retests.length > W09_MAX_RETESTS_PER_ALERT) alert.retests.shift();
      w09RecomputeRetestSummary(alert);
      var fromStatus = alert.status;
      var toStatus = fromStatus;
      if (result.outcome === 'still-anomalous') {
        if (alert.type === 'failure' || alert.type === 'slowdown') {
          if (alert.status === 'pending') toStatus = 'persistent';
          else if (alert.status === 'recovered') toStatus = 'recurrence';
          alert.confirmationCount = Math.max(alert.confirmationCount + 1, W09_RULES.confirmSamples);
        } else {
          alert.confirmationCount += 1;
        }
      }
      alert.status = toStatus;
      alert.confirmed = alert.confirmationCount >= W09_RULES.confirmSamples;
      alert.requiresFollowUp = alert.status !== 'recovered';
      alert.currentState = result.state;
      if (result.outcome === 'inconclusive' || result.outcome === 'incompatible') {
        alert.blockedByGap = true;
        alert.lastGapReason = result.reasonCodes[0] || (result.outcome === 'incompatible' ? 'line-incompatible' : 'recovery-blocked-gap');
      } else {
        alert.blockedByGap = false;
        alert.lastGapReason = null;
      }
      alert.updatedAt = run.generatedAt;
      alert.updatedDay = run.day;
      w09AppendEvent(state, {
        day: run.day,
        at: run.generatedAt,
        alertId: alert.alertId,
        type: alert.type,
        transition: 'retest',
        fromStatus: fromStatus,
        toStatus: toStatus,
        roundKey: round.roundKey,
        parentRoundKey: run.parentRoundKey,
        outcome: result.outcome,
        execution: execution,
        snapshot: w09AlertMutableSnapshot(alert),
        evidenceRef: null,
        retest: retestRecord
      });
    });
    w09ProcessRetestExtraAnomalies(state, round, run, execution);
    return { ok: true, updated: linkedAlerts.length };
  }

  function w09PruneState(state) {
    // Keep baseline rounds and newest rounds up to maxRuns; retests share capacity.
    var baselineKeys = state.baseline ? state.baseline.runKeys.slice() : [];
    var total = state.archive.rounds.length;
    if (total > W09_RULES.maxRuns) {
      var removeCount = total - W09_RULES.maxRuns;
      var ordered = state.runs.slice().sort(function (a, b) {
        if (a.generatedAt < b.generatedAt) return -1;
        if (a.generatedAt > b.generatedAt) return 1;
        return a.roundKey < b.roundKey ? -1 : (a.roundKey > b.roundKey ? 1 : 0);
      });
      var removable = [];
      ordered.forEach(function (run) {
        if (baselineKeys.indexOf(run.roundKey) === -1) removable.push(run.roundKey);
      });
      // Prefer pruning oldest non-baseline rounds, but never prune the current/newest round or retest parent of active alerts if avoidable.
      var toRemove = Object.create(null);
      var removed = 0;
      for (var ri = 0; ri < removable.length && removed < removeCount; ri += 1) {
        toRemove[removable[ri]] = true;
        removed += 1;
      }
      state.runs = state.runs.filter(function (run) { return !toRemove[run.roundKey]; });
      state.archive.rounds = state.archive.rounds.filter(function (round) { return !toRemove[round.roundKey]; });
      state.counters.prunedRounds += removed;
    }
    if (state.alerts.length > W09_RULES.maxAlerts) {
      var extra = state.alerts.length - W09_RULES.maxAlerts;
      var alertOrder = state.alerts.slice().sort(function (a, b) {
        var aRank = a.status === 'recovered' ? 0 : (a.type === 'coverage_missing' || a.type === 'compatibility' ? 1 : 2);
        var bRank = b.status === 'recovered' ? 0 : (b.type === 'coverage_missing' || b.type === 'compatibility' ? 1 : 2);
        if (aRank !== bRank) return aRank - bRank;
        if (a.updatedAt !== b.updatedAt) return a.updatedAt < b.updatedAt ? -1 : 1;
        return a.alertId < b.alertId ? -1 : (a.alertId > b.alertId ? 1 : 0);
      });
      var dropIds = Object.create(null);
      for (var di = 0; di < extra && di < alertOrder.length; di += 1) dropIds[alertOrder[di].alertId] = true;
      state.alerts = state.alerts.filter(function (alert) { return !dropIds[alert.alertId]; });
      state.counters.prunedAlerts += extra;
    }
    state.alerts.sort(function (a, b) { return a.alertId < b.alertId ? -1 : (a.alertId > b.alertId ? 1 : 0); });
    if (state.events.length > W09_RULES.maxEvents) {
      var evExtra = state.events.length - W09_RULES.maxEvents;
      state.events = state.events.slice(evExtra);
      state.counters.prunedEvents += evExtra;
    }
    w09RebuildArchive(state);
  }

  function w09FinalizeState(state) {
    w09PruneState(state);
    var checked = w09ValidateState(state);
    if (!checked.ok) return checked;
    var serializedSize = w09StateTextBytes(checked.state);
    if (serializedSize > W09_MAX_STATE_BYTES) {
      // Last-resort bounded compaction of oldest non-baseline rounds, then alerts/events.
      while (serializedSize > W09_MAX_STATE_BYTES) {
        var baselineKeys = state.baseline ? state.baseline.runKeys.slice() : [];
        var oldest = null;
        state.runs.forEach(function (run) {
          if (baselineKeys.indexOf(run.roundKey) !== -1) return;
          if (!oldest || run.generatedAt < oldest.generatedAt || (run.generatedAt === oldest.generatedAt && run.roundKey < oldest.roundKey)) oldest = run;
        });
        if (oldest) {
          state.runs = state.runs.filter(function (run) { return run.roundKey !== oldest.roundKey; });
          state.archive.rounds = state.archive.rounds.filter(function (round) { return round.roundKey !== oldest.roundKey; });
          state.counters.prunedRounds += 1;
        } else if (state.events.length > 0) {
          var cut = Math.max(1, Math.ceil(state.events.length / 4));
          state.events = state.events.slice(cut);
          state.counters.prunedEvents += cut;
        } else if (state.alerts.length > 0) {
          state.alerts.shift();
          state.counters.prunedAlerts += 1;
        } else {
          return w09Fail('W09 状态超过容量上限');
        }
        w09RebuildArchive(state);
        checked = w09ValidateState(state);
        if (!checked.ok) return checked;
        serializedSize = w09StateTextBytes(checked.state);
      }
    }
    return checked;
  }

  function w09SnapshotRoundChecksum(round) {
    return canonicalStringify(round);
  }

  function w09IngestRound(state, round, runMeta) {
    var run = {
      roundKey: round.roundKey,
      kind: runMeta.kind,
      parentRoundKey: runMeta.parentRoundKey,
      generatedAt: round.generatedAt,
      day: w09UtcDay(round.generatedAt),
      sourceHash: round.sourceHash,
      version: w09Clone(runMeta.version),
      executed: runMeta.executed,
      synthetic: round.sourceType === 'synthetic',
      collectionQuality: w09Clone(runMeta.collectionQuality),
      knownGaps: w09KnownGapsFromRound(round),
      gaps: runMeta.initialGaps ? runMeta.initialGaps.slice() : []
    };
    var existingRound = w09FindRoundInArchive(state.archive, round.roundKey);
    if (existingRound) {
      var existingRun = w09FindRun(state, round.roundKey);
      if (!existingRun || canonicalStringify(existingRound) !== canonicalStringify(round) ||
          existingRun.kind !== run.kind || existingRun.parentRoundKey !== run.parentRoundKey ||
          canonicalStringify(existingRun.version) !== canonicalStringify(run.version) ||
          existingRun.executed !== run.executed) {
        return w09Fail('W09 轮次键冲突（同键不同内容被拒绝）');
      }
      return { ok: true, state: state, idempotent: true, changed: false };
    }
    if (runMeta.kind === 'retest') {
      var parentRun = w09FindRun(state, runMeta.parentRoundKey);
      if (!parentRun || parentRun.kind === 'retest') return w09Fail('W09 复验父轮次必须为巡检轮次');
      if (round.generatedAt < parentRun.generatedAt) return w09Fail('W09 复验时间早于初判轮次');
      var retestCount = 0;
      state.runs.forEach(function (item) {
        if (item.kind === 'retest' && item.parentRoundKey === runMeta.parentRoundKey) retestCount += 1;
      });
      if (retestCount >= W09_RULES.maxRetests) return w09Fail('W09 自动复验次数超过规则上限');
    } else {
      var lastPrimary = null;
      state.runs.forEach(function (item) {
        if (item.kind === 'retest') return;
        if (!lastPrimary || item.generatedAt > lastPrimary.generatedAt) lastPrimary = item;
      });
      if (lastPrimary && round.generatedAt < lastPrimary.generatedAt) return w09Fail('W09 巡检轮次时间早于已有记录（拒绝回填）');
    }
    // Append round/run and preserve archive order.
    state.archive.rounds.push(round);
    state.runs.push(run);
    w09ArchiveOrderSort(state.archive.rounds, state.runs);
    w09RebuildArchive(state);
    if (runMeta.kind === 'retest') {
      var retestResult = w09ProcessRetestObservation(state, round, run, w09ExecutionFor(run.synthetic, run.executed));
      if (!retestResult.ok) return w09Fail(retestResult.error || 'W09 复验处理失败');
    } else {
      var exec = w09ExecutionFor(run.synthetic, run.executed);
      // synthetic demo primary uses simulated-demo execution even though it is a primary observation.
      var obs = w09ProcessPrimaryObservation(state, round, run, exec, runMeta.crossCommitBaselineSha || null);
      if (obs && obs.versionCompatible === false) {
        // Existing alerts remain blocked, not recovered.
      }
    }
    run.gaps.sort();
    return { ok: true, state: state, idempotent: false, changed: true };
  }

  function w09BuildInitialGaps(runMeta, synthetic, version, quality) {
    var gaps = [];
    if (synthetic) gaps.push('synthetic-demo');
    else if (!runMeta.executed) {
      gaps.push('replay-not-executed');
      if (version.source === 'replay-archive-unbound') gaps.push('git-version-unverified');
    }
    if (version.source === 'replay-archive-unbound' || version.source === 'replay-synthetic-unbound') {
      if (gaps.indexOf('git-version-unverified') === -1) gaps.push('git-version-unverified');
    }
    if (version.source === 'git-worktree-unavailable' || (version.source === 'git-worktree' && !version.gitAvailable)) {
      gaps.push('git-version-unavailable');
    }
    if (!synthetic && quality && quality.status !== 'passed') {
      if (quality.status === 'failed') gaps.push('collection-failed');
      else if (quality.status === 'incomplete') gaps.push('collection-incomplete');
      else if (quality.status === 'skipped') gaps.push('collection-skipped');
      else if (quality.status === 'no-tests') gaps.push('collection-no-tests');
    }
    gaps.sort();
    return gaps;
  }

  function w09ApplyReceipt(stateInput, receipt, rawMeta) {
    var legacyMetaKeys = ['kind', 'parentRoundKey', 'version', 'executed'];
    var extendedMetaKeys = legacyMetaKeys.concat(['crossCommitBaselineSha']);
    if (!w09ExactKeys(rawMeta, legacyMetaKeys) && !w09ExactKeys(rawMeta, extendedMetaKeys)) return w09Fail('W09 巡检元数据无效');
    var crossCommitBaselineSha = null;
    if (w09HasOwn(rawMeta, 'crossCommitBaselineSha') && rawMeta.crossCommitBaselineSha !== null) {
      if (typeof rawMeta.crossCommitBaselineSha !== 'string' ||
          !(/^[0-9a-f]{40}$/.test(rawMeta.crossCommitBaselineSha) || w08IsHash64(rawMeta.crossCommitBaselineSha))) {
        return w09Fail('W09 显式基线提交 SHA 无效（需完整 40/64 位小写十六进制）');
      }
      if (rawMeta.kind === 'retest') return w09Fail('W09 复验轮次不接受跨提交基线授权');
      crossCommitBaselineSha = rawMeta.crossCommitBaselineSha;
    }
    if (rawMeta.kind !== 'initial' && rawMeta.kind !== 'retest') return w09Fail('W09 回执只能作为巡检或复验轮次加入');
    if (rawMeta.kind === 'retest') {
      if (!w08IsHash64(rawMeta.parentRoundKey)) return w09Fail('W09 复验父轮次无效');
    } else if (rawMeta.parentRoundKey !== null) {
      return w09Fail('W09 巡检轮次不得指定父轮次');
    }
    if (typeof rawMeta.executed !== 'boolean') return w09Fail('W09 执行标记无效');
    var verCheck = w09ValidateVersion(rawMeta.version);
    if (!verCheck.ok) return verCheck;
    var converted = w08ReceiptToRound(receipt);
    if (!converted.ok) return w09Fail('W07 回执校验未通过，无法加入 W09 巡检状态');
    var round = converted.round;
    var roundSynthetic = round.sourceType === 'synthetic';
    if (round.sourceType !== 'synthetic' && round.sourceType !== 'redacted-local') {
      return w09Fail('W09 仅支持本地脱敏实测或合成演示轮次');
    }
    if (roundSynthetic) {
      if (rawMeta.version.source !== 'synthetic-demo' && rawMeta.version.source !== 'replay-synthetic-unbound') {
        return w09Fail('W09 合成轮次必须使用合成版本来源');
      }
      if (rawMeta.executed) return w09Fail('W09 合成演示不得标记为实际执行');
    } else {
      if (rawMeta.version.source === 'synthetic-demo' || rawMeta.version.source === 'replay-synthetic-unbound') {
        return w09Fail('W09 实测轮次不得使用合成版本来源');
      }
    }
    var baseState;
    if (stateInput === null || stateInput === undefined) {
      baseState = w09CreateEmptyState({ synthetic: roundSynthetic });
    } else {
      var checked = w09ValidateState(stateInput);
      if (!checked.ok) return checked;
      if (checked.state.synthetic !== roundSynthetic) return w09Fail('W09 状态禁止混入合成与实测数据');
      baseState = w09Clone(checked.state);
    }
    var quality;
    if (roundSynthetic) {
      quality = { status: 'simulated', passed: true, issues: [] };
    } else {
      var assessed = w08AssessCollectionRound(receipt);
      if (!assessed.ok) return w09Fail('W09 本轮采集质量评估失败');
      var q = assessed.quality;
      var issues = [];
      q.issues.forEach(function (item) {
        var code = String(item.line || 'line') + ':' + String(item.code || 'unknown');
        if (issues.indexOf(code) === -1 && issues.length < 24) issues.push(code);
      });
      quality = { status: q.status, passed: q.passed === true, issues: issues };
    }
    var qualityCheck = w09ValidateCollectionQuality(quality);
    if (!qualityCheck.ok) return qualityCheck;
    var initialGaps = w09BuildInitialGaps(rawMeta, roundSynthetic, rawMeta.version, quality);
    var runMeta = {
      kind: rawMeta.kind,
      parentRoundKey: rawMeta.parentRoundKey,
      version: w09Clone(rawMeta.version),
      executed: rawMeta.executed,
      collectionQuality: w09Clone(quality),
      initialGaps: initialGaps,
      crossCommitBaselineSha: crossCommitBaselineSha
    };
    var result = w09IngestRound(baseState, round, runMeta);
    if (!result.ok) return result;
    if (result.idempotent) {
      return { ok: true, state: result.state, idempotent: true, roundKey: round.roundKey };
    }
    var finalized = w09FinalizeState(result.state);
    if (!finalized.ok) return finalized;
    return { ok: true, state: finalized.state, idempotent: false, roundKey: round.roundKey };
  }

  function w09ApplyArchive(stateInput, archiveRaw, rawOptions) {
    var options = rawOptions === undefined || rawOptions === null ? {} : rawOptions;
    if (!w08IsPlainObject(options)) return w09Fail('W09 回放选项无效');
    var checkedArchive = w08ValidateArchive(archiveRaw);
    if (!checkedArchive.ok) return w09Fail('W08 档案校验失败，无法离线回放');
    var archive = checkedArchive.archive;
    if (archive.rounds.length === 0) return w09Fail('W08 档案没有可回放的轮次');
    var synthetic = archive.rounds[0].sourceType === 'synthetic';
    if (archive.rounds.some(function (r) { return (r.sourceType === 'synthetic') !== synthetic; })) {
      return w09Fail('W08 档案混入合成与实测来源');
    }
    if (archive.rounds.some(function (r) { return r.sourceType !== 'synthetic' && r.sourceType !== 'redacted-local'; })) {
      return w09Fail('W08 档案来源类型不受 W09 回放支持');
    }
    var version = w09UnboundVersion(synthetic ? 'replay-synthetic-unbound' : 'replay-archive-unbound');
    var baseState;
    if (stateInput === null || stateInput === undefined) {
      baseState = w09CreateEmptyState({ synthetic: synthetic });
    } else {
      var stChecked = w09ValidateState(stateInput);
      if (!stChecked.ok) return stChecked;
      if (stChecked.state.synthetic !== synthetic) return w09Fail('W09 状态禁止混入合成与实测数据');
      baseState = w09Clone(stChecked.state);
    }
    var state = baseState;
    var processed = 0;
    var skippedExisting = 0;
    for (var i = 0; i < archive.rounds.length; i += 1) {
      var round = archive.rounds[i];
      var existing = w09FindRoundInArchive(state.archive, round.roundKey);
      var quality = { status: 'replay', passed: true, issues: [] };
      var initialGaps = w09BuildInitialGaps({ executed: false }, synthetic, version, quality);
      var runMeta = {
        kind: 'replay',
        parentRoundKey: null,
        version: w09Clone(version),
        executed: false,
        collectionQuality: w09Clone(quality),
        initialGaps: initialGaps
      };
      if (existing) {
        var existingRun = w09FindRun(state, round.roundKey);
        if (!existingRun || canonicalStringify(existing) !== canonicalStringify(round) ||
            existingRun.kind !== 'replay' || existingRun.parentRoundKey !== null ||
            canonicalStringify(existingRun.version) !== canonicalStringify(version) ||
            existingRun.executed !== false) {
          return w09Fail('W09 回放轮次键冲突（同键不同内容被拒绝）');
        }
        skippedExisting += 1;
        continue;
      }
      var res = w09IngestRound(state, round, runMeta);
      if (!res.ok) return res;
      state = res.state;
      processed += 1;
    }
    var finalized = w09FinalizeState(state);
    if (!finalized.ok) return finalized;
    return {
      ok: true,
      state: finalized.state,
      processed: processed,
      skippedExisting: skippedExisting,
      idempotent: processed === 0
    };
  }

  function w09SyntheticLine(line, targetId, targetLabel, tests, opts) {
    var cfg = opts.cfg;
    var records = tests.map(function (test) {
      return { id: test.id, status: test.status, durationMs: test.durationMs };
    });
    return {
      line: line,
      sourceType: 'synthetic',
      targetId: targetId,
      targetLabel: targetLabel,
      targetKind: 'protocol-synthetic',
      status: opts.status,
      cause: 'none',
      profile: null,
      startedAt: cfg.startedAt,
      endedAt: cfg.endedAt,
      durationMs: opts.lineDuration,
      exitCode: opts.exitCode,
      version: { adapterVersion: '1.0', targetVersion: opts.targetVersion, targetHash: null },
      testRecords: records,
      resource: {
        available: true, scope: 'synthetic', method: 'synthetic', rssUnit: 'MB',
        cpuBasis: 'logical-cpu-capacity-share', logicalCpus: 4,
        summary: { cpuAvgPct: cfg.cpu, memoryPeakMB: cfg.mem, cpuTimeMs: 20 + cfg.cpu },
        samples: [{ at: cfg.endedAt, cpuPct: cfg.cpu, memoryMB: cfg.mem }],
        reason: null
      },
      gaps: [
        { code: 'synthetic-protocol', text: '合成巡检演示，非真实测试结果' },
        { code: 'scope-limited', text: '仅代表该目标小套件，不代表全项目或整线验收' }
      ]
    };
  }

  function w09BuildSyntheticReceipt(cfg) {
    var lines = [];
    var aTests = cfg.aTests;
    var aFailed = aTests.some(function (t) { return t.status === 'failed'; });
    lines.push(w09SyntheticLine('A', 'A-W09-SYNTH', 'A 合成巡检演示线（非实测）', aTests, {
      status: aFailed ? 'failed' : 'passed', exitCode: aFailed ? 1 : 0, cfg: cfg,
      targetVersion: 'w09-synth-v1', lineDuration: 24
    }));
    if (!cfg.omitR) {
      lines.push(w09SyntheticLine('R', 'R-W09-SYNTH', 'R 合成巡检演示线（非实测）', [
        { id: 'SYN-R-01', status: 'passed', durationMs: 8 }
      ], { status: 'passed', exitCode: 0, cfg: cfg, targetVersion: 'w09-synth-v1', lineDuration: 18 }));
    }
    var hFailed = cfg.hTests.some(function (t) { return t.status === 'failed'; });
    lines.push(w09SyntheticLine('H', 'H-W09-SYNTH', 'H 合成巡检演示线（非实测）', cfg.hTests, {
      status: hFailed ? 'failed' : 'passed', exitCode: hFailed ? 1 : 0, cfg: cfg,
      targetVersion: 'w09-synth-v1', lineDuration: 14
    }));
    lines.push(w09SyntheticLine('iOS', 'IOS-W09-SYNTH', 'iOS 合成巡检演示线（非实测）', [
      { id: 'SYN-IOS-01', status: 'passed', durationMs: 6 }
    ], { status: 'passed', exitCode: 0, cfg: cfg, targetVersion: cfg.iosTargetVersion, lineDuration: 16 }));
    var built = w07BuildReceipt({
      kind: 'synthetic-protocol',
      roundId: cfg.roundId,
      title: 'W09 合成巡检告警演示（非实测）',
      generatedAt: cfg.generatedAt,
      lines: lines
    });
    return built.ok ? built.receipt : null;
  }

  function w09BuildSyntheticState() {
    var version = w09UnboundVersion('synthetic-demo');
    var state = null;
    function apply(cfg, kind, parentRoundKey) {
      var receipt = w09BuildSyntheticReceipt(cfg);
      if (!receipt) throw new Error('W09 合成演示回执构建失败');
      var meta = { kind: kind, parentRoundKey: parentRoundKey || null, version: version, executed: false };
      var res = w09ApplyReceipt(state, receipt, meta);
      if (!res.ok) throw new Error('W09 合成演示状态构建失败');
      state = res.state;
      return res.roundKey;
    }
    function aBase(a1, a2, a3, a4, a5, a6, extra) {
      var list = [
        { id: 'SYN-A-01', status: a1.status, durationMs: a1.durationMs },
        { id: 'SYN-A-02', status: a2.status, durationMs: a2.durationMs },
        { id: 'SYN-A-03', status: a3.status, durationMs: a3.durationMs },
        { id: 'SYN-A-04', status: a4.status, durationMs: a4.durationMs },
        { id: 'SYN-A-05', status: a5.status, durationMs: a5.durationMs },
        { id: 'SYN-A-06', status: a6.status, durationMs: a6.durationMs }
      ];
      if (extra) list = list.concat(extra);
      return list;
    }
    var baseA = function (i) {
      var d = [[10, 10.2, 9.8], [20, 20.4, 19.6], [30, 30.6, 29.4], [40, 40.8, 39.2], [50, 50.5, 49.5], [60, 60.4, 59.6]];
      return aBase(
        { status: 'passed', durationMs: d[0][i] },
        { status: 'passed', durationMs: d[1][i] },
        { status: 'passed', durationMs: d[2][i] },
        { status: 'passed', durationMs: d[3][i] },
        { status: 'passed', durationMs: d[4][i] },
        { status: 'passed', durationMs: d[5][i] }
      );
    };
    var baseH = [{ id: 'SYN-H-01', status: 'passed', durationMs: 5 }, { id: 'SYN-H-02', status: 'passed', durationMs: 5.5 }];
    var day1 = [
      { roundId: 'w09-synth-demo-r1', generatedAt: '2026-12-18T08:00:02.000Z', startedAt: '2026-12-18T08:00:00.000Z', endedAt: '2026-12-18T08:00:01.000Z', cpu: 6, mem: 24, iosTargetVersion: 'w09-synth-ios-v1', aTests: baseA(0), hTests: baseH, omitR: false },
      { roundId: 'w09-synth-demo-r2', generatedAt: '2026-12-18T09:00:02.000Z', startedAt: '2026-12-18T09:00:00.000Z', endedAt: '2026-12-18T09:00:01.000Z', cpu: 7, mem: 25, iosTargetVersion: 'w09-synth-ios-v1', aTests: baseA(1), hTests: baseH, omitR: false },
      { roundId: 'w09-synth-demo-r3', generatedAt: '2026-12-18T10:00:02.000Z', startedAt: '2026-12-18T10:00:00.000Z', endedAt: '2026-12-18T10:00:01.000Z', cpu: 8, mem: 26, iosTargetVersion: 'w09-synth-ios-v1', aTests: baseA(2), hTests: baseH, omitR: false }
    ];
    day1.forEach(function (cfg) { apply(cfg, 'initial', null); });
    var run4Cfg = {
      roundId: 'w09-synth-demo-r4', generatedAt: '2026-12-18T11:00:02.000Z', startedAt: '2026-12-18T11:00:00.000Z', endedAt: '2026-12-18T11:00:01.000Z',
      cpu: 9, mem: 28, iosTargetVersion: 'w09-synth-ios-v1', omitR: false,
      aTests: aBase(
        { status: 'failed', durationMs: 12 }, { status: 'passed', durationMs: 60 },
        { status: 'passed', durationMs: 95 }, { status: 'failed', durationMs: 13 },
        { status: 'passed', durationMs: 50.2 }, { status: 'passed', durationMs: 60.5 }
      ),
      hTests: baseH
    };
    var run4Key = apply(run4Cfg, 'initial', null);
    var retest4Cfg = {
      roundId: 'w09-synth-demo-rt4', generatedAt: '2026-12-18T11:05:02.000Z', startedAt: '2026-12-18T11:05:00.000Z', endedAt: '2026-12-18T11:05:01.000Z',
      cpu: 8, mem: 27, iosTargetVersion: 'w09-synth-ios-v1', omitR: false,
      aTests: aBase(
        { status: 'passed', durationMs: 10.1 }, { status: 'passed', durationMs: 20.2 },
        { status: 'passed', durationMs: 96 }, { status: 'passed', durationMs: 40.1 },
        { status: 'passed', durationMs: 50.1 }, { status: 'passed', durationMs: 60.2 }
      ),
      hTests: baseH
    };
    apply(retest4Cfg, 'retest', run4Key);
    var day2Cfg = [
      {
        roundId: 'w09-synth-demo-r5', generatedAt: '2026-12-19T09:00:02.000Z', startedAt: '2026-12-19T09:00:00.000Z', endedAt: '2026-12-19T09:00:01.000Z',
        cpu: 9, mem: 29, iosTargetVersion: 'w09-synth-ios-v1', omitR: false,
        aTests: aBase(
          { status: 'failed', durationMs: 13 }, { status: 'passed', durationMs: 20.5 },
          { status: 'passed', durationMs: 94 }, { status: 'passed', durationMs: 40.3 },
          { status: 'passed', durationMs: 50.4 }, { status: 'passed', durationMs: 60.2 }
        ),
        hTests: baseH
      },
      {
        roundId: 'w09-synth-demo-r6', generatedAt: '2026-12-19T10:00:02.000Z', startedAt: '2026-12-19T10:00:00.000Z', endedAt: '2026-12-19T10:00:01.000Z',
        cpu: 8, mem: 27, iosTargetVersion: 'w09-synth-ios-v1', omitR: true,
        aTests: aBase(
          { status: 'passed', durationMs: 10.2 }, { status: 'passed', durationMs: 20.3 },
          { status: 'passed', durationMs: 95 }, { status: 'passed', durationMs: 40.4 },
          { status: 'passed', durationMs: 50.1 }, { status: 'passed', durationMs: 60.1 }
        ),
        hTests: baseH
      },
      {
        roundId: 'w09-synth-demo-r7', generatedAt: '2026-12-19T11:00:02.000Z', startedAt: '2026-12-19T11:00:00.000Z', endedAt: '2026-12-19T11:00:01.000Z',
        cpu: 10, mem: 31, iosTargetVersion: 'w09-synth-ios-v2', omitR: false,
        aTests: aBase(
          { status: 'failed', durationMs: 12.5 }, { status: 'passed', durationMs: 20.2 },
          { status: 'passed', durationMs: 93 }, { status: 'passed', durationMs: 40.2 },
          { status: 'passed', durationMs: 50.3 }, { status: 'passed', durationMs: 180 }
        ).concat([{ id: 'SYN-A-07', status: 'passed', durationMs: 70 }]),
        hTests: [{ id: 'SYN-H-01', status: 'skipped', durationMs: 0 }, { id: 'SYN-H-02', status: 'passed', durationMs: 5.5 }]
      }
    ];
    day2Cfg.forEach(function (cfg) { apply(cfg, 'initial', null); });
    var run7Key = state.runs.filter(function (r) { return r.kind !== 'retest'; }).slice(-1)[0].roundKey;
    var retest7Cfg = {
      roundId: 'w09-synth-demo-rt7', generatedAt: '2026-12-19T11:05:02.000Z', startedAt: '2026-12-19T11:05:00.000Z', endedAt: '2026-12-19T11:05:01.000Z',
      cpu: 9, mem: 30, iosTargetVersion: 'w09-synth-ios-v2', omitR: false,
      aTests: aBase(
        { status: 'failed', durationMs: 12.8 }, { status: 'passed', durationMs: 20.1 },
        { status: 'passed', durationMs: 94 }, { status: 'passed', durationMs: 40.1 },
        { status: 'passed', durationMs: 50.2 }, { status: 'passed', durationMs: 60 },
      ).concat([{ id: 'SYN-A-07', status: 'passed', durationMs: 70.5 }]),
      hTests: [{ id: 'SYN-H-01', status: 'passed', durationMs: 5.1 }, { id: 'SYN-H-02', status: 'passed', durationMs: 5.5 }]
    };
    apply(retest7Cfg, 'retest', run7Key);
    var checked = w09ValidateState(state);
    if (!checked.ok) return null;
    return checked.state;
  }

  var W09_REASON_LABELS = Object.freeze({
    'current-failure': '当前失败（无完整可比历史）',
    'incomplete-history': '历史不完整（含缺口/不兼容/跳过等）',
    'no-prior-observed': '无此前有效观测',
    'history-pruned': '历史超过容量已裁剪',
    'new-failure': '新出现失败（此前有效通过）',
    'prior-pass': '此前有效通过',
    'persistent-failure': '持续失败（完整历史连续失败）',
    'fail-to-fail': '完整历史连续失败',
    'recurrence': '恢复后再次失败（复发）',
    'fail-pass-fail': '失败→通过→失败',
    'slowdown-threshold': '耗时同时超过相对与绝对阈值',
    'relative-absolute': '相对+绝对双阈值均满足',
    'retest-failed': '复验仍失败',
    'retest-passed-not-erasing-initial': '复验通过但保留初判失败',
    'retest-still-slow': '复验仍慢',
    'retest-normal-not-erasing-initial': '复验正常但保留初判异常',
    'target-changed': '目标标识变化',
    'profile-changed': '运行 profile 变化',
    'target-kind-changed': '目标类型变化',
    'attribution-changed': '来源/归属变化',
    'adapter-version-changed': '适配器版本变化',
    'target-version-changed': '目标版本变化',
    'resource-condition-changed': '资源配置/采样口径变化',
    'version-commit-changed': 'Git 提交变化',
    'version-dirty-changed': 'Git 脏状态变化',
    'version-source-changed': '版本来源变化',
    'git-version-unavailable': '本树 Git 版本不可用',
    'line-incompatible': '线别口径不兼容',
    'compatibility-mismatch': '兼容性不匹配',
    'coverage-present-in-retest': '复验数据已出现（不抹除初判）',
    'retest-still-missing-test': '复验仍缺测试',
    'retest-still-missing-tests': '复验仍缺测试',
    'retest-line-incomplete': '复验线别数据不完整',
    'retest-no-tests': '复验无测试结果',
    'retest-inconclusive': '复验无效/不完整',
    'retest-test-failed': '复验测试失败',
    'retest-version-changed': '复验版本变化',
    'insufficient-baseline': '基线样本不足',
    'invalid-duration': '耗时无效',
    'missing-line': '主覆盖线缺失',
    'line-unavailable': '主覆盖线不可用/未运行',
    'line-incomplete': '主覆盖线不完整/超时',
    'line-skipped': '主覆盖线跳过',
    'line-no-tests': '主覆盖线无测试',
    'missing-test': '测试缺失',
    'test-skipped': '测试跳过',
    'skipped': '跳过',
    'invalid': '状态无效',
    'invalid-line': '线别状态无效',
    'no-tests': '无测试结果',
    'compatible': '口径兼容',
    'incompatible-no-comparison': '版本或口径不兼容，不做历史对比结论',
    'retest-extra-failure': '复验发现不相关当前失败，未被忽略',
    'retest-extra-coverage': '复验发现不相关当前缺测，未被忽略',
    'recent-window': '缺口后按最近连续可比有效窗口重新判定',
    'confirmed-clean-window': '缺口后已积累足够连续有效通过证据'
  });

  function w09ReasonLabel(code) {
    return w09HasOwn(W09_REASON_LABELS, code) ? W09_REASON_LABELS[code] : String(code || '未知原因');
  }

  function w09ReasonLabels(codes) {
    if (!Array.isArray(codes)) return [];
    return codes.map(function (code) { return w09ReasonLabel(code); });
  }

  function w09RoundAliasFor(state, roundKey) {
    for (var i = 0; i < state.archive.rounds.length; i += 1) {
      if (state.archive.rounds[i].roundKey === roundKey) return w08RoundAlias(i);
    }
    return null;
  }

  function w09KindLabel(kind) {
    if (kind === 'retest') return '自动复验轮次';
    if (kind === 'replay') return '离线回放轮次';
    return '巡检轮次';
  }

  function w09ExecutionLabel(run) {
    if (run.synthetic) return '合成演示（模拟，非实际执行）';
    if (run.executed) return run.kind === 'retest' ? '真实 W07 复验采集' : '真实 W07 白名单采集';
    return '离线回放（未执行）';
  }

  function w09RetestOutcomeLabel(outcome) {
    var labels = {
      'still-anomalous': '仍异常',
      'not-reproduced': '未复现（不抹除初判）',
      'inconclusive': '无效/不完整',
      'incompatible': '不兼容'
    };
    return labels[outcome] || '未知复验结果';
  }

  function w09RetestExecutionLabel(execution) {
    var labels = {
      'actual-w07': '真实 W07 实际复采',
      'simulated-demo': '合成演示模拟复验（非实际执行）',
      'replay-evidence': '离线回放证据（未执行）'
    };
    return labels[execution] || '未知执行来源';
  }

  function w09ClassificationLabel(classification) {
    var labels = {
      new_failure: '新失败',
      persistent_failure: '持续失败',
      recurrence: '复发',
      current_failure: '当前失败（待确认/历史不完整）',
      slowdown: '性能变慢',
      coverage_missing: '覆盖/数据缺失',
      compatibility: '兼容性待复核'
    };
    return labels[classification] || '未知分类';
  }

  function w09StateLabel(state) {
    var labels = {
      passed: '通过', failed: '失败', skipped: '跳过', 'missing-line': '主覆盖线缺失',
      'line-unavailable': '主覆盖线未运行/不可用', 'line-incomplete': '主覆盖线不完整/超时',
      'line-skipped': '主覆盖线跳过', 'line-no-tests': '主覆盖线无测试',
      'missing-test': '测试缺失', 'test-skipped': '测试跳过', invalid: '状态无效',
      'invalid-line': '线别状态无效', incompatible: '不兼容', compatible: '口径兼容',
      observed: '已观测数据', 'insufficient-baseline': '基线样本不足', 'invalid-duration': '耗时无效',
      'line-incompatible': '线别口径不兼容', 'coverage-gap': '覆盖缺失',
      'incomplete-history': '历史不完整', 'history-pruned': '历史已裁剪',
      'current-test-failed': '当前测试失败', 'version-changed': '版本变化',
      'git-version-unavailable': 'Git 版本不可用', 'git-version-unverified': '版本未验证',
      'recovery-blocked-gap': '缺测/不兼容阻塞恢复', 'no-tests': '无测试结果',
      'coverage-missing': '覆盖缺失'
    };
    if (w09HasOwn(W09_STATUS_LABELS, state)) return W09_STATUS_LABELS[state];
    return w09HasOwn(labels, state) ? labels[state] : String(state || '未知状态');
  }

  function w09InitialSummary(alert) {
    var j = alert.initialJudgement;
    var typeLabel = W09_TYPE_LABELS[alert.type];
    var parts = [typeLabel];
    if (alert.type === 'failure') parts.push(w09ClassificationLabel(j.category));
    parts.push(w09StateLabel(j.state));
    if (alert.type === 'slowdown' && j.baselineMedianMs !== null && j.durationMs !== null) {
      parts.push('初判耗时 ' + j.durationMs + ' ms，基线中位数 ' + j.baselineMedianMs + ' ms（' + j.baselineSamples + ' 个样本；相对 +' + j.thresholdPct + '% / 绝对 +' + j.thresholdAbsMs + ' ms 双阈值）');
    } else if (alert.type === 'failure') {
      parts.push('初判为测试失败（缺失/不兼容不推断恢复；复验通过不抹除初判）');
    } else if (alert.type === 'coverage_missing') {
      parts.push('初判为覆盖/数据缺口（未按通过或恢复处理）');
    } else if (alert.type === 'compatibility') {
      parts.push('初判为兼容性不匹配（不兼容期间不推断恢复）');
    }
    parts.push('原因：' + w09ReasonLabels(j.reasonCodes).join('、'));
    return parts.join('；');
  }

  function w09RetestSummaryLabel(alert) {
    var s = alert.retestSummary;
    if (!s || s.total === 0) return '未复验';
    return '共 ' + s.total + ' 次：仍异常 ' + s.stillAnomalous + '，未复现 ' + s.notReproduced + '，无效/不完整 ' + s.inconclusive + '，不兼容 ' + s.incompatible;
  }

  function w09AlertPriority(alert, status) {
    if (status === 'recovered') return { priority: 'P3', priorityLabel: 'P3 · 历史已恢复', severityLabel: '历史' };
    if (alert.type === 'failure') return { priority: 'P0', priorityLabel: 'P0 · 当前失败', severityLabel: '高' };
    if (alert.type === 'slowdown') {
      if (status === 'pending') return { priority: 'P2', priorityLabel: 'P2 · 性能待确认', severityLabel: '中' };
      return { priority: 'P1', priorityLabel: 'P1 · 确认性能回归', severityLabel: '中高' };
    }
    if (alert.type === 'coverage_missing') return { priority: 'P1', priorityLabel: 'P1 · 覆盖缺口', severityLabel: '中高' };
    return { priority: 'P2', priorityLabel: 'P2 · 兼容性待复核', severityLabel: '中' };
  }

  function w09AlertAction(alert, status) {
    var text;
    if (status === 'recovered') {
      if (alert.type === 'slowdown' && alert.transientNoise) text = '已恢复：单次性能抖动未达到确认回归，后续常规巡检观察；再次异常将按复发处理';
      else text = '已恢复：历史记录保留；后续常规巡检观察，再次出现按复发处理';
    } else if (alert.type === 'failure') {
      if (status === 'pending') text = '当前测试失败待确认：核对失败测试并执行/等待实际复验与下一轮独立巡检；复验通过不能抹除初判失败';
      else if (status === 'recurrence') text = '失败复发：复核此前失败与恢复证据、修复并追加独立巡检确认恢复';
      else text = '失败持续：定位具体失败测试与脱敏证据，修复后追加独立完整巡检确认恢复';
    } else if (alert.type === 'slowdown') {
      if (status === 'pending') text = '单次性能抖动待确认（非确认回归）：等待下一轮独立巡检或实际复验；未确认前不作为退化结论';
      else if (status === 'recurrence') text = '性能变慢复发：对照固定稳健基线与资源口径复核耗时，追加独立巡检确认恢复';
      else text = '确认性能回归：对照固定稳健基线复核耗时/资源条件，追加独立巡检确认恢复';
    } else if (alert.type === 'coverage_missing') {
      text = '覆盖/数据缺失：补齐缺失、跳过、不完整或无结果的主覆盖线/测试并追加完整巡检；缺测期间不得推断恢复';
    } else {
      text = '兼容性待复核：核对本树 Git 版本、目标版本、配置与资源采样口径是否与固定基线一致；不兼容期间不推断恢复';
    }
    if (status !== 'recovered' && alert.blockedByGap) {
      text += '（受缺口/不兼容阻塞：' + (W09_GAP_CODES[alert.lastGapReason] || w09ReasonLabel(alert.lastGapReason)) + '）';
    }
    return text;
  }

  function w09NatureLabel(alert, status) {
    if (status === 'recovered') {
      if (alert.type === 'slowdown' && alert.transientNoise) return '单次抖动已消退（未确认回归）';
      return '历史已恢复（历史保留）';
    }
    if (alert.type === 'failure') return status === 'pending' ? '当前失败（待确认）' : '当前失败（持续/复发）';
    if (alert.type === 'slowdown') return status === 'pending' ? '性能抖动（待确认）' : '确认性能回归';
    if (alert.type === 'coverage_missing') return '覆盖/数据缺口';
    return '兼容性待复核';
  }

  var W09_HISTORY_ISSUE_LABELS = Object.freeze({
    'rounds-pruned': '历史轮次超过容量已裁剪',
    'alerts-pruned': '历史告警超过容量已裁剪',
    'events-pruned': '历史事件超过容量已裁剪',
    'created-event-missing': '部分告警缺少创建事件',
    'created-event-pruned': '部分告警创建事件已裁剪',
    'legacy-snapshot-missing': '旧状态事件缺少按日快照',
    'snapshot-missing': '部分事件缺少告警快照',
    'details-not-restorable': '部分告警详情缺少当时快照（不回填未来状态）',
    'evidence-round-pruned': '部分证据轮次已裁剪',
    'evidence-round-missing': '部分证据轮次缺失',
    'retest-record-missing': '部分复验记录缺失',
    'retest-round-pruned': '部分复验轮次已裁剪',
    'event-round-pruned': '部分事件轮次已裁剪',
    'unknown-alert-events': '存在已裁剪告警的事件残留',
    'baseline-round-missing': '基线轮次缺失'
  });
  var W09_HISTORY_ISSUE_ORDER = Object.keys(W09_HISTORY_ISSUE_LABELS);

  function w09EnrichAlert(alert, state) {
    var status = alert.status;
    var enriched = w09Clone(alert);
    enriched.currentStateLabel = w09StateLabel(alert.currentState);
    enriched.statusLabel = W09_STATUS_LABELS[status];
    enriched.typeLabel = W09_TYPE_LABELS[alert.type];
    enriched.lineLabel = alert.line === 'ALL' ? '全工程版本' : w08LineLabel(alert.line);
    enriched.requiresFollowUp = status !== 'recovered';
    enriched.isFollowUp = status !== 'recovered';
    var pr = w09AlertPriority(alert, status);
    enriched.priority = pr.priority;
    enriched.priorityLabel = pr.priorityLabel;
    enriched.severityLabel = pr.severityLabel;
    enriched.natureLabel = w09NatureLabel(alert, status);
    enriched.blockedByGapLabel = alert.blockedByGap ? (W09_GAP_CODES[alert.lastGapReason] || w09ReasonLabel(alert.lastGapReason)) : null;
    enriched.action = w09AlertAction(alert, status);
    enriched.advice = enriched.action;
    enriched.confirmedRegression = (alert.type === 'failure' || alert.type === 'slowdown') &&
      (status === 'persistent' || status === 'recurrence') && alert.confirmed === true;
    enriched.initialJudgement = w09Clone(alert.initialJudgement);
    enriched.initialJudgement.categoryLabel = w09ClassificationLabel(alert.initialJudgement.category);
    enriched.initialJudgement.stateLabel = w09StateLabel(alert.initialJudgement.state);
    enriched.initialJudgement.executionLabel = w09RetestExecutionLabel(alert.initialJudgement.execution);
    enriched.initialJudgement.reasonLabels = w09ReasonLabels(alert.initialJudgement.reasonCodes);
    enriched.initialJudgement.summary = w09InitialSummary(alert);
    enriched.retestSummaryLabel = w09RetestSummaryLabel(alert);
    enriched.retests = alert.retests.map(function (rt) {
      var copy = w09Clone(rt);
      copy.outcomeLabel = w09RetestOutcomeLabel(rt.outcome);
      copy.executionLabel = w09RetestExecutionLabel(rt.execution);
      copy.stateLabel = w09StateLabel(rt.state);
      copy.reasonLabels = w09ReasonLabels(rt.reasonCodes);
      copy.roundAlias = w09RoundAliasFor(state, rt.roundKey);
      copy.summary = '复验 ' + w09RetestOutcomeLabel(rt.outcome) +
        (rt.durationMs !== null ? '（耗时 ' + rt.durationMs + ' ms' + (rt.baselineMedianMs !== null ? '，基线中位数 ' + rt.baselineMedianMs + ' ms' : '') + '）' : '') +
        '；' + w09RetestExecutionLabel(rt.execution) + '；' + copy.reasonLabels.join('、');
      return copy;
    });
    var seenRefs = Object.create(null);
    enriched.evidenceRefs = [];
    alert.evidenceRefs.forEach(function (ref) {
      var key = ref.roundKey + '\u0000' + ref.role + '\u0000' + (ref.testAlias || '') + '\u0000' + ref.state;
      if (seenRefs[key]) return;
      seenRefs[key] = true;
      var copy = w09Clone(ref);
      copy.roundAlias = w09RoundAliasFor(state, ref.roundKey);
      copy.roundPresent = copy.roundAlias !== null;
      copy.lineLabel = ref.line === 'ALL' ? '全工程版本' : w08LineLabel(ref.line);
      copy.roleLabel = { initial: '初判', observed: '再次观测', recovered: '恢复', gap: '缺口', compatibility: '兼容性' }[ref.role] || ref.role;
      copy.targetTrace = ref.targetAlias ? ref.targetAlias + ' / ' + ref.sourceHash.slice(0, 12) : ref.sourceHash.slice(0, 12);
      enriched.evidenceRefs.push(copy);
    });
    if (!w09HasOwn(enriched, 'asOfRestorable')) {
      enriched.asOfRestorable = true;
      enriched.asOfHistoryIssues = [];
      enriched.asOfHistoryNote = '按所选 UTC 日末事件快照还原（未使用未来值）';
    }
    return enriched;
  }

  function w09HistoryIssueList(issues) {
    var seen = Object.create(null);
    var result = [];
    (issues || []).forEach(function (code) {
      if (w09HasOwn(W09_HISTORY_ISSUE_LABELS, code) && !seen[code]) {
        seen[code] = true;
        result.push(code);
      }
    });
    result.sort(function (a, b) {
      return W09_HISTORY_ISSUE_ORDER.indexOf(a) - W09_HISTORY_ISSUE_ORDER.indexOf(b);
    });
    return result;
  }

  function w09RetestSummaryFromOutcomeCounts(counts, total) {
    return {
      total: total,
      stillAnomalous: counts.stillAnomalous,
      notReproduced: counts.notReproduced,
      inconclusive: counts.inconclusive,
      incompatible: counts.incompatible
    };
  }

  function w09ReplayLegacyAlertEvents(asOf, alert, evs) {
    var first = evs[0];
    asOf.status = first.toStatus;
    asOf.occurrences = 1;
    asOf.confirmationCount = 1;
    asOf.confirmed = false;
    asOf.transientNoise = false;
    asOf.requiresFollowUp = asOf.status !== 'recovered';
    asOf.recoveredAt = null;
    asOf.recoveredDay = null;
    asOf.recoveredRunKey = null;
    asOf.recurrenceCount = 0;
    asOf.classification = alert.initialJudgement.category;
    asOf.currentState = alert.initialJudgement.state;
    asOf.blockedByGap = false;
    asOf.lastGapReason = null;
    asOf.lastSeenAt = first.at;
    asOf.lastSeenDay = first.day;
    asOf.updatedAt = first.at;
    asOf.updatedDay = first.day;
    for (var i = 1; i < evs.length; i += 1) {
      var ev = evs[i];
      var transition = ev.transition;
      if (transition === 'observed' || transition === 'recurrence') {
        asOf.occurrences += 1;
        if (transition === 'recurrence') asOf.recurrenceCount += 1;
        if (transition === 'observed') {
          if (ev.type === 'failure' || ev.type === 'slowdown') {
            if (ev.fromStatus === 'pending' && ev.toStatus === 'persistent') asOf.confirmationCount = Math.max(asOf.confirmationCount + 1, W09_RULES.confirmSamples);
            else if (ev.fromStatus === 'persistent' || ev.fromStatus === 'recurrence') asOf.confirmationCount += 1;
          } else if (ev.type === 'coverage_missing') {
            asOf.confirmationCount += 1;
          } else if (ev.type === 'compatibility') {
            asOf.confirmationCount += 1;
          }
        } else if (ev.type === 'failure' || ev.type === 'slowdown') {
          asOf.confirmationCount = Math.max(asOf.confirmationCount, W09_RULES.confirmSamples);
        } else if (ev.type === 'coverage_missing') {
          asOf.confirmationCount += 1;
        } else {
          asOf.confirmationCount = Math.max(asOf.confirmationCount, W09_RULES.confirmSamples);
        }
        asOf.lastSeenAt = ev.at;
        asOf.lastSeenDay = ev.day;
        asOf.recoveredAt = null;
        asOf.recoveredDay = null;
        asOf.recoveredRunKey = null;
        asOf.transientNoise = false;
      } else if (transition === 'retest') {
        if (ev.outcome === 'still-anomalous') {
          if (ev.type === 'failure' || ev.type === 'slowdown') asOf.confirmationCount = Math.max(asOf.confirmationCount + 1, W09_RULES.confirmSamples);
          else if (ev.type === 'coverage_missing') asOf.confirmationCount += 1;
        }
      } else if (transition === 'recovered') {
        asOf.recoveredAt = ev.at;
        asOf.recoveredDay = ev.day;
        asOf.recoveredRunKey = ev.roundKey;
        asOf.transientNoise = ev.type === 'slowdown' && asOf.confirmationCount < W09_RULES.confirmSamples;
      }
      asOf.status = ev.toStatus;
      asOf.requiresFollowUp = asOf.status !== 'recovered';
      asOf.confirmed = asOf.confirmationCount >= W09_RULES.confirmSamples;
      asOf.updatedAt = ev.at;
      asOf.updatedDay = ev.day;
    }
  }

  function w09AsOfAlert(alert, state, day, evs) {
    var issues = [];
    if (!evs || evs.length === 0) return { ok: false, issues: ['created-event-missing'] };
    if (evs[0].transition !== 'created') return { ok: false, issues: ['created-event-pruned'] };
    var legacy = evs.some(function (ev) { return !w09HasOwn(ev, 'snapshot'); });
    var asOf = w09Clone(alert);
    var refs = [];
    var seenRef = Object.create(null);
    var retestRecords = [];
    var retestCounts = { stillAnomalous: 0, notReproduced: 0, inconclusive: 0, incompatible: 0 };
    var retestEventCount = 0;
    var eventEpoch = null;
    var archiveRoundMap = Object.create(null);
    state.archive.rounds.forEach(function (round) { archiveRoundMap[round.roundKey] = round; });
    var allEventsWithRounds = evs;
    for (var ri = 0; ri < allEventsWithRounds.length; ri += 1) {
      if (!archiveRoundMap[allEventsWithRounds[ri].roundKey]) {
        issues.push(allEventsWithRounds[ri].transition === 'retest' ? 'retest-round-pruned' : 'event-round-pruned');
      }
    }
    if (!legacy) {
      var last = evs[evs.length - 1];
      if (!last.snapshot) return { ok: false, issues: ['snapshot-missing'] };
      var snap = last.snapshot;
      Object.keys(snap).forEach(function (key) { asOf[key] = w09Clone(snap[key]); });
      evs.forEach(function (ev) {
        if (ev.evidenceRef) {
          var key = ev.evidenceRef.roundKey + '\u0000' + ev.evidenceRef.role + '\u0000' + (ev.evidenceRef.testAlias || '') + '\u0000' + ev.evidenceRef.state;
          if (!seenRef[key]) {
            seenRef[key] = true;
            refs.push(w09Clone(ev.evidenceRef));
          }
        }
        if (ev.transition === 'retest') {
          retestEventCount += 1;
          if (ev.outcome === 'still-anomalous') retestCounts.stillAnomalous += 1;
          else if (ev.outcome === 'not-reproduced') retestCounts.notReproduced += 1;
          else if (ev.outcome === 'inconclusive') retestCounts.inconclusive += 1;
          else if (ev.outcome === 'incompatible') retestCounts.incompatible += 1;
          if (ev.retest) retestRecords.push(w09Clone(ev.retest));
          else issues.push('retest-record-missing');
        }
      });
      if (refs.length === 0) issues.push('details-not-restorable');
      asOf.evidenceRefs = refs;
      retestRecords.sort(function (a, b) {
        if (a.at !== b.at) return a.at < b.at ? -1 : 1;
        return a.roundKey < b.roundKey ? -1 : (a.roundKey > b.roundKey ? 1 : 0);
      });
      asOf.retests = retestRecords;
      asOf.retestSummary = w09RetestSummaryFromOutcomeCounts(retestCounts, retestEventCount);
      if (retestRecords.length !== retestEventCount) issues.push('retest-record-missing');
    } else {
      issues.push('legacy-snapshot-missing');
      w09ReplayLegacyAlertEvents(asOf, alert, evs);
      // Legacy events lack full snapshots: never use future fields; only use current values when no later update exists.
      if (alert.updatedDay > day || alert.updatedAt > (day + 'T23:59:59.999Z')) {
        asOf.classification = alert.initialJudgement.category;
        asOf.currentState = 'unknown';
        asOf.blockedByGap = false;
        asOf.lastGapReason = null;
        asOf.transientNoise = false;
        issues.push('details-not-restorable');
      } else {
        asOf.classification = alert.classification;
        asOf.currentState = alert.currentState;
        asOf.blockedByGap = alert.blockedByGap;
        asOf.lastGapReason = alert.lastGapReason;
        asOf.transientNoise = alert.transientNoise;
      }
      var legacyRefs = (alert.evidenceRefs || []).filter(function (ref) { return ref.day <= day; });
      legacyRefs.forEach(function (ref) {
        var key = ref.roundKey + '\u0000' + ref.role + '\u0000' + (ref.testAlias || '') + '\u0000' + ref.state;
        if (!seenRef[key]) { seenRef[key] = true; refs.push(w09Clone(ref)); }
      });
      asOf.evidenceRefs = refs;
      // Legacy retests from events where available, otherwise current records filtered strictly by day.
      var legacyRetests = (alert.retests || []).filter(function (rt) { return rt.day <= day; });
      legacyRetests.sort(function (a, b) {
        if (a.at !== b.at) return a.at < b.at ? -1 : 1;
        return a.roundKey < b.roundKey ? -1 : (a.roundKey > b.roundKey ? 1 : 0);
      });
      evs.forEach(function (ev) {
        if (ev.transition === 'retest') {
          retestEventCount += 1;
          if (ev.outcome === 'still-anomalous') retestCounts.stillAnomalous += 1;
          else if (ev.outcome === 'not-reproduced') retestCounts.notReproduced += 1;
          else if (ev.outcome === 'inconclusive') retestCounts.inconclusive += 1;
          else if (ev.outcome === 'incompatible') retestCounts.incompatible += 1;
        }
      });
      if (legacyRetests.length !== retestEventCount) {
        issues.push('retest-record-missing');
        issues.push('details-not-restorable');
      }
      asOf.retests = legacyRetests;
      asOf.retestSummary = w09RetestSummaryFromOutcomeCounts(retestCounts, retestEventCount);
    }
    asOf.evidenceRefs.forEach(function (ref) {
      if (!archiveRoundMap[ref.roundKey]) issues.push('evidence-round-pruned');
    });
    asOf.asOfRestorable = issues.length === 0;
    asOf.asOfHistoryIssues = w09HistoryIssueList(issues);
    asOf.asOfHistoryNote = asOf.asOfRestorable
      ? '按所选 UTC 日末事件快照还原（未使用未来值）'
      : '历史不可完整还原：' + asOf.asOfHistoryIssues.map(function (code) { return W09_HISTORY_ISSUE_LABELS[code] || code; }).join('、');
    return { ok: true, alert: asOf, issues: issues };
  }

  function w09BaselineAsOf(state, day, cutoffIso, issues) {
    if (!state.baseline) {
      return {
        status: 'none',
        statusLabel: '尚未建立固定基线（需要完整兼容通过样本）',
        runKeys: [],
        referenceRunKey: null,
        referenceRoundAlias: null,
        runAliases: [],
        startedAt: null,
        fixedAt: null,
        version: null,
        versionLabel: '未记录版本',
        sampleRuns: 0,
        requiredRuns: W09_RULES.baselineRuns,
        note: '固定基线需连续 ' + W09_RULES.baselineRuns + ' 轮完整兼容通过样本；建立后跨运行保持，不随最新轮次漂移。'
      };
    }
    var runMap = Object.create(null);
    state.runs.forEach(function (run) { runMap[run.roundKey] = run; });
    var referenceRun = runMap[state.baseline.referenceRunKey] || null;
    if (!referenceRun) issues.push('baseline-round-missing');
    if (!referenceRun || referenceRun.generatedAt > cutoffIso) {
      return {
        status: 'none',
        statusLabel: '截至该 UTC 日末尚未建立固定基线',
        runKeys: [],
        referenceRunKey: null,
        referenceRoundAlias: null,
        runAliases: [],
        startedAt: null,
        fixedAt: null,
        version: null,
        versionLabel: '未记录版本',
        sampleRuns: 0,
        requiredRuns: W09_RULES.baselineRuns,
        note: '截至所选 UTC 日末尚无可用固定基线样本；未回填未来基线信息。'
      };
    }
    var keysUpToDay = [];
    state.baseline.runKeys.forEach(function (key) {
      var run = runMap[key];
      if (!run || run.kind === 'retest') { issues.push('baseline-round-missing'); return; }
      if (run.generatedAt <= cutoffIso) keysUpToDay.push(key);
    });
    var fixedAsOf = state.baseline.status === 'fixed' && state.baseline.fixedAt !== null &&
      state.baseline.fixedAt <= cutoffIso && keysUpToDay.length === W09_RULES.baselineRuns;
    var status = fixedAsOf ? 'fixed' : 'collecting';
    var version = w09Clone(referenceRun.version);
    var baseRoundsUpToDay = keysUpToDay.map(function (key) { return w09RoundAliasFor(state, key); });
    keysUpToDay.forEach(function (key) {
      if (!w09FindRoundInArchive(state.archive, key)) issues.push('baseline-round-missing');
    });
    return {
      status: status,
      statusLabel: status === 'fixed'
        ? ('固定基线（' + keysUpToDay.length + '/' + W09_RULES.baselineRuns + ' 轮稳健基线样本）')
        : ('基线样本收集中（' + keysUpToDay.length + '/' + W09_RULES.baselineRuns + '，尚未做性能退化判定）'),
      runKeys: keysUpToDay,
      referenceRunKey: state.baseline.referenceRunKey,
      referenceRoundAlias: w09RoundAliasFor(state, state.baseline.referenceRunKey),
      runAliases: baseRoundsUpToDay,
      startedAt: referenceRun.generatedAt,
      fixedAt: fixedAsOf ? state.baseline.fixedAt : null,
      version: version,
      versionLabel: w09VersionLabel(version),
      sampleRuns: keysUpToDay.length,
      requiredRuns: W09_RULES.baselineRuns,
      note: status === 'fixed'
        ? '固定基线跨运行保持；性能使用基线样本中位数及相对+绝对双阈值防抖，不自动滚动。'
        : '仍在收集稳健基线样本；样本不足期间不做性能回归判定，也不把单次抖动当作确认回归。'
    };
  }

  function w09BuildDailyReport(stateInput, day) {
    var checked = w09ValidateState(stateInput);
    if (!checked.ok) return checked;
    if (!w09IsDayString(day)) return w09Fail('W09 日报日期必须为有效的 UTC YYYY-MM-DD');
    var state = checked.state;
    var stateFingerprint = w08Sha256(canonicalStringify(state));
    var cutoffIso = day + 'T23:59:59.999Z';
    var runsOnDay = state.runs.filter(function (run) { return run.day === day; });
    var runsUpToDay = state.runs.filter(function (run) { return run.day <= day; });
    var eventsOnDay = state.events.filter(function (ev) { return ev.day === day; });
    var eventsUpToDay = state.events.filter(function (ev) { return ev.day <= day; });
    var eventsByAlert = Object.create(null);
    eventsUpToDay.forEach(function (ev) {
      if (!eventsByAlert[ev.alertId]) eventsByAlert[ev.alertId] = [];
      eventsByAlert[ev.alertId].push(ev);
    });
    var historyIssues = [];
    if (state.counters.prunedRounds > 0) historyIssues.push('rounds-pruned');
    if (state.counters.prunedAlerts > 0) historyIssues.push('alerts-pruned');
    if (state.counters.prunedEvents > 0) historyIssues.push('events-pruned');
    var alertById = Object.create(null);
    state.alerts.forEach(function (alert) { alertById[alert.alertId] = alert; });
    var unknownEventAlerts = Object.create(null);
    Object.keys(eventsByAlert).forEach(function (alertId) {
      if (!alertById[alertId]) unknownEventAlerts[alertId] = true;
    });
    if (Object.keys(unknownEventAlerts).length > 0) historyIssues.push('unknown-alert-events');
    var asOfAlerts = [];
    var unrestorableAlertCount = Object.keys(unknownEventAlerts).length;
    state.alerts.forEach(function (alert) {
      if (alert.firstSeenDay > day) return;
      var built = w09AsOfAlert(alert, state, day, eventsByAlert[alert.alertId] || []);
      if (!built.ok) {
        unrestorableAlertCount += 1;
        built.issues.forEach(function (code) { historyIssues.push(code); });
        return;
      }
      built.issues.forEach(function (code) { historyIssues.push(code); });
      asOfAlerts.push(w09EnrichAlert(built.alert, state));
    });
    asOfAlerts.sort(function (a, b) { return a.alertId < b.alertId ? -1 : (a.alertId > b.alertId ? 1 : 0); });
    var historyRestoreIssues = w09HistoryIssueList(historyIssues);
    var historyRestorable = historyRestoreIssues.length === 0;
    var historyRestoreNote = historyRestorable
      ? '所选 UTC 日末状态可由保留事件快照完整还原（严格按日截止，未使用未来值）'
      : '历史不可完整还原：' + historyRestoreIssues.map(function (code) { return W09_HISTORY_ISSUE_LABELS[code] || code; }).join('、');
    var followUpAlerts = asOfAlerts.filter(function (a) { return a.status !== 'recovered'; });
    var retestsOnDay = [];
    asOfAlerts.forEach(function (alert) {
      alert.retests.forEach(function (rt) {
        if (rt.day !== day) return;
        var statusAfter = alert.status;
        var matchingEv = null;
        eventsUpToDay.forEach(function (ev) {
          if (ev.alertId === alert.alertId && ev.roundKey === rt.roundKey && ev.transition === 'retest') matchingEv = ev;
        });
        if (matchingEv) statusAfter = matchingEv.toStatus;
        retestsOnDay.push({
          alertId: alert.alertId,
          type: alert.type,
          typeLabel: alert.typeLabel,
          line: alert.line,
          lineLabel: alert.lineLabel,
          targetAlias: alert.targetAlias,
          testAlias: alert.testAlias,
          statusAfter: statusAfter,
          statusAfterLabel: W09_STATUS_LABELS[statusAfter] || statusAfter,
          roundKey: rt.roundKey,
          parentRoundKey: rt.parentRoundKey,
          roundAlias: rt.roundAlias,
          parentRoundAlias: w09RoundAliasFor(state, rt.parentRoundKey),
          day: rt.day,
          at: rt.at,
          execution: rt.execution,
          executionLabel: rt.executionLabel,
          executed: rt.executed,
          synthetic: rt.synthetic,
          outcome: rt.outcome,
          outcomeLabel: rt.outcomeLabel,
          state: rt.state,
          stateLabel: rt.stateLabel,
          durationMs: rt.durationMs,
          baselineMedianMs: rt.baselineMedianMs,
          reasonLabels: rt.reasonLabels,
          summary: rt.summary
        });
      });
    });
    retestsOnDay.sort(function (a, b) {
      if (a.at !== b.at) return a.at < b.at ? -1 : 1;
      return a.alertId < b.alertId ? -1 : (a.alertId > b.alertId ? 1 : 0);
    });
    var recoveredOnDay = [];
    var recurrenceOnDay = [];
    eventsOnDay.forEach(function (ev) {
      var base = {
        alertId: ev.alertId,
        type: ev.type,
        typeLabel: W09_TYPE_LABELS[ev.type],
        transition: ev.transition,
        fromStatus: ev.fromStatus,
        fromStatusLabel: ev.fromStatus ? (W09_STATUS_LABELS[ev.fromStatus] || ev.fromStatus) : null,
        toStatus: ev.toStatus,
        toStatusLabel: W09_STATUS_LABELS[ev.toStatus] || ev.toStatus,
        roundKey: ev.roundKey,
        roundAlias: w09RoundAliasFor(state, ev.roundKey),
        at: ev.at,
        day: ev.day
      };
      if (ev.transition === 'recovered') recoveredOnDay.push(base);
      if (ev.transition === 'recurrence') recurrenceOnDay.push(base);
    });
    var retestOutcomeCounts = { total: retestsOnDay.length, stillAnomalous: 0, notReproduced: 0, inconclusive: 0, incompatible: 0 };
    retestsOnDay.forEach(function (r) {
      if (r.outcome === 'still-anomalous') retestOutcomeCounts.stillAnomalous += 1;
      else if (r.outcome === 'not-reproduced') retestOutcomeCounts.notReproduced += 1;
      else if (r.outcome === 'inconclusive') retestOutcomeCounts.inconclusive += 1;
      else retestOutcomeCounts.incompatible += 1;
    });
    var statusCounts = { pending: 0, persistent: 0, recovered: 0, recurrence: 0, coverage_missing: 0 };
    var typeCounts = { failure: 0, slowdown: 0, coverage_missing: 0, compatibility: 0 };
    asOfAlerts.forEach(function (a) {
      statusCounts[a.status] += 1;
      typeCounts[a.type] += 1;
    });
    var dayNewAlertCount = eventsOnDay.filter(function (ev) { return ev.transition === 'created'; }).length;
    var dayMergedObservationCount = eventsOnDay.filter(function (ev) { return ev.transition === 'observed'; }).length;
    var dayRecoveredCount = eventsOnDay.filter(function (ev) { return ev.transition === 'recovered'; }).length;
    var dayRecurrenceCount = eventsOnDay.filter(function (ev) { return ev.transition === 'recurrence'; }).length;
    var touchedIds = Object.create(null);
    eventsOnDay.forEach(function (ev) { touchedIds[ev.alertId] = true; });
    var stateTotalOccurrences = 0;
    var stateMergedOccurrences = 0;
    asOfAlerts.forEach(function (a) {
      stateTotalOccurrences += a.occurrences;
      stateMergedOccurrences += Math.max(0, a.occurrences - 1);
    });
    var estimatedSummary = {
      alertsTotal: asOfAlerts.length,
      followUpCount: followUpAlerts.length,
      activeAlertsCount: followUpAlerts.length,
      dayNewAlertCount: dayNewAlertCount,
      dayMergedObservationCount: dayMergedObservationCount,
      dayAlertsTouchedCount: Object.keys(touchedIds).length,
      dayRecoveredCount: dayRecoveredCount,
      dayRecurrenceCount: dayRecurrenceCount,
      dayCoverageMissingCount: asOfAlerts.filter(function (a) { return a.type === 'coverage_missing' && a.status === 'coverage_missing'; }).length,
      dayRetestCount: retestOutcomeCounts.total,
      dayRetestStillAnomalous: retestOutcomeCounts.stillAnomalous,
      dayRetestNotReproduced: retestOutcomeCounts.notReproduced,
      dayRetestInconclusive: retestOutcomeCounts.inconclusive,
      dayRetestIncompatible: retestOutcomeCounts.incompatible,
      pendingCount: statusCounts.pending,
      persistentCount: statusCounts.persistent,
      recoveredCount: statusCounts.recovered,
      recurrenceCount: statusCounts.recurrence,
      coverageMissingCount: statusCounts.coverage_missing,
      confirmedRegressionCount: asOfAlerts.filter(function (a) { return a.confirmedRegression === true; }).length,
      pendingUnconfirmedCount: asOfAlerts.filter(function (a) { return a.type === 'failure' || a.type === 'slowdown' ? a.status === 'pending' : false; }).length,
      transientNoiseRecoveredCount: asOfAlerts.filter(function (a) { return a.transientNoise === true; }).length,
      blockedAlertCount: asOfAlerts.filter(function (a) { return a.status !== 'recovered' && a.blockedByGap === true; }).length,
      stateTotalOccurrences: stateTotalOccurrences,
      stateMergedOccurrences: stateMergedOccurrences,
      stateFollowUpAlerts: followUpAlerts.length,
      stateAlertsTotal: asOfAlerts.length
    };
    var collectionFailedCount = runsOnDay.filter(function (run) { return run.collectionQuality.passed !== true; }).length;
    var executedPrimaryRuns = runsOnDay.filter(function (run) { return run.executed && !run.synthetic && run.kind !== 'retest'; }).length;
    var executedRetestRuns = runsOnDay.filter(function (run) { return run.executed && !run.synthetic && run.kind === 'retest'; }).length;
    var replayRuns = runsOnDay.filter(function (run) { return !run.executed && !run.synthetic; }).length;
    var simulatedRuns = runsOnDay.filter(function (run) { return run.synthetic; }).length;
    var healthStatus = runsOnDay.length === 0 ? 'no-data'
      : (followUpAlerts.length > 0 || collectionFailedCount > 0 ? 'attention' : 'ok');
    var healthLabels = { ok: '正常（无待跟进告警）', attention: '需关注（存在待跟进告警或采集缺口）', 'no-data': '无巡检记录（数据缺口）' };
    var patrolHealth = {
      status: healthStatus,
      statusLabel: healthLabels[healthStatus],
      day: day,
      runsTotal: runsOnDay.length,
      primaryRuns: runsOnDay.filter(function (run) { return run.kind !== 'retest'; }).length,
      retestRuns: runsOnDay.filter(function (run) { return run.kind === 'retest'; }).length,
      executedPrimaryRuns: executedPrimaryRuns,
      executedRetestRuns: executedRetestRuns,
      executedRuns: runsOnDay.filter(function (run) { return run.executed === true; }).length,
      replayRuns: replayRuns,
      simulatedRuns: simulatedRuns,
      collectionFailedRuns: collectionFailedCount,
      firstRunAt: runsOnDay.length ? runsOnDay[0].generatedAt : null,
      lastRunAt: runsOnDay.length ? runsOnDay[runsOnDay.length - 1].generatedAt : null
    };
    var runEnriched = runsOnDay.map(function (run) {
      var copy = w09Clone(run);
      copy.roundAlias = w09RoundAliasFor(state, run.roundKey);
      copy.roundPresent = copy.roundAlias !== null;
      copy.parentRoundAlias = run.parentRoundKey ? w09RoundAliasFor(state, run.parentRoundKey) : null;
      copy.kindLabel = w09KindLabel(run.kind);
      copy.executionLabel = w09ExecutionLabel(run);
      copy.versionLabel = w09VersionLabel(run.version);
      copy.collectionQualityLabel = w09CollectionQualityLabel(run.collectionQuality);
      copy.gapDetails = run.gaps.map(function (code) { return { code: code, label: W09_GAP_CODES[code] || code }; });
      copy.knownGapLabels = run.knownGaps.map(function (line) { return W09_KNOWN_GAP_LABELS[line] || (line + ' 已知缺口'); });
      copy.isBaselineRun = !!(state.baseline && state.baseline.runKeys.indexOf(run.roundKey) !== -1);
      return copy;
    });
    var baselineEnriched = w09BaselineAsOf(state, day, cutoffIso, historyIssues);
    historyRestoreIssues = w09HistoryIssueList(historyIssues);
    historyRestorable = historyRestoreIssues.length === 0;
    historyRestoreNote = historyRestorable
      ? '所选 UTC 日末状态可由保留事件快照完整还原（严格按日截止，未使用未来值）'
      : '历史不可完整还原：' + historyRestoreIssues.map(function (code) { return W09_HISTORY_ISSUE_LABELS[code] || code; }).join('、');
    var gapSet = Object.create(null);
    runsOnDay.forEach(function (run) { run.gaps.forEach(function (code) { gapSet[code] = true; }); });
    if (runsOnDay.length === 0) gapSet['no-patrol-runs'] = true;
    if (baselineEnriched.status !== 'fixed') {
      if (runsOnDay.length > 0) gapSet['baseline-collecting'] = true;
    }
    if (state.counters.prunedRounds > 0 || state.counters.prunedAlerts > 0) gapSet['history-pruned'] = true;
    if (state.counters.prunedEvents > 0) gapSet['event-log-truncated'] = true;
    if (!historyRestorable) gapSet['history-unrestorable'] = true;
    if (runsOnDay.some(function (run) { return run.version.source === 'git-worktree-unavailable' || (run.version.source === 'git-worktree' && !run.version.gitAvailable); })) {
      gapSet['git-version-unavailable'] = true;
    }
    if (runsOnDay.some(function (run) { return run.version.source === 'replay-archive-unbound' || run.version.source === 'replay-synthetic-unbound'; })) {
      gapSet['git-version-unverified'] = true;
    }
    asOfAlerts.forEach(function (alert) {
      if (alert.status === 'recovered' || !alert.blockedByGap) return;
      gapSet['recovery-blocked-gap'] = true;
      if (alert.lastGapReason && w09HasOwn(W09_GAP_CODES, alert.lastGapReason)) gapSet[alert.lastGapReason] = true;
    });
    var gapCodes = W09_GAP_CODES_LIST.filter(function (code) { return gapSet[code] === true; });
    var gaps = gapCodes.map(function (code) { return { code: code, label: W09_GAP_CODES[code] }; });
    var knownGapMap = Object.create(null);
    runsOnDay.forEach(function (run) {
      run.knownGaps.forEach(function (line) {
        if (!knownGapMap[line]) knownGapMap[line] = { line: line, lineLabel: w08LineLabel(line), label: W09_KNOWN_GAP_LABELS[line], count: 0, roundKeys: [], roundAliases: [] };
        knownGapMap[line].count += 1;
        knownGapMap[line].roundKeys.push(run.roundKey);
        knownGapMap[line].roundAliases.push(w09RoundAliasFor(state, run.roundKey));
      });
    });
    var knownGaps = ['V', 'T', 'D', 'W'].filter(function (line) { return !!knownGapMap[line]; }).map(function (line) { return knownGapMap[line]; });
    var anyExecuted = runsUpToDay.some(function (run) { return run.executed && !run.synthetic; });
    var anyReplay = runsUpToDay.some(function (run) { return !run.executed && !run.synthetic; });
    var anySynthetic = runsUpToDay.some(function (run) { return run.synthetic; });
    var sourceLabel = state.synthetic ? '合成演示（非实测；已排除真实告警与合并结论）'
      : (anyExecuted && anyReplay ? '本地脱敏实测巡检（含离线回放轮次）'
        : (anyExecuted ? '本地脱敏实测巡检（真实执行）' : '离线回放（未执行真实采集）'));
    var executionSummary = {
      realExecutedRuns: runsUpToDay.filter(function (run) { return run.executed && !run.synthetic; }).length,
      simulatedRuns: runsUpToDay.filter(function (run) { return run.synthetic; }).length,
      replayRuns: runsUpToDay.filter(function (run) { return !run.executed && !run.synthetic; }).length,
      anyRealExecuted: anyExecuted,
      anyReplay: anyReplay,
      anySynthetic: anySynthetic
    };
    var uniqueRunVersions = Object.create(null);
    var uniqueRunVersionOrder = [];
    runsUpToDay.forEach(function (run) {
      var key = run.version.source + '|' + run.version.gitAvailable + '|' + run.version.gitCommit + '|' + run.version.gitDirty;
      if (!uniqueRunVersions[key]) {
        uniqueRunVersions[key] = {
          source: run.version.source,
          gitAvailable: run.version.gitAvailable,
          gitCommit: run.version.gitCommit,
          gitDirty: run.version.gitDirty,
          versionLabel: w09VersionLabel(run.version),
          crossCommitAuthorized: false,
          roundKeys: [],
          roundAliases: []
        };
        uniqueRunVersionOrder.push(key);
      }
      uniqueRunVersions[key].roundKeys.push(run.roundKey);
      uniqueRunVersions[key].roundAliases.push(w09RoundAliasFor(state, run.roundKey));
      if (run.gaps.indexOf('cross-commit-baseline') !== -1) uniqueRunVersions[key].crossCommitAuthorized = true;
    });
    var comparisonRuns = uniqueRunVersionOrder.map(function (key) { return uniqueRunVersions[key]; });
    var crossCommitComparison = runsUpToDay.some(function (run) { return run.gaps.indexOf('cross-commit-baseline') !== -1; });
    var baselineCommitInfo = baselineEnriched.version ? {
      source: baselineEnriched.version.source,
      gitAvailable: baselineEnriched.version.gitAvailable,
      gitCommit: baselineEnriched.version.gitCommit,
      gitDirty: baselineEnriched.version.gitDirty,
      versionLabel: w09VersionLabel(baselineEnriched.version)
    } : null;
    var crossCommits = comparisonRuns.filter(function (item) { return item.crossCommitAuthorized; });
    var comparisonCommitNote = crossCommitComparison
      ? ('跨干净提交比较已显式授权：固定基线 ' + (baselineCommitInfo && baselineCommitInfo.gitCommit ? baselineCommitInfo.gitCommit : '—') +
        '（干净）→ 当前 ' + crossCommits.map(function (item) { return item.gitCommit; }).join('、') +
        '（干净）；仍校验目标版本/配置/资源口径，不自动信任脏树或未知版本。')
      : '默认保守比较：未显式授权跨提交时，提交/脏状态变化不作跨提交对比结论；仍列出基线提交与当前轮次提交，目标/配置/资源口径必须兼容。';
    var comparisonCommits = {
      crossCommit: crossCommitComparison,
      baseline: baselineCommitInfo,
      runs: comparisonRuns,
      note: comparisonCommitNote
    };
    var activityTimes = [];
    runsUpToDay.forEach(function (run) { activityTimes.push(run.generatedAt); });
    eventsUpToDay.forEach(function (ev) { activityTimes.push(ev.at); });
    var generatedAt = activityTimes.length
      ? new Date(Math.max.apply(null, activityTimes.map(function (ts) { return Date.parse(ts); }))).toISOString()
      : cutoffIso;
    var limitations = W09_LIMITATIONS.slice();
    if (historyRestorable) limitations.push('所选 UTC 日末状态可由保留事件快照完整还原；展示、汇总和证据严格按日截止，未使用未来值。');
    else limitations.push('所选 UTC 日末历史因容量裁剪或旧格式缺少快照而不可完整还原；未回填未来值，展示、汇总和证据仅含可证明的当日记录。');
    limitations.push('报告内嵌 state 为完整当前状态快照（含其他日期与未来轮次），仅用于回读与切换日期；不参与本日报的展示、汇总或证据。');
    var stateSnapshotNote = '内嵌 state 为完整当前状态快照（含所有日期与未来轮次），仅供回读/切换日期；展示、汇总、健康、基线、复验与证据严格按所选 UTC 日末截止，不使用未来值。';
    var report = {
      reportType: W09_REPORT_FORMAT,
      formatVersion: W09_REPORT_VERSION,
      deterministic: true,
      generatedAt: generatedAt,
      day: day,
      timezone: 'UTC',
      asOfMode: 'utc-day-end',
      asOfCutoff: cutoffIso,
      historyRestorable: historyRestorable,
      historyRestoreIssues: historyRestoreIssues,
      historyRestoreNote: historyRestoreNote,
      unrestorableAlertCount: unrestorableAlertCount,
      stateSnapshotNote: stateSnapshotNote,
      sourceMode: state.sourceMode,
      synthetic: state.synthetic,
      sourceLabel: sourceLabel,
      executionSummary: executionSummary,
      comparisonCommits: comparisonCommits,
      stateFingerprint: stateFingerprint,
      rules: w09Clone(W09_RULES),
      baseline: baselineEnriched,
      patrolHealth: patrolHealth,
      summary: estimatedSummary,
      alerts: asOfAlerts,
      followUpAlerts: followUpAlerts,
      recoveredOnDay: recoveredOnDay,
      recurrenceOnDay: recurrenceOnDay,
      retestsOnDay: retestsOnDay,
      runs: runEnriched,
      gaps: gaps,
      gapCodes: gapCodes,
      knownGaps: knownGaps,
      projectSummaryNote: W09_PROJECT_SUMMARY_NOTE,
      limitations: limitations,
      state: w09Clone(state)
    };
    return { ok: true, report: report };
  }

  function w09ValidateDailyReport(raw) {
    if (typeof raw === 'string') {
      if (utf8ByteLength(raw) > W09_MAX_REPORT_BYTES) return w09Fail('W09 日报超过容量上限');
      var parsed;
      try { parsed = JSON.parse(raw.charCodeAt(0) === 0xfeff ? raw.slice(1) : raw); } catch (error) {
        return w09Fail('W09 日报不是有效 JSON');
      }
      raw = parsed;
    }
    var expectedKeys = ['reportType', 'formatVersion', 'deterministic', 'generatedAt', 'day', 'timezone', 'asOfMode', 'asOfCutoff', 'historyRestorable', 'historyRestoreIssues', 'historyRestoreNote', 'unrestorableAlertCount', 'stateSnapshotNote', 'sourceMode', 'synthetic', 'sourceLabel', 'executionSummary', 'comparisonCommits', 'stateFingerprint', 'rules', 'baseline', 'patrolHealth', 'summary', 'alerts', 'followUpAlerts', 'recoveredOnDay', 'recurrenceOnDay', 'retestsOnDay', 'runs', 'gaps', 'gapCodes', 'knownGaps', 'projectSummaryNote', 'limitations', 'state'];
    if (!w09ExactKeys(raw, expectedKeys)) return w09Fail('W09 日报字段无效');
    if (raw.reportType !== W09_REPORT_FORMAT || raw.formatVersion !== W09_REPORT_VERSION) return w09Fail('W09 日报格式或版本不受支持');
    if (raw.deterministic !== true) return w09Fail('W09 日报确定性标记无效');
    if (!w09IsDayString(raw.day) || raw.timezone !== 'UTC') return w09Fail('W09 日报日期或时区无效');
    if (!w08IsHash64(raw.stateFingerprint)) return w09Fail('W09 日报状态指纹无效');
    var stChecked = w09ValidateState(raw.state);
    if (!stChecked.ok) return stChecked;
    if (w08Sha256(canonicalStringify(stChecked.state)) !== raw.stateFingerprint) return w09Fail('W09 日报状态指纹不一致');
    var rebuilt = w09BuildDailyReport(stChecked.state, raw.day);
    if (!rebuilt.ok) return rebuilt;
    if (canonicalStringify(rebuilt.report) !== canonicalStringify(raw)) return w09Fail('W09 日报与嵌入状态不一致（回读校验失败）');
    return { ok: true, report: raw, state: stChecked.state };
  }

  function parseW09DailyReportText(text) {
    if (typeof text !== 'string') return w09Fail('W09 日报内容无法读取为文本');
    if (utf8ByteLength(text) > W09_MAX_REPORT_BYTES) return w09Fail('W09 日报超过容量上限');
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(source); } catch (error) { return w09Fail('W09 日报不是有效 JSON'); }
    return w09ValidateDailyReport(raw);
  }

  function w09SerializeDailyReportJson(report) {
    var checked = w09ValidateDailyReport(report);
    if (!checked.ok) return null;
    var text = JSON.stringify(checked.report, null, 2) + '\n';
    if (utf8ByteLength(text) > W09_MAX_REPORT_BYTES) return null;
    return text;
  }

  function w09DailyReportFileNames(day) {
    if (!w09IsDayString(day)) return null;
    return {
      state: 'w09-patrol-state.redacted.json',
      markdown: 'w09-daily-' + day + '.redacted.md',
      json: 'w09-daily-' + day + '.redacted.json'
    };
  }

  function w09MdCell(value) {
    return String(value === null || value === undefined ? '—' : value).replace(/\\/g, '\\\\').replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
  }

  function w09RenderDailyMarkdown(report) {
    var checked = w09ValidateDailyReport(report);
    if (!checked.ok) return null;
    var r = checked.report;
    var lines = [];
    lines.push('# U-AETHERIA W09 分线巡检与告警日报');
    lines.push('');
    lines.push('- 报告日：' + r.day + '（时区 ' + r.timezone + '；严格按所选 UTC 日末 ' + r.asOfCutoff + ' 截止，未运行区间显示数据缺口）');
    lines.push('- 数据来源：' + r.sourceLabel);
    lines.push('- 生成/截至：' + r.generatedAt + '（展示、汇总、健康、基线、复验与证据均按 UTC 日末截止）');
    lines.push('- 历史还原：' + (r.historyRestorable ? '可完整还原' : '不可完整还原') + '（' + r.historyRestoreNote + '；不可还原告警数 ' + r.unrestorableAlertCount + '）');
    lines.push('- 完整状态快照指纹：' + r.stateFingerprint + '（内嵌 state 仅供回读/切日，不参与本日报展示/汇总）');
    lines.push('- 规则版本：' + r.rules.rulesVersion);
    lines.push('');
    lines.push('> 限制：本报告来自显式本地巡检/离线回放/合成演示，不代表连续在线观测；' + r.projectSummaryNote + '。');
    lines.push('> 状态快照：' + r.stateSnapshotNote);
    lines.push('');
    lines.push('## 巡检健康');
    lines.push('');
    lines.push('- 状态：' + r.patrolHealth.statusLabel);
    lines.push('- 当日轮次：共 ' + r.patrolHealth.runsTotal + '（巡检 ' + r.patrolHealth.primaryRuns + '、复验 ' + r.patrolHealth.retestRuns + '；真实执行 ' + r.patrolHealth.executedRuns + '，回放 ' + r.patrolHealth.replayRuns + '，合成演示 ' + r.patrolHealth.simulatedRuns + '）');
    lines.push('- 采集质量问题轮次：' + r.patrolHealth.collectionFailedRuns);
    lines.push('- 起止时间（UTC）：' + (r.patrolHealth.firstRunAt || '无') + ' → ' + (r.patrolHealth.lastRunAt || '无'));
    lines.push('');
    lines.push('## 基线与版本');
    lines.push('');
    lines.push('- 基线：' + r.baseline.statusLabel);
    lines.push('- 版本：' + r.baseline.versionLabel);
    lines.push('- 参考轮次：' + (r.baseline.referenceRoundAlias || '无') + '；基线轮次：' + (r.baseline.runAliases.length ? r.baseline.runAliases.join('、') : '无'));
    lines.push('- 说明：' + r.baseline.note);
    lines.push('- 比较提交/跨提交：' + r.comparisonCommits.note);
    if (r.comparisonCommits.baseline) {
      lines.push('  - 固定基线提交：' + (r.comparisonCommits.baseline.gitCommit || '不可用') + '（' + r.comparisonCommits.baseline.versionLabel + '）');
    }
    r.comparisonCommits.runs.forEach(function (item, idx) {
      lines.push('  - 截至当日轮次提交 ' + (idx + 1) + '：' + (item.gitCommit || '不可用') + '（' + item.versionLabel + '；轮次 ' + (item.roundAliases.join('、') || '—') + '；跨提交授权 ' + (item.crossCommitAuthorized ? '是' : '否') + '）');
    });
    lines.push('');
    lines.push('## 当日汇总（问题数 / 去重 / 恢复 / 仍需跟进 / 复验）');
    lines.push('');
    lines.push('| 指标 | 数值 |');
    lines.push('| --- | --- |');
    var s = r.summary;
    lines.push('| 当日新增告警（按稳定身份去重） | ' + s.dayNewAlertCount + ' |');
    lines.push('| 当日重复观测合并（去重） | ' + s.dayMergedObservationCount + ' |');
    lines.push('| 当日涉及告警（去重后） | ' + s.dayAlertsTouchedCount + ' |');
    lines.push('| 当日恢复 | ' + s.dayRecoveredCount + ' |');
    lines.push('| 当日复发 | ' + s.dayRecurrenceCount + ' |');
    lines.push('| 当日覆盖缺失告警（仍存在） | ' + s.dayCoverageMissingCount + ' |');
    lines.push('| 当日复验次数 | ' + s.dayRetestCount + '（仍异常 ' + s.dayRetestStillAnomalous + '，未复现 ' + s.dayRetestNotReproduced + '，无效 ' + s.dayRetestInconclusive + '，不兼容 ' + s.dayRetestIncompatible + '） |');
    lines.push('| 待确认 | ' + s.pendingCount + ' |');
    lines.push('| 持续 | ' + s.persistentCount + ' |');
    lines.push('| 复发（当前仍跟进） | ' + s.recurrenceCount + ' |');
    lines.push('| 覆盖缺失（当前仍存在） | ' + s.coverageMissingCount + ' |');
    lines.push('| 历史已恢复 | ' + s.recoveredCount + ' |');
    lines.push('| 仍需跟进告警 | ' + s.followUpCount + ' |');
    lines.push('| 确认回归（失败/性能） | ' + s.confirmedRegressionCount + ' |');
    lines.push('| 待确认未确认抖动/失败 | ' + s.pendingUnconfirmedCount + ' |');
    lines.push('| 单次抖动已消退（未确认回归） | ' + s.transientNoiseRecoveredCount + ' |');
    lines.push('| 受缺口/不兼容阻塞告警 | ' + s.blockedAlertCount + ' |');
    lines.push('| 截至当日末状态累计告警/出现次数/合并去重 | ' + s.stateAlertsTotal + ' / ' + s.stateTotalOccurrences + ' / ' + s.stateMergedOccurrences + ' |');
    lines.push('');
    lines.push('## 仍需跟进告警（' + r.followUpAlerts.length + '）');
    lines.push('');
    if (r.followUpAlerts.length === 0) {
      lines.push('无仍需跟进告警。');
      lines.push('');
    }
    r.followUpAlerts.forEach(function (a) {
      lines.push('### ' + a.priorityLabel + ' · ' + a.typeLabel + ' · ' + a.lineLabel + (a.targetAlias ? ' · ' + a.targetAlias : '') + (a.testAlias ? ' / ' + a.testAlias : ''));
      lines.push('');
      lines.push('- 告警标识/身份：' + a.alertId + '；类型 ' + a.typeLabel + '；状态 ' + a.statusLabel + '（' + a.natureLabel + '）');
      lines.push('- 首次/最近：' + a.firstSeenAt + ' → ' + a.lastSeenAt + '（UTC 日 ' + a.firstSeenDay + ' → ' + a.lastSeenDay + '）；出现 ' + a.occurrences + ' 次；确认次数 ' + a.confirmationCount + '；复发 ' + a.recurrenceCount + ' 次');
      lines.push('- 初判：' + a.initialJudgement.summary + '（来源：' + a.initialJudgement.executionLabel + '；轮次 ' + (a.initialJudgement.roundKey ? a.initialJudgement.roundKey.slice(0, 12) : '—') + '）');
      lines.push('- 复验：' + a.retestSummaryLabel);
      a.retests.forEach(function (rt) {
        lines.push('  - 复验 ' + (rt.roundAlias || rt.roundKey.slice(0, 12)) + '（' + rt.at + '，' + rt.executionLabel + '）：' + rt.summary);
      });
      if (a.blockedByGap) lines.push('- 缺口阻塞：' + a.blockedByGapLabel + '（未据此推断恢复）');
      if (a.asOfRestorable === false) lines.push('- 历史还原：' + a.asOfHistoryNote);
      lines.push('- 建议：' + a.action);
      lines.push('- 证据：' + a.evidenceRefs.map(function (ref) {
        return ref.roundAlias ? (ref.roundAlias + ' ' + ref.lineLabel + ' ' + ref.roleLabel + ' ' + ref.state + ' sourceHash=' + ref.sourceHash.slice(0, 12)) : ('已裁剪轮次 ' + ref.roundKey.slice(0, 12) + ' ' + ref.roleLabel + ' ' + ref.state);
      }).join('；'));
      lines.push('');
    });
    lines.push('## 当日恢复 / 复发 / 复验');
    lines.push('');
    lines.push('- 当日恢复：' + (r.recoveredOnDay.length ? r.recoveredOnDay.map(function (item) { return item.alertId + '（' + item.typeLabel + '，' + (item.roundAlias || item.roundKey.slice(0, 12)) + '）'; }).join('；') : '无'));
    lines.push('- 当日复发：' + (r.recurrenceOnDay.length ? r.recurrenceOnDay.map(function (item) { return item.alertId + '（' + item.typeLabel + '，' + (item.roundAlias || item.roundKey.slice(0, 12)) + '）'; }).join('；') : '无'));
    lines.push('- 当日复验：' + (r.retestsOnDay.length ? r.retestsOnDay.map(function (rt) { return rt.alertId + ' → ' + rt.outcomeLabel + '（' + rt.executionLabel + '，' + (rt.roundAlias || rt.roundKey.slice(0, 12)) + '）'; }).join('；') : '无'));
    lines.push('');
    lines.push('## 当日运行轮次（' + r.runs.length + '）');
    lines.push('');
    if (r.runs.length === 0) {
      lines.push('当日没有巡检记录（数据缺口）。');
      lines.push('');
    } else {
      lines.push('| 轮次 | 类型 | 时间（UTC） | 执行来源 | 版本 | 采集质量 | 基线样本 | 已知缺口 | 缺口 |');
      lines.push('| --- | --- | --- | --- | --- | --- | --- | --- | --- |');
      r.runs.forEach(function (run) {
        lines.push('| ' + w09MdCell(run.roundAlias || run.roundKey.slice(0, 12)) + ' | ' + w09MdCell(run.kindLabel) +
          ' | ' + w09MdCell(run.generatedAt) + ' | ' + w09MdCell(run.executionLabel) +
          ' | ' + w09MdCell(run.versionLabel) + ' | ' + w09MdCell(run.collectionQualityLabel) +
          ' | ' + (run.isBaselineRun ? '是' : '否') + ' | ' + w09MdCell(run.knownGaps.join('、') || '无') +
          ' | ' + w09MdCell(run.gapDetails.map(function (g) { return g.label; }).join('；') || '无') + ' |');
      });
      lines.push('');
    }
    lines.push('## 数据缺口与已知未接入缺口');
    lines.push('');
    lines.push('- 数据缺口：' + (r.gaps.length ? r.gaps.map(function (g) { return g.label + '（' + g.code + '）'; }).join('；') : '无'));
    lines.push('- 已知未接入/未运行缺口（非失败、非告警）：' + (r.knownGaps.length ? r.knownGaps.map(function (g) { return g.lineLabel + '：' + g.label + '（' + g.count + ' 轮）'; }).join('；') : '无'));
    lines.push('');
    lines.push('## 限制与隔离');
    lines.push('');
    r.limitations.forEach(function (item) { lines.push('- ' + item); });
    lines.push('');
    var md = lines.join('\n');
    if (utf8ByteLength(md) > W09_MAX_REPORT_BYTES) return null;
    return md;
  }



  // ===== W10 工程质量门禁与自动化决策中心 =====
  var W10_POLICY_FORMAT = 'u-aetheria-w10-gate-policy';
  var W10_POLICY_VERSION = '1.0';
  var W10_WAIVERS_FORMAT = 'u-aetheria-w10-waiver-declarations';
  var W10_WAIVERS_VERSION = '1.0';
  var W10_REPORT_FORMAT = 'u-aetheria-w10-gate-report';
  var W10_REPORT_VERSION = '1.0';
  var W10_RULES_VERSION = 'w10-rules/1';
  var W10_MAX_POLICY_BYTES = 64 * 1024;
  var W10_MAX_WAIVERS_BYTES = 256 * 1024;
  var W10_MAX_REPORT_BYTES = 4 * 1024 * 1024;
  var W10_EXIT_CODES = Object.freeze({ pass: 0, warn: 10, blocked: 20, insufficient: 30 });
  var W10_DECISION_LABELS = Object.freeze({
    pass: '通过（仅本地建议，不授予合并权限）',
    warn: '警告（需关注/已豁免，豁免不改变原始事实）',
    blocked: '阻断',
    insufficient: '证据不足'
  });
  var W10_MODE_LABELS = Object.freeze({
    precheck: '提交前预检（仅开发参考）',
    merge: '合并前评估（仅本地建议，不授予合并权限）'
  });
  var W10_SEVERITIES = ['blocker', 'insufficient', 'warning', 'info'];
  var W10_SEVERITY_LABELS = Object.freeze({
    blocker: '阻断',
    insufficient: '证据不足/缺口',
    warning: '警告',
    info: '信息'
  });
  var W10_LINE_ORDER = ['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W'];
  var W10_LINE_LABELS = Object.freeze({
    A: 'A 线', R: 'R 线', H: 'H 线', iOS: 'iOS 线',
    V: 'V 线（已知未接入缺口）', T: 'T 线（已知未接入缺口）',
    D: 'D 线（已知未接入缺口）', W: 'W 线（工作台自观测已知缺口）',
    ALL: '全工程/跨线'
  });
  var W10_KNOWN_GAP_LINES = ['V', 'T', 'D', 'W'];
  var W10_PRIMARY_LINES = ['A', 'R', 'H', 'iOS'];
  var W10_BUDGET_METRICS = Object.freeze({
    'test-duration-ms': { unit: 'ms', scope: 'per-test', label: '测试耗时' },
    'cpu-avg-pct': { unit: 'pct', scope: 'per-line-run', label: '平均 CPU 占用' },
    'memory-peak-mb': { unit: 'MB', scope: 'per-line-run', label: '峰值 RSS 内存' },
    'cpu-time-ms': { unit: 'ms', scope: 'per-line-run', label: '累计 CPU 时间' }
  });
  var W10_WAIVABLE_SLOWDOWN_RULE = 'W09-SLOWDOWN';
  var W10_KNOWN_GAP_LABELS = Object.freeze({
    V: 'V 线未接入/未运行缺口（非失败）',
    T: 'T 线未接入/未运行缺口（非失败）',
    D: 'D 线未接入/未运行缺口（非失败）',
    W: 'W 工作台无法自观测缺口（非失败）'
  });
  var W10_NOTICE = '本报告仅作本地工程门禁建议，绝不授予合并、发布或审批权限；声明完整度不代表已核验实际日志、签名或真实运行；真实与合成证据严格隔离，合成演示永不产生真实放行退出信号。';
  var W10_POLICY_BOUNDARIES = Object.freeze([
    'W09 分线巡检为 A/R/H/iOS 小型白名单套件，不是全项目检查，不能替代四组 scripts/local_checks.py 项目检查。',
    'V/T/D/W 为既有已知未接入/未运行/不可自观测缺口：明确列出但不计为失败、不授予通过分、也不冒充已覆盖。',
    '四组本地检查 summary 仅表示声明字段完整度，未独立核验实际日志、签名或真实运行；W10 不运行项目脚本或任意命令。',
    '本地检查、版本完整性、真实测试失败、兼容性问题、关键缺证、时间完整性（过期/未来）为硬规则，不可被限时豁免绕过。',
    '限时豁免为显式本地声明，不代表真正审批；豁免不改变原始事实、不计为修复，且受策略时长上限与到期提醒约束。',
    '性能/资源预算仅按实际可比指标、单位与范围评估：测试耗时来自 W09 目标初始轮次测试 durationMs(ms)；CPU/RSS/CPU 时间来自 W09 选中日目标初始轮次行级 resource（要求单位/口径兼容且范围一致）；缺失、无效或口径不兼容标记缺口，不补零、不计通过分。',
    '跨报告复核必须同目标/同策略/同对象且由晚于上次报告评估时刻的新鲜有效复验证据支持才可确证修复或复发；旧证据重放、时间更早/相同、过期、未来、错目标、关键缺测、合成/演示报告、换对象或仅豁免均不确证修复/不判复发；禁止上次报告评估时刻晚于本次的时间倒流。',
    'W09 新鲜度按最新有效目标提交主巡检实际执行时间计算，UTC 日末截止线仅用于所选日切片；错版本、固定基线/历史参照轮次、复验、回放、合成、未来轮次不能刷新新鲜度，避免同日负年龄；历史输入按所选 UTC 日当时证据评估。',
    '合法跨干净提交基线仅认可 W09 明确授权且绑定干净固定基线提交的参考轮次（并需存在新鲜真实目标主轮次）：只作参考，不计入当前缺证补齐、预算/时效或目标通过；真正错 SHA/脏树/未授权/无实际目标轮次仍严格拒绝。',
    '目标提交需显式完整 40/64 位 Git SHA；短前缀、通配与未知版本不接受。真实/合成隔离；合成演示最高只能给出证据不足/阻断，不产生真实放行退出码 0。'
  ]);
  var W10_LIMITATIONS = Object.freeze([
    '离线只读本地门禁评估：只读取显式普通文件或内存样例，不扫描目录、不联网、不执行项目检查脚本或任意命令、不安装 Git hooks/守护进程。',
    '结果仅作本地建议，不授予合并或发行权限；实际合并/发行仍需人工复核并按仓库既有本地检查流程在干净最终提交执行。',
    '时间口径统一 UTC ISO 时间；需显式评估时刻（CLI --now 或即时本地时钟）；本地摘要按起止时间、W09 按最新有效目标主巡检执行时间判新旧，过期与未来证据均不视为当前有效证据；历史输入只使用所选 UTC 日当时证据。',
    'W09 日报输入只使用所选日报 day 的日末快照字段与所选日轮次对应的脱敏档案行数据；不使用未选日/未来内嵌状态字段，不将完整状态快照当当前证据；W09 新鲜度不采用日末 cutoff 伪年龄。',
    'W09 状态输入先通过 W09 核心按所选 UTC 日（默认 lastDay）构建日末快照；历史不可还原时明确证据不足。',
    '性能和资源预算覆盖当前可实际支持的指标；本地检查摘要不含资源指标，缺失或口径不兼容时标记缺口，不补零。',
    '报告 JSON 内嵌归一化输入切片（不含原始日志/路径/账号/密钥，也不含完整未来 W09 状态），可确定性重算回读；UI 仅内存处理，无存储/网络/动态 HTML。',
    '容量：策略 ≤64 KiB、豁免声明 ≤256 KiB、本地检查摘要 ≤1 MiB、W09 状态/报告按 W09 上限、门禁报告 ≤4 MiB；超限拒绝且不留半成品。'
  ]);

  function w10Fail(message) {
    return w08Fail(message);
  }

  function w10IsFiniteNumber(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }

  function w10IsPlainObjectValue(value) {
    return w08IsPlainObject(value);
  }

  function w10Clone(value) {
    return w09Clone(value);
  }

  function w10NormalizeFullSha(raw) {
    if (typeof raw !== 'string') return { status: 'invalid', value: null };
    var trimmed = raw.trim();
    if (trimmed === '') return { status: 'missing', value: null };
    if (!(/^[0-9a-fA-F]{40}$/.test(trimmed) || /^[0-9a-fA-F]{64}$/.test(trimmed))) {
      return { status: 'invalid', value: null };
    }
    return { status: 'valid', value: trimmed.toLowerCase() };
  }

  function w10DefaultBudgets() {
    return [
      { budgetId: 'BUDGET-TEST-DURATION', metric: 'test-duration-ms', unit: 'ms', scope: 'per-test', line: 'ALL', threshold: 2000, severity: 'blocker' },
      { budgetId: 'BUDGET-CPU-AVG', metric: 'cpu-avg-pct', unit: 'pct', scope: 'per-line-run', line: 'ALL', threshold: 80, severity: 'blocker' },
      { budgetId: 'BUDGET-RSS', metric: 'memory-peak-mb', unit: 'MB', scope: 'per-line-run', line: 'ALL', threshold: 512, severity: 'blocker' },
      { budgetId: 'BUDGET-CPU-TIME', metric: 'cpu-time-ms', unit: 'ms', scope: 'per-line-run', line: 'ALL', threshold: 60000, severity: 'warning' }
    ];
  }

  function w10BuildPolicyObject(policyId, freshness, waiver, budgets) {
    return {
      format: W10_POLICY_FORMAT,
      formatVersion: W10_POLICY_VERSION,
      policyId: policyId,
      rulesVersion: W10_RULES_VERSION,
      timezone: 'UTC',
      freshness: w10Clone(freshness),
      waiver: w10Clone(waiver),
      budgets: budgets.map(function (item) { return w10Clone(item); })
    };
  }

  function w10DefaultPolicy() {
    return w10BuildPolicyObject('w10-default-local-gate',
      { maxLocalSummaryAgeHours: 24, maxW09AgeHours: 48, maxFutureSkewSeconds: 60 },
      { maxDurationDays: 30, reminderHours: 72 },
      w10DefaultBudgets());
  }

  function w10StrictPolicy() {
    return w10BuildPolicyObject('w10-strict-local-gate',
      { maxLocalSummaryAgeHours: 12, maxW09AgeHours: 24, maxFutureSkewSeconds: 30 },
      { maxDurationDays: 14, reminderHours: 48 },
      [
        { budgetId: 'BUDGET-TEST-DURATION', metric: 'test-duration-ms', unit: 'ms', scope: 'per-test', line: 'ALL', threshold: 1000, severity: 'blocker' },
        { budgetId: 'BUDGET-CPU-AVG', metric: 'cpu-avg-pct', unit: 'pct', scope: 'per-line-run', line: 'ALL', threshold: 60, severity: 'blocker' },
        { budgetId: 'BUDGET-RSS', metric: 'memory-peak-mb', unit: 'MB', scope: 'per-line-run', line: 'ALL', threshold: 256, severity: 'blocker' },
        { budgetId: 'BUDGET-CPU-TIME', metric: 'cpu-time-ms', unit: 'ms', scope: 'per-line-run', line: 'ALL', threshold: 30000, severity: 'warning' }
      ]);
  }

  function w10PolicyFingerprint(policyBase) {
    return w08Sha256(canonicalStringify(policyBase));
  }

  function w10ValidatePolicy(raw) {
    if (!w10IsPlainObjectValue(raw)) return w10Fail('W10 策略不是对象');
    var hasFingerprint = w09HasOwn(raw, 'policyFingerprint');
    var keys = ['format', 'formatVersion', 'policyId', 'rulesVersion', 'timezone', 'freshness', 'waiver', 'budgets'];
    if (hasFingerprint) keys.push('policyFingerprint');
    if (!w08SameKeys(raw, keys)) return w10Fail('W10 策略字段无效');
    if (raw.format !== W10_POLICY_FORMAT || raw.formatVersion !== W10_POLICY_VERSION) return w10Fail('W10 策略格式或版本不受支持');
    if (raw.rulesVersion !== W10_RULES_VERSION) return w10Fail('W10 策略规则版本不受支持');
    if (raw.timezone !== 'UTC') return w10Fail('W10 策略时区必须为 UTC');
    if (typeof raw.policyId !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._-]{2,48}$/.test(raw.policyId)) return w10Fail('W10 策略标识无效');
    if (!w10IsPlainObjectValue(raw.freshness) || !w08SameKeys(raw.freshness, ['maxLocalSummaryAgeHours', 'maxW09AgeHours', 'maxFutureSkewSeconds'])) {
      return w10Fail('W10 策略时效配置无效');
    }
    var f = raw.freshness;
    if (!w10IsFiniteNumber(f.maxLocalSummaryAgeHours) || f.maxLocalSummaryAgeHours < 1 || f.maxLocalSummaryAgeHours > 720 ||
        !w10IsFiniteNumber(f.maxW09AgeHours) || f.maxW09AgeHours < 1 || f.maxW09AgeHours > 1440 ||
        !w10IsFiniteNumber(f.maxFutureSkewSeconds) || f.maxFutureSkewSeconds < 0 || f.maxFutureSkewSeconds > 3600) {
      return w10Fail('W10 策略时效范围无效');
    }
    if (!w10IsPlainObjectValue(raw.waiver) || !w08SameKeys(raw.waiver, ['maxDurationDays', 'reminderHours'])) {
      return w10Fail('W10 策略豁免配置无效');
    }
    var w = raw.waiver;
    if (!w10IsFiniteNumber(w.maxDurationDays) || w.maxDurationDays < 1 || w.maxDurationDays > 180 ||
        !w10IsFiniteNumber(w.reminderHours) || w.reminderHours < 1 || w.reminderHours > 720) {
      return w10Fail('W10 策略豁免范围无效');
    }
    if (!Array.isArray(raw.budgets) || raw.budgets.length < 1 || raw.budgets.length > 12) return w10Fail('W10 策略预算列表无效');
    var seenIds = Object.create(null);
    var budgets = [];
    for (var i = 0; i < raw.budgets.length; i += 1) {
      var b = raw.budgets[i];
      if (!w10IsPlainObjectValue(b) || !w08SameKeys(b, ['budgetId', 'metric', 'unit', 'scope', 'line', 'threshold', 'severity'])) {
        return w10Fail('W10 策略预算条目字段无效');
      }
      if (typeof b.budgetId !== 'string' || !/^BUDGET-[A-Z0-9][A-Z0-9_-]{0,40}$/.test(b.budgetId)) return w10Fail('W10 预算编号无效');
      if (seenIds[b.budgetId]) return w10Fail('W10 预算编号重复');
      seenIds[b.budgetId] = true;
      if (!w09HasOwn(W10_BUDGET_METRICS, b.metric)) return w10Fail('W10 预算指标不受支持');
      var metricInfo = W10_BUDGET_METRICS[b.metric];
      if (b.unit !== metricInfo.unit || b.scope !== metricInfo.scope) return w10Fail('W10 预算单位或范围与指标不兼容');
      if (['ALL', 'A', 'R', 'H', 'iOS'].indexOf(b.line) === -1) return w10Fail('W10 预算线别无效（仅支持 ALL/A/R/H/iOS）');
      if (!w10IsFiniteNumber(b.threshold) || b.threshold <= 0 || b.threshold > 1000000000) return w10Fail('W10 预算阈值无效');
      if (b.severity !== 'blocker' && b.severity !== 'warning') return w10Fail('W10 预算严重度无效');
      budgets.push({
        budgetId: b.budgetId, metric: b.metric, unit: b.unit, scope: b.scope,
        line: b.line, threshold: b.threshold, severity: b.severity
      });
    }
    budgets.sort(function (a, b) { return a.budgetId < b.budgetId ? -1 : (a.budgetId > b.budgetId ? 1 : 0); });
    var base = {
      format: W10_POLICY_FORMAT,
      formatVersion: W10_POLICY_VERSION,
      policyId: raw.policyId,
      rulesVersion: W10_RULES_VERSION,
      timezone: 'UTC',
      freshness: { maxLocalSummaryAgeHours: f.maxLocalSummaryAgeHours, maxW09AgeHours: f.maxW09AgeHours, maxFutureSkewSeconds: f.maxFutureSkewSeconds },
      waiver: { maxDurationDays: w.maxDurationDays, reminderHours: w.reminderHours },
      budgets: budgets
    };
    var fingerprint = w10PolicyFingerprint(base);
    if (hasFingerprint && raw.policyFingerprint !== fingerprint) return w10Fail('W10 策略指纹不一致');
    base.policyFingerprint = fingerprint;
    return { ok: true, policy: base };
  }

  function parseW10PolicyText(text) {
    if (typeof text !== 'string') return w10Fail('W10 策略内容无法读取为文本');
    if (utf8ByteLength(text) > W10_MAX_POLICY_BYTES) return w10Fail('W10 策略超过 64 KiB 上限');
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(source); } catch (error) { return w10Fail('W10 策略不是有效 JSON'); }
    return w10ValidatePolicy(raw);
  }

  function w10SerializePolicyJson(policy) {
    var checked = w10ValidatePolicy(policy);
    if (!checked.ok) return null;
    var normalized = w10Clone(checked.policy);
    var text = JSON.stringify(normalized, null, 2) + '\n';
    if (utf8ByteLength(text) > W10_MAX_POLICY_BYTES) return null;
    return text;
  }

  function w10EmptyWaivers() {
    return { format: W10_WAIVERS_FORMAT, formatVersion: W10_WAIVERS_VERSION, declarations: [] };
  }

  function w10SafeTextPattern(value, maxLen, allowUnicode, allowWildcard) {
    if (typeof value !== 'string' || value.length === 0 || value.length > maxLen) return false;
    var re = allowUnicode
      ? (allowWildcard ? /^[\u4e00-\u9fffA-Za-z0-9._*?\-]+$/ : /^[\u4e00-\u9fffA-Za-z0-9._\-]+$/)
      : (allowWildcard ? /^[A-Za-z0-9._*?\-]+$/ : /^[A-Za-z0-9._\-]+$/);
    return re.test(value);
  }

  function w10NormalizeWaiversFile(raw) {
    if (!w10IsPlainObjectValue(raw) || !w08SameKeys(raw, ['format', 'formatVersion', 'declarations'])) {
      return w10Fail('W10 豁免声明文件结构无效');
    }
    if (raw.format !== W10_WAIVERS_FORMAT || raw.formatVersion !== W10_WAIVERS_VERSION) return w10Fail('W10 豁免声明格式或版本不受支持');
    if (!Array.isArray(raw.declarations) || raw.declarations.length > 60) return w10Fail('W10 豁免声明列表无效或超过上限');
    var declarations = [];
    for (var i = 0; i < raw.declarations.length; i += 1) {
      var d = raw.declarations[i];
      if (!w10IsPlainObjectValue(d) || !w08SameKeys(d, ['waiverId', 'ruleId', 'line', 'targetAlias', 'testAlias', 'scope', 'targetCommit', 'startAt', 'endAt', 'reason'])) {
        return w10Fail('W10 豁免声明字段无效');
      }
      if (!w10SafeTextPattern(d.waiverId, 40, true, true)) return w10Fail('W10 豁免声明标识包含非法字符');
      if (!w10SafeTextPattern(d.ruleId, 50, false, true)) return w10Fail('W10 豁免规则标识包含非法字符');
      if (!w10SafeTextPattern(d.line, 20, false, true)) return w10Fail('W10 豁免线别包含非法字符');
      if (!w10SafeTextPattern(d.targetAlias, 100, true, true)) return w10Fail('W10 豁免目标对象包含非法字符');
      if (d.testAlias !== null && !w10SafeTextPattern(d.testAlias, 100, true, true)) return w10Fail('W10 豁免测试对象包含非法字符');
      if (!w10SafeTextPattern(d.scope, 40, false, true)) return w10Fail('W10 豁免范围包含非法字符');
      if (typeof d.targetCommit !== 'string' || d.targetCommit.length === 0 || d.targetCommit.length > 80 || !/^[0-9a-fA-F*?]+$/.test(d.targetCommit)) {
        return w10Fail('W10 豁免目标提交格式无效');
      }
      if (typeof d.startAt !== 'string' || d.startAt.length < 4 || d.startAt.length > 40 || !/^[0-9T:.+\-Zz]+$/.test(d.startAt) ||
          typeof d.endAt !== 'string' || d.endAt.length < 4 || d.endAt.length > 40 || !/^[0-9T:.+\-Zz]+$/.test(d.endAt)) {
        return w10Fail('W10 豁免有效期时间格式无效');
      }
      if (typeof d.reason !== 'string' || d.reason.length < 4 || d.reason.length > 160 ||
          !/^[\u4e00-\u9fffA-Za-z0-9 _.,:;()\-，。；：（）]{4,160}$/.test(d.reason)) {
        return w10Fail('W10 豁免原因无效（需 4–160 个安全字符，不含路径/标记）');
      }
      declarations.push({
        waiverId: d.waiverId, ruleId: d.ruleId, line: d.line, targetAlias: d.targetAlias,
        testAlias: d.testAlias, scope: d.scope, targetCommit: d.targetCommit,
        startAt: d.startAt, endAt: d.endAt, reason: d.reason
      });
    }
    return { ok: true, waivers: { format: W10_WAIVERS_FORMAT, formatVersion: W10_WAIVERS_VERSION, declarations: declarations } };
  }

  function parseW10WaiversText(text) {
    if (typeof text !== 'string') return w10Fail('W10 豁免声明内容无法读取为文本');
    if (utf8ByteLength(text) > W10_MAX_WAIVERS_BYTES) return w10Fail('W10 豁免声明超过 256 KiB 上限');
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(source); } catch (error) { return w10Fail('W10 豁免声明不是有效 JSON'); }
    return w10NormalizeWaiversFile(raw);
  }

  function w10ValidateWaiverNormalized(raw) {
    if (!w10IsPlainObjectValue(raw) || !w08SameKeys(raw, ['format', 'formatVersion', 'declarations'])) return w10Fail('W10 归一化豁免结构无效');
    if (raw.format !== W10_WAIVERS_FORMAT || raw.formatVersion !== W10_WAIVERS_VERSION) return w10Fail('W10 归一化豁免格式无效');
    if (!Array.isArray(raw.declarations) || raw.declarations.length > 60) return w10Fail('W10 归一化豁免列表无效');
    for (var i = 0; i < raw.declarations.length; i += 1) {
      var d = raw.declarations[i];
      if (!w10IsPlainObjectValue(d) || !w08SameKeys(d, ['waiverId', 'ruleId', 'line', 'targetAlias', 'testAlias', 'scope', 'targetCommit', 'startAt', 'endAt', 'reason'])) {
        return w10Fail('W10 归一化豁免条目无效');
      }
      if (!w10SafeTextPattern(d.waiverId, 40, true, true) || !w10SafeTextPattern(d.ruleId, 50, false, true) ||
          !w10SafeTextPattern(d.line, 20, false, true) || !w10SafeTextPattern(d.targetAlias, 100, true, true) ||
          (d.testAlias !== null && !w10SafeTextPattern(d.testAlias, 100, true, true)) ||
          !w10SafeTextPattern(d.scope, 40, false, true) ||
          typeof d.targetCommit !== 'string' || d.targetCommit.length === 0 || d.targetCommit.length > 80 || !/^[0-9a-fA-F*?]+$/.test(d.targetCommit) ||
          typeof d.startAt !== 'string' || d.startAt.length < 4 || d.startAt.length > 40 || !/^[0-9T:.+\-Zz]+$/.test(d.startAt) ||
          typeof d.endAt !== 'string' || d.endAt.length < 4 || d.endAt.length > 40 || !/^[0-9T:.+\-Zz]+$/.test(d.endAt) ||
          typeof d.reason !== 'string' || !/^[\u4e00-\u9fffA-Za-z0-9 _.,:;()\-，。；：（）]{4,160}$/.test(d.reason)) {
        return w10Fail('W10 归一化豁免条目字段无效');
      }
    }
    return { ok: true, waivers: raw };
  }

  function w10CompactAlertForEvidence(alert) {
    var initial = alert.initialJudgement || {};
    return {
      alertId: alert.alertId,
      type: alert.type,
      line: alert.line,
      targetAlias: alert.targetAlias === undefined ? null : alert.targetAlias,
      testAlias: alert.testAlias === undefined ? null : alert.testAlias,
      status: alert.status,
      classification: alert.classification,
      currentState: alert.currentState,
      occurrences: alert.occurrences,
      confirmationCount: alert.confirmationCount,
      confirmed: alert.confirmed === true,
      transientNoise: alert.transientNoise === true,
      requiresFollowUp: alert.requiresFollowUp === true,
      recurrenceCount: alert.recurrenceCount,
      recoveredAt: alert.recoveredAt === undefined ? null : alert.recoveredAt,
      recoveredDay: alert.recoveredDay === undefined ? null : alert.recoveredDay,
      recoveredRunKey: alert.recoveredRunKey === undefined ? null : alert.recoveredRunKey,
      firstSeenAt: alert.firstSeenAt,
      firstSeenDay: alert.firstSeenDay,
      lastSeenAt: alert.lastSeenAt,
      lastSeenDay: alert.lastSeenDay,
      updatedAt: alert.updatedAt,
      updatedDay: alert.updatedDay,
      blockedByGap: alert.blockedByGap === true,
      lastGapReason: alert.lastGapReason === undefined ? null : alert.lastGapReason,
      asOfRestorable: alert.asOfRestorable !== false,
      asOfHistoryIssues: Array.isArray(alert.asOfHistoryIssues) ? alert.asOfHistoryIssues.slice() : [],
      initialJudgement: {
        roundKey: initial.roundKey || null,
        day: initial.day || null,
        at: initial.at || null,
        execution: initial.execution || null,
        executed: initial.executed === true,
        synthetic: initial.synthetic === true,
        category: initial.category || null,
        state: initial.state || null,
        durationMs: w10IsFiniteNumber(initial.durationMs) ? initial.durationMs : null,
        baselineMedianMs: w10IsFiniteNumber(initial.baselineMedianMs) ? initial.baselineMedianMs : null,
        baselineSamples: w10IsFiniteNumber(initial.baselineSamples) ? initial.baselineSamples : null,
        thresholdPct: w10IsFiniteNumber(initial.thresholdPct) ? initial.thresholdPct : null,
        thresholdAbsMs: w10IsFiniteNumber(initial.thresholdAbsMs) ? initial.thresholdAbsMs : null,
        reasonCodes: Array.isArray(initial.reasonCodes) ? initial.reasonCodes.slice() : []
      },
      retests: (alert.retests || []).map(function (rt) {
        return {
          roundKey: rt.roundKey || null,
          parentRoundKey: rt.parentRoundKey || null,
          day: rt.day || null,
          at: rt.at || null,
          execution: rt.execution || null,
          executed: rt.executed === true,
          synthetic: rt.synthetic === true,
          outcome: rt.outcome || null,
          state: rt.state || null,
          durationMs: w10IsFiniteNumber(rt.durationMs) ? rt.durationMs : null,
          baselineMedianMs: w10IsFiniteNumber(rt.baselineMedianMs) ? rt.baselineMedianMs : null,
          reasonCodes: Array.isArray(rt.reasonCodes) ? rt.reasonCodes.slice() : []
        };
      }),
      retestSummary: {
        total: alert.retestSummary ? alert.retestSummary.total : 0,
        stillAnomalous: alert.retestSummary ? alert.retestSummary.stillAnomalous : 0,
        notReproduced: alert.retestSummary ? alert.retestSummary.notReproduced : 0,
        inconclusive: alert.retestSummary ? alert.retestSummary.inconclusive : 0,
        incompatible: alert.retestSummary ? alert.retestSummary.incompatible : 0
      },
      evidenceRefs: (alert.evidenceRefs || []).map(function (ref) {
        return {
          roundKey: ref.roundKey || null,
          day: ref.day || null,
          role: ref.role || null,
          line: ref.line || alert.line,
          targetAlias: ref.targetAlias || null,
          testAlias: ref.testAlias || null,
          sourceHash: ref.sourceHash || null,
          state: ref.state || null,
          failureRef: ref.failureRef || null,
          logRef: ref.logRef || null,
          roundAlias: ref.roundAlias || null,
          roundPresent: ref.roundPresent !== false
        };
      })
    };
  }

  function w10CompactLineForEvidence(snap) {
    var resource = snap.resource && w10IsPlainObjectValue(snap.resource) ? snap.resource : null;
    var summary = resource && resource.summary && w10IsPlainObjectValue(resource.summary) ? resource.summary : null;
    return {
      line: snap.line,
      status: snap.status,
      sourceType: snap.sourceType || null,
      targetAlias: snap.targetAlias || null,
      tests: Array.isArray(snap.tests) ? snap.tests.map(function (t) {
        return {
          testAlias: t.testAlias || null,
          status: t.status || null,
          durationMs: w10IsFiniteNumber(t.durationMs) ? t.durationMs : null
        };
      }) : [],
      resource: resource ? {
        available: resource.available === true,
        scope: typeof resource.scope === 'string' ? resource.scope : null,
        rssUnit: typeof resource.rssUnit === 'string' ? resource.rssUnit : null,
        cpuBasis: typeof resource.cpuBasis === 'string' ? resource.cpuBasis : null,
        logicalCpus: w10IsFiniteNumber(resource.logicalCpus) ? resource.logicalCpus : null,
        summary: summary ? {
          cpuAvgPct: w10IsFiniteNumber(summary.cpuAvgPct) ? summary.cpuAvgPct : null,
          memoryPeakMB: w10IsFiniteNumber(summary.memoryPeakMB) ? summary.memoryPeakMB : null,
          cpuTimeMs: w10IsFiniteNumber(summary.cpuTimeMs) ? summary.cpuTimeMs : null
        } : null,
        reasonCode: typeof resource.reasonCode === 'string' ? resource.reasonCode : null
      } : null
    };
  }

  function w10ExtractW09Evidence(report, state, inputKind) {
    var archiveByKey = Object.create(null);
    state.archive.rounds.forEach(function (round) { archiveByKey[round.roundKey] = round; });
    var alerts = (report.alerts || []).map(w10CompactAlertForEvidence);
    var runs = (report.runs || []).map(function (run) {
      var archiveRound = archiveByKey[run.roundKey] || null;
      var archiveFound = !!(archiveRound && archiveRound.generatedAt === run.generatedAt);
      var lines = [];
      if (archiveFound) {
        for (var li = 0; li < W10_PRIMARY_LINES.length; li += 1) {
          var line = W10_PRIMARY_LINES[li];
          var snap = null;
          for (var ai = 0; ai < archiveRound.lines.length; ai += 1) {
            if (archiveRound.lines[ai].line === line) { snap = archiveRound.lines[ai]; break; }
          }
          if (snap) lines.push(w10CompactLineForEvidence(snap));
        }
      }
      return {
        roundKey: run.roundKey,
        roundAlias: run.roundAlias || null,
        kind: run.kind,
        parentRoundKey: run.parentRoundKey || null,
        parentRoundAlias: run.parentRoundAlias || null,
        generatedAt: run.generatedAt,
        day: run.day,
        sourceHash: run.sourceHash || null,
        version: {
          source: run.version ? run.version.source : null,
          gitAvailable: run.version ? run.version.gitAvailable === true : false,
          gitCommit: run.version ? (run.version.gitCommit || null) : null,
          gitDirty: run.version ? (run.version.gitDirty === true ? true : (run.version.gitDirty === false ? false : null)) : null
        },
        executed: run.executed === true,
        synthetic: run.synthetic === true,
        collectionQuality: {
          status: run.collectionQuality ? run.collectionQuality.status : null,
          passed: run.collectionQuality ? run.collectionQuality.passed === true : false,
          issues: run.collectionQuality && Array.isArray(run.collectionQuality.issues) ? run.collectionQuality.issues.slice() : []
        },
        knownGaps: Array.isArray(run.knownGaps) ? run.knownGaps.slice() : [],
        gaps: Array.isArray(run.gaps) ? run.gaps.slice() : [],
        isBaselineRun: run.isBaselineRun === true,
        archiveFound: archiveFound,
        lines: lines
      };
    });
    var base = {
      format: 'u-aetheria-w10-w09-evidence-slice',
      formatVersion: '1.0',
      inputKind: inputKind,
      day: report.day,
      asOfCutoff: report.asOfCutoff,
      generatedAt: report.generatedAt,
      timezone: report.timezone,
      sourceLabel: report.sourceLabel,
      sourceMode: report.sourceMode,
      synthetic: report.synthetic === true,
      executionSummary: w10Clone(report.executionSummary),
      comparisonCommits: w10Clone(report.comparisonCommits),
      baseline: w10Clone(report.baseline),
      patrolHealth: w10Clone(report.patrolHealth),
      summary: w10Clone(report.summary),
      gaps: w10Clone(report.gaps),
      gapCodes: report.gapCodes.slice(),
      knownGaps: w10Clone(report.knownGaps),
      historyRestorable: report.historyRestorable === true,
      historyRestoreIssues: report.historyRestoreIssues.slice(),
      historyRestoreNote: report.historyRestoreNote,
      unrestorableAlertCount: report.unrestorableAlertCount,
      alerts: alerts,
      runs: runs,
      w09ReportFingerprint: w08Sha256(canonicalStringify(report))
    };
    base.evidenceFingerprint = w08Sha256(canonicalStringify(base));
    return base;
  }

  function w10NormalizeW09Input(input, options) {
    if (!input || typeof input !== 'object' || Array.isArray(input)) return w10Fail('W09 证据输入无效');
    if (input.reportType === W09_REPORT_FORMAT) {
      var checkedReport = w09ValidateDailyReport(input);
      if (!checkedReport.ok) return checkedReport;
      var stateFromReport = checkedReport.state;
      var report = checkedReport.report;
      return { ok: true, evidence: w10ExtractW09Evidence(report, stateFromReport, 'report'), report: report };
    }
    if (input.format === W09_STATE_FORMAT) {
      var checkedState = w09ValidateState(input);
      if (!checkedState.ok) return checkedState;
      var state = checkedState.state;
      var day = options && options.day ? options.day : state.lastDay;
      if (!w09IsDayString(day)) return w10Fail('W09 状态缺少可用 UTC 日期（需显式指定 --w09-day）');
      var built = w09BuildDailyReport(state, day);
      if (!built.ok) return built;
      return { ok: true, evidence: w10ExtractW09Evidence(built.report, state, 'state'), report: built.report };
    }
    return w10Fail('W09 输入既不是 W09 日报也不是 W09 状态');
  }

  function w10ParseW09InputText(text, options) {
    if (typeof text !== 'string') return w10Fail('W09 证据输入无法读取为文本');
    if (utf8ByteLength(text) > W09_MAX_REPORT_BYTES) return w10Fail('W09 证据输入超过上限');
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(source); } catch (error) { return w10Fail('W09 证据输入不是有效 JSON'); }
    return w10NormalizeW09Input(raw, options || {});
  }

  function w10ValidateW09Evidence(raw) {
    if (!w10IsPlainObjectValue(raw)) return w10Fail('W10 归一化 W09 证据不是对象');
    var keys = ['format', 'formatVersion', 'inputKind', 'day', 'asOfCutoff', 'generatedAt', 'timezone', 'sourceLabel', 'sourceMode', 'synthetic', 'executionSummary', 'comparisonCommits', 'baseline', 'patrolHealth', 'summary', 'gaps', 'gapCodes', 'knownGaps', 'historyRestorable', 'historyRestoreIssues', 'historyRestoreNote', 'unrestorableAlertCount', 'alerts', 'runs', 'w09ReportFingerprint', 'evidenceFingerprint'];
    if (!w08SameKeys(raw, keys)) return w10Fail('W10 归一化 W09 证据字段无效');
    if (raw.format !== 'u-aetheria-w10-w09-evidence-slice' || raw.formatVersion !== '1.0') return w10Fail('W10 归一化 W09 证据版本无效');
    if (raw.inputKind !== 'report' && raw.inputKind !== 'state') return w10Fail('W10 W09 证据输入类型无效');
    if (!w09IsDayString(raw.day) || raw.timezone !== 'UTC' || !w08IsIsoTimestamp(raw.asOfCutoff) || !w08IsIsoTimestamp(raw.generatedAt)) return w10Fail('W10 W09 证据时间/日期无效');
    if (raw.asOfCutoff !== raw.day + 'T23:59:59.999Z') return w10Fail('W10 W09 证据截止时刻与日期不一致');
    if (!w10SafeEvidenceText(raw.sourceLabel, 240) || raw.sourceLabel.length === 0) return w10Fail('W10 W09 证据来源标签无效');
    if (raw.sourceMode !== 'redacted-local' && raw.sourceMode !== 'synthetic') return w10Fail('W10 W09 证据来源模式无效');
    if (typeof raw.synthetic !== 'boolean' || typeof raw.historyRestorable !== 'boolean') return w10Fail('W10 W09 证据标记无效');
    if (!w10IsPlainObjectValue(raw.executionSummary) || !w10IsPlainObjectValue(raw.comparisonCommits) ||
        !w10IsPlainObjectValue(raw.baseline) || !w10IsPlainObjectValue(raw.patrolHealth) || !w10IsPlainObjectValue(raw.summary)) {
      return w10Fail('W10 W09 证据摘要结构无效');
    }
    if (!Array.isArray(raw.gaps) || !Array.isArray(raw.gapCodes) || !Array.isArray(raw.knownGaps) ||
        !Array.isArray(raw.historyRestoreIssues) || !Array.isArray(raw.alerts) || !Array.isArray(raw.runs)) {
      return w10Fail('W10 W09 证据列表结构无效');
    }
    if (!w10IsFiniteNumber(raw.unrestorableAlertCount) || raw.unrestorableAlertCount < 0) return w10Fail('W10 W09 不可还原计数无效');
    if (raw.alerts.length > 200 || raw.runs.length > 32 || raw.gaps.length > 64 || raw.gapCodes.length > 64 || raw.knownGaps.length > 16 || raw.historyRestoreIssues.length > 32) {
      return w10Fail('W10 W09 证据列表超过上限');
    }
    var safeTree = w10ValidateSafeTree(raw, 0, 12, 4000);
    if (!safeTree.ok) return safeTree;
    var runKeys = ['roundKey', 'roundAlias', 'kind', 'parentRoundKey', 'parentRoundAlias', 'generatedAt', 'day', 'sourceHash', 'version', 'executed', 'synthetic', 'collectionQuality', 'knownGaps', 'gaps', 'isBaselineRun', 'archiveFound', 'lines'];
    var versionKeys = ['source', 'gitAvailable', 'gitCommit', 'gitDirty'];
    var qualityKeys = ['status', 'passed', 'issues'];
    var lineKeys = ['line', 'status', 'sourceType', 'targetAlias', 'tests', 'resource'];
    var testKeys = ['testAlias', 'status', 'durationMs'];
    var resourceKeys = ['available', 'scope', 'rssUnit', 'cpuBasis', 'logicalCpus', 'summary', 'reasonCode'];
    var resSummaryKeys = ['cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs'];
    var alertKeys = ['alertId', 'type', 'line', 'targetAlias', 'testAlias', 'status', 'classification', 'currentState', 'occurrences', 'confirmationCount', 'confirmed', 'transientNoise', 'requiresFollowUp', 'recurrenceCount', 'recoveredAt', 'recoveredDay', 'recoveredRunKey', 'firstSeenAt', 'firstSeenDay', 'lastSeenAt', 'lastSeenDay', 'updatedAt', 'updatedDay', 'blockedByGap', 'lastGapReason', 'asOfRestorable', 'asOfHistoryIssues', 'initialJudgement', 'retests', 'retestSummary', 'evidenceRefs'];
    var initialKeys = ['roundKey', 'day', 'at', 'execution', 'executed', 'synthetic', 'category', 'state', 'durationMs', 'baselineMedianMs', 'baselineSamples', 'thresholdPct', 'thresholdAbsMs', 'reasonCodes'];
    var retestKeys = ['roundKey', 'parentRoundKey', 'day', 'at', 'execution', 'executed', 'synthetic', 'outcome', 'state', 'durationMs', 'baselineMedianMs', 'reasonCodes'];
    var retestSummaryKeys = ['total', 'stillAnomalous', 'notReproduced', 'inconclusive', 'incompatible'];
    var refKeys = ['roundKey', 'day', 'role', 'line', 'targetAlias', 'testAlias', 'sourceHash', 'state', 'failureRef', 'logRef', 'roundAlias', 'roundPresent'];
    var knownGapKeys = ['line', 'lineLabel', 'label', 'count', 'roundKeys', 'roundAliases'];
    var gapKeysSet = null;
    for (var gi = 0; gi < raw.gaps.length; gi += 1) {
      var g = raw.gaps[gi];
      if (w10IsPlainObjectValue(g)) {
        if (!gapKeysSet) gapKeysSet = ['code', 'label'];
        if (!w08SameKeys(g, gapKeysSet)) return w10Fail('W10 W09 数据缺口条目无效');
      } else if (typeof g !== 'string') return w10Fail('W10 W09 数据缺口条目无效');
    }
    for (var kgi = 0; kgi < raw.knownGaps.length; kgi += 1) {
      if (!w10IsPlainObjectValue(raw.knownGaps[kgi]) || !w08SameKeys(raw.knownGaps[kgi], knownGapKeys)) return w10Fail('W10 W09 已知缺口条目无效');
    }
    for (var ai = 0; ai < raw.alerts.length; ai += 1) {
      var a = raw.alerts[ai];
      if (!w10IsPlainObjectValue(a) || !w08SameKeys(a, alertKeys)) return w10Fail('W10 W09 告警切片字段无效');
      if (typeof a.alertId !== 'string' || !/^告警-[A-Za-z]+-[0-9A-F]{8}$/.test(a.alertId)) return w10Fail('W10 W09 告警标识无效');
      if (['failure', 'slowdown', 'coverage_missing', 'compatibility'].indexOf(a.type) === -1) return w10Fail('W10 W09 告警类型无效');
      if (['A', 'R', 'H', 'iOS', 'ALL'].indexOf(a.line) === -1) return w10Fail('W10 W09 告警线别无效');
      if (['pending', 'persistent', 'recovered', 'recurrence', 'coverage_missing'].indexOf(a.status) === -1) return w10Fail('W10 W09 告警状态无效');
      if ((a.targetAlias !== null && !w10SafeEvidenceText(a.targetAlias, 120)) || (a.testAlias !== null && !w10SafeEvidenceText(a.testAlias, 120))) return w10Fail('W10 W09 告警对象无效');
      if (a.occurrences !== undefined && (!w10IsFiniteNumber(a.occurrences) || a.occurrences < 0)) return w10Fail('W10 W09 告警计数无效');
      if (typeof a.confirmed !== 'boolean' || typeof a.transientNoise !== 'boolean' || typeof a.requiresFollowUp !== 'boolean' || typeof a.blockedByGap !== 'boolean' || typeof a.asOfRestorable !== 'boolean') return w10Fail('W10 W09 告警标记无效');
      if (!Array.isArray(a.asOfHistoryIssues) || !Array.isArray(a.retests) || !Array.isArray(a.evidenceRefs) || a.retests.length > 16 || a.evidenceRefs.length > 32) return w10Fail('W10 W09 告警列表无效');
      if (!w10IsPlainObjectValue(a.initialJudgement) || !w08SameKeys(a.initialJudgement, initialKeys)) return w10Fail('W10 W09 告警初判结构无效');
      if (!w10IsPlainObjectValue(a.retestSummary) || !w08SameKeys(a.retestSummary, retestSummaryKeys)) return w10Fail('W10 W09 告警复验摘要无效');
      for (var rk in a.retestSummary) {
        if (w09HasOwn(a.retestSummary, rk) && (!w10IsFiniteNumber(a.retestSummary[rk]) || a.retestSummary[rk] < 0)) return w10Fail('W10 W09 告警复验计数无效');
      }
      for (var rti = 0; rti < a.retests.length; rti += 1) {
        if (!w10IsPlainObjectValue(a.retests[rti]) || !w08SameKeys(a.retests[rti], retestKeys)) return w10Fail('W10 W09 告警复验条目无效');
      }
      for (var eri = 0; eri < a.evidenceRefs.length; eri += 1) {
        if (!w10IsPlainObjectValue(a.evidenceRefs[eri]) || !w08SameKeys(a.evidenceRefs[eri], refKeys)) return w10Fail('W10 W09 告警证据引用无效');
      }
    }
    for (var ri = 0; ri < raw.runs.length; ri += 1) {
      var run = raw.runs[ri];
      if (!w10IsPlainObjectValue(run) || !w08SameKeys(run, runKeys)) return w10Fail('W10 W09 轮次切片字段无效');
      if (typeof run.roundKey !== 'string' || !w08IsHash64(run.roundKey)) return w10Fail('W10 W09 轮次键无效');
      if ((run.roundAlias !== null && !w10SafeEvidenceText(run.roundAlias, 80)) ||
          (run.parentRoundKey !== null && (typeof run.parentRoundKey !== 'string' || !w08IsHash64(run.parentRoundKey))) ||
          (run.parentRoundAlias !== null && !w10SafeEvidenceText(run.parentRoundAlias, 80))) return w10Fail('W10 W09 轮次别名无效');
      if (run.kind !== 'initial' && run.kind !== 'retest') return w10Fail('W10 W09 轮次类型无效');
      if (!w09IsDayString(run.day) || !w08IsIsoTimestamp(run.generatedAt)) return w10Fail('W10 W09 轮次时间无效');
      if (!w10IsPlainObjectValue(run.version) || !w08SameKeys(run.version, versionKeys)) return w10Fail('W10 W09 轮次版本结构无效');
      if (run.version.source !== null && !w10SafeEvidenceText(run.version.source, 64)) return w10Fail('W10 W09 轮次版本来源无效');
      if (run.version.gitCommit !== null && (typeof run.version.gitCommit !== 'string' || !(/^[0-9a-f]{40}$/.test(run.version.gitCommit) || w08IsHash64(run.version.gitCommit)))) return w10Fail('W10 W09 轮次版本提交无效');
      if (typeof run.version.gitAvailable !== 'boolean' || (run.version.gitDirty !== null && typeof run.version.gitDirty !== 'boolean')) return w10Fail('W10 W09 轮次版本标记无效');
      if (typeof run.executed !== 'boolean' || typeof run.synthetic !== 'boolean' || typeof run.isBaselineRun !== 'boolean' || typeof run.archiveFound !== 'boolean') return w10Fail('W10 W09 轮次标记无效');
      if (!w10IsPlainObjectValue(run.collectionQuality) || !w08SameKeys(run.collectionQuality, qualityKeys)) return w10Fail('W10 W09 轮次采集质量结构无效');
      if (typeof run.collectionQuality.passed !== 'boolean' || !Array.isArray(run.collectionQuality.issues) || run.collectionQuality.issues.length > 64) return w10Fail('W10 W09 轮次采集质量无效');
      if (!Array.isArray(run.gaps) || run.gaps.length > 64 || !Array.isArray(run.knownGaps) || run.knownGaps.length > 16) return w10Fail('W10 W09 轮次缺口列表无效');
      if (!Array.isArray(run.lines) || run.lines.length > 8) return w10Fail('W10 W09 轮次行切片无效');
      if (run.sourceHash !== null && (typeof run.sourceHash !== 'string' || !w08IsHash64(run.sourceHash))) return w10Fail('W10 W09 轮次来源哈希无效');
      for (var li = 0; li < run.lines.length; li += 1) {
        var line = run.lines[li];
        if (!w10IsPlainObjectValue(line) || !w08SameKeys(line, lineKeys)) return w10Fail('W10 W09 行切片字段无效');
        if (['A', 'R', 'H', 'iOS'].indexOf(line.line) === -1) return w10Fail('W10 W09 行切片线别无效');
        if (typeof line.status !== 'string' || typeof line.sourceType !== 'string') return w10Fail('W10 W09 行切片状态无效');
        if (line.targetAlias !== null && !w10SafeEvidenceText(line.targetAlias, 120)) return w10Fail('W10 W09 行切片目标对象无效');
        if (!Array.isArray(line.tests) || line.tests.length > 200) return w10Fail('W10 W09 行测试切片无效');
        for (var ti = 0; ti < line.tests.length; ti += 1) {
          var tt = line.tests[ti];
          if (!w10IsPlainObjectValue(tt) || !w08SameKeys(tt, testKeys)) return w10Fail('W10 W09 测试切片字段无效');
          if (tt.testAlias !== null && !w10SafeEvidenceText(tt.testAlias, 120)) return w10Fail('W10 W09 测试对象无效');
          if (tt.durationMs !== null && (!w10IsFiniteNumber(tt.durationMs) || tt.durationMs < 0)) return w10Fail('W10 W09 测试耗时无效');
        }
        if (line.resource !== null) {
          var res = line.resource;
          if (!w10IsPlainObjectValue(res) || !w08SameKeys(res, resourceKeys)) return w10Fail('W10 W09 资源切片字段无效');
          if (typeof res.available !== 'boolean') return w10Fail('W10 W09 资源可用标记无效');
          if (['scope', 'rssUnit', 'cpuBasis', 'reasonCode'].some(function (k) { return res[k] !== null && !w10SafeEvidenceText(res[k], 120); })) return w10Fail('W10 W09 资源口径标签无效');
          if (res.logicalCpus !== null && (!w10IsFiniteNumber(res.logicalCpus) || res.logicalCpus <= 0)) return w10Fail('W10 W09 资源逻辑核数无效');
          if (res.summary !== null) {
            if (!w10IsPlainObjectValue(res.summary) || !w08SameKeys(res.summary, resSummaryKeys)) return w10Fail('W10 W09 资源摘要字段无效');
            for (var sk in res.summary) {
              if (w09HasOwn(res.summary, sk) && res.summary[sk] !== null && (!w10IsFiniteNumber(res.summary[sk]) || res.summary[sk] < 0)) return w10Fail('W10 W09 资源摘要数值无效');
            }
          }
        }
      }
    }
    if (typeof raw.w09ReportFingerprint !== 'string' || !w08IsHash64(raw.w09ReportFingerprint) ||
        typeof raw.evidenceFingerprint !== 'string' || !w08IsHash64(raw.evidenceFingerprint)) {
      return w10Fail('W10 W09 证据指纹无效');
    }
    var base = w10Clone(raw);
    delete base.evidenceFingerprint;
    if (w08Sha256(canonicalStringify(base)) !== raw.evidenceFingerprint) return w10Fail('W10 W09 证据指纹不一致');
    return { ok: true, evidence: raw };
  }

  function w10ExtractPreviousContextFromReport(report) {
    var chronicle = report.crossReportReview && Array.isArray(report.crossReportReview.chronicle)
      ? w10Clone(report.crossReportReview.chronicle) : [];
    var findings = (report.findings || []).map(function (f) {
      return {
        findingId: f.findingId, findingKey: f.findingKey, ruleId: f.ruleId, line: f.line,
        scope: f.scope, targetAlias: f.targetAlias, testAlias: f.testAlias, objectAlias: f.objectAlias,
        title: f.title, rawSeverity: f.rawSeverity, waived: f.waived === true,
        reviewStatus: f.reviewStatus === undefined ? null : f.reviewStatus
      };
    });
    return {
      reportFingerprint: typeof report.reportFingerprint === 'string' ? report.reportFingerprint : w08Sha256(canonicalStringify(report)),
      policyId: report.policy.policyId,
      policyFingerprint: report.policy.policyFingerprint,
      targetCommit: report.targetCommit,
      mode: report.mode,
      decision: report.decision,
      evaluatedAt: report.evaluatedAt,
      findings: findings,
      chronicle: chronicle
    };
  }

  function w10ValidatePreviousContext(raw) {
    if (!w10IsPlainObjectValue(raw)) return w10Fail('W10 上次报告上下文不是对象');
    if (!w08SameKeys(raw, ['reportFingerprint', 'policyId', 'policyFingerprint', 'targetCommit', 'mode', 'decision', 'evaluatedAt', 'findings', 'chronicle'])) {
      return w10Fail('W10 上次报告上下文字段无效');
    }
    if (typeof raw.reportFingerprint !== 'string' || !w08IsHash64(raw.reportFingerprint) ||
        typeof raw.policyFingerprint !== 'string' || !w08IsHash64(raw.policyFingerprint) ||
        typeof raw.policyId !== 'string' || !w08IsIsoTimestamp(raw.evaluatedAt)) return w10Fail('W10 上次报告上下文标识无效');
    if (raw.targetCommit !== null && (typeof raw.targetCommit !== 'string' || !(/^[0-9a-f]{40}$/.test(raw.targetCommit) || w08IsHash64(raw.targetCommit)))) {
      return w10Fail('W10 上次报告上下文目标提交无效');
    }
    if (raw.mode !== 'precheck' && raw.mode !== 'merge') return w10Fail('W10 上次报告模式无效');
    if (['pass', 'warn', 'blocked', 'insufficient'].indexOf(raw.decision) === -1) return w10Fail('W10 上次报告决策无效');
    if (!Array.isArray(raw.findings) || raw.findings.length > 200 || !Array.isArray(raw.chronicle) || raw.chronicle.length > 200) {
      return w10Fail('W10 上次报告上下文列表无效');
    }
    var allowedLines = ['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W', 'ALL'];
    var allowedSeverities = ['blocker', 'insufficient', 'warning', 'info'];
    var allowedReview = [null, 'new', 'ongoing', 'confirmed-fixed', 'recurrence', 'untested'];
    var chronicleStatuses = ['present', 'waived', 'confirmed-fixed', 'untested'];
    for (var fi = 0; fi < raw.findings.length; fi += 1) {
      var pf = raw.findings[fi];
      if (!w10IsPlainObjectValue(pf) || !w08SameKeys(pf, ['findingId', 'findingKey', 'ruleId', 'line', 'scope', 'targetAlias', 'testAlias', 'objectAlias', 'title', 'rawSeverity', 'waived', 'reviewStatus'])) {
        return w10Fail('W10 上次报告上下文发现字段无效');
      }
      if (typeof pf.findingId !== 'string' || !/^W10-[0-9A-F]{8}$/.test(pf.findingId) ||
          typeof pf.findingKey !== 'string' || !w08IsHash64(pf.findingKey) ||
          typeof pf.ruleId !== 'string' || !w10SafeEvidenceText(pf.ruleId, 64) ||
          allowedLines.indexOf(pf.line) === -1 ||
          typeof pf.scope !== 'string' || !w10SafeEvidenceText(pf.scope, 120) ||
          (pf.targetAlias !== null && (typeof pf.targetAlias !== 'string' || !w10SafeEvidenceText(pf.targetAlias, 120))) ||
          (pf.testAlias !== null && (typeof pf.testAlias !== 'string' || !w10SafeEvidenceText(pf.testAlias, 120))) ||
          (pf.objectAlias !== null && (typeof pf.objectAlias !== 'string' || !w10SafeEvidenceText(pf.objectAlias, 160))) ||
          typeof pf.title !== 'string' || !w10SafeEvidenceText(pf.title, 240) ||
          allowedSeverities.indexOf(pf.rawSeverity) === -1 ||
          typeof pf.waived !== 'boolean' || allowedReview.indexOf(pf.reviewStatus) === -1) {
        return w10Fail('W10 上次报告上下文发现内容无效');
      }
    }
    for (var ci = 0; ci < raw.chronicle.length; ci += 1) {
      var ce = raw.chronicle[ci];
      if (!w10IsPlainObjectValue(ce) || !w08SameKeys(ce, ['findingKey', 'findingId', 'ruleId', 'line', 'scope', 'targetAlias', 'testAlias', 'objectAlias', 'title', 'status', 'firstSeenAt', 'lastSeenAt', 'reportCount', 'targetCommit', 'policyFingerprint'])) {
        return w10Fail('W10 上次报告上下文历史字段无效');
      }
      if (typeof ce.findingKey !== 'string' || !w08IsHash64(ce.findingKey) ||
          typeof ce.findingId !== 'string' || !/^W10-[0-9A-F]{8}$/.test(ce.findingId) ||
          typeof ce.ruleId !== 'string' || !w10SafeEvidenceText(ce.ruleId, 64) ||
          allowedLines.indexOf(ce.line) === -1 ||
          typeof ce.scope !== 'string' || !w10SafeEvidenceText(ce.scope, 120) ||
          (ce.targetAlias !== null && (typeof ce.targetAlias !== 'string' || !w10SafeEvidenceText(ce.targetAlias, 120))) ||
          (ce.testAlias !== null && (typeof ce.testAlias !== 'string' || !w10SafeEvidenceText(ce.testAlias, 120))) ||
          (ce.objectAlias !== null && (typeof ce.objectAlias !== 'string' || !w10SafeEvidenceText(ce.objectAlias, 160))) ||
          typeof ce.title !== 'string' || !w10SafeEvidenceText(ce.title, 240) ||
          chronicleStatuses.indexOf(ce.status) === -1 ||
          typeof ce.firstSeenAt !== 'string' || !w08IsIsoTimestamp(ce.firstSeenAt) ||
          typeof ce.lastSeenAt !== 'string' || !w08IsIsoTimestamp(ce.lastSeenAt) ||
          typeof ce.reportCount !== 'number' || !Number.isFinite(ce.reportCount) || ce.reportCount < 1 || ce.reportCount > 100000 ||
          (ce.targetCommit !== null && (typeof ce.targetCommit !== 'string' || !(/^[0-9a-f]{40}$/.test(ce.targetCommit) || w08IsHash64(ce.targetCommit)))) ||
          typeof ce.policyFingerprint !== 'string' || !w08IsHash64(ce.policyFingerprint)) {
        return w10Fail('W10 上次报告上下文历史内容无效');
      }
      if (Date.parse(ce.firstSeenAt) > Date.parse(ce.lastSeenAt) || Date.parse(ce.lastSeenAt) > Date.parse(raw.evaluatedAt)) {
        return w10Fail('W10 上次报告上下文历史时间链无效');
      }
    }
    return { ok: true, context: raw };
  }

  function w10NormalizePreviousReport(reportRaw) {
    var checked = w10ValidateGateReport(reportRaw);
    if (!checked.ok) return checked;
    return { ok: true, context: w10ExtractPreviousContextFromReport(checked.report) };
  }

  function w10NormalizeRawInputs(raw) {
    if (!w10IsPlainObjectValue(raw)) return w10Fail('W10 评估输入结构无效');
    if (raw.mode !== 'precheck' && raw.mode !== 'merge') return w10Fail('W10 运行模式无效（仅支持 precheck/merge）');
    if (!w08IsIsoTimestamp(raw.evaluatedAt)) return w10Fail('W10 评估时刻无效（需 UTC ISO 时间）');
    var evaluatedAtIso = new Date(Date.parse(raw.evaluatedAt)).toISOString();
    var target = w10NormalizeFullSha(raw.targetSha === undefined ? null : raw.targetSha);
    var policyChecked = raw.policy === null || raw.policy === undefined ? { ok: true, policy: w10DefaultPolicy() } : w10ValidatePolicy(raw.policy);
    if (!policyChecked.ok) return policyChecked;
    var localSummary = null;
    if (raw.localSummary !== null && raw.localSummary !== undefined) {
      var localChecked = w08CanonicalizeSummarySource(raw.localSummary);
      if (!localChecked.ok) return localChecked;
      if (localChecked.summary) localSummary = w10Clone(localChecked.summary);
    }
    var w09Evidence = null;
    if (raw.w09Input !== null && raw.w09Input !== undefined) {
      var w09Normalized = w10NormalizeW09Input(raw.w09Input, { day: raw.w09Day || null });
      if (!w09Normalized.ok) return w09Normalized;
      w09Evidence = w09Normalized.evidence;
    }
    var waivers;
    if (raw.waivers === null || raw.waivers === undefined) waivers = w10EmptyWaivers();
    else {
      var wv = w10NormalizeWaiversFile(raw.waivers);
      if (!wv.ok) return wv;
      waivers = wv.waivers;
    }
    var previousContext = null;
    if (raw.previousReport !== null && raw.previousReport !== undefined) {
      var prev = w10NormalizePreviousReport(raw.previousReport);
      if (!prev.ok) return prev;
      previousContext = prev.context;
    }
    if (previousContext && Date.parse(previousContext.evaluatedAt) > Date.parse(evaluatedAtIso)) {
      return w10Fail('W10 上次报告评估时刻晚于本次评估时刻（禁止未来报告与时间倒流）');
    }
    return { ok: true, inputs: {
      targetCommit: target.value,
      targetStatus: target.status,
      mode: raw.mode,
      evaluatedAt: evaluatedAtIso,
      policy: policyChecked.policy,
      localSummary: localSummary,
      w09Evidence: w09Evidence,
      waivers: waivers,
      previousContext: previousContext
    } };
  }

  function w10ValidateNormalizedInputs(raw) {
    if (!w10IsPlainObjectValue(raw) || !w08SameKeys(raw, ['targetCommit', 'targetStatus', 'mode', 'evaluatedAt', 'policy', 'localSummary', 'w09Evidence', 'waivers', 'previousContext'])) {
      return w10Fail('W10 归一化输入字段无效');
    }
    if (raw.mode !== 'precheck' && raw.mode !== 'merge') return w10Fail('W10 归一化输入模式无效');
    if (!w08IsIsoTimestamp(raw.evaluatedAt)) return w10Fail('W10 归一化输入时间无效');
    if (['valid', 'missing', 'invalid'].indexOf(raw.targetStatus) === -1) return w10Fail('W10 归一化目标状态无效');
    if (raw.targetStatus === 'valid') {
      if (typeof raw.targetCommit !== 'string' || !(/^[0-9a-f]{40}$/.test(raw.targetCommit) || w08IsHash64(raw.targetCommit))) return w10Fail('W10 归一化目标提交无效');
    } else if (raw.targetCommit !== null) return w10Fail('W10 归一化目标提交状态不一致');
    var p = w10ValidatePolicy(raw.policy);
    if (!p.ok) return p;
    if (canonicalStringify(p.policy) !== canonicalStringify(raw.policy)) return w10Fail('W10 归一化策略不一致');
    if (raw.localSummary !== null) {
      var ls = w08ValidateSummarySnapshot(raw.localSummary);
      if (!ls.ok) return ls;
      if (canonicalStringify(ls.summary) !== canonicalStringify(raw.localSummary)) return w10Fail('W10 归一化本地摘要不一致');
    }
    if (raw.w09Evidence !== null) {
      var we = w10ValidateW09Evidence(raw.w09Evidence);
      if (!we.ok) return we;
    }
    var wv = w10ValidateWaiverNormalized(raw.waivers);
    if (!wv.ok) return wv;
    if (raw.previousContext !== null) {
      var pc = w10ValidatePreviousContext(raw.previousContext);
      if (!pc.ok) return pc;
      if (Date.parse(raw.previousContext.evaluatedAt) > Date.parse(raw.evaluatedAt)) {
        return w10Fail('W10 上次报告评估时刻晚于本次评估时刻（禁止未来报告与时间倒流）');
      }
    }
    return { ok: true, inputs: raw };
  }


  var W10_HARD_RULE_IDS = Object.freeze([
    'W10-TARGET-COMMIT', 'W10-METRIC-GAP',
    'LOCAL-SUMMARY-MISSING', 'LOCAL-SUITE-MISSING', 'LOCAL-SUITE-FAILED',
    'LOCAL-TARGET-MISMATCH', 'LOCAL-CHECKOUT-CLEAN', 'LOCAL-SUMMARY-CONTRADICTION',
    'LOCAL-SCRIPT-FINGERPRINT', 'LOCAL-SUMMARY-SYNTHETIC', 'LOCAL-SUMMARY-STALE',
    'EVIDENCE-FUTURE',
    'W09-SYNTHETIC-DEMO', 'W09-NOT-EXECUTED', 'W09-TARGET-MISMATCH', 'W09-DIRTY-TREE',
    'W09-VERSION-UNVERIFIED', 'W09-TIME-MISALIGNED', 'W09-FUTURE-EVIDENCE', 'W09-STALE-EVIDENCE',
    'W09-HISTORY-UNRESTORABLE', 'W09-BASELINE', 'W09-BASELINE-VERSION', 'W09-BASELINE-INSUFFICIENT',
    'W09-REAL-FAILURE', 'W09-COVERAGE-GAP', 'W09-COMPATIBILITY', 'W09-COLLECTION-QUALITY',
    'W09-COLLECTION-GAP', 'W09-TARGET-RUN',
    'W10-WAIVER-INVALID', 'W10-WAIVER-EXPIRED', 'W10-WAIVER-INACTIVE', 'W10-WAIVER-EXPIRING'
  ]);

  function w10RoundHours(value) {
    return Math.round(value * 100) / 100;
  }

  function w10RoundScore(value) {
    return Math.round(value * 100) / 100;
  }

  function w10FindingKeyFor(ruleId, line, scope, targetAlias, testAlias, objectAlias) {
    return w08Sha256(canonicalStringify({
      ruleId: ruleId, line: line, scope: scope,
      targetAlias: targetAlias || null, testAlias: testAlias || null, objectAlias: objectAlias || null
    }));
  }

  function w10FindingIdFromKey(findingKey) {
    return 'W10-' + findingKey.slice(0, 8).toUpperCase();
  }

  function w10SafeEvidenceRefs(list) {
    var out = [];
    (list || []).forEach(function (item) {
      if (!item || typeof item !== 'object') return;
      out.push({
        source: typeof item.source === 'string' ? item.source : 'unknown',
        label: typeof item.label === 'string' ? item.label : '证据',
        roundAlias: typeof item.roundAlias === 'string' ? item.roundAlias : null,
        roundKey: typeof item.roundKey === 'string' ? item.roundKey : null,
        alertId: typeof item.alertId === 'string' ? item.alertId : null,
        suite: typeof item.suite === 'string' ? item.suite : null,
        day: typeof item.day === 'string' ? item.day : null
      });
    });
    return out;
  }

  function w10DedupeEvidenceRefs(refs) {
    var seen = Object.create(null);
    var out = [];
    (refs || []).forEach(function (ref) {
      var key = canonicalStringify(ref);
      if (seen[key]) return;
      seen[key] = true;
      out.push(ref);
    });
    return out;
  }

  function w10SortFindings(findings) {
    function rank(f) {
      return W10_SEVERITIES.indexOf(f.severity);
    }
    function lineRank(f) {
      var idx = W10_LINE_ORDER.indexOf(f.line);
      return idx === -1 ? 99 : idx;
    }
    return findings.slice().sort(function (a, b) {
      if (rank(a) !== rank(b)) return rank(a) - rank(b);
      if (lineRank(a) !== lineRank(b)) return lineRank(a) - lineRank(b);
      if (a.findingId !== b.findingId) return a.findingId < b.findingId ? -1 : 1;
      return 0;
    });
  }

  function w10SortEvidenceChecks(list) {
    return list.slice().sort(function (a, b) {
      var ka = canonicalStringify(a);
      var kb = canonicalStringify(b);
      return ka < kb ? -1 : (ka > kb ? 1 : 0);
    });
  }

  function w10RunVersionLabel(version) {
    if (!version) return '未记录版本';
    if (version.source === 'git-worktree' && version.gitAvailable) {
      return 'Git ' + String(version.gitCommit || '').slice(0, 12) + ' · ' + (version.gitDirty ? '工作树脏' : '工作树干净');
    }
    if (version.source === 'git-worktree-unavailable') return 'Git 版本不可用';
    if (version.source === 'replay-archive-unbound' || version.source === 'replay-synthetic-unbound') return '离线回放未绑定版本';
    if (version.source === 'synthetic-demo') return '合成演示时间线（非真实版本）';
    return '未知版本';
  }

  function w10W09CleanGitVersion(version) {
    return !!version && version.source === 'git-worktree' && version.gitAvailable === true &&
      version.gitDirty === false && typeof version.gitCommit === 'string' &&
      (/^[0-9a-f]{40}$/.test(version.gitCommit) || w08IsHash64(version.gitCommit));
  }

  function w10W09RunPrimaryCoverageOk(run) {
    if (!run || !Array.isArray(run.lines)) return false;
    var seen = Object.create(null);
    for (var li = 0; li < W10_PRIMARY_LINES.length; li += 1) {
      var lineName = W10_PRIMARY_LINES[li];
      var snap = null;
      for (var ri = 0; ri < run.lines.length; ri += 1) {
        if (run.lines[ri].line === lineName) { snap = run.lines[ri]; break; }
      }
      if (!snap) return false;
      if (snap.sourceType !== 'redacted-local' || snap.status !== 'passed') return false;
      if (!Array.isArray(snap.tests) || snap.tests.length === 0) return false;
      for (var ti = 0; ti < snap.tests.length; ti += 1) {
        if (!snap.tests[ti] || snap.tests[ti].status !== 'passed') return false;
      }
      seen[lineName] = true;
    }
    return W10_PRIMARY_LINES.every(function (lineName) { return seen[lineName] === true; });
  }

  function w10SafeEvidenceText(value, maxLen) {
    if (typeof value !== 'string' || value.length > maxLen) return false;
    if (/[\u0000-\u001f\u007f\\"'`]/.test(value)) return false;
    if (/<[A-Za-z/!?]/.test(value) || value.indexOf('>') !== -1) return false;
    if (/(?:^|[\s（(：:，,;；])\/(?:Volumes|Users|home|tmp|var|etc|private|Applications|Library|System|proc|dev)\b/i.test(value)) return false;
    if (/(^|\/)\.\.(\/|$)/.test(value) || /\.\.\//.test(value) || /\/\.\./.test(value)) return false;
    if (/^(?:file|https?|ftp|data):\/\//i.test(value)) return false;
    return true;
  }

  function w10ValidateSafeTree(value, depth, maxDepth, maxStringLen) {
    if (depth > maxDepth) return w10Fail('W10 输入嵌套层级超限');
    if (value === null || typeof value === 'boolean') return { ok: true };
    if (typeof value === 'number') {
      if (!Number.isFinite(value)) return w10Fail('W10 输入包含非有限数值');
      return { ok: true };
    }
    if (typeof value === 'string') {
      if (!w10SafeEvidenceText(value, maxStringLen)) return w10Fail('W10 输入包含非法字符、路径或超长文本');
      return { ok: true };
    }
    if (Array.isArray(value)) {
      if (value.length > 2000) return w10Fail('W10 输入数组超限');
      for (var i = 0; i < value.length; i += 1) {
        var ar = w10ValidateSafeTree(value[i], depth + 1, maxDepth, maxStringLen);
        if (!ar.ok) return ar;
      }
      return { ok: true };
    }
    if (!w10IsPlainObjectValue(value)) return w10Fail('W10 输入结构无效');
    var keys = Object.keys(value);
    if (keys.length > 128) return w10Fail('W10 输入对象字段过多');
    for (var ki = 0; ki < keys.length; ki += 1) {
      var k = keys[ki];
      if (k === '__proto__' || k === 'prototype' || k === 'constructor') return w10Fail('W10 输入包含非法字段名');
      if (!w10SafeEvidenceText(k, 80)) return w10Fail('W10 输入字段名无效');
      var vr = w10ValidateSafeTree(value[k], depth + 1, maxDepth, maxStringLen);
      if (!vr.ok) return vr;
    }
    return { ok: true };
  }

  function w10EvaluateNormalizedInputs(rawInputs) {
    var checkedInputs = w10ValidateNormalizedInputs(rawInputs);
    if (!checkedInputs.ok) return checkedInputs;
    var inputs = w10Clone(rawInputs);
    var policy = inputs.policy;
    var targetCommit = inputs.targetCommit;
    var targetStatus = inputs.targetStatus;
    var mode = inputs.mode;
    var evaluatedAt = inputs.evaluatedAt;
    var evalMs = Date.parse(evaluatedAt);
    var skewMs = policy.freshness.maxFutureSkewSeconds * 1000;
    var findings = [];
    var findingMap = Object.create(null);
    var evidenceChecks = [];
    var evidenceCheckMap = Object.create(null);
    var budgetStats = Object.create(null);
    policy.budgets.forEach(function (b) {
      budgetStats[b.budgetId] = { budgetId: b.budgetId, metric: b.metric, unit: b.unit, scope: b.scope, line: b.line, threshold: b.threshold, severity: b.severity, observations: 0, checksPassed: 0, exceeded: false, gaps: 0, waived: 0, findingIds: [] };
    });

    function addFinding(spec) {
      var line = W10_LINE_ORDER.indexOf(spec.line) !== -1 || spec.line === 'ALL' ? spec.line : 'ALL';
      var targetAlias = spec.targetAlias === undefined ? null : spec.targetAlias;
      var testAlias = spec.testAlias === undefined ? null : spec.testAlias;
      var objectAlias = spec.objectAlias === undefined ? null : spec.objectAlias;
      var findingKey = w10FindingKeyFor(spec.ruleId, line, spec.scope, targetAlias, testAlias, objectAlias);
      if (findingMap[findingKey]) return findingMap[findingKey];
      var rawSeverity = ['blocker', 'insufficient', 'warning', 'info'].indexOf(spec.rawSeverity) !== -1 ? spec.rawSeverity : 'warning';
      var finding = {
        findingId: w10FindingIdFromKey(findingKey),
        findingKey: findingKey,
        ruleId: spec.ruleId,
        category: spec.category,
        line: line,
        lineLabel: W10_LINE_LABELS[line] || line,
        scope: spec.scope,
        targetAlias: targetAlias,
        testAlias: testAlias,
        objectAlias: objectAlias,
        title: spec.title,
        rawSeverity: rawSeverity,
        rawSeverityLabel: W10_SEVERITY_LABELS[rawSeverity],
        severity: rawSeverity,
        severityLabel: W10_SEVERITY_LABELS[rawSeverity],
        waived: false,
        waiverId: null,
        hardRule: spec.hardRule === true,
        waivable: spec.waivable === true,
        reviewStatus: null,
        observed: spec.observed ? w10Clone(spec.observed) : null,
        threshold: spec.threshold ? w10Clone(spec.threshold) : null,
        facts: spec.facts ? w10Clone(spec.facts) : {},
        evidenceRefs: w10DedupeEvidenceRefs(w10SafeEvidenceRefs(spec.evidenceRefs)),
        action: spec.action,
        reviewSuggestion: spec.reviewSuggestion
      };
      findings.push(finding);
      findingMap[findingKey] = finding;
      if (finding.category === 'budget' && budgetStats[finding.ruleId]) {
        budgetStats[finding.ruleId].exceeded = true;
        budgetStats[finding.ruleId].findingIds.push(finding.findingId);
      }
      if (spec.category === 'budget' && spec.ruleId === 'W10-METRIC-GAP' && spec.facts && spec.facts.budgetId && budgetStats[spec.facts.budgetId]) {
        budgetStats[spec.facts.budgetId].gaps += 1;
      }
      return finding;
    }

    function addEvidenceCheck(spec) {
      var line = W10_LINE_ORDER.indexOf(spec.line) !== -1 || spec.line === 'ALL' ? spec.line : 'ALL';
      var item = {
        ruleId: spec.ruleId,
        line: line,
        scope: spec.scope,
        targetAlias: spec.targetAlias === undefined ? null : spec.targetAlias,
        testAlias: spec.testAlias === undefined ? null : spec.testAlias,
        objectAlias: spec.objectAlias === undefined ? null : spec.objectAlias,
        status: spec.status || 'passed',
        evidenceRefs: w10DedupeEvidenceRefs(w10SafeEvidenceRefs(spec.evidenceRefs)),
        note: spec.note || ''
      };
      if (typeof spec.observedAt === 'string' && w08IsIsoTimestamp(spec.observedAt)) item.observedAt = spec.observedAt;
      var key = canonicalStringify({ ruleId: item.ruleId, line: item.line, scope: item.scope, targetAlias: item.targetAlias, testAlias: item.testAlias, objectAlias: item.objectAlias });
      if (evidenceCheckMap[key]) {
        if (evidenceCheckMap[key].status === 'passed' && item.status !== 'passed') return evidenceCheckMap[key];
        if (item.status === 'passed') evidenceCheckMap[key] = item;
        return evidenceCheckMap[key];
      }
      evidenceCheckMap[key] = item;
      evidenceChecks.push(item);
      return item;
    }

    function localRef(suiteName, extra) {
      return {
        source: 'local-summary',
        label: suiteName ? '本地检查摘要 · ' + suiteName : '本地检查摘要',
        roundAlias: null, roundKey: null, alertId: null, suite: suiteName || null, day: null
      };
    }

    function w09Ref(label, extra) {
      extra = extra || {};
      return {
        source: 'w09-evidence',
        label: label,
        roundAlias: extra.roundAlias || null,
        roundKey: extra.roundKey || null,
        alertId: extra.alertId || null,
        suite: null,
        day: extra.day || null
      };
    }

    // 1) Target commit
    if (targetStatus !== 'valid') {
      addFinding({
        ruleId: 'W10-TARGET-COMMIT', category: 'target', line: 'ALL', scope: 'target',
        targetAlias: null, testAlias: null, objectAlias: 'target',
        title: targetStatus === 'missing' ? '缺少显式完整目标提交 SHA' : '目标提交 SHA 无效（需完整 40/64 位十六进制）',
        rawSeverity: targetStatus === 'missing' ? 'insufficient' : 'blocker',
        hardRule: true, waivable: false,
        observed: { targetStatus: targetStatus },
        threshold: null,
        facts: { targetStatus: targetStatus },
        evidenceRefs: [],
        action: '显式提供完整目标 Git SHA（40/64 位，不接受短前缀/通配）后重新评估',
        reviewSuggestion: '确认目标提交与待合并/待验证提交完全一致，不使用短前缀或未知版本'
      });
    }

    // 2) Local project checks
    var localSummary = inputs.localSummary;
    var localAnalysis = null;
    var localLedger = {
      provided: false, syntheticDemo: false, syntheticDemoLabel: null,
      targetStatus: 'not-provided', targetMatched: false,
      startedAt: null, finishedAt: null, durationMs: null,
      ageHours: null, stale: false, future: false,
      checkoutConsistent: false, dirty: false, cleanCommitDeclared: false, cleanCommitComputed: false, cleanCommitConsistent: false,
      contradictions: [], suites: [], blockers: [], readinessBasis: 'declared-summary-fields-only',
      localEvidenceReady: false, localBaseValid: false
    };
    var localBaseValid = false;
    if (!localSummary) {
      addFinding({
        ruleId: 'LOCAL-SUMMARY-MISSING', category: 'local-check', line: 'ALL', scope: 'project-local-summary',
        targetAlias: null, testAlias: null, objectAlias: 'summary',
        title: '缺少四组项目级本地检查 summary.json（contracts/synthetic/art-preview/native-workshop）',
        rawSeverity: 'insufficient', hardRule: true, waivable: false,
        observed: { suiteCount: 0 },
        threshold: { requiredSuites: W08_SUITE_NAMES.slice() },
        facts: { missingSuites: W08_SUITE_NAMES.slice() },
        evidenceRefs: [],
        action: '在完整目标提交的干净工作树运行四组本地检查并显式导入原始 summary.json（不可豁免）',
        reviewSuggestion: '四组检查须完整通过且 summary 目标 SHA 精确匹配；summary 仅声明完整度，未核验日志/签名'
      });
      W08_SUITE_NAMES.forEach(function (suite) {
        localLedger.suites.push({ name: suite, declared: false, resultPresent: false, exitCode: null, status: 'missing-summary', statusLabel: '缺少摘要', scriptFingerprintShort: null, evidenceValid: false });
      });
    } else {
      var analyzed = w08AnalyzeLocalChecks(localSummary, targetStatus === 'valid' ? targetCommit : null);
      if (!analyzed.ok) return analyzed;
      localAnalysis = analyzed.analysis;
      localLedger.provided = true;
      localLedger.syntheticDemo = localAnalysis.syntheticDemo === true;
      localLedger.syntheticDemoLabel = localAnalysis.syntheticDemoLabel;
      localLedger.targetStatus = localAnalysis.targetCommit.status;
      localLedger.targetMatched = localAnalysis.targetCommit.matched === true;
      localLedger.startedAt = localAnalysis.sourceSummary.startedAt;
      localLedger.finishedAt = localAnalysis.sourceSummary.finishedAt;
      localLedger.durationMs = localAnalysis.sourceSummary.durationMs;
      localLedger.checkoutConsistent = localAnalysis.checkout.consistent === true;
      localLedger.dirty = localAnalysis.checkout.start.dirty === true || localAnalysis.checkout.final.dirty === true;
      localLedger.cleanCommitDeclared = localAnalysis.cleanCommit.declared === true;
      localLedger.cleanCommitComputed = localAnalysis.cleanCommit.computed === true;
      localLedger.cleanCommitConsistent = localAnalysis.cleanCommit.consistent === true;
      localLedger.contradictions = localAnalysis.contradictions.map(function (item) { return item.code; });
      localLedger.blockers = localAnalysis.blockers.map(function (item) { return item.code; });
      localLedger.localEvidenceReady = localAnalysis.localEvidenceReady === true;
      var localStartMs = Date.parse(localAnalysis.sourceSummary.startedAt);
      var localEndMs = Date.parse(localAnalysis.sourceSummary.finishedAt);
      var localFuture = localStartMs > evalMs + skewMs || localEndMs > evalMs + skewMs;
      localLedger.future = localFuture;
      var localAgeMs = localFuture ? null : evalMs - localEndMs;
      localLedger.ageHours = localAgeMs === null ? null : w10RoundHours(localAgeMs / 3600000);
      var localStale = localAgeMs !== null && localAgeMs > policy.freshness.maxLocalSummaryAgeHours * 3600000;
      localLedger.stale = localStale;
      if (localFuture) {
        addFinding({
          ruleId: 'EVIDENCE-FUTURE', category: 'freshness', line: 'ALL', scope: 'project-local-summary',
          targetAlias: null, testAlias: null, objectAlias: 'local-summary-time',
          title: '本地检查摘要时间晚于评估时刻（未来证据）',
          rawSeverity: 'blocker', hardRule: true, waivable: false,
          observed: { startedAt: localLedger.startedAt, finishedAt: localLedger.finishedAt, evaluatedAt: evaluatedAt },
          threshold: { maxFutureSkewSeconds: policy.freshness.maxFutureSkewSeconds },
          facts: { startedAt: localLedger.startedAt, finishedAt: localLedger.finishedAt, evaluatedAt: evaluatedAt },
          evidenceRefs: [localRef(null)],
          action: '使用不晚于当前评估时刻的真实本地检查摘要；不得使用未来时间证据',
          reviewSuggestion: '核对本机 UTC 时钟与 summary 时间字段后重新运行检查'
        });
      } else if (localStale) {
        addFinding({
          ruleId: 'LOCAL-SUMMARY-STALE', category: 'freshness', line: 'ALL', scope: 'project-local-summary',
          targetAlias: null, testAlias: null, objectAlias: 'local-summary-time',
          title: '本地检查摘要已过期（超过策略时效）',
          rawSeverity: mode === 'merge' ? 'blocker' : 'warning', hardRule: true, waivable: false,
          observed: { ageHours: localLedger.ageHours, finishedAt: localLedger.finishedAt },
          threshold: { maxAgeHours: policy.freshness.maxLocalSummaryAgeHours },
          facts: { ageHours: localLedger.ageHours, finishedAt: localLedger.finishedAt, maxAgeHours: policy.freshness.maxLocalSummaryAgeHours },
          evidenceRefs: [localRef(null)],
          action: '在完整目标提交上重新运行四组本地检查并导入新鲜摘要',
          reviewSuggestion: '过期摘要不能代表当前提交；合并前必须使用新鲜且目标匹配的摘要'
        });
      }
      if (localAnalysis.syntheticDemo) {
        addFinding({
          ruleId: 'LOCAL-SUMMARY-SYNTHETIC', category: 'local-check', line: 'ALL', scope: 'project-local-summary',
          targetAlias: null, testAlias: null, objectAlias: 'summary',
          title: '本地检查摘要为合成演示（非真实证据）',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { syntheticDemo: true },
          threshold: null,
          facts: { sourceHash: localAnalysis.sourceSummary.sourceHash, syntheticDemo: true },
          evidenceRefs: [localRef(null)],
          action: '提供真实 scripts/local_checks.py 原始 summary.json 并重新评估；合成演示不产生真实通过退出码',
          reviewSuggestion: '严格区分合成样例与真实项目检查摘要'
        });
      }
      if (localAnalysis.targetCommit.status !== 'matched') {
        addFinding({
          ruleId: 'LOCAL-TARGET-MISMATCH', category: 'local-check', line: 'ALL', scope: 'project-local-summary',
          targetAlias: null, testAlias: null, objectAlias: 'summary',
          title: '本地检查摘要目标提交未精确匹配完整目标 SHA',
          rawSeverity: 'blocker', hardRule: true, waivable: false,
          observed: { targetStatus: localAnalysis.targetCommit.status, matchedStart: localAnalysis.targetCommit.matchedStart, matchedFinal: localAnalysis.targetCommit.matchedFinal },
          threshold: { targetCommit: targetCommit, algorithm: 'exact-full-sha' },
          facts: { targetStatus: localAnalysis.targetCommit.status, provided: localAnalysis.targetCommit.provided, valid: localAnalysis.targetCommit.valid, matchedStart: localAnalysis.targetCommit.matchedStart, matchedFinal: localAnalysis.targetCommit.matchedFinal },
          evidenceRefs: [localRef(null)],
          action: '在完整目标提交的干净工作树上重新运行四组本地检查生成 summary.json',
          reviewSuggestion: '不接受短前缀、脏树、起止不同提交或目标不符的摘要'
        });
      }
      if (!localAnalysis.checkout.consistent || localAnalysis.checkout.start.dirty || localAnalysis.checkout.final.dirty ||
          !localAnalysis.cleanCommit.consistent || !localAnalysis.cleanCommit.computed || !localAnalysis.cleanCommit.declared) {
        addFinding({
          ruleId: 'LOCAL-CHECKOUT-CLEAN', category: 'local-check', line: 'ALL', scope: 'project-local-summary',
          targetAlias: null, testAlias: null, objectAlias: 'summary',
          title: '本地检查工作树不干净，或起止 checkout / clean_commit 不一致',
          rawSeverity: 'blocker', hardRule: true, waivable: false,
          observed: {
            checkoutConsistent: localAnalysis.checkout.consistent,
            startDirty: localAnalysis.checkout.start.dirty,
            finalDirty: localAnalysis.checkout.final.dirty,
            cleanCommitDeclared: localAnalysis.cleanCommit.declared,
            cleanCommitComputed: localAnalysis.cleanCommit.computed,
            cleanCommitConsistent: localAnalysis.cleanCommit.consistent
          },
          threshold: { requireClean: true },
          facts: {
            checkoutConsistent: localAnalysis.checkout.consistent,
            cleanCommitConsistent: localAnalysis.cleanCommit.consistent,
            dirty: localLedger.dirty
          },
          evidenceRefs: [localRef(null)],
          action: '清理/提交工作树后在干净最终提交上重新运行四组本地检查',
          reviewSuggestion: '起止提交必须一致、dirty=false 且 clean_commit=true；脏树/跨提交摘要不可作为干净证据'
        });
      }
      if (localAnalysis.contradictions.length > 0) {
        addFinding({
          ruleId: 'LOCAL-SUMMARY-CONTRADICTION', category: 'local-check', line: 'ALL', scope: 'project-local-summary',
          targetAlias: null, testAlias: null, objectAlias: 'summary',
          title: '本地检查摘要存在矛盾/重复冲突标记',
          rawSeverity: 'blocker', hardRule: true, waivable: false,
          observed: { contradictionCount: localAnalysis.contradictions.length },
          threshold: { maximum: 0 },
          facts: { codes: localAnalysis.contradictions.map(function (item) { return item.code; }) },
          evidenceRefs: [localRef(null)],
          action: '重新运行四组本地检查并修复 summary 声明与结果/脚本指纹/checkout 的矛盾',
          reviewSuggestion: '声明与结果必须一致：不得声明通过却缺结果、缺脚本指纹或时间倒置'
        });
      }
      localBaseValid = !localAnalysis.syntheticDemo && localAnalysis.targetCommit.status === 'matched' &&
        localAnalysis.checkout.consistent && !localAnalysis.checkout.start.dirty && !localAnalysis.checkout.final.dirty &&
        localAnalysis.cleanCommit.consistent && localAnalysis.cleanCommit.computed && localAnalysis.cleanCommit.declared &&
        localAnalysis.contradictions.length === 0 && !localFuture && !localStale;
      for (var sIdx = 0; sIdx < localAnalysis.suites.length; sIdx += 1) {
        var suiteInfo = localAnalysis.suites[sIdx];
        var suiteName = suiteInfo.name;
        var suiteStatus = 'missing';
        var suitePassed = false;
        if (!suiteInfo.declared || !suiteInfo.resultPresent) {
          suiteStatus = 'missing';
          addFinding({
            ruleId: 'LOCAL-SUITE-MISSING', category: 'local-check', line: 'ALL', scope: 'project-local-suite',
            targetAlias: null, testAlias: null, objectAlias: suiteName,
            title: (suiteInfo.declared ? '本地检查组未运行/缺少结果：' : '缺少本地检查组：') + suiteName,
            rawSeverity: 'insufficient', hardRule: true, waivable: false,
            observed: { suite: suiteName, declared: suiteInfo.declared, resultPresent: suiteInfo.resultPresent, exitCode: suiteInfo.exitCode },
            threshold: { requiredExitCode: 0, requiredSuites: W08_SUITE_NAMES.slice() },
            facts: { suite: suiteName, declared: suiteInfo.declared, resultPresent: suiteInfo.resultPresent, status: suiteStatus },
            evidenceRefs: [localRef(suiteName)],
            action: '运行检查组 ' + suiteName + ' 并将退出码结果写入 summary.json（不可豁免）',
            reviewSuggestion: '四组 contracts/synthetic/art-preview/native-workshop 均必须声明且存在结果'
          });
        } else if (suiteInfo.exitCode !== 0) {
          suiteStatus = 'failed';
          addFinding({
            ruleId: 'LOCAL-SUITE-FAILED', category: 'local-check', line: 'ALL', scope: 'project-local-suite',
            targetAlias: null, testAlias: null, objectAlias: suiteName,
            title: '本地检查组未通过：' + suiteName,
            rawSeverity: 'blocker', hardRule: true, waivable: false,
            observed: { suite: suiteName, exitCode: suiteInfo.exitCode, exitStatus: suiteInfo.exitStatus },
            threshold: { requiredExitCode: 0 },
            facts: { suite: suiteName, exitCode: suiteInfo.exitCode, exitStatus: suiteInfo.exitStatus },
            evidenceRefs: [localRef(suiteName)],
            action: '修复 ' + suiteName + ' 失败（退出码/信号）后在干净目标提交重跑全部四组检查并更新 summary.json（不可豁免）',
            reviewSuggestion: '失败检查组必须在目标提交上真实通过；豁免不适用于硬性项目检查'
          });
        } else {
          suiteStatus = 'passed';
          suitePassed = true;
        }
        if (suiteInfo.declared && !suiteInfo.scriptSha256) {
          suitePassed = suiteInfo.resultPresent && suiteInfo.exitCode === 0;
          addFinding({
            ruleId: 'LOCAL-SCRIPT-FINGERPRINT', category: 'local-check', line: 'ALL', scope: 'project-local-suite',
            targetAlias: null, testAlias: null, objectAlias: suiteName,
            title: '本地检查组缺少脚本 SHA-256 指纹：' + suiteName,
            rawSeverity: 'blocker', hardRule: true, waivable: false,
            observed: { suite: suiteName, scriptFingerprintShort: null },
            threshold: { requireScriptSha256: true },
            facts: { suite: suiteName, declared: suiteInfo.declared, resultPresent: suiteInfo.resultPresent, exitCode: suiteInfo.exitCode },
            evidenceRefs: [localRef(suiteName)],
            action: '按 scripts/local_checks.py 原始格式提供声明组的 script_sha256 后重跑检查',
            reviewSuggestion: '声明通过的检查组必须提供脚本指纹；缺失时不可视为完整证据'
          });
        }
        var suiteEvidenceValid = localBaseValid && suitePassed && !!suiteInfo.scriptSha256;
        if (suiteEvidenceValid) {
          addEvidenceCheck({ ruleId: 'LOCAL-SUITE-MISSING', line: 'ALL', scope: 'project-local-suite', targetAlias: null, testAlias: null, objectAlias: suiteName, status: 'passed', evidenceRefs: [localRef(suiteName)], note: '当前摘要该组已声明且通过' });
          addEvidenceCheck({ ruleId: 'LOCAL-SUITE-FAILED', line: 'ALL', scope: 'project-local-suite', targetAlias: null, testAlias: null, objectAlias: suiteName, status: 'passed', evidenceRefs: [localRef(suiteName)], note: '当前摘要该组退出码 0' });
          addEvidenceCheck({ ruleId: 'LOCAL-SCRIPT-FINGERPRINT', line: 'ALL', scope: 'project-local-suite', targetAlias: null, testAlias: null, objectAlias: suiteName, status: 'passed', evidenceRefs: [localRef(suiteName)], note: '当前摘要该组脚本指纹存在' });
        }
        localLedger.suites.push({
          name: suiteName, declared: suiteInfo.declared, resultPresent: suiteInfo.resultPresent,
          exitCode: suiteInfo.exitCode, status: suiteStatus, statusLabel: suiteInfo.statusLabel,
          scriptFingerprintShort: suiteInfo.scriptFingerprintShort,
          evidenceValid: suiteEvidenceValid
        });
      }
      var allLocalSuitesPassed = localAnalysis.suites.length === W08_SUITE_NAMES.length &&
        localAnalysis.suites.every(function (suite) { return suite.declared && suite.resultPresent && suite.exitCode === 0 && !!suite.scriptSha256; });
      localLedger.localBaseValid = localBaseValid;
      localLedger.localEvidenceReady = localBaseValid && allLocalSuitesPassed;
      if (localBaseValid) {
        addEvidenceCheck({ ruleId: 'LOCAL-TARGET-MISMATCH', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要目标提交精确匹配' });
        addEvidenceCheck({ ruleId: 'LOCAL-CHECKOUT-CLEAN', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要 checkout/clean_commit 干净一致' });
        addEvidenceCheck({ ruleId: 'LOCAL-SUMMARY-CONTRADICTION', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要无矛盾标记' });
      }
      if (localLedger.localEvidenceReady) {
        addEvidenceCheck({ ruleId: 'LOCAL-SUMMARY-MISSING', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要已提供且四组完整有效' });
        addEvidenceCheck({ ruleId: 'LOCAL-SUMMARY-SYNTHETIC', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要为真实证据，非合成演示' });
        addEvidenceCheck({ ruleId: 'LOCAL-SUMMARY-STALE', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要新鲜且在策略时效内' });
        addEvidenceCheck({ ruleId: 'EVIDENCE-FUTURE', line: 'ALL', scope: 'project-local-summary', targetAlias: null, testAlias: null, objectAlias: 'summary', status: 'passed', evidenceRefs: [localRef(null)], note: '当前摘要时间不晚于评估时刻' });
      }
    }

    // 3) W09 patrol evidence (strict selected-day cutoff slice)
    var w09 = inputs.w09Evidence;
    var w09Ledger = {
      provided: false, inputKind: null, day: null, asOfCutoff: null, generatedAt: null,
      sourceLabel: null, synthetic: false, executionSummary: null,
      comparison: null, baseline: null, historyRestorable: false, historyRestoreIssues: [],
      unrestorableAlertCount: 0, gapCodes: [], knownGaps: [],
      alertCounts: { total: 0, active: 0, recovered: 0, pending: 0, persistent: 0, recurrence: 0, coverage_missing: 0, coverageMissing: 0, failure: 0, slowdown: 0, compatibility: 0 },
      alertLedger: [], retests: [], targetInitialRuns: [], validTargetInitialRuns: [], retestRuns: [], invalidRuns: [], referenceRuns: [],
      freshnessAt: null, freshnessAgeHours: null, freshnessAgeMs: null, freshnessStale: false, freshnessFuture: false, freshnessBasis: 'unavailable',
      metrics: { validTargetInitialRunCount: 0, testObservationCount: 0, resourceObservationCount: 0 },
      baselineVersionMatch: 'not-evaluated'
    };
    var w09TargetValid = false;
    var w09Healthy = false;
    var validTargetInitialRuns = [];
    var targetInitialRunsAll = [];
    if (!w09) {
      addFinding({
        ruleId: 'W09-EVIDENCE-MISSING', category: 'w09', line: 'ALL', scope: 'w09-evidence',
        targetAlias: null, testAlias: null, objectAlias: 'w09',
        title: '缺少 W09 巡检证据（状态或按日日报）',
        rawSeverity: 'insufficient', hardRule: true, waivable: false,
        observed: { provided: false },
        threshold: null,
        facts: { provided: false },
        evidenceRefs: [],
        action: '显式导入真实 W09 日末快照状态/日报（需有效目标轮次、固定基线与完整覆盖）；W09 小套件不能替代本地项目检查',
        reviewSuggestion: '确认使用所选 UTC 日末快照而非未来内嵌完整状态；真实/合成严格隔离'
      });
    } else {
      w09Ledger.provided = true;
      w09Ledger.inputKind = w09.inputKind;
      w09Ledger.day = w09.day;
      w09Ledger.asOfCutoff = w09.asOfCutoff;
      w09Ledger.generatedAt = w09.generatedAt;
      w09Ledger.sourceLabel = w09.sourceLabel;
      w09Ledger.synthetic = w09.synthetic;
      w09Ledger.executionSummary = w10Clone(w09.executionSummary);
      var cmp = w09.comparisonCommits || {};
      w09Ledger.comparison = {
        crossCommit: cmp.crossCommit === true,
        baseline: cmp.baseline ? { gitCommit: cmp.baseline.gitCommit || null, gitDirty: cmp.baseline.gitDirty, gitAvailable: cmp.baseline.gitAvailable, versionLabel: cmp.baseline.versionLabel || null } : null,
        runs: Array.isArray(cmp.runs) ? cmp.runs.map(function (r) {
          return { gitCommit: r.gitCommit || null, gitDirty: r.gitDirty, gitAvailable: r.gitAvailable, versionLabel: r.versionLabel || null, crossCommitAuthorized: r.crossCommitAuthorized === true, roundAliases: Array.isArray(r.roundAliases) ? r.roundAliases.slice() : [] };
        }) : [],
        note: typeof cmp.note === 'string' ? cmp.note : null
      };
      w09Ledger.baseline = w09.baseline ? {
        status: w09.baseline.status, statusLabel: w09.baseline.statusLabel,
        sampleRuns: w09.baseline.sampleRuns, requiredRuns: w09.baseline.requiredRuns,
        versionLabel: w09.baseline.versionLabel || null,
        version: w09.baseline.version ? {
          source: w09.baseline.version.source, gitAvailable: w09.baseline.version.gitAvailable === true,
          gitCommit: w09.baseline.version.gitCommit || null,
          gitDirty: w09.baseline.version.gitDirty === true ? true : (w09.baseline.version.gitDirty === false ? false : null)
        } : null,
        fixedAt: w09.baseline.fixedAt || null,
        startedAt: w09.baseline.startedAt || null
      } : null;
      w09Ledger.historyRestorable = w09.historyRestorable === true;
      w09Ledger.historyRestoreIssues = w09.historyRestoreIssues.slice();
      w09Ledger.unrestorableAlertCount = w09.unrestorableAlertCount;
      w09Ledger.gapCodes = w09.gapCodes.slice();
      w09Ledger.knownGaps = w10Clone(w09.knownGaps);
      var cutoffMs = Date.parse(w09.asOfCutoff);
      var generatedMs = Date.parse(w09.generatedAt);
      var evalUtcDay = evaluatedAt.slice(0, 10);
      var anyFutureRun = w09.runs.some(function (r) {
        var g = Date.parse(r.generatedAt);
        return Number.isFinite(g) && g > evalMs + skewMs;
      });
      var w09Future = generatedMs > evalMs + skewMs || anyFutureRun || w09.day > evalUtcDay;
      w09Ledger.freshnessFuture = w09Future;
      if (w09Future) {
        addFinding({
          ruleId: 'W09-FUTURE-EVIDENCE', category: 'freshness', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'time',
          title: 'W09 证据生成/目标主巡检执行时间晚于评估时刻（未来证据）',
          rawSeverity: 'blocker', hardRule: true, waivable: false,
          observed: { day: w09.day, asOfCutoff: w09.asOfCutoff, generatedAt: w09.generatedAt, evaluatedAt: evaluatedAt, futureRunDetected: anyFutureRun },
          threshold: { maxFutureSkewSeconds: policy.freshness.maxFutureSkewSeconds },
          facts: { day: w09.day, asOfCutoff: w09.asOfCutoff, generatedAt: w09.generatedAt, evaluatedAt: evaluatedAt, futureRunDetected: anyFutureRun },
          evidenceRefs: [w09Ref('W09 证据时间', { day: w09.day })],
          action: '使用目标主巡检实际执行时间不晚于当前评估时刻的 W09 日报/状态并重新评估（未来轮次不能刷新新鲜度）',
          reviewSuggestion: '未来时间证据不能冒充当前巡检通过'
        });
      }
      if (w09.synthetic) {
        addFinding({
          ruleId: 'W09-SYNTHETIC-DEMO', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'demo',
          title: 'W09 证据为合成演示（非实测，不产生真实通过）',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { synthetic: true, executionSummary: w10Clone(w09.executionSummary) },
          threshold: null,
          facts: { synthetic: true, sourceMode: w09.sourceMode },
          evidenceRefs: [w09Ref('W09 合成演示状态/日报', { day: w09.day })],
          action: '导入真实执行且目标匹配的 W09 状态/日报；合成演示永不产生真实放行退出信号',
          reviewSuggestion: '真实与合成严格隔离，演示结果仅用于体验规则'
        });
      }
      if (!w09.historyRestorable || w09.unrestorableAlertCount > 0) {
        addFinding({
          ruleId: 'W09-HISTORY-UNRESTORABLE', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'history',
          title: 'W09 所选日报历史不可完整还原（容量裁剪/旧格式缺快照）',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { historyRestorable: w09.historyRestorable, unrestorableAlertCount: w09.unrestorableAlertCount },
          threshold: { requireHistoryRestorable: true },
          facts: { historyRestoreIssues: w09.historyRestoreIssues.slice(), unrestorableAlertCount: w09.unrestorableAlertCount },
          evidenceRefs: [w09Ref('W09 日报历史还原', { day: w09.day })],
          action: '保留完整事件快照并重新生成所选 UTC 日 W09 日报后再评估（不可豁免）',
          reviewSuggestion: '历史不可还原时不能证明当日告警/恢复/复验完整'
        });
      }
      // baseline checks
      if (w09.baseline && w09.baseline.status === 'fixed' && w09.synthetic) {
        w09Ledger.baselineVersionMatch = 'synthetic-demo';
      } else if (w09.baseline && w09.baseline.status === 'fixed') {
        var baseVersion = w09.baseline.version;
        var baseClean = baseVersion && baseVersion.source === 'git-worktree' && baseVersion.gitAvailable === true &&
          baseVersion.gitDirty === false && typeof baseVersion.gitCommit === 'string' && /^[0-9a-f]{40}$|^[0-9a-f]{64}$/.test(baseVersion.gitCommit);
        if (!baseClean) {
          w09Ledger.baselineVersionMatch = 'unverified';
          addFinding({
            ruleId: 'W09-BASELINE-VERSION', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'baseline-version',
            title: 'W09 固定基线未绑定干净可验证的 Git 提交',
            rawSeverity: 'insufficient', hardRule: true, waivable: false,
            observed: { source: baseVersion ? baseVersion.source : null, gitAvailable: baseVersion ? baseVersion.gitAvailable : null, gitDirty: baseVersion ? baseVersion.gitDirty : null },
            threshold: { requireCleanGitWorktree: true },
            facts: { baselineCommit: baseVersion ? baseVersion.gitCommit : null, source: baseVersion ? baseVersion.source : null },
            evidenceRefs: [w09Ref('W09 固定基线版本', { day: w09.day })],
            action: '使用干净可验证 Git 提交重新建立/导入 W09 固定基线证据',
            reviewSuggestion: '离线回放/合成/脏树/未知版本基线不能作为真实目标通过证据'
          });
        } else if (targetStatus === 'valid') {
          var sameBase = baseVersion.gitCommit === targetCommit;
          var crossAuthorized = !!(cmp && cmp.crossCommit === true && cmp.baseline && cmp.baseline.gitCommit === baseVersion.gitCommit &&
            Array.isArray(cmp.runs) && cmp.runs.some(function (r) { return r.gitCommit === targetCommit && r.crossCommitAuthorized === true; }));
          if (sameBase) w09Ledger.baselineVersionMatch = 'exact';
          else if (crossAuthorized) w09Ledger.baselineVersionMatch = 'cross-commit-authorized';
          else {
            w09Ledger.baselineVersionMatch = 'mismatch';
            addFinding({
              ruleId: 'W09-BASELINE-VERSION', category: 'w09', line: 'ALL', scope: 'w09-evidence',
              targetAlias: null, testAlias: null, objectAlias: 'baseline-version',
              title: 'W09 固定基线提交与目标/授权提交不一致',
              rawSeverity: 'blocker', hardRule: true, waivable: false,
              observed: { baselineCommit: baseVersion.gitCommit, targetCommit: targetCommit, crossCommit: !!(cmp && cmp.crossCommit) },
              threshold: { accepted: ['exact-match', 'explicit-cross-clean-commit'] },
              facts: { baselineCommit: baseVersion.gitCommit, targetCommit: targetCommit, crossCommit: !!(cmp && cmp.crossCommit) },
              evidenceRefs: [w09Ref('W09 固定基线版本', { day: w09.day })],
              action: '使用与固定基线一致的目标提交，或通过 W09 --baseline-sha 显式授权跨干净提交比较后重新生成日报',
              reviewSuggestion: '不接受未授权跨提交、脏树、短前缀或未知版本基线'
            });
          }
        } else if (targetStatus !== 'valid') {
          w09Ledger.baselineVersionMatch = 'target-unavailable';
        }
      } else {
        w09Ledger.baselineVersionMatch = 'collecting-or-missing';
        addFinding({
          ruleId: 'W09-BASELINE', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'baseline',
          title: 'W09 固定基线尚未完成（性能/回归比较基线不足）',
          rawSeverity: mode === 'merge' ? 'insufficient' : 'warning', hardRule: true, waivable: false,
          observed: w09.baseline ? { status: w09.baseline.status, sampleRuns: w09.baseline.sampleRuns, requiredRuns: w09.baseline.requiredRuns } : { status: 'missing' },
          threshold: { requiredRuns: W09_RULES.baselineRuns, requiredStatus: 'fixed' },
          facts: { baselineStatus: w09.baseline ? w09.baseline.status : 'missing', sampleRuns: w09.baseline ? w09.baseline.sampleRuns : 0 },
          evidenceRefs: [w09Ref('W09 基线', { day: w09.day })],
          action: '完成连续 3 轮完整兼容通过样本固定基线后再评估目标轮次',
          reviewSuggestion: '基线收集阶段不做性能退化结论；有效目标轮次与历史基线须分清'
        });
      }

      // gap codes check
      var gapSet = Object.create(null);
      w09.gapCodes.forEach(function (code) { gapSet[code] = true; });
      var compatGaps = ['line-incompatible', 'version-changed'].filter(function (c) { return gapSet[c]; });
      if (compatGaps.length > 0) {
        addFinding({
          ruleId: 'W09-COMPATIBILITY', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'compatibility',
          title: 'W09 存在版本或目标口径不兼容缺口',
          rawSeverity: 'blocker', hardRule: true, waivable: false,
          observed: { gapCodes: compatGaps },
          threshold: null,
          facts: { gapCodes: compatGaps },
          evidenceRefs: [w09Ref('W09 数据缺口/兼容性', { day: w09.day })],
          action: '核对目标版本/适配器/配置/资源口径；仅在允许的显式跨干净提交授权下重新巡检，不兼容期间不做恢复/性能结论',
          reviewSuggestion: '版本或口径不兼容不能作为目标通过证据'
        });
      }
      var coverageGaps = ['coverage-gap', 'coverage-missing', 'missing-line', 'line-unavailable', 'line-incomplete', 'line-skipped', 'line-no-tests'].filter(function (c) { return gapSet[c]; });
      if (coverageGaps.length > 0) {
        addFinding({
          ruleId: 'W09-COVERAGE-GAP', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'summary',
          title: 'W09 数据缺口包含缺测/跳过/未覆盖/不完整',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { gapCodes: coverageGaps },
          threshold: { requireCompletePrimaryCoverage: true },
          facts: { gapCodes: coverageGaps },
          evidenceRefs: [w09Ref('W09 覆盖缺口', { day: w09.day })],
          action: '补齐 A/R/H/iOS 主覆盖与测试真实采集后重跑 W09 目标轮次（不可豁免）',
          reviewSuggestion: '缺测/跳过/未覆盖不得冒充真实通过'
        });
      }
      if (gapSet['insufficient-baseline']) {
        addFinding({
          ruleId: 'W09-BASELINE-INSUFFICIENT', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'baseline-insufficient',
          title: 'W09 部分测试性能基线样本不足（<3 样本）',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { gap: 'insufficient-baseline' },
          threshold: { minBaselineSamples: W09_RULES.minBaselineSamples },
          facts: { gapCode: 'insufficient-baseline' },
          evidenceRefs: [w09Ref('W09 基线样本缺口', { day: w09.day })],
          action: '补足固定基线样本覆盖后再进行性能预算判定（缺失不可补零/不可豁免）',
          reviewSuggestion: '基线样本不足不判定性能退化，也不能算作通过'
        });
      }
      var runGapCollection = ['collection-failed', 'collection-incomplete', 'collection-skipped', 'collection-no-tests'].filter(function (c) { return gapSet[c]; });
      if (runGapCollection.length > 0) {
        addFinding({
          ruleId: 'W09-COLLECTION-GAP', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'collection-gap',
          title: 'W09 轮次采集质量存在失败/不完整/跳过/无测试结果',
          rawSeverity: runGapCollection.indexOf('collection-failed') !== -1 ? 'blocker' : 'insufficient',
          hardRule: true, waivable: false,
          observed: { gapCodes: runGapCollection },
          threshold: { requireCollectionPassed: true },
          facts: { gapCodes: runGapCollection },
          evidenceRefs: [w09Ref('W09 采集质量缺口', { day: w09.day })],
          action: '修复采集失败/不完整后在完整目标提交上重跑 W09 巡检（不可豁免）',
          reviewSuggestion: '不完整采集不能冒充通过'
        });
      }

      // runs classification
      var anySyntheticRun = w09.runs.some(function (r) { return r.synthetic === true; });
      if (anySyntheticRun && !w09.synthetic) {
        addFinding({
          ruleId: 'W09-SYNTHETIC-DEMO', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'demo',
          title: 'W09 证据包含合成轮次，非真实执行',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { syntheticRunCount: w09.runs.filter(function (r) { return r.synthetic === true; }).length },
          threshold: null,
          facts: { synthetic: true },
          evidenceRefs: [w09Ref('W09 合成轮次', { day: w09.day })],
          action: '导入真实执行且目标匹配的 W09 证据',
          reviewSuggestion: '合成轮次不计入真实通过'
        });
      }
      if (w09.runs.length === 0) {
        addFinding({
          ruleId: 'W09-NOT-EXECUTED', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'execution',
          title: '所选 UTC 日 W09 无巡检轮次记录（未运行/无数据）',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { runsOnDay: 0 },
          threshold: { requireTargetInitialRun: true },
          facts: { runsOnDay: 0 },
          evidenceRefs: [w09Ref('W09 所选日轮次', { day: w09.day })],
          action: '在目标提交上真实运行 W09 并导入对应 UTC 日日报',
          reviewSuggestion: '无巡检记录不能冒充真实通过'
        });
      }
      var w09BaselineVersion = w09.baseline && w09.baseline.version ? w09.baseline.version : null;
      var w09BaselineFixedClean = !!(w09.baseline && w09.baseline.status === 'fixed' && w10W09CleanGitVersion(w09BaselineVersion));
      var w09CmpBaseline = cmp && cmp.baseline ? cmp.baseline : null;
      var w09CmpBaselineClean = !!(w09CmpBaseline && w09CmpBaseline.source === 'git-worktree' &&
        w09CmpBaseline.gitAvailable === true && w09CmpBaseline.gitDirty === false &&
        typeof w09CmpBaseline.gitCommit === 'string' &&
        (/^[0-9a-f]{40}$/.test(w09CmpBaseline.gitCommit) || w08IsHash64(w09CmpBaseline.gitCommit)));
      var w09TargetCommitAuthorized = !!(cmp && cmp.crossCommit === true && targetStatus === 'valid' &&
        Array.isArray(cmp.runs) &&
        cmp.runs.some(function (r) {
          return r && r.gitCommit === targetCommit && r.crossCommitAuthorized === true &&
            r.source === 'git-worktree' && r.gitAvailable === true && r.gitDirty === false;
        }) &&
        cmp.runs.some(function (r) {
          return r && r.gitCommit === w09BaselineVersion.gitCommit && r.gitAvailable === true && r.gitDirty === false;
        }));
      var w09CrossAuthEffective = !!(w09BaselineFixedClean && w09CmpBaselineClean && cmp.crossCommit === true &&
        cmp.baseline.gitCommit === w09BaselineVersion.gitCommit && w09BaselineVersion.gitCommit !== targetCommit &&
        w09TargetCommitAuthorized);
      var w09FreshTargetMainRuns = [];
      if (targetStatus === 'valid' && !w09.synthetic) {
        for (var fmIdx = 0; fmIdx < w09.runs.length; fmIdx += 1) {
          var fmRun = w09.runs[fmIdx];
          if (!fmRun || fmRun.kind !== 'initial' || fmRun.isBaselineRun === true || fmRun.executed !== true || fmRun.synthetic === true) continue;
          if (!fmRun.archiveFound || !fmRun.collectionQuality || fmRun.collectionQuality.passed !== true) continue;
          if (!w10W09CleanGitVersion(fmRun.version) || fmRun.version.gitCommit !== targetCommit) continue;
          if (fmRun.day !== w09.day) continue;
          var fmMs = Date.parse(fmRun.generatedAt);
          if (!Number.isFinite(fmMs) || fmMs > cutoffMs || fmMs > evalMs + skewMs) continue;
          if (evalMs - fmMs > policy.freshness.maxW09AgeHours * 3600000) continue;
          if (!w10W09RunPrimaryCoverageOk(fmRun)) continue;
          w09FreshTargetMainRuns.push(fmRun);
        }
      }
      var w09FreshTargetMainExists = w09FreshTargetMainRuns.length > 0;
      function w10IsLegalW09ReferenceRun(refRun) {
        if (!w09BaselineFixedClean || !refRun || !w10W09CleanGitVersion(refRun.version)) return false;
        if (refRun.version.gitCommit !== w09BaselineVersion.gitCommit) return false;
        if (refRun.kind !== 'initial' || refRun.executed !== true || refRun.synthetic === true) return false;
        if (refRun.day !== w09.day) return false;
        var refMs = Date.parse(refRun.generatedAt);
        if (!Number.isFinite(refMs) || refMs > cutoffMs || refMs > evalMs + skewMs) return false;
        if (!refRun.collectionQuality || refRun.collectionQuality.passed !== true) return false;
        if (!refRun.archiveFound || !w10W09RunPrimaryCoverageOk(refRun)) return false;
        if (refRun.version.gitCommit === targetCommit) {
          return targetStatus === 'valid' && refRun.isBaselineRun === true;
        }
        return w09CrossAuthEffective && w09FreshTargetMainExists;
      }
      for (var runIdx = 0; runIdx < w09.runs.length; runIdx += 1) {
        var run = w09.runs[runIdx];
        var runSummary = {
          roundKey: run.roundKey, roundAlias: run.roundAlias, kind: run.kind,
          generatedAt: run.generatedAt, day: run.day, executed: run.executed, synthetic: run.synthetic,
          version: w10Clone(run.version), versionLabel: w10RunVersionLabel(run.version),
          quality: run.collectionQuality ? run.collectionQuality.status : null,
          qualityPassed: run.collectionQuality ? run.collectionQuality.passed === true : false,
          archiveFound: run.archiveFound === true
        };
        if (run.day !== w09.day || Date.parse(run.generatedAt) > Date.parse(w09.asOfCutoff)) {
          addFinding({
            ruleId: 'W09-TIME-MISALIGNED', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'run-time',
            title: 'W09 选中日轮次时间与日报截止时刻错位',
            rawSeverity: 'blocker', hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, runDay: run.day, generatedAt: run.generatedAt, reportDay: w09.day, asOfCutoff: w09.asOfCutoff },
            threshold: { dayMustEqual: w09.day, mustNotExceed: w09.asOfCutoff },
            facts: { roundAlias: run.roundAlias, runDay: run.day, generatedAt: run.generatedAt, reportDay: w09.day },
            evidenceRefs: [w09Ref('W09 轮次时间', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '使用所选 UTC 日的有效轮次重新生成 W09 日报',
            reviewSuggestion: '时间错位的轮次/未来轮次不能冒充所选日证据'
          });
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['time-misaligned'] });
          continue;
        }
        if (run.synthetic) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['synthetic'] });
          continue;
        }
        if (!run.executed) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['not-executed'] });
          addFinding({
            ruleId: 'W09-NOT-EXECUTED', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'execution',
            title: 'W09 证据包含未执行/离线回放轮次，不计为真实通过',
            rawSeverity: 'insufficient', hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, kind: run.kind, executed: run.executed, synthetic: run.synthetic },
            threshold: { requireExecutedReal: true },
            facts: { roundAlias: run.roundAlias, kind: run.kind, executed: run.executed },
            evidenceRefs: [w09Ref('W09 未执行轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '导入真实执行的目标轮次证据（离线回放不执行采集，不能冒充真实通过）',
            reviewSuggestion: 'unexecuted/replay 轮次不计入有效目标初始轮次'
          });
          continue;
        }
        if (run.version.source !== 'git-worktree' || !run.version.gitAvailable || !run.version.gitCommit) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['version-unverified'] });
          addFinding({
            ruleId: 'W09-VERSION-UNVERIFIED', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'version',
            title: 'W09 轮次版本未绑定可验证 Git 提交',
            rawSeverity: 'insufficient', hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, versionLabel: runSummary.versionLabel },
            threshold: { requireGitWorktree: true },
            facts: { roundAlias: run.roundAlias, source: run.version.source },
            evidenceRefs: [w09Ref('W09 轮次版本', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '使用真实 Git 工作树版本执行 W09 巡检',
            reviewSuggestion: '未知/未绑定版本不能冒充目标提交通过'
          });
          continue;
        }
        if (run.version.gitDirty !== false) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['dirty-tree'] });
          addFinding({
            ruleId: 'W09-DIRTY-TREE', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'dirty-tree',
            title: 'W09 轮次工作树脏（dirty），不能作为干净目标通过证据',
            rawSeverity: 'blocker', hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, gitCommit: run.version.gitCommit, gitDirty: run.version.gitDirty },
            threshold: { requireGitDirty: false },
            facts: { roundAlias: run.roundAlias, gitCommit: run.version.gitCommit, gitDirty: run.version.gitDirty },
            evidenceRefs: [w09Ref('W09 脏树轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '提交/清理工作树后在干净目标提交上重新运行 W09 巡检',
            reviewSuggestion: '脏树轮次不满足版本完整性，不可豁免'
          });
          continue;
        }
        var runGenMs = Date.parse(run.generatedAt);
        if (run.day > evalUtcDay || runGenMs > evalMs + skewMs) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['future-evidence'] });
          continue;
        }
        if (w10IsLegalW09ReferenceRun(run)) {
          var refReason = run.version.gitCommit === targetCommit ? 'fixed-baseline-reference' : 'authorized-cross-commit-baseline-reference';
          w09Ledger.referenceRuns.push({
            roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind,
            generatedAt: run.generatedAt, version: w10Clone(run.version),
            versionLabel: w10RunVersionLabel(run.version), reason: refReason
          });
          continue;
        }
        if (run.isBaselineRun === true && targetStatus !== 'valid') {
          w09Ledger.referenceRuns.push({
            roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind,
            generatedAt: run.generatedAt, version: w10Clone(run.version),
            versionLabel: w10RunVersionLabel(run.version), reason: 'fixed-baseline-reference-unverified-target'
          });
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['baseline-reference'] });
          continue;
        }
        if (targetStatus === 'valid' && run.version.gitCommit !== targetCommit) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['target-mismatch'] });
          addFinding({
            ruleId: 'W09-TARGET-MISMATCH', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'target-mismatch',
            title: 'W09 轮次提交与显式目标完整 SHA 不匹配',
            rawSeverity: 'blocker', hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, runCommit: run.version.gitCommit, targetCommit: targetCommit },
            threshold: { requireExactCommit: targetCommit },
            facts: { roundAlias: run.roundAlias, runCommit: run.version.gitCommit, targetCommit: targetCommit },
            evidenceRefs: [w09Ref('W09 错误提交轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '在显式目标完整提交上重新运行 W09 巡检并导入对应日报',
            reviewSuggestion: '错 SHA 轮次不得冒充目标通过'
          });
          continue;
        }
        if (run.kind === 'retest') {
          w09Ledger.retestRuns.push(runSummary);
          continue;
        }
        if (run.kind !== 'initial') {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['non-initial'] });
          continue;
        }
        targetInitialRunsAll.push(runSummary);
        if (!run.collectionQuality || run.collectionQuality.passed !== true) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['collection-quality'] });
          addFinding({
            ruleId: 'W09-COLLECTION-QUALITY', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'collection-quality',
            title: 'W09 目标初始轮次采集质量未通过',
            rawSeverity: run.collectionQuality && run.collectionQuality.status === 'failed' ? 'blocker' : 'insufficient',
            hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, collectionStatus: run.collectionQuality ? run.collectionQuality.status : null, passed: false },
            threshold: { requireCollectionPassed: true },
            facts: { roundAlias: run.roundAlias, collectionStatus: run.collectionQuality ? run.collectionQuality.status : null, issues: run.collectionQuality ? run.collectionQuality.issues.slice() : [] },
            evidenceRefs: [w09Ref('W09 采集质量失败轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '修复采集失败/不完整后在干净目标提交上重跑 W09 目标轮次',
            reviewSuggestion: '采集质量未通过的目标轮次不算有效通过'
          });
          continue;
        }
        if (!run.archiveFound) {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['archive-missing'] });
          addFinding({
            ruleId: 'W09-HISTORY-UNRESTORABLE', category: 'w09', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'run-archive',
            title: 'W09 目标初始轮次缺少可核验的脱敏档案行数据',
            rawSeverity: 'insufficient', hardRule: true, waivable: false,
            observed: { roundAlias: run.roundAlias, archiveFound: false },
            threshold: { requireArchiveFound: true },
            facts: { roundAlias: run.roundAlias },
            evidenceRefs: [w09Ref('W09 缺失档案轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
            action: '保留完整脱敏档案后重新生成日报再评估',
            reviewSuggestion: '无档案行数据无法核验覆盖与预算指标，不视为通过'
          });
          continue;
        }
        var lineCoverageOk = true;
        for (var lineIdx = 0; lineIdx < W10_PRIMARY_LINES.length; lineIdx += 1) {
          var primaryLine = W10_PRIMARY_LINES[lineIdx];
          var lineSnap = null;
          for (var lsi = 0; lsi < run.lines.length; lsi += 1) {
            if (run.lines[lsi].line === primaryLine) { lineSnap = run.lines[lsi]; break; }
          }
          if (!lineSnap) {
            lineCoverageOk = false;
            addFinding({
              ruleId: 'W09-COVERAGE-GAP', category: 'w09', line: primaryLine, scope: 'w09-line',
              targetAlias: null, testAlias: null, objectAlias: 'line:' + primaryLine,
              title: primaryLine + ' 线缺少 W09 目标轮次覆盖',
              rawSeverity: 'insufficient', hardRule: true, waivable: false,
              observed: { roundAlias: run.roundAlias, line: primaryLine, reason: 'line-missing' },
              threshold: { requireLineStatus: 'passed' },
              facts: { roundAlias: run.roundAlias, line: primaryLine, reason: 'line-missing' },
              evidenceRefs: [w09Ref('W09 缺线轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
              action: '补齐 ' + primaryLine + ' 线真实采集并重跑目标轮次（不可豁免）',
              reviewSuggestion: '未覆盖线不能冒充通过'
            });
            continue;
          }
          var lineTargetAlias = lineSnap.targetAlias || null;
          if (lineSnap.sourceType === 'synthetic' || lineSnap.sourceType === 'unavailable' || lineSnap.status !== 'passed') {
            lineCoverageOk = false;
            addFinding({
              ruleId: 'W09-COVERAGE-GAP', category: 'w09', line: primaryLine, scope: 'w09-line',
              targetAlias: lineTargetAlias, testAlias: null, objectAlias: 'line:' + primaryLine,
              title: primaryLine + ' 线目标轮次未完整通过',
              rawSeverity: 'insufficient', hardRule: true, waivable: false,
              observed: { roundAlias: run.roundAlias, line: primaryLine, lineStatus: lineSnap.status, sourceType: lineSnap.sourceType },
              threshold: { requireLineStatus: 'passed', requireSourceType: 'redacted-local' },
              facts: { roundAlias: run.roundAlias, line: primaryLine, lineStatus: lineSnap.status, sourceType: lineSnap.sourceType },
              evidenceRefs: [w09Ref('W09 未通过线轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
              action: '补齐并修复 ' + primaryLine + ' 线真实采集后重跑目标轮次（不可豁免）',
              reviewSuggestion: '线未通过/不可用/合成均不算有效覆盖'
            });
            continue;
          }
          if (!lineSnap.tests || lineSnap.tests.length === 0) {
            lineCoverageOk = false;
            addFinding({
              ruleId: 'W09-COVERAGE-GAP', category: 'w09', line: primaryLine, scope: 'w09-line',
              targetAlias: lineTargetAlias, testAlias: null, objectAlias: 'tests:' + primaryLine,
              title: primaryLine + ' 线目标轮次没有测试结果',
              rawSeverity: 'insufficient', hardRule: true, waivable: false,
              observed: { roundAlias: run.roundAlias, line: primaryLine, testCount: 0 },
              threshold: { minimumTests: 1 },
              facts: { roundAlias: run.roundAlias, line: primaryLine, testCount: 0 },
              evidenceRefs: [w09Ref('W09 无测试轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
              action: '补齐 ' + primaryLine + ' 线测试真实采集并重跑目标轮次（不可豁免）',
              reviewSuggestion: '空测试结果不视为覆盖通过'
            });
            continue;
          }
          for (var testIdx = 0; testIdx < lineSnap.tests.length; testIdx += 1) {
            var testSnap = lineSnap.tests[testIdx];
            if (testSnap.status !== 'passed') {
              lineCoverageOk = false;
              addFinding({
                ruleId: 'W09-COVERAGE-GAP', category: 'w09', line: primaryLine, scope: 'w09-test',
                targetAlias: lineTargetAlias, testAlias: testSnap.testAlias || null, objectAlias: testSnap.testAlias || ('test:' + primaryLine),
                title: primaryLine + ' 线测试未通过/未完整执行',
                rawSeverity: 'insufficient', hardRule: true, waivable: false,
                observed: { roundAlias: run.roundAlias, line: primaryLine, testAlias: testSnap.testAlias, testStatus: testSnap.status },
                threshold: { requireTestStatus: 'passed' },
                facts: { roundAlias: run.roundAlias, line: primaryLine, testAlias: testSnap.testAlias, testStatus: testSnap.status },
                evidenceRefs: [w09Ref('W09 未通过测试轮次', { roundAlias: run.roundAlias, roundKey: run.roundKey, day: w09.day })],
                action: '修复并补齐该测试真实采集后重跑目标轮次（不可豁免）',
                reviewSuggestion: '跳过/缺失/失败测试均不得冒充真实通过'
              });
            }
          }
        }
        if (lineCoverageOk) {
          validTargetInitialRuns.push(runSummary);
          w09Ledger.validTargetInitialRuns.push(runSummary);
        } else {
          w09Ledger.invalidRuns.push({ roundAlias: run.roundAlias, roundKey: run.roundKey, kind: run.kind, reasonCodes: ['coverage-incomplete'] });
        }
      }
      w09Ledger.targetInitialRuns = targetInitialRunsAll;
      if (!w09.synthetic && targetInitialRunsAll.length === 0 && w09.runs.length > 0) {
        addFinding({
          ruleId: 'W09-TARGET-RUN', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'target-run',
          title: '缺少完整有效的真实目标初始轮次（复验/回放/演示不能替代）',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { runsOnDay: w09.runs.length, retestRuns: w09Ledger.retestRuns.length, invalidRuns: w09Ledger.invalidRuns.length },
          threshold: { requireValidTargetInitialRun: true },
          facts: { targetInitialRuns: 0, retestRuns: w09Ledger.retestRuns.length },
          evidenceRefs: [w09Ref('W09 目标轮次', { day: w09.day })],
          action: '在目标干净提交上运行真实初始巡检轮次（复验仅作为异常后复采，不替代初始目标轮次）',
          reviewSuggestion: '有效目标初始轮次、复验与历史基线须分清'
        });
      }
      if (!w09.synthetic && validTargetInitialRuns.length === 0 && targetInitialRunsAll.length > 0) {
        addFinding({
          ruleId: 'W09-TARGET-RUN', category: 'w09', line: 'ALL', scope: 'w09-evidence',
          targetAlias: null, testAlias: null, objectAlias: 'target-run',
          title: '目标初始轮次存在，但无完整有效通过轮次',
          rawSeverity: 'insufficient', hardRule: true, waivable: false,
          observed: { targetInitialRuns: targetInitialRunsAll.length, validTargetInitialRuns: 0 },
          threshold: { requireValidTargetInitialRun: true },
          facts: { targetInitialRuns: targetInitialRunsAll.length, validTargetInitialRuns: 0 },
          evidenceRefs: [w09Ref('W09 目标轮次', { day: w09.day })],
          action: '修复覆盖/采集质量问题后重跑目标初始轮次',
          reviewSuggestion: '存在目标初始轮次但覆盖/采集不完整时不能算有效通过'
        });
      }

      // W09 freshness: latest real valid target main initial run execution time (cutoff only slices day)
      if (validTargetInitialRuns.length > 0) {
        var latestFreshnessRun = validTargetInitialRuns[0];
        var latestFreshnessMs = Date.parse(latestFreshnessRun.generatedAt);
        for (var frIdx = 1; frIdx < validTargetInitialRuns.length; frIdx += 1) {
          var frMs = Date.parse(validTargetInitialRuns[frIdx].generatedAt);
          if (frMs > latestFreshnessMs) { latestFreshnessMs = frMs; latestFreshnessRun = validTargetInitialRuns[frIdx]; }
        }
        var freshnessRawAgeMs = evalMs - latestFreshnessMs;
        var freshnessAgeMs = Math.max(0, freshnessRawAgeMs);
        var freshnessAgeHours = w10RoundHours(freshnessAgeMs / 3600000);
        var freshnessStale = freshnessRawAgeMs > policy.freshness.maxW09AgeHours * 3600000;
        w09Ledger.freshnessBasis = 'latest-valid-target-main-initial-run';
        w09Ledger.freshnessAt = new Date(latestFreshnessMs).toISOString();
        w09Ledger.freshnessAgeHours = freshnessAgeHours;
        w09Ledger.freshnessAgeMs = freshnessAgeMs;
        w09Ledger.freshnessStale = freshnessStale;
        if (freshnessStale) {
          addFinding({
            ruleId: 'W09-STALE-EVIDENCE', category: 'freshness', line: 'ALL', scope: 'w09-evidence',
            targetAlias: null, testAlias: null, objectAlias: 'time',
            title: 'W09 目标主巡检证据已过期（按实际执行时间超过策略时效）',
            rawSeverity: mode === 'merge' ? 'blocker' : 'warning', hardRule: true, waivable: false,
            observed: { freshnessAt: w09Ledger.freshnessAt, ageHours: freshnessAgeHours, ageMs: freshnessAgeMs, asOfCutoff: w09.asOfCutoff, roundAlias: latestFreshnessRun.roundAlias },
            threshold: { maxAgeHours: policy.freshness.maxW09AgeHours, maxAgeMs: policy.freshness.maxW09AgeHours * 3600000, freshnessBasis: 'latest-valid-target-main-initial-run' },
            facts: {
              freshnessAt: w09Ledger.freshnessAt, ageHours: freshnessAgeHours, ageMs: freshnessAgeMs, asOfCutoff: w09.asOfCutoff,
              maxAgeHours: policy.freshness.maxW09AgeHours, freshnessBasis: 'latest-valid-target-main-initial-run',
              targetRunAlias: latestFreshnessRun.roundAlias, targetRunKey: latestFreshnessRun.roundKey || null,
              targetRunGeneratedAt: latestFreshnessRun.generatedAt
            },
            evidenceRefs: [w09Ref('W09 目标主巡检时间', { roundAlias: latestFreshnessRun.roundAlias, roundKey: latestFreshnessRun.roundKey, day: w09.day })],
            action: '在目标提交上重新真实执行 W09 目标主巡检并导入所选 UTC 日日报后评估（基线/复验/回放/错版本/未来不能刷新新鲜度）',
            reviewSuggestion: '新鲜度按最新有效目标主巡检实际执行时间计算，截止线仅用于所选日切片，不用日末 cutoff 或同日负年龄'
          });
        }
      } else {
        w09Ledger.freshnessBasis = 'unavailable';
      }

      // alerts handling
      var alertCounts = w09Ledger.alertCounts;
      for (var alertIdx = 0; alertIdx < w09.alerts.length; alertIdx += 1) {
        var alert = w09.alerts[alertIdx];
        alertCounts.total += 1;
        if (alert.status === 'recovered') alertCounts.recovered += 1; else alertCounts.active += 1;
        if (alert.status === 'pending') alertCounts.pending += 1;
        else if (alert.status === 'persistent') alertCounts.persistent += 1;
        else if (alert.status === 'recurrence') alertCounts.recurrence += 1;
        else if (alert.status === 'coverage_missing') alertCounts.coverageMissing += 1;
        if (alert.type === 'failure') alertCounts.failure += 1;
        else if (alert.type === 'slowdown') alertCounts.slowdown += 1;
        else if (alert.type === 'coverage_missing') alertCounts.coverage_missing += 1;
        else if (alert.type === 'compatibility') alertCounts.compatibility += 1;
        var alertObjectAlias = alert.testAlias || alert.targetAlias || alert.alertId;
        var alertRefs = alert.evidenceRefs.length ? alert.evidenceRefs.map(function (ref) {
          return w09Ref('W09 告警 ' + alert.alertId + ' / ' + (ref.roundAlias || '已裁剪轮次') + ' / ' + (ref.role || '证据'), {
            roundAlias: ref.roundAlias, roundKey: ref.roundKey, alertId: alert.alertId, day: ref.day
          });
        }) : [w09Ref('W09 告警 ' + alert.alertId, { alertId: alert.alertId, day: alert.lastSeenDay, roundKey: alert.recoveredRunKey || null })];
        var recoveryEvidenceValid = w09.historyRestorable === true && alert.asOfRestorable === true && alert.status === 'recovered' && !!alert.recoveredAt;
        var alertHandling = 'info';
        if (alert.type === 'failure') {
          if (alert.status !== 'recovered') {
            alertHandling = 'blocked-failure';
            addFinding({
              ruleId: 'W09-REAL-FAILURE', category: 'w09', line: alert.line, scope: 'w09-alert',
              targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias,
              title: 'W09 真实测试失败（' + alert.status + '）',
              rawSeverity: 'blocker', hardRule: true, waivable: false,
              observed: {
                alertStatus: alert.status, classification: alert.classification, targetAlias: alert.targetAlias, testAlias: alert.testAlias,
                occurrences: alert.occurrences, confirmationCount: alert.confirmationCount,
                durationMs: alert.initialJudgement.durationMs, baselineMedianMs: alert.initialJudgement.baselineMedianMs
              },
              threshold: null,
              facts: {
                alertId: alert.alertId, alertType: 'failure', alertStatus: alert.status, classification: alert.classification,
                recurrenceCount: alert.recurrenceCount, retestTotal: alert.retestSummary.total,
                retestStillAnomalous: alert.retestSummary.stillAnomalous, retestNotReproduced: alert.retestSummary.notReproduced,
                blockedByGap: alert.blockedByGap, lastGapReason: alert.lastGapReason, currentState: alert.currentState
              },
              evidenceRefs: alertRefs,
              action: '定位并修复真实测试失败后，在干净目标提交上重跑 W09 目标初始轮次（真实测试失败不可豁免）',
              reviewSuggestion: '复验通过不抹除初判；必须重新执行真实目标轮次并确认告警恢复，且不能以小型套件替代全项目检查'
            });
          } else {
            alertHandling = 'recovered-info';
            if (recoveryEvidenceValid) {
              addEvidenceCheck({ ruleId: 'W09-REAL-FAILURE', line: alert.line, scope: 'w09-alert', targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias, status: 'passed', evidenceRefs: alertRefs, observedAt: alert.recoveredAt || null, note: 'W09 告警已恢复且所选日快照可还原' });
            }
          }
        } else if (alert.type === 'slowdown') {
          if (alert.status !== 'recovered') {
            var slowPending = alert.status === 'pending';
            alertHandling = slowPending ? 'warning-slowdown-pending' : 'blocked-slowdown-confirmed';
            addFinding({
              ruleId: 'W09-SLOWDOWN', category: 'w09', line: alert.line, scope: 'w09-alert',
              targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias,
              title: slowPending ? 'W09 性能变慢待确认（未确认回归）' : (alert.status === 'recurrence' ? 'W09 确认性能回归（复发）' : 'W09 确认性能回归（持续）'),
              rawSeverity: slowPending ? 'warning' : 'blocker', hardRule: false, waivable: true,
              observed: {
                alertStatus: alert.status, classification: alert.classification,
                durationMs: alert.initialJudgement.durationMs, baselineMedianMs: alert.initialJudgement.baselineMedianMs,
                baselineSamples: alert.initialJudgement.baselineSamples, confirmationCount: alert.confirmationCount, occurrences: alert.occurrences
              },
              threshold: {
                kind: 'w09-slowdown', baselineMedianMs: alert.initialJudgement.baselineMedianMs,
                relativePct: alert.initialJudgement.thresholdPct === null ? W09_RULES.slowdownPct : alert.initialJudgement.thresholdPct,
                absoluteMs: alert.initialJudgement.thresholdAbsMs === null ? W09_RULES.slowdownAbsMs : alert.initialJudgement.thresholdAbsMs
              },
              facts: {
                alertId: alert.alertId, alertType: 'slowdown', alertStatus: alert.status, classification: alert.classification,
                recurrenceCount: alert.recurrenceCount, retestTotal: alert.retestSummary.total,
                retestStillAnomalous: alert.retestSummary.stillAnomalous, retestNotReproduced: alert.retestSummary.notReproduced,
                targetAlias: alert.targetAlias, testAlias: alert.testAlias
              },
              evidenceRefs: alertRefs,
              action: slowPending
                ? '安排独立复验/后续真实巡检确认是否持续；未确认前不视为确认回归'
                : '修复性能回归并重跑目标轮次；仅在策略允许时可由精确对象限时豁免（豁免非修复、不改变原始事实）',
              reviewSuggestion: slowPending
                ? '单次性能抖动先观察/复验，不直接确认回归；复验通过不抹除初判'
                : '复核耗时与基线中位数；若为已知问题需在豁免范围/版本/有效期内精确声明并到期提醒，到期后重新评估'
            });
          } else {
            alertHandling = 'recovered-info';
            if (recoveryEvidenceValid) {
              addEvidenceCheck({ ruleId: 'W09-SLOWDOWN', line: alert.line, scope: 'w09-alert', targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias, status: 'passed', evidenceRefs: alertRefs, observedAt: alert.recoveredAt || null, note: 'W09 性能告警已恢复且所选日快照可还原' });
            }
          }
        } else if (alert.type === 'coverage_missing') {
          if (alert.status !== 'recovered') {
            alertHandling = 'gap-coverage';
            addFinding({
              ruleId: 'W09-COVERAGE-GAP', category: 'w09', line: alert.line, scope: 'w09-alert',
              targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias,
              title: 'W09 覆盖/数据缺失（' + (alert.testAlias ? '测试' : '线别') + '）',
              rawSeverity: 'insufficient', hardRule: true, waivable: false,
              observed: { alertStatus: alert.status, classification: alert.classification, currentState: alert.currentState, targetAlias: alert.targetAlias, testAlias: alert.testAlias },
              threshold: { requireCompleteCoverage: true },
              facts: { alertId: alert.alertId, alertType: 'coverage_missing', alertStatus: alert.status, blockedByGap: alert.blockedByGap, lastGapReason: alert.lastGapReason },
              evidenceRefs: alertRefs,
              action: '补齐对应线/测试的真实采集并重跑目标轮次（缺测/覆盖缺口不可豁免）',
              reviewSuggestion: '缺测/跳过/未覆盖不能冒充通过，也不能算作修复'
            });
          } else {
            alertHandling = 'recovered-info';
            if (recoveryEvidenceValid) {
              addEvidenceCheck({ ruleId: 'W09-COVERAGE-GAP', line: alert.line, scope: 'w09-alert', targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias, status: 'passed', evidenceRefs: alertRefs, observedAt: alert.recoveredAt || null, note: 'W09 覆盖告警已恢复且所选日快照可还原' });
            }
          }
        } else if (alert.type === 'compatibility') {
          if (alert.status !== 'recovered') {
            alertHandling = 'blocked-compatibility';
            addFinding({
              ruleId: 'W09-COMPATIBILITY', category: 'w09', line: alert.line, scope: 'w09-alert',
              targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias,
              title: 'W09 兼容性告警待复核（' + alert.status + '）',
              rawSeverity: 'blocker', hardRule: true, waivable: false,
              observed: { alertStatus: alert.status, classification: alert.classification, currentState: alert.currentState },
              threshold: { requireCompatible: true },
              facts: { alertId: alert.alertId, alertType: 'compatibility', alertStatus: alert.status, blockedByGap: alert.blockedByGap, lastGapReason: alert.lastGapReason },
              evidenceRefs: alertRefs,
              action: '核对目标/适配器/配置/资源口径与基线兼容性，必要时显式授权跨干净提交或重新建立基线后重跑（不可豁免）',
              reviewSuggestion: '版本/口径不兼容期间不做恢复/性能结论，也不得冒充真实通过'
            });
          } else {
            alertHandling = 'recovered-info';
            if (recoveryEvidenceValid) {
              addEvidenceCheck({ ruleId: 'W09-COMPATIBILITY', line: alert.line, scope: 'w09-alert', targetAlias: alert.targetAlias, testAlias: alert.testAlias, objectAlias: alertObjectAlias, status: 'passed', evidenceRefs: alertRefs, observedAt: alert.recoveredAt || null, note: 'W09 兼容性告警已恢复且所选日快照可还原' });
            }
          }
        }
        w09Ledger.alertLedger.push({
          alertId: alert.alertId, type: alert.type, line: alert.line,
          targetAlias: alert.targetAlias, testAlias: alert.testAlias,
          status: alert.status, classification: alert.classification,
          handling: alertHandling, asOfRestorable: alert.asOfRestorable,
          retestTotal: alert.retestSummary.total,
          evidenceRefs: alertRefs.slice(0, 4)
        });
        for (var rtIdx = 0; rtIdx < alert.retests.length; rtIdx += 1) {
          var rt = alert.retests[rtIdx];
          w09Ledger.retests.push({
            alertId: alert.alertId, type: alert.type, line: alert.line,
            targetAlias: alert.targetAlias, testAlias: alert.testAlias,
            roundKey: rt.roundKey, parentRoundKey: rt.parentRoundKey,
            day: rt.day, at: rt.at, execution: rt.execution, executed: rt.executed, synthetic: rt.synthetic,
            outcome: rt.outcome, state: rt.state, durationMs: rt.durationMs, baselineMedianMs: rt.baselineMedianMs
          });
        }
      }
      w09Ledger.retests.sort(function (a, b) {
        if (a.at !== b.at) return a.at < b.at ? -1 : 1;
        if (a.alertId !== b.alertId) return a.alertId < b.alertId ? -1 : 1;
        return 0;
      });
      w09Ledger.metrics.validTargetInitialRunCount = validTargetInitialRuns.length;
    }

    // W09 target/health validity used by scoring and line risk
    var w09IntegrationRules = ['W09-SYNTHETIC-DEMO', 'W09-NOT-EXECUTED', 'W09-TARGET-MISMATCH', 'W09-DIRTY-TREE', 'W09-VERSION-UNVERIFIED',
      'W09-FUTURE-EVIDENCE', 'W09-STALE-EVIDENCE', 'W09-TIME-MISALIGNED', 'W09-TARGET-RUN', 'W09-COLLECTION-QUALITY',
      'W09-HISTORY-UNRESTORABLE', 'W09-COVERAGE-GAP', 'W09-BASELINE', 'W09-BASELINE-VERSION', 'W09-BASELINE-INSUFFICIENT',
      'W09-COMPATIBILITY', 'W09-COLLECTION-GAP'];
    w09TargetValid = !!w09 && targetStatus === 'valid' && validTargetInitialRuns.length > 0 &&
      !findings.some(function (f) { return f.category === 'w09' && w09IntegrationRules.indexOf(f.ruleId) !== -1; });
    var w09HealthRules = ['W09-REAL-FAILURE', 'W09-SLOWDOWN', 'W09-COVERAGE-GAP', 'W09-COMPATIBILITY'];
    w09Healthy = w09TargetValid && !findings.some(function (f) { return f.category === 'w09' && w09HealthRules.indexOf(f.ruleId) !== -1; });

    // 4) Performance/resource budgets (actual comparable metrics; gaps not zero-filled)
    function addMetricGap(budget, line, targetAlias, testAlias, reason, extraFacts, evidenceRunAliases) {
      var metricInfo = W10_BUDGET_METRICS[budget.metric];
      var objectAlias = 'metric:' + budget.budgetId + ':' + line + ':' + (testAlias || targetAlias || 'none');
      var facts = {
        budgetId: budget.budgetId, metric: budget.metric, unit: budget.unit, scope: budget.scope,
        line: line, targetAlias: targetAlias || null, testAlias: testAlias || null, reason: reason
      };
      if (extraFacts) Object.keys(extraFacts).forEach(function (k) { facts[k] = extraFacts[k]; });
      var refs = [];
      if (Array.isArray(evidenceRunAliases) && evidenceRunAliases.length) {
        evidenceRunAliases.forEach(function (rr) {
          refs.push(w09Ref('W09 指标缺口 ' + (rr.roundAlias || ''), { roundAlias: rr.roundAlias, roundKey: rr.roundKey, day: w09 ? w09.day : null }));
        });
      } else if (w09) refs.push(w09Ref('W09 指标缺口', { day: w09.day }));
      addFinding({
        ruleId: 'W10-METRIC-GAP', category: 'budget', line: line, scope: budget.scope,
        targetAlias: targetAlias || null, testAlias: testAlias || null, objectAlias: objectAlias,
        title: metricInfo.label + '预算缺少可比指标（' + reason + '）',
        rawSeverity: 'insufficient', hardRule: true, waivable: false,
        observed: null,
        threshold: { budgetId: budget.budgetId, operator: 'lte', value: budget.threshold, unit: budget.unit },
        facts: facts,
        evidenceRefs: refs,
        action: '提供单位/范围兼容的实际指标证据；缺失、无效或口径不兼容标记缺口，不补零、不计通过分，也不可豁免',
        reviewSuggestion: '核对 W09 目标初始轮次的测试耗时/行级 resource 单位（MB/pct/ms）、CPU 口径与资源范围一致性后重跑'
      });
    }
    var budgetEvaluationAvailable = validTargetInitialRuns.length > 0;
    for (var bIdx = 0; bIdx < policy.budgets.length; bIdx += 1) {
      var budget = policy.budgets[bIdx];
      var budgetLines = budget.line === 'ALL' ? W10_PRIMARY_LINES.slice() : [budget.line];
      var stat = budgetStats[budget.budgetId];
      if (!budgetEvaluationAvailable) {
        addMetricGap(budget, budget.line, null, null, 'no-valid-target-initial-run', { validTargetInitialRuns: 0 }, null);
        continue;
      }
      for (var blIdx = 0; blIdx < budgetLines.length; blIdx += 1) {
        var bLine = budgetLines[blIdx];
        if (budget.metric === 'test-duration-ms') {
          var testObs = [];
          var testLineFound = false;
          var testGapAdded = false;
          for (var trIdx = 0; trIdx < validTargetInitialRuns.length; trIdx += 1) {
            var tRun = validTargetInitialRuns[trIdx];
            var fullRun = null;
            for (var fr = 0; fr < w09.runs.length; fr += 1) {
              if (w09.runs[fr].roundKey === tRun.roundKey) { fullRun = w09.runs[fr]; break; }
            }
            if (!fullRun) continue;
            var tLine = null;
            for (var tl = 0; tl < fullRun.lines.length; tl += 1) {
              if (fullRun.lines[tl].line === bLine) { tLine = fullRun.lines[tl]; break; }
            }
            if (!tLine) continue;
            testLineFound = true;
            var tLineAlias = tLine.targetAlias || null;
            if (!Array.isArray(tLine.tests) || tLine.tests.length === 0) {
              if (!testGapAdded) {
                addMetricGap(budget, bLine, tLineAlias, null, 'no-test-observations', { roundAlias: tRun.roundAlias }, [tRun]);
                testGapAdded = true;
              }
              continue;
            }
            for (var ttIdx = 0; ttIdx < tLine.tests.length; ttIdx += 1) {
              var obsTest = tLine.tests[ttIdx];
              if (typeof obsTest.durationMs !== 'number' || !Number.isFinite(obsTest.durationMs) || obsTest.durationMs < 0) {
                addMetricGap(budget, bLine, tLineAlias, obsTest.testAlias || null, 'invalid-test-duration', { roundAlias: tRun.roundAlias, observedValue: obsTest.durationMs }, [tRun]);
                testGapAdded = true;
                continue;
              }
              testObs.push({ line: bLine, targetAlias: tLineAlias, testAlias: obsTest.testAlias || null, value: obsTest.durationMs, runAlias: tRun.roundAlias, roundKey: tRun.roundKey });
              stat.observations += 1;
              w09Ledger.metrics.testObservationCount += 1;
            }
          }
          if (!testLineFound) {
            addMetricGap(budget, bLine, null, null, 'line-missing-in-target-runs', { validTargetInitialRuns: validTargetInitialRuns.length }, null);
            continue;
          }
          if (testObs.length === 0) {
            if (!testGapAdded) addMetricGap(budget, bLine, null, null, 'no-test-observations', {}, null);
            continue;
          }
          var testGroups = Object.create(null);
          testObs.forEach(function (obs) {
            var key = (obs.targetAlias || '') + '|' + (obs.testAlias || '');
            if (!testGroups[key]) testGroups[key] = { targetAlias: obs.targetAlias, testAlias: obs.testAlias, values: [], runAliases: [], runKeys: [] };
            testGroups[key].values.push(obs.value);
            if (testGroups[key].runAliases.indexOf(obs.runAlias) === -1) testGroups[key].runAliases.push(obs.runAlias);
            testGroups[key].runKeys.push(obs.roundKey);
          });
          var testGroupKeys = Object.keys(testGroups).sort();
          for (var tgIdx = 0; tgIdx < testGroupKeys.length; tgIdx += 1) {
            var tg = testGroups[testGroupKeys[tgIdx]];
            var maxVal = Math.max.apply(null, tg.values);
            var minVal = Math.min.apply(null, tg.values);
            var worstRunAlias = tg.runAliases[0] || null;
            var testRefs = tg.runAliases.map(function (ra, idx) {
              return w09Ref('W09 测试耗时 ' + ra, { roundAlias: ra, roundKey: tg.runKeys[idx] || null, day: w09.day });
            });
            if (maxVal > budget.threshold) {
              addFinding({
                ruleId: budget.budgetId, category: 'budget', line: bLine, scope: budget.scope,
                targetAlias: tg.targetAlias, testAlias: tg.testAlias, objectAlias: tg.testAlias || tg.targetAlias || ('line:' + bLine),
                title: W10_BUDGET_METRICS[budget.metric].label + '超过预算' + (tg.testAlias ? '（' + tg.testAlias + '）' : ''),
                rawSeverity: budget.severity, hardRule: false, waivable: true,
                observed: { metric: budget.metric, unit: budget.unit, scope: budget.scope, value: maxVal, min: minVal, runCount: tg.runAliases.length, targetAlias: tg.targetAlias, testAlias: tg.testAlias, runAliases: tg.runAliases.slice() },
                threshold: { budgetId: budget.budgetId, operator: 'lte', value: budget.threshold, unit: budget.unit },
                facts: { budgetId: budget.budgetId, metric: budget.metric, unit: budget.unit, scope: budget.scope, line: bLine, targetAlias: tg.targetAlias, testAlias: tg.testAlias, worstRunAlias: worstRunAlias, runCount: tg.runAliases.length },
                evidenceRefs: testRefs,
                action: '优化耗时至阈值内（≤' + budget.threshold + ' ' + budget.unit + '）并重跑目标轮次；若属已知问题可在策略允许范围内为精确对象/版本/有效期申请限时豁免（豁免非修复）',
                reviewSuggestion: '在相同测试/目标/单位口径下复测并确认耗时回到阈值内；不要用平均值或缺失值抵消超标'
              });
            } else {
              stat.checksPassed += 1;
              addEvidenceCheck({ ruleId: budget.budgetId, line: bLine, scope: budget.scope, targetAlias: tg.targetAlias, testAlias: tg.testAlias, objectAlias: tg.testAlias || tg.targetAlias || ('line:' + bLine), status: 'passed', evidenceRefs: testRefs, note: '测试耗时在预算阈值内' });
            }
          }
        } else {
          var valueField = budget.metric === 'cpu-avg-pct' ? 'cpuAvgPct' : (budget.metric === 'memory-peak-mb' ? 'memoryPeakMB' : 'cpuTimeMs');
          var resObs = [];
          var resLineFound = false;
          var resGapAdded = false;
          for (var rrIdx = 0; rrIdx < validTargetInitialRuns.length; rrIdx += 1) {
            var rRun = validTargetInitialRuns[rrIdx];
            var rFullRun = null;
            for (var rfr = 0; rfr < w09.runs.length; rfr += 1) {
              if (w09.runs[rfr].roundKey === rRun.roundKey) { rFullRun = w09.runs[rfr]; break; }
            }
            if (!rFullRun) continue;
            var rLine = null;
            for (var rl = 0; rl < rFullRun.lines.length; rl += 1) {
              if (rFullRun.lines[rl].line === bLine) { rLine = rFullRun.lines[rl]; break; }
            }
            if (!rLine) continue;
            resLineFound = true;
            var rLineAlias = rLine.targetAlias || null;
            var res = rLine.resource;
            if (!res || res.available !== true || !res.summary) {
              addMetricGap(budget, bLine, rLineAlias, null, 'resource-unavailable', { roundAlias: rRun.roundAlias }, [rRun]);
              resGapAdded = true;
              continue;
            }
            if (budget.metric === 'memory-peak-mb') {
              if (res.rssUnit !== 'MB') {
                addMetricGap(budget, bLine, rLineAlias, null, 'unit-mismatch', { roundAlias: rRun.roundAlias, expectedUnit: 'MB', observedUnit: res.rssUnit }, [rRun]);
                resGapAdded = true;
                continue;
              }
            } else {
              if (res.cpuBasis !== 'logical-cpu-capacity-share') {
                addMetricGap(budget, bLine, rLineAlias, null, 'cpu-basis-mismatch', { roundAlias: rRun.roundAlias, expectedCpuBasis: 'logical-cpu-capacity-share', observedCpuBasis: res.cpuBasis }, [rRun]);
                resGapAdded = true;
                continue;
              }
              if (typeof res.logicalCpus !== 'number' || !Number.isFinite(res.logicalCpus) || res.logicalCpus <= 0) {
                addMetricGap(budget, bLine, rLineAlias, null, 'logical-cpus-invalid', { roundAlias: rRun.roundAlias, logicalCpus: res.logicalCpus }, [rRun]);
                resGapAdded = true;
                continue;
              }
            }
            if (typeof res.scope !== 'string' || res.scope.length === 0) {
              addMetricGap(budget, bLine, rLineAlias, null, 'scope-missing', { roundAlias: rRun.roundAlias }, [rRun]);
              resGapAdded = true;
              continue;
            }
            var val = res.summary[valueField];
            if (typeof val !== 'number' || !Number.isFinite(val) || val < 0) {
              addMetricGap(budget, bLine, rLineAlias, null, 'invalid-value', { roundAlias: rRun.roundAlias, observedValue: val }, [rRun]);
              resGapAdded = true;
              continue;
            }
            resObs.push({
              line: bLine, targetAlias: rLineAlias, value: val, resourceScope: res.scope,
              rssUnit: res.rssUnit, cpuBasis: res.cpuBasis, logicalCpus: res.logicalCpus,
              runAlias: rRun.roundAlias, roundKey: rRun.roundKey
            });
            stat.observations += 1;
            w09Ledger.metrics.resourceObservationCount += 1;
          }
          if (!resLineFound) {
            addMetricGap(budget, bLine, null, null, 'line-missing-in-target-runs', { validTargetInitialRuns: validTargetInitialRuns.length }, null);
            continue;
          }
          if (resObs.length === 0) {
            if (!resGapAdded) addMetricGap(budget, bLine, null, null, 'resource-unavailable', {}, null);
            continue;
          }
          var resGroups = Object.create(null);
          resObs.forEach(function (obs) {
            var key = obs.targetAlias || 'line:' + obs.line;
            if (!resGroups[key]) resGroups[key] = { targetAlias: obs.targetAlias, values: [], scopes: [], runAliases: [], runKeys: [], logicalCpus: [], rssUnit: obs.rssUnit, cpuBasis: obs.cpuBasis, line: obs.line };
            resGroups[key].values.push(obs.value);
            if (resGroups[key].scopes.indexOf(obs.resourceScope) === -1) resGroups[key].scopes.push(obs.resourceScope);
            if (resGroups[key].runAliases.indexOf(obs.runAlias) === -1) resGroups[key].runAliases.push(obs.runAlias);
            resGroups[key].runKeys.push(obs.roundKey);
            resGroups[key].logicalCpus.push(obs.logicalCpus);
          });
          var resGroupKeys = Object.keys(resGroups).sort();
          for (var rgIdx = 0; rgIdx < resGroupKeys.length; rgIdx += 1) {
            var rg = resGroups[resGroupKeys[rgIdx]];
            var resRefs = rg.runAliases.map(function (ra, idx) {
              return w09Ref('W09 资源指标 ' + ra, { roundAlias: ra, roundKey: rg.runKeys[idx] || null, day: w09.day });
            });
            if (rg.scopes.length !== 1) {
              addMetricGap(budget, bLine, rg.targetAlias, null, 'scope-inconsistent', { resourceScopes: rg.scopes.slice(), runAliases: rg.runAliases.slice() }, rg.runAliases.map(function (ra, idx) { return { roundAlias: ra, roundKey: rg.runKeys[idx] || null }; }));
              continue;
            }
            var maxRes = Math.max.apply(null, rg.values);
            var minRes = Math.min.apply(null, rg.values);
            var resScope = rg.scopes[0];
            if (maxRes > budget.threshold) {
              addFinding({
                ruleId: budget.budgetId, category: 'budget', line: bLine, scope: budget.scope,
                targetAlias: rg.targetAlias, testAlias: null, objectAlias: rg.targetAlias || ('line:' + bLine),
                title: W10_BUDGET_METRICS[budget.metric].label + '超过预算（' + bLine + ' 线）',
                rawSeverity: budget.severity, hardRule: false, waivable: true,
                observed: { metric: budget.metric, unit: budget.unit, scope: budget.scope, resourceScope: resScope, value: maxRes, min: minRes, runCount: rg.runAliases.length, targetAlias: rg.targetAlias, testAlias: null, logicalCpus: rg.logicalCpus[0] },
                threshold: { budgetId: budget.budgetId, operator: 'lte', value: budget.threshold, unit: budget.unit },
                facts: { budgetId: budget.budgetId, metric: budget.metric, unit: budget.unit, scope: budget.scope, resourceScope: resScope, line: bLine, targetAlias: rg.targetAlias, testAlias: null, runCount: rg.runAliases.length },
                evidenceRefs: resRefs,
                action: '降低资源占用至阈值内（≤' + budget.threshold + ' ' + budget.unit + '）并重跑目标轮次；若属已知问题可按精确对象/版本/有效期申请限时豁免（豁免非修复）',
                reviewSuggestion: '在相同单位/口径与资源范围内复测确认；缺失或范围不一致不能补零或判定通过'
              });
            } else {
              stat.checksPassed += 1;
              addEvidenceCheck({ ruleId: budget.budgetId, line: bLine, scope: budget.scope, targetAlias: rg.targetAlias, testAlias: null, objectAlias: rg.targetAlias || ('line:' + bLine), status: 'passed', evidenceRefs: resRefs, note: '资源指标在预算阈值内（scope=' + resScope + '）' });
            }
          }
        }
      }
    }

    // 5) Waivers (explicit local declarations; never alter facts; hard rules never waivable)
    var waivers = inputs.waivers || w10EmptyWaivers();
    var waiverRules = Object.create(null);
    waiverRules[W10_WAIVABLE_SLOWDOWN_RULE] = 'w09-alert';
    policy.budgets.forEach(function (b) { waiverRules[b.budgetId] = b.scope; });
    var auditEntries = [];
    var declCount = waivers.declarations.length;
    var idCounts = Object.create(null);
    waivers.declarations.forEach(function (d) { idCounts[d.waiverId] = (idCounts[d.waiverId] || 0) + 1; });
    for (var wi = 0; wi < waivers.declarations.length; wi += 1) {
      var decl = waivers.declarations[wi];
      var codes = [];
      if (idCounts[decl.waiverId] > 1) codes.push('duplicate-waiver-id');
      if (!/^[A-Za-z0-9][A-Za-z0-9._-]{2,31}$/.test(decl.waiverId)) codes.push('waiver-id-invalid');
      if (/[*?]/.test(decl.ruleId)) codes.push('wildcard-not-allowed');
      else if (!w09HasOwn(waiverRules, decl.ruleId)) {
        codes.push(W10_HARD_RULE_IDS.indexOf(decl.ruleId) !== -1 ? 'hard-rule-not-waivable' : 'unknown-rule-not-waivable');
      }
      var expectedScope = w09HasOwn(waiverRules, decl.ruleId) ? waiverRules[decl.ruleId] : null;
      if (/[*?]/.test(decl.line)) codes.push('wildcard-not-allowed');
      else if (decl.line === 'ALL') codes.push('line-overreach');
      else if (W10_PRIMARY_LINES.indexOf(decl.line) === -1) codes.push('line-invalid');
      if (/[*?]/.test(decl.targetAlias) || decl.targetAlias === 'ALL') codes.push(decl.targetAlias === 'ALL' ? 'object-overreach' : 'wildcard-not-allowed');
      if (decl.testAlias !== null && (/[*?]/.test(decl.testAlias) || decl.testAlias === 'ALL')) codes.push(decl.testAlias === 'ALL' ? 'object-overreach' : 'wildcard-not-allowed');
      if (/[*?]/.test(decl.scope)) codes.push('wildcard-not-allowed');
      else if (expectedScope && decl.scope !== expectedScope) codes.push('scope-mismatch');
      else if (['per-test', 'per-line-run', 'w09-alert'].indexOf(decl.scope) === -1) codes.push('scope-invalid');
      if (/[*?]/.test(decl.targetCommit)) codes.push('wildcard-not-allowed');
      else if (!(/^[0-9a-fA-F]{40}$/.test(decl.targetCommit) || /^[0-9a-fA-F]{64}$/.test(decl.targetCommit))) codes.push('target-commit-invalid');
      else if (targetStatus !== 'valid' || decl.targetCommit.toLowerCase() !== targetCommit) codes.push('target-commit-mismatch');
      var startMs = w08IsIsoTimestamp(decl.startAt) ? Date.parse(decl.startAt) : NaN;
      var endMs = w08IsIsoTimestamp(decl.endAt) ? Date.parse(decl.endAt) : NaN;
      var timeInvalid = !Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs;
      if (timeInvalid) codes.push('time-invalid-or-reversed');
      else if ((endMs - startMs) / 3600000 > policy.waiver.maxDurationDays * 24) codes.push('duration-exceeds-policy');
      var remainingHours = timeInvalid ? null : w10RoundHours((endMs - evalMs) / 3600000);
      var expiringSoon = false;
      if (!timeInvalid) {
        if (evalMs < startMs) {
          if (codes.length === 0) codes.push('not-yet-valid');
        } else if (evalMs > endMs) {
          if (codes.length === 0) codes.push('expired');
        } else {
          expiringSoon = remainingHours <= policy.waiver.reminderHours;
        }
      }
      var entryStatus = codes.length === 0 ? 'active' : (codes.length === 1 && codes[0] === 'expired' ? 'expired' : (codes.length === 1 && codes[0] === 'not-yet-valid' ? 'not-yet-valid' : 'invalid'));
      auditEntries.push({
        entryIndex: wi + 1,
        waiverId: decl.waiverId,
        ruleId: decl.ruleId,
        line: decl.line,
        scope: decl.scope,
        targetAlias: decl.targetAlias,
        testAlias: decl.testAlias,
        targetCommit: decl.targetCommit,
        startAt: decl.startAt,
        endAt: decl.endAt,
        reason: decl.reason,
        status: entryStatus,
        statusLabel: '',
        codes: codes.slice(),
        appliedFindingIds: [],
        expiringSoon: expiringSoon,
        remainingHours: remainingHours,
        reminder: remainingHours === null ? null : (remainingHours < 0 ? '已过期' : ('到期剩余 ' + remainingHours + ' 小时'))
      });
    }
    // conflicts: overlapping valid declarations with same rule/object/version/scope
    for (var c1 = 0; c1 < auditEntries.length; c1 += 1) {
      var a1 = auditEntries[c1];
      if (a1.codes.some(function (code) { return code !== 'expired' && code !== 'not-yet-valid'; })) continue;
      var s1 = Date.parse(a1.startAt);
      var e1 = Date.parse(a1.endAt);
      for (var c2 = c1 + 1; c2 < auditEntries.length; c2 += 1) {
        var a2 = auditEntries[c2];
        if (a2.codes.some(function (code) { return code !== 'expired' && code !== 'not-yet-valid'; })) continue;
        if (a1.ruleId !== a2.ruleId || a1.line !== a2.line || a1.scope !== a2.scope ||
            a1.targetAlias !== a2.targetAlias || (a1.testAlias || null) !== (a2.testAlias || null) ||
            a1.targetCommit.toLowerCase() !== a2.targetCommit.toLowerCase()) continue;
        var s2 = Date.parse(a2.startAt);
        var e2 = Date.parse(a2.endAt);
        if (s1 < e2 && s2 < e1) {
          if (a1.codes.indexOf('conflicting-waivers') === -1) a1.codes.push('conflicting-waivers');
          if (a2.codes.indexOf('conflicting-waivers') === -1) a2.codes.push('conflicting-waivers');
          a1.status = 'conflict';
          a2.status = 'conflict';
        }
      }
    }
    // apply valid active declarations to findings
    var appliedWaiverCount = 0;
    for (var ai = 0; ai < auditEntries.length; ai += 1) {
      var audit = auditEntries[ai];
      if (audit.status === 'active') {
        var matched = [];
        for (var fi = 0; fi < findings.length; fi += 1) {
          var finding = findings[fi];
          if (!finding.waivable || finding.ruleId !== audit.ruleId || finding.line !== audit.line ||
              finding.scope !== audit.scope || finding.targetAlias !== audit.targetAlias ||
              (finding.testAlias || null) !== (audit.testAlias || null)) continue;
          if (finding.waived) continue;
          finding.waived = true;
          finding.waiverId = audit.waiverId;
          finding.severity = 'warning';
          finding.severityLabel = W10_SEVERITY_LABELS.warning;
          matched.push(finding.findingId);
          appliedWaiverCount += 1;
        }
        if (matched.length > 0) {
          audit.status = 'applied';
          audit.appliedFindingIds = matched.sort();
        } else {
          audit.status = 'not-matched';
        }
      }
      if (audit.status === 'applied' || audit.status === 'not-matched') {
        if (audit.expiringSoon) {
          addFinding({
            ruleId: 'W10-WAIVER-EXPIRING', category: 'waiver', line: audit.line, scope: 'waiver',
            targetAlias: audit.targetAlias, testAlias: audit.testAlias,
            objectAlias: 'waiver:' + audit.waiverId + ':' + audit.entryIndex,
            title: '限时豁免即将到期（剩余 ' + audit.remainingHours + ' 小时）',
            rawSeverity: 'warning', hardRule: false, waivable: false,
            observed: { waiverId: audit.waiverId, ruleId: audit.ruleId, remainingHours: audit.remainingHours, endAt: audit.endAt },
            threshold: { reminderHours: policy.waiver.reminderHours, endAt: audit.endAt },
            facts: { waiverId: audit.waiverId, ruleId: audit.ruleId, remainingHours: audit.remainingHours, endAt: audit.endAt, status: audit.status },
            evidenceRefs: [{ source: 'local-waiver', label: '限时豁免声明 ' + audit.waiverId, roundAlias: null, roundKey: null, alertId: null, suite: null, day: null }],
            action: '在到期前完成修复并复核关闭，或按策略更新限时豁免；到期后豁免自动失效（原始事实不改变）',
            reviewSuggestion: '到期提醒不延长豁免；豁免绝非修复，仍需当前通过证据'
          });
        }
      } else if (audit.status === 'expired') {
        addFinding({
          ruleId: 'W10-WAIVER-EXPIRED', category: 'waiver', line: W10_PRIMARY_LINES.indexOf(audit.line) !== -1 ? audit.line : 'ALL', scope: 'waiver',
          targetAlias: audit.targetAlias, testAlias: audit.testAlias,
          objectAlias: 'waiver:' + audit.waiverId + ':' + audit.entryIndex,
          title: '限时豁免已过期（不再生效，原始问题未修复）',
          rawSeverity: 'warning', hardRule: false, waivable: false,
          observed: { waiverId: audit.waiverId, ruleId: audit.ruleId, endAt: audit.endAt, remainingHours: audit.remainingHours },
          threshold: { endAt: audit.endAt },
          facts: { waiverId: audit.waiverId, ruleId: audit.ruleId, endAt: audit.endAt, reason: audit.reason },
          evidenceRefs: [{ source: 'local-waiver', label: '限时豁免声明 ' + audit.waiverId, roundAlias: null, roundKey: null, alertId: null, suite: null, day: null }],
          action: '重新修复问题或按策略重新申请限时豁免；过期豁免不算修复',
          reviewSuggestion: '检查原问题是否仍存在并被阻断；不要将豁免到期当作修复'
        });
      } else if (audit.status === 'not-yet-valid') {
        addFinding({
          ruleId: 'W10-WAIVER-INACTIVE', category: 'waiver', line: W10_PRIMARY_LINES.indexOf(audit.line) !== -1 ? audit.line : 'ALL', scope: 'waiver',
          targetAlias: audit.targetAlias, testAlias: audit.testAlias,
          objectAlias: 'waiver:' + audit.waiverId + ':' + audit.entryIndex,
          title: '限时豁免尚未生效',
          rawSeverity: 'warning', hardRule: false, waivable: false,
          observed: { waiverId: audit.waiverId, ruleId: audit.ruleId, startAt: audit.startAt, remainingHours: audit.remainingHours },
          threshold: { startAt: audit.startAt },
          facts: { waiverId: audit.waiverId, ruleId: audit.ruleId, startAt: audit.startAt },
          evidenceRefs: [{ source: 'local-waiver', label: '限时豁免声明 ' + audit.waiverId, roundAlias: null, roundKey: null, alertId: null, suite: null, day: null }],
          action: '在生效时间前先按正常流程处理；未生效豁免不抑制阻断',
          reviewSuggestion: '确认有效期起止时间与评估时钟（UTC）'
        });
      } else if (audit.status === 'invalid' || audit.status === 'conflict') {
        addFinding({
          ruleId: 'W10-WAIVER-INVALID', category: 'waiver', line: W10_PRIMARY_LINES.indexOf(audit.line) !== -1 ? audit.line : 'ALL', scope: 'waiver',
          targetAlias: audit.targetAlias, testAlias: audit.testAlias,
          objectAlias: 'waiver:' + audit.waiverId + ':' + audit.entryIndex,
          title: (audit.status === 'conflict' ? '限时豁免声明冲突（未生效）' : '限时豁免声明无效（未生效）'),
          rawSeverity: 'warning', hardRule: false, waivable: false,
          observed: { waiverId: audit.waiverId, ruleId: audit.ruleId, entryIndex: audit.entryIndex, codes: audit.codes.slice() },
          threshold: null,
          facts: { waiverId: audit.waiverId, ruleId: audit.ruleId, line: audit.line, scope: audit.scope, codes: audit.codes.slice(), status: audit.status },
          evidenceRefs: [{ source: 'local-waiver', label: '无效豁免声明 ' + audit.waiverId, roundAlias: null, roundKey: null, alertId: null, suite: null, day: null }],
          action: '修正豁免声明：仅可豁免策略预算或已确认性能回归；必须精确匹配规则/线/对象/范围/目标完整 SHA/有效期，不得重复冲突、通配或越权',
          reviewSuggestion: '硬性项目检查、版本完整性、真实测试失败、关键缺证与时间完整性不可豁免；修正后重新评估'
        });
      }
      var statusLabels = {
        active: '生效中', applied: '已生效应用', 'not-matched': '有效但未匹配当前问题',
        expired: '已过期', 'not-yet-valid': '尚未生效', invalid: '无效未生效', conflict: '冲突未生效'
      };
      audit.statusLabel = statusLabels[audit.status] || audit.status;
    }

    // 6) finalize severity/waiver counts, decision, scoring
    findings.forEach(function (f) {
      if (f.waived) {
        f.severity = 'warning';
        f.severityLabel = W10_SEVERITY_LABELS.warning;
      } else {
        f.severity = f.rawSeverity;
        f.severityLabel = W10_SEVERITY_LABELS[f.rawSeverity];
      }
    });
    // budget stats finalize waived counts
    Object.keys(budgetStats).forEach(function (budgetId) {
      var bs = budgetStats[budgetId];
      findings.forEach(function (f) {
        if (f.ruleId === budgetId && f.waived) bs.waived += 1;
      });
    });
    // record waiver audit entries count applied etc
    var waiverAudit = {
      declarationCount: declCount,
      activeCount: auditEntries.filter(function (a) { return a.status === 'active' || a.status === 'applied' || a.status === 'not-matched'; }).length,
      appliedCount: auditEntries.filter(function (a) { return a.status === 'applied'; }).length,
      expiredCount: auditEntries.filter(function (a) { return a.status === 'expired'; }).length,
      invalidCount: auditEntries.filter(function (a) { return a.status === 'invalid' || a.status === 'conflict'; }).length,
      conflictCount: auditEntries.filter(function (a) { return a.status === 'conflict'; }).length,
      notMatchedCount: auditEntries.filter(function (a) { return a.status === 'not-matched'; }).length,
      expiringSoonCount: auditEntries.filter(function (a) { return a.expiringSoon; }).length,
      appliedFindingCount: appliedWaiverCount,
      audit: auditEntries
    };

    // scoring
    var decisionHasBlocker = findings.some(function (f) { return f.severity === 'blocker'; });
    var decisionHasInsufficient = findings.some(function (f) { return f.severity === 'insufficient'; });
    var warningFindings = findings.filter(function (f) { return f.severity === 'warning'; });
    var decision = decisionHasBlocker ? 'blocked' : (decisionHasInsufficient ? 'insufficient' : (warningFindings.length > 0 ? 'warn' : 'pass'));
    var decisionLabel = W10_DECISION_LABELS[decision];
    var exitCode = W10_EXIT_CODES[decision];

    var localPassedSuites = 0;
    localLedger.suites.forEach(function (suite) { if (suite.evidenceValid) localPassedSuites += 1; });
    var localIntegrityValid = localLedger.provided && localBaseValid && localLedger.suites.length === W08_SUITE_NAMES.length &&
      localLedger.suites.every(function (s) { return s.declared && s.resultPresent && s.exitCode === 0 && s.evidenceValid; });
    var budgetWeight = 20 / policy.budgets.length;
    var scoreComponents = [];
    W08_SUITE_NAMES.forEach(function (suiteName) {
      var suiteEntry = null;
      localLedger.suites.forEach(function (s) { if (s.name === suiteName) suiteEntry = s; });
      var earned = suiteEntry && suiteEntry.evidenceValid ? 10 : 0;
      scoreComponents.push({
        component: 'local-' + suiteName, label: '本地检查组 ' + suiteName, maxPoints: 10, earnedPoints: earned,
        status: earned === 10 ? 'passed' : (suiteEntry ? suiteEntry.status : 'missing'),
        note: earned === 10 ? '真实目标干净提交且该组声明结果退出码为 0、脚本指纹存在，记 10 分' : '未获得该组证据分（缺失/失败/合成/过期/目标不符不得分）'
      });
    });
    scoreComponents.push({
      component: 'local-integrity', label: '本地检查完整性（目标/干净/无矛盾/四组齐全）', maxPoints: 15,
      earnedPoints: localIntegrityValid ? 15 : 0,
      status: localIntegrityValid ? 'passed' : (localLedger.provided ? 'incomplete' : 'missing'),
      note: localIntegrityValid ? '目标匹配、干净一致、无矛盾、四组结果与脚本指纹齐全且新鲜，记 15 分' : '缺失/矛盾/脏树/目标不符/过期/合成均不得分，且硬阻断不靠其他得分抵消'
    });
    scoreComponents.push({
      component: 'w09-target', label: 'W09 有效真实目标轮次与基线/覆盖/历史', maxPoints: 15,
      earnedPoints: w09TargetValid ? 15 : 0,
      status: w09TargetValid ? 'passed' : (w09 ? 'incomplete' : 'missing'),
      note: w09TargetValid ? '存在有效真实目标初始轮次、固定基线版本兼容、历史可还原且主覆盖完整，记 15 分' : '复验/演示/回放/错 SHA/脏树/缺测/不兼容/历史不可还原/无有效目标初始轮次不得分'
    });
    scoreComponents.push({
      component: 'w09-health', label: 'W09 目标活动告警健康（失败/变慢/覆盖/兼容性）', maxPoints: 10,
      earnedPoints: w09Healthy ? 10 : 0,
      status: w09Healthy ? 'passed' : (w09 ? 'attention' : 'missing'),
      note: w09Healthy ? '无活动失败/变慢/覆盖/兼容性告警（已恢复历史不扣分但保留记录），记 10 分' : '存在活动失败/未确认或确认变慢/覆盖/兼容性告警或缺少有效 W09 证据时不得分'
    });
    policy.budgets.forEach(function (budget) {
      var bs = budgetStats[budget.budgetId];
      var passed = !bs.exceeded && bs.gaps === 0 && bs.checksPassed > 0;
      scoreComponents.push({
        component: 'budget-' + budget.budgetId,
        label: '预算 ' + budget.budgetId + '（' + W10_BUDGET_METRICS[budget.metric].label + ' ≤ ' + budget.threshold + ' ' + budget.unit + '）',
        maxPoints: w10RoundScore(budgetWeight),
        earnedPoints: passed ? w10RoundScore(budgetWeight) : 0,
        status: passed ? 'passed' : (bs.gaps > 0 ? 'gap' : (bs.exceeded ? 'exceeded' : 'missing')),
        note: passed ? '同口径实际观测均有效且在阈值内，得分' : '缺失/单位或范围不兼容/超阈值/仅豁免均不得分，不补零、不靠其他项抵消'
      });
    });
    var baseEarned = 0;
    scoreComponents.forEach(function (c) { baseEarned += c.earnedPoints; });
    baseEarned = w10RoundScore(baseEarned);
    var warningPenalty = w10RoundScore(Math.min(100, warningFindings.length * 5));
    var riskScore = decision === 'blocked' ? 0
      : (decision === 'insufficient' ? Math.min(59, Math.round(baseEarned))
        : Math.max(0, w10RoundScore(baseEarned - warningPenalty)));
    if (decision === 'pass' && riskScore < 100) riskScore = Math.min(riskScore, 99);
    var grade;
    var gradeLabel;
    if (decision === 'blocked') { grade = 'F'; gradeLabel = '阻断'; }
    else if (decision === 'insufficient') { grade = 'D'; gradeLabel = '证据不足'; }
    else if (decision === 'warn') { grade = riskScore >= 85 ? 'B' : 'C'; gradeLabel = '警告/需关注'; }
    else { grade = 'A'; gradeLabel = '通过'; }
    var scoreExplanation = '风险评分按可验证通过项计分：四组本地检查各10分+本地完整性15分+W09有效目标轮次/基线/覆盖/历史15分+W09活动健康10分+预算合规20分（按预算条数均分）。缺失/无效/口径不兼容/超阈值/仅豁免均不得分，不补零；硬阻断最终得分归零，不被其他得分抵消；证据不足上限59分；警告每条扣5分。V/T/D/W 已知缺口与 W09 小型套件不代表全项目通过。';
    var scoring = {
      riskScore: riskScore,
      grade: grade,
      gradeLabel: gradeLabel,
      baseEarned: baseEarned,
      warningPenalty: warningPenalty,
      components: scoreComponents,
      explanation: scoreExplanation
    };

    var blockerCount = findings.filter(function (f) { return f.severity === 'blocker'; }).length;
    var insufficientCount = findings.filter(function (f) { return f.severity === 'insufficient'; }).length;
    var waivedCount = findings.filter(function (f) { return f.waived; }).length;
    var infoCount = findings.filter(function (f) { return f.severity === 'info'; }).length;
    var counts = {
      findingsTotal: findings.length,
      blockers: blockerCount,
      insufficient: insufficientCount,
      warnings: warningFindings.length,
      waived: waivedCount,
      info: infoCount
    };

    // 7) Cross-report continuity (strict new-evidence / same-target-policy-object confirmation)
    var previousContext = inputs.previousContext;
    var previousProvided = !!previousContext;
    var targetChanged = previousProvided && previousContext.targetCommit !== targetCommit;
    var policyChanged = previousProvided && previousContext.policyFingerprint !== policy.policyFingerprint;
    var findingByKey = Object.create(null);
    findings.forEach(function (f) { findingByKey[f.findingKey] = f; });
    var evidenceCheckKey = function (ruleId, line, scope, targetAlias, testAlias, objectAlias) {
      return canonicalStringify({ ruleId: ruleId, line: line, scope: scope, targetAlias: targetAlias || null, testAlias: testAlias || null, objectAlias: objectAlias || null });
    };
    var passedCheckMap = Object.create(null);
    evidenceChecks.forEach(function (c) {
      if (c.status === 'passed') passedCheckMap[evidenceCheckKey(c.ruleId, c.line, c.scope, c.targetAlias, c.testAlias, c.objectAlias)] = c;
    });
    var previousSynthetic = previousProvided && previousContext.findings.concat(previousContext.chronicle).some(function (x) {
      return x && (x.ruleId === 'LOCAL-SUMMARY-SYNTHETIC' || x.ruleId === 'W09-SYNTHETIC-DEMO');
    });
    var currentSynthetic = !!(localLedger.syntheticDemo === true || (w09 && w09.synthetic === true));
    var previousEvaluatedMs = previousProvided ? Date.parse(previousContext.evaluatedAt) : null;
    var criticalMissingRules = ['W10-METRIC-GAP', 'LOCAL-SUMMARY-MISSING', 'LOCAL-SUITE-MISSING', 'LOCAL-SUMMARY-SYNTHETIC', 'LOCAL-SUMMARY-STALE', 'EVIDENCE-FUTURE'];
    var currentCriticalMissingFinding = findings.some(function (f) {
      return f.category === 'target' || criticalMissingRules.indexOf(f.ruleId) !== -1;
    });
    var localVerificationComplete = localLedger.provided === true && localLedger.localEvidenceReady === true && localLedger.syntheticDemo !== true &&
      localLedger.targetStatus === 'matched' && localLedger.stale !== true && localLedger.future !== true;
    var w09VerificationComplete = !!w09 && w09.synthetic !== true && w09TargetValid === true && !!w09Ledger.freshnessAt &&
      w09Ledger.freshnessStale !== true && w09Ledger.freshnessFuture !== true && validTargetInitialRuns.length > 0;
    var currentVerificationComplete = !currentSynthetic && targetStatus === 'valid' &&
      localVerificationComplete && w09VerificationComplete && !currentCriticalMissingFinding;
    var currentVerificationReason = null;
    if (currentSynthetic) currentVerificationReason = 'synthetic-evidence';
    else if (targetStatus !== 'valid') currentVerificationReason = 'target-unverified';
    else if (!localVerificationComplete) {
      if (!localLedger.provided) currentVerificationReason = 'critical-missing';
      else if (localLedger.syntheticDemo === true) currentVerificationReason = 'synthetic-evidence';
      else if (localLedger.stale === true) currentVerificationReason = 'stale-evidence';
      else if (localLedger.future === true) currentVerificationReason = 'future-evidence';
      else currentVerificationReason = 'critical-missing';
    } else if (!w09VerificationComplete) {
      if (!w09) currentVerificationReason = 'critical-missing';
      else if (w09.synthetic === true) currentVerificationReason = 'synthetic-evidence';
      else if (w09Ledger.freshnessFuture === true) currentVerificationReason = 'future-evidence';
      else if (w09Ledger.freshnessStale === true) currentVerificationReason = 'stale-evidence';
      else currentVerificationReason = 'critical-missing';
    } else if (currentCriticalMissingFinding) currentVerificationReason = 'critical-missing';
    function w10CrossSourceForRule(ruleId, scope) {
      if (/^LOCAL-/.test(ruleId) || (ruleId === 'EVIDENCE-FUTURE' && scope === 'project-local-summary')) return 'local';
      if (/^W09-/.test(ruleId) || /^BUDGET-/.test(ruleId) || ruleId === 'W10-METRIC-GAP' || /^w09-/.test(scope)) return 'w09';
      return 'other';
    }
    function w10SourceEvidenceTime(source) {
      if (source === 'local') {
        if (!localLedger.provided || !localLedger.localEvidenceReady || localLedger.syntheticDemo === true ||
            localLedger.stale === true || localLedger.future === true || localLedger.targetStatus !== 'matched') return null;
        var lms = Date.parse(localLedger.finishedAt);
        return Number.isFinite(lms) ? lms : null;
      }
      if (source === 'w09') {
        if (!w09 || w09.synthetic === true || w09TargetValid !== true || !w09Ledger.freshnessAt ||
            w09Ledger.freshnessFuture === true || w09Ledger.freshnessStale === true) return null;
        var wms = Date.parse(w09Ledger.freshnessAt);
        return Number.isFinite(wms) ? wms : null;
      }
      return null;
    }
    function w10UntestedReason(reason) {
      var map = {
        'evidence-not-new': '当前通过/异常证据时间不晚于上次报告评估时刻（旧证据重放或相同证据），不确证修复、不判复发',
        'stale-evidence': '当前证据已过期，不确证修复、不判复发',
        'future-evidence': '当前证据为未来时间，不确证修复、不判复发',
        'synthetic-evidence': '当前或上次报告含合成/演示证据，不确证修复、不判复发',
        'critical-missing': '当前存在关键缺测/缺证或未通过的核心证据，不确证修复、不判复发',
        'target-mismatch': '目标提交不一致或未验证，不沿用旧结论',
        'target-unverified': '当前目标提交未有效验证，不确证修复、不判复发',
        'context-mismatch': '历史记录的目标/策略上下文与当前不一致，不确证修复、不判复发',
        'target-changed': '目标/版本已变化，不能沿用旧对象的修复结论',
        'policy-changed': '策略已变化，不能宣称旧策略下问题已修复',
        'evidence-missing': '当前缺少同一规则/对象的有效通过证据（缺测/换对象/未复验等），不视为修复'
      };
      return map[reason] || '当前缺少满足同目标/同策略/同对象且时间更新的有效复验证据，不确证修复、不判复发';
    }
    function w10CanConfirmFixed(ruleId, scope, matchedCheck, chronEntry) {
      if (!previousProvided) return { ok: false, reason: 'evidence-missing' };
      if (chronEntry && (chronEntry.targetCommit !== targetCommit || chronEntry.policyFingerprint !== policy.policyFingerprint)) return { ok: false, reason: 'context-mismatch' };
      if (previousSynthetic || currentSynthetic) return { ok: false, reason: 'synthetic-evidence' };
      if (targetChanged) return { ok: false, reason: 'target-changed' };
      if (policyChanged) return { ok: false, reason: 'policy-changed' };
      if (targetStatus !== 'valid' || previousContext.targetCommit !== targetCommit) return { ok: false, reason: 'target-mismatch' };
      if (previousContext.policyFingerprint !== policy.policyFingerprint) return { ok: false, reason: 'policy-changed' };
      if (!currentVerificationComplete) return { ok: false, reason: currentVerificationReason || 'critical-missing' };
      if (!matchedCheck || matchedCheck.status !== 'passed') return { ok: false, reason: 'evidence-missing' };
      var source = w10CrossSourceForRule(ruleId, scope);
      if (source === 'other') return { ok: false, reason: 'evidence-missing' };
      var evidenceTime = w10SourceEvidenceTime(source);
      if (evidenceTime === null) {
        if (source === 'local') return { ok: false, reason: localLedger.stale ? 'stale-evidence' : (localLedger.future ? 'future-evidence' : 'critical-missing') };
        return { ok: false, reason: w09Ledger.freshnessStale ? 'stale-evidence' : (w09Ledger.freshnessFuture ? 'future-evidence' : 'critical-missing') };
      }
      if (evidenceTime > evalMs) return { ok: false, reason: 'future-evidence' };
      if (!(evidenceTime > previousEvaluatedMs)) return { ok: false, reason: 'evidence-not-new' };
      if (matchedCheck.observedAt) {
        var observedMs = Date.parse(matchedCheck.observedAt);
        if (!Number.isFinite(observedMs)) return { ok: false, reason: 'evidence-not-new' };
        if (observedMs > evalMs) return { ok: false, reason: 'future-evidence' };
        if (!(observedMs > previousEvaluatedMs)) return { ok: false, reason: 'evidence-not-new' };
      }
      return { ok: true, reason: null, source: source, evidenceTime: new Date(evidenceTime).toISOString() };
    }
    function w10CanRecur(ruleId, scope, chronEntry) {
      if (!previousProvided) return { ok: false, reason: 'evidence-missing' };
      if (chronEntry && (chronEntry.targetCommit !== targetCommit || chronEntry.policyFingerprint !== policy.policyFingerprint)) return { ok: false, reason: 'context-mismatch' };
      if (previousSynthetic || currentSynthetic) return { ok: false, reason: 'synthetic-evidence' };
      if (targetChanged) return { ok: false, reason: 'target-changed' };
      if (policyChanged) return { ok: false, reason: 'policy-changed' };
      if (targetStatus !== 'valid' || previousContext.targetCommit !== targetCommit) return { ok: false, reason: 'target-mismatch' };
      if (previousContext.policyFingerprint !== policy.policyFingerprint) return { ok: false, reason: 'policy-changed' };
      if (!currentVerificationComplete) return { ok: false, reason: currentVerificationReason || 'critical-missing' };
      var source = w10CrossSourceForRule(ruleId, scope);
      if (source === 'other') return { ok: false, reason: 'evidence-missing' };
      var evidenceTime = w10SourceEvidenceTime(source);
      if (evidenceTime === null) {
        if (source === 'local') return { ok: false, reason: localLedger.stale ? 'stale-evidence' : (localLedger.future ? 'future-evidence' : 'critical-missing') };
        return { ok: false, reason: w09Ledger.freshnessStale ? 'stale-evidence' : (w09Ledger.freshnessFuture ? 'future-evidence' : 'critical-missing') };
      }
      if (evidenceTime > evalMs) return { ok: false, reason: 'future-evidence' };
      if (!(evidenceTime > previousEvaluatedMs)) return { ok: false, reason: 'evidence-not-new' };
      return { ok: true, reason: null, source: source, evidenceTime: new Date(evidenceTime).toISOString() };
    }
    var chronicleMap = Object.create(null);
    var crossItems = [];
    if (previousProvided) {
      var prevEntries = [];
      var prevSeen = Object.create(null);
      previousContext.chronicle.forEach(function (e) {
        if (!e || typeof e !== 'object' || typeof e.findingKey !== 'string' || prevSeen[e.findingKey]) return;
        prevSeen[e.findingKey] = true;
        prevEntries.push(e);
      });
      previousContext.findings.forEach(function (f) {
        if (!f || typeof f.findingKey !== 'string' || prevSeen[f.findingKey]) return;
        prevSeen[f.findingKey] = true;
        prevEntries.push({
          findingKey: f.findingKey, findingId: f.findingId, ruleId: f.ruleId, line: f.line, scope: f.scope,
          targetAlias: f.targetAlias, testAlias: f.testAlias, objectAlias: f.objectAlias, title: f.title,
          status: f.waived ? 'waived' : 'present', firstSeenAt: previousContext.evaluatedAt,
          lastSeenAt: previousContext.evaluatedAt, reportCount: 1,
          targetCommit: previousContext.targetCommit, policyFingerprint: previousContext.policyFingerprint
        });
      });
      prevEntries.sort(function (a, b) { return a.findingKey < b.findingKey ? -1 : (a.findingKey > b.findingKey ? 1 : 0); });
      for (var peIdx = 0; peIdx < prevEntries.length; peIdx += 1) {
        var prevEntry = prevEntries[peIdx];
        var prevStatus = ['present', 'waived', 'confirmed-fixed', 'untested'].indexOf(prevEntry.status) !== -1 ? prevEntry.status : 'present';
        var currentFinding = findingByKey[prevEntry.findingKey] || null;
        var chronEntry = {
          findingKey: prevEntry.findingKey,
          findingId: prevEntry.findingId || w10FindingIdFromKey(prevEntry.findingKey),
          ruleId: prevEntry.ruleId,
          line: prevEntry.line,
          scope: prevEntry.scope,
          targetAlias: prevEntry.targetAlias === undefined ? null : prevEntry.targetAlias,
          testAlias: prevEntry.testAlias === undefined ? null : prevEntry.testAlias,
          objectAlias: prevEntry.objectAlias === undefined ? null : prevEntry.objectAlias,
          title: prevEntry.title || prevEntry.ruleId,
          status: prevStatus,
          firstSeenAt: prevEntry.firstSeenAt || previousContext.evaluatedAt,
          lastSeenAt: prevEntry.lastSeenAt || previousContext.evaluatedAt,
          reportCount: prevEntry.reportCount || 1,
          targetCommit: prevEntry.targetCommit || previousContext.targetCommit,
          policyFingerprint: prevEntry.policyFingerprint || previousContext.policyFingerprint
        };
        if (currentFinding) {
          var statusWhenPresent;
          var reasonWhenPresent = null;
          var noteWhenPresent;
          if (prevStatus === 'confirmed-fixed') {
            if (targetChanged) {
              statusWhenPresent = 'new';
              reasonWhenPresent = 'target-changed';
              noteWhenPresent = '目标/版本已变化后再次出现（不沿用旧修复结论，不判同对象复发）';
            } else if (policyChanged) {
              statusWhenPresent = 'new';
              reasonWhenPresent = 'policy-changed';
              noteWhenPresent = '策略变化后再次出现（不沿用旧修复结论，不判同对象复发）';
            } else {
              var recurCheck = w10CanRecur(chronEntry.ruleId, chronEntry.scope, chronEntry);
              if (recurCheck.ok) {
                statusWhenPresent = 'recurrence';
                noteWhenPresent = '此前已确证修复，同目标/同策略下出现时间更新的有效复验证据再次异常';
              } else {
                statusWhenPresent = 'untested';
                reasonWhenPresent = recurCheck.reason;
                noteWhenPresent = w10UntestedReason(recurCheck.reason);
              }
            }
          } else {
            statusWhenPresent = 'ongoing';
            noteWhenPresent = currentFinding.waived
              ? '上次报告已存在且当前仍存在（当前限时豁免仅降级、不改变事实，不算修复）'
              : '上次报告已存在且当前仍存在（持续，不算修复）';
          }
          crossItems.push({
            findingId: currentFinding.findingId, findingKey: currentFinding.findingKey,
            ruleId: currentFinding.ruleId, line: currentFinding.line, scope: currentFinding.scope,
            targetAlias: currentFinding.targetAlias, testAlias: currentFinding.testAlias,
            objectAlias: currentFinding.objectAlias, title: currentFinding.title,
            status: statusWhenPresent, reason: reasonWhenPresent,
            evidenceRefs: w10Clone(currentFinding.evidenceRefs.slice(0, 3)),
            note: noteWhenPresent
          });
          currentFinding.reviewStatus = statusWhenPresent;
          if (statusWhenPresent === 'untested' && prevStatus === 'confirmed-fixed') {
            // Preserve previous confirmed-fixed chronicle state; old/replayed evidence cannot fabricate recurrence.
            chronicleMap[chronEntry.findingKey] = chronEntry;
          } else {
            chronEntry.findingId = currentFinding.findingId;
            chronEntry.title = currentFinding.title;
            chronEntry.status = currentFinding.waived ? 'waived' : 'present';
            chronEntry.lastSeenAt = evaluatedAt;
            chronEntry.reportCount = (chronEntry.reportCount || 0) + 1;
            chronEntry.targetCommit = targetCommit;
            chronEntry.policyFingerprint = policy.policyFingerprint;
            chronicleMap[chronEntry.findingKey] = chronEntry;
          }
        } else {
          var absentStatus;
          var absentReason = null;
          var absentRefs = [];
          if (prevStatus === 'confirmed-fixed') {
            chronicleMap[chronEntry.findingKey] = chronEntry;
            continue;
          }
          if (targetChanged) {
            absentStatus = 'untested';
            absentReason = 'target-changed';
          } else if (policyChanged) {
            absentStatus = 'untested';
            absentReason = 'policy-changed';
          } else {
            if (previousSynthetic || currentSynthetic) {
              absentStatus = 'untested';
              absentReason = 'synthetic-evidence';
            } else if (!currentVerificationComplete) {
              absentStatus = 'untested';
              absentReason = currentVerificationReason || 'critical-missing';
            } else {
              var matchedCheck = passedCheckMap[evidenceCheckKey(chronEntry.ruleId, chronEntry.line, chronEntry.scope, chronEntry.targetAlias, chronEntry.testAlias, chronEntry.objectAlias)];
              if (!matchedCheck) {
                absentStatus = 'untested';
                absentReason = 'evidence-missing';
              } else {
                var confirmCheck = w10CanConfirmFixed(chronEntry.ruleId, chronEntry.scope, matchedCheck, chronEntry);
                if (confirmCheck.ok) {
                  absentStatus = 'confirmed-fixed';
                  absentRefs = w10Clone(matchedCheck.evidenceRefs.slice(0, 3));
                } else {
                  absentStatus = 'untested';
                  absentReason = confirmCheck.reason;
                }
              }
            }
          }
          var absentNote = absentStatus === 'confirmed-fixed'
            ? ('同一目标/同策略/同对象下由时间更新的有效复验证据确证修复（证据时间 ' + (w10SourceEvidenceTime(w10CrossSourceForRule(chronEntry.ruleId, chronEntry.scope)) !== null ? new Date(w10SourceEvidenceTime(w10CrossSourceForRule(chronEntry.ruleId, chronEntry.scope))).toISOString() : '—') + '；豁免/缺测/旧证据重放/换对象不计）')
            : w10UntestedReason(absentReason);
          crossItems.push({
            findingId: chronEntry.findingId, findingKey: chronEntry.findingKey,
            ruleId: chronEntry.ruleId, line: chronEntry.line, scope: chronEntry.scope,
            targetAlias: chronEntry.targetAlias, testAlias: chronEntry.testAlias,
            objectAlias: chronEntry.objectAlias, title: chronEntry.title,
            status: absentStatus, reason: absentReason, evidenceRefs: absentRefs,
            note: absentNote
          });
          chronEntry.status = absentStatus === 'confirmed-fixed' ? 'confirmed-fixed' : 'untested';
          chronEntry.lastSeenAt = prevEntry.lastSeenAt || previousContext.evaluatedAt;
          if (absentStatus === 'confirmed-fixed') {
            chronEntry.lastSeenAt = evaluatedAt;
            chronEntry.targetCommit = targetCommit;
            chronEntry.policyFingerprint = policy.policyFingerprint;
          }
          chronicleMap[chronEntry.findingKey] = chronEntry;
        }
      }
    }
    findings.forEach(function (f) {
      if (chronicleMap[f.findingKey]) return;
      if (previousProvided && f.reviewStatus === null) {
        crossItems.push({
          findingId: f.findingId, findingKey: f.findingKey, ruleId: f.ruleId, line: f.line, scope: f.scope,
          targetAlias: f.targetAlias, testAlias: f.testAlias, objectAlias: f.objectAlias, title: f.title,
          status: 'new', reason: null, evidenceRefs: w10Clone(f.evidenceRefs.slice(0, 3)),
          note: '上次报告未出现的新增问题'
        });
        f.reviewStatus = 'new';
      }
      chronicleMap[f.findingKey] = {
        findingKey: f.findingKey, findingId: f.findingId, ruleId: f.ruleId, line: f.line, scope: f.scope,
        targetAlias: f.targetAlias, testAlias: f.testAlias, objectAlias: f.objectAlias, title: f.title,
        status: f.waived ? 'waived' : 'present', firstSeenAt: evaluatedAt, lastSeenAt: evaluatedAt, reportCount: 1,
        targetCommit: targetCommit, policyFingerprint: policy.policyFingerprint
      };
    });
    var chronicle = Object.keys(chronicleMap).map(function (key) { return chronicleMap[key]; });
    chronicle.sort(function (a, b) { return a.findingKey < b.findingKey ? -1 : (a.findingKey > b.findingKey ? 1 : 0); });
    if (chronicle.length > 160) chronicle = chronicle.slice(chronicle.length - 160);
    crossItems.sort(function (a, b) {
      var order = ['new', 'ongoing', 'recurrence', 'confirmed-fixed', 'untested'];
      var sa = order.indexOf(a.status); var sb = order.indexOf(b.status);
      if (sa !== sb) return sa - sb;
      return a.findingId < b.findingId ? -1 : (a.findingId > b.findingId ? 1 : 0);
    });
    var crossSummary = { new: 0, ongoing: 0, confirmedFixed: 0, recurrence: 0, untested: 0 };
    crossItems.forEach(function (item) {
      if (item.status === 'new') crossSummary.new += 1;
      else if (item.status === 'ongoing') crossSummary.ongoing += 1;
      else if (item.status === 'confirmed-fixed') crossSummary.confirmedFixed += 1;
      else if (item.status === 'recurrence') crossSummary.recurrence += 1;
      else if (item.status === 'untested') crossSummary.untested += 1;
    });
    var crossReportReview = {
      available: previousProvided,
      previousReportFingerprint: previousProvided ? previousContext.reportFingerprint : null,
      previousEvaluatedAt: previousProvided ? previousContext.evaluatedAt : null,
      previousTargetCommit: previousProvided ? previousContext.targetCommit : null,
      previousPolicyId: previousProvided ? previousContext.policyId : null,
      previousPolicyFingerprint: previousProvided ? previousContext.policyFingerprint : null,
      targetChanged: targetChanged,
      policyChanged: policyChanged,
      summary: crossSummary,
      items: crossItems,
      chronicle: chronicle,
      note: previousProvided
        ? '接续上次报告复核：必须同目标/同策略/同对象且来自时间更新（晚于上次报告评估时刻）的新鲜有效复验证据才可确证修复或复发；旧证据重放/时间更早或相同、过期、未来、错目标、关键缺测、合成/演示报告、换对象或仅豁免（豁免不改变事实）均判未复验/未确认，不伪造修复或复发。'
        : '未导入上次 W10 报告：仅建立本次问题基线，后续导入本报告作为上次报告可区分新增/持续/确证修复/复发/未复验。'
    };

    // final sorting & labels
    findings = w10SortFindings(findings);
    evidenceChecks = w10SortEvidenceChecks(evidenceChecks);

    // ledger budgets/waivers final summaries
    var budgetLedger = policy.budgets.map(function (budget) {
      var bs = budgetStats[budget.budgetId];
      var passed = !bs.exceeded && bs.gaps === 0 && bs.checksPassed > 0;
      return {
        budgetId: budget.budgetId, metric: budget.metric, unit: budget.unit, scope: budget.scope,
        line: budget.line, threshold: budget.threshold, severity: budget.severity,
        status: passed ? 'passed' : (bs.gaps > 0 ? 'gap' : (bs.exceeded ? 'exceeded' : 'missing')),
        observations: bs.observations, checksPassed: bs.checksPassed,
        exceeded: bs.exceeded, gaps: bs.gaps, waived: bs.waived, findingIds: bs.findingIds.slice()
      };
    });
    var budgetSummary = {
      policyBudgetCount: policy.budgets.length,
      passedCount: budgetLedger.filter(function (b) { return b.status === 'passed'; }).length,
      exceededCount: budgetLedger.filter(function (b) { return b.status === 'exceeded'; }).length,
      gapCount: budgetLedger.filter(function (b) { return b.status === 'gap'; }).length,
      missingCount: budgetLedger.filter(function (b) { return b.status === 'missing'; }).length,
      waivedFindingCount: budgetLedger.reduce(function (acc, b) { return acc + b.waived; }, 0),
      testObservationCount: w09Ledger.metrics.testObservationCount,
      resourceObservationCount: w09Ledger.metrics.resourceObservationCount,
      entries: budgetLedger
    };

    // known gaps explicit
    var knownGapMap = Object.create(null);
    w09Ledger.knownGaps.forEach(function (g) {
      if (!g || typeof g.line !== 'string') return;
      knownGapMap[g.line] = { count: typeof g.count === 'number' ? g.count : 0 };
    });
    var knownGaps = W10_KNOWN_GAP_LINES.map(function (line) {
      var found = knownGapMap[line];
      return {
        line: line,
        lineLabel: W10_LINE_LABELS[line],
        label: W10_KNOWN_GAP_LABELS[line],
        count: found ? found.count : 0,
        presentInEvidence: !!found,
        note: found ? '既有已知缺口（W09 已明确，非失败/非告警），不冒充已覆盖、不计通过分' : '既有已知缺口（本次证据未列，仍明确为未覆盖/未接入边界，不冒充已覆盖）'
      };
    });

    // risk summary by line
    var projectWideFindings = findings.filter(function (f) { return f.line === 'ALL'; });
    var lineRisk = W10_LINE_ORDER.map(function (line) {
      if (W10_KNOWN_GAP_LINES.indexOf(line) !== -1) {
        var kg = knownGaps.filter(function (g) { return g.line === line; })[0];
        return {
          line: line, lineLabel: W10_LINE_LABELS[line], status: 'known-gap', statusLabel: '已知缺口（非失败，不冒充通过）',
          blockers: 0, insufficient: 0, warnings: 0, waived: 0, findingIds: [],
          note: kg ? kg.note : W10_KNOWN_GAP_LABELS[line]
        };
      }
      var lineFindings = findings.filter(function (f) { return f.line === line; });
      var lb = lineFindings.filter(function (f) { return f.severity === 'blocker'; }).length;
      var li = lineFindings.filter(function (f) { return f.severity === 'insufficient'; }).length;
      var lw = lineFindings.filter(function (f) { return f.severity === 'warning'; }).length;
      var lwa = lineFindings.filter(function (f) { return f.waived; }).length;
      var state;
      var stateLabel;
      if (lb > 0) { state = 'blocked'; stateLabel = '阻断'; }
      else if (li > 0) { state = 'insufficient'; stateLabel = '证据不足'; }
      else if (lw > 0) { state = 'warning'; stateLabel = '警告'; }
      else if (w09TargetValid) { state = 'ok'; stateLabel = '未发现该线问题'; }
      else { state = 'insufficient'; stateLabel = '无有效目标巡检证据/待补证'; }
      return {
        line: line, lineLabel: W10_LINE_LABELS[line], status: state, statusLabel: stateLabel,
        blockers: lb, insufficient: li, warnings: lw, waived: lwa,
        findingIds: lineFindings.map(function (f) { return f.findingId; }),
        note: 'W09 小型白名单套件仅代表该线小范围检查，不代表整线或全项目通过'
      };
    });
    var localSuiteRisk = localLedger.suites.map(function (s) {
      return { name: s.name, status: s.status, statusLabel: s.statusLabel, evidenceValid: s.evidenceValid };
    });
    var riskSummary = {
      decision: decision,
      decisionLabel: decisionLabel,
      exitCode: exitCode,
      riskScore: riskScore,
      grade: grade,
      gradeLabel: gradeLabel,
      counts: counts,
      byLine: lineRisk,
      localSuites: localSuiteRisk,
      projectWide: {
        findingCount: projectWideFindings.length,
        blockers: projectWideFindings.filter(function (f) { return f.severity === 'blocker'; }).length,
        insufficient: projectWideFindings.filter(function (f) { return f.severity === 'insufficient'; }).length,
        warnings: projectWideFindings.filter(function (f) { return f.severity === 'warning'; }).length,
        waived: projectWideFindings.filter(function (f) { return f.waived; }).length,
        findingIds: projectWideFindings.map(function (f) { return f.findingId; })
      },
      knownGaps: knownGaps,
      explanation: scoreExplanation + ' 跨线风险按 A/R/H/iOS 活动发现与 V/T/D/W 已知缺口单列；项目级硬阻断/缺失不能被单线通过或豁免抵消。'
    };

    // policy metadata & ledger assembly
    var evidenceLedger = {
      localSummary: localLedger,
      w09: w09Ledger,
      budgets: budgetSummary,
      waivers: waiverAudit,
      crossReport: {
        available: crossReportReview.available,
        previousReportFingerprint: crossReportReview.previousReportFingerprint,
        previousEvaluatedAt: crossReportReview.previousEvaluatedAt,
        targetChanged: crossReportReview.targetChanged,
        policyChanged: crossReportReview.policyChanged,
        summary: crossReportReview.summary
      }
    };

    var report = {
      reportType: W10_REPORT_FORMAT,
      formatVersion: W10_REPORT_VERSION,
      deterministic: true,
      rulesVersion: W10_RULES_VERSION,
      evaluatedAt: evaluatedAt,
      mode: mode,
      modeLabel: W10_MODE_LABELS[mode],
      decision: decision,
      decisionLabel: decisionLabel,
      exitCode: exitCode,
      localAdviceOnly: true,
      mergeAuthority: 'not-granted',
      precheckOnly: mode === 'precheck',
      notice: W10_NOTICE,
      targetCommit: targetCommit,
      targetStatus: targetStatus,
      policy: w10Clone(policy),
      scoring: scoring,
      riskSummary: riskSummary,
      findings: findings,
      evidenceChecks: evidenceChecks,
      waiverAudit: waiverAudit,
      crossReportReview: crossReportReview,
      evidenceLedger: evidenceLedger,
      knownGaps: knownGaps,
      policyBoundaries: W10_POLICY_BOUNDARIES.slice(),
      limitations: W10_LIMITATIONS.slice(),
      inputs: inputs
    };
    report.reportFingerprint = w08Sha256(canonicalStringify(report));
    return { ok: true, report: report };
  }

  function w10EvaluateFromRawInputs(raw) {
    var normalized = w10NormalizeRawInputs(raw);
    if (!normalized.ok) return normalized;
    return w10EvaluateNormalizedInputs(normalized.inputs);
  }


  var W10_REPORT_KEYS = Object.freeze([
    'reportType', 'formatVersion', 'deterministic', 'rulesVersion', 'evaluatedAt', 'mode', 'modeLabel',
    'decision', 'decisionLabel', 'exitCode', 'localAdviceOnly', 'mergeAuthority', 'precheckOnly', 'notice',
    'targetCommit', 'targetStatus', 'policy', 'scoring', 'riskSummary', 'findings', 'evidenceChecks',
    'waiverAudit', 'crossReportReview', 'evidenceLedger', 'knownGaps', 'policyBoundaries', 'limitations',
    'inputs', 'reportFingerprint'
  ]);

  function w10ValidateGateReport(raw) {
    if (typeof raw === 'string') {
      if (utf8ByteLength(raw) > W10_MAX_REPORT_BYTES) return w10Fail('W10 门禁报告超过 4 MiB 上限');
      var parsed;
      try { parsed = JSON.parse(raw.charCodeAt(0) === 0xfeff ? raw.slice(1) : raw); } catch (error) {
        return w10Fail('W10 门禁报告不是有效 JSON');
      }
      raw = parsed;
    }
    if (!w10IsPlainObjectValue(raw) || !w08SameKeys(raw, W10_REPORT_KEYS)) return w10Fail('W10 门禁报告字段无效');
    if (raw.reportType !== W10_REPORT_FORMAT || raw.formatVersion !== W10_REPORT_VERSION) return w10Fail('W10 门禁报告格式或版本不受支持');
    if (raw.deterministic !== true || raw.rulesVersion !== W10_RULES_VERSION) return w10Fail('W10 门禁报告确定性或规则版本无效');
    if (!w08IsIsoTimestamp(raw.evaluatedAt)) return w10Fail('W10 门禁报告评估时刻无效');
    if (raw.mode !== 'precheck' && raw.mode !== 'merge') return w10Fail('W10 门禁报告模式无效');
    if (['pass', 'warn', 'blocked', 'insufficient'].indexOf(raw.decision) === -1) return w10Fail('W10 门禁报告决策无效');
    if (typeof raw.exitCode !== 'number' || raw.exitCode !== W10_EXIT_CODES[raw.decision]) return w10Fail('W10 门禁报告退出码与决策不一致');
    if (raw.localAdviceOnly !== true || raw.mergeAuthority !== 'not-granted') return w10Fail('W10 门禁报告授权声明无效');
    if (typeof raw.precheckOnly !== 'boolean' || raw.precheckOnly !== (raw.mode === 'precheck')) return w10Fail('W10 门禁报告预检标记不一致');
    if (typeof raw.reportFingerprint !== 'string' || !w08IsHash64(raw.reportFingerprint)) return w10Fail('W10 门禁报告指纹无效');
    var inputsChecked = w10ValidateNormalizedInputs(raw.inputs);
    if (!inputsChecked.ok) return inputsChecked;
    var rebuilt = w10EvaluateNormalizedInputs(raw.inputs);
    if (!rebuilt.ok) return rebuilt;
    if (canonicalStringify(rebuilt.report) !== canonicalStringify(raw)) return w10Fail('W10 门禁报告与内嵌归一化输入不一致（回读校验失败）');
    return { ok: true, report: raw, inputs: raw.inputs };
  }

  function parseW10GateReportText(text) {
    if (typeof text !== 'string') return w10Fail('W10 门禁报告无法读取为文本');
    if (utf8ByteLength(text) > W10_MAX_REPORT_BYTES) return w10Fail('W10 门禁报告超过 4 MiB 上限');
    var source = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(source); } catch (error) { return w10Fail('W10 门禁报告不是有效 JSON'); }
    return w10ValidateGateReport(raw);
  }

  function w10SerializeGateReportJson(report) {
    var checked = w10ValidateGateReport(report);
    if (!checked.ok) return null;
    var text = JSON.stringify(checked.report, null, 2) + '\n';
    if (utf8ByteLength(text) > W10_MAX_REPORT_BYTES) return null;
    return text;
  }

  function w10GateReportFileNames() {
    return { json: 'w10-gate-report.redacted.json', markdown: 'w10-gate-report.redacted.md' };
  }

  function w10MdCell(value) {
    return String(value === null || value === undefined ? '—' : value).replace(/\\/g, '\\\\').replace(/\|/g, '\\|').replace(/\r?\n/g, ' ');
  }

  function w10FormatObserved(observed) {
    if (!observed) return '—';
    if (w10IsFiniteNumber(observed.value) && observed.metric) {
      return observed.value + ' ' + (observed.unit || '') + '（范围 ' + (observed.scope || '—') + '）';
    }
    if (observed.alertStatus) return '告警状态 ' + observed.alertStatus + (observed.durationMs !== null && observed.durationMs !== undefined ? '，耗时 ' + observed.durationMs + ' ms' : '');
    if (observed.suite) return 'suite=' + observed.suite + (observed.exitCode !== null && observed.exitCode !== undefined ? '，exit=' + observed.exitCode : '');
    if (observed.targetStatus) return 'targetStatus=' + observed.targetStatus;
    return JSON.stringify(observed);
  }

  function w10FormatThreshold(threshold) {
    if (!threshold) return '—';
    if (threshold.operator && threshold.value !== undefined) return threshold.operator + ' ' + threshold.value + ' ' + (threshold.unit || '');
    if (threshold.kind === 'w09-slowdown') return '相对 +' + threshold.relativePct + '% 且绝对 +' + threshold.absoluteMs + ' ms（基线中位数 ' + threshold.baselineMedianMs + ' ms）';
    if (threshold.requiredExitCode !== undefined) return '退出码=' + threshold.requiredExitCode;
    return JSON.stringify(threshold);
  }

  function w10RenderGateReportMarkdown(report) {
    var checked = w10ValidateGateReport(report);
    if (!checked.ok) return null;
    var r = checked.report;
    var lines = [];
    lines.push('# U-AETHERIA W10 工程质量门禁与自动化决策报告');
    lines.push('');
    lines.push('- 报告格式：`' + W10_REPORT_FORMAT + '` / 版本 `' + W10_REPORT_VERSION + '` / 规则 `' + r.rulesVersion + '`（确定性离线生成）');
    lines.push('- 评估时刻（UTC）：`' + r.evaluatedAt + '`；模式：' + r.modeLabel);
    lines.push('- 目标提交：`' + (r.targetCommit || '未提供/无效') + '`（状态 `' + r.targetStatus + '`）');
    lines.push('- 策略：`' + r.policy.policyId + '` / 指纹 `' + r.policy.policyFingerprint + '`；时效：本地摘要≤' + r.policy.freshness.maxLocalSummaryAgeHours + 'h、W09≤' + r.policy.freshness.maxW09AgeHours + 'h、未来偏移≤' + r.policy.freshness.maxFutureSkewSeconds + 's；豁免上限 ' + r.policy.waiver.maxDurationDays + ' 天、到期提醒 ' + r.policy.waiver.reminderHours + 'h');
    lines.push('- 决策：**' + r.decisionLabel + '**（`' + r.decision + '`，本地建议退出码 `' + r.exitCode + '`）');
    lines.push('- 授权声明：`localAdviceOnly=true`，`mergeAuthority=not-granted`，本报告绝不授予合并/发布/审批权限。');
    lines.push('- 声明：' + r.notice);
    if (r.precheckOnly) lines.push('- 预检提示：当前为提交前预检模式（仅开发参考）；合并前请使用 merge 模式重新评估。');
    lines.push('');
    lines.push('## 评分与风险摘要');
    lines.push('');
    lines.push('- 风险评分：' + r.scoring.riskScore + ' / 100；等级：' + r.scoring.grade + '（' + r.scoring.gradeLabel + '）');
    lines.push('- 基础得分：' + r.scoring.baseEarned + '；警告扣分：' + r.scoring.warningPenalty + '（每条有效警告扣 5 分，上限 100）');
    lines.push('- 评分说明：' + r.scoring.explanation);
    lines.push('- 问题计数：' + '阻断 ' + r.riskSummary.counts.blockers + '，证据不足 ' + r.riskSummary.counts.insufficient + '，警告 ' + r.riskSummary.counts.warnings + '，已豁免 ' + r.riskSummary.counts.waived + '，信息 ' + r.riskSummary.counts.info);
    lines.push('- 评分构成：');
    r.scoring.components.forEach(function (c) {
      lines.push('  - ' + c.component + '（' + c.label + '）：' + c.earnedPoints + '/' + c.maxPoints + ' [' + c.status + '] — ' + c.note);
    });
    lines.push('- 跨线风险：');
    r.riskSummary.byLine.forEach(function (l) {
      lines.push('  - ' + l.line + '：' + l.statusLabel + '（阻断 ' + l.blockers + ' / 证据不足 ' + l.insufficient + ' / 警告 ' + l.warnings + ' / 豁免 ' + l.waived + '）— ' + l.note);
    });
    lines.push('- 项目级/跨线发现：' + r.riskSummary.projectWide.findingCount + '（阻断 ' + r.riskSummary.projectWide.blockers + ' / 证据不足 ' + r.riskSummary.projectWide.insufficient + ' / 警告 ' + r.riskSummary.projectWide.warnings + ' / 豁免 ' + r.riskSummary.projectWide.waived + '）');
    lines.push('- V/T/D/W 已知缺口：' + r.knownGaps.map(function (g) { return g.line + '（' + g.label + '，证据计数 ' + g.count + '）'; }).join('；'));
    lines.push('');
    lines.push('## 本地项目检查（四组：contracts / synthetic / art-preview / native-workshop）');
    lines.push('');
    var l = r.evidenceLedger.localSummary;
    if (!l.provided) {
      lines.push('- 未提供本地检查摘要：证据不足（硬阻断规则，不可豁免）。');
    } else {
      lines.push('- 来源摘要指纹（哈希声明）：`' + r.inputs.localSummary.sourceHash + '`；声明完整度仅来自 summary.json，未核验实际日志/签名/真实运行。');
      lines.push('- 目标核对：`' + (r.inputs.localSummary.checkout.head || '') + '`（状态 ' + l.targetStatus + '）；checkout 一致=' + (l.checkoutConsistent ? '是' : '否') + '，dirty=' + (l.dirty ? '是' : '否') + '，clean_commit=' + (l.cleanCommitConsistent && l.cleanCommitComputed && l.cleanCommitDeclared ? '有效' : '无效') + '。');
      lines.push('- 时间窗口（UTC）：`' + l.startedAt + '` → `' + l.finishedAt + '`，时长 ' + (l.durationMs === null ? '—' : l.durationMs + ' ms') + '，距评估时刻 ' + (l.ageHours === null ? '—' : l.ageHours + ' h') + '；过期=' + (l.stale ? '是' : '否') + '，未来=' + (l.future ? '是' : '否') + '；合成演示=' + (l.syntheticDemo ? '是' : '否') + '。');
      lines.push('- 声明矛盾：' + (l.contradictions.length ? l.contradictions.join('、') : '无'));
      l.suites.forEach(function (s) {
        lines.push('  - ' + s.name + '：' + s.statusLabel + '（声明=' + (s.declared ? '是' : '否') + '，结果=' + (s.resultPresent ? '是' : '否') + '，exit=' + (s.exitCode === null ? '—' : s.exitCode) + '，脚本指纹=' + (s.scriptFingerprintShort || '缺失') + '，证据有效=' + (s.evidenceValid ? '是' : '否') + '）');
      });
    }
    lines.push('');
    lines.push('## W09 巡检证据（所选 UTC 日末快照，非未来内嵌状态）');
    lines.push('');
    var w = r.evidenceLedger.w09;
    if (!w.provided) {
      lines.push('- 未提供 W09 状态或按日日报：证据不足（硬规则，不可豁免）；W09 小套件即使通过也不能替代四组项目检查。');
    } else {
      lines.push('- 输入类型：`' + w.inputKind + '`；所选 UTC 日：`' + w.day + '`；日末切片截止（仅切日）：`' + w.asOfCutoff + '`；生成：`' + w.generatedAt + '`；来源：' + w.sourceLabel + '；合成演示=' + (w.synthetic ? '是' : '否') + '。');
      lines.push('- 新鲜度（按最新有效目标主巡检实际执行时间）：`' + (w.freshnessAt || '不可用') + '`；年龄 ' + (w.freshnessAgeHours === null ? '—' : w.freshnessAgeHours + ' h') + '；过期=' + (w.freshnessStale ? '是' : '否') + '，未来=' + (w.freshnessFuture ? '是' : '否') + '，口径 `' + w.freshnessBasis + '`（不使用日末 cutoff 年龄，基线/历史参照/复验/回放/错版本/未来不刷新新鲜度）。');
      lines.push('- 目标初始轮次：' + w.targetInitialRuns.length + ' 个，有效完整通过 ' + w.validTargetInitialRuns.length + ' 个；复验轮次 ' + w.retestRuns.length + ' 个（复验不替代初始轮次）；固定基线/历史参照轮次 ' + w.referenceRuns.length + ' 个（仅参考，不计入当前缺证/预算/时效/目标通过）；无效/不计入轮次 ' + w.invalidRuns.length + ' 个。');
      if (w.referenceRuns.length) lines.push('  - 合法参考轮次：' + w.referenceRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)) + '(' + x.reason + ',' + x.versionLabel + ')'; }).join('；'));
      if (w.targetInitialRuns.length) lines.push('  - 目标初始轮次：' + w.targetInitialRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)) + '(' + x.kind + ',' + x.versionLabel + ',quality=' + x.quality + ')'; }).join('；'));
      if (w.validTargetInitialRuns.length) lines.push('  - 有效完整目标初始轮次：' + w.validTargetInitialRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)); }).join('、'));
      if (w.retestRuns.length) lines.push('  - 复验轮次：' + w.retestRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)) + '(' + x.kind + ',' + x.versionLabel + ')'; }).join('；'));
      if (w.retests.length) lines.push('  - 复验记录：' + w.retests.map(function (rt) { return (rt.alertId + ' / ' + (rt.testAlias || rt.targetAlias || rt.line) + ' / ' + rt.outcome + ' / ' + (rt.at || '')); }).join('；'));
      if (w.invalidRuns.length) lines.push('  - 无效/不计入轮次：' + w.invalidRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)) + '[' + (x.reasonCodes || []).join(',') + ']'; }).join('；'));
      lines.push('- 基线：' + (w.baseline ? (w.baseline.statusLabel + '，样本 ' + w.baseline.sampleRuns + '/' + w.baseline.requiredRuns + '，版本 ' + (w.baseline.versionLabel || '—') + '，版本匹配=' + w.baselineVersionMatch) : '缺失'));
      if (w.comparison) {
        lines.push('- 比较提交/跨提交：crossCommit=' + (w.comparison.crossCommit ? '是' : '否') + '；固定基线=' + (w.comparison.baseline && w.comparison.baseline.gitCommit ? w.comparison.baseline.gitCommit : '—') + '；当前轮次提交=' + ((w.comparison.runs || []).map(function (x) { return x.gitCommit || '—'; }).join('、') || '—'));
      }
      lines.push('- 历史可还原：' + (w.historyRestorable ? '是' : '否') + '（问题：' + (w.historyRestoreIssues.length ? w.historyRestoreIssues.join('、') : '无') + '；不可还原告警 ' + w.unrestorableAlertCount + '）');
      lines.push('- 数据缺口：' + (w.gapCodes.length ? w.gapCodes.join('、') : '无'));
      lines.push('- 告警处理：总数 ' + w.alertCounts.total + '（活动 ' + w.alertCounts.active + ' / 已恢复 ' + w.alertCounts.recovered + '）；失败 ' + w.alertCounts.failure + '，变慢 ' + w.alertCounts.slowdown + '，覆盖缺失 ' + w.alertCounts.coverage_missing + '，兼容性 ' + w.alertCounts.compatibility);
      w.alertLedger.forEach(function (a) {
        lines.push('  - ' + a.alertId + ' · ' + a.type + ' · ' + a.line + ' · ' + (a.testAlias || a.targetAlias || '—') + ' · 状态 ' + a.status + ' → 处理 `' + a.handling + '`（快照可还原=' + (a.asOfRestorable ? '是' : '否') + '）');
      });
      lines.push('- 指标观测：有效目标初始轮次 ' + w.metrics.validTargetInitialRunCount + '；测试耗时观测 ' + w.metrics.testObservationCount + '；资源观测 ' + w.metrics.resourceObservationCount + '。');
      lines.push('- W09 已知缺口（V/T/D/W 非失败、不计通过分）：' + (w.knownGaps.length ? w.knownGaps.map(function (g) { return g.line + ' x' + g.count; }).join('、') : '本次摘要未列（仍明确为边界）'));
    }
    lines.push('');
    lines.push('## 性能/资源预算');
    lines.push('');
    lines.push('- 支持指标：测试耗时 `ms`（per-test，来自 W09 目标初始轮次测试 durationMs）；平均 CPU `pct`、峰值 RSS `MB`、CPU 时间 `ms`（per-line-run，来自 W09 行级 resource，要求单位/CPU 口径兼容且资源范围一致）。缺失/无效/口径不兼容记缺口，不补零、不计分、不可豁免。');
    r.evidenceLedger.budgets.entries.forEach(function (b) {
      lines.push('- `' + b.budgetId + '`：' + b.metric + ' ≤ ' + b.threshold + ' ' + b.unit + '（' + b.scope + '，line=' + b.line + '，severity=' + b.severity + '）→ `' + b.status + '`，观测 ' + b.observations + '，通过项 ' + b.checksPassed + '，超阈=' + (b.exceeded ? '是' : '否') + '，缺口=' + b.gaps + '，豁免=' + b.waived);
    });
    lines.push('- 预算汇总：通过 ' + r.evidenceLedger.budgets.passedCount + ' / 超阈 ' + r.evidenceLedger.budgets.exceededCount + ' / 缺口 ' + r.evidenceLedger.budgets.gapCount + ' / 缺失 ' + r.evidenceLedger.budgets.missingCount + ' / 已豁免发现 ' + r.evidenceLedger.budgets.waivedFindingCount);
    lines.push('');
    lines.push('## 限时已知问题豁免审计（本地声明，不代表真正审批）');
    lines.push('');
    if (!r.waiverAudit.declarationCount) {
      lines.push('- 未提供本地豁免声明。');
    } else {
      lines.push('- 声明数 ' + r.waiverAudit.declarationCount + '；生效/应用 ' + r.waiverAudit.appliedCount + '；过期 ' + r.waiverAudit.expiredCount + '；无效/冲突 ' + r.waiverAudit.invalidCount + '；未匹配 ' + r.waiverAudit.notMatchedCount + '；即将到期 ' + r.waiverAudit.expiringSoonCount + '；已豁免发现 ' + r.waiverAudit.appliedFindingCount + '。');
      r.waiverAudit.audit.forEach(function (a) {
        lines.push('  - #' + a.entryIndex + ' `' + a.waiverId + '`：规则 `' + a.ruleId + '`，线 ' + a.line + '，范围 ' + a.scope + '，目标 `' + a.targetAlias + '` / 测试 `' + (a.testAlias || '—') + '`，目标提交 `' + a.targetCommit + '`，有效期 `' + a.startAt + '` → `' + a.endAt + '`，状态 ' + a.status + '（' + a.statusLabel + '），原因：' + a.reason + (a.codes.length ? '；代码：' + a.codes.join('、') : '') + (a.appliedFindingIds.length ? '；已应用发现：' + a.appliedFindingIds.join('、') : '') + (a.reminder ? '；' + a.reminder : ''));
      });
    }
    lines.push('- 说明：豁免不改变原始事实、不计为修复；硬性项目检查、版本完整性、真实测试失败、关键缺证、时间完整性（过期/未来）不可豁免；即将到期提醒不延长豁免；撤权/越权/通配/重复冲突声明无效。');
    lines.push('');
    lines.push('## 跨报告复核（新增 / 持续 / 确证修复 / 复发 / 未复验）');
    lines.push('');
    var cr = r.crossReportReview;
    if (!cr.available) {
      lines.push('- 未导入上次 W10 门禁报告：' + cr.note);
    } else {
      lines.push('- 上次报告指纹：`' + cr.previousReportFingerprint + '`；评估时刻：`' + cr.previousEvaluatedAt + '`；目标/策略变化：targetChanged=' + (cr.targetChanged ? '是' : '否') + '，policyChanged=' + (cr.policyChanged ? '是' : '否') + '。');
      lines.push('- 复核计数：新增 ' + cr.summary.new + '，持续 ' + cr.summary.ongoing + '，确证修复 ' + cr.summary.confirmedFixed + '，复发 ' + cr.summary.recurrence + '，未复验/未确认 ' + cr.summary.untested + '。');
      lines.push('- 说明：' + cr.note);
      cr.items.forEach(function (item) {
        lines.push('  - [' + item.status + '] `' + item.findingId + '` · ' + item.ruleId + ' · ' + item.line + ' · ' + item.title + (item.reason ? '（原因：' + item.reason + '）' : '') + ' — ' + item.note + (item.evidenceRefs.length ? '；证据：' + item.evidenceRefs.map(function (e) { return e.label; }).join('、') : ''));
      });
    }
    lines.push('');
    lines.push('## 发现明细（稳定编号 / 线 / 证据 / 实测 / 阈值 / 严重度 / 处置 / 复核建议）');
    lines.push('');
    if (!r.findings.length) {
      lines.push('- 未发现阻断/警告/缺口。');
    } else {
      r.findings.forEach(function (f) {
        lines.push('### ' + f.findingId + ' · ' + f.severityLabel + ' · ' + f.line + ' · ' + f.title);
        lines.push('');
        lines.push('- 规则/范围：`' + f.ruleId + '`（' + f.category + '）；范围 `' + f.scope + '`；对象 `' + (f.objectAlias || '—') + '`；目标 `' + (f.targetAlias || '—') + '` / 测试 `' + (f.testAlias || '—') + '`。');
        lines.push('- 原始严重度/有效严重度：`' + f.rawSeverity + '` → `' + f.severity + '`；硬规则=' + (f.hardRule ? '是' : '否') + '；可豁免=' + (f.waivable ? '是' : '否') + '；已豁免=' + (f.waived ? '是' : '否') + (f.waiverId ? '（' + f.waiverId + '）' : '') + '；跨报告复核=' + (f.reviewStatus || '无上次报告') + '。');
        lines.push('- 实测：' + w10MdCell(w10FormatObserved(f.observed)) + '；阈值：' + w10MdCell(w10FormatThreshold(f.threshold)));
        lines.push('- 事实/原因：' + w10MdCell(JSON.stringify(f.facts)));
        lines.push('- 证据：' + (f.evidenceRefs.length ? f.evidenceRefs.map(function (e) { return w10MdCell(e.label + (e.roundAlias ? '（' + e.roundAlias + '）' : '') + (e.alertId ? ' [' + e.alertId + ']' : '')); }).join('；') : '无'));
        lines.push('- 处置：' + f.action);
        lines.push('- 复核建议：' + f.reviewSuggestion);
        lines.push('');
      });
    }
    lines.push('## 策略边界与限制');
    lines.push('');
    r.policyBoundaries.forEach(function (item) { lines.push('- ' + item); });
    r.limitations.forEach(function (item) { lines.push('- ' + item); });
    lines.push('');
    var md = lines.join('\n');
    if (utf8ByteLength(md) > W10_MAX_REPORT_BYTES) return null;
    return md;
  }

  function w10SyntheticLocalSummary(targetSha) {
    var scriptHashes = {};
    W08_SUITE_NAMES.forEach(function (suite) {
      scriptHashes[suite] = w08Sha256('w10-synthetic-script-' + suite + '-v1');
    });
    return {
      checkout: { head: targetSha, dirty: false },
      final_checkout: { head: targetSha, dirty: false },
      platform: 'Darwin synthetic-demo',
      python: '3.12.4',
      started_at: '2026-12-20T10:00:00.000Z',
      finished_at: '2026-12-20T10:10:00.000Z',
      suites: W08_SUITE_NAMES.slice(),
      results: { contracts: 0, synthetic: 0, 'art-preview': 0, 'native-workshop': 0 },
      script_sha256: scriptHashes,
      clean_commit: true,
      w08_synthetic_demo: true
    };
  }

  function w10BuildSyntheticBundle() {
    var targetSha = w08Sha256('w10-synthetic-target-commit-v1').slice(0, 40);
    var evaluatedAt = '2026-12-20T12:00:00.000Z';
    var previousEvaluatedAt = '2026-12-20T11:00:00.000Z';
    var state = w09BuildSyntheticState();
    var builtReport = w09BuildDailyReport(state, '2026-12-19');
    if (!builtReport.ok) return null;
    var w09Report = builtReport.report;
    var slowdownAlert = w09Report.alerts.filter(function (a) {
      return a.type === 'slowdown' && (a.status === 'persistent' || a.status === 'recurrence') && a.targetAlias && a.testAlias;
    })[0] || w09Report.alerts.filter(function (a) {
      return a.type === 'slowdown' && a.status !== 'recovered' && a.targetAlias && a.testAlias;
    })[0] || null;
    var declarations = [];
    if (slowdownAlert) {
      declarations.push({
        waiverId: 'WV-DEMO-ACTIVE',
        ruleId: 'W09-SLOWDOWN', line: slowdownAlert.line,
        targetAlias: slowdownAlert.targetAlias, testAlias: slowdownAlert.testAlias,
        scope: 'w09-alert', targetCommit: targetSha,
        startAt: '2026-12-19T00:00:00.000Z', endAt: '2026-12-22T00:00:00.000Z',
        reason: '合成演示：已知性能问题限时观察与复验计划'
      });
    }
    declarations.push({
      waiverId: 'WV-DEMO-EXPIRED',
      ruleId: 'W09-SLOWDOWN', line: slowdownAlert ? slowdownAlert.line : 'A',
      targetAlias: slowdownAlert ? slowdownAlert.targetAlias : '目标-A-DEMO',
      testAlias: slowdownAlert ? slowdownAlert.testAlias : '检查项-A-DEMO',
      scope: 'w09-alert', targetCommit: targetSha,
      startAt: '2026-12-16T00:00:00.000Z', endAt: '2026-12-18T00:00:00.000Z',
      reason: '合成演示：已过期豁免不生效'
    });
    declarations.push({
      waiverId: 'WV-DEMO-OVERREACH',
      ruleId: 'LOCAL-SUITE-FAILED', line: 'ALL',
      targetAlias: 'ALL', testAlias: null,
      scope: 'project-local-suite', targetCommit: targetSha,
      startAt: '2026-12-19T00:00:00.000Z', endAt: '2026-12-22T00:00:00.000Z',
      reason: '合成演示：越权硬性项目检查声明应无效'
    });
    var waivers = { format: W10_WAIVERS_FORMAT, formatVersion: W10_WAIVERS_VERSION, declarations: declarations };
    var localSummary = w10SyntheticLocalSummary(targetSha);
    var baseRaw = {
      mode: 'precheck',
      policy: w10DefaultPolicy(),
      targetSha: targetSha,
      evaluatedAt: previousEvaluatedAt,
      localSummary: localSummary,
      w09Input: w09Report,
      waivers: waivers,
      previousReport: null
    };
    var previous = w10EvaluateFromRawInputs(baseRaw);
    if (!previous.ok) return null;
    return {
      mode: 'precheck',
      policy: w10DefaultPolicy(),
      targetSha: targetSha,
      evaluatedAt: evaluatedAt,
      nowFixed: true,
      localSummary: localSummary,
      w09Input: w09Report,
      waivers: waivers,
      previousReport: previous.report
    };
  }

  var api = {
    SCHEMA_VERSION: SCHEMA_VERSION,
    MAX_FILE_BYTES: MAX_FILE_BYTES,
    LIMITS: LIMITS,
    RAW_LINES: RAW_LINES,
    LINES: LINES,
    TASK_STATUSES: TASK_STATUSES,
    TEST_STATUSES: TEST_STATUSES,
    LOG_LEVELS: LOG_LEVELS,
    SOURCES: SOURCES,
    DIAGNOSIS_WINDOW_OPTIONS: DIAGNOSIS_WINDOW_OPTIONS,
    DEFAULT_DIAGNOSIS_WINDOW: DEFAULT_DIAGNOSIS_WINDOW,
    DIAGNOSIS_LOG_SCOPES: DIAGNOSIS_LOG_SCOPES,
    MAX_COMPARE_RUNS: MAX_COMPARE_RUNS,
    MAX_COMPARE_TOTAL_BYTES: MAX_COMPARE_TOTAL_BYTES,
    COMPARE_CATEGORIES: COMPARE_CATEGORIES,
    COMPARE_CATEGORY_LABELS: COMPARE_CATEGORY_LABELS,
    COMPARE_CATEGORY_ORDER: COMPARE_CATEGORY_ORDER,
    DEFAULT_COMPARE_RULES: DEFAULT_COMPARE_RULES,
    COMPARE_RULE_LIMITS: COMPARE_RULE_LIMITS,
    normalizeLine: normalizeLine,
    isAliasLine: isAliasLine,
    validateDataset: validateDataset,
    checkFileBasics: checkFileBasics,
    parseDatasetText: parseDatasetText,
    defaultFilters: defaultFilters,
    normalizeFilters: normalizeFilters,
    filterTasks: filterTasks,
    reconcileSelection: reconcileSelection,
    getVisibleLogs: getVisibleLogs,
    locateFailure: locateFailure,
    findFailureByLog: findFailureByLog,
    parseTimeMs: parseTimeMs,
    normalizeDiagnosisWindow: normalizeDiagnosisWindow,
    buildTimeWindow: buildTimeWindow,
    findResourcePeak: findResourcePeak,
    selectSamplesInWindow: selectSamplesInWindow,
    findNearestSample: findNearestSample,
    getDiagnosisResources: getDiagnosisResources,
    getDiagnosisLogs: getDiagnosisLogs,
    summarizeDataset: summarizeDataset,
    summarizeResources: summarizeResources,
    formatNumber: formatNumber,
    formatDateTime: formatDateTime,
    formatDateTimeSeconds: formatDateTimeSeconds,
    formatTimeShort: formatTimeShort,
    formatTimeSeconds: formatTimeSeconds,
    formatRelativeTime: formatRelativeTime,
    formatDuration: formatDuration,
    canonicalStringify: canonicalStringify,
    fingerprintDataset: fingerprintDataset,
    runIdentity: runIdentity,
    normalizeCompareRules: normalizeCompareRules,
    getResourceMetrics: getResourceMetrics,
    compareResourceRuns: compareResourceRuns,
    locateTestFailure: locateTestFailure,
    compareDatasets: compareDatasets,
    defaultCompareFilters: defaultCompareFilters,
    normalizeCompareFilters: normalizeCompareFilters,
    filterCompareResults: filterCompareResults,
    validateRunBatchMetas: validateRunBatchMetas,
    parseRunBatch: parseRunBatch,
    W06_REPORT_FORMAT: W06_REPORT_FORMAT,
    W06_REPORT_VERSION: W06_REPORT_VERSION,
    W06_EVENT_CATEGORIES: W06_EVENT_CATEGORIES,
    W06_EVENT_LABELS: W06_EVENT_LABELS,
    W06_CONFIDENCE_LABELS: W06_CONFIDENCE_LABELS,
    normalizeW06Filters: normalizeW06Filters,
    buildW06DebugModel: buildW06DebugModel,
    getW06EventDetail: getW06EventDetail,
    buildW06SingleReport: buildW06SingleReport,
    buildW06ComparisonReport: buildW06ComparisonReport,
    renderW06Markdown: renderW06Markdown,
    serializeW06ReportJson: serializeW06ReportJson,
    getW06ReportFileNames: getW06ReportFileNames,
    W07_FORMAT: W07_FORMAT,
    W07_COMPARISON_FORMAT: W07_COMPARISON_FORMAT,
    W07_VERSION: W07_VERSION,
    W07_LINES: W07_LINES,
    W07_PRIMARY_LINES: W07_PRIMARY_LINES,
    W07_AUX_LINES: W07_AUX_LINES,
    W07_LINE_LABELS: W07_LINE_LABELS,
    W07_STATUSES: W07_STATUSES,
    W07_SOURCE_TYPES: W07_SOURCE_TYPES,
    W07_STATUS_LABELS: W07_STATUS_LABELS,
    W07_SOURCE_LABELS: W07_SOURCE_LABELS,
    W07_ATTRIBUTION_LABELS: W07_ATTRIBUTION_LABELS,
    W07_BUILTIN_SPECS: W07_BUILTIN_SPECS,
    W07_CAUSE_LABELS: W07_CAUSE_LABELS,
    W07_GAP_LABELS: W07_GAP_LABELS,
    W07_LINE_ID_PREFIX: W07_LINE_ID_PREFIX,
    w07BuildReceipt: w07BuildReceipt,
    buildW07SyntheticReceipt: buildW07SyntheticReceipt,
    parseW07ReceiptText: parseW07ReceiptText,
    w07ObservabilitySummary: w07ObservabilitySummary,
    adaptW07ToDataset: adaptW07ToDataset,
    adaptW07ToObservedDataset: adaptW07ToObservedDataset,
    w07FormatDurationMs: w07FormatDurationMs,
    buildW07ComparisonReport: buildW07ComparisonReport,
    renderW07ComparisonMarkdown: renderW07ComparisonMarkdown,
    serializeW07ComparisonJson: serializeW07ComparisonJson,
    getW07ComparisonFileNames: getW07ComparisonFileNames,
    W08_ARCHIVE_FORMAT: W08_ARCHIVE_FORMAT,
    W08_ARCHIVE_VERSION: W08_ARCHIVE_VERSION,
    W08_REPORT_FORMAT: W08_REPORT_FORMAT,
    W08_REPORT_VERSION: W08_REPORT_VERSION,
    W08_LOCAL_ANALYSIS_FORMAT: W08_LOCAL_ANALYSIS_FORMAT,
    W08_LOCAL_ANALYSIS_VERSION: W08_LOCAL_ANALYSIS_VERSION,
    W08_MAX_ROUNDS: W08_MAX_ROUNDS,
    W08_MAX_ARCHIVE_BYTES: W08_MAX_ARCHIVE_BYTES,
    W08_MAX_SUMMARY_BYTES: W08_MAX_SUMMARY_BYTES,
    W08_RULES: W08_RULES,
    W08_CATEGORIES: W08_CATEGORIES,
    W08_ACTIONABLE_CATEGORIES: W08_ACTIONABLE_CATEGORIES,
    W08_CATEGORY_LABELS: W08_CATEGORY_LABELS,
    W08_CATEGORY_ORDER: W08_CATEGORY_ORDER,
    W08_PRIORITY_ORDER: W08_PRIORITY_ORDER,
    W08_PRIORITY_LABELS: W08_PRIORITY_LABELS,
    W08_REASON_LABELS: W08_REASON_LABELS,
    W08_SUITE_NAMES: W08_SUITE_NAMES,
    W08_SUMMARY_ISSUE_LABELS: W08_SUMMARY_ISSUE_LABELS,
    w08Sha256: w08Sha256,
    w08TargetAlias: w08TargetAlias,
    w08TestAlias: w08TestAlias,
    w08TestAliasFor: w08TestAliasFor,
    w08StableTestKey: w08StableTestKey,
    w08RoundAlias: w08RoundAlias,
    w08RoundKeyForReceipt: w08RoundKeyForReceipt,
    w08RemoveRound: w08RemoveRound,
    w08LogRef: w08LogRef,
    w08FailureRef: w08FailureRef,
    w08NormalizeTargetCommit: w08NormalizeTargetCommit,
    w08BuildArchive: w08BuildArchive,
    w08MergeArchive: w08MergeArchive,
    w08ValidateArchive: w08ValidateArchive,
    parseW08ArchiveText: parseW08ArchiveText,
    w08SerializeArchive: w08SerializeArchive,
    w08ArchiveFingerprint: w08ArchiveFingerprint,
    w08BuildSyntheticArchive: w08BuildSyntheticArchive,
    parseW08LocalChecksSummaryText: parseW08LocalChecksSummaryText,
    w08AnalyzeLocalChecks: w08AnalyzeLocalChecks,
    w08RenderLocalChecksMarkdown: w08RenderLocalChecksMarkdown,
    w08AnalyzeArchive: w08AnalyzeArchive,
    w08AssessCollectionRound: w08AssessCollectionRound,
    w08ReattachReceipts: w08ReattachReceipts,
    w08FilterFindings: w08FilterFindings,
    w08FormatDuration: w08FormatDuration,
    w08RenderQualityMarkdown: w08RenderQualityMarkdown,
    w08SerializeQualityReportJson: w08SerializeQualityReportJson,
    w08BuildQualityReport: w08BuildQualityReport,
    getW08FileNames: getW08FileNames,
    W09_STATE_FORMAT: W09_STATE_FORMAT,
    W09_STATE_VERSION: W09_STATE_VERSION,
    W09_REPORT_FORMAT: W09_REPORT_FORMAT,
    W09_REPORT_VERSION: W09_REPORT_VERSION,
    W09_RULES: W09_RULES,
    W09_STATUSES: W09_STATUSES,
    W09_STATUS_LABELS: W09_STATUS_LABELS,
    W09_ALERT_TYPES: W09_ALERT_TYPES,
    W09_TYPE_LABELS: W09_TYPE_LABELS,
    W09_GAP_CODES: W09_GAP_CODES,
    W09_GAP_CODES_LIST: W09_GAP_CODES_LIST,
    W09_KNOWN_GAP_LABELS: W09_KNOWN_GAP_LABELS,
    W09_LIMITATIONS: W09_LIMITATIONS,
    W09_PROJECT_SUMMARY_NOTE: W09_PROJECT_SUMMARY_NOTE,
    W09_MAX_STATE_BYTES: W09_MAX_STATE_BYTES,
    W09_MAX_REPORT_BYTES: W09_MAX_REPORT_BYTES,
    w09VersionFromGit: w09GitVersionFromSignals,
    w09UnboundVersion: w09UnboundVersion,
    w09VersionLabel: w09VersionLabel,
    w09CreateEmptyState: w09CreateEmptyState,
    w09ValidateState: w09ValidateState,
    parseW09StateText: parseW09StateText,
    w09SerializeState: w09SerializeState,
    w09ApplyReceipt: w09ApplyReceipt,
    w09ApplyArchive: w09ApplyArchive,
    w09RetestEligible: w09RetestEligible,
    w09BuildDailyReport: w09BuildDailyReport,
    w09ValidateDailyReport: w09ValidateDailyReport,
    parseW09DailyReportText: parseW09DailyReportText,
    w09SerializeDailyReportJson: w09SerializeDailyReportJson,
    w09RenderDailyMarkdown: w09RenderDailyMarkdown,
    w09DailyReportFileNames: w09DailyReportFileNames,
    w09BuildSyntheticState: w09BuildSyntheticState,
    w09AlertAction: w09AlertAction,
    w09AlertPriority: w09AlertPriority,
    w09ReasonLabel: w09ReasonLabel,
    w09StateLabel: w09StateLabel,
    W10_POLICY_FORMAT: W10_POLICY_FORMAT,
    W10_POLICY_VERSION: W10_POLICY_VERSION,
    W10_WAIVERS_FORMAT: W10_WAIVERS_FORMAT,
    W10_WAIVERS_VERSION: W10_WAIVERS_VERSION,
    W10_REPORT_FORMAT: W10_REPORT_FORMAT,
    W10_REPORT_VERSION: W10_REPORT_VERSION,
    W10_RULES_VERSION: W10_RULES_VERSION,
    W10_MAX_POLICY_BYTES: W10_MAX_POLICY_BYTES,
    W10_MAX_WAIVERS_BYTES: W10_MAX_WAIVERS_BYTES,
    W10_MAX_REPORT_BYTES: W10_MAX_REPORT_BYTES,
    W10_EXIT_CODES: W10_EXIT_CODES,
    W10_DECISION_LABELS: W10_DECISION_LABELS,
    W10_MODE_LABELS: W10_MODE_LABELS,
    W10_LINE_ORDER: W10_LINE_ORDER,
    W10_LINE_LABELS: W10_LINE_LABELS,
    W10_PRIMARY_LINES: W10_PRIMARY_LINES,
    W10_KNOWN_GAP_LINES: W10_KNOWN_GAP_LINES,
    W10_BUDGET_METRICS: W10_BUDGET_METRICS,
    W10_WAIVABLE_SLOWDOWN_RULE: W10_WAIVABLE_SLOWDOWN_RULE,
    W10_POLICY_BOUNDARIES: W10_POLICY_BOUNDARIES,
    W10_LIMITATIONS: W10_LIMITATIONS,
    w10DefaultPolicy: w10DefaultPolicy,
    w10StrictPolicy: w10StrictPolicy,
    w10ValidatePolicy: w10ValidatePolicy,
    parseW10PolicyText: parseW10PolicyText,
    w10SerializePolicyJson: w10SerializePolicyJson,
    w10EmptyWaivers: w10EmptyWaivers,
    w10NormalizeWaiversFile: w10NormalizeWaiversFile,
    parseW10WaiversText: parseW10WaiversText,
    w10NormalizeW09Input: w10NormalizeW09Input,
    w10ParseW09InputText: w10ParseW09InputText,
    w10NormalizeRawInputs: w10NormalizeRawInputs,
    w10EvaluateNormalizedInputs: w10EvaluateNormalizedInputs,
    w10EvaluateFromRawInputs: w10EvaluateFromRawInputs,
    w10ValidateGateReport: w10ValidateGateReport,
    parseW10GateReportText: parseW10GateReportText,
    w10SerializeGateReportJson: w10SerializeGateReportJson,
    w10RenderGateReportMarkdown: w10RenderGateReportMarkdown,
    w10GateReportFileNames: w10GateReportFileNames,
    w10BuildSyntheticBundle: w10BuildSyntheticBundle
  };

  root.WorkbenchCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
