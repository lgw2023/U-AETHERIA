"""Retired replies remain local history and cannot enter recovery as new speech."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from aetheria_m0.history import build
from aetheria_m0.identity import new_id
from aetheria_m0.store import Store
from aetheria_m0.text_recovery import reconcile_formats
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class Retirement(unittest.IsolatedAsyncioTestCase):
    async def test_retired_route_stops_before_evidence_lookup(self):
        for schema in (None, "grounded_reply_v1", "grounded_reply_v2", "grounded_reply_v3"):
            core = SimpleNamespace(live=SimpleNamespace(public={"reply_schema": schema}), store=Mock())
            self.assertEqual(await reconcile_formats(core, offline=True), [])
            self.assertEqual(core.store.mock_calls, [])

    def test_history_fact_withdrawal_and_tombstone_survive_reopen(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "core.sqlite"
            with patch("aetheria_m0.store.VERSION", 28), closing(Store(path)) as old:
                _, scope = new_conversation(old)
                char = scope.character_id
                event = source(old, scope, new_id(), "我喜欢咖啡", reply="听起来不错。")
                cid = old.memory.extract(char, event)["candidate_id"]
                mid = old.memory.review(char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
                with old.db:
                    old.db.execute("INSERT INTO assisted_versions VALUES (?,?,?,1)", (*scope[:2], mid))
                    old.db.execute("INSERT INTO assisted_recall VALUES (?,1,?,'old','old',1,0)", (mid, new_id()))
            with closing(Store(path)) as store:
                self.assertIn("听起来不错。", str(build(store, scope)[0]["turns"]))
                item, = store.retrieval.search(char, {"memory_type": "fact"}, None, 5, owner_review=True)["items"]
                self.assertIn("咖啡", item["content"])
                self.assertFalse(store.db.execute("SELECT 1 FROM eligible_assisted_recall").fetchone())
                store.memory.review(char, mid, new_id(), dict(action="forget", expected_version=1))
            with closing(Store(path)) as store:
                self.assertEqual(store.retrieval.search(char, {}, None, 5, owner_review=True)["items"], [])
                self.assertTrue(store.db.execute("SELECT 1 FROM memory_tombstones WHERE memory_id=?", (mid,)).fetchone())
                self.assertEqual(store.db.execute("SELECT enabled FROM assisted_recall WHERE memory_id=?", (mid,)).fetchone()[0], 0)
                self.assertFalse(store.db.execute("PRAGMA foreign_key_check").fetchall())
