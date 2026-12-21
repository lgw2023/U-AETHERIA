import unittest

import numpy as np

from folio import atlas


class Tiles(unittest.TestCase):
    def test_sparse_boundaries(self):
        layer = np.zeros((1536, 1152, 4), dtype=np.uint8)
        layer[879, 0] = 255
        layer[880, 15] = [1, 2, 3, 1]
        layer[880, 16] = [9, 8, 7, 255]
        layer[-1, -1] = [4, 5, 6, 254]
        table, data = atlas([layer, layer])
        ids = np.frombuffer(table, "<u2").reshape(2, 41, 72)
        self.assertEqual(ids[0, 0, :3].tolist(), [1, 2, 0])
        self.assertEqual(ids[1, -1, -1], 6)
        tiles = np.frombuffer(data, np.uint8).reshape(6, 16, 16, 4)
        for i, (y, x) in enumerate([(880, 15), (880, 16), (1535, 1151)]):
            np.testing.assert_array_equal(tiles[i, y % 16, x % 16], layer[y, x])
            np.testing.assert_array_equal(tiles[i], tiles[i + 3])


if __name__ == "__main__":
    unittest.main()
