'use strict'
const $=id=>document.getElementById(id)
const phases={
 lead:['先看纸角','留住最后一个落点，视线先移向右上角。'],
 support:['左手接重','书封保持在托手上，右手逐渐卸力。'],
 reach:['松握与抬腕','腕、掌和内袖一起绕向外侧，先从封角上方接近。'],
 pinch:['两指夹页','拇指与食指从纸的两面靠近，留出纸厚。'],
 lift:['轻捻纸角','页缘领先，装订线不离开书脊。'],
 sweep:['指腹托送','拇指让开上缘，食指沿页缘滑向装订线。'],
 release:['过脊松手','上下两角都已越过中面，食指离开纸页。'],
 return:['收手与制动','手腕回封，纸页减速。落定之前书签留在原行。'],
 land:['落页寻行','只推进一次书签。视线回到新页第一行。'],
 dock:['缓落','收住最后一段速度，纸面逐渐贴合页堆。'],
 settle:['重新分担重量','两手恢复持书，接上先前的阅读节奏。'],
 read:['接着读','第一处注视保留完整时长，随后继续扫行。']
}
const renderer=leafRenderer($('scene')),guide=$('guide').getContext('2d'),cross=$('cross').getContext('2d')
const on=id=>$(id).getAttribute('aria-pressed')==='true'
const end=Math.round(Lab.times.read*120)
$('time').max=end
let atlas
let sim,frameId=0,running=false,last=0,budget=0,current,ended=false
const label=(id,text)=>{if($(id).textContent!==text)$(id).textContent=text}
function dot(ctx,p,r,color,fill=false){
 ctx.beginPath();ctx.arc(p[0],p[1],r,0,Math.PI*2);ctx.lineWidth=2
 if(fill){ctx.fillStyle=color;ctx.fill()}else{ctx.strokeStyle=color;ctx.stroke()}
}
function path(ctx,p,color,width=2){
 ctx.beginPath();ctx.moveTo(...p[0]);p.slice(1).forEach(q=>ctx.lineTo(...q))
 ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()
}
function drawSection(s){
 const xy=([x,,z])=>[330+2.14*x,315-2.05*z]
 cross.clearRect(0,0,660,340)
 path(cross,[[330,15],[330,332]],'#484554')
 path(cross,[[54,245],[330,315],[606,245]],'#756582',11)
 path(cross,s.page.foot.mid.map(xy),'#64b7bb',4)
 path(cross,s.page.mid.map(xy),'#f2d39f',5)
 dot(cross,[330,315],9,'#fff1d4',true)
 if(s.g.push===1){
  s.localPads.forEach((p,i)=>(i||s.g.grip===1)&&dot(cross,xy(p),7.5,i?'#fa8e99':'#aba4fc',true))
 }
}
function drawMarks(s,m){
 guide.clearRect(0,0,962,788)
 if(!on('marks'))return
 const screen=renderer.screen
 guide.setLineDash([7,8])
 path(guide,[s.shoulder,s.elbow,s.sleeve,s.cuff,s.wrist,s.palm].map(screen),'#d4bddeaa')
 path(guide,s.book.spine.map(screen),'#ffe7ba9c')
 guide.setLineDash([])
 for(const p of [s.shoulder,s.elbow,s.cuff,s.wrist])dot(guide,screen(p),10,'#f4dbc7')
 const t=s.g.lead*(1-s.g.recover)
 if(m.mode!=='listen'){
  const seek=m.mode==="seek"?Lab.ease(m.age/72):1
  const [x,y]=screen(Lab.mix([m.px,m.py],s.gaze,t*seek))
  path(guide,[[x-14,y],[x+14,y]],'#78e2e7',3)
  path(guide,[[x,y-14],[x,y+14]],'#78e2e7',3)
 }
 s.pads.forEach((p,i)=>dot(guide,screen(p),on('zoom')?29:11,i?'#ff97aa':'#beb5fa'))
}
function draw(){
 if(ended)return
 current=sim.view()
 const {shape:s,mark:m,tick,count,active,blocked,policy,reversing}=current
 const done=!active&&count>0
 const key=done?'read':s.g.phase
 if(on('inside')){
  atlas??=atlasRenderer($('atlas'))
  atlas.render(current)
 }else{
  renderer.render(s,{covers:on('cover'),hand:on('hands'),detail:on('zoom')})
  drawMarks(s,m)
 }
 drawSection(s)
 label('index','P02  /  '+String(Object.keys(phases).indexOf(key)+1).padStart(2,'0'))
 label('phase',blocked?'已撤回':reversing?'撤回原位':phases[key][0])
 label('description',blocked?'书签仍在原位。只有重新发起才会再翻。':phases[key][1])
 label('section',s.page.corner[0]>0?'上角仍在右侧':s.page.foot.corner[0]>0?'上角先过脊':'下角也已过脊')
 label('degrees',(s.page.angles.at(-1)*180/Math.PI).toFixed(1)+'°')
 const l=Math.round(s.g.load[0]*100)
 label('left','画左 '+l+'%');label('right','画右 '+(100-l)+'%')
 $('balance').firstElementChild.style.width=l+'%'
 label('bookmark','第 '+(1+Math.floor(m.line/9))+' 页 · '+(1+m.line%9)+' 行')
 label('fix','落点 '+(1+m.index)+'　余 '+(m.remaining/120).toFixed(2)+' s　已翻 '+count+' 次')
 label('message',({listen:'听见第 '+m.calls+' 次呼唤',seek:'正在找回原行',read:active?'翻页中':blocked?'保留书签':'持续阅读'})[m.mode])
 label('stamp',running?'1×  /  120 Hz 解算':'暂停')
 $('time').value=Math.round(tick)
 label('elapsed',(tick/120).toFixed(2)+' / '+(end/120).toFixed(2)+' s')
 $('retry').hidden=!blocked
 $('cancel').disabled=!active||reversing
 for(const b of $('stages').children)b.setAttribute('aria-pressed',b.dataset.key===key)
}
function animate(now){
 if(!running||ended)return
 // A callback scheduled inside a click may carry an earlier refresh stamp.
 now=Math.max(now,last)
 budget+=(now-last)*.12;last=now
 const n=Math.floor(budget);budget-=n
 sim.step(n);draw()
 frameId=requestAnimationFrame(animate)
}
function play(value){
 cancelAnimationFrame(frameId)
 running=value;last=performance.now();budget=0
 sim.event(value?'play':'pause')
 label('play',value?'暂停':'播放')
 if(value)frameId=requestAnimationFrame(animate)
 draw()
}
function reset(tick=0){
 cancelAnimationFrame(frameId)
 sim?.event('exit')
 ended=false
 for(const id of ['call','play','time','pose','exit'])$(id).disabled=false
 sim=Lab.create({policy:$('policy').value})
 sim.until(s=>s.active)
 sim.step(tick);play(false)
}
function act(name){
 if(ended)return
 if(!running)play(true)
 sim.event(name)
 draw()
}
function stop(name){
 play(false);ended=true;sim.event(name)
 for(const id of ['call','play','time','pose','exit','cancel'])$(id).disabled=true
 $('retry').hidden=true
 label('phase',name==='pose'?'已离开 P02':'试验已结束')
 label('description','画面保留末次采样。原动作已销毁，重新阅读可开始新试验。')
 label('message','已取消自动接读')
}
for(const [key,t] of Object.entries(Lab.times)){
 const b=document.createElement('button')
 b.dataset.key=key;b.textContent=phases[key][0]
 b.onclick=()=>reset(Math.round(t*120))
 $('stages').append(b)
}
const caption=document.querySelector('figcaption'),legend=caption.textContent
$('inside').onclick=()=>{
 if(ended)return
 const enabled=!on('inside')
 $('inside').setAttribute('aria-pressed',enabled)
 for(const id of ['cover','hands','zoom','marks'])$(id).disabled=enabled
 for(const id of ['scene','guide'])$(id).style.visibility=enabled?'hidden':'visible'
 $('atlas').hidden=!enabled
 caption.textContent=enabled?'书内视角 · 星图为程序绘制，沿用同一时钟':legend
 draw()
}
for(const id of ['cover','hands','zoom','marks'])$(id).onclick=()=>{
 $(id).setAttribute('aria-pressed',!on(id));draw()
}
$('short').onclick=()=>{
 reset(Math.ceil((Lab.times.sweep+.22)*120))
 play(true)
 if(!sim.event('short'))throw Error('missed return window')
 draw()
}
$('time').oninput=e=>reset(+e.target.value)
$('policy').onchange=$('reset').onclick=()=>reset()
$('play').onclick=()=>play(!running)
for(const id of ['call','cancel','retry'])$(id).onclick=()=>act(id)
for(const id of ['pose','exit'])$(id).onclick=()=>stop(id)
document.addEventListener('visibilitychange',()=>{if(document.hidden&&!ended)play(false)})
window.addEventListener('pagehide',e=>{
 cancelAnimationFrame(frameId)
 if(!e.persisted){sim.event('exit');renderer.destroy();atlas?.destroy()}
})
reset()
window.labTest={reset,renderer,draw,get sample(){return current},get sim(){return sim}}
