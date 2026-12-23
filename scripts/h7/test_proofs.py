import unittest

import numpy as np

from check_proofs import differences


class ProofTests(unittest.TestCase):
    def test_visible_and_occluded_changes_are_distinct(self):
        reference = np.zeros((1536, 1152, 4), dtype=np.uint8)
        proof = reference.copy()
        alpha = reference[:, :, 3].copy()
        proof[1400, 100] = 1  # suppressed sleeve
        proof[1000, 500] = 1  # permitted foreground
        alpha[1000, 500] = 255
        self.assertEqual(differences(proof, reference, alpha)[1:], [0, 0, 0, 0])
        proof[500, 500, 3] = 1
        for y in (909, 1418):
            proof[y, 590, 0] = 1
            alpha[y, 590] = 255  # mask cannot exempt the fixed points
        self.assertEqual(differences(proof, reference, alpha)[1:], [1, 1, 1, 1])
