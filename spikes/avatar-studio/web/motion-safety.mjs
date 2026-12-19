// Model-space measurements, in the top-left Recipe canvas convention.
// The caller supplies evaluated world vertices (meshTargets), not local UVs.
import {meshGuard} from './mesh.mjs';

const cross=([x,y],[u,v],[a,b])=>(u-x)*(b-y)-(v-y)*(a-x);
const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
const point=v=>Array.isArray(v)&&v.length===2&&v.every(Number.isFinite);
const check=(ok,message)=>{if(!ok)throw Error(message)};
const tolerance=(value,fallback)=>{
 const n=value??fallback;
 check(Number.isFinite(n)&&n>=0,'Invalid tolerance');
 return n;
};

// Register points on the neutral triangle, then track the same material point
// through local mesh deformation and joint blending.
export function register(geometry,xy){
 check(point(xy),'Invalid registration point');
 for(const tri of geometry.triangles){
   const [a,b,c]=tri.map(i=>geometry.vertices[i]),area=cross(a,b,c);
   if(!area)continue;
   const weights=[cross(xy,b,c),cross(a,xy,c),cross(a,b,xy)].map(v=>v/area);
   if(weights.every(v=>v>=-1e-8)){
     return vertices=>[0,1].map(k=>tri.reduce((s,i,j)=>s+vertices[i][k]*weights[j],0));
   }
 }
 throw Error('Anchor outside registered mesh: '+xy);
}

// Pixel positions in a moving protected region, sampled against an isolated
// cover pass. Only originally opaque pixels count. Pixels outside the canvas
// are uncovered. A backdrop of the same color cannot conceal a missing layer.
export function coverageProbe(width,height,center,radius){
 check([width,height].every(v=>Number.isInteger(v)&&v>0)&&point(center)&&
   Number.isInteger(radius)&&radius>0&&radius<=128,'Invalid cover region');
 const alpha=(rgba,x,y)=>x<0||y<0||x>=width||y>=height?0:rgba[4*((height-1-y)*width+x)+3];
 let mask,owners;
 return (pixels,position=center,channels)=>{
   check(pixels?.length===4*width*height&&point(position),'Invalid cover sample');
   const [cx,cy]=position.map(Math.floor);
   if(!mask){
     mask=[];
     for(let dy=-radius;dy<=radius;dy++)for(let dx=-radius;dx<=radius;dx++){
       const x=cx+dx,y=cy+dy;
       if(alpha(pixels,x,y)>=250&&alpha(pixels,x-1,y)>=250&&alpha(pixels,x+1,y)>=250&&
          alpha(pixels,x,y-1)>=250&&alpha(pixels,x,y+1)>=250)mask.push([dx,dy]);
     }
     check(mask.length>0,'No opaque interior in protected region: '+center);
     if(channels){
       // The strongest neutral material is a location hint, not an inference
       // about which joint caused the loss. Later layers win exact ties.
       owners=new Array(mask.length);
       const best=new Uint8Array(mask.length);
       for(const id of channels.parts){
         const layer=channels.read([id]);
         mask.forEach(([dx,dy],i)=>{
           const v=alpha(layer,cx+dx,cy+dy);
           if(v&&v>=best[i]){best[i]=v;owners[i]=id}
         });
       }
       return {lost:0,pixels:mask.length,points:[]};
     }
   }
   const points=[];
   mask.forEach(([dx,dy],i)=>{
     const x=cx+dx,y=cy+dy;
     if(alpha(pixels,x,y)<128)points.push({x,y,owner:owners?.[i]});
   });
   const first=points.length?[points[0].x,points[0].y]:null;
   if(points.length&&channels){
     const full=channels.read(null);
     for(const p of points)p.compositeAlpha=alpha(full,p.x,p.y);
   }
   return {lost:points.length,first,pixels:mask.length,points};
 };
}

export class MotionSafety {
 constructor(model,profile={}){
   const {parts}=model.geometry;
   const map=new Map(parts.map(p=>[p.id,p.geometry]));
   check(map.size===parts.length&&parts.length,'Invalid part list');
   const pin=(id,xy)=>{
     check(map.has(id),'Unknown part: '+id);
     const project=register(map.get(id),xy);
     return byId=>project(byId.get(id).vertices);
   };
   this.layers=parts.map(({id,geometry:g})=>({
     id,g,guard:meshGuard(g),
     areas:g.triangles.map(t=>cross(...t.map(k=>g.vertices[k])))
   }));
   this.pairs=(profile.seams??[]).map(({a,b,at,limit})=>{
     check(a!==b,'Seam requires two parts');
     return {parts:[a,b],a:pin(a,at),b:pin(b,at),limit:tolerance(limit,.5)};
   });
   if(model.sharedCoverage){
     const used=new Map();
     for(const part of parts){
       part.geometry.vertices.forEach((xy,i)=>{
         const key=xy.join(','),a=used.get(key),get=m=>m.get(part.id).vertices[i];
         if(a&&a.id!==part.id)this.pairs.push({parts:[a.id,part.id],a:a.get,b:get,limit:1e-4});
         else used.set(key,{id:part.id,get});
       });
     }
   }
   this.soles=(profile.soles??[]).map(({part,at,limit})=>({
     part,pin:pin(part,at),limit:tolerance(limit,.5),origin:null
   }));
   this.covers=(profile.covers??[]).map(({parts,at,radius,follow,limit})=>{
     check(Array.isArray(parts)&&parts.length&&parts.every(id=>map.has(id)),'Unknown cover part');
     return {parts,position:follow?pin(follow,at):()=>at,limit:tolerance(limit,0),
       probe:coverageProbe(...model.recipe.canvas.size,at,radius)};
   });
   this.jump=tolerance(profile.jump,Math.max(...model.recipe.canvas.size)*.035);
   this.restore=tolerance(profile.restore,.25);
   this.previous=null;
   this.count=0;
   this.first={};
   this.byPart=new Map();
   this.peak={};
 }
 inspect(frame,{index,root=[0,0],contacts,interrupt=false,recovering=false,expected,readCover,identify=false}){
   check(index===this.count&&point(root),'Expected consecutive frames and finite root');
   const parts=new Map(frame.parts.map(p=>[p.id,p]));
   const findings=[],metrics={};
   const measure=(kind,ids,value,limit,at,extra={})=>{
     metrics[kind]=Math.max(metrics[kind]??0,value);
     this.peak[kind]=Math.max(this.peak[kind]??0,value);
     if(value<=limit)return;
     const issue={index,kind,parts:ids,value,limit,at,...extra};
     findings.push(issue);
     this.first[kind]??=issue;
     for(const id of ids){
       const key=JSON.stringify([kind,id]);
       if(this.byPart.has(key))continue;
       const pixel=extra.points?.find(p=>p.owner===id);
       const where=pixel?[pixel.x,pixel.y]:id===ids[1]&&extra.other?extra.other:at;
       this.byPart.set(key,{kind,id,index,at:where});
     }
   };
   check(frame.parts.length===this.layers.length,'Missing evaluated parts');
   for(const [j,{id,g,guard,areas}] of this.layers.entries()){
     const vertices=parts.get(id)?.vertices;
     check(Number.isFinite(frame.parts[j].opacity)&&frame.parts[j].opacity>=0&&frame.parts[j].opacity<=1,
       'Invalid opacity: '+id);
     check(frame.parts[j].id===id&&vertices?.length===g.vertices.length&&vertices.every(point),
       'Invalid evaluated mesh: '+id);
     metrics.mesh??=0;
     this.peak.mesh??=0;
     try{guard(vertices,id)}catch(error){
       const tri=g.triangles.findIndex((t,i)=>cross(...t.map(k=>vertices[k].map(Math.fround)))<areas[i]*.01);
       const at=tri<0?vertices[0]:vertices[g.triangles[tri][0]];
       const ratio=tri<0?null:cross(...g.triangles[tri].map(k=>vertices[k].map(Math.fround)))/areas[tri];
       measure('mesh',[id],1,0,at,{triangle:tri,areaRatio:ratio,
         reason:tri<0?error.message:ratio<=0?'fold':'collapse'});
     }
   }
   for(const pair of this.pairs){
     const a=pair.a(parts),b=pair.b(parts);
     measure('seam',pair.parts,distance(a,b),pair.limit,a,{other:b});
   }
   for(const sole of this.soles){
     const at=sole.pin(parts).map((v,k)=>v+root[k]);
     const state=contacts===undefined?'support':contacts[sole.part];
     check(['support','swing'].includes(state),'Unknown foot contact: '+sole.part);
     if(state==='swing'){sole.origin=null;continue}
     sole.origin??=at;
     measure('sole',[sole.part],distance(sole.origin,at),sole.limit,at,{origin:sole.origin});
   }
   if(interrupt||recovering||expected){
     const ref=expected?.parts??this.previous;
     check(ref?.length===frame.parts.length,'Missing recovery reference');
     const limit=expected||interrupt?this.restore:this.jump;
     for(const [j,p] of frame.parts.entries()){
       check(ref[j].id===p.id&&ref[j].vertices.length===p.vertices.length,'Recovery part mismatch');
       let max=0,vertex=0;
       p.vertices.forEach((v,i)=>{
         const d=distance(v,ref[j].vertices[i]);
         if(d>max){max=d;vertex=i}
       });
       measure('recovery',[p.id],max,limit,p.vertices[vertex],
         {vertex,reason:expected?'restore':interrupt?'handoff':'jump'});
       if((interrupt||expected)&&Math.abs(p.opacity-ref[j].opacity)>1e-4)
         measure('recovery',[p.id],Math.abs(p.opacity-ref[j].opacity),1e-4,p.vertices[0],{reason:'opacity'});
     }
   }
   // Never send an invalid mesh to the GPU. Do not mark this frame as a
   // successful cover check when the draw was skipped.
   if(!metrics.mesh)for(const cover of this.covers){
     const pos=cover.position(parts);
     const {lost,first,pixels,points}=cover.probe(readCover(cover.parts),pos,
       identify?{parts:cover.parts,read:readCover}:null);
     const owners=[...new Set(points.map(p=>p.owner).filter(Boolean))];
     const through=identify?points.filter(p=>p.compositeAlpha<128).length:null;
     measure('cover',owners.length?owners:cover.parts,lost,cover.limit,first??pos,
       {pixels,points,through,group:cover.parts});
   }
   this.previous=frame.parts.map(p=>({id:p.id,opacity:p.opacity,vertices:p.vertices.map(v=>v.slice())}));
   this.count++;
   return {index,findings,metrics};
 }
}
