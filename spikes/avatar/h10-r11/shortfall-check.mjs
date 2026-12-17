import fs from 'node:fs'
import assert from 'node:assert/strict'
import './lab-data.js'
const rows=[]
for(const policy of ['hold','settle'])for(const delay of [.08,.22,.54]){
 const a=Lab.create({policy})
 a.until(s=>s.active)
 const before=a.status().mark
 assert(!a.event('short'))
 a.step(Math.ceil((Lab.times.sweep+delay)*120))
 const token=a.event('call')
 assert(a.event('short'))
 assert(!a.event('interrupt',token))
 assert(!a.event('short'))
 a.step(60)
 a.event('pause')
 const saved=a.view()
 a.step(240)
 assert.deepEqual(saved.mark,a.view().mark)
 assert.equal(saved.tick,a.status().tick)
 a.event('play')
 a.until(s=>s.blocked)
 a.step(360)
 const s=a.status()
 assert.equal(s.count,0)
 for(const k of ['line','index','remaining','fix','u'])assert.equal(before[k],s.mark[k])
 assert(a.event('retry'))
 a.until(s=>s.count===1)
 a.until(s=>!s.active)
 assert.equal(a.status().mark.line,9)
 rows.push({policy,delay,log:a.log})
}
fs.writeFileSync('logs/shortfall.json',JSON.stringify(rows,null,2))
console.log(rows.length)
