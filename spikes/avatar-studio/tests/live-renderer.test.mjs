import test from 'node:test';
import assert from 'node:assert/strict';
import {LiveRenderer} from '../web/live-renderer.mjs';

function fixture(){
  const calls=[];
  const gl={NO_ERROR:0,isContextLost:()=>false,getError:()=>0};
  for(const name of ['enable','disable','scissor','pixelStorei','bindFramebuffer','readPixels']){
    gl[name]=(...args)=>calls.push([name,...args]);
  }
  const r=new LiveRenderer({width:80,height:60,getContext:()=>gl});
  r.draw=frame=>{
    assert.equal(r.frameKey,null);
    calls.push(['draw',frame]);
    r.frameKey='partial';
  };
  return {r,calls};
}

test('isolated pass preserves the neutral halo, row order and full stride',()=>{
  const {r,calls}=fixture();
  const region={at:[30.5,16.5],radius:3};
  const a=r.cover(1,region);
  assert.equal(a.length,80*60*4);
  assert.deepEqual(calls[1],['scissor',26,39,9,9]);
  const read=calls.find(c=>c[0]==='readPixels');
  assert.deepEqual(read.slice(1,5),[26,39,9,9]);
  assert.equal(read.at(-1),4*(39*80+26));
  assert.deepEqual(calls.filter(c=>c[0]==='pixelStorei').map(c=>c.at(-1)),[80,0]);
  assert.equal(r.frameKey,null);
  r.cover(2,region);
  assert.equal(r.report.readbacks,2);
  r.gl.isContextLost=()=>true;
  assert.throws(()=>r.cover(3,region),/unavailable/);
});

test('moving, diagnostic and clipped regions read the complete frame',()=>{
  const {r,calls}=fixture();
  for(const region of [null,{follow:'head',at:[25,20],radius:1},{at:[1,1],radius:1}]){
    r.cover(1,region);
  }
  assert(!calls.some(c=>c[0]==='scissor'));
  assert.equal(calls.filter(c=>c[0]==='readPixels'&&c[3]===80&&c[4]===60).length,3);
});
