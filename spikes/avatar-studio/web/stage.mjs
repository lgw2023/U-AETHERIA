import {stageLayout as layout} from './c03-stage-package.mjs';
import {stageSpace} from './stage-space.mjs';
import {unpack,validatePackage} from './avatar.mjs';
import {SurfaceRig,neutral} from './actors/surface.mjs';
import {TurnWalker} from './shared-turn.mjs';
import {solve} from './actors/motion.mjs';
import {Overlay,mixPose,clearance,constrain} from './actors/blend.mjs';
import {Attention} from './attention.mjs';
import {signals,bind} from './actors/shared-response.mjs';
import {leftRig,sideRig} from './actors/views.mjs';

import {PoseCadence} from './cadence.mjs';
import {Presence} from './presence.mjs';
import {desktopFrame,Idle,Tray} from './desktop.mjs';

const $=id=>document.getElementById(id);
const offline=document.documentElement.hasAttribute('data-player');
const native=offline&&window.webkit?.messageHandlers?.preview;
const test=location.hash==='#test'||!!window.verifyHost;
let interaction={touch:['front','left'],wave:['front'],hitAlpha:128,resumeWalk:true};
const single=()=>offline&&$('pair').classList.contains('solo');
const notify=event=>{if(native)native.postMessage(event)};
const desktop=()=>native&&single();
const idle=new Idle(performance.now()),tray=new Tray();
let edge=0,lastIdle=null;
const presence=new Presence();
const cadence=new PoseCadence();
function detail(now){
 if(!desktop()||paused||held||document.hidden)return false;
 const free=idle.enabled&&tray.mode==='hidden'&&!scripted&&!response.active&&!release&&
   !actor.active&&actor.pose.facing==='front'&&!overlay.pose.raise;
 const was=presence.attending;
 presence.step(now,(now-(last??now))/1000,free);
 if(presence.attending&&!was)manual();
 if(!presence.attending&&was)idle.defer(now);
 // Physics runs on every tick. Only the static stance can defer painting.
 // Other views and action frames are still presented by their normal clocks.
 if(actor.pose.facing!=='front'||scripted)return false;
 return cadence.due(performance.now(),presence.pose);
}
let held=false,rebase=true,idleCount=0,frameCount=0;
function manual(){
 if(idle.current)fadeLayers();
 idle.defer(performance.now());
}
function stroll(sign,distance=170){
 if(!response.active&&actor.reanchor(home)){rebase=true;goal=null}
 const [x,y]=actor.pose.rootOffset;
 move(x+sign*distance,y);
}
function anticipate(now){
 if(!desktop()||held||document.hidden)return;
 if(tray.poll(now))syncTray();
 if(paused||presence.attending||tray.mode!=='hidden')return;
 const request=idle.poll(now,running(),actor.pose.facing,interaction.wave.includes('front'),edge);
 if(!request)return;
 idleCount++;lastIdle=request;
 const {kind,amount}=request;
 const glance=()=>look(amount),travel=()=>stroll(Math.sign(amount),Math.abs(amount));
 ({look:glance,shift:glance,center:()=>look(0),wave,
   walk:travel,return:travel,front:()=>direct('front')})[kind]();
 render();
}
function syncTray(){
 const expanded=tray.mode==='expanded';
 $('tray').hidden=tray.mode==='hidden';
 $('extras').hidden=!expanded;
 $('more').ariaExpanded=String(expanded);
 $('more').textContent=expanded?'精简':'更多';
 // Stop an autonomous walk at the next footprint while the user aims.
 if(!paused&&['walk','return'].includes(idle.current)&&actor.active)stop();
 manual();render();
}
function dismiss(){
 const shown=tray.mode!=='hidden';
 tray.dismiss();
 if(shown)syncTray();
}
function configureTray(){
 $('more').onclick=()=>{
   tray.show(performance.now(),tray.mode==='quick'?'expanded':'quick');syncTray();
 };
 $('closeTray').onclick=dismiss;
 $('quit').onclick=()=>notify({kind:'quit'});
 for(const button of $('tray').querySelectorAll('[data-action]')){
   button.onclick=()=>{dismiss();$(button.dataset.action).click()};
 }
 document.addEventListener('keydown',e=>{
   if(e.key==='Escape'&&desktop())dismiss();
 });
}
const query=new URLSearchParams(location.search);
const key=query.get('model'),revision=query.get('revision');
const views=[];
let charts,link,binding,sideDraw;
function surface(w,h){const a=document.createElement('canvas');a.width=w;a.height=h;return a}
const {home,travel:[west,north,east,south],size:[W,H]}=layout;
let space;
const sky=surface(W,H),bg=sky.getContext('2d');
function oval(c,x,y,w,h,color){
 c.fillStyle=color;c.beginPath();c.ellipse(x,y,w,h,0,0,Math.PI*2);c.fill();
}
function star(c,x,y,r,color){
 c.fillStyle=color;c.beginPath();for(let i=0;i<8;i++){
 const a=i*Math.PI/4,d=i%2?r*.27:r;c.lineTo(x+d*Math.cos(a),y+d*Math.sin(a))}
 c.closePath();c.fill();
}
function scenery(){
 const g=bg.createLinearGradient(0,0,0,H);
 for(const [k,color] of [[0,'#c4c4e7'],[.46,'#f9dfce'],[.73,'#ffedc8'],[.74,'#f9e7d9'],[1,'#d3cce3']])g.addColorStop(k,color);
 bg.fillStyle=g;bg.fillRect(0,0,W,H);
 for(const r of [140,113,92])oval(bg,792,235,r,r,r===92?'#fff6df':'#fff3d639');
 for(const [x,y,r] of [[179,180,10],[242,132,5],[689,88,6],[908,332,13],[951,299,5],[100,353,7],[818,60,7]])star(bg,x,y,r,'#fffcef');
 for(let i=0;i<3;i++){
   bg.beginPath();bg.moveTo(0,576);
   for(let x=0;x<=W;x+=3)bg.lineTo(x,452+36*i+23*Math.cos(i*3+x*.013)+22*Math.sin(x*.008+i*4)+8*Math.cos(.034*x+i));
   bg.lineTo(W,576);bg.fillStyle=['#e7adab60','#c08fa866','#767cb76b'][i];bg.fill();
 }
 bg.fillStyle='#fff6da';bg.fillRect(0,575,W,3);
 for(let j=0;j<5;j++)for(let i=0;i<24;i++)oval(bg,i*48+j*7,607+j*36,1.8,1,'#84699454');
 bg.setLineDash([5,7]);bg.lineWidth=1.5;bg.strokeStyle='#76599988';bg.strokeRect(285,656,450,68);bg.setLineDash([]);
 for(const x of [285,735])for(const y of [656,724])star(bg,x,y,6,'#735a91');
}
scenery();
let actor,goal,serial=0,tick=0,scripted=false,paused=false,action,last,bankTime=0;

let overlay,recital,lastPalm=null;
function look(x){
 if(!actor.turn&&charts[actor.pose.facing]?.overlay){
   overlay.look(x);$('look').value=String(Math.round(100*overlay.target));
 }
}
function wave(){
 if(actor.turn||!interaction.wave.includes(actor.pose.facing))return;
 overlay.greet();
}
function fadeLayers(){
 overlay.release();$('look').value='0';
}
const blendShow=new Map([
 [3,()=>look(-.92)],[6,wave],[16,()=>move(513,724)],[29,()=>look(.96)],
 [52,()=>touch(598,320)],[76,()=>look(-.65)],[105,()=>look(0)],
 [111,()=>move(515,656)],[112,wave],[121,()=>look(.94)],[151,()=>look(-1)],
 [180,()=>look(0)],[198,()=>move(285,700)],[212,()=>look(-1)],
 [232,()=>look(.9)],[251,()=>touch(actor.pose.rootOffset[0]-74,309)],
 [273,()=>look(-1)],[314,()=>look(.95)],[340,()=>look(0)],[381,()=>direct('front')]
]);
function frontPose(p,feet){
 const m=mapped(p,'front'),chart=charts.front.overlay;
 const stride={feet,active:true,drive:p.envelope,swingArm:p.arm,weight:p.weight};
 const prev=(goal?Math.sign(goal[0]-p.rootOffset[0]):0)*.6*p.envelope;
 const gx=response.active||release?m.gaze:m.gaze+prev*(1-Math.abs(m.gaze)/.94);
 const pose={...neutral,smile:m.smile,gx,head:p.arm*.033+m.roll,stride,raise:m.raise||0,wave:m.wave||0};
 if(desktop()&&!test&&!scripted&&!p.turn){
   // Keep planted soles out of the idle deformation. Touch, wave and
   // committed strides own the conflicting channels.
   const a=presence.pose;
   const gain=Math.max(0,1-Math.max(p.envelope,pose.raise));
   pose.breath=a.breath*gain;
   pose.lean=a.lean*gain;
   if(!response.active&&!release){
     pose.gx+=a.gx*gain*(1-Math.abs(gx));
     pose.gy=a.gy*gain;
     pose.head+=a.tilt*gain*(1-Math.abs(pose.head));
   }
 }
 if(pose.raise){
   const {hull,plane}=chart;
   const distance=amount=>{
     const q=solve(link.arms.skeleton.L,'L',{...pose,raise:amount,lean:.68*pose.lean+.28*stride.weight},stride);
     return clearance(hull,q.palm,plane);
   };
   const want=pose.raise;
   pose.raise=constrain(want,distance);
   lastPalm={want,amount:pose.raise,raw:distance(want),margin:distance(pose.raise)};
 }
 return pose;
}
function reset(){
 overlay=new Overlay();recital=false;$('look').value='0';
 clearTouch();tour=false;
 actor=new TurnWalker(binding,home);
 if(!actor.views.left||!actor.views.right)throw Error('步态绑定缺项');
 goal=null;tick=0;scripted=false;paused=false;action='等待点选';serial++;last=null;bankTime=0;
}
function move(x,y){
 cancelTouch();
 goal=[Math.round(Math.min(east,Math.max(west,x))),Math.round(Math.min(south,Math.max(north,y)))];
 // Choose direction at the next committed footprint, including a pending stop.
 const gait=actor.gait;
 const dx=goal[0]-(gait.segment?.next??gait.anchor)[0];
 const samePoint=goal.every((v,i)=>v===(gait.segment?.next??gait.anchor)[i]);
 const view=samePoint?gait.profile.facing:dx<0?'left':dx<12?'front':'right';
 if(view!==gait.profile.facing)fadeLayers();
 serial++;
 actor.go(goal,view,serial);
 action=samePoint?'保持落点':view==='front'?'正面小步':view==='left'?'向左移动':'向右移动';
}
function direct(view){
 fadeLayers();
 cancelTouch();goal=null;serial++;
 if(!actor.face(view,serial))throw Error('未绑定方向 '+view);
 action={front:'回正',right:'向右转',left:'切至左侧'}[view];
}
function stop(){
 fadeLayers();
 cancelTouch();action='刹停';goal=null;serial++;actor.stop(serial);
}
const script=new Map([[8,()=>move(285,712)],[58,stop],[88,()=>move(285,676)],
 [121,()=>move(735,696)],[231,()=>move(300,675)],[420,()=>direct('front')]]);
function advance(){
 if(paused)return;
 tick++;
 if(scripted)(recital?blendShow:tour?showcase:script).get(tick)?.();
 respond();
 overlay.step();
 // Give the outgoing view a neutral frame before switching art.
 const switching=actor.intent&&actor.intent.view!==actor.gait.profile.facing;
 if(switching&&overlay.running)fadeLayers();
 if((!release&&!(switching&&overlay.running))||actor.gait.active)actor.step();
 if(tick>=(recital?396:tour?338:440))scripted=false;
}
// Geometry remains in TurnWalker. At the left handoff display only verified
// neutral endpoints, including their own sole markers and shadows.
function visiblePose(p){
 if(p.turn?.side!=='left')return p;
 const toLeft=p.turn.route==='out', crossed=p.turn.frame>=4;
 const facing=toLeft===crossed?'left':'front';
 const stance=facing==='left'?binding.left.gait:binding.front;
 const feet=p.feet.map(({side})=>({side,lift:0,contact:'support',local:[0,0],
    world:stance.soles[side].map((v,i)=>v+p.rootOffset[i])}));
 return {facing,feet,rootOffset:p.rootOffset,movement:'idle',envelope:0,arm:0,weight:0};
}
const zero={gaze:0,head:0,breath:0,blink:0};
let response,aim,pending,mark,tour,notice,release;
function cancelTouch(){
 const from=aim,fade=response.active||release;
 clearTouch();
 if(fade){aim=from;release={from,ticks:6}}
}
function clearTouch(){
 release=null;response=new Attention();aim=zero;pending=null;mark=null;notice='';
}
function touch(x,y){
 const p=actor.pose;
 if(p.turn||!interaction.touch.includes(p.facing)||!charts[p.facing]){
   notice='该视图未绑定轻触';return;
 }
 notice='';
 const previous=pending;
 pending=previous??(interaction.resumeWalk&&actor.active&&goal?[...goal]:null);
 if(actor.active){
   serial++;actor.stop(serial);
 }
 mark=[x-p.rootOffset[0],y-p.rootOffset[1]];
 release=null;response.point(Math.max(-1,Math.min(1,mark[0]/layout.reach)),true,aim);
 action='轻触';
}
function respond(){
 if(release){
   const u=--release.ticks/6,k=u*u*(3-2*u);
   aim=Object.fromEntries(Object.entries(release.from).map(([name,v])=>[name,v*k]));
   if(!u)release=null;
   return;
 }
 if(!response.active)return;
 aim=response.advance(1/30,zero);
 if(!response.active){
   const target=pending;
   if(target)move(...target);
   else {clearTouch();action='站定'}
 }
}
function mapped(p,key,att=aim,overlayOn=true){
 const chart=charts[key];
 const input=signals(p,chart?.scale,att);

 const base=bind(input,chart);
 if(!overlayOn||!chart?.overlay||p.turn)return base;
 const layer=overlay.pose;
 if(!layer.focus&&!layer.raise)return base;
 return mixPose(base,layer,chart.overlay);
}
function upperDrive(p){
 const m=mapped(p,p.facing==='left'?'left':null,zero,false);
 return [m.arm,m.chest,m.head,m.roll];
}
const showcase=new Map([
 [4,()=>touch(405,305)],[26,()=>touch(625,300)],
 [85,()=>move(285,704)],[120,()=>touch(actor.pose.rootOffset[0]-68,274)],
 [238,stop],[261,()=>direct('front')],[280,()=>touch(actor.pose.rootOffset[0],342)]
]);

function person(p,{rig,leftDraw,bank,ink,ctx,paint,stage}){
 lastPalm=null;
 ink.clearRect(0,0,W,H);
 const [x,y]=p.rootOffset;
 if(p.turn){
   const t=p.turn;ink.drawImage(bank[t.route==='out'?'out':'in'][t.frame],x-layout.right[0],y-layout.right[1]);
 }else if(p.facing==='left'){
   const sx=Math.round(x),sy=Math.round(y);
   const [l,r]=p.feet.map(f=>f.local.map(d=>d*2));
   const drive=upperDrive(p);
   const m=mapped(p,'left');
   const img=leftDraw(l,r,[2*(x-sx),2*(y-sy)],0,drive,[m.head-drive[2],m.roll-drive[3]],true);

   ink.drawImage(img,sx-layout.left[0],sy-layout.left[1],...layout.left.slice(2));
 }else if(p.facing==='right'){
   const foot={};
   for(const f of p.feet)foot[f.side==='left'?'L':'R']={x:x+f.local[0],y:y+f.local[1],lift:f.lift};
   ink.drawImage(sideDraw({x,y,foot,drive:p.arm}),Math.round(x)-layout.right[0],Math.round(y)-layout.right[1],...layout.right.slice(2));
 }else{
   const sx=Math.round(x*2)/2,sy=Math.round(y*2)/2,feet={};
   for(const f of p.feet)feet[f.side==='left'?'L':'R']={dx:2*(f.local[0]+x-sx),dy:2*(f.local[1]+y-sy),lift:2*f.lift};
   rig.render(frontPose(p,feet));
   if(lastPalm)lastPalm.matrix=rig.arms.bones.L.palm;
   ink.drawImage(stage,sx-layout.front[0],sy-layout.front[1],...layout.front.slice(2));
 }
 ctx.clearRect(0,0,...space.size);
 ctx.save();
 ctx.translate(...space.origin);
 ctx.scale(space.scale,space.scale);
 if(!single())ctx.drawImage(sky,0,0);
 if(desktop()){
   ctx.save();ctx.translate(home[0]-x,home[1]-y);
 }
 if(goal&&!desktop()){
   ctx.strokeStyle='#764c87';ctx.lineWidth=2;ctx.beginPath();ctx.ellipse(...goal,35,12,0,0,Math.PI*2);ctx.stroke();
   star(ctx,...goal,12,'#764c87');
 }
 for(const f of p.feet)oval(ctx,f.world[0],f.world[1]+f.lift,43,6,'#43326130');
 ctx.drawImage(paint,0,0);
 if(mark&&response.active){
   const t=Math.min(1,response.age/.65);
   ctx.save();ctx.translate(x+mark[0],y+mark[1]);
   ctx.globalAlpha=(1-t)*.95;ctx.strokeStyle='#fff8e5';ctx.lineWidth=3;
   ctx.beginPath();ctx.arc(0,0,12+56*t,0,Math.PI*2);ctx.stroke();
   for(let i=0;i<5;i++){
     ctx.rotate(Math.PI*.4);star(ctx,0,-30-59*t,12,'#fff4a4');
   }
   ctx.restore();
 }
 if(desktop())ctx.restore();
 ctx.restore();
}
const status=p=>p.turn?.side==='left'?'切换视图':p.turn?(p.turn.route==='back'?'转回正面':p.turn.side==='right'?'向右转身':'向左转身'):
 ({start:'起步',walk:'行走',brake:'收脚',idle:'站定'})[p.movement];
const support=p=>p.feet.every(f=>!f.lift)?'双脚支撑':p.feet[0].lift?'右脚支撑':'左脚支撑';

const running=()=>scripted||overlay.running||response.active||release||actor.active;
function render(){
 const started=performance.now();
 const p=actor.pose,shown=visiblePose(p);
 for(const view of views){
  if(single()&&view.ctx.canvas.id==='before')continue;
  person(shown,view);
 }
 $('status').textContent=(paused?'暂停 · ':'')+status(p);
 $('support').textContent=support(shown);
 $('direction').textContent=p.turn?.side==='left'?'左侧端点切换':p.turn?'右转画键 '+p.turn.frame+' / 42':
   {front:'正面',right:'右侧',left:'左侧'}[p.facing];
 $('feedback').textContent=notice||(response.active?(pending?'轻触回应中 · 稍后续走':'轻触回应中'):
   p.turn||!interaction.touch.includes(p.facing)?'此视角未绑定轻触':lastPalm?'招手 · 抬手 '+Math.round(lastPalm.amount*100)+'%':desktop()?'点角色轻触 · 拖动放置':'点角色轻触，点空地行走');
 $('wave').disabled=!!p.turn||!interaction.wave.includes(p.facing);
 $('touch').disabled=!!p.turn||!interaction.touch.includes(p.facing);
 $('look').disabled=!!p.turn||!charts[p.facing]?.overlay;
 $('pause').textContent=paused?'继续':'暂停';
 $('frame').textContent='F '+String(tick).padStart(3,'0');
 $('cue').textContent=scripted?(recital?'招手与注视':tour?'触碰与续走':'行走与转身'):action;
 for(const id of ['demo','blend','tour'])$(id).ariaPressed=String(scripted&&id===(recital?'blend':tour?'tour':'demo'));
 if(desktop()){
   $('tray').querySelector('[data-action=wave]').disabled=$('wave').disabled;
   $('tray').querySelector('[data-action=touch]').disabled=$('touch').disabled;
   $('tray').querySelector('[data-action=pause]').textContent=$('pause').textContent;
   const {ctx,paint}=views[1],root=shown.rootOffset;
   const frame=desktopFrame(ctx.canvas,paint,space.frame(root,home.map((v,i)=>v-root[i])),interaction.hitAlpha,rebase);
   if(frame){
     notify(frame);rebase=false;frameCount++;
     cadence.presented(started,presence.pose);
   }
 }
}
function pause(value){
 paused=value;bankTime=0;last=null;render();
}
function input(fn){
 manual();scripted=false;notice='';paused=false;last=null;fn();render();
}
function setup(){
 if(native){
   document.body.classList.add('native');
   configureTray();
   $('west').onclick=()=>{dismiss();input(()=>stroll(-1))};
   $('east').onclick=()=>{dismiss();input(()=>stroll(1))};
   $('auto').onclick=()=>{
     idle.enabled=!idle.enabled;
     $('auto').ariaPressed=String(idle.enabled);
     $('auto').textContent=idle.enabled?'自主开':'自主关';
     if(!idle.enabled&&idle.current)input(stop);
     else manual();
   };
   window.petInput=(kind,u,v)=>{
     if(kind==='edge'){edge=u;return}
     if(!desktop())return;
     if(kind==='near'){
       if(!paused&&!held&&idle.enabled)presence.point(performance.now(),u,v);
       return;
     }
     if(kind==='far'){presence.leave();return}
     if(['ink','bar','outside'].includes(kind)){
       if(!held)tray.pointer(kind,performance.now());
       return;
     }
     if(kind==='menu'){
       if(held)return;
       if(tray.mode==='hidden'){tray.show(performance.now());syncTray()}
       else dismiss();
       return;
     }
     presence.leave();held=kind==='hold';last=null;bankTime=0;
     if(held){dismiss();return}
     if(kind==='drop'){rebase=true;idle.bias=0;input(reset)}
     if(kind==='tap')input(()=>touch(...space.tap([u,v],actor.pose.rootOffset)));
   };
   window.petState=()=>({focus:space.unit(layout.focus),walkPoint:space.unit([west*.3,home[1]]),detail:presence.pose,tray:tray.mode,lastIdle,edge,idleCount,frameCount,held,tick,paused,auto:idle.enabled,idle:idle.current,
     busy:!!running(),touch:response.active,root:actor.pose.rootOffset,action,view:actor.pose.facing});
   window.addEventListener('resize',()=>{if(desktop())render()});
 }
 reset();render();
 for(const {ctx,ink} of views){
  const c=ctx.canvas;
  c.onclick=e=>input(()=>{
    const rect=c.getBoundingClientRect();
    const uv=[(e.clientX-rect.left)/rect.width,(e.clientY-rect.top)/rect.height];
    const [x,y]=desktop()?space.tap(uv,actor.pose.rootOffset):space.local(uv);
    if(x<0||y<0||x>=W||y>=H)return;
    if(desktop()&&e.isTrusted)return;
    if(ink.getImageData(Math.floor(x),Math.floor(y),1,1).data[3]>=interaction.hitAlpha)touch(x,y);
    else move(x,y);
  });
  c.onkeydown=e=>{
   if(e.key===' '){pause(!paused);e.preventDefault();return}
   const d={ArrowLeft:[-48,0],ArrowRight:[48,0],ArrowUp:[0,-12],ArrowDown:[0,12]}[e.key];
   if(d){e.preventDefault();input(()=>move(...(goal||actor.gait.anchor).map((v,i)=>v+d[i])))}
  };
 }
 for(const id of ['left','right','front'])$(id).onclick=()=>input(()=>direct(id));
 $('stop').onclick=()=>input(stop);
 $('reset').onclick=()=>{rebase=true;input(reset)};
 $('pause').onclick=()=>pause(!paused);
 $('next').onclick=()=>{paused=false;advance();pause(true)};
 $('look').oninput=()=>input(()=>look(Number($('look').value)/100));
 $('wave').onclick=()=>input(wave);
 $('touch').onclick=()=>input(()=>touch(actor.pose.rootOffset[0]+(actor.pose.facing==='left'?-65:65),320));
 for(const id of ['demo','tour','blend'])$(id).onclick=()=>{
  manual();rebase=true;reset();scripted=true;recital=id==='blend';tour=id==='tour';render();
 };
 $('compare').onclick=()=>{
  if(native){dismiss();tray.pointer('outside',performance.now())}
  manual();rebase=true;const solo=$('pair').classList.toggle('solo');
  $('compare').textContent=solo?'双屏对照':offline?'桌宠模式':'仅看修改版';
  if(offline){
   document.body.classList.toggle('compact',solo);
   notify({kind:'layout',solo});
   render();
  }
 };
 $('versions').onchange=()=>{
  const url=new URL(location.href);
  url.searchParams.set('revision',$('versions').value);
  location.assign(url);
 };
 document.addEventListener('visibilitychange',()=>{
  if(native){presence.leave();dismiss();last=null;manual()}
  else if(document.hidden)pause(true);
 });
 function loop(now){
  const refresh=detail(now);
  anticipate(now);
  if(!held&&!paused&&running()){
   bankTime+=Math.min(100,now-(last??now))*Number($('speed').value)*.03;
   if(bankTime>=1){while(bankTime>=1){advance();bankTime--}render()}
  }else if(refresh)render();
  last=now;requestAnimationFrame(loop);
 }
 if(test)window.probe={advance,render,views,move,touch,read:()=>({tick,paused,visible:visiblePose(actor.pose),goal,
   pose:actor.pose,releasing:!!release,motion:mapped(actor.pose,actor.pose.facing),
   active:actor.active,pending,response:response.active,raise:overlay.pose.raise,margin:lastPalm?.margin,aim})};
 else requestAnimationFrame(loop);
 $('controls').disabled=false;
 $('pair').dataset.ready='true';
}
async function get(url){
 const r=await fetch(url);
 const data=await r.json();
 if(!r.ok)throw Error(data.error||'无法加载舞台');
 return data;
}
async function image(url){
 const img=new Image();img.src=url;await img.decode();return img;
}
async function load(){
 if(!/^[0-9a-f]{24}$/.test(key)||!/^[0-9a-f]{64}$/.test(revision))throw Error('请从模型编辑中打开已保存的版本');
 const back='/editor?'+new URLSearchParams({model:key,revision});
 $('edit').href=back;
 const info=await get('/stage-info');
 if(info?.base.slice(0,24)!==key)throw Error('该模型未绑定动作包');
 const list=await get('/model-edit/'+key+'/versions');
 for(const item of list){
  const option=new Option(item.name+'  ·  '+item.id.slice(0,7),item.id);
  if(item.layers?.some(k=>!info.slots.includes(k))){
   option.disabled=true;option.textContent+='（未绑定）';
  }
  $('versions').add(option);
 }
 $('versions').value=revision;
 const endpoint='/stage-data/'+key+'/';
 const variant=await get(endpoint+revision);
 if(variant.revision!==revision||variant.base!==info.base)throw Error('版本校验失败');
 $('loading').textContent='正在准备行走与转身画面…';
 $('package').href=endpoint+revision+'.avatar';
 $('package').hidden=false;
 await mount(await get(endpoint+'rig'),variant);
 $('edit').href=back+'&part='+encodeURIComponent(variant.selected);
}
async function mount(source,variant){
 space=stageSpace(layout,source.stageCanvas);
 ({charts,link,tracks:binding}=source);
 $('title').textContent=variant.name;
 $('parts').textContent=Object.keys(variant.textures).join(' · ');
 sideDraw=await sideRig(source.right);
 const bank={};
 for(const [route,urls] of Object.entries(source.bank))bank[route]=await Promise.all(urls.map(image));
 for(const id of ['before','after']){
  const canvas=$(id);
  [canvas.width,canvas.height]=space.size;
  canvas.style.setProperty('--ratio',canvas.width/canvas.height);
  const edited=id==='after',stage=surface(...source.model.recipe.canvas.size),paint=surface(W,H);
  const model=edited?{...source.model,textures:{...source.model.textures,...variant.textures}}:source.model;
  const rig=await new SurfaceRig(stage,model,source.profile,link).load();
  const alt=edited?variant.views:{};
  const leftDraw=await leftRig({...source.left,original:alt.left??source.left.original},charts.left);
  const keys={};
  for(const [route,rows] of Object.entries(bank)){
   keys[route]=await Promise.all(rows.map((im,i)=>alt[route+i]?image(alt[route+i]):im));
  }
  views.push({rig,leftDraw,bank:keys,stage,paint,ink:paint.getContext('2d'),ctx:$(id).getContext('2d')});
 }
 setup();
 $('loading').hidden=true;
}

function failed(error){
 $('loading').hidden=false;
 $('loading').textContent=error.message||'载入失败';
 notify({kind:'failed',reason:$('loading').textContent});
}
async function openPlayer(data){
 const {rig,variant}=validatePackage(data,'c03-stage-v1');
 interaction=data.interaction;
 $('loading').textContent='正在准备模型与动作…';
 if(native){
  $('pair').classList.add('solo');
  document.body.classList.add('compact');
 }
 $('compare').textContent=single()?'双屏对照':'桌宠模式';
 await mount(rig,variant);
 $('pair').dataset.revision=variant.revision;
 $('identity').textContent=variant.name+' · '+variant.revision.slice(0,7);
 notify({kind:'ready',revision:variant.revision,name:variant.name});
 if(native){idle.defer(performance.now());rebase=true;render()}
}
if(!offline)load().catch(failed);
else if(native){
 // Only the signed host supplies text chunks, after checking the file hash.
 const chunks=[];
 window.acceptChunk=(chunk,final)=>{
  chunks.push(chunk);
  if(final){
   const text=chunks.join('');chunks.length=0;
   try{openPlayer(JSON.parse(text)).catch(failed)}catch(error){failed(error)}
  }
 };
 $('open').onclick=()=>notify({kind:'open'});
 notify({kind:'request'});
}else{
 $('open').onclick=()=>views.length?location.reload():$('file').click();
 $('file').onchange=async()=>{
  const file=$('file').files[0];if(!file)return;
  $('file').value='';$('open').disabled=true;
  try{
   await openPlayer(await unpack(file,'c03-stage-v1'));$('open').textContent='重新加载';
  }catch(error){failed(error)}finally{$('open').disabled=false}
 };
}
