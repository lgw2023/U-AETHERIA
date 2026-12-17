"""Renderer-thread evidence for early intervals. This is separate from the untraced comparisons."""
from catalog import *
out={}
for key in ('base','base2','base3','base4','base5','base6','base7','base8','base9','base10','cap1','cap2'):
 events=json.load(gzip.open(W/f'logs/pilot/{key}.json.gz'))
 m=[r for r in events if r['name']=='drawEnd']
 t=np.array([r['ts'] for r in m])
 i=int(np.diff(t).argmax()+1)
 a,b=t[i-1:i+1]
 selected=[r for r in events if a<=r['ts']<b and r['tid']==m[0]['tid']]
 out[key]=dict(n=len(t),peak=(b-a)/1e3,at=(b-t[0])/1e3,afterFirstMs=((t-t[0])/1e3).tolist(),inGap=[dict(name=e['name'],offsetMs=(e['ts']-a)/1e3,wall=e.get('dur',0)/1e3,thread=e.get('tdur',0)/1e3) for e in selected if 'GC' in e['name'] or 'MouseMove' in e['name'] or e.get('dur',0)>200],gcCount=sum('GC' in r['name'] for r in selected))
 print(key,round((b-a)/1e3,2),out[key]['gcCount'])
(W/'logs/diagnosis.json').write_text(json.dumps(out,indent=1))
