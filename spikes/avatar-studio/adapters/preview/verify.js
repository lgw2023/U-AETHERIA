// Exercise the application in its own web content. No screen capture APIs.
const $=id=>document.getElementById(id);
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const check=(value,msg)=>{if(!value)throw Error(msg)};
const solo=()=>$('pair').classList.contains('solo');
const id=$('pair').dataset.revision;
check(solo(),'initial layout');
const tap=key=>$(key).click();
const step=n=>{for(let i=0;i<n;i++)probe.advance();probe.render()};
const state=()=>probe.read();
tap('wave');step(24);check(state().raise>0,'wave');
const clear=$('after').getContext('2d').getImageData(0,0,1,1).data[3];
check(clear===0,'transparent');
tap('compare');await wait(150);
check(!solo()&&innerWidth>720,'comparison layout');
const samples=[];
for(const [kind,frames] of [['demo',[28,105,152,160,213,266,267,268,465]],['blend',[25,56,103,185,260,396]],['tour',[9,120,131,198,338]]]){
 tap(kind);
 let last=0;
 for(const n of frames){
  step(n-last);last=n;
  const [a,b]=probe.views.map(v=>v.ink.getImageData(0,0,v.paint.width,v.paint.height).data);
  let alpha=0,rgb=0,lower=0,solid=0;
  const p=state().visible;
  for(let k=0;k<a.length;k+=4){
   if(a[k+3]>128)solid++;
   if(a[k+3]!==b[k+3])alpha++;
   if(a[k]!==b[k]||a[k+1]!==b[k+1]||a[k+2]!==b[k+2]){
    rgb++;
    if(Math.floor(k/(4*probe.views[0].paint.width))>=p.rootOffset[1]-350)lower++;
   }
  }
  check(solid>45000&&alpha===0&&lower===0,kind+n+' coverage');
  if(!p.turn)check(p.facing==='right'?rgb===0:rgb>0,kind+n+' registration');
  samples.push({kind,n,alpha,rgb,lower,solid,view:p.turn?p.turn.route+p.turn.frame:p.facing});
  if(kind==='tour'&&n===131)check(state().response&&state().pending,'interrupt');
 }
}
tap('reset');probe.move(285,690);step(40);
probe.touch(325,310);check(state().response&&state().pending,'touch');
step(360);check(!state().active&&!state().response&&state().visible.rootOffset[0]===285,'resume');
tap('reset');tap('blend');step(27);
if(compact){tap('compare');await wait(180);check(solo()&&innerWidth<600,'compact layout')}
return {revision:id,name:$('identity').textContent,samples,clear,solo:solo(),resume:true};
