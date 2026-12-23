"""Exercise the actual authorized ledger, including vectorless first turns."""

import asyncio
from dataclasses import asdict, replace
from datetime import date, timedelta
import threading
import time
import unittest
from unittest.mock import patch

from aetheria_m0 import hybrid_recall as hr, typed_memory
from aetheria_m0.identity import new_id, now_ms
from aetheria_m0.memory import digest
from aetheria_m0.natural_recall import Fields
from aetheria_m0.schema_v2 import NATURAL_CHAT, Decision
from aetheria_m0.store import Store
from m0.tests.hybrid_recall_benchmark import RECIPIENT, ROUTE, LiveMemoryContextRequest, seed, setup
from m0.tests.test_memory import scopes_card, source


def compose(store, request, decision=Decision()):
    """Use the same authorized cold index and projection as a real first turn."""
    engine = hr.Recall(None)
    try:
        prepared = asyncio.run(engine.prepare(store, request, decision))
        return store.cognitive.build_live_memory(request, schema_query=decision, prepared=prepared)
    finally:
        engine.close()


class NaturalRecall(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.db = self.store.db
        self.origin = setup(self.store)
        self.scope = scopes_card(self.store, self.origin.character_id)
        self.store.cognitive.assisted_binding = lambda *_a, **_kw: ("binding",)
        self.request = LiveMemoryContextRequest(self.scope, "", RECIPIENT, dict(ROUTE, reply_schema=NATURAL_CHAT))
        self.engine = hr.Recall(None)
        self.addCleanup(self.engine.close)

    def fact(self, grant=True):
        memory = self.store.memory
        event = source(self.store, self.origin, new_id(), "我喜欢红茶")
        cid = memory.extract(self.scope.character_id, event)["candidate_id"]
        result = memory.review(self.scope.character_id, cid, new_id(), dict(action="accept", expected_version=1))
        mid = result["memory_id"]
        if grant is not None:
            with self.db:
                self.db.execute("INSERT INTO assisted_versions VALUES (?,?,?,1)", (*self.scope[:2], mid))
                self.db.execute("INSERT INTO assisted_recall VALUES (?,1,?,?,'binding',1,?)",
                                (mid, new_id(), digest(asdict(RECIPIENT)), grant))
        return mid

    def event(self, n, text, action, friend=None, **fields):
        with self.db:
            people = {}
            actor = "owner"
            if friend:
                people = typed_memory.resolve(self.store.memory, self.scope[:2], {"p": friend}, {"p": "new"}, set())
                actor = dict(external_id="p", mention=friend)
            payload = dict(kind="event", speaker="owner", evidence_id="source", quote=text, content=text,
                           modality="asserted", phase="in_progress", actor=actor, action=action)
            payload.update(fields)
            return seed(self.store, self.origin, n, text, payload=payload, people=people)

    async def ask(self, text, decision=Decision()):
        request = replace(self.request, user_input=text)
        prepared = await self.engine.prepare(self.store, request, decision)
        return self.store.cognitive.build_live_memory(request, schema_query=decision, prepared=prepared)

    def test_fact_gate_matches_all_receipt_fields(self):
        mid = self.fact()
        access = hr.authority(self.store, replace(self.request, user_input="我爱喝什么？"))
        recipient, binding = access.receipt

        def allowed(snapshot):
            return list(hr.facts(self.db, snapshot, [(mid, 1)], now_ms(), []))

        self.assertEqual(len(allowed(access)), 1)
        self.assertFalse(allowed(replace(access, receipt=(new_id(), binding))))
        self.assertFalse(allowed(replace(access, receipt=(recipient, new_id()))))
        self.assertFalse(allowed(replace(access, permission=access.permission + 1)))

    async def test_batch_preference_category_drives_cold_working_recall(self):
        mid = self.event(1, "我睡前常拼模型", "拼")
        with self.db:
            self.db.execute("""INSERT INTO memory_version_policy(memory_id,version,category,stance)
                               VALUES (?,1,'preference','habit')""", (mid,))
        snap = await self.ask("我有什么习惯？")
        ref, = snap.manifest["included_refs"]["memory"]
        self.assertTrue(ref["working"])
        self.assertEqual(ref["memory_id"], mid)
        self.assertIn("memory", (await self.ask("我早餐想吃什么？")).document)
        self.assertNotIn("memory", (await self.ask("本轮只看这一条，我有什么习惯？")).document)

    def test_calendar_labels(self):
        from datetime import datetime
        now = datetime(2026, 12, 19, 23, 59).timestamp() * 1000
        data = dict(kind="event", content="去郊游", actor="owner", phase="planned", time_quote="下周")
        for day, label in [("2026-12-20", "明天（2026-12-20 周日）"), ("2026-12-23", "2026-12-23（周三）")]:
            self.assertEqual(hr.chat_memory(dict(data, plan_day=day), now)["content"], label+" 去郊游")

    def test_hypothesis_is_item_scoped(self):
        from aetheria_m0.memory_policy import explicit
        data = dict(kind="event", actor="owner", modality="asserted", phase="in_progress",
                    content="我睡前爱拼图", condition="睡前", quote="我睡前爱拼图，也许明天去划船")
        self.assertTrue(explicit(data, "explicit"))
        self.assertFalse(explicit(dict(data, condition="如果不下雨"), "explicit"))
        self.assertFalse(explicit(dict(data, content="我也许明天去划船"), "explicit"))
        self.assertFalse(explicit(data, "uncertain"))

    async def test_small_ledger_bypasses_rank_cutoffs_but_revocation_remains_immediate(self):
        mid = self.fact()
        for n in range(1, 8):
            self.event(n, f"我在修理相机第{n}号", "修理", object="相机")
        snap = await self.ask("我平时爱喝什么，还有修理相机的事呢？")
        refs = snap.manifest["included_refs"]["memory"]
        self.assertEqual(len({r["memory_id"] for r in refs}), 8)
        self.assertEqual([r["memory_id"] for r in refs if r.get("working")], [mid])
        self.assertEqual(snap.document["memory"][0], dict(type="fact", content="喜欢：红茶"))
        self.assertEqual(len(snap.document["memory"]), 8)
        self.assertTrue(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (mid,))
        self.assertFalse(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())
        for text in ("我爱喝什么？", "刚听见窗外打雷了"):
            docs = (await self.ask(text)).document["memory"]
            self.assertEqual(len(docs), 7)
            self.assertFalse(any("红茶" in d["content"] for d in docs))

    async def test_roles_and_same_name_do_not_erase_independent_answers(self):
        self.fact(None)
        self.event(1, "小余喜欢喝果汁", "喜欢喝", "小余", object="果汁")
        for text in ("小余平时爱喝什么呢？", "我朋友小余喜欢喝什么？"):
            items = (await self.ask(text)).document["memory"]
            self.assertEqual({x.get("event", {}).get("actor") for x in items}, {"external", None})
        self.assertIn("小余", str((await self.ask("我朋友喜欢喝什么？")).document["memory"]))
        for text in ("你爱喝什么？", "我爱喝什么？"):
            owner, = (await self.ask(text)).document["memory"]
            self.assertEqual(owner["type"], "fact")
        self.assertNotIn("memory", (await self.ask("别用记忆，我爱喝什么？")).document)
        self.event(2, "小余喜欢喝咖啡", "喜欢喝", "小余", object="咖啡")
        self.assertNotIn("小余", str((await self.ask("我朋友喜欢喝什么？")).document))
        remaining, = (await self.ask("小余喜欢喝什么，我爱喝什么？")).document["memory"]
        self.assertEqual(remaining["type"], "fact")

    async def test_namesake_specificity(self):
        self.event(1, "高中同学陈明爱喝红茶", "爱喝", "陈明", object="红茶", anchors={"role": "同学"})
        self.event(2, "新同事陈明爱喝美式", "爱喝", "陈明", object="美式", anchors={"role": "同事"})
        for text in ("陈明爱喝什么？", "同事和同学陈明爱喝什么？"):
            result = await self.ask(text)
            self.assertNotIn("memory", result.document)
            self.assertTrue(result.document["clarify_identity"])
        for role, drink in (("同事", "美式"), ("同学", "红茶")):
            result = await self.ask("我"+role+"陈明爱喝什么？")
            item, = result.document["memory"]
            self.assertIn(drink, item["content"])
            self.assertNotIn("clarify_identity", result.document)
            self.assertTrue(self.store.cognitive.check(self.scope, result.manifest, RECIPIENT).allows())

    async def test_specificity_with_event_context(self):
        self.event(1, "周宁是高中同学，最爱喝桂花乌龙。", "最爱喝", "周宁",
                   object="桂花乌龙", anchors=dict(role="高中同学"))
        self.event(2, "同事周宁最爱喝冰美式，我们组点咖啡时她一直选这个。", "最爱喝", "周宁",
                   object="冰美式", anchors=dict(role="同事", event="组点咖啡"))
        doc = (await self.ask("周宁平时爱喝什么来着？")).document
        self.assertTrue(doc["clarify_identity"])
        self.assertNotIn("memory", doc)
        for question, drink in (("我那位同事周宁，最爱喝什么？", "冰美式"),
                                ("高中同学周宁呢，最爱喝什么？", "桂花乌龙")):
            doc = (await self.ask(question)).document
            self.assertNotIn("clarify_identity", doc)
            item, = doc["memory"]
            self.assertIn(drink, item["content"])

    async def test_no_unsolicited_people_on_return_or_pause(self):
        self.event(1, "搭档林沐喜欢黑巧克力", "喜欢", "林沐", object="黑巧克力")
        self.event(2, "朋友唐梨喜欢桂花乌龙茶", "喜欢", "唐梨", object="桂花乌龙茶")
        for query in ("我回来啦。", "先歇一会儿，喝口茶。"):
            doc = (await self.ask(query)).document
            self.assertNotIn("林沐", str(doc))
            self.assertNotIn("唐梨", str(doc))
        for query in ("林沐和唐梨各喜欢什么", "我那位喜欢黑巧克力的搭档叫啥？"):
            self.assertIn("林沐", str((await self.ask(query)).document))

    async def test_unnamed_project_and_occupation(self):
        self.event(1, "同事小余负责刻版，爱喝桂花茶", "负责", "小余", object="刻版")
        for query in ("我那位负责刻版的朋友叫啥？", "我同事平时爱喝什么？"):
            item, = (await self.ask(query)).document["memory"]
            self.assertEqual(item["event"]["actor"], "external")
            self.assertIn("小余", item["content"])
        self.event(2, "同事小余负责装帧", "负责", "小余", object="装帧")
        self.assertNotIn("memory", (await self.ask("负责刻版的同事叫啥？")).document)

    async def test_stale_fact_and_all_sources_rechecked(self):
        mid = self.fact()
        request = replace(self.request, user_input="我一直爱喝什么？")
        ready = await self.engine.prepare(self.store, request, Decision())
        self.assertEqual(ready.ranking.selected[0].item.memory_id, mid)
        snap = await self.ask(request.user_input)
        with self.db:
            self.db.execute("UPDATE conversations SET context_generation=context_generation+1 WHERE id=?",
                            (self.origin.conversation_id,))
        self.assertFalse(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())
        self.assertFalse(ready.project(self.store, request, Decision(), now_ms()))
        self.assertIsNone(await self.engine.prepare(self.store, request, Decision()))

    async def test_cold_load_never_blocks_and_denied_fact_never_reaches_encoder(self):
        self.fact(False)
        self.event(1, "我在修理相机", "修理", object="相机")
        started, release = threading.Event(), threading.Event()
        self.engine.worker.root = "offline"

        def wait(_):
            started.set()
            release.wait(2)
            raise FileNotFoundError()

        with patch.object(hr, "Encoder", side_effect=wait) as load:
            self.engine.preheat()
            self.engine.preheat()
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 1))
                snap = await self.ask("我爱喝什么？修理相机呢？")
                self.assertFalse(release.is_set())
                self.assertEqual(snap.manifest["recall_counts"]["scored"], 1)
                self.assertEqual(snap.document["memory"][0]["type"], "summary")
            finally:
                release.set()
            with self.assertRaises(FileNotFoundError):
                await asyncio.wrap_future(self.engine.warming)
            self.assertEqual(load.call_count, 1)

    async def test_dense_paraphrase_and_grant_rotation(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        mid = self.fact()
        self.event(1, "我最近在练琴", "练琴")
        self.engine.worker.root = "fake"
        calls = []
        class Encoder:
            def embed(self, text, query=False):
                calls.append(text)
                return np.eye(1, hr.DIM, k=int("练琴" in text), dtype=np.float32)[0]
        self.engine.worker.encoder = Encoder()
        self.engine.activate(self.store, self.request)
        await self.engine.building
        snap = await self.ask("杯里放点啥好呢")
        self.assertIn("我最近在练琴", calls)
        self.assertIn("喜欢：红茶", calls)
        self.assertEqual({r["type"] for r in snap.document["memory"]}, {"fact", "summary"})
        with self.db:
            self.db.execute("UPDATE assisted_recall SET receipt=? WHERE memory_id=?", (new_id(), mid))
        self.assertFalse(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())

    def test_nickname_inventory_requires_a_live_unambiguous_single_person_link(self):
        def row(i, *people):
            return hr.Entry(hr.Candidate(str(i), 1, str(i)), b"", tuple(n for n, _ in people),
                            None, Fields(people=people, category="people"))
        name, nick, colleague = ("林夏", "a"), ("小夏", "a"), ("林冬", "b")
        first, link, other, relation = row(1, name), row(2, name, nick), row(3, colleague), row(4, name, colleague)

        def rank(rows, conflicts=()):
            index = hr.Index(None, 0, hr.END, ((0, rows, None),), len(rows), frozenset(conflicts), False)
            return set(hr.natural_rank(index, "小夏有什么爱好", (), None, now_ms(), time.monotonic()+1).structure)

        rows = (first, link, other, relation)
        self.assertEqual(rank(rows), {first, link, relation})
        self.assertFalse(rank((first, other, relation)))
        for label in ("林夏", "小夏"):
            self.assertFalse(rank(rows, [label]))

    def test_inventory_outgrows_shortlist_and_keeps_next_week_isolated(self):
        monday = date.today() + timedelta(days=7-date.today().weekday())
        rows = []
        for i in range(92):
            day = monday + timedelta(days=i % 7 if i < 22 else 10)
            fields = (Fields(category="plan", phase="planned", day=day.isoformat()) if i < 52
                      else Fields(category="preference"))
            rows.append(hr.Entry(hr.Candidate(str(i), 1, f"测试项目{i}"), b"", (), None, fields))
        index = hr.Index(None, 0, hr.END, ((0, tuple(rows), None),), len(rows), frozenset(), False)

        def rank(text):
            return hr.natural_rank(index, text, (), None, now_ms(), time.monotonic()+1)
        self.assertEqual(set(rank("我下周都有啥安排").structure), set(rows[:22]))
        self.assertEqual(set(rank("你记得我哪些饮食习惯").structure), set(rows[52:]))
        self.assertEqual(len(rank("测试项目").selected), 16)
        with self.assertRaises(ValueError):
            rank_index = replace(index, count=91)
            hr.natural_rank(rank_index, "测试", (), None, now_ms(), time.monotonic()+1)

    async def test_sixty_authorized_cards_and_separate_transport_budget(self):
        from aetheria_m0.natural_recall import estimate, MEMORY_TOKENS
        for n in range(60):
            self.event(n+1, f"我在修理相机第{n}号", "修理", object="相机")
        snap = await self.ask("相机都有哪些？")
        self.assertEqual(len(snap.document["memory"]), 60)
        self.assertLessEqual(sum(map(estimate, snap.document["memory"])), MEMORY_TOKENS)
        self.assertTrue(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())
