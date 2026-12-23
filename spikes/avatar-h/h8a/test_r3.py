"""Synthetic regressions for the staggered stance. No private art needed."""
import unittest
import numpy as np

from pixels import contacts, CONTACTS, check_core
from r3 import classify


class Stance(unittest.TestCase):
    def test_split_and_cuffs(self):
        data = np.full((2080,800,4), (40,40,64,255), dtype=np.uint8)
        ids = classify(data)
        self.assertTrue((ids[:394] == 255).all())
        self.assertEqual(ids[1960,409], 4)  # front toe straddles centre
        self.assertEqual(ids[1620,503], 5)
        self.assertEqual(ids[1924,503], 5)
        self.assertEqual(ids[1620,362], 2)
        self.assertEqual(ids[1100,186], 0)
        self.assertEqual(ids[1200,568], 1)
        self.assertEqual(ids[846,184], 12)
        self.assertEqual(ids[895,593], 13)

    def test_contacts(self):
        for name, (l,t,r,b) in CONTACTS.items():
            data = np.full((2,1040,600,4), 255, dtype=np.uint8)
            self.assertEqual(contacts(data), [0,0])
            data[1,t,l,0] -= 1
            with self.assertRaisesRegex(ValueError, name):
                contacts(data)
            data[:,t:b,l:r] = 0
            with self.assertRaisesRegex(ValueError, name):
                contacts(data)

    def test_one_frame_hole(self):
        data = np.full((3,1040,600,4), 255, dtype=np.uint8)
        check_core(data)
        data[1,201,313,3] = 0
        with self.assertRaisesRegex(ValueError, 'neck'):
            check_core(data)


if __name__ == '__main__':
    unittest.main()
