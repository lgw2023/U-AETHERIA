import unittest

from m0.tests.persona_evaluation import evaluate


class PersonaEvaluationTests(unittest.TestCase):
    def test_closed_fixture_reports_outcomes_and_denominators(self):
        report = evaluate()
        self.assertEqual(report["cases"], 26)
        expected = {
            "candidate_precision": (8, 8), "candidate_recall": (8, 10), "evidence_coverage": (8, 8),
            "wrong_subject_rate": (0, 8), "duplicate_evolution_rate": (0, 8),
            "stale_candidate_rejection_rate": (3, 3), "user_edit_conflict_rate": (0, 2),
            "rollback_integrity": (4, 4),
        }
        self.assertEqual(report["metrics"], {key: {"numerator": num, "denominator": den}
                                            for key, (num, den) in expected.items()})
