// IOS-02 private Simulator host. No Core commands or authority binding are emitted.
(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else {
    root.IOSAvatarPreview = api;
    api.boot(root);
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const FAULTS = new Set(['none', 'load-failed', 'empty-frame', 'delayed']);
  const REASONS = new Set(['load-failed', 'empty-frame', 'bridge-unavailable',
    'invalid-configuration', 'resource-unavailable', 'renderer-failed']);

  function optionsFor(search, config) {
    const params = new URLSearchParams(search);
    const allowed = new Set(['generation', 'mode', 'fault', 'delay_ms']);
    for (const key of params.keys()) {
      if (!allowed.has(key) || params.getAll(key).length !== 1) throw Error('invalid-configuration');
    }
    const rawGeneration = params.get('generation');
    const generation = Number(rawGeneration);
    if (!/^[1-9][0-9]{0,15}$/.test(rawGeneration || '') ||
        !Number.isSafeInteger(generation)) throw Error('invalid-configuration');
    const mode = params.get('mode');
    if (!['animated', 'static'].includes(mode)) throw Error('invalid-configuration');
    if (config.schema !== 1 || !['synthetic', 'portrait', 'model'].includes(config.source))
      throw Error('invalid-configuration');
    if (config.source !== 'synthetic' && (params.has('fault') || params.has('delay_ms')))
      throw Error('invalid-configuration');
    const fault = params.get('fault') || config.fixture_fault || 'none';
    const delayMS = Number(params.get('delay_ms') ?? config.fixture_delay_ms ?? 250);
    if (!FAULTS.has(fault) || !Number.isInteger(delayMS) || delayMS < 0 || delayMS > 30000 ||
        (config.source !== 'synthetic' && fault !== 'none')) throw Error('invalid-configuration');
    return {generation, mode, fault, delayMS};
  }

  class SyntheticAdapter {
    constructor(environment, options) {
      this.env = environment;
      this.options = options;
      this.pending = new Map();
      this.active = null;
      this.lastFailure = null;
    }

    async prepare(_id, _intent) {
      if (this.options.fault === 'delayed') {
        await new Promise((resolve, reject) => {
          const id = this.env.window.setTimeout(() => {
            this.pending.delete(id);
            resolve();
          }, this.options.delayMS);
          this.pending.set(id, reject);
        });
      }
      if (this.options.fault === 'load-failed') {
        this.lastFailure = 'load-failed';
        throw Error(this.lastFailure);
      }
      const canvas = this.env.document.createElement('canvas');
      canvas.width = 384;
      canvas.height = 512;
      const context = canvas.getContext('2d', {willReadFrequently: true});
      if (!context) {
        this.lastFailure = 'renderer-failed';
        throw Error(this.lastFailure);
      }
      const item = {canvas, context, ticks: 0, disposed: false, frame: null, frozen: true};
      if (this.options.fault !== 'empty-frame') this.draw(item);
      const pixels = context.getImageData(0, 0, canvas.width, canvas.height).data;
      let ink = 0;
      for (let index = 3; index < pixels.length; index += 16) if (pixels[index] > 32) ink++;
      if (ink < 50) {
        this.lastFailure = 'empty-frame';
        this.dispose(item);
        throw Error(this.lastFailure);
      }
      item.ink = ink;
      return item;
    }

    draw(item) {
      const context = item.context;
      context.clearRect(0, 0, 384, 512);
      context.fillStyle = '#e6edf2';
      context.fillRect(48, 104, 288, 304);
      context.fillStyle = '#385a70';
      const offset = item.frozen ? 0 : Math.sin(item.ticks / 30) * 22;
      context.fillRect(144 + offset, 190, 96, 96);
      context.fillStyle = '#263b49';
      context.textAlign = 'center';
      context.font = '20px system-ui';
      context.fillText('合成渲染夹具', 192, 346);
    }

    show(item) {
      this.env.stage.append(item.canvas);
      this.active = item;
    }

    preferences(preferences, stopped) {
      const item = this.active;
      if (!item || item.disposed) return;
      item.frozen = !!stopped || !!preferences.reduceMotion;
      if (item.frame !== null) this.env.window.cancelAnimationFrame(item.frame);
      item.frame = null;
      if (item.frozen) return;
      const tick = () => {
        item.frame = null;
        if (item.disposed || item.frozen || this.active !== item) return;
        item.ticks++;
        this.draw(item);
        item.frame = this.env.window.requestAnimationFrame(tick);
      };
      item.frame = this.env.window.requestAnimationFrame(tick);
    }

    capabilities() { return ['portrait']; }
    stop() {}
    play() { return Promise.resolve(false); }

    cancelPending() {
      for (const [id, reject] of this.pending) {
        this.env.window.clearTimeout(id);
        reject(Error('disposed'));
      }
      this.pending.clear();
    }

    dispose(item) {
      if (!item || item.disposed) return;
      item.disposed = true;
      if (item.frame !== null) this.env.window.cancelAnimationFrame(item.frame);
      item.frame = null;
      item.canvas.remove();
      // Release the backing pixel allocation as well as the element.
      item.canvas.width = item.canvas.height = 0;
      if (this.active === item) this.active = null;
    }
  }

  class PortraitAdapter {
    constructor(environment) {
      this.env = environment;
      this.active = null;
      this.pending = new Set();
      this.lastFailure = null;
    }

    async prepare() {
      const image = this.env.document.createElement('img');
      image.className = 'verified-portrait';
      image.alt = '';
      const item = {image, ticks: 0, disposed: false};
      this.pending.add(item);
      try {
        image.src = 'portrait';
        await image.decode();
        if (item.disposed) throw Error('disposed');
        if (!image.naturalWidth || !image.naturalHeight) throw Error('empty-image');
        return item;
      } catch (error) {
        this.lastFailure = 'resource-unavailable';
        this.dispose(item);
        throw error;
      } finally {
        this.pending.delete(item);
      }
    }

    show(item) { this.env.stage.append(item.image); this.active = item; }
    preferences() {}
    capabilities() { return ['portrait']; }
    stop() {}
    play() { return Promise.resolve(false); }
    cancelPending() { for (const item of this.pending) this.dispose(item); }
    dispose(item) {
      if (!item || item.disposed) return;
      item.disposed = true;
      item.image.removeAttribute('src');
      item.image.remove();
      if (this.active === item) this.active = null;
    }
  }

  class PreviewController {
    constructor(environment) {
      this.env = environment;
      this.disposed = false;
      this.started = false;
      this.firstFrameSent = false;
      this.frames = new Map();
      this.events = [];
      this.abort = new environment.window.AbortController();
      this.onHidden = () => { if (environment.document.hidden) this.dispose(); };
      this.onPageHide = () => this.dispose();
      environment.document.addEventListener('visibilitychange', this.onHidden);
      environment.window.addEventListener('pagehide', this.onPageHide);
    }

    nextFrame() {
      if (this.disposed) return Promise.resolve(false);
      return new Promise(resolve => {
        const id = this.env.window.requestAnimationFrame(() => {
          this.frames.delete(id);
          resolve(!this.disposed);
        });
        this.frames.set(id, resolve);
      });
    }

    visible() {
      const rectangle = this.env.stage.getBoundingClientRect();
      return !this.disposed && !this.env.document.hidden && this.env.stage.isConnected &&
        rectangle.width > 0 && rectangle.height > 0;
    }

    report(kind, reason) {
      if (!this.options || !this.config || this.disposed) return;
      if (kind === 'firstFrame') {
        if (this.firstFrameSent || !this.visible()) return;
        this.firstFrameSent = true;
      }
      const event = {kind, generation: this.options.generation, mode: this.options.mode,
        content: this.config.source === 'model' ? 'model' : this.config.source};
      if (kind === 'failed') event.reason = REASONS.has(reason) ? reason : 'renderer-failed';
      if (this.events.length < 8) this.events.push(event);
      this.env.notify(event);
    }

    async start(suppliedConfig) {
      if (this.started || this.disposed) return;
      this.started = true;
      try {
        let config = suppliedConfig;
        if (!config) {
          const response = await this.env.window.fetch('config.json', {
            credentials: 'omit', cache: 'no-store', signal: this.abort.signal
          });
          if (!response.ok) throw Error('bridge-unavailable');
          config = await response.json();
        }
        if (this.disposed) return;
        this.config = config;
        this.options = optionsFor(this.env.window.location.search, config);
        const CoordinatorClass = this.env.Coordinator;
        if (typeof CoordinatorClass !== 'function') throw Error('renderer-failed');
        let target;
        if (config.source === 'synthetic') {
          this.adapter = new SyntheticAdapter(this.env, this.options);
          target = 'synthetic';
        } else if (config.source === 'portrait') {
          if (!config.portrait_available) throw Error('resource-unavailable');
          this.adapter = new PortraitAdapter(this.env);
          target = 'verified-portrait';
        } else {
          if (typeof this.env.PixiAdapter !== 'function') throw Error('resource-unavailable');
          target = config.model_order?.[0];
          if (typeof target !== 'string' || !config.packages?.[target]) throw Error('resource-unavailable');
          this.adapter = new this.env.PixiAdapter(config);
        }
        this.coordinator = new CoordinatorClass(this.adapter);
        this.adapter.confirm = async intent => {
          if (!await this.nextFrame() || !await this.nextFrame()) return false;
          return this.visible() && intent.presentation_generation === this.coordinator.generation;
        };
        this.coordinator.configure({reduceMotion: this.options.mode === 'static', gaze: false, expressions: false});
        if (this.options.mode === 'static') this.coordinator.stop();
        const receipt = await this.coordinator.bind('ios-local-preview', target);
        if (this.disposed) return;
        if (receipt.status === 'completed') this.report('firstFrame');
        else if (receipt.status === 'failed') this.report('failed', this.adapter.lastFailure || 'renderer-failed');
        else if (receipt.status !== 'stale_generation') this.report('failed', 'renderer-failed');
      } catch (error) {
        if (!this.disposed) this.report('failed', error.message);
      }
    }

    diagnostics() {
      return {generation: this.options?.generation ?? null, mode: this.options?.mode ?? null,
        content: this.config?.source ?? null, disposed: this.disposed,
        firstFrameSent: this.firstFrameSent, frames: this.adapter?.active?.ticks ?? 0,
        canvasCount: this.env.stage.querySelectorAll('canvas').length,
        events: this.events.slice()};
    }

    dispose() {
      if (this.disposed) return;
      this.disposed = true;
      this.abort.abort();
      for (const [id, resolve] of this.frames) {
        this.env.window.cancelAnimationFrame(id);
        resolve(false);
      }
      this.frames.clear();
      this.adapter?.cancelPending?.();
      this.coordinator?.suspend();
      this.env.document.removeEventListener('visibilitychange', this.onHidden);
      this.env.window.removeEventListener('pagehide', this.onPageHide);
    }
  }

  function boot(window) {
    const document = window.document;
    const environment = {window, document, stage: document.querySelector('#stage'),
      Coordinator: typeof Coordinator === 'function' ? Coordinator : window.Coordinator,
      PixiAdapter: typeof PixiAdapter === 'function' ? PixiAdapter : window.PixiAdapter,
      notify(event) {
        const handler = window.webkit?.messageHandlers?.avatarPreview;
        if (handler) handler.postMessage(event);
        else window.dispatchEvent(new window.CustomEvent('avatarpreview', {detail: event}));
      }};
    const controller = new PreviewController(environment);
    window.avatarPreviewDispose = () => controller.dispose();
    window.avatarPreviewDiagnostics = () => controller.diagnostics();
    controller.start();
    return controller;
  }

  return {optionsFor, SyntheticAdapter, PortraitAdapter, PreviewController, boot};
});
