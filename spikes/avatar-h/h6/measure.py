"""Evaluate GPU deadlines and physical presentation independently."""
import argparse
import csv
import json
import math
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
    # Generations also change during resize. Checking only the generation
    # attached to a request would miss both request and commit being stale.
    changes = sorted((v[0], seq, name == "visible")
                     for name in ("hidden", "visible") for seq, v in events[name].items())
    generation = -1
    showing = False
    cursor = 0
    invalid = []
    for i in ids:
        while cursor < len(changes) and changes[cursor][0] <= times[i]:
            _, generation, showing = changes[cursor]
            cursor += 1
        if not showing or generation != commits[i][1] or requests[i][2] != generation:
            invalid.append(i)
    # A hold requires explicit evidence. Never discard gaps merely because
    # request IDs are missing or because the interval exceeds one refresh.
    held = events["hold"]
    pairs, holds, recovery = [], [], []
    def hidden_between(i, j):
        # Visible-to-visible invalidations (resize, screen changes) still count.
        return requests[i][2] != requests[j][2] and any(
            requests[i][1] <= t <= requests[j][1] for t in hidden)
    for i, j in zip(ids, ids[1:]):
        if hidden_between(i, j):
            recovery.append(j)
        elif any(k in held for k in range(i+1, j)):
            holds.append(times[j]-times[i])
        else:
            pairs.append((i, j))
    continuous = [i for i in ids if begin <= requests[i][0] < limit]
    continuous_pairs = [(i, j) for i, j in zip(continuous, continuous[1:])
                        if not hidden_between(i, j)]
    def gaps(data, subset):
        return distribution(data[j]-data[i] for i, j in subset if i in data and j in data)
    outcomes = [events[k] for k in ("hold", "commit", "busy", "unavailable")]
    seen = set().union(*outcomes)
    valid = (seen <= requests.keys() and len(seen) == sum(map(len, outcomes))
             and total == len(commits) and commits.keys() == gpu.keys() == present.keys()
             and not events["error"] and not invalid and requests and min(requests) == 1 and len(requests) == max(requests)
             and not (held.keys() & commits.keys()))
    req = sorted(requests)
    refresh = [(i, j) for i, j in zip(req, req[1:]) if not hidden_between(i, j)]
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
    # The deadline is the CADisplayLink target for this request. Completion
    # uses the timestamp *in the handler*, not gpuEndTime or the commit.
    finished = {i: gpu[i][2] for i in ids if i in gpu}
    misses = [i for i in ids if i not in finished or finished[i] > requests[i][0]]
    on_time = len(ids)-len(misses)
    rate = on_time / len(ids) if ids else 0
    callbacks = [t-requests[i][1] for i, t in finished.items()]
    stages = events.get("stages", {})
    if stages and stages.keys() != commits.keys():
        valid = False
    # Only a request explicitly superseded by a later generation is excused.
    # Leave unexplained drops visible even if there is no presentation clock.
    lost = set(unaccounted)
    for i in unaccounted:
        _, at, gen = requests[i]
        until = requests[i+1][1] if i+1 in requests else end
        if any(at <= t <= until and new != gen for t, new, _ in changes):
            lost.remove(i)
    if any(not (start <= requests[i][1] <= times[i] <= end) for i in ids):
        valid = False
    if any(not (requests[i][1] <= gpu[i][0] <= gpu[i][1] <= t) for i, t in finished.items()):
        valid = False
    if any(not (requests[i][1] <= a <= b <= c <= times[i]) for i,(a,b,c) in stages.items()):
        valid = False
    if any(stamp < 0 or callback < requests[i][1] or (stamp and not times[i] <= stamp <= callback)
           for i, (stamp, callback, _) in present.items() if i in times):
        valid = False
    result.update(valid=valid, deadlineRate=rate, deadlineMisses=misses,
                  callbackToCompletionMs=distribution(callbacks),
                  deadlineSlackMs=distribution(requests[i][0]-t for i,t in finished.items()),
                  overFrameBudget=sum(t > 1/60 for t in callbacks),
                  continuousRequests=sum(begin <= t < limit for t, _, _ in requests.values()),
                  motionMissIDs=missing, unexplained=sorted(lost),
                  acquisitionMs=distribution(b-a for a,b,_ in stages.values()),
                  encodeMs=distribution(c-b for _,b,c in stages.values()),
                  callbackToAcquireMs=distribution(a-requests[i][1] for i,(a,_,_) in stages.items()))
    # Compare unrounded timings. Busy/unavailable do not earn an on-time
    # completion, and cannot be silently treated as static holds.
    dropped = set(events["busy"]) | set(events["unavailable"]) | lost
    attempts = len(ids)+len(dropped)
    ratio = on_time/attempts if attempts else 0
    result["attemptDeadlineRate"] = ratio
    # Some display clocks wrap from almost one frame of lead to a target
    # already in the past. Preserve every miss against that absolute target.
    # Independently measure the requested 60 Hz callback-to-completion cost.
    leads = [target-at for target, at, _ in requests.values()]
    result["targetLeadMs"] = distribution(leads)
    result["expiredOnArrival"] = sum(t <= 0 for t in leads)
    result["committedAfterExpiredRequest"] = sum(requests[i][0] <= requests[i][1] for i in ids)
    result["budgetOnTime"] = sum(t <= 1/60 for t in callbacks)
    result["callbackBudgetRate"] = result["budgetOnTime"]/attempts if attempts else 0
    result["continuousCallbackMs"] = gaps(
        {i: r[1] for i, r in requests.items()},
        [(i,j) for i,j in refresh if begin <= requests[i][0] and requests[j][0] < limit])
    result["attempts"] = attempts
    result["onTime"] = on_time
    result["motionReasons"] = {name: [i for i in missing if i in events[name]]
                               for name in ("busy", "unavailable", "hold")}
    result["slowIntervals"] = [
        dict(first=i, last=j, gapMs=1000*(times[j]-times[i]),
             callbackGapMs=1000*(requests[j][1]-requests[i][1]),
             submitLatencyMs=1000*(times[j]-requests[j][1]),
             skipped=list(range(i+1, j)))
        for i, j in pairs if times[j]-times[i] > .025
    ]
    durations = sorted(times[j]-times[i] for i,j in pairs)
    integrity = bool(
        valid and durations and continuous_pairs and not result["longCommits"]
        and not late and not missing
        and max(delays) <= .100 and min(durations) > 0
        and durations[math.ceil(len(durations)*.99)-1] <= .018
        and not lost and any(u < end for _,u in intervals)
        and all(v is not None for v in resumes))
    result["engineeringPassed"] = integrity and ratio >= .999
    result["callbackBudgetPassed"] = integrity and result["callbackBudgetRate"] >= .999
    # A zero sample remains a zero. Never derive presentation from callbacks.
    physical = bool(valid and continuous_pairs and actual.keys() == commits.keys()
                    and not missing and not dropped and not late
                    and all(times[i] <= t <= present[i][1] for i,t in actual.items())
                    and all(0 < actual[j]-actual[i] <= .025 for i,j in pairs+continuous_pairs))
    result["presentation"] = ("verified" if physical else
                              "no-timestamps" if not actual and present else "failed")
    result["physicalPassed"] = physical
    displays = events.get("display", {})
    virtual = (bool(displays) and sorted(displays) == list(range(len(displays)))
               and displays[0][0] <= start
               and all(0 < screen <= 0xffffffff and screen.is_integer() and model == 0x76697274
                       for _, screen, model in displays.values()))
    zero_virtual = (virtual and bool(present) and valid and
                    all(t == 0 for t, _, _ in present.values()))
    result["displayModels"] = sorted({model for _, _, model in displays.values()})
    result["virtualClockUnavailable"] = zero_virtual
    if zero_virtual:
        result["presentation"] = "virt-no-timestamps"
    result["passed"] = result["engineeringPassed"] and (physical or zero_virtual)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace")
    parser.add_argument("--physical", action="store_true", help="also require nonzero physical evidence")
    parser.add_argument("--soak", action="store_true", help="require 1800 seconds and full motion segment")
    args = parser.parse_args()
    with open(args.trace, encoding="ascii") as trace:
        report = analyze(trace)
    complete = (report["elapsed"] >= 1800 and report["continuousRequests"] >= 3599
                and report["counts"].get("hold", 0) > 0)
    report["fullObservation"] = complete
    print(json.dumps(report, indent=2))
    ok = report["passed"] and (not args.physical or report["physicalPassed"])
    raise SystemExit(0 if ok and (complete or not args.soak) else 1)
