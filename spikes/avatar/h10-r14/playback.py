"""Play only the locally exported clip at the size of the 1150 x 850 live viewer."""
from viewer import *
import base64,time
from pathlib import Path
name=sys.argv[1] if len(sys.argv)>1 else 'drape'
duration={'reopen':18,'chapter':27,'exchange':35,'together':44,'reading':23,'drape':28,'embrace':19,'pair':23,'turn':19,'tempo':19,'atlas':10,'gaze':10,'answer':19,'portrait':10,'before':10,'spread':10,'knock':19,'finish':10,'snap':10,'finish-pair':10}[name]
width=1920 if name in ('atlas','gaze','answer') else 1600 if name=='tempo' else 1400 if name=='turn' else 1200 if name in ('pair','spread','finish-pair') else 600
height=960 if name in ('gaze','answer') else 900 if name=='atlas' else 800 if name in ['turn','tempo'] else 848
tag='playback' if name=='drape' else name+'-playback'
if "--repeat" in sys.argv:tag="repeat-"+tag
if "--load" in sys.argv:tag="load-"+tag
video=W/f'review/{name}.mp4'
with sync_playwright() as pw:
 b=pw.chromium.launch(headless=True,executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking'])
 try:
  p=b.new_page(viewport={'width':max(1150,width+10),'height':max(850,height)})
  def route(r):
   if r.request.url=='http://localhost/':
    return r.fulfill(content_type='text/html',body=f'<body style="background:#211e2e;margin:0"><video preload="auto" src="clip.mp4" muted width="{width}" height="{height}" style="margin:auto;display:block"></video></body>')
   if r.request.url=='http://localhost/clip.mp4':
    return r.fulfill(content_type='video/mp4',path=video)
   r.abort()
  p.route('**/*',route)
  p.on('pageerror',lambda e:print(e,flush=True))
  p.goto('http://localhost/')
  p.wait_for_function("document.querySelector('video').readyState>=3")
  data=p.evaluate("""async()=>{
   const v=document.querySelector('video'),rows=[],shots=[]
   const times=[.65,.8,.85,1,1.35,1.85,2.35,2.65,2.83,3.04,3.4,4.04,4.55,4.8,5.2,5.55,5.9,6.6,6.7,7.1,7.53,8.46,9.4,9.95,10.41,11.24,12.35,12.65,13.05,13.28,13.9,14.9,16.6,18.8,21.05,21.55,22.2,22.75,23.5,25.7,27.5]
   const c=document.createElement('canvas')
   c.width=v.clientWidth;c.height=v.clientHeight
   const ctx=c.getContext('2d')
   const start=performance.now()
   function frame(now,f){
    rows.push([now-start,f.mediaTime,f.presentedFrames])
    if(f.mediaTime>=times[0]){
     times.shift()
     ctx.drawImage(v,0,0,c.width,c.height)
     shots.push([f.mediaTime,c.toDataURL('image/jpeg',.96)])
    }
    v.requestVideoFrameCallback(frame)
   }
   v.requestVideoFrameCallback(frame)
   const end=new Promise((ok,bad)=>{v.onended=ok;setTimeout(()=>bad(Error('playback timeout')),51000)})
   await v.play();await end
   const elapsed=(performance.now()-start)/1000
   const q=v.getVideoPlaybackQuality()
   return {elapsed,total:q.totalVideoFrames,dropped:q.droppedVideoFrames,rate:v.playbackRate,width:c.width,height:c.height,rows,shots}
  }""")
  folder=W/'review'/tag;folder.mkdir(exist_ok=True)
  shots=data.pop('shots')
  data['times']=[t for t,_ in shots]
  for t,uri in shots:(folder/f'{t:06.3f}.jpg').write_bytes(base64.b64decode(uri.split(',')[1]))
  (W/f'logs/{tag}.raw.json').write_text(json.dumps(data.pop('rows')))
  (W/f'logs/{tag}.json').write_text(json.dumps(data,indent=2))
  print(data)
  must(data['total']==duration*60 and data['rate']==1 and len(shots)>=15 and abs(data['elapsed']-duration)<1 and data['dropped']<duration and data['width']==width and data['height']==height,'playback')
 finally:b.close()
