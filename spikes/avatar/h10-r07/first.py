"""Separate diagnostic. A readback here would contaminate the realtime trials."""
from startup import attach
from gaze import old
from viewer import *
from PIL import Image
import numpy as np,base64,time
records=[]
with sync_playwright() as pw:
 for i,build in enumerate((old,prepare,prepare,old)):
  label='R06' if build==old else 'R07'
  t=time.time_ns()/1e6
  run=attach(build(),93,True)
  launch=time.time_ns()/1e6
  b,p=run(pw,True)
  try:
   row=p.evaluate('startup');data=row.pop('png')
   path=W/f'logs/{label}-{i}-first.png'
   path.write_bytes(base64.b64decode(data.split(',')[1]))
   a=np.asarray(Image.open(path))
   if not i:ref=a
   diff=abs(a.astype(int)-ref)
   must(a.shape==(1600,1200,4) and a[800,600,3]==255 and row['first']['program']=='true' and not any(status(p)['gl']),label)
   records.append(dict(label=label,file=path.name,launch=launch,start=t,deltaMax=int(diff.max()),nChanged=int((diff>0).any(axis=2).sum()),startup=row))
  finally:b.close()
  (W/'logs/first.json').write_text(json.dumps(records,indent=1))
  print(label,records[-1]['nChanged'],row['first']['wall']-launch)
must(all(r['nChanged']==0 for r in records),'first image')
