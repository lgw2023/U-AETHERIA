"""Isolated SQLite fixtures. No remote extraction or user profile."""
import asyncio
from contextlib import closing
import fcntl
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from aetheria_m0 import core, named_event
from aetheria_m0.full_message_claim import parse_result
from aetheria_m0.identity import Rejected, new_id, now_ms
from aetheria_m0.memory import VISIBILITY
from aetheria_m0.memory_extractor import Claim
from aetheria_m0.store import Store
from m0.tests.test_full_message_claim import fact
from m0.tests.test_identity_conversation import new_conversation
from m0.tests.test_memory import source

TABLES = {"event": "memory_events", "relation": "memory_relations", "open_loop": "memory_open_loops"}
ADDITIONS = set(TABLES.values()) | {"memory_candidate_details", "memory_dependencies"}
TOKEN = "ab" * 16


def ledger(db):
    tables = db.execute("SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'")
    return {name: sorted(repr(tuple(r)) for r in db.execute(f'SELECT * FROM "{name}"')) for name, in tables}


def version(db):
    return db.execute("PRAGMA user_version").fetchone()[0]


class MigrationTests(unittest.TestCase):
    def setUp(self):
        # Pin the historical suite to its exact target, including v27 refusal.
        self.enterContext(patch("aetheria_m0.store.VERSION", 26))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "core.sqlite"

    def healthy(self, db, target):
        self.assertEqual(version(db), target)
        self.assertEqual([r[0] for r in db.execute("PRAGMA integrity_check")], ["ok"])
        self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_backup_upgrade_old_reader_refusal_and_no_write_restore(self):
        backup = self.path.with_suffix(".backup")
        with patch("aetheria_m0.store.VERSION", 25), closing(Store(self.path)) as old:
            old.db.execute("PRAGMA journal_mode=WAL")
            _, scope = new_conversation(old)
            char = scope.character_id
            for current, text in ((scope, "我喜欢咖啡"), (new_conversation(old)[1], "我喜欢茶")):
                event = source(old, current, new_id(), text)
                candidate = old.memory.extract(current.character_id, event)["candidate_id"]
                receipt = old.memory.review(current.character_id, candidate, new_id(), dict(action="accept", expected_version=1))
                if current == scope:
                    forgotten = receipt["memory_id"]
                    change = dict(action="forget", expected_version=1)
                    result = old.memory.review(char, forgotten, "once", change)
            before = ledger(old.db)
            for table in ("memory_tombstones", "memory_invalidations", "memory_suppressed_sources",
                          "memory_source_links", "memory_reviews"):
                self.assertTrue(before[table])
            with closing(sqlite3.connect(backup)) as copy:
                old.db.backup(copy)
                self.healthy(copy, 25)
                self.assertEqual(ledger(copy), before)
        digest = sha256(backup.read_bytes()).digest()
        for _ in range(2):
            with closing(Store(self.path)) as current:
                self.healthy(current.db, 26)
                self.assertEqual(ledger(current.db), {**before, **dict.fromkeys(ADDITIONS, [])})
                self.assertEqual(current.memory.review(char, forgotten, "once", change), result)
                self.assertTrue(current.memory.topic_suppressed(scope[:2], current.memory.owner_actor(),
                                                                "preference.drink"))
        with patch("aetheria_m0.store.VERSION", 25):
            with self.assertRaisesRegex(Rejected, "unsupported_version"):
                Store(self.path)
            self.assertEqual(sha256(backup.read_bytes()).digest(), digest)
            # Only a verified, unchanged ledger may be replaced. Park the entire file family.
            with closing(sqlite3.connect(self.path)) as check:
                self.assertEqual(ledger(check), {**before, **dict.fromkeys(ADDITIONS, [])})
            for file in self.path.parent.glob("core.sqlite*"):
                file.rename(file.with_name("parked-" + file.name))
            with closing(sqlite3.connect(backup)) as src, closing(sqlite3.connect(self.path)) as dst:
                src.backup(dst)
            with closing(Store(self.path)) as restored:
                self.healthy(restored.db, 25)
                self.assertEqual(ledger(restored.db), before)
                self.assertEqual(restored.memory.review(char, forgotten, "once", change), result)

    def test_post_upgrade_tombstone_blocks_snapshot_rollback(self):
        with patch("aetheria_m0.store.VERSION", 25), closing(Store(self.path)) as old:
            _, scope = new_conversation(old)
            char = scope.character_id
            candidate = old.memory.extract(char, source(old, scope, new_id(), "我喜欢咖啡"))["candidate_id"]
            mid = old.memory.review(char, candidate, new_id(), dict(action="accept", expected_version=1))["memory_id"]
            before = ledger(old.db)
        with closing(Store(self.path)) as current:
            current.memory.review(char, mid, new_id(), dict(action="forget", expected_version=1))
            self.assertNotEqual(ledger(current.db), {**before, **dict.fromkeys(ADDITIONS, [])})
        with patch("aetheria_m0.store.VERSION", 25), self.assertRaisesRegex(Rejected, "unsupported_version"):
            Store(self.path)
        with closing(Store(self.path)) as reopened:
            self.assertTrue(reopened.memory.topic_suppressed(scope[:2], reopened.memory.owner_actor(),
                                                            "preference.drink"))
            self.assertTrue(ledger(reopened.db)["memory_suppressed_sources"])

    def test_old_reserved_key_cannot_silently_become_a_new_type(self):
        with patch("aetheria_m0.store.VERSION", 25), closing(Store(self.path)) as old:
            _, scope = new_conversation(old)
            with old.db:
                owner = old.memory.subject(scope[:2], "owner")
                old.db.execute("INSERT INTO memory_items VALUES (?,?,?,?,?,?,?)",
                               (new_id(), *scope[:2], owner, "summary", "m2.event." + TOKEN, VISIBILITY))
            before = ledger(old.db)
        with self.assertRaises(sqlite3.IntegrityError):
            Store(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.healthy(db, 25)
            self.assertEqual(ledger(db), before)

    def test_disk_full_and_foreign_key_failure_are_atomic(self):
        with patch("aetheria_m0.store.VERSION", 25), closing(Store(self.path)) as old:
            old.db.execute("VACUUM")
            pages = old.db.execute("PRAGMA page_count").fetchone()[0]
            old.db.execute(f"PRAGMA max_page_count={pages}")
            before = ledger(old.db)
            with self.assertRaises(sqlite3.OperationalError) as error:
                old.migrate(26)
            self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
            self.healthy(old.db, 25)
            self.assertEqual(ledger(old.db), before)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("INSERT INTO assisted_versions VALUES ('o','c','orphan',1)")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "migration foreign key check"):
            Store(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(version(db), 25)
            self.assertEqual(set(ledger(db)), set(before))

    def test_exit_during_real_migration_leaves_one_complete_schema(self):
        program = """
import os, sys
from aetheria_m0.store import Store
class Interrupted(Store):
    def migrate(self, target):
        def trace(sql):
            if sql.strip().startswith(sys.argv[2]) or ('CREATE TABLE memory_events' in sql and sys.argv[2]=='DDL'):
                os._exit(73)
        self.db.set_trace_callback(trace)
        super().migrate(target)
        os._exit(74)
Interrupted(sys.argv[1])
"""
        for step, status, target in (("BEGIN IMMEDIATE", 73, 25), ("DDL", 73, 25), ("COMMIT", 73, 25),
                                     ("after", 74, 26)):
            path = self.path.with_name(step + ".sqlite")
            with patch("aetheria_m0.store.VERSION", 25), closing(Store(path)) as old:
                new_conversation(old)
                before = ledger(old.db)
            run = subprocess.run([sys.executable, "-B", "-c", program, str(path), step],
                                 cwd=Path(__file__).resolve().parents[2], timeout=20)
            self.assertEqual(run.returncode, status, step)
            with closing(sqlite3.connect(path)) as db:
                self.healthy(db, target)
                expected = {**before, **dict.fromkeys(ADDITIONS, [])}
                self.assertEqual(ledger(db), before if target == 25 else expected)
            with closing(Store(path)) as reopened:
                self.healthy(reopened.db, 26)
                self.assertEqual(ledger(reopened.db), expected)

    def test_writer_lock_precedes_open_and_future_schema_is_rejected(self):
        with patch("aetheria_m0.store.VERSION", 25), closing(Store(self.path)):
            pass
        with (self.path.parent / "core.lock").open("a") as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with patch.object(core, "stdio", AsyncMock(return_value=(None, None))), \
                    patch.object(core, "take_handoff"), patch.object(core, "diagnostic") as diagnostic:
                asyncio.run(core.run(SimpleNamespace(state=self.path.parent)))
                diagnostic.assert_called_once_with("core_writer_locked")
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(version(db), 25)
            db.execute("PRAGMA user_version=27")
        with self.assertRaisesRegex(Rejected, "unsupported_version"):
            Store(self.path)


class TypedNamespaceTests(unittest.TestCase):
    """Exercise only the schema contract using synthetic writes, never the product pipeline."""

    def setUp(self):
        self.store = Store(":memory:")
        self.addCleanup(self.store.close)
        self.db = self.store.db
        self.memory = self.store.memory
        _, scope = new_conversation(self.store)
        self.scope = scope
        self.pair = scope[:2]
        with self.db:
            self.owner = self.memory.subject(self.pair, "owner")
            self.character = self.memory.subject(self.pair, "character")

    def item(self, topic, kind="summary", subject=None):
        self.db.execute("INSERT INTO memory_items VALUES (?,?,?,?,?,?,?)",
                        (new_id(), *self.pair, subject or self.owner, kind, topic, VISIBILITY))

    def propose(self, claim):
        event = source(self.store, self.scope, new_id(), claim.content)
        evidence = new_id()
        with self.db:
            raw = self.memory.collect_source(self.pair, event)
            candidate = self.memory.propose(self.pair, 1, raw, claim, creator="memory_extraction")
            self.db.execute("INSERT INTO memory_evidence VALUES (?,?,?,?,?,?,?,?)",
                            (evidence, *self.pair, event, 1, VISIBILITY, self.owner, now_ms()))
            self.db.execute("INSERT INTO memory_extractions VALUES (?,?,?,?,?,?,?,?,?)",
                            (*self.pair, evidence, candidate, "fixture", "fixture", "fixture", 0, now_ms()))
        return candidate, evidence

    def write(self, kind, *, token=TOKEN, child=None, snapshot=None, fields=None, edge=None, omit=False):
        topic = f"m2.{kind}.{token}"
        old = self.memory.current_for(self.pair, self.owner, "summary", topic)
        base, mid = (old["version"], old["id"]) if old else (0, new_id())
        cid, eid = self.propose(Claim("summary", "owner", topic, f"fixture {base}"))
        review = new_id()
        stamp = now_ms() if not old else max(now_ms(), old["valid_from"] + 1)
        ver = base + 1
        key = (*self.pair, mid, ver)
        with self.db:
            detail = snapshot or kind
            self.db.execute("INSERT INTO memory_candidate_details VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                            (*self.pair, cid, 1, detail, "memory_extraction_v3", json.dumps({"kind": detail}),
                             mid if old else None, base, sha256(eid.encode()).hexdigest(), stamp))
            row = self.memory.candidate(self.pair, cid)
            if old:
                self.memory.supersede(self.pair, mid, old, stamp, stamp)
            else:
                self.db.execute("INSERT INTO memory_items VALUES (?,?,?,?,?,?,?)",
                                (mid, *self.pair, self.owner, "summary", topic, VISIBILITY))
            self.memory.write_version(self.pair, mid, ver, row, 1, stamp, None, self.owner, stamp, review,
                                      "temporal_update" if old else "accepted", [eid])
            if not omit:
                subtype = child or kind
                values = dict(owner_id=self.pair[0], character_id=self.pair[1], memory_id=mid, version=ver,
                              source_evidence_id=eid, source_speaker_id=self.owner, supersedes_version=base or None,
                              modality="asserted", time_precision="unknown")
                values.update({
                    "event": dict(phase="planned" if not old else "completed", actor_id=self.owner, action_ref="a"),
                    "relation": dict(from_subject_id=self.owner, to_subject_id=self.character, relation_ref="b",
                                     direction="directed", state="confirmed"),
                    "open_loop": dict(kind="agreement", owner_subject_id=self.owner, counterparty_id=self.character,
                                      commitment_ref="c", state="open"),
                }[subtype])
                values.update(fields or {})
                self.db.execute(f"INSERT INTO {TABLES[subtype]} ({','.join(values)}) "
                                f"VALUES ({','.join('?' for _ in values)})", tuple(values.values()))
            if edge:
                self.db.execute("INSERT INTO memory_dependencies VALUES (?,?,?,?,?,?,?)", (*key, *edge))
            self.db.execute("UPDATE memory_candidates SET status='accepted',version=2,memory_id=? WHERE id=?",
                            (mid, cid))
            self.db.execute("""INSERT INTO memory_reviews(id,owner_id,character_id,request_key,request_hash,
                candidate_id,memory_id,action,result,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (review, *self.pair, new_id(), "fixture", cid, mid, "update" if old else "accept", "{}", self.owner, stamp))
        return mid, ver

    def test_same_suffix_separate_heads_and_selective_supersession(self):
        for text, prefix in (("我们俩今天把第一次一起等日出这件事叫作「木槿微光」。", named_event.TOPIC),
                             ("我们第一次一起去植物园，我没买票，在外面等了一会儿。", "interaction.progress")):
            claim = (Claim("summary", "owner", prefix + ".scene." + new_id(), text)
                     if prefix == "interaction.progress" else parse_result(fact(text, prefix), text, source_id=new_id()).claim)
            self.assertTrue(claim.topic.startswith(prefix + "."))
            cid, _ = self.propose(claim)
            self.memory.review(self.pair[1], cid, new_id(), dict(action="accept", expected_version=1))
        event, relation, loop = [self.write(k)[0] for k in TABLES]
        self.assertEqual(len({event, relation, loop}), 3)

        def unaffected():
            return [tuple(r) for r in self.db.execute("""
                SELECT i.topic,v.* FROM memory_items i JOIN memory_versions v ON v.memory_id=i.id
                WHERE i.id<>? ORDER BY i.id""", (event,))]

        before = unaffected()
        self.assertEqual(len(before), 4)
        self.assertEqual(self.write("event"), (event, 2))
        self.assertEqual(unaffected(), before)
        self.assertEqual([tuple(r) for r in self.db.execute("SELECT memory_id,version,reason FROM memory_invalidations")],
                         [(event, 1, "superseded")])
        self.assertEqual(self.db.execute("SELECT count(*) FROM eligible_assisted_recall").fetchone()[0], 0)
        self.memory.review(self.pair[1], event, new_id(), dict(action="forget", expected_version=2))
        self.assertTrue(self.memory.topic_suppressed(self.pair, self.owner, "m2.event." + TOKEN))
        self.assertFalse(self.memory.topic_suppressed(self.pair, self.owner, "m2.relation." + TOKEN))
        self.assertEqual(unaffected(), before)
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_malformed_foreign_and_mutated_keys(self):
        for token in ("", "ab", "A"*32, "0"*33, "g"*32, TOKEN+"\0", "a"*30+".b"):
            with self.subTest(token=token), self.assertRaises(sqlite3.IntegrityError), self.db:
                self.item("m2.event."+token)
        for topic, kind, subject in (("m2.unknown."+TOKEN, "summary", self.owner),
                                     ("m2.event."+TOKEN, "fact", self.owner),
                                     ("m2.relation."+TOKEN, "summary", self.character)):
            with self.assertRaises(sqlite3.IntegrityError), self.db:
                self.item(topic, kind, subject)
        mid, _ = self.write("open_loop")
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("INSERT OR REPLACE INTO memory_items VALUES (?,?,?,?,?,?,?)",
                            (mid, *self.pair, self.owner, "summary", "interaction.named.other", VISIBILITY))
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("UPDATE memory_items SET topic='interaction.named.other'")
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.item("m2.open_loop."+TOKEN)
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("UPDATE memory_versions SET content='replacement'")
        for table in ADDITIONS:
            if self.db.execute(f"SELECT 1 FROM {table}").fetchone():
                with self.assertRaises(sqlite3.IntegrityError), self.db:
                    self.db.execute(f"DELETE FROM {table}")
                with self.assertRaises(sqlite3.IntegrityError), self.db:
                    self.db.execute(f"UPDATE {table} SET owner_id=owner_id")

    def test_cross_kind_version_and_candidate_rejected_before_commit(self):
        for kind in TABLES:
            for other in TABLES.keys() - {kind}:
                with self.assertRaisesRegex(sqlite3.IntegrityError, "invalid candidate snapshot"):
                    self.write(kind, snapshot=other)
                with self.assertRaisesRegex(sqlite3.IntegrityError, "invalid .* version"):
                    self.write(kind, child=other)
            with self.assertRaisesRegex(sqlite3.IntegrityError, "incomplete typed review"):
                self.write(kind, omit=True)
        self.assertEqual(self.db.execute("SELECT count(*) FROM memory_versions").fetchone()[0], 0)

    def test_legacy_review_cannot_publish_a_bare_summary_or_retire_a_typed_head(self):
        mid, _ = self.write("event")
        topic = "m2.event." + TOKEN
        cid, _ = self.propose(Claim("summary", "owner", topic, "different"))
        stamp = now_ms() + 10
        with patch("aetheria_m0.memory.now_ms", return_value=stamp), \
                self.assertRaisesRegex(sqlite3.IntegrityError, "incomplete typed review"):
            self.memory.review(self.pair[1], cid, new_id(),
                               dict(action="update", expected_version=1, valid_from=stamp))
        self.assertEqual(self.memory.current_item(self.pair, mid)["version"], 1)
        self.assertEqual(self.memory.candidate(self.pair, cid)["status"], "pending")
        self.assertEqual(self.db.execute("SELECT count(*) FROM memory_invalidations").fetchone()[0], 0)

    def test_scoped_roles_time_and_dependencies(self):
        _, peer = new_conversation(self.store)
        with self.db:
            foreign = self.memory.subject(peer[:2], "character")
        for kind, fields in (("event", dict(actor_id=foreign)), ("relation", dict(to_subject_id=foreign)),
                             ("open_loop", dict(counterparty_id=foreign)), ("event", dict(supersedes_version=1)),
                             ("event", dict(source_evidence_id="missing")), ("event", dict(valid_at=7, invalid_at=7)),
                             ("open_loop", dict(due_from=5, due_until=4)), ("open_loop", dict(contact_policy="allow"))):
            with self.subTest(fields=fields), self.assertRaises(sqlite3.IntegrityError):
                self.write(kind, fields=fields)
        event, ver = self.write("event")
        fields = dict(basis_event_id=event, basis_event_version=ver)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "missing event dependency"):
            self.write("relation", fields=fields)
        rel, _ = self.write("relation", fields=fields, edge=(event, ver, "basis"))
        with self.assertRaisesRegex(sqlite3.IntegrityError, "invalid memory dependency"), self.db:
            self.db.execute("INSERT INTO memory_dependencies VALUES (?,?,?,?,?,?,?)",
                            (*self.pair, event, ver, rel, 1, "context"))
        self.write("event")
        with self.assertRaisesRegex(sqlite3.IntegrityError, "invalid memory dependency"):
            self.write("open_loop", edge=(event, ver, "context"))
        loop, _ = self.write("open_loop")
        self.assertEqual(self.db.execute("SELECT contact_policy FROM memory_open_loops WHERE memory_id=?",
                                         (loop,)).fetchone()[0], "none")
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])
