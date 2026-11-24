(() => {
  "use strict";

  const Core = window.AvatarPreviewCore;
  const { LABELS, EXPRESSION_IDS } = Core;
  const $ = (id) => document.getElementById(id);
  const canvas = $("previewCanvas");
  const actor = $("actor");
  const avatar = $("avatar");
  const artworkImage = $("artworkImage");
  const artworkViewport = $("artworkViewport");
  const motionPreference = window.matchMedia("(prefers-reduced-motion: reduce)");
  const motionDurations = { idle: 3.2, work: 2.2, wait: 3.4, walk: 1.2, read: 3, rest: 3.6 };
  const state = {
    expression: "smile",
    motion: "idle",
    outfit: "base",
    scale: 1,
    background: "light",
    guides: true,
    loop: true,
    playRequested: false,
    userReducedMotion: false,
    systemReducedMotion: motionPreference.matches,
    hidden: document.hidden,
    assetLoading: false,
    error: ""
  };

  const geometryAsset = {
    id: "geometry", kind: "geometry", name: "empty-stage", label: "空白检查舞台",
    status: "未导入角色素材", layout: "single", naturalWidth: 300, naturalHeight: 400
  };
  let currentAsset = geometryAsset;
  let importedAsset = null;
  let pendingAsset = null;
  let loadSequence = 0;
  const pendingBlobUrls = new Set();

  // Optional source-only configuration. Remote URLs and embedded image data are not loaded.
  const configuredAssets = [];
  const configuredIds = new Set();
  for (const item of Array.isArray(window.UAETHERIA_ARTWORKS) ? window.UAETHERIA_ARTWORKS : []) {
    if (!item || typeof item.id !== "string" || typeof item.label !== "string" || typeof item.src !== "string") continue;
    const src = item.src.trim();
    if (!item.id || configuredIds.has(item.id) || /^(?:[a-z][a-z0-9+.-]*:|[\\/])/i.test(src)) continue;
    if (!/\.(png|webp|jpe?g)$/i.test(src) || src.includes("\\")) continue;
    if (item.layout !== "single" && item.layout !== "sheet-4x2") continue;
    configuredIds.add(item.id);
    configuredAssets.push({
      id: "configured:" + item.id,
      kind: "configured",
      label: item.label,
      name: src.split("/").pop(),
      src,
      layout: item.layout,
      status: typeof item.status === "string" ? item.status : "候选图稿"
    });
  }

  const faces = {
    smile: { mouth: "M140 155 Q150 164 160 155", brows: "M108 113 Q119 108 130 113 M170 113 Q181 108 192 113", blush: .28 },
    calm: { mouth: "M142 157 Q150 159 158 157", brows: "M108 113 L130 112 M170 112 L192 113", blush: .12 },
    surprise: { mouth: "M145 153 C145 145 155 145 155 153 C155 164 145 164 145 153 Z", brows: "M108 108 Q119 101 130 108 M170 108 Q181 101 192 108", blush: .15, fill: "#b77770" },
    shy: { mouth: "M142 157 Q150 163 158 157", brows: "M108 111 Q119 108 130 114 M170 114 Q181 108 192 111", blush: .64 },
    pout: { mouth: "M143 158 Q148 153 150 158 Q153 161 157 156", brows: "M108 111 L130 115 M170 115 L192 111", blush: .4, puffed: true },
    laugh: { mouth: "M139 153 Q150 158 161 153 Q157 169 150 168 Q143 169 139 153 Z", brows: "M108 112 Q119 106 130 112 M170 112 Q181 106 192 112", blush: .43, closed: true, fill: "#b77770" },
    serious: { mouth: "M141 159 L159 159", brows: "M108 109 L130 116 M170 116 L192 109", blush: .08 },
    sad: { mouth: "M140 161 Q150 151 160 161", brows: "M108 115 Q119 114 130 106 M170 106 Q181 114 192 115", blush: .2 }
  };

  function updateArtworkOptions() {
    const entries = [geometryAsset, ...configuredAssets];
    const local = pendingAsset?.kind === "local-import" ? pendingAsset : importedAsset;
    if (local) entries.push(local);
    $("artworkSelect").replaceChildren(...entries.map((asset) => {
      const option = document.createElement("option");
      option.value = asset.id;
      option.textContent = asset.kind === "geometry" ? "空白检查舞台（不显示角色图）" : (asset.kind === "local-import" ? "本地导入 · " : "候选图稿 · ") + asset.label;
      return option;
    }));
  }

  function setChoices(attribute, value, disabled = false) {
    document.querySelectorAll("button[data-" + attribute + "]").forEach((button) => {
      const selected = !disabled && button.dataset[attribute] === String(value);
      button.setAttribute("aria-pressed", String(selected));
      button.classList.toggle("active", selected);
      button.disabled = disabled;
    });
  }

  function renderFace() {
    const face = faces[state.expression];
    // SVG className is an SVGAnimatedString; assign attributes instead of that property.
    avatar.setAttribute("class", "avatar outfit-" + state.outfit + " expression-" + state.expression);
    avatar.setAttribute("aria-label", "栖光几何测试稿，" + LABELS.expression[state.expression] + "；非正式原画");
    $("mouth").setAttribute("d", face.mouth);
    $("mouth").setAttribute("fill", face.fill || "none");
    $("brows").setAttribute("d", face.brows);
    $("eyeOpen").style.display = face.closed ? "none" : "";
    $("eyeClosed").style.display = face.closed ? "" : "none";
    $("cheeks").setAttribute("opacity", String(face.blush));
    $("poutCheeks").style.display = face.puffed ? "" : "none";
  }

  function getCurrentFrame() {
    if (currentAsset.kind === "geometry") return null;
    return Core.getArtworkFrame({ width: currentAsset.naturalWidth, height: currentAsset.naturalHeight, layout: currentAsset.layout, expression: state.expression });
  }

  function renderArtwork() {
    const frame = getCurrentFrame();
    if (!frame) return;
    for (const key of ["left", "top", "width", "height"]) artworkViewport.style[key] = frame.viewport[key] + "%";
    artworkImage.style.width = frame.columns * 100 + "%";
    artworkImage.style.height = frame.rows * 100 + "%";
    artworkImage.style.left = -frame.column * 100 + "%";
    artworkImage.style.top = -frame.row * 100 + "%";
    artworkViewport.dataset.frameIndex = String(frame.index);
    artworkImage.alt = currentAsset.label + (currentAsset.layout === "sheet-4x2" ? "，" + LABELS.expression[state.expression] : "，固定原图");
  }

  function render() {
    const geometry = currentAsset.kind === "geometry";
    const hasExpressions = !geometry && currentAsset.layout === "sheet-4x2";
    const playback = Core.getPlaybackState(state);
    canvas.style.width = 186 * state.scale + "px";
    canvas.style.height = 248 * state.scale + "px";
    canvas.dataset.background = state.background;
    canvas.dataset.motion = state.motion;
    canvas.dataset.playing = String(playback.playing);
    canvas.dataset.playbackReason = playback.reason;
    actor.style.setProperty("--motion-duration", motionDurations[state.motion] + "s");
    actor.style.setProperty("--motion-iterations", state.loop ? "infinite" : "1");
    actor.hidden = geometry || state.assetLoading;
    avatar.style.display = "none";
    artworkViewport.hidden = geometry;
    $("emptyPlaceholder").hidden = !geometry || state.assetLoading;
    $("assetPlaceholder").hidden = !state.assetLoading;
    $("safetyGuides").hidden = !state.guides;
    $("canvasSize").textContent = 186 * state.scale + " × " + 248 * state.scale + " CSS px";
    $("scaleValue").textContent = state.scale + "×";
    $("sourceBadge").textContent = geometry ? "未载入素材" : currentAsset.kind === "local-import" ? "本地候选图稿" : currentAsset.status;
    $("expressionLabel").textContent = geometry ? "未载入素材" : hasExpressions ? LABELS.expression[state.expression] : "固定原图";
    $("stageMeta").textContent = geometry ? "导入正式素材后开始检查" : currentAsset.label + " · " + (currentAsset.layout === "sheet-4x2" ? "4 × 2 表情板" : "单图等比预览");
    $("motionLabel").textContent = geometry ? "未载入素材" : LABELS.motion[state.motion] + " · 图片位移演示";
    $("expressionHelp").textContent = geometry ? "尚未载入角色素材；导入官方表情板后可逐格检查。" : hasExpressions ? "表情板顺序与按钮一致：从左到右，先上后下。" : "单图仅显示原图；导入 4 × 2 表情板后可切换八种表情。";
    $("outfitGroup").hidden = true;
    $("artworkSelect").value = pendingAsset ? pendingAsset.id : currentAsset.id;
    $("layoutSelect").value = currentAsset.layout;
    $("layoutSelect").disabled = currentAsset.kind !== "local-import" || state.assetLoading;
    $("clearImport").hidden = !importedAsset && pendingAsset?.kind !== "local-import";
    $("importError").textContent = state.error;
    $("importError").hidden = !state.error;
    $("assetNotice").textContent = state.assetLoading ? "正在载入素材…" : geometry
      ? "当前为空白舞台，不显示自制角色；请导入项目正式素材进行检查。"
      : currentAsset.name + " · " + currentAsset.naturalWidth + " × " + currentAsset.naturalHeight + " px · " + currentAsset.status;

    const playbackText = {
      "system-reduced": "系统已要求减少动态，当前保持静态；系统偏好优先。",
      "user-reduced": "已开启手动减少动态，当前保持静态。",
      hidden: "页面不可见，演出已暂停。",
      loading: "正在载入素材，演出暂缓。",
      stopped: "静态检查 · 按播放查看演出示意。",
      playing: "正在" + (state.loop ? "循环" : "单次") + "播放「" + LABELS.motion[state.motion] + "」几何演出示意。"
    };
    $("playbackStatus").textContent = playbackText[playback.reason];
    $("playMotion").setAttribute("aria-pressed", String(playback.playing));
    $("playMotion").disabled = geometry || playback.playing || state.systemReducedMotion || state.userReducedMotion || state.assetLoading || state.hidden;
    $("stopMotion").disabled = !state.playRequested;
    $("systemMotionStatus").textContent = state.systemReducedMotion ? "系统动态偏好：减少动态（优先于播放设置）" : "系统动态偏好：标准";
    $("exportReview").disabled = state.assetLoading;
    setChoices("expression", state.expression, !hasExpressions || state.assetLoading);
    setChoices("motion", state.motion, geometry);
    setChoices("outfit", state.outfit, true);
    setChoices("scale", state.scale);
    setChoices("background", state.background);
    renderFace();
    renderArtwork();
  }

  function cancelPendingLoad() {
    loadSequence += 1;
    pendingAsset = null;
    state.assetLoading = false;
    for (const url of pendingBlobUrls) URL.revokeObjectURL(url);
    pendingBlobUrls.clear();
  }

  function readImage(src) {
    return new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve({ naturalWidth: image.naturalWidth, naturalHeight: image.naturalHeight });
      image.onerror = () => reject(new Error("浏览器无法解码这张图片。"));
      image.src = src;
    });
  }

  async function activateAsset(asset) {
    const sequence = ++loadSequence;
    state.error = "";
    if (asset.kind === "geometry") {
      currentAsset = geometryAsset;
      pendingAsset = null;
      state.assetLoading = false;
      artworkImage.removeAttribute("src");
      updateArtworkOptions();
      render();
      return;
    }
    pendingAsset = asset;
    state.assetLoading = true;
    updateArtworkOptions();
    render();
    try {
      const dimensions = await readImage(asset.src);
      if (sequence !== loadSequence) return;
      Core.getArtworkFrame({ width: dimensions.naturalWidth, height: dimensions.naturalHeight, layout: asset.layout, expression: state.expression });
      const loaded = { ...asset, ...dimensions };
      if (asset.kind === "local-import") {
        if (importedAsset && importedAsset.src !== asset.src) URL.revokeObjectURL(importedAsset.src);
        importedAsset = loaded;
        pendingBlobUrls.delete(asset.src);
      }
      currentAsset = loaded;
      artworkImage.src = loaded.src;
    } catch (error) {
      if (sequence !== loadSequence) return;
      state.error = "载入失败：" + error.message;
      if (pendingBlobUrls.delete(asset.src)) URL.revokeObjectURL(asset.src);
    } finally {
      if (sequence === loadSequence) {
        pendingAsset = null;
        state.assetLoading = false;
        updateArtworkOptions();
        render();
      }
    }
  }

  for (const [containerId, attribute] of [["expressions", "expression"], ["motions", "motion"], ["outfits", "outfit"], ["backgrounds", "background"]]) {
    $(containerId).addEventListener("click", (event) => {
      const button = event.target.closest("button[data-" + attribute + "]");
      if (!button || button.disabled) return;
      state[attribute] = button.dataset[attribute];
      render();
    });
  }
  document.querySelectorAll("button[data-scale]").forEach((button) => button.addEventListener("click", () => {
    state.scale = Number(button.dataset.scale);
    render();
  }));
  $("safeArea").addEventListener("change", (event) => { state.guides = event.target.checked; render(); });
  $("reduceMotion").addEventListener("change", (event) => { state.userReducedMotion = event.target.checked; render(); });
  $("loopMotion").addEventListener("change", (event) => { state.loop = event.target.checked; render(); });
  $("playMotion").addEventListener("click", () => { state.playRequested = true; render(); });
  $("stopMotion").addEventListener("click", () => { state.playRequested = false; render(); });
  actor.addEventListener("animationend", (event) => {
    if (event.target !== actor || state.loop || !Core.getPlaybackState(state).playing) return;
    state.playRequested = false;
    render();
  });
  document.addEventListener("visibilitychange", () => { state.hidden = document.hidden; render(); });
  const updateSystemMotion = (event) => { state.systemReducedMotion = event.matches; render(); };
  if (motionPreference.addEventListener) motionPreference.addEventListener("change", updateSystemMotion);
  else motionPreference.addListener(updateSystemMotion);

  $("artworkSelect").addEventListener("change", (event) => {
    const asset = [geometryAsset, ...configuredAssets, importedAsset].find((candidate) => candidate && candidate.id === event.target.value);
    if (!asset) return;
    cancelPendingLoad();
    activateAsset(asset);
  });
  $("artworkFile").addEventListener("change", (event) => {
    const file = event.target.files[0];
    if (!file) return;
    const error = Core.validateImportFile(file);
    event.target.value = ""; // Allow importing the same filename after editing it externally.
    if (error) { state.error = error; render(); return; }
    cancelPendingLoad();
    const src = URL.createObjectURL(file);
    pendingBlobUrls.add(src);
    activateAsset({ id: "local-import", kind: "local-import", name: file.name, label: file.name, src, layout: "single", status: "本地候选图稿 · 未作生产验收" });
  });
  $("layoutSelect").addEventListener("change", (event) => {
    if (currentAsset.kind !== "local-import" || state.assetLoading) return;
    const layout = event.target.value;
    try {
      Core.getArtworkFrame({ width: currentAsset.naturalWidth, height: currentAsset.naturalHeight, layout, expression: state.expression });
      currentAsset = { ...currentAsset, layout };
      importedAsset = currentAsset;
      state.error = "";
    } catch (error) {
      state.error = error.message;
    }
    render();
  });
  $("clearImport").addEventListener("click", () => {
    cancelPendingLoad();
    if (importedAsset) URL.revokeObjectURL(importedAsset.src);
    importedAsset = null;
    activateAsset(geometryAsset);
  });

  $("exportReview").addEventListener("click", () => {
    const playback = Core.getPlaybackState(state);
    const frame = getCurrentFrame();
    const geometry = currentAsset.kind === "geometry";
    const timestamp = new Date().toISOString();
    const record = {
      schemaVersion: 1,
      previewVersion: "0.2",
      timestamp,
      canvas: { aspectRatio: "3:4", baseCssSize: { width: 186, height: 248 }, cssSize: { width: 186 * state.scale, height: 248 * state.scale }, scale: state.scale, unit: "CSS px", macOSWindowAcceptance: false },
      background: state.background,
      guides: { visible: state.guides, safeArea: { left: .04, top: .04, right: .96, bottom: .96 }, footAnchor: { x: .5, y: .92 } },
      expression: !geometry && currentAsset.layout === "sheet-4x2" ? state.expression : null,
      motion: { id: state.motion, kind: geometry ? "not-applicable" : "css-image-position-demonstration" },
      outfit: null,
      playback: { requested: state.playRequested, playing: playback.playing, reason: playback.reason, loop: state.loop, visibility: state.hidden ? "hidden" : "visible" },
      reducedMotion: { user: state.userReducedMotion, system: state.systemReducedMotion, effective: state.userReducedMotion || state.systemReducedMotion },
      source: { kind: currentAsset.kind, name: currentAsset.name, label: currentAsset.label, status: currentAsset.status, layout: currentAsset.layout, naturalSize: { width: currentAsset.naturalWidth, height: currentAsset.naturalHeight }, frame: frame ? frame.sourceRect : null, fit: "contain", expressionOrder: currentAsset.layout === "sheet-4x2" ? EXPRESSION_IDS : null }
    };
    const url = URL.createObjectURL(new Blob([JSON.stringify(record, null, 2) + "\n"], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "avatar-art-review-" + timestamp.replace(/[:.]/g, "-") + ".json";
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    $("exportStatus").textContent = "已导出当前检查设置；记录不包含图片内容。";
  });

  window.addEventListener("pagehide", (event) => {
    if (event.persisted) return;
    for (const url of pendingBlobUrls) URL.revokeObjectURL(url);
    if (importedAsset) URL.revokeObjectURL(importedAsset.src);
  });
  updateArtworkOptions();
  render();
  if (configuredAssets.length) activateAsset(configuredAssets[0]);
})();
