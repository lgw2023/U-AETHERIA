// Offline acceptance on the user's own generated pages. JSON to stdout.
const {chromium}=require('playwright');
const assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
async function check(browser,file){
 const page=await browser.newPage({viewport:{width:1140,height:800}});
 const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('unexpected network')});
 await page.context().setOffline(true);
 await page.goto(pathToFileURL(file).href+'#test');
 await page.waitForFunction(()=>window.probe||document.querySelector('#message').textContent.includes('中止'));
 assert(await page.evaluate(()=>!!window.probe),await page.innerText('#message'));
 const reports=[];
 for(const research of [false,true]){
   await page.setChecked('#research',research);
   const result=await page.evaluate(()=>{
     const {draw,sessions}=window.probe;
     draw(0);
     const base=sessions.map(s=>s.renderer.read().slice());
     const report=sessions.map(s=>({id:s.model.id,updates:s.track.at(-1).updates,
       changed:0,worstHold:0,sampled:0}));
     for(let i=0;i<=480;i++){
       draw(i);
       for(const [j,s] of sessions.entries()){
         const {reference,held}=s.track[i],r=report[j];
         for(const b of Object.values(s.model.bindings)){
           const v=held[b.parameter]??0,ref=reference[b.parameter]??0;
           const [lo,hi]=document.querySelector('#research').checked?b.limits:b.checked;
           if(!Number.isFinite(v)||v<lo||v>hi)throw Error('binding bounds');
           r.worstHold=Math.max(r.worstHold,Math.abs(v-ref));
         }
         if(i%30)continue;
         r.sampled++;
         const image=s.renderer.read();
         let changed=0;
         for(let k=0;k<image.length;k+=4){
           for(let c=0;c<4;c++)if(image[k+c]!==base[j][k+c]){changed++;break}
         }
         if((i===480||r.updates===1)&&changed)throw Error('neutral drift');
         r.changed=Math.max(r.changed,changed);
       }
     }
     return report;
   });
   reports.push({research,result});
   await page.locator('#seek').evaluate(el=>{el.value=242;el.dispatchEvent(new Event('input'))});
   await page.check('#full');
   assert(await page.evaluate(()=>window.probe.sessions.every(s=>s.last===s.track[242].reference)));
   await page.uncheck('#full');
   await page.click('#reset');
   assert.equal(await page.inputValue('#seek'),'0');
 }
 await page.click('#play');
 await page.waitForFunction(()=>document.querySelector('#seek').valueAsNumber>4);
 await page.click('#play');
 const paused=await page.inputValue('#seek');
 await page.waitForTimeout(100);
 assert.equal(await page.inputValue('#seek'),paused);
 await page.setViewportSize({width:390,height:844});
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 assert(await page.evaluate(()=>{
   const renderers=window.probe.sessions.map(s=>s.renderer);
   window.probe.release();
   return renderers.every(r=>Object.values(r.ownership()).every(v=>v===0));
 }));
 assert.deepEqual(errors,[]);
 await page.close();
 return reports;
}
(async()=>{
 const files=process.argv.slice(2);
 assert(files.length,'expected local presence page');
 const browser=await chromium.launch({args:['--disable-background-networking']});
 try{
   const results=[];
   for(const file of files)results.push(await check(browser,file));
   console.log(JSON.stringify(results,null,2));
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
