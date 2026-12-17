"""ABBA identical P02 reading input. Start tracking before the first localhost request."""
from gaze import old
from startup import attach
from viewer import *
import numpy as np,subprocess,time,datetime,threading
from catalog import load
def stamp():return datetime.datetime.now().astimezone().isoformat(timespec='milliseconds')
results=[]
def measure(pw,name):
 entry=time.time_ns()/1e6
 start=(old if name=='R06' else prepare)()
 route=start.__defaults__[-1]
 attach(start,93)
 launch=time.time_ns()/1e6
 b=pw.chromium.launch(headless=True,ignore_default_args=['--mute-audio'],executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking','--window-size=1180,920'])
 entries=[];tracked=set();stop=threading.Event();phase='empty'
 try:
  p=b.new_page(viewport={'width':1150,'height':848})
  cdp=b.new_browser_cdp_session()
  roles={}
  def update():
   for x in cdp.send('SystemInfo.getProcessInfo')['processInfo']:
    roles[int(x['id'])]=x['type']
  update()
  root=next(i for i,v in roles.items() if v=='browser')
  begin=time.monotonic()
  def watch():
   while not stop.is_set():
    t=time.monotonic()-begin;stage=phase
    rows={}
    for row in subprocess.check_output(['ps','-axo','pid=,ppid=,rss=,%cpu='],text=True).splitlines():
     pid,parent,rss,cpu=row.split()
     rows[int(pid)]=(int(parent),int(rss),float(cpu))
    active={root}
    while True:
     ext=active|{pid for pid,v in rows.items() if v[0] in active}
     if ext==active:break
     active=ext
    tracked.update(active)
    mem={i:rows[i][1] for i in active}
    entries.append(dict(time=stamp(),sec=t,phase=stage,raw=mem,total=sum(mem.values()),cpu=sum(rows[i][2] for i in active)))
    stop.wait(.19 if stage!='play' else .91)
  def intercept(r):
   nonlocal phase
   k=r.request.url.split('localhost/')[-1]
   if k in ['styled/-90.png','flow.bin','relief.gz','side.gz','locks.gz','front.png','rig/P02/atlas.png']:phase=k
   return route(r)
  th=threading.Thread(target=watch);th.start()
  try:
   p.route('**/*',intercept)
   p.goto('http://localhost/')
   p.wait_for_function('window.yaw?.count>1',timeout=60000)
   upto=time.monotonic()-begin;update()
   p.click('[data-event=reading]')
   phase='play'
   tick0=time.monotonic()-begin
   ticks=p.evaluate("""async()=>{const a=yaw,t=[]
    await new Promise(ok=>{a.player.onFrame=()=>{t.push(performance.now());if(t.at(-1)-t[0]>=26000)ok()}})
    a.player.onFrame=null;return t}""")
   early=p.evaluate("startup")
   size=p.evaluate("()=>{let b=document.querySelector('#figure').getBoundingClientRect();return [b.width,b.height]}")
   must(size==[600,800],size)
   update()
   must(not any(status(p)['gl']),'GL')
  finally:stop.set();th.join()
 finally:b.close()
 time.sleep(.65)
 remaining=tracked&set(map(int,subprocess.check_output(['ps','-axo','pid='],text=True).split()))
 must(not remaining,remaining)
 for e in entries:
  sizes=e['rss']={}
  for i,v in e['raw'].items():
   k=roles.get(i,'other');sizes[k]=sizes.get(k,0)+v
 rows=[e for e in entries if e['phase']=='play']
 keys=set().union(*(r['rss'] for r in entries))
 peak=max(entries,key=lambda r:r['total'])
 dt=np.diff(ticks)
 stats=dict(label=name,seed=93,loadSeconds=upto,startPeakMiB=max(e['total'] for e in entries if e['phase']!='play')/1024,peakMiB=peak['total']/1024,atPeak=peak['rss'],phase=peak['phase'],medianMiB=np.median([r['total'] for r in rows])/1024,meanCPU=np.mean([r['cpu'] for r in rows]),byType={k:np.median([r['rss'].get(k,0) for r in rows])/1024 for k in keys},remaining=list(remaining),fps=1000/dt.mean(),over25=int((dt>25).sum()),p95_p99_max=np.percentile(dt,[95,99,100]).tolist())
 print(stats,flush=True)
 return dict(stats=stats,entries=entries,ticks=ticks,early=early,launch=launch,entry=entry,play=tick0,css=size)
with sync_playwright() as pw:
 for name in ['R06','R07','R07','R06','R07','R06','R06','R07']:
  results.append(measure(pw,name))
  (W/'logs/crossover.json').write_text(json.dumps(results,indent=1))
