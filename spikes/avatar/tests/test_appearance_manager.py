"""Regression boundaries for the native manager's read-only bridge."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from outfit_link import OutfitLink
from static_outfits import StaticPackages


class AppearanceManagerTests(unittest.TestCase):
    def test_recheck_only_when_package_or_dependency_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            link = OutfitLink(root, "character", StaticPackages(root / "static"))
            files = [root / "pack", root / "neutral"]
            check = Mock()
            self.assertEqual(link.package_status("base-motion", files, check), "missing")
            check.assert_not_called()
            for path in files:
                path.write_bytes(b"valid")
            for _ in range(20):
                self.assertEqual(link.package_status("base-motion", files, check), "ready")
            check.assert_called_once_with()
            files[1].unlink()
            check.side_effect = FileNotFoundError
            for _ in range(2):
                self.assertEqual(link.package_status("base-motion", files, check), "damaged")
            self.assertEqual(check.call_count, 2)
            files[1].write_bytes(b"restored")
            check.side_effect = None
            self.assertEqual(link.package_status("base-motion", files, check), "ready")
            self.assertEqual(check.call_count, 3)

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
