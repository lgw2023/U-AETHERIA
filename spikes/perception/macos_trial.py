"""Real macOS L1 trial. Only the native Settings window can grant capture."""

import argparse
import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import plistlib
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
from aetheria_m0.__main__ import request
from aetheria_m0.wire import receive, send, ProtocolError
from m0.tests.integration import ready
from m0.tests.provider import provider

FIXTURES = ("org.uaetheria.perception-fixture-a", "org.uaetheria.perception-fixture-b")


async def terminal(proc):
    if not proc or proc.returncode is not None:
        return
    proc.stdin.close()
    try:
        await asyncio.wait_for(proc.wait(), 6)
    except TimeoutError:
        proc.kill()
        await proc.wait()


@asynccontextmanager
async def test_host(args, port):
    p = await asyncio.create_subprocess_exec(
        sys.executable,
        "-B",
        str(HERE / "trial_host.py"),
        "--state",
        str(args.state),
        "start",
        "--adapter",
        "dsh",
        "--dsh",
        str(args.dsh.resolve()),
        "--node",
        str(args.node.resolve()),
        "--provider-port",
        str(port),
        "--perception-preview",
        "--perception-interval",
        "2",
        "--perception-idle",
        "8",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    try:
        await ready(args.state)
        yield p
    finally:
        await terminal(p)


async def measure(proc):
    await send(proc.stdin, {"method": "measure"})
    msg = await asyncio.wait_for(receive(proc.stdout), 5)
    if "result" not in msg:
        raise RuntimeError("measurement unavailable")
    return msg["result"]


async def wait_for(fn, predicate, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = await asyncio.wait_for(
                fn(), max(0.01, deadline - time.monotonic())
            )
            if predicate(result):
                return result
        except (OSError, EOFError, ProtocolError, TimeoutError):
            pass
        await asyncio.sleep(0.12)
    raise TimeoutError("measurement condition")


def build_fixture(root, index):
    name = "L1 Fixture " + ("A" if index == 0 else "B")
    app = root / (name + ".app") / "Contents"
    (app / "MacOS").mkdir(parents=True)
    (app / "Info.plist").write_bytes(
        plistlib.dumps(
            {
                "CFBundleIdentifier": FIXTURES[index],
                "CFBundleExecutable": "Fixture",
                "CFBundleName": name,
                "CFBundlePackageType": "APPL",
                "NSPrincipalClass": "NSApplication",
            }
        )
    )
    binary = app / "MacOS/Fixture"
    subprocess.run(
        [
            "clang",
            "-fobjc-arc",
            "-Werror",
            "-framework",
            "AppKit",
            HERE / "Fixture.m",
            "-o",
            binary,
        ],
        check=True,
    )
    return binary


def usage(pid):
    data = subprocess.run(
        ["ps", "-p", str(pid), "-o", "%cpu=,rss="],
        text=True,
        capture_output=True,
        check=False,
    )
    if not data.stdout.split():
        return None
    cpu, rss = data.stdout.split()
    return [float(cpu), round(int(rss) / 1024, 3)]


async def resources(state, duration):
    rows = []
    for _ in range(duration):
        status = await request(state, "status")
        rows.append(
            {
                "core": usage(status["core_pid"]),
                "helpers": {
                    k: usage(p)
                    for k, p in status.get("perception_helper_pids", {}).items()
                },
            }
        )
        await asyncio.sleep(1)

    def stats(samples):
        return {
            "samples": len(samples),
            "cpu_pct_median": statistics.median(x[0] for x in samples),
            "rss_mib_median": statistics.median(x[1] for x in samples),
        }

    keys = {key for row in rows for key in row["helpers"]}
    return {
        "core": stats([r["core"] for r in rows if r["core"]]),
        "helpers": {
            key: stats([row["helpers"][key] for row in rows if row["helpers"].get(key)])
            for key in keys
        },
    }


async def switch_trials(proc, root):
    apps = []
    times = []
    wrong = misses = 0
    try:
        for index in range(2):
            binary = await asyncio.to_thread(build_fixture, root, index)
            app = await asyncio.create_subprocess_exec(
                binary, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE
            )
            apps.append(app)
            await wait_for(
                lambda: receive(app.stdout), lambda r: r["event"] == "ready", 8
            )
        for index in (0, 1, 0, 1, 0, 1):
            start = time.time_ns() // 1000000
            apps[index].stdin.write(b"activate\n")
            await apps[index].stdin.drain()
            try:
                await wait_for(
                    lambda: receive(apps[index].stdout),
                    lambda r: r["event"] == "activated" and r["wall_ms"] >= start,
                    5,
                )
                observed = await wait_for(
                    lambda: measure(proc),
                    lambda s: any(
                        r["observed_at"] >= start
                        and r["category"] == "frontmost_app"
                        and r["fixture"] == index
                        for r in s["recent"]
                    ),
                    5,
                )
                choices = [
                    r
                    for r in observed["recent"]
                    if r["category"] == "frontmost_app" and r["observed_at"] >= start
                ]
                wrong += sum(r["fixture"] != index for r in choices)
                times.append(
                    min(r["received_at"] for r in choices if r["fixture"] == index)
                    - start
                )
            except TimeoutError:
                misses += 1
        return {
            "expected": 6,
            "received": len(times),
            "wrong_samples": wrong,
            "misses": misses,
            "latency_ms": times,
        }
    finally:
        for app in apps:
            await terminal(app)


def publish(path, data):
    tmp = path.with_suffix(".pending")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


async def verify_revoked_restart(args, port, versions):
    if not any(state == "revoked" for state, _ in versions.values()) or any(
        state not in ("off", "revoked") for state, _ in versions.values()
    ):
        raise RuntimeError("requires prior revocation from native Settings")
    async with test_host(args, port) as host:

        async def verify():
            snapshot = await measure(host)
            status = await request(args.state, "status")
            if (
                snapshot["versions"] != versions
                or snapshot["recent"]
                or status["perception_helper_pids"]
            ):
                raise RuntimeError("revoked state changed after restart")
            return status["core_pid"]

        original = await verify()
        os.kill(original, signal.SIGKILL)
        await ready(args.state, lambda s: s["core_pid"] != original)
        replacement = await verify()
        return {
            "same_grant_versions": True,
            "core_replaced": replacement != original,
            "helpers": 0,
            "cached": 0,
        }


async def trial(args):
    if sys.platform != "darwin":
        raise SystemExit("macOS GUI session required")
    args.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    results = {}

    def record(k, v):
        results[k] = v
        publish(args.output, results)
        print(k, flush=True)

    with (
        provider() as endpoint,
        tempfile.TemporaryDirectory(prefix="l1-fixtures-") as tmp,
    ):
        port = endpoint.server_address[1]
        async with test_host(args, port) as h:
            status = await request(args.state, "status")
            record(
                "initial",
                {
                    "runtime": status["runtime"],
                    "categories": status["perception"],
                    "off_helper_count": len(status["perception_helper_pids"]),
                },
            )
            record("baseline", await resources(args.state, 10))
            await request(args.state, "perception_settings")
            print(
                "Authorize only the intended categories in native Settings. No trial code issues grants.",
                flush=True,
            )
            sample = await wait_for(
                lambda: measure(h),
                lambda s: any(r[0] == "granted" for r in s["versions"].values()),
                args.wait,
            )
            record("granted", {k: v for k, v in sample["versions"].items()})
            # Wait for the operator's remaining independent choices. Capture cannot precede a grant.
            await asyncio.sleep(5)
            record("enabled", await resources(args.state, 10))
            sample = await measure(h)
            record("provider_states", sample["providers"])
            if sample["versions"]["frontmost_app"][0] == "granted":
                record("app_switch", await switch_trials(h, Path(tmp)))
            record(
                "duration_checks",
                all(
                    r["observed_at"] <= r["received_at"] < r["expires_at"]
                    for r in (await measure(h))["recent"]
                ),
            )
            status = await request(args.state, "status")
            pids = status["perception_helper_pids"]
            if pids:
                cat, pid = next(iter(pids.items()))
                os.kill(pid, signal.SIGKILL)
                recovered = await wait_for(
                    lambda: request(args.state, "status"),
                    lambda s: (
                        s.get("perception_helper_pids", {}).get(cat) not in (None, pid)
                    ),
                    10,
                )
                record(
                    "helper_kill",
                    {
                        "restarted": True,
                        "same_core": status["core_pid"] == recovered["core_pid"],
                        "same_dsh": status["dsh_pid"] == recovered["dsh_pid"],
                    },
                )
            record("unsolicited_loopback_requests", sum(endpoint.requested.values()))
            operation = uuid4().hex
            await request(
                args.state, "submit", operation=operation, text="合成本机手动对话"
            )
            turn = await wait_for(
                lambda: request(args.state, "get", operation=operation),
                lambda s: s["turn_state"] == "completed",
                30,
            )
            record("manual_dialogue", turn["turn_state"])
            old = (await measure(h))["versions"]
            os.kill(status["core_pid"], signal.SIGKILL)
            await ready(args.state, lambda s: s["core_pid"] != status["core_pid"])
            record("core_restart_same_grants", (await measure(h))["versions"] == old)
        async with test_host(args, port) as h:
            record("host_restart_same_grants", (await measure(h))["versions"] == old)
            await request(args.state, "perception_pause")
            paused = await measure(h)
            record(
                "pause",
                {
                    "cached": len(paused["recent"]),
                    "providers": len(
                        (await request(args.state, "status"))["perception_helper_pids"]
                    ),
                    "versions": paused["versions"],
                },
            )
            print(
                "Use Settings to revoke the grants. Closing the trial leaves the stored user choices intact.",
                flush=True,
            )
            await request(args.state, "perception_settings")
            final = await wait_for(
                lambda: measure(h),
                lambda s: all(
                    v[0] in ("off", "revoked") for v in s["versions"].values()
                ),
                args.wait,
            )
            record(
                "revoked",
                {"cached": len(final["recent"]), "versions": final["versions"]},
            )
        record(
            "revoked_host_and_core_restart",
            await verify_revoked_restart(args, port, final["versions"]),
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("state", "node", "dsh", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument(
        "--wait",
        type=int,
        default=1800,
        help="seconds to await the operator at each grant step",
    )
    os.umask(0o077)
    asyncio.run(trial(p.parse_args()))
