"""P03 parity on motion actually used with closed covers, sampled every half second."""
from gaze import old
from viewer import *
js="""async()=>{
const a=yaw,b=a.body,g=b.gl
b.live.pause()
b.prop='P03'
const samples=[]
const bytes=new Uint8Array(1200*1600*4)
for(const [key,n] of [['drape',28],['exchange',35],['together',44],['embrace',19]]){
 const sim=b.live.create(93)
 sim.event(key);a.hair.clear();a.rig.clear()
 for(let i=0;i<n*60;i++){
  const t=i/60,v=sim.advance(t),h=b.live.head(v)
  a.hair.advance(h,i?1000/60:0,dt=>sim.sample((i-1)/60+dt))
  a.rig.advance(h,i?1000/60:0)
  if(i%30)continue
  a.gpu.draw(h);b.draw(v,t)
  g.readPixels(0,0,1200,1600,g.RGBA,g.UNSIGNED_BYTE,bytes)
  samples.push([key,i,Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes)),v=>v.toString(16).padStart(2,'0')).join('')])
 }
}
return samples}"""
out={}
with sync_playwright() as pw:
 for version,builder in [('R10',old),('R11',prepare)]:
  b,p=builder()(pw,True)
  try:
   out[version]=p.evaluate(js)
   must(not any(status(p)['gl']),'GL')
  finally:b.close()
(W/'logs/holdout.json').write_text(json.dumps(out))
must(len(out['R10'])==252 and out['R10']==out['R11'],'identical P03 rendered frames')
print('PASS 252 P03 pixel hashes')
