// Fit the weight transfer into the beginning of the reach and the end of
// the return. Do not change the ballistic or contact part of the path.
import {ticks} from './timing.mjs'
const first=ticks[300],last=ticks[2505],end=ticks.at(-1)
if(end!==1022)throw Error('expected R12 master')
const out=ticks.map(t=>+(t-12*Math.min(1,t/first)-14*Math.max(0,(t-last)/(end-last))).toFixed(6))
if(out.some((x,i)=>i&&out[i-1]>=x))throw Error('clock')
console.log('// Generated from R12 by retime.mjs. Units are 120 Hz ticks.\nexport const ticks=[\n'+out.join(',').replace(/((?:[^,]+,){12})/g,'$1\n')+'\n]')
