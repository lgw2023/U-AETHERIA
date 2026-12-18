from viewer import *
import subprocess
name=sys.argv[1]
path=W/'review'/f'{name}.mp4'
root=W/'logs'/name
trace=json.loads((root/'trace.json').read_text())
ts=sorted(trace['times'])
probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_entries','stream=width,height,nb_frames,duration,avg_frame_rate','-of','json',str(path)]))['streams'][0]
assert int(probe['nb_frames'])==len(ts) and abs(float(probe['duration'])-(ts[-1]-ts[0]))<.03
with sync_playwright() as pw:
 b=pw.chromium.launch(channel='chrome',headless=True,args=['--use-angle=metal','--disable-background-networking'])
 try:
  p=b.new_page(viewport={'width':1150,'height':850})
  def route(r):
   if r.request.url=='http://localhost/':return r.fulfill(content_type='text/html',body='<body style="margin:0"><video muted preload="auto" width="1150" height="850" src="screen.mp4"></video>')
   if r.request.url=='http://localhost/screen.mp4':return r.fulfill(content_type='video/mp4',path=path)
   r.abort()
  p.route('**/*',route)
  p.goto('http://localhost/')
  p.wait_for_function("document.querySelector('video').readyState>=3")
  data=p.evaluate("""async()=>{
   const v=document.querySelector('video')
   v.controls=false;v.muted=true
   v.style='position:fixed;top:0;left:0;width:1150px;height:850px'
   const t=performance.now()
   const end=new Promise((ok,bad)=>{v.onended=ok;v.onerror=bad;setTimeout(()=>bad(Error('timeout')),140000)})
   await v.play();await end
   const q=v.getVideoPlaybackQuality()
   return {elapsed:(performance.now()-t)/1000,total:q.totalVideoFrames,dropped:q.droppedVideoFrames,rate:v.playbackRate,width:v.clientWidth,height:v.clientHeight}
  }""")
  print(probe,data,flush=True)
  (root/'replay.json').write_text(json.dumps(dict(probe=probe,play=data),indent=2))
  assert data['rate']==1 and data['width']==1150 and data['height']==850 and abs(data['elapsed']-float(probe['duration']))<1
 finally:b.close()
