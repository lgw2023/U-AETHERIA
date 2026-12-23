"""Read H7C traces using the original H6 deadline and H7 CPU measurements."""
import argparse
import csv
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("prior", Path(__file__).resolve().parents[1]/"h8a/gate.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)


def generations(events, swap):
    commits, sizes, bodies = (events[k] for k in ("commit","size","body"))
    peak = events["release"][0][1]
    if events["heap"].keys() != bodies.keys() or not bodies.keys() <= commits.keys() or sizes.keys() != bodies.keys():
        raise ValueError("uncommitted body")
    generation = 0
    for i in sorted(commits):
        if i in bodies:
            generation += 1
            g, size, drains = bodies[i]
            w, h, standing = sizes[i]
            used, cleared, retired = events["heap"][i]
            if not (0 < used <= size and cleared == drains and retired == 1):
                raise ValueError("old body retained")
            if not (g == generation and drains == g-1 and standing == g%2
                    and (w,h) in [(300,520),(600,1040)] and 0 < size <= 19070976
                    and size+262144 <= peak <= 19333120):
                raise ValueError("invalid drain or budget")
        if generation == 0 or commits[i][2] != generation:
            raise ValueError("stale commit")
    if generation != (61 if swap else 2):
        raise ValueError("incomplete swap")
    return generation-1


def evaluate(folder, mode):
    events = {}
    trace = folder/"events.csv"
    with trace.open("w",newline="") as out:
        writer = csv.writer(out)
        for row in prior.records(folder/"h7c-events.bin"):
            writer.writerow(row)
            name,key,*values = row
            if name in ("commit","body","size","release","motion","cpu","head","turnLoads",
                        "stop","reader","cadence","heap"):
                events.setdefault(name,{})[key] = values
    with trace.open() as f:
        report = prior.h7.h6.analyze(f)
    swap, quiet = mode in ("swap","window"), mode == "quiet"
    start, end, _ = events["motion"][0]
    seconds = 60 if swap else 240 if quiet else 1800
    swaps = generations(events,swap)
    cpu = prior.h7.cpu_load(events["cpu"],{i:v[1] for i,v in events.get("cadence",{}).items()},start)
    rate = cpu["12" if quiet else "60"]
    status = (folder/"status").read_text().splitlines()
    rss = [int(x.split()[1]) for x in (folder/"rss").read_text().splitlines() if len(x.split())==4]
    clean = (status[1].split()[1] == "0" and status[2:] == ["gone"] +
             (["prefill 65536 read 65536 unchanged True"] if mode == "blocked" else [])
             and events["release"][0][0] == 1 and list(events["turnLoads"]) == [1])
    cpu_ok = rate["singleCorePercent"] <= (2.5 if quiet else 4.5)
    angles = [v[0] for v in events["head"].values()]
    observed = (end-start >= seconds and min(events["stop"].values())[0] >= end
                and rate["seconds"] >= seconds-3 and abs(rate["hz"]-(12 if quiet else 60)) < (.2 if quiet else 1)
                and report["continuousRequests"] >= seconds*(11.8 if quiet else 59)
                and (quiet or min(angles)<-10 and max(angles)>10)
                and max(v[1] for v in events["reader"].values()) == 1)
    timing = (report["valid"] and not report["callbackStalls"] and not report["longCommits"]
              and not report["unaccounted"] and not report["missingMotionRequests"]
              and report["attempts"] == len(events["commit"]) and report["attemptDeadlineRate"] >= .999
              and report["continuousCommitMs"]["over100"] == 0
              and (quiet or report["engineeringPassed"] and report["continuousCommitMs"]["p99"] <= 18))
    report.update(mode=mode,startedUTC=status[0].split()[0],endedUTC=status[1].split()[0],
                  swaps=swaps,steadyBytes=max(v[1] for v in events["body"].values() if v[0]%2==0),
                  peakBytes=events["release"][0][1],cpu=cpu,peakRSSKiB=max(rss),finalRSSKiB=rss[-1],
                  clean=clean,observed=observed,timingOK=timing,cpuOK=cpu_ok,
                  engineeringOK=bool(observed and timing and clean and cpu_ok))
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder",type=Path)
    p.add_argument("mode",choices=["swap","window","quiet","normal","blocked"])
    args = p.parse_args()
    result = evaluate(args.folder,args.mode)
    print(json.dumps(result,indent=2))
    raise SystemExit(0 if result["engineeringOK"] else 1)
