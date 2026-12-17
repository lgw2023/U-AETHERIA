import json
import unittest

from aetheria_m0.evidence_verifier import GroundedReview
from aetheria_m0.fact_review import plan_review
from aetheria_m0.schema_pipeline import freeze, intent_decision


def example(text="风铃的声音让我有点舍不得。", kind="feeling", source=None, quote=""):
    return dict(schema="grounded_reply_v1", reply=text, speech_act="answer", uncertainty_flag=False,
                cited_evidence_ids=[] if source is None else [source],
                claims=[dict(kind=kind, span=text, evidence_id=source, source_quote=quote)])


def intent(text, action="pause_proactive", **fields):
    return json.dumps({**dict(schema="intent_decision_v1", quiet_intent=action, requester="owner",
                       addressed_to_character=True, is_hypothetical_or_quoted=False, negated=False,
                       confidence=.91, suggested_pause_minutes=90, source_quote=text), **fields})


class Contracts(unittest.TestCase):
    def setUp(self):
        doc = dict(version=1, identity=dict(display_name="角色", description="", language="zh"),
                   turns=[dict(entries=[dict(role="user", text="我送了风铃。"), dict(role="assistant", text="我想听听。")])])
        self.text = "要不要也送给你？"
        self.doc = freeze(doc, "shortened")
        self.review = plan_review(self.text, self.doc)
        self.assertIsInstance(self.review, GroundedReview)
        self.current, self.user, self.assistant = list(self.review.sources)[:3]

    def project(self, **changes):
        return self.review.project(json.dumps({**example(), **changes})).text

    def test_open_reaction_and_quoted_speech(self):
        self.assertEqual(self.project(), example()["reply"])
        row = example("我想听听。", "said", self.assistant, "我想听听。")
        self.assertEqual(self.project(**row), row["reply"])
        self.assertFalse(self.project(**example("我想听听。", "complete_previous", self.assistant, "我想听听。")))
        self.assertFalse(self.project(**example("没交付", "said", self.assistant, "没交付")))
        self.assertFalse(self.project(**example("我送了风铃。", "said", self.user, "我送了风铃。")))
        self.assertFalse(self.project(**example("断言", "fact", self.assistant, "我想听听。")))

    def test_no_partial_projection_or_stale_id(self):
        row = example("你送过风铃。", "fact", self.user, "我送了风铃。")
        self.assertEqual(self.project(**row), row["reply"])
        self.assertFalse(self.project(**{**row, "reply":row["reply"]+"另一个事实。"}))
        self.assertFalse(self.project(**{**row, "cited_evidence_ids":[]}))
        self.assertFalse(self.project(**{**row, "cited_evidence_ids":[self.user, self.user]}))
        self.assertFalse(self.project(**example("旧码", "fact", "old", self.text)))
        other = plan_review(self.text, freeze(dict(version=1, turns=[]), None))
        self.assertFalse(other.project(json.dumps(example("这轮", "fact", self.current, self.text))).text)

    def test_invalid_wire(self):
        for raw in ('', '[]', 'null', '{"schema":0,'+json.dumps(example())[1:], json.dumps(example())+"x",
                    json.dumps({**example(), "uncertainty_flag":1}), json.dumps({**example(), "extra":"?"}),
                    json.dumps({**example(), "claims":[{}]}), json.dumps(example("\ud800"))):
            self.assertFalse(self.review.project(raw).text)
        self.assertFalse(self.project(**example(self.current)))
        self.assertFalse(self.project(**example(json.dumps(example()))))

    def test_intent(self):
        decide = lambda **kw: intent_decision(intent(self.text, **kw), self.text)
        self.assertEqual(decide().minutes, 90)
        self.assertEqual(decide(suggested_pause_minutes=1).minutes, 60)
        self.assertEqual(decide(suggested_pause_minutes=999).minutes, 240)
        for kw in (dict(confidence=.74), dict(confidence=True), dict(confidence=float("nan")),
                   dict(requester="external"), dict(addressed_to_character=False), dict(negated=True),
                   dict(source_quote="不存在"), dict(suggested_pause_minutes=True), dict(is_hypothetical_or_quoted=True)):
            self.assertEqual(decide(**kw).action, "none")

    def test_full_delivery_requires_exact_latest_entry(self):
        self.doc["grounding"]["delivery"] = "original"
        row = example("我想听听。", "complete_previous", self.assistant, "我想听听。")
        # A frozen review is independent of later changes to the input dict.
        self.assertFalse(self.project(**row))
        self.review = plan_review(self.text, self.doc)
        self.assertEqual(self.project(**row), row["reply"])
        self.assertFalse(self.project(**example("听听。", "complete_previous", self.assistant, "听听。")))

    def test_mixed_claims_and_profiles(self):
        self.doc["memory"] = [dict(content="我会折纸。")]
        self.review = plan_review(self.text, self.doc)
        memory, profile = list(self.review.sources)[-2:]
        fact = example("你会折纸。", "fact", memory, "我会折纸。")
        other = example("我也想试试。", "wish")
        fact["reply"] += other["reply"]
        fact["claims"].extend(other["claims"])
        self.assertEqual(self.project(**fact), fact["reply"])
        fact["claims"][0]["source_quote"] = "这个人折过纸。"
        self.assertFalse(self.project(**fact))
        self.assertFalse(self.project(**example("你叫角色。", "fact", profile, "角色")))
        self.assertEqual(self.project(**example("我叫角色。", "profile", profile, "角色")), "我叫角色。")


class NamedBoundaries(unittest.TestCase):
    def test_local_mentions_negation_and_receipts(self):
        from aetheria_m0.evidence_verifier import NamedReview, ROLE_SCHEMA
        doc = freeze(dict(turns=[dict(entries=[dict(role="user", text="Hi"), dict(role="assistant", text="Go!")])]),
                     "original", v2=True, reply_schema=NamedReview.schema, role_schema=ROLE_SCHEMA)
        review = NamedReview("Jo said Jo did not go.", doc)
        current, _, last = review.sources
        rel = dict(actor=dict(external_id="p1", mention="Jo"), mode="denied", negation="not")
        basis = dict(evidence_id=current, quote="Jo did not go.", relation=rel)
        part = dict(kind="opinion", text="Okay.", basis=[basis])
        said = dict(kind="said", text="Go", evidence_id=last, quote="Go")
        full = dict(kind="complete_previous", text="Go!", evidence_id=last, quote="Go!")

        def check(p):
            return review.verify(dict(schema=review.schema, parts=[p]))

        for p in (part, said, full):
            self.assertEqual(check(p), p["text"])
        for bad in (dict(said, kind="opinion"), dict(said, kind="complete_previous"),
                    dict(part, basis=[dict(basis, relation=dict(rel, negation=True))]),
                    dict(part, basis=[dict(basis, quote="did not go.")]),
                    dict(part, basis=[dict(basis, quote="Jo said Jo did not go.")])):
            with self.assertRaises(ValueError):
                check(bad)
