// Native image coordinates use x right and y down, with integer pixel centers.
export const add = ([x, y], [u, v]) => [x + u, y + v];
export const subtract = ([x, y], [u, v]) => [x - u, y - v];
const scale = ([x, y], amount) => [x * amount, y * amount];
const norm = vector => Math.hypot(...vector);
const radians = degrees => degrees * Math.PI / 180;
const degrees = radians => radians * 180 / Math.PI;
const direction = ([x, y]) => Math.atan2(y, x);
const clamp = (value, low, high) => Math.max(low, Math.min(high, value));

export function rotate([x, y], angle) {
  const c = Math.cos(radians(angle)), s = Math.sin(radians(angle));
  return [x * c - y * s, x * s + y * c];
}

export const localToStage = (point, rootOffset) => add(point, rootOffset);
export const stageToLocal = (point, rootOffset) => subtract(point, rootOffset);

export function contactTransform({state, angle, point, anchor, rootOffset = [0, 0]}) {
  if (!['HeelContact', 'FlatSupport', 'ToeContact', 'Swing'].includes(state) ||
      (state === 'FlatSupport' && angle !== 0)) {
    throw Error('Invalid foot contact and angle');
  }
  const contact = stageToLocal(anchor, rootOffset);
  return material => add(contact, rotate(subtract(material, point), angle));
}

export function groundClearance(contour, place, groundY) {
  return groundY - Math.max(...contour.map(point => place(point)[1]));
}

export function solveTwoBone({hip, ankle, lengths: [upper, lower], bend, flexRange}) {
  const delta = subtract(ankle, hip);
  const distance = norm(delta);
  if (!(upper > 0 && lower > 0 && Math.abs(bend) === 1 && distance > 0)) {
    throw Error('Invalid two-bone geometry');
  }
  if (distance > upper + lower + 1e-9 || distance < Math.abs(upper - lower) - 1e-9) {
    return {status: 'unreachable', distance, reach: [Math.abs(upper - lower), upper + lower]};
  }
  const axis = scale(delta, 1 / distance);
  const along = (upper ** 2 - lower ** 2 + distance ** 2) / (2 * distance);
  const height = Math.sqrt(Math.max(0, upper ** 2 - along ** 2));
  const knee = add(add(hip, scale(axis, along)), scale([-axis[1], axis[0]], bend * height));
  const flex = degrees(Math.acos(clamp((distance ** 2 - upper ** 2 - lower ** 2) / (2 * upper * lower), -1, 1)));
  const status = flex >= flexRange[0] && flex <= flexRange[1] ? 'ok' : 'joint-limit';
  return {status, hip, knee, ankle, flex, lengthError: Math.max(
    Math.abs(norm(subtract(knee, hip)) - upper), Math.abs(norm(subtract(ankle, knee)) - lower))};
}

export function solveLegFrame(leg, foot, amount) {
  const {hip, knee, ankle, pelvis} = leg.joints;
  const lengths = leg.experimental.lengthsPx;
  const ankleTarget = add(ankle.point, foot.local);
  const [dx, dy] = foot.local;
  // Local pelvis movement uses LOCO targets. The planted and swing shoe
  // positions remain planner-owned. Test the resulting reach explicitly.
  const pelvisOffset = [dx * leg.experimental.pelvisFollowX * amount,
    dy * leg.experimental.pelvisFollowY * amount];
  const hipOffset = [...pelvisOffset];
  const trialHip = add(hip.point, hipOffset);
  const reach = norm(subtract(ankleTarget, trialHip));
  if (reach > lengths[0] + lengths[1]) {
    const separationX = ankleTarget[0] - trialHip[0];
    const limit = Math.sqrt(Math.max(0, (lengths[0] + lengths[1]) ** 2 - separationX ** 2));
    hipOffset[1] += Math.max(0, ankleTarget[1] - trialHip[1] - limit + 1e-7);
  }
  const answer = solveTwoBone({hip: add(hip.point, hipOffset), ankle: ankleTarget,
    lengths, bend: leg.experimental.bend, flexRange: knee.rangeDegrees});
  if (answer.status !== 'ok') return answer;
  const hipAngle = degrees(direction(subtract(answer.knee, answer.hip)) -
    direction(subtract(knee.point, hip.point)));
  const shinAngle = degrees(direction(subtract(answer.ankle, answer.knee)) -
    direction(subtract(ankle.point, knee.point)));
  const within = (value, [min, max]) => value >= min && value <= max;
  const withinLimits = within(hipAngle, hip.rangeDegrees) &&
    norm(hipOffset) <= leg.experimental.maxHipTravelPx &&
    norm(pelvisOffset) <= leg.experimental.maxPelvisTravelPx;
  return {...answer, status: withinLimits ? 'ok' : 'joint-limit', pelvis: add(pelvis.point, pelvisOffset),
    pelvisOffset, hipOffset, hipAngle, shinAngle};
}
