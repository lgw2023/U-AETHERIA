"""Source, review, model contract and schema boundaries for explicitly observed behavior."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0 import reflection_contract as contract
from aetheria_m0.core import Core,valid_id
from aetheria_m0.identity import Rejected,new_id
from aetheria_m0.role_observation import selection
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import MIGRATIONS,new_conversation
from m0.tests.test_memory import source


class ObservationTests(unittest.TestCase):
    topic = "observation.interaction_preference.ask"

    def test_selection_and_type_boundaries(self):
        sentence = "你先确认我想听建议还是倾诉。"
        self.assertEqual(selection("刚才讨论了难题。"+sentence,8,8+len(sentence),self.topic),sentence)
        for text,topic in (("你刚才举例解释了问题。","observation.expression_style.explanation"),
                           ("你刚才并没有先问我，而是直接给出了建议。",self.topic)):
            self.assertEqual(selection(text,0,len(text),topic),text)
        for text in ("举例：你先问了我的意见。","我喜欢你先询问我。","我希望你先问问我。","你觉得我朋友先问比较好。","听说你先问过了。",
                     "如果你先询问。","你可能先问了。","你先问我的银行账号。","你先问我是否要调用工具。",
                     "你刚才问得真好？","我观察到他先问了。","你问我要不要付费。"):
            with self.subTest(text=text), self.assertRaises(Rejected):
                selection(text,0,len(text),self.topic)
        for raw in ('{"kind":"no_candidate","x":0}','{"kind":"no_candidate","kind":"no_candidate"}',"x"*2049):
            with self.assertRaisesRegex(Rejected,"invalid_output"):
                contract.result(raw,"expression_style",2)
        obj=dict(kind="suggestion",field="expression_style",scene="解释时",reason="两次均先概括",value="先概括",evidence=[1,2])
        for changes in (dict(evidence=[1,1]),dict(evidence=[0,2]),dict(evidence=[True,2]),dict(evidence=[1,"2"]),
                        dict(field="values"),dict(value="好"*50),dict(reason="https://example.com"),dict(authorization=True)):
            with self.assertRaisesRegex(Rejected,"invalid_output"):
                contract.result(json.dumps(dict(obj,**changes)),obj["field"],2)

    def test_requests_are_not_reports_of_character_behavior(self):
        for suffix, phrases in (
                ("expression_style.explanation", ("你先举个例子。", "你给我举个例子。", "你用类比解释一下。")),
                ("expression_style.analogy", ("你刚刚能不能再换个比喻。", "你用比喻给我讲一遍。", "我要你用类比解释。", "你能不能用个比喻。",
                                             "刚才我让你用比喻。", "你刚才那个例子换个比喻吧。")),
                ("interaction_preference.respond", ("你直接给我建议吧。", "我让你给建议。", "麻烦你先倾听。"))):
            for text in phrases:
                with self.subTest(text=text), self.assertRaisesRegex(Rejected, "ineligible_selection"):
                    selection(text, 0, len(text), "observation."+suffix)
        topic = "observation.expression_style.analogy"
        for text in ("你刚才那个比喻我一下就听懂了。", "这回你又打了个比喻，挺清楚的。"):
            self.assertEqual(selection(text, 0, len(text), topic), text)

    def test_ledger_lifecycle_and_scope(self):
        with TemporaryDirectory() as folder, closing(Store(":memory:")) as store:
            service=Core(SimpleNamespace(state=Path(folder),adapter="mock"),store).assisted
            _,scope=new_conversation(store)
            _,other=new_conversation(store)
            char=scope.character_id
            quote="你刚才先问了我的想法。"
            sid=source(store,scope,new_id(),quote)
            def call(scope,method,sid,**fields):
                return service.command(scope,method,dict(scope._asdict(),source_event_id=sid,**fields),valid_id)
            for invalid in (source(store,scope,new_id(),"我喜欢茶"),source(store,scope,new_id(),quote,kind="assistant")):
                with self.assertRaises(Rejected):
                    call(scope,"observation_source",invalid)
            with self.assertRaises(Rejected):
                call(other,"observation_source",sid)
            self.assertIsNone(store.memory.extract(char,sid)["candidate_id"])
            reviewed=call(scope,"observation_source",sid)
            req=dict(review=reviewed["review"],topic=self.topic,start=0,end=len(quote))
            with self.assertRaises(Rejected):
                call(scope,"observation_record",sid,**req,confirmed=False)
            cid=call(scope,"observation_record",sid,**req,confirmed=True)["candidate_id"]
            self.assertIsNone(store.memory.extract(char,sid)["candidate_id"])
            self.assertEqual(store.memory.inspect(char,cid)["subject_kind"],"character")
            mid=store.memory.review(char,cid,new_id(),dict(action="accept",expected_version=1))["memory_id"]
            actor=store.identity.get(char)["actor_id"]
            self.assertFalse(store.memory_projection.build(scope,actor,1)["items"])
            self.assertEqual(store.persona.evaluate(char,mid,1,1,1)["status"],"no_signal")
            store.memory.review(char,mid,new_id(),dict(action="correct",content="你先询问了我。",expected_version=1))
            with self.assertRaises(Rejected):
                store.memory_projection.approved(scope[:2],1,actor,mid,1)
            self.assertEqual(store.memory.evidence_page(char,None,mid,2,0,2)["items"][0]["quote"],quote)
            store.memory.review(char,mid,new_id(),dict(action="forget",expected_version=2))
            with self.assertRaises(Rejected):
                call(scope,"observation_source",sid)
            self.assertFalse(store.db.execute("SELECT 1 FROM reflection_attempts").fetchone())

    def test_v19_rollback_and_preservation(self):
        with TemporaryDirectory() as folder:
            dbpath=Path(folder)/"core.sqlite"
            with patch("aetheria_m0.store.VERSION",19),closing(Store(dbpath)) as old:
                _,scope=new_conversation(old)
                sid=source(old,scope,new_id(),"我喜欢茶")
                cid=old.memory.extract(scope.character_id,sid)["candidate_id"]
                old.memory.review(scope.character_id,cid,new_id(),dict(action="accept",expected_version=1))
                tables=[r[0] for r in old.db.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
                def snapshot(db):
                    return {t:list(map(tuple,db.execute(f'SELECT rowid,* FROM "{t}" ORDER BY rowid'))) for t in tables}
                before=snapshot(old.db)
            with patch.object(Path,"read_text",return_value=(MIGRATIONS/"020.sql").read_text()+"\nSELECT * FROM missing;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(dbpath)
            with closing(sqlite3.connect(dbpath)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],19)
                self.assertEqual(before,snapshot(db))
                self.assertFalse(db.execute("SELECT 1 FROM sqlite_schema WHERE name='role_observations'").fetchone())
            with closing(Store(dbpath)) as upgraded:
                self.assertEqual(before,snapshot(upgraded.db))
                self.assertFalse(upgraded.db.execute("PRAGMA foreign_key_check").fetchone())
            with patch("aetheria_m0.store.VERSION",19),self.assertRaisesRegex(Rejected,"unsupported_version"):
                Store(dbpath)
