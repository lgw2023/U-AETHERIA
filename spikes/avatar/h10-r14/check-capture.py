"""Check the input log against the page's live 120 Hz state and compositor timestamps."""
from viewer import W,sha
import json,sys
import numpy as np
root=W/'logs'/sys.argv[1]
r=json.loads((root/'trace.json').read_text())
frames=np.array(r['times'])
assert r['lock']==sha(W/'logs/runtime.sha256') and not r['errors'] and not any(r['status']['gl'])
assert len(frames)==len(set(frames))
assert np.all(np.diff(frames)>0)
timeline=frames-frames[0]
assert max(np.diff(timeline))<.07
assert abs(timeline[-1]-(r['received'][-1]-r['received'][0]))<.15
assert abs(timeline[-1]-(r['rows'][-1][1]-r['rows'][0][1]))<.15
assert 599<=r['rect']['width']<=603 and 799<=r['rect']['height']<=803
events=r['events']
assert [e[2] for e in events]==['叫她一声','打开书接读','叫她一声','叫她一声','叫她一声','叫她一声','打开书接读']
assert all(e[3] for e in events)
def at(ms):return ms/1000-frames.min()
rows=r['rows']
assert all(y[2]>=x[2] for x,y in zip(rows,rows[1:]))
assert all(t[4]['closure']['opening'] for t in events[2:4])
assert events[4][4]['leaf']['active'] and events[5][4]['leaf']['reversing']
moments=[]
for i,(stamp,now,action,_,s) in enumerate(events):
 if i in [1,6]:
  assert s['closure']['done']
  continue
 after=[x for x in rows if stamp<x[0]<stamp+1000]
 assert after and any(x[18] and x[20]=='听见呼唤' for x in after)
 redirected=next(x for x in after if x[14]<0 and x[18])
 assert max(x[15] for x in after)>-1
 assert max(x[15] for x in after)-min(x[15] for x in after)>.4
 moments.append(dict(click=at(stamp),look=at(redirected[0]),pitch=[min(x[15] for x in after),max(x[15] for x in after)]))
cycles=[]
for a,b in [(0,1),(4,6)]:
 click,_,_,_,s=events[a]
 m=s['bookmark']
 block=[x for x in rows if click<x[0]<events[b][0]]
 start=next(x for x in block if x[12]!=None)
 end=next(x for x in block if x[12]==5.5)
 assert start[15]>-2 and start[2]-s['tick']>=84
 assert 5.44<=(end[2]-start[2])/120<=5.55
 assert all(0<=y[12]-x[12]<=(y[2]-x[2])/120+1e-6 for x,y in zip(block,block[1:]) if x[12]!=None)
 opened=events[b][4]['tick']
 found=next(x for x in rows if x[2]>opened and x[5]=='seek')
 assert found[6:9]==[m['line'],m['fix'],m['remaining']]
 assert found[2]-opened>=660
 assert all(x[6:9]==found[6:9] for x in rows if x[2]>opened and x[2]<=found[2] and x[5])
 cycles.append(dict(start=at(start[0]),held=at(end[0]),open=at(events[b][0]),seek=at(found[0]),line=m['line']+1,fix=m['fix'],remaining=m['remaining']))
assert rows[-1][10]==1 and rows[-1][5]=='read' and rows[-1][6]>=9
result=dict(moments=moments,cycles=cycles,frames=len(frames),duration=timeline[-1],maxGapMs=1000*max(np.diff(timeline)),lastLine=rows[-1][6]+1)
print(result)
(root/'assessment.json').write_text(json.dumps(result,indent=2))
