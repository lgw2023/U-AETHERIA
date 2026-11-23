"""Correlate actual powerd sleep/wake with the resident app and scoped Core. Output contains no assertion owners."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess


POWER = re.compile(
    r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d [+-]\d{4})\s+(Sleep|Wake|DarkWake)\s+(.*)"
)


def system_events(lines):
    events = []
    for line in lines:
        hit = POWER.match(line)
        if not hit:
            continue
        ts, kind, detail = hit.groups()
        if (kind == "Sleep" and "Entering Sleep" in detail) or (
            kind == "Wake"
            and detail.startswith(("Wake from ", "DarkWake to FullWake from "))
        ):
            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S %z")
            events.append((kind, int(dt.timestamp() * 1000)))
    return events


def verify(rows, power):
    """Join consecutive system power events to a single lifetime of one renderer."""
    cycles = [
        (s, w)
        for (a, s), (b, w) in zip(power, power[1:])
        if a == "Sleep" and b == "Wake" and s <= w
    ]
    records = []
    for index, sleep in enumerate(rows):
        if sleep.get("event") != "system_sleep":
            continue
        pid = sleep["pid"]
        before = []
        for r in reversed(rows[:index]):
            if r["pid"] != pid:
                continue
            if (
                r["kind"] in ("process_started", "process_ended")
                or r.get("event") == "system_wake"
            ):
                break
            before.append(r)
        cycle = []
        for r in rows[index + 1 :]:
            if r["pid"] != pid:
                continue
            if (
                r["kind"] in ("process_started", "process_ended")
                or r.get("event") == "system_sleep"
            ):
                break
            cycle.append(r)
        wake_index = next(
            (i for i, r in enumerate(cycle) if r.get("event") == "system_wake"), None
        )
        if wake_index is None:
            continue
        wake = cycle[wake_index]
        pair = next(
            (
                (s, w)
                for s, w in cycles
                if abs(s - sleep["wall_ms"]) <= 30000
                and -90000 <= w - wake["wall_ms"] <= 15000
            ),
            None,
        )
        if not pair:
            continue

        def bound(r):
            return (
                r["kind"] in ("binding", "metal_frame")
                and r.get("status", "completed") == "completed"
            )

        def ready(r):
            return (
                r["kind"] == "health"
                and r.get("runtime") == "ready"
                and all(r.get(k) for k in ("host_pid", "core_pid", "dsh_pid"))
            )

        pre = next((r for r in before if bound(r)), None)
        health = next(
            (
                r
                for r in before
                if ready(r) and sleep["wall_ms"] - r["wall_ms"] <= 90000
            ),
            None,
        )
        releases = [
            r
            for r in [*reversed(before), *cycle[:wake_index]]
            if r["kind"] == "suspended"
        ]
        released = pre and any(
            r["wall_ms"] >= max(pre["wall_ms"], sleep["wall_ms"] - 15000)
            and (r.get("active_canvases") == 0 or r.get("resources_released") is True)
            for r in releases
        )
        after = [
            r
            for r in cycle[wake_index + 1 :]
            if r["wall_ms"] <= wake["wall_ms"] + 120000
        ]
        frame = next((r for r in after if bound(r)), None)
        post_health = next((r for r in after if ready(r)), None)
        if not (released and health and post_health and frame):
            continue
        if frame["generation"] <= pre["generation"] or frame.get("outfit") != pre.get(
            "outfit"
        ):
            continue
        ack = any(
            r.get("stage") == "core_receipt"
            and r.get("generation") == frame["generation"]
            and r["wall_ms"] >= frame["wall_ms"]
            for r in after
        )
        if frame["kind"] == "binding" and not ack:
            continue
        records.append(
            {
                "sleep_wall_ms": pair[0],
                "wake_wall_ms": pair[1],
                "renderer_pid": pid,
                "pids_before": {
                    k: health[k] for k in ("host_pid", "core_pid", "dsh_pid")
                },
                "pids_after": {
                    k: post_health[k] for k in ("host_pid", "core_pid", "dsh_pid")
                },
                "before_generation": pre["generation"],
                "after_generation": frame["generation"],
                "resources_released": True,
                "outfit": frame["outfit"],
                "recovery_ms": frame["wall_ms"] - wake["wall_ms"],
                "core_acknowledged": ack,
            }
        )
    return records


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path)
    p.add_argument(
        "--health-trace",
        type=Path,
        help="additional scoped Core status samples from this residency",
    )
    args = p.parse_args()
    with subprocess.Popen(
        ["pmset", "-g", "log"], stdout=subprocess.PIPE, text=True
    ) as pm:
        events = system_events(pm.stdout)
    rows = [json.loads(line) for line in args.trace.read_text().splitlines()]
    if args.health_trace:
        rows.extend(
            json.loads(line) for line in args.health_trace.read_text().splitlines()
        )
        rows.sort(key=lambda r: r["wall_ms"])
    records = verify(rows, events)
    print(json.dumps(records, indent=2))
    raise SystemExit(0 if records else 1)
