#!/usr/bin/env python3
"""D02 隔离迁移演练专项测试（仅合成库，不读取日用数据库）。"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import migration_drill as md  # noqa: E402

SCRIPT = HERE / "migration_drill.py"


@contextmanager
def open_ro(path: Path):
    conn = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    try:
        yield conn
    finally:
        conn.close()


def table_columns(conn: sqlite3.Connection, table: str) -> list[tuple]:
    return [tuple(row) for row in conn.execute(f'PRAGMA table_info("{table}")')]


def tables_equal(test: unittest.TestCase, source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    tables = [
        row[0]
        for row in source.execute(
            "SELECT name FROM sqlite_schema WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]
    for table in tables:
        cols = [row[1] for row in source.execute(f'PRAGMA table_info("{table}")')]
        quoted = ",".join(f'"{c}"' for c in cols)
        source_rows = sorted(
            repr(tuple(r)) for r in source.execute(f'SELECT {quoted} FROM "{table}"')
        )
        target_rows = sorted(
            repr(tuple(r)) for r in target.execute(f'SELECT {quoted} FROM "{table}"')
        )
        test.assertEqual(target_rows, source_rows, f"legacy table data changed: {table}")


def assert_explicit_fixture(
    test: unittest.TestCase, conn: sqlite3.Connection, spec: dict, version: int
) -> None:
    owner = spec["owner_id"]
    test.assertEqual(
        conn.execute("SELECT id, local_slot FROM owners").fetchall(),
        [(owner, 1)],
    )
    test.assertEqual(
        conn.execute(
            "SELECT id, kind, character_id FROM actors WHERE owner_id=? ORDER BY kind",
            (owner,),
        ).fetchall(),
        [("actor-char-alpha", "character", "char-alpha"), (spec["owner_actor_id"], "owner", None)],
    )
    test.assertEqual(
        conn.execute(
            "SELECT state, permission_version FROM characters WHERE id='char-alpha'"
        ).fetchone(),
        ("active", 2),
    )
    test.assertEqual(
        conn.execute(
            "SELECT version, context_generation, context_boundary, title, metadata_revision "
            "FROM conversations WHERE id='conv-main'"
        ).fetchone(),
        (3, 2, 1, "合成历史对话", 2),
    )
    test.assertEqual(
        conn.execute(
            "SELECT id, operation, interrupt, withdrawn_at FROM conversation_turns ORDER BY id"
        ).fetchall(),
        [
            ("turn-hist-1", "op-hist-1", 0, None),
            ("turn-hist-2", "op-hist-2", 1, 1730000000900),
        ],
    )
    test.assertEqual(
        conn.execute(
            "SELECT seq, operation, entry_key, kind, content, state "
            "FROM conversation_history ORDER BY seq"
        ).fetchall(),
        [
            (1, "op-hist-1", "user:1", "user", "合成历史问题一：偏好什么茶？", None),
            (2, "op-hist-1", "assistant:1", "assistant", "合成历史回答一：偏好乌龙茶。", None),
            (3, "op-hist-2", "user:1", "user", "合成历史问题二：已撤回", None),
            (4, "op-hist-2", "terminal:completed", "terminal", None, "completed"),
        ],
    )
    test.assertEqual(
        conn.execute(
            "SELECT x.source_event_id, x.history_seq, h.kind, x.turn_id, ct.withdrawn_at, "
            "x.actor_id, x.subject_actor_id, x.timestamp_source FROM experience_sources x "
            "JOIN conversation_history h ON (h.seq,h.operation)=(x.history_seq,x.operation) "
            "JOIN conversation_turns ct ON (ct.id,ct.operation)=(x.turn_id,x.operation) "
            "ORDER BY x.source_event_id"
        ).fetchall(),
        [
            ("evt-hist-1", 1, "user", "turn-hist-1", None, spec["owner_actor_id"], spec["owner_actor_id"], "core_received"),
            ("evt-hist-2", 2, "assistant", "turn-hist-1", None, spec["owner_actor_id"], spec["owner_actor_id"], "dsh_event"),
        ],
    )
    test.assertEqual(
        conn.execute(
            "SELECT id, source_event_id, permission_version FROM memory_evidence ORDER BY id"
        ).fetchall(),
        [("ev-1", "evt-hist-1", 1), ("ev-2", "evt-hist-2", 2)],
    )
    test.assertEqual(
        conn.execute(
            "SELECT i.id, v.version, v.content, v.status, v.permission_version, "
            "i.topic, l.evidence_id FROM memory_items i "
            "JOIN memory_versions v ON (v.owner_id,v.character_id,v.memory_id)=(i.owner_id,i.character_id,i.id) "
            "JOIN memory_source_links l ON (l.owner_id,l.character_id,l.memory_id,l.version)="
            "(v.owner_id,v.character_id,v.memory_id,v.version) ORDER BY i.id, v.version, l.evidence_id"
        ).fetchall(),
        [
            ("mem-active", 1, "合成历史偏好：乌龙茶", "historical", 1, "preference.drink", "ev-1"),
            ("mem-active", 2, "合成历史偏好：乌龙茶（无糖）", "active", 2, "preference.drink", "ev-1"),
            ("mem-active", 2, "合成历史偏好：乌龙茶（无糖）", "active", 2, "preference.drink", "ev-2"),
            ("mem-forgotten", 1, "合成已遗忘记忆：偏好米饭", "active", 1, "preference.food", "ev-2"),
        ],
    )
    test.assertEqual(
        conn.execute(
            "SELECT seq, memory_id, review_id, created_at FROM memory_tombstones"
        ).fetchall(),
        [(1, "mem-forgotten", "review-forget", 1730000000600)],
    )
    test.assertEqual(
        conn.execute(
            "SELECT evidence_id, tombstone_seq FROM memory_suppressed_sources"
        ).fetchall(),
        [("ev-2", 1)],
    )
    test.assertEqual(
        conn.execute(
            "SELECT memory_id, version, reason FROM memory_invalidations ORDER BY seq"
        ).fetchall(),
        [("mem-active", 1, "superseded"), ("mem-forgotten", 1, "forgotten")],
    )
    test.assertEqual(
        conn.execute(
            "SELECT permission_id, status, version, data_category FROM perception_grants"
        ).fetchall(),
        [("perm-frontmost-revoked", "revoked", 3, "frontmost_app")],
    )
    test.assertEqual(
        conn.execute(
            "SELECT name, seq FROM sqlite_sequence ORDER BY name"
        ).fetchall(),
        [("memory_invalidations", 2), ("memory_reviews", 3), ("memory_tombstones", 1)],
    )
    test.assertEqual(
        conn.execute(
            "SELECT request_key, memory_id, memory_version, permission_version, "
            "conversation_version, context_generation FROM proactive_followups"
        ).fetchall(),
        [("followup-hist", "mem-active", 2, 2, 3, 2)],
    )
    setting = conn.execute(
        "SELECT version, enabled, frequency, content_mode FROM proactive_settings"
    ).fetchone()
    test.assertEqual(setting, (5, 1, "hourly", "local"))
    cols = [row[1] for row in conn.execute("PRAGMA table_info(proactive_settings)")]
    if version >= 24:
        expected = 0 if spec["start_version"] == 23 else spec["adaptive_pacing_existing"]
        test.assertEqual(
            conn.execute("SELECT adaptive_pacing FROM proactive_settings").fetchone()[0],
            expected,
        )
    else:
        test.assertNotIn("adaptive_pacing", cols)
    if version >= 25:
        for table in ("local_auto_followup_plans", "local_auto_followup_items"):
            test.assertEqual(
                conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0], 0
            )


class MigrationDrillTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(md.prune_runtime_root)

    def new_ws(self) -> md.Workspace:
        ws = md.Workspace.create()
        self.addCleanup(ws.cleanup)
        return ws

    def fresh_fingerprint(self, version: int, catalog: md.MigrationCatalog) -> str:
        return md._reference_info(catalog, version)[0]

    def test_manifest_pins_actual_sql_numbers_and_hashes(self) -> None:
        catalog = md.load_migration_catalog()
        self.assertEqual(catalog.target_version, 25)
        self.assertEqual(catalog.supported_source_versions, (23, 24, 25))
        self.assertEqual([s.number for s in catalog.steps], list(range(1, 26)))
        self.assertEqual([s.filename for s in catalog.steps], [f"{n:03d}.sql" for n in range(1, 26)])
        for step in catalog.steps:
            actual = hashlib.sha256(
                (md.MIGRATIONS_DIR / step.filename).read_bytes()
            ).hexdigest()
            self.assertEqual(step.sha256, actual)
        self.assertEqual(catalog.step(25).from_version, 24)
        self.assertEqual(catalog.step(25).to_version, 25)

    def test_manifest_drift_missing_extra_and_hash_rejected(self) -> None:
        md.RUNTIME_DIR.mkdir(mode=0o700, exist_ok=True)
        probe = Path(tempfile.mkdtemp(prefix="mig-manifest-", dir=str(md.RUNTIME_DIR)))
        self.addCleanup(shutil.rmtree, probe, True)
        self.addCleanup(md.prune_runtime_root)
        for n in range(1, 26):
            shutil.copyfile(
                md.MIGRATIONS_DIR / f"{n:03d}.sql", probe / f"{n:03d}.sql"
            )
        self.assertEqual(md.load_migration_catalog(probe).target_version, 25)
        original_25 = (probe / "025.sql").read_bytes()
        (probe / "025.sql").write_bytes(original_25 + b"\n-- drift\n")
        with self.assertRaises(md.ManifestError):
            md.load_migration_catalog(probe)
        (probe / "025.sql").write_bytes(original_25)
        original_12 = (probe / "012.sql").read_bytes()
        (probe / "012.sql").unlink()
        with self.assertRaises(md.ManifestError):
            md.load_migration_catalog(probe)
        (probe / "012.sql").write_bytes(original_12)
        (probe / "026.sql").write_text("SELECT 1;\n", encoding="utf-8")
        with self.assertRaises(md.ManifestError):
            md.load_migration_catalog(probe)
        (probe / "026.sql").unlink()
        bad_manifest = probe / "bad-manifest.json"
        manifest = json.loads(md.MANIFEST_PATH.read_text(encoding="utf-8"))
        manifest["migrations"] = manifest["migrations"][:-1]
        bad_manifest.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(md.ManifestError):
            md.load_migration_catalog(probe, bad_manifest)

    def _assert_end_to_end(self, version: int) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        spec = md.create_legacy_fixture(ws, version, catalog)
        self.assertEqual(spec["start_version"], version)
        self.assertEqual(spec["tombstone_seq"], 1)
        self.assertEqual(spec["adaptive_pacing_existing"], None if version == 23 else 1)
        source_before = md._sha256_file(ws.source_path)
        with open_ro(ws.source_path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], version)
            self.assertEqual(
                md._schema_fingerprint(conn), self.fresh_fingerprint(version, catalog)
            )
            assert_explicit_fixture(self, conn, spec, version)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        preflight = md.check_preconditions(ws, catalog)
        expected_steps = [n for n in range(version + 1, 26)]
        self.assertEqual(preflight.steps, expected_steps)
        self.assertGreater(preflight.required_free_bytes, preflight.source_size_bytes)
        meta = md.create_verified_backup(ws, "legacy", catalog)
        verification = md.verify_backup(ws, "legacy", catalog)
        self.assertTrue(verification.ok, verification.errors)
        self.assertEqual(meta["sqlite_user_version"], version)
        self.assertEqual(meta["sha256"], md._sha256_file(ws.backup_root / "legacy" / "backup.sqlite3"))
        self.assertEqual(meta["migration_manifest_sha256"], catalog.manifest_digest)
        backup_before = md._tree_snapshot(ws.backup_root / "legacy")
        migration = md.run_isolated_migration(ws, "legacy", "migrated", catalog)
        self.assertEqual(migration["applied_steps"], expected_steps)
        self.assertEqual(
            migration["applied_step_hashes"],
            [
                {"number": n, "sha256": catalog.step(n).sha256}
                for n in expected_steps
            ],
        )
        self.assertEqual(migration["migration_manifest_sha256"], catalog.manifest_digest)
        self.assertEqual(migration["source_version"], version)
        self.assertEqual(migration["target_version"], 25)
        self.assertTrue(migration["schema_matches_fresh_25"])
        self.assertEqual(migration["integrity_check"], "ok")
        self.assertEqual(migration["foreign_key_check"], "ok")
        self.assertEqual(migration["source_unchanged"], True)
        self.assertEqual(migration["backup_unchanged"], True)
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        target = ws.target_root / "migrated.sqlite3"
        target_before = md._sha256_file(target)
        with open_ro(ws.source_path) as source_conn, open_ro(target) as target_conn:
            self.assertEqual(target_conn.execute("PRAGMA user_version").fetchone()[0], 25)
            self.assertEqual(
                md._schema_fingerprint(target_conn), self.fresh_fingerprint(25, catalog)
            )
            self.assertEqual(target_conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(target_conn.execute("PRAGMA foreign_key_check").fetchall(), [])
            assert_explicit_fixture(self, target_conn, spec, 25)
            tables_equal(self, source_conn, target_conn)
        with open_ro(target) as conn:
            cols = table_columns(conn, "proactive_settings")
            adaptive = [c for c in cols if c[1] == "adaptive_pacing"]
            self.assertEqual(len(adaptive), 1)
            self.assertEqual(adaptive[0][3], 1)  # notnull
            self.assertEqual(adaptive[0][4], "0")  # default literal
            self.assertEqual(
                conn.execute("SELECT adaptive_pacing FROM proactive_settings").fetchone()[0],
                0 if version == 23 else 1,
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM local_auto_followup_plans").fetchone()[0], 0
            )
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM local_auto_followup_items").fetchone()[0], 0
            )
        restored = md.restore_from_backup(
            ws, "legacy", f"legacy-v{version}-restored", catalog
        )
        self.assertEqual(restored["source_version"], version)
        self.assertEqual(restored["sha256"], meta["sha256"])
        self.assertTrue(restored["schema_matches_fresh_old"])
        restored_path = ws.restore_root / f"legacy-v{version}-restored.sqlite3"
        with open_ro(restored_path) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], version)
            self.assertEqual(
                md._schema_fingerprint(conn), self.fresh_fingerprint(version, catalog)
            )
            assert_explicit_fixture(self, conn, spec, version)
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        with self.assertRaises(md.SafetyBoundaryError):
            md.restore_from_backup(ws, "legacy", f"legacy-v{version}-restored", catalog)
        self.assertEqual(md._sha256_file(restored_path), meta["sha256"])
        self.assertEqual(md._sha256_file(target), target_before)
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        for suffix in md.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(target) + suffix))
            self.assertFalse(os.path.lexists(str(restored_path) + suffix))

    def test_v23_to_v25_end_to_end_preserves_data_restores_old(self) -> None:
        self._assert_end_to_end(23)

    def test_v24_to_v25_end_to_end_preserves_data_restores_old(self) -> None:
        self._assert_end_to_end(24)

    def test_v25_rerun_idempotent_and_refuses_overwrite(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        spec = md.create_legacy_fixture(ws, 25, catalog)
        self.assertEqual(spec["adaptive_pacing_existing"], 0)
        source_before = md._sha256_file(ws.source_path)
        preflight = md.check_preconditions(ws, catalog)
        self.assertEqual(preflight.steps, [])
        meta = md.create_verified_backup(ws, "legacy", catalog)
        backup_before = md._tree_snapshot(ws.backup_root / "legacy")
        first = md.run_isolated_migration(ws, "legacy", "migrated-a", catalog)
        self.assertEqual(first["applied_steps"], [])
        self.assertTrue(first["idempotent_noop"])
        self.assertEqual(first["target_sha256"], meta["sha256"])
        target_a = ws.target_root / "migrated-a.sqlite3"
        target_a_before = md._sha256_file(target_a)
        with open_ro(target_a) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 25)
            self.assertEqual(
                md._schema_fingerprint(conn), self.fresh_fingerprint(25, catalog)
            )
            assert_explicit_fixture(self, conn, spec, 25)
        with self.assertRaises(md.SafetyBoundaryError):
            md.run_isolated_migration(ws, "legacy", "migrated-a", catalog)
        self.assertEqual(md._sha256_file(target_a), target_a_before)
        second = md.run_isolated_migration(ws, "legacy", "migrated-b", catalog)
        self.assertEqual(second["applied_steps"], [])
        self.assertEqual(second["target_sha256"], meta["sha256"])
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        self.assertTrue(md.verify_backup(ws, "legacy", catalog).ok)
        restored = md.restore_from_backup(ws, "legacy", "v25-restored", catalog)
        self.assertEqual(restored["source_version"], 25)
        self.assertEqual(restored["sha256"], meta["sha256"])

    def test_future_unsupported_wrong_version_and_incompatible_rejected(self) -> None:
        catalog = md.load_migration_catalog()
        # future version
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 25, catalog)
        conn = sqlite3.connect(ws.source_path)
        conn.execute("PRAGMA user_version=26")
        conn.commit()
        conn.close()
        future_sha = md._sha256_file(ws.source_path)
        with self.assertRaises(md.UnsupportedVersionError):
            md.check_preconditions(ws, catalog)
        self.assertEqual(md._sha256_file(ws.source_path), future_sha)
        self.assertEqual(list(ws.backup_root.iterdir()), [])
        self.assertEqual(list(ws.target_root.iterdir()), [])
        # too old / unsupported
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 23, catalog)
        conn = sqlite3.connect(ws.source_path)
        conn.execute("PRAGMA user_version=22")
        conn.commit()
        conn.close()
        with self.assertRaises(md.UnsupportedVersionError):
            md.check_preconditions(ws, catalog)
        # v24 schema claiming v25
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        conn = sqlite3.connect(ws.source_path)
        conn.execute("PRAGMA user_version=25")
        conn.commit()
        conn.close()
        with self.assertRaises(md.IncompatibleSchemaError):
            md.check_preconditions(ws, catalog)
        # v25 schema with extra incompatible object
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 25, catalog)
        conn = sqlite3.connect(ws.source_path)
        conn.execute("CREATE TABLE injected_incompatible(x INTEGER)")
        conn.commit()
        conn.close()
        with self.assertRaises(md.IncompatibleSchemaError):
            md.check_preconditions(ws, catalog)
        # missing backup must be refused before any target work
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        source_sha = md._sha256_file(ws.source_path)
        with self.assertRaises(md.BackupVerificationError):
            md.run_isolated_migration(ws, "missing-backup", "no-backup", catalog)
        self.assertFalse(os.path.lexists(ws.target_root / "no-backup.sqlite3"))
        self.assertEqual(list(ws.work_root.iterdir()), [])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

    def test_space_check_rejects_before_backup_or_target(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        source_sha = md._sha256_file(ws.source_path)
        with self.assertRaises(md.DiskSpaceError):
            md.check_preconditions(ws, catalog, free_bytes_fn=lambda _p: 0)
        self.assertEqual(list(ws.backup_root.iterdir()), [])
        self.assertEqual(list(ws.target_root.iterdir()), [])
        self.assertEqual(list(ws.work_root.iterdir()), [])
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)

    def test_migration_sql_failure_rolls_back_step_and_recovers(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 23, catalog)
        md.check_preconditions(ws, catalog)
        meta = md.create_verified_backup(ws, "legacy", catalog)
        source_before = md._sha256_file(ws.source_path)
        backup_before = md._tree_snapshot(ws.backup_root / "legacy")
        bad_sql = (
            catalog.step(25).sql
            + "\nCREATE TABLE rollback_probe_marker(x INTEGER);\n"
            + "SELECT * FROM injected_missing_table;\n"
        )
        # Direct per-step rollback probe inside isolated work copy.
        probe = ws.work_root / "rollback-probe.sqlite3"
        shutil.copyfile(ws.backup_root / "legacy" / "backup.sqlite3", probe)
        conn = sqlite3.connect(probe, isolation_level=None)
        try:
            with self.assertRaises(md.MigrationExecutionError):
                md.apply_migration_chain(
                    conn, catalog, sql_overrides={25: bad_sql}
                )
        finally:
            conn.close()
        with open_ro(probe) as conn:
            self.assertEqual(conn.execute("PRAGMA user_version").fetchone()[0], 24)
            self.assertIsNone(
                conn.execute(
                    "SELECT name FROM sqlite_schema WHERE name='rollback_probe_marker'"
                ).fetchone()
            )
            self.assertEqual(
                md._schema_fingerprint(conn), self.fresh_fingerprint(24, catalog)
            )
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
            self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        with self.assertRaises(md.MigrationExecutionError):
            md.run_isolated_migration(
                ws,
                "legacy",
                "failed-target",
                catalog,
                sql_overrides={25: bad_sql},
            )
        self.assertFalse(os.path.lexists(ws.target_root / "failed-target.sqlite3"))
        self.assertEqual(list(ws.work_root.glob(md.STAGING_PREFIX + "*")), [])
        self.assertEqual(list(ws.target_root.glob(md.STAGING_PREFIX + "*")), [])
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        restored = md.restore_from_backup(ws, "legacy", "recovered-v23", catalog)
        self.assertEqual(restored["source_version"], 23)
        self.assertEqual(restored["sha256"], meta["sha256"])
        retry = md.run_isolated_migration(ws, "legacy", "retried", catalog)
        self.assertEqual(retry["applied_steps"], [24, 25])
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)

    def test_deterministic_migration_interruption_then_cleanup_retry(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        md.check_preconditions(ws, catalog)
        meta = md.create_verified_backup(ws, "legacy", catalog)
        source_before = md._sha256_file(ws.source_path)
        backup_before = md._tree_snapshot(ws.backup_root / "legacy")
        child_code = (
            "import os, sys\n"
            "sys.dont_write_bytecode = True\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "import migration_drill as m\n"
            "ws = m.Workspace.open(sys.argv[2])\n"
            "catalog = m.load_migration_catalog()\n"
            "def hook(version, phase):\n"
            "    if version == 25 and phase == 'before_commit':\n"
            "        os._exit(m.MIGRATION_INTERRUPT_EXIT_CODE)\n"
            "m.run_isolated_migration(ws, sys.argv[3], sys.argv[4], catalog, step_hook=hook)\n"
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
                "legacy",
                "interrupted-target",
            ],
            capture_output=True,
            text=True,
            timeout=md.CHILD_TIMEOUT_SECONDS,
            env=env,
        )
        self.assertEqual(proc.returncode, md.MIGRATION_INTERRUPT_EXIT_CODE, proc.stderr)
        self.assertFalse(
            os.path.lexists(ws.target_root / "interrupted-target.sqlite3")
        )
        residue = list(ws.work_root.glob(md.STAGING_PREFIX + "*"))
        self.assertEqual(len(residue), 1)
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        self.assertTrue(md.verify_backup(ws, "legacy", catalog).ok)
        reopened = md.Workspace.open(ws.root)
        removed_1 = reopened.cleanup_staging()
        removed_2 = reopened.cleanup_staging()
        self.assertEqual(len(removed_1), 1)
        self.assertEqual(removed_2, [])
        self.assertEqual(list(ws.work_root.glob(md.STAGING_PREFIX + "*")), [])
        restored = md.restore_from_backup(reopened, "legacy", "recovered-v24", catalog)
        self.assertEqual(restored["source_version"], 24)
        self.assertEqual(restored["sha256"], meta["sha256"])
        retry = md.run_isolated_migration(reopened, "legacy", "retried", catalog)
        self.assertEqual(retry["applied_steps"], [25])
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)

    def test_tampered_backup_corrupted_copy_and_corrupted_source_rejected(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        md.check_preconditions(ws, catalog)
        md.create_verified_backup(ws, "legacy", catalog)
        source_before = md._sha256_file(ws.source_path)
        backup_db = ws.backup_root / "legacy" / "backup.sqlite3"
        raw = bytearray(backup_db.read_bytes())
        raw[len(raw) // 2] ^= 0x01
        backup_db.write_bytes(bytes(raw))
        tampered_sha = md._sha256_file(backup_db)
        check = md.verify_backup(ws, "legacy", catalog)
        self.assertFalse(check.ok)
        self.assertTrue(check.errors)
        with self.assertRaises(md.BackupVerificationError):
            md.restore_from_backup(ws, "legacy", "from-tampered", catalog)
        with self.assertRaises(md.BackupVerificationError):
            md.run_isolated_migration(ws, "legacy", "tampered-target", catalog)
        self.assertFalse(os.path.lexists(ws.restore_root / "from-tampered.sqlite3"))
        self.assertFalse(os.path.lexists(ws.target_root / "tampered-target.sqlite3"))
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._sha256_file(backup_db), tampered_sha)
        self.assertEqual(list(ws.work_root.iterdir()), [])
        # Corrupt isolated post-migration copy before validation/publish.
        ws2 = self.new_ws()
        md.create_legacy_fixture(ws2, 24, catalog)
        md.create_verified_backup(ws2, "legacy", catalog)
        source2_before = md._sha256_file(ws2.source_path)
        backup2_before = md._tree_snapshot(ws2.backup_root / "legacy")

        def corrupt_copy(path: Path) -> None:
            size = path.stat().st_size
            with open(path, "r+b") as handle:
                handle.seek(4096)
                handle.write(b"\xa5" * min(2048, size - 4096))
                handle.flush()
                os.fsync(handle.fileno())

        with self.assertRaises(md.MigrationDrillError):
            md.run_isolated_migration(
                ws2, "legacy", "corrupt-copy", catalog, after_migration_hook=corrupt_copy
            )
        self.assertFalse(os.path.lexists(ws2.target_root / "corrupt-copy.sqlite3"))
        self.assertEqual(list(ws2.work_root.glob(md.STAGING_PREFIX + "*")), [])
        self.assertEqual(md._sha256_file(ws2.source_path), source2_before)
        self.assertEqual(md._tree_snapshot(ws2.backup_root / "legacy"), backup2_before)
        # Corrupt source copy must be rejected before backup/target.
        ws3 = self.new_ws()
        md.create_legacy_fixture(ws3, 24, catalog)
        size = ws3.source_path.stat().st_size
        with open(ws3.source_path, "r+b") as handle:
            handle.seek(4096)
            handle.write(b"\xa5" * min(2048, size - 4096))
            handle.flush()
            os.fsync(handle.fileno())
        corrupted_sha = md._sha256_file(ws3.source_path)
        with self.assertRaises((md.DatabaseVerificationError, md.IncompatibleSchemaError)):
            md.check_preconditions(ws3, catalog)
        self.assertEqual(md._sha256_file(ws3.source_path), corrupted_sha)
        self.assertEqual(list(ws3.backup_root.iterdir()), [])
        self.assertEqual(list(ws3.target_root.iterdir()), [])

    def test_data_and_watermark_regression_blocked_before_publish(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        md.create_verified_backup(ws, "legacy", catalog)
        source_before = md._sha256_file(ws.source_path)
        backup_before = md._tree_snapshot(ws.backup_root / "legacy")

        def regress_data(path: Path) -> None:
            conn = sqlite3.connect(path)
            try:
                conn.execute(
                    "UPDATE conversation_history SET content='TAMPERED' WHERE seq=1"
                )
                conn.commit()
            finally:
                conn.close()

        def regress_watermark(path: Path) -> None:
            conn = sqlite3.connect(path)
            try:
                conn.execute("UPDATE proactive_settings SET version=4")
                conn.execute("DELETE FROM memory_suppressed_sources")
                conn.execute("DELETE FROM memory_tombstones")
                conn.commit()
            finally:
                conn.close()

        for hook, target_name in (
            (regress_data, "data-regression"),
            (regress_watermark, "watermark-regression"),
        ):
            with self.subTest(hook=hook.__name__):
                with self.assertRaises(md.MigrationDrillError):
                    md.run_isolated_migration(
                        ws,
                        "legacy",
                        target_name,
                        catalog,
                        after_migration_hook=hook,
                    )
                self.assertFalse(
                    os.path.lexists(ws.target_root / f"{target_name}.sqlite3")
                )
                self.assertEqual(list(ws.work_root.glob(md.STAGING_PREFIX + "*")), [])
                self.assertEqual(list(ws.target_root.glob(md.STAGING_PREFIX + "*")), [])
                self.assertEqual(md._sha256_file(ws.source_path), source_before)
                self.assertEqual(
                    md._tree_snapshot(ws.backup_root / "legacy"), backup_before
                )

    def test_no_overwrite_existing_backup_target_restore_and_sidecars(self) -> None:
        catalog = md.load_migration_catalog()
        ws = self.new_ws()
        md.create_legacy_fixture(ws, 24, catalog)
        md.check_preconditions(ws, catalog)
        md.create_verified_backup(ws, "legacy", catalog)
        source_before = md._sha256_file(ws.source_path)
        backup_before = md._tree_snapshot(ws.backup_root / "legacy")
        with self.assertRaises(md.SafetyBoundaryError):
            md.create_verified_backup(ws, "legacy", catalog)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        taken = ws.backup_root / "taken"
        taken.mkdir()
        (taken / "sentinel").write_bytes(b"KEEP")
        with self.assertRaises(md.SafetyBoundaryError):
            md.create_verified_backup(ws, "taken", catalog)
        self.assertEqual((taken / "sentinel").read_bytes(), b"KEEP")
        occupied_target = ws.target_root / "occupied.sqlite3"
        occupied_target.write_bytes(b"OLD-TARGET")
        with self.assertRaises(md.SafetyBoundaryError):
            md.run_isolated_migration(ws, "legacy", "occupied", catalog)
        self.assertEqual(occupied_target.read_bytes(), b"OLD-TARGET")
        occupied_restore = ws.restore_root / "occupied.sqlite3"
        occupied_restore.write_bytes(b"OLD-RESTORE")
        with self.assertRaises(md.SafetyBoundaryError):
            md.restore_from_backup(ws, "legacy", "occupied", catalog)
        self.assertEqual(occupied_restore.read_bytes(), b"OLD-RESTORE")
        sidecar_target = ws.target_root / "sidecar.sqlite3"
        sidecar = Path(str(sidecar_target) + "-wal")
        sidecar.write_bytes(b"STALE")
        with self.assertRaises(md.SafetyBoundaryError):
            md.run_isolated_migration(ws, "legacy", "sidecar", catalog)
        self.assertFalse(os.path.lexists(sidecar_target))
        self.assertEqual(sidecar.read_bytes(), b"STALE")
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.backup_root / "legacy"), backup_before)
        self.assertEqual(list(ws.work_root.iterdir()), [])
        self.assertEqual(list(ws.target_root.glob(md.STAGING_PREFIX + "*")), [])
        self.assertEqual(list(ws.restore_root.glob(md.STAGING_PREFIX + "*")), [])
        self.assertTrue(md.verify_backup(ws, "legacy", catalog).ok)
        fresh = md.run_isolated_migration(ws, "legacy", "fresh", catalog)
        self.assertEqual(fresh["applied_steps"], [25])
        restored = md.restore_from_backup(ws, "legacy", "fresh-old", catalog)
        self.assertEqual(restored["source_version"], 24)
        self.assertEqual(md._sha256_file(ws.source_path), source_before)

    def test_cleanup_staging_is_scoped_and_idempotent(self) -> None:
        ws1 = self.new_ws()
        ws2 = self.new_ws()
        md.create_legacy_fixture(ws1, 24, md.load_migration_catalog())
        stale = ws1.work_root / (md.STAGING_PREFIX + "migration-stale")
        stale.mkdir()
        (stale / "working.sqlite3").write_bytes(b"STALE")
        stale_target = ws1.target_root / (md.STAGING_PREFIX + "target-stale")
        stale_target.write_bytes(b"STALE-T")
        published = ws1.target_root / "published.sqlite3"
        published.write_bytes(b"KEEP-PUBLISHED")
        sibling = ws2.work_root / (md.STAGING_PREFIX + "migration-sibling")
        sibling.mkdir()
        (sibling / "working.sqlite3").write_bytes(b"SIBLING")
        ws2_source = ws2.work_root / "unrelated.txt"
        ws2_source.write_bytes(b"UNRELATED")
        removed_1 = ws1.cleanup_staging()
        self.assertEqual(
            sorted(removed_1),
            sorted(
                [
                    str(stale.relative_to(ws1.root)),
                    str(stale_target.relative_to(ws1.root)),
                ]
            ),
        )
        self.assertFalse(stale.exists())
        self.assertFalse(stale_target.exists())
        self.assertEqual(published.read_bytes(), b"KEEP-PUBLISHED")
        self.assertTrue((sibling / "working.sqlite3").exists())
        self.assertTrue(ws2_source.exists())
        self.assertFalse(any(ws2.work_root.glob(md.STAGING_PREFIX + "*stale*")))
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
        self.assertEqual(report["format"], md.REPORT_FORMAT)
        self.assertIs(report["synthetic_only"], True)
        self.assertIs(report["sql_layer_only"], True)
        self.assertEqual(
            set(report["scenarios"]),
            {
                "v23_to_25",
                "v24_to_25",
                "v25_idempotent",
                "sql_failure_rollback_recover",
                "deterministic_interruption_recover",
                "rejections",
            },
        )
        for name, detail in report["scenarios"].items():
            self.assertTrue(detail["passed"], f"{name}: {detail}")
        self.assertEqual(report["scenarios"]["v23_to_25"]["applied_steps"], [24, 25])
        self.assertEqual(report["scenarios"]["v24_to_25"]["applied_steps"], [25])
        catalog = md.load_migration_catalog()
        self.assertEqual(
            report["scenarios"]["v24_to_25"]["applied_step_hashes"],
            [{"number": 25, "sha256": catalog.step(25).sha256}],
        )
        self.assertEqual(
            report["scenarios"]["v23_to_25"]["migration_manifest_sha256"],
            catalog.manifest_digest,
        )
        self.assertEqual(report["scenarios"]["v24_to_25"]["adaptive_pacing"], 1)
        self.assertEqual(report["scenarios"]["v23_to_25"]["adaptive_pacing"], 0)
        if md.RUNTIME_DIR.exists():
            self.assertEqual(list(md.RUNTIME_DIR.glob(md.WORKSPACE_PREFIX + "*")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
