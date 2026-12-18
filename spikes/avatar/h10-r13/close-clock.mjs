// Independent of presentation rate. A close request owns no timer or audio.
export const closeTicks=660
export function sequence(tick,waiting){
 return {at:tick,ticks:0,waiting,stage:waiting?'wait':'finish',alert:false,done:false}
}
export function follow(s,tick){
 s.ticks=Math.min(closeTicks,tick-s.at)
 s.stage=s.ticks<36?'finish':s.ticks<432?'fold':s.ticks<570?'hold':'listen'
 s.done=s.ticks===closeTicks
}
