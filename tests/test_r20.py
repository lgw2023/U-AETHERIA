"""No private art or GPU required."""

import json
import unittest

import numpy as np

from adapters.loco import r19, r20_art
from adapters.loco.multiview import areas, strip_triangles
from adapters.webgl2.r19_cases import phase_count
from adapters.webgl2.r20 import Model, encode, lattice, single_phase, strip


class SurfaceTests(unittest.TestCase):
    def test_coordinate_channels(self):
        for rows in (r19.NAPE, r19.FORK, r20_art.CLASP):
            a, b = map(strip, rows)
            for u in np.linspace(0, 1, 51):
                dst = a * (1 - u) + b * u
                xyz = lattice(dst, a, b, (-3, 4))
                n, m = a.shape[:2]
                self.assertTrue(
                    (areas(dst.reshape(-1, 2), strip_triangles(n, m)) > 0).all()
                )
                np.testing.assert_array_equal(xyz[:n, :, 2], -3)
                np.testing.assert_array_equal(xyz[:n, :, 3], 4)
                np.testing.assert_allclose(xyz[n:], np.dstack([a, b]))

    def test_storage(self):
        m = Model.__new__(Model)
        m.spec = {"textures": {}}
        m.blobs = {}
        data = np.arange(24).reshape(3, 4, 2)
        key = m.image("first", data)
        self.assertEqual(key, m.image("second", data.copy()))
        self.assertEqual(len(m.blobs), 1)
        self.assertEqual(
            json.loads(encode(m.spec))["textures"][key]["uses"], ["first", "second"]
        )
        with self.assertRaises(ValueError):
            encode([np.nan])

    def test_remap_paths(self):
        for n in (2, 4, 5):
            self.assertIn(phase_count(n), (0, 32))
        self.assertIn(single_phase(), (0, 32))
