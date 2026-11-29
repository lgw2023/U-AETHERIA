(() => {
  "use strict";
  const Core = window.AvatarPosePreviewCore;
  const Fit = window.AvatarPreviewCore;
  const $ = id => document.getElementById(id);
  const preference = window.matchMedia("(prefers-reduced-motion: reduce)");
  const canvas = $("poseCanvas");
  let image = $("poseImage");
  let state = Core.initialState({ hidden: document.hidden, systemReducedMotion: preference.matches });
  let assets = new Map();
  let reviewSet = "keyposes";
  let selectedScript = "response";
  let scale = 1;
  let background = "light";
  let guides = true;
  let loading = false;
  let loadSequence = 0;
  let raf = null;
  let origin = 0;
  let offset = 0;
  let observedElapsedMs = 0;
  let eventCount = 0;
  const events = [];
  const pendingBatches = new Map();
  const downloadUrls = new Set();
  const beganAt = performance.now();
  const phaseLabels = { static: "静态", enter: "进入切镜", hold: "主姿势停留", exit: "退出切镜 / 停留", complete: "本轮完成", reach: "空手伸手", receive: "低位接书", lift: "抬起闭书", open: "打开书页", close: "收拢书页", closed: "合书保持", lower: "低位放书", release: "空手松手", approach: "接近留隙", touch: "首次触碰", grip: "握合遮边", "lower-hands": "双手下降", "open-hand": "松开托手", "last-touch": "末指离边", "boundary-in": "下沿入场", "boundary-out": "下沿离场", read: "低头阅读", "idle-return": "回到待机", "hand-return": "空手半收", "palm-bridge": "闭书入掌桥接", "turn-grip": "转书与握脊" };
  const rounded = value => Math.round(value * 1000) / 1000;

  function record(type, detail = {}) {
    eventCount += 1;
    events.push({ index: eventCount, atMs: rounded(performance.now() - beganAt), type, reviewSet, run: state.run, scriptId: state.scriptId, pose: state.pose, phase: state.phase, phaseIndex: state.phaseIndex, status: state.status, timelineElapsedMs: rounded(state.elapsedMs), observedElapsedMs: rounded(observedElapsedMs), ...detail });
    if (events.length > 250) events.shift();
  }
  function stopScheduler() {
    if (raf !== null) cancelAnimationFrame(raf);
    raf = null;
  }
  function synchronize(now = performance.now()) {
    if (state.status !== "playing") return;
    observedElapsedMs = offset + now - origin;
    const previous = state;
    state = Core.transition(state, { type: "tick", run: state.run, elapsedMs: observedElapsedMs });
    if (state.status !== "playing") stopScheduler();
    if (state.phaseIndex !== previous.phaseIndex || state.phase !== previous.phase || state.pose !== previous.pose || state.status !== previous.status) record("phase");
  }
  function schedule() {
    if (raf !== null || state.status !== "playing") return;
    const run = state.run;
    raf = requestAnimationFrame(now => {
      raf = null;
      if (run !== state.run || state.status !== "playing") return;
      synchronize(now);
      schedule();
      render();
    });
  }
  function dispatch(event) {
    synchronize();
    stopScheduler();
    const previousReviewSet = reviewSet;
    state = Core.transition(state, event);
    if (event.type === "review-set") {
      reviewSet = event.reviewSet;
      selectedScript = Core.getReviewSet(reviewSet).scriptIds[0];
      renderReviewSet();
    }
    if (["play", "stop", "pose", "script", "review-set"].includes(event.type)) observedElapsedMs = state.elapsedMs;
    if (state.status === "playing") {
      origin = performance.now();
      offset = state.elapsedMs;
      schedule();
    }
    record(event.type, event.type === "reduce" || event.type === "hidden" ? { value: Boolean(event.value), source: event.source || null } : event.type === "review-set" ? { previousReviewSet } : {});
    render();
  }
  function hasScriptAssets(id) {
    return Core.requiredPoseIds(id).every(pose => assets.has(pose));
  }
  function render() {
    const asset = assets.get(state.pose);
    const activeSet = Core.getReviewSet(reviewSet);
    canvas.style.width = 186 * scale + "px";
    canvas.style.height = 248 * scale + "px";
    canvas.dataset.background = background;
    canvas.dataset.status = state.status;
    canvas.dataset.pose = state.pose;
    canvas.dataset.phase = state.phase;
    canvas.dataset.run = String(state.run);
    canvas.dataset.reviewSet = reviewSet;
    canvas.dataset.schedulerActive = String(raf !== null);
    if (asset) {
      if (image !== asset.image) {
        asset.image.id = "poseImage";
        asset.image.className = "pose-image";
        image.replaceWith(asset.image);
        image = asset.image;
      }
      const frame = Fit.getArtworkFrame({ width: asset.width, height: asset.height, layout: "single", expression: "calm" });
      for (const key of ["left", "top", "width", "height"]) image.style[key] = frame.viewport[key] + "%";
      image.alt = state.pose + " · " + Core.ALL_POSES[state.pose] + "，完整静态原图";
      image.hidden = false;
    } else image.hidden = true;
    $("posePlaceholder").hidden = Boolean(asset);
    $("poseSafetyGuides").hidden = !guides;
    $("poseCanvasSize").textContent = 186 * scale + " × " + 248 * scale + " CSS px";
    $("poseLabel").textContent = state.pose + " · " + Core.ALL_POSES[state.pose];
    $("poseSourceName").textContent = asset ? asset.name + " · " + asset.width + " × " + asset.height + " px" : "此姿势尚未载入";
    $("poseSourceBadge").textContent = loading ? "正在核对新素材…" : activeSet.poseIds.filter(id => assets.has(id)).length + " / " + activeSet.poseIds.length + " 张已载入";
    $("posePhase").textContent = phaseLabels[state.phase];
    $("poseProgress").value = state.totalMs ? state.elapsedMs / state.totalMs : 0;
    $("poseElapsed").textContent = Math.round(state.elapsedMs) + " / " + state.totalMs + " ms";
    const statuses = { static: "静态检查，未运行分镜。", ready: "分镜已选定；点击播放才开始。", playing: "正在单次播放关键姿势切镜，无插值或自动循环。", paused: "已暂停在当前姿势和时间；点击恢复可接续。", stopped: "已停止并回到 " + state.resetPose + "；保持静止直到新的明确选择。", completed: "本轮完成，静态保持终态；没有活动播放调度器。", hidden: "旧分镜已因隐藏取消；恢复可见后保持静止。", reduced: "减少动态已取消播放；当前保持静态，关闭设置后仍不续播。", loading: "旧分镜已取消；核对新素材后仍保持静止。", cancelled: "旧分镜已取消。", pagehide: "页面已退出播放。" };
    $("poseStatus").textContent = statuses[state.status] || "静态检查。";
    $("playSequence").disabled = loading || Core.blocked(state) || state.status === "playing" || !hasScriptAssets(selectedScript);
    $("pauseSequence").disabled = state.status !== "playing";
    $("resumeSequence").disabled = loading || Core.blocked(state) || state.status !== "paused";
    $("stopSequence").disabled = !assets.has(state.resetPose);
    $("stopSequence").textContent = state.resetPose === "P00" ? "停止 · 回待机" : "停止 · 回 " + state.resetPose;
    $("exportPoseReview").disabled = loading;
    $("scriptSelect").disabled = loading;
    $("poseReviewSet").disabled = loading;
    $("poseSystemMotion").textContent = state.systemReducedMotion ? "系统减少动态已开启，优先于播放。" : "系统动态偏好：标准。";
    const selected = Core.getScript(selectedScript);
    $("poseScriptTiming").textContent = selected.segments.map(segment => segment.pose + " " + segment.durationMs + " ms").join(" → ") + "；共 " + selected.totalMs + " ms，终态 " + selected.finalPose + "。";
    const missing = Core.requiredPoseIds(selectedScript).filter(id => !assets.has(id));
    $("poseScriptMissing").textContent = missing.length ? "此分镜还需载入：" + missing.join("、") + "。可分批导入。" : "此分镜素材齐全；点击播放才开始。";
    document.querySelectorAll("[data-pose]").forEach(button => {
      if (button.tagName !== "BUTTON") return;
      button.disabled = loading || !assets.has(button.dataset.pose);
      button.setAttribute("aria-pressed", String(state.pose === button.dataset.pose));
    });
    for (const [attribute, value] of [["scale", scale], ["background", background]]) document.querySelectorAll("button[data-" + attribute + "]").forEach(button => button.setAttribute("aria-pressed", String(button.dataset[attribute] === String(value))));
  }
  function renderInventory() {
    $("poseInventory").replaceChildren(...Core.getReviewSet(reviewSet).poseIds.map(id => {
      const li = document.createElement("li");
      const asset = assets.get(id);
      li.textContent = id + " " + Core.ALL_POSES[id] + " · " + (asset ? asset.name + " · " + asset.width + "×" + asset.height : "未载入");
      if (asset && !asset.matchesCanvas) { li.className = "dimension-warning"; li.textContent += " · 与制作画布基线不同，尚不能记为统一画布通过"; }
      return li;
    }));
  }
  async function decodeAsset(file, urls) {
    const bytes = await file.arrayBuffer();
    const signature = new Uint8Array(bytes, 0, Math.min(8, bytes.byteLength));
    if ([137, 80, 78, 71, 13, 10, 26, 10].some((value, index) => signature[index] !== value)) throw new Error(file.name + " 不是有效 PNG 文件。");
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const sha256 = [...new Uint8Array(digest)].map(value => value.toString(16).padStart(2, "0")).join("");
    const url = URL.createObjectURL(file);
    urls.add(url);
    const decoded = new Image();
    decoded.src = url;
    await decoded.decode();
    return { id: Core.poseIdFromName(file.name), name: file.name, bytes: file.size, sha256, width: decoded.naturalWidth, height: decoded.naturalHeight, matchesCanvas: decoded.naturalWidth === Core.CANVAS.width && decoded.naturalHeight === Core.CANVAS.height, url, image: decoded };
  }
  async function loadFiles(files) {
    if (!files.length) return;
    // Every nonempty selection supersedes previous pending work, even if its
    // metadata fails validation. An older batch must not commit behind an error.
    const sequence = ++loadSequence;
    const urls = new Set();
    pendingBatches.set(sequence, urls);
    loading = true;
    $("poseImportError").hidden = true;
    dispatch({ type: "cancel", reason: "loading" });
    try {
      const ids = new Set();
      for (const file of files) {
        const problem = Core.validatePoseFile(file);
        const id = Core.poseIdFromName(file.name);
        if (problem) throw new Error(problem);
        if (ids.has(id)) throw new Error("同一批次有重复姿势 " + id + "，请仅选择一个版本。");
        ids.add(id);
      }
      const results = await Promise.allSettled(files.map(file => decodeAsset(file, urls)));
      if (sequence !== loadSequence) return;
      const failed = results.find(result => result.status === "rejected");
      if (failed) throw failed.reason;
      const next = new Map(assets);
      const replaced = [];
      for (const result of results) {
        const asset = result.value;
        if (next.has(asset.id)) replaced.push(next.get(asset.id).url);
        next.set(asset.id, asset);
      }
      assets = next;
      urls.clear(); // Ownership transferred to the active asset collection.
      renderInventory();
      record("assets-committed", { sources: results.map(result => ({ pose: result.value.id, sha256: result.value.sha256 })) });
      render();
      replaced.forEach(url => URL.revokeObjectURL(url));
    } catch (error) {
      if (sequence === loadSequence) {
        $("poseImportError").textContent = "载入失败，保留此前已确认素材：" + error.message;
        $("poseImportError").hidden = false;
        record("assets-failed", { error: error.message });
      }
    } finally {
      urls.forEach(url => URL.revokeObjectURL(url));
      pendingBatches.delete(sequence);
      if (sequence === loadSequence) {
        loading = false;
        if (state.status === "loading") state = Core.transition(state, { type: "cancel", reason: "static" });
        render();
      }
    }
  }
  function renderReviewSet() {
    const selected = Core.getReviewSet(reviewSet);
    $("poseScope").textContent = selected.description;
    $("poseInputTitle").textContent = "载入原图 · " + selected.poseIds.length + " 张";
    $("poseChoices").replaceChildren(...selected.poseIds.map(id => {
      const button = document.createElement("button");
      button.type = "button"; button.className = "choice"; button.dataset.pose = id; button.textContent = id + " " + Core.ALL_POSES[id];
      button.addEventListener("click", () => dispatch({ type: "pose", pose: id }));
      return button;
    }));
    $("scriptSelect").replaceChildren(...selected.scriptIds.map(id => {
      const option = document.createElement("option"); option.value = id; option.textContent = Core.getScript(id).label; return option;
    }));
    $("scriptSelect").value = selectedScript;
    renderInventory();
  }
  for (const [id, selected] of Object.entries(Core.REVIEW_SETS)) { const option = document.createElement("option"); option.value = id; option.textContent = selected.label; $("poseReviewSet").append(option); }
  $("poseReviewSet").addEventListener("change", event => {
    // Synchronize the old group before atomically cancelling and choosing the new group's static reset.
    dispatch({ type: "review-set", reviewSet: event.target.value });
  });
  $("poseFiles").addEventListener("change", event => { const files = Array.from(event.target.files); event.target.value = ""; loadFiles(files); });
  $("scriptSelect").addEventListener("change", event => { selectedScript = event.target.value; dispatch({ type: "script", scriptId: selectedScript }); });
  $("playSequence").addEventListener("click", () => dispatch({ type: "play", scriptId: selectedScript }));
  $("pauseSequence").addEventListener("click", () => dispatch({ type: "pause" }));
  $("resumeSequence").addEventListener("click", () => dispatch({ type: "resume" }));
  $("stopSequence").addEventListener("click", () => dispatch({ type: "stop" }));
  $("poseReduceMotion").addEventListener("change", event => dispatch({ type: "reduce", source: "user", value: event.target.checked }));
  $("poseGuides").addEventListener("change", event => { guides = event.target.checked; record("guides", { visible: guides }); render(); });
  for (const attribute of ["scale", "background"]) document.querySelectorAll("button[data-" + attribute + "]").forEach(button => button.addEventListener("click", () => { if (attribute === "scale") scale = Number(button.dataset.scale); else background = button.dataset.background; record(attribute, { value: button.dataset[attribute] }); render(); }));
  document.addEventListener("visibilitychange", () => dispatch({ type: "hidden", value: document.hidden }));
  const mediaChanged = event => dispatch({ type: "reduce", source: "system", value: event.matches });
  if (preference.addEventListener) preference.addEventListener("change", mediaChanged); else preference.addListener(mediaChanged);
  function releaseDownloads() {
    downloadUrls.forEach(url => URL.revokeObjectURL(url));
    downloadUrls.clear();
  }
  $("clearPoseFiles").addEventListener("click", () => {
    loadSequence += 1;
    pendingBatches.forEach(urls => urls.forEach(url => URL.revokeObjectURL(url)));
    assets.forEach(asset => URL.revokeObjectURL(asset.url));
    releaseDownloads();
    assets = new Map(); loading = false;
    image.removeAttribute("src");
    $("poseImportError").hidden = true;
    dispatch({ type: "stop" }); renderInventory();
  });
  $("exportPoseReview").addEventListener("click", () => {
    const commit = $("poseSourceCommit").value.trim();
    if (commit && !/^[0-9a-f]{40}$/i.test(commit)) { $("poseExportStatus").textContent = "源码 SHA 须为完整 40 位十六进制，或留空。"; return; }
    synchronize(); render(); record("export");
    const asset = assets.get(state.pose);
    const report = {
      schemaVersion: 1, previewVersion: "pose-0.8", kind: "key-pose-animatic", timestamp: new Date().toISOString(), visualStatus: "pending",
      sourceCommit: commit || null, sourceCommitProvenance: commit ? "reviewer-supplied; not verified by this page" : "not provided",
      scope: Core.getReviewSet(reviewSet).scope + " No native binding or model acceptance.",
      reviewSet: { id: reviewSet, label: Core.getReviewSet(reviewSet).label, poseIds: Core.getReviewSet(reviewSet).poseIds, loadedPoseIds: Core.getReviewSet(reviewSet).poseIds.filter(id => assets.has(id)), scriptIds: Core.getReviewSet(reviewSet).scriptIds, resetPose: Core.getReviewSet(reviewSet).resetPose || "P00", reducedEntryPose: Core.getReviewSet(reviewSet).reducedEntryPose || "P00" },
      canvas: { expectedSourceSize: Core.CANVAS, cssSize: { width: 186 * scale, height: 248 * scale }, scale, unit: "CSS px", fit: "contain", background, guides, footAnchor: { x: .5, y: .92 }, safeArea: { left: .04, top: .04, right: .96, bottom: .96 } },
      sources: Array.from(assets.values()).map(({ id, name, bytes, sha256, width, height, matchesCanvas }) => ({ pose: id, name, bytes, sha256, width, height, matchesCanvas })),
      currentSource: asset ? { pose: state.pose, name: asset.name, sha256: asset.sha256, sourceRect: { x: 0, y: 0, width: asset.width, height: asset.height } } : null,
      selectedScript, script: Core.getScript(selectedScript), requiredPoseIds: Core.requiredPoseIds(selectedScript), missingPoseIds: Core.requiredPoseIds(selectedScript).filter(id => !assets.has(id)), playback: { ...state, observedElapsedMs: rounded(observedElapsedMs), schedulerActive: raf !== null, loop: false },
      playbackPolicy: { resetPose: state.resetPose, naturalFinalPose: Core.getScript(selectedScript).finalPose, reducedMotionFallback: Core.getScript(selectedScript).fallback, stopUsesPlaybackSnapshot: false, hiddenBehavior: "cancel-and-keep-current-pose", automaticResume: false, loop: false },
      events: { total: eventCount, dropped: eventCount - events.length, entries: events.slice() }, environment: { userAgent: navigator.userAgent, dpr: window.devicePixelRatio, pageProtocol: location.protocol }
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(report, null, 2) + "\n"], { type: "application/json" }));
    downloadUrls.add(url);
    const link = document.createElement("a"); link.href = url; link.download = "qiguang-pose-review-" + report.timestamp.replace(/[:.]/g, "-") + ".json";
    document.body.append(link); link.click(); link.remove();
    // Revoke previous downloads; keep this one alive until the next export, clear, or page exit.
    for (const old of downloadUrls) if (old !== url) { URL.revokeObjectURL(old); downloadUrls.delete(old); }
    $("poseExportStatus").textContent = "已导出原图摘要、当前画面和最近 " + events.length + " 条控制事件；目视状态仍为 pending。";
  });
  window.addEventListener("pagehide", event => {
    dispatch({ type: "cancel", reason: "pagehide" });
    if (event.persisted) return;
    loadSequence += 1;
    pendingBatches.forEach(urls => urls.forEach(url => URL.revokeObjectURL(url)));
    assets.forEach(asset => URL.revokeObjectURL(asset.url));
    releaseDownloads();
  });
  renderReviewSet(); render(); record("initial");
})();
