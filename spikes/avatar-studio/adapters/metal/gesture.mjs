// Native clock replay against Studio. All coordinates are normalized to the rendered image.
import {readFileSync} from 'node:fs';
import {execFileSync} from 'node:child_process';
import assert from 'node:assert/strict';
import {LivePlayback} from '../../web/live-stage.mjs';
const [page,index,track]=process.argv.slice(2);
const item=JSON.parse(readFileSync(page,'utf8').split('id="items">')[1].split('</script>')[0])[Number(index)];
const {bindings}=item.model;
const player=new LivePlayback(bindings,item.modes.checked);
const events=new Map();
const add=(k,type,x=0)=>events.set(k,{type,x});
for(let i=0;i<=90;i++)add(12+i,'move',Math.sin(i*.08));
add(215,'press',-.78);add(217,'release');
add(225,'press',0);add(226,'release');
add(239,'press',.14);add(244,'release');
add(251,'press',.8);add(252,'release');
add(365,'press',.7);
for(let i=0;i<70;i++)add(382+i,'move',Math.cos(i*.1));
add(456,'release');
add(510,'press',-.67);add(597,'release');
add(660,'touch',-.82);add(681,'touch',.8);add(720,'redirect',-1);
add(755,'cancel');add(833,'redirect',1);
add(860,'move',.5);add(866,'cancel');
add(931,'press',.1);add(932,'release');
add(960,'press',.05);add(961,'release');
let input='',expected=[];
for(let k=0;k<=1100;k++){
 const event=events.get(k),t=k/60;
 input+=t+' '+(event?.type??'none')+' '+(event?.x??0)+'\n';
 const row=player.next(t,event);
 if(!row)continue;
 player.presented(row);
 expected.push([k,row.values[bindings.head.parameter]??0,row.values[bindings.gaze.parameter]??0,row.phase,+row.interrupt]);
}
if(!track){console.log(expected.length,[...new Set(expected.map(r=>r[3]))]);process.exit(0)}
const actual=execFileSync(track,['gesture'],{input,encoding:'utf8'}).trim().split('\n');
assert.equal(actual.length,expected.length);
for(const [i,line] of actual.entries()){
 const [tick,h,g,phase,interrupt]=line.split(' '),[k,head,gaze,state,edge]=expected[i];
 assert.deepEqual([+tick,phase,+interrupt],[k,state,edge]);
 assert(Math.abs(h-head)<1e-9&&Math.abs(g-gaze)<1e-9,'diverged at '+k+' '+line+' vs '+expected[i]);
}
console.log(actual.length,'gesture samples match Studio');
