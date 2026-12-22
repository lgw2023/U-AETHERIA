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
