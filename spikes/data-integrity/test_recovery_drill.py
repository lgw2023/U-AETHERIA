#!/usr/bin/env python3
"""D05 删除/撤权传播与旧备份防复活、D06 恢复故障注入测试。"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import unittest
from pathlib import Path

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import migration_drill as md  # noqa: E402
import recovery_drill as rec  # noqa: E402
import lifecycle_drill as lc  # noqa: E402


SCOPE_B_TABLES = (
    "sources",
    "evidences",
    "memories",
    "memory_evidences",
    "search_docs",
    "summaries",
    "context_items",
    "queue_items",
    "device_cache",
    "permission_grants",
    "pairings",
)
LEDGER_TABLES = ("tombstones", "revocations", "operations")


def _scope_digest(conn: sqlite3.Connection, scope: tuple[str, str]) -> str:
    digest = hashlib.sha256()
    for table in SCOPE_B_TABLES:
        columns = sorted(
            row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')
        )
        quoted = ",".join(f'"{col}"' for col in columns)
        rows = conn.execute(
            f'SELECT {quoted} FROM "{table}" WHERE owner_id=? AND character_id=?',
            scope,
        ).fetchall()
        encoded = sorted(
            json.dumps(
                [md._encode_sql_value(value) for value in row],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for row in rows
        )
        digest.update(json.dumps([table, columns], ensure_ascii=False).encode())
        for row in encoded:
            digest.update(row.encode("utf-8"))
    return digest.hexdigest()


def _scope_business_digest(conn: sqlite3.Connection, scope: tuple[str, str]) -> str:
    digest = hashlib.sha256()
    for table in rec.BUSINESS_TABLES:
        columns = sorted(
            row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')
        )
        quoted = ",".join(f'"{col}"' for col in columns)
        rows = conn.execute(
            f'SELECT {quoted} FROM "{table}" WHERE owner_id=? AND character_id=?',
            scope,
        ).fetchall()
        encoded = sorted(
            json.dumps(
                [md._encode_sql_value(value) for value in row],
                ensure_ascii=False,
                separators=(",", ":"),
            )
            for row in rows
        )
        digest.update(json.dumps([table, columns], ensure_ascii=False).encode())
        for row in encoded:
            digest.update(row.encode("utf-8"))
    return digest.hexdigest()


def _expected_isolation_rows() -> set[tuple[str, ...]]:
    a, b = rec.SCOPE_A, rec.SCOPE_B
    rows: list[tuple[str, ...]] = []
    for scope, grant_id in (
        (a, "grant-unrelated"),
        (b, "grant-main"),
        (b, "grant-old"),
        (b, "grant-unrelated"),
    ):
        rows.append((*scope, "grant", grant_id, "removed", "requires_reauthorization"))
    for scope, pairing_id in (
        (a, "pair-unrelated"),
        (b, "pair-main"),
        (b, "pair-unrelated"),
    ):
        rows.append((*scope, "pairing", pairing_id, "removed", "requires_reauthorization"))
    for scope, item_id in (
        (a, "device-b/cache-device-b"),
        (b, "device-a/cache-direct"),
        (b, "device-a/cache-shared"),
        (b, "device-a/cache-source"),
        (b, "device-b/cache-device-b"),
    ):
        rows.append(
            (*scope, "device_cache", item_id, "unavailable", "no_active_pairing")
        )
    for scope, item_id in (
        (a, "queue-unrelated-b"),
        (b, "queue-direct"),
        (b, "queue-shared"),
        (b, "queue-source"),
        (b, "queue-unrelated-a"),
        (b, "queue-unrelated-b"),
    ):
        rows.append((*scope, "queue", item_id, "unavailable", "no_active_pairing"))
    return set(rows)


def _ledger_has_sentinel(conn: sqlite3.Connection) -> bool:
    for table in LEDGER_TABLES + ("recovery_receipts", "recovery_isolation"):
        exists = conn.execute(
            "SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)
        ).fetchone()
        if not exists:
            continue
        columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]
        if any(col in {"content", "text", "payload", "body"} for col in columns):
            return True
        quoted = ",".join(f'"{col}"' for col in columns)
        for row in conn.execute(f'SELECT {quoted} FROM "{table}"'):
            for value in row:
                if isinstance(value, str) and any(
                    sentinel in value for sentinel in rec.CONTENT_SENTINELS
                ):
                    return True
    return False


class RecoveryDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = lc.Workspace.create()
        self.addCleanup(self._cleanup_ws, ws)
        rec.initialize_recovery_fixture(ws)
        return ws

    @staticmethod
    def _cleanup_ws(ws: lc.Workspace) -> None:
        if os.path.lexists(ws.root):
            lc.Workspace.cleanup(ws)

    def test_d05_propagation_multi_hop_scope_isolation_and_idempotency(self) -> None:
        ws = self.make_ws()
        result = rec.verify_propagation_state(ws)
        prop = result["propagation"]
        self.assertTrue(prop["deleted_content_logically_absent"])
        self.assertTrue(prop["deleted_derived_content_logically_absent"])
        self.assertTrue(prop["unrelated_business_preserved"])
        self.assertTrue(prop["other_scope_business_preserved"])
        self.assertTrue(prop["minimal_tombstone_ledger_tables"])
        self.assertEqual(prop["active_grants"], rec.EXPECTED_AUTHORITY_ACTIVE_GRANTS)
        self.assertEqual(
            prop["active_pairings"], rec.EXPECTED_AUTHORITY_ACTIVE_PAIRINGS
        )
        self.assertEqual(
            prop["pending_queues"], rec.EXPECTED_AUTHORITY_PENDING_QUEUES
        )
        self.assertEqual(prop["valid_caches"], rec.EXPECTED_AUTHORITY_VALID_CACHES)
        self.assertEqual(prop["active_search_docs"]["A"], ["doc-unrelated"])
        self.assertEqual(
            prop["active_search_docs"]["B"],
            ["doc-direct", "doc-shared", "doc-unrelated"],
        )
        self.assertEqual(prop["active_memory_linked_to_deleted_source"], 0)
        self.assertEqual(prop["active_derived_for_inactive_memory"], 0)
        self.assertEqual(prop["pending_queue_for_inactive_target"], 0)
        self.assertEqual(prop["invalidated_rows_with_content"], 0)
        self.assertTrue(result["old_snapshot_had_deleted_content"])
        self.assertTrue(result["tombstones_minimal_no_content_columns"])
        self.assertFalse(result["real_activation"])
        self.assertFalse(result["physical_erase_promised"])
        self.assertEqual(result["scope_a_tombstones"], ["src-hist-deleted", "src-main"])
        self.assertEqual(
            result["scope_a_revocations"],
            [["grant", "grant-main"], ["grant", "grant-old"], ["pairing", "pair-main"]],
        )
        self.assertEqual(result["scope_watermarks"], {"A": [1700000000200, 1700000000300], "B": [0, 0]})

        # old snapshot really contains old content and had active/paired items
        with rec.self_check_snapshot(ws) as snap:
            old_source = snap.execute(
                "SELECT content FROM sources WHERE owner_id=? AND character_id=? AND source_id='src-main'",
                rec.SCOPE_A,
            ).fetchone()[0]
            self.assertIn(rec.SENTINEL_DELETED, old_source)
            old_memory = snap.execute(
                "SELECT content FROM memories WHERE owner_id=? AND character_id=? AND memory_id='mem-shared'",
                rec.SCOPE_A,
            ).fetchone()[0]
            self.assertIn(rec.SENTINEL_DERIVED, old_memory)
            self.assertEqual(
                snap.execute(
                    "SELECT state FROM permission_grants WHERE owner_id=? AND character_id=? AND grant_id='grant-main'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "active",
            )
            self.assertEqual(
                snap.execute(
                    "SELECT state FROM pairings WHERE owner_id=? AND character_id=? AND pairing_id='pair-main'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "paired",
            )
            snap_b = _scope_digest(snap, rec.SCOPE_B)

        authority_sha = md._sha256_file(ws.source_path)
        conn = md._connect_ro(ws.source_path)
        try:
            logical_before = lc._logical_snapshot(conn)
            self.assertEqual(_scope_digest(conn, rec.SCOPE_B), snap_b)
            self.assertFalse(_ledger_has_sentinel(conn))
            # shared multi-source memory invalidated even though secondary source/evidence stay active
            self.assertEqual(
                conn.execute(
                    "SELECT state,content FROM memories WHERE owner_id=? AND character_id=? AND memory_id='mem-shared'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("invalidated", None),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state FROM evidences WHERE owner_id=? AND character_id=? AND evidence_id='ev-secondary'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "active",
            )
            # same IDs in other scope stay active
            self.assertEqual(
                conn.execute(
                    "SELECT state,content FROM sources WHERE owner_id=? AND character_id=? AND source_id='src-main'",
                    rec.SCOPE_B,
                ).fetchone()[0],
                "active",
            )
            self.assertIn(
                rec.SENTINEL_OTHER_SCOPE,
                conn.execute(
                    "SELECT content FROM sources WHERE owner_id=? AND character_id=? AND source_id='src-main'",
                    rec.SCOPE_B,
                ).fetchone()[0],
            )
            # authority preserves unrelated grants/pairings/cache/queue after propagation
            self.assertEqual(
                conn.execute(
                    "SELECT state FROM permission_grants WHERE owner_id=? AND character_id=? AND grant_id='grant-unrelated'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "active",
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state FROM pairings WHERE owner_id=? AND character_id=? AND pairing_id='pair-unrelated'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "paired",
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state FROM queue_items WHERE owner_id=? AND character_id=? AND queue_id='queue-unrelated-b'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "pending",
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state FROM device_cache WHERE owner_id=? AND character_id=? AND device_id='device-b' AND cache_key='cache-device-b'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "valid",
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM permission_grants WHERE owner_id=? AND character_id=? AND state='active'",
                    rec.SCOPE_B,
                ).fetchone()[0],
                3,
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM pairings WHERE owner_id=? AND character_id=? AND state='paired'",
                    rec.SCOPE_B,
                ).fetchone()[0],
                2,
            )
        finally:
            conn.close()

        # identical duplicate operations are idempotent
        conn = rec._connect_rw(ws.source_path)
        try:
            for op in rec.CURRENT_EVENTS:
                outcome = rec.apply_operation(conn, dict(op))
                self.assertEqual(outcome["result"], "duplicate_noop")
            self.assertEqual(lc._logical_snapshot(conn), logical_before)
            conflict = dict(rec.CURRENT_EVENTS[0])
            conflict["target_id"] = "src-secondary"
            with self.assertRaises(rec.OperationConflictError):
                rec.apply_operation(conn, conflict)
            self.assertEqual(lc._logical_snapshot(conn), logical_before)
        finally:
            conn.close()
        self.assertEqual(md._sha256_file(ws.source_path), authority_sha)
        # repeated verification still passes
        rec.verify_propagation_state(ws)

    def test_d05_per_record_overlay_same_max_and_restore_blocks_resurrection(self) -> None:
        ws = self.make_ws()
        source_before = md._sha256_file(ws.source_path)
        work_before = md._tree_snapshot(ws.work_root)
        authority_state = rec._validate_authority(ws)
        self.assertEqual(
            authority_state["tombstones"][(*rec.SCOPE_A, "source", "src-main")]["deleted_at"],
            1700000000200,
        )
        self.assertEqual(
            authority_state["revocations"][(*rec.SCOPE_A, "grant", "grant-main")]["revoked_at"],
            1700000000200,
        )
        self.assertEqual(
            authority_state["revocations"][(*rec.SCOPE_A, "pairing", "pair-main")]["permission_version"],
            3,
        )
        self.assertEqual(
            authority_state["revocations"][(*rec.SCOPE_A, "pairing", "pair-main")]["record_version"],
            5,
        )
        with rec.self_check_snapshot(ws) as snap:
            snap_business_digest = _scope_business_digest(snap, rec.SCOPE_B)
            self.assertEqual(
                snap.execute(
                    "SELECT state FROM permission_grants WHERE owner_id=? AND character_id=? AND grant_id='grant-unrelated'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "active",
            )
            self.assertEqual(
                snap.execute(
                    "SELECT state FROM pairings WHERE owner_id=? AND character_id=? AND pairing_id='pair-unrelated'",
                    rec.SCOPE_A,
                ).fetchone()[0],
                "paired",
            )
            self.assertEqual(
                snap.execute(
                    "SELECT COUNT(*) FROM permission_grants WHERE owner_id=? AND character_id=? AND state='active'",
                    rec.SCOPE_B,
                ).fetchone()[0],
                3,
            )
        summary = rec.recover_snapshot(ws, "recovered")
        self.assertTrue(summary["per_record_overlay"])
        self.assertTrue(summary["authorization_isolation_applied"])
        self.assertEqual(
            summary["isolation_policy"],
            "remove_all_active_authorizations_and_pairings_requires_reauthorization",
        )
        self.assertTrue(summary["recovered_matches_expected_state"])
        self.assertTrue(summary["ledger_matches_authority"])
        self.assertTrue(summary["business_tables_match_authority"])
        self.assertTrue(summary["authorization_isolation_matches_expected"])
        self.assertTrue(summary["deleted_content_not_resurrected"])
        self.assertTrue(summary["derived_content_not_resurrected"])
        self.assertTrue(summary["historical_authorization_not_reactivated"])
        self.assertTrue(summary["unpaired_caches_and_queues_unavailable"])
        self.assertTrue(summary["unrelated_business_preserved"])
        self.assertTrue(summary["other_scope_business_preserved"])
        self.assertEqual(summary["active_search_docs"]["A"], ["doc-unrelated"])
        self.assertEqual(
            summary["recovered_active_grants"], {"A": [], "B": []}
        )
        self.assertEqual(
            summary["recovered_active_pairings"], {"A": [], "B": []}
        )
        self.assertEqual(
            summary["recovered_pending_queues"], {"A": [], "B": []}
        )
        self.assertEqual(summary["recovered_valid_caches"], {"A": [], "B": []})
        self.assertEqual(summary["isolation_items"], 18)
        self.assertEqual(
            summary["isolation_breakdown"],
            {
                "grants_removed": 4,
                "pairings_removed": 3,
                "caches_made_unavailable": 5,
                "queues_cancelled": 6,
            },
        )
        self.assertEqual(
            summary["revoked_grants_preserved"],
            {"A": [["grant-main", 2], ["grant-old", 1]], "B": []},
        )
        self.assertEqual(
            summary["revoked_pairings_preserved"],
            {"A": [["pair-main", 5]], "B": []},
        )
        self.assertEqual(summary["recovery_receipts"], 5)
        self.assertEqual(summary["tombstones"], 2)
        self.assertEqual(summary["revocations"], 3)
        self.assertFalse(summary["real_activation"])
        self.assertFalse(summary["physical_erase_promised"])
        self.assertNotIn("logical_matches_authority", summary)
        self.assertEqual(md._sha256_file(ws.source_path), source_before)
        self.assertEqual(md._tree_snapshot(ws.work_root), work_before)

        verified = rec.verify_recovered_target(ws, "recovered")
        self.assertTrue(verified["recovered_matches_expected_state"])
        self.assertTrue(verified["ledger_matches_authority"])
        self.assertTrue(verified["business_tables_match_authority"])
        self.assertTrue(verified["authorization_isolation_matches_expected"])
        self.assertEqual(verified["recovered_active_grants"], {"A": [], "B": []})
        self.assertEqual(verified["recovered_active_pairings"], {"A": [], "B": []})
        self.assertEqual(verified["isolation_items"], 18)
        self.assertTrue(verified["historical_authorization_not_reactivated"])
        self.assertTrue(verified["unpaired_caches_and_queues_unavailable"])
        self.assertEqual(
            verified["revoked_grants_preserved"],
            {"A": [["grant-main", 2], ["grant-old", 1]], "B": []},
        )
        self.assertEqual(
            verified["revoked_pairings_preserved"],
            {"A": [["pair-main", 5]], "B": []},
        )
        self.assertEqual(verified["target_nlink"], 1)
        self.assertTrue(verified["semantic"]["deleted_content_logically_absent"])
        self.assertTrue(verified["semantic"]["deleted_derived_content_logically_absent"])
        conn = md._connect_ro(rec.target_path(ws, "recovered"))
        try:
            self.assertEqual(
                conn.execute("PRAGMA user_version").fetchone()[0], 2
            )
            self.assertFalse(_ledger_has_sentinel(conn))
            self.assertEqual(
                _scope_business_digest(conn, rec.SCOPE_B), snap_business_digest
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state,content FROM sources "
                    "WHERE owner_id=? AND character_id=? AND source_id='src-main'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("deleted", None),
            )
            self.assertIn(
                rec.SENTINEL_UNRELATED,
                conn.execute(
                    "SELECT content FROM sources "
                    "WHERE owner_id=? AND character_id=? AND source_id='src-unrelated' "
                    "AND state='active'",
                    rec.SCOPE_A,
                ).fetchone()[0],
            )
            self.assertIn(
                rec.SENTINEL_OTHER_SCOPE,
                conn.execute(
                    "SELECT content FROM memories "
                    "WHERE owner_id=? AND character_id=? AND memory_id='mem-unrelated' "
                    "AND state='active'",
                    rec.SCOPE_B,
                ).fetchone()[0],
            )
            for scope in (rec.SCOPE_A, rec.SCOPE_B):
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM permission_grants "
                        "WHERE owner_id=? AND character_id=? AND state='active'",
                        scope,
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM pairings "
                        "WHERE owner_id=? AND character_id=? AND state='paired'",
                        scope,
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM queue_items "
                        "WHERE owner_id=? AND character_id=? AND state='pending'",
                        scope,
                    ).fetchone()[0],
                    0,
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*) FROM device_cache "
                        "WHERE owner_id=? AND character_id=? AND state='valid'",
                        scope,
                    ).fetchone()[0],
                    0,
                )
            self.assertEqual(
                {row[0]: (row[1], row[2]) for row in conn.execute(
                    "SELECT grant_id,state,version FROM permission_grants WHERE owner_id=? AND character_id=?",
                    rec.SCOPE_A,
                )},
                {
                    "grant-main": ("revoked", 2),
                    "grant-old": ("revoked", 1),
                },
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM permission_grants WHERE owner_id=? AND character_id=?",
                    rec.SCOPE_B,
                ).fetchone()[0],
                0,
            )
            self.assertEqual(
                {row[0]: (row[1], row[2]) for row in conn.execute(
                    "SELECT pairing_id,state,version FROM pairings WHERE owner_id=? AND character_id=?",
                    rec.SCOPE_A,
                )},
                {"pair-main": ("revoked", 5)},
            )
            self.assertEqual(
                conn.execute(
                    "SELECT COUNT(*) FROM pairings WHERE owner_id=? AND character_id=?",
                    rec.SCOPE_B,
                ).fetchone()[0],
                0,
            )
            for scope in (rec.SCOPE_A, rec.SCOPE_B):
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*), MIN(state), MAX(state), "
                        "COUNT(content), MIN(version), MAX(version) FROM device_cache "
                        "WHERE owner_id=? AND character_id=?",
                        scope,
                    ).fetchone(),
                    (4, "invalidated", "invalidated", 0, 2, 2),
                )
                self.assertEqual(
                    conn.execute(
                        "SELECT COUNT(*), MIN(state), MAX(state), "
                        "MIN(version), MAX(version) FROM queue_items "
                        "WHERE owner_id=? AND character_id=?",
                        scope,
                    ).fetchone(),
                    (5, "cancelled", "cancelled", 2, 2),
                )
            self.assertEqual(
                conn.execute(
                    "SELECT state,content FROM memories WHERE owner_id=? AND character_id=? AND memory_id='mem-shared'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("invalidated", None),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state,version FROM queue_items WHERE owner_id=? AND character_id=? AND queue_id='queue-unrelated-a'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("cancelled", 2),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state,version FROM queue_items WHERE owner_id=? AND character_id=? AND queue_id='queue-unrelated-b'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("cancelled", 2),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state,content FROM device_cache WHERE owner_id=? AND character_id=? AND cache_key='cache-direct'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("invalidated", None),
            )
            self.assertEqual(
                conn.execute(
                    "SELECT state,content,version FROM device_cache WHERE owner_id=? AND character_id=? AND cache_key='cache-device-b'",
                    rec.SCOPE_A,
                ).fetchone(),
                ("invalidated", None, 2),
            )
            self.assertIn(
                rec.SENTINEL_OTHER_SCOPE,
                conn.execute(
                    "SELECT content FROM sources WHERE owner_id=? AND character_id=? AND source_id='src-main'",
                    rec.SCOPE_B,
                ).fetchone()[0],
            )
            isolation_rows = set(
                conn.execute(
                    "SELECT owner_id,character_id,item_type,item_id,action,reason "
                    "FROM recovery_isolation"
                ).fetchall()
            )
            self.assertEqual(isolation_rows, _expected_isolation_rows())
            self.assertEqual(len(isolation_rows), 18)
            target_ops, target_tombs, target_revs = rec._ledger_rows(conn)
            self.assertEqual(target_ops, authority_state["operations"])
            self.assertEqual(target_tombs, authority_state["tombstones"])
            self.assertEqual(target_revs, authority_state["revocations"])
            self.assertEqual(len(target_revs), 3)
            self.assertFalse(
                [
                    key
                    for key in target_revs
                    if (key[0], key[1]) == rec.SCOPE_B
                ]
            )
            # receipts/isolation contain no content, only operation/isolation metadata
            for table in ("recovery_receipts", "recovery_isolation"):
                cols = {
                    row[1] for row in conn.execute(f"PRAGMA table_info('{table}')")
                }
                self.assertFalse(cols & {"content", "text", "payload", "body"})
        finally:
            conn.close()

    def test_d05_rejections_missing_unverifiable_rollback_scope_corruption(self) -> None:
        result = rec._drill_d05_rejections()
        expected = {
            "authority_missing",
            "authority_unverifiable",
            "rollback_same_max_missing_single",
            "rollback_same_max_missing_revocation",
            "watermark_rollback",
            "scope_mismatch",
            "corrupted_authority",
            "corrupted_snapshot",
            "existing_target_overwrite",
            "target_sidecar",
        }
        self.assertTrue(expected <= set(result["rejected"]))
        self.assertTrue(result["all_rejected"])
        self.assertEqual(result["rejected_count"], len(result["rejected"]))
        for key in expected:
            self.assertTrue(result["rejected"][key], key)
        self.assertEqual(
            result["details"]["rollback_same_max_missing_single"]["error_class"],
            "AuthorityRollbackError",
        )
        self.assertEqual(
            result["details"]["rollback_same_max_missing_revocation"]["error_class"],
            "AuthorityRollbackError",
        )
        self.assertEqual(
            result["details"]["watermark_rollback"]["error_class"],
            "AuthorityRollbackError",
        )
        self.assertEqual(
            result["details"]["scope_mismatch"]["error_class"], "AuthorityScopeError"
        )
        self.assertEqual(
            result["details"]["corrupted_snapshot"]["error_class"],
            "SnapshotVerificationError",
        )
        for detail in result["details"].values():
            self.assertTrue(detail.get("no_target_published", True))
            self.assertTrue(detail.get("existing_preserved", True))

    def test_d05_same_max_missing_single_and_single_record_rollback_rejected(self) -> None:
        # same max watermark, missing historical snapshot tombstone
        ws = self.make_ws()
        conn = rec._connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM tombstones WHERE operation_id='op-hist-delete'")
            conn.execute("DELETE FROM operations WHERE operation_id='op-hist-delete'")
            rec._refresh_authority_meta(conn)
            conn.commit()
        finally:
            conn.close()
        rec._validate_authority(ws)
        probe = md._connect_ro(ws.source_path)
        try:
            self.assertEqual(
                probe.execute(
                    "SELECT tombstone_watermark FROM scope_watermarks WHERE owner_id=? AND character_id=?",
                    rec.SCOPE_A,
                ).fetchone()[0],
                1700000000200,
            )
        finally:
            probe.close()
        source_sha = md._sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        with self.assertRaises(rec.AuthorityRollbackError) as ctx:
            rec.recover_snapshot(ws, "same-max-missing")
        self.assertIn("missing snapshot tombstone", str(ctx.exception))
        self.assertFalse(os.path.lexists(rec.target_path(ws, "same-max-missing")))
        self.assertFalse(
            any(p.name.startswith(rec.STAGING_PREFIX) for p in ws.import_root.iterdir())
        )
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(md._tree_snapshot(ws.work_root), snapshot_tree)
        ws.cleanup()

        # same max watermark, single historical tombstone timestamp regressed
        ws = self.make_ws()
        conn = rec._connect_rw(ws.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                "UPDATE tombstones SET deleted_at=1400000000000 WHERE operation_id='op-hist-delete'"
            )
            conn.execute(
                "UPDATE operations SET created_at=1400000000000 WHERE operation_id='op-hist-delete'"
            )
            rec._refresh_authority_meta(conn)
            conn.commit()
        finally:
            conn.close()
        rec._validate_authority(ws)
        with self.assertRaises(rec.AuthorityRollbackError) as ctx:
            rec.recover_snapshot(ws, "same-max-rollback")
        self.assertIn("rollback", str(ctx.exception))
        self.assertFalse(os.path.lexists(rec.target_path(ws, "same-max-rollback")))

    def test_d05_attestation_meta_tamper_and_sidecars_rejected(self) -> None:
        ws = self.make_ws()
        meta_file = rec.snapshot_meta_path(ws)
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        meta["sha256"] = "0" * 64
        meta_file.write_text(json.dumps(meta), encoding="utf-8")
        source_sha = md._sha256_file(ws.source_path)
        meta_tree = md._tree_snapshot(ws.work_root)
        with self.assertRaises(rec.SnapshotVerificationError):
            rec.recover_snapshot(ws, "meta-tamper")
        self.assertFalse(os.path.lexists(rec.target_path(ws, "meta-tamper")))
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(md._tree_snapshot(ws.work_root), meta_tree)

        ws2 = self.make_ws()
        conn = rec._connect_rw(ws2.source_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("UPDATE authority_meta SET value='tampered' WHERE key='nonce'")
            conn.commit()
        finally:
            conn.close()
        source_sha2 = md._sha256_file(ws2.source_path)
        with self.assertRaises(rec.AuthorityVerificationError):
            rec.recover_snapshot(ws2, "nonce-tamper")
        self.assertFalse(os.path.lexists(rec.target_path(ws2, "nonce-tamper")))
        self.assertEqual(md._sha256_file(ws2.source_path), source_sha2)

        ws3 = self.make_ws()
        journal = Path(str(ws3.source_path) + "-journal")
        journal.write_bytes(b"STALE")
        snapshot_sha = md._tree_snapshot(ws3.work_root)
        with self.assertRaises(rec.AuthorityVerificationError):
            rec.recover_snapshot(ws3, "authority-sidecar")
        self.assertFalse(os.path.lexists(rec.target_path(ws3, "authority-sidecar")))
        self.assertEqual(journal.read_bytes(), b"STALE")
        self.assertEqual(md._tree_snapshot(ws3.work_root), snapshot_sha)

    def test_d06_real_sqlite_full_error_code_13_no_publish(self) -> None:
        ws = self.make_ws()
        rec.recover_snapshot(ws, "existing-success")
        existing = rec.target_path(ws, "existing-success")
        existing_sha = md._sha256_file(existing)
        source_sha = md._sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        seen: dict[str, int] = {}

        def configure_full(conn: sqlite3.Connection) -> None:
            page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
            seen["page_count"] = page_count
            conn.execute(f"PRAGMA max_page_count={page_count}")
            seen["max_page_count"] = int(
                conn.execute("PRAGMA max_page_count").fetchone()[0]
            )

        with self.assertRaises(rec.RecoveryExecutionError) as ctx:
            rec.recover_snapshot(
                ws, "full-failure", configure_connection_hook=configure_full
            )
        exc = ctx.exception
        self.assertEqual(exc.sqlite_errorcode, 13)
        self.assertEqual(exc.sqlite_errorname, "SQLITE_FULL")
        self.assertEqual(exc.error_category, "SQLITE_FULL")
        self.assertEqual(exc.cause_type, "OperationalError")
        self.assertEqual(seen["page_count"], seen["max_page_count"])
        self.assertIn("transaction", str(exc))
        self.assertFalse(os.path.lexists(rec.target_path(ws, "full-failure")))
        self.assertFalse(
            any(p.name.startswith(rec.STAGING_PREFIX) for p in ws.import_root.iterdir())
        )
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(md._tree_snapshot(ws.work_root), snapshot_tree)
        self.assertEqual(md._sha256_file(existing), existing_sha)
        self.assertTrue(
            rec.verify_recovered_target(ws, "existing-success")[
                "recovered_matches_expected_state"
            ]
        )
        retried = rec.recover_snapshot(ws, "after-full-retry")
        self.assertTrue(retried["recovered_matches_expected_state"])
        self.assertTrue(retried["historical_authorization_not_reactivated"])
        self.assertEqual(retried["isolation_items"], 18)

    def test_d06_enospc_and_eio_staging_write_failures_clean_and_retry(self) -> None:
        ws = self.make_ws()
        rec.recover_snapshot(ws, "existing-success")
        existing = rec.target_path(ws, "existing-success")
        existing_sha = md._sha256_file(existing)
        source_sha = md._sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        for fault_errno, category, suffix in (
            (errno.ENOSPC, "ENOSPC", "enospc"),
            (errno.EIO, "EIO", "eio"),
        ):
            calls: list[tuple[int, int]] = []

            def fault_hook(dest: Path, chunk_no: int, written: int, _e=fault_errno) -> None:
                calls.append((chunk_no, written))
                raise OSError(_e, f"simulated {category} during staging copy")

            target_name = f"failed-{suffix}"
            with self.assertRaises(rec.RecoveryStagingWriteError) as ctx:
                rec.recover_snapshot(
                    ws, target_name, staging_write_hook=fault_hook
                )
            exc = ctx.exception
            self.assertEqual(exc.error_category, category)
            self.assertEqual(exc.errno_value, fault_errno)
            self.assertEqual(exc.cause_type, "OSError")
            self.assertEqual(len(calls), 1)
            self.assertEqual(calls[0][0], 1)
            self.assertGreater(calls[0][1], 0)  # partial write happened before fault
            self.assertFalse(os.path.lexists(rec.target_path(ws, target_name)))
            self.assertFalse(
                any(p.name.startswith(rec.STAGING_PREFIX) for p in ws.import_root.iterdir())
            )
            self.assertEqual(md._sha256_file(ws.source_path), source_sha)
            self.assertEqual(md._tree_snapshot(ws.work_root), snapshot_tree)
            self.assertEqual(md._sha256_file(existing), existing_sha)
        retry = rec.recover_snapshot(ws, "after-write-fault-retry")
        self.assertTrue(retry["recovered_matches_expected_state"])
        self.assertTrue(retry["historical_authorization_not_reactivated"])
        self.assertTrue(
            rec.verify_recovered_target(ws, "after-write-fault-retry")[
                "recovered_matches_expected_state"
            ]
        )

    def test_d06_subprocess_interruptions_cleanup_and_post_publish_boundary(self) -> None:
        report = rec._drill_d06_fault_recovery()
        steps = {step["step"]: step for step in report["steps"]}
        self.assertEqual(
            set(steps),
            {
                "sqlite_full",
                "staging_write_enospc",
                "interrupt_in_transaction",
                "interrupt_after_commit_before_publish",
                "interrupt_after_publish",
                "retry_after_faults",
            },
        )
        self.assertEqual(steps["sqlite_full"]["sqlite_errorcode"], 13)
        self.assertEqual(steps["sqlite_full"]["sqlite_errorname"], "SQLITE_FULL")
        self.assertEqual(
            steps["sqlite_full"]["temporary_staging_db"]["page_count"],
            steps["sqlite_full"]["temporary_staging_db"]["max_page_count"],
        )
        self.assertEqual(steps["staging_write_enospc"]["error_category"], "ENOSPC")
        self.assertEqual(steps["interrupt_in_transaction"]["exit_code"], rec.IMPORT_INTERRUPT_EXIT)
        self.assertEqual(
            steps["interrupt_after_commit_before_publish"]["exit_code"],
            rec.AFTER_COMMIT_EXIT,
        )
        self.assertEqual(
            steps["interrupt_after_publish"]["exit_code"], rec.AFTER_PUBLISH_EXIT
        )
        for name in (
            "interrupt_in_transaction",
            "interrupt_after_commit_before_publish",
            "interrupt_after_publish",
        ):
            self.assertFalse(steps[name]["target_published"] if "target_published" in steps[name] else False)
            self.assertTrue(steps[name]["staging_residue_detected"])
            self.assertTrue(steps[name]["staging_cleaned"])
            self.assertTrue(steps[name]["cleanup_idempotent"])
        self.assertTrue(steps["interrupt_after_publish"]["published_target_preserved"])
        self.assertEqual(steps["interrupt_after_publish"]["target_nlink_after_cleanup"], 1)
        self.assertTrue(steps["interrupt_after_publish"]["target_reverified"])
        self.assertTrue(steps["retry_after_faults"]["retry_ok"])
        self.assertTrue(steps["retry_after_faults"]["target_reverified"])
        self.assertTrue(all(report["invariants"].values()), report["invariants"])
        verification = report["verification"]
        self.assertTrue(verification["authority_reverified"])
        self.assertTrue(verification["snapshot_reverified"])
        self.assertTrue(verification["existing_target_reverified"])
        self.assertTrue(verification["retry_target_reverified"])
        self.assertTrue(verification["published_boundary_target_reverified"])
        self.assertTrue(verification["no_failure_target_published"])
        self.assertTrue(
            verification["existing_target_historical_authorization_not_reactivated"]
        )
        self.assertTrue(
            verification["retry_target_historical_authorization_not_reactivated"]
        )
        self.assertTrue(
            verification[
                "published_boundary_target_historical_authorization_not_reactivated"
            ]
        )
        self.assertEqual(verification["existing_target_isolation_items"], 18)
        self.assertEqual(verification["published_boundary_target_isolation_items"], 18)
        self.assertEqual(
            verification["successful_targets_preserved"],
            [
                "existing-success.sqlite3",
                "post-publish-boundary.sqlite3",
                "retried-success.sqlite3",
            ],
        )
        self.assertFalse(report["simulation_scope"]["disk_filled"])
        self.assertFalse(report["simulation_scope"]["real_permissions_touched"])
        self.assertFalse(report["real_activation"])
        self.assertFalse(report["physical_erase_promised"])
        dumped = json.dumps(report, ensure_ascii=False)
        for sentinel in rec.CONTENT_SENTINELS:
            self.assertNotIn(sentinel, dumped)

    def test_d06_post_publish_boundary_exception_keeps_successful_target(self) -> None:
        ws = self.make_ws()
        rec.recover_snapshot(ws, "existing-success")
        existing = rec.target_path(ws, "existing-success")
        existing_sha = md._sha256_file(existing)
        source_sha = md._sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        target_name = "published-boundary"

        def fail_after_publish(target: Path) -> None:
            raise rec.RecoveryError("simulated post-publish boundary exception")

        with self.assertRaises(rec.RecoveryError):
            rec.recover_snapshot(
                ws, target_name, after_publish_hook=fail_after_publish
            )
        target = rec.target_path(ws, target_name)
        self.assertTrue(target.is_file())
        self.assertEqual(os.lstat(target).st_nlink, 1)
        self.assertFalse(
            any(p.name.startswith(rec.STAGING_PREFIX) for p in ws.import_root.iterdir())
        )
        verified = rec.verify_recovered_target(ws, target_name)
        self.assertTrue(verified["recovered_matches_expected_state"])
        self.assertTrue(verified["historical_authorization_not_reactivated"])
        self.assertEqual(verified["isolation_items"], 18)
        self.assertEqual(md._sha256_file(ws.source_path), source_sha)
        self.assertEqual(md._tree_snapshot(ws.work_root), snapshot_tree)
        self.assertEqual(md._sha256_file(existing), existing_sha)
        # cleanup after success must not delete either target
        reopened = lc.Workspace.open(ws.root)
        self.assertEqual(reopened.cleanup_staging(), [])
        self.assertTrue(target.is_file())
        self.assertTrue(existing.is_file())

    def test_d05_recovery_rejects_reactivated_authorization_or_pairing(self) -> None:
        ws = self.make_ws()
        rec.recover_snapshot(ws, "existing-success")
        existing = rec.target_path(ws, "existing-success")
        existing_sha = md._sha256_file(existing)
        source_sha = md._sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        cases = (
            ("grant-a-revoked", rec.SCOPE_A, "grant", "update-revoked"),
            ("grant-b-new", rec.SCOPE_B, "grant", "insert"),
            ("pairing-a-revoked", rec.SCOPE_A, "pairing", "update-revoked"),
            ("pairing-b-new", rec.SCOPE_B, "pairing", "insert"),
        )
        for target_name, scope, kind, mode in cases:
            def inject(staging: Path, _scope: tuple[str, str] = scope, _kind: str = kind, _mode: str = mode) -> None:
                conn = sqlite3.connect(str(staging))
                try:
                    if _kind == "grant":
                        if _mode == "update-revoked":
                            cursor = conn.execute(
                                "UPDATE permission_grants SET state='active' "
                                "WHERE owner_id=? AND character_id=? AND grant_id='grant-main'",
                                _scope,
                            )
                            self.assertEqual(cursor.rowcount, 1)
                        else:
                            conn.execute(
                                "INSERT INTO permission_grants(owner_id,character_id,"
                                "grant_id,version,state) VALUES(?,?,?,1,'active')",
                                (*_scope, "grant-reactivated"),
                            )
                    else:
                        if _mode == "update-revoked":
                            cursor = conn.execute(
                                "UPDATE pairings SET state='paired' "
                                "WHERE owner_id=? AND character_id=? AND pairing_id='pair-main'",
                                _scope,
                            )
                            self.assertEqual(cursor.rowcount, 1)
                        else:
                            conn.execute(
                                "INSERT INTO pairings(owner_id,character_id,pairing_id,"
                                "device_id,version,state) VALUES(?,?,?,?,1,'paired')",
                                (*_scope, "pair-reactivated", "device-reactivated"),
                            )
                    conn.commit()
                finally:
                    conn.close()

            with self.subTest(target=target_name):
                with self.assertRaises(rec.RecoveryVerificationError) as ctx:
                    rec.recover_snapshot(
                        ws, target_name, after_commit_hook=inject
                    )
                self.assertIn("recovered authorization isolation table mismatch", str(ctx.exception))
                self.assertFalse(os.path.lexists(rec.target_path(ws, target_name)))
                self.assertFalse(
                    any(
                        p.name.startswith(rec.STAGING_PREFIX)
                        for p in ws.import_root.iterdir()
                    )
                )
                self.assertEqual(md._sha256_file(ws.source_path), source_sha)
                self.assertEqual(md._tree_snapshot(ws.work_root), snapshot_tree)
                self.assertEqual(md._sha256_file(existing), existing_sha)
                self.assertTrue(
                    rec.verify_recovered_target(ws, "existing-success")[
                        "recovered_matches_expected_state"
                    ]
                )
        retry = rec.recover_snapshot(ws, "after-authorization-injection-retry")
        self.assertTrue(retry["recovered_matches_expected_state"])
        self.assertTrue(retry["historical_authorization_not_reactivated"])
        self.assertEqual(retry["recovered_active_grants"], {"A": [], "B": []})
        self.assertEqual(retry["recovered_active_pairings"], {"A": [], "B": []})

    def test_d06_post_publish_tamper_removes_noncompliant_target(self) -> None:
        ws = self.make_ws()
        rec.recover_snapshot(ws, "existing-success")
        existing = rec.target_path(ws, "existing-success")
        existing_sha = md._sha256_file(existing)
        source_sha = md._sha256_file(ws.source_path)
        snapshot_tree = md._tree_snapshot(ws.work_root)
        for target_name, raise_after in (
            ("post-publish-tampered", False),
            ("post-publish-tampered-and-raised", True),
        ):
            def tamper_after_publish(target: Path, _raise: bool = raise_after) -> None:
                conn = sqlite3.connect(str(target))
                try:
                    conn.execute(
                        "INSERT INTO permission_grants(owner_id,character_id,grant_id,version,state) "
                        "VALUES(?,?,?,1,'active')",
                        (*rec.SCOPE_B, "grant-reactivated-after-publish"),
                    )
                    conn.commit()
                finally:
                    conn.close()
                if _raise:
                    raise rec.RecoveryError("simulated tamper then post-publish error")

            with self.subTest(target=target_name):
                with self.assertRaises(rec.RecoveryError):
                    rec.recover_snapshot(
                        ws, target_name, after_publish_hook=tamper_after_publish
                    )
                self.assertFalse(os.path.lexists(rec.target_path(ws, target_name)))
                self.assertFalse(
                    any(
                        p.name.startswith(rec.STAGING_PREFIX)
                        for p in ws.import_root.iterdir()
                    )
                )
                self.assertEqual(md._sha256_file(ws.source_path), source_sha)
                self.assertEqual(md._tree_snapshot(ws.work_root), snapshot_tree)
                self.assertEqual(md._sha256_file(existing), existing_sha)
                self.assertTrue(
                    rec.verify_recovered_target(ws, "existing-success")[
                        "recovered_matches_expected_state"
                    ]
                )
        retry = rec.recover_snapshot(ws, "after-post-publish-tamper-retry")
        self.assertTrue(retry["recovered_matches_expected_state"])

    def test_d06_guards_overwrite_sidecar_paths_and_workspace_links(self) -> None:
        ws = self.make_ws()
        rec.recover_snapshot(ws, "existing-success")
        existing = rec.target_path(ws, "existing-success")
        existing_sha = md._sha256_file(existing)
        occupied = rec.target_path(ws, "occupied")
        occupied.write_bytes(b"KEEP")
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.recover_snapshot(ws, "occupied")
        self.assertEqual(occupied.read_bytes(), b"KEEP")
        dangling = rec.target_path(ws, "dangling-link")
        os.symlink("/nonexistent/recovery-d05", dangling)
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.recover_snapshot(ws, "dangling-link")
        self.assertTrue(os.path.islink(dangling))
        for suffix in lc.SIDECAR_SUFFIXES:
            target_name = f"sidecar-{suffix.lstrip('-')}"
            sidecar = Path(str(rec.target_path(ws, target_name)) + suffix)
            sidecar.write_bytes(b"STALE")
            with self.assertRaises(rec.SafetyBoundaryError):
                rec.recover_snapshot(ws, target_name)
            self.assertFalse(os.path.lexists(rec.target_path(ws, target_name)))
            self.assertEqual(sidecar.read_bytes(), b"STALE")
        for bad_name in ("", "UPPER", "has space", "../escape", "a/b", "-lead", "x" * 41):
            with self.assertRaises(rec.SafetyBoundaryError):
                rec.recover_snapshot(ws, bad_name)
        self.assertEqual(md._sha256_file(existing), existing_sha)
        self.assertFalse(
            any(p.name.startswith(rec.STAGING_PREFIX) for p in ws.import_root.iterdir())
        )

        # snapshot symlink path guard
        ws_link = self.make_ws()
        snap = rec.snapshot_path(ws_link)
        moved = ws_link.work_root / "old-snapshot-real.sqlite3"
        os.replace(snap, moved)
        os.symlink(moved, snap)
        source_sha = md._sha256_file(ws_link.source_path)
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.recover_snapshot(ws_link, "snapshot-symlink")
        self.assertFalse(os.path.lexists(rec.target_path(ws_link, "snapshot-symlink")))
        self.assertEqual(md._sha256_file(ws_link.source_path), source_sha)

        # authority symlink guard
        ws_auth = self.make_ws()
        source = ws_auth.source_path
        moved_auth = ws_auth.root / "source" / "authority-real.sqlite3"
        os.replace(source, moved_auth)
        os.symlink(moved_auth, source)
        snapshot_tree = md._tree_snapshot(ws_auth.work_root)
        with self.assertRaises(rec.SafetyBoundaryError):
            rec.recover_snapshot(ws_auth, "authority-symlink")
        self.assertFalse(os.path.lexists(rec.target_path(ws_auth, "authority-symlink")))
        self.assertEqual(md._tree_snapshot(ws_auth.work_root), snapshot_tree)

    def test_recovery_cli_drill_json_contract_and_no_content_leak(self) -> None:
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                str(HERE / "recovery_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=90,
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["format"], rec.REPORT_FORMAT)
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["synthetic_only"])
        self.assertTrue(report["test_only_model"])
        self.assertEqual(
            set(report["scenarios"]),
            {
                "d05_propagation_recovery",
                "d05_authority_rejections",
                "d06_fault_recovery",
            },
        )
        for name, scenario in report["scenarios"].items():
            self.assertTrue(scenario["passed"], name)
        d05 = report["scenarios"]["d05_propagation_recovery"]
        prop = d05["propagation"]
        self.assertTrue(prop["deleted_content_logically_absent"])
        self.assertTrue(prop["deleted_derived_content_logically_absent"])
        self.assertTrue(prop["unrelated_business_preserved"])
        self.assertTrue(prop["other_scope_business_preserved"])
        self.assertTrue(prop["minimal_tombstone_ledger_tables"])
        self.assertEqual(prop["active_grants"], rec.EXPECTED_AUTHORITY_ACTIVE_GRANTS)
        self.assertEqual(
            prop["active_pairings"], rec.EXPECTED_AUTHORITY_ACTIVE_PAIRINGS
        )
        self.assertEqual(
            prop["pending_queues"], rec.EXPECTED_AUTHORITY_PENDING_QUEUES
        )
        self.assertEqual(prop["valid_caches"], rec.EXPECTED_AUTHORITY_VALID_CACHES)
        self.assertTrue(d05["old_snapshot_had_deleted_content"])
        self.assertTrue(d05["tombstones_minimal_no_content_columns"])
        self.assertTrue(d05["source_unchanged"])
        self.assertTrue(d05["snapshot_unchanged"])
        recovery = d05["recovery"]
        self.assertTrue(recovery["authorization_isolation_applied"])
        self.assertTrue(recovery["recovered_matches_expected_state"])
        self.assertTrue(recovery["ledger_matches_authority"])
        self.assertTrue(recovery["business_tables_match_authority"])
        self.assertTrue(recovery["authorization_isolation_matches_expected"])
        self.assertTrue(recovery["deleted_content_not_resurrected"])
        self.assertTrue(recovery["derived_content_not_resurrected"])
        self.assertTrue(recovery["historical_authorization_not_reactivated"])
        self.assertTrue(recovery["unpaired_caches_and_queues_unavailable"])
        self.assertTrue(recovery["unrelated_business_preserved"])
        self.assertTrue(recovery["other_scope_business_preserved"])
        self.assertEqual(recovery["isolation_items"], 18)
        self.assertEqual(
            recovery["isolation_breakdown"],
            {
                "grants_removed": 4,
                "pairings_removed": 3,
                "caches_made_unavailable": 5,
                "queues_cancelled": 6,
            },
        )
        self.assertEqual(recovery["recovered_active_grants"], {"A": [], "B": []})
        self.assertEqual(recovery["recovered_active_pairings"], {"A": [], "B": []})
        self.assertEqual(recovery["recovered_pending_queues"], {"A": [], "B": []})
        self.assertEqual(recovery["recovered_valid_caches"], {"A": [], "B": []})
        self.assertEqual(
            recovery["revoked_grants_preserved"],
            {"A": [["grant-main", 2], ["grant-old", 1]], "B": []},
        )
        self.assertEqual(
            recovery["revoked_pairings_preserved"],
            {"A": [["pair-main", 5]], "B": []},
        )
        self.assertNotIn("logical_matches_authority", proc.stdout)
        self.assertFalse(recovery["real_activation"])
        self.assertFalse(recovery["physical_erase_promised"])
        self.assertTrue(d05["trust_assumptions"])
        rej = report["scenarios"]["d05_authority_rejections"]
        self.assertTrue(rej["all_rejected"])
        self.assertGreaterEqual(rej["rejected_count"], 8)
        self.assertTrue(all(rej["rejected"].values()))
        d06 = report["scenarios"]["d06_fault_recovery"]
        self.assertTrue(all(d06["invariants"].values()))
        self.assertFalse(d06["simulation_scope"]["disk_filled"])
        self.assertFalse(d06["real_activation"])
        self.assertFalse(d06["physical_erase_promised"])
        steps = {step["step"]: step for step in d06["steps"]}
        self.assertEqual(steps["sqlite_full"]["sqlite_errorcode"], 13)
        self.assertTrue(steps["interrupt_after_publish"]["published_target_preserved"])
        self.assertTrue(
            d06["verification"]["existing_target_historical_authorization_not_reactivated"]
        )
        self.assertEqual(d06["verification"]["existing_target_isolation_items"], 18)
        # no original synthetic content/sentinels in machine-readable report
        for sentinel in rec.CONTENT_SENTINELS:
            self.assertNotIn(sentinel, proc.stdout)
        self.assertNotIn("secondary-active", proc.stdout)
        runtime = lc.RUNTIME_DIR
        if runtime.exists():
            self.assertEqual(
                [p.name for p in runtime.iterdir() if p.name.startswith("life-")], []
            )
        self.assertFalse((HERE / "__pycache__").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
