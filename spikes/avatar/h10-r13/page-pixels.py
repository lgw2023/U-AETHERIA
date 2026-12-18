"""Check original WebGL captures independently of the MP4 compositor."""
from catalog import *
import cv2
folder=W/'review/turn-alpha'
clip=load(folder/'clip.json')
samples=W/'review/page-alpha'
rows=[]
def read(path):
 p=cv2.imread(str(path),cv2.IMREAD_UNCHANGED)
 assert p is not None and p.shape[2]==4
 return p
for r in clip['masters']:
 i=r['tick']
 left=read(folder/r['file'])
 right=read(samples/f'portrait-{i:03}.png')
 assert np.array_equal(left,right),i
for row in clip['frames']:
 i=row['tick']
 rgba=read(folder/row['file'])
 a=rgba[:,:,3]
 n,labels,stats,centers=cv2.connectedComponentsWithStats((a>=128).astype(np.uint8))
 core=labels[450,300]
 assert core and stats[core,4]>100000,i
 other=max([int(stats[j,4]) for j in range(1,n) if j!=core and centers[j,1]>395]+[0])
 assert not a[:,-1].any() and not a[:,0].any()
 # Changes in hand and cuff region at presentation resolution.
 roi=rgba[365:765,270:]
 rgba32=roi.astype(np.float32)/255
 composite=rgba32[:,:,:3]*rgba32[:,:,3:]
 change=0 if not i else float(np.abs(composite-last).mean())
 rows.append(dict(frame=i,change=change,detached=other,right=599-int(np.max(np.where(a[380:]>0)[1]))))
 last=composite
data=dict(rows=rows,largest=max(rows,key=lambda r:r['change']),island=max(rows,key=lambda r:r['detached']),clearance=min(rows,key=lambda r:r['right']))
(W/'logs/page-pixels.json').write_text(json.dumps(data))
print({k:v for k,v in data.items() if k!='rows'})
assert data['clearance']['right']>0 and data['island']['detached']<300
base=load(W/'logs/before-track.json')
new=load(W/'logs/portrait-track.json')
assert base['tick']==new['tick'] and [r['tick'] for r in base['rows']]==[r['tick'] for r in new['rows']]
assert new['rows'][0]['leaf']==0 and new['rows'][490]['count']==1 and not new['rows'][498]['active'] and base['rows'][498]['active'] and not base['rows'][511]['active']
assert all(r['label'] for r in new['rows'])
