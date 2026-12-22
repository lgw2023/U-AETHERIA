"""H8A event audit. Keep display callbacks, GPU deadlines and physical display separate."""
import argparse
import csv
import json
from pathlib import Path

import importlib.util
spec = importlib.util.spec_from_file_location("turn_gate", Path(__file__).resolve().parents[1] / "h6d/gate.py")
turn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(turn)
h7, records = turn.h7, turn.records

MIB = 1 << 20
STEADY, PEAK = 1753*MIB//100, 1778*MIB//100


def generations(commits, bodies, sizes, peak, swap):
    if not bodies or not bodies.keys() <= commits.keys() or bodies.keys() != sizes.keys():
        raise ValueError("missing or orphan body")
    generation = 0
    for i in sorted(commits):
        if i in bodies:
            generation += 1
            g, size, drains = bodies[i]
            w, h, full = sizes[i]
            if not (g == generation and drains == g-1 and full == g % 2
                    and (w,h) in [(300,520),(600,1040)]
                    and 0 < size <= STEADY and size+full*MIB/4 <= peak <= PEAK):
                raise ValueError("invalid drain, drawable or memory")
        if generation == 0 or commits[i] != generation:
            raise ValueError("wrong generation")
    if generation != (61 if swap else 1):
        raise ValueError("incomplete transitions")
    return generation-1


def evaluate(folder, mode):
    trace = folder / "events.csv"
    by = {}
    with trace.open('w',newline='') as f:
        out = csv.writer(f)
        for row in records(folder/'h8a-events.bin'):
            out.writerow(row)
            kind, key, *args = row
            if kind in ('commit','size','body','motion','head','release','stop','cpu','cadence','turnLoads'):
                by.setdefault(kind,{})[key] = args
    with trace.open() as f:
        result = h7.h6.analyze(f)
    start, end, _ = by['motion'][0]
    drained, peak, loading = by['release'][0]
    swap, quiet, long = mode == 'swap', mode == 'quiet', mode in ('normal','blocked')
    n = generations({i:v[2] for i,v in by['commit'].items()},by['body'],by['size'],peak,swap)
    status = (folder/'status').read_text().splitlines()
    status_ok = status[1].split()[1] == '0' and status[2:] == ['gone'] + (
        ['prefill 65536 read 65536 unchanged True'] if mode == 'blocked' else [])
    rss = [int(r.split()[1]) for r in (folder/'rss').read_text().splitlines() if len(r.split())==4]
    cpu = h7.cpu_load(by['cpu'],{i:v[1] for i,v in by.get('cadence',{}).items()},start)
    rate = cpu['12' if quiet else '60']
    cpu_ok = (rate['singleCorePercent'] <= (2.5 if quiet else 4.5) and
              abs(rate['hz']-(12 if quiet else 60)) < (0.2 if quiet else 1))
    required = 1800 if long else 240 if quiet else 60
    angles = [v[0] for v in by['head'].values()]
    observed = (end-start >= required and min(by['stop'].values())[0] >= end
                and rate['seconds'] >= required-3 and result['continuousRequests'] >=
                required*(11.8 if quiet else 59) and result['counts'].get('hold',0)>0
                and (quiet or min(angles)<-10 and max(angles)>10))
    timing = (result['valid'] and not result['callbackStalls'] and not result['longCommits']
              and not result['unaccounted'] and not result['missingMotionRequests']
              and result['attempts']==len(by['commit']) and result['attemptDeadlineRate']>=.999
              and result['continuousCommitMs']['over100']==0 and
              (quiet or result['engineeringPassed'] and result['continuousCommitMs']['p99']<=18))
    clean = status_ok and drained==1 and list(by['turnLoads'])==[1] and 0<loading<=peak
    result.update(startedUTC=status[0].split()[0],endedUTC=status[1].split()[0],
                  motionSeconds=end-start,mode=mode,swaps=n,peakBytes=peak,bootstrapBytes=loading,
                  steadyBytes=max(v[1] for v in by['body'].values()),cpu=cpu,peakRSSKiB=max(rss),
                  finalRSSKiB=rss[-1],clean=clean,cpuOK=cpu_ok,timingOK=timing,observed=observed,
                  engineeringOK=bool(observed and timing and clean and cpu_ok))
    return result


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("mode",choices=["swap","quiet","normal","blocked"])
    args = p.parse_args()
    result = evaluate(args.folder,args.mode)
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result['engineeringOK'] else 1)
