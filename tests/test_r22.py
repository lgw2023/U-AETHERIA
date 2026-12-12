"""Synthetic timing receipts, with no private rig or GUI dependency."""

import unittest
from adapters.native.analysis import activity


def frame(t, i, mode, **kw):
    return dict(
        t=t,
        end=t + 3,
        commands=[],
        mode=mode,
        sequence=i,
        generation=1,
        response=2,
        **kw,
    )


class TimingTests(unittest.TestCase):
    def test_paused_time_not_counted_as_motion(self):
        samples = [
            frame(0, 1, "Turn"),
            frame(30, 2, "Turn", paused=True),
            frame(2030, 3, "Turn"),
            frame(2070, 4, "Idle"),
            frame(2080, 5, "Walking"),
        ]
        r = activity(samples, 0, 2100)
        self.assertEqual(r["activeMs"], 90)
        self.assertEqual(r["occupiedMs"]["Paused"], 2000)
        self.assertEqual(r["intervals"]["draw"]["all"]["max"], 2000)
        self.assertEqual(r["intervals"]["draw"]["excludingHolds"]["max"], 40)

    def test_unplanned_stall_retained(self):
        samples = [
            frame(5, 1, "Walking"),
            frame(65, 2, "Braking"),
            frame(75, None, "Hidden"),
            frame(2075, 3, "Braking"),
            frame(2155, 4, "Idle"),
        ]
        samples[1]["end"] += 9
        r = activity(samples, 5, 2160)
        self.assertEqual(r["intervals"]["request"]["excludingHolds"]["max"], 80)
        self.assertEqual(r["intervals"]["draw"]["all"]["max"], 2001)
        self.assertEqual(r["intervals"]["draw"]["over50"], 2)
        self.assertEqual(r["activeMs"], 150)
        self.assertEqual(r["occupiedMs"]["Hidden"], 2000)
