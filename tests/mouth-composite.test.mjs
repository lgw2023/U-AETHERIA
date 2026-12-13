import test from 'node:test';
import assert from 'node:assert/strict';
import {validate} from '../adapters/webgl2/local/composite.mjs';

const w=4,h=8,step=w*h*4,at=(y,layer)=>layer*step+4*(y*w+1);
function rig() {
    const planes=new Uint8Array(10*step);
    const columns=new Float32Array(w*4),trace=new Float32Array(w*h);
    columns.set([3.75,1,1.25,.8],4);
    for(let y=1;y<=6;y++){
        for(const n of [0,1,2,4])planes[at(y,n)+3]=255;
        planes[at(y,3)]=255;
        planes[at(y,3)+(y===4?3:y<4?1:2)]=255;
    }
    return {kind:'mouth',width:w,height:h,work:planes.slice(0,step),
            tiles:[{w,h,x:0,y:0,num:1,den:1,dx:0,dy:0,planes,columns,trace}]};
}

test('closed seam with asymmetric travel',()=>validate(rig()));
test('no donor required for a zero envelope',()=>{
    const b=rig(), t=b.tiles[0];
    t.columns.fill(0,5,7);
    t.planes.fill(0,step,3*step);
    validate(b);
});
test('only backed, explicitly authorized retreat passes',()=>{
    const b=rig(), t=b.tiles[0];
    t.trace[5]=.5;
    assert.throws(()=>validate(b),/missing skin 1,1/);
    t.planes[at(1,5)+3]=255;
    validate(b);
});
for(const [reason,edit] of [
    ['missing oral',t=>t.planes[at(4,1)+3]=0],
    ['missing upper rim',t=>t.planes[at(3,2)+3]=0],
    ['missing lower rim',t=>t.planes[at(5,4)+3]=254],
    ['protected',t=>t.planes[at(2,6)]=255],
    ['ownership',t=>t.planes[at(4,3)+1]=255],
    ['broken strip',t=>t.planes[at(3,3)]=0],
    ['unbound motion',t=>t.columns[1]=1],
    ['fold',t=>t.columns[6]=2],
    ['curve',t=>t.columns[5]=-.01],
    ['retreat',t=>t.trace[1]=1],
    ['neutral work',t=>t.planes[at(3,0)]=1],
    ['mouth motion',t=>t.dx=1],
])test('reject '+reason,()=>{
    const b=rig();
    edit(b.tiles[0]);
    assert.throws(()=>validate(b),new RegExp(reason));
});
