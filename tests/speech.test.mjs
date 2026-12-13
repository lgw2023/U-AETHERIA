import test from 'node:test';
import assert from 'node:assert/strict';
import {compile} from '../adapters/webgl2/speech/geometry.mjs';
import {diamond} from '../adapters/webgl2/speech/diamond.mjs';

for(const args of [{},{left:0},{right:0},{mirror:true},{sx:2},{sy:2},{sx:2,sy:2}]) {
    test('diamond '+JSON.stringify(args),()=>{
        const m=compile(diamond(args));
        const {left=1,right=1,sx=1,sy=1}=args;
        assert.ok(m.mesh.edges.every(e=>e.count===2 || m.mesh.rim.includes(e)));
        for (const t of [0,1/65536,.5,1,.5,.1,0]) {
            const total=m.pose(t).reduce((x,y)=>x+y);
            assert.ok(Math.abs(total-1.75*t*(5+(left+right)*t)*sx*sy)<1e-10);
        }
    });
}
test('missing visible sample, hidden sample, invalid parameter and topology',()=>{
    const s=diamond();
    s.oral[78]=0;
    const p=compile(s);
    p.pose(0);
    assert.throws(()=>p.pose(1,42),e=>e.missing[0].area===1 && e.missing[0].frame===42);
    for(const t of [NaN,Infinity,-.1,1.01,'0']) assert.throws(()=>p.pose(t));
    for(const mutate of [s=>s.rows.pop(),s=>s.rows[0][4]=50,s=>s.rows[0][4]=9,
        s=>s.anchors.length=0,s=>s.mask[78]=0,s=>s.rows.push(s.rows[0])]) {
        const input=diamond();
        mutate(input);
        assert.throws(()=>compile(input));
    }
});
test('source ledger conserves mass and enforces the tooth gate',()=>{
    const s=diamond(), p=compile(s);
    for(const t of [0,.05,.5,.9,1]) {
        const total=new Float64Array(s.w*s.h), cover=p.pose(t);
        p.trace(t,(d,r,b,k,w,z)=>{
            assert.ok(w>0 && z>=0 && z<=1);
            if(s.teeth[b] && z>0) assert.ok(b===d && cover[d]>0);
            if(k===2) assert.ok(d===b && r===-1 && z===1);
            total[d]+=w;
        });
        assert.ok(total.every(x=>Math.abs(x-1)<1e-10));
    }
});
test('no implicit tooth neighbour and no missing material substitution',()=>{
    const s=diamond();
    s.neighbors=[];
    assert.throws(()=>compile(s),/tooth rule/);
    const missing=diamond();
    missing.speech[4*55+3]=0;
    const plan=compile(missing);
    plan.pose(0);
    assert.throws(()=>plan.pose(.5),e=>e.missing.some(x=>x.reason==='missing neighbor'));
});
