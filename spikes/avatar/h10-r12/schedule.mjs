// A monotone time map in fractional controller ticks. No change to 60 Hz
// output, 120 Hz control steps or the 1200 x 1600 coordinate system.
import {ticks} from './timing.mjs'
const step=2.79/(ticks.length-1)
export function pathTime(u){
 const x=Math.max(0,Math.min(ticks.length-1,u/step))
 const i=Math.min(ticks.length-2,Math.floor(x))
 return (ticks[i]+(x-i)*(ticks[i+1]-ticks[i]))/120
}
export function pathAt(t){
 const x=t*120
 if(x<=0)return 0
 if(x>=ticks.at(-1))return 2.79
 let lo=0,hi=ticks.length-1
 while(hi-lo>1){
  const mid=(lo+hi)>>1
  if(ticks[mid]<=x)lo=mid
  else hi=mid
 }
 return (lo+(x-ticks[lo])/(ticks[hi]-ticks[lo]))*step
}
