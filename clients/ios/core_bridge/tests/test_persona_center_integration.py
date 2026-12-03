"""Real owned Host/Core HTTP persona regressions (Mac execution required)."""
from contextlib import closing
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

from aetheria_m0.store import VERSION as SCHEMA_VERSION
from clients.ios.core_bridge import BridgeError, CoreBridge
from clients.ios.core_bridge.persona_center import STATUS, CURRENT, VERSION, VERSIONS, CANDIDATES, INSPECT, CONTROL, OUTCOME, ROUTES
from clients.ios.core_bridge.role_selection import CHARACTERS, CONVERSATIONS, SESSION
from clients.ios.core_bridge.memory_center import ZERO

ENVELOPE = ("bridge_id", "core_generation", "character_id", "conversation_id")


class PersonaHTTPBoundaryTests(unittest.TestCase):
    def test_opt_in_and_exact_role_anchor(self):
        with tempfile.TemporaryDirectory(prefix="ios12-boundary-") as folder:
            d = Path(folder)
            old = CoreBridge(output_directory=d, multi_conversation=True, role_selection=True)
            for path in ROUTES:
                with self.assertRaises(BridgeError) as caught:
                    old._check_body(path, {})
                self.assertEqual(caught.exception.status, 404)
            for kwargs in ({"persona_center": True}, {"multi_conversation": True, "role_selection": True, "persona_center": 1},
                           {"multi_conversation": True, "role_selection": True, "drop_persona_response": True}):
                with self.assertRaises(BridgeError):
                    CoreBridge(output_directory=d, **kwargs)
            bridge = CoreBridge(output_directory=d, multi_conversation=True, role_selection=True, persona_center=True)
            bridge._scope = {"owner_id": "owner", "character_id": "a", "conversation_id": "a1"}
            scope = {"bridge_id": bridge.bridge_id, "core_generation": "g1", "character_id": "a", "conversation_id": "a1"}
            bridge._check_body(STATUS, scope)
            for change, code in (({"owner_id": "owner"}, 400), ({"character_id": "b"}, 403),
                                 ({"conversation_id": "a2"}, 403), ({"bridge_id": "other"}, 403)):
                with self.assertRaises(BridgeError) as caught:
                    bridge._check_body(STATUS, {**scope, **change})
                self.assertEqual(caught.exception.status, code)
            self.assertFalse(bridge._persona.attempts)


class PersonaCenterIntegrationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="ios12-core-")
        self.addCleanup(folder.cleanup)
        self.bridge = CoreBridge(output_directory=Path(folder.name), multi_conversation=True, role_selection=True, persona_center=True)
        self.bridge.start()
        self.addCleanup(self.bridge.close)
        self.config = self.bridge.launch_configuration()
        session = self.ok("/ios04/session")
        self.a = {k: session[k] for k in ENVELOPE}
        self.owner = session["owner_id"]

    def request(self, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", int(self.config["base_url"].rsplit(":", 1)[1]), timeout=8)
        try:
            connection.request("GET" if body is None else "POST", path, None if body is None else json.dumps(body).encode(),
                               {"Authorization": "Bearer " + self.config["token"], "Content-Type": "application/json"})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def ok(self, path, body=None):
        status, result = self.request(path, body)
        self.assertEqual(status, 200, result)
        return result

    def reject(self, path, body, code, status=409):
        self.assertEqual(self.request(path, body), (status, {"error": {"code": code}}))

    def stamp(self, scope=None):
        return self.ok(STATUS, scope or self.a)["stamp"]

    def command(self, action, *, scope=None, **fields):
        scope = scope or self.a
        stamp = self.stamp(scope)
        return {**scope, "stamp":stamp, "request_key":uuid.uuid4().hex,
                "change":{"action":action, "expected_persona_version":stamp["persona_version"], **fields}}

    def current(self, scope=None):
        scope = scope or self.a
        return self.ok(CURRENT, {**scope, "stamp":self.stamp(scope)})["persona"]

    def lifecycle(self, state):
        c = self.a["character_id"]
        profile = self.bridge._rpc("character_get", character_id=c)
        return self.bridge._rpc("character_archive" if state == "archived" else "character_restore",
                                character_id=c, expected_version=profile["version"])

    def select(self, role_id, conversation_id):
        roles = self.ok(CHARACTERS, {**self.a, "cursor":None})["characters"]["items"]
        role = next(row for row in roles if row["character_id"] == role_id)
        fields = {"target_character_id":role_id, "expected_permission_version":role["permission_version"],
                  "expected_profile_version":role["profile_version"]}
        page = self.ok(CONVERSATIONS, {**self.a, **fields, "cursor":None})["conversations"]["items"]
        chat = next(row for row in page if row["conversation_id"] == conversation_id)
        self.ok(SESSION, {**self.a, **fields, "target_conversation_id":conversation_id,
                          "expected_version":chat["version"], "expected_metadata_revision":chat["metadata_revision"]})
        return {**self.a, "character_id":role_id, "conversation_id":conversation_id}

    def ledger(self, cmd):
        with closing(sqlite3.connect((self.bridge._state / "core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            return db.execute("SELECT seq,action,result FROM persona_reviews WHERE (owner_id,character_id,request_key)=(?,?,?)",
                              (self.owner,cmd["character_id"],cmd["request_key"])).fetchall()

    def complete(self, scope, text):
        op=uuid.uuid4().hex
        self.ok("/ios04/submit",{**scope,"operation":op,"text":text})
        deadline=time.monotonic()+10
        while time.monotonic()<deadline:
            if self.ok("/ios04/snapshot",{**scope,"operation":op})["operation"]["turn_state"]=="completed":
                break
            time.sleep(0.03)
        else:
            self.fail("Owned synthetic turn did not complete")
        rows=self.ok("/ios04/history",{**scope,"cursor":None})["history"]["items"]
        return next(row["source_event_id"] for row in rows if row["operation"]==op and row["kind"]=="user")

    def assert_audit(self):
        report=self.bridge.audit()
        self.assertTrue(report["persona_receipts_match_ledger"])
        self.assertFalse(report["persona_reads_truncated"] or report["persona_replies_truncated"])
        self.assertEqual(report["persona_schema"],SCHEMA_VERSION)
        with closing(sqlite3.connect((self.bridge._state/"core.sqlite").as_uri()+"?mode=ro",uri=True)) as db:
            for table in ZERO:
                self.assertEqual(db.execute("SELECT count(*) FROM "+table).fetchone()[0],0,table)
            self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_lost_control_and_legacy_lock_pause_revision_and_history(self):
        self.assertEqual(self.current()["fields"],{})
        cmd=self.command("pause",paused=True)
        stale=self.command("lock",field_id="interest",locked=True)
        self.bridge._drop_persona_response=True
        with self.assertRaises(http.client.RemoteDisconnected):
            self.request(CONTROL,cmd)
        self.assertEqual(len(self.ledger(cmd)),1)
        self.assertFalse(self.bridge.audit()["persona_receipts_match_ledger"])
        historical=self.ok(OUTCOME,cmd)
        self.assertEqual(historical["receipt"]["action"],"pause")
        self.assertEqual(historical["outcome"],"committed")
        self.assertTrue(self.current()["paused"])
        self.bridge._rpc("persona_control",character_id=self.a["character_id"],request_key="legacy-pause",
                         change={"action":"pause","expected_persona_version":1,"paused":False})
        self.assertFalse(self.current()["paused"])
        self.assertEqual(self.stamp()["persona_version"],1)
        self.reject(CONTROL,stale,"version_conflict")
        self.assertFalse(self.ledger(stale))
        edit=self.command("edit",field_id="interest",value={"value":"散步","scene":"户外"})
        self.assertEqual(self.ok(CONTROL,edit)["receipt"]["version"],2)
        self.assertEqual(self.current()["fields"]["interest"]["value"],"散步")
        rollback=self.command("rollback",target_version=1)
        self.assertEqual(self.ok(CONTROL,rollback)["receipt"]["version"],3)
        self.assertEqual(self.current()["fields"],{})
        old=self.ok(VERSION,{**self.a,"stamp":self.stamp(),"version":2})["persona"]
        self.assertEqual(old["fields"]["interest"]["value"],"散步")
        self.assertEqual([r["version"] for r in self.ok(VERSIONS,{**self.a,"stamp":self.stamp(),"cursor":None})["items"]],[1,2,3])
        self.lifecycle("archived")
        self.assertEqual(self.ok(OUTCOME,cmd)["receipt"],historical["receipt"])
        self.lifecycle("active")
        self.assertEqual(self.ok(OUTCOME,cmd)["receipt"],historical["receipt"])
        self.assert_audit()

    def test_permission_race_returns_exact_409_and_no_control(self):
        cmd=self.command("pause",paused=True)
        self.assertEqual(self.ok(OUTCOME,cmd)["outcome"],"unknown")
        rpc=self.bridge._rpc
        def schedule(method,**fields):
            if method=="persona_control_guarded":
                self.lifecycle("archived")
                self.lifecycle("active")
            return rpc(method,**fields)
        with patch.object(self.bridge,"_rpc",side_effect=schedule):
            self.reject(CONTROL,cmd,"persona_permission_changed")
        self.assertEqual(self.stamp()["permission_version"],3)
        self.assertFalse(self.current()["paused"])
        self.assertEqual(self.ledger(cmd),[])
        self.assertEqual(self.ok(OUTCOME,cmd)["outcome"],"not_committed")
        self.assert_audit()

    def test_real_candidate_evidence_and_scope_and_suppressed_rollback(self):
        c=self.a["character_id"]
        second=self.bridge._rpc("conversation_create",character_id=c)["conversation_id"]
        a2=self.select(c,second)
        refs=[self.complete(s,"我们完成了散步") for s in (self.a,a2)]
        ids=[self.bridge._rpc("memory_extract",owner_id=self.owner,character_id=c,source_event_id=ref,allow=True)["candidate_id"] for ref in refs]
        self.assertEqual(ids[0],ids[1])
        memory=self.bridge._rpc("memory_review",owner_id=self.owner,character_id=c,target_id=ids[0],request_key="memory-accept",
                                change={"action":"accept","expected_version":1})["memory_id"]
        candidate=self.bridge._rpc("persona_evaluate",owner_id=self.owner,character_id=c,memory_id=memory,memory_version=1,
                                   permission_version=1,expected_persona_version=1,allow=True)["candidate_id"]
        self.assertIsNotNone(candidate)
        rows=self.ok(CANDIDATES,{**self.a,"stamp":self.stamp(),"cursor":None})["items"]
        self.assertEqual([r["id"] for r in rows],[candidate])
        self.assertNotIn("reason",rows[0])
        detail=self.ok(INSPECT,{**self.a,"stamp":self.stamp(),"candidate_id":candidate})["candidate"]
        self.assertEqual({r["source_event_id"] for r in detail["evidence_refs"]},set(refs))
        edit=self.command("edit_candidate",candidate_id=candidate,expected_candidate_version=1,value={"value":"散步","scene":"户外"})
        self.assertEqual(self.ok(CONTROL,edit)["receipt"]["candidate_version"],2)
        accept=self.command("accept",candidate_id=candidate,expected_candidate_version=2)
        receipt=self.ok(CONTROL,accept)["receipt"]
        self.assertEqual(self.current()["fields"],self.current(a2)["fields"])
        self.assertIn("habit",self.current()["fields"])
        self.reject(OUTCOME,{**accept,**a2},"id_conflict")
        role=self.bridge._rpc("character_create",profile={"display_name":"IOS12 B"})
        chat=self.bridge._rpc("conversation_create",character_id=role["character_id"])
        other=self.select(role["character_id"],chat["conversation_id"])
        self.assertEqual(self.current(other)["fields"],{})
        self.reject(INSPECT,{**other,"stamp":self.stamp(other),"candidate_id":candidate},"not_found",404)
        self.reject(OUTCOME,{**accept,**other},"id_conflict")
        old=self.command("rollback",target_version=2)
        self.bridge._rpc("memory_review",owner_id=self.owner,character_id=c,target_id=memory,request_key="memory-forget",
                         change={"action":"forget","expected_version":1})
        self.reject(CONTROL,old,"version_conflict")
        self.assertEqual(self.current()["fields"],{})
        detail=self.ok(INSPECT,{**self.a,"stamp":self.stamp(),"candidate_id":candidate})["candidate"]
        self.assertEqual((detail["after"],detail["reason"],detail["evidence_refs"]),(None,None,[]))
        self.ok(CONTROL,self.command("rollback",target_version=2))
        self.assertEqual(self.current()["fields"],{})
        self.assertEqual(self.ok(OUTCOME,accept)["receipt"],receipt)
        self.assert_audit()


if __name__ == "__main__":
    unittest.main()
