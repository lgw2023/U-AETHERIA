import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {add, groundClearance, rotate, subtract} from '../../web/leg-joints.mjs';
import {rollSole} from '../../web/sole-roll.mjs';

const source = process.argv[2] ?? new URL('./profiles/s05-r11-sole-v1.json', import.meta.url);
const {sides} = JSON.parse(readFileSync(source));
const results = {};
for (const [side,sole] of Object.entries(sides)) {
  let minClearancePx = Infinity, maxClearancePx = -Infinity, anchorErrorPx = 0, samples = 0;
  const tangentEvents = [], fixedEndpointPenetrationPx = {};
  const heelSign = sole.heelSign ?? -1;
  for (const [name,sign] of [['heel',heelSign],['toe',-heelSign]]) {
    const chain = sole[name];
    const placeFixed = q => add(chain.point,rotate(subtract(q,chain.point),sign*4));
    fixedEndpointPenetrationPx[name] = Math.max(0,-groundClearance(sole.contour,placeFixed,sole.neutral.y));
    for (let idx = 0; idx <= 1000; idx++) {
      const angle = sign*idx/100;
      const {point,anchor,translation} = rollSole(sole,angle);
      const place = q => add(rotate(q,angle),translation);
      const clearance = groundClearance(sole.contour,place,sole.neutral.y);
      minClearancePx = Math.min(minClearancePx,clearance);
      maxClearancePx = Math.max(maxClearancePx,clearance);
      anchorErrorPx = Math.max(anchorErrorPx,Math.hypot(...subtract(place(point),anchor)));
      samples++;
    }
    for (const {angleDegrees,old,new:next} of chain.events) {
      if (Math.abs(angleDegrees) > 10) break;
      const previous = rollSole(sole,angleDegrees-sign*1e-6);
      assert.deepEqual(previous.point,old);
      const following = rollSole(sole,angleDegrees);
      assert.deepEqual(following.point,next);
      const oldTranslation = subtract(previous.anchor,rotate(old,angleDegrees));
      const translationErrorPx = Math.hypot(...subtract(oldTranslation,following.translation));
      assert.ok(translationErrorPx < 1e-9);
      tangentEvents.push({name,angleDegrees,old,next,translationErrorPx});
    }
  }
  assert.deepEqual(rollSole(sole,0).translation,[0,0]);
  assert.ok(Math.abs(minClearancePx) < 1e-9 && Math.abs(maxClearancePx) < 1e-9 && anchorErrorPx < 1e-9);
  results[side] = {samples,minClearancePx,maxClearancePx,anchorErrorPx,neutralExact:true,
    fixedEndpointPenetrationPx,tangentEvents};
}
console.log(JSON.stringify(results,null,2));
