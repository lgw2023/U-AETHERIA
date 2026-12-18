// Cross-check the native cadence, handoff, center tap and recovery against Studio.
import {LivePlayback} from '../../web/live-stage.mjs';
import {execFileSync} from 'node:child_process';
import {readFileSync} from 'node:fs';
import assert from 'node:assert/strict';
const [page,index,track]=process.argv.slice(2);
const item=JSON.parse(readFileSync(page,'utf8').split('id="items">')[1].split('</script>')[0])[Number(index)];
if(process.argv[5]){
 await verifyShared(item,track,process.argv[5]);
}else verifyOriginal();
function verifyOriginal(){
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
}
// Use the new calibration only for this in-memory oracle. Neither source
// bindings nor the stored Studio page are modified.
async function verifyShared(item,binary,file){
 const {boundaryTrack,directions}=await import('../../web/motion-calibration.mjs');
 const {rig}=JSON.parse(readFileSync(file).subarray(81));
 const {calibration}=rig.native;
 assert.deepEqual(rig.model,item.model);
 const {bindings}=item.model;
 for(const a of calibration.axes){
   const b=bindings[a.control], i=+(a.sign>0);
   b.checked[i]=b.limits[i]=a.sign*a.cap*calibration.margin;
 }
 const axes=directions(bindings,false).map(a=>({...a,cap:a.extent}));
 const player=new LivePlayback(bindings,{axes,research:false,selection:'limited'});
 const inputs=[],expected=new Map();
 function add(t,event,values,phase,interrupt=false){
   const h=values?.[bindings.head?.parameter]??0,b=values?.[bindings.breath?.parameter]??0;
   if(values)expected.set(inputs.length,[h,0,b,phase,Number(interrupt)]);
   inputs.push(t<0?[-1,0,h,b]:[t,event?.type==='touch'?2:0,event?.x??0,0]);
 }
 for(const {values} of boundaryTrack(bindings,false))add(-1,null,values,'idle');
 for(let k=0;k<=480;k++){
   const t=k/60,row=player.next(t);
   if(row)player.presented(row);
   add(t,null,row?.values,row?.phase,row?.interrupt);
 }
 const rows=execFileSync(binary,['--verify',file],{input:inputs.map(a=>a.join(' ')).join('\n'),encoding:'utf8'}).trim().split('\n');
 for(const line of rows){
   const [key,h,g,b,phase,edge]=line.split(' '),k=Number(key);
   const ref=expected.get(k);
   assert(ref,'unexpected frame '+k);
   assert([h,g,b].every((v,i)=>Math.abs(Number(v)-ref[i])<1e-10),'pose '+k);
   assert.equal(phase,ref[3]);
   assert.equal(Number(edge),ref[4]);
   expected.delete(k);
 }
 assert.equal(expected.size,0);
 console.log(rows.length,'checked shared submissions including 241 boundary samples');
}
