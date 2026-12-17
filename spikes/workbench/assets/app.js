(function () {
  'use strict';

  var core = window.WorkbenchCore;
  var w11 = window.W11Core;
  var SVG_NS = 'http://www.w3.org/2000/svg';

  var TASK_STATUS_LABELS = {
    queued: '排队中',
    running: '运行中',
    passed: '通过',
    failed: '失败',
    blocked: '阻塞'
  };

  var TEST_STATUS_LABELS = {
    passed: '通过',
    failed: '失败',
    running: '运行中',
    skipped: '跳过'
  };

  var LOG_LEVEL_LABELS = {
    error: '错误',
    warn: '警告',
    info: '信息',
    debug: '调试'
  };

  var SOURCE_LABELS = {
    synthetic: '合成样例',
    'redacted-local': '本地脱敏回执'
  };

  var DIAGNOSIS_SOURCE_LABELS = {
    chart: '图表采样点',
    'sample-table': '采样数据表',
    'sample-window': '窗口采样表',
    'sample-select': '采样点下拉',
    'peak-cpu': 'CPU 峰值',
    'peak-memory': '内存峰值',
    log: '日志反查',
    failure: '失败定位',
    full: '全时段'
  };

  var DIAGNOSIS_SCOPE_LABELS = {
    filtered: '筛选范围',
    task: '当前任务',
    global: '全部日志'
  };

  var COMPARE_CATEGORY_LABELS = {
    new_failed: '新增失败',
    persistent_failed: '持续失败',
    recovered: '恢复',
    slower: '明显变慢',
    unchanged: '无显著变化',
    added: '新增',
    missing: '缺失',
    non_comparable: '不可比较'
  };

  var COMPARE_CATEGORY_ORDER = [
    'new_failed', 'slower', 'persistent_failed', 'recovered',
    'non_comparable', 'added', 'missing', 'unchanged'
  ];

  var FALLBACK_COMPARE_RULES = {
    durationSlowerPct: 20,
    durationSlowerAbsMs: 50,
    cpuAvgDeltaPp: 8,
    cpuPeakDeltaPp: 10,
    memoryPeakPct: 15
  };

  var CHART_GEOMETRY = {
    width: 440,
    height: 180,
    left: 78,
    right: 14,
    top: 14,
    bottom: 28
  };

  function createDefaultDiagnosis() {
    return {
      active: false,
      mode: 'window',
      anchorAt: null,
      anchorSource: null,
      anchorLogId: null,
      anchorFailureId: null,
      anchorTaskId: null,
      windowMinutes: core ? core.DEFAULT_DIAGNOSIS_WINDOW : 5,
      logScope: 'filtered',
      logLevel: 'all',
      query: ''
    };
  }

  function createDefaultDebugState() {
    return {
      filters: { category: 'all', line: 'all', taskId: null },
      selectedEventAlias: null,
      reportScope: 'single',
      model: null,
      detail: null,
      report: null,
      reportMarkdown: '',
      reportJson: '',
      reportRevision: 0,
      stale: false
    };
  }

  function createDefaultW07State() {
    return {
      receipts: [],
      importSeq: 0,
      selectedRunId: null,
      filter: { line: 'all', status: 'all', query: '' },
      baselineId: null,
      candidateId: null,
      comparison: null,
      notice: null
    };
  }

  function createDefaultW08State() {
    return {
      archive: null,
      receipts: Object.create(null),
      baselineKey: null,
      cutoffKey: null,
      targetInput: '',
      filter: { line: 'all', category: 'all', priority: 'all', query: '' },
      lastReport: null,
      lastArchive: null,
      evidenceDetail: null,
      notice: null,
      importSeq: 0
    };
  }

  function createDefaultW09State() {
    return {
      state: null,
      day: null,
      filter: { line: 'all', status: 'all', type: 'all', query: '' },
      selectedAlertId: null,
      lastReport: null,
      importSeq: 0
    };
  }

  function createDefaultW10State() {
    return {
      mode: 'precheck',
      policyChoice: 'default',
      customPolicy: null,
      targetInput: '',
      inputs: { localSummary: null, w09Input: null, w09Day: null, waivers: null, previousReport: null },
      normalizedBase: null,
      nowFixed: null,
      sample: false,
      lastReport: null,
      selectedFindingId: null,
      filter: { line: 'all', severity: 'all', category: 'all', query: '' },
      importSeq: 0,
      previousImportSeq: 0
    };
  }

  function createDefaultW11State() {
    return {
      current: null,
      previous: null,
      comparison: null,
      selectedTaskId: null,
      filter: { status: 'all', query: '' },
      demo: false,
      lastReadback: null,
      importSeq: 0
    };
  }

  var state = {
    data: null,
    filters: core ? core.defaultFilters() : { line: 'all', status: 'all', query: '' },
    selectedTaskId: null,
    focusedLogId: null,
    logScope: 'task',
    diagnosis: createDefaultDiagnosis(),
    importSeq: 0,
    view: 'workbench',
    viewer: { kind: 'embedded', label: '内置合成样例' },
    debug: createDefaultDebugState(),
    w07: createDefaultW07State(),
    w08: createDefaultW08State(),
    w09: createDefaultW09State(),
    w10: createDefaultW10State(),
    w11: createDefaultW11State(),
    compare: {
      runs: [],
      baselineId: null,
      candidateId: null,
      filters: { category: 'all', line: 'all', query: '' },
      rules: defaultCompareRules(),
      result: null,
      notice: null,
      importSeq: 0
    }
  };

  var dom = {};
  var lineButtons = [];
  var lineCountSpans = {};
  var scopeButtons = [];
  var diagScopeButtons = [];
  var compareRuleInputs = [];
  var taskNodeById = new Map();
  var logNodeById = new Map();

  function defaultCompareRules() {
    if (core && typeof core.normalizeCompareRules === 'function') {
      return core.normalizeCompareRules(core.DEFAULT_COMPARE_RULES);
    }
    return Object.assign({}, FALLBACK_COMPARE_RULES);
  }

  function defaultCompareFilters() {
    if (core && typeof core.defaultCompareFilters === 'function') {
      return core.defaultCompareFilters();
    }
    return { category: 'all', line: 'all', query: '' };
  }

  function h(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function svgEl(tag, attrs, text) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        node.setAttribute(key, String(attrs[key]));
      });
    }
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function isWCollectionMeta(meta) {
    return !!(meta && meta.collection && meta.collection.line === 'W');
  }

  function isWMonitorMeta(meta) {
    return !!(meta && meta.monitor && meta.monitor.line === 'W');
  }

  function isWAnyMeta(meta) {
    return isWCollectionMeta(meta) || isWMonitorMeta(meta);
  }

  function usesMsTime() {
    return !!(state.data && isWAnyMeta(state.data.meta));
  }

  function sampleSpanMs(samples) {
    if (!Array.isArray(samples) || samples.length < 2) return 0;
    var first = core.parseTimeMs(samples[0].at);
    var last = core.parseTimeMs(samples[samples.length - 1].at);
    if (!Number.isFinite(first) || !Number.isFinite(last)) return 0;
    return Math.max(0, last - first);
  }

  function formatFullClock(iso, timeZone, withMs) {
    var base = core.formatTimeSeconds(iso, timeZone);
    if (!withMs) return base;
    var ms = new Date(iso).getUTCMilliseconds();
    return base + '.' + String(Number.isFinite(ms) ? ms : 0).padStart(3, '0');
  }

  function formatFullTimestamp(iso, timeZone, withMs) {
    var base = core.formatDateTimeSeconds(iso, timeZone);
    if (!withMs) return base;
    var ms = new Date(iso).getUTCMilliseconds();
    return base + '.' + String(Number.isFinite(ms) ? ms : 0).padStart(3, '0');
  }

  function formatShortSpan(spanMs) {
    if (typeof spanMs !== 'number' || !Number.isFinite(spanMs) || spanMs < 0) return '—';
    if (spanMs < 1000) return core.formatNumber(spanMs, 0) + ' 毫秒';
    if (spanMs < 60000) return core.formatNumber(spanMs / 1000, 1) + ' 秒';
    return core.formatNumber(spanMs / 60000, 1) + ' 分钟';
  }

  function cacheDom() {
    var ids = [
      'sourcePill', 'sourceText', 'importBtn', 'fileInput', 'restoreSampleBtn',
      'datasetMeta', 'alertBanner', 'alertTitle', 'alertList', 'alertDismiss',
      'kpiTotal', 'kpiTotalNote', 'kpiFail', 'kpiFailNote', 'kpiFlow', 'kpiFlowNote',
      'kpiPass', 'kpiPassNote', 'resourceWindow', 'resourceCharts', 'resourceTableWrap',
      'peakCpuBtn', 'peakMemoryBtn', 'diagnoseFullEntryBtn', 'diagnosisSampleSelect', 'diagnosisHint',
      'filterSummary', 'lineTabs', 'statusFilter', 'searchInput', 'resetFilters',
      'diagnosisPanel', 'diagnosisAnchorRow', 'diagnosisWindow', 'diagnosisScopeTabs',
      'diagnosisLevel', 'diagnosisQuery', 'diagnosisClearBtn', 'diagnosisFullBtn',
      'diagnosisCloseBtn', 'diagnosisSamplesMeta', 'diagnosisSamplesSummary',
      'diagnosisSamplesList', 'diagnosisLogsMeta', 'diagnosisLogList',
      'taskCount', 'taskList', 'detailIdBadge', 'taskDetail', 'clearLocateBtn',
      'scopeTaskCount', 'scopeAllCount', 'scopeGlobalCount', 'logMeta', 'locatorBanner', 'locatorText',
      'logList', 'datasetNote', 'footerMeta', 'toastRegion',
      'workbenchMain', 'compareBanner', 'compareBannerRestoreBtn', 'compareOpenBtn',
      'compareBannerSummary', 'comparePanel', 'compareImportBtn', 'compareFileInput',
      'compareRestoreBtn', 'compareClearBtn', 'compareBackBtn', 'compareViewerContext',
      'compareNotice', 'compareNoticeTitle', 'compareNoticeList', 'compareNoticeDismiss',
      'compareBaseline', 'compareSwapBtn', 'compareCandidate', 'compareOrientation',
      'compareEmpty', 'compareContent', 'compareConclusion', 'compareResultScope', 'compareResourceCards',
      'compareRunList', 'compareTrendCharts', 'compareTrendTableWrap', 'compareRulesResetBtn',
      'ruleDurationPct', 'ruleDurationAbs', 'ruleCpuAvg', 'ruleCpuPeak', 'ruleMemoryPct',
      'compareRuleError', 'compareResultSummary', 'compareCategory', 'compareLine',
      'compareQuery', 'compareResetFilters', 'compareResultList', 'w04Badge', 'compareLineWOption'
      ,'debugOpenTopBtn', 'w06Entry', 'debugOpenBtn', 'debugPanel', 'debugBackBtn', 'debugScopeSummary',
      'debugLimits', 'debugLimitsList', 'debugCategory', 'debugLine', 'debugTask', 'debugResetFilters',
      'debugEmpty', 'debugEmptyTitle', 'debugEmptyCopy', 'debugEmptyResetBtn', 'debugEventSummary',
      'debugEventList', 'debugDetailEmpty', 'debugDetail', 'debugDetailAlias', 'debugEventDetail',
      'debugTestFailure', 'debugAssociatedLog', 'debugAdjacentLogs', 'debugSamplesWrap', 'debugGapInfo',
      'debugLinkW02Btn', 'debugLinkNote', 'debugReportScope', 'debugReportScopeInfo', 'debugReportStatus',
      'debugDownloadMdBtn', 'debugDownloadJsonBtn', 'debugConclusionList', 'debugSuggestionList',
      'debugConfidence', 'debugReportPreview', 'debugReportJsonPreview'
      ,'w07OpenTopBtn', 'w07Entry', 'w07EntrySummary', 'w07OpenBtn', 'w07Panel', 'w07BackBtn',
      'w07ScopeSummary', 'w07ImportBtn', 'w07FileInput', 'w07SampleBtn', 'w07ClearBtn',
      'w07Alert', 'w07AlertText', 'w07AlertDismiss', 'w07Status', 'w07CoverageChip',
      'w07SummaryGrid', 'w07CoverageGrid', 'w07AnomalyList', 'w07FilterResultMeta',
      'w07RunSelect', 'w07LineFilter', 'w07StatusFilter', 'w07QueryInput', 'w07ResetFilters',
      'w07FilterEmpty', 'w07FilterEmptyReset', 'w07ObservationList', 'w07TaskLogList',
      'w07OpenWorkbenchBtn', 'w07OpenW02Btn', 'w07OpenW03Btn', 'w07OpenW06Btn',
      'w07CompareChip', 'w07BaselineSelect', 'w07CandidateSelect', 'w07CompareCompatibility',
      'w07CompareSummary', 'w07LineTrends', 'w07TestTrendWrap', 'w07TestTrendTable',
      'w07Conclusions', 'w07CompareSection', 'w07DownloadMdBtn', 'w07DownloadJsonBtn',
      'w07DownloadNote'
      ,'w08OpenTopBtn', 'w08Entry', 'w08EntrySummary', 'w08OpenBtn', 'w08Panel', 'w08BackBtn',
      'w08ScopeSummary', 'w08ImportArchiveBtn', 'w08ArchiveFileInput', 'w08ImportReceiptsBtn',
      'w08ReceiptsFileInput', 'w08SampleBtn', 'w08ClearBtn', 'w08Alert', 'w08AlertText',
      'w08AlertDismiss', 'w08Status', 'w08RoundsMeta', 'w08BaselineSelect', 'w08CutoffSelect',
      'w08RoundList', 'w08FindingsChip', 'w08SummaryStrip', 'w08DemoBanner', 'w08LineFilter',
      'w08CategoryFilter', 'w08PriorityFilter', 'w08QueryInput', 'w08ResetFilters',
      'w08RulesNote', 'w08FindingList', 'w08EvidenceDetail', 'w08ChecklistCount', 'w08ChecklistList',
      'w08TrendMeta', 'w08TrendTable', 'w08ProjectSection', 'w08ProjectChip', 'w08SummaryImportBtn',
      'w08SummaryFileInput', 'w08SummaryClearBtn', 'w08TargetShaInput', 'w08ProjectResult',
      'w08BoundaryChip', 'w08ExportArchiveBtn', 'w08ExportMdBtn', 'w08ExportJsonBtn',
      'w08DownloadNote',
      'w09OpenTopBtn', 'w09Entry', 'w09EntrySummary', 'w09OpenBtn', 'w09Panel', 'w09BackBtn',
      'w09ScopeSummary', 'w09ImportBtn', 'w09FileInput', 'w09SampleBtn', 'w09ClearBtn',
      'w09Alert', 'w09AlertText', 'w09AlertDismiss', 'w09Status', 'w09SourceChip',
      'w09DaySelect', 'w09BaselineChip', 'w09HealthChip', 'w09DayMeta', 'w09DemoBanner',
      'w09SummaryStrip', 'w09ProjectIsolationNote', 'w09AlertsChip', 'w09RulesNote',
      'w09LineFilter', 'w09StatusFilter', 'w09TypeFilter', 'w09QueryInput', 'w09ResetFilters',
      'w09FilterMeta', 'w09AlertList', 'w09AlertDetail', 'w09GapsChip', 'w09GapSummary',
      'w09KnownGapList', 'w09RunsChip', 'w09RunTable', 'w09ExportMdBtn', 'w09ExportJsonBtn',
      'w09ExportStateBtn', 'w09DownloadNote', 'w09BoundaryChip',
      'w10OpenTopBtn', 'w10Entry', 'w10EntrySummary', 'w10OpenBtn', 'w10Panel', 'w10BackBtn',
      'w10ScopeSummary', 'w10ImportBtn', 'w10FileInput', 'w10PreviousBtn', 'w10PreviousInput',
      'w10SampleBtn', 'w10EvaluateBtn', 'w10ClearBtn', 'w10Alert', 'w10AlertText', 'w10AlertDismiss',
      'w10Status', 'w10ModeChip', 'w10ModeSelect', 'w10PolicySelect', 'w10TargetInput',
      'w10DecisionChip', 'w10ScoreChip', 'w10SourceChip', 'w10TargetChip', 'w10Meta', 'w10DemoBanner',
      'w10AdviceNote', 'w10SummaryStrip', 'w10RiskSummary', 'w10FindingsChip', 'w10FindingsMeta',
      'w10LineFilter', 'w10SeverityFilter', 'w10CategoryFilter', 'w10QueryInput', 'w10ResetFilters',
      'w10FilterMeta', 'w10FindingList', 'w10FindingDetail', 'w10WaiverChip', 'w10WaiverNote',
      'w10WaiverAudit', 'w10ContinuityChip', 'w10ContinuityNote', 'w10Continuity', 'w10EvidenceChip',
      'w10EvidenceList', 'w10PolicySummary', 'w10BoundaryNote', 'w10KnownGapsNote',
      'w10ExportMdBtn', 'w10ExportJsonBtn', 'w10DownloadNote',
      'w11OpenTopBtn', 'w11Entry', 'w11EntrySummary', 'w11OpenBtn', 'w11Panel', 'w11BackBtn',
      'w11ScopeSummary', 'w11ImportBtn', 'w11FileInput', 'w11SampleBtn', 'w11ClearBtn',
      'w11Alert', 'w11AlertText', 'w11AlertDismiss', 'w11Status', 'w11DemoBanner',
      'w11DecisionChip', 'w11ExitChip', 'w11ReadbackChip', 'w11SourceChip', 'w11Meta',
      'w11SummaryStrip', 'w11BoundaryNote', 'w11ProgressChip', 'w11StatusFilter',
      'w11QueryInput', 'w11ResetFilters', 'w11FilterMeta', 'w11TaskList', 'w11TaskDetail',
      'w11EventsChip', 'w11EventList', 'w11CompareChip', 'w11CompareSummary', 'w11CompareList',
      'w11ChecklistChip', 'w11ChecklistMeta', 'w11ChecklistList', 'w11ArchiveBox', 'w11InputsBox',
      'w11ExportReceiptJsonBtn', 'w11ExportReceiptMdBtn', 'w11ExportChecklistJsonBtn',
      'w11ExportChecklistMdBtn', 'w11ExportCompareJsonBtn', 'w11ExportCompareMdBtn', 'w11DownloadNote'
    ];
    ids.forEach(function (id) {
      dom[id] = document.getElementById(id);
    });
    lineButtons = Array.prototype.slice.call(dom.lineTabs.querySelectorAll('button[data-line]'));
    lineButtons.forEach(function (button) {
      var count = button.querySelector('[data-count-for]');
      if (count) lineCountSpans[button.dataset.line] = count;
    });
    scopeButtons = Array.prototype.slice.call(document.querySelectorAll('button[data-log-scope]'));
    diagScopeButtons = Array.prototype.slice.call(dom.diagnosisScopeTabs.querySelectorAll('button[data-diag-scope]'));
    compareRuleInputs = [
      { el: dom.ruleDurationPct, key: 'durationSlowerPct', min: 0, max: 1000, label: '耗时相对增幅阈值' },
      { el: dom.ruleDurationAbs, key: 'durationSlowerAbsMs', min: 0, max: 3600000, label: '耗时绝对增加阈值' },
      { el: dom.ruleCpuAvg, key: 'cpuAvgDeltaPp', min: 0, max: 100, label: 'CPU 均值上升阈值' },
      { el: dom.ruleCpuPeak, key: 'cpuPeakDeltaPp', min: 0, max: 100, label: 'CPU 峰值上升阈值' },
      { el: dom.ruleMemoryPct, key: 'memoryPeakPct', min: 0, max: 1000, label: '内存峰值上升阈值' }
    ];
  }

  function getSelectedTask() {
    if (!state.data || !state.selectedTaskId) return null;
    for (var i = 0; i < state.data.tasks.length; i += 1) {
      if (state.data.tasks[i].id === state.selectedTaskId) return state.data.tasks[i];
    }
    return null;
  }

  function logCountByTask() {
    var counts = {};
    if (!state.data) return counts;
    for (var i = 0; i < state.data.logs.length; i += 1) {
      var taskId = state.data.logs[i].taskId;
      counts[taskId] = (counts[taskId] || 0) + 1;
    }
    return counts;
  }

  function lineChip(task) {
    if (task.sourceLine !== task.line) {
      var aliasChip = h('span', 'line-chip', task.sourceLine);
      aliasChip.append(h('span', 'line-alias', '→' + task.line));
      aliasChip.title = task.sourceLine + ' 归入 ' + task.line + ' 线';
      return aliasChip;
    }
    var chip = h('span', 'line-chip', task.line);
    chip.title = '线别 ' + task.line;
    return chip;
  }

  function statusPill(status, labels) {
    var label = labels[status] || status;
    var pill = h('span', 'status-pill status-' + status);
    pill.append(h('span', 'status-dot'));
    pill.append(document.createTextNode(label));
    return pill;
  }

  function buildEmptyState(title, copy, action) {
    var wrap = h('div', 'empty-state empty-compact');
    var mark = h('p', 'empty-mark', '∅');
    mark.setAttribute('aria-hidden', 'true');
    wrap.append(mark, h('p', 'empty-title', title), h('p', 'empty-copy', copy));
    if (action) {
      var button = h('button', 'btn btn-quiet', action.label);
      button.type = 'button';
      button.dataset.action = action.action;
      wrap.append(button);
    }
    return wrap;
  }

  function emptyInline(text) {
    return h('div', 'empty-inline', text);
  }

  function setSourceMeta() {
    var meta = state.data.meta;
    var sourceLabel = SOURCE_LABELS[meta.source] || meta.source;
    dom.sourcePill.dataset.source = meta.source;
    dom.sourcePill.title = '数据来源：' + sourceLabel;
    dom.sourceText.textContent = '来源：' + sourceLabel;
    var collection = meta.collection;
    var monitor = meta.monitor;
    var isWCollection = !!(collection && collection.line === 'W');
    var isWMonitor = !!(monitor && monitor.line === 'W');
    var isW = isWCollection || isWMonitor;
    dom.datasetMeta.textContent = '快照 ' + (isW
      ? formatFullTimestamp(meta.generatedAt, meta.timezone, true)
      : core.formatDateTime(meta.generatedAt, meta.timezone)) + ' · 数据格式 v' + state.data.schemaVersion;
    dom.datasetNote.textContent = meta.title + '：' + meta.note;
    dom.footerMeta.textContent = 'W01 本地只读工作台 · 格式 v' + state.data.schemaVersion + ' · 无远端依赖';
    if (dom.w04Badge) {
      if (isWMonitor) {
        dom.w04Badge.hidden = false;
        dom.w04Badge.textContent = 'W 实时监控快照 · 非 A/R/H/iOS 真实运行';
        dom.w04Badge.dataset.target = monitor.target;
        dom.w04Badge.dataset.kind = 'w05-monitor';
        dom.w04Badge.title = 'W05 实时监控 · 目标 ' + monitor.target +
          ' · 采集范围 ' + monitor.scope +
          ' · CPU 基准 ' + monitor.cpuBasis +
          ' · RSS 单位 ' + monitor.rssUnit +
          ' · 逻辑核 ' + monitor.logicalCpus +
          ' · 采样 ' + monitor.intervalMs + 'ms' +
          ' · 阈值 CPU≥' + monitor.thresholds.cpuPct + '% / RSS≥' + monitor.thresholds.memoryMB + 'MB' +
          ' · 快照 ' + monitor.snapshotSampleCount + '/' + monitor.sampleCount + ' 点' +
          (monitor.downsampled ? '（下采样，保留首尾/峰值）' : '') +
          ' · 状态 ' + monitor.status + (monitor.pauseCount > 0 ? ' · 暂停 ' + monitor.pauseCount + ' 次' : '');
      } else if (isWCollection) {
        var isSyntheticW = meta.source === 'synthetic';
        dom.w04Badge.hidden = false;
        dom.w04Badge.textContent = isSyntheticW
          ? 'W 受控合成夹具 · 非真实项目运行'
          : 'W 工作台自检 · 非 A/R/H/iOS 真实运行';
        dom.w04Badge.dataset.target = collection.target;
        dom.w04Badge.dataset.kind = isSyntheticW ? 'synthetic-fixture' : 'w-selftest';
        dom.w04Badge.title = 'W04 本地实测 · 目标 ' + collection.target +
          ' · 采集范围 ' + collection.scope +
          ' · CPU 基准 ' + collection.cpuBasis +
          ' · RSS 单位 ' + collection.rssUnit +
          ' · 逻辑核 ' + collection.logicalCpus +
          ' · 采样 ' + collection.sampleIntervalMs + 'ms · 超时 ' + collection.timeoutMs + 'ms';
      } else {
        dom.w04Badge.hidden = true;
        dom.w04Badge.textContent = '';
        dom.w04Badge.removeAttribute('title');
        delete dom.w04Badge.dataset.target;
        delete dom.w04Badge.dataset.kind;
      }
    }
  }

  function ensureWLineTab(show, count) {
    var existing = dom.lineTabs.querySelector('button[data-line="W"]');
    if (show && !existing) {
      var button = document.createElement('button');
      button.type = 'button';
      button.className = 'seg-btn';
      button.dataset.line = 'W';
      button.setAttribute('aria-pressed', 'false');
      button.append(document.createTextNode('W '));
      var countSpan = document.createElement('span');
      countSpan.className = 'seg-count';
      countSpan.dataset.countFor = 'W';
      countSpan.textContent = String(count);
      button.append(countSpan);
      var iosButton = dom.lineTabs.querySelector('button[data-line="iOS"]');
      if (iosButton && iosButton.nextSibling) dom.lineTabs.insertBefore(button, iosButton.nextSibling);
      else dom.lineTabs.append(button);
      lineCountSpans.W = countSpan;
      lineButtons = Array.prototype.slice.call(dom.lineTabs.querySelectorAll('button[data-line]'));
    } else if (!show && existing) {
      existing.remove();
      delete lineCountSpans.W;
      lineButtons = Array.prototype.slice.call(dom.lineTabs.querySelectorAll('button[data-line]'));
    }
    if (show && lineCountSpans.W) lineCountSpans.W.textContent = String(count);
  }

  function renderLineCounts() {
    var stats = core.summarizeDataset(state.data);
    if (lineCountSpans.all) lineCountSpans.all.textContent = String(stats.tasksTotal);
    core.LINES.forEach(function (line) {
      if (lineCountSpans[line]) lineCountSpans[line].textContent = String(stats.tasksByLine[line] || 0);
    });
    var wCount = stats.tasksByLine.W || 0;
    ensureWLineTab(wCount > 0, wCount);
    updateLineButtons();
  }

  function updateLineButtons() {
    var activeLine = core.normalizeFilters(state.filters).line;
    lineButtons.forEach(function (button) {
      var active = button.dataset.line === activeLine;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function setFilterControls() {
    var f = core.normalizeFilters(state.filters);
    dom.statusFilter.value = f.status;
    dom.searchInput.value = state.filters.query;
    updateLineButtons();
  }

  function renderOverview() {
    var stats = core.summarizeDataset(state.data);
    dom.kpiTotal.textContent = String(stats.tasksTotal);
    var lineParts = [
      'A ' + stats.tasksByLine.A,
      'R ' + stats.tasksByLine.R,
      'H ' + stats.tasksByLine.H,
      'iOS ' + stats.tasksByLine.iOS
    ];
    if (stats.tasksByLine.W) {
      var wLabel = isWMonitorMeta(state.data.meta)
        ? '实时监控快照'
        : ((isWCollectionMeta(state.data.meta) && state.data.meta.source === 'synthetic')
          ? '受控合成夹具'
          : '工作台自检');
      lineParts.push('W ' + stats.tasksByLine.W + '（' + wLabel + '）');
    }
    dom.kpiTotalNote.textContent = lineParts.join(' · ');
    dom.kpiFail.textContent = stats.tasksByStatus.failed + ' / ' + stats.tasksByStatus.blocked;
    dom.kpiFailNote.textContent = stats.tasksByStatus.failed > 0 ? '优先定位失败任务' : '暂无失败项';
    dom.kpiFlow.textContent = stats.tasksByStatus.running + ' / ' + stats.tasksByStatus.queued;
    dom.kpiFlowNote.textContent = '当前只读快照';
    dom.kpiPass.textContent = stats.passRate === null ? '—' : stats.passRate + '%';
    if (stats.testsTotal === 0) {
      dom.kpiPassNote.textContent = '暂无测试结果';
    } else {
      dom.kpiPassNote.textContent = stats.testsByStatus.passed + ' 通过 · ' + stats.testsByStatus.failed + ' 失败 · ' + stats.testsByStatus.running + ' 运行 · ' + stats.testsByStatus.skipped + ' 跳过';
    }
  }

  function formatMetric(metric, value) {
    if (metric === 'cpu') return core.formatNumber(value, 1) + '%';
    return core.formatNumber(value, 0) + ' MB';
  }

  function formatMetricTick(metric, value) {
    if (metric === 'cpu') return core.formatNumber(value, 0) + '%';
    return core.formatNumber(value, 0) + ' MB';
  }

  function formatMetricRange(metric, metricSummary) {
    if (metric === 'cpu') {
      return '区间 ' + core.formatNumber(metricSummary.min, 1) + '%–' + core.formatNumber(metricSummary.max, 1) + '% · 均值 ' + core.formatNumber(metricSummary.avg, 1) + '%';
    }
    return '区间 ' + core.formatNumber(metricSummary.min, 0) + '–' + core.formatNumber(metricSummary.max, 0) + ' MB · 均值 ' + core.formatNumber(metricSummary.avg, 0) + ' MB';
  }

  function computeScale(minValue, maxValue, targetTicks, minStep) {
    var min = minValue;
    var max = maxValue;
    if (min === max) {
      var pad = Math.max(1, Math.abs(min) * 0.1);
      min = Math.max(0, min - pad);
      max = max + pad;
    }
    var span = max - min || 1;
    var rawStep = span / targetTicks;
    var power = Math.pow(10, Math.floor(Math.log10(rawStep)));
    var norm = rawStep / power;
    var factor = 1;
    if (norm > 5) factor = 10;
    else if (norm > 2.5) factor = 5;
    else if (norm > 2) factor = 2.5;
    else if (norm > 1) factor = 2;
    var step = factor * power;
    if (minStep && step < minStep) step = minStep;
    var niceMin = Math.max(0, Math.floor((min * 0.9) / step) * step);
    var niceMax = Math.ceil((max * 1.05) / step) * step;
    if (niceMax <= niceMin) niceMax = niceMin + step;
    var ticks = [];
    var count = Math.round((niceMax - niceMin) / step);
    for (var i = 0; i <= count && i < 12; i += 1) {
      ticks.push(niceMin + i * step);
    }
    return { min: niceMin, max: niceMax, ticks: ticks };
  }

  function chartXForMs(ms, startMs, endMs) {
    var plotWidth = CHART_GEOMETRY.width - CHART_GEOMETRY.left - CHART_GEOMETRY.right;
    if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || endMs <= startMs) {
      return CHART_GEOMETRY.left + plotWidth / 2;
    }
    var ratio = (ms - startMs) / (endMs - startMs);
    ratio = Math.max(0, Math.min(1, ratio));
    return CHART_GEOMETRY.left + ratio * plotWidth;
  }

  function buildLineChart(samples, field, metric, title, timeZone, scale) {
    var withMs = usesMsTime();
    var width = CHART_GEOMETRY.width;
    var height = CHART_GEOMETRY.height;
    var left = CHART_GEOMETRY.left;
    var right = CHART_GEOMETRY.right;
    var top = CHART_GEOMETRY.top;
    var bottom = CHART_GEOMETRY.bottom;
    var plotWidth = width - left - right;
    var plotHeight = height - top - bottom;
    var baseline = top + plotHeight;
    var values = samples.map(function (sample) {
      return sample[field];
    });
    var n = samples.length;
    var sampleTimes = samples.map(function (sample) {
      return core.parseTimeMs(sample.at);
    });
    var startMs = sampleTimes[0];
    var endMs = sampleTimes[n - 1];
    var points = samples.map(function (sample, index) {
      var x = chartXForMs(sampleTimes[index], startMs, endMs);
      var y = top + (1 - (values[index] - scale.min) / (scale.max - scale.min)) * plotHeight;
      return { x: x, y: y };
    });

    var root = svgEl('svg', {
      'class': 'chart-svg',
      'viewBox': '0 0 ' + width + ' ' + height,
      'preserveAspectRatio': 'xMidYMid meet',
      'role': 'group',
      'data-testid': 'chart-' + metric + '-svg'
    });
    var latestText = formatMetric(metric, values[n - 1]);
    var minText = formatMetric(metric, Math.min.apply(null, values));
    var maxText = formatMetric(metric, Math.max.apply(null, values));
    root.setAttribute('aria-label', title + '趋势，共 ' + n + ' 个采样点，最新 ' + latestText + '，最低 ' + minText + '，最高 ' + maxText + '。可点选采样点设为诊断锚点。');

    root.append(svgEl('g', { 'class': 'chart-band-layer' }));

    scale.ticks.forEach(function (tick) {
      var y = top + (1 - (tick - scale.min) / (scale.max - scale.min)) * plotHeight;
      root.append(svgEl('line', {
        'class': 'chart-grid',
        'x1': left,
        'y1': y.toFixed(1),
        'x2': left + plotWidth,
        'y2': y.toFixed(1)
      }));
      root.append(svgEl('text', {
        'class': 'chart-axis-label',
        'x': left - 9,
        'y': (y + 4).toFixed(1),
        'text-anchor': 'end'
      }, formatMetricTick(metric, tick)));
    });

    if (n >= 2) {
      var areaParts = ['M ' + points[0].x.toFixed(1) + ' ' + baseline.toFixed(1)];
      points.forEach(function (point) {
        areaParts.push('L ' + point.x.toFixed(1) + ' ' + point.y.toFixed(1));
      });
      areaParts.push('L ' + points[n - 1].x.toFixed(1) + ' ' + baseline.toFixed(1) + ' Z');
      root.append(svgEl('path', { 'class': 'chart-area', 'd': areaParts.join(' ') }));
      var lineParts = ['M ' + points[0].x.toFixed(1) + ' ' + points[0].y.toFixed(1)];
      points.forEach(function (point, index) {
        if (index > 0) lineParts.push('L ' + point.x.toFixed(1) + ' ' + point.y.toFixed(1));
      });
      root.append(svgEl('path', { 'class': 'chart-line', 'd': lineParts.join(' ') }));
    }

    root.append(svgEl('g', { 'class': 'chart-anchor-layer' }));

    var pointRadius = n > 24 ? 1.8 : 2.4;
    points.forEach(function (point, index) {
      var isLast = index === n - 1;
      var dotRadius = isLast ? 4 : pointRadius;
      var dot = svgEl('circle', {
        'class': 'chart-sample-dot ' + (isLast ? 'chart-dot-last' : 'chart-dot'),
        'cx': point.x.toFixed(1),
        'cy': point.y.toFixed(1),
        'r': dotRadius,
        'data-sample-index': index,
        'data-base-r': dotRadius
      });
      root.append(dot);
      var hit = svgEl('circle', {
        'class': 'chart-point',
        'cx': point.x.toFixed(1),
        'cy': point.y.toFixed(1),
        'r': n > 24 ? 6 : 9,
        'tabindex': '0',
        'role': 'button',
        'data-sample-index': index,
        'aria-label': title + '图 ' + formatFullClock(samples[index].at, timeZone, withMs) + ' 采样点，CPU ' + formatMetric('cpu', samples[index].cpuPct) + '，内存 ' + formatMetric('memory', samples[index].memoryMB) + '；按回车设为诊断锚点'
      });
      hit.append(svgEl('title', {}, (withMs ? formatFullTimestamp(samples[index].at, timeZone, true) : core.formatDateTime(samples[index].at, timeZone)) + ' · CPU ' + formatMetric('cpu', samples[index].cpuPct) + ' · 内存 ' + formatMetric('memory', samples[index].memoryMB)));
      root.append(hit);
    });

    var labelIndices;
    if (n === 1) labelIndices = [0];
    else if (n === 2) labelIndices = [0, 1];
    else if (withMs) labelIndices = [0, n - 1];
    else labelIndices = [0, Math.floor((n - 1) / 2), n - 1];
    labelIndices.forEach(function (index) {
      var anchor = 'middle';
      if (n > 1 && index === 0) anchor = 'start';
      else if (n > 1 && index === n - 1) anchor = 'end';
      root.append(svgEl('text', {
        'class': 'chart-axis-label',
        'x': points[index].x.toFixed(1),
        'y': height - 8,
        'text-anchor': anchor
      }, withMs ? formatFullClock(samples[index].at, timeZone, true) : core.formatTimeShort(samples[index].at, timeZone)));
    });
    return root;
  }

  function buildChartCard(samples, field, metric, title, unitNote, timeZone, summary) {
    var card = h('article', 'chart-card');
    card.dataset.metric = metric;
    card.setAttribute('data-testid', 'chart-' + metric);
    var head = h('div', 'chart-head');
    head.append(h('h3', 'chart-name', title), h('p', 'chart-latest', formatMetric(metric, summary.latest)));
    card.append(head);
    var statsText = formatMetricRange(metric, summary);
    if (unitNote) statsText += ' · ' + unitNote;
    card.append(h('p', 'chart-stats', statsText));

    var values = samples.map(function (sample) {
      return sample[field];
    });
    var scale = metric === 'cpu'
      ? { min: 0, max: 100, ticks: [0, 25, 50, 75, 100] }
      : computeScale(Math.min.apply(null, values), Math.max.apply(null, values), 4, 50);
    card.append(buildLineChart(samples, field, metric, title, timeZone, scale));
    return card;
  }

  function buildResourceTable(samples, timeZone) {
    var withMs = usesMsTime();
    var details = h('details', 'resource-table');
    details.setAttribute('data-testid', 'resource-table');
    details.append(h('summary', '', '查看采样数据表（' + samples.length + ' 点）'));
    var scroll = h('div', 'table-scroll');
    var table = h('table');
    var caption = h('caption', 'visually-hidden', '资源采样数据表');
    table.append(caption);
    var thead = h('thead');
    var headRow = h('tr');
    var headers = ['时间', 'CPU 使用率（%）', '内存占用（MB）', '诊断'];
    headers.forEach(function (label) {
      var th = h('th', '', label);
      th.setAttribute('scope', 'col');
      headRow.append(th);
    });
    thead.append(headRow);
    table.append(thead);
    var tbody = h('tbody');
    samples.forEach(function (sample, index) {
      var row = h('tr');
      row.dataset.sampleIndex = String(index);
      row.append(
        h('td', '', withMs ? formatFullTimestamp(sample.at, timeZone, true) : core.formatDateTime(sample.at, timeZone)),
        h('td', '', formatMetric('cpu', sample.cpuPct)),
        h('td', '', formatMetric('memory', sample.memoryMB))
      );
      var actionCell = h('td', 'resource-row-action');
      var selectButton = h('button', 'row-select-btn', '选择');
      selectButton.type = 'button';
      selectButton.dataset.action = 'diagnose-sample';
      selectButton.dataset.sampleIndex = String(index);
      selectButton.setAttribute('aria-label', '选择采样点 ' + formatFullClock(sample.at, timeZone, withMs) + ' 进行联合诊断');
      actionCell.append(selectButton);
      row.append(actionCell);
      tbody.append(row);
    });
    table.append(tbody);
    scroll.append(table);
    details.append(scroll);
    return details;
  }

  function populateDiagnosisSampleSelect(samples, timeZone) {
    var withMs = usesMsTime();
    dom.diagnosisSampleSelect.replaceChildren();
    var placeholder = h('option', '', samples.length ? '选择采样点…' : '暂无采样点');
    placeholder.value = '';
    dom.diagnosisSampleSelect.append(placeholder);
    samples.forEach(function (sample, index) {
      var option = h('option', '', formatFullClock(sample.at, timeZone, withMs) + ' · CPU ' + formatMetric('cpu', sample.cpuPct) + ' / 内存 ' + formatMetric('memory', sample.memoryMB));
      option.value = String(index);
      dom.diagnosisSampleSelect.append(option);
    });
    dom.diagnosisSampleSelect.disabled = samples.length === 0;
  }

  function syncDiagnosisSampleSelect() {
    if (!dom.diagnosisSampleSelect) return;
    var diagnosis = state.diagnosis;
    var samples = state.data ? state.data.resources.samples : [];
    var value = '';
    if (diagnosis.active && diagnosis.mode === 'window' && diagnosis.anchorAt) {
      var anchorMs = core.parseTimeMs(diagnosis.anchorAt);
      for (var i = 0; i < samples.length; i += 1) {
        if (core.parseTimeMs(samples[i].at) === anchorMs) {
          value = String(i);
          break;
        }
      }
    }
    dom.diagnosisSampleSelect.value = value;
  }

  function renderResource() {
    var meta = state.data.meta;
    var samples = state.data.resources.samples;
    var summary = core.summarizeResources(samples);
    dom.resourceCharts.replaceChildren();
    dom.resourceTableWrap.replaceChildren();
    populateDiagnosisSampleSelect(samples, meta.timezone);
    dom.peakCpuBtn.disabled = samples.length === 0;
    dom.peakMemoryBtn.disabled = samples.length === 0;
    dom.peakCpuBtn.title = '';
    dom.peakMemoryBtn.title = '';
    if (!summary) {
      dom.resourceWindow.textContent = '暂无采样';
      dom.resourceCharts.append(emptyInline('暂无资源采样数据'));
      updateChartHighlights();
      return;
    }

    var spanMs = Date.parse(summary.endAt) - Date.parse(summary.startAt);
    if (summary.count === 1) {
      dom.resourceWindow.textContent = '单个采样点 · ' + (usesMsTime()
        ? formatFullTimestamp(summary.startAt, meta.timezone, true)
        : core.formatDateTime(summary.startAt, meta.timezone));
    } else if (usesMsTime()) {
      dom.resourceWindow.textContent = '最近 ' + formatShortSpan(spanMs) + ' · ' + summary.count + ' 个采样点';
    } else {
      var minutes = Math.round(spanMs / 60000);
      dom.resourceWindow.textContent = '最近 ' + minutes + ' 分钟 · ' + summary.count + ' 个采样点';
    }

    dom.resourceCharts.append(
      buildChartCard(samples, 'cpuPct', 'cpu', 'CPU 使用率', null, meta.timezone, summary.cpu),
      buildChartCard(samples, 'memoryMB', 'memory', '内存占用', null, meta.timezone, summary.memory)
    );
    dom.resourceTableWrap.append(buildResourceTable(samples, meta.timezone));
    var cpuPeak = core.findResourcePeak(samples, 'cpu');
    var memoryPeak = core.findResourcePeak(samples, 'memory');
    if (cpuPeak) {
      dom.peakCpuBtn.title = 'CPU 峰值 ' + formatFullClock(cpuPeak.sample.at, meta.timezone, usesMsTime()) + ' · ' + formatMetric('cpu', cpuPeak.value);
    }
    if (memoryPeak) {
      dom.peakMemoryBtn.title = '内存峰值 ' + formatFullClock(memoryPeak.sample.at, meta.timezone, usesMsTime()) + ' · ' + formatMetric('memory', memoryPeak.value);
    }
    updateChartHighlights();
  }

  function buildDiagEmpty(title, copy) {
    var wrap = h('div', 'diag-empty');
    wrap.append(h('p', 'diag-empty-title', title), h('p', 'diag-empty-copy', copy));
    return wrap;
  }

  function formatWindowRange(window, timeZone) {
    var withMs = usesMsTime();
    var start = formatFullTimestamp(new Date(window.startMs).toISOString(), timeZone, withMs);
    var end = formatFullTimestamp(new Date(window.endMs).toISOString(), timeZone, withMs);
    if (start.slice(0, 10) === end.slice(0, 10)) {
      return start + ' – ' + end.slice(11);
    }
    return start + ' – ' + end;
  }

  function timeElement(iso, timeZone, withSeconds) {
    var withMs = usesMsTime();
    var text = withSeconds ? formatFullClock(iso, timeZone, withMs) : (withMs ? formatFullClock(iso, timeZone, true) : core.formatTimeShort(iso, timeZone));
    var time = h('time', 'diag-time', text);
    time.dateTime = iso;
    time.title = formatFullTimestamp(iso, timeZone, withMs);
    return time;
  }

  function updateDiagScopeButtons() {
    diagScopeButtons.forEach(function (button) {
      var active = button.dataset.diagScope === state.diagnosis.logScope;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
  }

  function syncDiagnosisControls() {
    var diagnosis = state.diagnosis;
    dom.diagnosisWindow.value = String(core.normalizeDiagnosisWindow(diagnosis.windowMinutes));
    dom.diagnosisLevel.value = diagnosis.logLevel;
    dom.diagnosisQuery.value = diagnosis.query;
    updateDiagScopeButtons();
  }

  function updateChartHighlights() {
    var diagnosis = state.diagnosis;
    var samples = state.data ? state.data.resources.samples : [];
    var timeZone = state.data ? state.data.meta.timezone : 'UTC';
    var active = !!diagnosis.active;
    var mode = diagnosis.mode;
    var window = active && mode === 'window' ? core.buildTimeWindow(diagnosis.anchorAt, diagnosis.windowMinutes) : null;
    var anchorMs = window ? window.anchorMs : NaN;
    var domainStartMs = samples.length ? core.parseTimeMs(samples[0].at) : NaN;
    var domainEndMs = samples.length ? core.parseTimeMs(samples[samples.length - 1].at) : NaN;
    var plotWidth = CHART_GEOMETRY.width - CHART_GEOMETRY.left - CHART_GEOMETRY.right;
    var plotHeight = CHART_GEOMETRY.height - CHART_GEOMETRY.top - CHART_GEOMETRY.bottom;
    var baseline = CHART_GEOMETRY.top + plotHeight;

    Array.prototype.forEach.call(dom.resourceCharts.querySelectorAll('.chart-card'), function (card) {
      var svg = card.querySelector('.chart-svg');
      if (!svg) return;
      var bandLayer = svg.querySelector('.chart-band-layer');
      var anchorLayer = svg.querySelector('.chart-anchor-layer');
      if (bandLayer) bandLayer.replaceChildren();
      if (anchorLayer) anchorLayer.replaceChildren();

      if (active && mode === 'window' && window && samples.length > 0) {
        if (samples.length > 1) {
          var overlapStart = Math.max(window.startMs, domainStartMs);
          var overlapEnd = Math.min(window.endMs, domainEndMs);
          if (overlapStart <= overlapEnd && bandLayer) {
            var x1 = chartXForMs(overlapStart, domainStartMs, domainEndMs);
            var x2 = chartXForMs(overlapEnd, domainStartMs, domainEndMs);
            if (x2 - x1 < 2) {
              x2 = Math.min(CHART_GEOMETRY.left + plotWidth, x1 + 2);
              x1 = Math.max(CHART_GEOMETRY.left, x2 - 2);
            }
            bandLayer.append(svgEl('rect', {
              'class': 'chart-band',
              'x': x1.toFixed(1),
              'y': (CHART_GEOMETRY.top - 2).toFixed(1),
              'width': (x2 - x1).toFixed(1),
              'height': (plotHeight + 4).toFixed(1)
            }));
          }
        }
        if (Number.isFinite(domainStartMs) && anchorMs >= domainStartMs && anchorMs <= domainEndMs && anchorLayer) {
          var anchorX = chartXForMs(anchorMs, domainStartMs, domainEndMs);
          anchorLayer.append(svgEl('line', {
            'class': 'chart-anchor',
            'x1': anchorX.toFixed(1),
            'y1': (CHART_GEOMETRY.top - 3).toFixed(1),
            'x2': anchorX.toFixed(1),
            'y2': (baseline + 3).toFixed(1)
          }));
          anchorLayer.append(svgEl('circle', {
            'class': 'chart-anchor-cap',
            'cx': anchorX.toFixed(1),
            'cy': (CHART_GEOMETRY.top - 3).toFixed(1),
            'r': 2.6
          }));
        }
      }

      Array.prototype.forEach.call(svg.querySelectorAll('.chart-sample-dot, .chart-point'), function (node) {
        var index = Number(node.getAttribute('data-sample-index'));
        var sample = Number.isInteger(index) && samples[index] ? samples[index] : null;
        var selected = !!sample && active && mode === 'window' && Number.isFinite(anchorMs) && core.parseTimeMs(sample.at) === anchorMs;
        node.classList.toggle('is-anchor', selected);
        if (node.classList.contains('chart-sample-dot')) {
          var baseRadius = Number(node.getAttribute('data-base-r')) || 2.4;
          node.setAttribute('r', selected ? String(Math.max(4.4, baseRadius + 1.4)) : String(baseRadius));
        }
      });
    });

    Array.prototype.forEach.call(dom.resourceTableWrap.querySelectorAll('tbody tr[data-sample-index]'), function (row) {
      var index = Number(row.dataset.sampleIndex);
      var sample = Number.isInteger(index) && samples[index] ? samples[index] : null;
      var selected = !!sample && active && mode === 'window' && Number.isFinite(anchorMs) && core.parseTimeMs(sample.at) === anchorMs;
      row.classList.toggle('is-selected', selected);
      var button = row.querySelector('.row-select-btn');
      if (button) {
        button.classList.toggle('is-selected', selected);
        button.setAttribute('aria-pressed', selected ? 'true' : 'false');
      }
    });

    syncDiagnosisSampleSelect();
    syncMainLogAnchorMarks();

    if (!dom.diagnosisHint) return;
    if (!active) {
      dom.diagnosisHint.textContent = '点选图上采样点、峰值或下表行联动日志';
    } else if (mode === 'full') {
      dom.diagnosisHint.textContent = '全时段诊断：图表不再限定时窗；可点选采样点重新定位';
    } else {
      dom.diagnosisHint.textContent = '图示：阴影=诊断窗口 · 虚线=锚点 · 点选采样点可切换锚点';
    }
  }

  function syncMainLogAnchorMarks() {
    var anchorLogId = state.diagnosis.active ? state.diagnosis.anchorLogId : null;
    Array.prototype.forEach.call(dom.logList.querySelectorAll('.log-entry'), function (entry) {
      var isAnchor = !!anchorLogId && entry.dataset.logId === anchorLogId;
      entry.classList.toggle('is-anchor-log', isAnchor);
      var badge = entry.querySelector('.log-anchor-badge');
      if (badge) badge.hidden = !isAnchor;
    });
  }

  function renderDiagnosisAnchorRow(resources, logsResult) {
    var diagnosis = state.diagnosis;
    var meta = state.data.meta;
    var timeZone = meta.timezone;
    var samples = state.data.resources.samples;
    var withMs = usesMsTime();
    var row = h('div', 'diagnosis-anchor-row');
    var badges = h('div', 'diagnosis-badges');
    var details = [];
    var notes = [];

    if (diagnosis.mode === 'full') {
      badges.append(h('span', 'diag-badge diag-badge-full', '全时段'));
      if (samples.length) {
        details.push('时间范围 ' + formatFullTimestamp(samples[0].at, timeZone, withMs) + ' – ' + formatFullTimestamp(samples[samples.length - 1].at, timeZone, withMs));
        details.push('全局资源 ' + samples.length + ' 点');
      } else {
        details.push('暂无全局资源采样');
      }
      details.push('未限定时间窗');
    } else {
      var sourceLabel = DIAGNOSIS_SOURCE_LABELS[diagnosis.anchorSource] || '诊断锚点';
      badges.append(h('span', 'diag-badge', '锚点 ' + formatFullTimestamp(diagnosis.anchorAt, timeZone, withMs)));
      badges.append(h('span', 'diag-badge diag-badge-source', '来源：' + sourceLabel));
      if (resources.window) {
        badges.append(h('span', 'diag-badge diag-badge-window', '前后 ' + resources.window.minutes + ' 分钟'));
        details.push('窗口 ' + formatWindowRange(resources.window, timeZone) + '（含端点）');
        details.push('全局资源命中 ' + resources.samples.length + ' / ' + samples.length + ' 点');
      }
      if (diagnosis.anchorLogId) {
        var failureContext = core.findFailureByLog(state.data, diagnosis.anchorLogId);
        var anchorLog = findLogById(diagnosis.anchorLogId);
        if (failureContext && failureContext.test) {
          details.unshift('失败测试 ' + failureContext.test.id + '「' + failureContext.test.name + '」→ 日志 ' + failureContext.log.id);
        } else if (anchorLog) {
          details.unshift('日志 ' + anchorLog.id + ' · 任务 ' + anchorLog.taskId);
        }
      }
      if (samples.length && resources.window) {
        var firstMs = core.parseTimeMs(samples[0].at);
        var lastMs = core.parseTimeMs(samples[samples.length - 1].at);
        if (resources.anchorMs < firstMs || resources.anchorMs > lastMs) {
          notes.push('锚点超出全局采样时段，图中不绘制锚点线');
        }
      }
      if (resources.nearest) {
        notes.push('锚点最近样本 ' + formatFullTimestamp(resources.nearest.sample.at, timeZone, withMs) + '（' + core.formatRelativeTime(resources.nearest.deltaMs) + '）');
      } else {
        notes.push('当前数据暂无全局资源采样');
      }
    }

    notes.push('资源为全局采样，不受任务筛选影响；日志范围：' + DIAGNOSIS_SCOPE_LABELS[diagnosis.logScope] + '（该范围共 ' + logsResult.totalInScope + ' 条日志）');
    row.append(badges);
    row.append(h('p', 'diagnosis-anchor-detail', details.join(' · ')));
    row.append(h('p', 'diagnosis-scope-note', notes.join(' · ')));
    dom.diagnosisAnchorRow.replaceChildren(row);
  }

  function renderDiagnosisSampleResults(resources, diagnosis) {
    var timeZone = state.data.meta.timezone;
    var withMs = usesMsTime();
    var selected = resources.samples;
    var allSamples = state.data.resources.samples;
    var modeLabel = resources.mode === 'full' ? '全时段' : '窗口内';
    dom.diagnosisSamplesMeta.textContent = modeLabel + ' ' + selected.length + (resources.mode === 'window' ? ' / ' + allSamples.length : '') + ' 点';
    dom.diagnosisSamplesList.replaceChildren();

    if (!selected.length) {
      dom.diagnosisSamplesSummary.textContent = '暂无可用采样统计';
      if (allSamples.length === 0) {
        dom.diagnosisSamplesList.append(buildDiagEmpty('暂无资源采样数据', '当前数据没有 resources.samples，无法计算资源统计或峰值诊断。'));
      } else if (resources.nearest) {
        var copy = '锚点前后 ' + diagnosis.windowMinutes + ' 分钟内没有采样点；最近全局样本 ' +
          formatFullTimestamp(resources.nearest.sample.at, timeZone, withMs) +
          '（' + core.formatRelativeTime(resources.nearest.deltaMs) + '）。可扩大时间窗或恢复全时段。';
        dom.diagnosisSamplesList.append(buildDiagEmpty('窗口内无资源样本', copy));
      } else {
        dom.diagnosisSamplesList.append(buildDiagEmpty('窗口内无资源样本', '当前时间窗内没有采样点；可扩大时间窗或恢复全时段。'));
      }
      return;
    }

    var summary = resources.summary;
    dom.diagnosisSamplesSummary.textContent = 'CPU：' + formatMetricRange('cpu', summary.cpu) +
      ' ｜ 内存：' + formatMetricRange('memory', summary.memory) +
      ' · 统计基于' + modeLabel + '采样（全局资源）';

    var scroll = h('div', 'diagnosis-table-wrap');
    var table = h('table', 'diagnosis-table');
    table.setAttribute('data-testid', 'diagnosis-samples-table');
    table.append(h('caption', 'visually-hidden', '联合诊断资源采样表'));
    var thead = h('thead');
    var headRow = h('tr');
    ['时间', 'CPU', '内存', '相对锚点', '操作'].forEach(function (label) {
      var th = h('th', '', label);
      th.setAttribute('scope', 'col');
      headRow.append(th);
    });
    thead.append(headRow);
    table.append(thead);
    var tbody = h('tbody');
    selected.forEach(function (sample) {
      var sampleIndex = allSamples.indexOf(sample);
      var sampleMs = core.parseTimeMs(sample.at);
      var delta = resources.mode === 'window' && Number.isFinite(resources.anchorMs) ? sampleMs - resources.anchorMs : null;
      var row = h('tr');
      row.dataset.sampleIndex = String(sampleIndex);
      row.dataset.sampleMs = String(sampleMs);
      if (delta === 0) row.classList.add('is-anchor-sample');
      var timeCell = h('td');
      timeCell.append(timeElement(sample.at, timeZone, true));
      row.append(
        timeCell,
        h('td', '', formatMetric('cpu', sample.cpuPct)),
        h('td', '', formatMetric('memory', sample.memoryMB)),
        h('td', delta === null ? 'diag-delta-empty' : 'diag-delta', delta === null ? '—' : core.formatRelativeTime(delta))
      );
      var actionCell = h('td', 'diagnosis-row-action');
      if (diagnosis.mode === 'window' && delta === 0) {
        actionCell.append(h('span', 'diag-current', '当前锚点'));
      } else {
        var button = h('button', 'row-select-btn', '设为锚点');
        button.type = 'button';
        button.dataset.action = 'diagnose-sample';
        button.dataset.sampleIndex = String(sampleIndex);
        button.setAttribute('aria-label', '将 ' + formatFullClock(sample.at, timeZone, withMs) + ' 采样点设为诊断锚点');
        actionCell.append(button);
      }
      row.append(actionCell);
      tbody.append(row);
    });
    table.append(tbody);
    scroll.append(table);
    dom.diagnosisSamplesList.append(scroll);
  }

  function renderDiagnosisLogResults(logsResult, diagnosis) {
    var timeZone = state.data.meta.timezone;
    var scopeLabel = DIAGNOSIS_SCOPE_LABELS[logsResult.scope];
    var phaseLabel = diagnosis.mode === 'full' ? '全时段' : '窗口内';
    var counts = logsResult.levelCounts;
    var metaText = scopeLabel + ' · ' + phaseLabel + ' ' + logsResult.timeScopedCount +
      ' 条（错误 ' + counts.error + ' · 警告 ' + counts.warn + ' · 信息 ' + counts.info + ' · 调试 ' + counts.debug + '）';
    if (logsResult.logs.length !== logsResult.timeScopedCount) {
      metaText += ' · 条件命中 ' + logsResult.logs.length + ' 条';
    }
    dom.diagnosisLogsMeta.textContent = metaText;
    dom.diagnosisLogList.replaceChildren();

    if (!logsResult.logs.length) {
      var title = '窗口内无符合条件的日志';
      var copy = '当前时间窗与日志范围内没有日志；可扩大时间窗、切换日志范围或恢复全时段。';
      if (state.data.logs.length === 0) {
        title = '暂无日志数据';
        copy = '当前数据集没有 logs 记录。';
      } else if (logsResult.scope === 'task' && !state.selectedTaskId) {
        title = '未选中任务';
        copy = '当前没有选中任务，无法展示当前任务日志；可切换日志范围或先选择任务。';
      } else if (logsResult.timeScopedCount === 0) {
        if (diagnosis.mode === 'full') {
          title = '所选范围内暂无日志';
          copy = '当前日志范围（' + scopeLabel + '）没有日志；可切换为“全部日志”或调整任务筛选。';
        } else {
          title = '窗口内无日志';
          copy = '该时间窗内所选日志范围（' + scopeLabel + '）没有日志；可扩大时间窗、切换日志范围或恢复全时段。';
        }
      } else {
        title = '没有符合日志条件的记录';
        copy = '时段内有 ' + logsResult.timeScopedCount + ' 条日志，但被当前级别或文本搜索排除；可点击“清除条件”。';
      }
      dom.diagnosisLogList.append(buildDiagEmpty(title, copy));
      return;
    }

    var list = h('ol', 'diag-log-entries');
    logsResult.logs.forEach(function (log) {
      var isAnchorLog = diagnosis.anchorLogId === log.id;
      var item = h('li', 'diagnosis-log-item');
      item.dataset.logId = log.id;
      item.dataset.level = log.level;
      item.dataset.taskId = log.taskId;
      if (isAnchorLog) item.classList.add('is-anchor-log');
      var head = h('div', 'diag-log-head');
      head.append(h('span', 'log-level level-' + log.level, LOG_LEVEL_LABELS[log.level] || log.level));
      head.append(timeElement(log.at, timeZone, true));
      if (logsResult.mode === 'window' && logsResult.window) {
        head.append(h('span', 'diag-delta', core.formatRelativeTime(core.parseTimeMs(log.at) - logsResult.window.anchorMs)));
      }
      head.append(h('span', 'log-task', log.taskId + (log.testId ? ' · ' + log.testId : '')));
      if (isAnchorLog) head.append(h('span', 'log-anchor-badge', '锚点日志'));
      item.append(head);
      item.append(h('p', 'log-message', log.message));
      if (log.location) {
        var location = h('div', 'log-location');
        location.append(h('span', 'log-location-label', '位置'), h('span', 'log-location-value', log.location));
        item.append(location);
      }
      var actions = h('div', 'diag-log-actions');
      if (!isAnchorLog) {
        var anchorButton = h('button', 'log-action-btn', '设为锚点');
        anchorButton.type = 'button';
        anchorButton.dataset.action = 'diagnose-log';
        anchorButton.dataset.logId = log.id;
        anchorButton.setAttribute('aria-label', '将日志 ' + log.id + ' 设为诊断锚点并反查前后资源');
        actions.append(anchorButton);
      }
      var failureContext = core.findFailureByLog(state.data, log.id);
      if (failureContext) {
        var locateButton = h('button', 'log-action-btn log-action-failure', '失败定位');
        locateButton.type = 'button';
        locateButton.dataset.action = 'locate-log';
        locateButton.dataset.taskId = failureContext.task.id;
        locateButton.dataset.failureId = failureContext.failure.id;
        locateButton.setAttribute('aria-label', '定位失败日志 ' + log.id + ' 并切换到任务 ' + failureContext.task.id);
        actions.append(locateButton);
      }
      if (actions.childNodes.length) item.append(actions);
      list.append(item);
    });
    dom.diagnosisLogList.append(list);
  }

  function renderDiagnosis() {
    if (!state.data) {
      dom.diagnosisPanel.hidden = true;
      return;
    }
    var diagnosis = state.diagnosis;
    updateDiagScopeButtons();
    dom.diagnosisWindow.disabled = diagnosis.mode === 'full';
    dom.diagnosisFullBtn.classList.toggle('is-current', diagnosis.active && diagnosis.mode === 'full');
    dom.diagnosisFullBtn.setAttribute('aria-pressed', diagnosis.active && diagnosis.mode === 'full' ? 'true' : 'false');

    if (!diagnosis.active) {
      dom.diagnosisPanel.hidden = true;
      dom.diagnosisAnchorRow.replaceChildren();
      dom.diagnosisSamplesList.replaceChildren();
      dom.diagnosisLogList.replaceChildren();
      dom.diagnosisSamplesMeta.textContent = '—';
      dom.diagnosisSamplesSummary.textContent = '—';
      dom.diagnosisLogsMeta.textContent = '—';
      updateChartHighlights();
      return;
    }

    dom.diagnosisPanel.hidden = false;
    var resources = core.getDiagnosisResources(state.data, diagnosis);
    var logsResult = core.getDiagnosisLogs(state.data, state.filters, state.selectedTaskId, diagnosis);
    renderDiagnosisAnchorRow(resources, logsResult);
    renderDiagnosisSampleResults(resources, diagnosis);
    renderDiagnosisLogResults(logsResult, diagnosis);
    updateChartHighlights();
  }

  function ensureDiagnosisVisible() {
    if (!state.diagnosis.active || dom.diagnosisPanel.hidden) return;
    var rect = dom.diagnosisPanel.getBoundingClientRect();
    if (rect.top < 0 || rect.top > window.innerHeight - 120) {
      dom.diagnosisPanel.scrollIntoView({ block: 'start', inline: 'nearest' });
    }
  }

  function setDiagnosisAnchorFromSample(index, source, reveal) {
    if (!state.data) return;
    var sample = state.data.resources.samples[index];
    if (!sample) return;
    state.diagnosis = Object.assign({}, state.diagnosis, {
      active: true,
      mode: 'window',
      anchorAt: sample.at,
      anchorSource: source,
      anchorLogId: null,
      anchorFailureId: null,
      anchorTaskId: null
    });
    renderDiagnosis();
    if (reveal) ensureDiagnosisVisible();
  }

  function setDiagnosisAnchorFromLog(logId, reveal) {
    if (!state.data) return;
    var log = findLogById(logId);
    if (!log) return;
    var failureContext = core.findFailureByLog(state.data, log.id);
    var next = Object.assign({}, state.diagnosis, {
      active: true,
      mode: 'window',
      anchorAt: log.at,
      anchorSource: failureContext ? 'failure' : 'log',
      anchorLogId: log.id,
      anchorFailureId: failureContext ? failureContext.failure.id : null,
      anchorTaskId: log.taskId
    });
    if (next.logScope === 'filtered') {
      var visible = core.filterTasks(state.data, state.filters);
      var visibleIds = visible.map(function (task) { return task.id; });
      if (visibleIds.indexOf(log.taskId) === -1) next.logScope = 'global';
    } else if (next.logScope === 'task' && state.selectedTaskId !== log.taskId) {
      next.logScope = 'global';
    }
    state.diagnosis = next;
    renderDiagnosis();
    if (reveal) ensureDiagnosisVisible();
  }

  function diagnoseFailure(taskId, failureId) {
    if (!state.data) return;
    var located = core.locateFailure(state.data, taskId, failureId);
    if (!located) {
      showToast('未找到对应的失败日志，无法反查资源。');
      return;
    }
    setDiagnosisAnchorFromLog(located.log.id, true);
  }

  function restoreFullTimeDiagnosis(reveal) {
    if (!state.data) return;
    state.diagnosis = Object.assign({}, state.diagnosis, {
      active: true,
      mode: 'full',
      anchorAt: null,
      anchorSource: 'full',
      anchorLogId: null,
      anchorFailureId: null,
      anchorTaskId: null
    });
    renderDiagnosis();
    if (reveal) ensureDiagnosisVisible();
  }

  function closeDiagnosis() {
    state.diagnosis = createDefaultDiagnosis();
    syncDiagnosisControls();
    renderDiagnosis();
    dom.peakCpuBtn.focus({ preventScroll: true });
  }

  function clearDiagnosisConditions() {
    state.diagnosis = Object.assign({}, state.diagnosis, {
      windowMinutes: core.DEFAULT_DIAGNOSIS_WINDOW,
      logScope: 'filtered',
      logLevel: 'all',
      query: ''
    });
    syncDiagnosisControls();
    renderDiagnosis();
  }

  function renderFilterSummary() {
    var visible = core.filterTasks(state.data, state.filters);
    var f = core.normalizeFilters(state.filters);
    var parts = ['显示 ' + visible.length + ' / ' + state.data.tasks.length + ' 项任务'];
    parts.push(f.line === 'all' ? '全部线别' : f.line + ' 线');
    parts.push(f.status === 'all' ? '全部状态' : TASK_STATUS_LABELS[f.status]);
    if (f.query) parts.push('关键词「' + f.query + '」');
    if (state.selectedTaskId) parts.push('当前详情 ' + state.selectedTaskId);
    dom.filterSummary.textContent = parts.join(' · ');
  }

  function renderTasks() {
    var visible = core.filterTasks(state.data, state.filters);
    var tz = state.data.meta.timezone;
    var logCounts = logCountByTask();
    dom.taskCount.textContent = visible.length + ' / ' + state.data.tasks.length + ' 项';
    dom.taskList.replaceChildren();
    taskNodeById.clear();

    if (!visible.length) {
      var emptyItem = h('li', 'list-empty-item');
      if (state.data.tasks.length === 0) {
        emptyItem.append(buildEmptyState(
          '数据集中没有任务',
          '这份数据通过了格式校验，但 tasks 为空。可恢复内置合成样例查看完整工作台。',
          { label: '恢复内置样例', action: 'restore-sample' }
        ));
      } else {
        emptyItem.append(buildEmptyState(
          '没有符合条件的任务',
          '当前筛选组合没有匹配项。详情与日志会保持同步，不会继续展示已被隐藏的任务。',
          { label: '清除全部筛选', action: 'clear-filters' }
        ));
      }
      dom.taskList.append(emptyItem);
      return;
    }

    visible.forEach(function (task) {
      var item = h('li', 'task-row');
      var button = h('button', 'task-item');
      button.type = 'button';
      button.dataset.taskId = task.id;
      button.dataset.line = task.line;
      button.dataset.sourceLine = task.sourceLine;
      button.dataset.status = task.status;
      button.setAttribute('aria-current', task.id === state.selectedTaskId ? 'true' : 'false');

      var top = h('div', 'task-top');
      var idLine = h('div', 'task-id-line');
      idLine.append(lineChip(task), h('span', 'task-id', task.id));
      top.append(idLine, statusPill(task.status, TASK_STATUS_LABELS));
      button.append(top);
      button.append(h('p', 'task-title', task.title));
      button.append(h('p', 'task-summary', task.summary));

      var metaLine = h('div', 'task-meta');
      metaLine.append(h('span', '', '测试 ' + task.tests.length + ' · 日志 ' + (logCounts[task.id] || 0)));
      var updatedWithMs = usesMsTime();
      var updated = h('span', '', '更新 ' + (updatedWithMs
        ? formatFullTimestamp(task.updatedAt, tz, true).slice(5)
        : core.formatDateTime(task.updatedAt, tz).slice(5)));
      updated.title = '更新时间 ' + (updatedWithMs
        ? formatFullTimestamp(task.updatedAt, tz, true)
        : core.formatDateTime(task.updatedAt, tz));
      metaLine.append(updated);
      button.append(metaLine);

      item.append(button);
      dom.taskList.append(item);
      taskNodeById.set(task.id, button);
    });
  }

  function renderFailureCard(task, test, failure) {
    var card = h('div', 'failure-card');
    card.dataset.failureId = failure.id;
    if (state.focusedLogId === failure.logId) card.classList.add('is-target');
    var head = h('div', 'failure-head');
    head.append(h('span', 'failure-label', '失败定位'), h('span', 'failure-test-ref', '日志 ' + failure.logId));
    card.append(head);
    card.append(h('p', 'failure-reason', failure.reason));
    var location = h('div', 'failure-location');
    location.append(h('span', 'location-label', '失败位置'), h('span', 'location-value', failure.location));
    card.append(location);
    var actionRow = h('div', 'failure-actions');
    var button = h('button', 'btn-locate', '定位到日志');
    button.type = 'button';
    button.dataset.action = 'locate-log';
    button.dataset.taskId = task.id;
    button.dataset.failureId = failure.id;
    button.dataset.logId = failure.logId;
    button.setAttribute('aria-label', '定位到日志 ' + failure.logId + '，失败测试 ' + test.id);
    var diagButton = h('button', 'btn-secondary-action', '查看前后资源');
    diagButton.type = 'button';
    diagButton.dataset.action = 'diagnose-failure';
    diagButton.dataset.taskId = task.id;
    diagButton.dataset.failureId = failure.id;
    diagButton.setAttribute('aria-label', '查看失败测试 ' + test.id + ' 前后的资源采样与日志');
    actionRow.append(button, diagButton);
    card.append(actionRow);
    return card;
  }

  function renderDetail() {
    var tz = state.data.meta.timezone;
    dom.taskDetail.replaceChildren();
    var task = getSelectedTask();
    if (!task) {
      dom.detailIdBadge.textContent = '—';
      if (state.data.tasks.length === 0) {
        dom.taskDetail.append(buildEmptyState(
          '数据集中没有任务',
          '当前快照为空。恢复内置合成样例后可以查看四线任务、资源趋势与失败定位示例。',
          { label: '恢复内置样例', action: 'restore-sample' }
        ));
      } else {
        dom.taskDetail.append(buildEmptyState(
          '没有符合条件的任务',
          '当前筛选没有匹配项；详情不会保留已被筛选隐藏的任务，请调整条件或清除全部筛选。',
          { label: '清除全部筛选', action: 'clear-filters' }
        ));
      }
      return;
    }

    dom.detailIdBadge.textContent = task.id;
    var logCounts = logCountByTask();
    var hero = h('div', 'detail-hero');
    hero.dataset.status = task.status;
    var topline = h('div', 'detail-topline');
    topline.append(lineChip(task), statusPill(task.status, TASK_STATUS_LABELS));
    if (task.sourceLine !== task.line) {
      topline.append(h('span', 'task-id', task.sourceLine + ' 归入 ' + task.line));
    }
    hero.append(topline);
    hero.append(h('h3', 'detail-title', task.title));
    hero.append(h('p', 'detail-summary', task.summary));

    var metaLine = h('div', 'detail-meta');
    metaLine.append(
      h('span', '', '更新 ' + (usesMsTime()
        ? formatFullTimestamp(task.updatedAt, tz, true)
        : core.formatDateTime(task.updatedAt, tz))),
      h('span', '', '线别 ' + task.line),
      h('span', '', '测试 ' + task.tests.length),
      h('span', '', '失败定位 ' + task.failures.length),
      h('span', '', '日志 ' + (logCounts[task.id] || 0))
    );
    hero.append(metaLine);
    if (task.tags.length) {
      var tagWrap = h('div', 'detail-tags');
      task.tags.forEach(function (tag) {
        tagWrap.append(h('span', 'tag', tag));
      });
      hero.append(tagWrap);
    }
    dom.taskDetail.append(hero);

    var failedTests = task.tests.filter(function (test) {
      return test.status === 'failed';
    }).length;
    var sectionHead = h('div', 'detail-section-head');
    sectionHead.append(
      h('h3', 'detail-section-title', '测试结果'),
      h('span', 'detail-section-count', task.tests.length ? task.tests.length + ' 项 · ' + failedTests + ' 失败' : '0 项')
    );
    dom.taskDetail.append(sectionHead);

    if (!task.tests.length) {
      dom.taskDetail.append(buildEmptyState(
        '尚无测试结果',
        '该任务还没有可展示的测试结果，可能仍在排队或尚未执行。',
        null
      ));
      return;
    }

    var testList = h('ul', 'test-list');
    task.tests.forEach(function (test) {
      var testItem = h('li', 'test-item');
      testItem.tabIndex = -1;
      testItem.dataset.testId = test.id;
      testItem.dataset.status = test.status;
      var main = h('div', 'test-main');
      var nameWrap = h('div', 'test-name-wrap');
      nameWrap.append(
        statusPill(test.status, TEST_STATUS_LABELS),
        h('span', 'test-name', test.name),
        h('span', 'test-id', test.id)
      );
      main.append(nameWrap, h('span', 'test-duration', core.formatDuration(test.durationMs, test.status)));
      testItem.append(main);
      testItem.append(h('p', 'test-summary', test.summary));

      task.failures.forEach(function (failure) {
        if (failure.testId === test.id) {
          testItem.append(renderFailureCard(task, test, failure));
        }
      });
      testList.append(testItem);
    });
    dom.taskDetail.append(testList);
  }

  function findFailureForLog(logId) {
    var task = getSelectedTask();
    if (!task) return null;
    for (var i = 0; i < task.failures.length; i += 1) {
      if (task.failures[i].logId === logId) {
        var failure = task.failures[i];
        var test = null;
        for (var j = 0; j < task.tests.length; j += 1) {
          if (task.tests[j].id === failure.testId) {
            test = task.tests[j];
            break;
          }
        }
        return { task: task, failure: failure, test: test };
      }
    }
    return null;
  }

  function findLogById(logId) {
    if (!state.data) return null;
    for (var i = 0; i < state.data.logs.length; i += 1) {
      if (state.data.logs[i].id === logId) return state.data.logs[i];
    }
    return null;
  }

  function updateLocatorBanner(logs) {
    if (!state.focusedLogId) {
      dom.locatorBanner.hidden = true;
      dom.locatorText.textContent = '';
      return;
    }
    var log = null;
    for (var i = 0; i < logs.length; i += 1) {
      if (logs[i].id === state.focusedLogId) {
        log = logs[i];
        break;
      }
    }
    if (!log) {
      state.focusedLogId = null;
      dom.locatorBanner.hidden = true;
      dom.locatorText.textContent = '';
      return;
    }
    var context = findFailureForLog(log.id);
    var text;
    if (context && context.test) {
      text = '失败测试 ' + context.test.id + '「' + context.test.name + '」→ 日志 ' + log.id + ' · 日志位置 ' + (log.location || context.failure.location);
    } else {
      text = '日志 ' + log.id + (log.location ? ' · 日志位置 ' + log.location : '');
    }
    dom.locatorText.textContent = text;
    dom.locatorBanner.hidden = false;
  }

  function renderLogs() {
    var tz = state.data.meta.timezone;
    var taskLogs = core.getVisibleLogs(state.data, state.filters, state.selectedTaskId, 'task');
    var allLogs = core.getVisibleLogs(state.data, state.filters, state.selectedTaskId, 'all');
    var globalLogs = core.getVisibleLogs(state.data, state.filters, state.selectedTaskId, 'global');
    var logs = state.logScope === 'global' ? globalLogs : (state.logScope === 'all' ? allLogs : taskLogs);

    dom.scopeTaskCount.textContent = String(taskLogs.length);
    dom.scopeAllCount.textContent = String(allLogs.length);
    dom.scopeGlobalCount.textContent = String(globalLogs.length);
    scopeButtons.forEach(function (button) {
      var active = button.dataset.logScope === state.logScope;
      button.classList.toggle('is-active', active);
      button.setAttribute('aria-pressed', active ? 'true' : 'false');
    });

    if (state.focusedLogId) {
      var foundFocused = false;
      for (var f = 0; f < logs.length; f += 1) {
        if (logs[f].id === state.focusedLogId) {
          foundFocused = true;
          break;
        }
      }
      if (!foundFocused) state.focusedLogId = null;
    }

    updateLocatorBanner(logs);
    dom.clearLocateBtn.hidden = !state.focusedLogId;

    dom.logList.replaceChildren();
    logNodeById.clear();

    if (!logs.length) {
      var emptyTitle = '暂无日志';
      var emptyCopy = '当前数据没有可展示的日志。';
      if (state.logScope === 'global') {
        emptyTitle = '全部日志为空';
        emptyCopy = '当前数据集没有任何日志记录。';
      } else if (state.data.tasks.length > 0 && !state.selectedTaskId) {
        emptyTitle = '当前筛选下暂无日志';
        emptyCopy = '没有可见任务，因此没有可展示的日志。请调整筛选条件。';
      } else if (state.data.tasks.length > 0 && state.logScope === 'task') {
        emptyTitle = '该任务暂无日志';
        emptyCopy = '当前任务没有日志记录，切换到“筛选范围”可查看其他可见任务的日志。';
      } else if (state.data.tasks.length > 0 && state.logScope === 'all') {
        emptyTitle = '筛选范围内暂无日志';
        emptyCopy = '当前可见任务没有日志记录，请调整筛选条件。';
      }
      if (state.logScope === 'global') dom.logMeta.textContent = '全部日志 · 0 条';
      else if (state.logScope === 'all') dom.logMeta.textContent = '筛选范围 · 0 条';
      else dom.logMeta.textContent = '当前任务 · 0 条';
      var emptyItem = h('li', 'list-empty-item');
      emptyItem.append(buildEmptyState(emptyTitle, emptyCopy, null));
      dom.logList.append(emptyItem);
      return;
    }

    if (state.logScope === 'global') {
      dom.logMeta.textContent = '全部日志 · ' + logs.length + ' 条 · 时间正序';
    } else if (state.logScope === 'all') {
      dom.logMeta.textContent = '筛选范围 · ' + logs.length + ' 条 · 时间正序';
    } else {
      dom.logMeta.textContent = '当前任务 ' + state.selectedTaskId + ' · ' + logs.length + ' 条 · 时间正序';
    }

    var fragment = document.createDocumentFragment();
    logs.forEach(function (log) {
      var entry = h('li', 'log-entry');
      entry.dataset.logId = log.id;
      entry.dataset.level = log.level;
      entry.dataset.taskId = log.taskId;
      var focused = state.focusedLogId === log.id;
      var isDiagnosisAnchor = state.diagnosis.active && state.diagnosis.anchorLogId === log.id;
      if (focused) {
        entry.classList.add('is-focused');
        entry.tabIndex = -1;
      }
      if (isDiagnosisAnchor) entry.classList.add('is-anchor-log');
      var head = h('div', 'log-head');
      head.append(h('span', 'log-level level-' + log.level, LOG_LEVEL_LABELS[log.level] || log.level));
      var logMs = usesMsTime();
      var time = h('time', 'log-time', logMs ? formatFullClock(log.at, tz, true) : core.formatTimeShort(log.at, tz));
      time.dateTime = log.at;
      if (logMs) time.title = formatFullTimestamp(log.at, tz, true);
      head.append(time);
      head.append(h('span', 'log-task', log.taskId + (log.testId ? ' · ' + log.testId : '')));
      if (focused) head.append(h('span', 'log-focused-badge', '已定位'));
      var anchorBadge = h('span', 'log-anchor-badge', '诊断锚点');
      anchorBadge.hidden = !isDiagnosisAnchor;
      head.append(anchorBadge);
      entry.append(head);
      entry.append(h('p', 'log-message', log.message));
      if (log.location) {
        var location = h('div', 'log-location');
        location.append(h('span', 'log-location-label', '位置'), h('span', 'log-location-value', log.location));
        entry.append(location);
      }
      var actions = h('div', 'log-actions');
      var resourceButton = h('button', 'log-action-btn', '看资源');
      resourceButton.type = 'button';
      resourceButton.dataset.action = 'diagnose-log';
      resourceButton.dataset.logId = log.id;
      resourceButton.setAttribute('aria-label', '反查日志 ' + log.id + ' 前后的 CPU 与内存采样');
      actions.append(resourceButton);
      var failureContext = core.findFailureByLog(state.data, log.id);
      if (failureContext) {
        var failureButton = h('button', 'log-action-btn log-action-failure', '失败定位');
        failureButton.type = 'button';
        failureButton.dataset.action = 'locate-log';
        failureButton.dataset.taskId = failureContext.task.id;
        failureButton.dataset.failureId = failureContext.failure.id;
        failureButton.setAttribute('aria-label', '定位失败日志 ' + log.id + ' 并切换到任务 ' + failureContext.task.id);
        actions.append(failureButton);
      }
      entry.append(actions);
      fragment.append(entry);
      logNodeById.set(log.id, entry);
    });
    dom.logList.append(fragment);
  }

  function renderResults() {
    if (!state.data) return;
    renderFilterSummary();
    renderTasks();
    renderDetail();
    renderLogs();
    renderDiagnosis();
  }

  function applyFiltersFromState() {
    var previous = state.selectedTaskId;
    var next = core.reconcileSelection(state.data, state.filters, previous);
    if (next !== previous) {
      state.selectedTaskId = next;
      state.focusedLogId = null;
    }
    renderResults();
  }

  function clearTaskFiltersState() {
    state.filters = core.defaultFilters();
    dom.statusFilter.value = 'all';
    dom.searchInput.value = '';
    updateLineButtons();
  }

  function resetFilters() {
    clearTaskFiltersState();
    applyFiltersFromState();
  }

  function focusFirstTaskOrDefault() {
    if (state.selectedTaskId && taskNodeById.has(state.selectedTaskId)) {
      taskNodeById.get(state.selectedTaskId).focus({ preventScroll: true });
      return;
    }
    var allLineButton = lineButtons.filter(function (button) {
      return button.dataset.line === 'all';
    })[0];
    if (allLineButton) allLineButton.focus();
  }

  function selectTask(taskId) {
    if (!state.data) return;
    var exists = false;
    for (var i = 0; i < state.data.tasks.length; i += 1) {
      if (state.data.tasks[i].id === taskId) {
        exists = true;
        break;
      }
    }
    if (!exists) return;
    if (state.selectedTaskId !== taskId) {
      state.focusedLogId = null;
    }
    state.selectedTaskId = taskId;
    renderResults();
    var button = taskNodeById.get(taskId);
    if (button) button.focus({ preventScroll: true });
  }

  function locateLog(taskId, failureId) {
    if (!state.data) return;
    var located = core.locateFailure(state.data, taskId, failureId);
    if (!located) {
      showToast('未找到对应的失败日志，无法定位。');
      return;
    }
    var visible = core.filterTasks(state.data, state.filters);
    var targetVisible = visible.some(function (task) {
      return task.id === located.task.id;
    });
    if (!targetVisible) {
      clearTaskFiltersState();
    }
    state.selectedTaskId = located.task.id;
    state.logScope = 'task';
    state.focusedLogId = located.log.id;
    renderResults();
    var node = logNodeById.get(located.log.id);
    if (node) {
      node.scrollIntoView({ block: 'center', inline: 'nearest' });
      node.focus({ preventScroll: true });
    }
    if (!targetVisible) {
      showToast('已清除任务筛选以显示失败任务 ' + located.task.id + ' 的日志');
    }
  }

  function clearLocate() {
    if (!state.focusedLogId) return;
    state.focusedLogId = null;
    renderLogs();
    renderDetail();
    var active = scopeButtons.filter(function (button) {
      return button.dataset.logScope === state.logScope;
    })[0];
    if (active) active.focus();
  }

  function hideAlert() {
    dom.alertBanner.hidden = true;
    dom.alertList.replaceChildren();
  }

  function showAlert(title, errors, errorCount) {
    dom.alertTitle.textContent = title;
    dom.alertList.replaceChildren();
    var shown = Math.min(errors.length, 5);
    for (var i = 0; i < shown; i += 1) {
      var err = errors[i];
      var label = err.path === '$' ? '数据' : (err.path === 'file' ? '文件' : err.path);
      dom.alertList.append(h('li', '', label + '：' + err.message));
    }
    if (errorCount > shown) {
      dom.alertList.append(h('li', '', '另有 ' + (errorCount - shown) + ' 项问题未列出。'));
    }
    dom.alertBanner.hidden = false;
    dom.alertBanner.focus();
  }

  function showToast(message) {
    var toast = h('div', 'toast', message);
    dom.toastRegion.append(toast);
    window.setTimeout(function () {
      if (toast.parentNode) toast.parentNode.removeChild(toast);
    }, 4500);
  }

  function setView(view) {
    state.view = view === 'compare' ? 'compare'
      : (view === 'debug' ? 'debug'
        : (view === 'w07' ? 'w07'
          : (view === 'w08' ? 'w08' : (view === 'w09' ? 'w09' : (view === 'w10' ? 'w10' : (view === 'w11' ? 'w11' : 'workbench'))))));
    if (dom.workbenchMain) dom.workbenchMain.hidden = state.view !== 'workbench';
    if (dom.comparePanel) dom.comparePanel.hidden = state.view !== 'compare';
    if (dom.debugPanel) dom.debugPanel.hidden = state.view !== 'debug';
    if (dom.w07Panel) dom.w07Panel.hidden = state.view !== 'w07';
    if (dom.w08Panel) dom.w08Panel.hidden = state.view !== 'w08';
    if (dom.w09Panel) dom.w09Panel.hidden = state.view !== 'w09';
    if (dom.w10Panel) dom.w10Panel.hidden = state.view !== 'w10';
    if (dom.w11Panel) dom.w11Panel.hidden = state.view !== 'w11';
    if (dom.w06Entry) dom.w06Entry.hidden = state.view !== 'workbench';
    if (dom.w07Entry) dom.w07Entry.hidden = state.view !== 'workbench';
    if (dom.w08Entry) dom.w08Entry.hidden = state.view !== 'workbench';
    if (dom.w09Entry) dom.w09Entry.hidden = state.view !== 'workbench';
    if (dom.w10Entry) dom.w10Entry.hidden = state.view !== 'workbench';
    if (dom.w11Entry) dom.w11Entry.hidden = state.view !== 'workbench';
    if (dom.compareBanner) dom.compareBanner.hidden = state.view === 'debug' || state.view === 'w07' || state.view === 'w08' || state.view === 'w09' || state.view === 'w10' || state.view === 'w11';
    if (dom.compareOpenBtn) {
      dom.compareOpenBtn.textContent = state.view === 'compare' ? '返回工作台' : '展开运行对比';
      dom.compareOpenBtn.setAttribute('aria-expanded', state.view === 'compare' ? 'true' : 'false');
    }
    if (dom.debugOpenTopBtn) {
      dom.debugOpenTopBtn.setAttribute('aria-expanded', state.view === 'debug' ? 'true' : 'false');
    }
    if (dom.debugOpenBtn) {
      dom.debugOpenBtn.setAttribute('aria-expanded', state.view === 'debug' ? 'true' : 'false');
    }
    if (dom.w07OpenTopBtn) {
      dom.w07OpenTopBtn.setAttribute('aria-expanded', state.view === 'w07' ? 'true' : 'false');
    }
    if (dom.w07OpenBtn) {
      dom.w07OpenBtn.setAttribute('aria-expanded', state.view === 'w07' ? 'true' : 'false');
    }
    if (dom.w08OpenTopBtn) {
      dom.w08OpenTopBtn.setAttribute('aria-expanded', state.view === 'w08' ? 'true' : 'false');
    }
    if (dom.w08OpenBtn) {
      dom.w08OpenBtn.setAttribute('aria-expanded', state.view === 'w08' ? 'true' : 'false');
    }
    if (dom.w09OpenTopBtn) {
      dom.w09OpenTopBtn.setAttribute('aria-expanded', state.view === 'w09' ? 'true' : 'false');
    }
    if (dom.w09OpenBtn) {
      dom.w09OpenBtn.setAttribute('aria-expanded', state.view === 'w09' ? 'true' : 'false');
    }
    if (dom.w10OpenTopBtn) {
      dom.w10OpenTopBtn.setAttribute('aria-expanded', state.view === 'w10' ? 'true' : 'false');
    }
    if (dom.w10OpenBtn) {
      dom.w10OpenBtn.setAttribute('aria-expanded', state.view === 'w10' ? 'true' : 'false');
    }
    if (dom.w11OpenTopBtn) {
      dom.w11OpenTopBtn.setAttribute('aria-expanded', state.view === 'w11' ? 'true' : 'false');
    }
    if (dom.w11OpenBtn) {
      dom.w11OpenBtn.setAttribute('aria-expanded', state.view === 'w11' ? 'true' : 'false');
    }
  }

  function updateViewerContextUI() {
    if (dom.compareViewerContext) dom.compareViewerContext.textContent = state.viewer.label;
    renderCompareBanner();
  }

  function adoptDataset(dataset, options) {
    var opts = options || {};
    var viewer = opts.viewer || { kind: 'embedded', label: '内置合成样例' };
    state.data = dataset;
    state.filters = core.defaultFilters();
    state.selectedTaskId = dataset.tasks.length ? dataset.tasks[0].id : null;
    state.focusedLogId = null;
    state.logScope = 'task';
    state.diagnosis = createDefaultDiagnosis();
    resetDebugStateForDataset();
    state.viewer = { kind: viewer.kind || 'dataset', label: viewer.label || '内置合成样例', runId: viewer.runId || null };
    syncDiagnosisControls();
    setFilterControls();
    renderLineCounts();
    setSourceMeta();
    renderOverview();
    renderResource();
    renderResults();
    setView('workbench');
    updateViewerContextUI();
  }

  function restoreSample() {
    state.importSeq += 1;
    if (!window.W01_SAMPLE_DATA) {
      showAlert('恢复样例失败 · 当前数据保持不变', [{ path: 'sample', message: '内置合成样例未加载。' }], 1);
      return;
    }
    var result = core.validateDataset(window.W01_SAMPLE_DATA);
    if (!result.ok) {
      showAlert('恢复样例失败 · 当前数据保持不变', result.errors, result.errorCount);
      return;
    }
    adoptDataset(result.dataset, { viewer: { kind: 'embedded', label: '内置合成样例' } });
    hideAlert();
    showToast('已恢复内置合成样例（只读）');
  }

  function handleFileSelection(file) {
    if (!file) return;
    var seq = state.importSeq + 1;
    state.importSeq = seq;
    var basics = core.checkFileBasics(file.name, file.size);
    if (!basics.ok) {
      showAlert('导入失败 · 当前数据保持不变', basics.errors, basics.errorCount);
      return;
    }
    file.text().then(function (text) {
      if (seq !== state.importSeq) return;
      var result = core.parseDatasetText(text);
      if (!result.ok) {
        showAlert('导入失败 · 当前数据保持不变', result.errors, result.errorCount);
        return;
      }
      if (result.dataset.meta && result.dataset.meta.w07) {
        var observedW07 = core.adaptW07ToObservedDataset(result.dataset, { line: null });
        if (!observedW07) {
          showAlert('导入失败 · W07 回执没有已观测目标', [{
            path: 'w07',
            message: '全部目标未运行或未接入；请使用 W07 统一可观测性总览查看缺口，工作台不会伪造通过、失败或混入默认样例。'
          }], 1);
          return;
        }
        adoptDataset(observedW07, {
          viewer: {
            kind: 'w07',
            label: 'W07 已观测目标 · ' + (observedW07.meta.source === 'synthetic' ? '合成协议示例（非实测）' : '本地脱敏回执')
          }
        });
        hideAlert();
        showToast('已载入 W07 已观测目标（未接入缺口不作为失败，仅内存校验）');
        return;
      }
      adoptDataset(result.dataset, { viewer: { kind: 'imported', label: '独立导入：' + file.name } });
      hideAlert();
      showToast('已载入 ' + file.name + '（仅内存校验，不保存）');
    }).catch(function () {
      if (seq !== state.importSeq) return;
      showAlert('导入失败 · 当前数据保持不变', [{ path: 'file', message: '无法读取本地文件，请重试或检查文件权限。' }], 1);
    });
  }

  function cloneDataset(dataset) {
    return JSON.parse(JSON.stringify(dataset));
  }

  function compareCategoryLabel(category) {
    return COMPARE_CATEGORY_LABELS[category] || category;
  }

  function formatSignedNumber(value, digits, unit) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    var places = typeof digits === 'number' ? digits : 0;
    var rounded = Number(value.toFixed(places));
    if (rounded === 0) return '0' + (unit || '');
    return (value > 0 ? '+' : '-') + core.formatNumber(Math.abs(value), places) + (unit || '');
  }

  function formatPercentValue(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    return core.formatNumber(value, 1) + '%';
  }

  function formatMemoryValue(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    return core.formatNumber(value, 1) + ' MB';
  }

  function formatMemoryDelta(value) {
    return formatSignedNumber(value, 1, ' MB');
  }

  function formatRelativePct(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    return formatSignedNumber(value, 1, '%');
  }

  function formatPpDelta(value) {
    return formatSignedNumber(value, 1, ' pp');
  }

  function formatSpan(metrics) {
    if (!metrics || metrics.sampleCount === 0 || metrics.spanMinutes === null) return '—';
    if (metrics.spanMs < 60000) return core.formatNumber(metrics.spanMs, 0) + ' 毫秒';
    return core.formatNumber(metrics.spanMinutes, 1) + ' 分';
  }

  function formatRuleValue(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) return '—';
    return core.formatNumber(value, 6);
  }

  function formatTestSideDuration(side) {
    if (!side) return '—';
    if (side.status !== 'passed' && side.status !== 'failed') return '—';
    return core.formatDuration(side.durationMs, side.status);
  }

  function findCompareRun(runId) {
    for (var i = 0; i < state.compare.runs.length; i += 1) {
      if (state.compare.runs[i].id === runId) return state.compare.runs[i];
    }
    return null;
  }

  function compareRoleLabel(runId) {
    if (!runId) return '对比运行';
    var isBase = state.compare.baselineId === runId;
    var isCand = state.compare.candidateId === runId;
    if (isBase && isCand) return '基线/候选';
    if (isBase) return '基线';
    if (isCand) return '候选';
    return '对比运行';
  }

  function makeRunDescriptor(dataset, fileName, originKind, inputOrder) {
    var collection = dataset.meta.collection;
    var monitor = dataset.meta.monitor;
    var isWCollection = !!(collection && collection.line === 'W');
    var isWMonitor = !!(monitor && monitor.line === 'W');
    var isW = isWCollection || isWMonitor;
    var isSyntheticW = isWCollection && dataset.meta.source === 'synthetic';
    var timeDisplay = isW
      ? formatFullTimestamp(dataset.meta.generatedAt, dataset.meta.timezone, true)
      : core.formatDateTimeSeconds(dataset.meta.generatedAt, dataset.meta.timezone);
    return {
      id: null,
      index: 0,
      dataset: dataset,
      fileName: fileName || '运行快照',
      originKind: originKind || 'imported',
      inputOrder: inputOrder || 0,
      title: dataset.meta.title,
      sourceLabel: SOURCE_LABELS[dataset.meta.source] || dataset.meta.source,
      timeMs: core.parseTimeMs(dataset.meta.generatedAt),
      timeDisplay: timeDisplay,
      timeZone: dataset.meta.timezone,
      isW: isW,
      isSyntheticW: isSyntheticW,
      isWMonitor: isWMonitor,
      collectionTarget: collection && collection.target ? collection.target : null,
      monitorTarget: monitor && monitor.target ? monitor.target : null
    };
  }

  function detachViewerFromCompare() {
    if (!state.viewer || state.viewer.kind !== 'run') return;
    var baseTitle = state.data && state.data.meta ? state.data.meta.title : state.viewer.label;
    state.viewer = { kind: 'snapshot', label: baseTitle + '（独立快照）', runId: null };
    updateViewerContextUI();
  }

  function recomputeCompareResult() {
    var baselineRun = findCompareRun(state.compare.baselineId);
    var candidateRun = findCompareRun(state.compare.candidateId);
    if (!baselineRun || !candidateRun) {
      state.compare.result = null;
      handleCompareChangedForDebug();
      return null;
    }
    var comparison = core.compareDatasets(baselineRun.dataset, candidateRun.dataset, state.compare.rules);
    var filters = core.normalizeCompareFilters(state.compare.filters);
    var filteredTests = core.filterCompareResults(comparison.tests, filters);
    state.compare.filters = filters;
    state.compare.result = {
      baselineRun: baselineRun,
      candidateRun: candidateRun,
      comparison: comparison,
      filteredTests: filteredTests,
      filters: filters
    };
    handleCompareChangedForDebug();
    return state.compare.result;
  }

  function syncCompareSelectOptions() {
    var runs = state.compare.runs;
    var selects = [dom.compareBaseline, dom.compareCandidate];
    selects.forEach(function (select) {
      select.replaceChildren();
      if (!runs.length) {
        var placeholder = h('option', '', '（未载入运行）');
        placeholder.value = '';
        select.append(placeholder);
        return;
      }
      runs.forEach(function (run) {
        var option = h('option', '', (run.isW ? '[W] ' : '') + '#' + run.index + ' · ' + run.title + ' · ' + run.timeDisplay);
        option.value = run.id;
        select.append(option);
      });
    });
    var disabled = runs.length < 2;
    dom.compareBaseline.disabled = disabled;
    dom.compareCandidate.disabled = disabled;
    dom.compareSwapBtn.disabled = disabled;
    dom.compareBaseline.value = state.compare.baselineId || '';
    dom.compareCandidate.value = state.compare.candidateId || '';
  }

  function syncCompareRuleInputs() {
    compareRuleInputs.forEach(function (item) {
      item.el.value = String(state.compare.rules[item.key]);
    });
    dom.compareRuleError.hidden = true;
    dom.compareRuleError.textContent = '';
  }

  function syncCompareFilterControls() {
    var filters = core.normalizeCompareFilters(state.compare.filters);
    state.compare.filters = filters;
    dom.compareCategory.value = filters.category;
    dom.compareLine.value = filters.line;
    dom.compareQuery.value = filters.query;
  }

  function syncCompareControls() {
    syncCompareSelectOptions();
    syncCompareRuleInputs();
    syncCompareFilterControls();
  }

  function renderCompareNotice() {
    var notice = state.compare.notice;
    if (!notice) {
      dom.compareNotice.hidden = true;
      dom.compareNoticeTitle.textContent = '';
      dom.compareNoticeList.replaceChildren();
      return;
    }
    dom.compareNotice.hidden = false;
    dom.compareNotice.className = 'compare-notice ' + (notice.kind === 'error' ? 'is-error' : 'is-info');
    dom.compareNoticeTitle.textContent = notice.title;
    dom.compareNoticeList.replaceChildren();
    var items = Array.isArray(notice.items) ? notice.items : [];
    var shown = Math.min(items.length, 12);
    for (var i = 0; i < shown; i += 1) {
      var item = items[i];
      var text = typeof item === 'string' ? item : (item && item.path && item.path !== 'batch'
        ? item.path + '：' + item.message
        : (item && item.message ? item.message : String(item)));
      dom.compareNoticeList.append(h('li', '', text));
    }
    if (notice.errorCount > shown) {
      dom.compareNoticeList.append(h('li', '', '另有 ' + (notice.errorCount - shown) + ' 项问题未列出。'));
    }
  }

  function setCompareNotice(kind, title, items, errorCount) {
    var list = Array.isArray(items) ? items : [];
    state.compare.notice = {
      kind: kind,
      title: title,
      items: list,
      errorCount: typeof errorCount === 'number' ? errorCount : list.length
    };
    renderCompareNotice();
  }

  function briefTestKeys(tests, category) {
    var matched = tests.filter(function (row) {
      return row.category === category;
    }).map(function (row) {
      return row.taskId + '/' + row.testId;
    });
    if (!matched.length) return '';
    if (matched.length <= 4) return matched.join('、');
    return matched.slice(0, 4).join('、') + ' 等 ' + matched.length + ' 项';
  }

  function resourceFlagShort(resources, key) {
    if (!resources.hasBothSamples) return '不可比较';
    if (!resources.comparable) return '需复核：采样条件不一致';
    if (key === 'memoryPeak' && !resources.memoryRelativeApplicable) return '基线峰值 0，相对变化不适用';
    var threshold = key === 'cpuAvg' ? resources.rules.cpuAvgDeltaPp
      : (key === 'cpuPeak' ? resources.rules.cpuPeakDeltaPp : resources.rules.memoryPeakPct);
    var abnormal = key === 'cpuAvg' ? resources.cpuAvgAbnormal
      : (key === 'cpuPeak' ? resources.cpuPeakAbnormal : resources.memoryPeakAbnormal);
    var unit = key === 'memoryPeak' ? '%' : ' pp';
    if (threshold === 0) {
      return abnormal ? '超阈值：正向增长 >0' : '未正向增长：变化 ≤ 0';
    }
    return (abnormal ? '超阈值 ≥' : '阈值内 <') + formatRuleValue(threshold) + unit;
  }

  function bannerCpuLine(resources, label, key, delta) {
    var baseValue = key === 'cpuAvg' ? resources.metrics.baseline.cpuAvg : resources.metrics.baseline.cpuPeak;
    var candValue = key === 'cpuAvg' ? resources.metrics.candidate.cpuAvg : resources.metrics.candidate.cpuPeak;
    if (!resources.hasBothSamples) {
      return label + ' ' + formatPercentValue(baseValue) + '→' + formatPercentValue(candValue) + '（不可比较）';
    }
    return label + ' ' + formatPercentValue(baseValue) + '→' + formatPercentValue(candValue) +
      '（' + formatPpDelta(delta) + '，' + resourceFlagShort(resources, key) + '）';
  }

  function bannerMemoryLine(resources) {
    var baseValue = resources.metrics.baseline.memoryPeak;
    var candValue = resources.metrics.candidate.memoryPeak;
    if (!resources.hasBothSamples) {
      return '内存峰值 ' + formatMemoryValue(baseValue) + '→' + formatMemoryValue(candValue) + '（不可比较）';
    }
    var pieces = [formatMemoryDelta(resources.memoryPeakDeltaMB)];
    if (resources.memoryPeakDeltaPct !== null) pieces.push(formatRelativePct(resources.memoryPeakDeltaPct));
    pieces.push(resourceFlagShort(resources, 'memoryPeak'));
    return '内存峰值 ' + formatMemoryValue(baseValue) + '→' + formatMemoryValue(candValue) +
      '（' + pieces.join('，') + '）';
  }

  function renderCompareBanner() {
    if (!dom.compareBannerSummary) return;
    dom.compareBannerSummary.replaceChildren();
    var result = state.compare.result;
    if (!result) {
      dom.compareBannerSummary.append(
        h('span', 'compare-banner-line', '对比组为空 · 尚未载入运行快照'),
        h('span', 'compare-banner-line', '当前工作台：' + state.viewer.label)
      );
      if (dom.compareBannerRestoreBtn) dom.compareBannerRestoreBtn.hidden = false;
      return;
    }
    if (dom.compareBannerRestoreBtn) dom.compareBannerRestoreBtn.hidden = true;
    var comparison = result.comparison;
    var counts = comparison.counts;
    var resources = comparison.resources;
    var regressionText = counts.regressions > 0 ? '退化 ' + counts.regressions + ' 项' : '未发现新增失败或明显变慢';
    var briefs = [];
    ['new_failed', 'slower', 'persistent_failed', 'recovered'].forEach(function (category) {
      if (counts[category] > 0) {
        briefs.push(compareCategoryLabel(category) + ' ' + counts[category] + '（' + briefTestKeys(comparison.tests, category) + '）');
      }
    });
    var lineOne = '基线 #' + result.baselineRun.index + ' → 候选 #' + result.candidateRun.index + ' · ' + regressionText +
      (briefs.length ? ' · ' + briefs.join(' · ') : ' · 无显著变化 ' + counts.unchanged);
    var lineTwo = bannerCpuLine(resources, 'CPU 均值', 'cpuAvg', resources.cpuAvgDeltaPp) +
      ' · ' + bannerCpuLine(resources, 'CPU 峰值', 'cpuPeak', resources.cpuPeakDeltaPp) +
      ' · ' + bannerMemoryLine(resources) +
      ' · 当前工作台：' + state.viewer.label;
    dom.compareBannerSummary.append(
      h('span', 'compare-banner-line', lineOne),
      h('span', 'compare-banner-line', lineTwo)
    );
  }

  function updateCompareCategoryLabels(counts) {
    Array.prototype.forEach.call(dom.compareCategory.options, function (option) {
      var value = option.value;
      var label = value === 'all' ? '全部类别' : compareCategoryLabel(value);
      if (counts) {
        var count = value === 'all' ? counts.total : (counts[value] || 0);
        option.textContent = label + '（' + count + '）';
      } else {
        option.textContent = label;
      }
    });
  }

  function compareKeysForCategory(comparison, category) {
    return briefTestKeys(comparison.tests, category);
  }

  function renderCompareConclusion(result) {
    var comparison = result.comparison;
    var counts = comparison.counts;
    dom.compareConclusion.replaceChildren();
    dom.compareResultScope.textContent = '基线 #' + result.baselineRun.index + ' → 候选 #' + result.candidateRun.index +
      ' · 共 ' + counts.total + ' 项';
    var lead = h('p', 'compare-conclusion-lead');
    var reg = counts.regressions;
    var text = reg > 0
      ? '发现 ' + reg + ' 项退化（新增失败 ' + counts.new_failed + '，明显变慢 ' + counts.slower + '）'
      : '未发现新增失败或明显变慢';
    if (counts.persistent_failed) text += '；持续失败 ' + counts.persistent_failed + ' 项';
    if (counts.recovered) text += '；恢复 ' + counts.recovered + ' 项';
    if (counts.added || counts.missing || counts.non_comparable) {
      text += '；另有新增 ' + counts.added + '、缺失 ' + counts.missing + '、不可比较 ' + counts.non_comparable + ' 项不计入退化/恢复';
    }
    text += '。';
    lead.textContent = text;
    dom.compareConclusion.append(lead);

    var chips = h('div', 'compare-conclusion-chips');
    COMPARE_CATEGORY_ORDER.forEach(function (category) {
      if (!counts[category]) return;
      var keys = compareKeysForCategory(comparison, category);
      var chip = h('span', 'conclusion-chip cat-' + category);
      var label = compareCategoryLabel(category) + ' ' + counts[category];
      chip.textContent = keys ? label + '：' + keys : label;
      chips.append(chip);
    });
    dom.compareConclusion.append(chips);
    var hasMonitorRows = comparison.tests.some(function (row) { return row.monitorSession === true; });
    dom.compareConclusion.append(h('p', 'compare-conclusion-note',
      '判定依据：失败/恢复按状态翻转；明显变慢与资源异常按下方可调规则；“退化”= 新增失败 + 明显变慢；新增/缺失/跳过/运行中不参与退化或恢复统计。' +
      (hasMonitorRows
        ? ' 监控会话时长仅展示，不参与“明显变慢/退化”判定；不完整、含暂停、原始样本数不同或保峰下采样快照的资源对比降级为需复核。'
        : '')));
  }

  function describeMonitorScope(scope) {
    if (!scope || !scope.monitor) return '非监控快照';
    var parts = [scope.snapshotPoints + '/' + scope.rawSampleCount + ' 点'];
    if (scope.downsampled) {
      parts.push('保峰下采样，均值仅快照点、非全程真均值');
    } else if (scope.completeFullSession) {
      parts.push('全量快照（均值覆盖全部原始样本）');
    } else {
      parts.push('全量快照（会话不完整或含暂停）');
    }
    if (scope.pauseCount > 0) parts.push('暂停 ' + scope.pauseCount + ' 次');
    if (!scope.completeFullSession) {
      parts.push('status=' + scope.status + '/complete=' + String(scope.complete));
    }
    return parts.join('，');
  }

  function resourceSamplingBanner(resources) {
    var base = resources.metrics.baseline;
    var cand = resources.metrics.candidate;
    var wrap = h('div', 'compare-sampling-banner ' + (resources.comparable ? 'is-ok' : 'is-review'));
    wrap.dataset.testid = 'compare-sampling-note';
    var text = '采样条件：基线 ' + base.sampleCount + ' 点 / ' + formatSpan(base) +
      '，候选 ' + cand.sampleCount + ' 点 / ' + formatSpan(cand) + ' · ';
    if (resources.comparable) {
      text += (resources.collectionChecked ? '采集口径、' : '') + '样本点数、跨度与相对采样时刻一致，可作异常判定';
    } else if (resources.hasBothSamples) {
      text += '不一致（' + resources.mismatchReasons.join('；') + '），仅展示差值，不作异常判定';
    } else {
      text += '不可比较（' + resources.mismatchReasons.join('；') + '），不计算资源异常';
    }
    if (resources.monitorScope && resources.monitorScope.anyMonitor) {
      text += '；快照统计范围：基线 ' + describeMonitorScope(resources.monitorScope.baseline) +
        '；候选 ' + describeMonitorScope(resources.monitorScope.candidate);
    }
    wrap.textContent = text;
    return wrap;
  }

  function compareMetricFlag(resources, metric) {
    if (metric === 'memory') {
      if (!resources.hasBothSamples) return { state: 'na', cls: 'is-na', text: '不可比较' };
      if (!resources.comparable) return { state: 'review', cls: 'is-review', text: '需复核（采样条件不一致）' };
      if (!resources.memoryRelativeApplicable) return { state: 'zero-baseline', cls: 'is-review', text: '相对变化不适用（基线峰值为 0）' };
      if (resources.memoryPeakAbnormal) return { state: 'abnormal', cls: 'is-alert', text: '超阈值' };
      if (resources.rules.memoryPeakPct === 0) return { state: 'normal', cls: 'is-ok', text: '未正向增长' };
      return { state: 'normal', cls: 'is-ok', text: '阈值内' };
    }
    if (!resources.hasBothSamples) return { state: 'na', cls: 'is-na', text: '不可比较' };
    if (!resources.comparable) return { state: 'review', cls: 'is-review', text: '需复核（采样条件不一致）' };
    if (resources.cpuAvgAbnormal || resources.cpuPeakAbnormal) {
      return { state: 'abnormal', cls: 'is-alert', text: '超阈值' };
    }
    if (resources.rules.cpuAvgDeltaPp === 0 && resources.rules.cpuPeakDeltaPp === 0) {
      return { state: 'normal', cls: 'is-ok', text: '未正向增长' };
    }
    return { state: 'normal', cls: 'is-ok', text: '阈值内' };
  }

  function makePeakButton(run, roleLabel, metric, disabled, reason) {
    var metricLabel = metric === 'memory' ? '内存' : 'CPU';
    var button = h('button', 'log-action-btn compare-peak-btn', roleLabel + ' ' + metricLabel + ' 峰值诊断');
    button.type = 'button';
    button.dataset.action = 'compare-peak';
    button.dataset.runId = run.id;
    button.dataset.role = roleLabel === '基线' ? 'baseline' : 'candidate';
    button.dataset.metric = metric;
    button.disabled = !!disabled;
    button.setAttribute('aria-label', '在' + roleLabel + '运行 #' + run.index + '（' + run.title + '）打开' + metricLabel + '峰值诊断');
    if (disabled && reason) button.title = reason;
    return button;
  }

  function buildMetricRow(label, beforeText, afterText, deltaText, detailText, prefix, extra) {
    var row = h('div', 'compare-metric-row');
    row.dataset.testid = prefix + '-row';
    var labelNode = h('span', 'compare-metric-label', label);
    var values = h('div', 'compare-metric-values');
    var before = h('span', 'compare-metric-before', beforeText);
    before.dataset.testid = prefix + '-before';
    var arrow = h('span', 'compare-metric-arrow', '→');
    arrow.setAttribute('aria-hidden', 'true');
    var after = h('span', 'compare-metric-after', afterText);
    after.dataset.testid = prefix + '-after';
    var delta = h('span', 'compare-metric-delta', deltaText);
    delta.dataset.testid = prefix + '-delta';
    values.append(before, arrow, after, delta);
    if (extra) values.append(extra);
    var detail = h('p', 'compare-metric-detail', detailText);
    detail.dataset.testid = prefix + '-detail';
    row.append(labelNode, values, detail);
    return row;
  }

  function renderCompareResources(result) {
    var comparison = result.comparison;
    var resources = comparison.resources;
    var baseRun = result.baselineRun;
    var candRun = result.candidateRun;
    dom.compareResourceCards.replaceChildren();
    dom.compareResourceCards.append(resourceSamplingBanner(resources));

    var baseMetrics = resources.metrics.baseline;
    var candMetrics = resources.metrics.candidate;
    var baseHas = baseMetrics.sampleCount > 0;
    var candHas = candMetrics.sampleCount > 0;

    var cpuFlag = compareMetricFlag(resources, 'cpu');
    var cpuCard = h('article', 'compare-metric-card');
    cpuCard.dataset.testid = 'compare-cpu-card';
    cpuCard.dataset.flag = cpuFlag.state;
    var cpuHead = h('div', 'compare-metric-card-head');
    cpuHead.append(h('h3', '', 'CPU 使用率（均值 / 峰值）'));
    var cpuFlagNode = h('span', 'metric-flag ' + cpuFlag.cls, cpuFlag.text);
    cpuFlagNode.dataset.testid = 'compare-cpu-flag';
    cpuHead.append(cpuFlagNode);
    cpuCard.append(cpuHead);

    function cpuDetail(baseVal, candVal, delta, key, abnormal) {
      if (!resources.hasBothSamples || delta === null) return '缺少采样，不可比较';
      var deltaText = formatPpDelta(delta);
      if (!resources.comparable) {
        if (resources.monitorScope && resources.monitorScope.anyMonitor) {
          return deltaText + ' · 监控快照口径需复核，仅展示快照范围差值，不作异常判定' +
            (resources.monitorScope.anyDownsampled ? '（快照点均值非全程真均值）' : '');
        }
        return deltaText + ' · 采样条件不一致，仅展示差值，不作异常判定';
      }
      var threshold = key === 'cpuAvg' ? resources.rules.cpuAvgDeltaPp : resources.rules.cpuPeakDeltaPp;
      if (threshold === 0) {
        return deltaText + ' · 阈值 0：仅变化 >0 时命中 · ' +
          (abnormal ? '正向增长，超过阈值' : '未正向增长（持平/下降），不触发');
      }
      return deltaText + ' · 阈值 ≥' + formatRuleValue(threshold) + ' pp · ' + (abnormal ? '超过阈值' : '阈值内');
    }
    var monitorDownsampled = !!(resources.monitorScope && resources.monitorScope.anyMonitor &&
      resources.monitorScope.anyDownsampled);
    cpuCard.append(buildMetricRow(
      monitorDownsampled ? '均值（快照点）' : '均值',
      formatPercentValue(baseMetrics.cpuAvg),
      formatPercentValue(candMetrics.cpuAvg),
      formatPpDelta(resources.cpuAvgDeltaPp),
      cpuDetail(baseMetrics.cpuAvg, candMetrics.cpuAvg, resources.cpuAvgDeltaPp, 'cpuAvg', resources.cpuAvgAbnormal),
      'compare-cpu-avg'
    ));
    cpuCard.append(buildMetricRow(
      '峰值',
      formatPercentValue(baseMetrics.cpuPeak),
      formatPercentValue(candMetrics.cpuPeak),
      formatPpDelta(resources.cpuPeakDeltaPp),
      cpuDetail(baseMetrics.cpuPeak, candMetrics.cpuPeak, resources.cpuPeakDeltaPp, 'cpuPeak', resources.cpuPeakAbnormal),
      'compare-cpu-peak'
    ));
    var cpuActions = h('div', 'compare-metric-actions');
    cpuActions.append(
      makePeakButton(baseRun, '基线', 'cpu', !baseHas, '该运行没有资源采样'),
      makePeakButton(candRun, '候选', 'cpu', !candHas, '该运行没有资源采样')
    );
    cpuCard.append(cpuActions);
    dom.compareResourceCards.append(cpuCard);

    var memoryFlag = compareMetricFlag(resources, 'memory');
    var memoryCard = h('article', 'compare-metric-card');
    memoryCard.dataset.testid = 'compare-memory-card';
    memoryCard.dataset.flag = memoryFlag.state;
    var memHead = h('div', 'compare-metric-card-head');
    memHead.append(h('h3', '', '内存峰值'));
    var memFlagNode = h('span', 'metric-flag ' + memoryFlag.cls, memoryFlag.text);
    memFlagNode.dataset.testid = 'compare-memory-flag';
    memHead.append(memFlagNode);
    memoryCard.append(memHead);
    var relativeText = !resources.hasBothSamples
      ? '—'
      : (resources.memoryRelativeApplicable ? formatRelativePct(resources.memoryPeakDeltaPct) : '相对变化不适用（基线 0）');
    var relativeNode = h('span', 'compare-metric-relative', relativeText);
    relativeNode.dataset.testid = 'compare-memory-relative';
    var memoryDetail;
    if (!resources.hasBothSamples) {
      memoryDetail = '缺少采样，不可比较';
    } else {
      var mbText = formatMemoryDelta(resources.memoryPeakDeltaMB) +
        (resources.memoryRelativeApplicable ? '（' + relativeText + '）' : '');
      if (!resources.comparable) {
        if (resources.monitorScope && resources.monitorScope.anyMonitor) {
          memoryDetail = mbText + ' · 监控快照口径需复核，仅展示快照范围差值，不作异常判定' +
            (resources.monitorScope.anyDownsampled ? '（保峰下采样按快照样本统计）' : '');
        } else {
          memoryDetail = mbText + ' · 采样条件不一致，仅展示差值，不作异常判定';
        }
      } else if (!resources.memoryRelativeApplicable) {
        memoryDetail = mbText + ' · 基线峰值为 0，相对变化不适用；不触发内存相对上升异常';
      } else {
        var memoryThreshold = resources.rules.memoryPeakPct;
        if (memoryThreshold === 0) {
          memoryDetail = mbText + ' · 阈值 0%：仅变化 >0 时命中 · ' +
            (resources.memoryPeakAbnormal ? '正向增长，超过阈值' : '未正向增长（持平/下降），不触发');
        } else {
          memoryDetail = mbText + ' · 阈值 ≥' + formatRuleValue(memoryThreshold) + '% · ' +
            (resources.memoryPeakAbnormal ? '超过阈值' : '阈值内');
        }
      }
    }
    memoryCard.append(buildMetricRow(
      '峰值',
      formatMemoryValue(baseMetrics.memoryPeak),
      formatMemoryValue(candMetrics.memoryPeak),
      formatMemoryDelta(resources.memoryPeakDeltaMB),
      memoryDetail,
      'compare-memory',
      relativeNode
    ));
    var memoryActions = h('div', 'compare-metric-actions');
    memoryActions.append(
      makePeakButton(baseRun, '基线', 'memory', !baseHas, '该运行没有资源采样'),
      makePeakButton(candRun, '候选', 'memory', !candHas, '该运行没有资源采样')
    );
    memoryCard.append(memoryActions);
    dom.compareResourceCards.append(memoryCard);
  }

  function buildCompareTrendSvg(data, seriesDefs, options) {
    var width = 440;
    var height = 168;
    var left = 50;
    var right = 16;
    var top = 16;
    var bottom = 42;
    var plotWidth = width - left - right;
    var plotHeight = height - top - bottom;
    var n = data.length;
    var values = [];
    seriesDefs.forEach(function (def) {
      data.forEach(function (item) {
        var value = def.getValue(item);
        if (typeof value === 'number' && Number.isFinite(value)) values.push(value);
      });
    });
    if (!values.length) return null;
    var scale = options.scale;
    if (!scale) {
      var minValue = Math.min.apply(null, values);
      var maxValue = Math.max.apply(null, values);
      scale = computeScale(minValue, maxValue, 4, options.minStep || 50);
    }
    function xFor(index) {
      if (n === 1) return left + plotWidth / 2;
      return left + (index * plotWidth / (n - 1));
    }
    function yFor(value) {
      return top + (1 - (value - scale.min) / (scale.max - scale.min)) * plotHeight;
    }
    var root = svgEl('svg', {
      'class': 'compare-trend-svg',
      'viewBox': '0 0 ' + width + ' ' + height,
      'preserveAspectRatio': 'xMidYMid meet',
      'role': 'group',
      'data-testid': options.testid
    });
    var ariaParts = [];
    data.forEach(function (item, index) {
      var bits = [];
      seriesDefs.forEach(function (def) {
        var value = def.getValue(item);
        bits.push(def.shortLabel + ' ' + (typeof value === 'number' && Number.isFinite(value) ? options.formatValue(value) : '无采样'));
      });
      ariaParts.push('#' + item.run.index + ' ' + item.run.title + '：' + bits.join('，'));
    });
    root.setAttribute('aria-label', options.title + '多次运行趋势。' + ariaParts.join('；'));

    scale.ticks.forEach(function (tick) {
      var y = yFor(tick);
      root.append(svgEl('line', {
        'class': 'chart-grid',
        'x1': left, 'y1': y, 'x2': width - right, 'y2': y
      }));
      root.append(svgEl('text', {
        'class': 'trend-axis-label', 'x': left - 6, 'y': y + 3.5, 'text-anchor': 'end'
      }, options.formatTick(tick)));
    });

    seriesDefs.forEach(function (def) {
      var segments = [];
      var current = [];
      data.forEach(function (item, index) {
        var value = def.getValue(item);
        if (typeof value === 'number' && Number.isFinite(value)) {
          current.push({ x: xFor(index), y: yFor(value), item: item, index: index, value: value });
        } else if (current.length) {
          segments.push(current);
          current = [];
        }
      });
      if (current.length) segments.push(current);
      segments.forEach(function (segment) {
        if (segment.length < 2) return;
        var d = segment.map(function (point, index) {
          return (index === 0 ? 'M' : 'L') + point.x.toFixed(2) + ' ' + point.y.toFixed(2);
        }).join(' ');
        root.append(svgEl('path', {
          'class': 'compare-trend-line ' + def.className,
          'd': d,
          'fill': 'none'
        }));
      });
      data.forEach(function (item, index) {
        var value = def.getValue(item);
        if (typeof value !== 'number' || !Number.isFinite(value)) return;
        var circle = svgEl('circle', {
          'class': 'compare-trend-point ' + def.className +
            (item.run.id === state.compare.baselineId ? ' is-baseline' : '') +
            (item.run.id === state.compare.candidateId ? ' is-candidate' : ''),
          'cx': xFor(index).toFixed(2),
          'cy': yFor(value).toFixed(2),
          'r': '4',
          'data-run-id': item.run.id,
          'data-series': def.key,
          'data-value': String(value)
        });
        circle.append(svgEl('title', {}, '#' + item.run.index + ' ' + item.run.title + ' · ' +
          def.title + ' ' + options.formatValue(value) + ' · ' + item.run.sourceLabel + ' · ' + item.run.timeDisplay));
        root.append(circle);
      });
    });

    data.forEach(function (item, index) {
      var x = xFor(index);
      var role = compareRoleLabel(item.run.id);
      var roleShort = role === '基线/候选' ? '基/候' : (role === '对比运行' ? '' : role);
      root.append(svgEl('text', {
        'class': 'trend-x-label', 'x': x, 'y': height - 26, 'text-anchor': 'middle'
      }, '#' + item.run.index));
      if (roleShort) {
        root.append(svgEl('text', {
          'class': 'trend-x-role', 'x': x, 'y': height - 11, 'text-anchor': 'middle'
        }, roleShort));
      }
    });
    return root;
  }

  function renderCompareRunsAndTrends(result) {
    var runs = state.compare.runs;
    var data = runs.map(function (run) {
      return { run: run, metrics: core.getResourceMetrics(run.dataset.resources.samples) };
    });
    dom.compareRunList.replaceChildren();
    data.forEach(function (item) {
      var run = item.run;
      var stats = core.summarizeDataset(run.dataset);
      var role = compareRoleLabel(run.id);
      var li = h('li', 'compare-run-item');
      li.dataset.runId = run.id;
      if (role.indexOf('基线') !== -1) li.classList.add('is-baseline');
      if (role.indexOf('候选') !== -1) li.classList.add('is-candidate');
      var top = h('div', 'compare-run-top');
      top.append(h('span', 'compare-run-index', '#' + run.index));
      if (role !== '对比运行') top.append(h('span', 'compare-run-role', role));
      top.append(h('span', 'compare-run-origin', run.originKind === 'builtin' ? '内置' : '导入'));
      if (run.isW) top.append(h('span', 'compare-run-w', run.isWMonitor ? 'W 监控' : (run.isSyntheticW ? 'W 合成夹具' : 'W 自检')));
      if (state.viewer && state.viewer.kind === 'run' && state.viewer.runId === run.id) {
        top.append(h('span', 'compare-run-viewing', '当前工作台'));
      }
      li.append(top);
      li.append(h('p', 'compare-run-title', run.title));
      li.append(h('p', 'compare-run-meta',
        run.sourceLabel + ' · ' + run.timeDisplay + ' · ' + run.timeZone + ' · ' +
        (run.originKind === 'builtin' ? '内置样例 ' : '文件 ') + run.fileName +
        (run.isW
          ? (run.isWMonitor
            ? ' · W05 实时监控快照（非 A/R/H/iOS）'
            : (run.isSyntheticW ? ' · W 受控合成夹具（非真实项目）' : ' · W 工作台自检（非 A/R/H/iOS）'))
          : '')));
      li.append(h('p', 'compare-run-stats',
        '任务 ' + stats.tasksTotal + ' · 测试 ' + stats.testsTotal + ' · 日志 ' + stats.logsTotal +
        ' · 采样 ' + item.metrics.sampleCount + ' 点' +
        (item.metrics.sampleCount ? ' / ' + formatSpan(item.metrics) : '') +
        ' · CPU 均值 ' + formatPercentValue(item.metrics.cpuAvg) + ' / 峰值 ' + formatPercentValue(item.metrics.cpuPeak) +
        ' · 内存峰值 ' + formatMemoryValue(item.metrics.memoryPeak)));
      dom.compareRunList.append(li);
    });

    dom.compareTrendCharts.replaceChildren();
    var cpuSeries = [
      { key: 'cpuAvg', title: 'CPU 均值', shortLabel: '均值', className: 'series-avg', getValue: function (item) { return item.metrics.cpuAvg; } },
      { key: 'cpuPeak', title: 'CPU 峰值', shortLabel: '峰值', className: 'series-peak', getValue: function (item) { return item.metrics.cpuPeak; } }
    ];
    var cpuSvg = buildCompareTrendSvg(data, cpuSeries, {
      title: 'CPU ',
      testid: 'compare-trend-cpu-svg',
      formatTick: function (value) { return core.formatNumber(value, 0) + '%'; },
      formatValue: function (value) { return formatPercentValue(value); },
      scale: { min: 0, max: 100, ticks: [0, 25, 50, 75, 100] }
    });
    var cpuCard = h('article', 'compare-trend-card');
    cpuCard.dataset.testid = 'compare-trend-cpu';
    var cpuHead = h('div', 'compare-trend-head');
    cpuHead.append(h('h4', 'compare-trend-title', 'CPU 趋势（均值 / 峰值，%）'));
    var cpuLegend = h('div', 'compare-trend-legend');
    var legendAvg = h('span', 'trend-legend-item');
    legendAvg.append(h('span', 'trend-legend-dot series-avg'), document.createTextNode('均值'));
    var legendPeak = h('span', 'trend-legend-item');
    legendPeak.append(h('span', 'trend-legend-dot series-peak'), document.createTextNode('峰值'));
    cpuLegend.append(legendAvg, legendPeak);
    cpuHead.append(cpuLegend);
    cpuCard.append(cpuHead);
    cpuCard.append(cpuSvg || h('p', 'compare-trend-empty', '暂无可用 CPU 采样趋势'));
    dom.compareTrendCharts.append(cpuCard);

    var memorySeries = [
      { key: 'memoryPeak', title: '内存峰值', shortLabel: '峰值', className: 'series-memory', getValue: function (item) { return item.metrics.memoryPeak; } }
    ];
    var memorySvg = buildCompareTrendSvg(data, memorySeries, {
      title: '内存 ',
      testid: 'compare-trend-memory-svg',
      formatTick: function (value) { return core.formatNumber(value, 0) + ' MB'; },
      formatValue: function (value) { return formatMemoryValue(value); },
      minStep: 50
    });
    var memoryCard = h('article', 'compare-trend-card');
    memoryCard.dataset.testid = 'compare-trend-memory';
    var memoryHead = h('div', 'compare-trend-head');
    memoryHead.append(h('h4', 'compare-trend-title', '内存峰值趋势（MB）'));
    var memoryLegend = h('div', 'compare-trend-legend');
    var legendMemory = h('span', 'trend-legend-item');
    legendMemory.append(h('span', 'trend-legend-dot series-memory'), document.createTextNode('内存峰值'));
    memoryLegend.append(legendMemory);
    memoryHead.append(memoryLegend);
    memoryCard.append(memoryHead);
    memoryCard.append(memorySvg || h('p', 'compare-trend-empty', '暂无可用内存采样趋势'));
    dom.compareTrendCharts.append(memoryCard);

    dom.compareTrendTableWrap.replaceChildren();
    var table = h('table', 'compare-trend-table-el');
    var thead = h('thead');
    var headRow = h('tr');
    ['运行', '来源', '生成时间（时区）', '采样', 'CPU 均值', 'CPU 峰值', '内存峰值'].forEach(function (label) {
      headRow.append(h('th', '', label));
    });
    thead.append(headRow);
    table.append(thead);
    var tbody = h('tbody');
    data.forEach(function (item) {
      var run = item.run;
      var tr = h('tr');
      tr.dataset.runId = run.id;
      var role = compareRoleLabel(run.id);
      var roleSuffix = role !== '对比运行' && run.title.indexOf(role) === -1 ? '（' + role + '）' : '';
      tr.append(
        h('td', '', '#' + run.index + ' · ' + run.title + roleSuffix),
        h('td', '', run.sourceLabel + ' · ' + (run.originKind === 'builtin' ? '内置' : run.fileName)),
        h('td', '', run.timeDisplay + ' · ' + run.timeZone),
        h('td', '', String(item.metrics.sampleCount) + (item.metrics.sampleCount ? ' 点 / ' + formatSpan(item.metrics) : ' 点')),
        h('td', '', formatPercentValue(item.metrics.cpuAvg)),
        h('td', '', formatPercentValue(item.metrics.cpuPeak)),
        h('td', '', formatMemoryValue(item.metrics.memoryPeak))
      );
      tbody.append(tr);
    });
    table.append(tbody);
    dom.compareTrendTableWrap.append(table);
  }

  function buildCompareSide(label, run, side, role) {
    var wrap = h('div', 'compare-result-side side-' + role);
    var head = h('span', 'compare-side-label', label + ' #' + run.index);
    wrap.append(head);
    if (!side) {
      var missingLabel = role === 'baseline' ? '缺失' : '新增';
      wrap.append(h('span', 'status-pill status-missing', missingLabel), h('span', 'compare-side-missing', '无此测试'));
      return wrap;
    }
    wrap.append(statusPill(side.status, TEST_STATUS_LABELS));
    var duration = formatTestSideDuration(side);
    if (duration !== '—') wrap.append(h('span', 'compare-side-duration', duration));
    if (side.status === 'failed') {
      wrap.append(h('span', 'compare-side-log', '失败日志 ' + (side.logId || '—')));
    }
    return wrap;
  }

  function makeRunViewButton(run, row, role) {
    var side = role === 'baseline' ? row.baseline : row.candidate;
    var roleLabel = role === 'baseline' ? '基线' : '候选';
    var failed = side && side.status === 'failed';
    var label = roleLabel + (failed ? '失败日志' : '测试详情');
    var button = h('button', 'log-action-btn compare-view-run-btn', label);
    button.type = 'button';
    button.dataset.action = 'compare-view-run';
    button.dataset.runId = run.id;
    button.dataset.role = role;
    button.dataset.taskId = row.taskId;
    button.dataset.testId = row.testId;
    button.setAttribute('aria-label', '在' + roleLabel + '运行 #' + run.index + '（' + run.title + '）查看任务 ' +
      row.taskId + ' 测试 ' + row.testId + (failed ? ' 的失败详情与日志' : ' 的测试详情'));
    return button;
  }

  function durationThresholdText(rules) {
    var pct = formatRuleValue(rules.durationSlowerPct);
    var abs = formatRuleValue(rules.durationSlowerAbsMs);
    if (rules.durationSlowerPct === 0 && rules.durationSlowerAbsMs === 0) {
      return '达到阈值（阈值 0：仅正向增长 >0 命中，≥0% 且 ≥0 ms）';
    }
    if (rules.durationSlowerPct === 0) {
      return '达到阈值（正向增长 >0，≥0% 且 ≥' + abs + ' ms）';
    }
    if (rules.durationSlowerAbsMs === 0) {
      return '达到阈值（正向增长 >0，≥' + pct + '% 且 ≥0 ms）';
    }
    return '达到阈值（≥' + pct + '% 且 ≥' + abs + ' ms）';
  }

  function renderCompareResults(result) {
    var comparison = result.comparison;
    var counts = comparison.counts;
    var filtered = result.filteredTests;
    updateCompareCategoryLabels(counts);
    dom.compareCategory.value = state.compare.filters.category;
    dom.compareLine.value = state.compare.filters.line;
    var summary = (filtered.length !== counts.total
      ? '显示 ' + filtered.length + ' / ' + counts.total + ' 项 · '
      : '共 ' + counts.total + ' 项 · ') +
      '退化 ' + counts.regressions + '（新增失败 ' + counts.new_failed + ' · 明显变慢 ' + counts.slower + '）' +
      ' · 持续失败 ' + counts.persistent_failed + ' · 恢复 ' + counts.recovered +
      ' · 新增 ' + counts.added + ' · 缺失 ' + counts.missing +
      ' · 不可比较 ' + counts.non_comparable + ' · 无显著变化 ' + counts.unchanged;
    dom.compareResultSummary.textContent = summary;
    dom.compareResultList.replaceChildren();
    if (!filtered.length) {
      dom.compareResultList.append(buildEmptyState(
        '没有符合筛选条件的对比项',
        '当前类别、线别与关键词组合没有匹配结果；可调整条件或重置对比筛选。',
        { label: '重置对比筛选', action: 'compare-reset-filters' }
      ));
      return;
    }
    var list = h('ul', 'compare-result-ul');
    filtered.forEach(function (row) {
      var item = h('li', 'compare-result-item');
      item.dataset.key = row.key;
      item.dataset.category = row.category;
      item.dataset.taskId = row.taskId;
      item.dataset.testId = row.testId;
      item.dataset.line = row.line;

      var top = h('div', 'compare-result-top');
      top.append(h('span', 'compare-badge cat-' + row.category, row.categoryLabel));
      var chip = h('span', 'line-chip', row.sourceLine === row.line ? row.line : row.sourceLine);
      if (row.sourceLine !== row.line) {
        var alias = h('span', 'line-alias', '→' + row.line);
        chip.append(alias);
        chip.title = row.sourceLine + ' 归入 ' + row.line + ' 线';
      } else {
        chip.title = '线别 ' + row.line;
      }
      top.append(chip);
      var taskPart = h('span', 'compare-result-task');
      taskPart.append(h('strong', '', row.taskId), document.createTextNode(' ' + row.taskTitle));
      var testPart = h('span', 'compare-result-test');
      testPart.append(h('strong', '', row.testId), document.createTextNode(' ' + row.testName));
      top.append(taskPart, testPart);
      item.append(top);

      var sides = h('div', 'compare-result-sides');
      sides.append(buildCompareSide('基线', result.baselineRun, row.baseline, 'baseline'));
      var arrow = h('span', 'compare-side-arrow', '→');
      arrow.setAttribute('aria-hidden', 'true');
      sides.append(arrow);
      sides.append(buildCompareSide('候选', result.candidateRun, row.candidate, 'candidate'));
      item.append(sides);

      var deltaLine = h('div', 'compare-result-delta');
      if (row.durationDeltaMs !== null) {
        var beforeDuration = formatTestSideDuration(row.baseline);
        var afterDuration = formatTestSideDuration(row.candidate);
        var pctText = row.durationDeltaPct !== null
          ? formatSignedNumber(row.durationDeltaPct, 1, '%')
          : '相对变化不适用（基线 0 ms）';
        var text;
        if (row.monitorSession) {
          text = '监控会话时长（仅展示） ' + beforeDuration + ' → ' + afterDuration + ' · ' +
            formatSignedNumber(row.durationDeltaMs, 1, ' ms') + '（' + pctText + '） · 不参与明显变慢判定';
        } else {
          text = '耗时 ' + beforeDuration + ' → ' + afterDuration + ' · ' + formatSignedNumber(row.durationDeltaMs, 1, ' ms') +
            '（' + pctText + '）';
          if (row.category === 'slower') {
            text += ' · ' + durationThresholdText(comparison.rules);
          } else if (row.category === 'unchanged' && row.baseline && row.candidate &&
            row.baseline.status === 'passed' && row.candidate.status === 'passed') {
            if (comparison.rules.durationSlowerPct === 0 && comparison.rules.durationSlowerAbsMs === 0) {
              text += ' · 阈值 0 下需正向增长，持平/下降不触发';
            } else {
              text += ' · 未达变慢阈值';
            }
          }
        }
        deltaLine.textContent = text;
      } else if (!row.baseline || !row.candidate) {
        deltaLine.textContent = '耗时增量：—（仅一侧存在，不计算）';
      } else {
        deltaLine.textContent = '耗时增量：—（基线/候选为跳过或运行中，不参与比较）';
      }
      item.append(deltaLine);
      if (row.note) item.append(h('p', 'compare-result-note', row.note));

      var actions = h('div', 'compare-result-actions');
      if (row.baseline) actions.append(makeRunViewButton(result.baselineRun, row, 'baseline'));
      if (row.candidate) actions.append(makeRunViewButton(result.candidateRun, row, 'candidate'));
      item.append(actions);
      list.append(item);
    });
    dom.compareResultList.append(list);
  }

  function renderCompareDynamic() {
    var runs = state.compare.runs;
    var result = state.compare.result;
    var hasCompare = !!(result && result.baselineRun && result.candidateRun);
    dom.compareBaseline.disabled = runs.length < 2;
    dom.compareCandidate.disabled = runs.length < 2;
    dom.compareSwapBtn.disabled = runs.length < 2;
    dom.compareBaseline.value = state.compare.baselineId || '';
    dom.compareCandidate.value = state.compare.candidateId || '';
    dom.compareEmpty.hidden = hasCompare;
    dom.compareContent.hidden = !hasCompare;
    if (dom.compareLineWOption) {
      var hasWLine = runs.some(function (run) { return run.isW; }) ||
        !!(result && result.comparison.tests.some(function (row) { return row.line === 'W'; }));
      dom.compareLineWOption.hidden = !hasWLine;
    }
    dom.compareCategory.disabled = !hasCompare;
    dom.compareLine.disabled = !hasCompare;
    dom.compareQuery.disabled = !hasCompare;
    dom.compareResetFilters.disabled = !hasCompare;

    if (!hasCompare) {
      dom.compareOrientation.textContent = '—';
      dom.compareConclusion.replaceChildren();
      dom.compareResourceCards.replaceChildren();
      dom.compareRunList.replaceChildren();
      dom.compareTrendCharts.replaceChildren();
      dom.compareTrendTableWrap.replaceChildren();
      dom.compareResultList.replaceChildren();
      dom.compareResultSummary.textContent = '—';
      dom.compareResultScope.textContent = '—';
      updateCompareCategoryLabels(null);
      return;
    }
    var baselineRun = result.baselineRun;
    var candidateRun = result.candidateRun;
    var orientation;
    if (baselineRun.id === candidateRun.id) {
      orientation = '基线 #' + baselineRun.index + ' 与候选相同（所有差值应为 0，请勿据此判断回归）';
    } else if (baselineRun.timeMs <= candidateRun.timeMs) {
      orientation = '基线 #' + baselineRun.index + ' → 候选 #' + candidateRun.index + '（时间正序）';
    } else {
      orientation = '基线 #' + baselineRun.index + ' → 候选 #' + candidateRun.index + '（时间倒序 / 已交换）';
    }
    dom.compareOrientation.textContent = orientation;
    renderCompareConclusion(result);
    renderCompareResources(result);
    renderCompareRunsAndTrends(result);
    renderCompareResults(result);
  }

  function refreshCompareView() {
    recomputeCompareResult();
    renderCompareBanner();
    renderCompareDynamic();
  }

  function applyCompareRunBatch(descriptors) {
    var sorted = descriptors.slice().sort(function (a, b) {
      if (a.timeMs !== b.timeMs) return a.timeMs - b.timeMs;
      return a.inputOrder - b.inputOrder;
    });
    sorted.forEach(function (run, index) {
      run.id = 'run-' + (index + 1);
      run.index = index + 1;
    });
    state.compare.runs = sorted;
    state.compare.baselineId = sorted.length ? sorted[0].id : null;
    state.compare.candidateId = sorted.length > 1 ? sorted[sorted.length - 1].id : (sorted[0] ? sorted[0].id : null);
    state.compare.filters = defaultCompareFilters();
    state.compare.rules = defaultCompareRules();
    state.compare.result = null;
    state.compare.notice = null;
    detachViewerFromCompare();
    recomputeCompareResult();
    syncCompareControls();
    renderCompareBanner();
    renderCompareDynamic();
    renderCompareNotice();
  }

  function restoreBuiltInCompareGroup(options) {
    var opts = options || {};
    state.compare.importSeq += 1;
    if (!Array.isArray(window.W03_COMPARE_RUNS) || window.W03_COMPARE_RUNS.length < 2) {
      setCompareNotice('error', '内置运行组不可用 · 当前对比保持不变',
        [{ path: 'data', message: 'data/compare-runs.js 未加载或运行不足 2 份。' }], 1);
      return false;
    }
    var descriptors = [];
    var errors = [];
    window.W03_COMPARE_RUNS.forEach(function (item, index) {
      var validated = core.validateDataset(item && item.dataset);
      if (!validated.ok) {
        var first = validated.errors[0];
        errors.push({
          path: item && item.file ? item.file : '内置运行 ' + (index + 1),
          message: '数据：' + (first ? first.message : '校验失败')
        });
        return;
      }
      descriptors.push(makeRunDescriptor(validated.dataset, item.file || ('内置运行 ' + (index + 1)), 'builtin', index));
    });
    if (errors.length) {
      setCompareNotice('error', '内置运行组校验失败 · 当前对比保持不变', errors, errors.length);
      return false;
    }
    applyCompareRunBatch(descriptors);
    if (!opts.silent) {
      var items = state.compare.runs.map(function (run) {
        return '#' + run.index + ' ' + run.fileName + ' → ' + run.title + ' · ' + run.timeDisplay;
      });
      setCompareNotice('info', '已恢复内置合成运行组（' + state.compare.runs.length + ' 次运行，仅内存）', items, 0);
      showToast('已恢复内置合成运行组（' + state.compare.runs.length + ' 次）');
    }
    if (opts.openView) {
      setView('compare');
      renderCompareDynamic();
    }
    return true;
  }

  function clearCompareGroup() {
    state.compare.importSeq += 1;
    state.compare.runs = [];
    state.compare.baselineId = null;
    state.compare.candidateId = null;
    state.compare.filters = defaultCompareFilters();
    state.compare.rules = defaultCompareRules();
    state.compare.result = null;
    state.compare.notice = null;
    detachViewerFromCompare();
    recomputeCompareResult();
    syncCompareControls();
    renderCompareBanner();
    renderCompareDynamic();
    setCompareNotice('info', '已清除对比运行组 · 当前工作台保持不变', [], 0);
    showToast('已清除对比运行组');
  }

  async function handleCompareFileSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.compare.importSeq + 1;
    state.compare.importSeq = seq;
    var metas = list.map(function (file) {
      return { name: file.name, size: file.size };
    });
    var basic = core.validateRunBatchMetas(metas);
    if (!basic.ok) {
      if (seq === state.compare.importSeq) {
        setCompareNotice('error', '运行导入失败 · 当前对比未被替换', basic.errors, basic.errorCount);
      }
      return;
    }
    var entries = [];
    var readErrors = [];
    for (var i = 0; i < list.length; i += 1) {
      try {
        var text = await list[i].text();
        entries.push({ name: list[i].name, size: list[i].size, text: text });
      } catch (error) {
        readErrors.push({ path: list[i].name, message: '无法读取本地文件，请重试或检查文件权限。' });
      }
    }
    if (seq !== state.compare.importSeq) return;
    if (readErrors.length) {
      setCompareNotice('error', '运行导入失败 · 当前对比未被替换', readErrors, readErrors.length);
      return;
    }
    var parsed = core.parseRunBatch(entries);
    if (seq !== state.compare.importSeq) return;
    if (!parsed.ok) {
      setCompareNotice('error', '运行导入失败 · 当前对比未被替换', parsed.errors, parsed.errorCount);
      return;
    }
    var descriptors = parsed.entries.map(function (entry, index) {
      return makeRunDescriptor(entry.dataset, entry.name, 'imported', index);
    });
    applyCompareRunBatch(descriptors);
    var noticeItems = state.compare.runs.map(function (run) {
      return '#' + run.index + ' ' + run.fileName + ' → ' + run.title + ' · ' + run.timeDisplay;
    });
    setCompareNotice('info', '已载入 ' + state.compare.runs.length + ' 份运行快照（仅内存，未替换当前工作台）', noticeItems, 0);
    showToast('已载入 ' + state.compare.runs.length + ' 份运行快照（仅内存，不保存）');
  }

  function readCompareRulesFromInputs() {
    var next = Object.assign({}, state.compare.rules);
    var errors = [];
    compareRuleInputs.forEach(function (item) {
      var raw = item.el.value.trim();
      if (raw === '') {
        errors.push(item.label + '不能为空');
        return;
      }
      var value = Number(raw);
      if (!Number.isFinite(value) || value < item.min || value > item.max) {
        errors.push(item.label + '需为 ' + item.min + '–' + item.max + ' 的数字');
        return;
      }
      next[item.key] = value === 0 ? 0 : value;
    });
    if (errors.length) {
      dom.compareRuleError.hidden = false;
      dom.compareRuleError.textContent = '规则未更新：' + errors.join('；') + '。';
      return false;
    }
    dom.compareRuleError.hidden = true;
    dom.compareRuleError.textContent = '';
    state.compare.rules = core.normalizeCompareRules(next);
    refreshCompareView();
    return true;
  }

  function resetCompareRules() {
    state.compare.rules = defaultCompareRules();
    syncCompareRuleInputs();
    refreshCompareView();
  }

  function resetCompareFilters(focusResetButton) {
    state.compare.filters = defaultCompareFilters();
    syncCompareFilterControls();
    refreshCompareView();
    if (focusResetButton) dom.compareResetFilters.focus({ preventScroll: true });
  }

  function swapCompareRuns() {
    if (!state.compare.baselineId || !state.compare.candidateId) return;
    var previousBaseline = state.compare.baselineId;
    state.compare.baselineId = state.compare.candidateId;
    state.compare.candidateId = previousBaseline;
    dom.compareBaseline.value = state.compare.baselineId;
    dom.compareCandidate.value = state.compare.candidateId;
    refreshCompareView();
  }

  function findTestItemNode(testId) {
    var items = dom.taskDetail.querySelectorAll('.test-item');
    for (var i = 0; i < items.length; i += 1) {
      if (items[i].dataset.testId === testId) return items[i];
    }
    return null;
  }

  function openRunFromCompare(runId, taskId, testId) {
    var run = findCompareRun(runId);
    if (!run) {
      setCompareNotice('error', '无法打开运行 · 对比组已变化', [{ path: 'run', message: '未找到选中运行，请重新选择或恢复内置运行组。' }], 1);
      return;
    }
    var dataset = cloneDataset(run.dataset);
    var target = core.locateTestFailure(dataset, taskId, testId);
    if (!target) {
      setCompareNotice('error', '运行中未找到对应测试', [{ path: 'test', message: taskId + ' / ' + testId + ' 不存在于所选运行。' }], 1);
      return;
    }
    var role = compareRoleLabel(run.id);
    var viewerSuffix = run.title.indexOf(role) === -1 ? '（' + role + '）' : '';
    var viewerLabel = '运行 #' + run.index + ' · ' + run.title + viewerSuffix;
    adoptDataset(dataset, { viewer: { kind: 'run', label: viewerLabel, runId: run.id } });
    state.selectedTaskId = taskId;
    state.logScope = 'task';
    state.focusedLogId = null;
    var hasFailureLog = target.test.status === 'failed' && target.failure && target.log;
    if (hasFailureLog) state.focusedLogId = target.log.id;
    renderResults();
    if (hasFailureLog) {
      var logNode = logNodeById.get(target.log.id);
      if (logNode) {
        logNode.scrollIntoView({ block: 'center', inline: 'nearest' });
        logNode.focus({ preventScroll: true });
      }
      showToast('已载入' + viewerLabel + '，定位 ' + taskId + ' / ' + testId + ' 的失败日志 ' + target.log.id);
    } else {
      var testNode = findTestItemNode(testId);
      if (testNode) {
        testNode.scrollIntoView({ block: 'center', inline: 'nearest' });
        testNode.focus({ preventScroll: true });
      }
      showToast('已载入' + viewerLabel + '，查看 ' + taskId + ' / ' + testId + ' 的测试详情');
    }
  }

  function openRunPeakDiagnosis(runId, metric) {
    var run = findCompareRun(runId);
    var normalizedMetric = metric === 'memory' ? 'memory' : 'cpu';
    if (!run) {
      setCompareNotice('error', '无法打开峰值诊断 · 对比组已变化', [{ path: 'run', message: '未找到选中运行，请重新选择或恢复内置运行组。' }], 1);
      return;
    }
    var dataset = cloneDataset(run.dataset);
    var peak = core.findResourcePeak(dataset.resources.samples, normalizedMetric);
    if (!peak) {
      setCompareNotice('error', '该运行没有可用资源采样', [{ path: 'run', message: run.title + ' 无法打开峰值诊断。' }], 1);
      return;
    }
    var role = compareRoleLabel(run.id);
    var viewerSuffix = run.title.indexOf(role) === -1 ? '（' + role + '）' : '';
    var viewerLabel = '运行 #' + run.index + ' · ' + run.title + viewerSuffix;
    adoptDataset(dataset, { viewer: { kind: 'run', label: viewerLabel, runId: run.id } });
    setDiagnosisAnchorFromSample(peak.index, normalizedMetric === 'memory' ? 'peak-memory' : 'peak-cpu', true);
    dom.diagnosisPanel.focus({ preventScroll: true });
    showToast('已载入' + viewerLabel + '，打开' + (normalizedMetric === 'memory' ? '内存' : 'CPU') + '峰值诊断');
  }

  function updateCompareFilterResults() {
    var result = recomputeCompareResult();
    if (!result) {
      refreshCompareView();
      return;
    }
    renderCompareResults(result);
  }

  function clearDebugDom() {
    if (!dom || !dom.debugReportPreview) return;
    dom.debugScopeSummary.textContent = '—';
    dom.debugLimitsList.replaceChildren();
    dom.debugEventSummary.textContent = '—';
    dom.debugEventList.replaceChildren();
    dom.debugEmpty.hidden = true;
    dom.debugDetail.hidden = true;
    dom.debugDetailEmpty.hidden = false;
    dom.debugDetailAlias.textContent = '—';
    dom.debugEventDetail.replaceChildren();
    dom.debugTestFailure.replaceChildren();
    dom.debugAssociatedLog.replaceChildren();
    dom.debugAdjacentLogs.replaceChildren();
    dom.debugSamplesWrap.replaceChildren();
    dom.debugGapInfo.textContent = '';
    dom.debugLinkW02Btn.disabled = true;
    dom.debugLinkNote.textContent = '—';
    dom.debugCategory.value = 'all';
    dom.debugLine.value = 'all';
    dom.debugTask.replaceChildren();
    var allTasks = h('option', '', '全部任务');
    allTasks.value = '';
    dom.debugTask.append(allTasks);
    dom.debugTask.value = '';
    dom.debugReportScope.value = 'single';
    dom.debugReportScopeInfo.textContent = '—';
    dom.debugReportStatus.textContent = '视图已切换 · 等待生成新报告';
    dom.debugDownloadMdBtn.disabled = true;
    dom.debugDownloadJsonBtn.disabled = true;
    dom.debugConclusionList.replaceChildren();
    dom.debugSuggestionList.replaceChildren();
    dom.debugConfidence.textContent = '';
    dom.debugReportPreview.textContent = '';
    dom.debugReportPreview.dataset.reportRevision = '0';
    delete dom.debugReportPreview.dataset.reportKind;
    dom.debugReportJsonPreview.textContent = '';
  }

  function resetDebugStateForDataset() {
    state.debug = createDefaultDebugState();
    clearDebugDom();
  }

  function debugTimeSourceLabel(source) {
    if (source === 'failure_log') return '关联失败日志时间';
    if (source === 'task_updated_at') return '任务更新时间（失败精确时间未知）';
    if (source === 'log') return '日志时间';
    if (source === 'sample') return '采样点时间';
    if (source === 'monitor_metadata') return '监控元数据时间';
    return '元数据时间';
  }

  function debugSignedDelta(ms) {
    if (typeof ms !== 'number' || !Number.isFinite(ms)) return '—';
    var rounded = Math.round(ms);
    if (rounded === 0) return '0 ms（同刻）';
    return (rounded > 0 ? '+' : '') + rounded + ' ms';
  }

  function debugRelationLabel(relation) {
    if (relation === 'same-time') return '同刻';
    if (relation === 'before') return '前序';
    if (relation === 'after') return '后继';
    return relation || '—';
  }

  function debugFilterIsActive(filters) {
    return !!(filters && (filters.category !== 'all' || filters.line !== 'all' || filters.taskId));
  }

  function debugFilterLabelText(filters) {
    var cat = filters.category === 'all' ? '全部类别' : (core.W06_EVENT_LABELS[filters.category] || filters.category);
    var line = filters.line === 'all' ? '全部线别' : (filters.line === 'W' ? 'W 监控' : filters.line);
    var task = '全部任务';
    if (filters.taskId && state.debug.model) {
      var alias = state.debug.model.aliasContext.taskAliasById.get(filters.taskId);
      task = alias || '未映射任务';
    }
    return '类别=' + cat + '，线别=' + line + '，任务=' + task;
  }

  function syncDebugFilterControls(model) {
    var ctx = model.aliasContext;
    var filters = core.normalizeW06Filters(state.debug.filters);
    if (filters.taskId && !ctx.tasksById.has(filters.taskId)) filters.taskId = null;
    state.debug.filters = filters;
    dom.debugCategory.value = filters.category;
    dom.debugLine.value = filters.line;
    dom.debugTask.replaceChildren();
    var allOption = h('option', '', '全部任务');
    allOption.value = '';
    dom.debugTask.append(allOption);
    ctx.tasksSorted.forEach(function (task) {
      var option = h('option', '', (ctx.taskAliasById.get(task.id) || '任务-未知') + ' · ' +
        (task.line === 'W' ? 'W 监控' : task.line) + ' · ' + task.title);
      option.value = task.id;
      dom.debugTask.append(option);
    });
    dom.debugTask.value = filters.taskId || '';
  }

  function debugFilterModelEvents(model, filters) {
    return model.events.filter(function (event) {
      if (filters.category !== 'all' && event.category !== filters.category) return false;
      if (filters.line !== 'all' && event.line !== filters.line) return false;
      if (filters.taskId && event.taskRef !== filters.taskId) return false;
      return true;
    });
  }

  function renderDebugChrome(model, filters, events) {
    dom.debugScopeSummary.textContent = '当前工作台快照：' + model.kindLabel + ' · 来源 ' + model.sourceLabel +
      ' · 时区 ' + model.timezone + ' · 关键事件 ' + events.length + ' / ' + model.events.length +
      ' 条 · 稳定本地别名用于界面与报告关联（不显示原始文件名）';
    dom.debugLimitsList.replaceChildren();
    if (debugFilterIsActive(filters)) {
      dom.debugLimitsList.append(h('li', '', '当前筛选：' + debugFilterLabelText(filters) + '；未纳入被筛除事件，不等同完整快照。'));
    }
    model.dataLimits.forEach(function (item) {
      dom.debugLimitsList.append(h('li', '', item.text));
    });
    var counts = { failure: 0, error_log: 0, warn_log: 0, resource_anomaly: 0, resource_peak: 0, monitor_state: 0 };
    events.forEach(function (event) { counts[event.category] += 1; });
    dom.debugEventSummary.textContent = '显示 ' + events.length + ' / ' + model.events.length +
      ' 条 · 失败 ' + counts.failure + ' · 错误/警告日志 ' + (counts.error_log + counts.warn_log) +
      ' · 阈值命中 ' + counts.resource_anomaly + ' · 资源峰值 ' + counts.resource_peak +
      (counts.monitor_state ? ' · 监控状态 ' + counts.monitor_state : '');
  }

  function renderDebugTimeline(events) {
    dom.debugEventList.replaceChildren();
    var active = debugFilterIsActive(state.debug.filters);
    if (!events.length) {
      dom.debugEmpty.hidden = false;
      dom.debugEmptyTitle.textContent = active ? '当前筛选范围内没有关键事件' : '快照中没有可展示的关键事件';
      dom.debugEmptyCopy.textContent = active
        ? '当前筛选（' + debugFilterLabelText(state.debug.filters) + '）没有匹配事件；重置筛选可查看其他事件，报告将随筛选同步更新。'
        : '快照未包含失败、错误/警告日志或资源采样等关键事件；请查看上方数据限制或切换快照。';
      return;
    }
    dom.debugEmpty.hidden = true;
    events.forEach(function (event) {
      var li = h('li');
      var btn = h('button', 'debug-event-btn');
      btn.type = 'button';
      btn.dataset.eventAlias = event.alias;
      btn.dataset.category = event.category;
      btn.setAttribute('aria-pressed', state.debug.selectedEventAlias === event.alias ? 'true' : 'false');
      var meta = h('div', 'debug-event-meta');
      meta.append(h('span', 'debug-event-alias', event.alias));
      meta.append(h('span', '', event.atLocal));
      meta.append(h('span', '', event.lineLabel));
      var chip = h('span', 'debug-cat-chip', event.categoryLabel);
      chip.dataset.category = event.category;
      meta.append(chip);
      if (event.isPeak) {
        meta.append(h('span', 'debug-flag-chip', event.thresholdStatus === 'hit'
          ? '该指标命中阈值'
          : (event.thresholdStatus === 'below' ? '该指标未命中阈值' : '未设阈值')));
      } else if (event.isAnomaly) {
        meta.append(h('span', 'debug-flag-chip', '阈值命中'));
      }
      if (event.sameTimeCount > 1) meta.append(h('span', 'debug-flag-chip', '同刻 ' + event.sameTimeCount + ' 项'));
      btn.append(meta);
      btn.append(h('p', 'debug-event-desc', event.description));
      var subParts = [];
      if (event.taskAlias) subParts.push('任务 ' + event.taskAlias);
      if (event.testAlias) subParts.push('测试 ' + event.testAlias);
      if (event.failureAlias) subParts.push('失败 ' + event.failureAlias);
      if (event.logAlias) subParts.push('日志 ' + event.logAlias);
      if (event.sampleAlias) subParts.push('采样 ' + event.sampleAlias);
      if (event.timeSource === 'task_updated_at') subParts.push('时间依据：任务更新时间（精度较低）');
      if (subParts.length) btn.append(h('p', 'debug-event-sub', subParts.join(' · ')));
      li.append(btn);
      dom.debugEventList.append(li);
    });
  }

  function renderDebugDetail() {
    var detail = state.debug.detail;
    if (!detail) {
      dom.debugDetailEmpty.hidden = false;
      dom.debugDetail.hidden = true;
      dom.debugDetailAlias.textContent = '—';
      dom.debugLinkW02Btn.disabled = true;
      dom.debugLinkNote.textContent = '—';
      return;
    }
    dom.debugDetailEmpty.hidden = true;
    dom.debugDetail.hidden = false;
    var event = detail.event;
    dom.debugDetailAlias.textContent = event.alias;
    dom.debugEventDetail.replaceChildren();
    dom.debugEventDetail.append(h('p', 'debug-conclusion-title',
      event.alias + ' · ' + event.categoryLabel + ' · ' + event.lineLabel +
      (event.isPeak
        ? ' · 资源峰值（' + (event.thresholdStatus === 'hit'
          ? '该指标命中阈值'
          : (event.thresholdStatus === 'below' ? '该指标未命中阈值' : '未设阈值')) + '）'
        : (event.isAnomaly ? ' · 阈值命中' : ''))));
    dom.debugEventDetail.append(h('p', '', '本地时间：' + event.atLocal + ' · UTC：' + event.at));
    dom.debugEventDetail.append(h('p', '', '时间依据：' + debugTimeSourceLabel(event.timeSource) +
      ' · 时间置信度：' + core.W06_CONFIDENCE_LABELS[event.timeConfidence]));
    dom.debugEventDetail.append(h('p', '', '摘要：' + event.description));
    if (event.isPeak) {
      dom.debugEventDetail.append(h('p', '', '资源峰值阈值状态：' + event.thresholdBasis +
        (event.thresholdHit ? '，对应资源阈值命中事件' : '；普通峰值不据此判为异常')));
    }
    if (detail.sameTimeEvents.length > 1) {
      dom.debugEventDetail.append(h('p', '', '同刻事件（' + detail.sameTimeEvents.length + ' 项）：' +
        detail.sameTimeEvents.map(function (item) { return item.alias; }).join('、') +
        '（按时间、类别与稳定次序排列）'));
    }
    dom.debugEventDetail.append(h('p', '', '当前选中事件变化会同步更新下方自动报告预览与下载内容。'));

    dom.debugTestFailure.replaceChildren();
    if (detail.task || detail.test || detail.failure) {
      if (detail.task) {
        var taskCard = h('div', 'debug-raw-card');
        taskCard.append(h('p', '', '任务别名：' + (detail.task.alias || '—') + ' · 线别：' + detail.task.line +
          ' · 状态：' + detail.task.status + ' · 更新时间：' + detail.task.rawUpdatedAt));
        taskCard.append(h('p', 'debug-raw-label', '原始任务标题（仅本地界面显示，不进入报告）'));
        taskCard.append(h('p', '', detail.task.rawTitle));
        dom.debugTestFailure.append(taskCard);
      }
      if (detail.test) {
        var testCard = h('div', 'debug-raw-card');
        testCard.append(h('p', '', '测试别名：' + detail.test.alias + ' · 状态：' + detail.test.status +
          ' · 耗时：' + detail.test.durationMs + ' ms'));
        testCard.append(h('p', 'debug-raw-label', '原始测试名 / 摘要（仅本地界面显示，不进入报告）'));
        testCard.append(h('p', '', detail.test.rawName + ' · ' + detail.test.rawSummary));
        dom.debugTestFailure.append(testCard);
      }
      if (detail.failure) {
        var failureCard = h('div', 'debug-raw-card');
        failureCard.append(h('p', '', '失败记录别名：' + detail.failure.alias + ' · 关联日志：' +
          (detail.failure.logAlias || '—')));
        failureCard.append(h('p', 'debug-raw-label', '原始失败原因 / 位置（仅本地界面显示，不进入报告）'));
        failureCard.append(h('p', '', detail.failure.rawReason));
        failureCard.append(h('p', '', detail.failure.rawLocation));
        dom.debugTestFailure.append(failureCard);
      }
    } else {
      dom.debugTestFailure.append(h('p', 'debug-raw-card', '该事件没有关联测试或失败记录（资源/监控类事件）。'));
    }

    dom.debugAssociatedLog.replaceChildren();
    if (detail.associatedLog) {
      var log = detail.associatedLog;
      var logCard = h('div', 'debug-raw-card');
      logCard.append(h('p', '', '关联日志别名：' + log.alias + ' · 级别：' + log.level + ' · ' + log.atLocal +
        ' · 时间差：' + debugSignedDelta(log.deltaMs)));
      logCard.append(h('p', 'debug-raw-label', '原始日志消息 / 位置（仅本地界面显示，不进入报告）'));
      logCard.append(h('p', '', log.rawMessage));
      if (log.rawLocation) logCard.append(h('p', '', log.rawLocation));
      dom.debugAssociatedLog.append(logCard);
    } else {
      dom.debugAssociatedLog.append(h('p', 'debug-raw-card', '无直接关联日志。'));
    }
    dom.debugAdjacentLogs.replaceChildren();
    if (detail.adjacentLogs.length) {
      detail.adjacentLogs.forEach(function (item) {
        var li = h('li', 'debug-log-item');
        li.append(h('p', 'debug-log-meta', item.alias + ' · 级别 ' + item.level + ' · ' + item.atLocal +
          ' · 时间差 ' + debugSignedDelta(item.deltaMs) + '（' + debugRelationLabel(item.relation) + '）' +
          (item.taskAlias ? ' · 任务 ' + item.taskAlias : '') + (item.testAlias ? ' / 测试 ' + item.testAlias : '')));
        li.append(h('p', '', item.rawMessage));
        if (item.rawLocation) li.append(h('p', 'debug-raw-label', item.rawLocation));
        dom.debugAdjacentLogs.append(li);
      });
    } else {
      dom.debugAdjacentLogs.append(h('li', 'debug-log-item', '无可用相邻日志（可能为空、被截断或筛选排除）。'));
    }

    dom.debugSamplesWrap.replaceChildren();
    if (detail.nearbySamples.length) {
      var table = h('table', 'debug-sample-table');
      var thead = h('thead');
      var headRow = h('tr');
      ['采样别名', '时间', '时间差', 'CPU %', 'RSS MB', '标记'].forEach(function (label) {
        headRow.append(h('th', '', label));
      });
      thead.append(headRow);
      var tbody = h('tbody');
      detail.nearbySamples.forEach(function (sample) {
        var row = h('tr');
        row.append(h('td', '', sample.alias));
        row.append(h('td', '', sample.atLocal));
        row.append(h('td', '', debugSignedDelta(sample.deltaMs)));
        row.append(h('td', '', core.formatNumber(sample.cpuPct, 4)));
        row.append(h('td', '', core.formatNumber(sample.memoryMB, 2)));
        var flags = [];
        if (sample.cpuThresholdHit) flags.push('CPU 命中阈值');
        if (sample.memoryThresholdHit) flags.push('内存命中阈值');
        if (sample.isCpuPeak) flags.push('CPU 峰值');
        if (sample.isMemoryPeak) flags.push('内存峰值');
        if (!flags.length) flags.push('普通采样');
        row.append(h('td', '', flags.join(' / ')));
        tbody.append(row);
      });
      table.append(thead, tbody);
      dom.debugSamplesWrap.append(table);
    } else {
      dom.debugSamplesWrap.append(h('p', 'debug-raw-card', '无附近 CPU/RSS 资源采样；不能评估资源峰值、阈值命中或采样缺口。'));
    }
    var gapText = detail.gapNote;
    if (detail.containingGap) {
      gapText += ' 当前事件位于采样缺口内：' + detail.containingGap.startAt + '–' + detail.containingGap.endAt +
        '（间隔 ' + detail.containingGap.gapMs + ' ms，估算缺失约 ' + detail.containingGap.missingEstimate + ' 点）。';
    }
    if (detail.gaps.length) {
      gapText += ' 快照内共检测到 ' + detail.gaps.length + ' 处采样缺口（明细见报告与 JSON）。';
    }
    dom.debugGapInfo.textContent = gapText;
    var link = detail.link;
    var linkable = (link.kind === 'failure' && link.taskId && link.failureId) ||
      (link.kind === 'log' && link.logId) ||
      (link.kind === 'sample' && link.sampleIndex !== null);
    dom.debugLinkW02Btn.disabled = !linkable;
    if (link.kind === 'failure') {
      dom.debugLinkNote.textContent = '将返回工作台、定位关联失败日志并打开 W02 联合诊断时间窗。';
    } else if (link.kind === 'log') {
      dom.debugLinkNote.textContent = '将返回工作台、选中关联日志并打开 W02 联合诊断时间窗。';
    } else if (link.kind === 'sample') {
      dom.debugLinkNote.textContent = '将返回工作台并打开对应采样点的 W02 联合诊断时间窗。';
    } else {
      dom.debugLinkNote.textContent = '当前事件缺少可定位日志/采样引用，无法直接打开 W02。';
    }
  }

  function syncDebugReportScopeControls() {
    var hasCompare = !!(state.compare.result && state.compare.result.baselineRun && state.compare.result.candidateRun);
    var option = dom.debugReportScope.querySelector('option[value="comparison"]');
    if (option) option.disabled = !hasCompare;
    if (state.debug.reportScope === 'comparison' && !hasCompare) state.debug.reportScope = 'single';
    dom.debugReportScope.value = state.debug.reportScope;
    if (state.debug.reportScope === 'comparison' && hasCompare) {
      var result = state.compare.result;
      var baseAlias = '运行-' + String(result.baselineRun.index).padStart(2, '0');
      var candAlias = '运行-' + String(result.candidateRun.index).padStart(2, '0');
      dom.debugReportScopeInfo.textContent = 'W03 当前选中：基线 ' + baseAlias + ' → 候选 ' + candAlias +
        '；报告覆盖完整选中对比（不随 W03 列表筛选裁剪），不混入无关默认运行。';
    } else if (hasCompare) {
      var currentBase = '运行-' + String(state.compare.result.baselineRun.index).padStart(2, '0');
      var currentCand = '运行-' + String(state.compare.result.candidateRun.index).padStart(2, '0');
      dom.debugReportScopeInfo.textContent = '当前为单份快照报告：只使用工作台当前快照，不混入 W03 运行组（当前可用对比：' +
        currentBase + ' → ' + currentCand + '）。';
    } else {
      dom.debugReportScopeInfo.textContent = '当前 W03 对比组没有可用的基线/候选运行，仅生成当前单份快照报告。';
    }
  }

  function renderDebugConclusionCards(report) {
    dom.debugConclusionList.replaceChildren();
    report.conclusions.forEach(function (item) {
      var card = h('article', 'debug-conclusion-card');
      card.dataset.severity = item.severity;
      card.append(h('p', 'debug-conclusion-title', item.id + ' · ' + item.title + ' · 置信度 ' + item.confidenceLabel));
      card.append(h('p', 'debug-conclusion-body', item.detail));
      card.append(h('p', 'debug-conclusion-refs', '证据引用：' + (item.evidenceRefs.length ? item.evidenceRefs.join('、') : '—')));
      dom.debugConclusionList.append(card);
    });
    dom.debugSuggestionList.replaceChildren();
    report.suggestions.forEach(function (item) {
      var node = h('p', 'debug-suggestion-item', item.id + ' · ' + item.text + '（依据：' +
        (item.basedOn.length ? item.basedOn.join('、') : '—') + '；置信度：' + item.confidenceLabel + '）');
      dom.debugSuggestionList.append(node);
    });
    dom.debugConfidence.textContent = '总体置信度：' + report.confidence.label + '（' + report.confidence.level + '）· ' +
      report.confidence.boundary;
  }

  function renderDebugReport() {
    if (!state.data || !dom.debugReportPreview) return;
    syncDebugReportScopeControls();
    var report = null;
    var hasCompare = !!(state.compare.result && state.compare.result.baselineRun && state.compare.result.candidateRun);
    if (state.debug.reportScope === 'comparison' && hasCompare) {
      var selected = state.compare.result;
      report = core.buildW06ComparisonReport(selected.baselineRun.dataset, selected.candidateRun.dataset, {
        baselineAlias: '运行-' + String(selected.baselineRun.index).padStart(2, '0'),
        candidateAlias: '运行-' + String(selected.candidateRun.index).padStart(2, '0'),
        rules: state.compare.rules
      });
    } else {
      report = core.buildW06SingleReport(state.data, {
        filters: state.debug.filters,
        selectedEventAlias: state.debug.selectedEventAlias
      });
    }
    if (!report) {
      clearDebugDom();
      dom.debugReportStatus.textContent = '报告不可用 · 请重新打开调试视图';
      return;
    }
    var markdown = core.renderW06Markdown(report);
    var json = core.serializeW06ReportJson(report);
    state.debug.report = report;
    state.debug.reportMarkdown = markdown;
    state.debug.reportJson = json;
    state.debug.reportRevision += 1;
    state.debug.stale = false;
    dom.debugReportPreview.textContent = markdown;
    dom.debugReportJsonPreview.textContent = json;
    dom.debugReportPreview.dataset.reportRevision = String(state.debug.reportRevision);
    dom.debugReportPreview.dataset.reportKind = report.kind;
    dom.debugReportStatus.textContent = '已更新 · ' + (report.kind === 'comparison' ? 'W03 基线→候选对比' : '当前单份快照') +
      ' · 结论 ' + report.conclusions.length + ' · 建议 ' + report.suggestions.length +
      ' · 格式 ' + report.formatVersion + ' · 修订 ' + state.debug.reportRevision;
    dom.debugDownloadMdBtn.disabled = false;
    dom.debugDownloadJsonBtn.disabled = false;
    renderDebugConclusionCards(report);
  }

  function renderDebugFilteredView() {
    var model = state.debug.model;
    if (!model) return;
    var filters = core.normalizeW06Filters(state.debug.filters);
    state.debug.filters = filters;
    var events = debugFilterModelEvents(model, filters);
    var stillVisible = events.some(function (event) {
      return event.alias === state.debug.selectedEventAlias;
    });
    if (!stillVisible) {
      state.debug.selectedEventAlias = events.length ? events[0].alias : null;
    }
    renderDebugChrome(model, filters, events);
    renderDebugTimeline(events);
    if (state.debug.selectedEventAlias) {
      state.debug.detail = core.getW06EventDetail(state.data, state.debug.selectedEventAlias, model);
    } else {
      state.debug.detail = null;
    }
    renderDebugDetail();
    renderDebugReport();
  }

  function refreshDebugView() {
    if (!state.data) return;
    state.debug.model = core.buildW06DebugModel(state.data);
    syncDebugFilterControls(state.debug.model);
    renderDebugFilteredView();
  }

  function openDebugView() {
    if (!state.data) return;
    setView('debug');
    refreshDebugView();
    dom.debugPanel.focus({ preventScroll: true });
  }

  function closeDebugView() {
    setView('workbench');
    if (dom.debugOpenBtn && !dom.debugOpenBtn.hidden) dom.debugOpenBtn.focus({ preventScroll: true });
    else if (dom.debugOpenTopBtn) dom.debugOpenTopBtn.focus({ preventScroll: true });
  }

  function selectDebugEvent(alias) {
    if (!state.debug.model || !state.data) return;
    var event = core.getW06EventDetail(state.data, alias, state.debug.model);
    if (!event) return;
    state.debug.selectedEventAlias = alias;
    state.debug.detail = event;
    Array.prototype.forEach.call(dom.debugEventList.querySelectorAll('.debug-event-btn'), function (button) {
      button.setAttribute('aria-pressed', button.dataset.eventAlias === alias ? 'true' : 'false');
    });
    renderDebugDetail();
    renderDebugReport();
  }

  function resetDebugFilters(focusReset) {
    state.debug.filters = { category: 'all', line: 'all', taskId: null };
    state.debug.selectedEventAlias = null;
    syncDebugFilterControls(state.debug.model);
    renderDebugFilteredView();
    if (focusReset) {
      dom.debugResetFilters.focus({ preventScroll: true });
    }
  }

  function openDebugW02Link() {
    var detail = state.debug.detail;
    if (!detail || !state.data) return;
    var link = detail.link;
    if (link.kind === 'failure' && link.taskId && link.failureId) {
      setView('workbench');
      locateLog(link.taskId, link.failureId);
      diagnoseFailure(link.taskId, link.failureId);
      if (!dom.diagnosisPanel.hidden) dom.diagnosisPanel.focus({ preventScroll: true });
      showToast('已从 W06 返回工作台，定位失败日志并打开 W02 联合诊断');
      return;
    }
    if (link.kind === 'log' && link.logId) {
      var log = findLogById(link.logId);
      if (!log) {
        showToast('未找到关联日志，无法打开 W02 联合诊断');
        return;
      }
      setView('workbench');
      var visible = core.filterTasks(state.data, state.filters);
      var targetVisible = visible.some(function (task) { return task.id === log.taskId; });
      if (!targetVisible) clearTaskFiltersState();
      state.selectedTaskId = log.taskId;
      state.logScope = 'task';
      state.focusedLogId = log.id;
      renderResults();
      setDiagnosisAnchorFromLog(log.id, true);
      if (!dom.diagnosisPanel.hidden) dom.diagnosisPanel.focus({ preventScroll: true });
      showToast('已从 W06 返回工作台，定位日志并打开 W02 联合诊断');
      return;
    }
    if (link.kind === 'sample' && link.sampleIndex !== null) {
      setView('workbench');
      var source = detail.event.category === 'resource_peak'
        ? (link.metric === 'memory' ? 'peak-memory' : 'peak-cpu')
        : 'sample-table';
      setDiagnosisAnchorFromSample(link.sampleIndex, source, true);
      if (!dom.diagnosisPanel.hidden) dom.diagnosisPanel.focus({ preventScroll: true });
      showToast('已从 W06 返回工作台，打开对应采样点的 W02 联合诊断');
    }
  }

  function triggerDebugDownload(format) {
    if (!state.debug.report || !state.debug.reportMarkdown || !state.debug.reportJson) return;
    var isJson = format === 'json';
    var text = isJson ? state.debug.reportJson : state.debug.reportMarkdown;
    var names = core.getW06ReportFileNames(state.debug.report.kind);
    var filename = isJson ? names.json : names.markdown;
    var blob = new Blob([text], { type: isJson ? 'application/json;charset=utf-8' : 'text/markdown;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.rel = 'noopener';
    document.body.append(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    showToast('已由你主动导出脱敏报告：' + filename);
  }

  function markDebugReportStale() {
    if (!dom || !dom.debugReportPreview) return;
    state.debug.report = null;
    state.debug.reportMarkdown = '';
    state.debug.reportJson = '';
    state.debug.reportRevision += 1;
    state.debug.stale = true;
    dom.debugReportPreview.textContent = '';
    dom.debugReportJsonPreview.textContent = '';
    dom.debugReportPreview.dataset.reportRevision = String(state.debug.reportRevision);
    dom.debugReportStatus.textContent = '视图已变化 · 旧结论已废弃，重新打开调试视图后生成新报告';
    dom.debugDownloadMdBtn.disabled = true;
    dom.debugDownloadJsonBtn.disabled = true;
    dom.debugConclusionList.replaceChildren();
    dom.debugSuggestionList.replaceChildren();
    dom.debugConfidence.textContent = '';
    dom.debugReportScopeInfo.textContent = '—';
  }

  function handleCompareChangedForDebug() {
    if (!dom || !dom.debugReportPreview || !state.data) return;
    if (state.view === 'debug') {
      renderDebugReport();
    } else {
      markDebugReportStale();
    }
  }

  function w07LineLabel(line) {
    return (core.W07_LINE_LABELS && core.W07_LINE_LABELS[line]) || line;
  }

  function w07Badge(text, kind) {
    var badge = h('span', 'w07-badge', text);
    badge.dataset.kind = kind || 'not-run';
    return badge;
  }

  function w07ShortHash(hash) {
    return typeof hash === 'string' && hash.length >= 12 ? hash.slice(0, 12) : '未提供';
  }

  function w07FormatMs(value) {
    return typeof value === 'number' && Number.isFinite(value) ? core.w07FormatDurationMs(value) : '—';
  }

  function w07FormatLineDuration(side) {
    if (!side) return '—';
    if (side.durationMs === null || side.durationMs === undefined ||
        side.status === 'not-run' || side.sourceType === 'unavailable') {
      return '未运行';
    }
    return w07FormatMs(side.durationMs);
  }

  function w07FormatTests(tests) {
    if (!tests) return '—';
    return '共 ' + tests.total + '（' + tests.passed + ' 通过 / ' + tests.failed + ' 失败 / ' + tests.skipped + ' 跳过）';
  }

  function w07FormatResourceText(resource) {
    if (!resource) return '资源不可用（未提供）';
    if (!resource.available) return '资源不可用：' + (resource.reason || '未采集');
    var s = resource.summary;
    if (!s) return '资源不可用：未提供摘要';
    return 'CPU 均值 ' + core.formatNumber(s.cpuAvgPct, 2) + '%（' + resource.logicalCpus +
      ' 核容量份额）· 内存峰值 ' + core.formatNumber(s.memoryPeakMB, 2) + ' MB · CPU 时间 ' +
      core.formatNumber(s.cpuTimeMs, 0) + ' ms（目标进程树 rusage 摘要）';
  }

  function w07GapText(code) {
    return (core.W07_GAP_LABELS && core.W07_GAP_LABELS[code]) || '已记录协议缺口';
  }

  function w07SelectedEntry() {
    var list = state.w07.receipts;
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].id === state.w07.selectedRunId) return list[i];
    }
    return list.length ? list[0] : null;
  }

  function w07FindEntry(id) {
    var list = state.w07.receipts;
    for (var i = 0; i < list.length; i += 1) {
      if (list[i].id === id) return list[i];
    }
    return null;
  }

  function w07PlaceholderObservability() {
    var lines = core.W07_LINES.map(function (line) {
      var primary = core.W07_PRIMARY_LINES.indexOf(line) !== -1;
      var isVtd = line === 'V' || line === 'T' || line === 'D';
      var label;
      var causeLabel;
      var gaps;
      if (primary) {
        label = '尚未导入本轮回执';
        causeLabel = '未运行';
        gaps = ['missing-line'];
      } else if (isVtd) {
        label = '未接入实际生产者';
        causeLabel = '无实际生产者接入';
        gaps = ['not-integrated'];
      } else {
        label = 'W 工作台适配层（非观测工程线）';
        causeLabel = 'W 为观测层自身';
        gaps = ['w-self'];
      }
      return {
        line: line,
        lineLabel: w07LineLabel(line),
        present: false,
        isPrimary: primary,
        isSynthetic: false,
        isReal: false,
        observed: false,
        sourceType: 'unavailable',
        sourceLabel: '未载入回执',
        targetId: (core.W07_LINE_ID_PREFIX[line] || 'X-') + 'PENDING',
        targetLabel: label,
        status: 'not-run',
        statusLabel: core.W07_STATUS_LABELS['not-run'],
        cause: primary ? 'target-missing' : 'not-integrated',
        causeLabel: causeLabel,
        profile: null,
        durationMs: 0,
        version: null,
        tests: { total: 0, passed: 0, failed: 0, skipped: 0 },
        resource: { available: false, reason: '尚未载入回执', summary: null },
        resourceAvailable: false,
        gaps: gaps.map(function (code) { return { code: code, text: w07GapText(code) }; })
      };
    });
    return {
      coverage: lines,
      anomalies: [],
      gaps: lines.reduce(function (acc, item) {
        item.gaps.forEach(function (gap) { acc.push({ line: item.line, code: gap.code, text: w07GapText(gap.code) }); });
        return acc;
      }, []),
      summary: {
        linesExpected: 8, linesPresent: 0, primaryExpected: 4, primaryObserved: 0, primaryPassed: 0,
        realObserved: 0, syntheticObserved: 0, unavailableLines: 8, missingLines: 0,
        testsTotal: 0, testsPassed: 0, testsFailed: 0, testsSkipped: 0,
        gapsCount: 0, anomaliesCount: 0, coverageStatus: 'empty'
      }
    };
  }

  function w07SetAlert(message) {
    if (!dom.w07Alert) return;
    if (!message) {
      dom.w07Alert.hidden = true;
      dom.w07AlertText.textContent = '';
    } else {
      dom.w07AlertText.textContent = message;
      dom.w07Alert.hidden = false;
    }
  }

  function w07SetStatus(message) {
    if (dom.w07Status) dom.w07Status.textContent = message || '—';
  }

  function w07SummaryCard(label, value, note) {
    var card = h('article', 'w07-summary-card');
    card.append(h('p', 'w07-summary-label', label), h('p', 'w07-summary-value', value));
    if (note) card.append(h('p', 'w07-meta-line', note));
    return card;
  }

  function renderW07Coverage() {
    var entry = w07SelectedEntry();
    var obs = entry ? entry.obs : w07PlaceholderObservability();
    var summary = obs.summary;
    var sourceText = entry ? obs.sourceLabel : '尚未载入回执';
    dom.w07CoverageChip.textContent = entry
      ? (sourceText + ' · ' + (summary.coverageStatus === 'complete' ? '内置主覆盖完整（仅目标套件）'
        : (summary.coverageStatus === 'synthetic-only' ? '合成协议示例（非实测）'
          : (summary.coverageStatus === 'external-protocol' ? '外部脱敏协议（非内置采集）'
            : (summary.coverageStatus === 'incomplete' ? '内置主覆盖不完整' : '存在异常/缺口')))))
      : '尚未载入回执· V/T/D 未接入';
    dom.w07SummaryGrid.replaceChildren();
    dom.w07SummaryGrid.append(
      w07SummaryCard('主覆盖内置通过', summary.primaryPassed + ' / ' + summary.primaryExpected, 'A / R / H / iOS 内置适配器'),
      w07SummaryCard('主覆盖已观测', summary.primaryObserved + ' / ' + summary.primaryExpected, '含外部协议/合成时单列'),
      w07SummaryCard('已观测来源', '内置 ' + (summary.builtinObserved || 0) + ' · 外部协议 ' +
        (summary.externalProtocolObserved || 0) + ' · 合成 ' + summary.syntheticObserved, '外部协议不代表内置采集'),
      w07SummaryCard('缺口 / 异常提示', summary.gapsCount + ' / ' + summary.anomaliesCount, '未运行与不可用明确列出')
    );
    dom.w07CoverageGrid.replaceChildren();
    obs.coverage.forEach(function (item) {
      var card = h('article', 'w07-line-card');
      card.dataset.line = item.line;
      card.dataset.status = item.status;
      card.dataset.synthetic = item.isSynthetic ? 'true' : 'false';
      card.dataset.attribution = item.attribution || 'unavailable';
      var head = h('div', 'w07-line-card-head');
      head.append(h('span', 'w07-line-key', item.lineLabel));
      var badges = h('span', 'w07-line-card-badges');
      badges.append(w07Badge(item.statusLabel, item.status));
      if (entry && item.sourceType === 'synthetic') badges.append(w07Badge('合成示例', 'synthetic'));
      if (entry && item.attribution === 'external-protocol') badges.append(w07Badge('外部协议', 'incomplete'));
      if (entry && item.attribution === 'built-in-adapter') badges.append(w07Badge('内置适配器', 'passed'));
      if (item.sourceLine && item.sourceLine !== item.line) badges.append(w07Badge(item.sourceLine + '→' + item.line, 'not-run'));
      head.append(badges);
      card.append(head);
      card.append(h('p', null, item.targetLabel));
      card.append(h('p', 'w07-line-target', item.targetId + ' · ' + item.sourceLabel));
      card.append(h('p', 'w07-meta-line', '状态：' + item.statusLabel + '（' + item.causeLabel + '）'));
      if (item.observed) {
        card.append(h('p', 'w07-meta-line', '测试：' + w07FormatTests(item.tests) + ' · 耗时 ' + w07FormatMs(item.durationMs)));
        card.append(h('p', 'w07-meta-line', '版本：' + (item.version ? w07ShortHash(item.version.targetHash) : '未提供')));
        card.append(h('p', 'w07-meta-line', w07FormatResourceText(item.resource)));
      } else {
        card.append(h('p', 'w07-meta-line', '无测试结果；不显示为通过'));
      }
      if (item.gaps && item.gaps.length) {
        var gapList = h('ul', 'w07-gap-list');
        item.gaps.forEach(function (gap) {
          gapList.append(h('li', null, gap.code + ' · ' + w07GapText(gap.code)));
        });
        card.append(gapList);
      }
      dom.w07CoverageGrid.append(card);
    });
    dom.w07AnomalyList.replaceChildren();
    if (!entry) {
      [
        '尚未导入实测回执：A / R / H / iOS 为未运行占位，不显示通过。',
        'V / T / D 无实际生产者接入：仅提供显式本地脱敏 JSON 协议与合成示例，不冒充实测。',
        'W 为 W 侧适配器与观测层自身，不作为被验收工程线实测。'
      ].forEach(function (text) {
        var li = h('li', null, text);
        li.dataset.severity = 'info';
        dom.w07AnomalyList.append(li);
      });
    } else {
      obs.anomalies.forEach(function (item) {
        var li = h('li', null, item.text);
        li.dataset.severity = item.severity;
        li.dataset.code = item.code;
        dom.w07AnomalyList.append(li);
      });
      var shownGaps = obs.gaps.slice(0, 8);
      shownGaps.forEach(function (gap) {
        var li = h('li', null, '缺口 · ' + w07LineLabel(gap.line) + ' · ' + gap.code + '：' + gap.text);
        li.dataset.severity = 'info';
        dom.w07AnomalyList.append(li);
      });
      if (obs.gaps.length > shownGaps.length) {
        var more = h('li', null, '另有 ' + (obs.gaps.length - shownGaps.length) + ' 项缺口详见线路卡片与对比报告');
        more.dataset.severity = 'info';
        dom.w07AnomalyList.append(more);
      }
    }
  }

  function w07TaskLogData(entry) {
    var tasksById = {};
    var logsByTask = {};
    if (entry && entry.receipt) {
      entry.receipt.tasks.forEach(function (task) { tasksById[task.id] = task; });
      entry.receipt.logs.forEach(function (log) {
        if (!logsByTask[log.taskId]) logsByTask[log.taskId] = [];
        logsByTask[log.taskId].push(log);
      });
    }
    return { tasksById: tasksById, logsByTask: logsByTask };
  }

  function w07LineMatchesQuery(item, task, logs, query) {
    if (!query) return true;
    var parts = [
      item.line, item.lineLabel, item.targetId, item.targetLabel, item.sourceLabel,
      item.status, item.statusLabel, item.cause, item.causeLabel
    ];
    if (task) {
      parts.push(task.id, task.title, task.summary, task.status);
      (task.tests || []).forEach(function (test) { parts.push(test.id, test.name, test.status); });
    }
    (logs || []).forEach(function (log) { parts.push(log.id, log.level, log.message); });
    return parts.join(' ').toLowerCase().indexOf(query) !== -1;
  }

  function renderW07Filtered() {
    var entry = w07SelectedEntry();
    var obs = entry ? entry.obs : w07PlaceholderObservability();
    var filter = state.w07.filter;
    var data = w07TaskLogData(entry);
    var matched = obs.coverage.filter(function (item) {
      if (filter.line !== 'all' && item.line !== filter.line) return false;
      if (filter.status !== 'all' && item.status !== filter.status) return false;
      var task = data.tasksById[item.targetId] || null;
      var logs = data.logsByTask[item.targetId] || [];
      return w07LineMatchesQuery(item, task, logs, filter.query);
    });
    var taskCount = 0;
    var logCount = 0;
    var observedLogCount = 0;
    var matchedObserved = 0;
    dom.w07ObservationList.replaceChildren();
    dom.w07TaskLogList.replaceChildren();
    matched.forEach(function (item) {
      var obsItem = h('article', 'w07-obs-item');
      obsItem.dataset.line = item.line;
      obsItem.dataset.status = item.status;
      var head = h('h4');
      head.append(h('span', null, item.lineLabel + ' · ' + item.targetId));
      head.append(w07Badge(item.statusLabel, item.status));
      if (entry && item.sourceType === 'synthetic') head.append(w07Badge('合成示例', 'synthetic'));
      if (entry && item.attribution === 'external-protocol') head.append(w07Badge('外部协议', 'incomplete'));
      if (entry && item.attribution === 'built-in-adapter') head.append(w07Badge('内置适配器', 'passed'));
      if (entry && item.isPrimary) head.append(w07Badge('主覆盖', 'not-run'));
      obsItem.append(head);
      obsItem.append(h('p', null, item.targetLabel));
      obsItem.append(h('p', 'w07-meta-line', item.sourceLabel + ' · ' + item.causeLabel +
        (item.observed ? ' · 测试 ' + w07FormatTests(item.tests) + ' · 耗时 ' + w07FormatMs(item.durationMs) : ' · 无测试结果')));
      if (item.observed) obsItem.append(h('p', 'w07-meta-line', w07FormatResourceText(item.resource)));
      obsItem.append(h('p', 'w07-meta-line', '版本指纹：' + (item.version ? w07ShortHash(item.version.targetHash) : '未提供') +
        ' · 缺口：' + ((item.gaps || []).map(function (gap) { return gap.code; }).join('、') || '无')));
      if (item.observed) matchedObserved += 1;
      if (entry) {
        var lineButton = h('button', 'text-btn', '在 W01 查看该线');
        lineButton.type = 'button';
        lineButton.dataset.action = 'w07-open-line';
        lineButton.dataset.line = item.line;
        obsItem.append(lineButton);
      }
      dom.w07ObservationList.append(obsItem);
      var task = data.tasksById[item.targetId];
      if (task) {
        taskCount += 1;
        var card = h('article', 'w07-task-card');
        card.dataset.taskId = task.id;
        var taskHead = h('h4');
        taskHead.append(h('span', null, item.lineLabel + ' · ' + task.id));
        taskHead.append(w07Badge(TASK_STATUS_LABELS[task.status] || task.status, task.status === 'passed' ? 'passed' : (task.status === 'failed' ? 'failed' : 'not-run')));
        card.append(taskHead);
        card.append(h('p', null, task.title));
        card.append(h('p', 'w07-meta-line', '任务：' + task.summary));
        if (task.tests && task.tests.length) {
          var testList = h('ul', 'w07-test-list');
          task.tests.forEach(function (test) {
            var li = h('li');
            li.dataset.testId = test.id;
            li.dataset.status = test.status;
            li.append(h('span', 'w07-test-id', test.id));
            li.append(w07Badge(TEST_STATUS_LABELS[test.status] || test.status, test.status === 'passed' ? 'passed' : (test.status === 'failed' ? 'failed' : 'not-run')));
            li.append(h('span', 'w07-meta-line', w07FormatMs(test.durationMs)));
            testList.append(li);
          });
          card.append(testList);
        } else {
          card.append(h('p', 'w07-meta-line', '此目标没有测试结果（未运行/无测试/不完整）。'));
        }
        var logs = data.logsByTask[task.id] || [];
        if (logs.length) {
          var logList = h('div', 'w07-log-list');
          logs.forEach(function (log) {
            if (item.observed) {
              logCount += 1;
              observedLogCount += 1;
            }
            var logItem = h('div', 'w07-log-item');
            logItem.dataset.logId = log.id;
            logItem.dataset.level = log.level;
            var logHead = h('div', 'w07-log-line');
            logHead.append(h('span', 'w07-log-id', log.id));
            logHead.append(w07Badge(LOG_LEVEL_LABELS[log.level] || log.level, log.level === 'error' ? 'failed' : (log.level === 'warn' ? 'incomplete' : 'not-run')));
            logHead.append(h('span', 'w07-meta-line', log.at));
            logHead.append(h('span', null, log.message));
            var logActions = h('span', 'w07-log-actions');
            if (item.observed) {
              var w02Button = h('button', 'text-btn', 'W02 定位');
              w02Button.type = 'button';
              w02Button.dataset.action = 'w07-log-w02';
              w02Button.dataset.logId = log.id;
              w02Button.dataset.taskId = task.id;
              logActions.append(w02Button);
            } else {
              logActions.append(h('span', 'w07-meta-line', '未运行缺口，不作为真实失败'));
            }
            logHead.append(logActions);
            logItem.append(logHead);
            logItem.append(h('p', 'w07-meta-line', '脱敏位置：' + log.location + ' · 关联任务 ' + task.id + (log.testId ? ' · 测试 ' + log.testId : '')));
            logList.append(logItem);
          });
          card.append(logList);
        } else {
          card.append(h('p', 'w07-meta-line', '此任务没有日志事件。'));
        }
        dom.w07TaskLogList.append(card);
      } else if (!entry) {
        var placeholder = h('p', 'w07-meta-line', item.lineLabel + ' 线：尚未载入 W07 回执，无任务与脱敏日志。');
        dom.w07TaskLogList.append(placeholder);
      }
    });
    dom.w07FilterEmpty.hidden = matched.length > 0;
    dom.w07FilterResultMeta.textContent = '匹配 ' + matched.length + ' / 8 线（已观测 ' + matchedObserved + '）· 任务 ' + taskCount + ' · 日志 ' + logCount;
    dom.w07OpenWorkbenchBtn.disabled = !entry || matchedObserved === 0;
    dom.w07OpenW02Btn.disabled = !entry || observedLogCount === 0;
    dom.w07OpenW06Btn.disabled = !entry || matchedObserved === 0;
    dom.w07OpenW03Btn.disabled = !state.w07.comparison || !state.w07.comparison.report.compatibility.w03Safe;
  }

  function renderW07Compare() {
    var comparison = state.w07.comparison;
    dom.w07CompareSummary.replaceChildren();
    dom.w07LineTrends.replaceChildren();
    dom.w07TestTrendTable.replaceChildren();
    dom.w07TestTrendWrap.hidden = true;
    dom.w07Conclusions.replaceChildren();
    dom.w07DownloadMdBtn.disabled = true;
    dom.w07DownloadJsonBtn.disabled = true;
    if (!comparison) {
      dom.w07CompareChip.textContent = '至少需要两轮独立回执';
      dom.w07CompareCompatibility.textContent = state.w07.receipts.length < 2
        ? '当前仅有 ' + state.w07.receipts.length + ' 份回执；导入两份或更多显式本地回执后可比较版本、耗时与测试趋势。'
        : '请选择不同的基线与候选轮次。';
      var empty = h('p', 'w07-meta-line', '没有可比较的两轮档案；不会使用默认样例填充，也不会误报趋势。');
      dom.w07CompareSummary.append(empty);
      dom.w07OpenW03Btn.disabled = true;
      return;
    }
    var report = comparison.report;
    var anySynthetic = report.baseline.sourceType === 'synthetic' || report.candidate.sourceType === 'synthetic';
    var anyExternal = report.lineTrends.some(function (trend) {
      return (trend.baseline && trend.baseline.attribution === 'external-protocol') ||
        (trend.candidate && trend.candidate.attribution === 'external-protocol');
    });
    dom.w07CompareChip.textContent = anySynthetic
      ? '含合成协议示例（非实测）'
      : (anyExternal ? '含外部脱敏协议（非内置采集）'
        : (report.compatibility.primaryComparable ? '主覆盖条件可比（A/R/H/iOS）' : '主覆盖条件不可比 · 不判回归'));
    var reasonsText = report.compatibility.primaryReasons.length
      ? '不可比原因：' + report.compatibility.primaryReasons.map(function (r) { return r.label; }).join('、')
      : '主覆盖目标/目标版本/来源一致，可作目标套件趋势；仍不代表全项目验收。';
    dom.w07CompareCompatibility.textContent = (report.compatibility.primaryComparable ? '可比：' : '不可比：') + reasonsText;
    var counts = report.testAlignment.counts;
    var metricLine = h('div', 'w07-summary-metrics');
    [
      '对齐测试 ' + counts.total,
      '新增失败 ' + counts.new_failed,
      '明显变慢 ' + counts.slower,
      '持续失败 ' + counts.persistent_failed,
      '恢复 ' + counts.recovered,
      '不可比较 ' + counts.non_comparable,
      '缺失 ' + counts.missing,
      '新增 ' + counts.added
    ].forEach(function (text) { metricLine.append(h('span', null, text)); });
    dom.w07CompareSummary.append(metricLine);
    dom.w07CompareSummary.append(h('p', 'w07-meta-line',
      '轮次：' + report.scope.baselineAlias + ' → ' + report.scope.candidateAlias +
      ' · 缺口 ' + report.gaps.length + ' 项 · 结论 ' + report.conclusions.length + ' 条 · 离线确定性报告'));
    report.lineTrends.forEach(function (trend) {
      var item = h('article', 'w07-trend-item');
      item.dataset.line = trend.line;
      item.dataset.comparable = trend.comparable ? 'true' : 'false';
      var head = h('h4');
      head.append(h('span', null, trend.lineLabel + ' 线'));
      head.append(w07Badge(trend.comparable ? '可比' : '不可比', trend.comparable ? 'passed' : 'incomplete'));
      if (trend.versionChanged) head.append(w07Badge('目标版本变化', 'incomplete'));
      if ((trend.baseline && trend.baseline.sourceType === 'synthetic') || (trend.candidate && trend.candidate.sourceType === 'synthetic')) {
        head.append(w07Badge('合成示例', 'synthetic'));
      }
      if ((trend.baseline && trend.baseline.attribution === 'external-protocol') ||
          (trend.candidate && trend.candidate.attribution === 'external-protocol')) {
        head.append(w07Badge('外部协议', 'incomplete'));
      }
      item.append(head);
      var b = trend.baseline;
      var c = trend.candidate;
      item.append(h('p', 'w07-meta-line', '目标别名：' + (b ? b.targetAlias : '缺失') + ' → ' + (c ? c.targetAlias : '缺失') +
        ' · 来源归属：' + (b ? b.attributionLabel : '缺失') + ' / ' + (c ? c.attributionLabel : '缺失') +
        ' · 状态变化 ' + trend.statusChange));
      item.append(h('p', 'w07-meta-line', '状态：' + (b ? b.statusLabel : '缺失') + ' → ' + (c ? c.statusLabel : '缺失') +
        ' · 耗时：' + w07FormatLineDuration(b) + ' → ' + w07FormatLineDuration(c) +
        (trend.comparable && trend.durationDeltaMs !== null
          ? '（' + (trend.durationDeltaMs >= 0 ? '+' : '-') + w07FormatMs(Math.abs(trend.durationDeltaMs)) +
            (trend.durationDeltaPct !== null ? ' / ' + (trend.durationDeltaPct >= 0 ? '+' : '') + core.formatNumber(trend.durationDeltaPct, 2) + '%' : '') + '，仅展示）'
          : '（不判变化）')));
      item.append(h('p', 'w07-meta-line', '测试：' + (b ? w07FormatTests(b.tests) : '缺失') + ' → ' + (c ? w07FormatTests(c.tests) : '缺失') +
        ' · 目标版本指纹：' + (b ? w07ShortHash(b.versionHash) : '—') + ' → ' + (c ? w07ShortHash(c.versionHash) : '—')));
      if (trend.resource.comparable && trend.resource.baselineSummary && trend.resource.candidateSummary) {
        item.append(h('p', 'w07-meta-line', '目标资源（单次摘要仅展示）：CPU ' +
          core.formatNumber(trend.resource.baselineSummary.cpuAvgPct, 2) + '% → ' +
          core.formatNumber(trend.resource.candidateSummary.cpuAvgPct, 2) + '% · 内存峰值 ' +
          core.formatNumber(trend.resource.baselineSummary.memoryPeakMB, 2) + ' MB → ' +
          core.formatNumber(trend.resource.candidateSummary.memoryPeakMB, 2) + ' MB；不作异常阈值判定'));
      } else {
        item.append(h('p', 'w07-meta-line', '目标资源：' + trend.resource.reasonLabel + '（基线 ' +
          (b && b.resourceAvailable ? '可用' : '不可用') + ' / 候选 ' + (c && c.resourceAvailable ? '可用' : '不可用') + '）；不作异常判定'));
      }
      if (trend.reasons.length) {
        item.append(h('p', 'w07-meta-line', '不可比原因：' + trend.reasons.map(function (r) { return r.label; }).join('、')));
      }
      dom.w07LineTrends.append(item);
    });
    if (report.testAlignment.rows.length) {
      var table = document.createElement('table');
      table.className = 'w07-test-table';
      var thead = document.createElement('thead');
      var headRow = document.createElement('tr');
      ['对比项（本地别名）', '线别', '基线 → 候选', '类别', '耗时变化', '说明'].forEach(function (label) {
        var th = document.createElement('th');
        th.textContent = label;
        headRow.append(th);
      });
      thead.append(headRow);
      table.append(thead);
      var tbody = document.createElement('tbody');
      report.testAlignment.rows.forEach(function (row) {
        var tr = document.createElement('tr');
        tr.dataset.category = row.category;
        [
          row.itemAlias,
          row.lineLabel || row.line,
          (row.baselineStatus || '—') + ' → ' + (row.candidateStatus || '—'),
          row.categoryLabel,
          typeof row.durationDeltaMs === 'number' && Number.isFinite(row.durationDeltaMs)
            ? (row.durationDeltaMs >= 0 ? '+' : '-') + w07FormatMs(Math.abs(row.durationDeltaMs))
            : '—',
          row.note || '—'
        ].forEach(function (value) {
          var td = document.createElement('td');
          td.textContent = value;
          tr.append(td);
        });
        tbody.append(tr);
      });
      table.append(tbody);
      dom.w07TestTrendTable.append(table);
      dom.w07TestTrendWrap.hidden = false;
    }
    report.conclusions.forEach(function (item) {
      var card = h('article', 'w07-conclusion');
      card.dataset.severity = item.severity;
      card.append(h('h4', null, item.id + ' · ' + item.title));
      card.append(h('p', null, item.detail));
      dom.w07Conclusions.append(card);
    });
    dom.w07DownloadMdBtn.disabled = false;
    dom.w07DownloadJsonBtn.disabled = false;
    dom.w07OpenW03Btn.disabled = !report.compatibility.w03Safe;
    dom.w07DownloadNote.textContent = '固定脱敏文件名：' + core.getW07ComparisonFileNames().markdown + ' / ' + core.getW07ComparisonFileNames().json;
  }

  function syncW07Controls() {
    var receipts = state.w07.receipts;
    function fillRunSelect(select, includeAll) {
      select.replaceChildren();
      if (includeAll) {
        var allOpt = document.createElement('option');
        allOpt.value = 'all';
        allOpt.textContent = '全部线别';
        select.append(allOpt);
      }
      receipts.forEach(function (entry) {
        var opt = document.createElement('option');
        opt.value = entry.id;
        opt.textContent = entry.alias + ' · ' + (entry.receipt.meta.source === 'synthetic' ? '合成协议示例（非实测）' : '本地脱敏回执（来源归属见总览）');
        select.append(opt);
      });
    }
    fillRunSelect(dom.w07RunSelect, false);
    if (state.w07.selectedRunId) dom.w07RunSelect.value = state.w07.selectedRunId;
    dom.w07RunSelect.disabled = receipts.length === 0;
    fillRunSelect(dom.w07BaselineSelect, false);
    fillRunSelect(dom.w07CandidateSelect, false);
    dom.w07BaselineSelect.disabled = receipts.length < 2;
    dom.w07CandidateSelect.disabled = receipts.length < 2;
    if (state.w07.baselineId) dom.w07BaselineSelect.value = state.w07.baselineId;
    if (state.w07.candidateId) dom.w07CandidateSelect.value = state.w07.candidateId;
    dom.w07LineFilter.value = state.w07.filter.line;
    dom.w07StatusFilter.value = state.w07.filter.status;
    dom.w07QueryInput.value = state.w07.filter.query;
    dom.w07ClearBtn.disabled = receipts.length === 0;
    var entry = w07SelectedEntry();
    if (dom.w07ScopeSummary) {
      dom.w07ScopeSummary.textContent = entry
        ? '当前档案：' + receipts.length + ' 份显式本地回执（' + entry.alias + ' 选中）· 来源 ' + entry.obs.sourceLabel +
          ' · 仅内存、不保存、不联网、不执行回执内容；A/R/H/iOS 仅代表各自目标套件，V/T/D 未接入实际生产者，W 为观测层。'
        : '尚未载入回执：A/R/H/iOS 显示为未运行，V/T/D 明确未接入，W 为观测层；可导入本地脱敏 W07 回执或载入合成协议示例（非实测）。';
    }
  }

  function updateW07EntrySummary() {
    if (!dom.w07EntrySummary) return;
    var receipts = state.w07.receipts;
    if (!receipts.length) {
      dom.w07EntrySummary.textContent = '尚未导入实测回执 · 主覆盖 0/4 · V/T/D 未接入 · W 独立';
      return;
    }
    var entry = w07SelectedEntry();
    var s = entry.obs.summary;
    if (s.realObserved === 0 && s.syntheticObserved > 0) {
      dom.w07EntrySummary.textContent = '已载入合成协议示例（非实测）· 8 线协议演示 · V/T/D 非实测 · 缺口清楚标注';
      return;
    }
    if (s.coverageStatus === 'external-protocol') {
      dom.w07EntrySummary.textContent = '已载入外部脱敏协议（非内置采集）· 内置主覆盖 0/' + s.primaryExpected + ' · 不计入内置实测结论';
      return;
    }
    var prefix = receipts.length + ' 份回执（仅内存）';
    dom.w07EntrySummary.textContent = prefix + ' · 主覆盖内置通过 ' + s.primaryPassed + '/' + s.primaryExpected +
      (s.coverageStatus === 'incomplete' ? '（不完整）' : '') + ' · 内置 ' + (s.builtinObserved || 0) +
      ' / 外部协议 ' + (s.externalProtocolObserved || 0) + ' / 合成 ' + s.syntheticObserved +
      ' · 缺口 ' + s.gapsCount + ' 项';
  }

  function renderW07View() {
    if (!dom.w07Panel) return;
    syncW07Controls();
    renderW07Coverage();
    renderW07Filtered();
    renderW07Compare();
    updateW07EntrySummary();
    if (state.w07.notice) {
      w07SetStatus(state.w07.notice);
      state.w07.notice = null;
    }
  }

  function openW07View() {
    setView('w07');
    renderW07View();
    if (dom.w07Panel) dom.w07Panel.focus({ preventScroll: true });
  }

  function closeW07View() {
    setView('workbench');
    if (dom.w07OpenBtn && !dom.w07OpenBtn.hidden) dom.w07OpenBtn.focus({ preventScroll: true });
    else if (dom.w07OpenTopBtn) dom.w07OpenTopBtn.focus({ preventScroll: true });
  }

  function recomputeW07Comparison() {
    var base = w07FindEntry(state.w07.baselineId);
    var cand = w07FindEntry(state.w07.candidateId);
    state.w07.comparison = null;
    if (!base || !cand || base.id === cand.id) return;
    try {
      var report = core.buildW07ComparisonReport(base.receipt, cand.receipt, {
        baselineAlias: base.alias,
        candidateAlias: cand.alias
      });
      state.w07.comparison = {
        report: report,
        markdown: core.renderW07ComparisonMarkdown(report),
        json: core.serializeW07ComparisonJson(report)
      };
    } catch (error) {
      state.w07.comparison = null;
      state.w07.notice = '对比报告生成失败（脱敏错误），未使用默认样例替代。';
    }
  }

  function applyW07Archive(entries, statusText) {
    var sourceKinds = {};
    entries.forEach(function (item) { sourceKinds[item.receipt.meta.source] = true; });
    if (Object.keys(sourceKinds).length > 1) {
      w07SetAlert('导入失败：合成协议示例不能与实测回执混入同一档案，当前档案保持不变。');
      return;
    }
    var sorted = entries.slice().sort(function (a, b) {
      var ta = core.parseTimeMs(a.receipt.meta.generatedAt);
      var tb = core.parseTimeMs(b.receipt.meta.generatedAt);
      if (ta !== tb) return ta - tb;
      return a.order - b.order;
    });
    state.w07.receipts = sorted.map(function (item, index) {
      return {
        id: 'w07-run-' + (index + 1),
        alias: '轮次-' + String(index + 1).padStart(2, '0'),
        receipt: item.receipt,
        obs: core.w07ObservabilitySummary(item.receipt),
        timeMs: core.parseTimeMs(item.receipt.meta.generatedAt),
        order: item.order
      };
    });
    state.w07.selectedRunId = state.w07.receipts.length ? state.w07.receipts[0].id : null;
    state.w07.baselineId = state.w07.receipts.length ? state.w07.receipts[0].id : null;
    state.w07.candidateId = state.w07.receipts.length > 1 ? state.w07.receipts[state.w07.receipts.length - 1].id : null;
    state.w07.filter = { line: 'all', status: 'all', query: '' };
    recomputeW07Comparison();
    w07SetAlert(null);
    w07SetStatus(statusText || '已更新 W07 档案（仅内存）。');
    renderW07View();
  }

  async function handleW07FileSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.w07.importSeq + 1;
    state.w07.importSeq = seq;
    var maxFile = 1024 * 1024;
    var maxTotal = 4 * 1024 * 1024;
    var total = 0;
    var basicOk = list.length >= 1 && list.length <= 6;
    for (var i = 0; i < list.length; i += 1) {
      var size = list[i] && list[i].size;
      if (typeof size !== 'number' || !Number.isFinite(size) || size < 0 || size > maxFile) basicOk = false;
      else total += size;
    }
    if (total > maxTotal) basicOk = false;
    if (!basicOk) {
      w07SetAlert('导入失败：一次选择 1–6 份 W07 回执，每份不超过 1 MiB 且合计不超过 4 MiB；当前档案保持不变。');
      return;
    }
    try {
      var texts = await Promise.all(list.map(function (file) { return file.text(); }));
      if (seq !== state.w07.importSeq) return;
      var entries = [];
      var roundIds = {};
      var sources = {};
      var errorTotal = 0;
      for (var j = 0; j < texts.length; j += 1) {
        var parsed = core.parseW07ReceiptText(texts[j]);
        if (!parsed.ok) {
          errorTotal += parsed.errorCount || 1;
          break;
        }
        var roundId = parsed.receipt.meta.w07.roundId;
        if (roundIds[roundId]) {
          w07SetAlert('导入失败：所选回执包含重复轮次标识，已拒绝整批；当前档案保持不变。');
          return;
        }
        roundIds[roundId] = true;
        sources[parsed.receipt.meta.source] = true;
        entries.push({ receipt: parsed.receipt, order: j });
      }
      if (errorTotal > 0) {
        w07SetAlert('导入失败：W07 回执校验未通过（脱敏错误，错误数 ' + errorTotal + '），已拒绝整批；当前档案保持不变。');
        return;
      }
      if (Object.keys(sources).length > 1) {
        w07SetAlert('导入失败：合成协议示例不能与实测回执混入同一档案，已拒绝整批；请分开导入。');
        return;
      }
      applyW07Archive(entries, '已载入 ' + entries.length + ' 份 W07 回执（仅内存，不保存、不联网）。');
    } catch (error) {
      if (seq !== state.w07.importSeq) return;
      w07SetAlert('导入失败：无法读取所选本地文件，已拒绝整批；当前档案保持不变。');
    }
  }

  function loadW07SyntheticSample() {
    state.w07.importSeq += 1;
    var receipt = core.buildW07SyntheticReceipt();
    if (!receipt) {
      w07SetAlert('无法载入合成协议示例（脱敏错误）；当前档案保持不变。');
      return;
    }
    applyW07Archive([{ receipt: receipt, order: 0 }],
      '已载入合成协议示例（非实测）：V/T/D 等 8 线仅用于协议与展示验证，不纳入实测结论。');
  }

  function clearW07Archive() {
    state.w07.importSeq += 1;
    state.w07 = createDefaultW07State();
    w07SetAlert(null);
    w07SetStatus('已清空 W07 档案（仅内存）。');
    renderW07View();
  }

  function w07AdoptFilteredDataset() {
    var entry = w07SelectedEntry();
    if (!entry) return null;
    var line = state.w07.filter.line === 'all' ? null : state.w07.filter.line;
    var dataset = core.adaptW07ToObservedDataset(entry.receipt, { line: line });
    if (!dataset) {
      w07SetAlert('当前筛选仅包含未运行或未接入缺口，没有可显示的已观测检查；不会误报为通过或失败，缺口详见总览。');
      return null;
    }
    adoptDataset(dataset, {
      viewer: { kind: 'w07', label: 'W07 ' + entry.alias + ' · ' + (line ? w07LineLabel(line) + ' 线' : '已观测目标') }
    });
    return { entry: entry, dataset: dataset, line: line };
  }

  function openW07Workbench() {
    var adopted = w07AdoptFilteredDataset();
    if (!adopted) return;
    var filter = state.w07.filter;
    var statusMap = { failed: 'failed', passed: 'passed', skipped: 'blocked', 'no-tests': 'blocked', incomplete: 'blocked', 'not-run': 'blocked' };
    state.filters = core.normalizeFilters({
      line: adopted.line || 'all',
      status: statusMap[filter.status] || 'all',
      query: filter.query || ''
    });
    setFilterControls();
    updateLineButtons();
    var next = core.reconcileSelection(state.data, state.filters, state.selectedTaskId);
    state.selectedTaskId = next;
    state.focusedLogId = null;
    renderResults();
    setView('workbench');
    w07SetAlert(null);
    showToast('已在 W01 工作台打开 W07 脱敏回执（仅内存，无默认样例混入）');
  }

  function openW07W02(logId) {
    var entry = w07SelectedEntry();
    if (!entry) return;
    var line = state.w07.filter.line === 'all' ? null : state.w07.filter.line;
    var dataset = core.adaptW07ToObservedDataset(entry.receipt, { line: line });
    if (!dataset) {
      w07SetAlert('当前筛选仅包含未运行或未接入缺口，不作为真实失败，也不进入 W02 诊断；请选择已观测目标。');
      return;
    }
    var log = null;
    if (logId) {
      for (var i = 0; i < dataset.logs.length; i += 1) {
        if (dataset.logs[i].id === logId) { log = dataset.logs[i]; break; }
      }
    }
    if (!log) {
      var levels = ['error', 'warn', 'info', 'debug'];
      for (var li = 0; li < levels.length && !log; li += 1) {
        for (var j = 0; j < dataset.logs.length; j += 1) {
          if (dataset.logs[j].level === levels[li]) { log = dataset.logs[j]; break; }
        }
      }
    }
    if (!log) {
      showToast('当前筛选没有可定位的脱敏日志');
      return;
    }
    adoptDataset(dataset, {
      viewer: { kind: 'w07', label: 'W07 ' + entry.alias + ' · ' + (line ? w07LineLabel(line) + ' 线' : '已观测目标') }
    });
    state.filters = core.defaultFilters();
    if (line) state.filters.line = line;
    setFilterControls();
    updateLineButtons();
    state.selectedTaskId = log.taskId;
    state.logScope = 'task';
    state.focusedLogId = log.id;
    renderResults();
    setDiagnosisAnchorFromLog(log.id, true);
    if (!dom.diagnosisPanel.hidden) dom.diagnosisPanel.focus({ preventScroll: true });
    setView('workbench');
    w07SetAlert(null);
    showToast('已从 W07 打开 W02 联合诊断并定位脱敏日志');
  }

  function openW07W06() {
    var adopted = w07AdoptFilteredDataset();
    if (!adopted) return;
    var filter = state.w07.filter;
    var statusMap = { failed: 'failed', passed: 'passed', skipped: 'blocked', 'no-tests': 'blocked', incomplete: 'blocked', 'not-run': 'blocked' };
    state.filters = core.normalizeFilters({
      line: adopted.line || 'all',
      status: statusMap[filter.status] || 'all',
      query: filter.query || ''
    });
    setFilterControls();
    updateLineButtons();
    state.selectedTaskId = core.reconcileSelection(state.data, state.filters, state.selectedTaskId);
    renderResults();
    w07SetAlert(null);
    openDebugView();
    showToast('已在 W06 打开 W07 脱敏回执报告（无默认样例混入）');
  }

  function openW07W03() {
    var comparison = state.w07.comparison;
    if (!comparison) return;
    if (!comparison.report.compatibility.w03Safe) {
      w07SetAlert('当前两轮存在合成、外部协议、目标/目标版本变化或缺口，W07 已标为不可比；为防误报，不在 W03 判回归，请查看 W07 对比报告。');
      return;
    }
    var base = w07FindEntry(state.w07.baselineId);
    var cand = w07FindEntry(state.w07.candidateId);
    if (!base || !cand || base.id === cand.id) return;
    var baseDataset = core.adaptW07ToObservedDataset(base.receipt, { line: null });
    var candDataset = core.adaptW07ToObservedDataset(cand.receipt, { line: null });
    if (!baseDataset || !candDataset) {
      w07SetAlert('两轮中缺少可对比的已观测目标（全部未运行/未接入）；不会用缺口或默认样例替代。');
      return;
    }
    function descriptorFor(entry, dataset, index) {
      var copy = cloneDataset(dataset);
      copy.meta.title = 'W07 统一可观测性回执';
      return makeRunDescriptor(copy, 'W07 ' + entry.alias, 'w07', index);
    }
    var descriptors = [descriptorFor(base, baseDataset, 0), descriptorFor(cand, candDataset, 1)];
    applyCompareRunBatch(descriptors);
    var baseRun = state.compare.runs.filter(function (run) { return run.fileName === 'W07 ' + base.alias; })[0];
    var candRun = state.compare.runs.filter(function (run) { return run.fileName === 'W07 ' + cand.alias; })[0];
    if (baseRun && candRun) {
      state.compare.baselineId = baseRun.id;
      state.compare.candidateId = candRun.id;
      recomputeCompareResult();
      syncCompareControls();
      renderCompareBanner();
      renderCompareDynamic();
      renderCompareNotice();
    }
    state.viewer = { kind: 'w07', label: 'W07 统一可观测性 · ' + base.alias + ' → ' + cand.alias };
    updateViewerContextUI();
    w07SetAlert(null);
    setView('compare');
    if (dom.comparePanel) dom.comparePanel.focus({ preventScroll: true });
    showToast('已在 W03 打开 W07 档案对比（仅 W07 轮次，不混入默认样例）');
  }

  function triggerW07Download(format) {
    var comparison = state.w07.comparison;
    if (!comparison) return;
    var isJson = format === 'json';
    var text = isJson ? comparison.json : comparison.markdown;
    var names = core.getW07ComparisonFileNames();
    var filename = isJson ? names.json : names.markdown;
    var blob = new Blob([text], { type: isJson ? 'application/json;charset=utf-8' : 'text/markdown;charset=utf-8' });
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.rel = 'noopener';
    document.body.append(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
    showToast('已由你主动导出 W07 脱敏对比报告：' + filename);
  }

  function refreshW07Filtered() {
    renderW07Filtered();
    renderW07Compare();
    updateW07EntrySummary();
  }

  // ===== W08 工程质量中心（仅内存、显式本地文件、白名单重建） =====
  function w08Pad2(n) {
    return n < 10 ? '0' + n : String(n);
  }

  function w08RoundAlias(index) {
    return '轮次-' + w08Pad2(index + 1);
  }

  function w08SetAlert(message) {
    if (!dom.w08Alert) return;
    if (!message) {
      dom.w08Alert.hidden = true;
      dom.w08AlertText.textContent = '';
      return;
    }
    dom.w08AlertText.textContent = message;
    dom.w08Alert.hidden = false;
  }

  function w08SetStatus(message) {
    if (dom.w08Status) dom.w08Status.textContent = message || '—';
  }

  function w08SetBadge(text, kind) {
    var badge = h('span', 'w08-badge', text);
    badge.dataset.kind = kind || '';
    return badge;
  }

  function w08RoundKeyInArchive(archive, index) {
    if (!archive || !archive.rounds || index < 0 || index >= archive.rounds.length) return null;
    return archive.rounds[index].roundKey;
  }

  function w08RoundIndexByAlias(alias) {
    var match = typeof alias === 'string' ? alias.match(/^轮次-(\d{2})$/) : null;
    if (!match) return -1;
    var index = Number(match[1]) - 1;
    return index >= 0 && index < 24 ? index : -1;
  }

  function w08TargetNormalizedValue() {
    var checked = core.w08NormalizeTargetCommit(state.w08.targetInput);
    return checked.valid && checked.provided ? checked.value : undefined;
  }

  function w08SyncSelection() {
    var archive = state.w08.archive;
    if (!archive || !archive.rounds.length) {
      state.w08.baselineKey = null;
      state.w08.cutoffKey = null;
      return;
    }
    var keys = archive.rounds.map(function (round) { return round.roundKey; });
    if (!state.w08.baselineKey || !keys.includes(state.w08.baselineKey)) state.w08.baselineKey = keys[0];
    if (!state.w08.cutoffKey || !keys.includes(state.w08.cutoffKey)) state.w08.cutoffKey = keys[keys.length - 1];
  }

  function w08EffectiveArchive() {
    if (!state.w08.archive) return null;
    var options = {};
    var targetValue = w08TargetNormalizedValue();
    if (targetValue !== undefined) options.targetCommit = targetValue;
    var merged = core.w08MergeArchive(state.w08.archive, [], options);
    return merged.ok ? merged.archive : state.w08.archive;
  }

  function w08ComputeReport() {
    w08SyncSelection();
    var archive = w08EffectiveArchive();
    if (!archive) return null;
    var options = {
      baselineKey: state.w08.baselineKey,
      cutoffKey: state.w08.cutoffKey,
      targetCommit: state.w08.targetInput
    };
    var built = core.w08BuildQualityReport(archive, options);
    if (!built.ok) return { archive: archive, error: true };
    state.w08.lastArchive = archive;
    state.w08.lastReport = built.report;
    return { archive: archive, report: built.report, markdown: built.markdown, json: built.json };
  }

  function w08ActiveView(report) {
    if (!report) return { findings: [], checklist: [], summary: null, demo: false };
    if (report.demo && report.demo.present) {
      return {
        findings: report.demo.findings || [],
        checklist: report.demo.verificationChecklist || [],
        summary: report.demo.summary || { counts: {}, findingsTotal: 0, verificationCount: 0, stableTests: 0 },
        demo: true
      };
    }
    return {
      findings: report.findings || [],
      checklist: report.verificationChecklist || [],
      summary: report.summary,
      demo: false
    };
  }

  function w08RefText(ref) {
    var parts = [ref.roundAlias, ref.line];
    if (ref.targetAlias) parts.push(ref.targetAlias);
    if (ref.testAlias) parts.push(ref.testAlias);
    if (ref.status) parts.push(ref.status);
    if (ref.failureRef) parts.push(ref.failureRef);
    if (ref.logRef) parts.push(ref.logRef);
    if (ref.sourceHash) parts.push(ref.sourceHash.slice(0, 12));
    return parts.join(' / ');
  }

  function w08FindingById(report, findingId) {
    if (!report) return null;
    var active = w08ActiveView(report);
    for (var i = 0; i < active.findings.length; i += 1) {
      if (active.findings[i].id === findingId) return active.findings[i];
    }
    return null;
  }

  function w08RawContextForFinding(report, finding) {
    if (!finding || !state.w08.lastArchive) return null;
    var archive = state.w08.lastArchive;
    var refs = Array.isArray(finding.evidenceRefs) ? finding.evidenceRefs : [];
    var bestContext = null;
    for (var i = 0; i < refs.length; i += 1) {
      var ref = refs[i];
      var index = w08RoundIndexByAlias(ref.roundAlias);
      if (index < 0 || index >= archive.rounds.length) continue;
      var round = archive.rounds[index];
      var receipt = state.w08.receipts[round.roundKey];
      if (!receipt) continue;
      var line = finding.line;
      var task = null;
      var test = null;
      var failure = null;
      var log = null;
      for (var ti = 0; ti < receipt.tasks.length; ti += 1) {
        var t = receipt.tasks[ti];
        if (core.normalizeLine(t.line) === line) { task = t; break; }
      }
      if (task && finding.testAlias) {
        for (var xi = 0; xi < task.tests.length; xi += 1) {
          if (core.w08TestAliasFor(line, task.tests[xi].id) === finding.testAlias) {
            test = task.tests[xi];
            break;
          }
        }
      }
      if (task && ref.failureRef) {
        for (var fi = 0; fi < task.failures.length; fi += 1) {
          var f = task.failures[fi];
          if (core.w08FailureRef(line, f.testId, f.id) === ref.failureRef) { failure = f; break; }
        }
      }
      if (ref.logRef) {
        for (var li = 0; li < receipt.logs.length; li += 1) {
          if (core.w08LogRef(line, receipt.logs[li].id) === ref.logRef) { log = receipt.logs[li]; break; }
        }
      }
      if (!log && failure && failure.logId) {
        for (var lj = 0; lj < receipt.logs.length; lj += 1) {
          if (receipt.logs[lj].id === failure.logId) { log = receipt.logs[lj]; break; }
        }
      }
      var context = {
        archive: archive, round: round, roundKey: round.roundKey, roundAlias: ref.roundAlias,
        ref: ref, receipt: receipt, task: task, test: test, failure: failure, log: log, line: line
      };
      if (ref.logRef || ref.failureRef || (test && test.status === 'failed')) return context;
      if (!bestContext) bestContext = context;
    }
    return bestContext;
  }

  function w08SelectedReceiptForRound(roundKey) {
    return roundKey && state.w08.receipts ? state.w08.receipts[roundKey] || null : null;
  }

  function w08RenderRoundRow(round, index, archive, report) {
    var alias = w08RoundAlias(index);
    var row = h('div', 'w08-round-row');
    row.dataset.roundKey = round.roundKey;
    row.dataset.alias = alias;
    row.dataset.source = round.sourceType;
    var baselineIndex = state.w08.baselineKey ? archive.rounds.findIndex(function (item) { return item.roundKey === state.w08.baselineKey; }) : -1;
    var cutoffIndex = state.w08.cutoffKey ? archive.rounds.findIndex(function (item) { return item.roundKey === state.w08.cutoffKey; }) : -1;
    var included = report && report.scope.selectionValid && index >= baselineIndex && index <= cutoffIndex;
    var excluded = report && report.scope.selectionValid && !included;
    row.dataset.excluded = excluded ? 'true' : 'false';
    row.append(h('span', 'w08-round-alias', alias));
    row.append(h('span', null, round.generatedAt));
    row.append(h('span', null, round.sourceType === 'synthetic' ? '合成演示（非实测）' : '本地脱敏实测'));
    row.append(h('span', null, round.kind === 'synthetic-protocol' ? 'synthetic-protocol' : 'unified-real'));
    row.append(h('span', null, '线 ' + round.lines.length));
    if (index === baselineIndex) row.append(w08SetBadge('基线', 'P2'));
    if (index === cutoffIndex) row.append(w08SetBadge('截止', 'P2'));
    if (included && index !== baselineIndex && index !== cutoffIndex) row.append(w08SetBadge('区间内', 'passed'));
    if (excluded) row.append(w08SetBadge('已排除', 'P3'));
    var actions = h('span', 'w08-round-actions');
    var receipt = w08SelectedReceiptForRound(round.roundKey);
    var w07Btn = h('button', 'btn btn-outline btn-small', 'W07 打开');
    w07Btn.type = 'button';
    w07Btn.dataset.action = 'w08-open-round-w07';
    w07Btn.dataset.roundKey = round.roundKey;
    w07Btn.disabled = !receipt;
    w07Btn.title = receipt ? '在 W07 打开本轮脱敏回执' : '原始 W07 回执未随档案载入';
    actions.append(w07Btn);
    var removeBtn = h('button', 'btn btn-quiet btn-small', '移除');
    removeBtn.type = 'button';
    removeBtn.dataset.action = 'w08-remove-round';
    removeBtn.dataset.roundKey = round.roundKey;
    removeBtn.setAttribute('aria-label', '移除 ' + alias);
    actions.append(removeBtn);
    row.append(actions);
    return row;
  }

  function renderW08Rounds(archive, report) {
    dom.w08BaselineSelect.replaceChildren();
    dom.w08CutoffSelect.replaceChildren();
    dom.w08RoundList.replaceChildren();
    if (!archive) {
      dom.w08RoundsMeta.textContent = '0 轮';
      dom.w08BaselineSelect.disabled = true;
      dom.w08CutoffSelect.disabled = true;
      dom.w08RoundList.append(h('p', 'w08-empty', '尚未载入 W07 轮次；可追加真实 W07 回执、载入质量档案或使用多轮合成故障样例。'));
      return;
    }
    archive.rounds.forEach(function (round, index) {
      var alias = w08RoundAlias(index);
      var baselineOpt = document.createElement('option');
      baselineOpt.value = round.roundKey;
      baselineOpt.textContent = alias + ' · ' + round.generatedAt + ' · ' + (round.sourceType === 'synthetic' ? '合成演示' : '本地脱敏');
      dom.w08BaselineSelect.append(baselineOpt);
      var cutoffOpt = document.createElement('option');
      cutoffOpt.value = round.roundKey;
      cutoffOpt.textContent = alias + ' · ' + round.generatedAt;
      dom.w08CutoffSelect.append(cutoffOpt);
      dom.w08RoundList.append(w08RoundRow(round, index, archive, report));
    });
    dom.w08BaselineSelect.disabled = archive.rounds.length === 0;
    dom.w08CutoffSelect.disabled = archive.rounds.length === 0;
    if (state.w08.baselineKey) dom.w08BaselineSelect.value = state.w08.baselineKey;
    if (state.w08.cutoffKey) dom.w08CutoffSelect.value = state.w08.cutoffKey;
    if (archive.rounds.length === 0) {
      dom.w08RoundList.append(h('p', 'w08-empty', '当前档案仅含项目级摘要或目标提交，尚无 W07 轮次；与分线回归相互独立。'));
    }
    dom.w08RoundsMeta.textContent = archive.rounds.length + ' 轮 · 区间 ' + (report ? report.scope.windowRoundCount : 0) + ' 轮' +
      (report && report.scope.selectionValid ? ' · 排除后 ' + report.scope.excludedAfterCutoffCount : '');
  }

  function w08RoundRow(round, index, archive, report) {
    return w08RenderRoundRow(round, index, archive, report);
  }

  function renderW08Findings(archive, report) {
    if (dom.w08RulesNote) {
      if (report && report.rules && report.scope.selectionValid) {
        var rules = report.rules;
        dom.w08RulesNote.textContent = '判定规则 ' + rules.rulesVersion + '：仅区间内轮次，当前问题与历史风险分列；不跨缺测/跳过/无结果/不兼容拼接历史；完整兼容窗口内，截止轮失败且此前有效观测全部通过判新增失败，历史已出现失败且首次失败后截至轮前未见有效通过（fail→fail、pass→fail→fail）判连续失败，失败后有效通过再失败优先判复发；单轮失败或历史不完整的截止轮失败判当前失败并待复验（不宣称新增/连续失败）；当前恢复不把历史复发冒充当前失败，早期恢复后仍检测近期连续变慢（相邻通过耗时 ≥' +
          rules.slowdownPct + '% 且 ≥' + rules.slowdownAbsMs + ' ms，末尾连续 ' + rules.persistentSlowdownTransitions +
          ' 次为持续变慢）；上下文不兼容标待复核；缺项/跳过/不完整记覆盖/未复验；合成演示不计真实结论。';
      } else {
        dom.w08RulesNote.textContent = '判定规则 w08-rules/2：仅区间内轮次，当前问题与历史风险分列；不跨缺测/跳过/无结果/不兼容拼接历史；完整兼容窗口内，截止轮失败且此前有效观测全部通过判新增失败，历史已出现失败且首次失败后截至轮前未见有效通过（fail→fail、pass→fail→fail）判连续失败，失败后有效通过再失败优先判复发；单轮失败或历史不完整的截止轮失败判当前失败并待复验（不宣称新增/连续失败）；当前恢复不把历史复发冒充当前失败，早期恢复后仍检测近期连续变慢（相邻通过耗时 ≥30% 且 ≥0.5 ms，末尾连续 2 次为持续变慢）；上下文不兼容标待复核；缺项/跳过/不完整记覆盖/未复验；合成演示不计真实结论。';
      }
    }
    dom.w08SummaryStrip.replaceChildren();
    dom.w08FindingList.replaceChildren();
    dom.w08ChecklistList.replaceChildren();
    dom.w08EvidenceDetail.hidden = true;
    dom.w08EvidenceDetail.replaceChildren();
    dom.w08DemoBanner.hidden = true;
    dom.w08ChecklistCount.textContent = '0';
    if (!archive || !report) {
      dom.w08FindingsChip.textContent = '尚未载入轮次';
      dom.w08FindingList.append(h('p', 'w08-empty', '尚未载入质量档案；可载入合成多轮样例或显式追加 W07 真实回执。'));
      return;
    }
    if (!report.scope.selectionValid) {
      dom.w08FindingsChip.textContent = '选择无效 · 不输出结论';
      dom.w08FindingList.append(h('p', 'w08-empty', report.scope.selectionMessage + '；不会用截止轮之后或无效区间数据生成结论。'));
      return;
    }
    var active = w08ActiveView(report);
    dom.w08DemoBanner.hidden = !active.demo;
    if (active.demo) {
      dom.w08FindingsChip.textContent = '合成演示 · 真实发现 0 · 演示 ' + active.findings.length;
    } else if (!report.summary.comparisonAvailable) {
      dom.w08FindingsChip.textContent = report.summary.findingsTotal > 0
        ? '区间轮次不足 · 当前失败/待复验 ' + report.summary.findingsTotal
        : '区间轮次不足 · 暂无回归结论';
    } else {
      dom.w08FindingsChip.textContent = '真实发现 ' + report.summary.findingsTotal + '（当前问题 ' +
        (report.summary.currentProblemCount || 0) + ' · 历史风险 ' + (report.summary.historicalRiskCount || 0) +
        '） · 复验清单 ' + report.summary.verificationCount;
    }
    var summary = active.summary || report.summary;
    var counts = summary.counts || {};
    if (active.demo) dom.w08SummaryStrip.append(w08SummaryPill('真实发现', 0));
    dom.w08SummaryStrip.append(w08SummaryPill('当前问题', summary.currentProblemCount || 0));
    dom.w08SummaryStrip.append(w08SummaryPill('历史风险', summary.historicalRiskCount || 0));
    core.W08_ACTIONABLE_CATEGORIES.forEach(function (category) {
      var count = counts[category] || 0;
      if (count > 0 || ['new_failure', 'persistent_failure', 'recurrence', 'current_failure', 'recovered', 'persistent_slowdown', 'coverage_missing', 'unverified', 'review_needed'].includes(category)) {
        dom.w08SummaryStrip.append(w08SummaryPill(core.W08_CATEGORY_LABELS[category], count));
      }
    });
    if (!report.summary.comparisonAvailable && !active.demo) {
      dom.w08SummaryStrip.append(w08SummaryPill('可比轮次', '不足 2 轮'));
    }
    var filtered = core.w08FilterFindings(active.findings, state.w08.filter);
    if (active.findings.length === 0) {
      var emptyText = active.demo
        ? '合成演示当前无可执行发现。'
        : (!report.summary.comparisonAvailable
          ? '至少需要 2 个有效区间轮次进行回归判定；单轮或空数据不会误报稳定、恢复或退化，单轮实际失败会判为当前失败/待复验。'
          : '当前区间没有真实新增失败、持续退化或证据缺口；仍请结合已知缺口与证据引用复核，不视为全项目通过。');
      dom.w08FindingList.append(h('p', 'w08-empty', emptyText));
    } else if (filtered.length === 0) {
      dom.w08FindingList.append(h('p', 'w08-empty', '当前筛选没有匹配的发现/复验项。'));
    }
    filtered.forEach(function (finding) {
      dom.w08FindingList.append(w08RenderFindingRow(finding, report));
    });
    var checklist = active.checklist || [];
    var filteredIds = {};
    filtered.forEach(function (item) { filteredIds[item.id] = true; });
    var visibleChecklist = checklist.filter(function (item) { return !filteredIds || filteredIds[item.findingId]; });
    if (filtered.length === 0 && active.findings.length > 0) visibleChecklist = [];
    dom.w08ChecklistCount.textContent = String(visibleChecklist.length);
    visibleChecklist.forEach(function (item) {
      var li = h('li', null, '[' + item.id + '] [' + item.priorityLabel + '] [' + (item.natureLabel || '') + ' / ' +
        (item.currentStateLabel || '当前未观测') + '] ' + item.categoryLabel + ' · ' +
        (item.targetAlias || item.lineLabel) + (item.testAlias ? ' / ' + item.testAlias : ' / 整线') +
        ' · ' + item.action + ' · 证据：' + (item.evidenceRefs.slice(0, 3).map(w08RefText).join('；') || '—'));
      li.dataset.findingId = item.findingId || '';
      li.dataset.category = item.category || '';
      li.dataset.priority = item.priority || '';
      li.dataset.nature = item.nature || '';
      li.dataset.currentState = item.currentState || '';
      dom.w08ChecklistList.append(li);
    });
    if (state.w08.evidenceDetail) {
      var detailFinding = w08FindingById(report, state.w08.evidenceDetail);
      if (detailFinding) renderW08EvidenceDetail(detailFinding, report);
      else state.w08.evidenceDetail = null;
    }
  }

  function w08SummaryPill(label, value) {
    var pill = h('span', 'w08-summary-pill');
    pill.append(h('span', null, label), h('strong', null, String(value)));
    return pill;
  }

  function w08RenderFindingRow(finding, report) {
    var row = h('article', 'w08-finding-row');
    row.dataset.findingId = finding.id;
    row.dataset.category = finding.category;
    row.dataset.priority = finding.priority;
    row.dataset.line = finding.line;
    row.dataset.demo = finding.demo ? 'true' : 'false';
    row.dataset.nature = finding.nature || '';
    row.dataset.currentState = finding.currentState || '';
    var head = h('div', 'w08-finding-head');
    head.append(h('span', 'w08-finding-id', finding.id));
    head.append(w08SetBadge(finding.priorityLabel + ' ' + finding.priority, finding.demo ? 'DEMO' : finding.priority));
    head.append(w08SetBadge(finding.categoryLabel, finding.demo ? 'demo' : (finding.severity || 'info')));
    head.append(w08SetBadge(finding.natureLabel || '—', finding.nature || 'info'));
    head.append(h('span', null, finding.lineLabel + ' / ' + (finding.targetAlias || '目标缺失') +
      (finding.testAlias ? ' / ' + finding.testAlias : ' / 整线')));
    row.append(head);
    row.append(h('p', null, finding.summary));
    row.append(h('p', 'w08-meta', '当前状态：' + (finding.currentStateLabel || '当前未观测') + ' · 性质：' +
      (finding.natureLabel || '—') + (finding.historicalTags && finding.historicalTags.includes('historical-recurrence') ? ' · 历史标签：历史复发' : '')));
    row.append(h('p', 'w08-meta', '下一步：' + finding.nextStep));
    var timeline = h('div', 'w08-timeline');
    (finding.timeline || []).forEach(function (item) {
      var text = item.roundAlias + '：' + item.stateLabel;
      if (item.durationMs !== null && item.durationMs !== undefined) text += ' / ' + core.w08FormatDuration(item.durationMs);
      if (item.failureRef) text += ' / ' + item.failureRef;
      if (item.logRef) text += ' / ' + item.logRef;
      timeline.append(h('span', 'w08-timeline-item', text));
    });
    row.append(timeline);
    var refs = (finding.evidenceRefs || []).slice(0, 3).map(w08RefText).join('；');
    if (finding.evidenceRefs && finding.evidenceRefs.length > 3) refs += '；…共 ' + finding.evidenceRefs.length + ' 条';
    row.append(h('p', 'w08-meta', '证据引用（本地别名/哈希）：' + (refs || '—')));
    var actions = h('div', 'w08-finding-actions');
    var detailBtn = h('button', 'btn btn-quiet btn-small', '证据详情');
    detailBtn.type = 'button';
    detailBtn.dataset.action = 'w08-show-evidence';
    detailBtn.dataset.findingId = finding.id;
    actions.append(detailBtn);
    var ctx = w08RawContextForFinding(report, finding);
    if (ctx && ctx.receipt) {
      var w07Btn = h('button', 'btn btn-outline btn-small', 'W07 定位');
      w07Btn.type = 'button';
      w07Btn.dataset.action = 'w08-open-w07';
      w07Btn.dataset.findingId = finding.id;
      actions.append(w07Btn);
      if (ctx.task) {
        var w01Btn = h('button', 'btn btn-outline btn-small', 'W01 定位');
        w01Btn.type = 'button';
        w01Btn.dataset.action = 'w08-open-w01';
        w01Btn.dataset.findingId = finding.id;
        actions.append(w01Btn);
      }
      if (ctx.log) {
        var logBtn = h('button', 'btn btn-outline btn-small', 'W02 日志');
        logBtn.type = 'button';
        logBtn.dataset.action = 'w08-open-log';
        logBtn.dataset.findingId = finding.id;
        actions.append(logBtn);
      }
    } else {
      actions.append(h('span', 'w08-evidence-note', '原始 W07 回执未随档案载入，仅可查看脱敏证据别名/哈希'));
    }
    row.append(actions);
    return row;
  }

  function renderW08EvidenceDetail(finding, report) {
    dom.w08EvidenceDetail.replaceChildren();
    dom.w08EvidenceDetail.hidden = false;
    dom.w08EvidenceDetail.dataset.findingId = finding.id;
    dom.w08EvidenceDetail.tabIndex = -1;
    var head = h('div', 'w08-finding-head');
    head.append(h('strong', null, '证据详情 · ' + finding.id));
    head.append(w08SetBadge(finding.categoryLabel, finding.demo ? 'demo' : 'info'));
    head.append(w08SetBadge(finding.priorityLabel, finding.demo ? 'DEMO' : finding.priority));
    dom.w08EvidenceDetail.append(head);
    dom.w08EvidenceDetail.append(h('p', null, finding.summary));
    dom.w08EvidenceDetail.append(h('p', 'w08-meta', '性质：' + (finding.natureLabel || '—') + ' · 当前状态：' +
      (finding.currentStateLabel || '当前未观测') + ' · 原因：' + finding.reasonText));
    var ctx = w08RawContextForFinding(report, finding);
    dom.w08EvidenceDetail.append(h('p', 'w08-evidence-note', ctx && ctx.receipt
      ? '当前内存含原始 W07 脱敏回执：可使用 W07 定位 / W01 定位 / W02 日志回到具体线、轮次、测试或日志。'
      : '当前为脱敏档案快照：未随档案载入原始 W07 回执，无法打开原始任务/日志；仅保留本地别名、状态与来源哈希，不伪造内容。'));
    (finding.evidenceRefs || []).forEach(function (ref) {
      dom.w08EvidenceDetail.append(h('p', 'w08-meta', w08RefText(ref) +
        (ref.sourceHash ? ' · 来源哈希 ' + ref.sourceHash : '')));
    });
    var closeBtn = h('button', 'btn btn-quiet btn-small', '关闭证据详情');
    closeBtn.type = 'button';
    closeBtn.dataset.action = 'w08-close-evidence';
    dom.w08EvidenceDetail.append(closeBtn);
  }

  function renderW08Trends(archive, report) {
    dom.w08TrendTable.replaceChildren();
    if (!archive || !report || !report.scope.selectionValid || !report.lineTrends.length) {
      dom.w08TrendMeta.textContent = archive ? (report && !report.scope.selectionValid ? '选择无效' : '暂无区间轮次') : '尚未载入';
      dom.w08TrendTable.append(h('p', 'w08-empty', '无可展示的趋势：需要载入至少一轮 W07 回执并选择有效基线/截止区间。'));
      return;
    }
    dom.w08TrendMeta.textContent = '区间 ' + report.scope.windowRoundCount + ' 轮 · 基线 ' + (report.scope.baselineAlias || '—') +
      ' → 截止 ' + (report.scope.cutoffAlias || '—') + ' · 区间后排除 ' + report.scope.excludedAfterCutoffCount + ' 轮';
    var table = document.createElement('table');
    table.className = 'w08-table';
    var thead = document.createElement('thead');
    var headRow = document.createElement('tr');
    ['线别', '归属 / 可比'].concat(report.rounds.map(function (round) {
      return round.roundAlias + ' · ' + round.generatedAt;
    })).forEach(function (label) {
      var th = document.createElement('th');
      th.textContent = label;
      headRow.append(th);
    });
    thead.append(headRow);
    table.append(thead);
    var tbody = document.createElement('tbody');
    report.lineTrends.forEach(function (trend) {
      var tr = document.createElement('tr');
      tr.dataset.line = trend.line;
      tr.dataset.contextCompatible = trend.contextCompatible ? 'true' : 'false';
      tr.append(h('td', null, trend.lineLabel));
      var meta = h('td', null, trend.contextCompatible ? '可比' : '待复核：' + trend.contextReasons.map(function (r) { return r.label; }).join('、'));
      meta.dataset.context = trend.contextCompatible ? 'compatible' : 'review';
      tr.append(meta);
      trend.rounds.forEach(function (round) {
        var cell = h('td', 'w08-trend-cell');
        cell.dataset.roundAlias = round.roundAlias;
        cell.dataset.status = round.status;
        if (!round.present) {
          cell.append(h('div', null, '缺少线'));
        } else if (round.status === 'not-run' || round.sourceType === 'unavailable') {
          cell.append(h('div', null, round.statusLabel + ' / ' + round.attributionLabel));
          cell.append(h('div', 'w08-trend-meta', '原因：' + (round.causeLabel || '未运行')));
        } else {
          cell.append(h('div', null, round.statusLabel + ' · ' + round.attributionLabel));
          cell.append(h('div', 'w08-trend-meta', '测试 ' + (round.counts ? round.counts.total + '（' + round.counts.passed + '/' + round.counts.failed + '/' + round.counts.skipped + '）' : '—') +
            ' · 耗时 ' + (round.durationMs === null ? '—' : core.w08FormatDuration(round.durationMs))));
          cell.append(h('div', 'w08-trend-meta', 'CPU ' + (round.cpuAvgPct === null ? '—' : core.formatNumber(round.cpuAvgPct, 2) + '%') +
            ' / RSS ' + (round.memoryPeakMB === null ? '—' : core.formatNumber(round.memoryPeakMB, 2) + ' MB')));
          if (round.version) {
            cell.append(h('div', 'w08-trend-meta', '目标版本 ' + (round.version.targetHash ? round.version.targetHash.slice(0, 12) : '未提供') +
              ' · 适配器 ' + round.version.adapterVersionAlias));
          }
        }
        tr.append(cell);
      });
      tbody.append(tr);
    });
    table.append(tbody);
    dom.w08TrendTable.append(table);
  }

  function renderW08Project(report) {
    if (dom.w08TargetShaInput.value !== state.w08.targetInput) dom.w08TargetShaInput.value = state.w08.targetInput;
    var project = report ? report.projectChecks : null;
    dom.w08SummaryClearBtn.disabled = !(state.w08.archive && state.w08.archive.projectSummary);
    dom.w08ProjectResult.replaceChildren();
    if (!project || !project.analysis) {
      dom.w08ProjectChip.textContent = '未载入摘要';
      dom.w08ProjectResult.dataset.ready = '';
      dom.w08ProjectResult.append(h('p', null, '未载入项目级本地检查摘要；与上方 W07 轮次相互独立，不自动关联，不扫描目录或日志。'));
      if (project && project.targetCommit && project.targetCommit.status === 'invalid') {
        dom.w08ProjectResult.append(h('p', 'w08-meta', '目标提交 SHA 格式无效（需完整 40 位或 64 位十六进制 Git SHA，不接受短前缀）；不授予合并结论。'));
      }
      return;
    }
    var analysis = project.analysis;
    dom.w08ProjectResult.dataset.syntheticDemo = analysis.syntheticDemo ? 'true' : 'false';
    if (analysis.syntheticDemo) {
      dom.w08ProjectChip.textContent = '合成演示摘要 · 非真实就绪';
    } else {
      dom.w08ProjectChip.textContent = analysis.localEvidenceReady
        ? '本地证据声明完整（不授予合并结论）'
        : '存在阻断/未验证（不授予合并结论）';
    }
    dom.w08ProjectResult.dataset.ready = analysis.localEvidenceReady ? 'true' : 'false';
    if (analysis.syntheticDemo) {
      dom.w08ProjectResult.append(h('p', 'w08-demo-banner', '合成演示摘要（非真实本地检查证据）：w08_synthetic_demo=true，本地就绪声明始终为否，不得作为真实本地检查证据；不授予合并结论。'));
    }
    dom.w08ProjectResult.append(h('p', null, '本地证据齐备/就绪声明（非合并结论）：' + (analysis.localEvidenceReady ? '是' : '否') +
      ' · ' + analysis.localEvidenceReadyLabel));
    dom.w08ProjectResult.append(h('p', 'w08-meta', '就绪语义：仅表达 summary.json 声明字段的完整度，未核验实际日志、签名或运行，不授予合并结论。'));
    dom.w08ProjectResult.append(h('p', 'w08-meta', project.notice));
    dom.w08ProjectResult.append(h('p', null, '目标提交核对：' + analysis.targetCommit.label +
      (analysis.targetCommit.value ? '（' + analysis.targetCommit.value + '）' : '') +
      ' · start=' + (analysis.targetCommit.matchedStart ? '匹配' : '未匹配') +
      ' · final=' + (analysis.targetCommit.matchedFinal ? '匹配' : '未匹配')));
    dom.w08ProjectResult.append(h('p', 'w08-meta', '起止：' + analysis.sourceSummary.startedAt + ' → ' + analysis.sourceSummary.finishedAt +
      ' · 时长 ' + (analysis.sourceSummary.durationMs === null ? '无效/倒置' : core.formatNumber(analysis.sourceSummary.durationMs, 3) + ' ms') +
      ' · 平台类别 ' + analysis.sourceSummary.platformClass + ' · Python ' + analysis.sourceSummary.pythonMajorMinor +
      ' · 来源摘要指纹 ' + analysis.sourceSummary.sourceHash));
    dom.w08ProjectResult.append(h('p', 'w08-meta', 'checkout：start ' + analysis.checkout.start.head + '（' + (analysis.checkout.start.dirty ? 'dirty' : 'clean') +
      '） / final ' + analysis.checkout.final.head + '（' + (analysis.checkout.final.dirty ? 'dirty' : 'clean') +
      '） · 一致=' + (analysis.checkout.consistent ? '是' : '否') +
      ' · clean_commit 声明=' + (analysis.cleanCommit.declared ? 'true' : 'false') +
      ' 计算=' + (analysis.cleanCommit.computed ? 'true' : 'false') +
      ' 一致=' + (analysis.cleanCommit.consistent ? '是' : '否')));
    var table = document.createElement('table');
    table.className = 'w08-table';
    var thead = document.createElement('thead');
    var headRow = document.createElement('tr');
    ['suite', '声明', '结果', '退出状态', '退出码', '脚本 SHA-256 指纹'].forEach(function (label) {
      var th = document.createElement('th');
      th.textContent = label;
      headRow.append(th);
    });
    thead.append(headRow);
    table.append(thead);
    var tbody = document.createElement('tbody');
    analysis.suites.forEach(function (suite) {
      var tr = document.createElement('tr');
      tr.dataset.suite = suite.name;
      tr.dataset.exitStatus = suite.exitStatus;
      [
        suite.name,
        suite.declared ? '是' : '否',
        suite.resultPresent ? '是' : '否',
        suite.statusLabel,
        suite.exitCode === null ? '—' : String(suite.exitCode),
        suite.scriptSha256 || '缺失'
      ].forEach(function (value) {
        var td = document.createElement('td');
        td.textContent = value;
        tr.append(td);
      });
      tbody.append(tr);
    });
    table.append(tbody);
    var tableScroll = h('div', 'table-scroll');
    tableScroll.append(table);
    dom.w08ProjectResult.append(tableScroll);
    if (analysis.blockers.length) {
      var blockers = h('ul', 'w08-blocker-list');
      analysis.blockers.forEach(function (item) {
        var li = h('li', null, '[' + item.code + '] ' + item.text);
        li.dataset.code = item.code;
        blockers.append(li);
      });
      dom.w08ProjectResult.append(blockers);
    } else {
      dom.w08ProjectResult.append(h('p', 'w08-meta', '未发现阻断项；仅作本地证据分析，不授予合并结论。'));
    }
    dom.w08ProjectResult.append(h('p', 'w08-meta', analysis.notice));
  }

  function updateW08ExportButtons(archive, report) {
    var hasContent = !!(archive && (archive.rounds.length > 0 || archive.projectSummary || archive.targetCommit));
    dom.w08ExportArchiveBtn.disabled = !hasContent;
    var reportReady = !!(report && report.scope.selectionValid && hasContent);
    dom.w08ExportMdBtn.disabled = !reportReady;
    dom.w08ExportJsonBtn.disabled = !reportReady;
  }

  function updateW08ScopeSummary(archive, report) {
    if (!archive) {
      dom.w08ScopeSummary.textContent = '仅使用显式选择的本地 W07 回执/质量档案与项目级 summary.json；不自动保存、不联网、不扫描目录、不自动关联轮次。';
      return;
    }
    var parts = [
      report.scope.sourceModeLabel,
      '档案 ' + archive.rounds.length + ' 轮',
      '区间 ' + (report.scope.baselineAlias || '—') + ' → ' + (report.scope.cutoffAlias || '—') +
        '（' + report.scope.windowRoundCount + ' 轮，区间后排除 ' + report.scope.excludedAfterCutoffCount + ' 轮）'
    ];
    if (!report.scope.selectionValid) parts.push('选择无效：' + report.scope.selectionMessage);
    if (report.scope.comparisonAvailable) parts.push('至少 2 轮可比较');
    else parts.push('区间不足 2 轮，无可比回归结论');
    if (report.demo.present) parts.push('合成演示不计入真实结论');
    if (archive.projectSummary) {
      parts.push((report.projectChecks.analysis && report.projectChecks.analysis.syntheticDemo)
        ? '项目摘要为合成演示（非真实证据，不自动关联 W07 轮次）'
        : '项目级本地检查独立展示，不自动关联 W07 轮次');
    }
    parts.push('仅内存、不保存、不联网、不执行导入内容');
    dom.w08ScopeSummary.textContent = parts.join(' · ');
  }

  function updateW08EntrySummary(result) {
    if (!dom.w08EntrySummary) return;
    var archive = state.w08.archive;
    if (!archive) {
      dom.w08EntrySummary.textContent = '尚未载入质量档案 · 仅显式本地文件';
      return;
    }
    var built = result && result.report ? result : null;
    if (!built && dom.w08Panel && !dom.w08Panel.hidden) {
      built = w08ComputeReport();
    }
    if (!built || !built.report) {
      dom.w08EntrySummary.textContent = '质量档案已载入（' + archive.rounds.length + ' 轮）· 仅内存';
      return;
    }
    var report = built.report;
    var active = w08ActiveView(report);
    var parts = [];
    if (report.demo.present) {
      parts.push('合成多轮样例（非实测）', archive.rounds.length + ' 轮', '真实发现 0', '演示 ' + report.demo.findings.length);
    } else {
      parts.push(archive.rounds.length + ' 轮档案');
      if (report.scope.selectionValid) {
        parts.push('区间 ' + report.scope.windowRoundCount + ' 轮（' + (report.scope.baselineAlias || '—') + '→' + (report.scope.cutoffAlias || '—') + '）');
        if (!report.summary.comparisonAvailable) parts.push('轮次不足/暂无可比结论');
        else parts.push('真实发现 ' + report.summary.findingsTotal + ' · 复验 ' + report.summary.verificationCount);
      } else {
        parts.push('选择无效');
      }
    }
    if (archive.projectSummary) {
      var projectAnalysis = report.projectChecks.analysis;
      if (projectAnalysis && projectAnalysis.syntheticDemo) {
        parts.push('项目摘要合成演示（非真实就绪，不授予合并结论）');
      } else {
        var ready = projectAnalysis && projectAnalysis.localEvidenceReady;
        parts.push('项目摘要独立' + (ready ? '（声明证据完整，不授予合并结论）' : '（存在阻断，不授予合并结论）'));
      }
    }
    dom.w08EntrySummary.textContent = parts.join(' · ');
  }

  function syncW08Controls() {
    dom.w08LineFilter.value = state.w08.filter.line;
    dom.w08CategoryFilter.value = state.w08.filter.category;
    dom.w08PriorityFilter.value = state.w08.filter.priority;
    if (dom.w08QueryInput.value !== state.w08.filter.query) dom.w08QueryInput.value = state.w08.filter.query;
    if (dom.w08TargetShaInput.value !== state.w08.targetInput) dom.w08TargetShaInput.value = state.w08.targetInput;
  }

  function renderW08View() {
    if (!dom.w08Panel) return;
    syncW08Controls();
    var result = w08ComputeReport();
    var archive = result ? result.archive : null;
    var report = result && result.report ? result.report : null;
    updateW08ScopeSummary(archive, report);
    renderW08Rounds(archive, report);
    renderW08Findings(archive, report);
    renderW08Trends(archive, report);
    renderW08Project(report);
    updateW08ExportButtons(archive, report);
    updateW08EntrySummary(result);
  }

  function openW08View() {
    setView('w08');
    renderW08View();
    if (dom.w08Panel) dom.w08Panel.focus({ preventScroll: true });
  }

  function closeW08View() {
    setView('workbench');
    if (dom.w08OpenBtn && !dom.w08OpenBtn.hidden) dom.w08OpenBtn.focus({ preventScroll: true });
    else if (dom.w08OpenTopBtn) dom.w08OpenTopBtn.focus({ preventScroll: true });
  }

  function triggerW08Download(filename, text, mime) {
    var blob = new Blob([text], { type: mime });
    var url = URL.createObjectURL(blob);
    var link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.rel = 'noopener';
    document.body.append(link);
    link.click();
    document.body.removeChild(link);
    window.setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
  }

  function w08TextBytes(text) {
    return new TextEncoder().encode(String(text)).length;
  }

  async function handleW08ArchiveSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.w08.importSeq + 1;
    state.w08.importSeq = seq;
    if (list.length !== 1 || typeof list[0].size !== 'number' || list[0].size < 0 || list[0].size > core.W08_MAX_ARCHIVE_BYTES) {
      w08SetAlert('载入质量档案失败：仅选择 1 份不超过 4 MiB 的 W08 档案 JSON；当前档案保持不变。');
      return;
    }
    try {
      var text = await list[0].text();
      if (seq !== state.w08.importSeq) return;
      var parsed = core.parseW08ArchiveText(text);
      if (!parsed.ok) {
        w08SetAlert('载入质量档案失败：W08 档案校验未通过（脱敏错误，错误数 ' + (parsed.errorCount || 1) + '）；当前档案保持不变。');
        return;
      }
      state.w08.archive = parsed.archive;
      state.w08.receipts = Object.create(null);
      state.w08.targetInput = parsed.archive.targetCommit || '';
      state.w08.filter = { line: 'all', category: 'all', priority: 'all', query: '' };
      state.w08.evidenceDetail = null;
      state.w08.baselineKey = null;
      state.w08.cutoffKey = null;
      w08SyncSelection();
      w08SetAlert(null);
      renderW08View();
      w08SetStatus('已载入 W08 脱敏质量档案（仅内存；未随档案载入原始 W07 回执，只展示脱敏别名与哈希证据）。');
      showToast('已载入 W08 质量档案（仅内存，不保存、不联网）');
    } catch (error) {
      if (seq !== state.w08.importSeq) return;
      w08SetAlert('载入质量档案失败：无法读取所选本地文件；当前档案保持不变。');
    }
  }

  async function handleW08ReceiptsSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.w08.importSeq + 1;
    state.w08.importSeq = seq;
    var maxFile = core.MAX_FILE_BYTES;
    var maxTotal = core.W08_MAX_ARCHIVE_BYTES;
    var total = 0;
    var basicOk = list.length >= 1 && list.length <= 8;
    for (var i = 0; i < list.length; i += 1) {
      var size = list[i] && list[i].size;
      if (typeof size !== 'number' || !Number.isFinite(size) || size < 0 || size > maxFile) basicOk = false;
      else total += size;
    }
    if (total > maxTotal) basicOk = false;
    if (!basicOk) {
      w08SetAlert('追加失败：一次选择 1–8 份 W07 回执，每份不超过 1 MiB 且合计不超过 4 MiB；当前档案保持不变。');
      return;
    }
    try {
      var texts = await Promise.all(list.map(function (file) { return file.text(); }));
      if (seq !== state.w08.importSeq) return;
      var parsedReceipts = [];
      var roundKeys = Object.create(null);
      var errorTotal = 0;
      for (var j = 0; j < texts.length; j += 1) {
        var parsed = core.parseW07ReceiptText(texts[j]);
        if (!parsed.ok) { errorTotal += parsed.errorCount || 1; break; }
        var key = core.w08RoundKeyForReceipt(parsed.receipt);
        if (!key || roundKeys[key]) {
          w08SetAlert('追加失败：所选回执包含重复轮次，已拒绝整批；当前档案保持不变。');
          return;
        }
        roundKeys[key] = true;
        parsedReceipts.push(parsed.receipt);
      }
      if (errorTotal > 0) {
        w08SetAlert('追加失败：W07 回执校验未通过（脱敏错误，错误数 ' + errorTotal + '），已拒绝整批；当前档案保持不变。');
        return;
      }
      var reconciled = core.w08ReattachReceipts(state.w08.archive, parsedReceipts, {
        attachedKeys: Object.keys(state.w08.receipts || {})
      });
      if (!reconciled.ok) {
        var reconcileMsg = reconciled.errors && reconciled.errors[0] && reconciled.errors[0].message
          ? reconciled.errors[0].message : 'W08 档案构建失败（脱敏错误）';
        w08SetAlert('追加失败：' + reconcileMsg + '；已拒绝整批，当前档案保持不变。');
        return;
      }
      var addedCount = reconciled.addedKeys.length;
      var reattachedCount = reconciled.reattachedKeys.length;
      var previousArchive = state.w08.archive;
      reconciled.actions.forEach(function (action) {
        var receipt = parsedReceipts[action.index];
        if (receipt) state.w08.receipts[action.roundKey] = receipt;
      });
      if (addedCount > 0) {
        state.w08.archive = reconciled.archive;
        state.w08.targetInput = state.w08.archive.targetCommit || state.w08.targetInput || '';
        state.w08.cutoffKey = state.w08.archive.rounds.length ? state.w08.archive.rounds[state.w08.archive.rounds.length - 1].roundKey : null;
        state.w08.baselineKey = state.w08.baselineKey && state.w08.archive.rounds.some(function (r) { return r.roundKey === state.w08.baselineKey; })
          ? state.w08.baselineKey : (state.w08.archive.rounds.length ? state.w08.archive.rounds[0].roundKey : null);
        state.w08.evidenceDetail = null;
        w08SyncSelection();
      } else {
        // 仅重关联：轮数/基线/截止/筛选/目标/摘要/历史档案保持不变，仅恢复原始 W07 定位。
        state.w08.archive = previousArchive;
        w08SyncSelection();
      }
      w08SetAlert(null);
      renderW08View();
      if (addedCount === 0) {
        w08SetStatus('已将 ' + reattachedCount + ' 份原始 W07 回执重新关联到已存轮次（已核对轮次键、来源哈希与重建摘要一致；不增加轮数、不覆盖历史，仅恢复原始定位）。');
        showToast('已重新关联原始 W07 回执（仅恢复定位，不增加轮数）');
      } else {
        w08SetStatus('已追加 ' + addedCount + ' 轮 W07 回执' + (reattachedCount > 0 ? '，并重新关联 ' + reattachedCount + ' 份原始回执' : '') +
          '（仅内存；按时间排序；同键冲突/重复/混源/超限整批拒绝）。');
        showToast('已追加 W07 回执到 W08 质量档案（仅内存）');
      }
    } catch (error) {
      if (seq !== state.w08.importSeq) return;
      w08SetAlert('追加失败：无法读取所选本地文件；当前档案保持不变。');
    }
  }

  async function handleW08SummarySelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    if (list.length !== 1 || typeof list[0].size !== 'number' || list[0].size < 0 || list[0].size > core.W08_MAX_SUMMARY_BYTES) {
      w08SetAlert('项目摘要导入失败：仅选择 1 份不超过 1 MiB 的 summary.json；当前档案与摘要保持不变。');
      return;
    }
    try {
      var text = await list[0].text();
      var parsed = core.parseW08LocalChecksSummaryText(text);
      if (!parsed.ok) {
        w08SetAlert('项目摘要导入失败：summary.json 校验未通过（脱敏错误，错误数 ' + (parsed.errorCount || 1) + '）；当前档案与摘要保持不变。');
        return;
      }
      var summaryMergeOptions = { projectSummary: parsed.summary };
      var summaryTargetValue = w08TargetNormalizedValue();
      if (summaryTargetValue !== undefined) summaryMergeOptions.targetCommit = summaryTargetValue;
      var merged = core.w08MergeArchive(state.w08.archive, [], summaryMergeOptions);
      if (!merged.ok) {
        w08SetAlert('项目摘要导入失败：无法写入质量档案（脱敏错误）；当前档案与摘要保持不变。');
        return;
      }
      state.w08.archive = merged.archive;
      w08SyncSelection();
      w08SetAlert(null);
      renderW08View();
      if (parsed.summary.syntheticDemo) {
        w08SetStatus('已载入合成演示摘要（非真实本地检查证据，就绪声明始终为否；独立分析，不授予合并结论）。');
      } else {
        w08SetStatus('已载入项目级本地检查摘要（仅声明完整度分析，未核验实际日志/签名，不授予合并结论；不自动关联 W07 轮次，不读取同目录/日志）。');
      }
      showToast(parsed.summary.syntheticDemo ? '已载入合成演示摘要（非真实证据）' : '已载入项目级 summary.json 摘要（独立分析）');
    } catch (error) {
      w08SetAlert('项目摘要导入失败：无法读取所选本地文件；当前档案与摘要保持不变。');
    }
  }

  function loadW08SyntheticSample() {
    var archive = core.w08BuildSyntheticArchive();
    if (!archive) {
      w08SetAlert('无法载入多轮合成故障样例（脱敏错误）；当前档案保持不变。');
      return;
    }
    state.w08 = createDefaultW08State();
    state.w08.archive = archive;
    state.w08.baselineKey = archive.rounds[0].roundKey;
    state.w08.cutoffKey = archive.rounds[archive.rounds.length - 1].roundKey;
    w08SetAlert(null);
    renderW08View();
    w08SetStatus('已载入 4 轮合成故障样例（非实测）：真实 findings/counts 为空，演示发现单列并 excludedFromReal；不代表真实故障/恢复/退化。');
    showToast('已载入 W08 多轮合成故障样例（非实测）');
  }

  function clearW08Archive() {
    state.w08.importSeq += 1;
    state.w08 = createDefaultW08State();
    w08SetAlert(null);
    renderW08View();
    w08SetStatus('已清空 W08 质量档案（仅内存；不影响 W07 档案）。');
  }

  function removeW08Summary() {
    if (!state.w08.archive || !state.w08.archive.projectSummary) return;
    var removeOptions = { projectSummary: null };
    var removeTargetValue = w08TargetNormalizedValue();
    if (removeTargetValue !== undefined) removeOptions.targetCommit = removeTargetValue;
    var merged = core.w08MergeArchive(state.w08.archive, [], removeOptions);
    if (!merged.ok) {
      w08SetAlert('移除项目摘要失败（脱敏错误）；当前档案保持不变。');
      return;
    }
    state.w08.archive = (merged.archive.rounds.length === 0 && !merged.archive.projectSummary && merged.archive.targetCommit === null)
      ? null : merged.archive;
    w08SyncSelection();
    w08SetAlert(null);
    renderW08View();
    w08SetStatus('已移除项目级本地检查摘要；W07 轮次保持独立不变。');
  }

  function w08ExportArchive() {
    var archive = w08EffectiveArchive();
    if (!archive) return;
    var serialized = core.w08SerializeArchive(archive);
    if (serialized === null) {
      w08SetAlert('导出档案失败：档案校验未通过（脱敏错误）。');
      return;
    }
    if (w08TextBytes(serialized) > core.W08_MAX_ARCHIVE_BYTES) {
      w08SetAlert('导出档案失败：超过 4 MiB 导出上限；请移除部分轮次或摘要后再导出。');
      return;
    }
    var names = core.getW08FileNames();
    triggerW08Download(names.archive, serialized, 'application/json;charset=utf-8');
    showToast('已由你主动导出 W08 脱敏历史档案：' + names.archive);
  }

  function w08ExportReport(format) {
    var archive = w08EffectiveArchive();
    if (!archive) return;
    var built = core.w08BuildQualityReport(archive, {
      baselineKey: state.w08.baselineKey,
      cutoffKey: state.w08.cutoffKey,
      targetCommit: state.w08.targetInput
    });
    if (!built.ok || !built.report.scope.selectionValid) {
      w08SetAlert('导出报告失败：请选择有效基线/截止轮次（至少需要可分析区间）。');
      return;
    }
    var isJson = format === 'json';
    var text = isJson ? built.json : built.markdown;
    if (w08TextBytes(text) > core.W08_MAX_ARCHIVE_BYTES) {
      w08SetAlert('导出报告失败：超过 4 MiB 导出上限；请缩小轮次区间后再导出。');
      return;
    }
    var names = core.getW08FileNames();
    var filename = isJson ? names.json : names.markdown;
    triggerW08Download(filename, text, isJson ? 'application/json;charset=utf-8' : 'text/markdown;charset=utf-8');
    showToast('已由你主动导出 W08 脱敏质量报告：' + filename);
  }

  function w08ShowEvidence(findingId) {
    state.w08.evidenceDetail = findingId;
    renderW08Findings(state.w08.lastArchive, state.w08.lastReport);
    if (dom.w08EvidenceDetail && !dom.w08EvidenceDetail.hidden) {
      try { dom.w08EvidenceDetail.scrollIntoView({ block: 'nearest' }); } catch (error) { /* 无滚动 */ }
      try { dom.w08EvidenceDetail.focus({ preventScroll: true }); } catch (error) { /* 焦点不可用 */ }
    }
  }

  function w08OpenW07Evidence(findingId) {
    var report = state.w08.lastReport;
    var finding = w08FindingById(report, findingId);
    if (!finding) return;
    var ctx = w08RawContextForFinding(report, finding);
    if (!ctx || !ctx.receipt) {
      w08ShowEvidence(findingId);
      w08SetStatus('原始 W07 回执未随档案载入；无法打开 W07 原始任务/日志，已显示脱敏证据详情（不伪造）。');
      return;
    }
    applyW07Archive([{ receipt: ctx.receipt, order: 0 }], '已从 W08 定位 W07 脱敏回执（仅内存）。');
    state.w07.filter = { line: finding.line, status: 'all', query: ctx.test ? ctx.test.id : '' };
    syncW07Controls();
    renderW07Filtered();
    renderW07Compare();
    updateW07EntrySummary();
    openW07View();
    w07SetAlert(null);
    w07SetStatus('已从 W08 定位到 ' + ctx.roundAlias + ' / ' + finding.line + (ctx.test ? ' / ' + ctx.test.id : '') + '（仅内存脱敏回执）。');
    showToast('已在 W07 定位对应轮次/线别/测试');
  }

  function w08OpenW01Evidence(findingId) {
    var report = state.w08.lastReport;
    var finding = w08FindingById(report, findingId);
    if (!finding) return;
    var ctx = w08RawContextForFinding(report, finding);
    if (!ctx || !ctx.receipt) {
      w08ShowEvidence(findingId);
      w08SetStatus('原始 W07 回执未随档案载入；无法打开 W01 任务，已显示脱敏证据详情（不伪造）。');
      return;
    }
    var dataset = core.adaptW07ToObservedDataset(ctx.receipt, { line: finding.line });
    if (!dataset) {
      w08SetStatus('该线在原始回执中为未运行/未接入缺口；不作为真实任务打开，已显示脱敏证据详情。');
      w08ShowEvidence(findingId);
      return;
    }
    adoptDataset(dataset, {
      viewer: { kind: 'w07', label: 'W08 证据 · ' + ctx.roundAlias + ' · ' + finding.line + ' 线' }
    });
    state.filters = core.defaultFilters();
    state.filters.line = finding.line;
    if (ctx.test && (ctx.test.status === 'failed' || ctx.test.status === 'skipped')) state.filters.status = ctx.test.status;
    setFilterControls();
    updateLineButtons();
    if (ctx.task) state.selectedTaskId = ctx.task.id;
    state.logScope = 'task';
    state.focusedLogId = ctx.log ? ctx.log.id : (ctx.failure ? ctx.failure.logId : null);
    renderResults();
    setView('workbench');
    showToast('已从 W08 定位 W01 任务/测试' + (state.focusedLogId ? ' 与脱敏日志' : ''));
  }

  function w08OpenLogEvidence(findingId) {
    var report = state.w08.lastReport;
    var finding = w08FindingById(report, findingId);
    if (!finding) return;
    var ctx = w08RawContextForFinding(report, finding);
    if (!ctx || !ctx.receipt || !ctx.log) {
      w08ShowEvidence(findingId);
      w08SetStatus('当前证据未随档案载入可定位的原始脱敏日志；已显示脱敏证据详情（不伪造日志）。');
      return;
    }
    var dataset = core.adaptW07ToObservedDataset(ctx.receipt, { line: finding.line });
    if (!dataset) {
      w08SetStatus('该线未运行/未接入，无日志可定位；已显示脱敏证据详情。');
      w08ShowEvidence(findingId);
      return;
    }
    adoptDataset(dataset, {
      viewer: { kind: 'w07', label: 'W08 日志 · ' + ctx.roundAlias + ' · ' + finding.line + ' 线' }
    });
    state.filters = core.defaultFilters();
    state.filters.line = finding.line;
    setFilterControls();
    updateLineButtons();
    state.selectedTaskId = ctx.log.taskId;
    state.logScope = 'task';
    state.focusedLogId = ctx.log.id;
    renderResults();
    setDiagnosisAnchorFromLog(ctx.log.id, true);
    if (!dom.diagnosisPanel.hidden) dom.diagnosisPanel.focus({ preventScroll: true });
    setView('workbench');
    showToast('已从 W08 定位 W02 脱敏日志');
  }

  function w08OpenRoundW07(roundKey) {
    var receipt = state.w08.receipts[roundKey];
    if (!receipt) {
      w08SetStatus('原始 W07 回执未随档案载入；无法打开该轮原始任务/日志，仅保留脱敏快照与证据别名。');
      return;
    }
    applyW07Archive([{ receipt: receipt, order: 0 }], '已从 W08 打开该轮 W07 脱敏回执（仅内存）。');
    openW07View();
    w07SetAlert(null);
    showToast('已在 W07 打开该轮脱敏回执');
  }

  function w08RemoveRound(roundKey) {
    if (!state.w08.archive) return;
    var removed = core.w08RemoveRound(state.w08.archive, roundKey);
    if (!removed.ok) {
      w08SetAlert('移除轮次失败（脱敏错误）；当前档案保持不变。');
      return;
    }
    delete state.w08.receipts[roundKey];
    state.w08.archive = (removed.archive.rounds.length === 0 && !removed.archive.projectSummary && removed.archive.targetCommit === null)
      ? null : removed.archive;
    if (!state.w08.archive) {
      state.w08.baselineKey = null;
      state.w08.cutoffKey = null;
    } else {
      w08SyncSelection();
    }
    state.w08.evidenceDetail = null;
    w08SetAlert(null);
    renderW08View();
    w08SetStatus('已移除该轮次（仅内存；不改写原始 W07 回执；可重新载入档案或恢复合成样例）。');
  }

  function refreshW08FindingView() {
    renderW08Findings(state.w08.lastArchive, state.w08.lastReport);
  }

  // ===== W09 分线巡检与告警（只读内存视图、显式本地文件、脱敏导出） =====
  function w09SetAlert(message) {
    if (!dom.w09Alert) return;
    if (!message) {
      dom.w09Alert.hidden = true;
      dom.w09AlertText.textContent = '';
      return;
    }
    dom.w09AlertText.textContent = message;
    dom.w09Alert.hidden = false;
  }

  function w09SetStatus(message) {
    if (dom.w09Status) dom.w09Status.textContent = message || '—';
  }

  function w09Badge(text, kind) {
    var badge = h('span', 'w08-badge', text);
    badge.dataset.kind = kind || '';
    return badge;
  }

  function w09StatusKind(status) {
    if (status === 'persistent' || status === 'recurrence') return 'error';
    if (status === 'recovered') return 'passed';
    return 'warning';
  }

  function w09UniqueDays(w09State) {
    var seen = Object.create(null);
    var days = [];
    if (!w09State || !Array.isArray(w09State.runs)) return days;
    w09State.runs.forEach(function (run) {
      if (!seen[run.day]) { seen[run.day] = true; days.push(run.day); }
    });
    days.sort();
    return days;
  }

  function w09CurrentFollowUp(w09State) {
    if (!w09State) return 0;
    return w09State.alerts.filter(function (a) { return a.status !== 'recovered'; }).length;
  }

  function updateW09EntrySummary() {
    if (!dom.w09EntrySummary) return;
    var w09State = state.w09.state;
    if (!w09State) {
      dom.w09EntrySummary.textContent = '尚未载入巡检状态 · 仅显式本地文件';
      return;
    }
    var days = w09UniqueDays(w09State);
    var report = state.w09.lastReport;
    if (!report) {
      var day = state.w09.day || w09State.lastDay;
      if (day) {
        var built = core.w09BuildDailyReport(w09State, day);
        if (built.ok) report = built.report;
      }
    }
    var parts = [];
    if (report) {
      parts.push(report.synthetic ? '合成演示（非实测）' : (report.executionSummary.anyReplay && !report.executionSummary.anyRealExecuted ? '离线回放（未执行）' : '本地脱敏实测'));
      parts.push(report.day + '（UTC 日末快照）');
      parts.push('当日轮次 ' + report.runs.length);
      parts.push('跟进 ' + report.summary.followUpCount);
      if (report.summary.recoveredCount > 0) parts.push('已恢复 ' + report.summary.recoveredCount);
      if (report.summary.pendingCount > 0) parts.push('待确认 ' + report.summary.pendingCount);
      if (report.historyRestorable === false) parts.push('历史不可完整还原');
    } else {
      parts.push(w09State.synthetic ? '合成演示（非实测）' : '本地脱敏实测');
      parts.push(days.length + ' 个 UTC 日');
      parts.push('跟进 ' + w09CurrentFollowUp(w09State));
    }
    dom.w09EntrySummary.textContent = parts.join(' · ');
  }

  function w09FilteredAlerts(report) {
    if (!report) return [];
    var filter = state.w09.filter;
    var query = String(filter.query || '').trim().toLowerCase();
    return report.alerts.filter(function (alert) {
      if (filter.line !== 'all' && alert.line !== filter.line) return false;
      if (filter.status !== 'all' && alert.status !== filter.status) return false;
      if (filter.type !== 'all' && alert.type !== filter.type) return false;
      if (!query) return true;
      var haystack = [
        alert.alertId, alert.typeLabel, alert.statusLabel, alert.lineLabel,
        alert.targetAlias || '', alert.testAlias || '', alert.classification,
        alert.initialJudgement.summary, alert.action, alert.blockedByGapLabel || '',
        alert.retestSummaryLabel || ''
      ].join(' ').toLowerCase();
      return haystack.indexOf(query) !== -1;
    });
  }

  function renderW09SummaryStrip(report) {
    if (!dom.w09SummaryStrip) return;
    dom.w09SummaryStrip.textContent = '';
    if (!report) return;
    var s = report.summary;
    var items = [
      ['new', '当日新增', s.dayNewAlertCount],
      ['merged', '当日去重合并', s.dayMergedObservationCount],
      ['recoveredDay', '当日恢复', s.dayRecoveredCount],
      ['recurrenceDay', '当日复发', s.dayRecurrenceCount],
      ['coverage', '截至当日覆盖缺失', s.coverageMissingCount],
      ['followUp', '仍需跟进', s.followUpCount],
      ['pending', '待确认', s.pendingCount],
      ['persistent', '持续', s.persistentCount],
      ['confirmed', '确认回归', s.confirmedRegressionCount],
      ['transientNoise', '单次抖动消退', s.transientNoiseRecoveredCount],
      ['retests', '当日复验', s.dayRetestCount],
      ['stateAlerts', '截至当日末累计告警', s.stateAlertsTotal]
    ];
    items.forEach(function (item) {
      var pill = h('span', 'w08-summary-pill w09-summary-pill');
      pill.dataset.metric = item[0];
      pill.append(h('span', '', item[1]), h('strong', '', String(item[2])));
      dom.w09SummaryStrip.append(pill);
    });
  }

  function renderW09Alerts(report) {
    if (!dom.w09AlertList) return;
    dom.w09AlertList.textContent = '';
    if (!report) {
      if (dom.w09AlertsChip) dom.w09AlertsChip.textContent = '0 条告警';
      if (dom.w09FilterMeta) dom.w09FilterMeta.textContent = '尚未载入巡检状态。';
      dom.w09AlertList.append(h('p', 'w08-note', '尚未载入巡检状态；请导入显式本地 W09 巡检状态/日报 JSON 或载入合成演示样例。'));
      return;
    }
    var filtered = w09FilteredAlerts(report);
    if (dom.w09AlertsChip) dom.w09AlertsChip.textContent = (report.alerts ? report.alerts.length : 0) + ' 条告警（去重稳定身份）';
    if (dom.w09FilterMeta) {
      dom.w09FilterMeta.textContent = '当前筛选显示 ' + filtered.length + ' / ' + report.alerts.length + ' 条；告警身份跨轮次/跨日稳定，重复观测合并计数，状态随独立轮次与复验更新。';
    }
    if (!report.alerts.length) {
      dom.w09AlertList.append(h('p', 'w08-note', '当前状态尚无告警记录；继续巡检后将按稳定身份去重与延续历史。'));
      return;
    }
    if (!filtered.length) {
      dom.w09AlertList.append(h('p', 'w08-note', '当前筛选条件下没有匹配告警；可重置筛选。'));
      return;
    }
    filtered.forEach(function (alert) {
      var row = h('article', 'w09-alert-row');
      row.dataset.alertId = alert.alertId;
      row.dataset.priority = alert.priority;
      row.dataset.selected = state.w09.selectedAlertId === alert.alertId ? 'true' : 'false';
      var head = h('div', 'w08-finding-head');
      head.append(
        w09Badge(alert.priorityLabel, alert.priority),
        w09Badge(alert.typeLabel, alert.type === 'failure' ? 'error' : (alert.type === 'slowdown' ? 'warning' : 'info')),
        w09Badge(alert.statusLabel, w09StatusKind(alert.status)),
        h('span', 'w08-finding-id', alert.alertId),
        h('span', '', alert.lineLabel + (alert.targetAlias ? ' · ' + alert.targetAlias : '') + (alert.testAlias ? ' / ' + alert.testAlias : ''))
      );
      row.append(head);
      row.append(h('p', '', '初判：' + alert.initialJudgement.summary));
      row.append(h('p', '', '首次 ' + alert.firstSeenAt + ' → 最近 ' + alert.lastSeenAt +
        '（UTC 日 ' + alert.firstSeenDay + '→' + alert.lastSeenDay + '）· 出现 ' + alert.occurrences +
        ' 次 · 确认 ' + alert.confirmationCount + ' 次 · 复发 ' + alert.recurrenceCount +
        ' 次 · 复验：' + alert.retestSummaryLabel));
      if (alert.blockedByGap) row.append(h('p', '', '缺口阻塞（未推断恢复）：' + alert.blockedByGapLabel));
      if (alert.asOfRestorable === false) row.append(h('p', 'w08-note', '截至当日历史还原：' + alert.asOfHistoryNote));
      row.append(h('p', '', '建议：' + alert.action));
      var actions = h('div', 'w08-finding-actions');
      var detailBtn = h('button', 'btn btn-quiet btn-small', state.w09.selectedAlertId === alert.alertId ? '收起详情' : '查看详情与证据');
      detailBtn.type = 'button';
      detailBtn.dataset.w09Action = 'select-alert';
      detailBtn.dataset.alertId = alert.alertId;
      detailBtn.setAttribute('aria-expanded', state.w09.selectedAlertId === alert.alertId ? 'true' : 'false');
      actions.append(detailBtn);
      row.append(actions);
      dom.w09AlertList.append(row);
    });
  }

  function w09DetailRow(cells) {
    var tr = document.createElement('tr');
    cells.forEach(function (cell) { tr.append(h('td', '', cell)); });
    return tr;
  }

  function renderW09AlertDetail(report) {
    if (!dom.w09AlertDetail) return;
    dom.w09AlertDetail.textContent = '';
    if (!report || !state.w09.selectedAlertId) {
      dom.w09AlertDetail.hidden = true;
      return;
    }
    var alert = report.alerts.filter(function (item) { return item.alertId === state.w09.selectedAlertId; })[0];
    if (!alert) {
      dom.w09AlertDetail.hidden = true;
      return;
    }
    dom.w09AlertDetail.hidden = false;
    var head = h('div', 'w08-finding-head');
    head.append(
      h('h4', '', '告警详情 · ' + alert.typeLabel + ' · ' + alert.lineLabel),
      w09Badge(alert.priorityLabel, alert.priority),
      w09Badge(alert.statusLabel, w09StatusKind(alert.status))
    );
    var closeBtn = h('button', 'btn btn-quiet btn-small', '关闭详情');
    closeBtn.type = 'button';
    closeBtn.dataset.w09Action = 'close-detail';
    head.append(closeBtn);
    dom.w09AlertDetail.append(head);
    dom.w09AlertDetail.append(h('p', 'w09-mono', '稳定身份：' + alert.alertId + ' · ' + alert.identityKey + ' · 线别 ' + alert.lineLabel +
      (alert.targetAlias ? ' · 目标 ' + alert.targetAlias : '') + (alert.testAlias ? ' · 测试 ' + alert.testAlias : '')));
    dom.w09AlertDetail.append(h('p', '', '状态：' + alert.statusLabel + '（' + alert.natureLabel + '）· 当前观测状态：' + alert.currentState +
      ' · 首次 ' + alert.firstSeenAt + ' · 最近 ' + alert.lastSeenAt + ' · 出现 ' + alert.occurrences + ' 次 · 确认次数 ' + alert.confirmationCount +
      ' · 复发 ' + alert.recurrenceCount + ' 次'));
    dom.w09AlertDetail.append(h('p', '', '初判：' + alert.initialJudgement.summary + '（' + alert.initialJudgement.executionLabel + '；轮次 ' +
      (alert.initialJudgement.roundKey || '—') + '）'));
    if (alert.blockedByGap) dom.w09AlertDetail.append(h('p', '', '缺口阻塞：' + alert.blockedByGapLabel + '（未据此推断恢复）'));
    dom.w09AlertDetail.append(h('p', 'w08-note', '截至所选 UTC 日末快照：' + (alert.asOfRestorable === false ? alert.asOfHistoryNote : '状态、计数、复验与证据均按该日截止，不含未来值')));
    dom.w09AlertDetail.append(h('p', '', '复核建议：' + alert.action));
    dom.w09AlertDetail.append(h('p', '', '复验前后对照（保留初判与每次复验结果；复验通过不抹除初判失败）：'));
    var wrap = h('div', 'table-scroll');
    var table = document.createElement('table');
    var thead = document.createElement('thead');
    var hr = document.createElement('tr');
    ['阶段', '轮次', 'UTC 时间', '状态', '耗时 ms', '基线中位数 ms', '复验结论', '执行来源', '原因'].forEach(function (label) {
      hr.append(h('th', '', label));
    });
    thead.append(hr);
    var tbody = document.createElement('tbody');
    var initial = alert.initialJudgement;
    tbody.append(w09DetailRow([
      '初判',
      (initial.roundKey || '—'),
      initial.at,
      initial.stateLabel || initial.state,
      initial.durationMs === null ? '—' : String(initial.durationMs),
      initial.baselineMedianMs === null ? '—' : String(initial.baselineMedianMs),
      '初判（不作为已恢复）',
      initial.executionLabel,
      (initial.reasonLabels || []).join('、')
    ]));
    (alert.retests || []).forEach(function (rt) {
      tbody.append(w09DetailRow([
        '复验',
        (rt.roundAlias ? rt.roundAlias + ' / ' : '') + rt.roundKey,
        rt.at,
        rt.stateLabel || rt.state,
        rt.durationMs === null ? '—' : String(rt.durationMs),
        rt.baselineMedianMs === null ? '—' : String(rt.baselineMedianMs),
        rt.outcomeLabel,
        rt.executionLabel,
        (rt.reasonLabels || []).join('、')
      ]));
    });
    table.append(thead, tbody);
    wrap.append(table);
    dom.w09AlertDetail.append(wrap);
    if (!alert.retests || !alert.retests.length) {
      dom.w09AlertDetail.append(h('p', 'w08-note', '该告警尚未执行/模拟复验：仅真实巡检在当轮发现异常且复验次数大于 0 时实际复采；离线回放不执行采集；合成演示中的复验为模拟且标注非实际执行。'));
    }
    dom.w09AlertDetail.append(h('p', '', '证据追溯（脱敏轮次/哈希/失败与日志引用；不含原始日志、路径或测试名）：'));
    var evList = document.createElement('ul');
    evList.className = 'w09-evidence-list';
    (alert.evidenceRefs || []).forEach(function (ref) {
      var text = (ref.roundAlias ? ref.roundAlias + '（' + ref.roundKey.slice(0, 12) + '…）' : '已裁剪轮次 ' + ref.roundKey.slice(0, 12) + '…') +
        ' · ' + ref.lineLabel + ' · ' + ref.roleLabel + ' · 状态 ' + ref.state +
        ' · sourceHash ' + ref.sourceHash.slice(0, 12) + '…' +
        (ref.targetAlias ? ' · 目标 ' + ref.targetAlias : '') +
        (ref.testAlias ? ' · 测试 ' + ref.testAlias : '') +
        (ref.failureRef ? ' · ' + ref.failureRef : '') +
        (ref.logRef ? ' · ' + ref.logRef : '');
      evList.append(h('li', '', text));
    });
    dom.w09AlertDetail.append(evList);
  }

  function renderW09Gaps(report) {
    if (!dom.w09GapSummary || !dom.w09KnownGapList) return;
    dom.w09GapSummary.textContent = '';
    dom.w09KnownGapList.textContent = '';
    if (!report) {
      if (dom.w09GapsChip) dom.w09GapsChip.textContent = '—';
      return;
    }
    if (dom.w09GapsChip) dom.w09GapsChip.textContent = '数据缺口 ' + report.gaps.length + ' · 已知缺口 ' + report.knownGaps.length;
    dom.w09GapSummary.append(h('p', '', '来源/执行：' + report.sourceLabel + '；真实执行 ' + report.executionSummary.realExecutedRuns +
      ' 轮，离线回放 ' + report.executionSummary.replayRuns + ' 轮，合成演示 ' + report.executionSummary.simulatedRuns +
      ' 轮（合成演示不产生真实告警或合并结论）。'));
    dom.w09GapSummary.append(h('p', '', '基线：' + report.baseline.statusLabel + ' · 版本：' + report.baseline.versionLabel +
      ' · 参考轮次：' + (report.baseline.referenceRoundAlias || '无') + ' · 基线样本：' + report.baseline.sampleRuns + '/' + report.baseline.requiredRuns));
    dom.w09GapSummary.append(h('p', 'w08-note', report.baseline.note));
    var cmp = report.comparisonCommits;
    if (cmp) {
      dom.w09GapSummary.append(h('p', 'w08-note', '比较提交/跨提交：' + cmp.note));
      if (cmp.baseline) {
        dom.w09GapSummary.append(h('p', 'w09-mono', '固定基线提交：' + (cmp.baseline.gitCommit || '不可用') +
          '（' + cmp.baseline.versionLabel + '）'));
      }
      (cmp.runs || []).forEach(function (item, idx) {
        dom.w09GapSummary.append(h('p', 'w09-mono', '截至当日轮次提交 ' + (idx + 1) + '：' + (item.gitCommit || '不可用') +
          '（' + item.versionLabel + '；轮次 ' + ((item.roundAliases || []).join('、') || '—') +
          '；跨提交授权 ' + (item.crossCommitAuthorized ? '是' : '否') + '）'));
      });
    }
    dom.w09GapSummary.append(h('p', '', '截至 UTC 日末 ' + report.asOfCutoff + '：历史还原=' + (report.historyRestorable ? '可完整还原' : '不可完整还原') +
      '（' + report.historyRestoreNote + '；不可还原告警数 ' + report.unrestorableAlertCount + '）'));
    dom.w09GapSummary.append(h('p', 'w08-note', report.stateSnapshotNote));
    var gapLines = report.gaps.length ? report.gaps.map(function (g) { return g.label + '（' + g.code + '）'; }).join('；') : '无';
    dom.w09GapSummary.append(h('p', '', '数据缺口：' + gapLines));
    dom.w09GapSummary.append(h('p', 'w08-note', '项目隔离：' + report.projectSummaryNote + '。'));
    if (!report.knownGaps.length) {
      dom.w09KnownGapList.append(h('p', 'w08-note', '已知未接入/未运行缺口（V/T/D/W）：本日无记录。'));
    } else {
      dom.w09KnownGapList.append(h('p', '', '已知未接入/未运行缺口（非失败、非告警；不计入恢复）：'));
      var ul = document.createElement('ul');
      report.knownGaps.forEach(function (g) {
        ul.append(h('li', '', g.lineLabel + '：' + g.label + '（' + g.count + ' 轮：' + (g.roundAliases.join('、') || '—') + '）'));
      });
      dom.w09KnownGapList.append(ul);
    }
  }

  function renderW09Runs(report) {
    if (!dom.w09RunTable) return;
    dom.w09RunTable.textContent = '';
    if (dom.w09RunsChip) dom.w09RunsChip.textContent = report ? (report.runs.length + ' 轮（UTC ' + report.day + '）') : '0 轮';
    if (!report) return;
    var wrap = h('div', 'w09-run-table-wrap');
    if (!report.runs.length) {
      wrap.append(h('p', 'w08-note', '所选 UTC 日没有巡检记录（如实显示数据缺口，不冒充连续在线观测）。'));
      dom.w09RunTable.append(wrap);
      return;
    }
    var table = document.createElement('table');
    var thead = document.createElement('thead');
    var hr = document.createElement('tr');
    ['轮次', '时间（UTC）', '类型', '执行来源', '版本', '采集质量', '基线样本', '已知缺口', '缺口', '父轮次'].forEach(function (label) {
      hr.append(h('th', '', label));
    });
    thead.append(hr);
    var tbody = document.createElement('tbody');
    report.runs.forEach(function (run) {
      var tr = document.createElement('tr');
      tr.dataset.roundKey = run.roundKey;
      tr.dataset.execution = run.synthetic ? 'synthetic' : (run.executed ? 'executed' : 'replay');
      [
        (run.roundAlias || run.roundKey.slice(0, 12)) + ' · ' + run.roundKey.slice(0, 12) + '…',
        run.generatedAt,
        run.kindLabel,
        run.executionLabel,
        run.versionLabel,
        run.collectionQualityLabel,
        run.isBaselineRun ? '是' : '否',
        run.knownGaps.join('、') || '无',
        (run.gapDetails || []).map(function (g) { return g.label; }).join('；') || '无',
        run.parentRoundAlias || '—'
      ].forEach(function (cell) { tr.append(h('td', '', cell)); });
      tbody.append(tr);
    });
    table.append(thead, tbody);
    wrap.append(table);
    dom.w09RunTable.append(wrap);
  }

  function renderW09View() {
    if (!dom.w09Panel) return;
    dom.w09LineFilter.value = state.w09.filter.line;
    dom.w09StatusFilter.value = state.w09.filter.status;
    dom.w09TypeFilter.value = state.w09.filter.type;
    if (dom.w09QueryInput.value !== state.w09.filter.query) dom.w09QueryInput.value = state.w09.filter.query;
    updateW09EntrySummary();
    var w09State = state.w09.state;
    if (!w09State) {
      state.w09.lastReport = null;
      if (dom.w09SourceChip) dom.w09SourceChip.textContent = '尚未载入';
      if (dom.w09BaselineChip) dom.w09BaselineChip.textContent = '基线：—';
      if (dom.w09HealthChip) dom.w09HealthChip.textContent = '巡检健康：—';
      if (dom.w09DayMeta) dom.w09DayMeta.textContent = '按明确 UTC 日期汇总；未运行日显示数据缺口。';
      if (dom.w09DaySelect) { dom.w09DaySelect.textContent = ''; dom.w09DaySelect.disabled = true; }
      if (dom.w09DemoBanner) dom.w09DemoBanner.hidden = true;
      renderW09SummaryStrip(null);
      renderW09Alerts(null);
      renderW09AlertDetail(null);
      renderW09Gaps(null);
      renderW09Runs(null);
      ['w09ExportMdBtn', 'w09ExportJsonBtn', 'w09ExportStateBtn'].forEach(function (id) {
        if (dom[id]) dom[id].disabled = true;
      });
      dom.w09ScopeSummary.textContent = '仅导入显式本地 W09 巡检状态/日报 JSON 或使用内置合成演示样例；不联网、不扫描目录、不执行导入内容、不保存。UTC 日汇总，未运行区间按数据缺口显示，不冒充连续在线观测。';
      if (dom.w09DownloadNote) dom.w09DownloadNote.textContent = '固定脱敏文件名：w09-daily-YYYY-MM-DD.redacted.md / .json 与 w09-patrol-state.redacted.json；JSON 日报内嵌同指纹状态，可重新导入回读。';
      return;
    }
    var days = w09UniqueDays(w09State);
    if (!days.length) days = w09State.lastDay ? [w09State.lastDay] : [];
    if (dom.w09DaySelect) {
      dom.w09DaySelect.textContent = '';
      days.forEach(function (day) {
        var opt = document.createElement('option');
        opt.value = day;
        opt.textContent = day + '（UTC）';
        dom.w09DaySelect.append(opt);
      });
      dom.w09DaySelect.disabled = days.length === 0;
    }
    var day = state.w09.day;
    if (!day || days.indexOf(day) === -1) {
      day = days.length ? days[days.length - 1] : w09State.lastDay;
      state.w09.day = day;
    }
    if (!day) {
      w09SetAlert('巡检状态没有可用日期；无法生成日报。');
      return;
    }
    if (dom.w09DaySelect) dom.w09DaySelect.value = day;
    var built = core.w09BuildDailyReport(w09State, day);
    if (!built.ok) {
      if (dom.w09Alert) { dom.w09AlertText.textContent = '生成 W09 日报视图失败（脱敏错误）；当前状态保持不变。'; dom.w09Alert.hidden = false; }
      return;
    }
    var report = built.report;
    state.w09.lastReport = report;
    if (dom.w09SourceChip) {
      dom.w09SourceChip.textContent = report.synthetic ? '合成演示（非实测）' : (report.executionSummary.anyReplay && !report.executionSummary.anyRealExecuted ? '离线回放（未执行）' : '本地脱敏实测');
      dom.w09SourceChip.dataset.source = report.synthetic ? 'synthetic' : (report.executionSummary.anyRealExecuted ? 'real' : 'replay');
    }
    if (dom.w09BaselineChip) dom.w09BaselineChip.textContent = '基线：' + report.baseline.statusLabel;
    if (dom.w09HealthChip) dom.w09HealthChip.textContent = '巡检健康：' + report.patrolHealth.statusLabel;
    if (dom.w09DayMeta) {
      dom.w09DayMeta.textContent = 'UTC 日期 ' + report.day + '（时区 ' + report.timezone + '）· 严格截至 ' + report.asOfCutoff +
        ' · 当日轮次 ' + report.patrolHealth.runsTotal +
        '（真实执行 ' + report.patrolHealth.executedRuns + ' / 回放 ' + report.patrolHealth.replayRuns + ' / 合成 ' + report.patrolHealth.simulatedRuns +
        '）· 历史还原：' + (report.historyRestorable ? '可完整还原' : '不可完整还原') +
        ' · 内嵌 state 为完整当前状态快照（仅供回读/切日，不参与当日展示/汇总）· 未运行区间按数据缺口显示。';
    }
    if (dom.w09DemoBanner) {
      if (report.synthetic) {
        dom.w09DemoBanner.hidden = false;
        dom.w09DemoBanner.textContent = '合成演示（非实测）：模拟复验与告警不计入真实告警/合并结论；executed=false，严格与实测隔离。';
      } else if (report.executionSummary.anyReplay && !report.executionSummary.anyRealExecuted) {
        dom.w09DemoBanner.hidden = false;
        dom.w09DemoBanner.textContent = '离线回放（未执行真实采集）：历史归档不绑定当前 Git 提交，版本未验证；仅用于离线回放/演示，不代表当前在线观测。';
      } else {
        dom.w09DemoBanner.hidden = true;
      }
    }
    var upToDayRuns = report.executionSummary.realExecutedRuns + report.executionSummary.simulatedRuns + report.executionSummary.replayRuns;
    dom.w09ScopeSummary.textContent = [
      report.sourceLabel,
      'UTC 日 ' + report.day + ' 日末快照',
      '截至当日累计轮次 ' + upToDayRuns + '（当日 ' + report.runs.length + '）',
      '基线 ' + report.baseline.statusLabel,
      '截至当日跟进 ' + report.summary.followUpCount,
      '仅内存、不联网、不执行导入内容'
    ].join(' · ');
    renderW09SummaryStrip(report);
    renderW09Alerts(report);
    renderW09AlertDetail(report);
    renderW09Gaps(report);
    renderW09Runs(report);
    ['w09ExportMdBtn', 'w09ExportJsonBtn', 'w09ExportStateBtn'].forEach(function (id) {
      if (dom[id]) dom[id].disabled = false;
    });
    var names = core.w09DailyReportFileNames(report.day);
    if (dom.w09DownloadNote) {
      dom.w09DownloadNote.textContent = '固定脱敏文件名：' + names.markdown + ' / ' + names.json + ' / ' + names.state +
        '；日报 JSON 展示/汇总/证据严格按 UTC 日末截止并内嵌完整当前状态快照（仅供回读/切日），支持重新导入回读；脱敏不含原始日志/路径/测试名。';
    }
  }

  function openW09View() {
    setView('w09');
    renderW09View();
    if (dom.w09Panel) dom.w09Panel.focus({ preventScroll: true });
  }

  function closeW09View() {
    setView('workbench');
    if (dom.w09OpenBtn && !dom.w09OpenBtn.hidden) dom.w09OpenBtn.focus({ preventScroll: true });
    else if (dom.w09OpenTopBtn) dom.w09OpenTopBtn.focus({ preventScroll: true });
  }

  function w09LoadState(stateObj, day, message, toastText) {
    state.w09 = createDefaultW09State();
    state.w09.state = stateObj;
    state.w09.day = day || stateObj.lastDay || null;
    w09SetAlert(null);
    renderW09View();
    w09SetStatus(message);
    if (toastText) showToast(toastText);
  }

  async function handleW09FileSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.w09.importSeq + 1;
    state.w09.importSeq = seq;
    if (list.length !== 1 || typeof list[0].size !== 'number' || list[0].size < 0 || list[0].size > core.W09_MAX_REPORT_BYTES) {
      w09SetAlert('导入失败：仅选择 1 份不超过 6 MiB 的 W09 巡检状态或日报 JSON；当前状态保持不变。');
      return;
    }
    try {
      var text = await list[0].text();
      if (seq !== state.w09.importSeq) return;
      var raw;
      try { raw = JSON.parse(text.charCodeAt(0) === 0xfeff ? text.slice(1) : text); } catch (error) {
        w09SetAlert('导入失败：所选文件不是有效 JSON；当前状态保持不变。');
        return;
      }
      if (raw && raw.reportType === core.W09_REPORT_FORMAT) {
        var parsedReport = core.parseW09DailyReportText(text);
        if (seq !== state.w09.importSeq) return;
        if (!parsedReport.ok) {
          w09SetAlert('导入失败：W09 日报校验/回读一致性未通过（脱敏错误）；当前状态保持不变。');
          return;
        }
        w09LoadState(parsedReport.state, parsedReport.report.day,
          '已从 W09 日报 JSON 回读状态（已核对状态指纹、日报摘要与嵌入状态一致；仅内存，不保存）。',
          '已回读 W09 日报 JSON 与一致状态');
      } else {
        var parsedState = core.parseW09StateText(text);
        if (seq !== state.w09.importSeq) return;
        if (!parsedState.ok) {
          w09SetAlert('导入失败：W09 巡检状态校验未通过（脱敏错误）；当前状态保持不变。');
          return;
        }
        w09LoadState(parsedState.state, parsedState.state.lastDay,
          '已载入 W09 巡检状态（仅内存；按 UTF-8/UTC 日期展示；脱敏白名单校验通过，不读取原始日志或路径）。',
          '已载入 W09 巡检状态（仅内存）');
      }
    } catch (error) {
      if (seq !== state.w09.importSeq) return;
      w09SetAlert('导入失败：无法读取所选本地文件；当前状态保持不变。');
    }
  }

  function loadW09SyntheticSample() {
    var sample = core.w09BuildSyntheticState();
    if (!sample) {
      w09SetAlert('无法载入合成演示样例（脱敏错误）；当前状态保持不变。');
      return;
    }
    w09LoadState(sample, sample.lastDay,
      '已载入合成演示巡检状态（非实测）：示例含待确认/持续/恢复/复发/覆盖缺失与模拟复验；executed=false，不冒充真实执行或合并结论。',
      '已载入 W09 合成演示样例（非实测）');
  }

  function clearW09State() {
    state.w09.importSeq += 1;
    state.w09 = createDefaultW09State();
    w09SetAlert(null);
    renderW09View();
    w09SetStatus('已清空 W09 巡检状态（仅内存；不影响 W07/W08 档案或工作台数据）。');
  }

  function w09Export(kind) {
    var report = state.w09.lastReport;
    var w09State = state.w09.state;
    if (!report || !w09State) return;
    var names = core.w09DailyReportFileNames(report.day);
    var text = null;
    var filename = null;
    var mime = 'application/json;charset=utf-8';
    if (kind === 'md') {
      text = core.w09RenderDailyMarkdown(report);
      filename = names.markdown;
      mime = 'text/markdown;charset=utf-8';
    } else if (kind === 'json') {
      text = core.w09SerializeDailyReportJson(report);
      filename = names.json;
    } else {
      text = core.w09SerializeState(w09State);
      filename = names.state;
    }
    if (text === null || text === undefined) {
      w09SetAlert('导出失败：当前 W09 状态或日报序列化校验未通过（脱敏错误）。');
      return;
    }
    triggerW08Download(filename, text, mime);
    w09SetAlert(null);
    w09SetStatus('已导出 ' + filename + '（按 UTC 日 ' + report.day + '；脱敏白名单字段；仅显式点击触发，未上传网络）。');
    showToast('已导出 ' + filename);
  }

  function bindW09Events() {
    if (!dom.w09Panel) return;
    dom.w09OpenTopBtn.addEventListener('click', function () {
      if (state.view === 'w09') closeW09View();
      else openW09View();
    });
    dom.w09OpenBtn.addEventListener('click', openW09View);
    dom.w09BackBtn.addEventListener('click', closeW09View);
    dom.w09ImportBtn.addEventListener('click', function () { dom.w09FileInput.click(); });
    dom.w09FileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w09FileInput.files || []);
      dom.w09FileInput.value = '';
      handleW09FileSelection(files);
    });
    dom.w09SampleBtn.addEventListener('click', loadW09SyntheticSample);
    dom.w09ClearBtn.addEventListener('click', clearW09State);
    dom.w09AlertDismiss.addEventListener('click', function () { w09SetAlert(null); });
    dom.w09DaySelect.addEventListener('change', function () {
      state.w09.day = dom.w09DaySelect.value;
      renderW09View();
    });
    dom.w09LineFilter.addEventListener('change', function () {
      state.w09.filter.line = dom.w09LineFilter.value;
      renderW09View();
    });
    dom.w09StatusFilter.addEventListener('change', function () {
      state.w09.filter.status = dom.w09StatusFilter.value;
      renderW09View();
    });
    dom.w09TypeFilter.addEventListener('change', function () {
      state.w09.filter.type = dom.w09TypeFilter.value;
      renderW09View();
    });
    dom.w09QueryInput.addEventListener('input', function () {
      state.w09.filter.query = dom.w09QueryInput.value;
      renderW09View();
    });
    dom.w09ResetFilters.addEventListener('click', function () {
      state.w09.filter = { line: 'all', status: 'all', type: 'all', query: '' };
      renderW09View();
    });
    dom.w09ExportMdBtn.addEventListener('click', function () { w09Export('md'); });
    dom.w09ExportJsonBtn.addEventListener('click', function () { w09Export('json'); });
    dom.w09ExportStateBtn.addEventListener('click', function () { w09Export('state'); });
    dom.w09Panel.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-w09-action]') : null;
      if (!target) return;
      var action = target.dataset.w09Action;
      if (action === 'select-alert') {
        var id = target.dataset.alertId || null;
        state.w09.selectedAlertId = state.w09.selectedAlertId === id ? null : id;
        renderW09View();
        if (state.w09.selectedAlertId && dom.w09AlertDetail && !dom.w09AlertDetail.hidden) {
          dom.w09AlertDetail.focus({ preventScroll: true });
        }
      } else if (action === 'close-detail') {
        state.w09.selectedAlertId = null;
        renderW09View();
        if (dom.w09AlertList) {
          var firstBtn = dom.w09AlertList.querySelector('button[data-w09-action="select-alert"]');
          if (firstBtn) firstBtn.focus({ preventScroll: true });
        }
      }
    });
  }

  // ===== W10 工程质量门禁与自动化决策（只读内存视图、显式本地输入、脱敏导出） =====
  function w10SetAlert(message) {
    if (!dom.w10Alert) return;
    if (!message) {
      dom.w10Alert.hidden = true;
      dom.w10AlertText.textContent = '';
      return;
    }
    dom.w10AlertText.textContent = message;
    dom.w10Alert.hidden = false;
  }

  function w10SetStatus(message) {
    if (dom.w10Status) dom.w10Status.textContent = message || '—';
  }

  function w10Badge(text, kind) {
    var badge = h('span', 'w08-badge', text);
    badge.dataset.kind = kind || '';
    return badge;
  }

  function w10DecisionKind(decision) {
    if (decision === 'blocked') return 'error';
    if (decision === 'insufficient') return 'warning';
    if (decision === 'warn') return 'warning';
    if (decision === 'pass') return 'passed';
    return '';
  }

  function w10SeverityKind(severity) {
    if (severity === 'blocker') return 'error';
    if (severity === 'insufficient') return 'warning';
    if (severity === 'warning') return 'warning';
    return 'info';
  }

  function w10SyncPolicyOptions() {
    if (!dom.w10PolicySelect) return;
    var custom = dom.w10PolicySelect.querySelector('option[value="custom"]');
    if (custom) {
      custom.disabled = !state.w10.customPolicy;
      custom.textContent = state.w10.customPolicy ? ('自定义策略（' + state.w10.customPolicy.policyId + '）') : '导入的自定义策略（未载入）';
    }
  }

  function w10IsDemoReport(report) {
    if (!report || !report.inputs) return false;
    if (state.w10.sample) return true;
    if (report.inputs.localSummary && report.inputs.localSummary.syntheticDemo === true) return true;
    if (report.inputs.w09Evidence && report.inputs.w09Evidence.synthetic === true) return true;
    return false;
  }

  function updateW10EntrySummary() {
    if (!dom.w10EntrySummary) return;
    var report = state.w10.lastReport;
    if (!report) {
      dom.w10EntrySummary.textContent = '尚未评估门禁 · 仅显式本地输入 / 本地建议';
      return;
    }
    var c = report.riskSummary.counts;
    dom.w10EntrySummary.textContent = [
      report.decisionLabel,
      '退出码 ' + report.exitCode,
      '评分 ' + report.scoring.riskScore + '/' + report.scoring.grade,
      '阻断 ' + c.blockers,
      '证据不足 ' + c.insufficient,
      '警告 ' + c.warnings,
      '豁免 ' + c.waived,
      report.mode === 'merge' ? '合并前评估' : '提交前预检'
    ].join(' · ');
  }

  function w10FilteredFindings(report) {
    if (!report) return [];
    var filter = state.w10.filter;
    var query = String(filter.query || '').trim().toLowerCase();
    return report.findings.filter(function (f) {
      if (filter.line !== 'all' && f.line !== filter.line) return false;
      if (filter.severity !== 'all' && f.severity !== filter.severity) return false;
      if (filter.category !== 'all' && f.category !== filter.category) return false;
      if (!query) return true;
      var haystack = [
        f.findingId, f.ruleId, f.category, f.line, f.lineLabel, f.scope,
        f.targetAlias || '', f.testAlias || '', f.objectAlias || '',
        f.title, f.severityLabel, f.rawSeverityLabel, f.waiverId || '',
        f.reviewStatus || '', f.action, f.reviewSuggestion
      ].join(' ').toLowerCase();
      return haystack.indexOf(query) !== -1;
    });
  }

  function renderW10SummaryStrip(report) {
    if (!dom.w10SummaryStrip) return;
    dom.w10SummaryStrip.textContent = '';
    if (!report) return;
    var c = report.riskSummary.counts;
    var cr = report.crossReportReview.summary;
    var items = [
      ['blockers', '阻断', c.blockers],
      ['insufficient', '证据不足', c.insufficient],
      ['warnings', '警告', c.warnings],
      ['waived', '已豁免', c.waived],
      ['score', '风险评分', report.scoring.riskScore],
      ['grade', '等级', report.scoring.grade],
      ['new', '新增', cr.new],
      ['ongoing', '持续', cr.ongoing],
      ['confirmedFixed', '确证修复', cr.confirmedFixed],
      ['recurrence', '复发', cr.recurrence],
      ['untested', '未复验/未确认', cr.untested]
    ];
    items.forEach(function (item) {
      var pill = h('span', 'w08-summary-pill w09-summary-pill');
      pill.dataset.metric = item[0];
      pill.append(h('span', '', item[1]), h('strong', '', String(item[2])));
      dom.w10SummaryStrip.append(pill);
    });
  }

  function renderW10Risk(report) {
    if (!dom.w10RiskSummary) return;
    dom.w10RiskSummary.textContent = '';
    if (!report) {
      dom.w10RiskSummary.append(h('p', 'w08-note', '尚未评估：请显式导入本地检查摘要与 W09 证据（并显式提供完整目标提交 SHA），或载入合成演示样例。'));
      return;
    }
    dom.w10RiskSummary.append(h('p', '', '评分：' + report.scoring.riskScore + ' / 100 · 等级 ' + report.scoring.grade + '（' + report.scoring.gradeLabel + '）· ' + report.decisionLabel));
    dom.w10RiskSummary.append(h('p', '', '评分构成：基础得分 ' + report.scoring.baseEarned + '，警告扣分 ' + report.scoring.warningPenalty));
    dom.w10RiskSummary.append(h('p', 'w08-note', report.scoring.explanation));
    var compList = document.createElement('ul');
    compList.className = 'w10-compact-list';
    report.scoring.components.forEach(function (c) {
      compList.append(h('li', '', c.component + '（' + c.label + '）：' + c.earnedPoints + '/' + c.maxPoints + ' [' + c.status + '] — ' + c.note));
    });
    dom.w10RiskSummary.append(compList);
    dom.w10RiskSummary.append(h('p', '', '跨线风险：'));
    var lineList = document.createElement('ul');
    lineList.className = 'w10-line-risk-list';
    report.riskSummary.byLine.forEach(function (l) {
      var li = h('li', '', l.line + ' · ' + l.statusLabel + '：阻断 ' + l.blockers + ' / 证据不足 ' + l.insufficient + ' / 警告 ' + l.warnings + ' / 豁免 ' + l.waived + ' — ' + l.note);
      li.dataset.line = l.line;
      li.dataset.status = l.status;
      lineList.append(li);
    });
    dom.w10RiskSummary.append(lineList);
    var suites = report.riskSummary.localSuites.map(function (s) { return s.name + '=' + s.status; }).join('；');
    dom.w10RiskSummary.append(h('p', '', '本地四组状态：' + (suites || '无')));
    dom.w10RiskSummary.append(h('p', 'w08-note', '项目级/跨线发现 ' + report.riskSummary.projectWide.findingCount + ' 条（阻断 ' + report.riskSummary.projectWide.blockers + ' / 证据不足 ' + report.riskSummary.projectWide.insufficient + ' / 警告 ' + report.riskSummary.projectWide.warnings + ' / 豁免 ' + report.riskSummary.projectWide.waived + '）。'));
  }

  function renderW10Findings(report) {
    if (!dom.w10FindingList) return;
    dom.w10FindingList.textContent = '';
    dom.w10FindingsChip.textContent = report ? (report.findings.length + ' 条发现') : '0 条发现';
    if (!report) {
      if (dom.w10FilterMeta) dom.w10FilterMeta.textContent = '尚未评估。';
      dom.w10FindingList.append(h('p', 'w08-note', '尚未生成 W10 门禁报告；请导入证据或载入合成演示样例。'));
      return;
    }
    var filtered = w10FilteredFindings(report);
    dom.w10FilterMeta.textContent = '当前筛选显示 ' + filtered.length + ' / ' + report.findings.length + ' 条；稳定编号基于规则/线/范围/对象，重复评估保持稳定；豁免不改变原始事实与严重度来源。';
    if (!report.findings.length) {
      dom.w10FindingList.append(h('p', 'w08-note', '当前未发现阻断、证据不足或警告；仍仅作本地建议，不授予合并权限。'));
      return;
    }
    if (!filtered.length) {
      dom.w10FindingList.append(h('p', 'w08-note', '当前筛选条件下没有匹配发现；可重置筛选。'));
      return;
    }
    filtered.forEach(function (f) {
      var row = h('article', 'w08-finding-row w10-finding-row');
      row.dataset.findingId = f.findingId;
      row.dataset.severity = f.severity;
      row.dataset.rawSeverity = f.rawSeverity;
      row.dataset.line = f.line;
      row.dataset.category = f.category;
      row.dataset.ruleId = f.ruleId;
      row.dataset.selected = state.w10.selectedFindingId === f.findingId ? 'true' : 'false';
      var head = h('div', 'w08-finding-head');
      head.append(
        w10Badge(f.findingId, 'id'),
        w10Badge(f.severityLabel, w10SeverityKind(f.severity)),
        w10Badge(f.lineLabel, f.line === 'ALL' ? 'info' : 'line'),
        h('span', 'w08-finding-id', f.ruleId),
        h('span', '', f.title)
      );
      row.append(head);
      row.append(h('p', '', '范围：' + f.scope + ' · 目标 ' + (f.targetAlias || '—') + ' / 测试 ' + (f.testAlias || '—') +
        ' · 对象 ' + (f.objectAlias || '—') + ' · 实测：' + w10FormatObservedText(f.observed) + ' · 阈值：' + w10FormatThresholdText(f.threshold)));
      if (f.waived) {
        row.append(h('p', '', '限时豁免：' + (f.waiverId || '—') + '（仅将有效严重度降为警告；原始事实仍保留，不计为修复）'));
      }
      if (f.reviewStatus) {
        row.append(h('p', '', '跨报告复核：' + w10ContinuityLabel(f.reviewStatus)));
      }
      row.append(h('p', '', '处置：' + f.action));
      row.append(h('p', 'w08-note', '复核建议：' + f.reviewSuggestion));
      var actions = h('div', 'w08-finding-actions');
      var detailBtn = h('button', 'btn btn-quiet btn-small', state.w10.selectedFindingId === f.findingId ? '收起详情与证据' : '查看详情与证据');
      detailBtn.type = 'button';
      detailBtn.dataset.w10Action = 'select-finding';
      detailBtn.dataset.findingId = f.findingId;
      detailBtn.setAttribute('aria-expanded', state.w10.selectedFindingId === f.findingId ? 'true' : 'false');
      actions.append(detailBtn);
      row.append(actions);
      dom.w10FindingList.append(row);
    });
  }

  function w10FormatObservedText(observed) {
    if (!observed) return '—';
    try { return JSON.stringify(observed); } catch (error) { return '—'; }
  }

  function w10FormatThresholdText(threshold) {
    if (!threshold) return '—';
    try { return JSON.stringify(threshold); } catch (error) { return '—'; }
  }

  function w10ContinuityLabel(status) {
    return {
      'new': '新增', ongoing: '持续', 'confirmed-fixed': '确证修复', recurrence: '复发', untested: '未复验/未确认'
    }[status] || status || '—';
  }

  function renderW10FindingDetail(report) {
    if (!dom.w10FindingDetail) return;
    dom.w10FindingDetail.textContent = '';
    if (!report || !state.w10.selectedFindingId) {
      dom.w10FindingDetail.hidden = true;
      return;
    }
    var f = report.findings.filter(function (item) { return item.findingId === state.w10.selectedFindingId; })[0];
    if (!f) {
      dom.w10FindingDetail.hidden = true;
      return;
    }
    dom.w10FindingDetail.hidden = false;
    var head = h('div', 'w08-finding-head');
    head.append(h('h4', '', '发现详情 · ' + f.findingId + ' · ' + f.title), w10Badge(f.severityLabel, w10SeverityKind(f.severity)), w10Badge(f.lineLabel, 'line'));
    var closeBtn = h('button', 'btn btn-quiet btn-small', '关闭详情');
    closeBtn.type = 'button';
    closeBtn.dataset.w10Action = 'close-detail';
    head.append(closeBtn);
    dom.w10FindingDetail.append(head);
    dom.w10FindingDetail.append(h('p', 'w09-mono', '稳定编号：' + f.findingId + ' · 发现键：' + f.findingKey));
    dom.w10FindingDetail.append(h('p', '', '规则：' + f.ruleId + '（' + f.category + '）· 线别：' + f.lineLabel + ' · 范围：' + f.scope +
      ' · 目标：' + (f.targetAlias || '—') + ' / 测试：' + (f.testAlias || '—') + ' · 对象：' + (f.objectAlias || '—')));
    dom.w10FindingDetail.append(h('p', '', '严重度：原始 ' + f.rawSeverityLabel + '（' + f.rawSeverity + '）→ 有效 ' + f.severityLabel + '（' + f.severity + '）· 硬规则：' + (f.hardRule ? '是' : '否') +
      ' · 可豁免：' + (f.waivable ? '是' : '否') + ' · 已豁免：' + (f.waived ? '是（' + (f.waiverId || '—') + '）' : '否') +
      ' · 跨报告复核：' + (f.reviewStatus ? w10ContinuityLabel(f.reviewStatus) : '无上次报告')));
    dom.w10FindingDetail.append(h('p', '', '实测：' + w10FormatObservedText(f.observed) + ' · 阈值：' + w10FormatThresholdText(f.threshold)));
    dom.w10FindingDetail.append(h('p', 'w09-mono', '事实：' + JSON.stringify(f.facts)));
    dom.w10FindingDetail.append(h('p', '', '处置：' + f.action));
    dom.w10FindingDetail.append(h('p', '', '复核建议：' + f.reviewSuggestion));
    dom.w10FindingDetail.append(h('p', '', '证据定位（脱敏标签/轮次别名/告警或分组；不含路径或原始日志）：'));
    var ul = document.createElement('ul');
    ul.className = 'w09-evidence-list';
    (f.evidenceRefs || []).forEach(function (ref) {
      ul.append(h('li', '', ref.label + (ref.roundAlias ? ' · 轮次 ' + ref.roundAlias : '') + (ref.alertId ? ' · 告警 ' + ref.alertId : '') + (ref.day ? ' · UTC 日 ' + ref.day : '')));
    });
    if (!f.evidenceRefs || !f.evidenceRefs.length) ul.append(h('li', '', '无外部证据引用（目标/策略规则本身）'));
    dom.w10FindingDetail.append(ul);
  }

  function renderW10Waivers(report) {
    if (!dom.w10WaiverAudit) return;
    dom.w10WaiverAudit.textContent = '';
    if (!report) {
      dom.w10WaiverChip.textContent = '0 条声明';
      dom.w10WaiverAudit.append(h('p', 'w08-note', '尚未评估。'));
      return;
    }
    var wa = report.waiverAudit;
    dom.w10WaiverChip.textContent = wa.declarationCount + ' 条声明 · 应用 ' + wa.appliedCount + ' · 到期提醒 ' + wa.expiringSoonCount + ' · 无效 ' + wa.invalidCount;
    if (!wa.declarationCount) {
      dom.w10WaiverAudit.append(h('p', 'w08-note', '未提供本地豁免声明。'));
      return;
    }
    dom.w10WaiverAudit.append(h('p', '', '声明 ' + wa.declarationCount + '：生效/应用 ' + wa.appliedCount + '，未匹配 ' + wa.notMatchedCount + '，过期 ' + wa.expiredCount + '，无效/冲突 ' + wa.invalidCount + '，即将到期 ' + wa.expiringSoonCount + '；已豁免发现 ' + wa.appliedFindingCount + '。'));
    var ul = document.createElement('ul');
    ul.className = 'w10-audit-list';
    wa.audit.forEach(function (a) {
      var li = h('li', '');
      li.dataset.waiverId = a.waiverId;
      li.dataset.status = a.status;
      li.append(
        w10Badge('#' + a.entryIndex + ' ' + a.waiverId, a.status === 'applied' ? 'passed' : (a.status === 'invalid' || a.status === 'conflict' ? 'error' : 'warning')),
        h('span', '', ' ' + a.statusLabel + ' · 规则 ' + a.ruleId + ' · 线 ' + a.line + ' · 范围 ' + a.scope +
          ' · 目标 ' + a.targetAlias + ' / 测试 ' + (a.testAlias || '—') + ' · 目标提交 ' + a.targetCommit +
          ' · 有效期 ' + a.startAt + ' → ' + a.endAt + ' · 原因：' + a.reason +
          (a.codes.length ? ' · 代码：' + a.codes.join('、') : '') +
          (a.appliedFindingIds.length ? ' · 已应用发现：' + a.appliedFindingIds.join('、') : '') +
          (a.reminder ? ' · ' + a.reminder : ''))
      );
      ul.append(li);
    });
    dom.w10WaiverAudit.append(ul);
  }

  function renderW10Continuity(report) {
    if (!dom.w10Continuity) return;
    dom.w10Continuity.textContent = '';
    if (!report) {
      dom.w10ContinuityChip.textContent = '未导入上次报告';
      dom.w10Continuity.append(h('p', 'w08-note', '尚未评估。'));
      return;
    }
    var cr = report.crossReportReview;
    if (!cr.available) {
      dom.w10ContinuityChip.textContent = '未导入上次报告';
      dom.w10Continuity.append(h('p', 'w08-note', cr.note));
      return;
    }
    dom.w10ContinuityChip.textContent = '新增 ' + cr.summary.new + ' · 持续 ' + cr.summary.ongoing + ' · 确证修复 ' + cr.summary.confirmedFixed + ' · 复发 ' + cr.summary.recurrence + ' · 未确认 ' + cr.summary.untested;
    dom.w10Continuity.append(h('p', '', '跨报告摘要：新增 ' + cr.summary.new + ' · 持续 ' + cr.summary.ongoing + ' · 确证修复 ' + cr.summary.confirmedFixed + ' · 复发 ' + cr.summary.recurrence + ' · 未复验/未确认 ' + cr.summary.untested));
    dom.w10Continuity.append(h('p', '', '上次报告指纹：' + cr.previousReportFingerprint + '；评估时刻：' + cr.previousEvaluatedAt + '；目标变化：' + (cr.targetChanged ? '是' : '否') + '，策略变化：' + (cr.policyChanged ? '是' : '否')));
    if (cr.targetChanged || cr.policyChanged) {
      dom.w10Continuity.append(h('p', 'w08-note', '目标或策略变化：上次发现不自动判为确证修复，旧证据基准已变化，需按当前目标/策略重新复验（旧问题记为未复验/未确认）。'));
    }
    dom.w10Continuity.append(h('p', 'w08-note', cr.note));
    if (!cr.items.length) {
      dom.w10Continuity.append(h('p', 'w08-note', '无新增/变化项。'));
      return;
    }
    var ul = document.createElement('ul');
    ul.className = 'w10-audit-list';
    cr.items.forEach(function (item) {
      var li = h('li', '');
      li.dataset.continuityStatus = item.status;
      li.append(w10Badge(w10ContinuityLabel(item.status), item.status === 'confirmed-fixed' ? 'passed' : (item.status === 'recurrence' ? 'error' : 'warning')),
        h('span', '', ' ' + item.findingId + ' · ' + item.ruleId + ' · ' + item.line + ' · ' + item.title + (item.reason ? '（' + item.reason + '）' : '') + ' — ' + item.note +
          (item.evidenceRefs && item.evidenceRefs.length ? '；证据：' + item.evidenceRefs.map(function (e) { return e.label; }).join('、') : '')));
      ul.append(li);
    });
    dom.w10Continuity.append(ul);
  }

  function renderW10Evidence(report) {
    if (!dom.w10EvidenceList) return;
    dom.w10EvidenceList.textContent = '';
    if (!report) {
      dom.w10EvidenceChip.textContent = '未载入证据';
      dom.w10EvidenceList.append(h('p', 'w08-note', '尚未载入证据。'));
      return;
    }
    var l = report.evidenceLedger.localSummary;
    var w = report.evidenceLedger.w09;
    dom.w10EvidenceChip.textContent = '本地摘要 ' + (l.provided ? '已载入' : '缺失') + ' · W09 ' + (w.provided ? ('已载入（' + w.day + '）') : '缺失') + ' · 预算 ' + report.evidenceLedger.budgets.policyBudgetCount + ' 项';
    var localBox = h('div', 'w10-evidence-card');
    localBox.dataset.evidence = 'local-summary';
    localBox.append(h('h4', '', '本地项目检查（四组声明完整度）'));
    if (!l.provided) localBox.append(h('p', 'w08-note', '未提供 summary.json（证据不足，不可豁免）。'));
    else {
      localBox.append(h('p', '', '目标状态：' + l.targetStatus + ' · checkout 一致=' + (l.checkoutConsistent ? '是' : '否') + ' · dirty=' + (l.dirty ? '是' : '否') +
        ' · 时间 ' + l.startedAt + ' → ' + l.finishedAt + ' · 年龄 ' + (l.ageHours === null ? '—' : l.ageHours + ' h') + ' · 过期=' + (l.stale ? '是' : '否') +
        ' · 未来=' + (l.future ? '是' : '否') + ' · 合成演示=' + (l.syntheticDemo ? '是' : '否')));
      l.suites.forEach(function (s) {
        localBox.append(h('p', 'w09-mono', s.name + '：' + s.statusLabel + ' · exit=' + (s.exitCode === null ? '—' : s.exitCode) + ' · 脚本指纹=' + (s.scriptFingerprintShort || '缺失') + ' · 证据有效=' + (s.evidenceValid ? '是' : '否')));
      });
    }
    dom.w10EvidenceList.append(localBox);
    var w09Box = h('div', 'w10-evidence-card');
    w09Box.dataset.evidence = 'w09';
    w09Box.append(h('h4', '', 'W09 巡检证据（所选 UTC 日末快照，严格截止）'));
    w09Box.append(h('p', 'w08-note', 'W09 为小型白名单套件，仅代表该线小范围检查，不代表整线或全项目通过，不能替代四组项目检查。'));
    if (!w.provided) w09Box.append(h('p', 'w08-note', '未提供 W09 状态/日报；W09 小型套件不能替代四组项目检查。'));
    else {
      w09Box.append(h('p', '', '输入类型：' + w.inputKind + ' · 所选 UTC 日：' + w.day + ' · 日末切片截止（仅切日）：' + w.asOfCutoff + ' · 生成：' + w.generatedAt +
        ' · 来源：' + w.sourceLabel + ' · 合成演示=' + (w.synthetic ? '是' : '否') + ' · 历史可还原=' + (w.historyRestorable ? '是' : '否')));
      w09Box.append(h('p', '', '新鲜度（最新有效目标主巡检实际执行时间）：' + (w.freshnessAt || '不可用') +
        ' · 年龄 ' + (w.freshnessAgeHours === null ? '—' : w.freshnessAgeHours + ' h') +
        ' · 过期=' + (w.freshnessStale ? '是' : '否') + ' · 未来=' + (w.freshnessFuture ? '是' : '否') +
        ' · 口径 ' + w.freshnessBasis + '（日末 cutoff 仅切日；基线/历史参照/复验/回放/错版本/未来不刷新新鲜度，无同日负年龄）'));
      w09Box.append(h('p', '', '目标初始轮次 ' + w.targetInitialRuns.length + '（有效完整 ' + w.validTargetInitialRuns.length + '）；复验轮次 ' + w.retestRuns.length +
        '；固定基线/历史参照轮次 ' + w.referenceRuns.length + '（仅参考，不计入当前缺证/预算/时效/目标通过）；无效/不计入 ' + w.invalidRuns.length +
        ' · 基线：' + (w.baseline ? (w.baseline.status + '，样本 ' + w.baseline.sampleRuns + '/' + w.baseline.requiredRuns + '，版本匹配=' + w.baselineVersionMatch) : '缺失')));
      if (w.referenceRuns.length) {
        w09Box.append(h('p', 'w08-note', '合法参考轮次：' + w.referenceRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)) + '[' + x.reason + ' · ' + x.versionLabel + ']'; }).join('；')));
      }
      if (w.invalidRuns.length) {
        w09Box.append(h('p', 'w08-note', '无效/不计入轮次：' + w.invalidRuns.map(function (x) { return (x.roundAlias || x.roundKey.slice(0, 12)) + '[' + (x.reasonCodes || []).join(',') + ']'; }).join('；')));
      }
      if (w.retests.length) {
        w09Box.append(h('p', 'w08-note', '复验记录（与初始轮次/基线分开）：' + w.retests.map(function (rt) { return (rt.alertId + ':' + (rt.testAlias || rt.targetAlias || rt.line) + '=' + rt.outcome); }).join('；')));
      }
      w09Box.append(h('p', '', '告警计数：总 ' + w.alertCounts.total + '（活动 ' + w.alertCounts.active + ' / 恢复 ' + w.alertCounts.recovered +
        '；失败 ' + w.alertCounts.failure + '，变慢 ' + w.alertCounts.slowdown + '，覆盖 ' + w.alertCounts.coverage_missing + '，兼容性 ' + w.alertCounts.compatibility + '）'));
      w09Box.append(h('p', 'w08-note', '数据缺口：' + (w.gapCodes.length ? w.gapCodes.join('、') : '无') + '；已知缺口：' + (w.knownGaps.length ? w.knownGaps.map(function (g) { return g.line + ' x' + g.count; }).join('、') : '未列（仍为边界）')));
      w09Box.append(h('p', 'w08-note', '指标观测：测试耗时 ' + w.metrics.testObservationCount + '，资源 ' + w.metrics.resourceObservationCount + '；有效目标初始轮次 ' + w.metrics.validTargetInitialRunCount));
    }
    dom.w10EvidenceList.append(w09Box);
    var policyBox = h('div', 'w10-evidence-card');
    policyBox.dataset.evidence = 'policy';
    policyBox.append(h('h4', '', '策略、预算与比较提交'));
    policyBox.append(h('p', '', '策略 ' + report.policy.policyId + ' · 指纹 ' + report.policy.policyFingerprint + ' · 时效 本地≤' + report.policy.freshness.maxLocalSummaryAgeHours + 'h / W09≤' + report.policy.freshness.maxW09AgeHours + 'h / 未来偏移≤' + report.policy.freshness.maxFutureSkewSeconds + 's · 豁免上限 ' + report.policy.waiver.maxDurationDays + ' 天 / 提醒 ' + report.policy.waiver.reminderHours + 'h'));
    policyBox.append(h('p', 'w08-note', '预算指标：' + report.policy.budgets.map(function (b) { return b.budgetId + '=' + b.metric + '≤' + b.threshold + b.unit + '(' + b.severity + ')'; }).join('；')));
    if (w.provided && w.comparison) {
      policyBox.append(h('p', 'w08-note', '比较提交/跨提交：crossCommit=' + (w.comparison.crossCommit ? '是' : '否') + '；固定基线=' + (w.comparison.baseline && w.comparison.baseline.gitCommit ? w.comparison.baseline.gitCommit : '—') + '；当前轮次=' + ((w.comparison.runs || []).map(function (x) { return x.gitCommit || '—'; }).join('、') || '—')));
    }
    dom.w10EvidenceList.append(policyBox);
  }

  function w10BoundaryTexts(report) {
    return report ? report.policyBoundaries.concat(report.limitations) : core.W10_POLICY_BOUNDARIES.concat(core.W10_LIMITATIONS);
  }

  function renderW10View() {
    if (!dom.w10Panel) return;
    w10SyncPolicyOptions();
    if (dom.w10ModeSelect) dom.w10ModeSelect.value = state.w10.mode;
    if (dom.w10PolicySelect) dom.w10PolicySelect.value = state.w10.policyChoice;
    if (dom.w10ModeChip) dom.w10ModeChip.textContent = '模式：' + (state.w10.mode === 'merge' ? '合并前评估（本地建议）' : '提交前预检（仅开发参考）');
    updateW10EntrySummary();
    var report = state.w10.lastReport;
    if (dom.w10BoundaryNote) {
      dom.w10BoundaryNote.textContent = '';
      w10BoundaryTexts(report).forEach(function (text) { dom.w10BoundaryNote.append(h('li', '', text)); });
    }
    if (!report) {
      if (dom.w10DecisionChip) { dom.w10DecisionChip.textContent = '决策：尚未评估'; dom.w10DecisionChip.dataset.decision = 'none'; }
      if (dom.w10ScoreChip) dom.w10ScoreChip.textContent = '评分：—';
      if (dom.w10SourceChip) dom.w10SourceChip.textContent = '来源：未载入';
      if (dom.w10TargetChip) dom.w10TargetChip.textContent = '目标：—';
      if (dom.w10Meta) dom.w10Meta.textContent = '需显式导入证据并确认完整目标提交；预检仅开发参考，合并前须使用 merge 模式评估。';
      if (dom.w10DemoBanner) dom.w10DemoBanner.hidden = true;
      if (dom.w10ExportMdBtn) dom.w10ExportMdBtn.disabled = true;
      if (dom.w10ExportJsonBtn) dom.w10ExportJsonBtn.disabled = true;
      if (dom.w10AdviceNote) dom.w10AdviceNote.textContent = '本地建议声明：W10 仅评估显式输入并输出建议，绝不授予合并/发布/审批权限；声明完整度不代表已核验实际日志/签名；硬性检查/版本完整性/真实测试失败/关键缺证/时间完整性不可豁免。';
      renderW10SummaryStrip(null);
      renderW10Risk(null);
      renderW10Findings(null);
      renderW10FindingDetail(null);
      renderW10Waivers(null);
      renderW10Continuity(null);
      renderW10Evidence(null);
      if (dom.w10PolicySummary) dom.w10PolicySummary.textContent = '策略：未载入（评估时使用所选默认/严格策略或导入自定义策略）。';
      if (dom.w10KnownGapsNote) dom.w10KnownGapsNote.textContent = '已知缺口 V/T/D/W：既有未接入/未运行/不可自观测边界，非失败、非告警、不计通过分，不冒充已覆盖。';
      return;
    }
    if (dom.w10TargetInput && document.activeElement !== dom.w10TargetInput) {
      dom.w10TargetInput.value = report.targetCommit || state.w10.targetInput || '';
    }
    if (dom.w10ModeSelect) dom.w10ModeSelect.value = report.mode;
    if (dom.w10PolicySelect) {
      dom.w10PolicySelect.value = state.w10.policyChoice;
    }
    if (dom.w10DecisionChip) {
      dom.w10DecisionChip.textContent = '决策：' + report.decisionLabel + '（退出码 ' + report.exitCode + '）';
      dom.w10DecisionChip.dataset.decision = report.decision;
    }
    if (dom.w10ScoreChip) dom.w10ScoreChip.textContent = '评分：' + report.scoring.riskScore + ' / 100 · ' + report.scoring.grade + '（' + report.scoring.gradeLabel + '）';
    var demo = w10IsDemoReport(report);
    if (dom.w10SourceChip) dom.w10SourceChip.textContent = demo ? '来源：合成演示/非真实证据' : '来源：显式本地证据（仅本地建议）';
    if (dom.w10TargetChip) dom.w10TargetChip.textContent = '目标：' + (report.targetCommit || '未提供/无效') + (report.targetStatus === 'valid' ? '' : '（' + report.targetStatus + '）');
    if (dom.w10ModeChip) dom.w10ModeChip.textContent = '模式：' + report.modeLabel;
    if (dom.w10Meta) {
      dom.w10Meta.textContent = '评估时刻（UTC）' + report.evaluatedAt + ' · 模式 ' + report.modeLabel + ' · 规则 ' + report.rulesVersion + ' · 策略 ' + report.policy.policyId + '（' + report.policy.policyFingerprint.slice(0, 12) + '…）· localAdviceOnly=true · mergeAuthority=not-granted' + (report.precheckOnly ? ' · 预检仅开发参考' : '');
    }
    if (dom.w10DemoBanner) {
      dom.w10DemoBanner.hidden = !demo;
      if (demo) dom.w10DemoBanner.textContent = '合成演示/非真实证据：合成与真实严格隔离，不产生真实放行结论（永不 exit 0）；当前决策 ' + report.decision + ' / 退出码 ' + report.exitCode + '。';
    }
    if (dom.w10AdviceNote) dom.w10AdviceNote.textContent = report.notice + '（localAdviceOnly=' + report.localAdviceOnly + '，mergeAuthority=' + report.mergeAuthority + '）';
    if (dom.w10ScopeSummary) dom.w10ScopeSummary.textContent = report.modeLabel + ' · 目标 ' + (report.targetCommit || '未提供/无效') + ' · 决策 ' + report.decisionLabel + '（exit ' + report.exitCode + '）· 仅本地显式输入/合成样例，不联网、不执行命令、不保存、不授予合并权限。';
    if (dom.w10PolicySummary) dom.w10PolicySummary.textContent = '策略：' + report.policy.policyId + ' / 指纹 ' + report.policy.policyFingerprint + '；预算 ' + report.policy.budgets.map(function (b) { return b.budgetId + '=' + b.metric + '≤' + b.threshold + b.unit; }).join('、');
    if (dom.w10KnownGapsNote) dom.w10KnownGapsNote.textContent = '已知缺口 V/T/D/W（非失败、非告警、不计通过分）：' + report.knownGaps.map(function (g) { return g.line + '=' + g.label + '（证据计数 ' + g.count + '）'; }).join('；');
    renderW10SummaryStrip(report);
    renderW10Risk(report);
    renderW10Findings(report);
    renderW10FindingDetail(report);
    renderW10Waivers(report);
    renderW10Continuity(report);
    renderW10Evidence(report);
    if (dom.w10ExportMdBtn) dom.w10ExportMdBtn.disabled = false;
    if (dom.w10ExportJsonBtn) dom.w10ExportJsonBtn.disabled = false;
    var names = core.w10GateReportFileNames();
    if (dom.w10DownloadNote) dom.w10DownloadNote.textContent = '固定脱敏文件名：' + names.markdown + ' / ' + names.json + '；JSON 内嵌归一化输入切片，回读时由核心确定性重算校验；展示仅含脱敏别名/哈希/数值，不含原始日志、路径、账号或密钥。';
  }

  function openW10View() {
    setView('w10');
    renderW10View();
    if (dom.w10Panel) dom.w10Panel.focus({ preventScroll: true });
  }

  function closeW10View() {
    setView('workbench');
    if (dom.w10OpenBtn && !dom.w10OpenBtn.hidden) dom.w10OpenBtn.focus({ preventScroll: true });
    else if (dom.w10OpenTopBtn) dom.w10OpenTopBtn.focus({ preventScroll: true });
  }

  function w10LoadReportReadback(report, message, toastText) {
    state.w10 = createDefaultW10State();
    state.w10.normalizedBase = report.inputs;
    state.w10.mode = report.mode;
    state.w10.targetInput = report.targetCommit || '';
    state.w10.nowFixed = report.evaluatedAt;
    var defaultChecked = core.w10ValidatePolicy(core.w10DefaultPolicy());
    var strictChecked = core.w10ValidatePolicy(core.w10StrictPolicy());
    if (defaultChecked.ok && core.canonicalStringify(report.policy) === core.canonicalStringify(defaultChecked.policy)) {
      state.w10.policyChoice = 'default';
    } else if (strictChecked.ok && core.canonicalStringify(report.policy) === core.canonicalStringify(strictChecked.policy)) {
      state.w10.policyChoice = 'strict';
    } else {
      state.w10.policyChoice = 'custom';
      state.w10.customPolicy = report.policy;
    }
    state.w10.lastReport = report;
    if (dom.w10TargetInput) dom.w10TargetInput.value = report.targetCommit || '';
    w10SetAlert(null);
    renderW10View();
    w10SetStatus(message);
    if (toastText) showToast(toastText);
  }

  function evaluateW10() {
    var sel = state.w10;
    var policy;
    if (sel.policyChoice === 'strict') policy = core.w10StrictPolicy();
    else if (sel.policyChoice === 'custom') {
      if (!sel.customPolicy) {
        w10SetAlert('尚未载入有效自定义策略；请先导入策略 JSON 或选择默认/严格策略。');
        return false;
      }
      policy = sel.customPolicy;
    } else policy = core.w10DefaultPolicy();
    var mode = sel.mode;
    var targetRaw = dom.w10TargetInput ? dom.w10TargetInput.value : (sel.targetInput || '');
    var evaluatedAt;
    var res;
    if (sel.normalizedBase) {
      var target = targetRaw && targetRaw.trim() ? core.w08NormalizeTargetCommit(targetRaw.trim()) : { provided: false, valid: true, value: null };
      var targetStatus = !target.valid ? 'invalid' : (target.provided ? 'valid' : 'missing');
      var checkedPolicy = core.w10ValidatePolicy(policy);
      if (!checkedPolicy.ok) {
        w10SetAlert('门禁策略校验失败（脱敏错误）；当前报告保持不变。');
        return false;
      }
      evaluatedAt = sel.nowFixed || sel.normalizedBase.evaluatedAt;
      var overrides = Object.assign({}, sel.normalizedBase, {
        mode: mode, policy: checkedPolicy.policy, evaluatedAt: evaluatedAt,
        targetCommit: target.valid ? target.value : null, targetStatus: targetStatus
      });
      res = core.w10EvaluateNormalizedInputs(overrides);
    } else {
      evaluatedAt = sel.nowFixed || new Date().toISOString();
      res = core.w10EvaluateFromRawInputs({
        mode: mode, policy: policy, targetSha: targetRaw, evaluatedAt: evaluatedAt,
        localSummary: sel.inputs.localSummary,
        w09Input: sel.inputs.w09Input,
        w09Day: sel.inputs.w09Day,
        waivers: sel.inputs.waivers,
        previousReport: sel.inputs.previousReport
      });
    }
    if (!res.ok) {
      w10SetAlert('门禁评估失败：输入/策略校验未通过（脱敏错误）；当前报告与输入保持不变。');
      w10SetStatus('评估失败：请检查输入文件与完整目标提交 SHA。');
      return false;
    }
    sel.lastReport = res.report;
    if (sel.selectedFindingId && !res.report.findings.some(function (f) { return f.findingId === sel.selectedFindingId; })) {
      sel.selectedFindingId = null;
    }
    w10SetAlert(null);
    renderW10View();
    w10SetStatus('已生成 W10 门禁报告：' + res.report.decisionLabel + '（退出码 ' + res.report.exitCode + '，评分 ' + res.report.scoring.riskScore + '，' + res.report.findings.length + ' 条发现）；仅本地建议，不授予合并权限。');
    return true;
  }

  function parseW10FileText(text) {
    var trimmed = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
    var raw;
    try { raw = JSON.parse(trimmed); } catch (error) { return { ok: false }; }
    if (raw && raw.reportType === core.W10_REPORT_FORMAT) {
      var parsedW10 = core.parseW10GateReportText(trimmed);
      if (!parsedW10.ok) return { ok: false };
      return { ok: true, kind: 'w10Report', report: parsedW10.report };
    }
    if (raw && raw.format === core.W10_POLICY_FORMAT) {
      var parsedPolicy = core.parseW10PolicyText(trimmed);
      if (!parsedPolicy.ok) return { ok: false };
      return { ok: true, kind: 'policy', policy: parsedPolicy.policy };
    }
    if (raw && raw.format === core.W10_WAIVERS_FORMAT) {
      var parsedWaivers = core.parseW10WaiversText(trimmed);
      if (!parsedWaivers.ok) return { ok: false };
      return { ok: true, kind: 'waivers', waivers: parsedWaivers.waivers };
    }
    if (raw && raw.reportType === core.W09_REPORT_FORMAT) {
      var parsedW09Report = core.parseW09DailyReportText(trimmed);
      if (!parsedW09Report.ok) return { ok: false };
      return { ok: true, kind: 'w09Report', w09Input: parsedW09Report.report, label: 'W09 日报 ' + parsedW09Report.report.day };
    }
    if (raw && raw.format === core.W09_STATE_FORMAT) {
      var parsedW09State = core.parseW09StateText(trimmed);
      if (!parsedW09State.ok) return { ok: false };
      return { ok: true, kind: 'w09State', w09Input: parsedW09State.state, label: 'W09 状态（按 lastDay 日末快照）' };
    }
    var parsedLocal = core.parseW08LocalChecksSummaryText(trimmed);
    if (parsedLocal.ok) return { ok: true, kind: 'localSummary', localSummary: parsedLocal.summary };
    return { ok: false };
  }

  async function handleW10FileSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.w10.importSeq + 1;
    state.w10.importSeq = seq;
    if (list.length > 8) {
      w10SetAlert('导入失败：一次最多选择 8 份显式 W10 输入 JSON；当前状态保持不变。');
      return;
    }
    var total = 0;
    for (var si = 0; si < list.length; si += 1) {
      if (typeof list[si].size !== 'number' || list[si].size < 0 || list[si].size > core.W09_MAX_REPORT_BYTES) {
        w10SetAlert('导入失败：单份文件需不超过 W09 报告上限（6 MiB）；当前状态保持不变。');
        return;
      }
      total += list[si].size;
      if (total > 8 * 1024 * 1024) {
        w10SetAlert('导入失败：所选文件合计超过 8 MiB；当前状态保持不变。');
        return;
      }
    }
    try {
      var parsedList = [];
      for (var i = 0; i < list.length; i += 1) {
        var text = await list[i].text();
        if (seq !== state.w10.importSeq) return;
        var parsed = parseW10FileText(text);
        if (!parsed.ok) {
          w10SetAlert('导入失败：存在无法识别的格式、篡改或校验未通过的 W10/W09/W08 输入（脱敏错误）；当前状态保持不变。');
          return;
        }
        parsedList.push(parsed);
      }
      if (seq !== state.w10.importSeq) return;
      var counts = { w10Report: 0, policy: 0, waivers: 0, w09Report: 0, w09State: 0, localSummary: 0 };
      parsedList.forEach(function (item) { counts[item.kind] = (counts[item.kind] || 0) + 1; });
      if (counts.w10Report > 0) {
        if (list.length !== 1) {
          w10SetAlert('导入失败：W10 报告回读需单独选择 1 份报告 JSON；当前状态保持不变。');
          return;
        }
        w10LoadReportReadback(parsedList[0].report, '已回读 W10 门禁报告（校验通过：归一化输入重算与指纹一致；仅内存，不保存）。', '已回读 W10 门禁报告');
        return;
      }
      if (counts.policy > 1 || counts.waivers > 1 || counts.w09Report + counts.w09State > 1 || counts.localSummary > 1) {
        w10SetAlert('导入失败：同类型输入一次只能选择一份（策略/豁免/W09/本地摘要各至多 1 份）；当前状态保持不变。');
        return;
      }
      var sel = state.w10;
      var snapshot = {
        inputs: Object.assign({}, sel.inputs),
        customPolicy: sel.customPolicy,
        policyChoice: sel.policyChoice,
        sample: sel.sample,
        normalizedBase: sel.normalizedBase,
        nowFixed: sel.nowFixed,
        selectedFindingId: sel.selectedFindingId
      };
      var loadedLabels = [];
      parsedList.forEach(function (item) {
        if (item.kind === 'localSummary') { sel.inputs.localSummary = item.localSummary; loadedLabels.push('本地检查摘要'); }
        else if (item.kind === 'w09Report') { sel.inputs.w09Input = item.w09Input; sel.inputs.w09Day = null; loadedLabels.push(item.label); }
        else if (item.kind === 'w09State') { sel.inputs.w09Input = item.w09Input; sel.inputs.w09Day = null; loadedLabels.push(item.label); }
        else if (item.kind === 'policy') { sel.customPolicy = item.policy; sel.policyChoice = 'custom'; loadedLabels.push('自定义策略 ' + item.policy.policyId); }
        else if (item.kind === 'waivers') { sel.inputs.waivers = item.waivers; loadedLabels.push('限时豁免声明'); }
      });
      sel.sample = false;
      sel.normalizedBase = null;
      sel.nowFixed = null;
      sel.selectedFindingId = null;
      w10SetAlert(null);
      if (!evaluateW10()) {
        sel.inputs = snapshot.inputs;
        sel.customPolicy = snapshot.customPolicy;
        sel.policyChoice = snapshot.policyChoice;
        sel.sample = snapshot.sample;
        sel.normalizedBase = snapshot.normalizedBase;
        sel.nowFixed = snapshot.nowFixed;
        sel.selectedFindingId = snapshot.selectedFindingId;
        renderW10View();
        w10SetAlert('门禁评估失败：输入/策略/时间链校验未通过（脱敏错误）；已恢复原输入与报告，当前状态保持不变。');
        return;
      }
      w10SetStatus('已载入：' + loadedLabels.join('、') + '（仅内存，不保存）；已按当前模式/策略/目标评估。');
    } catch (error) {
      if (seq !== state.w10.importSeq) return;
      w10SetAlert('导入失败：无法读取所选本地文件；当前状态保持不变。');
    }
  }

  async function handleW10PreviousSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    var seq = state.w10.previousImportSeq + 1;
    state.w10.previousImportSeq = seq;
    if (list.length !== 1 || typeof list[0].size !== 'number' || list[0].size < 0 || list[0].size > core.W10_MAX_REPORT_BYTES) {
      w10SetAlert('导入上次报告失败：仅选择 1 份不超过 4 MiB 的 W10 报告 JSON；当前状态保持不变。');
      return;
    }
    if (state.w10.normalizedBase) {
      w10SetAlert('当前为 W10 报告回读视图；如需接续复核，请导入当前证据后用「导入上次 W10 报告」选择上次报告。');
      return;
    }
    try {
      var text = await list[0].text();
      if (seq !== state.w10.previousImportSeq) return;
      var parsed = core.parseW10GateReportText(text);
      if (!parsed.ok) {
        w10SetAlert('导入上次报告失败：W10 报告回读校验未通过（脱敏错误）；当前状态保持不变。');
        return;
      }
      var prevBefore = state.w10.inputs.previousReport;
      var sampleBefore = state.w10.sample;
      var selectedBefore = state.w10.selectedFindingId;
      state.w10.inputs.previousReport = parsed.report;
      state.w10.sample = false;
      state.w10.selectedFindingId = null;
      w10SetAlert(null);
      if (!evaluateW10()) {
        state.w10.inputs.previousReport = prevBefore;
        state.w10.sample = sampleBefore;
        state.w10.selectedFindingId = selectedBefore;
        renderW10View();
        w10SetAlert('导入上次报告失败：时间链校验未通过（上次报告评估时刻晚于本次评估时刻，禁止时间倒流/未来报告；脱敏错误）；当前报告与输入保持不变。');
        return;
      }
      w10SetStatus('已载入上次 W10 报告并完成跨报告复核（新增/持续/确证修复/复发/未确认；严格时间链与新证据）；仅内存，不保存。');
    } catch (error) {
      if (seq !== state.w10.previousImportSeq) return;
      w10SetAlert('导入上次报告失败：无法读取所选本地文件；当前状态保持不变。');
    }
  }

  function loadW10SyntheticSample() {
    var bundle = core.w10BuildSyntheticBundle();
    if (!bundle) {
      w10SetAlert('无法载入 W10 合成演示样例（脱敏错误）；当前状态保持不变。');
      return;
    }
    var sel = createDefaultW10State();
    sel.mode = bundle.mode;
    sel.policyChoice = 'default';
    sel.targetInput = bundle.targetSha;
    sel.inputs.localSummary = bundle.localSummary;
    sel.inputs.w09Input = bundle.w09Input;
    sel.inputs.w09Day = null;
    sel.inputs.waivers = bundle.waivers;
    sel.inputs.previousReport = bundle.previousReport;
    sel.nowFixed = bundle.evaluatedAt;
    sel.sample = true;
    state.w10 = sel;
    if (dom.w10TargetInput) dom.w10TargetInput.value = bundle.targetSha;
    w10SetAlert(null);
    evaluateW10();
    w10SetStatus('已载入 W10 合成演示样例（非真实证据）：合成本地检查摘要 + W09 合成演示日报 + 限时豁免审计 + 上次报告复核；永不产生真实放行。');
    showToast('已载入 W10 合成演示样例（非真实证据）');
  }

  function clearW10State() {
    state.w10.importSeq += 1;
    state.w10.previousImportSeq += 1;
    state.w10 = createDefaultW10State();
    w10SetAlert(null);
    renderW10View();
    w10SetStatus('已清空 W10 门禁输入与报告（仅内存；不影响 W09/W08 状态或工作台数据）。');
  }

  function w10Export(kind) {
    var report = state.w10.lastReport;
    if (!report) return;
    var names = core.w10GateReportFileNames();
    var text = null;
    var filename = null;
    var mime = 'application/json;charset=utf-8';
    if (kind === 'md') {
      text = core.w10RenderGateReportMarkdown(report);
      filename = names.markdown;
      mime = 'text/markdown;charset=utf-8';
    } else {
      text = core.w10SerializeGateReportJson(report);
      filename = names.json;
    }
    if (text === null || text === undefined) {
      w10SetAlert('导出门禁报告失败：报告序列化/回读校验未通过（脱敏错误）。');
      return;
    }
    triggerW08Download(filename, text, mime);
    w10SetAlert(null);
    w10SetStatus('已导出 ' + filename + '（' + report.decisionLabel + ' / 退出码 ' + report.exitCode + '；仅本地建议，不授予合并权限；仅显式点击触发，未上传网络）。');
    showToast('已导出 ' + filename);
  }

  function bindW10Events() {
    if (!dom.w10Panel) return;
    dom.w10OpenTopBtn.addEventListener('click', function () {
      if (state.view === 'w10') closeW10View();
      else openW10View();
    });
    dom.w10OpenBtn.addEventListener('click', openW10View);
    dom.w10BackBtn.addEventListener('click', closeW10View);
    dom.w10ImportBtn.addEventListener('click', function () { dom.w10FileInput.click(); });
    dom.w10FileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w10FileInput.files || []);
      dom.w10FileInput.value = '';
      handleW10FileSelection(files);
    });
    dom.w10PreviousBtn.addEventListener('click', function () { dom.w10PreviousInput.click(); });
    dom.w10PreviousInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w10PreviousInput.files || []);
      dom.w10PreviousInput.value = '';
      handleW10PreviousSelection(files);
    });
    dom.w10SampleBtn.addEventListener('click', loadW10SyntheticSample);
    dom.w10EvaluateBtn.addEventListener('click', function () { evaluateW10(); });
    dom.w10ClearBtn.addEventListener('click', clearW10State);
    dom.w10AlertDismiss.addEventListener('click', function () { w10SetAlert(null); });
    dom.w10ModeSelect.addEventListener('change', function () {
      state.w10.mode = dom.w10ModeSelect.value;
      if (dom.w10ModeChip) dom.w10ModeChip.textContent = '模式：' + (state.w10.mode === 'merge' ? '合并前评估（本地建议）' : '提交前预检（仅开发参考）');
      evaluateW10();
    });
    dom.w10PolicySelect.addEventListener('change', function () {
      if (dom.w10PolicySelect.value === 'custom' && !state.w10.customPolicy) {
        dom.w10PolicySelect.value = state.w10.policyChoice;
        w10SetAlert('尚未载入自定义策略 JSON；保持原策略。');
        return;
      }
      state.w10.policyChoice = dom.w10PolicySelect.value;
      evaluateW10();
    });
    dom.w10TargetInput.addEventListener('input', function () { state.w10.targetInput = dom.w10TargetInput.value; });
    dom.w10TargetInput.addEventListener('change', function () {
      state.w10.targetInput = dom.w10TargetInput.value;
      if (state.w10.lastReport) evaluateW10();
    });
    dom.w10TargetInput.addEventListener('keydown', function (event) {
      if (event.key === 'Enter') {
        event.preventDefault();
        state.w10.targetInput = dom.w10TargetInput.value;
        evaluateW10();
      }
    });
    dom.w10LineFilter.addEventListener('change', function () {
      state.w10.filter.line = dom.w10LineFilter.value;
      renderW10Findings(state.w10.lastReport);
      renderW10FindingDetail(state.w10.lastReport);
    });
    dom.w10SeverityFilter.addEventListener('change', function () {
      state.w10.filter.severity = dom.w10SeverityFilter.value;
      renderW10Findings(state.w10.lastReport);
      renderW10FindingDetail(state.w10.lastReport);
    });
    dom.w10CategoryFilter.addEventListener('change', function () {
      state.w10.filter.category = dom.w10CategoryFilter.value;
      renderW10Findings(state.w10.lastReport);
      renderW10FindingDetail(state.w10.lastReport);
    });
    dom.w10QueryInput.addEventListener('input', function () {
      state.w10.filter.query = dom.w10QueryInput.value;
      renderW10Findings(state.w10.lastReport);
      renderW10FindingDetail(state.w10.lastReport);
    });
    dom.w10ResetFilters.addEventListener('click', function () {
      state.w10.filter = { line: 'all', severity: 'all', category: 'all', query: '' };
      dom.w10LineFilter.value = 'all';
      dom.w10SeverityFilter.value = 'all';
      dom.w10CategoryFilter.value = 'all';
      dom.w10QueryInput.value = '';
      renderW10Findings(state.w10.lastReport);
      renderW10FindingDetail(state.w10.lastReport);
    });
    dom.w10ExportMdBtn.addEventListener('click', function () { w10Export('md'); });
    dom.w10ExportJsonBtn.addEventListener('click', function () { w10Export('json'); });
    dom.w10Panel.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-w10-action]') : null;
      if (!target) return;
      var action = target.dataset.w10Action;
      if (action === 'select-finding') {
        var id = target.dataset.findingId || null;
        state.w10.selectedFindingId = state.w10.selectedFindingId === id ? null : id;
        renderW10Findings(state.w10.lastReport);
        renderW10FindingDetail(state.w10.lastReport);
        if (state.w10.selectedFindingId && dom.w10FindingDetail && !dom.w10FindingDetail.hidden) {
          dom.w10FindingDetail.focus({ preventScroll: true });
        }
      } else if (action === 'close-detail') {
        state.w10.selectedFindingId = null;
        renderW10Findings(state.w10.lastReport);
        renderW10FindingDetail(state.w10.lastReport);
        if (dom.w10FindingList) {
          var firstBtn = dom.w10FindingList.querySelector('button[data-w10-action="select-finding"]');
          if (firstBtn) firstBtn.focus({ preventScroll: true });
        }
      }
    });
  }


  /* ---------- W11 自动化流水线只读视图（显式导入 / 合成演示 / 本地校验） ---------- */
  var W11_STATUS_LABELS = {
    passed: '通过', warning: '警告', 'check-failed': '检查失败', blocked: '阻断',
    insufficient: '证据不足', error: '执行错误', 'timed-out': '超时', canceled: '已取消', skipped: '已跳过'
  };
  var W11_KIND_LABELS = {
    'project-local-checks': '项目本地检查', 'w09-patrol': 'W09 巡检', 'w10-gate': 'W10 门禁',
    'redacted-archive': '脱敏归档', 'delivery-checklist': '交付检查清单'
  };
  var W11_OUTCOME_LABELS = {
    recovered: '已恢复', improved: '改善', degraded: '退化', unchanged: '不变',
    added: '新增任务', removed: '移除任务', 'new-failure': '新增失败', 'ongoing-failure': '持续失败',
    incomparable: '不可比'
  };
  var W11_CHECK_STATUS_LABELS = { passed: '通过', warning: '警告', failed: '失败', missing: '缺失', info: '信息' };

  function w11SetAlert(message) {
    if (!dom.w11Alert) return;
    if (!message) {
      dom.w11Alert.hidden = true;
      if (dom.w11AlertText) dom.w11AlertText.textContent = '';
      return;
    }
    if (dom.w11AlertText) dom.w11AlertText.textContent = message;
    dom.w11Alert.hidden = false;
  }

  function w11SetStatus(message) {
    if (dom.w11Status) dom.w11Status.textContent = message || '尚未载入流水线回执 · 仅显式本地文件 / 合成演示';
  }

  function w11Badge(text, status) {
    var span = h('span', 'w11-badge', text);
    if (status) span.dataset.status = status;
    return span;
  }

  function w11DecisionLabel(receipt) {
    if (!receipt) return '尚未载入';
    if (w11 && w11.W11_DECISION_LABELS && w11.W11_DECISION_LABELS[receipt.decision]) return w11.W11_DECISION_LABELS[receipt.decision];
    return receipt.decisionLabel || receipt.decision || '—';
  }

  function w11ShortHash(value) {
    return typeof value === 'string' && value.length > 16 ? value.slice(0, 12) + '…' : (value || '—');
  }

  function w11Text(value) {
    if (value === undefined || value === null) return '—';
    return String(value);
  }

  function updateW11EntrySummary() {
    if (!dom.w11EntrySummary) return;
    var current = state.w11.current;
    if (!current) {
      dom.w11EntrySummary.textContent = '尚未载入流水线回执 · 仅显式本地文件 / 合成演示';
      return;
    }
    var parts = [
      '结论：' + w11DecisionLabel(current) + '（退出码 ' + current.exitCode + '）',
      '阶段 ' + current.summary.tasksTotal,
      '可交付：' + (current.summary.deliveryReady ? '是' : '否')
    ];
    if (current.syntheticDemo) parts.push('合成演示');
    if (current.git && current.git.dirty) parts.push('工作树脏（诚实记录）');
    dom.w11EntrySummary.textContent = parts.join(' · ');
  }

  function w11ReadbackSummary(receipt, rawText) {
    if (!w11 || !receipt) return null;
    var checked = w11.w11ValidateReceipt(receipt);
    if (!checked.ok) return null;
    var text = typeof rawText === 'string' ? rawText : w11.w11SerializeReceiptJson(checked.receipt);
    if (typeof text !== 'string') return null;
    if (w08TextBytes(text) > w11.W11_MAX_RECEIPT_BYTES) return null;
    var reparsed = w11.w11ParseReceiptText(text);
    if (!reparsed.ok) return null;
    if (reparsed.receipt.receiptFingerprint !== checked.receipt.receiptFingerprint) return null;
    var serialized = w11.w11SerializeReceiptJson(reparsed.receipt);
    if (typeof serialized !== 'string') return null;
    var again = w11.w11ParseReceiptText(serialized);
    if (!again.ok || again.receipt.receiptFingerprint !== checked.receipt.receiptFingerprint) return null;
    return { ok: true, fingerprint: checked.receipt.receiptFingerprint, bytes: w08TextBytes(text) };
  }

  function w11ApplyReceipts(currentReceipt, previousReceipt, demoFlag, readback, message) {
    var nextCurrent = currentReceipt;
    var nextPrevious = previousReceipt || null;
    if (nextPrevious && nextPrevious.runId === nextCurrent.runId && nextPrevious.receiptFingerprint === nextCurrent.receiptFingerprint) nextPrevious = null;
    var comp = null;
    if (nextPrevious) {
      var result = w11.w11CompareReceipts(nextPrevious, nextCurrent);
      if (result.ok) comp = result.comparison;
    }
    state.w11.current = nextCurrent;
    state.w11.previous = nextPrevious;
    state.w11.comparison = comp;
    state.w11.demo = Boolean(demoFlag || nextCurrent.syntheticDemo || (nextPrevious && nextPrevious.syntheticDemo));
    state.w11.lastReadback = readback || null;
    state.w11.selectedTaskId = null;
    state.w11.filter = { status: 'all', query: '' };
    if (dom.w11StatusFilter) dom.w11StatusFilter.value = 'all';
    if (dom.w11QueryInput) dom.w11QueryInput.value = '';
    w11SetAlert(null);
    renderW11View();
    w11SetStatus(message || '已载入 W11 执行回执到内存（回读校验通过；不联网、不保存）。');
  }

  function handleW11FileSelection(files) {
    var list = Array.prototype.slice.call(files || []);
    if (!list.length) return;
    if (!w11) { w11SetAlert('W11 核心脚本未加载，无法校验回执。'); return; }
    if (list.length > 2) { w11SetAlert('导入失败：一次最多选择 2 份回执（第一份作为上次快照，第二份作为当前快照）；当前状态保持不变。'); return; }
    for (var i = 0; i < list.length; i += 1) {
      if (typeof list[i].size !== 'number' || list[i].size < 0 || list[i].size > w11.W11_MAX_RECEIPT_BYTES) {
        w11SetAlert('导入失败：回执文件必须不超过 4 MiB；当前流水线状态保持不变。');
        return;
      }
    }
    var seq = state.w11.importSeq + 1;
    state.w11.importSeq = seq;
    Promise.all(list.map(function (file) { return file.text(); })).then(function (texts) {
      if (seq !== state.w11.importSeq) return;
      var parsed = [];
      for (var j = 0; j < texts.length; j += 1) {
        if (w08TextBytes(texts[j]) > w11.W11_MAX_RECEIPT_BYTES) {
          w11SetAlert('导入失败：回执超过 4 MiB 上限；当前流水线状态保持不变。');
          return;
        }
        var check = w11.w11ParseReceiptText(texts[j]);
        if (!check.ok) {
          var reason = check.errors && check.errors.length ? check.errors[0].message : '回执校验未通过';
          w11SetAlert('导入失败：' + reason + '；当前流水线状态保持不变。');
          return;
        }
        var readback = w11ReadbackSummary(check.receipt, texts[j]);
        if (!readback) {
          w11SetAlert('导入失败：回执二次回读/指纹校验不一致；当前流水线状态保持不变。');
          return;
        }
        parsed.push({ receipt: check.receipt, readback: readback });
      }
      var currentLoaded = parsed[parsed.length - 1];
      var previousLoaded = null;
      if (parsed.length === 2) previousLoaded = parsed[0].receipt;
      else if (state.w11.current && state.w11.current.receiptFingerprint !== currentLoaded.receipt.receiptFingerprint) previousLoaded = state.w11.current;
      var demoFlag = Boolean(currentLoaded.receipt.syntheticDemo || (previousLoaded && previousLoaded.syntheticDemo));
      w11ApplyReceipts(currentLoaded.receipt, previousLoaded, demoFlag, currentLoaded.readback,
        '已显式导入 ' + parsed.length + ' 份 W11 回执（回读校验通过）；当前结论 ' + w11DecisionLabel(currentLoaded.receipt) + '（退出码 ' + currentLoaded.receipt.exitCode + '；仅本地建议）。');
      showToast('已载入 W11 回执');
    }).catch(function () {
      if (seq !== state.w11.importSeq) return;
      w11SetAlert('导入失败：无法读取本地 JSON 文件；当前流水线状态保持不变。');
    });
  }

  function loadW11SyntheticSample() {
    if (!w11) { w11SetAlert('W11 核心脚本未加载，无法载入合成演示。'); return; }
    try {
      var bundle = w11.w11BuildSyntheticBundle();
      var currentCheck = w11.w11ValidateReceipt(bundle.current);
      var previousCheck = w11.w11ValidateReceipt(bundle.previous);
      if (!currentCheck.ok || !previousCheck.ok) { w11SetAlert('合成演示回读校验失败（脱敏错误）。'); return; }
      var readback = w11ReadbackSummary(currentCheck.receipt, null);
      if (!readback) { w11SetAlert('合成演示回读校验失败（脱敏错误）。'); return; }
      w11ApplyReceipts(currentCheck.receipt, previousCheck.receipt, true, readback,
        '已载入 W11 合成演示（当前 + 上次快照，共 2 份）：仅展示界面与对比语义，永不真实通过或交付。');
      showToast('已载入 W11 合成演示');
    } catch (error) {
      w11SetAlert('合成演示构造/校验失败（脱敏错误）。');
    }
  }

  function clearW11State() {
    state.w11.importSeq += 1;
    state.w11 = createDefaultW11State();
    if (dom.w11StatusFilter) dom.w11StatusFilter.value = 'all';
    if (dom.w11QueryInput) dom.w11QueryInput.value = '';
    w11SetAlert(null);
    renderW11View();
    w11SetStatus('已清空 W11 流水线视图（仅内存；不影响 W07-W10 或工作台数据）。');
    updateW11EntrySummary();
    showToast('已清空 W11');
  }

  function openW11View() {
    setView('w11');
    renderW11View();
    if (dom.w11Panel) dom.w11Panel.focus({ preventScroll: true });
  }

  function closeW11View() {
    setView('workbench');
    if (dom.w11OpenBtn && !dom.w11OpenBtn.hidden) dom.w11OpenBtn.focus({ preventScroll: true });
    else if (dom.w11OpenTopBtn) dom.w11OpenTopBtn.focus({ preventScroll: true });
  }

  function w11FilteredTasks(receipt) {
    if (!receipt) return [];
    var filter = state.w11.filter;
    var query = (filter.query || '').trim().toLowerCase();
    return receipt.tasks.filter(function (task) {
      var statusOk = true;
      if (filter.status === 'failed') statusOk = ['check-failed', 'blocked', 'error', 'timed-out', 'canceled'].indexOf(task.status) !== -1;
      else if (filter.status === 'insufficient') statusOk = task.status === 'insufficient';
      else if (filter.status === 'warning') statusOk = task.status === 'warning';
      else if (filter.status === 'restored') statusOk = task.restored === true;
      else if (filter.status === 'skipped') statusOk = task.status === 'skipped';
      else if (filter.status === 'passed') statusOk = task.status === 'passed';
      if (!statusOk) return false;
      if (!query) return true;
      var parts = [task.id, task.type, task.status, W11_STATUS_LABELS[task.status] || '', task.diagnosis || '', task.skipReason || '',
        (task.reasonCodes || []).join(' '), (task.evidenceRefs || []).map(function (r) { return r.alias + ' ' + r.kind + ' ' + r.ref; }).join(' '),
        (task.attempts || []).map(function (a) { return a.status + ' ' + (a.diagnosis || '') + ' ' + (a.logAlias || ''); }).join(' ')];
      return parts.join(' ').toLowerCase().indexOf(query) !== -1;
    });
  }

  function renderW11Summary() {
    var receipt = state.w11.current;
    if (dom.w11SourceChip) dom.w11SourceChip.textContent = receipt ? ('来源：' + (receipt.syntheticDemo ? '合成演示（非真实）' : '显式本地回执')) : '来源：未载入';
    if (dom.w11DemoBanner) dom.w11DemoBanner.hidden = !(receipt && (receipt.syntheticDemo || state.w11.demo));
    if (dom.w11DecisionChip) {
      dom.w11DecisionChip.textContent = receipt ? ('结论：' + w11DecisionLabel(receipt)) : '结论：尚未载入';
      dom.w11DecisionChip.dataset.decision = receipt ? receipt.decision : 'none';
    }
    if (dom.w11ExitChip) dom.w11ExitChip.textContent = receipt ? ('退出码：' + receipt.exitCode + ' · ' + (receipt.pipelineStatus || '—')) : '退出码：—';
    if (dom.w11ReadbackChip) {
      var rb = state.w11.lastReadback;
      dom.w11ReadbackChip.textContent = rb && rb.ok ? ('回读：通过 · ' + w11ShortHash(rb.fingerprint)) : (receipt ? '回读：待校验' : '回读：未验证');
      dom.w11ReadbackChip.dataset.state = rb && rb.ok ? 'ok' : 'none';
    }
    if (dom.w11Meta) {
      if (!receipt) dom.w11Meta.textContent = '显式导入回执后在此展示来源、Git 完整 SHA/脏状态、时间与任务计数；不自动读取本地文件。';
      else dom.w11Meta.textContent = 'Git ' + receipt.git.head + (receipt.git.dirty ? '（工作树脏）' : '（干净）') +
        ' · 规则 ' + receipt.rulesVersion + ' · ' + receipt.timing.startedAt + ' → ' + receipt.timing.finishedAt +
        '（' + receipt.timing.durationMs + ' ms）· 最大并发 ' + receipt.limits.maxConcurrency +
        (receipt.restoredFromRunId ? ' · 恢复自 ' + receipt.restoredFromRunId : '') +
        ' · 本地建议=' + (receipt.localAdviceOnly ? '是' : '否') + ' · 合并权限=' + receipt.mergeAuthority;
    }
    if (dom.w11BoundaryNote) dom.w11BoundaryNote.textContent = receipt
      ? (receipt.notice + ' 限制：' + (receipt.limitations || []).join('；'))
      : '边界：W11 只编排本地白名单任务并归档脱敏证据；报告不是合并权限，不发送远端通知，不虚构实测，不把关闭/取消/缺证包装成通过。';
    if (dom.w11SummaryStrip) {
      dom.w11SummaryStrip.textContent = '';
      if (!receipt) return;
      var sm = receipt.summary;
      var pills = [
        ['任务', sm.tasksTotal], ['通过', sm.passed], ['警告', sm.warning], ['检查失败', sm.checkFailed],
        ['证据不足', sm.insufficient], ['阻断', sm.blocked], ['执行错误', sm.error], ['超时', sm.timedOut],
        ['取消', sm.canceled], ['跳过', sm.skipped], ['已恢复', sm.restored], ['重试', sm.retries],
        ['事件', sm.eventsCount], ['门禁', sm.gateDecision || '—'], ['清单', sm.checklistStatus || '—'],
        ['可交付', sm.deliveryReady ? '是' : '否'], ['归档', sm.archivePresent ? '有' : '无']
      ];
      pills.forEach(function (pair) {
        var pill = h('span', 'w11-pill', pair[0] + '：' + pair[1]);
        dom.w11SummaryStrip.append(pill);
      });
    }
  }

  function renderW11TaskRow(task, receipt) {
    var row = document.createElement('button');
    row.type = 'button';
    row.className = 'w11-task-row';
    row.dataset.w11Action = 'select-task';
    row.dataset.taskId = task.id;
    row.setAttribute('aria-pressed', state.w11.selectedTaskId === task.id ? 'true' : 'false');
    var head = h('span', 'w11-task-head');
    head.append(w11Badge(W11_STATUS_LABELS[task.status] || task.status, task.status));
    head.append(h('strong', 'w11-task-id', task.id));
    head.append(h('span', 'w11-task-type', (W11_KIND_LABELS[task.type] || task.type) + ' · ' + task.type));
    if (task.restored) head.append(w11Badge('已恢复', 'restored'));
    if (task.retryCount > 0) head.append(w11Badge('重试 ' + task.retryCount, 'retry'));
    row.append(head);
    var meta = h('span', 'w11-task-meta');
    meta.append(h('span', '', '退出码 ' + (task.exitCode === null ? '—' : task.exitCode)));
    meta.append(h('span', '', '耗时 ' + (task.durationMs === null ? '—' : task.durationMs + ' ms')));
    meta.append(h('span', '', '尝试 ' + (task.attempts ? task.attempts.length : 0)));
    meta.append(h('span', '', '依赖 ' + ((task.dependsOn && task.dependsOn.length) ? task.dependsOn.join('、') : '无')));
    if (task.startedAt) meta.append(h('span', '', '开始 ' + task.startedAt));
    row.append(meta);
    var note = task.skipReason ? ('跳过原因：' + task.skipReason) : (task.diagnosis || (task.reasonCodes && task.reasonCodes.length ? task.reasonCodes.join('、') : ''));
    if (note) row.append(h('span', 'w11-task-note', note));
    if (task.evidenceRefs && task.evidenceRefs.length) {
      row.append(h('span', 'w11-task-refs', '证据：' + task.evidenceRefs.map(function (r) { return r.kind + ':' + r.alias; }).join(' · ')));
    }
    return row;
  }

  function renderW11Events(receipt) {
    if (!dom.w11EventList || !dom.w11EventsChip) return;
    dom.w11EventList.textContent = '';
    if (!receipt) {
      dom.w11EventsChip.textContent = '机器可读进度事件（0）';
      return;
    }
    dom.w11EventsChip.textContent = '机器可读进度事件（' + receipt.events.length + '）· 点击展开/收起';
    receipt.events.forEach(function (ev) {
      var li = h('li', 'w11-event-item');
      var text = '#' + ev.seq + ' ' + ev.type + (ev.taskId ? ' · ' + ev.taskId : '') +
        (ev.attempt !== null && ev.attempt !== undefined ? ' · 尝试 ' + ev.attempt : '') +
        (ev.status ? ' · ' + ev.status : '') +
        (ev.exitCode !== null && ev.exitCode !== undefined ? ' · exit=' + ev.exitCode : '') +
        (ev.durationMs !== null && ev.durationMs !== undefined ? ' · ' + ev.durationMs + 'ms' : '') +
        (ev.reason ? ' · ' + ev.reason : '') + (ev.detail ? ' · ' + ev.detail : '');
      li.textContent = text;
      dom.w11EventList.append(li);
    });
  }

  function w11RenderEvidenceTrace(task, receipt, container) {
    var evidence = receipt.evidence || {};
    if (task.type === 'w09-patrol' || (state.w11.selectedTaskId === task.id && evidence.w09Report)) {
      var w9 = evidence.w09Report;
      if (w9) {
        container.append(h('h4', '', 'W09 巡检证据追溯'));
        container.append(h('p', '', '日期 ' + (w9.day || '—') + ' · 基线 ' + (w9.baseline ? w9.baseline.status : '—') +
          ' · 告警 ' + (w9.summary ? w9.summary.alertsTotal : (w9.alerts ? w9.alerts.length : '—')) +
          ' · 待跟进 ' + (w9.summary ? w9.summary.followUpCount : '—') +
          ' · 当日复验 ' + (w9.retestsOnDay ? w9.retestsOnDay.length : 0) +
          ' · 真实合成=' + (w9.synthetic === false ? '真实' : '合成/未知') +
          ' · 合成演示隔离=' + (w9.synthetic === false ? '真实证据' : '演示')));
        if (w9.alerts && w9.alerts.length) {
          var ul9 = document.createElement('ul');
          ul9.className = 'w11-trace-list';
          w9.alerts.slice(0, 12).forEach(function (a) {
            var li = h('li', '', (a.type || '—') + ' · ' + (a.line || 'ALL') + ' · ' + (a.status || '—') +
              ' · 确认回归=' + (a.confirmedRegression === true ? '是' : '否') + ' · ' + (a.title || a.ruleId || a.alertId || ''));
            ul9.append(li);
          });
          container.append(ul9);
          if (w9.alerts.length > 12) container.append(h('p', 'w08-note', '仅展示前 12 条告警；完整内容在回执内嵌 W09 日报证据中。'));
        }
        if (w9.retestsOnDay && w9.retestsOnDay.length) {
          container.append(h('p', 'w08-note', '当日异常复验（W09 负责）：' + w9.retestsOnDay.map(function (r) {
            return (r.alertId || r.roundKey || '复验') + '→' + (r.alertStatus || r.outcome || r.status || '已记录');
          }).join('；') + '；复验不吞首次失败，不将未确认变慢宣称为修复。'));
        }
      }
    }
    if (task.type === 'w10-gate' || (state.w11.selectedTaskId === task.id && evidence.w10Report)) {
      var g = evidence.w10Report;
      if (g) {
        container.append(h('h4', '', 'W10 门禁证据追溯'));
        container.append(h('p', '', '决策 ' + g.decision + '（退出码 ' + g.exitCode + '）· 模式 ' + (g.mode || '—') +
          ' · 目标 ' + (g.targetCommit || '—') + ' · 策略 ' + (g.policy ? g.policy.policyId : '—') +
          ' · 发现 ' + (g.findings ? g.findings.length : 0) + ' 条 · 评分 ' + (g.scoring ? g.scoring.riskScore + '/' + g.scoring.grade : '—')));
        if (g.findings && g.findings.length) {
          var ul10 = document.createElement('ul');
          ul10.className = 'w11-trace-list';
          g.findings.slice(0, 15).forEach(function (f) {
            ul10.append(h('li', '', (f.severity || '—') + ' · ' + (f.ruleId || '—') + ' · ' + (f.line || 'ALL') + ' · ' +
              (f.title || f.message || f.summary || '') + (f.waived ? '（已声明豁免，不代表审批）' : '')));
          });
          container.append(ul10);
          if (g.findings.length > 15) container.append(h('p', 'w08-note', '仅展示前 15 条发现；完整内容在回执内嵌 W10 报告中。'));
        } else {
          container.append(h('p', 'w08-note', 'W10 报告无发现。'));
        }
        if (g.waivers && Array.isArray(g.waivers) && g.waivers.length) {
          container.append(h('p', 'w08-note', '豁免声明 ' + g.waivers.length + ' 条：' + g.waivers.map(function (wv) {
            return (wv.waiverId || wv.id || '声明') + '=' + (wv.status || wv.effective ? '已生效' : '未生效');
          }).join('；') + '；本地声明不代表真正审批。'));
        }
      }
    }
    if (task.type === 'project-local-checks' && evidence.localSummary) {
      var ls = evidence.localSummary;
      container.append(h('h4', '', '本地检查摘要证据追溯'));
      var suites = ls.suites || [];
      var results = ls.results || {};
      container.append(h('p', '', '声明 suite：' + (Array.isArray(suites) ? suites.join('、') : '—') +
        ' · 结果：' + (Array.isArray(suites) ? suites.map(function (name) { return name + '=' + (results[name] === undefined ? '—' : results[name]); }).join('、') : '—') +
        ' · 干净提交=' + (ls.clean_commit === true ? '是' : '否') +
        ' · checkout=' + (ls.checkout ? ls.checkout.head + (ls.checkout.dirty ? '（脏）' : '（净）') : '—')));
    }
  }

  function renderW11TaskDetail(receipt) {
    if (!dom.w11TaskDetail) return;
    var detail = dom.w11TaskDetail;
    detail.textContent = '';
    if (!receipt || !state.w11.selectedTaskId) {
      detail.hidden = true;
      return;
    }
    var task = null;
    receipt.tasks.forEach(function (t) { if (t.id === state.w11.selectedTaskId) task = t; });
    if (!task) { detail.hidden = true; return; }
    detail.hidden = false;
    var head = h('div', 'w11-detail-head');
    head.append(h('h4', '', '阶段详情 · ' + task.id + '（' + (W11_KIND_LABELS[task.type] || task.type) + '）'));
    var closeBtn = h('button', 'btn btn-quiet btn-small', '关闭详情');
    closeBtn.type = 'button';
    closeBtn.dataset.w11Action = 'close-detail';
    head.append(closeBtn);
    detail.append(head);
    detail.append(h('p', '', '状态 ' + (W11_STATUS_LABELS[task.status] || task.status) + ' · 退出码 ' + w11Text(task.exitCode) +
      ' · 耗时 ' + (task.durationMs === null ? '—' : task.durationMs + ' ms') +
      ' · 尝试 ' + task.attempts.length + ' · 重试 ' + task.retryCount +
      ' · 来源 ' + task.source + ' · 恢复=' + (task.restored ? '是（来自 ' + task.restoredFromRunId + '）' : '否') +
      ' · 跳过原因 ' + (task.skipReason || '—') + ' · 诊断 ' + (task.diagnosis || '—')));
    if (task.reasonCodes && task.reasonCodes.length) detail.append(h('p', 'w08-note', '原因码：' + task.reasonCodes.join('、')));
    if (task.startedAt || task.finishedAt) detail.append(h('p', 'w08-note', '时间：' + (task.startedAt || '—') + ' → ' + (task.finishedAt || '—')));
    if (task.outputs && Object.keys(task.outputs).length) detail.append(h('p', 'w08-note', '输出摘要：' + JSON.stringify(task.outputs)));
    if (task.attempts && task.attempts.length) {
      detail.append(h('h4', '', '尝试与脱敏日志摘录（首次失败保留；复验/重试不吞首次失败）'));
      var ul = document.createElement('ul');
      ul.className = 'w11-attempt-list';
      task.attempts.forEach(function (at) {
        var li = h('li', 'w11-attempt-item');
        var line = '尝试 ' + at.attempt + ' · ' + at.kind + ' · ' + (W11_STATUS_LABELS[at.status] || at.status) +
          ' · exit=' + w11Text(at.exitCode) + ' · ' + (at.durationMs === null ? '—' : at.durationMs + ' ms') +
          ' · 临时错误=' + (at.transient ? '是' : '否') +
          ' · 日志 ' + (at.logAlias || '—') + ' · 摘要 ' + w11ShortHash(at.logSha256) +
          (at.diagnosis ? ' · 诊断 ' + at.diagnosis : '');
        li.append(h('p', 'w11-attempt-line', line));
        var pre = h('pre', 'w11-log-excerpt', at.logExcerpt || '（无日志摘录）');
        li.append(pre);
        ul.append(li);
      });
      detail.append(ul);
    }
    if (task.evidenceRefs && task.evidenceRefs.length) {
      detail.append(h('h4', '', '脱敏证据引用（仅别名/相对路径/指纹，不含原始日志或外部路径）'));
      var refs = document.createElement('ul');
      refs.className = 'w11-trace-list';
      task.evidenceRefs.forEach(function (r) {
        refs.append(h('li', '', r.kind + ' · ' + r.alias + ' · ' + r.ref + ' · sha256 ' + w11ShortHash(r.sha256) + ' · ' + r.bytes + ' 字节'));
      });
      detail.append(refs);
    }
    w11RenderEvidenceTrace(task, receipt, detail);
  }

  function renderW11Tasks() {
    if (!dom.w11TaskList) return;
    var receipt = state.w11.current;
    dom.w11TaskList.textContent = '';
    if (!receipt) {
      if (dom.w11ProgressChip) dom.w11ProgressChip.textContent = '0 阶段';
      if (dom.w11FilterMeta) dom.w11FilterMeta.textContent = '尚未载入阶段。';
      renderW11TaskDetail(null);
      return;
    }
    var filtered = w11FilteredTasks(receipt);
    if (state.w11.selectedTaskId && !filtered.some(function (t) { return t.id === state.w11.selectedTaskId; })) state.w11.selectedTaskId = null;
    if (dom.w11ProgressChip) dom.w11ProgressChip.textContent = '共 ' + receipt.tasks.length + ' 阶段 · 显示 ' + filtered.length;
    if (dom.w11FilterMeta) dom.w11FilterMeta.textContent = '显示 ' + filtered.length + ' / ' + receipt.tasks.length + ' 阶段；点击阶段查看详情/尝试/复验与门禁追溯。' +
      (receipt.syntheticDemo ? ' 当前为合成演示：非真实执行证据。' : ' 真实回执：工作树' + (receipt.git.dirty ? '脏（诚实阻断）' : '干净') + '。');
    if (!filtered.length) {
      dom.w11TaskList.append(h('p', 'w08-note', '当前筛选条件下没有阶段。'));
    } else {
      filtered.forEach(function (task) { dom.w11TaskList.append(renderW11TaskRow(task, receipt)); });
    }
    renderW11TaskDetail(receipt);
  }

  function renderW11Compare() {
    if (!dom.w11CompareSummary || !dom.w11CompareList) return;
    dom.w11CompareSummary.textContent = '';
    dom.w11CompareList.textContent = '';
    var receipt = state.w11.current;
    var previous = state.w11.previous;
    var comp = state.w11.comparison;
    if (dom.w11CompareChip) dom.w11CompareChip.textContent = comp ? (comp.comparable ? '可比 · 指纹 ' + w11ShortHash(comp.comparisonFingerprint) : '不可比') : (receipt && !previous ? '无上次快照' : '未对比');
    if (!receipt) {
      dom.w11CompareSummary.append(h('p', 'w08-note', '尚未载入回执。'));
      return;
    }
    if (!previous || !comp) {
      dom.w11CompareSummary.append(h('p', 'w08-note', '尚无可比的上次快照：再次导入另一份回执（或一次选择两份），或载入合成演示样例，即可查看同任务状态/时长变化与新增失败/恢复。'));
      return;
    }
    dom.w11CompareSummary.append(h('p', '', '上次：' + comp.previousRunId + '（' + comp.previousDecision + ' / 退出码 ' + comp.previousExitCode + '）→ 当前：' + comp.currentRunId + '（' + comp.currentDecision + ' / 退出码 ' + comp.currentExitCode + '）'));
    dom.w11CompareSummary.append(h('p', '', '可比：' + (comp.comparable ? '是' : '否') + (comp.reasons && comp.reasons.length ? '（' + comp.reasons.join('、') + '）' : '') +
      ' · 任务对比 ' + comp.summary.tasksCompared + ' · 新增 ' + comp.summary.added + ' · 移除 ' + comp.summary.removed + ' · 不变 ' + comp.summary.unchanged +
      ' · 恢复 ' + comp.summary.recovered + ' · 改善 ' + comp.summary.improved + ' · 退化 ' + comp.summary.degraded +
      ' · 新增失败 ' + comp.summary.newFailures + ' · 持续失败 ' + comp.summary.ongoingFailures + ' · 不可比 ' + comp.summary.incomparable));
    dom.w11CompareSummary.append(h('p', 'w08-note', '来源：' + (comp.syntheticDemo ? '合成演示' : '真实本地回执') + '；规则 ' + comp.rulesVersion +
      '；Git ' + comp.previousGit.head + ' → ' + comp.currentGit.head + '；缺测/不可比/取消不宣称修复，时长仅在两侧均有效时对比。'));
    var tableWrap = document.createElement('div');
    tableWrap.className = 'w11-compare-table-wrap';
    var table = document.createElement('table');
    table.className = 'w11-compare-table';
    var thead = document.createElement('thead');
    var trh = document.createElement('tr');
    ['任务', '上次状态', '当前状态', '结果', '时长变化ms', '说明'].forEach(function (label) { trh.append(h('th', '', label)); });
    thead.append(trh);
    table.append(thead);
    var tbody = document.createElement('tbody');
    (comp.tasks || []).forEach(function (row) {
      var tr = document.createElement('tr');
      tr.append(h('td', '', row.taskId));
      tr.append(h('td', '', row.previousStatus || '—'));
      tr.append(h('td', '', row.currentStatus || '—'));
      var outcomeCell = h('td', '');
      outcomeCell.append(w11Badge(W11_OUTCOME_LABELS[row.outcome] || row.outcome, row.outcome));
      tr.append(outcomeCell);
      tr.append(h('td', '', row.durationDeltaMs === null || row.durationDeltaMs === undefined ? '不可比' : String(row.durationDeltaMs)));
      tr.append(h('td', '', row.note || '—'));
      tbody.append(tr);
    });
    table.append(tbody);
    tableWrap.append(table);
    dom.w11CompareList.append(tableWrap);
    var findings = comp.findings || {};
    var findingsBox = h('div', 'w11-compare-findings');
    findingsBox.append(h('h4', '', 'W10 发现对比'));
    if (!findings.comparable) {
      findingsBox.append(h('p', 'w08-note', '不可比' + (findings.reasons && findings.reasons.length ? '（' + findings.reasons.join('、') + '）' : '') + '，不宣称修复或新增失败。'));
    } else {
      findingsBox.append(h('p', '', '新增发现 ' + (findings.newFindings || []).length + ' · 恢复发现 ' + (findings.recoveredFindings || []).length + ' · 持续发现 ' + (findings.ongoingFindings || []).length + ' · 未确认/不宣称修复 ' + (findings.unconfirmedFindings || []).length));
      (findings.newFindings || []).slice(0, 10).forEach(function (f) { findingsBox.append(h('p', 'w08-note', '新增 [' + (f.kind || 'finding') + '] ' + (f.ruleId || '') + ' / ' + (f.line || '') + '：' + (f.title || ''))); });
      (findings.recoveredFindings || []).slice(0, 10).forEach(function (f) { findingsBox.append(h('p', 'w08-note', '恢复 [' + (f.kind || 'finding') + '] ' + (f.ruleId || '') + ' / ' + (f.line || '') + '：' + (f.title || ''))); });
      (findings.unconfirmedFindings || []).slice(0, 10).forEach(function (f) { findingsBox.append(h('p', 'w08-note', '未确认 [' + (f.ruleId || '') + ' / ' + (f.line || '') + ']：' + (f.title || '') + '（' + (f.reason || 'unconfirmed') + '）')); });
      if (!(findings.newFindings || []).length && !(findings.recoveredFindings || []).length && !(findings.unconfirmedFindings || []).length) findingsBox.append(h('p', 'w08-note', '无新增、恢复或未确认发现。'));
    }
    dom.w11CompareList.append(findingsBox);
  }

  function renderW11ChecklistAndEvidence() {
    var receipt = state.w11.current;
    if (dom.w11ChecklistList) dom.w11ChecklistList.textContent = '';
    if (dom.w11ArchiveBox) dom.w11ArchiveBox.textContent = '';
    if (dom.w11InputsBox) dom.w11InputsBox.textContent = '';
    if (!receipt) {
      if (dom.w11ChecklistChip) dom.w11ChecklistChip.textContent = '未载入清单';
      if (dom.w11ChecklistMeta) dom.w11ChecklistMeta.textContent = '尚未载入交付检查清单。';
      if (dom.w11ArchiveBox) dom.w11ArchiveBox.append(h('p', 'w08-note', '尚未载入脱敏归档信息。'));
      if (dom.w11InputsBox) dom.w11InputsBox.append(h('p', 'w08-note', '尚未载入显式输入指纹。'));
      return;
    }
    var checklist = receipt.checklist;
    if (dom.w11ChecklistChip) dom.w11ChecklistChip.textContent = receipt.archive.present ? ('归档：' + receipt.archive.formatVersion + ' · 清单：' + (checklist ? checklist.status : '缺失')) : '未归档';
    if (dom.w11ChecklistMeta) dom.w11ChecklistMeta.textContent = checklist
      ? ('清单状态 ' + checklist.status + ' · 可交付=' + (checklist.deliveryReady ? '是' : '否') + ' · 回读指纹 ' + w11ShortHash(checklist.checklistFingerprint) + ' · 仅本地建议，不是合并/发布/审批权限。')
      : '回执未包含已生成的交付清单（可能被跳过/取消/执行错误），不可视为可交付。';
    if (checklist && dom.w11ChecklistList) {
      checklist.items.forEach(function (item) {
        var row = h('div', 'w11-checklist-item');
        var head = h('div', 'w11-checklist-head');
        head.append(w11Badge(W11_CHECK_STATUS_LABELS[item.status] || item.status, item.status));
        head.append(h('strong', '', item.title + (item.required ? '（必选）' : '（信息）')));
        row.append(head);
        row.append(h('p', '', item.detail || ''));
        if (item.evidenceRefs && item.evidenceRefs.length) row.append(h('p', 'w08-note', '证据别名：' + item.evidenceRefs.join('、')));
        dom.w11ChecklistList.append(row);
      });
    } else if (dom.w11ChecklistList) {
      dom.w11ChecklistList.append(h('p', 'w08-note', '无内嵌交付清单。'));
    }
    if (dom.w11ArchiveBox) {
      dom.w11ArchiveBox.append(h('h4', '', '脱敏归档快照'));
      if (receipt.archive.present) {
        dom.w11ArchiveBox.append(h('p', '', '格式 ' + receipt.archive.formatVersion + ' · 引用 ' + receipt.archive.ref + ' · 别名 ' + receipt.archive.alias + ' · 指纹 ' + w11ShortHash(receipt.archive.sha256) + ' · ' + receipt.archive.bytes + ' 字节'));
      } else {
        dom.w11ArchiveBox.append(h('p', 'w08-note', '未生成归档（任务可能失败/跳过/取消）。'));
      }
      dom.w11ArchiveBox.append(h('p', 'w08-note', '内嵌证据：本地摘要 ' + (receipt.evidence.localSummary ? '有' : '无') +
        ' · W09 日报 ' + (receipt.evidence.w09Report ? '有' : '无') +
        ' · W10 报告 ' + (receipt.evidence.w10Report ? '有' : '无') +
        '；归档不是审批，不是交付授权。'));
    }
    if (dom.w11InputsBox) {
      dom.w11InputsBox.append(h('h4', '', '显式输入指纹与来源追溯'));
      if (!receipt.inputs || !receipt.inputs.length) {
        dom.w11InputsBox.append(h('p', 'w08-note', '无显式导入输入指纹（可能为合成演示或仅默认运行）。'));
      } else {
        var ul = document.createElement('ul');
        ul.className = 'w11-trace-list';
        receipt.inputs.forEach(function (inp) {
          ul.append(h('li', '', inp.kind + ' · ' + inp.alias + ' · sha256 ' + w11ShortHash(inp.sha256) + ' · ' + inp.bytes + ' 字节 · 有效=' + (inp.valid ? '是' : '否')));
        });
        dom.w11InputsBox.append(ul);
      }
    }
  }

  function updateW11ExportButtons() {
    var receipt = state.w11.current;
    var hasReceipt = Boolean(receipt);
    var hasChecklist = Boolean(receipt && receipt.checklist);
    var hasCompare = Boolean(receipt && state.w11.previous && state.w11.comparison);
    if (dom.w11ExportReceiptJsonBtn) dom.w11ExportReceiptJsonBtn.disabled = !hasReceipt;
    if (dom.w11ExportReceiptMdBtn) dom.w11ExportReceiptMdBtn.disabled = !hasReceipt;
    if (dom.w11ExportChecklistJsonBtn) dom.w11ExportChecklistJsonBtn.disabled = !hasChecklist;
    if (dom.w11ExportChecklistMdBtn) dom.w11ExportChecklistMdBtn.disabled = !hasChecklist;
    if (dom.w11ExportCompareJsonBtn) dom.w11ExportCompareJsonBtn.disabled = !hasCompare;
    if (dom.w11ExportCompareMdBtn) dom.w11ExportCompareMdBtn.disabled = !hasCompare;
  }

  function renderW11View() {
    renderW11Summary();
    renderW11Tasks();
    renderW11Events(state.w11.current);
    renderW11Compare();
    renderW11ChecklistAndEvidence();
    updateW11ExportButtons();
    updateW11EntrySummary();
  }

  function w11Export(kind) {
    if (!w11) { w11SetAlert('W11 核心脚本未加载，无法导出。'); return; }
    var receipt = state.w11.current;
    if (!receipt) { w11SetAlert('尚未载入回执，无法导出。'); return; }
    var text = null;
    var filename = '';
    var mime = 'application/json;charset=utf-8';
    var label = '';
    if (kind === 'receipt-json') {
      text = w11.w11SerializeReceiptJson(receipt);
      filename = 'w11-receipt.redacted.json';
      label = '回执 JSON';
      if (typeof text === 'string') {
        var back = w11.w11ParseReceiptText(text);
        if (!back.ok || back.receipt.receiptFingerprint !== receipt.receiptFingerprint) text = null;
      }
    } else if (kind === 'receipt-md') {
      text = w11.w11RenderReceiptMarkdown(receipt);
      filename = 'w11-receipt.redacted.md';
      mime = 'text/markdown;charset=utf-8';
      label = '回执 Markdown';
    } else if (kind === 'checklist-json') {
      if (!receipt.checklist) { w11SetAlert('当前回执未包含交付检查清单。'); return; }
      text = w11.w11SerializeChecklistJson(receipt.checklist);
      filename = 'w11-delivery-checklist.json';
      label = '交付清单 JSON';
      if (typeof text === 'string') {
        var checkedList = w11.w11ValidateChecklist(JSON.parse(text));
        if (!checkedList.ok) text = null;
      }
    } else if (kind === 'checklist-md') {
      if (!receipt.checklist) { w11SetAlert('当前回执未包含交付检查清单。'); return; }
      text = w11.w11RenderChecklistMarkdown(receipt.checklist);
      filename = 'w11-delivery-checklist.md';
      mime = 'text/markdown;charset=utf-8';
      label = '交付清单 Markdown';
    } else if (kind === 'compare-json') {
      if (!state.w11.comparison) { w11SetAlert('尚无可比的上次快照，无法导出历史对比。'); return; }
      text = w11.w11SerializeComparisonJson(state.w11.comparison);
      filename = 'w11-comparison.redacted.json';
      label = '历史对比 JSON';
      if (typeof text === 'string') {
        var parsedComp = w11.w11ParseComparisonText(text);
        if (!parsedComp.ok) text = null;
      }
    } else if (kind === 'compare-md') {
      if (!state.w11.comparison) { w11SetAlert('尚无可比的上次快照，无法导出历史对比。'); return; }
      text = w11.w11RenderComparisonMarkdown(state.w11.comparison);
      filename = 'w11-comparison.redacted.md';
      mime = 'text/markdown;charset=utf-8';
      label = '历史对比 Markdown';
    }
    if (typeof text !== 'string' || !text.length) {
      w11SetAlert('导出失败：' + label + ' 序列化或回读校验未通过（脱敏错误），未生成下载。');
      return;
    }
    triggerW08Download(filename, text, mime);
    w11SetAlert(null);
    w11SetStatus('已显式导出 ' + filename + '（' + label + '，' + w08TextBytes(text) + ' 字节；仅本地，无网络上传）。');
    showToast('已导出 ' + filename);
  }

  function bindW11Events() {
    if (!dom.w11Panel) return;
    if (dom.w11OpenTopBtn) dom.w11OpenTopBtn.addEventListener('click', function () {
      if (state.view === 'w11') closeW11View();
      else openW11View();
    });
    if (dom.w11OpenBtn) dom.w11OpenBtn.addEventListener('click', openW11View);
    if (dom.w11BackBtn) dom.w11BackBtn.addEventListener('click', closeW11View);
    if (dom.w11ImportBtn) dom.w11ImportBtn.addEventListener('click', function () { dom.w11FileInput.click(); });
    if (dom.w11FileInput) dom.w11FileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w11FileInput.files || []);
      dom.w11FileInput.value = '';
      handleW11FileSelection(files);
    });
    if (dom.w11SampleBtn) dom.w11SampleBtn.addEventListener('click', loadW11SyntheticSample);
    if (dom.w11ClearBtn) dom.w11ClearBtn.addEventListener('click', clearW11State);
    if (dom.w11AlertDismiss) dom.w11AlertDismiss.addEventListener('click', function () { w11SetAlert(null); });
    if (dom.w11StatusFilter) dom.w11StatusFilter.addEventListener('change', function () {
      state.w11.filter.status = dom.w11StatusFilter.value;
      renderW11Tasks();
    });
    if (dom.w11QueryInput) dom.w11QueryInput.addEventListener('input', function () {
      state.w11.filter.query = dom.w11QueryInput.value;
      renderW11Tasks();
    });
    if (dom.w11ResetFilters) dom.w11ResetFilters.addEventListener('click', function () {
      state.w11.filter = { status: 'all', query: '' };
      if (dom.w11StatusFilter) dom.w11StatusFilter.value = 'all';
      if (dom.w11QueryInput) dom.w11QueryInput.value = '';
      renderW11Tasks();
    });
    if (dom.w11TaskList) dom.w11TaskList.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-w11-action="select-task"]') : null;
      if (!target) return;
      var id = target.dataset.taskId || null;
      state.w11.selectedTaskId = state.w11.selectedTaskId === id ? null : id;
      renderW11Tasks();
      if (state.w11.selectedTaskId && dom.w11TaskDetail && !dom.w11TaskDetail.hidden) dom.w11TaskDetail.focus({ preventScroll: true });
    });
    if (dom.w11TaskDetail) dom.w11TaskDetail.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-w11-action="close-detail"]') : null;
      if (!target) return;
      state.w11.selectedTaskId = null;
      renderW11Tasks();
      if (dom.w11TaskList && dom.w11TaskList.firstChild) dom.w11TaskList.firstChild.focus({ preventScroll: true });
    });
    if (dom.w11Panel) dom.w11Panel.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && state.w11.selectedTaskId) {
        state.w11.selectedTaskId = null;
        renderW11Tasks();
      }
    });
    if (dom.w11ExportReceiptJsonBtn) dom.w11ExportReceiptJsonBtn.addEventListener('click', function () { w11Export('receipt-json'); });
    if (dom.w11ExportReceiptMdBtn) dom.w11ExportReceiptMdBtn.addEventListener('click', function () { w11Export('receipt-md'); });
    if (dom.w11ExportChecklistJsonBtn) dom.w11ExportChecklistJsonBtn.addEventListener('click', function () { w11Export('checklist-json'); });
    if (dom.w11ExportChecklistMdBtn) dom.w11ExportChecklistMdBtn.addEventListener('click', function () { w11Export('checklist-md'); });
    if (dom.w11ExportCompareJsonBtn) dom.w11ExportCompareJsonBtn.addEventListener('click', function () { w11Export('compare-json'); });
    if (dom.w11ExportCompareMdBtn) dom.w11ExportCompareMdBtn.addEventListener('click', function () { w11Export('compare-md'); });
  }

  function bindEvents() {
    dom.w08OpenTopBtn.addEventListener('click', function () {
      if (state.view === 'w08') closeW08View();
      else openW08View();
    });
    dom.w08OpenBtn.addEventListener('click', openW08View);
    dom.w08BackBtn.addEventListener('click', closeW08View);
    dom.w08ImportArchiveBtn.addEventListener('click', function () { dom.w08ArchiveFileInput.click(); });
    dom.w08ArchiveFileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w08ArchiveFileInput.files || []);
      dom.w08ArchiveFileInput.value = '';
      handleW08ArchiveSelection(files);
    });
    dom.w08ImportReceiptsBtn.addEventListener('click', function () { dom.w08ReceiptsFileInput.click(); });
    dom.w08ReceiptsFileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w08ReceiptsFileInput.files || []);
      dom.w08ReceiptsFileInput.value = '';
      handleW08ReceiptsSelection(files);
    });
    dom.w08SummaryImportBtn.addEventListener('click', function () { dom.w08SummaryFileInput.click(); });
    dom.w08SummaryFileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w08SummaryFileInput.files || []);
      dom.w08SummaryFileInput.value = '';
      handleW08SummarySelection(files);
    });
    dom.w08SummaryClearBtn.addEventListener('click', removeW08Summary);
    dom.w08SampleBtn.addEventListener('click', loadW08SyntheticSample);
    dom.w08ClearBtn.addEventListener('click', clearW08Archive);
    dom.w08AlertDismiss.addEventListener('click', function () { w08SetAlert(null); });
    dom.w08BaselineSelect.addEventListener('change', function () {
      state.w08.baselineKey = dom.w08BaselineSelect.value;
      state.w08.evidenceDetail = null;
      renderW08View();
    });
    dom.w08CutoffSelect.addEventListener('change', function () {
      state.w08.cutoffKey = dom.w08CutoffSelect.value;
      state.w08.evidenceDetail = null;
      renderW08View();
    });
    function syncW08FilterControls() {
      syncW08Controls();
    }
    dom.w08LineFilter.addEventListener('change', function () {
      state.w08.filter.line = dom.w08LineFilter.value;
      refreshW08FindingView();
    });
    dom.w08CategoryFilter.addEventListener('change', function () {
      state.w08.filter.category = dom.w08CategoryFilter.value;
      refreshW08FindingView();
    });
    dom.w08PriorityFilter.addEventListener('change', function () {
      state.w08.filter.priority = dom.w08PriorityFilter.value;
      refreshW08FindingView();
    });
    dom.w08QueryInput.addEventListener('input', function () {
      state.w08.filter.query = dom.w08QueryInput.value.trim().slice(0, 80);
      refreshW08FindingView();
    });
    dom.w08ResetFilters.addEventListener('click', function () {
      state.w08.filter = { line: 'all', category: 'all', priority: 'all', query: '' };
      syncW08FilterControls();
      refreshW08FindingView();
    });
    dom.w08TargetShaInput.addEventListener('input', function () {
      state.w08.targetInput = dom.w08TargetShaInput.value.trim().slice(0, 64);
      var result = w08ComputeReport();
      if (result && result.report) {
        renderW08Project(result.report);
        updateW08ExportButtons(result.archive, result.report);
        updateW08EntrySummary(result);
      } else {
        renderW08Project(null);
        updateW08ExportButtons(null, null);
        updateW08EntrySummary(null);
      }
    });
    dom.w08ExportArchiveBtn.addEventListener('click', w08ExportArchive);
    dom.w08ExportMdBtn.addEventListener('click', function () { w08ExportReport('md'); });
    dom.w08ExportJsonBtn.addEventListener('click', function () { w08ExportReport('json'); });
    dom.w08Panel.addEventListener('click', function (event) {
      var button = event.target && event.target.closest ? event.target.closest('button[data-action]') : null;
      if (!button) return;
      var action = button.dataset.action;
      if (action === 'w08-remove-round') w08RemoveRound(button.dataset.roundKey);
      else if (action === 'w08-open-round-w07') w08OpenRoundW07(button.dataset.roundKey);
      else if (action === 'w08-show-evidence') w08ShowEvidence(button.dataset.findingId);
      else if (action === 'w08-open-w07') w08OpenW07Evidence(button.dataset.findingId);
      else if (action === 'w08-open-w01') w08OpenW01Evidence(button.dataset.findingId);
      else if (action === 'w08-open-log') w08OpenLogEvidence(button.dataset.findingId);
      else if (action === 'w08-close-evidence') {
        state.w08.evidenceDetail = null;
        refreshW08FindingView();
      }
    });
    dom.w07OpenTopBtn.addEventListener('click', function () {
      if (state.view === 'w07') closeW07View();
      else openW07View();
    });
    dom.w07OpenBtn.addEventListener('click', openW07View);
    dom.w07BackBtn.addEventListener('click', closeW07View);
    dom.w07ImportBtn.addEventListener('click', function () {
      dom.w07FileInput.click();
    });
    dom.w07FileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.w07FileInput.files || []);
      dom.w07FileInput.value = '';
      handleW07FileSelection(files);
    });
    dom.w07SampleBtn.addEventListener('click', loadW07SyntheticSample);
    dom.w07ClearBtn.addEventListener('click', clearW07Archive);
    dom.w07AlertDismiss.addEventListener('click', function () { w07SetAlert(null); });
    dom.w07RunSelect.addEventListener('change', function () {
      state.w07.selectedRunId = dom.w07RunSelect.value;
      renderW07Coverage();
      renderW07Filtered();
      updateW07EntrySummary();
    });
    dom.w07LineFilter.addEventListener('change', function () {
      state.w07.filter.line = dom.w07LineFilter.value;
      renderW07Filtered();
    });
    dom.w07StatusFilter.addEventListener('change', function () {
      state.w07.filter.status = dom.w07StatusFilter.value;
      renderW07Filtered();
    });
    dom.w07QueryInput.addEventListener('input', function () {
      state.w07.filter.query = dom.w07QueryInput.value.trim().slice(0, 80);
      renderW07Filtered();
    });
    function resetW07Filter(focus) {
      state.w07.filter = { line: 'all', status: 'all', query: '' };
      syncW07Controls();
      renderW07Filtered();
      if (focus) dom.w07ResetFilters.focus({ preventScroll: true });
    }
    dom.w07ResetFilters.addEventListener('click', function () { resetW07Filter(true); });
    dom.w07FilterEmptyReset.addEventListener('click', function () { resetW07Filter(true); });
    dom.w07ObservationList.addEventListener('click', function (event) {
      var button = event.target && event.target.closest ? event.target.closest('button[data-action="w07-open-line"]') : null;
      if (!button) return;
      state.w07.filter.line = button.dataset.line;
      syncW07Controls();
      renderW07Filtered();
      openW07Workbench();
    });
    dom.w07TaskLogList.addEventListener('click', function (event) {
      var button = event.target && event.target.closest ? event.target.closest('button[data-action="w07-log-w02"]') : null;
      if (!button) return;
      openW07W02(button.dataset.logId);
    });
    dom.w07OpenWorkbenchBtn.addEventListener('click', openW07Workbench);
    dom.w07OpenW02Btn.addEventListener('click', function () { openW07W02(null); });
    dom.w07OpenW03Btn.addEventListener('click', openW07W03);
    dom.w07OpenW06Btn.addEventListener('click', openW07W06);
    dom.w07BaselineSelect.addEventListener('change', function () {
      var value = dom.w07BaselineSelect.value;
      var previousBaseline = state.w07.baselineId;
      state.w07.baselineId = value;
      if (state.w07.candidateId === value) state.w07.candidateId = previousBaseline;
      recomputeW07Comparison();
      syncW07Controls();
      renderW07Filtered();
      renderW07Compare();
    });
    dom.w07CandidateSelect.addEventListener('change', function () {
      var value = dom.w07CandidateSelect.value;
      var previousCandidate = state.w07.candidateId;
      state.w07.candidateId = value;
      if (state.w07.baselineId === value) state.w07.baselineId = previousCandidate;
      recomputeW07Comparison();
      syncW07Controls();
      renderW07Filtered();
      renderW07Compare();
    });
    dom.w07DownloadMdBtn.addEventListener('click', function () { triggerW07Download('md'); });
    dom.w07DownloadJsonBtn.addEventListener('click', function () { triggerW07Download('json'); });
    dom.debugOpenTopBtn.addEventListener('click', function () {
      if (state.view === 'debug') {
        setView('workbench');
      } else {
        openDebugView();
      }
    });
    dom.debugOpenBtn.addEventListener('click', openDebugView);
    dom.debugBackBtn.addEventListener('click', closeDebugView);
    dom.debugEventList.addEventListener('click', function (event) {
      var button = event.target && event.target.closest ? event.target.closest('.debug-event-btn') : null;
      if (!button) return;
      selectDebugEvent(button.dataset.eventAlias);
    });
    function readDebugFiltersFromControls() {
      state.debug.filters = {
        category: dom.debugCategory.value,
        line: dom.debugLine.value,
        taskId: dom.debugTask.value || null
      };
      state.debug.selectedEventAlias = null;
      renderDebugFilteredView();
    }
    dom.debugCategory.addEventListener('change', readDebugFiltersFromControls);
    dom.debugLine.addEventListener('change', readDebugFiltersFromControls);
    dom.debugTask.addEventListener('change', readDebugFiltersFromControls);
    dom.debugResetFilters.addEventListener('click', function () { resetDebugFilters(true); });
    dom.debugEmptyResetBtn.addEventListener('click', function () { resetDebugFilters('empty'); });
    dom.debugLinkW02Btn.addEventListener('click', openDebugW02Link);
    dom.debugReportScope.addEventListener('change', function () {
      state.debug.reportScope = dom.debugReportScope.value === 'comparison' ? 'comparison' : 'single';
      renderDebugReport();
    });
    dom.debugDownloadMdBtn.addEventListener('click', function () { triggerDebugDownload('md'); });
    dom.debugDownloadJsonBtn.addEventListener('click', function () { triggerDebugDownload('json'); });
    dom.importBtn.addEventListener('click', function () {
      dom.fileInput.click();
    });
    dom.fileInput.addEventListener('change', function () {
      var file = dom.fileInput.files && dom.fileInput.files[0];
      dom.fileInput.value = '';
      if (file) handleFileSelection(file);
    });
    dom.restoreSampleBtn.addEventListener('click', restoreSample);
    dom.alertDismiss.addEventListener('click', function () {
      hideAlert();
      dom.importBtn.focus();
    });

    dom.lineTabs.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('button[data-line]') : null;
      if (!target || !dom.lineTabs.contains(target)) return;
      state.filters = Object.assign({}, state.filters, { line: target.dataset.line });
      updateLineButtons();
      applyFiltersFromState();
    });

    dom.statusFilter.addEventListener('change', function () {
      state.filters = Object.assign({}, state.filters, { status: dom.statusFilter.value });
      applyFiltersFromState();
    });

    dom.searchInput.addEventListener('input', function () {
      state.filters = Object.assign({}, state.filters, { query: dom.searchInput.value });
      applyFiltersFromState();
    });

    dom.resetFilters.addEventListener('click', resetFilters);

    dom.taskList.addEventListener('click', function (event) {
      var button = event.target && event.target.closest ? event.target.closest('.task-item') : null;
      if (!button || !dom.taskList.contains(button)) return;
      selectTask(button.dataset.taskId);
    });

    scopeButtons.forEach(function (button) {
      button.addEventListener('click', function () {
        var scope = button.dataset.logScope;
        if (state.logScope === scope) return;
        state.logScope = scope;
        state.focusedLogId = null;
        renderLogs();
        renderDetail();
      });
    });

    dom.clearLocateBtn.addEventListener('click', clearLocate);

    dom.diagnosisWindow.addEventListener('change', function () {
      state.diagnosis = Object.assign({}, state.diagnosis, {
        windowMinutes: core.normalizeDiagnosisWindow(Number(dom.diagnosisWindow.value))
      });
      renderDiagnosis();
    });

    diagScopeButtons.forEach(function (button) {
      button.addEventListener('click', function () {
        state.diagnosis = Object.assign({}, state.diagnosis, { logScope: button.dataset.diagScope });
        updateDiagScopeButtons();
        renderDiagnosis();
      });
    });

    dom.diagnosisLevel.addEventListener('change', function () {
      state.diagnosis = Object.assign({}, state.diagnosis, { logLevel: dom.diagnosisLevel.value });
      renderDiagnosis();
    });

    dom.diagnosisQuery.addEventListener('input', function () {
      state.diagnosis = Object.assign({}, state.diagnosis, { query: dom.diagnosisQuery.value });
      renderDiagnosis();
    });

    dom.diagnosisClearBtn.addEventListener('click', clearDiagnosisConditions);
    dom.diagnosisFullBtn.addEventListener('click', function () {
      restoreFullTimeDiagnosis(false);
    });
    dom.diagnosisCloseBtn.addEventListener('click', closeDiagnosis);

    dom.diagnosisSampleSelect.addEventListener('change', function () {
      if (dom.diagnosisSampleSelect.value === '') return;
      var index = Number(dom.diagnosisSampleSelect.value);
      if (Number.isInteger(index)) setDiagnosisAnchorFromSample(index, 'sample-select', true);
    });

    function activateChartPoint(event) {
      var target = event.target && event.target.closest ? event.target.closest('.chart-point') : null;
      if (!target || !dom.resourceCharts.contains(target)) return false;
      var index = Number(target.getAttribute('data-sample-index'));
      if (!Number.isInteger(index)) return false;
      setDiagnosisAnchorFromSample(index, 'chart', true);
      return true;
    }
    dom.resourceCharts.addEventListener('click', function (event) {
      activateChartPoint(event);
    });
    dom.resourceCharts.addEventListener('keydown', function (event) {
      if (event.key !== 'Enter' && event.key !== ' ') return;
      if (activateChartPoint(event)) event.preventDefault();
    });

    dom.compareOpenBtn.addEventListener('click', function () {
      if (state.view === 'compare') {
        setView('workbench');
      } else {
        setView('compare');
        refreshCompareView();
      }
    });
    dom.compareBackBtn.addEventListener('click', function () {
      setView('workbench');
      dom.compareOpenBtn.focus({ preventScroll: true });
    });
    dom.compareBannerRestoreBtn.addEventListener('click', function () {
      if (restoreBuiltInCompareGroup({ silent: false, openView: true })) {
        dom.compareOpenBtn.focus({ preventScroll: true });
      }
    });
    dom.compareImportBtn.addEventListener('click', function () {
      dom.compareFileInput.click();
    });
    dom.compareFileInput.addEventListener('change', function () {
      var files = Array.prototype.slice.call(dom.compareFileInput.files || []);
      dom.compareFileInput.value = '';
      if (files.length) handleCompareFileSelection(files);
    });
    dom.compareRestoreBtn.addEventListener('click', function () {
      restoreBuiltInCompareGroup({ silent: false });
    });
    dom.compareClearBtn.addEventListener('click', clearCompareGroup);
    dom.compareNoticeDismiss.addEventListener('click', function () {
      state.compare.notice = null;
      renderCompareNotice();
      dom.compareImportBtn.focus({ preventScroll: true });
    });
    dom.compareBaseline.addEventListener('change', function () {
      var value = dom.compareBaseline.value;
      if (!findCompareRun(value)) return;
      state.compare.baselineId = value;
      refreshCompareView();
    });
    dom.compareCandidate.addEventListener('change', function () {
      var value = dom.compareCandidate.value;
      if (!findCompareRun(value)) return;
      state.compare.candidateId = value;
      refreshCompareView();
    });
    dom.compareSwapBtn.addEventListener('click', swapCompareRuns);
    compareRuleInputs.forEach(function (item) {
      item.el.addEventListener('change', readCompareRulesFromInputs);
    });
    dom.compareRulesResetBtn.addEventListener('click', resetCompareRules);
    dom.compareCategory.addEventListener('change', function () {
      state.compare.filters = Object.assign({}, state.compare.filters, { category: dom.compareCategory.value });
      updateCompareFilterResults();
    });
    dom.compareLine.addEventListener('change', function () {
      state.compare.filters = Object.assign({}, state.compare.filters, { line: dom.compareLine.value });
      updateCompareFilterResults();
    });
    dom.compareQuery.addEventListener('input', function () {
      state.compare.filters = Object.assign({}, state.compare.filters, { query: dom.compareQuery.value });
      updateCompareFilterResults();
    });
    dom.compareResetFilters.addEventListener('click', function () {
      resetCompareFilters(false);
    });

    document.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-action]') : null;
      if (!target) return;
      var action = target.dataset.action;
      var wasInDiagnosis = dom.diagnosisPanel.contains(target);
      if (action === 'compare-view-run') {
        openRunFromCompare(target.dataset.runId, target.dataset.taskId, target.dataset.testId);
        return;
      }
      if (action === 'compare-peak') {
        openRunPeakDiagnosis(target.dataset.runId, target.dataset.metric);
        return;
      }
      if (action === 'compare-reset-filters') {
        resetCompareFilters(true);
        return;
      }
      if (action === 'locate-log') {
        locateLog(target.dataset.taskId, target.dataset.failureId);
      } else if (action === 'clear-filters') {
        resetFilters();
        focusFirstTaskOrDefault();
      } else if (action === 'restore-sample') {
        restoreSample();
        dom.restoreSampleBtn.focus();
      } else if (action === 'diagnose-peak') {
        var peak = state.data ? core.findResourcePeak(state.data.resources.samples, target.dataset.metric) : null;
        if (peak) setDiagnosisAnchorFromSample(peak.index, target.dataset.metric === 'memory' ? 'peak-memory' : 'peak-cpu', true);
      } else if (action === 'diagnose-full') {
        restoreFullTimeDiagnosis(true);
      } else if (action === 'diagnose-sample') {
        var sampleIndex = Number(target.dataset.sampleIndex);
        if (Number.isInteger(sampleIndex)) {
          setDiagnosisAnchorFromSample(sampleIndex, wasInDiagnosis ? 'sample-window' : 'sample-table', true);
        }
      } else if (action === 'diagnose-log') {
        setDiagnosisAnchorFromLog(target.dataset.logId, true);
      } else if (action === 'diagnose-failure') {
        diagnoseFailure(target.dataset.taskId, target.dataset.failureId);
      }
      if (wasInDiagnosis && target.dataset.action === 'diagnose-sample' && !target.isConnected) {
        dom.diagnosisPanel.focus({ preventScroll: true });
      } else if (wasInDiagnosis && target.dataset.action === 'diagnose-log' && !target.isConnected) {
        dom.diagnosisPanel.focus({ preventScroll: true });
      } else if (!wasInDiagnosis && (action === 'diagnose-log' || action === 'diagnose-failure') && state.diagnosis.active) {
        dom.diagnosisPanel.focus({ preventScroll: true });
      }
    });
  }

  function init() {
    cacheDom();
    if (!core) {
      showAlert('核心脚本未加载 · 无法展示工作台', [{ path: 'core', message: 'assets/workbench-core.js 未加载。' }], 1);
      return;
    }
    bindEvents();
    bindW09Events();
    bindW10Events();
    bindW11Events();
    if (!window.W01_SAMPLE_DATA) {
      showAlert('内置样例不可用 · 当前无数据', [{ path: 'sample', message: 'data/sample.js 未加载。' }], 1);
      document.documentElement.dataset.appReady = 'true';
      return;
    }
    var initial = core.validateDataset(window.W01_SAMPLE_DATA);
    if (!initial.ok) {
      showAlert('内置样例校验失败 · 当前无数据', initial.errors, initial.errorCount);
      document.documentElement.dataset.appReady = 'true';
      return;
    }
    adoptDataset(initial.dataset, { viewer: { kind: 'embedded', label: '内置合成样例' } });
    syncCompareControls();
    var restoredCompare = restoreBuiltInCompareGroup({ silent: true });
    if (!restoredCompare) {
      syncCompareControls();
      refreshCompareView();
    }
    setView('workbench');
    updateW07EntrySummary();
    updateW08EntrySummary(null);
    renderW09View();
    renderW10View();
    renderW11View();
    var w12OfflineEntry = document.getElementById('w12OfflineLink');
    if (w12OfflineEntry) {
      w12OfflineEntry.addEventListener('click', function () {
        // 仅用户点击时跳转到同目录本地 W12 离线页面（相对 file:// 路径，不联网）
        window.location = w12OfflineEntry.dataset.w12OfflineEntry || 'w12.html';
      });
    }
    document.documentElement.dataset.appReady = 'true';
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
