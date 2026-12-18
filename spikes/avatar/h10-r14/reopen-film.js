async start=>{
 const a=yaw,{body}=a,l=body.live,sim=l.create(93)
 a.pause();a.setMode('N');a.rig.clear();a.hair.clear();body.prop='P02'
 sim.event('study')
 sim.advance(0)
 const at=k=>(start+2*k)/120
 sim.advance(at(0))
 for(let k=-28;k<0;k++){
  const h=l.head(sim.sample(at(k)))
  a.rig.advance(h,1000/60);a.hair.advance(h,1000/60,dt=>sim.sample(at(k-1)+dt))
 }
 const canvas=document.createElement('canvas')
 canvas.width=1200;canvas.height=1696
 const c=canvas.getContext('2d',{alpha:false}),rows=[]
 const paper=c.createRadialGradient(605,620,90,605,620,1140)
 paper.addColorStop(0,'#fffdf2');paper.addColorStop(1,'#dfd9f1')
 const text=(s,x,color,font)=>{c.fillStyle=color;c.font=font;c.fillText(s,x,1661)}
 const labels={finish:'离开书页',fold:'合上书本',hold:'转腕托书',listen:'抬眼倾听',lower:'看向书脊',unfold:'重新开书',align:'扶稳书页'}
 const cursor=m=>[m.line,m.index,m.u,m.fix,m.action,m.remaining]
 let mark
 for(let i=0;i<1080;i++){
  if(i===90){
   sim.advance(at(i));mark=cursor(sim.state().bookmark)
   if(!sim.event('finish'))throw Error('finish')
  }
  if(i===540){
   sim.advance(at(i))
   if(!sim.event('reopen'))throw Error('reopen')
  }
  const v=sim.advance(at(i)),h=l.head(v),s=sim.state(),z=s.closure
  body.prop=v.close>=5.5?'P03':'P02'
  if(!body.stance(v)||!body.clothAt(v)||s.tick!==start+i*2)throw Error('pose')
  a.rig.advance(h,1000/60);a.hair.advance(h,1000/60,dt=>sim.sample(at(i-1)+dt))
  a.gpu.draw(h);body.draw(v,at(i),true,'follow')
  c.fillStyle=paper;c.fillRect(0,0,1200,1600);c.drawImage(body.canvas,0,0)
  if(body.gl.getError())throw Error('GL')
  const m=s.bookmark
  const stage=z?labels[z.stage]:m.mode==='seek'?'找回刚才那一行':i<90?'静静阅读':'从原处接读'
  const color='#efc685'
  c.fillStyle='#252131';c.fillRect(0,1600,1200,96)
  c.fillStyle=color;c.fillRect(0,1600,1200*i/1079,4)
  text('R14',44,color,'bold 32px Menlo')
  text(stage,164,'#fff6df','38px PingFang SC')
  text('第 '+((m?.line??mark[0])+1)+' 行',830,'#c9bfd6','29px Songti SC')
  text((i/60).toFixed(2)+' s',1044,'#c9bfd6','25px Menlo')
  rows.push({i,tick:s.tick,stage,pose:body.prop,close:v.close,mark:m?cursor(m):mark,mode:m?.mode})
  await writeFrame(canvas.toDataURL('image/jpeg',.985).split(',')[1])
 }
 sim.retire()
 return rows
}
