import os
from pathlib import Path
import signal
import subprocess
import sys
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from host import Host
from isolation import HERE, isolated_env, launch_fixture
from wire import MAX_FRAME, Reader, WireError, send


class SpikeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="aetheria-spike-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def start(self, host, scenario, op="op-1"):
        return host.ask("start", operation_id=op, scenario=scenario)["operation"]

    def operation(self, host, status, op="op-1"):
        return host.event("operation", operation_id=op, status=status)

    def approve(self, host, allow, op="op-1"):
        approval = self.operation(host, "awaiting_approval", op)
        tool = approval["tool_call_id"]
        self.assertEqual(host.ask("approve", operation_id=op, tool_call_id="wrong", allow=True)["error"],
                         "invalid_approval")
        self.assertTrue(host.ask("approve", operation_id=op, tool_call_id=tool, allow=allow)["ok"])
        return tool

    def effects(self, root):
        path = root / "companion/dsh/receipts.sqlite"
        with sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True) as db:
            return db.execute("SELECT operation_id, tool_call_id FROM effects").fetchall()

    def stopped(self, pid):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.02)
        self.fail("owned runtime still present")

    def test_parallel_profiles_and_owned_shutdown(self):
        with patch.dict(os.environ, {"WORK_SECRET": "secret-must-not-leak"}):
            worker = launch_fixture(self.root / "work", "work")
            with worker:
                try:
                    status = Reader(worker.stdout.fileno())
                    work = status.until(lambda f: f["event"] == "ready")
                    with Host(self.root / "app") as host:
                        self.assertNotEqual(host.runtime["pid"], work["pid"])
                        self.assertEqual(host.runtime["profile"], "companion")
                        self.assertEqual(set(host.runtime["plugins"].values()),
                                         {"unapproved", "saved", "load_failed", "available"})
                        self.assertTrue(all(name.startswith("companion-") for name in host.runtime["plugins"]))
                        self.assertEqual(self.start(host, "chat")["status"], "streaming")
                        self.operation(host, "succeeded")
                    self.stopped(host.runtime["pid"])
                    send(worker.stdin, {"method": "probe", "id": 1})
                    probe = status.until(lambda f: f.get("id") == 1)
                    self.assertTrue(probe["isolated"])
                    self.assertTrue(all(name.startswith("work-") for name in probe["plugins"]))
                    self.assertNotIn("secret-must-not-leak", str(probe))
                finally:
                    worker.stdin.close()
                    worker.wait(timeout=3)

    def test_stream_and_interrupt(self):
        with Host(self.root) as host:
            self.start(host, "chat")
            for sequence in (1, 2, 3):
                self.assertEqual(host.event("delta", operation_id="op-1")["sequence"], sequence)
            self.operation(host, "succeeded")
            self.start(host, "interrupt", "op-2")
            host.event("delta", operation_id="op-2")
            self.assertTrue(host.ask("cancel", operation_id="op-2")["ok"])
            self.operation(host, "cancelled", "op-2")
            self.assertEqual(host.ask("status", operation_id="op-2")["operation"]["status"], "cancelled")
            self.assertFalse(any(f["event"] == "delta" and f["operation_id"] == "op-2"
                                 for f in host.reader.pending))

    def test_approval_and_running_tool_cancel(self):
        with Host(self.root) as host:
            self.start(host, "tool")
            self.approve(host, False)
            self.operation(host, "denied")
            self.assertEqual(self.effects(self.root), [])
            self.start(host, "tool", "op-2")
            tool = self.approve(host, True, "op-2")
            self.operation(host, "succeeded", "op-2")
            self.assertEqual(self.effects(self.root), [("op-2", tool)])
            self.assertEqual(self.start(host, "tool", "op-2")["tool_call_id"], tool)
            self.assertEqual(host.ask("start", operation_id="op-2", scenario="chat")["error"], "id_conflict")
            self.start(host, "tool_cancel", "op-3")
            self.approve(host, True, "op-3")
            host.event("tool_running")
            self.assertTrue(host.ask("cancel", operation_id="op-3")["ok"])
            self.operation(host, "cancelled", "op-3")
            self.assertEqual(self.effects(self.root), [("op-2", tool)])

    def test_lost_receipt_and_absent_receipt_are_reconciled_without_retry(self):
        with Host(self.root) as host:
            for op, scenario, result in (("op-1", "lost_receipt", "succeeded"),
                                         ("op-2", "missing_receipt", "unknown")):
                self.start(host, scenario, op)
                tool = self.approve(host, True, op)
                self.assertEqual(self.operation(host, "unknown", op)["tool_call_id"], tool)
                host.event("runtime_unavailable")
                self.assertTrue(host.ask("restart")["ok"])
                host.event("runtime_ready")
                host.ask("status", operation_id=op)
                self.assertEqual(host.event("reconciled", operation_id=op)["status"], result)
                self.assertEqual(host.ask("status", operation_id=op)["operation"]["status"], result)
                if result == "unknown":
                    host.event("reconciled", operation_id=op, status="unknown")
                self.assertEqual(self.start(host, scenario, op)["status"], result)
            self.assertEqual(len(self.effects(self.root)), 1)

    def test_runtime_exit_and_core_crash_preserve_state(self):
        with Host(self.root) as host:
            self.start(host, "crash")
            self.operation(host, "unknown")
            host.event("runtime_unavailable")
            self.assertTrue(host.ask("restart")["ok"])
            runtime = host.event("runtime_ready")
            self.start(host, "tool_cancel", "op-2")
            tool = self.approve(host, True, "op-2")
            host.event("tool_running")
            host.core.kill()
            host.core.wait(timeout=2)
            self.stopped(runtime["pid"])
            generation = host.generation
        with Host(self.root) as restored:
            self.assertNotEqual(generation, restored.generation)
            self.assertEqual(restored.ask("status", operation_id="op-2")["operation"]["tool_call_id"], tool)
            restored.event("reconciled", operation_id="op-2", status="unknown")
            self.assertEqual(self.start(restored, "tool_cancel", "op-2")["status"], "unknown")
            self.assertEqual(self.effects(self.root), [])
            self.start(restored, "chat", "op-3")
            self.operation(restored, "succeeded", "op-3")

    def test_unconfigured_tool_reports_terminal_with_original_call_id(self):
        with Host(self.root, configured=False) as host:
            started = self.start(host, "tool")
            failed = self.operation(host, "model_unconfigured")
            self.assertTrue(started["tool_call_id"])
            self.assertEqual(failed["tool_call_id"], started["tool_call_id"])
            self.assertEqual(host.ask("status", operation_id="op-1")["operation"]["status"],
                             "model_unconfigured")
            self.assertEqual(self.effects(self.root), [])

    def test_unconfigured_provider_timeout_and_single_writer(self):
        with Host(self.root, configured=False) as host:
            self.start(host, "chat")
            self.operation(host, "model_unconfigured")
            with self.assertRaises(EOFError):
                Host(self.root)
        with Host(self.root) as host:
            self.start(host, "timeout", "op-2")
            self.operation(host, "provider_timeout", "op-2")
            self.start(host, "chat", "op-3")
            self.operation(host, "succeeded", "op-3")

    def test_handshake_scope_sequence_and_generation(self):
        for overrides in ({"token": "wrong"}, {"version": 2}, {"generation": "old"}):
            with Host(self.root, authenticate=False) as host:
                self.assertEqual(host.hello(**overrides)["error"], "unauthenticated")
                self.assertEqual(host.core.wait(timeout=2), 0)
        with Host(self.root, scope="projection") as host:
            self.assertEqual(host.ask("start", operation_id="op-1", scenario="chat",
                                      principal="host")["error"], "forbidden")
            self.assertEqual(host.ask("status", operation_id="op-1", generation="old")["error"],
                             "stale_or_replayed")
            self.assertIsNone(host.ask("status", operation_id="op-1")["operation"])
            self.assertEqual(host.ask("status", operation_id="op-1", seq=host.seq)["error"],
                             "stale_or_replayed")

    def test_framing_rejects_oversize_and_invalid_json(self):
        with self.assertRaises(WireError):
            send(None, {"prompt": "x" * MAX_FRAME})
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, "rb") as inp, os.fdopen(write_fd, "wb") as out:
            out.write(b"invalid\n")
            out.flush()
            with self.assertRaises(WireError):
                Reader(inp.fileno()).receive_ready()

    def test_host_crash_closes_the_core_and_runtime(self):
        env = isolated_env(self.root / "outer")
        code = """
from pathlib import Path
import signal
from host import Host
from wire import send
import sys
host = Host(Path(sys.argv[1]))
send(sys.stdout.buffer, {"core": host.core.pid, "runtime": host.runtime["pid"]})
signal.pause()
"""
        with subprocess.Popen([sys.executable, "-c", code, str(self.root)],
                              cwd=HERE, env=env, stdout=subprocess.PIPE) as process:
            try:
                reader = Reader(process.stdout.fileno())
                pids = reader.until(lambda frame: "runtime" in frame)
            finally:
                process.kill()
                process.wait(timeout=2)
            self.stopped(pids["core"])
            self.stopped(pids["runtime"])

    def test_forced_shutdown_when_core_cannot_read(self):
        host = Host(self.root)
        with host:
            os.kill(host.core.pid, signal.SIGSTOP)
        self.assertEqual(host.core.returncode, -signal.SIGKILL)
        self.stopped(host.runtime["pid"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
