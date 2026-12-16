// Exercise generated offline pages without publishing the input textures.
const {chromium} = require('playwright');
const {pathToFileURL} = require('node:url');
const assert = require('node:assert/strict');

async function check(browser, file) {
  const page = await browser.newPage({viewport:{width:1120,height:810}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message.slice(0,160)));
  page.on('request', r => {if (/^https?:/.test(r.url())) errors.push('Network access')});
  await page.goto(pathToFileURL(file).href+'#test');
  await page.waitForFunction(() => !!window.probe || document.querySelector('#message').textContent, null, {timeout:15000});
  assert.equal(await page.innerText('#message'), '');
  const results = [];
  for (const research of [false,true]) {
    await page.setChecked('#research',research);
    const metrics = await page.evaluate(() => {
      const {sessions,seek} = window.probe;
      seek(0);
      const neutral = sessions.map(s=>s.renderer.read().slice());
      const changed = sessions.map(()=>0);
      for (let frame=0;frame<=480;frame++) {
        seek(frame/60);
        if (frame % 30 !== 0 && frame !== 173) continue;
        sessions.forEach(({renderer},i)=>{
          const rgba=renderer.read();
          let n=0;
          for(let j=0;j<rgba.length;j+=4) {
            if (rgba[j]!==neutral[i][j] || rgba[j+1]!==neutral[i][j+1] ||
                rgba[j+2]!==neutral[i][j+2] || rgba[j+3]!==neutral[i][j+3]) n++;
          }
          if ((frame===0 || frame===480) && n) throw Error('Loop drift');
          changed[i]=Math.max(n,changed[i]);
        });
      }
      seek(1.7);
      return {changed, expected:sessions.map(s=>Object.values(s.bindings).some(b=>
        b[document.querySelector('#research').checked?'limits':'checked'].some(v=>v!==0)))};
    });
    assert.deepEqual(metrics.changed.map(n=>n>0),metrics.expected);
    results.push({research,...metrics});
    await page.screenshot({path:file+'.'+(research?'research':'default')+'.png'});
  }
  await page.click('#reset');
  await page.click('#play');
  await page.waitForFunction(()=>document.querySelector('#time').valueAsNumber>.1);
  await page.click('#play');
  const t=await page.inputValue('#time');
  await page.waitForTimeout(100);
  assert.equal(await page.inputValue('#time'),t);
  await page.locator('#time').press('End');
  assert.equal(await page.inputValue('#time'),'8');
  await page.click('#reset');
  assert.equal(await page.inputValue('#time'),'0');
  await page.setViewportSize({width:390,height:844});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  assert(await page.evaluate(()=>{
    const sessions=[...probe.sessions];
    probe.release();
    return sessions.every(s=>s.renderer.resources.size===0);
  }));
  assert.deepEqual(errors,[]);
  await page.close();
  return results;
}
(async()=>{
  const browser = await chromium.launch({args:['--enable-gpu','--use-angle=metal','--ignore-gpu-blocklist','--disable-background-networking']});
  try {
    assert(process.argv.length>2);
    for (const file of process.argv.slice(2)) console.log(JSON.stringify({file,results:await check(browser,file)}));
  } finally {await browser.close()}
})().catch(error=>{console.error(String(error).slice(0,350));process.exitCode=1});
