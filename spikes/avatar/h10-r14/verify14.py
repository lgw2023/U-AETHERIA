"""Local H10 R14 independent reading preview. Run before creating the manifests."""
from viewer import W,BASE,locks,sha,sums,verifyBase
from catalog import load
import numpy as np
import subprocess,os
if not __debug__:raise RuntimeError("Run with assertions enabled")
verifyBase()
assert os.readlink(W/'r01.mjs')=='../QIGUANG-H09-BODY-R01/body.mjs'
runtime=W/'logs/runtime.sha256'
digest=sha(runtime)
assert digest=='440f6d2dd7ab09fdc11277736210656e59293d6882618d3f03cbb6dcee31dde0'
for f,h in sums(runtime).items():assert sha(W/f)==h,f
assert not list((W/'tmp').iterdir())
status={}
for row in (W/'logs/checks.txt').read_text().splitlines():
 stamp,key,code=row.split()
 status[key]=code
for key in ('call-rig close-rig reopen-rig call-clock close-clock reopen-clock page-clock launch panel '
            'reopen-active close-active cycle-short cycle-long capture-companion trace-companion watch-companion').split():
 assert status[key]=='0',key
for f in ['call','close','reopen']:
 rows=load(W/f'logs/{f}-rig.json')
 assert len(rows)==6
 for r in rows:
  assert max(r['steps'].values())<2.5
  assert all(.55<=lo<=hi<=1.55 for lo,hi in r['area'].values())
root=W/'logs/companion'
r=load(root/'trace.json')
assert r['lock']==digest and len(r['events'])==7 and all(e[3] for e in r['events'])
proof=load(root/'assessment.json')
assert len(proof['moments'])==5 and len(proof['cycles'])==2 and proof['lastLine']>=10
assert np.all(np.diff(r['times'])>0) and proof['maxGapMs']<70
replay=load(root/'replay.json')
q=replay['play']
assert q['rate']==1 and q['width']==1150 and q['height']==850
assert int(replay['probe']['nb_frames'])==len(r['times'])==proof['frames']
assert abs(q['elapsed']-proof['duration'])<1 and q['dropped']<proof['duration']
# Compare every decoded presentation timestamp to the original page capture.
pts=subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_frames',
 '-show_entries','frame=best_effort_timestamp_time','-of','csv=p=0',W/'review/companion.mp4'],text=True)
pts=np.array([float(line.split(',')[0]) for line in pts.splitlines() if line[:1].isdigit()])
assert len(pts)==len(r['times']) and np.all(np.diff(pts)>0)
err=np.max(np.abs(pts-(np.asarray(r['times'])-r['times'][0])))
assert err<.005,err
print('pts',len(pts),err)
# Each repeated call during unfolding must extend attention to that caller.
for e in r['events'][2:4]:
 tick=e[4]['tick']
 assert next(x[19] for x in r['rows'] if x[2]>tick)==tick+474
for e in (r['events'][1],r['events'][6]):
 tick=e[4]['tick']
 seek=next(x[2] for x in r['rows'] if x[2]>tick and x[5]=='seek')
 arm=[(tick,5.5)]+[(x[2],x[12]) for x in r['rows'] if tick<x[2]<seek and x[12] is not None]+[(seek,0)]
 assert all(0<=a-b<=(j-i)/120+1e-6 for (i,a),(j,b) in zip(arm,arm[1:]))
 print('open-to-seek',seek-tick)
for seconds in (36,1800):
 data=load(W/f'logs/cycle-{seconds}.json')
 assert data['meta']['lock']==digest and data['passed'] and data['clean'] and all(data['disposed'])
 assert data['pre'][1:]==data['post'][1:]==[23,17]
 assert not any(data['errors']) and not data['wrong'] and not data['remaining'] and not data['survivingPids']
 assert data['elapsed']>=seconds and data['fps']>=59.5 and data['percentiles'][1]<=18.5 and data['percentiles'][2]<=20
 raw=load(W/f'logs/cycle-{seconds}.raw.json')
 assert len(raw['rows'])==data['n'] and len(raw['progress'])==data['rounds']>=max(1,seconds//90)
 assert all(s[4] for s in raw['states'] if 'recall' in s[2])
 dt=np.diff(np.asarray(raw['rows'])[:,0])
 assert np.all(dt>0) and abs(data['fps']-1000/dt.mean())<1e-6
 assert np.allclose(np.percentile(dt,[50,95,99,100]),data['percentiles'])
 events=iter(raw['states'])
 for i,v in enumerate(raw['progress']):
  assert v['rounds']==i and v['landed']==(i%3==2)
  actions=['read']+(['again'] if i%3 else [])+['hold']+(['open','repeat'] if i%2==0 else [])
  seq=[next(events) for _ in actions]
  assert [x[1] for x in seq]==actions
  assert all(x[2]==('#finish' if x[1]=='hold' else '[data-event="recall"]') for x in seq)
  assert v['at']-next(x[0] for x in seq if x[1]=='hold')>=5.4
  if v['landed']:
   assert int(v['actual'].split('/')[0])==int(v['expected'].split('/')[0])+1
   assert v['actual'].split('/')[1]=='0'
  else:assert v['actual']==v['expected']
 assert next(events,None) is None
 assert data['calls']==len(raw['states'])-data['rounds']
 print(seconds,data['rounds'],data['calls'],sum(v['landed'] for v in raw['progress']))
for f,h in locks.items():
 assert sha(BASE/f)==h
 subprocess.run(['shasum','-a','256','-c',f],cwd=BASE,stdout=subprocess.DEVNULL,check=True)
 print(f,len(sums(BASE/f)),h)
print('PASS',digest)
