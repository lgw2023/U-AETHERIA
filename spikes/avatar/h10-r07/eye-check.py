from catalog import *
import cv2
results={}
for rev in ('R06','R07'):
 img=np.array(Image.open(W/f'logs/{rev}-eyes.png')).astype(float)
 report=[]
 for angle,i in zip([2.6,5.4,7.6],range(3)):
  for eye,l,r in [('L',38,151),('R',214,308)]:
   def crops(j):return [img[i*210+j*70:i*210+j*70+70,n*310+l:n*310+r] for n in range(3)]
   def delta(j):
    a,_,c=crops(j)
    return np.abs(a-c).mean()
   def shift(a,b):
    # Horizontal displacement from dense optical flow within the gold iris.
    gray=lambda z:cv2.cvtColor(z.astype('uint8'),cv2.COLOR_RGB2GRAY)
    flow=cv2.calcOpticalFlowFarneback(gray(a),gray(b),None,.5,3,15,5,5,1.2,0)
    mask=(a[:,:,0]>a[:,:,2]+55)&(a[:,:,1]>a[:,:,2]+15)
    must(mask.sum()>70,'iris sample')
    return float(np.median(flow[:,:,0][mask]))
   x,y,z=crops(0)
   a,b=shift(x,y),shift(y,z)
   d=list(map(delta,range(3)))
   print(rev,angle,eye,round(a,3),round(b,3),[round(v,3) for v in d])
   report.append(dict(angle=angle,eye=eye,travel=[a,b],diffOpenHalfClosed=d))
   must(min(a,b)>.25 and d[0]>d[1]>d[2] and d[2]<.01,'direction or closure')
 results[rev]=report
(W/'logs/eye-check.json').write_text(json.dumps(results,indent=2))
