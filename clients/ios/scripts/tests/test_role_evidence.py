"""Reject altered role receipts, including historically plausible final versions."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from role_test_support import CHARACTERS, CONVERSATIONS, SESSION, VERSION, ZERO, join_observations, verify_operations


class RoleEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.info = dict(owner="o", bridge_id="bridge", a="a", a1="one", b="b", b1="two", empty="empty",
                         seeds=["seed-a", "seed-b"])
        anchor = dict(owner_id="o", character_id="a", conversation_id="one", protocol=1,
                      bridge_id="bridge", core_generation="gen")
        role = dict(owner_id="o", character_id="b", display_name="Twin", state="active", profile_version=1,
                    permission_version=1)
        empty = dict(role, character_id="empty")
        row = dict(owner_id="o", character_id="b", conversation_id="two", number=2, version=1, metadata_revision=3,
                   state="active", title="Old title", created_at=1)
        snap = dict(roles=[role, empty], conversations=[row], counts=dict.fromkeys(ZERO, 0), schema=VERSION)
        target = dict(target_character_id="b", expected_profile_version=1, expected_permission_version=1)
        request = {k: v for k, v in anchor.items() if k not in ("protocol", "owner_id")}
        def event(route, fields, reply):
            return dict(route=route, client=True, request={**request, **fields}, sqlite=deepcopy(snap),
                        after=deepcopy(snap), reply={**anchor, **reply})
        projected = {k: v for k, v in row.items() if k not in ("owner_id", "character_id", "created_at")}
        self.events = [
            event(CHARACTERS, {"cursor": {"owner_id": "o", "after": "a"}},
                  {"characters": {"items": [role, empty], "next_cursor": None}}),
            event(CONVERSATIONS, {**target, "target_character_id": "empty", "cursor": None},
                  {"character": empty, "conversations": {"parent": {k: empty[k] for k in ("display_name", "state", "permission_version")},
                                                        "items": [], "next_cursor": None}}),
            dict(route=SESSION, client=True, error="version_conflict", request=request, sqlite=snap, after=snap),
            event(SESSION, {**target, "target_conversation_id": "two", "expected_version": 1, "expected_metadata_revision": 3},
                  {"selection": dict(owner_id="o", character_id="b", conversation_id="two", character=role, conversation=projected)})]
        self.record = dict(bridge_id="bridge", bindings=["one", "two"],
                           observations=[deepcopy(e["reply"]) for e in self.events if "reply" in e])
        self.assertEqual(join_observations(self.info, self.record, self.events), 3)

    def test_rejects_mixed_fixture_wrong_versions_missing_reads_and_foreign_binding(self):
        for field, value in [("bridge_id", "elsewhere"), ("owner_id", "foreign"), ("character_id", "wrong")]:
            edited = deepcopy(self.record)
            edited["observations"][2][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                join_observations(self.info, edited, self.events)
        for path, value in [(("character", "permission_version"), True), (("conversation", "metadata_revision"), 4)]:
            edited = deepcopy(self.record)
            edited["observations"][2]["selection"][path[0]][path[1]] = value
            with self.assertRaises(ValueError):
                join_observations(self.info, edited, self.events)
        self.record["observations"].pop(1)
        with self.assertRaises(ValueError):
            join_observations(self.info, self.record, self.events)

    def test_rejects_later_sqlite_row_substituted_for_earlier_observation(self):
        event = self.events[-1]
        for key in ("sqlite", "after"):
            event[key]["conversations"][0].update(title="Later title", metadata_revision=4)
        with self.assertRaises(ValueError):
            join_observations(self.info, self.record, self.events)

    def test_rejects_missing_extra_and_foreign_operations(self):
        self.record["operation"] = "client"
        audit = {"bridge_id": "bridge", "operations": [{"id": i} for i in ("seed-a", "seed-b", "client")]}
        verify_operations(self.info, self.record, audit)
        for ids in [("seed-a", "client"), ("seed-a", "seed-b", "extra"), ("seed-a", "seed-b", "client", "extra")]:
            with self.assertRaises(ValueError):
                verify_operations(self.info, self.record, dict(audit, operations=[{"id": i} for i in ids]))
        with self.assertRaises(ValueError):
            verify_operations(self.info, self.record, dict(audit, bridge_id="different-fixture"))
