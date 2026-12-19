import {PoseEvaluator} from './pose-runtime.mjs';
import {WebGLPoseRenderer} from './webgl-adapter.mjs';
import {presenceTrack} from './presence-track.mjs';

const $=id=>document.getElementById(id),sessions=[];
let frame=0,request=0,origin=0;
const controls=document.querySelectorAll('input,button');
function add(parent,tag){
 const el=document.createElement(tag);parent.append(el);return el;
}
function pause(){
 cancelAnimationFrame(request);request=0;$('play').textContent='播放';
}
function release(){
 pause();
 for(const s of sessions)s.renderer.dispose();
 sessions.length=0;
}
function fail(error){
 release();
 $('message').textContent='预览中止 · '+error.message;
 for(const el of controls)el.disabled=true;
}
function draw(i){
 frame=i;
 $('seek').value=i;
 $('clock').textContent=(i/60).toFixed(2)+' s';
 const phase=i<96?'静立':i<192?'看向左侧':i<288?'看向右侧':i<420?'收回视线':'回中';
 $('message').textContent=phase+'　 /　'+($('research').checked?'实验预览，仅供检查':'已检范围')+'　·　未绑定的参数保持中性';
 for(const s of sessions){
   const sample=s.track[i],v=$('full').checked?sample.reference:sample.held;
   if(v===s.last)continue;
   s.renderer.draw(s.evaluator.evaluate(v,i/60));
   s.last=v;
   s.meter.textContent=Object.entries(v).map(([k,x])=>k+' '+x.toFixed(3)).join('　')||'中性';
 }
}
function configure(){
 const research=$('research').checked;
 for(const s of sessions){
   s.track=presenceTrack(s.model.bindings,research);
   const count=s.track.at(-1).updates;
   s.count.textContent='按需更新 '+count+' / 481';
   const channels=[['head','歪头'],['gaze','水平注视'],['breath','呼吸']];
   s.status.textContent=channels.map(([key,label])=>{
     const b=s.model.bindings[key];
     if(!b)return label+'未绑定';
     const range=research?b.limits:b.checked;
     return label+(range.every(v=>!v)?'保持中性':' ['+range.join(', ')+']');
   }).join('　');
 }
 draw(frame);
}
function tick(now){
 try{
   const next=Math.min(480,Math.floor((now-origin)*.06));
   if(next!==frame)draw(Math.max(0,next));
   if(next===480)pause();else request=requestAnimationFrame(tick);
 }catch(error){fail(error)}
}
async function start(){
 for(const model of JSON.parse($('models').textContent)){
   const card=add($('models-view'),'article'),title=add(card,'h2');
   title.textContent=model.id;
   const count=add(title,'small'),canvas=add(card,'canvas');
   canvas.setAttribute('aria-label',model.id);
   const evaluator=new PoseEvaluator(model.recipe,model.geometry);
   const renderer=new WebGLPoseRenderer(canvas,{sharedCoverage:model.sharedCoverage});
   sessions.push({model,evaluator,renderer,count,status:add(card,'div'),meter:add(card,'output')});
   await renderer.load(model.recipe.canvas.size,model.geometry.parts,p=>({key:p.id,url:model.textures[p.id]}));
 }
 configure();
 $('play').onclick=()=>{
   if(request)return pause();
   if(frame===480)draw(0);
   origin=performance.now()-frame/.06;
   request=requestAnimationFrame(tick);
   $('play').textContent='暂停';
 };
 $('seek').oninput=e=>{pause();draw(e.target.valueAsNumber)};
 $('reset').onclick=()=>{pause();draw(0)};
 $('research').onchange=configure;
 $('full').onchange=()=>draw(frame);
 document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
 window.addEventListener('pagehide',e=>{if(!e.persisted)release()});
 if(location.hash==='#test')window.probe={sessions,draw,release};
 for(const el of controls)el.disabled=false;
}
start().catch(fail);
