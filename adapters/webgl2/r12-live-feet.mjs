import {bindRollingFeet, rollingMasks, rollingPose} from '/package/left/r11-foot-rig.mjs';

export async function loadFootPreview() {
  const response = await fetch('/foot-preview.json');
  if (!response.ok) throw Error('无法读取足部滚动候选');
  const {views, limits} = await response.json();
  const drive = packet => {
    const {definition, profile} = views[packet.facing];
    return rollingPose(packet, definition, profile, limits);
  };
  return {
    drive,
    binding(side) {
      const {definition} = views[side];
      return {bind:chart => bindRollingFeet(chart,definition), jointMasks:rollingMasks(definition)};
    },
    contacts(packet, frame, driven) {
      const {definition, profile} = views[packet.facing];
      const {movementAnchor, pixelsPerCharacterHeight:scale} = profile.coordinates;
      return Object.fromEntries(packet.feet.map(foot => {
        const {side} = foot;
        const {angle,state,point,anchor} = driven.feet[side];
        const id = definition.sides[side].bindings.shaft[0];
        const [m,n,x,p,q,y] = frame.parts.find(part => part.id === id).matrix;
        const [u,v] = point.map(value => value+.5);
        const projected = [m*u+n*v+x-.5+packet.rootOffset[0],p*u+q*v+y-.5+packet.rootOffset[1]];
        const sole = profile.sides[side];
        const target = state === 'Swing' ? foot.world : foot.anchor;
        const expected = [anchor[0]-sole.neutral.referencePoint[0]+movementAnchor[0]+target[2]*scale,
          anchor[1]-target[1]*scale];
        return [side,{state,angle,point,lockErrorPx:Math.hypot(projected[0]-expected[0],projected[1]-expected[1])}];
      }));
    },
  };
}
