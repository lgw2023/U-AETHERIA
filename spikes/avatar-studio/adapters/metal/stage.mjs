// Compile registered local charts only. No JavaScript is embedded in the native package.
import {spawnSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {unpack} from '../../web/avatar.mjs';
import {boundMouth} from '../../web/actors/mouth.mjs';

export async function stage(input, packs, output){
  const source = await unpack(new Blob([readFileSync(input)]),'c03-stage-v1');
  const {rig,interaction} = source;
  assert.equal(interaction.hitAlpha,128);
  const mouth = boundMouth(rig.link,rig.model.recipe.canvas.size);
  assert.deepEqual(rig.link.art.box,[514,704,594,744]);
  const lips = [];
  for(const smile of [0,1])for(let i=0;i<=16;i++)
    lips.push(Buffer.from(mouth.evaluate(i/16,smile).pixels).toString('base64'));
  const script = fileURLToPath(new URL('./stage_pack.py',import.meta.url));
  const result = spawnSync(process.env.STAGE_PYTHON || 'python3',
      ['-B',script,input,packs,output],{input:JSON.stringify({lips}),stdio:['pipe','inherit','inherit']});
  if(result.error)throw result.error;
  assert.equal(result.status,0,'stage compiler failed');
}
