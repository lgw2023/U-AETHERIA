"""Photometric changes are diagnostic only. Vertex gates are verified separately."""
from viewer import W,BASE
import cv2,numpy as np,subprocess,json
def decode(path):
 proc=subprocess.Popen(['ffmpeg','-v','error','-i',str(path),'-vf','crop=1200:1600:0:0,scale=600:800:flags=area,format=gray','-pix_fmt','gray','-f','rawvideo','-'],stdout=subprocess.PIPE)
 with proc:
  for i in range(600):
   yield np.frombuffer(proc.stdout.read(480000),np.uint8).reshape(800,600)
  assert not proc.stdout.read(1) and proc.wait()==0
def summary(rows,column,start,stop):
 series=np.array(rows)[start-1:stop,column]
 return dict(peak=float(series.max()),mean=float(series.mean()),total=float(series.sum()),at=int(start+series.argmax()))
def close():
 poses={}
 for name in ['snap','finish']:
  rows=[]
  for i,p in enumerate(decode(W/f'review/{name}.mp4')):
   roi=p[405:795,25:575]
   if i:rows.append([float(cv2.absdiff(roi,prev).mean())])
   prev=roi
  poses[name]=dict(summary=summary(rows,0,1,599),rows=rows)
 clip=json.loads((W/'review/close-alpha/clip.json').read_text())
 minMargin=600
 for row in clip['frames']:
  a=cv2.imread(str(W/'review/close-alpha'/row['file']),cv2.IMREAD_UNCHANGED)[:,:,3]
  col=np.where(a>0)[1]
  minMargin=min(minMargin,int(min(col.min(),599-col.max())))
 assert minMargin>0
 poses['border']=minMargin
 assert poses['finish']['summary']['peak']<poses['snap']['summary']['peak']
 return poses
def wrist():
 out={}
 for v,base,lead in [('R12',BASE,0),('R13',W,-6)]:
  rows=[]
  for i in range(600):
   raw=cv2.imread(str(base/f'review/turn-alpha/{i}.png'),cv2.IMREAD_UNCHANGED)[430:800,375:600]
   current=cv2.cvtColor(raw,cv2.COLOR_BGRA2GRAY).astype('float32')*raw[:,:,3]/255
   if i:
    d=cv2.absdiff(current,last)
    rows.append([float(d[:155].mean()),float(d[155:].mean())])
   last=current
  out[v]={}
  for phase,mid in [('release',57),('grasp',440)]:
   out[v][phase]=[summary(rows,k,mid+lead-13,mid+lead+13) for k in [0,1]]
  out[v]['rows']=rows
 return out
data={'close':close(),'wrist':wrist()}
(W/'logs/continuity.json').write_text(json.dumps(data))
for k in ['snap','finish']:print(k,data['close'][k]['summary'])
for k in ['R12','R13']:print(k,{key:v for key,v in data['wrist'][k].items() if key!='rows'})
