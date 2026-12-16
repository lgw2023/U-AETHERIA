/*
 * W05 实时监控本地页（file:// + 严格 CSP）：
 * 不联网、不持久化、不执行字符串/HTML；仅接受驱动经受控函数推送并通过白名单校验的帧。
 * 图表/列表/表格均设有界，所有显示均来自真实受控帧中的实际样本与异常区间。
 */
(function () {
  'use strict';

  var SVG_NS = 'http://www.w3.org/2000/svg';
  var MAX_DISPLAY_SAMPLES = 180;
  var MAX_DISPLAY_ANOMALIES = 20;
  var MAX_RECENT_SAMPLES = 8;
  var MAX_FRAME_SAMPLES = 240;
  var MAX_FRAME_ANOMALIES = 60;
  var STATUS_LABELS = {
    waiting: '等待本机监控会话',
    running: '实时采样中',
    paused: '已暂停采样',
    stopped: '已停止（保留真实结果）',
    'limit-reached': '时限自动结束',
    completed: '已完成',
    'window-closed': '窗口关闭（已清理）',
    interrupted: '信号中断（已清理）',
    failed: '采集失败（已清理）'
  };
  var STATUS_SUBS = {
    waiting: '未开始实时采样',
    running: '真实目标持续采样中',
    paused: '采样已暂停 · 不补点 · 间断不并入异常',
    stopped: '人工停止 · 已保留实际样本',
    'limit-reached': '达到设定时限自动结束',
    completed: '监控会话正常结束',
    'window-closed': '窗口关闭触发清理 · 结果不完整',
    interrupted: '信号中断触发清理 · 结果不完整',
    failed: '采集失败触发清理 · 结果不完整'
  };
  var ENDED_STATUSES = {
    stopped: true,
    'limit-reached': true,
    completed: true,
    'window-closed': true,
    interrupted: true,
    failed: true
  };
  var ALLOWED_STATUSES = {
    waiting: true,
    running: true,
    paused: true,
    stopped: true,
    'limit-reached': true,
    completed: true,
    'window-closed': true,
    interrupted: true,
    failed: true
  };

  var state = {
    frame: null,
    pending: false,
    diagnostics: { acceptedFrames: 0, rejectedFrames: 0, cspViolations: 0 }
  };
  var elements = {};

  function byId(id) {
    if (!elements[id]) elements[id] = document.getElementById(id);
    return elements[id];
  }

  function setText(id, value) {
    var node = byId(id);
    if (node) node.textContent = String(value);
  }

  function isPlainObject(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
  }

  function isFiniteNumber(value) {
    return typeof value === 'number' && Number.isFinite(value);
  }

  function isFiniteInRange(value, min, max) {
    return isFiniteNumber(value) && value >= min && value <= max;
  }

  function isIntegerInRange(value, min, max) {
    return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max;
  }

  function isValidIso(value) {
    return typeof value === 'string' && value.length <= 40 && Number.isFinite(Date.parse(value));
  }

  function hasOnlyKeys(object, allowed) {
    var keys = Object.keys(object);
    for (var i = 0; i < keys.length; i += 1) {
      if (!Object.prototype.hasOwnProperty.call(allowed, keys[i])) return false;
    }
    return true;
  }

  function validateThresholds(raw) {
    if (!isPlainObject(raw)) return null;
    if (!hasOnlyKeys(raw, { cpuPct: true, memoryMB: true })) return null;
    if (!isFiniteInRange(raw.cpuPct, 0, 100)) return null;
    if (!isFiniteInRange(raw.memoryMB, 0, 65536)) return null;
    return { cpuPct: raw.cpuPct, memoryMB: raw.memoryMB };
  }

  function validateSample(raw) {
    if (!isPlainObject(raw)) return null;
    if (!hasOnlyKeys(raw, { seq: true, segment: true, at: true, cpuPct: true, memoryMB: true })) return null;
    if (!isIntegerInRange(raw.seq, 0, 10000000)) return null;
    if (!isIntegerInRange(raw.segment, 0, 1000000)) return null;
    if (!isValidIso(raw.at)) return null;
    if (!isFiniteInRange(raw.cpuPct, 0, 100)) return null;
    if (!isFiniteInRange(raw.memoryMB, 0, 65536)) return null;
    return { seq: raw.seq, segment: raw.segment, at: raw.at, cpuPct: raw.cpuPct, memoryMB: raw.memoryMB };
  }

  function validatePeak(raw, maxValue) {
    if (!isPlainObject(raw)) return null;
    if (!hasOnlyKeys(raw, { at: true, value: true, seq: true })) return null;
    if (!isValidIso(raw.at)) return null;
    if (!isFiniteInRange(raw.value, 0, maxValue)) return null;
    if (!isIntegerInRange(raw.seq, 0, 10000000)) return null;
    return { at: raw.at, value: raw.value, seq: raw.seq };
  }

  function validateAnomaly(raw) {
    if (!isPlainObject(raw)) return null;
    if (!hasOnlyKeys(raw, {
      id: true, startAt: true, endAt: true, startSeq: true, endSeq: true, sampleCount: true,
      thresholds: true, cpuPeak: true, memoryPeak: true, cpuBreached: true, memoryBreached: true, ongoing: true
    })) return null;
    if (typeof raw.id !== 'string' || !/^A-\d{1,6}$/.test(raw.id)) return null;
    if (!isValidIso(raw.startAt) || !isValidIso(raw.endAt)) return null;
    if (Date.parse(raw.endAt) < Date.parse(raw.startAt)) return null;
    if (!isIntegerInRange(raw.startSeq, 0, 10000000) || !isIntegerInRange(raw.endSeq, 0, 10000000)) return null;
    if (raw.endSeq < raw.startSeq) return null;
    if (!isIntegerInRange(raw.sampleCount, 1, 10000000)) return null;
    var thresholds = validateThresholds(raw.thresholds);
    if (!thresholds) return null;
    var cpuPeak = validatePeak(raw.cpuPeak, 100);
    var memoryPeak = validatePeak(raw.memoryPeak, 65536);
    if (!cpuPeak || !memoryPeak) return null;
    if (typeof raw.cpuBreached !== 'boolean' || typeof raw.memoryBreached !== 'boolean') return null;
    if (typeof raw.ongoing !== 'boolean') return null;
    return {
      id: raw.id,
      startAt: raw.startAt,
      endAt: raw.endAt,
      startSeq: raw.startSeq,
      endSeq: raw.endSeq,
      sampleCount: raw.sampleCount,
      thresholds: thresholds,
      cpuPeak: cpuPeak,
      memoryPeak: memoryPeak,
      cpuBreached: raw.cpuBreached,
      memoryBreached: raw.memoryBreached,
      ongoing: raw.ongoing
    };
  }

  function validateMetrics(raw) {
    if (raw === null || raw === undefined) return null;
    if (!isPlainObject(raw)) return null;
    if (!hasOnlyKeys(raw, {
      cpuAvg: true, cpuPeak: true, cpuPeakAt: true, memoryPeak: true, memoryPeakAt: true
    })) return null;
    if (!isFiniteInRange(raw.cpuAvg, 0, 100)) return null;
    if (!isFiniteInRange(raw.cpuPeak, 0, 100)) return null;
    if (!isValidIso(raw.cpuPeakAt)) return null;
    if (!isFiniteInRange(raw.memoryPeak, 0, 65536)) return null;
    if (!isValidIso(raw.memoryPeakAt)) return null;
    return {
      cpuAvg: raw.cpuAvg,
      cpuPeak: raw.cpuPeak,
      cpuPeakAt: raw.cpuPeakAt,
      memoryPeak: raw.memoryPeak,
      memoryPeakAt: raw.memoryPeakAt
    };
  }

  function validateFrame(raw) {
    if (!isPlainObject(raw)) return null;
    if (!hasOnlyKeys(raw, {
      kind: true, version: true, source: true, mode: true, target: true, locked: true,
      status: true, complete: true, durationSatisfied: true, startedAt: true, endedAt: true,
      elapsedMs: true, remainingMs: true, requestedDurationMs: true, intervalMs: true,
      logicalCpus: true, thresholds: true, sampleCount: true, anomalyCount: true,
      pauseCount: true, segmentCount: true, lastSampleAt: true, samples: true,
      anomalies: true, metrics: true
    })) return null;
    if (raw.kind !== 'w05-frame' || raw.version !== 1) return null;
    if (raw.source !== 'w05-monitor' || raw.mode !== 'real-local' || raw.target !== 'W-MONITOR') return null;
    if (typeof raw.locked !== 'boolean' || typeof raw.complete !== 'boolean' || typeof raw.durationSatisfied !== 'boolean') return null;
    if (typeof raw.status !== 'string' || ALLOWED_STATUSES[raw.status] !== true) return null;
    if (!isValidIso(raw.startedAt)) return null;
    if (raw.endedAt !== null && !isValidIso(raw.endedAt)) return null;
    if (!isFiniteInRange(raw.elapsedMs, 0, 1000000000)) return null;
    if (raw.remainingMs !== null && !isFiniteInRange(raw.remainingMs, 0, 1000000000)) return null;
    if (!isFiniteInRange(raw.requestedDurationMs, 0, 1000000000)) return null;
    if (!isFiniteInRange(raw.intervalMs, 100, 60000)) return null;
    if (!isIntegerInRange(raw.logicalCpus, 1, 1024)) return null;
    if (!isIntegerInRange(raw.sampleCount, 0, 10000000)) return null;
    if (!isIntegerInRange(raw.anomalyCount, 0, 10000000)) return null;
    if (!isIntegerInRange(raw.pauseCount, 0, 10000000)) return null;
    if (!isIntegerInRange(raw.segmentCount, 0, 10000000)) return null;
    if (raw.lastSampleAt !== null && !isValidIso(raw.lastSampleAt)) return null;
    var thresholds = validateThresholds(raw.thresholds);
    if (!thresholds) return null;
    var metrics = validateMetrics(raw.metrics);
    if (raw.metrics !== null && raw.metrics !== undefined && !metrics) return null;
    if (!Array.isArray(raw.samples) || raw.samples.length > MAX_FRAME_SAMPLES) return null;
    if (!Array.isArray(raw.anomalies) || raw.anomalies.length > MAX_FRAME_ANOMALIES) return null;
    var samples = [];
    var i;
    for (i = 0; i < raw.samples.length; i += 1) {
      var sample = validateSample(raw.samples[i]);
      if (!sample) return null;
      if (i > 0) {
        var previous = samples[i - 1];
        if (Date.parse(sample.at) <= Date.parse(previous.at)) return null;
        if (sample.seq <= previous.seq) return null;
        if (sample.segment < previous.segment) return null;
      }
      samples.push(sample);
    }
    var anomalies = [];
    var seenIds = {};
    for (i = 0; i < raw.anomalies.length; i += 1) {
      var anomaly = validateAnomaly(raw.anomalies[i]);
      if (!anomaly || seenIds[anomaly.id]) return null;
      seenIds[anomaly.id] = true;
      anomalies.push(anomaly);
    }
    return {
      kind: 'w05-frame',
      version: 1,
      source: 'w05-monitor',
      mode: 'real-local',
      target: 'W-MONITOR',
      locked: raw.locked,
      status: raw.status,
      complete: raw.complete,
      durationSatisfied: raw.durationSatisfied,
      startedAt: raw.startedAt,
      endedAt: raw.endedAt,
      elapsedMs: raw.elapsedMs,
      remainingMs: raw.remainingMs,
      requestedDurationMs: raw.requestedDurationMs,
      intervalMs: raw.intervalMs,
      logicalCpus: raw.logicalCpus,
      thresholds: thresholds,
      sampleCount: raw.sampleCount,
      anomalyCount: raw.anomalyCount,
      pauseCount: raw.pauseCount,
      segmentCount: raw.segmentCount,
      lastSampleAt: raw.lastSampleAt,
      samples: samples,
      anomalies: anomalies,
      metrics: metrics
    };
  }

  function pad(value, width) {
    var text = String(value);
    while (text.length < width) text = '0' + text;
    return text;
  }

  function formatTime(iso) {
    if (!isValidIso(iso)) return '—';
    var date = new Date(iso);
    return pad(date.getUTCHours(), 2) + ':' + pad(date.getUTCMinutes(), 2) + ':' +
      pad(date.getUTCSeconds(), 2) + '.' + pad(date.getUTCMilliseconds(), 3);
  }

  function formatFull(iso) {
    if (!isValidIso(iso)) return '—';
    var date = new Date(iso);
    return date.getUTCFullYear() + '-' + pad(date.getUTCMonth() + 1, 2) + '-' +
      pad(date.getUTCDate(), 2) + ' ' + formatTime(iso) + ' UTC';
  }

  function formatNumber(value, digits) {
    if (!isFiniteNumber(value)) return '—';
    return String(Number(value.toFixed(digits)));
  }

  function formatCpu(value) {
    return formatNumber(value, 4) + '%';
  }

  function formatMemory(value) {
    return formatNumber(value, 2) + ' MB';
  }

  function formatDuration(ms) {
    if (!isFiniteNumber(ms) || ms < 0) return '—';
    if (ms < 1000) return Math.round(ms) + ' ms';
    var seconds = ms / 1000;
    if (seconds < 60) return formatNumber(seconds, 1) + ' s';
    var minutes = Math.floor(seconds / 60);
    var remainSeconds = Math.round(seconds - minutes * 60);
    if (minutes < 60) return minutes + ' 分 ' + remainSeconds + ' 秒';
    var hours = Math.floor(minutes / 60);
    return hours + ' 小时 ' + (minutes - hours * 60) + ' 分 ' + remainSeconds + ' 秒';
  }

  function createElement(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function createSvgElement(tag, attributes) {
    var node = document.createElementNS(SVG_NS, tag);
    if (attributes) {
      Object.keys(attributes).forEach(function (key) {
        node.setAttribute(key, String(attributes[key]));
      });
    }
    return node;
  }

  function thresholdHit(sample, thresholds) {
    return sample.cpuPct >= thresholds.cpuPct || sample.memoryMB >= thresholds.memoryMB;
  }

  function continuityToleranceMs(intervalMs) {
    return Math.max(intervalMs * 2, intervalMs + 250);
  }

  function niceAxisMax(value, kind) {
    var target = value > 0 ? value * 1.08 : 1;
    if (kind === 'cpu' && target > 100) target = 100;
    var exponent = Math.floor(Math.log10(target));
    var base = Math.pow(10, exponent);
    var fraction = target / base;
    var nice;
    if (fraction <= 1) nice = 1;
    else if (fraction <= 2) nice = 2;
    else if (fraction <= 2.5) nice = 2.5;
    else if (fraction <= 5) nice = 5;
    else nice = 10;
    var axis = nice * base;
    if (kind === 'cpu' && axis > 100) axis = 100;
    if (axis < target) axis = kind === 'cpu' ? 100 : target;
    return axis;
  }

  function formatAxisValue(value, kind) {
    if (kind === 'cpu') {
      if (value === 0) return '0';
      if (value < 1) return formatNumber(value, 3);
      if (value < 10) return formatNumber(value, 2);
      return formatNumber(value, 1);
    }
    return formatNumber(value, 0);
  }

  function renderControls(frame) {
    var pauseBtn = byId('pauseBtn');
    var resumeBtn = byId('resumeBtn');
    var stopBtn = byId('stopBtn');
    if (!pauseBtn || !resumeBtn || !stopBtn) return;
    var canControl = !!frame && !frame.locked && !ENDED_STATUSES[frame.status] && !state.pending;
    pauseBtn.disabled = !(canControl && frame.status === 'running');
    resumeBtn.disabled = !(canControl && frame.status === 'paused');
    stopBtn.disabled = !(canControl && (frame.status === 'running' || frame.status === 'paused'));
    var hint = byId('controlHint');
    if (!hint) return;
    if (!frame) {
      hint.textContent = '等待本机监控驱动连接…';
    } else if (state.pending) {
      hint.textContent = '控制请求已发送，等待驱动确认…';
    } else if (frame.locked) {
      hint.textContent = '无人值守模式：控制已锁定（不可暂停或提前停止）';
    } else if (ENDED_STATUSES[frame.status]) {
      hint.textContent = '会话已结束，控制已禁用；真实结果由驱动保存';
    } else if (frame.status === 'paused') {
      hint.textContent = '已暂停采样：不产生新样本，恢复后开启新分段';
    } else if (frame.status === 'running') {
      hint.textContent = '实时采样中：可暂停、恢复（暂停后）或停止并保留结果';
    } else {
      hint.textContent = '等待本机受控事件…';
    }
  }

  function renderHeader(frame) {
    var modePill = byId('modePill');
    var statusPill = byId('sessionStatus');
    if (!modePill || !statusPill) return;
    if (!frame) {
      modePill.textContent = '实时本机模式 · 等待受控帧';
      statusPill.textContent = STATUS_LABELS.waiting;
      statusPill.setAttribute('data-status', 'waiting');
      return;
    }
    modePill.textContent = '实时 · 本机受控 W 负载（非离线合成）';
    statusPill.textContent = STATUS_LABELS[frame.status] || frame.status;
    statusPill.setAttribute('data-status', frame.status);
  }

  function renderMetrics(frame) {
    if (!frame) {
      setText('mStatus', '等待');
      setText('mStatusSub', '未开始实时采样');
      setText('mElapsed', '—');
      setText('mElapsedSub', '目标时限 —');
      setText('mSamples', '0');
      setText('mSamplesSub', '等待采样');
      setText('mAnomalies', '0');
      setText('mAnomaliesSub', '当前阈值下待判定');
      setText('mThresholds', '—');
      setText('mCpuNow', '—');
      setText('mMemoryNow', '—');
      setText('mSummary', '—');
      setText('mLastSample', '最近采样 —');
      setText('mSampling', '—');
      setText('mSegments', '分段 / 暂停 —');
      setText('thresholdNote', '阈值：—');
      setText('lastUpdate', '尚未收到受控帧');
      return;
    }
    var thresholds = frame.thresholds;
    var latest = frame.samples.length > 0 ? frame.samples[frame.samples.length - 1] : null;
    var ongoingCount = 0;
    for (var i = 0; i < frame.anomalies.length; i += 1) {
      if (frame.anomalies[i].ongoing) ongoingCount += 1;
    }
    setText('mStatus', STATUS_LABELS[frame.status] || frame.status);
    setText('mStatusSub', STATUS_SUBS[frame.status] || '受控会话状态');
    setText('mElapsed', formatDuration(frame.elapsedMs));
    setText('mElapsedSub', '单调计时 · 目标 ' + formatDuration(frame.requestedDurationMs) +
      (frame.remainingMs !== null ? ' · 剩余 ' + formatDuration(frame.remainingMs) : '') +
      (frame.endedAt ? ' · 结束 ' + formatTime(frame.endedAt) : ''));
    setText('mSamples', String(frame.sampleCount));
    setText('mSamplesSub', '曲线窗口 ' + frame.samples.length + ' 点（有界 ' + MAX_DISPLAY_SAMPLES +
      '）· 间隔 ' + formatNumber(frame.intervalMs, 0) + ' ms');
    setText('mAnomalies', String(frame.anomalyCount));
    setText('mAnomaliesSub', ongoingCount > 0
      ? '进行中 ' + ongoingCount + ' 段 · 已结束 ' + Math.max(0, frame.anomalyCount - ongoingCount) + ' 段'
      : '当前阈值下实际命中 ' + frame.anomalyCount + ' 段');
    var thresholdText = 'CPU ≥ ' + formatNumber(thresholds.cpuPct, 4) + '% · RSS ≥ ' +
      formatNumber(thresholds.memoryMB, 2) + ' MB';
    setText('mThresholds', thresholdText);
    setText('thresholdNote', '阈值：' + thresholdText + '（含等号）');
    setText('mCpuNow', latest ? formatCpu(latest.cpuPct) : '—');
    setText('mCpuNowSub', latest
      ? '最新样本 ' + formatTime(latest.at) + ' · 段 ' + latest.segment
      : '占全部逻辑核容量');
    setText('mMemoryNow', latest ? formatMemory(latest.memoryMB) : '—');
    if (frame.metrics) {
      setText('mSummary', 'CPU 均值 ' + formatCpu(frame.metrics.cpuAvg) +
        ' / 峰值 ' + formatCpu(frame.metrics.cpuPeak) + '@' + formatTime(frame.metrics.cpuPeakAt) +
        ' · RSS 峰值 ' + formatMemory(frame.metrics.memoryPeak) + '@' + formatTime(frame.metrics.memoryPeakAt));
    } else {
      setText('mSummary', '尚无全局摘要');
    }
    setText('mLastSample', '最近真实采样 ' +
      (frame.lastSampleAt ? formatFull(frame.lastSampleAt) : (latest ? formatFull(latest.at) : '—')));
    setText('mSampling', '目标 ' + frame.target + ' · ' + frame.logicalCpus + ' 逻辑核 · 间隔 ' +
      formatNumber(frame.intervalMs, 0) + ' ms · 范围 ' + frame.target + ' 进程');
    setText('mSegments', '分段 ' + frame.segmentCount + ' · 暂停 ' + frame.pauseCount + ' 次' +
      (frame.locked ? ' · 控制锁定' : '') +
      (frame.endedAt ? ' · 结束 ' + formatFull(frame.endedAt) : ''));
    setText('lastUpdate', frame.endedAt
      ? '会话结束于 ' + formatFull(frame.endedAt)
      : '已监控 ' + formatDuration(frame.elapsedMs) + ' · 真实样本 ' + frame.sampleCount + ' 点');
  }

  function sampleInRange(sample, thresholds) {
    return thresholdHit(sample, thresholds);
  }

  function renderChart(options) {
    var host = byId(options.hostId);
    var meta = byId(options.metaId);
    if (!host || !meta) return;
    host.replaceChildren();
    if (!options.frame || options.samples.length === 0) {
      host.appendChild(createElement('p', 'chart-empty', '等待真实样本…（不绘制合成曲线）'));
      meta.textContent = '等待真实样本';
      return;
    }
    var frame = options.frame;
    var samples = options.samples.slice(-MAX_DISPLAY_SAMPLES);
    var kind = options.kind;
    var width = 720;
    var height = 240;
    var margin = { left: 64, right: 18, top: 16, bottom: 34 };
    var plotWidth = width - margin.left - margin.right;
    var plotHeight = height - margin.top - margin.bottom;
    var threshold = kind === 'cpu' ? frame.thresholds.cpuPct : frame.thresholds.memoryMB;
    var maxValue = threshold;
    var i;
    for (i = 0; i < samples.length; i += 1) {
      var value = kind === 'cpu' ? samples[i].cpuPct : samples[i].memoryMB;
      if (value > maxValue) maxValue = value;
    }
    var axisMax = niceAxisMax(maxValue, kind);
    var firstMs = Date.parse(samples[0].at);
    var lastMs = Date.parse(samples[samples.length - 1].at);
    var spanMs = lastMs - firstMs;
    function xFor(ms, iso) {
      if (spanMs > 0) {
        var ratio = (ms - firstMs) / spanMs;
        if (ratio < 0) ratio = 0;
        if (ratio > 1) ratio = 1;
        return margin.left + ratio * plotWidth;
      }
      return margin.left + plotWidth / 2;
    }
    function yFor(val) {
      if (axisMax <= 0) return margin.top + plotHeight;
      return margin.top + plotHeight - (val / axisMax) * plotHeight;
    }
    var svg = createSvgElement('svg', {
      viewBox: '0 0 ' + width + ' ' + height,
      class: 'chart-svg',
      role: 'img',
      'aria-label': (kind === 'cpu' ? 'CPU' : 'RSS') + ' 真实采样曲线：窗口 ' + samples.length +
        ' 点，共 ' + frame.sampleCount + ' 点'
    });
    var svgTitle = createSvgElement('title', null);
    svgTitle.textContent = (kind === 'cpu' ? 'CPU 使用率' : '内存 RSS') + ' 真实采样曲线';
    svg.appendChild(svgTitle);
    for (i = 0; i <= 4; i += 1) {
      var tickValue = axisMax * (i / 4);
      var y = yFor(tickValue);
      svg.appendChild(createSvgElement('line', {
        x1: margin.left, y1: y.toFixed(2), x2: margin.left + plotWidth, y2: y.toFixed(2),
        class: 'chart-grid-line'
      }));
      var tickLabel = createSvgElement('text', {
        x: margin.left - 8, y: (y + 3.5).toFixed(2),
        'text-anchor': 'end', class: 'chart-axis-label'
      });
      tickLabel.textContent = formatAxisValue(tickValue, kind);
      svg.appendChild(tickLabel);
    }
    svg.appendChild(createSvgElement('line', {
      x1: margin.left, y1: margin.top, x2: margin.left, y2: margin.top + plotHeight,
      class: 'chart-axis-line'
    }));
    svg.appendChild(createSvgElement('line', {
      x1: margin.left, y1: margin.top + plotHeight, x2: margin.left + plotWidth, y2: margin.top + plotHeight,
      class: 'chart-axis-line'
    }));
    if (threshold >= 0 && threshold <= axisMax) {
      var thresholdY = yFor(threshold);
      svg.appendChild(createSvgElement('line', {
        x1: margin.left, y1: thresholdY.toFixed(2), x2: margin.left + plotWidth, y2: thresholdY.toFixed(2),
        class: 'chart-threshold-line'
      }));
      var thresholdLabel = createSvgElement('text', {
        x: margin.left + plotWidth - 4, y: Math.max(margin.top + 11, thresholdY - 4).toFixed(2),
        'text-anchor': 'end', class: 'chart-threshold-label'
      });
      thresholdLabel.textContent = '阈值 ' + (kind === 'cpu' ? formatCpu(threshold) : formatMemory(threshold));
      svg.appendChild(thresholdLabel);
    }
    var bands = frame.anomalies.slice(-MAX_DISPLAY_ANOMALIES);
    for (i = 0; i < bands.length; i += 1) {
      var anomaly = bands[i];
      var bandStart = Date.parse(anomaly.startAt);
      var bandEnd = Date.parse(anomaly.endAt);
      if (bandStart > lastMs || bandEnd < firstMs) continue;
      var clippedStart = Math.max(firstMs, bandStart);
      var clippedEnd = Math.min(lastMs, bandEnd);
      if (clippedEnd < clippedStart) clippedEnd = clippedStart;
      var x1 = xFor(clippedStart, anomaly.startAt);
      var x2 = xFor(clippedEnd, anomaly.endAt);
      if (x2 - x1 < 2) x2 = x1 + 2;
      if (x2 > margin.left + plotWidth) x2 = margin.left + plotWidth;
      svg.appendChild(createSvgElement('rect', {
        x: x1.toFixed(2), y: margin.top, width: Math.max(2, x2 - x1).toFixed(2),
        height: plotHeight, class: 'chart-anomaly-band'
      }));
    }
    var firstXLabel = createSvgElement('text', {
      x: margin.left, y: height - 12, 'text-anchor': 'start', class: 'chart-axis-label'
    });
    firstXLabel.textContent = formatTime(samples[0].at);
    svg.appendChild(firstXLabel);
    if (samples.length > 1) {
      var lastXLabel = createSvgElement('text', {
        x: margin.left + plotWidth, y: height - 12, 'text-anchor': 'end', class: 'chart-axis-label'
      });
      lastXLabel.textContent = formatTime(samples[samples.length - 1].at);
      svg.appendChild(lastXLabel);
    }
    var tolerance = continuityToleranceMs(frame.intervalMs);
    var runs = [];
    var currentRun = [];
    var previous = null;
    for (i = 0; i < samples.length; i += 1) {
      var sample = samples[i];
      if (previous) {
        var dt = Date.parse(sample.at) - Date.parse(previous.at);
        var contiguous = sample.segment === previous.segment &&
          sample.seq === previous.seq + 1 &&
          dt > 0 && dt <= tolerance;
        if (!contiguous) {
          if (currentRun.length > 0) runs.push(currentRun);
          currentRun = [];
        }
      }
      currentRun.push(sample);
      previous = sample;
    }
    if (currentRun.length > 0) runs.push(currentRun);
    runs.forEach(function (run, runIndex) {
      if (run.length >= 2) {
        var d = '';
        for (var j = 0; j < run.length; j += 1) {
          var point = run[j];
          var px = xFor(Date.parse(point.at), point.at).toFixed(2);
          var py = yFor(kind === 'cpu' ? point.cpuPct : point.memoryMB).toFixed(2);
          d += (j === 0 ? 'M' : 'L') + px + ' ' + py + ' ';
        }
        svg.appendChild(createSvgElement('path', {
          d: d.trim(),
          class: 'series-line-' + kind,
          'data-segment': run[0].segment,
          'data-run-index': runIndex,
          'data-run-points': run.length
        }));
      }
      for (var k = 0; k < run.length; k += 1) {
        var p = run[k];
        var val = kind === 'cpu' ? p.cpuPct : p.memoryMB;
        var circle = createSvgElement('circle', {
          cx: xFor(Date.parse(p.at), p.at).toFixed(2),
          cy: yFor(val).toFixed(2),
          r: samples.length > 90 ? 1.6 : 2.2,
          class: 'series-point-' + kind,
          'data-seq': p.seq,
          'data-segment': p.segment
        });
        var pointTitle = createSvgElement('title', null);
        pointTitle.textContent = '#' + p.seq + ' · 段 ' + p.segment + ' · ' + formatFull(p.at) +
          ' · ' + (kind === 'cpu' ? formatCpu(p.cpuPct) : formatMemory(p.memoryMB));
        circle.appendChild(pointTitle);
        svg.appendChild(circle);
      }
    });
    host.appendChild(svg);
    var legend = createElement('div', 'chart-legend');
    var dot = createElement('span', 'legend-dot ' + (kind === 'cpu' ? 'legend-dot-cpu' : 'legend-dot-memory'));
    var item = createElement('span', null, kind === 'cpu' ? 'CPU 真实采样' : 'RSS 真实采样');
    item.insertBefore(dot, item.firstChild);
    legend.appendChild(item);
    var bandDot = createElement('span', 'legend-dot legend-dot-anomaly');
    var bandItem = createElement('span', null, '异常命中区间');
    bandItem.insertBefore(bandDot, bandItem.firstChild);
    legend.appendChild(bandItem);
    legend.appendChild(createElement('span', null, '断线 = 暂停/分段/超容差间断；横轴按真实时间'));
    host.appendChild(legend);
    var segmentSet = {};
    var segmentCount = 0;
    for (i = 0; i < samples.length; i += 1) {
      if (!segmentSet[samples[i].segment]) {
        segmentSet[samples[i].segment] = true;
        segmentCount += 1;
      }
    }
    meta.textContent = '窗口 ' + samples.length + '/' + frame.sampleCount + ' 点 · ' +
      formatTime(samples[0].at) + '–' + formatTime(samples[samples.length - 1].at) +
      ' · 分段 ' + segmentCount + (runs.length > 1 ? ' · 断线 ' + (runs.length - 1) + ' 处' : '');
  }

  function appendPieces(parent, pieces) {
    for (var i = 0; i < pieces.length; i += 1) {
      var piece = pieces[i];
      if (typeof piece === 'string') parent.appendChild(document.createTextNode(piece));
      else if (piece && piece.nodeType === 1) parent.appendChild(piece);
    }
  }

  function renderAnomalies(frame) {
    var activeHost = byId('activeAnomaly');
    var list = byId('anomalyList');
    if (!activeHost || !list) return;
    activeHost.replaceChildren();
    list.replaceChildren();
    if (!frame) {
      activeHost.appendChild(createElement('p', 'empty-note', '等待受控帧以判定异常区间'));
      return;
    }
    var active = [];
    var i;
    for (i = 0; i < frame.anomalies.length; i += 1) {
      if (frame.anomalies[i].ongoing) active.push(frame.anomalies[i]);
    }
    if (active.length > 0) {
      var activeCard = createElement('div', 'active-card');
      var ids = active.map(function (item) { return item.id; }).join('、');
      activeCard.appendChild(createElement('p', 'active-title', '进行中异常：' + ids));
      active.forEach(function (item) {
        activeCard.appendChild(createElement('p', null,
          item.id + ' · 起始 ' + formatFull(item.startAt) + ' · 已命中至 ' + formatFull(item.endAt) +
          ' · CPU 峰值 ' + formatCpu(item.cpuPeak.value) + '@' + formatFull(item.cpuPeak.at) +
          ' · RSS 峰值 ' + formatMemory(item.memoryPeak.value) + '@' + formatFull(item.memoryPeak.at)));
      });
      activeHost.appendChild(activeCard);
    } else {
      activeHost.appendChild(createElement('p', 'empty-note', '当前无进行中异常区间（暂停或非命中样本会结束区间）'));
    }
    if (frame.anomalies.length === 0) {
      var emptyItem = createElement('li', 'empty-note', '当前阈值下暂无异常区间；只按真实样本判定，不伪造异常。');
      list.appendChild(emptyItem);
      return;
    }
    var shown = frame.anomalies.slice(-MAX_DISPLAY_ANOMALIES);
    shown.forEach(function (anomaly) {
      var item = createElement('li', 'anomaly-item' + (anomaly.ongoing ? ' is-ongoing' : ''));
      item.setAttribute('data-anomaly-id', anomaly.id);
      item.setAttribute('data-ongoing', anomaly.ongoing ? 'true' : 'false');
      var top = createElement('div', 'anomaly-top');
      top.appendChild(createElement('span', 'anomaly-id', anomaly.id));
      top.appendChild(createElement('span', 'anomaly-state' + (anomaly.ongoing ? ' ongoing' : ''),
        anomaly.ongoing ? '进行中' : '已结束'));
      top.appendChild(createElement('span', 'anomaly-time',
        '时长 ' + formatDuration(Date.parse(anomaly.endAt) - Date.parse(anomaly.startAt)) +
        ' · ' + anomaly.sampleCount + ' 真实样本'));
      item.appendChild(top);

      var lineTimes = createElement('p', 'anomaly-line');
      lineTimes.appendChild(createElement('strong', null, '起止：'));
      lineTimes.appendChild(document.createTextNode(formatFull(anomaly.startAt) + ' → ' +
        (anomaly.ongoing ? '进行中（最新命中 ' + formatFull(anomaly.endAt) + '）' : formatFull(anomaly.endAt))));
      item.appendChild(lineTimes);

      var lineCpu = createElement('p', 'anomaly-line');
      lineCpu.appendChild(createElement('strong', null, 'CPU 峰值：'));
      lineCpu.appendChild(document.createTextNode(formatCpu(anomaly.cpuPeak.value) + ' @ ' +
        formatFull(anomaly.cpuPeak.at) + '（' +
        (anomaly.cpuBreached ? '达到阈值 ≥ ' + formatNumber(anomaly.thresholds.cpuPct, 4) + '%' :
          '低于阈值 ' + formatNumber(anomaly.thresholds.cpuPct, 4) + '%') + '）'));
      item.appendChild(lineCpu);

      var lineMem = createElement('p', 'anomaly-line');
      lineMem.appendChild(createElement('strong', null, 'RSS 峰值：'));
      lineMem.appendChild(document.createTextNode(formatMemory(anomaly.memoryPeak.value) + ' @ ' +
        formatFull(anomaly.memoryPeak.at) + '（' +
        (anomaly.memoryBreached ? '达到阈值 ≥ ' + formatNumber(anomaly.thresholds.memoryMB, 2) + ' MB' :
          '低于阈值 ' + formatNumber(anomaly.thresholds.memoryMB, 2) + ' MB') + '）'));
      item.appendChild(lineMem);

      var hitParts = [];
      if (anomaly.cpuBreached) hitParts.push('CPU');
      if (anomaly.memoryBreached) hitParts.push('RSS');
      var lineBasis = createElement('p', 'anomaly-line');
      lineBasis.appendChild(createElement('strong', null, '命中依据：'));
      lineBasis.appendChild(document.createTextNode((hitParts.length ? hitParts.join(' + ') : '阈值边界') +
        '（样本 ≥ 阈值，含等号）· 序号 #' + anomaly.startSeq + '–#' + anomaly.endSeq +
        ' · 阈值 CPU ≥ ' + formatNumber(anomaly.thresholds.cpuPct, 4) + '% / RSS ≥ ' +
        formatNumber(anomaly.thresholds.memoryMB, 2) + ' MB'));
      item.appendChild(lineBasis);
      list.appendChild(item);
    });
    if (frame.anomalies.length > shown.length) {
      list.appendChild(createElement('li', 'empty-note',
        '仅显示最近 ' + shown.length + ' 段；另有 ' + (frame.anomalies.length - shown.length) +
        ' 段较早异常，完整记录见异常证据文件与运行报告。'));
    }
  }

  function renderRecentSamples(frame) {
    var body = byId('recentSamples');
    if (!body) return;
    body.replaceChildren();
    if (!frame || frame.samples.length === 0) {
      var emptyRow = createElement('tr');
      var emptyCell = createElement('td', 'empty-cell', '等待真实采样…');
      emptyCell.setAttribute('colspan', '5');
      emptyRow.appendChild(emptyCell);
      body.appendChild(emptyRow);
      return;
    }
    var shown = frame.samples.slice(-MAX_RECENT_SAMPLES);
    shown.forEach(function (sample) {
      var row = createElement('tr');
      row.appendChild(createElement('td', null, '#' + sample.seq + ' / 段' + sample.segment));
      row.appendChild(createElement('td', null, formatFull(sample.at)));
      row.appendChild(createElement('td', null, formatCpu(sample.cpuPct)));
      row.appendChild(createElement('td', null, formatMemory(sample.memoryMB)));
      var hit = sampleInRange(sample, frame.thresholds);
      row.appendChild(createElement('td', hit ? 'verdict-anomaly' : 'verdict-normal', hit ? '异常命中' : '正常'));
      body.appendChild(row);
    });
  }

  function render(frame) {
    renderHeader(frame);
    renderControls(frame);
    renderMetrics(frame);
    var samples = frame ? frame.samples : [];
    renderChart({
      hostId: 'cpuChart',
      metaId: 'cpuChartMeta',
      kind: 'cpu',
      frame: frame,
      samples: samples
    });
    renderChart({
      hostId: 'rssChart',
      metaId: 'rssChartMeta',
      kind: 'memory',
      frame: frame,
      samples: samples
    });
    renderAnomalies(frame);
    renderRecentSamples(frame);
  }

  function applyFrame(rawFrame) {
    try {
      var frame = validateFrame(rawFrame);
      if (!frame) {
        state.diagnostics.rejectedFrames += 1;
        return false;
      }
      state.frame = frame;
      state.diagnostics.acceptedFrames += 1;
      render(frame);
      return true;
    } catch (error) {
      state.diagnostics.rejectedFrames += 1;
      return false;
    }
  }

  function requestControl(action) {
    if (action !== 'pause' && action !== 'resume' && action !== 'stop') return;
    var frame = state.frame;
    if (!frame || frame.locked || ENDED_STATUSES[frame.status] || state.pending) return;
    if (action === 'pause' && frame.status !== 'running') return;
    if (action === 'resume' && frame.status !== 'paused') return;
    if (typeof window.w05SendControl !== 'function') {
      setText('controlHint', '未连接监控驱动：本页只展示受控事件');
      return;
    }
    state.pending = true;
    renderControls(frame);
    var promise;
    try {
      promise = Promise.resolve(window.w05SendControl(action));
    } catch (error) {
      state.pending = false;
      renderControls(frame);
      setText('controlHint', '控制请求发送失败');
      return;
    }
    promise.then(function (result) {
      state.pending = false;
      if (state.frame) renderControls(state.frame);
      if (result && result.ok === true) {
        if (action === 'stop') setText('controlHint', '停止请求已受理，等待驱动清理与最终帧…');
        else if (action === 'pause') setText('controlHint', '暂停请求已受理，等待驱动确认…');
        else setText('controlHint', '恢复请求已受理，等待驱动确认…');
      } else {
        setText('controlHint', '控制未受理（仅允许白名单动作 pause / resume / stop）');
      }
    }).catch(function () {
      state.pending = false;
      if (state.frame) renderControls(state.frame);
      setText('controlHint', '控制请求失败');
    });
  }

  function initialize() {
    var buttonActions = [
      ['pauseBtn', 'pause'],
      ['resumeBtn', 'resume'],
      ['stopBtn', 'stop']
    ];
    buttonActions.forEach(function (entry) {
      var button = byId(entry[0]);
      if (!button) return;
      button.addEventListener('click', function () { requestControl(entry[1]); });
    });
    window.addEventListener('securitypolicyviolation', function () {
      state.diagnostics.cspViolations += 1;
    });
    render(null);
    window.W05Monitor = Object.freeze({
      applyFrame: applyFrame,
      getDiagnostics: function () {
        return {
          acceptedFrames: state.diagnostics.acceptedFrames,
          rejectedFrames: state.diagnostics.rejectedFrames,
          cspViolations: state.diagnostics.cspViolations
        };
      }
    });
    document.documentElement.dataset.monitorReady = 'true';
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initialize);
  } else {
    initialize();
  }
})();
