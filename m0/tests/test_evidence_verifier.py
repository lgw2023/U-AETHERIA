import json
import unittest

from aetheria_m0.schema_pipeline import intent_decision


def intent(text, action="pause_proactive", **fields):
    return json.dumps({**dict(schema="intent_decision_v1", quiet_intent=action, requester="owner",
                       addressed_to_character=True, is_hypothetical_or_quoted=False, negated=False,
                       confidence=.91, suggested_pause_minutes=90, source_quote=text), **fields})


class Contracts(unittest.TestCase):
    def test_intent(self):
        self.text = "请先安静一下。"
        decide = lambda **kw: intent_decision(intent(self.text, **kw), self.text)
        self.assertEqual(decide().minutes, 90)
        self.assertEqual(decide(suggested_pause_minutes=1).minutes, 60)
        self.assertEqual(decide(suggested_pause_minutes=999).minutes, 240)
        for kw in (dict(confidence=.74), dict(confidence=True), dict(confidence=float("nan")),
                   dict(requester="external"), dict(addressed_to_character=False), dict(negated=True),
                   dict(source_quote="不存在"), dict(suggested_pause_minutes=True), dict(is_hypothetical_or_quoted=True)):
            self.assertEqual(decide(**kw).action, "none")
