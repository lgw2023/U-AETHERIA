"""A25 contract, migration and scope regressions using only synthetic source records."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0 import assisted_claim as policy
from aetheria_m0.core import Core, valid_id
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.live_integration import configure
from m0.tests.test_identity_conversation import MIGRATIONS, new_conversation
from m0.tests.test_memory import source

CASES = Path(__file__).with_name("assisted_memory_cases.json")


def observe(case):
    try:
        text = policy.selection(case["source"], 0, len(case["source"]))
    except Rejected:
        return "blocked_before_send"
    payload = dict(kind="no_candidate")
    if "value" in case:
        payload = dict(kind="fact", topic=case["topic"], value=case["value"], quote=case.get("quote",text),
                       qualifiers=case.get("qualifiers",[]), **case.get("extra",{}))
    try:
        return "candidate" if policy.result(json.dumps(payload),text) else "no_candidate"
    except Rejected:
        return "invalid_output"


class AssistedTests(unittest.TestCase):
    def test_annotated_cases(self):
        for case in json.loads(CASES.read_text()):
            with self.subTest(case=case):
                self.assertEqual(observe(case), case["expected"])

    def test_contract_limits_and_source_crop(self):
        for raw in ('{"kind":"fact","kind":"no_candidate"}','[{"kind":"no_candidate"}]',
                    '{"kind":"no_candidate","reason":"text"}','x'*4097):
            with self.assertRaisesRegex(Rejected,"invalid_output"):
                policy.result(raw,"我喝柠檬茶。")
        multi = "我早餐喝豆浆，我晚餐喝拿铁。"
        self.assertEqual(policy.selection(multi,7,len(multi)),"我晚餐喝拿铁。")
        safe = "我" + "喝" * 999
        self.assertEqual(policy.selection(safe,0,len(safe)),safe)
        for text,start,end in ((safe+"茶",0,1001),("他说我喜欢咖啡。",2,8),("我朋友说：“有啊。我喜欢茶。”",9,14),
                               ("如果我总喝茶。",2,7),("我想喝\u202e茶。",0,6)):
            with self.assertRaises(Rejected):
                policy.selection(text,start,end)

    def test_local_decision_and_source_scope(self):
        with TemporaryDirectory() as folder, closing(Store(Path(folder)/"core.sqlite")) as store:
            root = Path(folder)
            cfg = configure(root,SimpleNamespace(server_port=8111))
            with patch.dict(os.environ,{cfg["credential_ref"]:"synthetic"}):
                core = Core(SimpleNamespace(state=root,adapter="live"),store)
                core.runtime_state = "ready"
                _, scope = new_conversation(store)
                service = core.assisted
                def preview(event,text):
                    return service.command(scope,"assisted_preview",dict(scope._asdict(),source_event_id=event,
                        start=0,end=len(text),renderer_pid=os.getpid(),request_key="preview-one"),valid_id)
                text = "我喜欢茶"
                event = source(store,scope,"closed",text)
                candidate = store.memory.extract(scope.character_id,event)["candidate_id"]
                for action in ("pending","rejected"):
                    with self.assertRaisesRegex(Rejected,"source_already_reviewed"):
                        preview(event,text)
                    if action == "pending":
                        store.memory.review(scope.character_id,candidate,"reject",dict(action="reject",expected_version=1))
                text = "我现在喜欢冰拿铁。"
                event = source(store,scope,"natural",text)
                original = store.memory.extract(scope.character_id,event)
                self.assertIsNone(original["candidate_id"])
                plan = preview(event,text)
                self.assertFalse(plan["authorized"])
                service.command(scope,"assisted_authorize",dict(scope._asdict(),review=plan["review"],max_calls=4),valid_id)
                self.assertTrue(preview(event,text)["authorized"])
                self.assertEqual(store.memory.extract(scope.character_id,event),original)
                with self.assertRaises(Rejected):
                    other = store.conversations.scope(scope.character_id,store.conversations.create(scope.character_id)["conversation_id"])
                    service.source(other,event)
                for kind in ("assistant",):
                    bad = source(store,scope,kind,text,kind=kind)
                    with self.assertRaises(Rejected):
                        service.source(scope,bad)
                service.command(scope,"assisted_disable",scope._asdict(),valid_id)
                self.assertFalse(preview(event,text)["authorized"])
                self.assertFalse(store.db.execute("SELECT 1 FROM extraction_attempts").fetchone())

    def test_v18_migration_and_rollback(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"v18.sqlite"
            with patch("aetheria_m0.store.VERSION",18), closing(Store(path)) as old:
                _,scope = new_conversation(old)
                sid = source(old,scope,"first","我喜欢茶")
                cid = old.memory.extract(scope.character_id,sid)["candidate_id"]
                old.memory.review(scope.character_id,cid,"owner-review",dict(action="accept",expected_version=1))
                tables = [r[0] for r in old.db.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
                def snapshot(db):
                    return {name:list(map(tuple,db.execute(f'SELECT rowid,* FROM "{name}" ORDER BY rowid'))) for name in tables}
                expected = snapshot(old.db)
            with patch.object(Path,"read_text",return_value=(MIGRATIONS/"019.sql").read_text()+"\nSELECT * FROM missing;"):
                with self.assertRaises(sqlite3.OperationalError):
                    Store(path)
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],18)
                self.assertEqual(snapshot(db),expected)
                self.assertFalse(db.execute("SELECT 1 FROM sqlite_schema WHERE name='extraction_grants'").fetchone())
            with closing(Store(path)) as upgraded:
                self.assertEqual(snapshot(upgraded.db),expected)
                self.assertFalse(upgraded.db.execute("PRAGMA foreign_key_check").fetchall())
            with patch("aetheria_m0.store.VERSION",18), self.assertRaisesRegex(Rejected,"unsupported_version"):
                Store(path)
