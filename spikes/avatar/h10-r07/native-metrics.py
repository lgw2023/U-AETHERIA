from catalog import *
result={}
for device in ['ios','native']:
 log=(W/f'logs/{device}.log').read_text()
 runs=[]
 for seq in log.split('sequence ')[1:]:
  folder=seq.split()[0]
  ticks=re.findall(r'ticks ms (\[[^\n]*\])',seq)
  assert len(ticks)==3
  for k,vals in enumerate(ticks):
   samples=np.array(json.loads(vals))
   dt=np.diff(samples)
   assert len(samples)==(600 if folder=='open-alpha' else 180)
   late=samples-np.arange(len(samples))*(1000/60)
   runs.append(dict(folder=folder,run=k+1,p95_p99_peak=np.percentile(dt,[95,99,100]).tolist(),lagMs=float(late.max()),over25=int(sum(dt>25)),under8=int(sum(dt<8)),worstIndex=int(np.argmax(dt)+1),gaps=[dict(frame=int(j+1),nearby=dt[max(0,j-2):j+3].tolist(),lateMs=late[j+1]) for j in np.where(dt>25)[0]]))
 result[device]=runs
 print(device,'max',max(x['p95_p99_peak'][2] for x in runs),'over25',sum(x['over25'] for x in runs))
for k in ['alpha','open-alpha']:
 log=(W/'logs/cold-pair.log').read_text()
 result[k]={}
 for rev in ('06','07'):
  times=[[float(a),float(b)] for a,b in re.findall(r'(?:^|\n)'+k+' R'+rev+r'\ncold firstMs ([\d.]+) fullMs ([\d.]+)',log)]
  assert len(times)==4,(rev,k,times)
  result[k][rev]=dict(raw=times,median=np.median(times,axis=0).tolist())
  print(k,rev,result[k][rev]['median'])
(W/'logs/native-metrics.json').write_text(json.dumps(result,indent=2))
