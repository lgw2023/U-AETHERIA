// Registered layers use a piecewise-linear row chart sampled at pixel centers.
// This adapter builds static UV geometry and hands joint bindings to PoseEvaluator.
export function rowMesh(bounds, curve, leg, limit = 16) {
  const [left, top, right, bottom] = bounds;
  const rows = [top, ...curve.map(([y]) => y + .5).filter(y => top < y && y < bottom), bottom];
  const vertices = rows.flatMap(y => [[left, y], [right, y]]);
  const triangles = rows.slice(1).flatMap((_, i) => {
    const a = i * 2;
    return [[a, a + 1, a + 2], [a + 1, a + 3, a + 2]];
  });
  const vertex_weights = vertices.map(([, y]) => {
    const target = y - .5;
    let weight = curve[0][1];
    for (let i = 1; i < curve.length; i++) {
      const [end, endWeight] = curve[i];
      const [start, startWeight] = curve[i - 1];
      if (target <= end) {
        weight = startWeight + Math.max(0, (target - start) / (end - start)) * (endWeight - startWeight);
        break;
      }
      weight = endWeight;
    }
    return {body: 1 - weight, [leg]: weight};
  });
  return {geometry: {vertices, triangles, grid: [2, rows.length]},
    deformation: {version: 1, max_offset_px: limit + 2, vertex_weights}};
}

export function bindChart(chart) {
  const limit = chart.motionLimit ?? 16;
  const motion_binding = {version: 1, facing: chart.facing};
  const joints = {body: {parent: null, pivot: 'origin'}};
  const parameters = {};
  for (const side of ['left', 'right']) {
    joints[side] = {parent: 'body', pivot: 'origin'};
    motion_binding[side] = {};
    for (const channel of ['x', 'y']) {
      const id = side + '-' + channel;
      motion_binding[side][channel] = id;
      parameters[id] = {range: [-limit, limit], effects: [{target: side, channel, gain: 1}]};
    }
  }
  const parts = chart.parts.map(part => {
    const {mode, side, bounds} = part;
    const curve = mode === 'row' ? chart.curves?.[part.curve] ?? chart.hipCurve : [[0, 0]];
    const chartGeometry = rowMesh(bounds, curve, side, limit);
    const geometry = mode === 'row' ? chartGeometry : {geometry: chartGeometry.geometry};
    return {...part, ...geometry, weights: {[mode === 'rigid' ? side : 'body']: 1},
      pivot_point: [0, 0], neutral_opacity: 1};
  });
  return {recipe: {canvas: {size: chart.size}, motion_binding, joints, parameters,
    anchors: {origin: {point: [0, 0]}}}, geometry: {parts, joint_order: Object.keys(joints)}};
}
