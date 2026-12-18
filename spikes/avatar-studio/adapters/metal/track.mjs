// Cross-check the native cadence, handoff, center tap and recovery against Studio.
import {LivePlayback} from '../../web/live-stage.mjs';
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const [page,index,track]=process.argv.slice(2);
const item=JSON.parse(readFileSync(page,'utf8').split('id="items">')[1].split('</script>')[0])[Number(index)];
const player=new LivePlayback(item.model.bindings,item.modes.checked,false,
  {core_epoch:'0'.repeat(32),presentation_generation:1});
const rows=execFileSync(track,{encoding:'utf8'}).trim().split('\n');
const poses=new Map(rows.map(line=>{
 const [k,...args]=line.split(' ').map(Number);
 return [k,args];
}));
assert.equal(poses.size,rows.length);
const {head,gaze}=item.model.bindings;
let restores=0;
for(let k=0;k<=11040;k++){
 const tap=k>=180&&(k-180)%300===0&&k<10980;
 const row=player.next(k/60,tap?{type:'touch',x:0}:undefined);
 assert.equal(!!row,poses.has(k),'cadence at tick '+k);
 if(!row)continue;
 player.presented(row);
 const [h,g,t]=poses.get(k);
 assert(Math.abs(h-(row.values[head.parameter]??0))<1e-10);
 assert(Math.abs(g-(row.values[gaze.parameter]??0))<1e-10);
 assert.equal(!!t,row.phase==='touch');
 if(row.expected)restores++;
 poses.delete(k);
}
assert.equal(poses.size,0);
assert.equal(restores,36);
console.log(rows.length,'matched submissions,',restores,'restores');
