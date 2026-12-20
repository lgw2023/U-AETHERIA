"""Summarize METAL_PROFILE stderr from one process in milliseconds."""
from collections import defaultdict
import json
from math import ceil
import sys


def percentiles(values):
    ordered = sorted(values)
    return dict(n=len(values), **{
        name: round(1000 * ordered[ceil(q * len(values)) - 1], 4)
        for name, q in (("p50", .5), ("p95", .95), ("p99", .99), ("max", 1))
    })


def summarize(lines):
    frames, callbacks = {}, {}
    pool_peak = None
    for line in lines:
        fields = line.split()
        if fields[:1] == ["DONE"] and len(fields) == 7:
            # The cache can shrink again before commit, especially on C03.
            pool_peak = int(fields[-1])
        elif fields[:1] == ["PRESENT"]:
            callbacks[int(fields[1])] = tuple(map(float, fields[2:]))
        elif fields[:1] == ["PUBLISH"]:
            frames[int(fields[1])] = tuple(map(float, fields[2:]))
    if not frames:
        raise ValueError("no profiled publications")
    samples = defaultdict(list)
    previous = last_presented = None
    misses = evictions = atlases = peak = 0
    for seq, row in frames.items():
        (start, posed, encoded, gpu, completed, resumed, acquire, acquired, submit, committed,
         decode, upload, missing, evicted, atlas, resident, face, arm, fin) = row
        peak = max(peak, resident)
        misses += missing
        evictions += evicted
        atlases += atlas
        samples["decode"].append(decode)
        samples["upload"].append(upload)
        samples["composeCPU"].append(max(0, encoded - posed - decode - upload))
        samples["composeGPU"].append(gpu)
        samples["auditRoundTrip"].append(completed - encoded)
        samples["mainQueue"].append(resumed - completed)
        samples["nextDrawable"].append(acquired - acquire)
        samples["submit"].append(committed - submit)
        samples["candidate"].append(committed - start)
        if missing:
            samples["decodeOnMiss"].append(decode)
            samples["uploadOnMiss"].append(upload)
        if atlas:
            samples["atlasDecode"].append(decode)
        if seq in callbacks:
            callback, presented = callbacks[seq]
            samples["presentCallback"].append(callback - submit)
            # presentedTime can legitimately be zero. Never substitute callback time.
            if presented > 0:
                if last_presented is not None:
                    samples["displayGap"].append(presented - last_presented)
                last_presented = presented
        if previous is not None:
            gap = committed - previous
            samples["publishGap"].append(gap)
            samples["beforeCandidate"].append(start - previous)
            if arm >= 0:
                samples["waveGap"].append(gap)
                if fin >= 0:
                    samples["waveFinGap"].append(gap)
            if evicted:
                samples["evictionGap"].append(gap)
        previous = committed
    return dict(poolPeakBytes=pool_peak, maxResidentAtPublish=int(peak), misses=int(misses), evictions=int(evictions),
                atlasLoads=int(atlases), ms={k: percentiles(v) for k, v in samples.items()})


if __name__ == "__main__":
    with open(sys.argv[1]) as trace:
        print(json.dumps(summarize(trace), indent=2))
