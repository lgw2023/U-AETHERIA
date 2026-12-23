import {calibrate,field} from './calibrate.mjs';
import assert from 'node:assert/strict';
const {weight,right}=calibrate();
assert(right>=18&&right<=20&&weight>=.60&&weight<=.65);
const at=field();
for(const [x,y,w] of [[586,662,38.02],[587,705,24.38],[588,782,20.49],[495,580,21.23],[674,578,24.47]]){
  const u=x%8/8,v=y%8/8;
  for(let j=0;j<2;j++){
    let d=0;
    for(const [i,k,g] of [[0,0,Math.max(0,1-u-v)],[1,0,Math.min(u,1-v)],
                           [0,1,Math.min(v,1-u)],[1,1,Math.max(0,u+v-1)]])
      d+=g*Math.round(at(x-x%8+i*8,y-y%8+k*8)[j]*128)/128;
    assert(Math.abs(d-(j?w:-w))<.005);
  }
}
console.log('calibrated symmetric vertices',calibrate());
