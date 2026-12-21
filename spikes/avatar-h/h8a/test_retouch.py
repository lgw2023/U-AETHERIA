"""Synthetic sparse atlas checks. No private input required."""
import tempfile
import unittest
from pathlib import Path

import cv2 as cv
import numpy as np

from compile import blocks, retouch


class Retouch(unittest.TestCase):
    def test_patch_matches_reference_at_odd_sizes(self):
        for x, y, w, h in [(237, 948, 158, 785), (407, 945, 159, 788),
                           (260, 1680, 120, 299), (421, 1680, 121, 299)]:
            rect = (x, y, w, h)
            old = np.zeros((h, w, 4), np.float32)
            old[::7, ::9] = 1
            new = old.copy()
            offset = 284 if x < 400 else 444
            new[max(0, 1569-y):1735-y, offset-x:offset-x+74] = [.09, .16, .25, .8]

            def reference(a):
                # Original R03 encoder pads the entire mip before slicing.
                while True:
                    rows, cols = a.shape[:2]
                    p = a.copy()
                    p[:, :, :3] = np.sqrt(p[:, :, :3])
                    p = np.pad(np.rint(p*255).astype("uint8"),
                               ((0, -rows % 16), (0, -cols % 16), (0, 0)))
                    for i in range(0, rows, 16):
                        for j in range(0, cols, 16):
                            b = p[i:i+16, j:j+16]
                            yield b.tobytes() if b[:, :, 3].any() else None
                    if rows == cols == 1:
                        return
                    a = cv.resize(a, (max(1, cols//2), max(1, rows//2)),
                                  interpolation=cv.INTER_AREA)

            patch = blocks(rect, (x, y, new))
            result = [b if dirty else prior
                      for (dirty, b), prior in zip(patch, reference(old), strict=True)]
            self.assertEqual(result, list(reference(new)))
            self.assertEqual(len(result), len(list(blocks(rect, None))))

    def test_registration_and_base(self):
        with self.assertRaisesRegex(ValueError, "registration"):
            list(blocks((240, 945, 16, 16), (241, 945, np.zeros((16, 16, 4)))))
        with tempfile.TemporaryDirectory() as d:
            wrong = Path(d) / "wrong"
            wrong.write_bytes(b"{}")
            with self.assertRaisesRegex(ValueError, "R03 atlas"):
                retouch(None, wrong)


if __name__ == "__main__":
    unittest.main()
