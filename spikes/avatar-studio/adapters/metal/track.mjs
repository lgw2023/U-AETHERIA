// Cross-check the native cadence, handoff, center tap and recovery against Studio.
import {LivePlayback} from '../../web/live-stage.mjs';
import {execFileSync,spawnSync} from 'node:child_process';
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
 const {bindings}=structuredClone(item.model);
 const clock=new LivePlayback(item.model.bindings,item.modes.checked);
 for(const a of calibration.axes){
   const b=bindings[a.control], i=+(a.sign>0);
   b.checked[i]=b.limits[i]=a.sign*a.cap*calibration.margin;
 }
 const axes=directions(bindings,false).map(a=>({...a,cap:a.extent}));
 // The independent trial envelope controls PoseEvaluator inputs. Normalize
 // cadence by the unmodified recipe limits, just as LivePlayback.pose does.
 class SharedPlayback extends LivePlayback {
   pose(values,attending){return clock.pose(values,attending)}
 }
 const player=new SharedPlayback(bindings,{axes,research:false,selection:'limited'});
 const events=new Map(),types=['none','press','touch','redirect','move','release','cancel'];
 for(const [k,type,x=0] of [[510,'move',-.9],[545,'move',.8],[630,'press',.2],[641,'move',-.9],
   [658,'move',.7],[701,'release'],[763,'touch',-.8],[797,'touch',.94],[865,'redirect',-.8],
   [890,'cancel'],[960,'press'],[964,'release'],[975,'press'],[976,'release']])events.set(k,{type,x});
 const inputs=[],expected=new Map();
 function add(t,event,values,phase,interrupt=false){
   const h=values?.[bindings.head?.parameter]??0,b=values?.[bindings.breath?.parameter]??0;
   if(values)expected.set(inputs.length,[h,0,b,phase,Number(interrupt)]);
   inputs.push(t<0?[-1,0,h,b]:[t,types.indexOf(event?.type??'none'),event?.x??0,0]);
 }
 for(const {values} of boundaryTrack(bindings,false))add(-1,null,values,'idle');
 for(let k=0;k<=1100;k++){
   const t=k/60,event=events.get(k),row=player.next(t,event);
   if(row)player.presented(row);
   add(t,event,row?.values,row?.phase,row?.interrupt);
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
 // Sweep the interior as well as the boundary. The first pose establishes
 // the protected mask. Reject the very first step outside every fitted side.
 function grid(b){
   return b?Array.from({length:49},(_,i)=>b.checked[+(i>24)]*(Math.abs(i-24)/24)):[0];
 }
 const neutral='-1 0 0 0\n';
 const poses=grid(bindings.head).flatMap(h=>grid(bindings.breath).map(b=>'-1 0 '+h+' '+b+'\n'));
 const replay=input=>spawnSync(binary,['--verify',file],{input,encoding:'utf8',timeout:60000});
 const sweep=replay(neutral+poses.join(''));
 assert.equal(sweep.status,0,sweep.stderr);
 assert.equal(sweep.stdout.trim().split('\n').length,poses.length+1);
 for(const axis of axes){
   const outside=axis.sign*axis.extent*1.001;
   const rejected=replay(neutral+[-1,0,axis.control==='head'?outside:0,axis.control==='breath'?outside:0].join(' ')+'\n');
   assert.equal(rejected.status,8);
   assert.match(rejected.stderr,/unsafe pose/);
 }
 console.log(poses.length,'interior grid poses,',axes.length,'out-of-range rejections');
}
