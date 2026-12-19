import unittest
from types import SimpleNamespace
from unittest.mock import patch

from aetheria_m0 import typed_memory as typed
from aetheria_m0.assisted_memory import AssistedMemory, hash_text
from aetheria_m0.identity import Rejected, new_id, now_ms, valid_id
from aetheria_m0.memory_commands import command
from aetheria_m0.memory_extraction_v3 import SCHEMA
from aetheria_m0.memory_review_authority import review_payload
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source
from m0.tests.test_memory_extraction_v3 import event


class Ledger(unittest.TestCase):
    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        _, self.scope = new_conversation(self.store)
        self.char = self.scope.character_id
        self.pair = self.scope[:2]
        self.db = self.store.db
        self.mem = self.store.memory
        self.driver = AssistedMemory(SimpleNamespace(store=self.store, schema=True))
        with self.db:
            self.db.execute("INSERT INTO extraction_grants VALUES (?,?,?,?,?,?,?,1)",
                            ("grant", *self.pair, "binding", "{}", "budget", 8))

    def candidate(self, target=None, **changes):
        data = {**event(), **changes}
        del data["schema"]
        text = data["quote"]
        sid = source(self.store, self.scope, new_id(), text)
        with self.db:
            key, attempt = new_id(), new_id()
            self.db.execute("INSERT INTO extraction_attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'admitted',?,?)",
                            (key, attempt, "grant", *self.scope, sid, 0, len(text), hash_text(text),
                             "input", 123, 1, 1, 1, "preview", now_ms(), now_ms()))
            plan = dict(text=text, model="fixture", discovery_rules=SCHEMA, target=target)
            self.driver.save_result(self.scope, dict(attempt_id=attempt, request_key=key, source_event_id=sid), plan, data)
        return self.driver.receipt(self.scope, key)["candidate_id"]

    def review(self, cid, action="accept", **updates):
        d = self.mem.inspect(self.char, cid)["typed"]
        value = dict(stamp=d["stamp"], payload=d["payload"], people={"p1":"new"}, parents=[])
        value.update(updates)
        return dict(action=action, expected_version=1, typed=value)

    def accept(self, cid, **options):
        return self.mem.review(self.char, cid, new_id(), self.review(cid, **options))["memory_id"]

    def get(self, mid):
        return next(i for i in self.store.retrieval.search(self.char, {}, None, 5, owner_review=True)["items"]
                    if i["id"] == mid)

    def forget(self, mid, version=1):
        self.mem.review(self.char, mid, new_id(), dict(action="forget", expected_version=version))

    def test_summary_correction_preserves_only_the_verified_plan_day(self):
        for change in ({}, {"valid_at": 2100000000000}, {"phase": "changed"}, {"action": "改送书"}):
            with self.subTest(change=change):
                mid = self.accept(self.candidate())
                d = self.get(mid)["typed"]
                payload = dict(d["payload"], content="明天请溪禾送花。", **change)
                edit = dict(stamp=d["stamp"], payload=payload, people=d["people"], parents=d["parents"])
                self.mem.review(self.char, mid, new_id(), dict(action="correct", expected_version=1, typed=edit))
                updated = self.get(mid)["typed"]
                before = d["payload"]["valid_at"] - 1
                if change:
                    self.assertNotIn("plan_day", updated)
                    with self.assertRaises(Rejected):
                        typed.closure(self.mem, self.pair, 1, mid, 2, at=before)
                else:
                    self.assertEqual(updated["plan_day"], d["plan_day"])
                    for at in (before, before + 1):
                        typed.closure(self.mem, self.pair, 1, mid, 2, at=at)

    def test_stale_same_text_updates_and_legacy_isolation(self):
        mid = self.accept(self.candidate())
        head = self.get(mid)
        self.assertEqual([], self.store.retrieval.search(self.char, {}, None, 5)["items"])
        with self.assertRaises(Rejected):
            self.store.memory_projection.approved(self.pair, 1, self.mem.owner_actor(), mid, 1)
        with self.assertRaises(Rejected):
            self.store.persona.evaluate(self.char, mid, 1, 1, 1)
        current = self.candidate((mid, 1), phase="completed", modality="asserted")
        stale = self.candidate((mid, 1), phase="cancelled", modality="asserted")
        old = self.review(stale, "update")
        self.accept(current, action="update", people=head["typed"]["people"])
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.mem.review(self.char, stale, new_id(), old)
        self.assertEqual(self.get(mid)["typed"]["people"], head["typed"]["people"])
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT version,phase FROM memory_events ORDER BY version")],
                         [(1, "planned"), (2, "completed")])
        self.assertEqual(self.db.execute("SELECT reason FROM memory_invalidations").fetchone()[0], "superseded")
        self.assertEqual(2, self.db.execute("SELECT count(*) FROM assisted_versions").fetchone()[0])

    def test_atomic_seal_rollback_and_idempotent_guard(self):
        cid = self.candidate()
        args = dict(self.scope._asdict(), target_id=cid, request_key=new_id(),
                    expected_permission_version=1, change=self.review(cid))
        def write():
            return command(self.store, "memory_review_guarded", args, valid_id)
        with patch.object(typed, "write_payload", side_effect=Rejected("interrupt")), self.assertRaises(Rejected):
            write()
        for name in ("memory_items", "memory_source_links", "assisted_versions", "memory_versions", "memory_reviews"):
            self.assertEqual(0, self.db.execute(f"SELECT count(*) FROM {name}").fetchone()[0])
        self.assertFalse(self.db.execute("SELECT 1 FROM memory_subjects WHERE kind='external'").fetchone())
        result = write()
        self.assertEqual(write(), result)
        outcome = dict(args, payload_sha256=review_payload(cid, args["change"]))
        del outcome["target_id"], outcome["change"]
        self.assertEqual(command(self.store, "memory_review_outcome", outcome, valid_id)["outcome"], "committed")
        args["change"]["typed"]["payload"]["content"] = "改动"
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            write()

    def test_legacy_bypass_cross_person_and_stale_source(self):
        cid = self.candidate()
        for change in (dict(action="accept", expected_version=1), dict(action="edit", expected_version=1, content="改"),
                       self.review(cid, stamp="0"*64), self.review(cid, people={"p1": "unbound"})):
            with self.assertRaises(Rejected):
                self.mem.review(self.char, cid, new_id(), change)
        change = self.review(cid)
        with self.db:
            self.db.execute("UPDATE conversation_turns SET withdrawn_at=1")
        with self.assertRaises(Rejected):
            self.mem.review(self.char, cid, new_id(), change)
        self.assertIsNone(self.mem.inspect(self.char, cid)["content"])
        with self.assertRaises(Rejected):
            self.mem.evidence_page(self.char, cid, None, None, 0, 3)

    def test_dependencies_suppression_and_rekey(self):
        a = self.accept(self.candidate())
        b = self.accept(self.candidate(content="第二件事"), parents=[dict(id=a, version=1, role="related")])
        c = self.accept(self.candidate(content="第三件事"), parents=[dict(id=b, version=1, role="context")])
        self.assertEqual(3, len(typed.closure(self.mem, self.pair, 1, c, 1)))
        for mid in (a,b,c):
            with self.db:
                self.db.execute("INSERT INTO assisted_recall VALUES (?,1,?,'recipient','binding',1,1)", (mid, new_id()))
        self.assertEqual(3, len(typed.closure(self.mem, self.pair, 1, c, 1, receipt=("recipient","binding"))))
        with self.db:
            self.db.execute("UPDATE assisted_recall SET enabled=0 WHERE memory_id=?", (a,))
        with self.assertRaises(Rejected):
            typed.closure(self.mem, self.pair, 1, c, 1, receipt=("recipient","binding"))
        self.forget(a)
        with self.assertRaises(Rejected):
            typed.closure(self.mem, self.pair, 1, c, 1)
        self.assertEqual([], self.store.retrieval.search(self.char, {}, None, 5, owner_review=True)["items"])
        self.assertIsNone(self.mem.inspect(self.char, self.candidate())["content"])

    def test_correction_new_version_same_name_is_not_identity(self):
        a, b = [self.get(self.accept(self.candidate())) for _ in range(2)]
        self.assertNotEqual(a["typed"]["people"], b["typed"]["people"])
        d = a["typed"]
        correction = {key:d[key] for key in ("stamp","payload","parents","people")}
        correction["payload"]["content"] = "更正后的委托"
        change = dict(action="correct", expected_version=1, typed=correction)
        self.mem.review(self.char, a["id"], new_id(), change)
        self.assertEqual(self.get(a["id"])["content"], "更正后的委托")
        self.assertEqual(self.get(a["id"])["version"], 2)
        self.assertEqual(self.get(b["id"])["version"], 1)
        with self.assertRaises(Rejected):
            self.mem.review(self.char, a["id"], new_id(), change)
        self.forget(a["id"], 2)
        self.assertEqual(self.get(b["id"])["version"], 1)

    def test_time_and_permission(self):
        mid = self.accept(self.candidate(valid_at=1, invalid_at=2, precision="instant"))
        with self.assertRaises(Rejected):
            typed.closure(self.mem, self.pair, 1, mid, 1, at=now_ms())
        self.assertEqual(self.get(mid)["version"], 1)
        with self.db:
            self.db.execute("UPDATE characters SET permission_version=2")
        self.assertEqual([], self.store.retrieval.search(self.char, {}, None, 5, owner_review=True)["items"])

    def test_person_scope_cas_and_post_forget_distinction(self):
        a = self.accept(self.candidate())
        people = self.get(a)["typed"]["people"]
        unrelated = self.accept(self.candidate(content="另一位同名人"))
        query = dict(memory_id=a, memory_version=1, person=people["p1"])
        def preview():
            return command(self.store, "memory_search", dict(character_id=self.char, query=query), valid_id)
        options = typed.identity_options(self.mem, self.pair, 1)
        self.assertEqual(len({option["person"] for option in options}), 2)
        change = dict(action="forget", expected_version=1, person_impact=preview())
        b = self.accept(self.candidate(content="共同事项"), people=people, parents=[dict(id=a,version=1,role="identity")])
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.mem.review(self.char, a, new_id(), change)
        change["person_impact"] = preview()
        self.assertEqual({a, b}, {item["memory_id"] for item in change["person_impact"]["items"]})
        self.mem.review(self.char, a, new_id(), change)
        self.assertEqual([unrelated], [item["id"] for item in
                         self.store.retrieval.search(self.char, {}, None, 5, owner_review=True)["items"]])
        self.assertEqual(self.db.execute("SELECT count(*) FROM memory_tombstones").fetchone()[0], 2)
        cid = self.candidate(content="新的活动", quote="溪禾明天画水彩。")
        with self.assertRaises(Rejected):
            self.accept(cid)
        self.accept(cid, distinct=True)
        self.assertFalse(self.db.execute("SELECT 1 FROM memory_subjects WHERE label='溪禾'").fetchone())

    def test_completed_correction(self):
        self.check_terminal_correction("completed")

    def test_cancelled_correction(self):
        self.check_terminal_correction("cancelled")

    def check_terminal_correction(self, phase):
        mid = self.accept(self.candidate(phase=phase, modality="asserted"))
        old = self.get(mid)["typed"]
        child = self.accept(self.candidate(content="child"), parents=[dict(id=mid, version=1, role="context")])
        with self.db:
            for key in (mid, child):
                self.db.execute("INSERT INTO assisted_recall VALUES (?,1,?,'recipient','binding',1,1)",
                                (key, new_id()))
        fields = dict(quote="更正溪禾明天的花束颜色。", content="更正花束颜色", modality="corrected")
        cid = self.candidate((mid, 1), phase=phase, **fields)
        opts = dict(action="update", people=old["people"], corrects=old["stamp"])
        for override in (dict(corrects="0"*64), dict(parents=[dict(id=child, version=1, role="context")]),
                         dict(payload=old["payload"])):
            with self.assertRaises(Rejected):
                self.accept(cid, **{**opts, **override})
        with self.assertRaises(Rejected):
            self.accept(cid, action="update")
        with self.assertRaises(Rejected):
            self.accept(self.candidate((mid, 1), phase="planned", **fields), **opts)
        self.assertEqual(self.accept(cid, **opts), mid)
        current = self.get(mid)["typed"]
        self.assertEqual(current["payload"]["phase"], phase)
        self.assertNotEqual(current["evidence"], old["evidence"])
        self.assertFalse(self.db.execute("SELECT 1 FROM assisted_recall WHERE enabled").fetchone())
        def allowed(key, version):
            return typed.closure(self.mem, self.pair, 1, key, version, receipt=("recipient", "binding"))
        with self.assertRaises(Rejected):
            allowed(mid, 2)
        with self.db:
            self.db.execute("INSERT INTO assisted_recall VALUES (?,2,?,'recipient','binding',1,1)", (mid, new_id()))
        self.assertTrue(allowed(mid, 2))
        for key in (mid, child):
            with self.assertRaises(Rejected):
                allowed(key, 1)
        self.forget(mid, 2)
        with self.assertRaises(Rejected):
            allowed(mid, 2)

    def test_terminal_requires_correction_and_cannot_reopen_as_update(self):
        mid = self.accept(self.candidate(phase="cancelled", modality="asserted"))
        with self.assertRaisesRegex(Rejected, "memory_conflict"):
            self.accept(self.candidate((mid, 1)), action="update")
        self.assertEqual(self.get(mid)["version"], 1)

    def test_revocation_does_not_resurrect_child_and_exact_check_follows_parent(self):
        a = self.accept(self.candidate())
        b = self.accept(self.candidate(content="衍生"), parents=[dict(id=a, version=1, role="context")])
        def invalid():
            return self.store.memory_projection.invalidations(self.pair, 1, self.mem.owner_actor(), b, 1, now_ms())
        self.assertFalse(invalid())
        with self.db:
            for mid in (a, b):
                self.db.execute("INSERT INTO assisted_recall VALUES (?,1,?,'recipient','binding',1,1)", (mid,new_id()))
            typed.revoke(self.db, self.pair, a, 1)
            self.db.execute("UPDATE assisted_recall SET enabled=1 WHERE memory_id=?", (a,))
        with self.assertRaises(Rejected):
            typed.closure(self.mem, self.pair, 1, b, 1, receipt=("recipient", "binding"))
        self.forget(a)
        self.assertTrue(invalid())


    def test_depth_is_checked_before_review_and_rolls_back(self):
        parent = self.accept(self.candidate())
        for n in range(2, 9):
            parent = self.accept(self.candidate(content=f"阶段 {n}"),
                                 parents=[dict(id=parent, version=1, role="context")])
        cid = self.candidate(content="过深")
        with self.assertRaises(Rejected):
            self.accept(cid, parents=[dict(id=parent, version=1, role="context")])
        self.assertEqual(self.mem.inspect(self.char, cid)["status"], "pending")
        self.assertEqual(8, self.db.execute("SELECT count(*) FROM memory_reviews").fetchone()[0])
