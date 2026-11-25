"""A4 AppKit receipt interleaving and transport fences with private synthetic inputs."""

import argparse
import asyncio
from contextlib import ExitStack
import json
import os
import plistlib
from pathlib import Path
import shutil
import tempfile
from threading import Event
from unittest.mock import patch

from workshop_follow_acceptance import synthetic_art, visual
from workshop_acceptance import Catalog, build, owned_host, parser, provenance, session
from workshop_residency_report import native_epoch, read
from aetheria_m0.__main__ import request
from m0.tests.identity_integration import create, seeing_delta, send
from m0.tests.integration import ready
from m0.tests.provider import provider


class ReceiptFixture:
    """Insert faults only on the private launcher's receipt IPC. State and playback stay live."""

    def __init__(self, endpoint, scope):
        self.scope = scope
        self.before_delta = endpoint.hold("rapid", before_text=True)
        self.thinking = None
        self.speaking = None
        self.lost_reply = None
        self.recovered_reply = None
        self.fences = {op: (Event(), Event()) for op in ("stop-pending", "quit-pending")}
        self.fenced_commands = {}
        self.fenced_attempts = 0
        self.invalidated = False
        self.exhausted_command = None

    async def call(self, core, method, **fields):
        if method != "workshop_receipt":
            result = await request(core, method, **fields)
            if result.get("operation") == "rapid" and result.get("semantic_state") == "thinking":
                self.thinking = result["command_id"]
            return result
        op, command, stage = fields["operation"], fields["command_id"], fields["stages"][-1]
        binding = {k: fields[k] for k in ("character_id", "conversation_id", "surface_id", "generation")}
        if command == self.thinking:
            if stage == "visual_committed":
                self.before_delta.set()
                await seeing_delta(core, self.scope, op)
                self.speaking = await request(core, "workshop_state", **binding)
                assert self.speaking["semantic_state"] == "speaking"
            elif stage == "interrupted":
                result = await request(core, method, **fields)
                if self.lost_reply is None:
                    self.lost_reply = result
                    raise EOFError  # Core committed, but its reply did not reach WorkshopLink.
                self.recovered_reply = result
                return result
        if op in self.fences and stage == "completed" and self.fenced_commands.setdefault(op, command) == command:
            entered, release = self.fences[op]
            self.fenced_attempts += 1
            entered.set()
            assert await asyncio.to_thread(release.wait, 4)
            raise ConnectionResetError
        if op == "invalid" and stage == "completed" and not self.invalidated:
            await request(core, "workshop_retire", **binding)
            self.invalidated = True
        if op == "limit" and stage == "completed":
            if self.exhausted_command is None:
                self.exhausted_command = command
            if command == self.exhausted_command:
                raise ConnectionResetError
        return await request(core, method, **fields)


def queue_pressure(args, binary, catalog, scope, endpoint, output):
    """Keep one real turn running and issue queued turns while receipt IPC is offline."""
    held = endpoint.hold("pressure-blocker")
    start, recover = Event(), Event()
    submitted = 0

    async def ipc(core, method, **fields):
        nonlocal submitted
        if method == "workshop_state" and start.is_set() and submitted < 16:
            await send(core, scope, f"pressure-{submitted}", "synthetic pressure")
            submitted += 1
        if (method == "workshop_receipt" and fields["operation"].startswith("pressure-")
                and start.is_set() and not recover.is_set()):
            raise ConnectionResetError
        return await request(core, method, **fields)

    try:
        with patch("workshop_link.request", ipc), session(args, binary, catalog, output) as pet:
            asyncio.run(send(args.core_state, scope, "pressure-blocker", "pressure-blocker"))
            visual(pet, "pressure-blocker", "speaking")
            start.set()
            pet.wait(lambda r: r["kind"] == "workshop_visual" and r["operation"] == "pressure-15")
            for reason in ("queue_full", "lease_expired"):
                pet.wait(lambda r: r["kind"] == "workshop_local_end" and r["reason"] == reason)
            recover.set()
            asyncio.run(send(args.core_state, scope, "after-pressure", "synthetic recovery"))
            visual(pet, "after-pressure", "attentive")
            pet.quit()
    finally:
        held.set()
    counts = native_epoch(read(output))
    assert set(counts["core_rejections"]) <= {"stale_presentation"}, counts
    assert set(counts["local_terminations"]) <= {"attempt_limit", "queue_full", "lease_expired"}, counts
    assert set(counts["retryable_failures"]) == {"ConnectionResetError"}, counts
    return counts


def run(opts):
    os.umask(0o077)
    opts.output.mkdir(mode=0o700)
    meta = dict(provenance(), status="partial")
    report = opts.output / "summary.json"
    report.write_text(json.dumps(meta, indent=2))
    with tempfile.TemporaryDirectory(prefix="a4-", dir="/tmp") as tmp, ExitStack() as stack:
        args = parser().parse_args(["--state", tmp, "--start-host", "dsh", "--core-state", tmp + "/core"])
        # Keep the owned test panel visible while other native windows are open.
        (Path(tmp) / "window.plist").write_bytes(plistlib.dumps({"top": True, "placement": {"width": 186, "x": .97, "y": .02}}))
        core = args.core_state
        endpoint = stack.enter_context(provider())
        args.probe, args.node, args.dsh, args.provider_port = True, opts.node, opts.dsh, endpoint.server_port
        synthetic_art(stack)
        binary = build(args, opts.output / "build")
        stack.enter_context(owned_host(args))
        asyncio.run(ready(core))
        _, scope = asyncio.run(create(core, "synthetic receipts"))
        args.character, args.conversation = scope["character_id"], scope["conversation_id"]
        fixture = ReceiptFixture(endpoint, scope)
        stack.enter_context(patch("workshop_link.request", fixture.call))
        output = opts.output / "receipts.jsonl"

        def submit(op):
            asyncio.run(send(core, scope, op, op))

        catalog = Catalog(Path(tmp) / "assets")
        with session(args, binary, catalog, output) as pet:
            first = endpoint.hold("blocker")
            speaking = endpoint.hold("rapid")
            submit("blocker")
            visual(pet, "blocker", "speaking")
            submit("rapid")
            visual(pet, "rapid", "attentive")
            first.set()
            work, _ = visual(pet, "rapid", "thinking", "visual_committed")
            _, interrupted = visual(pet, "rapid", "thinking", "interrupted")
            smile, ack = visual(pet, "rapid", "speaking")
            assert work["player"]["playing"] and smile["digest"] != work["digest"]
            assert pet.window()["image_digest"] == smile["digest"]
            assert ack["command_id"] == fixture.speaking["command_id"]
            assert fixture.lost_reply == fixture.recovered_reply
            assert interrupted["attempt"] == 2 and interrupted["received_at_ms"] == fixture.lost_reply["received_at_ms"]
            speaking.set()
            visual(pet, "rapid", "idle")

            hold = endpoint.hold("stop-pending")
            submit("stop-pending")
            entered, release = fixture.fences["stop-pending"]
            try:
                assert entered.wait(5)
                pet.window("still", "still")
            finally:
                release.set()
            stopped = pet.wait(lambda r: r["kind"] == "workshop_local_end" and r["operation"] == "stop-pending"
                               and r["stages"][-1] == "completed" and r["reason"] == "retired")
            pet.window("still", "still")
            _, resumed = visual(pet, "stop-pending", "speaking", after=stopped["seq"])
            assert resumed["generation"] > stopped["generation"]
            hold.set()
            visual(pet, "stop-pending", "idle")

            hold = endpoint.hold("invalid")
            submit("invalid")
            rejected = pet.wait(lambda r: r["kind"] == "workshop_rejected" and r["operation"] == "invalid"
                                and r["stages"][-1] == "completed")
            assert rejected["attempt"] == 1 and rejected["reason"] == "stale_presentation"
            _, new = visual(pet, "invalid", "speaking", after=rejected["seq"])
            assert new["generation"] > rejected["generation"]
            hold.set()
            visual(pet, "invalid", "idle")

            hold = endpoint.hold("limit")
            submit("limit")
            pet.wait(lambda r: r["kind"] == "workshop_local_end" and r["command_id"] == fixture.exhausted_command
                     and r["reason"] == "attempt_limit")
            hold.set()
            visual(pet, "limit", "idle")
            hold = endpoint.hold("quit-pending")
            submit("quit-pending")
            entered, release = fixture.fences["quit-pending"]
            try:
                assert entered.wait(5)
                pet.send("quit", lambda r: r["kind"] == "quit_requested")
            finally:
                release.set()
            assert pet.process.wait(timeout=8) == 0
            hold.set()
        counts = native_epoch(read(output))
        assert counts["core_rejections"] == {"stale_presentation": 1}, counts
        assert counts["local_terminations"] == {"retired": 2, "attempt_limit": 1}, counts
        assert 2 <= fixture.fenced_attempts <= 4
        assert counts["retryable_failures"] == {"EOFError": 1, "ConnectionResetError": 3 + fixture.fenced_attempts}, counts
        pressure = queue_pressure(args, binary, catalog, scope, endpoint, opts.output / "pressure.jsonl")
        meta.update(status="passed", epoch=counts, pressure=pressure, recovered_at_ms=interrupted["received_at_ms"],
                    thinking=fixture.thinking, speaking=ack["command_id"], generation=ack["generation"])
    report.write_text(json.dumps(meta, indent=2) + "\n")
    print(report)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--dsh", required=True, type=Path)
    cli.add_argument("--node", default=shutil.which("node"))
    cli.add_argument("--output", required=True, type=Path)
    run(cli.parse_args())
