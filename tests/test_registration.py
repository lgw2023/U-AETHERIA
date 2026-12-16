import unittest
from collections import deque

import numpy as np

from studio.registration import audit, protect, register, register_views


class RegistrationTest(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((7, 9, 4), dtype=np.uint8)
        self.image[2, 3] = (220, 90, 30, 255)
        self.source = [[0, 0, 3, 8], [2, 0, 3, 8], [6, 0, 3, 8]]
        self.target = [[0, 0, 3, 8], [4, 0, 5, 8], [6, 0, 3, 8]]

    def test_neutral_and_pin(self):
        for height, width in [(7, 9), (9, 7)]:
            image = np.zeros((height, width, 4), dtype=np.uint8)
            pins = [[0, 0, width-1], [height-1, 0, width-1]]
            copy = register(image, pins, pins)
            np.testing.assert_array_equal(copy, image)
            self.assertFalse(np.shares_memory(copy, image))
        self.image[self.image[..., 3] == 0] = (0, 255, 0, 0)
        out = register(self.image, self.source, self.target)
        np.testing.assert_array_equal(out[4, 5], self.image[2, 3])
        self.assertTrue((out[out[..., 3] > 0, :3] == [220, 90, 30]).all())
        self.assertTrue(((out[..., 3] > 0) & (out[..., 3] < 255)).any())

    def test_reject_fold_missing_and_invalid(self):
        for bad in ([], [[0, 0, 8], [6, 0, 8]], [[0, 0, 3, 8], [6, 0, 8, 8]],
                    [[0, 0, 3, 8], [6, 0, np.nan, 8]], self.source[::-1], self.source[1:]):
            with self.assertRaises(ValueError):
                register(self.image, self.source, bad)
        with self.assertRaises(ValueError):
            audit(self.image, self.image[1:])
        for level in (0, 256, True, 1.2):
            with self.assertRaises(ValueError):
                audit(self.image, self.image, threshold=level)
        with self.assertRaises(ValueError):
            protect(self.image, self.image, self.image[..., 3])
        with self.assertRaises(ValueError):
            register(self.image.astype(float), self.source, self.target)

    def test_same_pose_protection(self):
        new = self.image.copy()
        new[2, 3] = [20, 30, 130, 128]
        new[1, 2] = 255
        mask = self.image[..., 3] > 0
        result = protect(self.image, new, mask)
        self.assertEqual(result[2, 3].tolist(), [120, 60, 80, 255])
        self.assertFalse(result[1, 2].any())
        self.assertEqual(new[2, 3, 3], 128)
        self.assertEqual(audit(self.image, new).solid_loss.sum(), 1)
        self.assertFalse(audit(self.image, result).solid_loss.any())
        np.testing.assert_array_equal(protect(self.image, new * 0, mask), self.image)

    def test_exterior_loss_and_aperture(self):
        before = self.image.copy()
        before[1:6, 1:6, 3] = 255
        before[2, 2, 3] = before[1, 1, 3] = 0
        after = before.copy()
        after[1, 1, 3] = 255
        after[5, 5, 3] = 127
        report = audit(before, after, required=before[..., 3] > 0, openings=before[..., 3] == 0)
        self.assertEqual(report.newly_enclosed.sum(), 1)
        self.assertTrue(report.newly_enclosed[2, 2])
        self.assertTrue(report.missing[5, 5] and report.blocked[1, 1])
        self.assertEqual(report.lost.sum(), 1)
        self.assertEqual(report.gained.sum(), 1)
        mask = before[..., 3] > 0
        with self.assertRaises(ValueError):
            audit(before, after, required=mask, openings=mask)

    def test_random_against_pixel_flood(self):
        rng = np.random.default_rng(23)
        for shape in ((1, 1), (5, 32), (31, 8), (32, 32)):
            for p in (0, .2, .5, .8, 1):
                mask = rng.random(shape) > p
                frame = np.zeros((*shape, 4), dtype=np.uint8)
                frame[mask, 3] = 255
                clear = np.pad(~mask, 1, constant_values=True)
                q = deque([(0, 0)])
                while q:
                    y, x = q.popleft()
                    if 0 <= y < clear.shape[0] and 0 <= x < clear.shape[1] and clear[y, x]:
                        clear[y, x] = False
                        q.extend((i, j) for i in range(y-1, y+2) for j in range(x-1, x+2))
                check = audit(frame*0, frame)
                np.testing.assert_array_equal(check.newly_enclosed, clear[1:-1, 1:-1])

    def test_two_distinct_views_keep_separate_colours(self):
        other = np.zeros_like(self.image)
        other[4, 5] = [37, 84, 111, 255]
        args = self.image, other, self.source, self.target
        a, b = register_views(*args, phase=.5)
        np.testing.assert_array_equal(a[3, 4], self.image[2, 3])
        np.testing.assert_array_equal(b[3, 4], other[4, 5])
        np.testing.assert_array_equal(self.image, register_views(*args, phase=0)[0])
        np.testing.assert_array_equal(other, register_views(*args, phase=1)[1])
        for bad in (True, np.nan, -.01, 1.1, None):
            with self.assertRaises(ValueError):
                register_views(*args, phase=bad)
