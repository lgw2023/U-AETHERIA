"""A27 authority, whole-message rules, expiry and admission boundaries."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from aetheria_m0 import assisted_claim
from aetheria_m0.cognition import DAY, classify
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.store import Store
from m0.tests.assisted_persona_integration import CASES
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source


class ContinuousTests(unittest.TestCase):
    def setUp(self):
        self.store=Store(":memory:")
        self.addCleanup(self.store.close)
        root=TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.core=Core(SimpleNamespace(adapter="mock",state=Path(root.name)),self.store)
        self.driver=self.core.continuous
        _,self.scope=new_conversation(self.store)
        self.now=now_ms()+10_000
        self.driver.clock=self.store.cognition_clock=lambda:self.now

    def cmd(self,name,scope=None,**fields):
        scope=scope or self.scope
        return self.driver.command(scope,"cognition_"+name,dict(scope._asdict(),**fields),valid_id)

    def mode(self,mode,scope=None):
        return self.cmd("mode",scope,mode=mode,revision=self.cmd("status",scope)["revision"])

    def test_whole_messages_and_six_topics(self):
        for text,topic in (("工作日里，我更爱喝冰滴咖啡。","preference.drink"),("我喜欢吃清淡的意面。","preference.food"),
                           ("我最近爱读航海散文。","interest.reading"),("回复太长时，我倾向于先看摘要。","preference.communication"),
                           ("我的工作日是周一到周四。","schedule.workday"),("我每晚有整理书桌的习惯。","schedule.routine")):
            self.assertEqual(classify(text),("owner_fact",topic))
        for text in ("我茶。","我喜欢你先概括重点。","我希望你先询问。","我猜用户喜欢茶。","我家猫喜欢喝咖啡。",
                     "我喜欢咖啡，还喜欢读小说。","据说我喜欢咖啡。","我喜欢咖啡。我的病历有记录。",
                     "如果我喜欢咖啡。","我现在很紧张。","我说“我喜欢咖啡”。","我今天路过河边。",
                     "我喜欢咖啡。\u202e","我喜欢喝红茶吗？","我喜欢喝红茶。"*181):
            self.assertIsNone(classify(text),text)
        self.assertEqual(classify("你刚才并没有先问我，而是直接给出了建议。")[0],"observation")

    def test_development_and_promoted_regression_partitions(self):
        fixtures = Path(__file__).parent / "fixtures"
        cases = [case for name in ("dev", "regression") for case in
                 json.loads((fixtures / f"continuous_discovery_{name}.json").read_bytes())]
        for row in cases:
            with self.subTest(text=row["text"]):
                expected = (row["kind"], row["topic"]) if row["kind"] else None
                self.assertEqual(classify(row["text"]), expected)

    def test_extraction_preserves_condition_time_location_and_intent(self):
        cases = [
            ("preference.drink", "下雨的时候我才喝姜茶。", ("我才喝姜茶", "下雨的时候我喝姜茶")),
            ("schedule.routine", "我睡前会去阳台给花浇水。", ("我会去阳台给花浇水", "我睡前会给花浇水")),
            ("interest.reading", "我想读带地图的航海小说。", ("我长期喜欢航海小说", "我想读航海小说")),
        ]
        for topic, text, rewrites in cases:
            selected = assisted_claim.selection(text, 0, len(text))
            output = dict(kind="fact", topic=topic, quote=text, value=text[:-1], qualifiers=[])
            claim, _ = assisted_claim.result(json.dumps(output), selected)
            self.assertEqual(claim.content, text[:-1])
            for rewrite in rewrites:
                with self.subTest(value=rewrite), self.assertRaisesRegex(Rejected, "invalid_output"):
                    assisted_claim.result(json.dumps({**output, "value": rewrite}), selected)

    def test_meals_reading_replies_and_routines_at_completion(self):
        self.mode("local")
        for topic, text in (
            ("preference.food", "点米线时我常加一勺辣油。"),
            ("preference.food", "我吃炒饭的时候通常配一份小菜。"),
            ("preference.food", "吃饭时我习惯把鸡蛋留到最后。"),
            ("interest.reading", "我这阵子想读配有插画的探险小说。"),
            ("preference.communication", "我看长回复时总是先看最后的结论。"),
            ("schedule.routine", "我睡觉前会在厨房泡好明早的燕麦。"),
            ("schedule.routine", "每天早上，我会到窗边给薄荷浇水。"),
        ):
            with self.subTest(text=text):
                event = source(self.store, self.scope, new_id(), text)
                item = next(i for i in self.cmd("status")["items"] if i["source_event_id"] == event)
                self.assertEqual((item["kind"], item["topic"], item["text"]), ("owner_fact", topic, text))

    def test_topic_evidence_for_meals_and_routines(self):
        for when in ("睡前", "睡觉前", "晚上"):
            self.assertEqual(classify(f"我{when}会去窗边浇花。"), ("owner_fact", "schedule.routine"))
        for text, topic in (
            ("睡觉前，我会到阳台浇花。", "schedule.routine"),
            ("点粥时，我爱放一撮芝麻。", "preference.food"),
        ):
            self.assertEqual(classify(text), ("owner_fact", topic))
            self.assertEqual(assisted_claim.selection(text, 0, len(text)), text)
            cut = text.index("我")
            with self.assertRaisesRegex(Rejected, "ineligible_selection"):
                assisted_claim.selection(text, cut, len(text))
            payload = dict(kind="fact", topic=topic, quote=text, value=text[:-1], qualifiers=[])
            claim, _ = assisted_claim.result(json.dumps(payload), text)
            self.assertEqual((claim.subject_kind, claim.content), ("owner", text[:-1]))
            for change in (dict(value=text[cut:-1]), dict(quote=text[cut:])):
                with self.assertRaisesRegex(Rejected, "invalid_output"):
                    assisted_claim.result(json.dumps({**payload, **change}), text)
        for topic, text in (
            ("schedule.routine", "我晚上喜欢喝红茶"),
            ("preference.food", "点粥时我喜欢用短句回复"),
            ("schedule.routine", "我同事睡觉前会到阳台浇花"),
            ("preference.food", "我点粥时爱加一撮芝麻，也喜欢喝茶"),
        ):
            self.assertFalse(assisted_claim.editable(topic, text))

    def test_manual_selection_keeps_adjacent_conditions(self):
        for fact in ("我晚上会去阳台给花浇水", "点粥时我爱加一把花生碎"):
            for message in ("下雨时，" + fact + "。", fact + "，但只限周末。",
                            "这里举个例子，" + fact + "。"):
                start = message.index(fact)
                with self.subTest(message=message), self.assertRaisesRegex(Rejected, "ineligible_selection"):
                    assisted_claim.selection(message, start, start + len(fact))
            for message in ("我喜欢喝红茶，" + fact + "。", fact + "，我喜欢喝红茶。",
                            "就我而言，" + fact + "。", "下雨了。" + fact + "。"):
                start = message.index(fact)
                self.assertEqual(assisted_claim.selection(message, start, start + len(fact)), fact)

    def test_completion_and_opportunity_commit_or_rollback_together(self):
        s=self.store
        s.submit("old","我喜欢喝红茶。",scope=self.scope)
        self.mode("local")
        s.record_context("before-open",{},self.scope)
        s.claim("before-open")
        s.settle("old","completed",[])
        self.assertFalse(self.cmd("status")["items"])
        s.submit("failed","我喜欢喝红茶。",scope=self.scope)
        s.record_context("failed-session",{},self.scope)
        s.claim("failed-session")
        s.settle("failed","failed",[])
        s.submit("new","下雨的时候我才喝姜茶。",scope=self.scope)
        self.assertFalse(self.cmd("status")["items"])
        s.record_context("new-session",{},self.scope)
        s.claim("new-session")
        with s.db:
            s.db.execute("""CREATE TEMP TRIGGER discovery_fault BEFORE INSERT ON cognition_opportunities
                          BEGIN SELECT RAISE(ABORT,'synthetic fault'); END""")
        with self.assertRaisesRegex(sqlite3.IntegrityError,"synthetic fault"):
            s.settle("new","completed",[])
        self.assertEqual(s.native_turn("new")["state"],"dispatching")
        self.assertFalse(self.cmd("status")["items"])
        with s.db:
            s.db.execute("DROP TRIGGER discovery_fault")
        s.settle("new","completed",[])
        s.settle("new","completed",[])
        self.assertEqual(len(self.cmd("status")["items"]),1)
        self.assertEqual(self.cmd("status")["used"],0)

    def test_queue_ttl_pause_and_scope_retirement(self):
        self.mode("local")
        for _ in range(18):
            source(self.store,self.scope,new_id(),"我喜欢喝热咖啡。")
        s=self.cmd("status")
        self.assertEqual(sum(r["status"]=="pending" for r in s["items"]),16)
        self.assertEqual(sum(r["status"]=="queue_full" for r in s["items"]),2)
        self.cmd("ignore",source_event_id=s["items"][-1]["source_event_id"])
        self.now+=DAY
        self.driver.tick()
        self.assertEqual(sum(r["status"]=="expired" for r in self.cmd("status")["items"]),15)
        self.mode("paused")
        source(self.store,self.scope,"paused","我最近爱读航海散文。")
        self.mode("local")
        self.assertEqual(len(self.cmd("status")["items"]),18)
        _,other=new_conversation(self.store)
        self.mode("local",other)
        self.assertEqual(self.cmd("status")["mode"],"closed")
        self.assertTrue(all(r["text"] is None for r in self.cmd("status")["items"]))
        self.assertFalse(self.cmd("status",other)["items"])

    def test_two_separate_listening_reports_survive_and_can_be_withdrawn(self):
        self.mode("local")
        service = self.core.assisted
        field = "interaction_preference"
        ids = []
        for quote in ("这次你先倾听再回应。", "你刚才等我讲完再回应。"):
            event = source(self.store, self.scope, new_id(), quote)
            args = dict(self.scope._asdict(), source_event_id=event)
            before = service.command(self.scope, "observation_source", args, valid_id)
            cid = service.command(self.scope, "observation_record", dict(args, review=before["review"],
                start=0, end=len(quote), topic="observation."+field+".respond", confirmed=True), valid_id)["candidate_id"]
            self.assertFalse(self.cmd("growth", field_id=field)["items"])
            ids.append(self.store.memory.review(self.scope.character_id, cid, new_id(),
                        dict(action="accept", expected_version=1))["memory_id"])
        items = self.cmd("growth", field_id=field)["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual({i["memory_id"] for i in items}, set(ids))
        self.store.memory.review(self.scope.character_id, ids[0], new_id(), dict(action="forget", expected_version=1))
        self.assertFalse(self.cmd("growth", field_id=field)["items"])
        self.assertEqual(self.store.persona.current(self.scope[:2]), 1)

    def test_reviewed_character_growth_and_dismissal(self):
        self.mode("local")
        for field,first,second,*_ in CASES:
            for topic,quote in (first,second):
                event=source(self.store,self.scope,new_id(),quote)
                args=dict(self.scope._asdict(),source_event_id=event)
                service=self.core.assisted
                before=service.command(self.scope,"observation_source",args,valid_id)
                cid=service.command(self.scope,"observation_record",dict(args,review=before["review"],start=0,end=len(quote),
                         topic="observation."+field+"."+topic,confirmed=True),valid_id)["candidate_id"]
                self.assertFalse(self.cmd("growth",field_id=field)["items"])
                self.store.memory.review(self.scope.character_id,cid,new_id(),dict(action="accept",expected_version=1))
            offer=self.cmd("growth",field_id=field)
            self.assertEqual(len(offer["items"]),2)
            self.cmd("dismiss",field_id=field,signature=offer["signature"])
            self.assertFalse(self.cmd("growth",field_id=field)["items"])
        self.assertEqual(self.store.db.execute("SELECT count(*) FROM reflection_attempts").fetchone()[0],0)
        self.assertEqual(self.store.persona.current(self.scope[:2]),1)
