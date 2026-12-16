// Offline, no private recipes in source. Run on a generated compare page.
const {chromium}=require('playwright');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');

async function verify(browser,file){
  const page=await browser.newPage({viewport:{width:1220,height:840}});
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('network')});
  await page.goto(pathToFileURL(file).href+'#test');
  await page.waitForFunction(()=>window.probe||document.querySelector('#message').textContent);
  assert.equal(await page.innerText('#message'),'');
  const results=[];
  for(const research of [false,true]){
    await page.setChecked('#research',research);
    await page.click('#audit');
    const stats=await page.evaluate(()=>{
      const {sessions,seek,point,advance}=probe;
      seek(0);
      const raw=sessions.map(s=>s.renderer.read().slice());
      const models=sessions.map((s,i)=>{
        const pixels=raw[i],w=s.renderer.canvas.width;
        let y=0;
        while(y<pixels.length/4&&pixels[y*4+3]<128)y++;
        if(y===pixels.length/4)throw Error('invisible neutral');
        return {id:s.renderer.canvas.getAttribute('aria-label'),audit:s.report,coverage:s.coverage,
          active:false,changed:0,bottomRow:Math.floor(y/w),bottomChanges:0};
      });
      const impulses=new Map([[0,[.93,false]],[28,[-.8,true]],[33,[.46,true]],
        [36,[-.95,false]],[86,[.6,true]],[90,[.9,false]],[120,[.28,true]]]);
      let previous=probe.signal;
      for(let i=0;i<=240;i++){
        if(impulses.has(i))point(...impulses.get(i));
        advance(1/60);
        for(const k in previous)if(Math.abs(probe.signal[k]-previous[k])>.30)throw Error('signal jump');
        previous=probe.signal;
        for(const [j,s] of sessions.entries()){
          const m=models[j];
          if(s.coverage?.blocked && s.bindings.blink)throw Error('Blink was not isolated');
          const key=document.querySelector('#research').checked?'limits':'checked';
          for(const b of Object.values(s.bindings)){
            const v=s.values[b.parameter]??0;
            if(v<b[key][0]||v>b[key][1])throw Error('binding exceeded');
            if(v)m.active=true;
          }
          if(i%10!==0&&i!==125)continue;
          const p=s.renderer.read(),w=s.renderer.canvas.width;
          let changed=0,bottom=0;
          for(let n=0;n<p.length;n+=4){
            if(p[n]!==raw[j][n]||p[n+1]!==raw[j][n+1]||p[n+2]!==raw[j][n+2]||p[n+3]!==raw[j][n+3]){
              changed++;
              if(n<(m.bottomRow+3)*w*4)bottom++;
            }
          }
          m.bottomChanges=Math.max(m.bottomChanges,bottom);
          m.changed=Math.max(m.changed,changed);
          if(i===240&&changed)throw Error('stale pixels');
        }
      }
      if(probe.attention.active)throw Error('stale command');
      return models;
    });
    console.log(JSON.stringify({research,stats}));
    for(const model of stats){
      assert.equal(model.audit.failures,0);
      assert.equal(model.active,model.changed>0);
    }
    results.push(stats);
    // A real CSS pointer event in the opaque core, then a transparent corner.
    const canvas=page.locator('canvas').first();
    const points=await canvas.evaluate(c=>{
      const rect=c.getBoundingClientRect(),scale=Math.min(rect.width/c.width,rect.height/c.height);
      const pixels=probe.sessions[0].renderer.read();
      const pick=(x,y)=>({x:rect.width/2+(x+.5-c.width/2)*scale,
        y:rect.height/2+(c.height/2-y-.5)*scale});
      let opaque=null,empty=null;
      for(let y=2;y<c.height-2&&(!opaque||!empty);y++){
        for(let x=2;x<c.width-2&&(!opaque||!empty);x++){
          const i=y*c.width+x;
          const a=[i,i-2,i+2,i-2*c.width,i+2*c.width].map(j=>pixels[j*4+3]);
          if(a.every(v=>v>230))opaque??=pick(x,y);
          if(a.every(v=>!v))empty??=pick(x,y);
        }
      }
      return {opaque,empty};
    });
    for (const [kind,position] of Object.entries(points)) {
      if (!position) continue;
      await canvas.click({position});
      assert.equal(await page.evaluate(()=>probe.attention.touch),kind==='opaque');
    }
    await page.click('#reset');
    await page.click('#right');
    await page.waitForFunction(()=>probe.signal.gaze>.7);
    await page.click('#play');
    const age=await page.evaluate(()=>probe.attention.age);
    await page.waitForTimeout(130);
    assert.equal(await page.evaluate(()=>probe.attention.age),age);
    await page.screenshot({path:file+'.'+(research?'mixed':'limited')+'.png'});
    await page.click('#left');
    assert.equal(await page.evaluate(()=>probe.attention.age),0);
    await page.click('#play');
    await page.waitForFunction(()=>probe.signal.gaze<-.65);
    await page.click('#reset');
    assert.equal(await page.evaluate(()=>probe.attention.active),false);
    await page.click('#play');
    await page.waitForFunction(()=>probe.time>.1);
    await page.click('#tap');
    await page.waitForFunction(()=>probe.attention.active);
    await page.waitForFunction(()=>!probe.attention.active);
    assert(await page.evaluate(()=>probe.time>1.8));
    await page.click('#reset');
  }
  await page.setViewportSize({width:390,height:844});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await page.evaluate(()=>{
    const sessions=[...probe.sessions];
    probe.release();
    if(sessions.some(s=>s.renderer.resources.size))throw Error('leak');
  });
  assert.deepEqual(errors,[]);
  await page.close();
  return results;
}
(async()=>{
  assert(process.argv.length>2);
  const browser=await chromium.launch({args:['--enable-gpu','--use-angle=metal','--ignore-gpu-blocklist','--disable-background-networking']});
  try{for(const file of process.argv.slice(2))await verify(browser,file)}
  finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
