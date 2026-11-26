#!/usr/bin/env node
"use strict";

// Capture the existing UI. These records are preparation for visual review,
// not a production asset manifest or an automatic artwork acceptance result.
const fs = require("node:fs/promises");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { pathToFileURL } = require("node:url");
const { EXPRESSION_IDS } = require("./preview-core.js");

const SOURCE_FILES = ["capture-review.cjs", "index.html", "app.js", "preview-core.js", "styles.css", "artwork.js"];
const BACKGROUNDS = ["light", "dark", "gray", "checker"];
const HELP = `Usage: node spikes/avatar/art-preview/capture-review.cjs
  --image /private/path/candidate.png --output-dir /private/path/new-review
  [--layout single|sheet-4x2] [--source-commit FULL_COMMIT_SHA] [--with-guides]

The PNG and output directory must be outside the repository. The output parent
must exist; the output directory must be new or empty. The default single layout
produces eight static UI captures at 186x248 / 372x496 CSS px with four backgrounds,
DPR 1. sheet-4x2 captures all eight expressions in row-major order (64 captures).
--with-guides adds two auxiliary light-background captures per expression.
`;

function fail(message, details = null) {
  const error = new Error(message);
  // Only our controlled messages and numeric observations may enter evidence.
  error.captureReason = message;
  error.captureDetails = details;
  throw error;
}
function digest(data) { return createHash("sha256").update(data).digest("hex"); }
function inside(root, candidate) {
  const relative = path.relative(root, candidate);
  return relative === "" || (!path.isAbsolute(relative) && relative !== ".." && !relative.startsWith(".." + path.sep));
}
function git(args) {
  try { return execFileSync("git", args, { cwd: __dirname, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"] }).trim(); }
  catch { return null; }
}
function options(argv) {
  const result = {};
  for (let i = 0; i < argv.length; i++) {
    const key = argv[i];
    if (key === "--help" || key === "-h") return { help: true };
    if (key === "--with-guides") { result.guides = true; continue; }
    if (!["--image", "--output-dir", "--source-commit", "--layout"].includes(key)) fail("Unknown argument; use --help.");
    if (result[key] !== undefined || !argv[i + 1] || argv[i + 1].startsWith("--")) fail("Missing or duplicate argument; use --help.");
    result[key] = argv[++i];
  }
  if (!result["--image"] || !result["--output-dir"]) fail("Both --image and --output-dir are required.");
  result["--layout"] ??= "single";
  if (!["single", "sheet-4x2"].includes(result["--layout"])) fail("--layout must be single or sheet-4x2.");
  if (result["--source-commit"] && !/^(?:[a-f0-9]{40}|[a-f0-9]{64})$/i.test(result["--source-commit"])) fail("--source-commit must be a full hexadecimal commit SHA.");
  return result;
}
async function fileEvidence(file, data) {
  return { file, sha256: digest(data), size_bytes: data.length };
}
async function sourceEvidence() {
  return Promise.all(SOURCE_FILES.map(async name => fileEvidence(name, await fs.readFile(path.join(__dirname, name)))));
}

async function prepare(opts) {
  const repository = await fs.realpath(path.resolve(__dirname, "../../.."));
  let image;
  try { image = await fs.realpath(path.resolve(opts["--image"])); }
  catch { fail("Input image is not readable."); }
  if (inside(repository, image)) fail("Input image must be outside the repository.");
  const stat = await fs.stat(image);
  if (!stat.isFile() || !/\.png$/i.test(image)) fail("Input must be a local PNG file.");
  if (stat.size === 0 || stat.size > 20 * 1024 * 1024) fail("Input PNG must be nonempty and no larger than 20 MiB.");
  const data = await fs.readFile(image);
  if (!data.subarray(0, 8).equals(Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]))) fail("Input does not have a PNG signature.");

  const requestedOutput = path.resolve(opts["--output-dir"]);
  let parent;
  try { parent = await fs.realpath(path.dirname(requestedOutput)); }
  catch { fail("Output parent directory must already exist."); }
  const output = path.join(parent, path.basename(requestedOutput));
  if (inside(repository, output)) fail("Output directory must be outside the repository.");
  let outputStat;
  try { outputStat = await fs.lstat(output); }
  catch (error) { if (error.code !== "ENOENT") fail("Output directory is not accessible."); }
  if (outputStat && (outputStat.isSymbolicLink() || !outputStat.isDirectory())) fail("Output must be a directory, not a symlink or file.");
  if (outputStat && (await fs.readdir(output)).length) fail("Output directory must be new or empty; existing evidence is never overwritten.");

  const head = git(["rev-parse", "HEAD"]);
  const declared = opts["--source-commit"]?.toLowerCase();
  if (head && declared && head !== declared) fail("Declared source commit does not match this checkout HEAD.");
  if (!head && !declared) fail("Cannot determine source commit; provide --source-commit for an exported checkout.");
  const sources = await sourceEvidence();
  const dirty = git(["status", "--porcelain", "--untracked-files=normal", "--", ...SOURCE_FILES]);
  if (!outputStat) await fs.mkdir(output, { mode: 0o700 });
  return { repository, image, output, data, head: head || declared, dirty: dirty === null ? null : dirty.length > 0, sources };
}

async function run(opts) {
  const input = await prepare(opts);
  const layout = opts["--layout"];
  const manifest = {
    schema_version: 1, record_type: "art_preview_capture", runtime_manifest: false,
    status: "running", visual_status: "pending", capture_scope: "browser_static_review", browser_launched: false,
    started_at: new Date().toISOString(), source_commit: input.head,
    tool_source_dirty: input.dirty, tool_source_files: input.sources,
    entrypoint: "spikes/avatar/art-preview/index.html", page_protocol: "file:",
    input: { ...await fileEvidence(path.basename(input.image), input.data), layout },
    environment: { node: process.version, platform: process.platform, headless: true,
      requested_device_scale_factor: 1, viewport_css: { width: 1280, height: 1100 } },
    scenes: [], auxiliary_scenes: [],
    scope_note: "UI settings and stage screenshots only; visual review is pending. No native, physical-display, iPhone, animation, or production acceptance.",
  };
  let browser;
  let phase = "browser-launch";
  let interrupted = false;
  const interrupt = () => { interrupted = true; if (browser) void browser.close().catch(() => {}); };
  process.once("SIGINT", interrupt);
  process.once("SIGTERM", interrupt);
  let failure;
  try {
    const { chromium } = require("playwright");
    manifest.environment.playwright = require("playwright/package.json").version;
    browser = await chromium.launch({ headless: true,
      ...(process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE ? { executablePath: process.env.AVATAR_PREVIEW_BROWSER_EXECUTABLE } : {}) });
    manifest.browser_launched = true;
    if (interrupted) fail("Capture interrupted.");
    manifest.environment.chromium = browser.version();
    const context = await browser.newContext({ viewport: manifest.environment.viewport_css,
      deviceScaleFactor: 1, reducedMotion: "no-preference", acceptDownloads: true });
    let externalRequests = 0;
    await context.route(/^(https?|wss?):/, route => { externalRequests++; return route.abort(); });
    const page = await context.newPage();
    page.setDefaultTimeout(15000);
    let pageErrors = 0;
    page.on("pageerror", () => pageErrors++);
    phase = "image-import";
    await page.goto(pathToFileURL(path.join(__dirname, "index.html")).href);
    await page.locator("#artworkFile").setInputFiles({ name: path.basename(input.image), mimeType: "image/png", buffer: input.data });
    await page.waitForFunction(name => {
      const image = document.querySelector("#artworkImage");
      return document.querySelector("#assetPlaceholder").hidden &&
        document.querySelector("#assetNotice").textContent.startsWith(name + " · ") &&
        image.complete && image.naturalWidth > 0;
    }, path.basename(input.image));
    const dimensions = await page.locator("#artworkImage").evaluate(image => ({ width: image.naturalWidth, height: image.naturalHeight }));
    manifest.input.natural_size_px = dimensions;
    phase = "layout-select";
    if (layout === "sheet-4x2") {
      if (dimensions.width % 4 || dimensions.height % 2) fail("Sheet width must be divisible by 4 and height by 2.", {
        natural_size_px: dimensions, columns: 4, rows: 2,
      });
      manifest.input.expression_order = [...EXPRESSION_IDS];
      manifest.input.cell_size_px = { width: dimensions.width / 4, height: dimensions.height / 2 };
    }
    await page.locator("#layoutSelect").selectOption(layout);
    if (await page.locator("#layoutSelect").inputValue() !== layout) fail("Preview did not accept the requested layout.");
    if (await page.locator("#stopMotion").isEnabled()) await page.locator("#stopMotion").click();
    const display = await page.evaluate(() => ({ actual_device_pixel_ratio: devicePixelRatio, visual_viewport_scale: visualViewport?.scale ?? 1 }));
    Object.assign(manifest.environment, display);
    if (display.actual_device_pixel_ratio !== 1 || display.visual_viewport_scale !== 1) fail("Unexpected browser scale.");

    async function save(file, data) {
      await fs.writeFile(path.join(input.output, file), data, { flag: "wx" });
      return fileEvidence(file, data);
    }
    async function capture(scale, background, guides, auxiliary, expression) {
      if (interrupted) fail("Capture interrupted.");
      const id = `${expression ? expression + "-" : ""}${scale}x-${background}${guides ? "-guides" : ""}`;
      phase = id;
      if (expression) await page.locator(`#expressions button[data-expression="${expression}"]`).click();
      await page.locator(`button[data-scale="${scale}"]`).click();
      await page.locator(`#backgrounds button[data-background="${background}"]`).click();
      await page.locator("#safeArea").setChecked(guides);
      const stage = page.locator("#previewCanvas");
      await stage.scrollIntoViewIfNeeded();
      const measurement = await stage.evaluate(element => {
        const box = element.getBoundingClientRect();
        return { css_bounds: { x: box.x, y: box.y, width: box.width, height: box.height },
          playing: element.dataset.playing, active_animations: document.querySelector("#actor")
            .getAnimations({ subtree: true }).filter(a => a.playState === "running").length };
      });
      if (measurement.css_bounds.width !== 186 * scale || measurement.css_bounds.height !== 248 * scale ||
          measurement.playing !== "false" || measurement.active_animations !== 0) fail("Stage geometry or static playback check failed.", measurement);
      phase = `${id}:ui-export`;
      const [download] = await Promise.all([
        page.waitForEvent("download"),
        page.locator("#exportReview").click(),
      ]);
      if (await download.failure()) fail("UI review export failed.");
      const chunks = [];
      const stream = await download.createReadStream();
      if (!stream) fail("UI review export is unreadable.");
      for await (const chunk of stream) chunks.push(chunk);
      const reviewBytes = Buffer.concat(chunks);
      const review = JSON.parse(reviewBytes.toString("utf8"));
      const expressionIndex = expression === null ? 0 : EXPRESSION_IDS.indexOf(expression);
      const expectedFrame = expression === null
        ? { x: 0, y: 0, width: dimensions.width, height: dimensions.height }
        : { x: (expressionIndex % 4) * dimensions.width / 4, y: Math.floor(expressionIndex / 4) * dimensions.height / 2,
          width: dimensions.width / 4, height: dimensions.height / 2 };
      if (review.source.name !== manifest.input.file || review.source.layout !== layout || review.source.fit !== "contain" ||
          review.source.naturalSize.width !== dimensions.width || review.source.naturalSize.height !== dimensions.height ||
          review.expression !== expression ||
          JSON.stringify(review.source.expressionOrder) !== JSON.stringify(expression === null ? null : EXPRESSION_IDS) ||
          Object.entries(expectedFrame).some(([key, value]) => review.source.frame?.[key] !== value) ||
          review.canvas.cssSize.width !== 186 * scale || review.canvas.cssSize.height !== 248 * scale ||
          review.background !== background || review.guides.visible !== guides || review.playback.playing !== false) fail("UI export does not match captured settings.");
      await stage.scrollIntoViewIfNeeded();
      const captureBounds = await stage.boundingBox();
      if (!captureBounds || captureBounds.width !== 186 * scale || captureBounds.height !== 248 * scale) fail("Capture stage is not visible at the expected size.", { css_bounds: captureBounds });
      const scrollOffset = await page.evaluate(() => ({ x: window.scrollX, y: window.scrollY }));
      const documentBounds = { ...captureBounds, x: captureBounds.x + scrollOffset.x, y: captureBounds.y + scrollOffset.y };
      // Match Playwright's enclosingIntRect tolerance, in document CSS pixels at DPR 1.
      const enclosureX = Math.floor(documentBounds.x + 1e-3), enclosureY = Math.floor(documentBounds.y + 1e-3);
      const integerEnclosure = { x: enclosureX, y: enclosureY,
        width: Math.ceil(documentBounds.x + documentBounds.width - 1e-3) - enclosureX,
        height: Math.ceil(documentBounds.y + documentBounds.height - 1e-3) - enclosureY };
      phase = `${id}:screenshot`;
      const imageBytes = await stage.screenshot({ type: "png", animations: "disabled", scale: "css" });
      const pngWidth = imageBytes.readUInt32BE(16), pngHeight = imageBytes.readUInt32BE(20);
      // Playwright encloses fractional element bounds in an integer pixel rect.
      // Keep the original bitmap; a 186x248 CSS stage can therefore be 187x249 px.
      const roundingDelta = { width: pngWidth - captureBounds.width, height: pngHeight - captureBounds.height };
      const screenshotEvidence = { ...await save(`${id}.png`, imageBytes), width_px: pngWidth, height_px: pngHeight,
        pixel_extent: "playwright_locator_integer_enclosure", integer_enclosure_px: integerEnclosure,
        enclosure_tolerance_css_px: 1e-3, rounding_delta_px: roundingDelta };
      const reviewEvidence = await save(`${id}.json`, reviewBytes);
      if (pngWidth !== integerEnclosure.width || pngHeight !== integerEnclosure.height ||
          ![0, 1].includes(roundingDelta.width) || ![0, 1].includes(roundingDelta.height)) fail("Screenshot size does not match the CSS stage integer enclosure.", {
        css_bounds: captureBounds, document_css_bounds: documentBounds, integer_enclosure_px: integerEnclosure,
        png_width_px: pngWidth, png_height_px: pngHeight,
        rounding_delta_px: roundingDelta,
        screenshot: screenshotEvidence, ui_review: reviewEvidence,
      });
      phase = `${id}:save`;
      const row = { id, scale, background, guides, visual_status: "pending", css_bounds: captureBounds,
        document_css_bounds: documentBounds, scroll_offset_css: scrollOffset,
        screenshot: screenshotEvidence, ui_review: reviewEvidence };
      if (expression) Object.assign(row, { expression, expression_index: expressionIndex, source_frame: review.source.frame });
      (auxiliary ? manifest.auxiliary_scenes : manifest.scenes).push(row);
    }

    const expressions = layout === "sheet-4x2" ? EXPRESSION_IDS : [null];
    for (const expression of expressions) for (const scale of [1, 2]) {
      for (const background of BACKGROUNDS) await capture(scale, background, false, false, expression);
    }
    if (opts.guides) for (const expression of expressions) {
      for (const scale of [1, 2]) await capture(scale, "light", true, true, expression);
    }
    phase = "final-check";
    if (pageErrors || externalRequests) fail("Preview emitted an error or attempted an external request.");
    if (digest(await fs.readFile(input.image)) !== manifest.input.sha256) fail("Input image changed during capture.");
    const finalSources = await sourceEvidence();
    if (JSON.stringify(finalSources) !== JSON.stringify(input.sources)) fail("Preview source changed during capture.");
    manifest.status = "complete";
    manifest.page_error_count = pageErrors;
    manifest.external_request_count = externalRequests;
  } catch (error) {
    failure = error;
    manifest.status = "failed";
    // Never persist Playwright errors or filesystem paths in shareable evidence.
    manifest.failure = { phase, error_type: error.name, interrupted,
      reason: error.captureReason || null, details: error.captureDetails || null };
  } finally {
    try { if (browser) await browser.close(); manifest.browser_closed = browser ? true : null; }
    catch { manifest.browser_closed = false; manifest.status = "failed"; failure ||= new Error("Browser cleanup failed."); }
    process.removeListener("SIGINT", interrupt);
    process.removeListener("SIGTERM", interrupt);
    manifest.finished_at = new Date().toISOString();
    await fs.writeFile(path.join(input.output, "manifest.json"), JSON.stringify(manifest, null, 2) + "\n", { flag: "wx" });
  }
  if (failure) fail(`Capture failed during ${phase}${failure.captureReason ? ": " + failure.captureReason : ""}; see manifest.json.`);
  console.log(JSON.stringify({ status: manifest.status, visual_status: manifest.visual_status,
    scenes: manifest.scenes.length, auxiliary_scenes: manifest.auxiliary_scenes.length,
    input_sha256: manifest.input.sha256, manifest: "manifest.json" }, null, 2));
}

async function main() {
  const opts = options(process.argv.slice(2));
  if (opts.help) return console.log(HELP);
  await run(opts);
}

main().catch(error => { console.error(`capture-review: ${error.message}`); process.exitCode = 1; });
