"""Observe one real power or login transition on an already authorized preview Host."""

import argparse
import asyncio
import re
from pathlib import Path
import subprocess
import time

from macos_trial import publish, request


def kernel_time(name):
    raw = subprocess.check_output(["sysctl", "-n", "kern." + name], text=True)
    match = re.search(r"sec = (\d+), usec = (\d+)", raw)
    return int(match[1]) * 1000 + int(match[2]) / 1000


async def run(state, kind, output, wait):
    before = await request(state, "status")
    services = before["perception_helper_pids"]
    if "frontmost_app" not in services:
        raise RuntimeError("requires an active frontmost app grant")
    first, second = (
        ("will_sleep", "did_wake")
        if kind == "sleep"
        else ("session_resigned", "session_activated")
    )
    start = time.time_ns() // 1000000
    counts = before.get("perception_lifecycle", {})
    rows = []
    last = None
    status_timeouts = 0
    deadline = time.monotonic() + wait
    print("armed", flush=True)
    while time.monotonic() < deadline:
        try:
            s = await request(state, "status")
        except TimeoutError:
            # macOS may suspend an in-flight status request while this login
            # session is inactive. A missing sample is no evidence of a transition.
            status_timeouts += 1
            continue
        transition = s.get("perception_lifecycle", {})
        summary = [s["perception"], transition, s["perception_helper_pids"]]
        if summary != last:
            rows.append(
                {
                    "wall_ms": time.time_ns() // 1000000,
                    "state": s["perception"],
                    "transitions": transition,
                    "helpers": len(s["perception_helper_pids"]),
                }
            )
            last = summary
        changed = all(
            transition.get(event, 0) - counts.get(event, 0) >= len(services)
            for event in (first, second)
        )
        new = s["perception_helper_pids"]
        if (
            s["host_pid"] != before["host_pid"]
            or s.get("core_pid") != before["core_pid"]
        ):
            raise RuntimeError("Host or Core restarted during native lifecycle trial")
        if (
            changed
            and all(cat in new and new[cat] != pid for cat, pid in services.items())
            and s["perception"].get("frontmost_app") == "active"
        ):
            result = {
                "kind": kind,
                "rows": rows,
                "same_core": s["core_pid"] == before["core_pid"],
                "same_host": s["host_pid"] == before["host_pid"],
                "revalidated_helpers": len(services),
                "status_timeouts": status_timeouts,
            }
            if kind == "sleep":
                sleep, wake = kernel_time("sleeptime"), kernel_time("waketime")
                if not start <= sleep < wake:
                    raise RuntimeError("no matching kernel sleep")
                result.update(
                    kernel_sleep_ms=sleep,
                    kernel_wake_ms=wake,
                    duration_s=round((wake - sleep) / 1000, 3),
                )
            publish(output, result)
            print("verified", flush=True)
            return
        await asyncio.sleep(0.35)
    publish(
        output,
        {
            "kind": kind,
            "verified": False,
            "rows": rows,
            "status_timeouts": status_timeouts,
        },
    )
    raise TimeoutError("native transition incomplete")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("kind", choices=["sleep", "session"])
    p.add_argument("--state", required=True, type=Path)
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--wait", type=int, default=600)
    args = p.parse_args()
    asyncio.run(run(args.state, args.kind, args.output, args.wait))
