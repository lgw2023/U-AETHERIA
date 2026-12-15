"""No wall clock sleeps, no model traffic. Exercise the actual product fence."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch
from .product import Product


class Recovery(TestCase):
    def test_guard_boundaries(self):
        for ms in (100, 250, 450, 480, 490, 499, 500, 501, 510, 550, 1000, 3000):
            with self.subTest(ms=ms), TemporaryDirectory() as root:
                h = Product(Path(root), None, True)
                h.proc = Mock()
                h.proc.poll.return_value = None
                h.deadline = 500_000_000
                h.invalid.clear()
                h.future = Mock()
                h.future.done.return_value = False
                with patch("time.monotonic_ns", return_value=ms * 1_000_000):
                    self.assertEqual(h.project()[0], ms < 500)
                h.proc = None
                h.__exit__()
                h.__exit__()

    def test_expired_workshop(self):
        with TemporaryDirectory() as root:
            h = Product(Path(root), None, True)
            h.deadline = 999999999999999999
            h.valid_until = 1
            h.invalid.clear()
            self.assertFalse(h.project()[0])
            h.__exit__()

    def test_partial_initialization(self):
        with TemporaryDirectory() as root:
            h = Product(Path(root), Path(os.environ["H"]), True)
            with patch("adapters.native.product.Catalog", side_effect=ValueError):
                with self.assertRaises(ValueError):
                    h.__enter__()
            self.assertEqual(h.proc.poll(), 0)
            self.assertFalse((h.state / "host.sock").exists())
            self.assertFalse(h.writer.is_alive())
            h.__exit__()


class Continuity(TestCase):
    def test_first_pose_after_stalled_producer(self):
        from .handoff import Handoff

        m = Handoff({})
        m.begin("Speech")
        m.aperture = 0.8
        m.request_clip("Smile", 1, 1, 1, True)
        m.advance(0.4)
        p = m.pose()
        p["face"] = list(p["face"])
        p["face"][4] = 0.854848
        m.samples.append(([6, 294], p))
        m.observe([6, 294])
        m.takeover()
        m.advance(0.165)
        self.assertEqual(m.pose()["face"], p["face"])
        self.assertNotIn("mouth", m.pose())
        m.advance(0.034)
        self.assertTrue(0.79 < m.pose()["face"][4] < 0.854848)
        m.advance(0.21)
        self.assertEqual(m.pose()["face"], [0] * 5)

    def test_takeover_and_revoke(self):
        from .handoff import Handoff

        m = Handoff({})
        m.begin("Speech")
        m.aperture = 0.8
        m.request_clip("Smile", 1, 1, 1, True)
        m.advance(0.4)
        p = m.pose()
        m.samples.append(([1, 9], p))
        m.observe([1, 8])
        self.assertIsNone(m.displayed)
        m.observe([1, 9])
        m.takeover()
        self.assertEqual(m.pose()["face"], list(p["face"]))
        self.assertNotIn("mouth", m.pose())
        m.advance(0.12)
        self.assertAlmostEqual(m.pose()["face"][4], 0.5)
        m.samples.append(([1, 10], m.pose()))
        m.observe([1, 10])
        m.takeover()
        self.assertAlmostEqual(m.pose()["face"][4], 0.5)
        m.advance(0.25)
        self.assertEqual(m.pose()["face"], [0] * 5)
        m.cancel(True)
        self.assertFalse(m.samples)
        self.assertIsNone(m.origin)


class IdlePublication(TestCase):
    def test_delayed_consumer_requires_contiguous_proof(self):
        for published, allowed in ((393880000, True), (500000000, False)):
            with self.subTest(published=published), TemporaryDirectory() as root:
                h = Product(Path(root), None, True)
                h.proc = Mock()
                h.proc.poll.return_value = None
                h.identity = {"epoch": 1}
                h.deadline = 500000000
                h.invalid.clear()
                h.future = Mock()
                h.future.result.return_value = (
                    30410000, 0, None, None, False, None, published, None, None
                )
                with patch("time.monotonic_ns", return_value=500840000), patch.object(h.worker, "submit"):
                    self.assertEqual(h.project()[0], allowed)
                    self.assertEqual(h.deadline, 530410000 if allowed else 0)
                h.proc = None
                h.__exit__()
