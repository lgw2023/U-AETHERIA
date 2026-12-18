// Pure pose sampling. No art coordinates or clock in the mapping.
const limit=(x,a,b)=>Math.max(a,Math.min(b,x));
export function signals(p,scale,attention={}){
 const {stride,lift}=scale??{};
 const out={swing:0,drive:0,balance:0,look:0,tilt:0,react:0};
 if(!p||p.turn||p.movement==='unbound')return out;
 for(const [key,field] of [['look','gaze'],['tilt','head'],['react','breath']]){
   const x=attention[field];
   if(Number.isFinite(x))out[key]=limit(x,-1,1);
 }
 if(!p.envelope||!Array.isArray(p.feet)||p.feet.length!==2)return out;
 const [l,r]=['left','right'].map(s=>p.feet.find(f=>f?.side===s));
 if(![stride,lift].every(x=>Number.isFinite(x)&&x>0)||
    ![l,r].every(f=>Number.isFinite(f?.local?.[0])&&Number.isFinite(f.lift)&&f.lift>=0)||
    ![p.envelope,p.arm,p.weight].every(x=>Number.isFinite(x)&&Math.abs(x)<=1)||p.envelope<0)return out;
 const spread=(r.local[0]-l.local[0])/stride;
 const power=Math.min(1,Math.hypot(spread,(l.lift+r.lift)/lift));
 const swing=.74*p.arm+.26*limit(spread,-1,1);
 out.drive=p.envelope;
 out.balance=p.weight*p.envelope;
 out.swing=swing*(.54+.46*power)-.085*out.balance;
 return out;
}

// A missing, malformed or out-of-contract channel is neutral, independently.
export function bind(input,profile){
 const result={};
 for(const key of ['arm','chest','head','roll','gaze','smile']){
   const [bound,...terms]=Array.isArray(profile?.[key])?profile[key]:[];
   let value=0;
   for(const pair of terms){
     if(!Array.isArray(pair)||pair.length!==2||!Object.hasOwn(input,pair[0])||
        !Number.isFinite(input[pair[0]])||!Number.isFinite(pair[1])){value=NaN;break}
     value+=input[pair[0]]*pair[1];
   }
   result[key]=Number.isFinite(bound)&&bound>0&&Number.isFinite(value)?limit(value,-bound,bound):0;
 }
 return result;
}
