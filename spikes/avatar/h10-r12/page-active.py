from viewer import *
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 try:
  result=p.evaluate("""async()=>{
   const a=yaw,l=a.body.live,s=l.state,rig=a.body.books.rigs.P02
   const click=id=>document.getElementById(id).click()
   const wait=async f=>{
    for(let i=0;i<1400;i++){if(f())return;await sleep(20)}
    throw Error('timeout '+f+' '+JSON.stringify(s().leaf))
   }
   const sleep=t=>new Promise(ok=>setTimeout(ok,t))
   const rows=[],save=()=>rows.push({stamp:l.now,leaf:s().leaf,m:s().bookmark,draw:!!rig.motion,pose:a.body.prop})
   click('pageAction')
   await wait(()=>s().leaf?.tick>145&&rig.motion)
   click('hold');save()
   const paused=s().leaf.tick,start=l.now
   await sleep(460)
   if(s().leaf.tick!==paused||start!==l.now)throw Error('pause')
   click('hold');click('pageAction')
   await wait(()=>s().leaf.blocked);save()
   if(s().leaf.count||s().bookmark.line!==8||rig.motion)throw Error('withdraw')
   click('pageAction')
   await wait(()=>s().leaf.tick>400);save()
   click('portrait');await wait(()=>s().bookmark.mode==='listen')
   await sleep(1800);click('portrait');save()
   await wait(()=>s().leaf.count===1&&!s().leaf.active&&s().bookmark.mode==='read')
   save()
   if(s().bookmark.calls!==2||s().bookmark.line!==9||rig.motion)throw Error('landing')
   click('pageAction');await wait(()=>s().leaf.tick>230);save()
   const epoch=s().leaf.epoch
   click('closedBook');await sleep(300);save()
   if(s().leaf||a.body.prop!=='P03')throw Error('closed')
   click('openBook');await sleep(650);save()
   if(s().leaf.epoch<=epoch||s().leaf.count||s().leaf.active||rig.motion)throw Error('revived')
   click('pageAction');await wait(()=>s().leaf.tick>650)
   click('pageAction');await wait(()=>!s().leaf.active);save()
   if(s().leaf.count!==1||s().leaf.blocked)throw Error('late cancel')
   click('pageAction');await wait(()=>s().leaf.tick>152);save()
   const gl=a.body.gl
   if(gl.getError())throw Error('GL')
   a.retire();await sleep(300)
   if(s().leaf||a.player.active||a.player.callback||a.body.resources.some(([k,x])=>gl['is'+k](x)))throw Error('teardown')
   save()
   return rows
  }""")
  (W/'logs/page-active.json').write_text(json.dumps(result,indent=2))
  assert not errors,errors
  print('PASS',len(result))
 finally:b.close()
