import unittest

import numpy as np

from page import COVER, EXPOSED, pack, residual, restore_cover
from plates import CORNERS, bounds, bgra, clean_plate, handoff, matte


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

    def test_corner_clear_before_key(self):
        frame = np.full((1920,1080,3),(64,177,0),np.uint8)
        frame[100:1781,275:801] = [90,80,70]
        frame[22:82,22:172] = 175
        frame[1850:1888,742:1036] = 255
        keyed = matte(clean_plate(frame))
        for roi in CORNERS:
            self.assertFalse(keyed[roi].any())
            self.assertTrue((frame[roi]==[64,177,0]).all())
        self.assertEqual(keyed[1780,780,3],1)
        with self.assertRaises(ValueError):
            clean_plate(frame[::2])

    def test_in_between_motion(self):
        still = np.zeros((256,240,3),np.uint8)
        flick = still.copy()
        flick[92:110,105:134] = 255
        flick[35:52,168:200] = 255
        flick[81:100,208:238] = 255
        mask = residual([still,flick,still])
        self.assertEqual(mask[98,110],255)
        self.assertEqual(mask[46,180],255)
        self.assertFalse(mask[80:,200:].any())
        with self.assertRaises(ValueError):
            residual([still,still])

    def test_exposed_left_cover_only(self):
        base = np.full((256,240,4),.06,np.float32)
        base[:,:,3] = 1
        frames = {i:base.copy() for i in (0,*EXPOSED)}
        frames[0][COVER] = 1
        frames[12][90,132] = 1
        frames[12][90,205] = 1
        restore_cover(frames)
        np.testing.assert_allclose(frames[12][90,132],base[90,132],atol=1e-6)
        self.assertTrue((frames[0][COVER]==1).all())
        self.assertTrue((frames[12][90,205]==1).all())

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
        pixels = np.frombuffer(chunk,np.uint8,offset=512).reshape(-1,16,16,8)
        self.assertFalse(pixels[0,14,0,4:].any())
        self.assertTrue(pixels[0,15,0,4:].all())
        self.assertEqual((table[1],table[16],table.sum()),(1,2,3))


if __name__=='__main__':
    unittest.main()
