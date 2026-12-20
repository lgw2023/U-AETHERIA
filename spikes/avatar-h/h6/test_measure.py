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

    def test_zero_clock_is_not_physical_evidence(self):
        csv = self.csv
        for n, stamp in [(1,"1.22"),(2,"4.02"),(3,"4.037")]:
            csv = csv.replace(f"present,{n},{stamp},", f"present,{n},0,")
        r = analyze(io.StringIO(csv))
        self.assertTrue(r["engineeringPassed"])
        self.assertFalse(r["physicalPassed"])
        self.assertIsNone(r["dynamicPresentMs"])
        self.assertEqual(r["presentation"], "no-timestamps")

    def test_virtual_requires_consistent_screen_and_complete_zero_clock(self):
        display = "display,0,0.99,43,1986622068\n"
        trace = display + self.csv
        for n, stamp in [(1,"1.22"),(2,"4.02"),(3,"4.037")]:
            trace = trace.replace(f"present,{n},{stamp},", f"present,{n},0,")
        result = analyze(io.StringIO(trace))
        self.assertTrue(result["passed"])
        self.assertFalse(result["physicalPassed"])
        self.assertEqual(result["presentation"], "virt-no-timestamps")
        self.assertTrue(analyze(io.StringIO(display+self.csv))["physicalPassed"])
        for bad in [trace.replace(display, ""), trace.replace("1986622068", "123"),
                    trace + "display,1,4.01,44,456\n", trace.replace("43,198", "0,198"),
                    trace.replace("0,4.038", "4.037,4.038"), trace.replace("0,4.038", "-1,4.038"),
                    trace.replace("0,4.038", "0,1.038"), trace.replace("present,3,0,4.038,3\n", "")]:
            self.assertFalse(analyze(io.StringIO(bad))["passed"])

    def test_deadline_uses_completed_handler(self):
        r = analyze(io.StringIO(self.csv.replace("4.032", "4.038")))
        self.assertEqual(r["deadlineMisses"], [3])
        self.assertFalse(r["engineeringPassed"])

    def test_invalid_generations_and_gaps(self):
        for csv in [self.csv.replace("4.029,3,3", "4.0302,3,3"),
                    self.csv.replace("commit,3", "visible,4,4.028,0,0\ncommit,3"),
                    self.csv.replace("commit,3", "hidden,5,4.028,0,0\ncommit,3"),
                    self.csv.replace("4.031,4.032","4.033,4.032")]:
            self.assertFalse(analyze(io.StringIO(csv))["engineeringPassed"])

    def test_duplicate(self):
        with self.assertRaises(ValueError):
            analyze(io.StringIO(self.csv+"present,2,4.02,4.021,2\n"))

    def test_exclusive_outcome(self):
        for extra in ("busy,3,4.03,0,0", "hold,4,4.05,0,0",
                      "unavailable,1,1.21,0,0", "stages,2,4.01,4.02,4.03"):
            with self.subTest(extra=extra):
                self.assertFalse(analyze(io.StringIO(self.csv + extra + "\n"))["engineeringPassed"])

    def test_attempt_deadline_boundary(self):
        # Three original requests and 997 more. A busy request costs a deadline.
        prefix = self.csv.split("hidden,4,")[0].replace("motion,0,4,5","motion,0,4,4.04")
        for count in (1, 2):
            trace = [prefix]
            for i in range(4, 1001):
                t = 4.027+(i-3)/60
                trace.append(f"request,{i},{t+.010},{t},3\n")
                if i <= 3+count:
                    trace.append(f"busy,{i},{t+.010},0,0\n")
                else:
                    trace.append(f"commit,{i},{t+.002},3,0\n"
                                 f"gpu,{i},{t+.003},{t+.004},{t+.005}\n"
                                 f"present,{i},0,{t+.006},0\n")
            trace.append(f"hidden,4,21,0,0\nstop,{1000-count},21.1,0,0\n")
            result = analyze(io.StringIO("".join(trace)))
            self.assertEqual(result["attempts"], 1000)
            self.assertEqual(result["engineeringPassed"], count == 1)
            self.assertFalse(result["physicalPassed"])
            if count == 1:
                motion = "".join(trace).replace("motion,0,4,4.04", "motion,0,4,5")
                self.assertFalse(analyze(io.StringIO(motion))["engineeringPassed"])

    def test_expired_target_remains_a_miss(self):
        r = analyze(io.StringIO(self.csv.replace("4.037,4.027", "4.0269,4.027")))
        self.assertEqual(r["expiredOnArrival"], 1)
        self.assertEqual(r["committedAfterExpiredRequest"], 1)
        self.assertEqual(r["deadlineMisses"], [3])
        self.assertTrue(r["callbackBudgetPassed"])
        self.assertFalse(r["engineeringPassed"])
        self.assertFalse(r["passed"])

    def test_completion_cost_and_absolute_target_are_independent(self):
        csv = self.csv.replace("4.037,4.027", "4.050,4.027").replace("4.032", "4.045")
        r = analyze(io.StringIO(csv))
        self.assertEqual(r["expiredOnArrival"], 0)
        self.assertEqual(r["overFrameBudget"], 1)
        self.assertAlmostEqual(r["callbackBudgetRate"], 2/3)
        self.assertFalse(r["callbackBudgetPassed"])

    def test_visible_resize_does_not_hide_late_submission(self):
        trace = self.csv.replace("request,3,4.037,4.027,3",
                                 "visible,4,4.023,0,0\nrequest,3,4.037,4.027,4")
        trace = trace.replace("commit,3,4.029,3,3","commit,3,4.029,4,3")
        trace = trace.replace("hidden,4,5","hidden,5,5")
        self.assertTrue(analyze(io.StringIO(trace))["engineeringPassed"])
        late = trace.replace("4.029,4,3","4.032,4,3")
        result = analyze(io.StringIO(late))
        self.assertEqual(result["resumedCommits"], [2])
        self.assertFalse(result["engineeringPassed"])

    def test_generation_can_change_between_encoding_and_commit(self):
        trace = self.csv.replace("commit,3,", "visible,4,4.028978,0,0\ncommit,3,")
        trace = trace.replace("hidden,4,5", "hidden,5,5")
        result = analyze(io.StringIO(trace))
        self.assertEqual(result["invalidCommits"], [3])
        self.assertFalse(result["engineeringPassed"])
