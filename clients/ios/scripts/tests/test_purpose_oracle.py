from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core_test_support import CoreBridge
from purpose_oracle import counts, file_sha256, read_purpose, require_profile, require_unchanged, verify_audit
from workspace_test_support import active_settings


class PurposeOracleTests(TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = TemporaryDirectory(prefix="ios14-purpose-")
        cls.addClassCleanup(temporary.cleanup)
        cls.directory = Path(temporary.name)
        with CoreBridge(output_directory=cls.directory / "empty") as bridge:
            cls.scope = dict(bridge._scope)
        cls.audit = bridge.audit()
        cls.empty = cls.directory / "empty" / "purpose-final.sqlite"

    def copy(self):
        temporary = TemporaryDirectory(dir=self.directory)
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / self.empty.name
        path.write_bytes(self.empty.read_bytes())
        return path

    def change(self, path, sql, parameters=()):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute(sql, parameters)

    def insert_settings(self, path, expected):
        self.change(path, """INSERT INTO proactive_settings
                    VALUES (:owner_id,:character_id,:version,:enabled,:frequency,:quiet_start,:quiet_end,
                            :paused_until,:next_due,:content_mode,:grant_id,:adaptive_pacing)""", expected)

    def cognition(self, path, scope):
        self.change(path, """INSERT INTO cognition_scopes
                    SELECT 'seeded-scope',:owner_id,:character_id,:conversation_id,
                           c.permission_version,v.version,v.context_generation,'local',0,1,
                           (SELECT id FROM actors WHERE owner_id=:owner_id LIMIT 1)
                      FROM characters c JOIN conversations v ON (v.owner_id,v.character_id)=(c.owner_id,c.id)
                     WHERE (c.owner_id,c.id,v.id)=(:owner_id,:character_id,:conversation_id)""", scope)

    def test_bridge_cannot_omit_a_zero_table(self):
        bad = deepcopy(self.audit)
        bad["purpose_rows"].pop("local_discovery_spans")
        with self.assertRaisesRegex(ValueError, "differs from SQLite"):
            verify_audit(self.empty.parent, bad)

    def test_database_cannot_omit_a_table(self):
        path = self.copy()
        self.change(path, "DROP TABLE local_discovery_metrics")
        with self.assertRaisesRegex(ValueError, "local_discovery_metrics"):
            read_purpose(path)

    def test_illegal_scope_or_grant_increment_even_with_forged_zero(self):
        path = self.copy()
        self.cognition(path, self.scope)
        self.change(path, """INSERT INTO continuous_grants
                    VALUES ('seeded-grant','seeded-scope','hash','{}',1,1,10,0,1)""")
        bad = {**self.audit, "purpose_sqlite_sha256": file_sha256(path)}
        with self.assertRaisesRegex(ValueError, "differs from SQLite"):
            verify_audit(path.parent, bad)
        point = read_purpose(path)
        bad["purpose_rows"] = counts(point)
        with self.assertRaisesRegex(ValueError, "Unexpected purpose rows in cognition_scopes"):
            require_profile(verify_audit(path.parent, bad))

    def test_schedule_values_detect_changes_at_constant_row_count(self):
        path = self.copy()
        expected = active_settings(self.scope)
        self.insert_settings(path, expected)
        baseline = read_purpose(path)
        require_profile(baseline, settings=[expected])
        for column, value in dict(version=5, enabled=0, frequency="hourly", quiet_start=61, quiet_end=121,
                                  paused_until=None, next_due=123, content_mode="model", adaptive_pacing=0).items():
            with self.subTest(column=column):
                self.change(path, f"UPDATE proactive_settings SET {column}=?", (value,))
                after = read_purpose(path)
                self.assertEqual(counts(after), counts(baseline))
                with self.assertRaisesRegex(ValueError, "settings or schedule changed"):
                    require_unchanged(after, baseline)
                self.change(path, f"UPDATE proactive_settings SET {column}=?", (expected[column],))

    def test_evidence_rejects_same_count_tampering_and_resealed_audit(self):
        path = self.copy()
        expected = active_settings(self.scope)
        self.insert_settings(path, expected)
        original = file_sha256(path)
        self.change(path, "UPDATE proactive_settings SET adaptive_pacing=0")
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            read_purpose(path, digest=original)
        bad = {**self.audit, "proactive_settings": [expected], "purpose_sqlite_sha256": file_sha256(path)}
        with self.assertRaisesRegex(ValueError, "differs from SQLite"):
            verify_audit(path.parent, bad)

    def test_real_archive_only_invalidates_prior_enabled_state(self):
        with CoreBridge(output_directory=self.directory / "archive") as bridge:
            scope = dict(bridge._scope)
            db = bridge._state / "core.sqlite"
            self.cognition(db, scope)
            self.change(db, """INSERT INTO continuous_grants
                        VALUES ('seeded-grant','seeded-scope','hash','{}',1,1,10,0,1)""")
            settings = active_settings(scope)
            self.insert_settings(db, settings)
            before = read_purpose(db)
            character = bridge._rpc("character_get", character_id=scope["character_id"])
            bridge._rpc("character_archive", character_id=scope["character_id"], expected_version=character["version"])
            retired = bridge._rpc("character_get", character_id=scope["character_id"])
            self.assertEqual((retired["state"], retired["permission_version"]),
                             ("archived", character["permission_version"] + 1))

        expected = deepcopy(before)
        expected["settings"] = [dict(settings, version=settings["version"] + 1, enabled=0,
                                      paused_until=None, next_due=None)]
        scope_row, = expected["rows"]["cognition_scopes"]
        grant_row, = expected["rows"]["continuous_grants"]
        expected["rows"]["cognition_scopes"] = [self.changed_row(scope_row, mode="closed")]
        expected["rows"]["continuous_grants"] = [self.changed_row(grant_row, enabled=0)]
        after = verify_audit(bridge.output_directory, bridge.audit())
        require_unchanged(after, expected)
        self.assertEqual(counts(after), counts(before))

    @staticmethod
    def changed_row(encoded, **fields):
        return json.dumps(dict(json.loads(encoded), **fields), sort_keys=True)
