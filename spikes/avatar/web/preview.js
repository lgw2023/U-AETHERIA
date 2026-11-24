const post = async (route, data) => {
  const reply = await fetch(route, {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(data)});
  if (!reply.ok) throw Error('local_bridge');
  return reply.json();
};
const report = data => window.webkit.messageHandlers.evidence.postMessage(data);
const requireResult = (condition, code) => {if (!condition) throw Error(code)};
const output = document.querySelector('#status');
let coordinator, lastWanted, manuallyHidden = false, config;
let commandNumber = 0;
function command(channel, overrides = {}) {
  return {command_id:'probe-' + (++commandNumber), character_id:coordinator.character,
    turn_id:null, source_event_id:'local-user-action', presentation_generation:coordinator.generation,
    semantic_state:'reacting', expression_intent:null, motion_intent:null, outfit_id:coordinator.binding?.outfit_id,
    expires_at: Date.now()+30000, priority:'user', interrupt_policy:'replace', required_capabilities:[channel],
    channel, ...overrides};
}
async function switchTo(id) {
  lastWanted = id;
  return coordinator.bind(config.character_id, id);
}
async function lifecycle(show) {
  if (!coordinator) return;
  if (!show && coordinator.visible) {
    coordinator.suspend();
    report({kind:'suspended', active_canvases:document.querySelectorAll('canvas').length});
  } else if (show && !coordinator.visible) {
    coordinator.visible = true;
    if (lastWanted) await switchTo(lastWanted);
  }
}
window.avatarVisibility = lifecycle;
document.addEventListener('visibilitychange', () => lifecycle(!document.hidden && !manuallyHidden));
window.acceptCoreIntent = intent => coordinator.present(intent);
async function start() {
  config = await (await fetch('config.json')).json();
  const portrait = document.querySelector('#portrait');
  if (config.portrait_available) {
    portrait.alt = config.appearance;
    portrait.src = 'portrait';
    await portrait.decode();
  } else {
    portrait.alt = config.appearance + ' 形象素材缺失';
    output.textContent = portrait.alt;
  }
  const adapter = new PixiAdapter(config);
  adapter.begin = (i, outfit) => post('begin', {generation:i.presentation_generation, character:i.character_id, outfit});
  adapter.invalidate = generation => post("invalidate",{generation}).catch(()=>{});
  adapter.confirm = async i => {
    await nextFrame();
    if (!coordinator.visible || i.presentation_generation!==coordinator.generation) return false;
    return post('frame', {generation:i.presentation_generation});
  };
  coordinator = new Coordinator(adapter, r => {output.textContent = r.status;});
  coordinator.generation = config.generation;
  const media = matchMedia('(prefers-reduced-motion: reduce)');
  const reduce = document.querySelector('#reduce'), express = document.querySelector('#express'), gaze = document.querySelector('#gaze');
  function prefs() {coordinator.configure({reduceMotion:reduce.checked, expressions:express.checked, gaze:gaze.checked})}
  reduce.checked = media.matches;
  media.onchange = () => { reduce.checked = media.matches; prefs() };
  reduce.onchange = express.onchange = gaze.onchange = prefs;
  prefs();
  const menu = document.querySelector('#outfits');
  const ids = Object.keys(config.packages);
  for (const id of ids) menu.add(new Option(id,id));
  menu.onchange = () => switchTo(menu.value);
  document.querySelector('#stop').onclick = () => coordinator.stop();
  document.querySelector('#gesture').onclick = () => {
    if (coordinator.model) coordinator.present(command('motion',{motion_intent:coordinator.model.caps.motions[0]}));
  };
  document.querySelector('#expression').onclick=()=>{
    if (coordinator.model) coordinator.present(command('expression',{expression_intent:coordinator.model.caps.expressions[0]}));
  };
  document.querySelector('#stage').onpointerdown=event=>{
    if (!coordinator.model || !gaze.checked) return;
    const rect=event.currentTarget.getBoundingClientRect();
    const x=2*(event.clientX-rect.left)/rect.width-1,y=1-2*(event.clientY-rect.top)/rect.height;
    coordinator.present(command('gaze',{gaze_intent:{x,y}}));
  };
  if (config.core_link) {
    let busy=false;
    setInterval(async () => {
      if (!coordinator.visible || !coordinator.model || busy) return;
      busy=true;
      try {
        const intent=await post('intent',{generation:coordinator.generation,outfit:coordinator.binding.outfit_id});
        if (!coordinator.commands.has(intent.command_id)){
          const result=await coordinator.present(intent);
          report({kind:'core_intent',state:intent.semantic_state,status:result.status,
                  source_linked:!!intent.source_event_id, lip_active:!!coordinator.model?.lipActive});
        }
      } catch { /* Core or this scoped turn can be unavailable while the portrait remains visible. */ }
      finally {busy=false}
    },250);
  }
  if (!config.bench) {
    setInterval(async () => {
      const current = coordinator.model, outfit = coordinator.binding?.outfit_id;
      if (!current || !outfit) return;
      let live=false;
      try { live=await post('asset_live',{outfit}) } catch {}
      if (!live && current===coordinator.model) {
        coordinator.suspend();
        coordinator.binding=null; lastWanted=null; coordinator.visible=true;
        output.textContent='资源不可用';
      }
    },1000);
    if (config.active || ids[0]) await switchTo(config.active || ids[0]);
    return;
  }
  const rows = [];
  if (ids.length && reduce.checked) throw Error('benchmark_requires_animation');
  while (ids.length && document.hidden) await new Promise(resolve => setTimeout(resolve,100));
  for (const id of ids) {
    report({kind:"model_start",package_id:id});
    const t0 = performance.now();
    requireResult((await switchTo(id)).status === 'completed', 'first_frame_' + id);
    await nextFrame();
    const elapsed = performance.now() - t0;
    const item = coordinator.model, times = [];
    item.frameSamples = times;
    while (times.length <= config.frames) {
      await nextFrame();
      requireResult(item === coordinator.model, 'interrupted_frame_sample');
    }
    delete item.frameSamples;
    const durations = times.slice(1).map((t,i) => t-times[i]);
    const blinkUntil = performance.now()+9000;
    while (item.caps.blink && item.eyes[0]>.15 && performance.now()<blinkUntil) await nextFrame();
    item.observeEyes=false;
    const missing = await coordinator.present(command('motion',{motion_intent:'unavailable_group'}));
    requireResult(missing.status === 'unsupported', 'false_motion');
    let motion = 'unsupported', expression = 'unsupported';
    if (item.caps.motions.length && !reduce.checked) {
      const group = item.caps.motions.includes('happy') ? 'happy' : item.caps.motions[0];
      const motionResult = await coordinator.present(command('motion',{motion_intent:group}));
      motion = motionResult.status;
      requireResult(motion === 'completed','motion_'+id+'_'+motion+'_'+(motionResult.reason || 'end'));
    }
    if (item.caps.expressions.length) expression = (await coordinator.present(command('expression',
      {expression_intent:item.caps.expressions[0]}))).status;
    if (item.caps.lip && !reduce.checked) {
      const playing = coordinator.present(command('lip',{playback_id:'synthetic',timeline:[{ms:0,value:.7},{ms:300,value:0}]}));
      await nextFrame(); await nextFrame(); coordinator.cancelPlayback('synthetic');
      requireResult((await playing).status === 'interrupted' && !item.lipActive && item.mouth===0,'lip_cancel');
    }
    durations.sort((a,b)=>a-b);
    const q = p => durations[Math.floor((durations.length-1)*p)];
    rows.push({package_id:id, load_ms:item.loadMs, first_frame_ms:elapsed, verified_alpha_samples:item.ink, frames:durations.length,
      fps_p05:1000/q(.95), fps_p50:1000/q(.5), fps_p95:1000/q(.05), motion, expression,
      missing:missing.status, natural_blink:item.caps.blink && item.eyes[0]<=.15 && item.eyes[1]>=.8, eye_open_range:item.caps.blink ? item.eyes : null, lip_cancel:item.caps.lip && !reduce.checked});
    report({kind:"model_end",package_id:id});
  }
  if (ids.length) {
    // Hold a real, verified GPU frame before presentation and finish a later request first.
    const small = ids[0], prepare = adapter.prepare.bind(adapter);
    let release, entered;
    const gate = new Promise(resolve=>{release=resolve});
    const staged = new Promise(resolve=>{entered=resolve});
    let first = true;
    adapter.prepare = async id => {
      const result = await prepare(id);
      if (first) {first=false; entered(); await gate}
      return result;
    };
    const slow = switchTo(small); await staged;
    requireResult((await switchTo(small)).status==='completed','rapid_binding');
    release(); requireResult((await slow).status==='stale_generation','late_frame');
    adapter.prepare = async id => {const result=await prepare(id); adapter.dispose(result); throw Error('injected_first_frame')};
    const old = coordinator.model;
    requireResult((await switchTo(small)).status==='failed' && old===coordinator.model,'failed_staging');
    adapter.prepare=prepare;
    const original = coordinator.binding.outfit_id;
    const fail = await coordinator.bind(config.character_id, 'missing');
    requireResult(['failed','stale_generation'].includes(fail.status) && coordinator.binding.outfit_id===original, 'retain_binding');
    lastWanted = original;
    const before = coordinator.generation;
    report({kind:'lifecycle_probe'});
    const until = performance.now()+20000;
    while (!(coordinator.model && coordinator.binding.presentation_generation>before) && performance.now()<until)
      await new Promise(r=>setTimeout(r,75));
    requireResult(coordinator.model && coordinator.binding.presentation_generation>before,'platform_resume');
    if (config.platform==='macos') {
      const prior=coordinator.generation;
      report({kind:'sleep_probe'});
      const deadline=performance.now()+15000;
      while (!(coordinator.model && coordinator.binding.presentation_generation>prior) && performance.now()<deadline)
        await new Promise(r=>setTimeout(r,75));
      requireResult(coordinator.model && coordinator.binding.presentation_generation>prior,'workspace_wake');
    }
    await lifecycle(false);
    requireResult(!document.querySelector('canvas'), 'release_canvas');
    await lifecycle(true);
    requireResult(coordinator.model && coordinator.binding.outfit_id===original, 'resume');
    reduce.checked=true; prefs();
    const frozen=coordinator.model.ticks; await nextFrame(); await nextFrame();
    requireResult(frozen===coordinator.model.ticks,'reduce_motion_ticks');
    reduce.checked=false; prefs();
    coordinator.stop();
    const ticks = coordinator.model.ticks;
    await nextFrame(); await nextFrame();
    requireResult(coordinator.model.ticks === ticks, 'stop_ticks');
  }
  if (!ids.length) requireResult(!portrait.hidden && portrait.getBoundingClientRect().width>0 && !document.querySelector('canvas'),'static_portrait');
  report({kind:'complete',backend:'web',rows, cubism_core:ids.length ? Live2DCubismCore.Version.csmGetVersion() : null,
    pixi:window.PIXI?.VERSION ?? null, display:window.PIXI?.live2d?.VERSION ?? null, device_pixel_ratio:devicePixelRatio,
    appearance:config.appearance, portrait_loaded:portrait.naturalWidth>0, fallback_visible:!portrait.hidden, released_and_rebuilt:!!ids.length, rapid_switch:!!ids.length, failed_frame_preserved_binding:!!ids.length});
}
start().catch(error => report({kind:'error', code:String(error.message).slice(0,100)}));
