(function () {
  "use strict";

  const Core = window.AppearanceStudioCore;
  const Pose = window.AvatarPosePreviewCore;
  const byId = id => document.getElementById(id);
  const expressionNames = {
    E01: "自然微笑", E02: "平静", E03: "惊讶", E04: "害羞",
    E05: "鼓腮", E06: "闭眼轻笑", E07: "认真", E08: "委屈"
  };
  const fixtureNames = {
    success: "正常完成", "first-frame-failure": "首帧失败", "confirmation-failure": "确认失败",
    restricted: "许可受限", unsupported: "能力不支持", missing: "缺少资源"
  };
  const blockedFixtures = new Set(["restricted", "unsupported", "missing"]);
  const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
  let state = Core.initialState();
  let playback = Pose.initialState({ hidden: document.hidden, systemReducedMotion: motionPreference.matches });
  let currentRoute = "full/E02";
  let form = "full";
  let expression = "E02";
  let scale = 1;
  let theme = "light";
  let importSequence = 0;
  let importError = null;
  let frameRequest = null;
  let motionOrigin = 0;
  let lastProgressAt = 0;
  let closed = false;
  let lastReceipt = null;
  let receiptNote = "";
  const bundles = new Map();
  const pendingBatches = new Map();
  const liveUrls = new Set();
  const downloadUrls = new Set();
  const applicationTimers = new Set();
  const downloadTimers = new Set();
  const eventItems = [];
  const EVENT_LIMIT = 1500;
  let eventSequence = 0;
  let dropped = 0;
  const began = performance.now();

  function setText(id, text) {
    const element = byId(id);
    const next = String(text);
    if (element.textContent !== next) element.textContent = next;
  }
  function log(type, details = {}) {
    eventItems.push({ seq: ++eventSequence, atMs: Math.round((performance.now() - began) * 1000) / 1000, type, ...details });
    if (eventItems.length > EVENT_LIMIT) { eventItems.shift(); ++dropped; }
    setText("review-event-count", dropped ? `${eventSequence} 条 · 早期 ${dropped} 条已滚出` : `${eventSequence} 条 · 连续完整`);
  }
  function announce(message) { setText("studio-announcement", message); }
  function updateState(event) {
    const previous = state;
    state = Core.transition(state, event);
    return state !== previous;
  }
  function createImageUrl(file) {
    const url = URL.createObjectURL(file);
    liveUrls.add(url);
    return url;
  }
  function revokeImageUrl(url) {
    if (!liveUrls.delete(url)) return;
    URL.revokeObjectURL(url);
  }
  function releaseBatch(batch) {
    for (const url of batch.urls) revokeImageUrl(url);
    batch.urls.clear();
    pendingBatches.delete(batch.sequence);
  }
  function retainedIds() {
    return new Set([state.preview?.id, state.confirmed?.id, state.pending?.preview?.id].filter(Boolean));
  }
  function collectBundles() {
    const retained = retainedIds();
    for (const [id, bundle] of bundles) {
      if (retained.has(id)) continue;
      for (const url of bundle.urls) revokeImageUrl(url);
      bundles.delete(id);
    }
  }
  function imageFor(candidate, route) { return candidate ? bundles.get(candidate.id)?.images.get(route) : null; }
  function setImage(id, image, alt) {
    const element = byId(id);
    if (image) {
      if (element.getAttribute("src") !== image.url) element.src = image.url;
      if (element.alt !== alt) element.alt = alt;
      element.hidden = false;
    } else {
      element.hidden = true;
      if (element.hasAttribute("src")) element.removeAttribute("src");
      element.alt = "";
    }
  }
  function clearApplicationTimers() {
    for (const timer of applicationTimers) window.clearTimeout(timer);
    applicationTimers.clear();
  }
  function laterApplication(callback) {
    const timer = window.setTimeout(() => {
      applicationTimers.delete(timer);
      if (!closed) callback();
    }, 350);
    applicationTimers.add(timer);
  }
  function cancelScheduler() {
    if (frameRequest !== null) window.cancelAnimationFrame(frameRequest);
    frameRequest = null;
  }
  function neutralRoute() { return state.preview?.neutral || "full/E02"; }
  function stopMotion(reason, record = true) {
    cancelScheduler();
    playback = Pose.transition(playback, { type: "stop" });
    form = "full";
    expression = "E02";
    currentRoute = neutralRoute();
    if (record) log("playback-stop", { reason, pose: "P00" });
  }
  function cancelMotionPreservingRoute(reason) {
    cancelScheduler();
    playback = Pose.transition(playback, { type: "cancel", reason });
  }
  function routeLabel(route) {
    const [kind, id] = route.split("/");
    if (kind === "cycle") return `完整取放书 · ${id}`;
    return `${kind === "half" ? "半身" : "全身"} · ${id} ${expressionNames[id] || ""}`;
  }
  function renderImages() {
    const preview = state.preview;
    setImage("stage-image", imageFor(preview, currentRoute), preview ? `${preview.label}，${routeLabel(currentRoute)}` : "");
    setImage("outfit-thumbnail", imageFor(preview || state.confirmed, (preview || state.confirmed)?.neutral), "C03 基础装中性首帧");
    setImage("current-thumbnail", imageFor(state.confirmed, state.confirmed?.neutral), "当前演示外观，平静全身首帧");
    byId("stage-empty").hidden = !!preview;
    byId("outfit-placeholder").hidden = !!(preview || state.confirmed);
    byId("current-placeholder").hidden = !!state.confirmed;
    byId("studio-stage").dataset.status = preview ? playback.status : "empty";
  }
  function renderMotion() {
    const preview = state.preview;
    const isPlaying = playback.status === "playing";
    const blocked = Pose.blocked(playback);
    byId("play-cycle").disabled = !preview?.cycle || state.loading || blocked || isPlaying;
    const motion = preview?.cycle;
    byId("stop-playback").disabled = !motion || state.loading;
    byId("motion-progress").hidden = !motion;
    setText("motion-capability", motion ? `${motion.segments.length} 段 · ${motion.total_ms} ms · 不自动循环` : preview ? "单图未包含动作，请导入完整样本" : "完整样本载入后可播放");
    const status = isPlaying ? `正在播放 · ${playback.phaseIndex + 1} / ${motion?.segments.length || 32}`
      : playback.status === "completed" ? "播放完成 · 已回待机" : "静态预览";
    setText("playback-status", status);
    setText("preview-route-label", preview ? routeLabel(currentRoute) : "等待导入");
    setText("motion-preference", playback.hidden ? "页面已隐藏，保持中性静止" : playback.systemReducedMotion ? "系统已启用减少动态，保持静态" : playback.userReducedMotion ? "减少动态已启用，保持静态" : "单次播放，结束回平静待机");
    byId("reduce-motion").checked = playback.userReducedMotion;
    const progress = byId("cycle-progress");
    if (progress.value !== playback.elapsedMs) progress.value = playback.elapsedMs;
    setText("cycle-elapsed", motion ? `${Math.round(playback.elapsedMs)} / ${motion.total_ms} ms` : "");
  }
  function renderApplication() {
    const preview = state.preview;
    const pending = state.pending;
    const confirmed = state.confirmed;
    byId("current-dot").classList.toggle("active", !!confirmed);
    setText("current-name", confirmed ? confirmed.label : "尚未确认外观");
    setText("current-detail", confirmed ? `${confirmed.inputKind === "synthetic" ? "合成测试 · " : ""}${confirmed.kind === "single" ? "单图" : "完整样本"} · E02 平静` : "预览不会改变这里");
    setText("current-note", confirmed ? "此处保留最后一次完成两阶段回执的演示外观。" : "完成“首帧”和“绑定确认”两个演示步骤后，这里才会更新。");
    byId("demo-apply").disabled = !Core.canApply(state);
    byId("cancel-apply").disabled = !pending;
    byId("receipt-first-frame").disabled = !pending || pending.firstFrame;
    byId("receipt-confirm").disabled = !pending?.firstFrame;
    byId("receipt-stale").disabled = !lastReceipt;
    byId("fixture-select").disabled = state.loading;
    byId("step-preview").className = preview ? "complete" : "";
    byId("step-first-frame").className = pending?.firstFrame || state.phase === "applied" ? "complete" : pending ? "active" : "";
    byId("step-confirm").className = state.phase === "applied" ? "complete" : pending?.firstFrame ? "active" : "";
    const blockedText = {
      restricted: "许可受限（演示）：素材可预览，本次应用暂不可用。",
      unsupported: "能力不支持（演示）：当前应用目标不支持这套外观。",
      missing: "缺少资源（演示）：需要的资源尚未就绪。"
    };
    let message = "尚未开始应用演示";
    if (pending) message = pending.firstFrame ? "演示首帧已到达，等待演示绑定确认。" : "正在等待演示首帧；当前使用保持原样。";
    else if (blockedText[state.availability]) message = blockedText[state.availability];
    else if (state.phase === "applied") message = "两阶段演示回执均已收到，当前使用已更新。";
    else if (state.error?.scope === "apply") message = state.error.message;
    else if (preview) message = "已可预览。应用时将以 E02 平静全身作为演示首帧。";
    if (receiptNote) message = receiptNote;
    setText("application-status", message);
    byId("application-status").className = "application-status" + (state.error?.scope === "apply" || blockedText[state.availability] ? " error" : state.phase === "applied" ? " success" : "");
    setText("apply-description", !preview ? "先导入基础装，看看小尺寸下的样子。" : pending ? "确认回执到达前，“当前使用”保留上一次演示外观。" : "预览表情独立于应用首帧。确认基础装后，当前使用展示 E02 平静。");
  }
  function render() {
    const preview = state.preview;
    renderImages();
    const synthetic = preview?.inputKind === "synthetic";
    byId("synthetic-banner").hidden = !synthetic;
    byId("preview-source-badge").className = "source-badge" + (synthetic ? " synthetic" : "");
    setText("preview-source-badge", state.loading ? "正在核验" : !preview ? "尚未载入" : synthetic ? "合成测试素材" : preview.kind === "single" ? "C03 原件 · 单图" : "C03 原件 · 完整包");
    setText("preview-artwork-title", synthetic ? "结构合成样本 · 非原画" : "C03 · 基础装");
    setText("outfit-status", state.loading ? "正在读取与核验…" : preview ? synthetic ? "合成结构 · 仅用于工具检查" : preview.kind === "single" ? "原件已核验 · 单图" : "原件已核验 · 完整样本" : "本机素材待导入");
    byId("form-select").disabled = !preview || state.loading;
    byId("expression-select").disabled = !preview || state.loading;
    for (const option of byId("form-select").options) option.disabled = !preview || !Object.keys(preview.expressions[option.value] || {}).length;
    for (const option of byId("expression-select").options) option.disabled = !preview || !preview.expressions[form]?.[option.value];
    byId("form-select").value = form;
    byId("expression-select").value = expression;
    renderMotion();
    renderApplication();
    const metadata = preview?.metadata;
    setText("cap-neutral", preview ? "E02 平静" : "待载入");
    setText("cap-expressions", preview ? `${Object.keys(preview.expressions.full).length} / ${Object.keys(preview.expressions.half).length} 张` : "待载入");
    setText("cap-cycle", preview?.cycle ? "27 图 · 32 段" : preview ? "单图未提供" : "待载入");
    setText("review-inventory", metadata ? `${metadata.semanticRoutes} 路 / ${metadata.uniquePng} 张` : "0 路 / 0 张");
    setText("review-digest", metadata ? metadata.manifestSha256 || metadata.neutralSha256 : "—");
    byId("clear-assets").disabled = !preview && !state.confirmed && !state.loading && liveUrls.size === 0;
    byId("import-error").hidden = !importError;
    setText("import-error", importError?.message || "");
    setText("import-status", state.loading ? "正在核验摘要并完整解码；原有画面保持显示。" : importError ? "本次导入未替换画面，已保留上一次确认的素材。" : preview ? synthetic ? "合成样本已完整解码。此输入仅用于交互和工具检查。" : "摘要与画布核验通过，预览素材仅保留在本页。" : "图片只在当前页面读取，离开后释放。");
  }

  async function decodeCandidate(candidate, sequence) {
    const batch = { sequence, urls: new Set(), images: new Map() };
    pendingBatches.set(sequence, batch);
    const decoded = new Map();
    try {
      for (const [route, asset] of Object.entries(candidate.assets)) {
        if (closed || sequence !== importSequence) throw new Error("stale-import");
        let source = decoded.get(asset.sha256);
        if (!source) {
          const url = createImageUrl(candidate.filesByRoute[route]);
          batch.urls.add(url);
          const image = new Image();
          image.src = url;
          await image.decode();
          if (closed || sequence !== importSequence) throw new Error("stale-import");
          if (image.naturalWidth !== asset.width || image.naturalHeight !== asset.height) {
            throw new Core.StudioError("image-dimensions", "图片解码尺寸与登记画布不一致。");
          }
          source = { url, image, width: asset.width, height: asset.height, sha256: asset.sha256 };
          decoded.set(asset.sha256, source);
        }
        batch.images.set(route, source);
      }
      return batch;
    } catch (error) {
      releaseBatch(batch);
      throw error;
    }
  }
  async function importFiles(files, single) {
    if (!files.length || closed) return;
    const sequence = ++importSequence;
    clearApplicationTimers();
    cancelMotionPreservingRoute("import-start");
    receiptNote = "";
    importError = null;
    updateState({ type: "load-start" });
    const generation = state.loadGeneration;
    log("import-start", { sequence, mode: single ? "single" : "bundle", fileCount: files.length });
    render();
    try {
      const verified = single ? await Core.verifyReference(files[0])
        : await Core.verifyBundle(files, { allowSynthetic: byId("allow-synthetic").checked });
      if (closed || sequence !== importSequence) { log("import-superseded", { sequence }); return; }
      const decoded = await decodeCandidate(verified, sequence);
      if (closed || sequence !== importSequence) {
        releaseBatch(decoded);
        log("import-superseded", { sequence });
        return;
      }
      if (bundles.has(verified.id)) releaseBatch(decoded);
      else {
        pendingBatches.delete(sequence);
        bundles.set(verified.id, { candidate: verified, images: decoded.images, urls: decoded.urls });
      }
      updateState({ type: "load-success", generation, preview: verified });
      form = "full";
      expression = "E02";
      currentRoute = verified.neutral;
      playback = Pose.transition(playback, { type: "pose", pose: "P00" });
      const fixture = byId("fixture-select").value;
      if (blockedFixtures.has(fixture)) updateState({ type: "set-availability", status: fixture });
      render();
      collectBundles();
      log("import-committed", { sequence, id: verified.id, inputKind: verified.inputKind,
        semanticRoutes: verified.metadata.semanticRoutes, uniquePng: verified.metadata.uniquePng });
      announce(verified.inputKind === "synthetic" ? "合成测试样本已载入，未改变当前使用。" : "栖光素材已核验并载入，未改变当前使用。  ");
    } catch (error) {
      if (closed || sequence !== importSequence) { log("import-superseded", { sequence }); return; }
      const code = error instanceof Core.StudioError ? error.code : "image-decode";
      const message = error instanceof Core.StudioError ? error.message : "图片未能完整解码，请重新选择已验收的原件。";
      importError = { code, message };
      updateState({ type: "load-failure", generation, code, message });
      log("import-rejected", { sequence, code });
      render();
      collectBundles();
      announce(message);
    }
  }

  function selectExpression() {
    if (!state.preview || state.loading) return;
    cancelMotionPreservingRoute("select-expression");
    form = byId("form-select").value;
    expression = byId("expression-select").value;
    if (!state.preview.expressions[form]?.[expression]) expression = "E02";
    currentRoute = state.preview.expressions[form][expression];
    playback = Pose.transition(playback, { type: "pose", pose: "P00" });
    log("preview-selected", { route: currentRoute });
    render();
  }
  function playCycle() {
    if (!state.preview?.cycle || state.loading || Pose.blocked(playback)) return;
    cancelScheduler();
    form = "full";
    expression = "E02";
    playback = Pose.transition(playback, { type: "play", scriptId: "cycle-r02-full" });
    currentRoute = `cycle/${playback.pose}`;
    motionOrigin = performance.now();
    lastProgressAt = 0;
    const run = playback.run;
    log("playback-start", { scriptId: "cycle-r02-full", run, totalMs: playback.totalMs });
    log("playback-phase", { run, phaseIndex: playback.phaseIndex, pose: playback.pose, phase: playback.phase });
    function tick(now) {
      frameRequest = null;
      if (closed || playback.run !== run || playback.status !== "playing") return;
      const previousIndex = playback.phaseIndex;
      playback = Pose.transition(playback, { type: "tick", run, elapsedMs: now - motionOrigin });
      if (playback.phaseIndex !== previousIndex) {
        currentRoute = `cycle/${playback.pose}`;
        log("playback-phase", { run, phaseIndex: playback.phaseIndex, pose: playback.pose, phase: playback.phase });
        renderImages();
        renderMotion();
      } else if (now - lastProgressAt >= 100) {
        lastProgressAt = now;
        renderMotion();
      }
      if (playback.status === "playing") frameRequest = window.requestAnimationFrame(tick);
      else {
        currentRoute = neutralRoute();
        log("playback-complete", { run, configuredMs: playback.totalMs,
          observedMs: Math.round((now - motionOrigin) * 1000) / 1000, finalPose: playback.pose });
        renderImages();
        renderMotion();
        announce("完整取放书播放完成，已回到中性静止。");
      }
    }
    frameRequest = window.requestAnimationFrame(tick);
    render();
  }
  function setReduced(source, value) {
    if (value) stopMotion(source === "system" ? "system-reduced-motion" : "user-reduced-motion", false);
    playback = Pose.transition(playback, { type: "reduce", source, value });
    log("reduced-motion", { source, value, pose: playback.pose });
    render();
  }

  function matchingReceipt(receipt) {
    return state.pending && state.pending.generation === receipt.generation && state.pending.previewId === receipt.previewId;
  }
  function firstFrameReceipt(receipt, fixture) {
    if (!matchingReceipt(receipt)) return;
    receiptNote = "";
    const failure = fixture === "first-frame-failure";
    updateState(failure ? { type: "apply-failure", ...receipt, code: "demo-first-frame-failure", message: "首帧失败（演示）：当前使用保持不变，可以重试。" }
      : { type: "first-frame", ...receipt });
    log(failure ? "demo-first-frame-failed" : "demo-first-frame", receipt);
    render();
    collectBundles();
  }
  function confirmationReceipt(receipt, fixture) {
    if (!matchingReceipt(receipt)) return;
    receiptNote = "";
    const failure = fixture === "confirmation-failure";
    const accepted = updateState(failure ? { type: "apply-failure", ...receipt, code: "demo-confirmation-failure", message: "确认失败（演示）：当前使用保持不变，可以重试。" }
      : { type: "binding-confirmed", ...receipt });
    log(failure ? "demo-confirmation-failed" : "demo-binding-confirmed", { ...receipt, accepted });
    render();
    collectBundles();
    if (accepted && !failure) announce("应用演示已完成，当前使用已更新。未提交主应用绑定。");
  }
  function applyPreview() {
    if (!Core.canApply(state)) return;
    clearApplicationTimers();
    receiptNote = "";
    updateState({ type: "apply" });
    const receipt = { generation: state.pending.generation, previewId: state.pending.previewId };
    lastReceipt = receipt;
    const fixture = byId("fixture-select").value;
    log("demo-apply-start", { ...receipt, fixture, manual: byId("manual-receipts").checked });
    render();
    if (!byId("manual-receipts").checked) {
      laterApplication(() => {
        firstFrameReceipt(receipt, fixture);
        if (matchingReceipt(receipt)) laterApplication(() => confirmationReceipt(receipt, fixture));
      });
    }
  }
  function cancelApplication(reason) {
    clearApplicationTimers();
    if (state.pending) lastReceipt = { generation: state.pending.generation, previewId: state.pending.previewId };
    updateState({ type: "cancel" });
    receiptNote = "本次应用演示已取消，当前使用保持不变。";
    log("demo-apply-cancelled", { reason });
    render();
    collectBundles();
  }

  function summarizeCandidate(candidate, route) {
    if (!candidate) return null;
    const item = candidate.assets[route] || candidate.assets[candidate.neutral];
    return {
      id: candidate.id, label: candidate.label, kind: candidate.kind, inputKind: candidate.inputKind,
      neutral: candidate.neutral, route,
      asset: { sha256: item.sha256, width: item.width, height: item.height, sourceRect: [0, 0, item.width, item.height] },
      metadata: { semanticRoutes: candidate.metadata.semanticRoutes, uniquePng: candidate.metadata.uniquePng,
        sourceCommit: candidate.metadata.sourceCommit, manifestSha256: candidate.metadata.manifestSha256,
        neutralSha256: candidate.metadata.neutralSha256,
        sourceIndexSha256: candidate.metadata.sourceIndexSha256, sourceTimingSha256: candidate.metadata.sourceTimingSha256,
        originalArtReviewedByThisTool: false,
        capabilities: { ...candidate.metadata.capabilities } }
    };
  }
  function snapshot() {
    return {
      schema: "u-aetheria.appearance-studio-review.v1", scope: "local-ui-prototype",
      generatedAt: new Date().toISOString(), phase: state.phase, loading: state.loading,
      importSequence, importError: importError ? { ...importError } : null,
      loadGeneration: state.loadGeneration, applicationGeneration: state.applicationGeneration,
      availability: state.availability, fixture: byId("fixture-select").value,
      manualReceipts: byId("manual-receipts").checked, syntheticAllowed: byId("allow-synthetic").checked,
      preview: summarizeCandidate(state.preview, currentRoute),
      confirmed: summarizeCandidate(state.confirmed, state.confirmed?.neutral),
      pending: state.pending ? { generation: state.pending.generation, previewId: state.pending.previewId, firstFrame: state.pending.firstFrame } : null,
      error: state.error ? { ...state.error } : null,
      playback: { ...playback, route: currentRoute, schedulerActive: frameRequest !== null },
      view: { scale, theme, form, expression, viewportCss: [186 * scale, 248 * scale],
        devicePixelRatio: window.devicePixelRatio, physicalDisplayAcceptance: false },
      resources: { activeObjectUrls: liveUrls.size, ownedBundles: bundles.size, pendingBatches: pendingBatches.size,
        activeApplicationTimers: applicationTimers.size, downloadUrls: downloadUrls.size },
      events: { total: eventSequence, dropped, items: eventItems.map(item => ({ ...item })) },
      claims: { nativeBindingWritten: false, originalArtAcceptance: false, physical2xAcceptance: false, iPhoneAcceptance: false }
    };
  }
  function exportReview() {
    log("review-export", { previewId: state.preview?.id || null });
    const output = JSON.stringify(snapshot(), null, 2) + "\n";
    const url = URL.createObjectURL(new Blob([output], { type: "application/json" }));
    downloadUrls.add(url);
    const link = document.createElement("a");
    link.href = url;
    link.download = "qiguang-appearance-studio-review.json";
    link.hidden = true;
    document.body.appendChild(link);
    link.click();
    link.remove();
    const timer = window.setTimeout(() => {
      downloadTimers.delete(timer);
      if (downloadUrls.delete(url)) URL.revokeObjectURL(url);
    }, 0);
    downloadTimers.add(timer);
    setText("export-status", "已导出本页真实状态、输入摘要与连续事件。记录不含本机路径或图片字节。");
  }
  function resetAll(reason) {
    ++importSequence;
    clearApplicationTimers();
    cancelScheduler();
    state = Core.transition(state, { type: "reset" });
    playback = Pose.initialState({ hidden: document.hidden, systemReducedMotion: motionPreference.matches });
    form = "full";
    expression = "E02";
    currentRoute = "full/E02";
    importError = null;
    receiptNote = "";
    lastReceipt = null;
    renderImages();
    for (const batch of [...pendingBatches.values()]) releaseBatch(batch);
    collectBundles();
    for (const url of [...liveUrls]) revokeImageUrl(url);
    for (const timer of downloadTimers) window.clearTimeout(timer);
    downloadTimers.clear();
    for (const url of downloadUrls) URL.revokeObjectURL(url);
    downloadUrls.clear();
    for (const id of ["studio-import", "studio-directory", "studio-single"]) byId(id).value = "";
    log("resources-cleared", { reason, activeObjectUrls: liveUrls.size, schedulerActive: false });
    render();
  }

  for (const [trigger, input] of [["import-directory-trigger", "studio-directory"], ["import-files-trigger", "studio-import"],
    ["import-single-trigger", "studio-single"], ["empty-import", "studio-single"]]) {
    byId(trigger).addEventListener("click", () => byId(input).click());
  }
  for (const id of ["studio-import", "studio-directory", "studio-single"]) {
    byId(id).addEventListener("change", event => {
      const files = Array.from(event.target.files || []);
      event.target.value = "";
      void importFiles(files, id === "studio-single");
    });
  }
  byId("form-select").addEventListener("change", selectExpression);
  byId("expression-select").addEventListener("change", selectExpression);
  byId("outfit-c03").addEventListener("click", () => {
    if (state.preview && !state.loading) {
      stopMotion("outfit-selected", false);
      log("outfit-preview-selected", { outfit: "c03-basic", route: currentRoute });
      render();
    } else byId("studio-single").click();
  });
  byId("stage-scale").addEventListener("change", event => {
    scale = Number(event.target.value);
    byId("studio-stage").style.width = `${186 * scale}px`;
    byId("studio-stage").style.height = `${248 * scale}px`;
    setText("stage-size", `${186 * scale} × ${248 * scale} CSS px`);
    log("view-scale", { scale });
  });
  byId("stage-theme").addEventListener("change", event => {
    theme = event.target.value;
    byId("studio-stage").dataset.theme = theme;
    byId("stage-surround").dataset.theme = theme;
    log("view-theme", { theme });
  });
  byId("play-cycle").addEventListener("click", playCycle);
  byId("stop-playback").addEventListener("click", () => { stopMotion("manual"); render(); });
  byId("reduce-motion").addEventListener("change", event => setReduced("user", event.target.checked));
  motionPreference.addEventListener("change", event => setReduced("system", event.matches));
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) stopMotion("hidden", false);
    playback = Pose.transition(playback, { type: "hidden", value: document.hidden });
    log("visibility", { hidden: document.hidden, pose: playback.pose });
    render();
  });
  byId("demo-apply").addEventListener("click", applyPreview);
  byId("cancel-apply").addEventListener("click", () => cancelApplication("manual"));
  byId("receipt-first-frame").addEventListener("click", () => {
    if (!state.pending) return;
    clearApplicationTimers();
    firstFrameReceipt({ generation: state.pending.generation, previewId: state.pending.previewId }, byId("fixture-select").value);
  });
  byId("receipt-confirm").addEventListener("click", () => {
    if (!state.pending) return;
    clearApplicationTimers();
    confirmationReceipt({ generation: state.pending.generation, previewId: state.pending.previewId }, byId("fixture-select").value);
  });
  byId("receipt-stale").addEventListener("click", () => {
    if (!lastReceipt) return;
    const stale = { generation: Math.min(lastReceipt.generation, state.applicationGeneration) - 1, previewId: lastReceipt.previewId };
    const accepted = updateState({ type: "binding-confirmed", ...stale });
    log("demo-stale-confirmation", { ...stale, accepted });
    receiptNote = "过期确认已忽略，当前使用与本次等待状态保持不变。";
    render();
  });
  byId("fixture-select").addEventListener("change", event => {
    clearApplicationTimers();
    receiptNote = "";
    updateState({ type: "set-availability", status: blockedFixtures.has(event.target.value) ? event.target.value : "available" });
    log("demo-fixture-selected", { fixture: event.target.value, label: fixtureNames[event.target.value] });
    render();
    collectBundles();
  });
  byId("manual-receipts").addEventListener("change", event => {
    if (state.pending) cancelApplication("receipt-mode-change");
    log("demo-receipt-mode", { manual: event.target.checked });
  });
  byId("allow-synthetic").addEventListener("change", event => log("synthetic-opt-in", { allowed: event.target.checked }));
  byId("clear-assets").addEventListener("click", () => { resetAll("manual-clear"); announce("本地素材与演示状态已清空。"); });
  byId("export-review").addEventListener("click", exportReview);
  window.addEventListener("pagehide", () => {
    closed = true;
    resetAll("pagehide");
  });
  window.addEventListener("pageshow", event => {
    if (event.persisted) {
      closed = false;
      log("page-restored", { persisted: true });
      render();
    }
  });
  window.AppearanceStudioReview = Object.freeze({ snapshot });
  log("studio-ready", { staticPreview: true, nativeBindingWritten: false });
  render();
})();
