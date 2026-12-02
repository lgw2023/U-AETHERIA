"""Isolated IOS-10 protocol tests; no fake Host/Core acceptance claim."""
import copy
from contextlib import closing
import sqlite3
from aetheria_m0.store import VERSION
import unittest

from clients.ios.core_bridge.role_selection import RoleSelection, CHARACTERS, CONVERSATIONS, SESSION


class Error(Exception):
    def __init__(self, code, status=503):
        super().__init__(code)
        self.status = status


class Core:
    def __init__(self):
        self._scope = dict(owner_id="owner", character_id="r00", conversation_id="a")
        self.roles = [dict(owner_id="owner", character_id=f"r{i:02}", display_name="same name",
                           state="active", permission_version=1, version=2, description="private") for i in range(18)]
        self.rows = {("r00", "a"): self.row("r00", "a"), ("r01", "b"): self.row("r01", "b")}
        self.calls = []
        self.bad_page = None
        self.owner = {"owner_id": "owner", "lifecycle_receipts": 1, "conversation_manager": 1}
        self.change_parent = False

    @staticmethod
    def row(character, conversation):
        return dict(owner_id="owner", character_id=character, conversation_id=conversation,
                    title="private title", number=1, state="active", character_state="active", version=1, metadata_revision=1)

    def _rpc(self, method, **fields):
        self.calls.append((method, fields))
        if method == "owner":
            return dict(self.owner)
        assert method == "character_manage_list" and fields["owner_id"] == "owner" and fields["filter_state"] == "active"
        if self.bad_page is not None:
            return self.bad_page
        rows = [row for row in self.roles if row["character_id"] > (fields["after"] or "") and row["state"] == "active"]
        return {"items": copy.deepcopy(rows[:16]), "next_cursor": rows[15]["character_id"] if len(rows) > 16 else None}

    def _conversation_parent(self, scope):
        row = next(row for row in self.roles if row["character_id"] == scope["character_id"])
        if row["state"] != "active":
            raise Error("archived", 409)
        return dict(row)

    def _conversation_page(self, scope, cursor, parent):
        self.calls.append(("conversation_manage_list", dict(scope)))
        if self.change_parent:
            self.roles[1]["permission_version"] += 1
        return {"items": [], "next_cursor": None, "parent": {k: parent[k] for k in ("state", "display_name", "permission_version")}}

    def _conversation_target(self, scope):
        parent = self._conversation_parent(scope)
        row = self.rows.get((scope["character_id"], scope["conversation_id"]))
        if row is None or row["owner_id"] != scope["owner_id"]:
            raise Error("not_found", 404)
        if row["state"] != "active":
            raise Error("archived", 409)
        return dict(row), parent

    @staticmethod
    def _valid_conversation_title(value):
        return value is None or isinstance(value, str)


class RoleSelectionProtocolTests(unittest.TestCase):
    def setUp(self):
        self.core = Core()
        self.roles = RoleSelection(self.core, Error)
        self.a = dict(self.core._scope)
        self.b = dict(self.a, character_id="r01", conversation_id="b")
        self.command = dict(target_character_id="r01", expected_permission_version=1, expected_profile_version=2,
                            target_conversation_id="b", expected_version=1, expected_metadata_revision=1)

    def dispatch(self, path, value, scope=None):
        self.roles.check(path, value)
        scope = self.a if scope is None else scope
        return {**scope, "bridge_id": "bridge", "core_generation": "generation", **self.roles.dispatch(path, value, scope)}

    def assert_error(self, code, fn):
        with self.assertRaisesRegex(Error, f"^{code}$"):
            fn()

    def test_active_directory_same_names_and_owner_bound_continuation(self):
        first = self.dispatch(CHARACTERS, {"cursor": None})["characters"]
        self.assertEqual(len(first["items"]), 16)
        self.assertEqual(len({r["display_name"] for r in first["items"]}), 1)
        self.assertNotIn("description", first["items"][0])
        second = self.dispatch(CHARACTERS, {"cursor": first["next_cursor"]})["characters"]
        self.assertEqual([r["character_id"] for r in second["items"]], ["r16", "r17"])
        self.assertIsNone(second["next_cursor"])
        self.assert_error("invalid_cursor", lambda: self.dispatch(CHARACTERS, {"cursor": {"owner_id": "other", "after": "r15"}}))

    def test_old_or_foreign_core_rejected_before_directory(self):
        for key in ("lifecycle_receipts", "conversation_manager"):
            self.core.owner[key] = True
            self.assert_error("unsupported_role_selection", lambda: self.dispatch(CHARACTERS, {"cursor": None}))
            self.core.owner[key] = 1
        self.core.owner["owner_id"] = "other"
        self.assert_error("core_identity_mismatch", lambda: self.dispatch(CHARACTERS, {"cursor": None}))
        self.assertTrue(all(method == "owner" for method, _ in self.core.calls))

    def test_unselected_and_wrong_role_or_owner_never_admitted(self):
        self.assertTrue(self.roles.permits(self.a))
        for scope in (self.b, dict(self.b, owner_id="other"), dict(self.a, conversation_id="b")):
            self.assertFalse(self.roles.permits(scope))
        self.assert_error("scope_mismatch", lambda: self.dispatch(CHARACTERS, {"cursor": None}, self.b))
        self.assert_error("not_found", lambda: self.dispatch(SESSION, dict(self.command, target_conversation_id="a")))
        self.assertFalse(self.roles.grants)

    def test_candidate_requires_successful_final_record_and_preserves_anchor(self):
        result = self.dispatch(SESSION, self.command)
        self.assertEqual(self.roles.key(result["selection"]), self.roles.key(self.b))
        self.assertFalse(self.roles.permits(self.b))
        self.roles.record(SESSION, self.command, result)
        self.assertTrue(self.roles.permits(self.b))
        self.assertTrue(self.roles.permits(self.a))
        self.assertFalse(self.roles.permits(dict(self.b, conversation_id="a")))
        self.assertEqual(self.core._scope, self.a)
        self.assertNotIn("private title", str(self.roles.observations))
        self.assertNotIn("same name", str(self.roles.observations))
        self.assertEqual(self.dispatch(CHARACTERS, {"cursor": None}, self.b)["character_id"], "r01")

    def test_invalid_integer_and_stale_or_archived_candidate(self):
        for field in ("expected_profile_version", "expected_permission_version", "expected_version", "expected_metadata_revision"):
            self.assert_error("invalid_request", lambda: self.dispatch(SESSION, dict(self.command, **{field: True})))
            self.assert_error("version_conflict", lambda: self.dispatch(SESSION, dict(self.command, **{field: 99})))
        self.core.roles[1]["state"] = "archived"
        self.assert_error("archived", lambda: self.dispatch(SESSION, self.command))
        self.assertFalse(self.roles.grants)

    def test_empty_role_directory_is_read_only_and_rechecks_parent(self):
        value = {k: self.command[k] for k in ("target_character_id", "expected_permission_version", "expected_profile_version")}
        value["cursor"] = None
        self.assertEqual(self.dispatch(CONVERSATIONS, value)["conversations"]["items"], [])
        self.assertFalse(self.roles.grants)
        self.core.change_parent = True
        self.assert_error("version_conflict", lambda: self.dispatch(CONVERSATIONS, value))

    def test_rejects_foreign_duplicate_and_nonprogressing_core_pages(self):
        for page in ({"items": [dict(self.core.roles[0], owner_id="other")], "next_cursor": None},
                     {"items": [self.core.roles[0], self.core.roles[0]], "next_cursor": None},
                     {"items": [self.core.roles[0]], "next_cursor": "r00"},
                     {"items": [dict(self.core.roles[0], state="archived")], "next_cursor": None}):
            self.core.bad_page = page
            self.assert_error("invalid_core_character", lambda: self.dispatch(CHARACTERS, {"cursor": None}))

    def test_audit_joins_exact_scopes_and_reads_real_counts(self):
        self.roles.record(SESSION, self.command, self.dispatch(SESSION, self.command))
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(f"PRAGMA user_version={VERSION}")
            db.execute("CREATE TABLE conversations(owner_id,character_id,id)")
            db.executemany("INSERT INTO conversations VALUES (?,?,?)", [self.roles.key(self.a), self.roles.key(self.b)])
            for table in ("live_admissions", "proactive_attempts", "proactive_grants", "proactive_idle_use", "social_use"):
                db.execute("CREATE TABLE " + table + "(id)")
            report = self.roles.audit(db)
            self.assertTrue(report["role_grants_match_ledger"])
            self.assertEqual(report["role_schema"], VERSION)
            self.assertEqual(report["role_social_use"], 0)
            db.execute("UPDATE conversations SET character_id='r00' WHERE id='b'")
            db.execute("INSERT INTO social_use VALUES (1)")
            report = self.roles.audit(db)
            self.assertFalse(report["role_grants_match_ledger"])
            self.assertEqual(report["role_social_use"], 1)


if __name__ == "__main__":
    unittest.main()
