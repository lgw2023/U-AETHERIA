from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from durable_test_support import (  # noqa: E402
    AUTH,
    count_lines,
    make_spec,
    start_plugin,
)
from tools_runtime import (  # noqa: E402
    SqliteStore,
    ToolRequest,
    ToolRuntime,
)

CHILD = TESTS_DIR / "durable_child.py"


class DurableProcessTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.env = dict(os.environ)
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"

    def test_real_subprocess_race_same_request_executes_once(self) -> None:
        db = self.tmp / "race.sqlite3"
        count = self.tmp / "race-count.log"
        gate = self.tmp / "gate"
        procs: list[subprocess.Popen[str]] = []
        try:
            for _ in range(4):
                proc = subprocess.Popen(
                    [
                        sys.executable,
                        str(CHILD),
                        "race",
                        str(db),
                        str(count),
                        str(gate),
                        "req-race",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                    env=self.env,
                )
                procs.append(proc)
            gate.write_text("go", encoding="utf-8")
            outputs: list[str] = []
            for proc in procs:
                stdout, stderr = proc.communicate(timeout=15)
                self.assertEqual(
                    proc.returncode,
                    0,
                    f"child failed: stdout={stdout!r} stderr={stderr!r}",
                )
                outputs.append(stdout)
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
            gate.unlink(missing_ok=True)

        receipts = [
            json.loads(line)
            for output in outputs
            for line in output.splitlines()
            if line.strip()
        ]
        self.assertEqual(len(receipts), 4)
        statuses = [item["status"] for item in receipts]
        self.assertEqual(statuses.count("ok"), 1, statuses)
        self.assertTrue(
            all(
                status in {"ok", "unknown", "terminal_summary"}
                for status in statuses
            ),
            statuses,
        )
        self.assertEqual(count_lines(count), 1)

        parent_calls: list[int] = []
        runtime = ToolRuntime(store=SqliteStore(db))
        start_plugin(
            runtime,
            make_spec(
                handler=lambda args, ctx: parent_calls.append(args["value"])
                or {"counted": True}
            ),
        )
        query = runtime.query_receipt("req-race", "demo.count", AUTH)
        self.assertEqual(
            (query.state, query.status, query.code, query.result_available),
            ("terminal", "ok", "OK", False),
        )
        retry = runtime.invoke(
            ToolRequest("req-race", "demo.count", {"value": 1}), AUTH
        )
        self.assertEqual(
            (retry.status, retry.code, retry.result),
            ("terminal_summary", "OK", None),
        )
        self.assertEqual(parent_calls, [])
        self.assertEqual(count_lines(count), 1)

    def test_real_subprocess_crash_after_count_before_terminal_keeps_unknown(self) -> None:
        db = self.tmp / "crash.sqlite3"
        count = self.tmp / "crash-count.log"
        completed = subprocess.run(
            [
                sys.executable,
                str(CHILD),
                "crash",
                str(db),
                str(count),
                "req-crash",
            ],
            capture_output=True,
            text=True,
            timeout=15,
            env=self.env,
        )
        self.assertEqual(
            completed.returncode,
            23,
            f"stdout={completed.stdout!r} stderr={completed.stderr!r}",
        )
        self.assertEqual(count_lines(count), 1)

        calls: list[int] = []
        runtime = ToolRuntime(store=SqliteStore(db))
        start_plugin(
            runtime,
            make_spec(
                handler=lambda args, ctx: calls.append(args["value"])
                or {"unexpected": True}
            ),
        )
        query = runtime.query_receipt("req-crash", "demo.count", AUTH)
        self.assertEqual(
            (
                query.state,
                query.status,
                query.code,
                query.result_available,
            ),
            ("unknown", "unknown", "OUTCOME_UNKNOWN", False),
        )
        for _ in range(2):
            retry = runtime.invoke(
                ToolRequest("req-crash", "demo.count", {"value": 1}), AUTH
            )
            self.assertEqual(
                (retry.status, retry.code, retry.result),
                ("unknown", "OUTCOME_UNKNOWN", None),
            )
            self.assertEqual(count_lines(count), 1)
        self.assertEqual(calls, [])
        conn = sqlite3.connect(db)
        try:
            row = conn.execute(
                "SELECT phase, outcome_code FROM tool_requests "
                "WHERE request_id = ?",
                ("req-crash",),
            ).fetchone()
        finally:
            conn.close()
        self.assertEqual(row, ("claimed", None))
        self.assertEqual(
            runtime.query_receipt("req-crash", "demo.count", AUTH).state,
            "unknown",
        )


if __name__ == "__main__":
    unittest.main()
