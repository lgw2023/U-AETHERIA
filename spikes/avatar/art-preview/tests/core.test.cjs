"use strict";

const assert = require("node:assert/strict");
const { test } = require("node:test");
const {
  EXPRESSION_IDS,
  MAX_FILE_BYTES,
  getPlaybackState,
  getArtworkFrame,
  validateImportFile
} = require("../preview-core.js");

test("motion requires an explicit request and respects each independent suspension", () => {
  assert.equal(getPlaybackState({}).playing, false);
  assert.equal(getPlaybackState({ playRequested: true }).playing, true);
  for (const [key, reason] of [
    ["systemReducedMotion", "system-reduced"],
    ["userReducedMotion", "user-reduced"],
    ["hidden", "hidden"],
    ["assetLoading", "loading"]
  ]) {
    const blocked = getPlaybackState({ playRequested: true, [key]: true });
    assert.equal(blocked.playing, false, key);
    assert.equal(blocked.reason, reason, key);
    assert.equal(getPlaybackState({ playRequested: false, [key]: false }).playing, false);
  }
  assert.equal(getPlaybackState({
    playRequested: true,
    systemReducedMotion: true,
    userReducedMotion: true,
    hidden: true,
    assetLoading: true
  }).reason, "system-reduced");
});

test("one explicit stop remains stopped through all suspension combinations", () => {
  for (let flags = 0; flags < 16; flags++) {
    const result = getPlaybackState({
      playRequested: false,
      systemReducedMotion: Boolean(flags & 1),
      userReducedMotion: Boolean(flags & 2),
      hidden: Boolean(flags & 4),
      assetLoading: Boolean(flags & 8)
    });
    assert.equal(result.playing, false, `suspension mask ${flags}`);
  }
});

test("the eight documented expressions select distinct 4 by 2 cells without changing scale", () => {
  const expected = ["smile", "calm", "surprise", "shy", "pout", "laugh", "serious", "sad"];
  assert.deepEqual(Array.from(EXPRESSION_IDS), expected);
  const frames = expected.map(expression => getArtworkFrame({
    width: 1200, height: 800, layout: "sheet-4x2", expression
  }));
  assert.deepEqual(frames.map(frame => frame.sourceRect), [
    { x: 0, y: 0, width: 300, height: 400 },
    { x: 300, y: 0, width: 300, height: 400 },
    { x: 600, y: 0, width: 300, height: 400 },
    { x: 900, y: 0, width: 300, height: 400 },
    { x: 0, y: 400, width: 300, height: 400 },
    { x: 300, y: 400, width: 300, height: 400 },
    { x: 600, y: 400, width: 300, height: 400 },
    { x: 900, y: 400, width: 300, height: 400 }
  ]);
  for (const frame of frames) {
    assert.deepEqual(frame.viewport, { left: 0, top: 0, width: 100, height: 100 });
  }
});

test("single images and non-portrait cells fit inside the canvas without stretching", () => {
  const portrait = getArtworkFrame({ width: 600, height: 800, layout: "single", expression: "sad" });
  assert.deepEqual(portrait.sourceRect, { x: 0, y: 0, width: 600, height: 800 });
  assert.equal(portrait.index, 0);
  assert.deepEqual(portrait.viewport, { left: 0, top: 0, width: 100, height: 100 });

  // A square is narrower than the full canvas vertically; its displayed width/height stays 1.
  const square = getArtworkFrame({ width: 400, height: 400, layout: "single", expression: "smile" });
  assert.deepEqual(square.viewport, { left: 0, top: 12.5, width: 100, height: 75 });

  // A wide cell is centered, not cropped to a different silhouette in each expression.
  const wide = getArtworkFrame({ width: 1600, height: 400, layout: "sheet-4x2", expression: "sad" });
  assert.deepEqual(wide.sourceRect, { x: 1200, y: 200, width: 400, height: 200 });
  assert.deepEqual(wide.viewport, { left: 0, top: 31.25, width: 100, height: 37.5 });
});

test("ambiguous layouts and invalid image dimensions fail before any cropping", () => {
  const valid = { width: 1200, height: 800, layout: "sheet-4x2", expression: "smile" };
  for (const patch of [
    { width: 0 }, { height: -1 }, { width: NaN }, { height: Infinity },
    { width: 1199 }, { height: 799 }, { width: 1200.5 },
    { layout: "auto" }, { expression: "unknown" }
  ]) {
    assert.throws(() => getArtworkFrame({ ...valid, ...patch }), RangeError, JSON.stringify(patch));
  }
});

test("file selection accepts only supported image types within the import budget", () => {
  for (const [name, type] of [
    ["portrait.png", "image/png"],
    ["portrait.jpg", "image/jpeg"],
    ["portrait.webp", "image/webp"]
  ]) {
    assert.equal(validateImportFile({ name, type, size: 100 }), null, type);
  }
  assert.ok(validateImportFile({ name: "vector.svg", type: "image/svg+xml", size: 100 }));
  assert.ok(validateImportFile({ name: "empty.png", type: "image/png", size: 0 }));
  assert.ok(validateImportFile({ name: "large.png", type: "image/png", size: MAX_FILE_BYTES + 1 }));
  assert.equal(validateImportFile({ name: "boundary.png", type: "image/png", size: MAX_FILE_BYTES }), null);
});
