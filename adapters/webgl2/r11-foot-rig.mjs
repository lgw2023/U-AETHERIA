import {add, rotate, subtract} from '/leg-joints.mjs';
import {footContact, rollSole} from '/sole-roll.mjs';
import {bindLeg, jointMaskOptions} from './joint-rig.mjs';
import {bindS05Upper} from './r08-s05-upper.mjs';

const sides = ['right', 'left'];

export function bindRollingFeet(chart, definition) {
  const bound = bindS05Upper(chart);
  for (const side of sides) bindLeg(bound, definition, side, false, {roll: true});
  return bound;
}

export function rollingPose(packet, definition, profile, limits, isolated) {
  const values = {}, feet = {};
  for (const foot of packet.feet) {
    const {side, local} = foot;
    const leg = definition.sides[side];
    const sole = profile.sides[side];
    const angle = isolated?.side === side ? isolated.angle : 0;
    const contact = isolated ? {state: angle < 0 ? 'HeelContact' : angle ? 'ToeContact' : 'FlatSupport',
      angle, ...rollSole(sole, angle)} : footContact(foot, sole, packet.contactTiming, limits);
    const pivot = leg.joints.ankle.point;
    const rotatedPivot = contact.angle === 0 ? pivot : add(rotate(pivot, contact.angle), contact.translation);
    const offset = subtract(rotatedPivot, pivot);
    const prefix = side + '-leg-ankle-';
    Object.assign(values, {[prefix+'rotate']: contact.angle, [prefix+'x']: offset[0], [prefix+'y']: offset[1]});
    feet[side] = {...contact, offset, values, groupPose: {shaft: [pivot, add(rotatedPivot, local), contact.angle]}};
  }
  return {values, feet};
}

export function rollingMasks(definition) {
  const options = sides.map(side => jointMaskOptions(definition.sides[side], side, false));
  return {jointDelta: true, extraPad: Object.assign({}, ...options.map(option => option.extraPad)),
    project(frame, geometry, pose) {
      const projected = options.map((option, i) => option.project(frame, geometry, pose.feet[sides[i]]));
      if (!projected.some(Boolean)) return undefined;
      return {key: pose.values,
        position: (id, layer) => projected[0]?.position(id, layer) ?? projected[1]?.position(id, layer),
        delta: (...args) => projected[0]?.delta(...args) ?? projected[1]?.delta(...args)};
    }};
}
