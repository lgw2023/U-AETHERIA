import {test} from 'node:test';
import assert from 'node:assert/strict';
import {validatePackage} from '../web/avatar.mjs';

const png='data:image/png;base64,iVBORw0KGgo';
const identity={base:'0'.repeat(64),revision:'1'.repeat(64)};
const sample=()=>({adapter:'c03-stage-v1',fps:30,...identity,
 interaction:{touch:['front','left'],wave:['front'],hitAlpha:128,resumeWalk:true},
 variant:{...identity,name:'A',textures:{hat:png},views:{}},
 rig:{bank:{in:Array(43).fill(png),out:Array(43).fill(png)},right:Array(5).fill(png),
  model:{textures:{hat:png}},left:{},tracks:{left:true,right:true,front:true},charts:{front:true,left:true},
  link:{arms:{layers:{}},legs:{layers:{}}}}});

test('playback capabilities can be limited',()=>{
 const p=sample();p.interaction.touch=[];p.interaction.resumeWalk=false;
 assert.equal(validatePackage(p),p);
});
test('identity, track and interaction must have a supported binding',()=>{
 for(const alter of [p=>p.variant.base='f'.repeat(64),p=>p.rig.bank.in.pop(),
  p=>p.interaction.wave.push('left'),p=>p.interaction.hitAlpha=0,p=>p.variant.textures.arm=png]){
  const p=sample();alter(p);assert.throws(()=>validatePackage(p));
 }
});
test('a URL cannot substitute for embedded art',()=>{
 const p=sample();p.variant.views.left='file:///image.png';
 assert.throws(()=>validatePackage(p));
});

import {unpack} from '../web/avatar.mjs';
function pose(){
 const model={manifest:identity.base,recipeHash:identity.revision,textures:{fin:png},
   recipe:{canvas:{size:[91,47]},parameters:{sway:{}}},
   geometry:{parts:[{id:'fin'}]},bindings:{head:{parameter:'sway'}}};
 return {...identity,adapter:'pose-v1',variant:{...identity,name:'ray',textures:{fin:png}},rig:{model}};
}
async function pack(p){
 const body=new TextEncoder().encode(JSON.stringify(p));
 const hash=new Uint8Array(await crypto.subtle.digest('SHA-256',body));
 return new Blob(['AVATAR-STUDIO/1\n',Array.from(hash,v=>v.toString(16).padStart(2,'0')).join(''),'\n',body]);
}
test('pose-only package has no stage rate, views or frame bank',async()=>{
 const p=pose(),file=await pack(p);
 assert.deepEqual(await unpack(file,'pose-v1'),p);
 await assert.rejects(unpack(file,'c03-stage-v1'));
 await assert.rejects(unpack(await pack(sample()),'pose-v1'));
 for(const alter of [p=>p.adapter='__proto__',p=>p.variant.revision=identity.base,
  p=>p.rig.model.manifest=identity.revision,p=>p.rig.model.geometry.parts.push({id:'fin'}),
  p=>p.rig.model.geometry.parts[0].id='tail',p=>p.rig.model.bindings.head.parameter='absent',
  p=>p.variant.textures.fin='file:///local',p=>p.rig.model.textures.fin='https://invalid/',
  p=>p.rig.model.recipe.canvas.size[1]=0]){
  const bad=pose();alter(bad);await assert.rejects(unpack(await pack(bad)));
 }
});
test('file limits, digest, format and legacy-only requirements fail closed',async()=>{
 const f=await pack(pose());
 await assert.rejects(unpack({size:96*1024*1024+1}),/96 MiB/);
 await assert.rejects(unpack({size:1,arrayBuffer:()=>f.arrayBuffer()}),/大小/);
 await assert.rejects(unpack(new Blob([f,' '])),/校验/);
 await assert.rejects(unpack(new Blob(['AVATAR-STUDIO/2',f.slice(15)])),/桌宠包/);
 for(const alter of [p=>p.fps=24,p=>p.rig.right.pop(),p=>delete p.rig.charts.left,
   p=>p.rig.bank.out={length:43},p=>p.rig.link.legs.layers.bad={url:'x'}]){
  const p=sample();alter(p);assert.throws(()=>validatePackage(p));
 }
});
