from viewer import *
with sync_playwright() as pw:
 b=pw.chromium.launch(headless=True,executable_path='/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',args=['--disable-background-networking'])
 try:
  p=b.new_page(viewport={'width':1100,'height':920});errors=[]
  p.on('pageerror',lambda e:errors.append(str(e)))
  p.goto((W/'负载对照.html').as_uri())
  assert p.locator('#gaps button').count()==12
  assert '73.5 ms' in p.inner_text('#details')
  p.screenshot(path='review/curves.png',full_page=True)
  p.click('#rss');p.locator('#index').fill('60')
  assert 'MiB' in p.inner_text('#sample')
  p.locator('#gaps button').first.click()
  assert '47.5 ms' in p.inner_text('#details')
  for n,peak in enumerate(['61.9','44.8','53.6','56.2']):
   p.select_option('#trial',index=n)
   assert peak in p.inner_text('#peaks')
  for w in (340,390,768):
   p.set_viewport_size(dict(width=w,height=760))
   assert p.evaluate('document.documentElement.scrollWidth')<=w
  assert not errors,errors
  print('PASS charts, 12 long gaps, four launches per version, CPU/RSS and mobile layout')
 finally:b.close()
