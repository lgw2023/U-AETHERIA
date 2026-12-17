from __future__ import annotations

import gc
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent
for _entry in (str(TESTS_DIR), str(ROOT_DIR)):
    if _entry not in sys.path:
        sys.path.insert(0, _entry)

import stability_acceptance as sa  # noqa: E402


def _sample(index: int) -> dict[str, Any]:
    value = index * 10
    sample: dict[str, Any] = {
        "label": "start" if index == 0 else "periodic",
        "wall_utc": f"2000-01-01T00:00:{index:02d}.000000Z",
        "t_rel_s": round(index * 0.5, 6),
        "loop_iterations": index,
        "cycles": index * 2,
        "rss_bytes": 10_000_000 + value,
        "peak_rss_bytes": 11_000_000 + value,
        "cpu_total_s": round(index * 0.25, 6),
        "threads_os": 10 + index,
        "threads_python": 5 + index,
        "fds": 3 + index,
        "live_children": 0,
        "total_service_connections": 3 + index,
        "queued_tasks": 0,
        "running_tasks": 0,
        "active_dispatches": 0,
        "tracked_tasks": index,
        "active_grants": 0,
        "pending_events": 0,
        "confirmed_reaped_children": index,
        "sealed_tasks": 0,
        "sealed_tasks_total": index,
        "retired_grants": 0,
        "runtime_full_receipts": 0,
        "runtime_sealed_requests": 0,
        "runtime_evicted_requests_total": index,
        "runtime_retention_candidates": 0,
        "runtime_retention_candidates_peak": 1,
        "runtime_retention_candidates_pruned": 0,
        "route_cache_entries": 8,
        "route_cache_evictions": 0,
        "cold_history_rows": index * 2,
        "cold_claim_rows": 0,
        "cold_terminal_rows": index * 2,
        "cold_unknown_rows": 0,
        "reliable_claims_total": index * 2,
        "reliable_finishes_total": index * 2,
        "cold_spilled_tasks_total": index * 2,
        "cold_capacity_rejections_total": 0,
        "cold_queries_total": index * 2,
        "cold_duplicates_total": 0,
        "cold_conflicts_total": 0,
        "history_store_page_count": 8 + index,
        "history_store_file_bytes": (8 + index) * 4096,
        "history_store_freelist_count": 0,
        "sqlite_store_page_count": 4 + index,
        "sqlite_store_file_bytes": (4 + index) * 4096,
        "workload_counts": {"cycles": index * 2, "lost_reply": index},
        "actual_executions": {"soak.echo": index * 2},
        "expected_faults_seen": {"sqlite_unavailable_query": index},
        "service_connections": {"auth": 1, "main": 1, "sqlite": 1},
        "service_threads": {"auth": 1, "main": 2, "sqlite": 1},
        "managers": {
            "main": {"tracked_tasks": index, "runtime_full_receipts": 0},
            "auth": {"tracked_tasks": 0, "runtime_full_receipts": 0},
            "sqlite": {"tracked_tasks": 0, "runtime_full_receipts": 0},
        },
        "cold_store_error": None,
        "sqlite_store_error": None,
        "unmapped_future_field": {"nested": [index, None, True]},
    }
    return sample


class StabilityRetentionTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.mkdtemp(prefix=".p14st", dir=str(ROOT_DIR))
        os.chmod(temp, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(temp, ignore_errors=True)
        )
        self.tmp = Path(temp)

    def test_sample_spool_preserves_fields_timepoints_evidence_and_summary(
        self,
    ) -> None:
        samples = [_sample(index) for index in range(5)]
        spool_path = self.tmp / "samples.jsonl"
        with mock.patch.object(
            gc, "collect", side_effect=AssertionError("forced gc")
        ):
            spool = sa._SampleSpool(spool_path)
            for sample in samples:
                spool.append(sample)
            spool.close()
            self.assertEqual(len(spool), len(samples))
            stats = spool.storage_stats()
            self.assertEqual(stats["mode"], "private_jsonl_spool")
            self.assertFalse(stats["in_memory_sample_list"])
            self.assertFalse(stats["forced_gc_collect_used"])
            self.assertEqual(stats["retained_sample_dicts"], 2)
            self.assertEqual(stats["sample_count"], len(samples))
            self.assertGreater(stats["spool_file_bytes"], 0)
            parsed = [json.loads(line) for line in spool.iter_lines()]
            self.assertEqual(parsed, samples)
            self.assertEqual(
                [item["label"] for item in parsed],
                ["start", "periodic", "periodic", "periodic", "periodic"],
            )
            self.assertEqual(
                [item["t_rel_s"] for item in parsed],
                [sample["t_rel_s"] for sample in samples],
            )
            self.assertEqual(
                [item["wall_utc"] for item in parsed],
                [sample["wall_utc"] for sample in samples],
            )
            self.assertEqual(
                spool.summary(), sa._summarize_samples(samples)
            )
            self.assertEqual(
                spool.summary()["first"], samples[0]
            )
            self.assertEqual(
                spool.summary()["last"], samples[-1]
            )
            evidence = {
                "schema_version": 1,
                "status": "passed",
                "metrics": {
                    "sample_count": len(spool),
                    "samples": None,
                    "sampling_storage": stats,
                    "summary": spool.summary(),
                },
            }
            output = self.tmp / "evidence.json"
            sa._write_evidence(
                output, evidence, sample_spool=spool
            )
        written = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(written["metrics"]["samples"], samples)
        self.assertEqual(
            written["metrics"]["sampling_storage"], stats
        )
        self.assertEqual(
            written["metrics"]["summary"], spool.summary()
        )
        self.assertNotIn(str(self.tmp), json.dumps(written))

    def test_process_children_streaming_preserves_complete_evidence(
        self,
    ) -> None:
        samples = [_sample(0)]
        spool = sa._SampleSpool(self.tmp / "samples.jsonl")
        for sample in samples:
            spool.append(sample)
        spool.close()
        recorder = sa._Recorder(compact=True)
        expected_children = []
        for index in range(4):
            entry = recorder.register_process_child(
                300000 + index, "normal"
            )
            recorder.mark_process_child_reaped(
                entry, round(index * 0.1, 6)
            )
            expected_children.append(
                {
                    "trace_index": index + 1,
                    "pid": 300000 + index,
                    "mode": "normal",
                    "reaped": True,
                    "reaped_at_rel_s": round(index * 0.1, 6),
                    "reaped_at_utc": entry.reaped_at_utc,
                }
            )
        evidence = {
            "schema_version": 1,
            "metrics": {
                "sample_count": 1,
                "samples": None,
                "summary": spool.summary(),
            },
            "workloads": {
                "process_children": None,
                "process_children_summary": {
                    "traced": 4,
                    "confirmed_reaped": 4,
                    "unconfirmed": 0,
                },
            },
        }
        output = self.tmp / "children.json"
        with mock.patch.object(
            gc, "collect", side_effect=AssertionError("forced gc")
        ):
            sa._write_evidence(
                output,
                evidence,
                sample_spool=spool,
                process_children_entries=(
                    recorder.iter_process_children_evidence()
                ),
            )
        written = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(
            written["workloads"]["process_children"],
            expected_children,
        )
        self.assertEqual(
            written["workloads"]["process_children_summary"],
            {"traced": 4, "confirmed_reaped": 4, "unconfirmed": 0},
        )
        self.assertEqual(
            written["metrics"]["samples"], samples
        )

    def test_lock_release_failure_is_acceptance_failure(self) -> None:
        self.assertTrue(
            sa._sqlite_lock_release_ok(
                {"rollback_ok": True, "close_ok": True}
            )
        )
        for bad in (
            {"rollback_ok": False, "close_ok": True},
            {"rollback_ok": True, "close_ok": False},
            {"rollback_ok": None, "close_ok": True},
            {"rollback_ok": True, "close_ok": None},
            {},
        ):
            self.assertFalse(sa._sqlite_lock_release_ok(bad))

    def test_spool_handles_empty_and_single_sample_summary(self) -> None:
        empty_path = self.tmp / "empty.jsonl"
        empty = sa._SampleSpool(empty_path)
        empty.close()
        self.assertEqual(empty.summary(), {"first": None, "last": None, "peaks": {}})
        self.assertEqual(empty.storage_stats()["retained_sample_dicts"], 0)
        self.assertEqual(list(empty.iter_lines()), [])
        single_path = self.tmp / "single.jsonl"
        single = sa._SampleSpool(single_path)
        sample = _sample(0)
        single.append(sample)
        single.close()
        summary = single.summary()
        self.assertEqual(summary["first"], sample)
        self.assertEqual(summary["last"], sample)
        self.assertEqual(
            summary["cpu_end_minus_first_s"], 0.0
        )
        self.assertEqual(single.storage_stats()["retained_sample_dicts"], 1)

    def test_query_view_projection_handles_null_receipt_strictly(self) -> None:
        terminal_null = {
            "operation": "soak-sql-op",
            "tool_call_id": "sql-1",
            "tool_id": "soak.sqlite",
            "state": "terminal",
            "status": "ok",
            "code": "OK",
            "message": "ok",
            "accepted": True,
            "result_available": False,
            "reclaimed": True,
            "evidence": "persistent",
            "receipt": None,
        }
        projected = sa._project_query_view(terminal_null)
        self.assertEqual(projected["state"], "terminal")
        self.assertEqual(projected["status"], "ok")
        self.assertEqual(projected["code"], "OK")
        self.assertFalse(projected["receipt_present"])
        self.assertTrue(projected["receipt_null"])
        self.assertIsNone(sa._view_receipt_result(terminal_null))
        storage_error = dict(
            terminal_null,
            state="storage_error",
            status="storage_error",
            code="STORAGE_UNAVAILABLE",
        )
        projected_error = sa._project_query_view(storage_error)
        self.assertEqual(
            projected_error["state"], "storage_error"
        )
        self.assertEqual(
            projected_error["code"], "STORAGE_UNAVAILABLE"
        )
        self.assertTrue(projected_error["receipt_null"])
        self.assertEqual(
            sa._view_receipt_result(storage_error), None
        )

    def test_spool_integrity_failures_abort_evidence_instead_of_passed(
        self,
    ) -> None:
        sample = _sample(0)

        def make_spool(name: str):
            path = self.tmp / name
            spool = sa._SampleSpool(path)
            spool.append(sample)
            spool.close()
            return path, spool

        # Missing source (including an empty spool's source) must fail
        # explicitly and never publish evidence.
        path, spool = make_spool("missing.jsonl")
        path.unlink()
        with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
            list(spool.iter_lines())
        self.assertIn("missing", str(ctx.exception))
        evidence = {
            "schema_version": 1,
            "metrics": {"sample_count": 1, "samples": None},
        }
        output = self.tmp / "missing-evidence.json"
        with self.assertRaises(sa._SampleSpoolIntegrityError):
            sa._write_evidence(output, evidence, sample_spool=spool)
        self.assertFalse(output.exists())
        self.assertEqual(
            list(self.tmp.glob(".soak-evidence-*")), []
        )
        empty_path = self.tmp / "empty-missing.jsonl"
        empty_spool = sa._SampleSpool(empty_path)
        empty_spool.close()
        empty_path.unlink()
        with self.assertRaises(sa._SampleSpoolIntegrityError):
            empty_spool.verify_integrity()

        # Truncated source (byte count mismatch) and extra bytes mismatch.
        path, spool = make_spool("truncated.jsonl")
        raw = path.read_bytes()
        path.write_bytes(raw[:-5])
        with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
            list(spool.iter_lines())
        self.assertIn("byte mismatch", str(ctx.exception))
        with self.assertRaises(sa._SampleSpoolIntegrityError):
            spool.verify_integrity()
        output2 = self.tmp / "truncated-evidence.json"
        with self.assertRaises(sa._SampleSpoolIntegrityError):
            sa._write_evidence(output2, evidence, sample_spool=spool)
        self.assertFalse(output2.exists())
        path.write_bytes(raw + b"x")
        with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
            spool.verify_integrity()
        self.assertIn("byte mismatch", str(ctx.exception))

        # Written line count mismatch with matching byte count.
        path, spool = make_spool("count.jsonl")
        spool._count = 2
        with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
            spool.verify_integrity()
        self.assertIn("line count mismatch", str(ctx.exception))
        spool._count = 0
        with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
            spool.verify_integrity()
        self.assertIn("exceeds written count", str(ctx.exception))

        # Same-byte-count valid JSON modification must be caught by digest.
        path2 = self.tmp / "digest.jsonl"
        spool2 = sa._SampleSpool(path2)
        first_sample = _sample(0)
        spool2.append(first_sample)
        spool2.close()
        raw_line = path2.read_bytes()
        self.assertIn(b'"cycles":0', raw_line)
        modified = raw_line.replace(b'"cycles":0', b'"cycles":1', 1)
        self.assertEqual(len(modified), len(raw_line))
        path2.write_bytes(modified)
        with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
            spool2.verify_integrity()
        self.assertIn("SHA-256", str(ctx.exception))

        # A missing final newline is detected as a truncated line/byte
        # mismatch and never yields a complete evidence document.
        path3, spool3 = make_spool("no-newline.jsonl")
        raw3 = path3.read_bytes()
        path3.write_bytes(raw3[:-1])
        with self.assertRaises(sa._SampleSpoolIntegrityError):
            list(spool3.iter_lines())

        # Unclosed spool cannot be read/published before deterministic close.
        path4 = self.tmp / "open.jsonl"
        spool4 = sa._SampleSpool(path4)
        spool4.append(sample)
        try:
            with self.assertRaises(sa._SampleSpoolIntegrityError) as ctx:
                list(spool4.iter_lines())
            self.assertIn("must be closed", str(ctx.exception))
        finally:
            spool4.close()

    def test_stability_null_receipt_fails_strict_with_sanitized_diagnostic(
        self,
    ) -> None:
        wrapper = self.tmp / "inject_storage_error.py"
        output = self.tmp / "injected-evidence.json"
        wrapper.write_text(
            """
import sys
from pathlib import Path

root = Path(sys.argv[1])
out = sys.argv[2]
sys.path.insert(0, str(root))
from tools_runtime import AsyncTaskManager, TaskStatus

_original = AsyncTaskManager.query_task
_fired = {"value": False}

def query_task(self, request_id, tool_id, authorization):
    status = _original(self, request_id, tool_id, authorization)
    if (
        not _fired["value"]
        and status.state == "terminal"
        and status.tool_id == "soak.sqlite"
        and status.status == "ok"
        and status.receipt is not None
    ):
        _fired["value"] = True
        self._record_query_diagnostic(
            {
                "source": "injected.query_storage_error",
                "state": "storage_error",
                "code": "STORAGE_UNAVAILABLE",
                "storage_error": True,
                "receipt_present": False,
                "runtime_domain": {
                    "validation_source": "fast_host",
                    "stage": "user_version",
                    "store_stage": "signature_check",
                    "sqlite_errorname": "SQLITE_BUSY",
                    "sqlite_errorcode": 5,
                    "error_text": "database is locked",
                    "code": "STORAGE_UNAVAILABLE",
                },
            }
        )
        return TaskStatus(
            request_id=status.request_id,
            tool_id=status.tool_id,
            state="storage_error",
            status="storage_error",
            code="STORAGE_UNAVAILABLE",
            message="Receipt storage is unavailable; no receipt can be read.",
            accepted=False,
            cold_history=True,
        )
    return status

AsyncTaskManager.query_task = query_task
import stability_acceptance as sa
raise SystemExit(
    sa.main(
        [
            "--duration", "2.0",
            "--sample-interval", "0.5",
            "--cycle-interval", "0.3",
            "--auth-interval", "0.5",
            "--queue-interval", "0.5",
            "--sqlite-interval", "0.2",
            "--process-interval", "0.5",
            "--retention-profile", "governed",
            "--output", out,
        ]
    )
)
""",
            encoding="utf-8",
        )
        environment = dict(os.environ)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                "-W",
                "error::ResourceWarning",
                str(wrapper),
                str(ROOT_DIR),
                str(output),
            ],
            cwd=str(ROOT_DIR),
            env=environment,
            capture_output=True,
            text=True,
            timeout=40,
            check=False,
        )
        self.assertEqual(completed.returncode, 1, completed.stderr)
        self.assertTrue(output.is_file(), completed.stderr)
        text = output.read_text(encoding="utf-8")
        evidence = json.loads(text)
        self.assertEqual(evidence["status"], "failed")
        failure = evidence["judgment"]["failure"]
        self.assertEqual(failure["type"], "AcceptanceFailure")
        self.assertNotIn("AttributeError", failure["message"])
        failed = {
            entry["check"]: entry
            for entry in evidence["judgment"]["failed_checks"]
        }
        self.assertIn("sqlite.recovery_terminal_result", failed)
        detail = failed["sqlite.recovery_terminal_result"]["detail"]
        for needle in (
            "'state': 'storage_error'",
            "'code': 'STORAGE_UNAVAILABLE'",
            '"sqlite_phase": "recovery_query_terminal"',
            '"stage": "workload:sqlite_fault"',
            '"lock":',
            '"rollback_ok": true',
            '"close_ok": true',
            '"execution":',
            '"expected_total":',
            '"actual_total":',
            '"actual_this_value":',
            '"domain_check":',
            '"source": "injected.query_storage_error"',
            '"sqlite_errorname": "SQLITE_BUSY"',
            '"sqlite_errorcode": 5',
            '"host_probe":',
            '"cold_probe":',
            '"receipt_null": true',
        ):
            self.assertIn(needle, detail)
        self.assertNotIn(str(ROOT_DIR), detail)
        self.assertNotIn(str(self.tmp), detail)
        self.assertNotIn("/private/", detail)
        self.assertIn("sqlite.recovery_terminal_result", completed.stderr)


if __name__ == "__main__":
    unittest.main()
