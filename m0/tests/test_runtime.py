import asyncio
from contextlib import suppress
import os
from pathlib import Path
import signal
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.__main__ import request
from aetheria_m0.store import Rejected, Store, VERSION
from aetheria_m0.wire import FRAME, ProtocolError, receive, send


class StoreTests(unittest.TestCase):
    def test_receipt_does_not_settle_turn_and_queue_is_retained(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.sqlite"
            store = Store(path)
            store.submit("a", "synthetic")
            store.submit("b", "next")
            self.assertEqual(store.claim("session"), ("a", "synthetic", None))
            store.bound("a", "message")
            store.turn("a", 1)
            store.tool("a", "call")
            store.close()

            store = Store(path)
            try:
                store.interrupted()
                old = store.get("a")
                self.assertEqual(old["turn_state"], "unknown")
                self.assertEqual(old["effect_state"], "unknown")
                proof = {"state": "succeeded", "source": "dsh-session-log", "eventSeq": 7}
                store.receipt("a", "wrong-call", proof)
                self.assertEqual(store.get("a"), old)
                store.receipt("a", "call", proof)
                self.assertEqual((store.get("a")["turn_state"], store.get("a")["effect_state"]),
                                 ("unknown", "succeeded"))
                store.submit("a", "synthetic")
                self.assertEqual(store.claim("new-session"), ("b", "next", None))
                self.assertIsNone(store.claim("new-session"))
                with self.assertRaisesRegex(Rejected, "id_conflict"):
                    store.submit("a", "different")
            finally:
                store.close()

    def test_rejects_newer_schema(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "test.sqlite"
            db = sqlite3.connect(path)
            db.execute(f"PRAGMA user_version={VERSION + 1}")
            db.close()
            with self.assertRaisesRegex(Rejected, "unsupported_version"):
                Store(path)


class WireTests(unittest.IsolatedAsyncioTestCase):
    async def test_oversize_input_and_truncated_frame(self):
        for payload in (b"x" * (FRAME + 1) + b"\n", b'{"id":1}'):
            reader = asyncio.StreamReader(limit=FRAME)
            reader.feed_data(payload)
            reader.feed_eof()
            with self.assertRaises(ProtocolError):
                await receive(reader)

    async def test_stalled_write_has_deadline(self):
        class SlowWriter:
            def write(self, data):
                self.data = data

            async def drain(self):
                await asyncio.Future()

        writer = SlowWriter()
        with patch("aetheria_m0.wire.IO_TIMEOUT", 0.03), self.assertRaises(TimeoutError):
            await send(writer, {"data": "value"})
        self.assertTrue(writer.data.endswith(b"\n"))


class HostTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory(prefix="aeth-test-", dir="/tmp")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.proc = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "aetheria_m0", "--state", str(self.root), "start", "--adapter", "mock",
            stderr=asyncio.subprocess.PIPE,
        )
        self.addAsyncCleanup(self.stop)
        self.baseline = await self.poll("status", lambda row: row["runtime"] == "ready")

    async def stop(self):
        if self.proc.returncode is None:
            with suppress(EOFError, OSError, ProtocolError):
                await request(self.root, "stop")
            try:
                await asyncio.wait_for(self.proc.wait(), 8)
            except TimeoutError:
                self.proc.kill()
                await self.proc.wait()

    async def poll(self, method, predicate, **fields):
        async with asyncio.timeout(10):
            while True:
                try:
                    row = await request(self.root, method, **fields)
                    if predicate(row):
                        return row
                except (EOFError, OSError, ProtocolError):
                    pass
                await asyncio.sleep(0.04)

    async def live(self, op):
        return await self.poll("events", lambda row: row["deltas"], operation=op, after=0)

    async def test_automatic_queue_runs_after_cancel_and_late_cancel_is_rejected(self):
        await request(self.root, "submit", operation="a", text="hold")
        await self.live("a")
        await request(self.root, "submit", operation="b", text="synthetic")
        self.assertTrue((await request(self.root, "cancel", operation="a"))["accepted"])
        first = await self.poll("get", lambda row: row["turn_state"] == "cancelled", operation="a")
        second = await self.poll("get", lambda row: row["turn_state"] == "completed", operation="b")
        self.assertEqual(first["session"], second["session"])
        self.assertLess(first["turn"], second["turn"])
        self.assertFalse((await request(self.root, "cancel", operation="a"))["accepted"])

    async def test_core_crash_keeps_host_and_pending_input(self):
        await request(self.root, "submit", operation="a", text="hold")
        await self.live("a")
        await request(self.root, "submit", operation="b", text="sensitive-fixture-text")
        os.kill(self.baseline["core_pid"], signal.SIGKILL)
        recovered = await self.poll("status", lambda row: row.get("core_pid") not in (None, self.baseline["core_pid"]))
        self.assertEqual(recovered["host_pid"], self.baseline["host_pid"])
        await self.poll("get", lambda row: row["turn_state"] == "completed", operation="b")
        old = await request(self.root, "get", operation="a")
        self.assertEqual(old["turn_state"], "unknown")
        self.assertEqual(await request(self.root, "submit", operation="a", text="hold"), old)
        await self.stop()
        logs = await self.proc.stderr.read()
        self.assertIn(b"host_core_lost", logs)
        self.assertNotIn(b"sensitive-fixture-text", logs)
        self.assertNotIn(os.fsencode(self.root), logs)

    async def test_scoped_queue_archive_and_runtime_rotation(self):
        async def scope():
            character = await request(self.root, "character_create", profile={"display_name": "Same"})
            chat = await request(self.root, "conversation_create", character_id=character["character_id"])
            return {key: chat[key] for key in ("character_id", "conversation_id")}

        a, b = await scope(), await scope()
        await request(self.root, "submit", operation="old", text="hold", **a)
        await self.poll("events", lambda row: row["deltas"], operation="old", after=0, **a)
        await request(self.root, "submit", operation="withdrawn", text="kept as history", **a)
        listed = await request(self.root, "conversation_list", character_id=a["character_id"])
        self.assertEqual([r["conversation_id"] for r in listed["items"]], [a["conversation_id"]])
        with self.assertRaisesRegex(ProtocolError, "not_found"):
            await request(self.root, "conversation_status", character_id=b["character_id"],
                          conversation_id=a["conversation_id"])
        with self.assertRaisesRegex(ProtocolError, "invalid_request"):
            await request(self.root, "conversation_list", character_id=a["character_id"], after=1)
        current = await request(self.root, "conversation_status", **a)
        turn_id = (await request(self.root, "get", operation="old", **a))["turn_id"]
        self.assertEqual(current["current"], {"operation": "old", "turn_id": turn_id, "state": "running"})
        fields = dict(operation="old", turn_id=turn_id, **a)
        self.assertEqual((await request(self.root, "stream_prefix", **fields))["prefix"], {"text": "mock", "cursor": 4})
        for wrong in (fields | b, fields | {"turn_id": "unrelated"}):
            with self.assertRaisesRegex(ProtocolError, "not_found"):
                await request(self.root, "stream_prefix", **wrong)
        self.assertGreater(current["history_seq"], 0)
        # The interrupt flag is local to a conversation and cannot stop another role's turn.
        await request(self.root, "submit", operation="future", text="next", interrupt=True, **b)
        self.assertEqual((await request(self.root, "get", operation="old", **a))["turn_state"], "running")
        archived = await request(self.root, "character_archive", character_id=a["character_id"], expected_version=1)
        self.assertIsNone((await request(self.root, "stream_prefix", **fields))["prefix"])
        await request(self.root, "character_restore", character_id=a["character_id"], expected_version=archived["version"])
        self.assertEqual((await request(self.root, "get", operation="old", **a))["turn_state"], "running")
        self.assertIsNone((await request(self.root, "stream_prefix", **fields))["prefix"])
        self.assertEqual((await request(self.root, "get", operation="withdrawn", **a))["turn_state"], "cancelled")
        with self.assertRaisesRegex(ProtocolError, "not_found"):
            await request(self.root, "cancel", operation="old", **b)
        self.assertTrue((await request(self.root, "cancel", operation="old", **a))["accepted"])
        first = await self.poll("get", lambda row: row["turn_state"] == "cancelled", operation="old", **a)
        second = await self.poll("get", lambda row: row["turn_state"] == "completed", operation="future", **b)
        self.assertNotEqual(first["session"], second["session"])
        self.assertEqual((await request(self.root, "status"))["context"]["scope"]["conversation_id"],
                         b["conversation_id"])

    async def test_conversation_resume_does_not_restore_archived_prefix(self):
        char = await request(self.root, "character_create", profile={"display_name": "stream"})
        conv = await request(self.root, "conversation_create", character_id=char["character_id"])
        scope = {key: conv[key] for key in ("character_id", "conversation_id")}
        turn = await request(self.root, "submit", operation="resume", text="hold", **scope)
        target = dict(operation="resume", turn_id=turn["turn_id"], **scope)
        await self.poll("stream_prefix", lambda row: row["prefix"], **target)
        await request(self.root, "conversation_archive", **scope)
        await request(self.root, "conversation_resume", **scope)
        self.assertIsNone((await request(self.root, "stream_prefix", **target))["prefix"])
        self.assertEqual((await request(self.root, "get", operation="resume", **scope))["turn_state"], "running")

    async def test_one_host_owns_the_state_directory(self):
        other = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-m", "aetheria_m0", "--state", str(self.root), "start", "--adapter", "mock",
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(other.communicate(), 5)
        self.assertEqual(other.returncode, 1)
        self.assertEqual(stderr, b"host_running\n")
        self.assertEqual((await request(self.root, "status"))["core_pid"], self.baseline["core_pid"])

    async def test_slow_and_oversize_connections_do_not_block_status(self):
        path = self.root / "host.sock"
        slow_reader, slow = await asyncio.open_unix_connection(path, limit=FRAME)
        reader, noisy = await asyncio.open_unix_connection(path, limit=FRAME)
        try:
            noisy.write(b"x" * (FRAME + 1) + b"\n")
            with suppress(OSError):
                await noisy.drain()
            self.assertEqual((await request(self.root, "status"))["runtime"], "ready")
            self.assertEqual(await asyncio.wait_for(slow_reader.read(1), 4), b"")
            with suppress(ConnectionResetError):
                self.assertEqual(await asyncio.wait_for(reader.read(1), 2), b"")
        finally:
            for writer in (slow, noisy):
                writer.close()
                with suppress(OSError):
                    await writer.wait_closed()
