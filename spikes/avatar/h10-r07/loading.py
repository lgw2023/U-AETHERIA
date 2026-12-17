"""Separate instrumentation for fetch, decode and GL submission. Not used in acceptance."""
from gaze import old
from viewer import *
import time
out=[]
for rev,build in [('R06',old),('R07',prepare),('R07',prepare),('R06',old)]:
 with sync_playwright() as pw:
  start=build()
  assets=start.__defaults__[-1].__globals__['assets']()
  url='http://localhost/'
  mime,data=assets[url]
  hook=b"""<script>
  const loadEvents=window.loadEvents=[],now=()=>performance.now()
  for (const k of ['fetch','createImageBitmap']){
   const f=window[k]
   window[k]=async function(...args){
    const t=now(),result=await f.apply(this,args)
    loadEvents.push([k,t,now(),k==='fetch'?String(args[0]).split('/').pop():'bitmap'])
    return result
   }
  }
  for (const k of ['texSubImage2D','texSubImage3D','texImage2D','texStorage3D','texStorage2D']){
   const proto=WebGL2RenderingContext.prototype,raw=proto[k]
   proto[k]=function(...args){
    const t=now(),result=raw.apply(this,args)
    loadEvents.push([k,t,now()])
    return result
   }
  }
  </script>"""
  assets[url]=(mime,data.replace(b'<script type="module"',hook+b'<script type="module"',1))
  k=url+'app.mjs';mime,data=assets[k]
  assets[k]=(mime,data.replace(b"play('demo');",b"window.endLoad=performance.now();play('demo');",1 if data.count(b"play('demo');")==1 else -1))
  b,p=start(pw,True)
  try:
   data=p.evaluate('()=>({events:loadEvents,stop:endLoad})')
   must(not any(status(p)['gl']),'gl')
  finally:b.close()
  events=[e for e in data['events'] if e[1]<data['stop']]
  summary={k:dict(n=len(v),sumMs=sum(v),maxMs=max(v)) for k in set(e[0] for e in events) if (v:=[e[2]-e[1] for e in events if e[0]==k])}
  print(rev,data['stop'],summary,flush=True)
  out.append(dict(version=rev,events=events,stop=data['stop'],stats=summary))
  (W/'logs/loading.json').write_text(json.dumps(out,indent=1))
