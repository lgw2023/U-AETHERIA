import test from 'node:test';
import assert from 'node:assert/strict';
import {stageSpace} from '../web/stage-space.mjs';
import {stageLayout} from '../web/c03-stage-package.mjs';
import {desktopFrame} from '../web/desktop.mjs';

const near=(a,b)=>a.forEach((n,i)=>assert(Math.abs(n-b[i])<1e-9));
test('legacy track is an identity projection, invalid or clipped metadata fails closed',()=>{
 const p=stageSpace(stageLayout);
 near(p.project([70,400]),[70,400]);
 for(const output of [null,{}, {size:[1,-1]}, {size:[2,NaN]}, {size:[3,3.5]},
     {size:[400,300],anchor:[1,2]}, {size:[3,3],anchor:[NaN,1]}])
   assert.throws(()=>stageSpace(stageLayout,output));
});

test('world, output and client coordinates round trip after drag and rebase',()=>{
 const world={size:[200,300],home:[80,280],focus:[96,100]};
 for(const output of [{size:[860,450],anchor:[130,420]},{size:[300,900]}]){
   const p=stageSpace(world,output);
   for(const point of [[0,0],[199,299],[81.5,238.25]]){
     near(p.local(p.unit(point)),point);
     near(p.tap(p.unit(point),[90,278]),[point[0]+10,point[1]-2]);
     near(p.tap(p.unit(point),world.home),point);
   }
   const frame=p.frame([90,278],[-10,2]);
   near(frame.image.slice(0,2),p.project([-10,2]));
   near(frame.root,p.project([90,278]));
   near(frame.focus,p.unit(world.focus));
   assert(p.local([0,0]).some(x=>x<0));
 }
});

test('CSS mask placement follows the output transform and excludes transparent pixels',()=>{
 let image;
 const canvas={getBoundingClientRect:()=>({x:3,y:2,width:8,height:4})};
 const context={canvas:{},clearRect(){},drawImage(_, ...args){image=args},
   getImageData(){const data=new Uint8Array(128);data[7]=127;data[11]=128;return {data}}};
 globalThis.document={createElement:()=>({getContext:()=>context}),getElementById:()=>canvas};
 try{
   const space=stageSpace({size:[100,100],home:[50,50],focus:[50,24]},{size:[400,200]});
   const frame=desktopFrame(canvas,{},space.frame([75,50],[-25,0]),128,true);
   near(image,[1,0,4,4]);
   assert.equal(atob(frame.mask).charCodeAt(0),4);
   near(frame.root,[250,100]);
   assert.deepEqual(frame.size,[400,200]);
 }finally{delete globalThis.document}
});
