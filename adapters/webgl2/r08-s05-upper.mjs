import {bindS05NearArm, driver} from './r07-near-arm.mjs';

const ease = value => {
  const t = Math.min(1, Math.max(0, value));
  return t * t * (3 - 2 * t);
};

export function bindS05Upper(chart, armScale = 1) {
  if (chart.s05UpperRegistration !== 'c4fcecf7263ad90baa5630864ca95c213bc480443227f76701616bf3bed5169d') {
    throw Error('S05 upper material has no verified registration');
  }
  const candidate = chart.profile === 'S05-R10-D48-CANDIDATE' && chart.upper.stride === 48;
  const bound = bindS05NearArm(chart, candidate ? chart.profile : undefined);
  for (const effect of bound.recipe.parameters[driver].effects) effect.gain *= armScale;
  for (const kind of ['cloth', 'seam']) {
    const parts = bound.geometry.parts.filter(part => part.id.startsWith('R08-') && part.id.endsWith('-' + kind));
    if (parts.length !== 4) throw Error('Incomplete S05 upper layers');
    bound.recipe.parameters['s05-upper-' + kind] = {range: [0, 1], effects: parts.map(part => {
      part.neutral_opacity = 0;
      return {target: part.id, channel: 'opacity', gain: 1};
    })};
  }
  return bound;
}

export const amplitude = plan => Math.max(-1, Math.min(1, plan.arms.right / Math.tanh(1)));

export function upperValues(amount) {
  return {
    [driver]: amount,
    's05-upper-cloth': ease(Math.abs(amount) / .055),
    's05-upper-seam': ease(Math.abs(amount) / .23),
  };
}
