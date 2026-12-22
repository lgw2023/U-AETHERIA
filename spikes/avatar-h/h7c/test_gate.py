import copy
import unittest

from gate import generations


class ExclusiveTests(unittest.TestCase):
    def setUp(self):
        self.events = {
            "release": {0: (1, 19333120, 0)},
            "commit": {1: (0, 1, 1), 2: (0, 1, 2), 3: (0, 1, 2)},
            "body": {1: (1, 18169856, 0), 2: (2, 19070976, 1)},
            "size": {1: (300, 520, 1), 2: (300, 520, 0)},
            "heap": {1: (4330496, 0, 1), 2: (2801252, 1, 1)},
        }

    def test_boundaries(self):
        self.assertEqual(generations(self.events, False), 1)
        for event, key, row in [
            ("release", 0, (1, 19333120 + 1024, 0)),
            ("body", 2, (2, 19070977, 1)),
            ("body", 2, (2, 18169856, 0)),
            ("commit", 3, (0, 1, 1)),
            ("heap", 2, (2801252, 1, 0)),
            ("heap", 2, (0, 1, 1)),
            ("size", 2, (300, 520, 1)),
        ]:
            bad = copy.deepcopy(self.events)
            bad[event][key] = row
            with self.subTest(event=event, row=row), self.assertRaises(ValueError):
                generations(bad, False)

    def test_missing_or_incomplete(self):
        with self.assertRaises(ValueError):
            generations(self.events, True)
        del self.events["heap"][2]
        with self.assertRaises(ValueError):
            generations(self.events, False)


if __name__ == "__main__":
    unittest.main()
