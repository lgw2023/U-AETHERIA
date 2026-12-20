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

    def test_incidental_bigram_cannot_promote_a_weak_unrelated_preference(self):
        from types import SimpleNamespace

        index = SimpleNamespace(conflicts=set(), names=set())
        fields = Fields(category="preference", terms=("老小馆子的酸辣粉",))
        item = hr.Candidate("a", 1, "我隔两天就要去那家老小馆子吃一碗酸辣粉，味道巴适。")
        entry = hr.Entry(item, b"", (), "", fields)
        def score(text, similarity):
            return hr.natural_recall.Query(text, index, now_ms()).scores(entry, similarity, ())
        self.assertIsNone(score("看悬疑片配锅巴简直巴适", .58))
        self.assertIsNotNone(score("酸辣的呢", .58))
        self.assertIsNotNone(score("重口味那家店呢", .72))

    def test_empty_lane_fallback_requires_owner_topic_and_a_clear_margin(self):
        from types import SimpleNamespace
        from aetheria_m0.natural_recall import Query
        index = SimpleNamespace(conflicts=set(), names={"林澈"})
        entry = hr.Entry(hr.Candidate("a", 1, "我每周去练习蛙泳"), b"", (), "",
                         Fields(category="preference"))
        def check(text, second=.45, candidate=entry):
            return Query(text, index, now_ms()).isolated_preference(candidate, .57, second)
        self.assertTrue(check("我周末练的是哪种泳姿？"))
        self.assertFalse(check("我周末练的是哪种泳姿？", .53))
        self.assertFalse(check("我周末练的是哪种泳姿"))
        self.assertFalse(check("我想知道，林澈周末练的是哪种泳姿？"))
        self.assertFalse(check("我想知道，你周末练的是哪种泳姿？"))
        self.assertFalse(check("我最近爱听什么？"))
        self.assertFalse(check("我周末练的是哪种泳姿？", candidate=replace(entry, names=("林澈",))))

    def test_weekly_preference_requires_independent_activity_evidence(self):
        from types import SimpleNamespace
        from aetheria_m0.natural_recall import Query
        index = SimpleNamespace(conflicts=set(), names={"方渝"})
        entry = hr.Entry(hr.Candidate("a", 1, "星期五我常去学木雕"), b"", (), "",
                         Fields(category="preference", phase="in_progress", terms=("木雕",)))
        def check(text, first=.52, second=.38, candidate=entry):
            return Query(text, index, now_ms()).isolated_preference(candidate, first, second)
        self.assertTrue(check("我每周五都学哪种雕刻？"))
        self.assertTrue(check("我每周五都学哪种雕刻？", second=None))
        self.assertFalse(check("我学哪种雕刻？", first=.59, second=None))
        self.assertFalse(check("我周五学什么？", second=None))
        self.assertFalse(check("我每周四都学哪种雕刻？"))
        self.assertFalse(check("我下周五学哪种雕刻？"))
        self.assertFalse(check("我周五学什么？"))
        self.assertFalse(check("我周五常去学摄影吗？"))
        self.assertFalse(check("方渝每周五都学哪种雕刻？"))
        self.assertFalse(check("我每周五都学哪种雕刻？", second=.51))
        self.assertFalse(check("我每周五都学哪种雕刻？", first=.49))
        self.assertFalse(check("我每周五都学哪种雕刻？",
                               candidate=replace(entry, fields=replace(entry.fields, phase="planned"))))

    def test_detached_subject_can_only_recover_an_unambiguous_confirmed_link(self):
        from types import SimpleNamespace
        from aetheria_m0.natural_recall import Query
        index = SimpleNamespace(conflicts=set(), names={"林澈"})
        entry = hr.Entry(hr.Candidate("a", 1, "林澈是我表哥"), b"", ("林澈",), "",
                         Fields(people=(("林澈", "pid"),), phase="confirmed", actor="林澈"))
        q = Query("林澈啊，我记性不好，他跟我是什么关系？", index, now_ms())
        self.assertIsNotNone(q.scores(entry, .65, ()))
        self.assertIsNone(q.scores(entry, .57, ()))
        self.assertIsNone(q.scores(replace(entry, fields=replace(entry.fields, phase="ended")), .65, ()))
        index.conflicts.add("林澈")
        self.assertIsNone(q.scores(entry, .82, ()))

    async def test_batch_preference_category_drives_cold_working_recall(self):
        mid = self.event(1, "我睡前常拼模型", "拼")
        with self.db:
            self.db.execute("""INSERT INTO memory_version_policy(memory_id,version,category,stance)
                               VALUES (?,1,'preference','habit')""", (mid,))
        snap = await self.ask("我有什么习惯？")
        ref, = snap.manifest["included_refs"]["memory"]
        self.assertTrue(ref["working"])
        self.assertEqual(ref["memory_id"], mid)
        self.assertNotIn("memory", (await self.ask("我朋友有什么习惯？")).document)
        self.assertNotIn("memory", (await self.ask("我早餐想吃什么？")).document)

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

    async def test_union_working_budget_and_no_padding(self):
        mid = self.fact()
        for n in range(1, 8):
            self.event(n, f"我在修理相机第{n}号", "修理", object="相机")
        snap = await self.ask("我平时爱喝什么，还有修理相机的事呢？")
        refs = snap.manifest["included_refs"]["memory"]
        self.assertEqual(len({r["memory_id"] for r in refs}), 5)
        self.assertEqual([r["memory_id"] for r in refs if r.get("working")], [mid])
        self.assertEqual(snap.document["memory"][0], dict(type="fact", content="喜欢：红茶"))
        self.assertEqual(len(snap.document["memory"]), 5)
        self.assertTrue(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (mid,))
        self.assertFalse(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())
        self.assertNotIn("memory", (await self.ask("我爱喝什么？")).document)
        self.assertNotIn("memory", (await self.ask("刚听见窗外打雷了")).document)

    async def test_roles_and_same_name_do_not_erase_independent_answers(self):
        self.fact(None)
        self.event(1, "小余喜欢喝果汁", "喜欢喝", "小余", object="果汁")
        for text in ("小余平时爱喝什么呢？", "我朋友小余喜欢喝什么？"):
            memory, = (await self.ask(text)).document["memory"]
            self.assertEqual(memory["event"]["actor"], "external")
        for text in ("我喜欢喝什么？", "小余喜欢喝什么，我爱喝什么？"):
            units = (await self.ask(text)).document["memory"]
            self.assertEqual(len(units), 2 if "小余" in text else 1)
            self.assertEqual(units[0]["type"], "fact")
        for text in ("你爱喝什么？", "我朋友喜欢喝什么？", "小余的自行车坏了", "别用记忆，我爱喝什么？"):
            self.assertNotIn("memory", (await self.ask(text)).document)
        owner, = (await self.ask("小余刚去上课了，我爱喝什么？")).document["memory"]
        self.assertEqual(owner["type"], "fact")
        self.event(2, "小余喜欢喝咖啡", "喜欢喝", "小余", object="咖啡")
        remaining, = (await self.ask("小余喜欢喝什么，我爱喝什么？")).document["memory"]
        self.assertEqual(remaining["type"], "fact")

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

    def test_blank_greeting_only_offers_one_owners_due_plan(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        today = date.today()
        def event(day, actor="owner", phase="planned"):
            fields = Fields(category="plan", phase=phase, actor=actor, day=day.isoformat())
            return hr.Entry(hr.Candidate(str(day)+actor+phase, 1, "展览"), b"", (), "", fields)
        current = event(today)
        rows = (event(today, "external"), event(today, phase="cancelled"),
                event(today + timedelta(days=1)), current)
        page = (0, rows, np.zeros((len(rows), hr.DIM), dtype=np.float32))
        index = hr.Index(None, 0, hr.END, (page,), len(rows), frozenset(), False,
                         keywords=(hr.natural_recall.postings(rows),))
        class Encoder:
            def embed(self, text, query=False):
                return np.eye(1, hr.DIM, k=int(text not in {"早呀", "今天刚醒", "今天", "你在吗", "明天刚醒", "你朋友在吗"}), dtype=np.float32)[0]

        encoder = Encoder()
        encoder.opening_vectors = (encoder.embed("早呀")[None], encoder.embed("天气")[None])
        def rank(text):
            return hr.natural_rank(index, text, (), encoder, now_ms(), time.monotonic()+1)
        self.assertEqual(rank("早呀").working, (current,))
        self.assertEqual(rank("今天刚醒").working, (current,))
        self.assertEqual(rank("你在吗").working, (current,))
        self.assertFalse(rank("今天").selected)
        self.assertFalse(rank("明天刚醒").selected)
        self.assertFalse(rank("你朋友在吗").selected)
        self.assertFalse(rank("天气").selected)
        self.assertFalse(rank("我朋友刚醒").selected)

    def test_working_dates_selection_and_limit(self):
        today = date.today()
        rows = []
        for n, offset in enumerate((8, -2, 0, 1, 7, 3)):
            fields = Fields(phase="completed" if n == 5 else "planned",
                            day=(today + timedelta(days=offset)).isoformat(), terms=("露营",))
            item = hr.Candidate(str(n), 1, f"第{n}次露营")
            rows.append(hr.Entry(item, b"", (), "露营", fields))
        index = hr.Index(None, 0, hr.END, ((0, tuple(rows), None),), len(rows), frozenset(), False)
        def rank(text):
            return hr.natural_rank(index, text, (), None, now_ms(), time.monotonic()+1)
        result = rank("露营的事")
        self.assertEqual(result.working, tuple(rows[2:4]))
        self.assertEqual(len(set(result.selected)), 5)
        self.assertEqual(rank("明天的露营").working, (rows[3],))
        self.assertFalse(rank("明天天气如何").selected)
        self.assertFalse(rank("明天").selected)
        self.assertEqual(rank("明天那个约定几点来着").selected, (rows[3],))
        self.assertEqual(rank("明天咱们定几点").selected, (rows[3],))
        self.assertFalse(rank("明天几点天亮").selected)
        next_week = set(e.item.memory_id for e in rows if e.fields.plan
                        and date.fromisoformat(e.fields.day).isocalendar()[:2]
                        == (today + timedelta(days=7)).isocalendar()[:2])
        self.assertEqual({e.item.memory_id for e in rank("下周有哪些日程").selected}, next_week)

    def test_semantic_schedule_requires_a_personal_date(self):
        from types import SimpleNamespace
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        idx = SimpleNamespace(names={"阿文"}, conflicts=set())
        encoder = SimpleNamespace(calendar_vectors=(np.eye(2)[:1], np.eye(2)[1:]))
        for text, expected in (("下周都排了什么", True), ("明天那件事呢", True),
                               ("阿文明天那件事呢", False), ("下周朋友有事吗", False),
                               ("定了什么", False)):
            query = hr.natural_recall.Query(text, idx, now_ms())
            query.calendar_intent(np.array([1., 0.]), encoder)
            self.assertEqual(query.appointment, expected, text)
        query = hr.natural_recall.Query("下周的天气", idx, now_ms())
        query.calendar_intent(np.array([.7, .8]), encoder)
        self.assertFalse(query.week or query.appointment)

    def test_calendar_question_needs_one_day_and_positive_margin(self):
        from types import SimpleNamespace
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional offline numerical runtime")
        idx = SimpleNamespace(names=set(), conflicts=set())
        encoder = SimpleNamespace(calendar_vectors=(np.eye(2)[:1], np.eye(2)[1:]))
        for text, vector, expected in (("明天我跟谁碰头？", [.63, .60], True),
                                       ("明天我跟谁碰头？", [.63, .62], False),
                                       ("明天我这边会起雾吗？", [.63, .80], False),
                                       ("明天我出门", [.63, .50], False)):
            query = hr.natural_recall.Query(text, idx, now_ms())
            query.calendar_intent(np.array(vector), encoder)
            self.assertEqual(query.appointment, expected)

    def test_scoped_question_does_not_override_namesakes(self):
        from types import SimpleNamespace
        idx = SimpleNamespace(names={"顾楠"}, conflicts=set())
        fields = Fields(actor="顾楠", people=(("顾楠", "p1"),), category="people")
        row = hr.Entry(hr.Candidate("a", 1, "顾楠偏爱花草茶"), b"", ("顾楠",), "", fields)
        def score(text):
            return hr.natural_recall.Query(text, idx, now_ms()).scores(row, .56, ())
        self.assertIsNotNone(score("顾楠一般喝哪种茶？"))
        self.assertIsNone(score("顾楠呢？"))
        self.assertIsNone(score("顾楠刚到家"))
        idx.conflicts.add("顾楠")
        self.assertIsNone(score("顾楠一般喝哪种茶？"))

    def test_named_embedding_is_scoped_to_the_participant_clause(self):
        from types import SimpleNamespace
        idx = SimpleNamespace(names={"阿文", "小乔"}, conflicts=set())
        def query(text):
            return hr.natural_recall.Query(text, idx, now_ms()).embedding_text(text)
        self.assertEqual(query("嗨，阿文那件毛衣啥颜色？"), "阿文那件毛衣啥颜色")
        self.assertEqual(query("阿文周末干什么来着？我给忘了"), "阿文周末干什么来着")
        for mixed in ("我买了书，阿文呢", "小乔说的，阿文呢", "你最近怎么样"):
            self.assertEqual(query(mixed), mixed)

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
        memory, = snap.document["memory"]
        self.assertEqual(memory["type"], "fact")
        with self.db:
            self.db.execute("UPDATE assisted_recall SET receipt=? WHERE memory_id=?", (new_id(), mid))
        self.assertFalse(self.store.cognitive.check(self.scope, snap.manifest, RECIPIENT).allows())

    def test_subject_columns_carry_only_their_own_continuations(self):
        from types import SimpleNamespace
        from aetheria_m0.natural_recall import Query
        index = SimpleNamespace(names={"齐明", "林音"}, conflicts=set())
        q = Query("齐明爱看什么？林音是我什么人？她常听什么曲子？", index, now_ms())
        self.assertEqual(q.subjects["齐明"], ("齐明爱看什么",))
        self.assertEqual(q.subjects["林音"], ("林音是我什么人", "林音常听什么曲子"))
        self.assertFalse(q.personal)
        q = Query("我跟齐明谁爱吃辣椒？", index, now_ms())
        self.assertTrue(q.personal and q.owner and q.subjects["齐明"])
        self.assertFalse(Query("我朋友齐明爱吃什么？", index, now_ms()).personal)
        self.assertFalse(Query("我想给客户挑什么？", index, now_ms()).personal)
        self.assertTrue(Query("我平常给老顾客寄什么？", index, now_ms()).personal)
        self.assertIn("齐明", Query("齐明喜欢汤？我也分不清是哪位。", index, now_ms()).uncertain)

    def test_dense_views_are_not_transferable_and_partial_coverage_can_recover(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional numerical runtime")
        def row(key, text, name=None):
            f = Fields(phase="in_progress", category="preference")
            if name:
                f = replace(f, actor=name, people=((name, key),), category="people")
            return hr.Entry(hr.Candidate(key, 1, text), b"", (name,) if name else (), "", f)
        rows = (row("a","我常上绘画课"), row("b","随身带油彩"),
                row("c","苏荷爱游泳","苏荷"), row("d","丁宁爱读诗","丁宁"))
        matrix = np.eye(4, hr.DIM, dtype=np.float32)
        idx = hr.Index(None, 0, hr.END, ((0, rows, matrix),), 4, frozenset(), False,
                       frozenset(("苏荷","丁宁")), (hr.natural_recall.postings(rows),))
        class Encoder:
            def embed(self, text, query=False):
                vector = np.zeros(hr.DIM)
                vector[:4] = {"苏荷的运动": (0,0,.62,0), "丁宁的书": (0,0,0,.65),
                              "我上什么课？还要带啥？": (.68,.628,0,0),
                              "我上什么课": (.70,.2,0,0), "还要带啥": (.2,.59,0,0)}.get(text, (0,)*4)
                return vector
        def rank(text):
            return {e.item.memory_id for e in hr.natural_rank(idx, text, (), Encoder(), now_ms(),
                                                              time.monotonic()+1).selected}
        self.assertEqual(rank("苏荷的运动？丁宁的书？"), {"c","d"})
        self.assertEqual(rank("我上什么课？还要带啥？"), {"a","b"})
        self.assertFalse(rank("我在看云？还要带啥？"))
