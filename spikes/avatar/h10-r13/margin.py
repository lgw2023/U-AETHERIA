"""Scan both viewport boundaries at the closest approach, including interruption."""
from viewer import *
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 try:
  rows=p.evaluate("""()=>{
   const a=yaw,l=a.body.live,body=a.body,g=body.gl,rows=[]
   l.pause();body.prop='P02';a.setMode('N')
   const stripe=new Uint8Array(4*16*800)
   for(const seed of [93,36,208,411,575,726]){
    const sim=l.create(seed)
    sim.event('study')
    let k=0;sim.advance(0)
    while(!sim.state().leaf.active&&k<10800)sim.advance(++k/120)
    if(k>=10800)throw Error('timeout')
    let margins=[16,16]
    for(let i=0;i<=270;i++){
     const t=(k+2*i)/120,v=sim.advance(t)
     if(seed%2===0&&i===144)sim.event('recall')
     if(i<85||v.leaf<1.46||v.leaf>3.7)continue
     a.gpu.draw(l.head(v));body.draw(v,t,true,'follow')
     for(let side=0;side<2;side++){
      g.readPixels(side?1184:0,0,16,800,g.RGBA,g.UNSIGNED_BYTE,stripe)
      for(let j=3;j<stripe.length;j+=4)if(stripe[j]){
       const x=(j>>2)%16
       margins[side]=Math.min(margins[side],side?15-x:x)
      }
     }
    }
    rows.push({seed,margins})
   }
   if(g.getError())throw Error('GL')
   return rows
  }""")
  print(rows)
  (W/'logs/margin.json').write_text(json.dumps(rows))
  assert all(min(row['margins'])>0 for row in rows)
 finally:b.close()
