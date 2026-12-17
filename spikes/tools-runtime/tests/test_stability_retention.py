from __future__ import annotations

import gc
import json
import os
import shutil
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
