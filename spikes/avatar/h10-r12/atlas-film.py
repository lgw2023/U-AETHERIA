"""Render both versions from the inside of the book without changing their clocks."""
from viewer import *
import base64,subprocess
verifyBase()
with sync_playwright() as pw:
 b=pw.chromium.launch(headless=True,executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking'])
 try:
  p=b.new_page()
  p.add_script_tag(content=(READ10/'lab-data.js').read_text())
  p.evaluate('window.Old=Lab; true')
  for f in ['lab-data.js','atlas.js']:p.add_script_tag(path=str(W/f))
  p.evaluate("""()=>{
   const panel=document.createElement('canvas')
   panel.width=1920;panel.height=900
   const c=panel.getContext('2d')
   const actors=[Old,Lab].map(l=>{
    const sim=l.create();sim.until(s=>s.active)
    const canvas=document.createElement('canvas')
    canvas.width=1650;canvas.height=1020
    return {sim,canvas,draw:atlasRenderer(canvas),l}
   })
   const text=(s,x,y,size,color='#fbebd0',font='PingFang SC')=>{
    c.fillStyle=color;c.font=size+'px '+font;c.fillText(s,x,y)
   }
   window.finish=()=>actors.map(({draw,sim})=>{draw.destroy();return sim.log})
   window.capture=i=>{
    const t=i/60
    c.fillStyle='#12111c';c.fillRect(0,0,1920,900)
    text('星 图 手 记    /    翻 页',68,76,30,'#f8e8c9','Songti SC')
    text('H10     /     60 FPS     /     1×      '+t.toFixed(2)+' s',1430,74,21,'#c4bbce','Menlo')
    for(const [j,{sim,draw,l,canvas}] of actors.entries()){
     if(i)sim.step(2)
     const s=sim.view(),{g,page,base}=s.shape
     draw.render(s)
     const x=960*j,col=j?'#93e0d2':'#ecc58c'
     const grad=c.createRadialGradient(x+480,468,12,x+480,468,470)
     grad.addColorStop(0,'#393042');grad.addColorStop(1,'#12111c')
     c.fillStyle=grad;c.fillRect(x,95,960,638)
     text(j?'R11    /    托送过脊':'R10    /    提早松手',x+68,153,27,col)
     const stage=t>=l.times.read?'接读':t>=l.times.land?'落定':t>=l.times.release?'离手':t>=l.times.lift?'托送':t>=l.times.pinch?'捻页':'抬腕'
     text(stage,x+811,153,23)
     c.save();c.shadowBlur=23;c.shadowOffsetY=19;c.shadowColor='#07050fd5'
     c.drawImage(canvas,x,166,960,593.45);c.restore()
     if(t>=l.times.pinch&&t<l.times.release){
      const [u,v,z]=base||page.corner
      const px=x+480+(u*.996+.089*(v-60.5))*960/330
      const py=166+593.45/2+(.81*(.996*(v-60.5)-.089*u)-.586*(z-34)+17)*960/330
      c.beginPath();c.arc(px,py,12,0,2*Math.PI);c.fillStyle='#171320';c.fill()
      c.beginPath();c.arc(px,py,8,0,2*Math.PI);c.fillStyle=col;c.fill()
     }
     c.fillStyle='#45394f';c.fillRect(x+68,755,824,4)
     c.fillStyle=col;c.fillRect(x+68,755,824*Math.min(1,t/l.times.read),4)
     text('松指  '+l.times.release.toFixed(2)+' s       落页  '+l.times.land.toFixed(2)+' s',x+68,811,21,'#c9c1cf')
     text(l.times.read.toFixed(2)+' s',x+793,811,24,col,'Menlo')
    }
    text('书内视角    ·    圆点表示指腹位置    ·    纸张与角色分开验收',68,870,19,'#afa2b8')
    return panel.toDataURL('image/jpeg',.98).split(',')[1]
   }
  }""")
  path=W/'review/atlas.mp4'
  with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-','-c:v','libx264','-preset','fast','-threads','3','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE) as enc:
   for i in range(600):
    buf=base64.b64decode(p.evaluate('i=>capture(i)',i))
    if i in (0,210,300,360,430,550):(W/f'review/atlas-{i}.jpg').write_bytes(buf)
    enc.stdin.write(buf)
   enc.stdin.close()
   assert enc.wait()==0
  events=p.evaluate('finish()')
  for r in events:assert [a['kind'] for a in r]==['start','land','done']
  probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',str(path)]))
  stream=probe['streams'][0]
  assert int(stream['nb_read_frames'])==600 and stream['avg_frame_rate']=='60/1'
  (W/'logs/atlas-decode.json').write_text(json.dumps(dict(events=events,probe=probe),indent=2))
 finally:b.close()
