import {readFileSync} from 'node:fs';
import {PoseEvaluator} from '../../web/pose-runtime.mjs';
import {at,period} from './motion.mjs';
import assert from 'node:assert/strict';
const load = name=>JSON.parse(readFileSync(process.argv[2]+'/'+name+'.json'));
const recipe=load('recipe'), geometry=load('geometry'), viewer=new PoseEvaluator(recipe,geometry);
const channels=Object.keys(recipe.parameters);
const grid=new Map(), samples=480;
let min=Infinity,max=-Infinity, floorDrift=0,worst,maxGap=0,maxStep=0;
const cross=([a,b],[c,d],[e,f])=>(c-a)*(f-b)-(d-b)*(e-a);
let previous;
const excursions={};
function check(values, moving) {
  const {parts}=viewer.evaluate(values);
  grid.clear();
  for(const [index,part] of parts.entries()) {
    if(!part.vertices)continue;
    const {vertices,triangles}=geometry.parts[index].geometry;
    for(const [i,[x,y]] of part.vertices.entries()){
      const [x0,y0]=vertices[i];
      const k=y0*2048+x0;
      if(grid.has(k)) {
        const [u,v]=grid.get(k);
        maxGap=Math.max(maxGap,Math.hypot(u-x,v-y));
      } else grid.set(k,[x,y]);
      if(y0>=1260)floorDrift=Math.max(floorDrift,Math.hypot(x-x0,y-y0));
      if(moving){
        excursions[part.id]=Math.max(excursions[part.id]||0,Math.hypot(x-x0,y-y0));
        if(previous){
          const [u,v]=previous[index].vertices[i];
          maxStep=Math.max(maxStep,Math.hypot(x-u,y-v));
        }
      }
    }
    for(const [a,b,c] of triangles){
      const q=cross(part.vertices[a],part.vertices[b],part.vertices[c])/cross(vertices[a],vertices[b],vertices[c]);
      if(q<min){min=q;worst={id:part.id,at:vertices[a],values};}
      max=Math.max(max,q);
    }
  }
  if(moving) previous=parts;
}
for(let i=0;i<=samples;i++)check(at(period*i/samples),true);
for(let i=0;i<2**channels.length;i++)check(Object.fromEntries(channels.map((k,j)=>[k,i>>j&1?1:-1])),false);
assert.deepEqual(at(0),at(period));
assert.throws(()=>at(NaN));
assert.throws(()=>viewer.evaluate({tilt:1.01}));
assert.throws(()=>viewer.evaluate({tail:Infinity}));
assert.throws(()=>viewer.evaluate({other:0}));
for(const key of channels) assert.notDeepEqual(viewer.evaluate({[key]:1}),viewer.evaluate({}));
console.log(JSON.stringify({samples:samples+1,corners:2**channels.length,channels,min,max,worst,floorDrift,maxGap,maxStep,excursions},null,2));
assert(min>.24 && max<2 && maxGap<1e-7 && floorDrift===0 && maxStep<4);
