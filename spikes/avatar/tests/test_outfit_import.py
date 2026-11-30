"""Exercise import admission and cancellation without original art or a Core."""
from pathlib import Path
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch
from uuid import uuid4

from outfit_link import OutfitLink
from static_outfits import StaticPackages


class LocalImportTests(unittest.TestCase):
    def test_cancel_only_the_accepted_local_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "sample.json"
            path.write_text("{}")
            (root / "images").mkdir()
            ui = root / "ui"
            link = OutfitLink(None, "local-avatar", StaticPackages(ui / "static"))
            task = link.importer
            entered, release = Event(), Event()

            def verify(sample, checkpoint):
                self.assertEqual(sample, path)
                entered.set()
                release.wait(4)
                checkpoint()
                self.fail("cancelled verification continued")

            body = dict(import_id=str(uuid4()), owner=str(uuid4()), outfit="work", sample=str(path))
            with patch("outfit_import.work.verify_sample", side_effect=verify):
                try:
                    self.assertTrue(task.start(body)["task"]["running"])
                    self.assertTrue(entered.wait(2))
                    self.assertIn("error", task.start(dict(body, import_id=str(uuid4()), outfit="base")))
                    link.rebind("another-character", "another-conversation")
                    task.cancel(dict(body, owner=str(uuid4())))
                    task.cancel(dict(body, import_id=str(uuid4())))
                    self.assertFalse(task.stop.is_set())
                    task.cancel(body)
                finally:
                    release.set()
                    task.worker.join(4)
            result = task.snapshot()
            self.assertEqual((result["stage"], result["outfit"]), ("cancelled", "work"))
            self.assertEqual(result["components"], {"static": "pending", "motion": "pending"})
            self.assertFalse(ui.exists())
            self.assertIsNone(link.lease)
            link.close()
            self.assertFalse(task.worker.is_alive())
            with self.assertRaises(ValueError):
                task.start(body)

    def test_single_repair_rechecks_session_after_waiting_for_publication(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            packages = StaticPackages(root / "static")
            link = OutfitLink(root, "first", packages)
            entered, release = Event(), Event()
            result = []

            def prepare(outfit, path, *, authorize):
                entered.set()
                release.wait(4)
                authorize()
                self.fail("old repair published after its session retired")

            body = dict(window_session=0, character_id="first", outfit_id="base", sample="sample.json")
            with patch.object(packages, "install", side_effect=prepare):
                worker = Thread(target=lambda: result.append(link.call("outfit_install", body)))
                worker.start()
                try:
                    self.assertTrue(entered.wait(2))
                    link.rebind("second")
                finally:
                    release.set()
                    worker.join(4)
            self.assertEqual(result, [{"error": "retired_window"}])
            self.assertFalse(packages.root.exists())
