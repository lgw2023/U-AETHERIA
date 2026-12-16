(function () {
  'use strict';

  var core = window.WorkbenchCore;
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

  var state = {
    data: null,
    filters: core ? core.defaultFilters() : { line: 'all', status: 'all', query: '' },
    selectedTaskId: null,
    focusedLogId: null,
    logScope: 'task',
    importSeq: 0
  };

  var dom = {};
  var lineButtons = [];
  var lineCountSpans = {};
  var scopeButtons = [];
  var taskNodeById = new Map();
  var logNodeById = new Map();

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

  function cacheDom() {
    var ids = [
      'sourcePill', 'sourceText', 'importBtn', 'fileInput', 'restoreSampleBtn',
      'datasetMeta', 'alertBanner', 'alertTitle', 'alertList', 'alertDismiss',
      'kpiTotal', 'kpiTotalNote', 'kpiFail', 'kpiFailNote', 'kpiFlow', 'kpiFlowNote',
      'kpiPass', 'kpiPassNote', 'resourceWindow', 'resourceCharts', 'resourceTableWrap',
      'filterSummary', 'lineTabs', 'statusFilter', 'searchInput', 'resetFilters',
      'taskCount', 'taskList', 'detailIdBadge', 'taskDetail', 'clearLocateBtn',
      'scopeTaskCount', 'scopeAllCount', 'logMeta', 'locatorBanner', 'locatorText',
      'logList', 'datasetNote', 'footerMeta', 'toastRegion'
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
    dom.datasetMeta.textContent = '快照 ' + core.formatDateTime(meta.generatedAt, meta.timezone) + ' · 数据格式 v' + state.data.schemaVersion;
    dom.datasetNote.textContent = meta.title + '：' + meta.note;
    dom.footerMeta.textContent = 'W01 本地只读工作台 · 格式 v' + state.data.schemaVersion + ' · 无远端依赖';
  }

  function renderLineCounts() {
    var stats = core.summarizeDataset(state.data);
    if (lineCountSpans.all) lineCountSpans.all.textContent = String(stats.tasksTotal);
    core.LINES.forEach(function (line) {
      if (lineCountSpans[line]) lineCountSpans[line].textContent = String(stats.tasksByLine[line] || 0);
    });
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
    dom.kpiTotalNote.textContent = 'A ' + stats.tasksByLine.A + ' · R ' + stats.tasksByLine.R + ' · H ' + stats.tasksByLine.H + ' · iOS ' + stats.tasksByLine.iOS;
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

  function buildLineChart(samples, field, metric, title, timeZone, scale) {
    var width = 440;
    var height = 180;
    var left = 78;
    var right = 14;
    var top = 14;
    var bottom = 28;
    var plotWidth = width - left - right;
    var plotHeight = height - top - bottom;
    var baseline = top + plotHeight;
    var values = samples.map(function (sample) {
      return sample[field];
    });
    var n = samples.length;
    var points = samples.map(function (sample, index) {
      var x = n === 1 ? left + plotWidth / 2 : left + (index / (n - 1)) * plotWidth;
      var y = top + (1 - (values[index] - scale.min) / (scale.max - scale.min)) * plotHeight;
      return { x: x, y: y };
    });

    var root = svgEl('svg', {
      'class': 'chart-svg',
      'viewBox': '0 0 ' + width + ' ' + height,
      'preserveAspectRatio': 'xMidYMid meet',
      'role': 'img',
      'data-testid': 'chart-' + metric + '-svg'
    });
    var latestText = formatMetric(metric, values[n - 1]);
    var minText = formatMetric(metric, Math.min.apply(null, values));
    var maxText = formatMetric(metric, Math.max.apply(null, values));
    root.setAttribute('aria-label', title + '趋势，共 ' + n + ' 个采样点，最新 ' + latestText + '，最低 ' + minText + '，最高 ' + maxText + '。');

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

    if (n <= 24) {
      points.forEach(function (point, index) {
        var isLast = index === n - 1;
        var dot = svgEl('circle', {
          'class': isLast ? 'chart-dot-last' : 'chart-dot',
          'cx': point.x.toFixed(1),
          'cy': point.y.toFixed(1),
          'r': isLast ? 4 : 2.4
        });
        dot.append(svgEl('title', {}, core.formatDateTime(samples[index].at, timeZone) + ' · ' + formatMetric(metric, values[index])));
        root.append(dot);
      });
    } else {
      var last = points[n - 1];
      root.append(svgEl('circle', {
        'class': 'chart-dot-last',
        'cx': last.x.toFixed(1),
        'cy': last.y.toFixed(1),
        'r': 4
      }));
    }

    var labelIndices;
    if (n === 1) labelIndices = [0];
    else if (n === 2) labelIndices = [0, 1];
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
      }, core.formatTimeShort(samples[index].at, timeZone)));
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
    var details = h('details', 'resource-table');
    details.setAttribute('data-testid', 'resource-table');
    details.append(h('summary', '', '查看采样数据表（' + samples.length + ' 点）'));
    var scroll = h('div', 'table-scroll');
    var table = h('table');
    var caption = h('caption', 'visually-hidden', '资源采样数据表');
    table.append(caption);
    var thead = h('thead');
    var headRow = h('tr');
    var headers = ['时间', 'CPU 使用率（%）', '内存占用（MB）'];
    headers.forEach(function (label) {
      var th = h('th', '', label);
      th.setAttribute('scope', 'col');
      headRow.append(th);
    });
    thead.append(headRow);
    table.append(thead);
    var tbody = h('tbody');
    samples.forEach(function (sample) {
      var row = h('tr');
      row.append(
        h('td', '', core.formatDateTime(sample.at, timeZone)),
        h('td', '', formatMetric('cpu', sample.cpuPct)),
        h('td', '', formatMetric('memory', sample.memoryMB))
      );
      tbody.append(row);
    });
    table.append(tbody);
    scroll.append(table);
    details.append(scroll);
    return details;
  }

  function renderResource() {
    var meta = state.data.meta;
    var samples = state.data.resources.samples;
    var summary = core.summarizeResources(samples);
    dom.resourceCharts.replaceChildren();
    dom.resourceTableWrap.replaceChildren();
    if (!summary) {
      dom.resourceWindow.textContent = '暂无采样';
      dom.resourceCharts.append(emptyInline('暂无资源采样数据'));
      return;
    }

    var minutes = Math.round((Date.parse(summary.endAt) - Date.parse(summary.startAt)) / 60000);
    if (summary.count === 1) {
      dom.resourceWindow.textContent = '单个采样点 · ' + core.formatDateTime(summary.startAt, meta.timezone);
    } else {
      dom.resourceWindow.textContent = '最近 ' + minutes + ' 分钟 · ' + summary.count + ' 个采样点';
    }

    dom.resourceCharts.append(
      buildChartCard(samples, 'cpuPct', 'cpu', 'CPU 使用率', null, meta.timezone, summary.cpu),
      buildChartCard(samples, 'memoryMB', 'memory', '内存占用', null, meta.timezone, summary.memory)
    );
    dom.resourceTableWrap.append(buildResourceTable(samples, meta.timezone));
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
      var updated = h('span', '', '更新 ' + core.formatDateTime(task.updatedAt, tz).slice(5));
      updated.title = '更新时间 ' + core.formatDateTime(task.updatedAt, tz);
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
    var button = h('button', 'btn-locate', '定位到日志');
    button.type = 'button';
    button.dataset.action = 'locate-log';
    button.dataset.taskId = task.id;
    button.dataset.failureId = failure.id;
    button.dataset.logId = failure.logId;
    button.setAttribute('aria-label', '定位到日志 ' + failure.logId + '，失败测试 ' + test.id);
    card.append(button);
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
      h('span', '', '更新 ' + core.formatDateTime(task.updatedAt, tz)),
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
    var logs = state.logScope === 'all' ? allLogs : taskLogs;

    dom.scopeTaskCount.textContent = String(taskLogs.length);
    dom.scopeAllCount.textContent = String(allLogs.length);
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
      if (state.data.tasks.length > 0 && !state.selectedTaskId) {
        emptyTitle = '当前筛选下暂无日志';
        emptyCopy = '没有可见任务，因此没有可展示的日志。请调整筛选条件。';
      } else if (state.data.tasks.length > 0 && state.logScope === 'task') {
        emptyTitle = '该任务暂无日志';
        emptyCopy = '当前任务没有日志记录，切换到“筛选范围”可查看其他可见任务的日志。';
      } else if (state.data.tasks.length > 0 && state.logScope === 'all') {
        emptyTitle = '筛选范围内暂无日志';
        emptyCopy = '当前可见任务没有日志记录，请调整筛选条件。';
      }
      dom.logMeta.textContent = state.logScope === 'all' ? '筛选范围 · 0 条' : '当前任务 · 0 条';
      var emptyItem = h('li', 'list-empty-item');
      emptyItem.append(buildEmptyState(emptyTitle, emptyCopy, null));
      dom.logList.append(emptyItem);
      return;
    }

    dom.logMeta.textContent = state.logScope === 'all'
      ? '筛选范围 · ' + logs.length + ' 条 · 时间正序'
      : '当前任务 ' + state.selectedTaskId + ' · ' + logs.length + ' 条 · 时间正序';

    var fragment = document.createDocumentFragment();
    logs.forEach(function (log) {
      var entry = h('li', 'log-entry');
      entry.dataset.logId = log.id;
      entry.dataset.level = log.level;
      entry.dataset.taskId = log.taskId;
      var focused = state.focusedLogId === log.id;
      if (focused) {
        entry.classList.add('is-focused');
        entry.tabIndex = -1;
      }
      var head = h('div', 'log-head');
      head.append(h('span', 'log-level level-' + log.level, LOG_LEVEL_LABELS[log.level] || log.level));
      var time = h('time', 'log-time', core.formatTimeShort(log.at, tz));
      time.dateTime = log.at;
      head.append(time);
      head.append(h('span', 'log-task', log.taskId + (log.testId ? ' · ' + log.testId : '')));
      if (focused) head.append(h('span', 'log-focused-badge', '已定位'));
      entry.append(head);
      entry.append(h('p', 'log-message', log.message));
      if (log.location) {
        var location = h('div', 'log-location');
        location.append(h('span', 'log-location-label', '位置'), h('span', 'log-location-value', log.location));
        entry.append(location);
      }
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

  function resetFilters() {
    state.filters = core.defaultFilters();
    dom.statusFilter.value = 'all';
    dom.searchInput.value = '';
    updateLineButtons();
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
    state.selectedTaskId = located.task.id;
    state.logScope = 'task';
    state.focusedLogId = located.log.id;
    renderLogs();
    renderDetail();
    var node = logNodeById.get(located.log.id);
    if (node) {
      node.scrollIntoView({ block: 'center', inline: 'nearest' });
      node.focus({ preventScroll: true });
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

  function adoptDataset(dataset) {
    state.data = dataset;
    state.filters = core.defaultFilters();
    state.selectedTaskId = dataset.tasks.length ? dataset.tasks[0].id : null;
    state.focusedLogId = null;
    state.logScope = 'task';
    setFilterControls();
    renderLineCounts();
    setSourceMeta();
    renderOverview();
    renderResource();
    renderResults();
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
    adoptDataset(result.dataset);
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
      adoptDataset(result.dataset);
      hideAlert();
      showToast('已载入 ' + file.name + '（仅内存校验，不保存）');
    }).catch(function () {
      if (seq !== state.importSeq) return;
      showAlert('导入失败 · 当前数据保持不变', [{ path: 'file', message: '无法读取本地文件，请重试或检查文件权限。' }], 1);
    });
  }

  function bindEvents() {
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

    document.addEventListener('click', function (event) {
      var target = event.target && event.target.closest ? event.target.closest('[data-action]') : null;
      if (!target) return;
      var action = target.dataset.action;
      if (action === 'locate-log') {
        locateLog(target.dataset.taskId, target.dataset.failureId);
      } else if (action === 'clear-filters') {
        resetFilters();
        focusFirstTaskOrDefault();
      } else if (action === 'restore-sample') {
        restoreSample();
        dom.restoreSampleBtn.focus();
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
    adoptDataset(initial.dataset);
    document.documentElement.dataset.appReady = 'true';
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
