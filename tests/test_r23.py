"""A retired WebKit receipt never becomes a motion acknowledgement."""

import unittest

from adapters.native.stages import reconcile


class ReceiptTest(unittest.TestCase):
    def test_crossing_control(self):
        k = ("view", 1, 407, 736, 28590)
        host = {k: dict(committed=10, attempt=0)}
        reply = {k: dict(status="late", critical=False, attempt=0)}
        barrier = {("view", 408): 11}
        found = reconcile([k], host, reply, {k}, barrier)
        self.assertEqual(found[0]["sequence"], 28590)
        self.assertEqual(found[0]["beforeInvalidationMs"], 1)
        self.assertFalse(reconcile([], {}, reply, {k}, barrier))
        with self.assertRaises(AssertionError):
            reconcile([k], host, {}, {k}, barrier)
        with self.assertRaises(AssertionError):
            reconcile([k], host, reply, set(), barrier)
        with self.assertRaises(AssertionError):
            reconcile([k], host, reply, {k}, {("view", 408): 9})
        with self.assertRaises(AssertionError):
            reconcile([k], host, {k: dict(reply[k], critical=True)}, {k}, barrier)
        with self.assertRaises(AssertionError):
            reconcile([k], host, {k: dict(reply[k], attempt=1)}, {k}, barrier)
        with self.assertRaises(AssertionError):
            reconcile([], {}, {k: dict(reply[k], status="committed")}, set(), barrier)


class ArchiveTests(unittest.TestCase):
    def test_blocked_writer_does_not_block_offers_and_drains_in_order(self):
        import json
        import threading
        from adapters.native.archive import Archive

        entered, release = threading.Event(), threading.Event()
        rows = []

        class Slow:
            def write(self, line):
                entered.set()
                if not release.wait(2):
                    raise TimeoutError
                rows.extend(json.loads(line))

        sink = Archive(Slow())
        sink.offer([0])
        self.assertTrue(entered.wait(1))
        for i in range(1, 17):
            sink.offer([i])
        self.assertEqual(rows, [])
        release.set()
        stats = sink.finish([17])
        self.assertEqual(rows, list(range(18)))
        self.assertEqual(stats["highWater"], 16)
        self.assertFalse(sink.worker.is_alive())

    def test_archive_loss_is_never_silent(self):
        import threading
        from adapters.native.archive import Archive

        entered, release = threading.Event(), threading.Event()

        class Blocked:
            def write(self, line):
                entered.set()
                release.wait(2)

        sink = Archive(Blocked(), 1)
        sink.offer([0])
        self.assertTrue(entered.wait(1))
        sink.offer([1])
        sink.offer([2])
        release.set()
        with self.assertRaisesRegex(RuntimeError, "1 missing"):
            sink.finish([])
