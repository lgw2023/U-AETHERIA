// A completed scan may contain art findings. Optionally gate checked playback
// with exit 2. Tool failures always exit 1 and never yield a completed summary.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright');

async function run(browser,file,out){
 const errors=[],results=[];
 const page=await browser.newPage({viewport:{width:1200,height:900}});
 await page.context().setOffline(true);
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('unexpected network')});
 await page.goto(pathToFileURL(file).href+'#test');
 await page.waitForFunction(()=>!!window.probe||document.querySelector('#status')?.textContent.includes('中止'));
 assert(await page.evaluate(()=>!!window.probe),await page.innerText('#status'));
 const count=await page.locator('#model option').count();
 assert(count>0);
 for(let i=0;i<count;i++)for(const research of [false,true]){
   const base=i+'-'+(research?'research':'checked');
   const data=await page.evaluate(async({i,research})=>{
     await window.probe.select(i,research);
     return window.probe.scan();
   },{i,research});
   assert.equal(data.research,research);
   assert(!data.probe);
   assert.equal(data.rows.length,241);
   assert(data.rows.every((r,n)=>r.index===n));
   fs.writeFileSync(path.join(out,base+'.json'),JSON.stringify(data,null,2));
   const issues=data.rows.filter(row=>row.findings.length);
   const first=issues[0]?.index??0;
   assert.equal(await page.inputValue('#seek'),String(first));
   await page.screenshot({path:path.join(out,base+'.png'),fullPage:true});
   const links=page.locator('#events button');
   assert.equal(await links.count(),data.byPart.length);
   for(const [j,item] of data.byPart.entries()){
     assert.equal(data.rows.find(r=>r.findings.some(f=>f.kind===item.kind&&f.parts.includes(item.id))).index,item.index);
     await links.nth(j).click();
     assert.equal(await page.inputValue('#seek'),String(item.index));
   }
   const through=issues.filter(r=>r.findings.some(f=>f.through>0));
   const summary={file:base,model:data.model,research,frames:data.rows.length,
     flagged:issues.length,first:issues[0]?.index??null,through:through.length,
     peak:data.peak,byPart:data.byPart,checked:{}};
   for(const kind of ['mesh','seam','cover','sole','recovery']){
     summary.checked[kind]=data.rows.filter(r=>Object.hasOwn(r.metrics,kind)).length;
   }
   results.push(summary);
   console.log(base,data.model,issues.length,through.length);
 }
 await page.locator('#seek').fill('10');
 await page.click('#next');assert.equal(await page.inputValue('#seek'),'11');
 await page.click('#prev');assert.equal(await page.inputValue('#seek'),'10');
 await page.click('#play');
 await page.waitForFunction(()=>document.querySelector('#seek').valueAsNumber>12);
 await page.click('#play');
 const paused=await page.inputValue('#seek');
 await page.waitForTimeout(150);
 assert.equal(await page.inputValue('#seek'),paused);
 await page.setViewportSize({width:390,height:850});
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 assert(await page.evaluate(()=>Object.values(window.probe.dispose()).every(v=>v===0)));
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'summary.json'),JSON.stringify({results,errors},null,2));
 return results;
}
(async()=>{
 const [file,out,flag]=process.argv.slice(2);
 assert(file&&out&&(!flag||flag==='--fail-on-findings'),'expected page, new output folder and optional --fail-on-findings');
 fs.mkdirSync(out);
 const browser=await chromium.launch({args:['--disable-background-networking']});
 try{
   const results=await run(browser,file,out);
   if(flag&&results.some(r=>!r.research&&r.flagged))process.exitCode=2;
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
