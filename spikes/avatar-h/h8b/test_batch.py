import unittest

import numpy as np

from batch import PAIRS, WALK, contact, floor_lock


class TestWalk(unittest.TestCase):
    def test_phase(self):
        for a,b in [(8,9),(10,13),(11,12),(14,17),(15,16),(18,19)]:
            self.assertEqual(PAIRS[a-8],PAIRS[b-8][::-1])
        self.assertEqual(WALK,(11,12,15,16))
        self.assertEqual(PAIRS[12],(6,6))

    def test_contact(self):
        a = np.zeros((1040,600,4),np.float32)
        a[952:990,272:320] = 1
        for dx in [-8,8]:
            b = np.roll(a,dx,axis=1)
            value,count,_ = contact(a,b)
            self.assertGreater(count,0)
            self.assertAlmostEqual(value,dx,places=1)

    def test_floor(self):
        x = np.zeros((1920,1080,4),np.float32)
        with self.assertRaises(ValueError):
            floor_lock(x)
        x[1700:1771,440:540] = 1
        frame,dy = floor_lock(x)
        self.assertEqual(dy,10)
        self.assertEqual(frame.shape,(1040,600,4))
