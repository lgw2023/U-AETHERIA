async ([mode,frames])=>{
 const a=yaw,body=a.body,rate=60,strip=mode!=='auto',w=900,h=strip?1272:1200
 a.pause();a.setMode('N');a.rig.clear();a.hair.clear()
 const out=document.createElement('canvas');out.width=w;out.height=h
 const c=out.getContext('2d',{alpha:false}),parts=[],errors=[],rows=[]
 const enc=new VideoEncoder({output:chunk=>{const x=new Uint8Array(chunk.byteLength);chunk.copyTo(x);parts.push(x)},error:e=>errors.push(e.message)})
 const cfg={codec:'avc1.64002a',width:w,height:h,framerate:rate,bitrate:11500000,avc:{format:'annexb'},latencyMode:'realtime'}
 if(!(await VideoEncoder.isConfigSupported(cfg)).supported)throw Error('video')
 enc.configure(cfg)
 async function send(){
  const raw=new Uint8Array(await new Blob(parts.splice(0)).arrayBuffer())
  let s='';for(let i=0;i<raw.length;i+=16384)s+=String.fromCharCode(...raw.subarray(i,i+16384))
  if(raw.length)await saveVideo(btoa(s))
 }
 const grad=c.createRadialGradient(w/2,h*.37,5,w/2,h*.37,h*.8)
 grad.addColorStop(0,'#fffcf7');grad.addColorStop(1,'#e7dff1')
 const pair=['called','natural'].includes(mode)
 const seed=pair?36:['auto','attention'].includes(mode)?208:93
 body.prop=mode==='fixed'?'':['reading','chapter'].includes(mode)?'P02':'P03'
 const scene=body.live.create(seed)
 if(mode!=='auto')scene.event(pair?'focus':['fixed','turn'].includes(mode)?'drape':mode)
 const names={...(await import('./company.mjs')).labels,focus:'专注听讲',chat:'轻松闲聊',care:'耐心听诉',relax:'放松休息',wander:'短暂走神',return:'收回视线',listen:'倾听',quiet:'安静陪伴',tell:'讲述',cut:'被打断',short:'短句回应',ack:'点头回应'}
 const clips=[],events=[],marks=[]
 let prev=0,prior=null,lipError=0
 for(let i=0;i<frames;i++){
  if(pair&&(i===96||i===207&&mode==='called')){
   scene.advance(i/rate)
   scene.event(i===96?'wander':'recall')
  }
  const t=i/rate,vector=scene.advance(t),v=body.live.head(vector),s=scene.state()
  if(s.bookmark)marks.push(s.bookmark)
  const clip=s.clip
  const stage=['exchange','embrace','chapter'].includes(mode)&&!['quiet','listen'].includes(s.kind)?s.kind:mode==='exchange'?s.kind:s.phase
  if(prior!==stage){
   events.push([t,stage]);prior=stage
   if(clips.length&&!clips.at(-1).stop)clips.at(-1).stop=t
   if(clip)clips.push({...clip})
  }
  if(clip&&t>=clip.start&&t<clip.start+clip.end-clip.offset){
   const opening=a.move('natural',(t-clip.start+clip.offset)*1000)[7]
   lipError=Math.max(lipError,Math.abs(opening-v[7]))
  }
  a.rig.advance(v,(t-prev)*1000);a.hair.advance(v,(t-prev)*1000,dt=>scene.sample(prev+dt));prev=t
  a.gpu.draw(v)
  rows.push([t,stage,...vector,...a.rig.angles])
  c.fillStyle=grad;c.fillRect(0,0,w,1200)
  body.draw(vector,t,true,mode==='turn'?'cape':'follow');c.drawImage(body.canvas,0,0,w,1200)
  if(strip){
   c.fillStyle='#242031';c.fillRect(0,1200,w,72)
   c.fillStyle='#edce97';c.fillRect(0,1200,w*i/(frames-1),3)
   c.font='29px PingFang SC';c.fillText(s.bookmark&&['focus','care'].includes(stage)?'侧耳倾听':s.bookmark&&stage==='relax'?(s.bookmark.mode==='seek'?'找回落点':'低头阅读'):s.called&&stage==='return'?'听见呼唤':names[stage],32,1246)
   c.fillStyle='#d2c7de';c.font='20px PingFang SC'
   c.fillText(pair?(mode==='called'?'轻唤栖光':'自然回看'):mode==='fixed'?'R03   /   无书':mode==='turn'?'R03   /   独立披肩':['reading','chapter'].includes(mode)?'P02  /  续读 · R11':mode==='drape'?'P03   /   抱书倾听':'栖光    /    H10    ·    R11',pair?758:653,1246)
  }
  const frame=new VideoFrame(out,{timestamp:Math.round(t*1e6),duration:Math.round(1e6/rate)})
  enc.encode(frame,{keyFrame:i%120===0});frame.close()
  if(enc.encodeQueueSize>8)await new Promise(ok=>enc.addEventListener('dequeue',ok,{once:true}))
  if(i%60===59){if(body.gl.getError()||a.gpu.gl.getError())throw Error('GL');await send()}
  if(errors.length)throw Error(errors.join())
 }
 await enc.flush();await send();enc.close()
 return {marks,rows,errors,events,clips,seed,lipError}
}
