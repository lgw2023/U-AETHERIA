from viewer import *
from PIL import Image
import numpy as np,base64,io
def old():
 os.chdir(BASE);sys.path.insert(0,str(BASE))
 try:
  env=runpy.run_path(str(BASE/'viewer.py'))
  env['prepare'].__globals__['W']=BASE
  return env['prepare']()
 finally:os.chdir(W);sys.path.pop(0)
if __name__=='__main__':
 with sync_playwright() as pw:
  for name,builder in [('R07',old),('R08',prepare)]:
   b,p=builder()(pw,True)
   try:
    data=p.evaluate("""()=>{
    const a=yaw;a.body.live.pause()
    const c=document.createElement('canvas');c.width=310;c.height=70
    const ctx=c.getContext('2d')
    const shots=[]
    for(const y of [2.6,5.4,7.6])for(const lid of [.14,.58,1])for(const x of [-3.6,0,3.6]){
     const v=[y,lid,lid,x,1.59,0,0,0,-8,1];v.page=1;a.gpu.draw(v)
     ctx.drawImage(a.gpu.gl.canvas,290,483,310,70,0,0,310,70)
     shots.push(c.toDataURL())
    }return shots}""")
    must(not any(status(p)['gl']),'gl')
   finally:b.close()
   img=Image.new('RGB',(930,630))
   for i,d in enumerate(data):img.paste(Image.open(io.BytesIO(base64.b64decode(d.split(',')[1]))),(310*(i%3),70*(i//3)))
   img.save(W/f'logs/{name}-eyes.png')
