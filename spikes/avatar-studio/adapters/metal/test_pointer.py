"""Run the same local NSEvents against a trusted export and two procedural rigs."""
import ctypes
from itertools import groupby
import os
import select
import subprocess
import uuid
from measure import BINDING
import json
from pathlib import Path
import sys
import tempfile
from shapes import shape
from test_native import run


def check(binary, package):
    rows = run(binary, package, 'probe')
    events = [row for row in rows if row['name'] == 'pointer']
    phases = [phase for phase, _ in groupby(e['phase'] for e in events)]
    assert phases == ['idle', 'follow', 'press', 'drag', 'return',
                      'press', 'touch', 'press', 'touch', 'idle'], phases
    counts = events[-1]['hits'], events[-1]['misses']
    assert counts == (3, 1), counts
    native=json.loads(package.read_bytes()[81:])['rig']['native']
    if native.get('calibration'):
        # No gaze binding. Require the actual signed head and breathing tracks.
        cal=native['calibration']
        def extent(control,sign):
            return next(a['cap']*cal['margin'] for a in cal['axes']
                        if a['control']==control and a['sign']==sign)
        left,right=extent('head',-1),extent('head',1)
        assert all(e['g']==0 and -left<=e['h']<=right for e in events)
        assert any(e['phase']=='follow' and e['h']<-.04*left for e in events)
        assert any(e['phase']=='drag' and e['h']>.25*right for e in events)
        assert any(e['phase']=='touch' and e['b']>.7*extent('breath',1) for e in events)
    else:
        right=1
        assert any(e['phase']=='follow' and e['g']<-.1 for e in events)
        assert any(e['phase']=='drag' and e['g']>.5 for e in events)
    assert any(e['hits']==3 and e['phase']=='touch' and e['h']>.25*right for e in events)
    assert rows[-1]['safe'] == rows[-1]['completed'] == len(events)
    print(package.name, len(events), 'safe gestures, last pose idle')


def desktop(binary, package):
    # No screenshots or system input. Inspect only the child's window flags.
    token = uuid.uuid4().hex
    for key in ('', 'bad', token):
        with subprocess.Popen([binary, package, json.dumps(BINDING)],
                              env=dict(HOME=os.environ['HOME'], AETHERIA_DEV_METAL_DESKTOP=key),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
            try:
                assert select.select([child.stdout], [], [], 12)[0]
                reply = json.loads(child.stdout.readline())
                assert reply['ready'] and reply['desktop'] == (key == token), reply
                if key == token:
                    post = ctypes.CDLL(None).notify_post
                    assert post(f'org.uaetheria.dev.{uuid.uuid4().hex}.close'.encode()) == 0
                    child.stdin.write('null\n')
                    child.stdin.flush()
                    assert select.select([child.stdout], [], [], 3)[0]
                    assert json.loads(child.stdout.readline())['desktop']
                    assert post(f'org.uaetheria.dev.{token}.close'.encode()) == 0
                else:
                    child.stdin.close()
                assert child.wait(5) == 0
            finally:
                if child.poll() is None:
                    child.kill()
    print('window isolation, transparency and paired close passed')


if __name__ == '__main__':
    binary, package = [Path(x).resolve(strict=True) for x in sys.argv[1:]]
    desktop(binary, package)
    check(binary, package)
    with tempfile.TemporaryDirectory(dir=package.parent) as tmp:
        for w,h in ((448,160),(152,368)):
            fixture = Path(tmp)/f'{w}x{h}.avatar'
            fixture.write_bytes(shape(w,h))
            check(binary,fixture)
