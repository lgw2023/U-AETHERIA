#!/usr/bin/env python3
"""D24 幂等受理与 Outbox/Inbox 进程崩溃冷恢复专项测试。"""
from __future__ import annotations

import copy
import json
import math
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
import idempotent_write_drill as d22  # noqa: E402
import outbox_inbox_drill as d23  # noqa: E402
import crash_idempotency_drill as d24  # noqa: E402


class CrashIdempotencyDrillTests(unittest.TestCase):
    def make_env(self) -> tuple[lc.Workspace, dict, dict, dict]:
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        ws, anchors, sender, receiver = d24._create_crash_workspace(None)
        self.addCleanup(lambda: ws.cleanup() if os.path.lexists(ws.root) else None)
        self.addCleanup(lambda: d22.cleanup_store(sender))
        self.addCleanup(lambda: d22.cleanup_store(receiver))
        return ws, anchors, sender, receiver

    def open_conn(self, handle: dict) -> sqlite3.Connection:
        conn = d22.open_connection(handle)
        self.addCleanup(d22.close_connection, conn)
        return conn

    def assert_redacted(self, value: dict) -> None:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
        for token in (
            "owner-alpha",
            "principal-alpha",
            "character-alpha",
            "note-024",
            "demo-001",
            "Synthetic Crash",
            "SELECT ",
            "sqlite",
            "/",
            "\\",
        ):
            self.assertNotIn(token, text)

    def test_sender_precommit_crash_stages_rollback_and_retry(self) -> None:
        for stage in d24.SENDER_PRECOMMIT_POINTS:
            with self.subTest(stage=stage):
                owned: list[Path] = []
                case = d24._precommit_sender_case(stage, owned)
                self.assertTrue(case["snap_ok"])
                self.assertTrue(case["retry_ok"])
                self.assertTrue(case["anchors_ok"])
                self.assertTrue(case["cleanup_ok"])
                exp_s, exp_r = d24._expected_snapshot(stage)
                self.assertEqual(case["sender_snapshot"], exp_s)
                self.assertEqual(case["receiver_snapshot"], exp_r)
                self.assertEqual(exp_s["resources"], 0)
                self.assertEqual(exp_s["outbox"], 0)
                self.assertTrue(all(not os.path.lexists(p) for p in owned))

    def test_sender_after_commit_crash_recovers_original_operation(self) -> None:
        owned: list[Path] = []
        case = d24._sender_after_commit_case(owned)
        self.assertTrue(case["reopen_ok"])
        self.assertTrue(case["replay_ok"])
        self.assertTrue(case["delivered_ok"])
        self.assertTrue(case["dup_ok"])
        self.assertTrue(case["anchors_ok"])
        self.assertTrue(case["cleanup_ok"])
        self.assertTrue(all(not os.path.lexists(p) for p in owned))

    def test_claim_crash_unknown_without_receiver_effect_or_auto_replay(self) -> None:
        owned: list[Path] = []
        case = d24._delivery_case("after_sender_unknown", "claim-test", owned)
        self.assertTrue(case["snap_ok"])
        self.assertTrue(case["unknown_ok"])
        self.assertTrue(case["anchors_ok"])
        self.assertTrue(case["cleanup_ok"])
        exp_s, exp_r = d24._expected_snapshot("after_sender_unknown")
        self.assertEqual(exp_s["operation_status"], "unknown")
        self.assertEqual(exp_s["outbox_status"], "unknown")
        self.assertEqual(exp_r["effects"], 0)
        self.assertTrue(all(not os.path.lexists(p) for p in owned))

    def test_receiver_precommit_crash_stages_rollback_inbox_effect(self) -> None:
        for stage in d24.RECEIVER_PRECOMMIT_POINTS:
            with self.subTest(stage=stage):
                owned: list[Path] = []
                case = d24._delivery_case(stage, "recv-pre-test", owned)
                self.assertTrue(case["snap_ok"])
                self.assertTrue(case["unknown_ok"])
                self.assertTrue(case["anchors_ok"])
                self.assertTrue(case["cleanup_ok"])
                exp_s, exp_r = d24._expected_snapshot(stage)
                self.assertEqual(exp_s["operation_status"], "unknown")
                self.assertEqual(exp_r["inbox"], 0)
                self.assertEqual(exp_r["effects"], 0)
                self.assertTrue(all(not os.path.lexists(p) for p in owned))

    def test_receiver_commit_receipt_loss_crash_reconcile_exactly_once(self) -> None:
        owned: list[Path] = []
        case = d24._delivery_case("after_receiver_commit", "lost-test", owned)
        self.assertTrue(case["snap_ok"])
        self.assertTrue(case["rec_ok"])
        self.assertTrue(case["rec2_ok"])
        self.assertTrue(case["allowed_ok"])
        self.assertTrue(case["anchors_ok"])
        self.assertTrue(case["cleanup_ok"])
        exp_s, exp_r = d24._expected_snapshot("after_receiver_commit")
        self.assertEqual(exp_s["outbox_status"], "unknown")
        self.assertEqual(exp_r["effects"], 1)
        final_s, final_r = d24._expected_snapshot(d24.COMPLETE_POINT)
        self.assertEqual(final_s["operation_status"], "completed")
        self.assertEqual(final_r["effects"], 1)
        self.assertTrue(all(not os.path.lexists(p) for p in owned))

    def test_post_completion_crash_reopen_duplicate_reconcile(self) -> None:
        owned: list[Path] = []
        case = d24._delivery_case(d24.COMPLETE_POINT, "complete-test", owned)
        self.assertTrue(case["snap_ok"])
        self.assertTrue(case["post_ok"])
        self.assertTrue(case["anchors_ok"])
        self.assertTrue(case["cleanup_ok"])
        exp_s, exp_r = d24._expected_snapshot(d24.COMPLETE_POINT)
        self.assertEqual(exp_s["outbox"], 1)
        self.assertEqual(exp_s["receipt_valid"], True)
        self.assertEqual(exp_r["effects"], 1)
        self.assertTrue(all(not os.path.lexists(p) for p in owned))

    def test_child_rejects_invalid_root_env_stage_case_argv(self) -> None:
        ws, anchors, sender, receiver = self.make_env()
        base_env = d24._child_environment(ws, "bad-case", "after_begin")
        no_flag = dict(base_env)
        no_flag.pop(d24.CHILD_ENV_FLAG)
        cases = [
            ({**base_env, d24.CHILD_ENV_ROOT: str(ws.work_root)}, [], str(ws.root)),
            ({**base_env, d24.CHILD_ENV_ROOT: ""}, [], str(ws.root)),
            (no_flag, [], str(ws.root)),
            ({**base_env, "EXTRA_ENV": "1"}, [], str(ws.root)),
            ({**base_env, d24.CHILD_ENV_STAGE: "invalid"}, [], str(ws.root)),
            ({**base_env, d24.CHILD_ENV_CASE: "../escape"}, [], str(ws.root)),
            (base_env, ["--extra"], str(ws.root)),
        ]
        for env, argv, cwd in cases:
            with self.subTest(env=sorted(env), argv=argv):
                result = d24._run_child_raw(env, argv, cwd=cwd, timeout=2.0)
                self.assertFalse(result["timed_out"])
                self.assertTrue(result["reaped"])
                self.assertEqual(result["returncode"], d24.CHILD_ERROR_EXIT_CODE)
                self.assertEqual(result["stdout_bytes"], 0)
                self.assertEqual(result["stderr_bytes"], 0)
        marker = ws.work_root / f"{d24.MARKER_PREFIX}bad-case{d24.MARKER_SUFFIX}"
        self.assertFalse(os.path.lexists(marker))
        _close_conns_for_test([self.open_conn(sender), self.open_conn(receiver)])
        sconn = self.open_conn(sender)
        rconn = self.open_conn(receiver)
        self.assertEqual(
            d24._sender_snapshot(sender, sconn),
            d24._expected_snapshot("after_begin")[0],
        )
        self.assertEqual(
            d24._receiver_snapshot(receiver, rconn),
            d24._expected_snapshot("after_begin")[1],
        )

    def test_alias_links_sidecars_and_import_boundaries(self) -> None:
        ws, anchors, sender, receiver = self.make_env()
        existing_anchor = anchors["existing_result"][0]
        before = cd.sha256_file(existing_anchor)
        # Marker symlink/hardlink rejected without following/deleting.
        symlink_marker = ws.work_root / f"{d24.MARKER_PREFIX}link{d24.MARKER_SUFFIX}"
        os.symlink(existing_anchor, symlink_marker)
        with self.assertRaises(d24.CrashSafetyError):
            d24._marker_path(ws, "link", must_not_exist=True)
        self.assertFalse(d24._read_marker(ws, "link", "after_begin"))
        self.assertTrue(os.path.islink(symlink_marker))
        self.assertEqual(cd.sha256_file(existing_anchor), before)
        os.unlink(symlink_marker)
        hardlink_source = ws.work_root / "marker-hardlink-source.txt"
        cd.write_bytes_exclusive(hardlink_source, b"hardlink-marker-source\n")
        hardlink_marker = ws.work_root / f"{d24.MARKER_PREFIX}hard{d24.MARKER_SUFFIX}"
        os.link(hardlink_source, hardlink_marker)
        self.assertFalse(d24._read_marker(ws, "hard", "after_begin"))
        with self.assertRaises(d24.CrashSafetyError):
            d24._marker_path(ws, "hard", must_not_exist=False)
        self.assertFalse(d24._remove_owned_marker(ws, "hard", "after_begin"))
        self.assertTrue(hardlink_marker.exists())
        os.unlink(hardlink_marker)
        os.unlink(hardlink_source)
        # Journal symlink/hardlink and WAL sidecar rejected; links never deleted/followed.
        journal = Path(str(sender["path"]) + "-journal")
        os.symlink(existing_anchor, journal)
        with self.assertRaises(d24.CrashSafetyError):
            d24._recover_reopen_store(sender)
        self.assertTrue(os.path.islink(journal))
        self.assertEqual(cd.sha256_file(existing_anchor), before)
        os.unlink(journal)
        journal_source = ws.work_root / "journal-link-source.bin"
        cd.write_bytes_exclusive(journal_source, b"journal-hardlink\n")
        os.link(journal_source, journal)
        with self.assertRaises(d24.CrashSafetyError):
            d24._recover_reopen_store(sender)
        self.assertTrue(journal.exists())
        os.unlink(journal)
        os.unlink(journal_source)
        wal = Path(str(receiver["path"]) + "-wal")
        cd.write_bytes_exclusive(wal, b"wal-sidecar")
        with self.assertRaises(d24.CrashSafetyError):
            d24._recover_reopen_store(receiver)
        self.assertFalse(d22.cleanup_store(receiver))
        self.assertTrue(receiver["path"].exists())
        os.unlink(wal)
        # Copied/malformed handle and generic import-ish adoption rejected.
        copied = dict(sender)
        copied["path"] = ws.work_root / "other.sqlite3"
        with self.assertRaises(d24.CrashSafetyError):
            d24._recover_reopen_store(copied)
        with self.assertRaises(d24.CrashValidationError):
            d24._recover_reopen_store(ws.work_root / "raw.sqlite3")
        with self.assertRaises(d24.CrashValidationError):
            d24._child_adopt_store(ws, "unknown-role")
        # Linked/hardlinked store path rejected in a fresh workspace.
        ws2, anchors2, sender2, receiver2 = d24._create_crash_workspace(None)
        self.addCleanup(lambda: ws2.cleanup() if os.path.lexists(ws2.root) else None)
        self.addCleanup(lambda: d22.cleanup_store(sender2))
        os.unlink(receiver2["path"])
        os.link(sender2["path"], receiver2["path"])
        with self.assertRaises(d24.CrashSafetyError):
            d24._child_adopt_store(ws2, "receiver")
        self.assertEqual(os.lstat(receiver2["path"]).st_nlink, 2)

    def test_timeout_child_reaped_without_marker_or_state_change(self) -> None:
        ws, anchors, sender, receiver = self.make_env()
        result = d24._run_child_process(
            ws, "timeout-case", "after_begin", timeout=0.0001
        )
        self.assertTrue(result["timed_out"])
        self.assertTrue(result["reaped"])
        self.assertIsNotNone(result["returncode"])
        self.assertLessEqual(result["duration_ms"], 2500.0)
        self.assertEqual(result["stdout_bytes"], 0)
        self.assertEqual(result["stderr_bytes"], 0)
        marker = ws.work_root / f"{d24.MARKER_PREFIX}timeout-case{d24.MARKER_SUFFIX}"
        self.assertFalse(os.path.lexists(marker))
        for invalid in (0, -1, True, 5.1, float("nan"), float("inf")):
            with self.assertRaises(d24.CrashValidationError):
                d24._run_child_process(ws, "timeout-case", "after_begin", timeout=invalid)
        sconn = self._recover(sender)
        rconn = self._recover(receiver)
        try:
            self.assertEqual(
                d24._sender_snapshot(sender, sconn),
                d24._expected_snapshot("after_begin")[0],
            )
            self.assertEqual(
                d24._receiver_snapshot(receiver, rconn),
                d24._expected_snapshot("after_begin")[1],
            )
        finally:
            d22.close_connection(sconn)
            d22.close_connection(rconn)
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def _recover(self, handle: dict) -> sqlite3.Connection:
        conn = d24._recover_reopen_store(handle)
        self.addCleanup(d22.close_connection, conn)
        return conn

    def test_parent_live_connection_blocks_spawn_and_preserves_transaction(self) -> None:
        ws, anchors, sender, receiver = self.make_env()
        conn = self.open_conn(sender)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT INTO synthetic_resources(owner_id,character_id,resource_id,"
            "kind,title,tags_json,version,state,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                "owner-alpha", "character-alpha", "sentinel-d24", "note",
                "Sentinel", "[]", 1, "active", cd.utc_now(),
            ),
        )
        with self.assertRaises(d24.CrashSafetyError):
            d24._spawn_crash_child(
                ws, "guard-test", "after_begin", handles=(sender, receiver)
            )
        self.assertTrue(conn.in_transaction)
        self.assertEqual(
            conn.execute(
                "SELECT COUNT(*) FROM synthetic_resources WHERE resource_id=?",
                ("sentinel-d24",),
            ).fetchone()[0],
            1,
        )
        marker = ws.work_root / f"{d24.MARKER_PREFIX}guard-test{d24.MARKER_SUFFIX}"
        self.assertFalse(os.path.lexists(marker))
        conn.execute("COMMIT")
        self.assertFalse(conn.in_transaction)
        d22.close_connection(conn)
        sconn = self._recover(sender)
        row = sconn.execute(
            "SELECT COUNT(*) FROM synthetic_resources WHERE resource_id=?",
            ("sentinel-d24",),
        ).fetchone()
        self.assertEqual(row, (1,))
        self.assertTrue(d22.verify_workspace_anchors(anchors))

    def test_workspace_sentinel_cleanup_and_exception_paths(self) -> None:
        self.addCleanup(cd.prune_runtime_root, lc.RUNTIME_DIR)
        sentinel = lc.Workspace.create()
        self.addCleanup(lambda: sentinel.cleanup() if os.path.lexists(sentinel.root) else None)
        marker = sentinel.work_root / "sentinel-marker.txt"
        marker.write_bytes(b"synthetic-sentinel-d24\n")
        manifest_path = sentinel.root / lc.WORKSPACE_MANIFEST_NAME
        snapshot = (manifest_path.read_bytes(), marker.read_bytes())
        report = d24.run_crash_idempotency_drill()
        d24.validate_crash_idempotency_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(manifest_path.read_bytes(), snapshot[0])
        self.assertEqual(marker.read_bytes(), snapshot[1])
        with mock.patch.object(
            d24,
            "_scenario_sender_crash",
            side_effect=RuntimeError("secret synthetic-error-marker 777"),
        ):
            failed = d24.run_crash_idempotency_drill()
        d24.validate_crash_idempotency_report(failed)
        self.assertEqual(failed["status"], "failed")
        self.assertNotIn("secret", json.dumps(failed))
        self.assertNotIn("synthetic-error-marker", json.dumps(failed))
        self.assertEqual(manifest_path.read_bytes(), snapshot[0])
        self.assertEqual(marker.read_bytes(), snapshot[1])
        # Own marker removal only for exact owned regular marker.
        ws, anchors, sender, receiver = self.make_env()
        local_sentinel = ws.work_root / "local-sentinel.txt"
        cd.write_bytes_exclusive(local_sentinel, b"local-sentinel-d24\n")
        marker_path = d24._marker_path(ws, "owned", must_not_exist=True)
        cd.write_bytes_exclusive(marker_path, d24._marker_bytes("after_begin", "owned"))
        self.assertTrue(d24._read_marker(ws, "owned", "after_begin"))
        self.assertTrue(d24._remove_owned_marker(ws, "owned", "after_begin"))
        self.assertFalse(marker_path.exists())
        symlink_marker = d24._marker_path(ws, "sym", must_not_exist=True)
        os.symlink(anchors["source_anchor"][0], symlink_marker)
        self.assertFalse(d24._remove_owned_marker(ws, "sym", "after_begin"))
        self.assertTrue(os.path.islink(symlink_marker))
        os.unlink(symlink_marker)
        wal = Path(str(sender["path"]) + "-wal")
        cd.write_bytes_exclusive(wal, b"x")
        self.assertFalse(d22.cleanup_store(sender))
        self.assertTrue(sender["path"].exists())
        os.unlink(wal)
        self.assertTrue(d22.cleanup_store(sender))
        self.assertTrue(d22.verify_workspace_anchors(anchors))
        self.assertEqual(local_sentinel.read_bytes(), b"local-sentinel-d24\n")

    def test_report_validator_strict_types_values_limits_and_tampering(self) -> None:
        report = d24.run_crash_idempotency_drill()
        d24.validate_crash_idempotency_report(report)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(set(report["scenarios"]), set(d24.SCENARIO_NAMES))
        tamper = []
        for mutator in (
            lambda r: r.__setitem__("format", "x"),
            lambda r: r.__setitem__("format_version", 2),
            lambda r: r.__setitem__("format_version", True),
            lambda r: r.__setitem__("synthetic_only", False),
            lambda r: r.__setitem__("limits", list(d24.FIXED_LIMITS) + ["extra"]),
            lambda r: r.__setitem__("limits", list(reversed(d24.FIXED_LIMITS))),
            lambda r: r["cleanup"].__setitem__("workspace_removed", False),
            lambda r: r["cleanup"].__setitem__("cleanup_scope", "all"),
            lambda r: r["scenarios"].pop(d24.SCENARIO_NAMES[0]),
            lambda r: r.__setitem__("redaction_policy", "raw"),
            lambda r: r.__setitem__("duration_ms", float("inf")),
        ):
            bad = copy.deepcopy(report)
            mutator(bad)
            tamper.append(bad)
        for name in d24.SCENARIO_NAMES:
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["passed"] = 1
            tamper.append(bad)
            key = d24.SCENARIO_SUMMARY_KEYS[name][0]
            for value in (True, -1, 0, "1"):
                bad = copy.deepcopy(report)
                bad["scenarios"][name]["summary"][key] = value
                tamper.append(bad)
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["summary"]["extra"] = 0
            tamper.append(bad)
            check_key = d24.SCENARIO_CHECKS[name][0]
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["checks"][check_key] = 1
            tamper.append(bad)
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["checks"].pop(check_key)
            tamper.append(bad)
            bad = copy.deepcopy(report)
            bad["scenarios"][name]["checks"][check_key] = False
            tamper.append(bad)
        for candidate in tamper:
            with self.assertRaises(d24.CrashValidationError):
                d24.validate_crash_idempotency_report(candidate)
        failure = d24._failure_report()
        d24.validate_crash_idempotency_report(failure)
        bad_failure = copy.deepcopy(failure)
        name = d24.SCENARIO_NAMES[0]
        bad_failure["scenarios"][name]["summary"][
            d24.SCENARIO_SUMMARY_KEYS[name][0]
        ] = False
        with self.assertRaises(d24.CrashValidationError):
            d24.validate_crash_idempotency_report(bad_failure)

    def test_cli_drill_json_redaction_and_invalid_args(self) -> None:
        script = str(HERE / "crash_idempotency_drill.py")
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
        run = subprocess.run(
            [sys.executable, "-B", "-W", "error", script, "drill"],
            capture_output=True, text=True, timeout=120, env=env,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stderr, "")
        report = json.loads(run.stdout)
        d24.validate_crash_idempotency_report(report)
        self.assertEqual(report["status"], "ok")
        self.assert_redacted(report)
        for token in (
            "owner-alpha",
            "principal-alpha",
            "character-alpha",
            "note-024",
            "demo-001",
            "Synthetic Crash",
            "SELECT ",
            "sqlite",
            "/",
            "\\",
        ):
            self.assertNotIn(token, run.stdout)
        for args in (
            ["unknown", "secret-token", "synthetic-argument"],
            ["drill", "--bogus", "secret-token"],
            ["dri", "secret-token"],
            ["drill", "synthetic-argument"],
        ):
            bad = subprocess.run(
                [sys.executable, "-B", "-W", "error", script, *args],
                capture_output=True, text=True, timeout=30, env=env,
            )
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(bad.stderr, "")
            self.assertNotIn("secret-token", bad.stdout)
            self.assertNotIn("synthetic-argument", bad.stdout)
            failure_report = json.loads(bad.stdout)
            d24.validate_crash_idempotency_report(failure_report)
            self.assertEqual(failure_report["status"], "failed")

    def test_required_scenarios_summary_and_checks_exact(self) -> None:
        for name, func in (
            ("sender_crash_atomicity_and_response_recovery", d24._scenario_sender_crash),
            ("receiver_crash_receipt_loss_and_reconcile", d24._scenario_receiver_crash),
            ("crash_boundary_safety_and_cleanup", d24._scenario_boundary_safety),
        ):
            with self.subTest(name=name):
                owned: list[Path] = []
                result = func(owned)
                self.assertTrue(result["passed"], result["checks"])
                self.assertEqual(set(result["checks"]), set(d24.SCENARIO_CHECKS[name]))
                self.assertTrue(all(result["checks"].values()))
                self.assertEqual(
                    set(result["summary"]), set(d24.SCENARIO_SUMMARY_KEYS[name])
                )
                self.assertTrue(all(type(v) is int for v in result["summary"].values()))
                self.assertTrue(d24._summary_success_valid(name, result["summary"]))
                self.assertTrue(all(not os.path.lexists(p) for p in owned))
                self.assert_redacted(result)


def _close_conns_for_test(conns: list[sqlite3.Connection]) -> None:
    for conn in conns:
        d22.close_connection(conn)


if __name__ == "__main__":
    unittest.main()
