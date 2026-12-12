"""Regressions for shared seam coverage and profile texture selection."""

import importlib.util
import unittest

import numpy as np

CV2_AVAILABLE = importlib.util.find_spec("cv2") is not None
LOCO_AVAILABLE = importlib.util.find_spec("loco2") is not None


@unittest.skipUnless(CV2_AVAILABLE, "Studio turn raster requires OpenCV")
class SharedSeamTest(unittest.TestCase):
    def test_joint_opaque_panels_at_subpixel_seam(self):
        from adapters.loco.multiview import Patch, PatchTrack, Renderer, View, strip_triangles

        pixels = np.empty((10, 10, 4), dtype=np.uint8)
        pixels[:, :5] = (240, 80, 10, 255)
        pixels[:, 5:] = (10, 100, 240, 255)
        vertices = np.array(((0, 0), (9, 0), (0, 9), (9, 9)), dtype=float)
        views = (
            Patch(View(0, (0, 0), 10), vertices, pixels, (0, 0), 1, False),
            Patch(View(45, (0, 0), 10), vertices, pixels, (0, 0), 1, False),
        )
        track = PatchTrack("panels", views, strip_triangles(2, 2))
        renderer = Renderer({"panels": track}, (10, 10))
        for yaw in (0, 22.5, 45):
            with self.subTest(yaw=yaw):
                target = track.points(yaw, (0.5, 0), 10)
                image, _ = renderer.draw([("panels", yaw, target, 0)])
                np.testing.assert_array_equal(image[4, 5], [125, 90, 125, 255])

    def test_transparent_texels_cannot_bleed_at_a_seam(self):
        from adapters.loco.multiview import Patch, PatchTrack, Renderer, View, strip_triangles

        pixels = np.empty((8, 8, 4), dtype=np.uint8)
        pixels[:, :4] = (200, 100, 50, 255)
        pixels[:, 4:] = (0, 255, 0, 0)
        vertices = np.array(((0, 0), (7, 0), (0, 7), (7, 7)), dtype=float)
        views = [Patch(View(yaw, (0, 0), 8), vertices, pixels, (0, 0), 1, False)
                 for yaw in (0, 45)]
        track = PatchTrack("panel", views, strip_triangles(2, 2))
        result, _ = Renderer({"panel": track}, (8, 8)).draw(
            [("panel", 22.5, track.points(22.5, (0.5, 0), 8), 0)]
        )
        np.testing.assert_array_equal(result[4, 4], [200, 100, 50, 128])


@unittest.skipUnless(CV2_AVAILABLE and LOCO_AVAILABLE, "requires the Studio turn environment")
class ProfileOcclusionTest(unittest.TestCase):
    def test_uncovered_target_cannot_occlude_the_eye(self):
        from adapters.loco.r15_assets import ProfileFace

        face = ProfileFace.__new__(ProfileFace)
        face.far_eye = np.ones((4, 4), np.float32)
        face.eye_origin = (740, 0)
        xy = [np.array([[2.0, 2.0], [2.0, 2.0]])] * 2
        opaque = np.array([[200, 100, 50, 255], [200, 100, 50, 255]])
        profile = opaque.copy()
        profile[0] = 0
        depth = np.array([[3.], [3.]])
        front, side = face.material_amounts(1, .5, xy, [(opaque, depth), (profile, depth)])
        np.testing.assert_array_equal(side, [[.5], [1.]])
        np.testing.assert_array_equal(front + side, np.ones((2, 1)))


@unittest.skipUnless(CV2_AVAILABLE and LOCO_AVAILABLE, "requires the Studio turn environment")
class ForelockTopologyTest(unittest.TestCase):
    def test_body_reaching_the_top_is_not_a_detached_forelock(self):
        from adapters.loco.r15_acceptance import isolated_top_components

        alpha = np.zeros((160, 30), np.uint8)
        alpha[35:150, 10:20] = 255
        self.assertEqual(isolated_top_components(alpha), [])
        alpha[20:23, 12:16] = 255
        self.assertEqual(isolated_top_components(alpha), [[12, 20, 4, 3, 12]])
