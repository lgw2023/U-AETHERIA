"use strict";
const assert = require("node:assert/strict");
const { test, before, after } = require("node:test");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const Core = require("../studio-core.js");
const Reference = require("../studio-reference.js");
const PoseCore = require("../pose-preview-core.js");
const root = path.resolve(__dirname, "../../../..");
const allowSynthetic = { allowSynthetic: true };
const step = Core.transition;
let temporary, source, manifest, workSource, workManifest;

before(() => {
  // Use the existing W06 producer. These geometric files are deliberately
  // synthetic; no checked artwork or invented original hash is used by tests.
  temporary = fs.mkdtempSync(path.join(os.tmpdir(), "studio-core-test-"));
  const bundle = path.join(temporary, "sample");
  execFileSync("python3", ["-B", path.join(root, "spikes/avatar/pet/qiguang_sample.py"),
    "prepare", "--synthetic", "--output", bundle], { cwd: root, stdio: "pipe" });
  source = new Map([["sample.json", fs.readFileSync(path.join(bundle, "sample.json"))]]);
  for (const name of fs.readdirSync(path.join(bundle, "images"))) {
    source.set("images/" + name, fs.readFileSync(path.join(bundle, "images", name)));
  }
  manifest = JSON.parse(source.get("sample.json"));
  const workBundle = path.join(temporary, "work-sample");
  execFileSync("python3", ["-B", path.join(root, "spikes/avatar/pet/qiguang_work_sample.py"),
    "prepare", "--synthetic", "--output", workBundle], { cwd: root, stdio: "pipe" });
  workSource = new Map([["sample.json", fs.readFileSync(path.join(workBundle, "sample.json"))]]);
  for (const name of fs.readdirSync(path.join(workBundle, "images"))) {
    workSource.set("images/" + name, fs.readFileSync(path.join(workBundle, "images", name)));
  }
  workManifest = JSON.parse(workSource.get("sample.json"));
});
after(() => { if (temporary) fs.rmSync(temporary, { recursive: true, force: true }); });

function file(relative, data, directory = "") {
  const bytes = Buffer.from(data);
  return { name: path.posix.basename(relative), size: bytes.length,
    type: relative.endsWith(".png") ? "image/png" : "application/json",
    webkitRelativePath: directory ? directory + "/" + relative : "",
    relativePath: directory ? "" : relative,
    arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.length) };
}
function files(change, directory = "") {
  return selectedFiles(source, manifest, change, directory);
}
function workFiles(change, directory = "") {
  return selectedFiles(workSource, workManifest, change, directory);
}
function selectedFiles(sourceFiles, sourceManifest, change, directory) {
  const inputs = new Map(sourceFiles);
  if (change) {
    const data = structuredClone(sourceManifest);
    change(data, inputs);
    inputs.set("sample.json", Buffer.from(JSON.stringify(data)));
  }
  return [...inputs].map(([relative, data]) => file(relative, data, directory));
}
function fails(code) { return error => error instanceof Core.StudioError && error.code === code; }
function loaded(preview, state = Core.initialState()) {
  state = step(state, { type: "load-start" });
  return step(state, { type: "load-success", generation: state.loadGeneration, preview });
}
function receipt(state, type) {
  return { type, profileId: state.pending.profileId, generation: state.pending.generation, previewId: state.pending.previewId, route: state.pending.route };
}
function applied(preview, state) {
  state = step(loaded(preview, state), { type: "apply" });
  state = step(state, receipt(state, "first-frame"));
  return step(state, receipt(state, "binding-confirmed"));
}
const a = Object.freeze({ id: "candidate-a", neutral: "full/E02" });
const b = Object.freeze({ id: "candidate-b", neutral: "full/E02" });

test("public reference is reproducible and retains the shared R02 timing and original neutral alias", () => {
  const result = JSON.parse(execFileSync("python3", ["-B",
    path.join(root, "spikes/avatar/art-preview/export-studio-reference.py"), "--check"], { cwd: root, encoding: "utf8" }));
  assert.deepEqual([result.routes, result.unique_png, result.segments, result.configured_ms, result.original_files_read],
    [43, 42, 32, 8360, 0]);
  const script = PoseCore.getScript("cycle-r02-full");
  assert.deepEqual(Reference.cycle.segments, script.segments.map(segment => ({
    pose: segment.pose, phase: segment.phase, route: "cycle/" + segment.pose, duration_ms: segment.durationMs
  })));
  assert.equal(Reference.cycle.total_ms, script.totalMs);
  assert.deepEqual(Reference.assets["full/E02"], Reference.assets["cycle/P00"]);
  assert.equal(Reference.assets["full/E02"].sha256,
    "e061136b383253a23d26cc98d4b6b1f869d3d27a034b588e569310083e962d63");
  assert.equal(Reference.provenance.semantic_routes["cycle/B02"], "book.B02");
  assert.equal(Object.keys(Reference.sourceFilesBySha256).length, 42);
  assert.equal(Object.isFrozen(Reference.cycle.segments[0]), true);
  assert.deepEqual(result.work_closing, { routes: 4, unique_png: 4, segments: 4, configured_ms: 1200 });
  const work = Reference.workClosing, workScript = PoseCore.getScript("work-close");
  assert.equal(work.sampleSchema, "qiguang-work-closing-sample/v1");
  assert.deepEqual(work.sequence.segments, workScript.segments.map(segment => ({
    pose: segment.pose, phase: segment.phase, route: "work/" + segment.pose, duration_ms: segment.durationMs
  })));
  assert.deepEqual([work.sequence.total_ms, Object.keys(work.assets).length,
    Object.keys(work.sourceFilesBySha256).length, work.provenance.review_index.source_checks.field_bindings], [1200, 4, 4, 13]);
  assert.deepEqual(work.controlPolicy, { entry: "work/WP01", stop: "work/WP01", complete: "work/WP03",
    reduced: "work/WP03", hidden: "cancel-and-keep-current", pause_resume: false });
  assert.equal(Object.isFrozen(work.sequence.segments[0]), true);
});

test("a real W06 synthetic directory requires explicit opt-in and returns 43 routes backed by 42 files", async () => {
  const selected = files(null, "private-directory-name");
  await assert.rejects(Core.verifyBundle(selected), fails("synthetic-disabled"));
  await assert.rejects(Core.verifyBundle(selected, { allowSynthetic: "true" }), fails("synthetic-disabled"));
  const preview = await Core.verifyBundle(selected, allowSynthetic);
  assert.equal(preview.kind, "bundle");
  assert.equal(preview.inputKind, "synthetic");
  assert.deepEqual(preview.metadata.capabilities,
    { fullExpressions: 8, halfExpressions: 8, staticPoses: 0, cycleSegments: 32, cycleMs: 8360 });
  assert.equal(preview.profileId, "c03");
  assert.equal(preview.entry, "full/E02");
  assert.equal(preview.playback.scriptId, "cycle-r02-full");
  assert.equal(preview.metadata.semanticRoutes, 43);
  assert.equal(preview.metadata.uniquePng, 42);
  assert.equal(preview.metadata.originalArtReviewedByThisTool, false);
  assert.equal(preview.filesByRoute["full/E02"], preview.filesByRoute["cycle/P00"]);
  assert.equal(new Set(Object.values(preview.filesByRoute)).size, 42);
  assert.equal(JSON.stringify(preview.metadata).includes("private-directory-name"), false);
  assert.equal(Object.hasOwn(preview, "urls"), false, "verified handles do not allocate rendering resources");
});

test("flat multi-file selection and directory selection yield the same semantic candidate", async () => {
  const flat = files().map(item => ({ ...item, relativePath: "" }));
  const first = await Core.verifyBundle(flat, allowSynthetic);
  const second = await Core.verifyBundle(files(null, "different-directory"), allowSynthetic);
  assert.equal(first.id, second.id);
  assert.deepEqual(first.assets, second.assets);
  assert.equal(first.filesByRoute["half/E08"].name, second.filesByRoute["half/E08"].name);
});

test("the import is closed over one manifest and 42 physical images", async () => {
  await assert.rejects(Core.verifyBundle(files().slice(1), allowSynthetic), fails("bundle-count"));
  await assert.rejects(Core.verifyBundle([...files(), file("extra.png", Buffer.from("extra"))], allowSynthetic), fails("bundle-count"));
  const duplicate = files(); duplicate[2] = duplicate[1];
  await assert.rejects(Core.verifyBundle(duplicate, allowSynthetic), fails("duplicate-path"));
  const normalized = files(); normalized[2] = { ...normalized[1], relativePath: normalized[1].name };
  await assert.rejects(Core.verifyBundle(normalized, allowSynthetic), fails("duplicate-path"));
  const missing = files(); missing[1] = file("images/" + "f".repeat(64) + ".png", Buffer.from("unregistered"));
  await assert.rejects(Core.verifyBundle(missing, allowSynthetic), fails("file-inventory"));
});

test("paths are relative, contained, consistent and absent from error text", async () => {
  for (const bad of ["../private/sample.json", "/private/sample.json", "C:\\private\\sample.json", "x/./sample.json"]) {
    const input = files(); input[0] = { ...input[0], relativePath: bad };
    let caught;
    try { await Core.verifyBundle(input, allowSynthetic); } catch (error) { caught = error; }
    assert.equal(caught.code, "file-path");
    assert.equal(caught.message.includes("private"), false);
  }
  const mixed = files(null, "one"); mixed[1] = { ...mixed[1], webkitRelativePath: "two/images/" + mixed[1].name };
  await assert.rejects(Core.verifyBundle(mixed, allowSynthetic), fails("file-path"));
});

test("bound sizes and read lengths fail before any candidate can be returned", async () => {
  let read = 0;
  const input = files(); input[1] = { ...input[1], size: Core.MAX_PNG_BYTES + 1,
    arrayBuffer: async () => { read++; return new ArrayBuffer(0); } };
  await assert.rejects(Core.verifyBundle(input, allowSynthetic), fails("bundle-size"));
  assert.equal(read, 0);
  const changed = files(); changed[0] = { ...changed[0], arrayBuffer: async () => new ArrayBuffer(1) };
  await assert.rejects(Core.verifyBundle(changed, allowSynthetic), fails("file-read"));
  const unavailable = files(); unavailable[0] = { ...unavailable[0], arrayBuffer: async () => { throw new Error("private-path"); } };
  await assert.rejects(Core.verifyBundle(unavailable, allowSynthetic), error => fails("file-read")(error) && !error.message.includes("private-path"));
});

test("duplicate JSON fields and malformed JSON do not silently overwrite a manifest declaration", async () => {
  for (const content of ['{"schema":', source.get("sample.json").toString().replace('"schema":', '"schema":"ignored", "schema":')]) {
    const input = files(); input[0] = file("sample.json", Buffer.from(content));
    await assert.rejects(Core.verifyBundle(input, allowSynthetic), fails("manifest-json"));
  }
});

test("timeline, source hashes and route membership must retain the accepted contract", async () => {
  await assert.rejects(Core.verifyBundle(files(data => { data.cycle.segments[0].duration_ms++;
    data.cycle.segments[1].duration_ms--; }), allowSynthetic), fails("timing"));
  await assert.rejects(Core.verifyBundle(files(data => { data.provenance.timing_source.sha256 = "0".repeat(64); }), allowSynthetic), fails("provenance"));
  await assert.rejects(Core.verifyBundle(files(data => { data.provenance.semantic_routes["cycle/B02"] = "turnaround.B02"; }), allowSynthetic), fails("provenance"));
  await assert.rejects(Core.verifyBundle(files(data => { data.expressions.half.E07 = "full/E07"; }), allowSynthetic), fails("mapping"));
  await assert.rejects(Core.verifyBundle(files(data => { delete data.assets["cycle/M02"]; }), allowSynthetic), fails("routes"));
});

test("synthetic identity cannot become original by relabeling and the single-image path has no synthetic bypass", async () => {
  await assert.rejects(Core.verifyBundle(files(data => { data.input_kind = "original"; }), allowSynthetic), fails("intake"));
  await assert.rejects(Core.verifyBundle(files(data => { data.provenance.input_verification.original_files_read = 1; }), allowSynthetic), fails("intake"));
  const input = file("C03.png", source.get(manifest.assets["full/E02"].path));
  await assert.rejects(Core.verifyReference(input, allowSynthetic), fails("original-identity"));
  await assert.rejects(Core.verifyReference(null), fails("file-type"));
  const wrongBytes = { ...input, size: Reference.assets["full/E02"].bytes };
  await assert.rejects(Core.verifyReference(wrongBytes), fails("file-read"));
});

test("native and browser original-intake contracts agree, and a valid receipt never substitutes for PNG bytes", async () => {
  // A metadata-only claim is checked by the existing native validator as an
  // independent compatibility oracle. Deliberately wrong PNG bytes must still
  // fail; this is not a positive original-art test or an original sample output.
  const results = Object.entries(Reference.provenance.semantic_routes).map(([route, id]) => {
    const item = Reference.assets[route], filename = Reference.sourceFilesBySha256[item.sha256][0];
    return { id, required: true, status: "verified", expected: { bytes: item.bytes, sha256: item.sha256 },
      matches: [{ root: 1, filename, status: "read", bytes: item.bytes, sha256: item.sha256 }] };
  });
  const receipt = { status: "verified", required_missing: 0, semantic_assets: 43,
    required_semantic_assets: 43, unique_sha256: 42, roots_supplied: 1,
    counts: { verified: 43, missing: 0, mismatch: 0, conflict: 0 }, results,
    files_read: 42, files_checked: 42 };
  execFileSync("python3", ["-B", "-c",
    "import json,sys; sys.path.insert(0,'spikes/avatar'); from pet import qiguang_sample as s; i,c,r,p=s._recipe(); s._verify_intake(json.load(sys.stdin),i,r)"],
  { cwd: root, input: JSON.stringify(receipt), stdio: ["pipe", "pipe", "pipe"] });
  function claimed(change) {
    return files((data, inputs) => {
      data.input_kind = "original";
      data.assets = structuredClone(Reference.assets);
      data.provenance.input_verification = structuredClone(receipt);
      if (change) change(data.provenance.input_verification);
      inputs.clear();
      for (const item of Object.values(data.assets)) inputs.set(item.path, Buffer.from("deliberately-not-original-png"));
    });
  }
  await assert.rejects(Core.verifyBundle(claimed()), fails("file-size"));
  await assert.rejects(Core.verifyBundle(claimed(value => { value.results[1] = value.results[0]; })), fails("intake"));
  await assert.rejects(Core.verifyBundle(claimed(value => { value.results[0].matches[0].filename = "unregistered.png"; })), fails("intake"));
  await assert.rejects(Core.verifyBundle(claimed(value => { value.files_read--; })), fails("intake"));
});

test("route dimensions, aliases and file data are checked separately from manifest claims", async () => {
  await assert.rejects(Core.verifyBundle(files(data => { data.assets["half/E01"].height = 248; }), allowSynthetic), fails("dimensions"));
  await assert.rejects(Core.verifyBundle(files(data => { data.assets["cycle/P00"] = data.assets["full/E01"]; }), allowSynthetic), fails("neutral-alias"));
  const identity = manifest.assets["full/E01"].sha256;
  await assert.rejects(Core.verifyBundle(files((data, inputs) => {
    const existing = inputs.get("images/" + identity + ".png"), wrong = "0".repeat(64);
    inputs.delete("images/" + identity + ".png"); inputs.set("images/" + wrong + ".png", existing);
    for (const item of Object.values(data.assets)) if (item.sha256 === identity) {
      item.path = "images/" + wrong + ".png"; item.sha256 = wrong;
    }
  }), allowSynthetic), fails("file-hash"));
  await assert.rejects(Core.verifyBundle(files((data, inputs) => {
    const item = data.assets["full/E01"], png = Buffer.from(inputs.get(item.path));
    png[20] ^= 1; inputs.set(item.path, png);
  }), allowSynthetic), fails("png-crc"));
});

test("PNG structural checks reject truncation and complete containers without image data", () => {
  const valid = source.get(manifest.assets["full/E02"].path);
  assert.deepEqual(Core.pngInfo(valid), { width: 186, height: 248 });
  assert.throws(() => Core.pngInfo(valid.subarray(0, valid.length - 1)), fails("png-format"));
  const headerAndEnd = Buffer.concat([valid.subarray(0, 33), valid.subarray(valid.length - 12)]);
  assert.throws(() => Core.pngInfo(headerAndEnd), fails("png-format"));
});

test("loading a preview and receiving its first frame cannot change confirmed state", () => {
  let state = applied(a);
  state = loaded(b, state);
  assert.equal(state.confirmed, a); assert.equal(state.preview, b);
  state = step(state, { type: "apply" });
  const early = step(state, receipt(state, "binding-confirmed"));
  assert.equal(early, state, "binding confirmation before a first frame is ignored");
  state = step(state, receipt(state, "first-frame"));
  assert.equal(state.phase, "awaiting-confirmation");
  assert.equal(state.confirmed, a);
  state = step(state, receipt(state, "binding-confirmed"));
  assert.equal(state.phase, "applied"); assert.equal(state.confirmed, b);
});

test("both receipt generation and preview identity must match the current application", () => {
  let state = step(loaded(a), { type: "apply" });
  const valid = receipt(state, "first-frame");
  assert.equal(step(state, { ...valid, generation: valid.generation - 1 }), state);
  assert.equal(step(state, { ...valid, previewId: b.id }), state);
  state = step(state, valid);
  const confirmed = receipt(state, "binding-confirmed");
  assert.equal(step(state, { ...confirmed, generation: confirmed.generation + 1 }), state);
  assert.equal(step(state, { ...confirmed, previewId: b.id }), state);
  const finished = step(state, confirmed);
  assert.equal(step(finished, { ...valid, type: "apply-failure" }), finished);
});

test("new imports invalidate old load and application callbacks atomically", () => {
  let state = applied(a);
  state = step(loaded(b, state), { type: "apply" });
  const oldReceipt = receipt(state, "first-frame");
  state = step(state, { type: "load-start" });
  const firstLoad = state.loadGeneration;
  state = step(state, { type: "load-start" });
  assert.equal(step(state, { type: "load-success", generation: firstLoad, preview: b }), state);
  assert.equal(step(state, { type: "load-failure", generation: firstLoad }), state);
  assert.equal(step(state, oldReceipt), state);
  state = step(state, { type: "load-success", generation: state.loadGeneration, preview: a });
  assert.equal(state.confirmed, a); assert.equal(state.preview, a); assert.equal(state.pending, null);
});

test("failed decode or application keeps the previously confirmed candidate", () => {
  let state = applied(a);
  state = step(state, { type: "load-start" });
  state = step(state, { type: "load-failure", generation: state.loadGeneration, code: "decode", message: "PNG 解码失败" });
  assert.equal(state.confirmed, a); assert.equal(state.preview, a); assert.equal(Core.canApply(state), true);
  state = step(state, { type: "apply" });
  assert.equal(state.error, null); assert.equal(state.confirmed, a);
  assert.equal(state.pending.preview, a, "a failed replacement does not lock the last verified preview");
  state = step(state, receipt(state, "first-frame"));
  assert.equal(state.confirmed, a);
  state = step(state, receipt(state, "binding-confirmed"));
  assert.equal(state.phase, "applied");
  state = step(loaded(b, state), { type: "apply" });
  state = step(state, receipt(state, "first-frame"));
  state = step(state, { ...receipt(state, "apply-failure"), code: "renderer-failed" });
  assert.equal(state.phase, "failed"); assert.equal(state.confirmed, a); assert.equal(state.preview, b);
  assert.equal(Core.canApply(state), true, "an explicitly retried prototype application may start a new request");
});

test("cancelled applications cannot revive even when the same candidate is applied again", () => {
  let state = step(loaded(b, applied(a)), { type: "apply" });
  const first = receipt(state, "first-frame"), late = receipt(state, "binding-confirmed");
  state = step(state, first);
  state = step(state, { type: "cancel" });
  assert.equal(state.confirmed, a);
  assert.equal(step(state, late), state);
  state = step(state, { type: "apply" });
  assert.notEqual(state.pending.generation, late.generation);
  assert.equal(step(state, first), state); assert.equal(step(state, late), state);
  state = step(state, receipt(state, "first-frame"));
  assert.equal(step(state, late), state);
  assert.equal(step(state, receipt(state, "binding-confirmed")).confirmed, b);
});

test("unavailable, unsupported and restricted candidates cannot apply or accept an outstanding receipt", () => {
  for (const status of ["unsupported", "missing", "restricted"]) {
    let state = step(loaded(b, applied(a)), { type: "apply" });
    const old = receipt(state, "first-frame");
    state = step(state, { type: "set-availability", status });
    assert.equal(Core.canApply(state), false); assert.equal(state.phase, status);
    assert.equal(step(state, { type: "apply" }), state); assert.equal(step(state, old), state);
    assert.equal(state.confirmed, a);
    state = step(state, { type: "set-availability", status: "available" });
    assert.equal(Core.canApply(state), true);
  }
});

test("clear keeps confirmed, reset releases all candidates and invalidates old generations without mutating input", () => {
  const starting = Object.freeze(applied(a));
  let state = step(loaded(b, starting), { type: "apply" });
  const old = receipt(state, "binding-confirmed"), oldLoad = state.loadGeneration;
  state = step(state, { type: "clear" });
  assert.equal(state.preview, null); assert.equal(state.confirmed, a); assert.equal(state.pending, null);
  assert.equal(step(state, old), state);
  state = step(state, { type: "reset" });
  assert.equal(state.confirmed, null); assert.equal(state.phase, "empty");
  assert.equal(step(state, { type: "load-success", generation: oldLoad, preview: b }), state);
  assert.equal(step(state, old), state);
  assert.equal(starting.confirmed, a); assert.equal(starting.phase, "applied");
});

test("the actual work producer imports as four poses without borrowing C03 expressions or its neutral route", async () => {
  await assert.rejects(Core.verifyBundle(workFiles()), fails("synthetic-disabled"));
  const preview = await Core.verifyBundle(workFiles(null, "work-private-directory"), allowSynthetic);
  assert.equal(preview.profileId, "work-closing");
  assert.equal(preview.metadata.profileId, "work-closing");
  assert.equal(preview.entry, "work/WP01");
  assert.equal(preview.neutral, preview.entry);
  assert.deepEqual(preview.poses, { WP01: "work/WP01", WP04: "work/WP04", WP05: "work/WP05", WP03: "work/WP03" });
  assert.deepEqual(preview.expressions, { full: {}, half: {} });
  assert.deepEqual(preview.metadata.capabilities,
    { fullExpressions: 0, halfExpressions: 0, staticPoses: 4, cycleSegments: 4, cycleMs: 1200 });
  assert.deepEqual(preview.playback, { reviewSet: "work-closing", scriptId: "work-close", routePrefix: "work",
    controlPolicy: Reference.workClosing.controlPolicy });
  assert.deepEqual(preview.cycle, workManifest.sequence);
  assert.equal(preview.metadata.semanticRoutes, 4);
  assert.equal(preview.metadata.uniquePng, 4);
  assert.equal(new Set(Object.values(preview.filesByRoute)).size, 4);
  assert.equal(preview.metadata.sourceIndexSha256, Reference.workClosing.provenance.review_index.sha256);
  assert.equal(preview.metadata.sourceTimingSha256, Reference.workClosing.provenance.timing_source.sha256);
  assert.equal(preview.metadata.originalArtReviewedByThisTool, false);
  assert.equal(JSON.stringify(preview.metadata).includes("work-private-directory"), false);
  const flat = workFiles().map(item => ({ ...item, relativePath: "" }));
  assert.equal((await Core.verifyBundle(flat, allowSynthetic)).id, preview.id);
});

test("sample schema selects its own exact file inventory and the profiles cannot be mixed", async () => {
  await assert.rejects(Core.verifyBundle(workFiles(data => { data.schema = Reference.sampleSchema; }), allowSynthetic), fails("bundle-count"));
  await assert.rejects(Core.verifyBundle(files(data => { data.schema = Reference.workClosing.sampleSchema; }), allowSynthetic), fails("bundle-count"));
  await assert.rejects(Core.verifyBundle(workFiles(data => { data.neutral = "full/E02"; }), allowSynthetic), fails("manifest-schema"));
  await assert.rejects(Core.verifyBundle(workFiles().slice(0, 4), allowSynthetic), fails("bundle-count"));
  await assert.rejects(Core.verifyBundle([...workFiles(), file("extra.png", "extra")], allowSynthetic), fails("bundle-count"));
  await assert.rejects(Core.verifyBundle(workFiles(data => { data.assets["full/E02"] = data.assets["work/WP01"]; }), allowSynthetic), fails("routes"));
  await assert.rejects(Core.verifyBundle(workFiles(data => { data.assets["work/WP04"] = data.assets["work/WP01"]; }), allowSynthetic), fails("file-inventory"));
  const duplicate = workFiles(); duplicate[2] = duplicate[1];
  await assert.rejects(Core.verifyBundle(duplicate, allowSynthetic), fails("duplicate-path"));
  const mixed = workFiles(null, "one"); mixed[1] = { ...mixed[1], webkitRelativePath: "two/images/" + mixed[1].name };
  await assert.rejects(Core.verifyBundle(mixed, allowSynthetic), fails("file-path"));
  const escape = workFiles(); escape[1] = { ...escape[1], relativePath: "../" + escape[1].name };
  await assert.rejects(Core.verifyBundle(escape, allowSynthetic), fails("file-path"));
});

test("work timing, control endpoints and source provenance remain bound to their accepted recipe", async () => {
  const mutations = [
    ["timing", data => { data.sequence.segments.reverse(); }],
    ["timing", data => { data.sequence.segments[2].duration_ms++; data.sequence.segments[3].duration_ms--; }],
    ["mapping", data => { data.control_policy.stop = "work/WP03"; }],
    ["mapping", data => { data.control_policy.hidden = "cancel-and-reset"; }],
    ["mapping", data => { data.control_policy.pause_resume = 0; }],
    ["provenance", data => { data.provenance.extra = "undeclared"; }],
    ["provenance", data => { data.provenance.review_index.source_checks.source_records = true; }],
    ["provenance", data => { data.provenance.semantic_routes["work/WP04"] = "work.WP05"; }],
    ["provenance", data => { data.provenance.timing_source.sha256 = "0".repeat(64); }],
    ["source-commit", data => { data.source_commit = "unknown"; }]
  ];
  for (const [code, change] of mutations) await assert.rejects(Core.verifyBundle(workFiles(change), allowSynthetic), fails(code));
});

test("work JSON preserves strict integer counters and rejects duplicate keys before import", async () => {
  const text = workSource.get("sample.json").toString();
  for (const content of [
    text.replace(/"duration_ms": 240/, '"duration_ms": 240.0'),
    text.replace(/"total_ms": 1200/, '"total_ms": 1.2e3'),
    text.replace('"schema":', '"schema":"ignored", "schema":')
  ]) {
    const input = workFiles(); input[0] = file("sample.json", content);
    await assert.rejects(Core.verifyBundle(input, allowSynthetic), fails("manifest-json"));
  }
  const tooLarge = workFiles(); tooLarge[0] = file("sample.json", text + " ".repeat(1024 * 1024));
  await assert.rejects(Core.verifyBundle(tooLarge, allowSynthetic), fails("file-size"));
});

function workOriginalReceipt() {
  const recipe = Reference.workClosing;
  const results = Object.entries(recipe.provenance.semantic_routes).map(([route, id]) => {
    const item = recipe.assets[route], filename = recipe.sourceFilesBySha256[item.sha256][0];
    return { id, required: true, status: "verified", expected: { bytes: item.bytes, sha256: item.sha256 },
      matches: [{ root: 1, filename, status: "read", bytes: item.bytes, sha256: item.sha256 }] };
  });
  return { status: "verified", selected_groups: ["work-closing"], required_missing: 0, semantic_assets: 4,
    required_semantic_assets: 4, unique_sha256: 4, roots_supplied: 1, files_read: 4, files_checked: 4,
    counts: { verified: 4, missing: 0, mismatch: 0, conflict: 0 }, results };
}

test("a four-source intake claim cannot turn geometric pixels into approved original art", async () => {
  const receipt = workOriginalReceipt();
  execFileSync("python3", ["-B", "-c",
    "import json,sys; sys.path.insert(0,'spikes/avatar'); from pet import qiguang_work_sample as s; i,c,r,p=s._recipe(); s._verify_intake(json.load(sys.stdin),i,r)"],
  { cwd: root, input: JSON.stringify(receipt), stdio: ["pipe", "pipe", "pipe"] });
  const claimed = change => workFiles(data => {
    data.input_kind = "original";
    data.provenance.input_verification = structuredClone(receipt);
    for (const item of Object.values(data.assets)) { item.width = 1086; item.height = 1448; }
    if (change) change(data.provenance.input_verification);
  });
  await assert.rejects(Core.verifyBundle(claimed()), fails("original-identity"));
  const changes = [
    value => { value.extra = true; },
    value => { value.selected_groups = ["native-sample"]; },
    value => { value.results[0].extra = true; },
    value => { value.results[0].matches[0].extra = true; },
    value => { value.results[0].matches.push(structuredClone(value.results[0].matches[0])); },
    value => { value.results[1] = value.results[0]; },
    value => { value.results[0].matches[0].filename = "renamed.png"; },
    value => { value.files_read = 3; },
    value => { value.required_missing = false; }
  ];
  for (const change of changes) await assert.rejects(Core.verifyBundle(claimed(change)), fails("intake"));
  await assert.rejects(Core.verifyBundle(workFiles(data => { data.input_kind = "original"; }), allowSynthetic), fails("intake"));
  await assert.rejects(Core.verifyBundle(workFiles((data, inputs) => {
    const entry = data.assets["work/WP01"], content = inputs.get(entry.path);
    inputs.delete(entry.path);
    entry.sha256 = Reference.workClosing.assets["work/WP01"].sha256;
    entry.path = `images/${entry.sha256}.png`; inputs.set(entry.path, content);
  }), allowSynthetic), fails("original-identity"));
});

test("work image dimensions, PNG integrity and content hashes are verified independently", async () => {
  await assert.rejects(Core.verifyBundle(workFiles(data => { data.assets["work/WP05"].height = 1448; }), allowSynthetic), fails("dimensions"));
  await assert.rejects(Core.verifyBundle(workFiles((data, inputs) => {
    const entry = data.assets["work/WP04"], content = inputs.get(entry.path);
    inputs.delete(entry.path); entry.sha256 = "0".repeat(64); entry.path = `images/${entry.sha256}.png`;
    inputs.set(entry.path, content);
  }), allowSynthetic), fails("file-hash"));
  await assert.rejects(Core.verifyBundle(workFiles((data, inputs) => {
    const entry = data.assets["work/WP03"], content = Buffer.from(inputs.get(entry.path));
    content[20] ^= 1; inputs.set(entry.path, content);
  }), allowSynthetic), fails("png-crc"));
});

test("cross-outfit application freezes its entry route and rejects missing or different receipt routes", async () => {
  const basic = await Core.verifyBundle(files(), allowSynthetic);
  const work = await Core.verifyBundle(workFiles(), allowSynthetic);
  let state = applied(basic);
  state = step(state, { type: "select-preview", preview: work });
  assert.equal(state.confirmed, basic);
  state = step(state, { type: "apply", route: "work/WP03" });
  assert.equal(state.pending.route, "work/WP01", "manual preview pose cannot replace the fixed application entry");
  const first = receipt(state, "first-frame"), missingFirstRoute = { ...first };
  delete missingFirstRoute.route;
  assert.equal(step(state, missingFirstRoute), state);
  assert.equal(step(state, { ...first, route: "work/WP03" }), state);
  state = step(state, first);
  assert.equal(state.confirmed, basic);
  const confirmation = receipt(state, "binding-confirmed"), missingConfirmationRoute = { ...confirmation };
  delete missingConfirmationRoute.route;
  assert.equal(step(state, missingConfirmationRoute), state);
  assert.equal(step(state, { ...confirmation, route: "full/E02" }), state);
  state = step(state, confirmation);
  assert.equal(state.confirmed, work);
  assert.equal(state.confirmed.entry, "work/WP01");
});

test("selecting a retained outfit invalidates in-flight imports and application callbacks", async () => {
  const basic = await Core.verifyBundle(files(), allowSynthetic);
  const work = await Core.verifyBundle(workFiles(), allowSynthetic);
  let state = step(loaded(work, applied(basic)), { type: "apply" });
  const stale = receipt(state, "first-frame");
  state = step(state, { type: "load-start" });
  const loadingGeneration = state.loadGeneration;
  state = step(state, { type: "select-preview", preview: basic });
  assert.equal(state.preview, basic); assert.equal(state.confirmed, basic);
  assert.equal(state.loading, false); assert.equal(state.pending, null);
  assert.equal(step(state, stale), state);
  assert.equal(step(state, { type: "load-success", generation: loadingGeneration, preview: work }), state);
  assert.equal(step(state, { type: "load-failure", generation: loadingGeneration }), state);
  state = step(state, { type: "select-preview", preview: work });
  state = step(state, { type: "apply" });
  assert.equal(step(state, stale), state);
  assert.equal(state.confirmed, basic);
});

test("joined work binds both indexes, fourteen routes and its fixed empty-hands application frame", async () => {
  const dir = path.join(temporary, "joined");
  execFileSync("python3", ["-B", "spikes/avatar/pet/qiguang_joined_work_sample.py", "prepare",
    "--synthetic", "--output", dir], { cwd: root });
  const json = fs.readFileSync(path.join(dir, "sample.json"));
  const data = JSON.parse(json), inputs = new Map([["sample.json", json]]);
  for (const { path: relative } of Object.values(data.assets)) inputs.set(relative, fs.readFileSync(path.join(dir, relative)));
  const selection = change => selectedFiles(inputs, data, change, "joined");
  const preview = await Core.verifyBundle(selection(), allowSynthetic);
  const indexes = data.provenance.source_indexes;
  assert.equal(Object.keys(indexes).length, 2);
  assert.deepEqual(preview.metadata.source_indexes, indexes);
  assert.equal(Object.hasOwn(preview.metadata, "sourceIndexSha256"), false);
  assert.deepEqual([preview.profileId, preview.entry, preview.cycle.total_ms], ["work-close-putdown", "work/W01", 2820]);
  const script = PoseCore.getScript(preview.playback.scriptId);
  assert.deepEqual(preview.cycle.segments.map(s => [s.pose, s.duration_ms]), script.segments.map(s => [s.pose, s.durationMs]));
  assert.equal(new Set(Object.values(preview.filesByRoute)).size, 14);
  for (const key of Object.keys(indexes)) {
    await assert.rejects(Core.verifyBundle(selection(m => { delete m.provenance.source_indexes[key]; }), allowSynthetic), fails("provenance"));
  }
  for (const [code, change] of [
    ["provenance", m => { m.provenance.review_index = Reference.workClosing.provenance.review_index; }],
    ["provenance", m => { m.provenance.timing_source.export = "getScript('work-close')"; }],
    ["timing", m => { m.sequence.segments[3].duration_ms--; }],
    ["routes", m => { delete m.assets["work/W01"]; }]
  ]) await assert.rejects(Core.verifyBundle(selection(change), allowSynthetic), fails(code));

  const pending = step(loaded(preview), { type: "apply" });
  const early = receipt(pending, "binding-confirmed");
  assert.equal(early.route, "work/W01");
  assert.equal(step(pending, early), pending);
  const first = step(pending, receipt(pending, "first-frame"));
  for (const fields of [{ profileId: "work-closing" }, { profileId: undefined }, { route: "work/WP01" },
    { previewId: "other" }, { generation: early.generation + 1 }]) {
    assert.equal(step(first, { ...early, ...fields }), first);
  }
  for (const next of [step(first, { type: "select-preview", preview: a }), step(first, { type: "load-start" })]) {
    assert.equal(step(next, early), next);
  }
  assert.equal(step(first, early).confirmed, preview);
});
