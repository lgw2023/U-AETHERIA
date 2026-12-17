from catalog import *
out={}
for k in ['boot-pair','stable','cold-pair','native','ios']:
 text=(W/f'logs/{k}.log').read_text()
 order=re.findall(r'^(?:(open-alpha|alpha) )?R(0[67])(?: |$)',text,re.M)
 if k in ('native','ios'):order=[(x,'07') for x in (['alpha','open-alpha'] if k=='native' else ['open-alpha','alpha','open-alpha'])]
 else:assert [v for f,v in order]==['06','07','07','06','07','06','06','07']*(1 if k=='boot-pair' else 2)
 samples=re.findall(r'^cold firstMs ([\d.]+) fullMs ([\d.]+)\nloadMs ([\d.]+) demandToCommitMs ([\d.]+)',text,re.M)
 clocks=[json.loads(x) for x in re.findall(r'^clock (.*)',text,re.M)]
 assert text.count('PASS cold pixels inline true')==len(order)==len(samples)==len(clocks)
 if k=='boot-pair':assert text.count('== Devices ==')==8
 runs=[dict(**clock,version='R'+v,pose='P03' if f=='alpha' else 'P02',firstMs=float(t[0]),fullMs=float(t[1]),loadMs=float(t[2]),requestMs=float(t[3])) for (f,v),t,clock in zip(order,samples,clocks)]
 out[k]=dict(raw=runs)
 for pose,v in sorted(set((r['pose'],r['version']) for r in runs)):
  cases=[r for r in runs if r['pose']==pose and r['version']==v]
  out[k][pose+v]={field:np.percentile([r[field] for r in cases],[0,50,95,100]).tolist() for field in ('commandToEntryMs','commandToCorrectCommitMs','layerMs','indexMs','firstMs','fullMs','requestMs')}
  print(k,pose,v,out[k][pose+v]['firstMs'])
(W/'logs/boot-pair.json').write_text(json.dumps(out,indent=2))
