import unittest
from hashlib import sha256
from importlib.util import find_spec
import numpy as np


@unittest.skipUnless(find_spec("cv2"), "Offline rasterizer requires OpenCV")
class TestDepth(unittest.TestCase):
    def setUp(self):
        from adapters.loco.r17_depth import Sheet

        y, x = np.mgrid[:128, :256].astype("f")
        self.x, self.y = x, y
        self.a = np.empty((*x.shape, 4), "f")
        self.a[:] = [220, 10, 15, 255]
        self.b = np.full_like(self.a, [10, 30, 221, 255])
        points = np.array([[[0, 0, 0], [255, 0, 0]], [[0, 127, 0], [255, 127, 0]]], float)
        self.sheet = Sheet(
            "fold",
            "R",
            "root",
            (0, 0),
            (-5, 5),
            (0.25, 4),
            "field",
            sha256(self.a.tobytes()).hexdigest(),
            0,
            points[..., :2],
            points,
            ("axis",),
        )

    def draw(self, t, mode):
        from adapters.loco.r17_depth import depth_pair

        v = self.sheet.xyz.copy()
        v[..., 2] = v[..., 0] - 127.5 + t
        uvz, inside = self.sheet.project(v, t, self.x, self.y)
        np.testing.assert_allclose(uvz[..., 0], self.x, atol=0.0001)
        self.assertTrue(inside.all())
        z = uvz[..., 2] if mode != "sort" else t
        tex = self.a.copy()
        if mode == "cut" and t > 0:
            tex[..., 1] += 100
        if mode == "registered":
            tex[..., 1] += 50 + 5 * t
        return depth_pair(tex, z, self.b, 0, ids=("a", "b"))[0]

    def test_moving_edge_and_material(self):
        for mode, count in [("sort", 32768), ("depth", 256), ("cut", 16512), ("registered", 256)]:
            x, y = (self.draw(t, mode) for t in (-1, 1))
            self.assertEqual(int((np.abs(x - y).max(2) > 32).sum()), count)
            self.assertTrue((y[..., 3] == 255).all())

    def test_forward_reverse_and_no_drift(self):
        ts = np.linspace(-4, 4, 17)
        ref = [self.draw(t, "depth") for t in ts]
        self.assertEqual(
            [int((x[..., 0] > 100).sum()) for x in ref[::2]], list(range(124 * 128, 133 * 128, 128))
        )
        for i in [*reversed(range(len(ts))), 0, 8, 0, 16]:
            np.testing.assert_array_equal(self.draw(ts[i], "depth"), ref[i])

    def test_tie_and_transmission(self):
        from adapters.loco.r17_depth import depth_pair

        for z in (0, -1e-8, 1e-8):
            a = self.a * 0.5
            x, weights = depth_pair(a, z, self.b, 0, ids=("a", "b"))
            y, _ = depth_pair(self.b, 0, a, z, ids=("b", "a"))
            np.testing.assert_array_equal(x, y)
            np.testing.assert_array_equal(x, a + self.b * 0.5)
            np.testing.assert_array_equal(sum(weights), x[..., 3])
        edge, _ = depth_pair(self.a, 0.25, self.b, 0, ids=("a", "b"), footprint=1)
        np.testing.assert_allclose(edge, 0.75 * self.a + 0.25 * self.b)

    def test_reject_fold_and_range(self):
        bad = self.sheet.xyz[:, ::-1]
        for xyz, t in [(bad, 0), (self.sheet.xyz, 6)]:
            with self.assertRaises(ValueError):
                self.sheet.project(xyz, t, self.x, self.y)
