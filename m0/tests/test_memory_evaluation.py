import unittest

from m0.tests.memory_evaluation import evaluate


class MemoryEvaluationTests(unittest.TestCase):
    def test_chinese_fixture_measures_safe_scope_and_auditable_reviews(self):
        report = evaluate()
        self.assertEqual(report["metrics"]["wrong_subject_rate"], 0)
        self.assertEqual(report["metrics"]["duplicate_rate"], 0)
        self.assertEqual(report["metrics"]["evidence_coverage"], 1)
        self.assertEqual(report["type_mismatches"], 0)
        self.assertEqual(report["missed_candidates"], ["compound-alias", "colloquial-third-person", "historical-language"])
        self.assertEqual(report["review_outcomes"].get("sensitive"), 3)
        self.assertEqual(report["review_outcomes"].get("subject_unresolved"), 1)
        self.assertEqual(report["review_outcomes"].get("rejected"), 1)
        self.assertNotIn("unexpected_acceptance", report["review_outcomes"])
