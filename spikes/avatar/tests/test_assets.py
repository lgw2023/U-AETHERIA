from pathlib import Path
import tempfile
import unittest

from assets import Catalog, describe, Invalid


class Packages(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "input"
        self.source.mkdir()
        (self.source / "portrait.json").write_text('{"shape":"synthetic"}')
        self.catalog = Catalog(root / "cache")
        self.manifest = describe(
            self.source,
            "portrait",
            "1",
            "portrait.json",
            ["portrait.json"],
            "project",
            "Apache-2.0",
            "original synthetic fixture",
            ["test"],
            {},
        )

    def test_activate_only_after_latest_verified_frame(self):
        self.catalog.install(self.source, self.manifest)
        self.catalog.lease("epoch")
        self.catalog.begin("epoch", 1, "character", "portrait", "1")
        self.catalog.begin("epoch", 2, "character", "portrait", "1")
        self.assertFalse(self.catalog.frame("epoch", 1))
        self.assertIsNone(self.catalog.active("character"))
        self.assertTrue(self.catalog.frame("epoch", 2))
        self.assertEqual(self.catalog.active("character"), ("portrait", "1"))

    def test_validation_refuses_bad_hash_size_license_and_escaping_links(self):
        from copy import deepcopy
        from assets import relative

        for field in ("license", "rights_evidence", "distribution_targets", "publisher"):
            with self.subTest(field=field), self.assertRaises(Invalid):
                self.catalog.install(self.source, self.manifest | {field: ""})
        broken = deepcopy(self.manifest)
        broken["files"]["portrait.json"]["sha256"] = "0" * 64
        with self.assertRaises(Invalid):
            self.catalog.install(self.source, broken)
        for name in (
            "../out.png",
            "/etc/out.png",
            "p/../../out.png",
            "s%2fout.png",
            "p\\a.png",
            "http://away/out.png",
        ):
            with self.subTest(name=name), self.assertRaises(Invalid):
                relative(name)
        (self.source / "escape").symlink_to(self.source.parent)
        from assets import member

        with self.assertRaises(OSError), member(self.source, "escape/input/portrait.json"):
            pass
        (self.source / "portrait.json").unlink()
        (self.source / "portrait.json").symlink_to(self.source.parent / "unrelated.json")
        with self.assertRaises(OSError):
            self.catalog.install(self.source, self.manifest)

    def test_native_visibility_fences_a_late_web_frame(self):
        self.catalog.install(self.source, self.manifest)
        self.catalog.lease("live", continuous=True)
        self.catalog.begin("live", 4, "char", "portrait", "1")
        floor = self.catalog.retire_window("live", 3)
        self.assertGreater(floor, 4)
        self.assertFalse(self.catalog.frame("live", 4))
        self.assertIsNone(self.catalog.active("char"))
        self.assertTrue(self.catalog.begin("live", floor + 1, "char", "portrait", "1"))

    def test_resident_lease_rejects_prior_generation_across_crash(self):
        self.catalog.install(self.source, self.manifest)
        self.catalog.lease("first", continuous=True)
        self.assertTrue(self.catalog.begin("first", 1, "char", "portrait", "1"))
        self.catalog.lease("next", continuous=True)
        self.assertFalse(self.catalog.frame("first", 1))
        self.assertFalse(self.catalog.begin("next", 1, "char", "portrait", "1"))
        self.assertTrue(self.catalog.begin("next", 3, "char", "portrait", "1"))

    def test_upgrade_rollback_uninstall_and_renderer_restart(self):
        import sqlite3

        self.catalog.install(self.source, self.manifest)
        self.catalog.lease("one")
        self.catalog.begin("one", 1, "char", "portrait", "1")
        self.catalog.frame("one", 1)
        self.catalog.install(self.source, self.manifest | {"package_version": "2"})
        self.catalog.begin("one", 2, "char", "portrait", "2")
        self.assertEqual(self.catalog.active("char"), ("portrait", "1"))
        self.catalog.frame("one", 2)
        restored = Catalog(self.catalog.root)
        restored.lease("two")
        self.assertFalse(restored.frame("one", 2))
        self.assertEqual(restored.active("char"), ("portrait", "2"))
        restored.begin("two", 1, "char", "portrait", "1")
        with self.assertRaises(sqlite3.IntegrityError):
            restored.uninstall("portrait", "2")
        restored.frame("two", 1)
        self.assertEqual(restored.active("char"), ("portrait", "1"))
        restored.disable("portrait", "1")
        self.assertFalse(restored.frame("two", 1))
        self.assertIsNone(restored.active("char"))
        restored.uninstall("portrait", "1")

    def test_public_guard_rejects_renamed_model_motion_and_bundle_asset(self):
        from public_guard import Restricted, check_file, public_bundle

        for name, data in (
            ("picture.md", b"\x89PNG\r\n"),
            ("model.txt", b"MOC3\x00"),
            ("curve.txt", b'{"Curves":[],"Meta":{}}'),
            ("yui-origin.model3.json", b"{}"),
        ):
            f = self.source / name
            f.write_bytes(data)
            with self.subTest(name=name), self.assertRaises(Restricted):
                check_file(f)
        with self.assertRaises(Restricted):
            public_bundle(self.source)

    def test_failed_update_and_late_frame_preserve_committed_binding(self):
        self.catalog.install(self.source, self.manifest)
        self.catalog.lease("first")
        self.catalog.begin("first", 1, "role", "portrait", "1")
        self.assertTrue(self.catalog.frame("first", 1))
        (self.source / "portrait.json").write_text("{}")
        with self.assertRaises(Invalid):
            self.catalog.install(self.source, self.manifest | {"package_version": "2"})
        self.assertEqual(self.catalog.active("role"), ("portrait", "1"))
        self.catalog.invalidate("first", 2)
        self.assertFalse(self.catalog.eligible("first", 1))
        self.assertFalse(self.catalog.frame("first", 1))
        self.assertEqual(self.catalog.active("role"), ("portrait", "1"))
