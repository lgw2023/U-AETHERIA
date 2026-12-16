import test from 'node:test';
import assert from 'node:assert/strict';
import {audit,coverageLoss} from '../web/motion-audit.mjs';
import {targets} from '../web/shared-motion.mjs';
import {meshGuard} from '../web/mesh.mjs';
import {PoseEvaluator} from '../web/pose-runtime.mjs';

// A unit square split into two triangles. Either control is safe alone.
function model(sharedCoverage, joint=false) {
  const geometry={vertices:[[0,0],[1,0],[0,1],[1,1]],grid:[2,2],triangles:[[0,1,2],[1,3,2]]};
  const parts=['A','B'].map(id=>({id,geometry,neutral_opacity:1,weights:{root:1},pivot_point:[0,0]}));
  const parameters={};
  const bindings={};
  for(const k of ['head','gaze']){
    parameters[k]={range:[0,1],effects:joint?[{target:'B',channel:'x',gain:.1}]:[]};
    bindings[k]={parameter:k,limits:[0,1],checked:[0,.5],direction:1};
  }
  if(!joint){
    const points=[{vertex:3,offset:[-.55,0]}];
    parts[1].deformation={controls:{head:points,gaze:points},max_offset_px:2};
  }
  const recipe={canvas:{size:[2,2]},parameters,joints:{root:{parent:null,pivot:'p'}},anchors:{p:{point:[0,0]}}};
  return {bindings,evaluator:new PoseEvaluator(recipe,{joint_order:['root'],parts}),renderer:{sharedCoverage}};
}
test('single axes can pass while their combination folds the mesh',()=>{
  const s=model(false);
  assert.equal(audit(s,false,targets,meshGuard).failures,0);
  const r=audit(s,true,targets,meshGuard);
  assert.equal(r.failures,1);
  assert.deepEqual({...r.first.values},{head:1,gaze:1});
  assert.match(r.first.reason,/Folded/);
});
test('only shared partitions must keep coincident vertices together',()=>{
  assert.equal(audit(model(false,true),true,targets,meshGuard).failures,0);
  const r=audit(model(true,true),true,targets,meshGuard);
  assert.equal(r.failures,3);
  assert.equal(r.maxGap,.2);
  assert.equal(r.sharedPairs,4);
});

test('blink coverage distinguishes a silhouette change from an interior hole',()=>{
  const rgba=new Uint8Array(9*9*4).fill(255),moved=rgba.slice();
  const at=(x,y)=>4*(9*y+x)+3;
  moved[at(0,4)]=0;
  assert.deepEqual(coverageLoss(rgba,moved,9,9),{lost:1,interior:0});
  moved[at(4,4)]=127;
  assert.deepEqual(coverageLoss(rgba,moved,9,9),{lost:2,interior:1});
  rgba[at(3,3)]=200;
  assert.equal(coverageLoss(rgba,moved,9,9).interior,0);
  assert.throws(()=>coverageLoss(rgba,moved,10,9));
});
