from catalog import *
out={}
for root in [q('10-READ-R10'),W]:
 films={}
 for track in ['reading','chapter']:
  d=load(root/f'logs/{track}.json')
  trace=d['marks']
  rows=np.array([r[2:19] for r in d['rows']])
  changes=[]
  for i,(m,vec) in enumerate(zip(trace,rows)):
   if not i or trace[i-1]['fix']!=m['fix'] or trace[i-1]['mode']!=m['mode']:
    delta=rows[min(len(rows)-1,i+6)]-rows[max(i-1,0)]
    changes.append(dict(frame=i,s=i/60,mode=m['mode'],fix=m['fix'],action=m['action'],u=m['u'],down=vec[4],gx=vec[3],lid=vec[1],sweep=delta[3],yaw=delta[0]))
  byAction={}
  for k in ['fix','newline','reread']:
   dx=[abs(z['sweep']) for z in changes if z['mode']=='read' and z['action']==k and z['lid']<.36 and z['frame']+6<len(rows)]
   byAction[k]={'count':len(dx),'medianAbsDelta':float(np.median(dx)) if dx else None}
  films[track]=dict(changes=changes,eyeAt100ms=byAction)
  print(root.name,track,byAction)
 out[root.name]=films
(W/'logs/timeline.json').write_text(json.dumps(out,indent=1))
