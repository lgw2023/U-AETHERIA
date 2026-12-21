"""H7B engineering gate. Keep physical display evidence separate."""

import argparse
import csv
import importlib.util
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "h6_measure", Path(__file__).resolve().parents[1] / "h6/measure.py"
)
h6 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h6)


def cpu_load(samples, cadence, begin):
    """Use whole process times, splitting intervals at exact rate changes."""
    if not cadence.keys() <= samples.keys():
        raise ValueError("missing boundary sample")
    totals = {hz: [0.0, 0.0, 0.0, 0] for hz in (12, 60)}
    previous = None
    hz = 60
    for i, (wall, user, system) in sorted(samples.items()):
        if previous:
            j, a, b, c = previous
            if wall <= a or user < b or system < c:
                raise ValueError("invalid process clock")
            if a >= begin:
                values = totals[hz]
                values[0] += wall - a
                values[1] += user - b
                values[2] += system - c
                values[3] += i - j
        if i in cadence:
            if cadence[i] not in totals or cadence[i] == hz:
                raise ValueError("unexpected cadence")
            hz = cadence[i]
        previous = i, wall, user, system
    return {
        str(int(rate)): dict(
            seconds=t,
            user=u,
            system=s,
            requests=n,
            hz=n / t,
            singleCorePercent=100 * (u + s) / t,
        )
        for rate, (t, u, s, n) in totals.items()
        if t > 0
    }


def check(path, long_run, companion=False):
    with path.open(encoding="ascii") as stream:
        report = h6.analyze(stream)
    commits, switches, atlas = {}, {}, {}
    samples, cadence = {}, {}
    previous = (0, 0, 0, 0, 0, 1)
    readers = {}
    with path.open(encoding="ascii") as stream:
        for kind, key, a, b, c in csv.reader(stream):
            i = int(key)
            args = (float(a), float(b), float(c))
            if kind == "cpu":
                samples[i] = args
            elif kind == "motion":
                begin = args[0]
            elif kind == "cadence":
                cadence[i] = args[1]
            elif kind == "commit":
                commits[i] = int(args[2])
            elif kind == "switch":
                switches[i] = args
            elif kind == "atlas":
                atlas[i] = args
            elif kind == "reader":
                readers[i] = args
            elif kind == "bookmark":
                current = readers.pop(i) + args
                if (
                    any(x < y for x, y in zip(current, previous))
                    or current[5] != current[2] + 1
                    or current[3] > current[0]
                ):
                    raise ValueError("bookmark discontinuity")
                previous = current
            elif kind == "release":
                failures, drained, peak, initial = i, *args
            elif kind == "resident":
                daily = i
    if (
        readers
        or not switches.keys() <= commits.keys()
        or not atlas.keys() <= commits.keys()
    ):
        raise ValueError("unmatched event")
    mode = loaded = 0
    sizes = set()
    routes = set()
    for i, target in commits.items():
        if i in atlas:
            _, value, size = atlas[i]
            if value != 1 - loaded or (not value and size != daily):
                raise ValueError("unfenced atlas")
            loaded = value
            if loaded:
                sizes.add(size)
        if (mode != target) != (i in switches) or (target and not loaded):
            raise ValueError("wrong generation")
        if i in switches:
            actual, resident, high = switches[i]
            if (
                actual != target
                or target not in range(5)
                or not 0 < resident <= high <= peak
                or (loaded and resident not in sizes)
            ):
                raise ValueError("invalid state accounting")
            routes.add((mode, target))
        mode = target
    calls, recalls, landings, restores, errors, page = map(int, previous)
    report.update(
        calls=calls,
        recalls=recalls,
        landings=landings,
        restores=restores,
        bookmarkErrors=errors,
        page=page,
        routes=sorted(routes),
        atlasLoads=sum(a[1] for a in atlas.values()),
        dailyBytes=daily,
        readingBytes=sorted(sizes),
        peakBytes=peak,
        initialBytes=initial,
        loadFailures=failures,
        drained=drained == 1,
    )
    report["fullObservation"] = (
        report["elapsed"] >= 1800
        and report["continuousRequests"] >= 3599
        and report["counts"].get("hold", 0) > 0
        and min(calls, recalls, restores) >= 100
        and landings > 0
        and len(atlas) == 57
        and loaded == 1
        and report["counts"]["switch"] >= 100
        and {(0, 1), (1, 0), (1, 2), (2, 1), (1, 3), (3, 4), (4, 1), (3, 1)} <= routes
    )
    report["cpu"] = load = cpu_load(samples, cadence, begin)
    if companion:
        # The scripted 12 Hz segment intentionally exceeds an 18 ms interval.
        # Do not relabel it as a passing H6 60 Hz run.
        timing = (
            report["valid"]
            and report["attemptDeadlineRate"] >= 0.999
            and not report["callbackStalls"]
            and not report["longCommits"]
            and report["elapsed"] >= 240
            and landings >= 4
        )
        power = (
            "12" in load
            and load["12"]["seconds"] >= 150
            and 11.8 <= load["12"]["hz"] <= 12.2
            and load["12"]["singleCorePercent"] <= 2.5
            and "60" in load
            and load["60"]["hz"] >= 59
        )
    else:
        timing = report["engineeringPassed"]
        power = (
            not cadence
            and "60" in load
            and load["60"]["hz"] >= 59
            and load["60"]["seconds"] >= (1780 if long_run else 55)
            and load["60"]["singleCorePercent"] <= 4.5
        )
    report["cpuPassed"] = power
    report["accepted"] = (
        timing
        and power
        and report["attempts"] == len(commits)
        and report["unaccounted"] == 0
        and not errors
        and not failures
        and drained == 1
        and len(sizes) == 1
        and max(sizes) <= 16 * 1048576
        and peak <= 20447232
        and daily <= 11091968
        and initial <= 25165824
        and (not long_run or report["fullObservation"])
    )
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--soak", action="store_true")
    mode.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    result = check(args.trace, args.soak, args.quiet)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["accepted"] else 1)
