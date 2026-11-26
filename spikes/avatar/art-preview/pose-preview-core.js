(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.AvatarPosePreviewCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  // Review-only labels and timings. These are not production motion capabilities.
  const POSES = Object.freeze({ P00: "待机", P01: "轻回应", P02: "思考", P03: "工作翻页", P04: "同书等待", P05: "空手休闲" });
  const CANVAS = Object.freeze({ width: 1086, height: 1448 });
  const MAX_FILE_BYTES = 20 * 1024 * 1024;
  function script(label, poses, durations, fallback) {
    return Object.freeze({ label, fallback, finalPose: poses[2], totalMs: durations.reduce((a, b) => a + b, 0),
      segments: Object.freeze(poses.map((pose, index) => Object.freeze({ pose, phase: ["enter", "hold", "exit"][index], durationMs: durations[index] }))) });
  }
  const SCRIPTS = Object.freeze({
    response: script("轻回应 · 单次切镜", ["P00", "P01", "P00"], [240, 900, 260], "P01"),
    thinking: script("思考 · 单次切镜", ["P00", "P02", "P00"], [240, 1800, 260], "P02"),
    work: script("持书 → 翻页姿势 → 等待", ["P04", "P03", "P04"], [300, 1400, 300], "P04"),
    wait: script("工作姿势 → 静态等待", ["P03", "P04", "P04"], [180, 1800, 220], "P04"),
    leisure: script("空手休闲 · 单次切镜", ["P00", "P05", "P00"], [300, 1600, 300], "P05")
  });

  function getScript(id) {
    if (!Object.hasOwn(SCRIPTS, id)) throw new RangeError("未知分镜。");
    return SCRIPTS[id];
  }
  function getPose(id) {
    if (!Object.hasOwn(POSES, id)) throw new RangeError("未知姿势。");
    return id;
  }
  function sample(scriptId, elapsedMs) {
    const selected = getScript(scriptId);
    if (!Number.isFinite(elapsedMs) || elapsedMs < 0) throw new RangeError("经过时间须为非负有限数。");
    const elapsed = Math.min(elapsedMs, selected.totalMs);
    if (elapsed === selected.totalMs) return { pose: selected.finalPose, phase: "complete", elapsedMs: elapsed, totalMs: selected.totalMs, phaseIndex: 3, phaseElapsedMs: 0, complete: true };
    let start = 0;
    for (let index = 0; index < selected.segments.length; index++) {
      const segment = selected.segments[index];
      if (elapsed < start + segment.durationMs) return { pose: segment.pose, phase: segment.phase, elapsedMs: elapsed, totalMs: selected.totalMs, phaseIndex: index, phaseElapsedMs: elapsed - start, complete: false };
      start += segment.durationMs;
    }
  }
  function initialState(flags = {}) {
    return { pose: "P00", scriptId: null, phase: "static", phaseIndex: -1, phaseElapsedMs: 0, elapsedMs: 0, totalMs: 0, complete: false, status: "static", run: 0,
      hidden: Boolean(flags.hidden), userReducedMotion: false, systemReducedMotion: Boolean(flags.systemReducedMotion) };
  }
  function blocked(state) { return state.hidden || state.userReducedMotion || state.systemReducedMotion; }
  function advance(state, elapsedMs) {
    if (state.status !== "playing") return state;
    const frame = sample(state.scriptId, Math.max(state.elapsedMs, elapsedMs));
    return { ...state, ...frame, status: frame.complete ? "completed" : "playing" };
  }
  function still(state, status, pose = state.pose) {
    return { ...state, pose, status, phase: "static", phaseIndex: -1, phaseElapsedMs: 0, complete: false, run: state.run + 1 };
  }
  function transition(state, event) {
    switch (event.type) {
      case "tick":
        return event.run === state.run ? advance(state, event.elapsedMs) : state;
      case "pose":
        return { ...still(state, "static", getPose(event.pose)), scriptId: null, elapsedMs: 0, totalMs: 0 };
      case "script": {
        const selected = getScript(event.scriptId);
        const reduced = state.userReducedMotion || state.systemReducedMotion;
        return { ...still(state, reduced ? "reduced" : "ready", reduced ? selected.fallback : selected.segments[0].pose), scriptId: event.scriptId, elapsedMs: 0, totalMs: selected.totalMs };
      }
      case "play": {
        const id = event.scriptId || state.scriptId;
        getScript(id);
        if (blocked(state)) return state;
        return { ...state, ...sample(id, 0), scriptId: id, status: "playing", run: state.run + 1 };
      }
      case "pause": {
        const current = event.elapsedMs === undefined ? state : advance(state, event.elapsedMs);
        return current.status === "playing" ? { ...current, status: "paused", run: current.run + 1 } : current;
      }
      case "resume":
        return state.status === "paused" && !blocked(state) ? { ...state, status: "playing", run: state.run + 1 } : state;
      case "stop":
        return { ...still(state, "stopped", "P00"), elapsedMs: 0 };
      case "hidden": {
        const current = { ...state, hidden: Boolean(event.value) };
        return event.value ? still(current, "hidden") : current;
      }
      case "reduce": {
        const key = event.source === "system" ? "systemReducedMotion" : "userReducedMotion";
        const current = { ...state, [key]: Boolean(event.value) };
        if (!event.value) return current;
        const fallback = state.scriptId && ["playing", "paused", "ready"].includes(state.status) ? getScript(state.scriptId).fallback : state.pose;
        return still(current, "reduced", fallback);
      }
      case "cancel":
        return still(state, event.reason || "cancelled");
      default:
        throw new RangeError("未知分镜控制事件。");
    }
  }
  function poseIdFromName(name) {
    if (name === "qiguang-master-c03-e02-raw.png") return "P00";
    const matches = [...String(name).matchAll(/(?:^|[-_. ])(P0[0-5])(?=[-_. ]|$)/gi)];
    return matches.length === 1 ? matches[0][1].toUpperCase() : null;
  }
  function validatePoseFile(file) {
    if (!file || !/\.png$/i.test(file.name || "") || (file.type && file.type !== "image/png")) return "请选择 PNG 原图。";
    if (!Number.isFinite(file.size) || file.size <= 0 || file.size > MAX_FILE_BYTES) return "每张 PNG 须大于 0 且不超过 20 MiB。";
    if (!poseIdFromName(file.name)) return "文件名须唯一标明 P00–P05；C03 原始文件名可直接作为 P00。";
    return null;
  }
  return Object.freeze({ POSES, CANVAS, MAX_FILE_BYTES, SCRIPTS, sample, initialState, blocked, transition, poseIdFromName, validatePoseFile });
});
