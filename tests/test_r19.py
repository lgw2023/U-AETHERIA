import unittest
from importlib.util import find_spec
import numpy as np


@unittest.skipUnless(find_spec("cv2"), "offline OpenCV")
class RegisteredTurn(unittest.TestCase):
    def test_injective_sections(self):
        from adapters.loco.r19 import NAPE, FORK, Strands
        from adapters.loco.r19_panels import PINS
        from adapters.loco.r16_surfaces import Surface

        t = np.linspace(0, 1, 501)
        for k in (0, 1):
            u = Strands.progress(k, t)
            np.testing.assert_allclose(u[[0, -1]], [0, 1])
            self.assertTrue((np.diff(u) > 0).all())
        for charts in (NAPE, FORK, PINS):
            for u in t:
                Surface(charts[0] * (1 - u) + charts[1] * u)

    def test_shared_boundary_and_native_alpha(self):
        from adapters.loco.r19 import Nape, NAPE, s

        # Source pigment crosses the boundary, with a real transparent edge.
        n = Nape.__new__(Nape)
        n.charts = list(map(s.Surface, NAPE))
        yy, xx = np.mgrid[390:453, 130:240].astype("f")
        tex = np.zeros((470, 260, 4), "f")
        tex[:, 166:] = [10, 20, 60, 111]
        n.paint = [(tex, 1, 0, 0)] * 2
        n.flow = [np.zeros((90, 150, 2), "f")] * 2
        for q in (0, 20, 32, 45):
            a, b = (n.sample(xx, yy, q, hair) for hair in (True, False))
            self.assertFalse(np.any(a[..., 3] * b[..., 3]))
            self.assertGreater(a[..., 3].sum(), 0)
            self.assertGreater(b[..., 3].sum(), 0)
            np.testing.assert_allclose((a + b)[:, 85:, 3], 111, atol=1e-4)
