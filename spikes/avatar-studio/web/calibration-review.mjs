import {calibrate,mapTrack,boundaryTrack} from './motion-calibration.mjs';
import {mixedTrack,rate} from './mixed-track.mjs';
import {MotionSafety} from './motion-safety.mjs';

function compare(raw,candidate,axes){
 const motion=axes.map(({parameter,sign})=>{
   const sum=rows=>rows.reduce((s,r)=>s+Math.max(0,sign*(r.values[parameter]??0)),0);
   const before=sum(raw.rows),after=sum(candidate.rows);
   return {parameter,sign,before,after,retained:before?after/before:null};
 });
 const flagged=report=>report.rows.filter(r=>r.findings.length).length;
 return {motion,before:flagged(raw),after:flagged(candidate)};
}

export async function review(item,research,inspect,progress){
 const {model,profile,inputHash}=item;
 const availability=Object.fromEntries(['head','gaze','breath'].map(key=>{
   const binding=model.bindings[key];
   if(!binding)return [key,'missing'];
   if(!(research?binding.limits:binding.checked).some(v=>v!==0))return [key,'neutral'];
   return [key,research?'experimental':'checked'];
 }));
 const audit=new MotionSafety(model,profile);
 const fit=await calibrate(model.bindings,research,async(values,index)=>{
   if(index%12===0)await progress('方向与组合采样　'+index);
   return inspect(audit,{values,index}).findings;
 });
 const parameters=new Set(fit.axes.map(a=>a.parameter));
 const labels={mixed:'混合动作',alternate:'连续改向',boundary:'组合边界'};
 const tracks={},available=fit.state==='sampled';
 const sources={mixed:mixedTrack(model.bindings,research),
   alternate:mixedTrack(model.bindings,research,true),boundary:boundaryTrack(model.bindings,research)};
 for(const [name,source] of Object.entries(sources)){
   async function measure(track,label){
     const check=new MotionSafety(model,profile);
     const rows=[];
     let step=0,acceleration=0;
     const last=Object.create(null),delta=Object.create(null);
     for(const row of track){
       const {index,values}=row;
       if(index%24===0)await progress(labels[name]+'　'+label+'　'+(index+1)+' / '+track.length);
       const result=inspect(check,row);
       for(const parameter of parameters){
         const v=values[parameter]??0,d=v-(last[parameter]??0);
         step=Math.max(step,Math.abs(d));
         acceleration=Math.max(acceleration,Math.abs(d-(delta[parameter]??0)));
         last[parameter]=v;delta[parameter]=d;
       }
       rows.push({...row,...result});
     }
     return {rows,first:check.first,peak:check.peak,byPart:[...check.byPart.values()],step,acceleration};
   }
   const raw=await measure(source,'原始');
   const candidate=available?await measure(mapTrack(source,fit.axes),'候选'):null;
   tracks[name]={raw,candidate,comparison:candidate?compare(raw,candidate,fit.axes):null};
 }
 const residual=available&&Object.values(tracks).some(t=>t.comparison.after);
 return {version:1,model:model.id,recipeHash:model.recipeHash,manifest:model.manifest,inputHash,
   profile,research,rate,availability,fit,tracks,status:available?(residual?'findings':'sampled-clean'):fit.state};
}
