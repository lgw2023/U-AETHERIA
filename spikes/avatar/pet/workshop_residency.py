"""Measure one scoped WorkshopFollower -> WorkshopPlayer session across planned restarts."""

import argparse
import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import partial
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import subprocess
import tempfile
import time
from unittest.mock import patch

from evidence import FULL_RESIDENCY_SECONDS, full_residency
from workshop_follow_acceptance import exercise_turns, visual
from workshop_acceptance import provenance, session
from pet_window import Catalog, build, owned_host, parser
from portraits import read_portrait
from workshop import read_workshop
from aetheria_m0.__main__ import request
from m0.tests.identity_integration import create, send, state
from m0.tests.integration import gone
from m0.tests.provider import provider


def command(*args):
    return subprocess.check_output(args, text=True).strip()


def utc():
    return datetime.now(timezone.utc).isoformat()


class Recording:
    def __init__(self, options, stream):
        self.options = options
        self.stream = stream
        self.started = None
        self.pids = set()

    def log(self, kind, **fields):
        row = dict(kind=kind, utc=utc(), t_s=round(time.monotonic() - self.started, 3), **fields)
        print(json.dumps(row, ensure_ascii=False), file=self.stream, flush=True)
        return row

    @contextmanager
    def phase(self, name):
        start = time.monotonic()
        self.log("phase_start", phase=name)
        yield
        self.log("phase_end", phase=name, duration_s=round(time.monotonic() - start, 3))

    def sample(self, pet, core):
        snapshot = pet.trace()
        window = pet.window()
        status = asyncio.run(request(core, "status"))
        processes = {role: status[role + "_pid"] for role in ("host", "core", "dsh")}
        # Natural chat releases its idle worker. Host and Core must remain ready.
        if processes["dsh"] is None and getattr(self.options, "mode", None) == "resident":
            assert status["runtime"] == "ready" and status["route_ready"]
            del processes["dsh"]
        processes["renderer"] = pet.process.pid
        # Count every direct child of the isolated Host/Core, not unrelated desktop apps.
        table = {}
        for line in command("ps", "-axo", "pid=,ppid=,pcpu=,rss=").splitlines():
            pid, parent, cpu, rss = line.split()
            table[int(pid)] = (int(parent), float(cpu), int(rss) / 1024)
        resources = {role: dict(pid=pid, cpu_pct=table[pid][1], rss_mib=table[pid][2])
                     for role, pid in processes.items()}
        children = {role: [pid for pid, info in table.items() if info[0] == processes[role]]
                    for role in ("host", "core")}
        self.pids.update(processes.values())
        self.log("sample", processes=resources, children=children, poll=snapshot["poll"],
                 visible=window["visible"], window_number=window["window_number"],
                 selection=window["workshop"]["selection"],
                 **{k: snapshot[k] for k in ("dropped", "active_timers", "follow_timer", "pet_panels",
                                              "cached_images", "expression_images")})
        assert children == {"host": [processes["core"]], "core": ([processes["dsh"]] if "dsh" in processes else [])}, children
        assert snapshot["pet_panels"] == 1 and snapshot["follow_timer"]
        assert not snapshot["dropped"] and snapshot["poll"]["peak_in_flight"] == 1
        assert (window["width"], window["height"]) == (186, 248)
        assert pet.process.poll() is None

    def idle_until(self, pet, core, fraction):
        deadline = self.started + self.options.seconds * fraction
        while True:
            self.sample(pet, core)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(remaining, self.options.interval))


def measure(opts, args, endpoint, binary, rec):
    core = args.core_state
    _, a = asyncio.run(create(core, "synthetic resident"))
    _, b = asyncio.run(create(core, "synthetic isolated"))
    args.character, args.conversation = a["character_id"], a["conversation_id"]
    catalog = Catalog(args.state / "assets")

    def submit(op, scope=a):
        asyncio.run(send(core, scope, op, op))

    def turn(pet, op):
        gate = endpoint.hold(op)
        submit(op)
        visual(pet, op, "speaking")
        gate.set()
        assert asyncio.run(state(core, a, op, "completed"))["response"]
        return visual(pet, op, "idle")[1]

    with session(args, binary, catalog, opts.output / "first.jsonl") as pet:
        window = pet.window()
        assert window["native_portrait"] and window["visible"]
        rec.started = time.monotonic()
        rec.log("start", seconds=opts.seconds, scale=window["scale"], renderer_pid=pet.process.pid,
                driver_pid=os.getpid(), width=window["width"], height=window["height"])
        with rec.phase("turns_interruption_manual_stop_reduce"):
            idle, _, _, _ = exercise_turns(pet, endpoint, submit, core, a, b)
        rec.idle_until(pet, core, .25)
        with rec.phase("hidden"):
            assert not pet.window("hide", "hide")["visible"]
            rec.idle_until(pet, core, .30)
            after = pet.runtime.sequence
            assert pet.window("restore", "restored")["visible"]
            _, old = visual(pet, "third", "idle", after=after)
        rec.idle_until(pet, core, .40)
        with rec.phase("core_restart"):
            after = pet.runtime.sequence
            status = asyncio.run(request(core, "status"))
            os.kill(status["core_pid"], signal.SIGKILL)
            _, new = visual(pet, "third", "idle", after=after)
            assert new["core_epoch"] != old["core_epoch"] and old["turn_id"] == new["turn_id"]
            asyncio.run(gone(status["core_pid"]))
            asyncio.run(gone(status["dsh_pid"]))
            prior = turn(pet, "after-core")
        rec.idle_until(pet, core, .60)
        rec.log("renderer_restart_begin", pid=pet.process.pid)
        pet.quit()
    with session(args, binary, catalog, opts.output / "second.jsonl") as pet:
        row, new = visual(pet, "after-core", "idle")
        assert row["digest"] == idle and new["generation"] > prior["generation"]
        assert new["turn_id"] == prior["turn_id"]
        rec.log("renderer_restart_end", pid=pet.process.pid)
        turn(pet, "after-renderer")
        rec.idle_until(pet, core, .82)
        with rec.phase("final_turn"):
            turn(pet, "final")
        rec.idle_until(pet, core, 1)
        elapsed = time.monotonic() - rec.started
        assert elapsed >= opts.seconds
        pet.quit()
    rec.log("measurement_end", elapsed_s=elapsed)
    return elapsed


def run(opts):
    os.umask(0o077)
    opts.output.mkdir(mode=0o700)
    metadata = dict(provenance(), driver_pid=os.getpid(), requested_s=opts.seconds, interval_s=opts.interval,
                    started_utc=utc(), status="partial")
    path = opts.output / "summary.json"
    path.write_text(json.dumps(metadata, indent=2))
    assert len(read_workshop("DeepSeek", root=opts.pack)[0]["clips"]) == 7
    with (tempfile.TemporaryDirectory(prefix="a2-res-", dir="/tmp") as temp,
          provider() as endpoint, (opts.output / "progress.jsonl").open("x") as stream):
        root = Path(temp)
        args = parser().parse_args(["--state", temp, "--core-state", str(root / "core"), "--start-host", "dsh"])
        args.node, args.dsh = opts.node, opts.dsh
        args.provider_port, args.probe = endpoint.server_port, True
        # The long-running panel stays clear of short fixtures at the default right edge.
        x = .04 if opts.seconds >= FULL_RESIDENCY_SECONDS else .97
        (root / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": x, "y": .02}}))
        binary = build(args, opts.output / "build")
        rec = Recording(opts, stream)
        with (owned_host(args) as host, patch("run.read_workshop", partial(read_workshop, root=opts.pack)),
              patch("run.read_portrait", partial(read_portrait, root=opts.pack))):
            elapsed = measure(opts, args, endpoint, binary, rec)
            asyncio.run(request(args.core_state, "stop"))
            assert host.wait(timeout=15) == 0
        for pid in rec.pids:
            asyncio.run(gone(pid))
        for name in ("first", "second"):
            rows = [json.loads(line) for line in (opts.output / (name + ".jsonl")).read_text().splitlines()]
            shutdown, = [r for r in rows if r["kind"] == "workshop_shutdown"]
            assert shutdown["timer_count"] == 0 and not shutdown["snapshot"]["active_timers"]
            assert not shutdown["snapshot"]["dropped"] and rows[-1]["returncode"] == 0
        rec.log("clean_exit", host_exit=host.returncode, renderer_exits=[0, 0], remaining_owned_pids=[])
    metadata.update(status="complete" if full_residency(elapsed) else "short", elapsed_s=elapsed, ended_utc=utc())
    path.write_text(json.dumps(metadata, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--node", default=shutil.which("node"))
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--pack", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--seconds", type=int, default=FULL_RESIDENCY_SECONDS)
    cli.add_argument("--interval", type=int, default=5)
    options = cli.parse_args()
    if options.seconds < 60 or not 1 <= options.interval <= 60:
        cli.error("duration must be at least 60 seconds and interval must be 1..60 seconds")
    run(options)
