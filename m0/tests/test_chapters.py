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
                                     title="录音", domain="录音", verified=True, subject="character", anchor="听环境声")["proposal"]
    return dict(schema=chapters.SCHEMA, evidence=list(range(1, len(lines)+1)), groups=[group], proposals=[proposal], signals=[])


class Archive(unittest.IsolatedAsyncioTestCase):
    open_scope = fixture.Continuity.open_scope
    add = fixture.Continuity.add
    ask = fixture.Continuity.ask
    control = test_evolution.Shadow.control

    def setUp(self):
        fixture.Continuity.setUp(self)
        from aetheria_m0.evolution_contract import controls
        self.bound.update(controls())
        self.request = replace(self.request, user_input="上次录音怎么样？")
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

    def test_incremental_reviews_cannot_propose_from_old_support(self):
        cursor = self.lines[2].seq
        support = [[r.source for r in self.lines[:3]]]
        payload = chapters.payload(self.lines, "角色", cursor, support)
        self.assertTrue(payload["notes_only"])
        self.assertEqual(payload["profile"], "")
        self.assertEqual(payload["reviewing"][0]["support"], [1, 2, 3])
        raw = result(self.lines)
        for p, r in zip(raw["groups"][0]["points"], self.lines):
            p["fresh"] = r.seq > cursor
        for limited in (True, False):
            groups, proposals = chapters.parse(json.dumps(raw), self.lines, cursor=cursor, notes_only=limited)
            self.assertEqual(len(groups[0]["points"]), 4)
            self.assertFalse(proposals)
        for wrong in (False, 1, None):
            raw["groups"][0]["points"][-1]["fresh"] = wrong
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(raw), self.lines, cursor=cursor)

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
        for change in (dict(contrary=[2]), dict(support=[1, 2]), dict(field="energy"), dict(scene="无关活动"), dict(subject="owner")):
            bad = result(self.lines)
            bad["proposals"][0].update(change)
            self.assertFalse(chapters.parse(json.dumps(bad), self.lines)[1])
        self.control("lock", field_id="habit", locked=True)
        self.save(self.lines)
        self.assertFalse(self.persona.candidates_page(self.char, None, 10)["items"])

    def test_inferred_label_is_not_a_witness_and_is_pruned_on_partial_forgetting(self):
        data = result(self.lines)
        item = data["groups"][0]
        item["topic"] = "听觉准备"
        groups, proposal = chapters.parse(json.dumps(data), self.lines)
        self.assertEqual(groups[0]["topic"], "听觉准备")
        self.assertEqual(groups[0]["anchor"], self.lines[0].source)
        self.assertFalse(any(p["named"] for p in groups[0]["points"]))
        self.assertTrue(proposal)
        with self.db:
            chapters.save(self.persona, self.pair, 1, self.lines, (groups, []), self.now, new_id())
        stored = json.loads(chapters.latest(self.db, self.pair)["reason"])
        self.assertEqual(stored["groups"][0]["topic"], "听觉准备")
        pruned = chapters.prune(stored, {self.lines[1].source})
        self.assertNotIn("听觉准备", str(pruned))
        self.assertEqual(pruned["groups"][0]["anchor"], self.lines[1].source)
        for item["topic"] in ("<unsafe>", "长" * 17):
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(data), self.lines)
        data["groups"] = []
        self.assertEqual(chapters.parse(json.dumps(data), self.lines), ([], []))

    def test_null_proposals_cannot_create_traits_or_discard_a_valid_skip(self):
        data = dict(schema=chapters.SCHEMA, evidence=[], groups=[], signals=[], proposals=None)
        self.assertEqual(chapters.parse(json.dumps(data), self.lines), ([], []))
        for key in ("groups", "signals", "evidence"):
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(dict(data, **{key: None})), self.lines)
        for value in (False, {}, ""):
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(dict(data, proposals=value)), self.lines)
        del data["proposals"]
        with self.assertRaises(ValueError):
            chapters.parse(json.dumps(data), self.lines)

    def test_chapter_denominators_do_not_depend_on_success(self):
        from unittest.mock import patch
        from aetheria_m0 import growth_metrics
        data = result(self.lines)
        originals = chapters.payload(self.lines, "", self.lines[-2].seq)["originals"]
        def counts(valid=False, errors=(), done=True):
            with patch.object(growth_metrics, "emit") as emit:
                growth_metrics.batch("chapters", True, True, valid, valid, set(errors),
                                     cohort=chapters.batch_kind(data, originals), consolidated=done)
                r = emit.call_args.kwargs
                return tuple(r[k] for k in ("substantive", "substantive_saved", "skip_expected", "skipped", "unclassified"))
        self.assertEqual(counts(True), (1, 1, 0, 0, 0))
        self.assertEqual(counts(errors=["evidence"]), (1, 0, 0, 0, 0))
        data["groups"][0]["points"][-1]["layer"] = "boundary"
        self.assertEqual(counts(errors=["boundary", "empty"]), (0, 0, 1, 1, 0))
        data.update(groups=[], evidence=[], proposals=[])
        self.assertEqual(counts(errors=["empty"]), (0, 0, 1, 1, 0))
        self.assertEqual(counts(errors=["stale_id"]), (0, 0, 1, 0, 0))
        self.assertEqual(counts(done=False), (0, 0, 1, 0, 0))
        data.update(evidence=[99])
        self.assertEqual(counts(errors=["stale_id"]), (0, 0, 0, 0, 1))

    async def test_immediate_hide_rebuild_and_rollback(self):
        self.save(self.lines)
        candidate, = self.persona.candidates_page(self.char, None, 10, pending_only=False)["items"]
        self.assertFalse(self.persona.get(self.char)["fields"])
        self.assertEqual(candidate["status"], "accepted")
        snap = await self.ask()
        self.assertIn("archive", snap.document["companionship"])
        self.assertIn("先听环境声", str(snap.document["companionship"]["state"]))
        unrelated = await self.ask(replace(self.request, user_input="水彩画要留边吗？"))
        self.assertNotIn("先听环境声", str(unrelated.document))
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
        data = json.loads(chapters.latest(self.db, self.pair)["reason"])
        self.assertEqual(len(data["groups"][0]["points"]), 3)
        self.assertNotIn(self.lines[0].source, str(data))
        self.control("rollback", target_version=1)
        self.control("rollback", target_version=2)
        self.assertFalse(self.persona.get(self.char)["fields"])
        self.save(self.lines[1:])
        self.assertNotIn(self.lines[0].text, str((await self.ask()).document))
        self.assertNotIn(self.lines[0].source, chapters.latest(self.db, self.pair)["reason"])

    async def test_card_forget_keeps_independent_nodes(self):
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
        data = json.loads(chapters.latest(self.db, self.pair)["reason"])
        self.assertEqual(len(data["groups"][0]["points"]), 4)
        self.assertNotIn(event, str(data))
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
        self.assertFalse(proposal)
        from datetime import date, timedelta
        sample = [replace(lines[0], seq=i, day=(date.today()-timedelta(days=90-i)).isoformat()) for i in range(91)]
        cursor, seen = -1, []
        while selected := chapters.inputs(sample, -1, self.now, cursor=cursor):
            self.assertLessEqual(len(selected), 40)
            seen.extend(r for r in selected if r.seq > cursor)
            cursor = selected[-1].seq
        self.assertEqual(seen, sample)

    async def test_scene_bound_choice_does_not_return_via_another_context_block(self):
        scope = scopes_card(self.store, self.char)
        text = "摄影册我改成满版连排了。"
        event = self.add(scope, self.open_scope(scope), text)
        self.open_scope(self.scope)
        line = next(r for r in continuity.sources(self.store, self.request,
                    continuity.grant(self.store, self.request)) if r.source == event)
        raw = dict(schema=chapters.SCHEMA, evidence=[1], proposals=[], signals=[], groups=[
            dict(topic="摄影册", kind="chapter", interpretation=None, points=[
                dict(id=1, layer="feeling", quote="改成满版连排了")])])
        with self.db:
            chapters.save(self.persona, self.pair, 1, [line], chapters.parse(json.dumps(raw), [line]),
                          self.now, new_id())
            ledger.apply(self.persona, self.pair, 1, [line], [line],
                         dict(positive=False, mood="neutral", summary=text, corrections=[]), self.now)
        from aetheria_m0.evolution_projection import project
        other = replace(self.request, user_input="水彩画怎么留边？")
        blocked = set()
        project(self.store, other, self.now, True, off_scene=blocked)
        self.assertEqual(blocked, {event})
        self.assertIn("摄影册", str((await self.ask(other)).document["companionship"]["recent"]))
        self.assertNotIn("满版连排", str((await self.ask(other)).document))
        related = replace(self.request, user_input="摄影册用的哪种排法？")
        self.assertIn("满版连排", str((await self.ask(related)).document))

    def test_generated_title_cannot_supply_an_unwitnessed_opening(self):
        line = self.lines[0]
        group, _ = chapters.group(dict(kind="chapter", topic="录音评选结果", interpretation=None,
                                       points=[dict(id=1, layer="fact", quote=line.text)]), self.lines)
        with self.db:
            chapters.save(self.persona, self.pair, 1, [line], ([group], []), self.now, new_id())
        topics = {}
        chapters.project(self.db, self.pair, "下午好", lambda _: True, {}, set(), topics=topics)
        self.assertEqual(topics, {line.source: "录音"})

    def test_question_cannot_supply_a_title_point_or_proposal(self):
        lines = [replace(self.lines[0], text="帮我捋一下早餐变化"),
                 replace(self.lines[1], text="早餐换成了粥。之前呢？")]
        data = result(lines)
        data["evidence"] = [2]
        g = data["groups"][0]
        g.update(topic="早餐")
        g["points"][1].update(layer="fact", quote="早餐换成了粥")
        groups, proposal = chapters.parse(json.dumps(data), lines)
        self.assertEqual([p["source"] for p in groups[0]["points"]], [lines[1].source])
        self.assertEqual(groups[0]["anchor"], lines[1].source)
        self.assertNotIn("inference", groups[0])
        self.assertFalse(proposal)
        g["points"].pop()
        self.assertEqual(chapters.parse(json.dumps(data), lines), ([], []))
        for data["evidence"] in ([True], [3], [1, 1], None):
            with self.assertRaises(ValueError):
                chapters.parse(json.dumps(data), lines)

    def test_title_overlap_and_scoped_dated_original(self):
        from aetheria_m0 import evolution_projection
        for text in ("江岸画册在剧场亮相。", "江岸木刻前天在车站亮相。大家很高兴。",
                     "我这几个月的茶点换过吗？", "茶点改成了山楂糕，这几个月一直如此。"):
            scope = scopes_card(self.store, self.char)
            self.add(scope, self.open_scope(scope), text)
        self.open_scope(self.scope)
        grant = continuity.grant(self.store, self.request)
        lines = list(reversed(list(continuity.sources(self.store, self.request, grant))[:4]))
        groups = []
        for i, title in enumerate(("江岸画册", "江岸木刻", "茶点", "山楂糕")):
            point = dict(id=i+1, layer="fact", quote=lines[i].text)
            if i == 1:
                point.update(quote="大家很高兴", time=dict(quote="前天", days=-2))
            groups.append(dict(kind="chapter", topic=title, points=[point], interpretation=None))
        raw = json.dumps(dict(schema=chapters.SCHEMA, evidence=[1, 2, 4], groups=groups, proposals=[], signals=[]))
        with self.db:
            chapters.save(self.persona, self.pair, 1, lines, chapters.parse(raw, lines), self.now, new_id())
        req = replace(self.request, user_input="这几个月的江岸作品各在哪儿亮相？")
        projected, proof = evolution_projection.project(self.store, req, self.now, False)
        self.assertEqual({g["topic"] for g in projected["archive"]}, {"江岸画册", "江岸木刻"})
        stored = json.loads(chapters.latest(self.db, self.pair)["reason"])
        self.assertEqual(len(stored["groups"]), 3)
        self.assertNotIn(lines[2].source, str(stored))
        self.assertIn("车站", str(projected))
        self.assertNotIn("车站", str(proof))
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?",
                            (lines[1].conversation,))
        self.assertFalse(evolution_projection.live(self.store, self.scope, proof, self.now))
        self.assertNotIn("车站", str(evolution_projection.project(self.store, req, self.now, False)))

    def test_keep_quote_when_event_original_is_shared_or_too_long(self):
        point = dict(text="展览", source="x", event_date="2026-11-01")
        for original, n in (("展览和音乐会", 2), ("展览" * 31, 1), ("完全不同", 1)):
            self.assertEqual(chapters.excerpt(point, {"x": original}, {"x": n}), "展览")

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
        self.assertIn("互动7天", str(project(self.store, self.request, self.now, True)[0]["state"]))
        self.assertIsNone(care.active(self.db, self.scope, self.now))
        self.assertEqual(changes, self.db.total_changes)

    async def test_surgical_forget_shared_scan_warmth_and_rollback(self):
        from m0.tests.test_memory import source
        from aetheria_m0.assisted_memory import hash_text
        from aetheria_m0.evolution_projection import project
        scope = scopes_card(self.store, self.char)
        sid = self.open_scope(scope)
        text = "我喜欢红茶"
        event = source(self.store, scope, new_id(), text)
        memory = self.store.memory
        cid = memory.extract(self.char, event)["candidate_id"]
        with self.db:
            self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, sid, sid, hash_text(text), self.now+60000))
        for i in range(4):
            scope = scopes_card(self.store, self.char)
            self.add(scope, self.open_scope(scope), f"早餐改喝无糖豆浆，第{i}天。")
        self.open_scope(self.scope)
        originals = tuple(reversed(tuple(continuity.sources(
            self.store, self.request, continuity.grant(self.store, self.request)))))
        lines = self.lines + originals[4:]
        self.assertEqual(lines[4].source, event)
        raw = result(self.lines)
        raw["evidence"].extend([5, 6])
        raw["groups"].append(dict(kind="preference", topic="早餐", interpretation=None, points=[
            dict(id=i, layer="fact", quote=lines[i-1].text) for i in (5, 6)]))
        for point in raw["groups"][0]["points"]:
            point["layer"] = "resonance"
        with self.db:
            chapters.save(self.persona, self.pair, 1, lines, chapters.parse(json.dumps(raw), lines),
                          self.now, new_id())
            for i, r in enumerate(lines):
                line = replace(r, day=f"2026-11-{i+1:02}")
                ledger.apply(self.persona, self.pair, 1, lines, [line],
                             dict(positive=True, mood="joy", summary=text, corrections=[]), self.now)
        candidate, = self.persona.candidates_page(self.char, None, 10, pending_only=False)["items"]
        self.assertEqual(candidate["status"], "accepted")
        before = project(self.store, self.request, self.now, True)[0]
        self.assertIn(text, str(before))
        mid = memory.review(self.char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        memory.review(self.char, mid, new_id(), dict(action="forget", expected_version=1))
        with self.db:
            ledger.retire_invalid(self.db, self.now)
        for version in (None, 1, 2):
            if version:
                self.control("rollback", target_version=version)
            after = project(self.store, self.request, self.now, True)[0]
            self.assertNotIn(text, str(after))
            self.assertIn("无糖豆浆", str(after))
            if version == 1:
                # Rolling back the trait also withdraws its three support
                # turns. The independently witnessed breakfast must survive.
                self.assertNotIn("先听环境声", str(after))
                self.assertIn("互动5天", str(after["state"]))
            else:
                self.assertEqual(before["archive"][0], after["archive"][0])
                self.assertIn("互动8天", str(after["state"]))
        self.assertIn("互动9天", str(before["state"]))
        for row in self.db.execute("SELECT reason FROM evolution_candidates"):
            self.assertNotIn(event, row[0])
            self.assertNotIn(text, str(json.loads(row[0])))

    async def test_soften_deduplicates_and_invalidates_inflight_projection(self):
        from aetheria_m0.evolution_projection import live, project
        self.save(self.lines)
        candidate, = self.persona.candidates_page(self.char, None, 10, pending_only=False)["items"]
        self.assertEqual(candidate["status"], "accepted")
        ids = [candidate["id"]]
        def feedback(events):
            with self.db:
                chapters.soften(self.persona, self.pair, ids, self.lines, events, self.now)
            return project(self.store, self.request, self.now, True)
        for events in ([], [(3, 1, "contrary")], [(3, 1, "contrary")], [(4, 1, "reaffirm")],
                       [(3, 1, "contrary")]):
            prompt, receipt = feedback(events)
            self.assertIn("先听环境声", str(prompt["state"]))
        self.assertNotIn("先听环境声", str((feedback([(4, 1, "contrary")]) or [{}])[0].get("state")))
        self.assertFalse(live(self.store, self.scope, receipt, self.now))
        self.assertIn("淡出", self.persona.inspect(self.char, ids[0])["reason"])
        self.control("rollback", target_version=1)
        self.control("rollback", target_version=2)
        self.assertNotIn("先听环境声", str((feedback([]) or [{}])[0].get("state")))

    def test_dual_dates(self):
        for literal, anchor, expected in (("昨晚", dict(days=-1), "2026-11-01"),
                                          ("前天", dict(days=-2), "2026-10-31"),
                                          ("上周五", dict(weeks=-1, weekday=5), "2026-10-30")):
            line = replace(self.lines[0], day="2026-11-02", text=literal+"录音结束")
            data = dict(kind="chapter", topic="录音", interpretation=None, points=[
                dict(id=1, layer="fact", quote=line.text, time=dict(quote=literal, **anchor))])
            point = chapters.group(data, [line])[0]["points"][0]
            self.assertEqual((point["spoken_date"], point["event_date"]), (line.day, expected))
            data["points"][0]["time"]["quote"] = "无依据"
            with self.assertRaises(ValueError):
                chapters.group(data, [line])

    async def test_semantic_chapter_outranks_incidental_words(self):
        import os
        from aetheria_m0.natural_recall import pairs
        from aetheria_m0.hybrid_recall import Recall
        root = os.getenv("AETHERIA_MEMORY_ONNX_DIR")
        if not root:
            self.skipTest("requires offline weights")
        self.engine = Recall(root)
        self.addCleanup(self.engine.close)
        rows = [("西郊", "我在西郊给电动车充电。"), ("画笔", "去哪里买画笔我还没想好。"),
                ("木刻", "木刻用梨木。"), ("地铁", "下雨就坐地铁。")]
        for _, text in rows:
            scope = scopes_card(self.store, self.char)
            self.add(scope, self.open_scope(scope), text)
        self.open_scope(self.scope)
        grant = continuity.grant(self.store, self.request)
        lines = list(reversed(list(continuity.sources(self.store, self.request, grant))[:4]))
        groups = [chapters.group(dict(kind="chapter", topic=topic, interpretation=None,
                  points=[dict(id=i, layer="fact", quote=text)]), lines)[0]
                  for i, (topic, text) in enumerate(rows, 1)]
        with self.db:
            chapters.save(self.persona, self.pair, 1, lines, (groups, None), self.now, new_id())
        query = "没电的汽车该去哪里补充能量？"
        self.assertFalse(pairs(query) & pairs(rows[0][1]))
        self.request = replace(self.request, user_input=query)
        self.engine.preheat()
        self.engine.activate(self.store, self.request)
        await self.engine.episodes.task
        archive = (await self.ask()).document["companionship"]["archive"]
        self.assertEqual(archive[0]["topic"], "西郊")
        self.assertGreaterEqual(len(archive), 2)
