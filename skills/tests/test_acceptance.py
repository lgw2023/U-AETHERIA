import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "q-avatar-onboard/scripts"
with tempfile.TemporaryDirectory() as wb, patch.dict(os.environ, AETHERIA_WORKBENCH_DIR=wb):
    sys.path.insert(0, str(SCRIPTS))
    from verify_q_onboarding import summarize, job_for
    from ensure_workbench import ROOT, outside


class ResourceEvidence(unittest.TestCase):
    def setUp(self):
        self.rows = [
            dict(
                seconds=n * 5,
                frames=n + 1,
                at=str(n),
                pool=24 << 20,
                usage=[[300 << 20, n * 10**7, 500 << 20] for _ in range(3)],
            )
            for n in range(37)
        ]

    def test_limits(self):
        self.assertTrue(summarize(self.rows)["passed"])
        self.rows[-1]["usage"][0][1] = 4 * 36 * 10**7
        self.assertFalse(summarize(self.rows)["passed"])

    def test_transient_limit(self):
        for key in ("footprint", "lifetime", "pool"):
            self.setUp()
            if key == "pool":
                self.rows[2]["pool"] += 1
            else:
                self.rows[1]["usage"][0][0 if key == "footprint" else 2] += 1
            self.assertFalse(summarize(self.rows)["passed"])

    def test_partial_or_frozen_run(self):
        with self.assertRaises(ValueError):
            summarize(self.rows[:-1])
        self.rows[-1]["frames"] = 1
        with self.assertRaises(ValueError):
            summarize(self.rows)

    def test_private_paths(self):
        for p in (ROOT / "work", ROOT.parent, Path.home() / ".codex" / "work"):
            with self.assertRaises(ValueError):
                outside(p)
        with self.assertRaises(ValueError):
            job_for("../core")
