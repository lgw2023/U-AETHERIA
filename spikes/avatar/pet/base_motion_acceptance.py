"""Original, single-window checks on an isolated #155 static profile and installed work pack."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from unittest.mock import patch

from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from quick_chat_acceptance import control, inspect, ipc, open_chat
from static_outfit_faults import screenshot
from outfit_link import OutfitLink
from static_outfits import StaticPackages
from work_motion import BASE, WORK, MotionPackage, image_sources
from work_motion_acceptance import record, save, settled


def rows(core):
    with sqlite3.connect((core / "core.sqlite").as_uri() + "?mode=ro", uri=True) as conn:
        return conn.execute("SELECT * FROM pet_outfits ORDER BY character_id, profile_id").fetchall()


def rgba(pet, path):
    screenshot(pet, path)
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-pix_fmt", "rgba", "-f", "rawvideo", "-"])
    return sha256(raw).hexdigest()


def play(pet, outfit="base", event="end", **fields):
    return pet.send({"static_menu": "outfit/play/" + outfit, **fields},
                    lambda row: row["kind"] == outfit + "_motion_" + event)


def end(pet, action, outfit="base"):
    row = pet.send(action, lambda r: r["kind"] == outfit + "_motion_end")
    settled(row)
    assert not row["state"]["motion"]["candidate"] and not row["state"]["motion"]["unique_images"]
    return row


def apply(pet, outfit):
    row = pet.send("outfit/apply/" + outfit, lambda r: r["kind"] == "outfit_display" and r["mode"] == "apply")
    assert row["state"]["active"]["ticket"]["outfit_id"] == outfit
    return row["state"]["active"]


def denied(pet, outfit):
    before = pet.window()["static_outfit"]["motion"]["generation"]
    pet.runtime.actions.append("outfit/play/" + outfit)
    assert pet.window()["static_outfit"]["motion"]["generation"] == before


def run(opt):
    out = opt.output
    out.mkdir(parents=True, exist_ok=False)
    ids = json.loads((opt.seed / "identity.json").read_text())
    results = dict(build=provenance(), cases={})

    def passed(name, data=True):
        results["cases"][name] = data
        save(out / "results.json", results)

    with tempfile.TemporaryDirectory(prefix="qbm-", dir="/tmp") as tmp:
        root = Path(tmp)
        for d in ("core", "ui"):
            shutil.copytree(opt.seed / d, root / d)
        args = parser().parse_args(["--state", str(root / "ui"), "--core-state", str(root / "core"),
                                    "--start-host", "mock", "--character", ids["scope"]["character_id"],
                                    "--conversation", ids["scope"]["conversation_id"]])
        args.probe = True
        binary = build(args, root / "build")
        catalog = Catalog(args.state / "assets")
        static = StaticPackages(args.state / "static-packages")
        pack, legacy = MotionPackage(static, BASE), MotionPackage(static, WORK)
        legacy_file = sha256(legacy.read()).hexdigest()
        assert legacy_file == "4e46e474f14417798ccd36ab5e9c747e821e3944445f27f896c7b1e1be19097c"
        with owned_host(args) as host:
            work_before = rows(args.core_state)
            with session(args, binary, catalog, out / "legacy.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["active"] == ids["active"]
                assert shown["state"]["motion"]["installed_outfits"] == ["work"]
                work_idle = rgba(pet, out / "W01.png")
                denied(pet, "base")
                old = play(pet, "work")
                assert old["run"]["result"] == "completed" and len(old["run"]["frames"]) == 14
                elapsed = old["run"]["end_ms"] - old["run"]["frames"][0]["at_ms"]
                assert 2819 <= elapsed < 2910
                play(pet, "work", "ready")
                end(pet, "outfit/stop/work", "work")
                assert rgba(pet, out / "legacy-stop.png") == work_idle
                old_bytes = legacy.path.read_bytes()
                legacy.path.write_bytes(b"damaged isolated copy")
                assert end(pet, "outfit/play/work", "work")["run"]["result"] == "unavailable"
                legacy.path.write_bytes(old_bytes)
                assert rows(args.core_state) == work_before
                passed("legacy_work", dict(file_sha256=legacy_file, elapsed_ms=elapsed,
                                           before=work_before, after=rows(args.core_state)))
                play(pet, "work", "ready")
                base = apply(pet, "base")
                pet.quit()
            base_before = rows(args.core_state)
            link = OutfitLink(args.core_state, args.character, static)
            try:
                active = link.call("outfit_restore", {"character_id": args.character})["active"]
                fields = dict(character_id=args.character, active=active, outfit_id="base",
                              digest=BASE.digest, sample=str(opt.sample))
                assert not link.call("motion_install", {**fields, "outfit_id": "work"}).get("installed")
                assert not link.call("motion_check", {**fields, "character_id": ids["other"]["character_id"]}).get("valid")
                assert not link.call("motion_check", {**fields, "active": ids["active"]}).get("valid")
                assert link.call("motion_install", fields) == {"installed": True}
            finally:
                link.close()
            receipt = plistlib.loads(pack.read())
            del receipt["images"]
            save(out / "install.json", receipt)
            phases = receipt["spec"]["phases"]
            sources = image_sources(receipt["spec"])
            good = pack.read()
            assert len(sources) == 27 and len(phases) == 32 and len(good) <= BASE.limit
            assert rows(args.core_state) == base_before
            # Re-open an old successful static entry with both packages already installed.
            with session(args, binary, catalog, out / "playback.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["active"] == base and shown["state"]["motion"]["generation"] == 0
                assert set(shown["state"]["motion"]["installed_outfits"]) == {"base", "work"}
                idle = rgba(pet, out / "E02.png")
                denied(pet, "work")
                for label in ("first", "replay"):
                    row = record(pet, opt, label, shown["window_number"], play)
                    r = row["run"]
                    assert r["result"] == "completed" and r["package_digest"] == BASE.digest
                    assert [(f["index"], f["route"]) for f in r["frames"]] == list(enumerate(p["route"] for p in phases))
                    times = [f["at_ms"] for f in r["frames"]] + [r["end_ms"]]
                    holds = [b - a for a, b in zip(times, times[1:])]
                    assert all(p["ms"] - 35 <= h <= p["ms"] + 80 for p, h in zip(phases, holds, strict=True)), holds
                    assert holds[-1] >= 299.5 and 8359 <= times[-1] - times[0] < 8470
                    assert r["request_ms"] <= r["ready_ms"] <= times[0]
                    settled(row)
                    passed(label, dict(run=r, holds_ms=holds, elapsed_ms=times[-1]-times[0]))
                for i in [next(i for i, p in enumerate(phases) if p["route"] == "cycle/" + pose)
                          for pose in ("M02", "B06", "T05")] + [len(phases)-1]:
                    row = play(pet, stop_index=i)
                    settled(row)
                    assert row["run"]["result"] == "interrupted" and row["run"]["frames"][-1]["index"] == i
                    value = rgba(pet, out / f"stop-{i}.png")
                    assert value == idle
                    passed("stop_" + str(i), dict(route=phases[i]["route"], rgba=value, baseline=idle))
                first = play(pet, event="ready")
                hashes = [p["sha256"] for p in phases]
                assert first["first_reference"] == [hashes.index(h) for h in hashes]
                assert first["newly_decoded"] == 26 and first["unique_images"] == 27 and first["phase_refs"] == 32
                passed("image_references", first)
                new = play(pet, event="ready")
                prior = pet.wait(lambda r: r["kind"] == "base_motion_end", first["seq"])
                assert prior["run"]["result"] == "interrupted" and new["generation"] == first["generation"] + 1
                done = pet.wait(lambda r: r["kind"] == "base_motion_end", new["seq"])
                assert done["run"]["result"] == "completed" and done["run"]["frames"][0]["index"] == 0
                passed("restart", [prior["run"]["generation"], done["run"]["generation"]])
                for command, undo in (("still", "still"), ("reduce", "reduce"),
                                      ({"test_reduced": True}, {"test_reduced": False}),
                                      ("hide", "restore"), ("minimize", "restore")):
                    ready = play(pet, event="ready")
                    assert end(pet, command)["run"]["result"] == "interrupted"
                    pet.runtime.actions.append(undo)
                    assert rgba(pet, out / f"interrupt-{ready['generation']}.png") == idle
                    passed(str(command))
                read = MotionPackage.read
                entered = threading.Event()

                def slow(m):
                    entered.set()
                    time.sleep(1)
                    return read(m)

                with patch.object(MotionPackage, "read", slow):
                    pet.runtime.actions.append("outfit/play/base")
                    assert entered.wait(5)
                    row = end(pet, "outfit/stop/base")
                    assert row["run"]["result"] == "interrupted" and not row["run"]["frames"]
                    passed("preparation_cancel", row)
                for fault in ("missing_M01", "missing_M02", "wrong_image", "bad_png", "timing", "dependency", "limit"):
                    broken = plistlib.loads(good)
                    if fault.startswith("missing"):
                        i = next(i for i,s in enumerate(sources) if s["route"] == "cycle/" + fault.split("_")[1])
                        broken["images"].pop(i)
                    elif fault == "wrong_image":
                        broken["images"][1] = broken["images"][2]
                    elif fault == "bad_png":
                        broken["images"][2] = b"broken PNG"
                    elif fault == "timing":
                        broken["spec"]["phases"][-1]["ms"] -= 1
                    elif fault == "dependency":
                        broken["spec"]["dependency"]["mapping_version"] = "other"
                    pack.path.write_bytes(plistlib.dumps(broken, fmt=plistlib.FMT_BINARY))
                    if fault == "limit":
                        with pack.path.open("ab") as f:
                            f.truncate(BASE.limit + 1)
                    row = end(pet, "outfit/play/base")
                    assert row["run"]["result"] == "unavailable" and not row["run"]["frames"]
                    assert rgba(pet, out / (fault + ".png")) == idle and rows(args.core_state) == base_before
                    pack.path.write_bytes(good)
                    passed(fault, row["state"]["motion"])
                ready = play(pet, event="ready")
                replacement = root / "replacement"
                replacement.write_bytes(good)
                replacement.replace(pack.path)
                lost = pet.wait(lambda r: r["kind"] == "base_motion_end", ready["seq"])
                assert lost["run"]["result"] == "interrupted" and rgba(pet, out / "replacement.png") == idle
                passed("resource_replaced")
                ready = play(pet, event="ready")
                ipc(args.core_state, "outfit_open", character_id=args.character, profile_id="desktop-pet")
                lost = pet.wait(lambda r: r["kind"] == "base_motion_end", ready["seq"])
                assert lost["run"]["result"] == "interrupted" and rgba(pet, out / "lost.png") == idle
                pet.send("outfit/restore", lambda r: r["kind"] == "outfit_display")
                passed("lease_lost")
                play(pet, event="ready")
                preview = pet.send("outfit/preview/work", lambda r: r["kind"] == "outfit_display")
                assert preview["state"]["preview"] == "work"
                denied(pet, "base")
                pet.runtime.actions.append("outfit/cancel")
                assert rgba(pet, out / "cancel-preview.png") == idle
                passed("preview_cancel")
                rounds = []
                for _ in range(4):
                    play(pet, event="ready")
                    peak = pet.window()["static_outfit"]["motion"]
                    assert peak["frames"] == 32 and peak["unique_images"] == 27 and peak["timers"] == 1
                    pid = str(pet.process.pid)
                    live = int(subprocess.check_output(["ps", "-o", "rss=", "-p", pid]))
                    stopped = end(pet, "outfit/stop/base")["state"]["motion"]
                    time.sleep(.25)
                    rounds.append(dict(live=peak, stopped=stopped, play_rss_kib=live,
                                       stop_rss_kib=int(subprocess.check_output(["ps", "-o", "rss=", "-p", pid]))))
                passed("resources", rounds)
                assert base_before == rows(args.core_state)
                passed("unchanged_base_binding", dict(before=base_before, after=rows(args.core_state)))
                for current, other, target in [("base", "work", work_idle), ("work", "base", idle)]:
                    ready = play(pet, current, "ready")
                    next_active = apply(pet, other)
                    lost = pet.wait(lambda r: r["kind"] == current + "_motion_end", ready["seq"])
                    assert lost["run"]["result"] == "interrupted" and lost["run"]["generation"] == ready["generation"]
                    time.sleep(8.45 if current == "base" else 2.9)
                    assert rgba(pet, out / f"{current}-to-{other}.png") == target
                    ends = [r for r in pet.runtime.recent(ready["seq"]) if r["kind"] == current + "_motion_end"]
                    assert len(ends) == 1 and pet.window()["static_outfit"]["active"] == next_active
                    passed(current + "_to_" + other, dict(generation=ready["generation"], rgba=target))
                active = pet.window()["static_outfit"]["active"]
                generation = pet.window()["static_outfit"]["motion"]["generation"]
                ticket = active["ticket"]
                lease = {k: ticket[k] for k in ("character_id", "profile_id", "core_epoch", "lease")}
                pending = ipc(args.core_state, "outfit_begin", **lease, **WORK.descriptor()["dependency"])["ticket"]
                denied(pet, "base")
                ipc(args.core_state, "outfit_cancel", **pending)
                assert pet.window()["static_outfit"]["active"] == active
                passed("core_pending_denied", generation)
                open_chat(pet)
                control(pet, "character", id=ids["other"]["character_id"])
                inspect(pet, lambda r: not r["busy"])
                control(pet, "conversation", id=ids["other"]["conversation_id"])
                ready = play(pet, event="ready")
                control(pet, "bind")
                inspect(pet, lambda r: r["scope"] == ids["other"])
                assert not pet.window()["static_outfit"]["visible_image"]
                lost = pet.wait(lambda r: r["kind"] == "base_motion_end", ready["seq"])
                assert lost["run"]["result"] == "interrupted"
                passed("role_change")
                pet.quit()
                cleanup = pet.wait(lambda r: r["kind"] == "outfit_cleanup")
                settled(cleanup)
                assert not cleanup["state"]["loads"] and not cleanup["state"]["saved_image"]
                assert host.poll() is None
                passed("cleanup_host_alive", cleanup)
            with session(args, binary, catalog, out / "reopen.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["motion"]["generation"] == 0 and rgba(pet, out / "reopened.png") == idle
                ready = play(pet, event="ready")
                pet.quit()
                lost = pet.wait(lambda r: r["kind"] == "base_motion_end", ready["seq"])
                settled(lost)
                assert lost["run"]["result"] == "interrupted" and host.poll() is None
            with session(args, binary, catalog, out / "after-active-quit.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["motion"]["generation"] == 0 and rgba(pet, out / "after-active-quit.png") == idle
                pet.quit()
            assert sha256(legacy.read()).hexdigest() == legacy_file
        assert host.poll() is not None and pet.process.poll() == 0
        passed("reopen_and_process_exit")
        if opt.save_seed:
            opt.save_seed.mkdir()
            for d in ("core", "ui"):
                shutil.copytree(root / d, opt.save_seed / d)
            save(opt.save_seed / "identity.json", {**ids, "active":shown["state"]["active"]})


if __name__ == "__main__":
    flags = argparse.ArgumentParser(description=__doc__)
    for key in ("seed", "sample", "recorder", "output"):
        flags.add_argument("--" + key, type=Path, required=True)
    flags.add_argument("--save-seed", type=Path)
    os.umask(0o077)
    run(flags.parse_args())
