// Angles are evaluated at actual elapsed time. A steady-state damped response
// adds a phase lag to the hair and distal joint without tying the pose to FPS.
const tau = Math.PI * 2;
export const period = 8;
function follow(angle, rate, natural, damping) {
  const r = rate / natural, a = 1-r*r, b = 2*damping*r;
  return Math.sin(angle - Math.atan2(b, a)) / Math.hypot(a,b);
}
export function at(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) throw Error('Invalid time');
  const phase = tau * (seconds % period) / period;
  const nod = 2*phase;
  // Two breaths. The locks and the two tail joints have distinct response times.
  return {
    breath: .79*Math.sin(nod) - .12*Math.sin(2*nod),
    tilt: .74*Math.sin(phase) - .16*Math.sin(3*phase),
    rightLock: .64*follow(phase,.125,.47,.63) - .21*Math.sin(nod-.3),
    leftLock: .57*follow(phase,.125,.40,.7) + .22*Math.sin(nod-.5),
    flick: -.52*follow(3*phase,.375,.7,.53) + .19*Math.sin(phase),
    tail: .78*Math.sin(3*phase) + .14*Math.sin(phase),
    fin: .77*follow(3*phase,.375,.61,.74) + .11*Math.sin(6*phase)
  };
}
