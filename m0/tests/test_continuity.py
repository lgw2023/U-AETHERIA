"""Revocation and provenance checks on the ordinary ledger, including a prepared snapshot."""
from dataclasses import asdict, replace
import json
import unittest
from unittest.mock import patch

from aetheria_m0 import continuity, history
from aetheria_m0.assisted_memory import hash_text
from aetheria_m0.hybrid_recall import Recall
from aetheria_m0.identity import new_id, now_ms
from aetheria_m0.memory import digest
from aetheria_m0.schema_v2 import Decision
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import RECIPIENT, ROUTE, LiveMemoryContextRequest, setup
from m0.tests.test_memory import scopes_card, source


class Continuity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.engine = Recall(None)
        self.addCleanup(self.engine.close)
        self.db = self.store.db
        self.first = setup(self.store)
        self.scope = scopes_card(self.store, self.first.character_id)
        self.request = LiveMemoryContextRequest(self.scope, "上次那本书叫啥？", RECIPIENT, ROUTE)
        self.store.cognitive.assisted_binding = lambda *args, **kw: ("binding",)
        route = patch.object(self.store, "live_route", return_value=ROUTE)
        self.route = route.start()
        self.addCleanup(route.stop)
        self.bound = dict(continuity="owner_history_v1", chat_recipient=digest(asdict(RECIPIENT)),
                          follow_character=True, chat_binding="binding", discovery_rules="memory_batch_v1")
        self.sid = self.open_scope(self.first)

    def open_scope(self, scope):
        sid = new_id()
        self.db.execute("UPDATE cognition_scopes SET mode='closed'")
        self.db.execute("INSERT INTO cognition_scopes VALUES (?,?,?,?,1,1,1,'local',0,0,?)",
                        (sid, *scope, self.store.memory.owner_actor()))
        self.db.execute("INSERT INTO continuous_grants VALUES (?,?,?,?,1,0,0,0,1)",
                        (sid, sid, digest(self.bound), json.dumps(self.bound)))
        self.db.commit()
        return sid

    def add(self, scope, sid, text):
        event = source(self.store, scope, new_id(), text)
        with self.db:
            self.db.execute("INSERT OR IGNORE INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, sid, sid, hash_text(text), now_ms()+60000))
        return event

    async def ask(self, request=None):
        request = request or self.request
        ready = await self.engine.prepare(self.store, request, Decision())
        return self.store.cognitive.build_live_memory(request, schema_query=Decision(), prepared=ready)

    async def test_cross_session_ordinary_history_and_snapshot_revocation(self):
        self.add(self.first, self.sid, "那本书的名字是晨间灯塔。")
        self.add(self.first, self.sid, "只看这一条，暗号是白帆。")
        self.add(self.first, self.sid, "我的银行卡密码是123456。")
        self.open_scope(self.scope)
        snap = await self.ask()
        self.assertEqual(snap.document["episodes"][0]["excerpts"], ["那本书的名字是晨间灯塔。"])
        self.assertFalse(snap.document["turns"])
        self.assertNotIn("灯塔", json.dumps(snap.manifest, ensure_ascii=False))
        self.assertTrue(history.snapshot_live(self.store, self.scope, snap.metadata, recipient=RECIPIENT))
        for text in ("别翻记录，回答这句", "我的银行卡密码是123456。"):
            self.assertNotIn("episodes", (await self.ask(replace(self.request, user_input=text))).document)
        for sql in ("UPDATE continuous_grants SET enabled=0",
                    "UPDATE cognition_scopes SET mode='paused' WHERE mode='local'",
                    "UPDATE conversation_turns SET withdrawn_at=1",
                    "UPDATE conversations SET context_generation=2",
                    "UPDATE characters SET permission_version=2",
                    "UPDATE conversations SET state='archived' WHERE id IN (SELECT conversation_id FROM conversation_turns)"):
            with self.subTest(sql=sql):
                self.db.execute("SAVEPOINT mutation")
                self.db.execute(sql)
                self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata, recipient=RECIPIENT))
                self.assertNotIn("episodes", (await self.ask()).document)
                self.db.execute("ROLLBACK TO mutation")
                self.db.execute("RELEASE mutation")

    async def test_no_cross_account_or_character_and_no_stale_route(self):
        self.add(self.first, self.sid, "一只灰色小鸟落在了窗沿。")
        self.open_scope(self.scope)
        key = continuity.grant(self.store, self.request)
        for index in (0, 1, 2):
            parts = list(self.scope)
            parts[index] = new_id()
            req = replace(self.request, scope=type(self.scope)(*parts))
            self.assertFalse(tuple(continuity.sources(self.store, req, key)))
        self.route.return_value = dict(ROUTE, grant="new")
        self.assertNotIn("episodes", (await self.ask()).document)

    async def test_older_literal_recall_and_four_recent_episodes(self):
        self.add(self.first, self.sid, "那本书的名字是晨间灯塔。")
        for i in range(5):
            chat = scopes_card(self.store, self.scope.character_id)
            self.add(chat, self.open_scope(chat), f"小朋友们画了第{i}幅插图。")
        self.open_scope(self.scope)
        notes = (await self.ask()).document["episodes"]
        self.assertEqual(sum(r["kind"] == "episode" for r in notes), 4)
        self.assertIn("晨间灯塔", next(r for r in notes if r["kind"] == "excerpt")["excerpts"][0])

    async def test_ordinary_pending_is_recallable_but_restricted_rejected_and_forgotten_are_not(self):
        event = self.add(self.first, self.sid, "我喜欢红茶")
        self.open_scope(self.scope)
        old = await self.ask()
        self.assertIn("episodes", old.document)
        memory, char = self.store.memory, self.scope.character_id
        # Simulate manual review taking the unspent queue item before an extractor sends.
        with self.db:
            self.db.execute("DELETE FROM memory_inbox WHERE source_event_id=? AND batch_id IS NULL", (event,))
        cid = memory.extract(char, event)["candidate_id"]
        # Restore the authorized history reference independently of the card.
        with self.db:
            self.db.execute("UPDATE cognition_scopes SET mode='closed'")
            self.db.execute("UPDATE cognition_scopes SET mode='local' WHERE id=?", (self.sid,))
            self.db.execute("UPDATE continuous_grants SET enabled=1 WHERE id=?", (self.sid,))
            self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, self.sid, self.sid, hash_text("我喜欢红茶"), now_ms()+60000))
        self.open_scope(self.scope)
        self.assertTrue(history.snapshot_live(self.store, self.scope, old.metadata, recipient=RECIPIENT))
        self.assertIn("红茶", str((await self.ask()).document["episodes"]))
        for clause in ("sensitivity='restricted'", "status='rejected'"):
            self.db.execute("SAVEPOINT veto")
            self.db.execute("UPDATE memory_candidates SET " + clause + " WHERE id=?", (cid,))
            self.assertFalse(history.snapshot_live(self.store, self.scope, old.metadata, recipient=RECIPIENT))
            self.db.execute("ROLLBACK TO veto")
            self.db.execute("RELEASE veto")
        mid = memory.review(char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        memory.review(char, mid, new_id(), dict(action="forget", expected_version=1))
        self.assertFalse(history.snapshot_live(self.store, self.scope, old.metadata, recipient=RECIPIENT))
        self.assertNotIn("episodes", (await self.ask()).document)

    async def test_paired_retrieval_never_extracts_reply_and_forget_revokes_both(self):
        from aetheria_m0 import care
        text = "我喜欢红茶"
        reply = "我推荐《浮光集》，2027-01-02 上架，也许你会喜欢绿茶。"
        event = source(self.store, self.first, new_id(), text, reply=reply)
        with self.db:
            self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, self.sid, self.sid, hash_text(text), now_ms()+60000))
            care.write(self.db, self.first, "dialogue", purpose="paired_history_v2",
                       permission=1, binding=digest(self.bound), through=0)
        self.open_scope(self.scope)
        request = replace(self.request, user_input="浮光集")
        snap = await self.ask(request)
        pair = snap.document["episodes"][0]["excerpts"][0]
        self.assertEqual(pair, [{"role": "user", "text": text}, {"role": "assistant", "text": reply}])
        self.assertNotIn(reply, str(snap.manifest))
        grant = continuity.grant(self.store, request)
        line, = continuity.sources(self.store, request, grant, include_current=True)
        self.assertEqual((line.text, line.reply), (text, ""))
        self.assertTrue(history.snapshot_live(self.store, self.scope, snap.metadata, recipient=RECIPIENT))
        for change in ("UPDATE conversation_turns SET withdrawn_at=1", "UPDATE continuous_grants SET enabled=0",
                       "DELETE FROM proactive_receipts", "UPDATE conversations SET context_generation=2"):
            self.db.execute("SAVEPOINT veto")
            self.db.execute(change)
            self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata, recipient=RECIPIENT))
            self.assertNotIn(reply, str((await self.ask(request)).document))
            self.db.execute("ROLLBACK TO veto")
            self.db.execute("RELEASE veto")
        with self.db:
            self.db.execute("DELETE FROM memory_inbox WHERE source_event_id=?", (event,))
        memory, char = self.store.memory, self.scope.character_id
        cid = memory.extract(char, event)["candidate_id"]
        mid = memory.review(char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        memory.review(char, mid, new_id(), dict(action="forget", expected_version=1))
        self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata, recipient=RECIPIENT))
        self.assertNotIn("episodes", (await self.ask(request)).document)

    def test_pair_policy_is_not_the_extractor_policy(self):
        for text in ("有点焦虑", "咖啡馆地址在青鸟路六号", "上传文件", "执行命令"):
            self.assertTrue(continuity.allowed_pair(dict(content=text, reply="聊聊" + text)))
        for text in ("门禁是青叶", "私密消息", "api_key=example", "Bearer x", "密钥", "银行卡", "病历", "薪资"):
            for a, b in ((text, "好"), ("好", text)):
                self.assertFalse(continuity.allowed_pair(dict(content=a, reply=b)))

    async def test_pair_isolation_on_either_side_and_old_assistant_literal(self):
        from aetheria_m0 import care
        with self.db:
            care.write(self.db, self.first, "dialogue", purpose="paired_history_v2",
                       permission=1, binding=digest(self.bound), through=0)
        for private in ("病历号12345", "口令是青叶", "门禁码12345", "薪资八千", "银行卡号12345",
                        "只看这一条，橘子", "这条不要记，橘子"):
            for user, reply in ((private, "回声"), ("普通输入", private)):
                event = source(self.store, self.first, new_id(), user, reply=reply)
                with self.db:
                    self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                                    (event, self.sid, self.sid, hash_text(user), now_ms()+60000))
        self.open_scope(self.scope)
        self.assertNotIn("episodes", (await self.ask()).document)
        old = continuity.Line("old", "chat", 1, "2026-01-01", "起个名字", "h", "b", "就叫夜航灯塔")
        rows = [replace(old, seq=i+2, source=str(i), reply="晚安") for i in range(2050)]
        item, refs = continuity.select(rows+[old], [], "夜航灯塔", {}, None)[0]
        self.assertEqual(refs[0]["source"], "old")
        self.assertEqual(item["excerpts"][0][1]["text"], old.reply)
