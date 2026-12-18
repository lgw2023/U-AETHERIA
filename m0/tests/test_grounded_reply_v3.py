import json
import unittest

from aetheria_m0.fact_review import plan_review
from aetheria_m0.schema_pipeline import freeze
from aetheria_m0.schema_v2 import NAMED_REPLY, REPLY


class NamedReplies(unittest.TestCase):
    def setUp(self):
        self.current = "弟弟叫我别带头鼓掌。"
        self.archive = freeze(dict(
            turns=[dict(entries=[dict(role="user", text="要不要去？"), dict(role="assistant", text="我想去。")])],
            memory=[dict(content="喜欢木头")], identity=dict(display_name="栖光")),
            "original", v2=True, reply_schema=NAMED_REPLY)
        self.marker = self.archive["grounding"]
        self.ids = [self.marker["nonce"] + "." + str(i) for i in range(6)]
        self.opinion = dict(kind="opinion", text="我想坐后排。")
        self.source = dict(evidence_id=self.ids[0], quote=self.current, relation=dict(
            actor="弟弟", action="叫", recipient="我", object="别带头鼓掌", negation="别", mode="reported"))

    def render(self, *parts, schema=NAMED_REPLY):
        review = plan_review(self.current, self.archive)
        return review.project(json.dumps(dict(schema=schema, parts=parts))).text

    def test_single_body_and_multiple_premises(self):
        memory = dict(evidence_id=self.ids[3], quote="喜欢木头", relation=dict(mode="asserted", object="木头"))
        part = dict(self.opinion, basis=[self.source, memory])
        self.assertEqual(self.render(part, self.opinion), part["text"] * 2)
        self.assertEqual(self.render(dict(part, kind="fact")), part["text"])
        self.marker["public_chars"] = len(part["text"])
        self.assertEqual(self.render(part), part["text"])
        self.assertFalse(self.render(part, self.opinion))

    def test_all_or_nothing(self):
        for item in [None, {}, dict(self.source, quote="我"), dict(self.source, extra=0),
                     *(dict(self.source, evidence_id=self.ids[i]) for i in (2, 4, 5)),
                     *(dict(self.source, relation=r) for r in (
                         dict(mode="asserted", negation="别"), dict(actor="弟弟"), dict(actor="我", mode="other"),
                         dict(mode="asked", time=None), dict(mode="reported", actor="弟弟", quantity="三"),
                         dict(mode="reported", actor="弟弟", bad="我")))]:
            self.assertFalse(self.render(self.opinion, dict(self.opinion, basis=[self.source, item])))
        part = dict(self.opinion, basis=[self.source] * 4)
        self.assertTrue(self.render(*[part] * 6))
        self.assertFalse(self.render(*[part] * 7))
        for bad in (dict(self.opinion, kind="fact"), dict(self.opinion, basis=[]),
                    dict(self.opinion, basis=[self.source] * 5), dict(self.opinion, text=self.ids[0]),
                    dict(self.opinion, text='{"parts":[]}'), dict(self.opinion, text=" "), ["feeling", "x"]):
            self.assertFalse(self.render(self.opinion, bad))
        raw = '{"schema":"grounded_reply_v3","parts":[{"kind":"wish","text":"x","text":"y"}]}'
        self.assertFalse(plan_review(self.current, self.archive).project(raw).text)

    def test_role_reply_requires_original_source_before_read_only_projection(self):
        self.marker["role_schema"] = "semantic_roles_v1"
        basis = dict(evidence_id=self.ids[1], quote="要不要去？", relation=dict(mode="asked", actor="owner"))
        part = dict(self.opinion, basis=[basis])
        claim = dict(kind="opinion", text="我记下你的笔名了。")
        self.assertEqual(self.render(part, claim), part["text"])
        for wrong, quote in [(0, "要不要去？"), (2, "我想去。"), (4, "栖光")]:
            invalid = dict(claim, basis=[dict(basis, evidence_id=self.ids[wrong], quote=quote)])
            self.assertFalse(self.render(part, invalid))
        for text in ("记住了。", "好的，记住了。", "我已经保存了。"):
            self.assertEqual(self.render(dict(claim, text=text)), "我没有操作记忆。")
        self.assertEqual(self.render(dict(claim, text="你记住了吗？")), "你记住了吗？")
        review = plan_review(self.current, self.archive)
        result = review.project(json.dumps(dict(schema=NAMED_REPLY, parts=[part, claim])))
        self.assertTrue(result.shortened)
        self.assertFalse(result.intact)

    def test_receipt_scope(self):
        p = dict(kind="complete_previous", text="我想去。", quote="我想去。", evidence_id=self.ids[2])
        self.assertTrue(self.render(p))
        self.assertFalse(self.render(dict(p, quote="去")))
        self.assertFalse(self.render(dict(p, kind="said", text="别的")))
        self.assertTrue(self.render(dict(p, kind="profile", text="栖光", quote="栖光", evidence_id=self.ids[4])))
        self.marker["delivery"] = "shortened"
        self.assertFalse(self.render(p))
        p.update(kind="shortened_previous")
        self.assertTrue(self.render(p))
        self.archive["turns"][-1]["entries"].pop()
        self.assertFalse(self.render(p))

    def test_no_version_guessing(self):
        self.assertFalse(self.render(self.opinion, schema=REPLY))
        self.marker["schema"] = REPLY
        self.assertFalse(self.render(self.opinion))
        self.assertTrue(self.render(["feeling", "x"], schema=REPLY))
        self.marker["schema"] = "future"
        with self.assertRaises(ValueError):
            plan_review(self.current, self.archive)
        with self.assertRaises(ValueError):
            freeze({}, None, reply_schema=NAMED_REPLY)

    def test_role_version_changes_only_semantic_fields(self):
        from aetheria_m0.evidence_verifier import ROLE_SCHEMA
        person = dict(external_id="p1", mention="弟弟")
        rel = dict(mode="reported", actor=person, recipient="owner", action="请求你不要领头")
        premise = dict(self.source, relation=rel)
        part = dict(kind="fact", text="弟弟希望你别带头。", basis=[premise])
        self.assertFalse(self.render(part))
        self.marker["role_schema"] = ROLE_SCHEMA
        self.assertEqual(self.render(part), part["text"])
        self.assertTrue(self.render(part, part))
        for invalid in [dict(premise, quote="他叫我"), dict(premise, evidence_id="old.0"),
                        dict(premise, evidence_id=self.ids[2], quote="我想去。"),
                        *(dict(premise, relation=dict(rel, actor=v)) for v in (
                            "你", "p1", None, dict(person, external_id="p99"), dict(person, mention="哥哥"),
                            dict(person, mention="我"), dict(person, external_id="p2"))),
                        dict(premise, relation=dict(rel, time=None)),
                        dict(premise, relation=dict(rel, action="x"*513))]:
            self.assertFalse(self.render(part, dict(part, basis=[invalid])))
        self.assertFalse(self.render(dict(part, role_schema=ROLE_SCHEMA)))
        self.marker["role_schema"] = "unknown"
        with self.assertRaises(ValueError):
            self.render(part)
        del self.marker["role_schema"]
        self.assertFalse(self.render(part))

    def test_role_marker_is_bound_to_grant(self):
        from aetheria_m0.live import BASE_CATEGORIES, parse_route
        from aetheria_m0.evidence_verifier import ROLE_SCHEMA
        cfg = dict(version=2, service="test", endpoint="http://127.0.0.1:9876", model="deepseek-flash",
                   provider="deepseek-official", credential_ref="AETHERIA_TRIAL_KEY", reply_schema=NAMED_REPLY,
                   data_categories=BASE_CATEGORIES, max_calls=2, enabled=True, approved_scope="")
        cfg["approved_scope"] = parse_route(json.dumps(cfg).encode()).grant
        self.assertTrue(cfg["approved_scope"])
        cfg["role_schema"] = ROLE_SCHEMA
        route = parse_route(json.dumps(cfg).encode())
        self.assertEqual(route.state, "approval_required")
        self.assertNotEqual(route.grant, cfg["approved_scope"])
        del cfg["reply_schema"]
        self.assertFalse(parse_route(json.dumps(cfg).encode()).grant)
        with self.assertRaises(ValueError):
            freeze({}, None, v2=True, role_schema=ROLE_SCHEMA)
