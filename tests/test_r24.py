"""Independent clocks, stream identity and incomplete evidence."""

import unittest
from adapters.native.evidence24 import match, spans


class DiagnosticTests(unittest.TestCase):
    def test_capture_gaps_are_not_filled(self):
        def sample(i, t, status=0):
            return dict(seq=i, ticks=t, status=status)

        r = match(
            {1, 2, 3, 4},
            [
                sample(1, 20),
                sample(1, 25),
                sample(2, 27, 1),
                sample(3, 30),
                sample(4, 0),
                sample(19, 50),
            ],
            0.5,
        )
        self.assertEqual(r["missing"], [2, 4])
        self.assertEqual((r["unmatched"], r["noTimestamp"], r["repeats"]), (1, 1, 1))
        self.assertEqual(r["windowServerMs"]["max"], 2.5)

    def test_clocks_and_crossing(self):
        f = dict(
            server=[202, 203, 205, 206, 206],
            send=0,
            received=12,
            parsed=13,
            nativePose=[101, 101, 110, 111],
            wire=[101, 102, 108, 108, 109, 0, 0, 0, 55000],
        )
        cal = dict(lo=199, hi=201, native=dict(lo=99, hi=101))
        d = [190, 202, 205, 206, 207, 207, 210, 1, 0, 0, 0, 55000]
        v = spans(f, d, cal)
        self.assertEqual(v["firstByteEst"], 0)
        self.assertEqual(v["headerDeliveryEst"], 1)
        self.assertEqual(v["bodyDeliveryEst"], -1)
        self.assertEqual(v["crossError"], 2)
        self.assertEqual(v["resumeEst"], 1)
        with self.assertRaises(AssertionError):
            spans(f, d[:-1] + [42], cal)
