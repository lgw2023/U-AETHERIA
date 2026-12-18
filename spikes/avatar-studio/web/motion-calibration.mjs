// Search only the three controls driven by mixedTrack. All caps are magnitudes
// in parameter units AFTER direction mapping and checked-range clipping.
import {targets} from './shared-motion.mjs';

const controls=['head','gaze','breath'];
const levels=[1,.9,.75,.5,.25,.125];

export function directions(bindings,research){
 const axes=[],seen=new Set();
 for(const control of controls){
   const binding=bindings[control];
   if(!binding)continue;
   const {parameter,checked,limits,direction}=binding;
   if(!parameter||seen.has(parameter)||![1,-1].includes(direction))
     throw Error('Ambiguous binding: '+control);
   seen.add(parameter);
   for(const sign of [-1,1]){
     const i=sign===1?1:0;
     const full=limits[i]*sign,max=checked[i]*sign;
     if(!Number.isFinite(full)||!Number.isFinite(max)||max<0||max>full)
       throw Error('Invalid range: '+control);
     const extent=research?full:max;
     if(extent>0)axes.push({control,parameter,sign,extent});
   }
 }
 return axes;
}

// Every vertex of the sign box, joined by cosine ramps. This track and the
// alternate interruptions are withheld from fitting.
export function boundaryTrack(bindings,research){
 const knots=[[0,0,0]];
 for(let i=0;i<8;i++){
   const gray=i^(i>>1);
   knots.push(controls.map((_,j)=>gray&(1<<j)?1:-1));
 }
 knots.push([0,0,0]);
 const times=[0,15,45,75,105,135,165,195,225,240];
 return Array.from({length:241},(_,index)=>{
   const k=times.findIndex(t=>t>index);
   const input={};
   if(k>0){
     const u=(1-Math.cos(Math.PI*(index-times[k-1])/(times[k]-times[k-1])))/2;
     controls.forEach((key,j)=>input[key]=(1-u)*knots[k-1][j]+u*knots[k][j]);
   }
   return {index,values:targets(bindings,input,{research}),phase:'boundary',recovering:index>0};
 });
}

// Unit derivative at neutral, bounded and strictly increasing. In contrast
// to hard clipping, different high-amplitude requests retain their ordering.
export function constrain(values,axes){
 return Object.fromEntries(Object.entries(values).map(([key,v])=>{
   if(v===0)return [key,0];
   const a=axes.find(a=>a.parameter===key&&a.sign===Math.sign(v));
   if(!a||!(a.cap>0&&a.cap<=a.extent&&Math.abs(v)<=a.extent))throw Error('Outside calibration: '+key);
   if(a.cap===a.extent)return [key,v];
   const x=Math.abs(v);
   const y=x/(1+(x/a.cap)**4-(x/a.extent)**4)**.25;
   return [key,a.sign*Math.min(a.cap,x,y)];
 }));
}

export function mapTrack(rows,axes){
 return rows.map(r=>({...r,values:constrain(r.values,axes),
   expected:r.expected&&constrain(r.expected,axes)}));
}

function grid(axes){
 let rows=[{}];
 for(const name of new Set(axes.map(a=>a.parameter))){
   const options=axes.filter(a=>a.parameter===name).flatMap(a=>[a.sign*a.cap,a.sign*a.cap/2]);
   rows=rows.flatMap(r=>[r,...options.map(v=>({...r,[name]:v}))]);
 }
 return rows;
}

// inspect receives static poses only, starting at neutral. Keep failures even
// if larger values pass. Never cross a known hole on the way from neutral.
export async function calibrate(bindings,research,inspect){
 const axes=directions(bindings,research),samples=[],cache=new Map(),attempts=[];
 const result={axes,samples,attempts};
 if(!axes.length)return {...result,state:'neutral'};
 async function probe(values){
   const key=JSON.stringify(values);
   if(!cache.has(key)){
     const findings=await inspect(values,samples.length);
     cache.set(key,samples.length);
     samples.push({values,findings});
   }
   return samples[cache.get(key)];
 }
 if((await probe({})).findings.length)return {...result,state:'invalid-neutral'};
 for(const a of axes){
   const failed=async n=>(await probe({[a.parameter]:a.sign*a.extent*(n/400)})).findings.length>0;
   let first=0;
   for(let n=10;n<=400;n+=10)if(await failed(n))first ||= n;
   if(first){
     const end=first;
     for(let n=end-9;n<end;n++)if(await failed(n))first=Math.min(first,n);
   }
   // Leave one fine step of margin below the last clean sample if possible.
   a.single=first?a.extent*((first<=2?first-1:first-2)/400):a.extent;
 }
 if(axes.some(a=>!a.single))return {...result,state:'no-positive-range'};

 // Best-first search by product of retained fractions. A failing combination
 // can only change if at least one of its participating directions shrinks.
 const queue=[],seen=new Set();
 function enqueue(indices){
   const key=indices.join(',');
   if(seen.has(key))return;
   seen.add(key);
   queue.push({indices,score:indices.reduce((s,i)=>s*levels[i],1)});
 }
 enqueue(axes.map(()=>0));
 while(queue.length&&attempts.length<96){
   queue.sort((a,b)=>b.score-a.score);
   const {indices}=queue.shift();
   const trial=axes.map((a,i)=>({...a,cap:a.single*levels[indices[i]]}));
   const attempt={caps:trial.map(a=>a.cap)};
   attempts.push(attempt);
   for(const values of grid(trial)){
     const sample=await probe(values);
     if(!sample.findings.length)continue;
     attempt.failure=cache.get(JSON.stringify(values));
     trial.forEach(({parameter,sign},i)=>{
       if(Math.sign(values[parameter])!==sign||indices[i]+1===levels.length)return;
       const next=indices.slice();next[i]++;enqueue(next);
     });
     break;
   }
   if(attempt.failure===undefined)return {...result,state:'sampled',axes:trial};
 }
 return {...result,state:queue.length?'budget-exhausted':'unresolved'};
}
