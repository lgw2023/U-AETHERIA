"""Run original PetWindow motion against a copy of a previously confirmed static W01 profile."""

from hashlib import sha256
import argparse
import json
import os
from pathlib import Path
import plistlib
import select
import shutil
import signal
import sqlite3
import subprocess
import tempfile
from unittest.mock import patch

from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from static_outfit_faults import screenshot
from quick_chat_acceptance import control, inspect, ipc, open_chat
from static_outfits import StaticPackages
from work_motion import MotionPackage, WORK
from pet.qiguang_joined_work_sample import POSES, DURATIONS


def save(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def record(pet, options, label, window, playback=None):
    proc = subprocess.Popen(
        [options.recorder, str(pet.process.pid), str(window), options.output / (label + ".mp4")],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert select.select([proc.stdout], [], [], 10)[0] and proc.stdout.readline().strip() == "recording"
        end = (playback or play)(pet)
    finally:
        proc.communicate("\n", timeout=12)
    assert proc.returncode == 0
    return end


def play(pet, **fields):
    return pet.send({"static_menu": "outfit/play/work", **fields}, lambda r: r["kind"] == "work_motion_end")


def start(pet):
    return pet.send({"static_menu": "outfit/play/work"}, lambda r: r["kind"] == "work_motion_ready")


def settled(row):
    state = row["state"]["motion"]
    assert not any(state[k] for k in ("loading", "timers", "frames", "callback")), state


def run(opt):
    out = opt.output
    out.mkdir(parents=True, exist_ok=False)
    ids = json.loads((opt.seed / "identity.json").read_text())
    results = dict(build=provenance(), cases={})

    def passed(name, value=True):
        results["cases"][name] = value
        save(out / "results.json", results)

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="qpm-") as tmp:
        root = Path(tmp)
        for folder in ("ui", "core"):
            shutil.copytree(opt.seed / folder, root / folder)
        args = parser().parse_args(
            [
                "--state",
                str(root / "ui"),
                "--core-state",
                str(root / "core"),
                "--start-host",
                "mock",
                "--sample-interval",
                "1",
            ]
        )
        args.probe = True
        args.character = ids["scope"]["character_id"]
        args.conversation = ids["scope"]["conversation_id"]
        binary = build(args, root / "build")
        catalog = Catalog(args.state / "assets")
        motion = MotionPackage(StaticPackages(args.state / "static-packages"), WORK)

        def db():
            with sqlite3.connect(f"{(args.core_state / 'core.sqlite').as_uri()}?mode=ro", uri=True) as conn:
                return conn.execute("SELECT * FROM pet_outfits ORDER BY character_id,profile_id").fetchall()

        with owned_host(args) as host:
            before = db()
            with session(args, binary, catalog, out / "absence.jsonl") as pet:
                recovered = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert (
                    recovered["state"]["active"] == ids["active"]
                    and not recovered["state"]["motion"]["installed"]
                )
                pet.runtime.actions.append("outfit/play/work")
                assert pet.window()["static_outfit"]["motion"]["generation"] == 0
                pet.quit()
            passed("legacy_without_motion", ids["active"])
            receipt = motion.install(opt.sample)
            save(out / "install.json", receipt)
            original = motion.read()
            damaged = root / "damaged" / "sample.json"
            shutil.copytree(opt.sample.parent, damaged.parent)
            manifest = json.loads(damaged.read_bytes())
            (damaged.parent / manifest["assets"]["work/WP05"]["path"]).unlink()
            try:
                motion.install(damaged)
            except ValueError as exc:
                passed(
                    "failed_import_preserves_installed",
                    dict(reason=str(exc), sha256=sha256(original).hexdigest()),
                )
            else:
                raise AssertionError("incomplete import succeeded")
            assert motion.read() == original and db() == before
            del original
            with session(args, binary, catalog, out / "playback.jsonl") as pet:
                pet.wait(lambda r: r["kind"] == "outfit_display")
                baseline = screenshot(pet, out / "baseline.png")
                window = pet.window()["window_number"]
                for label in ("first", "replay"):
                    row = record(pet, opt, label, window)
                    run = row["run"]
                    assert run["result"] == "completed" and [f["route"] for f in run["frames"]] == [
                        "work/" + p for p in POSES
                    ]
                    times = [f["at_ms"] for f in run["frames"]] + [run["end_ms"]]
                    holds = [b - a for a, b in zip(times, times[1:])]
                    assert all(d - 30 <= t <= d + 80 for d, t in zip(DURATIONS, holds, strict=True)), holds
                    assert holds[-1] >= 359 and 2819 <= times[-1] - times[0] <= 2890
                    assert run["request_ms"] <= run["ready_ms"] <= times[0]
                    settled(row)
                    passed(label, dict(run=run, holds_ms=holds, elapsed_ms=times[-1] - times[0]))
                for pose in ("WP01", "WP03", "WP08", "W01"):
                    row = play(pet, stop_route="work/" + pose)
                    assert (
                        row["run"]["result"] == "interrupted"
                        and row["run"]["frames"][-1]["route"] == "work/" + pose
                    )
                    settled(row)
                    assert screenshot(pet, out / ("stop-" + pose + ".png")) == baseline
                    passed("stop_" + pose, row["run"])
                start(pet)
                peak = pet.window()["static_outfit"]["motion"]
                assert peak["frames"] == 14 and peak["callback"] and peak["timers"] == 1
                stopped = pet.send("outfit/stop", lambda r: r["kind"] == "work_motion_end")
                settled(stopped)
                passed("action_resources", dict(peak=peak, stopped=stopped["state"]["motion"]))
                old = start(pet)
                new = start(pet)
                assert new["generation"] == old["generation"] + 1
                cancelled = pet.wait(
                    lambda r: (
                        r["kind"] == "work_motion_end" and r["run"]["generation"] == old["generation"]
                    ),
                    old["seq"],
                )
                assert cancelled["run"]["result"] == "interrupted"
                done = pet.wait(lambda r: r["kind"] == "work_motion_end", new["seq"])
                assert (
                    done["run"]["generation"] == new["generation"] and done["run"]["result"] == "completed"
                )
                passed("restart_from_first", [cancelled["run"], done["run"]])
                for command, undo in [
                    ("still", "still"),
                    ("reduce", "reduce"),
                    ({"test_reduced": True}, {"test_reduced": False}),
                    ("hide", "restore"),
                    ("minimize", "restore"),
                    ("close", "restore"),
                ]:
                    start(pet)
                    row = pet.send(command, lambda r: r["kind"] == "work_motion_end")
                    assert row["run"]["result"] == "interrupted"
                    settled(row)
                    pet.runtime.actions.append(undo)
                    assert screenshot(pet, out / ("lifecycle-" + str(row["seq"]) + ".png")) == baseline
                    passed("interrupt_" + str(command), row["run"]["generation"])
                # Corrupt only the isolated installation. The known-good file is restored for each case.
                good = motion.path.read_bytes()
                for fault in ("missing", "hash", "png", "timing", "dependency", "native_decode"):
                    broken = plistlib.loads(good)
                    if fault in ("hash", "png", "native_decode"):
                        broken["images"][2] = b"broken PNG"
                    elif fault == "timing":
                        broken["spec"]["phases"][3]["ms"] -= 1
                    elif fault == "dependency":
                        broken["spec"]["dependency"]["mapping_version"] = "other"
                    if fault == "missing":
                        motion.path.unlink()
                    else:
                        motion.path.write_bytes(plistlib.dumps(broken, fmt=plistlib.FMT_BINARY))
                    if fault == "native_decode":
                        broken["spec"]["phases"][2]["sha256"] = sha256(b"broken PNG").hexdigest()
                        with patch.object(
                            MotionPackage, "read", return_value=plistlib.dumps(broken, fmt=plistlib.FMT_BINARY)
                        ):
                            row = pet.send("outfit/play/work", lambda r: r["kind"] == "work_motion_end")
                    else:
                        row = pet.send("outfit/play/work", lambda r: r["kind"] == "work_motion_end")
                    assert row["run"]["result"] == "unavailable" and not row["run"]["frames"]
                    motion.path.write_bytes(good)
                    assert db() == before and screenshot(pet, out / ("fault-" + fault + ".png")) == baseline
                    passed("fault_" + fault)
                assert db() == before
                passed("unchanged_binding", dict(before=before, after=db()))
                start(pet)
                preview = pet.send("outfit/preview/base", lambda r: r["kind"] == "outfit_display")
                assert preview["state"]["preview"] == "base" and db() == before
                pet.runtime.actions.append("outfit/cancel")
                assert screenshot(pet, out / "cancel-preview.png") == baseline
                passed("preview_cancel")
                start(pet)
                failed = pet.send("outfit/faildraw/base", lambda r: r["kind"] == "outfit_failed")
                settled(failed)
                assert db()[0][3] == before[0][3] and screenshot(pet, out / "failed-switch.png") == baseline
                passed("failed_switch_restores_static")
                ready = start(pet)
                ipc(args.core_state, "outfit_open", character_id=args.character, profile_id="desktop-pet")
                lost = pet.wait(lambda r: r["kind"] == "work_motion_end", ready["seq"])
                settled(lost)
                assert lost["run"]["result"] == "interrupted" and db()[0][3] == before[0][3]
                assert screenshot(pet, out / "lease-lost.png") == baseline
                pet.send("outfit/restore", lambda r: r["kind"] == "outfit_display")
                passed("retired_lease")
                start(pet)
                base = pet.send("outfit/apply/base", lambda r: r["kind"] == "outfit_display")
                assert (
                    base["state"]["active"]["ticket"]["outfit_id"] == "base"
                    and not base["state"]["motion"]["timers"]
                )
                pet.send("outfit/apply/work", lambda r: r["kind"] == "outfit_display")
                saved = db()
                passed("apply_base_then_work")
                # Select the other real role in QuickChat, then bind during a play.
                open_chat(pet)
                control(pet, "character", id=ids["other"]["character_id"])
                inspect(pet, lambda r: not r["busy"])
                control(pet, "conversation", id=ids["other"]["conversation_id"])
                start(pet)
                control(pet, "bind")
                inspect(pet, lambda r: r["scope"] == ids["other"])
                assert not pet.window()["static_outfit"]["visible_image"] and saved == db()
                passed("character_switch")
                control(pet, "character", id=args.character)
                inspect(pet, lambda r: not r["busy"])
                control(pet, "conversation", id=args.conversation)
                control(pet, "bind")
                inspect(pet, lambda r: r["scope"] == ids["scope"])
                control(pet, "close")
                start(pet)
                core_pid = ipc(args.core_state, "status")["core_pid"]
                os.kill(core_pid, signal.SIGKILL)
                restored = pet.wait(
                    lambda r: r["kind"] == "outfit_display" and r["mode"] == "restore", pet.runtime.sequence
                )
                assert restored["state"]["active"]["ticket"]["outfit_id"] == "work" and saved == db()
                passed("core_restart")
                start(pet)
                pet.process.kill()
                pet.process.wait(timeout=5)
            assert host.poll() is None
            with session(args, binary, catalog, out / "reopened.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["motion"]["generation"] == 0 and saved == db()
                assert screenshot(pet, out / "reopened.png") == baseline
                pet.quit()
            assert host.poll() is None
            passed("renderer_reopen_and_external_host")
        with owned_host(args):
            with session(args, binary, catalog, out / "host-reopen.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["motion"]["generation"] == 0 and saved == db()
                pet.quit()
                cleanup = pet.wait(lambda r: r["kind"] == "outfit_cleanup")
                settled(cleanup)
                assert not cleanup["state"]["loads"] and not cleanup["state"]["saved_image"]
                passed("host_reopen_and_cleanup", cleanup["state"])


if __name__ == "__main__":
    flags = argparse.ArgumentParser(description=__doc__)
    for key in ("seed", "sample", "recorder", "output"):
        flags.add_argument("--" + key, type=Path, required=True)
    os.umask(0o077)
    run(flags.parse_args())
