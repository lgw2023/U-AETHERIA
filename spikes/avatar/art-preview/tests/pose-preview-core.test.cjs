"use strict";
const assert = require("node:assert/strict");
const { test } = require("node:test");
const Core = require("../pose-preview-core.js");
const step = Core.transition;
const play = id => step(Core.initialState(), { type: "play", scriptId: id });
const tick = (state, elapsedMs, run = state.run) => step(state, { type: "tick", elapsedMs, run });

test("key poses change at exact boundaries and every last hold is consumed before completion", () => {
  assert.deepEqual(Object.keys(Core.POSES), ["P00", "P01", "P02", "P03", "P04", "P05"]);
  assert.deepEqual(Object.values(Core.SCRIPTS).map(script => script.totalMs), [1400, 2300, 2000, 2200, 2200]);
  for (const [id, script] of Object.entries(Core.SCRIPTS)) {
    let at = 0;
    for (const segment of script.segments) {
      assert.equal(Core.sample(id, at).pose, segment.pose);
      assert.equal(Core.sample(id, at).phase, segment.phase);
      assert.equal(Core.sample(id, at + segment.durationMs - .001).phase, segment.phase);
      at += segment.durationMs;
    }
    assert.equal(Core.sample(id, at - .001).complete, false);
    assert.deepEqual(Core.sample(id, at), Core.sample(id, at + 5000));
    const final = tick(play(id), at);
    assert.equal(final.status, "completed");
    assert.equal(final.pose, script.finalPose);
    assert.equal(tick(final, at + 10000), final, "completed sequences cannot tick or loop");
  }
  assert.equal(Core.sample("work", 2000).pose, "P04");
  assert.equal(Core.sample("wait", 2200).pose, "P04", "waiting never pretends to put the book away");
});

test("pause preserves the cursor, resume needs the current run, and replacement invalidates old ticks", () => {
  let state = tick(play("response"), 500);
  const original = state.run;
  state = step(state, { type: "pause" });
  assert.equal(state.pose, "P01");
  assert.equal(tick(state, 5000, original), state);
  state = step(state, { type: "resume" });
  assert.equal(state.elapsedMs, 500);
  assert.equal(state.status, "playing");
  assert.equal(tick(state, 1400, original), state);
  state = tick(state, 1139);
  assert.equal(state.pose, "P01");
  const resumed = state.run;
  state = step(state, { type: "pose", pose: "P02" });
  assert.equal(state.status, "static");
  assert.equal(step(state, { type: "resume" }), state);
  assert.equal(tick(state, 1400, resumed), state);
});

test("stop, hide and either reduced-motion source invalidate every phase without automatic restart", () => {
  for (const elapsed of [100, 700, 1200]) {
    for (const action of ["stop", "hidden", "user", "system"]) {
      let state = tick(play("response"), elapsed);
      const oldRun = state.run;
      const event = action === "stop" ? { type: "stop" } : action === "hidden" ? { type: "hidden", value: true } : { type: "reduce", source: action, value: true };
      state = step(state, event);
      assert.notEqual(state.status, "playing");
      assert.equal(tick(state, 1400, oldRun), state);
      if (action === "stop") assert.equal(state.pose, "P00");
      if (["user", "system"].includes(action)) assert.equal(state.pose, "P01");
      if (action !== "stop") state = step(state, { ...event, value: false });
      assert.notEqual(state.status, "playing");
      assert.equal(step(state, { type: "resume" }), state);
      state = step(state, { type: "play", scriptId: "work" });
      assert.equal(state.status, "playing", "only a fresh explicit play restarts");
    }
  }
  let both = step(play("work"), { type: "reduce", source: "user", value: true });
  both = step(both, { type: "reduce", source: "system", value: true });
  both = step(both, { type: "reduce", source: "user", value: false });
  assert.equal(Core.blocked(both), true);
  assert.equal(step(both, { type: "play", scriptId: "work" }), both);
  const selected = step(both, { type: "script", scriptId: "thinking" });
  assert.equal(selected.pose, "P02", "selection under reduced motion uses its readable static fallback");
});

test("a late loading or page callback cannot revive a cancelled or replaced sequence", () => {
  let state = tick(play("work"), 500);
  const oldRun = state.run;
  state = step(state, { type: "cancel", reason: "loading" });
  state = step(state, { type: "script", scriptId: "leisure" });
  assert.equal(tick(state, 2000, oldRun), state);
  state = step(state, { type: "play" });
  assert.equal(state.pose, "P00");
  assert.equal(state.scriptId, "leisure");
  const currentRun = state.run;
  state = step(state, { type: "cancel", reason: "pagehide" });
  assert.equal(tick(state, 2200, currentRun), state);
});

test("pose imports have explicit unambiguous names and preserve the accepted C03 filename", () => {
  assert.equal(Core.poseIdFromName("qiguang-master-c03-e02-raw.png"), "P00");
  assert.equal(Core.poseIdFromName("qiguang-P03-r01.png"), "P03");
  assert.equal(Core.poseIdFromName("p05.png"), "P05");
  for (const name of ["P06.png", "xP01.png", "P01-P02.png", "portrait.png"]) assert.equal(Core.poseIdFromName(name), null, name);
  const valid = { name: "P01.png", type: "image/png", size: 10 };
  assert.equal(Core.validatePoseFile(valid), null);
  for (const patch of [{ type: "image/jpeg" }, { name: "P01.jpg" }, { size: 0 }, { size: Core.MAX_FILE_BYTES + 1 }]) assert.ok(Core.validatePoseFile({ ...valid, ...patch }));
  for (const value of [-1, NaN, Infinity]) assert.throws(() => Core.sample("work", value), RangeError);
  assert.throws(() => Core.sample("missing", 0), RangeError);
});

test("book cuts consume all six segments and retain their final pose without looping", () => {
  assert.equal(Core.BOOK_SCRIPTS.pickup.totalMs, 1820);
  assert.equal(Core.BOOK_SCRIPTS.putdown.totalMs, 1700);
  assert.equal(Core.BOOK_SCRIPTS.reading.totalMs, 2300);
  assert.equal(Core.sample("pickup", 1040).pose, "B03");
  assert.equal(Core.sample("pickup", 1819.999).phaseIndex, 5);
  assert.equal(Core.sample("pickup", 1820).phaseIndex, 6);
  assert.equal(Core.sample("pickup", 1820).pose, "P04");
  assert.equal(Core.sample("putdown", 1399.999).pose, "B05");
  assert.equal(Core.sample("putdown", 1400).pose, "P00");
  for (const [id, script] of Object.entries(Core.BOOK_SCRIPTS)) {
    let elapsed = 0;
    for (const [index, segment] of script.segments.entries()) {
      const frame = Core.sample(id, elapsed);
      assert.equal(frame.phaseIndex, index);
      assert.equal(frame.pose, segment.pose);
      assert.equal(Core.sample(id, elapsed + segment.durationMs - .001).complete, false);
      elapsed += segment.durationMs;
    }
    const completed = tick(play(id), elapsed);
    assert.equal(completed.pose, script.finalPose);
    assert.equal(completed.status, "completed");
    assert.equal(tick(completed, elapsed + 10000), completed);
  }
});

test("optional book assets do not change R01 requirements or permit ambiguous names", () => {
  assert.deepEqual(Core.getReviewSet("keyposes").poseIds, Object.keys(Core.POSES));
  assert.deepEqual(Core.getReviewSet("keyposes").scriptIds, Object.keys(Core.SCRIPTS));
  assert.deepEqual(Core.getReviewSet("book").poseIds, ["P00", "P03", "P04", "B01", "B02", "B03", "B04", "B05", "B06"]);
  assert.deepEqual(Core.requiredPoseIds("response"), ["P00", "P01"]);
  assert.deepEqual(Core.requiredPoseIds("reading"), ["P00", "P04", "B06"]);
  assert.ok(!Core.requiredPoseIds("pickup").includes("P03"), "forward-gaze comparison is optional for pickup playback");
  assert.ok(!Core.requiredPoseIds("putdown").includes("B01"), "reaching is not needed to review putting down");
  for (const name of ["qiguang-c03-book-r01-b01-reach.png", "B06.png"]) assert.equal(Core.validatePoseFile({ name, type: "image/png", size: 1 }), null);
  for (const name of ["B00.png", "B07.png", "xB01.png", "P03-B06.png", "B01_B02.png", "B01-B01.png"]) assert.equal(Core.poseIdFromName(name), null, name);
  assert.throws(() => Core.getReviewSet("missing"), RangeError);
});

test("book pause and cancellation keep old ticks dead in every added segment", () => {
  for (const [id, script] of Object.entries(Core.BOOK_SCRIPTS)) {
    let elapsed = 0;
    for (const segment of script.segments) {
      const playing = tick(play(id), elapsed + 1);
      const paused = step(playing, { type: "pause" });
      assert.equal(paused.pose, segment.pose);
      assert.equal(tick(paused, 9999, playing.run), paused);
      const resumed = step(paused, { type: "resume" });
      assert.equal(resumed.elapsedMs, elapsed + 1);
      assert.equal(tick(resumed, 9999, playing.run), resumed);
      const reduced = step(playing, { type: "reduce", source: "user", value: true });
      assert.equal(reduced.pose, script.fallback);
      assert.equal(step(reduced, { type: "reduce", source: "user", value: false }).status, "reduced");
      const stopped = step(playing, { type: "stop" });
      assert.equal(stopped.pose, "P00");
      assert.equal(tick(stopped, 9999, playing.run), stopped);
      elapsed += segment.durationMs;
    }
  }
});

test("contact imports and dependencies stay local to each receiving or releasing fragment", () => {
  assert.deepEqual(Core.getReviewSet("contact").poseIds, ["P00", "B01", "B02", "B05", "T01", "T02", "T03", "T04", "T05", "T06"]);
  assert.deepEqual(Core.requiredPoseIds("contact-receive"), ["P00", "B02", "B01", "T01", "T02", "T03"]);
  assert.deepEqual(Core.requiredPoseIds("contact-release"), ["P00", "B05", "B02", "T04", "T05", "T06"]);
  assert.deepEqual(Core.requiredPoseIds("pickup"), ["P00", "P04", "B01", "B02", "B04", "B03"], "existing book scripts do not acquire T dependencies");
  for (const name of ["qiguang-c03-contact-r01-t01-approach.png", "T06.png"]) assert.equal(Core.validatePoseFile({ name, type: "image/png", size: 1 }), null);
  for (const name of ["T00.png", "T07.png", "xT01.png", "B02-T03.png", "P00-T06.png", "T01_T02.png"]) assert.equal(Core.poseIdFromName(name), null, name);
  const received = tick(play("contact-receive"), 1780);
  assert.equal(received.pose, "B02");
  assert.equal(received.phaseIndex, 5);
  assert.equal(step(received, { type: "stop" }).pose, "P00");
  const released = tick(play("contact-release"), 1800);
  assert.equal(released.pose, "B05");
  assert.equal(released.phaseIndex, 5);
  for (const id of ["contact-receive", "contact-release"]) {
    const reduced = step(play(id), { type: "reduce", source: "user", value: true });
    assert.equal(reduced.pose, Core.CONTACT_SCRIPTS[id].finalPose);
  }
});

test("boundary fragments keep direction-local inputs and consume their eighth or seventh final hold", () => {
  assert.deepEqual(Core.getReviewSet("boundary").poseIds, ["P00", "B01", "T01", "T06", "B05", "U01", "U02", "U03", "U04", "U05", "U06", "D01", "D02", "D03", "D04", "D05"]);
  assert.deepEqual(Core.requiredPoseIds("boundary-enter"), ["P00", "T01", "B01", "U01", "U02", "U03", "U04", "U05", "U06"]);
  assert.deepEqual(Core.requiredPoseIds("boundary-exit"), ["P00", "B05", "T06", "D01", "D02", "D03", "D04", "D05"]);
  for (const id of Core.getReviewSet("contact").scriptIds) assert.ok(Core.requiredPoseIds(id).every(pose => !/^[UD]/.test(pose)));
  for (const name of ["qiguang-c03-boundary-r01-u01.png", "D05.png"]) assert.equal(Core.validatePoseFile({ name, type: "image/png", size: 1 }), null);
  for (const name of ["U00.png", "U07.png", "D00.png", "D06.png", "xU01.png", "U01-T01.png", "U01_D01.png"]) assert.equal(Core.poseIdFromName(name), null, name);
  for (const [id, total, count, terminal] of [["boundary-enter", 1240, 8, "T01"], ["boundary-exit", 1120, 7, "B05"]]) {
    const script = Core.getScript(id);
    assert.equal(script.totalMs, total);
    let elapsed = 0;
    for (const [index, segment] of script.segments.entries()) {
      assert.equal(Core.sample(id, elapsed).phaseIndex, index);
      assert.equal(Core.sample(id, elapsed).pose, segment.pose);
      assert.equal(Core.sample(id, elapsed + segment.durationMs - .001).phaseIndex, index);
      elapsed += segment.durationMs;
    }
    assert.equal(Core.sample(id, total - .001).complete, false);
    const completed = tick(play(id), total);
    assert.equal(completed.phaseIndex, count);
    assert.equal(completed.pose, terminal);
    assert.equal(completed.status, "completed");
    assert.equal(step(completed, { type: "stop" }).pose, "P00");
    assert.equal(step(play(id), { type: "reduce", source: "system", value: true }).pose, terminal);
  }
});

test("joined book review has local dependencies and one budget at each cross-fragment seam", () => {
  assert.equal(Core.getReviewSet("cycle").poseIds.length, 26);
  for (const [id, count, total, terminal] of [["cycle-pickup", 15, 3480, "P04"], ["cycle-putdown", 14, 3180, "P00"], ["cycle-full", 25, 8360, "P00"]]) {
    const required = Core.requiredPoseIds(id);
    assert.equal(required.length, count);
    assert.ok(required.includes("P00"));
    assert.ok(!required.includes("P03"), "the forward-gaze comparison must never block playback");
    const selected = Core.getScript(id);
    assert.equal(selected.totalMs, total);
    assert.equal(selected.finalPose, terminal);
    assert.equal(selected.fallback, terminal);
    assert.ok(selected.segments.every((segment, index, all) => index === 0 || segment.pose !== all[index - 1].pose), "shared endpoint holds are not stacked as adjacent duplicate cuts");
  }
  assert.ok(Core.requiredPoseIds("cycle-pickup").every(id => !id.startsWith("D") && !["T04", "T05", "T06", "B05", "B06"].includes(id)));
  assert.ok(Core.requiredPoseIds("cycle-putdown").every(id => !id.startsWith("U") && !["T01", "T02", "T03", "B01", "B06"].includes(id)));
  // These times express the agreed seam budgets, independent of how the full
  // sequence is assembled. Doubling either endpoint hold moves a later seam.
  for (const [at, before, after, index] of [[500, "B01", "U01", 2], [1120, "U06", "T01", 8], [2140, "T03", "B02", 11], [3480, "P04", "B06", 15], [5080, "B06", "P04", 16], [5480, "P04", "B03", 17], [7300, "T06", "D01", 23], [7820, "D05", "B05", 28], [8060, "B05", "P00", 29]]) {
    assert.equal(Core.sample("cycle-full", at - .001).pose, before);
    assert.equal(Core.sample("cycle-full", at).pose, after);
    assert.equal(Core.sample("cycle-full", at).phaseIndex, index);
  }
  assert.equal(Core.sample("cycle-full", 8359.999).complete, false, "the final idle drawing still consumes its full 300 ms hold");
  const completed = tick(play("cycle-full"), 8360);
  assert.equal(completed.phaseIndex, 30);
  assert.equal(completed.status, "completed");
  assert.equal(completed.pose, "P00");
  assert.equal(tick(completed, 20000), completed);
});

test("joined seams keep paused cursors exact and discard old runs through return to idle", () => {
  for (const elapsed of [500, 1120, 2140, 2980, 3480, 5080, 5480, 6340, 7300, 7820, 8060]) {
    const playing = tick(play("cycle-full"), elapsed);
    const paused = step(playing, { type: "pause" });
    assert.equal(tick(paused, 20000, playing.run), paused);
    const resumed = step(paused, { type: "resume" });
    assert.equal(resumed.elapsedMs, elapsed);
    assert.equal(resumed.phaseIndex, playing.phaseIndex);
    assert.equal(tick(resumed, 20000, playing.run), resumed);
    const stopped = step(resumed, { type: "stop" });
    assert.equal(stopped.pose, "P00");
    assert.equal(tick(stopped, 20000, resumed.run), stopped);
    const replaced = step(paused, { type: "script", scriptId: "cycle-putdown" });
    assert.equal(replaced.pose, "P04");
    assert.equal(replaced.status, "ready");
    assert.equal(step(replaced, { type: "resume" }), replaced);
    assert.equal(tick(replaced, 20000, playing.run), replaced);
    for (const source of ["user", "system"]) {
      const reduced = step(playing, { type: "reduce", source, value: true });
      assert.equal(reduced.pose, "P00");
      assert.equal(tick(reduced, 20000, playing.run), reduced);
      assert.equal(step(reduced, { type: "reduce", source, value: false }).status, "reduced");
    }
  }
  assert.equal(step(play("cycle-pickup"), { type: "reduce", source: "system", value: true }).pose, "P04");
});

test("R02 in-between imports are directional dependencies and never become R01 requirements", () => {
  assert.equal(Core.getReviewSet("cycle-r02").poseIds.length, 28);
  assert.equal(Object.keys(Core.ALL_POSES).length, 45);
  assert.deepEqual(Object.keys(Core.CYCLE_R02_POSES), ["M01", "M02"]);
  for (const [id, count, added, absent] of [["cycle-r02-pickup", 16, "M02", "M01"], ["cycle-r02-putdown", 15, "M01", "M02"]]) {
    const required = Core.requiredPoseIds(id);
    assert.equal(required.length, count);
    assert.ok(required.includes(added));
    assert.ok(!required.includes(absent));
    assert.ok(!required.includes("P03"));
    assert.ok(required.includes("P00"));
  }
  assert.equal(Core.requiredPoseIds("cycle-r02-full").length, 27);
  assert.ok(!Core.requiredPoseIds("cycle-r02-full").includes("P03"));
  for (const group of ["keyposes", "book", "contact", "boundary", "cycle"]) {
    assert.ok(Core.getReviewSet(group).poseIds.every(id => !id.startsWith("M")));
    for (const script of Core.getReviewSet(group).scriptIds) assert.ok(Core.requiredPoseIds(script).every(id => !id.startsWith("M")), script);
  }
  for (const [name, id] of [["qiguang-c03-cycle-r02-m01-half-return.png", "M01"], ["qiguang-c03-cycle-r02-m02-palm-bridge.png", "M02"]]) {
    assert.equal(Core.poseIdFromName(name), id);
    assert.equal(Core.validatePoseFile({ name, type: "image/png", size: 1 }), null);
  }
  for (const name of ["M00.png", "M03.png", "xM01.png", "M01-M02.png", "M01-P00.png", "M02-T01.png", "M01_M01.png"]) assert.equal(Core.poseIdFromName(name), null, name);
});

test("R02 allocates new cuts inside accepted seam budgets without moving reading or idle completion", () => {
  for (const [at, before, after, phase, index] of [[1120, "U06", "M02", "palm-bridge", 8], [1240, "M02", "T01", "approach", 9], [1420, "T01", "T02", "touch", 10], [3480, "P04", "B06", "read", 16], [5080, "B06", "P04", "hold", 17], [5480, "P04", "B03", "close", 18], [7820, "D05", "B05", "release", 29], [7940, "B05", "M01", "hand-return", 30], [8060, "M01", "P00", "idle-return", 31]]) {
    assert.equal(Core.sample("cycle-r02-full", at - .001).pose, before);
    const frame = Core.sample("cycle-r02-full", at);
    assert.equal(frame.pose, after);
    assert.equal(frame.phase, phase);
    assert.equal(frame.phaseIndex, index);
  }
  assert.equal(Core.sample("cycle-r02-putdown", 2640).pose, "B05");
  assert.equal(Core.sample("cycle-r02-putdown", 2760).pose, "M01");
  assert.equal(Core.sample("cycle-r02-putdown", 2880).pose, "P00");
  for (const [id, count, total, terminal] of [["cycle-r02-pickup", 16, 3480, "P04"], ["cycle-r02-putdown", 15, 3180, "P00"], ["cycle-r02-full", 32, 8360, "P00"]]) {
    assert.equal(Core.getScript(id).totalMs, total);
    assert.equal(Core.sample(id, total - .001).complete, false);
    const completed = tick(play(id), total);
    assert.equal(completed.phaseIndex, count);
    assert.equal(completed.pose, terminal);
    assert.equal(completed.status, "completed");
    assert.equal(tick(completed, 20000), completed);
    for (const source of ["user", "system"]) assert.equal(step(play(id), { type: "reduce", source, value: true }).pose, terminal);
  }
  for (const [at, following] of [[1239, "T01"], [8059, "P00"]]) {
    const playing = tick(play("cycle-r02-full"), at);
    const paused = step(playing, { type: "pause" });
    assert.equal(tick(paused, 20000, playing.run), paused);
    const resumed = step(paused, { type: "resume" });
    assert.equal(resumed.elapsedMs, at);
    assert.equal(tick(resumed, at + 1, playing.run), resumed, "a superseded run cannot cross the new drawing boundary");
    assert.equal(tick(resumed, at + 1).pose, following);
    const stopped = step(resumed, { type: "stop" });
    assert.equal(stopped.pose, "P00");
    assert.equal(tick(stopped, 20000, resumed.run), stopped);
    const replaced = step(paused, { type: "script", scriptId: "cycle-full" });
    assert.equal(replaced.status, "ready");
    assert.equal(step(replaced, { type: "resume" }), replaced);
    assert.equal(tick(replaced, 20000, playing.run), replaced);
    const hidden = step(playing, { type: "hidden", value: true });
    assert.equal(tick(hidden, 20000, playing.run), hidden);
    assert.equal(step(hidden, { type: "hidden", value: false }).status, "hidden");
  }
});

test("work closing uses four separate outfit sources and consumes its closed endpoint hold", () => {
  assert.deepEqual(Core.getReviewSet("work-closing").poseIds, ["WP01", "WP04", "WP05", "WP03"]);
  assert.deepEqual(Core.getReviewSet("work-closing").scriptIds, ["work-close"]);
  assert.deepEqual(Core.requiredPoseIds("work-close"), ["WP01", "WP03", "WP04", "WP05"]);
  const script = Core.getScript("work-close");
  assert.equal(script.totalMs, 1200);
  assert.equal(script.fallback, "WP03");
  assert.equal(script.finalPose, "WP03");
  for (const [at, pose, phase] of [[0, "WP01", "enter"], [239.999, "WP01", "enter"],
    [240, "WP04", "close"], [479.999, "WP04", "close"], [480, "WP05", "turn-grip"],
    [659.999, "WP05", "turn-grip"], [660, "WP03", "closed"], [1199.999, "WP03", "closed"]]) {
    const frame = Core.sample("work-close", at);
    assert.equal(frame.pose, pose); assert.equal(frame.phase, phase); assert.equal(frame.complete, false);
  }
  const complete = tick(play("work-close"), 1200);
  assert.equal(complete.pose, "WP03"); assert.equal(complete.status, "completed");
  assert.equal(tick(complete, 6000), complete, "closing never loops into a fabricated opening");
  for (const id of ["keyposes", "book", "contact", "boundary", "cycle", "cycle-r02"]) {
    assert.ok(Core.getReviewSet(id).poseIds.every(pose => !pose.startsWith("WP")));
    for (const scriptId of Core.getReviewSet(id).scriptIds) assert.ok(Core.requiredPoseIds(scriptId).every(pose => !pose.startsWith("WP")));
  }
});

test("work source names cannot alias legacy poses or unsupported work poses", () => {
  for (const [name, id] of [
    ["qiguang-work-book-c03-wp01-wait-raw.png", "WP01"],
    ["qiguang-work-book-closing-c03-wp04-mid-raw.png", "WP04"],
    ["qiguang-work-book-turn-c03-wp05-turn-raw.png", "WP05"],
    ["qiguang-work-book-close-c03-wp03-closed-raw.png", "WP03"]
  ]) {
    assert.equal(Core.poseIdFromName(name), id);
    assert.equal(Core.validatePoseFile({ name, type: "image/png", size: 50 }), null);
  }
  for (const name of ["WP00.png", "WP02.png", "WP15.png", "xWP01.png", "WP01-WP04.png",
    "WP01-P01.png", "P04-WP04.png", "WP05_WP05.png", "WP02-WP01.png"]) {
    assert.equal(Core.poseIdFromName(name), null, name);
    assert.ok(Core.validatePoseFile({ name, type: "image/png", size: 50 }), name);
  }
  assert.equal(Core.poseIdFromName("qiguang-P01-r01.png"), "P01");
});

test("work pause retains elapsed time while cancellation and outfit changes invalidate old runs", () => {
  for (const at of [100, 300, 500, 900]) {
    const running = tick(play("work-close"), at);
    const paused = step(running, { type: "pause" });
    assert.equal(paused.pose, running.pose); assert.equal(paused.elapsedMs, at);
    assert.equal(tick(paused, 5000, running.run), paused);
    const resumed = step(paused, { type: "resume" });
    assert.equal(resumed.elapsedMs, at);
    assert.equal(tick(resumed, 1200, running.run), resumed);
    assert.equal(tick(resumed, 1200).status, "completed");
    const stopped = step(paused, { type: "stop" });
    assert.equal(stopped.pose, "WP01"); assert.equal(tick(stopped, 1200, running.run), stopped);
    for (const source of ["user", "system"]) {
      let reduced = step(running, { type: "reduce", source, value: true });
      assert.equal(reduced.pose, "WP03");
      reduced = step(reduced, { type: "reduce", source, value: false });
      assert.notEqual(reduced.status, "playing");
      assert.equal(step(reduced, { type: "resume" }), reduced);
    }
    let hidden = step(running, { type: "hidden", value: true });
    assert.equal(hidden.pose, running.pose);
    hidden = step(hidden, { type: "hidden", value: false });
    assert.equal(step(hidden, { type: "resume" }), hidden);
  }
  let state = step(Core.initialState(), { type: "review-set", reviewSet: "work-closing" });
  assert.equal(state.pose, "WP01"); assert.equal(state.resetPose, "WP01");
  state = step(state, { type: "pose", pose: "WP05" });
  assert.equal(state.scriptId, null);
  assert.equal(step(state, { type: "stop" }).pose, "WP01", "manual selection must retain the outfit reset");
  const legacy = step(state, { type: "review-set", reviewSet: "keyposes" });
  assert.equal(legacy.pose, "P00"); assert.equal(legacy.resetPose, "P00");
  assert.equal(step(step(legacy, { type: "pose", pose: "P01" }), { type: "stop" }).pose, "P00");
  const reduced = step(Core.initialState({ systemReducedMotion: true }), { type: "review-set", reviewSet: "work-closing" });
  assert.equal(reduced.pose, "WP03"); assert.equal(reduced.resetPose, "WP01");
});

const putdownPoses = ["WP03", "WP06", "WP07", "WP08", "WP09", "WP10", "WP11", "WP12", "WP13", "WP14", "W01"];
const putdownStarts = [0, 240, 420, 600, 780, 900, 1020, 1140, 1260, 1380, 1500];

test("work putdown imports distinguish W01 and nine added work poses without accepting unused IDs", () => {
  for (const [name, id] of [
    ["qiguang-work-outfit-c03-w01-e02-raw.png", "W01"],
    ["qiguang-work-book-lowering-c03-wp06-lower-raw.png", "WP06"],
    ["qiguang-work-book-support-release-c03-wp07-release-raw.png", "WP07"],
    ["qiguang-work-book-hand-release-c03-wp08-hand-release-raw.png", "WP08"],
    ...["WP09", "WP10", "WP11", "WP12", "WP13", "WP14"].map(id => ["qiguang-work-book-exit-c03-" + id.toLowerCase() + "-raw.png", id])
  ]) {
    assert.equal(Core.poseIdFromName(name), id);
    assert.equal(Core.validatePoseFile({ name, type: "image/png", size: 100 }), null);
  }
  for (const name of ["W00.png", "W02.png", "WP02.png", "WP15.png", "xW01.png", "W01-WP03.png",
    "W01-P01.png", "W01_W01.png", "W02-W01.png", "WP15-W01.png", "WP06-WP14.png"]) {
    assert.equal(Core.poseIdFromName(name), null, name);
    assert.ok(Core.validatePoseFile({ name, type: "image/png", size: 100 }), name);
  }
  assert.equal(Core.poseIdFromName("qiguang-master-c03-e02-raw.png"), "P00");
  assert.equal(Core.poseIdFromName("WP01.png"), "WP01");
});

test("work putdown needs exactly eleven sources and consumes the W01 terminal hold before completion", () => {
  assert.deepEqual(Core.getReviewSet("work-putdown").poseIds, putdownPoses);
  assert.deepEqual(Core.getReviewSet("work-putdown").scriptIds, ["work-putdown"]);
  assert.deepEqual(Core.requiredPoseIds("work-putdown"), ["W01", ...putdownPoses.slice(0, -1)]);
  const sequence = Core.getScript("work-putdown");
  assert.deepEqual(sequence.segments.map(segment => segment.pose), putdownPoses);
  assert.deepEqual(sequence.segments.map(segment => segment.durationMs), [240, 180, 180, 180, 120, 120, 120, 120, 120, 120, 360]);
  assert.deepEqual(sequence.segments.map(segment => segment.phase), ["enter", "lower-hands", "open-hand", "last-touch", "lower", "lower", "lower", "boundary-out", "boundary-out", "boundary-out", "idle-return"]);
  assert.equal(sequence.totalMs, 1860);
  assert.deepEqual([sequence.resetPose, sequence.fallback, sequence.finalPose], ["W01", "W01", "W01"]);
  for (const [index, start] of putdownStarts.entries()) {
    for (const at of [start, start + sequence.segments[index].durationMs - .001]) {
      const frame = Core.sample("work-putdown", at);
      assert.equal(frame.pose, putdownPoses[index]);
      assert.equal(frame.phaseIndex, index);
      assert.equal(frame.complete, false);
    }
  }
  assert.equal(Core.sample("work-putdown", 1500).phase, "idle-return");
  const final = tick(play("work-putdown"), 1860);
  assert.equal(final.pose, "W01"); assert.equal(final.status, "completed"); assert.equal(final.phaseIndex, 11);
  assert.equal(tick(final, 10000), final);
  assert.equal(step(final, { type: "play" }).pose, "WP03", "only explicit Play starts another pass");
});

test("every work putdown phase stops at W01 and manual changes invalidate the old playback run", () => {
  for (const [index, start] of putdownStarts.entries()) {
    const running = tick(play("work-putdown"), start + 50);
    assert.equal(running.pose, putdownPoses[index]);
    for (const state of [running, step(running, { type: "pause" })]) {
      const stopped = step(state, { type: "stop" });
      assert.equal(stopped.pose, "W01"); assert.equal(stopped.elapsedMs, 0);
      assert.equal(stopped.status, "stopped");
      assert.equal(tick(stopped, 1860, running.run), stopped);
      assert.equal(step(stopped, { type: "resume" }), stopped);
      const selectedPose = putdownPoses[(index + 1) % putdownPoses.length];
      const selected = step(state, { type: "pose", pose: selectedPose });
      assert.equal(selected.pose, selectedPose); assert.equal(selected.scriptId, null);
      assert.equal(selected.elapsedMs, 0); assert.equal(selected.resetPose, "W01");
      assert.equal(tick(selected, 1860, running.run), selected);
      assert.equal(step(selected, { type: "stop" }).pose, "W01");
    }
  }
});

test("work putdown pause preserves each remaining hold and only its fresh resumed run may tick", () => {
  for (const [index, start] of putdownStarts.entries()) {
    const edge = index + 1 < putdownStarts.length ? putdownStarts[index + 1] : 1860;
    const running = tick(play("work-putdown"), edge - 1);
    const paused = step(running, { type: "pause" });
    assert.equal(paused.pose, putdownPoses[index]); assert.equal(paused.elapsedMs, edge - 1);
    assert.equal(paused.phaseElapsedMs, edge - start - 1);
    assert.equal(tick(paused, 5000, running.run), paused);
    const resumed = step(paused, { type: "resume" });
    assert.equal(resumed.elapsedMs, paused.elapsedMs); assert.equal(resumed.phaseIndex, index);
    assert.equal(tick(resumed, 1860, running.run), resumed);
    const next = tick(resumed, edge);
    assert.equal(next.phaseIndex, index + 1);
    assert.equal(next.pose, putdownPoses[Math.min(index + 1, 10)]);
    assert.equal(next.complete, index === 10);
  }
});

test("work putdown reduced motion returns active sequences to W01 while hidden preserves the visible pose", () => {
  for (const [index, start] of putdownStarts.entries()) {
    const running = tick(play("work-putdown"), start + 50);
    for (const source of ["user", "system"]) {
      for (const state of [running, step(running, { type: "pause" })]) {
        let reduced = step(state, { type: "reduce", source, value: true });
        assert.equal(reduced.pose, "W01"); assert.equal(Core.blocked(reduced), true);
        assert.equal(tick(reduced, 1860, running.run), reduced);
        assert.equal(step(reduced, { type: "play" }), reduced);
        reduced = step(reduced, { type: "reduce", source, value: false });
        assert.equal(step(reduced, { type: "resume" }), reduced);
      }
    }
    let hidden = step(running, { type: "hidden", value: true });
    assert.equal(hidden.pose, putdownPoses[index]);
    assert.equal(step(hidden, { type: "play" }), hidden);
    hidden = step(hidden, { type: "hidden", value: false });
    assert.equal(step(hidden, { type: "resume" }), hidden);
    assert.equal(tick(hidden, 1860, running.run), hidden);
    const selected = step(running, { type: "pose", pose: putdownPoses[index] });
    assert.equal(step(selected, { type: "reduce", source: "user", value: true }).pose, putdownPoses[index]);
  }
  const ready = step(Core.initialState(), { type: "script", scriptId: "work-putdown" });
  assert.equal(ready.pose, "WP03");
  assert.equal(step(ready, { type: "reduce", source: "system", value: true }).pose, "W01");
});

test("work putdown group changes preserve the independent closing and base-outfit policies", () => {
  const groups = Object.keys(Core.REVIEW_SETS).filter(id => !["work-putdown", "work-close-putdown"].includes(id));
  assert.deepEqual(groups, ["keyposes", "book", "contact", "boundary", "cycle", "cycle-r02", "work-closing"]);
  for (const id of groups) {
    assert.equal(Core.getReviewSet(id).poseIds.includes("W01"), false);
    for (const scriptId of Core.getReviewSet(id).scriptIds) {
      assert.equal(Core.requiredPoseIds(scriptId).some(pose => pose === "W01" || /^WP(0[6-9]|1[0-4])$/.test(pose)), false);
    }
    for (const reduced of [false, true]) {
      let state = step(play("work-putdown"), { type: "reduce", source: "system", value: reduced });
      state = step(state, { type: "review-set", reviewSet: id });
      assert.equal(state.pose, id === "work-closing" ? (reduced ? "WP03" : "WP01") : "P00");
      assert.equal(state.resetPose, id === "work-closing" ? "WP01" : "P00");
      state = step(state, { type: "review-set", reviewSet: "work-putdown" });
      assert.equal(state.pose, "W01"); assert.equal(state.resetPose, "W01");
      assert.equal(state.scriptId, null); assert.equal(state.systemReducedMotion, reduced);
      assert.equal(step(state, { type: "resume" }), state);
    }
  }
  let both = step(play("work-putdown"), { type: "reduce", source: "system", value: true });
  both = step(both, { type: "reduce", source: "user", value: true });
  both = step(both, { type: "reduce", source: "user", value: false });
  assert.equal(Core.blocked(both), true); assert.equal(step(both, { type: "play" }), both);
});

test("joined work timeline uses each original once and consumes both endpoint holds", () => {
  const id = "work-close-putdown";
  const poses = ["WP01", "WP04", "WP05", ...putdownPoses];
  const edges = [0, 240, 480, 660, 1200, 1380, 1560, 1740, 1860, 1980, 2100, 2220, 2340, 2460, 2820];
  assert.deepEqual(Core.getReviewSet(id).poseIds, poses);
  assert.deepEqual(Core.requiredPoseIds(id).sort(), [...poses].sort());
  for (const [index, pose] of poses.entries()) {
    for (const time of [edges[index], edges[index + 1] - 0.001]) {
      const frame = Core.sample(id, time);
      assert.deepEqual([frame.pose, frame.phaseIndex, frame.complete], [pose, index, false]);
    }
  }
  const complete = tick(play(id), 2820);
  assert.deepEqual([complete.pose, complete.phaseIndex, complete.status], ["W01", 14, "completed"]);
  assert.equal(step(complete, { type: "play" }).pose, "WP01");
});

test("joined work controls invalidate ticks from the interrupted run on either side of WP03", () => {
  for (const elapsed of [500, 660, 1200, 2460]) {
    const running = tick(play("work-close-putdown"), elapsed);
    for (const [event, pose] of [
      [{ type: "stop" }, "W01"],
      [{ type: "pose", pose: "WP13" }, "WP13"],
      [{ type: "review-set", reviewSet: "work-closing" }, "WP01"],
      [{ type: "review-set", reviewSet: "work-putdown" }, "W01"],
      [{ type: "reduce", source: "user", value: true }, "W01"],
      [{ type: "hidden", value: true }, running.pose]
    ]) {
      const cancelled = step(running, event);
      assert.equal(cancelled.pose, pose);
      assert.equal(tick(cancelled, 2820, running.run), cancelled);
      assert.equal(step(cancelled, { type: "resume" }), cancelled);
    }
  }
});
