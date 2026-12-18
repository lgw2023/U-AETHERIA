"""Original-window round trips and optional uninterrupted residency with a real mock-adapter Core."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from evidence import FULL_RESIDENCY_SECONDS
from pet_window import Catalog, Runtime, build, owned_host, parser, renderer
from metrics import processes
from static_outfits import StaticPackages
from outfit_link import OutfitLink
from aetheria_m0.__main__ import request
from aetheria_m0.outfits import PROFILE, package
from m0.tests.identity_integration import create
from m0.tests.integration import gone
from residency import until
from workshop_acceptance import provenance


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def exercise(options):
    output = options.output
    output.mkdir(parents=True, exist_ok=False)
    save(output / "build.json", provenance())
    with tempfile.TemporaryDirectory(prefix="qbr-", dir="/tmp") as tmp:
        root = Path(tmp)
        args = parser().parse_args(["--state", str(root / "ui"), "--core-state", str(root / "core"),
                                    "--start-host", "mock", "--sample-interval", "15"])
        args.probe = True
        args.state.mkdir(mode=0o700)
        (args.state / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"x": 0.64, "y": 0.02, "width": 186}}))
        packages = StaticPackages(args.state / "static-packages")
        ledger = {key: packages.install(key, getattr(options,key)) for key in ("base","work")}
        save(output / "install.json", ledger)
        binary = build(args, root / "build")
        with owned_host(args), (output / "events.jsonl").open("x") as stream:
            identity, scope = asyncio.run(create(args.core_state, "栖光静态绑定隔离资料"))
            args.character, args.conversation = scope["character_id"], scope["conversation_id"]
            def binding():
                return asyncio.run(request(args.core_state, "outfit_state",
                                           character_id=args.character, profile_id=PROFILE))["active"]
            runtime = Runtime(args, stream)
            health = runtime.health()
            with renderer(args, runtime, binary, Catalog(args.state / "assets")) as proc:
                def see(kind, seq, **fields):
                    return asyncio.run(until(runtime, proc, lambda r: r["seq"] > seq and
                        r["kind"] == kind and all(r.get(k) == v for k,v in fields.items())))
                def action(command, kind, **fields):
                    seq = runtime.sequence
                    runtime.actions.append(command)
                    return see(kind, seq, **fields)
                def change(outfit, label):
                    previous = binding()
                    preview = action({"static_menu": "outfit/preview/" + outfit}, "outfit_display", mode="preview")
                    assert preview["sha256"] == package(outfit)["digest"] and binding() == previous
                    seq = runtime.sequence
                    # Observe the actual window and Core between draw and transaction.
                    # Forward the original, unmodified renderer request.
                    forward = OutfitLink.ipc
                    before_frame = output / (label + "-before-commit.png")
                    def observe(link, method, fields):
                        if method == "outfit_frame":
                            row = next(r for r in runtime.recent(seq) if r["kind"] == "outfit_first_frame")
                            assert fields == row["ticket"] and row["pid"] == proc.pid
                            assert row["window_number"] > 0 and binding() == previous
                            subprocess.run(["screencapture", "-x", "-o", "-l", str(row["window_number"]),
                                            str(before_frame)], check=True)
                        return forward(link, method, fields)
                    with patch.object(OutfitLink, "ipc", observe):
                        shown = action({"static_menu": "outfit/apply/" + outfit}, "outfit_display", mode="apply")
                    committed = binding()
                    first = see("outfit_first_frame", seq)
                    assert shown["sha256"] == first["sha256"] == committed["ticket"]["digest"] == preview["sha256"]
                    assert first["ticket"] == committed["ticket"] == shown["state"]["active"]["ticket"]
                    assert first["previous"] == (previous or {}) and committed["ticket"]["character_id"] == args.character
                    assert shown["pid"] == proc.pid and shown["window_number"] > 0
                    subprocess.run(["screencapture","-x","-o","-l",str(shown["window_number"]),
                                    str(output / (label + ".png"))], check=True)
                    assert before_frame.read_bytes() == (output / (label + ".png")).read_bytes()
                    save(output / (label + ".json"), dict(previous=previous, frame=first, active=committed, shown=shown))
                see("stage", 0, stage="panel_ready")
                change("base", "01-E02")
                change("work", "02-W01")
                change("base", "03-E02")
                started = time.monotonic()
                start_wall = time.time()
                helper_pids = set()
                cursor = runtime.sequence
                switches = iter([(600,"work"),(1200,"base")])
                upcoming = next(switches, None)
                pids = {k:v for k,v in health.items() if k.endswith("_pid") and v}
                pids["renderer_pid"] = proc.pid
                while options.resident:
                    row = action("inspect","window",event="inspect")
                    assert row["visible"] and row["on_space"] and not row["occluded"]
                    metrics = row["static_outfit"]
                    assert metrics["visible_image"] and metrics["saved_image"] and not metrics["candidate"]
                    elapsed = time.monotonic() - started
                    recent = runtime.recent(cursor)
                    cursor = row["seq"]
                    assert not any(r["kind"] == "outfit_visibility" and not r["visible"] for r in recent)
                    helpers = next((r["services"] for r in reversed(runtime.recent())
                                    if r["kind"] == "webkit_processes"), {})
                    helper_pids.update(helpers.values())
                    table = processes()
                    runtime.record(dict(kind="residency_sample", elapsed_s=elapsed, state=metrics,
                                        helpers={k:[pid,*table[pid][:2]] for k,pid in helpers.items() if pid in table},
                                        processes={k:[pid,*table[pid][:2]] for k,pid in pids.items()}))
                    if elapsed >= FULL_RESIDENCY_SECONDS: break
                    if upcoming and elapsed >= upcoming[0]:
                        change(upcoming[1], "resident-" + str(upcoming[0]))
                        upcoming = next(switches, None)
                    time.sleep(min(28, max(0, FULL_RESIDENCY_SECONDS-elapsed)))
                duration = time.monotonic() - started
                end_wall = time.time()
                cleanup = action("quit","outfit_cleanup")["state"]
                assert not any(cleanup[k] for k in ("candidate","saved_image","visible_image","draw_callback","deadline","loads"))
                proc.wait(timeout=10)
            assert binding()["ticket"]["outfit_id"] == "base"
            assert asyncio.run(request(args.core_state, "character_get", character_id=args.character)) == identity
        observed = set(pids.values()) | helper_pids
        for pid in observed:
            asyncio.run(gone(pid))
        remaining = observed & processes().keys()
        assert not remaining, remaining
        save(output / "summary.json", dict(character_id=args.character, start=start_wall, end=end_wall,
             duration_s=duration, pids=pids, helper_pids=sorted(helper_pids), remaining_pids=list(remaining), cleanup=cleanup))


if __name__ == "__main__":
    flags = argparse.ArgumentParser(description=__doc__)
    for key in ("base","work","output"):
        flags.add_argument("--" + key, type=Path, required=True)
    flags.add_argument("--resident", action="store_true")
    os.umask(0o077)
    exercise(flags.parse_args())
