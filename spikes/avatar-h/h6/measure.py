"""Read a completed H6 probe. Exit 1 for insufficient presentation evidence."""
import csv
import json
import math
import sys
from collections import defaultdict


def distribution(seconds):
    ms = sorted(v * 1000 for v in seconds)
    if not ms:
        return None
    return dict(n=len(ms), over25=sum(v > 25 for v in ms), over100=sum(v > 100 for v in ms),
                **{f"p{p}": round(ms[math.ceil(len(ms)*p/100)-1], 4)
                   for p in (50, 95, 99, 99.9, 100)})


def analyze(stream):
    events = defaultdict(dict)
    for kind, key, a, b, c in csv.reader(stream):
        key = int(key)
        if key in events[kind]:
            raise ValueError("duplicate event")
        values = tuple(map(float, (a, b, c)))
        if not all(map(math.isfinite, values)):
            raise ValueError("nonfinite sample")
        events[kind][key] = values
    start, utc, scale = events["start"][0]
    (total, (end, compositions, meshes)), = events["stop"].items()
    begin, limit, _ = events["motion"][0]
    requests, commits = events["request"], events["commit"]
    gpu, present = events["gpu"], events["present"]
    actual = {i: t for i, (t, _, _) in present.items() if t > 0}
    ids = sorted(commits)
    times = {i: row[0] for i, row in commits.items()}
    hidden = sorted(t for t, _, _ in events["hidden"].values() if start <= t < end)
    visible = sorted(t for t, _, _ in events["visible"].values() if start <= t < end)
    intervals = [(t, next((v for v in visible if v > t), end)) for t in hidden]
    invalid = [i for i in ids if any(t <= times[i] < u for t, u in intervals)
               or requests[i][2] != commits[i][1]]
    # A hold requires explicit evidence. Never discard gaps merely because
    # request IDs are missing or because the interval exceeds one refresh.
    held = events["hold"]
    pairs, holds, recovery = [], [], []
    for i, j in zip(ids, ids[1:]):
        if commits[i][1] != commits[j][1]:
            recovery.append(j)
        elif any(k in held for k in range(i+1, j)):
            holds.append(times[j]-times[i])
        else:
            pairs.append((i, j))
    continuous = [i for i in ids if begin <= requests[i][0] < limit]
    continuous_pairs = [(i, j) for i, j in zip(continuous, continuous[1:])
                        if commits[i][1] == commits[j][1]]
    def gaps(data, subset):
        return distribution(data[j]-data[i] for i, j in subset if i in data and j in data)
    valid = (total == len(commits) and commits.keys() == gpu.keys() == present.keys()
             and not events["error"] and not invalid and len(requests) == max(requests)
             and not (held.keys() & commits.keys()))
    req = sorted(requests)
    refresh = [(i, j) for i, j in zip(req, req[1:]) if requests[i][2] == requests[j][2]]
    unaccounted = requests.keys() - commits.keys() - held.keys() - events["busy"].keys() - events["unavailable"].keys()
    missing = [i for i in req if begin <= requests[i][0] < limit and i not in commits]
    command_gaps = distribution(times[j]-times[i] for i, j in pairs)
    delays = [times[i]-requests[i][1] for i in ids]
    # Do not let a hold hide a late callback or an unavailable drawable.
    late = [j for i, j in refresh if requests[j][1]-requests[i][1] > .100]
    resumes = [min((t-v for t in times.values() if t >= v), default=None) for v in visible]
    result = dict(startUTCSeconds=utc, elapsed=end-start, scale=scale, valid=valid,
                  counts={name: len(items) for name, items in events.items()},
                  meshes=meshes, compositions=compositions, nonzero=len(actual),
                  hiddenSeconds=sum(u-t for t, u in intervals), invalidCommits=invalid,
                  callbackStalls=late, unaccounted=len(unaccounted), missingMotionRequests=len(missing),
                  recoveryMs=[None if s is None else round(1000*s, 4) for s in resumes],
                  callbackToCommitMs=distribution(delays),
                  resumedCommits=recovery, intentionalHoldsMs=distribution(holds),
                  requestMs=gaps({i: r[0] for i, r in requests.items()}, refresh),
                  dynamicCommitMs=command_gaps, dynamicPresentMs=gaps(actual, pairs),
                  continuousCommits=len(continuous), continuousCommitMs=gaps(times, continuous_pairs),
                  continuousPresentMs=gaps(actual, continuous_pairs),
                  gpuMs=distribution(b-a for a, b, _ in gpu.values()),
                  longCommits=[j for i, j in pairs if times[j]-times[i] > .100])
    result["passed"] = bool(valid and continuous_pairs and actual.keys() == commits.keys()
                            and not result["longCommits"] and not late and max(delays) <= .100
                            and not missing and not unaccounted and not events["unavailable"]
                            and not events["busy"] and any(u < end for _, u in intervals)
                            and all(v is not None for v in resumes)
                            and all(t >= times[i] for i,t in actual.items())
                            and all(0 < actual[j]-actual[i] <= .025 for i, j in pairs + continuous_pairs))
    return result


if __name__ == "__main__":
    with open(sys.argv[1], encoding="ascii") as trace:
        report = analyze(trace)
    print(json.dumps(report, indent=2))
    sys.exit(0 if report["passed"] else 1)
