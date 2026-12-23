// Compile registered local charts only. No JavaScript is embedded in the native package.
import {createHash} from 'node:crypto';
import {spawnSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {unpack} from '../../web/avatar.mjs';
import {boundMouth} from '../../web/actors/mouth.mjs';

export async function stage(input, packs, output){
  const bytes=readFileSync(input);
  const source = await unpack(new Blob([bytes]),'c03-stage-v1');
  const digest=createHash('sha256').update(bytes).digest('hex');
  const {rig,interaction} = source;
  assert.equal(interaction.hitAlpha,128);
  const mouth = boundMouth(rig.link,rig.model.recipe.canvas.size);
  assert.deepEqual(rig.link.art.box,[514,704,594,744]);
  const lips = [];
  for(const smile of [0,1])for(let i=0;i<=16;i++)
    lips.push(Buffer.from(mouth.evaluate(i/16,smile).pixels).toString('base64'));
  const script = fileURLToPath(new URL('./stage_pack.py',import.meta.url));
  const result = spawnSync(process.env.STAGE_PYTHON || 'python3',
      ['-B',script,input,packs,output,...(process.env.STAGE_GROUP ? [process.env.STAGE_GROUP] : [])],{input:JSON.stringify({digest,lips,...motion(rig)}),stdio:['pipe','inherit','inherit']});
  if(result.error)throw result.error;
  assert.equal(result.status,0,'stage compiler failed');
}

import {TurnWalker} from '../../web/shared-turn.mjs';
import {signals,bind} from '../../web/actors/shared-response.mjs';
import {Overlay,clearance,constrain,mixPose} from '../../web/actors/blend.mjs';
import {solve} from '../../web/actors/motion.mjs';

// Keep only controls, never rasterized poses. The native player owns the clock,
// interruptions, committed footprint and panel displacement.
function motion({tracks,charts,link}){
  const actor = new TurnWalker(tracks);
  assert(actor.views.left && actor.views.right);
  const walk = [];
  let serial=0;
  function travel(facing,x,y){
    assert(actor.go([x,y],facing,++serial));
    while(actor.active){
      assert(walk.length<900);
      actor.step();
      const p=actor.pose;
      const [u,v]=p.rootOffset;
      if(p.turn){
        const {side,frame,route}=p.turn;
        const out=route==='out';
        if(side==='right'){
          const key=out?1:2;
          if(frame===1)walk.push([key,0,u,v]);
          walk.push([key,frame,u,v]);
          if(frame===41)walk.push([key,42,u,v]);
        }else walk.push([out===(frame>=4)?3:0,0,u,v]);
        continue;
      }
      const [l,r]=p.feet;
      const chart=charts[p.facing];
      const m=bind(signals(p,chart?.scale),chart);
      const mode={front:5,left:3,right:4}[p.facing];
      walk.push([mode,0,u,v,...l.local,l.lift,p.arm,...r.local,r.lift,0,
                 m.arm,m.chest,m.head,m.roll,m.gaze,m.smile,0,0]);
    }
  }
  travel('front',0,12);
  travel('left',-170,12);
  travel('right',0,12);
  travel('front',0,0);
  const wave=[], layer=new Overlay(), profile=charts.front.overlay;
  layer.greet();
  while(layer.running){
    layer.step();
    const pose=mixPose(bind({},charts.front),layer.pose,profile);
    const bone=raise=>solve(link.arms.skeleton.L,'L',{...pose,raise,lean:0,gather:0,breath:0},{active:false,swingArm:0});
    const margin=amount=>clearance(profile.hull,bone(amount).palm,profile.plane);
    const amount=constrain(pose.raise,margin), b=bone(amount);
    assert(!amount||margin(amount)>=0);
    wave.push([amount,b.open,0,0,...[b.upper,b.fore,b.hand,b.palm].flatMap(a=>[...a.slice(0,3),0,...a.slice(3),0])]);
  }
  const {neck,shoulder,elbow,wrist}=charts.left.pivots;
  assert([...walk,...wave].every(row=>row.every(Number.isFinite)));
  return {walk,wave,left:[...neck,...shoulder,...elbow,...wrist,...charts.left.radians,...charts.left.locks.flat()]};
}
