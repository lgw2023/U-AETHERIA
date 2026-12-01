"""Daily local social use, original receipts, source time and v17 continuity."""
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from aetheria_m0.core import valid_id
from aetheria_m0.history import build, snapshot_live
from aetheria_m0.identity import Rejected
from aetheria_m0.memory_extractor import Source, admitted_claim
from aetheria_m0.social_signals import DAILY_POLICY, DAILY_TTL, TEST_WINDOWS
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import MIGRATIONS, new_conversation
from m0.tests.test_memory import source


def approved(store, scope, texts, *, action="accept"):
    candidates = []
    for text in texts:
        event = source(store, scope, uuid4().hex, text)
        candidates.append(store.memory.extract(scope.character_id, event)["candidate_id"])
    if not candidates[0] or len(set(candidates)) != 1:
        raise AssertionError(candidates)
    return store.memory.review(scope.character_id, candidates[0], uuid4().hex,
                               {"action":action,"expected_version":1})["memory_id"]


class DailyTests(TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name)/"db"
        self.store = Store(self.path)
        self.addCleanup(lambda:self.store.close())
        self.card, self.scope = new_conversation(self.store)
        self.binding = dict(owner_id=self.scope.owner_id, character_id=self.scope.character_id)

    def apply(self, domain, action, version, key=None, **data):
        return self.store.social_companion.command("social_apply", {
            **self.binding,"permission_version":1,"request_key":key or uuid4().hex,"domain":domain,
            "change":dict(action=action,expected_version=version,**data)},valid_id)

    def evaluate(self, domain, item, version=0, memory_version=1, **extra):
        return self.apply(domain,"evaluate",version,memory_id=item,memory_version=memory_version,allow=True,**extra)

    def test_aliases_are_whole_owner_statements_with_legacy_interpretation(self):
        text = "我们一起完成了阅读计划"
        def claim(s, version="zh-explicit-4"):
            return admitted_claim(Source("user","owner",s,None), version)
        self.assertEqual(claim("请记住，"+text+"。").content,"共同完成：读书计划")
        self.assertIsNone(claim(text,"zh-fixture-3"))
        self.assertEqual(claim("我们完成了读书计划","zh-fixture-3"),claim(text))
        for s in ("我猜"+text,"可能"+text,"他和你一起完成了阅读计划","我们没有完成阅读计划","", "不想聊天"):
            self.assertIsNone(claim(s))
        self.assertEqual(claim(text+"，密码12345").sensitivity,"restricted")

    def test_stop_invalidates_cognitive_and_proactive_refs_across_restart(self):
        item = approved(self.store,self.scope,["我们一起完成了阅读计划"])
        cid = self.evaluate("emotion",item)["candidate_id"]
        self.apply("emotion","accept",0,candidate_id=cid)
        self.assertFalse(self.store.social_companion.snapshot(self.scope[:2],1,True,True))
        self.apply("emotion","use",0,enabled=True)
        frozen = self.store.social_companion.snapshot(self.scope[:2],1,True,True)
        scope = dict(**self.binding,permission_version=1)
        self.assertEqual(frozen["expression"]["state"],"engaged")
        _, previous = build(self.store,self.scope,include_social=True)
        self.assertTrue(snapshot_live(self.store,self.scope,previous))
        original = self.apply("emotion","stop",1,key="stop-1")
        self.assertEqual(self.apply("emotion","stop",1,key="stop-1"),original)
        with self.assertRaisesRegex(Rejected,"id_conflict"):
            self.apply("emotion","stop",2,key="stop-1")
        self.store.close()
        self.store = Store(self.path)
        self.assertFalse(snapshot_live(self.store,self.scope,previous))
        self.assertFalse(self.store.social_companion.live(scope,frozen))
        row = self.store.emotion.project(self.scope.character_id)
        self.assertEqual((row["state"],row["version"],row["validity"]),("unknown",2,"stopped"))
        self.assertEqual(self.evaluate("emotion",item,2)["candidate_id"],cid)
        self.assertEqual(self.store.emotion.inspect(self.scope.character_id,cid)["invalidations"],["stopped"])
        self.assertEqual(self.store.emotion.audit(self.scope.character_id,0,12)["items"][-1]["action"],"stop")
        fresh = approved(self.store,self.scope,["我们一起散完了步"],action="update")
        new = self.evaluate("emotion",fresh,2,memory_version=2)["candidate_id"]
        self.assertNotEqual(new,cid)
        self.apply("emotion","accept",2,candidate_id=new)
        self.assertEqual(self.store.emotion.project(self.scope.character_id)["state"],"settled")
        self.assertFalse(snapshot_live(self.store,self.scope,previous))

    def test_daily_deadline_latches_at_rejected_accept_and_after_restart(self):
        item = approved(self.store,self.scope,["我们一起散完了步"])
        cid = self.evaluate("emotion",item)["candidate_id"]
        row = self.store.emotion.inspect(self.scope.character_id,cid)
        self.assertEqual(row["valid_until"], row["observed_at"]+DAILY_TTL)
        self.store.emotion.clock = lambda:row["valid_until"]
        with self.assertRaisesRegex(Rejected,"expired"):
            self.apply("emotion","accept",0,candidate_id=cid)
        self.store.close()
        self.store = Store(self.path)
        self.store.emotion.clock = lambda:row["observed_at"]+1
        self.assertEqual(self.store.emotion.inspect(self.scope.character_id,cid)["status"],"expired")
        with self.assertRaisesRegex(Rejected,"expired"):
            self.apply("emotion","accept",0,candidate_id=cid)
        with self.assertRaisesRegex(Rejected,"invalid_request"):
            self.store.emotion.evaluate(self.scope.character_id,self.card["actor_id"],item,1,1,0,DAILY_POLICY,1)

    def test_independent_sources_receipt_conflicts_and_purpose_revocation(self):
        item = approved(self.store,self.scope,["我们一起核对了分工，也都完成了约定的任务","我们核对过分工，也都按约定完成了任务"])
        cid = self.evaluate("relationship",item,dimension="familiarity",key="eval")["candidate_id"]
        self.assertEqual(self.evaluate("relationship",item,dimension="familiarity",key="eval")["candidate_id"],cid)
        self.apply("relationship","accept",0,candidate_id=cid)
        self.apply("relationship","use",0,enabled=True)
        service = self.store.social_companion
        frozen = service.snapshot(self.scope[:2],1,True,True)
        event = dict(**self.binding,permission_version=1)
        self.assertEqual(set(frozen),{"wording"})
        self.assertTrue(service.live(event,frozen))
        self.assertFalse(service.snapshot(self.scope[:2],1,False,True))
        self.apply("relationship","use",1,enabled=False)
        self.apply("relationship","use",2,enabled=True)
        self.assertFalse(service.live(event,frozen))
        frozen = service.snapshot(self.scope[:2],1,True,True)
        self.apply("relationship","correct",1,dimension="familiarity")
        self.assertFalse(service.live(event,frozen))
        self.assertFalse(service.snapshot(self.scope[:2],1,True,True))
        self.assertEqual(self.evaluate("relationship",item,2,dimension="familiarity")["candidate_id"],cid)
        other, other_scope = new_conversation(self.store)
        self.assertFalse(service.snapshot(other_scope[:2],1,True,True))
        with self.assertRaisesRegex(Rejected,"not_found"):
            service.command("social_receipt",dict(owner_id=self.scope.owner_id,character_id=other["character_id"],
                                                 request_key="eval"),valid_id)
        self.store.identity.set_state(self.scope.character_id,"archived",1,self.store.withdraw_queued)
        self.store.identity.set_state(self.scope.character_id,"active",2,self.store.withdraw_queued)
        self.assertFalse(service.settings(self.scope[:2],3)["wording"]["enabled"])

    def test_two_individually_reviewed_rounds_preserve_the_first_version(self):
        item = approved(self.store,self.scope,["我们一起核对了分工，也都完成了约定的任务"])
        self.assertEqual(self.evaluate("relationship",item,dimension="trust")["status"],"insufficient_evidence")
        first = self.store.memory.evidence(self.scope[:2],memory=item,version=1)
        self.assertEqual(len(first),1)
        self.assertEqual(item,approved(self.store,self.scope,["我们核对过分工，也都按约定完成了任务"]))
        self.assertEqual(self.store.memory.evidence(self.scope[:2],memory=item,version=1),first)
        cid = self.evaluate("relationship",item,memory_version=2,dimension="trust")["candidate_id"]
        refs = self.store.relationship.inspect(self.scope.character_id,cid)["evidence_refs"]
        self.assertEqual(len({ref["turn_id"] for ref in refs}),2)
        self.assertEqual({ref["memory_version"] for ref in refs},{2})

    def test_profile_selection_only_retires_permissions(self):
        service = self.store.social_companion
        def bind(selection):
            service.command("social_select_profile",dict(owner_id=self.scope.owner_id,selection=selection),valid_id)
        bind("first")
        self.apply("relationship","use",0,enabled=True)
        bind("first")
        self.assertTrue(service.settings(self.scope[:2],1)["wording"]["enabled"])
        bind("other")
        bind("first")
        self.assertFalse(service.settings(self.scope[:2],1)["wording"]["enabled"])

    def test_v17_migration_rows_rowids_and_rollback(self):
        path = self.path.with_name("old")
        with patch("aetheria_m0.store.VERSION",17), closing(Store(path,emotion_policies=TEST_WINDOWS)) as old:
            card, scope = new_conversation(old)
            item = approved(old,scope,["我们完成了散步"])
            cid = old.emotion.evaluate(scope.character_id,card["actor_id"],item,1,1,0,"window_hold",60_000)["candidate_id"]
            old.emotion.review(scope.character_id,"old-accept",dict(action="accept",expected_version=0,candidate_id=cid))
            item = approved(old,scope,["我们共同核对了分工并各自兑现约定"]*2)
            cid = old.relationship.evaluate(scope.character_id,old.memory.owner_actor(),"character_private",
                                             "familiarity",item,1,1,0)["candidate_id"]
            old.relationship.review(scope.character_id,"original",dict(action="accept",expected_version=0,candidate_id=cid))
            tables = [r[0] for r in old.db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
            def rows(db):
                return {t:list(map(tuple,db.execute(f'SELECT rowid,* FROM "{t}" ORDER BY rowid'))) for t in tables}
            before = rows(old.db)
        with patch.object(Path,"read_text",return_value=(MIGRATIONS/"018.sql").read_text()+"\nSELECT * FROM injected_failure;"):
            with self.assertRaises(sqlite3.OperationalError):
                Store(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],17)
            self.assertEqual(rows(db),before)
        with closing(Store(path)) as upgraded:
            self.assertEqual(rows(upgraded.db),before)
            self.assertFalse(upgraded.db.execute("PRAGMA foreign_key_check").fetchall())
            self.assertEqual(upgraded.emotion.project(scope.character_id)["state"],"unknown")
            self.assertFalse(upgraded.social_companion.snapshot(scope[:2],1,True,True))
