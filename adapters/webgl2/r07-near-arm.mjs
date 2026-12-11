// S05's original right sleeve, cuff and hand are sampled from one texture.
import {bindChart} from './row-rig.mjs';

export const sleeve = 'Fixed-Near-Sleeve-Hand';
export const driver = 's05-near-right-arm';
const pivots = {shoulder: [557, 915], elbow: [544, 992], wrist: [536, 1051]};
export const tip = [534, 1118];
const gains = {shoulder: -1.94, elbow: -.61, wrist: .27};
const ease = (y, start, end) => {
  const t = Math.min(1, Math.max(0, (y - start) / (end - start)));
  return t * t * (3 - 2 * t);
};

export function bindS05NearArm(chart, profile = 'S05-R06-PRACTICAL-D36') {
  const {recipe, geometry} = bindChart(chart);
  const arm = geometry.parts.find(part => part.id === sleeve);
  if (chart.profile !== profile || chart.facing !== 'right' || chart.upper?.near !== 'right' ||
      chart.size.join() !== '1086,1448' || arm?.bounds.join() !== '475,902,603,1123') {
    const expected = profile === 'S05-R06-PRACTICAL-D36' ? 'frozen D36' : profile;
    throw Error('S05 near arm requires the independent ' + expected + ' registration');
  }

  return bindNearArm({recipe, geometry}, arm, {
    driver, pivots, tip, gains,
    rows: [902, 915, 923, 931, 939, 947, 955, 972, 982, 992, 1002, 1012,
      1020, 1039, 1048, 1057, 1066, 1075, tip[1], 1123],
    transitions: [[915, 955], [972, 1020], [1039, 1075]],
  });
}

export function bindNearArm({recipe, geometry}, arm, {driver, pivots, tip, gains, rows, transitions}) {
  const joints = Object.keys(pivots);
  for (const [i, name] of joints.entries()) {
    recipe.anchors[name] = {point: pivots[name]};
    recipe.joints[name] = {parent: i ? joints[i - 1] : 'body', pivot: name};
    geometry.joint_order.push(name);
  }
  recipe.parameters[driver] = {range: [-1, 1], effects: joints.map(target =>
    ({target, channel: 'rotate', gain: gains[target]}))};

  const [left, , right] = arm.bounds;
  // Include actual bend limits and the hand tip as mesh rows. The shoulder
  // attachment stays at rest and the hand receives the complete wrist pose.
  const columns = [left, tip[0], right];
  const vertices = rows.flatMap(y => columns.map(x => [x, y]));
  const triangles = rows.slice(1).flatMap((_, row) =>
    columns.slice(1).flatMap((__, col) => {
      const a = row * columns.length + col;
      const b = a + columns.length;
      return [[a, a + 1, b], [a + 1, b + 1, b]];
    }));
  const vertex_weights = vertices.map(([, y]) => {
    const shoulder = ease(y, ...transitions[0]);
    const elbow = ease(y, ...transitions[1]);
    const wrist = ease(y, ...transitions[2]);
    return {body: 1 - shoulder, shoulder: shoulder - elbow, elbow: elbow - wrist, wrist};
  });
  arm.geometry = {vertices, triangles, grid: [columns.length, rows.length]};
  arm.deformation = {version: 1, max_offset_px: 12, vertex_weights};
  return {recipe, geometry};
}
