from viewer import *
import base64
folder=W/'logs/pilot'/sys.argv[1];folder.mkdir(exist_ok=True)
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 try:
  p.evaluate("""()=>{
  const a=yaw,body=a.body,l=body.live,s=l.create(93)
  a.pause();a.setMode('N');a.rig.clear();a.hair.clear();body.prop='P02'
  s.event('study')
  let t=0,v=s.advance(t)
  for(;!s.state().leaf.active&&t<90;){t+=1/120;v=s.advance(t)}
  const cv=document.createElement('canvas');cv.width=1200;cv.height=1600
  const c=cv.getContext('2d')
  window.pose=k=>{
   v=s.advance(t+k/60)
   const h=l.head(v)
   a.gpu.draw(h);body.draw(v,t+k/60,true,'follow')
   c.clearRect(0,0,1200,1600);c.drawImage(body.canvas,0,0)
   if(body.gl.getError())throw Error('GL')
   return cv.toDataURL().split(',')[1]
  }
  }""")
  for i in [0,15,25,32,40,48,50,52,54,56,58,60,76,96,121,143,160,183,200,240,283,312,325,354,380,401,425,436,440,442,444,446,448,450,466,480,500,511]:
   (folder/f'{i:03}.png').write_bytes(base64.b64decode(p.evaluate('i=>pose(i)',i)))
  assert not any(status(p)['gl'])
 finally:b.close()
