async ([before,start])=>{
 const a=yaw,{body}=a,l=body.live,sim=l.create(93)
 a.pause();a.setMode('N');a.rig.clear();a.hair.clear();body.prop='P02'
 sim.event('study')
 if(!before&&!sim.event('lastPage'))throw Error('terminal spread')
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
 const labels={finish:'读到页末',fold:'合上书本',hold:'双手抱稳',listen:'抬眼倾听'}
 for(let i=0;i<600;i++){
  // On R12 reproduce the selector's two real actions, quiet + P03.
  if(before&&i===60){sim.event('quiet');body.prop='P03'}
  if(before&&i===278)sim.event('focus')
  const v=sim.advance(at(i)),h=l.head(v),s=sim.state(),z=s.closure
  if(!before&&z?.done)body.prop='P03'
  if(!body.stance(v)||!body.clothAt(v)||s.tick!==start+i*2)throw Error('pose')
  a.rig.advance(h,1000/60);a.hair.advance(h,1000/60,dt=>sim.sample(at(i-1)+dt))
  a.gpu.draw(h);body.draw(v,at(i),true,'follow')
  c.fillStyle=paper;c.fillRect(0,0,1200,1600);c.drawImage(body.canvas,0,0)
  if(body.gl.getError())throw Error('GL')
  const stage=i<60?'阅读最后一行':before?(i<278?'切换抱书':'抬眼倾听'):labels[z.stage]
  const color=before?'#cabce4':'#efc685'
  c.fillStyle='#252131';c.fillRect(0,1600,1200,96)
  c.fillStyle=color;c.fillRect(0,1600,1200*i/599,4)
  text(before?'R12':'R13',44,color,'bold 32px Menlo')
  text(stage,164,'#fff6df','38px PingFang SC')
  text('栖光    /    阅读',770,'#c9bfd6','29px Songti SC')
  text((i/60).toFixed(2)+' s',1044,'#c9bfd6','25px Menlo')
  rows.push({i,tick:s.tick,stage,kind:s.kind,pose:body.prop,close:v.close,vector:v,line:s.bookmark?.line})
  await writeClose(canvas.toDataURL('image/jpeg',.985).split(',')[1],[0,60,180,310,390].includes(i)?body.canvas.toDataURL().split(',')[1]:null,i)
 }
 const end=sim.state()
 if(!before&&(!end.closure.done||end.closure.landed||end.closure.at!==start+120))throw Error('close')
 if(end.bookmark||end.kind!=='listen'||body.prop!=='P03')throw Error('listen')
 return rows
}
