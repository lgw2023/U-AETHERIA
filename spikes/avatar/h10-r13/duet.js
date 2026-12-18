async ([n,interact])=>{
 const a=yaw,{body}=a
 a.pause();a.setMode('N');a.rig.clear();a.hair.clear();body.prop='P02'
 const out=document.createElement('canvas'),book=document.createElement('canvas')
 out.width=1920;out.height=960;book.width=1650;book.height=1020
 const c=out.getContext('2d'),art=atlasRenderer(book)
 const sim=Lab.create(),control=reference.create(),rows=[],errors=[]
 for(const run of [sim,control])run.until(s=>s.active)
 const txt=(x,y,label,size,color='#f8e8cc',font='PingFang SC')=>{
  c.font=size+'px '+font;c.fillStyle=color;c.fillText(label,x,y)
 }
 const glow=c.createRadialGradient(444,453,70,444,453,615)
 glow.addColorStop(0,'#fffbec');glow.addColorStop(1,'#ded6f3')
 const night=c.createRadialGradient(1380,496,30,1380,496,650)
 night.addColorStop(0,'#403448');night.addColorStop(1,'#191724')
 const phases={lead:'看向纸角',support:'左手托书',reach:'抬腕',pinch:'夹页',lift:'捻起纸角',sweep:'指腹托送',release:'过脊松手',return:'回腕',dock:'缓落',land:'落页',settle:'持稳',read:'接着读'}
 for(let k=-28;k<0;k++){
  const v=body.live.head(sim.at(k/60))
  a.rig.advance(v,1000/60);a.hair.advance(v,1000/60,dt=>sim.at((k-1)/60+dt))
 }
 const hit=Math.round(Lab.times.sweep*60)
 for(let i=0;i<n;i++){
  for(const run of [sim,control]){
   if(i)run.step(2)
   if(interact&&(i===hit||i===hit+108))run.event('call')
  }
  const s=sim.view(),m=s.mark,pose=sim.pose(),v=body.live.head(pose),ref=control.status()
  if(!body.stance(pose)||!body.clothAt(pose))throw Error('unbound carrier')
  const same=s.tick===ref.tick&&s.count===ref.count&&pose.every((x,j)=>x===ref.vector[j])
  if(!same)throw Error('drift '+i)
  rows.push({same,tick:s.tick,line:m.line,mode:m.mode,phase:s.shape.g.phase,head:v,active:s.active})
  a.rig.advance(v,1000/60);a.hair.advance(v,1000/60,dt=>sim.at(-1/60+dt))
  a.gpu.draw(v);body.draw(pose,s.elapsed/120,true,'follow')
  art.render(s)
  c.fillStyle=night;c.fillRect(0,0,1920,960)
  c.save();c.beginPath();c.roundRect(48,48,832,864,20);c.clip()
  c.fillStyle=glow;c.fillRect(48,48,832,864)
  c.drawImage(body.canvas,200,0,832,864,48,48,832,864)
  c.restore()
  const mint='#94dfce',pale='#bfb8ce'
  txt(955,103,'栖 光    /    '+(interact?'呼 唤 与 接 读':'星 图 手 记'),35,'#f3d7a1','Songti SC')
  txt(1668,100,'H10   ·   R13',22,pale,'Menlo')
  txt(955,187,m.mode==='listen'?'抬眼倾听':m.mode==='seek'?'找回落点':s.active?phases[s.shape.g.phase]:'接着读',36)
  txt(1596,186,'第 '+(1+Math.floor(m.line/9))+' 页    /    第 '+(1+m.line%9)+' 行',23,mint)
  c.save();c.shadowBlur=26;c.shadowOffsetY=20;c.shadowColor='#0c0918'
  c.drawImage(book,896,186,1000,618.18);c.restore()
  c.fillStyle='#554662';c.fillRect(955,793,894,4)
  c.fillStyle=mint;c.fillRect(955,793,894*Math.min(1,s.tick/(120*Lab.times.read)),4)
  txt(955,847,'角色视线与纸页同步    /    手部独立试验',21,pale)
  txt(955,895,'60 FPS    1×     '+(i/60).toFixed(2)+' s',20,pale,'Menlo')
  txt(1596,895,interact?'已呼唤 '+m.calls+' 次':'无呼唤',20,mint)
  if(body.gl.getError()||a.gpu.gl.getError())throw Error('GL')
  await writeDuet(out.toDataURL('image/jpeg',.98).split(',')[1])
 }
 art.destroy()
 const end=sim.status()
 return {rows,errors,log:sim.log,end:end.mark.mode,count:end.count,calls:end.mark.calls}
}
