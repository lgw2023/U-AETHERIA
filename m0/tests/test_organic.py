"""Paired evidence, actual v31 grants and source invalidation. No model calls."""
from dataclasses import replace
import json
import unittest

from aetheria_m0 import (care, chapters, continuity, evolution_contract, evolution_ledger as ledger,
                         flash_scope, format_retry, organic, persona_entries as entries, projection_gate)
from aetheria_m0.assisted_memory import hash_text
from aetheria_m0.identity import now_ms, new_id
from aetheria_m0.memory import digest
from m0.tests import test_chapters
from m0.tests.test_memory import scopes_card, source


class Paired(unittest.IsolatedAsyncioTestCase):
    setUp = test_chapters.Archive.setUp
    open_scope = test_chapters.Archive.open_scope
    add = test_chapters.Archive.add
    control = test_chapters.Archive.control
    ask = test_chapters.Archive.ask

    def interaction(self, day, topic, act, why, gap=False, axis=None):
        scope = scopes_card(self.store, self.char)
        sid = self.open_scope(scope)
        text = topic+"你会怎么选？"
        with self.db:
            care.write(self.db, scope, "dialogue", purpose="paired_history_v2",
                       permission=1, binding=digest(self.bound), through=0)
            for i, (prompt, reply) in enumerate(((text, act+"，"+why), ("我去试试看", "好呀"))):
                if i and gap:
                    source(self.store, scope, new_id(), "私密", reply="好")
                event = source(self.store, scope, new_id(), prompt, reply=reply)
                self.db.execute("INSERT INTO memory_inbox VALUES (?,?,?,?,0,0,?,'done',NULL,NULL)",
                                (event, sid, sid, hash_text(prompt), self.now+60000))
        self.open_scope(self.scope)
        grant = continuity.grant(self.store, self.request)
        lines = list(continuity.sources(self.store, self.request, grant, include_current=True, paired=True))
        latest = lines[0]
        prior = organic.adjacent(self.db, lines, latest, 0)
        cue = dict(axis="taste", kind="choice", topic=topic, act=act, why=why, feedback="")
        if gap:
            self.assertIsNone(prior)
            return
        self.assertIsNone(organic.adjacent(self.db, lines, latest, prior.seq))
        prior = replace(prior, day=f"2026-12-{day:02}")
        observed = organic.observe(cue, prior, latest)
        self.assertTrue(observed)
        for patch in (dict(act=latest.text), dict(why=""), dict(kind="praise"),
                      dict(kind="uptake", axis="pace", why=""), dict(axis="preference")):
            self.assertIsNone(organic.observe(dict(cue, **patch), prior, latest))
        if axis:
            observed = organic.observe(dict(cue, axis=axis, kind="uptake", why="", feedback=latest.text),
                                       prior, latest)
            self.assertTrue(observed)
        with self.db:
            ledger.apply(self.persona, self.pair, 1, [latest], [latest],
                         dict(mood="neutral", summary=latest.text, positive=False,
                              corrections=set(), **{"resonance" if axis else "interaction": observed}), self.now)
        return observed

    def grow(self):
        a = self.interaction(1, "灯罩", "我选磨砂", "能保留光影过渡")
        self.assertIsNone(organic.match(self.persona, self.pair, a, self.now))
        b = self.interaction(5, "唱片", "我倾向原声", "可以听到气息变化")
        job = organic.match(self.persona, self.pair, b, self.now)
        self.assertTrue(job)
        self.assertFalse(list(entries.items(self.persona, self.pair, 1)))
        with self.db:
            self.assertTrue(organic.settle(self.persona, self.pair, 1, b, job, dict(
                verdict="support", scene="比较作品", direction="偏爱保留细微变化"), self.now))
        item, = entries.items(self.persona, self.pair, 1)
        self.assertEqual(self.db.execute("select count(*) from memory_candidates").fetchone()[0], 0)
        return a, b, item

    def test_no_bridging_duplication_or_echo(self):
        self.interaction(1, "美术", "我选水彩", "有些留白", gap=True)
        self.interaction(2, "装饰", "我选木头", "保留原始纹路")
        echoed = self.interaction(3, "地面", "我选木头", "保留原始纹路")
        self.assertIsNone(organic.match(self.persona, self.pair, echoed, self.now))

    def test_counter_and_decay(self):
        a, b, item = self.grow()
        c = self.interaction(9, "舞台", "我选硬光", "这次需要分明的轮廓")
        job = organic.match(self.persona, self.pair, c, self.now)
        before = organic.current(self.persona, self.pair, "taste")
        with self.db:
            self.assertTrue(organic.settle(self.persona, self.pair, 1, c, job, {"verdict":"counter"}, self.now))
        after = organic.current(self.persona, self.pair, "taste")
        self.assertLess(organic.strength(after, self.now), organic.strength(before, self.now))
        self.assertEqual(after["exceptions"][0]["topic"], "舞台")
        self.assertLess(organic.strength(after, self.now+180*organic.DAY), .1)
        self.assertEqual(after["span"], 4)

    def test_revoke_pair(self):
        a, b, item = self.grow()
        self.control("lock", entry_id=item["id"], locked=True)
        self.assertFalse(projection_gate.permits(projection_gate.denied(self.db, self.pair), b["refs"]))
        self.control("lock", entry_id=item["id"], locked=False)
        self.assertTrue(ledger.eligible(self.db, self.pair, ledger.active(self.db, self.pair), a["refs"], self.now))
        with self.db:
            care.write(self.db, self.scope, "dialogue", purpose="off")
        self.assertFalse(list(entries.items(self.persona, self.pair, 1)))
        with self.db:
            ledger.retire_invalid(self.db, self.now)
        self.assertFalse(any(d.get("interaction") for _, _, d in ledger.observations(self.db, self.pair)))

    def test_contract(self):
        for active in (True, False):
            body = json.dumps(dict(mode="reflect", learned=[], completed=[], exchange=active))
            self.assertNotIn("cue", flash_scope.select(chapters.REFLECTION, body))
        self.assertEqual(format_retry.failure("organic", "{}"), "schema")
        self.assertIsNone(format_retry.failure("organic", json.dumps(dict(
            schema="organic_v1", verdict="unrelated", scene="", direction=""))))
        self.assertNotIn("exchange", evolution_contract.REFLECTION)

    async def test_scoped_projection_and_user_retirement(self):
        from aetheria_m0 import evolution_projection
        from aetheria_m0.living_state import combine
        a, b, item = self.grow()
        req = replace(self.request, user_input="比较作品你喜欢哪一个？")
        scores = {("need", "choose"): .8}
        payload, proof = evolution_projection.project(self.store, req, self.now, True, scores=scores)
        self.assertIn("偏爱保留", payload["state"]["choice"])
        self.assertNotIn("tone", payload)
        self.assertTrue(evolution_projection.live(self.store, self.scope, proof, self.now))
        self.assertTrue(all("reply_hash" in r for r in proof["sources"] if r in a["refs"]))
        self.control("edit", entry_id=item["id"], value={"scene":"比较作品", "value":"喜欢透明的光影"})
        self.assertIn("透明的光影", str(evolution_projection.project(
            self.store, req, self.now, True, scores=scores)[0]))
        self.assertNotIn("choice", evolution_projection.project(self.store, req, self.now, True)[0]["state"])
        self.control("rollback", entry_id=item["id"])
        self.assertFalse(evolution_projection.live(self.store, self.scope, proof, self.now))
        self.assertTrue(all(r["source"] in projection_gate.denied(self.db, self.pair)
                            for r in a["refs"]+b["refs"]))
        snapshot = await self.ask(req)
        for value in ("磨砂", "保留光影", "偏爱保留", "透明的光影", "听到气息"):
            self.assertNotIn(value, str(snapshot.document))
        social = dict(days=5, humor=1, boundaries={}, collaboration=1)
        cues = [("wit","有趣",True,1.), ("empathy","慢一点",False,.8)]
        for need in ("rest","hurt","lookup"):
            self.assertNotIn("有趣", str(combine(need, social, [], cues, "test")))
        self.assertIn("有趣", str(combine("play", social, [], cues, "test")))
        social.update(boundaries={"有明确界限":1})
        self.assertNotIn("有趣", str(combine("play", social, [], cues, "test")))

    async def test_forget_one_link_hides_choice_and_alias(self):
        from aetheria_m0 import evolution_projection
        a, b, item = self.grow()
        req = replace(self.request, user_input="比较作品")
        scores = {("need", "choose"): .8}
        payload, proof = evolution_projection.project(self.store, req, self.now, True, scores=scores)
        with self.db:
            self.db.execute("""UPDATE conversation_turns SET withdrawn_at=1 WHERE operation IN
                (SELECT operation FROM experience_sources WHERE source_event_id=?)""",(a["refs"][1]["source"],))
            ledger.retire_invalid(self.db, self.now)
        self.assertFalse(evolution_projection.live(self.store, self.scope, proof, self.now))
        self.assertFalse(list(entries.items(self.persona, self.pair, 1)))
        self.assertNotIn("偏爱保留", str((await self.ask(req)).document))

    def test_named_control_and_rejection(self):
        line = self.lines[0]
        signal = dict(code="录音", boundary="", humor=0, cooperate=False, event="none",
                      quote="", valence=0, arousal=.2, confidence=.8)
        with self.db:
            organic.explicit(self.persona, self.pair, 1, {"signals":signal}, line, self.now)
        item, = entries.items(self.persona, self.pair, 1)
        self.assertEqual(item["axis"], "code")
        self.control("rollback", entry_id=item["id"])
        self.assertIn(line.source, projection_gate.denied(self.db, self.pair))

    def test_boundary_recovers_only_a_unique_anchored_slot(self):
        line = continuity.Line("s", "c", 2, "2026-12-21", "撤回先描边再上色", "h", "b")
        payload = dict(originals=[dict(fresh=True)], reviewing=[dict(slot=1, target="先描边再上色", support=[2])])
        raw = json.dumps(dict(schema=chapters.SCHEMA, signals=[dict(id=1, type="boundary", quote=line.text)]))
        self.assertEqual(list(chapters.signals(raw, payload, [line])), [(1, 1, "boundary")])
        payload["reviewing"].append(dict(slot=2, target="先描边", support=[3]))
        with self.assertRaises(ValueError):
            list(chapters.signals(raw, payload, [line]))

    def test_background_never_overrides_forgetting(self):
        sample = self.interaction(1, "灯罩", "我选磨砂", "能保留光影过渡")
        primary, correction = sample["refs"]
        line = continuity.Line(correction["source"], sample["session"], 2, sample["day"],
                               "撤回灯罩", "", primary["binding"])
        with self.db:
            projection_gate.withdraw(self.db, self.pair, line, {primary["source"]}, tokens=["灯罩"], now=self.now)
        manifest = dict(growth_sources=[dict(sources=sample["refs"])])
        def permitted():
            return projection_gate.ordinary_background(self.store, self.scope, manifest,
                projection_gate.denied(self.db, self.scope), self.now)
        self.assertEqual(permitted(), {primary["source"]})
        manifest["episode_sources"] = [dict(primary, reply_hash="stale")]
        self.assertFalse(permitted())
        manifest["episode_sources"] = [primary]
        self.assertEqual(permitted(), {primary["source"]})
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?", (sample["session"],))
        self.assertFalse(permitted())

    async def test_quiet_excludes_whole_units(self):
        from aetheria_m0.schema_v2 import Decision
        self.grow()
        request = replace(self.request, user_input="先歇会儿")
        decision = Decision(action="acknowledge_quiet")
        ready = await self.engine.prepare(self.store, request, decision)
        snap = self.store.cognitive.build_live_memory(request, schema_query=decision, prepared=ready)
        self.assertEqual(snap.document["turns"], [])
        self.assertFalse({"episodes", "care", "memory"} & snap.document.keys())
        card = snap.document["companionship"]
        self.assertEqual(card["recent"], [])
        self.assertNotIn("archive", card)
        self.assertEqual(card["state"]["rhythm"], "安静留白")
        self.assertNotIn("choice", card["state"])

    def test_one_vote_per_project_and_transferable_principle(self):
        def witness(day, topic, activity, sense):
            item = self.interaction(day, topic, "我选"+topic, "保留"+topic+"的特点")
            return dict(item, activity=activity, sense=sense, refs=item["refs"][:1])

        image = witness(1, "逆光", "image", "visual")
        sound = witness(2, "原声", "sound", "audio")
        space = witness(3, "门廊", "space", "visual")
        craft = witness(4, "线装", "craft", "touch")
        later = witness(5, "纸张", "craft", "visual")
        self.assertFalse(organic.unique(craft, later))
        self.assertFalse(organic.unique(craft, dict(later, activity="objects", session=craft["session"])))
        self.assertEqual(organic.representatives([image, sound, space, craft, later]), [image, sound, craft])
        with self.db:
            self.assertTrue(organic.publish(self.persona, self.pair, 1, "taste", "看重现场感", "作品",
                                            [image, sound], [], self.now, self.now))
            for cue in (space, craft):
                job = organic.match(self.persona, self.pair, cue, self.now)
                self.assertEqual(job[0]["principle"], "看重现场感")
                self.assertTrue(organic.settle(self.persona, self.pair, 1, cue, job, dict(
                    verdict="support", scene="书页", direction="摊平"), self.now))
        self.assertIsNone(organic.match(self.persona, self.pair, later, self.now))
        item, = entries.items(self.persona, self.pair, 1)
        self.assertEqual(item["pair"]["value"], "看重现场感")
        self.assertEqual(len(organic.current(self.persona, self.pair, "taste")["samples"]), 4)

    async def test_company_removes_event_and_joke_context(self):
        from aetheria_m0.schema_v2 import Decision
        from aetheria_m0.living_state import intent, combine
        self.grow()
        request = replace(self.request, user_input="排练不顺利，能陪我待一会儿吗")
        decision = Decision()
        ready = await self.engine.prepare(self.store, request, decision)
        scores = {("need", "sit"): .59, ("need", "solve"): .45}
        self.assertEqual(intent(decision, scores, request.user_input), "company")
        for other in ("solve", "past"):
            self.assertNotIn(intent(decision, {**scores, ("need", other): .63}, request.user_input),
                             ("rest", "company"))
        snap = self.store.cognitive.build_live_memory(request, schema_query=decision,
                                                     prepared=replace(ready, episode_scores=scores))
        self.assertEqual(snap.document["turns"], [])
        self.assertFalse({"episodes", "care", "memory"} & snap.document.keys())
        self.assertEqual(snap.document["companionship"], {"recent": [], "state": {"rhythm": "安静陪伴"}})
        social = dict(days=9, humor=1, boundaries={})
        cues = [("code", "暗号", True, 1.), ("taste", "留白", False, .4)]
        card = combine("choose", social, ["打趣"], cues, "取舍")
        self.assertEqual(set(card), {"choice", "distance"})
        self.assertIn("坦诚", card["distance"])
        self.assertEqual(combine("company", social, ["打趣"], cues, ""), {"rhythm": "安静陪伴"})

    def test_independent_trace_and_shape(self):
        turn = continuity.Line("a", "c", 13, "2026-12-21", "烫金还是线装？", "h", "b", "线装吧，翻开好摊平。")
        cue = dict(turn=13, axis="taste", activity="craft", sense="touch", topic="装订", act="麻线装订", why="摊开阅读方便")
        def packet(**patch):
            return json.dumps(dict(schema="choice_v1", trace=dict(cue, **patch)))
        sample = organic.trace(packet(), "choice", turn, None)
        self.assertEqual(sample["refs"], [turn.ref()])
        for patch in (dict(axis="other"), dict(activity="new"), dict(sense="unknown")):
            self.assertEqual(format_retry.failure("choice", packet(**patch)), "schema")
        self.assertIsNone(format_retry.failure("choice", packet(turn=15)))
        with self.assertRaises(ValueError):
            organic.trace(packet(turn=15), "choice", turn, None)
        resonance = dict(turn=13, axis="wit", topic="烫金", act="翻开", feedback="很好", kind="uptake")
        raw = json.dumps(dict(schema="resonance_v1", trace=resonance))
        self.assertIsNone(format_retry.failure("resonance", raw))
        with self.assertRaises(ValueError):
            organic.trace(raw, "resonance", turn, replace(turn, text="我出门了"))

    def test_quiet_requires_separation_from_chat_and_distress(self):
        from aetheria_m0.living_state import intent
        for query, rest, hurt, chat, expected in (
                ("先歇会儿", .402, .273, .304, "rest"),
                ("不想聊对策", .524, .425, .435, "rest"),
                ("焦虑时说的咖啡馆地址呢？", .403, .388, .327, "ordinary"),
                ("接着聊聊吧。", .548, .433, .544, "ordinary")):
            scores = {("need", "rest"): rest, ("need", "hurt"): hurt, ("need", "ordinary"): chat}
            self.assertEqual(intent(None, scores, query), expected)

    def test_echo_is_denied_but_may_be_incidental_background(self):
        a = self.interaction(1, "灯罩", "我选磨砂", "能保留光影过渡")
        b = self.interaction(2, "台灯", "磨砂也好看", "不容易刺眼")
        primary, echo = a["refs"][0], b["refs"][0]
        stop = continuity.Line(b["refs"][1]["source"], b["session"], 9, b["day"],
                               "撤回磨砂", "", echo["binding"])
        with self.db:
            projection_gate.withdraw(self.db, self.pair, stop, {primary["source"]},
                                     tokens=["磨砂"], now=self.now)
        blocked = projection_gate.denied(self.db, self.pair)
        self.assertTrue({primary["source"], echo["source"], stop.source} <= blocked)
        self.assertFalse(continuity.valid(self.store, self.scope, 1, [echo], self.now))
        soft = projection_gate.ordinary_background(self.store, self.scope,
                dict(episode_sources=[primary, echo]), blocked, self.now)
        self.assertEqual(soft, {primary["source"], echo["source"]})
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1 WHERE conversation_id=?", (b["session"],))
        self.assertFalse(projection_gate.ordinary_background(self.store, self.scope,
                         dict(episode_sources=[echo]), blocked, self.now))

    def test_resonance_denied_on_either_end_no_revival(self):
        from aetheria_m0 import evolution_projection as ep
        for axis, need in (("wit", "play"), ("empathy", "hurt")):
            for end in (0, 1):
                with self.subTest(axis=axis, end=end):
                    sample = self.interaction(2, "排练", "先坐坐", "不着急", axis=axis)
                    now = now_ms() + 100
                    def project(kind):
                        result = ep.project(self.store, self.request, now, True, scores={("need", kind): .8})
                        return result or ({"state": {}}, None)
                    payload, proof = project(need)
                    hint = ep.APPROACH[axis]
                    self.assertEqual(payload["state"]["approach"], hint)
                    self.assertTrue(all(r in proof["sources"] for r in sample["refs"]))
                    self.assertTrue(ep.live(self.store, self.scope, proof, now))
                    self.assertFalse(ep.live(self.store, self.scope, proof, now + 31*organic.DAY))
                    for other in ("ordinary", "choose", "rest", "hurt" if axis == "wit" else "play"):
                        self.assertNotIn(hint, str(project(other)[0]))
                    target = sample["refs"][end]["source"]
                    with self.db:
                        if end:
                            self.db.execute("""UPDATE conversation_turns SET withdrawn_at=1 WHERE operation IN
                                (SELECT operation FROM experience_sources WHERE source_event_id=?)""", (target,))
                        else:
                            projection_gate.withdraw(self.db, self.pair, self.lines[0], {target})
                    denied = projection_gate.denied(self.db, self.pair)
                    self.assertFalse(projection_gate.live(denied, {"growth_sources": [proof]}))
                    self.assertFalse(ep.live(self.store, self.scope, proof, now))
                    for _ in range(4):
                        self.assertNotIn(hint, str(project(need)[0]))
                        self.store._experience = None

    def test_selective_card_blocks_even_an_exact_off_topic_match(self):
        from aetheria_m0.living_state import combine
        social = dict(days=8, humor=0, boundaries={})
        cues = [("taste", "审美依据", True, 1.), ("empathy", "倾听", True, 1.), ("wit", "玩笑", True, 1.)]
        for need in ("lookup", "ordinary", "rest", "company", "hurt", "play", "choose"):
            state = combine(need, social, [], cues, "审美依据")
            self.assertEqual("choice" in state, need == "choose")
            self.assertEqual("品味" in str(state), need == "choose")
            self.assertEqual(state.get("approach"), {"play": "玩笑", "hurt": "倾听"}.get(need))

    def test_local_semantic_routes(self):
        import os
        from aetheria_m0 import evolution_projection, living_state
        from aetheria_m0.memory_embedding import Encoder
        root = os.getenv("AETHERIA_MEMORY_ONNX_DIR")
        if not root:
            self.skipTest("local encoder unavailable")
        encoder, cache = Encoder(root), {}
        domains = [(("need", name), text) for name, text in living_state.DOMAINS.items()]
        for route, queries in {
            "choose": ("这本杂志两张图怎么排版好看？", "我喜欢清冷的花香。你更喜欢甜香还是木香？",
                       "这段吉他录音该保留一点呼吸声吗？", "客厅挂画摆中间好还是靠边好？"),
            "ordinary": ("我昨天选哪件衣服你记得吗？", "我刚才那次选的是哪个颜色？", "昨天讲的笑话原话还记得吗？",
                         "我该怎么选择职业方向？", "明天几点去见客户？", "我家音响坏了怎么修？"),
            "play": ("来讲个笑话", "给花盆里那棵葱编一个辞职理由。", "给沙发上的猫封个官吧"),
            "hurt": ("心里特别委屈，觉得没人懂", "刚刚面试失败了，不想听笑话。"),
            "company": ("陪我坐一会儿，先不讲道理",),
        }.items():
            for query in queries:
                with self.subTest(query=query):
                    scores = evolution_projection.scene_vectors(encoder, domains, cache, query)
                    self.assertEqual(living_state.intent(None, scores, query), route)
