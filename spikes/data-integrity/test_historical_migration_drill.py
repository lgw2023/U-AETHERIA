#!/usr/bin/env python3
"""D33 历史非空合成资料 v20..v25 迁移演练专项测试（仅合成库）。"""
from __future__ import annotations

import copy
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import historical_migration_drill as h  # noqa: E402
import app_schema_audit_drill as d32  # noqa: E402
import migration_drill as md  # noqa: E402


def _copy_report(report):
    return json.loads(json.dumps(report, ensure_ascii=False))


class HistoricalMigrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, self.ws)

    def _cleanup_ws(self, ws) -> None:
        try:
            if os.path.lexists(ws.root):
                ws.cleanup()
        except Exception:
            pass

    def _source(self, version: int, mode: str = "pure", name: str | None = None) -> Path:
        return h.create_historical_source(
            self.ws, version, mode, name or f"t-v{version}-{mode[:1]}"
        )

    def _prep(self, version: int, mode: str = "pure", name: str | None = None):
        source = self._source(version, mode, name)
        return source, h.preflight(self.ws, source)

    def _backup(self, version: int, mode: str = "pure", suffix: str = "a"):
        source, pf = self._prep(version, mode, f"t-v{version}-{mode[:1]}-{suffix}")
        backup = h.create_historical_backup(
            self.ws, source, f"b-v{version}-{mode[:1]}-{suffix}", pf
        )
        return source, pf, backup

    def test_report_validator_cli_redaction_named_scenarios_and_cleanup(self) -> None:
        bare = h._scenario_failure(h.SCENARIO_NAMES[0])
        self.assertFalse(bare["passed"])
        sentinel_ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, sentinel_ws)
        sentinel = d32._create_json_sentinel(
            sentinel_ws, "keep.json", {"sentinel": True}
        )
        sentinel_sha = cd.sha256_file(sentinel)
        cmd = [
            sys.executable, "-B", "-W", "error",
            str(HERE / "historical_migration_drill.py"), "drill",
        ]
        proc = subprocess.run(
            cmd, cwd=str(d32.REPO_ROOT), capture_output=True, text=True,
            timeout=150, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        h.validate_historical_migration_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["format"], h.REPORT_FORMAT)
        self.assertEqual(set(report["scenarios"]), set(h.SCENARIO_NAMES))
        self.assertTrue(report["cleanup"]["workspace_removed"])
        self.assertEqual(report["cleanup"]["cleanup_scope"], "current_drill_workspaces_only")
        self.assertEqual(report["limits"], list(h.FIXED_LIMITS))
        self.assertEqual(report["redaction_policy"], h.REDACTION_POLICY)
        for name in h.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertTrue(h._summary_success_valid(name, item["summary"]))
        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
        self.assertNotIn("/", serialized)
        self.assertNotIn("\\", serialized)
        for token in (
            "char-", "mem-", "op-", "evt-", "SELECT", "CREATE", "sqlite",
            "aetheria_m0", "history_search_", "plan-hist", "src-v",
        ):
            self.assertNotIn(token, serialized)
        self.assertTrue(os.path.isdir(sentinel_ws.root))
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        sentinel_ws.cleanup()
        self.assertFalse(os.path.exists(sentinel_ws.root))
        for argv in (
            ["dri"], ["drill", "extra"], ["test", "--bogus", "secret-cli-token"],
            ["test", "--jso"], ["drill", "--bogus", "secret-cli-token"],
        ):
            bad = subprocess.run(
                [
                    sys.executable, "-B", "-W", "error",
                    str(HERE / "historical_migration_drill.py"), *argv,
                ],
                cwd=str(d32.REPO_ROOT), capture_output=True, text=True,
                timeout=20, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(bad.returncode, 2, argv)
            self.assertEqual(bad.stderr, "")
            failure = json.loads(bad.stdout)
            self.assertEqual(failure["status"], "failed")
            self.assertNotIn("secret-cli-token", bad.stdout)
            self.assertNotIn(str(d32.REPO_ROOT), bad.stdout)
            h.validate_historical_migration_report(failure)
        tampered = _copy_report(report)
        first = h.SCENARIO_NAMES[0]
        tampered["scenarios"][first]["summary"]["start_versions_covered"] = 5
        with self.assertRaises(h.HistoricalMigrationError):
            h.validate_historical_migration_report(tampered)
        tampered2 = _copy_report(report)
        tampered2["scenarios"][first]["checks"]["cleanup_ok"] = False
        with self.assertRaises(h.HistoricalMigrationError):
            h.validate_historical_migration_report(tampered2)
        tampered3 = _copy_report(report)
        tampered3["extra"] = "owner-alpha"
        with self.assertRaises(h.HistoricalMigrationError):
            h.validate_historical_migration_report(tampered3)
        tampered4 = _copy_report(report)
        tampered4["scenarios"][first]["summary"]["start_versions_covered"] = True
        with self.assertRaises(h.HistoricalMigrationError):
            h.validate_historical_migration_report(tampered4)

    def test_reference_manifest_catalog_and_expected_structure_fingerprints(self) -> None:
        manifest = d32.load_reference_manifest()
        self.assertEqual(manifest["a94_store_version"], 25)
        self.assertEqual(len(manifest["runtime_indexes"]), 2)
        self.assertEqual(d32.verify_reference()["ok"], True)
        catalog = h._catalog()
        self.assertEqual(catalog.target_version, 25)
        self.assertEqual(catalog.idempotent_version, 25)
        self.assertEqual(catalog.supported_upgrade_from, (23, 24))
        self.assertEqual(catalog.supported_source_versions, (23, 24, 25))
        self.assertEqual(catalog.manifest_digest, manifest["migration_manifest"]["sha256"])
        self.assertEqual(len(catalog.steps), 25)
        for step in catalog.steps[20:]:
            self.assertEqual(
                step.sha256,
                manifest["source_files"][f"aetheria_m0/migrations/{step.number:03d}.sql"],
            )
        pure_fps = set()
        for version in h.HISTORICAL_VERSIONS:
            pure = h.expected_snapshot(version, False)
            ref = d32.build_schema_reference(version)
            expected_fp, _ = md._reference_info(catalog, version)
            self.assertEqual(pure["fingerprint"], ref["fingerprint"])
            self.assertEqual(pure["fingerprint"], expected_fp)
            pure_fps.add(pure["fingerprint"])
            rt = h.expected_snapshot(version, True)
            self.assertEqual(rt["fingerprint"], h._fingerprint_objects(rt["objects"]))
            self.assertEqual(h._fingerprint_objects(rt["objects"]), rt["fingerprint"])
            self.assertNotEqual(rt["fingerprint"], pure["fingerprint"])
        self.assertEqual(len(pure_fps), 6)
        rt25 = d32.build_schema_reference(25, runtime=True)
        expected25 = h.expected_snapshot(25, True)
        self.assertEqual(expected25["fingerprint"], rt25["fingerprint"])
        self.assertTrue(h.verify_structure_snapshot(rt25, 25, True)["ok"])
        self.assertFalse(h.verify_structure_snapshot(rt25, 25, False)["ok"])
        self.assertFalse(
            h.verify_structure_snapshot(h.expected_snapshot(25, False), 25, True)["ok"]
        )
        self.assertFalse(
            any(m == "aetheria_m0" or m.startswith("aetheria_m0.") for m in sys.modules)
        )

    def test_historical_fixture_matrix_and_feature_initial_state_v20_to_v25(self) -> None:
        for start in h.HISTORICAL_VERSIONS:
            source, pf = self._prep(start, "pure", f"t-fix-v{start}")
            before = cd.sha256_file(source)
            self.assertEqual(pf["source_version"], start)
            self.assertEqual(pf["structure_mode"], "pure")
            self.assertEqual(pf["steps"], list(range(start + 1, 26)))
            self.assertTrue(pf["strict_fingerprint"])
            self.assertEqual(pf["required_free_bytes"], pf["source_size"] * 6 + 1024 * 1024)
            inspected = h._inspect_database(
                self.ws, source, legacy_version=start,
                start_version_for_fixture=start,
            )
            self.assertTrue(inspected["integrity_ok"])
            self.assertEqual(inspected["foreign_key_errors"], 0)
            facts = inspected["fixture_facts"]
            self.assertEqual(facts["tombstone_seq"], 1)
            self.assertEqual(facts["suppressed_tombstone_seq"], 1)
            self.assertEqual(facts["revoked_grant_version"], 3)
            self.assertEqual(facts["settings_version"], 5)
            self.assertEqual(facts["memory_active_version"], 2)
            self.assertEqual(facts["adaptive_pacing"], None if start < 24 else 1)
            for table, intro in h.FEATURE_TABLES.items():
                expected = 1 if intro <= start else None
                if expected is not None:
                    self.assertEqual(inspected["fixture_counts"][table], expected)
                else:
                    self.assertNotIn(table, inspected["fixture_counts"])
            conn = d32.open_controlled_connection(self.ws, source)
            try:
                owner_actor_id = conn.execute(
                    "SELECT id FROM actors WHERE kind='owner'"
                ).fetchone()[0]
                self.assertEqual(
                    tuple(conn.execute(
                        "SELECT quote,confirmed_by FROM role_observations WHERE evidence_id='ev-1'"
                    ).fetchone()),
                    ("合成观察", owner_actor_id),
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT status FROM reflection_attempts WHERE attempt_id='att-refl-1'"
                    ).fetchone()[0],
                    "admitted",
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT count(*) FROM reflection_text_grants WHERE receipt='receipt-refl-1'"
                    ).fetchone()[0],
                    1,
                )
                if start >= 21:
                    self.assertEqual(
                        conn.execute(
                            "SELECT status FROM continuous_attempts WHERE attempt_id='att-cont-1'"
                        ).fetchone()[0],
                        "unknown",
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT enabled FROM continuous_grants WHERE id='cont-grant-1'"
                        ).fetchone()[0],
                        1,
                    )
                if start >= 22:
                    self.assertEqual(
                        tuple(conn.execute(
                            "SELECT start,end FROM local_discovery_spans WHERE evidence_id='ev-1'"
                        ).fetchone()),
                        (0, 4),
                    )
                if start >= 23:
                    self.assertEqual(
                        conn.execute(
                            "SELECT memory_id FROM proactive_followups WHERE request_key='followup-hist'"
                        ).fetchone()[0],
                        "mem-active",
                    )
                if start == 25:
                    self.assertEqual(
                        tuple(conn.execute(
                            "SELECT delivery,outcome,event_id FROM local_auto_followup_items "
                            "WHERE plan_key='plan-hist' AND position=1"
                        ).fetchone()),
                        ("suppressed", "user_interaction", "evt-auto-hist"),
                    )
                    self.assertEqual(
                        conn.execute(
                            "SELECT count(*) FROM proactive_events WHERE event_id='evt-auto-hist'"
                        ).fetchone()[0],
                        0,
                    )
            finally:
                conn.close()
            self.assertEqual(cd.sha256_file(source), before)

    def test_full_upgrade_matrix_preserves_old_rows_new_tables_and_d32_relations(self) -> None:
        for start in h.HISTORICAL_VERSIONS:
            source, pf = self._prep(start, "pure", f"t-up-v{start}")
            target = h.upgrade_isolated(
                self.ws, source, f"u-v{start}", expected_info=pf
            )
            self.assertEqual(target["applied_steps"], list(range(start + 1, 26)))
            self.assertEqual(target["target_version"], 25)
            self.assertEqual(target["legacy_snapshot_sha256"], pf["legacy_snapshot_sha256"])
            self.assertTrue(target["d32_audit"]["ok"])
            self.assertEqual(target["d32_audit"]["classification"], "pure_sql_baseline")
            self.assertTrue(target["d32_audit"]["business_checked"])
            self.assertIs(target["d32_audit"]["business_ok"], True)
            self.assertIs(target["d32_audit"]["product_activation"], False)
            self.assertIs(target["d32_audit"]["in_place_upgrade"], False)
            self.assertEqual(
                target["watermarks"]["adaptive_pacing"], 0 if start <= 23 else 1
            )
            for table, intro in h.FEATURE_TABLES.items():
                expected = 1 if intro <= start else 0
                self.assertEqual(target["fixture_counts"][table], expected)
            if start == 25:
                rerun = h.upgrade_isolated(
                    self.ws, source, "u-v25-rerun", expected_info=pf
                )
                self.assertEqual(rerun["applied_steps"], [])
                h._equivalence_check(
                    self.ws, target["target_path"], rerun["target_path"],
                    start_version=25, structure_mode="pure",
                )
        # 初始化运行时索引副本与幂等重跑
        source, pf = self._prep(20, "pure", "t-up-init")
        target = h.upgrade_isolated(self.ws, source, "u-v20-init", expected_info=pf)
        init = h.initialize_runtime_indexes(
            self.ws, target["target_path"], "u-v20-rt", expected_info=pf
        )
        self.assertTrue(init["idempotent"])
        self.assertEqual(init["initialized_sha256"], init["reinitialized_sha256"])
        self.assertEqual(init["d32_audit"]["classification"], "runtime_a94_complete")
        self.assertTrue(init["d32_audit"]["ok"])
        self.assertIs(init["d32_audit"]["business_ok"], True)

    def test_backup_verify_hash_and_restore_independent_of_source(self) -> None:
        source, pf = self._prep(21, "pure", "t-rst-src")
        source_sha = cd.sha256_file(source)
        backup = h.create_historical_backup(self.ws, source, "b-rst", pf)
        self.assertEqual(backup["source_version"], 21)
        self.assertEqual(backup["backup_sha256"], cd.sha256_file(backup["backup_path"]))
        self.assertEqual(backup["metadata"]["source_version"], 21)
        self.assertEqual(backup["metadata"]["sha256"], backup["backup_sha256"])
        hidden = self.ws.db_root / "t-rst-hidden.sqlite3"
        os.replace(source, hidden)
        try:
            self.assertFalse(os.path.lexists(source))
            restored = h.restore_historical_backup(self.ws, "b-rst", "r-rst")
            self.assertEqual(restored["restore_version"], 21)
            self.assertEqual(restored["legacy_snapshot_sha256"], pf["legacy_snapshot_sha256"])
            self.assertEqual(restored["watermarks"], pf["watermarks"])
            self.assertEqual(restored["backup_sha256"], backup["backup_sha256"])
            self.assertTrue(os.path.isfile(restored["restore_path"]))
        finally:
            if os.path.lexists(hidden) and not os.path.lexists(source):
                os.replace(hidden, source)
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup["backup_sha256"])
        normal = h.upgrade_isolated(
            self.ws, backup["backup_path"], "u-rst-normal", expected_info=pf,
            expected_base_sha256=backup["backup_sha256"],
        )
        from_restore = h.upgrade_isolated(
            self.ws, restored["restore_path"], "u-rst-restored", expected_info=pf,
            expected_base_sha256=restored["restore_sha256"],
        )
        h._equivalence_check(
            self.ws, normal["target_path"], from_restore["target_path"],
            start_version=21, structure_mode="pure",
        )

    def test_isolated_upgrade_failure_rollback_retry_and_prior_committed_steps(self) -> None:
        source, pf = self._prep(20, "pure", "t-fault-src")
        backup = h.create_historical_backup(self.ws, source, "b-fault", pf)
        base_sha = backup["backup_sha256"]
        r1 = h._fault_step_case(
            self.ws, backup["backup_path"], expected_info=pf, step_number=22,
            work_name="f-t1", fault_kind="sql_failure",
            expected_base_sha256=backup["backup_sha256"],
        )
        self.assertEqual(r1["prior_committed_steps"], 1)
        self.assertTrue(r1["rolled_back"])
        self.assertTrue(r1["retried_to_v25"])
        self.assertEqual(r1["final_classification"], "pure_sql_baseline")
        source24, pf24 = self._prep(24, "pure", "t-fault-src24")
        backup24 = h.create_historical_backup(self.ws, source24, "b-fault24", pf24)
        r2 = h._fault_step_case(
            self.ws, backup24["backup_path"], expected_info=pf24, step_number=25,
            work_name="f-t2", fault_kind="sql_failure",
            expected_base_sha256=backup24["backup_sha256"],
        )
        self.assertEqual(r2["prior_committed_steps"], 0)
        self.assertTrue(r2["rolled_back"])
        self.assertTrue(r2["retried_to_v25"])
        self.assertEqual(cd.sha256_file(backup["backup_path"]), base_sha)
        self.assertFalse(os.path.lexists(self.ws.db_root / "f-t1.sqlite3"))
        self.assertFalse(os.path.lexists(self.ws.db_root / "f-t2.sqlite3"))
        self.assertEqual(h._catalog().manifest_digest, md.load_migration_catalog().manifest_digest)

    def test_interruption_after_sql_before_commit_rollback_and_retry(self) -> None:
        source, pf = self._prep(20, "pure", "t-int-src")
        backup = h.create_historical_backup(self.ws, source, "b-int", pf)
        r1 = h._fault_step_case(
            self.ws, backup["backup_path"], expected_info=pf, step_number=22,
            work_name="f-i1", fault_kind="interrupt_after_sql",
            expected_base_sha256=backup["backup_sha256"],
        )
        self.assertEqual(r1["prior_committed_steps"], 1)
        self.assertTrue(r1["rolled_back"])
        self.assertTrue(r1["retried_to_v25"])
        source24, pf24 = self._prep(24, "pure", "t-int-src24")
        backup24 = h.create_historical_backup(self.ws, source24, "b-int24", pf24)
        r2 = h._fault_step_case(
            self.ws, backup24["backup_path"], expected_info=pf24, step_number=25,
            work_name="f-i2", fault_kind="interrupt_before_commit",
            expected_base_sha256=backup24["backup_sha256"],
        )
        self.assertEqual(r2["prior_committed_steps"], 0)
        self.assertTrue(r2["rolled_back"])
        self.assertTrue(r2["retried_to_v25"])
        source22, pf22 = self._prep(22, "runtime_indexes", "t-int-src22")
        backup22 = h.create_historical_backup(self.ws, source22, "b-int22", pf22)
        r3 = h._fault_step_case(
            self.ws, backup22["backup_path"], expected_info=pf22, step_number=24,
            work_name="f-i3", fault_kind="interrupt_after_sql",
            expected_base_sha256=backup22["backup_sha256"],
        )
        self.assertEqual(r3["final_classification"], "runtime_a94_complete")
        self.assertTrue(r3["rolled_back"])
        self.assertTrue(r3["retried_to_v25"])
        for name in ("f-i1", "f-i2", "f-i3"):
            self.assertFalse(os.path.lexists(self.ws.db_root / f"{name}.sqlite3"))

    def test_runtime_index_preservation_and_reinit_idempotent_all_versions(self) -> None:
        for start in h.HISTORICAL_VERSIONS:
            source = self._source(start, "runtime_indexes", f"t-rt-v{start}")
            pf = h.preflight(self.ws, source)
            self.assertEqual(pf["structure_mode"], "runtime_indexes")
            self.assertTrue(pf["strict_fingerprint"])
            backup = h.create_historical_backup(
                self.ws, source, f"b-rt-v{start}", pf
            )
            self.assertEqual(backup["structure_mode"], "runtime_indexes")
            target = h.upgrade_isolated(
                self.ws, backup["backup_path"], f"u-rt-v{start}", expected_info=pf,
                expected_base_sha256=backup["backup_sha256"],
            )
            self.assertEqual(target["applied_steps"], list(range(start + 1, 26)))
            self.assertEqual(target["d32_audit"]["classification"], "runtime_a94_complete")
            self.assertTrue(target["d32_audit"]["ok"])
            self.assertTrue(target["d32_audit"]["business_ok"])
            self.assertFalse(any(
                k[0] == "index" and k[1].startswith("history_search_")
                for k in h.expected_snapshot(start, False)["objects"]
            ))
            init = h.initialize_runtime_indexes(
                self.ws, target["target_path"], f"i-rt-v{start}", expected_info=pf
            )
            self.assertTrue(init["idempotent"])
            self.assertEqual(init["initialized_sha256"], init["reinitialized_sha256"])
            self.assertEqual(init["d32_audit"]["classification"], "runtime_a94_complete")
            self.assertEqual(cd.sha256_file(backup["backup_path"]), backup["backup_sha256"])
            self.assertEqual(cd.sha256_file(source), pf["source_sha256"])

    def test_wrong_same_name_partial_extra_objects_rejected_before_backup(self) -> None:
        source = self._source(24, "pure", "t-struct-base")
        base_sha = cd.sha256_file(source)
        defs = {x["name"]: x["create_sql"] for x in d32._manifest()["runtime_indexes"]}
        role_sql = defs["history_search_role"]
        chat_sql = defs["history_search_chat"]
        cases = {
            "t-wpred": (
                "CREATE INDEX history_search_role ON experience_sources"
                "(owner_id,character_id,history_seq) WHERE message_id IS NULL", chat_sql,
            ),
            "t-wcols": (
                "CREATE INDEX history_search_role ON experience_sources"
                "(owner_id,character_id,message_id,history_seq) WHERE message_id IS NOT NULL",
                chat_sql,
            ),
            "t-wuniq": (
                "CREATE UNIQUE INDEX history_search_role ON experience_sources"
                "(owner_id,character_id,history_seq) WHERE message_id IS NOT NULL", chat_sql,
            ),
            "t-wtable": (
                "CREATE INDEX history_search_role ON conversations"
                "(owner_id,character_id,id) WHERE id IS NOT NULL", chat_sql,
            ),
            "t-partial": (role_sql,),
            "t-extraidx": (
                role_sql, chat_sql,
                "CREATE INDEX extra_unknown_idx ON operations(id)",
            ),
            "t-extratrg": (
                role_sql, chat_sql,
                "CREATE TRIGGER extra_unknown_trg AFTER INSERT ON operations BEGIN SELECT 1; END",
            ),
            "t-extratbl": (
                role_sql, chat_sql, "CREATE TABLE extra_unknown_table(id TEXT PRIMARY KEY)",
            ),
            "t-extracol": (
                role_sql, chat_sql, "ALTER TABLE operations ADD COLUMN extra_unknown_col TEXT",
            ),
        }
        for name, statements in cases.items():
            target = d32._mutate_database(
                self.ws, source, name, [(s, ()) for s in statements]
            )
            with self.assertRaises((h.StructureMismatchError, h.PreflightError)):
                h.preflight(self.ws, target)
            self.assertEqual(cd.sha256_file(source), base_sha)
        legal = d32._mutate_database(
            self.ws, source, "t-legal-rt", [(role_sql, ()), (chat_sql, ())]
        )
        pf = h.preflight(self.ws, legal)
        self.assertEqual(pf["structure_mode"], "runtime_indexes")
        self.assertTrue(pf["strict_fingerprint"])
        self.assertFalse(any(
            p.name.startswith(("b-", "r-", "u-"))
            for p in self.ws.db_root.iterdir()
        ))

    def test_unsupported_future_forged_version_and_health_watermark_rejections(self) -> None:
        src20 = self._source(20, "pure", "t-neg20")
        src24 = self._source(24, "pure", "t-neg24")
        src25 = self._source(25, "pure", "t-neg25")
        hashes = {p.name: cd.sha256_file(p) for p in (src20, src24, src25)}
        for source, name, forged, err in (
            (src25, "t-future", 26, h.UnsupportedVersionError),
            (src20, "t-old", 19, h.UnsupportedVersionError),
            (src24, "t-forged25", 25, h.StructureMismatchError),
            (src20, "t-forged21", 21, h.StructureMismatchError),
        ):
            target = d32._mutate_database(self.ws, source, name, [], user_version=forged)
            with self.assertRaises(err):
                h.preflight(self.ws, target)
        fk_bad = d32._mutate_database(
            self.ws, src24, "t-fk",
            [(
                "INSERT INTO conversation_history(seq,operation,entry_key,kind,source,"
                "native_session,native_id,native_seq,content,state) VALUES"
                "(999,'missing-op','k','user','core','s','id',9,'x',NULL)", (),
            )],
            foreign_keys=False,
        )
        with self.assertRaises(h.PreflightError):
            h.preflight(self.ws, fk_bad)
        corrupt = d32._copy_database(self.ws, src24, "t-corrupt-src")
        blob = bytearray(corrupt.read_bytes())
        blob[4096] ^= 0xFF
        corrupt.write_bytes(bytes(blob))
        with self.assertRaises(h.PreflightError):
            h.preflight(self.ws, corrupt)
        for name, statements in {
            "t-tamper-water": [("UPDATE perception_grants SET version=2", ())],
            "t-delete-tomb": [
                ("DELETE FROM memory_suppressed_sources", ()),
                ("DELETE FROM memory_tombstones", ()),
            ],
            "t-delete-revoke": [("DELETE FROM perception_grants", ())],
            "t-grant-status": [("UPDATE perception_grants SET status='granted'", ())],
        }.items():
            target = d32._mutate_database(
                self.ws, src24, name, statements,
                foreign_keys=(name not in ("t-delete-tomb",)),
            )
            with self.assertRaises(h.PreflightError):
                h.preflight(self.ws, target)
        with self.assertRaises(h.DiskSpaceError):
            h.preflight(self.ws, src24, free_bytes_fn=lambda _root: 1)
        for path in (src20, src24, src25):
            self.assertEqual(cd.sha256_file(path), hashes[path.name])
        self.assertFalse(any(
            p.name.startswith(("b-", "r-", "u-"))
            for p in self.ws.db_root.iterdir()
        ))

    def test_corrupted_backup_hash_watermark_regression_sidecar_and_restore_refusals(self) -> None:
        source, pf, backup = self._backup(22, "pure", "cb")
        valid_meta = copy.deepcopy(backup["metadata"])
        valid_path = backup["backup_path"]
        source_sha = cd.sha256_file(source)
        backup_sha = cd.sha256_file(valid_path)
        def make_variant(name, *, db_mutate=None, meta_mutate=None, flip=False, sidecar=False):
            target = self.ws.db_root / f"{name}.sqlite3"
            self.assertFalse(os.path.lexists(target))
            h._copy_own_bytes(self.ws, valid_path, target, "variant copy")
            meta = copy.deepcopy(valid_meta)
            meta["database_file"] = f"{name}.sqlite3"
            if db_mutate is not None:
                conn = sqlite3.connect(str(target), isolation_level=None)
                try:
                    conn.execute("PRAGMA foreign_keys=ON")
                    db_mutate(conn)
                finally:
                    conn.close()
                conn = cd.connect_readonly(target)
                try:
                    meta["size_bytes"] = os.lstat(target).st_size
                    meta["sha256"] = cd.sha256_file(target)
                    meta["legacy_snapshot_sha256"] = md.legacy_snapshot_sha256(
                        conn, 22, h._catalog()
                    )
                    meta["watermarks"] = h.watermark_facts(conn)
                finally:
                    conn.close()
            if flip:
                data = bytearray(target.read_bytes())
                data[4096] ^= 0x55
                target.write_bytes(bytes(data))
            if meta_mutate is not None:
                meta_mutate(meta)
            h._write_exclusive_file(
                self.ws, self.ws.work_root / f"{name}.json",
                (json.dumps(meta, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"),
                "variant metadata",
            )
            if sidecar:
                os.symlink("missing.sqlite3-wal", Path(str(target) + "-wal"))
            return name
        variants = [
            make_variant("t-cb-byte", flip=True),
            make_variant("t-cb-hash", meta_mutate=lambda m: m.__setitem__("sha256", "0" * 64)),
            make_variant("t-cb-water", meta_mutate=lambda m: m["watermarks"].__setitem__("revoked_grant_version", 2)),
            make_variant("t-cb-dbwater", db_mutate=lambda c: c.execute("UPDATE perception_grants SET version=2")),
            make_variant("t-cb-side", sidecar=True),
            make_variant("t-cb-srcver", meta_mutate=lambda m: m.__setitem__("source_version", 23)),
            make_variant("t-cb-ws", meta_mutate=lambda m: m.__setitem__("workspace_id", "0" * 32)),
        ]
        for name in variants:
            with self.assertRaises(h.HistoricalMigrationError):
                h.verify_historical_backup(self.ws, name)
        with self.assertRaises(h.BackupVerificationError):
            h.restore_historical_backup(self.ws, "t-cb-dbwater", "t-r-bad")
        self.assertFalse(os.path.lexists(self.ws.db_root / "t-r-bad.sqlite3"))
        sentinel = d32._write_synthetic_bytes(self.ws, "t-r-exist.sqlite3", b"existing")
        sentinel_sha = cd.sha256_file(sentinel)
        with self.assertRaises(h.SafetyBoundaryError):
            h.restore_historical_backup(self.ws, "b-v22-p-cb", "t-r-exist")
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(valid_path), backup_sha)
        self.assertFalse(any(
            p.name.startswith(("s-", "f-"))
            for p in list(self.ws.db_root.iterdir()) + list(self.ws.work_root.iterdir())
        ))

    def test_path_ownership_links_sidecars_existing_results_and_sentinel_protection(self) -> None:
        source, pf, backup = self._backup(22, "pure", "path")
        source_sha = cd.sha256_file(source)
        backup_sha = cd.sha256_file(backup["backup_path"])
        sentinel_ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, sentinel_ws)
        sentinel_file = d32._create_json_sentinel(sentinel_ws, "keep.json", {"keep": True})
        sentinel_sha = cd.sha256_file(sentinel_file)
        # 跨工作区复制备份文件应因工作区 id/nonce 绑定不符拒绝
        cross_db = h._write_exclusive_file(
            sentinel_ws,
            sentinel_ws.db_root / "b-v22-p-path.sqlite3",
            backup["backup_path"].read_bytes(),
            "cross workspace db",
        )
        h._write_exclusive_file(
            sentinel_ws,
            sentinel_ws.work_root / "b-v22-p-path.json",
            backup["metadata_path"].read_bytes(),
            "cross workspace metadata",
        )
        with self.assertRaises(h.BackupVerificationError):
            h.verify_historical_backup(sentinel_ws, "b-v22-p-path")
        self.assertEqual(cd.sha256_file(cross_db), backup_sha)
        outside = d32._write_synthetic_bytes(sentinel_ws, "outside.sqlite3", b"outside")
        outside_sha = cd.sha256_file(outside)
        with self.assertRaises(h.SafetyBoundaryError):
            h.preflight(self.ws, outside)
        link = self.ws.db_root / "t-link.sqlite3"
        os.symlink(source, link)
        with self.assertRaises(h.SafetyBoundaryError):
            h.preflight(self.ws, link)
        link.unlink()
        hard = self.ws.db_root / "t-hard.sqlite3"
        os.link(source, hard)
        try:
            with self.assertRaises(h.SafetyBoundaryError):
                h.preflight(self.ws, hard)
        finally:
            hard.unlink()
        side_src = self.ws.db_root / "t-side.sqlite3"
        h._copy_own_bytes(self.ws, source, side_src, "side source")
        side = Path(str(side_src) + "-wal")
        os.symlink("missing-wal.sqlite3", side)
        with mock.patch.object(
            h.cd, "sha256_file", side_effect=AssertionError("hash before sidecar check")
        ), mock.patch.object(
            h.d32,
            "open_controlled_connection",
            side_effect=AssertionError("open before sidecar check"),
        ):
            with self.assertRaises(h.SafetyBoundaryError):
                h.preflight(self.ws, side_src)
        side.unlink()
        h._remove_own_file(self.ws, side_src, "side source cleanup")
        existing_b = d32._write_synthetic_bytes(self.ws, "b-existing.sqlite3", b"db")
        existing_b_sha = cd.sha256_file(existing_b)
        with self.assertRaises(h.SafetyBoundaryError):
            h.create_historical_backup(self.ws, source, "b-existing", pf)
        self.assertEqual(cd.sha256_file(existing_b), existing_b_sha)
        existing_meta = self.ws.work_root / "b-existingm.json"
        h._write_exclusive_file(self.ws, existing_meta, b'{"keep":1}\n', "existing meta")
        existing_meta_sha = cd.sha256_file(existing_meta)
        with self.assertRaises(h.SafetyBoundaryError):
            h.create_historical_backup(self.ws, source, "b-existingm", pf)
        self.assertEqual(cd.sha256_file(existing_meta), existing_meta_sha)
        existing_r = d32._write_synthetic_bytes(self.ws, "r-existing.sqlite3", b"r")
        existing_r_sha = cd.sha256_file(existing_r)
        with self.assertRaises(h.SafetyBoundaryError):
            h.restore_historical_backup(self.ws, "b-v22-p-path", "r-existing")
        self.assertEqual(cd.sha256_file(existing_r), existing_r_sha)
        existing_t = d32._write_synthetic_bytes(self.ws, "u-existing.sqlite3", b"u")
        existing_t_sha = cd.sha256_file(existing_t)
        with self.assertRaises(h.SafetyBoundaryError):
            h.upgrade_isolated(
                self.ws, backup["backup_path"], "u-existing", expected_info=pf,
                expected_base_sha256=backup["backup_sha256"],
            )
        self.assertEqual(cd.sha256_file(existing_t), existing_t_sha)
        backup_side = self.ws.db_root / "b-bside.sqlite3-wal"
        os.symlink("missing-backup.sqlite3-wal", backup_side)
        with self.assertRaises(h.SafetyBoundaryError):
            h.create_historical_backup(self.ws, source, "b-bside", pf)
        backup_side.unlink()
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)
        self.assertTrue(os.path.isdir(sentinel_ws.root))
        self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
        self.assertEqual(cd.sha256_file(outside), outside_sha)
        self.assertFalse(any(
            p.name.startswith(("s-", "f-"))
            for p in list(self.ws.db_root.iterdir()) + list(self.ws.work_root.iterdir())
        ))

    def test_v24_adaptive_pacing_and_v25_plan_receipt_relations(self) -> None:
        src23, pf23 = self._prep(23, "pure", "t-ad23")
        up23 = h.upgrade_isolated(self.ws, src23, "u-ad23", expected_info=pf23)
        self.assertEqual(up23["watermarks"]["adaptive_pacing"], 0)
        src24, pf24 = self._prep(24, "pure", "t-ad24")
        inspected24 = h._inspect_database(
            self.ws, src24, legacy_version=24, start_version_for_fixture=24
        )
        self.assertEqual(inspected24["fixture_facts"]["adaptive_pacing"], 1)
        up24 = h.upgrade_isolated(self.ws, src24, "u-ad24", expected_info=pf24)
        self.assertEqual(up24["watermarks"]["adaptive_pacing"], 1)
        src25, pf25 = self._prep(25, "pure", "t-ad25")
        backup25 = h.create_historical_backup(self.ws, src25, "b-ad25", pf25)
        up25 = h.upgrade_isolated(
            self.ws, backup25["backup_path"], "u-ad25", expected_info=pf25,
            expected_base_sha256=backup25["backup_sha256"],
        )
        self.assertEqual(up25["applied_steps"], [])
        self.assertEqual(up25["watermarks"]["adaptive_pacing"], 1)
        self.assertEqual(up25["watermarks"]["local_control_receipt"], "evt-auto-hist")
        self.assertTrue(up25["d32_audit"]["business_checked"])
        self.assertIs(up25["d32_audit"]["business_ok"], True)
        conn = d32.open_controlled_connection(self.ws, up25["target_path"])
        try:
            item = conn.execute(
                "SELECT event_id,admitted_at,delivery,outcome,displayed_at,settled_at "
                "FROM local_auto_followup_items WHERE plan_key='plan-hist' AND position=1"
            ).fetchone()
            self.assertEqual(
                tuple(item),
                ("evt-auto-hist", 1730000001400, "suppressed", "user_interaction",
                 1730000001450, 1730000001460),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT count(*) FROM proactive_events WHERE event_id='evt-auto-hist'"
                ).fetchone()[0],
                0,
            )
        finally:
            conn.close()
        # v25 终态回执篡改（重算哈希后）仍应被 fixture 语义拒绝
        bad = self.ws.db_root / "t-ad25-bad.sqlite3"
        h._copy_own_bytes(self.ws, backup25["backup_path"], bad, "bad receipt copy")
        conn = sqlite3.connect(str(bad), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "UPDATE local_auto_followup_items SET outcome='suppressed', settled_at=0 "
                "WHERE plan_key='plan-hist'"
            )
        finally:
            conn.close()
        conn = cd.connect_readonly(bad)
        try:
            meta = copy.deepcopy(backup25["metadata"])
            meta["database_file"] = "t-ad25-bad.sqlite3"
            meta["size_bytes"] = os.lstat(bad).st_size
            meta["sha256"] = cd.sha256_file(bad)
            meta["legacy_snapshot_sha256"] = md.legacy_snapshot_sha256(
                conn, 25, h._catalog()
            )
            meta["watermarks"] = h.watermark_facts(conn)
        finally:
            conn.close()
        h._write_exclusive_file(
            self.ws, self.ws.work_root / "t-ad25-bad.json",
            (json.dumps(meta, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"),
            "bad receipt metadata",
        )
        with self.assertRaises(h.BackupVerificationError):
            h.verify_historical_backup(self.ws, "t-ad25-bad")

    def test_failure_cleanup_and_unrelated_workspace_preservation(self) -> None:
        sentinel_ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, sentinel_ws)
        sentinel = d32._create_json_sentinel(sentinel_ws, "keep.json", {"keep": True})
        sentinel_sha = cd.sha256_file(sentinel)
        source, pf, backup = self._backup(22, "pure", "clean")
        source_sha = cd.sha256_file(source)
        backup_sha = cd.sha256_file(backup["backup_path"])
        with self.assertRaises(h.SafetyBoundaryError):
            h.create_historical_backup(self.ws, source, "../t-bad", pf)
        with self.assertRaises(h.SafetyBoundaryError):
            h.restore_historical_backup(self.ws, "b-v22-p-clean", "../t-bad")
        with self.assertRaises(h.SafetyBoundaryError):
            h._db_file(self.ws, "../t-bad", "bad")
        existing = d32._write_synthetic_bytes(self.ws, "u-clean-exist.sqlite3", b"keep")
        existing_sha = cd.sha256_file(existing)
        with self.assertRaises(h.SafetyBoundaryError):
            h.upgrade_isolated(
                self.ws, backup["backup_path"], "u-clean-exist", expected_info=pf,
                expected_base_sha256=backup["backup_sha256"],
            )
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)
        self.assertFalse(any(
            p.name.startswith(("s-", "f-"))
            for p in list(self.ws.db_root.iterdir()) + list(self.ws.work_root.iterdir())
        ))
        self.assertFalse(any(
            d32._present_sidecars(path)
            for path in (source, backup["backup_path"], existing)
        ))
        self.ws.cleanup()
        self.assertFalse(os.path.exists(self.ws.root))
        self.assertTrue(os.path.isdir(sentinel_ws.root))
        self.assertEqual(cd.sha256_file(sentinel), sentinel_sha)
        sentinel_ws.cleanup()
        self.assertFalse(os.path.exists(sentinel_ws.root))

    def test_legacy_d02_d13_d32_invariants_and_no_app_import_or_modification(self) -> None:
        manifest = d32.load_reference_manifest()
        catalog = h._catalog()
        self.assertEqual(catalog.target_version, 25)
        self.assertEqual(catalog.supported_upgrade_from, (23, 24))
        self.assertEqual(catalog.supported_source_versions, (23, 24, 25))
        self.assertEqual(catalog.idempotent_version, 25)
        self.assertEqual(
            catalog.manifest_digest, manifest["migration_manifest"]["sha256"]
        )
        for number in range(21, 26):
            self.assertEqual(
                catalog.step(number).sha256,
                manifest["source_files"][f"aetheria_m0/migrations/{number:03d}.sql"],
            )
        report = d32.verify_reference()
        self.assertTrue(report["ok"])
        self.assertTrue(report["manifest_sha256_verified"])
        self.assertTrue(report["store_static_verified"])
        self.assertFalse(any(m == "aetheria_m0" or m.startswith("aetheria_m0.") for m in sys.modules))
        self.assertEqual(h.SCENARIO_NAMES, tuple(h.SCENARIO_CHECKS))
        self.assertEqual(set(h.SCENARIO_NAMES), set(h.EXPECTED_SCENARIO_SUMMARIES))
        for name in h.SCENARIO_NAMES:
            self.assertEqual(
                set(h.SCENARIO_SUMMARY_KEYS[name]),
                set(h.EXPECTED_SCENARIO_SUMMARIES[name]),
            )
            self.assertTrue(h.SCENARIO_CHECKS[name])
        self.assertIn("no_sql_downgrade_no_source_overwrite_no_auto_repair_no_network_or_production_sla", h.FIXED_LIMITS)
        failure = h._failure_report()
        h.validate_historical_migration_report(failure)
        self.assertEqual(failure["status"], "failed")
        self.assertFalse(failure["cleanup"]["workspace_removed"])


    def test_strict_startup_backup_metadata_schema_fingerprint_and_preflight_evidence(self) -> None:
        source, pf, backup = self._backup(24, "pure", "meta")
        valid_meta = copy.deepcopy(backup["metadata"])
        valid_db_bytes = backup["backup_path"].read_bytes()
        source_sha = cd.sha256_file(source)

        def make_meta_pair(name, *, db_bytes=None, meta=None, raw_mutate=None, meta_text=None):
            db_path = h._write_exclusive_file(
                self.ws,
                self.ws.db_root / f"{name}.sqlite3",
                valid_db_bytes if db_bytes is None else db_bytes,
                "strict meta variant db",
            )
            meta_target = self.ws.work_root / f"{name}.json"
            if meta_text is None:
                obj = copy.deepcopy(valid_meta if meta is None else meta)
                obj["database_file"] = f"{name}.sqlite3"
                text = json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
            else:
                text = meta_text.replace("__DBFILE__", f"{name}.sqlite3")
            if raw_mutate is not None:
                text = raw_mutate(text)
            h._write_exclusive_file(
                self.ws, meta_target, text.encode("utf-8"), "strict meta variant metadata"
            )
            return db_path, meta_target

        def assert_rejected(name):
            with self.assertRaises(h.BackupVerificationError):
                h.verify_historical_backup(self.ws, name)
            restore_target = self.ws.db_root / f"r-{name}.sqlite3"
            with self.assertRaises(h.BackupVerificationError):
                h.restore_historical_backup(self.ws, name, f"r-{name}")
            self.assertFalse(os.path.lexists(restore_target))
            self.assertFalse(any(
                p.name.startswith(("s-", "f-"))
                for p in list(self.ws.db_root.iterdir()) + list(self.ws.work_root.iterdir())
            ))

        # 仅改 schema_fingerprint（有效 64hex）
        only_fp = copy.deepcopy(valid_meta)
        only_fp["schema_fingerprint"] = "a" * 64
        make_meta_pair("t-meta-fp", meta=only_fp)
        assert_rejected("t-meta-fp")
        # 仅改实际备份快照结构但不改 metadata 指纹（更新文件哈希/size）
        mutated_db = self.ws.db_root / "t-meta-dbschema.sqlite3"
        h._copy_own_bytes(self.ws, backup["backup_path"], mutated_db, "schema mutant copy")
        conn = sqlite3.connect(str(mutated_db), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("CREATE TABLE extra_schema_mutation(id TEXT PRIMARY KEY)")
        finally:
            conn.close()
        mutated_meta = copy.deepcopy(valid_meta)
        mutated_meta["size_bytes"] = os.lstat(mutated_db).st_size
        mutated_meta["sha256"] = cd.sha256_file(mutated_db)
        make_meta_pair("t-meta-snapshot", db_bytes=mutated_db.read_bytes(), meta=mutated_meta)
        assert_rejected("t-meta-snapshot")
        # 预检证据中的 schema_fingerprint 不符：verify 与创建备份均拒绝且不发布
        wrong_pf = copy.deepcopy(pf)
        wrong_pf["schema_fingerprint"] = "b" * 64
        with self.assertRaises(h.BackupVerificationError):
            h.verify_historical_backup(
                self.ws, "b-v24-p-meta", expected_source_info=wrong_pf
            )
        with self.assertRaises(h.BackupVerificationError):
            h.create_historical_backup(self.ws, source, "b-forged-pf", wrong_pf)
        self.assertFalse(os.path.lexists(self.ws.db_root / "b-forged-pf.sqlite3"))
        self.assertFalse(os.path.lexists(self.ws.work_root / "b-forged-pf.json"))
        self.assertFalse(any(
            p.name.startswith("s-")
            for p in list(self.ws.db_root.iterdir()) + list(self.ws.work_root.iterdir())
        ))
        # 严格 JSON / 类型 / 嵌套水位 / created_at 反例
        invalid_meta_mutators = {
            "t-meta-fmt-true": lambda m: m.__setitem__("format_version", True),
            "t-meta-fmt-float": lambda m: m.__setitem__("format_version", 1.0),
            "t-meta-synth-int": lambda m: m.__setitem__("synthetic_only", 1),
            "t-meta-ver-true": lambda m: m.__setitem__("source_version", True),
            "t-meta-size-true": lambda m: m.__setitem__("size_bytes", True),
            "t-meta-created-int": lambda m: m.__setitem__("created_at", 1730000000),
            "t-meta-created-bad": lambda m: m.__setitem__(
                "created_at", "2025-13-40T99:99:99Z"
            ),
            "t-meta-created-offset": lambda m: m.__setitem__(
                "created_at", "2025-01-01T00:00:00+08:00"
            ),
            "t-meta-wm-bool": lambda m: m["watermarks"].__setitem__("tombstone_seq", True),
            "t-meta-wm-float": lambda m: m["watermarks"].__setitem__(
                "revoked_grant_version", 3.0
            ),
            "t-meta-wm-adaptive-bool": lambda m: m["watermarks"].__setitem__(
                "adaptive_pacing", True
            ),
            "t-meta-wm-extra": lambda m: m["watermarks"].__setitem__("extra", 1),
            "t-meta-wm-missing": lambda m: m["watermarks"].pop("tombstone_rows"),
            "t-meta-wm-receipt-int": lambda m: m["watermarks"].__setitem__(
                "local_control_receipt", 1
            ),
            "t-meta-wm-extra-key": lambda m: m.__setitem__("extra_key", 1),
        }
        for name, mutate in invalid_meta_mutators.items():
            obj = copy.deepcopy(valid_meta)
            mutate(obj)
            make_meta_pair(name, meta=obj)
            assert_rejected(name)
        # 重复键 / NaN / Infinity 原始文本
        make_meta_pair(
            "t-meta-dup",
            meta_text=json.dumps(
                {**valid_meta, "database_file": "__DBFILE__"},
                ensure_ascii=False,
                sort_keys=True,
            ),
            raw_mutate=lambda text: text.replace(
                '"format":', '"format_version": 1, "format":', 1
            ),
        )
        assert_rejected("t-meta-dup")
        base_text = json.dumps(
            {**valid_meta, "database_file": "__DBFILE__"},
            ensure_ascii=False,
            sort_keys=True,
        )
        make_meta_pair(
            "t-meta-nan",
            meta_text=base_text,
            raw_mutate=lambda text: text.replace('"format_version": 1', '"format_version": NaN', 1),
        )
        assert_rejected("t-meta-nan")
        make_meta_pair(
            "t-meta-inf",
            meta_text=base_text,
            raw_mutate=lambda text: text.replace('"size_bytes": ' + str(valid_meta["size_bytes"]), '"size_bytes": Infinity', 1),
        )
        assert_rejected("t-meta-inf")
        # 有效备份仍能通过严格校验且源/备份未变
        h.verify_historical_backup(self.ws, "b-v24-p-meta", expected_source_info=pf)
        self.assertEqual(cd.sha256_file(source), source_sha)

    def test_independent_source_restore_unavailable_hash_evidence_and_sql_fault_semantics(self) -> None:
        source, pf, backup = self._backup(21, "pure", "ind")
        source_sha = cd.sha256_file(source)
        backup_sha = backup["backup_sha256"]
        iso = h._copy_owned_file(
            self.ws, source, self.ws.db_root / "t-ind-iso.sqlite3", "isolated normal source"
        )
        self.assertEqual(iso["sha256"], source_sha)
        normal = h.upgrade_isolated(
            self.ws, iso["path"], "u-ind-normal", expected_info=pf,
            expected_base_sha256=source_sha,
        )
        hidden = h._hide_source_for_restore(self.ws, source, "t-ind-hidden")
        try:
            self.assertFalse(os.path.lexists(source))
            restored = h.restore_historical_backup(self.ws, "b-v21-p-ind", "r-ind")
            self.assertEqual(restored["restore_version"], 21)
            self.assertEqual(cd.sha256_file(restored["restore_path"]), restored["restore_sha256"])
            self.assertFalse(os.path.lexists(source))
            restored_upgrade = h.upgrade_isolated(
                self.ws, restored["restore_path"], "u-ind-restored", expected_info=pf,
                expected_base_sha256=restored["restore_sha256"],
            )
            self.assertFalse(os.path.lexists(source))
            h._equivalence_check(
                self.ws, normal["target_path"], restored_upgrade["target_path"],
                start_version=21, structure_mode="pure",
            )
        finally:
            recovered = h._restore_hidden_source(self.ws, hidden)
        self.assertTrue(recovered["recovered"])
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)
        # 源隔离副本/备份变更必须按各自证据拒绝，不能 pass
        tampered = h._copy_owned_file(
            self.ws, source, self.ws.db_root / "t-ind-tamper.sqlite3", "tamper base"
        )
        blob = bytearray(tampered["path"].read_bytes())
        blob[-1] ^= 0xFF
        tampered["path"].write_bytes(bytes(blob))
        tampered_sha = cd.sha256_file(tampered["path"])
        with self.assertRaises(h.BackupVerificationError):
            h.upgrade_isolated(
                self.ws, tampered["path"], "u-ind-tamper-target",
                expected_info=pf, expected_base_sha256=source_sha,
            )
        self.assertEqual(cd.sha256_file(tampered["path"]), tampered_sha)
        self.assertFalse(os.path.lexists(self.ws.db_root / "u-ind-tamper-target.sqlite3"))
        with self.assertRaises(h.BackupVerificationError):
            h.upgrade_isolated(
                self.ws, iso["path"], "u-ind-wrong-sha",
                expected_info=pf, expected_base_sha256="0" * 64,
            )
        self.assertFalse(os.path.lexists(self.ws.db_root / "u-ind-wrong-sha.sqlite3"))
        # 各自绑定独立哈希：备份/恢复字节不要求等于源字节
        backup_up = h.upgrade_isolated(
            self.ws, backup["backup_path"], "u-ind-backup",
            expected_info=pf, expected_base_sha256=backup_sha,
        )
        restored2 = h.restore_historical_backup(self.ws, "b-v21-p-ind", "r-ind2")
        restored_up = h.upgrade_isolated(
            self.ws, restored2["restore_path"], "u-ind-restored2",
            expected_info=pf, expected_base_sha256=restored2["restore_sha256"],
        )
        h._equivalence_check(
            self.ws, backup_up["target_path"], restored_up["target_path"],
            start_version=21, structure_mode="pure",
        )
        with self.assertRaises(h.BackupVerificationError):
            h._fault_step_case(
                self.ws, backup["backup_path"], expected_info=pf,
                step_number=22, work_name="f-ind-badsha", fault_kind="sql_failure",
                expected_base_sha256="0" * 64,
            )
        # SQL 故障只接受该步目标缺表 SQLite 失败；其他异常不得算演练通过
        source20, pf20, backup20 = self._backup(20, "pure", "faultsem")
        base_sha20 = backup20["backup_sha256"]
        ok = h._fault_step_case(
            self.ws, backup20["backup_path"], expected_info=pf20,
            step_number=22, work_name="f-sem-ok", fault_kind="sql_failure",
            expected_base_sha256=base_sha20,
        )
        self.assertTrue(ok["rolled_back"] and ok["retried_to_v25"])
        original_step = md._apply_single_step

        def make_bad_applier(kind):
            def fake(conn, step, **kwargs):
                if step.number == 22 and kwargs.get("sql_override") is not None:
                    if kind == "runtime":
                        raise RuntimeError("not sql failure")
                    if kind == "no_cause":
                        raise md.MigrationExecutionError("unexpected")
                    if kind == "wrong_cause":
                        try:
                            raise sqlite3.OperationalError("no such table: wrong_table")
                        except sqlite3.OperationalError as exc:
                            raise md.MigrationExecutionError("wrong cause") from exc
                    if kind == "no_raise":
                        return None
                return original_step(conn, step, **kwargs)
            return fake
        for kind in ("runtime", "no_cause", "wrong_cause", "no_raise"):
            work_name = f"f-sem-{kind.replace('_', '-')}"
            with mock.patch.object(h.md, "_apply_single_step", side_effect=make_bad_applier(kind)):
                with self.assertRaises(h.MigrationExecutionError):
                    h._fault_step_case(
                        self.ws, backup20["backup_path"], expected_info=pf20,
                        step_number=22, work_name=work_name,
                        fault_kind="sql_failure", expected_base_sha256=base_sha20,
                    )
            self.assertFalse(os.path.lexists(self.ws.db_root / f"{work_name}.sqlite3"))
        self.assertEqual(cd.sha256_file(backup20["backup_path"]), base_sha20)
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)
        self.assertEqual(cd.sha256_file(source), source_sha)


    def test_no_overwrite_publication_races_partial_two_file_and_short_writes(self) -> None:
        source, pf, backup = self._backup(22, "pure", "pub")
        source_sha = cd.sha256_file(source)
        backup_sha = backup["backup_sha256"]
        orig_publish = h.cd.publish_hardlink_no_overwrite
        orig_write = h.os.write

        def no_staging_files():
            return not any(
                p.name.startswith(("s-", "f-"))
                for p in list(self.ws.db_root.iterdir()) + list(self.ws.work_root.iterdir())
            )

        # 1) 备份 DB 发布时迟到同名文件 + 无关 sidecar：不覆盖、保留迟到物、清理暂存
        late_db = self.ws.db_root / "b-pub-latedb.sqlite3"
        late_db_side = Path(str(late_db) + "-wal")
        late_meta = self.ws.work_root / "b-pub-latedb.json"
        def hook_late_db(staging, target, **kwargs):
            if Path(target).name == late_db.name:
                h._write_exclusive_file(self.ws, late_db, b"late-db", "late db")
                os.symlink("missing-late-db-wal.sqlite3", late_db_side)
            return orig_publish(staging, target, **kwargs)
        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=hook_late_db):
            with self.assertRaises(h.SafetyBoundaryError):
                h.create_historical_backup(self.ws, source, "b-pub-latedb", pf)
        self.assertEqual(late_db.read_bytes(), b"late-db")
        self.assertTrue(os.path.islink(late_db_side))
        self.assertFalse(os.path.lexists(late_meta))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(source), source_sha)

        # 2) 两文件发布部分失败：DB 已链接后 metadata 出现迟到文件/sidecar，
        #    仅按身份清理本轮 DB，保留迟到 metadata 与 sidecar，不覆盖。
        partial_db = self.ws.db_root / "b-pub-partial.sqlite3"
        partial_meta = self.ws.work_root / "b-pub-partial.json"
        partial_side = Path(str(partial_meta) + "-wal")
        calls: list[str] = []
        def hook_partial(staging, target, **kwargs):
            calls.append(Path(target).name)
            if Path(target).name == partial_meta.name:
                h._write_exclusive_file(self.ws, partial_meta, b"late-meta", "late meta")
                os.symlink("missing-late-meta-wal.sqlite3", partial_side)
            return orig_publish(staging, target, **kwargs)
        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=hook_partial):
            with self.assertRaises(h.SafetyBoundaryError):
                h.create_historical_backup(self.ws, source, "b-pub-partial", pf)
        self.assertEqual(calls, [partial_db.name, partial_meta.name])
        self.assertFalse(os.path.lexists(partial_db))
        self.assertEqual(partial_meta.read_bytes(), b"late-meta")
        self.assertTrue(os.path.islink(partial_side))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(source), source_sha)

        # 3) 发布后目标被替换（身份不一致）：不得删除替换后的迟到结果
        ident_db = self.ws.db_root / "b-pub-ident.sqlite3"
        ident_meta = self.ws.work_root / "b-pub-ident.json"
        def hook_ident(staging, target, **kwargs):
            result = orig_publish(staging, target, **kwargs)
            if Path(target).name == ident_db.name:
                os.unlink(ident_db)
                h._write_exclusive_file(self.ws, ident_db, b"replacement", "replacement db")
            return result
        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=hook_ident):
            with self.assertRaises(h.SafetyBoundaryError):
                h.create_historical_backup(self.ws, source, "b-pub-ident", pf)
        self.assertEqual(ident_db.read_bytes(), b"replacement")
        self.assertFalse(os.path.lexists(ident_meta))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(source), source_sha)

        # 4) metadata 发布抛出意外异常：清理已发布 DB 身份匹配项并保持无残留
        err_db = self.ws.db_root / "b-pub-err.sqlite3"
        err_meta = self.ws.work_root / "b-pub-err.json"
        def hook_err(staging, target, **kwargs):
            if Path(target).name == err_meta.name:
                raise RuntimeError("unexpected publish failure")
            return orig_publish(staging, target, **kwargs)
        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=hook_err):
            with self.assertRaises(h.BackupVerificationError):
                h.create_historical_backup(self.ws, source, "b-pub-err", pf)
        self.assertFalse(os.path.lexists(err_db))
        self.assertFalse(os.path.lexists(err_meta))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(source), source_sha)

        # 5) 恢复/升级目标发布迟到文件 + 无关 sidecar：拒绝覆盖且无暂存残留
        restore_target = self.ws.db_root / "r-pub-late.sqlite3"
        restore_side = Path(str(restore_target) + "-wal")
        def hook_restore(staging, target, **kwargs):
            if Path(target).name == restore_target.name:
                h._write_exclusive_file(self.ws, restore_target, b"late-restore", "late restore")
                os.symlink("missing-late-restore-wal.sqlite3", restore_side)
            return orig_publish(staging, target, **kwargs)
        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=hook_restore):
            with self.assertRaises(h.SafetyBoundaryError):
                h.restore_historical_backup(self.ws, "b-v22-p-pub", "r-pub-late")
        self.assertEqual(restore_target.read_bytes(), b"late-restore")
        self.assertTrue(os.path.islink(restore_side))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)

        upgrade_target = self.ws.db_root / "u-pub-late.sqlite3"
        upgrade_side = Path(str(upgrade_target) + "-wal")
        def hook_upgrade(staging, target, **kwargs):
            if Path(target).name == upgrade_target.name:
                h._write_exclusive_file(self.ws, upgrade_target, b"late-upgrade", "late upgrade")
                os.symlink("missing-late-upgrade-wal.sqlite3", upgrade_side)
            return orig_publish(staging, target, **kwargs)
        with mock.patch.object(h.cd, "publish_hardlink_no_overwrite", side_effect=hook_upgrade):
            with self.assertRaises(h.SafetyBoundaryError):
                h.upgrade_isolated(
                    self.ws, backup["backup_path"], "u-pub-late",
                    expected_info=pf, expected_base_sha256=backup_sha,
                )
        self.assertEqual(upgrade_target.read_bytes(), b"late-upgrade")
        self.assertTrue(os.path.islink(upgrade_side))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)

        # 6) 短写处理：循环写成功完整；零写失败清理且不发布
        def partial_write(fd, data):
            return orig_write(fd, bytes(data)[:7])
        short_ok = self.ws.work_root / "t-pub-short-ok.json"
        with mock.patch.object(h.os, "write", side_effect=partial_write):
            published = h._write_exclusive_file(
                self.ws, short_ok, b"abcdefghijklmnopqrstuvwxyz", "short write ok"
            )
        self.assertEqual(published, short_ok)
        self.assertEqual(short_ok.read_bytes(), b"abcdefghijklmnopqrstuvwxyz")
        short_fail = self.ws.work_root / "t-pub-short-fail.json"
        with mock.patch.object(h.os, "write", side_effect=lambda fd, data: 0):
            with self.assertRaises(OSError):
                h._write_exclusive_file(self.ws, short_fail, b"data", "short write fail")
        self.assertFalse(os.path.lexists(short_fail))
        copy_dest = self.ws.db_root / "t-pub-short-copy.sqlite3"
        with mock.patch.object(h.os, "write", side_effect=partial_write):
            copied = h._copy_owned_file(self.ws, source, copy_dest, "short copy")
        self.assertEqual(copied["sha256"], source_sha)
        self.assertEqual(cd.sha256_file(copy_dest), source_sha)
        h._remove_own_file(self.ws, copy_dest, "short copy cleanup")
        # 备份 metadata 暂存零写失败：清理自有暂存且不发布 DB/metadata
        with mock.patch.object(h.os, "write", side_effect=lambda fd, data: 0):
            with self.assertRaises(h.BackupVerificationError):
                h.create_historical_backup(self.ws, source, "b-pub-shortwrite", pf)
        self.assertFalse(os.path.lexists(self.ws.db_root / "b-pub-shortwrite.sqlite3"))
        self.assertFalse(os.path.lexists(self.ws.work_root / "b-pub-shortwrite.json"))
        self.assertTrue(no_staging_files())
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(backup["backup_path"]), backup_sha)


if __name__ == "__main__":
    unittest.main()
