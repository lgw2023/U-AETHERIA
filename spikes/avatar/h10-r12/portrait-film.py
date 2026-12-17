"""Capture the unmodified P02 draw at 60 Hz. Both studies begin at tick zero."""
from viewer import *
from gaze import old
import subprocess,base64
alpha=W/'review/page-alpha'
alpha.mkdir(exist_ok=True)
def probe(name,n):
 path=W/f'review/{name}.mp4'
 result=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',str(path)]))['streams'][0]
 assert int(result['nb_read_frames'])==n and result['avg_frame_rate']=='60/1'
 assert (result['width'],result['height'])==(2400 if name=='spread' else 1200,1696)
 (W/f'logs/{name}-decode.json').write_text(json.dumps(result))
 print(name,result,flush=True)
def send(s,png,i):
 sink.write(base64.b64decode(s))
 if png:(alpha/f'{name}-{i:03}.png').write_bytes(base64.b64decode(png))
encoding=['-c:v','libx264','-preset','fast','-threads','4','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart']
tick=None
with sync_playwright() as pw:
 for name,n in [('portrait',600),('before',600),('knock',1140)]:
  b,p=(old if name=='before' else prepare)()(pw,True)
  try:
   p.expose_function('sendFrame',send)
   out=W/f'review/{name}.mp4'
   with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-',*encoding,str(out)],stdin=subprocess.PIPE) as enc:
    sink=enc.stdin
    try:data=p.evaluate((W/'portrait.js').read_text(),[name,n,tick])
    finally:sink.close()
    assert enc.wait()==0
   (W/f'logs/{name}-track.json').write_text(json.dumps(data,ensure_ascii=False))
   tick=data['tick']
   assert len(data['rows'])==n and data['end']=='read' and data['calls']==(2 if name=='knock' else 0)
   assert not any(status(p)['gl'])
   if name!='before':
    assert data['count']==1 and [x['kind'] for x in data['events']]==['start','land','done']
    assert all(r['line']==8+r['count'] for r in data['rows'] if r['active'])
   probe(name,n)
  finally:b.close()
subprocess.run(['ffmpeg','-v','error','-y','-i','review/before.mp4','-i','review/portrait.mp4','-filter_complex','hstack=inputs=2',*encoding,'review/spread.mp4'],check=True)
probe('spread',600)
