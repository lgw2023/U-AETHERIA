"""Record the live page only. Keep compositor presentation timestamps, never drive the simulation clock."""
from viewer import *
from pathlib import Path
import base64,subprocess,time
name=sys.argv[1]
root=W/'logs'/name
root.mkdir(exist_ok=False)
frames=root/'frames'
frames.mkdir()
before=name=='initial'
times=[];received=[]
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 try:
  p.evaluate("""()=>{
   const dot=document.createElement('div')
   dot.style.cssText='z-index:1000;pointer-events:none;position:fixed;border:2px solid #ffcd66;background:#efad4c66;width:15px;height:15px;border-radius:50%;transform:translate(-50%,-50%);box-shadow:0 0 3px #331658;display:none'
   document.body.appendChild(dot)
   document.addEventListener('pointermove',e=>{dot.style.display='block';dot.style.left=e.clientX+'px';dot.style.top=e.clientY+'px'})
   window.events=[];window.rows=[]
   document.addEventListener('click',e=>{
    const button=e.target.closest('button')
    events.push([performance.timeOrigin+performance.now(),yaw.body.live.now,button?.textContent||'画像',e.isTrusted,yaw.body.live.state()])
    dot.animate([{scale:'1',background:'#fff'},{scale:'2.1',background:'#fea73666'},{scale:'1'}],{duration:410})
   },true)
   const start=performance.now()
   const stamp=(pos,w)=>{
    const el=document.createElement('canvas')
    el.width=w;el.height=20
    el.style.cssText='pointer-events:none;position:fixed;z-index:1001;width:'+w+'px;height:20px;'+pos
    document.body.appendChild(el)
    const c=el.getContext('2d')
    c.font='12px Menlo';c.fillStyle='#dfd9ef'
    return c
   }
   const clock=stamp('right:4px;bottom:1px',70),live=stamp('left:6px;top:2px',64)
   const measure=()=>{
    const sec=(performance.now()-start)/1000
    clock.clearRect(0,0,70,20);clock.fillText(sec.toFixed(2)+' s',1,15)
    live.clearRect(0,0,64,20);live.globalAlpha=.8+.19*Math.cos(sec*4);live.fillText('● 1×',1,15)

    const l=yaw.body.live,s=l.state(),v=yaw.body.vector,m=s.bookmark
    rows.push([performance.timeOrigin+performance.now(),l.now,s.tick,s.kind,s.phase,m?.mode,m?.line,m?.fix,m?.remaining,s.leaf?.tick,s.leaf?.count,s.closure?.stage,v.close,v[3],v[4],v[8],v[0],v[1],s.called,s.closure?.until,document.getElementById('phase03').textContent])
    requestAnimationFrame(measure)
   }
   requestAnimationFrame(measure)
  }""")
  rect=p.locator('#figure').bounding_box()
  client=p.context.new_cdp_session(p)
  def accept(event):
   received.append(time.monotonic())
   i=len(times)
   times.append(event['metadata']['timestamp'])
   (frames/f'{i:05d}.jpg').write_bytes(base64.b64decode(event['data']))
   client.send('Page.screencastFrameAck',{'sessionId':event['sessionId']})
  client.on('Page.screencastFrame',accept)
  client.send('Page.startScreencast',{'format':'jpeg','quality':93,'everyNthFrame':1})
  def wait(expr):
   p.wait_for_function('()=>{const l=yaw.body.live,s=l.state();return '+expr+'}',timeout=55000,polling=60)
  def click(sel):
   box=p.locator(sel).bounding_box()
   p.mouse.move(box['x']+box['width']/2,box['y']+box['height']/2,steps=8)
   p.locator(sel).click()
  call=lambda:click('[data-event="recall"]')
  delay=p.wait_for_timeout
  try:
   wait("s.bookmark?.line>=1&&s.bookmark.mode==='read'")
   delay(400);call()
   if before:
    delay(5700);click('#finish')
   wait('s.closure?.done')
   delay(1750);click('#finish')
   wait('s.closure?.opening&&s.closure.ticks<525')
   call();delay(1550);call()
   wait("!s.closure&&s.bookmark?.mode==='read'")
   delay(2000)
   if before:click('#pageAction')
   wait('s.leaf?.active&&s.leaf.tick>345')
   call();delay(1200);call()
   if not before:
    wait('s.closure?.done');delay(1600);click('#finish')
   wait("!s.closure&&s.bookmark?.mode==='read'&&!s.leaf?.active&&s.leaf.count===1")
   delay(2100)
  finally:
   client.send('Page.stopScreencast')
   info=p.evaluate('()=>({events,rows})')
   info.update(times=times,received=received,rect=rect,errors=errors,status=status(p),lock=sha(W/'logs/runtime.sha256'))
   (root/'trace.json').write_text(json.dumps(info,ensure_ascii=False))
   print(name,len(times),times[-1]-times[0],rect,errors,flush=True)
   print([(round(t/1000-times[0],2),label) for t,_,label,*_ in info['events']],flush=True)
   p.evaluate('yaw.retire()')
 finally:b.close()
assert not errors and not any(info['status']['gl'])
assert all(t[3] for t in info['events'])
subprocess.run([sys.executable,'encode_capture.py',name],check=True)
