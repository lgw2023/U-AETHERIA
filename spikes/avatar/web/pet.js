// The native panel owns gestures and window visibility. Only committed clicks arrive here.
async function startPet() {
  const send = async (route, body) => {
    const r = await fetch(route, {method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify(body), signal:AbortSignal.timeout(4000)});
    if (!r.ok) throw Error('bridge_unavailable');
    return r.json();
  };
  const cfg = await (await fetch('config.json')).json();
  const adapter = new PixiAdapter(cfg);
  const co = new Coordinator(adapter, r => petEvent({kind:'receipt', ...r}), Date.now, 128);
  co.generation = cfg.generation;
  co.character = cfg.character_id;
  co.visible = false;
  let selected = cfg.active || cfg.model_order[0], number = 0;
  let nativeVisible = false, prefs = {}, coreBusy = false, lastCore = null, stallFrame = false;
  adapter.begin = (i,outfit) => send('begin',{generation:i.presentation_generation,character:i.character_id,outfit});
  adapter.invalidate = generation => send('invalidate',{generation}).catch(()=>{});
  adapter.onStage = (name,i,metrics) => stage(name,{generation:i.presentation_generation,...metrics});
  adapter.confirm = async i => {
    if (stallFrame) return new Promise(resolve => { window.releasePetFrame=()=>resolve(false); });
    // One compositing opportunity after the staged canvas is attached. The native deadline
    // remains active if WebKit stops scheduling requestAnimationFrame.
    await nextFrame();
    if (!co.visible || !nativeVisible || i.presentation_generation !== co.generation) return false;
    if (!await window.webkit.messageHandlers.petFrame.postMessage(i.presentation_generation)) return false;
    stage('visible_frame',{generation:i.presentation_generation});
    return true;
  };
  async function bind(id) {
    if (!id || !co.visible) return;
    selected=id;
    const result=await co.bind(cfg.character_id,id);
    if (result.presentation_generation===co.generation) {
      petEvent({kind:'binding',status:result.status,has_model:!!co.model,generation:co.generation,outfit:co.binding?.outfit_id||null});
      if(result.status==='completed') readCore();
    }
  }
  function visibility(value, scale=cfg.backing_scale, floor=0) {
    if (value) co.generation=Math.max(co.generation,floor);
    const rescale = cfg.backing_scale!==scale;
    cfg.backing_scale=scale;
    nativeVisible=value;
    if (!value && co.visible) {
      co.suspend(); window.releasePetFrame?.(); stallFrame=false;
      petEvent({kind:'suspended',generation:co.generation,active_canvases:document.querySelectorAll('canvas').length});
    } else if (value && !co.visible) {
      co.visible=true; bind(selected);
    } else if(value && rescale && selected) bind(selected);
  }
  window.avatarVisibility=visibility;
  window.petCommand = async (action, arg) => {
    const model=co.model;
    if(action==='select') { if(cfg.model_order.includes(arg)) await bind(arg); return; }
    if(action==='preferences') {
      prefs=arg;
      co.configure({reduceMotion:prefs.reduce||matchMedia('(prefers-reduced-motion: reduce)').matches,
        gaze:prefs.gaze,expressions:prefs.expressions});
      if(prefs.still) co.stop(); else {co.stopped=false;adapter.preferences(co.preferences,false);}
      return;
    }
    if(action==='test_burst' && cfg.probe) {
      const ids=cfg.model_order;
      await Promise.all([bind(ids[0]),bind(ids[1]||ids[0]),bind(ids.at(-1))]);
      return;
    }
    if(action==='test_stall' && cfg.probe) {stallFrame=true;await bind(selected);return;}
    if(action!=='gesture' && action!=='tap') return;
    if (!model || prefs.still) return;
    const i={command_id:'user-'+(++number),character_id:cfg.character_id,turn_id:null,
      source_event_id:'explicit-local-interaction',presentation_generation:co.generation,
      semantic_state:'reacting',outfit_id:co.binding.outfit_id,expires_at:Date.now()+15000,
      priority:'user',interrupt_policy:'replace'};
    if(action==='tap') {
      const hits=model.model.hitTest(arg.x*384,arg.y*512);
      if (!hits.length) return;
      const x=arg.x*2-1, y=1-arg.y*2;
      if (co.preferences.gaze) await co.present({...i,command_id:i.command_id+'-look',channel:'gaze',
        required_capabilities:['gaze'],gaze_intent:{x,y}});
      // Cubism samples explicitly name their TapBody group. Other mappings require asset policy.
      const group=model.caps.motions.find(name=>hits.some(hit=>name.toLowerCase()===('tap'+hit).toLowerCase()));
      await co.present({...i,channel:'motion',required_capabilities:['motion'],motion_intent:group||null});
    } else await co.present({...i,channel:'motion',required_capabilities:['motion'],motion_intent:model.caps.motions[0]});
  };
  async function readCore() {
    if (!cfg.core_link || coreBusy || co.stopped || !co.model || !co.visible || !co.binding) return;
    coreBusy=true;
    try {
      const binding=co.binding;
      const fields={generation:binding.presentation_generation,outfit:binding.outfit_id};
      const intent=await send('intent',fields);
      if(binding!==co.binding || !co.visible || !intent.core_epoch) return;
      const id=intent.core_epoch+':'+intent.command_id;
      if(lastCore===id) return;
      const result=await co.present(intent);
      if (result.status==='completed' && binding===co.binding) {
        const ack=await send('presentation_receipt',{...fields,command_id:intent.command_id,core_epoch:intent.core_epoch});
        if(ack.acknowledged) {
          lastCore=id;
          stage('core_receipt',{generation:fields.generation,state:intent.semantic_state});
        }
      }
    } catch { /* scoped operation or its owning Core can be offline */ }
    finally {coreBusy=false;}
  }
  let lastTick=0,lastGeneration=-1;
  window.petMetrics = () => {
    const current=co.model, ticks=current?.ticks||0;
    const delta=co.generation===lastGeneration ? ticks-lastTick : ticks;
    lastTick=ticks;lastGeneration=co.generation;
    return {kind:'sampling',generation:co.generation,ticks_delta:delta,resource_count:document.querySelectorAll('canvas').length,
      stopped:co.stopped,visible:co.visible,outfit:co.binding?.outfit_id||null,frames:current?.intervals?.splice(0)||[]};
  };
  adapter.observeFrame = (item,ms) => {
    const intervals=item.intervals ||= [];
    if(intervals.length<180 && ms>0) intervals.push(Math.round(ms*100)/100);
  };
  let checking=false;
  setInterval(async()=>{
    if(!co.visible || !co.model || checking) return;
    checking=true;
    const item=co.model;
    try {
      if (!await send('asset_live',{outfit:item.id}) && co.model===item) {
        visibility(false); selected=null; co.binding=null;
        petEvent({kind:'binding',status:'disabled',generation:co.generation});
      } else await readCore();
    } catch {} finally {checking=false;}
  },1000);
  petEvent({kind:'pet_ready', has_model:!!selected});
}
startPet().catch(()=>petEvent({kind:'binding',status:'failed',reason:'startup'}));
