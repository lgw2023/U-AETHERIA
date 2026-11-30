"""Original-window loss, retirement, racing loads and restart scenarios; no successful frame is injected."""
import argparse
import asyncio
from contextlib import contextmanager, nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import signal
import sqlite3
import subprocess
import tempfile
from threading import Event
from unittest.mock import patch

from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from quick_chat_acceptance import control, inspect, ipc, open_chat
from static_outfit_acceptance import save
from static_outfits import StaticPackages
from outfit_link import OutfitLink
from aetheria_m0.outfits import PROFILE, package
from aetheria_m0.wire import RequestRejected
from m0.tests.identity_integration import create, send, state


def screenshot(pet, path):
    row = pet.window()
    assert row["visible"] and not row["occluded"] and row["renderer_pid"] == pet.process.pid
    subprocess.run(["screencapture", "-x", "-o", "-l", str(row["window_number"]), str(path)], check=True)
    return sha256(path.read_bytes()).hexdigest()


def display(pet, mode, after=0):
    return pet.wait(lambda r: r["kind"] == "outfit_display" and r["mode"] == mode, after)


@contextmanager
def hold_load():
    original = StaticPackages.read
    entered, release = Event(), Event()
    def slow(packages, outfit):
        if outfit == "work":
            entered.set()
            assert release.wait(15)
        return original(packages, outfit)
    with patch.object(StaticPackages, "read", slow):
        try:
            yield entered, release
        finally:
            release.set()


def pending(pet, entered):
    row = pet.send({"static_menu": "outfit/apply/work"}, lambda r: r["kind"] == "outfit_pending")
    assert entered.wait(3)
    return row["ticket"]


def protected(core):
    with sqlite3.connect(f"{(core / 'core.sqlite').as_uri()}?mode=ro", uri=True) as db:
        return sha256("\n".join(line for line in db.iterdump() if "pet_outfits" not in line).encode()).hexdigest()


def run(options):
    out = options.output
    out.mkdir(parents=True, exist_ok=False)
    results = {"build": provenance(), "cases": []}
    def passed(name, **data):
        results["cases"].append(dict(case=name, **data))
        save(out / "results.json", results)
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="qbf-") as tmp:
        root = Path(tmp)
        args = parser().parse_args(["--state", str(root / "ui"), "--core-state", str(root / "core"), "--start-host", "mock"])
        args.probe = True
        args.sample_interval = 1
        args.state.mkdir(mode=0o700)
        (args.state / "window.plist").write_bytes(plistlib.dumps({"top":True, "placement":{"x":0.26,"y":0.05,"width":186}}))
        catalog = Catalog(args.state / "assets")
        packages = StaticPackages(args.state / "static-packages")
        for outfit in ("work", "base"):
            receipt = packages.install(outfit, getattr(options, outfit))
            passed("install-" + outfit, receipt=receipt)
        binary = build(args, root / "build")
        with owned_host(args) as host:
            _, scope = asyncio.run(create(args.core_state, "栖光重开专项"))
            args.character, args.conversation = scope["character_id"], scope["conversation_id"]
            other = ipc(args.core_state, "character_create", profile={"display_name": "范围对照"})
            peer = ipc(args.core_state, "conversation_create", character_id=args.character)
            def active():
                return ipc(args.core_state, "outfit_state", character_id=args.character, profile_id=PROFILE)["active"]
            before = protected(args.core_state)
            with session(args, options.previous_binary or binary, catalog, out / "faults.jsonl") as pet:
                pet.send({"static_menu":"outfit/apply/base"}, lambda r:r["kind"] == "outfit_display")
                saved = active()
                old_build = pet.window()["static_outfit"]["client_build"]
                assert saved["ticket"]["digest"] == package("base")["digest"]
                assert ipc(args.core_state, "outfit_frame", **saved["ticket"])["active"] == saved
                passed("duplicate_real_receipt", active=saved)
                original = screenshot(pet, out / "original.png")
                def unchanged(label):
                    assert active() == saved
                    assert screenshot(pet, out / (label + ".png")) == original, label
                    passed(label, active=saved)
                work = packages.directory(package("work")) / "portrait.png"
                data = work.read_bytes()
                for fault in ("missing","wrong_digest","broken_png","decode"):
                    if fault == "missing":
                        work.unlink()
                    elif fault == "wrong_digest":
                        work.write_bytes(packages.read("base"))
                    elif fault == "broken_png":
                        work.write_bytes(data[:-20])
                    # Exercise native load failure separately, past package verification.
                    with patch.object(StaticPackages, "read", return_value=b"broken") if fault == "decode" else nullcontext():
                        pet.send("outfit/apply/work", lambda r:r["kind"] == "outfit_failed")
                    work.write_bytes(data)
                    unchanged(fault)
                pet.send("outfit/faildraw/work", lambda r:r["kind"] == "outfit_failed")
                unchanged("missing_first_draw")
                # Reject a real drawn candidate at Core just before its receipt is forwarded.
                forward = OutfitLink.ipc
                def revoke(link, method, body):
                    if method == "outfit_frame":
                        assert active() == saved
                        forward(link, "outfit_cancel", body)
                    return forward(link, method, body)
                with patch.object(OutfitLink, "ipc", revoke):
                    seq = pet.runtime.sequence
                    pet.send("outfit/apply/work", lambda r:r["kind"] == "outfit_failed")
                    display(pet, "restore", seq)
                unchanged("revoked_after_draw")
                for intent in ("cancel","replace","hide","close"):
                    with hold_load() as (entered, release):
                        ticket = pending(pet, entered)
                        assert active() == saved
                        if intent == "cancel":
                            for key, value in dict(character_id=other["character_id"], profile_id="chat",
                                                   package_version="2", digest="0" * 64).items():
                                try:
                                    ipc(args.core_state, "outfit_frame", **{**ticket, key: value})
                                except RequestRejected as exc:
                                    passed("reject_" + key, reason=str(exc))
                                else:
                                    raise AssertionError("mismatched receipt accepted")
                        if intent == "cancel":
                            pet.runtime.actions.append("outfit/cancel")
                        elif intent == "replace":
                            pet.runtime.actions.append("outfit/preview/base")
                        else:
                            pet.runtime.actions.append(intent)
                        row = pet.window()
                        assert not row["static_outfit"]["candidate"]
                        release.set()
                        if intent in ("hide", "close"):
                            pet.window("restore", "restored")
                        if intent == "replace":
                            display(pet, "preview", row["seq"])
                            pet.runtime.actions.append("outfit/cancel")
                    unchanged(intent)
                assert protected(args.core_state) == before
                passed("unrelated_sqlite_rows", sha256=before)
                open_chat(pet)
                control(pet, "conversation", id=peer["conversation_id"])
                control(pet, "bind")
                inspect(pet, lambda r:r["scope"].get("conversation_id") == peer["conversation_id"])
                control(pet, "close")
                new_scope = dict(character_id=args.character, conversation_id=peer["conversation_id"])
                asyncio.run(send(args.core_state, new_scope, "static-scope", "合成会话状态变化"))
                asyncio.run(state(args.core_state, new_scope, "static-scope", "completed"))
                unchanged("conversation_change_and_mock_turn")
                with hold_load() as (entered, release):
                    stale = pending(pet, entered)
                    pet.process.kill()
                    pet.process.wait(timeout=5)
                    release.set()
            assert host.poll() is None and active() == saved
            with session(args, binary, catalog, out / "renderer-reopen.jsonl") as pet:
                recovered = display(pet, "restore")["state"]
                assert recovered["active"] == saved and recovered["client_build"] == results["build"]["commit"]
                if options.previous_binary:
                    assert old_build and recovered["client_build"] != old_build
                    passed("upgrade_read", previous_build=old_build, client_build=recovered["client_build"],
                           sample_commit=packages.record(package("base"))["source_commit"], active=saved)
                unchanged("renderer_reopened_external_host_retained")
                with hold_load() as (entered, release):
                    stale = pending(pet, entered)
                    seq = pet.runtime.sequence
                    pid = ipc(args.core_state, "status")["core_pid"]
                    os.kill(pid, signal.SIGKILL)
                    pet.wait(lambda r:r["kind"] == "health" and r.get("core_pid") not in (None,pid), seq)
                    release.set()
                    display(pet, "restore", seq)
                try:
                    ipc(args.core_state, "outfit_frame", **stale)
                except RequestRejected as exc:
                    assert str(exc) == "stale_binding"
                else:
                    raise AssertionError("obsolete epoch accepted")
                unchanged("pending_core_restart")
                pet.quit()
        with owned_host(args):
            with session(args, binary, catalog, out / "host-reopen.jsonl") as pet:
                restored = display(pet, "restore")
                assert restored["state"]["active"] == saved
                unchanged("host_reopened")
                pet.quit()
            base_png = packages.directory(package("base")) / "portrait.png"
            base_png.unlink()
            with session(args, binary, catalog, out / "repair.jsonl") as pet:
                pet.wait(lambda r:r["kind"] == "outfit_failed")
                assert active() == saved and "修复" in pet.window()["static_outfit"]["status"]
                packages.install("base", options.base)
                pet.send({"static_menu":"outfit/restore"}, lambda r:r["kind"] == "outfit_display")
                unchanged("repair_missing_active")
                pet.quit()


if __name__ == "__main__":
    flags = argparse.ArgumentParser(description=__doc__)
    for key in ("base","work","output"):
        flags.add_argument("--" + key, type=Path, required=True)
    flags.add_argument("--previous-binary", type=Path)
    os.umask(0o077)
    run(flags.parse_args())
