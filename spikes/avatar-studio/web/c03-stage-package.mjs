// Legacy player capabilities. Never infer this adapter from a canvas or part name.
export function validateStage({fps,rig,variant,interaction},png){
 if(fps!==30)throw Error('此版本不支持该动作包');
 if(!Array.isArray(interaction.touch)||!interaction.touch.every(v=>['front','left'].includes(v))||
    !Array.isArray(interaction.wave)||!interaction.wave.every(v=>v==='front')||
    !Number.isInteger(interaction.hitAlpha)||interaction.hitAlpha<1||interaction.hitAlpha>255||
    typeof interaction.resumeWalk!=='boolean')throw Error('互动绑定无效');
 for(const [frames,n] of [[rig.bank.in,43],[rig.bank.out,43],[rig.right,5]]){
  if(!Array.isArray(frames)||frames.length!==n)throw Error('动作素材不完整');
  for(const frame of frames)png(frame);
 }
 if(!rig.tracks.left||!rig.tracks.right||!rig.tracks.front||!rig.charts.left||!rig.charts.front)
  throw Error('动作素材不完整');
 for(const layers of [rig.left,variant.views])Object.values(layers).forEach(png);
 for(const group of [rig.link.arms,rig.link.legs])for(const p of Object.values(group.layers))png(p.url);
}

// Source registration for the legacy gait tracks, in their own world units.
export const stageLayout={
 size:[1020,776],home:[510,690],focus:[510,318.16],travel:[285,656,735,724],
 front:[275.75,661,543,724],left:[235,661,543,724],right:[282,680,564,728],reach:135
};
