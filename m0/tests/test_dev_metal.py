import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0 import dev_metal
from m0.tests.test_avatar_signal import SignalFixture


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = self.root / "config.json"
        self.binary = self.root / "preview"
        self.binary.write_text("#!/bin/sh\nexit 8\n")
        self.binary.chmod(0o700)
        self.package = self.root / "checked.avatar"
        self.package.write_bytes(b"fixture")
        self.shader = self.root / "Audit.metal"
        self.shader.write_bytes(b"shader")
        self.pin()

    def pin(self):
        files = dict(binary=self.binary, shader=self.shader, package=self.package)
        digests = {k: sha256(p.read_bytes()).hexdigest() for k, p in files.items()}
        self.config.write_text(json.dumps(dict(binary=str(self.binary), package=str(self.package), sha256=digests)))
        self.config.chmod(0o600)

    def test_development_only(self):
        for module, expected in (("aetheria_m0", 2), ("aetheria_m0.dev", 0)):
            result = subprocess.run([sys.executable, "-B", "-m", module, "--state", self.root,
                                     "start", "--adapter", "mock", "--metal-preview", self.config,
                                     *(["--help"] if expected == 0 else [])], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, expected)
            self.assertIn(b"--metal-preview", result.stdout + result.stderr)
        subprocess.run([sys.executable, "-B", "-c",
                        "import sys, aetheria_m0.core; assert 'aetheria_m0.dev_metal' not in sys.modules"],
                       check=True)

    async def test_private_pinned_files(self):
        self.assertEqual(dev_metal.load_config(self.config), (self.binary, self.package))
        self.config.chmod(0o644)
        with self.assertRaises(ValueError):
            dev_metal.load_config(self.config)
        self.config.chmod(0o600)
        for file in (self.binary, self.package, self.shader):
            file.write_bytes(b"changed")
            with patch.object(dev_metal, "adapter") as loader, patch.object(dev_metal, "diagnostic") as log:
                await dev_metal.supervise(None, self.config)
                log.assert_called_once_with("metal_preview_unavailable")
                loader.assert_not_called()
            self.pin()

    async def test_no_binding_no_child(self):
        core = SimpleNamespace(proactive=SimpleNamespace(presence=None))
        with patch.object(dev_metal, "adapter") as loader:
            task = asyncio.create_task(dev_metal.supervise(core, self.config))
            await asyncio.sleep(.1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            loader.return_value.follow.assert_not_called()

    async def test_explicit_host_owns_one_isolated_child(self):
        from aetheria_m0.__main__ import request
        from aetheria_m0.store import Store
        from aetheria_m0.wire import ProtocolError
        from m0.tests.test_identity_conversation import new_conversation

        store = Store(self.root / "core.sqlite")
        try:
            _, scope = new_conversation(store)
        finally:
            store.close()
        # Capture field names only. A credential sentinel must never reach this environment.
        self.binary.write_text(f"#!{sys.executable}\n" + """
import json, os, sys
from pathlib import Path
assert 'AETHERIA_SENTINEL_KEY' not in os.environ
assert os.environ.get('AETHERIA_DEV_METAL_DESKTOP') == '1' * 32
assert set(json.loads(sys.argv[2])) == {'core_epoch','presentation_generation'}
with Path(sys.argv[1]).with_suffix('.seen').open('a') as log:
    print(os.getpid(), file=log, flush=True)
    def reply(): print(json.dumps(dict(pid=os.getpid(),ready=True,visible=True,accepted=True)),flush=True)
    reply()
    for line in sys.stdin:
        packet = json.loads(line)
        if packet:
            print(' '.join(sorted(packet)),file=log,flush=True)
        reply()
""")
        self.pin()
        seen = self.package.with_suffix(".seen")
        host = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "aetheria_m0.dev", "--state", self.root,
            "start", "--adapter", "mock", "--metal-preview", self.config,
            env={**os.environ, "AETHERIA_SENTINEL_KEY": "fixture", "AETHERIA_DEV_METAL_DESKTOP": "1" * 32})
        try:
            async with asyncio.timeout(12):
                while not (self.root / "host.sock").exists():
                    await asyncio.sleep(.05)
                fields = dict(character_id=scope.character_id, conversation_id=scope.conversation_id)
                while True:
                    try:
                        await request(self.root, "proactive_presence", surface_id="pet", available=False, **fields)
                        break
                    except (OSError, ProtocolError):
                        await asyncio.sleep(.05)
                await request(self.root, "submit", operation="preview-op", text="private text", **fields)
                while not seen.exists() or len(seen.read_text().splitlines()) < 2:
                    await asyncio.sleep(.05)
                pid, *rows = seen.read_text().splitlines()
                self.assertEqual(set(rows), {"command_id core_epoch expires_at invite phase presentation_generation sequence style"})
                await request(self.root, "stop")
                self.assertEqual(await host.wait(), 0)
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(pid), 0)
        finally:
            if host.returncode is None:
                host.terminate()
                await host.wait()

    async def test_close_and_fault_end_only_the_preview(self):
        from aetheria_m0.store import Store
        from aetheria_m0.core import Core
        from m0.tests.test_identity_conversation import new_conversation

        store = Store(self.root / "core.sqlite")
        self.addCleanup(store.close)
        _, scope = new_conversation(store)
        core = Core(SimpleNamespace(adapter="mock"), store)
        core.proactive.boot()
        fields = dict(character_id=scope.character_id, conversation_id=scope.conversation_id)
        await core.command(dict(method="proactive_presence", surface_id="original", available=True, **fields))
        for code in (0, 8):
            with self.subTest(code=code):
                self.binary.write_text(f'#!/bin/sh\necho $$ >> "$1.log"\nexit {code}\n')
                self.pin()
                with patch.object(dev_metal, "diagnostic") as log:
                    await asyncio.wait_for(dev_metal.supervise(core, self.config), 4)
                    self.assertEqual(log.call_count, int(code != 0))
                self.assertEqual(core.proactive.presence.surface, "original")
                self.assertTrue(all(s.retired for s in core.workshop.surfaces.values()))
        pids = Path(str(self.package) + ".log").read_text().splitlines()
        self.assertEqual(len(pids), 2)
        for pid in pids:
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid), 0)

    def test_diagnostics_do_not_echo_child_payload(self):
        observe = dev_metal.Transitions()
        with patch.object(dev_metal, "diagnostic") as log:
            observe(dict(phase="private", style=None, displayed=1))
            for _ in range(3):
                observe(dict(phase="idle", style="settled", displayed=1, extra="private"))
            log.assert_called_once_with("metal_preview_idle_settled")


class BindingTests(SignalFixture, unittest.IsolatedAsyncioTestCase):
    async def test_switch_in_validation_discards_stale_packet(self):
        self.surface()
        key = dev_metal.binding(self.core)
        projection = dev_metal.BoundProjection(self.core, key, 1, "a"*64)
        self.store.submit("private-op", "private input", scope=self.scope)
        original = self.core.command

        async def switch(request):
            result = await original(request)
            if request["method"] == "workshop_validate":
                self.surface("retire")
            return result

        with patch.object(self.core, "command", switch):
            with self.assertRaises(dev_metal.BindingChanged):
                await projection.snapshot()
        await projection.retire()

    async def test_rebind_drains_old_child_and_never_claims_pet(self):
        from m0.tests.test_identity_conversation import new_conversation
        queue = asyncio.Queue()
        closed = []

        async def follow(projection, *files, observe):
            await projection.snapshot()
            await queue.put(projection)
            try:
                if projection.generation == 1:
                    await asyncio.Future()
            finally:
                await projection.retire()
                closed.append(projection.generation)

        self.surface(available=False)
        with patch.object(dev_metal, "load_config", return_value=()):
            async with asyncio.timeout(5):
                task = asyncio.create_task(dev_metal.watch(self.core, None, follow))
                first = await queue.get()
                self.assertEqual(first.companion_surface, "first")
                self.assertNotEqual(first.surface, first.companion_surface)
                self.surface("retire")
                _, self.scope = new_conversation(self.store)
                self.fields = self.scope._asdict()
                self.surface(surface="second")
                second = await queue.get()
                await task
                self.assertEqual(closed, [1, 2])
                self.assertEqual(second.scope, self.scope)
                self.assertEqual(first.surface, second.surface)
                self.assertEqual(self.proactive.presence.surface, "second")
                self.assertEqual(len(self.core.workshop.surfaces), 1)
                self.age(60000)
                self.assertIsNone(dev_metal.binding(self.core))

    async def test_natural_chat_projection_without_retired_reviewer(self):
        from m0.tests.test_identity_conversation import complete
        self.core.schema = True
        self.surface(available=False)
        preview = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 1, "a"*64)
        complete(self.store, self.scope, "reply", "private", "speech")
        preview.show_reply("reply", "annoyed")
        packet = await preview.snapshot()
        self.assertEqual((packet["phase"], packet["turnExpression"]), ("idle", "annoyed"))
        self.store.submit("next", "another message", scope=self.scope)
        packet = await preview.snapshot()
        self.assertEqual(packet["phase"], "listening")
        self.assertNotIn("turnExpression", packet)

    async def test_only_fresh_reviewed_speech_once(self):
        from aetheria_m0.history import build
        from aetheria_m0.identity import now_ms
        self.surface()
        key = dev_metal.binding(self.core)
        self.core.schema = True
        self.core.active = self.core.review_operation = "reply"
        self.store.submit("reply", "private text", scope=self.scope)
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        self.store.bound("reply", "native")
        preview = dev_metal.BoundProjection(self.core, key, 1, "a"*64)
        self.assertEqual((await preview.snapshot())["phase"], "thinking")
        self.store.settle("reply", "completed", [{"messageId": "review-intact-" + "a"*32,
                                                 "text": "private answer"}], source="core")
        self.core.active = None
        packet = await preview.snapshot()
        self.assertEqual(packet["phase"], "speaking")
        self.assertNotIn("private", json.dumps(packet))
        self.assertEqual(preview.reviewed_speech_ms(), 1160)
        self.assertLessEqual(packet["expires_at"], now_ms() + 1160)
        with patch.object(dev_metal, "now_ms", return_value=packet["expires_at"]):
            self.assertEqual((await preview.snapshot())["phase"], "idle")
            self.assertEqual((await preview.snapshot())["phase"], "idle")
        await preview.retire()
        rebound = dev_metal.BoundProjection(self.core, key, 2, preview.surface)
        self.assertEqual((await rebound.snapshot())["phase"], "idle")
        await rebound.retire()

    async def test_speech_window_tracks_only_reviewed_length_and_obeys_expiry(self):
        from aetheria_m0.history import build
        self.surface()
        preview = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 1, "a"*64)
        self.core.schema = True
        for i, (content, duration) in enumerate((("x", 640), ("x"*300, 1900))):
            op = f"speech{i}"
            self.core.active = self.core.review_operation = op
            self.store.submit(op, "private", scope=self.scope)
            session = f"session{i}"
            self.store.record_context(session, build(self.store, self.scope)[1], self.scope)
            self.store.claim(session)
            self.store.bound(op, "native")
            self.assertEqual((await preview.snapshot())["phase"], "thinking")
            self.store.settle(op, "completed", [{"messageId": "review-short-" + str(i)*32,
                                                 "text": content}], source="core")
            self.core.active = None
            packet = await preview.snapshot()
            self.assertEqual(preview.reviewed_speech_ms(), duration)
            self.assertEqual(packet["phase"], "speaking")
            self.assertEqual(packet["expires_at"], preview.until)
            shorter = dict(packet, phase="idle", expires_at=preview.until-100)
            self.assertEqual(preview.present(shorter)["expires_at"], shorter["expires_at"])
        await preview.retire()

    async def test_bound_desktop_survives_absent_review_operation(self):
        self.surface()
        self.core.schema = True
        preview = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 1, "a"*64)
        self.store.submit("next", "private", scope=self.scope)
        self.assertEqual((await preview.snapshot())["phase"], "listening")
        await preview.retire()

    async def test_cancelled_turn_never_speaks(self):
        self.surface()
        preview = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 1, "a"*64)
        self.core.schema = True
        self.core.active = self.core.review_operation = "cancelled"
        self.store.submit("cancelled", "private", scope=self.scope)
        self.assertEqual((await preview.snapshot())["phase"], "listening")
        from aetheria_m0.history import build
        self.store.record_context("session", build(self.store, self.scope)[1], self.scope)
        self.store.claim("session")
        self.store.settle("cancelled", "cancelled", [], source="core")
        self.assertEqual((await preview.snapshot())["phase"], "idle")
        await preview.retire()

    def test_exclusive_handoff_preserves_session_and_revokes_claim(self):
        pet = "a" * 32
        metal = "metal-" + pet
        self.change()
        self.due(surface=pet)
        event = self.surface(surface=pet)["event_id"]
        self.surface("claim", surface=pet, event_id=event)
        key = dev_metal.binding(self.core)
        self.assertEqual(self.surface(surface=metal), {})
        self.assertEqual(self.proactive.presence.surface, pet)
        self.surface("retire", surface=pet)
        self.surface(surface=metal)
        self.assertEqual(dev_metal.binding(self.core), key)
        self.assertEqual(self.proactive.presence.surface, metal)
        self.assertIsNone(self.proactive.open_event())
        self.assertFalse(self.surface("validate", surface=pet, event_id=event))
        self.assertEqual(self.proactive.gate(self.proactive.presence, self.proactive.settings(self.scope),
                                             self.wall, self.mono), "surface_unavailable")
        self.surface("retire", surface=metal)
        self.surface(surface=pet)
        self.assertEqual(dev_metal.binding(self.core), key)
        self.assertIsNone(self.proactive.open_event())

    async def test_desktop_claim_requires_validation_and_fresh_frame(self):
        from aetheria_m0.identity import now_ms, Rejected
        from aetheria_m0.proactive import STAGES

        self.wall = now_ms()
        self.change()
        self.age(3599000)
        pet = "a"*32
        surface = "metal-" + pet
        self.surface(surface=surface)
        preview = dev_metal.BoundProjection(self.core, dev_metal.binding(self.core), 1, "b"*64)
        preview.companion_surface = None
        receipt = self.proactive.desktop = preview.receipt = dev_metal.DesktopReceipt(preview)
        self.age(1000)
        receipt.observe(None, dict(desktop=True, visible=True, gesture="idle", phase="idle", pid=42,
                                   anchor=[1,2,40,50,1], acceptedSequence=0, window=3,
                                   binding=preview.binding, wall=now_ms()))
        self.proactive.tick()
        event = self.surface(surface=surface)["event_id"]
        key = dict(event_id=event, surface=surface)
        self.assertEqual(self.surface("claim", **key)["status"], "claimed")
        self.assertIsNone(await preview.snapshot())
        self.assertTrue(self.surface("validate", **key)["valid"])
        packet = await preview.snapshot()
        self.assertEqual(packet["invite"], {"event_id":event})
        self.assertEqual(len(packet), 8)
        self.assertNotIn("message", json.dumps(packet))
        for resource in ("default/认真", "metal/invite-redraw"):
            with self.assertRaises(Rejected):
                self.surface("settle", **key, action="displayed", stages=STAGES,
                             visual=dict(resource=resource, fallback=False, digest="a"*64))
        receipt.invalidate()
        self.assertIsNone(self.proactive.open_event())
        self.assertIsNone(await preview.snapshot())
        await preview.retire()
