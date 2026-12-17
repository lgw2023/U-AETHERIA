from viewer import *
from pathlib import Path
import base64,subprocess
from PIL import Image
import numpy as np

def video(p):
 path=W/'review/turn.mp4'
 p.evaluate("""()=>{
  const {sim,reset}=labTest;reset(0);labTest.sim.event('play')
  const out=document.createElement('canvas')
  out.width=1400;out.height=800
  const c=out.getContext('2d'),el=id=>document.getElementById(id)
  const caption=(text,y,font,color='#f4e9d3')=>{c.font=font;c.fillStyle=color;c.fillText(text,950,y)}
  window.movieFrame=i=>{
   const {sim,draw}=labTest
   if(i)sim.step(2)
   const hit=Math.round(Lab.times.sweep*60)
   if(i===hit||i===hit+108)sim.event('call')
   draw()
   c.fillStyle='#1d1b26';c.fillRect(0,0,1400,800)
   c.drawImage(el('scene'),0,0,962,788)
   c.drawImage(el('guide'),0,0,962,788)
   c.drawImage(el('cross'),950,239,420,216)
   caption('栖光    /    H10  R11     ·     几何试验',80,'22px Songti SC','#efc78b')
   caption(el('phase').textContent,155,'44px Songti SC')
   caption(el('message').textContent,207,'23px PingFang SC','#72dac7')
   caption(el('left').textContent+'　　　 '+el('right').textContent,504,'22px PingFang SC')
   caption(el('bookmark').textContent,580,'30px Songti SC')
   caption(el('fix').textContent,625,'19px PingFang SC')
   caption((i/60).toFixed(2)+' s   /   60 fps',708,'18px Menlo','#efc78b')
   c.font='20px PingFang SC';c.fillStyle='#c1bacd'
   c.fillText('P02 触点与骨架代理    /    指腹沿页缘托送，未接入角色',55,744)
   return out.toDataURL('image/jpeg',.97).split(',')[1]
  }
 }""")
 with subprocess.Popen(['ffmpeg','-v','error','-y','-f','image2pipe','-vcodec','mjpeg','-framerate','60','-i','-',
    '-c:v','libx264','-preset','fast','-threads','3','-crf','15','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE) as enc:
  for i in range(19*60):enc.stdin.write(base64.b64decode(p.evaluate('i=>movieFrame(i)',i)))
  enc.stdin.close()
  assert enc.wait()==0
 state=p.evaluate('labTest.sim.status()')
 assert state['count']==1 and state['mark']['calls']==2 and state['mark']['mode']=='read'
 probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries','stream=width,height,avg_frame_rate,nb_read_frames','-of','json',str(path)]))
 stream=probe['streams'][0]
 assert int(stream['nb_read_frames'])==1140 and stream['avg_frame_rate']=='60/1'
 (W/'logs/turn-decode.json').write_text(json.dumps(dict(state=state,probe=probe),indent=2))

def pixels(p):
 # Depth competition over exactly the same samples. Isolate sheet and
 # covers to measure how many paper pixels are actually occluded.
 return p.evaluate("""()=>{
 const {gl,render}=labTest.renderer,{width:w,height:h}=gl.canvas
 function snap(s,opts){
  render(s,opts)
  const data=new Uint8Array(4*w*h)
  gl.readPixels(0,0,w,h,gl.RGBA,gl.UNSIGNED_BYTE,data)
  if(gl.getError())throw Error('readback')
  return data
 }
 const rows=[]
 for(const t of [0,...[0,.08,.19,.33,.49,.61,.81,1].map(k=>Lab.times.lift+k*(Lab.times.land-Lab.times.lift))]){
  labTest.reset(Math.round(t*120))
  const s=labTest.sample.shape
  const bare=snap(s,{hand:false,covers:false}),both=snap(s,{hand:false})
  const cover=snap(s,{hand:false,paper:false}),all=snap(s,{}),reverse=snap(s,{reverse:true})
  let area=0,behind=0,visible=0,hand=0,diff=0,front=0,back=0
  for(let j=0;j<all.length;j+=4){
   if(bare[j+3]===255){
    area++
    if(cover[j+3]===255&&both[j]===cover[j])behind++
    if(both[j]===bare[j]){
     visible++
     if(bare[j+1]>190)front++
     if(bare[j+1]<150)back++
    }
    if(all[j]!==both[j])hand++
   }
   if(all[j]!==reverse[j]||all[j+1]!==reverse[j+1])diff++
  }
  rows.push({t,area,behind,visible,hand,diff,front,back})
 }
 labTest.draw();return rows
}""")

def controls(p):
 p.set_viewport_size(dict(width=1320,height=990))
 p.fill('#time',str(round(p.evaluate('Lab.times.sweep*120'))))
 p.screenshot(path='review/folio.png',full_page=True)
 p.click('#zoom');p.click('#cover');p.click('#marks')
 p.screenshot(path='review/pinch.png',full_page=True)
 p.click('#zoom');p.click('#cover');p.click('#marks')
 p.click('[data-key=release]')
 tick=p.evaluate('labTest.sample.tick')
 p.click('#inside')
 assert p.is_visible('#atlas') and p.evaluate('labTest.sample.tick')==tick
 p.screenshot(path='review/inside.png',full_page=True)
 p.click('#inside')
 assert not p.is_visible('#atlas')
 p.select_option('#policy','hold')
 p.click('[data-key=sweep]');p.click('#call')
 p.wait_for_function('labTest.sample.velocity===0')
 p.click('#call');p.click('#play')
 state=p.evaluate('labTest.sim.status()')
 assert state['paused'] and state['mark']['calls']==2
 p.wait_for_timeout(200)
 assert state==p.evaluate('labTest.sim.status()')
 p.click('#play')
 p.wait_for_function('labTest.sample.mark.mode==="read" && labTest.sample.velocity===1')
 p.click('#pose');assert p.evaluate('labTest.sim.status().disposed')
 p.click('#reset');p.click('#exit');assert p.evaluate('labTest.sim.status().reason==="exit"')
 p.select_option('#policy','settle')
 p.click('[data-key=reach]');p.click('#cancel')
 p.wait_for_function('labTest.sample.blocked')
 p.click('#retry');p.wait_for_function('labTest.sample.serial===2')
 p.click('#play')
 p.click('#short')
 assert p.evaluate('labTest.sample.reversing')
 p.evaluate('''()=>{cancelAnimationFrame(frameId);const t=labTest.sample.tick;animate(last-1);if(labTest.sample.tick!==t)throw Error("clock moved backwards")}''')
 p.wait_for_function('labTest.sample.blocked')
 assert p.evaluate('labTest.sample.count===0 && labTest.sample.mark.line===8')
 p.click('#reset')
 for width in (375,340,820,950):
  p.set_viewport_size(dict(width=width,height=900))
  assert p.evaluate('document.documentElement.scrollWidth<=innerWidth'),width
  if width==375:p.screenshot(path='review/folio-mobile.png',full_page=True)
 p.set_viewport_size(dict(width=1380,height=980))

with sync_playwright() as pw:
 b=pw.chromium.launch(headless=True,executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking'])
 try:
  p=b.new_page(viewport=dict(width=1320,height=990))
  errors=[]
  p.on('pageerror',lambda e:(print(str(e),flush=True),errors.append(str(e))))
  p.goto((W/'翻页与接读.html').as_uri())
  assert not errors,errors
  if '--film' in sys.argv:video(p)
  else:
   rows=pixels(p)
   (W/'logs/lab-pixels.json').write_text(json.dumps(rows,indent=2))
   print(rows,flush=True)
   assert min(x['behind'] for x in rows)>0 and max(x['diff'] for x in rows)<12
   assert all(max(x[k] for x in rows)>50 for k in ('front','back','hand'))
   controls(p)
   p.goto((W/'夹页配准.html').as_uri())
   p.wait_for_function("window.pickup!==undefined")
   p.click('#views button:nth-child(2)');p.click('#parts button:last-child')
   p.screenshot(path='review/contact-proof.png',full_page=True)
   assert p.locator('#marks').get_attribute('points')
   p.click('#views button:last-child')
   assert p.locator('#diff').get_attribute('opacity')=='1'
   p.set_viewport_size(dict(width=360,height=860))
   assert p.evaluate('document.documentElement.scrollWidth<=innerWidth')
  assert not errors,errors
  print('PASS')
 finally:b.close()
