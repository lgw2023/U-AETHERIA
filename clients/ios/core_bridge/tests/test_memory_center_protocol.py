"""Isolated protocol and SQLite audit tests; no real Host/Core claim."""
from contextlib import closing
import sqlite3
import unittest

from aetheria_m0.store import VERSION

from clients.ios.core_bridge.memory_center import MemoryCenter, STATUS, QUEUE, INSPECT, SEARCH, EVIDENCE, REVIEW, OUTCOME, ZERO, digest


class Error(Exception):
    def __init__(self, code, status=503):
        super().__init__(code)
        self.status = status


class FakeCore:
    def __init__(self):
        self.calls = []
        self.permission = 1
        self.capability = 1
        self.blocked = False
        self.archived = False
        self.foreign = False
        self.bad_receipt = False
        self.bump = False
        self.review_capability = 1
        self.receipt_outcome = {"outcome": "committed", "receipt": {"action": "reject", "status": "rejected", "version": 2}}

    def _conversation_target(self, scope):
        if self.archived:
            raise Error("archived", 409)
        return {}, {"permission_version": self.permission}

    def _rpc(self, method, **args):
        self.calls.append((method, args))
        if method == "owner":
            return {"owner_id": "owner", "assisted_memory": self.capability, "memory_review_receipts": self.review_capability}
        if method in ("memory_inspect", "memory_candidates"):
            row = dict(owner_id="owner", character_id="other" if self.foreign else args["character_id"],
                       id=args.get("candidate_id", "candidate"), version=1, permission_version=1,
                       status="pending", memory_type="fact", topic="drink", blocks=["sensitive"] if self.blocked else [],
                       visibility_scope="character_private", sensitivity="restricted" if self.blocked else "ordinary",
                       content="secret detail", subject_actor_id="actor", conflicts=[], evidence_refs=[{"quote": "private source"}])
            if method == "memory_candidates":
                return {"items": [row], "next_cursor": None}
            return row
        if method == "memory_search":
            return {"items": [dict(id="memory", subject_actor_id="actor", version=1, permission_version=1,
                                   status="active", memory_type="fact", topic="drink", content="tea",
                                   sensitivity="ordinary", visibility_scope="character_private", assisted=True,
                                   evidence_refs=[{"quote": "private source"}])], "next_cursor": None}
        if method == "memory_evidence":
            return {"items": [dict(evidence_id="ev", source_event_id="source", conversation_id="other-chat",
                                   message_id="msg", turn_id="turn", actor_id="actor", history_seq=3, permission_version=1,
                                   suppressed=int(self.blocked), visibility_scope="character_private", source_kind="user", quote="tea")],
                    "next_cursor": None}
        if method == "memory_review_outcome":
            return self.receipt_outcome
        if method == "memory_review_guarded":
            assert args["expected_permission_version"] == self.permission
            assert args["conversation_id"]
            action = args["change"]["action"]
            if self.bump:
                self.permission += 1
            return {"candidate_id": "foreign" if self.bad_receipt else args["target_id"], "version": 2, "status": "rejected"} if action == "reject" else {"memory_id": args["target_id"], "version": 1, "status": "suppressed_local"}
        raise AssertionError(method)


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.core = FakeCore()
        self.center = MemoryCenter(self.core, Error)
        self.scope = {"owner_id": "owner", "character_id": "a", "conversation_id": "a1"}
        self.env = {"bridge_id": "bridge", "core_generation": "g1", "expected_permission_version": 1}
        self.command = {"target_id": "candidate", "request_key": "key", "change": {"action": "reject", "expected_version": 1}}

    def run_route(self, path, value, scope=None):
        scope = scope or self.scope
        value = {**self.env, **value}
        self.center.check(path, value)
        return self.center.dispatch(path, value, scope)

    def reject(self, code, f):
        with self.assertRaisesRegex(Error, "^" + code + "$"):
            f()

    def test_capability_and_permissions(self):
        self.assertEqual(self.run_route(STATUS, {})["permission_version"], 1)
        self.core.capability = True
        self.reject("unsupported_memory_center", lambda: self.run_route(QUEUE, {"cursor": None}))
        self.core.capability = 1
        self.core.review_capability = 0
        self.reject("unsupported_memory_center", lambda: self.run_route(STATUS, {}))
        self.core.review_capability = 1
        self.core.permission = 2
        self.reject("memory_permission_changed", lambda: self.run_route(REVIEW, self.command))
        self.assertFalse(self.center.attempts)

    def test_closed_candidate_hides_text_and_conflicts(self):
        source = self.core._rpc("memory_inspect", character_id="a", candidate_id="candidate")
        source.update(status="accepted", conflicts=[{"kind":"different_value","memory_id":"m","version":1}])
        row = self.center.project_candidate(source, self.scope, 1, "candidate")
        self.assertIsNone(row["content"])
        self.assertEqual(row["conflicts"], [])

    def test_memory_version_retired_during_source_read_does_not_return_first_page(self):
        original = self.core._rpc
        reads = []
        def rpc(method, **args):
            if method == "memory_evidence":
                reads.append(args)
                if len(reads) == 2:
                    raise Error("evidence_unavailable", 409)
            return original(method, **args)
        self.core._rpc = rpc
        self.reject("evidence_unavailable", lambda: self.run_route(EVIDENCE, {
            "target_id":"memory", "target_kind":"memory", "subject_actor_id":"actor", "version":1, "cursor":None}))
        self.assertEqual(len(reads), 2)
        self.assertEqual(reads[0], reads[1])

    def test_invalid_change(self):
        for patch in ({"expected_version": True}, {"action": "extract"}, {"content": "unexpected"}, {"subject_actor_id": "else"}):
            self.reject("invalid_request", lambda: self.run_route(REVIEW, {**self.command, "change": {**self.command["change"], **patch}}))
        self.assertFalse(self.core.calls)

    def test_candidate_redacts_private_evidence_and_blocked_content(self):
        row = self.run_route(INSPECT, {"candidate_id": "candidate"})["candidate"]
        self.assertEqual(row["content"], "secret detail")
        self.assertNotIn("evidence_refs", row)
        self.core.blocked = True
        row = self.run_route(INSPECT, {"candidate_id": "candidate"})["candidate"]
        self.assertIsNone(row["content"])
        self.assertEqual(row["conflicts"], [])
        self.core.foreign = True
        self.reject("invalid_core_memory", lambda: self.run_route(QUEUE, {"cursor": None}))

    def test_search_and_evidence_are_explicit(self):
        search = self.run_route(SEARCH, {"query": {"keyword": "tea", "subject_actor_id": "actor", "memory_type": "fact"}, "cursor": None})
        self.assertNotIn("evidence_refs", search["items"][0])
        self.assertTrue(search["items"][0]["assisted"])
        req = {"target_kind": "memory", "target_id": "memory", "version": 1, "subject_actor_id": "actor", "cursor": None}
        result = self.run_route(EVIDENCE, req)
        self.assertEqual(result["items"][0]["conversation_id"], "other-chat")
        call = next(v for m, v in self.core.calls if m == "memory_evidence")
        self.assertEqual((call["character_id"], call["subject_actor_id"], call["memory_version"]), ("a", "actor", 1))
        self.core.blocked = True
        self.reject("invalid_core_memory", lambda: self.run_route(EVIDENCE, req))
        self.reject("evidence_unavailable", lambda: self.run_route(EVIDENCE, {**req, "target_kind": "candidate", "target_id": "candidate", "subject_actor_id": None}))

    def test_cursor_is_bound_to_scope_query_and_generation(self):
        value = {**self.env, "cursor": None}
        cursor = {"binding": self.center.binding(QUEUE, value, self.scope), "after": "candidate"}
        self.assertEqual(self.center.cursor(QUEUE, {**value, "cursor": cursor}, self.scope), "candidate")
        for scope, env in ((dict(self.scope, character_id="b"), {}), (self.scope, {"core_generation": "g2"})):
            self.reject("invalid_cursor", lambda: self.run_route(QUEUE, {"cursor": cursor, **env}, scope))
        query = {"keyword": "tea", "subject_actor_id": None, "memory_type": None}
        v = {**self.env, "query": query, "cursor": None}
        for raw in ([], {"binding": "f"*64, "after": [True, 0, "m", -1]}, {"binding": "f"*64, "after": [0, [], "m", -1]}):
            self.reject("invalid_cursor", lambda: self.run_route(SEARCH, {"query": query, "cursor": {"binding": self.center.binding(SEARCH, v, self.scope), "after": raw}}))

    def test_review_key_cannot_change_anchor_or_payload(self):
        r = self.run_route(REVIEW, self.command)
        self.assertEqual(r["receipt"], {"candidate_id": "candidate", "version": 2, "status": "rejected"})
        for s in (dict(self.scope, character_id="b"), dict(self.scope, conversation_id="a2")):
            self.reject("id_conflict", lambda: self.run_route(REVIEW, self.command, s))
        self.reject("id_conflict", lambda: self.run_route(REVIEW, {**self.command, "target_id": "other"}))
        self.assertEqual(self.run_route(REVIEW, {**self.command, "core_generation": "g2"}), r)
        self.assertEqual(len(self.center.attempts), 2)

    def test_permission_change_after_write_and_archived_recovery_are_unknown(self):
        self.core.bump = True
        self.reject("memory_permission_changed", lambda: self.run_route(REVIEW, self.command))
        self.assertEqual(len(self.center.replies), 1)
        self.assertNotIn("response_dropped", self.center.replies[0])
        self.core.archived = True
        self.reject("archived", lambda: self.run_route(REVIEW, self.command))
        self.assertEqual(len(self.center.attempts), 1)
        outcome = self.run_route(OUTCOME, self.command)
        self.assertEqual(outcome["receipt"], {"action": "reject", "status": "rejected", "version": 2})
        self.assertEqual(outcome["permission_version"], 1)
        self.assertEqual(len(self.center.attempts), 1)
        self.reject("id_conflict", lambda: self.run_route(OUTCOME, self.command, dict(self.scope, conversation_id="a2")))

    def test_read_only_outcome_does_not_leak_or_retry(self):
        for status in ("unknown", "not_committed"):
            self.core.receipt_outcome = {"outcome": status}
            self.assertEqual(self.run_route(OUTCOME, self.command)["outcome"], status)
        self.core.receipt_outcome = {"outcome": "committed", "receipt": {"action": "reject", "status": "rejected", "version": 2, "content": "secret"}}
        self.reject("invalid_core_memory", lambda: self.run_route(OUTCOME, self.command))
        self.assertFalse(self.center.attempts)
        self.assertTrue(all(method != "memory_review_guarded" for method, _ in self.core.calls))

    def test_audit_lost_reply_then_same_key_recovery(self):
        self.run_route(REVIEW, self.command)
        r = self.center.replies[-1]
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(f"PRAGMA user_version={VERSION}")
            db.execute("CREATE TABLE memory_reviews(owner_id,character_id,request_key,request_hash,action,candidate_id,memory_id,result)")
            import json
            db.execute("INSERT INTO memory_reviews VALUES (?,?,?,?,?,?,?,?)", ("owner", "a", "key", r["request_hash"], "reject", "candidate", None, json.dumps(r["receipt"])))
            for table in ZERO:
                db.execute("CREATE TABLE " + table + "(id)")
            self.center.record(REVIEW, self.command, self.scope, {}, dropped=True)
            self.assertEqual(self.center.audit(db)["memory_unreconciled_committed_keys"], ["key"])
            result = self.run_route(OUTCOME, self.command)
            self.center.record(OUTCOME, {**self.env, **self.command}, self.scope, result)
            self.assertTrue(self.center.audit(db)["memory_receipts_match_ledger"])
            self.assertEqual(len(self.center.attempts), 1)
            self.assertEqual(self.center.audit(db)["memory_schema"], VERSION)
            db.execute("INSERT INTO assisted_recall VALUES (1)")
            self.assertEqual(self.center.audit(db)["memory_counts"]["assisted_recall"], 1)
            db.execute("UPDATE memory_reviews SET request_hash='wrong'")
            self.assertFalse(self.center.audit(db)["memory_receipts_match_ledger"])

    def test_invalid_receipt_and_forget_version(self):
        self.core.bad_receipt = True
        self.reject("invalid_core_memory", lambda: self.run_route(REVIEW, self.command))
        self.assertFalse(self.center.replies)
        result = self.run_route(REVIEW, {"target_id": "memory", "request_key": "forget", "change": {"action": "forget", "expected_version": 1}})
        self.assertEqual(result["receipt"]["status"], "suppressed_local")
        self.assertEqual(result["receipt"]["version"], 1)


if __name__ == "__main__":
    unittest.main()
