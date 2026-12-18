import {createLiveStage} from './live-stage.mjs';

const $=id=>document.getElementById(id);
const items=JSON.parse($('items').textContent),canvas=$('stage');
const phases={idle:'基础动作',touch:'触碰',press:'按住',redirect:'改向',drag:'拖动',follow:'跟随',return:'恢复'};
const labels={checked:'已检',experimental:'实验',missing:'未绑定',neutral:'中性'};
for(const {model} of items)$('model').add(new Option(model.id));
const test=location.hash==='#test';
const host=window.webkit?.messageHandlers?.avatarPreview;
const binding=host?window.avatarBinding:null;
let session,raf,origin,pointer,log,meter,pending;
function report(text,warn=false){
  $('status').textContent=text;
  $('status').className=warn?'warn':'';
}
function stop(){
  cancelAnimationFrame(raf);pending=null;
  session?.dispose();session=null;
  if(pointer!=null&&canvas.hasPointerCapture(pointer))canvas.releasePointerCapture(pointer);
  pointer=null;
}
function fail(error){
  stop();log.error=error.message;
  host?.postMessage('fallback');
  report('已停止 · '+error.message+(log.mode==='research'?' · 可取消实验范围':''),true);
}
function show(t,event,stamp){
  const started=performance.now();
  const row=session.step(t,event,$('dark').checked);
  if(!row)return null;
  const end=performance.now();
  if(log.rows.length>=36000){log.rows.splice(0,6000);log.truncated=true}
  if(host)log.rows.length=0;
  log.rows.push({...row,event,stamp,started,end,dark:$('dark').checked});
  if(row.findings.length){
    fail(Error('F'+row.index+' · '+row.findings[0].kind));
  }else{
    // Edges are audited immediately but are not additional refreshes.
    if(stamp!==undefined){
      meter.start??=started;
      if(started-meter.start>=1000){
        meter.hz=Math.round(1000*meter.count/(started-meter.start));
        meter.start=started;meter.count=0;
      }
      meter.count++;
    }
    if(test||meter.phase!==row.phase||started-meter.updated>=200){
      const rate=meter.hz?'　'+meter.hz+' Hz':'';
      report(phases[row.phase]+'　'+t.toFixed(2)+' s'+rate);
      meter.phase=row.phase;meter.updated=started;
    }
  }
  return row;
}
function render(event,stamp){
  if(!session)return;
  try{show((performance.now()-origin)/1000,event,stamp)}catch(error){fail(error)}
}
function tick(stamp){
  const move=pending;pending=null;
  render(move,stamp);
  if(session)raf=requestAnimationFrame(tick);
}
function send(type,x){
  if(!session)return;
  const at=performance.now();
  const event={type,x,at};
  if(log.events.length>=36000){log.events.splice(0,6000);log.truncated=true}
  log.events.push(event);
  pending=type==='move'?event:null;
  if(!pending)render(event);
}
async function load(){
  stop();
  const index=$('model').selectedIndex,item=items[index];
  const mode=$('research').checked?'research':'checked';
  const {availability:a,selection}=item.modes[mode];
  log={index,inputHash:item.inputHash,mode,selection,events:[],rows:[]};
  $('binding').textContent='注视 '+labels[a.gaze]+'　歪头 '+labels[a.head]+'　呼吸 '+labels[a.breath];
  const method=selection==='restored'?'局部网格':selection==='none'?'中性':selection==='limited'?'校准范围':'退回校准范围';
  $('bindings').textContent=method+(item.eye?($('dark').checked?' · 深色细节':' · 普通底图'):'');
  canvas.style.background=$('dark').checked?'#161e24':'#f3efe7';
  for(const el of document.querySelectorAll('input,select,button'))el.disabled=true;
  report('载入中…');
  try{
    session=await createLiveStage(canvas,item,mode,{exhaustive:test,binding});
    meter={count:0};show(0);origin=log.origin=performance.now();
    if(!test&&session)raf=requestAnimationFrame(tick);
  }catch(error){fail(error)}
  finally{for(const el of document.querySelectorAll('input,select,button'))el.disabled=false}
}
function point(e){
  const r=canvas.getBoundingClientRect(),w=canvas.width,h=canvas.height;
  const scale=Math.min(r.width/w,r.height/h);
  const u=(e.clientX-r.left-r.width/2)/scale+w/2;
  const v=(e.clientY-r.top-r.height/2)/scale+h/2;
  return {u:Math.floor(u),v:Math.floor(v),x:Math.max(-1,Math.min(1,2*u/w-1))};
}
canvas.onpointerdown=e=>{
  if(!session||pointer!=null||!e.isPrimary||e.button!==0)return;
  const {x,u,v}=point(e);
  if(canvas.getContext('2d').getImageData(u,v,1,1).data[3]<128)return;
  pointer=e.pointerId;canvas.setPointerCapture(pointer);send('press',x);
};
canvas.onpointermove=e=>{
  if(!e.isPrimary||(pointer!=null?pointer!==e.pointerId:e.buttons!==0))return;
  send('move',point(e).x);
};
canvas.onpointerup=e=>{
  if(pointer===e.pointerId){pointer=null;send('release')}
};
canvas.onlostpointercapture=canvas.onpointercancel=e=>{
  if(pointer===e.pointerId){pointer=null;send('cancel')}
};
canvas.onpointerleave=()=>{
  if(pointer==null&&(pending||log.rows.at(-1)?.phase==='follow'))send('cancel');
};
function cancel(){
  const id=pointer;pointer=null;
  if(id!=null&&canvas.hasPointerCapture(id))canvas.releasePointerCapture(id);
  send('cancel');
}
window.onblur=cancel;
document.onvisibilitychange=()=>{if(document.hidden)cancel()};
window.onpagehide=stop;
window.onpageshow=e=>{if(e.persisted)load()};
for(const id of ['model','research','dark'])$(id).onchange=load;
$('reset').onclick=load;
$('left').onclick=()=>send('redirect',-1);
$('right').onclick=()=>send('redirect',1);
$('touch').onclick=()=>send('touch',0);
$('cancel').onclick=cancel;
$('save').onclick=()=>{
  const a=document.createElement('a');
  a.href=URL.createObjectURL(new Blob([JSON.stringify(log)],{type:'application/json'}));
  a.download='live-attention.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};
await load();
if(host&&session){
  for(const el of document.querySelectorAll('input,select,button'))el.disabled=true;
  window.avatarPreview=packet=>{
    if(!session)throw Error('Stopped preview');
    const accepted=packet===null?null:session.accept(packet);
    return {accepted,...session.status()};
  };
  host.postMessage('ready');
}
if(test)window.probe={show,log:()=>log,select:async(i,research)=>{
  $('model').selectedIndex=i;$('research').checked=research;await load();
}};
