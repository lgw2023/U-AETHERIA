"""Exercise the app-owned window against a private copy of the dual-installed R01 seed."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import tempfile
import threading
import time
from unittest.mock import patch

from aetheria_m0.outfits import PROFILE, package
from base_expressions import DIGEST, ExpressionPackage
from base_motion_acceptance import apply, end, play, rgba, rows
from outfit_link import OutfitLink
from quick_chat_acceptance import control, inspect, ipc, open_chat
from static_outfit_faults import hold_load
from static_outfits import StaticPackages
from work_motion import MotionPackage
from work_motion_acceptance import save
from workshop_acceptance import Catalog, build, domain_state, owned_host, parser, provenance, session


@contextmanager
def slow_read(cls, method):
    original = getattr(cls, method)
    entered, release = threading.Event(), threading.Event()

    def slow(*args):
        entered.set()
        release.wait(3.5)
        return original(*args)

    with patch.object(cls, method, slow):
        try:
            yield entered, release
        finally:
            release.set()


def select(pet, code, **fixture):
    return pet.send(dict(static_menu="outfit/expression/" + code, **fixture),
                    lambda r: r["kind"] == "expression_display" and r["entry"]["id"] == code)


def run(options):
    out = options.output
    out.mkdir(parents=True, exist_ok=False)
    ids = json.loads((options.seed / "identity.json").read_text())
    report = dict(build=provenance(), pairs=[], cases={})
    manifest = json.loads(options.sample.read_bytes())

    def record(key, data=True):
        report["cases"][key] = data
        save(out / "results.json", report)

    with tempfile.TemporaryDirectory(dir="/tmp", prefix="qex-") as temp:
        root = Path(temp)
        for folder in ("core", "ui"):
            shutil.copytree(options.seed / folder, root / folder)
        args = parser().parse_args(["--state", str(root / "ui"), "--core-state", str(root / "core"),
                                    "--start-host", "mock", "--character", ids["scope"]["character_id"],
                                    "--conversation", ids["scope"]["conversation_id"]])
        args.probe = True
        binary = build(args, root / "build")
        catalog = Catalog(args.state / "assets")
        static = StaticPackages(args.state / "static-packages")
        pack = ExpressionPackage(static)
        with owned_host(args) as host:
            before = rows(args.core_state)
            domains = domain_state(args.core_state)
            link = OutfitLink(args.core_state, args.character, static)
            try:
                restored = link.call("outfit_restore", dict(character_id=args.character))
                fields = dict(character_id=args.character, digest=DIGEST, **restored)
                assert link.call("expression_install", dict(**fields, sample=str(options.sample))) == {"installed": True}
                installed = pack.path.read_bytes()
                record("install", dict(spec=pack.spec, bytes=len(installed), sha256=sha256(installed).hexdigest()))
                for entry in pack.spec["entries"]:
                    assert pack.image(entry["id"]) == (options.sample.parent / manifest["assets"][entry["route"]]["path"]).read_bytes()
                bad = root / "bad"
                shutil.copytree(options.sample.parent, bad)
                png = bad / manifest["assets"]["full/E07"]["path"]
                good = png.read_bytes()
                for fault, data in [("missing", None), ("bad_png", b"broken"),
                                    ("wrong_digest", pack.image("E04")),
                                    ("half", (bad / manifest["assets"]["half/E07"]["path"]).read_bytes())]:
                    if data is None:
                        png.unlink()
                    else:
                        png.write_bytes(data)
                    fail = link.call("expression_install", dict(**fields, sample=str(bad / "sample.json")))
                    assert fail.get("error") and pack.path.read_bytes() == installed
                    record("install_" + fault, fail)
                png.write_bytes(good)
                with patch.object(static, "read", return_value=b"other neutral"):
                    assert link.call("expression_install", dict(**fields, sample=str(options.sample))).get("error")
                assert pack.path.read_bytes() == installed and rows(args.core_state) == before
                record("install_dependency_and_binding", before)
            finally:
                link.close()
            with session(args, binary, catalog, out / "expressions.jsonl") as pet:
                shown = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert shown["state"]["active"] == ids["active"]
                base = rgba(pet, out / "baseline.png")
                hashes = {}
                for index, code in enumerate("02 01 06 01 02 07 02 03 08 03 04 05 02".split()):
                    code = "E" + code
                    row = select(pet, code)
                    state = row["state"]["expression"]
                    assert state["selected"] == ("" if code == "E02" else code)
                    assert not state["loading"] and not state["candidate"]
                    entry = row["entry"]
                    assert entry["sha256"] == manifest["assets"]["full/" + code]["sha256"]
                    image = f"{index:02}-{code}.png"
                    pixels = rgba(pet, out / image)
                    if code == "E02":
                        assert pixels == base
                    assert hashes.setdefault(code, pixels) == pixels
                    report["pairs"].append(dict(image=image, rgba=pixels, draw=row, window=pet.window()))
                assert len(set(hashes.values())) == 8
                record("round_trip", hashes)

                def snapshot():
                    return pet.window()["static_outfit"]

                def check(code):
                    state = snapshot()
                    assert state["expression"]["selected"] == ("" if code == "E02" else code), state
                    assert not state["expression"]["candidate"] and not state["motion"]["timers"]
                    assert not state["draw_callback"] and not state["deadline"] and not state["loads"]
                    assert state["expression"]["live_decoded_images"] == (0 if code == "E02" else 1)
                    return state

                select(pet, "E01")
                initial = check("E01")
                time.sleep(5)
                assert check("E01") == initial
                record("five_second_hold", initial)
                counts = []
                for code in ("E06", "E03", "E07", "E08", "E05", "E01"):
                    select(pet, code)
                    counts.append(check(code)["expression"]["live_decoded_images"])
                record("temporary_source_counts", counts)
                with slow_read(ExpressionPackage, "image") as (entered, release):
                    seq = pet.runtime.sequence
                    pet.runtime.actions.append("outfit/expression/E04")
                    assert entered.wait(4)
                    loading = snapshot()
                    assert loading["expression"]["candidate"] == "E04" and loading["expression"]["selected"] == "E01"
                    burst = ["E08", "E07", "E03", "E05"] * 8
                    batched = pet.window({"expression_sequence": burst}, "expression_sequence")["static_outfit"]
                    assert batched["loads"] == 1 and batched["expression"]["candidate"] == "E05"
                    assert batched["expression"]["live_decoded_images"] == 1
                    record("32_choices_during_blocked_load", batched)
                    release.set()
                    pet.wait(lambda r: r["kind"] == "expression_display" and r["entry"]["id"] == "E05",
                             seq)
                assert not any(r["kind"] == "expression_display" and r["entry"]["id"] == "E04"
                               for r in pet.runtime.recent(seq))
                record("slow_load_superseded", check("E05"))
                seq = pet.runtime.sequence
                pet.runtime.actions.append(dict(static_menu="outfit/expression/E04", expression_draw="late"))
                staged = snapshot()["expression"]
                assert staged["selected"] == "E05" and staged["candidate"] == "E04"
                select(pet, "E06")
                time.sleep(2.1)
                assert not any(r["kind"] == "expression_display" and r["entry"]["id"] == "E04" for r in pet.runtime.recent(seq))
                record("late_draw", check("E06"))
                pet.send(dict(static_menu="outfit/expression/E01", expression_draw="fail"), lambda r: r["kind"] == "expression_failed")
                assert rgba(pet, out / "failed-draw.png") == hashes["E06"]
                for fault in ("missing", "wrong_digest", "bad_png", "half", "dependency"):
                    broken = plistlib.loads(installed)
                    if fault == "missing":
                        del broken["images"]["E04"]
                    elif fault == "dependency":
                        broken["spec"]["dependency"] = package("work")
                    elif fault == "half":
                        broken["images"]["E04"] = (options.sample.parent / manifest["assets"]["half/E04"]["path"]).read_bytes()
                    else:
                        broken["images"]["E04"] = b"bad PNG" if fault == "bad_png" else pack.image("E01")
                    pack.path.write_bytes(plistlib.dumps(broken, fmt=plistlib.FMT_BINARY))
                    pet.send("outfit/expression/E04", lambda r: r["kind"] == "expression_failed")
                    assert rgba(pet, out / ("failed-" + fault + ".png")) == hashes["E06"]
                    pack.path.write_bytes(installed)
                    record("display_" + fault, check("E06"))
                with patch.object(ExpressionPackage, "image", return_value=b"invalid native input"):
                    pet.send("outfit/expression/E04", lambda r: r["kind"] == "expression_failed")
                pet.runtime.actions.extend(["outfit/expression/E99", "outfit/stop"])
                check("E06")
                for finish in ("natural", "stop"):
                    select(pet, "E06")
                    if finish == "natural":
                        done = play(pet)
                        assert done["run"]["result"] == "completed" and len(done["run"]["frames"]) == 32
                    else:
                        play(pet, event="ready")
                        done = end(pet, "outfit/stop")
                    assert rgba(pet, out / (finish + ".png")) == base
                    record("base_" + finish, done)
                play(pet, event="ready")
                select(pet, "E03")
                time.sleep(8.5)
                assert rgba(pet, out / "after-motion-deadline.png") == hashes["E03"]
                record("after_motion_deadline", check("E03"))
                with slow_read(ExpressionPackage, "image") as (entered, release):
                    pet.runtime.actions.append("outfit/expression/E04")
                    assert entered.wait(4)
                    seq = pet.runtime.sequence
                    pet.runtime.actions.append("outfit/play/base")
                    assert snapshot()["motion"]["loading"]
                    release.set()
                    pet.wait(lambda r: r["kind"] == "base_motion_ready", seq)
                    end(pet, "outfit/stop")
                with slow_read(MotionPackage, "read") as (entered, release):
                    pet.runtime.actions.append("outfit/play/base")
                    assert entered.wait(4)
                    select(pet, "E03")
                    release.set()
                record("preparation_handoffs", check("E03"))
                play(pet, event="ready")
                with patch.object(ExpressionPackage, "image", return_value=b"unavailable"):
                    pet.send("outfit/expression/E03", lambda r: r["kind"] == "expression_failed")
                assert rgba(pet, out / "motion-to-failed-expression.png") == base
                select(pet, "E06")
                with patch.object(MotionPackage, "read", side_effect=ValueError("isolated damaged motion")):
                    assert end(pet, "outfit/play/base")["run"]["result"] == "unavailable"
                assert rgba(pet, out / "motion-failed.png") == base
                play(pet, event="ready")
                pet.send("outfit/neutral", lambda r: r["kind"] == "expression_display")
                check("E02")
                for action, event in [("still", "still"), ("reduce", "reduce"), ({"test_reduced": True}, "fixture_preferences")]:
                    row = pet.window(action, event)
                    select(pet, "E07")
                    select(pet, "E04")
                    pet.runtime.actions.append("outfit/play/base")
                    record(str(action), dict(settings=row, state=check("E04")))
                    pet.window(action if isinstance(action, str) else {"test_reduced": False}, event)
                with slow_read(ExpressionPackage, "image") as (entered, release):
                    pet.runtime.actions.append("outfit/expression/E03")
                    assert entered.wait(4)
                    pet.window("hide", "hide")
                    release.set()
                    pet.window("restore", "restored")
                    check("E02")
                for action, event in [("hide", "hide"), ("minimize", "miniaturized")]:
                    select(pet, "E06")
                    pet.window(action, event)
                    pet.window("restore", "restored")
                    assert rgba(pet, out / (action + ".png")) == base
                    record(action, check("E02"))
                select(pet, "E06")
                pet.send("outfit/preview/work", lambda r: r["kind"] == "outfit_display")
                pet.runtime.actions.extend(["outfit/expression/E03", "outfit/neutral"])
                assert snapshot()["preview"] == "work"
                pet.runtime.actions.append("outfit/cancel")
                assert rgba(pet, out / "preview-cancel.png") == base
                assert rows(args.core_state) == before and domain_state(args.core_state) == domains
                record("immutable_binding_and_domains", dict(before=before, after=rows(args.core_state), tables=sorted(domains)))
                with hold_load() as (entered, release):
                    pet.runtime.actions.append("outfit/apply/work")
                    assert entered.wait(4)
                    pet.runtime.actions.append("outfit/expression/E03")
                    assert snapshot()["candidate"]
                    release.set()
                    pet.wait(lambda r: r["kind"] == "outfit_display" and r["mode"] == "apply")
                work = rgba(pet, out / "work.png")
                rebound = apply(pet, "base")
                select(pet, "E08")
                apply(pet, "work")
                assert rgba(pet, out / "from-expression-to-work.png") == work
                record("held_expression_outfit_switch", rebound)
                pet.runtime.actions.extend(["outfit/expression/E03", "outfit/neutral"])
                check("E02")
                work_before = rows(args.core_state)
                completed = play(pet, "work")
                assert completed["run"]["result"] == "completed" and len(completed["run"]["frames"]) == 14
                assert rgba(pet, out / "work-end.png") == work
                play(pet, "work", "ready")
                end(pet, "outfit/stop", "work")
                assert rgba(pet, out / "work-stop.png") == work and rows(args.core_state) == work_before
                record("legacy_work", completed)
                active = apply(pet, "base")
                select(pet, "E06")
                held = snapshot()
                lease = {key: active["ticket"][key] for key in ("core_epoch", "lease", "profile_id", "character_id")}
                pending = ipc(args.core_state, "outfit_begin", **lease, **package("work"))["ticket"]
                pet.runtime.actions.extend(["outfit/expression/E04", "outfit/neutral"])
                assert snapshot()["expression"] == held["expression"]
                ipc(args.core_state, "outfit_cancel", **pending)
                record("core_pending_rejected")
                ipc(args.core_state, "outfit_open", character_id=args.character, profile_id=PROFILE)
                time.sleep(1)
                check("E02")
                assert rgba(pet, out / "lease.png") == base
                pet.send("outfit/restore", lambda r: r["kind"] == "outfit_display")
                select(pet, "E03")
                open_chat(pet)
                control(pet, "character", id=ids["other"]["character_id"])
                inspect(pet, lambda r: not r["busy"])
                control(pet, "conversation", id=ids["other"]["conversation_id"])
                select(pet, "E03")
                control(pet, "bind")
                inspect(pet, lambda r: r["scope"] == ids["other"])
                assert not snapshot()["visible_image"]
                record("role_change", snapshot())
                pet.quit()
            with session(args, binary, catalog, out / "reopen.jsonl") as pet:
                restored = pet.wait(lambda r: r["kind"] == "outfit_display")
                assert restored["state"]["active"] == active and rgba(pet, out / "reopened.png") == base
                select(pet, "E08")
                pet.quit()
                clean = pet.wait(lambda r: r["kind"] == "outfit_cleanup")
                state = clean["state"]
                assert not any(state[k] for k in ("loads", "visible_image", "saved_image", "draw_callback", "deadline"))
                assert not state["expression"]["temporary_image"] and not state["expression"]["scope"]
                assert not state["expression"]["live_decoded_images"]
                assert host.poll() is None
                record("cleanup", clean)
            with session(args, binary, catalog, out / "after-quit.jsonl") as pet:
                pet.wait(lambda r: r["kind"] == "outfit_display")
                assert rgba(pet, out / "after-expression-quit.png") == base
                pet.quit()
        assert host.poll() is not None
        record("host_owner_exit")


if __name__ == "__main__":
    flags = argparse.ArgumentParser(description=__doc__)
    for key in ("seed", "sample", "output"):
        flags.add_argument("--" + key, type=Path, required=True)
    os.umask(0o077)
    run(flags.parse_args())
