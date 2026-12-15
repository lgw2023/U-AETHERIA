// Real on-device WebGL2 readback. The independent whole-source oracle is
// test-only. It never enters the distributable offline review page.
const fs=require('node:fs'), {join,resolve}=require('node:path'), {pathToFileURL}=require('node:url');
const {chromium}=require('playwright'), assert=require('node:assert/strict');
const root=resolve(process.argv[2]), evidence=join(root,'evidence');
const png=raw=>Buffer.from(raw.split(',')[1],'base64');
const write=(name,data)=>fs.writeFileSync(join(evidence,name),data,{flag:'wx'});
async function test(browser){
 const page=await browser.newPage({viewport:{width:1180,height:800},reducedMotion:'reduce'});
 const errors=[];
 page.on('pageerror',e=>errors.push(e.message.slice(0,300)));
 page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push('unexpected network')});
 await page.goto(pathToFileURL(join(root,'Feiyu.html')).href+'#test');
 await page.waitForFunction(()=>window.probe,null,{timeout:12000});
 await page.screenshot({path:join(evidence,'review.png')});
 const original=fs.readFileSync(join(root,'packages/current/reference.png')).toString('base64');
 const weights=JSON.parse(require('node:child_process').execFileSync('python',['-c',
   'import json;from adapters.feiyu.rig import skin;print(json.dumps([skin(x,y) for y in [*range(0,1441,36),1448] for x in [*range(0,1081,36),1086]]))']));
 const report=await page.evaluate(async ({original,weights})=>{
   const {renderer:r,evaluator,at,draw,model:{recipe,geometry}}=window.probe;
   const gl=r.gl,W=1086,H=1448;
   const name=gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
   const ref=new r.constructor(document.createElement('canvas'));
   const xs=Array.from({length:31},(_,i)=>i*36).concat(W);
   const ys=Array.from({length:41},(_,i)=>i*36).concat(H);
   const vertices=[],triangles=[],c=xs.length;
   for(const [j,y] of ys.entries())for(const [i,x] of xs.entries()){
     const a=vertices.length;vertices.push([x,y]);
     if(i<c-1&&j<ys.length-1)triangles.push([a,a+1,a+c],[a+1,a+c+1,a+c]);
   }
   const unit=[1,0,0,0,1,0],id='oracle';
   const mesh={vertices,triangles,grid:[xs.length,ys.length]};
   await ref.load([W,H],[{id,bounds:[0,0,W,H],geometry:mesh,deformation:{}}],()=>({key:id,url:'data:image/png;base64,'+original}));
   const oracle=new evaluator.constructor(recipe,{joint_order:geometry.joint_order,parts:[
     {id,weights:{base:1},pivot_point:[0,0],geometry:mesh,neutral_opacity:1,
        deformation:{max_offset_px:180,vertex_weights:weights}}]});
   const neutral=r.read().slice();
   let footChanges=0,peakRGB=0,peakAlpha=0,significant=0,maxEdgeAlpha=0,maxMoved=0,neutralMismatch=0;
   const poses=[{},...Array.from({length:48},(_,i)=>at(i/6)),...Object.keys(recipe.parameters).flatMap(k=>[{[k]:1},{[k]:-1}])];
   for(const [index,v] of poses.entries()){
     const frame=evaluator.evaluate(v);
     const target=oracle.evaluate(v).parts[0].vertices;
     const baseline=ref.draw({canvas:[W,H],parts:[{id,matrix:unit,opacity:1,vertices:target}]},{synchronize:true});
     const pixels=r.draw(frame,{synchronize:true});
     let moved=0;
     for(let i=0;i<pixels.length;i+=4){
       const diff=Math.abs(pixels[i+3]-baseline[i+3]);
       const rgb=Math.max(Math.abs(pixels[i]-baseline[i]),Math.abs(pixels[i+1]-baseline[i+1]),Math.abs(pixels[i+2]-baseline[i+2]));
       if(!index&&(diff||rgb))neutralMismatch++;
       if(diff>8)significant++;
       peakRGB=Math.max(peakRGB,rgb);peakAlpha=Math.max(peakAlpha,diff);
       if(pixels[i]!==neutral[i]||pixels[i+1]!==neutral[i+1]||pixels[i+2]!==neutral[i+2]||pixels[i+3]!==neutral[i+3]){
         moved++;
         if(i<(H-1260)*W*4)footChanges++;
       }
       if(i<4*W||i>=(H-1)*4*W||i%(W*4)===0||i%(W*4)===W*4-4)maxEdgeAlpha=Math.max(maxEdgeAlpha,pixels[i+3]);
     }
     maxMoved=Math.max(maxMoved,moved);
   }
   ref.dispose();
   draw({});
   const exactRest=r.read().every((x,i)=>x===neutral[i]);
   window.checkRest=()=>r.read().every((x,i)=>x===neutral[i]);
   return {renderer:name,poses:poses.length,neutralMismatch,peakRGB,peakAlpha,significant,footChanges,
     maxEdgeAlpha,maxMoved,exactRest,layerTextures:r.textures.size,bytes:r.report.textureBytes};
 },{original,weights});
 console.log(report);
 await page.selectOption('#layer','Fluke');await page.click('#wire');
 await page.screenshot({path:join(evidence,'fluke.png')});
 await page.click('#reset');assert(await page.evaluate(()=>window.checkRest()));
 await page.click('#play');await page.waitForFunction(()=>document.getElementById('playhead').valueAsNumber>.5);
 await page.click('#play');const t=await page.inputValue('#playhead');await page.waitForTimeout(130);
 assert.equal(await page.inputValue('#playhead'),t);
 await page.locator('#tilt').press('End');assert.equal(await page.inputValue('#tilt'),'1');
 await page.click('#bg');await page.screenshot({path:join(evidence,'tilt.png')});
 await page.click('#reset');assert(await page.evaluate(()=>window.checkRest()));
 await page.setViewportSize({width:390,height:844});
 assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
 await page.setViewportSize({width:1180,height:800});
 report.controlTests='pass';
 if(process.argv.includes('--film')){
   const frames=join(evidence,'frames');fs.mkdirSync(frames);
   for(let i=0;i<240;i++){
     const data=await page.evaluate(i=>{
       const {renderer,at,draw}=window.probe;
       draw(at(i/30));
       const c=document.createElement('canvas');c.width=720;c.height=960;
       const ctx=c.getContext('2d');ctx.fillStyle='#e5efff';ctx.fillRect(0,0,c.width,c.height);
       ctx.drawImage(renderer.canvas,0,0,c.width,c.height);
       return c.toDataURL();
     },i);
     write('frames/'+String(i).padStart(3,'0')+'.png',png(data));
   }
 }
 report.released=await page.evaluate(()=>{probe.renderer.dispose();return probe.renderer.resources.size===0});
 report.errors=errors;
 write('gpu.json',JSON.stringify(report,null,2));
 assert.deepEqual(errors,[]);
 assert(report.maxMoved>200000 && report.exactRest && !report.footChanges && report.released);
 assert(report.neutralMismatch===0&&report.maxEdgeAlpha<=8&&report.significant===0&&report.peakRGB<=8&&report.layerTextures===23);
}
(async()=>{
 fs.mkdirSync(evidence);
 const browser=await chromium.launch({args:['--enable-gpu','--use-angle=metal','--ignore-gpu-blocklist','--disable-background-networking']});
 try{await test(browser)}finally{await browser.close()}
})().catch(error => {console.error(String(error).slice(0,600));process.exitCode=1});
