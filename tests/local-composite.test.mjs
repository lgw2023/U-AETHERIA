import test from 'node:test';
import assert from 'node:assert/strict';
import {validate} from '../adapters/webgl2/local/composite.mjs';

function rig() {
    const w=6,h=6,n=w*h*4,mid=4*(w*3+3);
    const planes=new Uint8Array(n*10);
    for(const k of [1,4,6])planes[k*n+mid+3]=255;
    planes[3*n+mid]=planes[3*n+mid+1]=255;
    const columns=new Float32Array(4*w);
    columns.set([3,3,3,0],12);
    const tile={w,h,x:0,y:0,num:2,den:3,dx:1,dy:1,columns,planes,trace:new Float32Array(w*h)};
    return {width:8,height:8,work:new Uint8Array(256),tiles:[tile]};
}
test('bounded tiles permit an independent stationary aperture',()=>{
    const binding=rig(), still=structuredClone(binding.tiles[0]);
    Object.assign(still,{x:4,dx:0,dy:0});
    still.planes.fill(0,4*144);
    binding.tiles.push(still);
    validate(binding);
});
for(const [kind,change] of [
    ['layout',t=>t.columns[0]=Infinity],
    ['trace',t=>t.trace[3]=1.01],
    ['scale',t=>t.den=4],
    ['bounds',t=>t.x=6],
    ['budget',t=>t.w=10000],
    ['motion',t=>t.dx=-1],
    ['aperture',t=>t.planes[144+87]=0],
    ['ownership',t=>t.planes[3*144]=232],
    ['marks',t=>t.planes[8*144]=255],
    ['neutral',t=>t.planes[4*144+84]=1],
    ['missing backing',t=>t.planes[6*144+87]=0],
    ['coverage',t=>t.planes[4*144+87]=190],
]) test('reject '+kind,()=>{
    const binding=rig();
    change(binding.tiles[0]);
    assert.throws(()=>validate(binding),new RegExp(kind));
});
test('overlapping work footprints cannot be committed in drawing order',()=>{
    const binding=rig();
    binding.tiles.push({...binding.tiles[0],x:3});
    assert.throws(()=>validate(binding),/bounds/);
});
