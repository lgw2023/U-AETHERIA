from viewer import *
import base64,subprocess
for f,h in sums(W/'logs/runtime.sha256').items():must(sha(W/f)==h,f)
video='review/reopen.mp4'
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 try:
  with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-','-c:v','libx264','-preset','fast','-threads','4','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart',video],stdin=subprocess.PIPE) as enc:
   p.expose_function('writeFrame',lambda s:enc.stdin.write(base64.b64decode(s)))
   try:rows=p.evaluate((W/'reopen-film.js').read_text(),1140)
   finally:enc.stdin.close()
   assert enc.wait()==0
  assert not any(status(p)['gl']) and len(rows)==1080
  assert [r['close'] for r in rows[90:421]]==[i/60 for i in range(331)]
  assert [r['close'] for r in rows[540:870]]==[(330-i)/60 for i in range(330)]
  assert all(r['pose']=='P03' for r in rows[420:541])
  assert rows[870]['mode']=='seek' and rows[870]['mark']==rows[90]['mark']
  assert rows[-1]['mode']=='read' and rows[-1]['mark'][3]>rows[870]['mark'][3]
  (W/'logs/reopen-track.json').write_text(json.dumps(rows,ensure_ascii=False))
 finally:b.close()
stream=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',video]))['streams'][0]
assert stream['height']==1696 and stream['width']==1200
assert stream['avg_frame_rate']=='60/1' and int(stream['nb_read_frames'])==1080
print(stream,rows[870],rows[-1])
(W/'logs/reopen-decode.json').write_text(json.dumps(stream))
