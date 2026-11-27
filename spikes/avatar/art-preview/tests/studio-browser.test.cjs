"use strict";

const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const os = require("node:os");
const { createHash } = require("node:crypto");
const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const { pathToFileURL } = require("node:url");
const { before, after, test } = require("node:test");
const { chromium } = require("playwright");
const PoseCore = require("../pose-preview-core.js");

const repository = path.resolve(__dirname, "../../../..");
const previewUrl = pathToFileURL(path.join(__dirname, "..", "studio-preview.html")).href;
const output = process.env.AVATAR_PREVIEW_ARTIFACTS
  ? path.join(process.env.AVATAR_PREVIEW_ARTIFACTS, "studio") : null;
const cycle = PoseCore.getScript("cycle-r02-full");
const runFile = promisify(execFile);
const digest = bytes => createHash("sha256").update(bytes).digest("hex");
const execution = {
  schema: "u-aetheria.studio-browser-checks.v1",
  startedAt: new Date().toISOString(),
  node: process.version,
  playwright: require("playwright/package.json").version,
  platform: process.platform,
  pageProtocol: "file:",
  scope: "Synthetic browser integration only; no original-art, native Binding, physical display, or iPhone acceptance.",
  checks: []
};
let browser;
let temporary;
let bundleDirectory;
let manifest;
let bundleFiles;

before(async () => {
  if (output) await fs.mkdir(output, { recursive: true });
  temporary = await fs.mkdtemp(path.join(os.tmpdir(), "u-aetheria-studio-browser-"));
  bundleDirectory = path.join(temporary, "synthetic");
  const generated = await runFile(process.env.PYTHON || "python3", [
    "-B", path.join(repository, "spikes/avatar/pet/qiguang_sample.py"),
    "prepare", "--synthetic", "--output", bundleDirectory
  ], { cwd: repository, timeout: 60000 });
  execution.fixture = JSON.parse(generated.stdout);
  assert.equal(execution.fixture.input_kind, "synthetic");
  const manifestBytes = await fs.readFile(path.join(bundleDirectory, "sample.json"));
  manifest = JSON.parse(manifestBytes);
  const paths = [...new Set(Object.values(manifest.assets).map(asset => asset.path))].sort();
  bundleFiles = [
    { name: "sample.json", mimeType: "application/json", buffer: manifestBytes },
    ...await Promise.all(paths.map(async relative => ({
      name: path.basename(relative), mimeType: "image/png",
      buffer: await fs.readFile(path.join(bundleDirectory, relative))
    })))
  ];
  execution.fixture.manifestSha256 = digest(manifestBytes);
  assert.equal(paths.length, 42);
  assert.equal(Object.keys(manifest.assets).length, 43);
  assert.equal(manifest.cycle.total_ms, cycle.totalMs);
  const executablePath = process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH
    || process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE;
  browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  execution.chromium = browser.version();
  console.log(`Studio browser: Chromium ${execution.chromium}; Playwright ${execution.playwright}; ${process.version}`);
});

after(async () => {
  if (browser) await browser.close();
  execution.finishedAt = new Date().toISOString();
  if (output) await fs.writeFile(path.join(output, "execution.json"), JSON.stringify(execution, null, 2) + "\n");
  if (temporary) await fs.rm(temporary, { recursive: true, force: true });
});

function scenario(name, run, options = {}) {
  test(name, { timeout: 45000 }, async () => {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 960 }, deviceScaleFactor: 1,
      reducedMotion: "no-preference", ...options
    });
    const page = await context.newPage();
    const errors = [];
    const externalRequests = [];
    const record = { name, status: "running" };
    execution.checks.push(record);
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => {
      if (/^(https?|wss?):/.test(request.url())) externalRequests.push(request.url());
    });
    page.on("websocket", socket => externalRequests.push(socket.url()));
    page.on("requestfailed", request => {
      if (["document", "script", "stylesheet"].includes(request.resourceType())) {
        errors.push(`Required ${request.resourceType()} failed: ${request.failure()?.errorText}`);
      }
    });
    try {
      await page.goto(previewUrl);
      await page.waitForFunction(() => Boolean(window.AppearanceStudioReview));
      await run(page, record, context);
      assert.deepEqual(errors, [], "the UI must not produce page errors");
      assert.deepEqual(externalRequests, [], "the local studio must not access external services");
      record.status = "passed";
    } catch (error) {
      record.status = "failed";
      record.error = error.message;
      throw error;
    } finally {
      record.pageErrors = errors;
      record.externalRequests = externalRequests;
      if (output && !page.isClosed()) {
        const basename = String(execution.checks.length).padStart(2, "0") + "-" + name.replace(/[^a-z0-9]+/gi, "-").toLowerCase();
        try {
          const state = await snapshot(page);
          await fs.writeFile(path.join(output, basename + ".json"), JSON.stringify(state, null, 2) + "\n");
          // All imported pixels in this suite come from the explicit synthetic generator.
          await page.screenshot({ path: path.join(output, basename + ".png"), fullPage: true });
          record.snapshot = basename + ".json";
          record.screenshot = basename + ".png";
        } catch (error) { record.captureError = error.message; }
      }
      await context.close();
    }
  });
}

async function snapshot(page) {
  return page.evaluate(() => window.AppearanceStudioReview.snapshot());
}

async function exposeControl(page, selector) {
  const closed = page.locator(selector).locator("xpath=ancestor::details[not(@open)]");
  for (let index = (await closed.count()) - 1; index >= 0; index--) {
    await closed.nth(index).locator(":scope > summary").click();
  }
}

async function allowSynthetic(page) {
  await exposeControl(page, "#allow-synthetic");
  await page.locator("#allow-synthetic").check();
}

async function importBundle(page, { directory = false } = {}) {
  await allowSynthetic(page);
  if (directory) await page.locator("#studio-directory").setInputFiles(bundleDirectory);
  else await page.locator("#studio-import").setInputFiles(bundleFiles);
  await page.waitForFunction(() => {
    const state = window.AppearanceStudioReview.snapshot();
    return !state.loading && state.preview?.inputKind === "synthetic" && !state.importError;
  });
  await expectDecoded(page);
  return snapshot(page);
}

async function expectDecoded(page) {
  await page.waitForFunction(() => {
    const image = document.querySelector("#stage-image");
    return image.complete && image.naturalWidth > 0 && image.naturalHeight > 0;
  });
}

async function manualReceipts(page) {
  await exposeControl(page, "#manual-receipts");
  await page.locator("#manual-receipts").check();
  await page.locator("#fixture-select").selectOption("success");
}

async function confirmPreview(page) {
  await manualReceipts(page);
  await page.locator("#demo-apply").click();
  await page.locator("#receipt-first-frame").click();
  await page.locator("#receipt-confirm").click();
  await page.waitForFunction(() => window.AppearanceStudioReview.snapshot().phase === "applied");
  return (await snapshot(page)).confirmed;
}

async function imagePixels(page) {
  await expectDecoded(page);
  const result = await page.locator("#stage-image").evaluate(image => {
    const canvas = document.createElement("canvas");
    canvas.width = 32; canvas.height = 32;
    const context = canvas.getContext("2d");
    context.drawImage(image, 0, 0, 32, 32);
    return { width: image.naturalWidth, height: image.naturalHeight,
      pixels: Array.from(context.getImageData(0, 0, 32, 32).data),
      objectFit: getComputedStyle(image).objectFit };
  });
  return { width: result.width, height: result.height, objectFit: result.objectFit,
    sha256: digest(Buffer.from(result.pixels)) };
}

function assertReleased(state) {
  assert.equal(state.resources.activeObjectUrls, 0);
  assert.equal(state.resources.ownedBundles, 0);
  assert.equal(state.resources.pendingBatches, 0);
  assert.equal(state.resources.activeApplicationTimers, 0);
  assert.equal(state.resources.downloadUrls, 0);
  assert.equal(state.playback.schedulerActive, false);
  assert.equal(state.pending, null);
}

scenario("empty local studio loads no artwork and cannot apply", async page => {
  const state = await snapshot(page);
  assert.equal(state.preview, null);
  assert.equal(state.confirmed, null);
  assert.equal(state.loading, false);
  assert.equal(state.claims.nativeBindingWritten, false);
  assert.equal(state.claims.originalArtAcceptance, false);
  assertReleased(state);
  assert.equal(await page.locator("#demo-apply").isDisabled(), true);
  assert.equal(await page.locator("#play-cycle").isDisabled(), true);
  assert.equal(await page.locator("#motion-progress").isVisible(), false);
  assert.equal(await page.locator("#allow-synthetic").isChecked(), false);
  assert.equal(await page.locator("#stage-image").evaluate(image => image.hasAttribute("src")), false);
  const localImages = await page.locator("img[src]").evaluateAll(images => images.map(image => image.getAttribute("src")));
  assert.deepEqual(localImages, []);
});

scenario("synthetic W06 bundle needs explicit opt in and keeps its synthetic identity", async page => {
  await page.locator("#studio-import").setInputFiles(bundleFiles);
  await page.waitForFunction(() => {
    const state = window.AppearanceStudioReview.snapshot();
    return !state.loading && Boolean(state.importError);
  });
  assert.equal((await snapshot(page)).preview, null);
  assertReleased(await snapshot(page));
  const state = await importBundle(page, { directory: true });
  assert.equal(state.preview.inputKind, "synthetic");
  assert.equal(state.preview.metadata.semanticRoutes, 43);
  assert.equal(state.preview.metadata.uniquePng, 42);
  assert.equal(state.preview.metadata.originalArtReviewedByThisTool, false);
  assert.equal(state.resources.activeObjectUrls, 42);
  assert.equal(await page.locator("#motion-progress").isVisible(), true);
  assert.equal(state.confirmed, null);
  assert.equal(await page.locator("#synthetic-banner").isVisible(), true);
  assert.match(await page.locator("#synthetic-banner").innerText(), /合成|synthetic/i);
});

scenario("sixteen expressions decode distinct full canvases at both CSS scales", async (page, record) => {
  await importBundle(page);
  const observed = [];
  for (const form of ["full", "half"]) {
    await page.locator("#form-select").selectOption(form);
    for (let index = 1; index <= 8; index++) {
      const expression = `E${String(index).padStart(2, "0")}`;
      await page.locator("#expression-select").selectOption(expression);
      const route = `${form}/${expression}`;
      await page.waitForFunction(expected => window.AppearanceStudioReview.snapshot().preview?.route === expected, route);
      const pixels = await imagePixels(page);
      assert.equal(pixels.width, manifest.assets[route].width);
      assert.equal(pixels.height, manifest.assets[route].height);
      assert.equal(pixels.objectFit, "contain");
      assert.deepEqual((await snapshot(page)).preview.asset.sourceRect,
        [0, 0, manifest.assets[route].width, manifest.assets[route].height]);
      observed.push({ route, ...pixels });
    }
  }
  assert.equal(new Set(observed.map(row => row.sha256)).size, 16);
  const backgrounds = new Set();
  for (const scale of [1, 2]) {
    await page.locator("#stage-scale").selectOption(String(scale));
    const box = await page.locator("#studio-stage").boundingBox();
    assert.equal(box.width, 186 * scale);
    assert.equal(box.height, 248 * scale);
    for (const theme of ["light", "dark"]) {
      await page.locator("#stage-theme").selectOption(theme);
      backgrounds.add(await page.locator("#studio-stage").evaluate(element => getComputedStyle(element).backgroundColor));
    }
  }
  assert.equal(backgrounds.size, 2);
  record.decodedExpressions = observed;
});

scenario("preview stays separate and first frame alone does not confirm application", async page => {
  await importBundle(page);
  await manualReceipts(page);
  await page.locator("#expression-select").selectOption("E07");
  assert.equal((await snapshot(page)).confirmed, null);
  await page.locator("#demo-apply").click();
  const starting = await snapshot(page);
  assert.equal(starting.phase, "applying");
  assert.equal(starting.confirmed, null);
  assert.equal(await page.locator("#receipt-confirm").isDisabled(), true);
  await page.locator("#receipt-first-frame").click();
  const firstFrame = await snapshot(page);
  assert.equal(firstFrame.phase, "awaiting-confirmation");
  assert.equal(firstFrame.confirmed, null);
  await page.locator("#receipt-stale").click();
  assert.equal((await snapshot(page)).confirmed, null);
  await page.locator("#receipt-confirm").click();
  const confirmed = (await snapshot(page)).confirmed;
  assert.ok(confirmed);
  assert.equal(confirmed.route, "full/E02");
  await page.locator("#form-select").selectOption("half");
  await page.locator("#expression-select").selectOption("E06");
  const changed = await snapshot(page);
  assert.equal(changed.preview.route, "half/E06");
  assert.deepEqual(changed.confirmed, confirmed);
});

scenario("cancelled and stale demo receipts preserve the previous confirmed package", async page => {
  await importBundle(page);
  const confirmed = await confirmPreview(page);
  await page.locator("#demo-apply").click();
  await page.locator("#receipt-first-frame").click();
  const cancelledGeneration = (await snapshot(page)).pending.generation;
  await page.locator("#cancel-apply").click();
  assert.equal((await snapshot(page)).pending, null);
  assert.deepEqual((await snapshot(page)).confirmed, confirmed);
  await page.locator("#demo-apply").click();
  assert.ok((await snapshot(page)).pending.generation > cancelledGeneration);
  await page.locator("#receipt-first-frame").click();
  await page.locator("#receipt-stale").click();
  const stale = await snapshot(page);
  assert.equal(stale.phase, "awaiting-confirmation");
  assert.deepEqual(stale.confirmed, confirmed);
  await page.locator("#cancel-apply").click();
  assert.deepEqual((await snapshot(page)).confirmed, confirmed);
  await page.locator("#manual-receipts").uncheck();
  await page.locator("#demo-apply").click();
  assert.ok((await snapshot(page)).resources.activeApplicationTimers > 0);
  await page.locator("#cancel-apply").click();
  assert.equal((await snapshot(page)).resources.activeApplicationTimers, 0);
  // Cross both scheduled 350 ms receipt deadlines after cancellation.
  await page.waitForTimeout(800);
  assert.deepEqual((await snapshot(page)).confirmed, confirmed);
  assert.equal((await snapshot(page)).pending, null);
  assert.equal((await snapshot(page)).resources.activeApplicationTimers, 0);
});

scenario("first frame and confirmation failures do not replace confirmed state", async page => {
  await importBundle(page);
  const confirmed = await confirmPreview(page);
  await page.locator("#manual-receipts").uncheck();
  for (const failure of ["first-frame-failure", "confirmation-failure"]) {
    await page.locator("#fixture-select").selectOption(failure);
    await page.locator("#demo-apply").click();
    await page.waitForFunction(() => {
      const state = window.AppearanceStudioReview.snapshot();
      return !state.pending && state.phase === "failed";
    });
    assert.deepEqual((await snapshot(page)).confirmed, confirmed);
  }
});

scenario("unsupported missing and restricted fixtures disable apply without losing confirmation", async page => {
  await importBundle(page);
  const confirmed = await confirmPreview(page);
  for (const fixture of ["unsupported", "missing", "restricted"]) {
    await page.locator("#fixture-select").selectOption(fixture);
    assert.equal(await page.locator("#demo-apply").isDisabled(), true, fixture);
    assert.deepEqual((await snapshot(page)).confirmed, confirmed);
    assert.equal((await snapshot(page)).pending, null);
  }
  await page.locator("#fixture-select").selectOption("success");
  assert.equal(await page.locator("#demo-apply").isDisabled(), false);
});

scenario("missing corrupt and malformed imports retain the prior preview and confirmation", async (page, record) => {
  await importBundle(page);
  const confirmed = await confirmPreview(page);
  await page.locator("#expression-select").selectOption("E07");
  const before = await snapshot(page);
  const image = await imagePixels(page);
  const wrongDigest = "0".repeat(64);
  const changedDigest = bundleFiles[1].name.slice(0, -4);
  const wrongHashManifest = structuredClone(manifest);
  for (const asset of Object.values(wrongHashManifest.assets)) {
    if (asset.sha256 === changedDigest) {
      asset.sha256 = wrongDigest;
      asset.path = `images/${wrongDigest}.png`;
    }
  }
  const wrongHashFiles = [
    { ...bundleFiles[0], buffer: Buffer.from(JSON.stringify(wrongHashManifest)) },
    { ...bundleFiles[1], name: `${wrongDigest}.png` }, ...bundleFiles.slice(2)
  ];
  const invalidInputs = [
    { name: "missing PNG", code: "bundle-count", files: bundleFiles.slice(0, -1) },
    { name: "PNG hash mismatch", code: "file-hash", files: wrongHashFiles },
    { name: "invalid manifest", code: "manifest-json", files: [{ name: "sample.json", mimeType: "application/json", buffer: Buffer.from("{broken") }, ...bundleFiles.slice(1)] }
  ];
  record.rejections = [];
  for (const invalid of invalidInputs) {
    const previousSequence = (await snapshot(page)).importSequence;
    await page.locator("#studio-import").setInputFiles(invalid.files);
    await page.waitForFunction(previous => {
      const state = window.AppearanceStudioReview.snapshot();
      return state.importSequence > previous && !state.loading && Boolean(state.importError);
    }, previousSequence);
    const rejected = await snapshot(page);
    assert.equal(rejected.importError.code, invalid.code, invalid.name);
    assert.deepEqual(rejected.preview, before.preview, invalid.name);
    assert.deepEqual(rejected.confirmed, confirmed, invalid.name);
    assert.equal(rejected.resources.activeObjectUrls, before.resources.activeObjectUrls, invalid.name);
    assert.equal((await imagePixels(page)).sha256, image.sha256, invalid.name);
    record.rejections.push({ input: invalid.name, error: rejected.importError });
  }
  // An arbitrary synthetic PNG is not an accepted C03 single-reference import.
  await page.locator("#studio-single").setInputFiles(bundleFiles[1]);
  await page.waitForFunction(() => !window.AppearanceStudioReview.snapshot().loading && Boolean(window.AppearanceStudioReview.snapshot().importError));
  assert.deepEqual((await snapshot(page)).confirmed, confirmed);
  assert.deepEqual((await snapshot(page)).preview, before.preview);
});

scenario("new preview import preserves confirmation and clear releases all bundle URLs", async page => {
  await importBundle(page);
  const confirmed = await confirmPreview(page);
  await page.locator("#form-select").selectOption("half");
  await page.locator("#expression-select").selectOption("E08");
  await importBundle(page, { directory: true });
  assert.deepEqual((await snapshot(page)).confirmed, confirmed);
  assert.equal((await snapshot(page)).preview.route, "full/E02");
  await page.locator("#clear-assets").click();
  const cleared = await snapshot(page);
  assert.equal(cleared.preview, null);
  assert.equal(cleared.confirmed, null);
  assertReleased(cleared);
  await importBundle(page);
  assert.equal((await snapshot(page)).resources.activeObjectUrls, 42);
});

scenario("one real clock R02 cycle follows shared segments and finishes at P00", async (page, record) => {
  await importBundle(page);
  await page.locator("#play-cycle").click();
  // Read only the live UI state. Timing and phase evidence come from the actual
  // scheduler's events, with no fake clock, screenshots, or exports during playback.
  await page.waitForFunction(() => window.AppearanceStudioReview.snapshot().playback.status === "completed",
    null, { timeout: 15000, polling: 100 });
  const state = await snapshot(page);
  const complete = state.events.items.find(event => event.type === "playback-complete");
  const phases = state.events.items.filter(event => event.type === "playback-phase");
  assert.equal(state.playback.totalMs, cycle.totalMs);
  assert.equal(state.playback.phaseIndex, cycle.segments.length);
  assert.equal(state.playback.pose, cycle.finalPose);
  assert.equal(state.playback.schedulerActive, false);
  assert.ok(complete, "the scheduler must export its real completion event");
  assert.ok(complete.observedMs >= cycle.totalMs && complete.observedMs < cycle.totalMs + 2000,
    `Observed real playback duration ${complete.observedMs} ms`);
  assert.deepEqual(phases.filter(event => event.phaseIndex < cycle.segments.length)
    .map(event => ({ index: event.phaseIndex, pose: event.pose })),
  cycle.segments.map((segment, index) => ({ index, pose: segment.pose })));
  const neutral = manifest.assets["full/E02"];
  assert.equal((await imagePixels(page)).width, neutral.width);
  record.playback = { configuredMs: cycle.totalMs, completion: complete, phases, finalState: state.playback };
});

scenario("Stop reduced motion and simulated visibility cancel playback without restarting", async (page, record) => {
  await importBundle(page);
  const neutral = await imagePixels(page);
  await page.locator("#play-cycle").click();
  await page.waitForFunction(() => window.AppearanceStudioReview.snapshot().playback.phaseIndex >= 1);
  await page.locator("#stop-playback").click();
  let state = await snapshot(page);
  assert.equal(state.playback.pose, "P00");
  assert.equal(state.playback.schedulerActive, false);
  assert.equal((await imagePixels(page)).sha256, neutral.sha256);
  await page.locator("#play-cycle").click();
  await page.locator("#reduce-motion").check();
  state = await snapshot(page);
  assert.equal(state.playback.pose, "P00");
  assert.equal(state.playback.schedulerActive, false);
  await page.locator("#reduce-motion").uncheck();
  assert.equal((await snapshot(page)).playback.schedulerActive, false);
  await page.locator("#play-cycle").click();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForFunction(() => !window.AppearanceStudioReview.snapshot().playback.schedulerActive);
  assert.equal((await snapshot(page)).playback.pose, "P00");
  await page.emulateMedia({ reducedMotion: "no-preference" });
  assert.equal((await snapshot(page)).playback.schedulerActive, false);
  await page.evaluate(() => {
    let hidden = false;
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    window.setStudioTestVisibility = value => { hidden = value; document.dispatchEvent(new Event("visibilitychange")); };
  });
  await page.locator("#play-cycle").click();
  await page.waitForFunction(() => window.AppearanceStudioReview.snapshot().playback.phaseIndex >= 1);
  await page.evaluate(() => window.setStudioTestVisibility(true));
  assert.equal((await snapshot(page)).playback.schedulerActive, false);
  await page.evaluate(() => window.setStudioTestVisibility(false));
  assert.equal((await snapshot(page)).playback.schedulerActive, false);
  record.visibilityCoverage = "Controlled document.hidden + visibilitychange; no OS background lifecycle claim.";
});

scenario("export downloads a real sanitized UI receipt with ordered events", async (page, record) => {
  await importBundle(page);
  await confirmPreview(page);
  await page.locator("#expression-select").selectOption("E08");
  const [download] = await Promise.all([
    page.waitForEvent("download"), page.locator("#export-review").click()
  ]);
  const bytes = await fs.readFile(await download.path());
  const receipt = JSON.parse(bytes);
  assert.ok(receipt.schema);
  assert.ok(receipt.events.items.length > 0);
  assert.equal(receipt.preview.inputKind, "synthetic");
  assert.equal(receipt.confirmed.route, "full/E02");
  const sequence = receipt.events.items.map(event => event.seq);
  assert.equal(receipt.events.dropped, 0);
  assert.deepEqual(sequence, Array.from({ length: sequence.length }, (_, index) => index + 1));
  assert.equal(bytes.includes(Buffer.from(temporary)), false);
  assert.equal(bytes.includes(Buffer.from("blob:")), false);
  await page.waitForFunction(() => window.AppearanceStudioReview.snapshot().resources.downloadUrls === 0);
  record.download = { name: download.suggestedFilename(), bytes: bytes.length, sha256: digest(bytes) };
  if (output) await fs.writeFile(path.join(output, "downloaded-ui-receipt.json"), bytes);
});

scenario("actual reload and close clean timers sources and pending demo application", async (page, record, context) => {
  await importBundle(page);
  await manualReceipts(page);
  await page.locator("#demo-apply").click();
  await page.locator("#play-cycle").click();
  // A closing renderer can drop console messages. Persist the test observation
  // synchronously within this isolated browser context and read it after exit.
  const attachLifecycle = key => page.evaluate(key => {
    window.addEventListener("pagehide", event => {
      localStorage.setItem(key, JSON.stringify({
        persisted: event.persisted, state: window.AppearanceStudioReview.snapshot()
      }));
    }, { once: true });
  }, key);
  const readExit = async (reader, key) => {
    await reader.waitForFunction(key => localStorage.getItem(key) !== null, key);
    const exit = await reader.evaluate(key => JSON.parse(localStorage.getItem(key)), key);
    assert.equal(exit.persisted, false);
    assertReleased(exit.state);
    return exit;
  };
  await attachLifecycle("test-reload");
  await page.reload();
  await page.waitForFunction(() => Boolean(window.AppearanceStudioReview));
  record.reload = await readExit(page, "test-reload");
  const reloaded = await snapshot(page);
  assert.equal(reloaded.preview, null);
  assert.equal(reloaded.confirmed, null);
  assertReleased(reloaded);
  const observer = await context.newPage();
  await observer.goto(previewUrl);
  await page.bringToFront();
  await importBundle(page);
  await page.locator("#play-cycle").click();
  await attachLifecycle("test-close");
  await Promise.all([page.waitForEvent("close"), page.close({ runBeforeUnload: true })]);
  assert.equal(page.isClosed(), true);
  record.close = await readExit(observer, "test-close");
  record.closed = true;
});

scenario("narrow layout has no page overflow and essential controls are keyboard reachable", async page => {
  await importBundle(page);
  const dimensions = await page.evaluate(() => ({
    width: innerWidth, document: document.documentElement.scrollWidth, body: document.body.scrollWidth
  }));
  assert.ok(dimensions.document <= dimensions.width && dimensions.body <= dimensions.width,
    JSON.stringify(dimensions));
  await page.locator("#form-select").focus();
  await page.keyboard.press("h");
  await page.keyboard.press("Tab");
  assert.equal(await page.locator("#expression-select").evaluate(element => element === document.activeElement), true);
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Tab");
  const reachable = new Set();
  for (let index = 0; index < 45; index++) {
    const focused = await page.evaluate(() => document.activeElement?.id || "");
    reachable.add(focused);
    await page.keyboard.press("Tab");
  }
  for (const id of ["import-directory-trigger", "import-single-trigger", "play-cycle", "stage-scale", "stage-theme", "demo-apply", "clear-assets", "export-review"]) {
    assert.ok(reachable.has(id), `${id} must be reachable with Tab`);
  }
}, { viewport: { width: 390, height: 844 } });
