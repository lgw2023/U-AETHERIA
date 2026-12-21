"""H7 presentation, resource and visibility checks on an unedited H6-format event log."""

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


def check(path, long_run):
    with path.open(encoding="ascii") as stream:
        report = h6.analyze(stream)
    with path.open(encoding="ascii") as stream:
        state = 0
        switches = {}
        samples = {}
        committed = {}
        for kind, key, a, b, c in csv.reader(stream):
            i = int(key)
            if kind == "motion":
                begin, end = float(a), float(b)
            elif kind == "request":
                samples[i] = float(a)
            elif kind == "commit":
                committed[i] = float(c)
            elif kind == "switch":
                switches[i] = (float(a), float(b), float(c))
            elif kind == "release":
                failures, drained, peak, initial = i, float(a), float(b), float(c)
    seen = {}
    routes = set()
    count = 0
    for i, mode in committed.items():
        if mode not in (0, 1, 2) or (state != mode) != (i in switches):
            raise ValueError("unexpected state transition")
        if i in switches:
            actual, resident, high = switches[i]
            if actual != mode or not (0 < resident <= high <= peak):
                raise ValueError("invalid ledger")
            seen.setdefault(int(mode), set()).add(int(resident))
            if begin <= samples[i] < end:
                count += 1
                routes.add((int(state), int(mode)))
        state = mode
    if not switches.keys() <= committed.keys() or any(
        len(v) != 1 for v in seen.values()
    ):
        raise ValueError("uncommitted or unstable allocations")
    report.update(
        hotSwitches=count,
        paths=sorted(routes),
        residentBytes={i: min(v) for i, v in seen.items()},
        loadFailures=failures,
        drained=drained == 1,
        peakBytes=int(peak),
        initialBytes=int(initial),
    )
    report["hotPassed"] = bool(
        report["engineeringPassed"]
        and report["unaccounted"] == 0
        and report["attempts"] == report["counts"]["commit"]
        and count >= 60
        and len(routes) == 6
        and report["residentBytes"].get(0) == 11091968
        and failures == 0
        and drained == 1
        and peak <= 20447232
        and initial <= 25165824
    )
    report["fullObservation"] = (
        report["elapsed"] >= 1800
        and report["continuousRequests"] >= 3599
        and report["counts"].get("hold", 0) > 0
    )
    report["accepted"] = (
        report["hotPassed"]
        and report["passed"]
        and (not long_run or report["fullObservation"])
    )
    return report


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path)
    p.add_argument("--soak", action="store_true")
    args = p.parse_args()
    result = check(args.trace, args.soak)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["accepted"] else 1)
