#!/usr/bin/env python3
"""D03 导出/隔离导入 与 D04 副本空间回收 专项测试（仅合成数据）。"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import unittest
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import lifecycle_drill as lc  # noqa: E402

SCRIPT = HERE / "lifecycle_drill.py"


@contextmanager
def open_ro(path: Path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        yield conn
    finally:
        conn.close()


def package_bytes(package_dir: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(package_dir)): path.read_bytes()
        for path in sorted(package_dir.rglob("*"))
        if path.is_file()
    }


def rewrite_json(path: Path, data: object) -> None:
    path.write_bytes(lc._json_bytes(data))


def assert_package_self_consistent(test: unittest.TestCase, package_dir: Path) -> None:
    manifest = json.loads((package_dir / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
    files = {rel: (package_dir / rel).read_bytes() for rel in lc.PAYLOAD_FILES}
    meta, checksums, payload_sha = lc._integrity_for_files(files)
    test.assertEqual(manifest["files"], meta)
    test.assertEqual(manifest["payload_size_bytes"], sum(len(v) for v in files.values()))
    test.assertEqual(manifest["payload_sha256"], payload_sha)
    test.assertEqual((package_dir / lc.CHECKSUMS_FILE).read_bytes(), checksums)


def refresh_package_integrity(package_dir: Path) -> None:
    manifest = json.loads((package_dir / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
    files = {rel: (package_dir / rel).read_bytes() for rel in lc.PAYLOAD_FILES}
    meta, checksums, payload_sha = lc._integrity_for_files(files)
    manifest["files"] = meta
    manifest["payload_size_bytes"] = sum(len(v) for v in files.values())
    manifest["payload_sha256"] = payload_sha
    (package_dir / lc.CHECKSUMS_FILE).write_bytes(checksums)
    (package_dir / lc.MANIFEST_FILE).write_bytes(lc._json_bytes(manifest))


def assert_no_excluded_sentinels(test: unittest.TestCase, data: bytes, label: str) -> None:
    for sentinel in lc.EXCLUDED_SENTINELS:
        test.assertNotIn(sentinel.encode("utf-8"), data, f"{label} leaked {sentinel}")


class LifecycleDrillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(lc._prune_runtime_root)

    def new_ws(self) -> lc.Workspace:
        ws = lc.Workspace.create()
        self.addCleanup(ws.cleanup)
        return ws

    def make_workspace_with_export(self, export_name: str = "clean") -> lc.Workspace:
        ws = self.new_ws()
        lc.create_synthetic_source(ws)
        lc.export_package(ws, export_name)
        return ws

    def expect_rejected(
        self,
        ws: lc.Workspace,
        package_dir: Path,
        label: str,
        error_types: tuple[type, ...],
        message_contains: str | None = None,
    ) -> None:
        captured: Exception | None = None
        try:
            lc.validate_package(ws, package_dir)
        except error_types as exc:
            captured = exc
        else:
            self.fail(f"{label}: validate_package accepted tampered package")
        if message_contains is not None:
            self.assertIn(message_contains, str(captured))
        target_name = "reject-" + label.replace("_", "-")
        with self.assertRaises(error_types):
            lc.import_package(ws, package_dir, target_name)
        self.assertFalse(
            os.path.lexists(ws.import_root / f"{target_name}.sqlite3"),
            f"{label}: rejected import published target",
        )
        self.assertEqual(list(ws.import_root.glob(lc.STAGING_PREFIX + "*")), [])

    def assert_imported_database(self, ws: lc.Workspace, path: Path, export_id: str) -> None:
        self.assertEqual(path.stat().st_nlink, 1)
        for suffix in lc.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(path) + suffix))
        assert_no_excluded_sentinels(self, path.read_bytes(), "imported database")
        with open_ro(path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertEqual(
                lc.md._schema_fingerprint(conn), lc._import_schema_fingerprint()
            )
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%'"
                )
            }
            self.assertEqual(tables, lc._import_schema_tables())
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(
                conn.execute("SELECT owner_id, display_name FROM owners").fetchall(),
                [(lc.OWNER_ID, "合成所有者 Alpha")],
            )
            self.assertEqual(
                conn.execute(
                    "SELECT character_id, owner_id, display_name, state, updated_at "
                    "FROM characters"
                ).fetchall(),
                [(lc.CHAR_ID, lc.OWNER_ID, "合成角色 Alpha", "active", 1700000000010)],
            )
            self.assertEqual(
                conn.execute(
                    "SELECT id, owner_id, character_id, name, relation, updated_at "
                    "FROM contacts ORDER BY id"
                ).fetchall(),
                [
                    (
                        "contact-1",
                        lc.OWNER_ID,
                        lc.CHAR_ID,
                        "合成联系人一",
                        "friend",
                        1700000000110,
                    )
                ],
            )
            self.assertEqual(
                conn.execute(
                    "SELECT id, owner_id, character_id, kind, content, version, updated_at "
                    "FROM memories ORDER BY id"
                ).fetchall(),
                [
                    (
                        "mem-1",
                        lc.OWNER_ID,
                        lc.CHAR_ID,
                        "preference",
                        "合成记忆：偏好乌龙茶",
                        2,
                        1700000000100,
                    ),
                    (
                        "mem-2",
                        lc.OWNER_ID,
                        lc.CHAR_ID,
                        "fact",
                        "合成记忆：常读科幻小说",
                        1,
                        1700000000200,
                    ),
                ],
            )
            self.assertEqual(
                conn.execute(
                    "SELECT owner_id, character_id, entity_type, entity_id, deleted_at "
                    "FROM tombstones ORDER BY entity_type, entity_id"
                ).fetchall(),
                [
                    (lc.OWNER_ID, lc.CHAR_ID, "contact", "contact-deleted", 1700000000800),
                    (lc.OWNER_ID, lc.CHAR_ID, "memory", "mem-deleted", 1700000000900),
                ],
            )
            self.assertEqual(
                dict(conn.execute("SELECT key, value FROM import_meta").fetchall()),
                {
                    "format_id": lc.TEST_FORMAT_ID,
                    "format_version": "1",
                    "export_id": export_id,
                    "tombstone_watermark": "1700000000900",
                    "owner_scope": lc.OWNER_ID,
                    "character_ids": '["char-alpha"]',
                },
            )
            indexes = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_schema WHERE type='index' "
                    "AND name NOT LIKE 'sqlite_%'"
                )
            }
            self.assertEqual(
                indexes,
                {"contacts_character", "memories_character", "tombstones_character"},
            )

    def test_shared_source_and_preview_do_not_leak_content(self) -> None:
        ws = self.new_ws()
        info = lc.create_synthetic_source(ws)
        self.assertGreater(info["size_bytes"], 300_000)
        self.assertEqual(info["integrity_check"], "ok")
        self.assertEqual(info["foreign_key_check"], "ok")
        source_sha = lc.md._sha256_file(ws.source_path)
        preview = lc.preview_export(ws)
        self.assertIs(preview["contains_content"], False)
        self.assertEqual(preview["format_status"], lc.TEST_FORMAT_STATUS)
        self.assertEqual(preview["counts"], {"owner": 1, "characters": 1, "contacts": 1, "memories": 2, "tombstones": 2})
        self.assertEqual(preview["tombstone_watermark"], 1700000000900)
        self.assertEqual(preview["excluded_counts"]["sensitive_credentials"], 1)
        self.assertEqual(preview["excluded_counts"]["permission_grants"], 1)
        self.assertEqual(preview["excluded_counts"]["restricted_memories"], 1)
        self.assertEqual(preview["excluded_counts"]["deleted_memories"], 1)
        self.assertEqual(preview["excluded_counts"]["disposable_fill"], lc.FILL_ROW_COUNT)
        preview_text = json.dumps(preview, ensure_ascii=False)
        for text in (*lc.EXCLUDED_SENTINELS, *lc.ALLOWED_CONTENT_STRINGS):
            self.assertNotIn(text, preview_text)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        with open_ro(ws.source_path) as conn:
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM disposable_fill").fetchone()[0],
                lc.FILL_ROW_COUNT,
            )

    def test_export_package_layout_whitelist_digest_and_excluded_absent(self) -> None:
        ws = self.new_ws()
        lc.create_synthetic_source(ws)
        source_before = lc.md._sha256_file(ws.source_path)
        exported = lc.export_package(ws, "clean")
        package = ws.export_root / "clean"
        self.assertEqual(
            sorted(str(p.relative_to(package)) for p in package.rglob("*") if p.is_file()),
            sorted(lc.EXPECTED_FILES),
        )
        all_bytes = b"".join(package_bytes(package).values())
        assert_no_excluded_sentinels(self, all_bytes, "export package")
        self.assertIn("合成记忆：偏好乌龙茶".encode("utf-8"), all_bytes)
        self.assertIn("合成记忆：常读科幻小说".encode("utf-8"), all_bytes)
        manifest = json.loads((package / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        self.assertEqual(set(manifest), lc.MANIFEST_KEYS)
        self.assertEqual(manifest["format_id"], lc.TEST_FORMAT_ID)
        self.assertEqual(manifest["format_status"], lc.TEST_FORMAT_STATUS)
        self.assertEqual(manifest["format_version"], 1)
        self.assertEqual(manifest["export_kind"], lc.TEST_EXPORT_KIND)
        self.assertEqual(manifest["owner_scope"], lc.OWNER_ID)
        self.assertEqual(manifest["character_ids"], [lc.CHAR_ID])
        self.assertEqual(manifest["counts"], exported["counts"])
        self.assertEqual(manifest["tombstone_watermark"], 1700000000900)
        self.assertEqual(manifest["allowed_fields"], {k: list(v) for k, v in lc.ALLOWED_FIELDS.items()})
        self.assertEqual(manifest["payload_size_bytes"], sum(f["size"] for f in manifest["files"].values()))
        self.assertEqual(len(manifest["files"]), len(lc.PAYLOAD_FILES))
        checksum_lines = (package / lc.CHECKSUMS_FILE).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(checksum_lines), len(lc.PAYLOAD_FILES))
        for line in checksum_lines:
            sha, rel = line.split("  ", 1)
            raw = (package / rel).read_bytes()
            self.assertEqual(sha, lc.md._sha256_bytes(raw))
            self.assertEqual(manifest["files"][rel], {"size": len(raw), "sha256": sha})
        self.assertEqual(
            manifest["payload_sha256"],
            lc.md._sha256_bytes((package / lc.CHECKSUMS_FILE).read_bytes()),
        )
        for rel in lc.PAYLOAD_FILES:
            if rel.endswith(".json"):
                rows = [json.loads((package / rel).read_text(encoding="utf-8"))]
                category = "owner" if rel.startswith("owner/") else "character"
            else:
                rows = [
                    json.loads(line)
                    for line in (package / rel).read_text(encoding="utf-8").splitlines()
                ]
                category = {
                    "data/contacts.jsonl": "contact",
                    "data/memories.jsonl": "memory",
                    "tombstones/tombstones.jsonl": "tombstone",
                }[rel]
            for row in rows:
                self.assertEqual(set(row), set(lc.ALLOWED_FIELDS[category]))
        validated = lc.validate_package(ws, package)
        self.assertEqual(validated.manifest["export_id"], exported["export_id"])
        self.assertEqual(len(validated.memories), 2)
        self.assertEqual(len(validated.tombstones), 2)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_before)
        for path in package.rglob("*"):
            if path.is_file():
                self.assertEqual(path.stat().st_nlink, 1)
                self.assertFalse(path.is_symlink())

    def test_import_isolated_fresh_database_repeated_and_no_overwrite(self) -> None:
        ws = self.make_workspace_with_export()
        package = ws.export_root / "clean"
        source_sha = lc.md._sha256_file(ws.source_path)
        package_before = lc.md._tree_snapshot(package)
        export_id = lc.validate_package(ws, package).manifest["export_id"]
        imported = lc.import_package(ws, package, "import-a")
        target = ws.import_root / "import-a.sqlite3"
        self.assertTrue(target.is_file())
        self.assertEqual(imported["export_id"], export_id)
        self.assertEqual(imported["counts"]["memories"], 2)
        self.assertEqual(imported["counts"]["tombstones"], 2)
        self.assertEqual(imported["tombstone_watermark"], 1700000000900)
        self.assertTrue(imported["validated_before_publish"])
        self.assertTrue(imported["source_package_unchanged"])
        self.assert_imported_database(ws, target, export_id)
        target_sha = lc.md._sha256_file(target)
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.import_package(ws, package, "import-a")
        self.assertEqual(lc.md._sha256_file(target), target_sha)
        second = lc.import_package(ws, package, "import-b")
        self.assertEqual(second["target_sha256"], target_sha)
        self.assert_imported_database(ws, ws.import_root / "import-b.sqlite3", export_id)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(package), package_before)

    def test_malformed_tampered_missing_extra_and_link_rejected(self) -> None:
        ws = self.make_workspace_with_export()
        clean = ws.export_root / "clean"
        source_sha = lc.md._sha256_file(ws.source_path)
        clean_before = lc.md._tree_snapshot(clean)

        bad = lc._copy_package_for_tamper(ws, "clean", "bad-version")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["format_version"] = 2
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(ws, bad, "format_version", (lc.PackageFormatError,))

        bad = lc._copy_package_for_tamper(ws, "clean", "official-id")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["format_id"] = "uaetheria.portable-export"
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(ws, bad, "official_format_id", (lc.PackageFormatError,))

        bad = lc._copy_package_for_tamper(ws, "clean", "manifest-extra")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["extra"] = "not-allowed"
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(ws, bad, "manifest_extra", (lc.PackageFormatError,))

        bad = lc._copy_package_for_tamper(ws, "clean", "payload-tamper")
        path = bad / "data/contacts.jsonl"
        path.write_bytes(path.read_bytes().replace(b"contact-1", b"contact-X", 1))
        self.expect_rejected(ws, bad, "payload_tamper", (lc.PackageValidationError,))

        bad = lc._copy_package_for_tamper(ws, "clean", "missing-file")
        (bad / "data/contacts.jsonl").unlink()
        self.expect_rejected(ws, bad, "missing_file", (lc.PackageValidationError,))

        bad = lc._copy_package_for_tamper(ws, "clean", "extra-file")
        (bad / "secrets.json").write_bytes(b'{"secret":"x"}\n')
        self.expect_rejected(ws, bad, "extra_file", (lc.PackageValidationError,))

        bad = lc._copy_package_for_tamper(ws, "clean", "symlink-entry")
        os.symlink(bad / "data/contacts.jsonl", bad / "data/links.jsonl")
        self.expect_rejected(
            ws, bad, "symlink_entry", (lc.SafetyBoundaryError, lc.PackageValidationError)
        )

        bad = lc._copy_package_for_tamper(ws, "clean", "hardlink-entry")
        os.link(bad / "data/contacts.jsonl", bad / "data/contacts-copy.jsonl")
        self.expect_rejected(
            ws, bad, "hardlink_entry", (lc.SafetyBoundaryError, lc.PackageValidationError)
        )

        link_pkg = ws.package_root / "link-package"
        os.symlink(clean, link_pkg)
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.validate_package(ws, link_pkg)
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.import_package(ws, link_pkg, "link-import")
        self.assertFalse(os.path.lexists(ws.import_root / "link-import.sqlite3"))
        # 越界：工作区内非 exports/packages 目录及工作区外路径都不被接受。
        for out_of_bounds in (ws.work_root, ws.root / "exports" / "missing"):
            with self.assertRaises((lc.SafetyBoundaryError, lc.PackageValidationError)):
                lc.validate_package(ws, out_of_bounds)
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.validate_package(ws, ws.root.parent / "outside-package")
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(clean), clean_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])

    def test_field_duplicate_scope_watermark_and_resurrection_rejected(self) -> None:
        ws = self.make_workspace_with_export()
        clean = ws.export_root / "clean"
        source_sha = lc.md._sha256_file(ws.source_path)
        clean_before = lc.md._tree_snapshot(clean)

        bad = lc._copy_package_for_tamper(ws, "clean", "extra-field")
        contacts = [
            json.loads(line)
            for line in (bad / "data/contacts.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        contacts[0]["secret"] = "should-not-be-allowed"
        (bad / "data/contacts.jsonl").write_bytes(lc._jsonl_bytes(contacts))
        self.expect_rejected(
            ws, bad, "extra_field", (lc.PackageValidationError,), "field whitelist"
        )

        bad = lc._copy_package_for_tamper(ws, "clean", "duplicate-contact")
        line = (bad / "data/contacts.jsonl").read_text(encoding="utf-8").splitlines()[0]
        (bad / "data/contacts.jsonl").write_text(line + "\n" + line + "\n", encoding="utf-8")
        self.expect_rejected(
            ws, bad, "duplicate_contact", (lc.PackageValidationError,), "duplicate"
        )

        bad = lc._copy_package_for_tamper(ws, "clean", "cross-scope")
        memories = [
            json.loads(line)
            for line in (bad / "data/memories.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        memories[0]["owner_id"] = lc.OTHER_OWNER_ID
        (bad / "data/memories.jsonl").write_bytes(lc._jsonl_bytes(memories))
        self.expect_rejected(
            ws, bad, "cross_scope", (lc.PackageValidationError,), "cross-scope"
        )

        bad = lc._copy_package_for_tamper(ws, "clean", "watermark-rollback")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["tombstone_watermark"] = 1700000000800
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(
            ws, bad, "watermark_rollback", (lc.PackageValidationError,), "watermark"
        )

        bad = lc._copy_package_for_tamper(ws, "clean", "drop-latest-tombstone")
        lines = (bad / "tombstones/tombstones.jsonl").read_text(encoding="utf-8").splitlines()
        kept = [
            line
            for line in lines
            if json.loads(line)["entity_id"] != "mem-deleted"
        ]
        (bad / "tombstones/tombstones.jsonl").write_text(
            "\n".join(kept) + "\n", encoding="utf-8"
        )
        self.expect_rejected(
            ws,
            bad,
            "drop_latest_tombstone",
            (lc.PackageValidationError,),
            "watermark",
        )

        bad = lc._copy_package_for_tamper(ws, "clean", "resurrection")
        active_line = (
            '{"character_id":"char-alpha","content":"'
            + lc.SENTINEL_DELETED
            + '","id":"mem-deleted","kind":"preference","owner_id":"owner-alpha",'
            '"updated_at":1700000001000,"version":1}\n'
        )
        (bad / "data/memories.jsonl").write_bytes(
            (bad / "data/memories.jsonl").read_bytes() + active_line.encode("utf-8")
        )
        self.expect_rejected(
            ws,
            bad,
            "deleted_resurrection",
            (lc.PackageValidationError,),
            "resurrection",
        )
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(clean), clean_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])

    def test_export_failure_and_import_interruption_cleanup(self) -> None:
        ws = self.make_workspace_with_export("existing-export")
        source_sha = lc.md._sha256_file(ws.source_path)
        existing = ws.export_root / "existing-export"
        existing_before = lc.md._tree_snapshot(existing)

        def fail_export() -> None:
            raise lc.LifecycleInterrupted("injected export interruption")

        with self.assertRaises(lc.LifecycleInterrupted):
            lc.export_package(ws, "interrupted-export", _before_publish_hook=fail_export)
        self.assertFalse(os.path.lexists(ws.export_root / "interrupted-export"))
        self.assertEqual(list(ws.export_root.glob(lc.STAGING_PREFIX + "*")), [])
        self.assertEqual(lc.md._tree_snapshot(existing), existing_before)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)

        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import lifecycle_drill as lc\n"
            "ws = lc.Workspace.open(sys.argv[2])\n"
            "pkg = ws.export_root / sys.argv[3]\n"
            "def hook():\n"
            "    os._exit(lc.IMPORT_INTERRUPT_EXIT_CODE)\n"
            "lc.import_package(ws, pkg, sys.argv[4], _before_publish_hook=hook)\n"
            "os._exit(0)\n"
        )
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                "-c",
                child_code,
                str(HERE),
                str(ws.root),
                "existing-export",
                "interrupted-import",
            ],
            capture_output=True,
            text=True,
            timeout=lc.CHILD_TIMEOUT_SECONDS,
            env=env,
        )
        self.assertEqual(proc.returncode, lc.IMPORT_INTERRUPT_EXIT_CODE, proc.stderr)
        self.assertFalse(os.path.lexists(ws.import_root / "interrupted-import.sqlite3"))
        residue = list(ws.import_root.glob(lc.STAGING_PREFIX + "*"))
        self.assertEqual(len(residue), 1)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(existing), existing_before)
        reopened = lc.Workspace.open(ws.root)
        removed_1 = reopened.cleanup_staging()
        removed_2 = reopened.cleanup_staging()
        self.assertEqual(len(removed_1), 1)
        self.assertEqual(removed_2, [])
        self.assertEqual(list(ws.import_root.glob(lc.STAGING_PREFIX + "*")), [])
        retried = lc.import_package(reopened, existing, "retried-import")
        self.assertEqual(retried["tombstone_watermark"], 1700000000900)
        self.assertTrue((ws.import_root / "retried-import.sqlite3").is_file())
        self.assertEqual(lc.md._tree_snapshot(existing), existing_before)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)

    def test_import_refuses_existing_target_sidecars_and_keeps_inputs(self) -> None:
        ws = self.make_workspace_with_export()
        package = ws.export_root / "clean"
        source_sha = lc.md._sha256_file(ws.source_path)
        package_before = lc.md._tree_snapshot(package)
        occupied = ws.import_root / "occupied.sqlite3"
        occupied.write_bytes(b"KEEP-ME")
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.import_package(ws, package, "occupied")
        self.assertEqual(occupied.read_bytes(), b"KEEP-ME")
        sidecar_target = ws.import_root / "sidecar.sqlite3"
        sidecar = Path(str(sidecar_target) + "-wal")
        sidecar.write_bytes(b"STALE")
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.import_package(ws, package, "sidecar")
        self.assertFalse(os.path.lexists(sidecar_target))
        self.assertEqual(sidecar.read_bytes(), b"STALE")
        self.assertEqual(list(ws.import_root.glob(lc.STAGING_PREFIX + "*")), [])
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(package), package_before)

    def test_self_consistent_old_package_replay_after_source_deletion(self) -> None:
        ws = self.make_workspace_with_export("old")
        old_package = ws.export_root / "old"
        old_before = lc.md._tree_snapshot(old_package)
        assert_package_self_consistent(self, old_package)
        # 模拟源库后续删除 mem-2，tombstone 时间与现有最大水位相同（900）。
        lc._simulate_source_deletion(
            ws, "memory", "mem-2", 1700000000900, mark_memory_deleted=True
        )
        updated_source_sha = lc.md._sha256_file(ws.source_path)
        assert_package_self_consistent(self, old_package)
        self.expect_rejected(
            ws,
            old_package,
            "old_self_consistent_replay",
            (lc.PackageValidationError,),
            "resurrection",
        )
        self.assertEqual(lc.md._sha256_file(ws.source_path), updated_source_sha)
        self.assertEqual(lc.md._tree_snapshot(old_package), old_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])
        # 更新源后重新导出：排除已删内容、携带新墓碑，正常校验与导入。
        lc.export_package(ws, "new")
        new_package = ws.export_root / "new"
        assert_package_self_consistent(self, new_package)
        validated = lc.validate_package(ws, new_package)
        self.assertEqual(validated.manifest["counts"]["memories"], 1)
        self.assertEqual(validated.manifest["counts"]["tombstones"], 3)
        self.assertEqual(validated.manifest["tombstone_watermark"], 1700000000900)
        imported = lc.import_package(ws, new_package, "new-import")
        self.assertEqual(imported["counts"]["memories"], 1)
        self.assertEqual(imported["tombstone_watermark"], 1700000000900)
        target = ws.import_root / "new-import.sqlite3"
        self.assertTrue(target.is_file())
        self.assertNotIn("合成记忆：常读科幻小说".encode("utf-8"), target.read_bytes())
        with open_ro(target) as conn:
            self.assertEqual(
                [row[0] for row in conn.execute("SELECT id FROM memories ORDER BY id")],
                ["mem-1"],
            )
            self.assertEqual(
                conn.execute(
                    "SELECT entity_type, entity_id, deleted_at FROM tombstones "
                    "WHERE entity_id='mem-2'"
                ).fetchall(),
                [("memory", "mem-2", 1700000000900)],
            )
        self.assertEqual(lc.md._sha256_file(ws.source_path), updated_source_sha)
        self.assertEqual(lc.md._tree_snapshot(old_package), old_before)

    def test_old_package_watermark_rollback_against_newer_source_rejected(self) -> None:
        ws = self.make_workspace_with_export("old")
        old_package = ws.export_root / "old"
        old_before = lc.md._tree_snapshot(old_package)
        assert_package_self_consistent(self, old_package)
        lc._simulate_source_deletion(ws, "memory", "mem-restricted", 1700000000950)
        source_sha = lc.md._sha256_file(ws.source_path)
        assert_package_self_consistent(self, old_package)
        self.expect_rejected(
            ws,
            old_package,
            "old_watermark_rollback",
            (lc.PackageValidationError,),
            "watermark rollback",
        )
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(old_package), old_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])
        lc.export_package(ws, "new")
        new_package = ws.export_root / "new"
        validated = lc.validate_package(ws, new_package)
        self.assertEqual(validated.manifest["tombstone_watermark"], 1700000000950)
        self.assertEqual(validated.manifest["counts"]["tombstones"], 3)
        imported = lc.import_package(ws, new_package, "new-import")
        self.assertEqual(imported["tombstone_watermark"], 1700000000950)
        self.assertTrue((ws.import_root / "new-import.sqlite3").is_file())

    def test_same_max_tombstone_omission_and_rollback_rejected(self) -> None:
        ws = self.make_workspace_with_export("old")
        old_package = ws.export_root / "old"
        old_before = lc.md._tree_snapshot(old_package)
        # 最大水位仍为 900：新增 contact-later@900，旧包漏掉该当前墓碑。
        lc._simulate_source_deletion(ws, "contact", "contact-later", 1700000000900)
        source_sha = lc.md._sha256_file(ws.source_path)
        assert_package_self_consistent(self, old_package)
        self.expect_rejected(
            ws,
            old_package,
            "same_max_omission",
            (lc.PackageValidationError,),
            "missing current local tombstone",
        )
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(old_package), old_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])
        lc.export_package(ws, "baseline-package")
        baseline_package = ws.export_root / "baseline-package"
        lc.validate_package(ws, baseline_package)
        baseline_before = lc.md._tree_snapshot(baseline_package)
        # 自洽包回退单个墓碑时间 800→700，最大时间仍为 900，重算摘要与清单。
        rolled = lc._copy_package_for_tamper(
            ws, "baseline-package", "rolled-back-tombstone"
        )
        tombstone_file = rolled / "tombstones/tombstones.jsonl"
        rows = [
            json.loads(line)
            for line in tombstone_file.read_text(encoding="utf-8").splitlines()
        ]
        for row in rows:
            if row["entity_type"] == "contact" and row["entity_id"] == "contact-deleted":
                row["deleted_at"] = 1700000000700
        tombstone_file.write_bytes(lc._jsonl_bytes(rows))
        refresh_package_integrity(rolled)
        assert_package_self_consistent(self, rolled)
        rolled_manifest = json.loads(
            (rolled / lc.MANIFEST_FILE).read_text(encoding="utf-8")
        )
        self.assertEqual(rolled_manifest["tombstone_watermark"], 1700000000900)
        self.expect_rejected(
            ws,
            rolled,
            "rolled_back_tombstone",
            (lc.PackageValidationError,),
            "rolled back against local source baseline",
        )
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(baseline_package), baseline_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])
        imported = lc.import_package(ws, baseline_package, "baseline-import")
        self.assertEqual(imported["tombstone_watermark"], 1700000000900)

    def test_duplicate_json_keys_and_boolean_integers_rejected(self) -> None:
        ws = self.make_workspace_with_export()
        clean = ws.export_root / "clean"
        source_sha = lc.md._sha256_file(ws.source_path)
        clean_before = lc.md._tree_snapshot(clean)
        # manifest 重复键
        bad = lc._copy_package_for_tamper(ws, "clean", "dup-manifest-key")
        raw = (bad / lc.MANIFEST_FILE).read_text(encoding="utf-8")
        needle = '"format_version": 1,'
        self.assertIn(needle, raw)
        (bad / lc.MANIFEST_FILE).write_text(
            raw.replace(needle, needle + '\n  "format_version": 1,', 1),
            encoding="utf-8",
        )
        self.expect_rejected(
            ws,
            bad,
            "dup_manifest_key",
            (lc.PackageFormatError,),
            "duplicate JSON key",
        )
        # JSONL 重复键
        bad = lc._copy_package_for_tamper(ws, "clean", "dup-jsonl-key")
        path = bad / "data/contacts.jsonl"
        raw = path.read_text(encoding="utf-8")
        needle = '"id":"contact-1"'
        self.assertIn(needle, raw)
        path.write_text(
            raw.replace(needle, '"id":"contact-1","id":"contact-2"', 1),
            encoding="utf-8",
        )
        self.expect_rejected(
            ws,
            bad,
            "dup_jsonl_key",
            (lc.PackageValidationError,),
            "duplicate JSON key",
        )
        # owner JSON 重复键
        bad = lc._copy_package_for_tamper(ws, "clean", "dup-owner-key")
        path = bad / "owner/owner.json"
        raw = path.read_text(encoding="utf-8")
        needle = '"owner_id": "owner-alpha"'
        self.assertIn(needle, raw)
        path.write_text(
            raw.replace(needle, needle + ',\n  "owner_id": "owner-x"', 1),
            encoding="utf-8",
        )
        self.expect_rejected(
            ws,
            bad,
            "dup_owner_key",
            (lc.PackageValidationError,),
            "duplicate JSON key",
        )
        # 布尔冒充整数：格式版本 True == 1
        bad = lc._copy_package_for_tamper(ws, "clean", "bool-version")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["format_version"] = True
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(
            ws,
            bad,
            "bool_format_version",
            (lc.PackageFormatError,),
            "must be an integer",
        )
        # 布尔冒充整数：counts owner True == 1
        bad = lc._copy_package_for_tamper(ws, "clean", "bool-count")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["counts"]["owner"] = True
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(
            ws,
            bad,
            "bool_count",
            (lc.PackageFormatError,),
            "non-negative integers",
        )
        # 布尔冒充整数：墓碑水位 True 不再按整数接受
        bad = lc._copy_package_for_tamper(ws, "clean", "bool-watermark")
        manifest = json.loads((bad / lc.MANIFEST_FILE).read_text(encoding="utf-8"))
        manifest["tombstone_watermark"] = True
        rewrite_json(bad / lc.MANIFEST_FILE, manifest)
        self.expect_rejected(
            ws,
            bad,
            "bool_watermark",
            (lc.PackageFormatError,),
            "must be an integer",
        )
        # 布尔冒充整数：记录 version True == 1
        bad = lc._copy_package_for_tamper(ws, "clean", "bool-record-version")
        path = bad / "data/memories.jsonl"
        rows = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
        ]
        for row in rows:
            if row["id"] == "mem-2":
                row["version"] = True
        path.write_bytes(lc._jsonl_bytes(rows))
        self.expect_rejected(
            ws,
            bad,
            "bool_record_version",
            (lc.PackageValidationError,),
            "must be an integer",
        )
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(lc.md._tree_snapshot(clean), clean_before)
        self.assertEqual(list(ws.import_root.iterdir()), [])

    def test_d04_space_reclaim_metrics_and_logical_preservation(self) -> None:
        ws = self.new_ws()
        lc.create_synthetic_source(ws)
        source_sha = lc.md._sha256_file(ws.source_path)
        source_size = ws.source_path.stat().st_size
        result = lc.optimize_storage(ws, "compacted")
        target = ws.optimized_root / "compacted.sqlite3"
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_nlink, 1)
        for suffix in lc.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(target) + suffix))
        self.assertEqual(result["source_unchanged"], True)
        self.assertEqual(result["used_disposable_fill_only"], True)
        self.assertEqual(result["deleted_core_records"], 0)
        self.assertEqual(result["source_size_bytes"], source_size)
        self.assertEqual(result["before_vacuum_size_bytes"], source_size)
        self.assertEqual(result["source_page_count"], result["before_vacuum_page_count"])
        self.assertGreater(result["freelist_count_before"], 0)
        self.assertEqual(result["freelist_count_after"], 0)
        self.assertGreater(result["reclaimed_bytes"], 100_000)
        self.assertEqual(
            result["reclaimed_bytes"],
            result["before_vacuum_size_bytes"] - result["optimized_size_bytes"],
        )
        self.assertEqual(
            result["reclaimed_pages"],
            result["before_vacuum_page_count"] - result["optimized_page_count"],
        )
        self.assertLess(result["optimized_size_bytes"], result["before_vacuum_size_bytes"])
        self.assertLess(result["optimized_page_count"], result["before_vacuum_page_count"])
        self.assertEqual(result["integrity_check"], "ok")
        self.assertEqual(result["foreign_key_check"], "ok")
        self.assertEqual(result["logical_records_preserved"], True)
        self.assertEqual(result["structure_and_indexes_preserved"], True)
        self.assertEqual(result["index_count"], 3)
        self.assertEqual(
            {row[0] for row in result["indexes"]},
            {"contacts_character", "memories_character", "tombstones_character"},
        )
        self.assertEqual(result["tombstone_watermark"], 1700000000999)
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        with open_ro(ws.source_path) as src, open_ro(target) as opt:
            self.assertEqual(
                lc.md._schema_fingerprint(src), lc.md._schema_fingerprint(opt)
            )
            source_tables = [
                row[0]
                for row in src.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                )
            ]
            self.assertEqual(
                source_tables,
                [
                    "characters",
                    "contacts",
                    "disposable_fill",
                    "memories",
                    "owners",
                    "permission_grants",
                    "sensitive_credentials",
                    "tombstones",
                ],
            )
            for table in source_tables:
                if table == lc.DISPOSABLE_TABLE:
                    continue
                cols = [
                    row[1] for row in src.execute(f'PRAGMA table_info("{table}")')
                ]
                quoted = ",".join(f'"{c}"' for c in cols)
                src_rows = sorted(
                    repr(tuple(r))
                    for r in src.execute(f'SELECT {quoted} FROM "{table}"')
                )
                opt_rows = sorted(
                    repr(tuple(r))
                    for r in opt.execute(f'SELECT {quoted} FROM "{table}"')
                )
                self.assertEqual(opt_rows, src_rows, f"table changed: {table}")
            self.assertEqual(
                opt.execute(f"SELECT COUNT(*) FROM {lc.DISPOSABLE_TABLE}").fetchone()[0],
                0,
            )
            self.assertEqual(
                opt.execute(
                    "SELECT owner_id,character_id,entity_type,entity_id,deleted_at "
                    "FROM tombstones ORDER BY entity_type,entity_id"
                ).fetchall(),
                src.execute(
                    "SELECT owner_id,character_id,entity_type,entity_id,deleted_at "
                    "FROM tombstones ORDER BY entity_type,entity_id"
                ).fetchall(),
            )
            self.assertEqual(opt.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(opt.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertEqual(
                opt.execute("PRAGMA freelist_count").fetchone()[0], 0
            )

    def test_d04_rejections_space_copy_failure_and_source_guard(self) -> None:
        ws = self.new_ws()
        lc.create_synthetic_source(ws)
        source_sha = lc.md._sha256_file(ws.source_path)
        with self.assertRaises(lc.StorageSpaceError):
            lc.optimize_storage(ws, "no-space", free_bytes_fn=lambda _p: 0)
        self.assertFalse(os.path.lexists(ws.optimized_root / "no-space.sqlite3"))
        self.assertEqual(list(ws.work_root.iterdir()), [])
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)

        def corrupt(path: Path) -> None:
            data = bytearray(path.read_bytes())
            data[4096] ^= 0xFF
            path.write_bytes(bytes(data))

        with self.assertRaises(lc.LifecycleError):
            lc.optimize_storage(ws, "corrupt", _after_vacuum_hook=corrupt)
        self.assertFalse(os.path.lexists(ws.optimized_root / "corrupt.sqlite3"))
        self.assertEqual(list(ws.work_root.glob(lc.STAGING_PREFIX + "*")), [])
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)

        occupied = ws.optimized_root / "occupied.sqlite3"
        occupied.write_bytes(b"KEEP")
        with self.assertRaises(lc.SafetyBoundaryError):
            lc.optimize_storage(ws, "occupied")
        self.assertEqual(occupied.read_bytes(), b"KEEP")
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)

        ws2 = self.new_ws()
        lc.create_synthetic_source(ws2)
        raw = bytearray(ws2.source_path.read_bytes())
        raw[4096] ^= 0x55
        ws2.source_path.write_bytes(bytes(raw))
        corrupted_sha = lc.md._sha256_file(ws2.source_path)
        with self.assertRaises(lc.LifecycleError):
            lc.optimize_storage(ws2, "should-not-publish")
        self.assertFalse(os.path.lexists(ws2.optimized_root / "should-not-publish.sqlite3"))
        self.assertEqual(lc.md._sha256_file(ws2.source_path), corrupted_sha)
        self.assertEqual(list(ws2.work_root.iterdir()), [])

    def test_d04_deterministic_interruption_cleanup_and_retry(self) -> None:
        ws = self.new_ws()
        lc.create_synthetic_source(ws)
        source_sha = lc.md._sha256_file(ws.source_path)
        occupied = ws.optimized_root / "occupied.sqlite3"
        occupied.write_bytes(b"KEEP")
        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import lifecycle_drill as lc\n"
            "ws = lc.Workspace.open(sys.argv[2])\n"
            "def hook():\n"
            "    os._exit(lc.OPTIMIZE_INTERRUPT_EXIT_CODE)\n"
            "lc.optimize_storage(ws, sys.argv[3], _before_publish_hook=hook)\n"
            "os._exit(0)\n"
        )
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                "-c",
                child_code,
                str(HERE),
                str(ws.root),
                "interrupted",
            ],
            capture_output=True,
            text=True,
            timeout=lc.CHILD_TIMEOUT_SECONDS,
            env=env,
        )
        self.assertEqual(proc.returncode, lc.OPTIMIZE_INTERRUPT_EXIT_CODE, proc.stderr)
        self.assertFalse(os.path.lexists(ws.optimized_root / "interrupted.sqlite3"))
        residue = list(ws.work_root.glob(lc.STAGING_PREFIX + "*"))
        self.assertEqual(len(residue), 1)
        self.assertEqual(occupied.read_bytes(), b"KEEP")
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        reopened = lc.Workspace.open(ws.root)
        removed_1 = reopened.cleanup_staging()
        removed_2 = reopened.cleanup_staging()
        self.assertEqual(len(removed_1), 1)
        self.assertEqual(removed_2, [])
        self.assertEqual(occupied.read_bytes(), b"KEEP")
        retry = lc.optimize_storage(reopened, "retried")
        self.assertGreater(retry["reclaimed_bytes"], 100_000)
        self.assertEqual(occupied.read_bytes(), b"KEEP")
        self.assertEqual(lc.md._sha256_file(ws.source_path), source_sha)
        self.assertTrue((ws.optimized_root / "retried.sqlite3").is_file())

    def test_cleanup_staging_is_scoped_and_idempotent(self) -> None:
        ws1 = self.new_ws()
        ws2 = self.new_ws()
        stale = ws1.work_root / (lc.STAGING_PREFIX + "optimize-stale")
        stale.mkdir()
        (stale / "working.sqlite3").write_bytes(b"STALE")
        stale_import = ws1.import_root / (lc.STAGING_PREFIX + "import-stale.partial")
        stale_import.write_bytes(b"STALE-I")
        published = ws1.import_root / "published.sqlite3"
        published.write_bytes(b"KEEP-PUBLISHED")
        unrelated = ws1.source_path.parent / "unrelated.txt"
        unrelated.write_bytes(b"KEEP-UNRELATED")
        sibling = ws2.work_root / (lc.STAGING_PREFIX + "optimize-sibling")
        sibling.mkdir()
        (sibling / "working.sqlite3").write_bytes(b"SIBLING")
        removed_1 = ws1.cleanup_staging()
        self.assertEqual(
            sorted(removed_1),
            sorted(
                [
                    str(stale.relative_to(ws1.root)),
                    str(stale_import.relative_to(ws1.root)),
                ]
            ),
        )
        self.assertFalse(stale.exists())
        self.assertFalse(stale_import.exists())
        self.assertEqual(published.read_bytes(), b"KEEP-PUBLISHED")
        self.assertEqual(unrelated.read_bytes(), b"KEEP-UNRELATED")
        self.assertTrue((sibling / "working.sqlite3").exists())
        self.assertEqual(ws1.cleanup_staging(), [])
        self.assertEqual(published.read_bytes(), b"KEEP-PUBLISHED")
        ws1.cleanup()
        self.assertFalse(ws1.root.exists())
        self.assertTrue(ws2.root.exists())
        ws2.cleanup()
        self.assertFalse(ws2.root.exists())

    def test_cli_drill_json_report(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [sys.executable, "-B", "-W", "error", str(SCRIPT), "drill"],
            capture_output=True,
            text=True,
            timeout=120,
            env=env,
            cwd=str(HERE.parent.parent),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["format"], lc.REPORT_FORMAT)
        self.assertIs(report["synthetic_only"], True)
        self.assertIs(report["test_only_format"], True)
        self.assertEqual(report["format_status"], lc.TEST_FORMAT_STATUS)
        self.assertEqual(
            set(report["scenarios"]),
            {
                "d03_export_import",
                "d03_rejections",
                "d03_interruption",
                "d04_space_reclaim",
                "d04_rejections_interruption",
            },
        )
        for name, detail in report["scenarios"].items():
            self.assertTrue(detail["passed"], f"{name}: {detail}")
        metrics = report["scenarios"]["d04_space_reclaim"]
        self.assertGreater(metrics["reclaimed_bytes"], 100_000)
        self.assertGreater(metrics["reclaimed_pages"], 0)
        self.assertEqual(metrics["freelist_count_after"], 0)
        self.assertEqual(metrics["source_unchanged"], True)
        rejections = report["scenarios"]["d03_rejections"]
        for key in (
            "self_consistent_old_package_rejected",
            "same_max_tombstone_omission_rejected",
            "duplicate_json_keys_rejected",
            "boolean_integers_rejected",
            "new_package_after_source_deletion_ok",
            "new_package_after_same_max_tombstone_ok",
            "no_rejected_import_published",
            "old_package_unchanged",
            "source_unchanged",
        ):
            self.assertIs(rejections[key], True, key)
        self.assertIn(
            "self_consistent_old_package_replay",
            rejections["rejected_cases"],
        )
        self.assertIn(
            "same_max_tombstone_omission",
            rejections["rejected_cases"],
        )
        if lc.RUNTIME_DIR.exists():
            self.assertEqual(list(lc.RUNTIME_DIR.glob(lc.WORKSPACE_PREFIX + "*")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
