from catalog import *
import bisect
def analyse(stem):
 d=load(W/f'logs/{stem}.json')
 z=load(W/f'logs/{stem}.raw.json')
 rows=z['rows'];t=np.array([r[0] for r in rows])
 ms=np.diff(t);progress=z['progress'] or [[t0,{'mode':k}] for k,t0 in z['states']]
 times=[x[0] for x in progress]
 def mark(i):
  r=rows[i]
  return dict(seconds=(r[0]-t[0])/1000,cpu=r[1],gaze=r[9:11],mark=progress[max(0,bisect.bisect_right(times,r[2]/1000)-1)][1])
 events=[dict(gap=ms[i],before=mark(i),frame=mark(i+1),after=mark(min(i+2,len(rows)-1))) for i in np.where(ms>25)[0]]
 (W/f'logs/{stem}-gaps.json').write_text(json.dumps(events,indent=1))
 resources=load(W/f'logs/{stem}.resources.json')
 memory=np.array([s['rssKiB'] for s in resources])/1024
 roles=d['meta']['roles']
 def byRole(s):
  out={}
  for k,x in s['byPidKiB'].items():
   role=roles.get(k,k);out[role]=out.get(role,0)+x/1024
  return out
 comp=[byRole(s) for s in resources]
 parts={k:np.percentile([c.get(k,0) for c in comp],[0,50,100]).tolist() for k in set().union(*comp)}
 return dict(n=len(memory),medianMiB=np.median(memory),peakMiB=memory.max(),blocks5min=[np.median(memory[i:i+30]) for i in range(0,min(180,len(memory)),30)],byRoleMinMedianPeak=parts,atPeak=comp[int(memory.argmax())],peakTime=resources[int(memory.argmax())]['time'],long25=len(events),maxMS=max(ms))
summary={s:analyse(s) for s in ['study-1800','study-45','study-45-load','exchange-36','embrace-19','chapter-27']}
(W/'logs/memory.json').write_text(json.dumps(summary,indent=2))
print(summary['study-1800'])
