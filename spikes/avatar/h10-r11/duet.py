"""Drive portrait and atlas with one live trial. Export without changing the app."""
from viewer import *
import runpy,subprocess,base64
def controller():
 build=runpy.run_path('build-lab.py')
 module=build['module']
 # Reuse the *same* WeakMaps as the native modules mounted in the tab.
 names='stance torso cloth binding attention company'.split()
 src='async()=>{const mods={};\n'
 for name in names:src+=f"mods['{name}']=await import('./{name}.mjs');\n"
 src+=''.join(module(n) for n in ['reader','turns','calibration','timing','schedule','folio','leaf-clock','trial'])
 src=build['patch'](src,'return {step,status,view,event,until,log:gate.log,mesh:()=>m}',
  'return {step,status,view,event,until,log:gate.log,mesh:()=>m,pose:()=>v,at:dt=>sim.sample(elapsed/hz+dt)}')
 bundle=(W/'lab-data.js').read_text()
 src+=bundle[bundle.index('globalThis.Lab='):].rsplit('})();',1)[0]
 return src+'\n}'
def export(p,name,n):
 data=p.evaluate((W/'duet.js').read_text(),[n,name=='answer'])
 assert len(data['rows'])==n and not data['errors']
 assert [r['kind'] for r in data['log']]==['start','land','done']
 assert data['count']==1 and data['calls']==(2 if name=='answer' else 0)
 assert data['end']=='read' and not any(status(p)['gl'])
 assert all(r['same'] for r in data['rows'])
 (W/f'logs/{name}-track.json').write_text(json.dumps(data))
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 try:
  p.evaluate('yaw.pause();true')
  p.add_script_tag(path=str(W/'lab-data.js'))
  p.evaluate('window.reference=Lab;true')
  p.evaluate(controller())
  p.add_script_tag(path=str(W/'atlas.js'))
  p.expose_function('writeDuet',lambda s:sink.write(base64.b64decode(s)))
  for name,n in [('gaze',600),('answer',1140)]:
   out=W/f'review/{name}.mp4'
   with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-','-c:v','libx264','-preset','fast','-threads','3','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart',str(out)],stdin=subprocess.PIPE) as enc:
    sink=enc.stdin
    export(p,name,n)
    sink.close()
    assert enc.wait()==0
   stream=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',str(out)]))['streams'][0]
   assert int(stream['nb_read_frames'])==n and stream['avg_frame_rate']=='60/1'
   (W/f'logs/{name}-decode.json').write_text(json.dumps(stream))
   print(name,stream,flush=True)
 finally:b.close()
