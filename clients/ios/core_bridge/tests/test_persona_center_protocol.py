"""Isolated persona bridge protocol tests with stub Core, not Host acceptance."""
from contextlib import closing
import json
import sqlite3
import unittest

from clients.ios.core_bridge.persona_center import PersonaCenter, STATUS, CURRENT, VERSION, VERSIONS, CANDIDATES, INSPECT, CONTROL, OUTCOME
from aetheria_m0.persona_control_authority import STAMP, WRITE, OUTCOME as CORE_OUTCOME


class Error(Exception):
    def __init__(self, code, status=503):
        super().__init__(code)
        self.status = status


class Core:
    def __init__(self):
        self.calls = []
        self.stamp = dict(permission_version=1, anchor_version=1, persona_version=1, control_revision=0, memory_revision=0)
        self.capability = 1
        self.archived = False
        self.foreign = False
        self.expire = False
        self.invalid = False
        self.malformed = False
        self.outcome = {"outcome":"unknown"}

    def candidate(self):
        ref = dict(memory_id="m", memory_version=1, evidence_id="e", source_event_id="source", conversation_id="chat",
                   turn_id="turn", actor_id="owner-actor", authorized_by="owner-actor", occurred_at=1, received_at=2,
                   preview_number=3, model_cited=0, quote="original observation", content="approved observation")
        return dict(owner_id="owner", character_id="wrong" if self.foreign else "a", id="candidate", field_id="interest", version=1,
                    base_persona_version=1, permission_version=1, status="pending", evidence_state="invalid" if self.invalid else "valid",
                    visibility_scope="character_private", extractor="persona_reflection", edited=False, locked=False,
                    before=None, after={"value":"garden","scene":"home"}, reason="reason", evidence_refs=[ref])

    def _rpc(self, method, **fields):
        self.calls.append((method,fields))
        if method == "owner":
            return {"owner_id":"owner", "persona_review":1,"persona_control_receipts":self.capability}
        if method == STAMP:
            if self.archived:
                raise Error("archived",409)
            return dict(self.stamp)
        if method == "persona_get":
            if self.expire:
                self.stamp["memory_revision"] += 1
            return dict(owner_id="owner",character_id="a",version=1,parent_version=None,restored_from=None,action="initial",created_at=0,
                        candidate_id=None, permission_version=1, paused=False, fields={}, field_origins={},field_changes=[],reason=None,evidence_refs=[],
                        field_schema=[dict(id="interest",field_group="trait",mutability="review_only",visibility_scope="character_private",
                                           value_schema="scoped_text",provenance_policy="user_or_reviewed",evidence_requirements=2,version=1,locked=0)])
        if method == "persona_candidates":
            return {"items":[], "next_cursor":"candidate"} if fields["after"] is None else {"items":[],"next_cursor":None}
        if method == "persona_inspect":
            return self.candidate()
        if method == WRITE:
            self.stamp["control_revision"] += 1
            row = {"action":"pause","version":1,"control_revision":self.stamp["control_revision"]}
            if self.malformed:
                row["content"]="private"
            self.outcome={"outcome":"committed","receipt":row}
            return {"receipt":row}
        if method == CORE_OUTCOME:
            self.assert_digest(fields)
            return self.outcome
        raise AssertionError(method)

    @staticmethod
    def assert_digest(fields):
        assert "change" not in fields and len(fields["payload_sha256"]) == 64


class PersonaProtocolTests(unittest.TestCase):
    def setUp(self):
        self.core=Core()
        self.center=PersonaCenter(self.core,Error)
        self.scope=dict(owner_id="owner",character_id="a",conversation_id="chat")
        self.env=dict(bridge_id="bridge",core_generation="g1")
        self.stamp=dict(self.core.stamp)
        self.command=dict(stamp=self.stamp,request_key="original",change={"action":"pause","expected_persona_version":1,"paused":True})

    def call(self,path,fields,scope=None):
        value={**self.env,**fields}
        self.center.check(path,value)
        return self.center.dispatch(path,value,scope or self.scope)

    def test_capability_stamp_and_current(self):
        self.assertEqual(self.call(STATUS,{})["stamp"],self.stamp)
        state=self.call(CURRENT,{"stamp":self.stamp})["persona"]
        self.assertEqual(state["fields"],{})
        self.assertTrue(state["field_schema"][0]["writable"])
        self.assertNotIn("evidence_refs",state)
        self.core.capability=True
        with self.assertRaisesRegex(Error,"unsupported_persona_center"):
            self.call(STATUS,{})

    def test_stamp_retired_during_read(self):
        self.core.expire=True
        with self.assertRaisesRegex(Error,"version_conflict"):
            self.call(CURRENT,{"stamp":self.stamp})

    def test_short_and_empty_page_keeps_continuation(self):
        first=self.call(CANDIDATES,{"stamp":self.stamp,"cursor":None})
        self.assertEqual(first["items"],[])
        self.assertIsNotNone(first["next_cursor"])
        second=self.call(CANDIDATES,{"stamp":self.stamp,"cursor":first["next_cursor"]})
        self.assertIsNone(second["next_cursor"])
        with self.assertRaisesRegex(Error,"invalid_cursor"):
            self.call(CANDIDATES,{"stamp":self.stamp,"cursor":first["next_cursor"]},dict(self.scope,conversation_id="other"))

    def test_explicit_evidence_and_invalid_content_redaction(self):
        row=self.call(INSPECT,{"stamp":self.stamp,"candidate_id":"candidate"})["candidate"]
        self.assertEqual(row["evidence_refs"][0]["preview_number"],3)
        self.assertFalse(row["evidence_refs"][0]["model_cited"])
        self.assertEqual(row["evidence_refs"][0]["quote"],"original observation")
        summary=self.center.candidate(self.core.candidate(),self.scope,self.stamp)
        self.assertNotIn("reason",summary)
        self.assertNotIn("evidence_refs",summary)
        self.core.invalid=True
        row=self.call(INSPECT,{"stamp":self.stamp,"candidate_id":"candidate"})["candidate"]
        self.assertEqual((row["status"],row["after"],row["reason"],row["evidence_refs"]),("invalid",None,None,[]))
        self.core.foreign=True
        with self.assertRaisesRegex(Error,"invalid_core_persona"):
            self.call(INSPECT,{"stamp":self.stamp,"candidate_id":"candidate"})

    def test_strict_commands_and_capability_do_not_write(self):
        for bad in ({"stamp":{**self.stamp,"control_revision":True}},
                    {"change":{"action":"auto","expected_persona_version":1}},
                    {"change":{"action":"pause","expected_persona_version":2,"paused":True}}):
            with self.subTest(bad=bad), self.assertRaisesRegex(Error,"invalid_request"):
                self.call(CONTROL,{**self.command,**bad})
        self.assertEqual(self.core.calls,[])
        self.assertEqual(self.center.attempts,[])

    def test_outcome_is_content_free_and_never_reissues_control(self):
        before=self.call(OUTCOME,self.command)
        self.assertEqual(before["outcome"],"unknown")
        result=self.call(CONTROL,self.command)
        self.core.archived=True
        historical=self.call(OUTCOME,self.command)
        self.assertEqual(historical["receipt"],result["receipt"])
        self.assertEqual(historical["stamp"],self.stamp)
        self.assertEqual(len([x for x in self.core.calls if x[0]==WRITE]),1)
        for scope in (dict(self.scope,conversation_id="other"),dict(self.scope,character_id="b")):
            with self.assertRaisesRegex(Error,"id_conflict"):
                self.call(OUTCOME,self.command,scope)
        with self.assertRaisesRegex(Error,"id_conflict"):
            self.call(OUTCOME,{**self.command,"change":{**self.command["change"],"paused":False}})

    def test_malformed_receipt_is_not_success(self):
        self.core.malformed=True
        with self.assertRaisesRegex(Error,"invalid_core_persona"):
            self.call(CONTROL,self.command)
        self.assertEqual(self.center.replies,[])

    def test_audit_reconciles_lost_reply_via_read_only_outcome(self):
        result=self.call(CONTROL,self.command)
        self.center.record(CONTROL,{**self.env,**self.command},self.scope,result,dropped=True)
        with closing(sqlite3.connect(":memory:")) as db:
            db.row_factory=sqlite3.Row
            db.execute("CREATE TABLE persona_reviews(seq,owner_id,character_id,request_key,request_hash,action,result)")
            cmd=self.center.commands["original"]
            db.execute("INSERT INTO persona_reviews VALUES (1,'owner','a','original',?,'pause',?)",(cmd["request_hash"],json.dumps({"paused":True,"version":1})))
            self.assertEqual(self.center.audit(db)["persona_unreconciled_committed_keys"],["original"])
            historical=self.call(OUTCOME,self.command)
            self.center.record(OUTCOME,{**self.env,**self.command},self.scope,historical)
            self.assertTrue(self.center.audit(db)["persona_receipts_match_ledger"])
            db.execute("UPDATE persona_reviews SET request_hash='wrong'")
            self.assertFalse(self.center.audit(db)["persona_receipts_match_ledger"])


if __name__ == "__main__":
    unittest.main()
