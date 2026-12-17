"""Postflight checks. No control over any unrelated browser or device."""
from catalog import *
import subprocess
from datetime import datetime
summaries=[load(W/f'logs/{name}.json') for name in ('study-1800','study-45','study-45-load','exchange-36','embrace-19','chapter-27')]
must(all(d['passed'] and d['clean'] and not d['survivingPids'] and not d['remaining'] and all(d['disposed']) for d in summaries),'runtime cleanup')
traces=[]
for f in ('ios','boot-pair'):
 text=(W/f'logs/{f}.log').read_text()
 ids=re.findall(r'/tmp/((?:Devices|Boot)\.\w+) ([A-F0-9-]{36})',text)
 assert len(ids)==(8 if f=='boot-pair' else 1)
 assert text.count('== Devices ==')==len(ids)
 for name,uid in ids:
  assert not (W/'tmp'/name).exists()
  traces.append(dict(set=name,udid=uid,log=f))
assert len(set(d['udid'] for d in traces))==9
assert not list((W/'tmp').iterdir())
procs=subprocess.check_output(['ps','-axo','command='],text=True).splitlines()
hits=[s for s in procs if (str(W/'tmp')+'/' in s or str(W/'tmp') in s) and not s.startswith('/bin/zsh -c')]
assert not hits,len(hits)
for q1 in ('native','ios'):
 log=(W/f'logs/{q1}.log').read_text()
 assert log.count('ready 0 pending 0')==2
out=dict(at=datetime.now().astimezone().isoformat(),sampledBrowsers=[dict(start=d['start'],pids=d['sampledPids'],remaining=d['survivingPids'],disposed=d['disposed'],callbackAndAudioStopped=d['clean']) for d in summaries],deviceSetsRemoved=traces,matchingTemporaryProcesses=0,tmp=[],service='no listener created, intercepted in Playwright',nativeReady=0,nativePending=0)
(W/'logs/cleanup.json').write_text(json.dumps(out,indent=2))
