from viewer import *
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 rows=[]
 try:
  for w,h in [(1150,850),(1100,720),(800,720),(390,844),(960,800),(1150,780)]:
   p.set_viewport_size(dict(width=w,height=h))
   row=p.evaluate("""()=>{const a=document.getElementById('desk').getBoundingClientRect()
    return {scroll:document.documentElement.scrollWidth,top:a.top,bottom:a.bottom,
      caption:document.getElementById('lastPage').clientHeight,full:document.getElementById('figure').width}}""")
   rows.append([w,h,row]);print(w,h,row)
   assert row['full']==1200 and row['scroll']<=w and row['top']>=0 and (w<761 or row['bottom']<=h)
   if w in (1150,800):p.screenshot(path=f'logs/menu-{w}-{h}.png')
 finally:b.close()
(W/'logs/panel-check.json').write_text(json.dumps(rows,indent=1))
