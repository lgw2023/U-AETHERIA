import unittest
from unittest.mock import patch

import numpy as np

from batch import PAIRS, WALK, contact, floor_lock, scan_pair


class TestWalk(unittest.TestCase):
    def test_phase(self):
        for a,b in [(8,9),(10,13),(11,12),(14,17),(15,16),(18,19)]:
            self.assertEqual(PAIRS[a-8],PAIRS[b-8][::-1])
        self.assertEqual(WALK,(11,12,15,16))
        self.assertEqual(PAIRS[12],(6,6))

    @patch('batch.scan')
    def test_v17_first_frame(self, scan):
        scan.return_value = {'endpointMAE': [3.5, 1.73]}
        self.assertIs(scan_pair('cache', 17), scan.return_value)
        scan.assert_called_once_with('cache', '17', ['W_R1', '00_R3_stand_solo'])
        scan.return_value = {'endpointMAE': [3.501, 1.73]}
        with self.assertRaisesRegex(ValueError, 'V17 first frame MAE'):
            scan_pair('cache', 17)
        self.assertIs(scan_pair('cache', 16), scan.return_value)
        scan.side_effect = ValueError(('17', 'check pairing', [15.133, 1.723]))
        with self.assertRaisesRegex(ValueError, 'check pairing'):
            scan_pair('cache', 17)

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
