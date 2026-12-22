"""Real SQLite permissions and interleaved self-choice observations."""
import json
import os
from types import SimpleNamespace
import unittest

from aetheria_m0 import chapters, care, organic, evolution_ledger as ledger, projection_gate
from aetheria_m0.memory import digest
from m0.tests import test_organic


class Clusters(unittest.IsolatedAsyncioTestCase):
    setUp = test_organic.Paired.setUp
    add = test_organic.Paired.add
    open_scope = test_organic.Paired.open_scope
    control = test_organic.Paired.control
    interaction = test_organic.Paired.interaction
    choice = test_organic.Paired.choice
    ask = test_organic.Paired.ask

    def make_engine(self):
        from aetheria_m0.memory_embedding import Encoder
        root = os.getenv("AETHERIA_MEMORY_ONNX_DIR")
        if not root:
            self.skipTest("local encoder unavailable")
        return SimpleNamespace(pool=None, worker=SimpleNamespace(encoder=Encoder(root)))

    async def match(self, cue):
        return await organic.match(self.persona, self.pair, cue, self.now, self.encoder)

    def decide(self, cue, job, topic, direction="", verdict="support"):
        slot = next((k for k, s in job[3].items() if s["topic"] == topic), None)
        packet = json.dumps(dict(schema="organic_v1", verdict=verdict, id=slot,
                                 scene="挑选作品" if direction else "", direction=direction))
        answer = organic.verdict(packet, job[3])
        with self.db:
            return organic.settle(self.persona, self.pair, 1, cue, job, answer, self.now)

    def live(self):
        return {v: m for m, v in organic.clusters(self.persona, self.pair, "taste")
                if projection_gate.permits(projection_gate.denied(self.db, self.pair), m["refs"])}

    async def grow(self):
        self.encoder = self.make_engine()
        sound = self.choice(1, "河畔录音", "sound", "能听见潮水拍岸的现场气息")
        image = self.choice(2, "街景底片", "image", "空白把目光引向主角")
        job = await self.match(image)
        for veto in ("unrelated", "abstain"):
            self.assertIsNone(self.decide(image, job, None, verdict=veto))
        page = self.choice(3, "展厅布置", "space", "让视线集中，留出更多空白")
        job = await self.match(page)
        self.assertTrue(self.decide(page, job, "街景底片", "留白突出主体"))
        self.assertIsNone(self.decide(page, job, "街景底片", "重复"))
        self.choice(4, "厨房收纳", "life", "方便日常取放", sense="concept")
        self.choice(5, "数据整理", "work", "能按时间查找", sense="concept")
        self.choice(6, "早餐面包", "food", "方便带走", sense="flavor")
        dance = self.choice(7, "舞蹈配乐", "movement", "保留脚步的现场气息", sense="audio")
        job = await self.match(dance)
        self.assertTrue(any(s.get("principle") == "留白突出主体" for s in job[0]["candidates"]))
        self.assertTrue(self.decide(dance, job, "河畔录音", "保留环境声"))
        visual, audio = (self.live()[k] for k in ("留白突出主体", "保留环境声"))
        self.assertNotEqual(visual["target"], audio["target"])
        self.assertTrue(visual["target"] and audio["target"])
        self.assertEqual(audio["samples"], [sound, dance])
        self.assertEqual(visual["samples"], [image, page])
        self.assertTrue(set(visual["support"]).isdisjoint(audio["support"]))
        return visual, audio

    async def test_late_pair_competes_with_established_cluster_and_scoped_refutation(self):
        visual, audio = await self.grow()
        cue = self.choice(8, "封面装帧", "craft", "画满细节才能传达热闹")
        job = await self.match(cue)
        topic = next(s["topic"] for s in job[0]["candidates"] if s.get("principle") == "留白突出主体")
        self.assertNotIn(visual["target"], str(job[0]))
        self.assertTrue(self.decide(cue, job, topic, verdict="refute"))
        changed = self.live()["留白突出主体"]
        self.assertEqual(changed["exceptions"], [cue])
        self.assertEqual(changed["target"], visual["target"])
        self.assertEqual(self.live()["保留环境声"], audio)

    async def test_withdrawal_during_selection_cannot_reassign_a_vote(self):
        visual, audio = await self.grow()
        cue = self.choice(8, "书页装帧", "craft", "空白让目光集中")
        job = await self.match(cue)
        topic = next(s["topic"] for s in job[0]["candidates"] if s.get("principle") == "留白突出主体")
        self.control("rollback", entry_id=visual["entry"])
        self.assertIsNone(self.decide(cue, job, topic, "新措辞"))
        for _ in range(4):
            with self.db:
                ledger.retire_invalid(self.db, self.now)
            self.assertEqual(self.live(), {"保留环境声": audio})
            self.assertTrue(set(visual["support"]) <= projection_gate.denied(self.db, self.pair))
            self.assertFalse(any(d.get("choice") and d["source"] in visual["support"]
                                 for _, _, d in ledger.observations(self.db, self.pair)))
            again = await self.match(cue)
            self.assertTrue(set(visual["support"]).isdisjoint(r["source"] for r in again[1]))

    def test_m10a_cut_is_not_a_new_approval(self):
        old = digest([chapters.SCHEMA, chapters.INSTRUCTION, chapters.REFLECTION, chapters.CHOICE,
                      chapters.RESONANCE, chapters.M10A_DECIDE, "test", ledger.MODEL, chapters.THINKING])
        with self.db:
            care.write(self.db, self.scope, "chapters", approval=old, after=65)
        self.assertIsNone(chapters.consent(self.db, self.scope, "test"))
        self.assertEqual(chapters.reviewed_cut(self.db, self.scope, "test"), 65)

    reflect_limit = test_organic.Paired.reflect_limit

    async def test_select_by_sense_and_keep_a_sibling_after_retirement(self):
        from dataclasses import replace
        from aetheria_m0 import evolution_projection as ep, living_state as ls
        visual, audio = await self.grow()
        tactile = self.choice(9, "手工本", "craft", "手指摸到凹凸的纤维", sense="touch")
        cloth = self.choice(10, "衬衣面料", "wear", "手指能摸到细小的纹理", sense="touch")
        self.assertTrue(self.decide(cloth, await self.match(cloth), tactile["topic"], "喜欢自然的触感"))
        limit = "以后别拿我家人开玩笑"
        self.reflect_limit(limit, dict(duration="persistent", anchor="以后", axis="wit", topic="家人"), -1)
        domains = [(("need", k), v) for k, v in ls.DOMAINS.items()]
        cache = {}

        def project(text, wanted=None):
            scores = ep.scene_vectors(self.encoder.worker.encoder, domains, cache, text)
            doc, receipt = ep.project(self.store, replace(self.request, user_input=text),
                                      self.now, True, scores=scores)
            state = doc["state"]
            self.assertEqual(state.get("boundary"), limit)
            if wanted:
                self.assertIn(wanted, state.get("choice", ""), (text, state))
                self.assertNotIn("distance", state)
            else:
                self.assertNotIn("choice", state, text)
            return doc, receipt

        image = "这两张照片的构图你喜欢哪张？"
        music = "这段吉他录音该保留一点呼吸声吗？"
        touch = "皮革封面，你自己喜欢有细小颗粒的手感，还是平滑的触感？"
        _, prior = project(image, "留白突出主体")
        project(music, "保留环境声")
        project(touch, "喜欢自然的触感")
        for text in ("录音棚几点开门？", "请帮我把录音发给他。", "我昨天选哪件衣服你记得吗？",
                     "这张照片是谁拍的？", "今天拍了好几张照片。", "我家音响坏了怎么修？"):
            project(text)
        self.control("rollback", entry_id=visual["entry"])
        self.assertFalse(ep.live(self.store, self.scope, prior, self.now))
        with self.db:
            self.db.execute("""UPDATE conversation_turns SET withdrawn_at=1 WHERE operation IN
                (SELECT operation FROM experience_sources WHERE source_event_id=?)""", (visual["support"][0],))
            ledger.retire_invalid(self.db, self.now)
        for _ in range(4):
            self.store._experience = None
            self.assertTrue(set(visual["support"]) <= projection_gate.denied(self.db, self.pair))
            for doc, proof in (project(image), project(music, "保留环境声"), project(touch, "喜欢自然的触感")):
                self.assertTrue(set(visual["support"]).isdisjoint(r["source"] for r in proof["sources"]))
                for token in ("街景底片", "留白突出主体", "展厅布置"):
                    self.assertNotIn(token, str(doc))
            self.assertEqual(self.live()["保留环境声"], audio)

    def test_near_tie_is_not_resolved_by_lexicographic_order(self):
        from aetheria_m0.living_state import combine
        cues = [("taste", "左", False, .55), ("taste", "右", False, .551)]
        for options in (cues, reversed(cues)):
            self.assertNotIn("choice", combine("choose", dict(days=5, humor=0, boundaries={}),
                                               [], options, "选哪个"))

    async def test_isolated_revocation_and_reverse_order(self):
        self.encoder = self.make_engine()
        hidden = self.choice(1, "旧底片", "image", "留白让视线集中")
        with self.db:
            projection_gate.withdraw(self.db, self.pair, self.lines[0], {hidden["refs"][0]["source"]})
        image = self.choice(2, "石桥速写", "image", "保留空白聚焦石桥")
        self.assertIsNone(await self.match(image))
        sound = self.choice(3, "街头录音", "sound", "听得见环境的现场感")
        dance = self.choice(4, "舞台配乐", "movement", "听见脚步更有现场感", sense="audio")
        self.assertTrue(self.decide(dance, await self.match(dance), sound["topic"], "在意现场感"))
        space = self.choice(5, "展台摆放", "space", "留出空白让视线集中")
        job = await self.match(space)
        self.assertNotIn("旧底片", str(job[0]))
        self.assertTrue(self.decide(space, job, image["topic"], "保留视觉焦点"))
        self.assertEqual(set(self.live()), {"在意现场感", "保留视觉焦点"})
        later = self.choice(6, "装帧设计", "craft", "空白引导视线集中")
        job = await self.match(later)
        topic = next(s["topic"] for s in job[0]["candidates"] if s.get("principle") == "保留视觉焦点")
        self.assertTrue(self.decide(later, job, topic, "不能用这句覆盖原则"))
        self.assertEqual(len(self.live()["保留视觉焦点"]["samples"]), 3)
        self.assertEqual(len(self.live()["在意现场感"]["samples"]), 2)
