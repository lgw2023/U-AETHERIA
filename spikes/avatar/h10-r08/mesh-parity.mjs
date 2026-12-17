import {mesh} from './body.mjs'
import {turns} from './turns.mjs'
import {clothAt} from './cloth.mjs'
import fs from 'node:fs'
import assert from 'node:assert/strict'
// Import the immutable R07 algorithm against the current pose WeakMaps.
const source=fs.readFileSync('../QIGUANG-H10-READ-R07/body.mjs','utf8')
const resolved=source.replace(/from '(\.\/[^']+)'/g,(_,s)=>"from '"+new URL(s,import.meta.url).href+"'")
const {mesh:ref}=await import('data:text/javascript;base64,'+Buffer.from(resolved).toString('base64'))
const a=new Float32Array(76*103*2),b=a.slice(),aa=Buffer.from(a.buffer),bb=Buffer.from(b.buffer)
const score={at:()=>Array(17).fill(.38)},result={}
let calls=0
for(const [track,duration] of Object.entries({reading:23,chapter:27,drape:28,together:44,exchange:35,embrace:19,attention:42,study:90})){
 const sim=turns(score,93);sim.event(track)
 for(let i=0;i<=60*duration;i++){
  const t=i/60,v=sim.advance(t)
  for(const version of (i%17===0?['follow','cape','fixed','turn','prior']:['follow'])){
   const c=clothAt(v,version==='cape'?'prior':version)
   const args=[t,v,true,c,version]
   const x=mesh(a,...args),y=ref(b,...args)
   assert.deepEqual(x,y)
   if(!aa.equals(bb)){
    const k=a.findIndex((x,j)=>!Object.is(x,b[j]))
    throw Error([track,i,version,k,a[k],b[k]].join(' '))
   }
   calls++
  }
 }
 result[track]=duration*60+1
}
const report={samples:result,calls,coordinates:calls*a.length,unequal:0}
console.log(report)
fs.writeFileSync('logs/mesh-parity.json',JSON.stringify(report,null,2))
