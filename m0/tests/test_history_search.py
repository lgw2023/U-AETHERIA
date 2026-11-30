from types import SimpleNamespace
import unittest

from aetheria_m0.core import Core
from aetheria_m0.history_search import SCAN_BYTES
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation, complete


class HistorySearchTests(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)
        _, self.scope = new_conversation(self.store)
        self.parent = dict(owner_id=self.scope.owner_id, character_id=self.scope.character_id)
        self.remote = new_conversation(self.store)[1]

    def search(self, query="字", **fields):
        return self.core.domain_command("conversation_search", dict(self.parent, query=query, speaker="all", **fields))

    def locate(self, hit, **fields):
        return self.core.domain_command("conversation_locate", dict(self.scope._asdict(), target=hit["target"], **fields))

    def test_chunk_overlap_identity_literal_scope_and_stable_snapshot(self):
        text = "x" * (SCAN_BYTES-2) + "字%_\\Dé"
        complete(self.store, self.scope, "a", text, "字%_\\Dé")
        complete(self.store, self.remote, "hidden", text, text)
        first = self.search(" 字%_\\Dé ")
        self.assertEqual([r["operation"] for r in first["items"]], ["a"])
        self.assertEqual(first["scanned_bytes"], SCAN_BYTES)
        row = self.search("字%_\\Dé", cursor=first["next_cursor"])["items"][0]
        self.assertEqual(row["kind"], "user")
        page = self.locate(row)["page"]
        original, = [r for r in page["items"] if r["message_id"] == row["message_id"]]
        self.assertEqual(original["content_omitted"], 1)
        self.assertEqual(self.search("dé")["items"], [])
        for change in (dict(owner_id="elsewhere"), dict(character_id=self.remote.character_id, cursor=first["next_cursor"]),
                       dict(conversation_id=self.remote.conversation_id), dict(speaker="invalid"), dict(extra=True)):
            with self.subTest(change=change), self.assertRaises(Rejected):
                req = dict(self.parent, query="字", speaker="all")
                self.core.domain_command("conversation_search", {**req, **change})
        for query in ("　 ", "a"*129, "\ud800"):
            with self.assertRaises(Rejected):
                self.search(query)
        for key in ("operation", "turn_id", "seq", "message_id", "signature"):
            with self.assertRaisesRegex(Rejected, "invalid_cursor"):
                self.locate(dict(target={**row["target"], key:42}))
        with self.assertRaisesRegex(Rejected, "invalid_cursor"):
            self.search("另一查询", cursor=first["next_cursor"])

    def test_literals_boundaries_and_other_owner(self):
        query = "🌱" * 128
        complete(self.store, self.scope, "text", "Café " + query, "Café %_\\ 内  部")
        self.store.record("text", "tool", "tool_result", "core", content="工具正文")
        self.store.db.execute("UPDATE conversations SET title='只在标题'")
        self.assertEqual([r["kind"] for r in self.search("Café")["items"]], ["user"])
        assistant, = self.search("Café")["items"]
        self.assertEqual((assistant["kind"], assistant["occurred_at"]), ("assistant", 42))
        self.assertIsNone(self.search(query)["items"][0]["occurred_at"])
        for needle in ("CafE", "café", "工具正文", "只在标题", "内 部", "%X"):
            self.assertEqual(self.search(needle)["items"], [])
        for needle in ("%_\\", "内  部", "　" + query + "\t"):
            self.assertEqual(len(self.search(needle)["items"]), 1)
        with self.assertRaises(Rejected):
            self.search(query + "a")
        other = Store(":memory:")
        self.addCleanup(other.close)
        _, scope = new_conversation(other)
        complete(other, scope, "text", "Café " + query, "Café %_\\ 内  部")
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            self.search("Café", owner_id=scope.owner_id)

    def test_archive_cycles_permission_restart_and_new_messages(self):
        complete(self.store, self.scope, "base", "字", "字")
        for i in range(131):
            self.store.record("base", str(i), "assistant", "core", content="x")
        args = dict(conversation_id=self.scope.conversation_id)
        blank = self.search(**args)
        self.assertEqual(blank["items"], [])
        cursor = blank["next_cursor"]
        self.store.record("base", "new", "assistant", "core", content="字")
        self.store.db.execute("UPDATE conversations SET title='另一个标题'")
        hits = self.search(cursor=cursor, **args)["items"]
        self.assertEqual(len(hits), 2)
        self.assertTrue(all(r["title"] == "另一个标题" for r in hits))
        self.assertEqual(len(self.search()["items"]), 1)
        self.store.db.commit()
        for state in ("archived", "active"):
            self.store.conversations.set_state(self.scope, state, self.store.withdraw_queued)
            with self.assertRaisesRegex(Rejected, "invalid_cursor"):
                self.search(cursor=cursor, **args)
            with self.assertRaisesRegex(Rejected, "invalid_cursor"):
                self.locate(hits[0])
            self.assertEqual(self.search()["items"][0]["state"], state)
        cursor = self.search()["next_cursor"]
        self.store.identity.set_state(self.scope.character_id, "archived", 1, self.store.withdraw_queued)
        with self.assertRaisesRegex(Rejected, "invalid_cursor"):
            self.search(cursor=cursor)
        cursor = self.search()["next_cursor"]
        from aetheria_m0.conversation import Conversations
        self.store.conversations = Conversations(self.store.db, self.store.identity)
        with self.assertRaisesRegex(Rejected, "invalid_cursor"):
            self.search(cursor=cursor)

    def test_role_watermark_stays_valid_when_target_conversation_grows(self):
        b = self.store.conversations.create(self.scope.character_id)
        sibling = self.store.conversations.scope(self.scope.character_id, b["conversation_id"])
        complete(self.store, self.scope, "a", "查询", "回复")
        for i in range(29):
            self.store.record("a", str(i), "assistant", "core", content="邻近记录")
        complete(self.store, sibling, "b", "更晚的消息", "回复")
        hit, = self.search("查询")["items"]
        page = self.locate(hit)["page"]
        self.assertLess(page["as_of"], hit["target"]["as_of"])
        self.store.record("a", "after", "assistant", "core", content="刷新后才可见")
        following = self.locate(hit, cursor=page["newer"])["page"]
        self.assertEqual(following["as_of"], page["as_of"])
        self.assertTrue(all(r["seq"] <= page["as_of"] for r in following["items"]))

    def test_byte_deferred_hit_and_null_body(self):
        from unittest.mock import patch
        complete(self.store, self.scope, "byte", "命中", "命中")
        self.store.record("byte", "empty", "assistant", "core", content=None)
        with patch("aetheria_m0.history_search.PAGE_BYTES", 3000):
            first = self.search("命中")
            self.assertEqual(len(first["items"]), 1)
            second = self.search("命中", cursor=first["next_cursor"])
            self.assertEqual(len(second["items"]), 1)
            self.assertIsNone(second["next_cursor"])
            self.assertNotEqual(first["items"][0]["message_id"], second["items"][0]["message_id"])

    def test_forgotten_source_remains_searchable_and_suppressed(self):
        char = self.scope.character_id
        complete(self.store, self.scope, "drink", "我喜欢咖啡", "好的")
        hit, = self.search("咖啡")["items"]
        target = hit["target"]
        source, = [r["source_event_id"] for r in self.locate(hit)["page"]["items"] if r["message_id"] == target["message_id"]]
        candidate = self.store.memory.extract(char, source)["candidate_id"]
        accepted = self.store.memory.review(char, candidate, "accept", {"action":"accept", "expected_version":1})
        self.store.memory.review(char, accepted["memory_id"], "forget", {"action":"forget", "expected_version":1})
        hit_again, = self.search("咖啡")["items"]
        self.assertEqual(hit_again["target"], target)
        self.locate(hit_again)
        with self.assertRaises(Rejected):
            self.store.memory.extract(char, source)
