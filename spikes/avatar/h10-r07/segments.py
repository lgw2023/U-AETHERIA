from catalog import *
from viewer import BASE
def frameinfo(x):
 t=np.asarray(x['rows']);t[:,0:4]-=t[0,3];ds=np.diff(t[:,3])
 out={}
 for sec in [1,2,3,5,7]:
  use=t[1:,3]<=1000*sec
  d=ds[use]
  out[sec]=dict(n=len(d),quantiles=np.percentile(d,[0,50,95,99,100]).tolist(),long25=int(sum(d>25)),draw95=float(np.percentile((t[1:,3]-t[1:,2])[use],95)))
 out['gaps']=[dict(index=int(j+1),time=t[j+1,3],near=t[max(0,j-1):j+3].tolist()) for j in np.where(ds>25)[0]]
 return out
def segment(stats):
 cpu=[s['cpu'] for s in stats]
 return dict(n=len(cpu),cpuMean=float(np.mean(cpu)),cpuStd=float(np.std(cpu)),cpuP95=float(np.percentile(cpu,95)),rssMedian=float(np.median([s.get('total',s.get('rssKiB')) for s in stats])/1024))
out={}
for root in [BASE,W]:
 stats=load(root/'logs/study-1800.resources.json')
 out[root.name]=dict(all=segment(stats),fiveMinutes=[segment(stats[i:i+30]) for i in range(0,len(stats),30)])
for name in ['study-1800','study-45','study-45-load','chapter-27','embrace-19','exchange-36','study-65']:
 d=load(W/f'logs/{name}.json');x=d['startup']
 out[name]=dict(early=frameinfo(x),browserToDraw=x['first']['wall']-d['browserMs'],scriptToDraw=x['first']['wall']-d['pythonMs'])
cross=[]
for r in load(W/'logs/crossover.json'):
 x=r['early'];stats=r['stats'];rows=r['entries']
 segments={k:segment([e for e in rows if a<=e['sec']-r['play']<b]) for k,a,b in [('first5',0,5),('rest',5,27)]}
 cross.append(dict(label=stats['label'],early=frameinfo(x),browserToDraw=x['first']['wall']-r['launch'],prepareToDraw=x['first']['wall']-r['entry'],segments=segments))
out['cross']=cross
for v in ['R06','R07']:
 z=[r for r in cross if r['label']==v]
 out[v]=dict(browserMedian=np.median([r['browserToDraw'] for r in z]),firstMax=[r['early'][1]['quantiles'][-1] for r in z],fiveMax=[r['early'][5]['quantiles'][-1] for r in z],cpu5=np.mean([r['segments']['first5']['cpuMean'] for r in z]),restCPU=np.mean([r['segments']['rest']['cpuMean'] for r in z]))
 print(v,out[v])
(W/'logs/segments.json').write_text(json.dumps(out,indent=1))
