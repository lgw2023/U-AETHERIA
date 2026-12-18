from viewer import *
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 try:
  rows=p.evaluate("""async()=>{
   const a=yaw,l=a.body.live,rows=[],sleep=t=>new Promise(ok=>setTimeout(ok,t))
   const click=id=>document.getElementById(id).click(),s=l.state
   const save=()=>rows.push({stamp:l.now,pose:a.body.prop,mark:s().bookmark,closure:s().closure,kind:s().kind,phase:s().phase})
   async function wait(fn){
    for(let k=0;k<2400;k++){if(fn())return;await sleep(20)}
    throw Error('timeout '+fn+JSON.stringify(s()))
   }
   await wait(()=>s().bookmark?.fix>2)
   click('lastPage');if(!s().lastPage)throw Error('last')
   click('lastPage');if(s().lastPage)throw Error('toggle')
   click('finish');await wait(()=>s().closure?.ticks>150)
   click('hold');const m=l.now;save();await sleep(410)
   if(l.now!==m)throw Error('pause')
   click('hold');click('portrait');await sleep(710);click('portrait');save()
   await wait(()=>s().closure.done);save()
   if(s().bookmark||s().leaf||a.body.prop!=='P03')throw Error('late cue')
   click('openBook');await sleep(500)
   click('pageAction');await wait(()=>s().leaf?.tick>180)
   click('finish');save()
   await wait(()=>s().closure?.stage==='fold');save()
   if(s().closure.landed)throw Error('withdraw')
   click('closedBook');await sleep(150);click('openBook')
   await sleep(200);click('pageAction');await wait(()=>s().leaf?.tick>665)
   click('finish');await wait(()=>s().closure.done);save()
   if(s().closure.landed!==1||a.body.prop!=='P03'||s().kind!=='listen')throw Error('late landing')
   click('openBook');await sleep(250);click('finish');await wait(()=>s().closure.ticks>70)
   save()
   const gl=a.body.gl
   if(gl.getError())throw Error('gl')
   a.retire();await sleep(200)
   if(s().closure||s().leaf||a.player.active||a.player.callback||a.body.resources.some(([k,x])=>gl['is'+k](x)))throw Error('retire')
   return rows
  }""")
  assert not errors,errors
  (W/'logs/close-active.json').write_text(json.dumps(rows,indent=1))
  print('PASS',len(rows))
 finally:b.close()
