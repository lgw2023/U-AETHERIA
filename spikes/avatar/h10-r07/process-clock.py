"""Independent CPU accounting. Sample cumulative process CPU, separate loading from playback."""
from gaze import old
from startup import attach
from viewer import *
import time,subprocess,datetime
import numpy as np
results=[]
def run(pw,rev):
 start=attach((old if rev=='R06' else prepare)(),93)
 route=start.__defaults__[-1]
 b=pw.chromium.launch(headless=True,ignore_default_args=['--mute-audio'],executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking','--window-size=1180,920'])
 tracked=set()
 try:
  p=b.new_page(viewport={'width':1150,'height':848})
  c=b.new_browser_cdp_session()
  def sample():
   seq=c.send('SystemInfo.getProcessInfo')['processInfo']
   tracked.update(int(x['id']) for x in seq)
   return dict(at=datetime.datetime.now().astimezone().isoformat(),sec=time.monotonic(),processes={int(x['id']):x for x in seq})
  p.route('**/*',route)
  p.goto('http://localhost/')
  p.wait_for_function('window.yaw?.count>1',timeout=60000)
  p.click('[data-event=reading]')
  p.evaluate("()=>{window.framesLog=[];yaw.player.onFrame=ms=>framesLog.push([performance.now(),ms])}")
  snapshots=[sample()]
  for i in range(1,14):
   p.wait_for_timeout(max(1,round(1000*(snapshots[0]['sec']+2*i-time.monotonic()))))
   snapshots.append(sample())
  t=p.evaluate("()=>{yaw.player.onFrame=null;return framesLog}")
  early=p.evaluate('startup')
  must(not any(status(p)['gl']),'GL')
 finally:b.close()
 time.sleep(.6)
 must(not tracked.intersection(map(int,subprocess.check_output(['ps','-axo','pid='],text=True).split())),'survivors')
 def delta(a,b):
  roles={}
  for pid,k in b['processes'].items():
   diff=k['cpuTime']-a['processes'].get(pid,{'cpuTime':0})['cpuTime']
   roles[k['type']]=roles.get(k['type'],0)+100*diff/(b['sec']-a['sec'])
  return dict(roles=roles,cpu=sum(roles.values()),exited=sorted(a['processes'].keys()-b['processes'].keys()))
 segments=[delta(a,b) for a,b in zip(snapshots,snapshots[1:])]
 alltime=delta(snapshots[0],snapshots[-1])
 x=np.array(t)
 report=dict(rev=rev,mean=alltime,sd2s=float(np.std([s['cpu'] for s in segments])),draw=np.percentile(x[:,1],[50,95,99,100]).tolist(),interval=np.percentile(np.diff(x[:,0]),[50,95,99,100]).tolist())
 print(report,flush=True)
 return dict(summary=report,segments=segments,snapshots=snapshots,rows=t,startup=early,survivors=[])
with sync_playwright() as pw:
 for rev in ('R07','R06','R06','R07'):
  results.append(run(pw,rev))
  (W/'logs/process-clock.json').write_text(json.dumps(results,indent=1))
