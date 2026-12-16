// Independent of character, rig dimensions and rendering. Seconds in, normalized controls out.
export const duration = 8;
export const controls = ['head', 'breath', 'gaze', 'blink'];

function smooth(t) {
  const x = Math.min(1, Math.max(0, t));
  return x * x * (3 - 2*x);
}

export function idle(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) throw RangeError('Invalid motion time');
  const t = seconds % duration;
  const phase = 2*Math.PI*t/duration;
  const pulse = (start, rise, hold, fall) =>
    smooth((t-start)/rise) - smooth((t-start-rise-hold)/fall);
  return {
    head: .54*pulse(.45, 1.2, .65, 1.1) - .42*pulse(4.3, 1, .6, 1.35),
    breath: .65*Math.sin(2*phase) - .09*Math.sin(4*phase),
    gaze: .55*pulse(.25, .23, 1.8, .36) - .44*pulse(4.1, .21, 1.44, .45),
    blink: pulse(2.78, .09, .04, .15) + pulse(6.69, .1, .03, .16)
  };
}

// Keep the amplitude on the sampled side of neutral. An unsupported side holds
// at neutral and never reverses the requested direction.
export function targets(bindings, controlsIn, {research = false} = {}) {
  if (typeof research !== 'boolean') throw TypeError('Invalid preview mode');
  const result = Object.create(null);
  for (const [kind, value] of Object.entries(controlsIn)) {
    if (!controls.includes(kind) || !Number.isFinite(value) || value < (kind === 'blink' ? 0 : -1) || value > 1)
      throw RangeError('Invalid motion input: ' + kind);
    if (!Object.hasOwn(bindings, kind)) continue;
    const {parameter, direction, limits, checked} = bindings[kind];
    const v = value * direction;
    const [low, high] = research ? limits : checked;
    const output = Math.min(high, Math.max(low, v * (v < 0 ? -limits[0] : limits[1])));
    if (output !== 0) result[parameter] = output;
  }
  return result;
}
