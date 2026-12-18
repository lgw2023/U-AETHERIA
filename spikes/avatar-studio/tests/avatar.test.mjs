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
