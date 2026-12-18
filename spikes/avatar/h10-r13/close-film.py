from viewer import *
from gaze import old
import base64,subprocess
from PIL import Image
import io,numpy as np
codec=['-c:v','libx264','-preset','fast','-threads','4','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart']
def write(s,alpha,i):
 sink.write(base64.b64decode(s))
 if alpha and name=='finish':
  a=np.asarray(Image.open(io.BytesIO(base64.b64decode(alpha))))
  b=np.asarray(Image.open(W/f'review/close-alpha/master-{i}.png'))
  assert np.array_equal(a,b),i
def probe(name):
 path=W/f'review/{name}.mp4'
 stream=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',str(path)]))['streams'][0]
 assert stream['height']==1696 and stream['width']==(2400 if name=='finish-pair' else 1200)
 assert stream['avg_frame_rate']=='60/1' and int(stream['nb_read_frames'])==600
 print(name,stream,flush=True)
 (W/f'logs/{name}-decode.json').write_text(json.dumps(stream))
with sync_playwright() as pw:
 for name in ['finish','snap']:
  b,p=(old if name=='snap' else prepare)()(pw,True)
  try:
   p.expose_function('writeClose',write)
   with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-',*codec,f'review/{name}.mp4'],stdin=subprocess.PIPE) as enc:
    sink=enc.stdin
    try:rows=p.evaluate((W/'close-film.js').read_text(),[name=='snap',3337])
    finally:sink.close()
    assert enc.wait()==0
   assert not any(status(p)['gl']) and len(rows)==600
   assert rows[59]['line']==8
   if name=='finish':
    assert [r['close'] for r in rows[60:391]]==[i/60 for i in range(331)]
    assert all(r['pose']=='P03' and r['kind']=='listen' for r in rows[390:])
    current=rows
   else:
    assert [r['vector'] for r in rows[:60]]==[r['vector'] for r in current[:60]]
   (W/f'logs/{name}-track.json').write_text(json.dumps(rows,ensure_ascii=False))
   probe(name)
  finally:b.close()
subprocess.run(['ffmpeg','-v','error','-y','-i','review/snap.mp4','-i','review/finish.mp4','-filter_complex','hstack=inputs=2',*codec,'review/finish-pair.mp4'],check=True)
probe('finish-pair')
