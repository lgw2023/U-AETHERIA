"""Measure visible regions only. No inpainting, fitting of individual tiles or promotion."""
from pathlib import Path
import json,hashlib,sys
import numpy as np
import cv2
from pinch import read,allowed,digest,ROIS
W=Path(__file__).resolve().parent
src=W/'intake'
review=json.loads((src/'review.json').read_text())
raw=src/'original.jpeg'
assert review['sha256']==digest(raw) and review['decision']=='quarantine'
a,info=read(Path(sys.argv[1]))
assert info['sha256']==review['reference']['sha256']
b,_=read(src/'aligned.png')
# Back to front. These are inspection polygons, not paint boundaries.
shapes={
 'forearm':('前臂',[(579,563),(616,554),(697,524),(749,548),(779,519),(777,600),(766,628),(648,666),(592,621)]),
 'cuff':('袖口',[(699,518),(738,442),(774,455),(798,501),(801,521),(791,550),(746,588),(713,562)]),
 'lining':('内袖',[(723,456),(746,441),(773,455),(788,503),(787,527),(770,532),(738,502)]),
 'wrist':('手腕',[(731,451),(742,428),(780,441),(764,475),(748,471),(737,463)]),
 'palm':('掌缘',[(736,451),(759,388),(797,388),(801,405),(776,447),(764,454),(746,449)]),
 'thumb':('拇指',[(722,353),(724,344),(729,343),(743,354),(749,384),(735,385),(731,365)]),
 'leaf':('捻起的纸背',[(634,426),(641,401),(654,384),(677,368),(730,349),(733,355),(724,378),(681,391),(653,408),(645,427)]),
 'stack':('下层页缘',[(636,428),(642,411),(650,401),(674,387),(705,378),(744,376),(757,386),(656,423),(650,428)]),
 'fold':('余下三指',[(739,380),(754,363),(762,360),(794,367),(796,378),(800,384),(799,394),(802,406),(794,415),(772,406),(758,413),(752,400),(759,386),(744,386)]),
 'index':('食指',[(725,354),(741,343),(749,340),(768,338),(774,344),(784,363),(764,360),(758,353),(745,354),(732,359),(726,359)])}
ids=np.zeros(a.shape[:2],np.uint8)
for i,(label,xy) in enumerate(shapes.values(),1):cv2.fillPoly(ids,[np.array(xy,np.int32)],i)
stats={}
for i,(key,(label,xy)) in enumerate(shapes.items(),1):
 mask=ids==i
 assert mask.sum()>20
 stats[key]=dict(name=label,outline=xy,pixels=int(mask.sum()),inside=int((mask&(allowed()>0)).sum()))
 cv2.imwrite(str(src/(key+'-mask.png')),mask.astype(np.uint8)*255)
cv2.imwrite(str(src/'regions.png'),ids)
assert np.array_equal(cv2.imread(str(src/'regions.png'),0),ids)
# Changes to the constant parts: compare tones after a mild low pass as a
# secondary diagnostic; never replace the raw comparison with this value.
shift={}
for key,(x,y,r,d) in ROIS.items():
 delta=cv2.GaussianBlur(b,(7,7),1.5).astype(float)-cv2.GaussianBlur(a,(7,7),1.5)
 delta=delta[y:d,x:r]
 shift[key]={'biasRGB':delta.mean(axis=(0,1)).tolist(),'tail':float((np.abs(delta).max(2)>12).mean())}
out={'sha256':digest(raw),'regions':stats,'lowPass':shift,'production':False,
 'missing':['complete thumb pad','clean page and back of the hand','cover under grip','occluded sleeve extension']}
(src/'visible.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
(W/'pickup-data.js').write_text('window.pickup='+json.dumps(stats,ensure_ascii=False)+'\n')
print({k:v['pixels'] for k,v in stats.items()},shift)
