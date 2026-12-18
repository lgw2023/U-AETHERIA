import {labels} from './company.mjs'
import {names} from './attention.mjs'
import {pageScene} from './page-scene.mjs'
import {phase} from './folio.mjs'
const label={listen:'正在倾听',quiet:'安静陪伴',ack:'轻轻点头',cut:'停下来听你说',short:'短句回应',tell:'讲述'}
export async function connect(a,show,body){
 const $=id=>document.getElementById(id),press=(e,on)=>e.setAttribute('aria-pressed',String(on))
 const contacts=await (await fetch('turn-contacts.json')).json()
 const create=(seed,policy)=>pageScene(body.score,seed,contacts,policy)
 const previous=a.post,sim=create(crypto.getRandomValues(new Uint32Array(1))[0])
 sim.event('study')
 const wav=await (await fetch(a.padded)).arrayBuffer()
 const buffer=await new OfflineAudioContext(1,1,24000).decodeAudioData(wav)
 let ctx=null,playing=null,now=0,current=sim.advance(0),disposed=false
 const events=[...document.querySelectorAll('[data-event]')]
 function stop(){
  if(!playing)return
  const {node,gain}=playing,t=ctx.currentTime
  gain.gain.cancelScheduledValues(t)
  gain.gain.setTargetAtTime(0,t,.005);node.stop(t+.025)
  playing=null
 }
 function sync(){
  const {clip}=sim.state()
  if(playing&&playing.id!==clip?.id)stop()
  if(!clip||!ctx||playing||!a.player.active)return
  const skip=Math.max(0,now-clip.start)
  if(clip.end-clip.offset<=skip)return
  const node=ctx.createBufferSource(),gain=ctx.createGain()
  node.buffer=buffer;node.connect(gain);gain.connect(ctx.destination)
  const start=ctx.currentTime+Math.max(0,clip.start-now)
  gain.gain.setValueAtTime(0,start);gain.gain.linearRampToValueAtTime(1,start+.008)
  node.start(start,clip.offset+skip,clip.end-clip.offset-skip)
  node.onended=()=>{node.disconnect();gain.disconnect()}
  playing={node,gain,id:clip.id,start,skip}
 }
 function enable(){
  ctx??=new AudioContext({latencyHint:'interactive'})
  ctx.resume().catch(()=>{$('hint03').textContent='声音未启动，请再按一次短句回应。'})
 }
 // Fixed layout. Keep live text in the canvas fallback subtree for accessibility.
 const caption=$('caption').getContext('2d')
 caption.scale(3,3)
 let titleShown='',meterShown='',buttonsShown='',pageShown=''
 function display(){
  const s=sim.state()
  const observing=s.kind==='listen'||s.kind==='quiet'
  const mark=s.bookmark
  const title={settle:'低头看书',read:'静静阅读',seek:'找回刚才那一行',listen:s.called?'听见呼唤':'侧耳倾听'}
  const leaf=s.leaf
  const turning=leaf?.active
  const progress=turning?phase(leaf.tick/120):''
  const titlePage=({lead:'看向纸角',support:'托稳书本',reach:'抬腕',pinch:'夹页',lift:'捻起纸角',sweep:'托送纸页',release:'松开指尖',return:'回腕',dock:'落页',land:'找回新行',settle:'重新持稳',read:'接读'})[progress]
  const action=leaf?.blocked?'重试翻页':turning?(leaf.reversing?'正在撤回':'取消翻页'):'页末翻页'
  if(pageShown!==action){pageShown=action;$('pageAction').textContent=action;$('pageAction').disabled=!!leaf?.reversing}
  const section=s.closure
  const canReopen=section?.done&&!s.clip
  const cue=section?.done?'打开书接读':'合书倾听'
  if($('finish').textContent!==cue)$('finish').textContent=cue
  const disabled=!canReopen&&(!mark||!!section)
  if($('finish').disabled!==disabled)$('finish').disabled=disabled
  const unavailable=!leaf||!!section||!!leaf?.active||!!leaf?.blocked
  if($('lastPage').disabled!==unavailable)$('lastPage').disabled=unavailable
  if($('lastPage').getAttribute('aria-pressed')!==String(s.lastPage))press($('lastPage'),s.lastPage)
  const closeTitle={lower:'低头看向书脊',unfold:'重新打开书',align:'把书扶稳',wait:'收稳这一页',finish:'读完这一行',fold:'合上书本',hold:'把书抱稳',listen:'侧耳倾听'}
  const reacting=s.called&&(section||mark)
  const text=reacting?'听见呼唤':section?.opening&&section.until>s.tick&&observing?'侧耳倾听':section?.heard&&section.stage==='finish'?'准备合书':section&&!section.done&&observing?closeTitle[section.stage]:turning&&mark?.mode==='read'?(leaf.reversing?'收回书页':titlePage):leaf?.blocked?'保留原行':mark&&observing?title[mark.mode]:(observing?(labels[s.phase]||names[s.phase]):label[s.kind])+(s.clip?' · '+s.clip.text:'')
  const tag=mark?'模拟阅读 · 第 '+(mark.line+1)+' 行':s.intent==='reading'?'读到这里':s.intent==='embrace'?'抱书回应':s.intent==='drape'?'侧耳倾听示范':s.intent==='together'?'相伴示范':s.intent==='auto'?'自由陪伴':s.intent==='attention'?'注意力示范':s.intent==='exchange'?'互动示范':'手动互动'
  const sec=Math.floor(observing?s.attentionAge:s.age)
  const meter=tag+'　 /　 '+Math.floor(sec/60)+':'+String(sec%60).padStart(2,'0')
  if(text!==titleShown){
   $('phase03').textContent=titleShown=text
   caption.clearRect(0,0,292,32)
   caption.fillStyle='#ffe5af';caption.font='20px "Songti SC",serif'
   caption.fillText(text,0,23,292)
  }
  if(meter!==meterShown){
   $('readout').textContent=meterShown=meter
   caption.clearRect(0,32,292,22)
   caption.fillStyle='#baadcb';caption.font='12px system-ui'
   caption.fillText(meter,0,49,292)
  }
  const signature=[s.intent,s.phase,s.kind,s.presence,a.player.active].join('/')
  if(signature===buttonsShown)return
  buttonsShown=signature
  for(const e of events){
   const k=e.dataset.event
   const current=observing?({relax:'quiet',return:'recall',chat:'listen'}[s.phase]??s.phase):({ack:'nod',cut:'interrupt'}[s.kind]??s.kind)
   if(k==='arrive'){
    const label=s.presence==='away'?'我回来了':'我来了'
    if(e.textContent!==label)e.textContent=label
    if(e.disabled!==(s.presence==='here'))e.disabled=s.presence==='here'
   }
   if(k==='leave'&&e.disabled!==(s.presence==='away'))e.disabled=s.presence==='away'
   const active=k===s.intent||(s.intent==='manual'&&k===current)
   if(active!==(e.getAttribute('aria-pressed')==='true'))press(e,active)
  }
  const hold=a.player.active?'暂停':'继续'
  if($('hold').textContent!==hold)$('hold').textContent=hold
 }
 a.player.sample=seconds=>{
  now=Math.max(now,seconds);a.time=now*1000
  current=sim.advance(now)
  if(body.prop==='P03'&&(current.close<5.5||sim.state().bookmark)){
   body.prop='P02';press($('openBook'),true);press($('closedBook'),false)
  }
  if(current.close>=5.5&&body.prop==='P02'){
   body.prop='P03';press($('openBook'),false);press($('closedBook'),true)
  }
  sync()
  return head(current)
 }
 a.sample=(_,start)=>Number.isFinite(start)?dt=>sim.sample(start/1000+dt):null
 a.post=v=>{
  previous(v);body.vector=current
  body.draw(current,now);display()
 }
 function pause(){
  a.pause();stop();display()
 }
 function resume(){
  if(disposed)return
  a.play('demo',false)
 }
 function send(name,arg){
  if(disposed)return
  const prior=sim.state().closure
  if(prior?.waiting&&sim.state().leaf?.active&&['study','turnPage','reading','chapter'].includes(name))return
  if(['short','tell','exchange','embrace','chapter'].includes(name))enable()
  if(['reading','study','chapter','turnPage'].includes(name))select('openBook')
  if(name==='embrace')select('closedBook')
  sim.event(name,arg)
  if(!a.player.active)resume()
  sync();display()
 }
 function head(v){const h=v.slice(0,10);h.page=v.page;return h}
 body.live={head,send,pause,resume,state:sim.state,get playing(){return playing},get clock(){return ctx?.currentTime},get audioState(){return ctx?.state},get now(){return now},create}
 const selectors={}
 function select(id){selectors[id]()}
 for(const [id,version,prop] of [['openBook','follow','P02'],['closedBook','follow','P03'],['soft','follow',''],['pinned','prior'],['torsoOnly','cape']]){
  $(id).onclick=()=>{
   if(disposed)return
   if(body.prop!==prop||body.version!==version||sim.state().closure){
    sim.event(prop==='P02'?'study':'quiet')
    sync();display()
   }
   select(id)
  }
  selectors[id]=()=>{
   body.version=version;body.prop=prop
   press($('openBook'),prop==='P02');press($('closedBook'),prop==='P03')
   press($('soft'),version==='follow'&&!prop);press($('pinned'),version==='prior');press($('torsoOnly'),version==='cape')
   body.draw(current,now)
  }
 }
 $('lastPage').onclick=()=>send('lastPage')
 $('finish').onclick=()=>send(sim.state().closure?.done?'reopen':'finish')
 $('pageAction').onclick=()=>{
  const leaf=sim.state().leaf
  send(leaf?.blocked?'retry':leaf?.active?'withdraw':'turnPage')
 }
 $('portrait').onclick=()=>send('call')
 for(const e of events)e.onclick=()=>send(e.dataset.event==='recall'?'call':e.dataset.event)
 for(const e of document.querySelectorAll('[data-tone]'))e.onclick=()=>{
  $('portrait').className=e.dataset.tone
  for(const c of document.querySelectorAll('[data-tone]'))press(c,c===e)
 }
 $('hold').onclick=()=>a.player.active?pause():resume()
 document.addEventListener('visibilitychange',()=>{if(document.hidden&&!disposed)pause()})
 const release=a.gpu.dispose
 a.gpu.dispose=()=>{disposed=true;sim.retire();stop();ctx?.close();release()}
}
