"""Exercise the extended lease independently of private art or a GL context."""

import unittest
import numpy as np
from adapters.loco.r27_context import Context, PRESETS
from adapters.loco.r27_art import fingers
from adapters.loco.r26_art import wrist


class LeaseTests(unittest.TestCase):
    def setUp(self):
        self.m = Context({})

    def request(self, name):
        return self.m.request_clip(name, 7, self.m.latest + 1, 7, True)

    def test_hold_and_exit(self):
        m = self.m
        self.assertEqual(self.request("ThinkExit"), "busy")
        self.assertEqual(self.request("ThinkEnter"), "accepted")
        self.assertEqual(self.request("ListenExit"), "busy")
        m.advance(1.58)
        self.assertEqual(m.label(), "ThinkHold")
        m.advance(2.80)
        self.assertEqual(m.label(), "ThinkExit")
        self.assertTrue(m.advance(1.2))
        self.assertEqual(m.label(), "Idle")
        self.request("ThinkEnter")
        m.advance(0.2)
        self.assertEqual(self.request("ThinkExit"), "exiting")
        self.assertEqual(self.request("ThinkExit"), "duplicate")
        self.assertFalse(m.advance(1.38))
        self.assertEqual(m.label(), "ThinkExit")
        self.assertTrue(m.advance(1.2))

    def test_expression_handoff(self):
        m = self.m
        self.request("Smile")
        m.advance(0.18)
        v = m.face()
        self.request("Focused")
        self.assertEqual(m.face(), v)
        self.assertEqual(self.request("Focused"), "duplicate")
        m.advance(0.36)
        self.assertEqual(tuple(m.face()), PRESETS["Focused"])
        self.request("Neutral")
        m.advance(0.36)
        self.assertFalse(any(m.face()))
        self.assertEqual(m.request_clip("Smile", 6, 800, 7, True), "stale")
        self.assertEqual(m.request_clip("Smile", 7, m.latest, 7, True), "stale")
        self.assertEqual(m.request_clip("Smile", 7, 701, 7, False), "busy")

    def test_sequence_and_cancel(self):
        m = self.m
        self.request("Sequence")
        self.assertEqual(self.request("ThinkEnter"), "duplicate")
        labels = []
        for _ in range(2000):
            m.advance(0.01)
            if not labels or labels[-1] != m.label():
                labels.append(m.label())
        self.assertEqual(
            labels,
            [
                "Idle",
                "WaveL",
                "Idle",
                "ListenEnter",
                "ListenHold",
                "ListenExit",
                "Idle",
                "ThinkEnter",
                "ThinkHold",
                "ThinkExit",
                "Idle",
                "Acknowledge",
                "Idle",
            ],
        )
        self.request("Sequence")
        m.advance(1)
        self.request("Neutral")
        m.cancel(True)
        self.assertFalse(m.advance(50))
        self.assertIsNone(m.cue)
        self.assertIsNone(m.override)
        self.assertEqual(m.label(), "Idle")

    def test_wrist_seat(self):
        x = np.arange(288, 370)
        for y in (339, 355, 370, 376, 426, 545):
            for u in (0.55, 0.65, 0.74, 0.95):
                np.testing.assert_array_equal(
                    fingers(x, np.full_like(x, y), u), wrist(x, np.full_like(x, y), u)
                )
