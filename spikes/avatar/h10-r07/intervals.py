"""Extract the raw interval, event phase and nearby movement for each long frame."""
from catalog import *
out={}
for stem in ['study-1800','study-45','study-45-load','chapter-27','embrace-19','exchange-36','pilot/study-45-load']:
 folder=W/'logs'
 if not (folder/(stem+'.json')).exists():continue
 r=load(folder/(stem+'.raw.json'))
 x=np.array(r['rows'])
 d=np.diff(x[:,0])
 rows=[]
 for i in np.flatnonzero(d>25):
  t=x[i+1,2]/1000
  phase=next(k for k,b in reversed(r['states']) if b<=t+.001)
  rows.append(dict(atSeconds=(x[i+1,0]-x[0,0])/1000,gapMs=d[i],phase=phase,cpu=x[i+1,1],nearby=x[max(0,i-1):i+3,:13].tolist()))
 out[stem]=rows
 print(stem,len(rows))
(folder/'intervals.json').write_text(json.dumps(out,indent=1))
