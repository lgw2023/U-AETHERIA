import {add, rotate, subtract} from './leg-joints.mjs';

const radians = angle => angle * Math.PI / 180;
const degrees = angle => angle * 180 / Math.PI;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const scale = ([x,y], factor) => [x*factor,y*factor];
const length = vector => Math.hypot(...vector);
const dot = ([x,y], [u,v]) => x*u+y*v;
const turn = (a,b) => degrees(Math.atan2(a[0]*b[1]-a[1]*b[0],dot(a,b)));
const tolerance = 1e-8;

function legGeometry({hip, knee, ankle}) {
  const upperRest = subtract(knee.point,hip.point), lowerRest = subtract(ankle.point,knee.point);
  const neutralFlex = turn(upperRest,lowerRest);
  return {upperRest, lowerRest, upper:length(upperRest), lower:length(lowerRest),
    neutralFlex:Math.abs(neutralFlex), bend:-Math.sign(neutralFlex)};
}

function distance({upper,lower}, flex) {
  return Math.sqrt(upper**2 + lower**2 + 2*upper*lower*Math.cos(radians(flex)));
}

function flexForDistance({upper,lower}, reach) {
  return degrees(Math.acos(clamp((reach**2-upper**2-lower**2)/(2*upper*lower),-1,1)));
}

function hipAllowance(policy) {
  return Math.min(policy.maxHipTravelPx, policy.pelvisShare > 0 ?
    policy.maxPelvisTravelPx / policy.pelvisShare : Infinity);
}

function reachInterval(geometry, D, h, [minFlex,maxFlex]) {
  const nearest = Math.max(0, D-h), farthest = D+h;
  const minLength = distance(geometry,maxFlex), maxLength = distance(geometry,minFlex);
  const gapPx = Math.max(0,minLength-farthest,nearest-maxLength);
  if (gapPx > tolerance) return {status:'unreachable', reason:minLength > farthest ?
    'required-flex-exceeds-limit' : 'target-too-far', gapPx};
  const lo = Math.max(minFlex,flexForDistance(geometry,Math.max(minLength,Math.min(maxLength,farthest))));
  const hi = Math.min(maxFlex,flexForDistance(geometry,Math.max(minLength,Math.min(maxLength,nearest))));
  return {status:'ok', flexInterval:[lo,Math.max(lo,hi)]};
}

export function constrainedLeg(joints, target, policy, lift) {
  const {hip,knee,ankle,pelvis} = joints;
  const geometry = legGeometry(joints);
  const {upper,lower,upperRest,lowerRest,neutralFlex,bend} = geometry;
  const axis = subtract(target,hip.point), D = length(axis);
  const h = hipAllowance(policy);
  const minFlex = Math.max(policy.minimumFlexDegrees,knee.rangeDegrees[0]);
  const maxFlex = Math.min(policy.maxFlexDegrees,knee.rangeDegrees[1]);
  if (![...target,D,h,lift,minFlex,maxFlex,upper,lower,policy.liftPx,policy.peakFlexDegrees,
        policy.hipFollowX,policy.pelvisShare].every(Number.isFinite) || policy.liftPx <= 0 || policy.pelvisShare < 0 ||
      !bend || !upper || !lower || !D || h < 0 || minFlex <= 0 || maxFlex < minFlex ||
      maxFlex >= 180 || lift < -tolerance || lift > policy.liftPx+tolerance) {
    return {status:'invalid-target', reason:'degenerate-leg-or-policy'};
  }
  const reach = reachInterval(geometry,D,h,[minFlex,maxFlex]);
  const displacement = subtract(target,ankle.point);
  const requestedFlex = neutralFlex+(policy.peakFlexDegrees-neutralFlex)*clamp(lift/policy.liftPx,0,1);
  const metrics = {requestedFlex, requestedMinHipTravelPx:Math.abs(distance(geometry,requestedFlex)-D),
    minimumHipTravelPx:Math.max(0,distance(geometry,maxFlex)-D,D-distance(geometry,minFlex)),
    targetDistancePx:D, hipAllowancePx:h};
  if (reach.status !== 'ok') return {...reach,...metrics};

  const flex = clamp(requestedFlex,...reach.flexInterval);
  const lengthHA = distance(geometry,flex);
  // The feasible hip arc on the ankle-centered circle is bounded by the hip disc.
  const arc = degrees(Math.acos(clamp((D*D+lengthHA*lengthHA-h*h)/(2*D*lengthHA),-1,1)));
  const theta = radians(flex);
  const kneeTurn = degrees(Math.atan2(bend*lower*Math.sin(theta),upper+lower*Math.cos(theta)));
  const baseHipAngle = turn(upperRest,rotate(axis,kneeTurn));
  const low = Math.max(-arc,hip.rangeDegrees[0]-baseHipAngle);
  const high = Math.min(arc,hip.rangeDegrees[1]-baseHipAngle);
  if (low > high+tolerance) return {status:'joint-limit',reason:'hip-angle-excludes-reachable-arc',
    flex, flexInterval:reach.flexInterval,...metrics};

  const preferred = subtract(axis,[displacement[0]*policy.hipFollowX,0]);
  const direction = rotate(scale(axis,1/D),clamp(turn(axis,preferred),low,Math.max(low,high)));
  const neutral = displacement.every(value => value === 0) && lift === 0 && flex === neutralFlex;
  const hipPoint = neutral ? hip.point : subtract(target,scale(direction,lengthHA));
  const kneePoint = neutral ? knee.point : add(hipPoint,scale(rotate(direction,kneeTurn),upper));
  const hipOffset = subtract(hipPoint,hip.point);
  const pelvisOffset = scale(hipOffset,policy.pelvisShare);
  return {...reach,...metrics,flex,hip:hipPoint,knee:kneePoint,ankle:target,
    pelvis:add(pelvis.point,pelvisOffset),hipOffset,pelvisOffset,
    hipAngle:turn(upperRest,subtract(kneePoint,hipPoint)),
    shinAngle:turn(lowerRest,subtract(target,kneePoint)),
    lengthError:Math.max(Math.abs(length(subtract(kneePoint,hipPoint))-upper),
      Math.abs(length(subtract(target,kneePoint))-lower))};
}
