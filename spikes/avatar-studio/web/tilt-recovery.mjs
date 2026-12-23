// Offline only. The outside pose follows the head request, the inner pose
// stays within the sampled combination box. Both use the same rig and clock.
import {constrain} from './motion-calibration.mjs';

export function tiltPlan(model,profile,axes){
 const head=axes.filter(a=>a.control==='head');
 if(!head.some(a=>a.cap<a.extent)||!profile.covers?.length)return null;
 const parameter=head[0].parameter;
 const effects=model.recipe.parameters[parameter].effects;
 if(effects.length!==1||effects[0].channel!=='rotate')return null;
 const joint=model.recipe.joints[effects[0].target];
 if(!joint)return null;
 const pivot=model.recipe.anchors[joint.pivot].point;
 const regions=profile.covers.map(({at,radius,follow})=>({at,radius,follow}));
 if(regions.some(r=>r.follow)||!regions.some(r=>distance(pivot,r.at)<=r.radius))return null;
 return {parameter,regions,slopes:head.map(a=>[a.sign,a.cap/a.extent])};
}

const distance=([x,y],[u,v])=>Math.max(Math.abs(x-u),Math.abs(y-v));

// Minimize tracking error plus a squared second-difference penalty. Each
// projection enforces the original sign and magnitude, and exact handoffs.
// The fourth power keeps the time scale stable across sampling rates.
export function smoothTilt(rows,key,hz){
 if(!Number.isFinite(hz)||hz<=0||!rows.length)throw Error('Invalid tilt track');
 const n=rows.length,raw=rows.map(r=>r.values[key]??0);
 const spans=[];
 for(let i=0;i<n;i++){
   const start=i;
   while(i+1<n&&rows[i+1].interrupt){
     if(raw[i+1]!==raw[i])throw Error('Discontinuous source handoff');
     i++;
   }
   const fixed=start===0||i===n-1||rows.slice(start,i+1).some(r=>r.expected);
   spans.push([start,i,fixed]);
 }
 const weight=48*(hz/30)**4,step=1/(1+16*weight);
 const momentum=(1-Math.sqrt(step))/(1+Math.sqrt(step));
 const out=raw.slice(),z=raw.slice(),grad=new Float64Array(n);
 for(let iteration=0;iteration<Math.min(1500,Math.ceil(12/Math.sqrt(step)));iteration++){
   for(let i=0;i<n;i++)grad[i]=z[i]-raw[i];
   for(let i=1;i<n-1;i++){
     const d=weight*(z[i-1]-2*z[i]+z[i+1]);
     grad[i-1]+=d;grad[i]-=2*d;grad[i+1]+=d;
   }
   for(const [a,b,fixed] of spans){
     if(fixed)continue;
     let total=0;
     for(let i=a;i<=b;i++)total+=z[i]-step*grad[i];
     const sign=Math.sign(raw[a]);
     const next=sign*Math.min(Math.abs(raw[a]),Math.max(Math.abs(raw[a])*1e-6,sign*total/(b-a+1)));
     for(let i=a;i<=b;i++){
       z[i]=next+momentum*(next-out[i]);out[i]=next;
     }
   }
 }
 return out;
}

export function recoverTrack(rows,axes,plan,hz){
 const key=plan.parameter,signal=smoothTilt(rows,key,hz);
 function mapped(values,angle){
   const result=constrain(values,axes);
   if(Object.hasOwn(values,key))result[key]=angle;
   return result;
 }
 return rows.map((row,i)=>({...row,values:mapped(row.values,signal[i]),
   expected:row.expected&&mapped(row.expected,row.expected[key])}));
}

// Blend positions in world space using neutral material coordinates. A shared
// point gets one weight irrespective of which part owns it.
export function tiltEvaluator(model,evaluator,plan){
 const weights=model.geometry.parts.map(({geometry})=>geometry.vertices.map(xy=>{
   const t=Math.min(1,Math.max(0,Math.min(...plan.regions.map(r=>
     (distance(xy,r.at)/r.radius-1.75)/1.1))));
   return t*t*(3-2*t);
 }));
 return (values,time)=>{
   const frame=evaluator.evaluate(values,time,{meshTargets:true});
   const v=values[plan.parameter];
   if(!v)return frame;
   const slope=plan.slopes.find(([sign])=>sign===Math.sign(v))?.[1];
   if(!(slope>0&&slope<=1))throw Error('Unsupported tilt direction');
   if(slope===1)return frame;
   const inner=evaluator.evaluate({...values,[plan.parameter]:v*slope},time,{meshTargets:true});
   for(const [p,part] of frame.parts.entries()){
     const ref=inner.parts[p],g=model.geometry.parts[p];
     const limit=g.deformation?.max_offset_px;
     for(const [i,vertex] of part.vertices.entries()){
       const weight=weights[p][i];
       if(weight===1)continue;
       const near=ref.vertices[i];
       for(let k=0;k<2;k++)vertex[k]=near[k]+(vertex[k]-near[k])*weight;
       if(limit!==undefined){
         const [x,y]=g.geometry.vertices[i],[a,b,u,c,d,w]=part.matrix;
         if(Math.hypot(vertex[0]-(a*x+b*y+u),vertex[1]-(c*x+d*y+w))>limit)
           throw Error('Tilt exceeds displacement limit: '+part.id);
       }
     }
   }
   return frame;
 };
}

// Peak Euclidean vertex displacement and second difference over the whole
// replay, including the frames just outside a response.
export function vertexMotion(){
 let prev,older;
 const peaks={step:0,acceleration:0};
 return {peaks,observe(frame,index){
   if(prev)for(const [p,part] of frame.parts.entries()){
     for(const [i,[x,y]] of part.vertices.entries()){
       const [u,v]=prev[p].vertices[i];
       peaks.step=Math.max(peaks.step,Math.hypot(x-u,y-v));
       if(!older)continue;
       const [a,b]=older[p].vertices[i],delta=Math.hypot(x-2*u+a,y-2*v+b);
       if(delta>peaks.acceleration)Object.assign(peaks,{acceleration:delta,index,part:part.id,vertex:i});
     }
   }
   older=prev;prev=frame.parts;
 }};
}

// Select one version for all replays. Keep rejected attempts for diagnosis.
export function acceptTilt(tracks,key){
 const area=report=>report.rows.reduce((sum,r)=>sum+Math.abs(r.values[key]??0),0);
 if(Object.values(tracks).some(t=>t.restored.rows.some(r=>r.findings.length)))return 'unsafe';
 for(const {restored,limited} of Object.values(tracks)){
   if(restored.vertices.acceleration>limited.vertices.acceleration+1e-8)return 'rougher';
   if(area(restored)+1e-8<area(limited))return 'less-motion';
 }
 return 'restored';
}
