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

    def test_original_coat_not_used_for_front_interval(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from adapters.loco import r19, r18_cloth
        from adapters.loco.r16_assets import Bound

        tracks = dict(head=object(), torso=SimpleNamespace(track=object()))
        rig = SimpleNamespace(
            renderer=SimpleNamespace(tracks=tracks), visual_yaw={"torso": None}
        )

        def install(rig):
            tracks["torso"] = Bound(
                tracks["torso"].track, r18_cloth.garment, lambda q: q not in (0, 45, 90)
            )
            tracks["head"] = SimpleNamespace()
            tracks["far-lining"] = SimpleNamespace()

        with (
            patch.object(r19, "Nape"),
            patch.object(r19, "Strands"),
            patch.object(r19.r18_head, "bind", install),
            patch("adapters.loco.r19_panels.Coat"),
        ):
            r19.bind(rig, {})
            early = tracks["torso"].draw.args[0]
            self.assertIs(early.project, r18_cloth.garment)
            self.assertIsNot(early, tracks["torso"].late)

    def test_far_sleeve_exit(self):
        from adapters.loco.r19 import sleeve_pose
        from adapters.loco.r18_cloth import pose_lining

        for q in [45, 90]:
            np.testing.assert_allclose(sleeve_pose(q), pose_lining(q))
        rows = np.stack([sleeve_pose(y) for y in np.linspace(45, 90, 901)])
        for i, q in enumerate(np.linspace(45, 90, 901)):
            np.testing.assert_array_equal(rows[i, -2:], pose_lining(q)[-2:])
        self.assertTrue((np.diff(rows[:, :, 1:], axis=2) > 0).all())
        self.assertTrue((np.diff(rows[:, :, 0], axis=1) > 0).all())
        self.assertLessEqual(np.diff(rows[:, :, 1:], axis=0).max(), 1e-10)
