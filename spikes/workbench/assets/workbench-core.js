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

  var RAW_LINES = Object.freeze(['A', 'R', 'H', 'iOS', 'E', 'M', 'P', 'B', 'W']);
  var LINES = Object.freeze(['A', 'R', 'H', 'iOS']);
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

  var ROOT_KEYS = ['schemaVersion', 'meta', 'tasks', 'logs', 'resources'];
  var META_KEYS = ['title', 'source', 'generatedAt', 'timezone', 'note'];
  var META_KEYS_OPTIONAL = ['collection', 'monitor'];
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
        collector.add(taskPath + '.line', '线别必须是 A、R、H、iOS、W，或兼容别名 E、M、P、B（归入 A）。');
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

  function validateReferences(taskValidation, logValidation, collector) {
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
          collector.add(taskPath + '.tests[' + j + ']', '状态为 failed 的测试缺少 failure 定位记录。');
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
    validateReferences(taskValidation, logValidation, collector);
    validateCollectionConsistency(meta, taskValidation, sampleOut, collector);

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
    var entries = taskValidation.entries || [];
    var i;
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

  function compareDatasets(baselineDataset, candidateDataset, rawRules) {
    var rules = normalizeCompareRules(rawRules);
    var baseMonitorDataset = isMonitorDataset(baselineDataset);
    var candMonitorDataset = isMonitorDataset(candidateDataset);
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
      if (presence === 'baseline-only') {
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
  var W06_FILTER_LINES = Object.freeze(['all', 'A', 'R', 'H', 'iOS', 'W']);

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
      sampleAliasByIndex: sampleAliasByIndex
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
      if (task.status === 'blocked') {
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
    getW06ReportFileNames: getW06ReportFileNames
  };

  root.WorkbenchCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
