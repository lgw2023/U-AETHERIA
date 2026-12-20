"""Synthetic-only long horizon, invalidation, and typed evidence constraints."""
from dataclasses import replace
import json
import unittest

from aetheria_m0 import chapters, continuity, evolution_ledger as ledger, care, history
from aetheria_m0.identity import now_ms, new_id
from m0.tests import test_continuity as fixture, test_evolution
from m0.tests.test_memory import scopes_card


def result(lines):
    points = [dict(id=i, layer="observation", quote=r.text) for i, r in enumerate(lines, 1)]
    group = dict(kind="chapter", topic="录音", points=points,
                 interpretation=dict(ids=[1, 2], text="可能更放松了"))
    proposal = test_evolution.answer(field="habit", scene="录音", value="先听环境声", support=[1, 2, 3],
                                     subject="character", anchor="听环境声")["proposal"]
    return dict(schema=chapters.SCHEMA, groups=[group], proposal=proposal)


class Archive(unittest.IsolatedAsyncioTestCase):
    open_scope = fixture.Continuity.open_scope
    add = fixture.Continuity.add
    ask = fixture.Continuity.ask
    control = test_evolution.Shadow.control

    def setUp(self):
        fixture.Continuity.setUp(self)
        from aetheria_m0.evolution_contract import controls
        self.bound.update(controls())
        self.char, self.pair = self.scope.character_id, self.scope[:2]
        self.persona = self.store.persona
        self.now = now_ms()
        with self.db:
            self.db.execute("UPDATE character_profiles SET description='你喜欢听环境声'")
        for i in range(4):
            scope = scopes_card(self.store, self.char)
            sid = self.open_scope(scope)
            self.add(scope, sid, f"第{i}次录音，你还是先听环境声。")
            self.add(scope, sid, "我的银行卡密码是123456。")
            self.add(scope, sid, "只看这一条，暗号是白帆。")
        self.open_scope(self.scope)
        grant = continuity.grant(self.store, self.request)
        self.lines = tuple(replace(r, day=f"2026-11-{i*7+1:02}") for i, r in enumerate(
            reversed(tuple(continuity.sources(self.store, self.request, grant)))))
        with self.db:
            care.write(self.db, self.scope, "chapters", approval=chapters.approval(grant[1]), after=0)

    def save(self, lines):
        parsed = chapters.parse(json.dumps(result(lines)), lines)
        with self.db:
            chapters.save(self.persona, self.pair, 1, lines, parsed, self.now, new_id())

    def test_source_only_and_anti_drift(self):
        self.assertEqual(len(self.lines), 4)
        outgoing = chapters.payload(self.lines, "")
        self.assertNotIn("123456", str(outgoing))
        self.assertNotIn("白帆", str(outgoing))
        self.assertEqual(set(outgoing), {"mode", "originals", "profile"})
        for change in (dict(id=True), dict(id=8), dict(quote="新事实"), dict(layer="inference")):
            bad = result(self.lines)
            bad["groups"][0]["points"][0].update(change)
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(bad), self.lines)
        for change in (dict(contrary=[2]), dict(support=[1, 2]), dict(field="energy"), dict(subject="owner")):
            bad = result(self.lines)
            bad["proposal"].update(change)
            self.assertIsNone(chapters.parse(json.dumps(bad), self.lines)[1])
        self.control("lock", field_id="habit", locked=True)
        self.save(self.lines)
        self.assertFalse(self.persona.candidates_page(self.char, None, 10)["items"])

    def test_label_requires_dated_originals_and_rejected_groups_do_not_count_as_success(self):
        data = result(self.lines)
        item = data["groups"][0]
        item["topic"] = "录音计划"
        groups, proposal = chapters.parse(json.dumps(data), self.lines)
        self.assertEqual(groups[0]["topic"], "录音")
        self.assertEqual(groups[0]["anchor"], self.lines[0].source)
        self.assertIsNotNone(proposal)
        for item["topic"] in ("不存在的标题", "第0次活动"):
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(data), self.lines)
        data["groups"] = []
        self.assertEqual(chapters.parse(json.dumps(data), self.lines), ([], None))

    async def test_immediate_hide_rebuild_and_rollback(self):
        self.save(self.lines)
        candidate, = self.persona.candidates_page(self.char, None, 10)["items"]
        self.assertFalse(self.persona.get(self.char)["fields"])
        self.control("accept", candidate_id=candidate["id"], expected_candidate_version=1)
        snap = await self.ask()
        self.assertIn("archive", snap.document["companionship"])
        self.assertIn("先听环境声", str(snap.document["companionship"]["tone"]))
        self.assertNotIn(self.lines[0].source, str(snap.document))
        for sql in ("UPDATE continuous_grants SET enabled=0", "UPDATE conversations SET context_generation=2",
                    "UPDATE characters SET permission_version=2"):
            self.db.execute("SAVEPOINT check_revoke")
            self.db.execute(sql)
            self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata))
            self.assertFalse(self.persona.get(self.char)["fields"])
            ledger.retire_invalid(self.db, self.now)
            self.assertEqual(chapters.latest(self.db, self.pair)["reason"], "{}")
            self.db.execute("ROLLBACK TO check_revoke")
            self.db.execute("RELEASE check_revoke")
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?",
                            (self.lines[0].conversation,))
        self.assertNotIn("archive", (await self.ask()).document.get("companionship", {}))
        with self.db:
            ledger.retire_invalid(self.db, self.now)
        self.assertEqual(chapters.latest(self.db, self.pair)["reason"], "{}")
        self.control("rollback", target_version=1)
        self.control("rollback", target_version=2)
        self.assertFalse(self.persona.get(self.char)["fields"])
        self.save(self.lines[1:])
        self.assertNotIn(self.lines[0].text, str((await self.ask()).document))
        self.assertNotIn(self.lines[0].source, chapters.latest(self.db, self.pair)["reason"])

    async def test_card_forget_removes_entire_input_closure(self):
        from aetheria_m0.assisted_memory import hash_text
        from m0.tests.test_memory import source
        scope = scopes_card(self.store, self.char)
        sid = self.open_scope(scope)
        text = "我喜欢红茶"
        event = source(self.store, scope, new_id(), text)
        memory = self.store.memory
        cid = memory.extract(self.char, event)["candidate_id"]
        with self.db:
            self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, sid, sid, hash_text(text), self.now+60000))
        self.open_scope(self.scope)
        lines = list(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))
        self.save((*self.lines, next(r for r in lines if r.source == event)))
        snap = await self.ask()
        self.assertIn(text, str(snap.document["companionship"]["archive"]))
        mid = memory.review(self.char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        memory.review(self.char, mid, new_id(), dict(action="forget", expected_version=1))
        self.assertFalse(history.snapshot_live(self.store, self.scope, snap.metadata))
        with self.db:
            ledger.retire_invalid(self.db, self.now)
        self.assertEqual(chapters.latest(self.db, self.pair)["reason"], "{}")
        self.save(self.lines)
        self.assertNotIn(text, str((await self.ask()).document))

    def test_distinct_timelines_and_bounded_sample(self):
        lines = [replace(self.lines[0], text="我喜欢红茶。"),
                 replace(self.lines[-1], text="不再喝红茶了，改喝乌龙。")]
        data = result(lines)
        group = data["groups"][0]
        group.update(kind="preference", topic="红茶", interpretation=None)
        for point in group["points"]:
            point["layer"] = "fact"
        groups, proposal = chapters.parse(json.dumps(data), lines)
        self.assertEqual([p["text"] for p in groups[0]["points"]], [r.text for r in lines])
        self.assertIsNone(proposal)
        from datetime import date, timedelta
        sample = [replace(lines[0], seq=i, day=(date.today()-timedelta(days=90-i)).isoformat()) for i in range(91)]
        selected = chapters.inputs(sample, -1, self.now)
        self.assertEqual((len(selected), selected[0], selected[-1]), (40, sample[0], sample[-1]))

    def test_warmth_projection_does_not_grant_care(self):
        from aetheria_m0.evolution_projection import project
        for i in range(7):
            line = replace(self.lines[i % 4], day=f"2026-11-{i+1:02}")
            data = dict(binding=line.binding, profile=1, refs=[line.ref()], day=line.day,
                        conversation=line.conversation, source=line.source, at=self.now,
                        positive=True, mood="joy", summary="录音")
            ledger.insert(self.persona, self.pair, 1, "energy", "{}", data, new_id(), self.now, "accepted")
        self.db.commit()
        changes = self.db.total_changes
        self.assertIn(ledger.warmth(7), project(self.store, self.request, self.now, True)[0]["tone"])
        self.assertIsNone(care.active(self.db, self.scope, self.now))
        self.assertEqual(changes, self.db.total_changes)
