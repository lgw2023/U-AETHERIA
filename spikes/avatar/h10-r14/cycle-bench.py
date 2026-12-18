import time
launch=time.time_ns()/1e6
from viewer import *
from startup import attach
import base64,tempfile
import numpy as np,platform,subprocess,time,datetime,threading
from pathlib import Path
mode,seconds='cycle',int(sys.argv[1])
name=W/'logs'/f'{mode}-{seconds}'
lock=sha(W/'logs/runtime.sha256')
def verify():
 for f,h in sums(W/'logs/runtime.sha256').items():must(sha(W/f)==h,f)
verify()
def stamp():return datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')
def processes(root):
 rows={}
 for line in subprocess.check_output(['ps','-axo','pid=,ppid=,rss=,%cpu='],text=True).splitlines():
  pid,parent,rss,cpu=line.split();rows[int(pid)]=(int(parent),int(rss),float(cpu))
 ids={root}
 while True:
  new=ids|{p for p,v in rows.items() if v[0] in ids}
  if new==ids:break
  ids=new
 return {pid:rows[pid] for pid in ids if pid in rows}
with sync_playwright() as pw:
 startBrowser=attach(prepare())
 browserMs=time.time_ns()/1e6
 b,p=startBrowser(pw,True)
 cdp=b.new_browser_cdp_session()
 root=next(int(x['id']) for x in cdp.send('SystemInfo.getProcessInfo')['processInfo'] if x['type']=='browser')
 tracked=set();stats=[];stop=threading.Event()
 def collect():
  while True:
   procs=processes(root);tracked.update(procs)
   stats.append(dict(time=stamp(),count=len(procs),byPidKiB={pid:v[1] for pid,v in procs.items()},cpu=sum(x[2] for x in procs.values()),rssKiB=sum(x[1] for x in procs.values())))
   name.with_suffix('.resources.json').write_text(json.dumps(stats))
   if stop.wait(min(10,seconds/8)):return
 th=threading.Thread(target=collect);th.start()
 try:
  # Send small fixed-size binary chunks. Never serialize the whole residency
  # through Playwright in one evaluation. The host spools to SSD1.
  spool=tempfile.TemporaryFile(dir=W/'tmp')
  parts=[]
  def chunk(index,blob):
   must(index==len(parts),'recorder order')
   parts.append(spool.write(base64.b64decode(blob)))
  p.expose_function('storeSamples',chunk)
  meta=status(p);meta.update(chrome=b.version,os=platform.mac_ver()[0],root=root,roles={str(i['id']):i['type'] for i in cdp.send('SystemInfo.getProcessInfo')['processInfo']},lock=lock)
  data=p.evaluate("""async ([mode,seconds])=>{
   const a=yaw,l=a.body.live,gl=[a.gpu,a.gpu.eyes,a.gpu.lips,a.gpu.talk,a.body].map(g=>g.gl)
   const memory=()=>[performance.memory.usedJSHeapSize,a.gpu.objects.length,a.body.resources.length]
   let origin=null,columns=0,total=0,nextPart=0,buffer,offset=0,pending=new Set(),failure=null
   function flush(){
    if(!offset)return
    const bytes=new Uint8Array(buffer.buffer,0,offset*8)
    const job=storeSamples(nextPart++,bytes.toBase64())
    pending.add(job);job.then(()=>pending.delete(job),e=>{failure=e})
    offset=0
   }
   function record(row){
    if(!columns){columns=row.length;buffer=new Float64Array(240*columns)}
    if(row.length!==columns||pending.size>4||failure)throw Error('recorder')
    buffer.set(row,offset);offset+=columns;total++
    if(offset===buffer.length)flush()
   }
   const states=[],progress=[],start=new Date().toISOString(),pre=memory()
   const key=m=>[m.line,m.index,m.u,m.fix,m.action,m.remaining].join('/')
   let wrong=0,rounds=0,phase='read',due=4,expected='',hold=0,calls=0,lastLine=0
   function action(id,at,delay,next){
    const el=document.querySelector(id)
    if(!el||el.disabled){wrong++;return}
    el.click()
    const s=l.state()
    states.push([at,phase,id,s.tick,s.called,s.closure?.stage,s.leaf?.count])
    if(id.includes('recall')){
     calls++
     if(!s.called)wrong++
    }
    due=at+delay;phase=next
   }
   const call='[data-event="recall"]'
   await new Promise((done,bad)=>{
    const timer=setTimeout(()=>bad(Error('timeout')),(seconds+40)*1000)
    a.player.onFrame=(cpu,v)=>{
     const s=l.state(),now=performance.now(),m=s.bookmark,z=s.closure
     origin??=now
     const at=(now-origin)/1000
     if(v[7]||l.playing||!v.every(Number.isFinite)||(!m&&!z)||!['P02','P03'].includes(a.body.prop))wrong++
     if(m){
      if(m.line<lastLine)wrong++
      lastLine=m.line
     }
     const c=a.body.clothAt(a.body.vector),pose=a.body.stance(a.body.vector)
     if(!pose||!pose.panels.flat().every(Number.isFinite)||!c||a.body.version!=='follow')wrong++
     record([now,cpu,a.time,v[0],v[1],v[8],v[9],v[3],v[4],a.body.vector[10],m?.line??-1,s.leaf?.tick??-1,z?.ticks??-1])
     if(at>=due){
      if(phase==='read'&&at<seconds-25&&m?.mode==='read'){
       const page=rounds%3!==0
       // Skip a missed window instead of counting a late call as an early withdrawal.
       const target=rounds%3===1?360:710
       const onTime=page?s.leaf?.active&&s.leaf.tick>=target&&s.leaf.tick<target+80:!s.leaf?.active
       if(onTime){
        expected=key(m)
        action(call,at,1.2,page?'again':'close')
       }
      }else if(phase==='again')action(call,at,0,'close')
      else if(phase==='close'&&z?.done){
       if(s.kind!=='listen'||m||a.body.prop!=='P03')wrong++
       phase='hold';due=at+1.6;hold=at
      }else if(phase==='hold')action('#finish',at,1.2,rounds%2===0?'open':'seek')
      else if(phase==='open')action(call,at,1.55,'repeat')
      else if(phase==='repeat')action(call,at,0,'seek')
      else if(phase==='seek'&&m?.mode==='seek'){
       const landed=rounds%3===2
       if(landed?(m.line!==Number(expected.split('/')[0])+1||m.index!==0):key(m)!==expected)wrong++
       if(at-hold<7||a.body.prop!=='P02')wrong++
       progress.push({rounds,expected,actual:key(m),landed,at})
       phase='read';due=at+12;rounds++
      }
     }
     if(now-origin>=seconds*1000){clearTimeout(timer);done()}
    }
   })
   const end=new Date().toISOString()
   l.pause();a.player.onFrame=null
   const errors=gl.map(g=>g.getError()),post=memory()
   a.retire()
   flush();await Promise.all(pending)
   if(failure)throw failure
   const disposed=[a.gpu.objects,a.body.resources].map((l,i)=>l.every(([k,x])=>!gl[i*4]['is'+k](x)))
   if(l.audioState)await new Promise(ok=>setTimeout(ok,100))
   return {startup,progress,rounds,calls,lastLine,phase,heap:performance.memory.usedJSHeapSize,clean:!a.player.active&&a.player.callback==null&&!l.playing&&(!l.audioState||l.audioState==='closed'),prop:a.body.prop,start,end,pre,post,errors,total,columns,nextPart,states,wrong,disposed}
  }""",[mode,seconds])
 finally:
  stop.set();th.join();b.close()
 time.sleep(.6);remaining=processes(root)
 alive={int(s) for s in subprocess.check_output(['ps','-axo','pid='],text=True).split()}
 data.update(pythonMs=launch,browserMs=browserMs,sampledPids=sorted(tracked),survivingPids=sorted(tracked&alive))
spool.seek(0)
r=np.fromfile(spool,dtype='<f8').reshape(-1,data['columns']);spool.close()
must(len(r)==data['total'] and len(parts)==data['nextPart'] and np.isfinite(r).all(),'chunk integrity')
data['rows']=r.tolist()
name.with_suffix('.raw.json').write_text(json.dumps(data))
verify()
progress=data.pop('progress')
assert data['phase']=='read' and data['rounds']==len(progress) and len(progress)>=max(1,seconds//90)
r=np.asarray(data.pop('rows'));dt=np.diff(r[:,0])
data.update(meta=meta,n=len(r),elapsed=(r[-1,0]-r[0,0])/1000,fps=1000/dt.mean(),percentiles=np.percentile(dt,[50,95,99,100]).tolist(),long25=int((dt>25).sum()),span=np.ptp(r[:,3:],axis=0).tolist(),peakRSSKiB=max(x['rssKiB'] for x in stats),meanCPU=np.mean([x['cpu'] for x in stats]),remaining=remaining)
data['passed']=bool(data['clean'] and data['fps']>=59.5 and np.percentile(dt,95)<=18.5 and np.percentile(dt,99)<=20 and not any(data['errors']) and all(data['disposed']) and not data['wrong'] and not remaining and not data["survivingPids"] and data['elapsed']>=seconds )
name.with_suffix('.json').write_text(json.dumps(data,indent=2));print({k:v for k,v in data.items() if k!='states'})
must(data['passed'],'targets')
