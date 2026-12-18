from catalog import *
result={}
for k in ('native','ios'):
 log=(W/f'logs/close-{k}.log').read_text()
 for word,n in [('sequence close-alpha',1),('PASS cold pixels',1),('demands 600 presented 600',3),('pending at tick 0',3),('exact decoded RGBA frames',1),('PASS seek, pause, resize, release',1),('ready 0 pending 0',1),('temporary bytes 0',3),('PASS retained cached 11, cancelled stale decodes',1),('PASS full index',1)]:
  assert log.count(word)==n,(k,word,n)
 rounds=[]
 for series in re.findall(r'ticks ms (\[[^\n]*\])',log):
  t=np.array(json.loads(series));dt=np.diff(t)
  assert len(t)==600 and min(dt)>0
  fps=1000/np.mean(dt);p95,p99,peak=np.percentile(dt,[95,99,100])
  rounds.append(dict(frames=len(t),fps=fps,p95=p95,p99=p99,peak=peak,passed=bool(fps>=59.5 and p95<=18.5 and p99<=20)))
 assert len(rounds)==3
 result[k]=rounds
print(result)
(W/'logs/close-clients.json').write_text(json.dumps(result,indent=2))
assert all(row['passed'] for r in result.values() for row in r)
