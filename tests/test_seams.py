import unittest

import numpy as np

from studio.seams import seam_backing


class SeamTest(unittest.TestCase):
    def setUp(self):
        self.top = np.zeros((14, 6, 4), np.uint8)
        self.top[1:5] = [11, 22, 33, 255]
        self.bottom = np.zeros_like(self.top)
        self.bottom[7:12] = [60, 80, 90, 255]
        self.mask = np.ones((14, 6), bool)

    def solve(self, **args):
        return seam_backing(self.top, self.bottom, self.mask, **args)

    def test_uses_lower_texture_without_repainting_surfaces(self):
        pad = self.solve(max_gap=2)
        np.testing.assert_array_equal(pad[5:7], self.bottom[7:9])
        self.assertEqual(np.count_nonzero(pad[..., 3]), 12)
        self.assertFalse(self.bottom[5:7].any())

    def test_absent_layer_or_long_gap(self):
        self.assertFalse(self.solve(max_gap=1).any())
        self.top[:] = 0
        self.assertFalse(self.solve(max_gap=4).any())

    def test_protected_space_rejects_entire_span(self):
        self.mask[5, 1] = False
        self.assertFalse(self.solve(max_gap=3)[:, 1].any())

    def test_detached_speck_and_isolated_column(self):
        self.bottom[7:, 0] = 0
        self.bottom[6, 0] = [255] * 4
        self.bottom[:, 2] = 0
        self.assertFalse(self.solve(max_gap=3)[:, :3].any())

    def test_overlap_never_gets_padding(self):
        self.bottom[4:7] = self.bottom[7:10]
        self.assertFalse(self.solve(max_gap=6).any())

    def test_donor_is_straight_alpha(self):
        self.bottom[7] = [47, 62, 98, 215]
        np.testing.assert_array_equal(self.solve(max_gap=2)[5, 2], [47, 62, 98, 215])

    def test_wrong_inputs_rejected(self):
        for args in (dict(max_gap=0), dict(max_gap=True), dict(max_gap=2, min_run=0),
                     dict(max_gap=1, threshold=256)):
            with self.assertRaises(ValueError):
                self.solve(**args)
        for arg in (self.top[..., 0], self.top[:-1], self.top.astype(float)):
            with self.assertRaises(ValueError):
                seam_backing(arg, self.bottom, self.mask, max_gap=1)

    def test_different_heights_do_not_form_a_pair(self):
        self.top[:, 1:] = 0
        self.bottom[:, 1:] = 0
        self.top[3:7, 1] = [40, 80, 20, 255]
        self.bottom[9:, 1] = [70, 80, 50, 255]
        self.assertFalse(self.solve(max_gap=2).any())

    def test_small_crops_and_transparent_donors(self):
        self.bottom[..., 3] = 50
        self.assertFalse(self.solve(max_gap=3).any())
        for size in (0, 1, 3, 5):
            result = seam_backing(self.top[:size], self.bottom[:size], self.mask[:size], max_gap=1)
            self.assertFalse(result.any())
