(function (root, factory) {
  "use strict";
  const reference = typeof module === "object" && module.exports
    ? require("./studio-reference.js") : root.AppearanceStudioReference;
  const api = factory(reference);
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.AppearanceStudioCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function (reference) {
  "use strict";

  const MAX_PNG_BYTES = 20 * 1024 * 1024;
  const MAX_MANIFEST_BYTES = 2 * 1024 * 1024;
  const MAX_BUNDLE_BYTES = 128 * 1024 * 1024;
  const BLOCKED = new Set(["unsupported", "missing", "restricted"]);

  class StudioError extends Error {
    constructor(code, message) { super(message); this.name = "StudioError"; this.code = code; }
  }
  function requireValue(value, code, message) {
    if (!value) throw new StudioError(code, message);
  }
  function object(value) { return value !== null && typeof value === "object" && !Array.isArray(value); }
  function canonical(value) {
    if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
    if (object(value)) return "{" + Object.keys(value).sort().map(key => JSON.stringify(key) + ":" + canonical(value[key])).join(",") + "}";
    return JSON.stringify(value);
  }
  function equal(a, b) { return canonical(a) === canonical(b); }
  function integer(value, maximum) { return Number.isSafeInteger(value) && value > 0 && value <= maximum; }

  function manifestJson(data) {
    let text, value;
    try {
      text = new TextDecoder("utf-8", { fatal: true }).decode(data);
      value = JSON.parse(text);
    } catch (_) { throw new StudioError("manifest-json", "sample.json 不是有效的 UTF-8 JSON。"); }
    // JSON.parse keeps only the last duplicate field. The W06 input contract
    // rejects duplicates, so check each object before trusting that result.
    const stack = [];
    for (const token of text.match(/"(?:\\.|[^"\\])*"|[{}\[\]:,]/g) || []) {
      if (token === "{" || token === "[") stack.push({ object: token === "{", key: true, keys: new Set() });
      else if (token === "}" || token === "]") stack.pop();
      else if (token === ",") { if (stack.length) stack[stack.length - 1].key = true; }
      else if (token[0] === '"' && stack.length) {
        const top = stack[stack.length - 1];
        if (top.object && top.key) {
          const key = JSON.parse(token);
          requireValue(!top.keys.has(key), "manifest-json", "sample.json 含重复字段。");
          top.keys.add(key); top.key = false;
        }
      }
    }
    return value;
  }

  function verifyOriginalIntake(intake) {
    const routes = reference.provenance.semantic_routes;
    const expectedById = Object.fromEntries(Object.entries(routes).map(([route, id]) => [id, reference.assets[route]]));
    requireValue(object(intake) && intake.status === "verified" && intake.required_missing === 0
      && intake.semantic_assets === 43 && intake.required_semantic_assets === 43 && intake.unique_sha256 === 42
      && equal(intake.counts, { verified: 43, missing: 0, mismatch: 0, conflict: 0 })
      && integer(intake.roots_supplied, Number.MAX_SAFE_INTEGER)
      && Array.isArray(intake.results) && intake.results.length === 43,
    "intake", "原件样本缺少完整的 W06 核验回执。");
    const seen = new Set(), read = new Set();
    for (const record of intake.results) {
      const expected = object(record) && expectedById[record.id];
      requireValue(expected && !seen.has(record.id) && record.required === true && record.status === "verified"
        && equal(record.expected, { bytes: expected.bytes, sha256: expected.sha256 })
        && Array.isArray(record.matches) && record.matches.length,
      "intake", "原件样本的语义对象回执不完整。");
      seen.add(record.id);
      for (const match of record.matches) {
        requireValue(object(match) && integer(match.root, intake.roots_supplied) && match.status === "read"
          && reference.sourceFilesBySha256[expected.sha256].includes(match.filename)
          && match.bytes === expected.bytes && match.sha256 === expected.sha256,
        "intake", "原件样本的来源文件回执与登记不同。");
        read.add(`${match.root}:${match.filename}`);
      }
    }
    requireValue(seen.size === 43 && intake.files_read === read.size && intake.files_checked === read.size,
      "intake", "原件样本的文件核验计数不一致。");
  }

  async function bytes(file, maximum) {
    requireValue(file && typeof file.arrayBuffer === "function" && integer(file.size, maximum),
      "file-size", "文件为空、超过大小限制或无法读取。");
    let buffer;
    try { buffer = await file.arrayBuffer(); }
    catch (_) { throw new StudioError("file-read", "无法读取选中的文件，请重新选择。"); }
    requireValue(buffer instanceof ArrayBuffer && buffer.byteLength === file.size,
      "file-read", "文件读取长度发生变化。");
    return new Uint8Array(buffer);
  }
  async function digest(data) {
    requireValue(globalThis.crypto && globalThis.crypto.subtle, "crypto-unavailable", "当前浏览器无法核对素材摘要。");
    const value = await globalThis.crypto.subtle.digest("SHA-256", data);
    return Array.from(new Uint8Array(value), byte => byte.toString(16).padStart(2, "0")).join("");
  }

  const CRC_TABLE = Array.from({ length: 256 }, (_, entry) => {
    let value = entry;
    for (let bit = 0; bit < 8; ++bit) value = value & 1 ? 0xedb88320 ^ (value >>> 1) : value >>> 1;
    return value >>> 0;
  });
  function crc(data, start, end) {
    let value = 0xffffffff;
    for (let index = start; index < end; ++index) value = CRC_TABLE[(value ^ data[index]) & 255] ^ (value >>> 8);
    return (value ^ 0xffffffff) >>> 0;
  }
  function pngInfo(data) {
    const signature = [137, 80, 78, 71, 13, 10, 26, 10];
    requireValue(data.length >= 45 && signature.every((byte, index) => data[index] === byte),
      "png-format", "素材必须是完整的 PNG 文件。");
    const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
    let offset = 8, header = null, hasData = false, dataFinished = false, ended = false;
    while (offset < data.length) {
      requireValue(offset + 12 <= data.length, "png-format", "PNG 数据不完整。");
      const size = view.getUint32(offset), end = offset + size + 12;
      requireValue(end <= data.length, "png-format", "PNG 数据不完整。");
      const kind = String.fromCharCode(...data.subarray(offset + 4, offset + 8));
      requireValue(/^[A-Za-z]{4}$/.test(kind) && !(data[offset + 6] & 32), "png-format", "PNG 区块类型无效。");
      requireValue(crc(data, offset + 4, end - 4) === view.getUint32(end - 4), "png-crc", "PNG 校验失败。");
      requireValue(!["acTL", "fcTL", "fdAT"].includes(kind), "png-animation", "此样本只接收静态 PNG 帧。");
      if (!header) {
        requireValue(kind === "IHDR" && size === 13, "png-format", "PNG 缺少合法图像头。");
        const width = view.getUint32(offset + 8), height = view.getUint32(offset + 12);
        requireValue(integer(width, 4096) && integer(height, 4096) && width * height <= 4 * 1024 * 1024
          && data[offset + 16] === 8 && data[offset + 17] === 6 && data[offset + 18] === 0
          && data[offset + 19] === 0 && data[offset + 20] <= 1,
        "png-format", "素材需为限定尺寸内的 8-bit RGBA PNG。");
        header = { width, height };
      } else if (kind === "IHDR") {
        throw new StudioError("png-format", "PNG 含重复图像头。");
      } else if (kind === "IDAT") {
        requireValue(!dataFinished, "png-format", "PNG 图像数据区块不连续。");
        hasData = hasData || size > 0;
      } else if (kind === "IEND") {
        requireValue(size === 0 && end === data.length && hasData, "png-format", "PNG 图像数据或结束标记无效。");
        ended = true;
      } else {
        requireValue((data[offset + 4] & 32) || kind === "PLTE", "png-format", "PNG 含不支持的关键区块。");
        if (hasData) dataFinished = true;
      }
      offset = end;
    }
    requireValue(ended, "png-format", "PNG 缺少结束标记。");
    return header;
  }

  function relativePath(file) {
    const path = file.webkitRelativePath || file.relativePath || file.name;
    requireValue(typeof path === "string" && path.length <= 512 && !/[\\\x00-\x1f\x7f:]/.test(path),
      "file-path", "文件路径不符合样本目录要求。");
    const parts = path.split("/");
    requireValue(parts.every(part => part && part !== "." && part !== ".."),
      "file-path", "文件路径不得含绝对路径或上级目录。");
    requireValue(file.name === parts[parts.length - 1], "file-path", "文件名与所选相对路径不一致。");
    return path;
  }

  function candidate(kind, inputKind, identity, assets, filesByRoute, manifest) {
    const expressions = kind === "single" ? { full: { E02: "full/E02" }, half: {} } : reference.expressions;
    return {
      id: `${kind}:${identity}`, kind, inputKind,
      label: inputKind === "synthetic" ? "栖光结构合成夹具" : "栖光 C03 基础装",
      neutral: "full/E02", expressions, cycle: kind === "single" ? null : reference.cycle,
      assets, filesByRoute,
      metadata: {
        semanticRoutes: Object.keys(assets).length,
        uniquePng: new Set(Object.values(assets).map(item => item.sha256)).size,
        sourceCommit: manifest ? manifest.source_commit : null,
        inputKind, manifestSha256: kind === "bundle" ? identity : null,
        neutralSha256: assets["full/E02"].sha256,
        sourceIndexSha256: reference.provenance.review_index.sha256,
        sourceTimingSha256: kind === "bundle" ? reference.provenance.timing_source.sha256 : null,
        originalArtReviewedByThisTool: false,
        capabilities: { fullExpressions: Object.keys(expressions.full).length,
          halfExpressions: Object.keys(expressions.half).length,
          cycleSegments: kind === "single" ? 0 : reference.cycle.segments.length,
          cycleMs: kind === "single" ? 0 : reference.cycle.total_ms }
      }
    };
  }

  async function verifyReference(file) {
    requireValue(reference, "reference-missing", "缺少已验收素材登记表。");
    requireValue(file && (!file.type || file.type === "image/png"), "file-type", "单图入口只接收 C03 的 PNG 原件。");
    const expected = reference.assets[reference.neutral];
    requireValue(file.size === expected.bytes, "original-identity", "单图入口需要已验收的 C03/E02 原件。");
    const data = await bytes(file, MAX_PNG_BYTES), dimensions = pngInfo(data), identity = await digest(data);
    requireValue(identity === expected.sha256 && dimensions.width === expected.width && dimensions.height === expected.height,
      "original-identity", "此图与已验收的 C03/E02 原件不一致。");
    return candidate("single", "original", identity, { "full/E02": { ...expected } }, { "full/E02": file }, null);
  }

  async function verifyBundle(selection, options = {}) {
    requireValue(reference, "reference-missing", "缺少已验收素材登记表。");
    const files = Array.from(selection || []);
    requireValue(files.length === 43, "bundle-count", "请选择 sample.json 和完整的 42 份 PNG。");
    requireValue(files.every(file => file && integer(file.size, MAX_PNG_BYTES))
      && files.reduce((sum, file) => sum + file.size, 0) <= MAX_BUNDLE_BYTES,
    "bundle-size", "样本文件超过读取限制。");
    const paths = files.map(relativePath);
    requireValue(new Set(paths).size === paths.length, "duplicate-path", "所选文件中存在重复路径。");
    const manifests = paths.filter(path => path === "sample.json" || path.endsWith("/sample.json"));
    requireValue(manifests.length === 1, "manifest-missing", "需要唯一的 sample.json。");
    const manifestPath = manifests[0], prefix = manifestPath.slice(0, -"sample.json".length);
    const byPath = new Map();
    paths.forEach((path, index) => {
      requireValue(!prefix || path.startsWith(prefix), "file-path", "文件不属于同一样本目录。");
      let relative = path.slice(prefix.length);
      // A multi-file picker provides basenames; a directory picker retains images/.
      if (!prefix && /^[0-9a-f]{64}\.png$/.test(relative)) relative = "images/" + relative;
      requireValue(relative === "sample.json" || /^images\/[0-9a-f]{64}\.png$/.test(relative),
        "file-path", "样本只接收 sample.json 与摘要命名的 images/ 文件。");
      requireValue(!byPath.has(relative), "duplicate-path", "同一样本路径被重复选择。");
      byPath.set(relative, files[index]);
    });
    const manifestData = await bytes(byPath.get("sample.json"), MAX_MANIFEST_BYTES);
    const manifest = manifestJson(manifestData);
    requireValue(object(manifest) && manifest.schema === reference.sampleSchema, "manifest-schema", "不支持此样本格式。");
    requireValue(["original", "synthetic"].includes(manifest.input_kind), "input-kind", "样本必须声明原件或合成输入。");
    const synthetic = manifest.input_kind === "synthetic";
    requireValue(!synthetic || (options && options.allowSynthetic === true), "synthetic-disabled", "请显式启用合成测试素材；合成输入不计为原画。");
    requireValue(typeof manifest.source_commit === "string" && /^[0-9a-f]{40}$/.test(manifest.source_commit),
      "source-commit", "样本缺少有效的来源提交。");
    requireValue(manifest.neutral === reference.neutral && equal(manifest.expressions, reference.expressions),
      "mapping", "表情或中性回退映射与已验收配置不同。");
    requireValue(equal(manifest.cycle, reference.cycle), "timing", "样本时序与当前已验收的 R02 完整轮不同。");
    requireValue(object(manifest.provenance), "provenance", "样本缺少来源核验记录。");
    for (const [key, expected] of Object.entries(reference.provenance)) {
      requireValue(equal(manifest.provenance[key], expected), "provenance", "样本来源索引或时序摘要与当前登记不同。");
    }
    const intake = manifest.provenance.input_verification;
    if (synthetic) requireValue(equal(intake, { status: "synthetic", original_files_read: 0, generator: "rgba-geometric-v1" }),
      "intake", "合成样本缺少明确的结构测试标记。");
    else verifyOriginalIntake(intake);
    const assets = manifest.assets, routes = Object.keys(reference.assets);
    requireValue(object(assets) && equal(Object.keys(assets).sort(), routes.slice().sort()),
      "routes", "样本必须包含已登记的 43 个路由。");
    const physical = new Map();
    for (const route of routes) {
      const item = assets[route], expected = reference.assets[route];
      requireValue(object(item) && equal(Object.keys(item).sort(), ["bytes", "height", "path", "sha256", "width"]),
        "asset-record", "样本图片记录不完整。");
      requireValue(typeof item.sha256 === "string" && /^[0-9a-f]{64}$/.test(item.sha256)
        && item.path === `images/${item.sha256}.png` && integer(item.bytes, MAX_PNG_BYTES),
      "asset-record", "样本图片路径、摘要或大小无效。");
      const dimensions = synthetic ? reference.syntheticDimensions[route.split("/")[0]] : [expected.width, expected.height];
      requireValue(item.width === dimensions[0] && item.height === dimensions[1], "dimensions", "样本画布尺寸与形态不符。");
      requireValue(synthetic || equal(item, expected), "original-identity", "样本原件与已验收摘要或大小不一致。");
      requireValue(!physical.has(item.path) || equal(physical.get(item.path), item),
        "alias-conflict", "共享原件的路由记录发生冲突。");
      physical.set(item.path, item);
    }
    requireValue(physical.size === 42 && equal(assets["full/E02"], assets["cycle/P00"]),
      "neutral-alias", "样本应包含 42 份唯一 PNG，E02/P00 必须同源。");
    requireValue(equal([...physical.keys()].sort(), [...byPath.keys()].filter(path => path !== "sample.json").sort()),
      "file-inventory", "样本存在缺图或未登记的图片。");
    // Read/hash one physical file at a time. Only verified File handles survive;
    // decoding, object URLs and visible first-frame detection belong to the UI.
    for (const [path, item] of physical) {
      const file = byPath.get(path);
      requireValue((!file.type || file.type === "image/png") && file.size === item.bytes,
        "file-size", "PNG 类型或大小与样本记录不一致。");
      const data = await bytes(file, MAX_PNG_BYTES), dimensions = pngInfo(data);
      requireValue(dimensions.width === item.width && dimensions.height === item.height,
        "dimensions", "PNG 实际画布与记录不一致。");
      requireValue(await digest(data) === item.sha256, "file-hash", "PNG 内容摘要与样本记录不一致。");
    }
    const filesByRoute = Object.fromEntries(routes.map(route => [route, byPath.get(assets[route].path)]));
    return candidate("bundle", manifest.input_kind, await digest(manifestData), assets, filesByRoute, manifest);
  }

  function initialState() {
    return { phase: "empty", loadGeneration: 0, applicationGeneration: 0, loading: false,
      availability: "available", preview: null, confirmed: null, pending: null, error: null };
  }
  function canApply(state) {
    return !!state.preview && !state.loading && !state.pending && state.availability === "available"
      && (state.phase === "previewing" || state.phase === "applied" || state.phase === "failed");
  }
  function matches(state, event) {
    return state.pending && event.generation === state.pending.generation
      && event.previewId === state.pending.previewId;
  }
  function error(event, scope) {
    return { scope, code: typeof event.code === "string" ? event.code : "failed",
      message: typeof event.message === "string" ? event.message : "操作未完成，已保留当前确认预览。" };
  }
  function resting(state) {
    return state.preview ? (BLOCKED.has(state.availability) ? state.availability : "previewing")
      : state.confirmed ? "applied" : "empty";
  }
  function transition(state, event) {
    if (!object(state) || !object(event)) throw new TypeError("A studio state and event are required");
    switch (event.type) {
      case "load-start":
        return { ...state, phase: "loading", loading: true, loadGeneration: state.loadGeneration + 1,
          applicationGeneration: state.applicationGeneration + 1, pending: null, error: null };
      case "load-success":
        if (!state.loading || event.generation !== state.loadGeneration) return state;
        requireValue(event.preview && typeof event.preview.id === "string", "preview", "缺少可预览的素材。");
        return { ...state, phase: "previewing", loading: false, availability: "available", preview: event.preview, error: null };
      case "load-failure":
        if (!state.loading || event.generation !== state.loadGeneration) return state;
        return { ...state, phase: "failed", loading: false, error: error(event, "load") };
      case "set-availability":
        requireValue(event.status === "available" || BLOCKED.has(event.status), "availability", "不支持此资源状态。");
        if (!state.preview || state.loading) return state;
        return { ...state, availability: event.status, phase: event.status === "available" ? "previewing" : event.status,
          pending: null, applicationGeneration: state.applicationGeneration + 1, error: null };
      case "apply": {
        if (!canApply(state)) return state;
        const generation = state.applicationGeneration + 1;
        return { ...state, phase: "applying", applicationGeneration: generation, error: null,
          pending: { generation, previewId: state.preview.id, firstFrame: false, preview: state.preview } };
      }
      case "first-frame":
        if (!matches(state, event) || state.pending.firstFrame) return state;
        return { ...state, phase: "awaiting-confirmation", pending: { ...state.pending, firstFrame: true } };
      case "binding-confirmed":
        if (!matches(state, event) || !state.pending.firstFrame) return state;
        return { ...state, phase: "applied", confirmed: state.pending.preview, pending: null, error: null };
      case "apply-failure":
        if (!matches(state, event)) return state;
        return { ...state, phase: "failed", pending: null, error: error(event, "apply") };
      case "cancel":
        return { ...state, phase: resting(state), loading: false, loadGeneration: state.loadGeneration + 1,
          applicationGeneration: state.applicationGeneration + 1, pending: null, error: null };
      case "clear":
        return { ...state, phase: state.confirmed ? "applied" : "empty", loading: false, preview: null,
          availability: "available", loadGeneration: state.loadGeneration + 1,
          applicationGeneration: state.applicationGeneration + 1, pending: null, error: null };
      case "reset":
        return { ...initialState(), loadGeneration: state.loadGeneration + 1,
          applicationGeneration: state.applicationGeneration + 1 };
      default: return state;
    }
  }

  return Object.freeze({ StudioError, MAX_PNG_BYTES, MAX_BUNDLE_BYTES, verifyReference, verifyBundle,
    initialState, transition, canApply, pngInfo });
});
