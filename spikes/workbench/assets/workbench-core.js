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
    parseRunBatch: parseRunBatch
  };

  root.WorkbenchCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
