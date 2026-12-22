"""M10-A deterministic recall and evidence replay regressions."""
import asyncio
from threading import Event
import unittest
from unittest.mock import patch

from aetheria_m0 import hybrid_recall as hr, recall_timing


class Foreground(unittest.IsolatedAsyncioTestCase):
    async def test_page_cannot_starve_scene(self):
        engine = hr.Recall(None)
        self.addCleanup(engine.close)
        release, running = Event(), Event()
        self.addCleanup(release.set)
        def page():
            running.set()
            release.wait(2)
        engine.pool.submit(page)
        self.assertTrue(await asyncio.to_thread(running.wait, 1))
        with recall_timing.sample() as fields:
            task = asyncio.get_running_loop().run_in_executor(
                engine.foreground, recall_timing.queued(lambda: 1))
            self.assertEqual(await asyncio.wait_for(task, .035), 1)
            self.assertIn("queue", fields)
        self.assertFalse(release.is_set())

    def test_domains_before_publication(self):
        from aetheria_m0.living_state import DOMAINS
        worker = hr.Worker("local", "float16")
        class Local:
            def __init__(self, root):
                self.calls = []
            def embed(local, text):
                self.assertIsNone(worker.encoder)
                local.calls.append(text)
                return 1
        with patch.object(hr, "Encoder", Local), patch.object(hr.natural_recall, "inventory_vectors", return_value={}):
            worker.warm()
            worker.warm()
        self.assertEqual(worker.encoder.calls, list(DOMAINS.values()))


class Identity(unittest.TestCase):
    def test_intersection_or_abstention(self):
        from aetheria_m0.person_anchors import identify
        ids = {"a", "b"}
        profiles = {"a": {("role", "同学"), ("event", "山地赛"), ("alias", "大明")},
                    "b": {("role", "同事"), ("origin", "南区")}}
        for anchor in profiles["a"] | profiles["b"]:
            expected = "a" if anchor in profiles["a"] else "b"
            self.assertEqual(identify(ids, profiles, [anchor]), ("bound", expected))
        self.assertEqual(identify(ids, profiles, []), ("ambiguous", None))
        self.assertEqual(identify(ids, profiles, [("role", "同事"), ("alias", "大明")]), ("ambiguous", None))
        self.assertEqual(identify({"a"}, profiles, [("role", "同事")]), ("new", None))

    def test_event_context_cannot_replace_a_role_or_hide_a_collision(self):
        from aetheria_m0.person_anchors import align, grounded, resolve
        quote = "我高中同学周宁最爱喝桂花乌龙，每次同学聚会都点这个。"
        spans = dict(role="高中同学", event="同学聚会")
        content = align(quote, "周宁爱喝桂花乌龙", "周宁", spans)
        data = dict(quote=quote, content=content, anchors=spans)
        self.assertEqual(grounded(data), (("role", "高中同学"),))
        self.assertEqual(resolve("周宁", data, {}, {}, set()), ("new", None))
        for suffix in ("两个周宁我分不清。", "我也不知道指哪位。"):
            self.assertEqual(resolve("周宁", dict(data, quote=quote + suffix), {}, {}, set()),
                             ("ambiguous", None))
        with self.assertRaises(ValueError):
            align("高中同学介绍了周宁", "周宁爱喝茶", "周宁", dict(role="高中同学"))

    def test_report_cannot_generate_update(self):
        from aetheria_m0.batch_match import compare
        for phase in ("planned", "cancelled", "in_progress"):
            data = dict(actor="owner", phase=phase, object="球赛", content="球赛")
            rows = [(("key", 1), None, dict(data, phase="planned"), "event")]
            self.assertEqual(compare([(1, 1, data, "event", "球赛")], rows, None, bases={1: "reported"}),
                             [("ambiguous", None, None)])


class Order(unittest.TestCase):
    def test_late_proposal_never_competes_with_newer_plan(self):
        from aetheria_m0.batch_match import compare
        old = dict(actor="owner", phase="planned", content="下周五取件", object="取件", _clock=800)
        for when in (799, 800):
            for phase in ("planned", "cancelled"):
                incoming = dict(actor="owner", phase=phase, object="取件", content="先前的取件")
                decision, = compare([(1, 1, incoming, "event", None)], [(("m", 4), None, old, "event")],
                                    None, [when], bases={1: "explicit"})
                self.assertEqual(decision, ("ambiguous", None, None))

    def test_retrospective_slot_and_expiry(self):
        from aetheria_m0 import plan_history
        from datetime import datetime, timedelta
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE memory_candidates (id, occurred_at)")
        now = datetime(2026, 12, 22, 11)
        clock = int(now.timestamp()*1000)
        db.execute("INSERT INTO memory_candidates VALUES ('old',?)", (clock,))
        for phrase, day, at in (("原本上周二打算去看展", "周二", clock),
                                ("明天去看展", "明天", clock + 172800000)):
            payload = dict(phase="planned", content=phrase, quote=phrase, object="看展", time_quote=day)
            self.assertFalse(plan_history.admissible(db, (), "old", payload, at))
        self.assertFalse(plan_history.current_day(now.date()-timedelta(days=1), clock))
        self.assertTrue(plan_history.current_day(now.date(), clock))

    def test_combined_time_quote_survives_day_anchoring(self):
        from aetheria_m0 import batch_protocol, plan_calendar
        from datetime import datetime
        import json
        spoken = int(datetime(2026, 12, 21, 11).timestamp()*1000)
        text = "我定好下周二下午三点去青瓷馆取茶壶。"
        row = dict(source=1, actor="owner", phase="planned", stance="event", basis="explicit",
                   content=text, object="茶壶", action="取", time_quote="下周二下午三点")
        raw = json.dumps(dict(schema=batch_protocol.SCHEMA, items=[row]))
        import sqlite3
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.row_factory = sqlite3.Row
        source = db.execute("SELECT ? AS content, ? AS occurred_at, ? AS received_at",
                            (text, spoken, spoken + 7 * 86400000)).fetchone()
        claim = batch_protocol.parse(raw, [source])[0][2]
        anchored = plan_calendar.anchor(claim, spoken)
        self.assertEqual(anchored["slot"], "下午三点")
        self.assertEqual(plan_calendar.schedule(anchored, spoken), "2026-12-29")
        for change in (dict(content="下周二去取茶壶"), dict(quote=text*2), dict(time_quote="下周二")):
            self.assertIsNone(plan_calendar.quoted_slot(dict(claim, **change), spoken))

    def test_expired_replay_cannot_resurrect_earlier_date(self):
        from aetheria_m0 import plan_history, typed_memory
        from datetime import datetime
        import json
        from types import SimpleNamespace
        when = int(datetime(2026, 12, 21, 11).timestamp()*1000)
        payload = dict(kind="event", phase="planned", actor="owner", modality="planned",
                       time_quote="明天", quote="明天去书店", content="明天去书店")
        from aetheria_m0.plan_calendar import anchor
        stored = dict(people={}, payload=anchor(payload, when), plan_day="2026-12-22")
        row = dict(source_event_id="a", source_evidence_id="b", authorized=1,
                   qualifiers=json.dumps(stored), content=payload["content"])
        driver = SimpleNamespace(db=SimpleNamespace(execute=lambda *_: [row]),
                                 memory=SimpleNamespace(owner_actor=lambda: "user"), clock=lambda: when)
        with patch.object(typed_memory, "source", return_value=(dict(content=row["content"], occurred_at=when), None)):
            def approved():
                return plan_history.approved(driver, (), "m", 1, "p", set(), 2)
            self.assertIs(approved(), row)
            driver.clock = lambda: when + 172800000
            self.assertIsNone(approved())


class Withdrawal(unittest.TestCase):
    def rebuild(self, restore):
        """Replay V1..V5 at withdrawal with a revoked V3 and an untrusted cached day."""
        from datetime import datetime
        import json
        from types import SimpleNamespace
        from aetheria_m0 import plan_calendar, plan_history, typed_memory
        spoken = int(datetime(2026, 12, 21, 11).timestamp()*1000)
        rows, sources = [], {}
        for v, (text, day, slot) in enumerate((
            ("我定在 2026-12-29 15:00 取茶壶", "2026-12-29", "15:00"),
            ("取茶壶改在 2026-12-31 15:00", "2026-12-31", "15:00"),
            ("取茶壶又改在 2027-01-02 16:00", "2027-01-02", "16:00"),
            ("我取消取茶壶", None, None),
            (restore, "2027-01-02", "16:00"),
        ), 1):
            data = dict(kind="event", actor="owner", modality="planned", quote=text, content=text,
                        phase="cancelled" if v == 4 else "planned")
            if day and day in text:
                data.update(time_quote=day, slot=slot)
            if v == 5:
                data.update(transition="restore")
            stored = dict(people={}, plan_day=day, payload=plan_calendar.anchor(data, spoken))
            rows.insert(0, dict(version=v, content=text, source_event_id=v, source_evidence_id=v,
                                authorized=True, qualifiers=json.dumps(stored)))
            sources[v] = dict(content=text, occurred_at=spoken)
        driver = SimpleNamespace(db=SimpleNamespace(execute=lambda *_: rows), clock=lambda: spoken,
                                 memory=SimpleNamespace(owner_actor=lambda: "owner"))
        with patch.object(typed_memory, "source", side_effect=lambda *args: (sources[args[-1]], None)):
            return plan_history.approved(driver, (), "plan", 1, "policy", {3}, 5)

    def test_explicit_restore_rebuilds_from_v5(self):
        import json
        prior = self.rebuild("我恢复取茶壶计划，定在 2027-01-02 16:00")
        self.assertEqual(prior["source_evidence_id"], 5)
        saved = json.loads(prior["qualifiers"])
        self.assertEqual((saved["plan_day"], saved["payload"]["slot"]), ("2027-01-02", "16:00"))

    def test_implicit_restore_needs_clarification_after_v3_withdrawal(self):
        self.assertIsNone(self.rebuild("之前取消的那个照常去"))

    def test_iso_restore_cannot_borrow_a_day_from_another_claim(self):
        from aetheria_m0 import plan_calendar
        text = "恢复 2027-01-02 16:00 取茶壶"
        data = dict(quote=text, content=text, time_quote="2027-01-02 16:00")
        self.assertEqual(plan_calendar.quoted_slot(data, 0), "16:00")
        for change in (dict(quote=text + "，或 2027-01-03"), dict(content="恢复取茶壶"),
                       dict(quote=text + "，明天再说"), dict(time_quote="2027-02-29")):
            self.assertIsNone(plan_calendar.event_day(dict(data, **change), 0))
