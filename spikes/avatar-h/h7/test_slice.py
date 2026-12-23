"""Synthetic contact and clean-plate tests. No private input is required."""

import unittest

import numpy as np
from PIL import Image

import slice as art


class Cutter(unittest.TestCase):
    def test_no_baked_cloth(self):
        t = np.zeros((1536, 1152, 4), np.uint8)
        t[1120:1240, 310:814] = [20, 30, 40, 255]
        t[1130:1145, 320:410] = [254, 190, 150, 255]
        plates = art.split(Image.fromarray(t), "A")
        self.assertEqual(plates["handL"][1138, 360, 3], 255)
        self.assertEqual(plates["handL"][1166, 391, 3], 0)
        self.assertEqual(plates["book"][1166, 391, 3], 255)
        for x, y in [(363, 1157), (795, 1196)]:
            self.assertEqual(sum(int(p[y, x, 3]) for p in plates.values()), 0)

    def test_exterior_replaces_sleeve(self):
        master = Image.new("RGBA", (1152, 1536), (255, 0, 0, 255))
        t = np.zeros((768, 1152, 4), np.uint8)
        t[:, 380:772] = [0, 0, 255, 255]
        body = art.body(master, Image.fromarray(t))
        self.assertTrue((body[:, 0, 3] == 0).all())
        self.assertTrue((body[:, -1, 3] == 0).all())
        self.assertTrue((body[:, 400:760, 0] == 255).all())


if __name__ == "__main__":
    unittest.main()
