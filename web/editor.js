import {PoseEvaluator, Timeline, reviewTracks} from './pose-runtime.mjs';
import {WebGLPoseRenderer} from './webgl-adapter.mjs';

const $ = id => document.getElementById(id);
const query = new URLSearchParams(location.search);
let stageInfo, key, base, parts, visible, selected, current, active, busy = true;
let evaluator, tracks, timeline, frame, views, clock, channel;
const undo = [], originals = new Map();
const api = op => '/model-edit/'+key+'/'+op;
const asset = path => '/package/'+key+'/'+path;
const count = () => Object.keys(current.patches).length;
const binary = text => Uint8Array.from(atob(text),c=>c.charCodeAt(0));
const png = data => new Blob([binary(data)],{type:'image/png'});
const bitmap = blob => createImageBitmap(blob,{premultiplyAlpha:'premultiply',colorSpaceConversion:'none'});
const report = (text,bad=false) => {
  $('status').textContent=text;
  $('status').classList.toggle('bad',bad);
};
async function request(path,body){
  const r = await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  const json = await r.json();
  if(!r.ok)throw Error(json.error||'读取失败');
  return json;
}
function download(blob,name){
  const a=document.createElement('a'),url=URL.createObjectURL(blob);
  a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
}
async function base64(blob){
  if (blob.size>17_000_000)throw Error('裁片过大');
  const data=new Uint8Array(await blob.arrayBuffer());let s='';
  for(let i=0;i<data.length;i+=8192)s+=String.fromCharCode(...data.subarray(i,i+8192));
  return btoa(s);
}
function stop(){
  cancelAnimationFrame(clock);clock=null;$('play').textContent='▶ 播放';
}
function lock(on){
  busy=on;
  for(const el of document.querySelectorAll('button,input,select'))el.disabled=on;
  if(on||!selected)return;
  $('undo').disabled=!undo.length;
  $('revert').disabled=!Object.hasOwn(current.patches,selected.id);
  $('save').disabled=!count();
  if(stageInfo?.base===base){
    const missing=Object.keys(current.patches).filter(id=>!stageInfo.slots.includes(id));
    $('perform').hidden=$('stageHint').hidden=false;
    $('perform').disabled=!count()||missing.length>0;
    $('exportAvatar').hidden=false;
    $('exportAvatar').disabled=!active||missing.length>0;
    $('exportAvatar').title=active?'导出已保存版本':'请先保存版本';
    $('perform').textContent=active||!count()?'进入动作舞台':'保存并上台';
    $('stageHint').textContent=missing.length?'动作包未绑定 '+missing.join('、'):
      count()?'动作舞台将对照原版和已保存的修改。':'选择已保存版本，或替换已绑定部件后上台。';
    $('stageHint').title=stageInfo.slots.join(' · ');
    $('stageHint').textContent+=' '+selected.id+(stageInfo.slots.includes(selected.id)?' 已绑定。':' 未绑定。');
  }
  $('align').disabled=$('tile').width>512||$('tile').height>512||Math.min($('tile').width,$('tile').height)<5;
  $('play').disabled=!Object.keys(tracks).length;
}
async function run(action){
  if(busy)return;
  lock(true);
  try {await action()}catch(e){report(e.message,true)}finally{lock(false)}
}
function source(id){
  if(!originals.has(id)){
    const part=visible.find(p=>p.id===id);
    originals.set(id,fetch(asset(part.texture)).then(r=>r.blob()).then(base64));
  }
  return originals.get(id);
}
function drawTiles(oldImage,newImage){
  for(const [id,image] of [['oldTile',oldImage],['tile',newImage]]){
    const c=$(id);c.width=image.width;c.height=image.height;
    c.getContext('2d').drawImage(image,0,0);
  }
}
function render(){
  const n=Number($('timeline').value);
  frame=timeline.sample(n/30);
  for(const view of views)view.draw(frame,{forcePresent:true});
  $('time').textContent=String(n).padStart(2,'0')+' / 78';
  $('stage').dataset.frame=n;
}
function playback(){
  if(clock!==null && clock!==undefined){stop();return}
  const start=performance.now()-Number($('timeline').value)*1000/30;
  $('play').textContent='Ⅱ 暂停';
  const tick=time=>{
    const n=Math.floor(Math.max(0,time-start)*.03)%78;
    if(n!==Number($('timeline').value)){$('timeline').value=n;render()}
    clock=requestAnimationFrame(tick);
  };
  clock=requestAnimationFrame(tick);
}
function motion(){
  stop();
  const choice=$('motion').value;
  const specific=choice!=='';
  tracks=specific?JSON.parse($('motion').selectedOptions[0].dataset.keys):approved;
  timeline=new Timeline(evaluator,tracks);
  $('binding').textContent=Object.keys(tracks).length?
    (specific?'实验预览 · ':'绑定轨道 · ')+Object.keys(tracks).join(' / '):'静态模型 · 缺少可用动作';
  $('timeline').value=0;render();lock(false);
}
function tree(){
  const filter=$('query').value.toLowerCase();
  const buttons=[];
  for(const p of visible){
    if(!(p.id+' '+p.semantic).toLowerCase().includes(filter))continue;
    const b=document.createElement('button'),z=document.createElement('span');
    z.textContent='z'+p.z;
    b.append(p.id,z);b.dataset.id=p.id;
    b.classList.toggle('marked',Object.hasOwn(current.patches,p.id));
    b.ariaPressed=String(selected.id===p.id);
    b.onclick=()=>run(()=>select(p));
    buttons.push(b);
  }
  $('parts').replaceChildren(...buttons);
  $('count').textContent=buttons.length+' / '+visible.length;
}
function zoom(on){
  $('zoom').ariaPressed=String(on);
  $('zoom').textContent=on?'返回全身':'查看局部';
  const [x,y,r,b]=selected.bounds;
  for(const v of views){
    const c=v.canvas, w=c.clientWidth,h=c.clientHeight;
    const s=Math.min(w/c.width,h/c.height);
    const scale=on?Math.max(1,Math.min(8,.65*w/((r-x)*s),.65*h/((b-y)*s))):1;
    const dx=on?scale*s*(c.width-x-r)/2:0,dy=on?scale*s*(c.height-y-b)/2:0;
    c.style.transform='translate('+dx+'px,'+dy+'px) scale('+scale+')';
  }
}
async function select(p){
  const data=await source(p.id);
  const original=await bitmap(png(data));
  const changed=await bitmap(png(current.patches[p.id]??data));
  drawTiles(original,changed);original.close();changed.close();
  selected=p;
  $('part').textContent=p.id;
  $('size').textContent=$('tile').width+' × '+$('tile').height+' px  ·  '+p.semantic+'  /  z'+p.z;
  $('difference').textContent=count()+' 处替换';
  tree();
  const marked=$('parts').querySelector('[aria-pressed="true"]');
  if(marked){
    const box=marked.getBoundingClientRect(),list=$('parts').getBoundingClientRect();
    if(box.top<list.top||box.bottom>list.bottom)$('parts').scrollTop+=box.top-list.top-list.height/2;
  }
  zoom($('zoom').ariaPressed==='true');
}
async function apply(data,id=null,record=true,fit=false){
  const candidate=await request(api(fit?'fit':'check'),data);
  const images=new Map();
  try {
    for(const [part,encoded] of Object.entries(candidate.patches))images.set(part,await bitmap(png(encoded)));
    views[1].replaceLayers(images);
  } finally {for(const im of images.values())im.close()}
  if(record){
    undo.push({data:{...current,selected:selected.id},id:active});
    if(undo.length>15)undo.shift();
  }
  active=id;current=candidate;
  permalink(id);
  render();
  await select(visible.find(p=>p.id===data.selected));
  for(const b of $('versions').children)b.ariaPressed=String(b.dataset.revision===active);
  report(count()?'已重组 '+count()+' 个部件，原始素材保持不变。':'原始模型已恢复');
}
function revision(patches=current.patches){
  return {format:1,base,name:$('name').value.trim()||'工作副本',selected:selected.id,patches};
}
async function patch(data){
  const patches={...current.patches};
  if(data)patches[selected.id]=data;else delete patches[selected.id];
  await apply(revision(patches));
}
function permalink(id){
  const u=new URL(location.href);
  u.searchParams.set('model',key);
  u.searchParams.set('part',current.selected);
  if(id)u.searchParams.set('revision',id);else u.searchParams.delete('revision');
  history.replaceState(null,'',u);
}
async function loadRevision(id){
  const data=await request(api(id));
  await apply(data,id);
  $('name').value=data.name;
  report('已载入 '+data.name+' · '+id.slice(0,8));
}
async function refresh(){
  const list=await request(api('versions'));
  $('saved').textContent=list.length+' 版';
  $('versions').replaceChildren(...list.map(item=>{
    const b=document.createElement('button'),desc=document.createElement('span');
    b.dataset.revision=item.id;b.ariaPressed=String(item.id===active);
    desc.textContent=item.id.slice(0,7);
    b.append(item.name,desc);
    b.onclick=()=>run(()=>loadRevision(item.id));
    return b;
  }));
}
function pick(e){
  if(busy||!frame)return;
  const c=e.currentTarget,r=c.getBoundingClientRect();
  const s=Math.min(r.width/c.width,r.height/c.height);
  const x=c.width/2+(e.clientX-r.left-r.width/2)/s;
  const y=c.height/2+(e.clientY-r.top-r.height/2)/s;
  // Return to the exact registered ownership map before sampling.
  stop();
  if(Number($('timeline').value)!==0){
    $('timeline').value=0;render();
    report('已回中，请再次点选部件。');return;
  }
  run(async()=>{
    for(const p of [...visible].reverse()){
      const [l,t,right,bottom]=p.bounds;
      if(x<l||x>=right||y<t||y>=bottom)continue;
      const im=await bitmap(png(await source(p.id)));
      const pixel=document.createElement('canvas');pixel.width=pixel.height=1;
      const ctx=pixel.getContext('2d');
      ctx.drawImage(im,Math.floor(x-l),Math.floor(y-t),1,1,0,0,1,1);
      im.close();
      if(ctx.getImageData(0,0,1,1).data[3]){
        $('query').value='';await select(p);report('选中 '+p.id);return;
      }
    }
    report('此处没有可见部件');
  });
}
let approved;
async function start(){
  lock(true);
  const catalog=await request('/catalog');
  stageInfo=await request('/stage-info');
  for(const [id,name] of Object.entries(catalog))$('catalog').add(new Option(name,id));
  key=Object.hasOwn(catalog,query.get('model'))?query.get('model'):Object.keys(catalog)[0];
  $('catalog').value=key;
  const [recipe,geometry,summary,manifest]=await Promise.all(
    ['recipe','geometry','report','manifest'].map(name=>request(asset(name+'.json'))));
  const bytes=await (await fetch(asset('manifest.json'))).arrayBuffer();
  base=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),b=>b.toString(16).padStart(2,'0')).join('');
  parts=geometry.parts;
  visible=parts.filter(p=>p.ownership!=='hidden'&&p.occupied_pixels);
  selected=visible.find(p=>p.id===query.get('part'))??visible[0];
  current={format:1,base,name:'原始模型',selected:selected.id,patches:{}};
  evaluator=new PoseEvaluator(recipe,geometry);
  views=['before','after'].map(id=>new WebGLPoseRenderer($(id)));
  const resolve=p=>({key:manifest.files[p.texture].sha256,url:asset(p.texture)});
  await Promise.all(views.map(v=>v.load(recipe.canvas.size,parts,resolve)));
  approved=reviewTracks(recipe,summary);
  $('motion').add(new Option('默认动作',''));
  for(const [id,param] of Object.entries(recipe.parameters)){
    const [lo,hi]=param.range;
    if(lo>=0||hi<=0||!param.effects.some(e=>e.channel==='rotate'))continue;
    const label=param.effects[0].target;
    const option=new Option('试动 · '+id+' / '+label,id);
    const keys=[[0,0],[.65,.8*hi],[1.3,0],[1.95,.8*lo],[2.6,0]];
    option.dataset.keys=JSON.stringify({...approved,[id]:keys});
    $('motion').add(option);
  }
  const preview=query.get('motion');
  if([...$('motion').options].some(o=>o.value===preview))$('motion').value=preview;
  await select(selected);await refresh();
  timeline=new Timeline(evaluator,approved);
  let warning='';
  if(query.has('revision')){
    try {await loadRevision(query.get('revision'))}catch(e){warning='未载入该版本，已显示原始模型'}
  }
  motion();
  $('stage').dataset.ready='true';
  if(!active)report(warning||'点选部件，导入同尺寸 PNG。保存新版本不会改写原版。',!!warning);
  lock(false);
}
$('catalog').onchange=()=>{location.href='/editor?model='+encodeURIComponent($('catalog').value)};
$('query').oninput=tree;
$('name').value='版本 01';
$('replace').onclick=()=>$('png').click();
$('open').onclick=()=>$('file').click();
$('source').onclick=()=>run(async()=>download(png(current.patches[selected.id]??await source(selected.id)),selected.id+'.png'));
$('revert').onclick=()=>run(()=>patch(null));
$('reset').onclick=()=>run(()=>apply(revision({})));
$('undo').onclick=()=>run(async()=>{
  const entry=undo.at(-1);await apply(entry.data,entry.id,false);undo.pop();
  if(entry.id)$('name').value=entry.data.name;
});
async function saveVersion(){
  const data=revision();
  const result=await request(api('save'),data);
  active=result.id;current=data;permalink(active);await refresh();
  report('已保存 '+data.name+' · '+active.slice(0,8));
}
$('save').onclick=()=>run(saveVersion);
$('exportAvatar').onclick=()=>run(async()=>{
  const response=await fetch('/stage-data/'+key+'/'+active+'.avatar');
  if(!response.ok)throw Error('无法导出桌宠包，请检查动作绑定');
  download(await response.blob(),'Avatar-'+active.slice(0,12)+'.avatar');
  report('已导出桌宠包 · '+active.slice(0,8));
});
$('perform').onclick=()=>run(async()=>{
  if(!active)await saveVersion();
  stop();
  location.href='/stage?'+new URLSearchParams({model:key,revision:active});
});
$('download').onclick=()=>download(new Blob([JSON.stringify(revision())],{type:'application/json'}),'avatar-version.json');
for(const id of ['file','png'])$(id).onchange=e=>{
  const file=e.target.files[0];e.target.value='';
  if(!file)return;
  run(async()=>{
    if(file.size>24000000)throw Error('文件过大');
    if(id==='file'){
      const data=JSON.parse(await file.text());
      await apply(data);$('name').value=data.name;
    }else await patch(await base64(file));
  });
};
$('capture').onclick=()=>{
  const view=views[1],c=document.createElement('canvas');
  c.width=view.canvas.width;c.height=view.canvas.height;
  // The page's drawing buffer can already be discarded between frames.
  // Read the persistent pose cache, converting bottom-up premultiplied RGBA.
  const bytes=view.read(),ctx=c.getContext('2d');
  const image=ctx.createImageData(c.width,c.height),out=image.data;
  const stride=c.width*4;
  for(let y=0;y<c.height;y++){
    let j=(c.height-1-y)*stride;
    for(let i=y*stride;i<(y+1)*stride;i+=4,j+=4){
      const alpha=bytes[i+3];
      if(!alpha)continue;
      for(let k=0;k<3;k++)out[j+k]=bytes[i+k]*255/alpha;
      out[j+3]=alpha;
    }
  }
  ctx.putImageData(image,0,0);
  c.toBlob(blob=>download(blob,'full-'+$('timeline').value+'.png'));
};
$('play').onclick=playback;
$('stop').onclick=()=>{stop();$('timeline').value=0;render()};
$('timeline').oninput=()=>{stop();render()};
$('motion').onchange=motion;
$('bg').onchange=()=>{$('stage').className=$('bg').value};
$('zoom').onclick=()=>zoom($('zoom').ariaPressed!=='true');
$('before').onclick=$('after').onclick=pick;
window.addEventListener('resize',()=>{if(selected&&views)zoom($('zoom').ariaPressed==='true')});
window.addEventListener('pagehide',()=>{stop();channel?.close()});
start().catch(e=>{report(e.message,true);$('catalog').disabled=false});

// Bind the channel to the opening revision and slot. Reject stale returns.
$('align').onclick=()=>{
  const token=crypto.randomUUID(),part=selected.id,revisionAtOpen=current;
  channel?.close();
  const link=new BroadcastChannel('panel-'+token);
  channel=link;
  link.onmessage=async({data})=>{
    if(link!==channel)return;
    if(data==='ready'){
      link.postMessage({part,original:await source(part),edited:revisionAtOpen.patches[part]});
    }else if(typeof data?.png==='string'){
      if(selected.id!==part||current!==revisionAtOpen||busy){
        link.postMessage({error:'模型或部件已变化，请从编辑器重新打开配准。'});return;
      }
      await run(async()=>{
        try{
          await apply(revision({...current.patches,[part]:data.png}),null,true,true);
          link.postMessage({ok:true});
          link.close();
        }catch(e){link.postMessage({error:e.message});throw e}
      });
    }
  };
  window.open('/registration?edit='+token,'_blank','noopener');
};
