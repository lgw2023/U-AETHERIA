from catalog import *
from collections import Counter
from datetime import datetime
name='study-1800'
runs=load(W/f'logs/{name}.json')
raw=load(W/f'logs/{name}.raw.json')
rows=np.array(raw['rows'])
resources=load(W/f'logs/{name}.resources.json')
times=(rows[:,0]-rows[0,0])*.001
must(runs['meta']['lock']==sha(W/'logs/runtime.sha256'),'lock')
must(runs['passed'] and runs['clean'] and times[-1]>=1800 and not runs['remaining'],'residency')
must(len(resources)>=178 and runs['wrong']==0 and not rows[:,5].any(),'persistence')
marks=raw['progress']
counts=Counter(k for k,t in runs['states'])
must(counts['listen']==counts['seek']==24 and counts['read']==13,counts)
def bookmark(m):return tuple(m[k] for k in ('fix','line','index','u','remaining','action'))
saved=None
landed=0
for t,m in marks:
 if m['landed']!=landed:
  must(m['landed']==landed+1 and m['line']==9*(landed+1) and m['index']==0 and m['action']=='newline',m)
  if saved:
   must(m['fix']==saved[0]+1 and m['line']==saved[1]+1 and saved[-1]=='rest',[saved,m])
   saved=bookmark(m)
  landed+=1
 if m['mode']=='listen' and saved is None:saved=bookmark(m)
 if saved:
  # 60 Hz presentation may sample a step after the 120 Hz seek->read edge.
  # During seek and listening the entire cursor, including duration, must freeze.
  elapsed=m['age'] if m['mode']=='read' and not m['active'] else 0
  observed=dict(m,remaining=m['remaining']+elapsed)
  must(elapsed<=2 and saved==bookmark(observed),[saved,t,m])
  if m['mode']=='read':saved=None
must(landed>=33 and saved is None and m['line']>300 and m['back']>30 and m['fix']>3000,m)
signals=rows[:,[3,4,6,7,8,9]]
grid=np.arange(18000)/10
uniform=np.column_stack([np.interp(grid,times,v) for v in signals.T])
n=len(np.unique(uniform[:112*160].reshape(112,-1).round(2),axis=0))
def summary(b):
 x=rows[(times>=b)&(times<b+60)]
 return dict(fps=1000/np.diff(x[:,0]).mean(),blinks=int(((x[1:,4]>.8)&(x[:-1,4]<=.8)).sum()),yawRange=np.ptp(x[:,3]),breathRange=np.ptp(x[:,8]),gazeRange=np.ptp(x[:,9]),fixations=len({m['fix'] for t,m in marks if b<=t<b+60}))
q=dict(counts=counts,uniqueWindows=n,minutes=[summary(i) for i in range(0,1800,60)],rssMedianKiB=float(np.median([r['rssKiB'] for r in resources])),samples=len(resources),last=m)
(W/'logs/long-summary.json').write_text(json.dumps(q,indent=2))
must(n==112 and all(x['blinks']>=3 and x['breathRange']>.4 and x['yawRange']>.3 and x['fixations']>50 for x in q['minutes']),'stagnation')
print('PASS',n,counts,m)
