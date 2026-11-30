"""Regression boundaries for the native manager's read-only bridge."""
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from threading import Event
import tempfile
import unittest
from unittest.mock import Mock, patch

from outfit_link import OutfitLink
from static_outfits import StaticPackages


class AppearanceManagerTests(unittest.TestCase):
    def test_recheck_only_when_package_or_dependency_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            link = OutfitLink(root, "character", StaticPackages(root / "static"))
            pack = link.expression_packs["base"]
            self.assertEqual(link.resources()["expressions"], "missing")
            pack.path.parent.mkdir()
            pack.path.write_bytes(b"invalid plist")
            self.assertEqual(link.resources()["expressions"], "damaged")
            counts = link.diagnostics.counts["base"]
            reads = counts["full_reads"]
            for _ in range(20):
                self.assertEqual(link.resources()["expressions"], "damaged")
            self.assertEqual(counts["full_reads"], reads)
            pack.path.unlink()
            self.assertEqual(link.resources()["expressions"], "missing")

    def test_explicit_check_joining_changed_package_poll_reads_all_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            link = OutfitLink(None, None, StaticPackages(root / "static"))
            service = link.diagnostics
            service.report("work", "open")
            pack = link.expression_packs["work"]
            pack.path.parent.mkdir()
            pack.path.write_bytes(b"bad plist")
            started, release, joined = Event(), Event(), Event()

            class ObservedFuture(Future):
                def result(self, timeout=None):
                    joined.set()
                    return super().result(timeout)
            original = service.outfit

            def pause(card, read):
                started.set()
                self.assertTrue(release.wait(5))
                return original(card, read)

            with patch("resource_diagnostics.Future", ObservedFuture), patch.object(service, "outfit", pause), ThreadPoolExecutor(2) as pool:
                poll = pool.submit(service.report, "work", "poll")
                self.assertTrue(started.wait(5))
                check = pool.submit(service.report, "work", "check")
                self.assertTrue(joined.wait(5))
                release.set()
                refreshed = poll.result()
                self.assertEqual([c["cache_usage"] for c in refreshed["components"]],
                                 ["复用缓存", "部分复用", "复用缓存"])
                self.assertEqual(check.result()["components"][1]["status"], "组件校验失败")
            self.assertEqual(service.counts["work"]["explicit"], 1)
            self.assertEqual(service.counts["work"]["full_reads"], 2)
            link.close()
            self.assertEqual(service.cache, {})
            self.assertEqual(service.pending, {})

    def test_previous_session_stays_retired_after_returning_to_same_target(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            link = OutfitLink(root, "character", StaticPackages(root / "static"), "first")
            link.ipc = Mock(return_value={"active": None})
            link.rebind("character", "second")
            link.rebind("character", "first")
            body = {"window_session": 0, "character_id": "character"}
            for method in ("outfit_begin", "outfit_frame", "outfit_install", "expression_install", "motion_install"):
                self.assertEqual(link.call(method, body), {"error": "stale_binding"})
            link.ipc.assert_not_called()
            self.assertEqual(link.call("outfit_inspect_window", dict(body, window_session=2)),
                             {"active": None, "owned": False})
            self.assertEqual(link.ipc.call_args.args[0], "outfit_state")
            self.assertIsNone(link.lease)
