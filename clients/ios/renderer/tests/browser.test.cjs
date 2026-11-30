// Chromium integration only; the native handler is simulated, not WKWebView evidence.
const assert = require('node:assert/strict');
const {before, after, test} = require('node:test');
const fs = require('node:fs/promises');
const path = require('node:path');
const os = require('node:os');
const {createRequire} = require('node:module');
const {spawn} = require('node:child_process');

const root = path.resolve(__dirname, '../../../..');
const projectRequire = createRequire(path.join(root, 'spikes/avatar/art-preview/package.json'));
const wait = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const results = [];
let browser, processHandle, processEnded, temporary, connectionPath, connection, output;

async function cleanUp() {
  try {
    if (browser) { await browser.close().catch(() => {}); browser = null; }
    if (processHandle && processHandle.exitCode === null && processHandle.signalCode === null) {
      processHandle.kill('SIGTERM');
      const ended = await Promise.race([processEnded.then(() => true), wait(4000).then(() => false)]);
      if (!ended) { processHandle.kill('SIGKILL'); await processEnded; }
    }
  } finally {
    if (temporary) { await fs.rm(temporary, {recursive: true, force: true}); temporary = null; }
  }
}

before(async () => {
  const expected = projectRequire('./package.json').devDependencies.playwright;
  const installed = projectRequire('playwright/package.json').version;
  assert.equal(installed, expected, 'Use the repository-pinned Playwright version');
  const {chromium} = projectRequire('playwright');
  if (process.env.IOS_RENDERER_BROWSER_OUTPUT) {
    output = path.resolve(process.env.IOS_RENDERER_BROWSER_OUTPUT);
    const relative = path.relative(root, output);
    assert.ok(relative.startsWith('..' + path.sep) || path.isAbsolute(relative),
      'Browser evidence must be outside the repository');
    await fs.mkdir(output, {recursive: true});
  }
  try {
    browser = await chromium.launch({headless: true});
  } catch {
    // Avoid dumping launch diagnostics containing local paths. Missing browsers fail
    // the stage; acceptance must not silently skip the real browser checks.
    throw Error('Could not launch repository-pinned Chromium; prepare it on the acceptance machine.');
  }
  try {
    temporary = await fs.mkdtemp(path.join(os.tmpdir(), 'u-aetheria-ios-browser-'));
    connectionPath = path.join(temporary, 'connection.json');
    processHandle = spawn(process.env.PYTHON || 'python3', [
      path.join(root, 'clients/ios/scripts/renderer_bridge.py'),
      '--source', 'synthetic', '--connection-file', connectionPath
    ], {cwd: root, stdio: ['ignore', 'ignore', 'pipe']});
    // Keep subprocess diagnostics bounded and never echo the private connection file.
    processHandle.stderr.on('data', () => {});
    processEnded = new Promise(resolve => {
      processHandle.once('exit', resolve);
      processHandle.once('error', resolve);
    });
    const deadline = Date.now() + 8000;
    while (Date.now() < deadline) {
      try {
        connection = JSON.parse(await fs.readFile(connectionPath, 'utf8'));
        break;
      } catch {}
      if (processHandle.exitCode !== null || processHandle.signalCode !== null)
        throw Error('Synthetic bridge exited before becoming ready');
      await wait(25);
    }
    assert.ok(connection?.base_url, 'Synthetic bridge did not become ready');
    assert.equal((await fs.stat(connectionPath)).mode & 0o777, 0o600);
    assert.equal(connection.source, 'synthetic');
  } catch (error) { await cleanUp(); throw error; }
}, {timeout: 15000});

after(async () => {
  try {
    if (output) await fs.writeFile(path.join(output, 'browser-results.json'), JSON.stringify({
      scope: 'Chromium synthetic host with a simulated native message handler; not WKWebView or real artwork',
      cases: results
    }, null, 2) + '\n');
  } finally { await cleanUp(); }
});

async function pageFor(t, generation, mode, extra = '') {
  const context = await browser.newContext({viewport: {width: 384, height: 512}, deviceScaleFactor: 1});
  t.after(() => context.close());
  const page = await context.newPage();
  const requests = [];
  page.on('request', request => requests.push(request.url()));
  await page.addInitScript(() => {
    window.__nativeMessages = [];
    window.webkit = {messageHandlers: {avatarPreview: {
      postMessage(message) { window.__nativeMessages.push(JSON.parse(JSON.stringify(message))); }
    }}};
  });
  try {
    await page.goto(connection.base_url + `host.html?generation=${generation}&mode=${mode}${extra}`, {
      waitUntil: 'domcontentloaded'
    });
  } catch { throw Error('Synthetic host navigation failed'); }
  return {page, requests};
}

async function firstFrame(page) {
  await page.waitForFunction(() => window.__nativeMessages?.some(item => item.kind === 'firstFrame'));
  return page.evaluate(() => window.__nativeMessages);
}

function note(name, details = {}) { results.push({name, status: 'passed', ...details}); }

test('real canvas pixels and native-shaped first-frame message are present', {timeout: 10000}, async t => {
  const {page, requests} = await pageFor(t, 21, 'animated');
  const messages = await firstFrame(page);
  assert.deepEqual(messages, [{kind: 'firstFrame', generation: 21, mode: 'animated', content: 'synthetic'}]);
  const rendered = await page.evaluate(() => {
    const canvas = document.querySelector('canvas');
    const pixels = canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
    let ink = 0;
    for (let index = 3; index < pixels.length; index += 4) if (pixels[index] > 32) ink++;
    return {ink, width: canvas.width, height: canvas.height};
  });
  assert.ok(rendered.ink > 1000);
  assert.deepEqual([rendered.width, rendered.height], [384, 512]);
  const base = new URL(connection.base_url);
  assert.ok(requests.every(value => {
    const url = new URL(value);
    return url.protocol === 'data:' || (url.origin === base.origin && url.pathname.startsWith(base.pathname));
  }), 'A request escaped the private resource lease');
  assert.ok(requests.every(value => !new URL(value).pathname.includes('/lib/')),
    'Synthetic mode requested a vendor runtime');
  if (output) await page.screenshot({path: path.join(output, 'synthetic-animated.png')});
  note('canvas-first-frame', rendered);
});

test('animated frames advance while a static document remains frozen', {timeout: 10000}, async t => {
  const animated = await pageFor(t, 22, 'animated');
  await firstFrame(animated.page);
  const before = await animated.page.evaluate(() => window.avatarPreviewDiagnostics().frames);
  await animated.page.waitForTimeout(100);
  const advanced = await animated.page.evaluate(() => window.avatarPreviewDiagnostics().frames);
  assert.ok(advanced > before);
  const still = await pageFor(t, 23, 'static');
  await firstFrame(still.page);
  await still.page.waitForTimeout(100);
  const state = await still.page.evaluate(() => window.avatarPreviewDiagnostics());
  assert.equal(state.frames, 0);
  assert.equal(state.canvasCount, 1);
  assert.equal(state.events[0].mode, 'static');
  if (output) await still.page.screenshot({path: path.join(output, 'synthetic-static.png')});
  note('animation-and-static', {animatedFrames: advanced, staticFrames: state.frames});
});

for (const fault of ['load-failed', 'empty-frame']) {
  test(fault + ' cannot publish firstFrame', {timeout: 10000}, async t => {
    const {page} = await pageFor(t, 24, 'animated', '&fault=' + fault);
    await page.waitForFunction(() => window.__nativeMessages?.some(item => item.kind === 'failed'));
    const state = await page.evaluate(() => ({messages: window.__nativeMessages,
      canvases: document.querySelectorAll('canvas').length}));
    assert.deepEqual(state.messages, [{kind: 'failed', generation: 24, mode: 'animated',
      content: 'synthetic', reason: fault}]);
    assert.equal(state.canvases, 0);
    note(fault);
  });
}

test('dispose cancels delayed prepare before it can append or acknowledge', {timeout: 10000}, async t => {
  const {page} = await pageFor(t, 25, 'animated', '&fault=delayed&delay_ms=500');
  await page.waitForFunction(() => window.avatarPreviewDiagnostics?.().content === 'synthetic');
  await page.evaluate(() => window.avatarPreviewDispose());
  await page.waitForTimeout(550);
  const state = await page.evaluate(() => ({state: window.avatarPreviewDiagnostics(), messages: window.__nativeMessages}));
  assert.equal(state.state.disposed, true);
  assert.equal(state.state.canvasCount, 0);
  assert.equal(state.state.frames, 0);
  assert.equal(state.messages.length, 0);
  note('dispose-delayed-prepare');
});

test('dispose after a first frame removes canvas and stops further ticks and messages', {timeout: 10000}, async t => {
  const {page} = await pageFor(t, 26, 'animated');
  await firstFrame(page);
  await page.evaluate(() => window.avatarPreviewDispose());
  const before = await page.evaluate(() => window.avatarPreviewDiagnostics());
  await page.waitForTimeout(100);
  const after = await page.evaluate(() => window.avatarPreviewDiagnostics());
  assert.equal(after.canvasCount, 0);
  assert.equal(after.frames, before.frames);
  assert.equal(after.events.length, 1);
  note('dispose-active-renderer');
});

test('parallel old and new documents preserve generation and mode identity', {timeout: 10000}, async t => {
  const old = await pageFor(t, 27, 'animated', '&fault=delayed&delay_ms=500');
  await old.page.waitForFunction(() => window.avatarPreviewDiagnostics?.().content === 'synthetic');
  const current = await pageFor(t, 28, 'static');
  await firstFrame(current.page);
  await old.page.evaluate(() => window.avatarPreviewDispose());
  await old.page.waitForTimeout(550);
  assert.deepEqual(await old.page.evaluate(() => window.__nativeMessages), []);
  assert.deepEqual(await current.page.evaluate(() => window.__nativeMessages), [
    {kind: 'firstFrame', generation: 28, mode: 'static', content: 'synthetic'}
  ]);
  note('old-and-new-document-generation');
});
