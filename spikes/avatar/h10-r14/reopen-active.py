from viewer import *
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 try:
  rows=p.evaluate("""async()=>{
   const a=yaw,l=a.body.live,rows=[],sleep=t=>new Promise(ok=>setTimeout(ok,t))
   const button=id=>document.getElementById(id),click=id=>button(id).click(),s=l.state
   const cursor=m=>JSON.stringify([m.line,m.index,m.u,m.fix,m.action,m.remaining])
   const save=()=>rows.push({stamp:l.now,pose:a.body.prop,mark:s().bookmark,closure:s().closure,kind:s().kind,cue:button('finish').textContent})
   async function wait(fn){
    for(let k=0;k<1350;k++){if(fn())return;await sleep(20)}
    throw Error('timeout '+fn+JSON.stringify(s()))
   }
   await wait(()=>s().bookmark?.line>=1)
   for(const called of [false,true]){
    const original=cursor(s().bookmark)
    save();click('finish')
    await wait(()=>s().closure?.done);save()
    if(button('finish').textContent!=='打开书接读'||a.body.prop!=='P03')throw Error('button')
    click('finish')
    await wait(()=>s().closure?.opening&&s().closure.ticks<490)
    click('hold');const paused=JSON.stringify(s());save();await sleep(420)
    if(paused!==JSON.stringify(s()))throw Error('pause')
    click('hold')
    if(called){click('portrait');await sleep(2050);click('portrait')}
    await wait(()=>!s().closure);save()
    if(a.body.prop!=='P02'||cursor(s().bookmark)!==original)throw Error('bookmark')
    if(s().bookmark.mode!==(called?'listen':'seek'))throw Error('attention')
    await wait(()=>s().bookmark.mode==='seek')
    if(cursor(s().bookmark)!==original)throw Error('moved during call')
    await wait(()=>s().bookmark.mode==='read'&&cursor(s().bookmark)!==original);save()
   }
   click('finish');await wait(()=>s().closure?.done);click('finish')
   await wait(()=>s().closure?.opening&&s().closure.ticks<455)
   const gl=a.body.gl
   if(gl.getError())throw Error('gl')
   a.retire();await sleep(200)
   if(s().closure||s().leaf||a.player.active||a.player.callback||a.body.resources.some(([k,x])=>gl['is'+k](x)))throw Error('retire')
   return rows
  }""")
  assert not errors,errors
  (W/'logs/reopen-active.json').write_text(json.dumps(rows,indent=1,ensure_ascii=False))
  print('PASS',len(rows))
 finally:b.close()
