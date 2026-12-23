// World units belong to the motion track. Canvas pixels and CSS points can
// change independently of its foot contacts and the source texture size.
const pair=(v,ok)=>Array.isArray(v)&&v.length===2&&v.every(ok);
const dimension=n=>Number.isSafeInteger(n)&&n>0&&n<=8192;
export function stageSpace({size:world,home,focus},output){
 const size=output===undefined?world:output?.size;
 if(![world,size].every(v=>pair(v,dimension)&&v[0]*v[1]<=16777216)||
    ![home,focus].every(p=>pair(p,(n,i)=>Number.isFinite(n)&&n>=0&&n<world[i])))
   throw Error('Invalid stage geometry');
 const scale=Math.min(...size.map((v,i)=>v/world[i]));
 const anchor=output?.anchor===undefined?
    home.map((v,i)=>(size[i]-world[i]*scale)/2+v*scale):output.anchor;
 if(!pair(anchor,Number.isFinite))throw Error('Invalid stage anchor');
 const origin=anchor.map((n,i)=>n-home[i]*scale);
 if(origin.some((n,i)=>n< -1e-7||n+world[i]*scale>size[i]+1e-7))throw Error('Clipped stage');
 const project=p=>p.map((v,i)=>origin[i]+v*scale);
 const unit=p=>project(p).map((v,i)=>v/size[i]);
 const local=uv=>uv.map((v,i)=>(v*size[i]-origin[i])/scale);
 const tap=(uv,root)=>local(uv).map((v,i)=>v+root[i]-home[i]);
 const frame=(root,offset)=>({
   root:project(root),size,focus:unit(focus),
   extent:world.map((v,i)=>v*scale/size[i]),
   image:[...project(offset),...world.map(n=>n*scale)]
 });
 return {size,origin,scale,project,unit,local,tap,frame};
}
