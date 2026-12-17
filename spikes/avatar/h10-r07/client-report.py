from catalog import *
result={}
for k in ['native','ios']:
 log=(W/f'logs/{k}.log').read_text()
 gap=(W/'logs/gap.log').read_text() if k=='native' else log
 def pairs(s,prefix):
  return [[float(x),float(y)] for x,y in re.findall(prefix+r'firstMs ([\d.]+) fullMs ([\d.]+)',s)]
 cold=pairs(log,'cold ')
 skips=pairs(gap,r'resume \d+ refilled \d+ ')
 assert len(cold)==(2 if k=='native' else 3) and len(skips)==10
 assert all(0<x<=y for x,y in cold+skips)
 assert log.count('PASS retained cached 11, cancelled stale decodes')==2
 assert 'PASS 10 long skips' in gap
 summary=load(W/'logs/summary.json')['apple'][k]
 passed=all(min(t['fps'])>=59.5 and max(t['p95'])<=18.5 and max(t['p99'])<=20 and not any(t['misses']) for t in summary.values())
 assert ('PASS cold pixels' in log)
 stages=[[float(x),float(y)] for x,y in re.findall(r'loadMs ([\d.]+) demandToCommitMs ([\d.]+)',log)]
 result[k]=dict(loadAndDemandMs=stages,coldMsFirstAndFull=dict(zip(['bootP02','P03','P02'][-len(cold):],cold)),skipsMsFirstAndFull=skips,skipMedianMs=np.median(skips,axis=0).tolist(),skipMaxMs=np.max(skips,axis=0).tolist(),pacedSubmissionPassed=passed)
 print(k,passed,cold,result[k]['skipMaxMs'])
(W/'logs/clients.json').write_text(json.dumps(result,indent=2))
