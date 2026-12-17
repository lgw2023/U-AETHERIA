import test from 'node:test';
import assert from 'node:assert/strict';
import {TurnWalker} from '../web/shared-turn.mjs';

function fixture() {
  const gait = {step:[15,10], ticks:[8,9,10], lift:11, powerDistance:20, spread:2, sway:1, bob:2};
  const front = {...gait, facing:'front', soles:{left:[20,0], right:[-20,0]}};
  const right = {...gait, facing:'right', soles:{left:[5,-3], right:[-5,0]}};
  const a = {xy:[20,0], yaw:0, lift:0}, b = {xy:[-20,0], yaw:0, lift:0};
  const c = {xy:[5,-3], yaw:90, lift:0}, d = {xy:[-5,0], yaw:90, lift:0};
  const out = [
    {yaw:0, left:a, right:b},
    {yaw:23, left:{xy:[14,-7],yaw:45,lift:6}, right:b},
    {yaw:45, left:c, right:b},
    {yaw:67, left:c, right:{xy:[-14,-6],yaw:45,lift:6}},
    {yaw:90, left:c, right:d},
  ];
  return {front, right:{gait:right, out, back:[...out].reverse()}};
}
function tick(w, count=1) {
  while (count--) w.step();
  return w.pose;
}
function finish(w) {
  for (let i=0; w.active && i<500; i++) tick(w);
  assert(!w.active);
  return w.pose;
}

test('turn in place, walk, brake before switching direction and dock exactly', () => {
  const w = new TurnWalker(fixture(), [10,8]);
  assert(w.go([140,8],'right',1));
  assert.equal(tick(w,2).yaw,45);
  assert.deepEqual(w.pose.rootOffset,[10,8]);
  assert.equal(tick(w,2).yaw,90);
  assert.equal(tick(w,11).movement,'walk');
  assert(w.go([-60,3],'front',2));
  assert.equal(tick(w,6).movement,'brake');
  assert.equal(tick(w,10).yaw,90);
  assert.equal(tick(w).yaw,67);
  assert.deepEqual(finish(w).rootOffset,[-60,3]);
});

test('newest intent wins in a turn, stop drains committed turn without walking', () => {
  const w = new TurnWalker(fixture());
  w.go([100,0],'right',1);
  const start=tick(w);
  w.go([50,30],'front',2);
  assert(!w.stop(2));
  assert(!w.face('front',1));
  assert(!w.go([NaN,3],'right',3));
  assert.deepEqual(w.pose.feet,start.feet);
  assert(w.stop(3));
  assert.equal(finish(w).yaw,90);
  assert.deepEqual(w.pose.rootOffset,[0,0]);
  assert(w.face('front',4));
  tick(w,2);
  assert(w.go([30,8],'right',5));
  assert.deepEqual(finish(w).rootOffset,[30,8]);
  assert.equal(w.pose.generation,5);
});

test('unavailable facing falls back only for travel, unbound model stays still', () => {
  const w = new TurnWalker(fixture());
  assert(!w.face('left',1));
  assert(w.go([-50,0],'left',1));
  assert.equal(w.pose.fallback,'left');
  assert.equal(finish(w).yaw,0);
  const empty = new TurnWalker({});
  assert(!empty.go([10,0],'right',1));
  assert.equal(empty.pose.movement,'unbound');
});

test('reject broken tracks, flying shoes, moving supports and wrong endpoints', () => {
  for (const corrupt of [
    r=>r.back=null, r=>r.out[2].yaw=-1, r=>r.out[2].left={...r.out[2].left,xy:[6,2]},
    r=>r.out[3].left={...r.out[3].left,lift:3}, r=>r.gait.soles.right[1]=1,
    r=>r.out.splice(2,1), r=>r.gait.facing='left', r=>r.out[3].right.yaw=NaN,
  ]) {
    const p=fixture();
    corrupt(p.right);
    assert(!new TurnWalker(p).face('right',1));
  }
});

test('continuous contact never changes anchor or sole angle across handoffs', () => {
  const w=new TurnWalker(fixture());
  let prev=w.pose, pairs=0;
  for (let i=0;i<1000;i++) {
    if (i%37===0) w.go([i%160-80,i%7],i%2?'right':'front',i+1);
    else if (i%47===0) w.stop(i+1);
    const p=tick(w);
    assert(p.feet.some(f=>!f.lift));
    for (const [j,f] of p.feet.entries()) {
      const last=prev.feet[j];
      if (last.lift || f.lift) continue;
      assert.deepEqual(f.world,last.world);
      assert.equal(f.yaw,last.yaw);
      pairs++;
    }
    prev=p;
  }
  assert(pairs>=1000);
});

test('crossing from right to left commits a front stance and isolates input data', () => {
  const p=fixture();
  const out=p.right.out.map(row=>({
    yaw:-row.yaw,
    left:{...row.left,yaw:-row.left.yaw},
    right:{...row.right,yaw:-row.right.yaw},
  }));
  p.left={gait:{...p.right.gait,facing:'left'},out,back:[...out].reverse()};
  const w=new TurnWalker(p);
  p.left.out[1].yaw=88;
  assert(w.face('right',1));
  finish(w);
  assert(w.face('left',2));
  const mid=tick(w,4);
  assert.equal(mid.facing,'front');
  assert(mid.feet.every(f=>!f.lift));
  assert.equal(tick(w).yaw,-23);
  assert.equal(finish(w).yaw,-90);
});

test('consume desktop travel only between strides, preserving facing and command order',()=>{
 const w=new TurnWalker(fixture(),[510,690]);
 for(let id=1;id<=3;id++){
   assert(w.go([680,690],'right',id));
   tick(w,6);
   assert(!w.reanchor([510,690]));
   assert.deepEqual(finish(w).rootOffset,[680,690]);
   assert(!w.reanchor([NaN,0]));
   assert(w.reanchor([510,690]));
   assert.deepEqual(w.pose.rootOffset,[510,690]);
   assert.equal(w.pose.facing,'right');
   assert(!w.active&&!w.go([680,690],'right',id));
 }
});
