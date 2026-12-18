// Compare ordinary pages sequentially. No test clock, stored pose or frame capture.
const {chromium}=require('playwright');
const fs=require('node:fs');
const path=require('node:path');
const {pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');

function workload(cycles){
  const events=[];
  for(let i=0;i<cycles;i++){
    const add=(at,type,x)=>events.push({at:i*4000+at,type,x});
    for(let j=0;j<31;j++)add(j*40,'move',.96*Math.sin(j*.48));
    for(const [i,type] of ['left','right','left','right','touch','touch','touch','cancel'].entries())
      add(1320+i*205,type);
  }
  return events;
}

async function run(browser,file,out,cycles){
  const p=await browser.newPage({viewport:{width:1300,height:850}});
  const errors=[];
  p.on('pageerror',e=>errors.push(e.message));
  await p.context().setOffline(true);
  await p.addInitScript(()=>{
    const request=window.requestAnimationFrame.bind(window);
    window.samples=[];
    window.requestAnimationFrame=callback=>request(stamp=>{
      const start=performance.now();
      callback(stamp);
      samples.push({stamp,start,end:performance.now()});
    });
  });
  // Keep system pointer activity outside this synthetic page workload.
  await p.addInitScript(()=>{
    for(const type of ['pointerdown','pointermove','pointerleave','click']){
      window.addEventListener(type,e=>{if(e.isTrusted)e.stopImmediatePropagation()},true);
    }
  });
  await p.goto(pathToFileURL(file).href);
  await p.waitForFunction(()=>document.querySelector('#status').innerText.includes('基础动作'),null,{polling:100});
  await p.waitForTimeout(1500);
  const result=await p.evaluate(async({events,duration})=>{
    const gl=document.createElement('canvas').getContext('webgl2');
    const gpu=gl.getParameter(gl.getExtension('WEBGL_debug_renderer_info').UNMASKED_RENDERER_WEBGL);
    const stage=document.getElementById('stage'),r=stage.getBoundingClientRect();
    const begin=performance.now();
    const until=ms=>new Promise(resolve=>setTimeout(resolve,Math.max(0,begin+ms-performance.now())));
    for(const event of events){
      await until(event.at);
      event.sent=performance.now();
      if(event.type==='move'){
        const scale=Math.min(r.width/stage.width,r.height/stage.height);
        stage.dispatchEvent(new PointerEvent('pointermove',{isPrimary:true,
          clientX:r.left+(r.width+event.x*stage.width*scale)/2,clientY:r.top+r.height/2}));
      }else document.getElementById(event.type).click();
    }
    await until(duration);
    return {gpu,begin,end:performance.now(),events,samples:samples.filter(s=>s.start>=begin)};
  },{events:workload(cycles),duration:cycles*4000});
  const download=p.waitForEvent('download');
  await p.evaluate(()=>document.querySelector('#save').click());
  await (await download).saveAs(out+'.json');
  await p.close();
  fs.writeFileSync(out+'.clock.json',JSON.stringify({...result,errors,version:browser.version()}));
  const log=JSON.parse(fs.readFileSync(out+'.json'));
  assert.deepEqual(errors,[]);
  assert(!log.error&&!log.truncated);
  assert.equal(log.events.length,result.events.length);
  const ticks=log.rows.filter(r=>r.started>=result.begin&&r.started<result.end&&
    (!r.event||r.event.type==='move'));
  // Idle RAFs can be skipped. Each recorded presentation still needs
  // a distinct matching callback, including every active interaction.
  const callbacks=new Map(result.samples.map(s=>[s.stamp,s]));
  assert(ticks.length>0);
  for(const tick of ticks){
    const s=callbacks.get(tick.stamp);
    assert(s&&callbacks.delete(tick.stamp));
    assert(tick.started>=s.start&&tick.end<=s.end);
  }
  for(const skipped of callbacks.values()){
    const prior=log.rows.findLast(row=>row.end<=skipped.start);
    assert.equal(prior?.phase,'idle','active presentation missed its callback');
  }
  for(const r of log.rows){
    assert(!r.findings.length&&r.eye.remaining===0&&r.metrics.cover===0);
    if(r.interrupt||r.expected)assert.equal(r.metrics.recovery,0);
  }
  console.log(out,result.gpu,{callbacks:result.samples.length,presented:ticks.length,hz:ticks.length*1000/(result.end-result.begin)});
}

(async()=>{
  const [dir,backend,n,...files]=process.argv.slice(2);
  assert(['metal','software','window'].includes(backend)&&Number.isInteger(+n)&&+n>0&&files.length);
  fs.mkdirSync(dir);
  const b=await chromium.launch({headless:backend!=='window',args:backend!=='software'?['--enable-gpu','--use-angle=metal']:[]});
  try{
    for(const [i,file] of files.entries())await run(b,file,path.join(dir,String(i)),+n);
  }finally{await b.close()}
})().catch(e=>{console.error(e.message.slice(0,500));process.exitCode=1});
