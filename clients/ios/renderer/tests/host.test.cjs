const assert = require('node:assert/strict');
const test = require('node:test');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {Coordinator} = require('../../../../spikes/avatar/web/coordinator.js');
const {optionsFor, PreviewController} = require('../host.js');

const pause = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
const synthetic = {schema: 1, source: 'synthetic', fixture_fault: 'none', fixture_delay_ms: 5};

function environment(search = '?generation=7&mode=animated') {
  const stage = {
    children: [], isConnected: true,
    append(element) {
      element.remove();
      this.children.push(element);
      element.parent = this;
      element.isConnected = true;
    },
    getBoundingClientRect: () => ({width: 384, height: 512}),
    querySelectorAll(name) { return this.children.filter(element => element.tagName === name); }
  };
  const document = Object.assign(new EventTarget(), {
    hidden: false,
    createElement(tagName) {
      let painted = false;
      const context = {
        clearRect() { painted = false; }, fillRect() { painted = true; }, fillText() {},
        getImageData: () => ({data: new Uint8ClampedArray(4000).fill(painted ? 255 : 0)})
      };
      return {
        tagName, width: 0, height: 0, parent: null, isConnected: false,
        naturalWidth: 1086, naturalHeight: 1448,
        getContext: () => context,
        decode: () => Promise.resolve(),
        removeAttribute(name) { delete this[name]; },
        remove() {
          if (this.parent) this.parent.children = this.parent.children.filter(item => item !== this);
          this.parent = null;
          this.isConnected = false;
        }
      };
    }
  });
  const callbacks = new Set();
  const window = Object.assign(new EventTarget(), {
    location: {search}, AbortController, setTimeout, clearTimeout,
    requestAnimationFrame(callback) {
      const timer = setTimeout(() => { callbacks.delete(timer); callback(Date.now()); }, 1);
      callbacks.add(timer);
      return timer;
    },
    cancelAnimationFrame(timer) { clearTimeout(timer); callbacks.delete(timer); }
  });
  const events = [];
  return {window, document, stage, Coordinator, events, callbacks, notify: event => events.push(event)};
}

test('native generation and modes are exact, bounded and unambiguous', () => {
  assert.deepEqual(optionsFor('?generation=12&mode=static', synthetic),
    {generation: 12, mode: 'static', fault: 'none', delayMS: 5});
  for (const query of [
    '?generation=0&mode=animated', '?generation=01&mode=static',
    '?generation=9007199254740992&mode=static', '?generation=1&mode=evil',
    '?generation=1&generation=2&mode=static', '?generation=1&mode=static&url=http://evil',
    '?generation=1&mode=static&delay_ms=-1', '?generation=1&mode=static&fault=anything'
  ]) assert.throws(() => optionsFor(query, synthetic), /invalid-configuration/);
  assert.throws(() => optionsFor('?generation=1&mode=static&fault=none',
    {schema: 1, source: 'model'}), /invalid-configuration/);
});

test('synthetic adapter first frame is confirmed once and carries native identity', async () => {
  const env = environment();
  const controller = new PreviewController(env);
  try {
    await controller.start(synthetic);
    assert.deepEqual(env.events, [{kind: 'firstFrame', generation: 7, mode: 'animated', content: 'synthetic'}]);
    assert.equal(env.stage.querySelectorAll('canvas').length, 1);
    assert.ok(controller.adapter.active.ink >= 50);
    const before = controller.diagnostics().frames;
    await pause(5);
    assert.ok(controller.diagnostics().frames > before);
    await controller.start(synthetic);
    assert.equal(env.events.length, 1);
  } finally { controller.dispose(); }
  assert.equal(env.stage.children.length, 0);
  assert.equal(env.callbacks.size, 0);
});

test('static mode shows a nonempty first frame without scheduling animation', async () => {
  const env = environment('?generation=8&mode=static');
  const controller = new PreviewController(env);
  try {
    await controller.start(synthetic);
    assert.equal(env.events[0].mode, 'static');
    assert.equal(controller.diagnostics().frames, 0);
    assert.equal(env.callbacks.size, 0);
    await pause(5);
    assert.equal(controller.diagnostics().frames, 0);
    assert.equal(env.stage.children.length, 1);
  } finally { controller.dispose(); }
});

test('load and empty-frame faults never emit a first-frame receipt', async () => {
  for (const fault of ['load-failed', 'empty-frame']) {
    const env = environment('?generation=9&mode=animated&fault=' + fault);
    const controller = new PreviewController(env);
    try {
      await controller.start(synthetic);
      assert.deepEqual(env.events, [{kind: 'failed', generation: 9, mode: 'animated',
        content: 'synthetic', reason: fault}]);
      assert.equal(env.stage.children.length, 0);
    } finally { controller.dispose(); }
  }
});

test('disposing an in-flight load rejects its late work and emits no receipt', async () => {
  const env = environment('?generation=10&mode=animated&fault=delayed&delay_ms=1000');
  const controller = new PreviewController(env);
  const loading = controller.start(synthetic);
  await pause(2);
  controller.dispose();
  controller.dispose();
  await loading;
  assert.equal(env.events.length, 0);
  assert.equal(env.stage.children.length, 0);
  assert.equal(env.callbacks.size, 0);
  assert.equal(controller.adapter.pending.size, 0);
});

test('old document cannot publish after a newer generation has shown', async () => {
  const oldEnv = environment('?generation=11&mode=animated&fault=delayed&delay_ms=1000');
  const currentEnv = environment('?generation=12&mode=static');
  const old = new PreviewController(oldEnv), current = new PreviewController(currentEnv);
  const pending = old.start(synthetic);
  try {
    await current.start(synthetic);
    old.dispose();
    await pending;
    assert.equal(oldEnv.events.length, 0);
    assert.equal(currentEnv.events[0].generation, 12);
    assert.equal(oldEnv.stage.children.length, 0);
  } finally { old.dispose(); current.dispose(); }
});

test('hiding or pagehide disposes resources and never resumes the old document', async () => {
  for (const event of ['visibilitychange', 'pagehide']) {
    const env = environment();
    const controller = new PreviewController(env);
    await controller.start(synthetic);
    if (event === 'visibilitychange') {
      env.document.hidden = true;
      env.document.dispatchEvent(new Event(event));
    } else env.window.dispatchEvent(new Event(event));
    assert.equal(controller.disposed, true);
    assert.equal(env.stage.children.length, 0);
    env.document.hidden = false;
    env.document.dispatchEvent(new Event('visibilitychange'));
    await controller.start(synthetic);
    assert.equal(env.events.length, 1);
    assert.equal(env.stage.children.length, 0);
    assert.equal(env.callbacks.size, 0);
  }
});

test('detached stage cannot confirm a first frame', async () => {
  const env = environment();
  env.stage.isConnected = false;
  const controller = new PreviewController(env);
  try {
    await controller.start(synthetic);
    assert.equal(env.events.length, 0);
    assert.equal(env.stage.children.length, 0);
  } finally { controller.dispose(); }
});

test('portrait uses decoded image, reports its own source, and clears it on disposal', async () => {
  const env = environment('?generation=13&mode=static');
  const controller = new PreviewController(env);
  try {
    await controller.start({schema: 1, source: 'portrait', portrait_available: true});
    assert.deepEqual(env.events, [{kind: 'firstFrame', generation: 13, mode: 'static', content: 'portrait'}]);
    assert.equal(env.stage.querySelectorAll('canvas').length, 0);
    assert.equal(env.stage.children[0].src, 'portrait');
    const image = env.stage.children[0];
    controller.dispose();
    assert.equal(image.src, undefined);
    assert.equal(image.isConnected, false);
  } finally { controller.dispose(); }
});

test('missing portrait and absent Cubism runtime degrade without synthetic substitution', async () => {
  for (const source of ['portrait', 'model']) {
    const env = environment('?generation=14&mode=static');
    const controller = new PreviewController(env);
    try {
      await controller.start({schema: 1, source, portrait_available: false, packages: {}, model_order: []});
      assert.deepEqual(env.events, [{kind: 'failed', generation: 14, mode: 'static',
        content: source, reason: 'resource-unavailable'}]);
      assert.equal(env.stage.children.length, 0);
    } finally { controller.dispose(); }
  }
});

// Exercise the actual shared PixiAdapter. Only Pixi's allocation/drawing/loader
// primitives are stubbed; Coordinator and the iOS host retain their real logic.
function pixiEnvironment(mode = 'animated') {
  const env = environment('?generation=101&mode=' + mode);
  const metrics = {allocated: 0, destroyed: 0, contextsLost: 0, modelsDestroyed: 0};
  const loads = [];
  const applications = [];
  const portrait = {hidden: false};
  env.document.querySelector = selector => selector === '#stage' ? env.stage : portrait;
  class Application {
    constructor() {
      metrics.allocated++;
      applications.push(this);
      this.view = env.document.createElement('canvas');
      this.running = false;
      this.stage = {
        children: [],
        addChild(model) { this.children.push(model); model.parent = this; }
      };
      this.ticker = {add() {}, deltaMS: 16, elapsedMS: 16};
      this.renderer = {gl: {
        drawingBufferWidth: 32, drawingBufferHeight: 32, RGBA: 6408, UNSIGNED_BYTE: 5121,
        readPixels(_x, _y, _width, _height, _format, _type, pixels) { pixels.fill(255); },
        isContextLost: () => false,
        getExtension: () => ({loseContext() { metrics.contextsLost++; }})
      }};
    }
    render() {}
    start() { this.running = true; }
    stop() { this.running = false; }
    destroy(_removeView, options) {
      metrics.destroyed++;
      this.view.remove();
      for (const model of this.stage.children) model.destroy(options);
      this.stage.children = [];
    }
  }
  const PIXI = {Application, UPDATE_PRIORITY: {LOW: -25}, live2d: {Live2DModel: {
    from() { return new Promise((resolve, reject) => loads.push({resolve, reject})); }
  }}};
  const context = vm.createContext({PIXI, document: env.document, performance,
    devicePixelRatio: 1, setTimeout, clearTimeout,
    requestAnimationFrame: env.window.requestAnimationFrame.bind(env.window)});
  vm.runInContext(fs.readFileSync(path.join(__dirname,
    '../../../../spikes/avatar/web/renderer.js'), 'utf8') + '\nglobalThis.Adapter = PixiAdapter;', context);
  env.PixiAdapter = context.Adapter;
  function model() {
    return {
      width: 100, height: 100, parent: null, destroyOptions: null,
      anchor: {set() {}}, scale: {set() {}}, position: {set() {}}, update() {},
      internalModel: {
        coreModel: {getParameterValueById: () => 0.5, setParameterValueById() {}},
        on() {}, focusController: {focus() {}},
        motionManager: {expressionManager: {resetExpression() {}}, stopAllMotions() {}}
      },
      destroy(options) { metrics.modelsDestroyed++; this.destroyOptions = options; this.parent = null; }
    };
  }
  const config = {schema: 1, source: 'model', model_order: ['hiyori'],
    packages: {hiyori: {entry: 'Hiyori.model3.json', capabilities: {motions: [], expressions: []}}}};
  return {env, config, metrics, loads, applications, model};
}

test('real PixiAdapter releases a pending application immediately and destroys a late model', async () => {
  const fixture = pixiEnvironment();
  const controller = new PreviewController(fixture.env);
  const pending = controller.start(fixture.config);
  assert.equal(fixture.metrics.allocated, 1);
  assert.equal(fixture.loads.length, 1);
  assert.equal(controller.adapter.pending.size, 1);
  controller.dispose();
  assert.equal(fixture.metrics.destroyed, 1, 'Application must be released before loader settlement');
  assert.equal(fixture.metrics.contextsLost, 1, 'WebGL context must be released before loader settlement');
  assert.equal(controller.adapter.pending.size, 0);
  assert.equal(fixture.env.stage.children.length, 0);
  assert.equal(fixture.env.events.length, 0);
  const late = fixture.model();
  fixture.loads[0].resolve(late);
  await pending;
  assert.equal(fixture.metrics.modelsDestroyed, 1);
  assert.equal(late.destroyOptions.texture, true);
  assert.equal(late.destroyOptions.baseTexture, true);
  assert.equal(fixture.env.stage.children.length, 0);
  assert.equal(fixture.env.events.length, 0);
  controller.dispose();
  assert.equal(fixture.metrics.destroyed, 1);
  assert.equal(fixture.metrics.contextsLost, 1);
});

test('real PixiAdapter cleans a rejected loader and tolerates rejection after cancellation', async () => {
  for (const cancelBeforeReject of [false, true]) {
    const fixture = pixiEnvironment();
    const controller = new PreviewController(fixture.env);
    const pending = controller.start(fixture.config);
    if (cancelBeforeReject) controller.dispose();
    fixture.loads[0].reject(Error('synthetic loader failure'));
    await pending;
    assert.equal(fixture.metrics.destroyed, 1);
    assert.equal(fixture.metrics.contextsLost, 1);
    assert.equal(controller.adapter.pending.size, 0);
    assert.equal(fixture.env.stage.children.length, 0);
    if (cancelBeforeReject) assert.deepEqual(fixture.env.events, []);
    else assert.deepEqual(fixture.env.events, [{kind: 'failed', generation: 101,
      mode: 'animated', content: 'model', reason: 'renderer-failed'}]);
    controller.dispose();
    assert.equal(fixture.metrics.destroyed, 1);
  }
});

test('real PixiAdapter normal animated and static preparation still confirms and disposes once', async () => {
  for (const mode of ['animated', 'static']) {
    const fixture = pixiEnvironment(mode);
    const controller = new PreviewController(fixture.env);
    const pending = controller.start(fixture.config);
    const loaded = fixture.model();
    fixture.loads[0].resolve(loaded);
    try {
      await pending;
      assert.deepEqual(fixture.env.events, [{kind: 'firstFrame', generation: 101, mode, content: 'model'}]);
      assert.equal(controller.adapter.pending.size, 0);
      assert.equal(fixture.metrics.destroyed, 0);
      assert.equal(fixture.metrics.modelsDestroyed, 0);
      assert.equal(fixture.applications[0].running, mode === 'animated');
      assert.equal(fixture.env.stage.children.length, 1);
    } finally { controller.dispose(); }
    assert.equal(fixture.metrics.destroyed, 1);
    assert.equal(fixture.metrics.contextsLost, 1);
    assert.equal(fixture.metrics.modelsDestroyed, 1);
    assert.equal(loaded.destroyOptions.texture, true);
    assert.equal(loaded.destroyOptions.baseTexture, true);
    assert.equal(fixture.env.stage.children.length, 0);
  }
});

test('real PixiAdapter also releases a loaded model if preparation fails before attachment', async () => {
  const fixture = pixiEnvironment();
  const controller = new PreviewController(fixture.env);
  const pending = controller.start(fixture.config);
  controller.adapter.onStage = () => { throw Error('synthetic pre-attachment failure'); };
  const loaded = fixture.model();
  fixture.loads[0].resolve(loaded);
  await pending;
  assert.equal(fixture.metrics.destroyed, 1);
  assert.equal(fixture.metrics.contextsLost, 1);
  assert.equal(fixture.metrics.modelsDestroyed, 1);
  assert.equal(fixture.env.stage.children.length, 0);
  assert.equal(fixture.env.events[0].kind, 'failed');
  controller.dispose();
  assert.equal(fixture.metrics.modelsDestroyed, 1);
});
