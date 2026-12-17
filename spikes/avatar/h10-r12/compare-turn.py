"""Locked camera and matching physical clock from the first frame, without retiming."""
from viewer import *
from catalog import load
import base64,subprocess
verifyBase()
path=W/'review/tempo.mp4'
with sync_playwright() as pw:
 b=pw.chromium.launch(headless=True,executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking'])
 try:
  p=b.new_page()
  p.add_script_tag(content=(READ10/'lab-data.js').read_text())
  p.evaluate('window.Old=Lab; true')
  for f in ['lab-data.js','leaf-render.js']:p.add_script_tag(path=str(W/f))
  p.evaluate("""()=>{
   const sheet=document.createElement('canvas')
   sheet.width=1600;sheet.height=800
   const c=sheet.getContext('2d')
   const arms=[Old,Lab].map((library,i)=>{
    const sim=library.create()
    sim.until(s=>s.active)
    const canvas=document.createElement('canvas');canvas.width=1443;canvas.height=1182
    const renderer=leafRenderer(canvas)
    return {sim,canvas,renderer,library}
   })
   const label=(word,x,y,size,col='#f7e9d6')=>{c.fillStyle=col;c.font=size+'px PingFang SC';c.fillText(word,x,y)}
   window.finalize=()=>arms.map(({sim,renderer})=>{renderer.destroy();return sim.log})
   window.renderPair=i=>{
    c.fillStyle='#191822';c.fillRect(0,0,1600,800)
    for(const [j,{sim,canvas,renderer,library}] of arms.entries()){
     if(i)sim.step(2)
     const {shape,active,tick,mark,count}=sim.view()
     renderer.render(shape)
     const x=j*800
     c.drawImage(canvas,x,62,800,655)
     label(j?'R11    /    托送过脊':'R10    /    提早松手',x+42,62,27,j?'#83dece':'#edc491')
     label(!active?'持续阅读':shape.g.grip===1?'夹页':shape.g.push===1?'托送':shape.g.progress===1?'已落页':shape.g.progress>0?'翻动':'准备',x+620,62,24)
     label('第 '+(Math.floor(mark.line/9)+1)+' 页　·　第 '+(mark.line%9+1)+' 行',x+42,711,22)
     label((tick/120).toFixed(2)+' / '+library.times.read.toFixed(2)+' s',x+534,711,20)
     c.fillStyle='#433e50';c.fillRect(x+42,659,710,5)
     c.fillStyle=j?'#83dece':'#edc491';c.fillRect(x+42,659,710*tick/120/library.times.read,5)
    }
    c.fillStyle='#4a4354';c.fillRect(799,32,1,688)
    label('P02　几何代理    /    同一页末起点    /    无呼唤    /    60 FPS　1×',42,765,20,'#bcb4c8')
    label('实时时钟　'+(i/60).toFixed(2)+' s',1300,765,20,'#bcb4c8')
    return sheet.toDataURL('image/jpeg',.98).split(',')[1]
   }
  }""")
  with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-','-c:v','libx264','-preset','fast','-threads','3','-crf','15','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE) as enc:
   for i in range(1140):enc.stdin.write(base64.b64decode(p.evaluate('i=>renderPair(i)',i)))
   enc.stdin.close()
   assert enc.wait()==0
  events=p.evaluate('finalize()')
  for log in events:assert [s['kind'] for s in log]==['start','land','done']
  assert events[0][-1]['tick']==1048 and events[1][-1]['tick']<1048
  probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',str(path)]))
  stream=probe['streams'][0]
  assert int(stream['nb_read_frames'])==1140 and stream['avg_frame_rate']=='60/1'
  (W/'logs/tempo-decode.json').write_text(json.dumps(dict(events=events,probe=probe),indent=2))
 finally:b.close()
