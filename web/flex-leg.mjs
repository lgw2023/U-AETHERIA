import {add, rotate, subtract} from './leg-joints.mjs';

const radians = degrees => degrees * Math.PI / 180;
const degrees = radians => radians * 180 / Math.PI;
const scale = ([x,y], s) => [x*s,y*s];
const length = vector => Math.hypot(...vector);
const cross = ([x,y], [u,v]) => x*v-y*u;
const dot = ([x,y], [u,v]) => x*u+y*v;
const turn = (from,to) => degrees(Math.atan2(cross(from,to),dot(from,to)));

export function flexLeg({hip, knee, ankle, pelvis}, ankleTarget, policy, lift) {
  const upperRest = subtract(knee.point,hip.point), lowerRest = subtract(ankle.point,knee.point);
  const upper = length(upperRest), lower = length(lowerRest);
  const baselineFlex = turn(upperRest,lowerRest);
  const bend = -Math.sign(baselineFlex);
  if (!bend || !upper || !lower || lift < 0 || lift > policy.liftPx + 1e-8) {
    return {status:'invalid-target'};
  }
  const displacement = subtract(ankleTarget,ankle.point);
  const progress = lift / policy.liftPx;
  const flex = Math.abs(baselineFlex) + (policy.peakFlexDegrees - Math.abs(baselineFlex)) * progress;
  const theta = radians(flex);
  const reach = Math.sqrt(upper**2 + lower**2 + 2*upper*lower*Math.cos(theta));
  const nominalHip = add(hip.point,[displacement[0]*policy.hipFollowX,0]);
  const axis = subtract(ankleTarget,nominalHip);
  if (!length(axis)) return {status:'unreachable',flex};
  const direction = scale(axis,1/length(axis));
  const solvedHip = subtract(ankleTarget,scale(direction,reach));
  const kneeDirection = rotate(direction,degrees(Math.atan2(bend*lower*Math.sin(theta),
    upper + lower*Math.cos(theta))));
  const solvedKnee = add(solvedHip,scale(kneeDirection,upper));
  const neutral = displacement.every(value => value === 0) && lift === 0;
  const hipPoint = neutral ? hip.point : solvedHip;
  const kneePoint = neutral ? knee.point : solvedKnee;
  const hipOffset = subtract(hipPoint,hip.point);
  const pelvisOffset = scale(hipOffset,policy.pelvisShare);
  const hipAngle = turn(upperRest,subtract(kneePoint,hipPoint));
  const shinAngle = turn(lowerRest,subtract(ankleTarget,kneePoint));
  const lengthError = Math.max(Math.abs(length(subtract(kneePoint,hipPoint))-upper),
    Math.abs(length(subtract(ankleTarget,kneePoint))-lower));
  const result = {status:'ok', flex, hip:hipPoint, knee:kneePoint, ankle:ankleTarget,
    pelvis:add(pelvis.point,pelvisOffset), hipOffset, pelvisOffset, hipAngle, shinAngle, lengthError};
  if (length(hipOffset) > policy.maxHipTravelPx || length(pelvisOffset) > policy.maxPelvisTravelPx ||
      hipAngle < hip.rangeDegrees[0] || hipAngle > hip.rangeDegrees[1] ||
      flex < knee.rangeDegrees[0] || flex > knee.rangeDegrees[1]) {
    return {...result,status:'joint-limit'};
  }
  return result;
}
