"""Run one resident panel for a measured duration. Both backends use the same Hiyori and scene schedule."""

import asyncio
from pathlib import Path
import plistlib
import re
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import FULL_RESIDENCY_SECONDS
from pet_window import Catalog, Runtime, build, parser, renderer
from metrics import processes
from m0.tests.integration import host
from m0.tests.identity_integration import create, send, state
from m0.tests.provider import provider


def sample_os(pid, services):
    table = processes()
    helpers = {
        name: {"pid": sid, "cpu": table[sid][0], "rss_mib": table[sid][1]}
        for name, sid in services.items()
        if sid in table and "com.apple.WebKit." in table[sid][2]
    }
    info = subprocess.check_output(["ioreg", "-r", "-c", "AGXAccelerator", "-l"])
    usage = re.search(rb'"Device Utilization %"=(\d+)', info)
    return {
        "kind": "os_sample",
        "shell_cpu": table[pid][0],
        "shell_mib": table[pid][1],
        "webkit": helpers,
        "system_gpu": int(usage[1]) if usage else None,
    }


async def until(runtime, proc, test, timeout=20):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for row in reversed(runtime.recent()):
            if test(row):
                return row
        if proc.poll() is not None:
            raise RuntimeError("renderer exited")
        await asyncio.sleep(0.1)
    raise TimeoutError("panel condition")


async def measure(args, duration, output):
    with (
        tempfile.TemporaryDirectory(prefix="pet-soak-", dir="/tmp") as temp,
        provider() as endpoint,
    ):
        root = Path(temp)
        args.state = root
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True}))
        args.core_state = root / "core"
        binary = build(args, root / "bin")
        async with host(args.core_state, endpoint, args) as (_, pids):
            _, scope = await create(args.core_state, "合成桌宠")
            args.character = scope["character_id"]
            args.conversation = scope["conversation_id"]
            args.operation = "resident"
            await send(args.core_state, scope, args.operation, "合成显示")
            await state(args.core_state, scope, args.operation, "completed")
            with output.open("x") as stream:
                runtime = Runtime(args, stream)
                runtime.record(
                    {
                        "kind": "stage",
                        "stage": "host_ready",
                        **{k: pids[k] for k in ("host_pid", "core_pid", "dsh_pid")},
                    }
                )
                with renderer(args, runtime, binary, Catalog(root / "assets")) as proc:
                    ready = lambda r: (
                        r.get("stage") == "core_receipt"
                        if args.backend == "web"
                        else r["kind"] == "metal_frame"
                    )
                    await until(runtime, proc, ready)
                    runtime.actions.append("inspect")
                    panel = await until(
                        runtime, proc, lambda r: r.get("event") == "inspect"
                    )
                    started = time.monotonic()
                    runtime.record(
                        {
                            "kind": "residency_start",
                            "duration_s": duration,
                            "width_pt": panel["width"],
                            "height_pt": panel["height"],
                            "backing_scale": panel["scale"],
                        }
                    )
                    # Include short hidden intervals, restoring through the actual menu action.
                    schedule = iter(
                        [
                            (duration * f, action)
                            for f, action in (
                                (0.25, "hide"),
                                (0.30, "restore"),
                                (0.75, "hide"),
                                (0.80, "restore"),
                            )
                        ]
                    )
                    next_action = next(schedule, None)
                    while True:
                        elapsed = time.monotonic() - started
                        if proc.poll() is not None:
                            raise RuntimeError("residency interrupted")
                        if next_action and elapsed >= next_action[0]:
                            runtime.actions.append(next_action[1])
                            next_action = next(schedule, None)
                        services = next(
                            (
                                r["services"]
                                for r in reversed(runtime.recent())
                                if r["kind"] == "webkit_processes"
                            ),
                            {},
                        )
                        runtime.record(
                            await asyncio.to_thread(sample_os, proc.pid, services)
                        )
                        if elapsed >= duration:
                            break
                        # Short runs still need two separate hide/restore cycles.
                        target = next_action[0] if next_action else duration
                        remaining = started + target - time.monotonic()
                        await asyncio.sleep(min(args.sample_interval, max(0, remaining)))
                    runtime.record(
                        {
                            "kind": "residency_end",
                            "elapsed_s": round(time.monotonic() - started, 2),
                        }
                    )
                    runtime.actions.append("quit")
                    await asyncio.to_thread(proc.wait, 10)


if __name__ == "__main__":
    p = parser()
    p.set_defaults(sample_interval=3)
    p.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if not args.node or not args.dsh or not args.model or args.seconds <= 0:
        p.error("requires --model, --node, --dsh and positive --seconds")
    args.probe = True
    asyncio.run(measure(args, args.seconds, args.output))
