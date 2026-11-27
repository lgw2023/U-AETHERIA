"""Owner-scoped lifecycle transactions through the Core's native receipt methods."""
import asyncio
from hashlib import sha256
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from aetheria_m0.core import Core
from aetheria_m0.history import build
from aetheria_m0.identity import Rejected
from aetheria_m0.store import Store
from m0.tests.test_identity_conversation import MIGRATIONS, new_conversation


def scoped_rows(db, character):
    rows = {}
    for (table,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"):
        columns = {r["name"] for r in db.execute(f'PRAGMA table_info("{table}")')}
        if "character_id" in columns:
            rows[table] = [tuple(r) for r in db.execute(
                f'SELECT * FROM "{table}" WHERE character_id=? ORDER BY rowid', (character,))]
    return rows


class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory()))/"core.sqlite"
        self.store = self.enterContext(closing(Store(self.path)))
        self.core = Core(SimpleNamespace(adapter="mock"), self.store)
        self.card, self.scope = new_conversation(self.store)
        self.body = dict(owner_id=self.scope.owner_id, character_id=self.scope.character_id,
                         expected_version=1, request_key="one")

    def write(self, action, **values):
        return self.core.domain_command("character_"+action+"_receipted", self.body | values)

    def test_copy_matches_empty_identity_defaults_and_preserves_every_source_row(self):
        from m0.tests.test_memory import source
        store, char = self.store, self.scope.character_id
        expected = store.identity.create({"display_name":"对照"})
        store.identity.edit(char,dict(description="资料",model_ref="model",outfit_ref="outfit"),1)
        for i in range(2):
            event = source(store,self.scope,f"source-{i}","我观察到你先给短结论再解释")
            candidate = store.memory.extract(char,event)["candidate_id"]
        memory = store.memory.review(char,candidate,"mem",dict(action="accept",expected_version=1))["memory_id"]
        proposal = store.persona.evaluate(char,memory,1,1,1)["candidate_id"]
        store.persona.control(char,"accept",dict(action="accept",candidate_id=proposal,
                              expected_candidate_version=1,expected_persona_version=1))
        store.persona.control(char,"manual",dict(action="edit",field_id="habit",value=dict(value="日期",scene="记录"),
                              expected_persona_version=2))
        for change in (dict(action="lock",field_id="habit",locked=True),dict(action="pause",paused=True)):
            store.persona.control(char,change["action"],dict(expected_persona_version=3,**change))
        before = scoped_rows(store.db,char)
        copy = self.write("copy",expected_version=2,display_name=self.card["display_name"])
        self.assertEqual(scoped_rows(store.db,char),before)
        self.assertTrue(before["persona_reviews"] and before["experience_sources"] and before["evolution_candidates"])
        self.assertEqual((copy["description"],copy["language"],copy["model_ref"],copy["outfit_ref"]),("资料","zh",None,None))
        clone = scoped_rows(store.db,copy["character_id"])
        defaults = scoped_rows(store.db,expected["character_id"])
        self.assertEqual(len(clone.pop("identity_receipts")),1)
        defaults.pop("identity_receipts")
        self.assertEqual({k:len(v) for k,v in clone.items()},{k:len(v) for k,v in defaults.items()})
        self.assertEqual({r[3] for r in clone["actors"]},{"character","agent"})
        self.assertTrue({r[0] for r in clone["actors"]}.isdisjoint(r[0] for r in before["actors"]))
        persona = store.persona.get(copy["character_id"])
        self.assertEqual((persona["version"],persona["fields"],persona["paused"]), (1,{},False))

    def test_replay_and_noop(self):
        copy = self.write("copy", display_name=self.card["display_name"])
        self.assertEqual(len(self.store.identity.list(None)["items"]), 2)
        for method, fields in (("archive", {}), ("copy", dict(display_name="other")),
                               ("copy", dict(expected_version=2, display_name=self.card["display_name"]))):
            with self.assertRaisesRegex(Rejected, "id_conflict"):
                self.write(method, **fields)
        self.store.identity.edit(copy["character_id"], {"description":"new"}, 1)
        archived = self.write("archive", request_key="arch")
        self.assertEqual((archived["version"],archived["permission_version"]), (2,2))
        self.assertEqual(self.write("archive", expected_version=2, request_key="noop"), archived)
        with self.assertRaisesRegex(Rejected, "version_conflict"):
            self.write("archive", request_key="stale")
        with self.assertRaisesRegex(Rejected, "archived"):
            self.write("edit", expected_version=2, request_key="unsaved", profile={"display_name":"late"})
        restored = self.write("restore", expected_version=2, request_key="restore")
        self.assertEqual(self.write("archive", request_key="arch"), archived)
        self.assertEqual(self.write("copy", display_name=self.card["display_name"]), copy)
        self.assertEqual((restored["state"],restored["version"],restored["permission_version"]), ("active",3,3))
        self.assertEqual(self.store.identity.get(self.scope.character_id), restored)
        self.assertEqual(self.store.identity.get(copy["character_id"])["description"], "new")

    def test_receipt_fault_rolls_back_copy_archive_restore_with_queued(self):
        self.store.submit("queued", "held", scope=self.scope)
        db = self.store.db
        def snapshot():
            return list(db.iterdump())
        def fault(action, **fields):
            db.execute("""CREATE TEMP TRIGGER fail BEFORE INSERT ON identity_receipts
                          BEGIN SELECT RAISE(ABORT,'receipt fault'); END""")
            before = snapshot()
            with self.assertRaisesRegex(sqlite3.IntegrityError, "receipt fault"):
                self.write(action, **fields)
            self.assertEqual(snapshot(), before)
            db.execute("DROP TRIGGER fail")
        fault("copy", display_name="copy")
        fault("archive")
        self.write("archive")
        self.assertEqual(self.store.get("queued")["turn_state"], "cancelled")
        fault("restore", expected_version=2, request_key="restore")

    def test_filtered_keyset_pages_and_owner(self):
        for i in range(34):
            card = self.store.identity.create({"display_name":"同名"})
            if i % 2:
                self.write("archive", character_id=card["character_id"], request_key=str(i))
        for state, expected in (("active",18), ("archived",17)):
            req = dict(owner_id=self.scope.owner_id, filter_state=state)
            page = self.core.domain_command("character_manage_list", req)
            tail = self.core.domain_command("character_manage_list", dict(req, after=page["next_cursor"]))
            ids = [c["character_id"] for c in page["items"] + tail["items"]]
            self.assertEqual(ids, sorted(set(ids)))
            self.assertEqual((len(page["items"]),len(ids),tail["next_cursor"]), (16,expected,None))
            self.assertEqual(self.core.domain_command("character_manage_list", dict(req,start_at=ids[-1]))["items"],
                             [tail["items"][-1]])
        with self.assertRaisesRegex(Rejected, "stale_owner"):
            self.core.domain_command("character_manage_list", dict(req, owner_id="other"))

    def test_v9_migration_rollback_preserves_old_results_and_constraints(self):
        path = self.path.with_name("old.sqlite")
        with patch("aetheria_m0.store.VERSION", 9), closing(Store(path)) as old:
            create = dict(profile={"display_name":"旧"},request_key="create")
            original = old.identity.write_profile("character_create", create)
            edit = dict(profile={"description":"旧资料"},request_key="edit",
                        character_id=original["character_id"],expected_version=1)
            updated = old.identity.write_profile("character_edit", edit)
            # Reproduce the canonical payloads used by the published v9 writer.
            for method, body in (("character_create",create),("character_edit",edit)):
                payload = {k:v for k,v in body.items() if k != "request_key"}
                payload["method"] = method
                digest = sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
                with old.db:
                    old.db.execute("UPDATE identity_receipts SET digest=? WHERE request_key=?", (digest,body["request_key"]))
            before = list(old.db.iterdump())
        sql = (MIGRATIONS/"010.sql").read_text()
        with patch.object(Path,"read_text",return_value=sql+"\nINSERT INTO missing VALUES (1);"):
            with self.assertRaises(sqlite3.OperationalError):
                Store(path)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(list(db.iterdump()), before)
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 9)
        with closing(Store(path)) as new:
            self.assertEqual(new.identity.write_profile("character_create",create), original)
            self.assertEqual(new.identity.write_profile("character_edit",edit), updated)
            self.assertFalse(new.db.execute("PRAGMA foreign_key_check").fetchall())
            with self.assertRaises(sqlite3.IntegrityError):
                new.db.execute("INSERT INTO identity_receipts VALUES ('o','k','character_copy','d','bad','{}')")

    def test_two_writers_same_key_and_different_payload(self):
        def compete(payloads):
            barrier = Barrier(2)
            def write(payload):
                with closing(Store(self.path)) as store:
                    barrier.wait(timeout=4)
                    try:
                        return store.identity.write_profile("character_copy", self.body | payload)["character_id"]
                    except Rejected as exc:
                        return str(exc)
            with ThreadPoolExecutor(2) as pool:
                return list(pool.map(write,payloads))
        a,b = compete([dict(display_name="A")]*2)
        self.assertEqual(a,b)
        changed = compete([dict(display_name=s,request_key="different") for s in ("A","B")])
        self.assertEqual(changed.count("id_conflict"),1)
        self.assertEqual(len(self.store.identity.list(None)["items"]),3)

    async def test_prefix_and_late_terminal_after_fast_archive_restore(self):
        store, core, scope = self.store, self.core, self.scope
        store.submit("old", "held", scope=scope)
        core.context = build(store, scope)[1]
        store.record_context("session", core.context, scope)
        store.claim("session")
        store.bound("old","native")
        store.turn("old", 1)
        store.attempt("old", "attempt")
        core.active, core.scope = "old", scope
        entered, released = asyncio.Event(), asyncio.Event()
        async def delayed(target):
            entered.set()
            await released.wait()
            return {"text":"old","cursor":3}
        core.backend = SimpleNamespace(read_prefix=delayed)
        core.deltas.append(dict(offset=1,id="old",text="old"))
        read = asyncio.create_task(core.stream_prefix(scope,store.get("old")))
        await entered.wait()
        self.write("archive")
        self.write("restore",request_key="restore",expected_version=2)
        released.set()
        self.assertIsNone((await read)["prefix"])
        events = await core.command(dict(method="events",operation="old",after=0,character_id=scope.character_id,
                                         conversation_id=scope.conversation_id))
        self.assertEqual(events["deltas"], [])
        core.settle("old", dict(kind="completed", messages=[dict(text="late", messageId="reply")]))
        self.assertEqual(store.get("old")["turn_state"],"failed")
        self.assertIsNone(store.get("old")["response"])
