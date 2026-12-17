/*
 * W12 本机回环控制台前端（无第三方脚本、无内联脚本/样式、无 localStorage/sessionStorage、
 * 无 innerHTML 数据注入、无外网请求）。仅在 127.0.0.1 本机回环 HTTP 页面连接同源 API；
 * 直接以 file:// 打开时保持零网络（可查看受控演示与离线快照校验）。
 */
(function () {
  'use strict';

  var isLoopbackHttp = window.location.protocol === 'http:' && window.location.hostname === '127.0.0.1' && window.location.port !== '';
  var metaCsrf = document.querySelector('meta[name="w12-csrf"]');
  var csrfToken = metaCsrf ? (metaCsrf.getAttribute('content') || '') : '';
  if (csrfToken === '__W12_CSRF__') csrfToken = '';

  var LINE_DEFS = [
    { line: 'A', name: 'A 参考核心不变量', scope: 'A 线固定小型不变量套件（W07 白名单）', integrated: true },
    { line: 'R', name: 'R 素材预览核心逻辑', scope: 'R 线固定小型核心逻辑套件（W07 白名单）', integrated: true },
    { line: 'H', name: 'H 栖光资产一致性', scope: 'W 侧只读资产一致性核验（非真人动态验收）', integrated: true },
    { line: 'iOS', name: 'iOS 渲染宿主逻辑', scope: 'iOS 渲染宿主逻辑套件（非设备/非整线）', integrated: true },
    { line: 'V', name: 'V 线', scope: '无已授权工程适配器，未接入；不执行、不伪造', integrated: false },
    { line: 'T', name: 'T 线', scope: '无已授权工程适配器，未接入；不执行、不伪造', integrated: false },
    { line: 'D', name: 'D 线', scope: '无已授权工程适配器，未接入；不执行、不伪造', integrated: false },
    { line: 'W', name: 'W 工作台验证与流水线入口', scope: 'W09 多线巡检 / W11 完整默认计划 / 恢复与回读', integrated: true }
  ];

  var DEMO_TASKS = [
    {
      id: 'demo-w12-0001', demo: true, action: 'run-w11-full', label: 'W11 完整默认计划（受控演示）',
      line: null, state: 'completed', outcome: 'blocked', exitCode: 20, durationMs: 12345,
      diagnosis: '受控演示：W11 默认计划因门禁阻断退出码 20；非真实执行、不产生任何证据',
      impact: '受控演示：门禁阻断/失败不可交付，不授予合并。',
      advice: '受控演示：查看失败阶段后修复并重试或显式恢复；真实执行请启动本机服务后点击按钮。',
      waitReason: null, waitDetail: null,
      resource: { basis: '受控演示固定样例（非实时测量）', durationMs: 12345, cpuAvailable: false, cpuBasis: '受控演示：未采集（缺测）', memoryAvailable: false, memoryBasis: '受控演示：未采集（缺测）' },
      engineering: { demo: true, decision: 'blocked', gateDecision: 'blocked', checklistStatus: 'not-ready', deliveryReady: false, note: '非真实执行结果，不写入实时任务列表' },
      sourceTaskId: null, retriedFromTaskId: null, dependencies: [], planGraph: [], artifacts: {}, source: { runner: 'controlled-demo', evidenceDirs: [] }, events: [
        { at: '2026-01-01T00:00:00.000Z', type: 'task-queued', stage: null, message: '受控演示：任务排队（非真实）', exitCode: null },
        { at: '2026-01-01T00:00:01.000Z', type: 'task-finished', stage: 'pipeline', message: '受控演示：示例结束（非真实）', exitCode: 20 }
      ]
    },
    {
      id: 'demo-w12-0002', demo: true, action: 'run-line', label: 'A 线小型验证（受控演示）',
      line: 'A', state: 'completed', outcome: 'passed', exitCode: 0, durationMs: 420,
      diagnosis: '受控演示：A 线小型套件示例通过；不代表整线或工程通过，非真实执行',
      impact: '受控演示：仅小型套件示例，不授予合并。',
      advice: '受控演示：真实执行请启动本机服务后点击 A 线按钮。',
      waitReason: null, waitDetail: null,
      resource: { basis: '受控演示固定样例（非实时测量）', durationMs: 420, cpuAvailable: false, cpuBasis: '受控演示：未采集（缺测）', memoryAvailable: false, memoryBasis: '受控演示：未采集（缺测）' },
      engineering: { demo: true, line: 'A', exitCode: 0, note: '受控演示：非真实执行结果' },
      sourceTaskId: null, retriedFromTaskId: null, dependencies: [], planGraph: [], artifacts: {}, source: { runner: 'controlled-demo', evidenceDirs: [] }, events: [
        { at: '2026-01-01T00:00:00.000Z', type: 'task-queued', stage: null, message: '受控演示：排队（非真实）', exitCode: null },
        { at: '2026-01-01T00:00:01.000Z', type: 'task-finished', stage: 'A', message: '受控演示：示例结束（非真实）', exitCode: 0 }
      ]
    }
  ];

  var els = {};
  var state = null;
  var connected = false;
  var sessionInvalid = false;
  var selectedTaskId = null;
  var filterState = 'all';
  var filterQuery = '';
  var actionBusy = false;
  var demoMode = false;
  var pollTimer = null;
  var pollPromise = null;
  var lastSig = null;
  var lastListSig = null;
  var lastDetailSig = null;
  var lastEventsSig = null;
  var renderedDetailTaskId = null;
  var lineCards = {};
  var offlineSnapshot = null;

  function $(id) { return document.getElementById(id); }

  function clearChildren(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function setText(id, text) {
    var node = $(id);
    if (node) node.textContent = text === undefined || text === null ? '' : String(text);
  }

  function stateLabel(value) {
    var map = { queued: '排队中', running: '运行中', completed: '已完成', canceled: '已取消', 'timed-out': '超时', error: '执行错误' };
    return map[value] || String(value || '—');
  }

  function outcomeLabel(value) {
    var map = {
      pending: '等待结果', passed: '通过（仅本地/小套件）', warning: '告警/警告', blocked: '阻断', insufficient: '证据不足',
      'check-failed': '检查未通过', canceled: '已取消', 'timed-out': '超时', error: '错误'
    };
    return map[value] || String(value || '—');
  }

  function actionLabel(value) {
    var map = { 'run-line': '单线小型验证', 'run-patrol': '统一多线巡检（W09）', 'run-w11-full': 'W11 完整默认计划', 'w11-resume': 'W11 显式恢复', 'w11-verify': 'W11 回读校验' };
    return map[value] || String(value || '—');
  }

  function waitLabel(reason) {
    var map = {
      queued: '等待调度', 'exclusive-wait': '独占等待', 'exclusive-running': '当前独占任务占用', 'queued-behind-exclusive': '前方独占任务优先',
      'concurrency-limit': '并发槽位已满', 'pending-limit': '待处理上限', 'server-shutdown': '服务关闭'
    };
    return map[reason] || String(reason || '—');
  }

  function formatMs(value) {
    if (typeof value !== 'number' || !isFinite(value)) return '—';
    if (value < 1000) return Math.round(value) + ' ms';
    return (value / 1000).toFixed(2) + ' s';
  }

  function formatDurationLimit(ms) {
    if (typeof ms !== 'number' || !isFinite(ms)) return '—';
    var minutes = Math.round(ms / 60000);
    return minutes >= 1 ? minutes + ' 分钟' : formatMs(ms);
  }

  function formatTime(iso) {
    if (typeof iso !== 'string' || !iso) return '—';
    return iso.replace('T', ' ').replace(/\.\d{3}Z$/, 'Z');
  }

  function stageStatusLabel(value) {
    var map = {
      pending: '待执行', queued: '排队中', running: '运行中', retry: '重试中', passed: '通过', warning: '警告',
      blocked: '阻断', insufficient: '证据不足', 'check-failed': '检查未通过', skipped: '已跳过', canceled: '已取消',
      'timed-out': '超时', error: '错误'
    };
    return map[value] || String(value || '—');
  }

  function timingLabel(value) {
    var map = {
      'w12-wall-clock': '仅 W12 墙钟监督（无资源采样）',
      'post-run-summary': 'W12 墙钟 + 任务后 rusage 汇总（非实时）',
      'mixed-supervision-and-post-run-summary': 'W12 墙钟 + 各线任务后 rusage 汇总（非实时）'
    };
    return map[value] || String(value || '—');
  }

  function lineSourceLabel(value) {
    var map = {
      'w07-profile': 'W07 真实回执', 'w09-patrol': 'W09 巡检报告', 'w11-pipeline': 'W11 本地检查',
      'not-integrated': '未接入/未运行', 'not-provided': '未提供（不虚构）'
    };
    return map[value] || String(value || '—');
  }

  function lineStatusLabel(value) {
    var map = {
      passed: '通过（小套件）', failed: '失败', skipped: '跳过', 'no-tests': '无测试', incomplete: '不完整',
      'not-run': '未运行', 'not-provided': '未提供', unknown: '未知'
    };
    return map[value] || String(value || '—');
  }

  function formatNumber(value, digits) {
    if (typeof value !== 'number' || !isFinite(value)) return '—';
    return value.toFixed(typeof digits === 'number' ? digits : 2).replace(/\.?0+$/, '');
  }

  function serverNowIso() {
    if (state && typeof state.serverTime === 'string' && isFinite(Date.parse(state.serverTime))) return state.serverTime;
    return new Date().toISOString();
  }

  function elapsedSince(startIso) {
    if (typeof startIso !== 'string' || !isFinite(Date.parse(startIso))) return null;
    var ms = Date.parse(serverNowIso()) - Date.parse(startIso);
    return ms >= 0 ? ms : null;
  }

  function currentStageFor(task) {
    if (!task) return null;
    if (task.liveStage && typeof task.liveStage === 'object') return task.liveStage;
    if (Array.isArray(task.stages)) {
      var running = task.stages.filter(function (s) { return s.status === 'running' || s.status === 'retry'; });
      if (running.length) return running[running.length - 1];
      var finished = task.stages.filter(function (s) { return s.finishedAt; });
      if (finished.length) return finished[finished.length - 1];
      if (task.stages.length) return task.stages[task.stages.length - 1];
    }
    return null;
  }

  function stageElapsedText(stage, task) {
    if (!stage) return '—';
    if (typeof stage.durationMs === 'number' && isFinite(stage.durationMs)) return formatMs(stage.durationMs);
    if ((stage.status === 'running' || stage.status === 'retry') && stage.startedAt) {
      var elapsed = elapsedSince(stage.startedAt);
      return elapsed === null ? '运行中（W12 墙钟）' : formatMs(elapsed) + '（W12 墙钟，进行中）';
    }
    return '—';
  }

  function createFold(parent, key, summaryText, inline) {
    var details = document.createElement('details');
    details.className = inline ? 'w12-inline-fold' : 'w12-fold';
    details.setAttribute('data-fold', key);
    var summary = document.createElement('summary');
    summary.textContent = summaryText;
    details.appendChild(summary);
    parent.appendChild(details);
    return details;
  }

  function appendResourceSummary(parent, res) {
    res = res && typeof res === 'object' ? res : {};
    var dl = el('dl', 'w12-kv w12-kv-compact');
    addKv(dl, '计时类型', timingLabel(res.measurementTiming));
    addKv(dl, 'W12 监督耗时', formatMs(res.durationMs));
    var cpuText;
    if (res.cpuAvailable) {
      if (typeof res.cpuAvgPct === 'number') {
        cpuText = '汇总均值 ' + formatNumber(res.cpuAvgPct, 2) + '%'
          + (typeof res.logicalCpus === 'number' ? '（' + res.logicalCpus + ' 逻辑核）' : '')
          + ' · 任务后 rusage 汇总，非实时采样'
          + (typeof res.cpuTimeMs === 'number' ? ' · CPU 时间 ' + formatNumber(res.cpuTimeMs, 0) + ' ms' : '');
      } else {
        cpuText = '逐线见下表（多线任务不虚构单一均值） · 任务后 rusage 汇总，非实时采样';
      }
    } else {
      cpuText = '未采集（缺测）：' + (res.cpuBasis || '未提供口径');
    }
    addKv(dl, 'CPU', cpuText);
    var memText;
    if (res.memoryAvailable) {
      if (typeof res.memoryPeakMB === 'number') {
        memText = '峰值 ' + formatNumber(res.memoryPeakMB, 2) + ' ' + (res.rssUnit || 'MB') + ' · 任务后 rusage 汇总，非实时采样';
      } else {
        memText = '逐线见下表（多线任务不虚构单一峰值） · 任务后 rusage 汇总，非实时采样';
      }
    } else {
      memText = '未采集（缺测）：' + (res.memoryBasis || '未提供口径');
    }
    addKv(dl, '内存', memText);
    parent.appendChild(dl);
  }

  function appendResourceDetails(parent, res) {
    res = res && typeof res === 'object' ? res : {};
    var fold = createFold(parent, 'resource-detail', '资源口径详细说明（W12 墙钟 / 任务后 rusage 汇总 / 缺测依据）');
    var dl = el('dl', 'w12-kv');
    addKv(dl, '耗时口径', res.basis || '—');
    addKv(dl, 'CPU 口径', res.cpuBasis || '—');
    if (typeof res.cpuTimeMs === 'number') addKv(dl, 'CPU 时间', formatNumber(res.cpuTimeMs, 0) + ' ms');
    if (res.logicalCpus) addKv(dl, '逻辑核数', String(res.logicalCpus));
    addKv(dl, '内存口径', res.memoryBasis || '—');
    if (res.rssUnit) addKv(dl, '内存单位', res.rssUnit);
    if (res.resourceScope || res.resourceMethod) addKv(dl, '采样范围/方法', [res.resourceScope, res.resourceMethod].filter(Boolean).join(' / '));
    addKv(dl, '口径说明', res.note || '—');
    fold.appendChild(dl);
  }

  function appendLineSummaryGrid(parent, task) {
    var defs = LINE_DEFS;
    var byLine = {};
    if (task && Array.isArray(task.lineSummaries)) {
      task.lineSummaries.forEach(function (row) { if (row && typeof row.line === 'string') byLine[row.line] = row; });
    }
    var grid = el('div', 'w12-line-summary-grid');
    defs.forEach(function (def) {
      var row = byLine[def.line];
      var fallbackSource = def.integrated ? 'not-provided' : 'not-integrated';
      var fallbackStatus = def.integrated ? 'not-provided' : 'not-run';
      var fallbackNote = def.integrated
        ? '本次任务未提供该线逐线测试/资源摘要（未执行或未提供，不虚构）'
        : '未接入/未运行缺口（非失败）；不执行、不伪造';
      var item = el('article', 'w12-line-summary-card');
      item.setAttribute('data-line-summary', def.line);
      if (!row) item.setAttribute('data-summary-missing', 'true');
      var head = el('div', 'w12-line-summary-head');
      head.appendChild(el('span', 'w12-line-badge', def.line));
      head.appendChild(el('strong', '', def.name));
      item.appendChild(head);
      var source = row ? row.source : fallbackSource;
      var status = row ? row.status : fallbackStatus;
      item.appendChild(el('p', 'w12-summary-meta', lineSourceLabel(source) + ' · 状态 ' + lineStatusLabel(status)));
      var tests;
      if (row && typeof row.testsTotal === 'number') {
        tests = (typeof row.testsPassed === 'number' ? row.testsPassed : '—') + '/' + row.testsTotal + ' 通过'
          + ' · 失败 ' + (row.testsFailed === null || row.testsFailed === undefined ? '—' : row.testsFailed)
          + ' · 跳过 ' + (row.testsSkipped === null || row.testsSkipped === undefined ? '—' : row.testsSkipped);
      } else tests = '测试通过/总数：未提供';
      item.appendChild(el('p', 'w12-summary-tests', tests));
      if (row && row.failedTests) item.appendChild(el('p', 'w12-summary-fail', '失败定位：' + row.failedTests));
      var cpu = row && typeof row.cpuAvgPct === 'number' ? formatNumber(row.cpuAvgPct, 2) + '%' : '—';
      var mem = row && typeof row.memoryPeakMB === 'number' ? formatNumber(row.memoryPeakMB, 2) + ' ' + (row.rssUnit || 'MB') : '—';
      var resText = 'CPU ' + cpu + ' · 峰值内存 ' + mem;
      if (row && row.logicalCpus) resText += ' · ' + row.logicalCpus + ' 逻辑核';
      resText += ' · ' + (row && row.resourceAvailable ? '任务后 rusage 汇总' : (row ? '资源未采集/缺测' : '资源未提供'));
      item.appendChild(el('p', 'w12-summary-res', resText));
      if (row) {
        var headBits = [];
        if (row.warnings) headBits.push('警告 ' + row.warnings);
        if (row.failures) headBits.push('失败告警 ' + row.failures);
        if (row.w09Alerts) headBits.push('W09: ' + row.w09Alerts);
        if (row.w10Findings) headBits.push('W10: ' + row.w10Findings);
        if (headBits.length) item.appendChild(el('p', 'w12-summary-alert', headBits.join(' · ')));
        if (row.gaps) item.appendChild(el('p', 'w12-summary-gaps', '缺口：' + row.gaps));
        var fold = createFold(item, 'line-' + def.line + '-detail', '来源 / 说明 / 完整告警与缺口', true);
        fold.appendChild(el('p', 'w12-summary-note', '来源：' + lineSourceLabel(source) + (row.cause ? ' · cause=' + row.cause : '') + '；说明：' + (row.note || '—')));
        fold.appendChild(el('p', 'w12-summary-note',
          '警告 ' + (row.warnings === null || row.warnings === undefined ? '未提供' : row.warnings)
          + ' · 失败告警 ' + (row.failures === null || row.failures === undefined ? '未提供' : row.failures)
          + (row.w09Alerts ? ' · W09: ' + row.w09Alerts : '')
          + (row.w10Findings ? ' · W10: ' + row.w10Findings : '')
          + ' · 缺口：' + (row.gaps || '无')));
      } else {
        item.appendChild(el('p', 'w12-summary-note', fallbackNote));
      }
      grid.appendChild(item);
    });
    parent.appendChild(grid);
  }

  function reportSummaryLabels() {
    return {
      source: '来源（已校验）', validated: '校验状态', notes: '口径说明', day: '巡检日', baselineStatus: '基线状态',
      patrolHealthStatus: '巡检健康', runsTotal: '轮次记录数', alertsTotal: '告警总数', followUpCount: '待跟进告警',
      failureAlerts: '真实失败告警', warningAlerts: '其他告警/警告', confirmedRegressions: '已确认回归',
      coverageGaps: '覆盖缺口', compatibilityAlerts: '兼容性告警', retestsOnDay: '当日复验数', knownGaps: '已知缺口线',
      gaps: '缺口代码', localSuites: '本地检查组', localResults: '本地检查结果', localChecksStatus: '本地检查阶段状态',
      patrolStatus: 'W09 阶段状态', patrolExitCode: 'W09 退出码', gateDecision: 'W10 门禁决策', gateExitCode: 'W10 门禁退出码',
      findingCount: '门禁发现总数', blockedFindings: '阻断发现', warningFindings: '警告发现', waivedFindings: '已豁免发现',
      w09AlertsTotal: 'W09 告警总数', w09FollowUpCount: 'W09 待跟进', w09Failures: 'W09 失败分类', w09Warnings: 'W09 警告分类',
      w09KnownGaps: 'W09 已知缺口', w09Gaps: 'W09 缺口代码', w10FindingsByLine: '按线门禁发现'
    };
  }

  function appendReportSummary(parent, report) {
    if (!report || typeof report !== 'object') return;
    var labels = reportSummaryLabels();
    var bits = [String(report.source) + ' · ' + (report.validated === true ? '已校验（实际报告/回执回读校验）' : '未校验')];
    var briefKeys = ['localChecksStatus', 'patrolStatus', 'gateDecision', 'alertsTotal', 'followUpCount', 'failureAlerts', 'warningAlerts', 'confirmedRegressions', 'findingCount', 'blockedFindings', 'warningFindings'];
    briefKeys.forEach(function (key) {
      if (report[key] === undefined || report[key] === null) return;
      bits.push((labels[key] || key) + '=' + String(report[key]));
    });
    parent.appendChild(el('p', 'w12-report-brief', bits.join(' · ')));
    var keys = Object.keys(report).sort();
    var fold = createFold(parent, 'report-detail', '报告摘要全部字段（' + keys.length + ' 项）');
    var dl = el('dl', 'w12-kv');
    keys.forEach(function (key) {
      addKv(dl, labels[key] || key, report[key] === null || report[key] === undefined ? '—' : String(report[key]));
    });
    fold.appendChild(dl);
  }

  function notifyW13() {
    try {
      if (window.W13Console && typeof window.W13Console.sync === 'function') {
        window.W13Console.sync({ connected: connected, sessionInvalid: sessionInvalid, demoMode: demoMode, isLoopbackHttp: isLoopbackHttp, state: state });
      }
    } catch (error) { /* W13 前端隔离，不影响 W12 状态 */ }
  }

  function showAlert(title, messages) {
    if (!els.alert) return;
    els.alertTitle.textContent = title || '操作未完成';
    clearChildren(els.alertList);
    var list = Array.isArray(messages) ? messages : [messages];
    list.forEach(function (msg) {
      if (typeof msg !== 'string' || !msg) return;
      els.alertList.appendChild(el('li', '', msg));
    });
    els.alert.hidden = false;
  }

  function clearAlert() {
    if (!els.alert) return;
    els.alert.hidden = true;
    clearChildren(els.alertList);
  }

  function setConnection(kind, text) {
    if (!els.connectionPill) return;
    els.connectionPill.setAttribute('data-state', kind);
    els.connectionText.textContent = text;
  }

  function updateActionButtons() {
    var canUse = connected && !sessionInvalid && !demoMode && !actionBusy;
    Object.keys(lineCards).forEach(function (line) {
      var card = lineCards[line];
      if (!card) return;
      var def = card.def;
      if (!def.integrated) return;
      var buttons = card.root.querySelectorAll('button[data-w12-action]');
      Array.prototype.forEach.call(buttons, function (btn) {
        var action = btn.getAttribute('data-w12-action');
        if (action === 'run-line' || action === 'run-patrol') btn.disabled = !canUse;
        else if (action === 'run-w11-full') btn.disabled = !canUse || !(state && state.config && state.config.w11FullPlanAvailable);
      });
    });
    var detailButtons = els.detail ? els.detail.querySelectorAll('button[data-detail-action]') : [];
    Array.prototype.forEach.call(detailButtons, function (btn) {
      btn.disabled = actionBusy || btn.getAttribute('data-locked-disabled') === 'true';
    });
  }

  function renderLineCards() {
    if (!els.lineGrid) return;
    clearChildren(els.lineGrid);
    lineCards = {};
    LINE_DEFS.forEach(function (def) {
      var card = el('article', 'w12-line-card');
      card.setAttribute('data-line', def.line);
      card.setAttribute('data-integrated', def.integrated ? 'true' : 'false');
      var head = el('div', 'w12-line-head');
      head.appendChild(el('span', 'w12-line-badge', def.line));
      head.appendChild(el('h3', 'w12-line-name', def.name));
      card.appendChild(head);
      card.appendChild(el('p', 'w12-line-scope', def.scope));
      var latest = el('p', 'w12-line-latest', def.integrated ? '最近：暂无任务记录' : '未接入：无已授权工程适配器（不执行/不伪造）');
      card.appendChild(latest);
      var actions = el('div', 'w12-line-actions');
      if (def.integrated && def.line !== 'W') {
        var btn = el('button', 'btn btn-solid btn-small', '启动 ' + def.line + ' 线小验证');
        btn.type = 'button';
        btn.setAttribute('data-w12-action', 'run-line');
        btn.setAttribute('data-w12-line', def.line);
        btn.disabled = true;
        actions.appendChild(btn);
      } else if (def.line === 'W') {
        var w11 = el('button', 'btn btn-solid btn-small', '启动 W11 完整默认计划');
        w11.type = 'button'; w11.id = 'w12RunW11Btn'; w11.setAttribute('data-w12-action', 'run-w11-full'); w11.disabled = true;
        var patrol = el('button', 'btn btn-outline btn-small', '启动统一多线巡检（W09）');
        patrol.type = 'button'; patrol.id = 'w12RunPatrolBtn'; patrol.setAttribute('data-w12-action', 'run-patrol'); patrol.disabled = true;
        actions.appendChild(w11); actions.appendChild(patrol);
      } else {
        var disabled = el('button', 'btn btn-outline btn-small', '未接入（不执行）');
        disabled.type = 'button'; disabled.disabled = true; disabled.setAttribute('aria-disabled', 'true');
        actions.appendChild(disabled);
      }
      card.appendChild(actions);
      els.lineGrid.appendChild(card);
      lineCards[def.line] = { def: def, root: card, latest: latest };
    });
    Array.prototype.forEach.call(els.lineGrid.querySelectorAll('button[data-w12-action]'), function (btn) {
      btn.addEventListener('click', function () {
        var action = btn.getAttribute('data-w12-action');
        if (action === 'run-line') submitAction({ action: 'run-line', line: btn.getAttribute('data-w12-line') });
        else if (action === 'run-patrol') submitAction({ action: 'run-patrol' });
        else if (action === 'run-w11-full') submitAction({ action: 'run-w11-full' });
      });
    });
  }

  function renderStatsAndMeta() {
    if (!state) return;
    var st = state.stats || {};
    var lim = state.limits || {};
    setText('w12StatTotal', (st.retainedTasks !== undefined ? st.retainedTasks : 0) + ' / 创建 ' + (st.totalCreated !== undefined ? st.totalCreated : 0));
    setText('w12StatRunning', st.running !== undefined ? st.running : '—');
    setText('w12StatQueued', st.queued !== undefined ? st.queued : '—');
    setText('w12StatConc', '并发 ' + (lim.maxConcurrency || '—') + ' / 待处理 ' + (lim.maxPending || '—'));
    var rate = lim.rateLimit || {};
    setText('w12StatLimits', '历史 ' + (lim.historyLimit || '—') + ' / 限流 ' + (rate.maxSubmissions || '—') + ' 次每 ' + Math.round((rate.windowMs || 0) / 1000) + 's');
    setText('w12StatDuration', formatDurationLimit(lim.maxDurationMs));
    var cfg = state.config || {};
    var parentText = cfg.w11ArtifactParentConfigured
      ? 'W11 完整默认计划可用（安全外部父目录已由服务启动配置，前端无权改路径）'
      : 'W11 完整默认计划不可用（未配置安全外部 --artifact-parent / W11_TEST_EXTERNAL_PARENT）';
    setText('w12ConfigSummary', parentText);
    setText('w12W11ParentNote', parentText + '。默认计划包含 scripts/local_checks.py synthetic + W09 主轮/复验 + W10 门禁 + 归档/清单；仅真实 Git，无生产模拟开关。');
    setText('w12ServiceMeta', '本机回环 127.0.0.1:' + (window.location.port || '—') + ' · 内存历史 ' + (st.retainedTasks || 0) + '/' + (lim.historyLimit || '—') + ' · 任务完成≠工程全部通过');
    setText('w12LinesSummary', state.config && state.config.w11FullPlanAvailable
      ? '真实能力复用 W07/W09/W11；点击才启动，默认不运行；W11 完整计划可用'
      : '真实能力复用 W07/W09/W11；点击才启动，默认不运行；W11 完整计划未配置外部父目录');
  }

  function latestTaskFor(predicate) {
    if (!state || !Array.isArray(state.tasks)) return null;
    var sorted = state.tasks.slice().sort(function (a, b) { return (b.seq || 0) - (a.seq || 0); });
    for (var i = 0; i < sorted.length; i += 1) if (predicate(sorted[i])) return sorted[i];
    return null;
  }

  function renderLineLatest() {
    LINE_DEFS.forEach(function (def) {
      var card = lineCards[def.line];
      if (!card) return;
      if (!def.integrated) { card.latest.textContent = '未接入：无已授权工程适配器（不执行/不伪造）'; return; }
      var task = null;
      if (def.line === 'W') {
        task = latestTaskFor(function (t) { return t.action === 'run-w11-full' || t.action === 'w11-resume' || t.action === 'w11-verify' || t.action === 'run-patrol'; });
      } else {
        task = latestTaskFor(function (t) { return t.action === 'run-line' && t.line === def.line; });
      }
      if (!task) { card.latest.textContent = '最近：暂无任务记录'; return; }
      var exit = task.exitCode === null || task.exitCode === undefined ? '—' : String(task.exitCode);
      card.latest.textContent = '最近：' + (task.label || actionLabel(task.action)) + ' · ' + stateLabel(task.state) + ' / ' + outcomeLabel(task.outcome) + ' · 退出码 ' + exit + ' · ' + task.id;
    });
  }

  function taskMatchesFilter(task) {
    if (filterState !== 'all' && task.state !== filterState) return false;
    if (filterQuery) {
      var hay = [task.id, task.label, task.action, task.line, task.diagnosis, task.outcome, task.state, task.sourceTaskId, task.retriedFromTaskId]
        .filter(function (x) { return typeof x === 'string'; }).join(' ').toLowerCase();
      if (hay.indexOf(filterQuery) === -1) return false;
    }
    return true;
  }

  function captureContainerContext(container, includeWindow) {
    var ctx = { folds: {}, scrolls: {}, active: null, windowScroll: includeWindow ? window.scrollY : null };
    if (!container) return ctx;
    Array.prototype.forEach.call(container.querySelectorAll('details[data-fold]'), function (d) {
      if (d.open) ctx.folds[d.getAttribute('data-fold')] = true;
    });
    Array.prototype.forEach.call(container.querySelectorAll('[data-scroll-key]'), function (n) {
      ctx.scrolls[n.getAttribute('data-scroll-key')] = n.scrollTop;
    });
    var active = document.activeElement;
    if (active && container.contains(active)) {
      var fold = active.closest ? active.closest('details[data-fold]') : null;
      if (active.tagName === 'SUMMARY' && fold) {
        ctx.active = { type: 'fold', key: fold.getAttribute('data-fold') };
      } else if (active.id) {
        ctx.active = { type: 'id', value: active.id };
      } else if (active.hasAttribute('data-detail-action')) {
        ctx.active = { type: 'attr', name: 'data-detail-action', value: active.getAttribute('data-detail-action') };
      } else if (active.hasAttribute('data-task-id')) {
        ctx.active = { type: 'attr', name: 'data-task-id', value: active.getAttribute('data-task-id') };
      }
    }
    return ctx;
  }

  function findElementByAttr(container, name, value) {
    if (!container) return null;
    var nodes = container.querySelectorAll('[' + name + ']');
    for (var i = 0; i < nodes.length; i += 1) {
      if (nodes[i].getAttribute(name) === value) return nodes[i];
    }
    return null;
  }

  function restoreContainerContext(container, ctx) {
    if (!container || !ctx) return;
    Object.keys(ctx.folds).forEach(function (key) {
      var d = findElementByAttr(container, 'data-fold', key);
      if (d && d.tagName === 'DETAILS') d.open = true;
    });
    Object.keys(ctx.scrolls).forEach(function (key) {
      var n = findElementByAttr(container, 'data-scroll-key', key);
      if (n) n.scrollTop = ctx.scrolls[key];
    });
    var target = null;
    if (ctx.active) {
      if (ctx.active.type === 'fold') {
        var fd = findElementByAttr(container, 'data-fold', ctx.active.key);
        if (fd) target = fd.querySelector('summary');
      } else if (ctx.active.type === 'id') {
        target = document.getElementById(ctx.active.value);
        if (target && !container.contains(target)) target = null;
      } else if (ctx.active.type === 'attr') {
        target = findElementByAttr(container, ctx.active.name, ctx.active.value);
      }
    }
    if (target && !target.disabled && typeof target.focus === 'function') {
      try { target.focus({ preventScroll: true }); } catch (error) { try { target.focus(); } catch (inner) { /* 已移除 */ } }
    }
    if (typeof ctx.windowScroll === 'number') {
      try { window.scrollTo(0, ctx.windowScroll); } catch (error) { /* 忽略 */ }
    }
  }

  function renderTaskList(options) {
    var preserve = !!(options && options.preserve === true);
    var activeTaskId = null;
    if (preserve) {
      var active = document.activeElement;
      if (active && els.taskList.contains(active) && active.hasAttribute('data-task-id')) activeTaskId = active.getAttribute('data-task-id');
    }
    var prevScroll = els.taskList.scrollTop;
    clearChildren(els.taskList);
    var tasks = state && Array.isArray(state.tasks) ? state.tasks.slice().sort(function (a, b) { return (b.seq || 0) - (a.seq || 0); }) : [];
    var filtered = tasks.filter(taskMatchesFilter);
    setText('w12TaskCount', filtered.length === tasks.length ? ('真实任务 ' + tasks.length + ' 条') : ('显示 ' + filtered.length + ' / 真实任务 ' + tasks.length + ' 条'));
    filtered.forEach(function (task) {
      var item = document.createElement('button');
      item.type = 'button';
      item.className = 'w12-task-item';
      item.setAttribute('role', 'listitem');
      item.setAttribute('data-task-id', task.id);
      item.setAttribute('data-task-action', task.action);
      if (task.id === selectedTaskId) item.setAttribute('aria-current', 'true');
      var top = el('div', 'w12-task-item-top');
      top.appendChild(el('span', 'w12-chip', stateLabel(task.state))).setAttribute('data-state', task.state);
      var outcomeChip = el('span', 'w12-chip', outcomeLabel(task.outcome));
      outcomeChip.setAttribute('data-state', task.state); outcomeChip.setAttribute('data-outcome', task.outcome);
      top.appendChild(outcomeChip);
      top.appendChild(el('span', 'w12-task-title', task.label || actionLabel(task.action)));
      item.appendChild(top);
      var meta = el('div', 'w12-task-meta');
      meta.appendChild(el('span', 'w12-task-id', task.id));
      meta.appendChild(el('span', '', actionLabel(task.action) + (task.line ? ' · ' + task.line : '')));
      meta.appendChild(el('span', '', '退出码 ' + (task.exitCode === null || task.exitCode === undefined ? '—' : task.exitCode)));
      meta.appendChild(el('span', '', '耗时 ' + formatMs(task.durationMs)));
      if (task.retriedFromTaskId) meta.appendChild(el('span', '', '重试自 ' + task.retriedFromTaskId));
      if (task.sourceTaskId) meta.appendChild(el('span', '', '来源 ' + task.sourceTaskId));
      item.appendChild(meta);
      if (task.state === 'queued' && task.waitDetail) item.appendChild(el('div', 'w12-task-meta', '等待：' + task.waitDetail));
      else if (task.state === 'running') {
        var liveNow = currentStageFor(task);
        if (liveNow) {
          var listLive = el('div', 'w12-task-meta w12-live-stage',
            '当前阶段：' + (liveNow.label || liveNow.id) + '（' + liveNow.id + '）· ' + stageStatusLabel(liveNow.status) + ' · 已运行 ');
          var listElapsed = el('span', '', stageElapsedText(liveNow, task));
          listElapsed.setAttribute('data-list-live-elapsed', '1');
          listLive.appendChild(listElapsed);
          item.appendChild(listLive);
        }
        if (task.diagnosis) item.appendChild(el('div', 'w12-task-meta', task.diagnosis));
      } else if (task.diagnosis) item.appendChild(el('div', 'w12-task-meta', task.diagnosis));
      item.addEventListener('click', function () {
        selectedTaskId = task.id;
        renderTaskList({ preserve: true });
        renderTaskDetail({ preserve: false });
      });
      els.taskList.appendChild(item);
    });
    var empty = filtered.length === 0;
    els.emptyState.hidden = !empty;
    if (empty) {
      els.emptyState.textContent = (filterState !== 'all' || filterQuery)
        ? '没有符合当前筛选条件的任务；请清除筛选或等待新任务。'
        : '暂无真实任务。默认不执行任何任务，请在统一工程视图点击启动单线、统一多线巡检或 W11 完整默认计划。';
    }
    if (preserve) {
      els.taskList.scrollTop = prevScroll;
      if (activeTaskId) {
        var focusItem = findElementByAttr(els.taskList, 'data-task-id', activeTaskId);
        if (focusItem && !focusItem.disabled) {
          try { focusItem.focus({ preventScroll: true }); } catch (error) { try { focusItem.focus(); } catch (inner) { /* 忽略 */ } }
        }
      }
    } else {
      els.taskList.scrollTop = 0;
    }
  }

  function addKv(parent, key, value) {
    var row = el('div', '');
    row.appendChild(el('dt', '', key));
    row.appendChild(el('dd', '', value === undefined || value === null || value === '' ? '—' : String(value)));
    parent.appendChild(row);
  }

  function formatEngValue(value) {
    if (value === null || value === undefined) return '—';
    if (Array.isArray(value)) return value.length ? value.join(', ') : '[]';
    if (typeof value === 'object') {
      try { return JSON.stringify(value); } catch (error) { return '—'; }
    }
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    return String(value);
  }

  function createDetailActions(task) {
    var actions = el('div', 'w12-detail-actions w12-actions-top');
    function addButton(label, attr, handler, locked) {
      var b = el('button', 'btn btn-small btn-outline', label);
      b.type = 'button';
      b.setAttribute('data-detail-action', attr);
      b.disabled = actionBusy || locked === true;
      if (locked === true) b.setAttribute('data-locked-disabled', 'true');
      b.addEventListener('click', handler);
      actions.appendChild(b);
      return b;
    }
    var terminal = ['completed', 'canceled', 'timed-out', 'error'].indexOf(task.state) !== -1;
    if (task.state === 'queued' || task.state === 'running') {
      addButton(task.cancelRequested ? '取消请求已发送' : '取消任务', 'cancel', function () { cancelTask(task.id); }, task.cancelRequested === true);
    }
    if (terminal) addButton('重试到新记录', 'retry', function () { retryTask(task.id); });
    var hasReceipt = !!(task.artifacts && typeof task.artifacts.w11Receipt === 'string');
    var hasRunDir = !!(task.artifacts && typeof task.artifacts.w11EvidenceDir === 'string');
    if (terminal && hasReceipt) {
      addButton('W11 回读校验', 'verify', function () { submitAction({ action: 'w11-verify', sourceTaskId: task.id }); });
      if (hasRunDir) addButton('W11 显式恢复', 'resume', function () { submitAction({ action: 'w11-resume', sourceTaskId: task.id }); });
    }
    addButton('导出快照 JSON', 'export-json', function () { downloadPath('/api/tasks/' + task.id + '/export.json', 'w12-snapshot-' + task.id + '.json'); });
    addButton('导出快照 MD', 'export-md', function () { downloadPath('/api/tasks/' + task.id + '/export.md', 'w12-snapshot-' + task.id + '.md'); });
    if (hasReceipt) {
      addButton('导出 W11 回执 JSON', 'receipt-json', function () { downloadPath('/api/tasks/' + task.id + '/w11-receipt.json', 'w12-w11-receipt-' + task.id + '.json'); });
      addButton('导出 W11 回执 MD', 'receipt-md', function () { downloadPath('/api/tasks/' + task.id + '/w11-receipt.md', 'w12-w11-receipt-' + task.id + '.md'); });
    }
    return actions;
  }

  function renderTaskDetail(options) {
    if (!els.detail) return;
    var task = null;
    if (state && Array.isArray(state.tasks)) {
      for (var i = 0; i < state.tasks.length; i += 1) if (state.tasks[i].id === selectedTaskId) { task = state.tasks[i]; break; }
    }
    var preserve = !!(options && options.preserve !== false && task && renderedDetailTaskId === task.id);
    var ctx = preserve ? captureContainerContext(els.detail, true) : null;
    clearChildren(els.detail);
    if (!task) {
      renderedDetailTaskId = null;
      els.detail.removeAttribute('data-detail-task-id');
      els.detail.appendChild(el('h3', '', '任务详情'));
      els.detail.appendChild(el('p', 'w12-empty', isLoopbackHttp ? '尚未选择任务。点击左侧任务查看关键阶段、逐线结果与资源、时间线、依赖/来源链、影响与复验建议及导出操作。' : '离线打开：不连接本机服务；可载入受控演示或离线快照。请用终端启动 W12 服务后打开打印的 127.0.0.1 地址。'));
      return;
    }
    renderedDetailTaskId = task.id;
    els.detail.setAttribute('data-detail-task-id', task.id);
    var head = el('div', 'w12-task-item-top');
    var stateChip = el('span', 'w12-chip', stateLabel(task.state)); stateChip.setAttribute('data-state', task.state); head.appendChild(stateChip);
    var outcomeChip = el('span', 'w12-chip', outcomeLabel(task.outcome)); outcomeChip.setAttribute('data-state', task.state); outcomeChip.setAttribute('data-outcome', task.outcome); head.appendChild(outcomeChip);
    head.appendChild(el('span', 'w12-chip', '退出码 ' + (task.exitCode === null || task.exitCode === undefined ? '—' : task.exitCode)));
    els.detail.appendChild(head);
    els.detail.appendChild(el('h3', '', task.label || actionLabel(task.action)));
    els.detail.appendChild(el('p', 'w12-task-id', task.id + ' · ' + actionLabel(task.action) + (task.line ? ' · ' + task.line : '') + ' · 监督耗时 ' + formatMs(task.durationMs)));
    els.detail.appendChild(createDetailActions(task));

    if (task.state === 'queued') {
      els.detail.appendChild(el('h4', '', '等待原因与资源预算'));
      els.detail.appendChild(el('p', '', (task.waitDetail || '等待调度') + '（原因码：' + (task.waitReason || '—') + '）'));
    }

    els.detail.appendChild(el('h4', '', '诊断与影响说明'));
    els.detail.appendChild(el('p', 'w12-conclusion-diagnosis', task.diagnosis || '—'));
    var impactFold = createFold(els.detail, 'impact', '影响与复验建议 / 原因码');
    impactFold.appendChild(el('p', '', '影响：' + (task.impact || '—')));
    impactFold.appendChild(el('p', '', '复验/修复建议：' + (task.advice || '—')));
    if (Array.isArray(task.reasonCodes) && task.reasonCodes.length) impactFold.appendChild(el('p', 'w12-task-meta', '原因码：' + task.reasonCodes.join(', ')));

    var liveStage = currentStageFor(task);
    els.detail.appendChild(el('h4', '', '当前阶段（实时事件驱动，刷新可续看）'));
    if (liveStage) {
      var liveBanner = el('div', 'w12-live-banner');
      liveBanner.setAttribute('data-live-stage', liveStage.id);
      liveBanner.setAttribute('data-live-status', liveStage.status);
      liveBanner.appendChild(el('strong', '', (liveStage.label || liveStage.id) + '（' + liveStage.id + '）'));
      var liveStatusP = el('p', '', '状态：' + stageStatusLabel(liveStage.status) + '（' + liveStage.status + '） · 已用/耗时：');
      var detailElapsed = el('span', '', stageElapsedText(liveStage, task));
      detailElapsed.setAttribute('data-live-elapsed', '1');
      liveStatusP.appendChild(detailElapsed);
      liveStatusP.appendChild(document.createTextNode(' · 依赖：' + ((liveStage.dependsOn && liveStage.dependsOn.length) ? liveStage.dependsOn.join('、') : '无')));
      liveBanner.appendChild(liveStatusP);
      if (liveStage.startedAt || liveStage.finishedAt) {
        liveBanner.appendChild(el('p', 'w12-task-meta', '开始：' + formatTime(liveStage.startedAt) + '；结束：' + formatTime(liveStage.finishedAt) + (liveStage.exitCode !== null && liveStage.exitCode !== undefined ? '；退出码 ' + liveStage.exitCode : '')));
      }
      if (liveStage.message) liveBanner.appendChild(el('p', '', liveStage.message));
      els.detail.appendChild(liveBanner);
    } else {
      els.detail.appendChild(el('p', 'w12-empty', task.state === 'queued' ? '尚未启动阶段；等待调度。' : '暂无阶段事件。'));
    }

    els.detail.appendChild(el('h4', '', '资源与口径（明确区分 W12 墙钟、任务后采样汇总、无实时数据）'));
    appendResourceSummary(els.detail, task.resource || {});
    appendResourceDetails(els.detail, task.resource || {});

    els.detail.appendChild(el('h4', '', '逐线测试/资源/告警与缺口对比（任务后汇总，非实时）'));
    appendLineSummaryGrid(els.detail, task);

    els.detail.appendChild(el('h4', '', '阶段队列与依赖（状态/依赖/耗时）'));
    if (Array.isArray(task.stages) && task.stages.length) {
      var stageList = el('ul', 'w12-detail-list w12-stage-list');
      task.stages.forEach(function (st) {
        var li = el('li', 'w12-stage-row');
        li.setAttribute('data-stage-id', st.id);
        li.setAttribute('data-stage-status', st.status);
        li.appendChild(el('span', 'w12-chip', stageStatusLabel(st.status) + '（' + st.status + '）'));
        li.appendChild(document.createTextNode(' ' + (st.label || st.id) + '（' + st.id + '） · 依赖：' + ((st.dependsOn && st.dependsOn.length) ? st.dependsOn.join('、') : '无') + ' · 耗时：' + stageElapsedText(st, task) + (st.exitCode !== null && st.exitCode !== undefined ? ' · 退出码 ' + st.exitCode : '')));
        stageList.appendChild(li);
      });
      els.detail.appendChild(stageList);
      var stageDetailFold = createFold(els.detail, 'stage-detail', '阶段详细记录（消息 / 起止时间 / 退出码）');
      var sdList = el('ul', 'w12-detail-list');
      task.stages.forEach(function (st) {
        var li = el('li', '');
        li.appendChild(el('span', 'w12-task-stage', (st.label || st.id) + ' [' + st.id + ']：'));
        li.appendChild(document.createTextNode(stageStatusLabel(st.status) + ' · 开始 ' + formatTime(st.startedAt) + ' · 结束 ' + formatTime(st.finishedAt) + ' · 耗时 ' + stageElapsedText(st, task) + (st.exitCode !== null && st.exitCode !== undefined ? ' · 退出码 ' + st.exitCode : '') + (st.message ? ' · ' + st.message : '')));
        sdList.appendChild(li);
      });
      stageDetailFold.appendChild(sdList);
    } else {
      els.detail.appendChild(el('p', 'w12-empty', '无阶段记录'));
    }

    if (task.reportSummary && typeof task.reportSummary === 'object') {
      els.detail.appendChild(el('h4', '', '已校验实际报告/回执摘要（不笼统当性能提示/不显示整线通过）'));
      appendReportSummary(els.detail, task.reportSummary);
    }

    if (Array.isArray(task.planGraph) && task.planGraph.length) {
      var planFold = createFold(els.detail, 'plan', 'W11 默认计划依赖图（展开查看全部依赖）');
      var graph = el('ul', 'w12-detail-list');
      task.planGraph.forEach(function (stage) {
        graph.appendChild(el('li', '', stage.label + '（' + stage.id + '）依赖：' + (stage.dependsOn && stage.dependsOn.length ? stage.dependsOn.join('、') : '无（并行起点）')));
      });
      planFold.appendChild(graph);
    }

    if (Array.isArray(task.dependencies) && task.dependencies.length || task.sourceTaskId || task.retriedFromTaskId) {
      var depFold = createFold(els.detail, 'deps', '依赖 / 来源链');
      var depList = el('ul', 'w12-detail-list');
      (task.dependencies || []).forEach(function (dep) {
        var li = el('li', '');
        li.appendChild(document.createTextNode('来源任务：'));
        if (state.tasks.some(function (t) { return t.id === dep; })) {
          var link = el('button', 'w12-link-task', dep); link.type = 'button';
          link.addEventListener('click', function () { selectedTaskId = dep; renderTaskList({ preserve: false }); renderTaskDetail({ preserve: false }); });
          li.appendChild(link);
        } else li.appendChild(document.createTextNode(dep));
        depList.appendChild(li);
      });
      if (task.retriedFromTaskId) {
        var rli = el('li', '');
        rli.appendChild(document.createTextNode('重试来源：'));
        if (state.tasks.some(function (t) { return t.id === task.retriedFromTaskId; })) {
          var rlink = el('button', 'w12-link-task', task.retriedFromTaskId); rlink.type = 'button';
          rlink.addEventListener('click', function () { selectedTaskId = task.retriedFromTaskId; renderTaskList({ preserve: false }); renderTaskDetail({ preserve: false }); });
          rli.appendChild(rlink);
        } else rli.appendChild(document.createTextNode(task.retriedFromTaskId));
        depList.appendChild(rli);
      }
      depFold.appendChild(depList);
    }

    var metaFold = createFold(els.detail, 'timing', '时间与监督元数据');
    var meta = el('dl', 'w12-kv');
    addKv(meta, '状态/结果', stateLabel(task.state) + ' / ' + outcomeLabel(task.outcome));
    addKv(meta, '创建时间', formatTime(task.createdAt));
    addKv(meta, '开始时间', formatTime(task.startedAt));
    addKv(meta, '结束时间', formatTime(task.finishedAt));
    addKv(meta, '监督耗时', formatMs(task.durationMs));
    addKv(meta, '独占', task.exclusive ? '是' : '否');
    if (task.cancelRequested) addKv(meta, '取消请求', '已请求取消（等待子进程树清理完成）');
    metaFold.appendChild(meta);

    var engKeys = task.engineering && typeof task.engineering === 'object' ? Object.keys(task.engineering).sort() : [];
    if (engKeys.length) {
      var engFold = createFold(els.detail, 'engineering', '工程结果字段（' + engKeys.length + ' 项，真实告警/失败/缺证/退出码保留）');
      var engDl = el('dl', 'w12-kv');
      engKeys.forEach(function (key) { addKv(engDl, key, formatEngValue(task.engineering[key])); });
      engFold.appendChild(engDl);
    }

    var dirs = task.source && Array.isArray(task.source.evidenceDirs) ? task.source.evidenceDirs : [];
    if (dirs.length) {
      var dirFold = createFold(els.detail, 'evidence-dirs', '来源链证据目录（相对路径，旧证据不覆盖）');
      var dirList = el('ul', 'w12-detail-list');
      dirs.forEach(function (dir) { dirList.appendChild(el('li', '', dir)); });
      dirFold.appendChild(dirList);
    }

    var events = Array.isArray(task.events) ? task.events : [];
    var eventsFold = createFold(els.detail, 'events', '阶段/事件时间线（本任务 · ' + events.length + ' 条）');
    if (!events.length) eventsFold.appendChild(el('p', '', '暂无事件'));
    else {
      var evScroll = el('div', 'w12-scroll-region');
      evScroll.setAttribute('data-scroll-key', 'detail-events');
      evScroll.setAttribute('tabindex', '0');
      evScroll.setAttribute('role', 'region');
      evScroll.setAttribute('aria-label', '阶段与事件时间线（可键盘上下滚动）');
      var evList = el('ul', 'w12-detail-list');
      events.forEach(function (ev) {
        var li = el('li', '');
        li.appendChild(el('span', 'w12-event-time', formatTime(ev.at) + ' '));
        li.appendChild(el('span', 'w12-task-stage', ev.type + (ev.stage ? ' [' + ev.stage + ']' : '') + (ev.status ? '（' + ev.status + '）' : '') + '：'));
        li.appendChild(document.createTextNode(ev.message + (ev.exitCode !== null && ev.exitCode !== undefined ? '（退出码 ' + ev.exitCode + '）' : '') + (typeof ev.durationMs === 'number' ? '（耗时 ' + formatMs(ev.durationMs) + '）' : '')));
        evList.appendChild(li);
      });
      evScroll.appendChild(evList);
      eventsFold.appendChild(evScroll);
    }

    if (preserve) restoreContainerContext(els.detail, ctx);
  }

  function renderEvents(options) {
    if (!els.eventFeed) return;
    var preserve = !!(options && options.preserve === true);
    var prevScroll = els.eventFeed.scrollTop;
    clearChildren(els.eventFeed);
    var events = state && Array.isArray(state.events) ? state.events.slice(-30).reverse() : [];
    setText('w12EventsMeta', events.length ? ('最近 ' + events.length + ' 条事件（轮询更新）') : '尚无事件');
    els.eventsEmpty.hidden = events.length !== 0;
    events.forEach(function (ev) {
      var li = el('li', '');
      li.appendChild(el('span', 'w12-event-time', formatTime(ev.at) + ' · '));
      li.appendChild(el('span', 'w12-task-stage', ev.type + (ev.stage ? ' [' + ev.stage + ']' : '') + '：'));
      li.appendChild(document.createTextNode(ev.message + (ev.taskId ? ' · ' + ev.taskId : '') + (ev.exitCode !== null && ev.exitCode !== undefined ? '（退出码 ' + ev.exitCode + '）' : '')));
      els.eventFeed.appendChild(li);
    });
    if (preserve) els.eventFeed.scrollTop = prevScroll;
  }

  function updateLiveElapsedLabels() {
    if (!state || !Array.isArray(state.tasks)) return;
    var task = null;
    for (var i = 0; i < state.tasks.length; i += 1) if (state.tasks[i].id === selectedTaskId) { task = state.tasks[i]; break; }
    if (!task) return;
    var live = currentStageFor(task);
    if (!live) return;
    if (els.detail) {
      var liveSpan = els.detail.querySelector('[data-live-elapsed]');
      if (liveSpan) liveSpan.textContent = stageElapsedText(live, task);
    }
    if (els.taskList) {
      var item = findElementByAttr(els.taskList, 'data-task-id', task.id);
      if (item) {
        var listSpan = item.querySelector('[data-list-live-elapsed]');
        if (listSpan) listSpan.textContent = stageElapsedText(live, task);
      }
    }
  }

  function renderFromState(force) {
    if (!state || demoMode) return;
    renderStatsAndMeta();
    if (Array.isArray(state.lines) && state.lines.length) {
      state.lines.forEach(function (lineDef) {
        var def = LINE_DEFS.filter(function (d) { return d.line === lineDef.line; })[0];
        if (def && lineDef.integrated === false) def.integrated = false;
      });
    }
    if (!selectedTaskId || !state.tasks || !state.tasks.some(function (t) { return t.id === selectedTaskId; })) {
      var running = (state.tasks || []).filter(function (t) { return t.state === 'running'; }).sort(function (a, b) { return (b.seq || 0) - (a.seq || 0); })[0];
      var newest = (state.tasks || []).slice().sort(function (a, b) { return (b.seq || 0) - (a.seq || 0); })[0];
      selectedTaskId = running ? running.id : (newest ? newest.id : null);
    }
    renderLineLatest();
    var listSig = JSON.stringify({ tasks: state.tasks, selectedTaskId: selectedTaskId, filterState: filterState, filterQuery: filterQuery });
    if (force || listSig !== lastListSig) {
      lastListSig = listSig;
      renderTaskList({ preserve: true });
    }
    var selected = null;
    if (Array.isArray(state.tasks)) {
      for (var i = 0; i < state.tasks.length; i += 1) if (state.tasks[i].id === selectedTaskId) { selected = state.tasks[i]; break; }
    }
    var detailSig = JSON.stringify({ selectedTaskId: selectedTaskId, task: selected });
    if (force || detailSig !== lastDetailSig) {
      lastDetailSig = detailSig;
      renderTaskDetail({ preserve: true });
    }
    var eventsSig = JSON.stringify(state.events || []);
    if (force || eventsSig !== lastEventsSig) {
      lastEventsSig = eventsSig;
      renderEvents({ preserve: true });
    }
    updateLiveElapsedLabels();
    updateActionButtons();
    notifyW13();
  }

  function handleSessionInvalid(message) {
    sessionInvalid = true;
    connected = false;
    stopPolling();
    setConnection('invalid', '旧会话失效');
    showAlert('会话无效或已失效', [message || '请重新从终端打开新启动的本机控制台地址（旧服务会话不再有效）。']);
    updateActionButtons();
    notifyW13();
  }

  function handleConnectionError(error) {
    connected = false;
    setConnection('error', '本机回环未连接');
    setText('w12ServiceMeta', '本机回环连接中断：请确认终端 W12 服务仍在运行（任务记录为本次进程内存态）');
    showAlert('无法读取本机服务状态', [error && error.safeMessage ? error.safeMessage : '连接本机回环服务失败；不会向外部网络发送请求。']);
    updateActionButtons();
    notifyW13();
  }

  function handleApiFailure(result) {
    var data = result.data || {};
    var err = data.error || {};
    var message = typeof err.message === 'string' ? err.message : ('请求失败（HTTP ' + result.res.status + '）');
    if (result.res.status === 401 || err.code === 'session-invalid') {
      handleSessionInvalid(message);
      return;
    }
    if (result.res.status === 403 && (err.code === 'bad-origin' || err.code === 'cross-site' || err.code === 'csrf-invalid' || err.code === 'bad-host')) {
      showAlert('安全校验拒绝', [message + '；请刷新本机控制台页面后重试，不向跨站页面发送请求。']);
      updateActionButtons();
      return;
    }
    showAlert('操作未完成（' + result.res.status + '）', [message + (err.code ? '（' + err.code + '）' : '')]);
    updateActionButtons();
  }

  function pollState(force) {
    if (!isLoopbackHttp || demoMode || sessionInvalid) return Promise.resolve();
    if (pollPromise) return pollPromise;
    pollPromise = fetch('/api/state', { method: 'GET', credentials: 'same-origin', cache: 'no-store', headers: { 'Accept': 'application/json' } })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) {
            if (res.status === 401 || (data && data.error && data.error.code === 'session-invalid')) handleSessionInvalid(data.error && data.error.message);
            else handleConnectionError({ safeMessage: (data && data.error && data.error.message) || ('状态读取失败 HTTP ' + res.status) });
            return null;
          }
          if (!data || data.ok !== true || data.format !== 'u-aetheria-w12-state' || data.demo !== false) {
            handleConnectionError({ safeMessage: '状态格式无效（拒绝受控演示混入真实状态）' });
            return null;
          }
          if (demoMode) return data;
          state = data;
          connected = true;
          sessionInvalid = false;
          setConnection('connected', '本机回环已连接');
          renderFromState(!!force);
          return data;
        });
      })
      .catch(function () {
        handleConnectionError({ safeMessage: '连接本机回环服务失败；请确认前台进程仍在运行。' });
        return null;
      })
      .finally(function () { pollPromise = null; });
    return pollPromise;
  }

  function startPolling() {
    if (!isLoopbackHttp || pollTimer) return;
    pollTimer = window.setInterval(function () { pollState(false); }, 600);
  }

  function stopPolling() {
    if (pollTimer) { window.clearInterval(pollTimer); pollTimer = null; }
  }

  function postJson(path, body) {
    return fetch(path, {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-W12-CSRF': csrfToken },
      body: JSON.stringify(body)
    }).then(function (res) {
      return res.json().catch(function () { return {}; }).then(function (data) { return { res: res, data: data }; });
    });
  }

  function submitAction(body) {
    if (!connected || sessionInvalid || !isLoopbackHttp) {
      showAlert('尚未连接本机服务', ['请通过终端启动 W12 服务并打开打印的 127.0.0.1 地址后再执行动作；静态页面保持离线只读。']);
      return;
    }
    if (actionBusy) return;
    actionBusy = true;
    clearAlert();
    updateActionButtons();
    postJson('/api/actions', body).then(function (result) {
      if (!result.res.ok) { handleApiFailure(result); return; }
      if (result.data && result.data.task && result.data.task.id) selectedTaskId = result.data.task.id;
      filterState = 'all'; filterQuery = '';
      if (els.stateFilter) els.stateFilter.value = 'all';
      if (els.queryInput) els.queryInput.value = '';
      lastSig = null;
      return pollState(true);
    }).catch(function () {
      handleConnectionError({ safeMessage: '提交动作失败：本机回环连接可能已断开；未向外部网络发送请求。' });
    }).finally(function () {
      actionBusy = false;
      if (!demoMode) updateActionButtons();
    });
  }

  function cancelTask(taskId) {
    if (actionBusy) return;
    actionBusy = true; clearAlert(); updateActionButtons();
    postJson('/api/cancel', { taskId: taskId }).then(function (result) {
      if (!result.res.ok) { handleApiFailure(result); return; }
      lastSig = null;
      return pollState(true);
    }).catch(function () {
      handleConnectionError({ safeMessage: '取消请求失败：连接可能已断开。' });
    }).finally(function () { actionBusy = false; if (!demoMode) updateActionButtons(); });
  }

  function retryTask(taskId) {
    if (actionBusy) return;
    actionBusy = true; clearAlert(); updateActionButtons();
    postJson('/api/retry', { taskId: taskId }).then(function (result) {
      if (!result.res.ok) { handleApiFailure(result); return; }
      if (result.data && result.data.task && result.data.task.id) selectedTaskId = result.data.task.id;
      filterState = 'all'; filterQuery = '';
      if (els.stateFilter) els.stateFilter.value = 'all';
      if (els.queryInput) els.queryInput.value = '';
      lastSig = null;
      return pollState(true);
    }).catch(function () {
      handleConnectionError({ safeMessage: '重试请求失败：连接可能已断开。' });
    }).finally(function () { actionBusy = false; if (!demoMode) updateActionButtons(); });
  }

  function downloadPath(path, fallbackName) {
    if (!connected || sessionInvalid || !isLoopbackHttp) {
      showAlert('尚未连接本机服务', ['导出需要连接本机回环服务；离线快照可通过下方离线快照入口查看。']);
      return;
    }
    fetch(path, { method: 'GET', credentials: 'same-origin', cache: 'no-store' }).then(function (res) {
      if (!res.ok) {
        return res.json().catch(function () { return {}; }).then(function (data) { handleApiFailure({ res: res, data: data }); });
      }
      var disposition = res.headers.get('Content-Disposition') || '';
      var match = disposition.match(/filename="([a-z0-9._-]{1,80})"/i);
      var filename = match ? match[1] : fallbackName;
      return res.blob().then(function (blob) {
        var url = URL.createObjectURL(blob);
        var a = document.createElement('a');
        a.href = url; a.download = filename; a.rel = 'noopener';
        document.body.appendChild(a); a.click(); document.body.removeChild(a);
        window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      });
    }).catch(function () {
      handleConnectionError({ safeMessage: '导出请求失败：连接可能已断开。' });
    });
  }

  function verifyOfflineSnapshot(raw) {
    function plain(v) { return !!v && typeof v === 'object' && !Array.isArray(v); }
    var TASK_KEYS = ['id', 'seq', 'action', 'label', 'line', 'sourceTaskId', 'retriedFromTaskId', 'targetKey', 'exclusive', 'configSummary', 'config', 'dependencies', 'planGraph', 'stages', 'liveStage', 'state', 'outcome', 'exitCode', 'signal', 'cancelRequested', 'waitReason', 'waitDetail', 'createdAt', 'updatedAt', 'startedAt', 'finishedAt', 'durationMs', 'resource', 'lineSummaries', 'reportSummary', 'diagnosis', 'reasonCodes', 'advice', 'impact', 'engineering', 'source', 'artifacts', 'events'];
    var EVENT_KEYS = ['seq', 'at', 'type', 'taskId', 'state', 'outcome', 'stage', 'label', 'status', 'message', 'exitCode', 'durationMs'];
    var RES_KEYS = ['basis', 'measurementTiming', 'durationMs', 'cpuAvailable', 'cpuBasis', 'cpuAvgPct', 'cpuTimeMs', 'logicalCpus', 'memoryAvailable', 'memoryBasis', 'memoryPeakMB', 'rssUnit', 'resourceScope', 'resourceMethod', 'note'];
    var STAGE_KEYS = ['id', 'label', 'dependsOn', 'status', 'startedAt', 'finishedAt', 'durationMs', 'exitCode', 'message'];
    var LS_KEYS = ['line', 'source', 'status', 'cause', 'testsTotal', 'testsPassed', 'testsFailed', 'testsSkipped', 'durationMs', 'exitCode', 'failedTests', 'gaps', 'resourceAvailable', 'cpuAvgPct', 'memoryPeakMB', 'cpuTimeMs', 'logicalCpus', 'cpuBasis', 'rssUnit', 'resourceScope', 'resourceMethod', 'warnings', 'failures', 'w09Alerts', 'w10Findings', 'note'];
    var STAGE_STATUSES = ['pending', 'queued', 'running', 'retry', 'passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'skipped', 'canceled', 'timed-out', 'error'];
    var RS_TEXT = ['day', 'baselineStatus', 'patrolHealthStatus', 'knownGaps', 'gaps', 'localSuites', 'localResults', 'localChecksStatus', 'patrolStatus', 'gateDecision', 'w09KnownGaps', 'w09Gaps', 'w10FindingsByLine'];
    var RS_INT = ['runsTotal', 'alertsTotal', 'followUpCount', 'failureAlerts', 'warningAlerts', 'confirmedRegressions', 'coverageGaps', 'compatibilityAlerts', 'retestsOnDay', 'patrolExitCode', 'gateExitCode', 'findingCount', 'blockedFindings', 'warningFindings', 'waivedFindings', 'w09AlertsTotal', 'w09FollowUpCount', 'w09Failures', 'w09Warnings'];
    function exact(obj, keys) {
      if (!plain(obj)) return false;
      var actual = Object.keys(obj);
      if (actual.length !== keys.length) return false;
      for (var i = 0; i < keys.length; i += 1) if (!(keys[i] in obj)) return false;
      return true;
    }
    function stageOk(st) {
      if (!exact(st, STAGE_KEYS)) return false;
      if (typeof st.id !== 'string' || !/^[a-z0-9][a-z0-9-]{0,31}$/.test(st.id)) return false;
      if (typeof st.label !== 'string' || !st.label || st.label.length > 80) return false;
      if (!Array.isArray(st.dependsOn) || st.dependsOn.some(function (d) { return typeof d !== 'string' || !/^[a-z0-9][a-z0-9-]{0,31}$/.test(d); })) return false;
      if (STAGE_STATUSES.indexOf(st.status) === -1) return false;
      if (!(st.startedAt === null || typeof st.startedAt === 'string') || !(st.finishedAt === null || typeof st.finishedAt === 'string')) return false;
      if (!(st.durationMs === null || (typeof st.durationMs === 'number' && isFinite(st.durationMs) && st.durationMs >= 0))) return false;
      if (!(st.exitCode === null || typeof st.exitCode === 'number')) return false;
      if (!(st.message === null || typeof st.message === 'string')) return false;
      return true;
    }
    function taskShapeOk(t) {
      if (!exact(t, TASK_KEYS)) return false;
      if (!Array.isArray(t.events) || t.events.length > 80) return false;
      for (var i = 0; i < t.events.length; i += 1) {
        var ev = t.events[i];
        if (!exact(ev, EVENT_KEYS)) return false;
        if (!(ev.stage === null || typeof ev.stage === 'string') || !(ev.label === null || typeof ev.label === 'string')) return false;
        if (!(ev.status === null || STAGE_STATUSES.indexOf(ev.status) !== -1)) return false;
        if (typeof ev.message !== 'string' || !(ev.durationMs === null || typeof ev.durationMs === 'number')) return false;
      }
      if (!Array.isArray(t.stages) || t.stages.length > 16 || !t.stages.every(stageOk)) return false;
      if (!(t.liveStage === null || stageOk(t.liveStage))) return false;
      if (!exact(t.resource, RES_KEYS)) return false;
      if (['w12-wall-clock', 'post-run-summary', 'mixed-supervision-and-post-run-summary'].indexOf(t.resource.measurementTiming) === -1) return false;
      if (typeof t.resource.cpuAvailable !== 'boolean' || typeof t.resource.memoryAvailable !== 'boolean') return false;
      if (typeof t.resource.basis !== 'string' || typeof t.resource.cpuBasis !== 'string' || typeof t.resource.memoryBasis !== 'string' || typeof t.resource.note !== 'string') return false;
      if (!Array.isArray(t.lineSummaries) || t.lineSummaries.length > 12) return false;
      for (var j = 0; j < t.lineSummaries.length; j += 1) {
        var ls = t.lineSummaries[j];
        if (!exact(ls, LS_KEYS)) return false;
        if (['A', 'R', 'H', 'iOS', 'V', 'T', 'D', 'W'].indexOf(ls.line) === -1) return false;
        if (['w07-profile', 'w09-patrol', 'w11-pipeline', 'not-integrated', 'not-provided'].indexOf(ls.source) === -1) return false;
        if (['passed', 'failed', 'skipped', 'no-tests', 'incomplete', 'not-run', 'not-provided', 'unknown'].indexOf(ls.status) === -1) return false;
        if (typeof ls.note !== 'string' || ls.note.length > 160) return false;
      }
      if (!(t.reportSummary === null || (function () {
        var r = t.reportSummary;
        if (!plain(r) || r.validated !== true) return false;
        if (['w09-validated-daily-report', 'w11-validated-receipt'].indexOf(r.source) === -1) return false;
        if (typeof r.notes !== 'string' || r.notes.length > 180) return false;
        var allowed = ['source', 'validated', 'notes'].concat(RS_TEXT, RS_INT);
        var keys = Object.keys(r);
        for (var k = 0; k < keys.length; k += 1) if (allowed.indexOf(keys[k]) === -1) return false;
        for (var a = 0; a < RS_TEXT.length; a += 1) if (RS_TEXT[a] in r && !(r[RS_TEXT[a]] === null || typeof r[RS_TEXT[a]] === 'string')) return false;
        for (var b = 0; b < RS_INT.length; b += 1) if (RS_INT[b] in r && !(r[RS_INT[b]] === null || typeof r[RS_INT[b]] === 'number')) return false;
        return true;
      })())) return false;
      return true;
    }
    if (!plain(raw)) return { ok: false, error: '快照不是 JSON 对象' };
    var keys = ['format', 'formatVersion', 'kind', 'syntheticDemo', 'generatedAt', 'source', 'scope', 'task', 'limitations', 'snapshotFingerprint'];
    var rawKeys = Object.keys(raw);
    if (rawKeys.some(function (k) { return keys.indexOf(k) === -1; }) || keys.some(function (k) { return !(k in raw); })) {
      return { ok: false, error: '快照顶层字段不符合格式白名单' };
    }
    if (raw.format !== 'u-aetheria-w12-snapshot' || raw.formatVersion !== '1.0' || raw.kind !== 'task-snapshot' ||
        raw.syntheticDemo !== false || raw.source !== 'w12-center-server' || typeof raw.scope !== 'string' ||
        !Array.isArray(raw.limitations) || raw.limitations.length > 16 ||
        raw.limitations.some(function (x) { return typeof x !== 'string'; })) {
      return { ok: false, error: '快照格式、版本、来源标识或限制说明无效' };
    }
    if (typeof raw.generatedAt !== 'string' || !isFinite(Date.parse(raw.generatedAt))) return { ok: false, error: '快照时间无效' };
    var t = raw.task;
    if (!plain(t) || typeof t.id !== 'string' || !/^w12t-[0-9a-f]{16}$/.test(t.id) ||
        ['run-line', 'run-patrol', 'run-w11-full', 'w11-resume', 'w11-verify'].indexOf(t.action) === -1 ||
        ['queued', 'running', 'completed', 'canceled', 'timed-out', 'error'].indexOf(t.state) === -1 ||
        ['pending', 'passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'canceled', 'timed-out', 'error'].indexOf(t.outcome) === -1 ||
        typeof t.label !== 'string' || !taskShapeOk(t)) {
      return { ok: false, error: '快照任务字段无效或不符合白名单/阶段/逐线摘要/资源口径结构' };
    }
    if (typeof raw.snapshotFingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(raw.snapshotFingerprint)) return { ok: false, error: '快照指纹格式无效' };
    if (!window.W11Core || typeof window.W11Core.w11HashCanonical !== 'function') return { ok: false, error: '离线校验器未加载（W11Core 不可用）' };
    var base = {};
    keys.forEach(function (k) { if (k !== 'snapshotFingerprint') base[k] = raw[k]; });
    var expected = window.W11Core.w11HashCanonical(base);
    if (expected !== raw.snapshotFingerprint) return { ok: false, error: '快照指纹不匹配（内容被篡改或损坏）' };
    return { ok: true, snapshot: raw };
  }

  function renderOfflineSnapshot() {
    if (!els.offlineResult) return;
    clearChildren(els.offlineResult);
    if (!offlineSnapshot) {
      setText('w12OfflineMeta', '校验格式白名单与 SHA-256 指纹；篡改/损坏拒绝');
      return;
    }
    var snap = offlineSnapshot;
    var t = snap.task;
    setText('w12OfflineMeta', '离线快照校验通过；只读查看，不写入实时任务');
    var card = el('div', 'w12-offline-card');
    card.appendChild(el('p', 'w12-task-title', '离线快照（只读）· 指纹 ' + snap.snapshotFingerprint));
    card.appendChild(el('p', '', '格式：' + snap.format + ' / ' + snap.formatVersion + ' · 生成时间 ' + formatTime(snap.generatedAt) + ' · 来源 ' + snap.source));
    card.appendChild(el('p', '', '任务：' + t.id + ' · ' + t.label + ' · ' + actionLabel(t.action)));
    card.appendChild(el('p', '', '状态/结果/退出码：' + stateLabel(t.state) + ' / ' + outcomeLabel(t.outcome) + ' / ' + (t.exitCode === null || t.exitCode === undefined ? '—' : t.exitCode)));
    card.appendChild(el('p', '', '诊断：' + (t.diagnosis || '—')));
    var offlineImpact = createFold(card, 'offline-impact', '影响与复验建议', true);
    offlineImpact.appendChild(el('p', '', '影响：' + (t.impact || '—')));
    offlineImpact.appendChild(el('p', '', '复验建议：' + (t.advice || '—')));
    card.appendChild(el('h4', '', '资源与口径（区分 W12 墙钟与任务后采样汇总）'));
    appendResourceSummary(card, t.resource || {});
    appendResourceDetails(card, t.resource || {});
    if (t.liveStage) card.appendChild(el('p', '', '当前/最近阶段：' + (t.liveStage.label || t.liveStage.id) + '（' + t.liveStage.id + '）· ' + stageStatusLabel(t.liveStage.status) + ' · 依赖 ' + ((t.liveStage.dependsOn && t.liveStage.dependsOn.length) ? t.liveStage.dependsOn.join('、') : '无')));
    if (Array.isArray(t.stages) && t.stages.length) {
      card.appendChild(el('h4', '', '阶段'));
      var offStages = el('ul', 'w12-detail-list w12-stage-list');
      t.stages.forEach(function (st) {
        var li = el('li', 'w12-stage-row');
        li.setAttribute('data-stage-id', st.id); li.setAttribute('data-stage-status', st.status);
        li.textContent = (st.label || st.id) + '（' + st.id + '）· ' + stageStatusLabel(st.status) + ' · 依赖 ' + ((st.dependsOn && st.dependsOn.length) ? st.dependsOn.join('、') : '无') + ' · 耗时 ' + stageElapsedText(st, t) + (st.exitCode !== null && st.exitCode !== undefined ? ' · 退出码 ' + st.exitCode : '');
        offStages.appendChild(li);
      });
      card.appendChild(offStages);
    }
    card.appendChild(el('h4', '', '逐线测试/资源/告警与缺口摘要（任务后汇总）'));
    appendLineSummaryGrid(card, t);
    if (t.reportSummary) {
      card.appendChild(el('h4', '', '已校验报告摘要'));
      appendReportSummary(card, t.reportSummary);
    }
    if (t.source && Array.isArray(t.source.evidenceDirs) && t.source.evidenceDirs.length) {
      card.appendChild(el('p', '', '证据目录（相对）：' + t.source.evidenceDirs.join('、')));
    }
    if (t.sourceTaskId) card.appendChild(el('p', '', '来源任务：' + t.sourceTaskId));
    if (t.retriedFromTaskId) card.appendChild(el('p', '', '重试来源：' + t.retriedFromTaskId));
    card.appendChild(el('p', 'w12-task-meta', '离线查看不会连接服务、不会修改任务列表，也不会授予合并/发布权限。'));
    els.offlineResult.appendChild(card);
  }

  function renderDemoPanel() {
    clearChildren(els.demoPanel);
    var intro = el('p', 'w08-note', '受控演示数据集：完全内置、脱敏、非真实执行；不调用服务 API，不进入真实任务列表/证据/导出；真实与演示严格隔离。');
    els.demoPanel.appendChild(intro);
    DEMO_TASKS.forEach(function (task) {
      var item = el('article', 'w12-demo-item');
      item.setAttribute('data-demo-id', task.id);
      item.appendChild(el('p', 'w12-task-title', task.label + ' · ' + stateLabel(task.state) + ' / ' + outcomeLabel(task.outcome) + ' · 退出码 ' + task.exitCode));
      item.appendChild(el('p', '', '受控演示 ID：' + task.id + '（非服务内不透明任务 ID，不可取消/重试/恢复/导出）'));
      item.appendChild(el('p', '', '诊断：' + task.diagnosis));
      item.appendChild(el('p', '', '影响：' + task.impact));
      item.appendChild(el('p', '', '复验建议：' + task.advice));
      item.appendChild(el('p', 'w12-task-meta', '资源口径：' + task.resource.basis + '；CPU/内存未采集（缺测）'));
      els.demoPanel.appendChild(item);
    });
  }

  function enterDemo() {
    if (!isLoopbackHttp) {
      // 离线 file:// 页面同样可查看内置受控演示，不发起网络。
    }
    demoMode = true;
    stopPolling();
    clearAlert();
    els.demoBanner.hidden = false;
    els.demoPanel.hidden = false;
    els.summarySection.hidden = true;
    els.linesSection.hidden = true;
    els.eventsSection.hidden = true;
    els.liveLayout.hidden = true;
    els.taskToolbar.hidden = true;
    els.demoBtn.hidden = true;
    els.exitDemoBtn.hidden = false;
    els.taskCount.textContent = '受控演示（非真实执行）';
    renderDemoPanel();
    notifyW13();
  }

  function exitDemo() {
    demoMode = false;
    els.demoBanner.hidden = true;
    els.demoPanel.hidden = true;
    els.summarySection.hidden = false;
    els.linesSection.hidden = false;
    els.eventsSection.hidden = false;
    els.liveLayout.hidden = false;
    els.taskToolbar.hidden = false;
    els.demoBtn.hidden = false;
    els.exitDemoBtn.hidden = true;
    clearChildren(els.demoPanel);
    if (isLoopbackHttp && !sessionInvalid) {
      startPolling();
      pollState(true);
    } else {
      renderOfflineBase();
    }
    notifyW13();
  }

  function renderOfflineBase() {
    setConnection('offline', '离线只读（未连接服务）');
    setText('w12ServiceMeta', '离线打开 file://：零网络请求；请用终端启动 W12 服务后打开打印的 127.0.0.1 地址');
    setText('w12ConfigSummary', '离线只读模式：不连接任何服务；可载入受控演示或离线快照校验');
    setText('w12W11ParentNote', '离线只读模式：如需执行真实 W11 完整计划，请用 --artifact-parent / W11_TEST_EXTERNAL_PARENT 启动本机回环服务。');
    setText('w12LinesSummary', '离线只读：A/R/H/iOS 与 W 的按钮已禁用；V/T/D 未接入');
    setText('w12StatTotal', '—'); setText('w12StatRunning', '—'); setText('w12StatQueued', '—');
    setText('w12StatConc', '—'); setText('w12StatLimits', '—'); setText('w12StatDuration', '—');
    setText('w12TaskCount', '离线模式 · 0 条服务任务');
    clearChildren(els.taskList);
    els.emptyState.hidden = false;
    els.emptyState.textContent = '离线打开：不连接本机服务、不发起网络请求。可点击“载入受控演示”或使用下方离线快照校验；真实任务操作请启动本机 W12 服务。';
    renderedDetailTaskId = null;
    lastListSig = null;
    lastDetailSig = null;
    lastEventsSig = null;
    clearChildren(els.detail);
    els.detail.appendChild(el('h3', '', '任务详情'));
    els.detail.appendChild(el('p', 'w12-empty', '离线打开：未连接本机服务。请用终端运行 node spikes/workbench/tools/w12-center.mjs 并打开打印的 127.0.0.1 地址。'));
    clearChildren(els.eventFeed);
    els.eventsEmpty.hidden = false;
    setText('w12EventsMeta', '离线模式无事件');
    updateActionButtons();
    notifyW13();
  }

  function initElements() {
    els.connectionPill = $('w12ConnectionPill');
    els.connectionText = $('w12ConnectionText');
    els.alert = $('w12Alert'); els.alertTitle = $('w12AlertTitle'); els.alertList = $('w12AlertList'); els.alertDismiss = $('w12AlertDismiss');
    els.demoBanner = $('w12DemoBanner'); els.demoPanel = $('w12DemoPanel');
    els.summarySection = $('w12SummarySection'); els.linesSection = $('w12LinesSection'); els.eventsSection = $('w12EventsSection');
    els.taskToolbar = $('w12TaskToolbar'); els.liveLayout = $('w12LiveLayout'); els.lineGrid = $('w12LineGrid');
    els.taskList = $('w12TaskList'); els.emptyState = $('w12EmptyState'); els.detail = $('w12TaskDetail');
    els.taskCount = $('w12TaskCount'); els.eventFeed = $('w12EventFeed'); els.eventsEmpty = $('w12EventsEmpty');
    els.stateFilter = $('w12StateFilter'); els.queryInput = $('w12QueryInput');
    els.refreshBtn = $('w12RefreshBtn'); els.clearFilterBtn = $('w12ClearFilterBtn');
    els.demoBtn = $('w12DemoBtn'); els.exitDemoBtn = $('w12ExitDemoBtn');
    els.offlineResult = $('w12OfflineResult'); els.offlineMeta = $('w12OfflineMeta');
    els.snapshotInput = $('w12SnapshotInput'); els.offlineClearBtn = $('w12OfflineClearBtn');
  }

  function bindEvents() {
    if (els.alertDismiss) els.alertDismiss.addEventListener('click', clearAlert);
    if (els.refreshBtn) els.refreshBtn.addEventListener('click', function () { if (isLoopbackHttp && !demoMode) pollState(true); });
    if (els.demoBtn) els.demoBtn.addEventListener('click', enterDemo);
    if (els.exitDemoBtn) els.exitDemoBtn.addEventListener('click', exitDemo);
    if (els.stateFilter) els.stateFilter.addEventListener('change', function () { filterState = els.stateFilter.value; renderTaskList(); });
    if (els.queryInput) els.queryInput.addEventListener('input', function () { filterQuery = els.queryInput.value.trim().toLowerCase(); renderTaskList(); });
    if (els.clearFilterBtn) els.clearFilterBtn.addEventListener('click', function () {
      filterState = 'all'; filterQuery = '';
      if (els.stateFilter) els.stateFilter.value = 'all';
      if (els.queryInput) els.queryInput.value = '';
      renderTaskList();
    });
    if (els.snapshotInput) els.snapshotInput.addEventListener('change', function () {
      var file = els.snapshotInput.files && els.snapshotInput.files[0];
      if (!file) return;
      if (file.size > 2 * 1024 * 1024) { showAlert('离线快照过大', ['快照文件超过 2 MiB 上限']); els.snapshotInput.value = ''; return; }
      file.text().then(function (text) {
        var raw;
        try { raw = JSON.parse(text); } catch (error) {
          offlineSnapshot = null; renderOfflineSnapshot(); els.offlineResult.appendChild(el('p', 'w12-empty', '快照校验失败：不是有效 JSON（拒绝载入，未改动实时任务/演示）'));
          showAlert('离线快照校验失败', ['不是有效 JSON；拒绝载入，未改动实时任务/演示。']);
          return;
        }
        var checked = verifyOfflineSnapshot(raw);
        if (!checked.ok) {
          offlineSnapshot = null; renderOfflineSnapshot();
          els.offlineResult.appendChild(el('p', 'w12-empty', '快照校验失败：' + checked.error + '（拒绝载入）'));
          showAlert('离线快照校验失败', [checked.error + '；拒绝载入，未改动实时任务/演示。']);
          return;
        }
        offlineSnapshot = checked.snapshot;
        clearAlert();
        renderOfflineSnapshot();
      }).catch(function () {
        showAlert('离线快照读取失败', ['无法读取所选文件（仅本地内存读取）。']);
      }).finally(function () { els.snapshotInput.value = ''; });
    });
    if (els.offlineClearBtn) els.offlineClearBtn.addEventListener('click', function () { offlineSnapshot = null; renderOfflineSnapshot(); });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initElements();
    bindEvents();
    renderLineCards();
    renderDemoPanel();
    if (!isLoopbackHttp) {
      renderOfflineBase();
      return;
    }
    if (!csrfToken) {
      handleSessionInvalid('页面缺少本会话 CSRF 令牌；请通过本机回环服务打开并刷新页面。');
      return;
    }
    setConnection('connecting', '本机回环连接中');
    startPolling();
    pollState(true).then(function () {
      if (connected) {
        // 初次连接成功后自动选中最新/运行中任务。
        renderFromState(true);
      }
    });
  });
})();
