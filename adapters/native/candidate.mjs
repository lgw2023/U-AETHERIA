import { PixelBridge, identity } from './bridge.mjs';
import { Studio } from '/r21.mjs';
import { loadLiveRenderer } from '/package/right/r05-live.mjs';
import { bindS05Upper, amplitude, upperValues } from '/package/right/r08-s05-upper.mjs';
import { planUpperBody } from '/upper-motion.mjs';

export const now = () => performance.now();
export const delay = (ms) => new Promise((r) => setTimeout(r, ms));
const check = (ok, msg) => {
  if (!ok) throw Error(msg);
};
const post = (url, data) => fetch(url, { method: 'POST', body: JSON.stringify(data) });

function capabilities(gl) {
  const precision = gl.getShaderPrecisionFormat(gl.FRAGMENT_SHADER, gl.HIGH_FLOAT);
  const debug = gl.getExtension('WEBGL_debug_renderer_info');
  return {
    renderer: gl.getParameter(debug?.UNMASKED_RENDERER_WEBGL ?? gl.RENDERER),
    version: gl.getParameter(gl.VERSION),
    shading: gl.getParameter(gl.SHADING_LANGUAGE_VERSION),
    highp: [precision.rangeMin, precision.rangeMax, precision.precision],
    float: !!gl.getExtension('EXT_color_buffer_float'),
    timer: !!gl.getExtension('EXT_disjoint_timer_query_webgl2'),
    maxTexture: gl.getParameter(gl.MAX_TEXTURE_SIZE),
    attributes: gl.getContextAttributes(),
  };
}

// Bounds s-c by [serverSend-clientReceive, serverAccept-clientSend].
// Keep raw clocks. Timed requests are never used to fit their own latency.
export async function calibrate() {
  let best;
  for (let i = 0; i < 7; i++) {
    const t0 = now(),
      r = await post('/sync', {});
    check(r.ok, 'clock sync');
    await r.text();
    const t1 = now(),
      trace = JSON.parse(r.headers.get('X-Trace'));
    const lo = trace[4] - t1 - 1,
      hi = trace[0] - t0 + 1;
    if (!best || hi - lo < best.hi - best.lo) best = { lo, hi, t0, t1, trace };
  }
  return best;
}

export class Candidate {
  constructor(stage, notify) {
    this.stage = stage;
    this.display = stage.getContext('2d');
    this.notify = notify;
    this.id = this.epoch = 0;
    this.session = crypto.randomUUID();
    this.canvasAck = null;
    this.bridge = new PixelBridge(
      (frame, attempt) => this.transfer(frame, attempt),
      (data) => this.notify('pixelTrace', data),
      (e) => {
        this.dead = true;
        this.invalidate();
        this.notify('failure', { reason: String(e) });
      },
    );
    this.pending = [];
    this.commands = [];
    this.held = false;
    this.hidden = false;
    this.busy = false;
    this.dead = false;
    this.lead = 'R';
    this.lost = (e) => {
      e.preventDefault();
      if (this.dead) return;
      this.dead = true;
      this.invalidate();
      this.notify('lost', { session: this.session });
    };
  }
  async transfer(frame, attempt) {
    const { bytes, ...meta } = frame;
    const data = { ...meta, attempt };
    if (this.options.pixels === 'binary') {
      const r = await fetch('/slot', {
        method: 'POST',
        headers: {
          'X-Lease': this.key,
          'X-Frame': JSON.stringify(identity(frame)),
        },
        body: bytes,
      });
      if (!r.ok) throw Error('binary upload ' + r.status);
      data.ticket = await r.text();
    }
    if (this.injection && !attempt) {
      Object.assign(data, this.injection);
      this.injection = null;
    }
    data.posted = now();
    return this.notify('pixels', data);
  }
  async clock() {
    const sync = await calibrate();
    if (!window.webkit) {
      this.sync = sync;
      return;
    }
    let best;
    for (let i = 0; i < 7; i++) {
      const a = now(),
        { entry, exit } = await this.notify('clock'),
        b = now();
      const lo = exit - b - 1,
        hi = entry - a + 1;
      if (!best || hi - lo < best.hi - best.lo) best = { a, b, entry, exit, lo, hi };
    }
    this.sync = { ...sync, native: best };
  }
  canvas() {
    const c = document.createElement('canvas');
    c.addEventListener('webglcontextlost', this.lost);
    return c;
  }
  async boot(width, warm, options) {
    this.options = options;
    const canvas = this.canvas();
    this.walk = await loadLiveRenderer(canvas, '/package/right/', { bind: bindS05Upper });
    const gl = this.walk.adapter.gl;
    this.notify('walk', {
      ...capabilities(gl),
      init: this.walk.initialization,
      ownership: this.walk.adapter.ownership(),
    });
    await this.resize(width);
    if (warm) await this.prewarm();
    const r = await post('/lease', {});
    check(r.ok, 'lease');
    this.key = (await r.json()).key;
    await this.clock();
  }
  async prewarm() {
    const { key } = await (await post('/lease', {})).json();
    let ack = null;
    try {
      for (const time of [0, 1, 1500, 1501, 1502, 1510, 1660]) {
        const p = await (await post('/pose', { key, time, ack, commands: time ? [] : ['play'] })).json();
        ack = [p.generation, p.sequence];
        if (time < 1660 || !p.walk) continue;
        p.generation = p.walk.generation = -1;
        this.drawWalk(p);
        this.walk.adapter.gl.finish();
        this.notify('prewarm', { time });
        return;
      }
      throw Error('no starting pose');
    } finally {
      await post('/pose', { key, time: 1700, commands: ['revoke'] });
    }
  }
  invalidate() {
    this.epoch++;
    this.bridge.cancel();
    if (window.webkit)
      this.notify('invalidate', { epoch: this.epoch, session: this.session, clear: true, requested: now() });
    this.display.clearRect(0, 0, this.stage.width, this.stage.height);
  }
  command(c) {
    if (this.dead) return false;
    if (c === 'hide' || c === 'show') {
      this.hidden = c === 'hide';
      this.invalidate();
    } else {
      this.epoch++;
      this.bridge.cancel();
      if (window.webkit)
        this.notify('invalidate', {
          epoch: this.epoch,
          session: this.session,
          clear: c === 'stop',
          requested: now(),
        });
      if (c === 'pause' || c === 'resume') this.held = c === 'pause';
    }
    if (this.commands.length >= 32) throw Error('command overflow');
    this.commands.push(c);
    return true;
  }
  async resize(width) {
    const height = { 186: 248, 372: 496, 564: 728 }[width];
    check(height && !this.dead && !this.busy, 'resize');
    if (this.studio) {
      this.invalidate();
      await this.drain();
      this.notify('disposed', this.studio.dispose());
    }
    const canvas = this.canvas();
    this.stage.width = canvas.width = width;
    this.stage.height = canvas.height = height;
    this.studio = new Studio(canvas);
    const gl = this.studio.gl;
    this.notify('turn', capabilities(gl));
    const init = await this.studio.load();
    const tex = this.studio.images[Object.keys(this.studio.images)[0]];
    gl.bindTexture(gl.TEXTURE_2D, tex);
    const nearest = [gl.TEXTURE_MIN_FILTER, gl.TEXTURE_MAG_FILTER].every(
      (k) => gl.getTexParameter(gl.TEXTURE_2D, k) === gl.NEAREST,
    );
    this.notify('loaded', { width, height, init, nearest, phases: this.studio.spec.phases });
  }
  drawWalk(p) {
    const arm = amplitude(planUpperBody(p.walk, this.walk.chart.upper));
    const d = this.walk.draw(p.walk, p.generation, { registered: true, values: upperValues(arm) });
    check(d.status === 'ok', 'D36 ' + d.status);
    return { pose: d.poseMs, mask: d.maskMs, submit: d.drawMs, upload: d.uploadBytes };
  }
  poll() {
    // Fence timestamps are upper bounds, never presented times.
    while (this.pending.length) {
      const { gl, query, timer, fence, row } = this.pending[0];
      const s = gl.clientWaitSync(fence, 0, 0);
      check(s !== gl.WAIT_FAILED && now() - row.submitted < 5000, 'GPU stall or lost context');
      if (s === gl.TIMEOUT_EXPIRED) break;
      row.observed ??= now();
      if (query) {
        if (!gl.getQueryParameter(query, gl.QUERY_RESULT_AVAILABLE)) break;
        if (!gl.getParameter(timer.GPU_DISJOINT_EXT))
          row.gpu = gl.getQueryParameter(query, gl.QUERY_RESULT) / 1e6;
        gl.deleteQuery(query);
      }
      gl.deleteSync(fence);
      this.pending.shift();
      this.notify('frame', row);
    }
  }
  async drain() {
    while (this.pending.length) {
      this.poll();
      if (this.pending.length) await delay(2);
    }
  }
  present(p, row) {
    if (
      this.dead ||
      this.hidden ||
      p.hidden ||
      (p.authorized === false && !p.preview) ||
      p.retired ||
      row.epoch !== this.epoch ||
      (this.canvasAck && (p.generation < this.canvasAck[0] || p.sequence <= this.canvasAck[1]))
    )
      return false;
    const gl = p.walk ? this.walk.adapter.gl : this.studio.gl;
    const timer = gl.getExtension('EXT_disjoint_timer_query_webgl2');
    const query = timer ? gl.createQuery() : null;
    check(this.pending.length < 12 && !gl.isContextLost(), 'GPU queue full or lost');
    if (query) gl.beginQuery(timer.TIME_ELAPSED_EXT, query);
    row.submitStart = now();
    const d = p.walk ? this.drawWalk(p) : this.studio.draw(p.frame, p.generation, p.sequence);
    row.submitted = now();
    if (query) gl.endQuery(timer.TIME_ELAPSED_EXT);
    check(d, 'renderer rejected pose');
    const fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
    gl.flush();
    row.flushed = now();
    this.pending.push({ gl, fence, query, timer, row });
    const { width: w, height: h } = this.stage;
    this.display.clearRect(0, 0, w, h);
    if (p.walk) {
      const [x, y, a, b] = p.rect;
      this.display.drawImage(
        this.walk.adapter.canvas,
        (x * w) / 564,
        (y * h) / 728,
        (a * w) / 564,
        (b * h) / 728,
      );
    } else this.display.drawImage(this.studio.canvas, 0, 0);
    Object.assign(row, d, { copied: now(), depth: this.pending.length, width: w });
    if (this.readClock) row.copyAudio=this.readClock();
    this.canvasAck = [p.generation, p.sequence];
    this.last = p;
    this.lastRow = row;
    return true;
  }
  async step(time, due = time) {
    check(!this.dead && !this.busy, 'overlapping request');
    this.busy = true;
    try {
      const row = {
        created: now(),
        id: ++this.id,
        epoch: this.epoch,
        session: this.session,
        time,
        due,
        windowId: this.options.windowId,
      };
      const commands = this.commands.splice(0);
      const msg = {
        key: this.key,
        session: this.session,
        id: row.id,
        time,
        commands,
        lead: this.lead,
        ack: window.webkit ? this.bridge.committed : this.canvasAck,
      };
      msg.focused=this.focused;
      msg.attention=this.attention;
      msg.pauseAge=this.pauseAge;
      msg.control=this.control;
      if(this.barge){msg.barge=this.barge;this.barge=null;}
      if(this.options.qa && this.fault){
        msg.fault=this.fault;
        this.fault=null;
      }
      msg.audio=this.audio;
      row.input=this.control;
      row.audioClock=this.audio;
      this.control=this.audio=null;
      row.commands = commands;
      row.queued = now();
      this.poll();
      const body = JSON.stringify(msg);
      row.send = now();
      let raw;
      if (this.options.pose === 'direct') {
        const result = await this.notify('pose', { body });
        row.headers = row.received = now();
        raw = result.body;
        row.server = result.trace;
        this.focused=result.focused;
        this.attention=result.attention;
        this.pauseAge=result.pauseAge;
        row.nativePose = result.native;
        row.wire = result.wire;
      } else {
        const r = await fetch('/pose', { method: 'POST', body });
        row.headers = now();
        check(r.ok, 'pose ' + r.status);
        raw = await r.text();
        row.received = now();
        row.server = JSON.parse(r.headers.get('X-Trace'));
      }
      const p = JSON.parse(raw);
      if(p.deadline){
        p.until=Math.min(p.deadline-this.sync.hi,
          p.expiry ? now()+p.expiry-Date.now() : Infinity);
        if(now()>=p.until) p.authorized=false;
        row.until=p.until;
      }
      if(p.media) row.media=p.media;
      this.response=p;
      // Consume a validated pose-channel result before drawing or waiting on Metal.
      this.onGrant?.(p,row);
      Object.assign(row,{preview:!!p.preview,authorized:p.authorized,audit:p.audit,poseAt:p.poseAt,motion:p.motion,action:p.motionEvents,
        voice:p.voiceReply,position:p.position,channels:p.channels});
      row.parsed = now();
      row.motionAck = msg.ack;
      row.boundary = !!p.boundary;
      const { generation, sequence, mode, paused, events, root, facing, contact } = p;
      Object.assign(row, {
        generation,
        sequence,
        mode,
        paused,
        events,
        root,
        facing,
        contact,
        yaw: p.frame?.yaw ?? 90,
        head: p.frame?.head,
        walkTime: p.walk?.time,
        feet: p.walk?.feet?.map(({ side, contact, world, anchor }) => ({ side, contact, world, anchor })),
        backend: p.hidden ? 'hidden' : p.walk ? 'D36' : 'R21',
        sync: this.sync.t0,
      });
      row.critical = !!(
        p.boundary ||
        paused ||
        events?.length ||
        commands.length ||
        mode !== this.last?.mode ||
        generation !== this.last?.generation ||
        mode === 'Idle'
      );
      if (window.webkit && generation > (this.last?.generation ?? -1) && row.epoch === this.epoch) {
        this.bridge.cancel();
        this.notify('advance', identity(row));
      }
      if (p.preview) await this.notify('visibility',{allowed:false});
      if(this.barge && this.barge===p.interruptible){
        this.notify('retiredPose',{sequence,reason:'edit'});
        return null;
      }
      row.renderQueued = now();
      if (!this.present(p, row)) {
        this.notify('rejected', { ...row, hidden: p.hidden ?? false });
        return null;
      }
      if (window.webkit && !(await this.enqueue(row))) return null;
      return p;
    } finally {
      this.busy = false;
    }
  }
  async enqueue(row) {
    const { width, height } = this.stage;
    row.readStart = now();
    const bytes = new Uint8Array(this.display.getImageData(0, 0, width, height).data.buffer);
    row.readback = now();
    row.encodeStart = now();
    const frame = {
      ...identity(row),
      width,
      height,
      created: row.created,
      target: row.due + (this.sync.native.lo + this.sync.native.hi) / 2 + this.options.budget,
    };
    if(row.until) {
      frame.until=row.until;
      frame.deadline=row.until+this.sync.native.lo;
    }
    if (this.options.pixels === 'binary') frame.bytes = bytes;
    else if (bytes.toBase64) frame.pixels = bytes.toBase64();
    else {
      let binary = '';
      for (let i = 0; i < bytes.length; i += 16384)
        binary += String.fromCharCode(...bytes.subarray(i, i + 16384));
      frame.pixels = btoa(binary);
    }
    row.encoded = now();
    const result = this.bridge.offer(frame, row.critical);
    if (row.critical || this.options.pixels === 'serial') {
      const ok = await result;
      if (!ok && frame.expired) {
        this.response.authorized=false;
        return null;
      }
      if (!ok && row.epoch === this.epoch) throw Error('required commit absent');
      if (!ok) return null;
    }
    return true;
  }
  async retire() {
    this.dead = true;
    this.invalidate();
    await this.drain();
    const result = this.studio.dispose();
    this.walk.adapter.dispose();
    const ownership = this.walk.adapter.ownership();
    const r = await post('/pose', { key: this.key, time: now(), commands: ['revoke'] });
    const receipt = await r.json();
    return { result, ownership, receipt, retired: !this.present(this.last, this.lastRow) };
  }
}
