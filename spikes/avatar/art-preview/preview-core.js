(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.AvatarPreviewCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  const EXPRESSION_IDS = Object.freeze(["smile", "calm", "surprise", "shy", "pout", "laugh", "serious", "sad"]);
  const MAX_FILE_BYTES = 20 * 1024 * 1024;
  const LABELS = Object.freeze({
    expression: Object.freeze({ smile: "自然微笑", calm: "平静", surprise: "惊讶", shy: "害羞", pout: "鼓腮", laugh: "闭眼轻笑", serious: "认真", sad: "委屈" }),
    motion: Object.freeze({ idle: "待机", work: "工作", wait: "等待", walk: "行走", read: "阅读", rest: "休闲" }),
    outfit: Object.freeze({ base: "基础配色", work: "工作配色", casual: "休闲配色" }),
    background: Object.freeze({ light: "浅色", dark: "深色", gray: "中灰", checker: "棋盘" })
  });

  function getPlaybackState(state) {
    if (state.systemReducedMotion) return { playing: false, reason: "system-reduced" };
    if (state.userReducedMotion) return { playing: false, reason: "user-reduced" };
    if (state.hidden) return { playing: false, reason: "hidden" };
    if (state.assetLoading) return { playing: false, reason: "loading" };
    return state.playRequested ? { playing: true, reason: "playing" } : { playing: false, reason: "stopped" };
  }

  // A full source cell is fitted into the 3:4 canvas. Transparent padding stays intact.
  function getArtworkFrame({ width, height, layout, expression }) {
    if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0) {
      throw new RangeError("素材宽高必须为正整数。");
    }
    if (layout !== "single" && layout !== "sheet-4x2") throw new RangeError("不支持此素材布局。");
    if (!EXPRESSION_IDS.includes(expression)) throw new RangeError("不支持此表情。");
    const columns = layout === "sheet-4x2" ? 4 : 1;
    const rows = layout === "sheet-4x2" ? 2 : 1;
    if (width % columns !== 0 || height % rows !== 0) {
      throw new RangeError("4 × 2 表情板的宽度须能被 4 整除，高度须能被 2 整除。");
    }
    const index = layout === "single" ? 0 : EXPRESSION_IDS.indexOf(expression);
    const column = index % columns;
    const row = Math.floor(index / columns);
    const cellWidth = width / columns;
    const cellHeight = height / rows;
    const fit = Math.min(3 / cellWidth, 4 / cellHeight);
    const viewportWidth = cellWidth * fit / 3 * 100;
    const viewportHeight = cellHeight * fit / 4 * 100;
    return {
      columns, rows, index, column, row,
      sourceRect: { x: column * cellWidth, y: row * cellHeight, width: cellWidth, height: cellHeight },
      viewport: { left: (100 - viewportWidth) / 2, top: (100 - viewportHeight) / 2, width: viewportWidth, height: viewportHeight }
    };
  }

  function validateImportFile(file) {
    if (!file) return "请选择本地图片。";
    const acceptedTypes = ["image/png", "image/webp", "image/jpeg"];
    const acceptedExtension = /\.(png|webp|jpe?g)$/i.test(file.name || "");
    if ((file.type && !acceptedTypes.includes(file.type)) || !acceptedExtension) return "仅支持 PNG、WebP 或 JPEG 图片。";
    if (!Number.isFinite(file.size) || file.size <= 0) return "图片文件为空，无法预览。";
    if (file.size > MAX_FILE_BYTES) return "图片超过 20 MiB，请导入较小的检查稿。";
    return null;
  }

  return Object.freeze({ EXPRESSION_IDS, LABELS, MAX_FILE_BYTES, getPlaybackState, getArtworkFrame, validateImportFile });
});
