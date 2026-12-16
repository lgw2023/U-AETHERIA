#!/usr/bin/env python3
"""D17 逻辑一致性诊断、可信基线/水位与 D16 快照联验测试。"""
from __future__ import annotations

import contextlib
import copy
import io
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

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import maintenance_drill as mt  # noqa: E402
import health_drill as h  # noqa: E402
import wal_snapshot_drill as d16  # noqa: E402
import logical_consistency_drill as d17  # noqa: E402


class LogicalConsistencyDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = lc.Workspace.create()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        return ws

    def make_source(
        self,
        ws: lc.Workspace,
        *,
        item_count_per_scope: int = 12,
        deleted_every: int = 7,
        with_baseline: bool = True,
    ) -> tuple[Path, Path | None, tuple[str, dict] | None]:
        mt.create_synthetic_source(
            ws,
            item_count_per_scope=item_count_per_scope,
            deleted_every=deleted_every,
            with_fts=False,
        )
        baseline = None
        trust = None
        if with_baseline:
            baseline, digest, watermark = d17.create_trusted_logical_baseline(
                ws,
                item_count_per_scope=item_count_per_scope,
                deleted_every=deleted_every,
                name="trusted",
            )
            trust = (digest, watermark)
        return ws.source_path, baseline, trust

    def diagnose(self, ws, db, baseline, trust, **kwargs):
        assert trust is not None
        return d17.diagnose_logical_database(
            ws,
            db,
            baseline_path=baseline,
            trusted_digest=trust[0],
            trusted_watermark=trust[1],
            **kwargs,
        )

    def copy_case(self, ws: lc.Workspace, name: str) -> Path:
        target = ws.work_root / f"case-{name}.sqlite3"
        target = cd.guard_direct_child_target(
            ws.root, ws.work_root, target, d17.LogicalSafetyError, sidecar_suffixes=()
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

    def diagnose_case(
        self,
        ws: lc.Workspace,
        baseline: Path,
        trust: tuple[str, dict],
        name: str,
        fn,
        *,
        expected_codes: set[str],
        forbidden: tuple[str, ...] = (),
    ) -> dict:
        case = self.copy_case(ws, name)
        self.mutate(case, fn)
        case_sha = cd.sha256_file(case)
        baseline_sha = cd.sha256_file(baseline)
        report = self.diagnose(ws, case, baseline, trust)
        d17.validate_logical_report(report)
        codes = {fault["code"] for fault in report["faults"]}
        self.assertTrue(expected_codes <= codes, codes)
        self.assertEqual(report["health"], "inconsistent")
        self.assertIs(report["healthy"], False)
        serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
        for text in forbidden + (
            "owner-alpha",
            "payload-owner",
            "activeitem",
            "/",
            "\\",
            "SELECT ",
            "sqlite",
            str(ws.root),
        ):
            self.assertNotIn(text, serialized)
        self.assertEqual(cd.sha256_file(case), case_sha)
        self.assertEqual(cd.sha256_file(baseline), baseline_sha)
        return report

    def test_healthy_baseline_watermark_and_strict_report_validation(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        source_sha = cd.sha256_file(source)
        baseline_sha = cd.sha256_file(baseline)
        report = self.diagnose(ws, source, baseline, trust)
        d17.validate_logical_report(report)
        self.assertEqual(report["health"], "healthy")
        self.assertIs(report["healthy"], True)
        self.assertEqual(report["faults"], [])
        self.assertEqual(report["fault_count"], 0)
        self.assertTrue(all(value == "pass" for value in report["checks"].values()))
        self.assertEqual(report["database"]["integrity_check"], "ok")
        self.assertEqual(report["database"]["foreign_key_check"], "ok")
        self.assertEqual(report["database"]["scope_count"], 6)
        self.assertEqual(report["database"]["observed_item_count"], 72)
        self.assertEqual(report["database"]["observed_deletion_count"], 6)
        self.assertEqual(
            report["database"]["baseline_watermark_max_version"], 2
        )
        self.assertEqual(
            report["database"]["observed_watermark_max_version"], 2
        )
        self.assertEqual(report["database"]["source_sha256"], source_sha)
        self.assertIs(report["database"]["source_unchanged"], True)
        self.assertEqual(report["baseline"]["item_count"], 72)
        self.assertEqual(report["baseline"]["deletion_count"], 6)
        self.assertEqual(report["baseline"]["scope_count"], 6)

        baseline_text = baseline.read_text(encoding="utf-8")
        report_text = json.dumps(report, ensure_ascii=False, sort_keys=True)
        for text in (
            "owner-alpha",
            "payload-owner",
            "activeitem",
            "item_id",
            "workspace_id",
            "operation_id",
            "SELECT ",
            "sqlite",
            "/",
            "\\",
        ):
            self.assertNotIn(text, baseline_text)
            self.assertNotIn(text, report_text)
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(baseline), baseline_sha)

        # Strict validator rejections.
        for bad in (None, [], "x", 1):
            with self.assertRaises(d17.LogicalValidationError):
                d17.validate_logical_report(bad)

        def reject(mutator, label: str) -> None:
            candidate = copy.deepcopy(report)
            mutator(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d17.LogicalValidationError):
                    d17.validate_logical_report(candidate)

        reject(lambda r: r.__setitem__("health", "inconsistent"), "health")
        reject(lambda r: r.__setitem__("healthy", 1), "healthy int")
        reject(lambda r: r.__setitem__("healthy", False), "healthy false")
        reject(lambda r: r.__setitem__("generated_at", "20261216"), "timestamp digits")
        reject(lambda r: r.__setitem__("generated_at", "2026-13-01T00:00:00Z"), "timestamp calendar")
        reject(lambda r: r.__setitem__("generated_at", "2026-12-16T00:00:00Z/x"), "timestamp slash")
        reject(lambda r: r.__setitem__("format_version", True), "version bool")
        reject(lambda r: r["redaction"].__setitem__("raw_content_exported", 0), "redaction 0")
        reject(lambda r: r["redaction"].__setitem__("item_or_scope_ids_exported", 1), "redaction 1")
        reject(lambda r: r["redaction"].__setitem__("sql_or_exception_text_exported", True), "redaction true")
        reject(lambda r: r["redaction"].__setitem__("policy", "other"), "redaction policy")
        reject(lambda r: r["database"].__setitem__("observed_item_count", True), "count bool")
        reject(lambda r: r["database"].__setitem__("observed_item_count", 72.0), "count float")
        reject(lambda r: r["database"].__setitem__("observed_item_count", -1), "count negative")
        reject(lambda r: r["database"].__setitem__("schema_version", True), "schema bool")
        reject(lambda r: r["database"].__setitem__("source_unchanged", 1), "source flag int")
        reject(lambda r: r["database"].__setitem__("source_sha256", "/path"), "source path")
        reject(lambda r: r["database"].__setitem__("integrity_check", 1), "physical type")
        reject(lambda r: r["database"].__setitem__("missing_row_count", 1), "healthy nonzero count")
        reject(lambda r: r["baseline"].__setitem__("item_count", 71), "baseline meta mismatch")
        reject(lambda r: r["baseline"].__setitem__("digest", "bad"), "baseline digest invalid")
        reject(lambda r: r.__setitem__("checks", []), "checks list")
        reject(lambda r: r["checks"].__setitem__("data_content", 1), "check int")
        reject(lambda r: r["checks"].__setitem__("data_content", "fail"), "healthy failed check")
        reject(lambda r: r.__setitem__("faults", [{"code": "data_mismatch"}]), "fault shape")
        reject(lambda r: r.__setitem__("fault_count", True), "fault count bool")
        reject(lambda r: r.__setitem__("fault_categories", [1]), "categories type")
        reject(lambda r: r.__setitem__("health", "unknown"), "health enum")
        reject(lambda r: r.__setitem__("baseline", []), "baseline type")
        reject(lambda r: r["database"].__setitem__("observed_item_count", [1]), "unhashable count")
        reject(lambda r: r.pop("checks"), "missing field")

        # Fault report strict fault type and consistency.
        case = self.copy_case(ws, "bad-search")
        self.mutate(
            case,
            lambda conn: conn.execute(
                "UPDATE items SET search_text='SENSITIVE' WHERE owner_id=? AND character_id=? AND item_id=2",
                (mt.SCOPES[0][0], mt.SCOPES[0][1]),
            ),
        )
        bad_report = self.diagnose(ws, case, baseline, trust)
        d17.validate_logical_report(bad_report)

        def reject_bad(mutator, label: str) -> None:
            candidate = copy.deepcopy(bad_report)
            mutator(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d17.LogicalValidationError):
                    d17.validate_logical_report(candidate)

        reject_bad(lambda r: r["faults"][0].__setitem__("retryable", 0), "fault retryable 0")
        reject_bad(lambda r: r["faults"][0].__setitem__("category", 1), "fault category type")
        reject_bad(
            lambda r: r["database"].__setitem__("search_text_mismatch_count", 0),
            "fault count zero",
        )
        reject_bad(
            lambda r: r["checks"].__setitem__("search_text", "pass"),
            "fault check pass",
        )
        reject_bad(
            lambda r: r["database"].__setitem__("source_unchanged", False),
            "source false no fault",
        )
        reject_bad(
            lambda r: r["database"].__setitem__("integrity_check", "failed"),
            "physical mismatch",
        )

    def test_content_search_deletion_residue_resurrection_physical_ok(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        scope0 = mt.SCOPES[0]
        source_sha = cd.sha256_file(source)

        data_report = self.diagnose_case(
            ws,
            baseline,
            trust,
            "data",
            lambda c: c.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? AND item_id=1",
                ("SECRET_D17_DATA", scope0[0], scope0[1]),
            ),
            expected_codes={"data_mismatch"},
            forbidden=("SECRET_D17_DATA",),
        )
        self.assertEqual(data_report["database"]["integrity_check"], "ok")
        self.assertEqual(data_report["database"]["foreign_key_check"], "ok")
        self.assertEqual(data_report["checks"]["data_content"], "fail")
        self.assertEqual(data_report["checks"]["search_text"], "pass")
        self.assertEqual(data_report["checks"]["tombstones"], "pass")

        search_report = self.diagnose_case(
            ws,
            baseline,
            trust,
            "search",
            lambda c: c.execute(
                "UPDATE items SET search_text=? WHERE owner_id=? AND character_id=? AND item_id=2",
                ("SECRET_D17_SEARCH", scope0[0], scope0[1]),
            ),
            expected_codes={"search_text_mismatch"},
            forbidden=("SECRET_D17_SEARCH",),
        )
        self.assertEqual(search_report["database"]["integrity_check"], "ok")
        self.assertEqual(search_report["database"]["foreign_key_check"], "ok")
        self.assertEqual(search_report["checks"]["search_text"], "fail")
        self.assertEqual(search_report["checks"]["data_content"], "pass")

        residue_report = self.diagnose_case(
            ws,
            baseline,
            trust,
            "residue",
            lambda c: c.execute(
                "UPDATE items SET payload=?, search_text=? WHERE owner_id=? AND character_id=? AND item_id=7",
                ("SECRET_D17_RESIDUE", "SECRET_D17_RESIDUE_SEARCH", scope0[0], scope0[1]),
            ),
            expected_codes={"deletion_residue"},
            forbidden=("SECRET_D17_RESIDUE", "SECRET_D17_RESIDUE_SEARCH"),
        )
        self.assertEqual(residue_report["database"]["integrity_check"], "ok")
        self.assertEqual(residue_report["database"]["foreign_key_check"], "ok")
        self.assertEqual(residue_report["checks"]["tombstones"], "fail")

        resurrect_report = self.diagnose_case(
            ws,
            baseline,
            trust,
            "resurrect",
            lambda c: c.execute(
                "UPDATE items SET state='active', payload=?, search_text=? "
                "WHERE owner_id=? AND character_id=? AND item_id=7",
                (
                    "SECRET_D17_REVIVED",
                    "SECRET_D17_REVIVED_SEARCH",
                    scope0[0],
                    scope0[1],
                ),
            ),
            expected_codes={"resurrection", "tombstone_mismatch"},
            forbidden=("SECRET_D17_REVIVED", "SECRET_D17_REVIVED_SEARCH"),
        )
        self.assertEqual(resurrect_report["database"]["integrity_check"], "ok")
        self.assertEqual(resurrect_report["database"]["foreign_key_check"], "ok")
        self.assertGreater(resurrect_report["database"]["resurrection_count"], 0)
        self.assertGreater(resurrect_report["database"]["tombstone_fault_count"], 0)

        tomb_missing = self.diagnose_case(
            ws,
            baseline,
            trust,
            "tomb-missing",
            lambda c: c.execute(
                "DELETE FROM deletions WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            ),
            expected_codes={"tombstone_mismatch"},
        )
        self.assertEqual(tomb_missing["database"]["integrity_check"], "ok")
        self.assertEqual(tomb_missing["database"]["foreign_key_check"], "ok")

        tomb_meta = self.diagnose_case(
            ws,
            baseline,
            trust,
            "tomb-meta",
            lambda c: c.execute(
                "UPDATE deletions SET operation_id=? WHERE owner_id=? AND character_id=? AND item_id=7",
                ("SECRET_D17_OP", scope0[0], scope0[1]),
            ),
            expected_codes={"tombstone_mismatch"},
            forbidden=("SECRET_D17_OP",),
        )
        self.assertEqual(tomb_meta["database"]["foreign_key_check"], "ok")
        self.assertEqual(cd.sha256_file(source), source_sha)

    def test_version_scope_rows_watermark_and_orphan_detection(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        scope0 = mt.SCOPES[0]
        scope1 = mt.SCOPES[1]
        source_sha = cd.sha256_file(source)

        regress = self.diagnose_case(
            ws,
            baseline,
            trust,
            "regress",
            lambda c: c.execute(
                "UPDATE items SET version=1 WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            ),
            expected_codes={"version_regression", "watermark_mismatch"},
        )
        self.assertEqual(regress["database"]["integrity_check"], "ok")
        self.assertEqual(regress["database"]["foreign_key_check"], "ok")
        self.assertGreater(regress["database"]["version_regression_count"], 0)

        diverge = self.diagnose_case(
            ws,
            baseline,
            trust,
            "diverge",
            lambda c: c.execute(
                "UPDATE items SET version=version+1 WHERE owner_id=? AND character_id=? AND item_id=2",
                (scope0[0], scope0[1]),
            ),
            expected_codes={"version_divergence"},
        )
        self.assertEqual(diverge["database"]["foreign_key_check"], "ok")
        self.assertGreater(diverge["database"]["version_divergence_count"], 0)

        def copy_scope_content(c: sqlite3.Connection) -> None:
            other = c.execute(
                "SELECT kind,payload,search_text,version,updated_at FROM items "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope1[0], scope1[1]),
            ).fetchone()
            c.execute(
                "UPDATE items SET kind=?,payload=?,search_text=?,version=?,updated_at=? "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                (*other, scope0[0], scope0[1]),
            )

        isolation = self.diagnose_case(
            ws,
            baseline,
            trust,
            "isolation",
            copy_scope_content,
            expected_codes={"scope_isolation_violation", "data_mismatch"},
        )
        self.assertEqual(isolation["database"]["integrity_check"], "ok")
        self.assertEqual(isolation["database"]["foreign_key_check"], "ok")
        self.assertGreater(isolation["database"]["scope_isolation_count"], 0)
        self.assertEqual(isolation["checks"]["scope_set"], "fail")

        # Same item ID mutation only affects its own scope; no cross-scope false match.
        single_scope = self.diagnose_case(
            ws,
            baseline,
            trust,
            "single-scope",
            lambda c: c.execute(
                "UPDATE items SET payload=? WHERE owner_id=? AND character_id=? AND item_id=1",
                ("SECRET_D17_ONE_SCOPE", scope0[0], scope0[1]),
            ),
            expected_codes={"data_mismatch"},
            forbidden=("SECRET_D17_ONE_SCOPE",),
        )
        self.assertEqual(single_scope["database"]["data_mismatch_count"], 1)
        self.assertEqual(single_scope["database"]["scope_isolation_count"], 0)

        row_missing = self.diagnose_case(
            ws,
            baseline,
            trust,
            "row-missing",
            lambda c: c.execute(
                "DELETE FROM items WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
            expected_codes={"row_missing", "watermark_mismatch"},
        )
        self.assertEqual(row_missing["database"]["foreign_key_check"], "ok")
        self.assertGreater(row_missing["database"]["missing_row_count"], 0)

        row_unexpected = self.diagnose_case(
            ws,
            baseline,
            trust,
            "row-unexpected",
            lambda c: c.execute(
                "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
                "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    scope0[0],
                    scope0[1],
                    9999,
                    "note",
                    "SECRET_D17_EXTRA",
                    "SECRET_D17_EXTRA_SEARCH",
                    "active",
                    1,
                    mt._updated_at(0, 9999),
                ),
            ),
            expected_codes={"row_unexpected"},
            forbidden=("SECRET_D17_EXTRA", "SECRET_D17_EXTRA_SEARCH"),
        )
        self.assertEqual(row_unexpected["database"]["integrity_check"], "ok")
        self.assertEqual(row_unexpected["database"]["foreign_key_check"], "ok")
        self.assertGreater(row_unexpected["database"]["unexpected_row_count"], 0)

        scope_mismatch = self.diagnose_case(
            ws,
            baseline,
            trust,
            "scope-mismatch",
            lambda c: c.execute(
                "INSERT INTO items(owner_id,character_id,item_id,kind,payload,"
                "search_text,state,version,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (
                    "extra-owner",
                    "extra-char",
                    1,
                    "note",
                    "SECRET_D17_EXTRA_SCOPE",
                    "SECRET_D17_EXTRA_SCOPE_SEARCH",
                    "active",
                    1,
                    mt._updated_at(0, 1),
                ),
            ),
            expected_codes={"scope_mismatch", "row_unexpected"},
            forbidden=("SECRET_D17_EXTRA_SCOPE", "SECRET_D17_EXTRA_SCOPE_SEARCH"),
        )
        self.assertEqual(scope_mismatch["database"]["foreign_key_check"], "ok")
        self.assertEqual(scope_mismatch["checks"]["scope_set"], "fail")

        def orphan_delete(c: sqlite3.Connection) -> None:
            c.execute("PRAGMA foreign_keys=OFF")
            c.execute(
                "DELETE FROM items WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            )

        orphan = self.diagnose_case(
            ws,
            baseline,
            trust,
            "orphan",
            orphan_delete,
            expected_codes={"row_missing", "tombstone_orphan"},
        )
        self.assertEqual(orphan["database"]["integrity_check"], "ok")
        self.assertEqual(orphan["database"]["foreign_key_check"], "failed")
        self.assertGreater(orphan["database"]["tombstone_orphan_count"], 0)
        self.assertEqual(cd.sha256_file(source), source_sha)

    def test_baseline_missing_invalid_mismatch_and_workspace_bind(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        baseline_obj = cd.strict_json_loads(baseline.read_text(encoding="utf-8"))
        source_sha = cd.sha256_file(source)

        for missing in (None, ws.work_root / "missing-baseline.json"):
            report = self.diagnose(ws, source, missing, trust)
            d17.validate_logical_report(report)
            self.assertEqual(report["health"], "rejected")
            self.assertEqual([f["code"] for f in report["faults"]], ["baseline_missing"])
            self.assertIsNone(report["baseline"])
            self.assertNotIn(str(ws.root), json.dumps(report))

        malformed_cases = {
            "malformed": b'{"format": "bad",',
            "duplicate": b'{"format":"a","format":"b"}',
            "non-object": b"[]",
        }
        for name, content in malformed_cases.items():
            path = ws.work_root / f"baseline-{name}.json"
            path.write_bytes(content)
            report = self.diagnose(ws, source, path, trust)
            d17.validate_logical_report(report)
            self.assertEqual(
                [f["code"] for f in report["faults"]], ["baseline_invalid"], name
            )

        def reject_invalid(mutator, label: str) -> None:
            candidate = copy.deepcopy(baseline_obj)
            mutator(candidate)
            path = ws.work_root / f"baseline-invalid-{label}.json"
            path.write_bytes(cd.json_bytes(candidate))
            report = self.diagnose(ws, source, path, trust)
            d17.validate_logical_report(report)
            with self.subTest(label=label):
                self.assertEqual(
                    [f["code"] for f in report["faults"]], ["baseline_invalid"]
                )
                self.assertEqual(report["health"], "rejected")

        reject_invalid(lambda b: b.__setitem__("format", "bad"), "format")
        reject_invalid(lambda b: b.__setitem__("format_version", True), "version-bool")
        reject_invalid(lambda b: b.__setitem__("synthetic_only", 0), "synthetic")
        reject_invalid(lambda b: b.__setitem__("model_format", "bad"), "model")
        reject_invalid(lambda b: b.__setitem__("schema_version", 2), "schema")
        reject_invalid(lambda b: b.__setitem__("created_at", "20261216"), "time-digits")
        reject_invalid(lambda b: b.__setitem__("created_at", "2026-13-01T00:00:00Z"), "time-calendar")
        reject_invalid(lambda b: b.__setitem__("workspace_authority_sha256", "bad"), "authority-hex")
        reject_invalid(lambda b: b.__setitem__("scopes", []), "empty-scopes")
        reject_invalid(lambda b: b["watermark"].__setitem__("item_count", 71), "watermark-tamper")
        reject_invalid(lambda b: b.__setitem__("baseline_digest", "0" * 64), "digest-tamper")
        reject_invalid(
            lambda b: b["scopes"][0]["items"][0].__setitem__("state", "unknown"),
            "item-state",
        )
        reject_invalid(
            lambda b: b["scopes"][0]["items"].reverse(),
            "items-order",
        )
        reject_invalid(
            lambda b: b["scopes"][0]["items"][0].__setitem__("payload_digest", None),
            "active-payload-digest",
        )
        reject_invalid(
            lambda b: b["scopes"][0].__setitem__("scope_token", "bad"),
            "scope-token",
        )

        # Valid baseline from another workspace -> baseline_mismatch.
        other_ws = self.make_ws()
        mt.create_synthetic_source(
            other_ws, item_count_per_scope=4, deleted_every=2, with_fts=False
        )
        other_baseline, _od, _ow = d17.create_trusted_logical_baseline(
            other_ws, item_count_per_scope=4, deleted_every=2, name="other"
        )
        foreign = ws.work_root / "baseline-foreign.json"
        foreign.write_bytes(other_baseline.read_bytes())
        report_foreign = self.diagnose(ws, source, foreign, trust)
        d17.validate_logical_report(report_foreign)
        self.assertEqual(
            [f["code"] for f in report_foreign["faults"]], ["baseline_mismatch"]
        )
        self.assertNotIn(other_ws.workspace_id, json.dumps(report_foreign))
        self.assertNotIn(ws.workspace_id, json.dumps(report_foreign))

        # Baseline path alias rejected without following target.
        baseline_link = ws.work_root / "baseline-link.json"
        os.symlink(baseline, baseline_link)
        try:
            report_link = self.diagnose(ws, source, baseline_link, trust)
            d17.validate_logical_report(report_link)
            self.assertEqual(
                [f["code"] for f in report_link["faults"]],
                ["unsafe_workspace_path"],
            )
            self.assertEqual(report_link["checks"]["path_safety"], "fail")
            self.assertEqual(report_link["checks"]["baseline"], "fail")
        finally:
            baseline_link.unlink()

        # Writing existing baseline refused, invalid parameters rejected.
        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_baseline(ws, "trusted", baseline_obj)
        for bad_params in (
            {"item_count_per_scope": 0},
            {"item_count_per_scope": True},
            {"deleted_every": -1},
            {"trusted_revisions": {("owner-alpha", "char-alpha", 7): 2}},
            {"trusted_revisions": {("owner-alpha", "char-alpha", 999): 2}},
            {"trusted_revisions": {"bad": 2}},
        ):
            with self.subTest(bad_params=bad_params):
                with self.assertRaises(d17.LogicalValidationError):
                    d17.build_logical_baseline(ws, **bad_params)
        self.assertEqual(cd.sha256_file(source), source_sha)

    def test_db_version_authority_scope_sidecar_path_rejections(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        source_sha = cd.sha256_file(source)

        missing = ws.work_root / "missing.sqlite3"
        report_missing = self.diagnose(ws, missing, baseline, trust)
        d17.validate_logical_report(report_missing)
        self.assertEqual(report_missing["health"], "rejected")
        self.assertEqual(
            [f["code"] for f in report_missing["faults"]], ["database_unreadable"]
        )

        link = ws.work_root / "db-link.sqlite3"
        os.symlink(source, link)
        try:
            report_link = self.diagnose(ws, link, baseline, trust)
            d17.validate_logical_report(report_link)
            self.assertEqual(
                [f["code"] for f in report_link["faults"]],
                ["unsafe_workspace_path"],
            )
        finally:
            link.unlink()

        hard = ws.work_root / "db-hard.sqlite3"
        os.link(source, hard)
        try:
            report_hard = self.diagnose(ws, hard, baseline, trust)
            d17.validate_logical_report(report_hard)
            self.assertEqual(
                [f["code"] for f in report_hard["faults"]],
                ["unsafe_workspace_path"],
            )
        finally:
            hard.unlink()

        parent_link = ws.work_root / "parent-link"
        os.symlink(ws.root.parent, parent_link)
        try:
            report_parent = self.diagnose(
                ws, parent_link / "outside-d17.sqlite3", baseline, trust
            )
            d17.validate_logical_report(report_parent)
            self.assertEqual(
                [f["code"] for f in report_parent["faults"]],
                ["unsafe_workspace_path"],
            )
        finally:
            parent_link.unlink()

        sidecar_case = self.copy_case(ws, "sidecar")
        sidecar = Path(str(sidecar_case) + "-wal")
        sidecar.write_bytes(b"WAL-SIDECAR")
        side_sha = cd.sha256_file(sidecar)
        report_side = self.diagnose(ws, sidecar_case, baseline, trust)
        d17.validate_logical_report(report_side)
        self.assertEqual(
            [f["code"] for f in report_side["faults"]], ["unsupported_sidecar"]
        )
        self.assertEqual(cd.sha256_file(sidecar), side_sha)
        os.unlink(sidecar)

        header_case = self.copy_case(ws, "wal-header")
        raw = bytearray(header_case.read_bytes())
        raw[18] = 2
        raw[19] = 2
        header_case.write_bytes(raw)
        report_header = self.diagnose(ws, header_case, baseline, trust)
        d17.validate_logical_report(report_header)
        self.assertEqual(
            [f["code"] for f in report_header["faults"]], ["unsupported_sidecar"]
        )

        corrupt_header = self.copy_case(ws, "bad-header")
        corrupted = bytearray(corrupt_header.read_bytes())
        corrupted[:16] = b"not-sqlite-head!"
        corrupt_header.write_bytes(corrupted)
        report_corrupt = self.diagnose(ws, corrupt_header, baseline, trust)
        d17.validate_logical_report(report_corrupt)
        self.assertEqual(
            [f["code"] for f in report_corrupt["faults"]], ["database_unreadable"]
        )

        version_case = self.copy_case(ws, "version")
        self.mutate(
            version_case,
            lambda conn: conn.execute("PRAGMA user_version=2"),
        )
        report_version = self.diagnose(ws, version_case, baseline, trust)
        d17.validate_logical_report(report_version)
        self.assertEqual(report_version["health"], "inconsistent")
        self.assertIn(
            "model_version_mismatch",
            [f["code"] for f in report_version["faults"]],
        )
        self.assertEqual(report_version["database"]["integrity_check"], "ok")
        self.assertEqual(report_version["database"]["foreign_key_check"], "ok")

        format_case = self.copy_case(ws, "format")
        self.mutate(
            format_case,
            lambda conn: conn.execute(
                "UPDATE maint_meta SET value='bad-format' WHERE key='format'"
            ),
        )
        report_format = self.diagnose(ws, format_case, baseline, trust)
        d17.validate_logical_report(report_format)
        self.assertIn(
            "model_version_mismatch",
            [f["code"] for f in report_format["faults"]],
        )

        authority_case = self.copy_case(ws, "authority")
        self.mutate(
            authority_case,
            lambda conn: conn.execute(
                "UPDATE maint_meta SET value=? WHERE key='nonce'",
                ("0" * 32,),
            ),
        )
        report_authority = self.diagnose(ws, authority_case, baseline, trust)
        d17.validate_logical_report(report_authority)
        self.assertEqual(report_authority["health"], "inconsistent")
        self.assertIn(
            "authority_mismatch",
            [f["code"] for f in report_authority["faults"]],
        )
        self.assertEqual(report_authority["database"]["foreign_key_check"], "ok")
        self.assertEqual(cd.sha256_file(source), source_sha)

    def test_d16_snapshot_handoff_and_direct_wal_rejection(self) -> None:
        ws = d16.create_wal_snapshot_workspace()
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        source = d16.create_wal_source(ws)
        self.addCleanup(source.close)
        scope0 = mt.SCOPES[0]
        scope1 = mt.SCOPES[1]
        baseline_a, digest_a, watermark_a = d17.create_trusted_logical_baseline(
            ws,
            name="baseline-a",
            trusted_revisions={(scope0[0], scope0[1], 1): 2},
        )
        baseline_b, digest_b, watermark_b = d17.create_trusted_logical_baseline(
            ws,
            name="baseline-b",
            trusted_revisions={
                (scope0[0], scope0[1], 1): 2,
                (scope1[0], scope1[1], 2): 2,
            },
        )
        baseline_default, digest_default, watermark_default = (
            d17.create_trusted_logical_baseline(ws, name="baseline-default")
        )
        trust_a = (digest_a, watermark_a)
        trust_b = (digest_b, watermark_b)
        trust_default = (digest_default, watermark_default)
        source_main = cd.sha256_file(source.source_path)
        direct = self.diagnose(ws, source.source_path, baseline_a, trust_a)
        d17.validate_logical_report(direct)
        self.assertEqual(direct["health"], "rejected")
        self.assertEqual(
            [f["code"] for f in direct["faults"]], ["unsupported_sidecar"]
        )

        with d16.open_wal_snapshot(ws, source.source_path) as session:
            fixed = session.capture("logical-a")
            d16.validate_snapshot_report(fixed.report)
            report_a = self.diagnose(ws, fixed.path, baseline_a, trust_a)
            d17.validate_logical_report(report_a)
            self.assertEqual(report_a["health"], "healthy")
            self.assertEqual(report_a["database"]["integrity_check"], "ok")
            self.assertEqual(report_a["database"]["foreign_key_check"], "ok")
            self.assertEqual(
                report_a["database"]["source_sha256"], cd.sha256_file(fixed.path)
            )
            report_default = self.diagnose(
                ws, fixed.path, baseline_default, trust_default
            )
            d17.validate_logical_report(report_default)
            self.assertEqual(report_default["health"], "inconsistent")
            self.assertIn(
                "version_divergence",
                [f["code"] for f in report_default["faults"]],
            )
            self.assertIn(
                "data_mismatch", [f["code"] for f in report_default["faults"]]
            )
            writer = d16._connect_rw(source.source_path)
            try:
                writer.execute("PRAGMA wal_autocheckpoint=0")
                values = d16._trusted_revision_values(1, scope1, 2, 2)
                writer.execute("BEGIN IMMEDIATE")
                writer.execute(
                    "UPDATE items SET kind=?, payload=?, search_text=?, version=?, "
                    "updated_at=? WHERE owner_id=? AND character_id=? AND item_id=? "
                    "AND state='active'",
                    (*values, scope1[0], scope1[1], 2),
                )
                writer.execute("COMMIT")
            finally:
                writer.close()
            fixed_later = session.capture("logical-b-fixed")
            report_b_old = self.diagnose(
                ws, fixed_later.path, baseline_b, trust_b
            )
            d17.validate_logical_report(report_b_old)
            self.assertEqual(report_b_old["health"], "inconsistent")
            self.assertIn(
                "version_regression",
                [f["code"] for f in report_b_old["faults"]],
            )

        with d16.open_wal_snapshot(ws, source.source_path) as next_session:
            next_snapshot = next_session.capture("logical-c")
            d16.validate_snapshot_report(next_snapshot.report)
            report_b_next = self.diagnose(
                ws, next_snapshot.path, baseline_b, trust_b
            )
            d17.validate_logical_report(report_b_next)
            self.assertEqual(report_b_next["health"], "healthy")
            report_a_next = self.diagnose(
                ws, next_snapshot.path, baseline_a, trust_a
            )
            d17.validate_logical_report(report_a_next)
            self.assertEqual(report_a_next["health"], "inconsistent")
            self.assertIn(
                "version_divergence",
                [f["code"] for f in report_a_next["faults"]],
            )
            for report in (report_a, report_b_next):
                text = json.dumps(report, ensure_ascii=False, sort_keys=True)
                self.assertNotIn("owner-alpha", text)
                self.assertNotIn("payload-owner", text)
                self.assertNotIn("/", text)
                self.assertNotIn("\\", text)
        self.assertEqual(cd.sha256_file(source.source_path), source_main)

    def test_malformed_observations_strict_types_duplicates_and_residue_once(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        source_sha = cd.sha256_file(source)
        baseline_sha = cd.sha256_file(baseline)
        scope0 = mt.SCOPES[0]

        def assert_malformed(
            name: str,
            fn,
            *,
            forbidden: tuple[str, ...] = (),
            expect_physical_ok: bool = True,
        ) -> None:
            case = self.copy_case(ws, name)
            self.mutate(case, fn)
            conn = cd.connect_readonly(case, timeout=0.25)
            try:
                integrity, fk = cd.sqlite_health(conn)
            finally:
                conn.close()
            if expect_physical_ok:
                self.assertEqual(integrity, ["ok"], name)
                self.assertEqual(fk, [], name)
            report = self.diagnose(ws, case, baseline, trust)
            d17.validate_logical_report(report)
            self.assertEqual(report["health"], "rejected", name)
            self.assertEqual(
                [f["code"] for f in report["faults"]],
                ["malformed_observation"],
                name,
            )
            self.assertIs(report["healthy"], False)
            self.assertEqual(report["checks"]["source_readonly"], "pass")
            text = json.dumps(report, ensure_ascii=False, sort_keys=True)
            for token in forbidden + (
                "owner-alpha",
                "payload-owner",
                "activeitem",
                str(ws.root),
                "/",
                "\\",
                "SELECT ",
                "sqlite",
            ):
                self.assertNotIn(token, text)
            published = d17.write_logical_report(ws, f"malformed-{name}", report)
            parsed = cd.strict_json_loads(published.read_text(encoding="utf-8"))
            d17.validate_logical_report(parsed)
            self.assertEqual(parsed, report)
            self.assertEqual(cd.sha256_file(source), source_sha)
            self.assertEqual(cd.sha256_file(baseline), baseline_sha)

        assert_malformed(
            "fractional-version",
            lambda c: c.execute(
                "UPDATE items SET version=1.5 WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
        )
        assert_malformed(
            "fractional-updated",
            lambda c: c.execute(
                "UPDATE items SET updated_at=10.5 WHERE owner_id=? AND character_id=? AND item_id=2",
                (scope0[0], scope0[1]),
            ),
        )
        assert_malformed(
            "negative-updated",
            lambda c: c.execute(
                "UPDATE items SET updated_at=-1 WHERE owner_id=? AND character_id=? AND item_id=2",
                (scope0[0], scope0[1]),
            ),
        )
        assert_malformed(
            "fractional-item-id",
            lambda c: c.execute(
                "UPDATE items SET item_id=1.5 WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
        )
        assert_malformed(
            "fractional-deleted-at",
            lambda c: c.execute(
                "UPDATE deletions SET deleted_at=10.5 WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            ),
        )
        assert_malformed(
            "negative-deleted-at",
            lambda c: c.execute(
                "UPDATE deletions SET deleted_at=-1 WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            ),
        )
        assert_malformed(
            "blob-kind",
            lambda c: c.execute(
                "UPDATE items SET kind=CAST('SENSITIVE_KIND_BLOB' AS BLOB) "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
            forbidden=("SENSITIVE_KIND_BLOB",),
        )
        assert_malformed(
            "blob-payload-search",
            lambda c: c.execute(
                "UPDATE items SET payload=CAST('SENSITIVE_PAYLOAD_BLOB' AS BLOB), "
                "search_text=CAST('SENSITIVE_SEARCH_BLOB' AS BLOB) "
                "WHERE owner_id=? AND character_id=? AND item_id=2",
                (scope0[0], scope0[1]),
            ),
            forbidden=("SENSITIVE_PAYLOAD_BLOB", "SENSITIVE_SEARCH_BLOB"),
        )
        assert_malformed(
            "blob-owner",
            lambda c: c.execute(
                "UPDATE items SET owner_id=CAST('SENSITIVE_OWNER_BLOB' AS BLOB) "
                "WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
            forbidden=("SENSITIVE_OWNER_BLOB",),
        )
        assert_malformed(
            "blob-operation",
            lambda c: c.execute(
                "UPDATE deletions SET operation_id=CAST('SENSITIVE_OPERATION_BLOB' AS BLOB) "
                "WHERE owner_id=? AND character_id=? AND item_id=7",
                (scope0[0], scope0[1]),
            ),
            forbidden=("SENSITIVE_OPERATION_BLOB",),
        )
        assert_malformed(
            "invalid-state",
            lambda c: (
                c.execute("PRAGMA ignore_check_constraints=ON"),
                c.execute(
                    "UPDATE items SET state=? WHERE owner_id=? AND character_id=? AND item_id=1",
                    ("zombie-SENSITIVE", scope0[0], scope0[1]),
                ),
            ),
            forbidden=("zombie-SENSITIVE",),
        )
        assert_malformed(
            "blob-metadata",
            lambda c: c.execute(
                "UPDATE maint_meta SET value=CAST('SENSITIVE_META_BLOB' AS BLOB) WHERE key='format'"
            ),
            forbidden=("SENSITIVE_META_BLOB",),
        )
        assert_malformed(
            "invalid-utf8-text",
            lambda c: c.execute(
                "UPDATE items SET payload=CAST(x'fffe' AS TEXT) "
                "WHERE owner_id=? AND character_id=? AND item_id=2",
                (scope0[0], scope0[1]),
            ),
            forbidden=("\ufffd",),
            expect_physical_ok=False,
        )

        # Strict parser direct checks: duplicate keys and fractional/negative types
        # must raise fixed malformed exception without coercion or raw values.
        valid_item = ("owner-alpha", "char-alpha", 1, "note", "p", "s", "active", 1, 0)
        valid_deletion = ("owner-alpha", "char-alpha", 7, 1, "op")
        with self.assertRaises(d17._MalformedObservation):
            d17._parse_observed_items([valid_item, valid_item])
        with self.assertRaises(d17._MalformedObservation):
            d17._parse_observed_deletions([valid_deletion, valid_deletion])
        with self.assertRaises(d17._MalformedObservation):
            d17._parse_observed_meta([("format", "a"), ("format", "b")])
        for bad_item in (
            ("owner-alpha", "char-alpha", 1.5, "note", "p", "s", "active", 1, 0),
            ("owner-alpha", "char-alpha", 1, "note", "p", "s", "active", 1.5, 0),
            ("owner-alpha", "char-alpha", 1, "note", "p", "s", "active", 1, -1.0),
            ("owner-alpha", "char-alpha", 1, b"blob", "p", "s", "active", 1, 0),
            ("owner-alpha", "char-alpha", 1, "note", "p", "s", b"active", 1, 0),
        ):
            with self.assertRaises(d17._MalformedObservation):
                d17._parse_observed_items([bad_item])
        for bad_deletion in (
            ("owner-alpha", "char-alpha", 7.0, 1, "op"),
            ("owner-alpha", "char-alpha", 7, 1.0, "op"),
            ("owner-alpha", "char-alpha", 7, -1, "op"),
            ("owner-alpha", "char-alpha", 7, 1, b"op"),
        ):
            with self.assertRaises(d17._MalformedObservation):
                d17._parse_observed_deletions([bad_deletion])

        # exp active -> observed deleted with residue counts deletion_residue once.
        residue_case = self.copy_case(ws, "active-to-deleted")
        self.mutate(
            residue_case,
            lambda c: c.execute(
                "UPDATE items SET state='deleted' WHERE owner_id=? AND character_id=? AND item_id=1",
                (scope0[0], scope0[1]),
            ),
        )
        residue_report = self.diagnose(ws, residue_case, baseline, trust)
        d17.validate_logical_report(residue_report)
        self.assertEqual(residue_report["health"], "inconsistent")
        self.assertEqual(residue_report["database"]["integrity_check"], "ok")
        self.assertEqual(residue_report["database"]["foreign_key_check"], "ok")
        self.assertEqual(residue_report["database"]["deletion_residue_count"], 1)
        codes = {f["code"] for f in residue_report["faults"]}
        self.assertIn("deletion_residue", codes)
        self.assertIn("tombstone_mismatch", codes)
        self.assertNotIn("resurrection", codes)
        self.assertGreaterEqual(residue_report["database"]["tombstone_fault_count"], 1)
        pub = d17.write_logical_report(ws, "active-to-deleted", residue_report)
        d17.validate_logical_report(
            cd.strict_json_loads(pub.read_text(encoding="utf-8"))
        )
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(baseline), baseline_sha)

    def test_baseline_trust_binding_rejects_replacement_and_rewrite(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        digest, watermark = trust
        original_bytes = baseline.read_bytes()
        original_sha = cd.sha256_file(baseline)
        source_sha = cd.sha256_file(source)

        report = self.diagnose(ws, source, baseline, trust)
        d17.validate_logical_report(report)
        self.assertEqual(report["health"], "healthy")

        def assert_trust_rejected(
            name: str,
            *,
            digest_arg,
            watermark_arg,
            baseline_path: Path | None = None,
            expected_code: str = "baseline_trust_mismatch",
        ) -> dict:
            target_baseline = baseline_path or baseline
            result = d17.diagnose_logical_database(
                ws,
                source,
                baseline_path=target_baseline,
                trusted_digest=digest_arg,
                trusted_watermark=watermark_arg,
            )
            d17.validate_logical_report(result)
            self.assertEqual(result["health"], "rejected", name)
            self.assertEqual(
                [f["code"] for f in result["faults"]], [expected_code], name
            )
            self.assertIs(result["healthy"], False)
            self.assertIsNone(result["baseline"])
            text = json.dumps(result, ensure_ascii=False, sort_keys=True)
            self.assertNotIn(str(ws.root), text)
            self.assertNotIn("/", text)
            self.assertNotIn("\\", text)
            published = d17.write_logical_report(ws, f"trust-{name}", result)
            d17.validate_logical_report(
                cd.strict_json_loads(published.read_text(encoding="utf-8"))
            )
            return result

        assert_trust_rejected("missing-both", digest_arg=None, watermark_arg=None)
        assert_trust_rejected("missing-digest", digest_arg=None, watermark_arg=watermark)
        assert_trust_rejected(
            "missing-watermark", digest_arg=digest, watermark_arg=None
        )
        assert_trust_rejected("wrong-digest", digest_arg="0" * 64, watermark_arg=watermark)
        assert_trust_rejected(
            "wrong-watermark",
            digest_arg=digest,
            watermark_arg={**watermark, "item_count": watermark["item_count"] + 1},
        )
        for label, bad_digest, bad_watermark in (
            ("digest-bool", True, watermark),
            ("digest-int", 1, watermark),
            ("digest-short", "abc", watermark),
            ("watermark-list", digest, []),
            ("watermark-bool", digest, {**watermark, "item_count": True}),
            ("watermark-float", digest, {**watermark, "item_count": 1.0}),
            ("watermark-negative", digest, {**watermark, "item_count": -1}),
            (
                "watermark-missing-key",
                digest,
                {k: v for k, v in watermark.items() if k != "scope_count"},
            ),
        ):
            with self.subTest(label=label):
                assert_trust_rejected(
                    label, digest_arg=bad_digest, watermark_arg=bad_watermark
                )

        # Replace same-workspace baseline file with another valid baseline whose
        # authority/self-digest are recomputed and valid; external trust rejects it.
        scope0 = mt.SCOPES[0]
        alt_baseline, alt_digest, alt_watermark = d17.create_trusted_logical_baseline(
            ws,
            name="alternate",
            trusted_revisions={(scope0[0], scope0[1], 1): 2},
        )
        alt_obj = cd.strict_json_loads(alt_baseline.read_text(encoding="utf-8"))
        self.assertEqual(alt_obj["baseline_digest"], alt_digest)
        self.assertEqual(alt_obj["watermark"], alt_watermark)
        self.assertEqual(alt_obj["workspace_authority_sha256"], cd.strict_json_loads(original_bytes)["workspace_authority_sha256"])
        baseline.write_bytes(alt_baseline.read_bytes())
        # Structurally valid and self-consistent file alone is not trust.
        d17.load_logical_baseline(ws, baseline)
        assert_trust_rejected(
            "replaced-valid-baseline", digest_arg=digest, watermark_arg=watermark
        )
        # The alternative's own external trust is accepted (not a trust rejection);
        # source still lacks revision 2 so it is logically inconsistent.
        alt_report = self.diagnose(ws, source, baseline, (alt_digest, alt_watermark))
        d17.validate_logical_report(alt_report)
        self.assertEqual(alt_report["health"], "inconsistent")
        baseline.write_bytes(original_bytes)

        # Modify content and recompute the baseline's self-digest; internal digest
        # validation passes but the external trust anchor still rejects.
        modified = cd.strict_json_loads(original_bytes)
        modified["created_at"] = "2030-01-01T00:00:00Z"
        modified["baseline_digest"] = d17._canonical_digest(
            {k: v for k, v in modified.items() if k != "baseline_digest"}
        )
        baseline.write_bytes(cd.json_bytes(modified))
        d17.load_logical_baseline(ws, baseline)
        assert_trust_rejected(
            "rewritten-self-digest", digest_arg=digest, watermark_arg=watermark
        )
        baseline.write_bytes(original_bytes)

        # Deeply nested malformed baseline JSON triggers RecursionError internally
        # and must be rejected as baseline_invalid with a valid publishable report.
        deep = ws.work_root / "baseline-deep.json"
        deep.write_bytes(b"[" * 2500 + b"]" * 2500)
        deep_report = self.diagnose(ws, source, deep, trust)
        d17.validate_logical_report(deep_report)
        self.assertEqual(deep_report["health"], "rejected")
        self.assertEqual(
            [f["code"] for f in deep_report["faults"]], ["baseline_invalid"]
        )
        self.assertIsNone(deep_report["baseline"])
        published = d17.write_logical_report(ws, "deep-baseline", deep_report)
        d17.validate_logical_report(
            cd.strict_json_loads(published.read_text(encoding="utf-8"))
        )
        self.assertEqual(cd.sha256_file(source), source_sha)
        self.assertEqual(cd.sha256_file(baseline), original_sha)

    def test_report_writer_safety_and_consistency_rejections(self) -> None:
        ws = self.make_ws()
        source, baseline, trust = self.make_source(ws)
        assert baseline is not None and trust is not None
        report = self.diagnose(ws, source, baseline, trust)
        d17.validate_logical_report(report)
        existing = d17.write_logical_report(ws, "existing", report)
        existing_bytes = existing.read_bytes()
        existing_sha = cd.sha256_file(existing)
        source_sha = cd.sha256_file(source)

        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_report(ws, "existing", report)
        self.assertEqual(existing.read_bytes(), existing_bytes)

        staging = ws.work_root / f"{d17.REPORT_STAGING_PREFIX}report-collision.json"
        staging.write_bytes(b"PREEXISTING")
        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_report(ws, "collision", report)
        self.assertEqual(staging.read_bytes(), b"PREEXISTING")
        self.assertFalse(os.path.lexists(ws.work_root / "logical-report-collision.json"))
        staging.unlink()

        def fail_staging(stage: str) -> None:
            if stage == "after_staging_write":
                raise d17.LogicalSafetyError("injected")

        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_report(
                ws, "inject", report, fault_hook=fail_staging
            )
        self.assertFalse(os.path.lexists(ws.work_root / "logical-report-inject.json"))
        self.assertFalse(
            any(
                entry.name.startswith(d17.REPORT_STAGING_PREFIX)
                and "inject" in entry.name
                for entry in ws.work_root.iterdir()
            )
        )

        def interrupt(stage: str) -> None:
            if stage == "after_staging_write":
                raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            d17.write_logical_report(
                ws, "interrupt", report, fault_hook=interrupt
            )
        self.assertFalse(
            os.path.lexists(ws.work_root / "logical-report-interrupt.json")
        )
        self.assertFalse(
            any(
                entry.name.startswith(d17.REPORT_STAGING_PREFIX)
                and "interrupt" in entry.name
                for entry in ws.work_root.iterdir()
            )
        )

        def replace_link(stage: str) -> None:
            if stage == "after_staging_write":
                path = ws.work_root / f"{d17.REPORT_STAGING_PREFIX}report-replace.json"
                path.unlink()
                os.symlink(existing, path)

        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_report(
                ws, "replace", report, fault_hook=replace_link
            )
        replace_staging = (
            ws.work_root / f"{d17.REPORT_STAGING_PREFIX}report-replace.json"
        )
        self.assertTrue(replace_staging.is_symlink())
        self.assertFalse(os.path.lexists(ws.work_root / "logical-report-replace.json"))
        replace_staging.unlink()

        def tamper(stage: str) -> None:
            if stage == "after_staging_write":
                path = ws.work_root / f"{d17.REPORT_STAGING_PREFIX}report-tamper.json"
                path.write_bytes(b'{"tampered":true}')

        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_report(ws, "tamper", report, fault_hook=tamper)
        self.assertFalse(os.path.lexists(ws.work_root / "logical-report-tamper.json"))
        self.assertFalse(
            os.path.lexists(
                ws.work_root / f"{d17.REPORT_STAGING_PREFIX}report-tamper.json"
            )
        )

        def swap_then_fail(stage: str) -> None:
            if stage == "after_publish":
                target = ws.work_root / "logical-report-swap.json"
                os.unlink(target)
                os.link(existing, target)
                raise d17.LogicalSafetyError("injected swap")

        with self.assertRaises(d17.LogicalSafetyError):
            d17.write_logical_report(
                ws, "swap", report, fault_hook=swap_then_fail
            )
        swapped = ws.work_root / "logical-report-swap.json"
        self.assertTrue(os.path.lexists(swapped))
        self.assertEqual(cd.sha256_file(swapped), existing_sha)
        swapped.unlink()
        self.assertEqual(existing.read_bytes(), existing_bytes)

        # Consistency mutations rejected.
        def reject(mutator, label: str) -> None:
            candidate = copy.deepcopy(report)
            mutator(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d17.LogicalValidationError):
                    d17.validate_logical_report(candidate)

        reject(
            lambda r: r["database"].__setitem__("data_mismatch_count", 1),
            "count without fault",
        )
        reject(
            lambda r: r["database"].__setitem__("source_unchanged", False),
            "source false no fault",
        )
        reject(
            lambda r: r["database"].__setitem__("integrity_check", "failed")
            or r["checks"].__setitem__("integrity_check", "fail"),
            "physical mismatch",
        )
        reject(
            lambda r: r.__setitem__("baseline", None),
            "non-rejected missing baseline",
        )
        reject(
            lambda r: r["checks"].__setitem__("authority", "fail"),
            "check fail no fault",
        )
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        self.assertEqual(cd.sha256_file(source), source_sha)

    def test_cli_drill_json_cleanup_sanitized_errors_and_parser(self) -> None:
        parser = d17.build_parser()
        self.assertEqual(parser.parse_args(["drill"]).command, "drill")
        self.assertEqual(parser.parse_args(["test"]).command, "test")
        self.assertTrue(parser.parse_args(["test", "--json"]).json)
        for bad in (
            ["drill", "/tmp/external"],
            ["drill", "--workspace", "/tmp/x"],
            ["test", "--root", "/tmp/x"],
            ["test", "--j"],
            ["drill", "--json"],
            ["unknown-command"],
            [],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(d17.CliUsageError):
                    parser.parse_args(bad)

        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        before = (
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set()
        )
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                str(HERE / "logical_consistency_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=90,
            cwd=str(HERE),
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        drill = json.loads(proc.stdout)
        self.assertEqual(drill["format"], d17.REPORT_FORMAT)
        self.assertEqual(drill["status"], "ok")
        self.assertEqual(set(drill["scenarios"]), set(d17.SCENARIO_NAMES))
        self.assertTrue(all(s["passed"] is True for s in drill["scenarios"].values()))
        self.assertTrue(drill["cleanup"]["workspace_removed"])
        self.assertIn("data_mismatch", drill["fault_catalog"])
        after = (
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set()
        )
        self.assertEqual(after, before)

        sentinel = "SENSITIVE_FAKE_ARG"
        for argv in (
            ["drill", sentinel],
            ["unknown-" + sentinel],
            ["--bad-" + sentinel],
            ["test", "--j"],
            ["test", "--json", sentinel],
            ["drill", "--json"],
        ):
            with self.subTest(argv=argv):
                err_proc = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-W",
                        "error",
                        str(HERE / "logical_consistency_drill.py"),
                        *argv,
                    ],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    cwd=str(HERE),
                    env=env,
                    check=False,
                )
                self.assertEqual(err_proc.returncode, 2, err_proc.stderr)
                self.assertEqual(err_proc.stderr, "")
                self.assertNotIn(sentinel, err_proc.stdout)
                self.assertNotIn(sentinel, err_proc.stderr)
                self.assertNotIn("usage:", err_proc.stdout)
                failure = json.loads(err_proc.stdout)
                self.assertEqual(failure["format"], d17.REPORT_FORMAT)
                self.assertEqual(failure["status"], "failed")
                self.assertEqual(failure["error_type"], "CliUsageError")
                self.assertEqual(set(failure["scenarios"]), set(d17.SCENARIO_NAMES))
                self.assertTrue(
                    all(s["passed"] is False for s in failure["scenarios"].values())
                )
        self.assertEqual(
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            }
            if lc.RUNTIME_DIR.is_dir()
            else set(),
            before,
        )


if __name__ == "__main__":
    unittest.main()
