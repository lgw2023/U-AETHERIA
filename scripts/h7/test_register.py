import unittest

import numpy as np
from PIL import Image

import register as reg


class RegistrationTests(unittest.TestCase):
    def test_legacy_vs_normalized(self):
        for offsets, expected in [
            ([(-42, -18), (-33, -58), (-35, -66)], 24.25387),
            ([(0, 0), (1, -7), (0, 16)], 11.51086),
            ([(0, 0), (4, 0), (2, 3)], 13/6),
            ([(1, 0), (1, 2), (1, 4)], 2),
            ([(3, 4)] * 3, 0),
        ]:
            points = np.array(offsets, float)
            shift, errors = reg.fit(points)
            np.testing.assert_allclose(errors, np.linalg.norm(points + shift, axis=1))
            self.assertAlmostEqual(errors.max(), expected, places=5)

    def test_scale_and_known_translation(self):
        rng = np.random.default_rng(7)
        data = rng.integers(0, 256, (384, 288), dtype=np.uint8)
        master = Image.fromarray(data).resize(reg.MASTER).convert("RGBA")
        shifted = Image.new("RGBA", reg.MASTER)
        shifted.paste(master, (3, -4))
        native = shifted.resize(reg.NATIVE, Image.Resampling.LANCZOS)
        offsets, _ = reg.measure(reg.gray(master), reg.normalize(native))
        np.testing.assert_equal(offsets, [(3, -4)] * 3)
        np.testing.assert_equal(reg.fit(offsets)[0], [-3, 4])

    def test_wrong_aspect_or_missing_signal(self):
        with self.assertRaises(ValueError):
            reg.normalize(Image.new("RGBA", (1024, 1536)))
        blank = Image.new("RGBA", reg.MASTER)
        with self.assertRaises(ValueError):
            reg.measure(reg.gray(blank), blank)


if __name__ == "__main__":
    unittest.main()
