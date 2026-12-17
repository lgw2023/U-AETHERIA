from catalog import *
from datetime import datetime
import platform
def local(s):return datetime.fromisoformat(s).astimezone().isoformat(timespec='milliseconds')
out={}
for case in ['study-1800','study-45','study-45-load','embrace-19','exchange-36','chapter-27']:
 p=load(W/f'logs/{case}.json')
 assert p['meta']['lock']==sha(W/'logs/runtime.sha256')
 out[case]=dict(passed=p['passed'],start=local(p['start']),end=local(p['end']),elapsed=p['elapsed'],pose=p['prop'],frames=p['n'],fps=p['fps'],p95=p['percentiles'][1],p99=p['percentiles'][2],peak=p['percentiles'][3],over25=p['long25'],errors=sum(p['errors']),objectsBefore=p['pre'][1:],objectsAfter=p['post'][1:],disposed=p['disposed'],sampled=len(p['sampledPids']),remaining=p['survivingPids'],cpu=p['meanCPU'],rssPeakMiB=p['peakRSSKiB']/1024,bookRange=p['span'][-4:])
def apple(folder):
 result={}
 for k in ['native','ios']:
  data=(folder/(k+'.log')).read_text()
  result[k]={}
  for part in data.split('sequence ')[1:]:
   name=part.split()[0]
   field=lambda pattern:list(map(float,re.findall(pattern,part)))
   result[k][name]=dict(warmupSeconds=field(r'warmup ([\d.]+) seconds'),presented=field(r'presented (\d+)'),misses=field(r'pending at tick (\d+)'),late=field(r'ticks late by one period (\d+)'),worstLag=field(r'scheduler peak ms ([\d.]+)'),peakRSSMiB=field(r'\npeak RSS bytes (\d+)')[0]/1048576,
    fps=field(r'submission fps ([\d.]+)'),p95=field(r' p95 ([\d.]+)'),p99=field(r' p99 ([\d.]+)'),maxGap=field(r' max ([\d.]+) long25'),long25=field(r' long25 (\d+)'))
   assert result[k][name]['presented']==[600 if name=='open-alpha' else 180]*3
  assert len(result[k])==2
 return result
data=dict(runtime=sha(W/'logs/runtime.sha256'),tests=out,system=platform.platform(),memory=load(W/'logs/memory.json'),crossover=[r['stats'] for r in load(W/'logs/crossover.json')],apple=apple(W/'logs'),reading=load(W/'logs/long-summary.json')['last'])
(W/'logs/summary.json').write_text(json.dumps(data,indent=2))
print(out['study-1800'],data['reading'])
