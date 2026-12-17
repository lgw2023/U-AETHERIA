import {tiltEvaluator} from './tilt-recovery.mjs';
import {review} from './calibration-review.mjs';
import {PoseEvaluator} from './pose-runtime.mjs';
import {WebGLPoseRenderer} from './webgl-adapter.mjs';
import {MotionSafety} from './motion-safety.mjs';
import {mixedTrack,rate} from './mixed-track.mjs';
const $=id=>document.getElementById(id);
const items=JSON.parse($('items').textContent);
const names={mesh:'网格翻转与塌缩',seam:'关节接缝',cover:'遮挡显露',sole:'脚底漂移',recovery:'中断与恢复'};
const phase={boundary:'组合边界',idle:'待机',touch:'轻触',redirect:'改向',response:'回应',restore:'恢复'};
const stamp=i=>'F'+String(i).padStart(3,'0');
const add=(el,tag,text)=>{
 const child=document.createElement(tag);
 child.textContent=text;el.append(child);return child;
};
let localRenderer,localPose,calibration,replayFault,renderer,evaluator,model,profile,track,report,frame=0,raf=0,locked=false;
const test=location.hash==='#test';
function pause(){cancelAnimationFrame(raf);raf=0;$('play').textContent='播放'}
function lock(b){
 locked=b;
 for(const el of document.querySelectorAll('input,button,select'))el.disabled=b;
 $('save').disabled=b||!report;
 $('track').disabled=b||!calibration;
 $('apply').disabled=b||!calibration?.tracks.mixed.candidate;
 $('version').disabled=b||!$('apply').checked||calibration?.selection!=='restored';
}
function reset(){
 calibration=null;
 $('version').value='current';
 $('track').value='mixed';$('apply').checked=false;
 $('result').textContent='校准会复核三条轨道，仅用于离线预览。';
 $('result').className='';
 $('retention').replaceChildren();
 clear();
}
function clear(){
 report=null;replayFault=null;
 for(const id of ['summary','events','plot','detail'])$(id).replaceChildren();
 $('save').disabled=true;$('zoom').hidden=true;
}
function fail(error){
 pause();reset();lock(false);
 for(const id of ['scan','fit','play','seek','next','prev'])$(id).disabled=true;
 $('status').textContent='检查中止 · '+error.message;
 $('detail').textContent='当前模型没有完整结果。请核对绑定、网格和 WebGL2 支持。';
}
function isLocal(){
 return calibration?.selection==='restored'&&$('apply').checked&&$('version').value==='current';
}
function pose(row){
 if(isLocal())return localPose(row.values,row.index/rate);
 const f=evaluator.evaluate(row.values,row.index/rate,{meshTargets:true});
 if(report?.probe)replayFault(f,row.index);
 return f;
}
function render(i,highlight){
 frame=Math.min(240,Math.max(0,i));
 const display=isLocal()?localRenderer:renderer;
 $('actor').hidden=isLocal();$('local').hidden=!isLocal();
 const row=track[frame],events=report?.rows[frame]?.findings??[];
 const issue=highlight??events[0];
 $('seek').value=frame;
 $('clock').textContent=stamp(frame)+'　'+(frame/rate).toFixed(2)+' s　'+phase[row.phase];
 const c=$('overlay'),ctx=c.getContext('2d');
 ctx.clearRect(0,0,c.width,c.height);
 $('zoom').hidden=issue?.kind!=='cover';
 const invalid=events.some(r=>r.kind==='mesh');
 // Show an explicit neutral reference for invalid geometry. Never submit a fold.
 display.draw(pose(invalid?track[0]:row),{forcePresent:true});
 if(issue){
   const [x,y]=issue.at,k=Math.max(1,c.height/470);
   ctx.beginPath();ctx.arc(x,y,12*k,0,Math.PI*2);
   for(const [dx,dy] of [[1,0],[0,1]]){
     ctx.moveTo(x-17*k*dx,y-17*k*dy);ctx.lineTo(x+17*k*dx,y+17*k*dy);
   }
   ctx.strokeStyle='white';ctx.lineWidth=k*4;ctx.stroke();
   ctx.strokeStyle='#cf4824';ctx.lineWidth=k*2;ctx.stroke();
   if(issue.kind==='cover'){
     const z=$('zoom').getContext('2d');
     z.clearRect(0,0,340,112);z.imageSmoothingEnabled=false;
     const sx=Math.floor(x)-20,sy=Math.floor(y)-20;
     const crop=left=>z.drawImage(display.canvas,sx,sy,40,40,left,0,112,112);
     crop(114);
     display.draw(pose(track[0]),{forcePresent:true});
     crop(0);
     display.draw(pose(row),{forcePresent:true});
     crop(228);
     for(const p of issue.points){
       if(p.x<sx||p.x>=sx+40||p.y<sy||p.y>=sy+40)continue;
       z.fillStyle=p.compositeAlpha<128?'#c40043':'#ffad21';
       z.fillRect(228+(p.x-sx)*2.8,(p.y-sy)*2.8,3,3);
     }
   }
   const unit=issue.kind==='mesh'||issue.reason==='opacity'?'':' px';
   const info=issue.kind==='mesh'?(issue.triangle<0?issue.reason:'三角形 '+issue.triangle+' · 面积比 '+issue.areaRatio.toFixed(4)):
     issue.kind==='cover'?issue.value+' px 覆盖减少，完整合成中 '+issue.through+' px 低于透明阈值':
     issue.value.toFixed(3)+unit+'　上限 '+issue.limit+unit;
   $('detail').textContent=stamp(frame)+'　'+names[issue.kind]+'　'+issue.parts.join(' / ')+
     '　'+info+'　坐标 ('+issue.at.map(v=>v.toFixed(1)).join(', ')+')'+(invalid?'　无效网格，仅显示中性参考。':'');
 }else $('detail').textContent=report?'当前帧未发现超限项。未绑定的项目不计入结论。':'点击「检查全部帧」检查当前模型和参数范围。';
}
function show(i,issue){
 pause();
 try{render(i,issue)}catch(error){fail(error)}
}
function summary(){
 const {rows,first}=report,problems=rows.filter(r=>r.findings.length);
 $('status').textContent='已检查 '+rows.length+' 帧　·　'+problems.length+' 帧待复核';
 for(const [key,title] of Object.entries(names)){
   const line=add($('summary'),'div','');line.className='row';
   add(line,'b',title);
   const count=rows.filter(r=>Object.hasOwn(r.metrics,key)).length;
   if(first[key]){
     const item=first[key];
     add(line,'button',stamp(item.index)+'　定位 ↗').onclick=()=>show(item.index,item);
   }else if(!count)add(line,'em','未绑定');
   else add(line,'span',count+' 帧未超限');
 }
 for(const r of problems)add($('plot'),'i','').style.left=r.index/2.4+'%';
 for(const {index,id,kind,at} of report.byPart){
   const f=rows[index].findings.find(r=>r.kind===kind&&r.parts.includes(id));
   add($('events'),'button',stamp(index)+'　'+names[kind]+' · '+id).onclick=()=>show(index,{...f,at});
 }
}
async function prepare(plan){
 localPose=tiltEvaluator(model,evaluator,plan);
 if(localRenderer)return;
 const old=$('local'),canvas=old.cloneNode();old.replaceWith(canvas);
 localRenderer=new WebGLPoseRenderer(canvas,{sharedCoverage:model.sharedCoverage});
 // The renderer needs dynamic position buffers even for originally rigid layers.
 const parts=model.geometry.parts.map(p=>({...p,deformation:true}));
 await localRenderer.load(model.recipe.canvas.size,parts,p=>({key:p.id,url:model.textures[p.id]}));
}
function inspect(audit,row,inject,{local=false,observe}={}){
 const {index}=row;
 const draw=local?localRenderer:renderer;
 const evaluate=values=>local?localPose(values,index/rate):evaluator.evaluate(values,index/rate,{meshTargets:true});
 const p=evaluate(row.values);
 observe?.(p,index);
 if(test&&inject)inject(p,index);
 const readCover=ids=>{
   draw.draw(ids?{...p,parts:p.parts.map(q=>ids.includes(q.id)?q:{...q,opacity:0})}:p);
   return draw.read();
 };
 const expected=row.expected?evaluate(row.expected):null;
 return audit.inspect(p,{...row,expected,readCover,identify:true});
}
function selectTrack(index){
 pause();clear();
 const {raw,candidate,limited,comparison,baseline}=calibration.tracks[$('track').value];
 const active=$('apply').checked;
 report=active?(isLocal()?candidate:limited):raw;
 track=report.rows;
 const labels={neutral:'没有开放方向，保持中性','invalid-neutral':'中性帧异常',
   'no-positive-range':'无法保留非零幅度',unresolved:'组合无解','budget-exhausted':'搜索未完成',
   findings:'仍有告警','sampled-clean':'三轨采样未超限'};
 const state=calibration.status;
 const panel=$('retention');
 panel.replaceChildren();
 const controls={head:'歪头',gaze:'注视',breath:'呼吸'};
 for(const [key,status] of Object.entries(calibration.availability)){
   const ratios=((active&&!isLocal()?baseline:comparison)?.motion??[]).filter(m=>m.parameter===model.bindings[key]?.parameter)
     .map(m=>(m.sign>0?'正向 ':'负向 ')+(m.retained===null?'未采到':(100*m.retained).toFixed(1)+'%'));
   const info=ratios.length?ratios.join(' / '):({neutral:'保持中性',missing:'未绑定'})[status]??'无候选';
   add(panel,'span',controls[key]+'　'+info);
 }
 const changes=calibration.fit.axes.filter(a=>a.cap<a.extent)
   .map(a=>a.parameter+(a.sign>0?' +':' −')+Number(a.cap.toFixed(5)));
 const selection=calibration.selection;
 const notes=[labels[state]];
 if(selection==='restored'){
   notes.push('换向平滑 · 局部网格');
   add(panel,'span','顶点二阶差分峰值　Lab33 '+limited.vertices.acceleration.toFixed(2)+
     ' → Lab34 '+candidate.vertices.acceleration.toFixed(2)+' px/帧²');
 }else if(selection!=='none'){
   const why={limited:'无适用约束',unsafe:'局部网格超限',rougher:'换向峰值增大','less-motion':'幅度降低'};
   notes.push(why[selection]+'，沿用 Lab33');
 }
 if(comparison)notes.push(changes.length?'保护区 '+changes.join(' / '):'原幅保留','本轨告警 '+comparison.before+' → '+comparison.after+' 帧');
 $('result').textContent=notes.join('　·　');
 $('result').className=state==='sampled-clean'?'':'warn';
 $('mode').textContent=(calibration.research?'实验':'已检')+' · '+(active?(isLocal()?'Lab34 候选':'Lab33 候选'):'原始');
 summary();lock(false);render(index??raw.rows.find(r=>r.findings.length)?.index??0);
}
async function fit(){
 if(locked)return;
 pause();reset();lock(true);
 try{
   calibration=await review(items[$('model').selectedIndex],$('research').checked,inspect,async message=>{
     $('status').textContent=message;
     await new Promise(resolve=>setTimeout(resolve,0));
   },prepare);
   selectTrack();
   return calibration;
 }catch(error){fail(error);if(test)throw error}
}
$('track').onchange=()=>selectTrack();
$('version').onchange=$('apply').onchange=()=>selectTrack(frame);
$('fit').onclick=fit;
async function scan(inject){
 if(locked)return;
 pause();reset();lock(true);
 track=mixedTrack(model.bindings,$('research').checked);
 $('mode').textContent=$('research').checked?'实验范围':'已检范围';
 const audit=new MotionSafety(model,profile),rows=[];
 let index=0;
 try{
   for(const row of track){
     index=row.index;
     const result=inspect(audit,row,inject);
     rows.push({...row,...result});
     if(index%12===0){
       $('status').textContent='检查中　'+(index+1)+' / 241';
       if(!result.metrics.mesh)render(index);
       await new Promise(resolve=>setTimeout(resolve,0));
     }
   }
   replayFault=inject;
   if(inject)$('mode').textContent='合成故障测试';
   report={byPart:[...audit.byPart.values()],model:model.id,recipeHash:model.recipeHash,manifest:model.manifest,rate,profile,
     research:$('research').checked,probe:!!inject,rows,first:audit.first,peak:audit.peak,
     seamCount:audit.pairs.length,soleCount:audit.soles.length,coverCount:audit.covers.length};
   summary();lock(false);render(rows.find(r=>r.findings.length)?.index??0);
   return report;
 }catch(error){
   fail(Error(stamp(index)+' · '+error.message));
   if(test)throw error;
 }
}
async function load(){
 if(locked)return;
 pause();reset();lock(true);
 try{
   renderer?.dispose();localRenderer?.dispose();localRenderer=null;localPose=null;
   ({model,profile}=items[$('model').selectedIndex]);
   const research=$('research').checked;
   $('mode').textContent=research?'实验范围':'已检范围';
   $('status').textContent='载入中…';
   track=mixedTrack(model.bindings,research);
   evaluator=new PoseEvaluator(model.recipe,model.geometry);
   const old=$('actor'),canvas=old.cloneNode();old.replaceWith(canvas);
   renderer=new WebGLPoseRenderer(canvas,{sharedCoverage:model.sharedCoverage});
   const size=model.recipe.canvas.size;
   [$('overlay').width,$('overlay').height]=size;
   await renderer.load(size,model.geometry.parts,p=>({key:p.id,url:model.textures[p.id]}));
   $('status').textContent='尚未检查　·　'+model.geometry.parts.length+' 个部件';
   render(0);lock(false);
 }catch(error){fail(error);if(test)throw error}
}
items.forEach(({model:m})=>add($('model'),'option',m.id));
$('model').onchange=$('research').onchange=load;
$('scan').onclick=()=>scan();
$('seek').oninput=e=>show(e.target.valueAsNumber);
$('prev').onclick=()=>show(frame-1);$('next').onclick=()=>show(frame+1);
$('play').onclick=()=>{
 if(raf)return pause();
 const start=performance.now()-(frame===240?0:frame*1000/rate);
 $('play').textContent='暂停';
 function tick(now){
   try{
     const i=Math.min(240,Math.max(0,Math.floor((now-start)*rate/1000)));
     if(i!==frame)render(i);
     if(frame===240)pause();else raf=requestAnimationFrame(tick);
   }catch(error){fail(error)}
 }
 raf=requestAnimationFrame(tick);
};
$('save').onclick=()=>{
 const link=document.createElement('a');
 link.href=URL.createObjectURL(new Blob([JSON.stringify(calibration??report,null,2)],{type:'application/json'}));
 link.download=(calibration?'motion-calibration-':'motion-safety-')+((calibration??report).research?'experimental':'checked')+'.json';
 link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);
};
document.addEventListener('keydown',e=>{
 if(locked||$('seek').disabled||e.target.matches('select,input'))return;
 if(['ArrowLeft','ArrowRight'].includes(e.key)){
   e.preventDefault();show(frame+(e.key==='ArrowLeft'?-1:1));
 }
});
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
window.addEventListener('pagehide',e=>{if(!e.persisted){renderer?.dispose();localRenderer?.dispose()}});
await load();
if(test)window.probe={fit,scan,render,select:async(i,research)=>{
 $('model').selectedIndex=i;$('research').checked=research;await load();
},dispose:()=>{
 renderer.dispose();localRenderer?.dispose();
 return {...renderer.ownership(),...Object.fromEntries(Object.entries(localRenderer?.ownership()??{}).map(([k,v])=>['local-'+k,v]))};
}};
