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

  var RAW_LINES = Object.freeze(['A', 'R', 'H', 'iOS', 'E', 'M', 'P', 'B']);
  var LINES = Object.freeze(['A', 'R', 'H', 'iOS']);
  var LINE_ALIASES = Object.freeze({ E: 'A', M: 'A', P: 'A', B: 'A' });
  var TASK_STATUSES = Object.freeze(['queued', 'running', 'passed', 'failed', 'blocked']);
  var TEST_STATUSES = Object.freeze(['passed', 'failed', 'running', 'skipped']);
  var LOG_LEVELS = Object.freeze(['error', 'warn', 'info', 'debug']);
  var SOURCES = Object.freeze(['synthetic', 'redacted-local']);
  var DIAGNOSIS_WINDOW_OPTIONS = Object.freeze([5, 10, 15, 30]);
  var DEFAULT_DIAGNOSIS_WINDOW = 5;
  var DIAGNOSIS_LOG_SCOPES = Object.freeze(['filtered', 'task', 'global']);
  var TIMEZONE_RE = /^[A-Za-z0-9_+\-/]{1,64}$/;
  var ISO_TIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,3})?(?:Z|[+-]\d{2}:\d{2})$/;
  var ID_RE = /^[A-Za-z0-9][A-Za-z0-9._-]+$/;

  var ROOT_KEYS = ['schemaVersion', 'meta', 'tasks', 'logs', 'resources'];
  var META_KEYS = ['title', 'source', 'generatedAt', 'timezone', 'note'];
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

  function checkKeys(obj, allowedKeys, path, collector) {
    var i;
    for (i = 0; i < allowedKeys.length; i += 1) {
      if (!hasOwn(obj, allowedKeys[i])) {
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

  function isValidTimeZone(value) {
    if (typeof value !== 'string' || value.length < 1 || value.length > 64 || !TIMEZONE_RE.test(value)) return false;
    try {
      new Intl.DateTimeFormat('zh-CN', { timeZone: value }).format(new Date(0));
      return true;
    } catch (error) {
      return false;
    }
  }

  function validateMeta(raw, collector) {
    if (!isPlainObject(raw)) {
      collector.add('$.meta', '必须是对象。');
      return null;
    }
    checkKeys(raw, META_KEYS, '$.meta', collector);
    var ok = true;
    var copy = {};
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
        collector.add(taskPath + '.line', '线别必须是 A、R、H、iOS，或兼容别名 E、M、P、B（归入 A）。');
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
    var line = f.line === 'all' || includes(LINES, f.line) ? f.line : 'all';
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
    formatDuration: formatDuration
  };

  root.WorkbenchCore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
