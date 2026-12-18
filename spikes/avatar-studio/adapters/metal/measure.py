"""Run four isolated windows. Only the native child owns a rendering context."""
import ctypes as ct
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

BINDING = dict(core_epoch='0'*32, presentation_generation=1)
MODES = ('static', 'idle', 'recovery', 'background')


def analyze(records, mode):
    def one(name, source=records):
        row, = [r for r in source if r['name'] == name]
        return row
    start, end = one('begin'), one('end')
    cold = [r for r in records if r['t'] < start['t']]
    def stages(rows, origin, names):
        return {k:[1000*(one(k,rows)['t']-origin['t']),one(k,rows)['rss']/2**20] for k in names}
    elapsed = end['t'] - start['t']
    samples = [r for r in records if r['name'] in ('begin', 'sample', 'end')]
    assert elapsed >= 180 and len({r['pid'] for r in records}) == 1
    assert all(r['visible'] == (mode != 'background') for r in samples)
    assert one('firstSafe')['safe'] == 1 and one('firstCallback')['callbacks'] == 1
    assert all(a['t'] < b['t'] for a,b in zip(samples, samples[1:]))
    def delta(key):
        return end[key]-start[key]
    def rss(rows):
        mb = [r['rss']/2**20 for r in rows]
        return statistics.median(mb), max(mb)
    safe = delta('safe')
    assert (safe == 0) == (mode in ('static', 'background'))
    if mode == 'recovery':
        assert end['taps'] == end['returns'] == 36
        edges = [r for r in records if r['name'] in ('touch', 'idle')]
        assert [r['name'] for r in edges] == ['touch', 'idle']*36
        assert all(abs(r['t']-start['t']-5*i)<.2 for i,r in enumerate(edges[::2]))
    def stamp(r):
        return dt.datetime.fromtimestamp(r['wall']/1000).astimezone().isoformat(timespec='milliseconds')
    result = dict(pid=start['pid'], start=stamp(start), end=stamp(end), seconds=elapsed,
                  cpu=100*delta('cpu')/elapsed, cpuSeconds=delta('cpu'), rss=rss(samples),
                  after30=rss([s for s in samples if s['t']-start['t']>=30]),
                  gap=max(b['t']-a['t'] for a,b in zip(samples,samples[1:])),
                  hz=safe/elapsed, counts={k:delta(k) for k in
                  ('issued','safe','completed','callbacks','presented','retired','taps','returns')},
                  stages=stages(cold,one('launch'),('load','textures','ready','firstSafe','firstCallback')))
    if safe:
        result['ms'] = {k:delta(k)/safe for k in ('poseMS','encodeMS','auditMS','gpuMS')}
    if mode == 'background':
        warm = [r for r in records if r['t'] > end['t']]
        assert all(delta(k)==0 for k in ('issued','completed','callbacks'))
        result.update(wakeStages=stages(warm,one('wake'),('load','textures','ready','wakeCallback')),
                      before=one('beforeHide')['rss']/2**20,
                      wakeMS=1000*(one('wakeCallback')['t']-one('wake')['t']),
                      wakeSafe=one('exit')['safe']-end['safe'])
        assert result['wakeSafe']>0 and one('wakeCallback')['visible']
    if mode == 'recovery':
        result['restore'] = statistics.median(b['t']-a['t'] for a,b in zip(edges[::2],edges[1::2]))
        result['touchFrames'] = sum(b['safe']-a['safe'] for a,b in zip(edges[::2],edges[1::2]))
    return result


def run(binary, package, output):
    output.mkdir(mode=0o700)
    paths = [binary, binary.with_name('Audit.metal'), package]
    (output/'hashes.json').write_text(json.dumps({p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}))
    info = ct.CDLL('/usr/lib/libproc.dylib').proc_pidinfo
    buf = (ct.c_uint64*12)()
    for mode in MODES:
        log = output/(mode+'.jsonl')
        with log.open('x') as f, (output/(mode+'.err')).open('x') as err:
            with subprocess.Popen([binary,package,mode,'180',json.dumps(BINDING)],
                                  stdout=f,stderr=err,stdin=subprocess.DEVNULL) as child:
                startup = []
                for _ in range(300):
                    if info(child.pid,4,0,ct.byref(buf),ct.sizeof(buf)) == ct.sizeof(buf):
                        startup.append([time.clock_gettime_ns(time.CLOCK_MONOTONIC)/1e9,buf[1]])
                    time.sleep(.005)
                try:
                    rc=child.wait(timeout=205)
                except subprocess.TimeoutExpired:
                    child.kill()
                    raise
        assert rc == 0, (mode,rc)
        try:
            os.kill(child.pid,0)
        except ProcessLookupError:
            pass
        else:
            raise RuntimeError('PID remains')
        rows=[json.loads(line) for line in log.read_text().splitlines()]
        assert rows[-1]['pid']==child.pid and rows[-1]['name']=='exit'
        (output/(mode+'.startup.json')).write_text(json.dumps(startup))
        result=analyze(rows,mode)
        first=result['stages']['firstSafe'][0]/1000+rows[0]['t']
        result.update(exit=rc,remaining=[],startupPeak=max(v for t,v in startup if t<=first)/2**20)
        (output/(mode+'.json')).write_text(json.dumps(result,indent=2))
        print(mode,result,flush=True)


if __name__ == '__main__':
    run(*(Path(p).resolve() for p in sys.argv[1:]))
