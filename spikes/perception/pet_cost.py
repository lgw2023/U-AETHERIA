"""Measure foreground and hidden pet plus Core and authorized helpers on the same Host."""

import argparse
import asyncio
import io
import os
import plistlib
from pathlib import Path
import statistics
import sys
import tempfile
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "avatar" / "pet"))
from residency import sample_os, until
from pet_window import Catalog, Runtime, build, parser, renderer
from m0.tests.identity_integration import create, send, state
from macos_trial import request, publish, usage


async def cost(root, backend, model, libs, samples):
    with tempfile.TemporaryDirectory(prefix="l1-pet-") as directory:
        tmp = Path(directory)
        args = parser().parse_args(
            [
                "--perception-preview",
                "--core-state",
                str(root),
                "--backend",
                backend,
                "--state",
                str(tmp),
                "--model",
                str(model),
                "--libs",
                str(libs),
            ]
        )
        (tmp / "window.plist").write_bytes(
            plistlib.dumps(
                {"top": True, "placement": {"x": 0.83, "y": 0.01, "width": 186}}
            )
        )
        args.probe = True
        args.sample_interval = 1
        binary = await asyncio.to_thread(build, args, tmp / "bin")
        _, scope = await create(root, "合成感知测试")
        args.character = scope["character_id"]
        args.conversation = scope["conversation_id"]
        args.operation = uuid4().hex
        await send(root, scope, args.operation, "合成窗口性能测试")
        await state(root, scope, args.operation, "completed")
        rt = Runtime(args, io.StringIO())
        result = {}
        with renderer(args, rt, binary, Catalog(tmp / "assets")) as proc:
            await until(
                rt,
                proc,
                lambda r: (
                    r.get("stage") == "core_receipt" or r["kind"] == "metal_frame"
                ),
            )
            rt.actions.append("inspect")
            panel = await until(rt, proc, lambda r: r.get("event") == "inspect")
            result["panel_pt"] = [panel["width"], panel["height"]]
            for mode in ("visible", "hidden"):
                if mode == "hidden":
                    last = rt.sequence
                    rt.actions.append("hide")
                    await until(
                        rt, proc, lambda r: r["seq"] > last and r["kind"] == "suspended"
                    )
                await asyncio.sleep(3)
                values = []
                started = time.monotonic()
                counts = (await request(root, "status")).get("perception_accepted", {})
                for _ in range(samples):
                    info = await request(root, "status")
                    services = next(
                        (
                            r["services"]
                            for r in reversed(rt.recent())
                            if r["kind"] == "webkit_processes"
                        ),
                        {},
                    )
                    os_sample = await asyncio.to_thread(sample_os, proc.pid, services)
                    values.append(
                        {
                            "renderer_cpu": os_sample["shell_cpu"]
                            + sum(v["cpu"] for v in os_sample["webkit"].values()),
                            "renderer_rss_mib": os_sample["shell_mib"]
                            + sum(v["rss_mib"] for v in os_sample["webkit"].values()),
                            "core": usage(info["core_pid"]),
                            "helper": {
                                k: usage(pid)
                                for k, pid in info.get(
                                    "perception_helper_pids", {}
                                ).items()
                            },
                            "webkit_services": len(os_sample["webkit"]),
                        }
                    )
                    await asyncio.sleep(1)
                end = await request(root, "status")
                elapsed = time.monotonic() - started
                med = statistics.median
                result[mode] = {
                    "samples": len(values),
                    "seconds": round(elapsed, 2),
                    "renderer_cpu_median": med(r["renderer_cpu"] for r in values),
                    "renderer_rss_mib_median": med(
                        r["renderer_rss_mib"] for r in values
                    ),
                    "core_cpu_median": med(r["core"][0] for r in values),
                    "core_rss_mib_median": med(r["core"][1] for r in values),
                    "webkit_service_counts": sorted(
                        {r["webkit_services"] for r in values}
                    ),
                    "helpers_cpu_median": med(
                        sum(v[0] for v in r["helper"].values() if v) for r in values
                    ),
                    "helpers_rss_mib_median": med(
                        sum(v[1] for v in r["helper"].values() if v) for r in values
                    ),
                    "observations_per_second": round(
                        sum(
                            v - counts.get(k, 0)
                            for k, v in end.get("perception_accepted", {}).items()
                        )
                        / elapsed,
                        3,
                    ),
                    "statuses": end.get("perception", {}),
                    "helper_counts": sorted({len(r["helper"]) for r in values}),
                }
            prior = await request(root, "status")
            proc.kill()
            await asyncio.to_thread(proc.wait)
            await asyncio.sleep(0.4)
            after = await request(root, "status")
            result["renderer_kill"] = {
                "core_survived": prior["core_pid"] == after["core_pid"],
                "dsh_survived": prior["dsh_pid"] == after["dsh_pid"],
                "helpers_unchanged": prior.get("perception_helper_pids")
                == after.get("perception_helper_pids"),
            }
        return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("core-state", "output", "model", "libs"):
        p.add_argument("--" + arg, required=True, type=Path)
    p.add_argument("--samples", type=int, default=20)
    p.add_argument("--backend", choices=("web", "metal"), required=True)
    args = p.parse_args()
    os.umask(0o077)
    publish(
        args.output,
        asyncio.run(
            cost(args.core_state, args.backend, args.model, args.libs, args.samples)
        ),
    )
