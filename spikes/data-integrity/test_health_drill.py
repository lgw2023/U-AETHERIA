#!/usr/bin/env python3
"""D15 数据库健康诊断、故障分类与脱敏报告测试。"""
from __future__ import annotations

import contextlib
import copy
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import common_drill as cd  # noqa: E402
import lifecycle_drill as lc  # noqa: E402
import health_drill as d15  # noqa: E402


class HealthDrillTests(unittest.TestCase):
    def make_ws(self) -> lc.Workspace:
        ws = d15.create_health_workspace()
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        return ws

    def test_healthy_diagnosis_report_metrics_and_redaction(self) -> None:
        ws = self.make_ws()
        before = cd.sha256_file(ws.source_path)
        diag = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(diag)
        self.assertEqual(diag["format"], d15.DIAGNOSTIC_FORMAT)
        self.assertEqual(diag["format_version"], 1)
        self.assertTrue(diag["synthetic_only"])
        self.assertTrue(diag["test_only"])
        self.assertEqual(diag["report_kind"], "database_health_diagnostic")
        self.assertEqual(diag["health"], "healthy")
        self.assertTrue(diag["healthy"])
        self.assertEqual(diag["fault_count"], 0)
        self.assertEqual(diag["faults"], [])
        self.assertEqual(diag["fault_categories"], [])
        self.assertEqual(tuple(diag["checks"]), d15.CHECK_KEYS)
        self.assertTrue(all(v == "pass" for v in diag["checks"].values()))
        db = diag["database"]
        self.assertGreater(db["size_bytes"], 0)
        self.assertGreater(db["page_count"], 0)
        self.assertGreater(db["page_size"], 0)
        self.assertEqual(db["schema_version"], 1)
        self.assertEqual(db["expected_schema_version"], 1)
        self.assertIn(db["journal_mode"], d15.ALLOWED_JOURNAL_MODES)
        self.assertEqual(db["table_count"], 3)
        self.assertGreaterEqual(db["index_count"], 2)
        self.assertEqual(db["expected_tables_missing"], 0)
        self.assertEqual(db["integrity_check"], "ok")
        self.assertEqual(db["foreign_key_check"], "ok")
        self.assertEqual(db["foreign_key_violation_count"], 0)
        self.assertEqual(db["wal_bytes"], 0)
        self.assertEqual(db["shm_bytes"], 0)
        self.assertEqual(db["source_sha256"], before)
        self.assertIs(db["source_unchanged"], True)
        self.assertEqual(
            diag["redaction"],
            {
                "policy": "metadata_only_no_raw_content_no_paths",
                "raw_table_content_exported": False,
                "absolute_paths_exported": False,
                "sql_or_exception_text_exported": False,
            },
        )
        dumped = json.dumps(diag, ensure_ascii=False)
        for forbidden in (
            str(ws.root),
            str(HERE),
            "/Volumes",
            "payload-owner-",
            "maint_meta",
            "items",
            "deletions",
        ):
            self.assertNotIn(forbidden, dumped)
        self.assertEqual(cd.sha256_file(ws.source_path), before)

    def test_fault_classification_abnormal_and_corrupt(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)

        def assert_fault(
            report: dict,
            code: str,
            category: str,
            *,
            retryable: bool = False,
        ) -> None:
            d15.validate_diagnostic_report(report)
            self.assertEqual(report["health"], "unhealthy")
            self.assertFalse(report["healthy"])
            self.assertIn(code, [f["code"] for f in report["faults"]])
            matching = [f for f in report["faults"] if f["code"] == code]
            self.assertEqual(len(matching), 1)
            self.assertEqual(matching[0]["category"], category)
            self.assertEqual(matching[0]["severity"], "error")
            self.assertIs(matching[0]["retryable"], retryable)

        missing = d15.diagnose_database(
            ws,
            ws.work_root / "missing-case.sqlite3",
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(missing, "missing_database", "availability")
        self.assertEqual(missing["checks"]["file_present"], "fail")
        self.assertIsNone(missing["database"]["size_bytes"])

        invalid_header = d15.copy_health_case(ws, "invalid-header")
        with open(invalid_header, "wb") as handle:
            handle.write(b"SQLite format 3\x00" + b"\x00" * 24)
        header_diag = d15.diagnose_database(
            ws,
            invalid_header,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(header_diag, "invalid_or_truncated_header", "corruption")
        self.assertEqual(header_diag["checks"]["file_header"], "fail")

        corrupt = d15.copy_health_case(ws, "corrupt")
        corrupt.write_bytes(ws.source_path.read_bytes()[:5000])
        cd.fsync_file(corrupt)
        corrupt_diag = d15.diagnose_database(
            ws,
            corrupt,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(corrupt_diag, "database_corrupt", "corruption")
        self.assertEqual(corrupt_diag["database"]["source_unchanged"], True)

        def orphan(conn: sqlite3.Connection) -> None:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
                "VALUES('owner-alpha','char-alpha',999999,1700000000000,'orphan-fk')"
            )

        fk_path = d15._write_synthetic_case(ws, "foreign-key", orphan)
        fk_diag = d15.diagnose_database(
            ws,
            fk_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(fk_diag, "foreign_key_violation", "referential_integrity")
        self.assertEqual(fk_diag["database"]["integrity_check"], "ok")
        self.assertEqual(fk_diag["database"]["foreign_key_check"], "failed")
        self.assertGreaterEqual(fk_diag["database"]["foreign_key_violation_count"], 1)

        future = d15._write_synthetic_case(
            ws, "future", lambda c: c.execute("PRAGMA user_version=2")
        )
        future_diag = d15.diagnose_database(
            ws,
            future,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(future_diag, "future_schema_version", "schema")
        older = d15._write_synthetic_case(
            ws, "older", lambda c: c.execute("PRAGMA user_version=0")
        )
        older_diag = d15.diagnose_database(
            ws,
            older,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(older_diag, "schema_version_mismatch", "schema")
        missing_table = d15._write_synthetic_case(
            ws, "missing-table", lambda c: c.execute("DROP TABLE deletions")
        )
        table_diag = d15.diagnose_database(
            ws,
            missing_table,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        assert_fault(table_diag, "schema_structure_mismatch", "schema")
        self.assertEqual(table_diag["database"]["expected_tables_missing"], 1)
        self.assertEqual(table_diag["checks"]["schema_structure"], "fail")
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_locked_database_classification_bounded_and_recovers(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        locked_path = d15.copy_health_case(ws, "locked")
        locker = sqlite3.connect(str(locked_path), isolation_level=None)
        try:
            locker.execute("PRAGMA journal_mode=DELETE")
            locker.execute("BEGIN EXCLUSIVE")
            started = time.monotonic()
            diag = d15.diagnose_database(
                ws,
                locked_path,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
                sqlite_timeout=0.15,
            )
            elapsed = time.monotonic() - started
        finally:
            try:
                if locker.in_transaction:
                    locker.rollback()
            finally:
                locker.close()
        d15.validate_diagnostic_report(diag)
        self.assertLess(elapsed, 2.0)
        self.assertEqual(diag["health"], "unhealthy")
        self.assertIn("database_locked", d15._fault_codes(diag))
        self.assertEqual(diag["checks"]["lock_probe"], "fail")
        fault = next(f for f in diag["faults"] if f["code"] == "database_locked")
        self.assertEqual(fault["category"], "availability")
        self.assertIs(fault["retryable"], True)
        self.assertIs(diag["database"]["source_unchanged"], True)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        # Lock released: read-only diagnosis succeeds and source stays intact.
        healthy = d15.diagnose_database(
            ws,
            locked_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        self.assertEqual(healthy["health"], "healthy")
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_unsafe_paths_rejected_without_external_access(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        symlink_path = ws.work_root / "symlink-test.sqlite3"
        os.symlink(ws.source_path, symlink_path)
        sym_diag = d15.diagnose_database(
            ws,
            symlink_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(sym_diag)
        self.assertEqual(sym_diag["health"], "rejected")
        self.assertEqual(d15._fault_codes(sym_diag), ["unsafe_workspace_path"])
        self.assertEqual(sym_diag["checks"]["workspace_path"], "fail")
        self.assertIsNone(sym_diag["database"]["size_bytes"])
        os.unlink(symlink_path)

        hardlink_path = ws.work_root / "hardlink-test.sqlite3"
        os.link(ws.source_path, hardlink_path)
        try:
            hard_diag = d15.diagnose_database(
                ws,
                hardlink_path,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
            d15.validate_diagnostic_report(hard_diag)
            self.assertEqual(hard_diag["health"], "rejected")
            self.assertEqual(d15._fault_codes(hard_diag), ["unsafe_workspace_path"])
        finally:
            os.unlink(hardlink_path)
        self.assertEqual(os.lstat(ws.source_path).st_nlink, 1)

        outside = ws.root.parent / "outside-d15-test.sqlite3"
        outside_diag = d15.diagnose_database(
            ws,
            outside,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(outside_diag)
        self.assertEqual(outside_diag["health"], "rejected")
        self.assertEqual(d15._fault_codes(outside_diag), ["unsafe_workspace_path"])
        self.assertFalse(os.path.lexists(outside))
        dumped = json.dumps(sym_diag, ensure_ascii=False) + json.dumps(
            hard_diag, ensure_ascii=False
        ) + json.dumps(outside_diag, ensure_ascii=False)
        for forbidden in (
            str(ws.root),
            str(HERE),
            "/Volumes",
            symlink_path.name,
            outside.name,
            "symlink-test",
        ):
            self.assertNotIn(forbidden, dumped)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_sensitive_content_and_path_redaction(self) -> None:
        ws = self.make_ws()
        secret = "SECRET-D15-PRIVATE-CONTENT-TOKEN"
        path_sentinel = "/Volumes/SSD1/private-d15/secret.sqlite3"
        source_sha = cd.sha256_file(ws.source_path)
        sensitive = d15.copy_health_case(ws, "sensitive")
        conn = sqlite3.connect(str(sensitive), isolation_level=None)
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute(
                "UPDATE items SET payload=? WHERE owner_id='owner-alpha' "
                "AND character_id='char-alpha' AND item_id=1",
                (secret,),
            )
            conn.execute(
                "INSERT INTO maint_meta(key,value) VALUES('private_path',?)",
                (path_sentinel,),
            )
        finally:
            conn.close()
        cd.fsync_file(sensitive)
        diag = d15.diagnose_database(
            ws,
            sensitive,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(diag)
        self.assertEqual(diag["health"], "healthy")
        report_path = d15.write_diagnostic_report(ws, "sensitive-test", diag)
        combined = (
            report_path.read_text(encoding="utf-8")
            + json.dumps(diag, ensure_ascii=False)
        )
        for forbidden in (
            secret,
            path_sentinel,
            str(ws.root),
            str(HERE),
            "/Volumes",
            "payload-owner-",
            "private_path",
            "payload",
        ):
            self.assertNotIn(forbidden, combined)
        self.assertIs(diag["redaction"]["raw_table_content_exported"], False)
        self.assertIs(diag["redaction"]["absolute_paths_exported"], False)
        self.assertIs(diag["redaction"]["sql_or_exception_text_exported"], False)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

        # Sensitive filename must not be echoed either.
        sensitive_name = Path(ws.work_root) / "SECRET-D15-FILENAME.sqlite3"
        shutil.copyfile(ws.source_path, sensitive_name)
        sensitive_name_diag = d15.diagnose_database(
            ws,
            sensitive_name,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(sensitive_name_diag)
        self.assertNotIn("SECRET-D15-FILENAME", json.dumps(sensitive_name_diag))
        self.assertNotIn(str(ws.root), json.dumps(sensitive_name_diag))

    def test_report_publication_overwrite_and_failure_protection(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        diag = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        existing = d15.write_diagnostic_report(ws, "existing-report", diag)
        existing_sha = cd.sha256_file(existing)
        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(ws, "existing-report", diag)
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        malicious = copy.deepcopy(diag)
        malicious["database"]["raw_path"] = "/Volumes/SSD1/private/x.sqlite3"
        with self.assertRaises(d15.HealthValidationError):
            d15.write_diagnostic_report(ws, "malicious-report", malicious)
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-malicious-report.json"))
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        def fail_hook(stage: str) -> None:
            if stage in ("after_staging_write", "after_publish"):
                raise d15.HealthDrillError("injected report failure")

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "stage-failure", diag, fault_hook=fail_hook
            )
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-stage-failure.json"))
        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "publish-failure", diag, fault_hook=fail_hook
            )
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-publish-failure.json"))
        self.assertFalse(
            any(
                entry.name.startswith(d15.STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
        )
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        good = d15.write_diagnostic_report(ws, "good-report", diag)
        d15.validate_diagnostic_report(cd.strict_json_loads(good.read_text(encoding="utf-8")))
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_validate_diagnostic_report_strict_rejections(self) -> None:
        ws = self.make_ws()
        valid = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(valid)
        variants: list[dict] = []
        extra = copy.deepcopy(valid)
        extra["raw_content"] = {"payload": "SECRET"}
        variants.append(extra)
        bad_health = copy.deepcopy(valid)
        bad_health["healthy"] = False
        variants.append(bad_health)
        bad_fault = copy.deepcopy(valid)
        bad_fault["faults"] = [{"code": "database_corrupt"}]
        bad_fault["fault_count"] = 1
        bad_fault["fault_categories"] = ["corruption"]
        bad_fault["health"] = "unhealthy"
        bad_fault["healthy"] = False
        variants.append(bad_fault)
        bad_checks = copy.deepcopy(valid)
        bad_checks["checks"].pop("workspace_path")
        variants.append(bad_checks)
        bad_bool = copy.deepcopy(valid)
        bad_bool["database"]["size_bytes"] = True
        variants.append(bad_bool)
        bad_neg = copy.deepcopy(valid)
        bad_neg["database"]["wal_bytes"] = -1
        variants.append(bad_neg)
        bad_sha = copy.deepcopy(valid)
        bad_sha["database"]["source_sha256"] = "/Volumes/SSD1/private.sqlite3"
        variants.append(bad_sha)
        bad_time = copy.deepcopy(valid)
        bad_time["generated_at"] = "2026-01-01T00:00:00Z/private"
        variants.append(bad_time)
        bad_redaction = copy.deepcopy(valid)
        bad_redaction["redaction"]["raw_table_content_exported"] = True
        variants.append(bad_redaction)
        for index, report in enumerate(variants):
            with self.subTest(index=index):
                with self.assertRaises(d15.HealthValidationError):
                    d15.validate_diagnostic_report(report)
        with self.assertRaises(d15.HealthValidationError):
            d15.write_diagnostic_report(ws, "invalid-target", variants[0])
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-invalid-target.json"))

    def test_cli_drill_json_cleanup_isolation_and_parser(self) -> None:
        sentinel = lc.Workspace.create()
        self.addCleanup(
            lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None
        )
        sentinel_manifest = cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME)
        before = {
            entry.name
            for entry in lc.RUNTIME_DIR.iterdir()
            if entry.name.startswith(lc.WORKSPACE_PREFIX)
        }
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        proc = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error",
                str(HERE / "health_drill.py"),
                "drill",
            ],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=str(HERE),
            env=env,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        report = json.loads(proc.stdout)
        self.assertEqual(report["format"], d15.REPORT_FORMAT)
        self.assertEqual(report["format_version"], 1)
        self.assertTrue(report["synthetic_only"])
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d15.SCENARIO_NAMES))
        self.assertTrue(all(d["passed"] is True for d in report["scenarios"].values()))
        self.assertEqual(report["cleanup"], {
            "workspace_removed": True,
            "cleanup_scope": "current_workspace_only",
        })
        self.assertEqual(report["redaction_policy"], "metadata_only_no_raw_content_no_paths")
        self.assertEqual(set(report["fault_catalog"]), set(d15.FAULT_CATALOG))
        dumped = proc.stdout
        for forbidden in (
            "/Volumes",
            str(HERE),
            str(sentinel.root),
            "SECRET-D15",
            "payload-owner-",
            "owner-alpha",
            ".runtime",
            "diagnostic-healthy-report",
        ):
            self.assertNotIn(forbidden, dumped)
        self.assertTrue(os.path.lexists(sentinel.root))
        self.assertEqual(
            cd.sha256_file(sentinel.root / lc.WORKSPACE_MANIFEST_NAME),
            sentinel_manifest,
        )
        after = {
            entry.name
            for entry in lc.RUNTIME_DIR.iterdir()
            if entry.name.startswith(lc.WORKSPACE_PREFIX)
        }
        self.assertEqual(after, before)
        parser = d15.build_parser()
        self.assertEqual(parser.parse_args(["drill"]).command, "drill")
        self.assertEqual(parser.parse_args(["test"]).command, "test")
        self.assertTrue(parser.parse_args(["test", "--json"]).json)
        for bad in (
            ["drill", "/tmp/external"],
            ["drill", "--workspace", "/tmp/x"],
            ["test", "--root", "/tmp/x"],
            ["drill", "--duration", "1"],
            ["test", "--j"],
            ["drill", "--json"],
            ["unknown-command"],
            [],
        ):
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(d15.CliUsageError):
                    parser.parse_args(bad)
        sentinel_arg = "SENSITIVE_FAKE_ARG"
        for argv in (
            ["drill", sentinel_arg],
            ["drill", "--bad-" + sentinel_arg],
            ["unknown-" + sentinel_arg],
            ["--unknown-" + sentinel_arg],
            ["test", "--j"],
            ["test", "--json", sentinel_arg],
            ["drill", "--json"],
        ):
            with self.subTest(cli_argv=argv):
                err_proc = subprocess.run(
                    [
                        sys.executable,
                        "-B",
                        "-W",
                        "error",
                        str(HERE / "health_drill.py"),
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
                self.assertNotIn(sentinel_arg, err_proc.stdout)
                self.assertNotIn(sentinel_arg, err_proc.stderr)
                self.assertNotIn("usage:", err_proc.stdout)
                err_report = json.loads(err_proc.stdout)
                self.assertEqual(err_report["format"], d15.REPORT_FORMAT)
                self.assertEqual(err_report["status"], "failed")
                self.assertEqual(err_report["error_type"], "CliUsageError")
                self.assertEqual(
                    set(err_report["scenarios"]), set(d15.SCENARIO_NAMES)
                )
                self.assertTrue(
                    all(
                        d["passed"] is False
                        for d in err_report["scenarios"].values()
                    )
                )
        self.assertEqual(
            {
                entry.name
                for entry in lc.RUNTIME_DIR.iterdir()
                if entry.name.startswith(lc.WORKSPACE_PREFIX)
            },
            before,
        )

    def test_negative_user_version_classified_and_report_valid(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        negative = d15._write_synthetic_case(
            ws, "negative-version", lambda c: c.execute("PRAGMA user_version=-1")
        )
        for expected in (None, 1):
            with self.subTest(expected=expected):
                diag = d15.diagnose_database(
                    ws,
                    negative,
                    expected_schema_version=expected,
                    expected_tables=d15.EXPECTED_TABLES,
                )
                d15.validate_diagnostic_report(diag)
                self.assertEqual(diag["health"], "unhealthy")
                self.assertFalse(diag["healthy"])
                self.assertEqual(d15._fault_codes(diag), ["invalid_schema_version"])
                self.assertEqual(diag["database"]["schema_version"], -1)
                self.assertEqual(diag["checks"]["schema_version"], "fail")
                self.assertIs(diag["database"]["source_unchanged"], True)
        report_path = d15.write_diagnostic_report(
            ws, "negative-version-report", diag
        )
        validated = cd.strict_json_loads(report_path.read_text(encoding="utf-8"))
        d15.validate_diagnostic_report(validated)
        self.assertEqual(validated["database"]["schema_version"], -1)
        # Negative schema_version without the classifying fault must fail validation.
        broken = copy.deepcopy(diag)
        broken["faults"] = []
        broken["fault_count"] = 0
        broken["fault_categories"] = []
        broken["health"] = "healthy"
        broken["healthy"] = True
        with self.assertRaises(d15.HealthValidationError):
            d15.validate_diagnostic_report(broken)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_validate_report_strict_types_consistency_and_timestamps(self) -> None:
        ws = self.make_ws()
        healthy = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(healthy)

        def reject(mutator, label: str) -> None:
            candidate = copy.deepcopy(healthy)
            mutator(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d15.HealthValidationError):
                    d15.validate_diagnostic_report(candidate)

        for idx, bad in enumerate((None, [], "x", 1)):
            with self.subTest(non_dict=idx):
                with self.assertRaises(d15.HealthValidationError):
                    d15.validate_diagnostic_report(bad)
        reject(lambda r: r["database"].__setitem__("size_bytes", True), "bool count")
        reject(lambda r: r["database"].__setitem__("size_bytes", 1.0), "float count")
        reject(lambda r: r["database"].__setitem__("size_bytes", -1), "negative count")
        reject(lambda r: r["database"].__setitem__("page_size", 0), "zero page size")
        reject(lambda r: r["database"].__setitem__("schema_version", True), "bool version")
        reject(lambda r: r["database"].__setitem__("schema_version", 1.0), "float version")
        reject(lambda r: r["database"].__setitem__("expected_schema_version", True), "bool expected")
        reject(lambda r: r["database"].__setitem__("journal_mode", 1), "journal type")
        reject(lambda r: r["database"].__setitem__("source_unchanged", 1), "source flag int")
        reject(lambda r: r["database"].__setitem__("source_sha256", "/Volumes/x"), "source path")
        reject(lambda r: r["redaction"].__setitem__("raw_table_content_exported", 0), "redaction 0")
        reject(lambda r: r["redaction"].__setitem__("absolute_paths_exported", 0), "redaction path 0")
        reject(lambda r: r["redaction"].__setitem__("sql_or_exception_text_exported", 1), "redaction 1")
        reject(lambda r: r.__setitem__("checks", []), "checks list")
        reject(lambda r: r["checks"].__setitem__("integrity_check", 1), "check int")
        reject(lambda r: r["checks"].__setitem__("integrity_check", "fail"), "healthy integrity fail")
        reject(lambda r: r["checks"].__setitem__("foreign_key_check", "fail"), "healthy fk fail")
        reject(lambda r: r["database"].__setitem__("foreign_key_check", "failed"), "healthy fk failed")
        reject(lambda r: r["database"].__setitem__("foreign_key_violation_count", 1), "healthy fk count")
        reject(lambda r: r["database"].__setitem__("source_unchanged", False), "healthy source false")
        reject(lambda r: r["database"].__setitem__("integrity_check", "failed"), "healthy integrity failed")
        reject(lambda r: r["redaction"].__setitem__("raw_table_content_exported", False) or r["redaction"].pop("policy"), "redaction missing")
        for bad_time in (
            "20261216",
            "2026-13-01T00:00:00Z",
            "2026-02-30T00:00:00Z",
            "2026-12-16T00:00:00",
            "2026-12-16T25:00:00Z",
            "2026-12-16T00:00:00Z/private",
            "2026-12-16T00:00:00Z\n",
        ):
            reject(lambda r, v=bad_time: r.__setitem__("generated_at", v), f"time-{bad_time!r}")
        # Unhealthy report from a real fault, then strict fault type/consistency mutations.
        future = d15._write_synthetic_case(
            ws, "validate-future", lambda c: c.execute("PRAGMA user_version=2")
        )
        unhealthy = d15.diagnose_database(
            ws,
            future,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(unhealthy)

        def reject_unhealthy(mutator, label: str) -> None:
            candidate = copy.deepcopy(unhealthy)
            mutator(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d15.HealthValidationError):
                    d15.validate_diagnostic_report(candidate)

        reject_unhealthy(
            lambda r: r["faults"][0].__setitem__("retryable", 0), "retryable 0"
        )
        reject_unhealthy(
            lambda r: r["faults"][0].__setitem__("retryable", 1), "retryable 1"
        )
        reject_unhealthy(
            lambda r: r["faults"][0].__setitem__("category", 1), "fault category type"
        )
        reject_unhealthy(
            lambda r: r["faults"][0].__setitem__("severity", True), "fault severity type"
        )
        reject_unhealthy(
            lambda r: r.__setitem__("fault_count", True), "fault count bool"
        )
        reject_unhealthy(
            lambda r: r.__setitem__("fault_categories", [1]), "fault categories type"
        )
        reject_unhealthy(
            lambda r: r["database"].__setitem__("foreign_key_check", "failed")
            or r["checks"].__setitem__("foreign_key_check", "fail")
            or r["database"].__setitem__("foreign_key_violation_count", 1),
            "fk failure without fault",
        )
        reject_unhealthy(
            lambda r: r["checks"].__setitem__("source_unchanged", "fail")
            or r["database"].__setitem__("source_unchanged", False),
            "source changed without fault",
        )
        # FK violation report must be consistent both ways.
        def orphan(conn: sqlite3.Connection) -> None:
            conn.execute("PRAGMA foreign_keys=OFF")
            conn.execute(
                "INSERT INTO deletions(owner_id,character_id,item_id,deleted_at,operation_id) "
                "VALUES('owner-alpha','char-alpha',999999,1,'orphan')"
            )

        fk_path = d15._write_synthetic_case(ws, "validate-fk", orphan)
        fk_report = d15.diagnose_database(
            ws,
            fk_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(fk_report)
        for label, mutate in (
            (
                "fk fault but ok metadata",
                lambda r: (
                    r["database"].__setitem__("foreign_key_check", "ok"),
                    r["database"].__setitem__("foreign_key_violation_count", 0),
                    r["checks"].__setitem__("foreign_key_check", "pass"),
                ),
            ),
            (
                "fk failed without fault",
                lambda r: (
                    r.__setitem__("faults", []),
                    r.__setitem__("fault_count", 0),
                    r.__setitem__("fault_categories", []),
                ),
            ),
            (
                "fk count missing",
                lambda r: r["database"].__setitem__("foreign_key_violation_count", None),
            ),
        ):
            candidate = copy.deepcopy(fk_report)
            mutate(candidate)
            with self.subTest(label=label):
                with self.assertRaises(d15.HealthValidationError):
                    d15.validate_diagnostic_report(candidate)
        # Unhashable nested objects must not leak a raw TypeError.
        for broken in (
            {**{key: healthy[key] for key in healthy if key != "database"}, "database": [1, 2]},
            {**{key: healthy[key] for key in healthy if key != "faults"}, "faults": [set()]},
            {**{key: healthy[key] for key in healthy if key != "checks"}, "checks": [[1]]},
        ):
            with self.assertRaises(d15.HealthValidationError):
                d15.validate_diagnostic_report(broken)

    def test_parent_symlink_and_sidecar_guards_no_sidecar_creation(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        source_dir_entries = sorted(p.name for p in ws.source_path.parent.iterdir())

        # Parent component symlink must be rejected before lstat of target leaf.
        parent_link = ws.work_root / "parent-link"
        os.symlink(ws.source_path.parent, parent_link)
        diag = d15.diagnose_database(
            ws,
            parent_link / "synthetic.sqlite3",
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(diag)
        self.assertEqual(diag["health"], "rejected")
        self.assertEqual(d15._fault_codes(diag), ["unsafe_workspace_path"])
        self.assertEqual(diag["checks"]["workspace_path"], "fail")
        self.assertNotIn(str(ws.root), json.dumps(diag))
        parent_link.unlink()

        outside_parent = ws.work_root / "outside-link"
        os.symlink(ws.root.parent, outside_parent)
        diag_out = d15.diagnose_database(
            ws,
            outside_parent / "nonexistent-outside-d15.sqlite3",
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(diag_out)
        self.assertEqual(diag_out["health"], "rejected")
        self.assertEqual(d15._fault_codes(diag_out), ["unsafe_workspace_path"])
        outside_parent.unlink()

        # Sidecar symlink/hardlink aliases are refused before opening.
        side_link_case = d15.copy_health_case(ws, "sidecar-link")
        side_link = Path(str(side_link_case) + "-wal")
        os.symlink(ws.source_path, side_link)
        diag_side_link = d15.diagnose_database(
            ws,
            side_link_case,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(diag_side_link)
        self.assertEqual(diag_side_link["health"], "rejected")
        self.assertEqual(d15._fault_codes(diag_side_link), ["unsafe_workspace_path"])
        self.assertTrue(side_link.is_symlink())
        os.unlink(side_link)

        side_hard_case = d15.copy_health_case(ws, "sidecar-hard")
        side_hard = Path(str(side_hard_case) + "-shm")
        other = ws.work_root / "sidecar-other.bin"
        other.write_bytes(b"other-content")
        os.link(other, side_hard)
        diag_side_hard = d15.diagnose_database(
            ws,
            side_hard_case,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(diag_side_hard)
        self.assertEqual(diag_side_hard["health"], "rejected")
        self.assertEqual(d15._fault_codes(diag_side_hard), ["unsafe_workspace_path"])
        self.assertEqual(other.read_bytes(), b"other-content")
        os.unlink(side_hard)

        # Existing regular sidecars are unsupported in the synthetic scope; no
        # SQLite open occurs and sidecar bytes/source remain unchanged.
        for suffix in d15.SIDECAR_SUFFIXES:
            label = suffix[1:]
            case = d15.copy_health_case(ws, f"sidecar-{label}")
            case_sha = cd.sha256_file(case)
            sidecar = Path(str(case) + suffix)
            sidecar.write_bytes(b"SIDECAR-DATA-" + label.encode())
            side_bytes = sidecar.read_bytes()
            side_diag = d15.diagnose_database(
                ws,
                case,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
            d15.validate_diagnostic_report(side_diag)
            self.assertEqual(side_diag["health"], "unhealthy")
            self.assertEqual(d15._fault_codes(side_diag), ["unsupported_journal_mode"])
            self.assertEqual(side_diag["checks"]["readonly_open"], "skipped")
            self.assertEqual(side_diag["database"]["integrity_check"], "not_run")
            self.assertEqual(side_diag["database"]["foreign_key_check"], "not_run")
            self.assertIs(side_diag["database"]["source_unchanged"], True)
            self.assertEqual(sidecar.read_bytes(), side_bytes)
            self.assertEqual(os.lstat(sidecar).st_nlink, 1)
            for other_suffix in d15.SIDECAR_SUFFIXES:
                other_sidecar = Path(str(case) + other_suffix)
                if other_suffix != suffix:
                    self.assertFalse(os.path.lexists(other_sidecar))
            self.assertEqual(cd.sha256_file(case), case_sha)

        # WAL header flag is rejected before open; no sidecars are created.
        wal_case = d15.copy_health_case(ws, "wal-header")
        raw = bytearray(wal_case.read_bytes())
        raw[18] = 2
        raw[19] = 2
        wal_case.write_bytes(raw)
        wal_diag = d15.diagnose_database(
            ws,
            wal_case,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(wal_diag)
        self.assertEqual(wal_diag["health"], "unhealthy")
        self.assertEqual(d15._fault_codes(wal_diag), ["unsupported_journal_mode"])
        self.assertEqual(wal_diag["checks"]["readonly_open"], "skipped")
        for suffix in d15.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(wal_case) + suffix))

        healthy = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        d15.validate_diagnostic_report(healthy)
        self.assertEqual(healthy["health"], "healthy")
        for suffix in d15.SIDECAR_SUFFIXES:
            self.assertFalse(os.path.lexists(str(ws.source_path) + suffix))
        self.assertEqual(
            sorted(p.name for p in ws.source_path.parent.iterdir()),
            source_dir_entries,
        )
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_staging_collision_replacement_and_publish_failure_protection(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        diag = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        existing = d15.write_diagnostic_report(ws, "existing-protected", diag)
        existing_bytes = existing.read_bytes()
        existing_sha = cd.sha256_file(existing)

        def staging(name: str) -> Path:
            return ws.work_root / f"{d15.STAGING_PREFIX}report-{name}.json"

        # Pre-existing staging collision: regular file, directory and symlink are
        # never removed or published, and existing report is untouched.
        coll_file = staging("collision-file")
        coll_file.write_bytes(b"PREEXISTING-STAGING-FILE")
        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(ws, "collision-file", diag)
        self.assertEqual(coll_file.read_bytes(), b"PREEXISTING-STAGING-FILE")
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-collision-file.json"))
        coll_file.unlink()

        coll_dir = staging("collision-dir")
        coll_dir.mkdir()
        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(ws, "collision-dir", diag)
        self.assertTrue(coll_dir.is_dir())
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-collision-dir.json"))
        coll_dir.rmdir()

        coll_link = staging("collision-link")
        os.symlink(existing, coll_link)
        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(ws, "collision-link", diag)
        self.assertTrue(coll_link.is_symlink())
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-collision-link.json"))
        coll_link.unlink()
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        def fail_after_hook(stage: str) -> None:
            if stage == "after_staging_write":
                raise d15.HealthDrillError("injected staging failure")

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "stage-failure", diag, fault_hook=fail_after_hook
            )
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-stage-failure.json"))
        self.assertFalse(os.path.lexists(staging("stage-failure")))
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        # Replaced staging (symlink to existing report) must not publish or delete
        # the replacement/existing report.
        def replace_symlink(stage: str) -> None:
            if stage == "after_staging_write":
                path = staging("replace-symlink")
                path.unlink()
                os.symlink(existing, path)

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "replace-symlink", diag, fault_hook=replace_symlink
            )
        self.assertTrue(staging("replace-symlink").is_symlink())
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-replace-symlink.json"))
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        staging("replace-symlink").unlink()

        def replace_hardlink(stage: str) -> None:
            if stage == "after_staging_write":
                path = staging("replace-hardlink")
                path.unlink()
                os.link(existing, path)

        existing_stat = os.lstat(existing)
        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "replace-hardlink", diag, fault_hook=replace_hardlink
            )
        replacement_stat = os.lstat(staging("replace-hardlink"))
        self.assertEqual(
            (replacement_stat.st_dev, replacement_stat.st_ino),
            (existing_stat.st_dev, existing_stat.st_ino),
        )
        self.assertFalse(
            os.path.lexists(ws.work_root / "diagnostic-replace-hardlink.json")
        )
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        staging("replace-hardlink").unlink()
        self.assertEqual(os.lstat(existing).st_nlink, 1)

        def replace_regular(stage: str) -> None:
            if stage == "after_staging_write":
                path = staging("replace-regular")
                path.unlink()
                path.write_bytes(b"REPLACEMENT-STAGING")

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "replace-regular", diag, fault_hook=replace_regular
            )
        self.assertEqual(staging("replace-regular").read_bytes(), b"REPLACEMENT-STAGING")
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-replace-regular.json"))
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        staging("replace-regular").unlink()

        def tamper_same_inode(stage: str) -> None:
            if stage == "after_staging_write":
                staging("tamper-same").write_bytes(b'{"tampered": true}\n')

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "tamper-same", diag, fault_hook=tamper_same_inode
            )
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-tamper-same.json"))
        # Same inode, regular, unaliased staging is our own file and is reclaimed.
        self.assertFalse(os.path.lexists(staging("tamper-same")))
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        def fail_after_publish(stage: str) -> None:
            if stage == "after_publish":
                raise d15.HealthDrillError("injected publish failure")

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "publish-fail-new", diag, fault_hook=fail_after_publish
            )
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-publish-fail-new.json"))
        self.assertFalse(os.path.lexists(staging("publish-fail-new")))
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        # Post-publish exception after target is swapped to an existing report must
        # not delete that swapped/existing result.
        def swap_target_then_fail(stage: str) -> None:
            if stage == "after_publish":
                target = ws.work_root / "diagnostic-swap-fail.json"
                os.unlink(target)
                os.link(existing, target)
                raise d15.HealthDrillError("injected publish swap failure")

        with self.assertRaises(d15.HealthDrillError):
            d15.write_diagnostic_report(
                ws, "swap-fail", diag, fault_hook=swap_target_then_fail
            )
        swapped = ws.work_root / "diagnostic-swap-fail.json"
        self.assertTrue(os.path.lexists(swapped))
        self.assertEqual(cd.sha256_file(swapped), existing_sha)
        swapped.unlink()
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        self.assertEqual(os.lstat(existing).st_nlink, 1)

        normal = d15.write_diagnostic_report(ws, "normal-during", diag)
        d15.validate_diagnostic_report(cd.strict_json_loads(normal.read_text(encoding="utf-8")))
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        self.assertEqual(existing.read_bytes(), existing_bytes)
        self.assertFalse(
            any(
                entry.name.startswith(d15.STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
        )
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)

    def test_phase_error_injections_validate_and_publish_without_leaks(self) -> None:
        ws = self.make_ws()
        error_sentinel = "SECRET-D15-INJECTED-ERROR-TEXT"
        path_sentinel = "/Volumes/SSD1/private-d15-injected.sqlite3"
        source_sha = cd.sha256_file(ws.source_path)
        source_entries = sorted(p.name for p in ws.source_path.parent.iterdir())
        healthy = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        existing = d15.write_diagnostic_report(ws, "injected-existing", healthy)
        existing_bytes = existing.read_bytes()
        existing_sha = cd.sha256_file(existing)

        def assert_safe_publish(report: dict, name: str) -> None:
            d15.validate_diagnostic_report(report)
            serialized = json.dumps(report, ensure_ascii=False, sort_keys=True)
            self.assertNotIn(error_sentinel, serialized)
            self.assertNotIn(path_sentinel, serialized)
            self.assertNotIn("/", serialized)
            self.assertNotIn("\\", serialized)
            self.assertEqual(report["health"], "unhealthy")
            self.assertIs(report["healthy"], False)
            published = d15.write_diagnostic_report(ws, name, report)
            parsed = cd.strict_json_loads(published.read_text(encoding="utf-8"))
            d15.validate_diagnostic_report(parsed)
            self.assertEqual(parsed, report)
            published_text = published.read_text(encoding="utf-8")
            self.assertNotIn(error_sentinel, published_text)
            self.assertNotIn(path_sentinel, published_text)
            self.assertEqual(existing.read_bytes(), existing_bytes)
            self.assertEqual(cd.sha256_file(existing), existing_sha)
            self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
            for suffix in d15.SIDECAR_SUFFIXES:
                self.assertFalse(os.path.lexists(str(ws.source_path) + suffix))
            self.assertEqual(
                sorted(p.name for p in ws.source_path.parent.iterdir()),
                source_entries,
            )
            self.assertFalse(
                any(
                    entry.name.startswith(d15.STAGING_PREFIX)
                    for entry in ws.work_root.iterdir()
                )
            )
            # Health and redaction invariants stay strict for injected reports.
            bad_health = copy.deepcopy(report)
            bad_health["health"] = "healthy"
            bad_health["healthy"] = True
            with self.assertRaises(d15.HealthValidationError):
                d15.validate_diagnostic_report(bad_health)
            bad_redaction = copy.deepcopy(report)
            bad_redaction["redaction"]["sql_or_exception_text_exported"] = 1
            with self.assertRaises(d15.HealthValidationError):
                d15.validate_diagnostic_report(bad_redaction)

        # Initial hash failure: no digest, source_unchanged not_run, still valid.
        with mock.patch.object(
            d15.cd,
            "sha256_file",
            side_effect=OSError(error_sentinel + " " + path_sentinel),
        ):
            initial_report = d15.diagnose_database(
                ws,
                ws.source_path,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
        d15.validate_diagnostic_report(initial_report)
        self.assertIn("database_unreadable", d15._fault_codes(initial_report))
        self.assertEqual(initial_report["checks"]["file_present"], "pass")
        self.assertEqual(initial_report["checks"]["source_unchanged"], "not_run")
        self.assertIsNone(initial_report["database"]["source_sha256"])
        self.assertIsNone(initial_report["database"]["source_unchanged"])
        assert_safe_publish(initial_report, "inj-initial-read")

        # Post-hash connect failures: digest/source_unchanged are retained and valid.
        real_connect = d15.cd.connect_readonly
        for expected, short, message in (
            (
                "database_unreadable",
                "unreadable",
                "disk I/O error " + error_sentinel + " " + path_sentinel,
            ),
            (
                "database_locked",
                "locked",
                "database is locked " + error_sentinel + " " + path_sentinel,
            ),
            (
                "database_corrupt",
                "corrupt",
                "file is not a database " + error_sentinel + " " + path_sentinel,
            ),
        ):
            with self.subTest(connect_stage=expected):
                def fail_connect(*args, _message=message, **kwargs):
                    raise sqlite3.OperationalError(_message)

                with mock.patch.object(
                    d15.cd, "connect_readonly", side_effect=fail_connect
                ):
                    open_report = d15.diagnose_database(
                        ws,
                        ws.source_path,
                        expected_schema_version=1,
                        expected_tables=d15.EXPECTED_TABLES,
                    )
                d15.validate_diagnostic_report(open_report)
                self.assertIn(expected, d15._fault_codes(open_report))
                self.assertEqual(open_report["checks"]["readonly_open"], "fail")
                self.assertEqual(
                    open_report["database"]["source_sha256"], source_sha
                )
                self.assertIs(open_report["database"]["source_unchanged"], True)
                self.assertEqual(
                    open_report["checks"]["source_unchanged"], "pass"
                )
                if expected == "database_locked":
                    self.assertEqual(open_report["checks"]["lock_probe"], "fail")
                else:
                    self.assertEqual(open_report["checks"]["lock_probe"], "not_run")
                assert_safe_publish(open_report, f"inj-open-{short}")

        # Query errors/locks/corruption at each phase must validate and publish.
        phases = (
            (
                "schema-version",
                "schema_version",
                lambda sql: sql == "PRAGMA user_version",
                "schema_version",
            ),
            (
                "schema-inventory",
                "schema_structure",
                lambda sql: sql.startswith("SELECT name FROM sqlite_master"),
                "schema_structure",
            ),
            (
                "integrity",
                "integrity_check",
                lambda sql: sql == "PRAGMA integrity_check",
                "integrity_check",
            ),
            (
                "fk",
                "foreign_key_check",
                lambda sql: sql == "PRAGMA foreign_key_check",
                "foreign_key_check",
            ),
        )
        fault_variants = (
            (
                "database_unreadable",
                "unreadable",
                "disk I/O error " + error_sentinel + " " + path_sentinel,
            ),
            (
                "database_locked",
                "locked",
                "database is locked " + error_sentinel + " " + path_sentinel,
            ),
            (
                "database_corrupt",
                "corrupt",
                "database disk image is malformed " + error_sentinel + " " + path_sentinel,
            ),
        )
        for label, check_key, predicate, _ in phases:
            for expected, short, message in fault_variants:
                with self.subTest(phase=label, fault=expected):
                    class FaultyConnection:
                        def __init__(self, real, _pred, _message):
                            self._real = real
                            self._pred = _pred
                            self._message = _message

                        def execute(self, sql, *args, **kwargs):
                            if self._pred(sql):
                                raise sqlite3.OperationalError(self._message)
                            return self._real.execute(sql, *args, **kwargs)

                        def close(self):
                            return self._real.close()

                    def faulty_connect(
                        path,
                        _pred=predicate,
                        _message=message,
                        **kwargs,
                    ):
                        timeout = kwargs.get("timeout", 0.25)
                        return FaultyConnection(
                            real_connect(path, timeout=timeout),
                            _pred,
                            _message,
                        )

                    with mock.patch.object(
                        d15.cd, "connect_readonly", side_effect=faulty_connect
                    ):
                        phase_report = d15.diagnose_database(
                            ws,
                            ws.source_path,
                            expected_schema_version=1,
                            expected_tables=d15.EXPECTED_TABLES,
                        )
                    d15.validate_diagnostic_report(phase_report)
                    self.assertIn(expected, d15._fault_codes(phase_report))
                    self.assertEqual(phase_report["checks"][check_key], "fail")
                    self.assertEqual(
                        phase_report["database"]["source_sha256"], source_sha
                    )
                    self.assertIs(
                        phase_report["database"]["source_unchanged"], True
                    )
                    self.assertEqual(
                        phase_report["checks"]["source_unchanged"], "pass"
                    )
                    if expected == "database_locked":
                        self.assertEqual(
                            phase_report["checks"]["lock_probe"], "fail"
                        )
                    else:
                        self.assertEqual(
                            phase_report["checks"]["lock_probe"], "not_run"
                        )
                    assert_safe_publish(
                        phase_report, f"inj-{label}-{short}"
                    )

    def test_digest_change_with_bad_header_or_unsupported_mode_validates(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        source_entries = sorted(p.name for p in ws.source_path.parent.iterdir())
        healthy = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        existing = d15.write_diagnostic_report(ws, "digest-existing", healthy)
        existing_sha = cd.sha256_file(existing)
        real_sha = cd.sha256_file

        def swapped_sha(second_digest: str):
            state = {"calls": 0}

            def fake(path):
                state["calls"] += 1
                if state["calls"] == 1:
                    return real_sha(path)
                return second_digest

            return fake

        # Healthy metadata but second digest differs -> source_modified fault.
        with mock.patch.object(
            d15.cd, "sha256_file", side_effect=swapped_sha("f" * 64)
        ):
            changed = d15.diagnose_database(
                ws,
                ws.source_path,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
        d15.validate_diagnostic_report(changed)
        self.assertIn("source_modified_during_diagnosis", d15._fault_codes(changed))
        self.assertEqual(changed["health"], "unhealthy")
        self.assertIs(changed["database"]["source_unchanged"], False)
        self.assertEqual(changed["checks"]["source_unchanged"], "fail")
        self.assertEqual(changed["database"]["source_sha256"], source_sha)
        changed_path = d15.write_diagnostic_report(ws, "digest-healthy", changed)
        d15.validate_diagnostic_report(
            cd.strict_json_loads(changed_path.read_text(encoding="utf-8"))
        )
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        # Bad header + second digest change coexist, validate and safely publish.
        bad_header = d15.copy_health_case(ws, "digest-bad-header")
        raw = bytearray(bad_header.read_bytes())
        raw[:16] = b"not-sqlite-head!"
        bad_header.write_bytes(raw)
        bad_header_sha = real_sha(bad_header)
        with mock.patch.object(
            d15.cd, "sha256_file", side_effect=swapped_sha("e" * 64)
        ):
            header_changed = d15.diagnose_database(
                ws,
                bad_header,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
        d15.validate_diagnostic_report(header_changed)
        self.assertEqual(
            d15._fault_codes(header_changed),
            ["invalid_or_truncated_header", "source_modified_during_diagnosis"],
        )
        self.assertEqual(header_changed["checks"]["file_header"], "fail")
        self.assertEqual(header_changed["checks"]["readonly_open"], "not_run")
        self.assertEqual(header_changed["checks"]["source_unchanged"], "fail")
        self.assertIs(header_changed["database"]["source_unchanged"], False)
        self.assertEqual(header_changed["database"]["source_sha256"], bad_header_sha)
        header_path = d15.write_diagnostic_report(
            ws, "digest-bad-header", header_changed
        )
        d15.validate_diagnostic_report(
            cd.strict_json_loads(header_path.read_text(encoding="utf-8"))
        )
        self.assertEqual(real_sha(bad_header), bad_header_sha)
        self.assertEqual(cd.sha256_file(existing), existing_sha)

        # Unsupported journal mode + second digest change coexist and publish.
        unsupported = d15.copy_health_case(ws, "digest-unsupported")
        sidecar = Path(str(unsupported) + "-wal")
        sidecar.write_bytes(b"WAL-SIDECAR-DATA")
        unsupported_sha = real_sha(unsupported)
        sidecar_sha = real_sha(sidecar)
        with mock.patch.object(
            d15.cd, "sha256_file", side_effect=swapped_sha("d" * 64)
        ):
            unsupported_changed = d15.diagnose_database(
                ws,
                unsupported,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
        d15.validate_diagnostic_report(unsupported_changed)
        self.assertEqual(
            d15._fault_codes(unsupported_changed),
            ["source_modified_during_diagnosis", "unsupported_journal_mode"],
        )
        self.assertEqual(unsupported_changed["checks"]["file_header"], "pass")
        self.assertEqual(unsupported_changed["checks"]["readonly_open"], "skipped")
        self.assertEqual(
            unsupported_changed["checks"]["source_unchanged"], "fail"
        )
        self.assertIs(unsupported_changed["database"]["source_unchanged"], False)
        self.assertEqual(
            unsupported_changed["database"]["source_sha256"], unsupported_sha
        )
        unsupported_path = d15.write_diagnostic_report(
            ws, "digest-unsupported", unsupported_changed
        )
        d15.validate_diagnostic_report(
            cd.strict_json_loads(unsupported_path.read_text(encoding="utf-8"))
        )
        self.assertEqual(real_sha(unsupported), unsupported_sha)
        self.assertEqual(real_sha(sidecar), sidecar_sha)
        for suffix in d15.SIDECAR_SUFFIXES:
            if suffix != "-wal":
                self.assertFalse(os.path.lexists(str(unsupported) + suffix))
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        self.assertEqual(
            sorted(p.name for p in ws.source_path.parent.iterdir()),
            source_entries,
        )

    def test_failure_paths_preserve_source_and_existing_results(self) -> None:
        ws = self.make_ws()
        source_sha = cd.sha256_file(ws.source_path)
        diag = d15.diagnose_database(
            ws,
            ws.source_path,
            expected_schema_version=1,
            expected_tables=d15.EXPECTED_TABLES,
        )
        existing = d15.write_diagnostic_report(ws, "protected-existing", diag)
        existing_bytes = existing.read_bytes()
        existing_sha = cd.sha256_file(existing)
        failures = 0
        corrupt = d15.copy_health_case(ws, "failure-corrupt")
        corrupt.write_bytes(corrupt.read_bytes()[:5000])
        cd.fsync_file(corrupt)
        for path in (
            corrupt,
            ws.work_root / "failure-missing.sqlite3",
            ws.root.parent / "failure-outside.sqlite3",
        ):
            result = d15.diagnose_database(
                ws,
                path,
                expected_schema_version=1,
                expected_tables=d15.EXPECTED_TABLES,
            )
            d15.validate_diagnostic_report(result)
            self.assertNotEqual(result["health"], "healthy")
            failures += 1
        symlink = ws.work_root / "failure-symlink.sqlite3"
        os.symlink(ws.source_path, symlink)
        try:
            result = d15.diagnose_database(ws, symlink)
            d15.validate_diagnostic_report(result)
            self.assertEqual(result["health"], "rejected")
            failures += 1
        finally:
            os.unlink(symlink)

        def fail_hook(stage: str) -> None:
            raise d15.HealthDrillError("injected failure")

        for name in ("failure-stage", "failure-publish"):
            with self.assertRaises(d15.HealthDrillError):
                d15.write_diagnostic_report(ws, name, diag, fault_hook=fail_hook)
            failures += 1
        self.assertGreaterEqual(failures, 5)
        self.assertEqual(cd.sha256_file(ws.source_path), source_sha)
        self.assertEqual(cd.sha256_file(existing), existing_sha)
        self.assertEqual(existing.read_bytes(), existing_bytes)
        self.assertFalse(os.path.lexists(ws.work_root / "diagnostic-failure-publish.json"))
        self.assertFalse(
            any(
                entry.name.startswith(d15.STAGING_PREFIX)
                for entry in ws.work_root.iterdir()
            )
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--json"]:
        raise SystemExit(cd.run_unittest_cli(HERE, Path(__file__).name, json_output=True))
    if sys.argv[1:]:
        raise SystemExit("usage: test_health_drill.py [--json]")
    unittest.main(verbosity=2)
