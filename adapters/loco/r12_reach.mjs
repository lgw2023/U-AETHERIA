import {readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {add, rotate, subtract} from '../../web/leg-joints.mjs';
import {constrainedLeg} from '../../web/constrained-leg.mjs';
import {footContact} from '../../web/sole-roll.mjs';

const profile = name => JSON.parse(readFileSync(new URL('./profiles/'+name+'.json',import.meta.url)));
const joints = profile('s05-r10-joints').sides;
const soles = profile('s05-r11-sole-v1').sides;
const {rightLeg} = profile('s05-r11-motion-v1');
const flex = profile('s05-r12-flex-v1');
const packets = JSON.parse(readFileSync(process.argv[2]));
const policies = {
  strict: {maxHipTravelPx:4,maxFlexDegrees:14},
  moreFlex: {maxHipTravelPx:4,maxFlexDegrees:41},
  localTravel: {maxHipTravelPx:8.5,maxFlexDegrees:14},
};
const summary = {};
const rows = [];
for (const roll of [0,2,4]) {
  const sides = {};
  for (const side of ['right','left']) {
    const leg = joints[side].joints;
    const counts = {};
    for (const [name, limits] of Object.entries(policies)) {
      const policy = {...(side === "right" ? rightLeg : {}),...flex[side+"Leg"],...limits};
      // Geometry compares individual leg targets. The left side uses its own
      // bone lengths and branch. No left material or pelvis weights are assigned.
      const requests = [];
      for (const packet of packets) {
        const foot = packet.feet.find(foot => foot.side === side);
        const {angle,translation,state} = footContact(foot,soles[side],packet.timing,{roll,swing:roll ? 1 : 0});
        const ankle = leg.ankle.point;
        const target = add(add(rotate(ankle,angle),translation),foot.local);
        const solution = constrainedLeg(leg,target,policy,-foot.local[1]);
        requests.push({track:packet.track,phase:packet.phase,grid:packet.grid,state,angle,target,...solution});
      }
      const grid = requests.filter(row => row.grid);
      const rejected = grid.filter(row => row.status !== 'ok');
      const hardest = grid.reduce((a,b) => a.minimumHipTravelPx < b.minimumHipTravelPx ? b : a);
      const ok = grid.filter(row => row.status === 'ok');
      const max = (list, measure) => Math.max(0,...list.map(measure));
      const consecutive = grid.flatMap((row,i) => row.status === 'ok' && grid[i-1]?.status === 'ok' &&
        grid[i-1].track === row.track ? [Math.hypot(...subtract(row.knee,grid[i-1].knee))] : []);
      counts[name] = {samples:grid.length, rejected:rejected.length,
        reasons:Object.fromEntries([...new Set(rejected.map(row => row.reason))].map(reason =>
          [reason,rejected.filter(row => row.reason === reason).length])),
        maxRequiredHipPx:hardest.minimumHipTravelPx, hardest,
        maxSolvedHipPx:max(ok,row => Math.hypot(...row.hipOffset)),
        maxSolvedFlexDegrees:max(ok,row => row.flex), maxLengthErrorPx:max(ok,row => row.lengthError),
        maxAdjacentKneePx:Math.max(0,...consecutive),
        firstRejected:rejected[0], steadyOneEighth:requests.find(row => row.track === 'steady' && row.phase === '1/8')};
      rows.push({roll,side,policy:name,requests});
    }
    sides[side] = counts;
  }
  summary[roll] = sides;
}
for (const [file,value] of [['reach-report.json',summary],['reach-phases.json',rows]]) {
  writeFileSync(join(process.argv[3],file),JSON.stringify(value)+'\n');
}
