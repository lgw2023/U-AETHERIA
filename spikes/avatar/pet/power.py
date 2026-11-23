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
            kind == "Wake" and "Wake" in detail
        ):
            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S %z")
            events.append((kind, int(dt.timestamp() * 1000)))
    return events


def verify(rows, power):
    records = []
    for index, wake in enumerate(rows):
        if wake.get("event") != "system_wake":
            continue
        before = rows[:index]
        after = rows[index + 1 :]
        sleep = next(
            (r for r in reversed(before) if r.get("event") == "system_sleep"), None
        )
        if not sleep:
            continue
        # powerd logs whole seconds; the native will-sleep callback may precede hardware sleep.
        system_sleep = next(
            (
                ts
                for kind, ts in power
                if kind == "Sleep" and sleep["wall_ms"] - 15000 <= ts <= wake["wall_ms"]
            ),
            None,
        )
        system_wake = next(
            (
                ts
                for kind, ts in power
                if kind == "Wake"
                and system_sleep is not None
                and system_sleep <= ts <= wake["wall_ms"] + 15000
                and ts >= wake["wall_ms"] - 90000
            ),
            None,
        )
        if system_sleep is None or system_wake is None:
            continue
        release = next(
            (
                r
                for r in reversed(before)
                if r["kind"] == "suspended"
                and sleep["wall_ms"] - 2000 <= r["wall_ms"] <= wake["wall_ms"]
            ),
            None,
        )
        pre = next(
            (
                r
                for r in reversed(before)
                if r["wall_ms"] <= sleep["wall_ms"]
                and r["kind"] in ("metal_frame", "binding")
                and r.get("status", "completed") == "completed"
            ),
            None,
        )
        frame = next(
            (
                r
                for r in after
                if r["kind"] in ("binding", "metal_frame")
                and r.get("status", "completed") == "completed"
            ),
            None,
        )
        health = next(
            (
                r
                for r in reversed(before)
                if r["kind"] == "health" and r.get("core_pid")
            ),
            None,
        )
        if not (release and pre and frame and health):
            continue
        if not (
            release.get("active_canvases") == 0
            or release.get("resources_released") is True
        ):
            continue
        if (
            frame["pid"] != pre["pid"]
            or frame["generation"] <= pre["generation"]
            or pre.get("outfit") != frame.get("outfit")
        ):
            continue
        ack = next(
            (
                r
                for r in after
                if r.get("stage") == "core_receipt"
                and r["generation"] == frame["generation"]
            ),
            None,
        )
        if frame["kind"] == "binding" and not ack:
            continue
        records.append(
            {
                "sleep_wall_ms": system_sleep,
                "wake_wall_ms": system_wake,
                "renderer_pid": frame["pid"],
                "core_pid_before": health["core_pid"],
                "dsh_pid_before": health["dsh_pid"],
                "host_pid_before": health["host_pid"],
                "before_generation": pre["generation"],
                "after_generation": frame["generation"],
                "resources_released": True,
                "outfit": frame["outfit"],
                "recovery_ms": frame["wall_ms"] - wake["wall_ms"],
                "core_acknowledged": bool(ack),
            }
        )
    return records


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("trace", type=Path)
    args = p.parse_args()
    with subprocess.Popen(
        ["pmset", "-g", "log"], stdout=subprocess.PIPE, text=True
    ) as pm:
        events = system_events(pm.stdout)
    records = verify(
        [json.loads(line) for line in args.trace.read_text().splitlines()], events
    )
    print(json.dumps(records, indent=2))
    raise SystemExit(0 if records else 1)
