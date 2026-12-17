import sys,json,gzip
for f in sys.argv[1:]:
 e=json.load(gzip.open('logs/pilot/'+f+'.json.gz'));m=[r for r in e if r['name']=='drawEnd'];t=[r['ts'] for r in m];i=max(range(1,len(t)),key=lambda i:t[i]-t[i-1]);a,b=t[i-1:i+1]
 names={x['tid']:x['args']['name'] for x in e if x['name']=='thread_name'}
 print(f,i,(b-a)/1e3)
 for r in sorted((r for r in e if a-1500<r.get('ts',0)<b and (r.get('dur',0)>3000 or r['tid']==m[0]['tid'] and r.get('dur',0)>200)),key=lambda x:x['ts']):
  print(names.get(r['tid']),r['ts']-a,r['dur'],r.get('tdur'),r['name'],str(r.get('args'))[:145])
