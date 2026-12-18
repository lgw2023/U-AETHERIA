// Diagnostic only. Compares offscreen premultiplied samples, never captures a window.
const {chromium}=require('playwright'),fs=require('node:fs'),{pathToFileURL}=require('node:url');
const assert=require('node:assert/strict');
(async()=>{
 const browser=await chromium.launch({args:['--enable-gpu','--use-angle=metal']});
 try{
  const page=await browser.newPage();await page.context().setOffline(true);
  await page.goto(pathToFileURL(process.argv[2]).href+'#test');await page.waitForFunction(()=>window.probe);
  const index=Number(process.argv[4]??0);
  await page.evaluate(i=>probe.select(i,false),index);
  for(let i=0;i<4;i++){
   const result=await page.evaluate(i=>{
    const row=i?probe.show(i):probe.log().rows[0];
    if(row.findings.length)throw Error('Unsafe reference');
    const c=document.querySelector('canvas'),{width:w,height:h}=c;
    const data=c.getContext('2d').getImageData(0,0,w,h).data;
    for(let j=0;j<data.length;j+=4){
     const [r,g,b,a]=data.subarray(j,j+4);
     data[j]=Math.round(b*a/255);data[j+1]=Math.round(g*a/255);data[j+2]=Math.round(r*a/255);
    }
    let raw='';
    for(let j=0;j<data.length;j+=32768)raw+=String.fromCharCode(...data.subarray(j,j+32768));
    const {eye,profile}=JSON.parse(document.getElementById('items').textContent)[probe.log().index];
    return {pixels:btoa(raw),values:row.values,w,h,eye:eye?.rect,covers:profile.covers};
   },i);
   const a=Buffer.from(result.pixels,'base64'),b=fs.readFileSync(process.argv[3]+'/'+i+'.bgra');
   assert.equal(a.length,b.length);
   const crosses=[];
   let max=0,mae=0,diff=0,over=0,alpha=0;
   for(let j=0;j<a.length;j+=4){
    let m=0;
    for(let k=j;k<j+4;k++){
     const d=Math.abs(a[k]-b[k]);mae+=d;m=Math.max(m,d);
    }
    if((a[j+3]>=128)!==(b[j+3]>=128)){
     alpha++;
     const x=(j/4)%result.w,y=Math.floor(j/4/result.w);
     const [u,v,w,h]=result.eye??[0,0,0,0];
     const eye=x>=u&&x<u+w&&y>=v&&y<v+h;
     const cover=result.covers.some(({at,radius})=>Math.max(Math.abs(x-at[0]),Math.abs(y-at[1]))<=radius);
     crosses.push({x,y,web:a[j+3],native:b[j+3],eye,cover});
    }
    if(m)diff++;if(m>3)over++;max=Math.max(max,m);
   }
   console.log({i,values:result.values,max,diff,over,alpha,crosses,mae:mae/a.length});
   assert(mae/a.length<.1&&over<a.length/4000);
  }
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
