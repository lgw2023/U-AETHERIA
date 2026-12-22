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
