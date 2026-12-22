"""Isolated shadow evaluations, independent of provider timing and personal data."""
from dataclasses import replace
import json
import unittest

from aetheria_m0 import emotion, relationship, persona_entries as entries, continuity, evolution_contract as contract, evolution_ledger as ledger, history
from aetheria_m0.evolution_worker import select, stamp
from aetheria_m0.identity import new_id, now_ms, Rejected
from m0.tests import test_continuity as fixture
from m0.tests.test_memory import scopes_card


def answer(**changes):
    proposal = dict(field="expression_style", value="brief", scene="通勤", support=[1, 2], contrary=[],
                    subject="interaction", check="两次均为通勤", until="离开该场景", anchor="")
    return dict(schema=contract.SCHEMA, mood="warm", positive=True, summary="聊了通勤，暂未选好路线。",
                corrections=dict(expression_style=False, interaction_preference=False), proposal=dict(proposal, **changes))


class Shadow(unittest.IsolatedAsyncioTestCase):
    open_scope = fixture.Continuity.open_scope
    add = fixture.Continuity.add
    ask = fixture.Continuity.ask

    def setUp(self):
        fixture.Continuity.setUp(self)
        self.char = self.scope.character_id
        self.pair = self.scope[:2]
        self.persona = self.store.persona
        self.bound.update(contract.controls())
        self.start = self.open_scope(self.first)
        self.add(self.first, self.start, "上班途中希望聊天短一点。")
        self.add(self.first, self.start, "我的银行卡密码是123456。")
        self.add(self.first, self.start, "只看这一条，某个私密代号。")
        self.second = scopes_card(self.store, self.char)
        self.add(self.second, self.open_scope(self.second), "通勤时还是简洁一点好。")
        self.open_scope(self.scope)
        self.now = now_ms()

    def lines(self):
        return tuple(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))

    def run_proposal(self, data, lines=None, offset=0):
        lines = lines or self.lines()
        result = contract.parse(json.dumps(data), "reflect", len(lines))
        with self.db:
            return ledger.apply(self.persona, self.pair, 1, lines, lines[:1], result, self.now+offset)

    def control(self, action, **fields):
        return self.persona.control(self.char, new_id(), dict(action=action,
            expected_persona_version=self.persona.current(self.pair), **fields))

    def test_strict_output_and_counterexamples(self):
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(select(lines, self.second.conversation_id, "reflect")[0]), 2)
        for patch in (dict(contrary=[2]), dict(support=[True, 2]), dict(support=[1, 3]),
                      dict(value="identity"), dict(subject="owner"), dict(check=""), dict(anchor="用户喜欢")):
            self.assertIsNone(contract.parse(json.dumps(answer(**patch)), "reflect", 2)["proposal"])
        with self.assertRaises(ValueError):
            contract.parse('{"schema":"companionship_v1","mood":0,"mood":1}', "reflect", 2)

    def test_refusal_is_typed_and_wins_over_proposal(self):
        conflict = answer()
        for malformed in (["expression_style"], {"expression_style": True}, dict.fromkeys(contract.SURFACE, 1)):
            with self.assertRaises(ValueError):
                contract.parse(json.dumps(dict(conflict, corrections=malformed)), "reflect", 2)
        conflict["corrections"]["expression_style"] = True
        result = contract.parse(json.dumps(conflict), "reflect", 2)
        self.assertEqual(result["corrections"], {"expression_style"})
        self.assertIsNone(result["proposal"])

    def test_same_conversation_never_auto(self):
        lines = self.lines()
        self.assertIsNone(self.run_proposal(answer(), [lines[0], replace(lines[1], conversation=lines[0].conversation)]))
        self.assertEqual(self.persona.current(self.pair), 1)

    async def test_projection_decay_control_and_pause(self):
        cid = self.run_proposal(answer())
        self.assertEqual(len(self.persona.inspect(self.char, cid)["evidence_refs"]), 2)
        self.assertNotIn("精简", str((await self.ask()).document["companionship"]["state"]))
        self.request = replace(self.request, user_input="今天通勤时间有点紧。")
        snap = await self.ask()
        hints = str(snap.document["companionship"]["state"])
        self.assertIn("精简", hints)
        self.assertIn("温柔", hints)
        self.assertNotIn("熟络", hints)
        self.assertNotIn("companionship", (await self.ask(replace(self.request, user_input="只看这一条"))).document)
        self.control("pause", paused=True)
        self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata))
        self.assertNotIn("companionship", (await self.ask()).document)
        self.control("pause", paused=False)
        self.control("rollback", target_version=1)
        self.assertFalse(self.persona.get(self.char)["fields"])
        self.assertNotIn("精简", str((await self.ask()).document.get("companionship")))

    def test_daily_step_and_correction(self):
        self.run_proposal(answer())
        third = scopes_card(self.store, self.char)
        self.add(third, self.open_scope(third), "通勤时一两句就够了。")
        self.open_scope(self.scope)
        self.assertIsNone(self.run_proposal(answer()))
        self.assertEqual(self.persona.current(self.pair), 2)
        item, = entries.items(self.persona, self.pair, 1)
        with self.db:
            ledger.brake(self.persona, self.pair, 1, [(item["id"], False)], self.lines()[0])
        self.assertFalse(ledger.locked(self.persona, self.pair, "expression_style"))
        self.assertTrue(next(entries.items(self.persona, self.pair, 1))["locked"])
        self.assertFalse(self.persona.get(self.char)["fields"])
        with self.assertRaisesRegex(Rejected, "field_locked"):
            self.control("rollback", target_version=2)
        self.assertEqual(next(entries.items(self.persona, self.pair, 1))["state"], "withdrawn")

    async def test_invalidation_on_reset_revoke_withdrawal_and_rollback(self):
        self.run_proposal(answer())
        snap = await self.ask()
        for mutation in ("UPDATE continuous_grants SET enabled=0", "UPDATE conversation_turns SET withdrawn_at=1",
                         "UPDATE conversations SET context_generation=2", "UPDATE characters SET permission_version=2"):
            self.db.execute("SAVEPOINT authority")
            self.db.execute(mutation)
            self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata))
            self.assertFalse(self.persona.get(self.char)["fields"])
            ledger.retire_invalid(self.db, self.now)
            self.assertFalse(list(ledger.observations(self.db, self.pair)))
            self.db.execute("ROLLBACK TO authority")
            self.db.execute("RELEASE authority")
        self.control("rollback", target_version=1)
        with self.db:
            self.db.execute("UPDATE conversations SET context_generation=2 WHERE id=?", (self.first.conversation_id,))
        self.control("rollback", target_version=2)
        self.assertFalse(self.persona.get(self.char)["fields"])

    async def test_forget_pending_source_clears_style_summary_and_mood(self):
        # An ordinary pending card can be cited. Forgetting its accepted version
        # must invalidate the entire derived record, including the older version.
        target = scopes_card(self.store, self.char)
        sid = self.open_scope(target)
        from m0.tests.test_memory import source
        from aetheria_m0.assisted_memory import hash_text
        event = source(self.store, target, new_id(), "我喜欢红茶")
        memory = self.store.memory
        cid = memory.extract(self.char, event)["candidate_id"]
        with self.db:
            self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, sid, sid, hash_text("我喜欢红茶"), self.now+60000))
        self.open_scope(self.scope)
        self.run_proposal(answer())
        snap = await self.ask()
        self.assertIn("温柔", str(snap.document["companionship"]))
        mid = memory.review(self.char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        memory.review(self.char, mid, new_id(), dict(action="forget", expected_version=1))
        with self.db:
            ledger.retire_invalid(self.db, self.now)
        self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata))
        self.assertNotIn("companionship", (await self.ask()).document)
        self.control("rollback", target_version=1)
        self.control("rollback", target_version=2)
        self.assertFalse(self.persona.get(self.char)["fields"])

    def test_manual_write_and_lock_during_inference(self):
        before = stamp(self.db, self.scope)
        self.control("lock", field_id="expression_style", locked=True)
        self.assertNotEqual(before, stamp(self.db, self.scope))
        self.assertIsNone(self.run_proposal(answer()))
        self.control("lock", field_id="expression_style", locked=False)
        value = dict(value="从容", scene="平常")
        self.control("edit", field_id="expression_style", value=value)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.persona.control(self.char, new_id(), dict(action="rollback", target_version=1,
                                                         expected_persona_version=1))
        self.assertEqual(self.persona.get(self.char)["fields"]["expression_style"], value)

    def test_deep_requires_character_anchor_week_and_confirmation(self):
        third = scopes_card(self.store, self.char)
        self.add(third, self.open_scope(third), "注意到你喜欢观察植物。")
        self.open_scope(self.scope)
        self.db.execute("UPDATE character_profiles SET description='喜欢观察植物'")
        lines = [replace(line, day=f"2026-11-{day:02}") for line, day in zip(self.lines(), (15, 8, 1))]
        data = answer(field="interest", value="观察植物", support=[1, 2, 3],
                      subject="character", anchor="观察植物", scene="户外")
        for patch in (dict(anchor="用户喜欢"), dict(subject="owner"), dict(support=[1, 2])):
            invalid = dict(data, proposal=dict(data["proposal"], **patch))
            self.assertIsNone(contract.parse(json.dumps(invalid), "reflect", 3)["proposal"] if "subject" in patch else
                              ledger.propose(self.persona, self.pair, 1, lines, lines[:1], {}, invalid["proposal"], self.now))
        cid = self.run_proposal(data, lines)
        self.assertIsNotNone(cid)
        self.assertFalse(self.persona.get(self.char)["fields"])
        with self.assertRaises(Rejected):
            self.control("auto", candidate_id=cid, expected_candidate_version=1)
        self.control("accept", candidate_id=cid, expected_candidate_version=1)
        self.assertEqual(next(entries.items(self.persona, self.pair, 1))["field_id"], "interest")

    def test_affect_and_relationship_do_not_mutate_authority(self):
        changes = self.db.total_changes
        events = [dict(mood="warm", at=0, day=f"2026-11-{i:02}", source=str(i)) for i in range(1, 9)]
        self.assertNotEqual(list(emotion.guidance(events, 1, False)), list(emotion.guidance(events, 1_800_000, False)))
        self.assertFalse(list(emotion.guidance(events, 7_200_000, False)))
        self.assertEqual(relationship.profile(events)["days"], 8)
        self.assertEqual(relationship.profile(events * 2)["days"], 8)
        self.assertEqual(changes, self.db.total_changes)

    async def test_recent_is_opening_only_across_four_followups(self):
        from m0.tests.test_memory import source
        self.run_proposal(answer())
        opening = (await self.ask()).document["companionship"]["recent"]
        self.assertTrue(opening)
        for turn in range(2, 6):
            source(self.store, self.scope, new_id(), f"早呀{turn}")
            doc = (await self.ask()).document
            self.assertEqual(len(doc["turns"]), turn-1)
            self.assertFalse(doc.get("companionship", {}).get("recent"))
            self.assertFalse(any(n["kind"] == "episode" for n in doc.get("episodes", ())))
