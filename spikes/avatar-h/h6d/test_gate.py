"""H6 remains the sole classifier for a missing virtual display clock."""

import unittest
from gate import presentation_window


class ClockTest(unittest.TestCase):
    def test_zero_clock(self):
        data = dict(dynamicPresentMs=None, continuousPresentMs=None, nonzero=0,
                    virtualClockUnavailable=False)
        self.assertFalse(presentation_window(data))
        data.update(virtualClockUnavailable=True)
        self.assertTrue(presentation_window(data))
        data.update(nonzero=1)
        self.assertFalse(presentation_window(data))

    def test_measured_limits(self):
        data = dict(dynamicPresentMs=dict(over100=0),
                    continuousPresentMs=dict(over100=0, p99=18.0),
                    nonzero=108000, virtualClockUnavailable=False)
        self.assertTrue(presentation_window(data))
        data["continuousPresentMs"]["p99"] = 18.01
        self.assertFalse(presentation_window(data))
        data["continuousPresentMs"]["p99"] = 16.67
        data["dynamicPresentMs"]["over100"] += 1
        self.assertFalse(presentation_window(data))


if __name__ == "__main__":
    unittest.main()
