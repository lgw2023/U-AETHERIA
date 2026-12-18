"""Short tests against a trusted local pose package and the actual isolated host."""
from pathlib import Path
import hashlib
import tempfile
import json
import subprocess
import sys
import time
from measure import BINDING


def run(binary, package, mode, expected=0):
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


def check(binary, package):
    with tempfile.TemporaryDirectory(dir=package.parent) as tmp:
        bad = Path(tmp)/'negative.avatar'
        original = package.read_bytes()
        bad.write_bytes(original+b' ')
        assert run(binary, bad, 'idle', 8)[-1]['name']=='load'
        magic, _, body = original.split(b'\n', 2)
        def encode(obj):
            raw = json.dumps(obj, separators=(',',':')).encode()
            bad.write_bytes(b'\n'.join((magic, hashlib.sha256(raw).hexdigest().encode(), raw)))
        for field,value in [('adapter','unregistered'),('revision','z'*64)]:
            encode({**json.loads(body),field:value})
            assert run(binary, bad, 'idle', 8)[-1]['name']=='load'
        rig=json.loads(body)['rig']
        native=rig['native']
        for field,value in [('coverCount',33),('shared',not native['shared']),
                            ('shift',3) if not native['eyes'] else ('rect',[])]:
            obj=json.loads(body)
            obj['rig']['native'][field]=value
            encode(obj)
            assert run(binary, bad, 'idle',8)[-1]['name']=='load'
        if native['shared']:
            rows=run(binary, package, 'idle')
            info=next(r for r in rows if r['name']=='textures')
            # Regression fixture for the second complete rig.
            assert info['pairs']==1188 and info['vertices']==2133 and not info['eyes'] and rows[-1]['safe']>0
            for fault in ['weights','controls','displacement','axis','report','reference']:
                if native['neutralOnly'] and fault not in ['weights','controls']:
                    continue
                obj=json.loads(body)
                current=obj['rig']['native']
                deform=next(p['deformation'] for p in obj['rig']['model']['geometry']['parts'] if p.get('deformation'))
                if fault=='weights':
                    deform['vertex_weights'][0]={'unknown':1}
                if fault=='controls':
                    deform['controls']={'free':[]}
                if fault=='displacement':
                    for p in obj['rig']['model']['geometry']['parts']:
                        if p.get('deformation'):
                            p['deformation']['max_offset_px']=1e-9
                if fault=='axis':
                    current['calibration']['axes'][0]['cap']=1.01
                if fault=='report':
                    del current['calibration']
                if fault=='reference':
                    current['reference'][-1]['vertices'][0][0]+=1
                encode(obj)
                assert run(binary,bad,'idle',8)[-1]['name']=='load'
            # A valid first mask cannot hide an empty second mask.
            obj=json.loads(body)
            current=obj['rig']['native']
            covers=current['profile']['covers']
            covers.append(dict(covers[0],at=[6,6],radius=2))
            current['coverCount']=len(covers)
            encode(obj)
            rejected=run(binary,bad,'idle',8)
            assert rejected[-2]['bits']==8 and rejected[-1]['safe']==0
            print('shared topology, fixed weights and calibration rejection passed')
            if native['neutralOnly']:
                return
        if native['eyes']:
            # Simulate missing foreground and backing draws with the original neutral atlas.
            obj = json.loads(body)
            for layer in obj['rig']['native']['layers']:
                if layer['moving']:
                    layer['opacity']=0
                layer['under']=False
            encode(obj)
            rejected=run(binary, bad, 'idle', 8)
            assert rejected[-2]['bits']==2 and rejected[-1]['safe']==0
    print('digest, adapter, version and region rejection passed')
    fault=run(binary, package, 'fault',8)
    assert fault[-2]['name']=='fallback' and fault[-2]['bits']==1
    assert fault[-1]['safe']==fault[-1]['callbacks']==fault[-1]['completed']==4
    assert fault[-1]['issued']==5
    stale=run(binary, package, 'stale')
    assert stale[-1]['retired']==1 and stale[-1]['safe']==stale[-1]['issued']-1
    rows=run(binary, package, 'signal')
    assert [r['accepted'] for r in rows if r['name']=='signal']==[False]*5+[True,False]
    poses=[r for r in rows if r['name']=='pose']
    assert any(p['active'] for p in poses) and not poses[-1]['active']
    if native['shared']:
        assert all(p['g']==0 for p in poses)
        assert any(p['active'] and p['b'] and p['h'] for p in poses)
    print('cover fallback, deadline, signal closure, expiry passed')

if __name__ == '__main__':
    check(*(Path(x).resolve() for x in sys.argv[1:]))
