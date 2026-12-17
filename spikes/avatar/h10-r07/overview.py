from viewer import *
from pathlib import Path
from urllib.parse import unquote,urlparse
with sync_playwright() as pw:
 b=pw.chromium.launch(headless=True,executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--use-angle=metal','--disable-background-networking'])
 try:
  p=b.new_page(viewport={'width':1350,'height':940})
  err=[]
  p.on('pageerror',lambda e:err.append(str(e)))
  p.goto((W/'H系列进度.html').as_uri())
  def wait(sec):
   p.wait_for_function("t=>{const v=document.querySelector('video');return v.readyState>=2&&!v.seeking&&Math.abs(v.currentTime-t)<.003}",arg=sec)
  wait(3.4)
  p.screenshot(path='review/archive.png')
  p.click('[data-time="5.90"]');wait(5.9)
  p.click('#zoom')
  p.click('#old');wait(5.9)
  must(p.evaluate("document.querySelector('#window').classList.contains('old') && document.querySelector('video').currentTime===5.9"),'old source')
  old=p.locator('#window').screenshot()
  p.click('#new');wait(5.9)
  new=p.locator('#window').screenshot(path='review/zoom.png')
  must(p.evaluate("!document.querySelector('#window').classList.contains('old') && document.querySelector('video').currentTime===5.9"),'new source')
  p.click('#next');wait(355/60)
  p.click('#prev');wait(354/60)
  p.click('#play');p.wait_for_function("document.querySelector('video').currentTime>6.5")
  p.click('#play');must(p.evaluate("document.querySelector('video').paused"),'pause')
  p.click('#zoom')
  for sec in ['7.533333','9.40']:
   p.click(f'[data-time="{sec}"]');wait(round(float(sec)*60)/60)
  files=[]
  for i in range(6):
   p.locator('#boards button').nth(i).click()
   files.append(p.evaluate("""async()=>{const img=document.querySelector('img');await img.decode();return [img.src,img.naturalWidth,img.naturalHeight]}"""))
  must(len(set(x[0] for x in files))==6 and min(x[1] for x in files)>1000,'boards')
  for f in p.evaluate("Array.from(document.links,a=>a.href)"):
   must(Path(unquote(urlparse(f).path)).exists(),f)
  p.evaluate('scrollTo(0,0)')
  for w,h in [(1000,800),(768,920),(390,844),(340,730)]:
   p.set_viewport_size(dict(width=w,height=h))
   dims=p.evaluate("""()=>[document.documentElement.scrollWidth,document.getElementById('window').getBoundingClientRect().width]""")
   print(w,h,dims,flush=True)
   must(dims[0]<=w,'layout')
   if w==390:p.screenshot(path='review/phone.png')
  p.goto((W/'review-layers.html').as_uri())
  p.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
  must(p.locator('img').count()==4,'layers')
  p.set_viewport_size(dict(width=1050,height=890))
  p.wait_for_timeout(250)
  p.screenshot(path='review/strips.png')
  p.goto((W/'grip.html').as_uri())
  p.wait_for_function("document.querySelectorAll('svg circle').length===24")
  p.locator('input').fill('100')
  must('0.00' not in p.locator('output').first.inner_text(),'contact projection')
  p.click('#reset')
  must('0.00' in p.locator('output').first.inner_text(),'contact reset')
  p.click('#play');p.wait_for_timeout(700);p.click('#play')
  p.screenshot(path='review/grip.png')
  p.set_viewport_size(dict(width=360,height=820))
  must(p.evaluate('document.documentElement.scrollWidth<=360'),'grip layout')
  p.set_viewport_size(dict(width=1100,height=890))
  p.goto((W/'手书分层.html').as_uri())
  for key,n in [('closed',21),('open',23)]:
   p.click('#'+key)
   for suffix in ['-source','-mask','']:
    p.select_option('#mode',value=suffix)
    p.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
    must(p.locator('#tiles img').count()==n-int(key=='closed' and bool(suffix)),key)
   p.locator('#frames button').nth(3).click()
   p.wait_for_function("document.querySelector('#render img').naturalWidth==1200")
   must(p.locator('svg circle').count()==8,'markers')
   p.screenshot(path='review/layers-'+key+'.png')
   p.click('#points');must(p.locator('svg circle').count()==0,'off')
   p.click('#points')
  p.goto((W/'透明检查.html').as_uri())
  for key in ['closed','open']:
   p.click('#'+key)
   for frame in ([390,452,569,755,840,989] if key=='open' else [390,452,569]):
    p.locator('input').fill(str(frame))
    p.evaluate("Promise.all([...document.images].map(i=>i.decode()))")
    must(p.evaluate("[...document.images].every(i=>i.naturalWidth===600&&i.naturalHeight===800)"),key)
   p.screenshot(path='review/matte-'+key+'.png')
  must(not err,err)
  print(files)
 finally:b.close()
