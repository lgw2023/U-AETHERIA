async ([name,n,origin])=>{
 const a=yaw,{body}=a,l=body.live,sim=l.create(93)
 a.pause();a.setMode('N');a.rig.clear();a.hair.clear();body.prop='P02'
 sim.event('study')
 const old=name==='before',talk=name==='knock'
 const phase=old?null:(await import('./folio.mjs')).phase
 const labels={lead:'看向纸角',support:'左手托稳',reach:'抬腕',pinch:'夹页',lift:'捻起纸角',sweep:'指腹托送',release:'越脊松手',return:'回腕',dock:'缓落',land:'落页',settle:'持稳',read:'接着读'}
 let tick=0
 sim.advance(0)
 while(old?tick<origin:!sim.state().leaf.active){
  if(++tick>120*90)throw Error('page end')
  sim.advance(tick/120)
 }
 if(origin!==null&&tick!==origin)throw Error('start drift')
 const at=k=>(tick+k*2)/120
 for(let k=-28;k<0;k++){
  const v=l.head(sim.sample(at(k)))
  a.rig.advance(v,1000/60);a.hair.advance(v,1000/60,dt=>sim.sample(at(k-1)+dt))
 }
 const out=document.createElement('canvas')
 out.width=1200;out.height=1696
 const c=out.getContext('2d',{alpha:false}),rows=[]
 const paper=c.createRadialGradient(605,620,90,605,620,1140)
 paper.addColorStop(0,'#fffdf2');paper.addColorStop(1,'#dfd9f1')
 const marks=new Set([0,40,50,53,55,57,60,96,130,160,180,222,249,270,283,310,330,365,390,410,430,440,442,444,446,450,465,485,496,511,555,599])
 const text=(s,x,color,f)=>{c.fillStyle=color;c.font=f;c.fillText(s,x,1661)}
 for(let i=0;i<n;i++){
  const t=at(i),pose=sim.advance(t)
  if(talk&&(i===180||i===288))sim.event('recall')
  const v=l.head(pose),s=sim.state(),m=s.bookmark,z=s.leaf
  if(!body.stance(pose)||!body.clothAt(pose)||s.tick!==tick+i*2)throw Error('unbound frame '+i)
  a.rig.advance(v,1000/60);a.hair.advance(v,1000/60,dt=>sim.sample(at(i-1)+dt))
  a.gpu.draw(v);body.draw(pose,t,true,'follow')
  c.fillStyle=paper;c.fillRect(0,0,1200,1600)
  c.drawImage(body.canvas,0,0,1200,1600)
  if(body.gl.getError())throw Error('GL')
  const state=m.mode==='listen'?'抬眼倾听':m.mode==='seek'?'找回落点':z?.active?labels[phase(z.tick/120)]:old?'继续阅读':'接着读'
  c.fillStyle='#252131';c.fillRect(0,1600,1200,96)
  c.fillStyle=old?'#bfb5df':'#f2ca89';c.fillRect(0,1600,1200*i/(n-1),4)
  text(old?'R11':'R12',44,old?'#cbbde4':'#f2ca89','bold 32px Menlo')
  text(state,164,'#fff6df','38px PingFang SC')
  text('第 '+(m.line+1)+' 行',887,'#c9bfd6','29px PingFang SC')
  text((i/60).toFixed(2)+' s',1050,'#c9bfd6','25px Menlo')
  rows.push({i,tick:s.tick,mode:m.mode,line:m.line,fix:m.fix,active:!!z?.active,leaf:z?.tick,count:z?.count,label:state,vector:pose})
  const alpha=marks.has(i)&&!talk?body.canvas.toDataURL().split(',')[1]:null
  await sendFrame(out.toDataURL('image/jpeg',.985).split(',')[1],alpha,i)
 }
 const end=sim.state()
 return {tick,rows,end:end.bookmark.mode,calls:end.bookmark.calls,count:end.leaf?.count,events:sim.log}
}
