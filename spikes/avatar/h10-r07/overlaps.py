from catalog import *
from datetime import datetime,timedelta
pending={};intervals=[]
for line in (W/'logs/checks.txt').read_text().splitlines():
 stamp,k,code=line.split()
 t=datetime.fromisoformat(stamp)
 if code=='start':pending[k]=t
 elif k in pending:intervals.append((pending.pop(k),t,k))
out=load(W/'logs/intervals.json')
for stem,events in out.items():
 d=load(W/f'logs/{stem}.json')
 start=datetime.fromisoformat(d['start']).astimezone()
 finish=datetime.fromisoformat(d['end']).astimezone()
 if stem=='study-1800':
  assert not [k for b,e,k in intervals if k!='residency' and b<finish and e>start]
 for r in events:
  t=start+timedelta(seconds=r['atSeconds'])
  r['wallApprox']=t.isoformat(timespec='milliseconds')
  r['overlap']=[k for b,e,k in intervals if b<=t<e]
 if events:
  peak=max(events,key=lambda x:x['gapMs'])
  print(stem,peak['wallApprox'],peak['gapMs'],peak['overlap'])
(W/'logs/frame-context.json').write_text(json.dumps(out,indent=1))
