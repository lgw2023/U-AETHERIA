"""Unattended scoped Host/Core/DSH -> AppKit pixel and receipt acceptance on macOS."""

import argparse
import asyncio
from contextlib import ExitStack
from functools import partial
from hashlib import sha256
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import struct
import tempfile
import zlib
from unittest.mock import patch

from workshop_acceptance import EXPRESSIONS, provenance, session
from assets import Catalog
from pet_window import build, owned_host, parser
from portraits import read_portrait
from workshop import read_workshop
from aetheria_m0.__main__ import request
from m0.tests.identity_integration import create, send, state
from m0.tests.integration import ready
from m0.tests.provider import provider


def strip(colors, width, height):
    """Generate opaque PNG columns for the real native loader and eight-cell crop."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    row = b"\0" + b"".join(bytes(color) * (width // len(colors)) for color in colors)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * height)) + chunk(b"IEND", b"")), "image/png"


def synthetic_art(stack):
    idle = strip([(200, 200, 240)], 32, 32)
    colors = [(18 + i * 30, 128, 200) for i in range(8)]
    media = {"workshop/expressions": strip(colors, 4000, 220),
             "workshop/work": strip([(48, 200, 64)], 32, 32)}
    clips = [{"name": "工作", "frames": ["workshop/work"] * 3, "ms": [360] * 3}]
    stack.enter_context(patch("run.read_portrait", return_value=idle))
    stack.enter_context(patch("run.read_workshop", return_value=(
        {"clips": clips, "expressions": list(EXPRESSIONS)}, media)))
    return colors


def visual(probe, operation, semantic, terminal="completed", after=0):
    r = probe.wait(lambda row: row["kind"] == "workshop_visual" and row["operation"] == operation
                   and row["state"] == semantic and row["stages"][-1] == terminal, after)
    ack = probe.wait(lambda row: row["kind"] == "workshop_ack" and row["command_id"] == r["command_id"]
                     and row["stages"] == r["stages"], after)
    print(operation, semantic, terminal, r["player"].get("selection"), r["digest"], flush=True)
    return r, ack


def exercise_turns(pet, endpoint, submit, core, a, b, colors=None):
    idle = pet.window()["image_digest"]
    first = endpoint.hold("first")
    second = endpoint.hold("second", before_text=True)
    third = endpoint.hold("third", before_text=True)
    speaking = endpoint.hold("third")
    submit("first")
    smile, _ = visual(pet, "first", "speaking")
    submit("second")
    calm, _ = visual(pet, "second", "attentive")
    first.set()
    work, _ = visual(pet, "second", "thinking", "visual_committed")
    submit("third")
    visual(pet, "second", "thinking", "interrupted")
    visual(pet, "third", "attentive")
    second.set()
    visual(pet, "third", "thinking", "visual_committed")
    serious, ack = visual(pet, "third", "thinking")
    assert serious["player"]["selection"] == "认真"
    phases = [row["stages"][-1] for row in pet.runtime.recent() if row["kind"] == "workshop_ack"
              and row["command_id"] == ack["command_id"]]
    assert list(dict.fromkeys(phases)) == ["accepted", "started", "visual_committed", "completed"], phases
    digests = [idle, smile["digest"], calm["digest"], work["digest"], serious["digest"]]
    assert len(set(digests)) == 5
    if colors is not None:
        expected = [(200, 200, 240), colors[0], colors[1], (48, 200, 64), colors[6]]
        assert digests == [sha256(bytes((*rgb, 255)) * 1024).hexdigest() for rgb in expected]
    assert ack["character_id"] == a["character_id"] and ack["conversation_id"] == a["conversation_id"]
    submit("isolated", b)
    after = pet.runtime.sequence
    pet.window("reduce", "reduce")
    reduced, _ = visual(pet, "third", "thinking", after=after)
    assert reduced["digest"] == serious["digest"] and not reduced["player"]["playing"]
    third.set()
    speaking_row, _ = visual(pet, "third", "speaking")
    assert speaking_row["digest"] == smile["digest"]
    pet.select("惊讶", False)
    manual = pet.window()["image_digest"]
    speaking.set()
    asyncio.run(state(core, a, "third", "completed"))
    assert pet.window()["image_digest"] == manual
    pet.window("still", "still")
    pet.runtime.actions.append("workshop_resume")
    assert pet.window()["image_digest"] == manual
    after = pet.runtime.sequence
    pet.window("still", "still")
    restored, _ = visual(pet, "third", "idle", after=after)
    assert restored["digest"] == idle
    assert not any(r.get("operation") == "isolated" for r in pet.runtime.recent())
    return idle, serious, manual, ack


def run(options, root):
    root.mkdir(mode=0o700, exist_ok=True)
    meta = provenance()
    meta["material"] = "audited" if options.pack else "synthetic"
    (root / "provenance.json").write_text(json.dumps(meta, indent=2))
    args = parser().parse_args(["--state", str(root), "--start-host", "dsh", "--core-state", str(root / "core")])
    args.probe = True
    args.node, args.dsh = options.node, options.dsh
    (root / "window.plist").write_bytes(plistlib.dumps({"top": True}))
    binary = build(args, root / "build")
    catalog = Catalog(root / "assets")
    core = args.core_state
    with ExitStack() as stack:
        endpoint = stack.enter_context(provider())
        args.provider_port = endpoint.server_port
        stack.enter_context(owned_host(args))
        asyncio.run(ready(core))
        _, a = asyncio.run(create(core, "synthetic A"))
        _, b = asyncio.run(create(core, "synthetic B"))
        args.character, args.conversation = a["character_id"], a["conversation_id"]
        if options.pack:
            stack.enter_context(patch("run.read_workshop", partial(read_workshop, root=options.pack)))
            stack.enter_context(patch("run.read_portrait", partial(read_portrait, root=options.pack)))
        else:
            colors = synthetic_art(stack)
        def submit(op, scope=a):
            asyncio.run(send(core, scope, op, op))

        with session(args, binary, catalog, root / "follow.jsonl") as pet:
            idle, serious, manual, ack = exercise_turns(
                pet, endpoint, submit, core, a, b, None if options.pack else colors)
            after = pet.runtime.sequence
            pet.window("hide", "hide")
            pet.window("restore", "restored")
            _, restored_ack = visual(pet, "third", "idle", after=after)
            assert restored_ack["generation"] > ack["generation"]
            # Kill only the isolated Host's child. Durable committed history reconstructs the same turn.
            after = pet.runtime.sequence
            status = asyncio.run(request(core, "status"))
            os.kill(status["core_pid"], signal.SIGKILL)
            _, restarted = visual(pet, "third", "idle", after=after)
            assert restarted["core_epoch"] != restored_ack["core_epoch"]
            assert restarted["turn_id"] == restored_ack["turn_id"]
            before_text = endpoint.hold("recover-active", before_text=True)
            submit("recover-active")
            visual(pet, "recover-active", "thinking")
            pet.process.kill()
            pet.process.wait(timeout=5)
        with session(args, binary, catalog, root / "relaunch.jsonl") as pet:
            r, new_ack = visual(pet, "recover-active", "thinking")
            assert new_ack["generation"] > restarted["generation"] and r["digest"] == serious["digest"]
            assert not any(row.get("player", {}).get("playing") for row in pet.runtime.recent())
            # Re-enable full motion; a wake/rebind is a snapshot and cannot replay the thinking clip.
            pet.window("reduce", "reduce")
            pet.window("notify_sleep", "system_sleep")
            after = pet.runtime.sequence
            pet.window("notify_wake", "system_wake")
            wake, _ = visual(pet, "recover-active", "thinking", after=after)
            assert wake["digest"] == serious["digest"] and not wake["player"]["playing"]
            before_text.set()
            visual(pet, "recover-active", "idle")
            before = len(endpoint.requests)
            for op, text in (("silent-company", "安静陪我一会儿，不用回复。"), ("quiet-ack", "嗯。")):
                asyncio.run(send(core, a, op, text))
                calm, _ = visual(pet, op, "attentive")
                assert not calm["player"]["playing"]
                assert asyncio.run(state(core, a, op, "completed"))["response"] == ""
            assert len(endpoint.requests) == before
            submit("resume-chat")
            visual(pet, "resume-chat", "idle")
            pet.quit()
        # With the renderer absent, submit another real text turn; with missing artwork it still finishes.
        submit("without-renderer")
        assert asyncio.run(state(core, a, "without-renderer", "completed"))["response"]
        with patch("run.read_workshop", return_value=({}, {})), session(
                args, binary, catalog, root / "missing.jsonl") as pet:
            hold = endpoint.hold("missing")
            submit("missing")
            visual(pet, "missing", "speaking", "failed")
            hold.set()
            assert asyncio.run(state(core, a, "missing", "completed"))["response"]
            pet.quit()
        # Keep the verified expression sheet but remove the work clip. A live transition uses serious.
        import run as bridge_module
        workshop, frames = bridge_module.read_workshop("DeepSeek")
        with patch("run.read_workshop", return_value=({**workshop, "clips": []}, frames)), session(
                args, binary, catalog, root / "no-clip.jsonl") as pet:
            first = endpoint.hold("block-clip")
            second = endpoint.hold("fallback-clip", before_text=True)
            submit("block-clip")
            visual(pet, "block-clip", "speaking")
            submit("fallback-clip")
            visual(pet, "fallback-clip", "attentive")
            first.set()
            fallback, _ = visual(pet, "fallback-clip", "thinking")
            assert fallback["digest"] == serious["digest"]
            assert not any(r.get("player", {}).get("playing") for r in pet.runtime.recent())
            asyncio.run(request(core, "conversation_archive", **a))
            assert any(pet.window()["image_digest"] == idle for _ in range(4))
            second.set()
            pet.select("惊讶", False)
            pet.process.kill()
            pet.process.wait(timeout=5)
        with session(args, binary, catalog, root / "manual-hold.jsonl") as pet:
            assert pet.window()["image_digest"] == manual
            pet.runtime.actions.append("workshop_resume")
            assert pet.window()["image_digest"] == idle
            pet.quit()
    print("Native follow acceptance passed", flush=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--node", type=Path, default=shutil.which("node"))
    cli.add_argument("--dsh", type=Path, required=True)
    cli.add_argument("--pack", type=Path)
    cli.add_argument("--output", type=Path, help="New private evidence directory")
    options = cli.parse_args()
    os.umask(0o077)
    if options.output:
        options.output.mkdir(mode=0o700)
        run(options, options.output)
    else:
        with tempfile.TemporaryDirectory(prefix="a52-", dir="/tmp") as directory:
            run(options, Path(directory))
