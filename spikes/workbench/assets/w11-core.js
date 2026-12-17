/*
 * W11 自动化工程验证流水线共享核心（浏览器/Node 纯函数，无 I/O）
 * - 版本化计划校验、DAG 拓扑与并发边界；
 * - 执行回执/归档/交付清单/对比的严格白名单校验、确定性序列化与 Markdown 渲染；
 * - 合成演示构造（永不真实通过）；不执行命令、不读写文件、不联网。
 */
(function (root) {
  'use strict';

  var WC = root.WorkbenchCore;
  if (!WC) throw new Error('W11 需要先加载 WorkbenchCore');

  var hasOwn = function (obj, key) { return Object.prototype.hasOwnProperty.call(obj, key); };
  var PLAN_FORMAT = 'u-aetheria-w11-pipeline-plan';
  var PLAN_VERSION = '1.0';
  var RECEIPT_FORMAT = 'u-aetheria-w11-receipt';
  var RECEIPT_VERSION = '1.0';
  var ARCHIVE_FORMAT = 'u-aetheria-w11-archive';
  var ARCHIVE_VERSION = '1.0';
  var CHECKLIST_FORMAT = 'u-aetheria-w11-checklist';
  var CHECKLIST_VERSION = '1.0';
  var COMPARISON_FORMAT = 'u-aetheria-w11-comparison';
  var COMPARISON_VERSION = '1.0';
  var RULES_VERSION = 'w11-rules/1';
  var MAX_CONFIG_BYTES = 128 * 1024;
  var MAX_RECEIPT_BYTES = 4 * 1024 * 1024;
  var MAX_LOG_BYTES = 256 * 1024;
  var MAX_EVENT_COUNT = 500;
  var MAX_TASKS = 12;
  var TASK_TYPES = ['project-local-checks', 'w09-patrol', 'w10-gate', 'redacted-archive', 'delivery-checklist'];
  var TASK_STATUSES = ['pending', 'queued', 'running', 'passed', 'warning', 'check-failed', 'blocked', 'insufficient', 'error', 'timed-out', 'canceled', 'skipped'];
  var SEMANTIC_STATUSES = ['passed', 'warning', 'check-failed', 'blocked', 'insufficient'];
  var TERMINAL_STATUSES = ['passed', 'warning', 'check-failed', 'blocked', 'insufficient', 'error', 'timed-out', 'canceled', 'skipped'];
  var DECISIONS = ['pass', 'warn', 'blocked', 'insufficient', 'error', 'canceled'];
  var DECISION_LABELS = { pass: '通过', warn: '警告', blocked: '阻断', insufficient: '证据不足', error: '执行错误', canceled: '已取消' };
  var EXIT_CODES = { pass: 0, warn: 10, blocked: 20, insufficient: 30, error: 1 };
  var SOURCE_KINDS = ['executed', 'imported', 'internal', 'demo'];
  var EVENT_TYPES = ['run-started', 'task-queued', 'task-started', 'task-attempt-failed', 'task-retry', 'task-finished', 'task-skipped', 'task-restored', 'run-canceled', 'run-finished'];
  var CHECKLIST_STATUSES = ['passed', 'warning', 'failed', 'missing', 'info'];
  var CHECKLIST_OVERALL = ['ready', 'warning', 'not-ready'];
  var ARCHIVE_CODES = ['baseline-collecting', 'cross-commit-baseline'];
  var LIMITATIONS = [
    'W11 是显式前台有界本地编排器：不安装钩子/定时任务、不联网、不发送远端通知、不执行策略外的任意命令。',
    '仅白名单任务可运行：本地检查 synthetic 组、W09 真实 W07 白名单巡检、W10 门禁评估、脱敏归档与交付清单；其他项目线别检查只能通过显式导入既有 summary。',
    '真实 synthetic 组是实际检查，不代表全项目四组齐备；缺组/缺证/脏树/执行错误不会被包装为通过。',
    '报告与回执仅为本地决策与可追溯证据，不是合并、发布或审批权限；合成演示永不产生真实通过或可交付结论。',
    '脱敏日志仅保留有限摘录与摘要哈希，不保存原始日志、路径、环境变量或凭据；无法替代独立人工验收。'
  ];
  var POLICY_BOUNDARIES = [
    '计划配置只允许封闭字段与白名单任务类型；循环依赖、缺失依赖、未知任务、重复标识、越界超时/重试/并发均在启动前拒绝。',
    '输出仅为工作台 evidence 下新目录；禁止覆盖、符号链接越界、受保护命名与任意路径；外部项目检查原件只允许显式配置的仓库外真实父目录。',
    '恢复只接受显式旧运行目录并验证当前完整 HEAD、脏/净状态、配置与输入指纹、既有产物哈希与回读有效性；任何篡改或失效拒绝复用。',
    '取消/超时终止子进程树并清理锁与临时目录；仅临时执行错误可在有限次数内重试，且首次失败保留在尝试历史中；语义失败/缺证/告警绝不重试刷绿。',
    '历史对比要求同流水线/同计划/同规则且证据完整；缺测、跳过、执行错误、不同计划或合成/真实混比均不宣称修复。'
  ];

  function fail(message) { return { ok: false, errors: [{ message: message }] }; }
  function isPlainObject(value) {
    if (value === null || typeof value !== 'object' || Array.isArray(value)) return false;
    if (Object.prototype.toString.call(value) !== '[object Object]') return false;
    var proto = Object.getPrototypeOf(value);
    if (proto === null) return true;
    var ctor = Object.prototype.hasOwnProperty.call(proto, 'constructor') ? proto.constructor : null;
    return typeof ctor === 'function' && ctor.name === 'Object';
  }
  function exactKeys(raw, keys) {
    if (!isPlainObject(raw)) return false;
    var actual = Object.keys(raw);
    if (actual.length !== keys.length) return false;
    for (var i = 0; i < keys.length; i += 1) if (!hasOwn(raw, keys[i])) return false;
    return true;
  }
  function allowedKeys(raw, keys) {
    if (!isPlainObject(raw)) return false;
    var actual = Object.keys(raw);
    for (var i = 0; i < actual.length; i += 1) if (keys.indexOf(actual[i]) === -1) return false;
    return true;
  }
  function isIso(value) {
    if (typeof value !== 'string' || value.length > 40) return false;
    if (!/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$/.test(value)) return false;
    return Number.isFinite(Date.parse(value));
  }
  function isHash64(value) { return typeof value === 'string' && /^[0-9a-f]{64}$/.test(value); }
  function isInt(value, min, max) { return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max; }
  function isNonNegNumber(value, max) { return typeof value === 'number' && Number.isFinite(value) && value >= 0 && value <= max; }
  function safeText(value, maxLen, allowEmpty) {
    if (typeof value !== 'string') return false;
    if (value.length > maxLen) return false;
    if (!allowEmpty && value.length === 0) return false;
    if (value.trim() !== value) return false;
    if (/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(value)) return false;
    if (/[<>\\`\u2028\u2029]/.test(value)) return false;
    if (/[\u4e00-\u9fffA-Za-z0-9\s.,:;!?()[\]{}_+\-=%/·，。；：！？（）【】《》“”‘’%、—–\n]/.test(value) === false) return false;
    if (/(?:^|[\s(（:：=])\/(?:Volumes|Users|private|tmp|etc|Applications|System|Library|var|opt|home|root)(?:\/|\b)/i.test(value)) return false;
    if (/(?:^|[\s(（:：=])\/(?:[^\s/]+\/){2,}/.test(value)) return false;
    if (/[A-Za-z]:[\\/]/.test(value)) return false;
    if (/(?:file|https?|ftp|ssh|data):\/\//i.test(value)) return false;
    if (/(?:^|[\\/])\.\.(?:[\\/]|$)/.test(value)) return false;
    return true;
  }
  function nullableSafeText(value, maxLen) { return value === null || safeText(value, maxLen, false); }
  function token(value, re) { return typeof value === 'string' && re.test(value); }
  function safeIntList(arr, min, max, minVal, maxVal) {
    if (!Array.isArray(arr) || arr.length < min || arr.length > max) return false;
    for (var i = 0; i < arr.length; i += 1) if (!isInt(arr[i], minVal, maxVal)) return false;
    return true;
  }
  function safeJsonValue(value, depth, budget) {
    if (depth > 3) return false;
    if (value === null || typeof value === 'boolean') return true;
    if (typeof value === 'number') return Number.isFinite(value) && Math.abs(value) <= 1e12;
    if (typeof value === 'string') { budget.chars += value.length; return budget.chars <= 4096 && safeText(value, 180, true); }
    if (Array.isArray(value)) {
      if (value.length > 20) return false;
      for (var i = 0; i < value.length; i += 1) if (!safeJsonValue(value[i], depth + 1, budget)) return false;
      return true;
    }
    if (isPlainObject(value)) {
      var keys = Object.keys(value);
      if (keys.length > 24) return false;
      for (var k = 0; k < keys.length; k += 1) {
        if (!/^[a-zA-Z][A-Za-z0-9_-]{0,39}$/.test(keys[k])) return false;
        if (!safeJsonValue(value[keys[k]], depth + 1, budget)) return false;
      }
      return true;
    }
    return false;
  }
  function validateSafeJson(value) { return safeJsonValue(value, 0, { chars: 0 }); }
  function canonical(value) { return WC.canonicalStringify(value); }
  function hash(value) { return WC.w08Sha256(value); }
  function hashCanonical(value) { return hash(canonical(value)); }
  function clone(value) { return JSON.parse(JSON.stringify(value)); }
  function without(obj, key) {
    var out = {};
    Object.keys(obj).forEach(function (k) { if (k !== key) out[k] = obj[k]; });
    return out;
  }

  /* ---------- 计划校验 ---------- */
  function validateTaskConfig(type, raw) {
    if (raw === undefined) raw = {};
    if (!isPlainObject(raw)) return fail('任务 config 必须为对象');
    if (type === 'project-local-checks') {
      if (!allowedKeys(raw, ['source'])) return fail('本地检查任务配置字段无效');
      var source = raw.source === undefined ? 'auto' : raw.source;
      if (['auto', 'run-synthetic', 'import'].indexOf(source) === -1) return fail('本地检查来源无效（仅 auto/run-synthetic/import）');
      return { ok: true, config: { source: source } };
    }
    if (type === 'w09-patrol') {
      if (!allowedKeys(raw, ['runs', 'intervalMs', 'retests', 'roundTimeoutMs', 'from', 'baselineSha'])) return fail('W09 巡检任务配置字段无效');
      var runs = raw.runs === undefined ? 4 : raw.runs;
      var intervalMs = raw.intervalMs === undefined ? 100 : raw.intervalMs;
      var retests = raw.retests === undefined ? 1 : raw.retests;
      var roundTimeoutMs = raw.roundTimeoutMs === undefined ? 30000 : raw.roundTimeoutMs;
      if (!isInt(runs, 1, 8)) return fail('W09 巡检轮次需为 1–8 整数');
      if (!isInt(intervalMs, 100, 600000)) return fail('W09 巡检间隔需为 100–600000 毫秒');
      if (!isInt(retests, 0, 2)) return fail('W09 异常复验次数需为 0–2 整数');
      if (!isInt(roundTimeoutMs, 500, 600000)) return fail('W09 单轮超时需为 500–600000 毫秒');
      var from = raw.from === undefined ? null : raw.from;
      var baselineSha = raw.baselineSha === undefined ? null : raw.baselineSha;
      if (from !== null) {
        if (typeof from !== 'string' || from.length < 1 || from.length > 512 || /[\u0000-\u001f\\]/.test(from)) return fail('W09 延续状态路径参数无效');
        if (from.includes('://') || from.startsWith('~') || from.includes('//')) return fail('W09 延续状态路径不得为 URL/主目录/空段');
        var fromParts = from.split('/');
        for (var fp = 0; fp < fromParts.length; fp += 1) if (fromParts[fp] === '..' || fromParts[fp] === '.') return fail('W09 延续状态路径不得包含相对跳转');
      }
      if (baselineSha !== null) {
        if (typeof baselineSha !== 'string' || (!/^[0-9a-fA-F]{40}$/.test(baselineSha) && !/^[0-9a-fA-F]{64}$/.test(baselineSha))) {
          return fail('W09 显式基线 SHA 需为完整 40/64 位十六进制');
        }
        baselineSha = baselineSha.toLowerCase();
        if (from === null) return fail('显式基线 SHA 必须与既有 W09 状态延续联用');
      }
      if (from === null && runs < 4) return fail('未延续既有状态时 W09 至少需 4 轮（固定 3 轮基线并产生至少 1 次目标主巡检）');
      return { ok: true, config: { runs: runs, intervalMs: intervalMs, retests: retests, roundTimeoutMs: roundTimeoutMs, from: from, baselineSha: baselineSha } };
    }
    if (type === 'w10-gate') {
      if (!allowedKeys(raw, ['mode'])) return fail('W10 门禁任务配置字段无效');
      var mode = raw.mode === undefined ? 'merge' : raw.mode;
      if (mode !== 'precheck' && mode !== 'merge') return fail('W10 门禁模式仅支持 precheck/merge');
      return { ok: true, config: { mode: mode } };
    }
    if (type === 'redacted-archive' || type === 'delivery-checklist') {
      if (!allowedKeys(raw, [])) return fail('归档/清单任务不接受配置字段');
      return { ok: true, config: {} };
    }
    return fail('未知任务类型');
  }

  function validatePlan(raw) {
    if (!isPlainObject(raw)) return fail('W11 计划配置必须为 JSON 对象');
    if (!allowedKeys(raw, ['format', 'formatVersion', 'pipelineId', 'rulesVersion', 'maxConcurrency', 'tasks', 'description'])) return fail('W11 计划包含未知字段');
    if (raw.format !== PLAN_FORMAT || raw.formatVersion !== PLAN_VERSION) return fail('W11 计划格式或版本无效');
    if (raw.rulesVersion !== RULES_VERSION) return fail('W11 计划规则版本无效');
    if (!token(raw.pipelineId, /^[a-z][a-z0-9-]{0,47}$/)) return fail('W11 流水线标识无效（需小写字母/数字/连字符，1–48 字符）');
    if (raw.description !== undefined && !safeText(raw.description, 160, false)) return fail('W11 计划说明文本无效');
    var maxConcurrency = raw.maxConcurrency === undefined ? 1 : raw.maxConcurrency;
    if (!isInt(maxConcurrency, 1, 4)) return fail('maxConcurrency 需为 1–4 整数');
    if (!Array.isArray(raw.tasks) || raw.tasks.length < 1 || raw.tasks.length > MAX_TASKS) return fail('W11 计划任务数需为 1–12');
    var tasks = [];
    var seen = Object.create(null);
    var typeCounts = Object.create(null);
    for (var i = 0; i < raw.tasks.length; i += 1) {
      var item = raw.tasks[i];
      if (!allowedKeys(item, ['id', 'type', 'dependsOn', 'timeoutMs', 'retries', 'config'])) return fail('第 ' + (i + 1) + ' 个任务包含未知字段');
      if (!hasOwn(item, 'id') || !hasOwn(item, 'type')) return fail('第 ' + (i + 1) + ' 个任务缺少必填字段');
      if (!token(item.id, /^[a-z][a-z0-9-]{0,31}$/)) return fail('第 ' + (i + 1) + ' 个任务标识无效');
      if (seen[item.id]) return fail('任务标识重复');
      seen[item.id] = true;
      if (TASK_TYPES.indexOf(item.type) === -1) return fail('未知任务类型');
      typeCounts[item.type] = (typeCounts[item.type] || 0) + 1;
      if (typeCounts[item.type] > 1) return fail('同一白名单任务类型各至多一个');
      var dependsOn = item.dependsOn === undefined ? [] : item.dependsOn;
      if (!Array.isArray(dependsOn) || dependsOn.length > MAX_TASKS) return fail('任务依赖列表无效');
      for (var d = 0; d < dependsOn.length; d += 1) {
        if (!token(dependsOn[d], /^[a-z][a-z0-9-]{0,31}$/)) return fail('任务依赖标识无效');
        if (dependsOn[d] === item.id) return fail('任务不得依赖自身');
        if (dependsOn.indexOf(dependsOn[d]) !== d) return fail('任务依赖重复');
      }
      var timeoutMs = item.timeoutMs === undefined ? 120000 : item.timeoutMs;
      if (!isInt(timeoutMs, 100, 3600000)) return fail('任务超时需为 100–3600000 毫秒整数');
      var retries = item.retries === undefined ? 0 : item.retries;
      if (!isInt(retries, 0, 2)) return fail('任务重试次数需为 0–2 整数');
      var cfg = validateTaskConfig(item.type, item.config === undefined ? {} : item.config);
      if (!cfg.ok) return cfg;
      tasks.push({ id: item.id, type: item.type, dependsOn: dependsOn.slice(), timeoutMs: timeoutMs, retries: retries, config: cfg.config });
    }
    for (var j = 0; j < tasks.length; j += 1) {
      for (var k = 0; k < tasks[j].dependsOn.length; k += 1) {
        if (!seen[tasks[j].dependsOn[k]]) return fail('任务依赖不存在');
      }
    }
    // Kahn 拓扑，保持配置顺序确定性
    var index = Object.create(null);
    tasks.forEach(function (task, idx) { index[task.id] = idx; });
    var indeg = Object.create(null);
    var outgoing = Object.create(null);
    tasks.forEach(function (task) { indeg[task.id] = 0; outgoing[task.id] = []; });
    tasks.forEach(function (task) { task.dependsOn.forEach(function (dep) { indeg[task.id] += 1; outgoing[dep].push(task.id); }); });
    var order = [];
    var ready = tasks.filter(function (task) { return indeg[task.id] === 0; }).map(function (task) { return task.id; });
    while (ready.length) {
      ready.sort(function (a, b) { return index[a] - index[b]; });
      var current = ready.shift();
      order.push(current);
      outgoing[current].forEach(function (next) {
        indeg[next] -= 1;
        if (indeg[next] === 0) ready.push(next);
      });
    }
    if (order.length !== tasks.length) return fail('任务依赖存在循环');
    var layers = Object.create(null);
    order.forEach(function (id) {
      var task = tasks[index[id]];
      var layer = 0;
      task.dependsOn.forEach(function (dep) { layer = Math.max(layer, layers[dep] + 1); });
      layers[id] = layer;
    });
    var normalized = {
      format: PLAN_FORMAT, formatVersion: PLAN_VERSION, pipelineId: raw.pipelineId,
      rulesVersion: RULES_VERSION, maxConcurrency: maxConcurrency, tasks: tasks
    };
    if (raw.description !== undefined) normalized.description = raw.description;
    var planFingerprint = hashCanonical({ rulesVersion: RULES_VERSION, pipelineId: raw.pipelineId, maxConcurrency: maxConcurrency, tasks: tasks });
    return {
      ok: true,
      plan: {
        format: PLAN_FORMAT, formatVersion: PLAN_VERSION, pipelineId: raw.pipelineId,
        rulesVersion: RULES_VERSION, maxConcurrency: maxConcurrency, description: raw.description || null,
        tasks: tasks, topologicalOrder: order, layers: layers,
        planFingerprint: planFingerprint
      }
    };
  }

  function createDefaultPlan() {
    return {
      format: PLAN_FORMAT, formatVersion: PLAN_VERSION, pipelineId: 'w11-local-pipeline',
      rulesVersion: RULES_VERSION, maxConcurrency: 1,
      description: '一条本地命令：本地检查 synthetic → W09 真实巡检 → W10 门禁 → 脱敏归档 → 交付清单',
      tasks: [
        { id: 'local-checks', type: 'project-local-checks', dependsOn: [], timeoutMs: 120000, retries: 0, config: { source: 'auto' } },
        { id: 'patrol', type: 'w09-patrol', dependsOn: [], timeoutMs: 120000, retries: 0, config: { runs: 4, intervalMs: 100, retests: 1, roundTimeoutMs: 30000 } },
        { id: 'gate', type: 'w10-gate', dependsOn: ['local-checks', 'patrol'], timeoutMs: 60000, retries: 0, config: { mode: 'merge' } },
        { id: 'archive', type: 'redacted-archive', dependsOn: ['local-checks', 'patrol', 'gate'], timeoutMs: 30000, retries: 0, config: {} },
        { id: 'checklist', type: 'delivery-checklist', dependsOn: ['archive'], timeoutMs: 30000, retries: 0, config: {} }
      ]
    };
  }

  /* ---------- 清单 ---------- */
  function checklistSummary(items) {
    var s = { passed: 0, warning: 0, failed: 0, missing: 0, info: 0, requiredFailed: 0, requiredMissing: 0 };
    items.forEach(function (item) {
      var key = item.status === 'warning' ? 'warning' : (item.status === 'failed' ? 'failed' : (item.status === 'missing' ? 'missing' : (item.status === 'info' ? 'info' : 'passed')));
      s[key] += 1;
      if (item.required && (item.status === 'failed' || item.status === 'missing')) s[key === 'failed' ? 'requiredFailed' : 'requiredMissing'] += 1;
    });
    return s;
  }
  function validateChecklist(raw) {
    if (!exactKeys(raw, ['format', 'formatVersion', 'generatedAt', 'runId', 'pipelineId', 'status', 'deliveryReady', 'summary', 'items', 'limitations', 'checklistFingerprint'])) return fail('W11 交付清单字段无效');
    if (raw.format !== CHECKLIST_FORMAT || raw.formatVersion !== CHECKLIST_VERSION) return fail('W11 交付清单格式或版本无效');
    if (!isIso(raw.generatedAt)) return fail('W11 交付清单时间无效');
    if (!token(raw.runId, /^w11-[a-z0-9-]{6,64}$/)) return fail('W11 交付清单运行标识无效');
    if (!token(raw.pipelineId, /^[a-z][a-z0-9-]{0,47}$/)) return fail('W11 交付清单流水线标识无效');
    if (CHECKLIST_OVERALL.indexOf(raw.status) === -1) return fail('W11 交付清单状态无效');
    if (typeof raw.deliveryReady !== 'boolean') return fail('W11 交付标记无效');
    if (!Array.isArray(raw.items) || raw.items.length < 1 || raw.items.length > 16) return fail('W11 交付清单条目数量无效');
    var ids = Object.create(null);
    for (var i = 0; i < raw.items.length; i += 1) {
      var item = raw.items[i];
      if (!exactKeys(item, ['id', 'title', 'status', 'required', 'detail', 'evidenceRefs'])) return fail('W11 交付清单条目字段无效');
      if (!token(item.id, /^[a-z][a-z0-9-]{0,41}$/) || ids[item.id]) return fail('W11 交付清单条目标识无效');
      ids[item.id] = true;
      if (!safeText(item.title, 120, false) || !safeText(item.detail, 500, false)) return fail('W11 交付清单条目文本无效');
      if (CHECKLIST_STATUSES.indexOf(item.status) === -1) return fail('W11 交付清单条目状态无效');
      if (typeof item.required !== 'boolean') return fail('W11 交付清单条目必选标记无效');
      if (!Array.isArray(item.evidenceRefs) || item.evidenceRefs.length > 8) return fail('W11 交付清单证据引用无效');
      for (var r = 0; r < item.evidenceRefs.length; r += 1) {
        if (!token(item.evidenceRefs[r], /^[a-z0-9][a-z0-9._:-]{0,63}$/)) return fail('W11 交付清单证据引用标识无效');
      }
    }
    if (!exactKeys(raw.summary, ['passed', 'warning', 'failed', 'missing', 'info', 'requiredFailed', 'requiredMissing'])) return fail('W11 交付清单摘要字段无效');
    var computed = checklistSummary(raw.items);
    var keys = Object.keys(computed);
    for (var s = 0; s < keys.length; s += 1) {
      if (!isInt(raw.summary[keys[s]], 0, 100) || raw.summary[keys[s]] !== computed[keys[s]]) return fail('W11 交付清单摘要与条目不一致');
    }
    if (!Array.isArray(raw.limitations) || raw.limitations.length > 8) return fail('W11 交付清单限制列表无效');
    for (var l = 0; l < raw.limitations.length; l += 1) {
      if (!safeText(raw.limitations[l], 240, false)) return fail('W11 交付清单限制文本无效');
    }
    var expectedReady = raw.status === 'ready' && raw.items.every(function (it) { return !it.required || it.status === 'passed'; });
    if (raw.deliveryReady !== expectedReady) return fail('W11 交付就绪标记与条目不一致');
    if (!isHash64(raw.checklistFingerprint)) return fail('W11 交付清单指纹无效');
    if (hashCanonical(without(raw, 'checklistFingerprint')) !== raw.checklistFingerprint) return fail('W11 交付清单指纹不匹配');
    return { ok: true, checklist: raw };
  }
  function finalizeChecklist(raw) {
    var obj = clone(raw);
    obj.summary = checklistSummary(obj.items);
    obj.deliveryReady = obj.status === 'ready' && obj.items.every(function (it) { return !it.required || it.status === 'passed'; });
    obj.checklistFingerprint = hashCanonical(without(obj, 'checklistFingerprint'));
    return obj;
  }

  /* ---------- 归档 ---------- */
  function validateGitObject(git) {
    if (!isPlainObject(git)) return false;
    var keys = Object.keys(git);
    if (keys.length !== 2 && keys.length !== 3) return false;
    if (!Object.prototype.hasOwnProperty.call(git, 'head') || !Object.prototype.hasOwnProperty.call(git, 'dirty')) return false;
    if (keys.length === 3 && !Object.prototype.hasOwnProperty.call(git, 'digest')) return false;
    if (typeof git.head !== 'string' || !/^[0-9a-f]{40}$/.test(git.head) || typeof git.dirty !== 'boolean') return false;
    if (Object.prototype.hasOwnProperty.call(git, 'digest') && !isHash64(git.digest)) return false;
    return true;
  }
  function validateArchive(raw) {
    if (!exactKeys(raw, ['format', 'formatVersion', 'rulesVersion', 'syntheticDemo', 'generatedAt', 'runId', 'pipelineId', 'configFingerprint', 'planFingerprint', 'git', 'summary', 'tasks', 'evidence', 'evidenceFingerprint', 'limitations', 'archiveFingerprint'])) return fail('W11 归档字段无效');
    if (raw.format !== ARCHIVE_FORMAT || raw.formatVersion !== ARCHIVE_VERSION || raw.rulesVersion !== RULES_VERSION) return fail('W11 归档格式或版本无效');
    if (typeof raw.syntheticDemo !== 'boolean') return fail('W11 归档来源标记无效');
    if (!isIso(raw.generatedAt)) return fail('W11 归档时间无效');
    if (!token(raw.runId, /^w11-[a-z0-9-]{6,64}$/) || !token(raw.pipelineId, /^[a-z][a-z0-9-]{0,47}$/)) return fail('W11 归档标识无效');
    if (!isHash64(raw.configFingerprint) || !isHash64(raw.planFingerprint)) return fail('W11 归档指纹无效');
    if (!validateGitObject(raw.git)) return fail('W11 归档 Git 状态无效');
    if (!exactKeys(raw.summary, ['taskCount', 'decision', 'gateDecision', 'gateExitCode', 'checklistStatus', 'deliveryReady'])) return fail('W11 归档摘要字段无效');
    if (!isInt(raw.summary.taskCount, 1, MAX_TASKS) || DECISIONS.indexOf(raw.summary.decision) === -1 || raw.summary.decision === 'error' || raw.summary.decision === 'canceled') return fail('W11 归档摘要无效');
    if (raw.summary.gateDecision !== null && ['pass', 'warn', 'blocked', 'insufficient'].indexOf(raw.summary.gateDecision) === -1) return fail('W11 归档门禁摘要无效');
    if (raw.summary.gateDecision === null ? raw.summary.gateExitCode !== null : !isInt(raw.summary.gateExitCode, 0, 30) || raw.summary.gateExitCode !== EXIT_CODES[raw.summary.gateDecision]) return fail('W11 归档门禁退出码无效');
    if (raw.summary.checklistStatus !== null && CHECKLIST_OVERALL.indexOf(raw.summary.checklistStatus) === -1) return fail('W11 归档清单摘要无效');
    if (typeof raw.summary.deliveryReady !== 'boolean' || raw.summary.deliveryReady) return fail('W11 归档不得宣称交付就绪');
    if (raw.syntheticDemo && raw.summary.decision === 'pass') return fail('W11 合成演示归档不得真实通过');
    if (!Array.isArray(raw.tasks) || raw.tasks.length !== raw.summary.taskCount) return fail('W11 归档任务列表无效');
    for (var i = 0; i < raw.tasks.length; i += 1) {
      var t = raw.tasks[i];
      if (!exactKeys(t, ['id', 'type', 'status', 'exitCode', 'durationMs', 'retryCount', 'restored', 'reasonCodes']) || !token(t.id, /^[a-z][a-z0-9-]{0,31}$/) || TASK_TYPES.indexOf(t.type) === -1 || TERMINAL_STATUSES.indexOf(t.status) === -1 || (t.exitCode !== null && !isInt(t.exitCode, -32768, 32767)) || (t.durationMs !== null && !isNonNegNumber(t.durationMs, 86400000)) || !isInt(t.retryCount, 0, 2) || typeof t.restored !== 'boolean' || !Array.isArray(t.reasonCodes) || t.reasonCodes.length > 8) return fail('W11 归档任务摘要无效');
      for (var r = 0; r < t.reasonCodes.length; r += 1) if (!token(t.reasonCodes[r], /^[a-z][a-z0-9-]{1,48}$/)) return fail('W11 归档任务原因码无效');
    }
    if (!isPlainObject(raw.evidence) || !exactKeys(raw.evidence, ['localSummary', 'w09Report', 'w10Report'])) return fail('W11 归档证据字段无效');
    if (!isHash64(raw.evidenceFingerprint) || hashCanonical(raw.evidence) !== raw.evidenceFingerprint) return fail('W11 归档证据指纹不匹配');
    if (!validateEmbeddedEvidence(raw.evidence, raw.git, raw.syntheticDemo).ok) return fail('W11 归档内嵌证据校验未通过');
    if (!Array.isArray(raw.limitations) || raw.limitations.length > 8) return fail('W11 归档限制列表无效');
    for (var l = 0; l < raw.limitations.length; l += 1) if (!safeText(raw.limitations[l], 240, false)) return fail('W11 归档限制文本无效');
    if (!isHash64(raw.archiveFingerprint) || hashCanonical(without(raw, 'archiveFingerprint')) !== raw.archiveFingerprint) return fail('W11 归档指纹不匹配');
    return { ok: true, archive: raw };
  }
  function finalizeArchive(raw) {
    var obj = clone(raw);
    obj.evidenceFingerprint = hashCanonical(obj.evidence);
    obj.archiveFingerprint = hashCanonical(without(obj, 'archiveFingerprint'));
    return obj;
  }

  /* ---------- 内嵌证据 ---------- */
  function validateEmbeddedEvidence(evidence, git, syntheticDemo) {
    if (!exactKeys(evidence, ['localSummary', 'w09Report', 'w10Report'])) return fail('W11 内嵌证据字段无效');
    if (evidence.localSummary !== null) {
      if (!isPlainObject(evidence.localSummary)) return fail('W11 内嵌本地摘要无效');
      var ls = WC.parseW08LocalChecksSummaryText(JSON.stringify(evidence.localSummary));
      if (!ls.ok) return fail('W11 内嵌本地摘要回读校验未通过');
      if (syntheticDemo ? evidence.localSummary.w08_synthetic_demo !== true : evidence.localSummary.w08_synthetic_demo === true) return fail('W11 内嵌本地摘要来源隔离校验失败');
    }
    if (evidence.w09Report !== null) {
      if (!isPlainObject(evidence.w09Report)) return fail('W11 内嵌 W09 报告无效');
      var w9 = WC.parseW09DailyReportText(JSON.stringify(evidence.w09Report));
      if (!w9.ok) return fail('W11 内嵌 W09 报告回读校验未通过');
      if (syntheticDemo ? evidence.w09Report.synthetic !== true : evidence.w09Report.synthetic !== false) return fail('W11 内嵌 W09 报告来源隔离校验失败');
      if (!syntheticDemo) {
        var hasCurrent = Array.isArray(evidence.w09Report.runs) && evidence.w09Report.runs.some(function (r) {
          return r && r.version && r.version.gitCommit === git.head && r.version.gitDirty === git.dirty;
        });
        if (!hasCurrent) return fail('W11 内嵌 W09 报告未绑定当前完整提交/脏状态');
      }
    }
    if (evidence.w10Report !== null) {
      if (!isPlainObject(evidence.w10Report)) return fail('W11 内嵌 W10 报告无效');
      var w10 = WC.parseW10GateReportText(JSON.stringify(evidence.w10Report));
      if (!w10.ok) return fail('W11 内嵌 W10 报告回读校验未通过');
      if (evidence.w10Report.targetCommit !== git.head) return fail('W11 内嵌 W10 目标提交与回执 Git 状态不一致');
      if (!syntheticDemo) {
        if (Array.isArray(evidence.w10Report.findings) && evidence.w10Report.findings.some(function (f) {
          return f && (f.ruleId === 'LOCAL-SUMMARY-SYNTHETIC' || f.ruleId === 'W09-SYNTHETIC-DEMO');
        })) return fail('W11 真实回执不得内嵌合成演示证据');
      } else if (!Array.isArray(evidence.w10Report.findings)) return fail('W11 演示 W10 报告结构无效');
    }
    return { ok: true };
  }

  /* ---------- 回执 ---------- */
  function validateReceipt(raw) {
    if (!exactKeys(raw, ['format', 'formatVersion', 'rulesVersion', 'receiptKind', 'syntheticDemo', 'localAdviceOnly', 'mergeAuthority', 'notice', 'generatedAt', 'runId', 'pipelineId', 'pipelineStatus', 'decision', 'decisionLabel', 'exitCode', 'configFingerprint', 'planFingerprint', 'restoredFromRunId', 'git', 'timing', 'limits', 'summary', 'tasks', 'events', 'evidence', 'evidenceFingerprint', 'inputs', 'archive', 'checklist', 'limitations', 'policyBoundaries', 'receiptFingerprint'])) return fail('W11 回执字段无效');
    if (raw.format !== RECEIPT_FORMAT || raw.formatVersion !== RECEIPT_VERSION || raw.rulesVersion !== RULES_VERSION) return fail('W11 回执格式或版本无效');
    if (typeof raw.syntheticDemo !== 'boolean' || raw.receiptKind !== (raw.syntheticDemo ? 'synthetic-demo' : 'run')) return fail('W11 回执来源类型无效');
    if (raw.localAdviceOnly !== true || raw.mergeAuthority !== 'not-granted') return fail('W11 回执不得授予合并权限');
    if (!safeText(raw.notice, 240, false) || !isIso(raw.generatedAt)) return fail('W11 回执声明或时间无效');
    if (!token(raw.runId, /^w11-[a-z0-9-]{6,64}$/) || !token(raw.pipelineId, /^[a-z][a-z0-9-]{0,47}$/)) return fail('W11 回执标识无效');
    if (['completed', 'failed', 'canceled'].indexOf(raw.pipelineStatus) === -1 || DECISIONS.indexOf(raw.decision) === -1) return fail('W11 回执状态或决策无效');
    if (raw.decisionLabel !== DECISION_LABELS[raw.decision]) return fail('W11 回执决策标签不一致');
    if (raw.decision === 'canceled') {
      if (raw.pipelineStatus !== 'canceled' || (raw.exitCode !== 130 && raw.exitCode !== 143)) return fail('W11 取消回执退出码或状态不一致');
    } else if (raw.decision === 'error') {
      if (raw.pipelineStatus !== 'failed' || raw.exitCode !== 1) return fail('W11 执行错误回执退出码或状态不一致');
    } else if (raw.pipelineStatus !== 'completed' || raw.exitCode !== EXIT_CODES[raw.decision]) return fail('W11 回执退出码或状态不一致');
    if (!isHash64(raw.configFingerprint) || !isHash64(raw.planFingerprint)) return fail('W11 回执指纹无效');
    if (raw.restoredFromRunId !== null && !token(raw.restoredFromRunId, /^w11-[a-z0-9-]{6,64}$/)) return fail('W11 恢复来源标识无效');
    if (!validateGitObject(raw.git)) return fail('W11 回执 Git 状态无效');
    if (!exactKeys(raw.timing, ['startedAt', 'finishedAt', 'durationMs']) || !isIso(raw.timing.startedAt) || !isIso(raw.timing.finishedAt) || !isNonNegNumber(raw.timing.durationMs, 7 * 86400000)) return fail('W11 回执计时无效');
    if (Date.parse(raw.timing.finishedAt) < Date.parse(raw.timing.startedAt)) return fail('W11 回执计时顺序无效');
    if (!exactKeys(raw.limits, ['maxConcurrency', 'taskCount']) || !isInt(raw.limits.maxConcurrency, 1, 4) || !isInt(raw.limits.taskCount, 1, MAX_TASKS)) return fail('W11 回执限制摘要无效');
    if (!Array.isArray(raw.tasks) || raw.tasks.length !== raw.limits.taskCount || raw.tasks.length > MAX_TASKS) return fail('W11 回执任务列表无效');
    var taskMap = Object.create(null);
    var taskCounts = { passed: 0, warning: 0, 'check-failed': 0, blocked: 0, insufficient: 0, error: 0, 'timed-out': 0, canceled: 0, skipped: 0 };
    var retryTotal = 0;
    var restoredCount = 0;
    var gateTask = null;
    var archiveTask = null;
    var checklistTask = null;
    for (var i = 0; i < raw.tasks.length; i += 1) {
      var task = raw.tasks[i];
      if (!exactKeys(task, ['id', 'type', 'dependsOn', 'status', 'exitCode', 'durationMs', 'startedAt', 'finishedAt', 'source', 'attempts', 'retryCount', 'restored', 'restoredFromRunId', 'skipReason', 'diagnosis', 'reasonCodes', 'outputs', 'evidenceRefs'])) return fail('W11 回执任务字段无效');
      if (!token(task.id, /^[a-z][a-z0-9-]{0,31}$/) || taskMap[task.id]) return fail('W11 回执任务标识无效');
      taskMap[task.id] = task;
      if (TASK_TYPES.indexOf(task.type) === -1) return fail('W11 回执任务类型无效');
      if (TERMINAL_STATUSES.indexOf(task.status) === -1) return fail('W11 回执任务状态必须为终态');
      if (task.exitCode !== null && !isInt(task.exitCode, -32768, 32767)) return fail('W11 回执任务退出码无效');
      if (task.durationMs !== null && !isNonNegNumber(task.durationMs, 7 * 86400000)) return fail('W11 回执任务耗时无效');
      if ((task.startedAt !== null && !isIso(task.startedAt)) || (task.finishedAt !== null && !isIso(task.finishedAt))) return fail('W11 回执任务时间无效');
      if (task.startedAt !== null && task.finishedAt !== null && Date.parse(task.finishedAt) < Date.parse(task.startedAt)) return fail('W11 回执任务时间顺序无效');
      if (SOURCE_KINDS.indexOf(task.source) === -1) return fail('W11 回执任务来源无效');
      if (raw.syntheticDemo ? task.source !== 'demo' : task.source === 'demo') return fail('W11 回执任务来源隔离校验失败');
      if (!Array.isArray(task.dependsOn) || task.dependsOn.length > MAX_TASKS) return fail('W11 回执任务依赖无效');
      if (!Array.isArray(task.reasonCodes) || task.reasonCodes.length > 8) return fail('W11 回执任务原因码无效');
      for (var d = 0; d < task.dependsOn.length; d += 1) if (!token(task.dependsOn[d], /^[a-z][a-z0-9-]{0,31}$/) || task.dependsOn[d] === task.id) return fail('W11 回执任务依赖无效');
      for (var r = 0; r < task.reasonCodes.length; r += 1) if (!token(task.reasonCodes[r], /^[a-z][a-z0-9-]{1,48}$/)) return fail('W11 回执任务原因码格式无效');
      if (typeof task.restored !== 'boolean') return fail('W11 回执任务恢复标记无效');
      if (task.restored) {
        if (!token(task.restoredFromRunId, /^w11-[a-z0-9-]{6,64}$/) || SEMANTIC_STATUSES.indexOf(task.status) === -1) return fail('W11 回执恢复任务状态或来源无效');
        restoredCount += 1;
      } else if (task.restoredFromRunId !== null) return fail('W11 回执非恢复任务来源无效');
      if (!nullableSafeText(task.skipReason, 160) || !nullableSafeText(task.diagnosis, 240)) return fail('W11 回执任务诊断文本无效');
      if (task.status === 'skipped' ? (task.skipReason === null || task.diagnosis !== null) : (task.skipReason !== null)) return fail('W11 回执跳过原因不一致');
      if (!validateSafeJson(task.outputs)) return fail('W11 回执任务输出字段无效');
      if (!Array.isArray(task.evidenceRefs) || task.evidenceRefs.length > 12) return fail('W11 回执任务证据引用无效');
      for (var er = 0; er < task.evidenceRefs.length; er += 1) {
        var ref = task.evidenceRefs[er];
        if (!exactKeys(ref, ['alias', 'kind', 'ref', 'sha256', 'bytes'])) return fail('W11 回执证据引用字段无效');
        if (!token(ref.alias, /^[a-z0-9][a-z0-9._:-]{0,63}$/)) return fail('W11 回执证据引用别名无效');
        if (['local-summary', 'w09-report', 'w09-state', 'w09-markdown', 'w10-report', 'w10-markdown', 'archive', 'checklist', 'checklist-markdown', 'log', 'input'].indexOf(ref.kind) === -1) return fail('W11 回执证据引用类型无效');
        if (!token(ref.ref, /^(?:artifacts|logs|inputs|evidence)\/[A-Za-z0-9._\/-]+$/) || ref.ref.includes('..') || ref.ref.includes('//')) return fail('W11 回执证据引用路径无效');
        if (!isHash64(ref.sha256) || !isInt(ref.bytes, 0, MAX_RECEIPT_BYTES)) return fail('W11 回执证据引用指纹无效');
      }
      if (!Array.isArray(task.attempts) || task.attempts.length > 3) return fail('W11 回执尝试列表无效');
      if (SEMANTIC_STATUSES.indexOf(task.status) !== -1 || ['error', 'timed-out', 'canceled'].indexOf(task.status) !== -1) {
        if (task.attempts.length < 1) return fail('W11 回执任务缺少尝试记录');
      }
      if (task.skipReason !== null && task.attempts.length !== 0) return fail('W11 回执跳过任务不得含尝试记录');
      for (var a = 0; a < task.attempts.length; a += 1) {
        var at = task.attempts[a];
        if (!exactKeys(at, ['attempt', 'kind', 'status', 'exitCode', 'transient', 'durationMs', 'startedAt', 'finishedAt', 'diagnosis', 'logAlias', 'logSha256', 'logBytes', 'logExcerpt'])) return fail('W11 回执尝试字段无效');
        if (!isInt(at.attempt, 1, 3) || at.attempt !== a + 1) return fail('W11 回执尝试序号无效');
        if (['process', 'import', 'internal', 'restored', 'demo'].indexOf(at.kind) === -1 || TASK_STATUSES.indexOf(at.status) === -1 || at.status === 'pending' || at.status === 'queued' || at.status === 'running' || at.status === 'skipped') return fail('W11 回执尝试类型或状态无效');
        if (at.exitCode !== null && !isInt(at.exitCode, -32768, 32767)) return fail('W11 回执尝试退出码无效');
        if (typeof at.transient !== 'boolean') return fail('W11 回执尝试临时错误标记无效');
        if (at.durationMs !== null && !isNonNegNumber(at.durationMs, 7 * 86400000)) return fail('W11 回执尝试耗时无效');
        if (!isIso(at.startedAt) || (at.finishedAt !== null && !isIso(at.finishedAt))) return fail('W11 回执尝试时间无效');
        if (at.finishedAt !== null && Date.parse(at.finishedAt) < Date.parse(at.startedAt)) return fail('W11 回执尝试时间顺序无效');
        if (!nullableSafeText(at.diagnosis, 240)) return fail('W11 回执尝试诊断文本无效');
        if (at.logAlias === null) {
          if (at.logSha256 !== null || at.logBytes !== null || at.logExcerpt !== null) return fail('W11 回执尝试日志字段不一致');
        } else {
          if (!token(at.logAlias, /^[a-z0-9][a-z0-9._-]{0,63}$/) || !isHash64(at.logSha256) || !isInt(at.logBytes, 0, MAX_LOG_BYTES) || !safeText(at.logExcerpt, 1200, true)) return fail('W11 回执尝试日志摘要无效');
        }
        if (!task.restored && at.kind === 'restored') return fail('W11 回执恢复尝试来源不一致');
        if (raw.syntheticDemo ? at.kind !== 'demo' : at.kind === 'demo') return fail('W11 回执尝试来源隔离失败');
      }
      if (!isInt(task.retryCount, 0, 2) || task.retryCount !== Math.max(0, task.attempts.length - 1)) return fail('W11 回执重试计数无效');
      retryTotal += task.retryCount;
      if (task.status === 'passed') taskCounts.passed += 1;
      else if (task.status === 'warning') taskCounts.warning += 1;
      else if (task.status === 'check-failed') taskCounts['check-failed'] += 1;
      else if (task.status === 'blocked') taskCounts.blocked += 1;
      else if (task.status === 'insufficient') taskCounts.insufficient += 1;
      else if (task.status === 'error') taskCounts.error += 1;
      else if (task.status === 'timed-out') taskCounts['timed-out'] += 1;
      else if (task.status === 'canceled') taskCounts.canceled += 1;
      else if (task.status === 'skipped') taskCounts.skipped += 1;
      if (task.type === 'w10-gate') gateTask = task;
      if (task.type === 'redacted-archive') archiveTask = task;
      if (task.type === 'delivery-checklist') checklistTask = task;
    }
    for (var t = 0; t < raw.tasks.length; t += 1) {
      for (var dep = 0; dep < raw.tasks[t].dependsOn.length; dep += 1) {
        if (!taskMap[raw.tasks[t].dependsOn[dep]]) return fail('W11 回执任务依赖不存在');
      }
    }
    // 依赖环检测
    var indeg = Object.create(null);
    var outgoing = Object.create(null);
    raw.tasks.forEach(function (task) { indeg[task.id] = task.dependsOn.length; outgoing[task.id] = []; });
    raw.tasks.forEach(function (task) { task.dependsOn.forEach(function (dep) { outgoing[dep].push(task.id); }); });
    var queue = raw.tasks.filter(function (task) { return indeg[task.id] === 0; }).map(function (task) { return task.id; });
    var visited = 0;
    while (queue.length) {
      var cur = queue.shift(); visited += 1;
      outgoing[cur].forEach(function (n) { indeg[n] -= 1; if (indeg[n] === 0) queue.push(n); });
    }
    if (visited !== raw.tasks.length) return fail('W11 回执任务依赖存在循环');
    if (!exactKeys(raw.summary, ['tasksTotal', 'passed', 'warning', 'checkFailed', 'insufficient', 'blocked', 'error', 'timedOut', 'canceled', 'skipped', 'restored', 'retries', 'eventsCount', 'gateDecision', 'gateExitCode', 'checklistStatus', 'deliveryReady', 'archivePresent'])) return fail('W11 回执摘要字段无效');
    var sm = raw.summary;
    if (sm.tasksTotal !== raw.tasks.length || sm.passed !== taskCounts.passed || sm.warning !== taskCounts.warning || sm.checkFailed !== taskCounts['check-failed'] || sm.insufficient !== taskCounts.insufficient || sm.blocked !== taskCounts.blocked || sm.error !== taskCounts.error || sm.timedOut !== taskCounts['timed-out'] || sm.canceled !== taskCounts.canceled || sm.skipped !== taskCounts.skipped || sm.restored !== restoredCount || sm.retries !== retryTotal) return fail('W11 回执摘要任务计数不一致');
    if (!isInt(sm.eventsCount, 1, MAX_EVENT_COUNT) || !Array.isArray(raw.events) || raw.events.length !== sm.eventsCount) return fail('W11 回执事件数量不一致');
    for (var e = 0; e < raw.events.length; e += 1) {
      var ev = raw.events[e];
      if (!exactKeys(ev, ['seq', 'at', 'runId', 'type', 'taskId', 'attempt', 'status', 'exitCode', 'durationMs', 'reason', 'detail'])) return fail('W11 回执事件字段无效');
      if (!isInt(ev.seq, 1, MAX_EVENT_COUNT) || ev.seq !== e + 1 || !isIso(ev.at) || ev.runId !== raw.runId || EVENT_TYPES.indexOf(ev.type) === -1) return fail('W11 回执事件顺序或类型无效');
      if (ev.taskId !== null && !token(ev.taskId, /^[a-z][a-z0-9-]{0,31}$/)) return fail('W11 回执事件任务标识无效');
      if (ev.attempt !== null && !isInt(ev.attempt, 1, 3)) return fail('W11 回执事件尝试序号无效');
      if (ev.status !== null && TERMINAL_STATUSES.concat(['running', 'pending', 'queued', 'completed', 'failed', 'canceled']).indexOf(ev.status) === -1) return fail('W11 回执事件状态无效');
      if (ev.exitCode !== null && !isInt(ev.exitCode, -32768, 32767)) return fail('W11 回执事件退出码无效');
      if (ev.durationMs !== null && !isNonNegNumber(ev.durationMs, 7 * 86400000)) return fail('W11 回执事件耗时无效');
      if (!nullableSafeText(ev.reason, 160) || !nullableSafeText(ev.detail, 240)) return fail('W11 回执事件文本无效');
    }
    if (raw.events[0].type !== 'run-started' || raw.events[raw.events.length - 1].type !== 'run-finished') return fail('W11 回执事件起止无效');
    if (!isPlainObject(raw.evidence) || !isHash64(raw.evidenceFingerprint) || hashCanonical(raw.evidence) !== raw.evidenceFingerprint) return fail('W11 回执证据指纹不匹配');
    if (!validateEmbeddedEvidence(raw.evidence, raw.git, raw.syntheticDemo).ok) return fail('W11 回执内嵌证据校验未通过');
    if (!Array.isArray(raw.inputs) || raw.inputs.length > 16) return fail('W11 回执输入列表无效');
    var inputAliases = Object.create(null);
    for (var ii = 0; ii < raw.inputs.length; ii += 1) {
      var inp = raw.inputs[ii];
      if (!exactKeys(inp, ['alias', 'kind', 'sha256', 'bytes', 'valid'])) return fail('W11 回执输入字段无效');
      if (!token(inp.alias, /^[a-z][a-z0-9-]{0,31}$/) || inputAliases[inp.alias]) return fail('W11 回执输入别名无效');
      inputAliases[inp.alias] = true;
      if (['local-summary', 'w09-state', 'policy', 'waivers', 'previous-report'].indexOf(inp.kind) === -1) return fail('W11 回执输入类型无效');
      if (!isHash64(inp.sha256) || !isInt(inp.bytes, 0, 8 * 1024 * 1024) || inp.valid !== true) return fail('W11 回执输入指纹无效');
    }
    if (!exactKeys(raw.archive, ['present', 'alias', 'ref', 'sha256', 'bytes', 'formatVersion'])) return fail('W11 回执归档字段无效');
    if (raw.archive.present) {
      if (!token(raw.archive.alias, /^[a-z0-9][a-z0-9._:-]{0,63}$/) || !token(raw.archive.ref, /^artifacts\/archive\/[A-Za-z0-9._-]+\.json$/) || !isHash64(raw.archive.sha256) || !isInt(raw.archive.bytes, 1, MAX_RECEIPT_BYTES) || raw.archive.formatVersion !== ARCHIVE_VERSION) return fail('W11 回执归档引用无效');
    } else if (raw.archive.alias !== null || raw.archive.ref !== null || raw.archive.sha256 !== null || raw.archive.bytes !== null || raw.archive.formatVersion !== null) return fail('W11 回执归档引用不一致');
    if (Boolean(archiveTask && archiveTask.status === 'passed') !== raw.archive.present) return fail('W11 回执归档任务与归档引用不一致');
    if (raw.checklist !== null) {
      var cl = validateChecklist(raw.checklist);
      if (!cl.ok) return fail('W11 回执内嵌交付清单无效');
      if (raw.checklist.runId !== raw.runId || raw.checklist.pipelineId !== raw.pipelineId) return fail('W11 回执内嵌清单标识不一致');
    }
    if (Boolean(checklistTask && checklistTask.status === 'passed') !== (raw.checklist !== null)) return fail('W11 回执清单任务与内嵌清单不一致');
    if (raw.syntheticDemo && raw.checklist && raw.checklist.deliveryReady) return fail('W11 合成演示不得宣称可交付');
    var gateDecision = null;
    var gateExitCode = null;
    if (gateTask && SEMANTIC_STATUSES.indexOf(gateTask.status) !== -1) {
      gateDecision = gateTask.outputs && gateTask.outputs.gateDecision;
      gateExitCode = gateTask.outputs && gateTask.outputs.gateExitCode;
      if (['pass', 'warn', 'blocked', 'insufficient'].indexOf(gateDecision) === -1 || gateExitCode !== EXIT_CODES[gateDecision]) return fail('W11 回执门禁任务输出无效');
      if (!raw.evidence.w10Report || raw.evidence.w10Report.decision !== gateDecision || raw.evidence.w10Report.exitCode !== gateExitCode) return fail('W11 回执门禁输出与内嵌报告不一致');
      var map = { pass: 'passed', warn: 'warning', blocked: 'blocked', insufficient: 'insufficient' };
      if (gateTask.status !== map[gateDecision]) return fail('W11 回执门禁任务状态与决策不一致');
      if (!isPlainObject(gateTask.outputs) || (gateTask.outputs.evaluationClockOverride !== undefined && typeof gateTask.outputs.evaluationClockOverride !== 'boolean')) return fail('W11 回执门禁任务时钟覆盖标记无效');
    } else if (raw.evidence.w10Report !== null) return fail('W11 回执内嵌门禁报告缺少对应有效任务');
    if (sm.gateDecision !== gateDecision || sm.gateExitCode !== gateExitCode) return fail('W11 回执摘要门禁字段不一致');
    var clockOverride = Boolean(gateTask && gateTask.outputs && gateTask.outputs.evaluationClockOverride === true);
    var precheckGate = Boolean(raw.evidence.w10Report && raw.evidence.w10Report.mode === 'precheck');
    if (!raw.syntheticDemo && precheckGate) {
      if (raw.decision === 'pass') return fail('W11 预检 precheck 回执不得宣称通过');
      if (raw.checklist && (raw.checklist.status === 'ready' || raw.checklist.deliveryReady)) return fail('W11 预检 precheck 清单不得标为可交付');
    }
    if (!raw.syntheticDemo && clockOverride) {
      if (raw.decision === 'pass') return fail('W11 人工时钟覆盖评估不得宣称通过/可交付');
      if (raw.checklist && (raw.checklist.status === 'ready' || raw.checklist.deliveryReady)) return fail('W11 人工时钟覆盖清单不得标为可交付');
      if (raw.checklist && !raw.checklist.items.some(function (it) { return it.id === 'evaluation-clock' && it.required === true && it.status !== 'passed'; })) return fail('W11 人工时钟覆盖清单缺少时钟受限必选条目');
    }
    if (raw.syntheticDemo && raw.decision === 'pass') return fail('W11 合成演示不得真实通过');
    if (raw.pipelineStatus === 'canceled') {
      if (raw.decision !== 'canceled') return fail('W11 取消状态决策不一致');
    } else if (raw.pipelineStatus === 'failed') {
      if (raw.decision !== 'error' || (taskCounts.error + taskCounts['timed-out']) < 1) return fail('W11 失败状态缺少执行错误任务');
      if (gateTask && gateTask.status === 'passed') { /* 其他任务错误可存在 */ }
    } else {
      if (raw.decision === 'canceled' || raw.decision === 'error') return fail('W11 完成回执决策无效');
      for (var q = 0; q < raw.tasks.length; q += 1) if (SEMANTIC_STATUSES.indexOf(raw.tasks[q].status) === -1) return fail('W11 完成回执仅允许语义终态任务');
      var expected = 'pass';
      if (taskCounts['check-failed'] > 0 || taskCounts.blocked > 0 || gateDecision === 'blocked') expected = 'blocked';
      else if (taskCounts.insufficient > 0 || gateDecision === 'insufficient') expected = 'insufficient';
      else if (taskCounts.warning > 0 || gateDecision === 'warn') expected = 'warn';
      if (!raw.syntheticDemo && raw.git.dirty && expected !== 'blocked') expected = 'blocked';
      if (raw.checklist && raw.checklist.status === 'not-ready' && (expected === 'pass' || expected === 'warn')) expected = 'insufficient';
      if (!raw.syntheticDemo && (precheckGate || clockOverride) && (expected === 'pass' || expected === 'warn')) expected = 'insufficient';
      if (!raw.syntheticDemo) {
        var requiredStageTypes = ['project-local-checks', 'w09-patrol', 'w10-gate', 'redacted-archive', 'delivery-checklist'];
        var missingStage = false;
        for (var rs = 0; rs < requiredStageTypes.length; rs += 1) {
          var stageFound = false;
          for (var stq = 0; stq < raw.tasks.length; stq += 1) if (raw.tasks[stq].type === requiredStageTypes[rs] && raw.tasks[stq].status === 'passed') stageFound = true;
          if (!stageFound) missingStage = true;
        }
        if (missingStage && (expected === 'pass' || expected === 'warn')) expected = 'insufficient';
      }
      if (raw.decision !== expected) return fail('W11 回执最终决策与任务/门禁/干净状态结论不一致');
    }
    if (raw.checklist && raw.checklist.deliveryReady) {
      if (raw.syntheticDemo) return fail('W11 合成演示不得宣称可交付');
      if (raw.decision !== 'pass' || raw.pipelineStatus !== 'completed' || raw.exitCode !== 0) return fail('W11 可交付清单要求当前决策通过');
      if (raw.git.dirty) return fail('W11 脏树回执不得宣称可交付');
      if (!gateTask || gateTask.status !== 'passed' || gateDecision !== 'pass') return fail('W11 可交付清单缺少有效通过门禁');
      if (!raw.evidence.w10Report || raw.evidence.w10Report.mode !== 'merge' || raw.evidence.w10Report.decision !== 'pass' || raw.evidence.w10Report.exitCode !== 0) return fail('W11 可交付清单要求 merge 模式门禁通过');
      if (clockOverride || precheckGate) return fail('W11 预检/人工时钟评估不得宣称可交付');
      var requiredTypes = ['project-local-checks', 'w09-patrol', 'w10-gate', 'redacted-archive', 'delivery-checklist'];
      for (var rt = 0; rt < requiredTypes.length; rt += 1) {
        var foundType = false;
        for (var tk = 0; tk < raw.tasks.length; tk += 1) if (raw.tasks[tk].type === requiredTypes[rt] && raw.tasks[tk].status === 'passed') foundType = true;
        if (!foundType) return fail('W11 可交付清单缺少必要通过阶段：' + requiredTypes[rt]);
      }
      if (!raw.archive.present) return fail('W11 可交付清单缺少脱敏归档');
    }
    if (sm.checklistStatus !== (raw.checklist ? raw.checklist.status : null) || sm.deliveryReady !== (raw.checklist ? raw.checklist.deliveryReady : false)) return fail('W11 回执摘要清单字段不一致');
    if (sm.archivePresent !== raw.archive.present) return fail('W11 回执摘要归档字段不一致');
    if (!Array.isArray(raw.limitations) || raw.limitations.length > 8 || !Array.isArray(raw.policyBoundaries) || raw.policyBoundaries.length > 8) return fail('W11 回执边界列表无效');
    for (var li = 0; li < raw.limitations.length; li += 1) if (!safeText(raw.limitations[li], 240, false)) return fail('W11 回执限制文本无效');
    for (var pb = 0; pb < raw.policyBoundaries.length; pb += 1) if (!safeText(raw.policyBoundaries[pb], 240, false)) return fail('W11 回执边界文本无效');
    if (!isHash64(raw.receiptFingerprint) || hashCanonical(without(raw, 'receiptFingerprint')) !== raw.receiptFingerprint) return fail('W11 回执指纹不匹配');
    return { ok: true, receipt: raw };
  }
  function finalizeReceipt(raw) {
    var obj = clone(raw);
    obj.evidenceFingerprint = hashCanonical(obj.evidence);
    obj.receiptFingerprint = hashCanonical(without(obj, 'receiptFingerprint'));
    return obj;
  }
  function serializeReceiptJson(receipt) {
    var checked = validateReceipt(receipt);
    if (!checked.ok) return null;
    return JSON.stringify(checked.receipt, null, 2) + '\n';
  }
  function parseReceiptText(text) {
    if (typeof text !== 'string' || text.length > MAX_RECEIPT_BYTES) return fail('W11 回执文本无效或超过上限');
    var raw;
    try { raw = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text); } catch (e) { return fail('W11 回执不是有效 JSON'); }
    return validateReceipt(raw);
  }
  function serializeArchiveJson(archive) {
    var checked = validateArchive(archive);
    if (!checked.ok) return null;
    return JSON.stringify(checked.archive, null, 2) + '\n';
  }
  function serializeChecklistJson(checklist) {
    var checked = validateChecklist(checklist);
    if (!checked.ok) return null;
    return JSON.stringify(checked.checklist, null, 2) + '\n';
  }
  function mdEscape(value) { return String(value === null || value === undefined ? '' : value).replace(/\|/g, '\\|').replace(/\n/g, ' '); }
  function renderChecklistMarkdown(checklist) {
    var c = validateChecklist(checklist);
    if (!c.ok) return null;
    var r = c.checklist;
    var lines = [];
    lines.push('# W11 交付检查清单（' + r.runId + '）');
    lines.push('');
    lines.push('- 流水线：`' + r.pipelineId + '`；总体：**' + r.status + '**；可交付：**' + (r.deliveryReady ? '是' : '否（仅为本地检查清单，不是合并/发布权限）') + '**');
    lines.push('- 生成时间：`' + r.generatedAt + '`');
    lines.push('- 摘要：通过 ' + r.summary.passed + ' · 警告 ' + r.summary.warning + ' · 失败 ' + r.summary.failed + ' · 缺证 ' + r.summary.missing + ' · 信息 ' + r.summary.info + ' · 必选失败 ' + r.summary.requiredFailed + ' · 必选缺证 ' + r.summary.requiredMissing);
    lines.push('');
    lines.push('| 条目 | 状态 | 必选 | 说明 |');
    lines.push('| --- | --- | --- | --- |');
    r.items.forEach(function (item) {
      lines.push('| ' + mdEscape(item.title) + ' | ' + item.status + ' | ' + (item.required ? '是' : '否') + ' | ' + mdEscape(item.detail) + ' |');
    });
    lines.push('');
    lines.push(r.limitations.map(function (x) { return '- ' + x; }).join('\n'));
    lines.push('');
    return lines.join('\n');
  }
  function renderReceiptMarkdown(receipt) {
    var checked = validateReceipt(receipt);
    if (!checked.ok) return null;
    var r = checked.receipt;
    var lines = [];
    lines.push('# W11 自动化工程验证流水线执行回执');
    lines.push('');
    lines.push('- 运行：`' + r.runId + '`；流水线：`' + r.pipelineId + '`；来源：' + (r.syntheticDemo ? '合成演示（非真实证据）' : '本地真实受控执行') + '；规则：`' + r.rulesVersion + '`');
    lines.push('- 结论：**' + r.decisionLabel + '**（`' + r.decision + '`，退出码 ' + r.exitCode + '）；流水线状态：`' + r.pipelineStatus + '`');
    lines.push('- Git：`' + r.git.head + '` · ' + (r.git.dirty ? '工作树脏（诚实记录）' : '工作树干净'));
    lines.push('- 时间：`' + r.timing.startedAt + '` → `' + r.timing.finishedAt + '`（' + r.timing.durationMs + ' ms）');
    lines.push('- 本地建议：`' + r.localAdviceOnly + '`；合并权限：`' + r.mergeAuthority + '`；配置指纹：`' + r.configFingerprint.slice(0, 16) + '`');
    lines.push('- 声明：' + r.notice);
    lines.push('');
    lines.push('## 阶段队列与结果');
    lines.push('');
    lines.push('| 阶段 | 类型 | 状态 | 退出码 | 时长ms | 尝试 | 依赖 | 诊断/跳过 |');
    lines.push('| --- | --- | --- | --- | --- | --- | --- | --- |');
    r.tasks.forEach(function (t) {
      lines.push('| ' + mdEscape(t.id) + ' | ' + t.type + ' | ' + t.status + ' | ' + (t.exitCode === null ? '—' : t.exitCode) + ' | ' + (t.durationMs === null ? '—' : t.durationMs) + ' | ' + t.attempts.length + ' | ' + mdEscape(t.dependsOn.join(', ') || '—') + ' | ' + mdEscape(t.skipReason || t.diagnosis || t.reasonCodes.join('、') || '—') + ' |');
    });
    lines.push('');
    lines.push('## 门禁与证据摘要');
    lines.push('');
    if (r.evidence.w10Report) {
      var g = r.evidence.w10Report;
      lines.push('- W10 门禁：决策 `' + g.decision + '`（退出码 ' + g.exitCode + '）；目标 `' + g.targetCommit + '`；发现 ' + g.findings.length + ' 条；策略 `' + g.policy.policyId + '`');
    } else {
      lines.push('- W10 门禁：未形成有效报告（不得视为通过）');
    }
    if (r.evidence.w09Report) {
      var w9 = r.evidence.w09Report;
      lines.push('- W09 巡检：日 `' + w9.day + '`；基线 `' + w9.baseline.status + '`；告警 ' + w9.alerts.length + ' 条（待跟进 ' + w9.followUpAlerts.length + '）；合成=' + w9.synthetic);
    } else {
      lines.push('- W09 巡检：无可用报告（不得视为通过）');
    }
    if (r.evidence.localSummary) {
      var ls = r.evidence.localSummary;
      lines.push('- 本地检查：suite 数 ' + ls.suites.length + '；结果 ' + ls.suites.map(function (s) { return s + '=' + ls.results[s]; }).join('、'));
    } else {
      lines.push('- 本地检查：无可用摘要（不得视为通过）');
    }
    lines.push('- 摘要：任务 ' + r.summary.tasksTotal + '（通过 ' + r.summary.passed + ' / 警告 ' + r.summary.warning + ' / 检查失败 ' + r.summary.checkFailed + ' / 缺证 ' + r.summary.insufficient + ' / 阻断 ' + r.summary.blocked + ' / 执行错误 ' + r.summary.error + ' / 超时 ' + r.summary.timedOut + ' / 取消 ' + r.summary.canceled + ' / 跳过 ' + r.summary.skipped + '）');
    lines.push('');
    if (r.checklist) {
      lines.push('## 交付检查清单');
      lines.push('');
      lines.push('- 总体：`' + r.checklist.status + '`；可交付：`' + r.checklist.deliveryReady + '`');
      r.checklist.items.forEach(function (item) { lines.push('- [' + item.status + '] ' + item.title + '：' + item.detail); });
      lines.push('');
    } else {
      lines.push('## 交付检查清单');
      lines.push('');
      lines.push('- 未生成/未完成（不得视为可交付）。');
      lines.push('');
    }
    lines.push('## 边界与限制');
    lines.push('');
    r.limitations.forEach(function (x) { lines.push('- ' + x); });
    lines.push('');
    return lines.join('\n');
  }

  /* ---------- 历史对比 ---------- */
  function taskHasVerifiedFreshPass(pt, ct, p, c) {
    if (p.syntheticDemo || c.syntheticDemo) return false;
    if (c.decision !== 'pass' || c.pipelineStatus !== 'completed' || c.exitCode !== 0) return false;
    if (!ct || ct.status !== 'passed' || ct.source === 'demo') return false;
    if (!Array.isArray(ct.evidenceRefs) || ct.evidenceRefs.length === 0) return false;
    var pGenerated = Date.parse(p.generatedAt);
    var ctFinished = Date.parse(ct.finishedAt);
    if (!Number.isFinite(pGenerated) || !Number.isFinite(ctFinished) || !(ctFinished > pGenerated)) return false;
    var prevEvidence = Object.create(null);
    (pt.evidenceRefs || []).forEach(function (r) { if (r && r.kind !== 'log') prevEvidence[r.sha256] = true; });
    var hasFreshEvidence = false;
    ct.evidenceRefs.forEach(function (r) {
      if (r && r.kind !== 'log' && !prevEvidence[r.sha256]) hasFreshEvidence = true;
    });
    return hasFreshEvidence;
  }
  function compareReceipts(previousRaw, currentRaw) {
    var prevCheck = validateReceipt(previousRaw);
    if (!prevCheck.ok) return fail('上次回执校验未通过，无法对比');
    var curCheck = validateReceipt(currentRaw);
    if (!curCheck.ok) return fail('当前回执校验未通过，无法对比');
    var p = prevCheck.receipt;
    var c = curCheck.receipt;
    var reasons = [];
    var comparable = true;
    if (p.rulesVersion !== c.rulesVersion) { comparable = false; reasons.push('rules-version-changed'); }
    if (p.pipelineId !== c.pipelineId) { comparable = false; reasons.push('pipeline-changed'); }
    if (p.planFingerprint !== c.planFingerprint) { comparable = false; reasons.push('plan-changed'); }
    if (p.syntheticDemo !== c.syntheticDemo) { comparable = false; reasons.push('source-mode-mismatch'); }
    var pGenerated = Date.parse(p.generatedAt);
    var cGenerated = Date.parse(c.generatedAt);
    var pStarted = Date.parse(p.timing.startedAt);
    var pFinished = Date.parse(p.timing.finishedAt);
    var cStarted = Date.parse(c.timing.startedAt);
    var cFinished = Date.parse(c.timing.finishedAt);
    var sameSnapshotTime = p.runId === c.runId && pGenerated === cGenerated && pStarted === cStarted && pFinished === cFinished;
    var timeOrderOk = Number.isFinite(pGenerated) && Number.isFinite(cGenerated) && Number.isFinite(pStarted) && Number.isFinite(pFinished) && Number.isFinite(cStarted) && Number.isFinite(cFinished) &&
      (cGenerated > pGenerated || sameSnapshotTime) && (cStarted >= pFinished || sameSnapshotTime) && cFinished >= cStarted;
    if (!timeOrderOk) { comparable = false; reasons.push('time-order-reversed'); }
    var pTasks = Object.create(null);
    var cTasks = Object.create(null);
    p.tasks.forEach(function (t) { pTasks[t.id] = t; });
    c.tasks.forEach(function (t) { cTasks[t.id] = t; });
    var ids = [];
    p.tasks.forEach(function (t) { if (ids.indexOf(t.id) === -1) ids.push(t.id); });
    c.tasks.forEach(function (t) { if (ids.indexOf(t.id) === -1) ids.push(t.id); });
    var rows = [];
    var summary = { tasksCompared: 0, added: 0, removed: 0, unchanged: 0, recovered: 0, improved: 0, degraded: 0, newFailures: 0, ongoingFailures: 0, incomparable: 0, durationComparable: 0 };
    var failureStatuses = ['check-failed', 'blocked'];
    ids.forEach(function (id) {
      var pt = pTasks[id] || null;
      var ct = cTasks[id] || null;
      var row = {
        taskId: id, type: (ct || pt).type, previousStatus: pt ? pt.status : null, currentStatus: ct ? ct.status : null,
        outcome: 'incomparable', reason: null, note: '',
        durationPreviousMs: pt && pt.durationMs !== null ? pt.durationMs : null,
        durationCurrentMs: ct && ct.durationMs !== null ? ct.durationMs : null,
        durationDeltaMs: null, durationComparable: false
      };
      if (!pt) { row.outcome = 'added'; row.reason = 'task-added'; row.note = '当前新增任务，不据此宣称失败恢复'; summary.added += 1; rows.push(row); return; }
      if (!ct) { row.outcome = 'removed'; row.reason = 'task-removed-incomparable'; row.note = '当前缺少该任务，不宣称修复或恢复'; summary.removed += 1; rows.push(row); return; }
      summary.tasksCompared += 1;
      if (!comparable) {
        row.reason = timeOrderOk ? 'pipeline-plan-or-source-incomparable' : 'time-order-reversed';
        row.note = timeOrderOk ? '流水线/计划/来源模式不可比，不断言修复或新增失败' : '回执时间顺序反转或非递增（当前不晚于上次），不宣称改善/修复/新增失败';
        summary.incomparable += 1; rows.push(row); return;
      }
      if (pt.durationMs !== null && ct.durationMs !== null && Number.isFinite(pt.durationMs) && Number.isFinite(ct.durationMs)) {
        row.durationComparable = true; row.durationDeltaMs = Math.round((ct.durationMs - pt.durationMs) * 1000) / 1000; summary.durationComparable += 1;
      }
      var pStatus = pt.status; var cStatus = ct.status;
      var incomplete = ['canceled', 'skipped'];
      var execError = ['error', 'timed-out'];
      if (incomplete.indexOf(pStatus) !== -1 || incomplete.indexOf(cStatus) !== -1) {
        row.outcome = 'incomparable'; row.reason = 'incomplete-or-skipped'; row.note = '存在取消/跳过，不宣称修复或新增失败'; summary.incomparable += 1; rows.push(row); return;
      }
      if (execError.indexOf(pStatus) !== -1) {
        row.outcome = 'incomparable'; row.reason = 'previous-execution-error'; row.note = '上次执行错误不构成有效失败证据，不宣称恢复'; summary.incomparable += 1; rows.push(row); return;
      }
      if (execError.indexOf(cStatus) !== -1) {
        row.outcome = 'new-failure'; row.reason = 'current-execution-error'; row.note = '当前执行错误属于新增执行失败'; summary.newFailures += 1; rows.push(row); return;
      }
      if (failureStatuses.indexOf(pStatus) !== -1) {
        if (cStatus === 'passed') {
          if (taskHasVerifiedFreshPass(pt, ct, p, c)) {
            row.outcome = 'recovered'; row.reason = 'failure-resolved-with-verified-fresh-pass';
            row.note = '同计划同对象、当前整体实际通过且证据新鲜未复用旧输入，判定恢复';
            summary.recovered += 1;
          } else {
            row.outcome = 'incomparable'; row.reason = 'recovery-not-confirmed';
            row.note = '当前任务虽通过，但整体未实际通过/证据不新鲜或复用了旧证据，不宣称修复或恢复';
            summary.incomparable += 1;
          }
        }
        else if (cStatus === 'warning') { row.outcome = 'improved'; row.reason = 'failure-improved-to-warning'; row.note = '失败已改善但仍有警告，不算完全恢复'; summary.improved += 1; }
        else if (cStatus === 'insufficient') {
          row.outcome = 'incomparable'; row.reason = 'failure-to-insufficient-not-improvement';
          row.note = '上次失败→当前缺证，缺证不属于改善或修复，不宣称修复或恢复';
          summary.incomparable += 1;
        }
        else if (failureStatuses.indexOf(cStatus) !== -1) { row.outcome = 'ongoing-failure'; row.reason = 'failure-ongoing'; row.note = '失败持续'; summary.ongoingFailures += 1; }
        else { row.outcome = 'degraded'; row.reason = 'failure-changed'; row.note = '状态变化但不构成恢复'; summary.degraded += 1; }
        rows.push(row); return;
      }
      if (failureStatuses.indexOf(cStatus) !== -1) {
        row.outcome = 'new-failure'; row.reason = 'failure-new'; row.note = '当前出现新的检查失败/阻断'; summary.newFailures += 1; rows.push(row); return;
      }
      if (pStatus === 'insufficient') {
        if (cStatus === 'passed' || cStatus === 'warning') { row.outcome = 'improved'; row.reason = 'previous-insufficient-evidence'; row.note = '上次缺证不构成失败，仅记为证据改善而非失败恢复'; summary.improved += 1; }
        else { row.outcome = 'unchanged'; row.reason = 'insufficient-unchanged'; row.note = '仍缺证'; summary.unchanged += 1; }
        rows.push(row); return;
      }
      if (pStatus === cStatus) { row.outcome = 'unchanged'; row.reason = 'status-unchanged'; row.note = '状态未变'; summary.unchanged += 1; }
      else if (cStatus === 'passed') { row.outcome = 'improved'; row.reason = 'improved'; row.note = '警告或较弱状态已通过，不记为失败恢复'; summary.improved += 1; }
      else if (failureStatuses.indexOf(cStatus) !== -1) { row.outcome = 'new-failure'; row.reason = 'failure-new'; row.note = '当前出现新的检查失败/阻断'; summary.newFailures += 1; }
      else { row.outcome = 'degraded'; row.reason = 'degraded'; row.note = '状态退化'; summary.degraded += 1; }
      rows.push(row);
    });
    var findings = {
      comparable: false, reasons: [], previousCount: 0, currentCount: 0,
      newFindings: [], recoveredFindings: [], ongoingFindings: [], unconfirmedFindings: [],
      strictReviewUsed: false, previousReportFingerprint: null, currentReportFingerprint: null
    };
    var pg = p.evidence.w10Report;
    var cg = c.evidence.w10Report;
    findings.previousReportFingerprint = pg ? pg.reportFingerprint : null;
    findings.currentReportFingerprint = cg ? cg.reportFingerprint : null;
    var pGateTask = p.tasks.filter(function (t) { return t.type === 'w10-gate'; })[0] || null;
    var cGateTask = c.tasks.filter(function (t) { return t.type === 'w10-gate'; })[0] || null;
    var gateIncomplete = !pGateTask || !cGateTask ||
      ['insufficient', 'error', 'timed-out', 'canceled', 'skipped'].indexOf(pGateTask.status) !== -1 ||
      ['insufficient', 'error', 'timed-out', 'canceled', 'skipped'].indexOf(cGateTask.status) !== -1;
    var pW10Time = pg ? Date.parse(pg.evaluatedAt) : NaN;
    var cW10Time = cg ? Date.parse(cg.evaluatedAt) : NaN;
    var w10TimeOrderOk = Number.isFinite(pW10Time) && Number.isFinite(cW10Time) &&
      (cW10Time > pW10Time || (p.syntheticDemo && c.syntheticDemo && cW10Time === pW10Time));
    if (!pg || !cg) {
      findings.reasons.push('missing-gate-report');
    } else if (!comparable) {
      findings.reasons.push(timeOrderOk ? 'pipeline-or-source-incomparable' : 'time-order-reversed');
    } else if (!w10TimeOrderOk) {
      findings.reasons.push('gate-evaluation-time-order-invalid');
    } else if (pg.policy.policyFingerprint !== cg.policy.policyFingerprint) {
      findings.reasons.push('gate-policy-changed');
    } else if (pg.targetCommit !== cg.targetCommit) {
      findings.reasons.push('gate-target-changed');
    } else if (pg.mode !== cg.mode) {
      findings.reasons.push('gate-mode-changed');
    } else if (pg.mode !== 'merge' && !(p.syntheticDemo && c.syntheticDemo)) {
      findings.reasons.push('gate-mode-not-merge');
    } else if (gateIncomplete) {
      findings.reasons.push('gate-evidence-incomplete');
    } else {
      findings.comparable = true;
      findings.previousCount = pg.findings.length;
      findings.currentCount = cg.findings.length;
      var pFind = Object.create(null);
      var cFind = Object.create(null);
      pg.findings.forEach(function (f) { pFind[f.findingKey || f.findingId] = f; });
      cg.findings.forEach(function (f) { cFind[f.findingKey || f.findingId] = f; });
      var cross = cg.crossReportReview;
      var crossMatchesPrev = Boolean(cross && cross.available === true &&
        cross.previousReportFingerprint === pg.reportFingerprint &&
        cross.previousTargetCommit === pg.targetCommit &&
        cross.previousPolicyFingerprint === pg.policy.policyFingerprint &&
        cross.previousEvaluatedAt === pg.evaluatedAt);
      var cgPassed = cg.decision === 'pass' && cg.exitCode === 0 && cg.mode === 'merge';
      var cGatePassed = Boolean(cGateTask && cGateTask.status === 'passed' && cGateTask.outputs && cGateTask.outputs.gateDecision === 'pass' && cGateTask.outputs.gateExitCode === 0 && cGateTask.outputs.evaluationClockOverride !== true);
      var currentActuallyPassed = !p.syntheticDemo && !c.syntheticDemo && c.decision === 'pass' && c.pipelineStatus === 'completed' && c.exitCode === 0 && !c.git.dirty &&
        cgPassed && cGatePassed && (c.git.digest === undefined || p.git.digest === undefined || c.git.digest === p.git.digest);
      findings.strictReviewUsed = crossMatchesPrev && currentActuallyPassed;
      var crossByKey = Object.create(null);
      if (cross && Array.isArray(cross.items)) {
        cross.items.forEach(function (it) { if (it && typeof (it.findingKey || it.findingId) === 'string') crossByKey[it.findingKey || it.findingId] = it; });
      }
      Object.keys(cFind).forEach(function (key) {
        var f = cFind[key];
        var item = { key: key, ruleId: f.ruleId, line: f.line, title: f.title, severity: f.effectiveSeverity || f.severity, waived: f.waived === true };
        if (!pFind[key]) findings.newFindings.push(Object.assign({ kind: (f.rawSeverity === 'blocker' || f.effectiveSeverity === 'blocker') ? 'new-failure' : 'new-warning' }, item));
        else findings.ongoingFindings.push(item);
      });
      Object.keys(pFind).forEach(function (key) {
        var f = pFind[key];
        var item = { key: key, ruleId: f.ruleId, line: f.line, title: f.title, severity: f.effectiveSeverity || f.severity, waived: f.waived === true };
        if (cFind[key]) return;
        if (f.waived === true) {
          findings.unconfirmedFindings.push(Object.assign({ kind: 'unconfirmed', reason: 'previous-waived', note: '上次发现已声明豁免；豁免不改变事实，不算修复' }, item));
          return;
        }
        if (p.syntheticDemo || c.syntheticDemo) {
          findings.unconfirmedFindings.push(Object.assign({ kind: 'unconfirmed', reason: 'synthetic-demo-no-recovery', note: '合成演示不得宣称真实修复或恢复' }, item));
          return;
        }
        if (!currentActuallyPassed) {
          findings.unconfirmedFindings.push(Object.assign({ kind: 'unconfirmed', reason: 'current-not-actually-passed', note: '当前回执未实际通过（存在阻断/缺证/警告位/人工时钟/脏树等），不宣称修复' }, item));
          return;
        }
        if (!crossMatchesPrev) {
          findings.unconfirmedFindings.push(Object.assign({ kind: 'unconfirmed', reason: 'strict-review-unavailable', note: '缺少与上次报告指纹匹配的 W10 严格复核证据，不宣称修复' }, item));
          return;
        }
        var ci = crossByKey[key] || null;
        if (!ci || ci.status !== 'confirmed-fixed' || ci.reason) {
          findings.unconfirmedFindings.push(Object.assign({
            kind: 'unconfirmed', reason: (ci && ci.reason) || (ci && ci.status) || 'strict-review-not-confirmed',
            note: (ci && ci.note) || 'W10 严格复核未确证修复（缺证/旧输入/对象或策略变化/未复验等），不宣称修复'
          }, item));
          return;
        }
        findings.recoveredFindings.push(Object.assign({ kind: 'recovered', strictReviewStatus: 'confirmed-fixed', evidenceRefs: Array.isArray(ci.evidenceRefs) ? ci.evidenceRefs.slice(0, 3) : [] }, item));
      });
    }
    var prevGitOut = { head: p.git.head, dirty: p.git.dirty };
    var curGitOut = { head: c.git.head, dirty: c.git.dirty };
    if (p.git.digest) prevGitOut.digest = p.git.digest;
    if (c.git.digest) curGitOut.digest = c.git.digest;
    var out = {
      format: COMPARISON_FORMAT, formatVersion: COMPARISON_VERSION, rulesVersion: RULES_VERSION,
      generatedAt: c.generatedAt, comparable: comparable, reasons: reasons.slice(),
      previousRunId: p.runId, currentRunId: c.runId, pipelineId: c.pipelineId, syntheticDemo: c.syntheticDemo,
      previousGit: prevGitOut, currentGit: curGitOut,
      previousDecision: p.decision, currentDecision: c.decision, previousExitCode: p.exitCode, currentExitCode: c.exitCode,
      summary: summary, tasks: rows, findings: findings,
      limitations: [
        '历史对比仅在相同流水线/计划/规则、时间顺序递增、同策略/目标/merge 模式且当前实际通过时断言恢复；缺测、跳过、执行错误、复用旧输入、豁免、不同对象/策略/模式或合成/真实混比不宣称修复。',
        'W10 发现恢复必须复用当前报告内指向上次报告指纹的严格复核 confirmed-fixed 证据；其他缺失仅列未确认，不虚构修复。',
        '对比结果仅用于本地趋势复核，不是合并/发布权限。'
      ]
    };
    out.comparisonFingerprint = hashCanonical(out);
    return { ok: true, comparison: out };
  }
  function renderComparisonMarkdown(comp) {
    if (!comp || comp.format !== COMPARISON_FORMAT) return null;
    var lines = [];
    lines.push('# W11 流水线历史对比');
    lines.push('');
    lines.push('- 上次运行：`' + comp.previousRunId + '`（' + comp.previousDecision + ' / ' + comp.previousExitCode + '）；当前：`' + comp.currentRunId + '`（' + comp.currentDecision + ' / ' + comp.currentExitCode + '）');
    lines.push('- 可比：**' + (comp.comparable ? '是' : '否') + '**' + (comp.reasons.length ? '（' + comp.reasons.join('、') + '）' : '') + '；同流水线：`' + comp.pipelineId + '`；合成演示：' + comp.syntheticDemo);
    lines.push('- Git：上次 `' + comp.previousGit.head + '` → 当前 `' + comp.currentGit.head + '`');
    lines.push('- 摘要：任务对比 ' + comp.summary.tasksCompared + ' · 新增 ' + comp.summary.added + ' · 移除 ' + comp.summary.removed + ' · 不变 ' + comp.summary.unchanged + ' · 恢复 ' + comp.summary.recovered + ' · 改善 ' + comp.summary.improved + ' · 退化 ' + comp.summary.degraded + ' · 新增失败 ' + comp.summary.newFailures + ' · 持续失败 ' + comp.summary.ongoingFailures + ' · 不可比 ' + comp.summary.incomparable);
    lines.push('');
    lines.push('| 任务 | 上次 | 当前 | 结果 | 时长变化ms | 说明 |');
    lines.push('| --- | --- | --- | --- | --- | --- |');
    comp.tasks.forEach(function (t) {
      lines.push('| ' + mdEscape(t.taskId) + ' | ' + (t.previousStatus || '—') + ' | ' + (t.currentStatus || '—') + ' | ' + t.outcome + ' | ' + (t.durationDeltaMs === null ? '不可比' : t.durationDeltaMs) + ' | ' + mdEscape(t.note) + ' |');
    });
    lines.push('');
    lines.push('## 门禁发现对比');
    lines.push('');
    if (!comp.findings.comparable) lines.push('- 不可比（' + comp.findings.reasons.join('、') + '），不宣称修复或新增失败。');
    else {
      lines.push('- 新增发现：' + comp.findings.newFindings.length + '；恢复发现：' + comp.findings.recoveredFindings.length + '；持续发现：' + comp.findings.ongoingFindings.length + '；未确认/不宣称修复：' + (comp.findings.unconfirmedFindings ? comp.findings.unconfirmedFindings.length : 0));
      comp.findings.newFindings.forEach(function (f) { lines.push('- 新增 [' + f.kind + '] ' + f.ruleId + ' / ' + f.line + '：' + f.title); });
      comp.findings.recoveredFindings.forEach(function (f) { lines.push('- 恢复 [' + f.kind + '] ' + f.ruleId + ' / ' + f.line + '：' + f.title); });
      (comp.findings.unconfirmedFindings || []).forEach(function (f) { lines.push('- 未确认 [' + f.ruleId + ' / ' + f.line + ']：' + f.title + '（' + (f.reason || 'unconfirmed') + '；' + (f.note || '') + '）'); });
    }
    lines.push('');
    comp.limitations.forEach(function (x) { lines.push('- ' + x); });
    lines.push('');
    return lines.join('\n');
  }

  /* ---------- 合成演示 ---------- */
  function makeAttempt(attempt, kind, status, exitCode, transient, startedAt, finishedAt, durationMs, diagnosis, logAlias, logSha256, logBytes, logExcerpt) {
    return {
      attempt: attempt, kind: kind, status: status, exitCode: exitCode, transient: transient,
      durationMs: durationMs, startedAt: startedAt, finishedAt: finishedAt, diagnosis: diagnosis,
      logAlias: logAlias, logSha256: logSha256, logBytes: logBytes, logExcerpt: logExcerpt
    };
  }
  function demoArtifactHash(label) { return hash('w11-synthetic-demo-artifact-' + label); }
  function buildDemoBundle() {
    var bundle = WC.w10BuildSyntheticBundle();
    var raw = {
      mode: bundle.mode, policy: bundle.policy, targetSha: bundle.targetSha, evaluatedAt: bundle.evaluatedAt,
      localSummary: bundle.localSummary, w09Input: bundle.w09Input, waivers: bundle.waivers, previousReport: bundle.previousReport
    };
    var evalRes = WC.w10EvaluateFromRawInputs(raw);
    if (!evalRes || !evalRes.ok) throw new Error('W11 合成演示依赖 W10 合成构造失败');
    var w10Report = evalRes.report;
    var w09Report = bundle.w09Input;
    var localSummary = bundle.localSummary;
    var head = w10Report.targetCommit;
    var dirty = w10Report.git && typeof w10Report.git.dirty === 'boolean' ? w10Report.git.dirty : true;
    function buildTasks(prev) {
      var tasks;
      if (!prev) {
        tasks = [
          { id: 'local-checks', type: 'project-local-checks', dependsOn: [], status: 'insufficient', exitCode: 0, durationMs: 412, startedAt: '2026-12-20T11:59:56.000Z', finishedAt: '2026-12-20T11:59:56.412Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'insufficient', 0, false, '2026-12-20T11:59:56.000Z', '2026-12-20T11:59:56.412Z', 412, '合成演示：仅部分检查范围，不能冒充四组齐备', 'demo-local', demoArtifactHash('log-local'), 120, '合成演示日志摘录：[演示] 本地检查仅含演示数据')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: '合成演示范围不足', reasonCodes: ['demo-partial-scope'], outputs: { suites: ['contracts', 'synthetic', 'art-preview', 'native-workshop'], scope: 'synthetic-demo', missingSuites: [] }, evidenceRefs: [{ alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', sha256: hashCanonical(localSummary), bytes: 1024 }] },
          { id: 'patrol', type: 'w09-patrol', dependsOn: [], status: 'warning', exitCode: 2, durationMs: 735, startedAt: '2026-12-20T11:59:56.430Z', finishedAt: '2026-12-20T11:59:57.165Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'warning', 2, false, '2026-12-20T11:59:56.430Z', '2026-12-20T11:59:57.165Z', 735, '合成演示：存在待跟进告警警告', 'demo-patrol', demoArtifactHash('log-patrol'), 160, '合成演示日志摘录：[演示] W09 待确认性能抖动告警')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: '合成演示 W09 告警', reasonCodes: ['demo-w09-warning'], outputs: { baselineStatus: w09Report.baseline.status, alertsTotal: w09Report.summary.alertsTotal, followUpCount: w09Report.summary.followUpCount, retestsOnDay: w09Report.summary.dayRetestCount }, evidenceRefs: [{ alias: 'w09-report', kind: 'w09-report', ref: 'artifacts/patrol/w09-report.json', sha256: hashCanonical(w09Report), bytes: 4096 }] },
          { id: 'gate', type: 'w10-gate', dependsOn: ['local-checks', 'patrol'], status: 'blocked', exitCode: w10Report.exitCode, durationMs: 188, startedAt: '2026-12-20T11:59:57.180Z', finishedAt: '2026-12-20T11:59:57.368Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'blocked', w10Report.exitCode, false, '2026-12-20T11:59:57.180Z', '2026-12-20T11:59:57.368Z', 188, '合成演示：W10 合成门禁阻断', 'demo-gate', demoArtifactHash('log-gate'), 180, '合成演示日志摘录：[演示] W10 阻断，不授予合并权限')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: '合成演示门禁阻断', reasonCodes: ['demo-gate-blocked'], outputs: { gateDecision: w10Report.decision, gateExitCode: w10Report.exitCode, findingCount: w10Report.findings.length }, evidenceRefs: [{ alias: 'w10-report', kind: 'w10-report', ref: 'artifacts/gate/w10-gate-report.redacted.json', sha256: hashCanonical(w10Report), bytes: 4096 }] },
          { id: 'archive', type: 'redacted-archive', dependsOn: ['local-checks', 'patrol', 'gate'], status: 'passed', exitCode: null, durationMs: 24, startedAt: '2026-12-20T11:59:57.380Z', finishedAt: '2026-12-20T11:59:57.404Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'passed', null, false, '2026-12-20T11:59:57.380Z', '2026-12-20T11:59:57.404Z', 24, null, 'demo-archive', demoArtifactHash('log-archive'), 96, '合成演示日志摘录：[演示] 归档快照生成')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null, reasonCodes: [], outputs: { archiveFormat: ARCHIVE_VERSION, snapshotOnly: true }, evidenceRefs: [{ alias: 'archive', kind: 'archive', ref: 'artifacts/archive/w11-archive.redacted.json', sha256: demoArtifactHash('archive-file'), bytes: 2048 }] },
          { id: 'checklist', type: 'delivery-checklist', dependsOn: ['archive'], status: 'passed', exitCode: null, durationMs: 17, startedAt: '2026-12-20T11:59:57.420Z', finishedAt: '2026-12-20T11:59:57.437Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'passed', null, false, '2026-12-20T11:59:57.420Z', '2026-12-20T11:59:57.437Z', 17, null, 'demo-checklist', demoArtifactHash('log-checklist'), 96, '合成演示日志摘录：[演示] 清单不可交付')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null, reasonCodes: [], outputs: { checklistStatus: 'not-ready', deliveryReady: false }, evidenceRefs: [{ alias: 'checklist', kind: 'checklist', ref: 'artifacts/checklist/w11-delivery-checklist.json', sha256: demoArtifactHash('checklist-file'), bytes: 2048 }] }
        ];
        return tasks;
      }
      tasks = [
        { id: 'local-checks', type: 'project-local-checks', dependsOn: [], status: 'check-failed', exitCode: 1, durationMs: 520, startedAt: '2026-12-19T10:00:00.000Z', finishedAt: '2026-12-19T10:00:00.520Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'check-failed', 1, false, '2026-12-19T10:00:00.000Z', '2026-12-19T10:00:00.520Z', 520, '合成演示：上次检查失败', 'demo-prev-local', demoArtifactHash('log-prev-local'), 120, '合成演示日志摘录：[演示] 上次检查失败')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: '合成演示上次检查失败', reasonCodes: ['demo-prev-check-failed'], outputs: { suites: ['contracts', 'synthetic', 'art-preview', 'native-workshop'], scope: 'synthetic-demo' }, evidenceRefs: [{ alias: 'local-summary', kind: 'local-summary', ref: 'artifacts/local-checks/summary.json', sha256: hashCanonical(localSummary), bytes: 1024 }] },
        { id: 'patrol', type: 'w09-patrol', dependsOn: [], status: 'passed', exitCode: 0, durationMs: 910, startedAt: '2026-12-19T10:00:00.550Z', finishedAt: '2026-12-19T10:00:01.460Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'passed', 0, false, '2026-12-19T10:00:00.550Z', '2026-12-19T10:00:01.460Z', 910, null, 'demo-prev-patrol', demoArtifactHash('log-prev-patrol'), 120, '合成演示日志摘录：[演示] 上次巡检无告警')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null, reasonCodes: [], outputs: { baselineStatus: w09Report.baseline.status, alertsTotal: 0, followUpCount: 0, retestsOnDay: 0 }, evidenceRefs: [{ alias: 'w09-report', kind: 'w09-report', ref: 'artifacts/patrol/w09-report.json', sha256: hashCanonical(w09Report), bytes: 4096 }] },
        { id: 'gate', type: 'w10-gate', dependsOn: ['local-checks', 'patrol'], status: 'blocked', exitCode: w10Report.exitCode, durationMs: 205, startedAt: '2026-12-19T10:00:01.480Z', finishedAt: '2026-12-19T10:00:01.685Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'blocked', w10Report.exitCode, false, '2026-12-19T10:00:01.480Z', '2026-12-19T10:00:01.685Z', 205, '合成演示：W10 合成门禁阻断', 'demo-prev-gate', demoArtifactHash('log-prev-gate'), 180, '合成演示日志摘录：[演示] 上次 W10 阻断')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: '合成演示门禁阻断', reasonCodes: ['demo-gate-blocked'], outputs: { gateDecision: w10Report.decision, gateExitCode: w10Report.exitCode, findingCount: w10Report.findings.length }, evidenceRefs: [{ alias: 'w10-report', kind: 'w10-report', ref: 'artifacts/gate/w10-gate-report.redacted.json', sha256: hashCanonical(w10Report), bytes: 4096 }] },
        { id: 'archive', type: 'redacted-archive', dependsOn: ['local-checks', 'patrol', 'gate'], status: 'passed', exitCode: null, durationMs: 41, startedAt: '2026-12-19T10:00:01.700Z', finishedAt: '2026-12-19T10:00:01.741Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'passed', null, false, '2026-12-19T10:00:01.700Z', '2026-12-19T10:00:01.741Z', 41, null, 'demo-prev-archive', demoArtifactHash('log-prev-archive'), 96, '合成演示日志摘录：[演示] 上次归档快照')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null, reasonCodes: [], outputs: { archiveFormat: ARCHIVE_VERSION, snapshotOnly: true }, evidenceRefs: [{ alias: 'archive', kind: 'archive', ref: 'artifacts/archive/w11-archive.redacted.json', sha256: demoArtifactHash('archive-file'), bytes: 2048 }] },
        { id: 'legacy-check', type: 'project-local-checks', dependsOn: [], status: 'passed', exitCode: 0, durationMs: 75, startedAt: '2026-12-19T10:00:01.760Z', finishedAt: '2026-12-19T10:00:01.835Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'passed', 0, false, '2026-12-19T10:00:01.760Z', '2026-12-19T10:00:01.835Z', 75, null, 'demo-prev-legacy', demoArtifactHash('log-prev-legacy'), 96, '合成演示日志摘录：[演示] 旧任务已移除')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null, reasonCodes: [], outputs: { note: 'legacy' }, evidenceRefs: [] },
        { id: 'checklist', type: 'delivery-checklist', dependsOn: ['archive'], status: 'passed', exitCode: null, durationMs: 22, startedAt: '2026-12-19T10:00:01.820Z', finishedAt: '2026-12-19T10:00:01.842Z', source: 'demo', attempts: [makeAttempt(1, 'demo', 'passed', null, false, '2026-12-19T10:00:01.820Z', '2026-12-19T10:00:01.842Z', 22, null, 'demo-prev-checklist', demoArtifactHash('log-prev-checklist'), 96, '合成演示日志摘录：[演示] 上次清单不可交付')], retryCount: 0, restored: false, restoredFromRunId: null, skipReason: null, diagnosis: null, reasonCodes: [], outputs: { checklistStatus: 'not-ready', deliveryReady: false }, evidenceRefs: [{ alias: 'checklist', kind: 'checklist', ref: 'artifacts/checklist/w11-delivery-checklist.json', sha256: demoArtifactHash('checklist-file'), bytes: 2048 }] }
      ];
      return tasks;
    }
    function buildChecklist(tasks, runId, generatedAt) {
      var items = [
        { id: 'four-local-suites', title: '四组项目本地检查齐备', status: 'missing', required: true, detail: '合成演示不能代替真实四组检查；仅展示缺证呈现。', evidenceRefs: ['local-summary'] },
        { id: 'w09-patrol', title: 'W09 真实巡检与目标主轮次', status: 'warning', required: true, detail: '合成演示：巡检证据为演示，不代表真实 W07 通过。', evidenceRefs: ['w09-report'] },
        { id: 'w10-gate', title: 'W10 门禁结论与回读', status: 'failed', required: true, detail: '合成演示门禁决策 ' + w10Report.decision + '（退出码 ' + w10Report.exitCode + '），演示永不真实通过。', evidenceRefs: ['w10-report'] },
        { id: 'evidence-isolation', title: '真实与合成证据隔离', status: 'failed', required: true, detail: '当前为合成演示快照，不是实际流水线产物。', evidenceRefs: ['archive'] },
        { id: 'local-advice-only', title: '仅本地建议，不是合并权限', status: 'info', required: false, detail: '任何演示/报告均不授予合并、发布或审批权限。', evidenceRefs: [] }
      ];
      return finalizeChecklist({
        format: CHECKLIST_FORMAT, formatVersion: CHECKLIST_VERSION, generatedAt: generatedAt,
        runId: runId, pipelineId: 'w11-local-pipeline', status: 'not-ready', deliveryReady: false, summary: {}, items: items,
        limitations: ['合成演示清单不可交付；仅用于展示界面与对比语义。'], checklistFingerprint: hash('placeholder')
      });
    }
    function buildReceipt(prev) {
      var tasks = buildTasks(prev);
      var runId = prev ? 'w11-demo-previous-0001' : 'w11-demo-current-0001';
      var startedAt = prev ? '2026-12-19T10:00:00.000Z' : '2026-12-20T11:59:56.000Z';
      var finishedAt = prev ? '2026-12-19T10:00:01.850Z' : '2026-12-20T11:59:57.450Z';
      var events = [];
      function ev(seq, at, type, taskId, attempt, status, exitCode, durationMs, reason, detail) {
        events.push({ seq: seq, at: at, runId: runId, type: type, taskId: taskId, attempt: attempt, status: status, exitCode: exitCode, durationMs: durationMs, reason: reason, detail: detail });
      }
      ev(1, startedAt, 'run-started', null, null, 'running', null, null, null, '合成演示流水线开始');
      var seq = 2;
      tasks.forEach(function (t) {
        ev(seq++, t.startedAt, 'task-queued', t.id, null, 'queued', null, null, null, null);
        ev(seq++, t.startedAt, 'task-started', t.id, 1, 'running', null, null, null, null);
        ev(seq++, t.finishedAt, 'task-finished', t.id, t.attempts.length, t.status, t.exitCode, t.durationMs, t.reasonCodes[0] || null, t.diagnosis);
      });
      var checklist = buildChecklist(tasks, runId, prev ? '2026-12-19T10:00:01.845Z' : '2026-12-20T11:59:57.440Z');
      var archivePresent = true;
      var decision = 'blocked';
      var summary = {
        tasksTotal: tasks.length, passed: tasks.filter(function (t) { return t.status === 'passed'; }).length,
        warning: tasks.filter(function (t) { return t.status === 'warning'; }).length,
        checkFailed: tasks.filter(function (t) { return t.status === 'check-failed'; }).length,
        insufficient: tasks.filter(function (t) { return t.status === 'insufficient'; }).length,
        blocked: tasks.filter(function (t) { return t.status === 'blocked'; }).length,
        error: 0, timedOut: 0, canceled: 0, skipped: 0,
        restored: 0, retries: 0, eventsCount: events.length,
        gateDecision: w10Report.decision, gateExitCode: w10Report.exitCode,
        checklistStatus: checklist ? checklist.status : null, deliveryReady: false, archivePresent: true
      };
      ev(seq++, finishedAt, 'run-finished', null, null, 'completed', EXIT_CODES[decision], Date.parse(finishedAt) - Date.parse(startedAt), decision, '合成演示完成（永不真实通过）');
      summary.eventsCount = events.length;
      var archiveObj = {
        format: ARCHIVE_FORMAT, formatVersion: ARCHIVE_VERSION, rulesVersion: RULES_VERSION, syntheticDemo: true, generatedAt: finishedAt,
        runId: runId, pipelineId: 'w11-local-pipeline', configFingerprint: hashCanonical({ demo: true, pipelineId: 'w11-local-pipeline' }), planFingerprint: hashCanonical({ demoPlan: true }),
        git: { head: head, dirty: dirty },
        summary: { taskCount: tasks.length, decision: decision, gateDecision: w10Report.decision, gateExitCode: w10Report.exitCode, checklistStatus: checklist ? checklist.status : null, deliveryReady: false },
        tasks: tasks.map(function (t) { return { id: t.id, type: t.type, status: t.status, exitCode: t.exitCode, durationMs: t.durationMs, retryCount: t.retryCount, restored: false, reasonCodes: t.reasonCodes.slice() }; }),
        evidence: { localSummary: localSummary, w09Report: w09Report, w10Report: w10Report },
        evidenceFingerprint: hash('placeholder'),
        limitations: LIMITATIONS.slice(4).concat(['合成演示归档快照不可作为真实项目检查原件。']),
        archiveFingerprint: hash('placeholder')
      };
      archiveObj = finalizeArchive(archiveObj);
      var receipt = {
        format: RECEIPT_FORMAT, formatVersion: RECEIPT_VERSION, rulesVersion: RULES_VERSION, receiptKind: 'synthetic-demo', syntheticDemo: true,
        localAdviceOnly: true, mergeAuthority: 'not-granted',
        notice: '合成演示回执：非真实证据，永不真实通过，不是合并、发布或审批权限。',
        generatedAt: finishedAt, runId: runId, pipelineId: 'w11-local-pipeline', pipelineStatus: 'completed',
        decision: decision, decisionLabel: DECISION_LABELS[decision], exitCode: EXIT_CODES[decision],
        configFingerprint: hashCanonical({ demo: true, pipelineId: 'w11-local-pipeline' }), planFingerprint: hashCanonical({ demoPlan: true }), restoredFromRunId: null,
        git: { head: head, dirty: dirty }, timing: { startedAt: startedAt, finishedAt: finishedAt, durationMs: Date.parse(finishedAt) - Date.parse(startedAt) },
        limits: { maxConcurrency: 1, taskCount: tasks.length }, summary: summary, tasks: tasks, events: events,
        evidence: { localSummary: localSummary, w09Report: w09Report, w10Report: w10Report }, evidenceFingerprint: hash('placeholder'),
        inputs: [], archive: { present: true, alias: 'archive', ref: 'artifacts/archive/w11-archive.redacted.json', sha256: archiveObj.archiveFingerprint, bytes: 2048, formatVersion: ARCHIVE_VERSION },
        checklist: checklist, limitations: LIMITATIONS.slice(), policyBoundaries: POLICY_BOUNDARIES.slice(), receiptFingerprint: hash('placeholder')
      };
      return { receipt: finalizeReceipt(receipt), archive: archiveObj };
    }
    var current = buildReceipt(false);
    var previous = buildReceipt(true);
    return { current: current.receipt, archive: current.archive, previous: previous.receipt, previousArchive: previous.archive };
  }

  function serializeComparisonJson(comp) {
    if (!isPlainObject(comp) || comp.format !== COMPARISON_FORMAT || comp.formatVersion !== COMPARISON_VERSION || comp.rulesVersion !== RULES_VERSION) return null;
    if (!isHash64(comp.comparisonFingerprint) || hashCanonical(without(comp, 'comparisonFingerprint')) !== comp.comparisonFingerprint) return null;
    return JSON.stringify(comp, null, 2) + '\n';
  }
  function parseComparisonText(text) {
    if (typeof text !== 'string' || text.length > MAX_RECEIPT_BYTES) return fail('W11 对比文本无效或超过上限');
    var raw;
    try { raw = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text); } catch (e) { return fail('W11 对比不是有效 JSON'); }
    if (!isPlainObject(raw) || raw.format !== COMPARISON_FORMAT || raw.formatVersion !== COMPARISON_VERSION || raw.rulesVersion !== RULES_VERSION) return fail('W11 对比格式或版本无效');
    if (!isHash64(raw.comparisonFingerprint) || hashCanonical(without(raw, 'comparisonFingerprint')) !== raw.comparisonFingerprint) return fail('W11 对比指纹不匹配');
    return { ok: true, comparison: raw };
  }

  var api = {
    W11_PLAN_FORMAT: PLAN_FORMAT, W11_PLAN_VERSION: PLAN_VERSION,
    W11_RECEIPT_FORMAT: RECEIPT_FORMAT, W11_RECEIPT_VERSION: RECEIPT_VERSION,
    W11_ARCHIVE_FORMAT: ARCHIVE_FORMAT, W11_ARCHIVE_VERSION: ARCHIVE_VERSION,
    W11_CHECKLIST_FORMAT: CHECKLIST_FORMAT, W11_CHECKLIST_VERSION: CHECKLIST_VERSION,
    W11_COMPARISON_FORMAT: COMPARISON_FORMAT, W11_COMPARISON_VERSION: COMPARISON_VERSION,
    W11_RULES_VERSION: RULES_VERSION, W11_MAX_CONFIG_BYTES: MAX_CONFIG_BYTES,
    W11_MAX_RECEIPT_BYTES: MAX_RECEIPT_BYTES, W11_MAX_LOG_BYTES: MAX_LOG_BYTES,
    W11_MAX_TASKS: MAX_TASKS, W11_MAX_EVENT_COUNT: MAX_EVENT_COUNT,
    W11_TASK_TYPES: TASK_TYPES, W11_TASK_STATUSES: TASK_STATUSES,
    W11_SEMANTIC_STATUSES: SEMANTIC_STATUSES, W11_TERMINAL_STATUSES: TERMINAL_STATUSES,
    W11_DECISIONS: DECISIONS, W11_DECISION_LABELS: DECISION_LABELS, W11_EXIT_CODES: EXIT_CODES,
    W11_LIMITATIONS: LIMITATIONS, W11_POLICY_BOUNDARIES: POLICY_BOUNDARIES,
    w11CreateDefaultPlan: createDefaultPlan,
    w11ValidatePlan: validatePlan,
    w11ValidateChecklist: validateChecklist,
    w11FinalizeChecklist: finalizeChecklist,
    w11ChecklistSummary: checklistSummary,
    w11ValidateArchive: validateArchive,
    w11FinalizeArchive: finalizeArchive,
    w11ValidateReceipt: validateReceipt,
    w11FinalizeReceipt: finalizeReceipt,
    w11SerializeReceiptJson: serializeReceiptJson,
    w11ParseReceiptText: parseReceiptText,
    w11SerializeArchiveJson: serializeArchiveJson,
    w11SerializeChecklistJson: serializeChecklistJson,
    w11RenderReceiptMarkdown: renderReceiptMarkdown,
    w11RenderChecklistMarkdown: renderChecklistMarkdown,
    w11CompareReceipts: compareReceipts,
    w11RenderComparisonMarkdown: renderComparisonMarkdown,
    w11SerializeComparisonJson: serializeComparisonJson,
    w11ParseComparisonText: parseComparisonText,
    w11BuildSyntheticBundle: buildDemoBundle,
    w11HashCanonical: hashCanonical,
    w11SafeText: safeText,
    w11ValidateSafeJson: validateSafeJson,
    w11Clone: clone
  };
  root.W11Core = api;
})(typeof globalThis !== 'undefined' ? globalThis : this);
