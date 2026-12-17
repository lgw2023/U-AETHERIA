from catalog import *
import subprocess
probe=load(W/'logs/pair-decode.json')['streams'][0]
must(probe['nb_read_frames']=='1380' and probe['avg_frame_rate']=='60/1' and probe['width']==1800 and probe['height']==1272,'paired stream')
a,b=load(q('10-READ-R07')/'logs/reading.json')['rows'],load(W/'logs/reading.json')['rows']
must(len(a)==len(b)==1380 and a==b,'same timeline')
for root in (W,q('10-READ-R07')):
 d=load(root/'logs/reading.json')
 must(d['seed']==93 and not d['clips'],'same inputs')
 print(d['events'])
for k in ['together','exchange','chapter','embrace','drape']:
 x,y=[load(d/f'logs/{k}.json')['rows'] for d in [W,q('10-READ-R07')]]
 must(x==y,k+' parity')
rows=[]
with subprocess.Popen(['ffmpeg','-v','error','-i','review/pair.mp4','-vf','scale=1200:848:flags=area,crop=1200:800:0:0,format=gray','-f','rawvideo','-'],stdout=subprocess.PIPE) as p:
 while raw:=p.stdout.read(1200*800):
  x=np.frombuffer(raw,np.uint8).reshape(800,1200)
  diff=np.abs(x[:,:600].astype('int16')-x[:,600:])
  rows.append([diff[10:385,100:500].mean(),diff[465:572,243:366].mean(),diff[490:730,25:205].mean(),diff[490:730,395:575].mean()])
 must(p.wait()==0,'decode')
m=np.array(rows)
must(len(m)==1380,'frame count')
trace=np.array(load(W/'logs/P02-reading.json')['trace'])[:-1]
cor=None # matched movement
res=dict(peaks=m.max(axis=0).tolist(),means=m.mean(axis=0).tolist(),seconds=(m.argmax(axis=0)/60).tolist(),correlation=cor)
print(res)
(W/'logs/pair.json').write_text(json.dumps(res,indent=2))
(W/'logs/pair.raw.json').write_text(json.dumps(rows))
must(np.max(m.mean(axis=0))<1.0,'paired codec divergence')
