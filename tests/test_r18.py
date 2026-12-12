import unittest
from importlib.util import find_spec
import numpy as np


@unittest.skipUnless(find_spec("cv2"), "offline OpenCV")
class TestSurfaces(unittest.TestCase):
    def test_continuous_panel(self):
        from adapters.loco.r18_cloth import material

        # Contrasting straight RGB makes selector jumps easy to detect.
        for alpha in (253, 254, 255, 115, 0):
            a = np.array([alpha, 0, 0, alpha], "f")
            b = np.array([0, 0, 255, 255], "f")
            for own in (0, 1):
                p = material(a, b, np.linspace(0, 1, 4097), own)
                np.testing.assert_array_equal(p[[0, -1]], [a, b])
                self.assertLess(np.abs(np.diff(p, axis=0)).max(), 0.07)
                np.testing.assert_allclose(p[:, 0] + p[:, 2], p[:, 3], atol=5e-5)
                if not own or not alpha:
                    np.testing.assert_allclose(p[2048], (a + b) / 2)

    def test_separate_sheets(self):
        from adapters.loco.r17_depth import depth_pair

        a = np.array([125.0, 0, 0, 125])
        b = np.array([0.0, 0, 150, 150])
        result, _ = depth_pair(a, 2, b, 0, ids=("hood", "lining"))
        np.testing.assert_allclose(result, a + b * (1 - 125 / 255))

    def test_orbit_and_locks(self):
        from adapters.loco.r18_head import Strands, fan_pose
        from adapters.loco.r18_cloth import panels, pose_lining, collar
        from adapters.loco.r16_surfaces import Surface

        values = np.linspace(0, 1, 501)
        for k in (0, 1):
            u = Strands.progress(k, values)
            np.testing.assert_allclose(u[[0, -1]], [0, 1])
            self.assertGreater(float(np.diff(u).min()), 0.001)
            for f in values:
                v = fan_pose(k, f)
                self.assertTrue((np.diff(v[:, :, 0], axis=1) > 0).all())
                self.assertTrue((np.diff(v[:, 0, 1]) > 0).all())
        a, b = panels(None, 1)
        for v in values:
            Surface(a.rows * (1 - v) + b.rows * v)
            Surface(pose_lining(45 + 45 * v))
            edge = collar(45 + 45 * v, np.arange(215, 302))
            self.assertTrue(np.all((edge >= 405) & (edge <= 420)))
