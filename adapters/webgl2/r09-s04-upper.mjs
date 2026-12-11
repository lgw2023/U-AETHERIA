// S04 uses its own anatomical left sleeve, cropped from the frozen drawing.
import {bindChart} from './row-rig.mjs';
import {bindNearArm, sleeve} from './r07-near-arm.mjs';

export {sleeve};
export const driver = 's04-near-left-arm';
export const tip = [560, 1126];
export const shoulderY = 916;
const pivots = {shoulder: [534, shoulderY], elbow: [544, 1004], wrist: [560, 1062]};

export function bindS04NearArm(chart) {
  const bound = bindChart(chart);
  const arm = bound.geometry.parts.find(part => part.id === sleeve);
  if (chart.profile !== 'S04-R06-PRACTICAL-D36' || chart.facing !== 'left' || chart.upper?.near !== 'left' ||
      chart.size.join() !== '1086,1448' || arm?.bounds.join() !== '486,905,616,1132' ||
      arm.original_rgba8_sha256 !== '3115c968d3628c1f19fd6f506299987b0e43f0a5c15a719a687ae25d92f2bc16') {
    throw Error('S04 near arm requires its frozen left-view registration');
  }
  return bindNearArm(bound, arm, {
    driver, tip, pivots, gains: {shoulder: -1.90, elbow: -.58, wrist: .25},
    rows: [905, 916, 924, 932, 940, 948, 956, 980, 992, 1004, 1016, 1028,
      1043, 1053, 1062, 1071, 1080, tip[1], 1132],
    transitions: [[916, 956], [980, 1028], [1043, 1080]],
  });
}

const reveal = (amount, width) => {
  const t = Math.min(1, Math.abs(amount) / width);
  return t * t * (3 - 2 * t);
};
export const amplitude = plan => Math.max(-1, Math.min(1, -plan.arms.left / Math.tanh(1)));

export function upperValues(amount) {
  return {[driver]: amount, 's04-upper-cloth': reveal(amount, .055), 's04-upper-seam': reveal(amount, .26)};
}

export function bindS04Upper(chart) {
  const bound = bindS04NearArm(chart);
  const registration = chart.s04UpperRegistration;
  if (!registration || !/^[0-9a-f]{64}$/.test(registration.sourceSha256)) {
    throw Error('S04 has no registered hidden material');
  }
  const band = bound.geometry.parts.find(part => part.role === 'anatomical-right-leg-band');
  if (band?.side !== 'right' || band.mode !== 'row') throw Error('S04 far right leg band is not bound');
  for (const kind of ['cloth', 'seam']) {
    const parts = bound.geometry.parts.filter(part => part.id.startsWith('R09-') && part.id.endsWith('-' + kind));
    if (!parts.length) throw Error('Incomplete S04 upper layers');
    bound.recipe.parameters['s04-upper-' + kind] = {range: [0, 1], effects: parts.map(part => {
      part.neutral_opacity = 0;
      return {target: part.id, channel: 'opacity', gain: 1};
    })};
  }
  return bound;
}
