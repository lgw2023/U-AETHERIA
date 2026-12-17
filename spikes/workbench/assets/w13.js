/*
 * W13 实时性能监控与跨工程可观测性中心前端（集成于 w12.html）：
 * - 仅连接本机回环同源 /api/w13/* 只读接口；file:// 离线只读零网络；受控演示期间隐藏并停止请求；
 * - 不接收任意 PID/命令/路径，不使用 innerHTML/内联样式/eval/localStorage/sessionStorage；
 * - 历史回放/基线对比/报告导出/离线快照严格校验与红acted展示；键盘可达。
 */
(function () {
  'use strict';

  var isLoopbackHttp = window.location.protocol === 'http:' && window.location.hostname === '127.0.0.1' && window.location.port !== '';
  var W13_TASK_ID_RE = /^w12t-[0-9a-f]{16}$/;
  var W13_TASK_KEYS = ['taskId', 'action', 'line', 'project', 'projects', 'label', 'state', 'outcome', 'startedAt', 'finishedAt', 'durationMs', 'stopReason', 'source', 'limits', 'budgets', 'samples', 'sampleCountObserved', 'sampleCountStored', 'missingSampleCount', 'partialSampleCount', 'validSampleCount', 'samplesTruncated', 'peaks', 'aggregates', 'growth', 'alerts', 'alertStats', 'integrity', 'postRunResource', 'limitations', 'updatedAt'];
  var W13_SAMPLE_KEYS = ['seq', 'at', 'monoMs', 'actualIntervalMs', 'quality', 'missingReason', 'processCount', 'rootCount', 'threadCount', 'cpuPct', 'cpuTimeMs', 'rssMB', 'diskAvailable', 'diskReadBytes', 'diskWriteBytes'];
  var W13_TOP_KEYS = ['format', 'formatVersion', 'kind', 'syntheticDemo', 'generatedAt', 'source', 'scope', 'task', 'concurrency', 'limitations', 'snapshotFingerprint'];
  var W13_ACTIONS_JS = ['run-line', 'run-patrol', 'run-w11-full', 'w11-resume', 'w11-verify'];
  var W13_LINES_JS = ['A', 'R', 'H', 'iOS', 'W', 'V', 'T', 'D'];
  var W13_PROJECTS_JS = W13_LINES_JS;
  var W13_STATES_JS = ['queued', 'running', 'completed', 'canceled', 'timed-out', 'error'];
  var W13_OUTCOMES_JS = ['pending', 'passed', 'warning', 'blocked', 'insufficient', 'check-failed', 'canceled', 'timed-out', 'error'];
  var W13_STOP_REASONS_JS = ['completed', 'canceled', 'timed-out', 'error', 'server-shutdown'];
  var W13_SOURCE_KEYS = ['provider', 'platform', 'method', 'scope', 'cpuBasis', 'rssUnit', 'clock', 'logicalCpus', 'plannedIntervalMs', 'diskCapability'];
  var W13_LIMITS_KEYS = ['maxSamplesPerTask', 'maxAlertsPerTask', 'maxRootsPerTask'];
  var W13_BUDGET_KEYS = ['cpuPct', 'rssMB', 'threads'];
  var W13_PEAK_KEYS = ['cpuPct', 'cpuAt', 'rssMB', 'rssAt', 'threads', 'threadsAt', 'processCount', 'processAt', 'cpuTimeMs', 'diskReadBytes', 'diskWriteBytes', 'diskAvailable'];
  var W13_AGGREGATE_KEYS = ['observedSampleCount', 'storedSampleCount', 'validSampleCount', 'okSampleCount', 'partialSampleCount', 'missingSampleCount', 'diskAvailableSampleCount', 'diskMissingSampleCount', 'samplesTruncated', 'actualIntervalMinMs', 'actualIntervalMaxMs', 'actualIntervalMeanMs', 'maxGapMs', 'coverageMs', 'coverageRatio', 'taskDurationMs', 'cpuMeanPct', 'rssMeanMB'];
  var W13_GROWTH_KEYS = ['suspected', 'metric', 'sampleCount', 'validSampleCount', 'spanMs', 'startMB', 'endMB', 'deltaMB', 'slopeMBPerSec', 'positiveDeltaRatio', 'r2', 'basis', 'note'];
  var W13_ALERT_KEYS = ['id', 'kind', 'metric', 'severity', 'threshold', 'peak', 'exceedSampleCount', 'firstAt', 'lastAt', 'message', 'deduped'];
  var W13_ALERT_STATS_KEYS = ['rawExceedances', 'rawMissingSamples', 'rawEvents', 'emittedAlerts', 'suppressed', 'policy'];
  var W13_INTEGRITY_KEYS = ['rejectedPidReuse', 'rejectedCrossTask', 'rejectedForeignProcesses', 'providerErrors'];
  var W13_POST_RESOURCE_KEYS = ['basis', 'measurementTiming', 'durationMs', 'cpuAvailable', 'cpuBasis', 'cpuAvgPct', 'cpuTimeMs', 'logicalCpus', 'memoryAvailable', 'memoryBasis', 'memoryPeakMB', 'rssUnit', 'resourceScope', 'resourceMethod', 'note'];
  var W13_CONCURRENCY_KEYS = ['observedTasks', 'overlappingPairs', 'suspectedPairs', 'pairs', 'note', 'pairsTruncated'];
  var W13_PAIR_KEYS = ['taskIds', 'actions', 'projects', 'overlapMs', 'combinedPeakCpuPct', 'combinedPeakRssMB', 'combinedPeakIsUpperBound', 'suspected', 'note'];
  var W13_PROJECTS = [
    { id: 'A', name: 'A 参考核心' }, { id: 'R', name: 'R 素材预览' }, { id: 'H', name: 'H 栖光资产' },
    { id: 'iOS', name: 'iOS 渲染宿主' }, { id: 'W', name: 'W 工作台/多线' },
    { id: 'V', name: 'V 线', notIntegrated: true }, { id: 'T', name: 'T 线', notIntegrated: true }, { id: 'D', name: 'D 线', notIntegrated: true }
  ];

  var els = {};
  var state = {
    initialized: false,
    mode: 'init',
    connected: false,
    demoMode: false,
    sessionInvalid: false,
    lastPayload: null,
    w13state: null,
    selectedTaskId: null,
    selectedTask: null,
    taskFetching: false,
    taskFetchSeq: 0,
    stateFetching: false,
    lastStateFetchAt: 0,
    historySig: '',
    selectSig: '',
    replayIndex: 0,
    replayPlaying: false,
    replayTimer: null,
    offlineSnapshot: null,
    offlineVerified: false,
    compareResult: null,
    exporting: false,
    lastError: null,
    windowError: null
  };

  function $(id) { return document.getElementById(id); }
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }
  function clearChildren(node) { if (node) { while (node.firstChild) node.removeChild(node.firstChild); } }
  function setText(id, text) { var node = $(id); if (node) node.textContent = text === null || text === undefined ? '' : String(text); }
  function fmtNum(value, digits) {
    if (value === null || value === undefined || typeof value !== 'number' || !isFinite(value)) return '缺测';
    if (typeof digits === 'number') {
      var s = value.toFixed(digits);
      return s.replace(/\.0+$/, '').replace(/(\.[0-9]*?)0+$/, '$1');
    }
    return String(Math.round(value * 1000) / 1000);
  }
  function fmtMs(value) { return value === null || value === undefined || typeof value !== 'number' || !isFinite(value) ? '—' : fmtNum(value, 2) + ' ms'; }
  function fmtMB(value) { return value === null || value === undefined || typeof value !== 'number' || !isFinite(value) ? '缺测' : fmtNum(value, 2) + ' MB'; }
  function fmtBytes(value) {
    if (value === null || value === undefined || typeof value !== 'number' || !isFinite(value)) return '缺测（平台不可用，不补零）';
    return fmtNum(value, 0) + ' bytes（' + fmtNum(value / 1000000, 3) + ' MB）';
  }
  function fmtTime(value) { return typeof value === 'string' && value ? value.replace('T', ' ').replace(/\.\d+Z$/, 'Z') : '—'; }
  function safeText(value, max) {
    var s = value === null || value === undefined ? '' : String(value);
    s = s.replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/[<>]/g, ' ').replace(/\s+/g, ' ').trim();
    return s.length > (max || 240) ? s.slice(0, (max || 240) - 1) + '…' : s;
  }
  function stateLabel(s) { return { queued: '排队中', running: '运行中', completed: '已完成', canceled: '已取消', 'timed-out': '超时', error: '错误' }[s] || s || '—'; }
  function outcomeLabel(o) { return { pending: '待定', passed: '通过', warning: '警告', blocked: '阻断', insufficient: '证据不足', 'check-failed': '检查失败', canceled: '已取消', 'timed-out': '超时', error: '错误' }[o] || o || '—'; }
  function actionLabel(a) { return { 'run-line': 'W07 单线小型验证', 'run-patrol': 'W09 多线巡检', 'run-w11-full': 'W11 完整默认计划', 'w11-resume': 'W11 显式恢复', 'w11-verify': 'W11 回读校验' }[a] || a || '—'; }
  function showW13Status(message, isError) {
    state.lastError = message || null;
    var host = $('w13ActionStatus');
    if (!host) return;
    host.textContent = message || '';
    host.setAttribute('data-kind', isError ? 'error' : 'info');
  }
  function setDisabled(node, disabled) { if (node) node.disabled = !!disabled; }

  function initElements() {
    els.section = $('w13Section');
    els.summaryMeta = $('w13SummaryMeta');
    els.scopeNote = $('w13ScopeNote');
    els.projects = $('w13Projects');
    els.sourceInfo = $('w13SourceInfo');
    els.baselineSelect = $('w13BaselineSelect');
    els.candidateSelect = $('w13CandidateSelect');
    els.compareBtn = $('w13CompareBtn');
    els.exportJsonBtn = $('w13ExportJsonBtn');
    els.exportMdBtn = $('w13ExportMdBtn');
    els.compareResult = $('w13CompareResult');
    els.historyList = $('w13HistoryList');
    els.selectedMeta = $('w13SelectedMeta');
    els.peakCards = $('w13PeakCards');
    els.chart = $('w13Chart');
    els.replayPlayBtn = $('w13ReplayPlayBtn');
    els.replayStepBtn = $('w13ReplayStepBtn');
    els.replaySlider = $('w13ReplaySlider');
    els.replayStatus = $('w13ReplayStatus');
    els.sampleTableWrap = $('w13SampleTableWrap');
    els.alerts = $('w13Alerts');
    els.growth = $('w13Growth');
    els.rusage = $('w13Rusage');
    els.concurrency = $('w13Concurrency');
    els.limits = $('w13Limits');
    els.actionStatus = $('w13ActionStatus');
    els.offlineInput = $('w13OfflineInput');
    els.offlineClearBtn = $('w13OfflineClearBtn');
    els.offlineMeta = $('w13OfflineMeta');
    els.offlineResult = $('w13OfflineResult');
  }

  function bindEvents() {
    if (els.historyList) els.historyList.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-w13-task-id]') : null;
      if (!target) return;
      var id = target.getAttribute('data-w13-task-id');
      if (id && W13_TASK_ID_RE.test(id)) selectTask(id);
    });
    if (els.compareBtn) els.compareBtn.addEventListener('click', compareSelected);
    if (els.exportJsonBtn) els.exportJsonBtn.addEventListener('click', function () { exportSelected('json'); });
    if (els.exportMdBtn) els.exportMdBtn.addEventListener('click', function () { exportSelected('md'); });
    if (els.replayPlayBtn) els.replayPlayBtn.addEventListener('click', toggleReplay);
    if (els.replayStepBtn) els.replayStepBtn.addEventListener('click', function () { stopReplay(); stepReplay(); });
    if (els.replaySlider) els.replaySlider.addEventListener('input', function () {
      stopReplay();
      var n = currentSamples().length;
      var idx = Number(els.replaySlider.value);
      if (!isFinite(idx)) idx = 0;
      state.replayIndex = Math.max(0, Math.min(Math.max(0, n - 1), Math.floor(idx)));
      updateReplayUi();
    });
    if (els.offlineInput) els.offlineInput.addEventListener('change', handleOfflineInput);
    if (els.offlineClearBtn) els.offlineClearBtn.addEventListener('click', function () {
      state.offlineSnapshot = null; state.offlineVerified = false; clearChildren(els.offlineResult);
      if (els.offlineMeta) els.offlineMeta.textContent = '校验与核心/Schema 等价的嵌套字段白名单/值域与 SHA-256 指纹；非法嵌套值、未知字段、缺测补零与篡改一律拒绝';
    });
    window.addEventListener('pagehide', stopReplay);
  }

  function currentSamples() {
    if (state.selectedTask && Array.isArray(state.selectedTask.samples)) return state.selectedTask.samples;
    return [];
  }

  function stopReplay() {
    state.replayPlaying = false;
    if (state.replayTimer) { window.clearInterval(state.replayTimer); state.replayTimer = null; }
    if (els.replayPlayBtn) {
      els.replayPlayBtn.textContent = '播放回放';
      els.replayPlayBtn.setAttribute('aria-pressed', 'false');
    }
  }

  function toggleReplay() {
    if (state.replayPlaying) { stopReplay(); return; }
    var samples = currentSamples();
    if (samples.length < 2) { showW13Status('历史回放需要至少 2 个已记录真实样本；当前样本不足（不补点/不模拟）。', true); return; }
    if (state.replayIndex >= samples.length - 1) state.replayIndex = 0;
    state.replayPlaying = true;
    if (els.replayPlayBtn) { els.replayPlayBtn.textContent = '暂停回放'; els.replayPlayBtn.setAttribute('aria-pressed', 'true'); }
    updateReplayUi();
    state.replayTimer = window.setInterval(function () {
      var list = currentSamples();
      if (!state.replayPlaying) return;
      if (!list.length || state.replayIndex >= list.length - 1) { stopReplay(); return; }
      stepReplay();
    }, 500);
  }

  function stepReplay() {
    var samples = currentSamples();
    if (samples.length === 0) return;
    state.replayIndex = Math.min(samples.length - 1, Math.max(0, state.replayIndex + 1));
    updateReplayUi();
  }

  function replaySample() {
    var samples = currentSamples();
    if (!samples.length) return null;
    var idx = Math.max(0, Math.min(samples.length - 1, state.replayIndex));
    return samples[idx];
  }

  function updateReplayUi() {
    var samples = currentSamples();
    var n = samples.length;
    var idx = n ? Math.max(0, Math.min(n - 1, state.replayIndex)) : 0;
    if (els.replaySlider) {
      els.replaySlider.min = '0';
      els.replaySlider.max = String(Math.max(0, n - 1));
      els.replaySlider.value = String(idx);
      els.replaySlider.disabled = n < 1;
    }
    if (els.replayStepBtn) els.replayStepBtn.disabled = n < 2;
    if (els.replayPlayBtn) els.replayPlayBtn.disabled = n < 2;
    if (els.replayStatus) {
      if (!n) els.replayStatus.textContent = '暂无可回放样本（缺测不补零）';
      else {
        var s = samples[idx];
        var parts = ['回放样本 ' + (idx + 1) + '/' + n, s.at, '质量 ' + s.quality + (s.missingReason ? '(' + s.missingReason + ')' : '')];
        if (s.quality === 'missing') parts.push('缺测：CPU/RSS/线程/进程/磁盘均为 null（不补零）');
        else parts.push('CPU ' + fmtNum(s.cpuPct, 2) + '%（容量）', 'RSS ' + fmtNum(s.rssMB, 2) + ' MB', '线程 ' + s.threadCount, '进程 ' + s.processCount, '间隔 ' + fmtMs(s.actualIntervalMs));
        els.replayStatus.textContent = parts.join(' · ');
      }
    }
    highlightReplayRow();
    renderChart(state.selectedTask);
  }

  function highlightReplayRow() {
    if (!els.sampleTableWrap) return;
    var rows = els.sampleTableWrap.querySelectorAll('tr[data-w13-sample-seq]');
    var samples = currentSamples();
    var replay = replaySample();
    var replaySeq = replay ? replay.seq : null;
    for (var i = 0; i < rows.length; i += 1) {
      var isCurrent = replaySeq !== null && rows[i].getAttribute('data-w13-sample-seq') === String(replaySeq);
      if (isCurrent) rows[i].setAttribute('data-replay-current', 'true'); else rows[i].removeAttribute('data-replay-current');
    }
  }

  function renderProjectBoard(w13state) {
    if (!els.projects) return;
    clearChildren(els.projects);
    var recent = w13state && Array.isArray(w13state.recent) ? w13state.recent : [];
    var byProject = {};
    recent.forEach(function (r) {
      var key = r.project || 'W';
      if (!byProject[key]) byProject[key] = { total: 0, active: 0, samples: 0, missing: 0 };
      byProject[key].total += 1;
      if (r.state === 'running' || r.state === 'queued') byProject[key].active += 1;
      byProject[key].samples += r.sampleCountObserved || 0;
      byProject[key].missing += r.missingSampleCount || 0;
    });
    W13_PROJECTS.forEach(function (def) {
      var card = el('div', 'w13-project-card' + (def.notIntegrated ? ' is-not-integrated' : ''));
      card.setAttribute('data-w13-project', def.id);
      card.appendChild(el('span', 'w13-line-badge', def.id));
      card.appendChild(el('strong', '', def.name));
      if (def.notIntegrated) {
        card.appendChild(el('p', 'w12-summary-meta', '未接入 · 无授权适配器，不执行、不伪造实时/测试数据'));
      } else {
        var stats = byProject[def.id] || { total: 0, active: 0, samples: 0, missing: 0 };
        var note = def.id === 'W' ? '多线/巡检/流水线归因到发起任务；实时指标不拆分单线（单线任务后 rusage 见 W12 详情）' : '单线白名单任务进程树归因';
        card.appendChild(el('p', 'w12-summary-meta', '历史任务 ' + stats.total + ' · 活动 ' + stats.active + ' · 样本 ' + stats.samples + ' · 缺测 ' + stats.missing));
        card.appendChild(el('p', 'w13-small-note', note));
      }
      els.projects.appendChild(card);
    });
  }

  function renderSourceInfo(w13state) {
    if (!els.sourceInfo) return;
    clearChildren(els.sourceInfo);
    var dl = el('dl', 'w12-kv w13-kv');
    function add(k, v) {
      var row = el('div', '');
      row.appendChild(el('dt', '', k));
      row.appendChild(el('dd', '', v));
      dl.appendChild(row);
    }
    if (!w13state || state.mode !== 'live') {
      add('连接模式', '离线只读（file:// 或服务未连接）：不发起任何网络请求，只可校验本地 W13 快照与查看边界');
      add('实时范围', '仅本次 W12 本机服务显式启动的白名单任务自有子进程树；不接受任意 PID/命令/路径');
      add('口径', 'CPU=逻辑核容量占比（100%=全部逻辑核）；RSS=十进制 MB 进程树常驻合计；磁盘 I/O=平台可用时累计 bytes，缺测 null 不补零');
      add('平台', '连接本机回环服务后显示实际采样源/时钟/实际间隔/平台限制');
      add('白名单', 'A/R/H/iOS 单线 + W09/W11/W 入口；V/T/D 无适配器未接入，不伪造');
    } else {
      var cfg = w13state.config || {};
      var rt = w13state.runtime || {};
      var sum = w13state.summary || {};
      add('采样来源', (rt.providerSource || '—') + ' / ' + (rt.providerPlatform || '—') + ' · ' + (rt.providerMethod || '—'));
      add('能力/降级', 'CPU=' + (rt.providerCapabilities && rt.providerCapabilities.cpu ? '支持' : '缺测') +
        ' · 内存=' + (rt.providerCapabilities && rt.providerCapabilities.memory ? '支持' : '缺测') +
        ' · 线程=' + (rt.providerCapabilities && rt.providerCapabilities.threads ? '支持' : '缺测') +
        ' · 磁盘I/O=' + (rt.providerCapabilities && rt.providerCapabilities.disk ? '支持' : '平台不可用/缺测') +
        (rt.providerDegradedReason ? ' · 降级=' + rt.providerDegradedReason : '') +
        (rt.providerLastError ? ' · 最近错误=' + rt.providerLastError : ''));
      add('时钟与间隔', (cfg.clock || '—') + ' · 计划 ' + cfg.sampleIntervalMs + ' ms；实际间隔/峰值/缺测随任务样本展示；首个有效样本只建累计基线（cpuPct=null/partial/cpu-baseline）；后续已见进程按各自实际间隔取 CPU 增量，可确认在上一有效采样点后新创建的后代按完整有效采样窗口计入首次累计 CPU（macOS 用同域已验证 mach_absolute_time/startToken 或上一轮完整遍历+可靠归属确认）；无法确认的新生后代标 partial/new-descendant-unverified 说明树占比可能低估；采样错误/截断/缺根标 partial；刷新后无过期基线');
      add('单位与口径', 'CPU ' + (cfg.cpuBasis || '—') + '（100%=全部逻辑核，logicalCpus=' + (rt.logicalCpus || '—') + '）；RSS ' + (cfg.rssUnit || 'MB') + '（十进制 MB，1 MB=1,000,000 bytes，共享页可能重复计入，非整机内存）；线程=进程树线程合计');
      add('缺测语义', '平台不支持、字段缺失或采样器异常时显式缺测（null），不补零/绝不当 0；缺测样本计入 missingSampleCount 并聚合为 1 条 sampling-degraded 告警，不参与峰值/均值计算');
      add('预算/降噪', 'CPU 预算 ' + ((cfg.budgets && cfg.budgets.cpuPct) || '—') + '% · RSS 预算 ' + ((cfg.budgets && cfg.budgets.rssMB) || '—') + ' MB · 线程预算 ' + ((cfg.budgets && cfg.budgets.threads) || '—') + '；每任务每指标聚合 1 条 + 缺测聚合 1 条；原始事件 ' + (sum.rawEvents || 0) + ' → 告警 ' + (sum.alertsEmitted || 0) + '（抑制 ' + (sum.noiseSuppressed || 0) + '）');
      add('有界/运行态', '单任务样本≤' + cfg.maxSamplesPerTask + '、历史≤' + cfg.historyLimit + '；活动采样器 ' + (rt.activeSamplers || 0) + ' · 采样助手存活 ' + (rt.providerAlive ? '是' : '否') + ' · 助手开销 ' + (rt.helperOverhead ? ('RSS ' + fmtNum((rt.helperOverhead.rssBytes || 0) / 1000000, 2) + ' MB / CPU ' + fmtNum(rt.helperOverhead.cpuTimeMs, 1) + ' ms') : '—'));
      add('任务后 rusage 区分', 'W13 为运行中实时进程树采样；W12/W07 为任务结束后一次性 rusage 汇总，两者口径/窗口不同，不互相替代');
      add('工程边界', 'A/R/H/iOS/W 延用 W12 白名单；V/T/D 缺适配器未接入不伪造；W11 自动仅 synthetic，不运行合并四组；仅本地建议，不授予合并/发布/审批');
    }
    els.sourceInfo.appendChild(dl);
  }

  function renderHistoryList(w13state) {
    if (!els.historyList) return;
    var recent = w13state && Array.isArray(w13state.recent) ? w13state.recent : [];
    var active = document.activeElement;
    var focusId = active && els.historyList.contains(active) && active.hasAttribute('data-w13-task-id') ? active.getAttribute('data-w13-task-id') : null;
    var sig = recent.map(function (r) {
      return [r.taskId, r.state, r.outcome, r.sampleCountObserved, r.missingSampleCount, r.alerts.length, r.growth.suspected ? 1 : 0, r.updatedAt].join('|');
    }).join(';');
    if (sig === state.historySig) return;
    state.historySig = sig;
    var prevScroll = els.historyList.scrollTop;
    clearChildren(els.historyList);
    if (!recent.length) {
      els.historyList.appendChild(el('p', 'w12-empty', '暂无真实 W13 历史任务；请在统一工程视图点击启动 A/R/H/iOS 单线或 W 入口任务后查看实时采样。'));
      return;
    }
    recent.forEach(function (r) {
      var btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'w13-history-item';
      btn.setAttribute('data-w13-task-id', r.taskId);
      btn.setAttribute('role', 'listitem');
      if (r.taskId === state.selectedTaskId) btn.setAttribute('aria-current', 'true');
      var top = el('div', 'w13-history-top');
      top.appendChild(el('span', 'w12-chip', stateLabel(r.state))).setAttribute('data-state', r.state);
      top.appendChild(el('span', 'w12-chip', outcomeLabel(r.outcome)));
      top.appendChild(el('strong', '', (r.project || 'W') + ' · ' + actionLabel(r.action)));
      btn.appendChild(top);
      btn.appendChild(el('p', 'w12-summary-meta', r.taskId + ' · 样本 ' + r.sampleCountObserved + (r.samplesTruncated ? '（存储已截断）' : '') +
        ' · 缺测 ' + r.missingSampleCount + ' · 告警 ' + r.alerts.length +
        (r.growth.suspected ? ' · 疑似增长（待复核，不能断言泄漏）' : '')));
      btn.appendChild(el('p', 'w13-history-peaks', '峰值 CPU ' + (r.peaks.cpuPct === null ? '缺测' : fmtNum(r.peaks.cpuPct, 2) + '%') +
        ' · RSS ' + (r.peaks.rssMB === null ? '缺测' : fmtNum(r.peaks.rssMB, 2) + ' MB') + ' · 线程 ' + (r.peaks.threads === null ? '缺测' : r.peaks.threads) +
        ' · 实际间隔 ' + (r.aggregates.actualIntervalMeanMs === null ? '—' : fmtNum(r.aggregates.actualIntervalMeanMs, 1) + ' ms')));
      btn.appendChild(el('p', 'w12-summary-meta', '开始 ' + fmtTime(r.startedAt) + ' · 耗时 ' + fmtMs(r.durationMs) + ' · 源 ' + r.source.provider + ' · 覆盖 ' + (r.aggregates.coverageRatio === null ? '—' : fmtNum(r.aggregates.coverageRatio * 100, 0) + '%')));
      els.historyList.appendChild(btn);
    });
    els.historyList.scrollTop = prevScroll;
    if (focusId) {
      var target = null;
      var buttons = els.historyList.querySelectorAll('[data-w13-task-id]');
      for (var i = 0; i < buttons.length; i += 1) if (buttons[i].getAttribute('data-w13-task-id') === focusId) { target = buttons[i]; break; }
      if (target && !target.disabled) { try { target.focus({ preventScroll: true }); } catch (e) { target.focus(); } }
    }
  }

  function renderSelects(w13state) {
    if (!els.baselineSelect || !els.candidateSelect) return;
    var recent = w13state && Array.isArray(w13state.recent) ? w13state.recent : [];
    var sig = recent.map(function (r) { return r.taskId + '|' + r.action + '|' + (r.line || '') + '|' + r.state + '|' + r.sampleCountStored; }).join(';');
    if (sig !== state.selectSig) {
      state.selectSig = sig;
      var oldBase = els.baselineSelect.value;
      var oldCand = els.candidateSelect.value;
      clearChildren(els.baselineSelect);
      clearChildren(els.candidateSelect);
      if (!recent.length) {
        var opt0 = el('option', '', '暂无历史任务');
        opt0.value = '';
        els.baselineSelect.appendChild(opt0);
        var opt1 = el('option', '', '暂无历史任务');
        opt1.value = '';
        els.candidateSelect.appendChild(opt1);
      } else {
        recent.forEach(function (r) {
          var text = '[' + (r.project || 'W') + '] ' + r.taskId + ' · ' + actionLabel(r.action) + ' · ' + stateLabel(r.state) + ' · 样本 ' + r.sampleCountObserved;
          var ob = el('option', '', text); ob.value = r.taskId; els.baselineSelect.appendChild(ob);
          var oc = el('option', '', text); oc.value = r.taskId; els.candidateSelect.appendChild(oc);
        });
        var completed = recent.filter(function (r) { return r.state === 'completed'; });
        var candDefault = completed.length ? completed[0].taskId : recent[0].taskId;
        var baseDefault = null;
        if (completed.length > 1) {
          var cdef = completed[0];
          var matching = completed.slice(1).find(function (r) { return r.action === cdef.action && r.line === cdef.line; });
          baseDefault = matching ? matching.taskId : completed[1].taskId;
        } else if (recent.length > 1) baseDefault = recent[1].taskId; else baseDefault = recent[0].taskId;
        els.candidateSelect.value = oldCand && recent.some(function (r) { return r.taskId === oldCand; }) ? oldCand : candDefault;
        els.baselineSelect.value = oldBase && recent.some(function (r) { return r.taskId === oldBase; }) ? oldBase : (baseDefault || candDefault);
      }
    }
    var canUse = state.mode === 'live' && !state.demoMode && recent.length > 0 && !state.sessionInvalid;
    setDisabled(els.baselineSelect, !canUse);
    setDisabled(els.candidateSelect, !canUse);
    setDisabled(els.compareBtn, !canUse || !els.baselineSelect.value || !els.candidateSelect.value);
  }

  function renderConcurrency(w13state) {
    if (!els.concurrency) return;
    clearChildren(els.concurrency);
    var concurrency = w13state && w13state.concurrency ? w13state.concurrency : null;
    if (!concurrency || !concurrency.observedTasks) {
      els.concurrency.appendChild(el('p', 'w12-summary-meta', '等待真实任务观测；并发分析仅基于本次服务观测到的任务执行窗口重叠与采样合计上界，不作因果/性能回归断言。'));
      return;
    }
    els.concurrency.appendChild(el('p', 'w13-small-note', '观测任务 ' + concurrency.observedTasks + ' · 重叠对 ' + concurrency.overlappingPairs + ' · 疑似资源竞争对 ' + concurrency.suspectedPairs + '。' + concurrency.note));
    appendConcurrencyPairs(els.concurrency, concurrency);
  }

  function appendConcurrencyPairs(container, concurrency) {
    if (!container || !concurrency) return;
    if (!concurrency.pairs || !concurrency.pairs.length) {
      container.appendChild(el('p', 'w12-summary-meta', '未观测到重叠执行窗口（W09/W11 独占任务与短单线任务可能不重叠）。'));
      return;
    }
    var ul = el('ul', 'w12-detail-list');
    concurrency.pairs.forEach(function (pair) {
      var li = el('li', '');
      li.setAttribute('data-w13-pair-suspected', pair.suspected ? 'true' : 'false');
      var verdict = pair.suspected
        ? '疑似资源竞争提示（合计峰值上界达到压力观察阈值；非同一时刻测量，仅作提示，不作因果/性能回归断言）'
        : '仅重叠未判竞争（合计峰值上界未达到资源压力观察阈值或指标不足；非同一时刻测量，仅记录窗口重叠事实）';
      li.textContent = '重叠任务 ' + pair.taskIds.join(' ↔ ') + ' · 动作 ' + pair.actions.join('/') + ' · 工程 ' + pair.projects.join('/') +
        ' · 重叠 ' + fmtMs(pair.overlapMs) + ' · 合计峰值上界 CPU ' + (pair.combinedPeakCpuPct === null ? '缺测' : fmtNum(pair.combinedPeakCpuPct, 2) + '%') +
        ' / RSS ' + (pair.combinedPeakRssMB === null ? '缺测' : fmtNum(pair.combinedPeakRssMB, 2) + ' MB') + ' · ' + verdict + ' · ' + pair.note;
      ul.appendChild(li);
    });
    container.appendChild(ul);
  }

  function renderAlertsGlobal(w13state) {
    if (!els.alerts) return;
    var recent = w13state && Array.isArray(w13state.recent) ? w13state.recent : [];
    clearChildren(els.alerts);
    if (!recent.length) {
      els.alerts.appendChild(el('p', 'w12-summary-meta', '暂无任务告警；预算超阈/缺测按任务/指标聚合降噪，不逐样本刷屏。'));
      return;
    }
    var emitted = 0;
    recent.forEach(function (r) {
      emitted += r.alerts.length;
      if (!r.alerts.length) return;
      var ul = el('ul', 'w12-detail-list');
      ul.appendChild(el('li', 'w13-alert-head', '任务 ' + r.taskId + '（' + r.project + ' · ' + actionLabel(r.action) + '）：原始事件 ' + r.alertStats.rawEvents +
        '（超阈 ' + r.alertStats.rawExceedances + ' / 缺测 ' + r.alertStats.rawMissingSamples + '）→ 聚合 ' + r.alertStats.emittedAlerts + ' 条，抑制 ' + r.alertStats.suppressed + ' 条'));
      r.alerts.forEach(function (a) {
        ul.appendChild(el('li', 'w13-alert-item', '[' + a.kind + '/' + a.severity + '] ' + a.message + '（首次 ' + fmtTime(a.firstAt) + '，末次 ' + fmtTime(a.lastAt) + '）'));
      });
      els.alerts.appendChild(ul);
    });
    if (!emitted) els.alerts.appendChild(el('p', 'w12-summary-meta', '当前历史任务未触发预算/缺测告警；仍按任务/指标聚合并记录原始事件数（当前 0）。'));
  }

  function renderSummaryState(w13state) {
    var rt = w13state.runtime || {};
    var sum = w13state.summary || {};
    var cfg = w13state.config || {};
    setText('w13SummaryMeta', '活动采样 ' + (rt.activeSamplers || 0) + ' · 历史 ' + (sum.retainedTasks || 0) + ' / ' + (cfg.historyLimit || '—') +
      ' · 样本 ' + (sum.observedSamples || 0) + ' · 缺测 ' + (sum.missingSamples || 0) + ' · 告警 ' + (sum.alertsEmitted || 0) + ' · 源 ' + (rt.providerSource || '—') + ' · ' + (rt.providerPlatform || '—'));
    if (els.scopeNote) els.scopeNote.textContent = '范围：本次 W12 本机回环服务显式启动的白名单任务自有子进程树（A/R/H/iOS/W；V/T/D 未接入不伪造）；仅实时观测，不接受任意 PID/命令/路径或扩权；实时采样与 W12 任务后 rusage 严格分开，缺测保持 null 不补零。';
    renderProjectBoard(w13state);
    renderSourceInfo(w13state);
    renderHistoryList(w13state);
    renderSelects(w13state);
    renderConcurrency(w13state);
    renderAlertsGlobal(w13state);
    var hasSelection = !!(state.selectedTaskId && state.selectedTask);
    setDisabled(els.exportJsonBtn, state.mode !== 'live' || !hasSelection);
    setDisabled(els.exportMdBtn, state.mode !== 'live' || !hasSelection);
  }

  function renderOfflineDetailBase() {
    if (els.selectedMeta) {
      clearChildren(els.selectedMeta);
      els.selectedMeta.appendChild(el('p', 'w12-empty', '离线只读：不连接服务、不发起网络请求。可展开下方「W13 离线快照只读校验」校验已在服务端导出的脱敏快照；实时采样历史请启动 W12 服务后查看。'));
    }
    if (els.peakCards) { clearChildren(els.peakCards); els.peakCards.appendChild(el('p', 'w12-summary-meta', '离线无实时卡片；V/T/D 无适配器未接入，不伪造数据。')); }
    if (els.chart) { clearChildren(els.chart); els.chart.appendChild(el('p', 'w12-summary-meta', '离线只读：不绘制或模拟实时曲线。')); }
    if (els.sampleTableWrap) { clearChildren(els.sampleTableWrap); }
    if (els.alerts) { clearChildren(els.alerts); els.alerts.appendChild(el('p', 'w12-summary-meta', '离线只读：无实时告警；快照内告警可在离线快照只读结果查看。')); }
    if (els.growth) { clearChildren(els.growth); els.growth.appendChild(el('p', 'w12-summary-meta', '离线只读：疑似持续增长不能断言内存泄漏。')); }
    if (els.rusage) { clearChildren(els.rusage); els.rusage.appendChild(el('p', 'w12-summary-meta', '离线只读：实时采样与 W12 任务后 rusage 分开，不互相替代。')); }
    if (els.concurrency) { clearChildren(els.concurrency); els.concurrency.appendChild(el('p', 'w12-summary-meta', '离线只读：经 W13 离线快照查看单任务并发观察，不连接服务。')); }
    if (els.limits) {
      clearChildren(els.limits);
      var ul = el('ul', 'w12-detail-list');
      ul.appendChild(el('li', '', '离线只读模式：W13 实时监测与基线对比需连接本机 127.0.0.1 W12 服务；本页不会发起任何网络请求。'));
      ul.appendChild(el('li', '', '仅监测 W12 显式白名单任务自有子进程树；V/T/D 未接入，不伪造。'));
      ul.appendChild(el('li', '', 'W13 实时采样仅为观测提示，疑似增长不能断言泄漏，不授予合并/发布/审批。'));
      els.limits.appendChild(ul);
    }
    if (els.replayStatus) els.replayStatus.textContent = '离线只读：无历史回放';
    if (els.replaySlider) els.replaySlider.disabled = true;
    if (els.replayStepBtn) els.replayStepBtn.disabled = true;
    if (els.replayPlayBtn) els.replayPlayBtn.disabled = true;
  }

  function sync(payload) {
    state.lastPayload = payload || null;
    if (!state.initialized) return;
    var p = payload || {};
    state.connected = p.connected === true && p.isLoopbackHttp === true;
    state.demoMode = p.demoMode === true;
    state.sessionInvalid = p.sessionInvalid === true;
    if (els.section) els.section.hidden = state.demoMode;
    if (state.demoMode) { stopReplay(); return; }
    if (!state.connected || !isLoopbackHttp) {
      state.mode = 'offline';
      stopReplay();
      state.w13state = null;
      state.selectedTaskId = null; state.selectedTask = null; state.historySig = ''; state.selectSig = '';
      state.replayIndex = 0;
      if (els.summaryMeta) els.summaryMeta.textContent = '离线只读 · 不连接服务 · 可展开校验 W13 脱敏快照';
      if (els.scopeNote) els.scopeNote.textContent = '范围：仅 W12 本机回环服务显式白名单任务自有子进程树；离线只读不发起网络请求。';
      renderProjectBoard(null);
      renderSourceInfo(null);
      renderHistoryList(null);
      renderSelects(null);
      renderOfflineDetailBase();
      setDisabled(els.exportJsonBtn, true); setDisabled(els.exportMdBtn, true); setDisabled(els.compareBtn, true);
      return;
    }
    state.mode = 'live';
    refreshW13();
  }

  function refreshW13() {
    if (!isLoopbackHttp || state.mode !== 'live' || state.demoMode || state.stateFetching) return;
    if (Date.now() - state.lastStateFetchAt < 350) return;
    state.stateFetching = true;
    state.lastStateFetchAt = Date.now();
    fetch('/api/w13/state', { method: 'GET', credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
      .then(function (res) { return res.json().catch(function () { return {}; }).then(function (data) { return { res: res, data: data }; }); })
      .then(function (result) {
        if (state.mode !== 'live' || state.demoMode) return;
        if (!result.res.ok || !result.data || result.data.ok !== true || result.data.format !== 'u-aetheria-w13-state') {
          var msg = result.data && result.data.error && result.data.error.message ? result.data.error.message : ('W13 状态读取失败（HTTP ' + result.res.status + '）');
          showW13Status(msg, true);
          return;
        }
        state.w13state = result.data;
        ensureSelection(result.data);
        renderSummaryState(result.data);
        var recent = Array.isArray(result.data.recent) ? result.data.recent : [];
        var selectedSummary = recent.find(function (r) { return r.taskId === state.selectedTaskId; }) || null;
        if (state.selectedTaskId && selectedSummary) {
          var needFetch = !state.selectedTask || state.selectedTask.taskId !== state.selectedTaskId ||
            state.selectedTask.updatedAt !== selectedSummary.updatedAt || state.selectedTask.sampleCountObserved !== selectedSummary.sampleCountObserved ||
            state.selectedTask.state !== selectedSummary.state;
          if (needFetch && !state.taskFetching) fetchTaskDetail(state.selectedTaskId);
        }
      })
      .catch(function () { showW13Status('W13 状态读取失败：请确认本机回环服务仍在运行（不向外部网络发送请求）。', true); })
      .finally(function () { state.stateFetching = false; });
  }

  function ensureSelection(w13state) {
    var recent = w13state && Array.isArray(w13state.recent) ? w13state.recent : [];
    if (!recent.length) {
      state.selectedTaskId = null; state.selectedTask = null;
      state.replayIndex = 0; stopReplay();
      clearChildren(els.selectedMeta); els.selectedMeta.appendChild(el('p', 'w12-empty', '暂无 W13 实时观测记录。请启动 A/R/H/iOS 单线或 W 入口任务；仅监测 W12 白名单任务自有子进程树，不接受任意 PID/命令/路径。'));
      if (els.peakCards) clearChildren(els.peakCards);
      if (els.chart) { clearChildren(els.chart); els.chart.appendChild(el('p', 'w12-summary-meta', '等待真实样本（不绘制模拟数据）。')); }
      if (els.sampleTableWrap) { clearChildren(els.sampleTableWrap); els.sampleTableWrap.appendChild(el('p', 'w12-summary-meta', '暂无实时样本。')); }
      if (els.rusage) { clearChildren(els.rusage); els.rusage.appendChild(el('p', 'w12-summary-meta', '暂无与 W12 任务后 rusage 的对照。')); }
      updateReplayUi();
      return;
    }
    if (!state.selectedTaskId || !recent.some(function (r) { return r.taskId === state.selectedTaskId; })) {
      state.selectedTaskId = recent[0].taskId;
      state.selectedTask = null;
      state.replayIndex = 0;
      stopReplay();
      renderHistoryList(w13state);
    }
  }

  function selectTask(id) {
    if (!W13_TASK_ID_RE.test(id)) return;
    if (state.selectedTaskId !== id) {
      state.selectedTaskId = id;
      state.selectedTask = null;
      state.replayIndex = 0;
      stopReplay();
      state.historySig = '';
      if (state.w13state) renderHistoryList(state.w13state);
      renderSummaryState(state.w13state || { recent: [], config: {}, runtime: {}, summary: {}, concurrency: null });
      fetchTaskDetail(id);
    } else if (!state.selectedTask && !state.taskFetching) {
      fetchTaskDetail(id);
    }
  }

  function fetchTaskDetail(id) {
    if (!W13_TASK_ID_RE.test(id) || state.mode !== 'live' || state.demoMode) return;
    var seq = ++state.taskFetchSeq;
    state.taskFetching = true;
    fetch('/api/w13/tasks/' + id, { method: 'GET', credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
      .then(function (res) { return res.json().catch(function () { return {}; }).then(function (data) { return { res: res, data: data }; }); })
      .then(function (result) {
        if (seq !== state.taskFetchSeq || state.selectedTaskId !== id || state.mode !== 'live' || state.demoMode) return;
        if (!result.res.ok || !result.data || result.data.ok !== true || !result.data.task) {
          showW13Status(result.data && result.data.error ? result.data.error.message : 'W13 任务观测记录不可用', true);
          return;
        }
        var prevTaskId = state.selectedTask ? state.selectedTask.taskId : null;
        state.selectedTask = result.data.task;
        var n = currentSamples().length;
        if (prevTaskId !== id || state.replayIndex === null || state.replayIndex === undefined || state.replayIndex > n - 1) {
          state.replayIndex = Math.max(0, n - 1);
        }
        renderTaskDetail();
      })
      .catch(function () { showW13Status('W13 任务详情读取失败：本机回环可能已断开。', true); })
      .finally(function () { if (seq === state.taskFetchSeq) state.taskFetching = false; });
  }

  function captureDetailContext() {
    var ctx = { activeId: null, tableScroll: null };
    var active = document.activeElement;
    if (active && active.id && (active.closest ? active.closest('#w13Section') : null)) ctx.activeId = active.id;
    if (els.sampleTableWrap) ctx.tableScroll = els.sampleTableWrap.scrollTop;
    return ctx;
  }
  function restoreDetailContext(ctx) {
    if (!ctx) return;
    if (els.sampleTableWrap && typeof ctx.tableScroll === 'number') els.sampleTableWrap.scrollTop = ctx.tableScroll;
    if (ctx.activeId) {
      var node = $(ctx.activeId);
      if (node && !node.disabled && typeof node.focus === 'function') {
        try { node.focus({ preventScroll: true }); } catch (e) { node.focus(); }
      }
    }
  }

  function addPeakCard(parent, title, value, note) {
    var card = el('div', 'w13-peak-card');
    card.appendChild(el('span', 'w13-peak-label', title));
    card.appendChild(el('strong', 'w13-peak-value', value));
    if (note) card.appendChild(el('span', 'w13-peak-note', note));
    parent.appendChild(card);
  }

  function renderPeakCards(task) {
    if (!els.peakCards) return;
    clearChildren(els.peakCards);
    var p = task.peaks || {};
    var a = task.aggregates || {};
    addPeakCard(els.peakCards, 'CPU 峰值（容量）', p.cpuPct === null ? '缺测' : fmtNum(p.cpuPct, 2) + '%', '100%=全部逻辑核（' + task.source.logicalCpus + ' 核）；' + (p.cpuAt ? '于 ' + fmtTime(p.cpuAt) : '无样本'));
    addPeakCard(els.peakCards, 'RSS 峰值（进程树合计）', p.rssMB === null ? '缺测' : fmtNum(p.rssMB, 2) + ' MB', '十进制 MB；共享页可能重复计入；' + (p.rssAt ? '于 ' + fmtTime(p.rssAt) : '无样本'));
    addPeakCard(els.peakCards, '线程峰值', p.threads === null ? '缺测' : String(p.threads), '进程树线程合计；' + (p.threadsAt ? '于 ' + fmtTime(p.threadsAt) : '无样本'));
    addPeakCard(els.peakCards, '自有进程峰值', p.processCount === null ? '缺测' : String(p.processCount), '仅本次任务自有子进程树；非整机');
    addPeakCard(els.peakCards, '累计 CPU 时间', p.cpuTimeMs === null ? '缺测' : fmtNum(p.cpuTimeMs, 1) + ' ms', '任务树累计（仅加增量，不重复累计；首样本为累计基线）');
    addPeakCard(els.peakCards, '平台磁盘 I/O', p.diskAvailable ? ('读 ' + fmtNum(p.diskReadBytes, 0) + ' / 写 ' + fmtNum(p.diskWriteBytes, 0) + ' bytes') : '缺测', p.diskAvailable ? '累计字节，随进程退出保留已观测增量' : '平台不支持或字段缺失：保持缺测，绝不当 0');
    addPeakCard(els.peakCards, '有效/缺测样本', a.validSampleCount + ' / ' + a.missingSampleCount, '部分样本 ' + a.partialSampleCount + '；存储 ' + a.storedSampleCount + '/' + a.observedSampleCount + (a.samplesTruncated ? '（已截断）' : '') + '；缺测不补零');
    addPeakCard(els.peakCards, '实际间隔 min/mean/max', a.actualIntervalMinMs === null ? '缺测' : fmtNum(a.actualIntervalMinMs, 1) + ' / ' + fmtNum(a.actualIntervalMeanMs, 1) + ' / ' + fmtNum(a.actualIntervalMaxMs, 1) + ' ms', '计划 ' + task.source.plannedIntervalMs + ' ms；最大间隔 ' + fmtMs(a.maxGapMs) + '；覆盖 ' + fmtMs(a.coverageMs) + (a.coverageRatio === null ? '' : '（' + fmtNum(a.coverageRatio * 100, 0) + '%）'));
  }

  function svgEl(tag, attrs, text) {
    var node = document.createElementNS('http://www.w3.org/2000/svg', tag);
    if (attrs) Object.keys(attrs).forEach(function (k) { node.setAttribute(k, String(attrs[k])); });
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function renderChartInto(container, task, options) {
    if (!container) return;
    clearChildren(container);
    var samples = task && Array.isArray(task.samples) ? task.samples : [];
    if (!samples.length) {
      container.appendChild(el('p', 'w12-summary-meta', '无真实样本（任务过短/子进程未登记/采样前退出）；不绘制模拟曲线，缺测不补零。'));
      return;
    }
    var validCpu = samples.filter(function (s) { return s.quality !== 'missing' && typeof s.cpuPct === 'number'; });
    var validRss = samples.filter(function (s) { return s.quality !== 'missing' && typeof s.rssMB === 'number'; });
    if (samples.length < 2 || validCpu.length === 0) {
      container.appendChild(el('p', 'w12-summary-meta', '仅 ' + samples.length + ' 个真实样本（或无数值 CPU 样本），不足以连线；保持真实点/缺测显示，不补点。'));
    }
    var monoVals = samples.map(function (s) { return s.monoMs; }).filter(function (v) { return typeof v === 'number' && isFinite(v); });
    var tMin = monoVals.length ? Math.min.apply(null, monoVals) : 0;
    var tMax = monoVals.length ? Math.max.apply(null, monoVals) : 0;
    var hasSpan = tMax > tMin;
    var svg = svgEl('svg', {
      viewBox: '0 0 640 236', role: 'img', 'aria-label': 'W13 实时 CPU 与 RSS 时间序列（真实样本，按实际 monoMs 定位，非模拟）', class: 'w13-chart-svg',
      'data-w13-x-basis': 'monoMs', 'data-w13-time-min-ms': String(tMin), 'data-w13-time-max-ms': String(tMax), 'data-w13-sample-count': String(samples.length)
    });
    var W = 640; var H = 236; var left = 50; var right = 14; var plotW = W - left - right;
    var cpuTop = 18; var cpuBottom = 108; var rssTop = 128; var rssBottom = 222;
    function roundCoord(v) { return Math.round(v * 100) / 100; }
    function xForSample(s) {
      if (!hasSpan || typeof s.monoMs !== 'number' || !isFinite(s.monoMs)) return left + plotW / 2;
      return left + ((s.monoMs - tMin) / (tMax - tMin)) * plotW;
    }
    var cpuMax = 1; validCpu.forEach(function (s) { if (s.cpuPct > cpuMax) cpuMax = s.cpuPct; }); cpuMax = Math.min(100, Math.max(1, cpuMax * 1.15));
    var rssMax = 1; validRss.forEach(function (s) { if (s.rssMB > rssMax) rssMax = s.rssMB; }); rssMax = Math.max(1, rssMax * 1.15);
    function yCpu(v) { return cpuBottom - (v / cpuMax) * (cpuBottom - cpuTop); }
    function yRss(v) { return rssBottom - (v / rssMax) * (rssBottom - rssTop); }
    svg.appendChild(svgEl('line', { x1: left, y1: cpuBottom, x2: left + plotW, y2: cpuBottom, class: 'w13-axis' }));
    svg.appendChild(svgEl('line', { x1: left, y1: cpuTop, x2: left, y2: cpuBottom, class: 'w13-axis' }));
    svg.appendChild(svgEl('line', { x1: left, y1: rssBottom, x2: left + plotW, y2: rssBottom, class: 'w13-axis' }));
    svg.appendChild(svgEl('line', { x1: left, y1: rssTop, x2: left, y2: rssBottom, class: 'w13-axis' }));
    svg.appendChild(svgEl('text', { x: left, y: 13, class: 'w13-axis-label' }, 'CPU %（容量占比，峰值 ' + fmtNum(task.peaks.cpuPct, 2) + '%）'));
    svg.appendChild(svgEl('text', { x: left, y: 123, class: 'w13-axis-label' }, 'RSS MB（峰值 ' + fmtNum(task.peaks.rssMB, 2) + ' MB）'));
    svg.appendChild(svgEl('text', { x: 2, y: cpuTop + 9, class: 'w13-axis-label' }, fmtNum(cpuMax, 1)));
    svg.appendChild(svgEl('text', { x: 2, y: cpuBottom + 3, class: 'w13-axis-label' }, '0'));
    svg.appendChild(svgEl('text', { x: 2, y: rssTop + 9, class: 'w13-axis-label' }, fmtNum(rssMax, 1)));
    svg.appendChild(svgEl('text', { x: 2, y: rssBottom + 3, class: 'w13-axis-label' }, '0'));
    function addSeries(metric, yFn, clsBuffer, clsLine) {
      var segs = []; var cur = [];
      for (var i = 0; i < samples.length; i += 1) {
        var s = samples[i];
        if (s.quality === 'missing' || typeof s[metric] !== 'number') { if (cur.length) { segs.push(cur); cur = []; } continue; }
        cur.push([roundCoord(xForSample(s)), roundCoord(yFn(s[metric]))]);
      }
      if (cur.length) segs.push(cur);
      segs.forEach(function (pts) {
        if (pts.length >= 2) svg.appendChild(svgEl('polyline', { points: pts.map(function (p) { return p[0] + ',' + p[1]; }).join(' '), class: clsLine }));
        pts.forEach(function (p) { svg.appendChild(svgEl('circle', { cx: p[0], cy: p[1], r: 1.8, class: clsBuffer })); });
      });
      for (var j = 0; j < samples.length; j += 1) {
        var sj = samples[j];
        if (sj.quality === 'missing' || typeof sj[metric] !== 'number') continue;
        var dot = svgEl('circle', {
          cx: roundCoord(xForSample(sj)), cy: roundCoord(yFn(sj[metric])), r: 4.2, class: 'w13-chart-point is-hit',
          'data-w13-sample-seq': String(sj.seq), 'data-w13-metric': metric, 'data-w13-mono-ms': String(sj.monoMs)
        });
        dot.appendChild(svgEl('title', {}, 'seq ' + sj.seq + ' · monoMs=' + fmtNum(sj.monoMs, 3) + ' · ' + sj.at + ' · ' + metric + '=' + fmtNum(sj[metric], 2) + ' · 间隔 ' + fmtMs(sj.actualIntervalMs) + ' · 质量 ' + sj.quality));
        svg.appendChild(dot);
      }
    }
    addSeries('cpuPct', yCpu, 'w13-chart-dot-cpu', 'w13-chart-line-cpu');
    addSeries('rssMB', yRss, 'w13-chart-dot-rss', 'w13-chart-line-rss');
    // 回放游标按样本真实 monoMs 定位；回放序号在 SVG 外独立说明，避免与时间范围文字在 y=245 重叠。
    var replay = options && options.replay ? options.replay : null;
    var replayIdx = -1;
    if (replay) replayIdx = samples.findIndex(function (s) { return s.seq === replay.seq; });
    if (replayIdx >= 0) {
      var rs = samples[replayIdx];
      var rx = roundCoord(xForSample(rs));
      svg.appendChild(svgEl('line', {
        x1: rx, y1: cpuTop, x2: rx, y2: rssBottom, class: 'w13-chart-cursor',
        'data-w13-cursor-seq': String(rs.seq), 'data-w13-cursor-mono-ms': String(rs.monoMs)
      }));
    }
    container.appendChild(svg);
    var rangeLine = el('p', 'w13-chart-range', '时间范围：首 ' + fmtTime(samples[0].at) + ' → 末 ' + fmtTime(samples[samples.length - 1].at) +
      ' · monoMs ' + fmtNum(tMin, 1) + ' → ' + fmtNum(tMax, 1) + ' ms（跨度 ' + fmtMs(tMax - tMin) + '） · 实际样本 ' + samples.length + ' 点 · 横轴与游标按实际 monoMs 定位（不插值/不补点）');
    rangeLine.setAttribute('data-w13-chart-range', 'true');
    container.appendChild(rangeLine);
    if (replayIdx >= 0) {
      var replaySampleNow = samples[replayIdx];
      var replayLine = el('p', 'w13-chart-replay-note', '当前回放游标：seq ' + replaySampleNow.seq + ' · 实际 monoMs ' + fmtNum(replaySampleNow.monoMs, 1) + ' ms · ' + fmtTime(replaySampleNow.at));
      replayLine.setAttribute('data-w13-chart-replay', 'true');
      container.appendChild(replayLine);
    }
    if (samples.some(function (s) { return s.quality === 'missing'; })) {
      container.appendChild(el('p', 'w13-chart-note', '含缺测样本：曲线在缺测处断开，缺测字段保持 null 不补零（不绘制假点）。'));
    }
    if (samples.some(function (s) { return s.missingReason === 'new-descendant-unverified'; })) {
      container.appendChild(el('p', 'w13-chart-note', '含无法确认新生后代样本（partial/new-descendant-unverified）：其首次累计 CPU 未计入本次树占比，显示值可能低估；不把监督进程或父进程 CPU 冒充整树 CPU。'));
    }
  }

  function renderChart(task) {
    renderChartInto(els.chart, task, { replay: replaySample() });
  }

  function buildSampleTable(task) {
    var wrap = el('div', 'w13-table-inner');
    var table = el('table', 'w13-sample-table');
    var thead = el('thead', '');
    var hr = el('tr', '');
    ['seq', '时间（UTC）', '相对单调 ms', '实际间隔 ms', '质量/缺测', '进程', '线程', 'CPU%（容量）', '累计 CPU ms', 'RSS MB', '磁盘读 / 写 bytes'].forEach(function (h) { hr.appendChild(el('th', '', h)); });
    thead.appendChild(hr); table.appendChild(thead);
    var tbody = el('tbody', '');
    var samples = Array.isArray(task.samples) ? task.samples : [];
    if (!samples.length) {
      var tr0 = el('tr', '');
      var td0 = el('td', '', '无真实样本（缺测不补零，不伪造 0）'); td0.setAttribute('colspan', '11');
      tr0.appendChild(td0); tbody.appendChild(tr0);
    }
    samples.forEach(function (s) {
      var tr = el('tr', s.quality === 'missing' ? 'is-missing' : (s.quality === 'partial' ? 'is-partial' : ''));
      tr.setAttribute('data-w13-sample-seq', String(s.seq));
      var cells = [
        String(s.seq), fmtTime(s.at), fmtNum(s.monoMs, 1), s.actualIntervalMs === null ? '—' : fmtNum(s.actualIntervalMs, 1),
        s.quality + (s.missingReason ? '/' + s.missingReason + (s.missingReason === 'new-descendant-unverified' ? '（新生后代创建时间无法确认，未计入其首段 CPU，树占比可能低估）' : '') : ''),
        s.processCount === null ? '缺测' : String(s.processCount),
        s.threadCount === null ? '缺测' : String(s.threadCount),
        s.cpuPct === null ? '缺测' : fmtNum(s.cpuPct, 3),
        s.cpuTimeMs === null ? '缺测' : fmtNum(s.cpuTimeMs, 2),
        s.rssMB === null ? '缺测' : fmtNum(s.rssMB, 3),
        s.diskAvailable ? (fmtNum(s.diskReadBytes, 0) + ' / ' + fmtNum(s.diskWriteBytes, 0)) : '缺测（不补零）'
      ];
      cells.forEach(function (c) { tr.appendChild(el('td', '', c)); });
      tbody.appendChild(tr);
    });
    table.appendChild(tbody); wrap.appendChild(table);
    return wrap;
  }

  function renderTaskDetail() {
    var ctx = captureDetailContext();
    var task = state.selectedTask;
    if (!task) {
      if (els.selectedMeta) {
        clearChildren(els.selectedMeta);
        els.selectedMeta.appendChild(el('p', 'w12-empty', '正在读取 W13 观测记录或暂无记录；不连接服务时保持离线只读。'));
      }
      if (els.peakCards) clearChildren(els.peakCards);
      if (els.chart) { clearChildren(els.chart); els.chart.appendChild(el('p', 'w12-summary-meta', '等待真实任务样本。')); }
      if (els.sampleTableWrap) { clearChildren(els.sampleTableWrap); }
      restoreDetailContext(ctx);
      return;
    }
    if (els.selectedMeta) {
      clearChildren(els.selectedMeta);
      els.selectedMeta.setAttribute('data-w13-detail-task-id', task.taskId);
      var top = el('div', 'w12-task-item-top');
      var stChip = el('span', 'w12-chip', stateLabel(task.state)); stChip.setAttribute('data-state', task.state); top.appendChild(stChip);
      top.appendChild(el('span', 'w12-chip', outcomeLabel(task.outcome)));
      top.appendChild(el('strong', '', task.label));
      els.selectedMeta.appendChild(top);
      els.selectedMeta.appendChild(el('p', 'w12-task-id', task.taskId + ' · ' + actionLabel(task.action) + ' · 工程归因 ' + task.project + '（projects: ' + task.projects.join(', ') + '） · 开始 ' + fmtTime(task.startedAt) + ' · 结束 ' + fmtTime(task.finishedAt) + ' · 耗时 ' + fmtMs(task.durationMs)));
      els.selectedMeta.appendChild(el('p', 'w13-source-line', '采样源：' + task.source.provider + ' / ' + task.source.platform + ' · ' + task.source.method + ' · 时钟：' + task.source.clock + ' · 计划间隔 ' + task.source.plannedIntervalMs + ' ms · 实际间隔 ' + (task.aggregates.actualIntervalMeanMs === null ? '—' : fmtNum(task.aggregates.actualIntervalMeanMs, 1) + ' ms') + ' · 覆盖 ' + fmtMs(task.aggregates.coverageMs)));
      els.selectedMeta.appendChild(el('p', 'w13-source-line', '范围：' + task.source.scope + '（仅任务自有子进程树） · CPU 口径：' + task.source.cpuBasis + '（100%=全部逻辑核，' + task.source.logicalCpus + ' 核） · RSS 单位：' + task.source.rssUnit + '（十进制，共享页可能重复计入） · 缺测 ' + task.missingSampleCount + '（null 不当 0）' + (task.samplesTruncated ? ' · 样本存储已截断（观测 ' + task.sampleCountObserved + ' / 存储 ' + task.sampleCountStored + '）' : '')));
    }
    renderPeakCards(task);
    renderChart(task);
    if (els.sampleTableWrap) {
      clearChildren(els.sampleTableWrap);
      els.sampleTableWrap.appendChild(buildSampleTable(task));
    }
    if (els.alerts) {
      clearChildren(els.alerts);
      els.alerts.appendChild(el('p', 'w13-small-note', '当前任务告警统计：原始超阈 ' + task.alertStats.rawExceedances + '，原始缺测 ' + task.alertStats.rawMissingSamples + '，原始事件 ' + task.alertStats.rawEvents + ' → 聚合 ' + task.alertStats.emittedAlerts + ' 条，抑制重复 ' + task.alertStats.suppressed + ' 条。' + task.alertStats.policy));
      if (!task.alerts.length) els.alerts.appendChild(el('p', 'w12-summary-meta', '本任务未触发预算/缺测告警（阈值 CPU ' + task.budgets.cpuPct + '% / RSS ' + task.budgets.rssMB + ' MB / 线程 ' + task.budgets.threads + '）。'));
      else {
        var al = el('ul', 'w12-detail-list');
        task.alerts.forEach(function (a) { al.appendChild(el('li', 'w13-alert-item', '[' + a.kind + '/' + a.severity + '] ' + a.message + '（首次 ' + fmtTime(a.firstAt) + '，末次 ' + fmtTime(a.lastAt) + '）')); });
        els.alerts.appendChild(al);
      }
    }
    if (els.growth) {
      clearChildren(els.growth);
      var g = task.growth;
      els.growth.appendChild(el('p', 'w13-growth-head', (g.suspected ? '疑似持续增长（观测提示）' : '未判定持续增长') + ' · ' + g.basis));
      els.growth.appendChild(el('p', 'w12-summary-meta', '样本 ' + g.sampleCount + '（有效 ' + g.validSampleCount + '） · 窗口 ' + fmtMs(g.spanMs) + ' · RSS ' + fmtMB(g.startMB) + ' → ' + fmtMB(g.endMB) + ' · 变化 ' + (g.deltaMB === null ? '—' : fmtNum(g.deltaMB, 2) + ' MB') + ' · 斜率 ' + (g.slopeMBPerSec === null ? '—' : fmtNum(g.slopeMBPerSec, 3) + ' MB/s') + ' · 上升比例 ' + (g.positiveDeltaRatio === null ? '—' : fmtNum(g.positiveDeltaRatio, 2)) + ' · R² ' + (g.r2 === null ? '—' : fmtNum(g.r2, 2))));
      els.growth.appendChild(el('p', 'w13-disclaimer', '边界：' + g.note + '（不能断言内存泄漏，不构成性能回归/合并结论）'));
    }
    if (els.rusage) {
      clearChildren(els.rusage);
      var pr = task.postRunResource || {};
      var rt = el('table', 'w13-rusage-table');
      var hr = el('tr', ''); ['口径', 'CPU', '内存', '窗口/方式', '说明'].forEach(function (h) { hr.appendChild(el('th', '', h)); }); rt.appendChild(hr);
      var r1 = el('tr', '');
      ['W13 实时进程树采样（本页）', (task.peaks.cpuPct === null ? '缺测' : fmtNum(task.peaks.cpuPct, 2) + '% 峰值 / ' + fmtNum(task.aggregates.cpuMeanPct, 2) + '% 均值'), (task.peaks.rssMB === null ? '缺测' : fmtNum(task.peaks.rssMB, 2) + ' MB 峰值'), '运行中实际间隔 ' + (task.aggregates.actualIntervalMeanMs === null ? '—' : fmtNum(task.aggregates.actualIntervalMeanMs, 1) + ' ms') + '；覆盖 ' + fmtMs(task.aggregates.coverageMs), '实时时间序列（自有子进程树，非任务后汇总）'].forEach(function (c) { r1.appendChild(el('td', '', c)); });
      rt.appendChild(r1);
      var r2 = el('tr', '');
      ['W12 任务后 rusage 汇总（W07）', '可用=' + (pr.cpuAvailable ? '是' : '否') + ' · 均值 ' + (pr.cpuAvgPct === null ? '缺测' : fmtNum(pr.cpuAvgPct, 2) + '%') + ' · CPU 时间 ' + (pr.cpuTimeMs === null ? '缺测' : fmtNum(pr.cpuTimeMs, 1) + ' ms'), '可用=' + (pr.memoryAvailable ? '是' : '否') + ' · 峰值 ' + (pr.memoryPeakMB === null ? '缺测' : fmtNum(pr.memoryPeakMB, 2) + ' ' + (pr.rssUnit || 'MB')), 'measurementTiming=' + (pr.measurementTiming || '—') + ' · duration=' + fmtMs(pr.durationMs), safeText(pr.note || pr.basis || '—', 220)].forEach(function (c) { r2.appendChild(el('td', '', c)); });
      rt.appendChild(r2);
      els.rusage.appendChild(rt);
      els.rusage.appendChild(el('p', 'w13-disclaimer', 'W13 实时峰值/均值与 W12/W07 任务后 rusage 汇总的口径、窗口、采样方式不同，严格分开展示，不互相替代；两者均不授予合并。'));
    }
    if (els.limits) {
      clearChildren(els.limits);
      els.limits.appendChild(el('p', 'w13-small-note', '完整性拒绝：PID 复用 ' + task.integrity.rejectedPidReuse + ' · 跨任务越界 ' + task.integrity.rejectedCrossTask + ' · 非自有进程 ' + task.integrity.rejectedForeignProcesses + ' · 采样器错误 ' + task.integrity.providerErrors + '。'));
      var ul = el('ul', 'w12-detail-list');
      (task.limitations || []).forEach(function (item) { ul.appendChild(el('li', '', item)); });
      els.limits.appendChild(ul);
    }
    updateReplayUi();
    restoreDetailContext(ctx);
    setDisabled(els.exportJsonBtn, state.mode !== 'live' || !state.selectedTask);
    setDisabled(els.exportMdBtn, state.mode !== 'live' || !state.selectedTask);
  }

  function compareSelected() {
    if (!els.compareBtn || state.mode !== 'live') return;
    var baseId = els.baselineSelect ? els.baselineSelect.value : '';
    var candId = els.candidateSelect ? els.candidateSelect.value : '';
    if (!W13_TASK_ID_RE.test(baseId) || !W13_TASK_ID_RE.test(candId)) { showW13Status('请选择有效的基线与候选 W13 任务', true); return; }
    showW13Status('正在读取可比基线对比…', false);
    fetch('/api/w13/compare/' + baseId + '/' + candId, { method: 'GET', credentials: 'same-origin', cache: 'no-store', headers: { Accept: 'application/json' } })
      .then(function (res) { return res.json().catch(function () { return {}; }).then(function (data) { return { res: res, data: data }; }); })
      .then(function (result) {
        if (!result.res.ok || !result.data || result.data.ok !== true) { showW13Status(result.data && result.data.error ? result.data.error.message : '对比失败（本机回环）', true); return; }
        state.compareResult = result.data;
        renderCompareResult();
        showW13Status('基线对比已更新（仅可比条件展示差值参考，不判泄漏/性能回归）。', false);
      })
      .catch(function () { showW13Status('基线对比失败：本机回环连接可能已断开。', true); });
  }

  function renderCompareResult() {
    if (!els.compareResult) return;
    clearChildren(els.compareResult);
    var c = state.compareResult;
    if (!c) { els.compareResult.appendChild(el('p', 'w12-summary-meta', '选择基线与候选后点击「对比基线」；仅同动作/线别/平台/采样来源/口径/单位/采样间隔与足够有效样本时可比，否则只列不可比原因，不输出判定。')); return; }
    var head = el('p', 'w13-compare-head', '基线 ' + (c.baseline ? c.baseline.taskId + '（' + c.baseline.action + '/' + (c.baseline.line || '—') + '）' : '—') + ' → 候选 ' + (c.candidate ? c.candidate.taskId + '（' + c.candidate.action + '/' + (c.candidate.line || '—') + '）' : '—') + ' · ' + (c.comparable ? '可比（informational）' : '不可比（不判定）'));
    els.compareResult.appendChild(head);
    if (!c.comparable) {
      var ul = el('ul', 'w12-detail-list');
      (c.reasons || []).forEach(function (reason) { ul.appendChild(el('li', '', reason)); });
      els.compareResult.appendChild(ul);
      els.compareResult.appendChild(el('p', 'w13-disclaimer', (c.note || '不可比：不计算/展示判定差值，不授予合并。')));
      return;
    }
    var metrics = c.metrics || {};
    var table = el('table', 'w13-compare-table');
    var hr = el('tr', ''); ['指标', '基线', '候选', '差值（候选−基线）', '单位'].forEach(function (h) { hr.appendChild(el('th', '', h)); }); table.appendChild(hr);
    Object.keys(metrics).forEach(function (key) {
      var m = metrics[key];
      var tr = el('tr', '');
      var label = { durationMs: '监督耗时', cpuPeakPct: 'CPU 峰值', cpuMeanPct: 'CPU 均值', rssPeakMB: 'RSS 峰值', rssMeanMB: 'RSS 均值', threadsPeak: '线程峰值', processPeak: '自有进程峰值', diskReadPeakBytes: '磁盘读峰值', diskWritePeakBytes: '磁盘写峰值' }[key] || key;
      [label, m.baseline === null ? '缺测' : fmtNum(m.baseline, 3), m.candidate === null ? '缺测' : fmtNum(m.candidate, 3), m.delta === null ? '缺测' : (m.delta > 0 ? '+' : '') + fmtNum(m.delta, 3), m.unit].forEach(function (cell) { tr.appendChild(el('td', '', cell)); });
      table.appendChild(tr);
    });
    els.compareResult.appendChild(table);
    els.compareResult.appendChild(el('p', 'w13-disclaimer', c.note + (c.diskAvailable === false ? ' 磁盘 I/O 在任一侧缺测：磁盘差值显示缺测，不补零。' : '')));
  }

  function exportSelected(format) {
    if (!state.selectedTaskId || state.mode !== 'live') { showW13Status('导出需要连接本机回环服务并选择 W13 任务；离线快照可通过下方只读校验载入。', true); return; }
    if (state.exporting) return;
    state.exporting = true;
    setDisabled(els.exportJsonBtn, true); setDisabled(els.exportMdBtn, true);
    showW13Status('正在导出 W13 脱敏' + (format === 'json' ? '快照' : '报告') + '…', false);
    fetch('/api/w13/tasks/' + state.selectedTaskId + '/export.' + format, { method: 'GET', credentials: 'same-origin', cache: 'no-store' })
      .then(function (res) {
        if (!res.ok) return res.json().catch(function () { return {}; }).then(function (data) { throw new Error(data && data.error ? data.error.message : '导出失败'); });
        var disp = res.headers.get('Content-Disposition') || '';
        var match = disp.match(/filename="([a-z0-9._-]{1,80})"/i);
        var filename = match ? match[1] : ('w13-monitor-' + state.selectedTaskId + '.' + format);
        return res.blob().then(function (blob) {
          var url = URL.createObjectURL(blob);
          var a = document.createElement('a');
          a.href = url; a.download = filename; a.rel = 'noopener';
          document.body.appendChild(a); a.click(); document.body.removeChild(a);
          window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
          showW13Status('已导出 ' + filename + '（脱敏，不含 PID/命令行/环境/路径/凭据）。', false);
        });
      })
      .catch(function (error) { showW13Status(error && error.message ? error.message : '导出失败（本机回环）', true); })
      .finally(function () {
        state.exporting = false;
        setDisabled(els.exportJsonBtn, state.mode !== 'live' || !state.selectedTask);
        setDisabled(els.exportMdBtn, state.mode !== 'live' || !state.selectedTask);
      });
  }

  function verifyW13SnapshotOffline(raw) {
    function plain(v) { return !!v && typeof v === 'object' && !Array.isArray(v) && (Object.getPrototypeOf(v) === Object.prototype || Object.getPrototypeOf(v) === null); }
    function exact(obj, keys) {
      if (!plain(obj)) return false;
      var ks = Object.keys(obj);
      if (ks.length !== keys.length) return false;
      for (var i = 0; i < keys.length; i += 1) if (!Object.prototype.hasOwnProperty.call(obj, keys[i])) return false;
      return true;
    }
    function fin(v, min, max) { return typeof v === 'number' && isFinite(v) && v >= min && v <= max; }
    function intv(v, min, max) { return typeof v === 'number' && isFinite(v) && Math.floor(v) === v && v >= min && v <= max; }
    function iso(v) { return typeof v === 'string' && v.length >= 1 && v.length <= 40 && isFinite(Date.parse(v)); }
    function safeReason(v, maxLen) { return typeof v === 'string' && v.length >= 1 && v.length <= maxLen && /^[A-Za-z0-9._-]+$/.test(v); }
    function inEnum(v, arr) { return typeof v === 'string' && arr.indexOf(v) !== -1; }
    function fail(error) { return { ok: false, error: error }; }

    function verifySample(s) {
      if (!exact(s, W13_SAMPLE_KEYS)) return '样本字段不符合白名单';
      if (!inEnum(s.quality, ['ok', 'partial', 'missing'])) return '样本质量无效';
      if (!intv(s.seq, 1, 10000000)) return '样本序号无效';
      if (!iso(s.at)) return '样本时间无效';
      if (!fin(s.monoMs, 0, 1e12)) return '样本单调时间无效';
      if (s.actualIntervalMs !== null && !fin(s.actualIntervalMs, 0, 1e9)) return '样本实际间隔无效';
      if (s.missingReason !== null && !safeReason(s.missingReason, 60)) return '样本缺测原因无效';
      if (s.quality === 'missing') {
        if (s.processCount !== null || s.rootCount !== null || s.threadCount !== null || s.cpuPct !== null ||
            s.cpuTimeMs !== null || s.rssMB !== null || s.diskAvailable !== false ||
            s.diskReadBytes !== null || s.diskWriteBytes !== null) return '缺测样本不得以 0/数值补零';
        return null;
      }
      if (!intv(s.processCount, 1, 100000)) return '样本进程数无效';
      if (!intv(s.rootCount, 0, 16)) return '样本根数无效';
      if (!intv(s.threadCount, 0, 1000000)) return '样本线程数无效';
      if (s.cpuPct !== null && !fin(s.cpuPct, 0, 100)) return '样本 CPU 值无效';
      if (s.quality === 'ok' && s.cpuPct === null) return '非 partial 样本 CPU 不得为空';
      if (!fin(s.cpuTimeMs, 0, 1e11)) return '样本累计 CPU 时间无效';
      if (!fin(s.rssMB, 0, 1e9)) return '样本 RSS 无效';
      if (typeof s.diskAvailable !== 'boolean') return '样本磁盘可用标记无效';
      if (s.diskAvailable) {
        if (!fin(s.diskReadBytes, 0, 1e15) || !fin(s.diskWriteBytes, 0, 1e15)) return '样本磁盘字节无效';
      } else if (s.diskReadBytes !== null || s.diskWriteBytes !== null) return '磁盘不可用样本字节必须为 null';
      return null;
    }
    function verifyPeaks(p) {
      if (!exact(p, W13_PEAK_KEYS)) return '峰值字段不符合白名单';
      if (p.cpuPct !== null && !fin(p.cpuPct, 0, 100)) return 'CPU 峰值无效';
      if (p.cpuAt !== null && !iso(p.cpuAt)) return 'CPU 峰值时间无效';
      if (p.rssMB !== null && !fin(p.rssMB, 0, 1e9)) return 'RSS 峰值无效';
      if (p.rssAt !== null && !iso(p.rssAt)) return 'RSS 峰值时间无效';
      if (p.threads !== null && !intv(p.threads, 0, 1000000)) return '线程峰值无效';
      if (p.threadsAt !== null && !iso(p.threadsAt)) return '线程峰值时间无效';
      if (p.processCount !== null && !intv(p.processCount, 0, 100000)) return '进程峰值无效';
      if (p.processAt !== null && !iso(p.processAt)) return '进程峰值时间无效';
      if (p.cpuTimeMs !== null && !fin(p.cpuTimeMs, 0, 1e11)) return '累计 CPU 峰值无效';
      if (p.diskReadBytes !== null && !fin(p.diskReadBytes, 0, 1e15)) return '磁盘读峰值无效';
      if (p.diskWriteBytes !== null && !fin(p.diskWriteBytes, 0, 1e15)) return '磁盘写峰值无效';
      if (typeof p.diskAvailable !== 'boolean') return '磁盘峰值标记无效';
      if (!p.diskAvailable && (p.diskReadBytes !== null || p.diskWriteBytes !== null)) return '磁盘不可用峰值必须为 null';
      return null;
    }
    function verifyAggregates(a) {
      if (!exact(a, W13_AGGREGATE_KEYS)) return '聚合字段不符合白名单';
      var ints = ['observedSampleCount', 'storedSampleCount', 'validSampleCount', 'okSampleCount', 'partialSampleCount', 'missingSampleCount', 'diskAvailableSampleCount', 'diskMissingSampleCount'];
      for (var i = 0; i < ints.length; i += 1) if (!intv(a[ints[i]], 0, 10000000)) return '聚合计数字段无效';
      if (typeof a.samplesTruncated !== 'boolean') return '截断标记无效';
      var nums = ['actualIntervalMinMs', 'actualIntervalMaxMs', 'actualIntervalMeanMs', 'maxGapMs', 'taskDurationMs', 'cpuMeanPct', 'rssMeanMB'];
      for (var j = 0; j < nums.length; j += 1) if (a[nums[j]] !== null && !fin(a[nums[j]], 0, 1e11)) return '聚合数值字段无效';
      if (!fin(a.coverageMs, 0, 1e12)) return '覆盖时长无效';
      if (a.coverageRatio !== null && !fin(a.coverageRatio, 0, 1)) return '覆盖率无效';
      if (a.validSampleCount > a.observedSampleCount || a.storedSampleCount > a.observedSampleCount) return '聚合计数不一致';
      if (a.missingSampleCount + a.validSampleCount !== a.observedSampleCount) return '缺测/有效样本计数不一致';
      if (a.okSampleCount + a.partialSampleCount !== a.validSampleCount) return 'ok/partial 计数不一致';
      if (a.diskAvailableSampleCount + a.diskMissingSampleCount !== a.observedSampleCount) return '磁盘可用/缺测计数不一致';
      return null;
    }
    function verifyGrowth(g) {
      if (!exact(g, W13_GROWTH_KEYS)) return '增长分析字段不符合白名单';
      if (typeof g.suspected !== 'boolean' || g.metric !== 'rssMB') return '增长分析标记无效';
      if (!intv(g.sampleCount, 0, 10000000) || !intv(g.validSampleCount, 0, 10000000)) return '增长样本计数无效';
      var nonneg = ['spanMs', 'startMB', 'endMB', 'positiveDeltaRatio', 'r2'];
      for (var i = 0; i < nonneg.length; i += 1) if (g[nonneg[i]] !== null && !fin(g[nonneg[i]], 0, 1e12)) return '增长数值无效';
      if (g.deltaMB !== null && !(typeof g.deltaMB === 'number' && isFinite(g.deltaMB) && Math.abs(g.deltaMB) <= 1e12)) return '增长差值无效';
      if (g.slopeMBPerSec !== null && !(typeof g.slopeMBPerSec === 'number' && isFinite(g.slopeMBPerSec) && Math.abs(g.slopeMBPerSec) <= 1e12)) return '增长斜率无效';
      if (g.positiveDeltaRatio !== null && g.positiveDeltaRatio > 1) return '上升比例无效';
      if (g.r2 !== null && g.r2 > 1.0001) return 'R² 无效';
      if (typeof g.basis !== 'string' || typeof g.note !== 'string' || g.note.length > 260 || g.basis.length > 200) return '增长说明无效';
      return null;
    }
    function verifyAlertsAndStats(alerts, stats, budgets) {
      if (!Array.isArray(alerts) || alerts.length > 8) return '告警列表无效';
      var ids = {};
      var exceed = 0; var missing = 0;
      for (var i = 0; i < alerts.length; i += 1) {
        var al = alerts[i];
        if (!exact(al, W13_ALERT_KEYS)) return '告警字段不符合白名单';
        if (typeof al.id !== 'string' || !/^[a-z0-9-]{1,48}$/.test(al.id) || ids[al.id]) return '告警 ID 无效或重复';
        ids[al.id] = true;
        if (!inEnum(al.kind, ['cpu-budget', 'memory-budget', 'thread-budget', 'sampling-degraded'])) return '告警类型无效';
        if (!inEnum(al.metric, ['cpuPct', 'rssMB', 'threads', 'sampleQuality'])) return '告警指标无效';
        if (al.severity !== 'warning' || al.deduped !== true) return '告警级别/降噪标记无效';
        if (!fin(al.threshold, 0, 1e6)) return '告警阈值无效';
        if (al.threshold !== budgets[al.metric] && !(al.metric === 'sampleQuality' && al.threshold === 0)) return '告警阈值与预算不一致';
        if (!intv(al.exceedSampleCount, 1, 10000000)) return '告警计数无效';
        if (!iso(al.firstAt) || !iso(al.lastAt)) return '告警时间无效';
        if (typeof al.message !== 'string' || al.message.length > 260) return '告警文本无效';
        if (al.metric === 'sampleQuality') {
          missing += al.exceedSampleCount;
          if (al.peak !== null) return '缺测告警峰值必须为 null';
        } else {
          exceed += al.exceedSampleCount;
          if (al.peak !== null && !fin(al.peak, 0, 1e9)) return '告警峰值无效';
        }
      }
      if (!exact(stats, W13_ALERT_STATS_KEYS)) return '告警统计字段不符合白名单';
      if (!intv(stats.rawExceedances, 0, 10000000) || !intv(stats.rawMissingSamples, 0, 10000000) ||
          !intv(stats.rawEvents, 0, 10000000) || !intv(stats.emittedAlerts, 0, 1000) || !intv(stats.suppressed, 0, 10000000)) return '告警统计计数无效';
      if (typeof stats.policy !== 'string' || stats.policy.length > 240) return '告警策略文本无效';
      if (stats.rawExceedances !== exceed || stats.rawMissingSamples !== missing) return '告警统计与告警明细不一致';
      if (stats.rawEvents !== stats.rawExceedances + stats.rawMissingSamples) return '告警原始事件数不一致';
      if (stats.emittedAlerts !== alerts.length) return '告警输出数不一致';
      if (stats.suppressed !== Math.max(0, stats.rawEvents - alerts.length)) return '告警抑制数不一致';
      return null;
    }
    function verifyPostRun(pr) {
      if (!exact(pr, W13_POST_RESOURCE_KEYS)) return '任务后 rusage 字段不符合白名单';
      var texts = ['basis', 'cpuBasis', 'memoryBasis', 'note'];
      for (var i = 0; i < texts.length; i += 1) if (pr[texts[i]] !== null && (typeof pr[texts[i]] !== 'string' || pr[texts[i]].length > 240)) return '任务后 rusage 文本无效';
      if (typeof pr.cpuAvailable !== 'boolean' || typeof pr.memoryAvailable !== 'boolean') return '任务后 rusage 可用标记无效';
      if (pr.durationMs !== null && !fin(pr.durationMs, 0, 1e12)) return '任务后耗时无效';
      if (pr.cpuAvgPct !== null && !fin(pr.cpuAvgPct, 0, 1e6)) return '任务后 CPU 均值无效';
      if (pr.cpuTimeMs !== null && !fin(pr.cpuTimeMs, 0, 1e9)) return '任务后 CPU 时间无效';
      if (pr.logicalCpus !== null && !intv(pr.logicalCpus, 0, 1024)) return '任务后逻辑核数无效';
      if (pr.memoryPeakMB !== null && !fin(pr.memoryPeakMB, 0, 1e9)) return '任务后内存峰值无效';
      var keys2 = ['measurementTiming', 'rssUnit', 'resourceScope', 'resourceMethod'];
      for (var j = 0; j < keys2.length; j += 1) if (pr[keys2[j]] !== null && (typeof pr[keys2[j]] !== 'string' || pr[keys2[j]].length > 120)) return '任务后 rusage 口径字段无效';
      return null;
    }
    function verifyTask(t) {
      if (!exact(t, W13_TASK_KEYS)) return '快照任务字段不符合白名单';
      if (typeof t.taskId !== 'string' || !W13_TASK_ID_RE.test(t.taskId)) return '快照任务 ID 无效';
      if (!inEnum(t.action, W13_ACTIONS_JS)) return '任务动作无效';
      if (t.line !== null && !inEnum(t.line, W13_LINES_JS)) return '任务线别无效';
      if (!inEnum(t.project, W13_PROJECTS_JS)) return '任务工程归因无效';
      if (!Array.isArray(t.projects) || t.projects.length < 1 || t.projects.length > 8 || t.projects.some(function (p) { return !inEnum(p, W13_PROJECTS_JS); })) return '任务工程列表无效';
      if (typeof t.label !== 'string' || t.label.length > 100) return '任务标签无效';
      if (!inEnum(t.state, W13_STATES_JS) || !inEnum(t.outcome, W13_OUTCOMES_JS)) return '任务状态/结果无效';
      if (!iso(t.startedAt) || !iso(t.updatedAt)) return '任务时间无效';
      if (t.finishedAt !== null && !iso(t.finishedAt)) return '任务结束时间无效';
      if (t.durationMs !== null && !fin(t.durationMs, 0, 1e12)) return '任务耗时无效';
      if (t.stopReason !== null && !inEnum(t.stopReason, W13_STOP_REASONS_JS)) return '任务停止原因无效';
      if (!exact(t.source, W13_SOURCE_KEYS)) return '采样源字段不符合白名单';
      var src = t.source;
      if (typeof src.provider !== 'string' || src.provider.length > 60 || typeof src.platform !== 'string' || src.platform.length > 32 ||
          typeof src.method !== 'string' || src.method.length > 140 || src.scope !== 'task-owned-process-tree' ||
          src.cpuBasis !== 'logical-cpu-capacity-share' || src.rssUnit !== 'MB' || src.clock !== 'monotonic(hrtime.bigint)+wall(Date.now)') return '采样源口径无效';
      if (!intv(src.logicalCpus, 1, 1024)) return '采样源逻辑核数无效';
      if (!intv(src.plannedIntervalMs, 100, 5000)) return '采样源计划间隔无效';
      if (typeof src.diskCapability !== 'boolean') return '采样源磁盘能力标记无效';
      if (!exact(t.limits, W13_LIMITS_KEYS) || !intv(t.limits.maxSamplesPerTask, 4, 2000) || t.limits.maxAlertsPerTask !== 8 || t.limits.maxRootsPerTask !== 16) return '任务上限字段无效';
      if (!exact(t.budgets, W13_BUDGET_KEYS) || !fin(t.budgets.cpuPct, 0, 100) || !fin(t.budgets.rssMB, 0, 1e6) || !intv(t.budgets.threads, 0, 100000)) return '任务预算字段无效';
      if (!Array.isArray(t.samples) || t.samples.length > t.limits.maxSamplesPerTask) return '快照样本数量/格式无效';
      for (var i = 0; i < t.samples.length; i += 1) {
        var err = verifySample(t.samples[i]);
        if (err) return err;
      }
      if (!intv(t.sampleCountObserved, 0, 10000000) || !intv(t.sampleCountStored, 0, 10000000)) return '样本计数字段无效';
      if (t.sampleCountStored !== t.samples.length || t.sampleCountObserved < t.sampleCountStored) return '样本存储计数不一致';
      if (!intv(t.missingSampleCount, 0, 10000000) || !intv(t.partialSampleCount, 0, 10000000) || !intv(t.validSampleCount, 0, 10000000)) return '样本质量计数无效';
      if (typeof t.samplesTruncated !== 'boolean' || t.samplesTruncated !== (t.sampleCountObserved > t.sampleCountStored)) return '样本截断标记不一致';
      var peakErr = verifyPeaks(t.peaks); if (peakErr) return peakErr;
      var aggErr = verifyAggregates(t.aggregates); if (aggErr) return aggErr;
      if (t.missingSampleCount !== t.aggregates.missingSampleCount || t.validSampleCount !== t.aggregates.validSampleCount || t.partialSampleCount !== t.aggregates.partialSampleCount) return '任务与聚合质量计数不一致';
      if (t.aggregates.observedSampleCount !== t.sampleCountObserved || t.aggregates.storedSampleCount !== t.sampleCountStored || t.aggregates.samplesTruncated !== t.samplesTruncated) return '任务与聚合样本计数不一致';
      var growthErr = verifyGrowth(t.growth); if (growthErr) return growthErr;
      var alertErr = verifyAlertsAndStats(t.alerts, t.alertStats, t.budgets); if (alertErr) return alertErr;
      if (!exact(t.integrity, W13_INTEGRITY_KEYS)) return '完整性字段不符合白名单';
      for (var k = 0; k < W13_INTEGRITY_KEYS.length; k += 1) if (!intv(t.integrity[W13_INTEGRITY_KEYS[k]], 0, 10000000)) return '完整性计数无效';
      var postErr = verifyPostRun(t.postRunResource); if (postErr) return postErr;
      if (!Array.isArray(t.limitations) || t.limitations.length > 16 || t.limitations.some(function (x) { return typeof x !== 'string' || x.length > 320; })) return '任务限制说明无效';
      if (t.finishedAt === null && t.state !== 'running' && t.state !== 'queued') return '未结束状态时间无效';
      if (t.finishedAt !== null && t.durationMs === null) return '已结束任务缺少耗时';
      return null;
    }
    function verifyConcurrency(c) {
      if (!exact(c, W13_CONCURRENCY_KEYS)) return '快照并发分析字段无效';
      if (!intv(c.observedTasks, 0, 1000) || !intv(c.overlappingPairs, 0, 100000) || !intv(c.suspectedPairs, 0, 100000)) return '并发计数无效';
      if (typeof c.note !== 'string' || c.note.length > 300 || typeof c.pairsTruncated !== 'boolean') return '并发说明无效';
      if (!Array.isArray(c.pairs) || c.pairs.length > 12) return '并发对列表无效';
      for (var i = 0; i < c.pairs.length; i += 1) {
        var pair = c.pairs[i];
        if (!exact(pair, W13_PAIR_KEYS)) return '并发对字段不符合白名单';
        if (!Array.isArray(pair.taskIds) || pair.taskIds.length !== 2 || pair.taskIds.some(function (id) { return typeof id !== 'string' || !W13_TASK_ID_RE.test(id); })) return '并发对任务 ID 无效';
        if (!Array.isArray(pair.actions) || pair.actions.length !== 2 || pair.actions.some(function (a) { return !inEnum(a, W13_ACTIONS_JS); })) return '并发对动作无效';
        if (!Array.isArray(pair.projects) || pair.projects.length !== 2 || pair.projects.some(function (p) { return !inEnum(p, W13_PROJECTS_JS); })) return '并发对工程无效';
        if (!fin(pair.overlapMs, 0, 1e12)) return '并发重叠时长无效';
        if (pair.combinedPeakCpuPct !== null && !fin(pair.combinedPeakCpuPct, 0, 1000)) return '并发 CPU 上界无效';
        if (pair.combinedPeakRssMB !== null && !fin(pair.combinedPeakRssMB, 0, 1e9)) return '并发 RSS 上界无效';
        if (pair.combinedPeakIsUpperBound !== true || typeof pair.suspected !== 'boolean' || typeof pair.note !== 'string' || pair.note.length > 300) return '并发对标记/说明无效';
      }
      return null;
    }

    try {
      if (!plain(raw)) return fail('快照不是 JSON 对象');
      if (!exact(raw, W13_TOP_KEYS)) return fail('快照顶层字段不符合格式白名单');
      if (raw.format !== 'u-aetheria-w13-monitor-snapshot' || raw.formatVersion !== '1.0' || raw.kind !== 'w13-task-monitor-snapshot' ||
          raw.syntheticDemo !== false || raw.source !== 'w12-w13-realtime-sampler' ||
          typeof raw.scope !== 'string' || raw.scope.indexOf('W13 实时性能监控单任务脱敏快照') !== 0 || raw.scope.length > 160 ||
          !iso(raw.generatedAt) || typeof raw.snapshotFingerprint !== 'string' || !/^[0-9a-f]{64}$/.test(raw.snapshotFingerprint)) return fail('快照格式、版本、来源或指纹格式无效');
      if (!Array.isArray(raw.limitations) || raw.limitations.length > 16 || raw.limitations.some(function (x) { return typeof x !== 'string' || x.length > 320; })) return fail('快照限制说明无效');
      var taskErr = verifyTask(raw.task);
      if (taskErr) return fail('快照任务记录不合格：' + taskErr);
      var concErr = verifyConcurrency(raw.concurrency);
      if (concErr) return fail(concErr);
      if (!window.W11Core || typeof window.W11Core.w11HashCanonical !== 'function') return fail('离线校验器未加载（W11Core 不可用）');
      var base = {};
      Object.keys(raw).forEach(function (k) { if (k !== 'snapshotFingerprint') base[k] = raw[k]; });
      var expected = window.W11Core.w11HashCanonical(base);
      if (expected !== raw.snapshotFingerprint) return fail('快照指纹不匹配（内容被篡改或损坏）');
      return { ok: true, snapshot: raw };
    } catch (error) {
      return fail('快照结构校验异常（拒绝载入）');
    }
  }

  function handleOfflineInput() {
    if (!els.offlineInput) return;
    var file = els.offlineInput.files && els.offlineInput.files[0];
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) {
      state.offlineSnapshot = null; state.offlineVerified = false;
      clearChildren(els.offlineResult); els.offlineResult.appendChild(el('p', 'w12-empty', '快照校验失败：文件超过 2 MiB 上限（拒绝载入）'));
      if (els.offlineMeta) els.offlineMeta.textContent = '拒绝：文件超过有界上限';
      els.offlineInput.value = '';
      return;
    }
    file.text().then(function (text) {
      var raw;
      try { raw = JSON.parse(text); } catch (error) {
        state.offlineSnapshot = null; state.offlineVerified = false;
        clearChildren(els.offlineResult); els.offlineResult.appendChild(el('p', 'w12-empty', '快照校验失败：不是有效 JSON（拒绝载入，未改动实时任务/演示）'));
        if (els.offlineMeta) els.offlineMeta.textContent = '校验失败：JSON 无效';
        return;
      }
      var checked;
      try {
        checked = verifyW13SnapshotOffline(raw);
      } catch (error) {
        checked = { ok: false, error: '快照结构校验异常（拒绝载入）' };
      }
      if (!checked || checked.ok !== true) {
        var verifyError = checked && checked.error ? checked.error : '快照结构校验失败';
        state.offlineSnapshot = null; state.offlineVerified = false;
        clearChildren(els.offlineResult); els.offlineResult.appendChild(el('p', 'w12-empty', '快照校验失败：' + verifyError + '（拒绝载入，未改动实时任务/演示）'));
        if (els.offlineMeta) els.offlineMeta.textContent = '校验失败：' + verifyError;
        return;
      }
      state.offlineSnapshot = checked.snapshot; state.offlineVerified = true;
      if (els.offlineMeta) els.offlineMeta.textContent = '离线快照校验通过（只读；不连接服务、不写入任务）';
      try {
        renderOfflineW13Snapshot(checked.snapshot);
      } catch (error) {
        state.offlineSnapshot = null; state.offlineVerified = false;
        clearChildren(els.offlineResult);
        els.offlineResult.appendChild(el('p', 'w12-empty', '快照校验失败：渲染异常（已拒绝载入，未改动实时任务/演示）'));
        if (els.offlineMeta) els.offlineMeta.textContent = '校验失败：渲染异常';
      }
    }).catch(function () {
      clearChildren(els.offlineResult); els.offlineResult.appendChild(el('p', 'w12-empty', '快照读取失败（仅本地内存读取）'));
    }).finally(function () { if (els.offlineInput) els.offlineInput.value = ''; });
  }

  function renderOfflineW13Snapshot(snapshot) {
    if (!els.offlineResult) return;
    clearChildren(els.offlineResult);
    var t = snapshot.task;
    var card = el('div', 'w12-offline-card w13-offline-card');
    card.appendChild(el('p', 'w12-task-title', 'W13 离线快照（只读）· 指纹 ' + snapshot.snapshotFingerprint));
    card.appendChild(el('p', '', '生成 ' + snapshot.generatedAt + ' · 来源 ' + snapshot.source + ' · 限制 ' + snapshot.limitations.length + ' 项'));
    card.appendChild(el('p', '', '任务 ' + t.taskId + ' · ' + t.label + ' · ' + actionLabel(t.action) + ' · 工程 ' + t.project + '（' + t.projects.join(', ') + '） · ' + stateLabel(t.state) + '/' + outcomeLabel(t.outcome)));
    card.appendChild(el('p', '', '采样源 ' + t.source.provider + ' / ' + t.source.platform + ' · ' + t.source.method + ' · 时钟 ' + t.source.clock + ' · 计划间隔 ' + t.source.plannedIntervalMs + ' ms · 实际 ' + (t.aggregates.actualIntervalMeanMs === null ? '—' : fmtNum(t.aggregates.actualIntervalMeanMs, 1) + ' ms') + ' · 覆盖 ' + fmtMs(t.aggregates.coverageMs)));
    card.appendChild(el('p', '', '峰值：CPU ' + (t.peaks.cpuPct === null ? '缺测' : fmtNum(t.peaks.cpuPct, 2) + '%') + ' · RSS ' + (t.peaks.rssMB === null ? '缺测' : fmtNum(t.peaks.rssMB, 2) + ' MB') + ' · 线程 ' + (t.peaks.threads === null ? '缺测' : t.peaks.threads) + ' · 进程 ' + (t.peaks.processCount === null ? '缺测' : t.peaks.processCount) + ' · 磁盘 ' + (t.peaks.diskAvailable ? ('读 ' + fmtNum(t.peaks.diskReadBytes, 0) + ' / 写 ' + fmtNum(t.peaks.diskWriteBytes, 0) + ' bytes') : '缺测（不补零）')));
    card.appendChild(el('p', '', '样本：观测 ' + t.sampleCountObserved + ' / 存储 ' + t.sampleCountStored + '（截断=' + (t.samplesTruncated ? '是' : '否') + '） · 有效 ' + t.validSampleCount + ' · 部分 ' + t.partialSampleCount + ' · 缺测 ' + t.missingSampleCount + ' · 告警聚合 ' + t.alertStats.emittedAlerts + '（原始 ' + t.alertStats.rawEvents + '，抑制 ' + t.alertStats.suppressed + '）'));
    card.appendChild(el('p', '', '疑似持续增长：' + (t.growth.suspected ? '疑似持续增长' : '未判定') + ' · ' + t.growth.basis + '（不能断言内存泄漏）'));
    card.appendChild(el('p', '', '与 W12 任务后 rusage 区分：' + (t.postRunResource.measurementTiming || '—') + ' · CPU 可用=' + t.postRunResource.cpuAvailable + ' · 内存可用=' + t.postRunResource.memoryAvailable + '；实时采样与任务后汇总不互相替代。'));
    card.appendChild(el('p', 'w13-small-note', '并发观察：' + (snapshot.concurrency.pairs.length ? snapshot.concurrency.pairs.length + ' 对重叠（详见快照）' : '无重叠对') + '；' + snapshot.concurrency.note));
    appendConcurrencyPairs(card, snapshot.concurrency);
    card.appendChild(el('p', 'w13-small-note', '只读快照时间序列（横轴与游标按实际 monoMs 定位；缺测断开不补零；不连接服务）'));
    var offlineChart = el('div', 'w13-chart w13-offline-chart');
    card.appendChild(offlineChart);
    renderChartInto(offlineChart, t, { replay: null });
    card.appendChild(el('div', 'w13-table-wrap w13-offline-table', ''));
    var tableWrap = card.lastChild;
    tableWrap.appendChild(buildSampleTable(t));
    card.appendChild(el('p', 'w12-task-meta', '离线查看不会连接服务、不会修改任务列表、不会授予合并/发布权限；只读校验通过不代表合并建议。'));
    els.offlineResult.appendChild(card);
  }

  function init() {
    if (state.initialized) return;
    initElements();
    bindEvents();
    state.initialized = true;
    renderOfflineDetailBase();
    setDisabled(els.compareBtn, true); setDisabled(els.exportJsonBtn, true); setDisabled(els.exportMdBtn, true);
    if (state.lastPayload) sync(state.lastPayload);
    else if (!isLoopbackHttp) sync({ connected: false, demoMode: false, sessionInvalid: false, isLoopbackHttp: false, state: null });
  }

  window.W13Console = {
    sync: function (payload) {
      if (!state.initialized) { state.lastPayload = payload || null; return; }
      sync(payload);
    },
    refresh: function () { if (state.initialized && state.mode === 'live') { state.lastStateFetchAt = 0; refreshW13(); } },
    verifySnapshot: function (raw) { return verifyW13SnapshotOffline(raw); }
  };

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
