import {constrainedLeg} from '/constrained-leg.mjs';
import {flexLeg} from '/flex-leg.mjs';
import {projectMaskPart} from './joint-mask-pose.mjs';
import {rowMesh} from './row-rig.mjs';

const center = ([x,y]) => [x+.5,y+.5];
const channel = (id,name) => id + '-' + name;
const ease = (value, [a,b]) => {
  const t = Math.max(0, Math.min(1, (value-a)/(b-a)));
  return t*t*(3-2*t);
};

function rowWeight(curve, row) {
  if (row < curve[0][0]) return curve[0][1];
  for (let i = 1; i < curve.length; i++) {
    const [end, b] = curve[i], [start, a] = curve[i-1];
    if (row <= end) return a+(b-a)*(row-start)/(end-start);
  }
  return curve.at(-1)[1];
}

export function bindLocalFlex(bound, chart, leg, policy) {
  const side = policy.side ?? 'right';
  const prefix = side + '-flex-';
  const {recipe,geometry} = bound;
  for (const [name,parent] of [['pelvis','body'], ['hip',prefix+'pelvis'], ['knee',prefix+'hip']]) {
    const id = prefix+name;
    recipe.anchors[id] = {point:center(leg.joints[name].point)};
    recipe.joints[id] = {parent,pivot:id};
    geometry.joint_order.push(id);
    const controls = name === 'knee' ? ['rotate'] : name === 'hip' ? ['x','y','rotate'] : ['x','y'];
    for (const control of controls) {
      const limit = control === 'rotate' ? 41 : policy.maxHipTravelPx;
      recipe.parameters[channel(id,control)] = {range:[-limit,limit],effects:[{target:id,channel:control,gain:1}]};
    }
  }
  for (const id of policy.mesh.layers) {
    const part = geometry.parts.find(part => part.id === id);
    if (part?.side !== side || part.mode !== 'row') throw Error('Unexpected leg ownership: ' + id);
    const {rootBlendY,kneeBlendFromJointPx,cuffBlendFromJointPx} = policy.mesh;
    const knee = kneeBlendFromJointPx.map(y => leg.joints.knee.point[1]+y);
    const cuff = cuffBlendFromJointPx.map(y => leg.joints.ankle.point[1]+y);
    const curve = chart.curves?.[part.curve] ?? chart.hipCurve;
    const knots = [...new Set([...curve.map(([y]) => y), ...rootBlendY, ...knee, ...cuff,
      (rootBlendY[0]+rootBlendY[1])/2, (knee[0]+knee[1])/2, (cuff[0]+cuff[1])/2])].sort((a,b) => a-b);
    const {geometry:mesh} = rowMesh(part.bounds,knots.map(y => [y,0]),side);
    part.geometry = mesh;
    part.deformation = {...part.deformation, vertex_weights:mesh.vertices.map(([,y]) => {
      const row = y-.5, bend = ease(row,knee);
      // Keep the registered hip root and return to the registered shin
      // displacement at the cuff. Use thigh/knee influences on the intervening skin.
      const engagement = ease(row,rootBlendY)*(1-ease(row,cuff))*policy.weight;
      const legacy = rowWeight(curve,row);
      return {body:(1-engagement)*(1-legacy), [side]:(1-engagement)*legacy,
        [prefix+'hip']:engagement*(1-bend), [prefix+'knee']:engagement*bend};
    })};
  }
}

export function localFlex(foot, driven, leg, policy) {
  const prefix = (policy.side ?? 'right') + '-flex-';
  const ankle = leg.joints.ankle.point.map((value,i) => value+foot.local[i]+driven.offset[i]);
  const solve = policy.constrained ? constrainedLeg : flexLeg;
  const answer = solve(leg.joints,ankle,policy,-foot.local[1]);
  if (answer.status !== 'ok') return {answer};
  const {hipAngle, shinAngle, hipOffset, pelvisOffset} = answer;
  return {answer, values:{
    [prefix+'pelvis-x']:pelvisOffset[0], [prefix+'pelvis-y']:pelvisOffset[1],
    [prefix+'hip-x']:hipOffset[0]-pelvisOffset[0], [prefix+'hip-y']:hipOffset[1]-pelvisOffset[1],
    [prefix+'hip-rotate']:hipAngle, [prefix+'knee-rotate']:shinAngle-hipAngle,
  }};
}

export function flexMasks(options, policy) {
  const owned = new Set(policy.mesh.layers);
  const side = policy.side ?? "right";
  const owner = side[0].toUpperCase() + "-leg";
  return {...options,extraPad:{...options.extraPad,...Object.fromEntries([...owned].map(id => [id,32]))},
    project(frame, geometry, state) {
      const base = options.project(frame,geometry,state);
      if (Object.values(state.flexes[side].values).every(value => value === 0)) return base;
      const [root] = policy.mesh.rootBlendY;
      const project = (id, layer) => {
        const index = geometry.parts.findIndex(part => part.id === id);
        return projectMaskPart(layer,geometry.parts[index],frame.parts[index]);
      };
      const skin = project(policy.mesh.layers[0],{box:[0,0,0,0]});
      return {key:state.values,
        position:(id,layer) => owned.has(id) ? project(id,layer) : base?.position(id,layer),
        delta:(group,axis,x,y) => group === owner && y > root ?
          (axis === 0 ? x : y)-skin.sourcePoint(x,y)[axis] : base?.delta(group,axis,x,y)};
    }};
}
