// Offline compiler for the rigid, checked, open-eye subset. No script enters the package.
import {readFileSync,writeFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
import {unpack} from '../../web/avatar.mjs';
import {PoseEvaluator} from '../../web/pose-runtime.mjs';
import {tiltEvaluator} from '../../web/tilt-recovery.mjs';
import {eyeBinding,eyeMotion} from '../../web/eye-coverage.mjs';
import {MotionSafety} from '../../web/motion-safety.mjs';
import {directions} from '../../web/motion-calibration.mjs';

const [input,index,out]=process.argv.slice(2);
const items=JSON.parse(readFileSync(input,'utf8').split('id="items">')[1].split('</script>')[0]);
const {model,profile,modes:{checked:mode},eye}=items[Number(index)];
const {recipe,geometry,bindings,manifest:base,recipeHash:revision}=model;
assert.equal(profile.manifest,base);
assert.equal(profile.recipeHash,revision);
assert(!model.sharedCoverage&&!mode.research&&mode.selection==='restored');
const {plan,axes}=mode;
assert.deepEqual(directions(bindings,false),axes.map(({control,parameter,sign,extent})=>({control,parameter,sign,extent})));
assert.deepEqual(axes.map(a=>[a.control,a.sign,a.extent]),[['head',1,1],['gaze',-1,1],['gaze',1,1]]);
assert(axes.slice(1).every(a=>a.cap===1)&&bindings.gaze.direction===1&&bindings.head.direction===1);
assert.deepEqual(bindings.head.limits,[-1,1]);
assert.deepEqual(bindings.gaze.limits,[-1,1]);
const {parameter:head}=bindings.head;
const [rotation]=recipe.parameters[head].effects;
assert(rotation.channel==='rotate'&&recipe.parameters[head].effects.length===1&&plan.parameter===head);
const pivot=recipe.anchors[recipe.joints[rotation.target].pivot].point;
const [cover]=profile.covers;
assert(profile.covers.length===1&&!cover.follow&&cover.limit===0);
assert.deepEqual(plan.regions,[{at:cover.at,radius:cover.radius,follow:null}]);
assert.deepEqual(plan.slopes,[[1,axes[0].cap]]);
const binding=eyeBinding(model,eye);
assert(binding&&eye.inkDetail);
const evaluator=new PoseEvaluator(recipe,geometry),evaluate=tiltEvaluator(model,evaluator,plan);
const neutral=evaluate({},0),safety=new MotionSafety(model,{...profile,covers:[]});
assert.deepEqual(safety.inspect(neutral,{index:0}).findings,[]);
const layers=geometry.parts.map((p,i)=>{
 const {vertices,opacity}=neutral.parts[i],joints=Object.keys(p.weights);
 assert(!p.deformation&&joints.length===1&&p.weights[joints[0]]===1&&[0,1].includes(opacity));
 assert.deepEqual(vertices,p.geometry.vertices);
 const rotating=joints[0]===rotation.target;
 assert(rotating||!recipe.joints[joints[0]].parent||recipe.joints[joints[0]].parent!==rotation.target);
 const moving=eye.moving.includes(p.id);
 if(moving)assert(rotating);
 return {id:p.id,vertices,opacity,rotating,moving,under:eye.backing.includes(p.id),
   exclusive:p.parent===rotation.target&&opacity===1&&p.ownership==='exclusive',cover:cover.parts.includes(p.id)};
});
const reference=[];
for(const [h,g] of [[0,0],[.54,.55],[.18,-.44],[1,1]]){
 const frame=evaluate({[head]:h,[binding.gaze]:g},0),center=evaluate({[head]:h},0);
 assert(eyeMotion(binding,frame,center,g).error<.5);
 reference.push({h,g,vertices:frame.parts.flatMap(p=>p.vertices)});
}
const native={pivot,angle:rotation.gain,shift:binding.gain,slope:axes[0].cap,rect:eye.rect,
 layers,profile,reference};
const variant={base,revision,name:model.id,textures:model.textures};
const body=JSON.stringify({adapter:'pose-v1',base,revision,variant,rig:{model,native}});
const file=new Blob(['AVATAR-STUDIO/1\n',createHash('sha256').update(body).digest('hex'),'\n',body]);
await unpack(file,'pose-v1');
writeFileSync(out,new Uint8Array(await file.arrayBuffer()),{flag:'wx',mode:0o600});
