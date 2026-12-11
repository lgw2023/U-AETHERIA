"""Exercise the real kqueue renderer exit and wake paths on macOS."""
import select
import subprocess
import sys
import threading
from types import SimpleNamespace
import unittest

from pet_window import RendererStop


@unittest.skipUnless(hasattr(select, "kqueue"), "macOS process events")
class RendererStopTests(unittest.TestCase):
    def test_exit_and_explicit_stop(self):
        for explicit_stop in (False, True):
            with self.subTest(explicit_stop=explicit_stop):
                self.exercise(explicit_stop)

    def exercise(self, explicit_stop):
        stop = RendererStop()
        runtime = SimpleNamespace(quit=False, on_quit=None)
        body = "import time; time.sleep(10)" if explicit_stop else "pass"
        proc = subprocess.Popen([sys.executable, "-c", body])
        finished = threading.Event()
        errors = []

        def wait():
            try:
                stop.wait_for_renderer(proc, runtime)
            except BaseException as exc:
                errors.append(exc)
            finally:
                finished.set()

        waiter = threading.Thread(target=wait)
        waiter.start()
        try:
            if explicit_stop:
                stop.set()
            self.assertTrue(finished.wait(2))
            self.assertEqual(errors, [])
            self.assertEqual(proc.poll(), None if explicit_stop else 0)
        finally:
            stop.set()
            if proc.poll() is None:
                proc.terminate()
            proc.wait(timeout=4)
            waiter.join(timeout=4)
            self.assertFalse(waiter.is_alive())
