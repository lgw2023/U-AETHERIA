// Offline compiler. Only local JSON and checked bindings enter a pose-v1 package.
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {unpack} from '../../web/avatar.mjs';
import {PoseEvaluator} from '../../web/pose-runtime.mjs';
import {tiltEvaluator,tiltPlan} from '../../web/tilt-recovery.mjs';
import {eyeBinding,eyeMotion} from '../../web/eye-coverage.mjs';
import {MotionSafety} from '../../web/motion-safety.mjs';
import {directions} from '../../web/motion-calibration.mjs';

const [input,index,out]=process.argv.slice(2);
const items=JSON.parse(readFileSync(input,'utf8').split('id="items">')[1].split('</script>')[0]);
const {model,profile,modes:{checked:mode},eye}=items[Number(index)];
const {recipe,geometry,bindings,manifest:base,recipeHash:revision}=model;
assert.equal(profile.manifest,base);
assert.equal(profile.recipeHash,revision);
assert(mode.research===false);
const {plan,axes}=mode;
assert.deepEqual(directions(bindings,false),axes.map(({control,parameter,sign,extent})=>({control,parameter,sign,extent})));
const neutralOnly=axes.length===0;
const covers=profile.covers;
assert(Array.isArray(covers)&&covers.length<=32);
for(const c of covers)assert(!c.follow&&c.limit===0&&c.parts.length);
const binding=eye&&eyeBinding(model,eye);
if(eye)assert(binding&&eye.inkDetail&&!model.sharedCoverage);
let rotation,head,pivot=[0,0];
if(!neutralOnly){
 assert(mode.selection==='restored'&&binding);
 assert.deepEqual(plan,tiltPlan(model,profile,axes));
 assert.deepEqual(axes.map(a=>[a.control,a.sign,a.extent]),[['head',1,1],['gaze',-1,1],['gaze',1,1]]);
 assert(axes.slice(1).every(a=>a.cap===1)&&bindings.gaze.direction===1&&bindings.head.direction===1);
 assert.deepEqual(bindings.head.limits,[-1,1]);
 assert.deepEqual(bindings.gaze.limits,[-1,1]);
 head=bindings.head.parameter;
 [rotation]=recipe.parameters[head].effects;
 assert(rotation.channel==='rotate'&&recipe.parameters[head].effects.length===1&&plan.parameter===head);
 pivot=recipe.anchors[recipe.joints[rotation.target].pivot].point;
}else assert(mode.selection==='none'&&!plan&&!eye);
const evaluator=new PoseEvaluator(recipe,geometry);
const evaluate=plan?tiltEvaluator(model,evaluator,plan):values=>evaluator.evaluate(values,0,{meshTargets:true});
const neutral=evaluate({},0),safety=new MotionSafety(model,{...profile,covers:[]});
assert.deepEqual(safety.inspect(neutral,{index:0}).findings,[]);
const layers=geometry.parts.map((p,i)=>{
 const {vertices,opacity}=neutral.parts[i],joints=Object.keys(p.weights);
 assert(joints.length===1&&p.weights[joints[0]]===1&&[0,1].includes(opacity));
 if(p.deformation){
   const {version,vertex_weights,controls={}}=p.deformation;
   assert(neutralOnly&&version===1&&!Object.keys(controls).length&&vertex_weights.length===vertices.length);
 }
 assert(vertices.every((v,k)=>v.every((x,j)=>Math.abs(x-p.geometry.vertices[k][j])<1e-7)));
 const rotating=!!rotation&&joints[0]===rotation.target;
 if(rotation)assert(rotating||recipe.joints[joints[0]].parent!==rotation.target);
 const moving=!!eye?.moving.includes(p.id);
 if(moving)assert(rotating);
 return {id:p.id,vertices:p.geometry.vertices,opacity,rotating,moving,under:!!eye?.backing.includes(p.id),
   exclusive:!!eye&&p.parent===rotation.target&&opacity===1&&p.ownership==='exclusive'};
});
const reference=[];
for(const [h,g] of neutralOnly?[[0,0]]:[[0,0],[.54,.55],[.18,-.44],[1,1]]){
 const frame=evaluate(neutralOnly?{}:{[head]:h,[binding.gaze]:g},0);
 if(binding)assert(eyeMotion(binding,frame,evaluate({[head]:h},0),g).error<.5);
 reference.push({h,g,vertices:frame.parts.flatMap(p=>p.vertices)});
}
const native={pivot,angle:rotation?.gain??0,shift:binding?.gain??0,slope:axes[0]?.cap??1,rect:eye?.rect,
 layers,profile,reference,neutralOnly,shared:!!model.sharedCoverage,eyes:!!eye,coverCount:covers.length};
const variant={base,revision,name:model.id,textures:model.textures};
const body=JSON.stringify({adapter:'pose-v1',base,revision,variant,rig:{model,native}});
const file=new Blob(['AVATAR-STUDIO/1\n',createHash('sha256').update(body).digest('hex'),'\n',body]);
await unpack(file,'pose-v1');
writeFileSync(out,new Uint8Array(await file.arrayBuffer()),{flag:'wx',mode:0o600});
