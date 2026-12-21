import unittest

from gate import cpu_load


class Meter(unittest.TestCase):
    def test_switch_counts_interval_under_old_rate(self):
        intervals = cpu_load(
            {
                1: (0, 0, 0),
                61: (1, 0.25, 0.25),
                121: (2, 0.27, 0.26),
                145: (4, 0.29, 0.28),
                265: (6, 0.30, 0.29),
            },
            {121: 12, 145: 60},
            1,
        )
        self.assertAlmostEqual(intervals["12"]["singleCorePercent"], 2)
        self.assertEqual(intervals["12"]["hz"], 12)
        self.assertAlmostEqual(intervals["60"]["singleCorePercent"], 5 / 3)
        self.assertEqual(intervals["60"]["hz"], 60)

    def test_incomplete_and_bad_samples(self):
        for times, cadence in (
            ({1: (1, 0, 0)}, {2: 12}),
            ({1: (1, 0, 0)}, {1: 60}),
            ({1: (1, 0, 0)}, {1: 30}),
            ({1: (1, 0.1, 0.2), 2: (2, 0, 0.3)}, {}),
            ({1: (1, 0.1, 0.2), 2: (1, 0.2, 0.3)}, {}),
        ):
            with self.assertRaises(ValueError):
                cpu_load(times, cadence, 0)


if __name__ == "__main__":
    unittest.main()
