"""Isolated SQLite transaction tests of the new authority, not Store acceptance."""
from pathlib import Path
import json
import re
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from aetheria_m0.identity import Rejected
from aetheria_m0.persona_control_authority import STAMP, WRITE, OUTCOME, command, digest


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", value) is not None


class Fixture:
    owner_id = "owner"

    def __init__(self, path):
        self.db = sqlite3.connect(path, timeout=0)
        self.db.row_factory = sqlite3.Row
        self.identity = self.conversations = self.persona = self
        self.calls = 0
        self.db.executescript("""
            CREATE TABLE characters(id TEXT PRIMARY KEY, owner_id TEXT, state TEXT, permission_version INTEGER);
            INSERT INTO characters VALUES ('a','owner','active',1),('b','owner','active',1);
            CREATE TABLE anchors(owner_id,character_id,id,state,version);
            INSERT INTO anchors VALUES ('owner','a','a1','active',1),('owner','a','a2','active',1),('owner','b','b1','active',1);
            CREATE TABLE personas(owner_id,character_id,version,locked,paused);
            INSERT INTO personas VALUES ('owner','a',1,0,0),('owner','b',1,0,0);
            CREATE TABLE persona_reviews(seq INTEGER PRIMARY KEY AUTOINCREMENT,owner_id,character_id,request_key,
                request_hash,action,result,UNIQUE(owner_id,character_id,request_key));
            CREATE TABLE memory_reviews(seq INTEGER PRIMARY KEY AUTOINCREMENT,owner_id,character_id);
        """)

    def get(self, target):
        if isinstance(target, str):
            row = self.db.execute("SELECT * FROM characters WHERE id=?", (target,)).fetchone()
        else:
            row = self.db.execute("SELECT a.*,c.state AS character_state FROM anchors a JOIN characters c "
                                  "ON (c.owner_id,c.id)=(a.owner_id,a.character_id) "
                                  "WHERE (a.owner_id,a.character_id,a.id)=(?,?,?)", target).fetchone()
        if row is None:
            raise Rejected("not_found")
        return dict(row)

    def scope(self, character, conversation):
        scope = (self.owner_id, character, conversation)
        self.get(scope)
        return scope

    def current(self, scope):
        return self.db.execute("SELECT version FROM personas WHERE (owner_id,character_id)=(?,?)", scope).fetchone()[0]

    def _control_locked(self, scope, permission, key, change, proof):
        self.calls += 1
        action = change["action"]
        version = self.current(scope)
        if action in ("edit", "rollback", "accept"):
            version += 1
            self.db.execute("UPDATE personas SET version=? WHERE (owner_id,character_id)=(?,?)", (version, *scope))
        if action in ("lock", "pause"):
            column = "locked" if action == "lock" else "paused"
            self.db.execute(f"UPDATE personas SET {column}=? WHERE (owner_id,character_id)=(?,?)", (int(change[column]), *scope))
        result = {"version": version}
        if action in ("accept", "reject", "edit_candidate"):
            result.update(candidate_id=change["candidate_id"], candidate_version=change["expected_candidate_version"]+1,
                          status={"accept":"accepted","reject":"rejected","edit_candidate":"pending"}[action])
        self.db.execute("INSERT INTO persona_reviews(owner_id,character_id,request_key,request_hash,action,result) "
                        "VALUES (?,?,?,?,?,?)", (*scope, key, proof, action, json.dumps(result)))
        return result


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory(prefix="persona-authority-")
        self.addCleanup(d.cleanup)
        self.path = Path(d.name) / "core.sqlite"
        self.store = Fixture(self.path)
        self.addCleanup(self.store.db.close)
        self.scope = dict(owner_id="owner", character_id="a", conversation_id="a1")

    def call(self, method, value):
        return command(self.store, method, value, valid_id)

    def prepare(self, action="pause", key="original", **extra):
        stamp = self.call(STAMP, self.scope)
        return {**self.scope, "request_key":key,
                **{"expected_"+k:v for k,v in stamp.items() if k != "persona_version"},
                "change":{"action":action,"expected_persona_version":stamp["persona_version"],**extra}}

    def outcome(self, original, **extra):
        fields = {k:v for k,v in original.items() if k != "change"}
        return self.call(OUTCOME, {**fields, "payload_sha256":digest(original["change"]), **extra})

    def epoch(self, value, state="active"):
        with self.store.db:
            self.store.db.execute("UPDATE characters SET permission_version=?,state=? WHERE id='a'", (value,state))

    def count(self):
        return self.store.db.execute("SELECT count(*) FROM persona_reviews").fetchone()[0]

    def test_stamp_and_live_absence_are_read_only(self):
        before = self.store.db.total_changes
        cmd = self.prepare(paused=True)
        self.assertEqual(cmd["expected_control_revision"], 0)
        self.assertEqual(self.outcome(cmd), {"outcome":"unknown"})
        self.assertEqual(self.store.db.total_changes, before)
        self.assertEqual(self.store.calls, 0)

    def test_committed_replay_and_archived_history_are_content_free(self):
        cmd = self.prepare("accept", candidate_id="secret-id", expected_candidate_version=1)
        receipt = self.call(WRITE, cmd)["receipt"]
        self.assertEqual(receipt, {"action":"accept","version":2,"control_revision":1,"status":"accepted","candidate_version":2})
        self.assertEqual(self.call(WRITE, cmd)["receipt"], receipt)
        self.epoch(2, "archived")
        self.assertEqual(self.outcome(cmd), {"outcome":"committed","receipt":receipt})
        self.epoch(3)
        self.assertEqual(self.outcome(cmd)["receipt"], receipt)
        self.assertEqual(self.count(), 1)
        self.assertEqual(self.store.calls, 1)
        self.assertNotIn("secret-id", str(receipt))

    def test_all_seven_actions_reject_retired_permission(self):
        pairs = [("edit",{"field_id":"interest","value":None}), ("lock",{"field_id":"interest","locked":True}),
                 ("pause",{"paused":True}), ("rollback",{"target_version":1}),
                 ("accept",{"candidate_id":"c","expected_candidate_version":1}),
                 ("reject",{"candidate_id":"c","expected_candidate_version":1}),
                 ("edit_candidate",{"candidate_id":"c","expected_candidate_version":1,"value":{"value":"茶","scene":"家"}})]
        cmds = [self.prepare(a,key=f"key-{n}",**f) for n,(a,f) in enumerate(pairs)]
        self.epoch(3)
        for cmd in cmds:
            with self.subTest(action=cmd["change"]["action"]), self.assertRaisesRegex(Rejected,"^persona_permission_changed$"):
                self.call(WRITE,cmd)
            self.assertEqual(self.outcome(cmd),{"outcome":"not_committed"})
        self.assertEqual(self.store.calls,0)
        self.assertEqual(self.count(),0)

    def test_lock_pause_aba_fences_stale_confirmations(self):
        stale = self.prepare("lock", field_id="interest", locked=True)
        for n, v in enumerate((True,False)):
            self.call(WRITE,self.prepare("pause",key=f"pause-{n}",paused=v))
        stamp = self.call(STAMP,self.scope)
        self.assertEqual(stamp["persona_version"],1)
        self.assertEqual(stamp["control_revision"],2)
        with self.assertRaisesRegex(Rejected,"version_conflict"):
            self.call(WRITE,stale)
        self.assertEqual(self.outcome(stale),{"outcome":"unknown"})
        self.assertEqual(self.count(),2)

    def test_anchor_retirement_and_memory_revision(self):
        original = self.prepare(paused=True)
        with self.store.db:
            self.store.db.execute("INSERT INTO memory_reviews(owner_id,character_id) VALUES ('owner','a')")
        with self.assertRaisesRegex(Rejected,"version_conflict"):
            self.call(WRITE,original)
        fresh = self.prepare(key="fresh",paused=True)
        with self.store.db:
            self.store.db.execute("UPDATE anchors SET version=3 WHERE id='a1'")
        with self.assertRaisesRegex(Rejected,"version_conflict"):
            self.call(WRITE,fresh)
        self.assertEqual(self.outcome(fresh),{"outcome":"not_committed"})
        self.assertEqual(self.count(),0)

    def test_fingerprint_scope_and_legacy_separation(self):
        cmd = self.prepare(paused=True)
        self.call(WRITE,cmd)
        for extra in ({"conversation_id":"a2"},{"expected_control_revision":1},{"expected_memory_revision":1},
                      {"expected_anchor_version":2},{"expected_permission_version":2},{"payload_sha256":"f"*64}):
            with self.subTest(extra=extra), self.assertRaisesRegex(Rejected,"id_conflict"):
                self.outcome(cmd,**extra)
        with self.assertRaisesRegex(Rejected,"stale_owner"):
            self.outcome(cmd,owner_id="foreign")
        self.assertEqual(self.outcome(cmd,character_id="b",conversation_id="b1"),{"outcome":"unknown"})
        legacy = self.prepare(key="legacy",paused=False)
        with self.store.db:
            self.store._control_locked(("owner","a"),1,"legacy",legacy["change"],digest(legacy["change"]))
        with self.assertRaisesRegex(Rejected,"id_conflict"):
            self.outcome(legacy)

    def test_write_lock_before_authority_reads(self):
        other = sqlite3.connect(self.path,timeout=0)
        self.addCleanup(other.close)
        cmd = self.prepare(paused=True)
        get = self.store.get
        def observe(target):
            self.assertTrue(self.store.db.in_transaction)
            with self.assertRaises(sqlite3.OperationalError):
                other.execute("BEGIN IMMEDIATE")
            return get(target)
        with patch.object(self.store,"get",side_effect=observe):
            self.call(WRITE,cmd)
        with other:
            other.execute("BEGIN IMMEDIATE")
        self.assertEqual(self.count(),1)

    def test_strict_validation_and_atomic_rollback(self):
        cmd = self.prepare(paused=True)
        for extra in ({"expected_control_revision":True},{"expected_anchor_version":False},{"extra":1},
                      {"change":{"action":"auto","expected_persona_version":1}},
                      {"change":{"action":"pause","expected_persona_version":1,"paused":1}}):
            with self.subTest(extra=extra), self.assertRaisesRegex(Rejected,"invalid_request"):
                self.call(WRITE,{**cmd,**extra})
        with self.store.db:
            self.store.db.execute("CREATE TRIGGER stop_review BEFORE INSERT ON persona_reviews BEGIN SELECT RAISE(ABORT,'test'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.call(WRITE,cmd)
        self.assertEqual(self.count(),0)
        self.assertEqual(self.store.db.execute("SELECT paused FROM personas WHERE character_id='a'").fetchone()[0],0)
        self.assertEqual(self.outcome(cmd),{"outcome":"unknown"})


if __name__ == "__main__":
    unittest.main()
