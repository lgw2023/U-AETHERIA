import unittest

from gate import generations, STEADY, PEAK


class Transitions(unittest.TestCase):
    def setUp(self):
        self.commits = {n: n for n in range(1,62)}
        self.bodies = {n: (n, STEADY, n-1) for n in self.commits}
        self.sizes = {n: (600,1040,n%2) for n in self.commits}
        self.peak = PEAK

    def run_gate(self):
        return generations(self.commits, self.bodies, self.sizes, self.peak, True)

    def test_exact(self):
        self.assertEqual(self.run_gate(),60)

    def test_late(self):
        self.commits[2.5] = 1
        self.assertRaises(ValueError,self.run_gate)

    def test_one_tile(self):
        self.bodies[5] = (5, STEADY+1024, 4)
        self.assertRaises(ValueError,self.run_gate)

    def test_one_byte(self):
        self.peak += 1
        self.assertRaises(ValueError,self.run_gate)

    def test_unreleased(self):
        self.bodies[7] = (7, STEADY, 5)
        self.assertRaises(ValueError,self.run_gate)

    def test_duplicate(self):
        self.sizes[8] = (600,1040,1)
        self.assertRaises(ValueError,self.run_gate)


if __name__ == '__main__':
    unittest.main()
