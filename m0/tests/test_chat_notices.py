"""Exercise the private chat watch without involving a real provider."""
import asyncio
from contextlib import closing, suppress
import os
from pathlib import Path
import signal
import sys
import tempfile
import unittest

from aetheria_m0.__main__ import request
from aetheria_m0.chat_notices import METHOD, QUEUE_LIMIT, Subscriber
from aetheria_m0.host import SOCKET
from aetheria_m0.store import CoreConnection, Store
from aetheria_m0.wire import receive, send
from m0.tests.integration import eventually

ROOT = Path(__file__).resolve().parents[2]


class CommitTests(unittest.TestCase):
    def test_invalidation_survives_commit_only(self):
        events = []
        with tempfile.TemporaryDirectory() as root, closing(
            Store(Path(root) / "core.sqlite", connection=CoreConnection)
        ) as store:
            store.db.watch_chat(lambda *, reset: events.append(reset))
            store.identity.create({"display_name": "Synthetic role"})
            self.assertEqual(events, [True])
            events.clear()
            with self.assertRaises(ValueError), store.db:
                store.db.execute("UPDATE characters SET state=state")
                raise ValueError("roll back writes")
            self.assertEqual(events, [])
            # A read and unmatched update do not wake a subscriber.
            with store.db:
                store.db.execute("SELECT 1")
                store.db.execute("UPDATE characters SET state='archived' WHERE 0")
            self.assertEqual(events, [])
            self.assertEqual(store.db.execute("PRAGMA user_version").fetchone()[0], 25)


class NoticeTests(unittest.IsolatedAsyncioTestCase):
    async def test_cursor_gap_and_slow_reader_retire(self):
        for cursors in ((2,), range(1, QUEUE_LIMIT + 2)):
            peer = Subscriber("test-epoch", 0)
            for cursor in cursors:
                peer.offer(dict(event=METHOD, cursor=cursor, epoch="test-epoch", reset=False))
            self.assertTrue(peer.closed.is_set())
            self.assertLessEqual(peer.queue.qsize(), QUEUE_LIMIT)

    async def test_subscription_isolated_from_rpc_and_core_restart(self):
        with tempfile.TemporaryDirectory(prefix="a42t-", dir=os.environ.get("TMPDIR")) as path:
            root = Path(path)
            host = await asyncio.create_subprocess_exec(
                sys.executable, "-B", "-m", "aetheria_m0", "--state", path, "start",
                "--adapter", "mock", cwd=ROOT, stderr=asyncio.subprocess.DEVNULL)

            async def connect(**fields):
                reader, writer = await asyncio.open_unix_connection(root / SOCKET)
                self.addCleanup(writer.close)
                await send(writer, {"method": METHOD, **fields})
                return reader, await asyncio.wait_for(receive(reader), 3)

            try:
                status = await eventually(lambda: request(root, "status"),
                                          lambda row: row["runtime"] == "ready", "Mock Core not ready")
                _, rejected = await connect(version=1, unknown={})
                self.assertEqual(rejected, {"error": "invalid_request"})
                reader, first = await connect(version=1)
                self.assertEqual(first["version"], 1)
                self.assertEqual(first["epoch"], status["generation"])
                role = await request(root, "character_create", profile={"display_name": "Synthetic role"})
                frame = await asyncio.wait_for(receive(reader), 3)
                self.assertEqual(frame, dict(event=METHOD, epoch=first["epoch"],
                                             cursor=first["cursor"] + 1, reset=True))
                conversation = await request(root, "conversation_create", character_id=role["character_id"])
                scope = {key: conversation[key] for key in ("character_id", "conversation_id")}
                snapshot = await request(root, "conversation_status", chat_notice_version=1, **scope)
                fence = {"chat_revision": snapshot["chat_revision"], "core_epoch": first["epoch"]}
                self.assertTrue((await request(root, "chat_snapshot_fence", **fence))["current"])
                await request(root, "submit", operation="notices-fixture", text="synthetic", **scope)
                await eventually(lambda: request(root, "get", operation="notices-fixture", **scope),
                                 lambda row: row["turn_state"] == "completed", "Mock reply did not settle")
                self.assertFalse((await request(root, "chat_snapshot_fence", **fence))["current"])

                os.kill(status["core_pid"], signal.SIGKILL)
                await asyncio.wait_for(reader.read(), 5)
                restarted = await eventually(lambda: request(root, "status"),
                                             lambda row: row.get("generation") not in (None, first["epoch"]),
                                             "Core did not rotate epoch")
                _, fresh = await connect(version=1)
                self.assertEqual(fresh["epoch"], restarted["generation"])
                self.assertFalse((await request(root, "chat_snapshot_fence", **fence))["current"])
            finally:
                with suppress(EOFError, OSError):
                    await request(root, "stop")
                if host.returncode is None:
                    await asyncio.wait_for(host.wait(), 10)
                self.assertEqual(host.returncode, 0)


if __name__ == "__main__":
    unittest.main()
