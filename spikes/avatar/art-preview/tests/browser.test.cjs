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

const previewUrl = pathToFileURL(path.join(__dirname, "..", "index.html")).href;
const artifactDirectory = process.env.AVATAR_PREVIEW_ARTIFACTS;
const execution = {
  startedAt: new Date().toISOString(),
  node: process.version,
  playwright: require("playwright/package.json").version,
  platform: process.platform,
  pageProtocol: "file:",
  scope: "Standalone review tool; not macOS, iPhone, Live2D, or production artwork acceptance.",
  checks: []
};
let browser;

before(async () => {
  if (artifactDirectory) await fs.mkdir(artifactDirectory, { recursive: true });
  try {
    browser = await chromium.launch({
      headless: true,
      ...(process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE
        ? { executablePath: process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE }
        : {})
    });
    execution.chromium = browser.version();
    console.log(`Preview browser: Chromium ${execution.chromium}; Playwright ${execution.playwright}; ${process.version}`);
  } catch (error) {
    execution.launchError = error.message;
    throw error; // A missing browser is a failed check, never a silently skipped regression suite.
  }
});

after(async () => {
  if (browser) await browser.close();
  execution.finishedAt = new Date().toISOString();
  if (artifactDirectory) {
    await fs.writeFile(path.join(artifactDirectory, "execution.json"), JSON.stringify(execution, null, 2) + "\n");
  }
});

function scenario(name, run, contextOptions = {}, timeout = 30000) {
  test(name, { timeout }, async () => {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 960 },
      reducedMotion: "no-preference",
      ...contextOptions
    });
    const page = await context.newPage();
    const errors = [];
    const externalRequests = [];
    page.on("pageerror", error => errors.push(error.message));
    page.on("requestfailed", request => {
      if (["document", "script", "stylesheet"].includes(request.resourceType())) {
        errors.push(`Required resource failed: ${request.url()} (${request.failure()?.errorText})`);
      }
    });
    page.on("request", request => {
      if (/^(https?|wss?):/.test(request.url())) externalRequests.push(request.url());
    });
    page.on("websocket", socket => externalRequests.push(socket.url()));
    const record = { name, status: "running" };
    execution.checks.push(record);
    try {
      await page.goto(previewUrl);
      assert.deepEqual(errors, [], "initialization must not throw, including SVG class updates");
      await run(page, context);
      assert.deepEqual(errors, [], "controls must not emit uncaught errors");
      assert.deepEqual(externalRequests, [], "the preview must not request external resources");
      record.status = "passed";
    } catch (error) {
      record.status = "failed";
      record.error = error.message;
      throw error;
    } finally {
      record.pageErrors = errors;
      record.externalRequests = externalRequests;
      if (artifactDirectory) {
        const filename = name.replace(/[^a-z0-9]+/gi, "-").toLowerCase() + ".png";
        try {
          await page.screenshot({ path: path.join(artifactDirectory, filename), fullPage: true });
          record.screenshot = filename;
        } catch (error) { record.screenshotError = error.message; }
      }
      await context.close();
    }
  });
}

async function expectPlaying(page, playing) {
  await page.waitForFunction(expected => {
    return document.querySelector("#previewCanvas").dataset.playing === String(expected);
  }, playing);
  const running = await page.locator("#actor").evaluate(element => {
    return element.getAnimations({ subtree: true }).filter(animation => animation.playState === "running").length;
  });
  if (playing) assert.ok(running > 0, "a playing indicator must correspond to a real animation");
  else assert.equal(running, 0, "a stopped indicator must not leave the character animating");
}

// Synthetic fixtures exist only in memory. They contain no supplied artwork or vendor payload.
async function makeImage(page, type, width = 120, height = 160) {
  const base64 = await page.evaluate(({ type, width, height }) => {
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext("2d");
    const colors = ["#f43f5e", "#f97316", "#eab308", "#22c55e", "#14b8a6", "#3b82f6", "#8b5cf6", "#d946ef"];
    colors.forEach((color, index) => {
      context.fillStyle = color;
      context.fillRect((index % 4) * width / 4, Math.floor(index / 4) * height / 2, width / 4, height / 2);
    });
    const dataUrl = canvas.toDataURL(type);
    if (!dataUrl.startsWith(`data:${type};base64,`)) throw new Error(`Browser cannot encode ${type}`);
    return dataUrl.split(",")[1];
  }, { type, width, height });
  return Buffer.from(base64, "base64");
}

async function importImage(page, { name = "synthetic.png", type = "image/png", width = 120, height = 160 } = {}) {
  const buffer = await makeImage(page, type, width, height);
  await page.locator("#artworkFile").setInputFiles({ name, mimeType: type, buffer });
  await page.waitForFunction(({ name, width, height }) => {
    const image = document.querySelector("#artworkImage");
    const loadingFinished = document.querySelector("#assetPlaceholder").hidden;
    const committedThisFile = document.querySelector("#assetNotice").textContent.startsWith(name + " · ");
    return loadingFinished && committedThisFile && image.complete && image.naturalWidth === width && image.naturalHeight === height;
  }, { name, width, height });
}

scenario("blank stage never displays invented character art; imported sheet drives expression selection", async page => {
  await expectPlaying(page, false);
  assert.equal(await page.locator("#actor").isVisible(), false);
  assert.equal(await page.locator("#emptyPlaceholder").isVisible(), true);
  assert.equal(await page.locator("#expressionLabel").textContent(), "未载入素材");
  assert.equal(await page.locator("#expressions button:enabled").count(), 0);
  assert.equal(await page.locator("#motions button:enabled").count(), 0);
  assert.equal(await page.locator("#outfitGroup").isVisible(), false);
  await importImage(page, { width: 480, height: 320 });
  await page.locator("#layoutSelect").selectOption("sheet-4x2");
  assert.equal(await page.locator("#emptyPlaceholder").isVisible(), false);
  assert.equal(await page.locator("#artworkViewport").isVisible(), true);
  assert.equal(await page.locator("#expressions button:enabled").count(), 8);
  const expected = ["smile", "calm", "surprise", "shy", "pout", "laugh", "serious", "sad"];
  for (let index = 0; index < expected.length; index++) {
    const button = page.locator(`[data-expression="${expected[index]}"]`);
    await button.click();
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator("#artworkViewport").getAttribute("data-frame-index"), String(index));
  }
  assert.equal(await page.locator('#expressions [aria-pressed="true"]').count(), 1);
  await expectPlaying(page, false);
});

scenario("CSS scales foot anchor safe area and backgrounds stay consistent", async page => {
  for (const scale of [1, 2]) {
    await page.locator(`[data-scale="${scale}"]`).click();
    const geometry = await page.evaluate(() => {
      const canvas = document.querySelector("#previewCanvas").getBoundingClientRect();
      const guides = document.querySelector("#safetyGuides").getBoundingClientRect();
      const foot = document.querySelector("#footAnchor").getBoundingClientRect();
      const safe = document.querySelector("#safeAreaBox").getBoundingClientRect();
      return {
        width: canvas.width, height: canvas.height,
        footX: (foot.x + foot.width / 2 - guides.x) / guides.width,
        footY: (foot.y + foot.height / 2 - guides.y) / guides.height,
        safeWidth: safe.width / guides.width,
        safeHeight: safe.height / guides.height
      };
    });
    assert.equal(geometry.width, 186 * scale);
    assert.equal(geometry.height, 248 * scale);
    assert.ok(Math.abs(geometry.footX - 0.5) < 0.002);
    assert.ok(Math.abs(geometry.footY - 0.92) < 0.002);
    assert.ok(Math.abs(geometry.safeWidth - 0.92) < 0.005);
    assert.ok(Math.abs(geometry.safeHeight - 0.92) < 0.005);
  }
  await page.locator("#safeArea").uncheck();
  assert.equal(await page.locator("#safetyGuides").isVisible(), false);
  await page.locator("#safeArea").check();
  assert.equal(await page.locator("#safetyGuides").isVisible(), true);
  const backgrounds = new Set();
  for (const background of ["light", "dark", "gray", "checker"]) {
    const button = page.locator(`button[data-background="${background}"]`);
    await button.click();
    assert.equal(await button.getAttribute("aria-pressed"), "true");
    backgrounds.add(await page.locator("#previewCanvas").evaluate(element => {
      const style = getComputedStyle(element);
      return `${style.backgroundColor}|${style.backgroundImage}`;
    }));
  }
  assert.equal(backgrounds.size, 4, "each background selector must visibly change the stage");
});

scenario("manual stop persists across controls and a single motion finishes", async page => {
  await importImage(page, { width: 480, height: 320 });
  await page.locator("#layoutSelect").selectOption("sheet-4x2");
  await page.locator("#loopMotion").check();
  await page.locator('button[data-motion="walk"]').click();
  await page.locator("#playMotion").click();
  await expectPlaying(page, true);
  await page.locator("#stopMotion").click();
  await expectPlaying(page, false);
  await page.locator('button[data-motion="read"]').click();
  await page.locator('[data-expression="laugh"]').click();
  await page.locator('button[data-background="dark"]').click();
  await page.locator('[data-scale="2"]').click();
  await expectPlaying(page, false);
  await page.locator("#loopMotion").uncheck();
  await page.locator("#playMotion").click();
  await expectPlaying(page, true);
  await page.waitForFunction(() => document.querySelector("#previewCanvas").dataset.playing === "false", null, { timeout: 8000 });
  await expectPlaying(page, false);
});

scenario("system reduced motion and visibility preserve an explicit stop", async page => {
  await importImage(page);
  await page.locator("#loopMotion").check();
  await page.locator("#playMotion").click();
  await expectPlaying(page, true);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await expectPlaying(page, false);
  assert.equal(await page.locator("#previewCanvas").getAttribute("data-playback-reason"), "system-reduced");
  await page.locator("#stopMotion").click();
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await expectPlaying(page, false);

  // This is a visibilitychange integration check, not an OS tab/background lifecycle measurement.
  await page.evaluate(() => {
    let hidden = false;
    Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
    window.setTestVisibility = value => {
      hidden = value;
      document.dispatchEvent(new Event("visibilitychange"));
    };
  });
  await page.locator("#playMotion").click();
  await expectPlaying(page, true);
  await page.evaluate(() => window.setTestVisibility(true));
  await expectPlaying(page, false);
  assert.equal(await page.locator("#previewCanvas").getAttribute("data-playback-reason"), "hidden");
  await page.evaluate(() => window.setTestVisibility(false));
  await expectPlaying(page, true);
  await page.evaluate(() => window.setTestVisibility(true));
  await page.locator("#stopMotion").click();
  await page.evaluate(() => window.setTestVisibility(false));
  await expectPlaying(page, false);
  await page.locator("#reduceMotion").check();
  await expectPlaying(page, false);
  await page.locator("#reduceMotion").uncheck();
  await expectPlaying(page, false);
  execution.visibilityCoverage = "Synthetic visibilitychange with document.hidden; OS lifecycle not measured.";
});

scenario("PNG JPEG and WebP decode locally and single artwork keeps its aspect", async page => {
  for (const [name, type] of [["portrait.png", "image/png"], ["portrait.jpg", "image/jpeg"], ["portrait.webp", "image/webp"]]) {
    await importImage(page, { name, type, width: 120, height: 160 });
    assert.equal(await page.locator("#layoutSelect").inputValue(), "single");
    assert.equal(await page.locator("#artworkSelect").inputValue(), "local-import");
    assert.equal(await page.locator("#avatar").isVisible(), false);
    assert.equal(await page.locator("#artworkViewport").isVisible(), true);
    assert.equal(await page.locator("#expressions button:enabled").count(), 0);
    assert.equal(await page.locator("#outfits button:enabled").count(), 0);
    const image = await page.locator("#artworkImage").boundingBox();
    assert.ok(Math.abs(image.width / image.height - 0.75) < 0.002);
  }
  await importImage(page, { width: 200, height: 200 });
  const square = await page.locator("#artworkImage").boundingBox();
  assert.ok(Math.abs(square.width - square.height) < 0.1, "a square import must remain square");
  await expectPlaying(page, false);
});

scenario("4 by 2 sheets crop every expression and invalid imports preserve the previous image", async page => {
  await importImage(page, { width: 480, height: 320 });
  await page.locator("#layoutSelect").selectOption("sheet-4x2");
  const positions = [];
  for (const expression of ["smile", "calm", "surprise", "shy", "pout", "laugh", "serious", "sad"]) {
    await page.locator(`[data-expression="${expression}"]`).click();
    positions.push(await page.evaluate(() => {
      const image = document.querySelector("#artworkImage").getBoundingClientRect();
      const clip = document.querySelector("#artworkViewport").getBoundingClientRect();
      return { x: (clip.x - image.x) / clip.width, y: (clip.y - image.y) / clip.height, width: image.width / clip.width, height: image.height / clip.height };
    }));
  }
  positions.forEach((position, index) => {
    assert.ok(Math.abs(position.x - index % 4) < 0.01, `expression ${index} column`);
    assert.ok(Math.abs(position.y - Math.floor(index / 4)) < 0.01, `expression ${index} row`);
    assert.ok(Math.abs(position.width - 4) < 0.01);
    assert.ok(Math.abs(position.height - 2) < 0.01);
  });
  const previousSource = await page.locator("#artworkImage").getAttribute("src");
  await page.locator("#artworkFile").setInputFiles({ name: "broken.png", mimeType: "image/png", buffer: Buffer.from("not a PNG") });
  await page.waitForFunction(() => document.querySelector("#importError").textContent.includes("失败"));
  assert.equal(await page.locator("#artworkImage").getAttribute("src"), previousSource);
  assert.equal(await page.locator("#artworkViewport").isVisible(), true);
  await page.locator("#layoutSelect").selectOption("single");
  await importImage(page, { width: 121, height: 161 });
  await page.locator("#layoutSelect").selectOption("sheet-4x2");
  assert.equal(await page.locator("#layoutSelect").inputValue(), "single", "indivisible sheets must be rejected without leaving a broken layout");
});

async function holdNextImageLoad(page) {
  await page.evaluate(() => {
    const NativeImage = window.Image;
    window.releaseTestImageLoad = null;
    window.Image = function (...args) {
      window.Image = NativeImage;
      const image = new NativeImage(...args);
      let handler;
      Object.defineProperty(image, "onload", {
        configurable: true,
        get: () => handler,
        set: value => { handler = value; }
      });
      image.addEventListener("load", event => {
        window.releaseTestImageLoad = () => { if (handler) handler.call(image, event); };
      }, { once: true });
      return image;
    };
  });
}

scenario("late image loads cannot overwrite a newer selection or a cleared preview", async page => {
  const first = await makeImage(page, "image/png", 120, 160);
  await holdNextImageLoad(page);
  await page.locator("#artworkFile").setInputFiles({ name: "first.png", mimeType: "image/png", buffer: first });
  await page.waitForFunction(() => typeof window.releaseTestImageLoad === "function");
  await importImage(page, { name: "second.png", width: 150, height: 200 });
  await page.evaluate(() => window.releaseTestImageLoad());
  assert.equal(await page.locator("#artworkImage").evaluate(image => image.naturalWidth), 150);
  assert.equal(await page.locator("#artworkSelect").inputValue(), "local-import");

  await holdNextImageLoad(page);
  await page.locator("#artworkFile").setInputFiles({ name: "late.png", mimeType: "image/png", buffer: first });
  await page.waitForFunction(() => typeof window.releaseTestImageLoad === "function");
  await page.locator("#artworkSelect").selectOption("geometry");
  await page.evaluate(() => window.releaseTestImageLoad());
  assert.equal(await page.locator("#artworkSelect").inputValue(), "geometry");
  assert.equal(await page.locator("#actor").isVisible(), false);
  assert.equal(await page.locator("#emptyPlaceholder").isVisible(), true);
  assert.equal(await page.locator("#artworkViewport").isVisible(), false);
  await page.locator("#clearImport").click();
  assert.equal(await page.locator('#artworkSelect option[value="local-import"]').count(), 0);
  assert.equal(await page.locator("#clearImport").isVisible(), false);
});

scenario("narrow layouts keep full CSS scale locally scrollable and export a review record", async page => {
  await page.locator('[data-scale="2"]').press("Enter");
  assert.equal(await page.locator('[data-scale="2"]').getAttribute("aria-pressed"), "true");
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), "page must not overflow at 320 CSS px");
  const canvas = await page.locator("#previewCanvas").boundingBox();
  assert.equal(canvas.width, 372);
  assert.equal(canvas.height, 496);
  const downloadPromise = page.waitForEvent("download");
  await page.locator("#exportReview").click();
  const download = await downloadPromise;
  const record = JSON.parse(await fs.readFile(await download.path(), "utf8"));
  assert.equal(record.schemaVersion, 1);
  assert.equal(record.previewVersion, "0.2");
  assert.equal(record.canvas.scale, 2);
  assert.deepEqual(record.canvas.cssSize, { width: 372, height: 496 });
  assert.equal(record.canvas.unit, "CSS px");
  assert.equal(record.canvas.macOSWindowAcceptance, false);
  assert.equal(record.playback.playing, false);
  assert.equal(record.motion.kind, "not-applicable");
  assert.equal(record.source.kind, "geometry");
  assert.equal(record.expression, null);
  assert.equal(record.outfit, null);
  assert.deepEqual(record.guides.footAnchor, { x: 0.5, y: 0.92 });
  if (artifactDirectory) await download.saveAs(path.join(artifactDirectory, "narrow-review.json"));
}, { viewport: { width: 320, height: 812 } });

scenario("batch capture binds eight UI exports and screenshots to one input and refuses unsafe output", async page => {
  const temporary = await fs.mkdtemp(path.join(os.tmpdir(), "avatar-review-capture-"));
  const source = path.join(temporary, "synthetic-candidate.png");
  const output = path.join(temporary, "review");
  const capture = path.join(__dirname, "..", "capture-review.cjs");
  const execute = promisify(execFile);
  const hash = data => createHash("sha256").update(data).digest("hex");
  try {
    const pixels = await makeImage(page, "image/png", 120, 160);
    await fs.writeFile(source, pixels);
    const result = await execute(process.execPath, [capture, "--image", source, "--output-dir", output, "--with-guides"], { timeout: 25000 });
    assert.equal(JSON.parse(result.stdout).scenes, 8);
    const manifestBytes = await fs.readFile(path.join(output, "manifest.json"));
    const report = JSON.parse(manifestBytes);
    assert.equal(report.status, "complete");
    assert.equal(report.visual_status, "pending");
    assert.equal(report.browser_closed, true);
    assert.equal(report.input.file, "synthetic-candidate.png");
    assert.equal(report.input.layout, "single");
    assert.equal(report.input.sha256, hash(pixels));
    assert.deepEqual(report.input.natural_size_px, { width: 120, height: 160 });
    assert.equal(report.environment.actual_device_pixel_ratio, 1);
    assert.equal(report.scenes.length, 8);
    assert.equal(report.auxiliary_scenes.length, 2);
    assert.equal(new Set(report.scenes.map(row => `${row.scale}-${row.background}`)).size, 8);
    assert.equal(manifestBytes.includes(Buffer.from(temporary)), false);
    assert.equal(manifestBytes.includes(Buffer.from(path.resolve(__dirname, "../../../.."))), false);
    for (const row of [...report.scenes, ...report.auxiliary_scenes]) {
      assert.equal(row.visual_status, "pending");
      assert.equal(row.css_bounds.width, 186 * row.scale);
      assert.equal(row.css_bounds.height, 248 * row.scale);
      for (const artifact of [row.screenshot, row.ui_review]) {
        const data = await fs.readFile(path.join(output, artifact.file));
        assert.equal(artifact.sha256, hash(data));
        assert.equal(artifact.size_bytes, data.length);
      }
      const review = JSON.parse(await fs.readFile(path.join(output, row.ui_review.file)));
      assert.equal(review.source.name, "synthetic-candidate.png");
      assert.equal(review.background, row.background);
      assert.equal(review.guides.visible, row.guides);
      assert.equal(review.playback.playing, false);
      const screenshot = await fs.readFile(path.join(output, row.screenshot.file));
      const width = screenshot.readUInt32BE(16), height = screenshot.readUInt32BE(20);
      assert.equal(width, row.screenshot.width_px);
      assert.equal(height, row.screenshot.height_px);
      assert.equal(width, row.screenshot.integer_enclosure_px.width);
      assert.equal(height, row.screenshot.integer_enclosure_px.height);
      assert.equal(row.document_css_bounds.x, row.css_bounds.x + row.scroll_offset_css.x);
      assert.equal(row.document_css_bounds.y, row.css_bounds.y + row.scroll_offset_css.y);
      assert.equal(width - row.css_bounds.width, row.screenshot.rounding_delta_px.width);
      assert.equal(height - row.css_bounds.height, row.screenshot.rounding_delta_px.height);
      assert.ok([0, 1].includes(row.screenshot.rounding_delta_px.width));
      assert.ok([0, 1].includes(row.screenshot.rounding_delta_px.height));
    }
    assert.ok(report.scenes.every(row => row.guides === false));
    assert.ok(report.auxiliary_scenes.every(row => row.guides === true && row.background === "light"));
    assert.ok(report.scenes.every(row => row.id === `${row.scale}x-${row.background}`), "default single filenames stay compatible");
    await assert.rejects(execute(process.execPath, [capture, "--image", source, "--output-dir", output]), /new or empty/);
    await assert.rejects(execute(process.execPath, [capture, "--image", source, "--output-dir", path.join(__dirname, "capture-must-not-be-created")]), /outside the repository/);
    assert.equal(hash(await fs.readFile(source)), hash(pixels));
  } finally {
    try {
      const manifestBytes = await fs.readFile(path.join(output, "manifest.json"));
      const report = JSON.parse(manifestBytes);
      if (report.failure) console.error("Capture failure evidence:", JSON.stringify(report.failure));
      if (artifactDirectory) {
        await fs.writeFile(path.join(artifactDirectory, "capture-review-cli-manifest.json"), manifestBytes);
        await fs.cp(output, path.join(artifactDirectory, "capture-review-cli"), { recursive: true });
      }
    } catch (error) {
      if (error.code !== "ENOENT") throw error;
    } finally {
      await fs.rm(temporary, { recursive: true, force: true });
    }
  }
});

scenario("sheet capture preserves eight distinct source cells across all static views", async page => {
  const temporary = await fs.mkdtemp(path.join(os.tmpdir(), "avatar-review-sheet-"));
  const source = path.join(temporary, "synthetic-eight-cells.png");
  const output = path.join(temporary, "review");
  const rejectedOutput = path.join(temporary, "rejected-sheet");
  const capture = path.join(__dirname, "..", "capture-review.cjs");
  const execute = promisify(execFile);
  const hash = data => createHash("sha256").update(data).digest("hex");
  // Independent expected order and pixels: do not derive assertions from the tool's frame helper.
  const expressions = ["smile", "calm", "surprise", "shy", "pout", "laugh", "serious", "sad"];
  const colors = [[244, 63, 94, 255], [249, 115, 22, 255], [234, 179, 8, 255], [34, 197, 94, 255],
    [20, 184, 166, 255], [59, 130, 246, 255], [139, 92, 246, 255], [217, 70, 239, 255]];
  try {
    const pixels = await makeImage(page, "image/png", 480, 320);
    await fs.writeFile(source, pixels);
    const result = await execute(process.execPath, [capture, "--image", source, "--output-dir", output,
      "--layout", "sheet-4x2", "--with-guides"], { timeout: 90000 });
    assert.equal(JSON.parse(result.stdout).scenes, 64);
    const manifestBytes = await fs.readFile(path.join(output, "manifest.json"));
    const report = JSON.parse(manifestBytes);
    assert.equal(report.status, "complete");
    assert.equal(report.visual_status, "pending");
    assert.equal(report.browser_closed, true);
    assert.equal(report.input.sha256, hash(pixels));
    assert.equal(report.input.layout, "sheet-4x2");
    assert.deepEqual(report.input.natural_size_px, { width: 480, height: 320 });
    assert.deepEqual(report.input.cell_size_px, { width: 120, height: 160 });
    assert.deepEqual(report.input.expression_order, expressions);
    assert.equal(report.environment.actual_device_pixel_ratio, 1);
    assert.equal(manifestBytes.includes(Buffer.from(temporary)), false);
    assert.equal(report.scenes.length, 64);
    assert.equal(report.auxiliary_scenes.length, 16);
    const expectedIds = expressions.flatMap(expression => [1, 2].flatMap(scale =>
      ["light", "dark", "gray", "checker"].map(background => `${expression}-${scale}x-${background}`)));
    assert.deepEqual(report.scenes.map(row => row.id), expectedIds);
    assert.deepEqual(report.auxiliary_scenes.map(row => row.id), expressions.flatMap(expression =>
      [1, 2].map(scale => `${expression}-${scale}x-light-guides`)));
    for (const row of [...report.scenes, ...report.auxiliary_scenes]) {
      const index = expressions.indexOf(row.expression);
      assert.ok(index >= 0);
      const frame = { x: (index % 4) * 120, y: Math.floor(index / 4) * 160, width: 120, height: 160 };
      assert.equal(row.expression_index, index);
      assert.deepEqual(row.source_frame, frame);
      assert.equal(row.visual_status, "pending");
      assert.equal(row.css_bounds.width, 186 * row.scale);
      assert.equal(row.css_bounds.height, 248 * row.scale);
      const screenshot = await fs.readFile(path.join(output, row.screenshot.file));
      const reviewBytes = await fs.readFile(path.join(output, row.ui_review.file));
      for (const [artifact, data] of [[row.screenshot, screenshot], [row.ui_review, reviewBytes]]) {
        assert.equal(artifact.sha256, hash(data));
        assert.equal(artifact.size_bytes, data.length);
      }
      const review = JSON.parse(reviewBytes);
      assert.equal(review.source.layout, "sheet-4x2");
      assert.equal(review.source.name, "synthetic-eight-cells.png");
      assert.deepEqual(review.source.naturalSize, { width: 480, height: 320 });
      assert.deepEqual(review.source.frame, frame);
      assert.deepEqual(review.source.expressionOrder, expressions);
      assert.equal(review.expression, row.expression);
      assert.equal(review.background, row.background);
      assert.equal(review.guides.visible, row.guides);
      assert.equal(review.playback.playing, false);
      assert.equal(screenshot.readUInt32BE(16), row.screenshot.width_px);
      assert.equal(screenshot.readUInt32BE(20), row.screenshot.height_px);
      assert.equal(row.screenshot.width_px, row.screenshot.integer_enclosure_px.width);
      assert.equal(row.screenshot.height_px, row.screenshot.integer_enclosure_px.height);
      const centerPixel = await page.evaluate(async base64 => {
        const image = new Image();
        image.src = "data:image/png;base64," + base64;
        await image.decode();
        const canvas = document.createElement("canvas");
        canvas.width = image.naturalWidth;
        canvas.height = image.naturalHeight;
        const context = canvas.getContext("2d");
        context.drawImage(image, 0, 0);
        return [...context.getImageData(Math.floor(canvas.width / 2), Math.floor(canvas.height / 2), 1, 1).data];
      }, screenshot.toString("base64"));
      assert.deepEqual(centerPixel, colors[index], `${row.id} must display its actual source cell`);
    }
    assert.ok(report.scenes.every(row => row.guides === false));
    assert.ok(report.auxiliary_scenes.every(row => row.guides && row.background === "light"));
    assert.equal(hash(await fs.readFile(source)), hash(pixels));

    const invalid = path.join(temporary, "indivisible-sheet.png");
    await fs.writeFile(invalid, await makeImage(page, "image/png", 481, 321));
    await assert.rejects(execute(process.execPath, [capture, "--image", invalid, "--output-dir", rejectedOutput,
      "--layout", "sheet-4x2"], { timeout: 15000 }), /Sheet width must be divisible by 4 and height by 2/);
    const rejected = JSON.parse(await fs.readFile(path.join(rejectedOutput, "manifest.json")));
    assert.equal(rejected.status, "failed");
    assert.equal(rejected.failure.phase, "layout-select");
    assert.equal(rejected.browser_closed, true);
    assert.equal(rejected.scenes.length, 0, "invalid sheet must not silently fall back to single");
    assert.deepEqual(rejected.failure.details.natural_size_px, { width: 481, height: 321 });
  } finally {
    try {
      for (const [directory, name] of [[output, "capture-review-sheet-cli"], [rejectedOutput, "capture-review-sheet-invalid"]]) {
        let manifestBytes;
        try { manifestBytes = await fs.readFile(path.join(directory, "manifest.json")); }
        catch (error) { if (error.code === "ENOENT") continue; throw error; }
        const report = JSON.parse(manifestBytes);
        if (report.failure) console.error("Sheet capture evidence:", JSON.stringify(report.failure));
        if (artifactDirectory) await fs.cp(directory, path.join(artifactDirectory, name), { recursive: true });
      }
    } finally {
      await fs.rm(temporary, { recursive: true, force: true });
    }
  }
}, {}, 120000);
