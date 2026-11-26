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
