#!/usr/bin/env python3
"""D32 A 系列应用数据结构兼容性只读审计专项测试（仅合成库）。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import app_schema_audit_drill as d32  # noqa: E402
import common_drill as cd  # noqa: E402
import migration_drill as md  # noqa: E402


class AppSchemaAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = d32.Workspace.create()
        self.addCleanup(self._cleanup_ws, self.ws)
        self._extra_cleanups: list[d32.Workspace] = []

    def _cleanup_ws(self, ws: d32.Workspace) -> None:
        try:
            if os.path.lexists(ws.root):
                ws.cleanup()
        except Exception:
            pass

    def _fixture(self, name: str, *, runtime: bool = True) -> Path:
        return d32._create_v25_fixture_database(self.ws, name, runtime=runtime)

    def _audit(self, path: Path, **kwargs):
        return d32.audit_database_file(self.ws, path, **kwargs)

    def _inject(self, base: Path, name: str, typ: str, obj: str, fn):
        return d32._inject_schema_sql(self.ws, base, name, typ, obj, fn)

    def _assert_refused(self, report):
        for key in (
            "ok", "structure_valid", "pure_sql_baseline", "runtime_initialized",
            "a94_runtime_matched", "compatible", "compatible_pure_sql",
            "compatible_a94_runtime", "integrity_check_ok", "foreign_key_check_ok",
            "business_ok",
        ):
            self.assertIs(report[key], False, key)
        self.assertEqual(report["classification"], "unknown_schema")

    def test_reference_manifest_hashes_a94_sources_and_drift_detection(self) -> None:
        manifest = d32.load_reference_manifest()
        self.assertEqual(manifest["a94_commit"], d32.A94_COMMIT)
        self.assertEqual(manifest["a94_store_version"], 25)
        self.assertEqual(len(manifest["runtime_indexes"]), 2)
        report = d32.verify_reference()
        self.assertTrue(report["ok"])
        self.assertTrue(report["manifest_sha256_verified"])
        self.assertTrue(report["migration_manifest_hash_verified"])
        self.assertTrue(report["git_verified"])
        self.assertTrue(report["working_tree_schema_sources_verified"])
        self.assertTrue(report["store_static_verified"])
        self.assertFalse(report["source_drift_detected"])
        self.assertFalse(any(m.startswith("aetheria_m0") for m in sys.modules))
        raw = d32.MANIFEST_PATH.read_bytes()
        with self.assertRaises(d32.ManifestError):
            d32._parse_manifest_bytes(raw + b" ", d32.REFERENCE_MANIFEST_SHA256)
        obj = json.loads(raw.decode("utf-8"))
        obj["runtime_indexes"][0]["where"] = "message_id IS NULL"
        tampered = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        with self.assertRaises(d32.ManifestError):
            d32._parse_manifest_bytes(tampered, d32._sha256_bytes(tampered))
        original_git = d32._git_show_bytes
        with mock.patch.object(
            d32,
            "_git_show_bytes",
            side_effect=lambda rel: None
            if rel.endswith("store.py")
            else original_git(rel),
        ):
            drift = d32.verify_reference()
        self.assertFalse(drift["ok"])
        self.assertFalse(drift["git_verified"])
        self.assertTrue(drift["source_drift_detected"])
        self.assertIn("a94_git_source_drift", drift["issues"])
        with mock.patch.object(d32, "_git_show_bytes", return_value=None):
            missing_git = d32.verify_reference()
        self.assertFalse(missing_git["ok"])
        self.assertFalse(missing_git["git_verified"])
        self.assertIn("a94_git_source_drift", missing_git["issues"])
        original_sha = d32.cd.sha256_file
        with mock.patch.object(
            d32.cd,
            "sha256_file",
            side_effect=lambda p, *a, **k: "0" * 64
            if "history_search.py" in str(p)
            else original_sha(p, *a, **k),
        ):
            drift2 = d32.verify_reference(check_git=False)
        self.assertFalse(drift2["ok"])
        self.assertIn("working_tree_schema_source_drift", drift2["issues"])
        captured = {}
        def fake_run(argv, **kwargs):
            captured["argv"] = argv
            captured["env"] = kwargs["env"]
            return subprocess.CompletedProcess(argv, 0, stdout=b"A94-STATIC-LOCAL")
        with mock.patch.object(d32.subprocess, "run", side_effect=fake_run):
            self.assertEqual(d32._git_show_bytes("aetheria_m0/store.py"), b"A94-STATIC-LOCAL")
        self.assertIn(f"{d32.A94_COMMIT}:aetheria_m0/store.py", captured["argv"])
        self.assertIn("protocol.allow=never", captured["argv"])
        self.assertEqual(captured["env"]["GIT_NO_LAZY_FETCH"], "1")
        self.assertEqual(captured["env"]["GIT_TERMINAL_PROMPT"], "0")
        with mock.patch.object(d32.subprocess, "run", side_effect=AssertionError("unexpected")):
            self.assertIsNone(d32._git_show_bytes("aetheria_m0/migrations/001.sql"))

    def test_pure_sql_reference_v20_to_v25_fingerprints_and_deterministic_reuse(self) -> None:
        catalog = d32._catalog()
        fingerprints = set()
        for version in d32.REFERENCE_VERSIONS:
            ref = d32.build_schema_reference(version)
            self.assertEqual(ref["version"], version)
            self.assertFalse(ref["runtime"])
            expected_fp, _ = md._reference_info(catalog, version)
            self.assertEqual(ref["fingerprint"], expected_fp)
            fingerprints.add(ref["fingerprint"])
            db = self._inject_db_pure(f"pure-v{version}", version)
            report = self._audit(db, expected_version=version)
            self.assertTrue(report["ok"])
            self.assertEqual(report["classification"], "pure_sql_baseline")
            self.assertFalse(report["runtime_initialized"])
            self.assertTrue(report["schema_fingerprint_matches_pure"])
            self.assertEqual(report["business_checked"], version == 25)
            self.assertTrue(report["source_unchanged"])
            self.assertTrue(report["sidecars_absent"])
        self.assertEqual(len(fingerprints), len(d32.REFERENCE_VERSIONS))
        strict_db = self._inject_db_pure("strict-expected-version", 25)
        for bad in (True, "25", 25.0, [25]):
            with self.assertRaises(d32.AppSchemaAuditError):
                self._audit(strict_db, expected_version=bad)
        first = d32.build_schema_reference(25, runtime=True)
        second = d32.build_schema_reference(25, runtime=True)
        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertEqual(first["runtime_expected"], second["runtime_expected"])
        second["runtime_expected"].clear()
        self.assertEqual(
            d32.build_schema_reference(25, runtime=True)["runtime_expected"],
            first["runtime_expected"],
        )
        with self.assertRaises(d32.AppSchemaAuditError):
            d32.build_schema_reference(19)
        with self.assertRaises(d32.AppSchemaAuditError):
            d32.build_schema_reference(24, runtime=True)

    def _inject_db_pure(self, name: str, version: int) -> Path:
        return d32._create_pure_database_ws(self.ws, name, version)

    def test_v25_pure_baseline_missing_all_runtime_indexes_not_initialized(self) -> None:
        pure = self._fixture("pure-only", runtime=False)
        report = self._audit(pure)
        self.assertTrue(report["ok"])
        self.assertEqual(report["classification"], "pure_sql_baseline")
        self.assertTrue(report["structure_valid"])
        self.assertTrue(report["pure_sql_baseline"])
        self.assertFalse(report["runtime_initialized"])
        self.assertFalse(report["a94_runtime_matched"])
        self.assertTrue(report["compatible_pure_sql"])
        self.assertFalse(report["compatible_a94_runtime"])
        self.assertEqual(
            report["runtime_indexes"],
            {"expected": 2, "present": 0, "exact": 0, "missing": 2, "mismatch": 0, "extra": 0},
        )
        self.assertEqual(report["structure_issues"], {"runtime_index_missing": 2})
        self.assertTrue(report["schema_fingerprint_matches_pure"])
        self.assertFalse(report["schema_fingerprint_matches_runtime"])
        self.assertTrue(report["compatibility_evidence_only"])
        self.assertFalse(report["product_activation"])
        self.assertFalse(report["in_place_upgrade"])
        self.assertFalse(report["authority_verified"])

    def test_a94_runtime_indexes_exact_descriptors_fingerprint_and_partial(self) -> None:
        runtime = self._fixture("runtime-full", runtime=True)
        report = self._audit(runtime)
        self.assertTrue(report["ok"])
        self.assertEqual(report["classification"], "runtime_a94_complete")
        self.assertTrue(report["runtime_initialized"])
        self.assertTrue(report["a94_runtime_matched"])
        self.assertTrue(report["compatible_a94_runtime"])
        self.assertFalse(report["compatible_pure_sql"])
        self.assertEqual(
            report["runtime_indexes"],
            {"expected": 2, "present": 2, "exact": 2, "missing": 0, "mismatch": 0, "extra": 0},
        )
        self.assertEqual(report["structure_issues"], {})
        self.assertFalse(report["schema_fingerprint_matches_pure"])
        self.assertTrue(report["schema_fingerprint_matches_runtime"])
        self.assertTrue(report["business_ok"])
        ref = d32.build_schema_reference(25, runtime=True)
        pure = d32.build_schema_reference(25)
        self.assertNotEqual(ref["fingerprint"], pure["fingerprint"])
        role = ref["runtime_expected"]["history_search_role"]
        chat = ref["runtime_expected"]["history_search_chat"]
        self.assertEqual(role["table"], "experience_sources")
        self.assertEqual([c["name"] for c in role["columns"]], ["owner_id", "character_id", "history_seq"])
        self.assertEqual(
            [c["name"] for c in chat["columns"]],
            ["owner_id", "character_id", "conversation_id", "history_seq"],
        )
        for desc in (role, chat):
            self.assertFalse(desc["unique"])
            self.assertTrue(desc["partial"])
            self.assertEqual(desc["where"], "message_id is not null")
            self.assertTrue(desc["parsed_ok"])
            self.assertTrue(all(c["desc"] == 0 and c["coll"] == "BINARY" for c in desc["columns"]))
        partial = d32._mutate_database(
            self.ws, runtime, "runtime-partial",
            [("DROP INDEX history_search_chat", ())],
        )
        part = self._audit(partial)
        self.assertFalse(part["ok"])
        self.assertEqual(part["classification"], "runtime_partial")
        self.assertFalse(part["structure_valid"])
        self.assertFalse(part["runtime_initialized"])
        self.assertEqual(part["runtime_indexes"]["exact"], 1)
        self.assertEqual(part["runtime_indexes"]["missing"], 1)
        self.assertEqual(part["runtime_indexes"]["mismatch"], 0)
        self.assertEqual(part["structure_issues"].get("runtime_index_missing"), 1)

    def test_runtime_index_name_tamper_columns_predicate_table_unique_nonpartial(self) -> None:
        pure = self._fixture("runtime-tamper-base", runtime=False)
        variants = {
            "predicate": (
                "CREATE INDEX history_search_role ON experience_sources(owner_id,character_id,history_seq) WHERE message_id IS NULL",
                "runtime_index_predicate_mismatch",
            ),
            "columns": (
                "CREATE INDEX history_search_role ON experience_sources(character_id,owner_id,history_seq) WHERE message_id IS NOT NULL",
                "runtime_index_columns_mismatch",
            ),
            "table": (
                "CREATE INDEX history_search_role ON conversations(owner_id,character_id,id) WHERE id IS NOT NULL",
                "runtime_index_table_mismatch",
            ),
            "unique": (
                "CREATE UNIQUE INDEX history_search_role ON experience_sources(owner_id,character_id,history_seq) WHERE message_id IS NOT NULL",
                "runtime_index_unique_mismatch",
            ),
            "nonpartial": (
                "CREATE INDEX history_search_role ON experience_sources(owner_id,character_id,history_seq)",
                "runtime_index_partial_mismatch",
            ),
        }
        chat_good = (
            "CREATE INDEX history_search_chat ON experience_sources(owner_id,character_id,conversation_id,history_seq) "
            "WHERE message_id IS NOT NULL"
        )
        for idx, (label, (role_sql, issue)) in enumerate(sorted(variants.items())):
            db = d32._mutate_database(
                self.ws, pure, f"tamper-{idx}", [(role_sql, ()), (chat_good, ())]
            )
            report = self._audit(db)
            self.assertFalse(report["ok"], label)
            self.assertEqual(report["classification"], "runtime_abnormal", label)
            self.assertFalse(report["runtime_initialized"])
            self.assertFalse(report["structure_valid"])
            self.assertEqual(report["runtime_indexes"]["mismatch"], 1, label)
            self.assertEqual(report["runtime_indexes"]["exact"], 1, label)
            self.assertGreaterEqual(report["structure_issues"].get(issue, 0), 1, label)
            self.assertTrue(report["source_unchanged"])
        # 语义等价但带引号/空白的索引结构可识别（不仅看名称或原始 SQL 指纹）
        quoted = d32._mutate_database(
            self.ws, pure, "quoted-equivalent",
            [
                (
                    'CREATE INDEX IF NOT EXISTS "history_search_role" ON "experience_sources" '
                    '("owner_id" , "character_id" , "history_seq") WHERE ("message_id" IS NOT NULL)',
                    (),
                ),
                (
                    "CREATE INDEX IF NOT EXISTS history_search_chat ON experience_sources "
                    "( owner_id , character_id , conversation_id , history_seq ) WHERE message_id IS NOT NULL",
                    (),
                ),
            ],
        )
        qr = self._audit(quoted)
        self.assertTrue(qr["ok"])
        self.assertEqual(qr["classification"], "runtime_a94_complete")
        self.assertEqual(qr["runtime_indexes"]["exact"], 2)
        self.assertFalse(qr["schema_fingerprint_matches_runtime"])

    def test_extra_and_missing_objects_and_columns(self) -> None:
        base = self._fixture("extra-base", runtime=True)
        extras = [
            ("extra-index", [("CREATE INDEX extraneous_extra_idx ON operations(input)", ())], "extra_index"),
            (
                "extra-trigger",
                [("CREATE TRIGGER extraneous_extra_trigger AFTER INSERT ON operations BEGIN SELECT 1; END", ())],
                "extra_trigger",
            ),
            ("extra-table", [("CREATE TABLE extraneous_extra_table(id TEXT PRIMARY KEY)", ())], "extra_table"),
            ("extra-column", [("ALTER TABLE operations ADD COLUMN extraneous_extra_col TEXT", ())], "extra_column"),
        ]
        for idx, (label, sqls, code) in enumerate(extras):
            db = d32._mutate_database(self.ws, base, f"extra-{idx}", sqls)
            report = self._audit(db)
            self.assertFalse(report["ok"], label)
            self.assertEqual(report["classification"], "schema_extra", label)
            self.assertFalse(report["structure_valid"])
            self.assertFalse(report["runtime_initialized"])
            self.assertEqual(report["structure_issues"].get(code), 1, label)
            self.assertFalse(report["schema_fingerprint_matches_runtime"])
            self.assertTrue(report["source_unchanged"])
        missings = [
            ("missing-trigger", [("DROP TRIGGER local_auto_followup_delivery", ())], "missing_trigger"),
            ("missing-index", [("DROP INDEX memory_experience_scope", ())], "missing_index"),
        ]
        for idx, (label, sqls, code) in enumerate(missings):
            db = d32._mutate_database(self.ws, base, f"missing-{idx}", sqls)
            report = self._audit(db)
            self.assertFalse(report["ok"], label)
            self.assertEqual(report["classification"], "schema_missing", label)
            self.assertEqual(report["structure_issues"].get(code), 1, label)
            self.assertFalse(report["structure_valid"])
            self.assertFalse(report["runtime_initialized"])

    def test_column_order_definition_table_trigger_and_index_mismatch(self) -> None:
        base = self._fixture("mismatch-base", runtime=True)
        order = self._inject(
            base, "mismatch-order", "table", "perception_grants",
            lambda sql: sql.replace(
                "permission_id TEXT PRIMARY KEY,\n    owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),",
                "owner_id TEXT NOT NULL REFERENCES perception_installations(owner_id),\n    permission_id TEXT PRIMARY KEY,",
                1,
            ),
        )
        r_order = self._audit(order)
        self.assertEqual(r_order["classification"], "schema_mismatch")
        self.assertFalse(r_order["ok"])
        self.assertGreaterEqual(r_order["structure_issues"].get("column_order_mismatch", 0), 1)
        definition = self._inject(
            base, "mismatch-def", "table", "operations",
            lambda sql: sql.replace("fixture_point TEXT", "fixture_point INTEGER", 1),
        )
        r_def = self._audit(definition)
        self.assertEqual(r_def["classification"], "schema_mismatch")
        self.assertGreaterEqual(r_def["structure_issues"].get("column_definition_mismatch", 0), 1)
        table_constraint = self._inject(
            base, "mismatch-table", "table", "operations",
            lambda sql: sql.replace("fixture_point TEXT", "fixture_point TEXT UNIQUE", 1),
        )
        r_table = self._audit(table_constraint)
        self.assertEqual(r_table["classification"], "schema_mismatch")
        self.assertGreaterEqual(r_table["structure_issues"].get("table_definition_mismatch", 0), 1)
        trigger = self._inject(
            base, "mismatch-trigger", "trigger", "local_auto_followup_delivery",
            lambda sql: (
                "CREATE TRIGGER local_auto_followup_delivery AFTER UPDATE OF status ON proactive_events "
                "WHEN NEW.reason='memory_auto_followup' BEGIN SELECT 1; END"
            ),
        )
        r_trigger = self._audit(trigger)
        self.assertEqual(r_trigger["classification"], "schema_mismatch")
        self.assertGreaterEqual(r_trigger["structure_issues"].get("trigger_definition_mismatch", 0), 1)
        index_mismatch = d32._mutate_database(
            self.ws, base, "mismatch-index",
            [
                ("DROP INDEX memory_experience_scope", ()),
                ("CREATE INDEX memory_experience_scope ON experience_sources(owner_id,character_id,source_event_id)", ()),
            ],
        )
        r_index = self._audit(index_mismatch)
        self.assertEqual(r_index["classification"], "schema_mismatch")
        self.assertGreaterEqual(r_index["structure_issues"].get("index_definition_mismatch", 0), 1)
        for report in (r_order, r_def, r_table, r_trigger, r_index):
            self.assertFalse(report["ok"])
            self.assertFalse(report["structure_valid"])
            self.assertFalse(report["runtime_initialized"])
            self.assertTrue(report["source_unchanged"])

    def test_forged_and_unknown_user_version_never_classifies_complete(self) -> None:
        runtime = self._fixture("version-base", runtime=True)
        v24 = d32._create_pure_database_ws(self.ws, "version-pure-v24", 24)
        forged_up = d32._mutate_database(self.ws, v24, "forged-up", [], user_version=25)
        r_up = self._audit(forged_up)
        self.assertFalse(r_up["ok"])
        self.assertEqual(r_up["classification"], "version_mismatch")
        self.assertGreaterEqual(r_up["structure_issues"].get("forged_user_version", 0), 1)
        self.assertFalse(r_up["runtime_initialized"])
        self.assertEqual(r_up["reported_version"], 25)
        self.assertEqual(r_up["expected_version"], 25)
        forged_down = d32._mutate_database(self.ws, runtime, "forged-down", [], user_version=24)
        r_down = self._audit(forged_down)
        self.assertEqual(r_down["classification"], "version_mismatch")
        self.assertGreaterEqual(r_down["structure_issues"].get("forged_user_version", 0), 1)
        self.assertFalse(r_down["ok"])
        self.assertFalse(r_down["runtime_initialized"])
        expected_mismatch = self._audit(runtime, expected_version=24)
        self.assertEqual(expected_mismatch["classification"], "version_mismatch")
        self.assertGreaterEqual(expected_mismatch["structure_issues"].get("user_version_expected_mismatch", 0), 1)
        for value in (19, 26, 99):
            db = d32._mutate_database(self.ws, runtime, f"unknown-{value}", [], user_version=value)
            report = self._audit(db)
            self.assertFalse(report["ok"])
            self.assertEqual(report["classification"], "unknown_version")
            self.assertFalse(report["runtime_initialized"])
            self.assertGreaterEqual(
                report["structure_issues"].get("user_version_out_of_reference", 0), 1
            )

    def test_real_integrity_and_foreign_key_checks_fail_closed(self) -> None:
        base = self._fixture("health-base", runtime=True)
        fk_bad = d32._mutate_database(
            self.ws, base, "health-fk",
            [(
                "INSERT INTO conversation_history(seq,operation,entry_key,kind,source) "
                "VALUES(999,'missing-op-synthetic','user:x','user','core')",
                (),
            )],
            foreign_keys=False,
        )
        r_fk = self._audit(fk_bad)
        self.assertFalse(r_fk["ok"])
        self.assertEqual(r_fk["classification"], "runtime_a94_complete")
        self.assertTrue(r_fk["integrity_check_ok"])
        self.assertFalse(r_fk["foreign_key_check_ok"])
        self.assertGreaterEqual(r_fk["foreign_key_violation_count"], 1)
        self.assertFalse(r_fk["compatible"])
        self.assertFalse(r_fk["compatible_a94_runtime"])
        corrupt = d32._copy_database(self.ws, base, "health-integrity")
        raw = bytearray(corrupt.read_bytes())
        page_size = int.from_bytes(raw[16:18], "big") or 4096
        if page_size < 512:
            page_size = 4096
        offset = page_size if page_size + 80 < len(raw) else max(100, len(raw) // 2)
        for i in range(offset, min(offset + 80, len(raw))):
            raw[i] ^= 0xFF
        corrupt.write_bytes(bytes(raw))
        r_corrupt = self._audit(corrupt)
        self.assertFalse(r_corrupt["ok"])
        self.assertFalse(r_corrupt["integrity_check_ok"])
        self.assertFalse(r_corrupt["compatible"])
        self.assertTrue(r_corrupt["source_unchanged"])
        malformed = d32._write_synthetic_bytes(
            self.ws, "health-malformed.sqlite3", b"synthetic-not-a-sqlite-database" * 8
        )
        r_malformed = self._audit(malformed)
        self.assertFalse(r_malformed["ok"])
        self.assertEqual(r_malformed["classification"], "unknown_schema")
        self.assertFalse(r_malformed["integrity_check_ok"])
        self.assertFalse(r_malformed["foreign_key_check_ok"])
        self.assertGreaterEqual(r_malformed["structure_issues"].get("schema_unreadable", 0), 1)

    def test_v25_nonempty_a94_legal_fixture_business_checks_and_local_control_silent(self) -> None:
        base = self._fixture("legal-fixture", runtime=True)
        report = self._audit(base)
        self.assertTrue(report["ok"])
        self.assertTrue(report["business_checked"])
        self.assertTrue(report["business_ok"])
        self.assertEqual(report["business_checks_total"], 18)
        self.assertEqual(report["business_checks_passed"], 18)
        self.assertEqual(report["business_violations"], {})
        self.assertTrue(report["compatibility_evidence_only"])
        self.assertFalse(report["product_activation"])
        self.assertFalse(report["in_place_upgrade"])
        self.assertFalse(report["authority_verified"])
        conn = cd.connect_readonly(base, timeout=d32.SQLITE_TIMEOUT_SECONDS)
        try:
            turn = conn.execute(
                "SELECT session,state,message FROM turns WHERE operation='op-local-silent'"
            ).fetchone()
            self.assertEqual(tuple(turn), ("local-control", "completed", None))
            terminal = conn.execute(
                "SELECT entry_key,kind,source,state FROM conversation_history "
                "WHERE operation='op-local-silent' AND kind='terminal'"
            ).fetchall()
            self.assertEqual(
                [tuple(r) for r in terminal],
                [("terminal:completed", "terminal", "core", "completed")],
            )
            assistants = conn.execute(
                "SELECT count(*) FROM conversation_history "
                "WHERE operation='op-local-silent' AND kind='assistant'"
            ).fetchone()[0]
            queued = conn.execute(
                "SELECT count(*) FROM queue WHERE operation='op-local-silent'"
            ).fetchone()[0]
            message = conn.execute(
                "SELECT text FROM messages WHERE operation='op-local-silent'"
            ).fetchone()
            self.assertEqual(assistants, 0)
            self.assertEqual(queued, 0)
            self.assertEqual(message[0], "")
            self.assertEqual(conn.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0], 1)
            self.assertEqual(
                conn.execute("SELECT count(*) FROM memory_suppressed_sources").fetchone()[0], 1
            )
            self.assertEqual(
                conn.execute("SELECT count(*) FROM perception_grants WHERE status='revoked'").fetchone()[0],
                1,
            )
            self.assertGreaterEqual(
                conn.execute("SELECT count(*) FROM proactive_followups").fetchone()[0], 1
            )
            self.assertEqual(
                tuple(conn.execute(
                    "SELECT (SELECT count(*) FROM local_auto_followup_plans),"
                    "(SELECT count(*) FROM local_auto_followup_items)"
                ).fetchone()),
                (1, 1),
            )
            owner_actor = conn.execute(
                "SELECT a.id FROM owners o JOIN actors a ON a.owner_id=o.id AND a.kind='owner'"
            ).fetchone()[0]
            scope_row = conn.execute(
                "SELECT q.conversation_id,q.context_generation,q.context_session,"
                "q.withdrawn_at,q.interrupt,d.context_generation,d.state,"
                "h.entry_key,h.kind,h.native_session,h.native_id,e.actor_id,"
                "e.subject_actor_id,e.occurred_at,e.received_at "
                "FROM conversation_turns q JOIN conversations d ON d.id=q.conversation_id "
                "JOIN conversation_history h ON h.operation=q.operation AND h.kind='user' "
                "JOIN experience_sources e ON e.turn_id=q.id "
                "WHERE q.operation='op-local-silent'"
            ).fetchone()
            self.assertEqual(
                tuple(scope_row),
                (
                    "conv-local-silent", 1, None, None, 0, 1, "active",
                    "user", "user", None, None, owner_actor,
                    None, 1730000001001, 1730000001001,
                ),
            )
            trow = conn.execute(
                "SELECT message,number,attempt FROM turns WHERE operation='op-local-silent'"
            ).fetchone()
            self.assertEqual(tuple(trow), (None, None, None))
            expires_row = conn.execute(
                "SELECT p.expires_at,i.expires_at,p.authorized_at FROM local_auto_followup_plans p "
                "JOIN local_auto_followup_items i USING(owner_id,character_id,plan_key) "
                "WHERE p.plan_key='plan-local' AND i.position=1"
            ).fetchone()
            self.assertEqual(
                tuple(expires_row),
                (1730000001300 + 604800000, 1730000001300 + 604800000, 1730000001300),
            )
        finally:
            conn.close()
        # 非空关联行经原触发器至终态，清理 proactive_events 后重开仍接受回执且明细不变
        linked = d32._setup_linked_followup_event(self.ws, base, "legal-linked")
        linked_report = self._audit(linked)
        self.assertTrue(linked_report["ok"])
        self.assertTrue(linked_report["business_ok"])
        before_item, before_plan, before_events, before_items = d32._followup_item_snapshot(linked)
        self.assertEqual(
            before_item,
            (
                "evt-auto-follow", 1730000001400, "suppressed", "user_interaction",
                1730000001450, 1730000001460, 1730000001300 + 604800000,
            ),
        )
        self.assertEqual((before_events, before_items), (1, 1))
        pruned = d32._mutate_database(
            self.ws, linked, "legal-pruned",
            [("DELETE FROM proactive_events WHERE event_id=?", ("evt-auto-follow",))],
        )
        pruned_report = self._audit(pruned)
        self.assertTrue(pruned_report["ok"])
        self.assertTrue(pruned_report["business_ok"])
        self.assertEqual(pruned_report["business_violations"], {})
        after_item, after_plan, after_events, after_items = d32._followup_item_snapshot(pruned)
        self.assertEqual(after_item, before_item)
        self.assertEqual(after_plan, before_plan)
        self.assertEqual((after_events, after_items), (0, 1))
        # 事件仍在但错原因/回执不一致仍拒绝
        for idx, sql in enumerate((
            "UPDATE proactive_events SET reason='memory_followup' WHERE event_id='evt-auto-follow'",
            "UPDATE proactive_events SET displayed_at=displayed_at+1 WHERE event_id='evt-auto-follow'",
        )):
            bad = d32._mutate_database(self.ws, linked, f"bad-followup-{idx}", [(sql, ())])
            bad_report = self._audit(bad)
            self.assertFalse(bad_report["ok"])
            self.assertEqual(bad_report["classification"], "runtime_a94_complete")
            self.assertTrue(bad_report["foreign_key_check_ok"])
            self.assertFalse(bad_report["business_ok"])
            self.assertIn("local_auto_followup_relation", bad_report["business_violations"])

    def test_generalized_valid_scope_rows_and_relational_not_fixed(self) -> None:
        base = self._fixture("generalize-base", runtime=True)
        base_conn = cd.connect_readonly(base, timeout=d32.SQLITE_TIMEOUT_SECONDS)
        try:
            before_conv = base_conn.execute("SELECT count(*) FROM conversations").fetchone()[0]
            before_mem = base_conn.execute("SELECT count(*) FROM memory_items").fetchone()[0]
            before_hist = base_conn.execute("SELECT count(*) FROM conversation_history").fetchone()[0]
        finally:
            base_conn.close()
        extra = d32._mutate_database(self.ws, base, "generalize-extra", [])
        conn = sqlite3_connect_rw(extra)
        try:
            owner_id, owner_actor_id = d32._auth_owner_ids(conn)
            conn.execute("BEGIN IMMEDIATE")
            d32._augment_second_scope_valid(conn, owner_id, owner_actor_id)
            conn.commit()
        finally:
            conn.close()
        ro = cd.connect_readonly(extra, timeout=d32.SQLITE_TIMEOUT_SECONDS)
        try:
            self.assertGreater(ro.execute("SELECT count(*) FROM conversations").fetchone()[0], before_conv)
            self.assertGreater(ro.execute("SELECT count(*) FROM memory_items").fetchone()[0], before_mem)
            self.assertGreater(ro.execute("SELECT count(*) FROM conversation_history").fetchone()[0], before_hist)
        finally:
            ro.close()
        report = self._audit(extra)
        self.assertTrue(report["ok"])
        self.assertEqual(report["classification"], "runtime_a94_complete")
        self.assertTrue(report["business_ok"])
        self.assertEqual(report["business_checks_total"], 18)
        self.assertEqual(report["business_violations"], {})

    def test_cross_scope_and_memory_relation_corruptions_detected(self) -> None:
        base = self._fixture("corrupt-memory-base", runtime=True)
        generalized = d32._mutate_database(self.ws, base, "corrupt-generalized", [])
        conn = sqlite3_connect_rw(generalized)
        try:
            owner_id, owner_actor_id = d32._auth_owner_ids(conn)
            conn.execute("BEGIN IMMEDIATE")
            d32._augment_second_scope_valid(conn, owner_id, owner_actor_id)
            conn.commit()
        finally:
            conn.close()
        owner_conn = cd.connect_readonly(base, timeout=d32.SQLITE_TIMEOUT_SECONDS)
        try:
            owner_id = str(owner_conn.execute("SELECT id FROM owners").fetchone()[0])
        finally:
            owner_conn.close()
        general_linked = d32._setup_linked_followup_event(
            self.ws, generalized, "corrupt-followup-linked"
        )
        self.assertTrue(self._audit(general_linked)["ok"])
        wrong_scope = d32._mutate_database(
            self.ws, general_linked, "corrupt-followup-scope",
            [(
                "UPDATE proactive_events SET owner_id=?,character_id='char-beta-synthetic',"
                "conversation_id='conv-beta-synthetic' WHERE event_id='evt-auto-follow'",
                (owner_id,),
            )],
        )
        wrong_scope_report = self._audit(wrong_scope)
        self.assertFalse(wrong_scope_report["ok"])
        self.assertEqual(wrong_scope_report["classification"], "runtime_a94_complete")
        self.assertTrue(wrong_scope_report["integrity_check_ok"])
        self.assertTrue(wrong_scope_report["foreign_key_check_ok"])
        self.assertFalse(wrong_scope_report["business_ok"])
        self.assertIn(
            "local_auto_followup_relation", wrong_scope_report["business_violations"]
        )
        variants = [
            (
                "actor-scope",
                generalized,
                "UPDATE memory_versions SET created_by='actor-beta-character' "
                "WHERE memory_id='mem-active' AND version=2",
                "memory_actor_scope",
            ),
            (
                "tombstone-review",
                base,
                "UPDATE memory_tombstones SET review_id='review-accept' WHERE memory_id='mem-forgotten'",
                "tombstone_review_relation",
            ),
            (
                "tombstone-invalidation",
                base,
                "DELETE FROM memory_invalidations WHERE memory_id='mem-forgotten' AND reason='forgotten'",
                "tombstone_invalidation_relation",
            ),
            (
                "memory-active",
                base,
                "UPDATE memory_versions SET status='historical' WHERE memory_id='mem-active' AND version=2",
                "memory_active_version",
            ),
        ]
        for idx, (label, source, sql, code) in enumerate(variants):
            db = d32._mutate_database(self.ws, source, f"cross-{idx}", [(sql, ())])
            report = self._audit(db)
            self.assertFalse(report["ok"], label)
            self.assertEqual(report["classification"], "runtime_a94_complete", label)
            self.assertTrue(report["integrity_check_ok"], label)
            self.assertTrue(report["foreign_key_check_ok"], label)
            self.assertTrue(report["business_checked"], label)
            self.assertFalse(report["business_ok"], label)
            self.assertIn(code, report["business_violations"], label)
            self.assertTrue(report["source_unchanged"], label)
            self.assertTrue(report["sidecars_absent"], label)

    def test_terminal_queue_local_control_dependency_corruptions_detected(self) -> None:
        base = self._fixture("corrupt-terminal-base", runtime=True)
        self.assertTrue(self._audit(base)["ok"])
        variants = [
            (
                "queue-local-control",
                "INSERT INTO queue(position,operation) VALUES("
                "(SELECT coalesce(max(position),0)+1 FROM queue),'op-local-silent')",
                "queue_terminal_local_control_relation",
            ),
            (
                "remove-terminal",
                "DELETE FROM conversation_history WHERE operation='op-local-silent' AND kind='terminal'",
                "turn_terminal_relation",
            ),
            (
                "terminal-state",
                "UPDATE conversation_history SET state='failed' WHERE seq=4 "
                "AND operation='op-hist-2' AND kind='terminal'",
                "terminal_receipt_relation",
            ),
        ]
        for idx, (label, sql, code) in enumerate(variants):
            db = d32._mutate_database(self.ws, base, f"term-{idx}", [(sql, ())])
            report = self._audit(db)
            self.assertFalse(report["ok"], label)
            self.assertEqual(report["classification"], "runtime_a94_complete", label)
            self.assertTrue(report["business_checked"], label)
            self.assertFalse(report["business_ok"], label)
            self.assertIn(code, report["business_violations"], label)
            self.assertFalse(report["compatible"], label)
            self.assertTrue(report["source_unchanged"], label)

    def test_readonly_path_safety_sidecars_protection_and_unrelated_workspace(self) -> None:
        base = self._fixture("readonly-base", runtime=True)
        sentinel = d32._create_json_sentinel(self.ws, "existing-result.json", {"keep": "same"})
        before_base = cd.sha256_file(base)
        before_sentinel = cd.sha256_file(sentinel)
        for _ in range(2):
            report = self._audit(base)
            self.assertTrue(report["ok"])
            self.assertTrue(report["source_unchanged"])
            self.assertTrue(report["sidecars_absent"])
        self.assertEqual(cd.sha256_file(base), before_base)
        self.assertEqual(cd.sha256_file(sentinel), before_sentinel)
        self.assertFalse(os.path.exists(str(base) + "-wal"))
        self.assertFalse(os.path.exists(str(base) + "-shm"))
        self.assertFalse(os.path.exists(str(base) + "-journal"))
        link = self.ws.db_root / "unsafe-link.sqlite3"
        os.symlink(base, link)
        with self.assertRaises(d32.SafetyBoundaryError):
            d32.audit_database_file(self.ws, link)
        with self.assertRaises(d32.SafetyBoundaryError):
            d32.audit_database_file(self.ws, self.ws.db_root / "missing.sqlite3")
        with self.assertRaises(d32.SafetyBoundaryError):
            d32._guard_workspace_file(self.ws, d32.MANIFEST_PATH, "outside")
        # controlled connection only; arbitrary sqlite3/raw connection rejected
        raw = cd.connect_readonly(base, timeout=d32.SQLITE_TIMEOUT_SECONDS)
        try:
            with self.assertRaises(d32.SafetyBoundaryError):
                d32.audit_connection(raw)
        finally:
            raw.close()
        controlled = d32.open_controlled_connection(self.ws, base)
        try:
            report = d32.audit_connection(controlled, workspace=self.ws)
            self.assertTrue(report["ok"])
            self.assertTrue(report["source_unchanged"])
            self.assertTrue(report["sidecars_absent"])
            self.assertTrue(report["read_only_audit"])
            self.assertFalse(controlled.in_transaction)
            self.assertEqual(controlled.execute("SELECT count(*) FROM owners").fetchone()[0], 1)
            for bad in (True, "25", 25.0, [25]):
                with self.assertRaises(d32.AppSchemaAuditError):
                    d32.audit_connection(controlled, expected_version=bad)
            controlled.execute("BEGIN")
            controlled.execute("SELECT count(*) FROM owners").fetchone()
            self.assertTrue(controlled.in_transaction)
            with self.assertRaises(d32.SafetyBoundaryError):
                d32.audit_connection(controlled)
            controlled.execute("ROLLBACK")
            self.assertFalse(controlled.in_transaction)
            sidecar_dangling = Path(str(base) + "-wal")
            os.symlink("missing-sidecar-target", sidecar_dangling)
            refused = d32.audit_connection(controlled)
            self._assert_refused(refused)
            self.assertFalse(refused["sidecars_absent"])
            self.assertTrue(refused["source_unchanged"])
            os.unlink(sidecar_dangling)
            self.assertTrue(d32.audit_connection(controlled)["ok"])
        finally:
            controlled.close()
        with self.assertRaises(d32.SafetyBoundaryError):
            d32.audit_connection(controlled)
        other = d32.Workspace.create()
        self._extra_cleanups.append(other)
        keep = d32._create_json_sentinel(other, "unrelated.json", {"unrelated": True})
        outside_db = d32._create_v25_fixture_database(other, "other-base", runtime=True)
        outside_sha = cd.sha256_file(outside_db)
        keep_sha = cd.sha256_file(keep)
        controlled2 = d32.open_controlled_connection(self.ws, base)
        try:
            with self.assertRaises(d32.SafetyBoundaryError):
                d32.audit_connection(controlled2, workspace=other)
        finally:
            controlled2.close()
        # strict expected_version checked before file/hash/open
        for bad in (True, "25", 25.0):
            with self.assertRaises(d32.AppSchemaAuditError):
                d32.audit_database_file(self.ws, base, expected_version=bad)
        # pre-open workspace/ownership/link/sidecar checks must not hash or open SQLite
        def unexpected(*args, **kwargs):
            raise AssertionError("hash/open called before safety validation")
        with mock.patch.object(d32.cd, "sha256_file", side_effect=unexpected), mock.patch.object(
            d32.cd, "connect_readonly", side_effect=unexpected
        ):
            with self.assertRaises(d32.SafetyBoundaryError):
                d32.audit_database_file(self.ws, link)
            with self.assertRaises(d32.SafetyBoundaryError):
                d32.audit_database_file(self.ws, outside_db)
            with self.assertRaises(d32.SafetyBoundaryError):
                d32.open_controlled_connection(self.ws, link)
            hard = self.ws.db_root / "unsafe-hardlink.sqlite3"
            os.link(base, hard)
            try:
                with self.assertRaises(d32.SafetyBoundaryError):
                    d32.audit_database_file(self.ws, hard)
            finally:
                os.unlink(hard)
            alias = self.ws.root / "dbs-alias"
            os.symlink(self.ws.db_root, alias)
            try:
                with self.assertRaises(d32.SafetyBoundaryError):
                    d32.audit_database_file(self.ws, alias / base.name)
            finally:
                os.unlink(alias)
            sidecar_db = d32._copy_database(self.ws, base, "sidecar-base")
            sidecar_dangling = Path(str(sidecar_db) + "-wal")
            os.symlink("missing-sidecar-target", sidecar_dangling)
            r_side = d32.audit_database_file(self.ws, sidecar_db)
        # assertions after pre-open mocked block
        self._assert_refused(r_side)
        self.assertFalse(r_side["sidecars_absent"])
        self.assertTrue(r_side["source_unchanged"])
        self.assertIn("sidecar_residue", r_side["structure_issues"])
        self.assertTrue(os.path.isdir(self.ws.root))
        self.assertEqual(cd.sha256_file(base), before_base)
        self.assertEqual(cd.sha256_file(sentinel), before_sentinel)
        self.assertEqual(cd.sha256_file(outside_db), outside_sha)
        os.unlink(sidecar_dangling)
        regular_sidecar = Path(str(sidecar_db) + "-journal")
        regular_sidecar.write_bytes(b"")
        r_side2 = self._audit(sidecar_db)
        self._assert_refused(r_side2)
        self.assertFalse(r_side2["sidecars_absent"])
        self.assertTrue(r_side2["source_unchanged"])
        self.assertEqual(cd.sha256_file(base), before_base)
        self.assertEqual(cd.sha256_file(sentinel), before_sentinel)
        self.ws.cleanup()
        self.assertFalse(os.path.exists(self.ws.root))
        self.assertTrue(os.path.isdir(other.root))
        self.assertEqual(cd.sha256_file(keep), keep_sha)
        self.assertEqual(cd.sha256_file(outside_db), outside_sha)
        other.cleanup()
        for ws in self._extra_cleanups:
            self.assertFalse(os.path.exists(ws.root))

    def test_report_validator_cli_redaction_named_scenarios_and_cleanup(self) -> None:
        bare = d32._scenario_failure(d32.SCENARIO_NAMES[0])
        self.assertFalse(bare["passed"])
        sentinel_ws = d32.Workspace.create()
        self._extra_cleanups.append(sentinel_ws)
        sentinel_file = d32._create_json_sentinel(sentinel_ws, "keep.json", {"sentinel": True})
        sentinel_sha = cd.sha256_file(sentinel_file)
        cmd = [
            sys.executable, "-B", "-W", "error",
            str(HERE / "app_schema_audit_drill.py"), "drill",
        ]
        proc = subprocess.run(
            cmd,
            cwd=str(d32.REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=90,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        d32.validate_app_schema_audit_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["format"], d32.REPORT_FORMAT)
        self.assertEqual(list(report["scenarios"]), list(d32.SCENARIO_NAMES))
        self.assertTrue(report["cleanup"]["workspace_removed"])
        self.assertEqual(report["cleanup"]["cleanup_scope"], "current_drill_workspaces_only")
        self.assertEqual(report["limits"], list(d32.FIXED_LIMITS))
        for name in d32.SCENARIO_NAMES:
            item = report["scenarios"][name]
            self.assertTrue(item["passed"])
            self.assertTrue(d32._summary_success_valid(name, item["summary"]))
        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
        self.assertNotIn("/", serialized)
        self.assertNotIn("\\", serialized)
        for token in ("char-", "mem-", "op-", "evt-", "SELECT", "CREATE", "sqlite", "aetheria_m0"):
            self.assertNotIn(token, serialized)
        self.assertTrue(os.path.isdir(sentinel_ws.root))
        self.assertEqual(cd.sha256_file(sentinel_file), sentinel_sha)
        sentinel_ws.cleanup()
        self.assertFalse(os.path.exists(sentinel_ws.root))
        for argv in (
            ["dri"],
            ["drill", "extra"],
            ["test", "--bogus", "secret-cli-token"],
            ["test", "--jso"],
        ):
            bad = subprocess.run(
                [
                    sys.executable, "-B", "-W", "error",
                    str(HERE / "app_schema_audit_drill.py"), *argv,
                ],
                cwd=str(d32.REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=20,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            self.assertEqual(bad.returncode, 2, argv)
            self.assertEqual(bad.stderr, "")
            failure = json.loads(bad.stdout)
            self.assertEqual(failure["status"], "failed")
            self.assertNotIn("secret-cli-token", bad.stdout)
            self.assertNotIn(str(d32.REPO_ROOT), bad.stdout)
            d32.validate_app_schema_audit_report(failure)
        tampered = copy_report(report)
        tampered["scenarios"][d32.SCENARIO_NAMES[0]]["summary"]["reference_versions_verified"] = 5
        with self.assertRaises(d32.AppSchemaAuditError):
            d32.validate_app_schema_audit_report(tampered)
        tampered2 = copy_report(report)
        tampered2["scenarios"][d32.SCENARIO_NAMES[1]]["checks"][
            next(iter(d32.SCENARIO_CHECKS[d32.SCENARIO_NAMES[1]]))
        ] = False
        with self.assertRaises(d32.AppSchemaAuditError):
            d32.validate_app_schema_audit_report(tampered2)
        tampered3 = copy_report(report)
        tampered3["extra"] = "owner-alpha"
        with self.assertRaises(d32.AppSchemaAuditError):
            d32.validate_app_schema_audit_report(tampered3)


def sqlite3_connect_rw(path: Path):
    import sqlite3
    conn = sqlite3.connect(str(path), isolation_level=None)
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=DELETE")
    return conn


def copy_report(report):
    return json.loads(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
