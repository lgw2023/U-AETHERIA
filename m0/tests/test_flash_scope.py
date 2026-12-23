import json
from types import SimpleNamespace
import unittest

from aetheria_m0 import batch_fidelity, chapters, evolution_worker, flash_scope, care_contract


class FlashScope(unittest.TestCase):
    def test_conditional_fidelity_clauses_and_retry(self):
        base = batch_fidelity.INSTRUCTION
        claim = dict(claim={"stance": "habit"}, original="untrusted")
        for extra, expected in (({}, "normalized_stance"), ({"plans": ["x"]}, "destination"),
                                ({"identity": []}, "required_pass_booleans")):
            text = json.dumps([dict(claim, **extra)])
            system = flash_scope.select(base, text)
            self.assertEqual(system, flash_scope.select(base, "failure\n"+text))
            self.assertLess(len(system), len(base))
            self.assertIn(expected, system)
            self.assertNotIn("untrusted", system)
            self.assertIn("sensitive", system)
            self.assertEqual("destination" in system, "plans" in extra)
            self.assertEqual("required_pass_booleans" in system, "identity" in extra)

    def test_shared_activity_and_independent_days(self):
        def line(i, text):
            return SimpleNamespace(seq=i, text=text, day=f"2026-12-{i:02}", conversation=i, source=i)
        data = [line(1, "园艺"), line(9, "摄影"), line(16, "小提琴")]
        self.assertFalse(chapters.proposal_window(data, 9, []))
        data = [line(r.seq, "手作"+r.text) for r in data]
        self.assertTrue(chapters.proposal_window(data, 9, []))
        self.assertFalse(chapters.proposal_window(data, 9, [[1, 9]]))
        base = chapters.INSTRUCTION
        notes = flash_scope.select(base, '{"notes_only":true}')
        self.assertNotIn('"verified"', notes)
        examples = notes[notes.index('{"schema"', notes.index('{"schema"')+1):]
        sample, _ = json.JSONDecoder().raw_decode(examples)
        self.assertEqual(sample["proposals"], [])
        self.assertIn('"verified"', flash_scope.select(base, '{}'))

    def test_observation_without_proposal_and_urgent_brake(self):
        learned = [dict(scene="编曲", value="先打节拍")]
        self.assertFalse(evolution_worker.needs_brake("今天骑车", learned))
        self.assertTrue(evolution_worker.needs_brake("编曲改一下", learned))
        self.assertTrue(evolution_worker.needs_brake("不打节拍了", learned))
        for mode in ("brake", "reflect"):
            obj = dict(mode=mode, learned=learned, completed=[])
            scoped = flash_scope.select(chapters.REFLECTION, json.dumps(obj))
            self.assertIn("slot", scoped)
            self.assertNotIn("proposal=", scoped.replace("proposal=null", ""))
            self.assertEqual("summary 从" in scoped, mode == "reflect")
            self.assertIn("不得输出隐私", scoped)
        for prompt in care_contract.PURPOSES:
            self.assertEqual(prompt, flash_scope.select(prompt, "{}"))

    def test_unpromoted_witness_needs_a_verified_boundary_and_distinct_sessions(self):
        from aetheria_m0.projection_gate import prior_witnesses
        def row(n, session, text):
            return SimpleNamespace(source=n, seq=n, conversation=session, text=text)
        old = row(1, 1, "先揉纸再铺色。")
        other = row(2, 2, "准备铺色。")
        recent = row(3, 3, "今天咱们还是先揉纸再铺色。")
        stop = row(4, 4, "先揉纸再铺色的办法撤掉吧。")
        same = row(5, 5, "先揉纸再铺色。")
        self.assertFalse(prior_witnesses("这个办法", stop, [old, recent]))
        self.assertFalse(prior_witnesses(stop.text, stop, [old, other]))
        self.assertEqual(prior_witnesses(stop.text, stop, [old, recent, other, same]), {1, 3})
