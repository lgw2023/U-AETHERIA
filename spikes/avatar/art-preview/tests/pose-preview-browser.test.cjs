"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { createHash } = require("node:crypto");
const { before, after, test } = require("node:test");
const { chromium } = require("playwright");
const Core = require("../pose-preview-core.js");
const previewUrl = pathToFileURL(path.join(__dirname, "..", "pose-preview.html")).href;
const output = process.env.AVATAR_PREVIEW_ARTIFACTS ? path.join(process.env.AVATAR_PREVIEW_ARTIFACTS, "key-pose") : null;
const execution = { startedAt: new Date().toISOString(), node: process.version, playwright: require("playwright/package.json").version, platform: process.platform, scope: "Synthetic PNGs in the actual page, using controlled clocks and explicitly marked real-clock smoke checks. No artwork, OS lifecycle, native or residency acceptance.", checks: [] };
let browser;
before(async () => {
  if (output) await fs.mkdir(output, { recursive: true });
  try {
    browser = await chromium.launch({ headless: true, ...(process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE ? { executablePath: process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE } : {}) });
    execution.chromium = browser.version();
  } catch (error) { execution.launchError = error.message; throw error; }
});
after(async () => {
  if (browser) await browser.close();
  execution.finishedAt = new Date().toISOString();
  if (output) await fs.writeFile(path.join(output, "execution.json"), JSON.stringify(execution, null, 2) + "\n");
});

function scenario(name, run, { controlledClock = true } = {}) {
  test(name, { timeout: 30000 }, async () => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 960 }, reducedMotion: "no-preference", deviceScaleFactor: 1 });
    const page = await context.newPage();
    const errors = [], external = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("requestfailed", request => { if (["document", "script", "stylesheet"].includes(request.resourceType())) errors.push("Required resource failed: " + request.url()); });
    page.on("request", request => { if (/^(https?|wss?):/.test(request.url())) external.push(request.url()); });
    page.on("websocket", socket => external.push(socket.url()));
    await page.addInitScript(({ controlledClock }) => {
      if (controlledClock) {
        let time = 0, next = 0;
        const callbacks = new Map();
        Object.defineProperty(performance, "now", { value: () => time });
        window.requestAnimationFrame = callback => { callbacks.set(++next, callback); return next; };
        window.cancelAnimationFrame = id => callbacks.delete(id);
        window.__poseTestAdvance = ms => { time += ms; const ready = Array.from(callbacks.values()); callbacks.clear(); ready.forEach(callback => callback(time)); };
        window.__poseTestElapseWithoutFrame = ms => { time += ms; };
        window.__poseTestPending = () => callbacks.size;
      }
      const create = URL.createObjectURL.bind(URL), revoke = URL.revokeObjectURL.bind(URL);
      window.__poseTestUrls = new Set();
      URL.createObjectURL = blob => { const url = create(blob); window.__poseTestUrls.add(url); return url; };
      URL.revokeObjectURL = url => { window.__poseTestUrls.delete(url); revoke(url); };
    }, { controlledClock });
    const record = { name, status: "running", clock: controlledClock ? "controlled" : "real" };
    execution.checks.push(record);
    try {
      await page.goto(previewUrl);
      await run(page, record, context);
      assert.deepEqual(errors, []);
      assert.deepEqual(external, []);
      record.status = "passed";
    } catch (error) { record.status = "failed"; record.error = error.message; throw error; }
    finally {
      record.pageErrors = errors; record.externalRequests = external;
      if (output && !page.isClosed()) {
        const filename = name.replace(/[^a-z0-9]+/gi, "-").toLowerCase() + ".png";
        await page.screenshot({ path: path.join(output, filename), fullPage: true }).then(() => { record.screenshot = filename; }, error => { record.screenshotError = error.message; });
      }
      await context.close();
    }
  });
}
// Decode and import work runs independently of the manually advanced animation frames.
function waitForFixture(page, predicate) {
  return page.waitForFunction(predicate, undefined, { polling: 20, timeout: 5000 });
}
async function fixture(page, id, color = "#334455", width = 1086, height = 1448, suffix = "") {
  const base64 = await page.evaluate(({ color, width, height }) => {
    const canvas = document.createElement("canvas"); canvas.width = width; canvas.height = height;
    const context = canvas.getContext("2d"); context.fillStyle = color; context.fillRect(8, 8, width - 16, height - 16);
    return canvas.toDataURL("image/png").split(",")[1];
  }, { color, width, height });
  return { name: "synthetic-" + id + suffix + ".png", mimeType: "image/png", buffer: Buffer.from(base64, "base64") };
}
async function importAll(page) {
  const colors = ["#334455", "#a13344", "#33a144", "#3344a1", "#a19933", "#9933a1"];
  const files = [];
  for (const [index, id] of Object.keys(Core.POSES).entries()) files.push(await fixture(page, id, colors[index]));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "6 / 6 张已载入");
  return files;
}
async function advance(page, ms) { await page.evaluate(ms => window.__poseTestAdvance(ms), ms); }
async function checkPose(page, pose, phase) {
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-pose"), pose);
  if (phase) assert.equal(await page.locator("#poseCanvas").getAttribute("data-phase"), phase);
  assert.equal(await page.locator("#poseImage").isVisible(), true);
  assert.equal(await page.locator("#posePlaceholder").isVisible(), false);
  const style = await page.locator("#poseImage").evaluate(image => ({ transform: getComputedStyle(image).transform, animation: getComputedStyle(image).animationName, transition: getComputedStyle(image).transitionDuration }));
  assert.deepEqual(style, { transform: "none", animation: "none", transition: "0s" });
}
async function exportRecord(page) {
  const pending = page.waitForEvent("download");
  await page.locator("#exportPoseReview").click();
  const download = await pending;
  return JSON.parse(await fs.readFile(await download.path(), "utf8"));
}

scenario("blank startup local imports fixed geometry and exact source export", async page => {
  assert.equal(await page.locator("#poseImage").isVisible(), false);
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  const files = await importAll(page);
  for (const id of Object.keys(Core.POSES)) { await page.locator(`button[data-pose="${id}"]`).click(); await checkPose(page, id, "static"); }
  for (const scale of [1, 2]) {
    await page.locator(`button[data-scale="${scale}"]`).click();
    const size = await page.locator("#poseCanvas").boundingBox();
    assert.equal(size.width, 186 * scale); assert.equal(size.height, 248 * scale);
  }
  await page.locator('button[data-background="dark"]').click();
  await page.locator("#poseGuides").uncheck();
  const report = await exportRecord(page);
  assert.equal(report.kind, "key-pose-animatic"); assert.equal(report.visualStatus, "pending");
  assert.equal(report.currentSource.pose, "P05"); assert.equal(report.canvas.background, "dark");
  assert.equal(report.playback.schedulerActive, false); assert.equal(report.playback.loop, false);
  assert.deepEqual(report.currentSource.sourceRect, { x: 0, y: 0, width: 1086, height: 1448 });
  for (const [index, source] of report.sources.entries()) assert.equal(source.sha256, createHash("sha256").update(files[index].buffer).digest("hex"));
  assert.equal(JSON.stringify(report).includes("blob:"), false);
  assert.equal(report.sourceCommit, null);
});

scenario("all scripts display their drawn key poses and complete without looping", async page => {
  await importAll(page);
  for (const [id, script] of Object.entries(Core.SCRIPTS)) {
    await page.locator("#scriptSelect").selectOption(id); await page.locator("#playSequence").click();
    for (const segment of script.segments) {
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, segment.durationMs - 1); await checkPose(page, segment.pose, segment.phase);
      await advance(page, 1);
    }
    await checkPose(page, script.finalPose, "complete");
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    await advance(page, 10000); await checkPose(page, script.finalPose, "complete");
  }
  // Export can synchronize completion before the final scheduled frame runs.
  await page.locator("#scriptSelect").selectOption("response");
  await page.locator("#playSequence").click();
  await page.evaluate(() => window.__poseTestElapseWithoutFrame(1400));
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 1);
  const completed = await exportRecord(page);
  assert.equal(completed.playback.status, "completed");
  assert.equal(completed.playback.schedulerActive, false);
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-scheduler-active"), "false");
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("pause resumes its cursor while every stop phase and replacement stay stopped", async page => {
  await importAll(page);
  await page.locator("#playSequence").click(); await advance(page, 500); await page.locator("#pauseSequence").click();
  await advance(page, 9000); await checkPose(page, "P01", "hold");
  assert.equal((await exportRecord(page)).playback.elapsedMs, 500);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  await page.locator("#resumeSequence").click(); await advance(page, 640); await checkPose(page, "P00", "exit");
  await page.locator('button[data-pose="P02"]').click(); await advance(page, 10000); await checkPose(page, "P02", "static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  for (const elapsed of [100, 700, 1200]) {
    await page.locator("#playSequence").click(); await advance(page, elapsed); await page.locator("#stopSequence").click();
    await page.locator('button[data-background="gray"]').click(); await page.locator('button[data-scale="2"]').click();
    await advance(page, 10000); await checkPose(page, "P00", "static");
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  }
});

scenario("hidden and user or system reduced motion cancel instead of automatically resuming", async page => {
  await importAll(page);
  await page.locator("#playSequence").click(); await advance(page, 500);
  await page.evaluate(() => { Object.defineProperty(document, "hidden", { configurable: true, get: () => true }); document.dispatchEvent(new Event("visibilitychange")); });
  await advance(page, 10000);
  await page.evaluate(() => { Object.defineProperty(document, "hidden", { configurable: true, get: () => false }); document.dispatchEvent(new Event("visibilitychange")); });
  await checkPose(page, "P01", "static"); assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  await page.locator("#scriptSelect").selectOption("work"); await page.locator("#playSequence").click(); await advance(page, 500);
  await page.locator("#poseReduceMotion").check(); await checkPose(page, "P04", "static");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.locator("#poseReduceMotion").uncheck(); assert.equal(await page.locator("#playSequence").isDisabled(), true);
  await page.emulateMedia({ reducedMotion: "no-preference" }); await advance(page, 10000);
  await checkPose(page, "P04", "static"); assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  const report = await exportRecord(page);
  assert.ok(report.events.entries.some(event => event.type === "hidden"));
  assert.ok(report.events.entries.some(event => event.type === "reduce" && event.source === "system"));
});

scenario("failed and superseded batches retain confirmed images and release object URLs", async page => {
  await importAll(page);
  await page.locator('button[data-pose="P01"]').click();
  const before = await exportRecord(page);
  const replacement = await fixture(page, "P01", "#112233", 1086, 1448, "-replacement");
  await page.locator("#poseFiles").setInputFiles([replacement, { name: "broken-P02.png", mimeType: "image/png", buffer: Buffer.from("not a PNG") }]);
  await waitForFixture(page, () => !document.querySelector("#poseImportError").hidden);
  assert.equal((await exportRecord(page)).currentSource.sha256, before.currentSource.sha256);
  await page.evaluate(() => {
    const original = HTMLImageElement.prototype.decode;
    let first = true;
    HTMLImageElement.prototype.decode = async function () {
      await original.call(this);
      if (first) { first = false; await new Promise(resolve => { window.__poseTestReleaseDecode = resolve; }); }
    };
  });
  await page.locator("#poseFiles").setInputFiles(replacement);
  await waitForFixture(page, () => typeof window.__poseTestReleaseDecode === "function");
  const latest = await fixture(page, "P01", "#445566", 1086, 1448, "-latest");
  await page.locator("#poseFiles").setInputFiles(latest);
  await waitForFixture(page, () => document.querySelector("#poseSourceName").textContent.includes("latest"));
  await page.evaluate(() => window.__poseTestReleaseDecode());
  await waitForFixture(page, () => window.__poseTestUrls.size === 7);
  const report = await exportRecord(page);
  assert.equal(report.currentSource.sha256, createHash("sha256").update(latest.buffer).digest("hex"));
  const different = await fixture(page, "P05", "#776655", 100, 120, "-different-size");
  await page.locator("#poseFiles").setInputFiles(different);
  await waitForFixture(page, () => document.querySelector(".dimension-warning") !== null);
  assert.equal((await exportRecord(page)).sources.find(source => source.pose === "P05").matchesCanvas, false);
  await page.locator("#clearPoseFiles").click();
  assert.equal(await page.locator("#poseImage").isVisible(), false);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0, "clear releases the JSON download as well as images");
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

scenario("invalid latest selection cancels older decoding for MIME and duplicate pose errors", async page => {
  await importAll(page);
  await page.locator('button[data-pose="P01"]').click();
  const confirmed = await exportRecord(page);
  await page.evaluate(() => {
    const original = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = async function () {
      await original.call(this);
      if (window.__poseTestDelayNextDecode) {
        window.__poseTestDelayNextDecode = false;
        await new Promise(resolve => { window.__poseTestReleaseDecode = resolve; });
      }
    };
  });
  for (const invalidKind of ["mime", "duplicate"]) {
    const pending = await fixture(page, "P01", "#113355", 1086, 1448, "-pending-" + invalidKind);
    await page.evaluate(() => { window.__poseTestDelayNextDecode = true; window.__poseTestReleaseDecode = null; });
    await page.locator("#playSequence").click();
    await advance(page, 500);
    await page.locator("#pauseSequence").click();
    await page.locator("#poseFiles").setInputFiles(pending);
    await waitForFixture(page, () => typeof window.__poseTestReleaseDecode === "function");
    const invalid = invalidKind === "mime"
      ? [{ ...pending, name: "invalid-P01.png", mimeType: "image/jpeg" }]
      : [{ ...pending, name: "duplicate-P01-a.png" }, { ...pending, name: "duplicate-P01-b.png" }];
    await page.locator("#poseFiles").setInputFiles(invalid);
    await waitForFixture(page, () => !document.querySelector("#poseImportError").hidden && document.querySelector("#poseSourceBadge").textContent === "6 / 6 张已载入");
    assert.equal(await page.locator("#exportPoseReview").isDisabled(), false, "invalid latest selection must finish loading");
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true, "a replaced load must not revive the old paused cursor");
    await page.evaluate(() => window.__poseTestReleaseDecode());
    await waitForFixture(page, () => window.__poseTestUrls.size === 7);
    const result = await exportRecord(page);
    assert.equal(result.currentSource.sha256, confirmed.currentSource.sha256, invalidKind);
    assert.equal(result.sources.length, 6);
    assert.equal(result.playback.schedulerActive, false);
    assert.equal(await page.locator("#poseImportError").isVisible(), true, "late older completion must not clear the latest error");
  }
});

scenario("optional book group enables only complete scripts and exports the active group", async page => {
  assert.equal(await page.locator("#poseReviewSet").inputValue(), "keyposes");
  assert.equal(await page.locator("#poseChoices button").count(), 6);
  assert.equal(await page.locator("#scriptSelect option").count(), 5);
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "B01", "#336655"));
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "0 / 6 张已载入");
  assert.equal(await page.locator("#poseReviewSet").inputValue(), "keyposes", "importing another group's file does not switch the review group");
  await page.locator("#poseReviewSet").selectOption("book");
  await page.locator('button[data-pose="B01"]').click();
  assert.equal(await page.locator("#stopSequence").isDisabled(), true, "Stop must have P00 loaded before promising a return to idle");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  await page.locator("#poseReviewSet").selectOption("keyposes");
  const original = await importAll(page);
  assert.equal(await page.locator("#playSequence").isDisabled(), false, "R01 remains usable without requiring the book set");
  await page.locator("#poseReviewSet").selectOption("book");
  assert.equal(await page.locator("#poseChoices button").count(), 9);
  assert.equal(await page.locator("#scriptSelect option").count(), 3);
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "4 / 9 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  await page.locator("#scriptSelect").selectOption("reading");
  assert.match(await page.locator("#poseScriptMissing").textContent(), /B06/);
  const gaze = await fixture(page, "B06", "#224488");
  await page.locator("#poseFiles").setInputFiles(gaze);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "5 / 9 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), false, "reading needs only P00, P04 and B06");
  await page.locator('button[data-pose="B06"]').click();
  const report = await exportRecord(page);
  assert.equal(report.previewVersion, "pose-0.8");
  assert.equal(report.reviewSet.id, "book");
  assert.deepEqual(report.reviewSet.loadedPoseIds, ["P00", "P03", "P04", "B01", "B06"]);
  assert.deepEqual(report.requiredPoseIds, ["P00", "P04", "B06"]);
  assert.deepEqual(report.missingPoseIds, []);
  assert.equal(report.currentSource.sha256, createHash("sha256").update(gaze.buffer).digest("hex"));
  assert.deepEqual(report.currentSource.sourceRect, { x: 0, y: 0, width: 1086, height: 1448 });
  await page.locator("#poseReviewSet").selectOption("keyposes");
  await checkPose(page, "P00", "static");
  const returned = await exportRecord(page);
  assert.equal(returned.reviewSet.id, "keyposes");
  assert.equal(returned.currentSource.sha256, createHash("sha256").update(original[0].buffer).digest("hex"));
  assert.equal(returned.sources.length, 8, "changing groups retains confirmed sources");
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "6 / 6 张已载入");
});

scenario("book scripts display all six cuts and finish with no pending scheduler", async page => {
  await page.locator("#poseReviewSet").selectOption("book");
  const files = [];
  for (const [index, id] of Core.REVIEW_SETS.book.poseIds.entries()) files.push(await fixture(page, id, `hsl(${index * 37} 40% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "9 / 9 张已载入");
  for (const [id, script] of Object.entries(Core.BOOK_SCRIPTS)) {
    await page.locator("#scriptSelect").selectOption(id);
    await page.locator("#playSequence").click();
    for (const segment of script.segments) {
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, segment.durationMs - 1);
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, 1);
    }
    await checkPose(page, script.finalPose, "complete");
    const report = await exportRecord(page);
    assert.equal(report.playback.phaseIndex, script.segments.length);
    assert.equal(report.playback.schedulerActive, false);
    assert.equal(report.playback.elapsedMs, script.totalMs);
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    await advance(page, 5000);
    await checkPose(page, script.finalPose, "complete");
  }
  // Finishing a six-cut sequence through export also clears the waiting RAF.
  await page.locator("#scriptSelect").selectOption("putdown");
  await page.locator("#playSequence").click();
  await page.evaluate(() => window.__poseTestElapseWithoutFrame(1700));
  assert.equal((await exportRecord(page)).playback.phaseIndex, 6);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("group replacement cancels playing and paused book cursors without releasing retained art", async page => {
  const files = [];
  const existingIds = [...Object.keys(Core.POSES), ...Object.keys(Core.BOOK_POSES)];
  for (const [index, id] of existingIds.entries()) files.push(await fixture(page, id, `hsl(${index * 29} 50% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "6 / 6 张已载入");
  for (const paused of [false, true]) {
    await page.locator("#poseReviewSet").selectOption("book");
    await page.locator("#playSequence").click();
    await advance(page, 1100);
    await checkPose(page, "B03", "open");
    if (paused) await page.locator("#pauseSequence").click();
    await page.locator("#poseReviewSet").selectOption("keyposes");
    await advance(page, 5000);
    await checkPose(page, "P00", "static");
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 12, "all confirmed images stay available across group changes");
  }
  await page.locator("#poseReviewSet").selectOption("book");
  await page.locator("#scriptSelect").selectOption("putdown");
  await page.locator("#playSequence").click();
  await advance(page, 1000);
  await page.locator("#poseReduceMotion").check();
  await checkPose(page, "P00", "static");
  await page.locator("#poseReviewSet").selectOption("keyposes");
  await page.locator("#poseReviewSet").selectOption("book");
  assert.equal(await page.locator("#playSequence").isDisabled(), true, "group replacement retains the user's reduced-motion preference");
  await page.locator("#poseReduceMotion").uncheck();
  await advance(page, 5000);
  await checkPose(page, "P00", "static");
  await page.locator("#clearPoseFiles").click();
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "0 / 9 张已载入");
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
  await page.locator("#poseReviewSet").selectOption("keyposes");
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "0 / 6 张已载入");
});

scenario("contact fragments need only their own half and consume the complete final hold", async page => {
  await page.locator("#poseReviewSet").selectOption("contact");
  assert.equal(await page.locator("#poseChoices button").count(), 10);
  assert.equal(await page.locator("#scriptSelect option").count(), 2);
  const files=[];
  for (const [index,id] of ["P00","B01","B02","T01","T02","T03"].entries()) files.push(await fixture(page,id,`hsl(${index*43} 45% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="6 / 10 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(),false);
  await page.locator("#scriptSelect").selectOption("contact-release");
  assert.equal(await page.locator("#playSequence").isDisabled(),true);
  assert.match(await page.locator("#poseScriptMissing").textContent(),/B05.*T04.*T05.*T06/);
  await page.locator("#scriptSelect").selectOption("contact-receive");
  await page.locator("#playSequence").click();
  await advance(page,1279); await checkPose(page,"T03","grip");
  await advance(page,1); await checkPose(page,"B02","hold");
  await advance(page,499); await checkPose(page,"B02","hold");
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-status"),"playing");
  await advance(page,1); await checkPose(page,"B02","complete");
  const received=await exportRecord(page);
  assert.equal(received.previewVersion,"pose-0.8");
  assert.equal(received.reviewSet.id,"contact");
  assert.deepEqual(received.requiredPoseIds,["P00","B02","B01","T01","T02","T03"]);
  assert.deepEqual(received.missingPoseIds,[]);
  assert.equal(received.playback.phaseIndex,5);
  assert.equal(received.playback.schedulerActive,false);
  assert.equal(received.sources.find(source=>source.pose==="T02").sha256,createHash("sha256").update(files[4].buffer).digest("hex"));
  await page.locator("#stopSequence").click(); await checkPose(page,"P00","static");
  const remaining=[];
  for(const [index,id] of ["B05","T04","T05","T06"].entries()) remaining.push(await fixture(page,id,`hsl(${index*47} 55% 45%)`));
  await page.locator("#poseFiles").setInputFiles(remaining);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="10 / 10 张已载入");
  await page.locator("#scriptSelect").selectOption("contact-release");
  await page.locator("#playSequence").click();
  await advance(page,1799); await checkPose(page,"B05","exit");
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-status"),"playing");
  await page.evaluate(()=>window.__poseTestElapseWithoutFrame(1));
  const released=await exportRecord(page);
  assert.equal(released.playback.pose,"B05");
  assert.equal(released.playback.status,"completed");
  assert.equal(released.playback.phaseIndex,5);
  assert.equal(await page.evaluate(()=>window.__poseTestPending()),0);
  await page.locator("#stopSequence").click(); await checkPose(page,"P00","static");
});

scenario("contact and book share replaced endpoint sources without reviving paused cursors", async page => {
  const files=[];
  const ids=[...Object.keys(Core.POSES),...Object.keys(Core.BOOK_POSES),"T01","T02","T03"];
  for(const [index,id] of ids.entries()) files.push(await fixture(page,id,`hsl(${index*23} 50% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="6 / 6 张已载入");
  await page.locator("#poseReviewSet").selectOption("contact");
  await page.locator("#playSequence").click(); await advance(page,700);
  await checkPose(page,"T02","touch"); await page.locator("#pauseSequence").click();
  const replacement=await fixture(page,"B02","#113355",1086,1448,"-replacement");
  await page.locator("#poseFiles").setInputFiles(replacement);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="7 / 10 张已载入");
  assert.equal(await page.locator("#resumeSequence").isDisabled(),true,"replacing a shared endpoint cancels the old paused cursor");
  await page.locator("#poseReviewSet").selectOption("book");
  await page.locator('button[data-pose="B02"]').click();
  const book=await exportRecord(page);
  assert.equal(book.reviewSet.id,"book");
  assert.equal(book.currentSource.sha256,createHash("sha256").update(replacement.buffer).digest("hex"));
  assert.equal(book.sources.length,15);
  assert.ok(book.requiredPoseIds.every(id=>!id.startsWith("T")),"book playback does not inherit contact dependencies");
  // The original book group exposes only pickup/putdown/reading, all still usable.
  await page.locator("#scriptSelect").selectOption("pickup");
  await page.locator("#playSequence").click(); await advance(page,1000);
  await page.locator("#poseReviewSet").selectOption("contact");
  await advance(page,5000); await checkPose(page,"P00","static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(),true);
  assert.equal(await page.evaluate(()=>window.__poseTestPending()),0);
  await page.locator('button[data-pose="B02"]').click();
  const contact=await exportRecord(page);
  assert.equal(contact.currentSource.sha256,book.currentSource.sha256);
  assert.equal(contact.reviewSet.id,"contact");
  await page.locator("#clearPoseFiles").click();
  assert.equal(await page.locator("#poseSourceBadge").textContent(),"0 / 10 张已载入");
  assert.equal(await page.evaluate(()=>window.__poseTestUrls.size),0,"clear releases the review download");
  await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:false})));
  assert.equal(await page.evaluate(()=>window.__poseTestUrls.size),0);
});

scenario("boundary entry keeps bottom-edge source pixels and requires only its own direction plus P00", async page => {
  await page.locator("#poseReviewSet").selectOption("boundary");
  assert.equal(await page.locator("#poseChoices button").count(),16);
  assert.equal(await page.locator("#scriptSelect option").count(),2);
  const files=[];
  for(const id of ["B01","T01","U01","U02","U03","U04","U05","U06"]) files.push(await fixture(page,id));
  // Unlike the older padded fixtures, this synthetic prop reaches the last row.
  const edgeBase64=await page.evaluate(()=>{
    const canvas=document.createElement("canvas"); canvas.width=1086; canvas.height=1448;
    const context=canvas.getContext("2d");
    context.fillStyle="#334455"; context.fillRect(350,150,360,1100);
    context.fillStyle="#f35b64"; context.fillRect(480,1360,126,88);
    return canvas.toDataURL("image/png").split(",")[1];
  });
  const edgeFile={name:"synthetic-U01-edge.png",mimeType:"image/png",buffer:Buffer.from(edgeBase64,"base64")};
  files[2]=edgeFile;
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="8 / 16 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(),true,"P00 is a playback dependency even though entry starts at B01");
  assert.equal(await page.locator("#stopSequence").isDisabled(),true);
  await page.locator("#poseFiles").setInputFiles(await fixture(page,"P00"));
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="9 / 16 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(),false);
  await page.locator("#scriptSelect").selectOption("boundary-exit");
  assert.equal(await page.locator("#playSequence").isDisabled(),true);
  await page.locator("#scriptSelect").selectOption("boundary-enter");
  await page.locator('button[data-pose="U01"]').click();
  for(const scale of [1,2]) {
    await page.locator(`button[data-scale="${scale}"]`).click();
    const stage=await page.locator("#poseCanvas").boundingBox();
    const image=await page.locator("#poseImage").boundingBox();
    for(const key of ["x","y","width","height"]) assert.ok(Math.abs(stage[key]-image[key])<.01,"full canvas remains fixed despite bottom-edge alpha");
    const report=await exportRecord(page);
    assert.deepEqual(report.currentSource.sourceRect,{x:0,y:0,width:1086,height:1448});
    assert.equal(report.currentSource.sha256,createHash("sha256").update(edgeFile.buffer).digest("hex"));
    assert.deepEqual(report.canvas.cssSize,{width:186*scale,height:248*scale});
    assert.deepEqual(report.canvas.footAnchor,{x:.5,y:.92});
  }
  assert.deepEqual(await page.locator("#poseImage").evaluate(image=>{
    const canvas=document.createElement("canvas"); canvas.width=image.naturalWidth; canvas.height=image.naturalHeight;
    const context=canvas.getContext("2d"); context.drawImage(image,0,0);
    return Array.from(context.getImageData(543,1447,1,1).data);
  }),[243,91,100,255],"the last source row is retained by the decoded image");
  await page.locator("#playSequence").click();
  await advance(page,879); await checkPose(page,"U06","boundary-in");
  await advance(page,1); await checkPose(page,"T01","hold");
  await advance(page,359); assert.equal(await page.locator("#poseCanvas").getAttribute("data-status"),"playing");
  await advance(page,1);
  const complete=await exportRecord(page);
  assert.equal(complete.previewVersion,"pose-0.8");
  assert.equal(complete.playback.phaseIndex,8);
  assert.equal(complete.playback.pose,"T01");
  assert.equal(complete.playback.schedulerActive,false);
  assert.deepEqual(complete.missingPoseIds,[]);
  assert.ok(complete.requiredPoseIds.every(id=>!id.startsWith("D")));
  await page.locator("#stopSequence").click(); await checkPose(page,"P00","static");
});

scenario("boundary and contact share T endpoints while replacement and group changes cancel old cursors", async page => {
  const files=[];
  for(const id of [...Core.REVIEW_SETS.boundary.poseIds,"B02","T02","T03","T04","T05"]) files.push(await fixture(page,id));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="1 / 6 张已载入");
  await page.locator("#poseReviewSet").selectOption("boundary");
  await page.locator("#playSequence").click(); await advance(page,400);
  await page.locator("#pauseSequence").click();
  const first=await fixture(page,"T01","#779955",1086,1448,"-replacement");
  await page.locator("#poseFiles").setInputFiles(first);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="16 / 16 张已载入");
  assert.equal(await page.locator("#resumeSequence").isDisabled(),true);
  await page.locator("#poseReviewSet").selectOption("contact");
  await page.locator('button[data-pose="T01"]').click();
  const contactFirst=await exportRecord(page);
  assert.equal(contactFirst.currentSource.sha256,createHash("sha256").update(first.buffer).digest("hex"));
  await page.locator("#scriptSelect").selectOption("contact-release");
  await page.locator("#playSequence").click(); await advance(page,400);
  await page.locator("#pauseSequence").click();
  const last=await fixture(page,"T06","#557799",1086,1448,"-replacement");
  await page.locator("#poseFiles").setInputFiles(last);
  await waitForFixture(page,()=>document.querySelector("#poseSourceBadge").textContent==="10 / 10 张已载入");
  assert.equal(await page.locator("#resumeSequence").isDisabled(),true);
  await page.locator("#poseReviewSet").selectOption("boundary");
  await page.locator('button[data-pose="T06"]').click();
  assert.equal((await exportRecord(page)).currentSource.sha256,createHash("sha256").update(last.buffer).digest("hex"));
  await page.locator("#scriptSelect").selectOption("boundary-exit");
  await page.locator("#playSequence").click(); await advance(page,1119);
  await checkPose(page,"B05","exit");
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-status"),"playing");
  await page.evaluate(()=>window.__poseTestElapseWithoutFrame(1));
  const completed=await exportRecord(page);
  assert.equal(completed.playback.status,"completed");
  assert.equal(completed.playback.phaseIndex,7);
  assert.equal(completed.playback.pose,"B05");
  assert.equal(await page.evaluate(()=>window.__poseTestPending()),0);
  assert.ok(completed.requiredPoseIds.every(id=>!id.startsWith("U")));
  await page.locator("#stopSequence").click(); await checkPose(page,"P00","static");
  await page.locator("#scriptSelect").selectOption("boundary-enter");
  await page.locator("#playSequence").click(); await advance(page,410);
  await page.locator("#poseReviewSet").selectOption("contact");
  await advance(page,5000); await checkPose(page,"P00","static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(),true);
  assert.equal(await page.evaluate(()=>window.__poseTestPending()),0);
  await page.locator('button[data-pose="T01"]').click();
  const retained=await exportRecord(page);
  assert.equal(retained.currentSource.sha256,contactFirst.currentSource.sha256);
  assert.equal(retained.sources.length,21);
  assert.ok(retained.requiredPoseIds.every(id=>!/^U|^D/.test(id)));
  await page.locator("#clearPoseFiles").click();
  assert.equal(await page.evaluate(()=>window.__poseTestUrls.size),0);
  await page.evaluate(()=>window.dispatchEvent(new PageTransitionEvent("pagehide",{persisted:false})));
  assert.equal(await page.evaluate(()=>window.__poseTestUrls.size),0);
});

scenario("joined review enables pickup and putdown separately while P03 stays optional", async page => {
  await page.locator("#poseReviewSet").selectOption("cycle");
  assert.equal(await page.locator("#poseChoices button").count(), 26);
  assert.equal(await page.locator("#scriptSelect option").count(), 3);
  const pickupIds = ["B01", "U01", "U02", "U03", "U04", "U05", "U06", "T01", "T02", "T03", "B02", "B04", "B03", "P04"];
  const files = [];
  for (const [index, id] of pickupIds.entries()) files.push(await fixture(page, id, `hsl(${index * 23} 45% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "14 / 26 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.equal(await page.locator("#stopSequence").isDisabled(), true);
  const idle = await fixture(page, "P00");
  await page.locator("#poseFiles").setInputFiles(idle);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "15 / 26 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), false, "pickup does not require the exit half or B06/P03");
  await page.locator("#scriptSelect").selectOption("cycle-full");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.deepEqual((await exportRecord(page)).missingPoseIds, ["B06", "T04", "T05", "T06", "D01", "D02", "D03", "D04", "D05", "B05"]);
  const release = [];
  for (const id of ["T04", "T05", "T06", "D01", "D02", "D03", "D04", "D05", "B05"]) release.push(await fixture(page, id));
  await page.locator("#poseFiles").setInputFiles(release);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "24 / 26 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.deepEqual((await exportRecord(page)).missingPoseIds, ["B06"]);
  await page.locator("#scriptSelect").selectOption("cycle-putdown");
  assert.equal(await page.locator("#playSequence").isDisabled(), false, "putdown needs neither reading nor the entry half");
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "B06"));
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "25 / 26 张已载入");
  await page.locator("#scriptSelect").selectOption("cycle-full");
  assert.equal(await page.locator("#playSequence").isDisabled(), false);
  assert.equal(await page.locator('button[data-pose="P03"]').isDisabled(), true);
  const ready = await exportRecord(page);
  assert.equal(ready.previewVersion, "pose-0.8");
  assert.equal(ready.reviewSet.id, "cycle");
  assert.equal(ready.requiredPoseIds.length, 25);
  assert.deepEqual(ready.missingPoseIds, []);
  assert.equal(ready.playback.schedulerActive, false);
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "P03"));
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "26 / 26 张已载入");
  await page.locator('button[data-pose="P03"]').click();
  await checkPose(page, "P03", "static");
  await page.locator("#poseReviewSet").selectOption("book");
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "9 / 9 张已载入");
  const book = await exportRecord(page);
  assert.equal(book.sources.length, 26, "cross-group retained sources do not become old-script dependencies");
  assert.deepEqual(book.requiredPoseIds, ["P00", "P04", "B01", "B02", "B04", "B03"]);
  assert.equal(book.currentSource.sha256, createHash("sha256").update(idle.buffer).digest("hex"));
  await page.locator("#clearPoseFiles").click();
  await page.locator("#poseReviewSet").selectOption("cycle");
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "0 / 26 张已载入");
  assert.equal((await exportRecord(page)).sources.length, 0);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

scenario("joined playback consumes all thirty cuts and cancels shared endpoint or paused return cursors", async page => {
  await page.locator("#poseReviewSet").selectOption("cycle");
  const files = [];
  for (const [index, id] of Core.requiredPoseIds("cycle-full").entries()) files.push(await fixture(page, id, `hsl(${index * 31} 50% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "25 / 26 张已载入");
  for (const [id, count, total, finalPose] of [["cycle-pickup", 15, 3480, "P04"], ["cycle-putdown", 14, 3180, "P00"], ["cycle-full", 30, 8360, "P00"]]) {
    await page.locator("#scriptSelect").selectOption(id);
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0, "selecting a long script does not start it");
    await page.locator("#playSequence").click();
    for (const segment of Core.getScript(id).segments) {
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, segment.durationMs - 1);
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, 1);
    }
    const completed = await exportRecord(page);
    assert.equal(completed.playback.phaseIndex, count);
    assert.equal(completed.playback.elapsedMs, total);
    assert.equal(completed.playback.observedElapsedMs, total);
    assert.equal(completed.playback.status, "completed");
    assert.equal(completed.playback.schedulerActive, false);
    assert.equal(completed.playback.pose, finalPose);
    const phases = completed.events.entries.filter(event => event.run === completed.playback.run && ["play", "phase"].includes(event.type));
    assert.deepEqual(phases.map(event => event.phaseIndex), Array.from({ length: count + 1 }, (_, index) => index));
    assert.equal(completed.events.dropped, 0);
    assert.deepEqual(completed.currentSource.sourceRect, { x: 0, y: 0, width: 1086, height: 1448 });
    await advance(page, 10000);
    await checkPose(page, finalPose, "complete");
  }
  // Resume one millisecond before B05 returns to P00, then keep the complete
  // final idle hold even when export synchronizes ahead of the last RAF.
  await page.locator("#playSequence").click(); await advance(page, 8059);
  await checkPose(page, "B05", "release");
  await page.locator("#pauseSequence").click(); await advance(page, 400);
  assert.equal((await exportRecord(page)).playback.elapsedMs, 8059);
  await page.locator("#resumeSequence").click(); await advance(page, 1);
  await checkPose(page, "P00", "idle-return");
  await advance(page, 299);
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-status"), "playing");
  await page.evaluate(() => window.__poseTestElapseWithoutFrame(1));
  assert.equal((await exportRecord(page)).playback.phaseIndex, 30);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  await page.locator("#playSequence").click(); await advance(page, 5080);
  await page.locator("#pauseSequence").click();
  const replacement = await fixture(page, "P04", "#775533", 1086, 1448, "-replacement");
  await page.locator("#poseFiles").setInputFiles(replacement);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "25 / 26 张已载入");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  await page.locator("#poseReviewSet").selectOption("book");
  await page.locator('button[data-pose="P04"]').click();
  assert.equal((await exportRecord(page)).currentSource.sha256, createHash("sha256").update(replacement.buffer).digest("hex"));
  await page.locator("#poseReviewSet").selectOption("cycle");
  await page.locator("#scriptSelect").selectOption("cycle-full");
  await page.locator("#playSequence").click(); await advance(page, 3480);
  await checkPose(page, "B06", "read");
  await page.locator("#poseReduceMotion").check(); await checkPose(page, "P00", "static");
  await page.locator("#poseReduceMotion").uncheck(); await advance(page, 10000);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  await page.locator("#playSequence").click(); await advance(page, 1120);
  await page.locator("#poseReviewSet").selectOption("boundary");
  await advance(page, 10000); await checkPose(page, "P00", "static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

scenario("R02 missing in-betweens block only their direction while accepted R01 still plays", async page => {
  await page.locator("#poseReviewSet").selectOption("cycle-r02");
  assert.equal(await page.locator("#poseChoices button").count(), 28);
  assert.equal(await page.locator("#scriptSelect option").count(), 3);
  const files = [];
  for (const id of Core.requiredPoseIds("cycle-full")) files.push(await fixture(page, id));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "25 / 28 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.deepEqual((await exportRecord(page)).missingPoseIds, ["M02"]);
  await page.locator("#scriptSelect").selectOption("cycle-r02-putdown");
  assert.deepEqual((await exportRecord(page)).missingPoseIds, ["M01"]);
  await page.locator("#poseReviewSet").selectOption("cycle");
  await page.locator("#scriptSelect").selectOption("cycle-full");
  assert.equal(await page.locator("#playSequence").isDisabled(), false);
  await page.locator("#playSequence").click(); await advance(page, 8360);
  await checkPose(page, "P00", "complete");
  assert.equal((await exportRecord(page)).playback.phaseIndex, 30);
  await page.locator("#poseReviewSet").selectOption("cycle-r02");
  const bridge = await fixture(page, "M02", "#772244");
  await page.locator("#poseFiles").setInputFiles(bridge);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "26 / 28 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), false, "pickup needs M02 but not M01");
  await page.locator("#scriptSelect").selectOption("cycle-r02-putdown");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  await page.locator("#scriptSelect").selectOption("cycle-r02-full");
  assert.deepEqual((await exportRecord(page)).missingPoseIds, ["M01"]);
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "M01", "#227744"));
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "27 / 28 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), false);
  assert.equal(await page.locator('button[data-pose="P03"]').isDisabled(), true);
  const ready = await exportRecord(page);
  assert.equal(ready.previewVersion, "pose-0.8");
  assert.equal(ready.reviewSet.id, "cycle-r02");
  assert.equal(ready.requiredPoseIds.length, 27);
  assert.deepEqual(ready.missingPoseIds, []);
  assert.equal(ready.playback.schedulerActive, false);
  await page.locator('button[data-pose="M02"]').click();
  const shown = await exportRecord(page);
  assert.equal(shown.currentSource.sha256, createHash("sha256").update(bridge.buffer).digest("hex"));
  assert.deepEqual(shown.currentSource.sourceRect, { x: 0, y: 0, width: 1086, height: 1448 });
  await page.locator("#clearPoseFiles").click();
  assert.equal((await exportRecord(page)).sources.length, 0);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

scenario("R02 spends both seam budgets once and cancels replaced in-between cursors", async page => {
  await page.locator("#poseReviewSet").selectOption("cycle-r02");
  const files = [];
  for (const [index, id] of Core.requiredPoseIds("cycle-r02-full").entries()) files.push(await fixture(page, id, `hsl(${index * 29} 45% 50%)`));
  await page.locator("#poseFiles").setInputFiles(files);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "27 / 28 张已载入");
  for (const [id, count, total, terminal] of [["cycle-r02-pickup", 16, 3480, "P04"], ["cycle-r02-putdown", 15, 3180, "P00"], ["cycle-r02-full", 32, 8360, "P00"]]) {
    await page.locator("#scriptSelect").selectOption(id);
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    await page.locator("#playSequence").click();
    for (const segment of Core.getScript(id).segments) {
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, segment.durationMs - 1);
      await checkPose(page, segment.pose, segment.phase);
      await advance(page, 1);
    }
    const completed = await exportRecord(page);
    assert.equal(completed.playback.phaseIndex, count);
    assert.equal(completed.playback.elapsedMs, total);
    assert.equal(completed.playback.observedElapsedMs, total);
    assert.equal(completed.playback.pose, terminal);
    assert.equal(completed.playback.status, "completed");
    assert.equal(completed.playback.schedulerActive, false);
    const phases = completed.events.entries.filter(event => event.run === completed.playback.run && ["play", "phase"].includes(event.type));
    assert.deepEqual(phases.map(event => event.phaseIndex), Array.from({ length: count + 1 }, (_, index) => index));
    assert.equal(completed.events.dropped, 0);
  }
  for (const [at, current, phase, next] of [[1239, "M02", "palm-bridge", "T01"], [8059, "M01", "hand-return", "P00"]]) {
    await page.locator("#playSequence").click(); await advance(page, at);
    await checkPose(page, current, phase);
    await page.locator("#pauseSequence").click(); await advance(page, 400);
    assert.equal((await exportRecord(page)).playback.elapsedMs, at);
    await page.locator("#resumeSequence").click(); await advance(page, 1);
    await checkPose(page, next);
    await page.locator("#stopSequence").click(); await checkPose(page, "P00", "static");
  }
  await page.locator("#playSequence").click(); await advance(page, 7940);
  await page.locator("#pauseSequence").click();
  const replaced = await fixture(page, "M01", "#553377", 1086, 1448, "-replacement");
  await page.locator("#poseFiles").setInputFiles(replaced);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "27 / 28 张已载入");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  await page.locator('button[data-pose="M01"]').click();
  assert.equal((await exportRecord(page)).currentSource.sha256, createHash("sha256").update(replaced.buffer).digest("hex"));
  await page.locator("#poseReviewSet").selectOption("cycle");
  assert.equal(await page.locator("#poseChoices button").count(), 26);
  assert.ok((await exportRecord(page)).requiredPoseIds.every(id => !id.startsWith("M")));
  await page.locator("#poseReviewSet").selectOption("cycle-r02");
  await page.locator("#scriptSelect").selectOption("cycle-r02-full");
  await page.locator("#playSequence").click(); await advance(page, 1120);
  await checkPose(page, "M02", "palm-bridge");
  await page.locator("#poseReviewSet").selectOption("cycle");
  await advance(page, 10000); await checkPose(page, "P00", "static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

async function importWorkClosing(page, { omit } = {}) {
  await page.locator("#poseReviewSet").selectOption("work-closing");
  const files = [];
  for (const [index, id] of ["WP01", "WP04", "WP05", "WP03"].entries()) {
    if (id !== omit) files.push(await fixture(page, id, ["#37446a", "#ac6d32", "#317f6d", "#7e3b75"][index]));
  }
  await page.locator("#poseFiles").setInputFiles(files);
  await page.waitForFunction(count => document.querySelector("#poseSourceBadge").textContent === count + " / 4 张已载入", files.length, { polling: 20 });
  return files;
}

scenario("work closing imports four independent sources and preserves every planned hold", async page => {
  await importWorkClosing(page, { omit: "WP05" });
  assert.equal(await page.locator("#poseChoices button").count(), 4);
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.match(await page.locator("#poseScriptMissing").textContent(), /WP05/);
  assert.doesNotMatch(await page.locator("#poseScriptMissing").textContent(), /P00/);
  const bridge = await fixture(page, "WP05", "#317f6d");
  await page.locator("#poseFiles").setInputFiles(bridge);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "4 / 4 张已载入");
  assert.equal(await page.locator("#playSequence").isDisabled(), false);
  const ready = await exportRecord(page);
  assert.equal(ready.previewVersion, "pose-0.8");
  assert.equal(ready.sources.length, 4);
  assert.deepEqual(ready.requiredPoseIds, ["WP01", "WP03", "WP04", "WP05"]);
  assert.deepEqual(ready.script.segments.map(segment => [segment.pose, segment.durationMs]),
    [["WP01", 240], ["WP04", 240], ["WP05", 180], ["WP03", 540]]);
  assert.equal(ready.playback.resetPose, "WP01");
  for (const scale of [1, 2]) {
    await page.locator('button[data-scale="' + scale + '"]').click();
    const size = await page.locator("#poseCanvas").boundingBox();
    assert.equal(size.width, 186 * scale); assert.equal(size.height, 248 * scale);
  }
  await page.locator("#playSequence").click();
  for (const segment of ready.script.segments) {
    await checkPose(page, segment.pose, segment.phase);
    await advance(page, segment.durationMs - 1); await checkPose(page, segment.pose, segment.phase);
    await advance(page, 1);
  }
  const completed = await exportRecord(page);
  assert.equal(completed.playback.status, "completed");
  assert.equal(completed.playback.pose, "WP03");
  assert.equal(completed.playback.elapsedMs, 1200);
  assert.equal(completed.playback.schedulerActive, false);
  assert.deepEqual(completed.events.entries.filter(event => event.run === completed.playback.run && ["play", "phase"].includes(event.type)).map(event => event.phaseIndex), [0, 1, 2, 3, 4]);
  await advance(page, 5000); await checkPose(page, "WP03", "complete");
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("work pause resume manual selection and stop preserve the correct outfit endpoint", async page => {
  await importWorkClosing(page);
  await page.locator('button[data-pose="WP01"]').click();
  const canvas = page.locator("#poseCanvas");
  async function captureEndpoint() {
    // UI controls scroll the page. Compare the full canvas at the same viewport position.
    await canvas.evaluate(element => element.scrollIntoView({ block: "center" }));
    return canvas.screenshot();
  }
  const start = await captureEndpoint();
  await page.locator("#playSequence").click(); await advance(page, 479);
  await checkPose(page, "WP04", "close");
  await page.locator("#pauseSequence").click(); await advance(page, 2000);
  const paused = await exportRecord(page);
  assert.equal(paused.playback.elapsedMs, 479); assert.equal(paused.playback.phaseElapsedMs, 239);
  assert.equal(paused.playback.schedulerActive, false);
  await page.locator("#resumeSequence").click(); await advance(page, 1); await checkPose(page, "WP05", "turn-grip");
  await page.locator("#stopSequence").click(); await checkPose(page, "WP01", "static");
  assert.deepEqual(await captureEndpoint(), start);
  await advance(page, 3000); await checkPose(page, "WP01", "static");
  await page.locator('button[data-pose="WP05"]').click();
  assert.equal((await exportRecord(page)).playback.scriptId, null);
  await page.locator("#stopSequence").click(); await checkPose(page, "WP01", "static");
  await page.locator("#playSequence").click(); await advance(page, 600);
  await page.locator('button[data-pose="WP03"]').click();
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  await advance(page, 2000); await checkPose(page, "WP03", "static");
  const idle = await fixture(page, "P00", "#225566");
  await page.locator("#poseFiles").setInputFiles(idle);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "4 / 4 张已载入");
  await page.locator("#poseReviewSet").selectOption("keyposes"); await checkPose(page, "P00", "static");
  await page.locator("#poseReviewSet").selectOption("work-closing"); await checkPose(page, "WP01", "static");
  assert.equal(await page.locator("#stopSequence").isDisabled(), false);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("work reduced motion and hidden states cancel without reviving an obsolete cursor", async page => {
  await importWorkClosing(page);
  for (const source of ["user", "system"]) {
    await page.locator("#playSequence").click(); await advance(page, 510); await checkPose(page, "WP05");
    if (source === "user") await page.locator("#poseReduceMotion").check();
    else await page.emulateMedia({ reducedMotion: "reduce" });
    await waitForFixture(page, () => document.querySelector("#poseCanvas").dataset.status === "reduced");
    await checkPose(page, "WP03", "static");
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    assert.equal(await page.locator("#playSequence").isDisabled(), true);
    await page.locator('button[data-pose="WP04"]').click(); await checkPose(page, "WP04", "static");
    await page.locator("#poseReviewSet").selectOption("keyposes");
    await page.locator("#poseReviewSet").selectOption("work-closing"); await checkPose(page, "WP03", "static");
    if (source === "user") await page.locator("#poseReduceMotion").uncheck();
    else await page.emulateMedia({ reducedMotion: "no-preference" });
    await waitForFixture(page, () => !document.querySelector("#playSequence").disabled);
    await advance(page, 5000); await checkPose(page, "WP03", "static");
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  }
  await page.locator("#playSequence").click(); await advance(page, 500);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: true });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await advance(page, 3000); await checkPose(page, "WP05", "static");
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", { configurable: true, value: false });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await advance(page, 3000); await checkPose(page, "WP05", "static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("work invalid import rolls back every new source and clear releases confirmed sources", async page => {
  const files = await importWorkClosing(page);
  await page.locator('button[data-pose="WP05"]').click();
  const before = await exportRecord(page);
  const pixels = await page.locator("#poseCanvas").screenshot();
  const replacement = await fixture(page, "WP04", "#ffaa00", 1086, 1448, "-new");
  const broken = { name: "WP05-broken.png", mimeType: "image/png", buffer: Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]) };
  await page.locator("#poseFiles").setInputFiles([replacement, broken]);
  await waitForFixture(page, () => !document.querySelector("#poseImportError").hidden && !document.querySelector("#exportPoseReview").disabled);
  const after = await exportRecord(page);
  assert.deepEqual(after.sources, before.sources);
  assert.deepEqual(after.currentSource, before.currentSource);
  assert.deepEqual(await page.locator("#poseCanvas").screenshot(), pixels);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 5, "four confirmed PNGs plus the latest JSON download");
  const selected = files.find(file => file.name.includes("WP05"));
  assert.equal(after.currentSource.sha256, createHash("sha256").update(selected.buffer).digest("hex"));
  const newBridge = await fixture(page, "WP05", "#23aa77", 1086, 1448, "-replacement");
  await page.locator("#playSequence").click(); await advance(page, 500);
  await page.locator("#pauseSequence").click();
  await page.locator("#poseFiles").setInputFiles(newBridge);
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "4 / 4 张已载入");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  assert.equal((await exportRecord(page)).currentSource.sha256, createHash("sha256").update(newBridge.buffer).digest("hex"));
  await page.locator("#clearPoseFiles").click();
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "0 / 4 张已载入");
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-pose"), "WP01");
  assert.equal(await page.locator("#poseImage").isVisible(), false);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

scenario("work closing completes once on the real browser clock with four decoded image sources sampled", async (page, record) => {
  await importWorkClosing(page);
  assert.equal(await page.evaluate(() => typeof window.__poseTestAdvance), "undefined", "no controlled animation clock in this scenario");
  await page.evaluate(() => {
    const canvas = document.createElement("canvas"); canvas.width = 1; canvas.height = 1;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    const samples = [];
    let pending = null;
    const sample = () => {
      const image = document.querySelector("#poseImage");
      const status = document.querySelector("#poseCanvas").dataset.status;
      if (["playing", "completed"].includes(status) && image.complete && image.naturalWidth > 0 && getComputedStyle(image).display !== "none") {
        context.clearRect(0, 0, 1, 1);
        context.drawImage(image, Math.floor(image.naturalWidth / 2), Math.floor(image.naturalHeight / 2), 1, 1, 0, 0, 1, 1);
        const rgba = Array.from(context.getImageData(0, 0, 1, 1).data);
        if (!samples.length || samples.at(-1).rgba.join() !== rgba.join()) samples.push({ atMs: performance.now(), rgba });
      }
      pending = requestAnimationFrame(sample);
    };
    pending = requestAnimationFrame(sample);
    window.__poseStopPixelSampling = () => { cancelAnimationFrame(pending); return samples; };
  });
  await page.locator("#playSequence").click();
  await page.waitForFunction(() => document.querySelector("#poseCanvas").dataset.status === "completed", undefined, { timeout: 6000 });
  const imageSamples = await page.evaluate(() => window.__poseStopPixelSampling());
  const completed = await exportRecord(page);
  const phases = completed.events.entries.filter(event => event.run === completed.playback.run && ["play", "phase"].includes(event.type));
  record.realClock = { configuredMs: completed.script.totalMs, observedElapsedMs: completed.playback.observedElapsedMs,
    finalPose: completed.playback.pose, schedulerActive: completed.playback.schedulerActive, phaseEvents: phases, imageSamples };
  assert.deepEqual(imageSamples.map(sample => sample.rgba), [[55, 68, 106, 255], [172, 109, 50, 255], [49, 127, 109, 255], [126, 59, 117, 255]],
    "the visible image element must expose all four distinct synthetic source pixels in order");
  assert.deepEqual(phases.map(event => event.phaseIndex), [0, 1, 2, 3, 4], "each planned phase must reach the real browser timeline");
  assert.deepEqual(phases.map(event => event.pose), ["WP01", "WP04", "WP05", "WP03", "WP03"]);
  assert.ok(completed.playback.observedElapsedMs >= 1200 && completed.playback.observedElapsedMs < 6000);
  assert.equal(completed.playback.elapsedMs, 1200);
  assert.equal(completed.playback.schedulerActive, false);
  const digest = completed.currentSource.sha256;
  await page.waitForTimeout(250);
  const still = await exportRecord(page);
  assert.equal(still.playback.run, completed.playback.run);
  assert.equal(still.playback.pose, "WP03");
  assert.equal(still.currentSource.sha256, digest);
  assert.equal(still.playback.schedulerActive, false);
}, { controlledClock: false });

const workPutdownPoses = ["WP03", "WP06", "WP07", "WP08", "WP09", "WP10", "WP11", "WP12", "WP13", "WP14", "W01"];
const workPutdownStarts = [0, 240, 420, 600, 780, 900, 1020, 1140, 1260, 1380, 1500];
const workPutdownColors = ["#3b527d", "#a06b34", "#397d62", "#803e74", "#326b9d", "#ad5338", "#6a8242", "#845a9f", "#2d918b", "#9b7843", "#465061"];
async function importWorkPutdown(page, { omit = [] } = {}) {
  await page.locator("#poseReviewSet").selectOption("work-putdown");
  const files = [];
  for (const [index, id] of workPutdownPoses.entries()) {
    if (!omit.includes(id)) files.push(await fixture(page, id, workPutdownColors[index]));
  }
  await page.locator("#poseFiles").setInputFiles(files);
  await page.waitForFunction(count => document.querySelector("#poseSourceBadge").textContent === count + " / 11 张已载入", files.length, { polling: 20 });
  return files;
}

scenario("joined work timeline reports missing originals and resumes inside the shared closed hold", async page => {
  await importWorkClosing(page, { omit: "WP05" });
  await importWorkPutdown(page);
  await page.locator("#poseReviewSet").selectOption("work-close-putdown");
  await checkPose(page, "W01", "static");
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.match(await page.locator("#poseScriptMissing").textContent(), /WP05/);
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "WP05", "#317f6d"));
  await waitForFixture(page, () => !document.querySelector("#playSequence").disabled);
  await page.locator("#playSequence").click();
  await checkPose(page, "WP01", "enter");
  await advance(page, 800);
  await page.locator("#pauseSequence").click();
  await advance(page, 3000);
  await checkPose(page, "WP03", "closed");
  await page.locator("#resumeSequence").click();
  await advance(page, 399);
  await checkPose(page, "WP03", "closed");
  await advance(page, 1);
  await checkPose(page, "WP06", "lower-hands");
  await advance(page, 1619);
  await checkPose(page, "W01", "idle-return");
  await advance(page, 1);
  await checkPose(page, "W01", "complete");
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("work putdown imports eleven independent sources and consumes every candidate hold", async page => {
  await importWorkPutdown(page, { omit: ["W01", "WP12"] });
  assert.equal(await page.locator("#poseChoices button").count(), 11);
  assert.equal(await page.locator("#scriptSelect option").count(), 1);
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.equal(await page.locator("#stopSequence").isDisabled(), true);
  assert.match(await page.locator("#poseScriptMissing").textContent(), /W01、WP12/);
  assert.doesNotMatch(await page.locator("#poseScriptMissing").textContent(), /P00|WP01|WP04|WP05/);
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-pose"), "W01");
  assert.equal(await page.locator("#poseImage").isVisible(), false);
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "W01", workPutdownColors.at(-1)));
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "10 / 11 张已载入");
  await checkPose(page, "W01", "static");
  assert.equal(await page.locator("#stopSequence").isDisabled(), false);
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  await page.locator("#poseFiles").setInputFiles(await fixture(page, "WP12", workPutdownColors[7]));
  await waitForFixture(page, () => document.querySelector("#poseSourceBadge").textContent === "11 / 11 张已载入");
  await checkPose(page, "W01", "static");
  assert.equal(await page.locator("#playSequence").isDisabled(), false);
  for (const scale of [1, 2]) {
    await page.locator(`button[data-scale="${scale}"]`).click();
    const size = await page.locator("#poseCanvas").boundingBox();
    assert.deepEqual([size.width, size.height], [186 * scale, 248 * scale]);
    for (const pose of workPutdownPoses) {
      await page.locator(`button[data-pose="${pose}"]`).click();
      await checkPose(page, pose, "static");
      assert.deepEqual(await page.locator("#poseImage").evaluate(image => [image.naturalWidth, image.naturalHeight, image.style.left, image.style.top, image.style.width, image.style.height]), [1086, 1448, "0%", "0%", "100%", "100%"]);
    }
  }
  const ready = await exportRecord(page);
  assert.equal(ready.previewVersion, "pose-0.8"); assert.equal(ready.reviewSet.id, "work-putdown");
  assert.equal(ready.sources.length, 11); assert.deepEqual(ready.missingPoseIds, []);
  assert.deepEqual(ready.requiredPoseIds, ["W01", ...workPutdownPoses.slice(0, -1)]);
  assert.deepEqual([ready.reviewSet.resetPose, ready.reviewSet.reducedEntryPose, ready.playbackPolicy.resetPose, ready.playbackPolicy.naturalFinalPose, ready.playbackPolicy.reducedMotionFallback], ["W01", "W01", "W01", "W01", "W01"]);
  assert.deepEqual(ready.currentSource.sourceRect, { x: 0, y: 0, width: 1086, height: 1448 });
  assert.equal(ready.script.totalMs, 1860);
  await page.locator("#playSequence").click();
  for (const segment of ready.script.segments) {
    await checkPose(page, segment.pose, segment.phase);
    await advance(page, segment.durationMs - 1); await checkPose(page, segment.pose, segment.phase);
    assert.equal(await page.locator("#poseCanvas").getAttribute("data-status"), "playing");
    await advance(page, 1);
  }
  const completed = await exportRecord(page);
  assert.equal(completed.playback.pose, "W01"); assert.equal(completed.playback.status, "completed");
  assert.equal(completed.playback.elapsedMs, 1860); assert.equal(completed.playback.phaseIndex, 11);
  assert.equal(completed.playback.schedulerActive, false);
  assert.deepEqual(completed.events.entries.filter(event => event.run === completed.playback.run && ["play", "phase"].includes(event.type)).map(event => event.phaseIndex), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  await advance(page, 5000); await checkPose(page, "W01", "complete");
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("work putdown every phase stops at W01 or cancels on manual choice and pause resumes its cursor", async (page, record) => {
  await importWorkPutdown(page);
  await page.locator("#poseGuides").uncheck();
  const w01 = await page.locator("#poseCanvas").screenshot();
  record.phaseControls = [];
  for (const [index, start] of workPutdownStarts.entries()) {
    await page.locator("#playSequence").click(); await advance(page, start + 50);
    await checkPose(page, workPutdownPoses[index]);
    await page.locator("#stopSequence").click(); await checkPose(page, "W01", "static");
    assert.deepEqual(await page.locator("#poseCanvas").screenshot(), w01, "Stop must return the same W01 pixels in phase " + index);
    await advance(page, 3000); await checkPose(page, "W01", "static");
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
    await page.locator("#playSequence").click(); await advance(page, start + 50);
    const selected = workPutdownPoses[(index + 1) % workPutdownPoses.length];
    await page.locator(`button[data-pose="${selected}"]`).click();
    await advance(page, 3000); await checkPose(page, selected, "static");
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
    record.phaseControls.push({ phaseIndex: index, pose: workPutdownPoses[index], stopPose: "W01", manualPose: selected, stoppedPixelsEqual: true });
  }
  await page.locator("#playSequence").click(); await advance(page, 779);
  await checkPose(page, "WP08", "last-touch");
  await page.locator("#pauseSequence").click(); await advance(page, 2000);
  const paused = await exportRecord(page);
  assert.equal(paused.playback.elapsedMs, 779); assert.equal(paused.playback.phaseElapsedMs, 179);
  assert.equal(paused.playback.schedulerActive, false);
  await page.locator("#resumeSequence").click(); await advance(page, 1);
  await checkPose(page, "WP09", "lower");
  await page.locator("#pauseSequence").click(); await page.locator("#stopSequence").click();
  await checkPose(page, "W01", "static");
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
});

scenario("work putdown user and system reduced motion cancel every phase while hidden preserves each image", async (page, record) => {
  await importWorkPutdown(page);
  record.preferenceCoverage = "User checkbox plus browser reduced-motion emulation; no real macOS preference change.";
  record.visibilityCoverage = "Controlled document.hidden and visibilitychange; no OS background claim.";
  record.reducedCases = [];
  for (const source of ["user", "system"]) {
    const change = async value => {
      if (source === "user") await page.locator("#poseReduceMotion").setChecked(value);
      else await page.emulateMedia({ reducedMotion: value ? "reduce" : "no-preference" });
    };
    for (const [index, start] of workPutdownStarts.entries()) {
      await page.locator("#playSequence").click(); await advance(page, start + 50);
      if (index % 2) await page.locator("#pauseSequence").click();
      await change(true);
      await waitForFixture(page, () => document.querySelector("#poseCanvas").dataset.status === "reduced");
      await checkPose(page, "W01", "static");
      assert.equal(await page.locator("#playSequence").isDisabled(), true);
      assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
      await change(false);
      await waitForFixture(page, () => !document.querySelector("#playSequence").disabled);
      await advance(page, 3000); await checkPose(page, "W01", "static");
      assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
      record.reducedCases.push({ source, phaseIndex: index, previousStatus: index % 2 ? "paused" : "playing", fallback: "W01" });
    }
    await page.locator('button[data-pose="WP13"]').click();
    await change(true);
    await waitForFixture(page, () => document.querySelector("#playSequence").disabled);
    await checkPose(page, "WP13", "static");
    await page.locator("#scriptSelect").selectOption("work-putdown"); await checkPose(page, "W01", "static");
    await change(false);
    await waitForFixture(page, () => !document.querySelector("#playSequence").disabled);
  }
  await page.locator("#poseReduceMotion").check();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await waitForFixture(page, () => document.querySelector("#poseSystemMotion").textContent.includes("已开启"));
  await page.locator("#poseReduceMotion").uncheck();
  assert.equal(await page.locator("#playSequence").isDisabled(), true, "system preference remains authoritative");
  await page.locator("#poseReviewSet").selectOption("work-closing"); await checkPose(page, "WP03", "static");
  await page.locator("#poseReviewSet").selectOption("work-putdown"); await checkPose(page, "W01", "static");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await waitForFixture(page, () => !document.querySelector("#playSequence").disabled);
  for (const [index, start] of workPutdownStarts.entries()) {
    await page.locator("#playSequence").click(); await advance(page, start + 50);
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, value: true });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await advance(page, 3000); await checkPose(page, workPutdownPoses[index], "static");
    assert.equal(await page.locator("#playSequence").isDisabled(), true);
    await page.evaluate(() => {
      Object.defineProperty(document, "hidden", { configurable: true, value: false });
      document.dispatchEvent(new Event("visibilitychange"));
    });
    await advance(page, 3000); await checkPose(page, workPutdownPoses[index], "static");
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
    assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  }
  record.hiddenPhases = workPutdownPoses;
});

scenario("work putdown switches to every accepted group without losing sources or resuming obsolete cursors", async page => {
  await importAll(page);
  await importWorkClosing(page);
  const files = await importWorkPutdown(page);
  const shared = createHash("sha256").update(files[0].buffer).digest("hex");
  const before = await exportRecord(page);
  assert.equal(before.sources.length, 20);
  for (const paused of [false, true]) {
    for (const group of ["keyposes", "book", "contact", "boundary", "cycle", "cycle-r02", "work-closing"]) {
      await page.locator("#playSequence").click(); await advance(page, 1200);
      if (paused) await page.locator("#pauseSequence").click();
      await page.locator("#poseReviewSet").selectOption(group);
      const reset = group === "work-closing" ? "WP01" : "P00";
      await advance(page, 3000); await checkPose(page, reset, "static");
      assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
      if (group === "work-closing") {
        await page.locator('button[data-pose="WP03"]').click();
        assert.equal((await exportRecord(page)).currentSource.sha256, shared, "WP03 source identity is shared across both work groups");
      }
      await page.locator("#poseReviewSet").selectOption("work-putdown");
      await checkPose(page, "W01", "static");
      assert.equal(await page.locator("#playSequence").isDisabled(), false);
      assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
    }
  }
  await page.locator("#playSequence").click(); await advance(page, 960);
  await page.locator("#scriptSelect").selectOption("work-putdown");
  await advance(page, 3000); await checkPose(page, "WP03", "static");
  const after = await exportRecord(page);
  assert.equal(after.playback.status, "ready");
  assert.deepEqual(after.sources, before.sources);
  assert.equal(after.playback.schedulerActive, false);
});

scenario("work putdown failed replacement keeps the frozen source and successful replacement remains stopped", async page => {
  await importWorkPutdown(page);
  await page.locator("#poseGuides").uncheck();
  await page.locator("#playSequence").click(); await advance(page, 1200);
  const before = await exportRecord(page);
  const pixels = await page.locator("#poseCanvas").screenshot();
  assert.equal(before.currentSource.pose, "WP12");
  const replacement = await fixture(page, "WP12", "#bb5634", 1086, 1448, "-replacement");
  const broken = { name: "WP13-broken.png", mimeType: "image/png", buffer: Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]) };
  await page.locator("#poseFiles").setInputFiles([replacement, broken]);
  await waitForFixture(page, () => !document.querySelector("#poseImportError").hidden && !document.querySelector("#exportPoseReview").disabled);
  const failed = await exportRecord(page);
  assert.deepEqual(failed.sources, before.sources);
  assert.deepEqual(failed.currentSource, before.currentSource);
  assert.deepEqual(await page.locator("#poseCanvas").screenshot(), pixels);
  await advance(page, 3000); await checkPose(page, "WP12", "static");
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 12, "eleven confirmed PNGs plus one JSON download");
  await page.locator("#playSequence").click(); await advance(page, 1200);
  await page.locator("#poseFiles").setInputFiles(replacement);
  await waitForFixture(page, () => document.querySelector("#poseSourceName").textContent.includes("replacement"));
  await advance(page, 3000); await checkPose(page, "WP12", "static");
  const replaced = await exportRecord(page);
  assert.equal(replaced.currentSource.sha256, createHash("sha256").update(replacement.buffer).digest("hex"));
  assert.notEqual(replaced.currentSource.sha256, before.currentSource.sha256);
  assert.equal(replaced.playback.schedulerActive, false);
  assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 12);
  await page.locator("#stopSequence").click(); await checkPose(page, "W01", "static");
});

scenario("work putdown later imports invalidate delayed success and errors while clear releases pending and confirmed URLs", async page => {
  await importWorkPutdown(page);
  await page.locator('button[data-pose="WP12"]').click();
  await exportRecord(page);
  await page.evaluate(() => {
    const original = HTMLImageElement.prototype.decode;
    HTMLImageElement.prototype.decode = async function () {
      await original.call(this);
      if (window.__poseDelayNextDecode) {
        window.__poseDelayNextDecode = false;
        await new Promise(resolve => { window.__poseReleaseDecode = resolve; });
      }
    };
  });
  const delay = async suffix => {
    const pending = await fixture(page, "WP12", "#bc7834", 1086, 1448, suffix);
    await page.evaluate(() => { window.__poseDelayNextDecode = true; window.__poseReleaseDecode = null; });
    await page.locator("#poseFiles").setInputFiles(pending);
    await waitForFixture(page, () => typeof window.__poseReleaseDecode === "function");
    return pending;
  };
  await delay("-older");
  const latest = await fixture(page, "WP12", "#327e9c", 1086, 1448, "-latest");
  await page.locator("#poseFiles").setInputFiles(latest);
  await waitForFixture(page, () => document.querySelector("#poseSourceName").textContent.includes("latest"));
  await page.evaluate(() => window.__poseReleaseDecode());
  await waitForFixture(page, () => window.__poseTestUrls.size === 12);
  const confirmed = await exportRecord(page);
  assert.equal(confirmed.currentSource.sha256, createHash("sha256").update(latest.buffer).digest("hex"));
  for (const invalidKind of ["mime", "duplicate", "unknown"]) {
    await page.locator("#playSequence").click(); await advance(page, 1200);
    await page.locator("#pauseSequence").click();
    const pending = await delay("-pending-" + invalidKind);
    const invalid = invalidKind === "mime" ? [{ ...pending, mimeType: "image/jpeg" }]
      : invalidKind === "duplicate" ? [{ ...pending, name: "WP12-a.png" }, { ...pending, name: "WP12-b.png" }]
      : [{ ...pending, name: "WP15-unsupported.png" }];
    await page.locator("#poseFiles").setInputFiles(invalid);
    await waitForFixture(page, () => !document.querySelector("#poseImportError").hidden && !document.querySelector("#exportPoseReview").disabled);
    await page.evaluate(() => window.__poseReleaseDecode());
    await waitForFixture(page, () => window.__poseTestUrls.size === 12);
    const result = await exportRecord(page);
    assert.deepEqual(result.currentSource, confirmed.currentSource, invalidKind);
    assert.equal(result.sources.length, 11);
    assert.equal(result.playback.schedulerActive, false);
    assert.equal(await page.locator("#resumeSequence").isDisabled(), true);
    assert.equal(await page.locator("#poseImportError").isVisible(), true);
  }
  await delay("-cleared-pending");
  await page.locator("#clearPoseFiles").click();
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
  await page.evaluate(() => window.__poseReleaseDecode());
  await waitForFixture(page, () => window.__poseTestUrls.size === 0);
  await advance(page, 5000);
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "0 / 11 张已载入");
  assert.equal(await page.locator("#poseCanvas").getAttribute("data-pose"), "W01");
  assert.equal(await page.locator("#poseImage").isVisible(), false);
  assert.equal(await page.locator("#playSequence").isDisabled(), true);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: false })));
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
});

scenario("work putdown actual reload and close release sources downloads and the playback scheduler", async (page, record, context) => {
  const attachExit = async key => page.evaluate(key => {
    window.addEventListener("pagehide", event => localStorage.setItem(key, JSON.stringify({
      persisted: event.persisted,
      urls: window.__poseTestUrls.size,
      pendingRaf: window.__poseTestPending(),
      animations: document.getAnimations().length,
      status: document.querySelector("#poseCanvas").dataset.status,
      schedulerActive: document.querySelector("#poseCanvas").dataset.schedulerActive
    })), { once: true });
  }, key);
  const readExit = async (reader, key) => {
    const exit = await reader.evaluate(key => JSON.parse(localStorage.getItem(key)), key);
    assert.deepEqual(exit, { persisted: false, urls: 0, pendingRaf: 0, animations: 0, status: "pagehide", schedulerActive: "false" });
    return exit;
  };
  await importWorkPutdown(page); await exportRecord(page);
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 12);
  await page.locator("#playSequence").click(); await advance(page, 1200);
  await attachExit("work-putdown-reload");
  await page.reload();
  assert.equal(await page.locator("#poseImage").isVisible(), false);
  assert.equal(await page.locator("#poseSourceBadge").textContent(), "0 / 6 张已载入");
  assert.equal(await page.evaluate(() => window.__poseTestUrls.size), 0);
  assert.equal(await page.evaluate(() => window.__poseTestPending()), 0);
  record.reload = await readExit(page, "work-putdown-reload");
  await importWorkPutdown(page); await exportRecord(page);
  await page.locator("#playSequence").click(); await advance(page, 1450);
  await attachExit("work-putdown-close");
  const witness = await context.newPage();
  await witness.goto(previewUrl);
  await Promise.all([page.waitForEvent("close"), page.close({ runBeforeUnload: true })]);
  record.close = await readExit(witness, "work-putdown-close");
  await witness.close();
});

scenario("work putdown completes once on the real browser clock with eleven decoded images sampled", async (page, record) => {
  await importWorkPutdown(page);
  assert.equal(await page.evaluate(() => typeof window.__poseTestAdvance), "undefined");
  await page.evaluate(() => {
    const canvas = document.createElement("canvas"); canvas.width = 1; canvas.height = 1;
    const context = canvas.getContext("2d", { willReadFrequently: true });
    const samples = [];
    let pending = null;
    const sample = () => {
      const image = document.querySelector("#poseImage");
      const status = document.querySelector("#poseCanvas").dataset.status;
      if (["playing", "completed"].includes(status) && image.complete && image.naturalWidth > 0 && getComputedStyle(image).display !== "none") {
        context.clearRect(0, 0, 1, 1);
        context.drawImage(image, Math.floor(image.naturalWidth / 2), Math.floor(image.naturalHeight / 2), 1, 1, 0, 0, 1, 1);
        const rgba = Array.from(context.getImageData(0, 0, 1, 1).data);
        if (!samples.length || samples.at(-1).rgba.join() !== rgba.join()) samples.push({ atMs: performance.now(), rgba });
      }
      pending = requestAnimationFrame(sample);
    };
    pending = requestAnimationFrame(sample);
    window.__poseStopPutdownSampling = () => { cancelAnimationFrame(pending); return samples; };
  });
  await page.locator("#playSequence").click();
  await page.waitForFunction(() => document.querySelector("#poseCanvas").dataset.status === "completed", undefined, { timeout: 6000 });
  const imageSamples = await page.evaluate(() => window.__poseStopPutdownSampling());
  const completed = await exportRecord(page);
  const phases = completed.events.entries.filter(event => event.run === completed.playback.run && ["play", "phase"].includes(event.type));
  record.realClock = { configuredMs: completed.script.totalMs, observedElapsedMs: completed.playback.observedElapsedMs,
    finalPose: completed.playback.pose, schedulerActive: completed.playback.schedulerActive, phaseEvents: phases, imageSamples };
  assert.deepEqual(imageSamples.map(sample => sample.rgba), workPutdownColors.map(color => [parseInt(color.slice(1, 3), 16), parseInt(color.slice(3, 5), 16), parseInt(color.slice(5, 7), 16), 255]),
    "the visible image element must expose all eleven distinct synthetic source pixels in order");
  assert.deepEqual(phases.map(event => event.phaseIndex), [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]);
  assert.deepEqual(phases.map(event => event.pose), [...workPutdownPoses, "W01"]);
  assert.ok(completed.playback.observedElapsedMs >= 1860 && completed.playback.observedElapsedMs < 6000);
  assert.equal(completed.playback.elapsedMs, 1860);
  assert.equal(completed.playback.phase, "complete");
  assert.equal(completed.playback.schedulerActive, false);
  const digest = completed.currentSource.sha256;
  await page.waitForTimeout(250);
  const still = await exportRecord(page);
  assert.equal(still.playback.run, completed.playback.run);
  assert.equal(still.playback.pose, "W01");
  assert.equal(still.currentSource.sha256, digest);
  assert.equal(still.playback.schedulerActive, false);
}, { controlledClock: false });
