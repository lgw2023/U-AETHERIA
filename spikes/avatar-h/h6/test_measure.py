"""Synthetic records for the analyzer only. Never used as device evidence."""
import io
import unittest

from measure import analyze


class Gate(unittest.TestCase):
    def setUp(self):
        self.csv = """start,0,1,0,1
motion,0,4,5,0
visible,1,1.1,0,0
request,1,1.22,1.21,1
commit,1,1.212,1,1
present,1,1.22,1.221,1
gpu,1,1.213,1.214,1.215
hidden,2,2,0,0
visible,3,4,0,0
request,2,4.02,4.01,3
commit,2,4.012,3,2
gpu,2,4.013,4.014,4.015
present,2,4.02,4.021,2
request,3,4.037,4.027,3
commit,3,4.029,3,3
gpu,3,4.03,4.031,4.032
present,3,4.037,4.038,3
hidden,4,5,0,0
stop,3,5.1,3,1
"""

    def test_recovery_is_separate(self):
        r = analyze(io.StringIO(self.csv))
        self.assertTrue(r["passed"])
        self.assertEqual(r["resumedCommits"], [2])
        self.assertEqual(r["dynamicCommitMs"]["n"], 1)

    def test_block(self):
        for old, new in [("4.037,4.038", "0,4.038"),
                         ("4.037,4.038", "4.060,4.061"),
                         ("present,3,4.037,4.038,3\n", ""),
                         ("4.029,3,3", "4.029,1,3"),
                         ("4.012,3,2", "3.90,3,2"),
                         ("4.027,3", "4.20,3"),
                         ("stop,3", "stop,4")]:
            with self.subTest(new=new):
                self.assertFalse(analyze(io.StringIO(self.csv.replace(old, new)))["passed"])

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            analyze(io.StringIO(self.csv+"present,2,4.02,4.021,2\n"))
