"""Freeze the same output in the M4 decoder service that Metal sampled."""
from pathlib import Path
import csv
import os
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'h7c'/'hybrid'))
from measure import sample, MIB


def collect(root,command,stress):
    ready = root/'map.ready'
    if ready.exists():
        raise ValueError('stale probe')
    name = 'stress' if stress else 'movie'
    output = 'samples.csv' if stress else 'trial.csv'
    flag = '--hybrid-stress' if stress else '--hybrid-proof'
    with subprocess.Popen(command+[flag,str(root)],env=dict(os.environ,H7C_MAP='1'),
                          stdout=subprocess.DEVNULL) as proc:
        rows = []
        try:
            while proc.poll() is None:
                if not ready.exists():
                    time.sleep(.025)
                    continue
                pid,n,device,target = map(int,ready.read_text().split(','))
                if pid!=proc.pid or n!=len(rows):
                    raise ValueError('unexpected probe')
                rows.append(dict(transition=n+1,**sample(pid,device,target)))
                ready.unlink()
        finally:
            if proc.poll() is None:
                proc.terminate()
        if proc.wait() or len(rows)!=(60 if stress else 19):
            raise ValueError('incomplete rehearsal')
    with (root/(name+'.csv')).open() as log:
        frames = list(csv.DictReader(log))
    for r in rows:
        run = [x for x in frames if int(x['drains'])==r['transition']-1 and int(x['edge'])]
        r['edge'] = int(run[0]['edge'])
        r['peak'] = r['total']+max(int(x['device']) for x in run)-r['device']
        if r['peak']>19.5*MIB or r['peak']+r['target']>24*MIB:
            raise ValueError('decoder peak')
    with (root/output).open('w') as f:
        writer = csv.DictWriter(f,fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


if __name__=='__main__':
    collect(Path(sys.argv[2]),sys.argv[3:],sys.argv[1]=='stress')
