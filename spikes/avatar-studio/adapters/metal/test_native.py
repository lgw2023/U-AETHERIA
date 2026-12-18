"""Short tests against a trusted local pose package and the actual isolated host."""
from pathlib import Path
import json
import subprocess
import sys
import time
from measure import BINDING

binary, package = [Path(x).resolve() for x in sys.argv[1:]]
def run(mode, expected=0):
    with subprocess.Popen([binary,package,mode,'1',json.dumps(BINDING)],
                          stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as child:
        if mode == 'signal':
            p = dict(**BINDING,sequence=1,command_id='a'*64,expires_at=int(time.time()*1000)+1600,
                     phase='speaking',style=None,invite=None)
            for change in (dict(extra=1),dict(presentation_generation=True),dict(sequence=0),
                           dict(expires_at=1),dict(invite={'event_id':'b'*32}),{},{}):
                print(json.dumps({**p,**change}),file=child.stdin,flush=True)
        try:
            data,_=child.communicate(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            raise
    assert child.returncode==expected
    return [json.loads(line) for line in data.splitlines()]

fault=run('fault',8)
assert fault[-2]['name']=='fallback' and fault[-2]['bits']==1
assert fault[-1]['safe']==fault[-1]['callbacks']==fault[-1]['completed']==4
assert fault[-1]['issued']==5
stale=run('stale')
assert stale[-1]['retired']==1 and stale[-1]['safe']==stale[-1]['issued']-1
rows=run('signal')
assert [r['accepted'] for r in rows if r['name']=='signal']==[False]*5+[True,False]
poses=[r for r in rows if r['name']=='pose']
assert any(p['active'] for p in poses) and not poses[-1]['active']
print('cover fallback, deadline, signal closure, expiry passed')
