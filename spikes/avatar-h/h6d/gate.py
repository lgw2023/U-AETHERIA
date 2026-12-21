"""Reproduce H7 timing verdicts, then apply H6D residency and motion gates."""

import argparse
import csv
import importlib.util
import json
import struct
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "h7_gate", Path(__file__).resolve().parents[1] / "h7/gate.py"
)
h7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h7)
row = struct.Struct("<16sqddd")
MIB = 1 << 20


def records(path):
    for raw, key, a, b, c in row.iter_unpack(path.read_bytes()):
        yield raw.rstrip(b"\0").decode("ascii"), key, a, b, c


def presentation_window(result):
    """Never manufacture presentation times on the macOS virtual display."""
    dynamic = result["dynamicPresentMs"]
    steady = result["continuousPresentMs"]
    if result["virtualClockUnavailable"]:
        return result["nonzero"] == 0 and dynamic is None and steady is None
    return bool(dynamic and steady and dynamic["over100"] == 0
                and steady["over100"] == 0 and steady["p99"] <= 18)


def evaluate(folder, long_run, quiet):
    path = folder / "h6d-events.csv"
    angles = []
    begin = limit = stop = None
    loads = cost = 0
    with path.open("w", newline="") as file:
        out = csv.writer(file)
        for r in records(folder / "h6d-events.bin"):
            out.writerow(r)
            if r[0] == "motion":
                begin, limit = r[2:4]
            elif r[0] == "stop":
                stop = r[2]
            elif r[0] == "turnBytes":
                cost = r[1]
            elif r[0] == "turnLoads":
                loads = r[1]
            elif r[0] == "head":
                angles.append(r[2:])
    result = h7.check(path, long_run, quiet)
    if not angles or not result["readingBytes"] or None in (begin, limit, stop):
        raise ValueError("missing motion or resident evidence")
    rss = [int(r.split()[1]) for r in (folder / "rss").read_text().splitlines()
           if len(r.split()) == 4]
    status = (folder / "status").read_text().splitlines()
    before, after = status[0].split(), status[1].split()
    blocked = len(status) > 3
    drained = status[2] == "gone" and after[1] == "0" and (
        not blocked or status[3:] == ["prefill 65536 read 65536 unchanged True"])
    max_yaw = max(x for x, _, _ in angles)
    min_yaw = min(x for x, _, _ in angles)
    result.update(
        startedUTC=before[0], endedUTC=after[0], wallSeconds=float(after[2]),
        pipe=blocked, processClean=drained, peakRSSKiB=max(rss),
        finalRSSKiB=rss[-1], turnLoads=loads, turnBytes=cost,
        combinedDaily=result["dailyBytes"]+cost,
        combinedReading=max(result["readingBytes"])+cost,
        combinedSwitch=result["peakBytes"]+cost,
        motionSeconds=limit-begin, afterMotionSeconds=stop-limit,
        yawRange=[min_yaw, max_yaw],
        zeroTimestamps=result["counts"]["present"]-result["nonzero"],
    )
    result["h6dAccepted"] = bool(
        result["accepted"] and drained and loads == 1 and 0 < cost <= 3.75*MIB
        and result["combinedDaily"] <= 15.5*MIB
        and result["combinedReading"] <= result["combinedSwitch"] <= 19.5*MIB
        and result["initialBytes"] <= 24*MIB
        and (not long_run or (
            limit - begin >= 1800 and stop >= limit and presentation_window(result)
            and min_yaw < -10 and max_yaw > 10
            and result["continuousRequests"] >= 1800*59
            and result["continuousCommitMs"]["p99"] <= 18
            and result["continuousCommitMs"]["over100"] == 0
            and result["attemptDeadlineRate"] >= .999)))
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--soak", action="store_true")
    group.add_argument("--quiet", action="store_true")
    args = p.parse_args()
    result = evaluate(args.folder, args.soak, args.quiet)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["h6dAccepted"] else 1)
