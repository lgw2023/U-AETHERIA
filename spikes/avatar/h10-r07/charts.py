"""Build an offline view from the two complete runs and the eight seed-93 launches."""
from viewer import W,BASE
from catalog import load
from datetime import datetime
import json
d={}
for key,root in [('R06',BASE),('R07',W)]:
 folder=root/'logs'
 samples=load(folder/'study-1800.resources.json')
 origin=datetime.fromisoformat(load(folder/'study-1800.json')['start'])
 stats=[[round((datetime.fromisoformat(x['time'])-origin).total_seconds(),2),round(x['cpu'],2),round(x['rssKiB']/1024,2)] for x in samples]
 gaps=[[round(r['frame']['seconds'],3),round(r['gap'],2),round(r['before']['cpu'],2),round(r['frame']['cpu'],2),round(r['after']['cpu'],2)] for r in load(folder/'study-1800-gaps.json')]
 launches=[]
 for row in load(W/'logs/crossover.json'):
  if row['stats']['label']!=key:continue
  t=[x[3] for x in row['early']['rows']]
  launches.append([[round((b-t[0])/1000,4),round(b-a,2)] for a,b in zip(t,t[1:]) if b-t[0]<=2000])
 assert len(launches)==4 and len(stats)==180 and all(len(s)>60 and s[-1][0]>1.9 for s in launches)
 d[key]=dict(stats=stats,gaps=gaps,launches=launches)
(W/'负载对照.html').write_text((W/'chart-template.txt').read_text().replace('__DATA__',json.dumps(d)))
