import unittest

import numpy as np

from page import pack
from plates import bounds, bgra, handoff, matte


class Plates(unittest.TestCase):
    def test_bounds(self):
        self.assertEqual(bounds([0,.001,.03,0,.01,0]),(2,5))
        with self.assertRaises(ValueError):
            bounds([0,0])

    def test_screen(self):
        a = np.full((800,800,3),(64,177,0),np.uint8)
        a[100:700,140:640] = [155,164,210]
        a[20:25,20:25] = 255
        keyed = bgra(matte(a))
        self.assertEqual(keyed[20,20,3],0)
        np.testing.assert_array_equal(keyed[400,400],[155,164,210,255])

    def test_handoff(self):
        a = np.ones((128,128,4),np.float32)
        b = a*.25
        for i,w in enumerate([0,.5,1]):
            np.testing.assert_allclose(handoff(a,b,i),b+w*(a-b))

    def test_tiles(self):
        a = np.ones((256,240,4),np.uint8)
        mask = np.zeros(a.shape[:2],np.uint8)
        mask[15:17,16] = 255
        chunk, = pack([a],mask)
        self.assertEqual(len(chunk),512+4096)
        table = np.frombuffer(chunk,'<u2',240)
        self.assertEqual((table[1],table[16],table.sum()),(1,2,3))


if __name__=='__main__':
    unittest.main()
