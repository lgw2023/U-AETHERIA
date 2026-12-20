import unittest

from profile_frames import percentiles, summarize


class ProfileTests(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(percentiles(range(1, 101)), dict(
            n=100, p50=50000, p95=95000, p99=99000, max=100000))

    def test_out_of_order_callback_is_not_display_evidence(self):
        stats = summarize([
            "PRESENT 2 1.140 0",
            "PUBLISH 1 1 1 1.02 .002 1.024 1.025 1.026 1.027 1.028 1.03 .014 .004 2 1 1 90 1 5 4",
            "PUBLISH 2 1.1 1.1 1.12 .003 1.123 1.125 1.126 1.127 1.128 1.13 0 0 0 0 0 80 2 6 5",
            "DONE 1 2 2 0 0 120",
        ])
        ms = stats["ms"]
        self.assertEqual(ms["waveFinGap"]["max"], 100)
        self.assertEqual(ms["presentCallback"]["max"], 12)
        self.assertNotIn("displayGap", ms)
        self.assertEqual(ms["composeCPU"]["p50"], 2)
        self.assertEqual(ms["decodeOnMiss"]["n"], 1)
        self.assertEqual(stats["evictions"], 1)
        self.assertEqual(stats["maxResidentAtPublish"], 90)
        self.assertEqual(stats["poolPeakBytes"], 120)
        with self.assertRaises(ValueError):
            summarize([])
