import {rowMesh} from './row-rig.mjs';
import {projectMaskPart} from './joint-mask-pose.mjs';
import {add, groundClearance, rotate, solveLegFrame, subtract} from '/leg-joints.mjs';

const smooth = value => {
  const t = Math.min(1, Math.max(0, value));
  return t * t * (3 - 2 * t);
};
const weight = (y, [a,b]) => smooth((y-a)/(b-a));
const center = point => add(point, [.5,.5]);

export function bindLeg(bound, definition, side, coupled, {roll = false} = {}) {
  const {recipe, geometry} = bound;
  const leg = definition.sides[side];
  const prefix = side + '-leg-';
  const joint = name => prefix + name;
  const jointParameter = (name, channel, limit) => {
    recipe.parameters[joint(name) + '-' + channel] = {range: [-limit, limit],
      effects: [{target: joint(name), channel, gain: 1}]};
  };
  const joints = coupled ? ['pelvis','hip','knee','ankle'] : ['ankle'];
  for (const name of joints) {
    const id = joint(name);
    const parent = name === 'pelvis' ? 'body' : joint(leg.joints[name].parent);
    recipe.anchors[id] = {point: center(leg.joints[name].point)};
    recipe.joints[id] = {pivot: id, parent: coupled ? parent : side};
    geometry.joint_order.push(id);
    if (name !== 'pelvis') jointParameter(name, 'rotate', 85);
    if (name === 'pelvis' || name === 'hip' || (name === 'ankle' && roll)) {
      for (const channel of ['x','y']) jointParameter(name, channel, name === 'ankle' ? 12 : 5);
    }
  }
  for (const [group, ids] of Object.entries(leg.bindings)) {
    if (!coupled && group !== 'shaft') continue;
    for (const id of ids) {
      const part = geometry.parts.find(layer => layer.id === id);
      if (!part) throw Error('Missing joint layer ' + id);
      if (group === 'leg') {
        const rootBlend = leg.experimental.hipBlendY;
        const bendBlend = leg.experimental.kneeBlendY;
        const {geometry: mesh} = rowMesh(part.bounds, [...rootBlend, ...bendBlend].map(y => [y,0]), side);
        part.geometry = mesh;
        part.deformation = {version: 1, max_offset_px: leg.experimental.meshMaxOffsetPx,
          vertex_weights: mesh.vertices.map(([,y]) => {
            const engaged = weight(y-.5, rootBlend);
            const knee = weight(y-.5, bendBlend);
            return {body: 1-engaged, [joint('hip')]: engaged-knee, [joint('knee')]: knee};
          })};
      } else {
        const name = {shaft:'ankle', cuff:'knee', pelvis:'pelvis'}[group];
        part.weights = {[joint(name)]: 1};
      }
    }
  }
  return bound;
}

export function articulation(foot, leg, {side, mode, degrees}, contour) {
  const swing = foot.contact === 'swing';
  const phase = foot.swingPhase ?? 0;
  const lift = -foot.local[1];
  const {ankle, hip, knee} = leg.joints;
  const proposed = swing ? degrees * Math.sin(2*Math.PI*phase) * Math.sin(Math.PI*phase)**2 / (3*Math.sqrt(3)/8) : 0;
  const angle = mode === 'ik' ? 0 : proposed;
  const coupled = mode === 'ik';
  const answer = coupled && foot.local.some(value => value !== 0) ? solveLegFrame(leg, foot, 1) : null;
  const pose = answer?.status === 'ok' ? answer : null;
  const {pelvisOffset = [0,0], hipOffset = [0,0], hipAngle = 0, shinAngle = 0} = pose ?? {};
  const prefix = side + '-leg-';
  const values = {[prefix+'ankle-rotate']: angle - shinAngle};
  if (coupled) Object.assign(values, {
    [prefix+'pelvis-x']: pelvisOffset[0], [prefix+'pelvis-y']: pelvisOffset[1],
    [prefix+'hip-x']: hipOffset[0]-pelvisOffset[0], [prefix+'hip-y']: hipOffset[1]-pelvisOffset[1],
    [prefix+'hip-rotate']: hipAngle, [prefix+'knee-rotate']: shinAngle-hipAngle,
  });
  const placed = add(ankle.point, foot.local);
  const clearance = groundClearance(contour, point => add(placed, rotate(subtract(point, ankle.point), angle)),
    leg.contact.y);
  return {values, pose, answer, angle, clearance, lift, placed, local: foot.local, leg, side, coupled,
    groupPose: {
      shaft: [ankle.point, placed, angle],
      cuff: [knee.point, pose?.knee ?? add(knee.point, foot.local), shinAngle],
      leg: [hip.point, pose?.hip ?? hip.point, hipAngle],
    }};
}

export function jointMaskOptions(leg, side, coupled) {
  const groups = coupled ? ['shaft','cuff','leg'] : ['shaft'];
  const extraPad = Object.fromEntries(groups.flatMap(group => leg.bindings[group].map(id => [id, 80])));
  return {jointDelta: true, extraPad, project(frame, geometry, state) {
    if (!state || (!state.angle && !state.pose && !coupled)) return undefined;
    const owned = new Set(groups.flatMap(group => leg.bindings[group]));
    const key = state.values;
    return {key, position(id, layer) {
      if (!owned.has(id)) return undefined;
      const index = geometry.parts.findIndex(part => part.id === id);
      return projectMaskPart(layer, geometry.parts[index], frame.parts[index]);
    }, delta(group, axis, x, y) {
      const [owner, name] = group.split('-');
      if (owner !== side[0].toUpperCase() || !groups.includes(name)) return undefined;
      const [pivot, moved, angle] = state.groupPose[name];
      const point = [x,y];
      const inverse = add(pivot, rotate(subtract(point,moved), -angle));
      if (!coupled || name !== 'leg' || !state.pose) return point[axis]-inverse[axis];
      const blend = weight(inverse[1], leg.experimental.kneeBlendY);
      const root = weight(inverse[1], leg.experimental.hipBlendY);
      const [knee, target, shin] = state.groupPose.cuff;
      const shinDelta = point[axis]-add(knee,rotate(subtract(point,target),-shin))[axis];
      return root*(point[axis]-inverse[axis])*(1-blend)+shinDelta*blend;
    }};
  }};
}
