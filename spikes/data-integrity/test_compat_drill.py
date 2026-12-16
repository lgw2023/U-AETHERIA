#!/usr/bin/env python3
"""D13 跨版本备份兼容/迁移恢复测试：三版本往返、跨 Python 交接、拒绝与中断重试。"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import migration_drill as md  # noqa: E402
import compat_drill as d13  # noqa: E402


class CompatDrillTests(unittest.TestCase):
    def test_quick_drill_all_versions_offline_guard_and_cleanup(self) -> None:
        sentinel = md.Workspace.create()
        self.addCleanup(
            lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None
        )
        sentinel_manifest = cd.sha256_file(sentinel.root / md.WORKSPACE_MANIFEST_NAME)
        report = d13.run_compat_drill()
        self.assertTrue(os.path.lexists(sentinel.root))
        self.assertEqual(
            cd.sha256_file(sentinel.root / md.WORKSPACE_MANIFEST_NAME), sentinel_manifest
        )
        self.assertEqual(report["format"], d13.REPORT_FORMAT)
        self.assertEqual(report["format_version"], d13.REPORT_VERSION)
        self.assertTrue(report["synthetic_only"])
        self.assertEqual(report["status"], "ok")
        self.assertEqual(tuple(report["scenarios"].keys()), d13.SCENARIO_NAMES)
        self.assertEqual(
            report["cleanup"]["cleanup_scope"], "own_case_workspaces_only"
        )
        self.assertTrue(report["cleanup"]["own_workspaces_removed"])
        self.assertFalse(report["cleanup"]["other_workspaces_counted_or_touched"])
        self.assertEqual(
            set(report["cleanup"]["case_workspace_checks"]),
            set(d13.SCENARIO_NAMES),
        )
        self.assertTrue(
            all(report["cleanup"]["case_workspace_checks"].values())
        )
        self.assertNotIn("life_workspaces_remaining", report["cleanup"])
        for version in (23, 24, 25):
            name = f"v{version}_roundtrip"
            detail = report["scenarios"][name]
            self.assertTrue(detail["passed"])
            self.assertEqual(detail["start_version"], version)
            self.assertEqual(detail["target_version"], 25)
            self.assertTrue(detail["workspace_removed"])
            self.assertTrue(all(detail["comparisons"].values()))
            self.assertEqual(len(detail["comparisons"]), 21)
            self.assertTrue(detail["idempotence"]["business_data_digest_unchanged"])
            self.assertEqual(detail["idempotence"]["applied_steps"], [])
            guard = detail["offline_activation_guard"]
            self.assertTrue(guard["source_database_unavailable"])
            self.assertTrue(guard["offline_validation_only"])
            self.assertFalse(guard["latest_deletion_revocation_authority_verified"])
            self.assertFalse(guard["activation_allowed"])
            self.assertFalse(guard["activation_performed"])
            self.assertTrue(guard["no_activation"])
            self.assertTrue(guard["unsupported_without_authority"])
            self.assertFalse(guard["real_business_activation"])
            cross = detail["cross_python"]
            self.assertTrue(cross["available"])
            self.assertTrue(cross["handoff_performed"])
            self.assertEqual(cross["child_exit_code"], 0)
            self.assertTrue(cross["python_versions_differ"])
            self.assertIsInstance(cross["parent_sqlite_version"], str)
            self.assertIsInstance(cross["child_sqlite_version"], str)
            self.assertIsInstance(cross["sqlite_versions_differ"], bool)
        for name in ("rejections", "interruption_retry"):
            self.assertTrue(report["scenarios"][name]["passed"])
            self.assertTrue(all(report["scenarios"][name]["checks"].values()))
        self.assertGreater(report["duration_ms"], 0)
        dumped = json.dumps(report)
        for forbidden in (
            str(md.REPO_ROOT),
            str(HERE),
            "/Volumes",
            ".runtime",
            "合成历史问题",
            "偏好乌龙茶",
            "owner-alpha",
            "char-alpha",
        ):
            self.assertNotIn(forbidden, dumped)
        self.assertTrue(
            any("offline_restore" in item for item in report["limits"])
        )
        self.assertNotIn(sentinel.root.name, dumped)

    def test_cross_python_actual_handoff_records_distinct_versions(self) -> None:
        catalog = md.load_migration_catalog()
        distinct = d13.find_distinct_python()
        detail = d13._roundtrip_case(24, catalog, cross_python=True)
        self.assertTrue(detail["passed"])
        self.assertTrue(all(detail["comparisons"].values()))
        self.assertTrue(detail["workspace_removed"])
        cross = detail["cross_python"]
        if distinct is None:
            self.assertFalse(cross["available"])
            self.assertFalse(cross["handoff_performed"])
        else:
            self.assertTrue(cross["available"])
            self.assertTrue(cross["handoff_performed"])
            self.assertEqual(cross["child_exit_code"], 0)
            self.assertTrue(cross["python_versions_differ"])
            self.assertNotEqual(
                cross["parent_python_version"].split(".")[:2],
                cross["child_python_version"].split(".")[:2],
            )
            self.assertEqual(
                cross["child_python_version"], distinct[1]["python_version"]
            )
        self.assertEqual(
            cross["parent_python_version"], d13.CURRENT_PYTHON_VERSION
        )
        self.assertEqual(
            cross["parent_sqlite_version"], d13.CURRENT_SQLITE_VERSION
        )
        self.assertEqual(detail["migration_applied_steps"], [25])

    def test_rejections_future_mislabel_corrupt_cross_workspace_rollback_overwrite(
        self,
    ) -> None:
        catalog = md.load_migration_catalog()
        result = d13.run_rejections(catalog)
        self.assertTrue(result["passed"])
        expected_checks = {
            "future_version_rejected",
            "version_mislabel_rejected",
            "corrupt_backup_rejected",
            "missing_metadata_rejected",
            "cross_workspace_backup_rejected",
            "tombstone_rollback_rejected",
            "revocation_rollback_rejected",
            "downgrade_rejected",
            "overwrite_restore_rejected",
            "overwrite_migration_target_rejected",
            "legacy_backup_unchanged",
        }
        self.assertEqual(set(result["checks"]), expected_checks)
        self.assertTrue(all(result["checks"].values()))
        self.assertTrue(result["old_version_still_restorable"])
        self.assertEqual(result["fixture_b_version"], 23)
        self.assertTrue(result["workspaces_removed"])
        self.assertEqual(
            result["workspace_removal_scope"], "own_workspaces_only"
        )

    def test_interruption_preserves_old_backup_and_retry_succeeds(self) -> None:
        catalog = md.load_migration_catalog()
        result = d13.run_interruption_retry(catalog)
        self.assertTrue(result["passed"])
        self.assertTrue(all(result["checks"].values()))
        self.assertEqual(
            set(result["checks"]),
            {
                "interruption_observed",
                "target_absent_after_interrupt",
                "staging_clean_after_interrupt",
                "legacy_backup_verified",
                "legacy_backup_unchanged",
                "restored_old_unchanged",
                "retry_succeeded",
                "old_backup_still_restorable",
            },
        )
        self.assertEqual(result["retry_applied_steps"], [24, 25])
        self.assertTrue(result["source_still_absent"])
        self.assertTrue(result["workspace_removed"])
        self.assertEqual(result["workspace_removal_scope"], "own_workspace_only")

    def test_target_backup_tamper_overwrite_and_restore_safety(self) -> None:
        catalog = md.load_migration_catalog()
        ws = md.Workspace.create()
        try:
            spec = md.create_legacy_fixture(ws, 24, catalog)
            md.create_verified_backup(ws, "legacy-v24", catalog)
            os.unlink(ws.source_path)
            cd.fsync_dir(ws.source_path.parent)
            md.restore_from_backup(ws, "legacy-v24", "old-restore", catalog)
            old_path = ws.restore_root / "old-restore.sqlite3"
            migrated = d13.migrate_restored_product(
                ws, old_path, 24, "target-v25", catalog, spec
            )
            target_path = ws.target_root / "target-v25.sqlite3"
            backup_info = d13.create_target_backup(
                ws,
                "target-v25",
                target_path,
                24,
                catalog,
                spec,
                migrated["applied_steps"],
            )
            self.assertEqual(backup_info["sqlite_user_version"], 25)
            verified = d13.verify_target_backup(
                ws, "target-v25", catalog, spec, 24
            )
            self.assertTrue(verified["ok"])
            self.assertEqual(
                verified["metadata"]["format"], d13.COMPAT_BACKUP_FORMAT
            )
            with self.assertRaises(md.SafetyBoundaryError):
                d13.create_target_backup(
                    ws,
                    "target-v25",
                    target_path,
                    24,
                    catalog,
                    spec,
                    migrated["applied_steps"],
                )
            restored = d13.restore_target_backup(
                ws, "target-v25", "v25-restored", catalog, spec, 24
            )
            restored_path = ws.restore_root / "v25-restored.sqlite3"
            restored_sha = cd.sha256_file(restored_path)
            self.assertEqual(restored["sha256"], restored_sha)
            backup_dir = ws.backup_root / "target-v25"
            backup_tree = md._tree_snapshot(backup_dir)
            with self.assertRaises(md.SafetyBoundaryError):
                d13.restore_target_backup(
                    ws, "target-v25", "v25-restored", catalog, spec, 24
                )
            self.assertEqual(cd.sha256_file(restored_path), restored_sha)
            self.assertEqual(md._tree_snapshot(backup_dir), backup_tree)

            def make_copy(name: str) -> Path:
                dest = ws.backup_root / name
                shutil.copytree(backup_dir, dest)
                return dest

            meta_tamper = make_copy("tamper-meta")
            meta_path = meta_tamper / "backup.json"
            meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
            meta["sqlite_user_version"] = 24
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(
                d13.verify_target_backup(ws, "tamper-meta", catalog, spec, 24)[
                    "ok"
                ]
            )
            meta_bool = make_copy("tamper-bool")
            meta_path = meta_bool / "backup.json"
            meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
            meta["format_version"] = True
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(
                d13.verify_target_backup(ws, "tamper-bool", catalog, spec, 24)[
                    "ok"
                ]
            )
            watermark_bool = make_copy("tamper-watermark-bool")
            meta_path = watermark_bool / "backup.json"
            meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["watermarks"]["tombstone_seq"], 1)
            meta["watermarks"]["tombstone_seq"] = True
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(
                d13.verify_target_backup(
                    ws, "tamper-watermark-bool", catalog, spec, 24
                )["ok"]
            )
            watermark_float = make_copy("tamper-watermark-float")
            meta_path = watermark_float / "backup.json"
            meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
            self.assertEqual(meta["watermarks"]["revoked_grant_version"], 3)
            meta["watermarks"]["revoked_grant_version"] = 3.0
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(
                d13.verify_target_backup(
                    ws, "tamper-watermark-float", catalog, spec, 24
                )["ok"]
            )
            self.assertFalse(d13._strict_json_equal(True, 1))
            self.assertFalse(d13._strict_json_equal(3.0, 3))
            workspace_tamper = make_copy("tamper-workspace")
            meta_path = workspace_tamper / "backup.json"
            meta = cd.strict_json_loads(meta_path.read_text(encoding="utf-8"))
            meta["workspace_id"] = "other-workspace"
            meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(
                d13.verify_target_backup(ws, "tamper-workspace", catalog, spec, 24)[
                    "ok"
                ]
            )
            db_tamper = make_copy("tamper-db")
            db_path = db_tamper / "backup.sqlite3"
            raw = bytearray(db_path.read_bytes())
            raw[len(raw) // 2] ^= 0xFF
            db_path.write_bytes(bytes(raw))
            self.assertFalse(
                d13.verify_target_backup(ws, "tamper-db", catalog, spec, 24)["ok"]
            )
            missing_meta = make_copy("missing-meta")
            (missing_meta / "backup.json").unlink()
            self.assertFalse(
                d13.verify_target_backup(ws, "missing-meta", catalog, spec, 24)[
                    "ok"
                ]
            )
            missing_db = make_copy("missing-db")
            (missing_db / "backup.sqlite3").unlink()
            self.assertFalse(
                d13.verify_target_backup(ws, "missing-db", catalog, spec, 24)["ok"]
            )
            self.assertTrue(
                d13.verify_target_backup(ws, "target-v25", catalog, spec, 24)["ok"]
            )
            self.assertEqual(md._tree_snapshot(backup_dir), backup_tree)
            self.assertFalse(os.path.lexists(ws.source_path))
        finally:
            ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_snapshot_new_column_defaults_tombstones_and_revocations(self) -> None:
        catalog = md.load_migration_catalog()
        r23 = d13._roundtrip_case(23, catalog, cross_python=False)
        r24 = d13._roundtrip_case(24, catalog, cross_python=False)
        self.assertTrue(r23["passed"])
        self.assertTrue(r24["passed"])
        s23 = r23["snapshot_summary"]
        s24 = r24["snapshot_summary"]
        self.assertEqual(s23["new_column_defaults"]["value"], 0)
        self.assertEqual(s23["new_column_defaults"]["expected_value"], 0)
        self.assertEqual(s23["new_column_defaults"]["sql_default"], "0")
        self.assertTrue(s23["new_column_defaults"]["matches_expected"])
        self.assertTrue(s23["new_column_defaults"]["new_v25_tables_empty"])
        self.assertEqual(
            s24["new_column_defaults"]["value"],
            s24["new_column_defaults"]["expected_value"],
        )
        self.assertEqual(
            s24["new_column_defaults"]["value"],
            s24["watermarks"]["adaptive_pacing"],
        )
        self.assertGreater(s23["tombstones"]["row_count"], 0)
        self.assertEqual(s23["tombstones"]["tombstone_seq"], 1)
        self.assertEqual(s23["revocations"]["revoked_grant_version"], 3)
        self.assertEqual(s23["withdrawn_at"]["expected_withdrawn_at"], 1730000000900)
        self.assertRegex(s23["legacy_snapshot_sha256"], r"^[0-9a-f]{64}$")
        self.assertRegex(s24["legacy_snapshot_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(s23["total_rows"], s24["total_rows"])
        self.assertEqual(r23["migration_applied_steps"], [24, 25])
        self.assertEqual(r24["migration_applied_steps"], [25])
        self.assertTrue(r23["idempotence"]["business_data_digest_unchanged"])
        self.assertTrue(r24["idempotence"]["business_data_digest_unchanged"])
        self.assertTrue(r23["workspace_removed"])
        self.assertTrue(r24["workspace_removed"])

    def test_mislabeled_restored_product_and_staging_cleanup(self) -> None:
        catalog = md.load_migration_catalog()
        ws = md.Workspace.create()
        try:
            spec = md.create_legacy_fixture(ws, 23, catalog)
            md.create_verified_backup(ws, "legacy-v23", catalog)
            os.unlink(ws.source_path)
            cd.fsync_dir(ws.source_path.parent)
            md.restore_from_backup(ws, "legacy-v23", "old", catalog)
            old_path = ws.restore_root / "old.sqlite3"
            old_sha = cd.sha256_file(old_path)
            with self.assertRaises(md.DatabaseVerificationError):
                d13.migrate_restored_product(
                    ws, old_path, 24, "wrong-version-target", catalog, spec
                )
            self.assertFalse(
                os.path.lexists(ws.target_root / "wrong-version-target.sqlite3")
            )
            self.assertEqual(
                [
                    entry.name
                    for root in (ws.work_root, ws.target_root)
                    for entry in root.iterdir()
                    if entry.name.startswith(md.STAGING_PREFIX)
                ],
                [],
            )
            self.assertEqual(cd.sha256_file(old_path), old_sha)
            result = d13.migrate_restored_product(
                ws, old_path, 23, "right-version-target", catalog, spec
            )
            self.assertEqual(result["applied_steps"], [24, 25])
            self.assertTrue(result["source_absent_during_migration"])
            self.assertFalse(os.path.lexists(ws.source_path))
        finally:
            ws.cleanup()
        self.assertFalse(os.path.lexists(ws.root))

    def test_cli_parser_rejects_external_paths_and_unknown_args(self) -> None:
        parser = d13.build_parser()
        self.assertEqual(parser.parse_args(["drill"]).command, "drill")
        self.assertEqual(parser.parse_args(["test"]).command, "test")
        self.assertTrue(parser.parse_args(["test", "--json"]).json)
        for bad in (
            ["drill", "/tmp/external"],
            ["drill", "--workspace", "/tmp/x"],
            ["test", "--root", "/tmp/x"],
            ["drill", "--duration", "1"],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    parser.parse_args(bad)


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        raise SystemExit(cd.run_unittest_cli(HERE, Path(__file__).name, json_output=True))
    if sys.argv[1:]:
        raise SystemExit("usage: test_compat_drill.py [--json]")
    unittest.main(verbosity=2)
