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
