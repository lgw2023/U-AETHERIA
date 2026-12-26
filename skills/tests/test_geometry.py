"""Synthetic regressions only. Run in the offline workbench for the pixel tests."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "q-avatar-onboard/scripts"))
try:
    import numpy  # noqa: F401
    from PIL import Image, ImageDraw
except ImportError:
    raise unittest.SkipTest("run geometry suite in the Q workbench")
from geometry import bounds, compare, fit_front, check_atlas


class Geometry(unittest.TestCase):
    def setUp(self):
        self.front = Image.new("RGBA", (450, 1200), "#fccf9b")
        self.points = dict(
            left_eye=(144, 300),
            right_eye=(306, 300),
            mouth=(225, 392),
            chin=(225, 420),
            shoulder=(124, 490),
            waist=(220, 736),
            knee=(200, 939),
        )
        self.box = (0, 0, 450, 1200)
        self.ref, self.lock = fit_front(self.front, self.box, self.points)

    def test_single_scale(self):
        self.assertLess(abs(bounds(self.ref)["ratio"] / bounds(self.front)["ratio"] - 1), 0.01)
        self.assertAlmostEqual(self.lock["head_units"], 1200 / 420, delta=0.01)
        for name, (x, y) in self.points.items():
            u, v = self.lock["points"][name]
            dx, dy = self.lock["offset"]
            self.assertAlmostEqual((u - dx) / x, (v - dy) / y, delta=0.0001)

    def test_regression_all_eight_matching_but_squashed(self):
        bad = self.ref.resize((1086, 1200))
        frame = Image.new("RGBA", self.ref.size)
        frame.paste(bad, (0, 124))
        for i in range(8):
            with self.assertRaises(ValueError):
                compare(self.ref, frame, str(i), i == 1)

    def test_expression_boundary(self):
        im = self.ref.copy()
        im.putpixel((472, 508), (0, 0, 0, 255))
        compare(self.ref, im, "smile")
        with self.assertRaises(ValueError):
            compare(self.ref, im, "neutral", True)
        im.putpixel((472, 888), (0, 0, 0, 255))
        with self.assertRaises(ValueError):
            compare(self.ref, im, "same silhouette, changed waist")

    def test_out_of_tile(self):
        with self.assertRaises(ValueError):
            fit_front(self.front, self.box, dict(self.points, left_eye=(224, 381)))

    def test_eye_shift_in_atlas(self):
        atlas = Image.new("RGBA", (1152, 1152))
        atlas.paste(self.ref.crop((348, 384, 732, 576)))
        atlas.paste(self.ref.crop((498, 564, 594, 628)), (768, 960))
        check_atlas(self.ref, atlas)
        ImageDraw.Draw(atlas).ellipse((80, 96, 115, 130), fill="black")
        with self.assertRaises(ValueError):
            check_atlas(self.ref, atlas)
