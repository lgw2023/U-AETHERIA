"""Unit tests for scripts/checks/process_tree_guard.py (W13 dev-only monitor)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import subprocess
import sys
import unittest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "checks" / "process_tree_guard.py"
_SPEC = importlib.util.spec_from_file_location("process_tree_guard", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
guard = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(guard)


class ProcessTreeGuardTests(unittest.TestCase):
    def test_tracks_live_descendant_detects_survivor_and_confirms_reap(self) -> None:
        code = (
            "import subprocess, sys, time; "
            "c = subprocess.Popen([sys.executable, '-B', '-S', '-E', '-c', 'import time; time.sleep(30)']); "
            "sys.stdout.write(str(c.pid) + '\\n'); sys.stdout.flush(); "
            "time.sleep(30)"
        )
        parent = subprocess.Popen(
            [sys.executable, "-B", "-S", "-E", "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        grandchild_pid: int | None = None
        try:
            assert parent.stdout is not None
            line = parent.stdout.readline().strip()
            grandchild_pid = int(line)

            watch = guard.ProcessTreeWatch([parent.pid])
            pids_alive = {item["pid"] for item in watch.surviving()}
            self.assertIn(parent.pid, pids_alive)
            self.assertIn(grandchild_pid, pids_alive)

            with self.assertRaises(AssertionError):
                watch.assert_all_reaped(timeout_s=0.05)

            parent.kill()
            parent.wait(timeout=5.0)
            # Grandchild is still alive as an orphan until explicitly reaped!
            still_alive = {item["pid"] for item in watch.surviving()}
            self.assertIn(grandchild_pid, still_alive)
            self.assertEqual(guard.main(["--assert-gone", str(grandchild_pid), "--timeout", "0.05"]), 1)
        finally:
            if parent.poll() is None:
                parent.kill()
                parent.wait(timeout=5.0)
            if parent.stdout is not None:
                parent.stdout.close()
            if grandchild_pid is not None:
                try:
                    import os
                    import signal

                    os.kill(grandchild_pid, signal.SIGKILL)
                    os.waitpid(grandchild_pid, 0)
                except OSError:
                    pass

        assert grandchild_pid is not None
        watch.assert_all_reaped(timeout_s=1.0)
        self.assertEqual(guard.main(["--assert-gone", str(parent.pid), str(grandchild_pid), "--timeout", "0.5"]), 0)


if __name__ == "__main__":
    unittest.main()
