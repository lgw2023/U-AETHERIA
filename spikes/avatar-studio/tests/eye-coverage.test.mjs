import test from 'node:test';
import assert from 'node:assert/strict';
import {eyeBinding,eyeMotion,eyeCoverage} from '../web/eye-coverage.mjs';

const moving=['iris','glint'],backing=['white'];
const profile={moving,backing,rect:[0,0,3,3]};
function model(){
  const effects=moving.map(target=>({target,gain:2,channel:'x'}));
  const parts=moving.map(id=>({id,neutral_opacity:1,ownership:'exclusive'}));
  parts.push({id:'white',neutral_opacity:0,ownership:'hidden',hidden_source:'authored'});
  for(const p of parts)p.parent='head';
  return {bindings:{gaze:{parameter:'look'}},recipe:{canvas:{size:[3,3]},parameters:{look:{effects}}},geometry:{parts}};
}
test('unregistered models pass through, partial or untraced bindings fail closed',()=>{
  assert.equal(eyeBinding({bindings:{}},profile),null);
  assert.equal(eyeBinding(model()),null);
  assert.throws(()=>eyeBinding(model(),{...profile,moving:['iris']}));
  const m=model();
  delete m.geometry.parts[2].hidden_source;
  assert.throws(()=>eyeBinding(m,profile));
  assert.throws(()=>eyeBinding(model(),{...profile,rect:[1,0,3,3]}));
});
test('check each layer in the rotated eye basis and reject closed lids',()=>{
  const binding=eyeBinding(model(),profile);
  const frame=y=>({parts:moving.map(id=>({id,opacity:1,matrix:[0,-1,0,1,0,0],vertices:[[1,y]]}))});
  const now=frame(-2);
  assert.equal(eyeMotion(binding,now,frame(0),-1).error,0);
  now.parts[1].vertices[0][1]++;
  assert.equal(eyeMotion(binding,now,frame(0),-1).worst,'glint');
  now.parts[1].opacity=.5;
  assert.throws(()=>eyeMotion(binding,now,frame(0),-1));
});

const rgba=(a=255)=>new Uint8Array(36).fill(a);
const passes=()=>({composite:rgba(0),centered:rgba(),moving:rgba(0),stationary:rgba(0),backing:rgba()});
test('preserve evidence, count missing backing and distinguish occluded pixels',()=>{
  const run=eyeCoverage(3,3,rgba()),input=passes();
  input.backing[16]=100;
  const {stats,pixels}=run(input);
  assert.equal(stats.exposed,1);
  assert.equal(stats.backed,1);
  assert.equal(pixels[16],100);
  assert.equal(input.composite[16],0);
  input.backing.fill(0);
  assert.equal(run(input).stats.remaining,1);
  input.stationary.fill(255);
  input.composite.fill(255);
  assert.equal(run(input).stats.covered,1);
  assert.equal(run(input).stats.low,0);
  assert.throws(()=>run({...input,moving:null}));
});
test('respect contour, opaque details and fractional source coverage',()=>{
  const input=passes(),neutral=rgba();
  neutral[7]=249;
  assert.deepEqual(eyeCoverage(3,3,neutral)(input).pixels,input.composite);
  const run=eyeCoverage(3,3,rgba());
  input.composite.set([30,0,0,125],16);
  input.backing.set([0,100,0,200],16);
  assert.deepEqual([...run(input).pixels.slice(16,20)],[30,35,0,195]);
  input.composite[19]=250;
  assert.deepEqual(run(input).pixels,input.composite);
});
test('never project a stationary texel into a vacated gaze footprint',()=>{
  const input=passes(),run=eyeCoverage(3,3,rgba());
  input.backing.fill(0);
  input.project=(p,out)=>out.set([3,4,5,255],4*p);
  assert.equal(run(input).stats.remaining,1);
  input.centered.fill(0);
  assert.equal(run(input).stats.projected,1);
  assert.equal(run(input).stats.other,1);
});
