import json
import unittest

from aetheria_m0 import batch_fidelity as audit, batch_protocol as protocol
from aetheria_m0.identity import Rejected


class FidelityTests(unittest.TestCase):
    def test_exact_one_decision_per_requested_position(self):
        def parse(*rows):
            return audit.parse(json.dumps(dict(schema=audit.SCHEMA, reviews=rows)), [{"id": 1, "original": "one"}, {"id": 3, "original": "two"}])

        yes = dict(id=1, reason="明确表达惯用工具", verdict="pass")
        other = dict(yes, id=3)
        for bad in (None, [], dict(other, verdict="unsupported"), dict(other, reason=" "),
                    dict(other, verdict="maybe"), dict(other, evidence="reconstructed"),
                    dict(other, normalized_stance=[]), dict(other, id=True), dict(other, id=2)):
            self.assertEqual(parse(bad, yes), {1})
        self.assertEqual(parse(yes), {1})
        self.assertEqual(parse(yes, other, yes), {3})
        self.assertEqual(parse(yes, other), {1, 3})
        raw = json.dumps(dict(schema=audit.SCHEMA, reviews=[yes, other]))
        self.assertEqual(audit.parse(raw.replace('"id": 3', '"id": 3,"id": 3'),
                                     [dict(id=1, original="a"), dict(id=3, original="b")]), {1})
        with self.assertRaises(Rejected):
            audit.parse(raw.replace('"schema"', '"schema":null,"schema"'), [])

    def test_identity_verdict_requires_all_four_explicit_true_booleans(self):
        claims = [dict(id=1, original="fixture", identity=[])]
        row = dict(id=1, reason="fixture", verdict="pass", named=True, unique=True, consistent=True, ordinary=True)

        def accepted(review):
            return audit.parse(json.dumps(dict(schema=audit.SCHEMA, reviews=[review])), claims)

        self.assertEqual(accepted(row), {1})
        for field in ("named", "unique", "consistent", "ordinary"):
            self.assertFalse(accepted({k: v for k, v in row.items() if k != field}))
            for invalid in (False, 1, "true", None):
                self.assertFalse(accepted(dict(row, **{field: invalid})))

    def test_mixed_batch_pass_does_not_imply_person_checks(self):
        from aetheria_m0.memory_policy import person_fact
        p = dict(actor={"mention": "Kai"}, phase="in_progress", modality="asserted", alias="K", object="K")
        self.assertTrue(person_fact(p, "event"))
        for update in (dict(alias=None), dict(object="music"), dict(phase="planned"), dict(condition="if")):
            self.assertFalse(person_fact(dict(p, **update), "event"))
        claims = [dict(id=1, original="owner"), dict(id=2, original="person", identity=[])]
        raw = json.dumps(dict(schema=audit.SCHEMA, reviews=[
            dict(id=i, verdict="pass", reason="evidence") for i in (1, 2)]))
        self.assertEqual(audit.parse(raw, claims), {1})

    def test_sensitive_verdict_cannot_be_overridden_by_reason(self):
        claims = [{"id": 1, "original": "我一直把门卡放在抽屉里。"}]
        row = dict(id=1, reason="习惯明确", verdict="sensitive")
        self.assertFalse(audit.parse(json.dumps(dict(schema=audit.SCHEMA, reviews=[row])), claims))

    def test_review_bound_to_policy_model_and_hash(self):
        binding = dict(protocol.controls(4096), **audit.controls(), policy={"plan": {"auto": True}},
                       purpose="api_full_message", categories=["selected_owner_text"],
                       follow_character=True, model="deepseek-flash")
        self.assertEqual(protocol.transport(binding, audit.INSTRUCTION)["output_config"]["effort"], "low")
        for key in ("policy", "review_hash", "review_model", "review_effort", "instruction_hash"):
            with self.assertRaises(Rejected):
                protocol.transport(dict(binding, **{key: None}), audit.INSTRUCTION)

    def test_companion_is_context_only(self):
        claim = dict(source=1, actor="owner", action="参观", object="美术馆", phase="planned", stance="event",
                     basis="explicit", content="周日我跟阿哲参观美术馆", time_quote="周日")
        person = dict(source=1, stance="relation", basis="third_party", content="阿哲是我的室友",
                      to="owner", relation="室友", direction="mutual", state="confirmed",
                      **{"from": dict(external_id="p1", mention="阿哲")})
        bases = {}
        proposals = protocol.parse(json.dumps(dict(schema=protocol.SCHEMA, items=[claim, person])),
                                   [dict(content="周日我跟阿哲参观美术馆，阿哲是我的室友。")], bases=bases)
        policy = dict(plan=dict(auto=True), people=dict(auto=False))
        rows = audit.request(proposals, bases, policy)
        self.assertEqual([r["id"] for r in rows], [1])
        self.assertEqual(rows[0]["claim"]["actor"], "owner")
        self.assertEqual(len(audit.request(proposals, bases, policy, include_people=True)), 2)
        policy["plan"]["auto"] = False
        self.assertFalse(audit.request(proposals, bases, policy))

    def test_unstated_object_does_not_become_a_habit(self):
        from aetheria_m0.memory_policy import explicit
        habit = dict(kind="event", actor="owner", phase="in_progress", modality="asserted",
                     content="我每周都练习。", quote="我每周都练习，练啥你还记得吗？", object="未提及的内容")
        self.assertFalse(explicit(habit, "explicit"))
        self.assertTrue(explicit(dict(habit, object="木琴曲", content="我每周都练木琴。",
                                      quote="我每周都练习木琴。"), "explicit"))

    def test_only_timed_owner_plans_advance_to_review(self):
        from aetheria_m0.memory_policy import explicit
        def plan(quote, summary, literal, basis="explicit"):
            return explicit(dict(kind="event", actor="owner", phase="planned", modality="planned",
                                 quote=quote, content=summary, time_quote=literal), basis)
        self.assertFalse(plan("我去买点心，顺便也尝一口好了。", "我去买点心。", ""))
        self.assertFalse(plan("明天去书店，我先买点心。", "我买点心。", "明天"))
        self.assertFalse(plan("下周五我去补鞋。", "周五我去补鞋。", "周五"))
        self.assertTrue(plan("周六我和舅舅去看展。", "我周六和舅舅去看展。", "周六", "third_party"))
        self.assertTrue(plan("我下周三去取鞋。", "我下周三去取鞋。", ""))
        self.assertFalse(plan("我明天和舅舅去看展。", "我明天和舅舅去看展。", "明天", "reported"))

    def test_relations_preserve_identity_ambiguity_and_direction(self):
        from aetheria_m0.batch_match import compare
        ref = dict(mention="夏雨", external_id="p1")
        old = {"kind": "relation", "from": ref, "to": "owner", "relation": "导师",
               "direction": "directed", "state": "confirmed", "_people": {"p1": "first"}}
        new = dict(old, **{"from": dict(ref, external_id="p3")})
        del new["_people"]
        def match(data, *entries):
            return compare([(1, 1, data, "relation", None)], entries, None)[0][0]
        active = (("mid", 1), None, old, "relation")
        self.assertEqual(match(new, active), "duplicate")
        self.assertEqual(match(new, (None, "pending", new, "relation")), "duplicate")
        self.assertEqual(match(dict(new, **{"from": "owner", "to": ref}), active), "candidate")
        self.assertEqual(match(dict(new, state="ended"), active), "candidate")
        other = (("another", 1), None, dict(old, _people={"p1": "second"}), "relation")
        self.assertEqual(match(new, active, other), "candidate")

    def test_normalization_is_atomic_and_limited_to_two_standing_labels(self):
        claims = [dict(id=1, original="固定做法", claim=dict(phase="in_progress", stance="like"))]
        row = dict(id=1, reason="固定做法", verdict="pass", normalized_stance="habit")
        fixes = {}
        def parse(*rows):
            return audit.parse(json.dumps(dict(schema=audit.SCHEMA, reviews=rows)), claims, corrections=fixes)
        for bad in (dict(row, normalized_stance="event"), dict(row, verdict="sensitive"), dict(row, reason=None)):
            self.assertFalse(parse(bad))
        self.assertFalse(fixes)
        self.assertEqual(parse(row), {1})
        self.assertEqual(fixes, {1: "habit"})

    def test_missing_indexes_leave_siblings_and_source_numbers_intact(self):
        texts = [dict(content=f"我经常去第{i}馆练琴") for i in range(1, 5)]
        rows = [dict(source=i, actor="owner", stance="habit", phase="in_progress",
                     content=t["content"], action="练", object="琴", basis="explicit")
                for i, t in enumerate(texts, 1)]
        del rows[0]["action"]
        rows[2]["object"] = " "
        bases = {}
        def parse(items):
            return protocol.parse(json.dumps(dict(schema=protocol.SCHEMA, items=items)), texts, bases=bases)
        self.assertEqual([p[:2] for p in parse(rows)], [(2, 2), (4, 4)])
        self.assertEqual(bases, {2: "explicit", 4: "explicit"})
        self.assertEqual(parse(rows[::2]), [])

    def test_disclosures_block_the_complete_source_before_sending(self):
        from aetheria_m0.full_message_claim import structured_source
        from aetheria_m0.turn_privacy import sensitive_turn
        for text in ("薪 资调整为八千", "月薪三万", "我月薪三万元", "口令是假的", "进楼门禁是七一三",
                     "我把备用钥匙压在了走廊的地毯底下", "病历上写的是测试数据"):
            source = "下周我去赶集。" + text
            self.assertTrue(sensitive_turn(source), text)
            self.assertFalse(structured_source(source), text)
        for text in ("我每天出门前都先关灯", "我喜欢收藏钥匙扣", "我在书上写了一万字"):
            self.assertTrue(structured_source(text), text)

    def test_person_dedup_never_uses_a_model_id_or_crosses_a_name_collision(self):
        from aetheria_m0.batch_match import compare
        ref = dict(mention="夏雨", external_id="p1")
        data = dict(kind="event", actor=ref, content="夏雨爱看诗集", quote="夏雨爱看诗集",
                    action="看", object="诗集", phase="in_progress")
        def saved(name, pid):
            return ((pid, 1), None, dict(data, actor=dict(ref, mention=name), _people={"p1": pid}), "like")
        def match(*rows, claim=data, stance="like"):
            return compare([(2, 1, claim, stance, None)], rows, None)[0][0]
        original = saved("夏雨", "first")
        self.assertEqual(match(original), "duplicate")
        self.assertEqual(match(saved("方雨", "second")), "candidate")
        self.assertNotEqual(match(original, saved("夏雨", "second")), "duplicate")
        self.assertEqual(match(original, stance="dislike"), "ambiguous")
        self.assertEqual(match(original, claim=dict(data, alias="小雨")), "candidate")
        self.assertEqual(match(original, saved("小雨", "second"), claim=dict(data, alias="小雨")), "ambiguous")

    def test_headcount_has_no_named_antecedent(self):
        from aetheria_m0.batch_match import compare
        from aetheria_m0.reference_scope import ambiguous

        names = {"齐明", "林音"}
        def run(text):
            rows = [(i, 1, dict(kind="event", actor=dict(mention=n, external_id=f"p{i}"),
                                content=n + "喜欢登山", quote=text, phase="in_progress",
                                object="登山", action="喜欢"), "like", None)
                    for i, n in enumerate(sorted(names), 1)]
            return [d for d, *_ in compare(rows, [], None, bases={1: "third_party", 2: "third_party"})]
        for text in ("后台还有两个人。齐明喜欢登山，林音也是。", "还有两个人叫齐明和林音，都喜欢登山。"):
            self.assertEqual(run(text), ["candidate", "candidate"])
        self.assertEqual(run("林音常登山。两个齐明我分不清。"), ["candidate", "ambiguous"])
        self.assertTrue(ambiguous("他们俩都叫齐明，我也不知道指哪位。", "齐明"))

    def test_old_day_choices_never_grant_auto_and_must_survive_revalidation(self):
        from aetheria_m0.batch_moves import resolve
        choices = ((("a", 1), "r1", "甲"), (("b", 3), "r2", "乙"))
        pending = {1: (100, choices)}
        claims = [dict(id=1, original="改期", plans=["甲", "乙"])]
        row = dict(id=1, reason="同一行程", verdict="pass", target=2)
        def match(*rows, current=choices):
            selected = {}
            result = audit.parse(json.dumps(dict(schema=audit.SCHEMA, reviews=rows)), claims, selected=selected)
            self.assertFalse(result)
            return resolve(pending, selected, lambda _: current)[1]
        self.assertEqual(match(row), ("conflict", ("b", 3), None))
        for bad in (dict(row, target=True), dict(row, target=3), dict(row, verdict="ambiguous"),
                    dict(row, target=[1, 2]), dict(row, target=None)):
            self.assertEqual(match(bad)[0], "ambiguous")
        self.assertEqual(match(row, row)[0], "ambiguous")
        for changed in ((), choices[:1], choices[::-1], (choices[0], (("b", 3), "new", "乙"))):
            self.assertEqual(match(row, current=changed)[0], "ambiguous")

    def test_move_day_recovered_only_from_corroborated_transition(self):
        from datetime import datetime
        received = int(datetime(2026, 12, 21, 10).timestamp() * 1000)
        text = "交稿从下周三提前到本周日，还是下午去交稿。"
        item = dict(source=1, actor="owner", phase="planned", stance="event", basis="explicit",
                    content="交稿从下周三提前到本周日下午。", time_quote="本周日下午",
                    action="交", object="稿")
        def parse(quote, **kw):
            raw = json.dumps(dict(schema=protocol.SCHEMA, items=[dict(item, **kw)]))
            return protocol.parse(raw, [dict(content=quote, received_at=received)])[0][2]
        data = parse(text)
        self.assertEqual(data["time_quote"], "本周日")
        self.assertEqual((data["content"], data["quote"]), (item["content"], text))
        with self.assertRaises(Rejected):
            parse(text.replace("下午", "中午"))
        with self.assertRaises(Rejected):
            parse(text.replace("下周三", "下周四"))
        with self.assertRaises(Rejected):
            parse(text, time_quote="下周三下午")
