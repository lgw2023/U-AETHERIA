"""Identity writes and their receipts share the Owner's SQLite transaction."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from unittest.mock import patch

from aetheria_m0.cognitive import CognitiveContextRequest, ProviderRecipient
from aetheria_m0.history import build
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store, VERSION
from m0.tests.test_identity_conversation import MIGRATIONS, new_conversation
from m0.tests.test_memory import source, scopes_card


class ProfileReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "core.sqlite"
        self.store = Store(self.path)
        self.addCleanup(self.store.close)

    def test_racing_duplicate_create_and_request_identity(self):
        barrier = Barrier(2)
        body = dict(request_key="same", profile={"display_name":"同名"})
        def create(_):
            store = Store(self.path)
            try:
                barrier.wait(timeout=5)
                return store.identity.write_profile("character_create", body)
            finally:
                store.close()
        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(create, range(2))
        self.assertEqual(first, second)
        self.assertEqual(self.store.identity.list(None)["items"], [first])
        cid = first["character_id"]
        persona = self.store.persona.get(cid)
        self.assertEqual((persona["version"], persona["fields"]), (1, {}))
        write = self.store.identity.write_profile
        for field in ({"display_name":"不同"}, {"display_name":" 同名 "}, {"display_name":"同名","language":"zh"}):
            with self.assertRaisesRegex(Rejected, "id_conflict"):
                write("character_create", dict(body, profile=field))
        with self.assertRaisesRegex(Rejected, "id_conflict"):
            write("character_edit", dict(body, character_id=cid, expected_version=1))
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            write("character_create", dict(body, owner_id="different"))
        duplicate = write("character_create", dict(body, request_key="other"))
        self.assertNotEqual(duplicate["actor_id"], first["actor_id"])
        self.assertNotEqual(duplicate["character_id"], cid)

    def test_ordinary_and_preview_build_use_current_profile(self):
        card, scope = new_conversation(self.store)
        request = CognitiveContextRequest(scope, "你好", ProviderRecipient.loopback(12345))
        old = self.store.cognitive.build(request)
        fields = dict(display_name="改名", language="en", description="资料更新")
        self.store.identity.write_profile("character_edit", dict(
            character_id=card["character_id"], expected_version=1, profile=fields, request_key="edit"))
        preview = self.store.cognitive.build(request)
        ordinary, _ = build(self.store, scope)
        for document in (ordinary, preview.document):
            self.assertEqual({k:document["identity"][k] for k in fields}, fields)
        self.assertEqual(old.document["identity"]["display_name"], card["display_name"])
        self.assertEqual((old.manifest["identity_version"], preview.manifest["identity_version"]), (1,2))

    def test_failed_receipt_rolls_back_create_and_edit(self):
        char, _ = new_conversation(self.store)
        db = self.store.db
        tables = ("characters", "character_profiles", "actors", "memory_subjects", "personas",
                  "persona_versions", "identity_receipts")
        def snapshot():
            return [[tuple(r) for r in db.execute(f"SELECT * FROM {table} ORDER BY rowid")] for table in tables]
        before = snapshot()
        db.execute("""CREATE TEMP TRIGGER fail_receipt BEFORE INSERT ON identity_receipts
                      BEGIN SELECT RAISE(ABORT, 'fixture receipt fault'); END""")
        write = self.store.identity.write_profile
        body = dict(request_key="fault", profile={"display_name":"故障"})
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture receipt fault"):
            write("character_create", body)
        self.assertEqual(snapshot(), before)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "fixture receipt fault"):
            write("character_edit", dict(body, character_id=char["character_id"], expected_version=1))
        self.assertEqual(snapshot(), before)
        db.execute("DROP TRIGGER fail_receipt")
        self.assertEqual(write("character_create", body)["version"], 1)

    def test_v8_upgrade_with_rollback(self):
        self.path = self.path.with_name("v8.sqlite")
        with patch("aetheria_m0.store.VERSION", 8):
            old = Store(self.path)
        self.addCleanup(old.close)
        char, _ = new_conversation(old)
        sql = (MIGRATIONS/"009.sql").read_text()
        with patch.object(Path, "read_text", return_value=sql+"\nINSERT INTO missing VALUES (1);"):
            with self.assertRaises(sqlite3.OperationalError):
                Store(self.path)
        db = old.db
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 8)
        self.assertIsNone(db.execute("SELECT name FROM sqlite_schema WHERE name='identity_receipts'").fetchone())
        upgraded = Store(self.path)
        self.addCleanup(upgraded.close)
        self.assertEqual(upgraded.identity.get(char["character_id"]), char)
        self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], VERSION)
        self.assertFalse(db.execute("PRAGMA foreign_key_check").fetchall())

    def test_profile_change_preserves_roles_memory_history_and_persona_ledger(self):
        store = self.store
        card, scope = new_conversation(store)
        owner, char, conv = scope
        card = store.identity.edit(char, {"model_ref":"model-A", "outfit_ref":"outfit-A"}, 1)
        for i, conversation in enumerate((scope, scopes_card(store, char))):
            sid = source(store, conversation, f"turn-{i}", "我观察到你主动了解园艺")
            candidate = store.memory.extract(char, sid)["candidate_id"]
        mem = store.memory.review(char, candidate, "accepted", {"action":"accept","expected_version":1})["memory_id"]
        evolution = store.persona.evaluate(char, mem, 1, 1, 1)["candidate_id"]
        self.assertIsNotNone(evolution)
        for action, fields in (("lock", dict(field_id="interest", locked=True)), ("pause", dict(paused=True))):
            store.persona.control(char, action, dict(action=action, expected_persona_version=1, **fields))

        def domain_rows():
            db = store.db
            rows = {}
            for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table'"):
                cols = {r["name"] for r in db.execute(f'PRAGMA table_info("{table}")')}
                if {"character_id","owner_id"} <= cols and table not in ("character_profiles","identity_receipts"):
                    rows[table] = [tuple(r) for r in db.execute(
                        f'SELECT * FROM "{table}" WHERE (owner_id,character_id)=(?,?) ORDER BY rowid', (owner,char))]
            rows["history"] = store.conversations.history(scope, None, 20)
            return rows

        before = domain_rows()
        self.assertTrue(before["history"]["items"] and before["persona_reviews"] and before["evolution_candidates"])
        body = dict(character_id=char, expected_version=2, request_key="edit",
                    profile=dict(display_name="新名称", description="两行\n简介", language="en"))
        result = store.identity.write_profile("character_edit", body)
        self.assertEqual(result["version"], 3)
        self.assertEqual({k:result[k] for k in body["profile"]}, body["profile"])
        for k in ("character_id","owner_id","actor_id","permission_version","created_at","state","model_ref","outfit_ref"):
            self.assertEqual(result[k], card[k])
        current = store.identity.edit(char, {"description":"较新资料"}, 3)
        self.assertEqual(store.identity.write_profile("character_edit", body), result)
        self.assertEqual(store.identity.get(char), current)
        self.assertEqual(domain_rows(), before)
