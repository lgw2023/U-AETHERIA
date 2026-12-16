import unittest

import numpy as np

from studio.panel_preview import preview, encode, decode


class Panels(unittest.TestCase):
    def setUp(self):
        self.a = np.zeros((12, 19, 4), np.uint8)
        self.a[3:9, 4:14] = [23, 56, 90, 255]
        self.b = np.zeros_like(self.a)
        self.b[5:9, 12:16] = [123, 56, 9, 255]
        self.frame = dict(a=encode(self.a), b=encode(self.b), owner="a", guard=True,
                          gridA=[[0, 0, 6, 18], [5, 0, 6, 18], [11, 0, 6, 18]],
                          gridB=[[0, 0, 12, 18], [7, 0, 12, 18], [11, 0, 12, 18]],
                          threshold=128, phase=0)

    def test_identity_and_raw_coverage(self):
        zero = preview(self.frame)
        self.assertEqual(zero["changed"], 0)
        np.testing.assert_array_equal(decode(zero["image"]), self.a)
        moved = preview(dict(self.frame, phase=.5))
        self.assertGreater(moved["raw"]["missing"], 0)
        self.assertGreater(moved["protected"], 0)
        self.assertEqual(moved["final"]["solid_loss"], 0)

    def test_select_owner_and_protection(self):
        frame = dict(self.frame, phase=1, owner="b", guard=False)
        raw = preview(frame)
        np.testing.assert_array_equal(decode(raw["image"]), self.b)
        self.assertEqual(raw["raw"], raw["final"])
        self.assertEqual(raw["final"]["blocked"], 8)
        masked = preview(dict(frame, guard=True, mask=encode(self.a)))
        self.assertEqual(masked["final"]["blocked"], 0)
        self.assertEqual(masked["final"]["missing"], 0)
        self.assertGreater(masked["protected"], 0)
        self.assertTrue(decode(masked["overlay"]).any())

    def test_fractional_material_coverage(self):
        mask = np.full_like(self.a, 128)
        r = preview(dict(self.frame, mask=encode(mask), owner="b", guard=False, phase=1))
        self.assertEqual(decode(r["image"])[3, 4].tolist(), [23, 56, 90, 127])

    def test_reject_invalid_inputs(self):
        for patch in [dict(phase=1.1),dict(threshold=0),dict(owner="z"),dict(guard=1),
                      dict(mask=encode(self.a[1:])),dict(a="%%%"),dict(gridB=[]),
                      dict(b=encode(self.b[2:])),dict(gridA=[[0,0,2,18]]*3),
                      dict(a=encode(np.zeros((5,513,4),np.uint8)))]:
            with self.assertRaises(ValueError):
                preview(dict(self.frame, **patch))
