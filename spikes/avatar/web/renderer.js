// Pixi/Cubism adapter. Each staged binding owns its texture objects and WebGL context.
const nextFrame = () => new Promise(resolve => requestAnimationFrame(resolve));
class PixiAdapter {
  constructor(config) {
    this.config = config;
    this.cancel = new Map();
    this.pending = new Set();
  }

  async prepare(id, intent) {
    const pack = this.config.packages[id];
    if (!pack) throw Error('unknown_package');
    const start = performance.now();
    const app = new PIXI.Application({width: 384, height: 512, resolution: this.config.pet ? Math.min(this.config.backing_scale || devicePixelRatio, 2) : 1, backgroundAlpha: 0,
      antialias: true, autoStart: false, sharedTicker: false, preserveDrawingBuffer: true});
    const item = {app, caps: pack.capabilities, ticks: 0, mouth: 0, id};
    this.pending.add(item);
    try {
      // A unique resource URL isolates Pixi's shared texture cache across concurrent/repeated binds.
      const entry = 'asset/' + (++PixiAdapter.serial) + '/' + id + '/' + pack.entry;
      const model = await PIXI.live2d.Live2DModel.from(entry, {
        autoInteract: false, autoUpdate: false, motionPreload: 'NONE', idleMotionGroup: '__explicit_only'
      });
      // The surface may have been retired while the loader owned the pending promise.
      // Its application is already released; the newly returned model is still ours.
      if (item.disposed) {
        model.destroy({children: true, texture: true, baseTexture: true});
        throw Error('cancelled_prepare');
      }
      item.model = model;
      item.loadMs = performance.now()-start;
      this.onStage?.("model_loaded", intent);
      model.anchor.set(.5);
      model.scale.set(Math.min(374 / model.width, 502 / model.height));
      model.position.set(192, 256);
      app.stage.addChild(model);
      const core = model.internalModel.coreModel;
      model.internalModel.on('beforeModelUpdate', () => {
        if (item.eyes && item.observeEyes) {
          const opening=core.getParameterValueById('ParamEyeLOpen');
          item.eyes=[Math.min(opening,item.eyes[0]),Math.max(opening,item.eyes[1])];
        }
        if (item.lipActive) core.setParameterValueById('ParamMouthOpenY', item.mouth);
      });
      model.update(0);
      app.render();
      const gl = app.renderer.gl;
      const width = gl.drawingBufferWidth, height = gl.drawingBufferHeight;
      const pixels = new Uint8Array(width * height * 4);
      gl.readPixels(0, 0, width, height, gl.RGBA, gl.UNSIGNED_BYTE, pixels);
      let ink = 0;
      for (let i = 3; i < pixels.length; i += 16) if (pixels[i] > 32) ++ink;
      if (ink < 50 || gl.isContextLost()) throw Error('empty_frame');
      item.ink = ink;
      this.onStage?.("nontransparent_frame", intent, {width,height,corner_alpha:pixels[3],ink_samples:ink});
      return item;
    } catch (error) {
      this.dispose(item);
      throw error;
    } finally {
      this.pending.delete(item);
    }
  }

  cancelPending() {
    for (const item of this.pending) this.dispose(item);
    this.pending.clear();
  }

  show(item) {
    document.querySelector('#stage').append(item.app.view);
    document.querySelector('#portrait').hidden=true;
    this.active = item;
    if (item.eyes) return;
    item.eyes = [Infinity, -Infinity];
    item.observeEyes = true;
    item.app.ticker.add(() => {
      if (!item.frozen) item.model.update(Math.min(100, item.app.ticker.deltaMS));
      item.ticks++;
      this.observeFrame?.(item,item.app.ticker.elapsedMS);

    });
    item.app.ticker.add(() => item.frameSamples?.push(performance.now()), undefined, PIXI.UPDATE_PRIORITY.LOW - 1);
    item.app.start();
  }

  preferences(prefs, stopped) {
    const item = this.active;
    if (!item) return;
    item.frozen = stopped || prefs.reduceMotion;
    if (item.frozen) item.app.stop();
    else item.app.start();
    if (!prefs.gaze) item.model.internalModel.focusController.focus(0, 0);
    if (!prefs.expressions) item.model.internalModel.motionManager.expressionManager?.resetExpression();
  }

  capabilities(item) {
    return ['portrait', 'gaze', ...(item.caps.lip ? ['lip'] : []),
      ...(item.caps.motions.length ? ['motion','ambient'] : []), ...(item.caps.expressions.length ? ['expression'] : [])];
  }

  async play(item, cmd, started) {
    const model = item.model, manager = model.internalModel.motionManager;
    const channel = cmd.channel;
    if (channel === 'motion' || channel === 'ambient') {
      const group = cmd.motion_intent;
      if (!item.caps.motions.includes(group)) return false;
      let finish;
      const ended = new Promise(resolve => {finish = resolve});
      manager.once('motionFinish', finish);
      this.cancel.set(channel, finish);
      try {
        if (!await model.motion(group, 0, 3) || this.active !== item || this.cancel.get(channel) !== finish) return false;
        started();
        let timer;
        try {
          await Promise.race([ended,new Promise((_,reject)=>{
            timer=setTimeout(()=>reject(Error('motion_timeout')),Math.max(1,cmd.expires_at-Date.now()));
          })]);
        } catch (error) {
          if(this.cancel.get(channel)===finish) this.stop(channel);
          throw error;
        } finally {clearTimeout(timer)}
      } finally {
        manager.off('motionFinish', finish);
        if (this.cancel.get(channel) === finish) this.cancel.delete(channel);
      }
    } else if (channel === 'expression') {
      if (!item.caps.expressions.includes(cmd.expression_intent) || !await model.expression(cmd.expression_intent)) return false;
      started();
      model.update(16);
      item.app.render();
    } else if (channel === 'gaze') {
      const target=cmd.gaze_intent || {x:0,y:0};
      model.internalModel.focusController.focus(Math.max(-1,Math.min(1,target.x)),Math.max(-1,Math.min(1,target.y)));
      started();
      model.update(16);
      item.app.render();
    } else if (channel === 'lip') {
      // An explicitly supplied fixture timeline is the sole playback source in this spike.
      if (!cmd.timeline?.length || item.frozen) return false;
      const token = () => {item.mouth = 0; item.lipActive = false;
        model.internalModel.coreModel.setParameterValueById('ParamMouthOpenY', 0);};
      this.cancel.set(channel, token);
      item.lipActive = true;
      started();
      const t0 = performance.now();
      for (const sample of cmd.timeline) {
        while (this.cancel.get(channel) === token && performance.now() - t0 < sample.ms) await nextFrame();
        if (this.cancel.get(channel) !== token) return false;
        item.mouth = sample.value;
        await nextFrame();
      }
      this.stop(channel);
    } else if (channel === 'portrait') {
      started(); item.app.render();
    } else return false;
    return true;
  }

  stop(channel) {
    this.cancel.get(channel)?.();
    this.cancel.delete(channel);
    const manager = this.active?.model.internalModel.motionManager;
    if (channel === 'motion' || channel === 'ambient') manager?.stopAllMotions();
    if (channel === 'expression') manager?.expressionManager?.resetExpression();
  }

  dispose(item) {
    if (item.disposed) return;
    item.disposed = true;
    if (this.active === item) this.active = null;
    const gl = item.app.renderer?.gl;
    item.app.stop();
    // A preparation failure can happen before addChild transfers model ownership.
    if (item.model && item.model.parent !== item.app.stage)
      item.model.destroy({children: true, texture: true, baseTexture: true});
    item.app.destroy(true, {children: true, texture: true, baseTexture: true});
    gl?.getExtension('WEBGL_lose_context')?.loseContext();
    if (!this.active) document.querySelector('#portrait').hidden=false;
  }
}
PixiAdapter.serial = 0;
