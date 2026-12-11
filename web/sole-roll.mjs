import {add, rotate, subtract} from './leg-joints.mjs';

const smooth = value => value * value * (3 - 2 * value);

// Each active material point stays at the position inherited at its tangent event.
// Chains are reversible and depend only on angle, so there is no per-frame state.
export function rollSole(sole, angle) {
  if (!Number.isFinite(angle) || Math.abs(angle) > 10) throw Error('Sole angle outside audited range');
  if (angle === 0) return {point: sole.neutral.referencePoint, anchor: sole.neutral.referencePoint,
    translation: [0, 0]};
  const {point: first, events} = angle * (sole.heelSign ?? -1) > 0 ? sole.heel : sole.toe;
  let point = first, anchor = first;
  for (const event of events) {
    if (Math.abs(angle) < Math.abs(event.angleDegrees)) break;
    anchor = add(anchor, rotate(subtract(event.new, point), event.angleDegrees));
    point = event.new;
  }
  return {point, anchor, translation: subtract(anchor, rotate(point, angle))};
}

// Angle speed reaches zero at each exact tangent so that both one-sided
// velocities of every material point agree, even though the pivot changes.
export function tangentEase(sole, from, to, progress) {
  if (from === to || progress <= 0) return from;
  if (progress >= 1) return to;
  const [low, high] = [Math.min(from, to), Math.max(from, to)];
  const events = [...sole.heel.events, ...sole.toe.events].map(event => event.angleDegrees);
  const angles = [low, ...events.filter(angle => low < angle && angle < high), high];
  if (low < 0 && high > 0) angles.push(0);
  angles.sort((a, b) => a - b);
  if (from > to) angles.reverse();
  const linear = from + (to - from) * progress;
  for (let i = 1; i < angles.length; i++) {
    const [a, b] = [angles[i - 1], angles[i]];
    if (linear >= Math.min(a, b) && linear <= Math.max(a, b)) {
      return a + (b - a) * smooth((linear - a) / (b - a));
    }
  }
  throw Error('Sole angle interpolation outside segment');
}

export function footContact(foot, sole, timing, limits) {
  const {mode, phase, doubleSupport, lead} = timing;
  const [landing, liftoff] = doubleSupport;
  const leading = foot.side === lead;
  const forward = -(sole.heelSign ?? -1);
  const heel = mode === 'steady' && !leading ? -forward * limits.roll : 0;
  const toe = mode === 'steady' && leading ? forward * limits.roll : 0;
  let state = 'FlatSupport', angle = 0;
  if (foot.contact === 'swing') {
    state = 'Swing';
    const p = foot.swingPhase;
    if (!(p > 0 && p < 1)) throw Error('Missing LOCO swing phase');
    // The two interior extrema preserve the direction of R10's swing.
    const neutralBand = limits.swingNeutralBand ?? 0;
    const start = toe ? 0 : neutralBand, end = heel ? 1 : 1-neutralBand;
    const knots = [[0, toe], [start, toe], [.32, forward * limits.swing], [.5, 0],
      [.68, -forward * limits.swing], [end, heel], [1, heel]];
    for (let i = 1; i < knots.length; i++) {
      const [end, to] = knots[i];
      if (p > end) continue;
      const [start, from] = knots[i - 1];
      angle = tangentEase(sole, from, to, (p - start) / (end - start));
      break;
    }
  } else if (heel && phase >= landing && phase < liftoff) {
    state = 'HeelContact';
    angle = tangentEase(sole, heel, 0, (phase - landing) / (liftoff - landing));
  } else if (toe && phase > landing && phase <= liftoff) {
    state = 'ToeContact';
    angle = tangentEase(sole, 0, toe, (phase - landing) / (liftoff - landing));
  }
  return {state, angle, ...rollSole(sole, angle)};
}

export function allowedContact(from, to) {
  const next = {
    HeelContact: ['FlatSupport'],
    FlatSupport: ['ToeContact', 'Swing'],
    ToeContact: ['Swing'],
    Swing: ['HeelContact', 'FlatSupport'],
  };
  return Object.hasOwn(next, from) && (from === to || next[from].includes(to));
}
