import { Candidate, now, delay } from './candidate.mjs';
import { envelope } from './speech.mjs';

const port = window.webkit.messageHandlers.candidate;
const log = (kind, data = {}) => port.postMessage({ kind, at: now(), data });
const check = (ok, note) => { if (!ok) throw Error(note); };
const stage = document.querySelector('canvas');
const pet = new Candidate(stage,log);

// Only the local fixture owns audio. The PCM monitor sends silence downstream.
class Owner {
  permitted(a) {
    return this.active===a && (!a.until || now()<a.until) && !a.ended && !a.failed;
  }
  renew(media, until) {
    const a=this.active;
    if (!a || !this.permitted(a) || !media ||
        !Object.keys(a.id).every(k=>a.id[k]===media.id[k]) || until<=now()) return false;
    if (a.started && a.ctx.currentTime>=a.cut) return false;
    if (a.approved && media.approved_ns<a.approved) return false;
    if (a.approved && media.approved_ns===a.approved && until>=a.until) return true;
    if (!Number.isFinite(until) || !Number.isFinite(media.approved_ns)) return false;
    a.approved=Math.max(a.approved||0,media.approved_ns);
    a.until=until;
    if(a.started) this.arm(a);
    // Await a Host validation made after decoding, never just the grant used
    // to fetch the bytes. Use the conservative side of the clock interval.
    if (a.resume && media.approved_ns/1e6 > a.decoded + pet.sync.hi) {
      const resume=a.resume;
      a.resume=null;
      resume();
    }
    return true;
  }
  arm(a) {
    // Schedule in the audio graph, even when the page or AppKit later stalls.
    // Never reschedule a source which may already have hit its previous stop.
    const clock=a.ctx.currentTime, observed=now();
    if (a.cut!=null && clock>=a.cut) return;
    a.cut=clock+Math.max(0,a.until-observed-25)/1000;
    a.node.stop(a.cut);
    log('audioDeadline',{playback:a.id.playback,approved:a.approved,until:a.until,clock,observed,cut:a.cut});
  }
  async load(id,until) {
    if(until) {
      if(this.active || this.spent===id.playback || now()>=until) {
        log('declined',{playback:id.playback,until});
        return;
      }
      this.spent=id.playback;
      log('receivedGrant',{...id,until});
    }
    if (this.active) await this.stop('replace');
    const a = this.active = {id,until};
    try {
      const r = await fetch(typeof id.file==='string'?'/speech/'+id.playback:'/'+id.file+'.wav',{cache:'no-store'});
      if (this.active!==a) return;
      if (!r.ok) throw Error('missing fixture');
      const payload = r.arrayBuffer();
      const ctx = a.ctx = new AudioContext();
      const [bytes] = await Promise.all([payload,ctx.resume()]);
      if (this.active!==a) return;
      log('fetched',{playback:id.playback});
      if(until){
        const digest=await crypto.subtle.digest('SHA-256',bytes);
        const hash=Array.from(new Uint8Array(digest),v=>v.toString(16).padStart(2,'0')).join('');
        check(hash===id.sha256,'audio digest mismatch');
        log('digestOK',{playback:id.playback});
      }
      const buf = await ctx.decodeAudioData(this.fault==='decode'?new ArrayBuffer(4):bytes);
      if (this.active!==a) return;
      if(this.monitor!==false){
        const samples=buf.getChannelData(0);
        const hash=await crypto.subtle.digest('SHA-256',samples);
        if(this.active!==a)return;
        const chunk=8192;
        for(let at=0;at<samples.length;at+=chunk){
          const raw=new Uint8Array(samples.slice(at,at+chunk).buffer);
          log('decodedBlock',{playback:id.playback,at,pcm:btoa(String.fromCharCode(...raw))});
        }
        log('decodedPCM',{playback:id.playback,rate:buf.sampleRate,length:samples.length,
          digest:Array.from(new Uint8Array(hash),v=>v.toString(16).padStart(2,'0')).join('')});
      }
      a.levels=envelope(buf);
      a.duration=buf.duration;
      if (until && typeof id.file==='string') {
        a.decoded=now();
        await new Promise(resolve=>{a.resume=resolve;});
        if (!this.permitted(a)) return;
        log('decodedRefresh',{playback:id.playback,decoded:a.decoded,until:a.until});
      }
      const node=a.node=ctx.createBufferSource();
      node.buffer=buf;
      node.connect(ctx.destination);
      if (this.monitor!==false) {
      const tap=a.tap=ctx.createScriptProcessor(1024,1,1);
      node.connect(tap);
      tap.connect(ctx.destination);
      let block=0;
      tap.onaudioprocess=e=>{
        if(this.active!==a)return;
        const b=new Uint8Array(e.inputBuffer.getChannelData(0).buffer);
        log('pcm',{playback:id.playback,block:block++,frames:e.inputBuffer.length,
          rate:ctx.sampleRate,frame:Math.round(ctx.currentTime*ctx.sampleRate),clock:ctx.currentTime,bufferTime:e.playbackTime,pcm:btoa(String.fromCharCode(...b))});
      };
      }
      node.onended=()=>{
        if(this.active!==a)return;
        a.ended=true;
        a.expired=!!a.until && a.cut<a.start+a.duration;
        log('nodeEnded',{...id,expired:a.expired,clock:ctx.currentTime,cut:a.cut});
      };
      if(!this.permitted(a) || (a.until && now()+90>=a.until))throw Error('late grant');
      a.start=ctx.currentTime+.012;
      node.start(this.fault==='start'?-1:a.start);
      a.started=true;
      if(a.until)this.arm(a);
      log('scheduled',{...id,start:a.start,rate:ctx.sampleRate,duration:a.duration});
    } catch (e) {
      a.failed=true;
      log('unavailable',{...id,reason:String(e)});
    }
  }
  packet(){
    const a=this.active;
    if(!a)return;
    if(a.failed||a.ended)return {...a.id,kind:a.failed?'failed':a.expired?'expired':'ended'};
    if (!a.started) return;
    if(a.until && (now()>=a.until || a.ctx.currentTime>=a.cut))return {...a.id,kind:'expired'};
    if(a.ctx.state==='suspended')return {...a.id,kind:'paused'};
    const t=a.ctx.currentTime-a.start;
    if(t<=0||a.ctx.state!=='running')return;
    const u=100*t,i=Math.floor(u);
    const open=(a.levels[i]??0)*(1+i-u)+(a.levels[i+1]??0)*(u-i);
    return {...a.id,kind:'clock',time:t,open,tail:t>a.duration-.16};
  }
  async pause(held){
    const a=this.active;
    if(!this.permitted(a))return this.stop('expired');
    if(!held && a.until)this.arm(a);
    await (held?a.ctx.suspend():a.ctx.resume());
    log(held?'paused':'resumed',{...a.id,clock:a.ctx.currentTime,state:a.ctx.state});
  }
  async stop(reason){
    const a=this.active;
    if(!a)return;
    // The display watchdog can beat onended while a pose is in flight.
    // Keep one identity-bound terminal report until the next product poll.
    if(reason==='expired'||reason==='changing') this.expiration={...a.id,kind:'expired'};
    this.active=null;
    a.resume?.();
    log('stopAccepted',{...a.id,reason,clock:a.ctx?.currentTime,started:!!a.started});
    const clock=a.ctx?.currentTime;
    if(a.node){
      a.node.onended=null;
      if(a.started)a.node.stop();
      a.node.disconnect();
      log('sourceOff',{...a.id,reason,clock:a.ctx.currentTime});
      a.tap?.disconnect();
      if(a.tap)a.tap.onaudioprocess=null;
    }
    if(a.ctx)await a.ctx.close();
    log('stopped',{...a.id,reason,clock,ended:!!a.ended,state:a.ctx?.state??'absent'});
  }
}
const owner=new Owner();
let stale;
async function tick(control, injected) {
  if(['hide','show','right','front','stop'].includes(control))pet.command(control);
  if(['hide','right','front','stop','cancelAudio','switch'].includes(control)){
    if(owner.active)stale={...owner.active.id,kind:'ended'};
    await owner.stop(control);
  }
  pet.audio=injected??owner.packet();
  pet.control=control;
  const p=await pet.step(now());
  const {audit,playback}=pet.response;
  if(audit?.load)await owner.load(audit.load);
  if(owner.active && owner.active.id.playback!==playback)
    await owner.stop(owner.active.ended?'ended':owner.active.failed?'failed':'invalidated');
  if(!p)await log('suppressed',{audit,control});
  return p;
}
async function run(ms,until){
  const end=now()+ms;
  do{
    const start=now();
    const p=await tick();
    if(until?.(p))return p;
    await delay(Math.max(1,33-(now()-start)));
  }while(now()<end);
  check(!until,'condition timeout '+String(until));
}
async function speaking(){
  return run(7000,p=>p?.motion==='SpeakingActive' && p.position>.35);
}
async function idle(){
  await run(5000,p=>!owner.active && p?.motion==='Idle' && !p.playback);
  await run(600);
}
async function dialogue(){
  await tick('bind');
  await run(700);
  await tick('greeting');
  await run(3450);
  await tick('focus');
  await run(5050);
  await tick('first');
  await speaking();
  await owner.pause(true);
  const frozen=owner.active.ctx.currentTime;
  await run(620);
  check(frozen===owner.active.ctx.currentTime,'pause drift');
  await owner.pause(false);
  await idle();
  await tick('second');
  await speaking();
  await run(540);
  await tick('cancelAudio');
  await idle();
  await tick('third');
  await speaking();
  const late=await tick(null,stale);
  check(late.audit.audio==='stale' && late.serial,'stale end');
  await idle();
}
async function exceptions(){
  await tick('bind');
  for(const w of [186,372,564]){
    await pet.bridge.flush();
    if(w!==stage.width)await pet.resize(w);
    await log('size',{width:w});
    await run(420);
    await pet.drain();
    await pet.bridge.flush();
    await delay(150);
    check(await log('sample',{label:'size'+w,png:stage.toDataURL(),sequence:pet.canvasAck[1]}),'window sample');
  }
  await tick('pending');
  await run(2200,p=>p.audit?.decision==='text');
  await tick('cancelRequest');
  await run(2000,p=>p.audit?.product?.state==='cancelled');
  await tick('failure');
  await run(3000,p=>p.audit?.product?.state==='failed');
  check(!owner.active,'failed request spoke');
  await tick('first');
  await run(2000,p=>p.audit?.decision==='wait');
  const replaced=pet.last.audit.product.operation;
  await tick('quiet');
  await run(9000,p=>p.audit?.product?.state==='completed');
  check(!owner.active && pet.last.audit.product.operation!==replaced,'text or superseded turn spoke');
  await tick('missing');
  await run(5500,p=>p.audit?.audio==='close');
  await idle();
  await tick('hide');
  const cycle=log('cycle',{action:'hide'});
  await tick('quiet');
  check(pet.response.audit.decision==='suppressed','hidden event');
  await cycle;
  await tick('show');
  await run(2900);
  await tick('second');
  await speaking();
  await tick('switch');
  await idle();
  await tick('pending');
  await run(1200,p=>p.audit?.decision==='wait');
  await tick('right');
  await run(5000,p=>p?.facing==='right'&&p.mode==='Idle');
  await tick('front');
  await run(5000,p=>p?.facing==='front'&&p.mode==='Idle');
  await tick('cancelRequest');
  await run(520);
  await tick('first');
  await speaking();
  await tick('stop');
  await idle();
  await tick('third');
  await speaking();
}
async function main(){
  const o=await log('options',{scale:devicePixelRatio});
  await pet.boot(o.width,false,o);
  await log('sync',pet.sync);
  await log('ready',{session:pet.session,width:o.width});
  if (o.product) {
    owner.monitor=o.pcm;
    if(o.qa)pet.readClock=()=>owner.active?.started?owner.active.ctx.currentTime-owner.active.start:null;
    let changing=false;
    let done = false, visible, fence = 0, watchdog, displayTimer;
    const renew = expiry => {
      clearTimeout(watchdog);
      if (expiry) watchdog=setTimeout(()=>owner.stop('expired'),Math.max(0,expiry-Date.now()));
    };
    let interrupted, submitted, editedDuringChange;
    let stepFence;
    pet.onGrant=(p,row)=>{
      // Overlap fetch/decode with pose delivery. A later validated grant
      // must still clear the post-decode fence before scheduling.
      const first=p.media, id=first?.id;
      if(!changing && !done && stepFence===fence && !pet.barge && !pet.control &&
          p.authorized && p.audit?.load && id && id.operation!==interrupted &&
          id.playback===p.playback && id.playback===p.audit.load.playback &&
          !owner.active && p.expiry>Date.now()){
        const limit=Math.min(p.until,first.until_ns/1e6-pet.sync.hi);
        if(limit>now()){
          owner.fault=o.qa?pet.audioFault:null;
          pet.audioFault=null;
          void owner.load(id,limit);
        }
      }
      const a=owner.active, m=p.media;
      if(!a || !m || changing || !p.authorized || a.ended || a.failed) return;
      const until=Math.min(p.until,m.until_ns/1e6-pet.sync.hi);
      const previous=a.approved, oldCut=a.cut;
      const adopted=owner.renew(m,until);
      if(o.qa) log('adoption',{playback:a.id.playback,sequence:p.sequence,received:row.received,
        approved:m.approved_ns,previous,until,oldCut,cut:a.cut,clock:a.ctx?.currentTime,
        decision:!adopted?'rejected':previous===a.approved?'duplicate':'applied'});
    };
    window.control = async action => {
      if(typeof action?.changed==='string'){
        submitted=action.changed;
        changing=false;
        ++fence;
        if(!submitted || !editedDuringChange)return;
        action='edit';
      }
      if(action==='edit'){
        if(changing){editedDuringChange=true;return;}
        const op=submitted||owner.active?.id.operation||pet.response?.interruptible;
        if(!op || op===interrupted || changing || done) return;
        interrupted=pet.barge=op;
        ++fence;
        if(o.qa)log('editAccepted',{operation:op});
        await owner.stop('edit');
        return;
      }
      if (action === 'changing') {
        changing=true;
        editedDuringChange=false;
        submitted=null;
      }
      if (action === 'quit') done = true;
      if(action==='pause'||action==='resume'){
        if(owner.active?.started) await owner.pause(action==='pause');
        return;
      }
      if(action==='stop') pet.control='stop';
      ++fence;
      if (owner.active) stale = {...owner.active.id,kind:'ended'};
      await owner.stop(action);
    };
    if(o.qa) {
      pet.retryGrant = (id,until)=>owner.load(id,until);
      pet.started = ()=>!!owner.active?.started;
    }
    const advance = async injected => {
      const start=now(), before=fence;
      pet.audio=injected??owner.expiration??owner.packet();
      if(pet.audio===owner.expiration) owner.expiration=null;
      stepFence=before;
      await pet.step(start);
      if(pet.response.until && now()>=pet.response.until)pet.response.authorized=false;
      const {audit,playback,authorized}=pet.response;
      if(before===fence && !changing)submitted=null;
      clearTimeout(displayTimer);
      if (authorized) {
        const remaining=pet.response.until-now();
        displayTimer=setTimeout(()=>{
          visible=false;
          ++fence;
          log('visibility',{allowed:false});
          owner.stop('expired');
        }, Math.max(0,remaining));
      }
      if (visible!==authorized) {
        visible=authorized;
        await log('visibility',{allowed:visible});
      }
      if(owner.active && (!authorized || owner.active.id.playback!==playback))
        await owner.stop(owner.active.ended?'ended':owner.active.failed?'failed':'invalidated');
      const media=pet.response.media;
      const until=media && Math.min(pet.response.until,media.until_ns/1e6-pet.sync.hi);
      if (owner.active && !owner.active.ended && !owner.active.failed && !owner.renew(media,until))
        await owner.stop('expired');
      if (playback) renew(pet.response.expiry);
      if(playback && !owner.active && !audit?.load && media && !pet.control)
        owner.expiration={...media.id,kind:'expired'};
      const preparing=pet.response.preparing || (owner.active && !owner.active.started && !owner.active.failed);
      const interval = authorized && preparing ? 12 :
        (authorized || pet.response.preview || pet.response.pending ? 33 : 100);
      await delay(Math.max(1,interval-(now()-start)));
      return pet.response;
    };
    if (o.qa) await (await import('/exercise.mjs')).exercise(o,advance,log,()=>stale,pet);
    while (!done) await advance();
    clearTimeout(watchdog);
    clearTimeout(displayTimer);
  } else if(o.mode==='control')await exceptions();
  else await dialogue();
  await owner.stop('revoke');
  await pet.bridge.flush();
  await log('release',await pet.retire());
  await log('done');
}
window.addEventListener('pagehide',()=>owner.stop('pagehide'));
main().catch(async e=>{
  await owner.stop('error');
  if(pet.key && !pet.dead){
    try {
      await pet.bridge.flush();
      await log('release',await pet.retire());
    } catch(cleanup) { await log('cleanupFailure',{reason:String(cleanup)}); }
  }
  await log('failure',{reason:String(e),stack:e.stack});
});
