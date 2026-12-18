"""Verify Core commands against draws in one private, scoped AppKit window."""
import argparse
import asyncio
from contextlib import ExitStack
import json
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import time
from threading import Event
from unittest.mock import patch

from evidence import FULL_RESIDENCY_SECONDS
from base_expression_acceptance import select
from base_expressions import ExpressionPackage
from base_motion_acceptance import rgba, rows
from quick_chat_acceptance import ipc
from static_outfits import StaticPackages
from workshop_acceptance import Catalog, build, domain_state, owned_host, parser, provenance, session
from workshop_follow_acceptance import synthetic_art, visual
from workshop_residency import utc
from aetheria_m0.__main__ import request
from m0.tests.identity_integration import send
from m0.tests.integration import gone
from m0.tests.provider import provider


def arguments(root, opts, endpoint):
    identity = json.loads((opts.seed / "identity.json").read_bytes())
    for folder in ("core", "ui"):
        shutil.copytree(opts.seed / folder, root / folder)
    scope = identity["scope"]
    args = parser().parse_args(["--state", str(root / "ui"), "--core-state", str(root / "core"),
                                "--start-host", "dsh", "--character", scope["character_id"],
                                "--conversation", scope["conversation_id"], "--node", shutil.which("node"),
                                "--dsh", str(opts.dsh), "--provider-port", str(endpoint.server_port)])
    args.probe = True
    # Keep this resident visible independently of short runs at the seed's normal placement.
    (args.state / "window.plist").write_bytes(plistlib.dumps(
        {"top": True, "placement": {"width": 186, "x": .015, "y": .015}}))
    outfit = identity["active"]["ticket"]["outfit_id"]
    ExpressionPackage(StaticPackages(args.state / "static-packages"), outfit).install(opts.sample)
    return args, scope


def observe(pet, op, state, code, after=0):
    draw = pet.wait(lambda r: r["kind"] == "expression_display" and r["entry"]["id"] == code
                    and r["request"].get("operation") == op and r["request"]["semantic_state"] == state, after)
    _, ack = visual(pet, op, state, after=after)
    request = draw["request"]
    assert all(ack[k] == request[k] for k in ("generation", "command_id", "core_epoch", "operation", "turn_id",
                                               "character_id", "conversation_id"))
    assert draw["state"]["expression"]["automatic"] == code and not draw["state"]["expression"]["selected"]
    return draw


def handoff_during_validation(pet):
    """The main run loop must accept a menu choice while Core's real draw check is in flight."""
    entered, release = Event(), Event()

    async def delay_reply(core, method, **fields):
        result = await request(core, method, **fields)
        if method == "workshop_validate" and fields["operation"] == "follow":
            entered.set()
            await asyncio.to_thread(release.wait, 4)
        return result

    with patch("workshop_link.request", delay_reply):
        after = pet.runtime.sequence
        pet.runtime.actions.append("workshop_resume")
        try:
            assert entered.wait(4)
            pet.runtime.actions.append({"static_menu": "outfit/expression/E06"})
            pet.wait(lambda r: r["kind"] == "expression_display" and r["entry"]["id"] == "E06", after, 2.5)
        finally:
            release.set()
    assert pet.window()["static_outfit"]["expression"]["selected"] == "E06"
    assert not any(r["kind"] == "workshop_ack" and "visual_committed" in r["stages"]
                   for r in pet.runtime.recent(after))


def resources(core, pid, services):
    status = ipc(core, "status")
    roles = {status[k + "_pid"]: k for k in ("host", "core", "dsh")}
    roles[pid] = "renderer"
    roles.update({pid: "webkit_" + name for name, pid in services.items()})
    table = [line.split() for line in subprocess.check_output(
        ["ps", "-axo", "pid=,ppid=,pcpu=,rss="], text=True).splitlines()]
    owned = {}
    while True:
        for p, parent, cpu, rss in table:
            if int(p) in roles or int(parent) in owned:
                owned[int(p)] = dict(role=roles.get(int(p), "child"), parent=int(parent),
                                     cpu_pct=float(cpu), rss_kib=int(rss))
        if all(int(parent) not in owned or int(p) in owned for p, parent, *_ in table):
            return owned


def exercise(opts):
    out = opts.output
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    report = dict(build=provenance(), draws=[], samples=0)
    observed_pids = set()
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="sf-") as tmp, ExitStack() as stack:
        root = Path(tmp)
        endpoint = stack.enter_context(provider())
        args, scope = arguments(root, opts, endpoint)
        synthetic_art(stack)
        binary = build(args, root / "build")
        host = stack.enter_context(owned_host(args))
        core = args.core_state
        before, domains = rows(core), domain_state(core)
        trace = out / "renderer.jsonl"
        with session(args, binary, Catalog(args.state / "assets"), trace) as pet:
            first = pet.wait(lambda r: r["kind"] == "outfit_display")
            work = first["state"]["active"]["ticket"]["outfit_id"] == "work"
            neutral = "W01" if work else "E02"
            manual = "E01" if work else "E06"
            baseline = rgba(pet, out / "initial.png")
            start = time.monotonic()
            report.update(started=utc(), window=first["window_number"], pid=pet.process.pid)
            pet.runtime.actions.append("workshop_resume")
            hold = endpoint.hold("blocker")
            thinking = endpoint.hold("follow", before_text=True)
            speaking = endpoint.hold("follow")
            asyncio.run(send(core, scope, "blocker", "blocker"))
            observe(pet, "blocker", "speaking", "E01")
            asyncio.run(send(core, scope, "follow", "follow"))
            for state, code, release in (("attentive", neutral, hold), ("thinking", "E07", thinking),
                                         ("speaking", "E01", speaking), ("idle", neutral, None)):
                draw = observe(pet, "follow", state, code)
                pixels = rgba(pet, out / (state + ".png"))
                assert (pixels == baseline) == (code == neutral)
                report["draws"].append(dict(state=state, code=code, source=draw["entry"]["sha256"],
                                            command=draw["request"]["command_id"], rgba=pixels))
                phase_processes = resources(core, pet.process.pid, {})
                observed_pids.update(phase_processes)
                report["draws"][-1]["processes"] = phase_processes
                if state in ("thinking", "speaking"):
                    stable = pet.window()["static_outfit"]["expression"]
                    time.sleep(3)
                    assert pet.window()["static_outfit"]["expression"] == stable
                    report["draws"][-1]["held_expression"] = stable
                if state == "thinking":
                    select(pet, manual)
                    time.sleep(.8)
                    assert pet.window()["static_outfit"]["expression"]["selected"] == manual
                    if not opts.seconds and not work:
                        handoff_during_validation(pet)
                    after = pet.runtime.sequence
                    pet.runtime.actions.append("workshop_resume")
                    resumed = observe(pet, "follow", state, code, after)
                    assert resumed["request"]["generation"] > draw["request"]["generation"]
                if release:
                    release.set()
            if work:
                held = pet.window()["static_outfit"]["expression"]
                for action in ("open", "stage/work/E07"):
                    pet.window({"manager": action}, "appearance_action")
                deadline = time.monotonic() + 5
                while pet.window()["window_preview"]["shown"] != "E07":
                    assert time.monotonic() < deadline
                pet.window({"manager": "close"}, "appearance_action")
                assert pet.window()["static_outfit"]["expression"] == held
                report["independent_preview"] = "work/E07"
            stable = pet.window()["static_outfit"]["expression"]
            seq = pet.runtime.sequence
            with (out / "samples.jsonl").open("w") as stream:
                while True:
                    w = pet.window()
                    t = pet.trace()
                    assert w["visible"] and not w["occluded"] and w["window_number"] == report["window"]
                    assert w["static_outfit"]["expression"] == stable and not w["static_outfit"]["draw_callback"]
                    assert not w["static_outfit"]["motion"]["generation"] and t["poll"]["peak_in_flight"] == 1
                    assert t["poll"]["receipt_queue"] == 0
                    webkit = next((r["services"] for r in reversed(pet.runtime.recent())
                                   if r["kind"] == "webkit_processes"), {})
                    sample = dict(utc=utc(), elapsed=time.monotonic()-start, window=w, trace=t,
                                  processes=resources(core, pet.process.pid, webkit))
                    observed_pids.update(sample["processes"])
                    print(json.dumps(sample), file=stream, flush=True)
                    report["samples"] += 1
                    remaining = opts.seconds - (time.monotonic() - start)
                    if remaining <= 0:
                        break
                    time.sleep(min(28, remaining))
            report.update(ended=utc(), seconds=time.monotonic()-start)
            relevant = [r for r in map(json.loads, trace.read_text().splitlines()) if r["seq"] > seq]
            assert not any(r["kind"] in ("workshop_ack", "expression_display", "expression_failed") for r in relevant)
            assert not any(r["kind"] == "outfit_visibility" and not r["visible"] and
                           r["seq"] > first["seq"] for r in map(json.loads, trace.read_text().splitlines()))
            assert dict(endpoint.requested) == {"blocker": 1, "follow": 1}
            assert before == rows(core) and domains == domain_state(core)
            pet.quit()
            clean = pet.wait(lambda r: r["kind"] == "outfit_cleanup")["state"]
            assert not any(clean[k] for k in ("loads", "draw_callback", "deadline", "saved_image", "visible_image"))
            shutdown = pet.wait(lambda r: r["kind"] == "workshop_shutdown")
            assert not shutdown["timer_count"] and host.poll() is None
            assert shutdown["poll"]["in_flight"] == shutdown["poll"]["receipt_queue"] == 0
            report.update(binding_rows=before, protected_tables=list(domains), loopback=dict(endpoint.requested),
                          external_requests=0, cleanup=clean, shutdown=shutdown, host_retained=True)
    for pid in sorted(observed_pids):
        asyncio.run(gone(pid))
    report["released_pids"] = sorted(observed_pids)
    report["host_exit"] = host.returncode
    (out / "summary.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    flags = argparse.ArgumentParser(description=__doc__)
    for arg in ("output", "seed", "sample", "dsh"):
        flags.add_argument("--" + arg, required=True, type=Path)
    flags.add_argument("--seconds", choices=(0, FULL_RESIDENCY_SECONDS, 1800), type=int, default=0)
    os.umask(0o077)
    exercise(flags.parse_args())
