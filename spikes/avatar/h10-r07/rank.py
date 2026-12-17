from catalog import *
import datetime
data=load(W/'logs/crossover.json')
results={}
for v in ('R06','R07'):
 runs=[r['stats'] for r in data if r['stats']['label']==v]
 results[v]={k:np.mean([r[k] for r in runs]) for k in ['peakMiB','medianMiB','loadSeconds','over25','meanCPU']}
 results[v]['rendererAtPeakMiB']=np.mean([r['atPeak']['renderer']/1024 for r in runs])
results['peakDecreasePercent']=100*(1-results['R07']['peakMiB']/results['R06']['peakMiB'])
results['failed']=[]
for folder in sorted((W/'logs/pilot').glob('*')):
 for src in sorted(folder.glob('*-*.raw.json')):
  if not (src.name.startswith(('chapter-','exchange-','study-'))):continue
  summary=load(Path(str(src).replace('.raw.json','.json')))
  if summary['passed']:continue
  raw=load(src);rows=np.array(raw['rows']);dt=np.diff(rows[:,0])
  worst=int(dt.argmax())+1
  results['failed'].append(dict(test=str(src.relative_to(W)),fps=summary['fps'],percentiles=summary['percentiles'],start=summary['start'],end=summary['end'],nearby=rows[worst-2:worst+2,:13].tolist(),time=(rows[worst,0]-rows[0,0])/1000,skew=summary['maxSkew']))
print(results['R06'],results['R07'],results['peakDecreasePercent'])
(W/'logs/cross-summary.json').write_text(json.dumps(results,indent=2))
