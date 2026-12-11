// Read-only upper-body planning from anatomical LOCO targets.
const sameSides = ['left', 'right'];
const ease = t => t * t * (3 - 2 * t);

export function planUpperBody(packet, chart) {
  const {forward, stride, lift, near} = chart;
  if (![1, -1].includes(forward) || !sameSides.includes(near) ||
      ![stride, lift].every(value => Number.isFinite(value) && value > 0)) {
    throw new Error('Invalid upper-body motion chart');
  }
  const feet = new Map(packet.feet.map(foot => [foot.side, foot]));
  if (feet.size !== 2 || !sameSides.every(side => {
    const foot = feet.get(side);
    return ['support', 'swing'].includes(foot?.contact) &&
      foot.local.length === 2 && foot.local.every(Number.isFinite);
  })) throw new Error('Invalid upper-body foot state');
  const L = feet.get('left'), R = feet.get('right');
  // Height goes to zero at contact, keeping the support transition continuous.
  const leftLift = L.contact === 'swing' ? Math.max(0, -L.local[1]) : 0;
  const rightLift = R.contact === 'swing' ? Math.max(0, -R.local[1]) : 0;
  const liftAmount = ease(Math.min(1, (leftLift + rightLift) / lift));
  const split = Math.tanh(forward * (L.local[0] - R.local[0]) / (stride / 2));
  const arms = {left: -split, right: split};
  const turn = -arms[near];
  const shoulder = .65 * turn;
  return {
    arms,
    shoulderDegrees: shoulder,
    headDegrees: -.8 * shoulder,
    torsoLift: .12 * liftAmount,
    hem: {
      left: .28 * arms.left + .06 * liftAmount,
      right: .28 * arms.right + .06 * liftAmount,
    },
    ornament: .20 * turn * (1 - .25 * liftAmount),
  };
}
