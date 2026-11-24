"""Verify the distinct case in which every capture grant expires during real sleep."""

import argparse
import asyncio
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys

from lifecycle import kernel_time
from macos_trial import publish, request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "avatar" / "pet"))
from power import system_events


async def witness(state):
    status = await request(state, "status")
    with closing(
        sqlite3.connect(
            (state / "core.sqlite").resolve().as_uri() + "?mode=ro", uri=True
        )
    ) as db:
        rows = db.execute(
            "SELECT data_category,version,changed_at,expires_at FROM perception_grants ORDER BY 1"
        ).fetchall()
    events = system_events(
        subprocess.check_output(["pmset", "-g", "log"], text=True).splitlines()
    )
    wake = next(ts for kind, ts in reversed(events) if kind == "Wake")
    sleeps = [
        ts
        for kind, ts in events
        if kind == "Sleep" and max(r[2] for r in rows) <= ts < wake
    ]
    kernel_sleep, kernel_wake = kernel_time("sleeptime"), kernel_time("waketime")
    if not (
        rows and sleeps and min(sleeps) <= kernel_sleep < kernel_wake <= wake + 10000
    ):
        raise RuntimeError("missing matching kernel and full powerd wake")
    versions = {}
    for category, version, _, expires in rows:
        if (
            not min(sleeps) < expires <= wake
            or status["perception"].get(category) != "expired"
        ):
            raise RuntimeError("grant did not expire during this sleep")
        versions[category] = version
    counts = status.get("perception_lifecycle", {})
    if counts.get("will_sleep", 0) < len(rows) or status["perception_helper_pids"]:
        raise RuntimeError("native sleep or grant cleanup unverified")
    return {
        "powerd_sleep_wall_ms": sleeps,
        "powerd_full_wake_wall_ms": wake,
        "last_kernel_sleep_ms": kernel_sleep,
        "last_kernel_wake_ms": kernel_wake,
        "last_kernel_sleep_seconds": round((kernel_wake - kernel_sleep) / 1000, 3),
        "expired_grant_versions": versions,
        "will_sleep_callbacks": counts["will_sleep"],
        "active_helpers_after_full_wake": len(status["perception_helper_pids"]),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    publish(args.output, asyncio.run(witness(args.state)))
