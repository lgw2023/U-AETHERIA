"""Apple playback interchange test. The master PNGs stay lossless."""
from catalog import *
import subprocess
key='P02'
clip='close' if '--close' in sys.argv else 'turn'
f=W/('review/alpha' if key=='P03' else f'review/{clip}-alpha')/'clip.json'
data=load(f)
assert data['rate']==60 and data['frames'][0]['tick']==0
mov=W/('review/qiguang-4444.mov' if key=='P03' else f'review/{clip}-4444.mov')
subprocess.run(['ffmpeg','-y','-loglevel','error','-framerate','60','-start_number','0','-i',str(f.parent/'%d.png'),'-frames:v',str(len(data['frames'])),'-vf','scale=out_color_matrix=bt709:out_range=tv,format=yuva444p10le','-c:v','prores_ks','-profile:v','4','-alpha_bits','16','-threads','3','-color_primaries','bt709','-color_trc','iec61966-2-1','-colorspace','bt709','-movflags','+faststart',str(mov)],check=True)
r=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_entries','stream=codec_name,profile,pix_fmt,avg_frame_rate,width,height,nb_frames,duration','-of','json',str(mov)]))['streams'][0]
assert r['nb_frames']==str(len(data['frames'])) and r['avg_frame_rate']=='60/1' and r['pix_fmt'].startswith('yuva')
peak=0;diff=0
with subprocess.Popen(['ffmpeg','-v','error','-i',str(mov),'-vf','alphaextract,format=gray','-pix_fmt','gray','-f','rawvideo','-'],stdout=subprocess.PIPE) as p:
 for row in data['frames']:
  a=np.frombuffer(p.stdout.read(600*800),np.uint8).reshape(800,600)
  with Image.open(f.parent/row['file']) as image:
   d=np.abs(a.astype(np.int16)-np.asarray(image)[:,:,3])
   peak=max(peak,int(d.max()));diff+=float(d.mean())
  assert a[0].max()==0 and a[400,300]==255
 assert not p.stdout.read(1) and p.wait()==0
r.update(maxAlphaError=peak,meanAlphaError=diff/len(data['frames']),bytes=mov.stat().st_size)
print(r)
(W/('logs/transparent.json' if key=='P03' else f'logs/{clip}-transparent.json')).write_text(json.dumps(r,indent=2))
must(peak<=2,'alpha error')
