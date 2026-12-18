"""Export actual transparent WebGL frames. PNG uses unassociated alpha."""
from viewer import *
from catalog import *
import base64,io
key='P02'
closing='--close' in sys.argv
out=W/('review/close-alpha' if closing else 'review/turn-alpha')
out.mkdir(exist_ok=True)
rows=[]
def write(i,uri,master):
 size=(1200,1600) if master else (600,800)
 raw=base64.b64decode(uri.split(',')[1])
 img=Image.open(io.BytesIO(raw))
 must(img.size==size and img.mode=='RGBA','RGBA')
 x=np.asarray(img);a=x[:,:,3]
 must(a[0].max()==a[:,0].max()==a[:,-1].max()==0,'boundary')
 must(a[round(size[1]*.46):round(size[1]*.9),size[0]//2].min()==255,'neck')
 must(np.sum((a>0)&(a<255))>500 and x[a==0].max()==0,'matte')
 file=('master-' if master else '')+str(i)+'.png'
 (out/file).write_bytes(raw)
 rows.append(dict(file=file,tick=i,master=master,hash=sha(out/file),partial=int(np.sum((a>0)&(a<255))),bbox=img.getbbox()))
with sync_playwright() as pw:
 b,p=prepare()(pw,True)
 try:
  p.expose_function('emitPNG',write)
  p.evaluate("""async ([key,closing])=>{
   const a=yaw,b=a.body,sim=b.live.create(93)
   b.live.pause();b.prop=key;sim.event('study');a.setMode('N');a.hair.clear();a.rig.clear()
   if(closing)sim.event("lastPage")
   let tick=0
   sim.advance(0)
   while(closing?tick<3337:!sim.state().leaf.active){
    if(++tick>10800)throw Error('no page')
    sim.advance(tick/120)
   }
   const at=i=>(tick+2*i)/120
   for(let i=-28;i<0;i++){
    const h=b.live.head(sim.sample(at(i)))
    a.rig.advance(h,1000/60);a.hair.advance(h,1000/60,dt=>sim.sample(at(i-1)+dt))
   }
   const clip=document.createElement('canvas')
   clip.width=600;clip.height=800
   const ctx=clip.getContext('2d',{alpha:true})
   for(let i=0;i<600;i++){
    const v=sim.advance(at(i)),h=b.live.head(v)
    a.rig.advance(h,1000/60);a.hair.advance(h,1000/60,dt=>sim.sample(at(i-1)+dt))
    a.gpu.draw(h);b.draw(v,at(i),true,'follow')
    if((closing?[0,60,180,310,390]:[0,55,180,283,446]).includes(i))await emitPNG(i,b.canvas.toDataURL(),true)
    ctx.clearRect(0,0,600,800);ctx.drawImage(b.canvas,0,0,600,800)
    await emitPNG(i,clip.toDataURL(),false)
   }
   if(closing){
    const s=sim.state()
    if(!s.closure.done||s.closure.at!==3457||s.closure.landed||s.kind!=='listen')throw Error('close')
   }else if(sim.state().leaf.count!==1||sim.state().leaf.active)throw Error('landing')
  }""",[key,closing])
  must(not any(status(p)['gl']),'alpha GL')
 finally:b.close()
frames=[r for r in rows if not r['master']]
must(len(set(r['hash'] for r in frames))==(600 if key=='P02' else 180),'frozen')
data=dict(pose="P02-P03" if closing else key,width=600,height=800,rate=60,origin='topLeft',alpha='straight',color='sRGB',frames=frames,masters=[r for r in rows if r['master']])
(out/'clip.json').write_text(json.dumps(data,indent=1))
print('frames',len(frames),'masters',len(rows)-len(frames),'partial',min(r['partial'] for r in frames))
