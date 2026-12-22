"""M4 qualification. Sample the actual VT service while a decoded picture is held."""
import csv
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import time

MIB = 1024**2


def surfaces(pid):
    result = sp.check_output(['vmmap', '-wide', str(pid)], text=True)
    return [s for s in result.splitlines() if re.match(r'^IOSurface\s+[0-9a-f]+-', s)]


def profile(rows):
    sizes = dict(luma=0, alpha=0, scratch=0, output=0, other=0)
    for row in rows:
        if not re.match(r'^IOSurface[ ]+[0-9a-f]+-', row):
            continue
        lo, hi = row.split()[1].split('-')
        k = next((name for tag, name in [('(&8f0)', 'alpha'), ('(&8v0)', 'luma'),
                  ('(420v)', 'scratch'), ('(v0a8)', 'output')] if tag in row), 'other')
        sizes[k] += int(hi, 16)-int(lo, 16)
    if not all(sizes[k] for k in ['alpha','luma','scratch','output']):
        raise ValueError('incomplete VT map')
    return sizes


def sample(pid, device, target):
    linked = [s for s in surfaces(pid) if '(v0a8)' in s]
    if len(linked) != 1:
        raise ValueError('ambiguous output')
    service = re.search(r'VTDecoderXPCService\[(\d+)\]', linked[0])[1]
    key = linked[0].split('SurfaceID: ')[1].split()[0]
    rows = surfaces(service)
    output = [s for s in rows if '(v0a8)' in s]
    if len(output) != 1 or f'SurfaceID: {key} ' not in output[0]:
        raise ValueError('shared output mismatch')
    s = profile(rows)
    # The three CVMetalTexture views alias the very same VM mapping.
    base = device-target-3*s['output']
    return dict(device=device, target=target, metal=base, **s, total=base+sum(s.values()))


def stress(root, command):
    ready = root/'map.ready'
    if ready.exists():
        raise ValueError('stale handshake')
    with (root/'samples.csv').open('w') as f, sp.Popen(
            command+['--hybrid-stress',str(root)], env=dict(os.environ,H7C_MAP='1')) as proc:
        count = 0
        try:
            while proc.poll() is None:
                if not ready.exists():
                    time.sleep(.025)
                    continue
                pid, number, device, target = map(int,ready.read_text().split(','))
                if pid != proc.pid or number != count:
                    raise ValueError('wrong probe')
                row = dict(transition=count+1,**sample(pid, device, target))
                if not count:
                    writer = csv.DictWriter(f, fieldnames=list(row))
                    writer.writeheader()
                writer.writerow(row)
                f.flush()
                if row['total']>19.5*MIB or row['total']+target>24*MIB:
                    raise ValueError('over budget')
                count += 1
                ready.unlink()
        finally:
            if proc.poll() is None:
                proc.terminate()
        if proc.wait() or count != 60:
            raise ValueError('incomplete stress')


def choose(roots):
    for root in roots:
        with (root/'movie.csv').open() as f:
            peak = max(int(r['device'])-int(r['output']) for r in csv.DictReader(f) if int(r['edge']))
        s = profile((root/'V01.decoder').read_text().splitlines())
        total = peak-3*s['output']+sum(s.values())
        print(root.name, total/MIB, file=sys.stderr)
        if total<=19*MIB:
            return root
    raise ValueError('no qualified tier')


if __name__ == '__main__':
    if sys.argv[1]=='--choose':
        print(choose(map(Path,sys.argv[2:])))
    else:
        stress(Path(sys.argv[1]), sys.argv[2:])
