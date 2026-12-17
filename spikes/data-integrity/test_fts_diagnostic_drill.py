#!/usr/bin/env python3
"""D18 FTS5 内部完整性、真实 MATCH 查询与可信预期诊断测试。"""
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

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import health_drill as h  # noqa: E402
import logical_consistency_drill as d17  # noqa: E402
import fts_diagnostic_drill as d18  # noqa: E402


class FtsDiagnosticDrillTests(unittest.TestCase):
    def make_ws(self) -> tuple[lc.Workspace, Path, dict]:
        ws, baseline, trusted = d18.create_fts_diagnosis_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        return ws, baseline, trusted

    def copy_case(self, ws: lc.Workspace, name: str) -> Path:
        target = ws.work_root / f"case-{name}.sqlite3"
        target = cd.guard_direct_child_target(
            ws.root, ws.work_root, target, d18.FtsSafetyError, sidecar_suffixes=()
        )
        with open(ws.source_path, "rb") as src_f, open(target, "xb") as dst_f:
            while True:
                chunk = src_f.read(1024 * 1024)
                if not chunk:
                    break
                dst_f.write(chunk)
            dst_f.flush()
            os.fsync(dst_f.fileno())
        return target

    def mutate(self, path: Path, fn) -> None:
        conn = sqlite3.connect(str(path), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            fn(conn)
        finally:
            conn.close()
        cd.fsync_file(path)

    def diag(self, ws, path, baseline, trusted) -> dict:
        report = d18.diagnose_fts_database(
            ws, path, baseline_path=baseline, trusted=trusted
        )
        d18.validate_fts_report(report)
        return report

    def codes(self, report: dict) -> set[str]:
        return {fault["code"] for fault in report["faults"]}

    def assert_redacted(self, report: dict, ws: lc.Workspace) -> None:
        text = json.dumps(report, ensure_ascii=False, sort_keys=True)
        for token in (
            "owner-alpha",
            "activeitem",
            "scope0",
            "items_fts",
            "SELECT",
            "sqlite",
            "/",
            "\\",
            str(ws.root),
        ):
            self.assertNotIn(token, text)

    def test_healthy_fts_real_match_expectation_and_report_publication(self) -> None:
        ws, baseline, trusted = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        baseline_sha = cd.sha256_file(baseline)
        report = self.diag(ws, ws.source_path, baseline, trusted)
        self.assertEqual(report["health"], "healthy")
        self.assertIs(report["healthy"], True)
        self.assertEqual(report["faults"], [])
        self.assertTrue(all(v == "pass" for v in report["checks"].values()))
        db = report["database"]
        self.assertEqual(db["fts5_available"], True)
        self.assertEqual(db["expected_index_rows"], 66)
        self.assertEqual(db["observed_index_rows"], 66)
        self.assertEqual(db["expected_query_count"], 108)
        self.assertEqual(db["observed_query_count"], 108)
        self.assertEqual(db["deleted_query_count"], 7)
        self.assertEqual(db["deleted_recall_leak_count"], 0)
        self.assertEqual(db["query_mismatch_count"], 0)
        self.assertEqual(db["query_error_count"], 0)
        self.assertEqual(db["fts_integrity_check"], "passed")
        self.assertEqual(db["expected_index_digest"], db["observed_index_digest"])
        self.assertEqual(db["expected_query_digest"], db["observed_query_digest"])
        self.assertEqual(report["logical"]["health"], "healthy")
        self.assertEqual(report["logical"]["fault_count"], 0)
        self.assertEqual(db["source_sha256"], source_sha)
        self.assertIs(db["source_unchanged"], True)
        self.assert_redacted(report, ws)
        target = d18.write_fts_report(ws, "healthy", report)
        self.assertEqual(json.loads(target.read_text(encoding="utf-8")), report)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(baseline), baseline_sha)
        self.assertFalse(list(ws.work_root.glob(d18.ISOLATED_PREFIX + "*")))
        # Expected model validation and strict report mutations.
        expected = trusted["fts_expected"]
        self.assertEqual(expected["expected_index_count"], 66)
        self.assertEqual(expected["query_count"], 108)
        d18._validate_fts_expectation(expected)
        for mutation in (
            lambda r: r.update({"healthy": False}),
            lambda r: r["checks"].update({"fts_table": "bogus"}),
            lambda r: r["database"].update({"observed_query_count": -1}),
            lambda r: r.update({"generated_at": "2026-1-1"}),
            lambda r: r["redaction"].update({"raw_content_exported": True}),
            lambda r: r["faults"].append(copy.deepcopy(report["faults"][0]) if report["faults"] else {
                "code": "index_row_drift",
                "category": "index",
                "severity": "error",
                "retryable": False,
                "message_key": "fts.index_row_drift",
            }),
        ):
            mutated = copy.deepcopy(report)
            mutation(mutated)
            with self.assertRaises(d18.FtsValidationError):
                d18.validate_fts_report(mutated)

    def test_index_row_drift_missing_stale_extra_duplicate_cross_scope_deleted(self) -> None:
        ws, baseline, trusted = self.make_ws()
        scope0 = mt.SCOPES[0]
        source_sha = cd.sha256_file(ws.source_path)

        # Missing row.
        case = self.copy_case(ws, "missing")
        self.mutate(
            case,
            lambda c: c.execute(
                "DELETE FROM items_fts WHERE rowid=(SELECT min(rowid) FROM items_fts)"
            ),
        )
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"index_row_drift"})
        self.assertEqual(r["database"]["missing_index_rows"], 1)
        self.assertEqual(r["logical"]["health"], "healthy")
        self.assertEqual(r["checks"]["fts_internal_integrity"], "pass")
        self.assert_redacted(r, ws)

        # Stale old word.
        case = self.copy_case(ws, "stale")
        def stale(c):
            c.execute(
                "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            )
            c.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 1, "staleoldword"),
            )
        self.mutate(case, stale)
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"index_row_drift"})
        self.assertEqual(r["database"]["stale_index_rows"], 1)
        self.assertEqual(r["checks"]["match_queries"], "fail")
        self.assertEqual(r["checks"]["fts_internal_integrity"], "pass")

        # Extra row.
        case = self.copy_case(ws, "extra")
        self.mutate(
            case,
            lambda c: c.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 999, "extratoken"),
            ),
        )
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"index_row_drift"})
        self.assertEqual(r["database"]["extra_index_rows"], 1)

        # Duplicate row (multiset, not count-only).
        case = self.copy_case(ws, "duplicate")
        def duplicate(c):
            row = c.execute(
                "SELECT owner_id,character_id,item_id,token_text FROM items_fts ORDER BY rowid LIMIT 1"
            ).fetchone()
            c.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) VALUES(?,?,?,?)",
                row,
            )
        self.mutate(case, duplicate)
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"index_row_drift"})
        self.assertEqual(r["database"]["duplicate_index_rows"], 1)
        self.assertEqual(r["checks"]["match_queries"], "fail")

        # Cross-scope token drift.
        case = self.copy_case(ws, "cross")
        def cross(c):
            c.execute(
                "DELETE FROM items_fts WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            )
            c.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 1, mt._search_text(1, 1, mt._kind(1))),
            )
        self.mutate(case, cross)
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"index_row_drift"})
        self.assertEqual(r["database"]["stale_index_rows"], 1)
        self.assertEqual(r["checks"]["match_queries"], "fail")

        # Deleted item recalled (zero recall).
        case = self.copy_case(ws, "deleted")
        self.mutate(
            case,
            lambda c: c.execute(
                "INSERT INTO items_fts(owner_id,character_id,item_id,token_text) VALUES(?,?,?,?)",
                (scope0[0], scope0[1], 7, mt._search_text(0, 7, mt._kind(7))),
            ),
        )
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"index_row_drift", "deleted_recall_leak"})
        self.assertEqual(r["database"]["deleted_recall_leak_count"], 2)
        self.assertEqual(r["checks"]["deleted_zero_recall"], "fail")
        self.assertEqual(r["logical"]["health"], "healthy")
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertFalse(list(ws.work_root.glob(d18.ISOLATED_PREFIX + "*")))

    def test_business_logic_error_distinct_from_fts_index_faults(self) -> None:
        ws, baseline, trusted = self.make_ws()
        scope0 = mt.SCOPES[0]
        case = self.copy_case(ws, "logic")
        self.mutate(
            case,
            lambda c: c.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? AND item_id=1",
                ("tampered-payload", scope0[0], scope0[1]),
            ),
        )
        report = self.diag(ws, case, baseline, trusted)
        self.assertEqual(report["health"], "inconsistent")
        self.assertEqual(self.codes(report), {"business_logic_error"})
        self.assertEqual(report["checks"]["logical_integrity"], "fail")
        self.assertEqual(report["checks"]["index_rows"], "pass")
        self.assertEqual(report["checks"]["match_queries"], "pass")
        self.assertEqual(report["checks"]["deleted_zero_recall"], "pass")
        self.assertEqual(report["checks"]["fts_internal_integrity"], "pass")
        self.assertEqual(report["logical"]["health"], "inconsistent")
        self.assert_redacted(report, ws)

    def test_inverted_shadow_corruption_with_select_normal_and_internal_check(self) -> None:
        ws, baseline, trusted = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        # Segment blob corruption: SELECT normal, MATCH errors, integrity fails.
        case = self.copy_case(ws, "segment")
        self.mutate(
            case,
            lambda c: c.execute(
                "UPDATE items_fts_data SET block=CAST(x'deadbeef' AS BLOB) "
                "WHERE id=(SELECT max(id) FROM items_fts_data)"
            ),
        )
        ro = cd.connect_readonly(case)
        try:
            self.assertEqual(
                ro.execute("SELECT count(*) FROM items_fts").fetchone()[0], 66
            )
        finally:
            ro.close()
        report = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(report), {"inverted_index_integrity_failed"})
        db = report["database"]
        self.assertEqual(db["observed_index_rows"], db["expected_index_rows"])
        self.assertEqual(db["observed_index_digest"], db["expected_index_digest"])
        self.assertEqual(db["observed_query_count"], 0)
        self.assertEqual(db["query_error_count"], 108)
        self.assertEqual(db["fts_integrity_check"], "failed")
        self.assertEqual(report["checks"]["index_rows"], "pass")
        self.assertEqual(report["checks"]["match_queries"], "fail")
        self.assertEqual(report["checks"]["fts_internal_integrity"], "fail")
        self.assertEqual(report["logical"]["health"], "healthy")

        # Docsize corruption: SELECT and MATCH look normal; only integrity catches.
        case = self.copy_case(ws, "docsize")
        self.mutate(case, lambda c: c.execute("DELETE FROM items_fts_docsize"))
        report = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(report), {"inverted_index_integrity_failed"})
        db = report["database"]
        self.assertEqual(db["observed_index_rows"], 66)
        self.assertEqual(db["observed_query_count"], 108)
        self.assertEqual(db["query_mismatch_count"], 0)
        self.assertEqual(db["query_error_count"], 0)
        self.assertEqual(db["fts_integrity_check"], "failed")
        self.assertEqual(report["checks"]["index_rows"], "pass")
        self.assertEqual(report["checks"]["match_queries"], "pass")
        self.assertEqual(report["checks"]["fts_internal_integrity"], "fail")
        self.assert_redacted(report, ws)
        # Structural shadow data corruption makes virtual table SELECT itself fail;
        # still classified as inverted corruption with validated/redacted report.
        case = self.copy_case(ws, "shadow-select")
        self.mutate(
            case,
            lambda c: c.execute("DELETE FROM items_fts_data WHERE id<>1"),
        )
        report = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(report), {"inverted_index_integrity_failed"})
        self.assertEqual(report["database"]["observed_index_rows"], None)
        self.assertEqual(report["checks"]["index_rows"], "fail")
        self.assertEqual(report["checks"]["fts_internal_integrity"], "fail")
        self.assert_redacted(report, ws)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertFalse(list(ws.work_root.glob(d18.ISOLATED_PREFIX + "*")))

    def test_trust_baseline_expectation_and_malformed_observation_rejected(self) -> None:
        ws, baseline, trusted = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        # Replace baseline with another self-consistent recomputed baseline.
        alt, _, _ = d17.create_trusted_logical_baseline(
            ws,
            name="alternative",
            trusted_revisions={(mt.SCOPES[0][0], mt.SCOPES[0][1], 1): 2},
        )
        original = baseline.read_bytes()
        baseline.write_bytes(alt.read_bytes())
        try:
            r = self.diag(ws, ws.source_path, baseline, trusted)
            self.assertEqual(r["health"], "rejected")
            self.assertEqual(self.codes(r), {"logical_baseline_rejected"})
            self.assertEqual(r["checks"]["logical_baseline"], "fail")
            self.assertEqual(r["checks"]["logical_integrity"], "not_run")
            self.assertEqual(r["checks"]["fts_table"], "not_run")
            self.assert_redacted(r, ws)
        finally:
            baseline.write_bytes(original)
        for bad_expected in (
            None,
            {},
            {**trusted["fts_expected"], "format": "wrong"},
            {**trusted["fts_expected"], "expected_index_count": -1},
        ):
            bad_trusted = copy.deepcopy(trusted)
            bad_trusted["fts_expected"] = bad_expected
            r = self.diag(ws, ws.source_path, baseline, bad_trusted)
            self.assertEqual(r["health"], "rejected")
            self.assertEqual(self.codes(r), {"fts_expectation_invalid"})
            self.assertEqual(r["checks"]["fts5_capability"], "not_run")
            self.assertIs(r["healthy"], False)
        # Malformed FTS observation (float item_id in shadow content table).
        case = self.copy_case(ws, "malformed")
        self.mutate(
            case,
            lambda c: c.execute(
                "UPDATE items_fts_content SET c2=1.5 WHERE id=(SELECT min(id) FROM items_fts_content)"
            ),
        )
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(r["health"], "rejected")
        self.assertEqual(self.codes(r), {"malformed_observation"})
        self.assertEqual(r["checks"]["fts_table"], "pass")
        self.assertEqual(r["database"]["observed_index_rows"], None)
        self.assert_redacted(r, ws)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_path_sidecar_source_protection_and_report_writer_failures(self) -> None:
        ws, baseline, trusted = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        # Outside workspace path rejected without touching other workspace.
        other = lc.Workspace.create()
        try:
            mt.create_synthetic_source(other, item_count_per_scope=12, deleted_every=0, with_fts=False)
            other_sha = cd.sha256_file(other.source_path)
            r = self.diag(ws, other.source_path, baseline, trusted)
            self.assertEqual(r["health"], "rejected")
            self.assertEqual(self.codes(r), {"unsafe_workspace_path"})
            self.assertEqual(r["checks"]["path_safety"], "fail")
            self.assertEqual(cd.sha256_file(other.source_path), other_sha)
            self.assert_redacted(r, ws)
        finally:
            other.cleanup()
        # Direct symlink source rejected.
        link = ws.work_root / "case-link.sqlite3"
        os.symlink(ws.source_path, link)
        r = self.diag(ws, link, baseline, trusted)
        self.assertEqual(self.codes(r), {"unsafe_workspace_path"})
        # Direct WAL/sidecar source rejected (D15/D17 boundary preserved).
        case = self.copy_case(ws, "wal")
        conn = sqlite3.connect(str(case), isolation_level=None)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA wal_autocheckpoint=0")
            conn.execute("SELECT count(*) FROM items").fetchone()
            r = self.diag(ws, case, baseline, trusted)
        finally:
            conn.close()
        self.assertEqual(r["health"], "rejected")
        self.assertEqual(self.codes(r), {"unsupported_sidecar"})
        self.assertEqual(r["checks"]["path_safety"], "pass")
        # Report publication protection and cleanup on injected failures.
        healthy = self.diag(ws, ws.source_path, baseline, trusted)
        target = d18.write_fts_report(ws, "existing", healthy)
        existing = target.read_bytes()
        with self.assertRaises(d18.FtsSafetyError):
            d18.write_fts_report(ws, "existing", healthy)
        self.assertEqual(target.read_bytes(), existing)

        def fail_stage(stage: str) -> None:
            if stage == "after_staging":
                raise d18.FtsSafetyError("injected")

        def fail_publish(stage: str) -> None:
            if stage == "after_publish":
                raise d18.FtsSafetyError("injected")

        for name, hook in (("stage", fail_stage), ("publish", fail_publish)):
            with self.assertRaises(d18.FtsSafetyError):
                d18.write_fts_report(ws, name, healthy, fault_hook=hook)
            self.assertFalse(os.path.lexists(ws.work_root / f"fts-report-{name}.json"))
        self.assertFalse(
            any(
                e.name.startswith(d18.REPORT_STAGING_PREFIX)
                for e in ws.work_root.iterdir()
            )
        )
        self.assertEqual(target.read_bytes(), existing)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_missing_fts5_capability_explicitly_unsupported(self) -> None:
        ws, baseline, trusted = self.make_ws()
        original = d18._fts5_available
        try:
            d18._fts5_available = lambda: False
            report = self.diag(ws, ws.source_path, baseline, trusted)
        finally:
            d18._fts5_available = original
        self.assertEqual(report["health"], "unsupported")
        self.assertIs(report["healthy"], False)
        self.assertEqual(self.codes(report), {"fts5_unavailable"})
        self.assertEqual(report["database"]["fts5_available"], False)
        self.assertEqual(report["checks"]["fts5_capability"], "fail")
        for key in (
            "fts_table",
            "index_rows",
            "match_queries",
            "deleted_zero_recall",
            "fts_internal_integrity",
        ):
            self.assertEqual(report["checks"][key], "not_run")
        self.assertEqual(report["database"]["fts_integrity_check"], "not_run")
        self.assertEqual(report["database"]["observed_index_rows"], None)
        self.assert_redacted(report, ws)
        # Mismatched/invalid expectation digest rejected.
        bad = copy.deepcopy(trusted)
        bad["fts_expected"]["queries"][0]["expected_count"] += 1
        r = self.diag(ws, ws.source_path, baseline, bad)
        self.assertEqual(self.codes(r), {"fts_expectation_invalid"})

    def test_match_errors_zero_recall_not_pass_and_incomplete_classification(self) -> None:
        ws, baseline, trusted = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        # 108 MATCH errors from inverted corruption: deleted zero recall must
        # not be reported pass (zero queries did not complete).
        case = self.copy_case(ws, "matcherr")
        self.mutate(
            case,
            lambda c: c.execute(
                "UPDATE items_fts_data SET block=CAST(x'deadbeef' AS BLOB) "
                "WHERE id=(SELECT max(id) FROM items_fts_data)"
            ),
        )
        r = self.diag(ws, case, baseline, trusted)
        self.assertEqual(self.codes(r), {"inverted_index_integrity_failed"})
        self.assertEqual(r["database"]["query_error_count"], 108)
        self.assertEqual(r["database"]["query_unavailable_count"], 0)
        self.assertEqual(r["database"]["deleted_query_count"], 7)
        self.assertEqual(r["database"]["deleted_observed_count"], 0)
        self.assertEqual(r["database"]["deleted_query_error_count"], 7)
        self.assertEqual(r["checks"]["deleted_zero_recall"], "not_run")
        self.assertEqual(r["checks"]["fts_internal_integrity"], "fail")
        self.assert_redacted(r, ws)

        # No deletion queries at all is distinct from failed zero recall:
        # healthy model with 0 deleted queries has deleted_zero_recall=not_run.
        ws0, baseline0, trusted0 = d18.create_fts_diagnosis_workspace(
            deleted_every=0
        )
        self.addCleanup(lambda: ws0.cleanup() if os.path.lexists(ws0.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        r0 = self.diag(ws0, ws0.source_path, baseline0, trusted0)
        self.assertEqual(r0["health"], "healthy")
        self.assertEqual(r0["database"]["deleted_query_count"], 0)
        self.assertEqual(r0["database"]["deleted_observed_count"], 0)
        self.assertEqual(r0["database"]["deleted_query_error_count"], 0)
        self.assertEqual(r0["checks"]["deleted_zero_recall"], "skipped")
        self.assertTrue(
            all(
                v == "pass"
                for k, v in r0["checks"].items()
                if k != "deleted_zero_recall"
            )
        )

        # Isolated copy creation/open/read/write failure or busy/ordinary I/O
        # is incomplete, never confirmed inverted-index corruption.
        for failure in ("mkdtemp", "busy", "io"):
            if failure == "mkdtemp":
                with mock.patch.object(
                    d18.tempfile,
                    "mkdtemp",
                    side_effect=OSError("secret /private/path disk I/O error"),
                ):
                    report = self.diag(
                        ws, ws.source_path, baseline, trusted
                    )
            elif failure == "busy":
                real_connect = d18.sqlite3.connect

                def busy_connect(*args, **kwargs):
                    first = args[0] if args else ""
                    if isinstance(first, str) and d18.ISOLATED_PREFIX in first:
                        raise sqlite3.OperationalError(
                            "database is locked secret /tmp/x"
                        )
                    return real_connect(*args, **kwargs)

                with mock.patch.object(
                    d18.sqlite3, "connect", side_effect=busy_connect
                ):
                    report = self.diag(ws, ws.source_path, baseline, trusted)
            else:
                real_connect = d18.sqlite3.connect

                def io_connect(*args, **kwargs):
                    first = args[0] if args else ""
                    if isinstance(first, str) and d18.ISOLATED_PREFIX in first:
                        raise sqlite3.OperationalError(
                            "disk I/O error secret /tmp/x"
                        )
                    return real_connect(*args, **kwargs)

                with mock.patch.object(
                    d18.sqlite3, "connect", side_effect=io_connect
                ):
                    report = self.diag(ws, ws.source_path, baseline, trusted)
            self.assertEqual(report["health"], "inconsistent", failure)
            self.assertEqual(
                self.codes(report), {"fts_integrity_check_incomplete"}, failure
            )
            self.assertEqual(
                report["database"]["fts_integrity_check"], "incomplete"
            )
            self.assertEqual(
                report["checks"]["fts_internal_integrity"], "not_run"
            )
            self.assertEqual(report["checks"]["index_rows"], "pass")
            self.assertEqual(report["checks"]["match_queries"], "pass")
            self.assertEqual(report["checks"]["deleted_zero_recall"], "pass")
            self.assertIs(report["healthy"], False)
            self.assert_redacted(report, ws)
            self.assertNotIn("secret", json.dumps(report, sort_keys=True))
            self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_stage_source_changes_strict_schema_and_cleanup_collisions(self) -> None:
        ws, baseline, trusted = self.make_ws()
        scope0 = mt.SCOPES[0]
        source_sha = cd.sha256_file(ws.source_path)
        original_d17 = d18.d17.diagnose_logical_database

        # Source switches to another generation after D17 returned healthy.
        def d17_then_mutate(*args, **kwargs):
            rep = original_d17(*args, **kwargs)
            conn = sqlite3.connect(str(ws.source_path), isolation_level=None)
            try:
                conn.execute(
                    "UPDATE items SET payload=? WHERE owner_id=? AND "
                    "character_id=? AND item_id=1",
                    ("between-stage-payload", scope0[0], scope0[1]),
                )
            finally:
                conn.close()
            return rep

        with mock.patch.object(
            d18.d17,
            "diagnose_logical_database",
            side_effect=d17_then_mutate,
        ):
            report = self.diag(ws, ws.source_path, baseline, trusted)
        self.assertEqual(report["health"], "inconsistent")
        self.assertIs(report["healthy"], False)
        self.assertIn("source_modified_during_diagnosis", self.codes(report))
        self.assertIs(report["database"]["source_unchanged"], False)
        self.assertEqual(report["database"]["source_sha256"], source_sha)
        self.assertEqual(report["checks"]["source_unchanged"], "fail")
        self.assert_redacted(report, ws)

        # Also cover D17 reported digest mismatch and late change during FTS
        # isolated check stage; both must keep failure and never healthy.
        ws2, baseline2, trusted2 = self.make_ws()
        source_sha2 = cd.sha256_file(ws2.source_path)

        def d17_report_mismatch(*args, **kwargs):
            rep = copy.deepcopy(original_d17(*args, **kwargs))
            rep["database"]["source_sha256"] = "0" * 64
            return rep

        with mock.patch.object(
            d18.d17,
            "diagnose_logical_database",
            side_effect=d17_report_mismatch,
        ):
            report_mismatch = self.diag(
                ws2, ws2.source_path, baseline2, trusted2
            )
        self.assertIn("source_modified_during_diagnosis", self.codes(report_mismatch))
        self.assertIs(report_mismatch["database"]["source_unchanged"], False)
        self.assertEqual(report_mismatch["database"]["source_sha256"], source_sha2)
        self.assert_redacted(report_mismatch, ws2)

        ws3, baseline3, trusted3 = self.make_ws()
        source_sha3 = cd.sha256_file(ws3.source_path)
        real_isolated = d18._fts_integrity_check_on_isolated_copy

        def isolated_then_mutate(ws_arg, source_arg):
            status = real_isolated(ws_arg, source_arg)
            conn = sqlite3.connect(str(ws3.source_path), isolation_level=None)
            try:
                conn.execute(
                    "UPDATE items SET payload=? WHERE owner_id=? AND "
                    "character_id=? AND item_id=2",
                    ("late-stage-payload", scope0[0], scope0[1]),
                )
            finally:
                conn.close()
            return status

        with mock.patch.object(
            d18,
            "_fts_integrity_check_on_isolated_copy",
            side_effect=isolated_then_mutate,
        ):
            report_late = self.diag(ws3, ws3.source_path, baseline3, trusted3)
        self.assertEqual(report_late["health"], "inconsistent")
        self.assertIn(
            "source_modified_during_diagnosis", self.codes(report_late)
        )
        self.assertIs(report_late["database"]["source_unchanged"], False)
        self.assertEqual(report_late["database"]["source_sha256"], source_sha3)
        self.assert_redacted(report_late, ws3)

        # Strict fixed FTS schema: drop UNINDEXED/tokenizer change rejected by
        # shared validator and D18 report (not just substring match).
        self.assertTrue(d18.fixed_fts_schema_matches(mt.FTS_DDL))
        self.assertFalse(
            d18.fixed_fts_schema_matches(
                mt.FTS_DDL.replace("owner_id UNINDEXED", "owner_id")
            )
        )
        self.assertFalse(
            d18.fixed_fts_schema_matches(
                mt.FTS_DDL.replace("tokenize='unicode61'", "tokenize='porter'")
            )
        )
        ws4, baseline4, trusted4 = self.make_ws()
        schema_case = self.copy_case(ws4, "schema")
        conn = sqlite3.connect(str(schema_case), isolation_level=None)
        try:
            conn.execute("PRAGMA writable_schema=ON")
            conn.execute(
                "UPDATE sqlite_master SET sql=? WHERE type='table' AND name='items_fts'",
                (mt.FTS_DDL.replace("owner_id UNINDEXED", "owner_id"),),
            )
            conn.execute("PRAGMA writable_schema=OFF")
        finally:
            conn.close()
        schema_report = self.diag(ws4, schema_case, baseline4, trusted4)
        self.assertEqual(schema_report["health"], "inconsistent")
        self.assertEqual(self.codes(schema_report), {"fts_schema_mismatch"})
        self.assertEqual(schema_report["checks"]["fts_table"], "fail")
        self.assertEqual(schema_report["checks"]["match_queries"], "not_run")
        self.assert_redacted(schema_report, ws4)

        # Work parent symlink rejected before mkdtemp; collision dir with
        # sentinel preserved and never unlinked.
        ws5, baseline5, trusted5 = self.make_ws()
        ws5_source_sha = cd.sha256_file(ws5.source_path)
        real_work = ws5.root / "work-real"
        ws5.work_root.rename(real_work)
        os.symlink(ws5.root / "exports", ws5.work_root)
        try:
            self.assertEqual(
                d18._fts_integrity_check_on_isolated_copy(
                    ws5, ws5.source_path
                ),
                "incomplete",
            )
            self.assertFalse(
                list((ws5.root / "exports").glob(d18.ISOLATED_PREFIX + "*"))
            )
        finally:
            os.unlink(ws5.work_root)
            real_work.rename(ws5.work_root)

        sentinel_dir = ws5.root / "iso-collision-dir"
        sentinel_dir.mkdir(0o700)
        sentinel = sentinel_dir / "existing-sentinel.txt"
        sentinel.write_bytes(b"KEEP-ME")
        sentinel_ino = os.lstat(sentinel).st_ino
        with mock.patch.object(
            d18.tempfile, "mkdtemp", return_value=str(sentinel_dir)
        ):
            self.assertEqual(
                d18._fts_integrity_check_on_isolated_copy(
                    ws5, ws5.source_path
                ),
                "incomplete",
            )
            collision_report = self.diag(
                ws5, ws5.source_path, baseline5, trusted5
            )
        self.assertEqual(sentinel.read_bytes(), b"KEEP-ME")
        self.assertEqual(os.lstat(sentinel).st_ino, sentinel_ino)
        self.assertFalse(os.path.lexists(sentinel_dir / d18.ISOLATED_COPY_NAME))
        self.assertEqual(self.codes(collision_report), {"fts_integrity_check_incomplete"})
        self.assertEqual(collision_report["health"], "inconsistent")
        self.assert_redacted(collision_report, ws5)
        os.unlink(sentinel)
        os.rmdir(sentinel_dir)
        self.assertEqual(cd.sha256_file(ws5.source_path), ws5_source_sha)

    def test_mixed_unicode_scope_isolation_expected_and_counterexamples(self) -> None:
        result = d18._scenario_mixed_unicode_scope_isolation()
        self.assertTrue(result["passed"], result["checks"])
        checks = result["checks"]
        for key in (
            "valid_fixed_corpus_expected_sets",
            "handwritten_feature_categories_covered",
            "same_count_wrong_id_detected",
            "wrong_scope_row_detected",
            "deleted_residual_detected",
            "duplicate_result_detected",
            "query_failure_not_zero_hit",
            "missing_fts5_not_passed",
            "source_and_readonly_protected",
            "report_redacted_validated",
        ):
            self.assertTrue(checks[key], key)
        report = result["diagnostic"]
        d18.validate_mixed_match_report(report)
        self.assertEqual(report["health"], "healthy")
        self.assertIs(report["healthy"], True)
        self.assertEqual(report["database"]["query_count"], 40)
        self.assertEqual(report["database"]["observed_query_count"], 40)
        self.assertEqual(report["database"]["zero_query_count"], 6)
        self.assertEqual(report["database"]["zero_observed_count"], 6)
        self.assertEqual(report["database"]["expected_rows_total"], 46)
        self.assertEqual(report["database"]["observed_rows_total"], 46)
        # Independent hand-written expectations key cases (not derived from DB).
        specs = {spec["query_id"]: spec for spec in d18.MIXED_QUERY_SPECS}
        self.assertEqual(specs["s0_cn_whole"]["expected_ids"], (1,))
        self.assertEqual(specs["s0_cn_cont_substr"]["expected_ids"], ())
        self.assertEqual(specs["s0_cn_cont_whole"]["expected_ids"], (4,))
        self.assertEqual(specs["s0_phrase_adj"]["expected_ids"], (2,))
        self.assertEqual(specs["s0_phrase_nonadj"]["expected_ids"], (5,))
        self.assertEqual(specs["s0_prefix_hel"]["expected_ids"], (1, 2))
        self.assertEqual(specs["s0_dia_cafe"]["expected_ids"], (1,))
        self.assertEqual(specs["s1_same_token"]["expected_ids"], (1, 2, 3))
        self.assertEqual(specs["s1_deleted_other_visible"]["expected_ids"], (3,))
        self.assertEqual(specs["s0_deleted_only"]["expected_ids"], ())
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        for token in (
            "记忆",
            "花园",
            "你好",
            "北京",
            "上海",
            "孤岛词",
            "hello",
            "café",
            "cafe",
            "naïve",
            "owner-alpha",
            "char-alpha",
            "SELECT ",
            "/",
            "\\",
        ):
            self.assertNotIn(token, serialized)
        # Strict validator rejects type/value/redaction/consistency mutations.
        for mutation in (
            lambda r: r.update({"healthy": False}),
            lambda r: r.update({"health": "inconsistent"}),
            lambda r: r["checks"].update({"scope_isolation": 1}),
            lambda r: r["database"].update({"query_mismatch_count": -1}),
            lambda r: r["database"].update({"fts5_available": False}),
            lambda r: r["database"].update({"source_unchanged": False}),
            lambda r: r["redaction"].update({"raw_content_exported": True}),
            lambda r: r.update({"format": "bad/format"}),
        ):
            mutated = copy.deepcopy(report)
            mutation(mutated)
            with self.assertRaises(d18.FtsValidationError):
                d18.validate_mixed_match_report(mutated)

    def test_mixed_query_failure_missing_fts5_and_readonly_guards(self) -> None:
        ws = lc.Workspace.create()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        mt.create_synthetic_source(
            ws, item_count_per_scope=5, deleted_every=0, with_fts=True
        )
        source_sha = cd.sha256_file(ws.source_path)
        valid = d18._create_mixed_case(ws, "mixed-valid")
        valid_sha = cd.sha256_file(valid)
        healthy = d18.diagnose_mixed_unicode_scope_matches(ws, valid)
        d18.validate_mixed_match_report(healthy)
        self.assertEqual(healthy["health"], "healthy")
        # Shadow corruption errors all MATCH calls, never treated as zero hits.
        failed = d18._create_mixed_case(ws, "mixed-fail")
        conn = sqlite3.connect(str(failed), isolation_level=None)
        try:
            conn.execute(
                "UPDATE items_fts_data SET block=CAST(x'deadbeef' AS BLOB) "
                "WHERE id=(SELECT max(id) FROM items_fts_data)"
            )
        finally:
            conn.close()
        report = d18.diagnose_mixed_unicode_scope_matches(ws, failed)
        d18.validate_mixed_match_report(report)
        self.assertEqual(report["health"], "inconsistent")
        self.assertIs(report["healthy"], False)
        self.assertEqual(report["database"]["query_error_count"], 40)
        self.assertEqual(report["database"]["observed_query_count"], 0)
        self.assertEqual(report["database"]["zero_observed_count"], 0)
        self.assertEqual(report["database"]["zero_leak_count"], 0)
        self.assertIs(report["checks"]["zero_recall"], False)
        self.assertIs(report["checks"]["all_queries_executed"], False)
        self.assertIs(report["checks"]["result_multiset_match"], False)
        text = json.dumps(report, ensure_ascii=False, sort_keys=True)
        for token in ("deadbeef", "secret", "sqlite", "/", "SELECT "):
            self.assertNotIn(token, text)
        # Missing FTS5 capability must be explicit unsupported, never passed.
        original = d18._fts5_available
        try:
            d18._fts5_available = lambda: False
            unsupported = d18.diagnose_mixed_unicode_scope_matches(ws, valid)
        finally:
            d18._fts5_available = original
        d18.validate_mixed_match_report(unsupported)
        self.assertEqual(unsupported["health"], "unsupported")
        self.assertIs(unsupported["healthy"], False)
        self.assertIs(unsupported["checks"]["fts5_capability"], False)
        self.assertEqual(unsupported["database"]["fts5_available"], False)
        self.assertIsNone(unsupported["database"]["query_count"])
        # Unsafe/outside path is rejected sanitized.
        outside = ws.root.parent / "outside-mixed.sqlite3"
        rejected = d18.diagnose_mixed_unicode_scope_matches(ws, outside)
        d18.validate_mixed_match_report(rejected)
        self.assertEqual(rejected["health"], "rejected")
        self.assertIs(rejected["healthy"], False)
        self.assertNotIn(str(ws.root), json.dumps(rejected, sort_keys=True))
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(valid), valid_sha)

    def test_mixed_report_validator_rejects_shrunk_specs_fake_zero_and_flipped_state(self) -> None:
        self.assertEqual(d18.MIXED_EXPECTED_QUERY_COUNT, 40)
        self.assertEqual(d18.MIXED_EXPECTED_ZERO_QUERY_COUNT, 6)
        self.assertEqual(d18.MIXED_EXPECTED_ROWS_TOTAL, 46)
        self.assertEqual(len(d18.MIXED_QUERY_SPECS), 40)
        self.assertEqual(
            sum(1 for s in d18.MIXED_QUERY_SPECS if not s["expected_ids"]), 6
        )
        self.assertEqual(
            sum(len(s["expected_ids"]) for s in d18.MIXED_QUERY_SPECS), 46
        )
        healthy = d18._scenario_mixed_unicode_scope_isolation()["diagnostic"]
        d18.validate_mixed_match_report(healthy)
        # All checks true and counts clean must not be re-labeled inconsistent.
        flipped = copy.deepcopy(healthy)
        flipped["health"] = "inconsistent"
        flipped["healthy"] = False
        with self.assertRaises(d18.FtsValidationError):
            d18.validate_mixed_match_report(flipped)
        # Shrunk 1/1 query totals (even with self-consistent checks) rejected.
        shrunk = copy.deepcopy(healthy)
        shrunk["database"].update(
            {
                "query_count": 1,
                "observed_query_count": 1,
                "query_error_count": 0,
                "query_mismatch_count": 0,
                "same_count_mismatch_count": 0,
                "duplicate_result_count": 0,
                "scope_filter_violation_count": 0,
                "zero_query_count": 0,
                "zero_observed_count": 0,
                "zero_leak_count": 0,
                "expected_rows_total": 0,
                "observed_rows_total": 0,
            }
        )
        with self.assertRaises(d18.FtsValidationError):
            d18.validate_mixed_match_report(shrunk)
        # Fake zero-hit counts / zero-leakage claims rejected.
        fake_zero = copy.deepcopy(healthy)
        fake_zero["database"].update(
            {
                "zero_query_count": 1,
                "zero_observed_count": 1,
                "zero_leak_count": 0,
            }
        )
        with self.assertRaises(d18.FtsValidationError):
            d18.validate_mixed_match_report(fake_zero)
        fake_zero_unobserved = copy.deepcopy(healthy)
        fake_zero_unobserved["health"] = "inconsistent"
        fake_zero_unobserved["healthy"] = False
        fake_zero_unobserved["database"].update(
            {
                "zero_observed_count": 0,
                "zero_leak_count": 0,
            }
        )
        fake_zero_unobserved["checks"]["zero_recall"] = False
        with self.assertRaises(d18.FtsValidationError):
            d18.validate_mixed_match_report(fake_zero_unobserved)
        fake_rows = copy.deepcopy(healthy)
        fake_rows["database"].update(
            {"expected_rows_total": 45, "observed_rows_total": 45}
        )
        with self.assertRaises(d18.FtsValidationError):
            d18.validate_mixed_match_report(fake_rows)
        # Inconsistent reports must remain validatable when counts/checks align.
        inconsistent = copy.deepcopy(healthy)
        inconsistent["health"] = "inconsistent"
        inconsistent["healthy"] = False
        inconsistent["checks"]["result_multiset_match"] = False
        inconsistent["database"].update(
            {
                "query_mismatch_count": 1,
                "same_count_mismatch_count": 1,
                "observed_rows_total": 46,
            }
        )
        d18.validate_mixed_match_report(inconsistent)
        # Query failure report with all queries errored stays validatable.
        ws = lc.Workspace.create()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        mt.create_synthetic_source(
            ws, item_count_per_scope=5, deleted_every=0, with_fts=True
        )
        failed_case = d18._create_mixed_case(ws, "mixed-valfail")
        conn = sqlite3.connect(str(failed_case), isolation_level=None)
        try:
            conn.execute(
                "UPDATE items_fts_data SET block=CAST(x'deadbeef' AS BLOB) "
                "WHERE id=(SELECT max(id) FROM items_fts_data)"
            )
        finally:
            conn.close()
        failed = d18.diagnose_mixed_unicode_scope_matches(ws, failed_case)
        d18.validate_mixed_match_report(failed)
        self.assertEqual(failed["health"], "inconsistent")
        self.assertEqual(failed["database"]["query_count"], 40)
        self.assertEqual(failed["database"]["zero_query_count"], 6)
        self.assertEqual(failed["database"]["expected_rows_total"], 46)
        self.assertEqual(failed["database"]["query_error_count"], 40)
        self.assertEqual(failed["database"]["observed_query_count"], 0)

    def test_cli_drill_json_cleanup_redaction_and_invalid_args(self) -> None:
        script = HERE / "fts_diagnostic_drill.py"
        result = subprocess.run(
            [sys.executable, "-B", "-W", "error", str(script), "drill"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=60,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, b"")
        report = json.loads(result.stdout.decode("utf-8"))
        self.assertEqual(report["status"], "ok")
        self.assertTrue(report["cleanup"]["workspace_removed"])
        for scenario in report["scenarios"].values():
            self.assertTrue(scenario["passed"])
        text = json.dumps(report, sort_keys=True)
        for token in ("owner-alpha", "activeitem", "/", "SELECT "):
            self.assertNotIn(token, text)
        for argv, expected_rc in (
            (["bogus"], 2),
            (["dri"], 2),
            (["drill", "extra"], 2),
            (["test", "--bad"], 2),
        ):
            bad = subprocess.run(
                [sys.executable, "-B", "-W", "error", str(script), *argv],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
            )
            self.assertEqual(bad.returncode, expected_rc)
            self.assertEqual(bad.stderr, b"")
            out = bad.stdout.decode("utf-8")
            self.assertNotIn("bogus", out)
            self.assertNotIn("extra", out)
            self.assertNotIn("--bad", out)
            parsed = json.loads(out)
            self.assertEqual(parsed["status"], "failed")


if __name__ == "__main__":
    unittest.main()
