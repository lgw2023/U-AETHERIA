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
