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

import {createRequire} from 'node:module';

// Bundle only this checkout's trusted, static Studio imports. The input page
// contributes data only. The browser is offline and never runs its scripts.
function moduleURL(url){
 const source=readFileSync(url,'utf8').replace(/from (['"])(\.\/[^'"]+\.mjs)\1/g,
   (_,q,name)=>"from '"+moduleURL(new URL(name,url))+"'");
 return 'data:text/javascript;base64,'+Buffer.from(source).toString('base64');
}

async function sample(model,profile,backend){
 const {chromium}=createRequire(import.meta.url)('playwright');
 const names=['pose-runtime','live-renderer','motion-safety','motion-calibration','shared-motion'];
 const urls=names.map(name=>moduleURL(new URL('../../web/'+name+'.mjs',import.meta.url)));
 const browser=await chromium.launch({args:['--enable-gpu','--use-angle='+backend]});
 try{
   const page=await browser.newPage();
   await page.context().setOffline(true);
   return await page.evaluate(async ({model,profile,urls})=>{
     const [{PoseEvaluator},{LiveRenderer},{MotionSafety},{calibrate,boundaryTrack},{idle,targets}]=
       await Promise.all(urls.map(u=>import(u)));
     const evaluator=new PoseEvaluator(model.recipe,model.geometry);
     const renderer=new LiveRenderer(document.createElement('canvas'),{sharedCoverage:true});
     await renderer.load(model.recipe.canvas.size,model.geometry.parts.map(p=>({...p,deformation:true})),
       p=>({key:p.id,url:model.textures[p.id]}));
     const audit=new MotionSafety(model,profile);
     const inspect=(values,recovering=false)=>{
       const frame=evaluator.evaluate(values,0,{meshTargets:true});
       const readCover=ids=>renderer.cover({...frame,parts:frame.parts.map(p=>ids.includes(p.id)?p:{...p,opacity:0})},
         profile.covers.find(c=>c.parts===ids));
       return audit.inspect(frame,{index:audit.count,readCover,recovering}).findings;
     };
     // A separate search domain, never the research mode or its fitted axes.
     const domain=structuredClone(model.bindings);
     for(const b of Object.values(domain))b.checked=b.limits.slice();
     const result=await calibrate(domain,false,values=>inspect(values));
     const trials=[];
     if(result.state==='sampled'){
       for(const margin of [.8,.5,.25,.125]){
         const trial=structuredClone(model.bindings);
         for(const a of result.axes){
           const b=trial[a.control],i=+(a.sign>0);
           b.limits[i]=b.checked[i]=a.sign*a.cap*margin;
         }
         const path=boundaryTrack(trial,false).map(row=>row.values);
         for(let k=0;k<=480;k++)path.push(targets(trial,idle(k/60)));
         const start=audit.count;
         inspect({});
         const failed=path.findIndex(values=>inspect(values,true).length);
         trials.push({margin,failed,count:audit.count-start-1});
         if(failed===-1)return {result,trials,checked:trial};
       }
     }
     return {result,trials,checked:null};
   },{model,profile,urls});
 }finally{await browser.close()}
}

const [input,index,out,option]=process.argv.slice(2);
if(option==="--stage"){
  const {stage}=await import("./stage.mjs");
  await stage(input,index,out);
  process.exit(0);
}
assert(!option||option==='--calibrate');
const items=JSON.parse(readFileSync(input,'utf8').split('id="items">')[1].split('</script>')[0]);
const {model,profile,modes:{checked:mode},eye}=items[Number(index)];
const {recipe,geometry,bindings,manifest:base,recipeHash:revision}=model;
assert.equal(profile.manifest,base);
assert.equal(profile.recipeHash,revision);
assert(mode.research===false);
const {plan,axes}=mode;
assert.deepEqual(directions(bindings,false),axes.map(({control,parameter,sign,extent})=>({control,parameter,sign,extent})));
const shared=!!model.sharedCoverage;
const covers=profile.covers;
assert(Array.isArray(covers)&&covers.length<=32);
for(const c of covers)assert(!c.follow&&c.limit===0&&c.parts.length);
const binding=eye&&eyeBinding(model,eye);
if(eye)assert(binding&&eye.inkDetail&&!model.sharedCoverage);
let rotation,head,pivot=[0,0],slope=1,calibration;
if(plan){
 assert(!option&&mode.selection==='restored'&&binding);
 assert.deepEqual(plan,tiltPlan(model,profile,axes));
 assert(plan.slopes.length===1&&plan.slopes[0][0]===1);
 slope=plan.slopes[0][1];
 assert(slope>0&&slope<=1);
 assert(axes.every(a=>a.control==='head'||(a.control==='gaze'&&a.cap===a.extent)));
 assert(bindings.gaze.direction===1&&bindings.head.direction===1);
 assert.deepEqual(bindings.head.checked,[0,1]);
 assert.deepEqual(bindings.gaze.checked,[-1,1]);
 head=bindings.head.parameter;
 [rotation]=recipe.parameters[head].effects;
 pivot=recipe.anchors[recipe.joints[rotation.target].pivot].point;
}else assert(mode.selection==='none'&&!axes.length&&!eye);
if(option){
 assert(shared&&!plan&&covers.length&&Object.keys(bindings).length);
 for(const [key,b] of Object.entries(bindings)){
   assert(['head','breath'].includes(key)&&b.direction===1);
   assert.deepEqual(b.checked,[0,0]);
   const param=recipe.parameters[b.parameter];
   assert.deepEqual(b.limits,param.range);
   assert.deepEqual(b.limits,[-1,1]);
   assert(param.effects.length&&param.effects.every(e=>Object.hasOwn(recipe.joints,e.target)&&
     Number.isFinite(e.gain)&&e.channel===(key==='head'?'rotate':'y')));
   if(key==='head')assert.equal(param.effects.length,1);
 }
}
const evaluator=new PoseEvaluator(recipe,geometry);
const evaluate=plan?tiltEvaluator(model,evaluator,plan):values=>evaluator.evaluate(values,0,{meshTargets:true});
const neutral=evaluate({},0),safety=new MotionSafety(model,{...profile,covers:[]});
assert.deepEqual(safety.inspect(neutral,{index:0}).findings,[]);
const layers=geometry.parts.map((p,i)=>{
 const {vertices,opacity}=neutral.parts[i],joints=Object.keys(p.weights);
 assert(joints.length===1&&p.weights[joints[0]]===1&&[0,1].includes(opacity));
 if(p.deformation){
   const {version,vertex_weights,controls={}}=p.deformation;
   assert(p.deformation.max_offset_px>0&&Number.isFinite(p.deformation.max_offset_px));
   assert(vertex_weights.every(row=>Object.entries(row).every(([name,w])=>
     Object.hasOwn(recipe.joints,name)&&w>0&&w<=1)&&Math.abs(Object.values(row).reduce((s,w)=>s+w,0)-1)<1e-10));
   assert(shared&&version===1&&!Object.keys(controls).length&&vertex_weights.length===vertices.length);
 }
 assert(vertices.every((v,k)=>v.every((x,j)=>Math.abs(x-p.geometry.vertices[k][j])<1e-7)));
 const rotating=!!rotation&&joints[0]===rotation.target;
 if(rotation)assert(rotating||recipe.joints[joints[0]].parent!==rotation.target);
 const moving=!!eye?.moving.includes(p.id);
 if(moving)assert(rotating);
 return {id:p.id,vertices:p.geometry.vertices,opacity,rotating,moving,under:!!eye?.backing.includes(p.id),
   exclusive:!!eye&&p.parent===rotation.target&&opacity===1&&p.ownership==='exclusive'};
});
if(option){
 const report=await sample(model,profile,'metal');
 writeFileSync(out+'.calibration.json',JSON.stringify(report),{flag:'wx',mode:0o600});
 if(report.checked){
   const {margin,count}=report.trials.at(-1);
   calibration={axes:report.result.axes,margin,count};
   if(bindings.head){
     head=bindings.head.parameter;
     [rotation]=recipe.parameters[head].effects;
     pivot=recipe.anchors[recipe.joints[rotation.target].pivot].point;
   }
 }else console.warn('No certified joint range. Holding neutral.',report.result.state);
}
const neutralOnly=!plan&&!calibration;
const reference=[];
const samples=plan?[[0,0],[.54,.55],[.18,-.44],[1,1]]:[[0,0]];
if(calibration){
 const range=key=>[0,...calibration.axes.filter(a=>a.control===key).map(a=>a.sign*a.cap*calibration.margin)];
 for(const h of range('head'))for(const b of range('breath'))if(h||b)samples.push([h,0,b]);
}
for(const [h,g,b=0] of samples){
 const values={};
 if(h)values[head]=h;
 if(g)values[binding.gaze]=g;
 if(b)values[bindings.breath.parameter]=b;
 const frame=evaluate(values,0);
 if(binding)assert(eyeMotion(binding,frame,evaluate({[head]:h},0),g).error<.5);
 reference.push({h,g,b,vertices:frame.parts.flatMap(p=>p.vertices)});
}
const native={pivot,angle:rotation?.gain??0,shift:binding?.gain??0,slope,calibration,rect:eye?.rect,
 layers,profile,reference,neutralOnly,shared:!!model.sharedCoverage,eyes:!!eye,coverCount:covers.length};
const variant={base,revision,name:model.id,textures:model.textures};
const body=JSON.stringify({adapter:'pose-v1',base,revision,variant,rig:{model,native}});
const file=new Blob(['AVATAR-STUDIO/1\n',createHash('sha256').update(body).digest('hex'),'\n',body]);
await unpack(file,'pose-v1');
writeFileSync(out,new Uint8Array(await file.arrayBuffer()),{flag:'wx',mode:0o600});
