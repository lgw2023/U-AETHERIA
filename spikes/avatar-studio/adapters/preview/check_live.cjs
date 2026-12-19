// Exercise the ordinary page clock and DOM input. The deterministic sampling
// API is intentionally not used to measure interactive latency.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {pathToFileURL}=require('node:url');
const {chromium}=require('playwright');

async function check(page,file,out){
  const errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.context().setOffline(true);
  await page.goto(pathToFileURL(file).href);
  await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('基础动作'));
  const stage=page.locator('#stage');
  const rect=await stage.boundingBox();
  const mouse=page.mouse;
  const x=rect.x+rect.width/2,y=rect.y+.44*rect.height;
  const wait=phase=>page.waitForFunction(s=>document.querySelector('#status').textContent.includes(s),phase);
  await mouse.move(rect.x+24,rect.y+24);
  await mouse.click(rect.x+24,rect.y+24);
  await wait('跟随');
  await mouse.move(x,y,{steps:5});
  await mouse.down();
  await wait('按住');
  await mouse.move(rect.x+rect.width-4,y,{steps:5});
  await wait('拖动');
  await mouse.move(rect.x+6,y,{steps:6});
  await mouse.up();
  await wait('恢复');
  await wait('基础动作');
  await mouse.click(x,y);
  await mouse.click(x,y);
  await wait('触碰');
  await page.click('#left');
  await wait('改向');
  await page.click('#right');
  await page.click('#cancel');
  await wait('基础动作');
  const download=page.waitForEvent('download');
  await page.click('#save');
  await (await download).saveAs(out);
  const {rows,events,error}=JSON.parse(fs.readFileSync(out));
  assert(!error&&rows.length>8);
  assert.equal(events.filter(e=>e.type==='press').length,3);
  assert(rows.some(r=>r.phase==='drag'));
  assert(rows.filter(r=>r.expected).length>=2);
  for(const [i,row] of rows.entries()){
    assert.equal(row.findings.length,0);
    assert.equal(row.index,i);
    if(row.interrupt)assert.deepEqual(row.values,rows[i-1].values);
    if(row.expected)assert.deepEqual(row.values,row.expected);
  }
  await page.uncheck('#dark');
  await wait('基础动作');
  await page.selectOption('#model',{index:1});
  await wait('基础动作');
  assert.match(await page.innerText('#binding'),/注视 未绑定/);
  await page.check('#research');
  await wait('基础动作');
  assert.match(await page.innerText('#binding'),/歪头 实验/);
  assert.deepEqual(errors,[]);
  console.log(rows.length,'frames,',events.length,'events');
}

(async()=>{
  const b=await chromium.launch({args:process.argv.includes('--metal')?['--enable-gpu','--use-angle=metal']:[]});
  try{await check(await b.newPage(),process.argv[2],process.argv[3])}
  finally{await b.close()}
})().catch(error=>{console.error(error.message.slice(0,500));process.exitCode=1});
