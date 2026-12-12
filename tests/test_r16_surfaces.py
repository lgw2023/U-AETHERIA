"""The public synthetic suite needs neither the private art nor Gemini."""

from importlib.util import find_spec
import unittest

import numpy as np


@unittest.skipUnless(find_spec("cv2"), "Offline projection requires OpenCV")
class R16SurfaceTest(unittest.TestCase):
    def test_reject_inverted_rows_and_lateral_folds(self):
        from adapters.loco.r16_surfaces import Surface

        for rows in ([[0, 1, 2], [0, 1, 2]], [[0, 1, 2], [1, 2, 1]]):
            with self.assertRaises(ValueError):
                Surface(rows)

    def test_two_painted_halves_share_one_opaque_sample(self):
        from adapters.loco.r16_surfaces import Surface, sample

        source = Surface([[0, 0, 4, 9], [9, 0, 4, 9]])
        target = Surface([[0, 0, 4.5, 9], [9, 0, 4.5, 9]])
        y, x = np.mgrid[0:10, 0:10]
        tex = np.empty((10, 10, 4), np.float32)
        tex[:, :4] = [0, 40, 180, 255]
        tex[:, 4:] = [180, 40, 0, 255]
        pixels = sample(tex, *source.inverse(target, x, y))
        self.assertTrue(np.all(pixels[..., 3] == 255))
        self.assertGreater(pixels[4, 4, 0], 0)
        self.assertGreater(pixels[4, 4, 2], 0)

    def test_head_geometry_and_far_aperture(self):
        from adapters.loco.r16_surfaces import head_charts, face_maps

        keys = head_charts()
        y, x = np.mgrid[200:420:4, 162:400:3]
        for k in range(2):
            widths = []
            for u in np.linspace(0, 1, 21):
                target, uv = face_maps(keys, k, u, x, y)
                widths.append(target.rows[5, 12] - target.rows[5, 9])
                for sx, sy in uv:
                    self.assertTrue(np.isfinite(sx).all() and np.isfinite(sy).all())
                if u == 0 or u == 1:
                    np.testing.assert_allclose(uv[int(u)][0], x)
                    np.testing.assert_allclose(uv[int(u)][1], y)
            if k == 1:
                self.assertTrue(np.all(np.diff(widths[:11]) < 0))

    def test_crown_seats_land_on_registered_sources(self):
        from adapters.loco.r16_surfaces import crown_seat, ORIGIN, HEIGHT

        for u, xy in ((0, (-41, -1128)), (1, (4.5, -1108))):
            np.testing.assert_allclose(crown_seat(u), ORIGIN + np.asarray(xy) * HEIGHT / 1241)

    def test_reject_unregistered_donor_before_decoding(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from adapters.loco.r16_surfaces import original

        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "QIGUANG-C03-R16-HEAD-R67-G03-R01.png").write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "Unregistered"):
                original(root, "HEAD-R67-G03")
