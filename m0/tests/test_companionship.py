"""M6-B acceptance using ordinary eligible conversations and the real Persona ledger."""
from contextlib import closing
from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0 import (chapters, continuity, emotion, evolution_contract as contract,
                         evolution_ledger as ledger, evolution_projection as projection,
                         persona_entries as entries, relationship)
from aetheria_m0.identity import new_id, Rejected
from aetheria_m0.store import Store
from m0.tests import test_chapters, test_evolution
from m0.tests.test_memory import scopes_card, source

DOWN = Path(ledger.__file__).with_name("rollback") / "030.sql"


class Entries(unittest.IsolatedAsyncioTestCase):
    setUp = test_chapters.Archive.setUp
    open_scope = test_chapters.Archive.open_scope
    add = test_chapters.Archive.add
    control = test_chapters.Archive.control
    ask = test_chapters.Archive.ask

    def grow(self, activity, field="interest", value=None, dates=(1, 8, 15)):
        for i in dates:
            scope = scopes_card(self.store, self.char)
            self.add(scope, self.open_scope(scope), f"第{i}次一起做{activity}，我采用了你喜欢的做法。")
        self.open_scope(self.scope)
        lines = tuple(replace(r, day=f"2026-11-{day:02}") for day, r in zip(
            dates, reversed(list(continuity.sources(self.store, self.request,
                                                   continuity.grant(self.store, self.request)))[:3])))
        raw = test_chapters.result(lines)
        raw["groups"][0]["topic"] = activity
        raw["proposals"][0].update(field=field, value=value or f"喜欢和你一起琢磨{activity}的细节" * 6,
                               scene=activity, title=activity, domain=activity, verified=True, anchor="共同探索")
        for point in raw["groups"][0]["points"]:
            point["quote"] = lines[point["id"]-1].text
            point["layer"] = "observation"
        with self.db:
            chapters.save(self.persona, self.pair, 1, lines, chapters.parse(json.dumps(raw), lines),
                          self.now, new_id())
        return lines

    def rules(self):
        return {r["title"]: r for r in entries.items(self.persona, self.pair, 1)}

    def surface(self, scene, domain, direction, target="对话"):
        proposal = test_evolution.answer(scene=scene, domain=domain, target=target, value=direction)
        p = contract.parse(json.dumps(proposal), "reflect", len(self.lines))["proposal"]
        with self.db:
            return ledger.propose(self.persona, self.pair, 1, self.lines, self.lines[:1],
                                  dict(binding=self.lines[0].binding, profile=1), p, self.now)

    def tone(self, query, **kw):
        result = projection.project(self.store, replace(self.request, user_input=query), self.now, True, **kw)
        return str(result[0]["state"]) if result else ""

    def test_same_binding_renewal_and_metrics(self):
        from contextlib import redirect_stderr
        import io
        from aetheria_m0 import care, growth_metrics
        from aetheria_m0.memory import digest
        old = chapters.legacy
        binding = self.lines[0].binding
        proof = digest([old.SCHEMA, old.INSTRUCTION, old.REFLECTION, binding, ledger.MODEL, chapters.THINKING])
        with self.db:
            care.write(self.db, self.scope, "chapters", approval=proof, after=37)
        self.assertIsNone(chapters.consent(self.db, self.scope, binding))
        self.assertEqual(chapters.reviewed_cut(self.db, self.scope, binding), 37)
        self.assertIsNone(chapters.reviewed_cut(self.db, self.scope, "different"))
        stream = io.StringIO()
        with redirect_stderr(stream):
            growth_metrics.batch("chapters", True, True, False, False, {"stale_id", "非白名单文本"})
            self.tone("未公开的用户输入")
        self.assertNotIn("非白名单", stream.getvalue())
        self.assertNotIn("用户输入", stream.getvalue())
        self.assertIn("stale_id", stream.getvalue())

    def test_session_thread_and_checked_close(self):
        from aetheria_m0 import reply_status
        prev = scopes_card(self.store, self.char)
        sid = self.open_scope(prev)
        topic = "海报用什么配色"
        self.add(prev, sid, "开场白" * 20 + topic + "？")
        self.add(prev, sid, "晚安")
        self.open_scope(self.scope)
        notes = list(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))[:2]
        with self.db:
            for r in notes:
                ledger.apply(self.persona, self.pair, 1, notes, [r],
                             dict(positive=False, mood="neutral", summary=topic, corrections=[]), self.now)
            cid, _, data = next(d for d in ledger.observations(self.db, self.pair) if d[2]["source"] == notes[1].source)
            self.assertIn(topic, data["summary"])
            raw = json.dumps(dict(schema="reply_status_v1", topic=topic, addressed=True))
            data.update(summary=reply_status.summary(notes[1].text, "neutral", raw), responded_checked=True)
            self.db.execute("UPDATE evolution_candidates SET reason=? WHERE id=?", (json.dumps(data), cid))
        payload, ref = projection.project(self.store, self.request, self.now, True)
        self.assertEqual(len(payload["recent"]), 1)
        summary = payload["recent"][0]["summary"]
        self.assertIn(topic, summary)
        self.assertIn("栖光已回应", summary)
        self.assertIn("晚安", summary)
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?", (prev[2],))
            ledger.retire_invalid(self.db, self.now)
        self.assertFalse(projection.live(self.store, self.scope, ref, self.now))
        self.assertIsNone(projection.project(self.store, self.request, self.now, True))

    def test_remote_day_rollback_invalidates_totals(self):
        from datetime import date, timedelta
        rows = []
        for i in range(12):
            prev = scopes_card(self.store, self.char)
            self.add(prev, self.open_scope(prev), f"第{i}次一起画画。")
        self.open_scope(self.scope)
        rows = list(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))[:12]
        with self.db:
            for i, r in enumerate(rows):
                row = replace(r, day=(date.today()-timedelta(days=i)).isoformat())
                ledger.apply(self.persona, self.pair, 1, [row], [row],
                             dict(positive=False, mood="neutral", summary="画画", corrections=[]), self.now)
        payload, ref = projection.project(self.store, self.request, self.now, True)
        self.assertIn("互动12天", str(payload))
        self.assertNotIn(rows[-1].source, str(ref))
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?", (rows[-1].conversation,))
            ledger.retire_invalid(self.db, self.now)
        self.assertFalse(projection.live(self.store, self.scope, ref, self.now))
        self.assertIn("互动11天", self.tone("绘画"))

    def test_legacy_and_distinct_entries(self):
        self.control("edit", field_id="interest", value=dict(scene="旅行", value="徒步"))
        self.grow("摄影")
        self.grow("徒步")
        self.assertEqual(set(self.rules()), {"摄影"})
        self.assertEqual(self.persona.get(self.char)["fields"]["interest"]["value"], "徒步")
        self.assertTrue(self.surface("通勤", "上下班搭乘地铁公交", "brief"))
        self.assertIsNone(self.surface("坐地铁", "交通地铁通勤", "detail"))

    def test_scoped_boundary_and_empty_anchor(self):
        rows = self.lines + tuple(replace(r, source=new_id(), text=r.text.replace("录音", "摄影"))
                                  for r in self.lines)
        raw = test_chapters.result(self.lines)
        raw["evidence"].extend(range(5, 9))
        raw["groups"][0]["points"][-1]["layer"] = "boundary"
        raw["groups"].append(dict(topic="摄影", kind="chapter", interpretation=None, points=[
            dict(id=i, quote=rows[i-1].text, layer="observation") for i in range(5, 9)]))
        other = dict(raw["proposals"][0], title="摄影", scene="摄影", domain="摄影", support=[5, 6, 7])
        raw["proposals"].extend([other, dict(other, scene="烹饪")])
        issues = set()
        self.assertEqual(chapters.parse(json.dumps(raw), rows, issues=issues)[1], [other])
        self.assertEqual(issues, {"boundary", "scene_unanchored"})

    def test_parallel_deep_confirmation_guard_and_rollback(self):
        self.grow("摄影")
        self.grow("木刻")
        self.grow("速写", dates=(1, 8, 14))
        self.assertEqual(set(self.rules()), {"摄影", "木刻"})
        self.assertGreater(len(self.rules()["摄影"]["pair"]["value"]), 40)
        self.assertNotIn("木刻", self.tone("摄影"))
        self.assertIn("摄影", self.tone("摄影"))
        self.grow("协作", "core_trait", "保持独立判断")
        self.assertNotIn("协作", self.rules())
        candidate, = self.persona.candidates_page(self.char, None, 10)["items"]
        self.control("accept", candidate_id=candidate["id"], expected_candidate_version=1)
        key = self.rules()["木刻"]["id"]
        self.control("lock", entry_id=key, locked=True)
        with self.assertRaisesRegex(Rejected, "field_locked"):
            self.control("rollback", entry_id=key)
        self.control("lock", entry_id=key, locked=False)
        self.control("edit", entry_id=key, value=dict(scene="木刻", value="沿着木纹分层试刻"))
        self.assertIn("分层试刻", self.tone("木刻"))
        self.control("rollback", entry_id=key)
        self.assertNotIn("分层试刻", self.tone("木刻"))
        self.control("rollback", entry_id=self.rules()["摄影"]["id"])
        self.assertNotIn("摄影", self.tone("摄影"))
        self.assertIn("木刻", self.tone("木刻"))
        self.assertIn("独立判断", self.tone("木刻"))

    def test_withdraw_one_and_keep_profile(self):
        self.grow("摄影")
        lines = self.grow("木刻")
        original = self.persona.identity.get(self.char)
        with self.db:
            chapters.soften(self.persona, self.pair, [self.rules()["木刻"]["candidate_id"]],
                            lines, [(1, 1, "boundary")], self.now)
        self.assertTrue(self.rules()["木刻"]["locked"])
        self.assertNotIn("木刻", self.tone("木刻"))
        self.assertIn("摄影", self.tone("摄影"))
        self.assertEqual(original, self.persona.identity.get(self.char))

    def test_replayed_withdrawal_after_slot_renumbering(self):
        self.grow("摄影", field="habit")
        lines = self.grow("木刻", field="habit")
        photo, wood = (self.rules()[name] for name in ("摄影", "木刻"))
        with self.db:
            ledger.brake(self.persona, self.pair, 1, [(wood["id"], False)], lines[0])
            # The same slot now resolves to the only surviving habit.
            self.assertEqual(ledger.learned(self.persona, self.pair, 1)[0]["id"], photo["id"])
            ledger.brake(self.persona, self.pair, 1, [(photo["id"], True)], lines[0])
            chapters.soften(self.persona, self.pair, [photo["candidate_id"]], lines,
                            [(1, 1, "boundary")], self.now)
        self.assertEqual(self.rules()["摄影"]["state"], "active")
        self.assertFalse(ledger.locked(self.persona, self.pair, "habit"))
        self.assertEqual(self.rules()["木刻"]["state"], "withdrawn")
        with self.db:
            ledger.brake(self.persona, self.pair, 1, [(photo["id"], False)], lines[1])
        self.assertEqual(self.rules()["摄影"]["state"], "withdrawn")

    async def test_withdrawn_witness_and_refusal_are_not_opening_material(self):
        self.grow("摄影", field="habit")
        self.grow("木刻", field="habit")
        other = scopes_card(self.store, self.char)
        self.add(other, self.open_scope(other), "木刻别再先试印了，摄影照旧。")
        self.open_scope(self.scope)
        line = next(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))
        with self.db:
            ledger.brake(self.persona, self.pair, 1, [(self.rules()["木刻"]["id"], False)], line)
            ledger.apply(self.persona, self.pair, 1, [line], [line],
                         dict(positive=False, mood="neutral", summary=line.text, corrections=[]), self.now)
        for text in ("摄影展明天出结果", "木刻想换种画法"):
            doc = (await self.ask(replace(self.request, user_input=text))).document
            self.assertNotIn("试印", str(doc))
            self.assertNotIn("做木刻", str(doc))
        self.assertIn("摄影", self.tone("摄影"))
        self.assertEqual(self.rules()["木刻"]["state"], "withdrawn")

    async def test_unpromoted_withdrawal_survives_retirement_and_spares_unrelated_turns(self):
        from aetheria_m0 import projection_gate
        for text in ("咱们做陶器先揉泥再拉坯。", "旅行前带好地图。", "陶器还是先揉泥再拉坯。",
                     "先揉泥再拉坯这个习惯不要了。"):
            scope = scopes_card(self.store, self.char)
            self.add(scope, self.open_scope(scope), text)
        self.open_scope(self.scope)
        lines = list(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))[:4]
        stop, recent, trip, early = lines
        signal = dict(cooperate=False, humor=0, code="", event="none", boundary=stop.text, quote="",
                      rule=dict(duration="persistent", anchor="不要了", axis="topic", topic="先揉泥再拉坯"),
                      valence=0, arousal=.3, confidence=.9)
        with self.db:
            ledger.apply(self.persona, self.pair, 1, lines, [stop],
                         dict(positive=False, summary=stop.text, mood="neutral", signals=signal,
                              corrections=[]), self.now)
            ledger.retire_invalid(self.db, self.now)
        self.assertEqual(projection_gate.denied(self.db, self.pair), {early.source, recent.source, stop.source})
        self.assertTrue(continuity.valid(self.store, self.scope, 1, [trip.ref()], self.now))
        self.assertNotIn("揉泥", str((await self.ask(replace(self.request, user_input="陶器"))).document))
        for result, in self.db.execute("SELECT result FROM proactive_receipts"):
            self.assertNotIn("揉泥", result)

    def test_dated_opening_preserves_subject_when_status_has_only_the_request(self):
        scope = scopes_card(self.store, self.char)
        sid = self.open_scope(scope)
        text = "星潮摄影展明天下午公布入围名单。今晚陪我待会儿。"
        self.add(scope, sid, text)
        self.add(scope, sid, "晚安")
        self.open_scope(self.scope)
        close, topic = list(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))[:2]
        group, _ = chapters.group(dict(kind="chapter", topic="摄影", interpretation=None, points=[
            dict(id=1, layer="feeling", quote=text, time=dict(quote="明天下午", days=1))]), [topic])
        with self.db:
            chapters.save(self.persona, self.pair, 1, [topic], ([group], []), self.now, new_id())
            for line in (topic, close):
                ledger.apply(self.persona, self.pair, 1, [line], [line],
                             dict(positive=False, mood="warm", summary=line.text, corrections=[]), self.now)
            cid, _, data = next(d for d in ledger.observations(self.db, self.pair) if d[2]["source"] == topic.source)
            data.update(summary="聊到“今晚陪我待会儿”。栖光已回应。", addressed=True, responded_checked=True)
            self.db.execute("UPDATE evolution_candidates SET reason=? WHERE id=?", (json.dumps(data), cid))
        request = replace(self.request, user_input="下午好")
        opening = projection.project(self.store, request, self.now, True)[0]["recent"][0]["summary"]
        self.assertIn("星潮摄影展明天下午公布入围名单", opening)
        self.assertIn("栖光已回应", opening)
        self.assertIn("晚安", opening)

    def test_open_signal_extends_a_witnessed_subject_without_date_metadata(self):
        scope = scopes_card(self.store, self.char)
        sid = self.open_scope(scope)
        text = "新作投给星潮摄影展。星潮摄影展明天下午公布入围名单。"
        self.add(scope, sid, text)
        self.open_scope(self.scope)
        topic = next(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))
        group, _ = chapters.group(dict(kind="chapter", topic="星潮摄影展", interpretation=None, points=[
            dict(id=1, layer="fact", quote="新作投给星潮摄影展"),
            dict(id=1, layer="feeling", quote="星潮摄影展明天下午公布入围名单")]), [topic])
        with self.db:
            chapters.save(self.persona, self.pair, 1, [topic], ([group], []), self.now, new_id())
            ledger.apply(self.persona, self.pair, 1, [topic], [topic],
                         dict(positive=False, mood="warm", summary=text, corrections=[]), self.now)
            cid, _, data = next(d for d in ledger.observations(self.db, self.pair) if d[2]["source"] == topic.source)
            data.update(signals=dict(event="open", quote="星潮摄影展明天下午公布入围名单"),
                        addressed=True, responded_checked=True)
            self.db.execute("UPDATE evolution_candidates SET reason=? WHERE id=?", (json.dumps(data), cid))
        request = replace(self.request, user_input="下午好")
        opening = projection.project(self.store, request, self.now, True)[0]["recent"][0]["summary"]
        self.assertIn("星潮摄影展明天下午公布入围名单", opening)
        self.assertIn("栖光已回应", opening)

    async def test_lock_invalidates_prepared_pair_counters_and_receipt_without_erasing_controls(self):
        from aetheria_m0 import projection_gate, experience_window
        rows = self.grow("木刻", field="habit")
        with self.db:
            for r in rows:
                ledger.apply(self.persona, self.pair, 1, [r], [r],
                             dict(positive=False, mood="joy", summary=r.text, corrections=[]), self.now)
        key = self.rules()["木刻"]["id"]
        request = replace(self.request, user_input="聊木刻")
        doc, receipt = projection.project(self.store, request, self.now, True)
        self.assertIn("木刻", str(doc))
        self.assertTrue(projection.live(self.store, self.scope, receipt, self.now))
        self.control("lock", entry_id=key, locked=True)
        blocked = projection_gate.denied(self.db, self.scope)
        self.assertEqual(blocked, {r.source for r in rows})
        self.assertFalse(projection.live(self.store, self.scope, receipt, self.now))
        self.assertFalse(continuity.valid(self.store, self.scope, 1, [rows[0].ref()], self.now))
        self.assertNotIn("木刻", str((await self.ask(request)).document))
        self.assertFalse(experience_window.window(self.store, self.pair, ledger.active(self.db, self.pair), self.now).dates)
        for sources in ({"care_sources": [rows[1].ref()]},
                        {"included_refs": {"memory": [{"evidence": [{"source_event_id": rows[1].source}]}]}},
                        {"included_refs": {"conversation": [{"experience_refs": [rows[2].source]}]}}):
            self.assertFalse(projection_gate.live(blocked, sources))
        self.control("lock", entry_id=key, locked=False)
        self.assertIn("木刻", self.tone("木刻"))

    def test_shared_witness_cannot_bypass_lock_in_another_entry(self):
        self.surface("通勤", "上下班搭乘地铁公交", "brief")
        self.surface("方案讨论", "方案讨论", "detail")
        self.control("lock", entry_id=self.rules()["通勤"]["id"], locked=True)
        self.assertNotIn("多解释", self.tone("方案讨论"))

    def test_local_and_global_brakes(self):
        # Independent habits must use independent witnesses. A shared witness
        # is tested separately above and cannot serve as a second read path.
        first, second = self.lines[:2], self.lines[2:]
        self.lines = first
        self.surface("通勤", "上下班搭乘地铁公交", "brief")
        self.lines = second
        self.surface("方案讨论", "方案讨论", "detail")
        self.lines = first
        self.assertIn("多解释", self.tone("方案讨论"))
        key = self.rules()["通勤"]["id"]
        with self.db:
            ledger.brake(self.persona, self.pair, 1, [(key, False)], self.lines[0])
        self.assertFalse(self.tone("通勤"))
        self.assertIn("多解释", self.tone("方案讨论"))
        self.assertFalse(ledger.locked(self.persona, self.pair, "expression_style"))
        self.control("pause", paused=True)
        self.assertFalse(self.tone("方案讨论"))
        self.control("pause", paused=False)
        with self.db:
            ledger.brake(self.persona, self.pair, 1, [(self.rules()["方案讨论"]["id"], True)], self.lines[1])
        self.assertTrue(ledger.locked(self.persona, self.pair, "expression_style"))
        self.assertFalse(self.tone("方案讨论"))
        self.assertIsNone(self.surface("写作", "写作", "brief"))

    @unittest.skipUnless(os.environ.get("AETHERIA_MEMORY_ONNX_DIR"), "local ONNX weights")
    async def test_encoder_and_activity_isolation(self):
        from aetheria_m0.hybrid_recall import Recall
        self.surface("通勤", "上下班搭乘地铁公交", "brief")
        self.surface("水彩画", "水彩绘画颜料晕染", "gentle")
        self.engine.close()
        self.engine = Recall(Path(os.environ["AETHERIA_MEMORY_ONNX_DIR"]))
        self.addCleanup(self.engine.close)
        from aetheria_m0.memory_embedding import Encoder
        self.engine.worker.encoder = Encoder(os.environ["AETHERIA_MEMORY_ONNX_DIR"])
        from types import SimpleNamespace
        from aetheria_m0.evolution_worker import Worker
        worker = Worker(SimpleNamespace(core=SimpleNamespace(store=self.store, hybrid_recall=self.engine)))
        alt = dict(field="expression_style", scene="坐地铁", target="对话")
        self.assertTrue(await worker.duplicate(alt, self.pair, 1))
        self.assertFalse(await worker.duplicate(dict(alt, target="剧本"), self.pair, 1))
        result = await self.ask(replace(self.request, user_input="早高峰坐地铁"))
        self.assertIn("精简", str(result.document["companionship"]["state"]))
        result = await self.ask(replace(self.request, user_input="摄影册排版留白"))
        self.assertNotIn("柔和", str(result.document))
        self.assertNotIn("精简", str(result.document))

    def test_same_scene_distinct_targets(self):
        self.surface("讨论", "合作讨论", "brief", "预算")
        self.surface("讨论", "合作讨论", "detail", "剧本")
        self.assertIn("精简", self.tone("讨论预算"))
        self.assertNotIn("多解释", self.tone("讨论预算"))
        self.assertIn("多解释", self.tone("讨论剧本"))
        self.assertNotIn("精简", self.tone("讨论剧本"))
        self.assertFalse(self.tone("讨论"))

    def test_incremental_verified_witnesses_only(self):
        data = test_chapters.result(self.lines)
        data["evidence"] = [3, 4]
        previous = dict(binding=self.lines[0].binding, cursor=self.lines[1].seq,
                        refs=[r.ref() for r in self.lines[:2]],
                        groups=[dict(kind="chapter", points=[dict(source=r.source, layer="observation")
                                                            for r in self.lines[:2]])])
        prior = chapters.prior_layers(previous, self.lines)
        self.assertTrue(chapters.parse(json.dumps(data), self.lines, prior)[1])
        previous["refs"][0]["hash"] = "stale"
        prior = chapters.prior_layers(previous, self.lines)
        self.assertFalse(chapters.parse(json.dumps(data), self.lines, prior)[1])

    def test_conflict_only_removes_one_node(self):
        test_chapters.Archive.save(self, self.lines)
        payload, receipt = projection.project(self.store, self.request, self.now, True, conflicts=("第2次",))
        self.assertEqual(len(payload["archive"][0]["points"]), 3)
        self.assertNotIn("第2次", str(payload))
        self.assertNotIn(self.lines[2].source, str(receipt))

    def test_single_forget_erases_all_derivatives_before_v29(self):
        scope = scopes_card(self.store, self.char)
        sid = self.open_scope(scope)
        text = "我喜欢红茶"
        event = source(self.store, scope, new_id(), text)
        memory = self.store.memory
        cid = memory.extract(self.char, event)["candidate_id"]
        with self.db:
            self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                            (event, sid, sid, continuity.checksum(text), self.now+60000))
        self.open_scope(self.scope)
        first = next(continuity.sources(self.store, self.request, continuity.grant(self.store, self.request)))
        lines = (first, *self.lines)
        answer = test_evolution.answer()
        answer.update(signals=dict(cooperate=True, humor=1, code="红茶", boundary="", event="open",
                                   valence=-.8, arousal=.8, confidence=1, quote=text))
        with self.db:
            ledger.apply(self.persona, self.pair, 1, lines, [first], contract.parse(json.dumps(answer), "reflect", 5),
                         self.now)
        self.assertIn("通勤", self.rules())
        obs = [d for _, _, d in ledger.observations(self.db, self.pair)]
        self.assertTrue(all(emotion.layers(obs, obs[0]["at"])))
        self.assertEqual(relationship.profile(obs)["codes"]["红茶"], event)
        mid = memory.review(self.char, cid, new_id(), dict(action="accept", expected_version=1))["memory_id"]
        memory.review(self.char, mid, new_id(), dict(action="forget", expected_version=1))
        with self.db:
            ledger.retire_invalid(self.db, self.now)
        self.assertFalse(self.rules())
        self.assertFalse(list(ledger.observations(self.db, self.pair)))
        self.assertFalse(self.tone("通勤"))
        self.assertEqual(self.db.execute("SELECT value FROM persona_entries").fetchone()[0], "{}")
        self.db.executescript(DOWN.with_name("031.sql").read_text() + DOWN.read_text())
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], 29)
        self.assertFalse(self.persona.values(self.pair, 1, 2))
        self.assertFalse(self.db.execute("SELECT 1 FROM evolution_candidates WHERE reason LIKE ?",
                                         (f"%{event}%",)).fetchone())
        self.store.migrate(30)
        self.assertFalse(self.rules())


class LongArc(unittest.TestCase):
    def test_dates_depth_and_silence(self):
        days = [dict(day=f"2026-11-{i:02}", source=str(i)) for i in range(1, 9)]
        casual = relationship.profile(days)
        deep = relationship.profile([dict(item, signals=dict(cooperate=True, humor=1, code="捞月")) for item in days])
        self.assertEqual(casual["days"], deep["days"])
        self.assertEqual((casual["collaboration"], casual["jokes"]), (0, 0))
        self.assertEqual((deep["collaboration"], deep["jokes"]), (8, 8))
        self.assertNotIn("捞月", str(list(relationship.guidance(deep, proactive=True))))
        days.append(dict(day="2027-01-03", source="latest", signals=dict(boundary="不要开玩笑")))
        state = relationship.profile(days * 2)
        self.assertEqual((state["days"], state["months"]), (9, 2))
        self.assertIn("界限", next(relationship.guidance(state)))

    def test_overnight_and_feedback(self):
        now = int(datetime(2026, 11, 19, 8).timestamp()*1000)
        old = dict(mood="warm", source="a", at=now-36_000_000, signals=dict(
            event="open", valence=-.8, arousal=.8, confidence=1, quote="等待结果"))
        self.assertIn("温和开场", str(list(emotion.guidance([old], now, True))))
        self.assertFalse(list(emotion.guidance([old], now, False)))
        self.assertIsNone(emotion.layers([old], old["at"] + 3*86_400_000)[1])
        feedback = dict(old, mood="joy", at=now, source="b", signals=dict(
            old["signals"], event="closed", valence=.9, quote="解决了"))
        self.assertIsNone(emotion.layers([feedback, old], now)[1])
        self.assertIn("愉快", str(list(emotion.guidance([feedback, old], now, True))))

    def test_afternoon_and_boundaries(self):
        for hour in (15, 21):
            now = int(datetime(2026, 12, 14, hour).timestamp()*1000)
            old = dict(mood="warm", source="x", at=now-86_400_000, signals=dict(
                event="open", valence=-.7, arousal=.5, confidence=.9, quote="等结果"))
            self.assertIn("温和开场", str(list(emotion.guidance([old], now, True))))
            self.assertFalse(list(emotion.guidance([old], now, False)))
            joy = dict(old, at=now, mood="joy", signals=dict(old["signals"], event="none", valence=.8))
            self.assertIsNone(emotion.layers([joy, old], now)[1])
        history = [dict(day=str(i), source=str(i), signals=dict(humor=1)) for i in range(6)]
        temporary = dict(day="7", source="7", at=now, signals=dict(humor=-1))
        self.assertEqual(relationship.profile([temporary, *history], now)["humor"], -1)
        future = now + 7 * 86400000
        self.assertEqual(relationship.profile([temporary, *history], future)["humor"], 1)
        temporary["signals"]["boundary"] = "以后别开玩笑"
        self.assertEqual(relationship.profile([*history, temporary], future)["humor"], -1)

    def test_upgrade_and_offline_down(self):
        from m0.tests.hybrid_recall_benchmark import setup
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "core.sqlite"
            with patch("aetheria_m0.store.VERSION", 29), closing(Store(path)) as old:
                scope = setup(old)
                old.persona.control(scope.character_id, new_id(), dict(action="edit", field_id="interest",
                    value=dict(scene="旅行", value="徒步"), expected_persona_version=1))
                before = list(map(tuple, old.db.execute("SELECT * FROM persona_versions")))
            with closing(Store(path)) as new:
                self.assertEqual(before, list(map(tuple, new.db.execute("SELECT * FROM persona_versions"))))
                self.assertFalse(new.db.execute("PRAGMA foreign_key_check").fetchall())
                with self.assertRaises(sqlite3.IntegrityError):
                    new.db.execute("UPDATE persona_versions SET version=1")
                new.db.rollback()
                new.db.executescript(DOWN.with_name("031.sql").read_text() + DOWN.read_text())
            with patch("aetheria_m0.store.VERSION", 29), closing(Store(path)) as old:
                self.assertEqual(old.persona.get(scope.character_id)["fields"]["interest"]["value"], "徒步")
                self.assertEqual(old.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
