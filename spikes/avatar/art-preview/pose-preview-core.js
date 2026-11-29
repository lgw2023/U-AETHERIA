(function (root, factory) {
  "use strict";
  const api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.AvatarPosePreviewCore = api;
})(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  // Review-only labels and timings. These are not production motion capabilities.
  const POSES = Object.freeze({ P00: "待机", P01: "轻回应", P02: "思考", P03: "工作翻页", P04: "同书等待", P05: "空手休闲" });
  const BOOK_POSES = Object.freeze({ B01: "空手伸手", B02: "低位接书 / 放书", B03: "腰前半开书", B04: "腰前闭书", B05: "空手松手", B06: "工作视线落页" });
  const CONTACT_POSES = Object.freeze({ T01: "接近留隙", T02: "首次触碰", T03: "握合遮边", T04: "双手下降", T05: "松开托手", T06: "末指离边" });
  const BOUNDARY_POSES = Object.freeze({ U01: "下沿入场 1", U02: "下沿入场 2", U03: "下沿入场 3", U04: "下沿入场 4", U05: "下沿入场 5", U06: "下沿入场 6", D01: "下沿离场 1", D02: "下沿离场 2", D03: "下沿离场 3", D04: "下沿离场 4", D05: "下沿离场 5" });
  const CYCLE_R02_POSES = Object.freeze({ M01: "空手半收", M02: "闭书入掌桥接" });
  const WORK_POSES = Object.freeze({ WP01: "工作装开书持书", WP04: "工作装窄 V 合拢", WP05: "工作装转书握脊", WP03: "工作装腰前合书" });
  const WORK_PUTDOWN_POSES = Object.freeze({ WP03: WORK_POSES.WP03, WP06: "工作装双手下放", WP07: "工作装单侧撤托", WP08: "工作装最后离手", WP09: "工作装闭书下降", WP10: "工作装闭书经腿前", WP11: "工作装闭书经靴前", WP12: "工作装书底越下沿", WP13: "工作装书上部留画内", WP14: "工作装书顶窄条", W01: "工作装空手待机" });
  const ALL_POSES = Object.freeze({ ...POSES, ...BOOK_POSES, ...CONTACT_POSES, ...BOUNDARY_POSES, ...CYCLE_R02_POSES, ...WORK_POSES, ...WORK_PUTDOWN_POSES });
  const CANVAS = Object.freeze({ width: 1086, height: 1448 });
  const MAX_FILE_BYTES = 20 * 1024 * 1024;
  function script(label, poses, durations, fallback, phases = ["enter", "hold", "exit"], resetPose = "P00") {
    return Object.freeze({ label, fallback, resetPose, finalPose: poses.at(-1), totalMs: durations.reduce((a, b) => a + b, 0),
      segments: Object.freeze(poses.map((pose, index) => Object.freeze({ pose, phase: phases[index], durationMs: durations[index] }))) });
  }
  const SCRIPTS = Object.freeze({
    response: script("轻回应 · 单次切镜", ["P00", "P01", "P00"], [240, 900, 260], "P01"),
    thinking: script("思考 · 单次切镜", ["P00", "P02", "P00"], [240, 1800, 260], "P02"),
    work: script("持书 → 翻页姿势 → 等待", ["P04", "P03", "P04"], [300, 1400, 300], "P04"),
    wait: script("工作姿势 → 静态等待", ["P03", "P04", "P04"], [180, 1800, 220], "P04"),
    leisure: script("空手休闲 · 单次切镜", ["P00", "P05", "P00"], [300, 1600, 300], "P05")
  });
  const BOOK_SCRIPTS = Object.freeze({
    pickup: script("伸手 → 接书 → 打开", ["P00", "B01", "B02", "B04", "B03", "P04"], [240, 240, 320, 240, 280, 500], "P04", ["enter", "reach", "receive", "lift", "open", "hold"]),
    putdown: script("合书 → 放下 → 松手", ["P04", "B03", "B04", "B02", "B05", "P00"], [300, 240, 300, 320, 240, 300], "P00", ["enter", "close", "closed", "lower", "release", "exit"]),
    reading: script("持书 → 视线落页 → 等待", ["P04", "B06", "P04"], [300, 1600, 400], "P04")
  });
  const CONTACT_SCRIPTS = Object.freeze({
    "contact-receive": script("接近 → 触碰 → 握合", ["B01", "T01", "T02", "T03", "B02"], [260, 300, 360, 360, 500], "B02", ["enter", "approach", "touch", "grip", "hold"]),
    "contact-release": script("下降 → 松开 → 离边", ["B02", "T04", "T05", "T06", "B05"], [300, 360, 360, 360, 420], "B05", ["enter", "lower-hands", "open-hand", "last-touch", "exit"])
  });
  const BOUNDARY_SCRIPTS = Object.freeze({
    "boundary-enter": script("下沿入场 → 双掌前", ["B01", "U01", "U02", "U03", "U04", "U05", "U06", "T01"], [260, 100, 100, 100, 100, 100, 120, 360], "T01", ["enter", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "hold"]),
    "boundary-exit": script("离手后 → 下沿离场", ["T06", "D01", "D02", "D03", "D04", "D05", "B05"], [240, 100, 100, 100, 100, 120, 360], "B05", ["enter", "boundary-out", "boundary-out", "boundary-out", "boundary-out", "boundary-out", "exit"])
  });
  // Joined review timings have one explicit hold at each shared endpoint.
  // Keep the accepted local fragments above unchanged for direct comparison.
  const cyclePickup = script("完整取书 · 下沿 → 接住 → 打开",
    ["P00", "B01", "U01", "U02", "U03", "U04", "U05", "U06", "T01", "T02", "T03", "B02", "B04", "B03", "P04"],
    [240, 260, 100, 100, 100, 100, 100, 120, 300, 360, 360, 320, 240, 280, 500], "P04",
    ["enter", "reach", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "approach", "touch", "grip", "receive", "lift", "open", "hold"]);
  const cyclePutdown = script("完整放书 · 合拢 → 离场 → 待机",
    ["P04", "B03", "B04", "B02", "T04", "T05", "T06", "D01", "D02", "D03", "D04", "D05", "B05", "P00"],
    [300, 240, 300, 320, 360, 360, 240, 100, 100, 100, 100, 120, 240, 300], "P00",
    ["enter", "close", "closed", "lower", "lower-hands", "open-hand", "last-touch", "boundary-out", "boundary-out", "boundary-out", "boundary-out", "boundary-out", "release", "idle-return"]);
  const cycleFullSegments = [...cyclePickup.segments,
    { pose: "B06", phase: "read", durationMs: 1600 }, { pose: "P04", phase: "hold", durationMs: 400 },
    ...cyclePutdown.segments.slice(1)];
  const CYCLE_SCRIPTS = Object.freeze({
    "cycle-pickup": cyclePickup,
    "cycle-putdown": cyclePutdown,
    "cycle-full": script("完整一轮 · 取书 → 阅读 → 放书 → 待机", cycleFullSegments.map(segment => segment.pose),
      cycleFullSegments.map(segment => segment.durationMs), "P00", cycleFullSegments.map(segment => segment.phase))
  });
  // R02 spends the accepted seam budgets on two authored in-between drawings.
  // Keep R01 intact so missing M assets never block an accepted review set.
  const cycleR02Pickup = script("完整取书 R02 · 入掌桥接",
    ["P00", "B01", "U01", "U02", "U03", "U04", "U05", "U06", "M02", "T01", "T02", "T03", "B02", "B04", "B03", "P04"],
    [240, 260, 100, 100, 100, 100, 100, 120, 120, 180, 360, 360, 320, 240, 280, 500], "P04",
    ["enter", "reach", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "boundary-in", "palm-bridge", "approach", "touch", "grip", "receive", "lift", "open", "hold"]);
  const cycleR02Putdown = script("完整放书 R02 · 空手半收",
    ["P04", "B03", "B04", "B02", "T04", "T05", "T06", "D01", "D02", "D03", "D04", "D05", "B05", "M01", "P00"],
    [300, 240, 300, 320, 360, 360, 240, 100, 100, 100, 100, 120, 120, 120, 300], "P00",
    ["enter", "close", "closed", "lower", "lower-hands", "open-hand", "last-touch", "boundary-out", "boundary-out", "boundary-out", "boundary-out", "boundary-out", "release", "hand-return", "idle-return"]);
  const cycleR02FullSegments = [...cycleR02Pickup.segments,
    { pose: "B06", phase: "read", durationMs: 1600 }, { pose: "P04", phase: "hold", durationMs: 400 },
    ...cycleR02Putdown.segments.slice(1)];
  const CYCLE_R02_SCRIPTS = Object.freeze({
    "cycle-r02-pickup": cycleR02Pickup,
    "cycle-r02-putdown": cycleR02Putdown,
    "cycle-r02-full": script("完整一轮 R02 · 入掌与收手补帧", cycleR02FullSegments.map(segment => segment.pose),
      cycleR02FullSegments.map(segment => segment.durationMs), "P00", cycleR02FullSegments.map(segment => segment.phase))
  });
  const WORK_SCRIPTS = Object.freeze({
    "work-close": script("工作装合书 · 开书 → 合拢 → 转书握脊 → 合书保持",
      ["WP01", "WP04", "WP05", "WP03"], [240, 240, 180, 540], "WP03",
      ["enter", "close", "turn-grip", "closed"], "WP01")
  });
  // A separate timing review; the accepted four-pose closing stays unchanged.
  const WORK_PUTDOWN_SCRIPTS = Object.freeze({
    "work-putdown": script("工作装放书 · 下放 → 离手 → 下沿离场 → 空手",
      ["WP03", "WP06", "WP07", "WP08", "WP09", "WP10", "WP11", "WP12", "WP13", "WP14", "W01"],
      [240, 180, 180, 180, 120, 120, 120, 120, 120, 120, 360], "W01",
      ["enter", "lower-hands", "open-hand", "last-touch", "lower", "lower", "lower", "boundary-out", "boundary-out", "boundary-out", "idle-return"], "W01")
  });
  // Keep the closing hold at the shared WP03 endpoint, then advance directly to WP06.
  const closePutdownSegments = [...WORK_SCRIPTS["work-close"].segments, ...WORK_PUTDOWN_SCRIPTS["work-putdown"].segments.slice(1)];
  const closePutdownPoses = Object.freeze(closePutdownSegments.map(segment => segment.pose));
  const closePutdown = script("工作装合书至空手 · 单次完整串接", closePutdownPoses,
    closePutdownSegments.map(segment => segment.durationMs), "W01", closePutdownSegments.map(segment => segment.phase), "W01");
  const ALL_SCRIPTS = Object.freeze({ ...SCRIPTS, ...BOOK_SCRIPTS, ...CONTACT_SCRIPTS, ...BOUNDARY_SCRIPTS, ...CYCLE_SCRIPTS, ...CYCLE_R02_SCRIPTS, ...WORK_SCRIPTS, ...WORK_PUTDOWN_SCRIPTS, "work-close-putdown": closePutdown });
  const REVIEW_SETS = Object.freeze({
    keyposes: Object.freeze({ label: "关键姿势 R01", poseIds: Object.freeze(Object.keys(POSES)), scriptIds: Object.freeze(Object.keys(SCRIPTS)),
      description: "六张关键姿势原图的离散切镜，保留 R01 五段分镜。此组没有取书、放书或视线落页补图。",
      scope: "Static R01 key-pose cuts; no drawn pickup/put-away or gaze changes in this review set." }),
    book: Object.freeze({ label: "书本过渡 R01", poseIds: Object.freeze(["P00", "P03", "P04", ...Object.keys(BOOK_POSES)]), scriptIds: Object.freeze(Object.keys(BOOK_SCRIPTS)),
      description: "三张已验收基准与六张补图，用于取书、放书和视线落页的离散时序。道具出入遮挡、连续中间帧与眨眼尚未制作。",
      scope: "Book transition key-pose cuts and a downward-gaze pose; no continuous animation, prop entrance/exit occlusion or blink frames." }),
    contact: Object.freeze({ label: "书本接触 R01", poseIds: Object.freeze(["P00", "B01", "B02", "B05", ...Object.keys(CONTACT_POSES)]), scriptIds: Object.freeze(Object.keys(CONTACT_SCRIPTS)),
      description: "四张已验收端点与六张接触补图，局部检查接近、触碰、握合和松手。书体来源、最终离场与完整连续动作不属于本组。",
      scope: "Local receiving/releasing contact cuts with accepted endpoints; not the book's origin, final departure or a complete continuous action." }),
    boundary: Object.freeze({ label: "书本下沿出入 R01", poseIds: Object.freeze(["P00", "B01", "T01", "T06", "B05", ...Object.keys(BOUNDARY_POSES)]), scriptIds: Object.freeze(Object.keys(BOUNDARY_SCRIPTS)),
      description: "五张已验收基准与十一张补图，在固定画布下沿审阅书体出入。书的部分触底属于图稿内容；人物保持完整，不由页面裁切或移动原图制造。",
      scope: "Book entry/exit through the fixed source-canvas bottom y=1448. Partial book visibility at that edge is intentional artwork; the character and full source rectangle stay intact. No external desktop prop system or continuous interpolation is implied." }),
    cycle: Object.freeze({ label: "书本整段节奏 R01", poseIds: Object.freeze(["P00", "P03", "P04", ...Object.keys(BOOK_POSES), ...Object.keys(CONTACT_POSES), ...Object.keys(BOUNDARY_POSES)]), scriptIds: Object.freeze(Object.keys(CYCLE_SCRIPTS)),
      description: "复用已验收原图，串看取书、阅读、放书和回待机的完整节奏。P03 仅作静态视线对照，缺少它不影响三条分镜；整段接缝与持时需实际审阅后再决定补帧。",
      scope: "Joined timing review using accepted artwork with explicit shared-endpoint holds. P03 is an optional static gaze comparison, not a playback dependency. No new in-between drawings, interpolation or production binding is implied." }),
    "cycle-r02": Object.freeze({ label: "书本整段补帧 R02", poseIds: Object.freeze(["P00", "P03", "P04", ...Object.keys(BOOK_POSES), ...Object.keys(CONTACT_POSES), ...Object.keys(BOUNDARY_POSES), ...Object.keys(CYCLE_R02_POSES)]), scriptIds: Object.freeze(Object.keys(CYCLE_R02_SCRIPTS)),
      description: "将 M01 空手半收、M02 闭书入掌桥接放入原整段持时中审阅。两张补图需分别导入，P03 仍仅静态对照；原五组继续使用各自已验收配置，素材与节奏另行审阅。",
      scope: "R02 review configuration for two separately supplied in-between drawings within the accepted R01 timing budget. M01 is needed only for putdown and M02 only for pickup; the full cycle requires both. P03 remains optional. Tool readiness does not establish artwork or real-time playback acceptance." }),
    "work-closing": Object.freeze({ label: "工作装四姿势合书时序R01", poseIds: Object.freeze(Object.keys(WORK_POSES)), scriptIds: Object.freeze(Object.keys(WORK_SCRIPTS)), resetPose: "WP01", reducedEntryPose: "WP03",
      description: "复用 WP01、WP04、WP05、WP03 四张工作装原件，单次查看开书、合拢、转书握脊和合书保持。停止回 WP01，自然结束保持 WP03；持时与接缝按实际播放审阅。",
      scope: "Single-pass work-outfit closing review using four accepted full-canvas source poses. Stop resets to WP01; completion and active-sequence reduced motion hold WP03. The 1200 ms review timing does not establish continuous animation or native acceptance." }),
    "work-putdown": Object.freeze({ label: "工作装放书时序 R01", poseIds: Object.freeze(Object.keys(WORK_PUTDOWN_POSES)), scriptIds: Object.freeze(Object.keys(WORK_PUTDOWN_SCRIPTS)), resetPose: "W01", reducedEntryPose: "W01",
      description: "复用 WP03、WP06–WP14 和 W01 十一张已验静态，单次查看闭书下放、离手、下沿离场与空手收手。入组和停止回 W01，播放从 WP03 开始，1500 ms 进入 W01，驻留至 1860 ms 后完成。",
      scope: "Single-pass work-outfit putdown timing using eleven accepted full-canvas poses. Entry, Stop, completion and active-sequence reduced motion hold W01; explicit Play starts WP03. Book departure crosses the source bottom y=1448 in the authored drawings. W01 occupies the final 360 ms of the 1860 ms timeline." }),
    "work-close-putdown": Object.freeze({ label: "工作装合书至空手 R01", poseIds: closePutdownPoses, scriptIds: Object.freeze(["work-close-putdown"]), resetPose: "W01", reducedEntryPose: "W01",
      description: "从持书连续播放到空手。腰前闭书保持后直接下放，书从固定画布下沿离场。停止回 W01。",
      scope: "Single-pass web timing review from the open book to empty hands on the fixed source canvas." })
  });

  function getScript(id) {
    if (!Object.hasOwn(ALL_SCRIPTS, id)) throw new RangeError("未知分镜。");
    return ALL_SCRIPTS[id];
  }
  function getPose(id) {
    if (!Object.hasOwn(ALL_POSES, id)) throw new RangeError("未知姿势。");
    return id;
  }
  function getReviewSet(id) {
    if (!Object.hasOwn(REVIEW_SETS, id)) throw new RangeError("未知审阅组。");
    return REVIEW_SETS[id];
  }
  function requiredPoseIds(id) {
    const selected = getScript(id);
    return [...new Set([selected.resetPose, selected.fallback, ...selected.segments.map(segment => segment.pose)])];
  }
  function sample(scriptId, elapsedMs) {
    const selected = getScript(scriptId);
    if (!Number.isFinite(elapsedMs) || elapsedMs < 0) throw new RangeError("经过时间须为非负有限数。");
    const elapsed = Math.min(elapsedMs, selected.totalMs);
    if (elapsed === selected.totalMs) return { pose: selected.finalPose, phase: "complete", elapsedMs: elapsed, totalMs: selected.totalMs, phaseIndex: selected.segments.length, phaseElapsedMs: 0, complete: true };
    let start = 0;
    for (let index = 0; index < selected.segments.length; index++) {
      const segment = selected.segments[index];
      if (elapsed < start + segment.durationMs) return { pose: segment.pose, phase: segment.phase, elapsedMs: elapsed, totalMs: selected.totalMs, phaseIndex: index, phaseElapsedMs: elapsed - start, complete: false };
      start += segment.durationMs;
    }
  }
  function initialState(flags = {}) {
    return { pose: "P00", resetPose: "P00", scriptId: null, phase: "static", phaseIndex: -1, phaseElapsedMs: 0, elapsedMs: 0, totalMs: 0, complete: false, status: "static", run: 0,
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
      case "review-set": {
        const selected = getReviewSet(event.reviewSet);
        const resetPose = selected.resetPose || "P00";
        const reducedEntry = (state.userReducedMotion || state.systemReducedMotion) && selected.reducedEntryPose;
        return { ...still(state, reducedEntry ? "reduced" : "static", reducedEntry || resetPose), resetPose, scriptId: null, elapsedMs: 0, totalMs: 0 };
      }
      case "script": {
        const selected = getScript(event.scriptId);
        const reduced = state.userReducedMotion || state.systemReducedMotion;
        return { ...still(state, reduced ? "reduced" : "ready", reduced ? selected.fallback : selected.segments[0].pose), resetPose: selected.resetPose, scriptId: event.scriptId, elapsedMs: 0, totalMs: selected.totalMs };
      }
      case "play": {
        const id = event.scriptId || state.scriptId;
        const selected = getScript(id);
        if (blocked(state)) return state;
        return { ...state, ...sample(id, 0), resetPose: selected.resetPose, scriptId: id, status: "playing", run: state.run + 1 };
      }
      case "pause": {
        const current = event.elapsedMs === undefined ? state : advance(state, event.elapsedMs);
        return current.status === "playing" ? { ...current, status: "paused", run: current.run + 1 } : current;
      }
      case "resume":
        return state.status === "paused" && !blocked(state) ? { ...state, status: "playing", run: state.run + 1 } : state;
      case "stop":
        return { ...still(state, "stopped", state.resetPose), elapsedMs: 0 };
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
    const matches = [...String(name).matchAll(/(?:^|[-_. ])(WP\d+|W\d+|P0[0-5]|B0[1-6]|T0[1-6]|U0[1-6]|D0[1-5]|M0[1-2])(?=[-_. ]|$)/gi)];
    const id = matches.length === 1 ? matches[0][1].toUpperCase() : null;
    return id && Object.hasOwn(ALL_POSES, id) ? id : null;
  }
  function validatePoseFile(file) {
    if (!file || !/\.png$/i.test(file.name || "") || (file.type && file.type !== "image/png")) return "请选择 PNG 原图。";
    if (!Number.isFinite(file.size) || file.size <= 0 || file.size > MAX_FILE_BYTES) return "每张 PNG 须大于 0 且不超过 20 MiB。";
    if (!poseIdFromName(file.name)) return "文件名须唯一标明 P00–P05、B01–B06、T01–T06、U01–U06、D01–D05、M01–M02，或工作装 W01、WP01、WP03–WP14；C03 原始文件名可直接作为 P00。";
    return null;
  }
  return Object.freeze({ POSES, BOOK_POSES, CONTACT_POSES, BOUNDARY_POSES, CYCLE_R02_POSES, WORK_POSES, WORK_PUTDOWN_POSES, ALL_POSES, CANVAS, MAX_FILE_BYTES, SCRIPTS, BOOK_SCRIPTS, CONTACT_SCRIPTS, BOUNDARY_SCRIPTS, CYCLE_SCRIPTS, CYCLE_R02_SCRIPTS, WORK_SCRIPTS, WORK_PUTDOWN_SCRIPTS, REVIEW_SETS, getScript, getReviewSet, requiredPoseIds, sample, initialState, blocked, transition, poseIdFromName, validatePoseFile });
});
