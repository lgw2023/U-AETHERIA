from gaze import old
from viewer import *
import numpy as np,gzip
with sync_playwright() as pw:
 builder=old if sys.argv[1].startswith('base') else prepare
 start=builder()
 route=start.__defaults__[-1];assets=route.__globals__['assets']()
 url='http://localhost/live.mjs';mime,data=assets[url]
 assets[url]=(mime,data.replace(b'crypto.getRandomValues(new Uint32Array(1))[0]',b'93').replace(b'previous(v);',b'performance.mark("drawStart");previous(v);').replace(b'draw(current,now);display()',b'draw(current,now);display();performance.mark("drawEnd")'))
 if 'nometer' in sys.argv: assets[url]=(mime,assets[url][1].replace(b'const sec=Math.floor',b'const sec=0*Math.floor'))
 if 'contain' in sys.argv:
  k='http://localhost/';assets[k]=(assets[k][0],assets[k][1]+b'<style>#readout{display:block;contain:strict;height:18px}</style>')
 b=pw.chromium.launch(headless=True,ignore_default_args=['--mute-audio'],executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking','--window-size=1180,920'])
 try:
  p=b.new_page(viewport={'width':1150,'height':850});p.route('**/*',route)
  c=b.new_browser_cdp_session();events=[];done=[]
  c.on('Tracing.dataCollected',lambda x:events.extend(x['value']))
  c.on('Tracing.tracingComplete',lambda x:done.append(1))
  c.send('Tracing.start',dict(categories='blink,cc,input,latency,renderer.scheduler,toplevel,devtools.timeline,v8,blink.user_timing,gpu,disabled-by-default-v8.gc'))
  p.goto('http://localhost/');p.wait_for_function('window.yaw?.count>1',timeout=60000)
  if 'click' in sys.argv:p.click('[data-event=study]')
  if 'move' in sys.argv:p.mouse.move(3,3)
  if 'direct' in sys.argv:p.evaluate("document.querySelector('[data-event=study]').click()")
  p.wait_for_timeout(2400);c.send('Tracing.end')
  while not done:p.wait_for_timeout(100)
 finally:b.close()
 with gzip.open('logs/pilot/'+sys.argv[1]+'.json.gz','wt') as f:json.dump(events,f)
 marks=[e for e in events if e['name']=='drawEnd'];t=np.array([m['ts'] for m in marks]);dt=np.diff(t)/1000
 for i in sorted(np.argsort(dt)[-5:]):
  print(i,(t[i]-t[0])/1000,dt[i])
  print([(e['name'],e.get('tdur'),e['dur'],e.get('args',{}).get('src_func','')) for e in events if e.get('tid')==marks[0]['tid'] and e.get('dur',0)>1200 and t[i]-1000<e['ts']<t[i+1]])
