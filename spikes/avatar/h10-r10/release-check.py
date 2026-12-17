"""Measure visible samples only. Run after pinch.py has registered the release."""
from pathlib import Path
import json
import cv2
import numpy as np
from pinch import digest,read,allowed,register,probe
root=Path(__file__).resolve().parent
out=root/'release'
base,prev,current=[read(root/f)[0] for f in ('intake/reference.png','intake/aligned.png','release/aligned.png')]
review=json.loads((out/'review.json').read_text())
assert digest(out/'original.jpeg')==review['candidate']['sha256']==digest(next((root/'originals').glob('*.jpeg')))
assert review['candidate']['size']==[1024,1536]
# Full-canvas coordinates, manually traced, with conservative interior patches.
regions={
 'leaf':[(635,422),(634,407),(640,385),(652,369),(671,352),(692,339),(715,328),(707,348),(698,379),(672,388),(647,402)],
 'stack':[(640,424),(653,405),(674,393),(707,380),(736,378),(749,386),(699,398),(656,414),(645,425)],
 'index':[(725,351),(734,348),(746,342),(767,340),(782,364),(764,361),(761,353),(749,353),(733,358),(727,356)],
 'thumb':[(733,359),(740,357),(745,370),(741,376),(734,376),(731,366)],
 'folded':[(743,377),(758,361),(792,368),(800,404),(773,405),(759,412),(755,407),(762,386)],
 'palm':[(759,414),(773,406),(795,412),(779,437),(748,432)],
 'wrist':[(746,434),(778,440),(765,473),(747,467),(737,451)],
 'lining':[(734,449),(746,469),(763,477),(774,473),(758,502),(745,496),(730,465)],
 'cuff':[(725,477),(741,504),(764,525),(788,536),(756,582),(726,586),(704,525)],
 'sleeve':[(592,562),(659,540),(691,524),(718,578),(747,633),(652,662),(614,634)],
 'gilt':[(665,526),(691,518),(701,496),(695,521),(661,531)]}
def mask(p):
 m=np.zeros(current.shape[:2],np.uint8)
 cv2.fillPoly(m,[np.int32(p)],1)
 return m.astype(bool)
masks={k:mask(v) for k,v in regions.items()}
assert np.max(sum(m.astype(int) for m in masks.values()))==1
def dist(p,q):
 a,b=np.asarray(p),np.asarray(q)
 return min(np.linalg.norm(x-y) for x in a for y in b)
# Segment distance via dense outline samples, separate from eroded colour patches.
def outline(p):
 return np.concatenate([np.linspace(a,b,201) for a,b in zip(p,p[1:])])
edge=outline([[717.5,326.5],[711,341],[705,355],[698,379]])
finger=outline([[737,345],[724.5,350.5],[726,355],[731,357]])
gap=float(np.linalg.norm(edge[:,None]-finger,axis=2).min())
pair,fit=register(prev,current,allowed())
roi={}
for k,m in masks.items():
 a=current[m].astype(float)
 roi[k]=dict(polygon=regions[k],pixels=len(a),rgb=np.median(a,axis=0).tolist(),
  fromPinch=float(np.abs(a-prev[m]).mean()),fromBase=float(np.abs(a-base[m]).mean()))
data=dict(visible=roi,tip=[717.5,326.5],root=[636.5,426.5],index=[724.5,350.5],
 tipToIndex=dist([[717.5,326.5]],[[724.5,350.5]]),edgeToIndex=gap,
 pinchToRelease=fit,externalPairOver12=float((np.abs(pair.astype(float)-prev).max(axis=2)[allowed()==0]>12).mean()),
 cornerMatch=probe(prev,current,[698,520]),production=False)
assert gap>10 and review['external']['over12']>.01
(out/'measure.json').write_text(json.dumps(data,indent=2))
(root/'marks.js').write_text('const measured='+json.dumps(data)+';\n')
print(gap,fit,roi['leaf'],data['cornerMatch'])
