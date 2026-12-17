import test from 'node:test';
import assert from 'node:assert/strict';
import {eyeDetail} from '../web/eye-detail.mjs';

function setup(){
  const composite=new Uint8Array(5*5*4),moving=composite.slice(),centered=composite.slice();
  const coverage=composite.slice(),at=12*4;
  coverage.set([232,198,167,255],at);
  centered[at+3]=255;
  return {composite,moving,centered,coverage,at};
}

test('a vacated edge uses only local contrast and keeps backing alpha',()=>{
  const f=setup(),{at,composite,coverage}=f;
  assert.deepEqual(eyeDetail(5,5,f,coverage),coverage);
  composite.set([100,100,100,200],at-4);
  coverage.set([100,100,100,200],at-4);
  const original=structuredClone(f);
  const result=eyeDetail(5,5,f,coverage);
  assert.deepEqual([...result.slice(at,at+4)],[58,50,42,255]);
  assert.deepEqual(f,original);
  assert.deepEqual(result,eyeDetail(5,5,f,coverage));
});

test('no repair without coverage or an eye footprint, no boundary wrap',()=>{
  const f=setup(),{at,composite,coverage,centered}=f;
  composite[at+3-4]=255;
  centered.fill(0);
  assert.deepEqual(eyeDetail(5,5,f,coverage),coverage);
  centered.fill(255);coverage.fill(0);
  assert.deepEqual(eyeDetail(5,5,f,coverage),coverage);
  composite.fill(0);
  composite[4*4+3]=255;
  coverage.set([180,170,160,200],5*4);
  assert.deepEqual(eyeDetail(5,5,f,coverage),coverage);
  assert.throws(()=>eyeDetail(5,6,f,coverage));
});

test('partially covered pupil retains its pigment, opaque details stay fixed',()=>{
  const f=setup(),{at,composite,coverage,moving,centered}=f;
  centered.fill(0);moving[at+3]=200;
  composite.set([48,64,80,160],at);
  coverage.set([77,92,108,200],at);
  assert.deepEqual([...eyeDetail(5,5,f,coverage).slice(at,at+4)],[60,80,100,200]);
  composite.set([90,95,100,192],at);
  assert.deepEqual(eyeDetail(5,5,f,coverage),coverage);
});

test('preserve premultiplied foreground and alpha at every input level',()=>{
  const f=setup(),{at,composite,coverage}=f;
  composite[at-1]=255;
  for(let a=0;a<=255;a++){
    composite.set([a,a>>1,0,a],at);
    coverage.set([255,255-(a>>1),255-a,255],at);
    const result=eyeDetail(5,5,f,coverage);
    for(let k=0;k<3;k++)assert(result[at+k]>=composite[at+k]&&result[at+k]<=result[at+3]);
    assert.equal(result[at+3],255);
  }
});
