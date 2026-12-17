from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = TESTS_DIR.parent


class DualStorePerfDiagnosticsCLITests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.mkdtemp(prefix=".p14cli", dir=str(ROOT_DIR))
        os.chmod(temp, 0o700)
        self.addCleanup(
            lambda: shutil.rmtree(temp, ignore_errors=True)
        )
        self.tmp = Path(temp)

    def test_cli_smoke_strict_counts_threads_cleanup_and_collector_split(
        self,
    ) -> None:
        output = self.tmp / "diag.json"
        before_temp = {
            path.name
            for path in ROOT_DIR.glob(".dsdiag-*")
            if path.is_dir()
        }
        environment = dict(os.environ)
        environment["PYTHONDONTWRITEBYTECODE"] = "1"
        command = [
            sys.executable,
            "-B",
            "-W",
            "error::ResourceWarning",
            str(ROOT_DIR / "dual_store_perf_diagnostics.py"),
            "--output",
            str(output),
            "--invokes",
            "12",
            "--queries",
            "12",
            "--manager-tasks",
            "3",
            "--repeat",
            "2",
            "--counter-ops",
            "5",
            "--attribution-ops",
            "8",
            "--duration",
            "0.6",
            "--sample-interval",
            "0.2",
            "--long-scenario",
            "paired",
            "--long-query-every",
            "4",
            "--object-audit",
            "--collector-samples",
            "12",
            "--collector-process-records",
            "20",
        ]
        completed = subprocess.run(
            command,
            cwd=str(ROOT_DIR),
            env=environment,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue(output.is_file())
        text = output.read_text(encoding="utf-8")
        self.assertNotIn(str(ROOT_DIR), text)
        self.assertNotIn(str(self.tmp), text)
        evidence = json.loads(text)
        self.assertEqual(evidence["status"], "passed")
        self.assertEqual(evidence["failed_checks"], [])
        self.assertEqual(evidence["parameters"]["collector_samples"], 12)
        self.assertEqual(
            evidence["parameters"]["collector_process_records"], 20
        )
        workload = evidence["workload"]
        self.assertIsInstance(workload, dict)
        self.assertEqual(
            workload["handler_executions"],
            workload["warmup_invokes"] + 12,
        )
        manager = evidence["manager"]
        self.assertTrue(manager["enabled"])
        self.assertEqual(
            manager["handler_executions"],
            manager["tasks"] + manager["warmup_tasks"],
        )
        self.assertEqual(manager["shutdown"]["status"], "ok")
        self.assertEqual(
            manager["shutdown"]["code"], "SHUTDOWN_COMPLETE"
        )
        self.assertEqual(manager["shutdown"]["unfinished_tasks"], 0)
        self.assertEqual(manager["shutdown"]["lingering_workers"], 0)
        counters = evidence["validation_io_counters"]
        self.assertEqual(
            counters["invoke"]["handler_executions"],
            counters["invoke"]["warmup_invokes"] + 5,
        )
        self.assertEqual(
            counters["manager_task"]["handler_executions"],
            counters["manager_task"]["tasks"]
            + counters["manager_task"]["warmup_tasks"],
        )
        for phase in evidence["attribution"]["phases"]:
            self.assertEqual(
                phase["handler_executions"],
                phase["warmup_invokes"] + phase["ops"],
            )
        long_run = evidence["long_run"]
        self.assertTrue(long_run["enabled"])
        self.assertEqual(
            long_run["handler_executions"],
            long_run["invokes"] + min(5, max(1, 5)),
        )
        self.assertGreater(len(long_run["samples"]), 0)
        collector = evidence["collector_attribution"]
        self.assertTrue(collector["enabled"])
        self.assertFalse(collector["forced_gc_collect_used"])
        self.assertFalse(
            collector["samples"]["legacy_in_memory"][
                "retained_deep_bytes"
            ]
            <= collector["samples"]["spooled"]["retained_deep_bytes"]
        )
        self.assertTrue(
            collector["samples"]["spooled"][
                "roundtrip_all_samples_verified"
            ]
        )
        self.assertEqual(collector["samples"]["count"], 12)
        self.assertEqual(collector["process_children"]["count"], 20)
        self.assertEqual(
            collector["collector_ledger"]["compact"]["actual_values"],
            12,
        )
        cleanup = evidence["cleanup"]
        self.assertTrue(cleanup["temp_dir_removed"])
        self.assertTrue(cleanup["fd_count_returns_to_baseline"])
        self.assertEqual(cleanup["lingering_thread_names"], [])
        self.assertEqual(cleanup["errors"], [])
        after_temp = {
            path.name
            for path in ROOT_DIR.glob(".dsdiag-*")
            if path.is_dir()
        }
        self.assertEqual(after_temp, before_temp)

    def test_cli_rejects_output_inside_private_temp_and_nonpositive_limits(
        self,
    ) -> None:
        # Argument validation stays explicit and fails before heavy work.
        completed = subprocess.run(
            [
                sys.executable,
                "-B",
                str(ROOT_DIR / "dual_store_perf_diagnostics.py"),
                "--output",
                str(self.tmp / "bad.json"),
                "--collector-samples",
                "-1",
            ],
            cwd=str(ROOT_DIR),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 2)
        self.assertIn(
            "--collector-samples must be >= 0",
            completed.stderr,
        )


if __name__ == "__main__":
    unittest.main()
