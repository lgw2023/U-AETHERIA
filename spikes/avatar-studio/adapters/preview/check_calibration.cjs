// Exercise the ordinary offline UI including its exported evidence.
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright');

async function check(page,file,out){
 const errors=[],results=[];
 await page.context().setOffline(true);
 page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('unexpected network')});
 await page.goto(pathToFileURL(file).href);
 const items=await page.evaluate(()=>JSON.parse(document.querySelector('#items').textContent)
   .map(({inputHash,model})=>({inputHash,id:model.id,recipeHash:model.recipeHash,manifest:model.manifest})));
 assert(items.length);
 for(const [i,item] of items.entries())for(const research of [false,true]){
   const key=i+'-'+(research?'research':'checked');
   await page.selectOption('#model',{index:i});
   await page.setChecked('#research',research);
   await page.waitForFunction(()=>!document.querySelector('#fit').disabled);
   assert(await page.isDisabled('#apply'));
   assert(await page.isDisabled('#save'));
   await page.click('#fit');
   await page.waitForFunction(()=>!document.querySelector('#save').disabled||
     document.querySelector('#status').textContent.includes('中止'),null,{timeout:180000});
   assert(await page.isEnabled('#save'),await page.innerText('#status'));
   const download=page.waitForEvent('download');
   await page.click('#save');
   const target=path.join(out,key+'.json');
   await (await download).saveAs(target);
   const data=JSON.parse(fs.readFileSync(target));
   assert.equal(data.model,item.id);
   assert.equal(data.research,research);
   assert.match(data.inputHash,/^[a-f0-9]{64}$/);
   for(const k of ['inputHash','recipeHash','manifest'])assert.equal(data[k],item[k]);
   const available=data.fit.state==='sampled';
   assert.equal(await page.isEnabled('#apply'),available);
   assert(!await page.isChecked('#apply'));
   const tracks={};
   for(const name of ['mixed','alternate','boundary']){
     const {raw,candidate,comparison}=data.tracks[name];
     await page.selectOption('#track',name);
     assert.equal(raw.rows.length,241);
     const first=raw.rows.find(r=>r.findings.length)?.index??0;
     assert.equal(+await page.inputValue('#seek'),first);
     const before=raw.rows.filter(r=>r.findings.length).length;
     tracks[name]={before,first:raw.byPart};
     if(!available){assert.equal(candidate,null);continue}
     assert.equal(candidate.rows.length,raw.rows.length);
     for(const [j,r] of candidate.rows.entries()){
       assert.equal(r.index,j);
       assert.equal(r.phase,raw.rows[j].phase);
       assert.deepEqual(Object.keys(r.values),Object.keys(raw.rows[j].values));
       for(const [k,v] of Object.entries(r.values)){
         const x=raw.rows[j].values[k];
         assert(Math.sign(v)===Math.sign(x)&&Math.abs(v)<=Math.abs(x));
       }
     }
     assert.equal(comparison.before,before);
     assert.equal(comparison.after,candidate.rows.filter(r=>r.findings.length).length);
     Object.assign(tracks[name],{after:comparison.after,remaining:candidate.byPart,motion:comparison.motion});
     await page.check('#apply');
     assert.equal(+await page.inputValue('#seek'),first);
     assert.match(await page.innerText('#mode'),/候选/);
     if(name==='mixed')await page.screenshot({path:path.join(out,key+'.png'),fullPage:true});
     if(data.selection==='restored'){
       assert(await page.isVisible('#local'));
       await page.selectOption('#version','legacy');
       assert.equal(+await page.inputValue('#seek'),first);
       assert(await page.isVisible('#actor'));
       assert.match(await page.innerText('#mode'),/Lab33/);
       await page.selectOption('#version','current');
       assert.match(await page.innerText('#mode'),/Lab34/);
     }else assert(await page.isDisabled('#version'));
     await page.uncheck('#apply');
     assert.equal(+await page.inputValue('#seek'),first);
   }
   results.push({key,model:data.model,research,status:data.status,selection:data.selection,axes:data.fit.axes,tracks});
   console.log(key,data.model,data.status);
 }
 assert.deepEqual(errors,[]);
 fs.writeFileSync(path.join(out,'summary.json'),JSON.stringify(results,null,2));
}
(async()=>{
 const [file,out,backend]=process.argv.slice(2);
 assert(!backend||backend==="metal");
 fs.mkdirSync(out);
 const args=['--disable-background-networking'];
 if(backend)args.push('--enable-gpu','--use-angle=metal');
 const browser=await chromium.launch({args});
 try{
   const page=await browser.newPage({viewport:{width:1280,height:960}});
   const gpu=await page.evaluate(()=>{
     const g=document.createElement('canvas').getContext('webgl2');
     return g.getParameter(g.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
   });
   fs.writeFileSync(path.join(out,'gpu.txt'),gpu);
   if(backend)assert.match(gpu,/Metal/);
   await check(page,file,out);
 }
 finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
