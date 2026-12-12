"""No private files are needed for the projection and codec checks."""

import unittest
import numpy as np

from adapters.webgl2.r21 import Model, rgba8


class ProjectionTests(unittest.TestCase):
    def test_all_byte_products(self):
        a, c = np.mgrid[:256, :256]
        values = (c * (a / 255)).astype("f")
        src = np.dstack([values] * 3 + [a.astype("f")])
        p = rgba8(src)
        self.assertEqual(p.dtype, np.uint8)
        np.testing.assert_array_equal(p[..., 3], a)
        np.testing.assert_array_equal(p[..., 0], np.where(a, c, 0))
        model = Model.__new__(Model)
        model.spec = {"textures": {}}
        model.blobs = {}
        self.assertEqual(model.image("a", src), model.image("b", src.copy()))
        self.assertEqual(len(model.blobs), 1)

    def test_refuse_loss(self):
        for pixel in (
            [0, 0, 1, 0],
            [0, 0, 0, 127.5],
            [100.5, 0, 0, 255],
            [0, -1, 0, 255],
        ):
            with self.assertRaises(ValueError):
                rgba8(np.array([[pixel]], "f"))

    def test_subpixel_knots(self):
        grid = np.array([[[21.0, 50.0 - 1e-7], [31.0, 50.0 + 1e-7]]])
        out = Model.lattice(grid, grid, grid)
        np.testing.assert_array_equal(out[0, :, :2], grid[0])
        self.assertLess(out[0, 0, 1], out[0, 1, 1])
