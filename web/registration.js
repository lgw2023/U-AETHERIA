const $ = id => document.getElementById(id);
const clone = structuredClone;
let plan, original, index = 0, items, selection = ['A',1,1], drag;
let generation = 0, playing, history = [], loading = false;
const current = () => plan.frames[index];
const clamp = (n,lo,hi) => Math.max(lo,Math.min(hi,n));


function message(text, bad=false) {
  $('status').textContent = text;
  $('status').classList.toggle('bad',bad);
}
async function bitmap(data) {
  const bytes = Uint8Array.from(atob(data),c => c.charCodeAt(0));
  return createImageBitmap(new Blob([bytes],{type:'image/png'}));
}
async function base64(file) {
  if (file.size > 1200000 || file.type !== 'image/png') throw Error('请选择两张小于 1.2 MB 的 PNG');
  const bytes = new Uint8Array(await file.arrayBuffer());
  let text = '';
  for(let i=0;i<bytes.length;i+=8192) text += String.fromCharCode(...bytes.subarray(i,i+8192));
  return btoa(text);
}
function download(data,name) {
  const a = document.createElement('a');
  const url = URL.createObjectURL(data);
  a.href=url; a.download=name; a.click(); setTimeout(()=>URL.revokeObjectURL(url),5000);
}
function pixels(image) {
  const canvas = document.createElement('canvas');
  canvas.width=image.width; canvas.height=image.height;
  const c=canvas.getContext('2d');
  c.drawImage(image,0,0);
  return c.getImageData(0,0,image.width,image.height).data;
}
function difference(p,q) {
  let sum=0;
  const bg=[250,245,238];
  for(let i=0;i<p.length;i+=4) for(let j=0;j<3;j++)
    sum+=Math.abs((p[i+j]-bg[j])*p[i+3]-(q[i+j]-bg[j])*q[i+3]);
  return sum/(p.length*.75*255);
}
async function evaluate(frame, prior) {
  const response = await fetch('/registration/preview',{
    method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(frame)
  });
  const result = await response.json();
  if (!response.ok) throw Error(result.error);
  const a = prior?.a ?? await bitmap(frame.a);
  const b = prior?.b ?? await bitmap(frame.b);
  const before = prior?.before ?? (frame.reference ? await bitmap(frame.reference) : a);
  const after = await bitmap(result.image);
  const overlay = await bitmap(result.overlay);
  return {a,b,before,after,overlay,result,old:prior?.old ?? pixels(before),now:pixels(after)};
}
function stop() {
  clearInterval(playing); playing=null; $('play').textContent='播放';
}
function lock(on) {
  loading=on;
  for(const el of document.querySelectorAll('button,select,input')) el.disabled=on || (!plan && el.type!=='file');
}
async function load(data) {
  stop();
  if (data?.version!==1 || !Array.isArray(data.frames) || data.frames.length<1 || data.frames.length>86)
    throw Error('请使用包含 1–86 帧的配准方案');
  if(items?.some(v=>v.revision&&!v.error))throw Error("请稍候，当前修改正在预览");
  const token=++generation;
  lock(true);
  try {
    const next=[];
    let area=0;
    for(const [i,frame] of data.frames.entries()) {
      message('核对裁片 '+(i+1)+' / '+data.frames.length);
      const part=await evaluate(frame);
      if(token!==generation) return;
      if (i && (part.a.width!==next[0].a.width || part.a.height!==next[0].a.height))
        throw Error('同一时间轴需要统一尺寸');
      area+=part.a.width*part.a.height;
      if(area>4000000) throw Error('裁片总面积过大，请按动作分段');
      next.push(part);
    }
    items=next; plan=data; original=clone(data.frames); history=[];
    $('name').textContent=String(data.name||'未命名裁片').slice(0,60);
    selection=['A',1,1];
    $('timeline').replaceChildren(...items.map((item,i)=>{
      const button=document.createElement('button');
      button.onclick=()=>go(i);
      return button;
    }));
    lock(false);
    go(Number.isInteger(data.index)?clamp(data.index,0,items.length-1):0);
  } finally {
    if (token===generation && loading) {lock(false); if(plan) sync()}
  }
}
function transform(canvas) {
  const {width,height}=canvas.getBoundingClientRect();
  const im=items[index].a;
  const scale=Math.min(width/im.width,height/im.height);
  return {width,height,scale,left:(width-scale*im.width)/2,top:(height-scale*im.height)/2};
}
function draw() {
  if (!plan) return;
  for(const id of ['a','b','before','after']){
    const c=$(id), ctx=c.getContext('2d'), part=items[index];
    const {width,height,scale,left,top}=transform(c);
    const dpr=Math.min(devicePixelRatio,2);
    c.width=Math.round(width*dpr);c.height=Math.round(height*dpr);
    ctx.setTransform(dpr,0,0,dpr,0,0);
    ctx.imageSmoothingEnabled=scale<2;
    const image=im=>ctx.drawImage(im,left,top,part.a.width*scale,part.a.height*scale);
    image(part[id]);
    if(id==='after' && $('diff').ariaPressed==='true') image(part.overlay);
    if(id.length>1 || $('grid').ariaPressed!=='true')continue;
    const side=id.toUpperCase(),rows=current()['grid'+side];
    const x=v=>left+scale*(v+.5),y=v=>top+scale*(v+.5);
    const ink=side==='A'?'#ffb552':'#68eaca';
    ctx.strokeStyle='#16221d8c';ctx.lineWidth=1;
    for (const row of rows) {
      ctx.beginPath();ctx.moveTo(x(0),y(row[0]));ctx.lineTo(x(row.at(-1)),y(row[0]));ctx.stroke();
    }
    for(let k=2;k<rows[0].length-1;k++){
      ctx.beginPath();rows.forEach(row=>ctx.lineTo(x(row[k]),y(row[0])));ctx.stroke();
      for(let i=1;i<rows.length-1;i++){
        const selected=i===selection[1]&&k===selection[2]+1;
        ctx.beginPath();ctx.arc(x(rows[i][k]),y(rows[i][0]),selected?5.5:3.4,0,2*Math.PI);
        ctx.fillStyle=selected?'white':ink;ctx.fill();ctx.strokeStyle='#13221d';ctx.stroke();
        if(selected){ctx.strokeStyle=ink;ctx.lineWidth=2;ctx.stroke();ctx.lineWidth=1}
        ctx.strokeStyle='#16221d8c';
      }
    }
  }
}
function risk(m) {return m.solid_loss || m.newly_enclosed || m.blocked || m.missing}
function timeline() {
  let max=1;
  items.forEach((v,i)=>{
    v.pre=i?difference(items[i-1].old,v.old):0;
    v.post=i?difference(items[i-1].now,v.now):0;
    max=Math.max(max,v.pre,v.post);
  });
  items.forEach((v,i)=>{
    const button=$('timeline').children[i], bars=document.createElementNS('http://www.w3.org/2000/svg','svg');
    bars.setAttribute('viewBox','0 0 36 45');
    [v.pre,v.post].forEach((score,j)=>{
      const rect=document.createElementNS(bars.namespaceURI,'rect'), h=42*score/max;
      for(const [k,n] of Object.entries({x:6+13*j,y:44-h,width:11,height:h,fill:j?'#92d5b2':'#75817b'}))rect.setAttribute(k,n);
      bars.append(rect);
    });
    const label=document.createElement('span'),name=String(plan.frames[i].name??i);
    label.textContent=name.match(/\d+$/)?.[0]??(i+1);
    button.replaceChildren(bars,label);
    button.className=risk(v.result.final)?'risk':v.result.protected?'safe':'';
    button.title=name+' · '+v.pre.toFixed(2)+' → '+v.post.toFixed(2);
    button.setAttribute('aria-current',i===index);
  });
}
function sync() {
  const f=current(),v=items[index],r=v.result;
  $('png').disabled=!!v.revision;
  $('threshold').replaceChildren(...[...new Set([64,128,192,f.threshold])].filter(n=>n<=(f.solid??255)).sort((a,b)=>a-b).map(n=>new Option(n,n)));
  $('frame').textContent=f.name??index+1;
  $('size').textContent=v.a.width+' × '+v.a.height;
  $('phase').value=f.phase*100; $('amount').textContent=Math.round(f.phase*100)+'%';
  $('threshold').value=f.threshold; $('owner').value=f.owner; $('guard').checked=f.guard;
  $('guard').title='保护原 Alpha ≥ '+(f.solid??255)+' 的位置';
  $('changed').textContent=r.changed+' px 变化';
  $('undo').disabled=!history.length;
  $('play').disabled=items.length<2;
  $('metrics').replaceChildren(...Object.entries({solid_loss:'实心下降',missing:'缺失',blocked:'误挡',newly_enclosed:'新增封闭'}).map(([k,label])=>{
    const span=document.createElement('span'), b=document.createElement('b');
    b.textContent=r.raw[k]+' → '+r.final[k]; if(r.final[k])b.className='warn';
    span.append(label,b);return span;
  }));
  const options=[];
  for(const side of ['A','B']) {
    const g=f['grid'+side];
    for(let i=1;i<g.length-1;i++)for(let j=1;j<g[0].length-2;j++)
      options.push(new Option(side+' · '+i+'-'+j,[side,i,j].join(',')));
  }
  $('pin').replaceChildren(...options);
  if (!options.some(o=>o.value===selection.join(',')))selection=['A',1,1];
  fields();draw();
  for(const [j,b] of [...$('timeline').children].entries()) b.setAttribute('aria-current',j===index);
  $('score').textContent=index?'帧间差 '+v.pre.toFixed(2)+' → '+v.post.toFixed(2):'起始帧';
  $('rate').textContent=items.length+' 帧　/　慢放 5 fps';
  $('key').textContent=$('diff').ariaPressed==='true'?'金 · 改动　蓝 · 误挡　红 · 实心下降或新增封闭':'拖动任一网格内点，纵向调整会带动同一行。';
  if(v.revision)return message(v.error?'预览失败，请复原本帧':'重新配准中…',!!v.error);
  message('保护前 → 保护后　·　保住 '+r.protected+' px'+(risk(r.final)?'　仍有待查位置':''),!!risk(r.final));
}
function fields(){
  const [side,i,j]=selection,row=current()['grid'+side][i];
  $('pin').value=selection.join(',');$('x').value=row[j+1];$('y').value=row[0];
}
function go(i,auto=false) {
  if(!auto) stop();
  index=(i+items.length)%items.length;
  if(items[index].post===undefined) timeline();
  sync();
  const el=$('timeline').children[index];
  if(el.offsetLeft<$('timeline').scrollLeft || el.offsetLeft+el.offsetWidth>$('timeline').clientWidth)
    $('timeline').scrollLeft=el.offsetLeft-$('timeline').clientWidth/2;
}
function remember(){
  stop();history.push([index,clone(current())]);if(history.length>80)history.shift();
}
async function refresh(i,version,token){
  if(token!==generation)return;
  const v=items[i];
  try {
    const next=await evaluate(plan.frames[i],v);
    if(token!==generation||v.revision!==version||items[i]!==v)return;
    items[i]=next; timeline();sync();
  } catch(e) {
    if(token===generation && v.revision===version){v.error=true;message('预览未更新 · '+e.message,true)}
  }
}
function update(){
  const i=index,v=items[i],token=generation;
  v.error=false;
  const version=v.revision=(v.revision||0)+1;
  clearTimeout(v.timer);
  $('png').disabled=true;
  v.timer=setTimeout(()=>refresh(i,version,token),32);
  draw();fields();$('amount').textContent=Math.round(current().phase*100)+'%';message('重新配准中…');
}
function move(x,y) {
  const [side,i,j]=selection,g=current()['grid'+side],row=g[i],k=j+1;
  row[k]=clamp(Math.round(x*2)/2,row[k-1]+.5,row[k+1]-.5);
  row[0]=clamp(Math.round(y*2)/2,g[i-1][0]+.5,g[i+1][0]-.5);
  update();
}
for(const id of ['a','b']){
  const c=$(id),side=id.toUpperCase();
  c.onpointerdown=e=>{
    if(!plan||loading||$('grid').ariaPressed!=='true')return;
    const {left,top,scale}=transform(c),g=current()['grid'+side];
    let best=17;
    for(let i=1;i<g.length-1;i++)for(let k=2;k<g[i].length-1;k++){
      const distance=Math.hypot(e.offsetX-left-(g[i][k]+.5)*scale,e.offsetY-top-(g[i][0]+.5)*scale);
      if(distance<best){selection=[side,i,k-1];best=distance}
    }
    if(best===17)return;
    remember();drag=c;c.setPointerCapture(e.pointerId);draw();fields();
  };
  c.onpointermove=e=>{
    if(drag!==c)return;
    const {left,top,scale}=transform(c);move((e.offsetX-left)/scale-.5,(e.offsetY-top)/scale-.5);
  };
  c.onlostpointercapture=()=>{drag=null};
}
$('pin').onchange=e=>{const [s,i,j]=e.target.value.split(',');selection=[s,+i,+j];fields();draw()};
for(const id of ['x','y'])$(id).onchange=()=>{remember();move(+$('x').value,+$('y').value)};
$('phase').oninput=()=>{remember();current().phase=+$('phase').value/100;update()};
for(const id of ['owner','threshold','guard'])$(id).onchange=()=>{remember();current()[id]=id==='guard'?$(id).checked:id==='threshold'?+$(id).value:$(id).value;update()};
$('undo').onclick=()=>{stop();const [i,frame]=history.pop();plan.frames[i]=frame;go(i);update()};
$('reset').onclick=()=>{remember();plan.frames[index]=clone(original[index]);sync();update()};
$('prev').onclick=()=>go(index-1);$('next').onclick=()=>go(index+1);
$('play').onclick=()=>{if(playing)stop();else {playing=setInterval(()=>go(index+1,true),200);$('play').textContent='暂停'}};
$('peak').onclick=()=>go(items.reduce((p,v,i)=>v.post>items[p].post?i:p,0));
$('issue').onclick=()=>{
  for(const group of ['final','raw'])for(let j=1;j<=items.length;j++){
    const n=(index+j)%items.length;
    if(risk(items[n].result[group])){go(n);return}
  }
  message('本段未检出覆盖异常');
};
for(const id of ['grid','diff'])$(id).onclick=()=>{$(id).ariaPressed=String($(id).ariaPressed!=='true');sync()};
$('matte').onchange=()=>{$('panels').className=$('matte').value};
$('save').onclick=()=>download(new Blob([JSON.stringify({...plan,index})],{type:'application/json'}),'registration.json');
$('png').onclick=()=>{
  if(items[index].revision)return message('请等待当前预览完成',true);
  download(new Blob([Uint8Array.from(atob(items[index].result.image),c=>c.charCodeAt(0))],{type:'image/png'}),'panel-'+index+'.png');
};
async function pair(a,b,name){
  const bounds=new DataView(Uint8Array.from(atob(a.slice(0,32)),c=>c.charCodeAt(0)).buffer);
  if(bounds.byteLength<24)throw Error('PNG 文件过短');
  const w=bounds.getUint32(16)-1,h=bounds.getUint32(20)-1;
  if(w<4||h<4||w>511||h>511)throw Error('请使用 5–512 px 裁片');
  const grid=[0,.33,.67,1].map(t=>[Math.round(t*h),0,Math.round(w/3),Math.round(w*2/3),w]);
  await load({version:1,name,frames:[{name:'01',a,b,gridA:grid,gridB:clone(grid),owner:'a',phase:.5,guard:true,threshold:128}]});
}
for(const id of ['pair','import'])$(id).onchange=async e=>{
  try{
    const files=e.target.files;
    if(!files.length)return;
    if(id==='pair'){
      if(files.length!==2)throw Error('请选择两张同尺寸 PNG');
      await pair(await base64(files[0]),await base64(files[1]),files[0].name+' / '+files[1].name);
    }else{
      if(files[0].size>32000000)throw Error('方案过大');
      await load(JSON.parse(await files[0].text()));
    }
  }catch(err){message(err.message,true)}finally{e.target.value=''}
};
window.addEventListener('resize',draw);
window.addEventListener('keydown',e=>{
  if(loading||!plan||/INPUT|SELECT/.test(e.target.tagName))return;
  if(e.key==='ArrowLeft'||e.key==='ArrowRight'){e.preventDefault();go(index+(e.key==='ArrowLeft'?-1:1))}
});
async function linkPart(token) {
  const connection=new BroadcastChannel('panel-'+token);
  const data=await new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>reject(Error('模型编辑会话已失效，请重新打开')),5000);
    connection.onmessage=e=>{clearTimeout(timer);resolve(e.data)};
    connection.postMessage('ready');
  });
  await pair(data.original,data.edited||data.original,'模型部件 · '+data.part);
  if(data.edited){current().owner='b';$('owner').value='b';update()}
  const apply=document.createElement('button');
  apply.id='apply';apply.textContent='保留原轮廓并应用';apply.className='gold';
  document.querySelector('nav').append(apply);
  apply.onclick=()=>{
    if(items[index].revision)return message('请等待预览结束',true);
    apply.disabled=true;
    connection.postMessage({png:items[index].result.image});
  };
  connection.onmessage=({data})=>{
    if(data.ok){message('已应用，请回到模型编辑查看全身');apply.remove();connection.close()}
    else {message(data.error,true);apply.disabled=false}
  };
}
lock(true);
try{
  const token=new URLSearchParams(location.search).get('edit');
  if(token)await linkPart(token);
  else {
  const project=await (await fetch('/registration/project')).json();
  if(project)await load(project);
  else {
    const catalog=await (await fetch('/catalog')).json();
    const selected=new URLSearchParams(location.search).get('model');
    const key=Object.hasOwn(catalog,selected)?selected:Object.keys(catalog)[0];
    const neutral=await base64(await (await fetch('/package/'+key+'/neutral.png')).blob());
    await pair(neutral,neutral,catalog[key]+' · 中性校验');
  }
  }
}catch(e){
  lock(false);message('加载失败 · '+e.message,true);
}
